"""脚注引用登记、Footnote 部件生成与脚注内行内 XML。"""

from __future__ import annotations

import dataclasses

from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

from md_to_word.utils.text_syntax import LINE_BREAK
from md_to_word.i18n import t
from md_to_word.model.document import (
    Citation,
    Code,
    CrossRef,
    Emphasis,
    LineBreak,
    Link,
    Paragraph,
    Strikethrough,
    Strong,
    Subscript,
    Superscript,
    Underline,
)
from md_to_word.writer._common import (
    UnsupportedFeature,
    _bookmark_name,
    _escape,
    _notes_nsdecls,
)


class FootnoteMixin:
    """脚注编号、引文登记、部件关系和脚注区 run 序列化。"""

    def _footnote_reference(self, paragraph, label: str) -> None:
        """脚注引用：run 里挂 `w:footnoteReference`，正文内容稍后统一写进 footnotes.xml。"""
        fids = self._footnote_ids
        if label not in fids:
            fids[label] = len(fids) + 1
            # 文献表在正文之后、脚注部件之前写；脚注里的引文必须在这里先登记，
            # 否则它渲染时 `_order` 已定，条目不会出现在文献表里（Word 里 [9] 无对应条目）。
            self._register_footnote_citations(label)
        run = paragraph.add_run()
        style = self._style_name("Footnote Reference")
        if style:
            run.style = style
        run._r.append(parse_xml(f'<w:footnoteReference {nsdecls("w")} w:id="{fids[label]}"/>'))

    def _register_footnote_citations(self, label: str) -> None:
        """把脚注里的 Citation 提前交给引擎登记，顺序按引用它的位置算。"""
        if self.citations is None:
            return
        footnote = next((f for f in self.model.footnotes if f.label == label), None)
        if footnote is None:
            return

        def citations_in(node):
            if isinstance(node, Citation):
                yield node
                return
            if node is None or isinstance(node, str):
                return
            if isinstance(node, (list, tuple)):
                for child in node:
                    yield from citations_in(child)
                return
            if dataclasses.is_dataclass(node) and not isinstance(node, type):
                for field in dataclasses.fields(node):
                    yield from citations_in(getattr(node, field.name))

        for node in citations_in(footnote.blocks):
            from md_to_word.transform.citations import CiteRequest

            requests = [
                CiteRequest(
                    item.key, item.locator, item.prefix, item.label, item.suppress_author,
                )
                for item in node.items
            ]
            self.citations.cite(requests, narrative=node.narrative)

    def _write_footnotes(self) -> None:
        """生成 word/footnotes.xml 并挂上关系。

        python-docx 没有脚注 API，这里直接构造部件。分隔符（id=-1）与续页分隔符（id=0）
        是 Word 的约定，缺了它们脚注区在那条横线上会显示异常。
        """
        body: list[str] = []
        self._footnote_links: list[str] = []
        by_label = {f.label: f for f in self.model.footnotes}
        for label, fid in self._footnote_ids.items():
            footnote = by_label.get(label)
            paragraphs = "".join(self._footnote_paragraph(b) for b in (footnote.blocks if footnote else []))
            if not paragraphs:
                paragraphs = self._footnote_paragraph(Paragraph(inlines=[]))
            body.append(f'<w:footnote w:id="{fid}">{paragraphs}</w:footnote>')

        xml = (
            f"<w:footnotes {_notes_nsdecls()}>"
            '<w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>'
            '<w:footnote w:type="continuationSeparator" w:id="0">'
            "<w:p><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>"
            + "".join(body)
            + "</w:footnotes>"
        )
        part = Part(
            PackURI("/word/footnotes.xml"),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml",
            b"",
            self.docx.part.package,
        )
        for index, url in enumerate(self._footnote_links):
            rid = part.relate_to(url, RT.HYPERLINK, is_external=True)
            token = f"{{{{L{index}}}}}"
            # 正文里写了字面 {{L0}} 而脚注同处有真链接时，全文 replace 会把
            # 字面一并换成 rId（实测识出 "rId1" 印进正文）。占位符与字面
            # 在同一串里无法区分，故把链接占位的生成挪到本函数、按出现
            # 顺序计数并在回填前校验字面残留：发现残留即硬失败而非错印。
            if xml.count(token) != 1:
                raise UnsupportedFeature(t(
                    "writer.footnote_placeholder_collision", self.lang,
                    token=token,
                ))
            xml = xml.replace(token, rid)
        part._blob = xml.encode("utf-8")
        self.docx.part.relate_to(part, RT.FOOTNOTES)

    def _footnote_paragraph(self, block) -> str:
        if not isinstance(block, Paragraph):
            raise UnsupportedFeature(t("writer.footnote_paragraph_only", self.lang))
        style = (block.style or "Footnote Text").replace(" ", "")
        runs = "".join(self._run_xml(node) for node in block.inlines)
        # 脚注区每条前面的编号由 `w:footnoteRef` 域生成，缺了它正文有号、注文无号
        number = (
            '<w:r><w:rPr><w:rStyle w:val="FootnoteReference"/></w:rPr>'
            "<w:footnoteRef/></w:r><w:r><w:t xml:space=\"preserve\"> </w:t></w:r>"
        )
        return f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr>{number}{runs}</w:p>'

    def _run_xml(self, node, inherited: str = "") -> str:
        """脚注区的一条 run。`inherited` 是外层格式（如整段加粗），只生成一个 rPr。

        以前用 `inner.replace("<w:r>", ...)` 给子 run 补格式：子节点自己已有 rPr 时，
        会在同一个 run 前面再塞一个 `<w:rPr>`，OOXML 不允许；脚注里的行内代码正好
        同时带 rStyle 与外层加粗，实测就撞上了。
        """
        if isinstance(node, LineBreak):
            return "<w:r><w:br/></w:r>"
        if isinstance(node, Citation):
            return self._citation_xml(node)
        if isinstance(node, CrossRef):
            return self._text_run_xml(self._resolve_crossref(node.target), inherited)
        if isinstance(node, Code):   # 等宽是叶子节点，别落进下面的纯文本分支
            style = self._style_name("Verbatim Char")
            style_id = style.replace(" ", "") if style else ""
            rpr = (f'<w:rStyle w:val="{style_id}"/>' if style_id else "") + inherited
            return self._text_run_xml(node.value, rpr)
        text = getattr(node, "value", None)
        if text is not None:
            return self._text_run_xml(text, inherited)
        children = getattr(node, "children", None)
        if children is None:
            raise UnsupportedFeature(t("writer.footnote_node", self.lang,
                                       type=type(node).__name__))
        if isinstance(node, Link):
            # 脚注区是手工拼的 XML，超链接要先拿到 rId——占位符在这里埋，写部件时替换
            index = len(self._footnote_links)
            self._footnote_links.append(node.url)
            inner = "".join(self._run_xml(child, inherited) for child in node.children)
            return f'<w:hyperlink r:id="{{{{L{index}}}}}">{inner}</w:hyperlink>'
        props = ""
        if isinstance(node, Strong):
            props = "<w:b/>"
        elif isinstance(node, Emphasis):
            props = "<w:i/>"
        elif isinstance(node, Strikethrough):
            props = "<w:strike/>"
        elif isinstance(node, Underline):
            props = '<w:u w:val="single"/>'
        elif isinstance(node, Superscript):
            props = '<w:vertAlign w:val="superscript"/>'
        elif isinstance(node, Subscript):
            props = '<w:vertAlign w:val="subscript"/>'
        return "".join(self._run_xml(child, inherited + props) for child in children)

    @staticmethod
    def _text_run_xml(text: str, rpr: str = "") -> str:
        return (
            f'<w:r><w:rPr>{rpr}</w:rPr><w:t xml:space="preserve">{_escape(text)}</w:t></w:r>'
            if rpr else
            f'<w:r><w:t xml:space="preserve">{_escape(text)}</w:t></w:r>'
        )

    @staticmethod
    def _segment_run_xml(text: str, fmt: dict) -> str:
        """脚注区是手工拼 XML：把引文片段（含上标/斜体）落成 run 字符串。"""
        props = []
        for name, tag in (("bold", "b"), ("italic", "i"), ("strike", "strike")):
            if fmt and fmt.get(name):
                props.append(f"<w:{tag}/>")
        if fmt and fmt.get("superscript"):
            props.append('<w:vertAlign w:val="superscript"/>')
        if fmt and fmt.get("subscript"):
            props.append('<w:vertAlign w:val="subscript"/>')
        rpr = f"<w:rPr>{''.join(props)}</w:rPr>" if props else ""
        runs = []
        for line_index, line in enumerate(text.split(LINE_BREAK)):
            if line_index:
                runs.append(f"<w:r>{rpr}<w:br/></w:r>")
            for index, chunk in enumerate(line.split("\t")):
                if index:
                    runs.append("<w:r><w:tab/></w:r>")
                if chunk:
                    runs.append(
                        f'<w:r>{rpr}<w:t xml:space="preserve">{_escape(chunk)}</w:t></w:r>'
                    )
        return "".join(runs)

    def _citation_xml(self, node: Citation) -> str:
        """脚注里的引文：与正文用同一个 CitationEngine，编号/作者-年份保持一致。"""
        if self.citations is None:
            raise UnsupportedFeature(t("writer.citation_without_bibliography", self.lang))
        from md_to_word.transform.citations import CiteRequest

        requests = [
            CiteRequest(
                item.key, item.locator, item.prefix, item.label, item.suppress_author,
            )
            for item in node.items
        ]
        segments = self.citations.cite(requests, narrative=node.narrative)
        inner = "".join(self._segment_run_xml(text, fmt) for text, fmt in segments)
        if self.model.meta.link_citations:
            anchor = _bookmark_name(requests[0].key)
            return f'<w:hyperlink w:anchor="{anchor}">{inner}</w:hyperlink>'
        return inner
