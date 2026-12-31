"""严格 HTML 表格子集：模型、诊断、Word 结构与内容守恒。"""

from __future__ import annotations

from pathlib import Path
from zipfile import ZipFile

from lxml import etree
import pytest

from md_to_word.model.document import Table, TableCell, Text
from md_to_word.model.reader import MarkdownError, read_markdown
from md_to_word.model.html_table import HTML_TABLE_EXAMPLE, HTML_TABLE_EXAMPLE_EN
from md_to_word.config import looks_chinese
from md_to_word.pipeline import ExportOptions, run_export_pipeline
from md_to_word.template.builder import build_template
from md_to_word.utils.skill_utils import block_marker_issues, dialect_issues, unknown_shortcode_issues
from md_to_word.validator.check import caption_adjacency_issues, validate_manuscript
from md_to_word.writer import UnsupportedFeature, write_docx

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
REPO_ROOT = Path(__file__).resolve().parents[1]
PRESET = REPO_ROOT / "src" / "md_to_word" / "presets" / "zh-academic.txt"

MERGED = """\
<table>
<thead>
<tr><th rowspan="2">指标</th><th colspan="2">试验组</th><th colspan="2">对照组</th></tr>
<tr><th>均值</th><th>标准差</th><th>均值</th><th>标准差</th></tr>
</thead>
<tbody>
<tr><td>基线</td><td>1.0</td><td>0.20</td><td>1.1</td><td>0.30</td></tr>
<tr><td rowspan="2">随访</td><td>2.0</td><td>0.40</td><td>2.1</td><td>0.50</td></tr>
<tr><td>3.0</td><td>0.60</td><td>3.1</td><td>0.70</td></tr>
</tbody>
</table>
"""


def _table(source: str) -> Table:
    block = read_markdown(source).blocks[0]
    assert isinstance(block, Table)
    return block


def _cell_text(cell: TableCell | None) -> str:
    assert cell is not None
    parts: list[str] = []
    for node in cell.inlines:
        if hasattr(node, "value"):
            parts.append(node.value)
        elif hasattr(node, "children"):
            parts.append("".join(getattr(ch, "value", "") for ch in node.children))
    return "".join(parts)


def test_html_table_becomes_one_rectangular_model_with_anchor_spans() -> None:
    table = _table(MERGED)
    assert len(table.header) == 2
    assert len(table.rows) == 3
    assert all(len(row) == 5 for row in [*table.header, *table.rows])

    indicator = table.header[0][0]
    assert indicator is not None
    assert (indicator.rowspan, indicator.colspan) == (2, 1)
    assert table.header[1][0] is None  # 被 rowspan 覆盖的逻辑格

    arms = table.header[0][1]
    assert arms is not None and arms.colspan == 2
    assert table.header[0][2] is None

    followup = table.rows[1][0]
    assert followup is not None and followup.rowspan == 2
    assert table.rows[2][0] is None


def test_header_inference_and_br_and_inline_markdown_inside_cells() -> None:
    table = _table(
        "<table>\n"
        "<tr><th>A</th><th>B</th></tr>\n"
        "<tr><td>**粗体**<br>第二行</td><td>[@smith2024]</td></tr>\n"
        "<tr><td>R&amp;D</td><td>$x^2$</td></tr>\n"
        "</table>\n"
    )
    assert len(table.header) == 1
    assert len(table.rows) == 2
    first = table.rows[0][0]
    assert first is not None
    kinds = [type(node).__name__ for node in first.inlines]
    assert kinds == ["Strong", "LineBreak", "Text"]
    assert _cell_text(table.rows[1][0]) == "R&D"
    assert any(type(node).__name__ == "Math" for node in table.rows[1][1].inlines)


def test_html_cell_literal_lt_is_escaped_and_parse_error_explains_it(tmp_path: Path) -> None:
    table = _table(
        "<table>\n<tr><th>H</th></tr>\n"
        "<tr><td>$x &lt; y$</td></tr>\n"
        "<tr><td>`a &lt; b`</td></tr>\n"
        "</table>\n"
    )
    assert table.rows[0][0].inlines[0].latex == "x < y"
    assert table.rows[1][0].inlines[0].value == "a < b"

    with pytest.raises(MarkdownError) as caught:
        read_markdown("<table>\n<tr><td>$x<y$</td></tr>\n</table>\n")
    assert caught.value.code == "reader.html_table.tag"
    manuscript = tmp_path / "lt.md"
    manuscript.write_text("# 标题\n\n<table>\n<tr><td>$x<y$</td></tr>\n</table>\n", encoding="utf-8")
    message = validate_manuscript(manuscript, lang="zh").diagnostics[0].message
    assert "&lt;" in message


def test_headerless_table_has_no_inferred_header() -> None:
    table = _table("<table><tr><td>`A  B`</td><td>B</td></tr></table>")
    assert table.header == []
    assert len(table.rows) == 1
    assert table.rows[0][0].inlines[0].value == "A  B"  # 行内代码里的空白不被 HTML 折叠

    longer = _table("<table><tr><td>``A  `  B``</td></tr></table>")
    assert longer.rows[0][0].inlines[0].value == "A  `  B"


def test_html_table_markup_does_not_change_language_detection() -> None:
    assert looks_chinese("# 标题\n\n" + MERGED)


@pytest.mark.parametrize("example", [HTML_TABLE_EXAMPLE, HTML_TABLE_EXAMPLE_EN])
def test_contract_example_is_a_valid_merged_table(example: str) -> None:
    table = _table(example)
    assert len(table.header) == 2 and len(table.header[0]) == 3
    assert table.header[0][0].rowspan == 2
    assert table.header[0][1].colspan == 2


@pytest.mark.parametrize(
    ("source", "code"),
    [
        ("<table>\n<tr><td colspan=\"0\">x</td></tr>\n</table>", "reader.html_table.span"),
        ("<table>\n<tr><td rowspan=\"1\" rowspan=\"2\">x</td></tr>\n</table>",
         "reader.html_table.attr_duplicate"),
        ("<table>\n<tr><td style=\"color:red\">x</td></tr>\n</table>", "reader.html_table.attr"),
        ("<table class=\"x\">\n<tr><td>x</td></tr>\n</table>", "reader.html_table.no_attr"),
        ("<table>\n<tr><td><b>x</b></td></tr>\n</table>", "reader.html_table.tag"),
        ("<table>\n<thead></thead>\n<tbody><tr><td>x</td></tr></tbody>\n</table>", "reader.html_table.empty_section"),
        ("<table>\n<tr><td>x</td></tr>\n<tr><td>y</td><td>z</td></tr>\n</table>", "reader.html_table.gap"),
        ("<table>\n<thead><tr><th rowspan=\"2\">x</th></tr></thead>\n<tbody><tr><td>y</td></tr></tbody>\n</table>", "reader.html_table.header_span"),
        ("<table>\n<tr><td rowspan=\"3\">x</td></tr>\n</table>", "reader.html_table.span_bounds"),
        ("<table>\n<tr><th>x</th><td>y</td></tr>\n</table>", "reader.html_table.mixed_row"),
        ("<table>\n<tr><td rowspan=\"2\" colspan=\"2\">A</td><td>X</td></tr>\n<tr><td rowspan=\"2\">B</td></tr>\n<tr><td colspan=\"3\">C</td></tr>\n</table>", "reader.html_table.overlap"),
        ("<table>\n<tr><td>x</tr>\n</table>", "reader.html_table.close"),
        ("<table>\n<tr><td>x</td></tr>\n", "reader.html_table.unclosed"),
    ],
)
def test_bad_html_table_is_a_structural_error(source: str, code: str) -> None:
    with pytest.raises(MarkdownError) as caught:
        read_markdown(source)
    assert caught.value.code == code


def test_frontmatter_is_included_in_html_table_error_line_for_all_entry_points(
    tmp_path: Path,
) -> None:
    source = "---\ncrossref: {}\n---\n\n# 中文标题\n\n<table>\n<tr><td colspan=\"0\">x</td></tr>\n</table>\n"
    manuscript = tmp_path / "front.md"
    manuscript.write_text(source, encoding="utf-8")

    with pytest.raises(MarkdownError) as caught:
        read_markdown(source)
    assert caught.value.line == 8
    assert "at line 8" in str(caught.value)

    report = validate_manuscript(manuscript, lang="zh")
    error = next(d for d in report.diagnostics if d.code == "gate.table.html")
    assert error.line == 8

    result = run_export_pipeline(ExportOptions(
        input_path=manuscript,
        output_path=tmp_path / "front.docx",
        format_path=PRESET,
        check_md=False,
        lang="zh",
    ))
    assert result.returncode == 1
    diagnostic = next(d for d in result.diagnostics if d.code == "pipeline.markdown_error")
    assert diagnostic.line == 8


def test_malformed_pipe_table_fails_cleanly_without_preflight(tmp_path: Path) -> None:
    source = "# 中文标题\n\n中文正文。\n\n| A | B |\n|---|---|\n| x | y | z |\n"
    with pytest.raises(MarkdownError) as caught:
        read_markdown(source)
    assert caught.value.code == "reader.table_column_count"
    assert caught.value.line == 7

    manuscript = tmp_path / "bad-pipe.md"
    manuscript.write_text(source, encoding="utf-8")
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript,
        output_path=tmp_path / "bad-pipe.docx",
        format_path=PRESET,
        check_md=False,
        lang="zh",
    ))
    assert result.returncode == 1
    diagnostic = next(d for d in result.diagnostics if d.code == "pipeline.markdown_error")
    assert diagnostic.line == 7
    assert "3" in diagnostic.message and "2" in diagnostic.message


def test_writer_rejects_a_manually_constructed_ragged_table_cleanly(tmp_path: Path) -> None:
    template = tmp_path / "template.docx"
    build_template(PRESET.read_text(encoding="utf-8"), template)
    model = read_markdown("# 中文标题\n")
    model.blocks = [Table(rows=[[
        TableCell((Text("甲"),)), TableCell((Text("乙"),)),
    ], [TableCell((Text("丙"),))]])]
    with pytest.raises(UnsupportedFeature) as caught:
        write_docx(model, template, tmp_path / "ragged.docx", lang="zh", doc_lang="zh")
    assert "第 2 行" in str(caught.value)


def test_validation_shares_the_same_diagnostics_and_does_not_duplicate_html_dialect_error(
    tmp_path: Path,
) -> None:
    source = tmp_path / "bad.md"
    source.write_text("# 标题\n\n<table>\n<tr><td colspan=\"2\" style=\"x\">A</td></tr>\n</table>\n", encoding="utf-8")
    report = validate_manuscript(source, lang="zh")
    codes = [d.code for d in report.diagnostics]
    assert "gate.table.html" in codes
    assert "gate.tag.unsupported_syntax" not in codes
    error = next(d for d in report.diagnostics if d.code == "gate.table.html")
    assert error.line == 4
    assert "style" in error.message and "rowspan" in error.message


def test_all_disallowed_cell_attributes_are_reported_together(tmp_path: Path) -> None:
    source = tmp_path / "attrs.md"
    source.write_text(
        "# 标题\n\n<table>\n"
        '<tr><td class="align-bottom" style="vertical-align: bottom">A</td></tr>\n'
        "</table>\n",
        encoding="utf-8",
    )
    report = validate_manuscript(source, lang="zh")
    assert not report.valid
    errors = [d for d in report.diagnostics if d.code == "gate.table.html"]
    assert len(errors) == 1
    assert "class" in errors[0].message and "style" in errors[0].message
    assert "format.txt" in errors[0].message and "单元格垂直底端" in errors[0].message


def test_valid_html_table_keeps_capability_detection_and_cell_language_checks(tmp_path: Path) -> None:
    valid = tmp_path / "valid.md"
    valid.write_text(
        "# 标题\n\n%% 表格题注 表 1 示例\n\n" + MERGED + "\n%% 表注 注：示例。\n",
        encoding="utf-8",
    )
    report = validate_manuscript(valid, lang="zh")
    assert report.valid, report.errors
    assert not any(d.code == "gate.table.html" for d in report.diagnostics)
    assert not any(d.code == "gate.caption.adjacency" for d in report.diagnostics)
    assert caption_adjacency_issues(
        "<table>\n<tr><td>A</td></tr>\n</table>\n\n%% 表格题注 表 1 表下题注\n",
        "zh",
    ) == []
    assert caption_adjacency_issues(
        "<table>\n<tr><td>A</td></tr></table>\n\n%% 表格题注 表 1 紧凑表尾\n",
        "zh",
    ) == []

    bad_cell = tmp_path / "bad-cell.md"
    bad_cell.write_text(
        "# 标题\n\n<table>\n<tr><td>==高亮==</td></tr>\n</table>\n",
        encoding="utf-8",
    )
    assert dialect_issues(bad_cell.read_text(encoding="utf-8"))


def test_caption_may_sit_directly_above_html_table(tmp_path: Path) -> None:
    source = tmp_path / "caption.md"
    source.write_text(
        "# 中文标题\n\n正文。\n\n%% 表格题注 **表 1** 示例\n"
        "<table>\n<tr><th>A</th><th>B</th></tr>\n<tr><td>1</td><td>2</td></tr>\n</table>\n",
        encoding="utf-8",
    )
    report = validate_manuscript(source, lang="zh")
    assert report.valid, report.errors
    assert not any(d.code == "gate.style_line.invalid" for d in report.diagnostics)


def test_html_cells_cannot_hide_block_markers_or_unknown_shortcodes() -> None:
    valid_table = "<table>\n<tr><th>A</th></tr>\n<tr><td>{}</td></tr>\n</table>\n"
    assert block_marker_issues(valid_table.format("{{< pagebreak >}}"), "zh")
    assert unknown_shortcode_issues(valid_table.format("{{< surprise >}}")) == [(3, "surprise")]


def test_writer_emits_native_word_merges_without_duplicate_cell_content(tmp_path: Path) -> None:
    template = tmp_path / "template.docx"
    build_template(PRESET.read_text(encoding="utf-8"), template)
    out = tmp_path / "merged.docx"
    write_docx(
        read_markdown(MERGED), template, out,
        repeat_header=True, no_row_split=True, lang="zh", doc_lang="zh",
    )

    with ZipFile(out) as archive:
        root = etree.fromstring(archive.read("word/document.xml"))
        styles = etree.fromstring(archive.read("word/styles.xml"))
    table = root.find(f".//{W}tbl")
    assert table is not None
    assert len(table.findall(f"{W}tblGrid/{W}gridCol")) == 5
    word_rows = table.findall(f"{W}tr")
    assert len(word_rows) == 5
    assert len(table.findall(f"{W}tr/{W}trPr/{W}tblHeader")) == 2
    assert len(table.findall(f".//{W}cantSplit")) == 5

    first_row = word_rows[0].findall(f"{W}tc")
    assert [tc.find(f"{W}tcPr/{W}gridSpan").get(f"{W}val")
            if tc.find(f"{W}tcPr/{W}gridSpan") is not None else "1" for tc in first_row] == ["1", "2", "2"]
    indicator = first_row[0].find(f"{W}tcPr/{W}vMerge")
    assert indicator is not None and indicator.get(f"{W}val") == "restart"
    continuation = word_rows[1].findall(f"{W}tc")[0].find(f"{W}tcPr/{W}vMerge")
    assert continuation is not None and continuation.get(f"{W}val", "continue") == "continue"

    followup = word_rows[3].findall(f"{W}tc")[0].find(f"{W}tcPr/{W}vMerge")
    assert followup is not None and followup.get(f"{W}val") == "restart"
    assert word_rows[4].findall(f"{W}tc")[0].find(f"{W}tcPr/{W}vMerge") is not None

    # Word 不把 wholeTable 的 vAlign 继承到合并锚点，写出器必须直接写。
    assert first_row[0].find(f"{W}tcPr/{W}vAlign").get(f"{W}val") == "center"
    assert word_rows[3].findall(f"{W}tc")[0].find(f"{W}tcPr/{W}vAlign").get(f"{W}val") == "center"

    # 合并锚点只写一份；被覆盖格只保留 Word 必需的 vMerge continuation。
    texts = [t.text for t in table.findall(f".//{W}t") if t.text]
    assert texts.count("指标") == 1
    assert texts.count("试验组") == 1
    assert texts.count("随访") == 1
    header_style_id = next(
        s.get(f"{W}styleId") for s in styles.findall(f"{W}style")
        if s.find(f"{W}name") is not None and s.find(f"{W}name").get(f"{W}val") == "Table Header Cell"
    )
    used_styles = [s.get(f"{W}val") for s in table.findall(f".//{W}pPr/{W}pStyle")]
    assert used_styles.count(header_style_id) == 7  # 两行表头里的 7 个锚点

    # 合并组不注入隐式分页约束：是否跨页由 Word 按实际版面决定。
    assert word_rows[3].find(f".//{W}p/{W}pPr/{W}keepNext") is None
    assert word_rows[4].find(f".//{W}p/{W}pPr/{W}keepNext") is None


@pytest.mark.parametrize("span", [2, 13])
def test_vertical_spans_do_not_inject_hidden_pagination_constraints(
    tmp_path: Path, span: int,
) -> None:
    template = tmp_path / "template.docx"
    build_template(PRESET.read_text(encoding="utf-8"), template)
    rows = [f'<tr><td rowspan="{span}">合并组</td><td>0</td></tr>']
    rows.extend(f"<tr><td>{i}</td></tr>" for i in range(1, span))
    model = read_markdown("<table>\n" + "\n".join(rows) + "\n</table>\n")
    out = tmp_path / f"span-{span}.docx"
    write_docx(model, template, out, lang="zh", doc_lang="zh")
    with ZipFile(out) as archive:
        root = etree.fromstring(archive.read("word/document.xml"))
    assert root.find(f".//{W}tbl//{W}keepNext") is None


def test_merged_column_widths_are_summed_from_logical_columns(tmp_path: Path) -> None:
    template = tmp_path / "template.docx"
    build_template(PRESET.read_text(encoding="utf-8"), template)
    table = _table("<table><tr><td colspan=\"2\">A</td><td>B</td></tr></table>")
    table.widths = [1.0, 2.0, 1.0]
    out = tmp_path / "widths.docx"
    model = read_markdown("# 标题\n")
    model.blocks = [table]
    write_docx(model, template, out, lang="zh", doc_lang="zh")
    with ZipFile(out) as archive:
        root = etree.fromstring(archive.read("word/document.xml"))
    tbl = root.find(f".//{W}tbl")
    grid = [int(col.get(f"{W}w")) for col in tbl.findall(f"{W}tblGrid/{W}gridCol")]
    widths = [int(tc.find(f"{W}tcPr/{W}tcW").get(f"{W}w")) for tc in tbl.findall(f".//{W}tc")]
    assert widths[0] == grid[0] + grid[1]
    assert widths[1] == grid[2]


def test_headerless_html_table_disables_word_first_row_styling(tmp_path: Path) -> None:
    template = tmp_path / "template.docx"
    build_template(PRESET.read_text(encoding="utf-8"), template)
    out = tmp_path / "headerless.docx"
    write_docx(
        read_markdown("<table><tr><td>A</td><td>B</td></tr></table>\n"),
        template, out, lang="zh", doc_lang="zh",
    )
    with ZipFile(out) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
        styles = archive.read("word/styles.xml").decode("utf-8")
    assert 'w:firstRow="0"' in xml
    assert "TableHeaderCell" not in xml
    assert "Table Header Cell" not in styles


def test_end_to_end_export_preserves_all_merged_cell_numbers(tmp_path: Path) -> None:
    manuscript = tmp_path / "merged.md"
    manuscript.write_text("# 标题\n\n" + MERGED, encoding="utf-8")
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript,
        output_path=tmp_path / "merged.docx",
        format_path=PRESET,
        lang="zh",
    ))
    assert result.returncode == 0, result.errors

    # 同时覆盖历史遗留的 `for n in table_cell` 访问路径：每格都必须是锚点对象。
    doc = read_markdown(manuscript.read_text(encoding="utf-8"))
    table = next(block for block in doc.blocks if isinstance(block, Table))
    assert all(cell is None or isinstance(cell, TableCell)
               for row in [*table.header, *table.rows] for cell in row)
