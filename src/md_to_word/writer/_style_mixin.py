"""样式解析、继承链测量与 OOXML 属性复制。"""

from __future__ import annotations

import copy

from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn

from md_to_word.template.core import (
    _PPR_ORDER,
    _RPR_ORDER,
    _STYLE_ORDER,
    ensure_ordered_child,
)
from md_to_word.writer._common import _escape


def _copy_prop(parent, source, order) -> None:
    """把 source 拷进 parent，按 OOXML schema 顺序落位（顺序错了 Word 会整条忽略）。"""
    tag = source.tag.rsplit("}", 1)[-1]
    parent.replace(ensure_ordered_child(parent, tag, order), copy.deepcopy(source))


def _fill_props(target, source) -> None:
    """只补 target 上缺的属性：行内格式（加粗、斜体）写在 run 上，比样式更具体，不能盖。"""
    for child in source:
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "rStyle" or target.find(qn(f"w:{tag}")) is not None:
            continue
        _copy_prop(target, child, _RPR_ORDER)


class StyleMixin:
    """样式查找/缓存、继承属性和版式测量。"""

    def _body_text_style(self):
        return self._style_object("Body Text") or self._style_object("Normal")

    def _body_text_font_size_pt(self) -> float:
        """公式段落实际继承的字号：样式链 → docDefaults，而不是反过来（结果缓存）。"""
        if self._body_font_pt_cache is not None:
            return self._body_font_pt_cache
        pt = self._measure_body_text_font_size_pt()
        self._body_font_pt_cache = pt
        return pt

    def _measure_body_text_font_size_pt(self) -> float:
        style = self._body_text_style()
        seen: set[int] = set()
        while style is not None and id(style) not in seen:
            seen.add(id(style))
            size = style.font.size
            if size is not None:
                return float(size.pt)
            style = style.base_style
        sz = self.docx.styles.element.find(f".//{qn('w:docDefaults')}//{qn('w:sz')}")
        if sz is not None:
            val = sz.get(qn("w:val"))
            if val and val.isdigit():
                return int(val) / 2.0
        return 11.0

    @staticmethod
    def _number_width_em(text: str) -> float:
        """编号文本的近似 advance width（em）。

        编号只有数字、括号和少量 CJK 前缀，逐字符分类比“字符数 × 0.55”可靠：
        全角括号和中文是 1em，数字/字母约 0.55em，半角标点约 0.35em。
        """
        total = 0.0
        for ch in text:
            if ch in "  ":
                total += 0.25
            elif ord(ch) > 0x2E80:
                total += 1.0
            elif ch.isdigit() or ch.isalpha():
                total += 0.55
            elif ch in "()[]{}.,:;'-–—":
                total += 0.35
            else:
                total += 0.6
        return total

    def _widest_number_em(self) -> float:
        """全文最宽编号（em）：编号预扫后不变，算一次缓存（曾 O(n²)）。"""
        if self._widest_eq_em is None:
            self._widest_eq_em = max(
                (self._number_width_em(self._render_eq_number(*parts))
                 for parts in self._eq_numbers.values()),
                default=1.5,
            )
        return self._widest_eq_em

    def _equation_number_cell_twips(self, content_width_twips: int) -> int:
        """右列编号的宽度：取全文最宽编号，再加半字呼吸位。"""
        font_pt = self._body_text_font_size_pt()
        widest = self._widest_number_em()
        cell = int(round((widest + 1.0) * font_pt * 20))
        cell = max(cell, int(round(1.5 * font_pt * 20)))
        return min(cell, max(1, content_width_twips // 3))

    def _effective_body_spacing(self):
        """Body Text 实际生效的段距元素（结果缓存；元素对象只读不写，共享安全）。"""
        if self._body_spacing_cached:
            return self._body_spacing_cache
        self._body_spacing_cache = self._measure_body_spacing()
        self._body_spacing_cached = True
        return self._body_spacing_cache

    def _measure_body_spacing(self):
        """样式链上的第一处 spacing，找不到才看 docDefaults。"""
        style = self._body_text_style()
        seen: set[int] = set()
        while style is not None and id(style) not in seen:
            seen.add(id(style))
            ppr = style.element.find(qn("w:pPr"))
            spacing = ppr.find(qn("w:spacing")) if ppr is not None else None
            if spacing is not None and spacing.get(qn("w:line")) is not None:
                return spacing
            style = style.base_style
        return self.docx.styles.element.find(
            f".//{qn('w:docDefaults')}//{qn('w:pPrDefault')}//{qn('w:pPr')}/{qn('w:spacing')}"
        )

    def _relax_ppr_line_spacing(self, pPr) -> None:
        source = self._effective_body_spacing()
        if source is None or source.get(qn("w:lineRule")) != "exact":
            return
        spacing = ensure_ordered_child(pPr, "spacing", _PPR_ORDER)
        spacing.set(qn("w:line"), source.get(qn("w:line")))
        spacing.set(qn("w:lineRule"), "atLeast")

    def _paragraph_style_xml(self) -> str:
        style = self._body_text_style()
        if style is None:
            return ""
        return f'<w:pStyle w:val="{_escape(style.style_id)}"/>'

    def _ensure_unlisted_heading_style(self, level: int) -> str:
        """创建或复用 `UnlistedHeading{level}`：外观复制自 `Heading {level}`，大纲级别钉死 9（不入目录）。"""
        name = f"UnlistedHeading{level}"
        if self._style_object(name) is not None:
            return name
        st = self.docx.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        src = self._style_object(f"Heading {level}")
        normal = self._style_object("Normal")
        if normal is not None:
            st.base_style = normal
        chain = []
        cur = src
        seen: set[int] = set()
        while cur is not None and id(cur) not in seen:
            seen.add(id(cur))
            if normal is not None and cur.style_id == normal.style_id:
                break
            chain.append(cur)
            cur = cur.base_style
        dst_ppr = ensure_ordered_child(st.element, "pPr", _STYLE_ORDER)
        dst_rpr = ensure_ordered_child(st.element, "rPr", _STYLE_ORDER)
        for node in reversed(chain):
            src_ppr = node.element.find(qn("w:pPr"))
            if src_ppr is not None:
                for child in src_ppr:
                    tag = child.tag.rsplit("}", 1)[-1]
                    if tag in ("pStyle", "numPr", "sectPr", "outlineLvl"):
                        continue
                    _copy_prop(dst_ppr, child, _PPR_ORDER)
            src_rpr = node.element.find(qn("w:rPr"))
            if src_rpr is not None:
                for child in src_rpr:
                    tag = child.tag.rsplit("}", 1)[-1]
                    if tag == "rStyle":
                        continue
                    _copy_prop(dst_rpr, child, _RPR_ORDER)
        ensure_ordered_child(dst_ppr, "outlineLvl", _PPR_ORDER).set(qn("w:val"), "9")
        self._style_objects = None
        self._style_names = None
        return name

    def _adopt_style(self, paragraph, style_name: str) -> None:
        """把某个样式的段落/字符属性抄成这一段的直接格式。

        只给显式声明「加入页眉 / join-header」的标题用：结构必须是 Heading 1
        （页眉的 STYLEREF 认样式名），外观又由格式文件里那一行决定，两者只能用
        「结构 + 直接格式」叠起来表达。在标准 Word 目录域（TOC \\o \\u）下，
        Heading 1 按大纲级别自动进入一级目录。
        """
        style = self._style_object(style_name)
        if style is None:
            return
        source = style.element
        source_ppr = source.find(qn("w:pPr"))
        source_rpr = source.find(qn("w:rPr"))
        ppr = paragraph._p.get_or_add_pPr()
        if source_ppr is not None:
            for child in source_ppr:
                tag = child.tag.rsplit("}", 1)[-1]
                if tag in ("pStyle", "numPr", "sectPr", "outlineLvl"):
                    continue
                _copy_prop(ppr, child, _PPR_ORDER)
        # 若 Heading 1 上有切换/边框/彩色等目标样式未声明的属性，显式写关闭覆盖，避免静默继承
        heading1 = self._style_object("Heading 1")
        h_rpr = heading1.element.find(qn("w:rPr")) if heading1 is not None else None
        if heading1 is not None:
            h_ppr = heading1.element.find(qn("w:pPr"))
            if h_ppr is not None:
                for toggle in ("keepNext", "keepLines", "pageBreakBefore"):
                    if h_ppr.find(qn(f"w:{toggle}")) is not None and (
                        source_ppr is None or source_ppr.find(qn(f"w:{toggle}")) is None
                    ):
                        ensure_ordered_child(ppr, toggle, _PPR_ORDER).set(qn("w:val"), "0")
                if h_ppr.find(qn("w:pBdr")) is not None and (
                    source_ppr is None or source_ppr.find(qn("w:pBdr")) is None
                ):
                    bdr = ensure_ordered_child(ppr, "pBdr", _PPR_ORDER)
                    if bdr.find(qn("w:bottom")) is None:
                        bdr.append(parse_xml(f'<w:bottom {nsdecls("w")} w:val="none"/>'))
        h_color = h_rpr.find(qn("w:color")) if h_rpr is not None else None
        need_auto_color = (
            h_color is not None
            and h_color.get(qn("w:val")) not in (None, "000000", "auto")
            and (source_rpr is None or source_rpr.find(qn("w:color")) is None)
        )
        if need_auto_color:
            p_rpr = ensure_ordered_child(ppr, "rPr", _PPR_ORDER)
            if p_rpr.find(qn("w:color")) is None:
                _copy_prop(p_rpr, parse_xml(f'<w:color {nsdecls("w")} w:val="auto"/>'), _RPR_ORDER)
        if source_rpr is not None:
            _fill_props(ensure_ordered_child(ppr, "rPr", _PPR_ORDER), source_rpr)
            for run in paragraph.runs:
                r_rpr = run._r.get_or_add_rPr()
                _fill_props(r_rpr, source_rpr)
                if need_auto_color and r_rpr.find(qn("w:color")) is None:
                    _copy_prop(r_rpr, parse_xml(f'<w:color {nsdecls("w")} w:val="auto"/>'), _RPR_ORDER)

    def _style_object(self, name: str):
        """样式名或 styleId → 样式对象；比对不分大小写。

        Word 内置样式名常是小写（`heading 1`），格式词表的正典名又可能与实际样式名不同
        （`SourceCode` 在底模里的名字是 `Source Code`，styleId 才是 `SourceCode`）。
        名称与 styleId 都可查，两种情况才不会把存在的样式判成缺失。
        """
        if self._style_objects is None:
            self._style_objects = {}
            for style in self.docx.styles:
                self._style_objects.setdefault(style.name.casefold(), style)
                self._style_objects.setdefault(style.style_id.casefold(), style)
        return self._style_objects.get(name.casefold())

    def _style_name(self, name: str) -> str | None:
        """样式名或 styleId → 实际样式名（没有就返回 None，不静默套用别的样式）。"""
        if self._style_names is None:
            self._style_names = {}
            for style in self.docx.styles:
                self._style_names.setdefault(style.name.casefold(), style.name)
                self._style_names.setdefault(style.style_id.casefold(), style.name)
        return self._style_names.get(name.casefold())

    def _style_ref(self, name: str) -> str:
        """样式名或 styleId → 该样式在本 docx 里的**名字**。

        `add_paragraph(style=…)` 按名字查；传 styleId（如 `SourceCode`）时 python-docx
        会退回按 id 查并发一条弃用警告。这里先换成名字，调用处不刷警告。
        """
        return self._style_name(name) or name
