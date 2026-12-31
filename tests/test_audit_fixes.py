"""Regression tests for bugs found during the full pre-release audit."""

from __future__ import annotations

import zipfile
from io import BytesIO
from pathlib import Path

import pytest
from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import Part

from md_to_word.audit.inspector import audit_docx_against_spec
from md_to_word.i18n import t
from md_to_word.model.html_table import ends_html_table, extract_html_table
from md_to_word.model.reader import MarkdownError, _split_table_cells_raw, read_markdown
from md_to_word.pipeline import ExportOptions, run_export_pipeline
from md_to_word.spec.models import TemplateSpec
from md_to_word.spec.parser import parse_format
from md_to_word.template.base_merge import _carry_rel
from md_to_word.utils.masking import mask_html_comments
from md_to_word.utils.metadata import scrub_metadata
from md_to_word.utils.skill_utils import (
    bracketed_crossref_issues,
    citation_syntax_issues,
    cited_keys,
    dialect_issues,
)


def test_link_citations_false_keeps_body_citation_text(tmp_path: Path):
    bib = tmp_path / "refs.bib"
    bib.write_text(
        "@article{smith2020,\n"
        "  author = {Smith, John},\n"
        "  title = {A Test Paper},\n"
        "  journal = {Journal of Tests},\n"
        "  year = {2020}\n"
        "}\n",
        encoding="utf-8",
    )
    md = tmp_path / "paper.md"
    md.write_text(
        "---\n"
        "bibliography: refs.bib\n"
        "link-citations: false\n"
        "---\n\n"
        "# Intro\n\n"
        "See [@smith2020] for details.\n\n"
        "%% References-Title References\n",
        encoding="utf-8",
    )
    out = tmp_path / "paper.docx"
    res = run_export_pipeline(ExportOptions(input_path=md, output_path=out, preset="en-nature"))
    assert res.ok, res.errors
    doc = Document(out)
    body_text = "\n".join(p.text for p in doc.paragraphs if p.text.startswith("See "))
    assert "Smith" in body_text or "1" in body_text, f"Expected citation in body paragraph, got: {body_text!r}"


def test_mask_html_comments_ignores_dollars_inside_inline_code():
    src = "Use `$$` to open.\n\n<!-- real comment -->\n\nUse `$$` to close.\n"
    cleaned = mask_html_comments(src)
    assert "real comment" not in cleaned
    assert "`$$`" in cleaned


def test_carry_rel_handles_external_image_and_raw_part_image():
    src_doc = Document()
    dst_doc = Document()
    # External image relationship must not access target_part.blob
    ext_rid = src_doc.part.relate_to(
        "https://example.com/pic.png", RT.IMAGE, is_external=True
    )
    new_ext_rid = _carry_rel(src_doc.part, dst_doc.part, ext_rid, {})
    assert new_ext_rid is not None
    assert dst_doc.part.rels[new_ext_rid].is_external is True

    # Raw Part destination (header/footer/notes) lacks get_or_add_image
    png = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00"
        b"\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    img_rid, _ = src_doc.part.get_or_add_image(BytesIO(png))
    raw_part = Part(
        PackURI("/word/header-mdw1.xml"),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml",
        b"<w:hdr xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'><w:p/></w:hdr>",
        dst_doc.part.package,
    )
    new_img_rid = _carry_rel(src_doc.part, raw_part, img_rid, {})
    assert new_img_rid is not None
    assert raw_part.rels[new_img_rid].target_part.blob == png


def test_unsorted_numeric_citation_with_locators_preserves_numbers(tmp_path: Path):
    csl = tmp_path / "num-loc.csl"
    csl.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<style xmlns="http://purl.org/net/xbiblio/csl" class="in-text" version="1.0">'
        '<info><title>Num Loc</title><id>http://example.com/num-loc</id></info>'
        '<citation collapse="citation-number" after-collapse-delimiter="; ">'
        '<layout prefix="(" suffix=")" delimiter=", ">'
        '<text variable="citation-number"/>'
        '<group prefix=", p. "><text variable="locator"/></group>'
        '</layout></citation>'
        '<bibliography><layout><text variable="citation-number"/><text variable="title"/></layout></bibliography>'
        '</style>',
        encoding="utf-8",
    )
    bib = (
        "@book{a, author={Alpha, A.}, title={First}, year={2020}}\n"
        "@book{b, author={Beta, B.}, title={Second}, year={2021}}\n"
    )
    from md_to_word.transform.citations import CitationEngine

    engine = CitationEngine(bib, csl, "en", citation_lang="en")
    engine.reserve(["a", "b"])
    segments = engine.cite([("a", "3", "", "page", False), ("b", "4", "", "page", False)])
    text = "".join(s for s, _ in segments)
    assert text == "(1, p. 3; 2, p. 4)"


def test_inspector_header_distance_without_margins(tmp_path: Path):
    doc = Document()
    doc.add_paragraph("Hello")
    out = tmp_path / "doc.docx"
    doc.save(out)
    spec = TemplateSpec(header_distance=1.5)
    # Must not raise UnboundLocalError on `pgmar`
    matched, problems = audit_docx_against_spec(out, tmp_path / "fmt.txt", "en", spec=spec)
    assert isinstance(matched, bool)
    assert isinstance(problems, list)


def test_spec_parser_table_align_and_bright_font():
    spec = parse_format("# schema: 1\nTable: table-align center\nBody-Text: Bright 12pt\n")
    assert spec.table.get("align") == "center"
    assert spec.styles[0]["font_name"][0] == "Bright"

    spec_zh = parse_format("# schema: 1\n表格：表格对齐 居中\n")
    assert spec_zh.table.get("align") == "center"


def test_skill_utils_footnote_math_masking_and_dialect_continue():
    assert citation_syntax_issues("Text [^note@1].\n\n[^note@1]: note\n") == []
    assert list(cited_keys("$@foo$\n\n$$\n\\text{see}@bar\n$$\n<!-- @baz -->\n")) == []
    assert bracketed_crossref_issues("$x[@eq-1]$\n\n$$\nA[@fig-2]\n$$\n<!-- [@tbl-3] -->\n") == []

    issues = dialect_issues("![a](x.png){bad=1}\n\n<br>\n")
    assert len(issues) >= 2, f"Expected dialect_issues to continue after bad image attr, got {issues}"


def test_html_table_ignores_close_tag_in_inline_code():
    line = "<table><tr><td>`</table>`</td></tr></table>"
    assert ends_html_table(line) is True
    lines = ["<table>", "<tr><td>`</table>`</td></tr>", "</table>"]
    assert ends_html_table(lines[1]) is False
    src, nxt = extract_html_table(lines, 0)
    assert nxt == 3
    assert src == "\n".join(lines)


def test_table_split_dollar_and_quote_error_line():
    assert _split_table_cells_raw("Price $5 | $10") == ["Price $5 ", " $10"]
    with pytest.raises(MarkdownError) as exc:
        read_markdown("line1\n\n> ```\n> unclosed\n")
    assert exc.value.line == 3


def test_i18n_html_table_no_attr_en_includes_name():
    msg = t("reader.html_table.no_attr", "en", line=2, tag="tr", name="style")
    assert "style" in msg


def test_scrub_metadata_handles_non_w_prefix_author(tmp_path: Path):
    src = tmp_path / "base.docx"
    doc = Document()
    doc.add_paragraph("Body")
    doc.save(src)

    patched = tmp_path / "patched.docx"
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(patched, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == "word/document.xml":
                xml = data.decode("utf-8").replace(
                    "</w:body>",
                    '<ns0:ins xmlns:ns0="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
                    'ns0:id="1" ns0:author="Alice Secret" ns0:initials="AS">'
                    '<ns0:r><ns0:t>Inserted</ns0:t></ns0:r></ns0:ins></w:body>',
                )
                data = xml.encode("utf-8")
            zout.writestr(info, data)

    scrub_metadata(patched, "en")
    with zipfile.ZipFile(patched) as z:
        doc_xml = z.read("word/document.xml").decode("utf-8")
    assert "Alice Secret" not in doc_xml
    assert 'initials="AS"' not in doc_xml
