"""md_to_word.writer.docx_writer — 文档模型 → .docx。

这是自研写出器：主体是机械映射——样式名、段落顺序、表格线宽
这些决定在读取阶段和格式契约里已经定完。写出一层如果再"猜"，就等于把判据藏到了渲染里。

但有几类判断在写出时才算得出来（模板样式链、最终 sectPr），它们是**明列的例外**，
不在此假装不存在：

- 编号默认外观 `_default_eq_format`、交叉引用前缀；文档语言由模型或调用参数给定；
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
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Optional

from docx import Document as open_docx

from md_to_word.config import default_crossref_prefixes
from md_to_word.i18n import t
from md_to_word.model.document import Document, Table
from md_to_word.model.numbering import (
    AppendixLabelMissing,
    EquationNumberingError,
    collect_equation_numbers,
)
from md_to_word.template.core import order_header_footer_references
from md_to_word.template.decor import read_header_styles_meta, write_header_styles_meta
from md_to_word.utils.docx_zip import normalize_zip
from md_to_word.writer._block_mixin import BlockMixin
from md_to_word.writer._common import (
    UnsupportedFeature,
    _ALIGN as _ALIGN,
    _DECOR_CONTAINERS as _DECOR_CONTAINERS,
    _LIST_HANGING_TWIPS as _LIST_HANGING_TWIPS,
    _LIST_STEP_TWIPS as _LIST_STEP_TWIPS,
    _QUOTE_LEFT_TWIPS as _QUOTE_LEFT_TWIPS,
    _W_FMT as _W_FMT,
    _bookmark_name as _bookmark_name,
    _default_eq_format,
    _escape as _escape,
    _is_table_note,
    _notes_nsdecls as _notes_nsdecls,
    _snippet as _snippet,
)
from md_to_word.writer._footnote_mixin import FootnoteMixin
from md_to_word.writer._inline_mixin import InlineMixin
from md_to_word.writer._section_mixin import SectionMixin, _xml_has_page_field
from md_to_word.writer._style_mixin import (
    StyleMixin,
    _copy_prop as _copy_prop,
    _fill_props as _fill_props,
)
from md_to_word.writer._table_figure_mixin import TableFigureMixin
from md_to_word.utils.ooxml_fields import W as _W, split_field_instruction  # noqa: F401


def _field_head(instruction: str) -> str:
    """Compatibility wrapper for the old module-level field helper."""
    return split_field_instruction(instruction)[0]


class _Writer(
    BlockMixin,
    TableFigureMixin,
    InlineMixin,
    FootnoteMixin,
    SectionMixin,
    StyleMixin,
):
    """文档模型写出器；状态留在实例上，具体职责由内聚 mixin 承担。"""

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
        self._style_objects: dict | None = None
        self._compact_style = self._style_name("Compact")
        self._footnote_ids: dict[str, int] = {}
        self._eq_numbers: dict[str, tuple[str, int, bool]] = {}  # 标签 → (章号/附录标识, 序号, 是否附录)
        # 测宽类缓存：样式表在写出期间不变、编号预扫后不变；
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
        # 文档语言决定交叉引用前缀与公式编号外观。读取阶段已写进模型；直接构造
        # 模型或需要覆盖时用参数。两处都没有就报错，不再按正文猜。
        resolved_doc_lang = doc_lang or self.model.doc_lang
        if resolved_doc_lang not in ("zh", "zh-tw", "en"):
            raise ValueError(
                "doc_lang is required: set Document.doc_lang or pass doc_lang=zh|zh-tw|en"
            )
        chinese = resolved_doc_lang != "en"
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

    @staticmethod
    def _page_field_present(blob: bytes) -> bool:
        # Resolve through this module at call time so the historical
        # ``docx_writer._xml_has_page_field`` replacement seam still works.
        return _xml_has_page_field(blob)

    # ── 入口 ─────────────────────────────────────────────────────────
    def write(self) -> None:
        body = self.docx.element.body
        for paragraph in list(self.docx.paragraphs):  # 模板自带的空段落
            if not paragraph.text.strip():
                body.remove(paragraph._element)

        try:
            self._eq_numbers = collect_equation_numbers(
                self.model.blocks,
                chaptered="{c}" in self.eq_number_format,
                appendix_chaptered="{c}" in self.appendix_eq_number_format,
            )
        except EquationNumberingError as exc:
            raise UnsupportedFeature(t(
                "writer.equation_before_first_heading", self.lang, label=exc.label,
            )) from exc
        except AppendixLabelMissing:
            raise UnsupportedFeature(
                t("writer.appendix_label_missing", self.lang)
            ) from None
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
        self._write_bibliography(fallback=True)
        if self._footnote_ids:
            self._write_footnotes()
        self._finish_sections()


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
    export_info: Optional[dict] = None,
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
    `doc_lang`：稿件语言（`zh` / `zh-tw` / `en`），决定交叉引用前缀与默认编号外观。
    不传时取 `Document.doc_lang`（读取阶段写入）；两处都没有则报错，不按正文猜。

    手工构造模型（不经 `read_markdown`）时，写出器只认模型字段：附录一级标题要设
    `Heading.appendix_label`；文献插点认的是正文里的 `%% 参考文献标题` 行。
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
    write_header_styles_meta(
        docx, effective_header_styles, kind="product", export_info=export_info
    )
    if provenance:
        # 旧读取器与盲审清理认识这条固定标记。结构化导出信息放在 mdw_meta.xml；
        # 这里不写外部格式文件名，避免把学校或项目名称带进文档属性。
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
