"""底模体检与按内容定位切点。

所有拒绝条件都在写文件之前确定。体检只拦确定会出事的特征，可疑但不致命的项只记提示；
按段落切分时，歧义、命中目录或缺少收尾分节符都明确拒绝，不猜用户意图。
"""

from __future__ import annotations

import copy
import posixpath
import re
import zipfile
from pathlib import Path
from typing import Any

from lxml import etree

from md_to_word.i18n import t
from md_to_word.utils.xml import parse_xml
from md_to_word.template.base_common import (
    W,
    BaseReport,
    BaseTemplateError,
    _match_text,
    _part_bytes,
    _rels_of,
)


def _inspect_base(
    path: Path, cover_sections: int | None, lang: str,
) -> BaseReport:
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

    root = parse_xml(document)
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
        protection = parse_xml(settings).find(W + "documentProtection")
        if protection is not None and protection.get(W + "enforcement") in ("1", "true"):
            report.notes.append(t("base.inspect.protection", lang))
    if any(n.tag == W + "commentReference" for n in root.iter()):
        report.notes.append(t("base.inspect.comments", lang))

    rels = _rels_of(path, "word/_rels/document.xml.rels")
    external = [rel for rel in rels if rel.get("TargetMode") == "External"]
    if external:
        # 这些是前置件自己的链接，原样保留才对——剥掉就违背了「封面一个字节不动」
        report.notes.append(t("base.inspect.external", lang, count=len(external)))
    return report


def inspect_base(
    path: Path, cover_sections: int | None = None, lang: str = "zh"
) -> BaseReport:
    """先体检再动手：改不了、验不了的文件，一开始就拒绝，不产出一个"大概能用"的。

    这里只拦**确定会出事**的特征。可疑但不致命的记进 notes，让人自己判断。
    `cover_sections` 给 None 时只做文件体检——按内容定位切点之前也得先知道这份
    文件读不读得了。
    """
    return _inspect_base(path, cover_sections, lang)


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
                root = parse_xml(z.read(member))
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
        root = parse_xml(z.read("word/document.xml"))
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
        root = parse_xml(z.read("word/document.xml"))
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
        root = parse_xml(z.read("word/document.xml"))
    return len(list(root.iter(W + "sectPr")))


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


def inspect_base_details(docx_path: Path | str, lang: str) -> dict[str, Any]:
    """Read-only base-template probe shared by the CLI and MCP entry points."""

    from docx import Document

    from md_to_word.template.base_settings import (
        BODY_COMPAT_MODE,
        _compat_mode,
        _east_asia_lang,
        _effective_even,
        _effective_mirror,
        _effective_punctuation,
    )

    path = Path(docx_path).expanduser().resolve()
    if not path.is_file():
        return {
            "ok": False, "path": str(path), "section_count": None,
            "sections": [], "blocking": [t(
                "pipeline.base_missing", lang, path=path,
            )], "notes": [],
            "compat_mode": None, "mirror_margins": None,
            "punctuation_compression": None, "odd_even_headers": None,
            "proofing_language": None,
        }

    report = inspect_base(path, lang=lang)
    compat = _compat_mode(path)
    mirror = punctuation = even = proofing = None
    if report.ok and compat != BODY_COMPAT_MODE:
        key = "base.compat_unknown" if not compat else "base.compat_mismatch"
        report.blocking.append(t(
            key, lang,
            base=compat or t("base.common.unset", lang),
            body=BODY_COMPAT_MODE,
        ))
    sections: list[str] = []
    count = None
    # 即使因兼容模式被判 blocking，只要文件还能打开，也把节数和文档级设置返回，
    # 用户才能一次改齐；真正读不了的在这里兜底成 notes。
    try:
        doc = Document(str(path))
        count = section_count(path)
        sections = section_outline(path, lang)
        mirror = _effective_mirror(doc.settings.element)
        punctuation = _effective_punctuation(doc.settings.element)
        even = _effective_even(doc.settings.element)
        proofing = _east_asia_lang(doc.styles.element)
    except Exception as exc:  # 结构坏到读不出节：体检已经给过原因，这里不重复抛
        report.notes.append(str(exc))
    return {
        "ok": report.ok,
        "path": str(path),
        "section_count": count,
        "sections": sections,
        "blocking": report.blocking,
        "notes": report.notes,
        "compat_mode": compat or None,
        "mirror_margins": mirror,
        "punctuation_compression": punctuation,
        "odd_even_headers": even,
        "proofing_language": proofing,
    }
