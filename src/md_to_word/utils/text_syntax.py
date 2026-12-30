"""跨模块共享的文字语法片段。

读取器、预检与导出后校验必须认同一套字符：预检放过的写法，读取器不能读成别的；
读取器认的标签，预检不能当成正文。这里只放确实被多处引用的最小集合。
"""

from __future__ import annotations

import re

# CSL display blocks use a line separator instead of `\n` so whitespace
# normalisation does not swallow it. The writer only needs this constant; keeping
# it outside the CSL package lets citation-free exports avoid loading the engine.
LINE_BREAK = "\u2028"

# 汉字范围：扩展 A、基本区、兼容区及扩展 B 以后。缺字校验只比汉字，不比字母数字。
CJK_RE = re.compile(
    r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af]"
)
_KANA_RE = re.compile(r"[぀-ヿ]")
_CYRILLIC_RE = re.compile(r"[Ѐ-ӿ]")
_LATIN_RE = re.compile(r"[A-Za-zÀ-ɏ]")


def is_han_char(char: str) -> bool:
    """Whether one character is a Han ideograph, including supplementary planes."""
    return bool(char and len(char) == 1 and CJK_RE.fullmatch(char))


def language_base(tag: str | None) -> str:
    """Return the primary language subtag (`zh-CN` → `zh`)."""
    return re.split(r"[-_]", (tag or "").strip().lower(), maxsplit=1)[0]


def detect_script_language(text: str) -> str | None:
    """Infer a language tag from script when an entry omits `language`.

    This is a fallback over user data, not a replacement for the explicit
    language field. Kana wins over Han so Japanese titles classify as `ja`.
    """
    if _KANA_RE.search(text):
        return "ja"
    if _CYRILLIC_RE.search(text):
        return "ru"
    if CJK_RE.search(text):
        return "zh"
    if _LATIN_RE.search(text):
        return "en"
    return None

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

# 行内代码：一至三个反引号定界，内容可含更短的连续反引号。读取器、掩码、
# 引文扫描与 HTML 单元格空白折叠共用这一条；不再各自维护单反引号简化版。
INLINE_CODE_PATTERN = (
    r"(?<!`)(?:"
    r"```(?!`)(?:(?!```)[^\n])*?(?<!`)```(?!`)"
    r"|``(?!`)(?:(?!``)[^\n])*?(?<!`)``(?!`)"
    r"|`(?!`)[^`\n]+(?<!`)`(?!`)"
    r")"
)
INLINE_CODE_RE = re.compile(INLINE_CODE_PATTERN)


def ends_with_cjk(text: str) -> bool:
    """行尾是中文：汉字，或中文句末引号/括号（`满意” [13]` 里的空格同样是语法）。"""
    stripped = text.rstrip()
    if not stripped:
        return False
    last = stripped[-1]
    return bool(CJK_RE.fullmatch(last)) or last in "”’」』）】》"
