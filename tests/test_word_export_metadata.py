"""Export metadata must survive a real Microsoft Word open-and-save cycle."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from md_to_word.export_meta import read_export_info
from md_to_word.pipeline import ExportOptions, run_export_pipeline
from md_to_word.visual_qa.word_pdf import can_render_word_pdf

pytestmark = [
    pytest.mark.word,
    pytest.mark.skipif(not can_render_word_pdf()[0], reason="需要本机 Microsoft Word"),
]

REPO_ROOT = Path(__file__).resolve().parents[1]
RENDER_SCRIPT = REPO_ROOT / "src/md_to_word/resources/render_via_word.sh"


def test_export_record_survives_word_save(tmp_path: Path) -> None:
    manuscript = tmp_path / "paper.md"
    manuscript.write_text(
        "{{< toc >}}\n\n# 一 导出记录实机验证\n\n正文。\n", encoding="utf-8"
    )
    original = tmp_path / "original.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript,
        output_path=original,
        preset="zh-academic",
        exported_at="2026-01-02T03:04:05Z",
    ))
    assert result.ok, result.errors

    saved = tmp_path / "word-saved.docx"
    pdf = tmp_path / "word-saved.pdf"
    proc = subprocess.run(
        ["bash", str(RENDER_SCRIPT), str(original), str(pdf), str(saved)],
        capture_output=True,
        text=True,
        timeout=240,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert pdf.is_file()
    assert saved.read_bytes() != original.read_bytes()

    before = read_export_info(original)
    after = read_export_info(saved)
    assert after == before
