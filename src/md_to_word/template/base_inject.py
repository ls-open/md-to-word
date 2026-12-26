"""md_to_word.template.base_inject — 把正文灌进学校自己的模板。

为什么要有这条：中文学位论文难的不是样式表，是**版式**——封面、原创性声明、双线章名页眉，
这些东西用 `format.txt` 表达不了，用「复制粘贴」又会被 Word 重定义同名样式搞乱。
这里改走另一条：**以学校模板为底模**，把生成的样式与正文注入进去，封面那几节原封不动。

代价是「别人的文件我们不敢保证」，所以整条路径的规矩是：**验不过就不产出文件**。
七条硬规矩都是实测踩出来的，改动前先看 tests/test_base_inject.py 里对应的用例。

本模块是稳定兼容入口：体检切分、OOXML 合并、文档设置、结构验真与 PDF 页面验真分别
落在同目录的 `base_*` 模块里；这里保留原有名称、签名与调用顺序，并在每次调用时绑定
当前模块级函数，使测试和调用方对入口、Word 渲染器及 PDF 读取函数的替换继续生效。
"""

from __future__ import annotations

from pathlib import Path

from md_to_word.i18n import t
from md_to_word.template.base_common import (
    R as R,
    R_EMBED as R_EMBED,
    R_ID as R_ID,
    R_LINK as R_LINK,
    W as W,
    BaseOutcome as BaseOutcome,
    BaseReport as BaseReport,
    BaseTemplateError as BaseTemplateError,
    _EMPTY as _EMPTY,
    _FOOTER_CT as _FOOTER_CT,
    _HEADER_CT as _HEADER_CT,
    _HF_REF_TAGS as _HF_REF_TAGS,
    _NOTE_SHELL as _NOTE_SHELL,
    _R_ATTRS as _R_ATTRS,
    _TOL as _TOL,
    _canon as _canon,
    _match_text as _match_text,
    _part as _part,
    _part_bytes as _part_bytes,
    _rels_of as _rels_of,
)
from md_to_word.template.base_inspect import (
    _DOT_LEADER as _DOT_LEADER,
    _TOC_STYLE as _TOC_STYLE,
    _TOC_WORDS as _TOC_WORDS,
    _dangling_rels as _dangling_rels,
    _inspect_base,
    _is_body_paragraph as _is_body_paragraph,
    _is_toc_paragraph as _is_toc_paragraph,
    _paragraph_cut_plan as _paragraph_cut_plan,
    _paragraph_hits as _paragraph_hits,
    _toc_section as _toc_section,
    dropped_head as dropped_head,
    paragraph_cut as paragraph_cut,
    paragraph_cut_section as paragraph_cut_section,
    section_count as section_count,
    section_outline as section_outline,
    toc_before_cut as toc_before_cut,
)
from md_to_word.template.base_merge import (
    _copy_meta_part as _copy_meta_part,
    _copy_numbering as _copy_numbering,
    _copy_notes as _copy_notes,
    _cut_after_section as _cut_after_section,
    _drop_attached_template as _drop_attached_template,
    _merge_styles as _merge_styles,
    _remap_refs as _remap_refs,
    _rehome_rels as _rehome_rels,
    _rewrite_part as _rewrite_part,
    _carry_rel as _carry_rel,
    inject_into_base as inject_into_base,
)
from md_to_word.template.base_pdf import (
    _first_page_with as _first_page_with,
    _page_texts as _page_texts,
    _pages as _pages,
    _pdf_document as _pdf_document,
    _text_of as _text_of,
    _words as _words,
)
from md_to_word.template.base_settings import (
    _compat_mode as _compat_mode,
    _compat_mode_element as _compat_mode_element,
    _east_asia_lang as _east_asia_lang,
    _effective_even as _effective_even,
    _effective_mirror as _effective_mirror,
    _effective_punctuation as _effective_punctuation,
    _flag as _flag,
    _merge_doc_level_settings as _merge_doc_level_settings,
    _setting_on_off as _setting_on_off,
    check_doc_level_settings as check_doc_level_settings,
    verify_doc_level_settings as verify_doc_level_settings,
)
from md_to_word.template.base_verify import (
    _LayoutDependencies,
    _StructureChecks,
    _check_body_shape as _check_body_shape,
    _check_notes_resolvable as _check_notes_resolvable,
    _check_numbering_preserved as _check_numbering_preserved,
    _check_rels_resolvable as _check_rels_resolvable,
    _check_style_refs_resolvable as _check_style_refs_resolvable,
    _check_styles_preserved as _check_styles_preserved,
    _check_theme_preserved as _check_theme_preserved,
    _front_signature as _front_signature,
    _has_layout_markup as _has_layout_markup,
    _kept_front_text as _kept_front_text,
    _verify_cover_pages_with_dependencies,
    _verify_structure_with_checks,
)
from md_to_word.template.core import _SECTPR_ORDER as _SECTPR_ORDER
from md_to_word.template.core import join_reasons as _join
from md_to_word.visual_qa import word_pdf


BODY_COMPAT_MODE = "15"


def inspect_base(
    path: Path, cover_sections: int | None = None, lang: str = "zh"
) -> BaseReport:
    """先体检再动手：改不了、验不了的文件，一开始就拒绝，不产出一个"大概能用"的。

    这里只拦**确定会出事**的特征。可疑但不致命的记进 notes，让人自己判断。
    `cover_sections` 给 None 时只做文件体检——按内容定位切点之前也得先知道这份
    文件读不读得了。
    """
    return _inspect_base(
        path, cover_sections, lang,
        toc_section=_toc_section,
        dangling_rels=_dangling_rels,
        part_bytes=_part_bytes,
        rels_of=_rels_of,
    )


def verify_structure(
    base: Path, result: Path, cover_sections: int, lang: str = "zh"
) -> tuple[bool, str]:
    """结构层面能确定的东西：前置件逐节点一致、原件的东西一样没少、没引入致命冲突。

    这条不依赖 Word，Windows 上也跑。它保证的是"我们没动封面"，**保证不了"Word 排出来
    的页一样"**——后者要真排版才知道，只能在装了 Word 的机器上补做。
    """
    return _verify_structure_with_checks(
        base, result, cover_sections, lang,
        _StructureChecks(
            front_signature=_front_signature,
            styles=_check_styles_preserved,
            numbering=_check_numbering_preserved,
            theme=_check_theme_preserved,
            notes=_check_notes_resolvable,
            rels=_check_rels_resolvable,
            style_refs=_check_style_refs_resolvable,
            body_shape=_check_body_shape,
        ),
    )


def verify_cover_pages(
    base: Path, result: Path, sentinels: str | list[str], lang: str = "zh",
    cover_sections: int = 1, origin: Path | None = None,
) -> tuple[bool, str]:
    """拿原件和产物逐词比坐标，比到我们的正文出现为止。

    比对基准**不能**是「把前置件单独切出来」——实测切出来的那份会多出一页：前置件最后
    一节的长相取决于后面接什么，它不是自足的。所以直接用原件做基准，用正文首句定位
    前置件占了几页，再把这几页逐词比一遍。

    哨兵不能是"看起来像正文"就算数，得先证明它**不在前置件里**：很多学校模板的前置件
    放了一份示例目录，里面就有「第一章 绪论」，而论文稿第一段往往正是这几个字。撞上了，
    定位到的就不是正文起点——轻则少比几页，重则把正确的切点判成错的。所以候选给一串，
    先用原件自己的渲染结果把在前置件里出现过的剔掉。
    """
    return _verify_cover_pages_with_dependencies(
        base, result, sentinels, lang, cover_sections, origin,
        _LayoutDependencies(
            word_pdf=word_pdf,
            kept_front_text=_kept_front_text,
            first_page_with=_first_page_with,
            pages=_pages,
            words=_words,
            tolerance=_TOL,
        ),
    )


def apply_base_template(
    base: Path, rendered: Path, cover_sections: int, out: Path,
    sentinels: str | list[str], lang: str = "zh", blind_review: bool = False,
    origin: Path | None = None,
) -> BaseOutcome:
    """体检 → 注入 → 验真。任何一步不过都抛 BaseTemplateError，**不写出 out**。

    `origin` 是切点之前的原始底模。单节/多节按段落切时 `base` 是派生底模，它自己
    也可能带一张空白页；封面验真拿 `origin` 做空白页基准，避免「空白对空白」。
    """
    report = inspect_base(base, cover_sections, lang)
    if not report.ok:
        raise BaseTemplateError(_join(report.blocking, lang), report.notes)
    if blind_review:
        # 盲审会把批注（含内容）整件删掉，这时再说「封面会带批注气泡」是反的。
        comment_note = t("base.inspect.comments", lang)
        report.notes = [n for n in report.notes if n != comment_note]
    base_mode, body_mode = _compat_mode(base), _compat_mode(rendered)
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
        inject_into_base(base, rendered, cover_sections, staged, lang=lang)

        ok, why = verify_structure(base, staged, cover_sections, lang)
        if not ok:
            raise BaseTemplateError(t("base.verify.prefix", lang, why=why), report.notes)

        verify_doc_level_settings(rendered, staged, lang)

        # 版面验真只有在装了 Word 的机器上才做得了。做不了不等于不做——
        # 结构那一关已经保证封面一个字节没动，剩下的"排出来一样不一样"只能请人看。
        layout_verified = word_pdf.can_render_word_pdf()[0]
        skipped_for_markup = False
        if layout_verified and (
            _has_layout_markup(base) or (origin is not None and _has_layout_markup(origin))
        ):
            # 批注气泡与修订标记会占版面：Word 排底模时会算进去，排产物时又可能不同，
            # 逐页比坐标只会误报「封面位置对不上」。结构那一关已经证明封面节点没动，
            # 这一层明确跳过，交给人工核对。
            report.notes.append(t("base.note.layout_skipped_markup", lang))
            layout_verified = False
            skipped_for_markup = True
        if layout_verified:
            ok, why = verify_cover_pages(
                base, staged, sentinels, lang, cover_sections=cover_sections, origin=origin)
            if not ok:
                raise BaseTemplateError(why, report.notes)
        elif not skipped_for_markup:
            report.notes.append(t("base.note.layout_skipped", lang))
        staged.replace(out)
    finally:
        staged.unlink(missing_ok=True)
    return BaseOutcome(cover_sections, layout_verified, report.notes)
