"""XML parsing goes through one non-expanding parser configuration."""

from __future__ import annotations

import ast
from io import BytesIO
from pathlib import Path

import pytest
from lxml import etree

from md_to_word.utils.xml import parse_xml, parse_xml_tree, xml_parser


_SOURCE = Path(__file__).resolve().parents[1] / "src" / "md_to_word"
_XML_ENTRY = _SOURCE / "utils" / "xml.py"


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


_FORBIDDEN_XML = {
    "XML", "XMLParser", "XMLPullParser", "XPathEvaluator", "fromstring",
    "iterparse", "parse",
}


def _dotted_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _dotted_name(node.value)
        return f"{parent}.{node.attr}" if parent else None
    return None


def _unsafe_lxml_calls(source: str) -> list[str]:
    """Resolve imports and aliases, then return every raw lxml parse call."""
    tree = ast.parse(source)
    etree_modules: set[str] = set()
    direct: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "lxml.etree":
                    etree_modules.add(alias.asname or alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module == "lxml":
                for alias in node.names:
                    if alias.name == "etree":
                        etree_modules.add(alias.asname or alias.name)
            elif node.module == "lxml.etree":
                for alias in node.names:
                    if alias.name in _FORBIDDEN_XML:
                        direct.add(alias.asname or alias.name)

    def unsafe_name(name: str | None) -> bool:
        if not name:
            return False
        if name in direct:
            return True
        for module in etree_modules:
            if name.startswith(module + "."):
                leaf = name.rsplit(".", 1)[-1]
                return leaf in _FORBIDDEN_XML
        return False

    offenders: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if unsafe_name(_dotted_name(node.func)):
            offenders.append(f"line {node.lineno}: {_dotted_name(node.func)}")
        elif isinstance(node.func, ast.Name) and node.func.id == "getattr" and node.args:
            owner = _dotted_name(node.args[0])
            attr = node.args[1].value if len(node.args) > 1 and isinstance(node.args[1], ast.Constant) else None
            if owner and any(owner == module or owner.startswith(module + ".") for module in etree_modules) and attr in _FORBIDDEN_XML:
                offenders.append(f"line {node.lineno}: getattr({owner}, {attr!r})")
    return offenders


def test_production_code_does_not_bypass_the_safe_xml_entry() -> None:
    """External lxml parsing must use ``utils.xml``, including aliased imports."""
    offenders: list[str] = []
    for path in sorted(_SOURCE.rglob("*.py")):
        if path == _XML_ENTRY:
            continue
        for finding in _unsafe_lxml_calls(path.read_text(encoding="utf-8")):
            offenders.append(f"{path.relative_to(_SOURCE)}: {finding}")
    assert offenders == []


def test_safety_guard_catches_aliases_and_dynamic_lookup() -> None:
    source = """
from lxml import etree as tree
from lxml.etree import fromstring as read_xml
read_xml(b'<x/>')
tree.iterparse('x.xml')
getattr(tree, 'XMLParser')()
"""
    assert len(_unsafe_lxml_calls(source)) == 3
