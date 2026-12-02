"""md_to_word.template.base_inject — 把正文灌进学校自己的模板。

为什么要有这条：中文学位论文难的不是样式表，是**版式**——封面、原创性声明、双线章名页眉，
这些东西用 `format.txt` 表达不了，用「复制粘贴」又会被 Word 重定义同名样式搞乱。
这里改走另一条：**以学校模板为底模**，把生成的样式与正文注入进去，封面那几节原封不动。

代价是「别人的文件我们不敢保证」，所以整条路径的规矩是：**验不过就不产出文件**。
七条硬规矩都是实测踩出来的，改动前先看 tests/test_base_inject.py 里对应的用例。
"""

from __future__ import annotations

import copy
import posixpath
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path

from lxml import etree

from md_to_word.i18n import t
from md_to_word.template.core import _SECTPR_ORDER, join_reasons as _join
from md_to_word.visual_qa import word_pdf

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
R_EMBED = R + "embed"
R_ID = R + "id"
R_LINK = R + "link"
# 正文里所有"指向包内别处"的属性，都要随节点一起重挂
_R_ATTRS = (R_ID, R_EMBED, R_LINK)
# 节属性里的页眉页脚引用例外：它们是**部件**的入口，由 copy_hf 专门处理（要重写域代码）
_HF_REF_TAGS = (W + "headerReference", W + "footerReference")

_HEADER_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"
_FOOTER_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"
_NOTE_SHELL = {
    "footnotes.xml": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:footnotes xmlns:w="{W[1:-1]}">'
        '<w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>'
        '<w:footnote w:type="continuationSeparator" w:id="0">'
        '<w:p><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>'
        "</w:footnotes>"
    ),
    "endnotes.xml": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:endnotes xmlns:w="{W[1:-1]}">'
        '<w:endnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:endnote>'
        '<w:endnote w:type="continuationSeparator" w:id="0">'
        '<w:p><w:r><w:continuationSeparator/></w:r></w:p></w:endnote>'
        "</w:endnotes>"
    ),
}

_EMPTY = {
    "header": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              f'<w:hdr xmlns:w="{W[1:-1]}"><w:p/></w:hdr>',
    "footer": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              f'<w:ftr xmlns:w="{W[1:-1]}"><w:p/></w:ftr>',
}

# 比对封面时允许的坐标误差（磅）。Word 两次渲染同一份文件不会差，这里留一点余量
# 吸收 PDF 坐标变换与浮点取整。
_TOL = 0.5


class BaseTemplateError(Exception):
    """底模不能这么用。消息直接给人看，带上具体原因。"""

    def __init__(self, reason: str, notes: list[str] | None = None):
        super().__init__(reason)
        self.reason = reason
        self.notes = notes or []


@dataclass
class BaseOutcome:
    """灌入结果：**验到哪一层**是结果的一部分，不是文案自己说了算。

    以前日志里那句「与原件逐页一致」是写死的，没有 Word 的机器上照样打印，紧接着又提醒
    「只做了结构验真」——两行互相打脸，而用户对这条路径的信任正来自那行字。
    """

    cover_sections: int
    layout_verified: bool
    notes: list[str] = field(default_factory=list)


@dataclass
class BaseReport:
    """底模体检结果。blocking 非空就**不生成**。"""

    blocking: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.blocking


def inspect_base(
    path: Path, cover_sections: int | None = None, lang: str = "zh"
) -> BaseReport:
    """先体检再动手：改不了、验不了的文件，一开始就拒绝，不产出一个"大概能用"的。

    这里只拦**确定会出事**的特征。可疑但不致命的记进 notes，让人自己判断。
    `cover_sections` 给 None 时只做文件体检——按内容定位切点之前也得先知道这份
    文件读不读得了。
    """
    report = BaseReport()
    if path.suffix.lower() != ".docx":
        report.blocking.append(t("base.inspect.suffix", lang, suffix=path.suffix or t("common.no_suffix", lang)))
        return report
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            document = z.read("word/document.xml")
    except (OSError, KeyError, zipfile.BadZipFile):
        try:
            with path.open("rb") as fh:
                head = fh.read(8)
        except OSError:
            head = b""
        # 设置了打开密码的 .docx 在外层是一个 OLE/CFB 容器，zip 打不开；旧版 .doc 也是。
        key = "base.inspect.encrypted" if head.startswith(b"\xd0\xcf\x11\xe0") else "base.inspect.unreadable"
        report.blocking.append(t(key, lang))
        return report

    if "word/vbaProject.bin" in names:
        report.blocking.append(t("base.inspect.macro", lang))

    # 关系指着包里不存在的部件：这份文件自己就是坏的，python-docx 打开时直接抛 KeyError。
    # 学校模板经过邮件、网盘几道手，页眉部件被剥掉的情况真见过。
    broken = _dangling_rels(path)
    if broken:
        report.blocking.append(t("base.inspect.dangling", lang, first=broken[0]))

    try:
        # 用 python-docx 把包里所有 XML 部件解析一遍。document.xml、styles、settings、
        # 页眉页脚、docProps……任何一处截断或乱码都在这里暴露；不先验的话，注入中途
        # 抛出的 XMLSyntaxError 会被外层兜底报成「工具缺陷，请报 traceback」。
        from docx import Document

        Document(str(path))
    except Exception:  # noqa: BLE001 —— 这一步就是文件体检，任何解析失败都等于文件坏了
        report.blocking.append(t("base.inspect.unreadable", lang))
        return report

    root = etree.fromstring(document)
    sections = list(root.iter(W + "sectPr"))
    if cover_sections is not None and len(sections) < cover_sections:
        report.blocking.append(t(
            "base.inspect.not_enough_sections", lang,
            count=len(sections), need=cover_sections,
        ))
    elif cover_sections is not None and len(sections) == cover_sections:
        # 全切走就没有"正文节"可替了，我们的内容会挤进最后一节，沿用它页眉页脚
        if len(sections) == 1:
            report.blocking.append(t("base.inspect.single_section", lang))
        else:
            report.blocking.append(t("base.inspect.all_sections", lang, need=cover_sections))
    if cover_sections is not None:
        toc = _toc_section(root)
        if toc is not None and cover_sections >= toc:
            if toc == 1:
                report.blocking.append(t("base.inspect.toc_first", lang))
            else:
                report.blocking.append(t(
                    "base.inspect.toc_section", lang, toc=toc, limit=toc - 1))
    # 末节的 sectPr 必须在 body 级。挂在段落 pPr 里的那种，注入时找不到"最后一个"，
    # 会抛一个裸 ValueError 冒到 CLI 兜底里报成"内部错误"——这里先拦住，说清楚是哪份模板的问题。
    body_el = root.find(W + "body")
    if body_el is not None and body_el.find(W + "sectPr") is None:
        report.blocking.append(t("base.inspect.no_trailing_sectpr", lang))

    if any(n.tag == W + "altChunk" for n in root.iter()):
        report.blocking.append(t("base.inspect.altchunk", lang))

    if any(n.tag in (W + "ins", W + "del") for n in root.iter()):
        report.notes.append(t("base.inspect.revisions", lang))
    settings = _part_bytes(path, "settings.xml")
    if settings:
        protection = etree.fromstring(settings).find(W + "documentProtection")
        if protection is not None and protection.get(W + "enforcement") in ("1", "true"):
            report.notes.append(t("base.inspect.protection", lang))
    if any(n.tag == W + "commentReference" for n in root.iter()):
        report.notes.append(t("base.inspect.comments", lang))

    rels = _rels_of(path, "word/_rels/document.xml.rels")
    external = [t for t in rels if t.get("TargetMode") == "External"]
    if external:
        # 这些是前置件自己的链接，原样保留才对——剥掉就违背了「封面一个字节不动」
        report.notes.append(t("base.inspect.external", lang, count=len(external)))
    return report


def _toc_section(root) -> int | None:
    """底模的目录在第几节；没有目录就返回 None。

    目录**不能保留**：模板里那份是作者照着他自己的正文排的，留着只会印出和他内容对不上的
    条目，而且它是域，Word 排版时会按我们的新标题重算——两份永远不一样，验真也就没法比。
    用户自己写 `{{< toc >}}` 生成，页码才是对的。
    """
    body = root if root.tag == W + "body" else root.find(W + "body")
    if body is None:
        return None
    seen = 0
    # 目录可能在 `w:sdt`（Word 的目录控件）里，也可能直接是 body 的段落；按文档顺序
    # 遍历所有段落，遇到段落自带的分节符就进入下一节。
    for el in body.iter():
        if el.tag == W + "p":
            if _is_toc_paragraph(el):
                return seen + 1
            if el.find(f"{W}pPr/{W}sectPr") is not None:
                seen += 1
        elif el.tag == W + "sectPr" and el.getparent() is body:
            seen += 1
    return None


_TOC_STYLE = re.compile(r"^toc\s*\d?$", re.I)
# 手工排的目录：标题写成普通段落，条目用点线/省略号接页码（样式是 Normal，不是 TOC）。
_TOC_WORDS = {"目录", "目錄", "contents", "tableofcontents", "toc"}
_DOT_LEADER = re.compile(r"(?:\.{3,}|…{2,}|·{3,})\s*\d+$")


def _is_toc_paragraph(p) -> bool:
    """目录条目：域代码（Word 插的）、目录样式，或手排的点线条目/「目录」标题。"""
    for el in p.iter():
        if el.tag == W + "instrText" and (el.text or "").strip().upper().startswith("TOC"):
            return True
        if el.tag == W + "fldSimple" \
                and (el.get(W + "instr") or "").strip().upper().startswith("TOC"):
            return True
    style = p.find(f"{W}pPr/{W}pStyle")
    if style is not None and _TOC_STYLE.match(style.get(W + "val") or ""):
        return True
    text = _match_text("".join(t.text or "" for t in p.iter(W + "t")))
    return text in _TOC_WORDS or bool(_DOT_LEADER.search(text))


def _dangling_rels(path: Path) -> list[str]:
    """包里每条内部关系都得有对应部件，返回断掉的那些（「哪个 .rels → 指向哪」）。"""
    missing: list[str] = []
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        for member in sorted(names):
            if not member.endswith(".rels"):
                continue
            try:
                root = etree.fromstring(z.read(member))
            except etree.XMLSyntaxError:
                missing.append(member)
                continue
            # `_rels/.rels` 的基准是包根，`word/_rels/document.xml.rels` 的基准是 `word/`
            base_dir = posixpath.dirname(posixpath.dirname(member))
            for rel in root:
                if rel.get("TargetMode") == "External":
                    continue
                target = rel.get("Target") or ""
                if not target:
                    continue
                resolved = (
                    target.lstrip("/") if target.startswith("/")
                    else posixpath.normpath(posixpath.join(base_dir, target))
                )
                if resolved not in names:
                    missing.append(f"{member} → {target}")
    return missing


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
    root = etree.fromstring(part.blob)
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


def _is_body_paragraph(p) -> bool:
    """正文段落：祖先链上不能有表格（表格单元格里的段落不能收尾一节）。"""
    parent = p.getparent()
    while parent is not None:
        if parent.tag == W + "body":
            return True
        if parent.tag in (W + "tbl", W + "tc"):
            return False
        parent = parent.getparent()
    return False


def _match_text(text: str) -> str:
    """切点匹配用的归一形式：NFKC 折掉全半角（Ｖ１．０→V1.0），去空白，大小写不敏感。

    繁简不转换：那需要一张对照表，猜错比报「找不到」更糟；错误信息里说清楚。
    """
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or "")).casefold()


def _paragraph_hits(root, needle: str) -> list[tuple[int, str, object]]:
    """命中文字的正文档落：[(节号, 摘要, 元素)]。目录节里的条目不算——那是模板的目录。"""
    want = _match_text(needle)
    if not want:
        return []
    body = root.find(W + "body")
    if body is None:
        return []
    hits: list[tuple[int, str, object]] = []
    seen = 0
    for el in body.iter():
        if el.tag == W + "sectPr" and el.getparent() is body:
            seen += 1
            continue
        if el.tag != W + "p" or not _is_body_paragraph(el):
            continue
        sect = seen + 1
        raw = "".join(t.text or "" for t in el.iter(W + "t"))
        # 目录条目不是内容：真找一个章名时，目录页会先命中一次。
        if want in _match_text(raw) and not _is_toc_paragraph(el):
            hits.append((sect, raw.strip()[:40], el))
        if el.find(f"{W}pPr/{W}sectPr") is not None:
            seen += 1
    return hits


def toc_before_cut(root, cut_paragraph) -> bool:
    """目录段落是否在切点之前（在的话，切完目录会留在前置件里）。"""
    body = root.find(W + "body")
    if body is None:
        return False
    toc_el = None
    for el in body.iter(W + "p"):
        if _is_toc_paragraph(el):
            toc_el = el
            break
    if toc_el is None:
        return False
    # lxml：按文档顺序比较两个元素的位置
    order = {id(el): i for i, el in enumerate(body.iter(W + "p"))}
    return order.get(id(toc_el), 0) < order.get(id(cut_paragraph), 0)


def _paragraph_cut_plan(base: Path, needle: str, lang: str = "zh"):
    """定位切点并完成所有拒绝，返回 `(root, 命中段落, 前置节数)`。不写文件。"""
    with zipfile.ZipFile(base) as z:
        root = etree.fromstring(z.read("word/document.xml"))
    hits = _paragraph_hits(root, needle)
    if not hits:
        # 切点恰好写在目录上（「目录」或某条目录条目）：说清楚这是目录，
        # 而不是「找不到」——用户会以为打错字。
        want = _match_text(needle)
        for el in root.iter(W + "p"):
            if _is_toc_paragraph(el) and want and want in _match_text(
                "".join(t.text or "" for t in el.iter(W + "t"))
            ):
                raise BaseTemplateError(t("base.cut.toc_hit", lang, text=needle))
        raise BaseTemplateError(t("base.cut.no_paragraph", lang, text=needle))
    if len(hits) > 1:
        spots = "\n".join(
            t("base.cut.spot", lang, section=sect, text=text) for sect, text, _ in hits[:6]
        )
        raise BaseTemplateError(t("base.cut.ambiguous", lang,
                                  text=needle, count=len(hits), spots=spots))
    # 目录页在切点之前时不能切：目录留着会和稿件自己的目录重复。
    if toc_before_cut(root, hits[0][2]):
        raise BaseTemplateError(t("base.cut.toc_retained", lang, text=needle))
    body = root.find(W + "body")
    if body is None or body.find(W + "sectPr") is None:
        raise BaseTemplateError(t("base.cut.no_trailing_sectpr", lang))
    return root, hits[0][2], hits[0][0]


def paragraph_cut_section(base: Path, needle: str, lang: str = "zh") -> int:
    """只算「切完会留下几节」，不写文件；供导出前的计划阶段做歧义检查。"""
    return _paragraph_cut_plan(base, needle, lang)[2]


def paragraph_cut(base: Path, needle: str, out: Path, lang: str = "zh") -> int:
    """在命中段落之后插入分节符；该段落是最后保留的一行，之后的内容丢弃。

    单节底模没有节边界，必须把这一节该有的 sectPr 克隆到命中段落后面；多节底模如果
    命中段落本身已经是节末（自带 sectPr），直接用它，否则同样克隆它所在节的 sectPr。
    克隆出来的分节符默认 nextPage，正文从下一页开始；不要再补分页符，多补一个会在
    某些排版下多出空白页。

    返回切出来的前置件节数：命中段落所在的节号。调用方用这个数作为 `cover_sections`
    去灌入，多节和单节走同一条路。
    """
    root, p, sect = _paragraph_cut_plan(base, needle, lang)
    if p.find(f"{W}pPr/{W}sectPr") is None:
        ends = p.xpath("following::w:sectPr[1]", namespaces={"w": W[1:-1]})
        if not ends:
            raise BaseTemplateError(t("base.cut.no_trailing_sectpr", lang))
        ppr = p.find(W + "pPr")
        if ppr is None:
            ppr = etree.Element(W + "pPr")
            p.insert(0, ppr)
        ppr.append(copy.deepcopy(ends[0]))

    blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    with zipfile.ZipFile(base) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            data = blob if info.filename == "word/document.xml" else zin.read(info.filename)
            zout.writestr(info, data)
    from md_to_word.utils.docx_zip import normalize_zip

    normalize_zip(out)
    return sect


def section_outline(base: Path, lang: str = "zh") -> list[str]:
    """每节的第一句非空文字：定位失败时摆给人看，好让他自己数该留几节。"""
    with zipfile.ZipFile(base) as z:
        root = etree.fromstring(z.read("word/document.xml"))
    outline, sect = [], 1
    for el in root.find(W + "body"):
        text = "".join(t.text or "" for t in el.iter(W + "t")).strip()
        if text and (len(outline) < sect):
            outline.append(text[:34])
        if el.tag == W + "sectPr" or el.find(".//" + W + "sectPr") is not None:
            if len(outline) < sect:
                outline.append(t("base.common.empty", lang))
            sect += 1
    return outline


def section_count(path: Path) -> int:
    """底模有几节。给「这台机器算不了页数」那条提示用：至少让人知道一共有几节可数。"""
    with zipfile.ZipFile(path) as z:
        root = etree.fromstring(z.read("word/document.xml"))
    return len(list(root.iter(W + "sectPr")))


def _rels_of(path: Path, member: str) -> list:
    try:
        with zipfile.ZipFile(path) as z:
            if member not in z.namelist():
                return []
            return list(etree.fromstring(z.read(member)))
    except (OSError, zipfile.BadZipFile, etree.XMLSyntaxError):
        return []


# ── 注入 ────────────────────────────────────────────────────────────────


def inject_into_base(
    base: Path, rendered: Path, cover_sections: int, out: Path, lang: str = "zh"
) -> None:
    """把 rendered（我们导出的产物）灌进 base（学校模板），写到 out。

    前置件保留 base 的前 cover_sections 节，其余换成 rendered 的全部内容。
    """
    from docx import Document
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    from docx.opc.packuri import PackURI
    from docx.opc.part import Part
    from docx.oxml import OxmlElement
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

    def set_part_xml(part, root) -> None:
        """XmlPart 认 _element，普通 Part 认 _blob——NumberingPart 是前者，写 _blob 会悄悄丢。"""
        if hasattr(part, "_element"):
            part._element = root
        else:
            part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)

    _drop_attached_template(school, set_part_xml)
    num_map = _copy_numbering(ours, school, qn, set_part_xml)
    note_map = _copy_notes(ours, school, "footnotes.xml", "w:footnote", qn, set_part_xml)
    note_map |= _copy_notes(ours, school, "endnotes.xml", "w:endnote", qn, set_part_xml)
    # 脚注/尾注里也引用了样式。样式冲突被改名成 mdw-* 后，这里不跟着改，
    # Word 会退回普通段落：声明的脚注字体字号静默丢失。
    for member in ("footnotes.xml", "endnotes.xml"):
        part = _part(school, member)
        if part is None:
            continue
        root = etree.fromstring(part.blob)
        _remap_refs(root, style_ids, {}, {}, qn)
        set_part_xml(part, root)

    def copy_hf(sect) -> None:
        """页眉页脚部件按关系重挂；部件里的 pStyle 与 STYLEREF 也要跟着改名。"""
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
                blob_root = etree.fromstring(blob)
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

    def _insert_ref(sect, ref) -> None:
        """按 CT_SectPr 顺序插入：headerReference 全部在 footerReference 之前。"""
        name = ref.tag.rsplit("}", 1)[-1]
        index = _SECTPR_ORDER.index(name)
        for child in sect:
            child_name = child.tag.rsplit("}", 1)[-1]
            if child_name in _SECTPR_ORDER and _SECTPR_ORDER.index(child_name) > index:
                child.addprevious(ref)
                return
        sect.append(ref)

    def ensure_hf(sect) -> None:
        """「不要页眉」不能靠不写引用——不写等于沿用上一节，接在别人模板后面就会继承别人的页眉。

        另外，文件开了奇偶页不同时，只给 default 是不够的，偶数页仍会用继承来的页眉。
        """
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
                _insert_ref(sect, ref)

    sbody, obody = school.element.body, ours.element.body
    final = sbody.find(qn("w:sectPr"))
    our_sect = copy.deepcopy(obody.find(qn("w:sectPr")))
    copy_hf(our_sect)
    ensure_hf(our_sect)

    for child in [c for c in obody if c.tag != qn("w:sectPr")]:
        _remap_refs(child, style_ids, num_map, note_map, qn)
        _rehome_rels(child, ours.part, school.part)
        for sect in child.iter(qn("w:sectPr")):
            copy_hf(sect)
            ensure_hf(sect)
        sbody.insert(list(sbody).index(final), child)

    sbody.replace(final, our_sect)
    _copy_meta_part(ours, school, RT, PackURI, Part)
    school.save(str(out))
    # 与普通导出一样把 zip 元数据钉死：python-docx 存盘会写当前时刻，不钉的话同一份
    # 底模 + 同一份稿子两次导出字节不同，「逐字节可复现」在灌底模这条路就不成立。
    from md_to_word.utils.docx_zip import normalize_zip

    normalize_zip(out)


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


def dropped_head(base: Path, cover_sections: int) -> str:
    """切点之后第一个非空段落：用来在提示里说清"丢掉了哪一截"。

    验真只能证明"留下的封面没被改动"，证明不了"没切太早"——切早了丢的是后面的封面，
    留下来的那几页照样分毫不差。所以必须把丢掉的那一截摆到人眼前。
    """
    from docx import Document

    school = Document(str(base))
    seen, after = 0, False
    for child in school.element.body:
        if child.find(".//" + W + "sectPr") is not None:
            seen += 1
            if seen == cover_sections:
                after = True
                continue
        if not after:
            continue
        text = "".join(n.text or "" for n in child.iter(W + "t")).strip()
        if text:
            return text[:24]
    return ""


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
    import zipfile

    def read(path: Path, member: str):
        with zipfile.ZipFile(path) as z:
            return etree.fromstring(z.read(member))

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


def _canon(el) -> bytes:
    x = copy.deepcopy(el)
    for node in x.iter():
        for attr in list(node.attrib):
            if attr.startswith(W + "rsid") or attr.endswith(("}paraId", "}textId")):
                del node.attrib[attr]
    return etree.tostring(x, method="c14n")


def _rewrite_part(blob: bytes, ids: dict[str, str], names: dict[str, str]) -> bytes:
    r"""域代码里的样式名要跟着改。

    `STYLEREF` 的域文本是 `STYLEREF  "Heading 1"   \* MERGEFORMAT`——STYLEREF 后面是
    **两个空格**，而样式名在 styles.xml 里常是小写的 `heading 1`。按字面替换既对不上空格、
    也对不上大小写，会静默留下旧名（别名在时还能蒙对，别名一去页眉就空）。所以用正则，
    空白数量与大小写都不敏感。
    """
    text = blob.decode("utf-8")
    for old, new in names.items():
        text = re.sub(
            r'(STYLEREF\s+)"%s"' % re.escape(old),
            lambda m: f'{m.group(1)}"{new}"',
            text,
            flags=re.IGNORECASE,
        )
    for old, new in ids.items():
        text = re.sub(
            r'(w:(?:pStyle|rStyle|tblStyle) w:val=")%s(")' % re.escape(old),
            r"\g<1>%s\g<2>" % new,
            text,
        )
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
    if rel.reltype == RT.IMAGE:
        return dst_part.get_or_add_image(BytesIO(rel.target_part.blob))[0]
    if rel.is_external:
        return dst_part.relate_to(rel.target_ref, rel.reltype, is_external=True)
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
    src_root, dst_root = etree.fromstring(src_part.blob), etree.fromstring(dst_part.blob)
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


def _copy_notes(src_doc, dst_doc, member: str, tag: str, qn, set_part_xml) -> dict[str, str]:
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
    src_root, dst_root = etree.fromstring(src_part.blob), etree.fromstring(dst_part.blob)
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


def _part(doc, member: str):
    return next(
        (p for p in doc.part.package.iter_parts() if str(p.partname).endswith(member)), None
    )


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


def verify_structure(
    base: Path, result: Path, cover_sections: int, lang: str = "zh"
) -> tuple[bool, str]:
    """结构层面能确定的东西：前置件逐节点一致、原件的东西一样没少、没引入致命冲突。

    这条不依赖 Word，Windows 上也跑。它保证的是"我们没动封面"，**保证不了"Word 排出来
    的页一样"**——后者要真排版才知道，只能在装了 Word 的机器上补做。
    """
    from docx import Document

    try:
        base_doc, result_doc = Document(str(base)), Document(str(result))
        base_nodes, base_sect = _front_signature(base_doc, cover_sections)
        result_nodes, result_sect = _front_signature(result_doc, cover_sections)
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

    ok, why = _check_styles_preserved(base_doc, result_doc, lang)
    if not ok:
        return False, why
    ok, why = _check_numbering_preserved(base, result, lang)
    if not ok:
        return False, why
    ok, why = _check_theme_preserved(base, result, lang)
    if not ok:
        return False, why
    ok, why = _check_notes_resolvable(result, lang)
    if not ok:
        return False, why
    ok, why = _check_rels_resolvable(result, lang)
    if not ok:
        return False, why
    ok, why = _check_style_refs_resolvable(result, lang)
    if not ok:
        return False, why
    ok, why = _check_body_shape(result, lang)
    if not ok:
        return False, why
    return True, ""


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
    src, dst = etree.fromstring(b), etree.fromstring(r)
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
        document = etree.fromstring(_part_bytes(result, "document.xml") or b"")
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
        defined = {n.get(W + "id") for n in etree.fromstring(blob).iter(W + note_tag)}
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
                for rel in etree.fromstring(z.read(rels_member)).iter(f"{pkg_ns}Relationship"):
                    rels[rel.get("Id")] = rel.get("Type", "")
            root = etree.fromstring(z.read(member))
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
        styles = etree.fromstring(z.read("word/styles.xml"))
        have = {s.get(W + "styleId") for s in styles.findall(W + "style")}
        for member in z.namelist():
            if not re.match(r"word/(document|header[^/]*|footer[^/]*|footnotes|endnotes)\.xml$", member):
                continue
            root = etree.fromstring(z.read(member))
            for tag in ("pStyle", "rStyle", "tblStyle"):
                for node in root.iter(W + tag):
                    val = node.get(W + "val")
                    if val and val not in have:
                        return False, t("base.verify.style_ref_missing", lang,
                                        member=member, style=val)
    return True, ""


def _check_body_shape(result: Path, lang: str = "zh") -> tuple[bool, str]:
    body = etree.fromstring(_part_bytes(result, "document.xml") or b"").find(W + "body")
    if body is None:
        return False, t("base.verify.no_body", lang)
    if body[-1].tag != W + "sectPr":
        return False, t("base.verify.last_not_sectpr", lang)
    if sum(1 for c in body if c.tag == W + "sectPr") > 1:
        return False, t("base.verify.multiple_body_sectpr", lang)
    return True, ""


def _part_bytes(path: Path, member: str) -> bytes | None:
    try:
        with zipfile.ZipFile(path) as z:
            return z.read(f"word/{member}")
    except (OSError, KeyError, zipfile.BadZipFile):
        return None


# ── 验收二：版面得和原件一样（要有 Word，macOS） ────────────────────────


def _kept_front_text(base: Path, cover_sections: int) -> str:
    """底模前 N 节的正文文字（用于判断一个哨兵是不是也在前置件里）。"""
    with zipfile.ZipFile(base) as z:
        root = etree.fromstring(z.read("word/document.xml"))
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
    render_pdf_via_word = word_pdf.render_pdf_via_word

    ok, why = word_pdf.can_render_word_pdf()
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
        front_text = _kept_front_text(base, cover_sections)
        usable = [c for c in candidates if c not in front_text]
        if not usable:
            return False, t("base.layout.anchors_in_front", lang)
        start = None
        for cand in usable:
            start = _first_page_with(out_pdf, cand)
            if start is not None:
                break
        if start is None:
            return False, t("base.layout.anchor_missing", lang, text=usable[0])
        cover_pages = start - 1
        if cover_pages < 1:
            return False, t("base.layout.zero_pages", lang)
        base_pages = _pages(base_pdf)
        if cover_pages > base_pages:
            return False, t("base.layout.extra_page", lang, page=base_pages + 1)

        origin_pages = _pages(origin_pdf) if origin_pdf is not None else 0
        for page in range(1, cover_pages + 1):
            got = _words(out_pdf, page)
            if origin_pdf is not None:
                # 派生底模自己可能也因为分节符多出一张空白页，拿它当基准会把空白页
                # 对空白页混过去。原始底模同一页有字、产物却是空白，就是多插了一页。
                if page > origin_pages:
                    return False, t("base.layout.extra_page", lang, page=page)
                if not got and _words(origin_pdf, page):
                    return False, t("base.layout.extra_blank", lang, page=page)
            want = _words(base_pdf, page)
            if len(want) != len(got):
                return False, t("base.layout.page_words", lang,
                                page=page, want=len(want), got=len(got))
            for (x, y, word), (x2, y2, word2) in zip(want, got):
                if word != word2 or abs(float(x) - float(x2)) > _TOL \
                        or abs(float(y) - float(y2)) > _TOL:
                    return False, t("base.layout.page_position", lang, page=page, word=word)
        return True, ""
    finally:
        for pdf in (base_pdf, out_pdf):
            pdf.unlink(missing_ok=True)
        if origin_pdf is not None:
            origin_pdf.unlink(missing_ok=True)


def _pdf_document(pdf: Path):
    """PDF 读取统一走 pypdfium2。

    它就是 PDF 图转位图已经在用的依赖，不再要求用户另外 `brew install poppler`。
    只换了读取器，Word 仍然是渲染器——页面验真依旧只在 macOS + Word 上做。
    """
    import pypdfium2 as pdfium

    return pdfium.PdfDocument(str(pdf))


def _text_of(page_obj) -> str:
    textpage = page_obj.get_textpage()
    try:
        return textpage.get_text_range()
    finally:
        textpage.close()


def _page_texts(pdf: Path) -> list[str]:
    """每一页的纯文本（空白压掉），用来判断某个串是不是也长在前置件里。

    一份底模可能有几百页；整份只打开一次，不按页反复开 PDF。
    """
    doc = _pdf_document(pdf)
    try:
        texts = []
        for index in range(len(doc)):
            page_obj = doc[index]
            try:
                texts.append(re.sub(r"\s+", "", _text_of(page_obj)))
            finally:
                page_obj.close()
        return texts
    finally:
        doc.close()


def _first_page_with(pdf: Path, needle: str) -> int | None:
    if not needle:
        return None
    doc = _pdf_document(pdf)
    try:
        for index in range(len(doc)):
            page_obj = doc[index]
            try:
                if needle in re.sub(r"\s+", "", _text_of(page_obj)):
                    return index + 1
            finally:
                page_obj.close()
        return None
    finally:
        doc.close()


def _pages(pdf: Path) -> int:
    try:
        doc = _pdf_document(pdf)
    except Exception:
        return 0
    try:
        return len(doc)
    finally:
        doc.close()


def _words(pdf: Path, page: int) -> list[tuple[str, str, str]]:
    """逐词坐标：同一行的词按 x 排序。

    不要求与任何外部工具的切词完全一致——原件和产物都由这里切、都用 pypdfium2 读，
    判据是「两份 PDF 切出来是否逐词同位」。因此表头、CJK 连写这些 Poppler 与
    pypdfium2 切法不同的地方不会制造误报。
    """
    doc = _pdf_document(pdf)
    page_obj = doc[page - 1]
    try:
        textpage = page_obj.get_textpage()
        height = page_obj.get_height()
        try:
            words: list[list] = []
            current: list | None = None

            def flush() -> None:
                nonlocal current
                if current is not None:
                    words.append(current)
                    current = None

            for i in range(textpage.count_chars()):
                ch = textpage.get_text_range(i, 1)
                if not ch or ch.isspace():
                    flush()
                    continue
                left, bottom, right, top = textpage.get_charbox(i)
                # PDF 坐标原点在左下，`pdftotext -bbox` 与人的直觉都是左上。
                x0, y0 = left, height - top
                x1, y1 = right, height - bottom
                if current is None:
                    current = [ch, x0, y0, x1, y1]
                else:
                    current[0] += ch
                    current[1] = min(current[1], x0)
                    current[2] = min(current[2], y0)
                    current[3] = max(current[3], x1)
                    current[4] = max(current[4], y1)
            flush()
        finally:
            textpage.close()
    finally:
        page_obj.close()
        doc.close()

    words.sort(key=lambda w: (round(w[2], 1), w[1]))
    return [(f"{w[1]:.3f}", f"{w[2]:.3f}", w[0]) for w in words]


BODY_COMPAT_MODE = "15"


def _compat_mode(path: Path) -> str:
    """settings.xml 里的 Word 兼容模式（compatSetting compatibilityMode）；读不到返回空串。"""
    try:
        with zipfile.ZipFile(path) as z:
            root = etree.fromstring(z.read("word/settings.xml"))
    except (OSError, KeyError, zipfile.BadZipFile, etree.XMLSyntaxError):
        return ""
    return _compat_mode_element(root)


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
