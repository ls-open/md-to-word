"""md_to_word.writer.docx_writer — 文档模型 → .docx。

这是自研写出器：主体是机械映射——样式名、段落顺序、表格线宽
这些决定在读取阶段和格式契约里已经定完。写出一层如果再"猜"，就等于把判据藏到了渲染里。

但有几类判断在写出时才算得出来（模板样式链、最终 sectPr、全文编号预扫），
它们是**明列的例外**，不在此假装不存在：

- 语种与编号默认：`doc_lang` 未传时看正文启发式（`_Writer.__init__`）、
  公式编号默认外观 `_default_eq_format`、交叉引用前缀；
- 预计算计数：附录识别与公式编号预扫 `_collect_equation_numbers`、
  参考文献标题识别（`clean_title` 去序号后命中文献标题集）；
- 块序分流：标题后首段用 First Paragraph（`_paragraph` 的 `_after_heading` 状态机）；
- 布局决策：题注 keepNext 补写、表注垫片与相邻表分隔、固定行距放松、
  末节页码起始判断、目录深度兜底、版式计算（字号回退、编号宽度、图片钳制）；
- 结构合成：建未收录标题样式、建列表编号定义、`_adopt_style` 直接格式叠加；
- 测量回退：`_body_text_style` 的 Body Text→Normal、`_list` 的 Body Text→Compact
  （量的是模板链，找不到才回退，`_body_text_font_size_pt` 已有 11pt 兜底）；
  `_new_paragraph` 的名单参数本身不回退——名单即契约。

能力边界由 `block()` / `inline()` 的 `isinstance` 分派表达：遇到没实现的结构抛
`UnsupportedFeature` 并说清楚缺什么，**不做静默降级**——悄悄写成一个普通段落，比直接
失败更难查。例外清单之外的缺失（模板缺样式、空表）同样抛 `UnsupportedFeature`，
不退 Normal。引用块默认 `Block Text`、脚注默认 `Footnote Text` 是「未指定
样式」的契约默认，不是回退。

遗留债务（不在此处偷偷做，见 design.md §2.32 同批记录）：
语种兜底与默认外观上移（`doc_lang` 改必填、删 `_prose_text`）；
引文空格裁剪上移 reader 并合并两套实现、补脚注路径；
附录编号预计算入模型；参考文献触发改 reader 打标。
"""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import os
import re
import tempfile
from pathlib import Path
from typing import Iterable, Optional

from docx import Document as open_docx
from docx.image.exceptions import (
    InvalidImageStreamError,
    UnexpectedEndOfFileError,
    UnrecognizedImageError,
)
from docx.enum.style import WD_STYLE_TYPE
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, nsmap, qn
from docx.section import Section
from docx.shared import Cm, Emu

from md_to_word.config import default_crossref_prefixes, looks_chinese
from md_to_word.csl.string import LINE_BREAK
from md_to_word.i18n import t
from md_to_word.utils.docx_zip import normalize_zip
from md_to_word.utils.pdf_figure import PdfFigureError, is_pdf, rasterize
from md_to_word.preprocessor.markers import (
    MarkerError,
    new_section_sectpr,
    section_paragraph_xml,
    set_next_page,
    set_page_number,
    toc_xml,
)
from md_to_word.utils.docx_decor import clear_decor_container, write_decor_container
from md_to_word.spec.constants import BIBLIOGRAPHY_TITLES, TWIPS_PER_CM
from md_to_word.template.core import (
    _PPR_ORDER,
    _RPR_ORDER,
    _SECTPR_ORDER,
    _STYLE_ORDER,
    content_width,
    ensure_ordered_child,
    order_header_footer_references,
)
from md_to_word.template.decor import read_header_styles_meta, write_header_styles_meta
from md_to_word.transform.mathml2omml import UnsupportedMath, latex_to_omml
from md_to_word.model.document import (
    Block, Code, CodeBlock, Document, Emphasis, Equation, Figure, FootnoteRef, Heading,
    Inline, LineBreak, Link, ListBlock, MAX_LIST_LEVEL, Math, PageBreak, Paragraph, Quote, inline_plain_text,
    SectionBreak, Strikethrough,
    Strong, Subscript, Superscript, Table, Text, Toc, Underline, Citation, CrossRef,
)

# 列表缩进（twips，1 英寸 = 1440）：每层左缩进 0.5 英寸，编号悬挂 0.25 英寸。
# 引用块里的列表整体再右移一个正文缩进，免得和引用正文左对齐、看不出从属关系。
_LIST_STEP_TWIPS = 720
_LIST_HANGING_TWIPS = 360
_QUOTE_LEFT_TWIPS = 480

_ALIGN = {
    "left": WD_ALIGN_PARAGRAPH.LEFT,
    "center": WD_ALIGN_PARAGRAPH.CENTER,
    "right": WD_ALIGN_PARAGRAPH.RIGHT,
}

_DECOR_CONTAINERS = {
    ("header", "default"): "header",
    ("header", "even"): "even_page_header",
    ("header", "first"): "first_page_header",
    ("footer", "default"): "footer",
    ("footer", "even"): "even_page_footer",
    ("footer", "first"): "first_page_footer",
}


_W_FMT = {"bold": "b", "italic": "i", "strike": "strike", "underline": "u"}


def _notes_nsdecls() -> str:
    """脚注部件的根元素要声明所有可能用到的前缀。

    脚注正文是拼字符串拼出来的，里面有超链接就是 `r:id`、有行内公式就是 `m:oMath`。
    根上只声明 `w:`，整份 footnotes.xml 就不是合法 XML——Word 直接判文件损坏。
    与其逐个补前缀（补漏一个又是一次），不如一次把它们全声明上：多余的声明没有副作用。
    """
    return " ".join(f'xmlns:{p}="{u}"' for p, u in nsmap.items() if p != "xml")


def _plain_text(nodes: Iterable[Inline]) -> str:
    """行内节点里真正的文字（引用、交叉引用这类不是正文，判语种时不看它们）。

    实现收敛到 `model.document.inline_plain_text`（默认丢 Code，与
    `config.looks_chinese`「代码不算正文」同口径）；改这里等于改语种兜底。
    """
    return inline_plain_text(nodes)


def _snippet(latex: str, limit: int) -> str:
    """报错里引一段公式：超长就截断并补省略号，切口才不会被误读成公式本身少了东西。"""
    flat = " ".join(latex.split())
    return flat if len(flat) <= limit else flat[:limit].rstrip() + "…"


def _ends_with_cjk(text: str) -> bool:
    """行尾是中文——汉字、或中文句末引号/括号都算（`满意” [13]` 里那个空格同样是语法）。"""
    stripped = text.rstrip()
    if not stripped:
        return False
    last = stripped[-1]
    return "\u4e00" <= last <= "\u9fff" or last in "”’」』）】》"


def _default_eq_format(chinese: bool, by_chapter: bool) -> str:
    """没写「公式编号格式」时的默认外观。

    中文稿全角括号、章内用短横（`（5-1）`，学位论文与多数中文期刊的写法）；
    英文稿半角括号、点号（`(5.1)`）。
    """
    if chinese:
        return "（{c}-{n}）" if by_chapter else "（{n}）"
    return "({c}.{n})" if by_chapter else "({n})"


def _escape(text: str) -> str:
    return (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    )


def _bookmark_name(key: str) -> str:
    """引文 key → Word 书签名。

    Word 的书签名不是任意字符串：`&` 直接拼进 XML 属性会让解析器报 `EntityRef`，
    空格、`:`、`/` 等也不是合法书签字符。这里做确定性净化，并在发生变化时加短哈希，
    避免 `a-b` 与 `a.b` 落到同一个书签。
    """
    safe = re.sub(r"[^0-9A-Za-z_]", "_", key)
    if safe != key:
        safe = f"{safe[:28]}_{hashlib.sha1(key.encode('utf-8')).hexdigest()[:8]}"
    return f"_Ref_{safe or 'item'}"


# 附录标题：`附录A`、`附錄A`、`附录2`、`Appendix B`、`Appendix IV` 都认；标识后面必须跟空白或标点，
# 否则 `# 附录 一些补充` 里的「一」会被当成本附录的编号；英文单词（`Raw`/`One`/`in`）同理，
# 只收 1 个大写字母或标准罗马数字（II–XIII），避免把未编号英文附录的标题首词抓成编号。
_APPENDIX_TITLE_RE = re.compile(
    r"^\s*(?:附录|附錄|(?i:appendix)(?![A-Za-z]))\s*"
    r"(XIII|XII|XI|VIII|VII|VI|IX|IV|III|II|[A-Z]|\d{1,2}|[一二三四五六七八九十]{1,3})?",
)


def _appendix_label(title: str) -> str | None:
    """一级标题 → 附录标识（`A` / `2` / `一`）；不是附录返回 None，是附录但没写标识返回 ""。"""
    match = _APPENDIX_TITLE_RE.match(title)
    if match is None:
        return None
    ident = match.group(1) or ""
    rest = title[match.end():]
    if ident and rest and not rest[0].isspace() and rest[0] not in "：:、.．，,（）()-—–":
        return ""
    return ident


def _serial_label(serial: int) -> str:
    """附录标题没写标识时按出现顺序给 A、B、C…；超过 Z 就退回数字，不编造字母组合。"""
    if 1 <= serial <= 26:
        return chr(ord("A") + serial - 1)
    return str(serial)


def _is_table_note(block: Block) -> bool:
    """表注是表格的一部分：`%% 表注 …` 那一段紧跟在表格下面，算表格的尾巴。"""
    if not isinstance(block, Paragraph):
        return False
    return (block.style or "").replace(" ", "").lower() == "tablenote"


def _trim_citation_gap(nodes: Iterable[Inline]) -> list:
    """中文正文与数字制引用之间的那个空格不该印出来：`认知负荷 [9]` → `认知负荷[9]`。

    稿子里的空格是 Markdown 语法要求（`@key` 前必须断开），不是作者想印的，因此不印。
    西文行文（`as shown in [9]`）照留——那里空格是本意。

    正文（主路径另有 `_trim_cjk_gap` 直接改已落位的 run）与脚注区（手工拼
    XML、没有 run 对象可回改）共用这条节点层规则，保证两处行为一致。
    西文叙述式「Smith @key 认为」里前段以拉丁字母结尾，不合 CJK 条件，
    天然不修剪；中文行文一律按上规则处理（与正文既有测试一致）。
    """
    out: list = []
    for node in nodes:
        if isinstance(node, (Citation, CrossRef)) and out and isinstance(out[-1], Text):
            prev = out[-1]
            if prev.value.endswith((" ", "\u00a0")):
                if not prev.value.strip() and len(out) >= 2:
                    if _ends_with_cjk(_plain_text([out[-2]])):
                        out.pop()
                elif _ends_with_cjk(prev.value):
                    out[-1] = Text(prev.value.rstrip(" \u00a0"))
        out.append(node)
    return out


class UnsupportedFeature(NotImplementedError):
    """模型里有、但写出器还没实现的结构。"""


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


class _Writer:
    def __init__(
        self,
        document: Document,
        docx,
        citations=None,
        base_dir=None,
        equation_number_placement="right",
        equation_number_format="",
        appendix_equation_number_format="",
        no_row_split: bool = False,
        repeat_header: bool = False,
        table_space_after: float = 0.0,
        header_styles: Optional[set[str]] = None,
        lang: Optional[str] = None,
        doc_lang: Optional[str] = None,
        section_roles=None,
    ) -> None:
        self.model = document
        self.docx = docx
        self.citations = citations
        self.equation_number_placement = equation_number_placement
        self.base_dir = Path(base_dir) if base_dir else Path.cwd()
        self._after_heading = False  # 下一段正文若是「标题后的第一段」，落 First Paragraph
        # 样式表在写出期间不变。python-docx 每次迭代 docx.styles 都会重建 StyleFactory，
        # 逐段按名查询占写出阶段约四成时间，故缓存名称、引用与对象。
        self._style_names: dict[str, str] | None = None
        self._style_refs: dict[str, str] | None = None
        self._style_objects: dict | None = None
        self._compact_style = self._style_name("Compact")
        self._footnote_ids: dict[str, int] = {}
        self._eq_numbers: dict[str, tuple[str, int, bool]] = {}  # 标签 → (章号/附录标识, 序号, 是否附录)
        # 测宽类缓存：样式表在写出期间不变、编号预扫（_collect_equation_numbers）后不变；
        # 每式重测最宽编号曾是 O(n²)（47c4fc6 引入），现只算一次。None 表示未算。
        self._widest_eq_em: float | None = None
        self._body_font_pt_cache: float | None = None
        self._body_spacing_cache = None
        self._body_spacing_cached = False
        self._last_paragraph = None  # 最近写入的段落，keepNext 要往上补
        self._bibliography_written = False  # 文献表只在「参考文献标题」后写一次
        self.no_row_split = no_row_split  # 表格行是否禁止跨页断开（要求文件写「行不跨页」）
        self.repeat_header = repeat_header  # 表头跨页重复（要求文件写「跨页重复」）
        self.table_space_after = table_space_after  # 表后留白磅数（要求文件写「表后间距」）
        self.header_styles = set(header_styles or ())  # 显式声明「加入页眉 / join-header」的样式名集合
        # 分节：稿件用 `{{< section 正文 >}}` 给**下面那一节**命名，外观在这里查。
        self.section_roles = dict(section_roles or {})
        self._role: Optional[str] = None  # 当前这一节的名字；None=格式文件的全局默认
        self._saw_section = False        # 出现过语义分节标记
        self._wrote_content = False      # 文档开头的分节标记不产生空节
        self._decor_rids: dict[tuple, str] = {}  # (缓存键) → 页眉/页脚部件的关系 id
        self._table_gap_pending = False  # 上一块是表格：下一块开写前补那个垫片
        # 书签 id 必须每份文档从同一个基数起算。放在类上时，同一进程第二次导出会从
        # 上次停下的位置继续，MCP 长驻进程里「同源逐字节一致」当场失效。
        self._bookmark_seq = 100
        self._override_seq = 99  # 有序列表的 lvlOverride numId，从 100 起
        # 文档语言决定交叉引用前缀与公式编号外观。流水线按**整篇稿件**判好传进来；
        # 直接调库没传时，才退回「看前 800 字」的启发式。
        if doc_lang in ("zh", "zh-tw", "en"):
            chinese = doc_lang != "en"
        else:
            chinese = looks_chinese(self._prose_text())
        # 报错语言：流水线按 `--lang`/稿件语种传进来；直接调库时按正文自己判
        self.lang = lang or ("zh" if chinese else "en")
        self._crossref_prefixes = {
            **default_crossref_prefixes(chinese),
            **(document.meta.crossref or {}),
        }
        # 编号外观：要求文件写了就照写的来，没写按语种给默认（中文全角短横、英文半角点）
        self.eq_number_format = equation_number_format or _default_eq_format(
            chinese, document.meta.chapters
        )
        # 附录没单独写就用正文那套；「（附2-1）」这类前缀要单独写一行才表达得出来
        self.appendix_eq_number_format = (
            appendix_equation_number_format or self.eq_number_format
        )

    # ── 入口 ─────────────────────────────────────────────────────────
    def write(self) -> None:
        body = self.docx.element.body
        for paragraph in list(self.docx.paragraphs):  # 模板自带的空段落
            if not paragraph.text.strip():
                body.remove(paragraph._element)

        self._collect_equation_numbers()
        blocks = self.model.blocks
        for index, block in enumerate(blocks):
            self.block(block)
            self._keep_caption_with_figure(blocks, index)
            if (
                isinstance(block, Table)
                and index + 1 < len(blocks)
                and _is_table_note(blocks[index + 1])
            ):
                self._keep_table_with_note()
        self._write_bibliography()
        if self._footnote_ids:
            self._write_footnotes()
        self._finish_sections()

    # ── 块 ───────────────────────────────────────────────────────────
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

    def _write_bibliography(self) -> None:
        """文献列表由引擎生成；样式由要求文件的「参考文献」行控制。

        插在 `%% 参考文献标题` 那一行**之后**，而不是无条件押到文末——文献后面接附录、
        接致谢都是正常的稿子结构，押到文末会把它们排到文献列表前面去。
        """
        if self._bibliography_written or self.citations is None:
            return
        self._bibliography_written = True
        entries = self.citations.bibliography_entries()
        if not entries:
            return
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

    def _collect_equation_numbers(self) -> None:
        """先扫一遍给带标签的公式编号：写正文时要用它解析 `@eq-x`。

        编号规则：默认按出现顺序 (1)(2)…；开了 `chapters: true` 就按「章号, 序号」。

        章号取自一级标题，但**要分清正文和附录**：`# 附录A …`、`# 附录2 …` 是附录章，
        编号取标题里那个标识（A / 2），标题没写标识时按出现顺序给 A、B、C…；附录之内的
        序号重新从 1 起——学校要求附录单独编号，接着正文往下编就成了（8-1）这种数。

        **只有「按章编号」时才分章、才重置序号**（格式里有 `{c}`）。格式里没有 `{c}` 时
        全文是一个连续序号，在每章开头把它清零只会让编号重复（（1）（2）（1））。
        """
        by_chapter = "{c}" in self.eq_number_format
        appendix_by_chapter = "{c}" in self.appendix_eq_number_format
        # 首个一级标题之前的按章公式会与第一章首条公式同号（prefix 初始 "1"）：
        # 预检已按 error 拦截；这里是关预检（--no-check）时的同一道门，不许静默重号。
        _seen_h1 = False
        chapter = 0  # 正文章号：只数正文章，附录不占号
        appendix_serial = 0  # 附录序号：标题没写标识时按它给 A、B、C…
        prefix = "1"  # 当前公式的前缀：正文章号或附录标识
        index = 0
        in_appendix = False
        for block in self.model.blocks:
            if isinstance(block, Heading) and block.level == 1:
                _seen_h1 = True
                label = _appendix_label(_plain_text(block.inlines))
                if label is None:
                    chapter += 1
                    in_appendix = False
                    if by_chapter:
                        prefix, index = str(chapter), 0
                else:
                    appendix_serial += 1
                    in_appendix = True
                    if appendix_by_chapter:
                        prefix, index = label or _serial_label(appendix_serial), 0
            elif isinstance(block, Equation) and block.label:
                if by_chapter and not _seen_h1 and not in_appendix:
                    raise UnsupportedFeature(t(
                        "writer.equation_before_first_heading", self.lang,
                        label=block.label,
                    ))
                index += 1
                self._eq_numbers[block.label] = (prefix, index, in_appendix)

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
                text = part.blob.decode("utf-8", "ignore")
                if re.search(r"\bPAGE\b", text):
                    return True
        return False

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

    # ── 节外观 ──────────────────────────────────────────────────────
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
        para.append(_Writer._omath(nodes))
        return para

    @staticmethod
    def _omath(nodes):
        math_el = parse_xml(
            f'<m:oMath {nsdecls("m")} xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>'
        )
        for node in nodes:
            math_el.append(node)
        return math_el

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
        self._style_refs = None
        return name

    def _heading(self, block: Heading) -> None:
        style_name = (
            f"Heading {block.level}"
            if block.listed
            else self._ensure_unlisted_heading_style(block.level)
        )
        paragraph = self._new_paragraph(style_name)
        self.inlines(paragraph, block.inlines)
        self._after_heading = True
        clean_title = re.sub(
            r"^[0-9一二三四五六七八九十第\s.、章节節附录附錄]+", "", _plain_text(block.inlines).strip()
        ).strip()
        if clean_title in BIBLIOGRAPHY_TITLES:
            self._write_bibliography()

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

    # ── 内联 ─────────────────────────────────────────────────────────
    def inlines(self, paragraph, nodes: Iterable[Inline]) -> None:
        self._verbatim_style = self._style_name("Verbatim Char")
        for node in _trim_citation_gap(nodes):
            self.inline(paragraph, node)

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
            keys = [(item.key, item.locator, item.prefix, item.label, item.suppress_author) for item in node.items]
            self.citations.cite(keys, narrative=node.narrative)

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
        # 脚注区与正文用同一条间隙规则：_run_xml 是手工拼的 XML，没有
        # _trim_cjk_gap 操作的 run 对象，所以在节点层用 _trim_citation_gap
        # 修（Citation 与 CrossRef 同走这一条）。
        runs = "".join(self._run_xml(node) for node in _trim_citation_gap(block.inlines))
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
        keys = [(item.key, item.locator, item.prefix, item.label, item.suppress_author) for item in node.items]
        segments = self.citations.cite(keys, narrative=node.narrative)
        inner = "".join(self._segment_run_xml(text, fmt) for text, fmt in segments)
        if self.model.meta.link_citations:
            anchor = _bookmark_name(keys[0][0])
            return f'<w:hyperlink w:anchor="{anchor}">{inner}</w:hyperlink>'
        return inner

    def _render_eq_number(self, chapter: str, index: int, in_appendix: bool = False) -> str:
        """按模板渲染编号。公式旁的编号与正文里的 `@eq-x` 走的是同一个函数——
        两处必须长得一样，否则就是同一个事实的两个真相源。

        附录里的公式用 `附录公式编号格式：` 那一行（没写就沿用正文的），因为
        「（附2-1）」和「（B-1）」是两种前缀，一个全局模板表达不了。
        """
        fmt = self.appendix_eq_number_format if in_appendix else self.eq_number_format
        if "{c}" in fmt:
            if not self.model.meta.chapters:
                raise UnsupportedFeature(t("writer.equation_chapter_without_yaml", self.lang))
            fmt = fmt.replace("{c}", str(chapter))
        return fmt.replace("{n}", str(index))

    def _resolve_crossref(self, target: str) -> str:
        """`@eq-a` → 「式（5-1）」/「Equation (5.1)」：前缀看 YAML 的 crossref，编号按同一份格式。"""
        if target.startswith("eq-"):
            prefix = self._crossref_prefixes.get("eq-prefix", "式")
        else:
            raise UnsupportedFeature(t("writer.crossref_type", self.lang, target=target))
        parts = self._eq_numbers.get(target)
        if parts is None:
            raise UnsupportedFeature(t("writer.crossref_missing", self.lang, target=target))
        return f"{prefix}{self._render_eq_number(*parts)}"

    def _new_paragraph(self, style: str | None = None):
        """按样式名新建段落；赋样式对象可省去 python-docx 的按名查表。

        名单写错是契约错误：抛 `UnsupportedFeature`，不退 Normal（见文件头）。
        None 表示不赋样式（调用方已决定用默认段落），不属回退。
        """
        paragraph = self.docx.add_paragraph()
        if style:
            obj = self._style_object(style)
            if obj is None:
                raise UnsupportedFeature(
                    t("writer.style_missing", self.lang, style=style)
                )
            paragraph.style = obj
        return paragraph

    def _style_object(self, name: str):
        """样式名 → 样式对象；比对不分大小写（Word 内置样式名存为小写 `heading 1`）。"""
        if self._style_objects is None:
            self._style_objects = {style.name.casefold(): style for style in self.docx.styles}
        return self._style_objects.get(name.casefold())

    def _style_name(self, name: str) -> str | None:
        """按名称取样式名（没有就返回 None，不静默套用别的样式）。"""
        if self._style_names is None:
            self._style_names = {style.name.casefold(): style.name for style in self.docx.styles}
        return self._style_names.get(name.casefold())

    def _style_ref(self, name: str) -> str:
        """样式名或 styleId → 该样式在本 docx 里的**名字**。

        `add_paragraph(style=…)` 按名字查；传 styleId（如 `SourceCode`）时 python-docx
        会退回按 id 查并发一条弃用警告。这里先换成名字，调用处不刷警告。
        """
        if self._style_refs is None:
            self._style_refs = {}
            for style in self.docx.styles:
                self._style_refs.setdefault(style.name.casefold(), style.name)
                self._style_refs.setdefault(style.style_id.casefold(), style.name)
        return self._style_refs.get(name.casefold(), name)

    def inline(self, paragraph, node: Inline) -> None:
        if isinstance(node, Code):
            run = paragraph.add_run(node.value)
            if self._verbatim_style:
                run.style = self._verbatim_style
        elif isinstance(node, Strong):
            self._styled(paragraph, node.children, bold=True)
        elif isinstance(node, Emphasis):
            self._styled(paragraph, node.children, italic=True)
        elif isinstance(node, Strikethrough):
            self._styled(paragraph, node.children, strike=True)
        elif isinstance(node, Underline):
            self._styled(paragraph, node.children, underline=True)
        elif isinstance(node, Superscript):
            self._styled(paragraph, node.children, superscript=True)
        elif isinstance(node, Subscript):
            self._styled(paragraph, node.children, subscript=True)
        elif isinstance(node, LineBreak):
            paragraph.add_run().add_break()
        elif isinstance(node, Math):
            try:
                nodes = latex_to_omml(node.latex, self.lang)
            except UnsupportedMath as exc:
                snippet = _snippet(node.latex, 30)
                raise UnsupportedFeature(t("writer.inline_equation_failed", self.lang,
                                           snippet=snippet, err=exc)) from exc
            paragraph._p.append(self._omath(nodes))
        elif isinstance(node, Link):
            self._hyperlink(paragraph, node)
        elif isinstance(node, CrossRef):
            self._trim_cjk_gap(paragraph)
            paragraph.add_run(self._resolve_crossref(node.target))
        elif isinstance(node, Citation):
            if self.citations is None:
                raise UnsupportedFeature(t("writer.citation_without_bibliography", self.lang))
            keys = [(item.key, item.locator, item.prefix, item.label, item.suppress_author) for item in node.items]
            segments = self.citations.cite(keys, narrative=node.narrative)
            # 中文行文里「基石 [1]」应为「基石[1]」；西文保留空格
            if not node.narrative:
                self._trim_cjk_gap(paragraph)
            if self.model.meta.link_citations:
                self._linked_run(paragraph, segments, _bookmark_name(keys[0][0]))
            else:
                for text, fmt in segments:
                    self._run_element(paragraph._p, text, fmt)
        elif isinstance(node, FootnoteRef):
            self._footnote_reference(paragraph, node.label)
        else:
            paragraph.add_run(getattr(node, "value", str(node)))

    @staticmethod
    def _trim_cjk_gap(paragraph) -> None:
        """中文后面的那个空格要去掉：引文、交叉引用都走同一条规则。"""
        if not paragraph.runs:
            return
        last = paragraph.runs[-1]
        if last.text.endswith(" ") and _ends_with_cjk(last.text):
            last.text = last.text.rstrip() or " "

    def _linked_run(self, paragraph, segments, anchor: str) -> None:
        """引文跳到文末对应条目（Word 内链）。片段里的格式（Nature 的上标编号）要保留。"""
        element = parse_xml(f'<w:hyperlink {nsdecls("w")} w:anchor="{anchor}"/>')
        for text, fmt in segments:
            element.append(self._run_element(element, text, fmt))
        paragraph._p.append(element)

    @staticmethod
    def _run_element(parent, text: str, fmt: dict):
        """在给定父元素下造一个带格式的 run；hyperlink / 普通段落共用。"""
        run = parent.makeelement(qn("w:r"), {})
        if fmt:
            rpr = run.makeelement(qn("w:rPr"), {})
            for name, tag in (("bold", "b"), ("italic", "i"), ("strike", "strike")):
                if fmt.get(name):
                    rpr.append(run.makeelement(qn(f"w:{tag}"), {}))
            if fmt.get("superscript"):
                el = run.makeelement(qn("w:vertAlign"), {})
                el.set(qn("w:val"), "superscript")
                rpr.append(el)
            if fmt.get("subscript"):
                el = run.makeelement(qn("w:vertAlign"), {})
                el.set(qn("w:val"), "subscript")
                rpr.append(el)
            run.append(rpr)
        # 制表符在 OOXML 里是 `<w:tab/>`，写进 `<w:t>` 会被 Word 当普通空白；
        # `display="block"` 的换行同理，落成 `<w:br/>`。
        for line_index, line in enumerate(text.split(LINE_BREAK)):
            if line_index:
                run.append(run.makeelement(qn("w:br"), {}))
            for index, chunk in enumerate(line.split("\t")):
                if index:
                    run.append(run.makeelement(qn("w:tab"), {}))
                if chunk:
                    t = run.makeelement(qn("w:t"), {})
                    t.text = chunk
                    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                    run.append(t)
        return run

    def _hyperlink(self, paragraph, node: Link) -> None:
        """超链接是关系（r:id）+ `w:hyperlink`，不是普通 run。"""
        from docx.oxml.ns import nsdecls as _nsdecls

        r_id = paragraph.part.relate_to(node.url, RT.HYPERLINK, is_external=True)
        element = parse_xml(
            f'<w:hyperlink {_nsdecls("w", "r")} r:id="{r_id}"/>'
        )
        style = self._style_name("Hyperlink")
        for text, fmt in self._flatten_text(node.children):
            run = element.makeelement(qn("w:r"), {})
            rpr = run.makeelement(qn("w:rPr"), {})
            if style:
                rpr.append(run.makeelement(qn("w:rStyle"), {qn("w:val"): style.replace(" ", "")}))
            for name in ("bold", "italic", "strike", "underline"):
                if fmt.get(name):
                    rpr.append(run.makeelement(qn(f"w:{_W_FMT[name]}"), {}))
            for name in ("superscript", "subscript"):
                if fmt.get(name):
                    el = run.makeelement(qn("w:vertAlign"), {qn("w:val"): name})
                    rpr.append(el)
            if len(rpr):
                run.append(rpr)
            t = run.makeelement(qn("w:t"), {})
            t.text = text
            t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            run.append(t)
            element.append(run)
        paragraph._p.append(element)

    def _prose_text(self) -> str:
        """正文文字的前一小段：判语种用，不需要全量。"""
        parts: list[str] = []
        for block in self.model.blocks:
            if isinstance(block, (Heading, Paragraph)):
                parts.append(_plain_text(block.inlines))
            if sum(len(p) for p in parts) > 800:
                break
        return "\n".join(parts)

    def _flatten_text(self, nodes, fmt=None):
        """把带格式的行内树摊平成 (文本, 格式) 序列，供超链接这类要自己造 run 的地方用。"""
        fmt = dict(fmt or {})
        for node in nodes:
            if isinstance(node, Code):
                yield node.value, fmt
            elif isinstance(node, LineBreak):
                continue  # 链接文字里的换行没有落点，跳过
            elif type(node) in self._FORMAT_ATTR:
                yield from self._flatten_text(node.children, {**fmt, self._FORMAT_ATTR[type(node)]: True})
            else:
                text = getattr(node, "value", None)
                if text is None:
                    raise UnsupportedFeature(t("writer.link_child", self.lang,
                                               type=type(node).__name__))
                yield text, fmt

    _FORMAT_ATTR = {
        Strong: "bold",
        Emphasis: "italic",
        Strikethrough: "strike",
        Underline: "underline",
        Superscript: "superscript",
        Subscript: "subscript",
    }

    def _styled(self, paragraph, children, **fmt) -> None:
        """把一层格式作用到子节点上；子节点还是容器就递归合并——`***粗斜体***` 要能落成
        一个既粗又斜的 run，而不是报错。"""
        for child in children:
            if isinstance(child, Code):
                run = paragraph.add_run(child.value)
                if self._verbatim_style:
                    run.style = self._verbatim_style
                self._apply_font(run, fmt)
            elif type(child) in self._FORMAT_ATTR:
                self._styled(paragraph, child.children, **{**fmt, self._FORMAT_ATTR[type(child)]: True})
            elif isinstance(child, Math):
                paragraph._p.append(self._omath(latex_to_omml(child.latex, self.lang)))
            elif hasattr(child, "children"):
                raise UnsupportedFeature(t("writer.inline_format_child", self.lang,
                                           type=type(child).__name__))
            else:
                text = getattr(child, "value", None)
                if text is None:
                    raise UnsupportedFeature(t("writer.inline_node", self.lang,
                                               type=type(child).__name__))
                run = paragraph.add_run(text)
                self._apply_font(run, fmt)

    @staticmethod
    def _apply_font(run, fmt: dict) -> None:
        for key, value in fmt.items():
            setattr(run.font, key, value)


def write_docx(
    model: Document,
    template: Path | str,
    output: Path | str,
    citations=None,
    base_dir: Path | str | None = None,
    equation_number_placement: str = "right",
    equation_number_format: str = "",
    appendix_equation_number_format: str = "",
    no_row_split: bool = False,
    repeat_header: bool = False,
    table_space_after: float = 0.0,
    provenance: str = "",
    header_styles: Optional[set[str]] = None,
    lang: Optional[str] = None,
    doc_lang: Optional[str] = None,
    section_roles=None,
) -> Path:
    """把文档模型写成 .docx。模板提供 styles.xml（由格式要求文件生成）。

    `citations` 是 `transform.citations.CitationEngine`：有文献库时传进来，文献引用与
    文末列表都由它渲染；不传时遇到 citation 会明确失败。
    `base_dir` 是稿件所在目录：稿里的图片路径都是相对它的，不能按进程 cwd 解析——
    否则从别的目录调用时图全找不到（预览与流水线走的是同一个入口）。
    `equation_number_placement`：`right` 编号靠版心右边（默认），`inline` 紧跟公式。
    `equation_number_format`：编号外观模板（`（{c}-{n}）`）；空串按语种给默认。
    `appendix_equation_number_format`：附录里的编号外观；空串沿用上面那套。
    `header_styles`：声明了「加入页眉 / join-header」的样式名集合；为 None 时从模板
    `/customXml/mdw_meta.xml` 读取。
    `doc_lang`：稿件语言（`zh` / `en`），决定交叉引用前缀与默认编号外观；不传才看正文启发式。
    """
    if header_styles is None:
        effective_header_styles = read_header_styles_meta(template) or set()
    else:
        effective_header_styles = set(header_styles)

    docx = open_docx(str(template))
    writer = _Writer(
        model,
        docx,
        citations=citations,
        base_dir=base_dir,
        equation_number_placement=equation_number_placement,
        equation_number_format=equation_number_format,
        appendix_equation_number_format=appendix_equation_number_format,
        no_row_split=no_row_split,
        repeat_header=repeat_header,
        table_space_after=table_space_after,
        header_styles=effective_header_styles,
        lang=lang,
        doc_lang=doc_lang,
        section_roles=section_roles,
    )
    writer.write()
    # 这是成品写出口，不是模板生成器：无论调用方是否显式传 `header_styles`，产物都得
    # 自称 product。否则默认库调用会保留模板的 kind="template"，反推器照样接受成品。
    write_header_styles_meta(docx, effective_header_styles, kind="product")
    if provenance:
        # 产物要能自证出处：版本与用的是哪份格式文件。只写固定字符串，不写时间戳，
        # 否则同一份稿件重复导出就不再逐字节一致了。
        docx.core_properties.comments = provenance
    out = Path(output)
    # 先写同目录临时文件，成功后再原子替换：写一半失败时，目标位置上一版成品仍然完好。
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{out.stem}.", suffix=".docx.tmp", dir=out.parent
    )
    os.close(fd)
    tmp = Path(tmp_name)
    order_header_footer_references(docx.element)
    try:
        docx.save(str(tmp))
        # 时间戳钉死：同一份稿件重复导出要逐字节一致，否则 Git 里每次都是「内容没改却变了」
        normalize_zip(tmp)
        os.replace(tmp, out)
    finally:
        tmp.unlink(missing_ok=True)
    return out
