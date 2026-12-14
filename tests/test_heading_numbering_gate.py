"""按章编号时，标题里手写的章号要和一级标题序号对得上。

`{c}` 取标题序号，不读手写数字。写错章号不会让产物报错，只会让公式编号与标题
悄悄对不上——这类错输出由预检给非阻断提醒，判据与写出器一致（附录不占号）。
"""

from __future__ import annotations

from pathlib import Path

from md_to_word.model.numbering import chapter_number_in_title
from md_to_word.validator.check import validate_manuscript

REPO_ROOT = Path(__file__).resolve().parents[1]
PRESET = REPO_ROOT / "src" / "md_to_word" / "presets" / "zh-academic.txt"

CHAPTERED = "---\ncrossref:\n  chapters: true\n---\n\n"


def _validate(tmp_path: Path, text: str):
    path = tmp_path / "p.md"
    path.write_text(text, encoding="utf-8")
    return validate_manuscript(path, spec_path=PRESET)


def _codes(report) -> set[str]:
    return {d.code for d in report.diagnostics}


def test_matching_chapter_numbers_produce_no_warning(tmp_path: Path) -> None:
    report = _validate(
        tmp_path,
        CHAPTERED + "# 第一章 绪论\n\n$$a$$ {#eq-a}\n\n# 第二章 方法\n\n$$b$$ {#eq-b}\n",
    )
    assert report.valid, report.errors
    assert "gate.heading.chapter_number" not in _codes(report)


def test_wrong_chapter_number_is_a_non_blocking_warning(tmp_path: Path) -> None:
    report = _validate(
        tmp_path,
        CHAPTERED + "# 第一章 绪论\n\n$$a$$ {#eq-a}\n\n# 第三章 方法\n\n$$b$$ {#eq-b}\n",
    )
    assert report.valid, report.errors
    assert "gate.heading.chapter_number" in _codes(report), report.diagnostics
    warning = next(
        d.message for d in report.diagnostics if d.code == "gate.heading.chapter_number"
    )
    assert "第 3 章" in warning and "第 2 个" in warning, warning


def test_unnumbered_heading_shifts_the_ordinal(tmp_path: Path) -> None:
    # 引言没写章号但确实占一个一级标题；后面的「第一章」就落在第 2 个位置。
    report = _validate(
        tmp_path,
        CHAPTERED + "# 引言\n\n文字\n\n# 第一章 绪论\n\n$$a$$ {#eq-a}\n",
    )
    assert report.valid, report.errors
    assert "gate.heading.chapter_number" in _codes(report), report.diagnostics


def test_appendix_does_not_take_a_chapter_number(tmp_path: Path) -> None:
    report = _validate(
        tmp_path,
        CHAPTERED
        + "# 第一章 绪论\n\n$$a$$ {#eq-a}\n\n"
        + "# 附录 A 数据\n\n$$b$$ {#eq-b}\n\n"
        + "# 第二章 方法\n\n$$c$$ {#eq-c}\n",
    )
    assert report.valid, report.errors
    assert "gate.heading.chapter_number" not in _codes(report), report.diagnostics


def test_continuous_numbering_does_not_check_chapter_numbers(tmp_path: Path) -> None:
    # 格式文件显式写了连续编号：写出器不分章，预检也不该拿章号说事。
    text = PRESET.read_text(encoding="utf-8").replace(
        "\n分节：封面", "\n公式编号格式：（{n}）\n\n分节：封面", 1,
    )
    spec_path = tmp_path / "format.txt"
    spec_path.write_text(text, encoding="utf-8")
    md_path = tmp_path / "p.md"
    md_path.write_text(
        CHAPTERED + "# 第一章 绪论\n\n$$a$$ {#eq-a}\n\n# 第三章 方法\n\n$$b$$ {#eq-b}\n",
        encoding="utf-8",
    )
    report = validate_manuscript(md_path, spec_path=spec_path)
    assert report.valid, report.errors
    assert "gate.heading.chapter_number" not in _codes(report), report.diagnostics


def test_handwritten_number_forms_are_recognised() -> None:
    assert chapter_number_in_title("第一章 绪论") == 1
    assert chapter_number_in_title("第 12 章 实现") == 12
    assert chapter_number_in_title("第1章 实现") == 1
    assert chapter_number_in_title("3. 方法") == 3
    assert chapter_number_in_title("3 方法") == 3
    assert chapter_number_in_title("一、绪论") == 1
    assert chapter_number_in_title("第十二章 总结") == 12
    assert chapter_number_in_title("2024 年度报告") is None
    assert chapter_number_in_title("绪论") is None
