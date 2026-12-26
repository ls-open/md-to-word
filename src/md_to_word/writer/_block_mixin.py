"""块级模型分派、段落/列表/公式写出与文献表插入。"""

from __future__ import annotations

from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn

from md_to_word.i18n import t
from md_to_word.model.document import (
    Block,
    CodeBlock,
    Equation,
    Figure,
    Heading,
    ListBlock,
    MAX_LIST_LEVEL,
    PageBreak,
    Paragraph,
    Quote,
    SectionBreak,
    Table,
    Toc,
)
from md_to_word.preprocessor.markers import MarkerError, toc_xml
from md_to_word.template.core import _PPR_ORDER, ensure_ordered_child
from md_to_word.transform.mathml2omml import UnsupportedMath, latex_to_omml
from md_to_word.writer._common import (
    UnsupportedFeature,
    _LIST_HANGING_TWIPS,
    _LIST_STEP_TWIPS,
    _QUOTE_LEFT_TWIPS,
    _bookmark_name,
    _is_table_note,
    _snippet,
)


class BlockMixin:
    """按模型块分流，并写出段落、列表、公式、引用块与文献表。"""

    def block(self, block: Block) -> None:
        """任何非段落块之后，下一段正文都算「首段」——这是 Word 里 First Paragraph 的用法：
        公式、图、表、列表之后的那一段，与标题之后一样换样式。"""
        prev = self._after_heading
        if self._table_gap_pending and not _is_table_note(block):
            self._flush_table_gap()
        if isinstance(block, Heading):
            self._heading(block)
        elif isinstance(block, Paragraph):
            self._paragraph(block)
        elif isinstance(block, Table):
            self._table(block)
        elif isinstance(block, Figure):
            self._figure(block)
        elif isinstance(block, CodeBlock):
            self._code(block)
        elif isinstance(block, ListBlock):
            self._list(block)
        elif isinstance(block, Quote):
            self._quote(block)
        elif isinstance(block, PageBreak):
            self.docx.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        elif isinstance(block, Equation):
            self._equation(block)
        elif isinstance(block, Toc):
            try:
                toc = toc_xml(block.depth or self._toc_depth(), self.lang)
            except MarkerError as exc:
                # 级数写超（`{{< toc 99 >}}`）是稿件写法问题，不该以 traceback 收场
                raise UnsupportedFeature(t("writer.toc_failed", self.lang, err=exc)) from exc
            self._insert_before_sectpr(parse_xml(toc))
        elif isinstance(block, SectionBreak):
            self._section(block)
        else:
            raise UnsupportedFeature(t("writer.unsupported_block", self.lang,
                                       type=type(block).__name__))

        if not isinstance(block, SectionBreak):
            self._wrote_content = True
        if not isinstance(block, Paragraph):
            self._after_heading = True
        elif prev:
            self._after_heading = False

    def _write_bibliography(self, *, fallback: bool = False) -> None:
        """文献列表由引擎生成；样式由要求文件的「参考文献」行控制。

        插在 `%% 参考文献标题` 那一行**之后**，而不是押到文末——文献后面接附录、
        接致谢都是正常的稿子结构，押到文末会把它们排到文献列表前面去。
        `fallback=True` 是遍历完所有块后的最后检查：有引文却一直没找到插点，说明
        稿子漏了标题行。这时不能再「补到文末」——那是静默错位，直接失败。
        """
        if self._bibliography_written or self.citations is None:
            return
        entries = self.citations.bibliography_entries()
        if not entries:
            return
        if fallback:
            raise UnsupportedFeature(t("writer.bibliography_title_missing", self.lang))
        self._bibliography_written = True
        for key, segments in entries:
            paragraph = self._new_paragraph(self._style_ref("Bibliography"))
            self._bookmark(paragraph, _bookmark_name(key), segments)

    def _bookmark(self, paragraph, name: str, segments) -> None:
        """在文献条目开头放书签，正文引用才能跳过来。条目里的斜体由 CSL 决定，要保留。"""
        self._bookmark_seq += 1
        bid = self._bookmark_seq
        paragraph._p.append(
            parse_xml(f'<w:bookmarkStart {nsdecls("w")} w:id="{bid}" w:name="{name}"/>')
        )
        for text, fmt in segments:
            paragraph._p.append(self._run_element(paragraph._p, text, fmt))
        paragraph._p.append(parse_xml(f'<w:bookmarkEnd {nsdecls("w")} w:id="{bid}"/>'))

    def _equation_table(self, maths: list, text: str, content_width_twips: int) -> None:
        """三栏表：左右等宽（右列放编号），中间公式居中。

        Word 的制表位在公式断行后会失效，把编号拉到版心中央；表格没有这个问题：
        公式在中间列内按 Word 规则换行，编号在右列垂直居中、始终贴版心右缘。
        左右列等宽，公式仍以页面中线居中。
        """
        # 连续两个编号公式就是两张表；Word 会把相邻的表并成一张，行距/属性跟着第一张走。
        self._separate_from_previous_table()
        num = self._equation_number_cell_twips(content_width_twips)
        mid = max(1, content_width_twips - 2 * num)
        pstyle = self._paragraph_style_xml()
        # 表格不会继承正文的「首行缩进 2 字符」吗？会。标题/正文样式里的缩进原样
        # 带进单元格，编号会被推后两字再折断，所以三格都显式清零。
        no_indent = ('<w:ind w:left="0" w:right="0" w:firstLine="0" '
                     'w:firstLineChars="0" w:hanging="0" w:hangingChars="0"/>')
        tbl = parse_xml(
            f'<w:tbl {nsdecls("w")}>'
            f'<w:tblPr><w:tblW w:w="{content_width_twips}" w:type="dxa"/>'
            f'<w:jc w:val="center"/>'
            f'<w:tblBorders>'
            f'<w:top w:val="nil"/><w:left w:val="nil"/><w:bottom w:val="nil"/>'
            f'<w:right w:val="nil"/><w:insideH w:val="nil"/><w:insideV w:val="nil"/>'
            f'</w:tblBorders>'
            f'<w:tblLayout w:type="fixed"/>'
            f'<w:tblCellMar><w:top w:w="0" w:type="dxa"/><w:left w:w="0" w:type="dxa"/>'
            f'<w:bottom w:w="0" w:type="dxa"/><w:right w:w="0" w:type="dxa"/></w:tblCellMar>'
            f'<w:tblLook w:val="0000"/>'
            f'<w:tblCaption w:val="md2word-equation"/>'
            f'</w:tblPr>'
            f'<w:tblGrid><w:gridCol w:w="{num}"/><w:gridCol w:w="{mid}"/>'
            f'<w:gridCol w:w="{num}"/></w:tblGrid>'
            f'<w:tr><w:trPr><w:cantSplit/></w:trPr>'
            f'<w:tc><w:tcPr><w:tcW w:w="{num}" w:type="dxa"/><w:vAlign w:val="center"/></w:tcPr>'
            f'<w:p><w:pPr>{pstyle}{no_indent}</w:pPr></w:p></w:tc>'
            f'<w:tc><w:tcPr><w:tcW w:w="{mid}" w:type="dxa"/><w:vAlign w:val="center"/></w:tcPr>'
            f'<w:p><w:pPr>{pstyle}{no_indent}<w:jc w:val="center"/></w:pPr></w:p></w:tc>'
            f'<w:tc><w:tcPr><w:tcW w:w="{num}" w:type="dxa"/><w:vAlign w:val="center"/></w:tcPr>'
            f'<w:p><w:pPr>{pstyle}{no_indent}<w:jc w:val="right"/></w:pPr><w:r><w:t xml:space="preserve"></w:t></w:r></w:p></w:tc>'
            f'</w:tr></w:tbl>'
        )
        cells = tbl.findall(f"{qn('w:tr')}/{qn('w:tc')}")
        mid_p = cells[1].find(qn("w:p"))
        # 单元格里用 `m:oMathPara` 而不是 `m:oMath`：Word 会按**独立公式**排
        # （分式原尺寸、求和/积分的上下限在正上下方），编号仍在右列。
        mid_p.append(self._omath_para(maths))
        self._relax_ppr_line_spacing(mid_p.find(qn("w:pPr")))
        number_t = cells[2].find(f".//{qn('w:t')}")
        number_t.text = text
        number_t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        self._insert_before_sectpr(tbl)

    def _equation(self, block: Equation) -> None:
        """独立公式：无编号时用 display math；有编号时用三栏表保证编号贴右缘。

        中间列用 `m:oMathPara`（独立公式）而不是 `m:oMath`：实测 Word 在表格单元格
        里同样按独立公式排，分式与原尺寸、上下限在正上下方，编号仍在右列。三栏表
        解决的是“编号落在版心中央/掉到下一行”，不牺牲公式本身的排法。
        """
        try:
            maths = latex_to_omml(block.latex, self.lang)
        except UnsupportedMath as exc:
            snippet = _snippet(block.latex, 40)
            raise UnsupportedFeature(t("writer.equation_failed", self.lang,
                                       snippet=snippet, err=exc)) from exc

        number = self._eq_numbers.get(block.label or "")
        if number is None:
            paragraph = self._new_paragraph("Body Text")
            self._relax_fixed_line_spacing(paragraph)
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraph._p.append(self._omath_para(maths))
            return

        text = self._render_eq_number(*number)
        width = self._content_width_twips()
        if self.equation_number_placement != "inline":
            self._equation_table(maths, text, width)
            return

        paragraph = self._new_paragraph("Body Text")
        self._relax_fixed_line_spacing(paragraph)
        pPr = paragraph._p.get_or_add_pPr()
        tabs = ensure_ordered_child(pPr, "tabs", _PPR_ORDER)
        tabs.append(parse_xml(
            f'<w:tab {nsdecls("w")} w:val="center" w:pos="{width // 2}"/>'
        ))
        paragraph.add_run().add_tab()
        paragraph._p.append(self._omath(maths))
        paragraph.add_run(text)

    @staticmethod
    def _omath_para(nodes):
        para = parse_xml(
            f'<m:oMathPara {nsdecls("m")} xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>'
        )
        para.append(BlockMixin._omath(nodes))
        return para

    @staticmethod
    def _omath(nodes):
        math_el = parse_xml(
            f'<m:oMath {nsdecls("m")} xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>'
        )
        for node in nodes:
            math_el.append(node)
        return math_el

    def _heading(self, block: Heading) -> None:
        style_name = (
            f"Heading {block.level}"
            if block.listed
            else self._ensure_unlisted_heading_style(block.level)
        )
        paragraph = self._new_paragraph(style_name)
        self.inlines(paragraph, block.inlines)
        self._after_heading = True

    def _paragraph(self, block: Paragraph) -> None:
        """未指定样式的正文，按契约分流：紧跟标题的第一段用 First Paragraph，其余 Body Text。"""
        if block.style:
            style = block.style
        else:
            style = "First Paragraph" if self._after_heading else "Body Text"
        self._after_heading = False
        chapter_level = style in self.header_styles
        # 样式在模板里不存在时抛错，不退 Normal：预检本该拦住（validator
        # required_style_issues），走到这里说明门禁被关掉或模板漏配——
        # 静默退回普通段落会让产物看起来正常、格式却没映射上（见文件头例外清单）。
        if chapter_level:
            paragraph = self._new_paragraph("Heading 1")
        elif self._style_name(style) is None:
            raise UnsupportedFeature(
                t("writer.style_missing", self.lang, style=style)
            )
        else:
            paragraph = self._new_paragraph(style)
        self._last_paragraph = paragraph
        self.inlines(paragraph, block.inlines)
        if chapter_level:
            self._adopt_style(paragraph, style)
        if block.style == "References Title":
            self._write_bibliography()

    def _relax_fixed_line_spacing(self, paragraph) -> None:
        """公式段落的行距：固定值改成同值的「最小值」。

        固定值的意思是「这一行就占这么多」，公式比它高，多出来的部分会压到上下两段
        正文上（多行公式实测能把邻居压穿）。最小值让高的内容自己撑开，单行公式看起来
        和原来一模一样。

        只改行距规则，不补段后：段前段后跟正文样式走。固定行距下 Word 的行盒偏上，
        公式下方会略紧；那是 Word 的行为，不再补固定磅数。
        """
        self._relax_ppr_line_spacing(paragraph._p.get_or_add_pPr())

    def _code(self, block: CodeBlock) -> None:
        paragraph = self._new_paragraph(self._style_ref("SourceCode"))
        lines = block.value.split("\n")
        for i, line in enumerate(lines):
            if i:
                paragraph.add_run().add_break()
            paragraph.add_run(line)

    def _quote(self, block: Quote) -> None:
        for inner in block.blocks:
            if isinstance(inner, Paragraph):
                paragraph = self._new_paragraph(inner.style or "Block Text")
                self.inlines(paragraph, inner.inlines)
            elif isinstance(inner, ListBlock):
                # 引用里的列表整体再缩进一个层级，免得和引用里的正文左对齐、分不出从属关系
                self._list(inner, base_left=_QUOTE_LEFT_TWIPS)
            elif isinstance(inner, CodeBlock):
                self._code(inner)
            else:
                raise UnsupportedFeature(t("writer.quote_children", self.lang))

    def _list(self, block: ListBlock, base_left: int = 0) -> None:
        """列表写出：真实编号（numbering.xml），不是字面量序号。

        字面量的代价是：Word 里按退格改不了级别、增删条目不会自动重编号、目录与交叉引用也
        抓不到。既然目标是「导出的文档还能在 Word 里继续改」，编号就得是域。
        """
        body_style = self._style_name("Body Text") or self._compact_style
        # 每一层各自的起始号（读取端按层记在块上）：只写 ilvl=0 的话，深层会从 1 重数，
        # 作者写的 `3.` 到 Word 里变成 a)。
        starts = block.level_starts or {0: block.start}
        # numId 必须整块列表共用一个：`_numbered_list` 遇到起始号不是 1 时会**新建**一个
        # 带 startOverride 的编号实例，逐项调用就会逐项重新从起始号数起——「4. 5.」变成「4. 4.」。
        num_ids: dict[bool, int] = {}
        for item in block.items:
            ordered = block.ordered if item.ordered is None else item.ordered
            if ordered not in num_ids:
                num_ids[ordered] = self._numbered_list(ordered, starts)
            num_id = num_ids[ordered]
            for inner in item.blocks:
                if not isinstance(inner, Paragraph):
                    raise UnsupportedFeature(t("writer.list_item_children", self.lang))
                # 列表项是正文，不是表格单元格：套 Body Text 而不是 Compact。
                # Compact 常被设成「居中 + 不缩进」（表格里就该这样），列表项跟着它
                # 会被逐行居中，看着像手打的「• 一句话」——排版对不上，内容却没错。
                paragraph = self._new_paragraph(body_style)
                self._apply_numbering(paragraph, num_id, item.level)
                # 缩进写在段落上：左缩进按层递增、悬挂 0.25 英寸，与编号定义一致；
                # 同时清掉正文样式继承来的首行缩进（含字符单位的 firstLineChars），
                # 否则编号会被推后两字。段落级 w:ind 会覆盖编号定义里的那一份，故两处都得写。
                ind = paragraph._p.get_or_add_pPr().get_or_add_ind()
                ind.set(qn("w:left"), str(base_left + _LIST_STEP_TWIPS * (item.level + 1)))
                ind.set(qn("w:hanging"), str(_LIST_HANGING_TWIPS))
                ind.set(qn("w:leftChars"), "0")
                ind.set(qn("w:firstLineChars"), "0")
                self.inlines(paragraph, inner.inlines)

    def _ensure_numbering(self) -> None:
        """模板里的 numbering.xml 是空的：首次用到列表时补两套定义（无序/有序），各三级。"""
        numbering = self.docx.part.numbering_part.element
        if numbering.findall(qn("w:abstractNum")):
            return
        bullet_marks = ("•", "–", "▪")  # 第二级用短横：空心圆在中西文混排里容易被看成一个字母
        ordered_fmt = (("decimal", "%1."), ("lowerLetter", "%2)"), ("lowerRoman", "%3."))
        levels = []
        for abstract_id, marks in ((0, bullet_marks), (1, None)):
            lvl_xml = []
            for ilvl in range(MAX_LIST_LEVEL + 1):
                indent = f'<w:pPr><w:ind w:left="{_LIST_STEP_TWIPS * (ilvl + 1)}" w:hanging="{_LIST_HANGING_TWIPS}"/></w:pPr>'
                if marks is None:
                    fmt, text = ordered_fmt[ilvl]
                else:
                    fmt, text = "bullet", marks[ilvl]
                lvl_xml.append(
                    f'<w:lvl w:ilvl="{ilvl}"><w:start w:val="1"/><w:numFmt w:val="{fmt}"/>'
                    f'<w:lvlText w:val="{text}"/><w:lvlJc w:val="left"/>{indent}</w:lvl>'
                )
            levels.append(
                f'<w:abstractNum w:abstractNumId="{abstract_id}">'
                f'<w:multiLevelType w:val="multilevel"/>{"".join(lvl_xml)}</w:abstractNum>'
            )
        xml = (
            f'<w:numbering {nsdecls("w")}>'
            + "".join(levels)
            + '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
            '<w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num>'
            "</w:numbering>"
        )
        for child in parse_xml(xml):
            numbering.append(child)

    def _numbered_list(self, ordered: bool, starts: dict[int, int]) -> int:
        """返回该列表要用的 numId。有序列表各自一份，编号才从 1（或指定值）重新开始。"""
        self._ensure_numbering()
        base_id = 2 if ordered else 1
        if not ordered:
            return base_id
        # 有序列表每个都要自己的 numId：共用一个的话，第二个列表会接着上一个往下编号
        # （Word 里就是 3.、4.），而且起始号也被忽略。

        # 起始号按层写：深层要拿到自己的 lvlOverride，只写 ilvl=0 只能救顶层。
        # 起始号本来就是 1 的层（抽象定义里的默认值）不写，numbering.xml 不因此变胖。
        levels = [0] + [lv for lv in sorted(starts) if lv > 0 and starts[lv] != 1]
        overrides = "".join(
            f'<w:lvlOverride w:ilvl="{lv}"><w:startOverride w:val="{starts.get(lv, 1)}"/></w:lvlOverride>'
            for lv in levels
        )
        numbering = self.docx.part.numbering_part.element
        self._override_seq += 1
        new_id = self._override_seq
        xml = (
            f'<w:num {nsdecls("w")} w:numId="{new_id}">'
            f'<w:abstractNumId w:val="{base_id - 1}"/>'
            f"{overrides}"
            "</w:num>"
        )
        numbering.append(parse_xml(xml))
        return new_id

    @staticmethod
    def _apply_numbering(paragraph, num_id: int, level: int = 0) -> None:
        pPr = paragraph._p.get_or_add_pPr()
        numPr = pPr.get_or_add_numPr()
        numPr.get_or_add_ilvl().val = level
        numPr.get_or_add_numId().val = num_id
