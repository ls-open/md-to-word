"""跨模块共享的文字语法片段。

读取器、预检与导出后校验必须认同一套字符：预检放过的写法，读取器不能读成别的；
读取器认的标签，预检不能当成正文。这里只放确实被多处引用的最小集合。
"""

from __future__ import annotations

import re

# 汉字范围：CJK 扩展 A + 基本区。缺字校验只比汉字，不比字母数字。
CJK_RE = re.compile(r"[㐀-䶿一-鿿]")

# 标签字符集：`{#eq-dynamics}`、`{#fig:flow}`。
LABEL_CHARS = r"[\w:.\-]+"

# 标题行尾的「不入目录」标记。
UNLISTED_ATTR_RE = re.compile(r"\s*\{(?:\.unlisted|不入目录)\}\s*$")

# CommonMark 的标题收尾井号：只有前面带空白的 `###` 才是标记，
# `C#` / `优点#` 里的井号是标题正文。
_HEADING_CLOSING_HASH_RE = re.compile(r"(?:^|[ \t]+)#+$")


def strip_heading_closing_hashes(title: str) -> str:
    """去掉 CommonMark 标题收尾的 `#` 序列，保留 `C#` 这类正文井号。"""
    text = title.rstrip()
    match = _HEADING_CLOSING_HASH_RE.search(text)
    if match:
        text = text[: match.start()].rstrip()
    return text

# 行内代码：整段是字面量，不是正文结构。
INLINE_CODE_RE = re.compile(r"`[^`]*`")


def ends_with_cjk(text: str) -> bool:
    """行尾是中文：汉字，或中文句末引号/括号（`满意” [13]` 里的空格同样是语法）。"""
    stripped = text.rstrip()
    if not stripped:
        return False
    last = stripped[-1]
    return bool(CJK_RE.fullmatch(last)) or last in "”’」』）】》"
