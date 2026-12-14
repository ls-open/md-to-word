"""citeproc-js 差分测试入口。

默认跳过：这条路径需要 Node、`tools/citeproc-compat/node_modules` 和
`MD_TO_WORD_COMPAT=1`。普通 `pytest` 不装 Node 也能完整运行；CI 的 compat job
显式打开它。
"""

from __future__ import annotations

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


@pytest.mark.compat
@pytest.mark.parametrize("case", CASES, ids=lambda path: path.stem)
def test_citeproc_js(case: Path) -> None:
    if os.environ.get("MD_TO_WORD_COMPAT") != "1":
        pytest.skip("set MD_TO_WORD_COMPAT=1 to run the citeproc-js differential")
    if shutil.which("node") is None:
        pytest.skip("node not found")
    if not (TOOL / "node_modules" / "citeproc").exists():
        pytest.skip("run `npm install` in tools/citeproc-compat first")

    proc = subprocess.run(
        [sys.executable, str(DRIVER), str(case)],
        cwd=ROOT, capture_output=True, text=True, timeout=180,
    )
    if proc.returncode != 0:
        pytest.fail(proc.stdout + proc.stderr, pytrace=False)
