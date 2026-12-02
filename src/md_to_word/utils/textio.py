"""md_to_word.utils.textio — 读取用户文本文件。

用户稿件与格式文件不是只有 UTF-8 一种来源：Windows 记事本会写 UTF-8 BOM 或 UTF-16，
中文旧文件常见 GB18030/GBK。这里按 BOM 与内容依次尝试，读取后统一换行——
调用方只需要「拿到文字」，不必在每一处各写一遍编码判断。
"""

from __future__ import annotations

import codecs
from pathlib import Path

# 按优先级排列：有 BOM 时只认 BOM 声明的编码，不拿别的编码去猜。
_BOM_ENCODINGS = (
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)

# 读取成功但不在这个集合里的编码，会提醒用户另存为 UTF-8（BOM 仍然算 UTF-8）。
UTF8_ENCODINGS = frozenset({"utf-8", "utf-8-sig"})


class TextDecodeError(ValueError):
    """文件既不是 UTF-8，也解不成 UTF-16 / GB18030。"""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        super().__init__(
            f"{self.path}: not UTF-8, UTF-16 or GB18030"
        )


_JAPANESE_ENCODINGS = frozenset({"cp932", "shift_jis_2004", "euc-jp", "euc_jis_2004"})


def _has_fullwidth_kana(text: str) -> bool:
    """全角假名是「这确实是日文」的强信号。

    被误判成日文的中文双字节序列，通常解成半角片假名或汉字；成段的平假名/全角片假名
    不会凭空出现。
    """
    return any("぀" <= ch <= "ヿ" for ch in text)


def _detect_legacy_encoding(data: bytes) -> str | None:
    """非 UTF-8 的中文/日文稿件：用统计检测器在 GB18030 / Big5 / Shift-JIS 之间判。

    以前无脑退 GB18030。GB18030 几乎能解任意双字节序列，Big5 稿件会被解成一片
    能通过所有门禁的乱码；这正是“退出码 0、产物全错”的来源。
    """
    try:
        from charset_normalizer import from_bytes
    except ImportError:  # 依赖缺失时保持旧行为，不因检测器不可用而完全读不了 GB 稿
        return "gb18030"
    aliases = {
        "big5": "big5",
        # 检测器报的是不带连字符的 big5hkscs；香港字只能用这张码表解。
        "big5hkscs": "big5hkscs",
        "big5-hkscs": "big5hkscs",
        "cp950": "big5",
        "gb18030": "gb18030",
        "gbk": "gb18030",
        "gb2312": "gb18030",
        "shift-jis": "cp932",
        "cp932": "cp932",
        "shift-jis-2004": "shift_jis_2004",
        "euc-jp": "euc-jp",
        "euc-jis-2004": "euc_jis_2004",
    }
    supported = []
    for match in from_bytes(data):
        encoding = (match.encoding or "").lower().replace("_", "-")
        canonical = aliases.get(encoding)
        if canonical:
            supported.append((canonical, match))
    if not supported:
        return None
    # 检测器首选是日文编码、且能解出全角假名时直接采用。短日文「テスト」也能
    # 按 GB18030 解成汉字；若先按中文候选挑，会静默变成一片乱码。
    first_encoding = supported[0][0]
    if first_encoding in _JAPANESE_ENCODINGS:
        try:
            first_text = data.decode(first_encoding)
        except UnicodeDecodeError:
            first_text = ""
        if _has_fullwidth_kana(first_text):
            return first_encoding
    # 短文本里 `best()` 可能选中一个我们不支持的编码（韩文 cp949 等），
    # 直接丢掉会退到 GB18030，把 Big5 稿解成乱码。中文候选按检测器自己的
    # 排序取第一个：GB 稿 gb18030 在前，Big5 稿 big5 在前。
    chinese = [
        canonical for canonical, match in supported
        if canonical in ("big5", "big5hkscs", "gb18030")
        and (match.language or "").lower() == "chinese"
    ]
    if chinese:
        return chinese[0]
    return supported[0][0]


def _candidate_encodings(data: bytes) -> tuple[str, ...]:
    for bom, encoding in _BOM_ENCODINGS:
        if data.startswith(bom):
            return (encoding,)
    # 无 BOM 的 UTF-16 会在开头出现 NUL；先试 UTF-16，再按内容判旧编码。
    if b"\x00" in data[:4096]:
        return ("utf-8", "utf-16", "gb18030")
    detected = _detect_legacy_encoding(data)
    if detected is None:
        return ("utf-8", "gb18030")
    return ("utf-8", detected, "gb18030")


def _normalize_newlines(text: str) -> str:
    """与 `Path.read_text` 的 universal-newline 行为对齐：CRLF / CR 都变成 LF。"""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def decode_text(data: bytes, path: Path | str = "<bytes>") -> tuple[str, str]:
    """返回 `(text, encoding)`；全失败时抛 `TextDecodeError`。"""
    for encoding in _candidate_encodings(data):
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        # GB18030 能解出几乎任意字节；解出 NUL 的显然是二进制，不是稿件。
        if "\x00" in text:
            continue
        return _normalize_newlines(text), encoding
    raise TextDecodeError(path)


def read_text_file(path: Path | str) -> tuple[str, str]:
    """读取用户文本文件，返回 `(text, encoding)`。"""
    p = Path(path)
    return decode_text(p.read_bytes(), p)
