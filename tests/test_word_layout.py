"""Word 实机排版验真：长表格跨页后表头是否真的重复、每一行是否都还在。

结构测试只能证明 `w:tblHeader` 写进了 XML；Word 认不认、跨页后有没有重复，
只有让它真排一次版、再从 PDF 里读文字才算数。需要本机 Microsoft Word（macOS）。
"""

from __future__ import annotations

from pathlib import Path
import re
import unicodedata

import pytest

from md_to_word.pipeline import ExportOptions, run_export_pipeline
from md_to_word.visual_qa.word_pdf import can_render_word_pdf

pytestmark = [
    pytest.mark.word,
    pytest.mark.skipif(not can_render_word_pdf()[0], reason="需要本机 Microsoft Word"),
]

REPO_ROOT = Path(__file__).resolve().parents[1]
PRESET = REPO_ROOT / "src" / "md_to_word" / "presets" / "zh-academic.txt"

HEADER = "表头行号"
ROWS = 45


def _char_boxes(textpage) -> list[tuple[str, float, float, float, float]]:
    boxes = []
    for i in range(textpage.count_chars()):
        ch = textpage.get_text_range(i, 1)
        try:
            left, bottom, right, top = textpage.get_charbox(i)
        except Exception:
            continue
        boxes.append((ch, left, bottom, right, top))
    return boxes


def _gap_before(boxes, left: float, bottom: float) -> float | None:
    """同一行里，关系符前一个可见字形的右缘到关系符左缘的距离。"""
    candidates = [
        box for box in boxes
        if abs(box[2] - bottom) < 2.5
        and box[3] <= left + 0.05
        and left - box[3] < 20
        and not box[0].isspace()
        and (box[0] != "" or box[3] > box[1])
    ]
    if not candidates:
        return None
    previous = max(candidates, key=lambda box: box[3])
    return left - previous[3]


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


def test_a_long_table_repeats_its_header_and_keeps_every_row(tmp_path: Path) -> None:
    body = "\n".join(
        f"| 第{i:02d}行 | 数值{i:02d} | 说明文字{i:02d} | 补充{i:02d} |"
        for i in range(1, ROWS + 1)
    )
    manuscript = tmp_path / "table.md"
    manuscript.write_text(
        "# 一 长表\n\n"
        "%% 表格题注 **表 1** 跨页长表\n\n"
        f"| 表头行号 | 表头数值 | 表头说明 | 表头附注 |\n|:--|--:|:--|:--|\n{body}\n\n"
        "%% 表注 注：长表用于验证跨页表头。\n",
        encoding="utf-8",
    )
    out = tmp_path / "table.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript,
        output_path=out,
        format_path=PRESET,
        make_pdf=True,
    ))
    assert result.returncode == 0, result.errors
    pdf = out.with_suffix(".pdf")
    assert pdf.is_file()

    pages = _pdf_pages_text(pdf)
    assert len(pages) >= 2, "这份稿子必须真的跨页，否则测不到表头重复"

    # PDF 提取会在 CJK 与数字之间插空格（“第 01 行”），比对前统一压掉空白。
    compact = [re.sub(r"\s+", "", text) for text in pages]
    flat = "\n".join(compact)
    missing = [f"第{i:02d}行" for i in range(1, ROWS + 1) if f"第{i:02d}行" not in flat]
    assert not missing, f"表格行在 Word 排版后丢失：{missing[:5]}"

    # 表头在至少两页出现：首页表格与跨页后的续页。只出现一次说明 Word 没重复。
    header_pages = [i for i, text in enumerate(compact) if HEADER in text]
    assert len(header_pages) >= 2, f"表头只出现在 {header_pages}，跨页后没有重复"

    # 表注必须和最后一行同页：`keepNext` 写在最后一行时顺序错了 Word 会忽略。
    last_page = next(i for i, text in enumerate(compact) if "第45行" in text)
    assert "注：长表用于验证跨页表头。" in compact[last_page], compact[last_page]


def test_complex_formulas_survive_a_real_word_render(tmp_path: Path) -> None:
    """aligned / cases / matrix 不只要能写成 OMML，还要能被 Word 真排出来。"""
    manuscript = tmp_path / "math.md"
    manuscript.write_text(
        "# 一 公式\n\n"
        "$$\n\\begin{aligned}\ny &= ax + b \\\\\nz &= c + d\n\\end{aligned}\n$$ {#eq-a}\n\n"
        "$$\n\\begin{cases}\na, & x>0 \\\\\nb, & x\\le 0\n\\end{cases}\n$$\n\n"
        "$$\n\\begin{pmatrix}\n1 & 0 \\\\\n0 & 1\n\\end{pmatrix}\n$$\n\n"
        "由 @eq-a 可知。\n",
        encoding="utf-8",
    )
    out = tmp_path / "math.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=out, format_path=PRESET, make_pdf=True,
    ))
    assert result.returncode == 0, result.errors
    pages = _pdf_pages_text(out.with_suffix(".pdf"))
    flat = re.sub(r"\s+", "", unicodedata.normalize("NFKC", "".join(pages)))
    for needle in ("ax+b", "c+d", "x>0", "(1)", "式(1)"):
        assert needle in flat, (needle, flat[:300])


def test_diverse_equations_alignment_and_same_line_numbering_in_word(tmp_path: Path) -> None:
    """Word 实机验真：英文宽版心下 209 字符回归公式编号留在同行右端；分式/积分/矩阵/aligned 均正常排版。"""
    import pypdfium2 as pdfium

    en_preset = REPO_ROOT / "src" / "md_to_word" / "presets" / "en-nature.txt"
    manuscript = tmp_path / "eq_verify.md"
    manuscript.write_text(
        "# 1 Empirical Model\n\n"
        "$$\n"
        r"Y_{ij} = \alpha_3 + \beta_1 X_{1,ij} + \beta_2 X_{2,ij} + \lambda_1 (X_{1,ij} \times Z_j)"
        r" + \lambda_2 (X_{2,ij} \times Z_j) + \theta Z_j + \gamma \mathbf{C}_{ij} + \varepsilon_{ij}"
        "\n$$ {#eq-reg}\n\n"
        "$$\n\\begin{aligned}\na &= b + c \\\\\nxxx &= d + e\n\\end{aligned}\n$$\n\n"
        "$$\n\\hat{\\beta} = \\frac{\\sum_{i=1}^{n} (x_i - \\bar{x})(y_i - \\bar{y})}{\\sum_{i=1}^{n} (x_i - \\bar{x})^2}\n$$ {#eq-frac}\n\n"
        "$$\n\\int_{0}^{1} f(x)\\,dx = \\begin{pmatrix} 1 & 0 \\\\ 0 & 1 \\end{pmatrix}\n$$ {#eq-int}\n",
        encoding="utf-8",
    )
    out = tmp_path / "eq_verify.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=out, format_path=en_preset, make_pdf=True,
    ))
    assert result.returncode == 0, result.errors

    doc = pdfium.PdfDocument(out.with_suffix(".pdf"))
    try:
        tp = doc[0].get_textpage()
        try:
            boxes = _char_boxes(tp)
            from docx import Document

            section = Document(out).sections[0]
            content_right = (
                section.page_width - section.right_margin - section.gutter
            ) / 12700

            # 编号从字符流里认，不能用 get_text_range() 的字符串下标：
            # PDFium 的文本串会压缩空白，下标与 charbox 对不上。
            numbers = []
            for i in range(tp.count_chars() - 2):
                if (tp.get_text_range(i, 1) == "("
                        and tp.get_text_range(i + 1, 1).isdigit()
                        and tp.get_text_range(i + 2, 1) == ")"):
                    box = tp.get_charbox(i + 2)
                    if box[2] > content_right - 20:
                        numbers.append((tp.get_text_range(i + 1, 1), box))
            assert [num for num, _box in numbers] == ["1", "2", "3"], numbers

            rights = []
            for num, box in numbers:
                left, bottom, right, top = box
                # 字体右缘有留白：中文全角括号约 7pt，所以给 10pt 容差；
                # 编号被拉回版心中央时会差出 100pt 以上。
                assert content_right - 10 <= right <= content_right + 2, (
                    num, right, content_right)
                rights.append(right)

                # 单行公式的编号应与公式同一水平线。分式/矩阵这类多行公式
                # 的编号是整块垂直居中，不能要求它和某个等号同线。
                if num == "1":
                    center = (bottom + top) / 2
                    eq_centers = [
                        (b + t) / 2 for ch, _l, b, _r, t in boxes
                        if ch == "=" and _l < left
                    ]
                    assert eq_centers, "(1) 找不到公式里的等号"
                    assert min(abs(c - center) for c in eq_centers) < 4.0, (
                        num, center, eq_centers)
            assert max(rights) - min(rights) < 1.0, rights

            # aligned：两行等号横坐标一致，且等号前有间距。
            # `cGp=0` 会排成 `y=`；只看 OMML 结构（等号是第一个 run）看不见。
            equals = [
                (left, bottom, right, top)
                for ch, left, bottom, right, top in boxes
                if ch == "="
            ]
            pairs = [
                (first, second)
                for i, first in enumerate(equals)
                for second in equals[i + 1:]
                if abs(first[0] - second[0]) < 0.8
                and 8 < abs(first[1] - second[1]) < 30
            ]
            assert pairs, "aligned 的两行等号没有对齐"
            for left, bottom, _right, _top in pairs[0]:
                gap = _gap_before(boxes, left, bottom)
                assert gap is not None and gap >= 3.0, (left, bottom, gap)

            # 任何字都不能越出版心右缘（长公式裁剪/撑破列宽）。
            max_right = max((box[3] for box in boxes), default=0)
            assert max_right <= content_right + 3, (max_right, content_right)
        finally:
            tp.close()
    finally:
        doc.close()


def test_tall_png_and_pdf_stay_on_the_page_with_heading_caption_and_body(
    tmp_path: Path, make_solid_png,
) -> None:
    """超高图不能越出版心被截断，也不能把题注留在上一页。"""
    import pypdfium2 as pdfium

    make_solid_png(tmp_path / "tall.png", 200, 1000)
    pdf = pdfium.PdfDocument.new()
    pdf.new_page(200, 1000)
    pdf.save(str(tmp_path / "tall.pdf"))
    pdf.close()

    for kind in ("png", "pdf"):
        manuscript = tmp_path / f"tall-{kind}.md"
        manuscript.write_text(
            "# 一 高图\n\n"
            "%% 图片题注 **图 1** 超高图\n\n"
            f"![](tall.{kind}){{width=10cm}}\n\n"
            "后续正文结束标记。\n",
            encoding="utf-8",
        )
        out = tmp_path / f"tall-{kind}.docx"
        result = run_export_pipeline(ExportOptions(
            input_path=manuscript,
            output_path=out,
            format_path=PRESET,
            make_pdf=True,
        ))
        assert result.returncode == 0, result.errors
        pages = [re.sub(r"\s+", "", text) for text in _pdf_pages_text(out.with_suffix(".pdf"))]
        assert len(pages) == 1, f"{kind} 超高图仍被排成多页：{pages}"
        assert "一高图" in pages[0]
        assert "图1超高图" in pages[0]
        assert "后续正文结束标记。" in pages[0]
