"""严格 HTML 表格子集 → 带跨度的逻辑网格。

只支持 `table / thead / tbody / tr / th / td / br`，以及 `th`、`td` 上的
`rowspan` / `colspan`。解析和网格校验放在同一处：预检与正式读取共用，避免
“预检说可以、导出时却换一张表”。
"""

from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser
import re
from typing import Optional

from md_to_word.utils.masking import INLINE_MATH_PATTERN, INLINE_MATH_RE, mask_code_fences
from md_to_word.utils.text_syntax import INLINE_CODE_PATTERN

_INLINE_CODE_RE = re.compile(INLINE_CODE_PATTERN)


MAX_HTML_TABLE_ROWS = 4096
MAX_HTML_TABLE_COLUMNS = 256
MAX_HTML_TABLE_SPAN = 256

ALLOWED_TAGS = ("table", "thead", "tbody", "tr", "th", "td", "br")
ALLOWED_CELL_ATTRS = ("rowspan", "colspan")

# CLI 契约展示的最小完整示例；与手册示例同构，但短到能直接抄进稿件。
HTML_TABLE_EXAMPLE = """<table>
<thead>
<tr><th rowspan="2">指标</th><th colspan="2">结果</th></tr>
<tr><th>均值</th><th>标准差</th></tr>
</thead>
<tbody>
<tr><td rowspan="2">随访</td><td>1.0</td><td>0.1</td></tr>
<tr><td>0.9</td><td>0.1</td></tr>
</tbody>
</table>"""

HTML_TABLE_EXAMPLE_EN = """<table>
<thead>
<tr><th rowspan="2">Metric</th><th colspan="2">Result</th></tr>
<tr><th>Mean</th><th>SD</th></tr>
</thead>
<tbody>
<tr><td rowspan="2">Follow-up</td><td>1.0</td><td>0.1</td></tr>
<tr><td>0.9</td><td>0.1</td></tr>
</tbody>
</table>"""


class HtmlTableError(ValueError):
    """HTML 表格子集的结构错误；line 是原稿里 1 起的绝对行号。"""

    def __init__(self, line: int, code: str, **params) -> None:
        self.line = line
        self.code = code
        self.params = params
        super().__init__(f"{code} at line {line}" + (f" ({params})" if params else ""))


@dataclass(frozen=True)
class HtmlTableCell:
    """展开网格前的一个单元格。`parts` 中的 `None` 表示一个 `<br>`。"""

    parts: tuple[Optional[str], ...]
    rowspan: int
    colspan: int
    line: int
    is_header: bool
    row: int
    col: int


@dataclass(frozen=True)
class HtmlTableData:
    rows: int
    columns: int
    header_rows: int
    cells: tuple[HtmlTableCell, ...]


@dataclass(frozen=True)
class HtmlTableBlock:
    """原稿里的一个候选表格块；`parsed` 为 None 表示它未通过子集校验。"""

    start: int  # 0 起的起始行
    end: int  # 不含的结束行
    parsed: Optional[HtmlTableData]


@dataclass
class _RawCell:
    parts: list[Optional[str]]
    rowspan: int
    colspan: int
    line: int
    tag: str

    def add_text(self, value: str) -> None:
        if self.parts and isinstance(self.parts[-1], str):
            self.parts[-1] += value
        else:
            self.parts.append(value)


@dataclass
class _RawRow:
    line: int
    section: Optional[str]
    cells: list[_RawCell]


_TABLE_OPEN_RE = re.compile(r"^\s*<table\b", re.IGNORECASE | re.DOTALL)
_TABLE_CLOSE_RE = re.compile(r"</table\s*>", re.IGNORECASE)
_POSITIVE_INT_RE = re.compile(r"[0-9]+$")


def starts_html_table(line: str) -> bool:
    """这一行是否在一个块级位置开始 `<table>`。"""
    return bool(_TABLE_OPEN_RE.match(line))


def ends_html_table(line: str) -> bool:
    """判断本行是否包含位于行内代码与行内公式之外的 `</table>`。"""
    stripped = _INLINE_CODE_RE.sub(
        lambda m: " " * len(m.group(0)), line
    )
    stripped = INLINE_MATH_RE.sub(
        lambda m: " " * len(m.group(0)), stripped
    )
    return _TABLE_CLOSE_RE.search(stripped) is not None


def _span_value(attrs: list[tuple[str, Optional[str]]], tag: str, line: int) -> tuple[int, int]:
    seen: set[str] = set()
    values = {"rowspan": 1, "colspan": 1}
    invalid: list[str] = []
    duplicates: list[str] = []
    semantic_error: Optional[HtmlTableError] = None
    for name, raw in attrs:
        name = name.lower()
        if name in seen:
            if name not in duplicates:
                duplicates.append(name)
            continue
        seen.add(name)
        if name not in ALLOWED_CELL_ATTRS:
            invalid.append(name)
            continue
        value = "" if raw is None else raw.strip()
        if not _POSITIVE_INT_RE.fullmatch(value) or int(value) < 1:
            if semantic_error is None:
                semantic_error = HtmlTableError(
                    line, "reader.html_table.span", tag=tag, name=name, value=raw or "",
                )
            continue
        if int(value) > MAX_HTML_TABLE_SPAN:
            if semantic_error is None:
                semantic_error = HtmlTableError(
                    line, "reader.html_table.span_limit", tag=tag, name=name,
                    value=value, limit=MAX_HTML_TABLE_SPAN,
                )
            continue
        values[name] = int(value)
    if invalid:
        names = ", ".join(f"`{name}`" for name in invalid)
        allowed = ", ".join(f"`{name}`" for name in ALLOWED_CELL_ATTRS)
        raise HtmlTableError(
            line, "reader.html_table.attr", tag=tag, names=names, allowed=allowed,
        )
    if duplicates:
        names = ", ".join(f"`{name}`" for name in duplicates)
        raise HtmlTableError(line, "reader.html_table.attr_duplicate", tag=tag, names=names)
    if semantic_error is not None:
        raise semantic_error
    return values["rowspan"], values["colspan"]


class _Parser(HTMLParser):
    def __init__(self, start_line: int) -> None:
        super().__init__(convert_charrefs=True)
        self.start_line = start_line
        self.stack: list[str] = []
        self.rows: list[_RawRow] = []
        self.current_cell: Optional[_RawCell] = None
        self.root_seen = False
        self.root_closed = False
        self.root_mode: Optional[str] = None  # "bare" | "group"
        self.seen_sections: list[str] = []
        self.section_lines: dict[str, int] = {}

    def _line(self) -> int:
        return self.start_line + self.getpos()[0] - 1

    def _no_attrs(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if attrs:
            name = attrs[0][0].lower()
            raise HtmlTableError(self._line(), "reader.html_table.no_attr", tag=tag, name=name)

    def _open(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        line = self._line()
        if tag not in ALLOWED_TAGS:
            raise HtmlTableError(line, "reader.html_table.tag", tag=tag,
                                 allowed=", ".join(ALLOWED_TAGS))
        if self.root_closed:
            raise HtmlTableError(line, "reader.html_table.content_after")
        if tag == "table":
            if self.root_seen:
                raise HtmlTableError(line, "reader.html_table.nested", tag=tag)
            self._no_attrs(tag, attrs)
            self.root_seen = True
            self.stack.append(tag)
            return
        if not self.root_seen:
            raise HtmlTableError(line, "reader.html_table.outside", tag=tag)
        parent = self.stack[-1] if self.stack else ""

        if tag in ("thead", "tbody"):
            if parent != "table":
                raise HtmlTableError(line, "reader.html_table.nesting", tag=tag, parent=parent)
            if tag in self.seen_sections:
                raise HtmlTableError(line, "reader.html_table.section_once", tag=tag)
            if self.root_mode == "bare":
                raise HtmlTableError(line, "reader.html_table.mixed", tag=tag)
            if tag == "thead" and "tbody" in self.seen_sections:
                raise HtmlTableError(line, "reader.html_table.section_order", tag=tag)
            self.root_mode = "group"
            self.seen_sections.append(tag)
            self.section_lines[tag] = line
            self._no_attrs(tag, attrs)
            self.stack.append(tag)
            return

        if tag == "tr":
            if parent not in ("table", "thead", "tbody"):
                raise HtmlTableError(line, "reader.html_table.nesting", tag=tag, parent=parent)
            if parent == "table":
                if self.root_mode == "group":
                    raise HtmlTableError(line, "reader.html_table.nesting", tag=tag, parent=parent)
                self.root_mode = "bare"
            self._no_attrs(tag, attrs)
            self.rows.append(_RawRow(line=line, section=parent if parent != "table" else None, cells=[]))
            self.stack.append(tag)
            return

        if tag in ("th", "td"):
            if parent != "tr" or self.current_cell is not None:
                raise HtmlTableError(line, "reader.html_table.nesting", tag=tag, parent=parent)
            rowspan, colspan = _span_value(attrs, tag, line)
            self.current_cell = _RawCell([], rowspan, colspan, line, tag)
            self.rows[-1].cells.append(self.current_cell)
            self.stack.append(tag)
            return

        if tag == "br":
            if parent not in ("th", "td") or self.current_cell is None:
                raise HtmlTableError(line, "reader.html_table.nesting", tag=tag, parent=parent)
            self._no_attrs(tag, attrs)
            self.current_cell.parts.append(None)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        self._open(tag.lower(), attrs)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        tag = tag.lower()
        if tag == "br":
            self._open(tag, attrs)
            return
        raise HtmlTableError(self._line(), "reader.html_table.self_closing", tag=tag)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        line = self._line()
        if tag == "br":
            raise HtmlTableError(line, "reader.html_table.br_close")
        if not self.stack:
            raise HtmlTableError(line, "reader.html_table.close", tag=tag, parent="")
        parent = self.stack[-1]
        if tag != parent:
            raise HtmlTableError(line, "reader.html_table.close", tag=tag, parent=parent)
        self.stack.pop()
        if tag in ("th", "td"):
            self.current_cell = None
        elif tag == "table":
            self.root_closed = True

    def handle_data(self, data: str) -> None:
        if not data:
            return
        line = self._line()
        if self.current_cell is not None:
            self.current_cell.add_text(data)
            return
        if data.strip():
            if self.root_closed:
                raise HtmlTableError(line, "reader.html_table.content_after")
            parent = self.stack[-1] if self.stack else ""
            raise HtmlTableError(line, "reader.html_table.text", parent=parent)

    def handle_comment(self, data: str) -> None:
        raise HtmlTableError(self._line(), "reader.html_table.markup", markup="comment")

    def handle_decl(self, decl: str) -> None:
        raise HtmlTableError(self._line(), "reader.html_table.markup", markup="declaration")

    def handle_pi(self, data: str) -> None:
        raise HtmlTableError(self._line(), "reader.html_table.markup",
                             markup="processing instruction")

    def unknown_decl(self, data: str) -> None:
        raise HtmlTableError(self._line(), "reader.html_table.markup", markup="declaration")


def parse_html_table(source: str, start_line: int) -> HtmlTableData:
    """解析并校验一张 HTML 表格；返回已经展开逻辑坐标的锚点单元格。"""
    parser = _Parser(start_line)
    try:
        parser.feed(source)
        parser.close()
    except HtmlTableError:
        raise
    except Exception as exc:  # HTMLParser 的边界解析错误统一归到稿件诊断
        raise HtmlTableError(start_line, "reader.html_table.parse", err=str(exc)) from exc
    if not parser.root_seen:
        raise HtmlTableError(start_line, "reader.html_table.missing")
    if not parser.root_closed:
        raise HtmlTableError(start_line, "reader.html_table.unclosed")
    if parser.stack:
        raise HtmlTableError(parser.rows[-1].line if parser.rows else start_line,
                             "reader.html_table.unclosed")
    if not parser.rows:
        raise HtmlTableError(start_line, "reader.html_table.empty")
    if len(parser.rows) > MAX_HTML_TABLE_ROWS:
        raise HtmlTableError(parser.rows[MAX_HTML_TABLE_ROWS].line,
                             "reader.html_table.row_limit", limit=MAX_HTML_TABLE_ROWS)
    for section, line in parser.section_lines.items():
        if not any(row.section == section for row in parser.rows):
            raise HtmlTableError(line, "reader.html_table.empty_section", tag=section)

    kinds: list[str] = []
    for row in parser.rows:
        if not row.cells:
            raise HtmlTableError(row.line, "reader.html_table.empty_row")
        tags = {cell.tag for cell in row.cells}
        if len(tags) != 1:
            raise HtmlTableError(row.line, "reader.html_table.mixed_row")
        tag = next(iter(tags))
        if row.section == "thead" and tag != "th":
            raise HtmlTableError(row.line, "reader.html_table.header_tag", expected="th", got=tag)
        if row.section == "tbody" and tag != "td":
            raise HtmlTableError(row.line, "reader.html_table.header_tag", expected="td", got=tag)
        kinds.append("header" if tag == "th" else "data")

    header_rows = 0
    seen_data = False
    for r, kind in enumerate(kinds):
        if kind == "data":
            seen_data = True
        elif seen_data:
            raise HtmlTableError(parser.rows[r].line, "reader.html_table.header_order")
        else:
            header_rows += 1

    occupancy: list[list[bool]] = [[] for _ in parser.rows]
    placed: list[HtmlTableCell] = []
    for r, row in enumerate(parser.rows):
        is_header = kinds[r] == "header"
        for raw in row.cells:
            end_row = r + raw.rowspan
            if end_row > len(parser.rows):
                raise HtmlTableError(
                    raw.line, "reader.html_table.span_bounds", attr="rowspan",
                    value=raw.rowspan, rows=len(parser.rows),
                )
            if is_header and end_row > header_rows:
                raise HtmlTableError(raw.line, "reader.html_table.header_span", value=raw.rowspan)
            if not is_header and r < header_rows:
                raise HtmlTableError(raw.line, "reader.html_table.header_span", value=raw.rowspan)

            col = 0
            while col < len(occupancy[r]) and occupancy[r][col]:
                col += 1
            end_col = col + raw.colspan
            if end_col > MAX_HTML_TABLE_COLUMNS:
                raise HtmlTableError(raw.line, "reader.html_table.column_limit",
                                     limit=MAX_HTML_TABLE_COLUMNS)
            for rr in range(r, end_row):
                needed = end_col - len(occupancy[rr])
                if needed > 0:
                    occupancy[rr].extend([False] * needed)
                if any(occupancy[rr][col:end_col]):
                    raise HtmlTableError(raw.line, "reader.html_table.overlap", row=rr + 1)

            for rr in range(r, end_row):
                occupancy[rr][col:end_col] = [True] * raw.colspan
            placed.append(HtmlTableCell(
                parts=tuple(raw.parts), rowspan=raw.rowspan, colspan=raw.colspan,
                line=raw.line, is_header=is_header, row=r, col=col,
            ))

    columns = max((len(row) for row in occupancy), default=0)
    if columns <= 0:
        raise HtmlTableError(start_line, "reader.html_table.empty")
    for r, row in enumerate(occupancy):
        if len(row) != columns or not all(row):
            raise HtmlTableError(parser.rows[r].line, "reader.html_table.gap",
                                 row=r + 1, columns=columns)

    placed.sort(key=lambda cell: (cell.row, cell.col))
    return HtmlTableData(
        rows=len(parser.rows), columns=columns, header_rows=header_rows,
        cells=tuple(placed),
    )


def extract_html_table(lines: list[str], start: int) -> tuple[str, int]:
    """从 start 行开始收集一个完整表格块，返回 (源文本, 收尾后的下一行下标)。"""
    source: list[str] = []
    i = start
    while i < len(lines):
        source.append(lines[i])
        if ends_html_table(lines[i]):
            return "\n".join(source), i + 1
        i += 1
    raise HtmlTableError(start + 1, "reader.html_table.unclosed")


_CELL_PROTECTED_INLINE_RE = re.compile(
    r"(?:" + INLINE_CODE_PATTERN + r"|" + INLINE_MATH_PATTERN + r")"
)


def _collapse_html_whitespace(text: str) -> str:
    """HTML 空白折叠，但不改行内代码与公式里的字面空白。"""
    out: list[str] = []
    cursor = 0
    for match in _CELL_PROTECTED_INLINE_RE.finditer(text):
        out.append(re.sub(r"\s+", " ", text[cursor:match.start()]))
        out.append(match.group(0))
        cursor = match.end()
    out.append(re.sub(r"\s+", " ", text[cursor:]))
    return "".join(out).strip()


def clean_cell_text(parts: tuple[Optional[str], ...]) -> list[Optional[str]]:
    """按 HTML 空白规则清掉单元格外围空白，并把连续文本合成段。"""
    out: list[Optional[str]] = []
    for part in parts:
        if part is None:
            out.append(None)
            continue
        text = _collapse_html_whitespace(part)
        if text:
            if out and isinstance(out[-1], str):
                out[-1] += " " + text
            else:
                out.append(text)
    while out and out[0] is None:
        out.pop(0)
    while out and out[-1] is None:
        out.pop()
    return out


_ANY_HTML_TABLE_TAG_RE = re.compile(
    r"</?(?:table|thead|tbody|tr|th|td|br)\b[^>]*>", re.IGNORECASE,
)


def scan_html_table_blocks(text: str) -> tuple[list[HtmlTableBlock], list[HtmlTableError]]:
    """找出所有块级 HTML 表格候选，并共享读取器的结构校验。"""
    raw_lines = text.split("\n")
    visible_lines = mask_code_fences(text).split("\n")
    blocks: list[HtmlTableBlock] = []
    errors: list[HtmlTableError] = []
    i = 0
    while i < len(raw_lines):
        if not starts_html_table(visible_lines[i]):
            i += 1
            continue
        try:
            source, next_line = extract_html_table(raw_lines, i)
        except HtmlTableError as exc:
            errors.append(exc)
            blocks.append(HtmlTableBlock(i, len(raw_lines), None))
            break
        try:
            parsed = parse_html_table(source, i + 1)
        except HtmlTableError as exc:
            errors.append(exc)
            parsed = None
        blocks.append(HtmlTableBlock(i, next_line, parsed))
        i = next_line
    return blocks, errors


def mask_html_table_blocks(text: str, *, keep_cell_text: bool = False) -> str:
    """把表格块从别的 Markdown 门禁里掩掉，行号不变。

    `keep_cell_text=True` 给方言检查用：去掉结构标签但留下单元内容，这样单元格里
    误写的 `==高亮==`、引用式链接等仍会被拦下。无效表格整块掩掉，由表格门禁专报。
    """
    lines = text.split("\n")
    blocks, _errors = scan_html_table_blocks(text)
    for block in blocks:
        for i in range(block.start, block.end):
            if keep_cell_text and block.parsed is not None:
                replaced = False

                def boundary(_match: re.Match) -> str:
                    nonlocal replaced
                    if replaced:
                        return " "
                    replaced = True
                    return ". "  # 防缩进代码误判；单元内容之间仍保留空白边界

                lines[i] = _ANY_HTML_TABLE_TAG_RE.sub(boundary, lines[i])
            else:
                lines[i] = " " * len(lines[i])
    return "\n".join(lines)
