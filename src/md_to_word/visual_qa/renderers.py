"""md_to_word.visual_qa.renderers — 选择本机可用的渲染器导出 PDF。

Word 是黄金标准：分页与交付对象一致。LibreOffice 是服务器/CI 上的日常验真通道：
域会展开，分页是它自己算的近似值。两者不是两条产品线，而是同一接口的两个实现。

选择只有一个参数：`auto` 就是「本机有什么用什么」。调用方拿到的不是
`(bool, reason)`，而是 `RenderReport`——分页口径必须跟着结果走，否则
「PDF 出来了」会被误读成「版面验过了」。

Windows 上的 Word 留了同一个位置：接上时新增一个 adapter，CLI 与手册都不用改。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from md_to_word.visual_qa import libreoffice_pdf, word_pdf

# 自动模式的顺序：能用 Word 就用 Word；没有才退到 LibreOffice。
# Word 目前只有 macOS 实现；Windows 接上时在这里加一个 adapter 分支即可，
# CLI 的 --renderer、手册与 JSON 契约都不需要改。
RENDERER_ORDER = ("word", "libreoffice")
RENDERER_CHOICES = ("auto", *RENDERER_ORDER, "none")

_REASONS = {
    "no-soffice": "renderer.libreoffice.no_soffice",
    "no-uno": "renderer.libreoffice.no_uno",
    "no-render-script": "renderer.libreoffice.no_script",
    "timeout": "renderer.libreoffice.timeout",
    "libreoffice-error": "renderer.libreoffice.error",
    "soffice-exited": "renderer.libreoffice.error",
    "connect-timeout": "renderer.libreoffice.timeout",
    "load-failed": "renderer.libreoffice.error",
    "export-failed": "renderer.libreoffice.error",
}


@dataclass(frozen=True)
class RenderReport:
    """一次渲染的结论：谁渲染的、能信到什么程度。"""

    renderer: str = ""
    pdf_path: Optional[Path] = None
    pagination: str = ""  # "word" | "approximate"
    reason: str = ""  # 跳过或失败的原因码

    @property
    def ok(self) -> bool:
        return self.pdf_path is not None


def can_render(renderer: str) -> tuple[bool, str]:
    """某个渲染器在当前环境是否可用。"""
    if renderer == "word":
        return word_pdf.can_render_word_pdf()
    if renderer == "libreoffice":
        return libreoffice_pdf.can_render_libreoffice_pdf()
    return False, "unknown-renderer"


def render_pdf(
    docx_path: Path | str,
    pdf_path: Optional[Path | str] = None,
    renderer: str = "auto",
) -> RenderReport:
    """按 `renderer` 渲染；auto 依次尝试，失败则退到下一个。"""
    if renderer == "none":
        return RenderReport(reason="renderer-disabled")

    names = RENDERER_ORDER if renderer == "auto" else (renderer,)
    reason = "unknown-renderer"
    for name in names:
        supported, why = can_render(name)
        if not supported:
            reason = why
            continue
        if name == "word":
            success, why = word_pdf.render_pdf_via_word(docx_path, pdf_path)
        else:
            success, why = libreoffice_pdf.render_pdf_via_libreoffice(docx_path, pdf_path)
        if success:
            target = Path(pdf_path) if pdf_path else Path(docx_path).with_suffix(".pdf")
            return RenderReport(
                renderer=name,
                pdf_path=target,
                pagination="word" if name == "word" else "approximate",
            )
        reason = why or "render-error"
    return RenderReport(reason=reason)


def explain_unavailable(reason: str, lang: str = "zh") -> str:
    """把原因码翻成一句能照着做的话。"""
    from md_to_word.i18n import t

    key = _REASONS.get(reason)
    if key:
        return t(key, lang)
    if reason == "renderer-disabled":
        return t("renderer.disabled", lang)
    # Word 的原因码沿用原有用语：不要为同一个原因维护两套句子。
    return word_pdf.explain_unavailable(reason, lang)
