"""Shared structural traversal for Word fields and writer split boundaries."""

from __future__ import annotations

import inspect
from dataclasses import dataclass

import pytest
from lxml import etree

from md_to_word.template.extractor import read_decor
from md_to_word.utils.ooxml_fields import (
    WordField,
    WordFieldBoundary,
    WordFieldText,
    contains_word_field,
    iter_word_fields,
    parse_word_fields,
    split_field_instruction,
)


_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"


def _begin() -> str:
    return '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'


def _separate() -> str:
    return '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'


def _end() -> str:
    return '<w:r><w:fldChar w:fldCharType="end"/></w:r>'


def _instr(*parts: str) -> str:
    return "".join(
        f'<w:r><w:instrText xml:space="preserve">{part}</w:instrText></w:r>'
        for part in parts
    )


_IF_TAIL = _instr(' = 1 "奇数页" "偶数页" ')


def _part_xml(body: str, *, root: str = "hdr") -> bytes:
    return (
        f'<w:{root} xmlns:w="{_W}" xmlns:r="{_R}">{body}</w:{root}>'
    ).encode("utf-8")


@dataclass
class _StubRef:
    parts: dict[str, bytes]
    all_sects: list
    lang: str = "zh"


def _decor_ref(body: str, *, root: str = "hdr") -> _StubRef:
    tag = "headerReference" if root == "hdr" else "footerReference"
    sect = etree.fromstring(
        f'<w:sectPr xmlns:w="{_W}" xmlns:r="{_R}">'
        f'<w:{tag} w:type="default" r:id="rId1"/>'
        "</w:sectPr>"
    )
    rels = (
        f'<Relationships xmlns="{_PKG_REL}">'
        '<Relationship Id="rId1" Target="header1.xml"/>'
        "</Relationships>"
    ).encode("utf-8")
    return _StubRef(
        parts={
            "word/_rels/document.xml.rels": rels,
            "word/header1.xml": _part_xml(body, root=root),
        },
        all_sects=[sect],
    )


def test_nested_fields_and_split_instructions_build_one_semantic_tree() -> None:
    body = (
        "<w:p>"
        "<w:r><w:t>前</w:t></w:r>"
        f"{_begin()}{_instr(' IF ')}{_separate()}"
        "<w:r><w:t>缓存</w:t><w:br/><w:t>文本</w:t></w:r>"
        '<w:fldSimple w:instr=" NUMPAGES "><w:r><w:t>3</w:t></w:r></w:fldSimple>'
        f"{_begin()}{_instr(' PA', 'GE ')}{_separate()}"
        "<w:r><w:t>9</w:t></w:r>"
        f"{_end()}{_end()}"
        "<w:r><w:tab/></w:r><w:r><w:t>后</w:t></w:r>"
        "</w:p>"
    )

    parsed = parse_word_fields(_part_xml(body))

    assert parsed.parts[0] == WordFieldBoundary("paragraph")
    assert parsed.parts[1] == WordFieldText("前")
    outer = parsed.parts[2]
    assert isinstance(outer, WordField)
    assert outer.instruction == " IF "
    assert outer.simple is False
    assert outer.result == (
        WordFieldText("缓存"),
        WordFieldBoundary("line-break"),
        WordFieldText("文本"),
        WordField(' NUMPAGES ', (WordFieldText("3"),), simple=True),
        WordField(' PAGE ', (WordFieldText("9"),)),
    )
    assert parsed.parts[3:] == (
        WordFieldBoundary("tab"),
        WordFieldText("后"),
    )
    assert {
        split_field_instruction(field.instruction)[0]
        for field in iter_word_fields(parsed.parts)
    } == {"IF", "NUMPAGES", "PAGE"}
    assert contains_word_field(parsed, "PAGE")
    assert not contains_word_field(parsed, "SECTIONPAGES")


def test_field_in_an_instruction_is_an_operand_not_visible_output() -> None:
    body = (
        "<w:p>"
        f"{_begin()}{_instr(' IF ')}"
        f'<w:fldSimple w:instr=" DOCPROPERTY X "><w:r><w:t>Title</w:t></w:r></w:fldSimple>'
        f"{_complex((' PAGE ',), cached='1')}"
        f"{_IF_TAIL}{_separate()}"
        "<w:r><w:t>奇数页</w:t></w:r>"
        f"{_end()}"
        "</w:p>"
    )

    parsed = parse_word_fields(_part_xml(body))
    outer = next(part for part in parsed.parts if isinstance(part, WordField))
    assert outer.result == (WordFieldText("奇数页"),)
    assert "Title1" in outer.instruction
    assert not contains_word_field(parsed, "PAGE")

    lines, doubt = read_decor(_decor_ref(body))
    assert lines == ["页眉内容：奇数页"]
    assert any("IF" in note for note in doubt)
    assert not any("PAGE" in note for note in doubt)


def test_read_decor_uses_shared_tree_for_nested_cache_and_boundaries() -> None:
    body = (
        "<w:p>"
        "<w:r><w:t>前</w:t></w:r>"
        f"{_begin()}{_instr(' IF ')}{_separate()}"
        "<w:r><w:t>缓存</w:t><w:br/><w:t>文本</w:t></w:r>"
        '<w:fldSimple w:instr=" NUMPAGES "><w:r><w:t>3</w:t></w:r></w:fldSimple>'
        f"{_begin()}{_instr(' PA', 'GE ')}{_separate()}"
        "<w:r><w:t>9</w:t></w:r>"
        f"{_end()}{_end()}"
        "<w:r><w:tab/></w:r><w:r><w:t>后</w:t></w:r>"
        "</w:p>"
    )

    lines, doubt = read_decor(_decor_ref(body))

    assert lines == ["页眉内容：前缓存 文本{总页数}{页码} 后"]
    assert any("IF" in note and "不会自动更新" in note for note in doubt)
    assert not any("PAGE" in note or "NUMPAGES" in note for note in doubt)


def test_simple_unknown_field_keeps_cached_text_and_marks_every_boundary() -> None:
    body = (
        "<w:p>"
        '<w:fldSimple w:instr=" DOCPROPERTY Foo ">'
        "<w:r><w:t>甲</w:t><w:tab/><w:t>乙</w:t><w:br/><w:t>丙</w:t></w:r>"
        f"{_complex((' PAGE ',), cached='7')}"
        "<w:r><w:cr/><w:t>丁</w:t></w:r>"
        "</w:fldSimple>"
        "</w:p>"
    )

    lines, doubt = read_decor(_decor_ref(body))

    assert lines == ["页眉内容：甲 乙 丙{页码} 丁"]
    assert any("DOCPROPERTY Foo" in note for note in doubt)
    assert not any("PAGE" in note for note in doubt)


def test_paragraph_boundaries_split_groups_but_field_results_stay_inline() -> None:
    body = (
        "<w:p><w:r><w:t>第一段</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>第二段</w:t></w:r></w:p>"
    )

    lines, _ = read_decor(_decor_ref(body))

    assert lines == ["页眉内容：第一段 第二段"]


def _simple(instr: str, cached: str = "0") -> str:
    return (
        f'<w:fldSimple w:instr="{instr}"><w:r><w:t>{cached}</w:t></w:r></w:fldSimple>'
    )


def _complex(instr_parts: tuple[str, ...], cached: str = "0") -> str:
    return f"{_begin()}{_instr(*instr_parts)}{_separate()}<w:r><w:t>{cached}</w:t></w:r>{_end()}"


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (f"<w:p>{_simple(' PAGE ')}</w:p>", True),
        (f"<w:p>{_simple(' page ')}</w:p>", True),
        (f"<w:p>{_complex((' PA', 'GE '))}</w:p>", True),
        (
            f"<w:p>{_begin()}{_instr(' IF ')}{_separate()}"
            f"{_complex((' PAGE ',))}{_end()}</w:p>",
            True,
        ),
        (f"<w:p>{_complex((' SECTIONPAGES ',))}</w:p>", False),
        (f"<w:p>{_simple(' SECTIONPAGES ')}</w:p>", False),
        (f"<w:p>{_complex((' PAGEREF ',))}</w:p>", False),
        (f"<w:p>{_complex((' NUMPAGES ',))}</w:p>", False),
        (f"<w:p>{_complex((' PAGEBREAK ',))}</w:p>", False),
        (f"<w:p>{_complex((' IF ',), cached='PAGE')}</w:p>", False),
        (
            f"<w:p>{_begin()}{_instr(' IF ')}{_complex((' PAGE ',), cached='1')}"
            f"{_IF_TAIL}{_separate()}"
            f"<w:r><w:t>奇数页</w:t></w:r>{_end()}</w:p>",
            False,
        ),
        ("<w:p><w:r><w:t>PAGE</w:t></w:r></w:p>", False),
        (f"<w:p>{_begin()}{_instr(' PAGE ')}<w:r><w:t>1</w:t></w:r></w:p>", False),
    ],
)
def test_page_field_detection_is_structural_and_whole_word(body: str, expected: bool) -> None:
    from md_to_word.writer.docx_writer import _xml_has_page_field

    assert _xml_has_page_field(_part_xml(body)) is expected


def test_page_field_detection_rejects_malformed_xml() -> None:
    from md_to_word.writer.docx_writer import _xml_has_page_field

    assert _xml_has_page_field(b"<w:hdr xmlns:w=\"" + _W.encode() + b"\"><w:p>") is False


def test_parser_distinguishes_visible_tabs_from_tab_stop_definitions() -> None:
    xml = _part_xml(
        "<w:p><w:pPr><w:tabs><w:tab w:val=\"left\" w:pos=\"720\"/></w:tabs></w:pPr>"
        "<w:r><w:tab/><w:t>甲</w:t></w:r></w:p>"
    )

    parsed = parse_word_fields(xml)

    assert parsed.parts == (
        WordFieldBoundary("paragraph"),
        WordFieldBoundary("tab"),
        WordFieldText("甲"),
    )


def test_graphic_count_includes_simple_field_subtrees() -> None:
    xml = _part_xml(
        "<w:p><w:r><w:drawing/></w:r>"
        '<w:fldSimple w:instr=" X "><w:r><w:pict/><w:object/></w:r></w:fldSimple>'
        "</w:p>"
    )

    parsed = parse_word_fields(xml)

    assert parsed.graphic_count == 3


def test_a_simple_field_element_can_be_the_parser_root() -> None:
    root = etree.fromstring(
        f'<w:fldSimple xmlns:w="{_W}" w:instr=" PAGE ">'
        "<w:r><w:t>7</w:t></w:r></w:fldSimple>"
    )

    parsed = parse_word_fields(root)

    assert parsed.parts == (
        WordField(" PAGE ", (WordFieldText("7"),), simple=True),
    )
    assert contains_word_field(parsed, "PAGE")


def test_writer_split_preserves_constructor_and_exposes_cohesive_mixins() -> None:
    from md_to_word.writer.docx_writer import _Writer, write_docx
    from md_to_word.writer._block_mixin import BlockMixin
    from md_to_word.writer._footnote_mixin import FootnoteMixin
    from md_to_word.writer._inline_mixin import InlineMixin
    from md_to_word.writer._section_mixin import SectionMixin
    from md_to_word.writer._style_mixin import StyleMixin
    from md_to_word.writer._table_figure_mixin import TableFigureMixin

    assert issubclass(
        _Writer,
        (BlockMixin, TableFigureMixin, InlineMixin, FootnoteMixin, SectionMixin, StyleMixin),
    )
    assert list(inspect.signature(_Writer).parameters) == [
        "document",
        "docx",
        "citations",
        "base_dir",
        "equation_number_placement",
        "equation_number_format",
        "appendix_equation_number_format",
        "no_row_split",
        "repeat_header",
        "table_space_after",
        "header_styles",
        "lang",
        "doc_lang",
        "section_roles",
    ]
    assert list(inspect.signature(write_docx).parameters)[:5] == [
        "model",
        "template",
        "output",
        "citations",
        "base_dir",
    ]


def test_writer_and_extractor_import_the_same_field_parser() -> None:
    from md_to_word.template import extractor
    from md_to_word.utils import ooxml_fields
    from md_to_word.writer import _section_mixin

    assert extractor.parse_word_fields is ooxml_fields.parse_word_fields
    assert _section_mixin.parse_word_fields is ooxml_fields.parse_word_fields


def test_writer_facade_keeps_legacy_symbols_and_page_check_seam(
    monkeypatch,
) -> None:
    from md_to_word.writer import docx_writer

    for name in (
        "_ALIGN", "_DECOR_CONTAINERS", "_LIST_STEP_TWIPS", "_LIST_HANGING_TWIPS",
        "_QUOTE_LEFT_TWIPS", "_W", "_W_FMT", "_bookmark_name", "_copy_prop",
        "_escape", "_field_head", "_fill_props", "_notes_nsdecls",
    ):
        assert hasattr(docx_writer, name), name

    monkeypatch.setattr(docx_writer, "_xml_has_page_field", lambda _blob: True)
    assert docx_writer._Writer._page_field_present(b"not-even-xml") is True
