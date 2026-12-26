"""Dependency policy is shared by CI, export.sh and release.sh."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError
import tomllib

from scripts.runtime_dependencies import (
    _IMPORT_PROBES,
    MINIMUM_PYTHON,
    _version_at_least,
    _canonical_name,
    load_requirements,
    missing_requirements,
    validate_dependency_policy,
)
from scripts.runtime_dependencies import PYPROJECT


def test_runtime_floor_is_read_from_pyproject() -> None:
    requirements = load_requirements()
    pins = {item.name: item.minimum_pin for item in requirements}
    assert pins["pypinyin"] == "pypinyin==0.56.0"
    assert pins["python-docx"] == "python-docx==1.2.0"
    assert pins["lxml"] == "lxml==6.1.3"
    assert pins["PyYAML"] == "PyYAML==6.0.3"
    assert pins["latex2mathml"] == "latex2mathml==3.81.1"
    assert pins["pypdfium2"] == "pypdfium2==5.14.0"


def test_test_extra_extends_runtime_floor() -> None:
    runtime = {item.name for item in load_requirements()}
    with_test = {item.name for item in load_requirements(include_test=True)}
    assert with_test - runtime == {"pytest", "pytest-cov", "mcp"}


def test_build_floor_is_included_only_when_requested() -> None:
    runtime = {item.name for item in load_requirements()}
    with_build = {item.name for item in load_requirements(include_build=True)}
    assert with_build - runtime == {"setuptools"}
    assert next(
        item.minimum_pin for item in load_requirements(include_build=True)
        if item.name == "setuptools"
    ) == "setuptools==80.0"


def test_python_floor_matches_pyproject() -> None:
    project = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]
    assert project["requires-python"] == f">={MINIMUM_PYTHON[0]}.{MINIMUM_PYTHON[1]}"


def test_every_requirement_has_an_import_probe() -> None:
    names = {
        _canonical_name(item.name)
        for item in load_requirements(include_test=True, include_build=True)
    }
    assert names <= set(_IMPORT_PROBES)


def test_missing_and_outdated_dependencies_are_reported() -> None:
    requirements = load_requirements(include_test=True)
    versions = {item.name: item.minimum for item in requirements}
    versions.pop("pypinyin")
    versions["lxml"] = "4.8.0"

    def lookup(name: str) -> str:
        try:
            return versions[name]
        except KeyError:
            raise PackageNotFoundError(name) from None

    problems = missing_requirements(requirements, version_lookup=lookup)
    assert any(problem.startswith("pypinyin>=0.56.0") for problem in problems)
    assert any("lxml>=6.1.3" in problem and "4.8.0" in problem for problem in problems)


def test_version_gate_handles_short_and_patch_versions() -> None:
    assert _version_at_least("6.0", "6.0")
    assert _version_at_least("6.0.2", "6.0")
    assert _version_at_least("5.10.0", "5.9.9")
    assert not _version_at_least("4.9", "4.9.0.1")
    assert not _version_at_least("6.1.3rc1", "6.1.3")
    assert not _version_at_least("6.1.3.dev0", "6.1.3")
    assert _version_at_least("6.1.3.post1", "6.1.3")
    assert _version_at_least("6.1.3+local", "6.1.3")


def test_installed_but_unimportable_dependency_is_reported() -> None:
    requirements = [item for item in load_requirements() if item.name == "PyYAML"]

    def fail_import(module: str) -> None:
        raise ImportError(f"broken {module}")

    problems = missing_requirements(
        requirements,
        version_lookup=lambda _name: "6.0.3",
        import_lookup=fail_import,
    )
    assert len(problems) == 1
    assert "无法导入 yaml" in problems[0]


def test_repository_dependency_policy_is_consistent() -> None:
    assert validate_dependency_policy() == []


def test_dependency_policy_reports_drift_between_extras(tmp_path) -> None:
    path = tmp_path / "pyproject.toml"
    path.write_text(
        """[project]
dependencies = ["PyYAML>=6.0.3"]
[project.optional-dependencies]
mcp = ["mcp>=2.3.0"]
test = ["pytest>=9.1.1"]
all = ["mcp>=2.3.0"]
""",
        encoding="utf-8",
    )
    problems = validate_dependency_policy(path)
    assert any("all 可选依赖" in problem for problem in problems)


def test_dependency_policy_reports_a_missing_import_probe(tmp_path) -> None:
    path = tmp_path / "pyproject.toml"
    path.write_text(
        """[project]
dependencies = ["unknown-runtime>=1.0.0"]
[project.optional-dependencies]
all = []
""",
        encoding="utf-8",
    )
    problems = validate_dependency_policy(path)
    assert any("unknown-runtime" in problem for problem in problems)
