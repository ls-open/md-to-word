"""md_to_word.audit.postflight — 产物防丢完整性检查。

三样东西原稿有、产物就必须有：每一个数字串、每一个汉字、每一个拉丁词。前两者是
数值与中文内容，后者补上英文稿的缺口——英文整段消失时，产物照样打得开、退出码也还是 0。
"""

from __future__ import annotations

import re
import unicodedata
import zipfile
from collections import Counter
from pathlib import Path

from lxml import etree

from md_to_word.preprocessor.cleaner import strip_html_comments
from md_to_word.utils.skill_utils import split_frontmatter
from md_to_word.utils.text_syntax import CJK_RE
from md_to_word.utils.textio import read_text_file
from md_to_word.utils.xml import parse_xml

_RE_OPENXML_FENCE = re.compile(
    r"^(`{3}|~{3})\{=openxml\}.*?^\1\s*$", re.DOTALL | re.MULTILINE
)


def _missing(wanted: Counter, rendered: Counter) -> list[str]:
    return sorted((wanted - rendered).elements())


def _chinese_counts(text: str) -> Counter:
    return Counter(CJK_RE.findall(text))


def verify_chinese_integrity(md_path: Path | str, docx_path: Path | str) -> tuple[bool, list[str]]:
    """原稿里的汉字，产物里一个都不能少。返回 (是否齐全, 缺的字)。

    只比汉字：字母数字在公式、文献库、URL 里本来就该变形，比不出结论；汉字是纯内容。
    也是只查"少"不查"多"——目录、图片题注、编号都是引擎加上去的。
    """
    wanted = _chinese_counts(_source_content_text(md_path))
    if not wanted:
        return True, []
    missing = _missing(wanted, _chinese_counts(docx_text(docx_path)))
    return not missing, missing


class DocxPartDecodeError(ValueError):
    """产物的某个 XML part 不能按 UTF-8/XML 读取：读不出，不等于内容丢了。"""

    def __init__(self, part: str, err: Exception):
        super().__init__(f"docx part {part} is not valid UTF-8/XML: {err}")
        self.part = part
        self.err = err


_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
_TEXT_TAGS = {_W + "t", _M + "t"}
_BOUNDARY_TAGS = {_W + "tab", _W + "br", _W + "cr"}


def _paragraph_text(paragraph) -> str:
    """Read visible text from one paragraph without re-reading nested paragraphs."""
    chunks: list[str] = []

    def walk(container) -> None:
        for child in container:
            if child.tag == _W + "p":
                continue
            if child.tag in _TEXT_TAGS:
                if child.text:
                    chunks.append(child.text)
            elif child.tag in _BOUNDARY_TAGS:
                chunks.append(" ")
            else:
                walk(child)

    walk(paragraph)
    return "".join(chunks)


def docx_text(docx_path: Path | str) -> str:
    """正文 + 脚注 + 尾注的文字。脚注不在 document.xml 里，漏了就会把注释里的数字误判为丢失。

    页眉页脚**不算**：它们的内容来自要求文件而不是稿件，算进来只会让「正文里真的丢了
    一个数字」被页眉上恰好相同的数字盖过去——这是把闸门放松，不是修误报。

    一个词可能被 Word 拆进多个 `<w:t>`（部分加粗）或跨 `<w:br/>`。同一段里把 run 直接
    接起来、段与段之间留换行，才既不会把 `Hel` + `lo` 拆成两个词，也不会把相邻两段的
    末词与首词粘成一个。制表符/换行按分隔符算。
    """
    parts = []
    with zipfile.ZipFile(docx_path) as z:
        for name in z.namelist():
            if name == "word/document.xml" or name.startswith(("word/footnotes", "word/endnotes")):
                try:
                    xml = z.read(name).decode("utf-8")
                except Exception as exc:
                    # 解码失败不再跳过整 part：跳过会让 rendered 变空、missing
                    # 全量，看着是「全丢了」实则只是读不进来——抛硬错误由
                    # 调用方给出结构化失败，不许把读不出误报成丢字。
                    raise DocxPartDecodeError(name, exc) from exc
                try:
                    root = parse_xml(xml)
                except etree.XMLSyntaxError as exc:
                    raise DocxPartDecodeError(name, exc) from exc
                for para in root.iter(_W + "p"):
                    text = _paragraph_text(para)
                    if text:
                        parts.append(text)
    return "\n".join(parts)


_RE_DIGITS = re.compile(r"\d+")


def _numeric_counts(text: str) -> Counter:
    return Counter(_RE_DIGITS.findall(text))


def verify_numeric_integrity(
    md_path: Path | str, docx_path: Path | str,
    citation_keys: set[str] | None = None,
) -> tuple[bool, list[str]]:
    """比对原稿与产物中的所有数字串。返回 (是否全部保留, 丢失的数字列表)。

    以前只比三位以上小数（防浮点格式化掉精度）；但表格里的一整列整数、年份、
    样本量同样可能整块消失，而产物看上去没毛病。数字从**模型文本**取，公式、
    引文 key、链接地址、图片路径里的数字不参与比对——它们本来就不该逐字出现。
    """
    wanted = _numeric_counts(_source_content_text(md_path, citation_keys))
    if not wanted:
        return True, []

    missing = _missing(wanted, _numeric_counts(docx_text(docx_path)))
    return not missing, missing


# 拉丁/希腊/西里尔字母：覆盖英文正文与常见的带重音人名。汉字不在这里——
# 中文由上面的逐字守恒单独管，混在一起会因为分词边界产生误报。
_RE_LATIN = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿĀ-ɏḀ-ỿͰ-ϿЀ-ӿ]+")


def _latin_words(text: str) -> Counter:
    """大小写、全角、重音都归一后再数词。

    NFKD 会把 `é` 拆成 `e` + 组合符，把全角 `Ａ` 折回 `A`；去掉组合符与统一
    大小写后，"Café"/"CAFÉ"/"Cafe" 是同一个词，不会因为排版换了写法就误报。
    """
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return Counter(m.group(0).casefold() for m in _RE_LATIN.finditer(text))


def _source_content_text(
    md_path: Path | str,
    citation_keys: set[str] | None = None,
    *,
    manuscript_text: str | None = None,
) -> str:
    """原稿里真正会落成正文的文字。

    不直接拿 Markdown 原文数词：`#`、`**`、链接地址、引用键、公式、图片替代文字
    本来就不该出现在正文里。这里走与导出同一个读取器，只取会被写出的文本节点；
    数学、引文、交叉引用、脚注标记由引擎另行生成，不算原稿字符。
    """
    if manuscript_text is None:
        text, _ = read_text_file(md_path)
    else:
        text = manuscript_text
    _, text = split_frontmatter(text)
    text = strip_html_comments(text)
    text = _RE_OPENXML_FENCE.sub(" ", text)

    from md_to_word.model.document import (
        CodeBlock, Heading, ListBlock, Paragraph, Quote, Table, inline_plain_text,
    )
    from md_to_word.model.reader import read_markdown

    referenced: set[str] = set()

    def inline_text(inlines) -> str:
        # 实现收敛到 model.document.inline_plain_text：
        # Code 计入核对、换行作分隔、脚注引用收集到 referenced。
        # Math / Citation / CrossRef 无正文文字，恒不取（同旧口径）。
        return inline_plain_text(
            inlines, include_code=True, line_break="\n",
            on_footnote_ref=referenced.add,
        )

    def blocks_text(blocks) -> list[str]:
        out: list[str] = []
        for block in blocks:
            if isinstance(block, (Heading, Paragraph)):
                out.append(inline_text(block.inlines))
            elif isinstance(block, ListBlock):
                for item in block.items:
                    out.extend(blocks_text(item.blocks))
            elif isinstance(block, Table):
                for row in [*block.header, *block.rows]:
                    # 合并区域的覆盖格是 None；只数锚点内容，避免重复计量。
                    for cell in row:
                        if cell is not None:
                            out.append(inline_text(cell.inlines))
            elif isinstance(block, Quote):
                out.extend(blocks_text(block.blocks))
            elif isinstance(block, CodeBlock):
                out.append(block.value)
            # Figure 的 alt 进 descr；Equation 进 OMML；Toc/PageBreak/SectionBreak
            # 是结构指令，都不产生可逐字核对的正文。
        return out

    doc = read_markdown(text, citation_keys=citation_keys)
    parts = blocks_text(doc.blocks)
    for footnote in doc.footnotes:
        # 没被引用的脚注定义不会写进 footnotes.xml，不能进「必须出现」的账。
        if footnote.label in referenced:
            parts.extend(blocks_text(footnote.blocks))
    return "\n".join(parts)


def verify_latin_integrity(
    md_path: Path | str, docx_path: Path | str,
    citation_keys: set[str] | None = None,
) -> tuple[bool, list[str]]:
    """原稿里的英文/拉丁词，产物里一个都不能少。返回 (是否齐全, 缺的词)。

    只查"少"不查"多"：目录、题注编号、文献表都是引擎加上去的。用词频而不是集合，
    是因为同一个词重复出现时，丢其中一处同样要能看见。
    """
    wanted = _latin_words(_source_content_text(md_path, citation_keys))
    if not wanted:
        return True, []
    missing = _missing(wanted, _latin_words(docx_text(docx_path)))
    return not missing, missing


def verify_integrity(
    md_path: Path | str, docx_path: Path | str,
    citation_keys: set[str] | None = None,
    *,
    manuscript_text: str | None = None,
) -> tuple[str | None, list[str]]:
    """Run all three loss checks from one source snapshot and one DOCX read.

    Returns ``(kind, missing)`` for the first failing group in numeric, Chinese,
    Latin order, or ``(None, [])`` when every group is intact.
    """
    source = _source_content_text(md_path, citation_keys, manuscript_text=manuscript_text)
    rendered = docx_text(docx_path)
    for kind, count in (
        ("numeric", _numeric_counts),
        ("chinese", _chinese_counts),
        ("latin", _latin_words),
    ):
        wanted = count(source)
        if not wanted:
            continue
        missing = _missing(wanted, count(rendered))
        if missing:
            return kind, missing
    return None, []
