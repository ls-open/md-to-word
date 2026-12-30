"""底模注入的验真与原子发布边界。"""

from __future__ import annotations

from pathlib import Path

import pytest

from md_to_word.template import base_inject, base_verify
from md_to_word.template.base_common import BaseReport, BaseTemplateError


def test_verify_cover_pages_binds_patched_readers_at_call_time(tmp_path: Path, monkeypatch) -> None:
    calls: list[str] = []

    class FakeWordPdf:
        def can_render_word_pdf(self):
            calls.append("can")
            return True, ""

        def render_pdf_via_word(self, src: Path, pdf: Path):
            calls.append(f"render:{src.name}:{pdf.name}")
            return True, ""

    monkeypatch.setattr(base_verify, "word_pdf", FakeWordPdf())
    monkeypatch.setattr(base_verify, "_kept_front_text", lambda path, keep: "front")
    monkeypatch.setattr(
        base_verify, "_first_page_with",
        lambda pdf, needle: calls.append(f"first:{needle}:{pdf.name}") or 2,
    )
    monkeypatch.setattr(
        base_verify, "_pages",
        lambda pdf: calls.append(f"pages:{pdf.name}") or 1,
    )
    monkeypatch.setattr(
        base_verify, "_words",
        lambda pdf, page: calls.append(f"words:{pdf.name}:{page}")
        or [("1.000", "2.000", "正文")],
    )

    ok, why = base_verify.verify_cover_pages(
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

    def fake_inject(base_arg, rendered_arg, cover_sections, staged, lang, *, normalize=True):
        calls.append(staged)
        staged.write_bytes(b"staged")

    monkeypatch.setattr(base_inject, "inject_into_base", fake_inject)
    monkeypatch.setattr(base_inject, "verify_structure", lambda *args: (False, "sentinel-structure"))

    with pytest.raises(BaseTemplateError, match="sentinel-structure"):
        base_inject.apply_base_template(base, rendered, 1, out, "正文")

    assert calls == [tmp_path / "out.base-staged.docx"]
    assert not calls[0].exists()
    assert not out.exists()
