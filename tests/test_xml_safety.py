"""XML parsing goes through one non-expanding parser configuration."""

from __future__ import annotations

from io import BytesIO

import pytest
from lxml import etree

from md_to_word.utils.xml import parse_xml, parse_xml_tree, xml_parser


def test_parse_xml_does_not_expand_external_entities() -> None:
    payload = (
        b'<!DOCTYPE root [<!ENTITY secret SYSTEM "file:///etc/hosts">]>'
        b"<root>&secret;</root>"
    )
    root = parse_xml(payload)
    assert root.text is None
    assert b"localhost" not in etree.tostring(root)


def test_parse_helpers_preserve_explicit_formatting_options() -> None:
    payload = b"<root>  <!-- note --> <child/>  </root>"
    compact = parse_xml(payload)
    preserved = parse_xml(payload, remove_blank_text=False, remove_comments=False)
    comments_removed = parse_xml(payload, remove_comments=True)
    assert compact.tag == preserved.tag == comments_removed.tag == "root"
    assert len(preserved) == 2
    assert len(comments_removed) == 1
    assert compact[1].tag == "child"
    assert comments_removed[0].tag == "child"

    tree = parse_xml_tree(BytesIO(payload), remove_comments=True)
    assert len(tree.getroot()) == 1


def test_xml_parser_supports_element_class_lookup() -> None:
    class Root(etree.ElementBase):
        def marker(self) -> str:
            return "custom"

    lookup = etree.ElementDefaultClassLookup(element=Root)
    parser = xml_parser(element_class_lookup=lookup)
    root = etree.fromstring(b"<root/>", parser)
    assert isinstance(root, Root)
    assert root.marker() == "custom"


def test_malformed_xml_fails_with_normal_xml_error() -> None:
    with pytest.raises(etree.XMLSyntaxError):
        parse_xml(b"<root>")
