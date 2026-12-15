"""md_to_word.utils.textio — 读取用户文本文件。

只接受 UTF-8（可带 BOM）。Markdown、格式文件和 .bib 都是纯文本，但纯文本本身不记录
编码：同一串字节按 GB18030 和 Big5 解码会得到不同的汉字，短文件更无法可靠判定。
与其猜一种可能把稿件静默变成乱码，不如明确报错让用户另存为 UTF-8。
"""

from __future__ import annotations

import codecs
from pathlib import Path


class TextDecodeError(ValueError):
    """文件不是合法的 UTF-8 文本。"""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        super().__init__(f"{self.path}: not valid UTF-8 (only UTF-8 is supported)")


def _normalize_newlines(text: str) -> str:
    """与 `Path.read_text` 的 universal-newline 行为对齐：CRLF / CR 都变成 LF。"""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def decode_text(data: bytes, path: Path | str = "<bytes>") -> tuple[str, str]:
    """返回 `(text, encoding)`；只接受 UTF-8（含 UTF-8 BOM），其余抛 TextDecodeError。"""
    encoding = "utf-8-sig" if data.startswith(codecs.BOM_UTF8) else "utf-8"
    try:
        text = data.decode(encoding)
    except UnicodeDecodeError:
        raise TextDecodeError(path) from None
    # UTF-16 等旧编码的字节里常有 NUL；即使碰巧通过了 UTF-8 解码也不是正文。
    if "\x00" in text:
        raise TextDecodeError(path)
    return _normalize_newlines(text), encoding


def read_text_file(path: Path | str) -> tuple[str, str]:
    """读取用户文本文件，返回 `(text, encoding)`。"""
    p = Path(path)
    return decode_text(p.read_bytes(), p)
