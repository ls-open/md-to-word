"""分节、页码起始判断与页眉页脚部件合成。"""

from __future__ import annotations

from typing import Optional

from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.section import Section
from lxml import etree

from md_to_word.model.document import SectionBreak
from md_to_word.preprocessor.markers import (
    new_section_sectpr,
    section_paragraph_xml,
    set_next_page,
    set_page_number,
)
from md_to_word.template.core import (
    _SECTPR_ORDER,
    content_width,
)
from md_to_word.utils.docx_decor import clear_decor_container, write_decor_container
from md_to_word.utils.ooxml_fields import contains_word_field, parse_word_fields
from md_to_word.writer._common import _DECOR_CONTAINERS


def _xml_has_page_field(blob: bytes) -> bool:
    """Whether a header/footer XML part contains a real PAGE field."""
    try:
        parsed = parse_word_fields(blob)
    except etree.XMLSyntaxError:
        return False
    return contains_word_field(parsed, "PAGE")


class SectionMixin:
    """节级版式状态、分节符和显式页眉页脚引用。"""

    def _content_width_twips(self) -> int:
        sect = self._body_sectpr()
        if sect is None:
            raise ValueError("正文缺少 w:sectPr，无法计算版心宽度")
        size = sect.find(qn("w:pgSz"))
        margins = sect.find(qn("w:pgMar"))
        try:
            width = int(size.get(qn("w:w")))
            return content_width(
                width,
                int(margins.get(qn("w:left"))),
                int(margins.get(qn("w:right"))),
                int(margins.get(qn("w:gutter")) or 0),
            )
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("正文 w:sectPr 缺少纸张或页边距，无法计算版心宽度") from exc

    def _content_height_twips(self) -> int:
        """正文可用高度：纸张高减上下页边距。"""
        sect = self._body_sectpr()
        if sect is None:
            raise ValueError("正文缺少 w:sectPr，无法计算版心高度")
        size = sect.find(qn("w:pgSz"))
        margins = sect.find(qn("w:pgMar"))
        try:
            height = int(size.get(qn("w:h")))
            return height - int(margins.get(qn("w:top"))) - int(margins.get(qn("w:bottom")))
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("正文 w:sectPr 缺少纸张或页边距，无法计算版心高度") from exc

    def _body_sectpr(self):
        body = self.docx.element.body
        # body 的 sectPr 固定在末尾，先看末位可免遍历
        if len(body) and body[-1].tag == qn("w:sectPr"):
            return body[-1]
        return body.find(qn("w:sectPr"))

    def _sect_prints_page_number(self, sect) -> bool:
        """这一节的页眉/页脚里真的有 PAGE 域吗？空引用不算在印页码。"""
        for tag in ("headerReference", "footerReference"):
            for ref in sect.findall(qn(f"w:{tag}")):
                rid = ref.get(qn("r:id"))
                part = self.docx.part.related_parts.get(rid) if rid else None
                if part is None:
                    continue
                if self._page_field_present(part.blob):
                    return True
        return False

    @staticmethod
    def _page_field_present(blob: bytes) -> bool:
        return _xml_has_page_field(blob)

    def _trailing_page_number(self) -> None:
        """末节的「起始」留不留：前面那节换了编号体系、或者根本不显示页码，才重新起编。

        格式文件的 `页码：阿拉伯 起始1` 落在末节。前面是前置件（小写罗马）时，正文确实
        要从 1 起，该留；前面同样是阿拉伯序号（正文之后接参考文献）时，再起编就成了
        「参考文献从 1 开始」，作者没这么说过，这时才删。
        """
        sects = list(self.docx.element.body.iter(qn("w:sectPr")))
        if len(sects) < 2:
            return
        prev, last = sects[-2], sects[-1]
        pg = last.find(qn("w:pgNumType"))
        if pg is None or pg.get(qn("w:start")) is None:
            return
        prev_pg = prev.find(qn("w:pgNumType"))
        prev_fmt = (None if prev_pg is None else prev_pg.get(qn("w:fmt"))) or "decimal"
        last_fmt = pg.get(qn("w:fmt")) or "decimal"
        # 只有前一节真的在印页码、且格式相同，才接着编；空页脚引用不等于在印页码。
        if prev_fmt == last_fmt and self._sect_prints_page_number(prev):
            del pg.attrib[qn("w:start")]

    def _insert_before_sectpr(self, element) -> None:
        """插到文末 sectPr 之前：body 的 sectPr 必须是最后一个子元素。"""
        body = self.docx.element.body
        sectpr = self._body_sectpr()
        if sectpr is not None:
            sectpr.addprevious(element)
        else:
            body.append(element)

    def _toc_depth(self) -> int:
        """目录收录到第几级：模板里声明了 目录一/二/三…级 就收到几级。

        声明与收录必须一致——要求文件写了「目录四级」，目录却只收到三级，
        用户会以为第四条样式没生效；反之声明没写到，多收的那级只能退回 Word 默认。
        模板里一条都没有时按 3 级（Word 的默认口径）。
        """
        names = {s.name.lower() for s in self.docx.styles}  # 内置样式名是小写 `toc 1`
        levels = [n for n in range(1, 6) if f"toc {n}" in names]
        return max(levels) if levels else 3

    def _section(self, block: SectionBreak) -> None:
        """分节符：给**它下面那一节**命名，并结束上面那一节。

        出现在文档最前面时只命名第一节，不落 sectPr——否则会先造出一个空节，
        封面或前置件就多出一页空白。
        """
        if not self._wrote_content:
            self._role = block.role
            self._saw_section = True
            return

        sect = new_section_sectpr(self._body_sectpr())
        self._apply_role(sect, self._role, page_numbers=True)
        self._ensure_explicit_decor(sect)
        set_next_page(sect)
        self._insert_before_sectpr(parse_xml(section_paragraph_xml(sect)))
        self._role = block.role
        self._saw_section = True

    def _finish_sections(self) -> None:
        """末节：它是最后一节，sectPr 在 body 末尾，没有分节符来收尾。"""
        if not self._saw_section:
            return
        body_sect = self._body_sectpr()
        role = self.section_roles.get(self._role) if self._role else None
        declared = bool(role and role.page_number)
        self._apply_role(body_sect, self._role, page_numbers=declared)
        self._ensure_explicit_decor(body_sect)
        if not declared:
            # 没声明编号的末节沿用格式文件的页码设置；「起始」是否保留按既有规则判断
            self._trailing_page_number()

    def _apply_role(self, sect, role_name: Optional[str], *, page_numbers: bool) -> None:
        """把节角色的页码与页眉页脚落到这个 sectPr 上。

        `page_numbers=False` 表示末节暂不动编号（交给 `_trailing_page_number` 判断）。
        """
        role = self.section_roles.get(role_name) if role_name else None
        if role is not None and role.page_number:
            fmt, start = role.page_number
            set_page_number(sect, fmt, start)
        elif page_numbers:
            # 没声明格式的节：沿用格式文件的页码格式，接着上一节编。
            set_page_number(sect, None, None)

        if role is None:
            return
        for kind, content in (("header", role.header), ("footer", role.footer)):
            if content is not None:
                self._replace_decor(sect, kind, role, content)

    def _decor_types(self, sect, kind: str) -> list[str]:
        tag = qn("w:headerReference") if kind == "header" else qn("w:footerReference")
        types = [ref.get(qn("w:type")) or "default" for ref in sect.findall(tag)]
        if types:
            return list(dict.fromkeys(types))
        types = ["default"]
        if self.docx.settings.odd_and_even_pages_header_footer:
            types.append("even")
        if sect.find(qn("w:titlePg")) is not None:
            types.append("first")
        return types

    def _replace_decor(self, sect, kind: str, role, content) -> None:
        """这一节换成角色自己的页眉/页脚部件，三种类型（默认/偶数页/首页）一起换。

        只换一部分会让偶数页仍用上一节的页眉。无用部件会被落到空部件，而不是删引用：
        OOXML 里删引用等于「沿用上一节」。
        """
        tag = qn("w:headerReference") if kind == "header" else qn("w:footerReference")
        types = self._decor_types(sect, kind)
        for ref in list(sect.findall(tag)):
            sect.remove(ref)
        for which in types:
            if content == []:
                key = ("empty", kind, which)
                self._put_decor(sect, kind, which, None, key)
            else:
                key = ("role", role.name, kind, which)
                self._put_decor(sect, kind, which, content, key)

    def _ensure_explicit_decor(self, sect) -> None:
        """每一节都带显式引用：前一节有页眉、这一节没写，不能靠继承拿到别人的。"""
        for kind in ("header", "footer"):
            tag = qn("w:headerReference") if kind == "header" else qn("w:footerReference")
            if sect.findall(tag):
                continue
            for which in self._decor_types(sect, kind):
                self._put_decor(sect, kind, which, None, ("empty", kind, which))

    def _put_decor(self, sect, kind: str, which: str, content, cache_key: tuple) -> None:
        """取得（或用缓存）一个页眉/页脚部件，并挂到这一节上。"""
        rid = self._decor_rids.get(cache_key)
        if rid is not None:
            self._attach_decor(sect, kind, which, rid)
            return
        attr = _DECOR_CONTAINERS[(kind, which)]
        container = getattr(Section(sect, self.docx.part), attr)
        container.is_linked_to_previous = False  # 建出这一节自己的部件
        if content is None:
            clear_decor_container(container)
        else:
            write_decor_container(container, content, "Header" if kind == "header" else "Footer")
        rid = self._decor_rid(sect, kind, which)
        self._decor_rids[cache_key] = rid

    @staticmethod
    def _insert_sect_ref(sect, ref) -> None:
        """按 CT_SectPr 顺序插入引用：所有 headerReference 在 footerReference 之前。"""
        tag = ref.tag.rsplit("}", 1)[-1]
        index = _SECTPR_ORDER.index(tag)
        for child in sect:
            name = child.tag.rsplit("}", 1)[-1]
            if name in _SECTPR_ORDER and _SECTPR_ORDER.index(name) > index:
                child.addprevious(ref)
                return
        sect.append(ref)

    @classmethod
    def _attach_decor(cls, sect, kind: str, which: str, rid: str) -> None:
        tag = "headerReference" if kind == "header" else "footerReference"
        ref = parse_xml(
            f'<w:{tag} {nsdecls("w", "r")} w:type="{which}" r:id="{rid}"/>'
        )
        cls._insert_sect_ref(sect, ref)

    @staticmethod
    def _decor_rid(sect, kind: str, which: str) -> str:
        tag = qn("w:headerReference") if kind == "header" else qn("w:footerReference")
        for ref in sect.findall(tag):
            if (ref.get(qn("w:type")) or "default") == which:
                return ref.get(qn("r:id"))
        raise KeyError(f"{kind}/{which} reference missing after creation")
