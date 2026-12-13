"""文献库与 CSL 的错误路径：每个失败都要有稳定诊断，而不是 traceback 或静默回退。

这些路径在代码里已经存在，但过去没有测试；缺一条，预检与导出就可能一个报错、
一个悄悄换默认样式，用户从成品上看不出来。
"""

from __future__ import annotations

from pathlib import Path

from md_to_word.pipeline import ExportOptions, run_export_pipeline
from md_to_word.validator.check import validate_manuscript

REPO_ROOT = Path(__file__).resolve().parents[1]
PRESET = REPO_ROOT / "src" / "md_to_word" / "presets" / "zh-academic.txt"

BIB = """
@article{alpha,
  author = {Alpha, Ann},
  title = {Alpha One},
  journal = {Journal of Tests},
  year = {2020},
}
"""


def _manuscript(tmp_path: Path, frontmatter: str, body: str = "# 一\n\n正文 [@alpha]。\n") -> Path:
    path = tmp_path / "paper.md"
    path.write_text(f"---\n{frontmatter}\n---\n\n{body}", encoding="utf-8")
    return path


def _codes(report) -> set[str]:
    return {d.code for d in report.diagnostics}


def test_invalid_yaml_without_preflight_fails_explicitly(tmp_path: Path) -> None:
    """`--no-check` 跳过预检时，坏 YAML 不能静默退回默认 CSL。"""
    manuscript = tmp_path / "bad-yaml.md"
    manuscript.write_text("---\nbibliography: [unclosed\n---\n\n# 一\n\n正文。\n", encoding="utf-8")
    out = tmp_path / "bad-yaml.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=out, preset="zh-academic", check_md=False,
    ))
    assert result.returncode != 0
    assert "gate.yaml.parse_failed" in {d.code for d in result.diagnostics}, result.errors
    assert not out.exists()


def test_a_missing_bibliography_file_is_a_gate_error(tmp_path: Path) -> None:
    report = validate_manuscript(
        _manuscript(tmp_path, "bibliography: missing.bib"), spec_path=PRESET,
    )
    assert not report.valid
    assert "gate.bib.missing" in _codes(report), report.errors


def test_a_missing_csl_file_is_a_gate_error(tmp_path: Path) -> None:
    (tmp_path / "refs.bib").write_text(BIB, encoding="utf-8")
    report = validate_manuscript(
        _manuscript(tmp_path, "bibliography: refs.bib\ncsl: missing.csl"),
        spec_path=PRESET,
    )
    assert not report.valid
    assert "gate.csl.missing" in _codes(report), report.errors


def test_an_unknown_citation_key_is_a_gate_error(tmp_path: Path) -> None:
    (tmp_path / "refs.bib").write_text(BIB, encoding="utf-8")
    report = validate_manuscript(
        _manuscript(tmp_path, "bibliography: refs.bib", "# 一\n\n正文 [@beta]。\n"),
        spec_path=PRESET,
    )
    assert not report.valid
    assert "gate.citation.key" in _codes(report), report.errors


def test_an_empty_bibliography_with_a_citation_is_a_gate_error(tmp_path: Path) -> None:
    (tmp_path / "refs.bib").write_text("", encoding="utf-8")
    report = validate_manuscript(
        _manuscript(tmp_path, "bibliography: refs.bib"), spec_path=PRESET,
    )
    assert not report.valid
    assert "gate.bib.empty" in _codes(report), report.errors


def test_duplicate_bibliography_keys_are_reported(tmp_path: Path) -> None:
    (tmp_path / "refs.bib").write_text(BIB + BIB, encoding="utf-8")
    report = validate_manuscript(
        _manuscript(tmp_path, "bibliography: refs.bib"), spec_path=PRESET,
    )
    assert not report.valid
    assert any("重复" in error or "duplicate" in error.lower() for error in report.errors)


def test_a_broken_csl_fails_the_export_not_falls_back_to_default(tmp_path: Path) -> None:
    (tmp_path / "refs.bib").write_text(BIB, encoding="utf-8")
    (tmp_path / "bad.csl").write_text("<style>not closed", encoding="utf-8")
    manuscript = _manuscript(tmp_path, "bibliography: refs.bib\ncsl: bad.csl")
    out = tmp_path / "paper.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=out, format_path=PRESET,
    ))
    assert result.returncode != 0
    # 预检开着时坏样式在预检层被拦（gate.csl.unsupported）；这正是能力门与
    # CitationEngine 共用 check_style 的结果——同一个判据、同一条消息，
    # 不再等到导出期才以 pipeline.csl_error 出现。
    assert "gate.csl.unsupported" in {d.code for d in result.diagnostics}, result.errors
    assert not out.exists()


def test_a_misspelled_csl_name_without_preflight_fails_instead_of_falling_back(tmp_path: Path) -> None:
    """关预检（--no-check）时 CSL 写错名：硬失败，不许无声回退默认样式。

    回退会印出错误的引用体例且不留痕——静默错路径。预检开着时由
    gate.csl.missing 拦截；这里锁的是预检关着的另一条路。
    """
    (tmp_path / "refs.bib").write_text(BIB, encoding="utf-8")
    manuscript = _manuscript(tmp_path, "bibliography: refs.bib\ncsl: typo-name.csl")
    out = tmp_path / "typo.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=out, preset="zh-academic", check_md=False,
    ))
    assert result.returncode != 0
    assert "gate.csl.missing" in {d.code for d in result.diagnostics}, result.errors
    assert not out.exists()


def test_case_variant_duplicate_keys_are_reported(tmp_path: Path) -> None:
    """Alpha 与 alpha 是同一个键：底层引擎把 id 折小写存、上层按原样查，
    不判重就会静默指错条目。预检与导出（关预检）两条路都要拦下。"""
    from md_to_word.transform.biblio import bibliography_problem

    variant_bib = (
        "@article{Alpha, author={A One}, title={First}, year={2020}}\n"
        "@article{alpha, author={B Two}, title={Second}, year={2021}}\n"
    )
    assert bibliography_problem(variant_bib, "zh")
    (tmp_path / "refs.bib").write_text(variant_bib, encoding="utf-8")
    manuscript = _manuscript(tmp_path, "bibliography: refs.bib")
    out = tmp_path / "variant.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=out, preset="zh-academic", check_md=False,
    ))
    assert result.returncode != 0
    assert "gate.bib.json" in {d.code for d in result.diagnostics}, result.errors
    assert not out.exists()


def test_a_note_style_is_a_preflight_error(tmp_path: Path) -> None:
    """note 类样式导出期会被能力门拒；预检必须先拦下，不能放行一份导不出的稿。"""
    (tmp_path / "refs.bib").write_text(BIB, encoding="utf-8")
    (tmp_path / "note.csl").write_text(
        '<style xmlns="http://purl.org/net/xbiblio/csl" version="1.0" class="note">'
        '<info><title>probe</title><id>probe</id>'
        '<updated>2024-01-01T00:00:00+00:00</updated></info>'
        '<citation><layout><text variable="title"/></layout></citation>'
        '<bibliography><layout><text variable="title"/></layout></bibliography>'
        '</style>',
        encoding="utf-8",
    )
    manuscript = _manuscript(tmp_path, "bibliography: refs.bib\ncsl: note.csl")
    report = validate_manuscript(manuscript, spec_path=PRESET)
    assert not report.valid
    assert "gate.csl.unsupported" in _codes(report), report.errors
