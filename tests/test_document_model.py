"""文档模型与「契约 Markdown → 模型」的读取器。

v3 的地基：模型定下来，写出器与读取器才能各自推进。这里锁住两件事——
模型能表达现有语法，且读取结果与源稿一一对应。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from md_to_word.model.document import (
    Citation, CodeBlock, CrossRef, Equation, Figure, LineBreak, PageBreak, Paragraph,
    SectionBreak, Text, Toc,
)
from md_to_word.model.reader import parse_inlines, read_markdown

DEMOS = Path(__file__).resolve().parents[1] / "demo"


def test_frontmatter_becomes_metadata() -> None:
    """YAML 只承载与位置无关的配置；标题、作者这类位置相关的内容不在模型里。"""
    doc = read_markdown(
        '---\nbibliography: refs.bib\n'
        'csl: apa.csl\ncrossref:\n  eq-prefix: "式"\n  chapters: true\n---\n\n正文\n'
    )
    assert not hasattr(doc.meta, "title")
    assert doc.meta.bibliography == "refs.bib"
    assert doc.meta.chapters is True
    assert doc.meta.crossref["eq-prefix"] == "式"


def test_empty_frontmatter_block_does_not_leak_into_the_body() -> None:
    """块里一条都没有时，收尾的 `---` 紧接在开头后面——它仍然是 YAML 块，不是正文。"""
    doc = read_markdown("---\n---\n\n正文\n")
    assert [b.inlines[0].value for b in doc.blocks if isinstance(b, Paragraph)] == ["正文"]


def test_heading_levels() -> None:
    doc = read_markdown("# 一\n\n## 1.1\n\n### 1.1.1\n")
    assert [b.level for b in doc.headings()] == [1, 2, 3]


def test_style_line_becomes_styled_paragraph() -> None:
    doc = read_markdown("%% 摘要 本文提出一种方法。\n")
    block = doc.blocks[0]
    assert isinstance(block, Paragraph)
    assert block.style == "Abstract"


def test_a_multiline_styled_paragraph_uses_one_style_line() -> None:
    """地址这类多行内容：一个 `%%` 样式行 + 行尾 `\\`，仍是一段、一套段落属性。"""
    doc = read_markdown(
        "%% 摘要 第一行\\\n第二行\\\n第三行\n"
    )
    assert len(doc.blocks) == 1
    block = doc.blocks[0]
    assert isinstance(block, Paragraph) and block.style == "Abstract"
    assert sum(isinstance(node, LineBreak) for node in block.inlines) == 2
    assert "".join(node.value for node in block.inlines if isinstance(node, Text)) == (
        "第一行第二行第三行"
    )


def test_caption_is_a_sibling_paragraph_not_a_table_field() -> None:
    """题注是独立段落：Word 里它就是一个带样式的段落，合并会把作者写的两行捏成一行。"""
    doc = read_markdown(
        "%% 表格题注 表 1 数据\n\n| 甲 | 乙 |\n|:--|:--|\n| 1 | 2 |\n\n%% 表注 注：示例\n"
    )
    kinds = [type(b).__name__ for b in doc.blocks]
    assert kinds == ["Paragraph", "Table", "Paragraph"]
    assert doc.blocks[0].style == "Table Caption"
    assert doc.blocks[2].style == "Table Note"


def test_figure_caption_is_a_sibling_paragraph() -> None:
    """图片来源写法里只有路径、宽高与 alt；题注用 `%% 图片题注` 单独成段。"""
    doc = read_markdown("![](a.png){width=12cm}\n%% 图片题注 图 1 架构\n")
    assert [type(b).__name__ for b in doc.blocks] == ["Figure", "Paragraph"]
    figure = doc.blocks[0]
    assert figure.path == "a.png" and figure.width_cm == 12.0 and figure.alt == ""
    assert doc.blocks[1].style == "Image Caption"


def test_table_alignments_and_widths() -> None:
    doc = read_markdown("| 甲 | 乙 | 丙 |\n|:--|:--:|------:|\n| 1 | 2 | 3 |\n")
    table = doc.blocks[0]
    assert table.alignments == ["left", "center", "right"]
    assert table.widths == [2.0, 2.0, 6.0]  # 只数短横线：对齐用的冒号不算进比例


def test_figure_keeps_alt_text_separate() -> None:
    doc = read_markdown("![架构示意图](a.png){width=12cm}\n")
    fig = doc.blocks[0]
    assert isinstance(fig, Figure)
    assert fig.alt == "架构示意图"  # alt 只做无障碍替代文字，不再兼任题注
    assert fig.width_cm == 12.0


def test_figure_width_percentage_is_resolved_later() -> None:
    """百分比要等写出器拿到真实版心才能换算，读取阶段只保留比例。"""
    fig = read_markdown("![](a.png){width=50%}\n").blocks[0]
    assert isinstance(fig, Figure)
    assert fig.width_cm is None and fig.width_percent == 50.0


def test_equation_with_label() -> None:
    doc = read_markdown("$$E = mc^2$$ {#eq-a}\n")
    eq = doc.blocks[0]
    assert isinstance(eq, Equation)
    assert eq.label == "eq-a"
    assert "mc^2" in eq.latex


def test_lists_quote_and_code() -> None:
    doc = read_markdown("- 甲\n- 乙\n\n1. 一\n2. 二\n\n> 引用\n\n```python\nprint(1)\n```\n")
    kinds = [type(b).__name__ for b in doc.blocks]
    assert kinds == ["ListBlock", "ListBlock", "Quote", "CodeBlock"]
    assert doc.blocks[0].ordered is False
    assert doc.blocks[1].ordered is True
    assert isinstance(doc.blocks[3], CodeBlock)


def test_shortcodes() -> None:
    doc = read_markdown("{{< pagebreak >}}\n\n{{< toc 2 >}}\n\n{{< section 正文 >}}\n")
    assert isinstance(doc.blocks[0], PageBreak)
    assert isinstance(doc.blocks[1], Toc) and doc.blocks[1].depth == 2
    assert isinstance(doc.blocks[2], SectionBreak) and doc.blocks[2].role == "正文"


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("**粗**", "Strong"),
        ("*斜*", "Emphasis"),
        ("`code`", "Code"),
        ("$x^2$", "Math"),
        ("~~删~~", "Strikethrough"),
        ("[下划线]{.underline}", "Underline"),
        ("^2^", "Superscript"),
        ("~2~", "Subscript"),
        ("[链接](https://a.b)", "Link"),
        ("[^1]", "FootnoteRef"),
        ("@eq-a", "CrossRef"),
        ("[@smith2024]", "Citation"),
    ],
)
def test_inline_kinds(text: str, kind: str) -> None:
    nodes = parse_inlines(text)
    assert [type(n).__name__ for n in nodes] == [kind]


def test_citation_details() -> None:
    [node] = parse_inlines("[@a2024; @b2023]")
    assert isinstance(node, Citation)
    assert [i.key for i in node.items] == ["a2024", "b2023"]


def test_narrative_reference_needs_bibliography_to_disambiguate() -> None:
    """`@key` 既可能是叙述式文献引用，也可能是交叉引用，只能靠 .bib 里的 key 区分。"""
    [unknown] = parse_inlines("@smith2024")
    assert isinstance(unknown, CrossRef)

    [known] = parse_inlines("@smith2024", citation_keys={"smith2024"})
    assert isinstance(known, Citation) and known.narrative is True


def test_footnote_definitions_are_collected() -> None:
    doc = read_markdown("正文[^1]\n\n[^1]: 注释文字\n")
    assert doc.footnotes and doc.footnotes[0].label == "1"


def test_plain_ranges_and_powers_are_not_sub_or_sup() -> None:
    """`20~30` 范围与 `O(n^2)` 不是上下标：纯文本不能被跨句配对吞掉。"""
    for text in ("反应温度 20~30 ℃，时间 1~2 h。", "其中 O(n^2) 与 O(n^3) 两种复杂度。"):
        nodes = parse_inlines(text)
        assert [type(n).__name__ for n in nodes] == ["Text"], (text, nodes)
        assert nodes[0].value == text


def test_currency_dollars_are_not_inline_math() -> None:
    nodes = parse_inlines("成本为 $5–$10，另见 $5（约占 20%）与 $10 两种。")
    assert all(type(n).__name__ == "Text" for n in nodes), nodes


def test_inline_math_accepts_trailing_escaped_backslash_and_inner_escaped_dollar() -> None:
    assert parse_inlines(r"$a\\$")[0].latex == r"a\\"
    assert parse_inlines(r"$a+b\\$")[0].latex == r"a+b\\"
    assert parse_inlines(r"$a\$b$")[0].latex == r"a\$b"
    assert parse_inlines("$x$")[0].latex == "x"


def test_narrative_locator_keeps_footnote_and_does_not_duplicate_inner_markup() -> None:
    [_, citation, footnote, *_] = parse_inlines(
        "As @smith2020[^1] showed.", citation_keys={"smith2020"})
    assert isinstance(citation, Citation) and citation.items[0].locator == ""
    assert type(footnote).__name__ == "FootnoteRef"

    [_, loc_cite, text, math, tail, *_] = parse_inlines(
        "As @smith2020 [p. $3$] showed.", citation_keys={"smith2020"})
    assert isinstance(loc_cite, Citation) and loc_cite.items[0].locator == ""
    assert "".join(getattr(n, "value", "") for n in (text, tail)) == " [p. ] showed."
    assert len(parse_inlines("As @smith2020 [p. $3$] showed.", citation_keys={"smith2020"})) == 5
    assert type(math).__name__ == "Math"


def test_escaped_dollar_inside_table_math_keeps_cell_columns() -> None:
    doc = read_markdown(
        "| 指标 | 金额 | 说明 |\n"
        "|------|------|------|\n"
        "| 收入 | $\\$5$ | 含税 |\n"
    )
    money = doc.blocks[0]
    assert len(money.rows[0]) == 3
    assert any(type(n).__name__ == "Math" for n in money.rows[0][1].inlines)


def test_pipe_tables_keep_pipes_inside_longer_code_spans() -> None:
    doc = read_markdown(
        "| 列一 | 列二 |\n"
        "|------|------|\n"
        "| ``a | b ` c`` | 第一行 |\n"
        "| ```x | y``z``` | 第二行 |\n"
    )
    table = doc.blocks[0]
    assert len(table.rows) == 2
    assert all(len(row) == 2 for row in table.rows)
    assert table.rows[0][0].inlines[0].value == "a | b ` c"
    assert table.rows[1][0].inlines[0].value == "x | y``z"


@pytest.mark.parametrize("demo", ["00_quickstart/hello", "01_chinese_thesis/thesis_sample", "02_modern_report/report_sample"])
def test_demo_documents_are_fully_expressible(demo: str) -> None:
    """模型必须能完整装下现有样例：不能有「读进来就丢」的内容。"""
    path = DEMOS / f"{demo}.md"
    doc = read_markdown(path.read_text(encoding="utf-8"))
    assert doc.blocks, "样例外没有解析出任何块"
    assert doc.headings(), f"{path.name} 没有解析出标题"
    assert not [b for b in doc.blocks if isinstance(b, Paragraph) and not b.inlines and b.style is None]


# ── 内联：星号与转义 ─────────────────────────────────────────────────────
# 学位论文的表格注里到处是 `注：* P<0.05，** P<0.01，*** P<0.001。`，这些星号是**字面内容**。
# 早期版本把它们当强调标记配对，导出的 Word 里星号整段消失——内容丢了，却没有任何报错。

def _text_of(nodes) -> str:
    def walk(node):
        if isinstance(node, Text):
            return node.value
        children = getattr(node, "children", ())
        return "".join(walk(c) for c in children)

    return "".join(walk(n) for n in nodes)


def test_significance_asterisks_stay_literal() -> None:
    line = "注：* P<0.05，** P<0.01，*** P<0.001。"
    nodes = parse_inlines(line)
    assert _text_of(nodes) == line
    assert all(isinstance(n, Text) for n in nodes), "星号不该被配对成强调"


def test_asterisk_runs_after_number_stay_literal() -> None:
    nodes = parse_inlines("（+0.054* 与 +0.079**；K=9）")
    assert "+0.079**；" in _text_of(nodes)


def test_backslash_escape_keeps_literal_asterisk() -> None:
    nodes = parse_inlines(r"−0.171\*\*\*")
    assert _text_of(nodes) == "−0.171***"
    assert all(isinstance(n, Text) for n in nodes)


def test_real_emphasis_still_works() -> None:
    nodes = parse_inlines("**创新点一：** 说明")
    assert type(nodes[0]).__name__ == "Strong"
    assert _text_of([nodes[0]]) == "创新点一："


def test_triple_asterisk_is_bold_italic() -> None:
    node = parse_inlines("***粗斜体***")[0]
    assert type(node).__name__ == "Strong"
    assert type(node.children[0]).__name__ == "Emphasis"


def test_code_span_keeps_backslashes() -> None:
    node = parse_inlines(r"`a\*b`")[0]
    assert node.value == r"a\*b"


@pytest.mark.parametrize(
    ("source", "value"),
    [
        ("``a ` b``", "a ` b"),
        ("```a `` b```", "a `` b"),
        ("``literal [@bad] <!-- hidden -->``", "literal [@bad] <!-- hidden -->"),
        (r"``a \* b``", r"a \* b"),
        (r"```a \* b```", r"a \* b"),
    ],
)
def test_longer_code_spans_keep_inner_backticks_and_literals(source: str, value: str) -> None:
    node = parse_inlines(source)[0]
    assert node.value == value


def test_heading_closing_hashes_need_whitespace() -> None:
    """`C#` / `优点#` 里的井号是标题文字；只有空白后的 `###` 才是收尾标记。"""
    for source, expected in [
        ("# C#\n", "C#"),
        ("# 5.1 优点#\n", "5.1 优点#"),
        ("# 标题 ###\n", "标题"),
        ("# 标题#\n", "标题#"),
    ]:
        heading = next(b for b in read_markdown(source).blocks if b.__class__.__name__ == "Heading")
        assert heading.inlines[0].value == expected


def test_smart_quotes_close_after_non_text_inlines() -> None:
    """行内代码、公式、引文、交叉引用后的闭引号不能误判成开引号。"""
    for raw in ('"`foo`"', '"$x$"', '"[@a]"', '"@eq-1"'):
        nodes = parse_inlines(raw, citation_keys={"a"})
        assert nodes[0] == Text("“"), raw
        assert nodes[-1] == Text("”"), raw


def test_smart_quotes_do_not_turn_measurement_marks_into_curly_quotes() -> None:
    from md_to_word.utils.typography import smart_quotes

    assert smart_quotes('Screen 10" and 3\' pipe') == 'Screen 10" and 3\' pipe'
    assert smart_quotes("'90s music") == "’90s music"
    assert smart_quotes('"2024"') == "“2024”"


def test_yaml_boolean_does_not_coerce_strings() -> None:
    """字符串 "true" 不是 YAML 真布尔；直接读模型时也不能被当成 True。"""
    model = read_markdown('---\ncrossref:\n  chapters: "true"\n---\n\n正文\n')
    assert model.meta.chapters is False


def test_malformed_yaml_is_not_silently_dropped() -> None:
    """直接读模型时，坏 YAML 也必须报错，不能静默当成空配置。"""
    from md_to_word.model.reader import MarkdownError

    with pytest.raises(MarkdownError) as exc:
        read_markdown("---\nbibliography: [unclosed\n---\n\n正文\n")
    assert exc.value.code == "reader.yaml_parse_failed"


def test_yaml_boolean_does_not_coerce_numbers() -> None:
    """YAML 布尔开关只认真布尔；数字 1/0 不再按 Python 真值兼容。"""
    model = read_markdown('---\ncrossref:\n  chapters: 1\n---\n\n正文\n')
    assert model.meta.chapters is False
