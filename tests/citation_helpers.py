"""Low-level citation-engine test adapter.

Production `CitationEngine.cite()` accepts the named `CiteRequest` shape only.
Many focused CSL tests build short tuple literals, so this test-only subclass
keeps those fixtures compact without preserving a compatibility entry point in
the product code.
"""

from __future__ import annotations

from md_to_word.transform.citations import (
    CitationEngine as _CitationEngine,
    CitationError,
    CiteRequest,
)


def _request(value) -> CiteRequest:
    if isinstance(value, CiteRequest):
        return value
    parts = tuple(value)
    if not parts:
        raise CitationError("citation item has no key")

    def text(index: int, default: str = "") -> str:
        if len(parts) <= index or parts[index] is None:
            return default
        return str(parts[index])

    return CiteRequest(
        key=text(0),
        locator=text(1),
        prefix=text(2),
        label=text(3, "page"),
        suppress_author=bool(parts[4]) if len(parts) > 4 else False,
    )


class CitationEngine(_CitationEngine):
    def cite(self, keys, narrative: bool = False):
        return super().cite([_request(key) for key in keys], narrative=narrative)


__all__ = ["CitationEngine", "CitationError", "CiteRequest"]
