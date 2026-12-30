"""导前预检四道门禁的回归：只比对「拦不拦」，不比对文案。"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from md_to_word.template.builder import build_template
from md_to_word.validator.check import validate_manuscript

REPO_ROOT = Path(__file__).resolve().parents[1]
PRESET = REPO_ROOT / "src" / "md_to_word" / "presets" / "zh-academic.txt"
FIGURE = REPO_ROOT / "demo" / "01_chinese_thesis" / "figures" / "qa_pipeline.png"

BASE_YAML = '---\n---\n\n# 一 引言\n\n正文一段。\n'
CROSSREF_YAML = (
    '---\ncrossref:\n  eq-prefix: "式"\n'
    '---\n\n# 一 引言\n'
)


def _requirements_without(*rows: str) -> str:
    """内置预设删掉指定前缀的行——模拟「要求文件漏声明某结构」。"""
    kept = [
        line
        for line in PRESET.read_text(encoding="utf-8").splitlines()
        if not any(line.startswith(row) for row in rows)
    ]
    return "\n".join(kept) + "\n"


# name -> (稿件正文, 要删掉的要求文件行；None=不给要求文件, 期望是否拦)
CASES = {
    "clean": (BASE_YAML, None, False),
    "table_without_style_rows": (
        BASE_YAML
        + "\n%% 表格题注 表 1 测试\n| 甲 | 乙 |\n|:--|:--|\n| 1 | 2 |\n",
        ("表格：", "表头："),
        True,
    ),
    "latex_tag": (BASE_YAML + "\n$$E = mc^2 \\tag{1}$$\n", None, True),
    # 图片宽度超版心阻断：不替作者静默钳宽
    "image_wider_than_text_block": (
        BASE_YAML + "\n![](figures/qa_pipeline.png){width=30cm}\n",
        (),  # 版心要从要求文件算，故必须给文件，但不删任何行
        True,
    ),
    "citation_without_bibliography": (BASE_YAML + "\n见 [@smith2024]。\n", None, True),
    "crossref_without_bibliography": (
        CROSSREF_YAML + "\n$$E = mc^2$$ {#eq-a}\n\n见 @eq-a。\n",
        None,
        False,
    ),
    "undefined_crossref": (CROSSREF_YAML + "\n见 @eq-missing。\n", None, True),
    # 交叉引用写成引文方括号：渲染期会被当条目去查，然后从 citeproc 深处抛异常，
    # 最后被兜底成「未预料到的内部错误…本工具的缺陷」——归因完全错了，必须在预检拦下。
    "bracketed_crossref": (
        CROSSREF_YAML + "\n$$E = mc^2$$ {#eq-a}\n\n见 [@eq-a]。\n",
        None,
        True,
    ),
    # 引擎只认正文的样式行：YAML 里的摘要/关键词没有任何排版位置，静默丢一段摘要
    # 比报错难查得多，所以这里拦下来并说清该写成什么样。
    "yaml_abstract": (
        '---\nabstract: |\n  摘要正文。\n---\n\n# 一 引言\n\n正文。\n',
        None,
        True,
    ),
    "yaml_keywords": ('---\nkeywords: [甲, 乙]\n---\n\n正文。\n', None, True),
    # 标题、作者、日期同理：位置由作者定（可能排在封面之后），YAML 没有位置
    "yaml_title": ('---\ntitle: "题目"\n---\n\n正文。\n', None, True),
    "yaml_author": ('---\nauthor: [张三]\n---\n\n正文。\n', None, True),
    # 正文写法才是正典
    "title_as_style_line": ('%% 文档标题 题目\n\n# 一 引言\n\n正文。\n', None, False),
    # 题注写在 `![…]` 里：引擎不把它当题注排，等于丢内容
    "caption_in_alt": (
        BASE_YAML + "\n![图 1-1 框架图](figures/qa_pipeline.png){width=10cm}\n",
        None,
        True,
    ),
    # 正规写法：独立题注段 + 只留无障碍文字的图片行
    "caption_as_style_line": (
        BASE_YAML + "\n%% 图片题注 图 1-1 框架图\n\n![](figures/qa_pipeline.png){width=10cm}\n",
        None,
        False,
    ),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_preflight_verdict(name: str, tmp_path: Path) -> None:
    body, dropped_rows, expected_blocked = CASES[name]
    (tmp_path / "manuscript.md").write_text(body, encoding="utf-8")
    (tmp_path / "figures").mkdir(exist_ok=True)
    if FIGURE.exists():
        shutil.copy(FIGURE, tmp_path / "figures" / "qa_pipeline.png")

    requirements = None
    if dropped_rows is not None:
        requirements = tmp_path / "format.txt"
        requirements.write_text(_requirements_without(*dropped_rows), encoding="utf-8")

    report = validate_manuscript(tmp_path / "manuscript.md", spec_path=requirements)

    assert report.valid is not expected_blocked, (
        f"{name}: 期望{'拦' if expected_blocked else '放'}，实际"
        f"{'拦' if not report.valid else '放'}：{report.errors}"
    )


def test_visible_issues_warn_instead_of_blocking(tmp_path: Path) -> None:
    """看得见的问题只提醒：多一页、宽度被钳、题注离得远，作者可以自行收尾。"""
    (tmp_path / "figures").mkdir()
    if FIGURE.exists():
        shutil.copy(FIGURE, tmp_path / "figures" / "qa_pipeline.png")
    manuscript = tmp_path / "m.md"
    manuscript.write_text(
        '---\n---\n\n# 一 引言\n\n### 跳级标题\n\n正文。\n\n'
        "%% 表格题注 表 1 测试\n\n正文隔开了题注和表格。\n\n| 甲 | 乙 |\n|:--|:--|\n| 1 | 2 |\n",
        encoding="utf-8",
    )
    requirements = tmp_path / "format.txt"
    requirements.write_text(PRESET.read_text(encoding="utf-8"), encoding="utf-8")

    report = validate_manuscript(manuscript, spec_path=requirements)
    assert report.valid, f"看得见的问题不该阻断：{report.errors}"
    assert any("标题" in w for w in report.warnings)
    assert any("题注" in w for w in report.warnings)


def test_bibliography_without_title_is_an_error_when_cited(tmp_path: Path) -> None:
    """有引文却没有 `%% 参考文献标题`：条目无处安放，必须阻断。"""
    bib = tmp_path / "refs.bib"
    bib.write_text(
        "@article{smith2024,\n  author={Smith, J.},\n  title={T},\n  year={2024},\n  journal={J}\n}\n",
        encoding="utf-8",
    )
    manuscript = tmp_path / "m.md"
    manuscript.write_text(
        '---\nbibliography: refs.bib\ncsl: apa.csl\n---\n\n# 一 引言\n\n见 [@smith2024]。\n',
        encoding="utf-8",
    )

    report = validate_manuscript(manuscript)
    assert not report.valid
    assert any(d.code == "gate.bib.title_missing" for d in report.diagnostics), report.errors


def test_missing_reference_title_without_citations_is_not_reported(tmp_path: Path) -> None:
    """声明了 bibliography 但一条引文都没有：没有条目要落位，不必提醒缺标题。"""
    (tmp_path / "refs.bib").write_text(
        "@article{smith2024, author={Smith, J.}, title={T}, year={2024}, journal={J}}\n",
        encoding="utf-8",
    )
    manuscript = tmp_path / "m.md"
    manuscript.write_text(
        "---\nbibliography: refs.bib\ncsl: apa.csl\n---\n\n# 一 引言\n\n正文。\n",
        encoding="utf-8",
    )
    report = validate_manuscript(manuscript)
    assert report.valid, report.errors
    assert not any(d.code == "gate.bib.title_missing" for d in report.diagnostics)


def test_reference_section_title_in_yaml_is_an_error(tmp_path: Path) -> None:
    """YAML 的 reference-section-title 不是契约键：和 title 等一样是内容性字段硬错误。"""
    bib = tmp_path / "refs.bib"
    bib.write_text(
        "@article{smith2024,\n  author={Smith, J.},\n  title={T},\n  year={2024},\n  journal={J}\n}\n",
        encoding="utf-8",
    )
    manuscript = tmp_path / "m.md"
    manuscript.write_text(
        '---\nbibliography: refs.bib\ncsl: apa.csl\n'
        'reference-section-title: 参考文献\n---\n\n# 一 引言\n\n见 [@smith2024]。\n\n'
        '%% 参考文献标题 参考文献\n',
        encoding="utf-8",
    )

    report = validate_manuscript(manuscript)
    assert not report.valid
    assert any(d.code == "gate.yaml.key_unused" and "reference-section-title" in d.message
               for d in report.diagnostics), report.diagnostics
    assert not any(d.code == "gate.yaml.unknown" for d in report.diagnostics), report.diagnostics


# ══════════════════════════════════════════════════════════════════════
# 门禁消息的语种
#
# 英文作者被拦下时必须读到英文：提示里的样式名举例也得是 `Abstract` 而不是「摘要」。
# 判定与语言无关（上面那批用例锁的是判定），这里锁的是「同一份稿子换个读者，读到
# 等价的话」。
# ══════════════════════════════════════════════════════════════════════

CJK_RE = re.compile(r"[一-鿿]")

# 一份稿件同时踩四道阻断门禁：未定义交叉引用、图片不存在、未知样式名、
# `[@key]` 却没有 bibliography。中英各写一份，结构一一对应。
GATE_BODY = {
    "en": (
        '---\n---\n\n# 1 Introduction\n\n%% NoSuchStyleName hello\n\n'
        "See [@missing2020] and @eq-nowhere.\n\n![](nope.png)\n"
    ),
    "zh": (
        '---\n---\n\n# 1 引言\n\n%% 不存在的样式名 你好\n\n'
        "见 [@missing2020] 与 @eq-nowhere。\n\n![](nope.png)\n"
    ),
}


def _gate_report(tmp_path: Path, lang: str) -> list[str]:
    manuscript = tmp_path / f"m_{lang}.md"
    manuscript.write_text(GATE_BODY[lang], encoding="utf-8")
    report = validate_manuscript(manuscript, lang=lang)
    assert not report.valid, f"{lang}: 这份稿子应当被拦下"
    return report.errors + report.warnings


def test_english_manuscript_gets_english_gate_messages(tmp_path: Path) -> None:
    messages = _gate_report(tmp_path, "en")
    joined = "\n".join(messages)

    assert "cross-reference target missing" in joined, joined
    assert "image file not found" in joined, joined
    assert "unknown style name" in joined, joined
    assert "no `bibliography:`" in joined, joined
    # 中文一个都不能漏进来（含样式名举例）
    assert not CJK_RE.search(joined), [m for m in messages if CJK_RE.search(m)]


def test_chinese_manuscript_keeps_chinese_gate_messages(tmp_path: Path) -> None:
    messages = _gate_report(tmp_path, "zh")
    joined = "\n".join(messages)

    assert "交叉引用缺失目标" in joined, joined
    assert "图片文件不存在" in joined, joined
    assert "不认识样式名" in joined, joined
    assert "但稿件未声明 `bibliography:`" in joined, joined
    # 中文消息里不该冒出英文句子（bib key 一类标识符除外）
    assert "cross-reference target missing" not in joined
    assert "image file not found" not in joined


def test_style_name_examples_follow_the_manuscript_language(tmp_path: Path) -> None:
    """同一道「样式名不认识」门禁，中文稿举中文名，英文稿举正典名。"""
    en = "\n".join(_gate_report(tmp_path, "en"))
    zh = "\n".join(_gate_report(tmp_path, "zh"))

    assert "Abstract / Keywords / Table-Caption / Table-Note / References-Title" in en
    assert "摘要 / 关键词 / 表格题注 / 表注 / 参考文献标题" in zh


def test_gate_language_does_not_change_the_verdict(tmp_path: Path) -> None:
    """语种只换措辞：同一条判据的中英两栏必须一起拦、一起放。"""
    cases = (
        ("---\n---\n\n# 1 Introduction\n\nSee [@missing2020].\n",
         "---\n---\n\n# 1 引言\n\n见 [@missing2020]。\n"),
        ("---\n---\n\n# 1 Introduction\n\nSee @eq-nowhere.\n",
         "---\n---\n\n# 1 引言\n\n见 @eq-nowhere。\n"),
        ("---\n---\n\n# 1 Introduction\n\n%% BadStyleName hello\n",
         "---\n---\n\n# 1 引言\n\n%% 不存在的样式名 你好\n"),
        ("---\n---\n\n# 1 Introduction\n\n![](nope.png)\n",
         "---\n---\n\n# 1 引言\n\n![](nope.png)\n"),
        ("---\n---\n\n# 1 Introduction\n\nBody text.\n",
         "---\n---\n\n# 1 引言\n\n正文一段。\n"),
    )
    for i, (en_body, zh_body) in enumerate(cases):
        verdicts = {}
        for lang, body in (("en", en_body), ("zh", zh_body)):
            manuscript = tmp_path / f"v{i}_{lang}.md"
            manuscript.write_text(body, encoding="utf-8")
            verdicts[lang] = validate_manuscript(manuscript, lang=lang).valid
        assert verdicts["en"] == verdicts["zh"], f"case {i}: {verdicts}"


def test_pipeline_passes_the_manuscript_language_to_the_gate(tmp_path: Path) -> None:
    """端到端：英文稿经流水线被拦下时，报错是英文（`lang` 一路传到门禁）。"""
    from md_to_word.pipeline import ExportOptions, run_export_pipeline

    manuscript = tmp_path / "paper.md"
    manuscript.write_text(
        '---\n---\n\n# 1 Introduction\n\nSee [@missing2020].\n', encoding="utf-8"
    )
    result = run_export_pipeline(
        ExportOptions(input_path=manuscript, output_path=tmp_path / "o.docx", preset="en-nature")
    )
    assert result.returncode == 1
    joined = "\n".join(result.errors)
    assert "no `bibliography:`" in joined, joined
    assert not CJK_RE.search(joined), result.errors


# ══════════════════════════════════════════════════════════════════════
# 文献区标题：认名字走词表，别只认中文
#
# 曾经写成 `^%%\s*参考文献标题\s` 的中文字面量正则：英文稿写 `%% References Title …`
# 时文献列表其实生成成功，预检却还提醒「没写抬头」，而让他补的就是他已写的那一行——
# 按提示改永远清不掉。
# ══════════════════════════════════════════════════════════════════════

BIB_REF = "@article{smith2024,\n  author={Smith, J.},\n  title={T},\n  year={2024},\n  journal={J}\n}\n"


def _reference_title_report(tmp_path: Path, lang: str, title_line: str | None):
    (tmp_path / "refs.bib").write_text(BIB_REF, encoding="utf-8")
    body = "# 1 Introduction\n\nSee [@smith2024].\n" if lang == "en" else "# 1 引言\n\n见 [@smith2024]。\n"
    if title_line:
        body += f"\n{title_line}\n"
    manuscript = tmp_path / f"m_{lang}.md"
    manuscript.write_text(
        f"---\nbibliography: refs.bib\ncsl: apa.csl\n---\n\n{body}", encoding="utf-8"
    )
    return validate_manuscript(manuscript, lang=lang)


@pytest.mark.parametrize("lang,title_line", [
    ("en", "%% References-Title References"),
    ("zh", "%% 参考文献标题 参考文献"),
])
def test_reference_section_title_accepts_canonical_spellings(
    tmp_path: Path, lang: str, title_line: str
) -> None:
    """词表里指向 `References Title` 的写法都算写了抬头——提醒不该对着已写的行喊。"""
    report = _reference_title_report(tmp_path, lang, title_line)
    assert not any(d.code == "gate.bib.title_missing" for d in report.diagnostics), report.warnings


@pytest.mark.parametrize("lang,missing", [("en", "References-Title"), ("zh", "参考文献标题")])
def test_missing_reference_section_title_errors_in_the_right_language(
    tmp_path: Path, lang: str, missing: str
) -> None:
    report = _reference_title_report(tmp_path, lang, None)
    assert not report.valid
    assert any(missing in w for w in report.errors), report.errors


# ══════════════════════════════════════════════════════════════════════
# 写出器 / 公式 / 文献渲染的报错也得跟语言走
#
# 这些异常的原文会经 `pipeline.unsupported` / `pipeline.csl_error` 露给用户。外壳双语了、
# 里面还是中文，英文作者看到的仍是半截话。
# ══════════════════════════════════════════════════════════════════════

def test_writer_errors_follow_the_language(tmp_path: Path) -> None:
    from md_to_word.model.reader import read_markdown
    from md_to_word.template.builder import build_template
    from md_to_word.writer import UnsupportedFeature, write_docx

    template = tmp_path / "tpl.docx"
    build_template(PRESET.read_text(encoding="utf-8"), template)

    # 交叉引用指向不存在的标签：写出器是最后一道，按语言报错
    for lang, fragment in (("en", "the label eq-nowhere does not exist"),
                           ("zh", "指向的标签不存在")):
        model = read_markdown("见 @eq-nowhere。\n")
        with pytest.raises(UnsupportedFeature) as exc:
            write_docx(model, template, tmp_path / f"{lang}.docx", lang=lang)
        message = str(exc.value)
        assert fragment in message, message
        assert not (CJK_RE.search(message) if lang == "en" else ""), message


def test_math_errors_follow_the_language() -> None:
    from md_to_word.transform.mathml2omml import UnsupportedMath, latex_to_omml, mathml_to_omml

    # 没覆盖的 MathML 元素
    mathml = "<math><reallweird/></math>"
    with pytest.raises(UnsupportedMath) as exc:
        mathml_to_omml(mathml, "en")
    assert "unsupported MathML element: reallweird" in str(exc.value), str(exc.value)
    assert not CJK_RE.search(str(exc.value))

    with pytest.raises(UnsupportedMath) as exc:
        mathml_to_omml(mathml, "zh")
    assert "尚未支持的 MathML 元素" in str(exc.value), str(exc.value)

    # LaTeX 解析失败（`\frac{1}{` 括号不闭合，latex2mathml 直接抛）
    with pytest.raises(UnsupportedMath) as exc:
        latex_to_omml(r"\frac{1}{", "en")
    assert "LaTeX could not be parsed" in str(exc.value), str(exc.value)
    assert not CJK_RE.search(str(exc.value))


def test_citation_errors_follow_the_language(tmp_path: Path) -> None:
    from md_to_word.config import default_csl_path
    from md_to_word.transform.citations import CitationEngine, CitationError

    csl = default_csl_path("# Introduction\n\nBody.\n")
    for lang, fragment in (("en", "the bibliography has no usable entries"),
                           ("zh", "文献库里没有可用条目")):
        with pytest.raises(CitationError) as exc:
            CitationEngine("", csl, lang)
        assert fragment in str(exc.value), str(exc.value)


def test_pipeline_reports_writer_failure_in_the_manuscript_language(tmp_path: Path) -> None:
    """端到端：跳过门禁、让写出器自己撞上未定义的交叉引用，理由也必须是英文。"""
    from md_to_word.pipeline import ExportOptions, run_export_pipeline

    manuscript = tmp_path / "paper.md"
    manuscript.write_text(
        '---\n---\n\n# 1 Introduction\n\nSee @eq-nowhere.\n', encoding="utf-8"
    )
    result = run_export_pipeline(
        ExportOptions(
            input_path=manuscript, output_path=tmp_path / "o.docx",
            preset="en-nature", check_md=False,
        )
    )
    assert result.returncode == 1
    joined = "\n".join(result.errors)
    assert "the label eq-nowhere does not exist" in joined, joined
    assert not CJK_RE.search(joined), result.errors


def test_toc_depth_overflow_errors_instead_of_crashing(tmp_path: Path) -> None:
    """`{{< toc 99 >}}` 以前会带着中文 traceback 崩掉；现在走正常的「写不出来」路径。"""
    from md_to_word.pipeline import ExportOptions, run_export_pipeline

    for lang, fragment in (("en", "the TOC depth must be between 1 and 5; got 99"),
                           ("zh", "目录收录级数要在 1–5 之间，收到 99")):
        manuscript = tmp_path / f"toc_{lang}.md"
        body = "# 1 Introduction\n\nBody.\n" if lang == "en" else "# 一 引言\n\n正文。\n"
        manuscript.write_text(
            f"---\n---\n\n{body}\n{{{{< toc 99 >}}}}\n", encoding="utf-8"
        )
        result = run_export_pipeline(
            ExportOptions(
                input_path=manuscript, output_path=tmp_path / f"o_{lang}.docx",
                preset="en-nature" if lang == "en" else "zh-academic",
            )
        )
        assert result.returncode == 1, result.errors
        joined = "\n".join(result.errors)
        assert fragment in joined, joined


def test_incomplete_mathml_degrades_to_unsupported_math() -> None:
    """`\\frac{1}` 只有一个参数：`_on_mfrac` 会炸成 ValueError。

    那是作者把公式写坏了，不是程序的 bug——必须收成 `UnsupportedMath`，走正常报错路径，
    否则 traceback 会穿过 pipeline 的 `except`。
    """
    from md_to_word.transform.mathml2omml import UnsupportedMath, latex_to_omml

    for lang, fragment in (("en", "the equation structure is incomplete (mfrac)"),
                           ("zh", "公式结构不完整（mfrac）")):
        with pytest.raises(UnsupportedMath) as exc:
            latex_to_omml(r"\frac{1}", lang)
        assert fragment in str(exc.value), str(exc.value)
        assert not (CJK_RE.search(str(exc.value)) if lang == "en" else ""), str(exc.value)


def test_incomplete_equation_reports_instead_of_crashing(tmp_path: Path) -> None:
    from md_to_word.pipeline import ExportOptions, run_export_pipeline

    for lang, fragment in (("en", "the equation structure is incomplete"),
                           ("zh", "公式结构不完整")):
        body = "# 1 Introduction\n\n$$\\frac{1}$$\n" if lang == "en" else "# 一 引言\n\n$$\\frac{1}$$\n"
        manuscript = tmp_path / f"eq_{lang}.md"
        manuscript.write_text(f"---\n---\n\n{body}", encoding="utf-8")
        result = run_export_pipeline(
            ExportOptions(
                input_path=manuscript, output_path=tmp_path / f"eq_{lang}.docx",
                preset="en-nature" if lang == "en" else "zh-academic",
            )
        )
        assert result.returncode == 1, result.errors
        joined = "\n".join(result.errors)
        assert fragment in joined, joined


# ══════════════════════════════════════════════════════════════════════
# 导出后对账的类别与明细也得跟语言走
#
# pipeline 把它们拼成 `  [类别] 说明` 塞进 errors：外壳双语了、明细还是中文，
# 英文作者看到的仍是半截话。
# ══════════════════════════════════════════════════════════════════════

@pytest.fixture()
def mismatched_audit_pair(tmp_path: Path):
    """产物出自中文预设的模板，要求文件却用英文预设——真实的对账失败场景。"""
    from md_to_word.audit.inspector import audit_docx_against_spec
    from md_to_word.model.reader import read_markdown
    from md_to_word.writer import write_docx

    en_preset = (REPO_ROOT / "src" / "md_to_word" / "presets" / "en-nature.txt").read_text(encoding="utf-8")
    template = tmp_path / "zh_tpl.docx"
    build_template(PRESET.read_text(encoding="utf-8"), template)
    docx = write_docx(read_markdown("# 1 Introduction\n\nBody.\n"), template, tmp_path / "o.docx")
    req = tmp_path / "en-nature.txt"
    req.write_text(en_preset, encoding="utf-8")
    return audit_docx_against_spec, docx, req


def test_audit_items_follow_the_language(mismatched_audit_pair) -> None:
    audit_docx_against_spec, docx, req = mismatched_audit_pair

    matched_en, problems_en = audit_docx_against_spec(docx, req, "en")
    matched_zh, problems_zh = audit_docx_against_spec(docx, req, "zh")
    assert not matched_en and not matched_zh, "这份「产物 vs 要求」本来就对不上"
    assert problems_en and problems_zh
    # 判据与语言无关：同一份对不上的东西，两种语言报出同样的条数
    assert len(problems_en) == len(problems_zh)

    english = "\n".join(f"[{cat}] {msg}" for cat, msg in problems_en)
    chinese = "\n".join(f"[{cat}] {msg}" for cat, msg in problems_zh)
    assert "expected" in english and "but the output" in english, english
    assert "要求" in chinese and "产物" in chinese, chinese
    # 英文那栏一个中文都不能有（字体名之类的数据除外——这份要求文件里全是西文）
    assert not CJK_RE.search(english), [x for x in problems_en if CJK_RE.search(str(x))]


def test_audit_items_are_printed_in_the_requested_language(tmp_path: Path) -> None:
    """对账明细跟随 `--lang`：英文口径下不能夹中文。"""
    from md_to_word.audit.inspector import audit_docx_against_spec
    from md_to_word.pipeline import ExportOptions, run_export_pipeline

    manuscript = tmp_path / "paper.md"
    manuscript.write_text("---\n---\n\n# 1 Introduction\n\nBody.\n", encoding="utf-8")
    # 版式与消息语言分开指定：英文正文 + 中文预设，才能拿英文要求文件对出差异
    result = run_export_pipeline(
        ExportOptions(
            input_path=manuscript,
            output_path=tmp_path / "o.docx",
            preset="zh-academic",
            lang="zh",
        )
    )
    assert result.returncode == 0, result.errors

    # 产物按中文预设生成，改用英文要求文件对账，必然逐条不符
    matched, problems = audit_docx_against_spec(
        tmp_path / "o.docx", REPO_ROOT / "src" / "md_to_word" / "presets" / "en-nature.txt", "en"
    )
    assert not matched
    joined = "\n".join(f"[{cat}] {msg}" for cat, msg in problems)
    assert "but the output" in joined, joined
    assert not CJK_RE.search(joined), joined


# ── 只出年份的引文（`-@`）────────────────────────────────────────────────
# `[-@key]` 已实现：作者-年制只出年份，数字制与普通引用相同。预检不再拦它；
# 判据从「方括号组里任意一条带 `-`」变成读取器自己带上的 suppress 标记。

YEAR_ONLY_BIB = """
@article{a, author={Adams, Bo}, title={A}, year={2019}}
@article{b, author={Wang, Ming}, title={B}, year={2020}}
@article{c, author={Cole, Di}, title={C}, year={2021}}
"""


@pytest.mark.parametrize("citation", ["[-@a]", "[@a; -@b]", "[see -@a]", "[@a;@b;-@c]"])
def test_year_only_citation_is_accepted_in_any_group(
    tmp_path: Path, citation: str
) -> None:
    (tmp_path / "refs.bib").write_text(YEAR_ONLY_BIB, encoding="utf-8")
    manuscript = tmp_path / "manuscript.md"
    manuscript.write_text(
        f"---\nbibliography: refs.bib\n---\n\n# 一 引言\n\n正文{citation} 结束。\n\n"
        "%% 参考文献标题 参考文献\n",
        encoding="utf-8",
    )
    report = validate_manuscript(manuscript)
    assert report.valid, report.errors


# ── 代码块里演示语法是正当写法 ─────────────────────────────────────────
# 这几条判据原本直接扫原文，于是一篇「讲 Markdown 怎么写」的稿子会被自己的示例判死：
# 行内代码里的图片语法去查磁盘、围栏里重复的公式标签算重复。同一个文件里另有九处判据
# 早就走 mask_code_fences——判据必须是同一套。


@pytest.mark.parametrize(
    ("body", "why"),
    [
        ("正文里写 `![图](figures/不存在.png)` 应当原样印出。", "行内代码里的图片语法"),
        ("正文里写 `![图 1](x.png)` 的题注写法。", "行内代码里的题注语法"),
        ("正文里写 `[[wiki]]` 的写法。", "行内代码里的 WikiLink"),
        ("正文里写 `\\newpage` 的写法。", "行内代码里的 LaTeX 分页"),
        ("正文里写 `\\tag{1}` 的编号写法。", "行内代码里的 \\tag 示例"),
        ("```markdown\n$$a=b$$ {#eq-dup}\n$$c=d$$ {#eq-dup}\n```", "围栏里重复的公式标签"),
        ("```latex\n%% 这是 LaTeX 注释\n```", "围栏里没有空格的百分号"),
        ("```text\n| 参数 | 含义\n| a | b\n```", "围栏里没写行尾竖线的表格行"),
        ("```markdown\n参见 [^1] 的写法\n```", "围栏里没有定义的脚注"),
    ],
)
def test_syntax_demos_inside_code_do_not_block(
    tmp_path: Path, body: str, why: str
) -> None:
    manuscript = tmp_path / "manuscript.md"
    manuscript.write_text(f"---\n---\n\n# 一 引言\n\n{body}\n", encoding="utf-8")
    report = validate_manuscript(manuscript)
    assert report.valid, f"{why}被当成真内容拦下了：{report.errors}"


def test_any_whitespace_after_the_marker_is_accepted(tmp_path: Path) -> None:
    """`%%` 后的空白不挑种类：全角空格、制表符与半角空格走同一套解析。

    中文输入法打全角空格是常态，这里没有歧义；专门报一种「你以为你打了空格」的错，
    只会让人对着一个空格发懵。真正的写法错误（一个空白都没有）仍然拦。
    """
    from md_to_word.preprocessor.blocks import split_style_line

    assert split_style_line("%%　文档标题 标题") == ("文档标题", "标题")
    assert split_style_line("%%\t文档标题 标题") == ("文档标题", "标题")
    assert split_style_line("%%   文档标题 标题") == ("文档标题", "标题")

    manuscript = tmp_path / "manuscript.md"
    manuscript.write_text("%%　文档标题 标题\n\n正文。\n", encoding="utf-8")
    report = validate_manuscript(manuscript, spec_path=PRESET)
    assert report.valid, report.errors

    manuscript.write_text("%%文档标题 标题\n\n正文。\n", encoding="utf-8")
    report = validate_manuscript(manuscript, spec_path=PRESET)
    codes = [d.code for d in report.diagnostics]
    assert "gate.style_line.no_space" in codes, report.errors


def test_indented_style_line_without_space_is_still_blocked(tmp_path: Path) -> None:
    """读取器接受行首缩进，预检也必须先去掉缩进再判断；
    只看第 0 列时，`  %%文档标题` 会带着两个百分号原样印进正文。"""
    manuscript = tmp_path / "manuscript.md"
    manuscript.write_text("  %%文档标题 标题\n\n正文。\n", encoding="utf-8")
    report = validate_manuscript(manuscript, spec_path=PRESET)
    codes = [d.code for d in report.diagnostics]
    assert "gate.style_line.no_space" in codes, report.errors


def test_a_real_missing_image_is_still_blocked(tmp_path: Path) -> None:
    """遮罩不能把真问题一起遮掉。"""
    manuscript = tmp_path / "manuscript.md"
    manuscript.write_text(
        "---\n---\n\n# 一 引言\n\n![真图](figures/不存在.png)\n", encoding="utf-8"
    )
    report = validate_manuscript(manuscript)
    assert not report.valid
    assert any("图片文件不存在" in error for error in report.errors), report.errors


def test_missing_format_fields_point_at_their_line(tmp_path: Path, caplog) -> None:
    """README 承诺「格式没写全…精准指示行号」。

    「不认识属性词」那条早就报行号；缺字段却只报样式名，用户还得自己在一份几十行的
    文件里找那一行。两条判据面对的是同一份文件，位置就得一样。
    """
    import logging

    from md_to_word.template.generator import generate_template

    requirements = tmp_path / "format.txt"
    requirements.write_text(
        "# schema: 1\n文档标题：黑体 二号 加粗 居中\n\n正文：宋体 小四\n",
        encoding="utf-8",
    )
    with caplog.at_level(logging.INFO), pytest.raises(Exception):
        generate_template(requirements.read_text(encoding="utf-8"), tmp_path / "t.docx")
    assert "第 4 行 正文" in caplog.text, caplog.text


def test_math_content_is_not_mistaken_for_a_table_and_colon_is_punctuation(
    tmp_path: Path,
) -> None:
    """`cases` 里的 `|x|` 不是表格行；`@eq-f：` 的冒号是标点，不是标签的一部分。"""
    manuscript = tmp_path / "math.md"
    manuscript.write_text(
        "# 一\n\n$$\nf(x)=\\begin{cases}\n|x|, & x \\ge 0 \\\\\n0, & x < 0\n"
        "\\end{cases}\n$$ {#eq-f}\n\n见 @eq-f：\n",
        encoding="utf-8",
    )
    report = validate_manuscript(manuscript, spec_path=PRESET)
    assert report.valid, report.errors


def test_a_too_narrow_table_column_is_reported(tmp_path: Path) -> None:
    """九列表里 0.5cm 的列会把表头竖排；只提醒，不悄悄改作者声明的比例。"""
    manuscript = tmp_path / "wide.md"
    manuscript.write_text(
        "# 一\n\n| 甲 | 乙 | 丙 | 丁 | 戊 | 己 | 庚 | 辛 | 壬 |\n"
        "|:-|:--|:--------------|:--|:--|--:|--:|--:|:--|\n"
        "| 1 | 2 | 3 | 4 | 5 | 12 | 1.5 | 2 | x |\n",
        encoding="utf-8",
    )
    report = validate_manuscript(manuscript, spec_path=PRESET)
    assert report.valid
    assert any(d.code == "gate.table.column_narrow" for d in report.diagnostics)


# ══════════════════════════════════════════════════════════════════════
# 14d：文献插点与引文都只认正文
#
# 引文判据必须与流水线读模型同源：YAML 注释、display math、图片 alt 里的 `@`
# 不是引文。另写一套整份原文的正则会把这些当成引文，把本来能成功的稿子拦下。
# 插点同理：YAML block scalar 与围栏里的 `%% 参考文献标题` 不是样式行。
# ══════════════════════════════════════════════════════════════════════

def _bib_report(tmp_path: Path, body: str, yaml_extra: str = ""):
    (tmp_path / "refs.bib").write_text(
        "@article{alice, author={Alice, A.}, title={T}, year={2020}, journal={J}}\n"
        "@article{alpha, author={Alpha, A.}, title={T}, year={2021}, journal={J}}\n"
        "@article{smith2024, author={Smith, J.}, title={T}, year={2024}, journal={J}}\n",
        encoding="utf-8",
    )
    manuscript = tmp_path / "m.md"
    manuscript.write_text(
        f"---\nbibliography: refs.bib\ncsl: apa.csl\n{yaml_extra}---\n\n{body}",
        encoding="utf-8",
    )
    return validate_manuscript(manuscript)


def test_citation_lookalikes_outside_prose_are_not_citations(tmp_path: Path) -> None:
    """YAML 注释、display math、图片 alt 里的 `@` 都不是引文。"""
    report = _bib_report(
        tmp_path,
        "# 一 引言\n\n$$\\text{联系 @alice}$$\n\n![见 @alpha 的模型](p.png)\n",
        yaml_extra="# 备注：参考 @alice\n",
    )
    assert "gate.bib.title_missing" not in {d.code for d in report.diagnostics}, report.errors


def test_a_real_citation_still_needs_a_reference_title(tmp_path: Path) -> None:
    report = _bib_report(tmp_path, "# 一 引言\n\n见 [@alice]。\n")
    assert "gate.bib.title_missing" in {d.code for d in report.diagnostics}, report.errors


def test_fenced_reference_title_is_not_an_insertion_point(tmp_path: Path) -> None:
    """围栏里的 `%% 参考文献标题` 是语法示例，不能算真插点。"""
    report = _bib_report(
        tmp_path,
        "# 一 引言\n\n见 [@alice]。\n\n```markdown\n%% 参考文献标题 参考文献\n```\n",
    )
    assert "gate.bib.title_missing" in {d.code for d in report.diagnostics}, report.errors


def test_yaml_block_scalar_reference_title_is_not_an_insertion_point(tmp_path: Path) -> None:
    """YAML block scalar 里的 `%% 参考文献标题` 不是正文样式行。"""
    report = _bib_report(
        tmp_path,
        "# 一 引言\n\n见 [@alice]。\n",
        yaml_extra="abstract: |\n  %% 参考文献标题 参考文献\n",
    )
    assert "gate.bib.title_missing" in {d.code for d in report.diagnostics}, report.errors


def test_a_handwritten_reference_list_is_flagged(tmp_path: Path) -> None:
    """手写文献列表不排版，但必须在预检里说一声，不能静默按正文样式排出去。"""
    manuscript = tmp_path / "manuscript.md"
    manuscript.write_text(
        "# 一 引言\n\n正文。\n\n%% 参考文献标题 参考文献\n\n[1] 张三. 论文. 2020.\n[2] 李四. 另一篇. 2021.\n",
        encoding="utf-8",
    )
    report = validate_manuscript(manuscript)

    assert report.valid  # 是提醒，不阻断
    assert any(d.code == "gate.bib.handwritten" for d in report.diagnostics), report.diagnostics


@pytest.mark.parametrize("structure", ["  ## 二级标题\n\n正文。", "  > 引用正文"])
def test_indented_structure_cannot_bypass_required_style_gate(
    tmp_path: Path, structure: str,
) -> None:
    """门禁与读取器使用同一套前导空白规则，缩进不能绕过缺样式阻断。"""
    fmt = tmp_path / "format.txt"
    fmt.write_text(
        _requirements_without("二级标题：", "引用块："), encoding="utf-8"
    )
    manuscript = tmp_path / "paper.md"
    manuscript.write_text(f"# 一\n\n{structure}\n", encoding="utf-8")

    report = validate_manuscript(manuscript, spec_path=fmt)

    missing = [d for d in report.diagnostics if d.code == "gate.style.missing"]
    assert missing and missing[0].line == 3, report.diagnostics


def test_long_code_span_examples_do_not_trigger_style_or_image_gates(tmp_path: Path) -> None:
    fmt = tmp_path / "format.txt"
    fmt.write_text(
        _requirements_without("图片题注：", "图："), encoding="utf-8"
    )
    manuscript = tmp_path / "paper.md"
    manuscript.write_text(
        "# 一\n\n写法是 ``![图](not-a-real-file.png) [@not-a-citation]``。\n",
        encoding="utf-8",
    )

    report = validate_manuscript(manuscript, spec_path=fmt)

    codes = {d.code for d in report.diagnostics}
    assert "gate.style.missing" not in codes, report.diagnostics
    assert "gate.image.missing" not in codes, report.diagnostics
