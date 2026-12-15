"""YAML 布尔字符串与首标题前公式：正常写法下的静默错输出必须在预检层硬失败。

- `chapters: "false"`：字符串是真值，按 Python 语义会误开按章编号、印出
  错误开关的产物。reader 只认 YAML 真布尔，预检给带行号的硬错误让作者改写法。
- 首个一级标题前的公式：按章编号时它前面还没有一级标题，拿不到章号，
  与 duplicate_label 同级处理。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from md_to_word.validator.check import validate_manuscript

REPO_ROOT = Path(__file__).resolve().parents[1]
PRESET = REPO_ROOT / "src" / "md_to_word" / "presets" / "zh-academic.txt"


def _validate(tmp_path: Path, text: str):
    path = tmp_path / "p.md"
    path.write_text(text, encoding="utf-8")
    return validate_manuscript(path, spec_path=PRESET)


def _validate_with(tmp_path: Path, text: str, *format_lines: str):
    """内置预设 + 追加的格式行（编号格式等）。"""
    fmt = tmp_path / "format.txt"
    fmt.write_text(
        PRESET.read_text(encoding="utf-8") + "\n" + "\n".join(format_lines) + "\n",
        encoding="utf-8",
    )
    path = tmp_path / "p.md"
    path.write_text(text, encoding="utf-8")
    return validate_manuscript(path, spec_path=fmt)


def _codes(report) -> set[str]:
    return {d.code for d in report.diagnostics}


def test_yaml_bool_string_is_a_preflight_error(tmp_path: Path) -> None:
    report = _validate(
        tmp_path,
        '---\ncrossref:\n  chapters: "false"\n---\n\n# 一\n\n$$a$$ {#eq-a}\n',
    )
    assert not report.valid
    assert "gate.yaml.bool_string" in {d.code for d in report.diagnostics}, report.errors


def test_bibliography_must_be_a_single_path_string(tmp_path: Path) -> None:
    report = _validate(
        tmp_path,
        "---\nbibliography: [refs.bib]\n---\n\n# 一\n\n正文。\n",
    )
    assert not report.valid
    assert "gate.bib.single_path" in _codes(report), report.errors


def test_unknown_top_level_yaml_key_is_an_error(tmp_path: Path) -> None:
    report = _validate(
        tmp_path,
        "---\nbibliograph: refs.bib\n---\n\n# 一\n\n正文。\n",
    )
    assert not report.valid
    assert "gate.yaml.unknown" in _codes(report), report.errors


def test_crossref_unknown_subkeys_are_an_error(tmp_path: Path) -> None:
    report = _validate(
        tmp_path,
        "---\ncrossref:\n  chapter: true\n---\n\n# 一\n\n正文。\n",
    )
    assert not report.valid
    assert "gate.crossref.unknown" in _codes(report), report.errors


def test_crossref_must_be_a_mapping(tmp_path: Path) -> None:
    report = _validate(
        tmp_path,
        "---\ncrossref: chapters\n---\n\n# 一\n\n正文。\n",
    )
    assert not report.valid
    assert "gate.crossref.not_mapping" in _codes(report), report.errors


def test_yaml_boolean_must_be_a_real_bool(tmp_path: Path) -> None:
    report = _validate(
        tmp_path,
        "---\ncrossref:\n  chapters: 1\n---\n\n# 一\n\n正文。\n",
    )
    assert not report.valid
    assert "gate.yaml.bool_type" in _codes(report), report.errors


def test_unlabelled_appendix_with_equation_is_an_error(tmp_path: Path) -> None:
    """附录有带标签的公式、标题却没写标识：不替作者补 A、B、C，直接报错。"""
    report = _validate(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n---\n\n# 一\n\n"
        "# 附录 实验数据\n\n$$x$$ {#eq-a}\n",
    )
    assert not report.valid
    assert any(d.code == "gate.appendix.label_missing" for d in report.diagnostics)


def test_unlabelled_appendix_without_equations_is_fine(tmp_path: Path) -> None:
    """没有带标签公式时，附录标识本来就用不上，不拦。"""
    report = _validate(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n---\n\n# 一\n\n# 附录 实验数据\n\n正文。\n",
    )
    assert report.valid, report.errors
    assert not any(d.code == "gate.appendix.label_missing" for d in report.diagnostics)


def test_display_equation_inside_a_blockquote_says_why(tmp_path: Path) -> None:
    """引用块不承载独立公式；提示要给真实原因，而不是让人把公式挪出引用块。"""
    report = _validate(tmp_path, "# 一\n\n> $$x$$ {#eq-a}\n")
    assert not report.valid
    assert any("引用块里不支持独立公式" in e for e in report.errors), report.errors


def test_link_citations_bool_string_is_a_preflight_error(tmp_path: Path) -> None:
    (tmp_path / "r.bib").write_text(
        "@article{a, author={A, B}, title={T}, year={2020}}\n", encoding="utf-8")
    report = _validate(
        tmp_path,
        '---\nbibliography: r.bib\nlink-citations: "false"\n---\n\n# 一\n\n正文 [@a]。\n',
    )
    assert not report.valid
    assert "gate.yaml.bool_string" in {d.code for d in report.diagnostics}, report.errors


def test_equation_before_first_heading_is_a_preflight_error(tmp_path: Path) -> None:
    report = _validate(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n---\n\n$$a$$ {#eq-pre}\n\n# 一\n\n$$b$$ {#eq-a}\n",
    )
    assert not report.valid
    assert "gate.equation.before_chapter" in {d.code for d in report.diagnostics}, report.errors


def test_equation_after_first_heading_passes(tmp_path: Path) -> None:
    report = _validate(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n---\n\n# 一\n\n$$a$$ {#eq-a}\n\n$$b$$ {#eq-b}\n",
    )
    assert "gate.equation.before_chapter" not in {d.code for d in report.diagnostics}, report.errors
    assert "gate.yaml.bool_string" not in {d.code for d in report.diagnostics}, report.errors


def test_fenced_equation_example_does_not_trip_the_gate(tmp_path: Path) -> None:
    """围栏里的 `$$…{#eq-…}` 是语法示例，不是首标题前的真公式。"""
    report = _validate(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n---\n\n"
        "```markdown\n$$a$$ {#eq-in-code}\n```\n\n# 一\n\n$$b$$ {#eq-a}\n",
    )
    assert report.valid, report.errors
    assert "gate.equation.before_chapter" not in {d.code for d in report.diagnostics}


def test_inline_code_equation_example_does_not_trip_the_gate(tmp_path: Path) -> None:
    report = _validate(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n---\n\n"
        "公式写成 `$$a$$ {#eq-a}` 这样。\n\n# 一\n\n$$b$$ {#eq-b}\n",
    )
    assert report.valid, report.errors
    assert "gate.equation.before_chapter" not in {d.code for d in report.diagnostics}


def test_fenced_heading_does_not_hide_a_real_pre_heading_equation(tmp_path: Path) -> None:
    """代码示例里的 `# 标题` 不能把 `seen_heading` 置真，否则真错误会漏报。"""
    report = _validate(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n---\n\n"
        "```\n# 假标题\n```\n\n$$a$$ {#eq-pre}\n\n# 一\n",
    )
    assert not report.valid
    assert "gate.equation.before_chapter" in {d.code for d in report.diagnostics}, report.errors


def test_continuous_equation_format_is_not_gated_by_yaml_chapters(tmp_path: Path) -> None:
    """写出器按生效格式里有没有 `{c}` 分章；显式连续格式时预检不能拿 YAML 开关拦。"""
    fmt = tmp_path / "continuous.txt"
    fmt.write_text(
        PRESET.read_text(encoding="utf-8") + "\n公式编号格式：（{n}）\n",
        encoding="utf-8",
    )
    path = tmp_path / "p.md"
    path.write_text(
        "---\ncrossref:\n  chapters: true\n---\n\n$$a$$ {#eq-pre}\n\n# 一\n",
        encoding="utf-8",
    )
    from md_to_word.validator.check import validate_manuscript

    report = validate_manuscript(path, spec_path=fmt)
    assert report.valid, report.errors
    assert "gate.equation.before_chapter" not in {d.code for d in report.diagnostics}


# ══════════════════════════════════════════════════════════════════════
# 标题判据与读取器一致：缩进的一级标题也是标题，YAML 注释里的 `# …` 不是。
# ══════════════════════════════════════════════════════════════════════

def test_indented_first_heading_is_not_a_pre_heading_equation(tmp_path: Path) -> None:
    """`  # 第一章` 经 strip 后是合法一级标题，公式在它后面，不该算「首标题前」。"""
    report = _validate(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n---\n\n  # 第一章 绪论\n\n$$a$$ {#eq-a}\n",
    )
    assert "gate.equation.before_chapter" not in _codes(report), report.errors


def test_indented_unlabelled_appendix_with_equation_is_an_error(tmp_path: Path) -> None:
    """缩进的附录标题同样参与附录判据，与写出器保持一致。"""
    report = _validate_with(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n---\n\n"
        "# 一 引言\n\n  # 附录 数据\n\n$$x$$ {#eq-a}\n",
        "公式编号格式：（{n}）",
        "附录公式编号格式：（附{c}-{n}）",
    )
    assert "gate.appendix.label_missing" in _codes(report), report.errors
    # 行号是稿件行号（frontmatter 占 4 行 + 附录标题在正文第 4 行），不是正文相对行号。
    diag = next(d for d in report.diagnostics if d.code == "gate.appendix.label_missing")
    assert diag.line == 8, diag


def test_indented_labelled_appendix_with_equation_passes(tmp_path: Path) -> None:
    report = _validate_with(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n---\n\n"
        "# 一 引言\n\n  # 附录 A 数据\n\n$$x$$ {#eq-a}\n",
        "公式编号格式：（{n}）",
        "附录公式编号格式：（附{c}-{n}）",
    )
    assert "gate.appendix.label_missing" not in _codes(report), report.errors
    assert "gate.equation.before_chapter" not in _codes(report), report.errors


def test_appendix_gate_does_not_depend_on_body_chaptering(tmp_path: Path) -> None:
    """正文显式连续编号只关掉 10c/10d，不能把只看附录格式的 10e 一起关掉。"""
    report = _validate_with(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n---\n\n"
        "# 一 引言\n\n# 附录 数据\n\n$$x$$ {#eq-a}\n",
        "公式编号格式：（{n}）",
        "附录公式编号格式：（附{c}-{n}）",
    )
    assert "gate.appendix.label_missing" in _codes(report), report.errors


def test_appendix_format_inherits_body_when_unset(tmp_path: Path) -> None:
    """附录没单独写格式时沿用正文格式；正文显式 `（{n}）` 时附录也不分章，不需标识。"""
    report = _validate_with(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n---\n\n"
        "# 一 引言\n\n# 附录 数据\n\n$$x$$ {#eq-a}\n",
        "公式编号格式：（{n}）",
    )
    assert "gate.appendix.label_missing" not in _codes(report), report.errors


def test_explicit_chaptered_appendix_format_still_requires_a_label(tmp_path: Path) -> None:
    """对照：同样的正文格式，附录显式写了 `{c}` 就仍需附录标识。"""
    report = _validate_with(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n---\n\n"
        "# 一 引言\n\n# 附录 数据\n\n$$x$$ {#eq-a}\n",
        "公式编号格式：（{n}）",
        "附录公式编号格式：（附{c}-{n}）",
    )
    assert "gate.appendix.label_missing" in _codes(report), report.errors


def test_equation_label_demo_in_appendix_prose_is_not_an_equation(tmp_path: Path) -> None:
    """正文里演示 `{#eq-2}` 写法时行内没有 `$$`，不是公式，不该触发附录判据。"""
    report = _validate(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n---\n\n"
        "# 一 引言\n\n# 附录 数据\n\n标签写成 {#eq-2} 这样。\n",
    )
    assert "gate.appendix.label_missing" not in _codes(report), report.errors


def test_prose_mentioning_a_label_is_not_a_display_equation(tmp_path: Path) -> None:
    """说明句里同时有 `$$` 与 `{#eq-2}`，但行尾不是 `$$`：读取器不挂标签，预检也不拦。"""
    report = _validate(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n---\n\n"
        "# 一 引言\n\n# 附录 数据\n\n说明：$$ 与 {#eq-2} 要写在同一行。\n",
    )
    assert "gate.appendix.label_missing" not in _codes(report), report.errors


def test_prose_mentioning_a_label_before_first_heading_is_not_an_equation(
    tmp_path: Path,
) -> None:
    report = _validate(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n---\n\n"
        "说明：$$ 与 {#eq-2} 要写在同一行。\n\n# 一 引言\n",
    )
    assert "gate.equation.before_chapter" not in _codes(report), report.errors


@pytest.mark.parametrize("equation", ["$$x$$ {#eq-a}", "$$ {#eq-a}"])
def test_closed_labelled_equations_are_still_gated(
    tmp_path: Path, equation: str
) -> None:
    """标签前以 `$$` 收尾的独立公式仍算公式。"""
    report = _validate(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n---\n\n"
        f"# 一 引言\n\n# 附录 数据\n\n{equation}\n",
    )
    assert "gate.appendix.label_missing" in _codes(report), report.errors


def test_yaml_comment_chapter_number_does_not_participate(tmp_path: Path) -> None:
    """YAML 注释里的 `# 第二章` 不是标题，不能把第一章判成「写了第二章」。"""
    report = _validate(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n# 第二章\n---\n\n# 第一章 绪论\n\n正文。\n",
    )
    assert "gate.heading.chapter_number" not in _codes(report), report.warnings


def test_yaml_comment_heading_does_not_hide_a_pre_heading_equation(tmp_path: Path) -> None:
    """YAML 注释 `# 配置说明` 不能让 `seen_heading` 置真，否则真错误被漏掉。"""
    report = _validate(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n# 配置说明\n---\n\n"
        "$$a$$ {#eq-pre}\n\n# 一 引言\n",
    )
    assert "gate.equation.before_chapter" in _codes(report), report.errors


def test_yaml_comment_appendix_headings_do_not_trigger_the_appendix_gate(
    tmp_path: Path,
) -> None:
    """YAML 注释里的附录标题不是正文附录；真正的首标题前公式仍照报。"""
    report = _validate(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n# 附录 A\n# 附录 数据\n---\n\n"
        "$$a$$ {#eq-pre}\n\n# 一 引言\n",
    )
    assert "gate.appendix.label_missing" not in _codes(report), report.errors
    assert "gate.equation.before_chapter" in _codes(report), report.errors


def test_indented_heading_participates_in_chapter_numbering(tmp_path: Path) -> None:
    report = _validate(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n---\n\n"
        "  # 第一章 绪论\n\n$$a$$ {#eq-a}\n\n  # 第二章 方法\n\n$$b$$ {#eq-b}\n",
    )
    assert "gate.heading.chapter_number" not in _codes(report), report.warnings
