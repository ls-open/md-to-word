"""Hanyu Pinyin comparison keys for Simplified Chinese CSL collation.

Triggered only for Simplified Chinese sort locales (`zh`, `zh-CN`, `zh-SG`,
`zh-Hans`) and Chinese entries (`item_language(item)` base tag `zh`).
Traditional Chinese locales (`zh-TW`, `zh-HK`, `zh-Hant`) are left alone
because they commonly collate by stroke count or Zhuyin rather than Pinyin.

Encoding rules (designed to compare cleanly as plain strings):
- Each Han character becomes `<ascii_base><tone_digit>`, where tone is 1..4 or
  5 for neutral tone (`pypinyin` `Style.TONE3`, `neutral_tone_with_five=True`).
- `ü` / `u:` is represented as `v`, matching `pypinyin` default and
  《现代汉语词典》 order (`lu` < `luan` < `lue` < `lun` < `luo` < `lv`).
- Syllables inside a phrase or name are separated by `SYLLABLE_SEP` (`\\x01`).
- Multiple authors in a sort key are separated by `NAME_BOUNDARY` (`\\x00`).
- Ordering of separators and characters:
  `\\x00` < `\\x01` < `'0'..'5'` < `'a'..'z'`, which guarantees:
  * Tone tie-break per syllable: `汪(wang1)` < `王(wang2)`.
  * Single character/name before longer one: `王` < `王安` < `王一`.
  * Single author before co-authored: `王一` < `王一, 李二`.
"""

from __future__ import annotations

import re
from functools import lru_cache

from pypinyin import Style, pinyin

from md_to_word.utils.text_syntax import is_han_char, language_base

NAME_BOUNDARY = "\x00"
SYLLABLE_SEP = "\x01"

_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)
_SPACE_RE = re.compile(r"\s+")

_SIMPLIFIED_ZH_LOCALES = frozenset({"zh", "zh-cn", "zh-sg", "zh-hans"})
_SIMPLIFIED_ZH_PREFIXES = ("zh-cn-", "zh-sg-", "zh-hans-")

# Compound surname readings where default word/character readings differ.
_COMPOUND_SURNAME_READINGS: dict[str, str] = {
    "诸葛": f"zhu1{SYLLABLE_SEP}ge3",
    "諸葛": f"zhu1{SYLLABLE_SEP}ge3",
    "尉迟": f"yu4{SYLLABLE_SEP}chi2",
    "尉遲": f"yu4{SYLLABLE_SEP}chi2",
    "万俟": f"mo4{SYLLABLE_SEP}qi2",
    "萬俟": f"mo4{SYLLABLE_SEP}qi2",
    "单于": f"chan2{SYLLABLE_SEP}yu2",
    "單于": f"chan2{SYLLABLE_SEP}yu2",
    "乐正": f"yue4{SYLLABLE_SEP}zheng4",
    "樂正": f"yue4{SYLLABLE_SEP}zheng4",
    "长孙": f"zhang3{SYLLABLE_SEP}sun1",
    "長孫": f"zhang3{SYLLABLE_SEP}sun1",
    "澹台": f"tan2{SYLLABLE_SEP}tai2",
    "澹臺": f"tan2{SYLLABLE_SEP}tai2",
}

# Polyphonic single-character surname readings that differ from ordinary text
# readings (verified against 《现代汉语词典》 and pypinyin 0.56 defaults).
_SURNAME_READINGS: dict[str, str] = {
    "种": "chong2",
    "種": "chong2",
    "薄": "bo2",
    "隗": "wei3",
    "纪": "ji3",
    "紀": "ji3",
    "过": "guo1",
    "過": "guo1",
    "都": "du1",
    "要": "yao1",
    "黑": "he4",
    "能": "nai4",
    "仇": "qiu2",
    "区": "ou1",
    "區": "ou1",
    "单": "shan4",
    "單": "shan4",
    "解": "xie4",
    "查": "zha1",
    "曾": "zeng1",
    "朴": "piao2",
    "乐": "yue4",
    "樂": "yue4",
    "盖": "ge3",
    "蓋": "ge3",
    "员": "yun4",
    "員": "yun4",
    "句": "gou1",
    "繁": "po2",
    "召": "shao4",
    "藏": "zang4",
    "乜": "nie4",
    "缪": "miao4",
    "繆": "miao4",
    "冼": "xian3",
    "阚": "kan4",
    "闞": "kan4",
    "翟": "zhai2",
    "逢": "pang2",
    "秘": "bi4",
    "覃": "qin2",
    "重": "chong2",
    "华": "hua4",
    "華": "hua4",
    "任": "ren2",
    "沈": "shen3",
    "宁": "ning4",
    "寧": "ning4",
    "祭": "zhai4",
    "燕": "yan1",
    "应": "ying1",
    "應": "ying1",
    "折": "she2",
}


def is_chinese_collation_locale(locale: str | None) -> bool:
    """Return True if a CSL sort/default locale uses Hanyu Pinyin collation."""
    norm = (locale or "").strip().lower().replace("_", "-")
    return norm in _SIMPLIFIED_ZH_LOCALES or norm.startswith(_SIMPLIFIED_ZH_PREFIXES)


def is_chinese_item_language(language: str | None) -> bool:
    """Return True if an entry's resolved language tag has base subtag `zh`."""
    return language_base(language) == "zh"


def _normalize_syllable(raw: str) -> str:
    return raw.lower().replace("ü", "v").replace("u:", "v")


def _contains_han(text: str) -> bool:
    return any(is_han_char(char) for char in text)


@lru_cache(maxsize=4096)
def pinyin_text(text: str) -> str:
    """Convert text containing Han characters into a toned Pinyin sort key."""
    if not text:
        return ""
    if not _contains_han(text):
        cleaned = _PUNCT_RE.sub("", text.lower())
        return _SPACE_RE.sub(" ", cleaned).strip()

    syllables: list[str] = []
    for (chunk,) in pinyin(
        text,
        style=Style.TONE3,
        neutral_tone_with_five=True,
        v_to_u=False,
        errors="default",
    ):
        if _contains_han(chunk):
            # Fallback when pypinyin cannot romanize a rare Han character.
            syllables.append(chunk)
        elif chunk.strip():
            # Non-Han chunks may contain punctuation or multi-char ASCII runs.
            cleaned = _SPACE_RE.sub(
                " ", _PUNCT_RE.sub("", _normalize_syllable(chunk))
            ).strip()
            if cleaned:
                syllables.append(cleaned)
    return SYLLABLE_SEP.join(syllables)


_KEY_SEPARATOR_RE = re.compile(
    f"([{re.escape(NAME_BOUNDARY + SYLLABLE_SEP)}])"
)


def pinyin_sort_key(text: str) -> str:
    """Normalize a macro sort key while preserving already encoded boundaries.

    Names rendered during macro evaluation already contain `SYLLABLE_SEP` and
    `NAME_BOUNDARY`. Passing that whole string through `pinyin_text` would
    treat the control separators as punctuation and change their collation
    order. Raw text slices are converted independently; encoded slices retain
    their structure.
    """
    if not text:
        return ""
    parts = _KEY_SEPARATOR_RE.split(text)
    return "".join(
        part if part in (NAME_BOUNDARY, SYLLABLE_SEP) else pinyin_text(part)
        for part in parts
    )


def polyphonic_literal_surname(literal: str | None) -> str | None:
    """Return the matched polyphonic surname prefix for a literal author, or None.

    Pure dictionary lookup (no regex, no character-count guessing) so callers
    can emit a structured warning when an unsplit `literal` author starts with
    a known polyphonic single or compound surname.
    """
    text = (literal or "").strip()
    if not text:
        return None
    if len(text) >= 2 and text[:2] in _COMPOUND_SURNAME_READINGS:
        return text[:2]
    if text[:1] in _SURNAME_READINGS:
        return text[:1]
    return None


def _surname_pinyin(family: str) -> str:
    if family in _COMPOUND_SURNAME_READINGS:
        return _COMPOUND_SURNAME_READINGS[family]
    if family in _SURNAME_READINGS:
        return _SURNAME_READINGS[family]
    return pinyin_text(family)


def pinyin_name(name, *, short: bool = False) -> str | None:
    """Build a Pinyin sort key for a CSL Name object, or None for non-Han."""
    given, family, _dp, _ndp, suffix = name.parts()
    family_str = str(family or "").strip()
    given_str = str(given or "").strip()
    if not (_contains_han(family_str) or _contains_han(given_str)):
        return None

    is_literal = "literal" in name
    if is_literal:
        family_key = pinyin_text(family_str)
    else:
        family_key = _surname_pinyin(family_str)

    if short and not is_literal:
        return family_key

    parts = [
        part
        for part in (
            family_key,
            pinyin_text(given_str),
            pinyin_text(str(suffix or "").strip()),
        )
        if part
    ]
    return SYLLABLE_SEP.join(parts)
