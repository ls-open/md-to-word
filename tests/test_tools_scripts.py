"""仓库工具脚本的参数边界：非法计数应当作为用法错误退出，而不是崩溃/假成功。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("args", [
    ["--chapters", "0"],
    ["--references", "0"],
    ["--repeat", "0"],
    ["--paragraphs", "-1"],
])
def test_bench_long_rejects_invalid_counts(args: list[str]) -> None:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "bench_long.py"), *args],
        cwd=ROOT, capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 2, proc.stdout + proc.stderr


@pytest.mark.parametrize("args", [
    ["--chapters", "0"],
    ["--references", "0"],
    ["--paragraphs", "-1"],
])
def test_long_acceptance_rejects_invalid_counts(args: list[str]) -> None:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "long_acceptance.py"), *args],
        cwd=ROOT, capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 2, proc.stdout + proc.stderr


def test_acceptance_guide_check_is_not_silently_skipped() -> None:
    """`&&` 左边的失败会被 set -e 放过；--guide 必须始终验 Agent 指南。"""
    script = (ROOT / "scripts" / "acceptance.sh").read_text(encoding="utf-8")
    assert '--lang en --guide' in script
    assert '--lang zh --guide' in script
    assert '--guide（默认）不是 Agent 指南' in script
    assert 'resources/guide_zh.md' in script
    assert '| grep -q "Markdown" && echo' not in script


def test_release_resolves_notes_file_before_changing_directory() -> None:
    script = (ROOT / "scripts" / "release.sh").read_text(encoding="utf-8")
    assert 'CALLER_PWD="$PWD"' in script
    assert 'NOTES_FILE="$CALLER_PWD/$NOTES_FILE"' in script
