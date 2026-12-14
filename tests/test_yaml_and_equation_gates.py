"""YAML 布尔字符串与首标题前公式：正常写法下的静默错输出必须在预检层硬失败。

- `chapters: "false"`：字符串是真值，按 Python 语义会误开按章编号、印出
  错误开关的产物。reader 已按字面理解，预检给带行号的硬错误让作者改写法。
- 首个一级标题前的公式：与第一章首公式同号（重号），静默错编号，
  与 duplicate_label 同级处理。
"""

from __future__ import annotations

from pathlib import Path

from md_to_word.validator.check import validate_manuscript

REPO_ROOT = Path(__file__).resolve().parents[1]
PRESET = REPO_ROOT / "src" / "md_to_word" / "presets" / "zh-academic.txt"


def _validate(tmp_path: Path, text: str):
    path = tmp_path / "p.md"
    path.write_text(text, encoding="utf-8")
    return validate_manuscript(path, spec_path=PRESET)


def test_yaml_bool_string_is_a_preflight_error(tmp_path: Path) -> None:
    report = _validate(
        tmp_path,
        '---\ncrossref:\n  chapters: "false"\n---\n\n# 一\n\n$$a$$ {#eq-a}\n',
    )
    assert not report.valid
    assert "gate.yaml.bool_string" in {d.code for d in report.diagnostics}, report.errors


def test_duplicate_appendix_labels_are_an_error(tmp_path: Path) -> None:
    """两条 `# 附录 A` 都从 A-1 起编，公式编号会撞车，必须在预检拦下。"""
    report = _validate(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n---\n\n# 一\n\n"
        "# 附录 A 甲\n\n$$x$$ {#eq-a}\n\n# 附录 A 乙\n\n$$y$$ {#eq-b}\n",
    )
    assert not report.valid
    assert any(d.code == "gate.appendix.duplicate_label" for d in report.diagnostics)


def test_unlabelled_appendix_gets_the_next_letter(tmp_path: Path) -> None:
    report = _validate(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n---\n\n# 一\n\n"
        "# 附录 A 甲\n\n$$x$$ {#eq-a}\n\n# 附录 乙\n\n$$y$$ {#eq-b}\n",
    )
    assert report.valid, report.errors
    assert not any(d.code == "gate.appendix.duplicate_label" for d in report.diagnostics)


def test_unlabelled_appendix_then_explicit_a_collides(tmp_path: Path) -> None:
    report = _validate(
        tmp_path,
        "---\ncrossref:\n  chapters: true\n---\n\n# 一\n\n"
        "# 附录 甲\n\n$$x$$ {#eq-a}\n\n# 附录 A 乙\n\n$$y$$ {#eq-b}\n",
    )
    assert not report.valid
    assert any(d.code == "gate.appendix.duplicate_label" for d in report.diagnostics)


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
