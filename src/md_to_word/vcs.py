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


def _head(root: Path) -> Optional[str]:
    """Read-only commit fallback when the combined status probe fails."""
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


def _status(
    root: Path, rels: Iterable[str] | None = None,
) -> tuple[Optional[str], bool]:
    """Return ``(HEAD, inputs_dirty)`` from one Git process.

    Porcelain v2 includes the branch OID, modified/staged/untracked inputs and
    ignored inputs.  Git omits ignored files unless asked, so
    ``--ignored=matching`` is what prevents an ignored bibliography or figure
    from being mistaken for a captured build input.  No branch names, commit
    messages, authors or paths leave this function.
    """
    args = [
        "status", "--porcelain=v2", "-z", "--branch", "--ignored=matching",
        "--untracked-files=all",
    ]
    if rels is not None:
        args.extend(("--", *rels))
    try:
        proc = _git(root, *args)
    except (OSError, subprocess.TimeoutExpired):
        return _head(root), True
    if proc.returncode != 0:
        return _head(root), True

    commit: Optional[str] = None
    dirty = False
    prefix = b"# branch.oid "
    for record in proc.stdout.split(b"\0"):
        if record.startswith(prefix):
            value = record[len(prefix):].decode("ascii", errors="ignore").strip().lower()
            if len(value) in (40, 64) and all(c in "0123456789abcdef" for c in value):
                commit = value
        elif record and not record.startswith(b"# "):
            dirty = True
    return commit, dirty or commit is None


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
    trusted: set[Path] = set()
    for value in trusted_roots:
        try:
            raw = Path(value).expanduser()
            trusted.add(Path(os.path.abspath(raw)))
            trusted.add(raw.resolve())
        except OSError:
            continue

    def is_tool_input(path: Path) -> bool:
        return any(_is_within(path, allowed) for allowed in trusted)

    rels: set[str] = set()
    unattested = False
    for path in inputs:
        try:
            logical = Path(os.path.abspath(Path(path).expanduser()))
            resolved = logical.resolve()
        except OSError:
            unattested = True
            continue
        # 包内预设/默认 CSL 由工具版本确定。用户输入若是 symlink，则逻辑路径
        # 与解析后的目标都参与 Git 核对：只查目标会漏掉未提交的 symlink，
        # 只查 symlink 又无法证明外部目标被提交。
        if is_tool_input(logical) and is_tool_input(resolved):
            continue
        variants = [logical]
        if resolved != logical:
            variants.append(resolved)
        for variant in variants:
            try:
                rel = variant.relative_to(root)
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

    Capture state is scoped to the files that actually participated in this
    build. Unrelated edits elsewhere in a monorepo do not make the build
    incomplete, and untracked build inputs do. A repository with no commit is
    represented as an absent commit plus ``inputs_captured=False``.
    """

    root = _repository_root(start)
    if root is None:
        return None
    rels, unattested = _relative_inputs(root, inputs, trusted_roots)
    if not rels and not unattested:
        # The manuscript belongs to the repository, so this should not happen in
        # normal pipeline use.  Treat the state as unattested instead of claiming
        # a clean build.
        return {"type": "git", "commit": _head(root), "inputs_captured": False}
    if unattested:
        return {"type": "git", "commit": _head(root), "inputs_captured": False}
    commit, dirty = _status(root, rels)
    return {
        "type": "git",
        "commit": commit,
        "inputs_captured": commit is not None and not dirty,
    }
