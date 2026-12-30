"""引文 key 的语法。

正文读取（`model.reader`）与预检（`utils.skill_utils`）必须认同一套字符：
预检认了 `k+5`、读取器只读到 `k`，就会出现「预检通过、产物引错条目」。
字符集由 citeproc 实测而来——`k1:2` / `k-2` / `k_3` / `k.4` / `k+5` / `k%7` / `k/7` / `k&7`
都能在 `.bib` 里命中。
"""

from __future__ import annotations

from dataclasses import dataclass
import re

# 首字符是字母数字或 `_`；其后允许 `: . - _ + / % &`
CITE_KEY_PATTERN = r"\w[\w:.\-+/%&]*"

# `@` 前是 ASCII 字母数字或 `_` 时不算引文（`user@example.com` 原样输出）；
# `-@key`（抑制作者）的 `@` 前是 `-`，所以 `-` 不能进排除集。
CITE_KEY_RE = __import__("re").compile(rf"(?<![A-Za-z0-9_@])@({CITE_KEY_PATTERN})")

# 一组括号引文里，每个分号块只能有一个 `@key`，后面可选 `, locator`。
CITE_TOKEN_RE = re.compile(
    rf"(?<![A-Za-z0-9_@])@(?P<key>{CITE_KEY_PATTERN})"
    r"(?P<rest>(?:,\s*[^;\[\]]+)?)"
)

_LOCATOR_LABELS = {
    "p": "page", "pp": "page", "page": "page", "pages": "page",
    "chap": "chapter", "chapter": "chapter", "sec": "section", "section": "section",
    "para": "paragraph", "paragraph": "paragraph", "fig": "figure", "figure": "figure",
    "tbl": "table", "table": "table", "n": "note", "note": "note",
    "vol": "volume", "volume": "volume", "no": "issue", "issue": "issue",
}


class CitationSyntaxError(ValueError):
    """括号引文不符合封闭语法；调用方给出源码行号后直接阻断。"""

    def __init__(self, snippet: str, reason: str) -> None:
        self.snippet = snippet
        self.reason = reason
        super().__init__(f"unsupported citation syntax: {snippet!r} ({reason})")


@dataclass(frozen=True)
class CitationPart:
    key: str
    prefix: str = ""
    locator: str = ""
    label: str = "page"
    suppress_author: bool = False


def parse_locator(raw: str, *, snippet: str = "") -> tuple[str, str]:
    """`p. 33` → (`page`, `33`)；未知英文标签拒绝，不再猜成页码。"""
    text = raw.strip().lstrip(", ").strip()
    if not text:
        return "page", ""
    found = re.match(r"^(?P<label>[A-Za-z]{1,11})\.?\s+(?P<value>.+)$", text)
    if found:
        label = _LOCATOR_LABELS.get(found.group("label").lower())
        if label is None:
            raise CitationSyntaxError(snippet or text, f"unknown locator label {found.group('label')!r}")
        return label, found.group("value").strip()
    if re.match(r"^[A-Za-z]", text):
        raise CitationSyntaxError(snippet or text, f"malformed locator {text!r}")
    return "page", text


def parse_citation_body(body: str) -> tuple[CitationPart, ...]:
    """严格解析括号引文；任何未消费文字都报错，绝不静默丢内容。"""
    inner = body.strip()
    if inner.startswith("[") and inner.endswith("]"):
        inner = inner[1:-1]
    parts: list[CitationPart] = []
    for raw_chunk in inner.split(";"):
        chunk = raw_chunk.strip()
        if not chunk:
            raise CitationSyntaxError(body, "empty citation item")
        matches = list(CITE_TOKEN_RE.finditer(chunk))
        if len(matches) != 1:
            raise CitationSyntaxError(
                body,
                "each semicolon-separated item must contain exactly one @key",
            )
        match = matches[0]
        if match.end() != len(chunk):
            raise CitationSyntaxError(body, f"unconsumed text {chunk[match.end():]!r}")
        prefix = chunk[: match.start()].strip()
        suppress_author = prefix == "-" or prefix.endswith(" -")
        if suppress_author:
            prefix = prefix[:-1].rstrip()
        label, locator = parse_locator(match.group("rest") or "", snippet=body)
        parts.append(CitationPart(
            key=match.group("key"),
            prefix=prefix,
            locator=locator,
            label=label,
            suppress_author=suppress_author,
        ))
    return tuple(parts)
