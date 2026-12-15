"""段落样式行 `%% 样式名 内容`。

与 `# 标题` 同一条排布规则：符号在最前，内容跟在同行。单位是段落，不是区域——
一行即一段，没有闭合符号，也就没有「忘记闭合」。这里锁住认得对、不误伤、写错能报。
"""

from __future__ import annotations

import pytest

from md_to_word.preprocessor.blocks import (
    split_style_line,
    style_line_issues,
    style_line_names,
)
from md_to_word.validator.check import validate_manuscript


def test_splits_name_and_content() -> None:
    assert split_style_line("%% 摘要 本文提出一种方法") == ("摘要", "本文提出一种方法")
    assert split_style_line("%% 关键词 Word；排版") == ("关键词", "Word；排版")


def test_longest_name_wins() -> None:
    """`摘要标题` 必须先于 `摘要` 命中，否则会被拆成 `摘要` + 内容「标题 摘　要」。"""
    assert split_style_line("%% 摘要标题 摘　要") == ("摘要标题", "摘　要")


def test_style_name_is_first_whitespace_token() -> None:
    """样式名不含空白：`%%` 后第一个词是样式名，后面全是正文。"""
    assert split_style_line("%% Abstract-Title 摘要") == ("Abstract-Title", "摘要")
    assert split_style_line("%% Table-Caption **Table 1** Caption") == (
        "Table-Caption", "**Table 1** Caption"
    )
    assert split_style_line("%% Footnote Text body") == ("Footnote", "Text body")


def test_non_style_lines_are_ignored() -> None:
    assert split_style_line("# 一 引言") is None
    assert split_style_line("% 不是样式行") is None
    assert split_style_line("%%摘要 缺空格") is None





@pytest.mark.parametrize(
    ("line", "fragment"),
    [
        ("%% 摘要", "没有正文"),
        ("%% 一级标题 引言", "标题类样式"),
        ("%% 乱写的名字 内容", "不认识样式名"),
        ("%% 摘要 第一行\n续行", "疑似软换行"),
    ],
)
def test_issues_are_reported(line: str, fragment: str) -> None:
    issues = style_line_issues(line)
    assert issues and any(fragment in why for _line, why in issues)


def test_explicit_line_break_after_a_style_line_is_allowed() -> None:
    """`%% 样式 第一行\\` 的续行是同一段，不是把段落样式写丢的软换行。"""
    assert style_line_issues("%% 摘要 第一行\\\n续行\n") == []
    assert style_line_issues("%% 摘要 第一行  \n续行\n") == []


def test_unknown_name_fails_preflight(tmp_path) -> None:
    manuscript = tmp_path / "m.md"
    manuscript.write_text('---\ntitle: "t"\n---\n\n%% 乱写的名字 内容\n', encoding="utf-8")

    report = validate_manuscript(manuscript)
    assert not report.valid
    assert any("乱写的名字" in error for error in report.errors)


def test_fenced_div_is_rejected(tmp_path) -> None:
    """段落样式只有 `%%` 一行这一种写法；`:::` 包裹要明确拒绝，而不是当普通文本静默放过。"""
    manuscript = tmp_path / "m.md"
    manuscript.write_text(
        '---\ntitle: "t"\n---\n\n::: {custom-style="Abstract"}\n正文\n:::\n', encoding="utf-8"
    )

    report = validate_manuscript(manuscript)
    assert not report.valid
    assert any("段落样式" in error for error in report.errors)


def test_pandoc_custom_style_is_not_a_structure_trigger() -> None:
    """`custom-style=` / `:::` 是 Pandoc 写法，不应驱动本工具的必填样式判断。"""
    from md_to_word.template.checks import missing_styles_for_body

    body = (
        'text custom-style="Abstract" and custom-style="Table Caption"\n'
        '::: {#refs}\n'
    )
    assert missing_styles_for_body(body, set()) == []


def test_fenced_div_gets_no_layout_advice() -> None:
    """`:::` 只有一条明确拒绝；不要再对它提「围栏块前加空行」这类排版要求。"""
    from md_to_word.utils.skill_utils import block_marker_issues

    assert block_marker_issues("正文\n::: {.note}\n") == []


def test_style_names_are_collected_for_template_check() -> None:
    names = style_line_names("%% 摘要 正文\n\n%% 表格题注 表 1\n")
    assert names == [(1, "Abstract"), (3, "Table Caption")]


def test_unknown_style_line_is_not_silently_dropped() -> None:
    """预检会拦未知样式名；直接读取或 `--no-check` 时也不能把整行悄悄丢掉。"""
    from md_to_word.model.reader import MarkdownError, read_markdown

    with pytest.raises(MarkdownError) as exc:
        read_markdown("正文。\n\n%% 乱写的名字 内容\n")
    assert exc.value.code == "reader.style_unknown"
    assert exc.value.line == 3
