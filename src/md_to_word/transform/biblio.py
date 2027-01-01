"""md_to_word.transform.biblio — 文献库入口：BibTeX / BibLaTeX 与 CSL-JSON。

`.bib` 与 CSL-JSON 在 YAML 里是同一个键（`bibliography:`），区别只在文件内容。
判断放这里一处：管道、预检、引文引擎都走同一个入口，不各认各的扩展名——
扩展名不可靠（`.json` 里放 BibTeX、`.bib` 里放 JSON 都见过），内容才可靠。

Zotero 可直接导出 CSL-JSON，Crossref 元数据可由 API 取得；其他管理器通常先导出
BibTeX 或 RIS 再转换。本工具内部本来就把 `.bib` 转成 CSL-JSON 条目，所以这条
输入路径只是把「转换」换成「直接读」。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Optional

from md_to_word.i18n import t
from md_to_word.transform.bibtex import (
    BibtexFieldSyntaxError,
    BibtexParseError,
    parse_bibtex,
    parse_bibtex_with_crossrefs,
)


class BiblioError(ValueError):
    """文献库无法解析。消息已按语言排好，可直接给用户看。"""


@dataclass(frozen=True)
class BibliographyData:
    """一次解析得到的文献库事实，供预检、流水线和引文引擎共同消费。"""

    entries: tuple[dict[str, Any], ...]
    keys: frozenset[str]
    duplicate_keys: tuple[str, ...]
    crossrefs: tuple[str, ...]
    problem: Optional[str]
    problem_line: Optional[int] = None


def looks_like_csl_json(text: str) -> bool:
    """JSON 的顶层只可能是数组或对象；BibTeX 以 `@` 开头，两者不会混。"""
    stripped = (text or "").lstrip()
    return stripped.startswith("[") or stripped.startswith("{")


def parse_csl_json(text: str, lang: str = "en") -> list[dict[str, Any]]:
    """CSL-JSON → 条目列表。接受裸数组，也接受 `{"items": [...]}` 包装。"""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise BiblioError(t("biblio.json_invalid", lang, reason=str(exc))) from exc

    items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise BiblioError(t("biblio.json_shape", lang))

    entries: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            raise BiblioError(t("biblio.json_item", lang))
        key = item.get("id")
        if not isinstance(key, str) or not key.strip():
            raise BiblioError(t("biblio.json_id", lang))
        entry = dict(item)
        entry["id"] = key.strip()
        entry.setdefault("type", "article")
        entries.append(entry)

    # 空库不在这里拦：没有引用时它无害，有引用时由预检报「文献库里没有条目」。
    # 空 `.bib` 走的是同一条路，两种格式不能一个静默通过、一个直接失败。
    return entries


def parse_bibliography(text: str, lang: str = "en") -> list[dict[str, Any]]:
    """按内容分派：JSON 走 CSL-JSON，其余按 BibTeX/BibLaTeX。"""
    if looks_like_csl_json(text):
        return parse_csl_json(text, lang)
    return parse_bibtex(text)


def load_bibliography(text: str, lang: str = "en") -> BibliographyData:
    """完整解析一次，返回键、判重、crossref 提示与可显示错误。

    调用方不再分别调用 `bibliography_problem` + `bibliography_keys` + 引擎解析。
    同一份文本只在这里分派一次，避免大库重复分词，也避免各出口各自吞异常。
    """
    problem: Optional[str] = None
    problem_line: Optional[int] = None
    crossrefs: tuple[str, ...] = ()
    try:
        if looks_like_csl_json(text):
            entries = parse_csl_json(text, lang)
        else:
            entries, crossref_values = parse_bibtex_with_crossrefs(text)
            crossrefs = tuple(crossref_values)
    except BibtexFieldSyntaxError as exc:
        entries = []
        problem_line = exc.line
        problem = t(
            "biblio.bib_field_syntax",
            lang,
            key=exc.key,
            line=exc.line,
            detail=exc.detail,
        )
    except BibtexParseError as exc:
        entries = []
        problem_line = exc.line
        problem = t("biblio.bib_unclosed", lang, key=exc.key, line=exc.line)
    except BiblioError as exc:
        entries = []
        problem = str(exc)
    except Exception as exc:  # BibTeX 解析器异常也按当前文献库无效处理，不冒内部错误
        entries = []
        problem = str(exc) or type(exc).__name__

    # 判重按折叠大小写：底层引擎把 id 全转小写存，而上层按原样大小写查。
    # 用 lower() 与引擎一致，不用 casefold()。
    seen: set[str] = set()
    duplicates: list[str] = []
    for entry in entries:
        key = str(entry.get("id") or "")
        if not key:
            continue
        folded = key.lower()
        if folded in seen and key not in duplicates:
            duplicates.append(key)
        seen.add(folded)
    if duplicates and problem is None:
        problem = t("biblio.duplicate_keys", lang, keys=", ".join(duplicates[:5]))

    keys = frozenset(str(entry.get("id") or "") for entry in entries if entry.get("id"))
    if problem is not None:
        crossrefs = ()
    return BibliographyData(
        entries=tuple(entries),
        keys=keys,
        duplicate_keys=tuple(duplicates),
        crossrefs=crossrefs,
        problem=problem,
        problem_line=problem_line,
    )


def bibliography_problem(text: str, lang: str = "en") -> Optional[str]:
    """能读就说 None，不能读就返回一句可显示的原因。

    预检与导出共用：同一种坏文献库不该在一个出口是「文献库为空」、另一个是 traceback。
    JSON 解析会真正失败；两种格式都要检查**重复 key**——引擎只会保留其中一条，
    而 `[1]` 到底指向哪一条，用户从成品上看不出来。
    """
    return load_bibliography(text, lang).problem


def bibliography_keys(text: str, lang: str = "en") -> set[str]:
    """文献库里全部可引用的 key（CSL-JSON 的 `id`；BibTeX 走正则，容忍语法小瑕疵）。"""
    return set(load_bibliography(text, lang).keys)
