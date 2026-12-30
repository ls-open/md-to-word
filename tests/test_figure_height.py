"""超高图片的版心高度约束：写出器、PDF 栅格化与预检提醒。"""

from __future__ import annotations

from pathlib import Path
import zipfile

from docx import Document
from docx.shared import Emu
from lxml import etree
import pypdfium2 as pdfium
import pytest

from md_to_word.model.reader import read_markdown
from md_to_word.template.builder import build_template
from md_to_word.utils.image_syntax import FIGURE_MAX_HEIGHT_FRACTION
from md_to_word.validator.check import validate_manuscript
from md_to_word.writer import write_docx

REPO_ROOT = Path(__file__).resolve().parents[1]
PRESET = REPO_ROOT / "src" / "md_to_word" / "presets" / "zh-academic.txt"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


@pytest.fixture
def template(tmp_path: Path) -> Path:
    out = tmp_path / "template.docx"
    build_template(PRESET.read_text(encoding="utf-8"), out)
    return out


def _make_pdf(path: Path, width: int = 200, height: int = 1000) -> Path:
    pdf = pdfium.PdfDocument.new()
    pdf.new_page(width, height)
    pdf.save(str(path))
    pdf.close()
    return path


def _content_size_cm(doc) -> tuple[float, float]:
    section = doc.sections[0]
    width = Emu(
        section.page_width - section.left_margin - section.right_margin
        - (section.gutter or 0)
    ).cm
    height = Emu(section.page_height - section.top_margin - section.bottom_margin).cm
    return width, height


def _write(
    tmp_path: Path, template: Path, markdown: str, name: str = "out.docx",
):
    manuscript = tmp_path / f"{name}.md"
    manuscript.write_text(markdown, encoding="utf-8")
    out = tmp_path / name
    write_docx(read_markdown(markdown), template, out, base_dir=tmp_path)
    return out, Document(out)


def _diagnostics(report, code: str) -> list:
    return [item for item in report.diagnostics if item.code == code]


def test_tall_png_is_scaled_proportionally_to_the_height_limit(
    tmp_path: Path, template: Path, make_solid_png,
) -> None:
    make_solid_png(tmp_path / "tall.png", 200, 1000)
    out, doc = _write(
        tmp_path, template,
        "---\n---\n\n# 一 高图\n\n%% 图片题注 **图 1** 超高图\n\n"
        "![](tall.png){width=10cm}\n\n后续正文。\n",
    )
    content_w, content_h = _content_size_cm(doc)
    limit = content_h * FIGURE_MAX_HEIGHT_FRACTION
    shape = doc.inline_shapes[0]

    assert shape.height.cm == pytest.approx(limit, abs=0.02)
    assert shape.width.cm == pytest.approx(limit / 5, abs=0.02)
    assert shape.width.cm < content_w
    assert shape.width / shape.height == pytest.approx(0.2, rel=1e-3)

    with zipfile.ZipFile(out) as archive:
        root = etree.fromstring(archive.read("word/document.xml"))
    figure_p = next(
        p for p in root.iter(f"{W}p")
        if p.find(f"{W}pPr/{W}pStyle") is not None
        and p.find(f"{W}pPr/{W}pStyle").get(f"{W}val") == "CaptionedFigure"
    )
    keep = figure_p.find(f"{W}pPr/{W}keepNext")
    assert keep is not None and keep.get(f"{W}val") == "0", (
        "题注在上时，图片不能再沿用样式里的 keepNext 连到下一段正文"
    )
    caption_p = next(
        p for p in root.iter(f"{W}p")
        if p.find(f"{W}pPr/{W}pStyle") is not None
        and p.find(f"{W}pPr/{W}pStyle").get(f"{W}val") == "ImageCaption"
    )
    assert caption_p.find(f"{W}pPr/{W}keepNext") is not None


@pytest.mark.parametrize("attrs", ["", "{width=50%}", "{width=50cm}"])
def test_height_limit_applies_without_width_and_with_percent_or_overwide_width(
    tmp_path: Path, template: Path, make_solid_png, attrs: str,
) -> None:
    make_solid_png(tmp_path / "tall.png", 200, 1000)
    out, doc = _write(
        tmp_path, template,
        f"# 一\n\n![](tall.png){attrs}\n", name=f"out-{len(attrs)}",
    )
    _content_w, content_h = _content_size_cm(doc)
    limit = content_h * FIGURE_MAX_HEIGHT_FRACTION
    shape = doc.inline_shapes[0]
    assert shape.height.cm == pytest.approx(limit, abs=0.02)
    assert shape.width.cm == pytest.approx(limit / 5, abs=0.02)


def test_tall_pdf_is_fitted_before_rasterization(
    tmp_path: Path, template: Path,
) -> None:
    _make_pdf(tmp_path / "tall.pdf", width=200, height=1000)
    out, doc = _write(
        tmp_path, template,
        "# 一\n\n![](tall.pdf){width=10cm}\n", name="pdf.docx",
    )
    _content_w, content_h = _content_size_cm(doc)
    limit = content_h * FIGURE_MAX_HEIGHT_FRACTION
    shape = doc.inline_shapes[0]
    # PDF 栅格化按整像素取整，最终高度会略低于理论边界。
    assert limit - 0.06 <= shape.height.cm <= limit + 0.02
    assert shape.width.cm == pytest.approx(limit / 5, abs=0.02)

    with zipfile.ZipFile(out) as archive:
        png = archive.read("word/media/image1.png")
    width_px = int.from_bytes(png[16:20], "big")
    height_px = int.from_bytes(png[20:24], "big")
    expected_px = round((limit / 5) / 2.54 * 300)
    assert width_px == pytest.approx(expected_px, abs=2)
    assert height_px / width_px == pytest.approx(5, rel=5e-3)


def test_normal_image_keeps_its_declared_size(
    tmp_path: Path, template: Path, make_solid_png,
) -> None:
    make_solid_png(tmp_path / "normal.png", 400, 300)
    out, doc = _write(
        tmp_path, template,
        "# 一\n\n![](normal.png){width=8cm}\n\n%% 图片题注 图 1 普通图\n",
        name="normal.docx",
    )
    shape = doc.inline_shapes[0]
    assert shape.width.cm == pytest.approx(8, abs=0.01)
    assert shape.height.cm == pytest.approx(6, abs=0.01)
    with zipfile.ZipFile(out) as archive:
        root = etree.fromstring(archive.read("word/document.xml"))
    figure_p = next(
        p for p in root.iter(f"{W}p")
        if p.find(f"{W}pPr/{W}pStyle") is not None
        and p.find(f"{W}pPr/{W}pStyle").get(f"{W}val") == "CaptionedFigure"
    )
    keep = figure_p.find(f"{W}pPr/{W}keepNext")
    assert keep is not None and keep.get(f"{W}val") is None, "题注在下时图片必须与题注同页"


def test_preflight_warns_when_a_png_will_be_scaled_for_height(
    tmp_path: Path, make_solid_png,
) -> None:
    make_solid_png(tmp_path / "tall.png", 200, 1000)
    manuscript = tmp_path / "m.md"
    manuscript.write_text(
        "# 一\n\n![](tall.png){width=10cm}\n", encoding="utf-8",
    )
    report = validate_manuscript(manuscript, spec_path=PRESET)
    assert report.valid, report.errors
    matches = _diagnostics(report, "gate.image.height")
    assert len(matches) == 1
    message = matches[0].message
    assert "50.00cm" in message and "19.70cm" in message and "3.94cm" in message

    english = validate_manuscript(manuscript, spec_path=PRESET, lang="en")
    english_message = _diagnostics(english, "gate.image.height")[0].message
    assert "80%" in english_message and "19.70 cm" in english_message


def test_preflight_warns_when_a_pdf_will_be_scaled_for_height(
    tmp_path: Path,
) -> None:
    _make_pdf(tmp_path / "tall.pdf", width=200, height=1000)
    manuscript = tmp_path / "m.md"
    manuscript.write_text(
        "# 一\n\n![](tall.pdf){width=50%}\n", encoding="utf-8",
    )
    report = validate_manuscript(manuscript, spec_path=PRESET)
    assert report.valid, report.errors
    matches = _diagnostics(report, "gate.image.height")
    assert len(matches) == 1
    assert "36.60cm" in matches[0].message
    assert "3.94cm" in matches[0].message


def test_preflight_warns_without_a_declared_width(
    tmp_path: Path, make_solid_png,
) -> None:
    make_solid_png(tmp_path / "tall.png", 200, 1000)
    manuscript = tmp_path / "m.md"
    manuscript.write_text("# 一\n\n![](tall.png)\n", encoding="utf-8")
    report = validate_manuscript(manuscript, spec_path=PRESET)
    assert report.valid, report.errors
    message = _diagnostics(report, "gate.image.height")[0].message
    assert "73.20cm" in message
    assert "3.94cm" in message


def test_preflight_does_not_warn_for_a_normal_image_or_code_example(
    tmp_path: Path, make_solid_png,
) -> None:
    make_solid_png(tmp_path / "normal.png", 400, 300)
    make_solid_png(tmp_path / "tall.png", 200, 1000)
    manuscript = tmp_path / "m.md"
    manuscript.write_text(
        "# 一\n\n![](normal.png){width=10cm}\n\n"
        "正文里写 `![](tall.png){width=10cm}` 只是示例。\n\n"
        "```markdown\n![](tall.png){width=10cm}\n```\n",
        encoding="utf-8",
    )
    report = validate_manuscript(manuscript, spec_path=PRESET)
    assert report.valid, report.errors
    assert not _diagnostics(report, "gate.image.height")
