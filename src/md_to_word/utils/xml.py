"""Safe, shared XML parsing helpers.

OOXML parts and CSL files are data, never executable documents.  Every parser
created here disables DTD loading, external entities and network access, while
still allowing callers to opt into whitespace/comment handling or a custom
element-class lookup.  Keeping those security options in one place prevents a
new parsing site from silently weakening the boundary.
"""

from __future__ import annotations

from typing import Any

from lxml import etree


def xml_parser(
    *,
    remove_blank_text: bool = False,
    remove_comments: bool = False,
    encoding: str | None = None,
    element_class_lookup: Any | None = None,
) -> etree.XMLParser:
    """Return the repository's standard non-expanding XML parser."""
    parser = etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
        huge_tree=False,
        remove_blank_text=remove_blank_text,
        remove_comments=remove_comments,
        encoding=encoding,
    )
    if element_class_lookup is not None:
        parser.set_element_class_lookup(element_class_lookup)
    return parser


def parse_xml(
    source: str | bytes | bytearray,
    *,
    remove_blank_text: bool = False,
    remove_comments: bool = False,
    element_class_lookup: Any | None = None,
) -> etree._Element:
    """Parse an in-memory XML document with the safe repository parser."""
    data = source.encode("utf-8") if isinstance(source, str) else bytes(source)
    return etree.fromstring(
        data,
        xml_parser(
            remove_blank_text=remove_blank_text,
            remove_comments=remove_comments,
            element_class_lookup=element_class_lookup,
        ),
    )


def parse_xml_tree(
    source,
    *,
    remove_blank_text: bool = False,
    remove_comments: bool = False,
    encoding: str | None = None,
    element_class_lookup: Any | None = None,
    parser: etree.XMLParser | None = None,
) -> etree._ElementTree:
    """Parse an XML file or file-like object with the same safe defaults."""
    if parser is None:
        parser = xml_parser(
            remove_blank_text=remove_blank_text,
            remove_comments=remove_comments,
            encoding=encoding,
            element_class_lookup=element_class_lookup,
        )
    return etree.parse(source, parser)


def local_name(element) -> str:
    """Local part of an element or attribute name (`{namespace}tag` → `tag`)."""
    return etree.QName(element).localname
