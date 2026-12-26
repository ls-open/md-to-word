"""底模注入兼容门面的结构约束与调用期依赖绑定。"""

from __future__ import annotations

from pathlib import Path

import pytest
from docx import Document

from md_to_word.template import base_inject
from md_to_word.template.base_inject import BaseReport, BaseTemplateError


def test_base_inject_keeps_its_original_symbol_surface() -> None:
    """内部拆分不改变兼容入口暴露的常量、类型与函数名称。"""
    expected = set("""
        W R R_EMBED R_ID R_LINK _R_ATTRS _HF_REF_TAGS _HEADER_CT _FOOTER_CT
        _NOTE_SHELL _EMPTY _TOL BaseTemplateError BaseOutcome BaseReport inspect_base
        _toc_section _TOC_STYLE _TOC_WORDS _DOT_LEADER _is_toc_paragraph
        _dangling_rels _drop_attached_template _is_body_paragraph _match_text
        _paragraph_hits toc_before_cut _paragraph_cut_plan paragraph_cut_section
        paragraph_cut section_outline section_count _rels_of inject_into_base
        _copy_meta_part dropped_head _cut_after_section _merge_styles
        _setting_on_off _effective_punctuation _effective_mirror _effective_even
        _east_asia_lang _compat_mode_element _flag check_doc_level_settings
        verify_doc_level_settings _merge_doc_level_settings _canon _rewrite_part
        _remap_refs _carry_rel _rehome_rels _copy_numbering _copy_notes _part
        _has_layout_markup verify_structure _front_signature _check_styles_preserved
        _check_numbering_preserved _check_theme_preserved _check_notes_resolvable
        _check_rels_resolvable _check_style_refs_resolvable _check_body_shape
        _part_bytes _kept_front_text verify_cover_pages _pdf_document _text_of
        _page_texts _first_page_with _pages _words BODY_COMPAT_MODE _compat_mode
        apply_base_template
    """.split())
    assert expected <= set(vars(base_inject))


def test_inspect_base_uses_current_facade_collaborators(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "base.docx"
    Document().save(path)
    monkeypatch.setattr(base_inject, "_dangling_rels", lambda candidate: [f"broken:{candidate.name}"])

    report = base_inject.inspect_base(path)

    assert not report.ok
    assert any("broken:base.docx" in reason for reason in report.blocking)


def test_verify_structure_uses_current_facade_checks(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "same.docx"
    Document().save(path)
    monkeypatch.setattr(base_inject, "_front_signature", lambda doc, keep: ([b"same"], None))
    monkeypatch.setattr(
        base_inject, "_check_styles_preserved",
        lambda base, result, lang: (False, "sentinel-style-check"),
    )

    ok, why = base_inject.verify_structure(path, path, 1)

    assert not ok
    assert why == "sentinel-style-check"


def test_verify_cover_pages_binds_patched_readers_at_call_time(tmp_path: Path, monkeypatch) -> None:
    calls: list[str] = []

    class FakeWordPdf:
        def can_render_word_pdf(self):
            calls.append("can")
            return True, ""

        def render_pdf_via_word(self, src: Path, pdf: Path):
            calls.append(f"render:{src.name}:{pdf.name}")
            return True, ""

    monkeypatch.setattr(base_inject, "word_pdf", FakeWordPdf())
    monkeypatch.setattr(base_inject, "_kept_front_text", lambda path, keep: "front")
    monkeypatch.setattr(
        base_inject, "_first_page_with",
        lambda pdf, needle: calls.append(f"first:{needle}:{pdf.name}") or 2,
    )
    monkeypatch.setattr(
        base_inject, "_pages",
        lambda pdf: calls.append(f"pages:{pdf.name}") or 1,
    )
    monkeypatch.setattr(
        base_inject, "_words",
        lambda pdf, page: calls.append(f"words:{pdf.name}:{page}")
        or [("1.000", "2.000", "正文")],
    )

    ok, why = base_inject.verify_cover_pages(
        tmp_path / "base.docx", tmp_path / "result.docx", "正文", cover_sections=1)

    assert ok, why
    assert calls == [
        "can",
        "render:base.docx:.base.pdf",
        "render:result.docx:.result.pdf",
        "first:正文:.result.pdf",
        "pages:.base.pdf",
        "words:.result.pdf:1",
        "words:.base.pdf:1",
    ]


def test_apply_base_template_keeps_staging_atomic_when_verifier_fails(
    tmp_path: Path, monkeypatch,
) -> None:
    base, rendered, out = (tmp_path / name for name in ("base.docx", "rendered.docx", "out.docx"))
    base.write_bytes(b"base")
    rendered.write_bytes(b"rendered")
    calls: list[Path] = []

    monkeypatch.setattr(base_inject, "inspect_base", lambda *args: BaseReport())
    monkeypatch.setattr(base_inject, "_compat_mode", lambda path: "15")
    monkeypatch.setattr(base_inject, "dropped_head", lambda *args: "")

    def fake_inject(base_arg, rendered_arg, cover_sections, staged, lang):
        calls.append(staged)
        staged.write_bytes(b"staged")

    monkeypatch.setattr(base_inject, "inject_into_base", fake_inject)
    monkeypatch.setattr(base_inject, "verify_structure", lambda *args: (False, "sentinel-structure"))

    with pytest.raises(BaseTemplateError, match="sentinel-structure"):
        base_inject.apply_base_template(base, rendered, 1, out, "正文")

    assert calls == [tmp_path / "out.base-staged.docx"]
    assert not calls[0].exists()
    assert not out.exists()
