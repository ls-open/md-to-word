"""Long-document Word acceptance: TOC pages, headers, table header, equations.

Marked `word`: CI skips it, and a machine without Word skips after the tool
reports that the PDF half was unavailable.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "long_acceptance.py"


@pytest.mark.word
def test_a_short_thesis_passes_the_long_document_checks(tmp_path: Path) -> None:
    proc = subprocess.run(
        [sys.executable, str(TOOL), "--chapters", "5", "--references", "5",
         "--keep", str(tmp_path / "out")],
        cwd=ROOT, capture_output=True, text=True, timeout=600,
    )
    output = proc.stdout + proc.stderr
    if "pdf skipped:" in proc.stdout:
        assert proc.returncode == 3
        pytest.skip(proc.stdout.strip())
    assert proc.returncode == 0, output
    assert "ok: TOC pages, headers, repeated table header and equation references" in output


def _load_tool():
    import importlib.util

    spec = importlib.util.spec_from_file_location("_md2w_long_acceptance", TOOL)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def _synthetic_pages(second_header: str = "第 2 章 长稿验收第 2 章") -> list[str]:
    toc = "目录\n第 1 章 长稿验收第 1 章 1\n第 2 章 长稿验收第 2 章 2"
    first = (
        "第 1 章 长稿验收第 1 章\n跨页表头列 | 数值 | 说明\n"
        "（1-1）\n式（1-1）\n正文"
    )
    second = f"{second_header}\n跨页表头列 | 数值 | 说明\n正文"
    return [toc, first, second]


def test_check_requires_a_correct_header_on_every_body_page() -> None:
    check = _load_tool()._check
    assert check(_synthetic_pages(), 2) == []
    missing = check(_synthetic_pages(second_header="无关页眉"), 2)
    assert any("页眉" in problem for problem in missing), missing
    wrong = check(_synthetic_pages(second_header="第 3 章 长稿验收第 3 章"), 2)
    assert any("页眉" in problem for problem in wrong), wrong


def test_check_requires_the_table_header_to_repeat() -> None:
    check = _load_tool()._check
    pages = _synthetic_pages()
    pages[2] = pages[2].replace("跨页表头列 | 数值 | 说明\n", "")
    problems = check(pages, 2)
    assert any("跨页表头" in problem for problem in problems), problems
