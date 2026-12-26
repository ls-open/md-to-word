"""Style facts one place, read from the parsed CSL tree.

The citation engine used to read some options from `citation.attrib` and others
from the raw style text with regexes (`initialize-with`, `page-range-format`,
`citation-number` affixes). A regex only sees double quotes and can match a
comment; a second copy of the same fact then drifts from the parsed tree.

`StyleProfile` is that one place. It is built once per style and read like a
record: no rendering, no I/O, no engine state.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping


def _first_attr(root, name: str) -> str | None:
    """A style-level attribute, or the first matching attribute in document order.

    CSL puts `initialize-with` and `initialize-with-hyphen` on `<style>` in most
    styles but allows them on `<name>`; both spellings mean the same default.
    """
    value = root.get(name)
    if value is not None:
        return value
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        value = element.get(name)
        if value is not None:
            return value
    return None


def _title(root) -> str:
    node = root.find(
        "{http://purl.org/net/xbiblio/csl}info/"
        "{http://purl.org/net/xbiblio/csl}title")
    return " ".join(str(node.text or "").split()) if node is not None else ""


def _style_id(root) -> str:
    node = root.find(
        "{http://purl.org/net/xbiblio/csl}info/"
        "{http://purl.org/net/xbiblio/csl}id")
    return str(node.text or "").strip() if node is not None else ""


def _number_tag(bibliography) -> Any | None:
    if bibliography is None:
        return None
    found = bibliography.xpath_search(
        './/cs:text[@variable="citation-number"]')
    return found[0] if found else None


_CSL_NS = "http://purl.org/net/xbiblio/csl"


def _renders_variable(section, root, variable: str) -> bool:
    """这一节（citation 或 bibliography）是否显式渲染了 `variable`。

    沿 `<text macro="…">` 追进宏定义；只在另一节里渲染不算。
    """
    if section is None:
        return False
    macros = {
        element.get("name"): element
        for element in root.iter()
        if isinstance(element.tag, str)
        and element.tag == f"{{{_CSL_NS}}}macro"
    }
    seen: set[str] = set()
    pending = [section]
    while pending:
        node = pending.pop()
        for element in node.iter():
            if not isinstance(element.tag, str):
                continue
            if element.tag != f"{{{_CSL_NS}}}text":
                continue
            if element.get("variable") == variable:
                return True
            name = element.get("macro")
            if name and name in macros and name not in seen:
                seen.add(name)
                pending.append(macros[name])
    return False


@dataclass(frozen=True)
class StyleProfile:
    """Everything the citation layer needs to know about one CSL style."""

    citation: Any | None
    bibliography: Any | None
    citation_layout: Any | None
    bibliography_layout: Any | None
    citation_sort: Any | None
    bibliography_sort: Any | None
    citation_options: Mapping[str, str]
    collapse: str
    collapse_delimiter: str
    after_collapse_delimiter: str
    numeric: bool
    year_suffix: bool
    renders_citation_year_suffix: bool
    renders_bibliography_year_suffix: bool
    add_names: bool
    add_givenname: bool
    rule_names: bool
    initials_all: bool
    initials_only: bool
    needs_disambiguation: bool
    initialize_with: str
    initialize_with_set: bool
    initialize_with_hyphen: bool
    name_as_sort_order: str | None
    sort_separator: str
    et_al_use_first: int
    names_count: int
    number_affixes: tuple[str, str]
    renders_citation_number: bool
    first_field_column: bool
    substitute: str | None
    punctuation_in_quote: bool
    page_range_format: str | None
    gbt_language_groups: bool
    layout: tuple[str, str, str]

    @classmethod
    def read(cls, style, style_text: str) -> "StyleProfile":
        root = style.root
        citation = root.citation
        bibliography = root.bibliography
        citation_layout = (
            citation.default_layout() if citation is not None else None)
        bibliography_layout = (
            bibliography.default_layout() if bibliography is not None else None)
        options = dict(citation.attrib) if citation is not None else {}

        number_tag = _number_tag(bibliography)
        number_prefix = (number_tag.get("prefix") or "") if number_tag is not None else ""
        number_suffix = (number_tag.get("suffix") or "") if number_tag is not None else ""

        mode = options.get("collapse", "")
        numeric = mode == "citation-number"

        layout_attrs = (
            dict(citation_layout.attrib) if citation_layout is not None else {})
        initialize_with = _first_attr(root, "initialize-with")
        initialize_hyphen = _first_attr(root, "initialize-with-hyphen")
        rule = options.get("givenname-disambiguation-rule", "by-cite")
        identity = re.sub(
            r"[^a-z0-9]+", " ",
            f"{_title(root)} {_style_id(root)}".lower(),
        )

        return cls(
            citation=citation,
            bibliography=bibliography,
            citation_layout=citation_layout,
            bibliography_layout=bibliography_layout,
            citation_sort=citation.sort if citation is not None else None,
            bibliography_sort=bibliography.sort if bibliography is not None else None,
            citation_options=options,
            collapse=mode,
            collapse_delimiter=(
                options["cite-group-delimiter"]
                if options.get("cite-group-delimiter") is not None
                else layout_attrs.get("delimiter", "; ")
                if options.get("after-collapse-delimiter") is not None
                else options.get("year-suffix-delimiter")
                if mode in ("year-suffix", "year-suffix-ranged")
                and options.get("year-suffix-delimiter") is not None
                else ", "
            ),
            after_collapse_delimiter=(
                options.get("after-collapse-delimiter")
                or layout_attrs.get("delimiter", "; ")
            ),
            numeric=numeric,
            year_suffix=options.get("disambiguate-add-year-suffix") == "true",
            renders_citation_year_suffix=_renders_variable(
                citation, root, "year-suffix"),
            renders_bibliography_year_suffix=_renders_variable(
                bibliography, root, "year-suffix"),
            add_names=options.get("disambiguate-add-names") == "true",
            add_givenname=options.get("disambiguate-add-givenname") == "true",
            rule_names=rule != "by-cite",
            initials_all=rule.startswith("all-names"),
            initials_only=rule.endswith("with-initials"),
            needs_disambiguation=bool(
                options.get("disambiguate-add-givenname") == "true"
                or options.get("disambiguate-add-names") == "true"
                or options.get("disambiguate-add-year-suffix") == "true"
                or "disambiguate" in style_text
            ),
            initialize_with=initialize_with if initialize_with is not None else ". ",
            initialize_with_set=initialize_with is not None,
            initialize_with_hyphen=(
                initialize_hyphen is None
                or initialize_hyphen.strip().lower() != "false"
            ),
            name_as_sort_order=(
                root.get("name-as-sort-order")
                or (citation.get("name-as-sort-order") if citation is not None else None)
            ),
            sort_separator=(
                root.get("sort-separator")
                or (citation.get("sort-separator") if citation is not None else None)
                or ", "
            ),
            et_al_use_first=int(options.get("et-al-use-first", "1") or 1),
            names_count=(
                len(citation.xpath_search(".//cs:names"))
                if citation is not None else 0
            ),
            number_affixes=(number_prefix, number_suffix),
            renders_citation_number=bool(
                number_tag is not None
                or (citation is not None and citation.xpath_search(
                    './/cs:text[@variable="citation-number"]'))
            ),
            first_field_column=bool(
                number_tag is not None
                or (bibliography is not None
                    and "second-field-align" in bibliography.attrib)
            ),
            substitute=(
                bibliography.get("subsequent-author-substitute")
                if bibliography is not None else None
            ),
            punctuation_in_quote=(
                str(root.get_locale_option("punctuation-in-quote")).lower()
                == "true"
            ),
            page_range_format=root.get("page-range-format"),
            gbt_language_groups=(
                "author date" in identity and "gb t 7714" in identity),
            layout=(
                layout_attrs.get("prefix", ""),
                layout_attrs.get("suffix", ""),
                layout_attrs.get("delimiter", "; "),
            ),
        )
