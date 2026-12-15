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

# 极短中文文本在 charset_normalizer 下 chaos/coherence 常同时为 0.0，检测器只能按
# 内部顺序排序，会把 GB 稿的“引言/正文”判成 Big5，也会把 Big5 稿的“緒論”判成 GB。
# 仅在检测器无法区分时，用简繁常用字集比较两种解码结果再决定；长文本仍完全交给检测器。
_COMMON_CHINESE_CHARS = frozenset(
    "的一是在不了有和人这中大为上个国我以要他时来用们生到作地于出就分对成会可主发年动同工也能下过子说产种面而方后多定行学法所民得经十三之进着等部度家电力里如水化高自二理起小物现实加量都两体制机当使点从业本去把性好应开它合还因由其些然前外天政四日那社义事平形相全表间样与关各重新线内数正心反你明看原又么利比或但质气第向道命此变条只没结解问意建月公无系军很情者最立想已通并提直题程展五果料象员革位入常文总次品式活设及管特件长求老头基资边流路级少图山统接知较将组见计别她手角期根论运农指几九区强放决西被干做必战先回则任取据处队南给色光门即保治北造百规热领七海口东导器压志世金增争济阶油思术极交受联什认六共权收证改清己美再采转更单风切打白教速花带安场身车例真务具万每目至达走积示议声报斗完类八离华名确才科张信马节话米整空元况今集温传土许步群广石记需段研界拉林律叫且究观越织装影算低持音众书布复容儿须际商非验连断深难近矿千周委素技备半办青省列习响约支般史感劳便团往酸历市克何除消构府称太准精值号率族维划选标写存候毛亲快效斯院查江型眼王按格养易置派层片始却专状育厂京识适属圆包火住调满县局照参红细引听该铁价严"
    "測試體國學這為個們時來經開會發說對長實動問關表新現理點機業電間數正原"
    "並付份依傳別則參台右告哩嚴域執失契字宣審寫將左帳序後截排控摘擊擎攔景架案档條極構標模樣決注混準漂無版献獻產確碼移稿積範約"
    "納純級組結給統線編續考耗肉背致與苛英著號術裡複規言設註語調論譯讓词質跨輯逐連違邊針錄键門閘閱雙頁順題驅緒鍵詞章議附謝圖釋"
    "繁內足夠香港嘅嚟檢判於落析討"
)


def _score_chinese_candidate(data: bytes, encoding: str) -> tuple[int, int]:
    """统计解码文本命中高频简繁汉字的个数，供极短文本平局决胜。"""
    try:
        text = data.decode(encoding)
    except UnicodeDecodeError:
        return (-1, 0)
    hits = sum(1 for ch in text if ch in _COMMON_CHINESE_CHARS)
    # 命中数相同时优先 gb18030（大陆稿件为主且字符集更全）
    return (hits, 1 if encoding == "gb18030" else 0)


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
        (canonical, match) for canonical, match in supported
        if canonical in ("big5", "big5hkscs", "gb18030")
        and (match.language or "").lower() == "chinese"
    ]
    if chinese:
        top_encoding, top_match = chinese[0]
        if len(chinese) > 1 and top_match.chaos == 0.0 and top_match.coherence == 0.0:
            # 检测器认为候选都同样“干净”：把全部中文候选按常用字命中数排序，
            # 不只看 chaos/coherence 也恰好为 0 的那几个；两者打平时取 gb18030。
            return max(
                (enc for enc, _match in chinese),
                key=lambda enc: _score_chinese_candidate(data, enc),
            )
        return top_encoding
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
