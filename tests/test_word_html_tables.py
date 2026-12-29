"""真实 Microsoft Word 中的 HTML 合并表格：跨页重复表头与另存保真。"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from zipfile import ZipFile

from lxml import etree
import pytest

from md_to_word.pipeline import ExportOptions, run_export_pipeline
from md_to_word.visual_qa.word_pdf import can_render_word_pdf

pytestmark = [
    pytest.mark.word,
    pytest.mark.skipif(not can_render_word_pdf()[0], reason="需要本机 Microsoft Word"),
]

REPO_ROOT = Path(__file__).resolve().parents[1]
RENDER_SCRIPT = REPO_ROOT / "src" / "md_to_word/resources/render_via_word.sh"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _pdf_pages_text(pdf: Path) -> list[str]:
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(pdf)
    try:
        pages = []
        for page in document:
            textpage = page.get_textpage()
            try:
                pages.append(textpage.get_text_range())
            finally:
                textpage.close()
        return pages
    finally:
        document.close()


def _merged_table_markdown() -> str:
    body_rows: list[str] = []
    # 每三行一组，组名纵向合并；45 行足以跨页，正文里也能看到 vMerge。
    for group in range(15):
        base = group * 3
        body_rows.append(
            f'<tr><td rowspan="3">第{group + 1:02d}组</td>'
            f'<td>观测{base + 1:02d}</td><td>{base + 1}.1</td><td>{base + 1}.2</td></tr>'
        )
        for offset in (2, 3):
            number = base + offset
            body_rows.append(
                f'<tr><td>观测{number:02d}</td><td>{number}.1</td><td>{number}.2</td></tr>'
            )
    return (
        "{{< toc >}}\n\n# 一 合并表格实机验证\n\n"
        "%% 表格题注 **表 1** 跨页合并单元格\n\n"
        "<table>\n<thead>\n"
        '<tr><th rowspan="2">表头序号</th><th rowspan="2">表头分组</th>'
        '<th colspan="2">表头观测值</th></tr>\n'
        "<tr><th>第一列</th><th>第二列</th></tr>\n"
        "</thead>\n<tbody>\n" + "\n".join(body_rows) + "\n</tbody>\n</table>\n\n"
        "%% 表注 注：合并单元格与两行表头在 Word 中必须保持完整。\n"
    )


def test_merged_table_repeats_header_and_survives_word_save(tmp_path: Path) -> None:
    manuscript = tmp_path / "merged.md"
    manuscript.write_text(_merged_table_markdown(), encoding="utf-8")
    original = tmp_path / "original.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript,
        output_path=original,
        preset="zh-academic",
        lang="zh",
    ))
    assert result.returncode == 0, result.errors

    saved = tmp_path / "word-saved.docx"
    pdf = tmp_path / "word-saved.pdf"
    proc = subprocess.run(
        ["bash", str(RENDER_SCRIPT), str(original), str(pdf), str(saved)],
        capture_output=True,
        text=True,
        timeout=240,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert pdf.is_file() and saved.is_file()

    pages = [re.sub(r"\s+", "", text) for text in _pdf_pages_text(pdf)]
    assert len(pages) >= 2
    header_pages = [i for i, text in enumerate(pages) if "表头序号" in text and "表头观测值" in text]
    assert len(header_pages) >= 2, f"两行表头没有随跨页重复: {header_pages}"
    flat = "\n".join(pages)
    missing = [f"观测{i:02d}" for i in range(1, 46) if f"观测{i:02d}" not in flat]
    assert not missing, f"Word 排版后正文行缺失: {missing[:8]}"
    assert "注：合并单元格与两行表头在Word中必须保持完整。" in flat

    with ZipFile(saved) as archive:
        root = etree.fromstring(archive.read("word/document.xml"))
        styles = etree.fromstring(archive.read("word/styles.xml"))
    table = root.find(f".//{W}tbl")
    assert table is not None
    assert len(table.findall(f"{W}tblGrid/{W}gridCol")) == 4
    spans = table.findall(f".//{W}tcPr/{W}gridSpan")
    assert any(span.get(f"{W}val") == "2" for span in spans)
    merges = table.findall(f".//{W}tcPr/{W}vMerge")
    assert any(merge.get(f"{W}val") == "restart" for merge in merges)
    assert any(merge.get(f"{W}val", "continue") == "continue" for merge in merges)

    cell_texts = [
        "".join(node.text or "" for node in tc.findall(f".//{W}t"))
        for tc in table.findall(f".//{W}tc")
    ]
    assert cell_texts.count("表头序号") == 1
    assert cell_texts.count("表头观测值") == 1
    assert all(cell_texts.count(f"第{i:02d}组") == 1 for i in range(1, 16))
    assert any(
        style.find(f"{W}name") is not None
        and style.find(f"{W}name").get(f"{W}val") == "Table Header Cell"
        for style in styles.findall(f"{W}style")
    )


def test_vertical_span_groups_stay_on_one_page(tmp_path: Path) -> None:
    preset = (REPO_ROOT / "src/md_to_word/presets/zh-thesis.txt").read_text(encoding="utf-8")
    spaced = preset.replace(
        "紧凑：宋体/Times New Roman 五号 不加粗 不倾斜 居中 行距1.0倍 段前0磅 段后0磅 首行缩进0字符",
        "紧凑：宋体/Times New Roman 五号 不加粗 不倾斜 居中 行距1.0倍 段前2.10磅 段后2.10磅 首行缩进0字符",
    )
    fmt = tmp_path / "format.txt"
    fmt.write_text(spaced, encoding="utf-8")
    rows: list[str] = []
    for group in range(1, 31):
        rows.append(
            f'<tr><td rowspan="4">第{group:02d}组</td>'
            f'<td>记录{group:02d}-1</td><td>{group}.1</td><td>{group}.2</td></tr>'
        )
        for offset in (2, 3, 4):
            rows.append(
                f'<tr><td>记录{group:02d}-{offset}</td>'
                f'<td>{group}.{offset}</td><td>{group}.{offset + 2}</td></tr>'
            )
    manuscript = tmp_path / "groups.md"
    manuscript.write_text(
        "# 中文分页实验\n\n正文。\n\n%% 表格题注 **表 1** 合并组分页\n\n"
        "<table>\n<thead>\n"
        '<tr><th rowspan="2">组</th><th rowspan="2">记录</th>'
        '<th colspan="2">结果</th></tr>\n'
        "<tr><th>甲</th><th>乙</th></tr>\n"
        "</thead>\n<tbody>\n" + "\n".join(rows) + "\n</tbody>\n</table>\n\n"
        "%% 表注 注：每组四行应同页。\n",
        encoding="utf-8",
    )
    original = tmp_path / "groups.docx"
    pdf = tmp_path / "groups.pdf"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=original, format_path=fmt, lang="zh",
    ))
    assert result.returncode == 0, result.errors
    saved = tmp_path / "groups-saved.docx"
    proc = subprocess.run(
        ["bash", str(RENDER_SCRIPT), str(original), str(pdf), str(saved)],
        capture_output=True, text=True, timeout=240,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr

    pages = [re.sub(r"\s+", "", text) for text in _pdf_pages_text(pdf)]
    for group in range(1, 31):
        tokens = [f"记录{group:02d}-{offset}" for offset in (1, 2, 3, 4)]
        page_of = {token: [i for i, page in enumerate(pages) if token in page] for token in tokens}
        assert all(len(found) == 1 for found in page_of.values()), page_of
        assert len({found[0] for found in page_of.values()}) == 1, page_of
    last_page = next(i for i, page in enumerate(pages) if "记录30-4" in page)
    assert "注：每组四行应同页。" in pages[last_page]
