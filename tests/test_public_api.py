"""Python 包的高层入口与 CLI/MCP 共用同一条导出和验证语义。"""

from __future__ import annotations

import logging
from pathlib import Path

import md_to_word


def _manuscript(folder: Path) -> Path:
    path = folder / "paper.md"
    path.write_text("# 一\n\n正文。\n", encoding="utf-8")
    return path


def test_python_validate_runs_format_resolution_and_trial_export(tmp_path: Path) -> None:
    manuscript = _manuscript(tmp_path)
    fmt = tmp_path / "format.txt"
    fmt.write_text("# schema: 1\n", encoding="utf-8")

    result = md_to_word.validate(manuscript, format=fmt)
    assert result.returncode == 1
    assert result.errors
    assert not (tmp_path / "paper.docx").exists()


def test_validation_does_not_claim_a_temporary_docx_was_delivered(
    tmp_path: Path, caplog,
) -> None:
    manuscript = _manuscript(tmp_path)
    caplog.set_level(logging.INFO, logger="md2word")
    result = md_to_word.validate(manuscript, preset="zh-academic")
    assert result.ok, result.errors
    assert "trial.docx" not in caplog.text


def test_python_and_cli_require_an_existing_output_directory(tmp_path: Path) -> None:
    manuscript = _manuscript(tmp_path)
    missing = tmp_path / "missing" / "paper.docx"
    result = md_to_word.export(
        manuscript, output=missing, preset="zh-academic",
    )
    assert result.returncode == 1
    assert any(d.code == "pipeline.output_dir_missing" for d in result.diagnostics)
    assert not missing.parent.exists()


def test_python_validate_checks_the_base_template_cut_point(tmp_path: Path) -> None:
    manuscript = _manuscript(tmp_path)
    result = md_to_word.validate(
        manuscript,
        preset="zh-academic",
        base_template=tmp_path / "missing-base.docx",
        keep_until="end of cover",
    )
    assert result.returncode == 1
    assert any(d.code == "pipeline.base_missing" for d in result.diagnostics)


def test_python_export_rejects_an_unknown_message_language(tmp_path: Path) -> None:
    manuscript = _manuscript(tmp_path)
    result = md_to_word.export(manuscript, preset="zh-academic", lang="fr")
    assert result.returncode == 2
    assert any(d.code == "pipeline.invalid_lang" for d in result.diagnostics)


def test_implicit_output_never_overwrites_an_existing_docx(tmp_path: Path) -> None:
    manuscript = _manuscript(tmp_path)
    existing = tmp_path / "paper.docx"
    existing.write_bytes(b"previous delivery")

    first = md_to_word.export(manuscript, preset="zh-academic")
    assert first.ok, first.errors
    assert first.output_docx.name == "paper.out.docx"
    assert first.pdf_skip_reason is None
    assert existing.read_bytes() == b"previous delivery"

    second = md_to_word.export(manuscript, preset="zh-academic")
    assert second.ok, second.errors
    assert second.output_docx.name == "paper.out-2.docx"
    assert existing.read_bytes() == b"previous delivery"


def test_low_level_validator_is_not_exposed_as_the_high_level_validate() -> None:
    assert "validate" in md_to_word.__all__
    assert "validate_manuscript" not in md_to_word.__all__
    assert not hasattr(md_to_word, "validate_manuscript")
    assert callable(md_to_word.validate)
