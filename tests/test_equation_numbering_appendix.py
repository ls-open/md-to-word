"""附录里的公式编号：单独一套编号，且前缀能由格式文件表达。

学校的两种要求长得很不一样——「（附2-1）」和「（B-1）」——所以这里钉的不是"我们选了
哪种"，而是**写什么就落成什么**：附录标识取标题里的那个字；没写标识又放了带标签的公式
就直接失败，不替作者补 A、B、C；序号在附录内重新从 1 起；正文的章号不因为附录而跳号。

顺带钉住一条相邻的旧缺陷：**格式里没有 `{c}` 时编号是全文连续序号**，不能在每章开头
清零（那会数出 （1）（2）（1））。
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

import pytest

from md_to_word.model.reader import read_markdown
from md_to_word.spec.parser import parse_format
from md_to_word.spec.serializer import serialize_format
from md_to_word.template.builder import build_template
from md_to_word.writer import write_docx

REPO_ROOT = Path(__file__).resolve().parents[1]
PRESET = (REPO_ROOT / "src" / "md_to_word" / "presets" / "zh-academic.txt").read_text(encoding="utf-8")

BY_CHAPTER = '---\ncrossref:\n  chapters: true\n---\n\n'


@pytest.fixture()
def template(tmp_path: Path) -> Path:
    out = tmp_path / "template.docx"
    build_template(PRESET, out)
    return out


def _numbers(out: Path) -> list[str]:
    xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
    # 编号本身在正文里是纯文本，括号随格式模板变：中英文全半角都收
    return re.findall(r"（[^）]{1,12}）|\([^()]{1,12}\)", xml)


def _write(model, template: Path, tmp_path: Path, name: str, **kwargs) -> list[str]:
    return _numbers(write_docx(model, template, tmp_path / f"{name}.docx", **kwargs))


def test_reader_marks_appendix_headings_and_precomputes_numbers() -> None:
    """附录识别与编号预扫在模型层完成，写出器只取结果。"""
    from md_to_word.model.document import Heading
    from md_to_word.model.numbering import collect_equation_numbers

    model = read_markdown(
        "# 一\n\n$$a$$ {#eq-a}\n\n# 附录A\n\n$$b$$ {#eq-b}\n"
    )
    headings = [block for block in model.blocks if isinstance(block, Heading)]
    assert headings[1].appendix_label == "A"

    numbers = collect_equation_numbers(
        model.blocks, chaptered=True, appendix_chaptered=True
    )
    assert numbers["eq-a"] == ("1", 1, False)
    assert numbers["eq-b"] == ("A", 1, True)


def test_appendix_resets_and_uses_the_label_in_the_title(template: Path, tmp_path: Path) -> None:
    """`# 附录2` → （附2-1），序号在附录内从 1 起，正文的章号不受影响。"""
    model = read_markdown(
        BY_CHAPTER + "# 第一章\n\n$$a$$ {#eq-1}\n\n# 第二章\n\n$$b$$ {#eq-2}\n\n"
        "# 附录2 补充推导\n\n$$c$$ {#eq-3}\n\n$$d$$ {#eq-4}\n"
    )
    numbers = _write(model, template, tmp_path, "ap",
                     equation_number_format="（{c}-{n}）",
                     appendix_equation_number_format="（附{c}-{n}）")

    assert numbers == ["（1-1）", "（2-1）", "（附2-1）", "（附2-2）"]


def test_appendix_without_chapter_placeholder_restarts_per_appendix(
    template: Path, tmp_path: Path,
) -> None:
    """附录格式没有 `{c}` 也从 1 起：正文按章、附录「（附{n}）」两套序号互不干扰。"""
    model = read_markdown(
        BY_CHAPTER
        + "# 第一章\n\n$$a$$ {#eq-1}\n\n$$b$$ {#eq-2}\n\n$$c$$ {#eq-3}\n\n"
        "# 第二章\n\n$$d$$ {#eq-4}\n\n"
        "# 附录A 补充推导\n\n$$e$$ {#eq-5}\n\n$$f$$ {#eq-6}\n"
    )
    numbers = _write(model, template, tmp_path, "ap-no-c",
                     equation_number_format="（{c}-{n}）",
                     appendix_equation_number_format="（附{n}）")

    assert numbers == ["（1-1）", "（1-2）", "（1-3）", "（2-1）", "（附1）", "（附2）"]


def test_continuous_body_numbers_keep_counting_after_appendix(
    template: Path, tmp_path: Path,
) -> None:
    """正文连续序号跨附录不清零：附录后的第三条正文公式是 （3），不与（2）重号。"""
    model = read_markdown(
        BY_CHAPTER
        + "# 一\n\n$$a$$ {#eq-1}\n\n$$b$$ {#eq-2}\n\n"
        "# 附录A 证明\n\n$$c$$ {#eq-3}\n\n"
        "# 二\n\n$$d$$ {#eq-4}\n"
    )
    numbers = _write(model, template, tmp_path, "cont-after-ap",
                     equation_number_format="（{n}）",
                     appendix_equation_number_format="（附{c}-{n}）")

    assert numbers == ["（1）", "（2）", "（附A-1）", "（3）"]


def test_each_appendix_restarts_its_sequence(template: Path, tmp_path: Path) -> None:
    """两个附录各自从 1 起，后一个不接着前一个数。"""
    model = read_markdown(
        BY_CHAPTER
        + "# 一\n\n$$a$$ {#eq-1}\n\n"
        "# 附录A 证明\n\n$$b$$ {#eq-2}\n\n"
        "# 附录B 数据\n\n$$c$$ {#eq-3}\n"
    )
    numbers = _write(model, template, tmp_path, "two-ap",
                     equation_number_format="（{c}-{n}）",
                     appendix_equation_number_format="（附{c}-{n}）")

    assert numbers == ["（1-1）", "（附A-1）", "（附B-1）"]


def test_appendix_does_not_take_a_body_chapter_number(
    template: Path, tmp_path: Path,
) -> None:
    """附录不占正文章号：附录后的正文标题是第 2 章，不是第 3 章。"""
    model = read_markdown(
        BY_CHAPTER
        + "# 第一章\n\n$$a$$ {#eq-1}\n\n"
        "# 附录A 数据\n\n$$b$$ {#eq-2}\n\n"
        "# 致谢\n\n$$c$$ {#eq-3}\n"
    )
    numbers = _write(model, template, tmp_path, "ap-no-chapter",
                     equation_number_format="（{c}-{n}）",
                     appendix_equation_number_format="（附{c}-{n}）")

    assert numbers == ["（1-1）", "（附A-1）", "（2-1）"]


def test_unlabelled_appendix_needs_no_label_without_chapter_placeholder(
    template: Path, tmp_path: Path,
) -> None:
    """附录格式不含 `{c}` 就不需要标识：没写标识的附录仍然能编号。"""
    model = read_markdown(
        BY_CHAPTER + "# 一\n\n$$a$$ {#eq-1}\n\n# 附录 实验数据\n\n$$b$$ {#eq-2}\n"
    )
    numbers = _write(model, template, tmp_path, "ap-unlabelled",
                     equation_number_format="（{c}-{n}）",
                     appendix_equation_number_format="（附{n}）")

    assert numbers == ["（1-1）", "（附1）"]


def test_written_label_is_used(template: Path, tmp_path: Path) -> None:
    """标题里写的标识就是编号前缀：`# 附录B` 就是 B。"""
    model = read_markdown(
        BY_CHAPTER + "# 一\n\n$$a$$ {#eq-1}\n\n# 附录B 证明\n\n$$b$$ {#eq-2}\n"
    )
    numbers = _write(model, template, tmp_path, "labeled",
                     equation_number_format="（{c}-{n}）",
                     appendix_equation_number_format="（{c}-{n}）")

    assert numbers == ["（1-1）", "（B-1）"]


def test_unlabelled_appendix_with_equation_fails_instead_of_inventing_letters(
    template: Path, tmp_path: Path,
) -> None:
    """没写标识就不编号：A、B、C 是作者写的，不是工具补的。"""
    from md_to_word.writer import UnsupportedFeature

    model = read_markdown(
        BY_CHAPTER + "# 一\n\n$$a$$ {#eq-1}\n\n# 附录 实验数据\n\n$$b$$ {#eq-2}\n"
    )
    with pytest.raises(UnsupportedFeature, match="附录标题没写标识|appendix heading has no label"):
        write_docx(
            model, template, tmp_path / "auto.docx",
            equation_number_format="（{c}-{n}）",
            appendix_equation_number_format="（{c}-{n}）",
        )


def test_english_appendix_title_and_format(template: Path, tmp_path: Path) -> None:
    model = read_markdown(
        '---\ncrossref:\n  chapters: true\n---\n\n# Intro\n\n$$a$$ {#eq-1}\n\n'
        "# Appendix B Proof\n\n$$b$$ {#eq-2}\n"
    )
    numbers = _write(model, template, tmp_path, "en",
                     equation_number_format="({c}.{n})",
                     appendix_equation_number_format="(App {c}.{n})")

    assert numbers == ["(1.1)", "(App B.1)"]


def test_appendix_falls_back_to_the_body_format(template: Path, tmp_path: Path) -> None:
    """没写「附录公式编号格式」就沿用正文那一套，不发明默认。"""
    model = read_markdown(
        BY_CHAPTER + "# 一\n\n$$a$$ {#eq-1}\n\n# 附录1\n\n$$b$$ {#eq-2}\n"
    )
    numbers = _write(model, template, tmp_path, "fallback",
                     equation_number_format="（{c}-{n}）")

    assert numbers == ["（1-1）", "（1-1）"]


def test_continuous_numbering_does_not_restart_per_chapter(template: Path, tmp_path: Path) -> None:
    """格式里没有 `{c}` 时全文是一个连续序号——不能每章清零数出 （1）（2）（1）。"""
    model = read_markdown("# 一\n\n$$a$$ {#eq-1}\n\n$$b$$ {#eq-2}\n\n# 二\n\n$$c$$ {#eq-3}\n")
    numbers = _write(model, template, tmp_path, "cont")

    assert numbers == ["（1）", "（2）", "（3）"]


def test_crossref_shows_the_appendix_number(template: Path, tmp_path: Path) -> None:
    """正文里引用附录公式，显示的是附录那套编号——两处不能各算一遍。"""
    model = read_markdown(
        BY_CHAPTER + "# 一\n\n$$a$$ {#eq-x}\n\n# 附录1\n\n$$b$$ {#eq-y}\n\n见 @eq-y。\n"
    )
    xml = zipfile.ZipFile(
        write_docx(model, template, tmp_path / "ref.docx",
                   equation_number_format="（{c}-{n}）",
                   appendix_equation_number_format="（附{c}-{n}）")
    ).read("word/document.xml").decode("utf-8")

    assert "（附1-1）" in xml and "式（附1-1）" in xml


def test_appendix_format_line_round_trips() -> None:
    """新的一行要能被解析、被回写——否则「读参考 .docx 反推」会把它丢掉。"""
    spec = parse_format(PRESET + "附录公式编号格式：（附{c}-{n}）\n")
    assert spec.appendix_equation_number_format == "（附{c}-{n}）"
    assert "附录公式编号格式：（附{c}-{n}）" in serialize_format(spec)


def test_appendix_format_needs_a_serial_number() -> None:
    """`{n}` 是必写的——只有 {c} 的模板会渲染出没有序号的编号。"""
    with pytest.raises(ValueError, match="序号"):
        parse_format(PRESET + "附录公式编号格式：（附{c}-）\n")


def test_appendix_words_are_not_read_as_labels() -> None:
    """`Appendix Raw Data` / `One` / `in Detail` / `Appendixes` 的首词不是标识。"""
    from md_to_word.model.numbering import appendix_label

    for title in (
        "Appendix Raw Data",
        "Appendix One",
        "Appendix in Detail",
        "Appendix For Proof",
        "附录 实验数据",
    ):
        assert appendix_label(title) == "", title
    # `Appendixes` 不是附录标题，连标识都没有（按普通章处理）
    assert appendix_label("Appendixes") is None
    assert appendix_label("Appendix IV Proof") == "IV"
    assert appendix_label("附录B—补充推导") == "B"
    # 拉丁字母/数字标识后直接接汉字是人名/标题常见写法，不要求空格
    assert appendix_label("附录A研究数据") == "A"
    assert appendix_label("附录2数据") == "2"
