"""Unit tests for bilingual spec parsing (md_to_word.spec)."""

from __future__ import annotations

import pytest

from md_to_word.spec import list_available_presets, parse_format, read_preset_content
from md_to_word.spec.parser import parse_page_number


def _fmt(text: str) -> str:
    return "# schema: 1\n" + text.lstrip("\n")


def test_presets_exist():
    presets = list_available_presets()
    assert "zh-academic" in presets
    assert "zh-tw-academic" in presets
    assert "zh-report" in presets
    assert "en-nature" in presets
    assert "zh-gb9704" in presets
    assert "en-apa-student" in presets


def test_zh_tw_academic_preset():
    content = read_preset_content("zh-tw-academic")
    assert content is not None
    spec = parse_format(content)
    assert len(spec.styles) >= 20
    assert spec.page_size == "a4"
    assert spec.proofing_lang == "zh-TW"
    assert spec.punctuation_compression == "doNotCompress"
    body_style = spec.get_style("Body Text")
    assert body_style is not None
    assert "PMingLiU" in body_style["font_name"]


def test_zh_academic_preset():
    content = read_preset_content("zh-academic")
    assert content is not None
    spec = parse_format(content)
    assert len(spec.styles) >= 20
    assert spec.page_size == "a4"
    assert spec.proofing_lang == "zh-CN"
    body_style = spec.get_style("Body Text")
    assert body_style is not None
    assert body_style["alignment"] is not None


def test_en_nature_preset_native_english():
    content = read_preset_content("en-nature")
    assert content is not None
    spec = parse_format(content)
    assert len(spec.styles) >= 20
    assert spec.page_size == "a4"
    assert spec.proofing_lang == "en-US"
    assert spec.table.get("style") == "three-line"
    title_style = spec.get_style("Title")
    assert title_style is not None
    assert title_style["bold"] is True


def test_english_compound_syntax():
    text = """
Paper: A4
Margins: top 2.54cm bottom 2.54cm left 2.54cm right 2.54cm
Font: Times New Roman
Proofing Language: en-US

Title: Times New Roman 18pt bold left line-spacing 1.5 space-before 0pt space-after 12pt indent 0
Heading-1: Times New Roman 14pt bold left line-spacing 1.5 space-before 18pt space-after 6pt indent 0 keep-with-next
Body-Text: Times New Roman 12pt justify line-spacing 1.5 space-before 0pt space-after 6pt indent 0
Table: center three-line border-top 1pt border-bottom 1pt border-header 0.5pt valign center
Table Header: Times New Roman 10pt bold center repeat-header
Bibliography: Times New Roman 9pt left line-spacing 1.0 hanging-indent 0.5in
Page Number: decimal start 1
Footer Content: {page}
"""
    spec = parse_format(_fmt(text))
    assert spec.page_size == "a4"
    assert spec.margins == {"top": 2.54, "bottom": 2.54, "left": 2.54, "right": 2.54}
    assert spec.default_latin == "Times New Roman"
    assert spec.proofing_lang == "en-US"
    assert spec.table["style"] == "three-line"
    assert spec.table["align"] == "center"
    assert spec.table["valign"] == "center"
    assert spec.table["widths"]["top"] == 1.0


@pytest.mark.parametrize("text", [
    "Language: zh-CN",
    "Latin Font: Times New Roman",
    "Paper Size: A4",
    "纸张：a4",
    "对称页边距：yes",
    "标点压缩：compressPunctuation",
    "页眉内容：{numpages}",
    "页眉内容：{styleref:Heading 1}",
    "节：正文",
])
def test_undocumented_format_aliases_are_rejected(text: str) -> None:
    """词表是封闭的：旧写法/外部工具写法一律按未知词报错，不做同义兼容。"""
    with pytest.raises(ValueError):
        parse_format(_fmt(text))


@pytest.mark.parametrize("word", ["regular", "normal"])
def test_undocumented_bold_aliases_are_rejected(word: str) -> None:
    with pytest.raises(ValueError, match=word):
        parse_format(_fmt(f"正文：宋体 五号 {word}"))


def test_page_number_parser_rejects_unconsumed_arguments() -> None:
    assert parse_page_number("阿拉伯 起始1") == ("decimal", 1)
    assert parse_page_number("阿拉伯 起始 2") == ("decimal", 2)
    assert parse_page_number("decimal start 1") == ("decimal", 1)
    for bad in ("阿拉伯 foo", "阿拉伯 起始", "阿拉伯 起始 x", "decimal start"):
        with pytest.raises(ValueError):
            parse_page_number(bad)


def test_preset_names_do_not_accept_a_file_suffix_or_escape_the_directory(tmp_path) -> None:
    from md_to_word.config import resolve_preset_path

    assert resolve_preset_path("zh-academic") is not None
    assert resolve_preset_path("zh-academic.txt") is None
    assert resolve_preset_path("../zh-academic") is None
    assert resolve_preset_path("/tmp/zh-academic") is None
    outside = tmp_path / "outside"
    outside.with_suffix(".txt").write_text("secret", encoding="utf-8")
    assert resolve_preset_path(str(outside)) is None


def test_unknown_keyword_raises_error():
    text = "InvalidKey: Arial 12pt bold"
    with pytest.raises(ValueError, match="unknown key"):
        parse_format(_fmt(text))


def test_duplicate_style_raises_error():
    text = """
Body-Text: Times New Roman 12pt left
Body-Text: Arial 10pt right
"""
    with pytest.raises(ValueError, match="declared twice"):
        parse_format(_fmt(text))


def test_canonical_syntax():
    """测试正典标准语法（唯一正规中英写法，确定性 100% 解析）。"""
    from docx.shared import Pt
    from md_to_word.spec.models import MinLineSpacing

    cases = [
        ("正文: 宋体 小四 行距1.5倍 首行缩进2字符 两端对齐", 1.5, Pt(12)),
        ("正文: 宋体 小四号 行距1.5倍 首行缩进2字符 两端对齐", 1.5, Pt(12)),
        ("正文: 宋体 12pt 行距20磅 首行缩进0字符 两端对齐", Pt(20), Pt(12)),
        ("正文: 宋体 小四 行距最小值20磅 首行缩进2字符", MinLineSpacing(20), Pt(12)),
        ("正文: Times New Roman 12pt line-spacing 20pt indent 0 justify", Pt(20), Pt(12)),
        ("正文: Times New Roman 12pt line-spacing 1.5 hanging-indent 0.5in", 1.5, Pt(12)),
    ]
    for text, exp_ls, exp_fs in cases:
        spec = parse_format(_fmt(text + "\n"))
        s = spec.get_style("Body Text")
        assert s is not None, f"Failed for {text}"
        if exp_ls is not None:
            assert s["line_spacing"] == exp_ls, f"Line spacing mismatch for {text}: {s['line_spacing']} vs {exp_ls}"
        if exp_fs is not None:
            assert s["font_size"] == exp_fs, f"Font size mismatch for {text}: {s['font_size']} vs {exp_fs}"


def test_rejection_with_canonical_hints():
    """测试非正典变体被严格拦截，且给出精准单一正典纠偏提示。"""
    # 1. 裸倍数拦截
    with pytest.raises(ValueError, match="行距倍数请统一写「行距N倍」"):
        parse_format(_fmt("正文: 宋体 小四 1.5倍\n"))

    # 2. 固定值写法拦截
    with pytest.raises(ValueError, match="固定磅值行距请统一写「行距N磅」"):
        parse_format(_fmt("正文: 宋体 小四 固定值20磅\n"))

    # 3. 裸单倍行距拦截
    with pytest.raises(ValueError, match="行距倍数请统一写「行距1.0倍」"):
        parse_format(_fmt("正文: 宋体 小四 单倍行距\n"))

    # 4. 无缩进拦截，引导到首行缩进0
    with pytest.raises(ValueError, match="免缩进请统一写「首行缩进0」"):
        parse_format(_fmt("正文: 宋体 小四 无缩进\n"))

    # 5. 字号裸磅值拦截，引导到 12pt
    with pytest.raises(ValueError, match="数值字号必须带单位 pt"):
        parse_format(_fmt("正文: 宋体 12磅 行距20磅\n"))


def test_table_image_caption_canonical_names():
    """正典中文名直达 Table Caption / Image Caption。"""
    text = """
表格题注: 宋体 五号 居中
图片题注: 宋体 五号 居中
"""
    spec = parse_format(_fmt(text))
    tbl_c = spec.get_style("Table Caption")
    assert tbl_c is not None
    assert tbl_c["style_name"] == "Table Caption"

    img_c = spec.get_style("Image Caption")
    assert img_c is not None
    assert img_c["style_name"] == "Image Caption"


def test_table_image_caption_aliases_are_rejected():
    """同语言别名不再接受，按未知键名报错。"""
    for line in ("表题: 宋体 五号 居中\n", "表格题注: 宋体 五号 居中\n表名: 宋体 五号 居中\n"):
        with pytest.raises(ValueError, match="unknown key|不认识的键名"):
            parse_format(_fmt(line))


def test_punctuation_compression_defaults_and_overrides():
    """标点压缩由显式声明主导，未写时按校对语言走合理默认：

    - `zh-CN` → `compressPunctuation`（与简体中文 Word 一致）
    - `zh-TW` / `zh-HK` / `zh-MO` / `en-US` → `doNotCompress`（繁体标点居中、英文无压缩）
    - `ja-JP` → `compressPunctuationAndJapaneseKana`
    - 显式声明 `标点压缩` / `Punctuation Compression` 可独立覆盖默认行为。
    """
    from docx import Document

    from md_to_word.template.core import apply_punctuation_compression

    def compression(proofing_lang: str | None, mode: str | None = None) -> str:
        doc = Document()
        apply_punctuation_compression(doc, mode=mode, proofing_lang=proofing_lang)
        node = doc.settings.element.find(
            "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}characterSpacingControl")
        return node.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val")

    assert compression("zh-CN") == "compressPunctuation"
    assert compression("zh-TW") == "doNotCompress"
    assert compression("zh-HK") == "doNotCompress"
    assert compression("ja-JP") == "compressPunctuationAndJapaneseKana"
    assert compression("en-US") == "doNotCompress"
    # 显式声明覆盖校对语言默认
    assert compression("zh-TW", mode="compressPunctuation") == "compressPunctuation"
    assert compression("zh-CN", mode="doNotCompress") == "doNotCompress"
    assert compression("zh-CN", mode="compressPunctuationAndJapaneseKana") == "compressPunctuationAndJapaneseKana"


def test_traditional_chinese_fonts_recognized_as_cjk():
    """繁体中文（台灣 / 香港 / 澳門）常用字型須被歸為中日韓字型槽，不可誤判為西文字體。"""
    from md_to_word.spec.constants import is_cjk_font, parse_font_name, split_fonts

    tc_fonts = [
        "PMingLiU",
        "PMingLiU-ExtB",
        "MingLiU",
        "新細明體",
        "DFKai-SB",
        "標楷體",
        "BiauKai",
        "Microsoft JhengHei",
        "微軟正黑體",
        "Noto Serif TC",
        "Noto Serif CJK TC",
        "Source Han Serif TC",
        "PingFang TC",
        "PingFang HK",
        "蘋方-繁",
    ]
    for font in tc_fonts:
        assert is_cjk_font(font), f"未能识别繁体中文字体为 CJK：{font}"
        assert split_fonts([font], default_latin="Times New Roman") == (font, "Times New Roman")

    for latin in ("Times New Roman", "Arial", "Consolas", "Georgia"):
        assert not is_cjk_font(latin), f"误把西文字体判为 CJK：{latin}"

    # 顺序无关：无论西文字体写在前还是后，都拆成 (eastAsia, ascii)
    assert parse_font_name("PMingLiU/Times New Roman") == ["PMingLiU", "Times New Roman"]
    assert parse_font_name("Consolas/PMingLiU") == ["PMingLiU", "Consolas"]
    assert split_fonts(parse_font_name("Times New Roman/標楷體")) == ("標楷體", "Times New Roman")


def test_gutter_mirror_and_punctuation_english_parsing():
    spec = parse_format(_fmt(
        """
Paper: A4
Margins: top 2.54cm bottom 2.54cm left 2.54cm right 2.54cm
Gutter: 1.25cm
Mirror Margins: on
Proofing Language: zh-TW
Punctuation Compression: none
Title: Microsoft JhengHei/Times New Roman 18pt bold center line-spacing 1.5 space-before 0pt space-after 12pt indent 0
Heading-1: Microsoft JhengHei/Times New Roman 14pt bold left line-spacing 1.5 space-before 12pt space-after 6pt indent 0
Body-Text: PMingLiU/Times New Roman 12pt justify line-spacing 1.5 space-before 0pt space-after 0pt indent 2chars
First-Paragraph: PMingLiU/Times New Roman 12pt justify line-spacing 1.5 space-before 0pt space-after 0pt indent 2chars
Normal: PMingLiU/Times New Roman 12pt justify line-spacing 1.5 space-before 0pt space-after 0pt indent 2chars
"""
    ))
    assert spec.gutter_cm == 1.25
    assert spec.mirror_margins is True
    assert spec.proofing_lang == "zh-TW"
    assert spec.punctuation_compression == "doNotCompress"


@pytest.mark.parametrize(
    "geometry",
    [
        "Margins: top 15cm bottom 15cm left 2cm right 2cm",
        "Margins: top 2cm bottom 2cm left 10cm right 10cm\nGutter: 1cm",
        "Margins: top 14.85cm bottom 14.85cm left 2cm right 2cm",
    ],
)
def test_page_geometry_must_leave_positive_text_block(geometry: str) -> None:
    with pytest.raises(ValueError, match="text height|text width|版心高度|版心宽度"):
        parse_format(_fmt("Paper: A4\n" + geometry))


@pytest.mark.parametrize(
    "duplicate",
    [
        "Paper: A4\n纸张：Letter",
        "Margins: top 2cm bottom 2cm left 2cm right 2cm\n页边距：上2cm 下2cm 左2cm 右2cm",
        "Header Content: none\n页眉内容：无",
        "Equation Number: inline\n公式编号：紧跟",
    ],
)
def test_bilingual_aliases_cannot_define_the_same_setting_twice(duplicate: str) -> None:
    with pytest.raises(ValueError, match="declared twice|重复定义"):
        parse_format(_fmt(duplicate))
