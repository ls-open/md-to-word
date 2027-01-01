"""把正文灌进学校自己的模板，并在发布前完成结构验真。

体检、切点、OOXML 合并、文档设置与验真分别在同目录的 `base_*` 模块里；
本模块只编排一次原子注入：验不过就不写出目标文件。
"""

from __future__ import annotations

from pathlib import Path

from md_to_word.i18n import t
from md_to_word.template.base_common import BaseOutcome, BaseReport, BaseTemplateError
from md_to_word.template.base_inspect import dropped_head, inspect_base
from md_to_word.template.base_merge import inject_into_base
from md_to_word.template.base_settings import _compat_mode, verify_doc_level_settings
from md_to_word.template.base_verify import (
    _has_layout_markup,
    verify_cover_pages,
    verify_structure,
)
from md_to_word.template.core import join_reasons as _join
from md_to_word.visual_qa import word_pdf


def apply_base_template(
    base: Path, rendered: Path, cover_sections: int, out: Path,
    sentinels: str | list[str], lang: str = "zh", blind_review: bool = False,
    origin: Path | None = None,
    *,
    prechecked: BaseReport | None = None,
    prechecked_base_mode: str | None = None,
) -> BaseOutcome:
    """体检 → 注入 → 验真。任何一步不过都抛 BaseTemplateError，**不写出 out**。

    `origin` 是切点之前的原始底模。单节/多节按段落切时 `base` 是派生底模，它自己
    也可能带一张空白页；封面验真拿 `origin` 做空白页基准，避免「空白对空白」。
    `prechecked` / `prechecked_base_mode` 可复用调用方对同一份 `base` 已完成的
    体检结果与兼容模式，避免重复解压打开大型底模。
    """
    report = (
        BaseReport(list(prechecked.blocking), list(prechecked.notes))
        if prechecked is not None
        else inspect_base(base, cover_sections, lang)
    )
    if not report.ok:
        raise BaseTemplateError(_join(report.blocking, lang), report.notes)
    if blind_review:
        # 盲审会把批注（含内容）整件删掉，这时再说「封面会带批注气泡」是反的。
        comment_note = t("base.inspect.comments", lang)
        report.notes = [n for n in report.notes if n != comment_note]
    base_mode = (
        prechecked_base_mode if prechecked_base_mode is not None else _compat_mode(base)
    )
    body_mode = _compat_mode(rendered)
    if not base_mode or not body_mode:
        # 读不到 compatSetting 时不能当成“一致”：Word 会按它自己的旧规则排版，正文
        # 分页可能和单独导出不同。让它先转换，比静默放行诚实。
        raise BaseTemplateError(t(
            "base.compat_unknown", lang,
            base=base_mode or t("base.common.unset", lang),
            body=body_mode or t("base.common.unset", lang),
        ), report.notes)
    if base_mode != body_mode:
        # 兼容模式是文档级的，没法只给正文换：留底模的模式，正文分页会和单独导出不同；
        # 换成正文的模式，封面位置会变。两条都不能保证，就直接拒绝并给出一步可做的修法。
        raise BaseTemplateError(t(
            "base.compat_mismatch", lang, base=base_mode, body=body_mode), report.notes)
    head = dropped_head(base, cover_sections)
    if head:
        report.notes.append(t("base.note.retained", lang, head=head))

    staged = out.with_suffix(".base-staged.docx")
    try:
        inject_into_base(
            base,
            rendered,
            cover_sections,
            staged,
            lang=lang,
            normalize=not blind_review,
        )

        ok, why = verify_structure(base, staged, cover_sections, lang)
        if not ok:
            raise BaseTemplateError(t("base.verify.prefix", lang, why=why), report.notes)

        verify_doc_level_settings(rendered, staged, lang)

        # 版面验真只有在装了 Word 的机器上才做得了。做不了不等于不做——
        # 结构那一关已经保证封面一个字节没动，剩下的"排出来一样不一样"只能请人看。
        layout_verified = word_pdf.can_render_word_pdf()[0]
        layout_skip_reason = None if layout_verified else "unavailable"
        if layout_verified and (
            _has_layout_markup(base) or (origin is not None and _has_layout_markup(origin))
        ):
            # 批注气泡与修订标记会占版面：Word 排底模时会算进去，排产物时又可能不同，
            # 逐页比坐标只会误报「封面位置对不上」。结构那一关已经证明封面节点没动，
            # 这一层明确跳过，交给人工核对。
            report.notes.append(t("base.note.layout_skipped_markup", lang))
            layout_verified = False
            layout_skip_reason = "markup"
        if layout_verified:
            ok, why = verify_cover_pages(
                base, staged, sentinels, lang, cover_sections=cover_sections, origin=origin)
            if not ok:
                raise BaseTemplateError(why, report.notes)
        elif layout_skip_reason == "unavailable":
            report.notes.append(t("base.note.layout_skipped", lang))
        staged.replace(out)
    finally:
        staged.unlink(missing_ok=True)
    return BaseOutcome(
        cover_sections, layout_verified, report.notes, layout_skip_reason,
    )
