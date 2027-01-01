"""底模注入的共享类型、OOXML 名称与包内基础操作。

这里只放被体检、合并与验真共同依赖、且不表达流程决策的部分。对外入口固定在
`md_to_word.template.base_inject`，内部模块都依赖这里，避免彼此反向导入。
"""

from __future__ import annotations

import copy
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

from md_to_word.utils.xml import parse_xml

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
R_EMBED = R + "embed"
R_ID = R + "id"
R_LINK = R + "link"
# 正文里所有"指向包内别处"的属性，都要随节点一起重挂
_R_ATTRS = (R_ID, R_EMBED, R_LINK)
# 节属性里的页眉页脚引用例外：它们是**部件**的入口，由 copy_hf 专门处理（要重写域代码）
_HF_REF_TAGS = (W + "headerReference", W + "footerReference")

_HEADER_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"
_FOOTER_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"
_NOTE_SHELL = {
    "footnotes.xml": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:footnotes xmlns:w="{W[1:-1]}">'
        '<w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>'
        '<w:footnote w:type="continuationSeparator" w:id="0">'
        '<w:p><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>'
        "</w:footnotes>"
    ),
    "endnotes.xml": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:endnotes xmlns:w="{W[1:-1]}">'
        '<w:endnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:endnote>'
        '<w:endnote w:type="continuationSeparator" w:id="0">'
        '<w:p><w:r><w:continuationSeparator/></w:r></w:p></w:endnote>'
        "</w:endnotes>"
    ),
}

_EMPTY = {
    "header": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              f'<w:hdr xmlns:w="{W[1:-1]}"><w:p/></w:hdr>',
    "footer": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              f'<w:ftr xmlns:w="{W[1:-1]}"><w:p/></w:ftr>',
}

# 比对封面时允许的坐标误差（磅）。Word 两次渲染同一份文件不会差，这里留一点余量
# 吸收 PDF 坐标变换与浮点取整。
_TOL = 0.5


class BaseTemplateError(Exception):
    """底模不能这么用。消息直接给人看，带上具体原因。"""

    def __init__(self, reason: str, notes: list[str] | None = None):
        super().__init__(reason)
        self.reason = reason
        self.notes = notes or []


@dataclass
class BaseOutcome:
    """灌入结果：**验到哪一层**是结果的一部分，不是文案自己说了算。

    以前日志里那句「与原件逐页一致」是写死的，没有 Word 的机器上照样打印，紧接着又提醒
    「只做了结构验真」——两行互相打脸，而用户对这条路径的信任正来自那行字。
    """

    cover_sections: int
    layout_verified: bool
    notes: list[str] = field(default_factory=list)
    # 未做版面验真的原因："unavailable"（无 Word）或 "markup"（底模带批注/修订）。
    # 进度日志据此说实情，不能把主动跳过说成环境缺依赖。
    layout_skip_reason: str | None = None


@dataclass
class BaseReport:
    """底模体检结果。blocking 非空就**不生成**。"""

    blocking: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.blocking


def _part(doc, member: str):
    """按部件名后缀查找包内部件；找不到返回 None。"""
    return next(
        (p for p in doc.part.package.iter_parts() if str(p.partname).endswith(member)), None
    )


def _part_bytes(path: Path, member: str) -> bytes | None:
    try:
        with zipfile.ZipFile(path) as z:
            return z.read(f"word/{member}")
    except (OSError, KeyError, zipfile.BadZipFile):
        return None


def _rels_of(path: Path, member: str) -> list:
    try:
        with zipfile.ZipFile(path) as z:
            if member not in z.namelist():
                return []
            return list(parse_xml(z.read(member)))
    except (OSError, zipfile.BadZipFile, etree.XMLSyntaxError):
        return []


def _canon(el) -> bytes:
    """去掉 Word 每次保存都会漂移的会话号后，对 XML 节点做规范化序列化。"""
    x = copy.deepcopy(el)
    for node in x.iter():
        for attr in list(node.attrib):
            if attr.startswith(W + "rsid") or attr.endswith(("}paraId", "}textId")):
                del node.attrib[attr]
    return etree.tostring(x, method="c14n")


def _match_text(text: str) -> str:
    """切点匹配用的归一形式：NFKC 折掉全半角（Ｖ１．０→V1.0），去空白，大小写不敏感。

    繁简不转换：那需要一张对照表，猜错比报「找不到」更糟；错误信息里说清楚。
    """
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or "")).casefold()
