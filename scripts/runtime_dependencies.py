#!/usr/bin/env python3
"""Read runtime/test dependency policy from pyproject.toml.

This is the single repository-side entry point for dependency checks:

* ``--check`` verifies that the selected dependencies are installed in the
  current interpreter;
* ``--print-minimum`` prints exact lower-bound pins for CI's minimum-deps job,
  optionally including test and build-system requirements.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.metadata
import re
import sys
from dataclasses import dataclass
from pathlib import Path


MINIMUM_PYTHON = (3, 11)
if sys.version_info[:2] < MINIMUM_PYTHON:
    print(
        f"需要 Python {MINIMUM_PYTHON[0]}.{MINIMUM_PYTHON[1]} 或更高版本，"
        f"当前为 {sys.version_info[0]}.{sys.version_info[1]}",
        file=sys.stderr,
    )
    raise SystemExit(1)

import tomllib  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PYPROJECT = ROOT / "pyproject.toml"


@dataclass(frozen=True)
class Requirement:
    name: str
    minimum: str

    @property
    def minimum_pin(self) -> str:
        return f"{self.name}=={self.minimum}"


_REQUIREMENT_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)\s*>=\s*([0-9]+(?:\.[0-9]+)*)$")
_VERSION_RE = re.compile(r"^v?(?P<release>\d+(?:\.\d+)*)(?P<suffix>.*)$", re.I)
_IMPORT_PROBES = {
    "python-docx": ("docx",),
    "lxml": ("lxml.etree",),
    "pyyaml": ("yaml",),
    "latex2mathml": ("latex2mathml.converter",),
    "pypdfium2": ("pypdfium2",),
    "pypinyin": ("pypinyin",),
    "pytest": ("pytest",),
    "pytest-cov": ("pytest_cov",),
    "mcp": ("mcp",),
    "setuptools": ("setuptools",),
}


def _canonical_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _requirement(spec: str) -> Requirement:
    normalized = spec.strip()
    match = _REQUIREMENT_RE.fullmatch(normalized)
    if match is None:
        raise ValueError(f"最低依赖策略只接受 name>=x.y.z 形式，收到: {spec!r}")
    return Requirement(match.group(1), match.group(2))


def load_requirements(
    path: Path = PYPROJECT,
    *,
    include_test: bool = False,
    include_build: bool = False,
) -> list[Requirement]:
    """Return runtime requirements, optionally plus build or test floors."""
    document = tomllib.loads(path.read_text(encoding="utf-8"))
    project = document["project"]
    specs = list(project["dependencies"])
    if include_test:
        specs += list(project["optional-dependencies"]["test"])
    if include_build:
        specs += list(document["build-system"]["requires"])
    return [_requirement(spec) for spec in specs]


def validate_dependency_policy(path: Path = PYPROJECT) -> list[str]:
    """Check the declarations before a CI or release environment installs them.

    The ``all`` extra is a promise that installing it provides every optional
    capability.  It must therefore be exactly the union of the other extras.
    Import probes cover the gap between a distribution being installed and its
    public module actually loading.  Keeping both checks beside the lower-bound
    parser makes a typo fail before tests spend time installing the environment.
    """
    document = tomllib.loads(path.read_text(encoding="utf-8"))
    project = document["project"]
    problems: list[str] = []
    try:
        runtime = [_requirement(spec) for spec in project["dependencies"]]
    except (KeyError, ValueError) as exc:
        return [f"运行时依赖声明无效: {exc}"]

    extras = project.get("optional-dependencies") or {}
    parsed_extras: dict[str, list[Requirement]] = {}
    for extra, specs in extras.items():
        try:
            parsed_extras[extra] = [_requirement(spec) for spec in specs]
        except ValueError as exc:
            problems.append(f"可选依赖 {extra} 声明无效: {exc}")

    all_requirements = parsed_extras.get("all")
    if all_requirements is None:
        problems.append("缺少 all 可选依赖集合")
    else:
        expected = {
            (item.name.lower(), item.minimum)
            for name, items in parsed_extras.items()
            if name != "all"
            for item in items
        }
        actual = {(item.name.lower(), item.minimum) for item in all_requirements}
        if actual != expected:
            missing = sorted(f"{name}>={version}" for name, version in expected - actual)
            extra = sorted(f"{name}>={version}" for name, version in actual - expected)
            problems.append(
                f"all 可选依赖与其他 extra 不一致，缺少 {missing}，多出 {extra}"
            )

    try:
        build = [_requirement(spec) for spec in document["build-system"]["requires"]]
    except (KeyError, ValueError) as exc:
        problems.append(f"构建依赖声明无效: {exc}")
        build = []
    declared = runtime + build + [item for items in parsed_extras.values() for item in items]
    unprobed = sorted({
        item.name for item in declared
        if _canonical_name(item.name) not in _IMPORT_PROBES
    })
    if unprobed:
        problems.append(f"缺少导入探针: {', '.join(unprobed)}")
    return problems


def _version_key(version: str) -> tuple[tuple[int, ...], int]:
    match = _VERSION_RE.fullmatch(version.strip())
    if match is None:
        return (), 0
    release = tuple(int(piece) for piece in match.group("release").split("."))
    suffix = match.group("suffix").lstrip(".-_")
    if suffix.lower().startswith(("a", "b", "rc", "dev")):
        rank = 0
    elif suffix.lower().startswith("post"):
        rank = 2
    else:
        rank = 1
    return release, rank


def _version_at_least(installed: str, minimum: str) -> bool:
    current, current_rank = _version_key(installed)
    wanted, wanted_rank = _version_key(minimum)
    width = max(len(current), len(wanted))
    current_key = (current + (0,) * (width - len(current)), current_rank)
    wanted_key = (wanted + (0,) * (width - len(wanted)), wanted_rank)
    return current_key >= wanted_key


def missing_requirements(
    requirements: list[Requirement],
    *,
    version_lookup=importlib.metadata.version,
    import_lookup=importlib.import_module,
) -> list[str]:
    """Describe requirements absent from the current interpreter or below their floor."""
    problems: list[str] = []
    for requirement in requirements:
        try:
            installed = version_lookup(requirement.name)
        except importlib.metadata.PackageNotFoundError:
            problems.append(f"{requirement.name}>={requirement.minimum}（未安装）")
            continue
        if not _version_at_least(installed, requirement.minimum):
            problems.append(
                f"{requirement.name}>={requirement.minimum}（当前 {installed}）"
            )
            continue
        modules = _IMPORT_PROBES.get(_canonical_name(requirement.name), ())
        for module in modules:
            try:
                import_lookup(module)
            except Exception as exc:
                problems.append(
                    f"{requirement.name}>={requirement.minimum}（无法导入 {module}: "
                    f"{type(exc).__name__}: {exc}）"
                )
                break
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="check installed versions")
    mode.add_argument(
        "--print-minimum",
        action="store_true",
        help="print exact minimum pins, one per line",
    )
    parser.add_argument(
        "--with-test",
        action="store_true",
        help="include the test extra (default: runtime dependencies only)",
    )
    parser.add_argument(
        "--with-build",
        action="store_true",
        help="include build-system requirements",
    )
    parser.add_argument("--pyproject", type=Path, default=PYPROJECT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    requirements = load_requirements(
        args.pyproject,
        include_test=args.with_test,
        include_build=args.with_build,
    )
    if args.print_minimum:
        for requirement in requirements:
            print(requirement.minimum_pin)
        return 0

    problems = validate_dependency_policy(args.pyproject)
    if not args.print_minimum:
        problems += missing_requirements(requirements)
    if problems:
        print("依赖检查失败：", file=sys.stderr)
        for problem in problems:
            print(f"- {problem}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
