"""文献库与 CSL 的错误路径：每个失败都要有稳定诊断，而不是 traceback 或静默回退。

这些路径在代码里已经存在，但过去没有测试；缺一条，预检与导出就可能一个报错、
一个悄悄换默认样式，用户从成品上看不出来。
"""

from __future__ import annotations

from pathlib import Path

import pytest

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


def test_builtin_csl_lookup_is_exact_and_platform_independent() -> None:
    from md_to_word.config import resolve_builtin_csl

    assert resolve_builtin_csl("apa.csl").name == "apa.csl"
    assert resolve_builtin_csl("APA.csl") is None
    assert resolve_builtin_csl("apa") is None
    assert resolve_builtin_csl("../apa.csl") is None


def test_invalid_yaml_without_preflight_fails_explicitly(tmp_path: Path) -> None:
    """底层调用跳过预检时，坏 YAML 不能静默退回默认 CSL。"""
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


def test_an_unknown_csl_name_is_a_gate_error(tmp_path: Path) -> None:
    (tmp_path / "refs.bib").write_text(BIB, encoding="utf-8")
    report = validate_manuscript(
        _manuscript(tmp_path, "bibliography: refs.bib\ncsl: missing.csl"),
        spec_path=PRESET,
    )
    assert not report.valid
    bad = next(d for d in report.diagnostics if d.code == "gate.csl.not_builtin")
    assert bad.line == 3, bad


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


def test_blocking_citation_and_yaml_findings_carry_structured_lines(tmp_path: Path) -> None:
    bare = validate_manuscript(
        _manuscript(tmp_path, "unknown_key: value", "# 一\n\n正文 [@a]。"),
        spec_path=PRESET,
    )
    by_code = {d.code: d for d in bare.diagnostics}
    assert by_code["gate.citation.no_bibliography"].line == 7
    assert by_code["gate.yaml.unknown"].line == 2


def test_an_unclosed_bibtex_entry_is_blocked_with_its_line(tmp_path: Path) -> None:
    (tmp_path / "refs.bib").write_text(
        "@article{a,\n  author={One, A},\n  title={Alpha, year={2020}}\n",
        encoding="utf-8",
    )
    report = validate_manuscript(
        _manuscript(tmp_path, "bibliography: refs.bib", "正文 [@a]。"),
        spec_path=PRESET,
    )
    assert not report.valid
    assert "gate.bib.invalid" in _codes(report), report.errors
    assert any("a" in error and "1" in error for error in report.errors), report.errors


@pytest.mark.parametrize(
    ("source", "line"),
    [
        ("@article{a,\n  author={One, A},\n  title {Alpha},\n  year={2020}\n}\n", 3),
        ('@article{a,\n  author={One, A},\n  title="Alpha,\n  year={2020}\n}\n', 1),
    ],
)
def test_malformed_bibtex_fields_are_not_silently_dropped(
    tmp_path: Path, source: str, line: int,
) -> None:
    """少了 `=` 或引号没收口时，不能带着缺标题/错误值继续导出。"""
    (tmp_path / "refs.bib").write_text(source, encoding="utf-8")
    report = validate_manuscript(
        _manuscript(tmp_path, "bibliography: refs.bib", "正文 [@a]。"),
        spec_path=PRESET,
    )
    assert not report.valid
    bad = next(d for d in report.diagnostics if d.code == "gate.bib.invalid")
    assert bad.file and bad.file.endswith("refs.bib")
    assert bad.line == line, bad
    assert "a" in bad.message and str(line) in bad.message, bad.message


def test_parenthesized_bibtex_allows_parentheses_inside_quoted_values() -> None:
    from md_to_word.transform.biblio import load_bibliography

    data = load_bibliography(
        '@article(a,\n'
        '  title = "Half-open interval [0, 1)",\n'
        '  author = {Doe, Jane},\n'
        '  year = {2020}\n'
        ')\n',
        "en",
    )
    assert data.problem is None, data.problem
    assert data.keys == {"a"}
    assert data.entries[0]["title"] == "Half-open interval [0, 1)"


def test_bibtex_entry_delimiters_inside_percent_comments_are_ignored() -> None:
    from md_to_word.transform.biblio import load_bibliography

    data = load_bibliography(
        '@article(a,\n'
        '  title = {Valid title}, % comment with a closing )\n'
        '  author = {Doe, Jane},\n'
        '  year = {2020}\n'
        ')\n',
        "en",
    )
    assert data.problem is None, data.problem
    assert data.entries[0]["title"] == "Valid title"


def test_duplicate_bibliography_keys_are_reported(tmp_path: Path) -> None:
    (tmp_path / "refs.bib").write_text(BIB + BIB, encoding="utf-8")
    report = validate_manuscript(
        _manuscript(tmp_path, "bibliography: refs.bib"), spec_path=PRESET,
    )
    assert not report.valid
    assert any("重复" in error or "duplicate" in error.lower() for error in report.errors)


@pytest.mark.parametrize("written", ["private.csl", "./private.csl", "styles/private.csl"])
def test_external_csl_files_and_paths_are_rejected_in_preflight(
    tmp_path: Path, written: str,
) -> None:
    """产品路径只认包内内置样式；本地文件即使存在也不进入引擎。"""
    (tmp_path / "refs.bib").write_text(BIB, encoding="utf-8")
    (tmp_path / "private.csl").write_text(
        '<style xmlns="http://purl.org/net/xbiblio/csl" version="1.0" class="in-text">'
        '<info><title>private</title><id>private</id></info>'
        '<citation><layout><text variable="title"/></layout></citation>'
        '<bibliography><layout><text variable="title"/></layout></bibliography></style>',
        encoding="utf-8",
    )
    (tmp_path / "styles").mkdir()
    (tmp_path / "styles" / "private.csl").write_text(
        (tmp_path / "private.csl").read_text(encoding="utf-8"), encoding="utf-8"
    )
    report = validate_manuscript(
        _manuscript(tmp_path, f"bibliography: refs.bib\ncsl: {written}"),
        spec_path=PRESET,
    )
    assert not report.valid
    assert "gate.csl.not_builtin" in _codes(report), report.errors


def test_external_csl_without_preflight_fails_instead_of_falling_back(tmp_path: Path) -> None:
    """关闭预检时 CSL 写错名：硬失败，不许无声回退默认样式。

    回退会印出错误的引用体例且不留痕——静默错路径。预检开着时由
    gate.csl.not_builtin 拦截；这里锁的是预检关着的另一条路。
    """
    (tmp_path / "refs.bib").write_text(BIB, encoding="utf-8")
    (tmp_path / "private.csl").write_text(
        '<style xmlns="http://purl.org/net/xbiblio/csl" version="1.0" class="in-text">'
        '<info><title>private</title><id>private</id></info>'
        '<citation><layout><text variable="title"/></layout></citation>'
        '<bibliography><layout><text variable="title"/></layout></bibliography></style>',
        encoding="utf-8",
    )
    manuscript = _manuscript(tmp_path, "bibliography: refs.bib\ncsl: private.csl")
    out = tmp_path / "typo.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=out, preset="zh-academic", check_md=False,
    ))
    assert result.returncode != 0
    assert "gate.csl.not_builtin" in {d.code for d in result.diagnostics}, result.errors
    assert not out.exists()


def test_invalid_csl_name_fails_even_without_references_or_preflight(tmp_path: Path) -> None:
    """未使用的 csl: 同样是非法输入，不因没有引文或关闭预检而静默放过。"""
    manuscript = _manuscript(tmp_path, "csl: private.csl", "# 一\n\n正文。\n")
    out = tmp_path / "paper.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=out, preset="zh-academic", check_md=False,
    ))
    assert result.returncode != 0
    assert "gate.csl.not_builtin" in {d.code for d in result.diagnostics}, result.errors
    assert not out.exists()


def test_builtin_csl_name_cannot_be_shadowed_by_a_local_file(tmp_path: Path) -> None:
    """稿件目录里放一个坏的同名 apa.csl，解析仍必须命中包内受测样式。"""
    (tmp_path / "refs.bib").write_text(BIB, encoding="utf-8")
    (tmp_path / "apa.csl").write_text("<style>broken local decoy", encoding="utf-8")
    manuscript = _manuscript(
        tmp_path,
        "bibliography: refs.bib\ncsl: apa.csl",
        "# 一 引言\n\n正文 [@alpha]。\n\n%% 参考文献标题 参考文献\n",
    )
    report = validate_manuscript(manuscript, spec_path=PRESET)
    assert report.valid, report.errors

    out = tmp_path / "paper.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=out, format_path=PRESET, lang="zh",
    ))
    assert result.ok, result.errors
    assert out.is_file()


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
    assert "gate.bib.invalid" in {d.code for d in result.diagnostics}, result.errors
    assert not out.exists()


def test_casefold_only_variants_are_not_duplicate_keys(tmp_path: Path) -> None:
    """引擎用 lower() 归一化：`Straße` 与 `STRASSE` 是两个键，不能被 casefold 误判重。"""
    from md_to_word.transform.biblio import bibliography_problem

    bib = (
        "@article{Straße, author={A One}, title={First}, year={2020}}\n"
        "@article{STRASSE, author={B Two}, title={Second}, year={2021}}\n"
    )
    assert bibliography_problem(bib, "zh") is None


def test_missing_reference_title_fails_export_even_without_preflight(
    tmp_path: Path,
) -> None:
    """关闭预检也不能把「文献条目无处安放」写成成功：写出器是最后一道。"""
    (tmp_path / "refs.bib").write_text(BIB, encoding="utf-8")
    manuscript = tmp_path / "paper.md"
    manuscript.write_text(
        "---\nbibliography: refs.bib\n---\n\n# 一\n\n正文 [@alpha]。\n\n# 参考文献\n",
        encoding="utf-8",
    )
    out = tmp_path / "paper.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=out, preset="zh-academic", check_md=False,
    ))
    assert result.returncode != 0, result.warnings
    assert not out.exists()
    assert any("参考文献标题" in message for message in result.errors), result.errors


def test_reference_titles_only_use_the_style_line(tmp_path: Path) -> None:
    """文献插点只认 `%% 参考文献标题`：`#` 标题及其变体都不再算抬头。"""
    (tmp_path / "refs.bib").write_text(BIB, encoding="utf-8")

    def codes(body: str) -> set[str]:
        manuscript = _manuscript(
            tmp_path, "bibliography: refs.bib", body=body
        )
        report = validate_manuscript(manuscript, spec_path=PRESET)
        return _codes(report)

    for heading in (
        "# 参考文献",
        "# **参考文献**",
        "# 参考文献 #",
        "# 参考`不要这条`文献",
    ):
        assert "gate.bib.title_missing" in codes(
            f"正文 [@alpha]。\n\n{heading}\n"
        ), heading

    styled = "正文 [@alpha]。\n\n%% 参考文献标题 参考文献\n"
    assert "gate.bib.title_missing" not in codes(styled)
