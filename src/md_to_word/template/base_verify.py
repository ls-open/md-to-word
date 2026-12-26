"""底模注入后的结构验真与 Word 版面验真。

结构验真跨平台执行，证明前置件逐节点未改、原件的内容与关系没有丢失、产物包完整；
版面验真只在可用 Word 渲染时执行，用原件 PDF 与产物 PDF 的逐词坐标确认分页一致。
"""

from __future__ import annotations

import re
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lxml import etree

from md_to_word.i18n import t
from md_to_word.utils.xml import parse_xml
from md_to_word.template.base_common import (
    W,
    _R_ATTRS,
    _TOL,
    _canon,
    _match_text,
    _part_bytes,
)
from md_to_word.template.base_pdf import (
    _first_page_with,
    _pages,
    _words,
)
from md_to_word.visual_qa import word_pdf


# ── 验收一：封面一个字节都不许动（跨平台，永远跑） ──────────────────────


def _has_layout_markup(path: Path) -> bool:
    """底模是否带批注或修订标记——它们会改变 Word 的排版占位。"""
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            document = z.read("word/document.xml")
    except (OSError, KeyError, zipfile.BadZipFile):
        return False
    return (
        "word/comments.xml" in names
        or b"<w:ins " in document
        or b"<w:del " in document
    )


def _front_signature(doc, cover_sections: int) -> tuple[list[bytes], bytes | None]:
    """前置件的签名：(除最后一节分节符以外的全部节点, 最后一节的分节属性)。

    最后一节的分节符位置会变：原件里它在 body 末尾，产物里它在段落里——位置不同但内容
    必须一样，所以单独取出来比。
    """
    nodes, seen = [], 0
    for child in doc.element.body:
        inner = child.find(".//" + W + "sectPr")
        if inner is not None:
            seen += 1
            if seen == cover_sections:
                return nodes, _canon(inner)
            nodes.append(_canon(child))
        elif child.tag == W + "sectPr":
            if seen + 1 == cover_sections:
                return nodes, _canon(child)
            break
        else:
            nodes.append(_canon(child))
    return nodes, None


def _check_styles_preserved(base_doc, result_doc, lang: str = "zh") -> tuple[bool, str]:
    """原件每一条样式都得原样还在；另外不能有重名、每种类型只能有一个默认。"""
    result_styles = result_doc.styles.element.findall(W + "style")
    by_id = {s.get(W + "styleId"): s for s in result_styles}
    for st in base_doc.styles.element.findall(W + "style"):
        sid = st.get(W + "styleId")
        got = by_id.get(sid)
        if got is None:
            return False, t("base.verify.style_missing", lang, style=sid)
        if _canon(st) != _canon(got):
            return False, t("base.verify.style_changed", lang, style=sid)
    names, defaults = set(), set()
    for st in result_styles:
        name = st.find(W + "name")
        if name is not None:
            key = name.get(W + "val").lower()
            if key in names:
                return False, t("base.verify.style_duplicate_name", lang,
                                name=name.get(W + "val"))
            names.add(key)
        if st.get(W + "default") == "1":
            kind = st.get(W + "type")
            if kind in defaults:
                return False, t("base.verify.style_duplicate_default", lang, kind=kind)
            defaults.add(kind)
    return True, ""


def _check_numbering_preserved(base: Path, result: Path, lang: str = "zh") -> tuple[bool, str]:
    b, r = _part_bytes(base, "numbering.xml"), _part_bytes(result, "numbering.xml")
    if b is None:
        return True, ""
    if r is None:
        return False, t("base.verify.numbering_missing", lang)
    src, dst = parse_xml(b), parse_xml(r)
    have = {n.get(W + "abstractNumId") for n in dst.iter(W + "abstractNum")}
    for n in src.iter(W + "abstractNum"):
        if n.get(W + "abstractNumId") not in have:
            return False, t("base.verify.numbering_def_missing", lang,
                            id=n.get(W + "abstractNumId"))
    return True, ""


def _check_theme_preserved(base: Path, result: Path, lang: str = "zh") -> tuple[bool, str]:
    """主题部件必须一个字节都没变。

    主题决定字体表与默认配色，改了它，封面上任何没显式指定字体的字都会跟着变——而这种
    变化在结构比对里看不出来（前置件的段落 XML 一模一样）。文档里一直写着"主题也验过"，
    以前其实没验。

    只比部件，不比目录项：有的模板带一个零字节的 `word/theme/` 目录条目，python-docx
    存盘时不写它，照字面比会把没动过主题的产物判成"主题被改动"（实测的一份模板就是）。
    """
    def themes(path: Path) -> dict[str, bytes]:
        with zipfile.ZipFile(path) as z:
            return {
                n: z.read(n) for n in z.namelist()
                if n.startswith("word/theme/") and not n.endswith("/")
            }

    before, after = themes(base), themes(result)
    if before != after:
        return False, t("base.verify.theme_changed", lang)
    return True, ""


def _check_notes_resolvable(result: Path, lang: str = "zh") -> tuple[bool, str]:
    """脚注/尾注引用指向不存在的 id，Word 直接判文件损坏——这条得挡住。"""
    try:
        document = parse_xml(_part_bytes(result, "document.xml") or b"")
    except etree.XMLSyntaxError:
        return False, t("base.verify.document_unparsable", lang)
    for ref_tag, part, note_tag in (
        ("footnoteReference", "footnotes.xml", "footnote"),
        ("endnoteReference", "endnotes.xml", "endnote"),
    ):
        used = {n.get(W + "id") for n in document.iter(W + ref_tag)}
        if not used:
            continue
        blob = _part_bytes(result, part)
        if blob is None:
            return False, t("base.verify.notes_part_missing", lang, ref=ref_tag, part=part)
        defined = {n.get(W + "id") for n in parse_xml(blob).iter(W + note_tag)}
        missing = used - defined
        if missing:
            return False, t("base.verify.footnote_missing", lang, ids=sorted(missing)[:3])
    return True, ""


def _check_rels_resolvable(result: Path, lang: str = "zh") -> tuple[bool, str]:
    """每个 `r:id` / `r:embed` / `r:link` 都必须在同一部件的 .rels 里找得到，且类型对得上。

    关系是**包**级的：正文搬了家，`rId8` 就不再是原来那个东西。这条不查，装了 Word 的机器
    会拒绝打开产物，没装 Word 的机器却一路放行、以成功状态交出去——最坏的那一种失败。
    """
    from docx.opc.constants import RELATIONSHIP_TYPE as RT

    expect = {"hyperlink": RT.HYPERLINK, "blip": RT.IMAGE, "imagedata": RT.IMAGE}
    pkg_ns = "{http://schemas.openxmlformats.org/package/2006/relationships}"
    with zipfile.ZipFile(result) as z:
        members = set(z.namelist())
        for member in sorted(members):
            if not member.startswith("word/") or not member.endswith(".xml"):
                continue
            head, _, tail = member.rpartition("/")
            rels_member = f"{head}/_rels/{tail}.rels"
            rels = {}
            if rels_member in members:
                for rel in parse_xml(z.read(rels_member)).iter(f"{pkg_ns}Relationship"):
                    rels[rel.get("Id")] = rel.get("Type", "")
            root = parse_xml(z.read(member))
            for el in root.iter():
                for attr in _R_ATTRS:
                    rid = el.get(attr)
                    if not rid:
                        continue
                    local = etree.QName(el).localname
                    if rid not in rels:
                        return False, t("base.verify.rel_missing", lang,
                                        member=member, tag=local, rid=rid)
                    want = expect.get(local)
                    if want and not rels[rid].endswith("/" + want.split("/")[-1]):
                        return False, t(
                            "base.verify.rel_wrong_type", lang,
                            member=member, tag=local, rid=rid,
                        )
    return True, ""


def _check_style_refs_resolvable(result: Path, lang: str = "zh") -> tuple[bool, str]:
    """正文和页眉页脚引用的每条样式都得在 styles.xml 里找得到。

    改名的意义就在这儿：样式 ID 改成了 `mdw-` 前缀，正文里的引用也要跟着改。漏一处，
    Word 会悄悄退回普通段落——字体、字号、行距全丢，而包是完整的、打不开才怪。
    """
    with zipfile.ZipFile(result) as z:
        styles = parse_xml(z.read("word/styles.xml"))
        have = {s.get(W + "styleId") for s in styles.findall(W + "style")}
        for member in z.namelist():
            if not re.match(r"word/(document|header[^/]*|footer[^/]*|footnotes|endnotes)\.xml$", member):
                continue
            root = parse_xml(z.read(member))
            for tag in ("pStyle", "rStyle", "tblStyle"):
                for node in root.iter(W + tag):
                    val = node.get(W + "val")
                    if val and val not in have:
                        return False, t("base.verify.style_ref_missing", lang,
                                        member=member, style=val)
    return True, ""


def _check_body_shape(result: Path, lang: str = "zh") -> tuple[bool, str]:
    body = parse_xml(_part_bytes(result, "document.xml") or b"").find(W + "body")
    if body is None:
        return False, t("base.verify.no_body", lang)
    if body[-1].tag != W + "sectPr":
        return False, t("base.verify.last_not_sectpr", lang)
    if sum(1 for c in body if c.tag == W + "sectPr") > 1:
        return False, t("base.verify.multiple_body_sectpr", lang)
    return True, ""


@dataclass(frozen=True)
class _StructureChecks:
    """结构验真的步骤集合；兼容门面每次调用时绑定当前模块级函数。"""

    front_signature: Callable[..., Any]
    styles: Callable[..., Any]
    numbering: Callable[..., Any]
    theme: Callable[..., Any]
    notes: Callable[..., Any]
    rels: Callable[..., Any]
    style_refs: Callable[..., Any]
    body_shape: Callable[..., Any]


def _verify_structure_with_checks(
    base: Path, result: Path, cover_sections: int, lang: str, checks: _StructureChecks,
) -> tuple[bool, str]:
    from docx import Document

    try:
        base_doc, result_doc = Document(str(base)), Document(str(result))
        base_nodes, base_sect = checks.front_signature(base_doc, cover_sections)
        result_nodes, result_sect = checks.front_signature(result_doc, cover_sections)
    except Exception as exc:  # noqa: BLE001 - 打不开就是打不开，不必细分
        return False, t("base.verify.unreadable", lang, err=exc)

    if len(base_nodes) != len(result_nodes):
        return False, t("base.verify.node_count", lang,
                        want=len(base_nodes), got=len(result_nodes))
    for i, (a, b) in enumerate(zip(base_nodes, result_nodes), 1):
        if a != b:
            return False, t("base.verify.node_changed", lang, index=i)
    if base_sect is not None and base_sect != result_sect:
        return False, t("base.verify.last_sectpr", lang)

    ok, why = checks.styles(base_doc, result_doc, lang)
    if not ok:
        return False, why
    ok, why = checks.numbering(base, result, lang)
    if not ok:
        return False, why
    ok, why = checks.theme(base, result, lang)
    if not ok:
        return False, why
    ok, why = checks.notes(result, lang)
    if not ok:
        return False, why
    ok, why = checks.rels(result, lang)
    if not ok:
        return False, why
    ok, why = checks.style_refs(result, lang)
    if not ok:
        return False, why
    ok, why = checks.body_shape(result, lang)
    if not ok:
        return False, why
    return True, ""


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


# ── 验收二：版面得和原件一样（要有 Word，macOS） ────────────────────────


def _kept_front_text(base: Path, cover_sections: int) -> str:
    """底模前 N 节的正文文字（用于判断一个哨兵是不是也在前置件里）。"""
    with zipfile.ZipFile(base) as z:
        root = parse_xml(z.read("word/document.xml"))
    body = root.find(W + "body")
    if body is None:
        return ""
    chunks: list[str] = []
    seen = 0
    for child in body:
        chunks.append("".join(t.text or "" for t in child.iter(W + "t")))
        if child.tag == W + "sectPr" or child.find(".//" + W + "sectPr") is not None:
            seen += 1
            if seen >= cover_sections:
                break
    return _match_text("".join(chunks))


@dataclass(frozen=True)
class _LayoutDependencies:
    """版面验真用到的渲染器与读取函数；兼容门面每次调用时绑定当前对象。"""

    word_pdf: Any
    kept_front_text: Callable[..., Any]
    first_page_with: Callable[..., Any]
    pages: Callable[..., Any]
    words: Callable[..., Any]
    tolerance: float


def _verify_cover_pages_with_dependencies(
    base: Path, result: Path, sentinels: str | list[str], lang: str,
    cover_sections: int, origin: Path | None, deps: _LayoutDependencies,
) -> tuple[bool, str]:
    render_pdf_via_word = deps.word_pdf.render_pdf_via_word

    ok, why = deps.word_pdf.can_render_word_pdf()
    if not ok:
        return False, t("base.layout.need_word", lang, why=why)

    work = result.parent
    base_pdf, out_pdf = work / ".base.pdf", work / ".result.pdf"
    origin_pdf = work / ".origin.pdf" if origin is not None and origin.resolve() != base.resolve() else None
    try:
        renders = [(base, base_pdf), (result, out_pdf)]
        if origin_pdf is not None:
            renders.append((origin, origin_pdf))
        for src, pdf in renders:
            rendered, reason = render_pdf_via_word(src, pdf)
            if not rendered:
                return False, t("base.layout.word_failed", lang, name=src.name, reason=reason)

        candidates = [sentinels] if isinstance(sentinels, str) else list(sentinels)
        candidates = [c for c in candidates if c]
        # 只拿**保留的那几节**做「前置件里有没有这句话」的过滤。拿整份底模比的话，
        # 底模旧正文/旧目录里的章名会把我们的正文哨兵全部剔掉，最后把稿件自己的目录页
        # 当成前置件去比，报「第 3 页位置对不上」。
        front_text = deps.kept_front_text(base, cover_sections)
        usable = [c for c in candidates if c not in front_text]
        if not usable:
            return False, t("base.layout.anchors_in_front", lang)
        start = None
        for cand in usable:
            start = deps.first_page_with(out_pdf, cand)
            if start is not None:
                break
        if start is None:
            return False, t("base.layout.anchor_missing", lang, text=usable[0])
        cover_pages = start - 1
        if cover_pages < 1:
            return False, t("base.layout.zero_pages", lang)
        base_pages = deps.pages(base_pdf)
        if cover_pages > base_pages:
            return False, t("base.layout.extra_page", lang, page=base_pages + 1)

        origin_pages = deps.pages(origin_pdf) if origin_pdf is not None else 0
        for page in range(1, cover_pages + 1):
            got = deps.words(out_pdf, page)
            if origin_pdf is not None:
                # 派生底模自己可能也因为分节符多出一张空白页，拿它当基准会把空白页
                # 对空白页混过去。原始底模同一页有字、产物却是空白，就是多插了一页。
                if page > origin_pages:
                    return False, t("base.layout.extra_page", lang, page=page)
                if not got and deps.words(origin_pdf, page):
                    return False, t("base.layout.extra_blank", lang, page=page)
            want = deps.words(base_pdf, page)
            if len(want) != len(got):
                return False, t("base.layout.page_words", lang,
                                page=page, want=len(want), got=len(got))
            for (x, y, word), (x2, y2, word2) in zip(want, got):
                if word != word2 or abs(float(x) - float(x2)) > deps.tolerance \
                        or abs(float(y) - float(y2)) > deps.tolerance:
                    return False, t("base.layout.page_position", lang, page=page, word=word)
        return True, ""
    finally:
        for pdf in (base_pdf, out_pdf):
            pdf.unlink(missing_ok=True)
        if origin_pdf is not None:
            origin_pdf.unlink(missing_ok=True)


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
