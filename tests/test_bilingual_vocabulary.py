"""中英双语的词表完整性。

两条防线：

1. **结构**：`_CLAUSE_TABLE` 里每条含中文的规则，必须同时含英文别名。新增属性时
   只写中文，这条立刻红——否则「支持英文」会随时间悄悄退化。
2. **行为**：同一份格式的中文写法与英文写法，必须解析出完全相同的 spec。比对的是
   解析结果，不是报错文案。
"""

from __future__ import annotations

import re

import pytest

from md_to_word.spec.parser import _CLAUSE_TABLE, parse_format

CJK = re.compile(r"[一-鿿]")
ASCII = re.compile(r"[A-Za-z]")


def _fmt(text: str) -> str:
    return "# schema: 1\n" + text


def test_every_clause_has_an_english_alias() -> None:
    gaps = [
        pattern.pattern
        for _mode, pattern, _action in _CLAUSE_TABLE
        if CJK.search(pattern.pattern) and not ASCII.search(pattern.pattern)
    ]
    assert not gaps, "以下属性规则只有中文写法，缺英文别名：" + "；".join(gaps)


# 中文写法 ↔ 英文写法：两侧必须解析出同一个 spec
PAIRS = {
    "body": (
        "正文：宋体 小四 不加粗 不倾斜 左对齐 行距1.5倍 段前0磅 段后6磅 首行缩进2字符",
        "Body-Text: 宋体 12pt not-bold not-italic left line-spacing 1.5 "
        "space-before 0pt space-after 6pt indent 2chars",
    ),
    "hanging_indent": (
        "参考文献：宋体 小四 不加粗 不倾斜 左对齐 行距1.5倍 段前0磅 段后6磅 悬挂缩进0.5英寸",
        "Bibliography: 宋体 12pt not-bold not-italic left line-spacing 1.5 "
        "space-before 0pt space-after 6pt hanging-indent 0.5in",
    ),
    "min_line_spacing": (
        "正文：宋体 小四 不加粗 不倾斜 左对齐 行距最小值25磅 段前0磅 段后0磅 首行缩进0字符",
        "Body-Text: 宋体 12pt not-bold not-italic left min-line-spacing 25pt "
        "space-before 0pt space-after 0pt indent 0",
    ),
    "table_header": (
        "表头：宋体 小四 不加粗 不倾斜 居中 行距1.0倍 段前0磅 段后0磅 首行缩进0字符 跨页重复",
        "Table Header: 宋体 12pt not-bold not-italic center line-spacing 1.0 "
        "space-before 0pt space-after 0pt indent 0 repeat-header",
    ),
}

SPEC_LEVEL = {
    "paper": ("纸张：A4", "Paper: A4"),
    "margins": (
        "页边距：上2.54cm 下2.54cm 左3.18cm 右3.18cm",
        "Margins: top 2.54cm bottom 2.54cm left 3.18cm right 3.18cm",
    ),
    "gutter": ("装订线：1cm", "Gutter: 1cm"),
    "mirror_margins_on": ("对称页边距：开", "Mirror Margins: on"),
    "mirror_margins_off": ("对称页边距：关", "Mirror Margins: off"),
    "punct_compress": ("标点压缩：压缩", "Punctuation Compression: compress"),
    "punct_none": ("标点压缩：不压缩", "Punctuation Compression: none"),
    "punct_kana": ("标点压缩：压缩含日文假名", "Punctuation Compression: kana"),
    "table": (
        "表格：居中 三线表 线宽上1.5磅 线宽底1.5磅 线宽表头下0.75磅 单元格垂直居中",
        "Table: center three-line border-top 1.5pt border-bottom 1.5pt "
        "border-header 0.75pt valign center",
    ),
}


@pytest.mark.parametrize("name", sorted(PAIRS))
def test_style_line_parses_identically(name: str) -> None:
    zh_text, en_text = PAIRS[name]
    zh_spec = parse_format(_fmt(zh_text))
    en_spec = parse_format(_fmt(en_text))
    # 「表头：」进的是 table_header，不是 styles
    zh = zh_spec.table_header if name == "table_header" else zh_spec.styles[0]
    en = en_spec.table_header if name == "table_header" else en_spec.styles[0]

    assert zh["bold"] == en["bold"]
    assert zh["italic"] == en["italic"]
    assert zh["alignment"] == en["alignment"]
    assert zh["indent"] == en["indent"]
    assert zh["indent_type"] == en["indent_type"]
    assert zh["line_spacing"] == en["line_spacing"]
    assert zh.get("repeat_header", False) == en.get("repeat_header", False)


@pytest.mark.parametrize("name", sorted(SPEC_LEVEL))
def test_spec_level_setting_parses_identically(name: str) -> None:
    zh = parse_format(_fmt(SPEC_LEVEL[name][0]))
    en = parse_format(_fmt(SPEC_LEVEL[name][1]))
    field = {
        "paper": "page_size",
        "margins": "margins",
        "gutter": "gutter_cm",
        "mirror_margins_on": "mirror_margins",
        "mirror_margins_off": "mirror_margins",
        "punct_compress": "punctuation_compression",
        "punct_none": "punctuation_compression",
        "punct_kana": "punctuation_compression",
        "table": "table",
    }[name]
    assert getattr(zh, field) == getattr(en, field)


# 同值别名只以当前手册为唯一依据，旧版本曾用过的写法一律按当前错误处理。
@pytest.mark.parametrize("text", [
    "页码：arabic",
    "页码：upperRoman",
    "公式编号：右对齐",
    "公式编号：紧随",
    "正文：宋体 小四 不加粗 不倾斜 两端对齐 行距1.5倍 段前0磅 段后0磅 首行缩进2字",
    "参考文献：宋体 小四 不加粗 不倾斜 左对齐 行距1.5倍 段前0磅 段后6磅 悬挂缩进0.5inch",
    "页眉：宋体 小五 不加粗 不倾斜 居中 行距1.0倍 段前0磅 段后0磅 首行缩进0字符 下边框上细下粗",
    "页眉：宋体 小五 不加粗 不倾斜 居中 行距1.0倍 段前0磅 段后0磅 首行缩进0字符 下边框thin-thick",
    "正文: 宋体 小四号 行距1.5倍 首行缩进2字符 两端对齐",
    "正文: Times New Roman 12pt line-spacing 1.5倍",
    "Table: table-align center",
    "表格：表格对齐 居中",
])
def test_uncommitted_synonyms_are_rejected(text: str) -> None:
    with pytest.raises(ValueError):
        parse_format(_fmt(text))

REMOVED_STYLE_ALIASES = (
    "论文标题", "表名", "表题", "图名", "图题",
    "Captioned Figure", "Code", "Footnote Text", "Block Quote", "Bibliography Title",
)


def test_style_vocabulary_has_exactly_one_chinese_and_one_english_name() -> None:
    from md_to_word.spec.constants import STYLE_CANONICAL, STYLE_CN, STYLE_EN, STYLE_MAP

    expected = {}
    for target, (zh, en) in STYLE_CANONICAL.items():
        assert zh in STYLE_MAP and en in STYLE_MAP
        assert STYLE_MAP[zh] == STYLE_MAP[en] == target
        assert STYLE_CN[target] == zh
        assert STYLE_EN[target] == en
        expected[zh] = target
        expected[en] = target
    assert STYLE_MAP == expected
    assert len(STYLE_MAP) == 2 * len(STYLE_CANONICAL)
    assert all(not any(ch.isspace() for ch in name) for name in STYLE_MAP)
    assert all(not any(ch.isspace() for ch in name) for name in STYLE_EN.values())
    assert not (set(REMOVED_STYLE_ALIASES) & set(STYLE_MAP))


@pytest.mark.parametrize("alias", REMOVED_STYLE_ALIASES)
def test_removed_style_aliases_are_rejected_in_format(alias: str) -> None:
    with pytest.raises(ValueError):
        parse_format(_fmt(f"{alias}: 宋体 五号 居中\n"))


@pytest.mark.parametrize("alias", [
    "论文标题", "表名", "表题", "图名", "图题",
    "Captioned Figure", "Code", "Block Quote",
])
def test_removed_style_aliases_are_rejected_in_manuscript(alias: str) -> None:
    from md_to_word.preprocessor.blocks import style_line_issues
    from md_to_word.model.reader import MarkdownError, read_markdown

    issues = style_line_issues(f"%% {alias} 内容\n")
    assert issues and any("不认识样式名" in why for _line, why in issues)
    with pytest.raises(MarkdownError) as exc:
        read_markdown(f"%% {alias} 内容\n")
    assert exc.value.code == "reader.style_unknown"
    assert exc.value.line == 1


def test_missing_figure_diagnostics_use_canonical_names() -> None:
    from md_to_word.spec.parser import parse_format
    from md_to_word.template.checks import _check_required_fields
    from md_to_word.validator.check import required_style_issues

    fmt = """# schema: 1
Title: Times New Roman 12pt bold not-italic center line-spacing 1.0 space-before 0pt space-after 0pt indent 0
Heading-1: Times New Roman 12pt bold not-italic left line-spacing 1.0 space-before 0pt space-after 0pt indent 0
Body-Text: Times New Roman 12pt not-bold not-italic left line-spacing 1.0 space-before 0pt space-after 0pt indent 0
First-Paragraph: Times New Roman 12pt not-bold not-italic left line-spacing 1.0 space-before 0pt space-after 0pt indent 0
Normal: Times New Roman 12pt not-bold not-italic left line-spacing 1.0 space-before 0pt space-after 0pt indent 0
Image-Caption: Times New Roman 12pt not-bold not-italic left line-spacing 1.0 space-before 0pt space-after 0pt indent 0
"""
    spec = parse_format(fmt, lang="en")
    md = "\n".join(['---', 'title: "t"', '---', '', '![x](a.png)', ''])
    for lang in ("en", "zh"):
        issues = required_style_issues(md, spec, {}, lang)
        assert issues
        assert all("Captioned Figure" not in message for _line, message in issues)
        assert any("Figure" in message or "图" in message for _line, message in issues)

        sink: list[str] = []
        _check_required_fields(spec, lang, fmt, sink=sink)
        assert not any("Captioned Figure" in message for message in sink)
        assert any("Figure" in message for message in sink)
