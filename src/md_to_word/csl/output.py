"""Run-level output normalization for the CSL engine.

Year collapsing, terminal punctuation, punctuation-in-quote, narrative
citations, year suffixes, page-range expansion and the number-column tab live
here. Numeric citation ranges are assembled from known citation items and
assigned citation numbers in ``structured_output.py``; the ``_collapse_numeric_*``
helpers here remain as a conservative compatibility fallback for styles whose
rendered item cannot be reconstructed from that structure, and for existing
internal callers.

The final punctuation and spacing passes cannot be replaced by the same kind of
structural assembly yet. ``to_segments`` intentionally preserves only public
text and run formatting, while punctuation-in-quote and duplicated terminal
periods depend on which nested CSL element supplied a separator or suffix.
Those roles are not present on a flat run list, so the text passes stay visible
here instead of being presented as structured facts.
"""

from __future__ import annotations

import re
import unicodedata

from md_to_word.csl.formatter.segments import (
    merge_segments, segments_text, slice_segments, strip_prefix,
    strip_suffix, style_at, to_segments,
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
    """兼容路径：把最终文本里的连续编号合并成区间：`[4,5,6]` → `[4–6]`。

    正常数字制引文走 ``structured_output.py``，按已分配的 citation-number 组装；
    这里只服务无法精确还原结构化 render 的样式与既有内部调用。三条以上连续才合并，
    `[4,5]` 保持原样。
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
            if numbers != sorted(numbers) or len(set(numbers)) != len(numbers):
                output.extend(run)
                index = end
                continue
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
    """Compatibility fallback for numeric-run collapsing on final runs.

    Numeric citations are uniform (all plain brackets or all superscript). Merge
    same-format runs first so the regex can see the whole cluster; if a style
    splits the pattern across formats, leave it alone rather than guess. New
    numeric rendering uses ``assemble_numeric_citation`` instead.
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
_TERMINAL_PUNCT = ".!?:。！？："
_CLOSING_QUOTES = "”’\"'》"
# 半角/全角句点跟在终止标点后面、且后面是空白或结尾——CSL 追加的 `suffix="."` 就是这种。
# 引号包住的也算：`“What?”` / `《……吗？》` 后面同样不再补句点。
_SUFFIX_PERIOD_RE = re.compile(r"([.!?:。！？：][" + _CLOSING_QUOTES + r"]*)[.。](?=\s|$)")


def _merge_period_segments(segments: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
    """终止标点后面不再补句点：`Automated?.` → `Automated?`、`标题？.` → `标题？`。

    只看可见文本，格式边界不打断判断：APA 的书名是斜体，句点可能落在斜体 run 之后。
    前一个终止标点、后一个补位句点可能来自任意嵌套的 text/group/affix；扁平 run 只
    留下字符，没有「这是布局补的句点」这一角色，因此只能在完整拼接后处理。
    """
    output: list[tuple[str, dict]] = []
    tail = ""
    for text, fmt in segments:
        while text.startswith((".", "。")) and _absorbs_period(tail):
            text = text[1:]
        text = _SUFFIX_PERIOD_RE.sub(r"\1", text)
        if text:
            output.append((text, fmt))
            visible = text.rstrip()
            if visible:
                tail = (tail + visible)[-4:]
    return merge_segments(output)


_DOUBLE_SPACE_RE = re.compile(r" {2,}")
_SPACE_BEFORE_PUNCT_RE = re.compile(r" +([.,;:!?。，；：！？])")


def _normalize_spaces_segments(segments: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
    """合并连续空格、去掉标点前的空格。

    样式常用 `suffix=" "` 把两段隔开；当相邻的组为空时，那个空格会留在句点前
    （`Self-published .`）或与分隔符叠成双空格（`2017.  University`）。空格来源
    同样已被 run 扁平化，只有整段拼完才能看到空组留下的残余。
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
    while end < len(text) and text[end] in " \u00a0,;，；":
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
    # ``to_segments`` records characters and formatting, not whether a closing
    # quote came from ``<text quotes="true">`` or literal title data. The move
    # therefore has to happen after composition; claiming it is structured
    # here would invent provenance the run list does not contain.
    for index in reversed([match.start() for match in _QUOTE_PUNCT_RE.finditer(text)]):
        quote_format = style_at(segments, index)
        punct_format = style_at(segments, index + 1)
        segments = merge_segments(
            slice_segments(segments, 0, index)
            + [(text[index + 1], punct_format), (text[index], quote_format)]
            + slice_segments(segments, index + 2, len(text))
        )
    return segments


# 作者与「括号内剩余部分」之间的分隔符：`,` / `，` / 空格 / `；` / `：` 等。
# 这些只删本次渲染实际出现在作者后面的那一个，不参与格式判定。
_NARRATIVE_SEPARATORS = " \u00a0,;，；、:："


def _as_narrative_segments(
    segments: list[tuple[str, dict]],
    author: str = "",
    *,
    prefix: str = "",
    suffix: str = "",
    and_word: str | None = None,
) -> list[tuple[str, dict]]:
    """把单条作者-年份引文改成叙述式：作者在前，样式自己的括号只包剩余部分。

    `author` 是本次渲染捕获的 `<names>` 输出，`prefix`/`suffix` 是 citation layout
    的括号。两者都来自 CSL 本次渲染，所以全角/半角、逗号或空格、页码前是冒号还是
    `p. 33` 都按样式原样处理，不靠正则猜引文格式。
    只改「括号里有作者、也有别的内容」的单条引文；数字制（捕获不到作者）、
    括号里只剩作者（如无定位符的 MLA）、作者不在括号开头或样式 layout 没有括号时
    原样返回。英文多作者叙述式在正文里写 `and` 而不写 `&`（APA §8.17），由 `and_word`
    替换最末连接符（机构名自身的 `&` 不动）。
    """
    if not author or not prefix or not suffix:
        return segments
    inner = strip_suffix(strip_prefix(segments, prefix), suffix)
    text = segments_text(inner)
    if not text.startswith(author):
        return segments
    end = len(author)
    rest_start = end
    while rest_start < len(text) and text[rest_start] in _NARRATIVE_SEPARATORS:
        rest_start += 1
    rest = slice_segments(inner, rest_start, len(text))
    if not segments_text(rest).strip():
        return segments
    author_segments = slice_segments(inner, 0, end)
    if and_word:
        author_text = segments_text(author_segments)
        for separator in (" &amp; ", " & "):
            at = author_text.rfind(separator)
            if at >= 0:
                # 只换最末连接符：机构名自身的 `&`（`Procter & Gamble & Smith`）不能动
                author_segments = merge_segments(
                    slice_segments(author_segments, 0, at)
                    + [(f" {and_word} ", style_at(author_segments, at))]
                    + slice_segments(
                        author_segments, at + len(separator), len(author_text))
                )
                break
    wide_prefix = unicodedata.east_asian_width(prefix[0]) in ("W", "F")
    gap = "" if wide_prefix else " "
    return merge_segments(
        author_segments + [(gap + prefix, {})] + rest + [(suffix, {})]
    )


def _expand_range(value: str) -> str:
    """`33-5` → `33-35`（CSL 的 `page-range-format="expanded"`）。"""
    def repl(m: re.Match) -> str:
        start, end = m.group(1), m.group(2)
        end = pad_expanded_page_end(start, end)
        return f"{start}–{end}"

    return re.sub(r"(?<![\d.])(\d+)\s*[-–]\s*(\d+)(?![\d.])", repl, value)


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
