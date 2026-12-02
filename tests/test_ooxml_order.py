"""一份组合稿件的 OOXML 子元素顺序：schema 顺序错了 Word 会整项忽略，且不报错。

单点测试各自只盯自己那一块；这里把所有会写 pPr / rPr / sectPr / tblPr / tcPr 的功能
放进同一份稿子，按 `core` 里的顺序表扫一遍产物。这样新增一个「追加到末尾」的写入点时，
不必等 Word 目检才发现。
"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

from lxml import etree

from md_to_word.pipeline import ExportOptions, run_export_pipeline
from md_to_word.template.core import (
    _PPR_ORDER,
    _RPR_ORDER,
    _SECTPR_ORDER,
    _SETTINGS_ORDER,
    _STYLE_ORDER,
    _TBLPR_ORDER,
    _TCPR_ORDER,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
PRESET = REPO_ROOT / "src" / "md_to_word" / "presets" / "zh-academic.txt"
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

MANUSCRIPT = """{{< section 封面 >}}

%% 文档标题 组合稿件

{{< section 前置 >}}

%% 摘要标题 摘要

%% 摘要 摘要正文。

{{< section 正文 >}}

# 第一章 引言

![](pic.png){width=4cm}

%% 图片题注 图 1 示意

| 甲 | 乙 |
|:--|--:|
| 1 | 2 |

%% 表题 **表 1** 示例

%% 表注 注：示例。

$$E = mc^2$$ {#eq-a}

- 第一项
- 第二项

脚注[^n]。

[^n]: 脚注正文。
"""


def test_one_combined_document_has_no_order_violations(tmp_path: Path) -> None:
    shutil.copyfile(REPO_ROOT / "demo" / "00_quickstart" / "page-1.png", tmp_path / "pic.png")
    manuscript = tmp_path / "m.md"
    manuscript.write_text(MANUSCRIPT, encoding="utf-8")
    out = tmp_path / "out.docx"

    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=out, format_path=PRESET,
    ))
    assert result.returncode == 0, result.errors

    archive = zipfile.ZipFile(out)
    document_xml = archive.read("word/document.xml").decode("utf-8")
    # 先确认这份稿子真的覆盖了会写这些属性的路径，否则下面的扫描是空转。
    assert "md2word-equation" in document_xml
    assert "<w:tblCaption" in document_xml
    assert "<w:keepNext" in document_xml
    assert "headerReference" in document_xml and "footerReference" in document_xml

    for part in archive.namelist():
        if not part.endswith(".xml"):
            continue
        try:
            root = etree.fromstring(archive.read(part))
        except etree.XMLSyntaxError:
            continue
        for name, order in ORDERS.items():
            for element in root.iter(W + name):
                seq = [etree.QName(child).localname for child in element]
                known = [order.index(tag) for tag in seq if tag in order]
                assert known == sorted(known), (part, name, seq)
