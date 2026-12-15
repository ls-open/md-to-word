"""citeproc-js 差分测试入口。

默认跳过：这条路径需要 Node、`tools/citeproc-compat/node_modules` 和
`MD_TO_WORD_COMPAT=1`。普通 `pytest` 不装 Node 也能完整运行；CI 的 compat job
显式打开它。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "citeproc-compat"
CASES = sorted((TOOL / "cases").glob("*.json"))
DRIVER = TOOL / "driver.py"


def _params():
    """One pytest case per style; a case may list styles in one shared file."""
    params = []
    for case in CASES:
        data = json.loads(case.read_text(encoding="utf-8"))
        styles = data.get("styles")
        if styles:
            for entry in styles:
                style = entry["style"] if isinstance(entry, dict) else entry
                params.append(pytest.param(
                    case, style, id=f"{case.stem}[{style}]"))
        else:
            params.append(pytest.param(case, None, id=case.stem))
    return params


@pytest.mark.compat
@pytest.mark.parametrize("case,style", _params())
def test_citeproc_js(case: Path, style: str | None) -> None:
    if os.environ.get("MD_TO_WORD_COMPAT") != "1":
        pytest.skip("set MD_TO_WORD_COMPAT=1 to run the citeproc-js differential")
    if shutil.which("node") is None:
        pytest.skip("node not found")
    if not (TOOL / "node_modules" / "citeproc").exists():
        pytest.skip("run `npm install` in tools/citeproc-compat first")

    command = [sys.executable, str(DRIVER), str(case)]
    if style:
        command += ["--only-style", style]
    proc = subprocess.run(
        command, cwd=ROOT, capture_output=True, text=True, timeout=180,
    )
    if proc.returncode != 0:
        pytest.fail(proc.stdout + proc.stderr, pytrace=False)


def _load_driver():
    """Import driver.py as a module without running its CLI."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "citeproc_compat_driver", DRIVER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_allowlist_entries_have_reason_and_signature() -> None:
    data = json.loads((TOOL / "known-differences.json").read_text(encoding="utf-8"))
    for key, entry in data.items():
        assert isinstance(entry, dict), key
        assert isinstance(entry.get("reason"), str) and entry["reason"].strip(), key
        signature = entry.get("signature")
        assert isinstance(signature, str) and len(signature) == 64, key
        int(signature, 16)


def test_allowlist_load_rejects_legacy_string_entry(
    monkeypatch, tmp_path: Path,
) -> None:
    driver = _load_driver()
    path = tmp_path / "known-differences.json"
    path.write_text(json.dumps({"case::citation::0": "old reason"}),
                    encoding="utf-8")
    monkeypatch.setattr(driver, "ALLOWLIST", path)
    with pytest.raises(RuntimeError, match="reason and signature"):
        driver._load_allowlist()


def test_compare_requires_matching_difference_signature() -> None:
    driver = _load_driver()
    expected = [("(Smith, 2020)", ())]
    actual = [("(Smith, 2019)", ())]
    signature = driver._diff_signature(expected, actual)
    allowlist = {"case::citation::0": {"reason": "test", "signature": signature}}
    seen: set[str] = set()
    problems: list[str] = []
    driver._compare(actual, expected, "case::citation::0",
                    allowlist, problems, seen)
    assert problems == []
    assert seen == {"case::citation::0"}

    # Same key but the allowed difference changed: must not be swallowed.
    changed = {"case::citation::0": {"reason": "test", "signature": "0" * 64}}
    problems = []
    driver._compare(actual, expected, "case::citation::0",
                    changed, problems, seen)
    assert len(problems) == 1
    assert "allowlisted difference changed" in problems[0]
    assert signature in problems[0]

    # Outputs match but the allowlist entry remains.
    problems = []
    driver._compare(expected, expected, "case::citation::0",
                    allowlist, problems, seen)
    assert len(problems) == 1 and "stale allowlist entry" in problems[0]

    # Unexplained mismatch still fails.
    problems = []
    driver._compare(actual, expected, "case::citation::0", {}, problems, seen)
    assert len(problems) == 1 and "mismatch" in problems[0]


def test_citeproc_js_warnings_are_failures() -> None:
    driver = _load_driver()
    assert driver._warning_problems("case", {"warnings": []}) == []
    found = driver._warning_problems("case", {"warnings": ["bad citation"]})
    assert len(found) == 1 and "citeproc-js warnings" in found[0]
    assert "bad citation" in found[0]
    malformed = driver._warning_problems("case", {"warnings": "bad"})
    assert len(malformed) == 1 and "malformed warnings" in malformed[0]


def test_full_run_rejects_unexercised_allowlist_entries(
    monkeypatch, tmp_path: Path, capsys,
) -> None:
    driver = _load_driver()
    monkeypatch.setattr(driver.shutil, "which", lambda _name: "/usr/bin/node")
    monkeypatch.setattr(driver, "TOOL_DIR", tmp_path)
    (tmp_path / "cases").mkdir()
    (tmp_path / "cases" / "dummy.json").write_text("{}", encoding="utf-8")
    entry = {"x::y": {"reason": "test", "signature": "0" * 64}}
    monkeypatch.setattr(driver, "_load_allowlist", lambda: entry)

    monkeypatch.setattr(
        driver, "_run_case",
        lambda _case, _allow, _styles, _seen: (1, 0, []))
    assert driver.main([]) == 1
    output = capsys.readouterr().out
    assert "unexercised" in output and "x::y" in output

    def exercise(_case, _allow, _styles, seen):
        seen.add("x::y")
        return 1, 0, []

    monkeypatch.setattr(driver, "_run_case", exercise)
    assert driver.main([]) == 0
    assert "all 1 case(s) passed" in capsys.readouterr().out


@pytest.mark.compat
def test_all_cases_exercise_allowlist() -> None:
    if os.environ.get("MD_TO_WORD_COMPAT") != "1":
        pytest.skip("set MD_TO_WORD_COMPAT=1 to run the citeproc-js differential")
    if shutil.which("node") is None:
        pytest.skip("node not found")
    if not (TOOL / "node_modules" / "citeproc").exists():
        pytest.skip("run `npm install` in tools/citeproc-compat first")
    proc = subprocess.run(
        [sys.executable, str(DRIVER), "--quiet"],
        cwd=ROOT, capture_output=True, text=True, timeout=300,
    )
    if proc.returncode != 0:
        pytest.fail(proc.stdout + proc.stderr, pytrace=False)
