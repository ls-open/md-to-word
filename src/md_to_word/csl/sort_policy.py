"""CSL ordering that stays outside the engine.

`<sort>` evaluation itself lives in the engine (`csl/model.py`, `Sort`/`Key`):
it renders the referenced macros, applies `names-min`/`names-use-first` and honours
`sort="descending"`. What remains here is the part CSL does not express: GB/T
7714-2015 §9.2 language grouping for author-date bibliographies.

Year/suffix collapsing lives with the other output-stage collapsing in
`csl/output.py`.

Pure functions only.
"""

from __future__ import annotations

from md_to_word.utils.text_syntax import detect_script_language, language_base

_WESTERN_LANGUAGES = {
    "en", "de", "fr", "es", "it", "pt", "nl", "sv", "da", "no", "fi", "is",
    "pl", "cs", "sk", "hu", "ro", "hr", "sl", "bg", "el", "la", "et", "lv",
    "lt", "tr", "id", "ms", "vi",
}


def _language_group(entry: dict) -> int:
    """GB/T 7714 著者-年制文献表的文种序号：中文、日文、西文、俄文、其他。

    有 `language` 就按它；没有就按文字本身判——很多 BibTeX 条目不写语言，但题名和
    作者已经说明了文种。显式的 `ko` / `ar` 这类不在五组里的语言落到「其他」，不能
    因为文字不是拉丁字母就猜成西文。
    """
    base = language_base(str(entry.get("language") or ""))

    # 显式写了语言就照它分组；只有没写时才看文字。否则 `language = {en}` 的
    # 中文题名会被文字判断抢回去，`ko` 这类也会被猜成西文。
    if base:
        if base == "zh":
            return 0
        if base == "ja":
            return 1
        if base == "ru":
            return 3
        return 2 if base in _WESTERN_LANGUAGES else 4

    text = " ".join(
        str(part)
        for part in (
            entry.get("title"),
            entry.get("container-title"),
            *(person.get("family", "") for person in entry.get("author") or []),
        )
        if part
    )
    return {"zh": 0, "ja": 1, "en": 2, "ru": 3}.get(
        detect_script_language(text) or "", 4
    )
