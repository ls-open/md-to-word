"""面向用户的错误消息要能照着改稿，语法字面量不能被转义成双花括号。

`writer.appendix_label_missing` 由写出器以 `t(key, lang)` 调用、不带 kwargs；消息里的
`{c}` 是公式编号格式里的语法字面量，原先为 `.format()` 写成 `{{c}}`，用户看到的就是
`{{c}}`——照着报错改反而改不对。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from md_to_word.model.reader import read_markdown
from md_to_word.template.builder import build_template
from md_to_word.utils.skill_utils import dialect_issues
from md_to_word.writer import UnsupportedFeature, write_docx

REPO_ROOT = Path(__file__).resolve().parents[1]
PRESET = (REPO_ROOT / "src" / "md_to_word" / "presets" / "zh-academic.txt").read_text(encoding="utf-8")

BY_CHAPTER = "---\ncrossref:\n  chapters: true\n---\n\n"


@pytest.fixture()
def template(tmp_path: Path) -> Path:
    out = tmp_path / "template.docx"
    build_template(PRESET, out)
    return out


@pytest.mark.parametrize(
    ("body", "equation_format"),
    [
        (
            BY_CHAPTER + "# 一\n\n$$a$$ {#eq-1}\n\n# 附录 实验数据\n\n$$b$$ {#eq-2}\n",
            "（{c}-{n}）",
        ),
        (
            BY_CHAPTER + "# Intro\n\n$$a$$ {#eq-1}\n\n# Appendix Data\n\n$$b$$ {#eq-2}\n",
            "({c}.{n})",
        ),
    ],
    ids=["zh", "en"],
)
def test_appendix_label_missing_prints_a_single_brace_c(
    template: Path, tmp_path: Path, body: str, equation_format: str,
) -> None:
    """无标识附录 + 带标签公式：报错里的 `{c}` 必须原样出现，不能是 `{{c}}`。"""
    model = read_markdown(body)
    with pytest.raises(UnsupportedFeature) as excinfo:
        write_docx(
            model, template, tmp_path / "out.docx",
            equation_number_format=equation_format,
            appendix_equation_number_format=equation_format,
        )

    message = str(excinfo.value)
    assert "`{c}`" in message, message
    assert "{{c}}" not in message, message


@pytest.mark.parametrize(
    ("text", "lang", "literal", "doubled"),
    [
        ("正文 [文字]{#sec} 测试。\n", "zh", "{#标识}", "{{#标识}}"),
        ("Body [text]{#sec} test.\n", "en", "{#id}", "{{#id}}"),
    ],
    ids=["zh", "en"],
)
def test_span_attr_message_prints_a_single_brace(
    text: str, lang: str, literal: str, doubled: str,
) -> None:
    """`gate.dialect.span_attr` 也是无 kwargs 调用：`{#id}` 不能印成 `{{#id}}`。"""
    issues = dialect_issues(text, lang=lang)
    assert len(issues) == 1, issues

    message = issues[0][1]
    assert literal in message, message
    assert doubled not in message, message
