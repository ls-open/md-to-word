"""md_to_word.model.document — 文档模型（整个转换的地基）。

这一层只描述「文档是什么」，不描述「怎么写成 OOXML」，也不描述「格式要求长什么样」。
三层的关系：

    契约 Markdown  --reader-->  文档模型  --writer-->  OOXML
                                  ↑
                          format.txt（样式参数）

模型的有意取舍：
- 段落带的是 **Word 样式名**（`Abstract`），不是用户写的语义名（`摘要`）。语义名到样式名的
  映射属于格式契约层，在读取阶段就解掉，写入阶段不再做判断。
- 表题、表注是**独立段落**，不挂在表格上。Word 里题注本来就是一个带样式的段落，
  表格是另一个对象；合并会把作者写的两行捏成一行，还会让「表格清单」里那些不依附表格的
  题注无法表达。位置由**顺序**决定，同页由**样式的分页控制**决定，都不需要模型来管。
- 引文与交叉引用分成两种内联节点：`Citation` 走文献库，`CrossRef` 走稿内标签。二者
  共用 `@` 语法，但语义完全不同，模型里不合并。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Union

from md_to_word.utils.text_syntax import ends_with_cjk

# 列表最多三级：Word 的编号级别能到九级，但三级之后在 A4 版心里已经没有可读的行宽，
# 多出来的层级只会让「同一份稿件的两种写法」导出成看不出差别的两个结果。
# 读取（判层级）与写出（生成编号定义）共用这一个上限。
MAX_LIST_LEVEL = 2


# ── 内联层 ──────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Text:
    """纯文本。"""

    value: str


@dataclass(frozen=True)
class LineBreak:
    """段内换行（稿件的行尾 `\\` 或两个空格）——换行不换段，段落属性仍是一套。"""


@dataclass(frozen=True)
class Strong:
    children: tuple["Inline", ...]


@dataclass(frozen=True)
class Emphasis:
    children: tuple["Inline", ...]


@dataclass(frozen=True)
class Strikethrough:
    children: tuple["Inline", ...]


@dataclass(frozen=True)
class Underline:
    children: tuple["Inline", ...]


@dataclass(frozen=True)
class Code:
    """行内代码，落 VerbatimChar。"""

    value: str


@dataclass(frozen=True)
class Superscript:
    children: tuple["Inline", ...]


@dataclass(frozen=True)
class Subscript:
    children: tuple["Inline", ...]


@dataclass(frozen=True)
class Math:
    """行内公式，LaTeX 原文。"""

    latex: str


@dataclass(frozen=True)
class Link:
    children: tuple["Inline", ...]
    url: str


@dataclass(frozen=True)
class CitationItem:
    """一条引文：key 加上可选的页码、前缀与定位符标签。"""

    key: str
    prefix: str = ""
    locator: str = ""
    label: str = "page"     # CSL 的定位符标签：page / chapter / section / paragraph / figure…
    suppress_author: bool = False   # Pandoc 的 `[-@key]`：只出年份，不出作者


@dataclass(frozen=True)
class Citation:
    """文献引用。narrative=True 表示 `@key` 叙述式（作者作句子主语）。"""

    items: tuple[CitationItem, ...]
    narrative: bool = False


@dataclass(frozen=True)
class CrossRef:
    """稿内交叉引用（`@eq-x`）。与文献引用是两回事，不合并。"""

    target: str


@dataclass(frozen=True)
class FootnoteRef:
    """脚注引用；正文内容在 Document.footnotes 里。"""

    label: str


Inline = Union[
    Text, LineBreak, Strong, Emphasis, Strikethrough, Underline, Code,
    Superscript, Subscript, Math, Link, Citation, CrossRef, FootnoteRef,
]


def inline_plain_text(nodes, *, include_code: bool = False, line_break: str = "",
                      on_footnote_ref=None) -> str:
    """行内节点里真正的文字：唯一一份递归，参数定三处用途的差异。

    - 写出器（语种兜底/标题识别）：`include_code=False`——代码不算正文，
      与 `config.looks_chinese`「代码不算正文」同口径；
    - 流水线封面哨兵 `_first_texts`：`include_code=True`——代码开头也要能定位；
    - 防丢检查（postflight）：`include_code=True, line_break="\\n",
      on_footnote_ref=referenced.add`——代码计入核对、换行作分隔、
      脚注引用要收集才知道哪些脚注定义该进账。

    Math/Citation/CrossRef 无正文文字（渲染成公式/编号/文献表），恒不取。
    """
    out: list[str] = []

    def walk(node) -> None:
        if isinstance(node, Text):
            out.append(node.value)
        elif isinstance(node, Code):
            if include_code:
                out.append(node.value)
        elif isinstance(node, LineBreak):
            if line_break:
                out.append(line_break)
        elif isinstance(node, FootnoteRef):
            if on_footnote_ref is not None:
                on_footnote_ref(node.label)
        else:
            children = getattr(node, "children", None)
            if children:
                for child in children:
                    walk(child)

    for node in nodes:
        walk(node)
    return "".join(out)


def _starts_with_citation(node) -> bool:
    if isinstance(node, (Citation, CrossRef)):
        return True
    children = getattr(node, "children", None)
    if not children:
        return False
    for child in children:
        if isinstance(child, Text) and not child.value.strip():
            continue
        return _starts_with_citation(child)
    return False


def trim_citation_gap(nodes) -> list:
    """删除中文与 Citation/CrossRef 之间的语法空格：`认知负荷 [1]` → `认知负荷[1]`。

    稿子里的空格是 Markdown 语法要求（`@key` 前必须断开），不是作者想印的；
    西文行文（`as shown in [9]`）照留。容器（加粗、链接等）以引用开头时，
    修剪发生在容器之前的那个文本节点上。
    """
    out: list = []
    for node in nodes:
        if _starts_with_citation(node) and out and isinstance(out[-1], Text):
            prev = out[-1]
            if prev.value.endswith((" ", " ")):
                if not prev.value.strip() and len(out) >= 2:
                    if ends_with_cjk(inline_plain_text([out[-2]], include_code=True)):
                        out.pop()
                elif ends_with_cjk(prev.value):
                    out[-1] = Text(prev.value.rstrip("  "))
        out.append(node)
    return out


# ── 块层 ────────────────────────────────────────────────────────────────

@dataclass
class Heading:
    level: int
    inlines: list[Inline] = field(default_factory=list)
    listed: bool = True
    appendix_label: Optional[str] = None  # 一级附录标题的标识；None 不是附录，"" 是附录但没写标识


@dataclass
class Paragraph:
    """普通段落。style 为 None 表示走默认正文流（正文/首段由排版阶段决定）。"""

    inlines: list[Inline] = field(default_factory=list)
    style: Optional[str] = None


@dataclass
class ListItem:
    """列表项。level 是缩进层级（0 起），ordered 为 None 表示跟随所属列表。"""

    blocks: list["Block"] = field(default_factory=list)
    level: int = 0
    ordered: Optional[bool] = None


@dataclass
class ListBlock:
    """有序/无序列表。`level_starts` 记录每一层第一个有序项的编号。"""

    items: list[ListItem] = field(default_factory=list)
    ordered: bool = False
    start: int = 1
    level_starts: dict[int, int] = field(default_factory=dict)


@dataclass
class TableCell:
    """一个锚点单元格；被合并覆盖的位置在逻辑网格里记为 `None`。"""

    inlines: tuple[Inline, ...] = ()
    colspan: int = 1
    rowspan: int = 1


@dataclass
class Table:
    """表格本体。表题/表注是它前后的独立段落（样式 Table Caption / Table Note）。

    `header` / `rows` 都是矩形逻辑网格：每个元素是该行的一列。合并区域的锚点
    保存一个 `TableCell`，其余覆盖位置为 `None`。管道表每格都是 1×1 的锚点；
    严格 HTML 表格可用 `rowspan` / `colspan` 形成合并区域。写出器与防丢检查
    只读取锚点，因此同一份内容不会因为覆盖格而重复计量。
    """

    header: list[list[Optional[TableCell]]] = field(default_factory=list)
    rows: list[list[Optional[TableCell]]] = field(default_factory=list)
    alignments: list[str | None] = field(default_factory=list)  # left / center / right / None=不表态
    widths: Optional[list[float]] = None  # 由分隔行短横线长短推出的相对比例


@dataclass
class Figure:
    """图片本体。题注用 `%% 图片题注 …` 单独成段，写在图前或图后由作者决定。

    `alt` 只承担无障碍替代文字：一个括号不兼两种语义。
    """

    path: str
    alt: str = ""
    width_cm: Optional[float] = None
    # `{width=50%}`：相对版心宽。百分比在写出时才解析——正文页边距来自格式文件，
    # 读取稿件时还不知道版心有多宽。
    width_percent: Optional[float] = None


@dataclass
class Equation:
    """独立成行的公式。label 用于 `@eq-…` 交叉引用。"""

    latex: str
    label: Optional[str] = None


@dataclass
class Quote:
    blocks: list["Block"] = field(default_factory=list)


@dataclass
class CodeBlock:
    value: str
    language: str = ""


@dataclass(frozen=True)
class PageBreak:
    pass


@dataclass(frozen=True)
class Toc:
    # None = 不指定：写出器按模板里实际声明的目录条目样式定级数（声明到几级就收几级）
    depth: int | None = None


@dataclass(frozen=True)
class SectionBreak:
    """分节符：给**它下面那一节**命名。

    `role` 为 None 表示普通分节，外观沿用格式文件的全局默认。节名对应的页码格式、
    页眉、页脚由格式文件声明；稿件只说「这是哪一节、从哪里开始」。

    标记出现在文档开头时只设置节名，不产生一个空节。
    """

    role: Optional[str] = None


Block = Union[
    Heading, Paragraph, ListBlock, Table, Figure, Equation,
    Quote, CodeBlock, PageBreak, Toc, SectionBreak,
]


# ── 文档 ────────────────────────────────────────────────────────────────

@dataclass
class Metadata:
    """YAML 前置区。只放**与位置无关**的配置：文献库、样式、交叉引用约定。

    标题、副标题、作者、日期**不在这里**：它们的位置本身就是排版的一部分（可能在封面
    之后、可能在第二页），YAML 管不住位置。这四项一律写成正文的样式行。
    """

    bibliography: Optional[str] = None
    csl: Optional[str] = None
    crossref: dict = field(default_factory=dict)
    chapters: bool = False
    link_citations: bool = True


@dataclass
class Footnote:
    label: str
    blocks: list[Block] = field(default_factory=list)


@dataclass
class Document:
    meta: Metadata = field(default_factory=Metadata)
    blocks: list[Block] = field(default_factory=list)
    footnotes: list[Footnote] = field(default_factory=list)
    doc_lang: str = ""  # 读取阶段定下：zh / zh-tw / en；写出器不再按正文猜

    def headings(self) -> list[Heading]:
        return [b for b in self.blocks if isinstance(b, Heading)]
