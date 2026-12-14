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
