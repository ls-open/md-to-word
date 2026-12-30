"""写出器共用的常量、异常与无状态辅助函数。"""

from __future__ import annotations

import hashlib
import re

from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import nsmap

from md_to_word.model.document import Block, Paragraph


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


class UnsupportedFeature(NotImplementedError):
    """模型里有、但写出器还没实现的结构。"""


def _notes_nsdecls() -> str:
    """脚注部件的根元素要声明所有可能用到的前缀。

    脚注正文是拼字符串拼出来的，里面有超链接就是 `r:id`、有行内公式就是 `m:oMath`。
    根上只声明 `w:`，整份 footnotes.xml 就不是合法 XML——Word 直接判文件损坏。
    与其逐个补前缀（补漏一个又是一次），不如一次把它们全声明上：多余的声明没有副作用。
    """
    return " ".join(f'xmlns:{p}="{u}"' for p, u in nsmap.items() if p != "xml")


def _snippet(latex: str, limit: int) -> str:
    """报错里引一段公式：超长就截断并补省略号，切口才不会被误读成公式本身少了东西。"""
    flat = " ".join(latex.split())
    return flat if len(flat) <= limit else flat[:limit].rstrip() + "…"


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


def _is_table_note(block: Block) -> bool:
    """表注是表格的一部分：`%% 表注 …` 那一段紧跟在表格下面，算表格的尾巴。"""
    if not isinstance(block, Paragraph):
        return False
    return (block.style or "").replace(" ", "").lower() == "tablenote"


def _is_exhibit_note(block: Block) -> bool:
    """题注与表注是图表对象的附属信息，不参与普通正文首段的计数。"""
    if not isinstance(block, Paragraph):
        return False
    style = (block.style or "").replace(" ", "").lower()
    return style in ("tablecaption", "imagecaption", "tablenote")
