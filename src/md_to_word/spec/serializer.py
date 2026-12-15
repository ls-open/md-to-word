"""md_to_word.spec.serializer — TemplateSpec → 格式要求文本。

存在的意义是让 `parse_format` 与 `build_template` 能真正组合起来：
解析出来的 spec 可以直接拿去生成模板，不必回头再找原始文本。

写法一律用**正典**（`行距1.5倍`、`首行缩进2字符`），数字字号统一写成 `12pt`——
往返等价的判据是「再解析一遍得到同一个 spec」，不是「字节相同」。
"""

from __future__ import annotations

import re

from docx.shared import Pt

from md_to_word.spec.constants import (
    ALIGN_ENUM_CN, BORDER_TEXT, DECOR_CONTENT_KEYS, PAGE_NUMBER_FMT, PUNCT_COMPRESSION_CN,
    STYLE_CN, STYLE_MAP, TABLE_ALIGN_MAP, TABLE_STYLE_MAP, TABLE_VALIGN_MAP, TABLE_WIDTH_KEYS,
)
from md_to_word.spec.models import MinLineSpacing, TemplateSpec

# 三张表都从 constants 派生：那里是对齐与表格写法的唯一真相源，这里只翻个方向。
# 反查而不是再抄一份——抄一份的话，parser 认了新词、序列化还写旧词，round-trip 就断了。
_ALIGN_TEXT = ALIGN_ENUM_CN
def _reverse_first(mapping: dict) -> dict:
    """值 → 第一次出现的键：词表里中文正典在前、英文写法在后，反查要取中文。"""
    out = {}
    for key, value in mapping.items():
        out.setdefault(value, key)
    return out

_TABLE_ALIGN = _reverse_first(TABLE_ALIGN_MAP)
_TABLE_STYLE = _reverse_first(TABLE_STYLE_MAP)
_TABLE_VALIGN = {
    value: f"单元格垂直{key}" for key, value in _reverse_first(TABLE_VALIGN_MAP).items()
}
_BORDER_SIDE = _reverse_first(TABLE_WIDTH_KEYS)
# 反查取第一次出现的正典写法：`阿拉伯`、`罗马`、`小写罗马`、`字母`、`大写字母`。
_PAGE_FMT_TEXT: dict[str, str] = {}
for _text, _fmt in PAGE_NUMBER_FMT.items():
    _PAGE_FMT_TEXT.setdefault(_fmt, _text)
_DECOR_KEY_TEXT = _reverse_first(DECOR_CONTENT_KEYS)
_FIELD_TEXT = {
    "PAGE": "{页码}",
    "NUMPAGES": "{总页数}",
}


def _decor_text(parts: list[tuple[str, str]]) -> str:
    """`[('text', …), ('field', …)]` → `{页码}` 这种可解析的写法。"""
    out: list[str] = []
    for kind, value in parts:
        if kind == "text":
            out.append(value)
            continue
        head = value.split()[0] if value.split() else ""
        if head in _FIELD_TEXT:
            out.append(_FIELD_TEXT[head])
        elif head == "STYLEREF":
            m = re.search(r'STYLEREF\s+"(.*?)"', value)
            out.append("{样式标题:%s}" % (m.group(1) if m else ""))
        else:
            out.append(value)
    return "".join(out)


def _page_number_text(page: tuple[str, int] | tuple[str, int | None]) -> str:
    fmt, start = page
    text = _PAGE_FMT_TEXT.get(fmt, "阿拉伯")
    return f"{text} 起始{start}" if start is not None else text


def _pt(value) -> float:
    return round(value.pt if isinstance(value, Pt) else float(value), 2)


def _style_line(style: dict) -> str:
    parts: list[str] = []

    font = style.get("font_name")
    if font:
        parts.append("/".join(font) if len(font) > 1 else font[0])

    size = style.get("font_size")
    if size is not None:
        parts.append(f"{_pt(size):g}pt")

    if "bold" in style:
        parts.append("加粗" if style["bold"] else "不加粗")
    if "italic" in style:
        parts.append("倾斜" if style["italic"] else "不倾斜")

    align = style.get("alignment")
    if align is not None:
        parts.append(_ALIGN_TEXT.get(align, "左对齐"))

    spacing = style.get("line_spacing")
    if isinstance(spacing, MinLineSpacing):
        parts.append(f"行距最小值{spacing.pt:g}磅")
    elif isinstance(spacing, Pt):
        parts.append(f"行距{_pt(spacing):g}磅")
    elif spacing is not None:
        parts.append(f"行距{float(spacing):g}倍")

    if style.get("space_before") is not None:
        parts.append(f"段前{_pt(style['space_before']):g}磅")
    if style.get("space_after") is not None:
        parts.append(f"段后{_pt(style['space_after']):g}磅")

    indent = style.get("indent")
    if indent is not None:
        kind = "悬挂缩进" if style.get("indent_type") == "hanging" else "首行缩进"
        if style.get("indent_unit") == "pt":
            parts.append(f"{kind}{float(indent) / 72:g}英寸")
        else:
            parts.append(f"{kind}{float(indent):g}字符")

    if "left_indent_chars" in style:  # 0 也是显式声明，不能当没写
        parts.append(f"左缩进{float(style['left_indent_chars']):g}字符")
    if style.get("repeat_header"):
        parts.append("跨页重复")
    if style.get("keep_next"):
        parts.append("与下段同页")
    # `build_template(spec)` 是先序列化再解析的，这里漏一项，Python API 传进来的那份
    # 规约就被悄悄改了（边框、颜色、字距都会丢）。
    if style.get("no_border"):
        parts.append("无边框")
    if style.get("bottom_border"):
        kind = BORDER_TEXT.get(style["bottom_border"])
        if kind:
            parts.append(f"下边框{kind}")
    if style.get("border_width_pt") is not None:
        parts.append(f"边框粗{float(style['border_width_pt']):g}磅")
    if style.get("char_spacing_pt") is not None:
        parts.append(f"字距{float(style['char_spacing_pt']):g}磅")
    if style.get("color"):
        parts.append(f"颜色#{style['color']}")
    if style.get("dot_leader_tab"):
        parts.append("点线制表位")
    if "join_toc" in style:
        parts.append("加入目录" if style["join_toc"] else "不入目录")
    if "join_header" in style:
        parts.append("加入页眉" if style["join_header"] else "不入页眉")
    if style.get("keep_lines"):
        parts.append("段中不分页")
    if style.get("page_break_before"):
        parts.append("段前分页")
    if "widow_control" in style:
        parts.append("孤行控制" if style["widow_control"] else "取消孤行控制")

    target = style['style_name']
    if target in STYLE_CN:
        name = STYLE_CN[target]
    elif target in STYLE_MAP:
        name = STYLE_CN[STYLE_MAP[target]]
    elif target == '表头':
        name = '表头'
    else:
        raise ValueError(f"unknown style_name in TemplateSpec: {target!r}")
    return f"{name}：" + " ".join(parts)


def _table_line(table: dict) -> str:
    parts: list[str] = []
    if table.get("align"):
        parts.append(_TABLE_ALIGN.get(table["align"], "居中"))
    if table.get("style"):
        parts.append(_TABLE_STYLE.get(table["style"], "三线表"))
    for side, width in (table.get("widths") or {}).items():
        if side in _BORDER_SIDE:
            parts.append(f"{_BORDER_SIDE[side]}{float(width):g}磅")
    if table.get("no_row_split"):
        parts.append("行不跨页")
    if table.get("valign"):
        parts.append(_TABLE_VALIGN.get(table["valign"], "单元格垂直居中"))
    if "cell_margin_cm" in table:  # 0 也是显式声明
        parts.append(f"单元格内边距{float(table['cell_margin_cm']):g}cm")
    if table.get("space_after_pt") is not None:
        parts.append(f"表后间距{float(table['space_after_pt']):g}磅")
    return "表格：" + " ".join(parts)


def serialize_format(spec: TemplateSpec) -> str:
    """把 TemplateSpec 写回格式要求文本（正典写法）。"""
    lines: list[str] = [f"# schema: {spec.schema_version}"]

    lines.append(f"纸张：{'Letter' if spec.page_size == 'letter' else 'A4'}")
    if spec.margins:
        lines.append(
            "页边距：上{m[top]:g}cm 下{m[bottom]:g}cm 左{m[left]:g}cm 右{m[right]:g}cm".format(
                m=spec.margins
            )
        )
    if spec.gutter_cm:
        lines.append(f"装订线：{spec.gutter_cm:g}cm")
    if spec.mirror_margins:
        lines.append("对称页边距：开")
    if spec.default_latin:
        lines.append(f"西文字体：{spec.default_latin}")
    if spec.proofing_lang:
        lines.append(f"校对语言：{spec.proofing_lang}")
    if spec.punctuation_compression:
        lines.append(f"标点压缩：{PUNCT_COMPRESSION_CN[spec.punctuation_compression]}")
    if spec.doc_grid_lines:
        lines.append(f"文档网格：每页{spec.doc_grid_lines}行")
    if spec.page_number:
        lines.append(f"页码：{_page_number_text(spec.page_number)}")
    if spec.header_distance is not None:
        lines.append(f"页眉距边界：{spec.header_distance:g}cm")
    if spec.footer_distance is not None:
        lines.append(f"页脚距边界：{spec.footer_distance:g}cm")
    if spec.equation_number and spec.equation_number != "right":
        lines.append("公式编号：紧跟")
    if spec.equation_number_format:
        lines.append(f"公式编号格式：{spec.equation_number_format}")
    if spec.appendix_equation_number_format:
        lines.append(f"附录公式编号格式：{spec.appendix_equation_number_format}")

    for style in spec.styles:
        lines.append(_style_line(style))
    if spec.table:
        lines.append(_table_line(spec.table))
    if spec.table_header:
        lines.append(_style_line(spec.table_header))

    for key in _DECOR_KEY_TEXT:
        if key in spec.decor:
            lines.append(f"{_DECOR_KEY_TEXT[key]}：{_decor_text(spec.decor[key]) or '无'}")

    # 节角色必须放在最后：解析器要求先看到 `分节：<名>`，再看到该节的页码/页眉键。
    for name, role in spec.section_roles.items():
        lines.append(f"分节：{name}")
        if role.page_number:
            lines.append(f"{name}页码：{_page_number_text(role.page_number)}")
        if role.header is not None:
            lines.append(f"{name}页眉内容：{_decor_text(role.header) or '无'}")
        if role.footer is not None:
            lines.append(f"{name}页脚内容：{_decor_text(role.footer) or '无'}")

    return "\n".join(lines) + "\n"
