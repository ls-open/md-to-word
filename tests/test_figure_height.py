"""超高图片的确定性边界：单页放不下就阻断导出，给出允许的最大宽度。"""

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
from md_to_word.validator.check import validate_manuscript
from md_to_word.writer import UnsupportedFeature, write_docx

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


def test_tall_png_is_rejected_instead_of_resized(
    tmp_path: Path, template: Path, make_solid_png,
) -> None:
    make_solid_png(tmp_path / "tall.png", 200, 1000)
    _content_w, content_h = _content_size_cm(Document(template))
    manuscript = tmp_path / "tall.md"
    manuscript.write_text("# 一\n\n![](tall.png){width=10cm}\n", encoding="utf-8")
    out = tmp_path / "tall.docx"

    with pytest.raises(UnsupportedFeature) as caught:
        write_docx(read_markdown(manuscript.read_text(encoding="utf-8")), template, out, base_dir=tmp_path)

    message = str(caught.value)
    assert "50.00 cm" in message
    assert f"{content_h:.2f} cm" in message
    assert f"{content_h / 5:.2f} cm" in message
    assert not out.exists(), "被拒绝的图片不应留下半成品"


@pytest.mark.parametrize("attrs", ["{width=50%}", "{width=50cm}"])
def test_figure_height_rule_applies_with_percent_or_overwide_width(
    tmp_path: Path, template: Path, make_solid_png, attrs: str,
) -> None:
    make_solid_png(tmp_path / "tall.png", 200, 1000)
    with pytest.raises(UnsupportedFeature) as caught:
        _write(tmp_path, template, f"# 一\n\n![](tall.png){attrs}\n", name=f"out-{len(attrs)}.docx")
    assert "4.92" in str(caught.value)


def test_figure_within_the_full_text_block_height_is_kept_as_declared(
    tmp_path: Path, template: Path, make_solid_png,
) -> None:
    make_solid_png(tmp_path / "portrait.png", 400, 800)
    _out, doc = _write(
        tmp_path, template,
        "# 一\n\n![](portrait.png){width=12cm}\n", name="portrait.docx",
    )
    shape = doc.inline_shapes[0]
    assert shape.width.cm == pytest.approx(12, abs=0.01)
    assert shape.height.cm == pytest.approx(24, abs=0.01)


def test_figure_without_width_keeps_its_natural_physical_size(
    tmp_path: Path, template: Path, make_solid_png,
) -> None:
    make_solid_png(tmp_path / "natural.png", 200, 1000, dpi=300)
    _out, doc = _write(
        tmp_path, template,
        "# 一\n\n![](natural.png)\n", name="natural.docx",
    )
    shape = doc.inline_shapes[0]
    assert shape.width.cm == pytest.approx(200 / 300 * 2.54, abs=0.02)
    assert shape.height.cm == pytest.approx(1000 / 300 * 2.54, abs=0.02)


def test_tall_pdf_is_rejected_before_rasterization(
    tmp_path: Path, template: Path, monkeypatch,
) -> None:
    _make_pdf(tmp_path / "tall.pdf", width=200, height=1000)

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("超页 PDF 不应先被渲染成巨幅位图")

    monkeypatch.setattr("md_to_word.writer._table_figure_mixin.rasterize", fail_if_called)
    with pytest.raises(UnsupportedFeature) as caught:
        _write(tmp_path, template, "# 一\n\n![](tall.pdf){width=10cm}\n", name="pdf.docx")
    assert "4.92" in str(caught.value)


def test_normal_image_keeps_its_declared_size_and_caption_link(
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


def test_caption_above_figure_does_not_chain_to_following_body(
    tmp_path: Path, template: Path, make_solid_png,
) -> None:
    make_solid_png(tmp_path / "normal.png", 400, 300)
    out, _doc = _write(
        tmp_path, template,
        "# 一\n\n%% 图片题注 图 1 普通图\n\n"
        "![](normal.png){width=8cm}\n\n后续正文。\n",
        name="above.docx",
    )
    with zipfile.ZipFile(out) as archive:
        root = etree.fromstring(archive.read("word/document.xml"))
    figure_p = next(
        p for p in root.iter(f"{W}p")
        if p.find(f"{W}pPr/{W}pStyle") is not None
        and p.find(f"{W}pPr/{W}pStyle").get(f"{W}val") == "CaptionedFigure"
    )
    keep = figure_p.find(f"{W}pPr/{W}keepNext")
    assert keep is not None and keep.get(f"{W}val") == "0"


def test_preflight_blocks_a_png_taller_than_the_text_block(
    tmp_path: Path, make_solid_png,
) -> None:
    make_solid_png(tmp_path / "tall.png", 200, 1000)
    manuscript = tmp_path / "m.md"
    manuscript.write_text(
        "# 一\n\n![](tall.png){width=10cm}\n", encoding="utf-8",
    )
    report = validate_manuscript(manuscript, spec_path=PRESET)
    assert not report.valid
    matches = _diagnostics(report, "gate.image.height")
    assert len(matches) == 1
    message = matches[0].message
    assert "50.00cm" in message and "24.62cm" in message and "4.92cm" in message

    english = validate_manuscript(manuscript, spec_path=PRESET, lang="en")
    english_message = _diagnostics(english, "gate.image.height")[0].message
    assert "24.62 cm" in english_message and "4.92 cm" in english_message
    assert "cannot fit on one page" in english_message


def test_preflight_and_writer_block_an_image_wider_than_the_text_block(
    tmp_path: Path, template: Path, make_solid_png,
) -> None:
    make_solid_png(tmp_path / "wide.png", 1000, 200)
    manuscript = tmp_path / "wide.md"
    manuscript.write_text("# 一\n\n![](wide.png){width=30cm}\n", encoding="utf-8")

    report = validate_manuscript(manuscript, spec_path=PRESET)
    assert not report.valid
    matches = _diagnostics(report, "gate.image.width")
    assert len(matches) == 1
    assert "30.00cm" in matches[0].message
    assert "14.64cm" in matches[0].message

    with pytest.raises(UnsupportedFeature) as caught:
        _write(tmp_path, template, manuscript.read_text(encoding="utf-8"), name="wide.docx")
    assert "14.64" in str(caught.value)


@pytest.mark.parametrize("width", ["0cm", "0%", "-2cm"])
def test_non_positive_width_is_rejected_in_preflight(
    tmp_path: Path, make_solid_png, width: str,
) -> None:
    make_solid_png(tmp_path / "pic.png", 400, 300)
    manuscript = tmp_path / "m.md"
    manuscript.write_text(
        f"# 一\n\n![](pic.png){{width={width}}}\n", encoding="utf-8",
    )
    report = validate_manuscript(manuscript, spec_path=PRESET)
    assert not report.valid
    assert any(d.code.startswith("gate.image_width.") for d in report.diagnostics)


@pytest.mark.parametrize("width", ["0cm", "0%"])
def test_non_positive_width_is_rejected_by_the_writer_too(
    tmp_path: Path, template: Path, make_solid_png, width: str,
) -> None:
    make_solid_png(tmp_path / "pic.png", 400, 300)
    with pytest.raises(UnsupportedFeature) as caught:
        _write(
            tmp_path, template,
            f"# 一\n\n![](pic.png){{width={width}}}\n",
            name=f"zero-{len(width)}.docx",
        )
    assert "greater than 0" in str(caught.value) or "大于 0" in str(caught.value)


def test_preflight_blocks_a_tall_pdf_with_percentage_width(
    tmp_path: Path,
) -> None:
    _make_pdf(tmp_path / "tall.pdf", width=200, height=1000)
    manuscript = tmp_path / "m.md"
    manuscript.write_text(
        "# 一\n\n![](tall.pdf){width=50%}\n", encoding="utf-8",
    )
    report = validate_manuscript(manuscript, spec_path=PRESET)
    assert not report.valid
    matches = _diagnostics(report, "gate.image.height")
    assert len(matches) == 1
    assert "36.60cm" in matches[0].message
    assert "24.62cm" in matches[0].message
    assert "4.92cm" in matches[0].message


def test_preflight_blocks_an_oversized_image_without_a_declared_width(
    tmp_path: Path, make_solid_png,
) -> None:
    # 30 dpi 时原始物理尺寸为 16.93×84.67cm，宽和高都超过版心。
    make_solid_png(tmp_path / "tall.png", 200, 1000, dpi=30)
    manuscript = tmp_path / "m.md"
    manuscript.write_text("# 一\n\n![](tall.png)\n", encoding="utf-8")
    report = validate_manuscript(manuscript, spec_path=PRESET)
    assert not report.valid
    matches = _diagnostics(report, "gate.image.height")
    assert len(matches) == 1
    message = matches[0].message
    assert "84.67cm" in message
    assert "24.62cm" in message
    assert "4.92cm" in message


def test_preflight_ignores_normal_images_and_code_examples(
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


@pytest.mark.parametrize(
    ("width", "valid"),
    [("12cm", True), ("12.5cm", False)],
)
def test_preflight_uses_the_full_text_block_height_as_the_boundary(
    tmp_path: Path, make_solid_png, width: str, valid: bool,
) -> None:
    make_solid_png(tmp_path / "portrait.png", 400, 800)
    manuscript = tmp_path / "m.md"
    manuscript.write_text(
        f"# 一\n\n![](portrait.png){{width={width}}}\n", encoding="utf-8",
    )
    report = validate_manuscript(manuscript, spec_path=PRESET)
    assert report.valid is valid, report.errors
    assert bool(_diagnostics(report, "gate.image.height")) is (not valid)
