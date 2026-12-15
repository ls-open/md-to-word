"""Run-level output normalization for the CSL engine.

This is part of the project's CSL engine, not an outer patch layer: numeric-run
and year collapsing, terminal punctuation, punctuation-in-quote, narrative
citations, year suffixes, page-range expansion, and the number-column tab.
It operates on `(text, format)` runs without parsing markup.
"""

from __future__ import annotations

import re

from md_to_word.csl.formatter.segments import (
    merge_segments, replace_first, segments_text, slice_segments, style_at,
    to_segments,
)
from md_to_word.csl.disambiguation import _suffix_index, _suffix_label
from md_to_word.utils.pages import pad_expanded_page_end


_SUFFIX_DATE_RE = re.compile(r"^(\d{4})([a-z]+)$")


def _join_dates(dates: list[str], mode: str = "", delimiter: str = ", ") -> str:
    """同一作者下的年份串。

    `collapse="year-suffix"` 省略后一条的重复年份（`2020a, b, c`）；年份不同或没有
    后缀时印全年份。`year-suffix-ranged` 在此基础上把同年后缀连续的 ≥3 条折成
    `2020a–c`，两条不折（与 citeproc-js 一致）。`year` 或普通样式逐条印全年份。
    """
    if mode not in ("year-suffix", "year-suffix-ranged"):
        return delimiter.join(dates)

    parts: list[str] = []
    shown_year: str | None = None
    index = 0
    while index < len(dates):
        match = _SUFFIX_DATE_RE.match(dates[index])
        if not match:
            # 带定位符等尾巴的日期不参与省略，原样印出来并重置年份
            parts.append(dates[index])
            shown_year = None
            index += 1
            continue

        year, suffix = match.group(1), match.group(2)
        if mode == "year-suffix-ranged":
            start = _suffix_index(suffix)
            end = index
            while end + 1 < len(dates):
                following = _SUFFIX_DATE_RE.match(dates[end + 1])
                if (
                    not following
                    or following.group(1) != year
                    or _suffix_index(following.group(2)) != start + (end + 1 - index)
                ):
                    break
                end += 1
            if end - index + 1 >= 3:
                label = _suffix_label(start + end - index)
                head = year if year != shown_year else ""
                parts.append(f"{head}{suffix}–{label}")
                shown_year = year
                index = end + 1
                continue

        if year == shown_year:
            parts.append(suffix)
        else:
            parts.append(dates[index])
            shown_year = year
        index += 1
    return delimiter.join(parts)


_NUMERIC_CITE_RE = re.compile(r"\[(\d+(?:\s*[,\-–]\s*\d+)+)\]")
# 上标/无括号的数字制（Nature、AMA、Cell 一类）：`1,2,3` 也要合并
_BARE_NUMERIC_RE = re.compile(r"(?<![\d.])(\d+(?:\s*,\s*\d+){2,})(?![\d.])")


def _collapse_numeric_runs(text: str, bare: bool = False) -> str:
    """数字制的连续编号合并成区间：`[4,5,6]` → `[4–6]`。

    GB/T 7714、IEEE 这类用方括号，Nature、AMA 这类直接写上标数字；citeproc-py 两种都
    一个个列出来。三条以上连续才合并，`[4,5]` 保持原样。
    """

    def merge(numbers: list[int], separator: str = ",") -> str:
        parts: list[str] = []
        start = prev = numbers[0]
        for n in numbers[1:] + [None]:
            if n is not None and n == prev + 1:
                prev = n
                continue
            parts.append(f"{start}–{prev}" if prev - start >= 2 else
                         separator.join(str(x) for x in range(start, prev + 1)))
            if n is not None:
                start = prev = n
        return separator.join(parts)

    def inside_brackets(match: re.Match) -> str:
        if re.search(r"[–\-]", match.group(1)):   # 已经是区间，别再拆
            return match.group(0)
        numbers = [int(n) for n in re.findall(r"\d+", match.group(1))]
        if numbers != sorted(numbers) or len(set(numbers)) != len(numbers):
            return match.group(0)
        # Keep the style's layout delimiter: `[1, 2]` must not collapse to
        # `[1,2]` just because the numbers are adjacent. `[1, 2, 3]` still
        # becomes `[1–3]`, where the separator is no longer used.
        separator = re.search(r"\d(\s*[,;]\s*)\d", match.group(1))
        return "[" + merge(numbers, separator.group(1) if separator else ",") + "]"

    def listed_separately(match: re.Match) -> str:
        """`[1], [2], [3]` 逐条列出的也并成 `[1]–[3]`。"""
        numbers = [int(n) for n in re.findall(r"\[(\d+)\]", match.group(0))]
        if numbers != list(range(numbers[0], numbers[0] + len(numbers))):
            return match.group(0)
        return f"[{numbers[0]}]–[{numbers[-1]}]"

    text = _NUMERIC_CITE_RE.sub(inside_brackets, text)
    text = re.sub(r"\[\d+\](?:\s*,\s*\[\d+\]){2,}", listed_separately, text)
    if bare:
        def bare_run(match: re.Match) -> str:
            numbers = [int(n) for n in re.findall(r"\d+", match.group(0))]
            if numbers != sorted(numbers) or len(set(numbers)) != len(numbers):
                return match.group(0)
            separator = re.search(r"\d(\s*[,;]\s*)\d", match.group(0))
            return merge(numbers, separator.group(1) if separator else ",")

        text = _BARE_NUMERIC_RE.sub(bare_run, text)
    return text


_NUMERIC_SEGMENT_RE = re.compile(r"\d+")


def _collapse_numeric_mixed(segments: list[tuple[str, dict]]
                            ) -> list[tuple[str, dict]]:
    """Collapse `1, 2, 3` even when the numbers carry a format run.

    Science renders citation numbers with `font-style="italic"`, so the run is
    split into `("1", italic), (", ", {}), ("2", italic) …` and the plain-text
    regex cannot see the sequence. Only an unformatted comma separator between
    equally formatted numbers is treated as one run.
    """
    output: list[tuple[str, dict]] = []
    index = 0
    while index < len(segments):
        text, fmt = segments[index]
        if fmt and _NUMERIC_SEGMENT_RE.fullmatch(text.strip()):
            run = [(text, fmt)]
            end = index + 1
            while end + 1 < len(segments):
                separator, separator_fmt = segments[end]
                number, number_fmt = segments[end + 1]
                if (
                    not separator_fmt
                    and number_fmt == fmt
                    and re.fullmatch(r"\s*,\s*", separator)
                    and _NUMERIC_SEGMENT_RE.fullmatch(number.strip())
                ):
                    run.extend([(separator, separator_fmt), (number, number_fmt)])
                    end += 2
                else:
                    break
            numbers = [int(part) for part, _fmt in run[0::2]]
            groups: list[tuple[int, int]] = []
            start = 0
            for position in range(1, len(numbers)):
                if numbers[position] != numbers[position - 1] + 1:
                    groups.append((start, position - 1))
                    start = position
            groups.append((start, len(numbers) - 1))
            if any(last - first >= 2 for first, last in groups):
                rebuilt: list[tuple[str, dict]] = []
                for group_index, (first, last) in enumerate(groups):
                    if last - first >= 2:
                        rebuilt.extend([run[2 * first], ("–", {}), run[2 * last]])
                    else:
                        for position in range(first, last + 1):
                            if position > first:
                                rebuilt.append(run[2 * position - 1])
                            rebuilt.append(run[2 * position])
                    if group_index < len(groups) - 1:
                        rebuilt.append(run[2 * last + 1])
                output.extend(rebuilt)
                index = end
                continue
        output.append((text, fmt))
        index += 1
    return output


def _collapse_numeric_segments(segments: list[tuple[str, dict]],
                               bare: bool = False,
                               enabled: bool = True) -> list[tuple[str, dict]]:
    """Apply numeric-run collapsing to structured runs.

    Numeric citations are uniform (all plain brackets or all superscript). Merge
    same-format runs first so the regex can see the whole cluster; if a style
    splits the pattern across formats, leave it alone rather than guess.
    """
    merged = merge_segments(segments)
    if not merged or not enabled:
        return merged
    formats = {tuple(sorted(fmt.items())) for _text, fmt in merged}
    if len(formats) == 1:
        text = segments_text(merged)
        collapsed = _collapse_numeric_runs(text, bare=bare)
        return [(collapsed, merged[0][1])] if collapsed != text else merged
    mixed = _collapse_numeric_mixed(merged)
    return merge_segments([
        (_collapse_numeric_runs(text, bare=bare), fmt) for text, fmt in mixed
    ])


# 句末终止标点，不含 `;`：`;` + `.` 的拼接在引擎侧由 `TERMINAL_PUNCTUATION`
# 处理（见 csl/string.py），这里只兜住输出末尾的句末标点。
_TERMINAL_PUNCT = ".!?:"
_CLOSING_QUOTES = "”’\"'"
# 半角句点跟在终止标点后面、且后面是空白或结尾——CSL 追加的 `suffix="."` 就是这种。
# 引号包住的也算：`“What?”` 后面同样不再补句点。
_SUFFIX_PERIOD_RE = re.compile(r"([.!?:][" + _CLOSING_QUOTES + r"]*)\.(?=\s|$)")


def _merge_period_segments(segments: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
    """终止标点后面不再补句点：`Automated?.` → `Automated?`、`“Automated?”.` → `“Automated?”`。

    只看可见文本，格式边界不打断判断：APA 的书名是斜体，句点可能落在斜体 run 之后。
    """
    output: list[tuple[str, dict]] = []
    tail = ""
    for text, fmt in segments:
        while text.startswith(".") and _absorbs_period(tail):
            text = text[1:]
        text = _SUFFIX_PERIOD_RE.sub(r"\1", text)
        if text:
            output.append((text, fmt))
            visible = text.rstrip()
            if visible:
                tail = (tail + visible)[-4:]
    return merge_segments(output)


_DOUBLE_SPACE_RE = re.compile(r" {2,}")
_SPACE_BEFORE_PUNCT_RE = re.compile(r" +([.,;:!?])")


def _normalize_spaces_segments(segments: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
    """合并连续空格、去掉标点前的空格。

    样式常用 `suffix=" "` 把两段隔开；当相邻的组为空时，那个空格会留在句点前
    （`Self-published .`）或与分隔符叠成双空格（`2017.  University`）。
    """
    output: list[tuple[str, dict]] = []
    for text, fmt in segments:
        text = _DOUBLE_SPACE_RE.sub(" ", text)
        text = _SPACE_BEFORE_PUNCT_RE.sub(r"\1", text)
        if text:
            output.append((text, fmt))
    return merge_segments(output)


def _absorbs_period(tail: str) -> bool:
    """句点前面是不是「已经收过句号」的终止标点；右引号不算隔断（`“What?”.` 一样不补）。"""
    unquoted = tail.rstrip(_CLOSING_QUOTES)
    return bool(unquoted) and unquoted[-1] in _TERMINAL_PUNCT


def _strip_author_segments(
    segments: list[tuple[str, dict]], author: str,
) -> list[tuple[str, dict]]:
    """去掉引文里的作者部分：`(Smith, 2020)` → `(2020)`（Pandoc 的 `[-@key]`）。

    作者后面紧跟的分隔符（`, `、空格）一并去掉，前缀里的括号与 `see` 保留。
    """
    if not author:
        return segments
    text = segments_text(segments)
    index = text.find(author)
    if index < 0:
        # 渲染出的名字可能带外层 affix，和捕获值对不上：宁可不替换，也不能乱删。
        return segments
    end = index + len(author)
    while end < len(text) and text[end] in " \u00a0,;":
        end += 1
    return merge_segments(
        slice_segments(segments, 0, index) + slice_segments(segments, end, len(text))
    )


# `’` 可能是撇号或所有格（`The Poets’, J`），不能当右引号；只认弯双引号与 ASCII 双引号。
_QUOTE_PUNCT_RE = re.compile(r'[”"][.,]')


def _punctuation_in_quote_segments(
    segments: list[tuple[str, dict]],
) -> list[tuple[str, dict]]:
    """`“An Article”.` → `“An Article.”`（en-US 的 `punctuation-in-quote`）。

    句点/逗号紧跟右引号时移进引号内。citation 与 bibliography 都在最终 run 上做一次：
    标点可能来自 group 分隔符，也可能来自 affix，单看某一层接不上。
    """
    text = segments_text(segments)
    for index in reversed([match.start() for match in _QUOTE_PUNCT_RE.finditer(text)]):
        quote_format = style_at(segments, index)
        punct_format = style_at(segments, index + 1)
        segments = merge_segments(
            slice_segments(segments, 0, index)
            + [(text[index + 1], punct_format), (text[index], quote_format)]
            + slice_segments(segments, index + 2, len(text))
        )
    return segments


def _as_narrative(text: str, *, and_word: str | None = None) -> str:
    """把 `(Smith, 2024)` 改成 `Smith (2024)`；数字制 `[1]` 原样返回。

    citeproc-py 不提供 CSL 的 author-in-text 形式，这是一次保守改写：只处理「整串被一对
    圆括号包住、且括号里只有一个分号前的条目」的情形，其余原样返回，不做猜测。
    英文多作者叙述式在正文里写 `and` 而不写 `&`（APA §8.17），由 `and_word` 替换最末连接符。
    """
    stripped = text.strip()
    if not (stripped.startswith("(") and stripped.endswith(")")):
        return text
    inner = stripped[1:-1]
    # 多篇文献用 `; ` 分隔；`&amp;` 这类实体里也有分号，先去掉实体再判
    if ";" in re.sub(r"&[a-zA-Z#0-9]+;", "", inner):
        return text
    match = re.match(
        r"^(?P<author>.+?)(?:,\s*|\s+)(?P<rest>(?:\d{4}[a-z]?|n\.d\.|no date|in press|forthcoming)(?:,\s*(?:p{1,2}\.|para\.|sec\.|chap\.)?\s*[\d\-–]+)?)$",
        inner.strip(),
    )
    if not match:
        return text
    author = match.group("author")
    if and_word:
        for separator in (" &amp; ", " & "):
            if separator in author:
                head, tail = author.rsplit(separator, 1)
                author = f"{head} {and_word} {tail}"
                break
    return f"{author} ({match.group('rest')})"


def _as_narrative_segments(segments: list[tuple[str, dict]],
                           *, and_word: str | None = None) -> list[tuple[str, dict]]:
    text = segments_text(segments)
    rewritten = _as_narrative(text, and_word=and_word)
    return segments if rewritten == text else [(rewritten, {})]


def _expand_range(value: str) -> str:
    """`33-5` → `33-35`（CSL 的 `page-range-format="expanded"`）。"""
    def repl(m: re.Match) -> str:
        start, end = m.group(1), m.group(2)
        end = pad_expanded_page_end(start, end)
        return f"{start}–{end}"

    return re.sub(r"(?<![\d.])(\d+)\s*[-–]\s*(\d+)(?![\d.])", repl, value)


def _with_year_suffix_segments(segments: list[tuple[str, dict]],
                               entry: dict) -> list[tuple[str, dict]]:
    """样式没引用 `year-suffix` 变量时，按 CSL 默认位置把后缀补在年份后面。

    规范说后缀默认跟在「cite 与文献表里 cs:date 渲染出的第一个年份」后面，是否显式渲染
    由样式决定；citeproc-py 两样都不做，所以缺了这一步的样式（如 elsevier-harvard）
    后缀根本不出现，同一作者同年的文献就撞车。
    """
    suffix = entry.get("year-suffix")
    if not suffix:
        return segments
    issued = (entry.get("issued") or {}).get("date-parts", [[None]])
    year = str(issued[0][0]) if issued and issued[0] else ""
    text = segments_text(segments)
    if not year or f"{year}{suffix}" in text:
        return segments
    return replace_first(segments, year, f"{year}{suffix}")


def separate_first_field(entry, number: int, *, number_prefix: str,
                         number_suffix: str, first_field_column: bool):
    """序号列：在样式声明的 citation-number 标记后补制表符。

    边界只认 CSL 自己写的序号前后缀，不认引擎的文本分片：IEEE 会把序号和作者放在
    同一个分片里。`first_field_column` 为假时原样返回。
    """
    segments = to_segments(entry)
    text = segments_text(segments)
    marker = f"{number_prefix}{number}{number_suffix}"
    if not first_field_column or not text.startswith(marker):
        return segments
    marker_clean = marker.rstrip()
    tail = text[len(marker):]
    leading = len(tail) - len(tail.lstrip())
    rest = slice_segments(segments, len(marker) + leading, len(text))
    return merge_segments([(marker_clean + "\t", {})] + rest)
