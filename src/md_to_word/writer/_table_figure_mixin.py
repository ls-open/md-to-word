"""表格、题注联动、图片嵌入与 PDF 图栅格化。"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from docx.image.exceptions import (
    InvalidImageStreamError,
    UnexpectedEndOfFileError,
    UnrecognizedImageError,
)
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Emu

from md_to_word.i18n import t
from md_to_word.model.document import Block, Figure, Paragraph, Table
from md_to_word.spec.constants import TWIPS_PER_CM
from md_to_word.template.core import _PPR_ORDER, ensure_ordered_child
from md_to_word.utils.pdf_figure import PdfFigureError, is_pdf, rasterize
from md_to_word.writer._common import UnsupportedFeature, _ALIGN


class TableFigureMixin:
    """表格与图片的块写出、分页约束和版心钳制。"""

    def _table(self, block: Table) -> None:
        rows = len(block.rows) + (1 if block.header else 0)
        cols = len(block.header) if block.header else (len(block.rows[0]) if block.rows else 0)
        if not rows or not cols:
            # 读取器正常不会产空表；静默跳过等于丢内容，必须抛错（见文件头）。
            raise UnsupportedFeature(
                t("writer.empty_table", self.lang)
            )
        self._separate_from_previous_table()
        table = self.docx.add_table(rows=rows, cols=cols)
        table_obj = self._style_object("Table")
        if table_obj is None:
            raise UnsupportedFeature(
                t("writer.style_missing", self.lang, style="Table")
            )
        table.style = table_obj
        table.autofit = block.widths is None

        cell_style = self._style_name("Compact")
        data = ([block.header] if block.header else []) + block.rows
        for r, row in enumerate(data):
            for c, cell_inlines in enumerate(row):
                if c >= cols:
                    break
                cell = table.cell(r, c)
                paragraph = cell.paragraphs[0]
                if cell_style:
                    paragraph.style = self._style_object(cell_style)
                # 只有分隔行真的写了冒号才写对齐：`|---|` 是不表态，段落对齐留给
                # 「紧凑：」样式行。写死一个 left 会盖掉样式里的「居中」。
                if block.alignments and c < len(block.alignments):
                    align = _ALIGN.get(block.alignments[c])
                    if align is not None:
                        paragraph.alignment = align
                self.inlines(paragraph, cell_inlines)
        if self.no_row_split:
            for row in table.rows:
                trPr = row._tr.get_or_add_trPr()
                if trPr.find(qn("w:cantSplit")) is None:
                    trPr.append(trPr.makeelement(qn("w:cantSplit"), {}))
        if block.header and self.repeat_header:
            self._mark_header_row(table)
        if block.widths:
            self._apply_column_widths(table, block.widths)
        self._table_gap_pending = self.table_space_after > 0

    def _keep_table_with_note(self) -> None:
        """表注紧跟表格时，让最后一行与表注同页；否则表注会孤零零掉到下一页页首。"""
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

    def _apply_column_widths(self, table, widths: list[float]) -> None:
        """分隔行短横线长短 → 列宽比例，按版心铺开。

        `gridCol`、`tblW`、每格的 `tcW` 三处都要写：Word 以 `tcW` 为准、`gridCol` 决定
        网格，`tblLayout=fixed` 不钉住的话存盘时会被重算——少写一处，列宽等于没设。
        作者没写长短差异时走 `autofit=True`，一列都不动，由内容自己决定。
        """
        share = [max(float(w), 1.0) for w in widths]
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

        for row in table.rows:
            for cell, width in zip(row.cells, twips):
                cell.width = Emu(width * 635)  # 1 twip = 635 EMU

    def _mark_header_row(self, table) -> None:
        """表头行跨页重复：`w:tblHeader`。python-docx 没有这项 API，直接写 XML。"""
        from docx.oxml.ns import qn

        tr = table.rows[0]._tr
        trPr = tr.get_or_add_trPr()
        if trPr.find(qn("w:tblHeader")) is None:
            el = trPr.makeelement(qn("w:tblHeader"), {})
            trPr.append(el)

    def _keep_caption_with_figure(self, blocks: list[Block], index: int) -> None:
        """题注与图表必须同页。

        Word 只有「与下段同页」一个方向，所以只给这一对里的前一件补。表格在上、题注在下
        做不到——keepNext 挂不到表格最后一行，工具不假装做到了。
        """
        here = self._last_paragraph
        if here is None or index + 1 >= len(blocks):
            return

        def is_figure(node: Block) -> bool:
            return isinstance(node, Figure)

        def is_table(node: Block) -> bool:
            return isinstance(node, Table)

        def is_caption(node: Block) -> bool:
            return isinstance(node, Paragraph) and node.style in ("Image Caption", "Table Caption")

        this, nxt = blocks[index], blocks[index + 1]
        is_pair = (
            (is_figure(this) and is_caption(nxt))
            or (is_caption(this) and (is_figure(nxt) or is_table(nxt)))
        )
        if not is_pair:
            return
        ppr = here._p.get_or_add_pPr()
        if ppr.find(qn("w:keepNext")) is None:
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
            self._embed(paragraph.add_run(), path, width, block.alt)
            return
        # Word 只放得下位图，PDF 里的矢量得先渲染成像素。渲染的临时文件
        # 用完即删：python-docx 在这一步已经把字节读进包里了。
        try:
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
        """绝对宽度按厘米钳制；百分比按**实际版心**换算后再钳。

        百分比不能在读取稿件时换算：版心由格式文件的纸张、页边距与装订线决定。
        """
        limit = self._content_width_cm()
        if width_percent is not None:
            if limit is None or width_percent <= 0:
                return None
            return min(limit, limit * width_percent / 100.0)
        return self._clamp(width_cm, limit)

    def _content_width_cm(self) -> Optional[float]:
        # 图片与表格必须用同一个版心：以前图片取 `sections[0]`（可能是封面），
        # 表格取末节（正文），灌入多节底模后两张图的钳位基准会不一样。
        limit_cm = self._content_width_twips() / TWIPS_PER_CM
        return limit_cm if limit_cm > 0 else None

    def _clamp(
        self, width_cm: Optional[float], limit: Optional[float] = None,
    ) -> Optional[float]:
        """超出版心的宽度钳到版心：手册承诺过这一条，不钳就是图和正文对不齐、右侧被裁。"""
        if limit is None:
            limit = self._content_width_cm()
        if limit is None:
            return width_cm
        return limit if width_cm is None or width_cm > limit else width_cm

    def _embed(self, run, path: Path, width_cm: Optional[float], alt: str = "") -> None:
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
