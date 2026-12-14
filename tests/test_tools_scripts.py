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
