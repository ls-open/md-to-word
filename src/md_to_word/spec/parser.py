"""md_to_word.spec.parser — format.txt 格式要求语法解析器（中英双语）。

将用户声明的单行格式规范文本（中文或英文）解析为统一强类型的 TemplateSpec 对象。
具备 100% 确定性全字词法匹配，杜绝歧义与模糊推测。
"""

from __future__ import annotations

import contextvars
import re
from typing import Any, Callable, Optional
from docx.shared import Pt

from md_to_word.spec.constants import (
    DECOR_CONTENT_KEYS,
    TABLE_WIDTH_KEYS,
    ALIGN_MAP,
    MIRROR_MARGINS_MAP,
    PAGE_NUMBER_FMT,
    PAGE_SIZES_CM,
    PAGE_SIZE_MAP,
    PUNCT_COMPRESSION_MAP,
    SIZE_MAP,
    STYLE_CN,
    STYLE_EN,
    ROW_NAME_EN,
    CURRENT_SCHEMA,
    HEADING_STYLES,
    STYLE_MAP,
    TABLE_ALIGN_MAP,
    TABLE_STYLE_MAP,
    TABLE_VALIGN_MAP,
    WRONG_KEY_HINTS,
    parse_font_name,
)
from md_to_word.spec.models import MinLineSpacing, SectionRole, TemplateSpec
from md_to_word.utils.section_syntax import ROLE_NAME_RE

_S = "style"
_T = "table"

_INDENT_UNITS = {"字符": "chars", "chars": "chars", "英寸": "pt", "in": "pt"}
_SZ_ALT = "|".join(sorted(SIZE_MAP, key=len, reverse=True))
_SIZE_PAT = rf"(?P<sz>{_SZ_ALT})|(?P<num>\d+(?:\.\d+)?)pt"
_SIZE_RE = re.compile(_SIZE_PAT, re.IGNORECASE)

_RE_DECOR_TOKEN = re.compile(r"\{([^{}]*)\}")
_RE_STYLEREF = re.compile(r"^(?:样式标题|style-title)\s*[:：]\s*(.+?)\s*$", re.IGNORECASE)


def _set_once(props: dict, key: str, value: Any, what: str, desc: str) -> None:
    if key in props:
        if _english(desc):
            raise ValueError(f"{_label(what, True)} is declared twice ({desc.strip()})")
        raise ValueError(f"{_label(what, False)}写了两次/重复定义（{desc.strip()}）")
    props[key] = value


def _set_indent(props: dict, m: re.Match, desc: str, kind: str) -> None:
    itype = "hanging" if ("悬挂" in kind or "hanging" in kind.lower()) else "first_line"
    if "indent" in props:
        if props.get("indent_type") == itype:
            if _english(desc):
                raise ValueError(f"indent is declared twice ({desc.strip()})")
            raise ValueError(f"缩进写了两次/重复声明（{desc.strip()}）")
        if _english(desc):
            raise ValueError(
                "Only one indent kind is allowed per line, but this line declares both "
                "first-line and hanging indent: "
                + desc.strip()
                + "\n  They share the same underlying property. "
                "For an English reference list, `hanging-indent 0.5in` is enough."
            )
        raise ValueError(
            "缩进只能声明一种，但这一行同时出现了首行缩进与悬挂缩进："
            + desc.strip()
            + "\n  两者共用同一组底层属性。英文参考文献只需声明 hanging-indent 0.5in。"
        )
    unit_str = m.group("u") or "chars"
    unit = _INDENT_UNITS.get(unit_str, "pt" if ("in" in unit_str or "英寸" in unit_str) else "chars")
    mult = 72.0 if unit == "pt" else 1.0
    props["indent"] = float(m.group("v")) * mult
    props["indent_type"] = itype
    props["indent_unit"] = unit


_CLAUSE_TABLE: list[tuple[str, re.Pattern, Callable]] = [
    # ── 字号（支持中文字号与数字pt） ──
    (
        _S,
        _SIZE_RE,
        lambda p, m, d: _set_once(
            p,
            "font_size",
            SIZE_MAP[m.group("sz")] if m.group("sz") in SIZE_MAP else Pt(float(m.group("num"))),
            "字号/font_size",
            d,
        ),
    ),
    # ── 字形（加粗/倾斜） ──
    (_S, re.compile(r"加粗|bold", re.I), lambda p, m, d: _set_once(p, "bold", True, "加粗/bold", d)),
    (
        _S,
        re.compile(r"不加粗|not-bold", re.I),
        lambda p, m, d: _set_once(p, "bold", False, "加粗/bold", d),
    ),
    (_S, re.compile(r"倾斜|italic", re.I), lambda p, m, d: _set_once(p, "italic", True, "倾斜/italic", d)),
    (
        _S,
        re.compile(r"不倾斜|not-italic", re.I),
        lambda p, m, d: _set_once(p, "italic", False, "倾斜/italic", d),
    ),
    # ── 颜色（样式级，不是行内） ──
    # 只收十六进制色值：颜色名在不同设备上解释不一，写 #1F4E79 才是确定的。
    (
        _S,
        re.compile(r"(?:颜色|color)[#＃]?(?P<c>[0-9A-Fa-f]{6})", re.I),
        lambda p, m, d: _set_once(p, "color", m.group("c").upper(), "颜色/color", d),
    ),
    # ── 对齐 ──
    (
        _S,
        re.compile(r"居中|左对齐|右对齐|两端对齐|center|left|right|justify", re.I),
        lambda p, m, d: _set_once(p, "alignment", ALIGN_MAP[m.group(0).lower() if m.group(0).lower() in ALIGN_MAP else m.group(0)], "对齐/alignment", d),
    ),
    # ── 行距（唯一正典：倍数带「倍」/固定值带「磅/pt」/最小值） ──
    (
        _S,
        re.compile(r"(?:行距最小值|min-line-spacing)(?P<v>\d+(?:\.\d+)?)(?:磅|pt)?", re.I),
        lambda p, m, d: _set_once(
            p, "line_spacing", MinLineSpacing(float(m.group("v"))), "行距/line_spacing", d
        ),
    ),
    (
        _S,
        re.compile(r"(?:行距|line-spacing)(?P<v>\d+(?:\.\d+)?)磅|line-spacing(?P<v2>\d+(?:\.\d+)?)pt", re.I),
        lambda p, m, d: _set_once(p, "line_spacing", Pt(float(m.group("v") or m.group("v2"))), "行距/line_spacing", d),
    ),
    (
        _S,
        re.compile(r"行距(?P<v>\d+(?:\.\d+)?)倍|line-spacing(?P<v2>\d+(?:\.\d+)?)(?:倍)?", re.I),
        lambda p, m, d: _set_once(p, "line_spacing", float(m.group("v") or m.group("v2")), "行距/line_spacing", d),
    ),
    # ── 段前/段后 ──
    (
        _S,
        re.compile(r"(?:段前|space-before)(?P<v>\d+(?:\.\d+)?)(?:磅|pt)?", re.I),
        lambda p, m, d: _set_once(p, "space_before", Pt(float(m.group("v"))), "段前/space_before", d),
    ),
    (
        _S,
        re.compile(r"(?:段后|space-after)(?P<v>\d+(?:\.\d+)?)(?:磅|pt)?", re.I),
        lambda p, m, d: _set_once(p, "space_after", Pt(float(m.group("v"))), "段后/space_after", d),
    ),
    # ── 缩进（唯一正典：首行缩进N字符/首行缩进0 / 悬挂缩进0.5英寸 / indent Nchars / indent 0） ──
    (
        _S,
        re.compile(r"(?:首行缩进|indent)(?P<v>\d+(?:\.\d+)?)(?P<u>字符|英寸|in|chars)?", re.I),
        lambda p, m, d: _set_indent(p, m, d, "首行缩进"),
    ),
    (
        _S,
        re.compile(r"(?:悬挂缩进|hanging-indent)(?P<v>\d+(?:\.\d+)?)(?P<u>字符|英寸|in|chars)?", re.I),
        lambda p, m, d: _set_indent(p, m, d, "悬挂缩进"),
    ),
    (
        _S,
        re.compile(r"(?:左缩进|left-indent)(?P<v>\d+(?:\.\d+)?)(?P<u>字符|chars)?", re.I),
        lambda p, m, d: _set_once(p, "left_indent_chars", float(m.group("v")), "左缩进/left_indent", d),
    ),
    # ── 边框 ──
    (_S, re.compile(r"无边框|no-border", re.I), lambda p, m, d: _set_once(p, "no_border", True, "边框", d)),
    (
        _S,
        re.compile(
            r"(?:下边框|border-bottom-)"
            r"(?P<k>单线|双线|等宽双线|上粗下细|三线|single|double|even-double|thick-thin|triple)",
            re.I,
        ),
        lambda p, m, d: _set_once(p, "bottom_border", _BOTTOM_BORDER_KIND[m.group("k").lower()], "边框", d),
    ),
    (
        _S,
        re.compile(r"(?:边框粗|border-width)(?P<v>\d+(?:\.\d+)?)(?:磅|pt)?", re.I),
        lambda p, m, d: _set_once(p, "border_width_pt", float(m.group("v")), "边框粗", d),
    ),
    (
        _S,
        re.compile(r"(?:字距|char-spacing)(?P<v>-?\d+(?:\.\d+)?)(?:磅|pt)?", re.I),
        lambda p, m, d: _set_once(p, "char_spacing_pt", float(m.group("v")), "字距", d),
    ),
    (_S, re.compile(r"点线制表位|dot-leader-tab", re.I), lambda p, m, d: _set_once(p, "dot_leader_tab", True, "点线制表位", d)),
    (
        _S,
        re.compile(r"加入目录|join-toc", re.I),
        lambda p, m, d: _set_once(p, "join_toc", True, "加入目录（不入目录）/join-toc (no-toc)", d),
    ),
    (
        _S,
        re.compile(r"不入目录|no-toc", re.I),
        lambda p, m, d: _set_once(p, "join_toc", False, "加入目录（不入目录）/join-toc (no-toc)", d),
    ),
    (
        _S,
        re.compile(r"加入页眉|join-header", re.I),
        lambda p, m, d: _set_once(p, "join_header", True, "加入页眉（不入页眉）/join-header (no-header)", d),
    ),
    (
        _S,
        re.compile(r"不入页眉|no-header", re.I),
        lambda p, m, d: _set_once(p, "join_header", False, "加入页眉（不入页眉）/join-header (no-header)", d),
    ),
    (_S, re.compile(r"与下段同页|keep-with-next", re.I), lambda p, m, d: _set_once(p, "keep_next", True, "与下段同页", d)),
    (_S, re.compile(r"段中不分页|keep-lines", re.I), lambda p, m, d: _set_once(p, "keep_lines", True, "段中不分页", d)),
    (_S, re.compile(r"段前分页|page-break-before", re.I), lambda p, m, d: _set_once(p, "page_break_before", True, "段前分页", d)),
    (_S, re.compile(r"取消孤行控制|no-widow-control", re.I), lambda p, m, d: _set_once(p, "widow_control", False, "孤行控制", d)),
    (_S, re.compile(r"(?<!取消)孤行控制|(?<!no-)widow-control", re.I), lambda p, m, d: _set_once(p, "widow_control", True, "孤行控制", d)),
    (_S, re.compile(r"跨页重复|repeat-header", re.I), lambda p, m, d: _set_once(p, "repeat_header", True, "跨页重复", d)),
    # ── 表格属性 ──
    (
        _T,
        re.compile(r"(?:table-align-)?(居中|左对齐|右对齐|center|left|right)", re.I),
        lambda p, m, d: _set_once(p, "align", TABLE_ALIGN_MAP[m.group(1).lower() if m.group(1).lower() in TABLE_ALIGN_MAP else m.group(1)], "表格对齐", d),
    ),
    (
        _T,
        re.compile(r"三线表|全网格线|顶底线|无边框|three-line|grid|top-bottom|none", re.I),
        lambda p, m, d: _set_once(p, "style", TABLE_STYLE_MAP[m.group(0).lower() if m.group(0).lower() in TABLE_STYLE_MAP else m.group(0)], "表格边框样式", d),
    ),
    (
        _T,
        re.compile(r"(?:线宽(?P<k>上|底|表头下|内)|border-(?P<ek>top|bottom|header|inside))(?P<v>\d+(?:\.\d+)?)(?:磅|pt)?", re.I),
        lambda p, m, d: p.setdefault("widths", {}).__setitem__(
            TABLE_WIDTH_KEYS["border-" + m.group("ek").lower()] if m.group("ek") else TABLE_WIDTH_KEYS["线宽" + m.group("k")],
            float(m.group("v")),
        ),
    ),
    (
        # 行不跨页：Word 的「允许跨页断行」取消勾选。默认不设——一行拆不拆是排版判断，
        # 表里有长段落时钉住反而会把整行推到下一页、留下大片空白，所以交给作者声明。
        _T,
        re.compile(r"行不跨页|no-row-split", re.I),
        lambda p, m, d: _set_once(p, "no_row_split", True, "行不断页", d),
    ),
    (
        _T,
        re.compile(r"(?:单元格垂直(?P<k>居中|顶端|底端)|valign-(?P<ek>center|top|bottom))", re.I),
        lambda p, m, d: _set_once(
            p, "valign", TABLE_VALIGN_MAP[m.group("ek").lower() if m.group("ek") else m.group("k")], "单元格垂直对齐", d
        ),
    ),
    (
        _T,
        re.compile(r"(?:单元格内边距|cell-margin)(?P<v>\d+(?:\.\d+)?)cm", re.I),
        lambda p, m, d: _set_once(p, "cell_margin_cm", float(m.group("v")), "单元格内边距", d),
    ),
    (
        # 表后间距：表格没有段前段后，留白只能靠表格之后的空段落撑出来。
        # 表前不留这个口子——上面那段通常是表题，它的「段后」本来就能改。
        _T,
        re.compile(r"(?:表后间距|space-after)(?P<v>\d+(?:\.\d+)?)(?:磅|pt)?", re.I),
        lambda p, m, d: _set_once(p, "space_after_pt", float(m.group("v")), "表后间距", d),
    ),
]

# 消息语言：`parse_format(lang=…)` 在解析期间设置；显式语言优先，否则跟随这一行的文字。
# 用 ContextVar 而不是全局变量：MCP 会在同一进程里并发处理请求，模块级状态会串语言。
_MSG_LANG: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "mdw_spec_msg_lang", default=None
)


def _english(desc: str) -> bool:
    """错误文案跟随输入语言：显式语言优先；否则这一行没有中日韩字符就说英文。"""
    lang = _MSG_LANG.get()
    if lang in ("zh", "en"):
        return lang == "en"
    return not re.search(r"[\u4e00-\u9fff]", desc or "")


def _who(name: str, english: bool) -> str:
    """样式名按用户的语言回显：中文源回中文名，英文源回英文名。"""
    if english:
        return STYLE_EN.get(name, ROW_NAME_EN.get(name, name))
    return STYLE_CN.get(name, name)


def _label(what: str, english: bool) -> str:
    """`字号/font_size` 这种双语标签按语言取一半；只有一侧时原样返回。"""
    if "/" not in what:
        return what
    zh, _, en = what.partition("/")
    return en.strip() if english else zh.strip()


# (匹配模式, 中文提示, 英文提示)——英文为 None 表示该写法只可能出现在中文输入里
_HINTS = [
    # ── 行距纠偏（引导到唯一正典：行距N倍 / 行距N磅）──
    (re.compile(r"^行距\d+(?:\.\d+)?$"), "行距必须带单位「倍」或「磅」（如 行距1.5倍、行距20磅，英文：line-spacing 1.5 / line-spacing 20pt）", None),
    (re.compile(r"固定值|固定行距|fixed-line-spacing"), "固定磅值行距请统一写「行距N磅」（如 行距20磅，英文：line-spacing 20pt）", "Write a fixed line height as `line-spacing 20pt`."),
    (re.compile(r"^\d+(?:\.\d+)?倍(?:行距)?$"), "行距倍数请统一写「行距N倍」（如 行距1.5倍，英文：line-spacing 1.5）", None),
    (re.compile(r"^(?:单倍|双倍)(?:行距)?$"), "行距倍数请统一写「行距1.0倍」或「行距2.0倍」（英文：line-spacing 1.0）", None),
    (re.compile(r"最小行距|line-spacing-min"), "行距最小值请统一写「行距最小值N磅」（英文：min-line-spacing N pt）", "Write a minimum line height as `min-line-spacing 25pt`."),
    (re.compile(r"行间距"), "行距请统一写「行距N倍」或「行距N磅」（英文：line-spacing N）", None),
    # ── 缩进纠偏（引导到唯一正典：首行缩进N字符 / 首行缩进0）──
    (re.compile(r"^(?:无缩进|不缩进|no-indent)$"), "免缩进请统一写「首行缩进0」（英文：indent 0）", "Write no indent as `indent 0`."),
    (re.compile(r"^缩进\d"), "首行缩进请统一写「首行缩进N字符」（如 首行缩进2字符，英文：indent 2chars）", None),
    # ── 字号纠偏 ──
    (re.compile(r"^\d+(?:\.\d+)?磅$"), "数值字号必须带单位 pt（如 12pt）；「磅」仅用于行距/段前/段后/线宽", None),
    (re.compile(r"^\d+(?:\.\d+)?$"), "数值字号必须带单位 pt（如 12pt、10.5pt）或使用中文字号（如 小四、五号）", "A bare number is ambiguous: write a font size such as `12pt`."),
    # ── 字形与边框纠偏 ──
    (re.compile(r"斜体"), "字体倾斜请写「倾斜」（英文：italic）", None),
    (re.compile(r"下划线"), "下边框请写「下边框单线」（Word 字符级下划线不受模板样式控制）", None),
    # ── 英文否定式：正典写法是 not-bold / not-italic，中间必须带连字符 ──
    (re.compile(r"^(?:not|no)$", re.I), None,
     "To cancel a style, write `not-bold` or `not-italic` (with a hyphen)."),
    (re.compile(r"^(?:notbold|notitalic|notbolditalic)$", re.I), None,
     "Write `not-bold` / `not-italic` (hyphenated)."),
]


def _unknown_word_msg(word: str, name: str, desc: str, lineno: Optional[int]) -> str:
    english = _english(desc)
    where = (f"Line {lineno}: " if english else f"第 {lineno} 行 ") if lineno else ""
    hints = [en if english else zh for pat, zh, en in _HINTS if pat.search(word)]
    hint = hints[0] if hints else ""
    if english:
        tail = f"\n  {hint}" if hint else ""
        return (
            f"{where}{_who(name, True)}: unknown property word `{word}`.{tail}\n"
            f"  Properties use the canonical English (or Chinese) spelling, separated by spaces.\n"
            f"  Line: {desc.strip()}"
        )
    hint = f"（是不是想写 {hint}？）" if hint else ""
    return (
        f"{where}{_who(name, False)}: 不认识属性词「{word}」{hint}\n"
        f"  属性须按中/英标准写法书写，词间用空格分隔。\n"
        f"  原文：{desc.strip()}"
    )


# 组合词前缀（中英文中把参数用空格分立时，如 `line-spacing 1.5`、`行距 1.5倍`、`indent 0`）
_COMPOUND_PREFIXES = {
    # 英文
    "line-spacing",
    "min-line-spacing",
    "space-before",
    "space-after",
    "indent",
    "hanging-indent",
    "left-indent",
    "border-top",
    "border-bottom",
    "border-header",
    "border-inside",
    "border-width",
    "valign",
    "cell-margin",
    "char-spacing",
    "table-align",
    # 中文（仅支持正典前缀后带空格的规整分离）
    "行距",
    "行距最小值",
    "段前",
    "段后",
    "首行缩进",
    "悬挂缩进",
    "左缩进",
    "线宽上",
    "线宽底",
    "线宽表头下",
    "线宽内",
    "边框粗",
    "字距",
    "表格对齐",
    "单元格垂直",
    "单元格内边距",
    "表后间距",
}


def _normalize_tokens(raw_words: list[str]) -> list[str]:
    """将属性词及其紧随的参数（如 ['line-spacing', '1.5']、['行距', '1.5倍']）归一化为单一 token。"""
    normalized: list[str] = []
    i = 0
    n = len(raw_words)
    while i < n:
        w = raw_words[i]
        w_lower = w.lower()
        if w_lower in _COMPOUND_PREFIXES and i + 1 < n:
            next_w = raw_words[i + 1]
            if w_lower == "valign":
                normalized.append(f"valign-{next_w}")
            elif w_lower in ("table-align", "表格对齐"):
                normalized.append(f"table-align-{next_w}")
            else:
                normalized.append(f"{w_lower}{next_w}")
            i += 2
            continue
        normalized.append(w)
        i += 1
    return normalized


def _consume(props: dict, words: list[str], mode: str, name: str, desc: str, lineno: Optional[int]) -> None:
    tokens = _normalize_tokens(words)
    for token in tokens:
        hit = False
        for m_mode, pat, action in _CLAUSE_TABLE:
            if m_mode != mode:
                continue
            m = pat.fullmatch(token)
            if m:
                action(props, m, desc)
                hit = True
                break
        if not hit:
            raise ValueError(_unknown_word_msg(token, name, desc, lineno))


_CLAUSE_WORD_HINT = re.compile(
    r"行距|段前|段后|缩进|加粗|倾斜|对齐|居中|边框|制表位|加入目录|不入目录|加入页眉|不入页眉|与下段同页|跨页重复|段中不分页|段前分页|孤行控制|颜色"
    r"|\b(?:line-spacing|space-before|space-after|indent|bold|italic|left|right|center|justify|repeat-header|keep-with-next|join-toc|no-toc|join-header|no-header)\b",
    re.I,
)


def _consumable_word(word: str) -> bool:
    w_clean = word.lower()
    if w_clean in _COMPOUND_PREFIXES:
        return True
    return any(m_mode == _S and pat.fullmatch(word) for m_mode, pat, _ in _CLAUSE_TABLE)


def _split_font(
    words: list[str], name: str, desc: str, lineno: Optional[int]
) -> tuple[list[str], list[str]]:
    size_i = next((i for i, w in enumerate(words) if _SIZE_RE.fullmatch(w)), None)
    if size_i is None:
        size_i = next((i for i, w in enumerate(words) if _consumable_word(w)), len(words))
    font_words = words[:size_i]
    for w in font_words:
        if re.match(r"^\d+(?:\.\d+)?$", w):
            raise ValueError(_unknown_word_msg(w, name, desc, lineno))
        if any(pat.search(w) for pat, _zh, _en in _HINTS):
            raise ValueError(_unknown_word_msg(w, name, desc, lineno))
    font_text = " ".join(font_words)
    if font_words and (_CLAUSE_WORD_HINT.search(font_text) or _SIZE_RE.search(font_text)):
        if _english(desc):
            raise ValueError(
                f"{_who(name, True)}: the font segment `{font_text}` contains a property word.\n"
                f"  Separate the font name from the size and properties with a space "
                f"(e.g. `Times New Roman 12pt ...`).\n"
                f"  Line: {desc.strip()}"
            )
        raise ValueError(
            f"{_who(name, False)}: 字体段「{font_text}」里混进了属性词。\n"
            f"  字体与后面的字号/属性之间必须留空格（如 `Times New Roman 12pt …`）。\n"
            f"  原文：{desc.strip()}"
        )
    font = parse_font_name(font_text)
    if font_words and not font:
        raise ValueError(_unknown_word_msg(font_words[0], name, desc, lineno))
    return font or [], words[size_i:]


_TOC_INELIGIBLE = {
    "Body Text": "正文",
    "First Paragraph": "首段",
    "Normal": "普通",
    "Compact": "紧凑",
}


def _check_clause_preconditions(props: dict, style_name: str, desc: str, lineno: Optional[int]) -> None:
    english = _english(desc)
    where = (f"Line {lineno}: " if english else f"第 {lineno} 行 ") if lineno else ""
    who = _who(style_name, english)
    tail = f"\n  Line: {desc.strip()}" if english else f"\n  原文：{desc.strip()}"
    canonical = STYLE_MAP.get(style_name, style_name)

    if "border_width_pt" in props and props.get("bottom_border") not in _BOTTOM_BORDER_KIND.values():
        raise ValueError(
            f"{where}{who}: `border-width` is set, but no single or double bottom border was declared.{tail}"
            if english
            else f"{where}{who}: 写了「边框粗 / border-width」，却没声明下边框线型。{tail}"
        )

    if props.get("repeat_header") and style_name not in ("表头", "Table Header"):
        raise ValueError(
            f"{where}{who}: `repeat-header` only applies to the table header row.{tail}"
            if english
            else f"{where}{who}: 「跨页重复 / repeat-header」只能写在表头行。{tail}"
        )

    if "join_toc" in props:
        if canonical in _TOC_INELIGIBLE:
            raise ValueError(
                f"{where}{who}: `join-toc` / `no-toc` cannot be declared on body styles.{tail}"
                if english
                else f"{where}{who}: 「加入目录 / 不入目录」不能写在正文类样式上。{tail}"
            )
        if canonical in HEADING_STYLES:
            raise ValueError(
                f"{where}{who}: built-in heading styles already map to the TOC hierarchy and ignore "
                f"`no-toc` in Word; to exclude a specific heading (e.g. Acknowledgments), append "
                f"`{{.unlisted}}` on that heading line in Markdown.{tail}"
                if english
                else f"{where}{who}: 内置一～六级标题在 Word 目录域下固定按大纲级别收录，样式层的"
                f"「加入目录 / 不入目录」对其无效；若需个别章节不进目录，请在稿件该行末尾写 "
                f"`# 标题 {{不入目录}}` 或 `# 标题 {{.unlisted}}`。{tail}"
            )

    if "join_header" in props and (canonical in _TOC_INELIGIBLE or canonical in HEADING_STYLES):
        raise ValueError(
            f"{where}{who}: `join-header` / `no-header` does not apply to body or built-in heading styles.{tail}"
            if english
            else f"{where}{who}: 「加入页眉 / 不入页眉」不能写在正文类或内置各级标题样式上。{tail}"
        )

    if props.get("join_toc") is False and props.get("join_header") is True:
        raise ValueError(
            f"{where}{who}: `no-toc` and `join-header` cannot be combined: under Word's standard TOC "
            f"field (`TOC \\o \\u`), promoting a paragraph to `Heading 1` for `{{style-title:Heading 1}}` "
            f"automatically puts it into the TOC. Choose `join-toc join-header`, `no-toc no-header`, or "
            f"use a `{{{{< section >}}}}` break in Markdown if both are required.{tail}"
            if english
            else f"{where}{who}: 「不入目录」与「加入页眉」不能同时声明：在标准 Word 目录域（TOC \\o \\u）下，"
            f"只有映射到 `Heading 1` 才能切换 `{{样式标题:Heading 1}}` 页眉，而 `Heading 1` 必然进入目录。"
            f"请改为「加入目录 加入页眉」或「不入目录 不入页眉」（确需不进目录又改页眉时，请在稿件中用 "
            f"`{{{{< section >}}}}` 分节独立设置页眉）。{tail}"
        )


def parse_style_props(style_name: str, desc: str, lineno: Optional[int] = None) -> dict[str, Any]:
    words = desc.split()
    props: dict[str, Any] = {"style_name": style_name}
    font_names, rest = _split_font(words, style_name, desc, lineno)
    if font_names:
        props["font_name"] = font_names
    _consume(props, rest, _S, style_name, desc, lineno)
    _check_clause_preconditions(props, style_name, desc, lineno)
    return props


def parse_table_props(desc: str, lineno: Optional[int] = None) -> dict[str, Any]:
    table: dict[str, Any] = {}
    _consume(table, desc.split(), _T, "表格", desc, lineno)
    return table


def decor_token_to_field(tok: str) -> Optional[str]:
    tok_clean = tok.strip().lower()
    if tok_clean in ("页码", "page"):
        return "PAGE   \\* MERGEFORMAT "
    if tok_clean in ("总页数", "total-pages"):
        return "NUMPAGES   \\* MERGEFORMAT "
    m = _RE_STYLEREF.match(tok.strip())
    if m:
        return 'STYLEREF  "%s"   \\* MERGEFORMAT ' % m.group(1)
    return None


def parse_decor_content(text: str, lineno: Optional[int] = None, key: Optional[str] = None) -> list[tuple[str, str]]:
    parts: list[tuple[str, str]] = []
    pos = 0
    for m in _RE_DECOR_TOKEN.finditer(text):
        if m.start() > pos:
            parts.append(("text", text[pos : m.start()]))
        tok = m.group(1).strip()
        instr = decor_token_to_field(tok)
        if instr is None:
            if _english(text):
                where = f"Line {lineno}: " if lineno else ""
                whose = f"{key}: " if key else ""
                raise ValueError(
                    f'{where}{whose}unknown header/footer field "{{{tok}}}"; '
                    "use {page}, {total-pages} or {style-title:<style name>}"
                )
            where = f"第 {lineno} 行" if lineno else ""
            whose = f"「{key}」" if key else ""
            raise ValueError(
                f"{where}{whose} 未知的页眉/页脚域标记 \"{{{tok}}}\"；"
                f"可用：{{页码}}/{{page}}, {{总页数}}/{{total-pages}}, {{样式标题:<样式名>}}"
            )
        parts.append(("field", instr))
        pos = m.end()
    if pos < len(text):
        parts.append(("text", text[pos:]))
    return parts


def parse_page_number(desc: str, lineno: Optional[int] = None) -> tuple[str, int]:
    tokens = desc.split()
    valid = " ".join(PAGE_NUMBER_FMT.keys())
    bad = ValueError(
        f"Line {lineno}: unrecognised page-number format: {desc}\n"
        f"  Write: Page Number: <format> [start <N>]; formats: {valid}"
        if _english(desc)
        else f"第 {lineno} 行「页码/Page Number」格式不认识：{desc}\n"
        f"  应写：页码：<格式> [起始<N>]；可用格式：{valid}"
    )
    if not tokens or tokens[0] not in PAGE_NUMBER_FMT:
        raise bad
    fmt = PAGE_NUMBER_FMT[tokens[0]]
    rest = " ".join(tokens[1:])
    if not rest:
        return fmt, 1
    m = re.fullmatch(r"(?:起始|start)\s*(\d+)", rest, re.I)
    if not m:
        raise bad
    return fmt, int(m.group(1))


def parse_role_page_number(desc: str, lineno: Optional[int] = None) -> tuple[str, Optional[int]]:
    """节角色的页码：`小写罗马 起始1`；不写起始表示接着上一节编。"""
    tokens = desc.split()
    valid = " ".join(PAGE_NUMBER_FMT.keys())
    if _english(desc):
        bad = ValueError(
            f"Line {lineno}: unrecognised section page-number format: {desc}\n"
            f"  Write: <role> page-number: <format> [start <N>]; formats: {valid}. "
            "Omit `start` to continue numbering from the previous section."
        )
    else:
        bad = ValueError(
            f"第 {lineno} 行「节页码」格式不认识：{desc}\n"
            f"  应写：<节名>页码：<格式> [起始<N>]；可用格式：{valid}"
            "；不写「起始」表示接着上一节编"
        )
    if not tokens or tokens[0] not in PAGE_NUMBER_FMT:
        raise bad
    fmt = PAGE_NUMBER_FMT[tokens[0]]
    rest = tokens[1:]
    start: Optional[int] = None
    if rest:
        m = re.fullmatch(r"(?:起始|start)(\d+)", rest[0], re.I)
        if m and len(rest) == 1:
            start = int(m.group(1))
        elif rest[0] in ("起始", "start") and len(rest) == 2 and rest[1].isdigit():
            start = int(rest[1])
        else:
            raise bad
    return fmt, start


def parse_margins(desc: str, lineno: Optional[int] = None) -> dict[str, float]:
    margins: dict[str, float] = {}
    tokens = desc.split()
    # 支持组合成 ['top', '2.54cm', 'bottom', '2.54cm'] 或 ['上2.54cm', '下2.54cm']
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        # 英文分开写法: top 2.54cm
        if tok.lower() in ("top", "bottom", "left", "right") and i + 1 < len(tokens):
            val_m = re.fullmatch(r"(\d+(?:\.\d+)?)(?:cm)?", tokens[i + 1])
            if val_m:
                margins[tok.lower()] = float(val_m.group(1))
                i += 2
                continue
        # 中文紧凑写法: 上2.54cm
        m = re.fullmatch(r"(上|下|左|右|top|bottom|left|right)(\d+(?:\.\d+)?)cm", tok, re.I)
        if m:
            k = m.group(1).lower()
            k = {"上": "top", "下": "bottom", "左": "left", "右": "right"}.get(k, k)
            margins[k] = float(m.group(2))
            i += 1
            continue
        if _english(desc):
            raise ValueError(f"Line {lineno}: unrecognised margin item: {tok}")
        raise ValueError(f"第 {lineno} 行页边距项不认识：{tok}")
    if len(margins) != 4:
        if _english(desc):
            raise ValueError(
                f"Line {lineno}: margins need all four sides (top/bottom/left/right): {desc}")
        raise ValueError(f"第 {lineno} 行页边距必须包含上/下/左/右（top/bottom/left/right）四项：{desc}")
    return margins


def _bad_value(
    lineno: Optional[int], key: str, desc: str, should: str, why: str = "",
    *, should_en: Optional[str] = None, why_en: Optional[str] = None,
) -> ValueError:
    """值不认识。英文分支要有自己的 `should_en` / `why_en`，不能只把标签折成英文。"""
    if _english(desc):
        label = key.split("/")[-1].strip() if "/" in key else key
        should_text = should_en if should_en is not None else should
        why_text = why_en if why_en is not None else why
        return ValueError(
            f"Line {lineno}: unrecognised value for `{label}`: {desc}"
            + (f"\n  {why_text}" if why_text else "")
            + f"\n  Expected: {label}: {should_text}"
        )
    return ValueError(
        f"第 {lineno} 行「{key}」的值不认识：{desc}"
        + (f"\n  {why}" if why else "")
        + f"\n  应写：{key}：{should}"
    )


def _line_margins(spec: TemplateSpec, desc: str, lineno: int) -> None:
    spec.margins = parse_margins(desc, lineno)


def _line_paper(spec: TemplateSpec, desc: str, lineno: int) -> None:
    if desc not in PAGE_SIZE_MAP:
        raise _bad_value(lineno, "纸张/Paper", desc, "A4|Letter")
    spec.page_size = PAGE_SIZE_MAP[desc]


def _line_proofing_lang(spec: TemplateSpec, desc: str, lineno: int) -> None:
    if not re.fullmatch(r"[A-Za-z]{2}(?:-[A-Za-z]{2,4})?", desc):
        raise _bad_value(lineno, "校对语言/Proofing Language", desc, "zh-CN / en-US")
    spec.proofing_lang = desc


def _line_distance(field_name: str, key: str) -> Callable[[TemplateSpec, str, int], None]:
    def handler(spec: TemplateSpec, desc: str, lineno: int) -> None:
        m = re.fullmatch(r"(\d+(?:\.\d+)?)cm", desc)
        if not m:
            raise _bad_value(lineno, key, desc, "1.4cm")
        setattr(spec, field_name, float(m.group(1)))

    return handler


def _line_gutter(spec: TemplateSpec, desc: str, lineno: int) -> None:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)cm", desc)
    if not m:
        raise _bad_value(lineno, "装订线/Gutter", desc, "1cm")
    spec.gutter_cm = float(m.group(1))


def _line_mirror_margins(spec: TemplateSpec, desc: str, lineno: int) -> None:
    val = MIRROR_MARGINS_MAP.get(desc.strip().lower())
    if val is None:
        raise _bad_value(lineno, "对称页边距/Mirror Margins", desc, "开 / 关 (on / off)",
                         should_en="on / off")
    spec.mirror_margins = val


def _line_punctuation_compression(spec: TemplateSpec, desc: str, lineno: int) -> None:
    val = PUNCT_COMPRESSION_MAP.get(desc.strip().lower())
    if val is None:
        raise _bad_value(
            lineno,
            "标点压缩/Punctuation Compression",
            desc,
            "压缩 / 不压缩 / 压缩含日文假名 (compress / none / kana)",
            should_en="compress / none / kana",
        )
    spec.punctuation_compression = val


def _line_doc_grid(spec: TemplateSpec, desc: str, lineno: int) -> None:
    m = re.fullmatch(r"(?:每页(\d+)行|(\d+)\s*lines)", desc, re.I)
    if not m:
        raise _bad_value(lineno, "文档网格/Document Grid", desc, "每页22行 (22 lines)")
    n = int(m.group(1) or m.group(2))
    if not 1 <= n <= 200:
        raise _bad_value(
            lineno, "文档网格/Document Grid", desc, "每页22行 (22 lines)",
            why="行数要在 1–200 之间 / line count must be 1–200",
            should_en="22 lines per page", why_en="line count must be 1–200",
        )
    spec.doc_grid_lines = n


# 下边框线型：中文写法与英文写法都收敛到同一组内部值（`template/generator.py` 的
# BOTTOM_BORDER_STYLE 按它取 OOXML 线型）
_BOTTOM_BORDER_KIND = {
    "单线": "single", "single": "single",
    "双线": "double", "double": "double",
    "等宽双线": "even", "even-double": "even",
    "上粗下细": "thickThin", "thick-thin": "thickThin",
    "三线": "triple", "triple": "triple",
}




def _line_equation_number(spec: TemplateSpec, desc: str, lineno: int) -> None:
    """公式编号放在哪：`右侧`（默认，靠版心右边）或 `紧跟`（公式后面）。"""
    value = {"右侧": "right", "right": "right",
             "紧跟": "inline", "inline": "inline"}.get(desc.strip().lower())
    if value is None:
        raise _bad_value(
            lineno, "公式编号/Equation Number", desc,
            "右侧 (right) 或 紧跟 (inline)",
            why="右侧=编号靠版心右边；紧跟=编号直接跟在公式后面",
            should_en="right or inline",
            why_en="right = at the right margin; inline = right after the equation",
        )
    spec.equation_number = value


_EQ_FORMAT_KNOWN = ("{c}", "{n}")


def _make_equation_format(attr: str, what: str) -> Callable[[TemplateSpec, str, int], None]:
    """编号外观写法 → 解析器。正文与附录共用同一条规则（只认 `{n}` 与 `{c}`）。"""

    def handler(spec: TemplateSpec, desc: str, lineno: int) -> None:
        value = desc.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if value.count("{") != value.count("}"):
            raise _bad_value(
                lineno, what, desc, "（{c}-{n}）",
                why="花括号要成对：{n} 是序号，{c} 是章号",
                should_en="({c}-{n})",
                why_en="braces must pair: {n} is the sequence number, {c} is the chapter number",
            )
        found = set(re.findall(r"\{[^{}]*\}", value))
        unknown = found - set(_EQ_FORMAT_KNOWN)
        if unknown:
            raise _bad_value(
                lineno, what, desc, "（{c}-{n}）",
                why=f"只认 {{n}}（序号）与 {{c}}（章号），认不出 {'、'.join(sorted(unknown))}",
                should_en="({c}-{n})",
                why_en="only {n} (sequence) and {c} (chapter) are understood; unknown: "
                       + ", ".join(sorted(unknown)),
            )
        if "{n}" not in found:
            raise _bad_value(
                lineno, what, desc, "（{n}）",
                why="必须包含 {n}——它是编号里的序号",
                should_en="({n})",
                why_en="must contain {n}: it is the sequence number",
            )
        setattr(spec, attr, value)

    return handler


_line_equation_format = _make_equation_format(
    "equation_number_format", "公式编号格式/Equation Number Format"
)
_line_appendix_equation_format = _make_equation_format(
    "appendix_equation_number_format", "附录公式编号格式/Appendix Equation Number Format"
)


def _line_decor(key: str) -> Callable[[TemplateSpec, str, int], None]:
    def handler(spec: TemplateSpec, desc: str, lineno: int) -> None:
        spec.decor[DECOR_CONTENT_KEYS[key]] = (
            [] if desc in ("无", "none", "None") else parse_decor_content(desc, lineno, key)
        )

    return handler


ROLE_FIELD_SUFFIXES = (
    ("页眉内容", "header"),
    ("页脚内容", "footer"),
    ("页码", "page"),
    (" header", "header"),
    (" footer", "footer"),
    (" page-number", "page"),
)


def _role_key(key: str) -> Optional[tuple[str, str]]:
    """`正文页码` → ("正文", "page")；不是节角色专用键时返回 None。"""
    for suffix, field in ROLE_FIELD_SUFFIXES:
        if key.endswith(suffix) and len(key) > len(suffix):
            return key[: -len(suffix)].strip(), field
    return None


def _line_section_role(spec: TemplateSpec, desc: str, lineno: int) -> None:
    name = desc.strip()
    if not ROLE_NAME_RE.match(name):
        if _english(desc):
            raise ValueError(
                f"Line {lineno}: invalid section role name: {name!r}\n"
                "  Use letters, digits, underscores, hyphens or CJK characters, no spaces."
            )
        raise ValueError(
            f"第 {lineno} 行「分节」的角色名不合法：{name!r}\n"
            "  角色名用字母、数字、下划线、连字符或汉字，不能含空格。"
        )
    if name in spec.section_roles:
        if _english(desc):
            raise ValueError(f"Line {lineno}: section role {name!r} is declared twice: {desc}")
        raise ValueError(f"第 {lineno} 行节角色「{name}」重复声明：{desc}")
    spec.section_roles[name] = SectionRole(name)


_LINE_KEYS: dict[str, Callable[[TemplateSpec, str, int], None]] = {
    # 中文
    "西文字体": lambda s, d, ln: setattr(s, "default_latin", d),
    "页边距": _line_margins,
    "校对语言": _line_proofing_lang,
    "标点压缩": _line_punctuation_compression,
    "页眉距边界": _line_distance("header_distance", "页眉距边界"),
    "页脚距边界": _line_distance("footer_distance", "页脚距边界"),
    "纸张": _line_paper,
    "装订线": _line_gutter,
    "对称页边距": _line_mirror_margins,
    "文档网格": _line_doc_grid,
    "公式编号": _line_equation_number,
    "公式编号格式": _line_equation_format,
    "附录公式编号格式": _line_appendix_equation_format,
    "页码": lambda s, d, ln: setattr(s, "page_number", parse_page_number(d, ln)),
    "分节": _line_section_role,
    "Section": _line_section_role,
    "表格": lambda s, d, ln: setattr(s, "table", parse_table_props(d, ln)),
    "表头": lambda s, d, ln: setattr(s, "table_header", parse_style_props("表头", d, ln)),
    # 英文
    "Font": lambda s, d, ln: setattr(s, "default_latin", d),
    "Margins": _line_margins,
    "Proofing Language": _line_proofing_lang,
    "Punctuation Compression": _line_punctuation_compression,
    "Header Distance": _line_distance("header_distance", "Header Distance"),
    "Footer Distance": _line_distance("footer_distance", "Footer Distance"),
    "Paper": _line_paper,
    "Gutter": _line_gutter,
    "Mirror Margins": _line_mirror_margins,
    "Document Grid": _line_doc_grid,
    "Equation Number": _line_equation_number,
    "Equation Number Format": _line_equation_format,
    "Appendix Equation Number Format": _line_appendix_equation_format,
    "Page Number": lambda s, d, ln: setattr(s, "page_number", parse_page_number(d, ln)),
    "Table": lambda s, d, ln: setattr(s, "table", parse_table_props(d, ln)),
    "Table Header": lambda s, d, ln: setattr(s, "table_header", parse_style_props("表头", d, ln)),
    **{key: _line_decor(key) for key in DECOR_CONTENT_KEYS},
}

_LINE_KEY_ALIAS_GROUPS = (
    (("西文字体", "Font"), "latin_font"),
    (("页边距", "Margins"), "margins"),
    (("校对语言", "Proofing Language"), "proofing_language"),
    (("标点压缩", "Punctuation Compression"), "punctuation_compression"),
    (("页眉距边界", "Header Distance"), "header_distance"),
    (("页脚距边界", "Footer Distance"), "footer_distance"),
    (("纸张", "Paper"), "paper"),
    (("装订线", "Gutter"), "gutter"),
    (("对称页边距", "Mirror Margins"), "mirror_margins"),
    (("文档网格", "Document Grid"), "document_grid"),
    (("公式编号", "Equation Number"), "equation_number"),
    (("公式编号格式", "Equation Number Format"), "equation_number_format"),
    (("附录公式编号格式", "Appendix Equation Number Format"), "appendix_equation_number_format"),
    (("页码", "Page Number"), "page_number"),
    (("分节", "Section"), "section"),
    (("表格", "Table"), "table"),
    (("表头", "Table Header"), "table_header"),
)
_LINE_KEY_CANONICAL = {
    alias: canonical
    for aliases, canonical in _LINE_KEY_ALIAS_GROUPS
    for alias in aliases
}
_LINE_KEY_CANONICAL.update({
    key: f"decor:{kind}:{which}"
    for key, (kind, which) in DECOR_CONTENT_KEYS.items()
})


_SCHEMA_RE = re.compile(r"^#\s*schema\s*:\s*(\d+)\s*$", re.I)


def _read_schema_version(text: str, english: bool) -> int:
    """Only the exact current schema header is accepted."""
    first = next(
        (line.strip().lstrip("\ufeff") for line in (text or "").splitlines() if line.strip()),
        "",
    )
    match = _SCHEMA_RE.match(first)
    if match is None:
        if english:
            raise ValueError(
                f"The format file must start with `# schema: {CURRENT_SCHEMA}`. "
                "The current format accepts this schema only."
            )
        raise ValueError(
            f"格式文件第一行必须写 `# schema: {CURRENT_SCHEMA}`。"
            "当前规范只接受这一版声明。"
        )
    declared = match.group(1)
    if declared != str(CURRENT_SCHEMA):
        if english:
            raise ValueError(
                f"The format file declares `# schema: {declared}`, but the current format "
                f"accepts `# schema: {CURRENT_SCHEMA}` only. Generate the format file "
                "for the current schema and export again."
            )
        raise ValueError(
            f"格式文件声明了 `# schema: {declared}`，当前规范只接受 "
            f"`# schema: {CURRENT_SCHEMA}`。请按当前规范生成格式文件后重新导出。"
        )
    return CURRENT_SCHEMA


def parse_format(text: str, lang: Optional[str] = None) -> TemplateSpec:
    """解析格式要求文本（中英双语） → TemplateSpec。

    `lang` 是**消息语言**（`zh` / `en`）。不传时沿用「跟着这一行的文字走」；
    流水线/校验/生成器都会传，英文用户看到的报错因此不再混中文。
    """
    token = _MSG_LANG.set(lang if lang in ("zh", "en") else None)
    try:
        return _parse_format(text, lang)
    finally:
        _MSG_LANG.reset(token)


def _parse_format(text: str, lang: Optional[str]) -> TemplateSpec:
    if lang in ("zh", "en"):
        english = lang == "en"
    else:
        visible = "\n".join(
            line for line in text.split("\n") if not line.strip().startswith("#")
        )
        english = _english(visible)
    schema = _read_schema_version(text, english)

    spec = TemplateSpec(schema_version=schema)
    seen_keys: dict[str, int] = {}

    for lineno, raw in enumerate(text.split("\n"), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue

        colon = [i for i in (line.find(":"), line.find("：")) if i >= 0]
        if colon:
            cut = min(colon)
            parts = [line[:cut], line[cut + 1:]]
        else:
            parts = [line]
        if len(parts) != 2:
            if english:
                raise ValueError(
                    f"Line {lineno} has no colon and cannot be parsed: {line!r}\n"
                    "  Write every line as `Key: Value` (both : and ： are accepted)."
                )
            raise ValueError(
                f"第 {lineno} 行缺少冒号，无法解析：{line!r}\n"
                f"  每行须写成「Key: Value」或「键名：属性值」（冒号支持 : 或 ：）。"
            )

        key = parts[0].strip()
        desc = parts[1].strip()
        if not desc:
            if english:
                raise ValueError(
                    f"Line {lineno}: `{key}` has no value: {line!r}\n"
                    "  Write `none` to empty a container."
                )
            raise ValueError(
                f"第 {lineno} 行的「{key}」没有提供参数值：{line!r}\n"
                f"  如需设置为空容器请填写「无」或「none」。"
            )

        handler = _LINE_KEYS.get(key)
        if handler is not None:
            canonical = _LINE_KEY_CANONICAL.get(key, key)
            # 「分节：X」可以出现多次（每个角色一行），不算重复键
            if canonical in seen_keys and canonical != "section":
                if english:
                    raise ValueError(
                        f"Line {lineno}: `{key}` is declared twice (first at line "
                        f"{seen_keys[canonical]}): {line}"
                    )
                raise ValueError(
                    f"第 {lineno} 行「{key}」重复定义（前一次在第 {seen_keys[canonical]} 行）：{line}"
                )
            seen_keys[canonical] = lineno
            handler(spec, desc, lineno)
            continue

        role_key = _role_key(key)
        if role_key is not None:
            role_name, field = role_key
            owner = spec.section_roles.get(role_name)
            if owner is None:
                if english:
                    declared = ", ".join(spec.section_roles) or "(the format file declares none)"
                    raise ValueError(
                        f"Line {lineno}: `{key}` uses undeclared section role {role_name!r}.\n"
                        f"  Declare it first with `Section: {role_name}`; declared: {declared}"
                    )
                declared = "、".join(spec.section_roles) or "（格式文件还没声明任何节角色）"
                raise ValueError(
                    f"第 {lineno} 行「{key}」：节角色「{role_name}」没有声明。\n"
                    f"  先在格式文件里写一行「分节：{role_name}」；已声明：{declared}"
                )
            seen = f"role:{role_name}:{field}"
            if seen in seen_keys:
                if english:
                    raise ValueError(
                        f"Line {lineno}: `{key}` is declared twice (first at line "
                        f"{seen_keys[seen]}): {line}"
                    )
                raise ValueError(
                    f"第 {lineno} 行「{key}」重复定义（前一次在第 {seen_keys[seen]} 行）：{line}"
                )
            seen_keys[seen] = lineno
            if field == "page":
                owner.page_number = parse_role_page_number(desc, lineno)
            elif desc in ("无", "none", "None"):
                setattr(owner, field, [])
            else:
                setattr(owner, field, parse_decor_content(desc, lineno, key))
            continue

        if key not in STYLE_MAP:
            valid_styles = "、".join(list(STYLE_MAP.keys())[:15]) + "..."
            if english:
                valid_styles = ", ".join(list(STYLE_EN.values())[:15]) + "..."
                raise ValueError(
                    f"Line {lineno}: unknown key {key!r}: {line}\n"
                    f"  Style names include: {valid_styles}"
                )
            hint = f"（提示：{WRONG_KEY_HINTS[key]}）" if key in WRONG_KEY_HINTS else ""
            raise ValueError(
                f"第 {lineno} 行不认识的键名「{key}」{hint}：{line}\n"
                f"  可填样式名例如：{valid_styles}"
            )

        style_name = STYLE_MAP[key]
        if style_name in seen_keys:
            if english:
                raise ValueError(
                    f"Line {lineno}: `{key}` is declared twice (first at line "
                    f"{seen_keys[style_name]}): {line}"
                )
            raise ValueError(
                f"第 {lineno} 行「{key}」重复定义（前一次在第 {seen_keys[style_name]} 行）：{line}"
            )
        seen_keys[style_name] = lineno
        spec.styles.append(parse_style_props(style_name, desc, lineno))

    if spec.margins is not None:
        page_w, page_h = PAGE_SIZES_CM[spec.page_size]
        margins = spec.margins
        line_no = seen_keys.get("margins", seen_keys.get("paper", 1))
        vertical = margins["top"] + margins["bottom"]
        horizontal = margins["left"] + margins["right"] + (spec.gutter_cm or 0.0)
        if vertical >= page_h - 1e-9:
            if english:
                raise ValueError(
                    f"Line {line_no}: top and bottom margins total {vertical:.2f}cm, which leaves "
                    f"no positive text height on {spec.page_size.upper()} ({page_h:.2f}cm). "
                    "Reduce the margins or choose a larger paper size."
                )
            raise ValueError(
                f"第 {line_no} 行：上下页边距合计 {vertical:.2f}cm，{spec.page_size.upper()} 的纸张高度"
                f"只有 {page_h:.2f}cm，版心高度不是正数。请减小页边距或换用更大的纸张。"
            )
        if horizontal >= page_w - 1e-9:
            if english:
                raise ValueError(
                    f"Line {line_no}: left and right margins plus gutter total {horizontal:.2f}cm, "
                    f"which leaves no positive text width on {spec.page_size.upper()} ({page_w:.2f}cm). "
                    "Reduce them or choose a larger paper size."
                )
            raise ValueError(
                f"第 {line_no} 行：左右页边距加装订线合计 {horizontal:.2f}cm，{spec.page_size.upper()} 的纸张宽度"
                f"只有 {page_w:.2f}cm，版心宽度不是正数。请减小页边距或装订线，或换用更大的纸张。"
            )

    return spec
