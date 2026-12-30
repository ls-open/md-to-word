"""Structured formats must be edited with their parsers, not text regexes."""

from __future__ import annotations

import zipfile

from lxml import etree

from md_to_word.audit.postflight import docx_text
from md_to_word.csl.disambiguation import Variant, clone
from md_to_word.transform.csl_clean import is_csl, strip_direct_formatting
from md_to_word.writer._section_mixin import _xml_has_page_field


_CSL = "http://purl.org/net/xbiblio/csl"
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def test_csl_normalization_uses_xml_tree_not_tag_regex() -> None:
    style = f'''<?xml version="1.0" encoding="UTF-8"?>
<style xmlns="{_CSL}" version="1.0">
  <!-- <bibliography hanging-indent="true"> must stay inside the comment -->
  <bibliography hanging-indent='true' line-spacing="12pt" second-field-align="flush">
    <layout><text variable="title"/></layout>
  </bibliography>
</style>'''
    cleaned, removed = strip_direct_formatting(style)
    assert removed == ["hanging-indent", "line-spacing"]
    root = etree.fromstring(cleaned.encode("utf-8"))
    bibliography = root.find(f"{{{_CSL}}}bibliography")
    assert bibliography is not None
    assert "hanging-indent" not in bibliography.attrib
    assert "line-spacing" not in bibliography.attrib
    assert bibliography.get("second-field-align") == "flush"
    assert "must stay inside the comment" in cleaned

    prefixed = f'''<cs:style xmlns:cs="{_CSL}"><cs:bibliography hanging-indent='true'>
      <cs:layout/></cs:bibliography></cs:style>'''
    assert is_csl(prefixed)
    assert strip_direct_formatting(prefixed)[1] == ["hanging-indent"]
    assert not is_csl(f"<!-- <style xmlns='{_CSL}'><bibliography/></style> -->")


def test_style_clone_ignores_comments_and_single_quoted_attributes() -> None:
    style = f'''<?xml version="1.0" encoding="utf-8"?>
<style xmlns="{_CSL}" version="1.0">
  <citation et-al-min="3">
    <layout><!-- <names variable="fake"><name et-al-use-first="8"/></names> -->
      <names variable="author"><name et-al-use-first='1'/></names>
      <names variable="editor"><name et-al-use-first='1'/></names>
    </layout>
  </citation>
</style>'''
    result = clone(style, 1, Variant(extra_names=1, names_index=1))
    root = etree.fromstring(result.encode("utf-8"))
    names = list(root.iter(f"{{{_CSL}}}name"))
    assert [name.get("et-al-use-first") for name in names] == ["1", "2"]


def test_docx_text_reads_ooxml_tree_and_preserves_run_boundaries(tmp_path) -> None:
    path = tmp_path / "structured.docx"
    xml = f'''<?xml version="1.0" encoding="UTF-8"?>
<w:document xmlns:w="{_W}" xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">
  <w:body>
    <w:p><w:r><w:t>Hel</w:t></w:r><w:r><w:tab/><w:t>lo &amp; 世界</w:t></w:r></w:p>
    <w:p><w:r><w:t>Quoted </w:t></w:r><m:oMath><m:r><m:t>x+1</m:t></m:r></m:oMath></w:p>
  </w:body>
</w:document>'''
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", xml)
    assert docx_text(path) == "Hel lo & 世界\nQuoted x+1"


def test_page_field_detection_uses_field_structure_not_literal_text() -> None:
    literal = (
        f'<w:hdr xmlns:w="{_W}"><w:p><w:r><w:t>PAGE</w:t></w:r></w:p></w:hdr>'
    ).encode("utf-8")
    assert not _xml_has_page_field(literal)

    split_field = (
        f'<w:ftr xmlns:w="{_W}"><w:p>'
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText> PA</w:instrText></w:r>'
        '<w:r><w:instrText>GE </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        '<w:r><w:t>1</w:t></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        '</w:p></w:ftr>'
    ).encode("utf-8")
    assert _xml_has_page_field(split_field)

    other_field = (
        f'<w:ftr xmlns:w="{_W}"><w:p>'
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText> SECTIONPAGES </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        '</w:p></w:ftr>'
    ).encode("utf-8")
    assert not _xml_has_page_field(other_field)
