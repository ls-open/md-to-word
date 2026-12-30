"""表格、题注联动、图片嵌入与 PDF 图栅格化。"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Optional

from docx.image.exceptions import (
    InvalidImageStreamError,
    UnexpectedEndOfFileError,
    UnrecognizedImageError,
)
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Emu

from md_to_word.i18n import t
from md_to_word.model.document import Block, Figure, Paragraph, Table
from md_to_word.spec.constants import TWIPS_PER_CM
from md_to_word.template.core import (
    _PPR_ORDER, _RPR_ORDER, _STYLE_ORDER, _TCPR_ORDER, ensure_ordered_child,
)
from md_to_word.utils.image_syntax import resolve_figure_width_cm
from md_to_word.utils.pdf_figure import PdfFigureError, is_pdf, page_size_pt, rasterize
from md_to_word.writer._common import UnsupportedFeature, _ALIGN

_MAX_KEEP_SPAN_GROUP_ROWS = 12


class TableFigureMixin:
    """表格与图片的块写出、分页约束和版心边界检查。"""

    def _table(self, block: Table) -> None:
        data = [*block.header, *block.rows]
        rows = len(data)
        cols = len(data[0]) if data else 0
        if not rows or not cols:
            # 读取器正常不会产空表；静默跳过等于丢内容，必须抛错（见文件头）。
            raise UnsupportedFeature(
                t("writer.empty_table", self.lang)
            )
        for r, row in enumerate(data):
            if len(row) != cols:
                raise UnsupportedFeature(t(
                    "writer.table_shape", self.lang,
                    row=r + 1, expect=cols, actual=len(row),
                ))
            for c, anchor in enumerate(row):
                if anchor is not None and (
                    r + anchor.rowspan > rows or c + anchor.colspan > cols
                ):
                    raise UnsupportedFeature(t(
                        "writer.table_shape", self.lang,
                        row=r + 1, expect=cols, actual=len(row),
                    ))
        self._separate_from_previous_table()
        table = self.docx.add_table(rows=rows, cols=cols)
        table_obj = self._style_object("Table")
        if table_obj is None:
            raise UnsupportedFeature(
                t("writer.style_missing", self.lang, style="Table")
            )
        table.style = table_obj
        table.autofit = block.widths is None
        merged_vertical_align = self._table_vertical_alignment(table_obj)
        if not block.header:
            # Word 的 firstRow 条件格式来自 tblLook；无表头表格不能把第一行正文
            # 误排成表头，也不能把第一行标成跨页重复。
            look = table._tbl.tblPr.find(qn("w:tblLook"))
            if look is not None:
                look.set(qn("w:firstRow"), "0")
                try:
                    look.set(qn("w:val"), f"{int(look.get(qn('w:val'), '0'), 16) & ~0x20:04X}")
                except ValueError:
                    pass

        cell_style = self._style_name("Compact")
        # Word 只有 firstRow 条件格式，不能覆盖第二行起的表头。多行表头出现时，
        # 从该条件格式临时派生内部段落样式，保证每一行表头都与「表头：」一致。
        header_style = (
            self._ensure_multi_header_style() if len(block.header) > 1 else None
        )
        for r, row in enumerate(data):
            is_header = r < len(block.header)
            for c, anchor in enumerate(row):
                if anchor is None:
                    continue
                cell = table.cell(r, c)
                merged = anchor.rowspan > 1 or anchor.colspan > 1
                if merged:
                    cell = cell.merge(table.cell(
                        r + anchor.rowspan - 1, c + anchor.colspan - 1,
                    ))
                    # python-docx 会把合并区域内每个占位段落一起留下；清空后只写一次
                    # 锚点内容，避免出现重复文字或看不见的空行。
                    cell._tc.clear_content()
                    paragraph = cell.add_paragraph()
                    if merged_vertical_align:
                        # Word 不会把 Table 样式 wholeTable 的垂直对齐带进合并锚点；
                        # 不直接写 tcPr，跨行文字会贴在第一行顶部。
                        tc_pr = cell._tc.get_or_add_tcPr()
                        align_el = ensure_ordered_child(tc_pr, "vAlign", _TCPR_ORDER)
                        align_el.set(qn("w:val"), merged_vertical_align)
                else:
                    paragraph = cell.paragraphs[0]
                wanted_style = header_style if is_header and header_style else cell_style
                if wanted_style:
                    paragraph.style = self._style_object(wanted_style)
                # 只有分隔行真的写了冒号才写对齐：`|---|` 是不表态，段落对齐留给
                # 「紧凑：」样式行。写死一个 left 会盖掉样式里的「居中」。
                if block.alignments and c < len(block.alignments):
                    align = _ALIGN.get(block.alignments[c])
                    if align is not None:
                        paragraph.alignment = align
                self.inlines(paragraph, anchor.inlines)
        if self.no_row_split:
            for row in table.rows:
                trPr = row._tr.get_or_add_trPr()
                if trPr.find(qn("w:cantSplit")) is None:
                    trPr.append(trPr.makeelement(qn("w:cantSplit"), {}))
        if block.header and self.repeat_header:
            self._mark_header_rows(table, len(block.header))
        if block.widths:
            self._apply_column_widths(table, block)
        if len(block.header) > 1:
            self._apply_multi_header_border(table, block)
        self._keep_vertical_span_groups(table, block)
        self._table_gap_pending = self.table_space_after > 0

    def _keep_table_with_note(self) -> None:
        """表注紧跟表格时，让最后一行与表注同页；否则表注会孤零零掉到下一页页首。"""
        self._keep_last_table_row_with_next()

    def _keep_last_table_row_with_next(self) -> None:
        """让表格最后一行的所有单元格与紧随其后的段落留在同一页。"""
        if not self.docx.tables:
            return
        table = self.docx.tables[-1]
        if not table.rows:
            return
        for cell in table.rows[-1].cells:
            for paragraph in cell.paragraphs:
                ensure_ordered_child(
                    paragraph._p.get_or_add_pPr(), "keepNext", _PPR_ORDER,
                )

    def _flush_table_gap(self) -> None:
        """表格之后垫一个定高空段落。

        表格在 Word 里没有段前段后：留白只能靠一个空段落撑，`lineRule=exact` 让它与字号
        无关，高度就是声明的那几磅。表注属于表格，垫片落在它之后（见 `_is_table_note`）。
        """
        self._table_gap_pending = False
        self._insert_before_sectpr(parse_xml(
            f'<w:p {nsdecls("w")}><w:pPr><w:spacing w:before="0" w:after="0" '
            f'w:line="{int(round(self.table_space_after * 20))}" w:lineRule="exact"/>'
            f'<w:rPr><w:sz w:val="2"/></w:rPr></w:pPr></w:p>'
        ))

    def _separate_from_previous_table(self) -> None:
        """两张表紧挨着时垫一个空段落。

        OOXML 没有「两张相邻的表」：`</w:tbl><w:tbl>` 在 Word 里会被并成一张——第二张的
        表头、题注、独立编号全部跟着错位，而且不报错。中间隔一个 1 磅的空段落就分得开，
        高度可以忽略。
        """
        body = self.docx.element.body
        sectpr = self._body_sectpr()
        # 只看 sectPr 的前一个元素；遍历整个 body 的代价是「表数 × 段落数」
        last = sectpr.getprevious() if sectpr is not None else (body[-1] if len(body) else None)
        if last is None or last.tag != qn("w:tbl"):
            return
        self._insert_before_sectpr(
            parse_xml(
                f'<w:p {nsdecls("w")}><w:pPr><w:spacing w:before="0" w:after="0" '
                f'w:line="240" w:lineRule="auto"/><w:rPr><w:sz w:val="2"/></w:rPr></w:pPr></w:p>'
            )
        )

    def _apply_column_widths(self, table, block: Table) -> None:
        """分隔行短横线长短 → 列宽比例，按版心铺开。

        `gridCol`、`tblW`、每格的 `tcW` 三处都要写：Word 以 `tcW` 为准、`gridCol` 决定
        网格，`tblLayout=fixed` 不钉住的话存盘时会被重算——少写一处，列宽等于没设。
        作者没写长短差异时走 `autofit=True`，一列都不动，由内容自己决定。
        """
        share = [max(float(w), 1.0) for w in (block.widths or [])]
        total_share = sum(share)
        total = self._content_width_twips()
        twips = [int(round(total * x / total_share)) for x in share]

        grid = table._tbl.tblGrid
        for col, width in zip(grid.findall(qn("w:gridCol")), twips):
            col.set(qn("w:w"), str(width))

        table.autofit = False  # → w:tblLayout type=fixed
        tbl_pr = table._tbl.tblPr
        tbl_w = tbl_pr.find(qn("w:tblW"))
        if tbl_w is None:
            tbl_w = parse_xml(f'<w:tblW {nsdecls("w")}/>')
            tbl_pr.append(tbl_w)
        tbl_w.set(qn("w:type"), "dxa")
        tbl_w.set(qn("w:w"), str(total))

        for r, row in enumerate([*block.header, *block.rows]):
            for c, anchor in enumerate(row):
                if anchor is None:
                    continue
                # `row.cells` 对合并区域会重复返回锚点，必须按模型里的逻辑列求和。
                width = sum(twips[c:c + anchor.colspan])
                table.cell(r, c).width = Emu(width * 635)  # 1 twip = 635 EMU

    def _mark_header_rows(self, table, count: int) -> None:
        """表头行跨页重复：`w:tblHeader`。python-docx 没有这项 API，直接写 XML。"""
        for row in table.rows[:count]:
            trPr = row._tr.get_or_add_trPr()
            if trPr.find(qn("w:tblHeader")) is None:
                el = trPr.makeelement(qn("w:tblHeader"), {})
                trPr.append(el)

    def _keep_vertical_span_groups(self, table, block: Table) -> None:
        """让常规长度的纵向合并组尽量落在同一页。

        Word 的 `cantSplit` 只保护单行，不保护跨行合并组。给组内非末行的段落加
        `keepNext` 后，Word 会把该组作为一个分页单元；超过 12 行的超长组不强制，
        否则会把远超一页的内容挤在一起并制造空白页。
        """
        body_start = len(block.header)
        logical_rows = [*block.header, *block.rows]
        for r in range(body_start, len(logical_rows)):
            for anchor in logical_rows[r]:
                if anchor is None or anchor.rowspan <= 1:
                    continue
                if anchor.rowspan > _MAX_KEEP_SPAN_GROUP_ROWS:
                    continue
                for rr in range(r, r + anchor.rowspan - 1):
                    for p in table.rows[rr]._tr.iter(qn("w:p")):
                        ensure_ordered_child(p.get_or_add_pPr(), "keepNext", _PPR_ORDER)

    @staticmethod
    def _table_vertical_alignment(table_style) -> str | None:
        """取 Table 样式 wholeTable 条件区声明的单元格垂直对齐。"""
        for conditional in table_style.element.findall(qn("w:tblStylePr")):
            if conditional.get(qn("w:type")) != "wholeTable":
                continue
            align_el = conditional.find(
                f"{qn('w:tcPr')}/{qn('w:vAlign')}"
            )
            if align_el is not None:
                return align_el.get(qn("w:val"))
        return None

    def _ensure_multi_header_style(self) -> str | None:
        """把模板里的 firstRow 条件格式复制为多行表头可用的内部段落样式。

        只在稿件真的出现多行表头时创建，普通导出不增加任何样式节点。
        """
        existing = self._style_name("Table Header Cell")
        if existing:
            return existing
        table_style = self._style_object("Table")
        if table_style is None:
            return None
        first_row = None
        for conditional in table_style.element.findall(qn("w:tblStylePr")):
            if conditional.get(qn("w:type")) == "firstRow":
                first_row = conditional
                break
        if first_row is None:
            return None

        style = self.docx.styles.add_style("Table Header Cell", WD_STYLE_TYPE.PARAGRAPH)
        base = self._style_object("Compact") or self._style_object("Normal")
        if base is not None:
            style.base_style = base
        from md_to_word.writer._style_mixin import _copy_prop

        dst_ppr = ensure_ordered_child(style.element, "pPr", _STYLE_ORDER)
        src_ppr = first_row.find(qn("w:pPr"))
        if src_ppr is not None:
            for child in src_ppr:
                _copy_prop(dst_ppr, child, _PPR_ORDER)
        dst_rpr = ensure_ordered_child(style.element, "rPr", _STYLE_ORDER)
        src_rpr = first_row.find(qn("w:rPr"))
        if src_rpr is not None:
            for child in src_rpr:
                _copy_prop(dst_rpr, child, _RPR_ORDER)
        self._style_names = None
        self._style_objects = None
        return self._style_name("Table Header Cell")

    def _apply_multi_header_border(self, table, block: Table) -> None:
        """多行表头时把三线表的表头下线放到最后一个表头行。

        Word 的 `firstRow` 条件格式只认识第一行；直接把同一条底线写到跨到表头
        边界的锚点单元格，并对在表头内部结束的单元格显式清掉底线。
        """
        style = self._style_object("Table")
        if style is None:
            return
        bottom = None
        for conditional in style.element.findall(qn("w:tblStylePr")):
            if conditional.get(qn("w:type")) == "firstRow":
                bottom = conditional.find(
                    f"{qn('w:tcPr')}/{qn('w:tcBorders')}/{qn('w:bottom')}"
                )
                break
        if bottom is None:
            return
        header_end = len(block.header)
        for r, row in enumerate(block.header):
            for c, anchor in enumerate(row):
                if anchor is None:
                    continue
                ends_at_boundary = r + anchor.rowspan == header_end
                tc_pr = table.cell(r, c)._tc.get_or_add_tcPr()
                borders = tc_pr.find(qn("w:tcBorders"))
                if borders is None:
                    borders = parse_xml(f'<w:tcBorders {nsdecls("w")}/>')
                    # tcPr 子元素顺序：tcBorders 在 tcW/gridSpan/vMerge 之后。
                    insert_at = 0
                    order = ("cnfStyle", "tcW", "gridSpan", "hMerge", "vMerge")
                    for index, child in enumerate(tc_pr):
                        if child.tag.rsplit("}", 1)[-1] in order:
                            insert_at = index + 1
                    tc_pr.insert(insert_at, borders)
                old = borders.find(qn("w:bottom"))
                if old is not None:
                    borders.remove(old)
                if ends_at_boundary:
                    borders.append(copy.deepcopy(bottom))
                else:
                    borders.append(parse_xml(f'<w:bottom {nsdecls("w")} w:val="none"/>'))

    def _keep_caption_with_figure(self, blocks: list[Block], index: int) -> None:
        """题注与图表必须同页。

        Word 只有「与下段同页」一个方向：题注在上时给题注补；图在题注上时给图补。
        图片样式自带 keepNext，题注在图片上方时要关掉它，免得把后续正文也串进约束链。
        表格在上、题注在下时，把 keepNext 挂到最后一行单元格的段落上。
        """
        def is_figure(node: Block) -> bool:
            return isinstance(node, Figure)

        def is_table(node: Block) -> bool:
            return isinstance(node, Table)

        def is_caption(node: Block) -> bool:
            return isinstance(node, Paragraph) and node.style in ("Image Caption", "Table Caption")

        this = blocks[index]
        if is_table(this) and index + 1 < len(blocks) and is_caption(blocks[index + 1]):
            self._keep_last_table_row_with_next()
            return

        here = self._last_paragraph
        if here is None:
            return
        preceded_by_caption = (
            index > 0 and is_figure(this) and is_caption(blocks[index - 1])
        )
        if preceded_by_caption:
            # 题注在图片上方时，图片样式自带的 keepNext 会把它继续连到下一段正文。
            # 图高接近版心时，这条超长约束链会让 Word 把题注和图片拆到两页。
            ppr = here._p.get_or_add_pPr()
            ensure_ordered_child(ppr, "keepNext", _PPR_ORDER).set(qn("w:val"), "0")
        if index + 1 >= len(blocks):
            return

        nxt = blocks[index + 1]
        figure_above_caption = is_figure(this) and is_caption(nxt)
        caption_above_object = is_caption(this) and (is_figure(nxt) or is_table(nxt))
        if not (figure_above_caption or caption_above_object):
            return
        ppr = here._p.get_or_add_pPr()
        if figure_above_caption:
            # 图在题注上方：图必须与下段同页；若题注上下各有一条，则覆盖上一步的 val=0。
            ensure_ordered_child(ppr, "keepNext", _PPR_ORDER).attrib.pop(qn("w:val"), None)
        elif ppr.find(qn("w:keepNext")) is None:
            # pPr 的子元素顺序是 schema 强制的：keepNext 必须紧跟 pStyle，
            # 追加到末尾 Word 会整项忽略，题注照样能和图分页。
            ensure_ordered_child(ppr, "keepNext", _PPR_ORDER)

    def _figure(self, block: Figure) -> None:
        paragraph = self._new_paragraph("Captioned Figure")
        self._last_paragraph = paragraph
        # 稿里的路径相对稿件目录，不按进程 cwd 猜
        path = Path(block.path)
        if not path.is_absolute():
            path = self.base_dir / path
        width = self._figure_width(block.width_cm, block.width_percent)
        if not is_pdf(path):
            shape = self._embed(paragraph.add_run(), path, width, block.alt)
            self._guard_figure_size(shape.width.cm, shape.height.cm)
            return
        # Word 只放得下位图，PDF 里的矢量得先渲染成像素。渲染的临时文件
        # 用完即删：python-docx 在这一步已经把字节读进包里了。
        try:
            page_w, page_h = page_size_pt(path)
            target_width = width if width is not None else page_w * 2.54 / 72.0
            self._guard_figure_size(target_width, target_width * page_h / page_w)
            png = rasterize(path, width)
        except PdfFigureError as exc:
            raise UnsupportedFeature(t("writer.figure_pdf_failed", self.lang, path=path.name, err=exc)) from exc
        try:
            self._embed(paragraph.add_run(), png, width, block.alt)
        finally:
            png.unlink(missing_ok=True)

    def _figure_width(
        self, width_cm: Optional[float], width_percent: Optional[float],
    ) -> Optional[float]:
        """把声明的宽度换算为 cm；未声明返回 None，保留图片原始物理尺寸。

        百分比不能在读取稿件时换算：版心由格式文件的纸张、页边距与装订线决定。
        """
        width = resolve_figure_width_cm(width_cm, width_percent, self._content_width_cm())
        if width is not None and width <= 0:
            raise UnsupportedFeature(t("gate.image_width.non_positive", self.lang))
        return width

    def _content_width_cm(self) -> Optional[float]:
        # 图片与表格必须用同一个版心：以前图片取 `sections[0]`（可能是封面），
        # 表格取末节（正文），灌入多节底模后两张图的钳位基准会不一样。
        limit_cm = self._content_width_twips() / TWIPS_PER_CM
        return limit_cm if limit_cm > 0 else None

    def _guard_figure_size(self, width_cm: float, height_cm: float) -> None:
        """图片宽或高超过整块版心时拒绝导出，不替用户改尺寸。"""
        content_w = self._content_width_twips() / TWIPS_PER_CM
        available = self._content_height_twips() / TWIPS_PER_CM
        if available > 0 and height_cm > available + 0.001:
            max_width = min(content_w if content_w > 0 else width_cm,
                            width_cm * available / height_cm)
            raise UnsupportedFeature(t(
                "gate.image_height.over", self.lang,
                height=height_cm, limit=available, width=max_width,
            ))
        if content_w > 0 and width_cm > content_w + 0.001:
            raise UnsupportedFeature(t(
                "gate.image_width.over", self.lang,
                width=width_cm, content=content_w,
            ))

    def _embed(self, run, path: Path, width_cm: Optional[float], alt: str = ""):
        try:
            shape = (
                run.add_picture(str(path), width=Cm(width_cm))
                if width_cm
                else run.add_picture(str(path))
            )
        except (
            UnrecognizedImageError, InvalidImageStreamError,
            UnexpectedEndOfFileError, OSError,
        ) as exc:
            raise UnsupportedFeature(t(
                "writer.figure_unreadable", self.lang,
                path=path.name, err=type(exc).__name__,
            )) from exc
        if alt:
            shape._inline.docPr.set("descr", alt)
        return shape
