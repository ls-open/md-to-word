"""底模注入前后的文档级设置核对与合并。

镜像页边距、标点压缩、奇偶页页眉与 Word 兼容模式都只有一份，既影响前置件也影响正文。
这里统一计算它们的有效值，并拒绝任何无法只作用于正文的差异。
"""

from __future__ import annotations

import zipfile
from pathlib import Path

from lxml import etree

from md_to_word.i18n import t
from md_to_word.utils.xml import parse_xml
from md_to_word.template.base_common import W, BaseTemplateError

BODY_COMPAT_MODE = "15"


def _setting_on_off(el) -> bool:
    """ST_OnOff：元素在且没有 val，或 val 不是 0/false/off，才算开。"""
    if el is None:
        return False
    val = el.get(W + "val")
    return val is None or val.strip().lower() not in ("0", "false", "off")


def _effective_punctuation(settings) -> str:
    el = settings.find(W + "characterSpacingControl")
    return (el.get(W + "val") if el is not None else None) or "doNotCompress"


def _effective_mirror(settings) -> bool:
    return _setting_on_off(settings.find(W + "mirrorMargins"))


def _effective_even(settings) -> bool:
    return _setting_on_off(settings.find(W + "evenAndOddHeaders"))


def _east_asia_lang(styles) -> str | None:
    node = styles.find(f"{W}docDefaults/{W}rPrDefault/{W}rPr/{W}lang")
    return None if node is None else node.get(W + "eastAsia")


def _compat_mode_element(settings) -> str:
    for el in settings.iter(W + "compatSetting"):
        if el.get(W + "name") == "compatibilityMode":
            return el.get(W + "val") or ""
    return ""


def _flag(value: bool, lang: str) -> str:
    return t("base.common.on" if value else "base.common.off", lang)


def _compat_mode(path: Path) -> str:
    """settings.xml 里的 Word 兼容模式（compatSetting compatibilityMode）；读不到返回空串。"""
    try:
        with zipfile.ZipFile(path) as z:
            root = parse_xml(z.read("word/settings.xml"))
    except (OSError, KeyError, zipfile.BadZipFile, etree.XMLSyntaxError):
        return ""
    return _compat_mode_element(root)


def check_doc_level_settings(src, dst, lang: str = "zh") -> None:
    """文档级设置必须一致；不一致时拒绝，不替用户改封面。

    镜像、标点压缩、奇偶页页眉都只有一份，改任何一个都会同时改前置件或正文。两条路
    都能走通的说法（“以格式为准”“以底模为准”）都只是把代价藏起来：改封面、或让正文
    分页与单独导出不同。这里选第三条：两边不一致就明确拒绝，让人自己决定改哪一边。
    """
    src_s, dst_s = src.settings.element, dst.settings.element
    src_mode, dst_mode = _compat_mode_element(src_s), _compat_mode_element(dst_s)
    if not src_mode or not dst_mode:
        raise BaseTemplateError(t(
            "base.compat_unknown", lang,
            base=dst_mode or t("base.common.unset", lang),
            body=src_mode or t("base.common.unset", lang),
        ))
    if src_mode != dst_mode:
        raise BaseTemplateError(t(
            "base.compat_mismatch", lang, base=dst_mode, body=src_mode))
    checks = (
        ("base.settings.label.punctuation", "base.settings.punctuation_mismatch",
         _effective_punctuation(src_s), _effective_punctuation(dst_s), False),
        ("base.settings.label.mirror", "base.settings.mirror_mismatch",
         _effective_mirror(src_s), _effective_mirror(dst_s), True),
        ("base.settings.label.even", "base.settings.even_mismatch",
         _effective_even(src_s), _effective_even(dst_s), True),
    )
    for label_key, message_key, want, got, is_flag in checks:
        if want == got:
            continue
        raise BaseTemplateError(t(
            message_key, lang,
            format=_flag(want, lang) if is_flag else want,
            base=_flag(got, lang) if is_flag else got,
            label=t(label_key, lang),
        ))


def verify_doc_level_settings(rendered: Path, injected: Path, lang: str = "zh") -> None:
    """灌完之后，两边约定好的文档级设置还在不在。

    这些项不属于任何一条样式，丢了不会在 Word 里报错，只会安静地不起作用：校对语言
    退回底模的值（中文满篇红波浪线），标点压缩退回底模的值（全角标点不再压缩），
    镜像或奇偶页开关被中途改掉则会改变分页。所以在「验不过就不产出」这一关也要看。
    """

    def read(path: Path, member: str):
        with zipfile.ZipFile(path) as z:
            return parse_xml(z.read(member))

    want_styles = read(rendered, "word/styles.xml")
    got_styles = read(injected, "word/styles.xml")
    want_lang = _east_asia_lang(want_styles)
    got_lang = _east_asia_lang(got_styles)
    if want_lang and got_lang != want_lang:
        raise BaseTemplateError(t(
            "base.settings.proofing", lang, want=want_lang,
            got=got_lang or t("base.common.unset", lang),
        ))

    want_s = read(rendered, "word/settings.xml")
    got_s = read(injected, "word/settings.xml")
    checks = (
        ("base.settings.label.punctuation",
         _effective_punctuation(want_s), _effective_punctuation(got_s), False),
        ("base.settings.label.mirror",
         _effective_mirror(want_s), _effective_mirror(got_s), True),
        ("base.settings.label.even",
         _effective_even(want_s), _effective_even(got_s), True),
    )
    for label_key, want, got, is_flag in checks:
        if want == got:
            continue
        raise BaseTemplateError(t(
            "base.settings.option", lang, label=t(label_key, lang),
            want=_flag(want, lang) if is_flag else want,
            got=_flag(got, lang) if is_flag else got,
        ))


def _merge_doc_level_settings(src, dst, qn) -> None:
    """只搬校对语言；其余文档级设置已在 `check_doc_level_settings` 里要求一致。

    校对语言只影响拼写检查，不改变版心或断行，所以可以覆盖底模的 `eastAsia` 槽；
    西文槽与默认字体字号保持底模，避免把封面的默认字体一起换掉。
    """
    east_asia = _east_asia_lang(src.styles.element)
    if not east_asia:
        return

    root = dst.styles.element
    defaults = root.find(qn("w:docDefaults"))
    if defaults is None:
        defaults = etree.Element(qn("w:docDefaults"))
        root.insert(0, defaults)
    rpr_default = defaults.find(qn("w:rPrDefault"))
    if rpr_default is None:
        rpr_default = etree.Element(qn("w:rPrDefault"))
        defaults.insert(0, rpr_default)
    rpr = rpr_default.find(qn("w:rPr"))
    if rpr is None:
        rpr = etree.SubElement(rpr_default, qn("w:rPr"))
    lang_el = rpr.find(qn("w:lang"))
    if lang_el is None:
        lang_el = etree.SubElement(rpr, qn("w:lang"))
    lang_el.set(qn("w:eastAsia"), east_asia)
