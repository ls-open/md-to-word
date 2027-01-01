"""Python 包的高层入口与 CLI/MCP 共用同一条导出和验证语义。"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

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


def test_public_python_surface_cannot_disable_export_gates() -> None:
    """正式 Python 入口只公开带完整门禁的高层调用。"""
    assert set(md_to_word.__all__) == {
        "export", "validate", "read_export_info", "ExportInfoError",
        "ExportResult", "__version__",
    }
    for internal in (
        "ExportOptions", "run_export_pipeline", "run_validation",
        "build_template", "parse_format", "serialize_format",
    ):
        assert not hasattr(md_to_word, internal), internal


def test_cli_can_inspect_a_base_template_without_exporting(capsys) -> None:
    import json

    from md_to_word.cli import main
    from md_to_word.config import get_base_template_path

    source = get_base_template_path()
    before = source.read_bytes()
    code = main(["inspect-base", str(source), "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["ok"] is True
    assert payload["section_count"] == 1
    assert payload["compat_mode"] == "15"
    assert source.read_bytes() == before


def test_python_reads_export_info_without_shelling_out(tmp_path: Path) -> None:
    manuscript = _manuscript(tmp_path)
    result = md_to_word.export(manuscript, preset="zh-academic")
    assert result.ok, result.errors

    info = md_to_word.read_export_info(result.output_docx)
    assert info["tool"]["name"] == "md-to-word"
    assert info["build_id"].startswith("sha256:")
    assert info["format"] == {
        "kind": "preset", "id": "zh-academic", "sha256": info["format"]["sha256"],
    }

    with pytest.raises(FileNotFoundError):
        md_to_word.read_export_info(tmp_path / "missing.docx")

    not_product = tmp_path / "not-product.docx"
    not_product.write_bytes(b"plain text")
    with pytest.raises(md_to_word.ExportInfoError) as exc:
        md_to_word.read_export_info(not_product)
    assert exc.value.code == "info.not_docx"


def test_citation_free_export_does_not_load_the_csl_engine(tmp_path: Path) -> None:
    manuscript = _manuscript(tmp_path)
    output = tmp_path / "paper.docx"
    script = """
import sys
from md_to_word import export
result = export(sys.argv[1], sys.argv[2], preset="zh-academic")
assert result.ok, result.errors
assert "pypinyin" not in sys.modules
assert "md_to_word.csl" not in sys.modules
"""
    env = {
        **os.environ,
        "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
    }
    proc = subprocess.run(
        [sys.executable, "-c", script, str(manuscript), str(output)],
        capture_output=True, text=True, env=env, timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    assert output.is_file()
