"""md_to_word.model.reader — 契约 Markdown → 文档模型。

只认本工具定义的语法子集（标题、段落样式行、列表、表格、图片、公式、引用块、代码块、
脚注、短代码），不追求 CommonMark 全兼容：语法由我们定义，解析器自然也只认这一套。

实现是行级状态机 + 内联扫描。模型表达不了的写法，补在这里，而不是在输出端打补丁。
"""

from __future__ import annotations

import re
import string
from typing import Iterable, Optional

import yaml
from html import unescape

from md_to_word.utils.image_syntax import IMAGE_LINE_RE, image_target, parse_image_width
from md_to_word.utils.masking import INLINE_MATH_PATTERN, fence_marker
from md_to_word.utils.skill_utils import split_frontmatter
from md_to_word.model.document import (
    Block, Citation, CitationItem, Code, CodeBlock, CrossRef, Document, Emphasis, Equation,
    Figure, Footnote, FootnoteRef, Heading, LineBreak, Link, ListBlock, ListItem, Math, Metadata,
    MAX_LIST_LEVEL, PageBreak, Paragraph, Quote, SectionBreak, Strikethrough, Strong, Subscript,
    Superscript, Table, TableCell, Text, Toc, Underline, inline_plain_text, trim_citation_gap,
)
from md_to_word.model.html_table import (
    HtmlTableError, clean_cell_text, extract_html_table, parse_html_table, starts_html_table,
)
from md_to_word.i18n import resolve_lang
from md_to_word.model.numbering import appendix_label
from md_to_word.preprocessor.blocks import hard_break, resolve_style_name, split_style_line
from md_to_word.utils.citation_syntax import CITE_KEY_PATTERN
from md_to_word.utils.section_syntax import SectionSyntaxError, parse_section_arg
from md_to_word.utils.text_syntax import (
    LABEL_CHARS, UNLISTED_ATTR_RE, strip_heading_closing_hashes,
)
from md_to_word.utils.typography import QuoteState, smart_quotes

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_FENCE_RE = re.compile(r"^(```|~~~)(.*)$")
_SHORTCODE_RE = re.compile(r"^\{\{<\s*([a-z]+)(.*?)>\}\}\s*$")
_IMAGE_ONLY_RE = IMAGE_LINE_RE
_LABEL_RE = re.compile(rf"\{{#(?P<label>{LABEL_CHARS})\}}\s*$")
_BULLET_RE = re.compile(r"^(?P<indent>\s*)[-*+]\s+(?P<text>.*)$")
_ORDERED_RE = re.compile(r"^(?P<indent>\s*)(?P<num>\d+)[.)]\s+(?P<text>.*)$")
_FOOTNOTE_DEF_RE = re.compile(r"^\[\^(?P<label>[^\]]+)\]:\s*(?P<text>.*)$")
_TABLE_ROW_RE = re.compile(r"^\s*\|(?P<body>.*)\|\s*$")
_TABLE_SEP_RE = re.compile(r"^\s*\|[\s:|-]+\|\s*$")


class MarkdownError(ValueError):
    """稿件结构无法读成文档模型。`line` 是 1 起的源行号。

    `code` 是 i18n 文案键，`params` 是它的占位符；文案由调用方按消息语言渲染。
    """

    def __init__(self, line: int, code: str = "reader.unclosed_code_fence", **params) -> None:
        self.line = line
        self.code = code
        self.params = params
        super().__init__(f"{code} at line {line}" + (f" ({params})" if params else ""))

_QUOTE_LINE_RE = re.compile(r"^\s*>\s?")

# 非文本内联节点（代码、公式、脚注、引文、交叉引用）在正文里等于一个词字符：
# 紧跟其后的引号要按闭引号/撇号判断，不能因为前一个可见字符是开引号就再开一次。
_INLINE_WORD_CHAR = "x"


def _indent_width(indent: str) -> int:
    """缩进宽度（制表符按四空格算）：Markdown 用缩进表达列表嵌套。"""
    return len(indent.expandtabs(4))


# ── 内联 ────────────────────────────────────────────────────────────────

# 强调符号的边界：开符后不能是空白、闭符前不能是空白——否则 `注：* P<0.05，** P<0.01`
# 会被配成一段强调，把显著性星号当格式标记吃掉。
#
# 词内 `*` 还要看**闭符右侧**：两头都紧挨字母数字才算乘号（`a*b*c`）。只看左侧会把
# 化学描述符 `(1*S*,2*R*)` 与回归式 `y = 4054.1*x*` 判成乘号。CommonMark 允许词内强调，
# 本工具故意不跟：斜体化在产物上看不出来，落成字面星号至少看得见，再由预检提醒
# （`unparsed_stars` / `literal_asterisk_issues`）。
def _emphasis(name: str, delim: str, body: str, single: bool = False) -> str:
    """一条强调分支：正常边界 + 词内边界（见上）。

    词内那半的正文把 `*` 排除在外：`(.+?)` 在「闭符右边紧挨字母数字」判失败后会继续往右
    找闭符，一路把整行吞成一段强调。

    `single=True`（斜体）时开闭符都不许挨着另一个星号：`**粗**` 的星号是加粗的语法，
    从第二个星号起配对会得到「星号照印 + 中间变斜体」（`x**B**y`），两头都错。
    """
    no_open = r"(?<!\*)" if single else ""
    no_close = r"(?!\*)" if single else ""
    return (
        r"|(?P<%s>%s(?<![A-Za-z0-9_])%s(?=[^\s*])(%s)(?<=[^\s*])%s%s"
        r"|(?<=[A-Za-z0-9_])%s(?=[^\s*])([^*\n]+?)(?<=[^\s*])%s(?![A-Za-z0-9_])%s)"
    ) % (name, no_open, delim, body, delim, no_close, delim, delim, no_close)


# 上下标内容不能含空白、CJK 标点或汉字：否则纯文本里的范围写法
# `20~30 ℃，时间 1~2 h`、ASCII 幂 `O(n^2) 与 O(n^3)` 会被跨句配对吞掉。
_SUB_SUP_EXCLUDED = r"\s\u3000-\u303f\uff00-\uffef\u3400-\u9fff"

_INLINE_RE = re.compile(
    r"(?P<code>``[^`]*(?:`[^`]*)*``|`[^`]+`)"
    # 收尾的 `$` 不能是被转义的：`$a\$b$` 里的 `\$` 是字面美元号。
    r"|(?P<math>" + INLINE_MATH_PATTERN + r")"
    + _emphasis("strongem", r"\*\*\*", r".+?")
    + _emphasis("strong", r"\*\*", r".+?")
    + r"|(?P<del>~~(?=[^\s~])(.+?)(?<=[^\s~])~~)"
    r"|(?P<underline>\[[^\]]+\]\{\.underline\})"
    # 目标后面可以跟一个 `"标题"`（CommonMark 的 title）：不认的话整串会印成字面量
    r"|(?P<link>\[[^\]]*\]\((?:[^()\s]|\([^()\s]*\)|\s+\"[^\"]*\")*\))"
    r"|(?P<footnote>\[\^[^\]]+\])"
    r"|(?P<citation>\[[^\]]*@[^\]]*\])"
    # `@` 前是 ASCII 字母数字才算"词内"（`a@b` 是邮箱式写法）；汉字不算——「由@eq-1可知」是自然写法。
    r"|(?P<crossref>(?<![A-Za-z0-9_@])@[\w:.\-]+)"
    r"|(?P<sup>\^(?![" + _SUB_SUP_EXCLUDED + r"])[^" + _SUB_SUP_EXCLUDED + r"^]+?\^)"
    r"|(?P<sub>~(?![" + _SUB_SUP_EXCLUDED + r"])[^" + _SUB_SUP_EXCLUDED + r"~]+?~)"
    + _emphasis("em", r"\*", r".+?", single=True)
)

# 反斜杠转义：`\*` 要出字面星号而不是被当成强调符号。只对 ASCII 标点生效。
_ESCAPE_RE = re.compile(r"\\([%s])" % re.escape("".join(string.punctuation)))
_ESCAPED_STAR_RE = re.compile(r"\\\*")
_ESCAPE_HOLD = ""  # 转义字符的临时占位符，解析完再换回原字符


def _protect_escapes(text: str, taken: int = 0,
                     reserved: Iterable[str] = ()) -> tuple[str, dict[str, str]]:
    """把 `\\*` 这类转义换成占位符，避免它们参与强调符号配对。

    返回 (替换后的文本, 占位符→原字符)。代码段里保持不变：代码是逐字内容，
    反斜杠在那里没有转义含义。占位符避开原文与 `reserved`（外层已用的占位符）：
    原文含 U+E000 一类字符、或嵌套调用时，_restore 会把它们误当占位符换掉。
    """
    if "\\" not in text:
        return text, {}
    hold: dict[str, str] = {}
    used = set(text) | set(reserved)
    candidate = ord(_ESCAPE_HOLD) + taken
    out: list[str] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "`":
            end = text.find("`", i + 1)
            end = len(text) if end == -1 else end + 1
            out.append(text[i:end])
            i = end
            continue
        if ch == "$":
            # 公式段是逐字内容，反斜杠留给 LaTeX：换成占位符再还原会出裸 `%`，
            # latex2mathml 当注释、把后面整段吃掉。
            end = i + 1
            while (end := text.find("$", end)) != -1 and _escaped_at(text, end):
                end += 1          # `\$` 是字面美元号，不是公式结束符
            if end != -1:
                out.append(text[i:end + 1])
                i = end + 1
                continue
        m = _ESCAPE_RE.match(text, i)
        if m:
            literal = m.group(1)
            while candidate < 0x110000 and chr(candidate) in used:
                candidate += 1
            placeholder = chr(candidate)
            used.add(placeholder)
            hold[placeholder] = literal
            out.append(placeholder)
            candidate += 1
            i = m.end()
            continue
        out.append(ch)
        i += 1
    return "".join(out), hold


def _escaped_at(text: str, index: int) -> bool:
    """`text[index]` 前面是不是奇数个反斜杠（被转义）。"""
    count = 0
    cursor = index - 1
    while cursor >= 0 and text[cursor] == "\\":
        count += 1
        cursor -= 1
    return count % 2 == 1


def _restore(text: str, hold: dict[str, str]) -> str:
    if not hold:
        return text
    return "".join(hold.get(ch, ch) for ch in text)


def inline_residue(line: str) -> tuple[str, list[tuple[int, int]]]:
    """(没被行内语法吃掉的字符, 被吃掉的区间)。

    残符串长度与原行一致，被吃掉的字符换成空格。预检的残符提醒拿它找「形态像强调、
    却没解析成强调」的星号：已经被当作语法的星号、`\\*` 转义、代码与公式里的星号都不会
    留在残符里。判据就是 `parse_inlines` 那一条正则——预检另写一套，迟早对不上。
    """
    guarded = _ESCAPED_STAR_RE.sub("  ", line)  # 两个非星号字符顶替 `\*`，位置不挪
    blank = list(guarded)
    spans = [match.span() for match in _INLINE_RE.finditer(guarded)]
    for start, end in spans:
        for i in range(start, end):
            blank[i] = " "
    return "".join(blank), spans


def unparsed_stars(line: str) -> str:
    """只取残符串（见 `inline_residue`）。"""
    return inline_residue(line)[0]

# 定位符：`,` 之后写 `p. 33`、`chap. 3`、`3, 7` 都认。标签换成 CSL 的变量名，
# 单复数由 CSL 自己生成，所以 `p.` / `pp.` 一律按 page 传。
_CITE_TOKEN_RE = re.compile(
    rf"(?<![A-Za-z0-9_@])@(?P<key>{CITE_KEY_PATTERN})"
    r"(?P<rest>(?:,\s*[^;\[\]]+)?)"
)

# 叙述式引用的定位符：`@a [p. 33]`、`@a [chap. 3]`、`@a [33]`。
# 只认定位符形态，`@key[^1]` 的脚注与 `@key[@b]` 的引文不能被当成页码吞掉。
_LOCATOR_LABEL = (
    r"(?:pp?|pages?|chap|chapter|sec|section|para|paragraph|"
    r"fig|figure|tbl|table|n|note|vol|volume|no|issue)\.?"
)
_LOCATOR_VALUE = r"[0-9０-９ivxlcdmIVXLCDM]+(?:\s*[-–—,，、]\s*[0-9０-９A-Za-z]+)*"
_NARRATIVE_LOCATOR_RE = re.compile(
    rf"\s*\[(?P<loc>(?:{_LOCATOR_LABEL}\s+)?(?:第\s*)?{_LOCATOR_VALUE}\s*页?)\]"
)

_LABELS = {
    "p": "page", "pp": "page", "page": "page", "pages": "page",
    "chap": "chapter", "chapter": "chapter", "sec": "section", "section": "section",
    "para": "paragraph", "paragraph": "paragraph", "fig": "figure", "figure": "figure",
    "tbl": "table", "table": "table", "n": "note", "note": "note",
    "vol": "volume", "volume": "volume", "no": "issue", "issue": "issue",
}


def _locator(raw: str) -> tuple[str, str]:
    """`p. 33` → ("page", "33")，`chap. 3` → ("chapter", "3")；不认识的标签按 page。"""
    text = raw.strip().lstrip(", ").strip()
    m = re.match(r"^(?P<label>[A-Za-z]{1,11})\.?\s+(?P<value>.+)$", text)
    if m and m.group("label").lower() in _LABELS:
        return _LABELS[m.group("label").lower()], m.group("value").strip()
    return "page", text


def _parse_citation_body(body: str, narrative: bool) -> Citation:
    inner = body.strip()
    if inner.startswith("[") and inner.endswith("]"):
        inner = inner[1:-1]
    items: list[CitationItem] = []
    for chunk in re.split(r";", inner):
        chunk = chunk.strip()
        m = _CITE_TOKEN_RE.search(chunk)
        if not m:
            continue
        prefix = chunk[: m.start()].strip()
        # Pandoc 的 `-@key`：减号不是前缀，而是「只出年份」的标记。
        # 前缀可以写在同一组里：`[see -@a]` → 前缀 `see`，作者省掉。
        suppress_author = prefix == "-" or prefix.endswith(" -")
        if suppress_author:
            prefix = prefix[:-1].rstrip()
        label, locator = _locator(m.group("rest") or "")
        items.append(
            CitationItem(
                key=m.group("key"),
                prefix=prefix,
                locator=locator,
                label=label,
                suppress_author=suppress_author,
            )
        )
    return Citation(items=tuple(items), narrative=narrative)


def parse_inlines(
    text: str, citation_keys: Optional[set[str]] = None, hold: Optional[dict[str, str]] = None,
    quote_state: QuoteState | None = None,
) -> list:
    """把一行内联 Markdown 切成节点序列。

    `citation_keys` 是文献库里已知的 key 集合。`@key` 既可能是叙述式文献引用，也可能是
    稿内交叉引用，语义靠 key 是否存在于 .bib 区分——不传这个集合时一律当交叉引用，
    由调用方稍后归类。密钥要**逐层下传**：`**[@a]**` 里那层同样要能认出引用。
    """
    hold: dict[str, str] = dict(hold or {})
    state = quote_state if quote_state is not None else QuoteState()
    guarded, fresh = _protect_escapes(text or "", taken=len(hold), reserved=hold)
    hold.update(fresh)

    def sub(inner: str) -> tuple:
        return tuple(parse_inlines(inner, citation_keys, hold, quote_state=state))

    nodes: list = []
    pos = 0
    for m in _INLINE_RE.finditer(guarded):
        if m.start() < pos:
            # 已经被外层语法吃掉了（如叙述式定位符 `[p. $3$]` 里的 `$3$`）：
            # 不能把同一个区间再解析一遍，否则内容会重复出现。
            continue
        if m.start() > pos:
            nodes.append(Text(smart_quotes(unescape(_restore(guarded[pos : m.start()], hold)), state)))
        kind = m.lastgroup
        raw = m.group(0)
        if kind == "code":
            tick = 2 if raw.startswith("``") and raw.endswith("``") and len(raw) > 4 else 1
            nodes.append(Code(_restore(raw[tick:-tick], hold)))
            state.prev = _INLINE_WORD_CHAR
        elif kind == "math":
            # 公式段在 `_protect_escapes` 里整段跳过，不含占位符；反斜杠原样交给 LaTeX。
            nodes.append(Math(raw[1:-1]))
            state.prev = _INLINE_WORD_CHAR
        elif kind == "strongem":
            nodes.append(Strong(children=(Emphasis(children=sub(raw[3:-3])),)))
        elif kind == "strong":
            nodes.append(Strong(children=sub(raw[2:-2])))
        elif kind == "em":
            nodes.append(Emphasis(children=sub(raw[1:-1])))
        elif kind == "del":
            nodes.append(Strikethrough(children=sub(raw[2:-2])))
        elif kind == "underline":
            nodes.append(Underline(children=sub(raw[1 : raw.index("]")])))
        elif kind == "link":
            label, url = raw[1:-1].split("](", 1)
            nodes.append(Link(children=sub(label), url=_without_title(url)))
        elif kind == "footnote":
            nodes.append(FootnoteRef(label=raw[2:-1]))
            state.prev = _INLINE_WORD_CHAR
        elif kind == "citation":
            nodes.append(_parse_citation_body(raw, narrative=False))
            state.prev = _INLINE_WORD_CHAR
        elif kind == "crossref":
            # 句末的 `@eq-a.` / `@eq-a:`：标点不是标签的一部分，否则标签名带上它，
            # 查不到就报「标签不存在」。剥下来的标点要原样还回去。
            key = raw[1:].rstrip(".:：,，;；")
            trailing = raw[1 + len(key) :]
            end = m.end()
            if citation_keys and key in citation_keys:
                # 叙述式引用的页码跟在标签后面：`正如 @a [p. 33] 指出`
                hit = _NARRATIVE_LOCATOR_RE.match(guarded[end:])
                label, locator = _locator(hit.group("loc")) if hit else ("page", "")
                if hit:
                    end += hit.end()
                nodes.append(
                    Citation(
                        items=(CitationItem(key=key, locator=locator, label=label),),
                        narrative=True,
                    )
                )
            else:
                nodes.append(CrossRef(target=key))
            if trailing:
                nodes.append(Text(trailing))
                state.prev = trailing[-1]
            else:
                state.prev = _INLINE_WORD_CHAR
            pos = end
            continue
        elif kind == "sup":
            nodes.append(Superscript(children=sub(raw[1:-1])))
        elif kind == "sub":
            nodes.append(Subscript(children=sub(raw[1:-1])))
        pos = m.end()
    if pos < len(guarded):
        # 实体解码只作用于正文：代码与公式在 `_protect_escapes` 里已被挖走，不在这里
        nodes.append(Text(smart_quotes(unescape(_restore(guarded[pos:], hold)), state)))
    return trim_citation_gap(nodes)


# ── 块级 ────────────────────────────────────────────────────────────────

_RE_LINK_TITLE = re.compile(r"^(.*?)\s+\"[^\"]*\"$")


def _without_title(target: str) -> str:
    """`https://x "标题"` → `https://x`。Word 里没有悬浮提示，title 不落产物。"""
    found = _RE_LINK_TITLE.match(target)
    return found.group(1) if found else target


def _yaml_bool(value) -> bool:
    """YAML 布尔开关只认 YAML 真布尔；字符串与数字都不猜。"""
    return value is True


def _metadata(raw: str) -> Metadata:
    try:
        data = yaml.safe_load(raw) if raw.strip() else {}
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        line = 2 + (mark.line if mark is not None else 0)
        raise MarkdownError(line, "reader.yaml_parse_failed", err=exc) from exc
    if not isinstance(data, dict):
        data = {}
    crossref = data.get("crossref") if isinstance(data.get("crossref"), dict) else {}
    bibliography = data.get("bibliography")
    return Metadata(
        # bibliography 只接受一个路径字符串；列表是 Pandoc 的多库写法，预检会拦。
        bibliography=bibliography if isinstance(bibliography, str) else None,
        csl=data.get("csl"),
        crossref=crossref,
        chapters=_yaml_bool(crossref.get("chapters")),
        link_citations=_yaml_bool(data.get("link-citations", True)),
    )


def _split_table_cells_raw(body: str) -> list[str]:
    r"""切分表格单元格，保护转义竖线 \|、行内代码 `...` 以及行内公式 $...$ 中的竖线。

    保留每格原样（含行尾空白）：行尾两个空格是换行标记，先 `strip()` 就再也认不出来了。
    """
    cells: list[str] = []
    current: list[str] = []
    i = 0
    n = len(body)
    in_code = False
    in_math = False
    while i < n:
        ch = body[i]
        if ch == "\\" and i + 1 < n and body[i + 1] == "|":
            # 行内代码里的 `\|` 直接落成 `|`：代码段不参与转义，留着反斜杠会印出来。
            # Markdown 表格里「竖线要转义」是表格层的规矩，代码段里也不例外。
            current.append("|" if in_code else r"\|")
            i += 2
            continue
        elif ch == "\\" and i + 1 < n and body[i + 1] == "$":
            # 公式里的 `\$` 不是定界符：照抄这对字符，不切换公式状态。
            current.append(r"\$")
            i += 2
            continue
        elif ch == "`":
            in_code = not in_code
            current.append(ch)
            i += 1
            continue
        elif ch == "$" and not in_code:
            in_math = not in_math
            current.append(ch)
            i += 1
            continue
        elif ch == "|" and not in_code and not in_math:
            cells.append("".join(current))
            current = []
            i += 1
            continue
        current.append(ch)
        i += 1
    cells.append("".join(current))
    return cells


def split_table_cells(body: str) -> list[str]:
    """去空白后的单元格文本：列宽、对齐、列数都按它判断，行尾空格在那里没有意义。"""
    return [cell.strip() for cell in _split_table_cells_raw(body)]


def _table_cells(line: str) -> list[str]:
    body = _TABLE_ROW_RE.match(line).group("body")
    return split_table_cells(body)


def _table_cell_texts(line: str) -> list[str]:
    """未去空白的单元格文本，给「单元格内联」用：换行标记要在去空白之前识别。"""
    body = _TABLE_ROW_RE.match(line).group("body")
    return _split_table_cells_raw(body)


def _column_widths(separator: str) -> Optional[list[float]]:
    """分隔行短横线长短 → 相对列宽。全等或缺失时返回 None（表示「按内容排」）。

    只数短横线，不数对齐用的冒号：`:---` 与 `:---:` 都是三根短横线，作者只是要居中，
    不该被读成 3:4 的列宽比例。
    """
    dashes = [cell.count("-") for cell in _table_cells(separator)]
    if not dashes or len(set(dashes)) == 1:
        return None
    return [float(d) for d in dashes]


def _alignments(separator: str) -> list[str | None]:
    """分隔行的冒号 → 每列对齐方式；**没写冒号的列是 `None`（不表态）**。

    普通 `|---|` 不是「左对齐」，是「没说」：这一列的段落对齐应由「紧凑：」这类样式行
    决定。当成左对齐写进产物，就成了直接格式，把作者写在样式里的「居中」盖掉。
    """
    out = []
    for cell in _table_cells(separator):
        left, right = cell.startswith(":"), cell.endswith(":")
        if left and right:
            out.append("center")
        elif right:
            out.append("right")
        elif left:
            out.append("left")
        else:
            out.append(None)
    return out


def _parse_shortcode(name: str, rest: str, line: int) -> Optional[Block]:
    if name == "pagebreak":
        return PageBreak()
    if name == "toc":
        # 目录深度写错（`{{< toc 三 >}}`）不该被静默当成默认值：那会让用户以为设置生效了。
        arg = rest.strip()
        if arg and not arg.isdigit():
            raise MarkdownError(line, "reader.toc_depth", arg=arg)
        return Toc(depth=int(arg) if arg else None)
    if name == "section":
        try:
            return SectionBreak(role=parse_section_arg(rest))
        except SectionSyntaxError as exc:
            raise MarkdownError(line, "gate.section.argument", arg=exc.arg) from exc
    return None


def _starts_block(line: str) -> bool:
    """这一行是不是另一个块的开始（列表接续时用来判断该不该把行收进来）。"""
    s = line.strip()
    if not s:
        return True
    return bool(
        _FENCE_RE.match(s)
        or _HEADING_RE.match(s)
        or _SHORTCODE_RE.match(s)
        or _FOOTNOTE_DEF_RE.match(s)
        or _TABLE_ROW_RE.match(s)
        or starts_html_table(s)
        or _IMAGE_ONLY_RE.match(s)
        or s.startswith("$$")
        or s.startswith(">")
        or s == "---"
        or _BULLET_RE.match(line)
        or _ORDERED_RE.match(line)
        or split_style_line(line) is not None
    )


class _Reader:
    def __init__(self, body: str, citation_keys: Optional[set[str]] = None) -> None:
        self.lines = body.split("\n")
        self.citation_keys = citation_keys
        self.doc = Document()
        self.pending_style: Optional[tuple[str, list]] = None  # (样式名, 已解析的内联)
        self.pending_style_open = False  # 上一行末尾有 `\`/两空格，下一行仍属于这一段
        self.pending_prose: Optional[list] = None  # 段内换行还没收尾的正文段

    # -- 小工具 --------------------------------------------------------
    def _inl(self, text: str) -> list:
        """块内统一的内联入口：任何块都必须带上文献库 key 集合。"""
        return parse_inlines(text, self.citation_keys)

    def _flush_pending(self) -> None:
        """把待定的样式段落与还没收尾的正文段落落盘。"""
        if self.pending_style is not None:
            style, inlines = self.pending_style
            self.pending_style = None
            self.pending_style_open = False
            self.doc.blocks.append(Paragraph(inlines=inlines, style=style))
        if self.pending_prose is not None:
            inlines, self.pending_prose = self.pending_prose, None
            self.doc.blocks.append(Paragraph(inlines=inlines))

    def _append(self, block: Block) -> None:
        """统一入口：入块之前先把待定的样式段落落盘，顺序即位置。"""
        self._flush_pending()
        self.doc.blocks.append(block)

    def _make_style_paragraph(self, name: str, content: str, line: int) -> None:
        resolved = resolve_style_name(name)
        if resolved is None:
            # 不能悄悄丢：预检通常会先报，但 `--no-check` 与直接调用读取器也必须失败。
            raise MarkdownError(line, "reader.style_unknown", name=name)
        self._flush_pending()
        text, continues = hard_break(content)
        self.pending_style = (resolved, self._inl(text.strip()))
        self.pending_style_open = continues

    # -- 主循环 --------------------------------------------------------
    def read(self) -> Document:
        i, n = 0, len(self.lines)
        while i < n:
            line = self.lines[i]
            stripped = line.strip()

            if not stripped:
                self._flush_pending()
                i += 1
                continue

            # 代码块
            fence = _FENCE_RE.match(stripped)
            if fence:
                i = self._read_code_block(i, fence)
                continue

            # 段落样式行
            split = split_style_line(line)
            if split is not None:
                self._make_style_paragraph(split[0], split[1], i + 1)
                i += 1
                continue

            # 脚注定义
            fn = _FOOTNOTE_DEF_RE.match(stripped)
            if fn:
                self._flush_pending()
                self.doc.footnotes.append(
                    Footnote(label=fn.group("label"),
                             blocks=[Paragraph(inlines=self._inl(fn.group("text")))])
                )
                i += 1
                continue

            # 标题
            heading = _HEADING_RE.match(stripped)
            if heading:
                self._flush_pending()
                raw_title = heading.group(2)
                listed = True
                unlisted_m = UNLISTED_ATTR_RE.search(raw_title)
                if unlisted_m:
                    listed = False
                    raw_title = raw_title[:unlisted_m.start()]
                inlines = self._inl(strip_heading_closing_hashes(raw_title))
                level = len(heading.group(1))
                title = inline_plain_text(inlines)
                self._append(
                    Heading(
                        level=level,
                        inlines=inlines,
                        listed=listed,
                        appendix_label=appendix_label(title) if level == 1 else None,
                    )
                )
                i += 1
                continue

            # 短代码
            shortcode = _SHORTCODE_RE.match(stripped)
            if shortcode:
                block = _parse_shortcode(shortcode.group(1), shortcode.group(2), i + 1)
                if block is not None:
                    self._flush_pending()
                    self._append(block)
                    i += 1
                    continue

            # 独立公式
            if stripped.startswith("$$"):
                i = self._read_equation(i)

                continue

            # 严格 HTML 表格子集：和管道表格汇入同一个 Table 模型
            if starts_html_table(line):
                i = self._read_html_table(i)
                continue

            # 表格
            if _TABLE_ROW_RE.match(stripped) and i + 1 < n and _TABLE_SEP_RE.match(self.lines[i + 1]):
                i = self._read_table(i)
                continue

            # 图片
            image = _IMAGE_ONLY_RE.match(stripped)
            if image:
                self._flush_pending()
                self._append(self._make_figure(image))
                i += 1
                continue

            # 引用块
            if stripped.startswith(">"):
                i = self._read_quote(i)
                continue

            # 列表
            if _BULLET_RE.match(line) or _ORDERED_RE.match(line):
                i = self._read_list(i)
                continue

            # 普通段落：行尾 `\` 或两个空格表示「同一段落内换行」，否则本行收尾
            text, continues = hard_break(line)
            inlines = self._inl(text.strip())
            if self.pending_style is not None and self.pending_style_open:
                # `%% 作者 第一行\` 的续行：仍属于同一个带样式段落。
                self.pending_style[1].extend([LineBreak(), *inlines])
                self.pending_style_open = continues
            elif self.pending_prose is not None:
                self.pending_prose.extend([LineBreak(), *inlines])
            else:
                self.pending_prose = inlines
            if not continues:
                self._flush_pending()
            i += 1

        self._flush_pending()
        return self.doc

    # -- 各块读取 ------------------------------------------------------
    def _scan_code_block(self, start: int, fence: re.Match) -> tuple[CodeBlock, int]:
        """扫一个围栏代码块，返回 (块, 收尾围栏之后的行号)。列表项里也要用同一套扫描。"""
        marker, language = fence.group(1), fence.group(2).strip()
        body: list[str] = []
        i = start + 1
        while i < len(self.lines) and not self.lines[i].strip().startswith(marker):
            body.append(self.lines[i])
            i += 1
        if i >= len(self.lines):
            # 没有收尾：后面所有内容都会被当成代码。静默吞掉比报错难查得多。
            # 文案必须是「代码块」：跟 `_read_equation` 共用一句话会让用户去改一个
            # 根本不存在、也没有打开过的 `$$`。
            raise MarkdownError(start + 1, "reader.unclosed_code_fence")
        return CodeBlock(value="\n".join(body), language=language), i + 1

    def _read_code_block(self, start: int, fence: re.Match) -> int:
        block, i = self._scan_code_block(start, fence)
        self._flush_pending()
        self._append(block)
        return i

    def _read_equation(self, start: int) -> int:
        """读一条独立公式，支持跨行与 `{#eq-x}` 标签。

        标签要**先剥掉**再判断收尾的 `$$`：`$$E=mc^2$$ {#eq-a}` 去掉标签才以 `$$` 结尾。
        不剥就会误判成跨行公式，一路扫到下一个 `$$`，把中间内容整段吞掉。
        """
        parts: list[str] = []
        label = None
        i = start
        closed = False
        while i < len(self.lines):
            text = self.lines[i].strip()
            if i == start:
                text = text[2:]  # 去掉开头的 $$
            candidate, label_candidate = text, None
            m = _LABEL_RE.search(text)
            if m:
                candidate, label_candidate = text[: m.start()], m.group("label")
            if candidate.rstrip().endswith("$$"):
                parts.append(candidate.rstrip()[:-2])
                label = label_candidate
                closed = True
                break
            parts.append(text)
            i += 1

        if not closed:
            # 和代码围栏一样：没有收尾就不能把后面所有内容当公式。`--no-check`
            # 只是“不跑预检”，不能让结构错误变成静默吞正文。
            raise MarkdownError(start + 1, "reader.unclosed_display_math")

        self._append(Equation(latex="\n".join(parts).strip(), label=label))
        return i + 1

    def _table_cell_inlines(self, line: str) -> list[list]:
        """单元格内容与正文同一条硬换行规则：行尾 `\\` / 两个空格 → `LineBreak`。

        单元格只能写在一行里，换行标记接不到下一行，但也不能因此把标记印成字符或抹掉。
        """
        cells = []
        for cell in _table_cell_texts(line):
            text, breaks = hard_break(cell)
            inlines = self._inl(text.strip())
            if breaks:
                inlines.append(LineBreak())
            cells.append(inlines)
        return cells

    def _read_table(self, start: int) -> int:
        header_cells = self._table_cell_inlines(self.lines[start])
        cols = len(header_cells)
        separator = self.lines[start + 1]
        separator_cols = len(_table_cells(separator))
        if separator_cols != cols:
            raise MarkdownError(
                start + 2, "reader.table_column_count", expect=cols, actual=separator_cols,
            )
        header = [[TableCell(tuple(inlines)) for inlines in header_cells]]
        alignments = _alignments(separator)
        widths = _column_widths(separator)
        rows: list[list] = []
        i = start + 2
        while i < len(self.lines) and _TABLE_ROW_RE.match(self.lines[i].strip()):
            row_cells = self._table_cell_inlines(self.lines[i])
            if len(row_cells) != cols:
                raise MarkdownError(
                    i + 1, "reader.table_column_count", expect=cols, actual=len(row_cells),
                )
            rows.append([TableCell(tuple(inlines)) for inlines in row_cells])
            i += 1

        self._append(Table(header=header, rows=rows, alignments=alignments, widths=widths))
        return i

    def _html_cell_inlines(self, parts) -> tuple:
        inlines: list = []
        for part in clean_cell_text(parts):
            if part is None:
                inlines.append(LineBreak())
            else:
                inlines.extend(self._inl(part))
        return tuple(inlines)

    def _read_html_table(self, start: int) -> int:
        try:
            source, next_line = extract_html_table(self.lines, start)
            parsed = parse_html_table(source, start + 1)
        except HtmlTableError as exc:
            raise MarkdownError(exc.line, exc.code, **exc.params) from exc

        header: list[list[TableCell | None]] = [
            [None] * parsed.columns for _ in range(parsed.header_rows)
        ]
        rows: list[list[TableCell | None]] = [
            [None] * parsed.columns for _ in range(parsed.rows - parsed.header_rows)
        ]
        for cell in parsed.cells:
            target = header[cell.row] if cell.is_header else rows[cell.row - parsed.header_rows]
            target[cell.col] = TableCell(
                inlines=self._html_cell_inlines(cell.parts),
                colspan=cell.colspan,
                rowspan=cell.rowspan,
            )
        self._append(Table(header=header, rows=rows))
        return next_line

    def _make_figure(self, match: re.Match) -> Figure:
        width_cm = width_percent = None
        attrs = match.group("attrs") or ""
        parsed = parse_image_width(attrs)
        if parsed is not None:
            value, unit = parsed
            if unit == "%":
                width_percent = value
            else:
                width_cm = {"cm": value, "mm": value / 10,
                            "in": value * 2.54, "pt": value * 2.54 / 72}[unit]
        return Figure(
            path=image_target(match.group("path")), alt=match.group("alt"),
            width_cm=width_cm, width_percent=width_percent,
        )

    def _read_quote(self, start: int) -> int:
        """引用块：只支持段落、列表与代码块（写出器的能力边界）。

        以前这里把去掉了 `>` 的行再交给一个完整 `_Reader`：它能读标题、表格、样式行，
        但写出器只认上面三种，未认出的样式行还会被**整段丢掉**且不留提示。现在先按
        同一份能力边界把不支持的写法拦下，并给回原始行号。
        """
        body: list[str] = []
        i = start
        while i < len(self.lines) and self.lines[i].strip().startswith(">"):
            body.append(_QUOTE_LINE_RE.sub("", self.lines[i]))
            i += 1
        fence: str | None = None
        for offset, raw in enumerate(body):
            stripped = raw.strip()
            # 与内层 _Reader 同一份围栏判据：``` 与 ~~~ 都认、同标记才关。
            # 以前这里只认 ```，引用块里的 ~~~ 代码会被当成样式行误拦。
            fm = fence_marker(stripped)
            if fence is None and fm is not None:
                fence = fm
                continue
            if fm is not None and fm == fence:
                fence = None
                continue
            if fence is not None:
                continue
            if split_style_line(raw) is not None:
                raise MarkdownError(start + offset + 1, "reader.quote_style_unsupported")
            if _FOOTNOTE_DEF_RE.match(stripped):
                raise MarkdownError(start + offset + 1, "reader.quote_footnote_unsupported")
        self._flush_pending()
        inner = _Reader("\n".join(body), self.citation_keys).read().blocks
        if any(not isinstance(block, (Paragraph, ListBlock, CodeBlock)) for block in inner):
            raise MarkdownError(start + 1, "reader.quote_unsupported")
        self._append(Quote(blocks=inner))
        return i

    def _read_list(self, start: int) -> int:
        """列表读出：按缩进判层级，最多三级。

        层级记在 `ListItem.level` 上，写出时落成 Word 的编号级别。反过来做——把缩进变
        成行首空格——在 Word 里回车、调整级别、改编号形式都会失效，等于把结构写死成
        看起来像的字符。
        """
        first = _ORDERED_RE.match(self.lines[start])
        ordered = first is not None
        start_no = int(first.group("num")) if first else 1
        base = _indent_width((first or _BULLET_RE.match(self.lines[start])).group("indent"))
        levels = [base]  # 每一层对应的缩进宽度
        level_starts: dict[int, int] = {}  # 每层第一个有序项的编号（深层也从作者写的数开始）
        items: list[ListItem] = []
        i = start
        while i < len(self.lines):
            line = self.lines[i]
            bullet = _BULLET_RE.match(line)
            number = _ORDERED_RE.match(line)
            match = number or bullet
            if not match:
                break
            indent = _indent_width(match.group("indent"))
            if indent < base:
                break
            while len(levels) > 1 and indent < levels[-1]:
                levels.pop()
            if indent > levels[-1]:
                levels.append(indent)
            level = min(len(levels) - 1, MAX_LIST_LEVEL)
            is_ordered = number is not None
            if level == 0 and is_ordered != ordered:
                break  # 顶层换了编号形式 → 这是另一个列表
            if is_ordered and level not in level_starts:
                level_starts[level] = int(number.group("num"))
            # 列表项同样认行尾 `\` / 两个空格：换行不换项，编号仍只出一次
            text, continues = hard_break(match.group("text"))
            inlines = self._inl(text.strip())
            i += 1
            while continues and i < len(self.lines) and not _starts_block(self.lines[i]):
                next_text, continues = hard_break(self.lines[i])
                inlines.append(LineBreak())
                inlines.extend(self._inl(next_text.strip()))
                i += 1
            item = ListItem(
                blocks=[Paragraph(inlines=inlines)],
                level=level,
                ordered=is_ordered,
            )
            items.append(item)
            # 比列表项内容更深的围栏代码属于这一项。以前读成顶层块，从属关系静默消失；
            # 模型能表达（ListItem.blocks），写出器只支持段落——交给它的
            # UnsupportedFeature 明确报错，比悄悄把代码块挪出列表更接近事实。
            content_col = _indent_width(line[: match.start("text")])
            while i < len(self.lines):
                stripped = self.lines[i].lstrip()
                fence = _FENCE_RE.match(stripped)
                leading = self.lines[i][: len(self.lines[i]) - len(stripped)]
                if fence is None or _indent_width(leading) < content_col:
                    break
                code, i = self._scan_code_block(i, fence)
                item.blocks.append(code)
        self._flush_pending()
        block = ListBlock(items=items, ordered=ordered, start=start_no)
        # 逐层起始号是编号实例的属性，模型里没有对应字段；挂在块实例上作为读→写的
        # 内部通道（写出器按 getattr 取），不扩散到 model/document.py。
        block.level_starts = level_starts
        self._append(block)
        return i


def read_markdown(
    text: str,
    citation_keys: Optional[set[str]] = None,
    doc_lang: Optional[str] = None,
) -> Document:
    """契约 Markdown 全文 → Document。

    `citation_keys` 传入文献库 key 时，`@key` 能正确区分「叙述式文献引用」与「稿内交叉引用」。
    `doc_lang` 是流水线按格式与正文定下的文档语言；不传时按正文判定，写进模型供写出器使用。
    """
    front, body = split_frontmatter(text)
    reader = _Reader(body, citation_keys)
    offset = text.count("\n") - body.count("\n")
    try:
        doc = reader.read()
    except MarkdownError as exc:
        if offset:
            raise MarkdownError(exc.line + offset, exc.code, **exc.params) from None
        raise
    doc.meta = _metadata(front)
    doc.doc_lang = doc_lang or resolve_lang(text, None)
    return doc
