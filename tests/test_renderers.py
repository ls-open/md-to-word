"""渲染器选择：Word 优先、LibreOffice 兜底，能力差异跟着结果走。"""

from __future__ import annotations

from pathlib import Path

import pytest

from md_to_word.visual_qa import libreoffice_pdf, renderers, word_pdf


def test_auto_prefers_word(monkeypatch, tmp_path: Path) -> None:
    calls: list[str] = []

    monkeypatch.setattr(word_pdf, "can_render_word_pdf", lambda: (True, "ok"))
    monkeypatch.setattr(
        word_pdf, "render_pdf_via_word",
        lambda _src, _dst: (calls.append("word") or True, None),
    )
    monkeypatch.setattr(libreoffice_pdf, "can_render_libreoffice_pdf", lambda: (True, "ok"))
    monkeypatch.setattr(
        libreoffice_pdf, "render_pdf_via_libreoffice",
        lambda _src, _dst: (calls.append("lo") or True, None),
    )

    docx = tmp_path / "a.docx"
    docx.write_bytes(b"x")
    report = renderers.render_pdf(docx, tmp_path / "a.pdf")

    assert report.ok and report.renderer == "word"
    assert calls == ["word"], "Word 可用时不应再去碰 LibreOffice"
    assert report.pagination == "word"


def test_auto_falls_back_to_libreoffice(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(word_pdf, "can_render_word_pdf", lambda: (False, "not-darwin"))
    monkeypatch.setattr(libreoffice_pdf, "can_render_libreoffice_pdf", lambda: (True, "ok"))
    monkeypatch.setattr(
        libreoffice_pdf, "render_pdf_via_libreoffice", lambda _src, _dst: (True, None)
    )

    docx = tmp_path / "a.docx"
    docx.write_bytes(b"x")
    report = renderers.render_pdf(docx, tmp_path / "a.pdf")

    assert report.ok and report.renderer == "libreoffice"
    assert report.pagination == "approximate"


def test_none_skips_without_probing(monkeypatch) -> None:
    def explode(name: str):
        raise AssertionError(f"renderer=none 不应探测 {name}")

    monkeypatch.setattr(renderers, "can_render", explode)
    report = renderers.render_pdf("x.docx", "x.pdf", renderer="none")
    assert not report.ok and report.reason == "renderer-disabled"


def test_last_unavailable_reason_is_kept(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(word_pdf, "can_render_word_pdf", lambda: (False, "not-darwin"))
    monkeypatch.setattr(libreoffice_pdf, "can_render_libreoffice_pdf", lambda: (False, "no-soffice"))

    report = renderers.render_pdf(tmp_path / "a.docx", tmp_path / "a.pdf")
    assert not report.ok and report.reason == "no-soffice"


def test_explicit_renderer_does_not_fall_back(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(word_pdf, "can_render_word_pdf", lambda: (False, "not-darwin"))
    monkeypatch.setattr(libreoffice_pdf, "can_render_libreoffice_pdf", lambda: (True, "ok"))

    report = renderers.render_pdf(tmp_path / "a.docx", tmp_path / "a.pdf", renderer="word")
    assert not report.ok and report.reason == "not-darwin"


def test_explain_unavailable_covers_both_engines() -> None:
    assert "Word" in renderers.explain_unavailable("no-word", "zh")
    assert "LibreOffice" in renderers.explain_unavailable("no-soffice", "zh")
    assert "LibreOffice" in renderers.explain_unavailable("no-uno", "en")


@pytest.mark.skipif(
    not libreoffice_pdf.can_render_libreoffice_pdf()[0],
    reason="需要 LibreOffice 与 python3-uno",
)
def test_libreoffice_renders_and_updates_the_toc(tmp_path: Path) -> None:
    """服务器上的日常验真通道：目录必须真的带页码，不是占位文字。"""
    import pypdfium2 as pdfium

    docx = (
        Path(__file__).resolve().parents[1]
        / "demo/01_chinese_thesis/thesis_sample.docx"
    )
    pdf = tmp_path / "out.pdf"
    report = renderers.render_pdf(docx, pdf, renderer="libreoffice")

    assert report.ok, report.reason
    assert report.renderer == "libreoffice"
    assert pdf.is_file() and pdf.stat().st_size > 10_000

    document = pdfium.PdfDocument(str(pdf))
    assert len(document) >= 8
    toc = document[1].get_textpage().get_text_range()
    assert "第一章" in toc
    assert "目录会自动生成" not in toc
