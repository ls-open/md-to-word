"""md_to_word.model.numbering — 附录标识与公式编号预扫描。

这些判断依赖全文顺序：附录标题决定编号前缀，公式序号按出现顺序累加。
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
        return ""
    return ident


def serial_label(serial: int) -> str:
    """附录标题没写标识时按出现顺序给 A、B、C…；超过 Z 就退回数字，不编造字母组合。"""
    if 1 <= serial <= 26:
        return chr(ord("A") + serial - 1)
    return str(serial)


class EquationNumberingError(ValueError):
    """按章编号时，一级标题之前出现了带标签的公式。"""

    def __init__(self, label: str):
        super().__init__(label)
        self.label = label


def collect_equation_numbers(
    blocks, *, chaptered: bool, appendix_chaptered: bool
) -> dict[str, tuple[str, int, bool]]:
    """给带标签的公式编号：标签 → (章号/附录标识, 序号, 是否附录)。

    `chaptered` 对应正文编号格式里有没有 `{c}`；`appendix_chaptered` 对应附录格式。
    只有按章编号时才分章、才重置序号；否则全文连续编号。
    """
    numbers: dict[str, tuple[str, int, bool]] = {}
    seen_h1 = False
    chapter = 0  # 正文章号：只数正文章，附录不占号
    appendix_serial = 0  # 附录序号：标题没写标识时按它给 A、B、C…
    prefix = "1"  # 当前公式的前缀：正文章号或附录标识
    index = 0
    in_appendix = False
    for block in blocks:
        if isinstance(block, Heading) and block.level == 1:
            seen_h1 = True
            label = block.appendix_label
            if label is None:
                chapter += 1
                in_appendix = False
                if chaptered:
                    prefix, index = str(chapter), 0
            else:
                appendix_serial += 1
                in_appendix = True
                if appendix_chaptered:
                    prefix, index = label or serial_label(appendix_serial), 0
        elif isinstance(block, Equation) and block.label:
            if chaptered and not seen_h1 and not in_appendix:
                raise EquationNumberingError(block.label)
            index += 1
            numbers[block.label] = (prefix, index, in_appendix)
    return numbers
