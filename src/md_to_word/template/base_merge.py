"""把生成的稿件 OOXML 合并进学校底模。

这一层只处理包与节点搬运：样式改名、编号与脚注重映射、页眉页脚部件重建、包内关系
重挂与 ZIP 元数据稳定化。所有前置件保留与拒绝条件由体检、设置核对和后续验真共同守住。
"""

from __future__ import annotations

import copy
import re
from io import BytesIO
from pathlib import Path

from lxml import etree

from md_to_word.i18n import t
from md_to_word.utils.xml import parse_xml
from md_to_word.template.base_common import (
    R_ID,
    W,
    BaseTemplateError,
    _EMPTY,
    _FOOTER_CT,
    _HEADER_CT,
    _HF_REF_TAGS,
    _NOTE_SHELL,
    _R_ATTRS,
    _canon,
    _part,
)
from md_to_word.template.base_settings import (
    _merge_doc_level_settings,
    check_doc_level_settings,
)
from md_to_word.template.core import _SECTPR_ORDER


def _set_part_xml(part, root) -> None:
    """XmlPart 认 _element，普通 Part 认 _blob——NumberingPart 是前者，写 _blob 会悄悄丢。"""
    if hasattr(part, "_element"):
        part._element = root
    else:
        part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _drop_attached_template(doc, set_part_xml) -> str | None:
    r"""摘掉底模挂着的 .dot 模板，返回它原来的路径。

    学校那份 docx 常挂着作者机器上的模板（如 `file:///D:/templates/school_thesis.dot`）。
    到了别人的机器上这个文件根本不存在，Word 打开时会问「此文档包含可能引用其他文件的域，
    是否更新」——点「是」，它去加载那个不存在的模板，加载失败，域就没更新成；目录页码于是
    停在 1，得手动再按一次 F9 才对。

    它属于对方的写作环境，不属于交付物：样式已经在 styles.xml 里，摘掉不影响排版。

    不单独提示：用户对此做不了任何事——摘掉总是对的，而且封面与版面各有验真兜着。
    报一句他没法处理的话，只是噪音。
    """
    part = _part(doc, "settings.xml")
    if part is None:
        return None
    root = parse_xml(part.blob)
    node = root.find(W + "attachedTemplate")
    if node is None:
        return None
    rid = node.get(R_ID)
    target = ""
    if rid and rid in part.rels:
        rel = part.rels[rid]
        target = rel.target_ref or ""
        part.drop_rel(rid)
    root.remove(node)
    set_part_xml(part, root)
    return target


def _cut_after_section(body, keep: int, qn, lang: str = "zh") -> None:
    """留下前 keep 节（含收尾那个分节符），其余全删，body 级 sectPr 保留。"""
    seen = 0
    for idx, child in enumerate(list(body)):
        if child.tag == qn("w:sectPr") or child.find(".//" + qn("w:sectPr")) is not None:
            seen += 1
            if seen == keep:
                for extra in list(body)[idx + 1:]:
                    if extra.tag != qn("w:sectPr"):
                        body.remove(extra)
                return
    raise BaseTemplateError(t("base.cut.too_few_sections", lang, keep=keep))


def _merge_styles(src, dst, ids: dict[str, str], names: dict[str, str], qn) -> None:
    """注入我们的样式：ID 和**名字**都加前缀。

    名字也必须改：同名不同义的两条样式会让 Word 挑错那一条，整页行高跟着变——
    这个现象表现为「空白页凭空消失」，极难从报错里看出来。
    """
    src_root, dst_root = src.styles.element, dst.styles.element
    by_id = {s.get(qn("w:styleId")): s for s in dst_root.findall(qn("w:style"))}
    by_name = {}
    for s in dst_root.findall(qn("w:style")):
        n = s.find(qn("w:name"))
        if n is not None:
            by_name.setdefault(n.get(qn("w:val")).lower(), s)
    defaults = {s.get(qn("w:type")) for s in dst_root.findall(qn("w:style"))
                if s.get(qn("w:default")) == "1"}

    added = []
    for st in src_root.findall(qn("w:style")):
        sid = st.get(qn("w:styleId"))
        name_el = st.find(qn("w:name"))
        name = "" if name_el is None else name_el.get(qn("w:val"))
        target = by_id.get(sid)
        if target is None:
            target = by_name.get(name.lower())
        if target is None:
            clone = copy.deepcopy(st)
            if clone.get(qn("w:type")) in defaults:
                clone.attrib.pop(qn("w:default"), None)  # 一种类型只能有一个默认样式
            dst_root.append(clone)
            added.append(clone)
            continue
        if _canon(st) == _canon(target):
            continue
        clone = copy.deepcopy(st)
        clone.set(qn("w:styleId"), f"mdw-{sid}")
        clone.attrib.pop(qn("w:default"), None)
        # 别名一律丢掉：留着它，两条样式都自称「Heading 1」，域代码与 Word 挑哪条全看运气
        for alias in clone.findall(qn("w:aliases")):
            clone.remove(alias)
        if name_el is not None:
            names[name] = f"{name}（模板）"
            clone.find(qn("w:name")).set(qn("w:val"), names[name])
        dst_root.append(clone)
        added.append(clone)
        ids[sid] = f"mdw-{sid}"

    # 改过名的样式，引用它的地方也要跟着改——**包括没改名的那些**：一条样式自己不撞名，
    # 它 basedOn 的那条却可能撞了。只遍历改名的那几条，`next` 还指着学校的正文样式，
    # Word 里标题后按回车接上来的就不是我们的正文。
    for clone in added:
        for tag in ("w:basedOn", "w:next", "w:link"):
            ref = clone.find(qn(tag))
            if ref is not None and ref.get(qn("w:val")) in ids:
                ref.set(qn("w:val"), ids[ref.get(qn("w:val"))])


def _rewrite_part(blob: bytes, ids: dict[str, str], names: dict[str, str]) -> bytes:
    r"""域代码里的样式名要跟着改。

    `STYLEREF` 的域文本是 `STYLEREF  "Heading 1"   \* MERGEFORMAT`——STYLEREF 后面是
    **两个空格**，而样式名在 styles.xml 里常是小写的 `heading 1`。按字面替换既对不上空格、
    也对不上大小写，会静默留下旧名（别名在时还能蒙对，别名一去页眉就空）。所以用正则，
    空白数量与大小写都不敏感。
    """
    text = blob.decode("utf-8")
    if names:
        lower_names = {old.lower(): new for old, new in names.items()}
        name_alt = "|".join(re.escape(old) for old in sorted(names, key=len, reverse=True))
        name_pat = re.compile(rf'(STYLEREF\s+)"({name_alt})"', flags=re.IGNORECASE)
        text = name_pat.sub(lambda m: f'{m.group(1)}"{lower_names[m.group(2).lower()]}"', text)
    if ids:
        id_alt = "|".join(re.escape(old) for old in sorted(ids, key=len, reverse=True))
        id_pat = re.compile(rf'(w:(?:pStyle|rStyle|tblStyle) w:val=")({id_alt})(")')
        text = id_pat.sub(lambda m: f"{m.group(1)}{ids[m.group(2)]}{m.group(3)}", text)
    return text.encode("utf-8")


def _remap_refs(el, ids, num_map, note_map, qn) -> None:
    for tag in ("w:pStyle", "w:rStyle", "w:tblStyle"):
        for node in el.iter(qn(tag)):
            val = node.get(qn("w:val"))
            if val in ids:
                node.set(qn("w:val"), ids[val])
    for node in el.iter(qn("w:numId")):
        val = node.get(qn("w:val"))
        if val in num_map:
            node.set(qn("w:val"), num_map[val])
    for tag, mapping in (("w:footnoteReference", note_map), ("w:endnoteReference", note_map)):
        for node in el.iter(qn(tag)):
            val = node.get(qn("w:id"))
            if val in mapping:
                node.set(qn("w:id"), mapping[val])


def _carry_rel(src_part, dst_part, rid: str, counters: dict[str, int]) -> str | None:
    """把源部件里的一个关系在目标部件里重建，返回目标包里的 rId。

    关系属于**包**，不属于内容流。正文搬到另一个包里，节点上的 `rId8` 就不再是原来那个
    东西了——它可能指向主题，也可能不存在。图片以前单独处理过，超链接没有，于是正文链接
    指到了别处，而结构验真看不出来。所以这里走一条统一的路：凡是被搬的节点引用到的关系，
    都按目标包的编号重建。
    """
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    from docx.opc.packuri import PackURI
    from docx.opc.part import Part

    rel = src_part.rels.get(rid)
    if rel is None:
        return None
    if rel.is_external:
        return dst_part.relate_to(rel.target_ref, rel.reltype, is_external=True)
    if rel.reltype == RT.IMAGE:
        if hasattr(dst_part, "get_or_add_image"):
            return dst_part.get_or_add_image(BytesIO(rel.target_part.blob))[0]
        # Header/Footer/Note parts created as raw Part lack get_or_add_image;
        # copy the image blob as a package part and relate it directly.
        counters["img"] = counters.get("img", 0) + 1
        head, _, tail = str(rel.target_part.partname).rpartition("/")
        img_part = Part(
            PackURI(f"{head}/mdw-img{counters['img']}-{tail}"),
            rel.target_part.content_type,
            rel.target_part.blob,
            dst_part.package,
        )
        return dst_part.relate_to(img_part, rel.reltype)
    # 其余内部部件（OLE、嵌入对象等）原样复制一份，换个不会被现有部件占住的名字
    counters["part"] = counters.get("part", 0) + 1
    head, _, tail = str(rel.target_part.partname).rpartition("/")
    part = Part(
        PackURI(f"{head}/mdw{counters['part']}-{tail}"),
        rel.target_part.content_type,
        rel.target_part.blob,
        dst_part.package,
    )
    return dst_part.relate_to(part, rel.reltype)


def _rehome_rels(root, src_part, dst_part) -> None:
    """把 root 里所有关系引用改指到目标包里的对应关系。

    页眉页脚引用不在此列，归 `copy_hf`（要按改名后的样式重写域代码）。顺手搬走的话，
    部件会被原样复制、`STYLEREF` 里的旧名留在里面，`copy_hf` 随后查不到这个 rId 就静默
    跳过，页眉上印出「错误!使用"开始"选项卡…」。
    """
    counters: dict[str, int] = {}
    for el in root.iter():
        if el.tag in _HF_REF_TAGS:
            continue
        for attr in _R_ATTRS:
            rid = el.get(attr)
            if not rid:
                continue
            new = _carry_rel(src_part, dst_part, rid, counters)
            if new:
                el.set(attr, new)


def _copy_numbering(src_doc, dst_doc, qn, set_part_xml) -> dict[str, str]:
    src_part = _part(src_doc, "numbering.xml")
    dst_part = _part(dst_doc, "numbering.xml")
    if src_part is None or dst_part is None:
        return {}
    src_root, dst_root = parse_xml(src_part.blob), parse_xml(dst_part.blob)
    next_abs = max([int(n.get(W + "abstractNumId")) for n in dst_root.iter(W + "abstractNum")] or [0]) + 1
    next_num = max([int(n.get(W + "numId")) for n in dst_root.iter(W + "num")] or [0]) + 1
    abs_map, num_map = {}, {}
    for absn in src_root.findall(W + "abstractNum"):
        abs_map[absn.get(W + "abstractNumId")] = str(next_abs)
        clone = copy.deepcopy(absn)
        clone.set(W + "abstractNumId", str(next_abs))
        next_abs += 1
        dst_root.append(clone)
    for num in src_root.findall(W + "num"):
        clone = copy.deepcopy(num)
        clone.set(W + "numId", str(next_num))
        ref = clone.find(W + "abstractNumId")
        if ref is not None and ref.get(W + "val") in abs_map:
            ref.set(W + "val", abs_map[ref.get(W + "val")])
        num_map[num.get(W + "numId")] = str(next_num)
        next_num += 1
        dst_root.append(clone)
    # abstractNum 必须全部排在 num 之前，顺序错了 Word 会忽略新加的编号
    nums = [n for n in dst_root if n.tag == W + "num"]
    for n in nums:
        dst_root.remove(n)
    for n in nums:
        dst_root.append(n)
    set_part_xml(dst_part, dst_root)
    return num_map


def _copy_notes(
    src_doc, dst_doc, member: str, tag: str, qn, set_part_xml
) -> dict[str, str]:
    """脚注/尾注必须跟着搬：引用指向一个不存在的 id，Word 直接判文件损坏。"""
    src_part, dst_part = _part(src_doc, member), _part(dst_doc, member)
    if src_part is None:
        return {}
    if dst_part is None:
        # 底模里没有脚注部件时得新建一个：引用留下了、部件没有，Word 一样判损坏
        from docx.opc.constants import RELATIONSHIP_TYPE as RT
        from docx.opc.packuri import PackURI
        from docx.opc.part import Part

        ct = ("application/vnd.openxmlformats-officedocument.wordprocessingml."
              + member.replace(".xml", "") + "+xml")
        rel = RT.FOOTNOTES if member.startswith("footnotes") else RT.ENDNOTES
        dst_part = Part(PackURI(f"/word/{member}"), ct,
                        _NOTE_SHELL[member].encode("utf-8"), dst_doc.part.package)
        dst_doc.part.relate_to(dst_part, rel)
    src_root, dst_root = parse_xml(src_part.blob), parse_xml(dst_part.blob)
    existing = [int(n.get(W + "id")) for n in dst_root.iter(qn(tag))]
    nxt = max([i for i in existing if i > 0] or [0]) + 1
    mapping = {}
    clones = []
    for note in src_root.findall(qn(tag)):
        nid = int(note.get(W + "id"))
        if nid < 1:  # -1 / 0 是分隔符，目标里本来就有
            continue
        clone = copy.deepcopy(note)
        clone.set(W + "id", str(nxt))
        dst_root.append(clone)
        clones.append(clone)
        mapping[str(nid)] = str(nxt)
        nxt += 1
    # 脚注里也能有超链接和图片，它们同样指向源包的关系编号
    for clone in clones:
        _rehome_rels(clone, src_part, dst_part)
    set_part_xml(dst_part, dst_root)
    return mapping


def _copy_meta_part(ours, school, RT, PackURI, Part) -> None:
    """把页眉联动的元数据部件（`customXml/mdw_meta.xml`）带到产物里。

    灌入只搬正文、样式、编号、页眉页脚；`customXml` 不在搬运清单里，于是产物丢掉了
    「哪些样式加入了页眉」这条自描述——之后拿它去 `md-to-word-template` 反推时，
    只能保守地说「有 STYLEREF 但不知道谁进页眉」。本工具的产物该带着自己的说明。
    """
    name = "customXml/mdw_meta.xml"
    source = next(
        (p for p in ours.part.package.iter_parts() if str(p.partname).lstrip("/") == name),
        None,
    )
    if source is None:
        return
    blob = source.blob
    existing = next(
        (p for p in school.part.package.iter_parts() if str(p.partname).lstrip("/") == name),
        None,
    )
    if existing is not None:
        existing._blob = blob
        return
    part = Part(PackURI("/" + name), source.content_type, blob, school.part.package)
    school.part.relate_to(part, RT.CUSTOM_XML)


def _insert_sectpr_ref(sect, ref) -> None:
    """按 CT_SectPr 顺序插入：headerReference 全部在 footerReference 之前。"""
    name = ref.tag.rsplit("}", 1)[-1]
    index = _SECTPR_ORDER.index(name)
    for child in sect:
        child_name = child.tag.rsplit("}", 1)[-1]
        if child_name in _SECTPR_ORDER and _SECTPR_ORDER.index(child_name) > index:
            child.addprevious(ref)
            return
    sect.append(ref)


def _copy_header_footer_refs(
    sect, ours, school, style_ids: dict[str, str], style_names: dict[str, str],
    counters: dict[str, int], qn,
) -> None:
    """页眉页脚部件按关系重挂；部件里的 pStyle 与 STYLEREF 也要跟着改名。"""
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    from docx.opc.packuri import PackURI
    from docx.opc.part import Part
    from docx.oxml import OxmlElement

    for kind, tag, rel, ct in (
        ("header", "w:headerReference", RT.HEADER, _HEADER_CT),
        ("footer", "w:footerReference", RT.FOOTER, _FOOTER_CT),
    ):
        for ref in sect.findall(qn(tag)):
            rid = ref.get(qn("r:id"))
            if not rid or rid not in ours.part.related_parts:
                continue
            src = ours.part.related_parts[rid]
            blob = _rewrite_part(src.blob, style_ids, style_names)
            counters[kind] = counters.get(kind, 0) + 1
            part = Part(
                PackURI(f"/word/{kind}-mdw{counters[kind]}.xml"), ct, blob, school.part.package
            )
            # 页眉页脚自己也可能引用别的东西（图片、域），同样得重挂
            blob_root = parse_xml(blob)
            _rehome_rels(blob_root, src, part)
            part._blob = etree.tostring(
                blob_root, xml_declaration=True, encoding="UTF-8", standalone=True
            )
            new_rid = school.part.relate_to(part, rel)
            ref.set(qn("r:id"), new_rid)
            have = {r.get(qn("w:type")) for r in sect.findall(qn(tag))}
            for extra in ("even", "first"):
                if extra in have:
                    continue
                clone = OxmlElement(tag)
                clone.set(qn("w:type"), extra)
                clone.set(qn("r:id"), new_rid)
                ref.addnext(clone)


def _ensure_header_footer_refs(sect, school, empty_refs: dict[str, str], qn) -> None:
    """「不要页眉」不能靠不写引用——不写等于沿用上一节，接在别人模板后面就会继承别人的页眉。

    另外，文件开了奇偶页不同时，只给 default 是不够的，偶数页仍会用继承来的页眉。
    """
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    from docx.opc.packuri import PackURI
    from docx.opc.part import Part
    from docx.oxml import OxmlElement

    for kind, tag, rel, ct in (
        ("header", "w:headerReference", RT.HEADER, _HEADER_CT),
        ("footer", "w:footerReference", RT.FOOTER, _FOOTER_CT),
    ):
        if sect.findall(qn(tag)):
            continue
        if kind not in empty_refs:
            part = Part(
                PackURI(f"/word/{kind}-mdw-empty.xml"), ct, _EMPTY[kind].encode("utf-8"),
                school.part.package,
            )
            empty_refs[kind] = school.part.relate_to(part, rel)
        want = ["default", "even"]
        if sect.find(qn("w:titlePg")) is not None:
            want.append("first")
        for w_type in want:
            ref = OxmlElement(tag)
            ref.set(qn("w:type"), w_type)
            ref.set(qn("r:id"), empty_refs[kind])
            _insert_sectpr_ref(sect, ref)


def inject_into_base(
    base: Path,
    rendered: Path,
    cover_sections: int,
    out: Path,
    lang: str = "zh",
    *,
    normalize: bool = True,
) -> None:
    """把 rendered（我们导出的产物）灌进 base（学校模板），写到 out。

    前置件保留 base 的前 cover_sections 节，其余换成 rendered 的全部内容。
    """
    from docx import Document
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    from docx.opc.packuri import PackURI
    from docx.opc.part import Part
    from docx.oxml.ns import qn

    school, ours = Document(str(base)), Document(str(rendered))
    _cut_after_section(school.element.body, cover_sections, qn, lang)

    style_ids: dict[str, str] = {}
    style_names: dict[str, str] = {}
    check_doc_level_settings(ours, school, lang)
    _merge_styles(ours, school, style_ids, style_names, qn)
    _merge_doc_level_settings(ours, school, qn)

    counters: dict[str, int] = {}
    empty_refs: dict[str, str] = {}

    _drop_attached_template(school, _set_part_xml)
    num_map = _copy_numbering(ours, school, qn, _set_part_xml)
    note_map = _copy_notes(ours, school, "footnotes.xml", "w:footnote", qn, _set_part_xml)
    note_map |= _copy_notes(ours, school, "endnotes.xml", "w:endnote", qn, _set_part_xml)
    # 脚注/尾注里也引用了样式。样式冲突被改名成 mdw-* 后，这里不跟着改，
    # Word 会退回普通段落：声明的脚注字体字号静默丢失。
    for member in ("footnotes.xml", "endnotes.xml"):
        part = _part(school, member)
        if part is None:
            continue
        root = parse_xml(part.blob)
        _remap_refs(root, style_ids, {}, {}, qn)
        _set_part_xml(part, root)

    sbody, obody = school.element.body, ours.element.body
    final = sbody.find(qn("w:sectPr"))
    our_sect = copy.deepcopy(obody.find(qn("w:sectPr")))
    _copy_header_footer_refs(our_sect, ours, school, style_ids, style_names, counters, qn)
    _ensure_header_footer_refs(our_sect, school, empty_refs, qn)

    for child in [c for c in obody if c.tag != qn("w:sectPr")]:
        _remap_refs(child, style_ids, num_map, note_map, qn)
        _rehome_rels(child, ours.part, school.part)
        for sect in child.iter(qn("w:sectPr")):
            _copy_header_footer_refs(sect, ours, school, style_ids, style_names, counters, qn)
            _ensure_header_footer_refs(sect, school, empty_refs, qn)
        sbody.insert(list(sbody).index(final), child)

    sbody.replace(final, our_sect)
    _copy_meta_part(ours, school, RT, PackURI, Part)
    school.save(str(out))
    # 与普通导出一样把 zip 元数据钉死：python-docx 存盘会写当前时刻，不钉的话同一份
    # 底模 + 同一份稿子两次导出字节不同，「逐字节可复现」在灌底模这条路就不成立。
    if normalize:
        from md_to_word.utils.docx_zip import normalize_zip

        normalize_zip(out)
