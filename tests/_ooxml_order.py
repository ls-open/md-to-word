"""OOXML 子元素顺序扫描：常驻测试与真实底模测试共用的一份。

schema 顺序错了 Word 会整项忽略且不报错。这里同时查三件事：

1. 已知属性容器内部的子元素顺序；
2. 属性容器（pPr/rPr/tblPr/tcPr…）必须是所在元素的第一个子元素；
3. body 的 sectPr 必须最后。

放在测试目录而不是包里：它只服务于验证，不是运行时能力。顺序表仍以
`template/core.py` 为唯一来源，这里只补 core 没覆盖的几张小表。
"""

from __future__ import annotations

import zipfile
from pathlib import Path

from lxml import etree

from md_to_word.template.core import (
    _PPR_ORDER,
    _RPR_ORDER,
    _SECTPR_ORDER,
    _SETTINGS_ORDER,
    _STYLE_ORDER,
    _TBLPR_ORDER,
    _TCPR_ORDER,
)

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

_TRPR_ORDER = [
    "cnfStyle", "divId", "gridBefore", "gridAfter", "wBefore", "wAfter",
    "cantSplit", "trHeight", "tblHeader", "tblCellSpacing", "jc", "hidden",
]
_TBLBORDERS_ORDER = ["top", "left", "bottom", "right", "insideH", "insideV"]
_PBDR_ORDER = ["top", "left", "bottom", "right", "between", "bar"]
_TBLSTYLEPR_ORDER = ["pPr", "rPr", "tblPr", "trPr", "tcPr"]
_TCMAR_ORDER = ["top", "left", "bottom", "right"]

ORDERS = {
    "pPr": _PPR_ORDER,
    "rPr": _RPR_ORDER,
    "sectPr": _SECTPR_ORDER,
    "tblPr": _TBLPR_ORDER,
    "tcPr": _TCPR_ORDER,
    "trPr": _TRPR_ORDER,
    "tblBorders": _TBLBORDERS_ORDER,
    "tcBorders": _TBLBORDERS_ORDER,
    "pBdr": _PBDR_ORDER,
    "tblStylePr": _TBLSTYLEPR_ORDER,
    "tcMar": _TCMAR_ORDER,
    "numPr": ["ilvl", "numId"],
    "style": _STYLE_ORDER,
    "settings": _SETTINGS_ORDER,
    "numbering": ["abstractNum", "num"],
}


def violations(path: Path | str) -> list[tuple]:
    """返回 (部件, 容器, 子元素顺序) 的违规列表；空表示全部通过。"""
    found: list[tuple] = []
    with zipfile.ZipFile(path) as archive:
        for part in archive.namelist():
            if not part.endswith(".xml"):
                continue
            try:
                root = etree.fromstring(archive.read(part))
            except etree.XMLSyntaxError:
                continue

            # 只看 `w:` 命名空间：真实底模里常带 `w14:glow`、`w14:shadow`
            # 这类扩展元素，它们不参与 transitional schema 的顺序。
            def w_children(element):
                return [
                    child for child in element
                    if isinstance(child.tag, str) and child.tag.startswith(W)
                ]

            for name, order in ORDERS.items():
                for element in root.iter(W + name):
                    seq = [etree.QName(child).localname for child in w_children(element)]
                    if name == "sectPr":
                        # headerReference/footerReference 在 schema 里是一个
                        # maxOccurs=6 的选择组，允许 header/footer 任意交错；
                        # 只要求它们都排在其余 sectPr 子元素之前。
                        refs = {"headerReference", "footerReference"}
                        first_rest = next(
                            (i for i, tag in enumerate(seq) if tag not in refs),
                            len(seq),
                        )
                        if any(tag in refs for tag in seq[first_rest:]):
                            found.append((part, name, seq))
                            continue
                        seq = [tag for tag in seq if tag not in refs]
                        order = [tag for tag in order if tag not in refs]
                    known = [order.index(tag) for tag in seq if tag in order]
                    if known != sorted(known):
                        found.append((part, name, seq))

            for paragraph in root.iter(W + "p"):
                seq = [etree.QName(child).localname for child in w_children(paragraph)]
                if "pPr" in seq and seq[0] != "pPr":
                    found.append((part, "pPr not first", seq[:4]))
            for run in root.iter(W + "r"):
                seq = [etree.QName(child).localname for child in w_children(run)]
                if "rPr" in seq and seq[0] != "rPr":
                    found.append((part, "rPr not first", seq[:4]))
            for table in root.iter(W + "tbl"):
                seq = [etree.QName(child).localname for child in w_children(table)]
                if not seq or seq[0] != "tblPr":
                    found.append((part, "tblPr not first", seq[:4]))
            for row in root.iter(W + "tr"):
                seq = [etree.QName(child).localname for child in w_children(row)]
                if not seq or seq[0] not in ("tblPrEx", "trPr", "tc"):
                    found.append((part, "tr bad first", seq[:4]))
            for cell in root.iter(W + "tc"):
                seq = [etree.QName(child).localname for child in w_children(cell)]
                if not seq or seq[0] != "tcPr":
                    found.append((part, "tcPr not first", seq[:4]))

            body = root.find(W + "body")
            if body is not None:
                seq = [etree.QName(child).localname for child in w_children(body)]
                if "sectPr" in seq and seq[-1] != "sectPr":
                    found.append((part, "body sectPr not last", seq[-3:]))
    return found


def assert_ooxml_order(path: Path | str) -> None:
    bad = violations(path)
    assert not bad, f"{Path(path).name}: {bad[:8]}"
