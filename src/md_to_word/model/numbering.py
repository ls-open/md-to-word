"""md_to_word.model.numbering — 附录标识与公式编号预扫描。

这些判断依赖全文顺序：附录标题决定编号前缀，序号则分三套各自累加——
正文按章的局部序号、正文全篇连续序号、附录局部序号（每个附录从 1 起）。
放在模型层，写出器只取结果，不再自己扫一遍。
"""

from __future__ import annotations

import re

from md_to_word.model.document import Equation, Heading

# 附录标题：`附录A`、`附錄A`、`附录2`、`Appendix B`、`Appendix IV` 都认；标识后面必须跟空白或标点，
# 否则 `# 附录 一些补充` 里的「一」会被当成本附录的编号；英文单词（`Raw`/`One`/`in`）同理，
# 只收 1 个大写字母或标准罗马数字（II–XIII），避免把未编号英文附录的标题首词抓成编号。
_APPENDIX_TITLE_RE = re.compile(
    r"^\s*(?:附录|附錄|(?i:appendix)(?![A-Za-z]))\s*"
    r"(XIII|XII|XI|VIII|VII|VI|IX|IV|III|II|[A-Z]|\d{1,2}|[一二三四五六七八九十]{1,3})?",
)


def appendix_label(title: str) -> str | None:
    """一级标题 → 附录标识（`A` / `2` / `一`）；不是附录返回 None，是附录但没写标识返回 ""。"""
    match = _APPENDIX_TITLE_RE.match(title)
    if match is None:
        return None
    ident = match.group(1) or ""
    rest = title[match.end():]
    if ident and rest and not rest[0].isspace() and rest[0] not in "：:、.．，,（）()-—–":
        # 拉丁字母/数字标识后直接接汉字（`附录A研究数据`）无歧义，是正常中文排版；
        # 中文数字标识仍要求边界，避免把「附录 一些补充」的「一」当成标识。
        from md_to_word.utils.text_syntax import CJK_RE
        if not (ident.isascii() and CJK_RE.match(rest[0])):
            return ""
    return ident


_CN_DIGITS = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
_CN_UNITS = {"十": 10, "百": 100}

# 一级标题开头常见的三种手写章号：`第一章`、`第 1 章`、`1.` / `1 `、`一、`。
# 数字只收 1–3 位，避免把 `2024 年度报告` 这类标题当成第 202 章。
_CHAPTER_CN_RE = re.compile(r"^\s*第\s*([0-9零〇一二三四五六七八九十百两]{1,6})\s*[章篇]")
_CHAPTER_ARABIC_RE = re.compile(r"^\s*(\d{1,3})\s*(?:[.．、]|\s)")
_CHAPTER_CN_ENUM_RE = re.compile(r"^\s*([一二三四五六七八九十]{1,3})\s*[、.．]")


def _cn_to_int(text: str) -> int | None:
    total = 0
    current = 0
    for ch in text:
        if ch in _CN_DIGITS:
            current = _CN_DIGITS[ch]
        elif ch in _CN_UNITS:
            total += (current or 1) * _CN_UNITS[ch]
            current = 0
        else:
            return None
    return total + current


def chapter_number_in_title(title: str) -> int | None:
    """一级标题开头手写的章号；读不出时返回 None（不猜）。

    只给预检比对「手写章号 vs 标题序号」用。写出器的 `{c}` 取的是标题序号，
    从不读这里的数字——两边不一致时，产物不会自己纠正，只能靠预检提醒。
    """
    for pattern in (_CHAPTER_CN_RE, _CHAPTER_ARABIC_RE, _CHAPTER_CN_ENUM_RE):
        match = pattern.match(title)
        if match is None:
            continue
        raw = match.group(1)
        if raw.isdigit():
            return int(raw)
        value = _cn_to_int(raw)
        if value is not None:
            return value
    return None


class EquationNumberingError(ValueError):
    """按章编号时，一级标题之前出现了带标签的公式。"""

    def __init__(self, label: str):
        super().__init__(label)
        self.label = label


class AppendixLabelMissing(ValueError):
    """附录格式含 `{c}`，附录里有带标签的公式，但附录标题没写标识，取不到前缀。"""


def collect_equation_numbers(
    blocks, *, chaptered: bool, appendix_chaptered: bool
) -> dict[str, tuple[str, int, bool]]:
    """给带标签的公式编号：标签 → (章号/附录标识, 序号, 是否附录)。

    `chaptered` 对应正文编号格式里有没有 `{c}`；`appendix_chaptered` 对应附录格式。
    序号分三套计数器，互不借用：

    1. 正文章节局部序号（`chaptered=True` 时用）：每个非附录一级标题加一章并清零；
       附录不占正文章号，正文的章号不因附录而跳号；首个一级标题之前的带标签公式
       没有章号可给，抛 `EquationNumberingError`。
    2. 正文全篇连续序号（`chaptered=False` 时用）：跨所有正文章节、跨附录都不清零、
       不重置；附录里的公式不占这套序号。
    3. 附录局部序号：每个附录一级标题都从 1 起，与 `appendix_chaptered` 无关
       （附录格式不含 `{c}` 时也从 1 起）。附录格式含 `{c}` 而标题没写标识时，
       遇到带标签公式抛 `AppendixLabelMissing`，不替作者补 A、B、C；格式不含
       `{c}` 时不需要标识，prefix 返回空串。
    """
    numbers: dict[str, tuple[str, int, bool]] = {}
    seen_h1 = False
    chapter = 0  # 正文章号：只数正文章，附录不占号
    chapter_index = 0  # 1. 正文章节局部序号
    body_index = 0  # 2. 正文全篇连续序号
    appendix_index = 0  # 3. 附录局部序号：每个附录清零
    current_appendix_label: str | None = None  # 当前附录的标识；没写标识的附录是 None
    in_appendix = False
    for block in blocks:
        if isinstance(block, Heading) and block.level == 1:
            seen_h1 = True
            label = block.appendix_label
            if label is None:
                chapter += 1
                in_appendix = False
                chapter_index = 0
            else:
                in_appendix = True
                current_appendix_label = label or None
                appendix_index = 0
        elif isinstance(block, Equation) and block.label:
            if in_appendix:
                # 附录公式只吃附录序号。没写标识就不编号：不替作者补 A、B、C。
                # 等真的遇到带标签的公式再失败——附录里没有公式时，标识本来也不需要。
                if appendix_chaptered and current_appendix_label is None:
                    raise AppendixLabelMissing()
                appendix_index += 1
                prefix = (current_appendix_label or "") if appendix_chaptered else ""
                numbers[block.label] = (prefix, appendix_index, True)
            elif chaptered:
                if not seen_h1:
                    raise EquationNumberingError(block.label)
                chapter_index += 1
                numbers[block.label] = (str(chapter), chapter_index, False)
            else:
                body_index += 1
                numbers[block.label] = ("", body_index, False)
    return numbers
