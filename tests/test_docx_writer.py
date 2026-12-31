"""模型 → OOXML 的写出器。

验收方式是对产物本身下断言：读 `word/document.xml`，检查结构、样式与编号
样式序列与全文文本。样式序列一致，说明「哪一段用什么样式」这层判断没有跑偏；
文本一致，说明内容一个字没丢。

能力边界单独测：没实现的结构必须抛 `UnsupportedFeature`，不许静默降级成普通段落。
"""

from __future__ import annotations

import re
import shutil
import zipfile
from pathlib import Path

import pytest

from md_to_word.model.reader import read_markdown
from md_to_word.spec.parser import parse_format
from md_to_word.template.builder import build_template
from md_to_word.writer import UnsupportedFeature, write_docx

REPO_ROOT = Path(__file__).resolve().parents[1]
PRESET = REPO_ROOT / "src" / "md_to_word" / "presets" / "zh-academic.txt"
DEMO = REPO_ROOT / "demo" / "00_quickstart"


def _facts(path: Path) -> tuple[list[str], str]:
    xml = zipfile.ZipFile(path).read("word/document.xml").decode("utf-8")
    styles = re.findall(r'<w:pStyle w:val="([^"]+)"', xml)
    text = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", xml))
    return styles, text


@pytest.fixture()
def template(tmp_path: Path) -> Path:
    out = tmp_path / "template.docx"
    build_template(PRESET.read_text(encoding="utf-8"), out)
    return out


def test_writes_title_block_and_blocks(template: Path, tmp_path: Path) -> None:
    model = read_markdown(
        '%% 文档标题 题目\n\n%% 作者 张三\n\n# 一 引言\n\n正文。\n\n## 1.1 小节\n\n更多正文。\n'
    )
    out = write_docx(model, template, tmp_path / "a.docx")
    styles, text = _facts(out)
    assert styles[:2] == ["Title", "Author"]
    assert "Heading1" in styles
    assert "First Paragraph" in text or "FirstParagraph" in styles


def test_first_paragraph_after_heading_uses_first_paragraph_style(template: Path, tmp_path: Path) -> None:
    model = read_markdown("# 一 引言\n\n第一段。\n\n第二段。\n")
    styles, _ = _facts(write_docx(model, template, tmp_path / "b.docx"))
    assert styles == ["Heading1", "FirstParagraph", "BodyText"]


def test_document_starts_waiting_for_its_first_body_paragraph(template: Path, tmp_path: Path) -> None:
    model = read_markdown("第一段。\n\n第二段。\n")
    styles, _ = _facts(write_docx(model, template, tmp_path / "start-first.docx"))
    assert styles == ["FirstParagraph", "BodyText"]


@pytest.mark.parametrize(
    ("note", "style_id"),
    [
        ("%% 图片题注 图 1", "ImageCaption"),
        ("%% 表格题注 表 1", "TableCaption"),
        ("%% 表注 注", "TableNote"),
    ],
)
def test_exhibit_notes_do_not_change_first_paragraph_state(
    template: Path, tmp_path: Path, note: str, style_id: str,
) -> None:
    model = read_markdown(f"# 一\n\n{note}\n\n正文。\n\n第二段。\n")
    styles, _ = _facts(write_docx(model, template, tmp_path / f"{style_id}.docx"))
    assert styles == ["Heading1", style_id, "FirstParagraph", "BodyText"]


def test_explicit_paragraph_consumes_the_chapter_opening_state(template: Path, tmp_path: Path) -> None:
    model = read_markdown("%% 摘要 摘要\n\n正文。\n")
    styles, _ = _facts(write_docx(model, template, tmp_path / "explicit-first.docx"))
    assert styles == ["Abstract", "BodyText"]


@pytest.mark.parametrize(
    "between",
    [
        "$$a$$",
        "- 项",
        "> 引用",
        "```\nx\n```",
        "{{< pagebreak >}}",
        "{{< toc >}}",
    ],
)
def test_interior_blocks_do_not_open_a_new_chapter_for_first_paragraph(
    template: Path, tmp_path: Path, between: str,
) -> None:
    model = read_markdown(f"# 一\n\n正文。\n\n{between}\n\n第二段。\n")
    styles, _ = _facts(write_docx(model, template, tmp_path / "interior.docx"))
    assert styles[0:2] == ["Heading1", "FirstParagraph"]
    assert styles[-1] == "BodyText"


def test_heading_and_section_break_open_a_new_first_paragraph_scope(
    template: Path, tmp_path: Path,
) -> None:
    model = read_markdown(
        "# 一\n\n- 项\n\n正文。\n\n{{< section 正文 >}}\n\n下一节。\n"
    )
    styles, _ = _facts(write_docx(model, template, tmp_path / "section-first.docx"))
    assert styles == ["Heading1", "BodyText", "FirstParagraph", "FirstParagraph"]


def test_table_header_is_marked_and_cells_use_compact(template: Path, tmp_path: Path) -> None:
    """表头跨页重复只在要求文件写了「跨页重复」时才加——以前无条件加，配置等于没写。"""
    model = read_markdown("| 甲 | 乙 |\n|:--|--:|\n| 1 | 2 |\n")

    out = write_docx(model, template, tmp_path / "c.docx", repeat_header=True)
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
    assert "<w:tbl>" in xml
    assert "tblHeader" in xml, "声明了跨页重复就要标记表头"
    assert xml.count('w:val="Compact"') == 4  # 表头两格 + 数据两格

    out = write_docx(model, template, tmp_path / "d.docx")
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
    assert "tblHeader" not in xml, "没声明就不该重复表头"


def test_plain_separator_leaves_cell_alignment_to_the_style(template: Path, tmp_path: Path) -> None:
    """`|---|` 是「没说」，不是「左对齐」：写死 left 会盖掉「紧凑：居中」。"""
    model = read_markdown("| 甲 | 乙 |\n|---|---|\n| 1 | 2 |\n")
    out = write_docx(model, template, tmp_path / "align.docx")
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")

    assert "<w:jc" not in xml.split("<w:tbl>")[1].split("</w:tbl>")[0], \
        "没写冒号就不该有直接对齐格式"


def test_colon_separator_still_sets_alignment(template: Path, tmp_path: Path) -> None:
    """显式写了冒号就该落成对齐——放宽普通分隔行不能顺手把这条也废掉。"""
    model = read_markdown("| 甲 | 乙 |\n|:--:|--:|\n| 1 | 2 |\n")
    out = write_docx(model, template, tmp_path / "align2.docx")
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
    table = xml.split("<w:tbl>")[1].split("</w:tbl>")[0]

    assert table.count('<w:jc w:val="center"/>') == 2
    assert table.count('<w:jc w:val="right"/>') == 2


def test_code_block_keeps_line_breaks(template: Path, tmp_path: Path) -> None:
    model = read_markdown("```\nline1\nline2\n```\n")
    out = write_docx(model, template, tmp_path / "d.docx")
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
    assert "line1" in xml and "line2" in xml


@pytest.mark.parametrize(
    ("source", "fragment"),
    [
        ("见 [@smith2024]。\n", "文献"),
    ],
)
def test_unsupported_features_fail_loudly(source: str, fragment: str, template: Path, tmp_path: Path) -> None:
    model = read_markdown(source)
    with pytest.raises(UnsupportedFeature, match=fragment):
        write_docx(model, template, tmp_path / "x.docx")


def test_lists_use_real_numbering(template: Path, tmp_path: Path) -> None:
    """编号必须是域而不是字面量，否则 Word 里按退格改不了级别、增删条目不会重编号。"""
    model = read_markdown("- 甲\n- 乙\n\n1. 一\n2. 二\n")
    out = write_docx(model, template, tmp_path / "list.docx")
    package = zipfile.ZipFile(out)
    document = package.read("word/document.xml").decode("utf-8")
    numbering = package.read("word/numbering.xml").decode("utf-8")

    assert document.count("<w:numPr>") == 4
    assert "<w:abstractNum " in numbering and "<w:num " in numbering
    assert 'w:numFmt w:val="bullet"' in numbering
    assert 'w:numFmt w:val="decimal"' in numbering


def test_ordered_list_start_override(template: Path, tmp_path: Path) -> None:
    model = read_markdown("3. 第三\n4. 第四\n")
    out = write_docx(model, template, tmp_path / "start.docx")
    numbering = zipfile.ZipFile(out).read("word/numbering.xml").decode("utf-8")
    assert 'w:startOverride w:val="3"' in numbering


def test_footnotes_are_written_as_a_real_part(template: Path, tmp_path: Path) -> None:
    """脚注不是正文里的上标文字，而是独立的 footnotes.xml 部件。"""
    model = read_markdown("# 一 章节\n\n正文有脚注[^1]。\n\n[^1]: 注释文字。\n")
    out = write_docx(model, template, tmp_path / "fn.docx")
    package = zipfile.ZipFile(out)
    assert "word/footnotes.xml" in package.namelist()

    footnotes = package.read("word/footnotes.xml").decode("utf-8")
    assert 'w:type="separator"' in footnotes, "缺分隔符，脚注区的横线会显示异常"
    assert 'w:type="continuationSeparator"' in footnotes
    assert "注释文字" in footnotes

    document = package.read("word/document.xml").decode("utf-8")
    assert 'w:id="1"' in document and "footnoteReference" in document

    # 能重新打开，说明关系与内容类型都写对了
    from docx import Document as open_docx
    open_docx(str(out))


def test_footnote_inline_code_uses_one_valid_rpr(template: Path, tmp_path: Path) -> None:
    """脚注里的 `**`code`**` 不能产生两个 `<w:rPr>`，rStyle 也要用 styleId。"""
    model = read_markdown(
        "# 一\n\n正文[^1]。\n\n[^1]: **`code`** 与 `plain`，还有[链接](https://example.com)。\n"
    )
    out = write_docx(model, template, tmp_path / "fn-code.docx")
    footnotes = zipfile.ZipFile(out).read("word/footnotes.xml").decode("utf-8")

    assert 'w:rStyle w:val="Verbatim Char"' not in footnotes
    assert 'w:rStyle w:val="VerbatimChar"' in footnotes
    runs = re.findall(r"<w:r>.*?</w:r>", footnotes, re.S)
    assert runs
    assert all(run.count("<w:rPr>") <= 1 for run in runs), footnotes
    # 加粗与等宽落在同一个 rPr 里，而不是一个盖住另一个
    assert any(
        "<w:b/>" in run and 'w:rStyle w:val="VerbatimChar"' in run
        for run in runs
    ), footnotes
    assert "https://example.com" not in footnotes  # 链接地址进关系，不进正文


def _equation_table(xml: str) -> str:
    match = re.search(r"<w:tbl>.*?md2word-equation.*?</w:tbl>", xml, re.S)
    assert match is not None, "编号公式没有落成三栏表"
    return match.group(0)


def test_an_over_long_equation_stays_in_the_three_column_table(
    template: Path, tmp_path: Path,
) -> None:
    """超长公式在中间列内换行，编号仍在右列贴右缘；不再另起一段。"""
    latex = " + ".join("x_{%d}" % i for i in range(1, 80))
    model = read_markdown("# 一\n\n$$%s$$ {#eq-long}\n" % latex)
    out = write_docx(
        model, template, tmp_path / "long.docx",
        equation_number_format="（{n}）",
    )
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
    table = _equation_table(xml)
    cells = re.findall(r"<w:tc>.*?</w:tc>", table, re.S)
    assert len(cells) == 3
    assert "<m:oMathPara" in cells[1], "编号公式没有按独立公式排（单元格里应是 m:oMathPara）"
    assert "（1）" in cells[2], "编号没有进右列"
    assert '<w:jc w:val="right"/>' in cells[2], "右列编号没有右对齐"
    assert "<w:tabs>" not in table, "三栏表不应再依赖制表位"


def test_every_numbered_equation_uses_the_three_column_table(
    template: Path, tmp_path: Path,
) -> None:
    """四种常见公式放进同一份稿子：都落三栏表，编号在右列，公式按独立公式排。"""
    cases = [
        r"\hat{\beta}_{OLS} = \frac{\sum_{i=1}^{n} (x_{i,1} - \bar{x}_1)(y_i - \bar{y})}{\sum_{i=1}^{n} (x_{i,1} - \bar{x}_1)^2} + \frac{\sigma_{\varepsilon}^2}{n}",
        r"f(x \mid \mu, \sigma^2) = \frac{1}{\sqrt{2\pi\sigma^2}} \exp\left(-\frac{(x-\mu)^2}{2\sigma^2}\right) + \int_{0}^{1} g(t)\,dt",
        r"\begin{aligned} Y_{it} &= \alpha_i + \beta_1 X_{1,it} + \beta_2 X_{2,it} + \varepsilon_{it} \\ Z_{it} &= \gamma_0 + \gamma_1 W_{it} + u_{it} \end{aligned}",
        r"\mathbf{A} = \begin{pmatrix} a_{11} & a_{12} \\ a_{21} & a_{22} \end{pmatrix}, \quad \det(\mathbf{A}) = a_{11}a_{22} - a_{12}a_{21}",
    ]
    body = "# 一\n\n" + "\n\n".join(
        "$$%s$$ {#eq-%d}" % (latex, index)
        for index, latex in enumerate(cases, 1)
    )
    model = read_markdown(body)
    out = write_docx(model, template, tmp_path / "equations.docx")
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")

    tables = re.findall(
        r"<w:tbl>(?:(?!</?w:tbl>).)*md2word-equation.*?</w:tbl>", xml, re.S,
    )
    assert len(tables) == len(cases), "不是每条编号公式都落成了三栏表"
    for index, table in enumerate(tables, 1):
        cells = re.findall(r"<w:tc>.*?</w:tc>", table, re.S)
        assert len(cells) == 3
        assert "<m:oMathPara" in cells[1], "编号公式应按独立公式排，而不是行内 m:oMath"
        assert f"（{index}）" in cells[2]
        assert '<w:jc w:val="right"/>' in cells[2]
        assert "<w:tabs>" not in table


def test_adjacent_numbered_equations_do_not_become_one_table(
    template: Path, tmp_path: Path,
) -> None:
    """两个编号公式紧挨着就是两张表；Word 会把相邻的表并成一张，必须垫开。"""
    model = read_markdown("# 一\n\n$$a=1$$ {#eq-a}\n\n$$b=2$$ {#eq-b}\n")
    out = write_docx(model, template, tmp_path / "adj.docx")
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
    assert xml.count("md2word-equation") == 2
    assert "</w:tbl><w:tbl>" not in xml, "两张公式表直接相邻，Word 会并成一张"
    assert re.search(r"</w:tbl><w:p>.*?</w:p><w:tbl>", xml, re.S), "中间没有隔开两张表的段落"


def test_equation_number_cell_uses_the_body_text_size(tmp_path: Path) -> None:
    """16pt 正文的公文预设：编号列要按 16pt 留宽，不能按 docDefaults 的 12pt。"""
    from md_to_word.template.builder import build_template

    preset = REPO_ROOT / "src" / "md_to_word" / "presets" / "zh-gb9704.txt"
    tpl = tmp_path / "gb.docx"
    build_template(preset.read_text(encoding="utf-8"), tpl)
    model = read_markdown("# 一\n\n$$y=x$$ {#eq-gb}\n")
    out = write_docx(model, tpl, tmp_path / "gb-out.docx")
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
    table = _equation_table(xml)
    first_cell = re.search(r"<w:tc>.*?</w:tc>", table, re.S).group(0)
    width = int(re.search(r'w:tcW w:w="(\d+)"', first_cell).group(1))
    assert width >= 1000, f"16pt 的编号列只有 {width} twips，会被折断"


def test_a_table_note_is_kept_with_the_last_row(template: Path, tmp_path: Path) -> None:
    """表注不能单独落到下一页：最后一行要带 `keepNext`，与表注同页。"""
    model = read_markdown(
        "| 甲 | 乙 |\n|:--|--:|\n| 1 | 2 |\n\n%% 表注 注：紧跟在表后。\n"
    )
    out = write_docx(model, template, tmp_path / "note.docx")
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
    table = xml.split("<w:tbl>", 1)[1].split("</w:tbl>", 1)[0]
    last_row = table.rsplit("<w:tr>", 1)[1]
    assert "<w:keepNext/>" in last_row
    assert "注：紧跟在表后。" in xml


def test_toc_depth_follows_the_template_when_not_given(template: Path, tmp_path: Path) -> None:
    """`{{< toc >}}` 不带级数时，收几级由模板声明到几级决定，不是写死 3。"""
    model = read_markdown('---\n---\n\n{{< toc >}}\n\n# 一 引言\n\n正文。\n')
    out = write_docx(model, template, tmp_path / "toc.docx")
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
    assert 'TOC \\o "1-3"' in xml, "预设只声明到三级"


def test_toc_field_and_section_break(template: Path, tmp_path: Path) -> None:
    """目录是 Word 域，分节是挂在 pPr 里的 sectPr——都不是普通段落。"""
    model = read_markdown(
        "{{< toc 2 >}}\n\n{{< section 正文 >}}\n\n# 一 引言\n\n正文。\n"
    )
    roles = parse_format(PRESET.read_text(encoding="utf-8")).section_roles
    out = write_docx(model, template, tmp_path / "sec.docx", section_roles=roles)
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")

    assert "instrText" in xml and "TOC" in xml, "目录必须是域，否则页码不会更新"
    assert xml.count("<w:sectPr") == 2, "分节段落一个 + 文末一个"
    assert '<w:pgNumType w:fmt="decimal" w:start="1"/>' in xml


def test_toc_field_is_dirty_so_word_fills_it_on_open(template: Path, tmp_path: Path) -> None:
    """目录域故意不留缓存结果；`dirty` 让 Word 在打开那一刻自己算出来。

    真 Word 里「打开就是好目录」由 tests/test_toc_render.py 验；这条守住那个标记——
    删掉它以后 OOXML 看着一切正常，用户却要先按 F9 才看得到目录。
    """
    model = read_markdown("{{< toc 2 >}}\n\n# 一 引言\n\n正文。\n")
    out = write_docx(model, template, tmp_path / "toc.docx")
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")

    assert 'w:dirty="true"' in xml


def test_equations_become_omml_with_numbers(template: Path, tmp_path: Path) -> None:
    """公式要写成原生 OMML（Word 里可编辑），编号按出现顺序，交叉引用解析成「式N」。"""
    model = read_markdown(
        '---\ntitle: "t"\ncrossref:\n  eq-prefix: "式"\n---\n\n# 一 引言\n\n'
        "行内 $x+y$。\n\n$$E = mc^2$$ {#eq-a}\n\n由 @eq-a 可知。\n"
    )
    out = write_docx(model, template, tmp_path / "eq.docx")
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")

    # `m:oMathPara` 里包着一条 `m:oMath`；按 `<m:oMath>` / `<m:oMath ...>` 数，别把
    # 容器开始标签也算进去。
    assert len(re.findall(r"<m:oMath[ >]", xml)) == 2, "行内一条 + 显示一条"
    assert "（1）" in xml, "中文稿默认全角括号"
    assert "式（1）" in xml, "交叉引用与公式旁的编号用同一份格式"


def test_english_crossref_prefix_is_literal_and_default_includes_space(
    template: Path, tmp_path: Path,
) -> None:
    def reference(frontmatter: str) -> str:
        model = read_markdown(
            frontmatter
            + '# Method\n\nSee @eq-a.\n\n$$x=1$$ {#eq-a}\n',
            doc_lang="en",
        )
        out = write_docx(
            model, template, tmp_path / f"prefix-{abs(hash(frontmatter))}.docx",
            lang="en", doc_lang="en",
        )
        xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
        return "".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", xml))

    assert "See Equation (1)." in reference("")
    assert "See Eq. (1)." in reference(
        '---\ncrossref:\n  eq-prefix: "Eq. "\n---\n\n'
    )


def test_unnumbered_equation_stands_alone_in_its_paragraph(template: Path, tmp_path: Path) -> None:
    """没有编号时段落里只放公式，并显式写成 `m:oMathPara`（独立公式）。"""
    model = read_markdown("$$E = mc^2$$\n")
    out = write_docx(model, template, tmp_path / "eq.docx")
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")

    paragraph = xml[xml.index("<w:p>") : xml.index("</w:p>") + 6]
    assert "<m:oMath" in paragraph and "<w:tab/>" not in paragraph
    assert 'w:val="center"' in paragraph


def test_adjacent_tables_get_a_separator(template: Path, tmp_path: Path) -> None:
    """两张表紧挨着会被 Word 并成一张：第二张的表头与编号全跟着错位，而且不报错。"""
    model = read_markdown("| 甲 |\n|:--|\n| 1 |\n\n| 乙 |\n|:--|\n| 2 |\n")
    out = write_docx(model, template, tmp_path / "t.docx")
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
    assert "</w:tbl><w:tbl>" not in xml, "相邻的两张表之间要有段落隔开"


def test_equation_numbering_follows_chapters(template: Path, tmp_path: Path) -> None:
    model = read_markdown(
        '---\ntitle: "t"\ncrossref:\n  chapters: true\n---\n\n'
        "# 第一章\n\n$$a$$ {#eq-a}\n\n# 第二章\n\n$$b$$ {#eq-b}\n"
    )
    model.meta.chapters = True
    out = write_docx(model, template, tmp_path / "ch.docx")
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
    assert "（1-1）" in xml and "（2-1）" in xml, "中文稿按章编号默认用短横"


def test_equation_number_format_is_a_plain_template(template: Path, tmp_path: Path) -> None:
    """括号与分隔符不枚举变体：一行模板写什么就是什么，中英文稿都照办。"""
    model = read_markdown('---\ntitle: "t"\ncrossref:\n  chapters: true\n---\n\n# A\n\n$$a$$ {#eq-a}\n')
    out = write_docx(
        model, template, tmp_path / "fmt.docx",
        equation_number_format="[第{c}章 · {n}]",
    )
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
    assert "[第1章 · 1]" in xml


def test_english_manuscript_defaults_to_half_width(template: Path, tmp_path: Path) -> None:
    """默认外观跟稿件语种走：英文稿 (1.1)，不靠命令行开关。"""
    model = read_markdown(
        '---\ntitle: "T"\ncrossref:\n  chapters: true\n---\n\n# Intro\n\n$$a$$ {#eq-a}\n\nSee @eq-a.\n'
    )
    out = write_docx(model, template, tmp_path / "en.docx")
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
    assert "(1.1)" in xml and "Equation (1.1)" in xml


def test_chapter_format_without_chapters_fails_loudly(template: Path, tmp_path: Path) -> None:
    """模板用了 {c} 而稿件没按章编号：当场报错，不产出 （0-1）。"""
    from md_to_word.writer import UnsupportedFeature

    model = read_markdown('---\n---\n\n# 一\n\n$$a$$ {#eq-a}\n')
    with pytest.raises(UnsupportedFeature, match="chapters"):
        write_docx(model, template, tmp_path / "bad.docx", equation_number_format="（{c}-{n}）")


def test_pipeline_needs_no_external_binary(tmp_path: Path) -> None:
    """内化的判据不是"我们也能渲染"，而是"没有任何外部二进制也能渲染"。

    依赖清单里只有纯 Python 包；这条用例跑通，就说明导出链路没偷偷调 pandoc/quarto。
    """
    from md_to_word.pipeline import ExportOptions, run_export_pipeline

    for name in ("hello.md", "format.txt"):
        shutil.copy(DEMO / name, tmp_path / name)
    if (DEMO / "figures").is_dir():
        shutil.copytree(DEMO / "figures", tmp_path / "figures")

    result = run_export_pipeline(
        ExportOptions(input_path=tmp_path / "hello.md", output_path=tmp_path / "out.docx")
    )

    assert result.returncode == 0, result.errors
    assert (tmp_path / "out.docx").exists()
    styles, text = _facts(tmp_path / "out.docx")
    assert "Title" in styles and text


def test_citations_render_and_bibliography_is_appended(template: Path, tmp_path: Path) -> None:
    """引文由 CSL 引擎渲染，文末列表自动生成——作者一个字都不用写。"""
    from tests.citation_helpers import CitationEngine

    bib = tmp_path / "refs.bib"
    bib.write_text(
        "@article{smith2024,\n  author = {Smith, John},\n  title = {A Study},\n"
        "  journal = {Nature},\n  year = {2024},\n}\n",
        encoding="utf-8",
    )
    csl = REPO_ROOT / "src" / "md_to_word" / "resources" / "csl" / "chinese-gb7714-2015-numeric.csl"
    engine = CitationEngine(bib.read_text(encoding="utf-8"), csl)

    model = read_markdown('---\n---\n\n# 一 引言\n\n见 [@smith2024]。\n\n%% 参考文献标题 参考文献\n')
    out = write_docx(model, template, tmp_path / "cite.docx", citations=engine)
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
    text = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", xml))

    assert "[1]" in text, "正文里的引用要渲染成编号"
    assert "SMITH" in text.upper(), "文末要自动生成文献列表"
    assert 'w:val="Bibliography"' in xml, "文献条目要用 Bibliography 样式"


def test_bibtex_to_csl_json_maps_core_fields() -> None:
    from md_to_word.transform.bibtex import parse_bibtex

    entries = parse_bibtex(
        "@article{key1,\n  author = {Zhang, San and Li, Si},\n  title = {T},\n"
        "  journal = {J},\n  year = {2020},\n  pages = {1--9},\n}\n"
    )
    assert entries[0]["type"] == "article-journal"
    assert entries[0]["container-title"] == "J"
    assert entries[0]["issued"] == {"date-parts": [[2020]]}
    assert [a.get("family") for a in entries[0]["author"]] == ["Zhang", "Li"]


def test_nary_keeps_operand_inside(template: Path, tmp_path: Path) -> None:
    """`\\sum_{k} \\beta_k` 的求和号必须把被运算体吃进 `m:e`。

    否则 Word 先画一个空的求和号（带占位框），下限被挤到下一行，整条公式散架。
    """
    model = read_markdown(r"$$Y = \sum_{k} \beta_k X_k$$" + "\n")
    out = write_docx(model, template, tmp_path / "a.docx")
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
    nary = xml[xml.index("<m:nary>") : xml.index("</m:nary>")]
    assert "<m:sub>" in nary and "k" in nary.split("<m:sub>")[1].split("</m:sub>")[0]
    assert "<m:e>" in nary and "<m:sSub>" in nary, "被运算体应落在 m:e 里"


def test_ascii_quotes_become_typographic(template: Path, tmp_path: Path) -> None:
    """中文稿里的 `"…"` 直引号印出来很显眼，与中文排版的习惯不符。"""
    model = read_markdown('---\n---\n\n本文不作"无遗漏变量偏误"的断言。\n')
    out = write_docx(model, template, tmp_path / "a.docx")
    _, text = _facts(out)
    assert "“无遗漏变量偏误”" in text


def test_cjk_citation_gap_is_trimmed(template: Path, tmp_path: Path) -> None:
    """`认知负荷 @key` 里的空格是 Markdown 语法要求，不该印进 Word。"""
    from md_to_word.config import get_csl_dir
    from tests.citation_helpers import CitationEngine

    engine = CitationEngine(
        "@article{smith2024,\n  author={Smith, J.},\n  title={T},\n  year={2024},\n  journal={J}\n}\n",
        get_csl_dir() / "chinese-gb7714-2015-numeric.csl",
    )
    model = read_markdown('---\n---\n\n认知负荷 @smith2024 增加。\n\n%% 参考文献标题 参考文献\n', citation_keys={"smith2024"})
    out = write_docx(model, template, tmp_path / "a.docx", citations=engine)
    _, text = _facts(out)
    assert "认知负荷" in text and "认知负荷 " not in text


def test_citation_gap_is_trimmed_in_the_model() -> None:
    """间隙规则属于读取器：模型里已经去掉，写出器不再按 run 回改。"""
    from md_to_word.model.document import Text

    model = read_markdown(
        '---\n---\n\n认知负荷 @smith2024 增加。\n\n%% 参考文献标题 参考文献\n', citation_keys={"smith2024"}
    )
    first = model.blocks[0].inlines[0]
    assert isinstance(first, Text) and first.value == "认知负荷"

    nested = read_markdown(
        '---\n---\n\n认知负荷 **[@smith2024]** 增加。\n', citation_keys={"smith2024"}
    )
    first = nested.blocks[0].inlines[0]
    assert isinstance(first, Text) and first.value == "认知负荷"


def test_write_docx_requires_doc_lang(template: Path, tmp_path: Path) -> None:
    """模型与参数都没有语言时报错，不按正文猜。"""
    from md_to_word.model.document import Document

    with pytest.raises(ValueError, match="doc_lang is required"):
        write_docx(Document(), template, tmp_path / "no-lang.docx")


def _grid_widths(path: Path) -> list[list[int]]:
    from docx import Document
    from docx.oxml.ns import qn

    doc = Document(path)
    return [
        [int(g.get(qn("w:w"))) for g in t._tbl.tblGrid.findall(qn("w:gridCol"))]
        for t in doc.tables
    ]


def test_separator_dash_lengths_set_column_widths(template: Path, tmp_path: Path) -> None:
    """短横线长短写下的是列宽比例；`:---` 与 `:---:` 只差对齐，不是比例。"""
    model = read_markdown(
        "| 甲 | 乙 | 丙 |\n|:--|:--:|:------|\n| 1 | 2 | 3 |\n"
    )
    out = write_docx(model, template, tmp_path / "a.docx")
    [widths] = _grid_widths(out)
    assert widths[0] == widths[1] < widths[2]
    assert sum(widths) > 0


def test_equal_dashes_leave_the_table_to_the_word_engine(template: Path, tmp_path: Path) -> None:
    """全等 = 没指定，一列都不动，由内容自己决定。"""
    from docx import Document

    model = read_markdown("| 甲 | 乙 |\n|:---|:---:|\n| 1 | 2 |\n")
    out = write_docx(model, template, tmp_path / "a.docx")
    [widths] = _grid_widths(out)
    assert len(set(widths)) == 1
    assert Document(out).tables[0].autofit is True


def test_equation_number_placement_is_configurable(template: Path, tmp_path: Path) -> None:
    """编号默认靠右；要求文件写「公式编号：紧跟」时直接跟在公式后面。"""
    model = read_markdown(r"$$y = ax + b$$ {#eq-a}" + "\n")

    right = write_docx(model, template, tmp_path / "r.docx")
    inline = write_docx(model, template, tmp_path / "i.docx", equation_number_placement="inline")

    right_xml = zipfile.ZipFile(right).read("word/document.xml").decode("utf-8")
    inline_xml = zipfile.ZipFile(inline).read("word/document.xml").decode("utf-8")
    assert 'w:val="right"' in right_xml and "(1)" in right_xml
    assert 'w:val="right"' not in inline_xml, "紧跟时不设右制表位"
    assert "(1)" in inline_xml


def test_bibliography_is_inserted_at_the_references_title(template: Path, tmp_path: Path) -> None:
    """文献列表插在 `%% 参考文献标题` 那一行之后，不是无条件押到文末。

    文献后面接附录、接致谢都是常见结构；押到文末会把附录排到文献列表前面去，
    读起来就是「参考文献」标题下面挂着附录，条目反而在最后。
    """
    from tests.citation_helpers import CitationEngine

    bib = Path(tmp_path) / "refs.bib"
    bib.write_text(
        "@article{smith2024,\n  author = {Smith, John},\n  title = {A Study},\n"
        "  journal = {Nature},\n  year = {2024},\n}\n",
        encoding="utf-8",
    )
    csl = REPO_ROOT / "src" / "md_to_word" / "resources" / "csl" / "chinese-gb7714-2015-numeric.csl"
    engine = CitationEngine(bib.read_text(encoding="utf-8"), csl)

    model = read_markdown(
        "---\n---\n\n# 一 引言\n\n见 [@smith2024]。\n\n%% 参考文献标题 参考文献\n\n# 附录 A 补充\n\n附录正文。\n"
    )
    out = write_docx(model, template, Path(tmp_path) / "cite.docx", citations=engine)
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")

    bib_at = xml.find('w:val="Bibliography"')
    appendix_at = xml.find("附录 A 补充")
    assert bib_at != -1 and appendix_at != -1
    assert bib_at < appendix_at, "文献条目要在附录之前"


def test_table_rows_split_unless_declared(template: Path, tmp_path: Path) -> None:
    """行拆不拆是排版判断：默认交给 Word（允许跨页断行），写了「行不跨页」才钉住。"""
    model = read_markdown("| 甲 | 乙 |\n|:--|--:|\n| 1 | 2 |\n")
    plain = write_docx(model, template, tmp_path / "plain.docx")
    pinned = write_docx(model, template, tmp_path / "pinned.docx", no_row_split=True)

    plain_xml = zipfile.ZipFile(plain).read("word/document.xml").decode("utf-8")
    pinned_xml = zipfile.ZipFile(pinned).read("word/document.xml").decode("utf-8")
    assert "cantSplit" not in plain_xml
    assert pinned_xml.count("cantSplit") == 2, "表头行与数据行都要钉住"


def test_two_exports_are_byte_identical(template: Path, tmp_path: Path) -> None:
    """同一份稿件导出两次，文件要逐字节一致——否则 Git 里每次提交都拖着"没改却变了"的二进制。

    原先档案里靠后处理器钉时间戳，那条通道删掉之后这项保证静默失效；这条测试把它锁回来。
    """
    model = read_markdown("# 一 引言\n\n正文。\n")
    first = write_docx(model, template, tmp_path / "a.docx")
    second = write_docx(model, template, tmp_path / "b.docx")
    assert first.read_bytes() == second.read_bytes()


def test_canonical_opc_packaging_order_and_permissions(template: Path, tmp_path: Path) -> None:
    """条目顺序、时间戳与权限均为固定值：包的布局只取决于内容。"""
    model = read_markdown("# 一 引言\n\n正文。\n")
    doc_path = write_docx(model, template, tmp_path / "opc_test.docx")
    with zipfile.ZipFile(doc_path) as z:
        names = [item.filename for item in z.infolist()]
        assert names[0] == "[Content_Types].xml", "[Content_Types].xml 必须是第一个 entry"
        assert names[1] == "_rels/.rels", "_rels/.rels 必须紧随其后"
        for item in z.infolist():
            assert item.date_time == (1980, 1, 1, 0, 0, 0)
            assert item.external_attr == 0o100644 << 16


def test_a_link_inside_a_footnote_keeps_the_part_well_formed(tmp_path: Path) -> None:
    """脚注正文是拼字符串拼出来的：根元素少声明一个前缀，整份 footnotes.xml 就不是合法 XML。

    超链接用 `r:`、行内公式用 `m:`，而根上只声明过 `w:`——Word 打开会说文件损坏。
    以前没有用例碰「脚注里带链接」，所以这个坏文件能一路产出。
    """
    from lxml import etree

    template = tmp_path / "t.docx"
    build_template(PRESET.read_text(encoding="utf-8"), template)
    out = write_docx(
        read_markdown("# 一\n\n正文[^1]。\n\n[^1]: 见[说明](https://example.com/b)。\n"),
        template,
        tmp_path / "o.docx",
    )

    blob = zipfile.ZipFile(out).read("word/footnotes.xml")
    etree.fromstring(blob)  # 不是合法 XML 就在这里抛
    assert b"hyperlink" in blob


def test_table_caption_stays_with_its_table_without_the_declaration(tmp_path: Path) -> None:
    """题注与表不能分页：这是版式底线，不靠「表格题注」那行写不写「与下段同页」。

    Word 只有「与下段同页」一个方向，所以给这一对里的**前一件**补：表格题注在上，补题注段；
    图片题注在下，补图片段。格式文件没声明时也得补，否则表格题注留在上一页、表格自己翻过去。
    """
    from lxml import etree

    fmt = re.sub(r"(?m)^(表格题注：.*?) 与下段同页$", r"\1",
                 PRESET.read_text(encoding="utf-8"))
    assert "与下段同页" not in fmt.split("表格题注：")[1].splitlines()[0], "格式文件里没去掉，这条测试是空转的"

    template = tmp_path / "t.docx"
    build_template(fmt, template)
    out = write_docx(
        read_markdown("---\n---\n\n%% Table-Caption **表 1** 示例\n\n"
                      "| 列一 | 列二 |\n| --- | --- |\n| 甲 | 乙 |\n"),
        template,
        tmp_path / "o.docx",
    )

    with zipfile.ZipFile(out) as z:
        root = etree.fromstring(z.read("word/document.xml"))
        styles = etree.fromstring(z.read("word/styles.xml"))
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    caption = [
        p for p in root.iterfind(".//w:p", ns)
        if (p.find("w:pPr/w:pStyle", ns) is not None
            and p.find("w:pPr/w:pStyle", ns).get(f"{{{ns['w']}}}val") == "TableCaption")
    ]
    assert caption, "没有找到表格题注段落"
    keep = caption[0].find("w:pPr/w:keepNext", ns)
    assert keep is not None, "表格题注段没有 keepNext"
    ppr = caption[0].find("w:pPr", ns)
    assert list(ppr).index(keep) == 1, "keepNext 必须紧跟 pStyle；追加到末尾 Word 会忽略"

    style = [s for s in styles.iterfind(".//w:style", ns)
             if s.get(f"{{{ns['w']}}}styleId") == "TableCaption"][0]
    assert style.find("w:pPr/w:keepNext", ns) is None, "样式里本来就没有，别把结论说反了"


def test_table_caption_below_keeps_the_last_row_with_caption(tmp_path: Path) -> None:
    from lxml import etree

    template = tmp_path / "t.docx"
    build_template(PRESET.read_text(encoding="utf-8"), template)
    out = write_docx(
        read_markdown(
            "---\n---\n\n| 列一 | 列二 |\n| --- | --- |\n| 甲 | 乙 |\n\n"
            "%% 表格题注 **表 1** 下置题注\n"
        ),
        template,
        tmp_path / "o.docx",
    )
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with zipfile.ZipFile(out) as archive:
        root = etree.fromstring(archive.read("word/document.xml"))
    last_row = root.findall(".//w:tbl/w:tr", ns)[-1]
    keeps = last_row.findall(".//w:pPr/w:keepNext", ns)
    assert keeps and all(k.get(f"{{{ns['w']}}}val") in (None, "1", "true") for k in keeps)


def test_english_toc_placeholder_has_no_chinese(tmp_path: Path) -> None:
    """英文稿件的 `{{< toc >}}` 占位符应使用英文，不应硬编码中文。"""
    en_tpl = tmp_path / "en_tpl.docx"
    build_template((REPO_ROOT / "src" / "md_to_word" / "presets" / "en-nature.txt").read_text(encoding="utf-8"), en_tpl)
    en_out = write_docx(
        read_markdown("---\ntitle: \"Paper\"\n---\n\n{{< toc >}}\n\n# Introduction\n\nBody.\n"),
        en_tpl,
        tmp_path / "en.docx",
    )
    en_xml = zipfile.ZipFile(en_out).read("word/document.xml").decode("utf-8")
    assert not re.search(r"[一-鿿]", en_xml), "英文目录占位符混入了中文"
    assert "table of contents" in en_xml.lower()

    zh_tpl = tmp_path / "zh_tpl.docx"
    build_template(PRESET.read_text(encoding="utf-8"), zh_tpl)
    zh_out = write_docx(
        read_markdown("---\ntitle: \"论文\"\n---\n\n{{< toc >}}\n\n# 引言\n\n正文。\n"),
        zh_tpl,
        tmp_path / "zh.docx",
    )
    zh_xml = zipfile.ZipFile(zh_out).read("word/document.xml").decode("utf-8")
    assert "打开文档后目录会自动生成" in zh_xml


def test_footnote_cjk_citation_and_crossref_gaps_are_trimmed(template: Path, tmp_path: Path) -> None:
    """脚注区与正文共用同一条中文间隙规则。

    脚注区是手工拼的 XML（``_run_xml``），此前没有节点层修剪，
    「认知负荷 [1]」里的空格会原样印出。西文行文的空格是本意，不得误伤。
    """
    import zipfile

    from lxml import etree

    from md_to_word.config import get_csl_dir
    from tests.citation_helpers import CitationEngine

    def footnote_text(md: str) -> str:
        engine = CitationEngine(
            "@article{smith2024,\n  author={Smith, J.},\n  title={T},\n  year={2024},\n  journal={J}\n}\n",
            get_csl_dir() / "chinese-gb7714-2015-numeric.csl",
            "zh", citation_lang="zh",
        )
        model = read_markdown(md, citation_keys={"smith2024"})
        out = write_docx(model, template, tmp_path / "fn.docx", citations=engine)
        root = etree.fromstring(zipfile.ZipFile(out).read("word/footnotes.xml"))
        return "".join(t.text or "" for t in root.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"))

    zh_cite = footnote_text("# 一\n\n正文。[^1]\n\n[^1]: 认知负荷 @smith2024 增加。\n\n%% 参考文献标题 参考文献\n")
    assert "认知负荷[1]" in zh_cite, zh_cite

    zh_ref = footnote_text(
        "# 一\n\n$$E = mc^2$$ {#eq-a}\n\n正文。[^1]\n\n[^1]: 公式见 @eq-a 处。\n"
    )
    assert "见式（1）" in zh_ref, zh_ref

    en_cite = footnote_text(
        "# 一\n\n正文。[^1]\n\n[^1]: as shown in @smith2024 here.\n\n%% 参考文献标题 参考文献\n"
    )
    assert "in [1]" in en_cite, en_cite


def test_equation_before_first_heading_fails_loudly(template: Path, tmp_path: Path) -> None:
    """首个一级标题前的公式没有章号可用——写出器层硬失败。

    预检已按 error 拦截；这里锁的是直接调 write_docx（关预检）的同一条路，
    不许静默印出 0-1。"""
    from md_to_word.writer import UnsupportedFeature

    model = read_markdown(
        '---\ncrossref:\n  chapters: true\n---\n\n$$a$$ {#eq-pre}\n\n# 一\n\n$$b$$ {#eq-a}\n'
    )
    with pytest.raises(UnsupportedFeature):
        write_docx(model, template, tmp_path / "pre.docx")


def test_yaml_bool_string_is_read_at_face_value(template: Path, tmp_path: Path) -> None:
    """`chapters: "false"`（字符串）按字面 False 理解，不误开按章编号。

    真布尔 True 仍按章编号；字符串形态在预检层是硬错误（见预检测试），
    这里锁的是 reader/writer 层不被引号改语义。"""
    model = read_markdown('---\ncrossref:\n  chapters: "false"\n---\n\n# 一\n\n$$a$$ {#eq-a}\n')
    assert model.meta.chapters is False
    out = write_docx(model, template, tmp_path / "s.docx")
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
    assert "（1）" in xml and "（1-1）" not in xml


def test_footnote_literal_placeholder_collision_fails_loudly(template: Path, tmp_path: Path) -> None:
    """脚注正文的字面 {{L0}} 与真链接占位同形时硬失败，不许把字面换成 rId 印出。"""
    from md_to_word.writer import UnsupportedFeature

    model = read_markdown(
        "# 一\n\n正文。[^1]\n\n[^1]: 备注字面 {{L0}} 与 [链接](https://example.com) 并存。\n"
    )
    with pytest.raises(UnsupportedFeature):
        write_docx(model, template, tmp_path / "fn.docx")


def test_pua_escape_placeholders_avoid_all_reserved_codepoints() -> None:
    """占位符要避开原文与已用的 PUA 码位，不能只避开起始那一个。"""
    from md_to_word.model.reader import _protect_escapes, _restore

    text = "甲\\*乙\\*丙\ue000丁\ue002戊"
    guarded, hold = _protect_escapes(text)
    assert _restore(guarded, hold) == "甲*乙*丙丁戊"

    first, hold = _protect_escapes("\ue000\\*甲")
    second, fresh = _protect_escapes("乙\\*丙", taken=len(hold), reserved=hold)
    assert not (set(fresh) & set(hold)), (hold, fresh)
    assert _restore(first + second, {**hold, **fresh}) == "\ue000*甲乙*丙"


def test_pua_escape_placeholder_never_eats_literal_pua(template: Path, tmp_path: Path) -> None:
    """原文含 U+E000 字面而同段有 \\* 转义时，字面 PUA 字符须原样保留。"""
    model = read_markdown("甲\\*乙丙丁\n")
    out = write_docx(model, template, tmp_path / "pua.docx")
    _, text = _facts(out)
    assert "甲*乙丙丁" in text, text


@pytest.mark.parametrize("style_line", ["代码", "SourceCode"])
def test_code_style_line_resolves_the_source_code_style(
    template: Path, tmp_path: Path, style_line: str
) -> None:
    """`%% 代码` / `%% SourceCode` 必须落到实际样式名 `Source Code`。

    格式词表的正典名是 `SourceCode`，底模样式名是 `Source Code`、styleId 才是
    `SourceCode`。只按样式名查会把存在的样式判成缺失，硬失败误伤合法稿件。
    """
    model = read_markdown(f"# 一\n\n正文。\n\n%% {style_line} print(1)\n")
    out = write_docx(model, template, tmp_path / "code-style.docx")
    styles, text = _facts(out)
    assert "SourceCode" in styles, styles
    assert "print(1)" in text, text
