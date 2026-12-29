"""Optional version-control context for exported documents.

The compiler never requires Git.  When the manuscript lives in a Git work tree,
this module reads a small, privacy-safe summary for the embedded export record:
the commit object id and whether every actual build input is captured by it.
Branch names, tags, remotes, commit messages, authors and paths never leave this
module.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Iterable, Optional

_REPOSITORY_ENV_VARS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_COMMON_DIR",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_NAMESPACE",
)


def _git_env() -> dict[str, str]:
    env = os.environ.copy()
    for key in _REPOSITORY_ENV_VARS:
        env.pop(key, None)
    env["GIT_OPTIONAL_LOCKS"] = "0"
    return env


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "--literal-pathspecs", "-C", str(root), *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=3,
        check=False,
        env=_git_env(),
    )


def _repository_root(start: Path) -> Optional[Path]:
    anchor = start if start.is_dir() else start.parent
    try:
        proc = _git(anchor, "rev-parse", "--show-toplevel")
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    value = proc.stdout.decode("utf-8", errors="surrogateescape").strip()
    if not value:
        return None
    try:
        return Path(value).resolve()
    except OSError:
        return None


def _commit(root: Path) -> Optional[str]:
    try:
        proc = _git(root, "rev-parse", "--verify", "HEAD")
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    value = proc.stdout.decode("ascii", errors="ignore").strip().lower()
    if len(value) in (40, 64) and all(c in "0123456789abcdef" for c in value):
        return value
    return None


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _relative_inputs(
    root: Path,
    inputs: Iterable[Path],
    trusted_roots: Iterable[Path],
) -> tuple[list[str], bool]:
    trusted = []
    for value in trusted_roots:
        try:
            trusted.append(Path(value).expanduser().resolve())
        except OSError:
            continue
    rels: set[str] = set()
    unattested = False
    for path in inputs:
        try:
            resolved = Path(path).expanduser().resolve()
        except OSError:
            unattested = True
            continue
        if any(_is_within(resolved, allowed) for allowed in trusted):
            continue
        try:
            rel = resolved.relative_to(root)
        except ValueError:
            unattested = True
            continue
        if rel.parts:
            rels.add(rel.as_posix())
        else:
            unattested = True
    return sorted(rels), unattested


def detect_git_context(
    start: Path,
    inputs: Iterable[Path],
    *,
    trusted_roots: Iterable[Path] = (),
) -> Optional[dict[str, object]]:
    """Return a privacy-safe Git summary, or ``None`` when unavailable.

    Dirty state is scoped to the files that actually participated in this build.
    Unrelated edits elsewhere in a monorepo do not make the document dirty, and
    untracked build inputs do.  A repository with no commit is represented as an
    absent commit plus ``dirty=True``.
    """

    root = _repository_root(start)
    if root is None:
        return None
    commit = _commit(root)
    if commit is None:
        return {"type": "git", "commit": None, "dirty": True}

    rels, unattested = _relative_inputs(root, inputs, trusted_roots)
    if not rels and not unattested:
        # The manuscript belongs to the repository, so this should not happen in
        # normal pipeline use.  Treat the state as unattested instead of claiming
        # a clean build.
        return {"type": "git", "commit": commit, "dirty": True}
    if unattested:
        return {"type": "git", "commit": commit, "dirty": True}
    try:
        proc = _git(
            root,
            "status",
            "--porcelain=v1",
            "-z",
            "--untracked-files=all",
            "--",
            *rels,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {"type": "git", "commit": commit, "dirty": True}
    if proc.returncode != 0:
        return {"type": "git", "commit": commit, "dirty": True}
    if proc.stdout:
        return {"type": "git", "commit": commit, "dirty": True}
    # `git status` omits ignored files.  An ignored image, bibliography or CSL
    # used by the build is not captured by the recorded commit, so it must not
    # be reported as clean.  Staged additions already showed up above; this
    # catches inputs that are absent from the index altogether.
    try:
        tracked = _git(root, "ls-files", "--error-unmatch", "--", *rels)
    except (OSError, subprocess.TimeoutExpired):
        return {"type": "git", "commit": commit, "dirty": True}
    return {
        "type": "git",
        "commit": commit,
        "dirty": tracked.returncode != 0,
    }
