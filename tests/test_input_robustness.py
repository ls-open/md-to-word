"""输入鲁棒性：编码、消息语言、只校验、门禁失败不留产物。

这些不是新功能，而是「看起来能跑、实际出错方式很难查」的几处边界。每一条都对应
一个曾经会抛 traceback、误判语言或覆盖上一版成品的具体路径。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from md_to_word.cli import build_parser, contract_cheatsheet, main
from md_to_word.i18n import t
from md_to_word.pipeline import ExportOptions, run_export_pipeline
from md_to_word.utils.textio import TextDecodeError, decode_text


def _manuscript(tmp_path: Path, text: str, name: str = "m.md") -> Path:
    path = tmp_path / name
    path.write_bytes(text.encode("utf-8"))
    return path


def test_textio_accepts_utf8_bom_and_crlf() -> None:
    assert decode_text(b"\xef\xbb\xbf# Title", "x")[1] == "utf-8-sig"
    assert decode_text("# Title".encode("utf-8"), "x") == ("# Title", "utf-8")
    assert decode_text(b"a\r\nb\rc", "x")[0] == "a\nb\nc"


@pytest.mark.parametrize(("encoding", "text"), [
    ("gb18030", "中文正文"),
    ("gb18030", "引言"),
    ("gbk", "测试报告"),
    ("big5", "繁體中文測試"),
    ("big5", "緒論"),
    ("big5hkscs", "香港嘅測試稿件"),
    ("cp932", "テスト"),
    ("euc-jp", "これはテスト用の原稿です。"),
    ("utf-16", "# Title"),
])
def test_textio_rejects_non_utf8(encoding: str, text: str) -> None:
    """md 本身是纯文本，不记录编码；非 UTF-8 必须明确拒绝，不能猜成可能错误的文字。"""
    with pytest.raises(TextDecodeError, match="not valid UTF-8"):
        decode_text(text.encode(encoding), "x")


def test_textio_rejects_binary() -> None:
    with pytest.raises(TextDecodeError, match="not valid UTF-8"):
        decode_text(b"\x00\x00\x00\x00", "x")


def test_gbk_format_is_rejected_with_a_utf8_message(tmp_path: Path) -> None:
    manuscript = _manuscript(tmp_path, "# 引言\n\n中文正文。\n")
    preset = Path(__file__).resolve().parents[1] / "src/md_to_word/presets/zh-academic.txt"
    fmt = tmp_path / "format.txt"
    fmt.write_bytes(preset.read_text(encoding="utf-8").encode("gbk"))

    result = run_export_pipeline(
        ExportOptions(input_path=manuscript, output_path=tmp_path / "o.docx")
    )

    assert not result.ok
    assert any("UTF-8" in error for error in result.errors), result.errors
    assert any(d.code == "textio.unreadable" for d in result.diagnostics)
    assert not (tmp_path / "o.docx").exists()


def test_utf16_english_manuscript_is_rejected_in_english(tmp_path: Path) -> None:
    manuscript = tmp_path / "paper.md"
    manuscript.write_bytes("# Introduction\n\nEnglish body.\n".encode("utf-16"))

    result = run_export_pipeline(
        ExportOptions(
            input_path=manuscript,
            output_path=tmp_path / "o.docx",
            preset="en-nature",
            lang="en",
        )
    )

    assert not result.ok
    assert any("UTF-8" in error for error in result.errors), result.errors
    assert any(d.code == "textio.unreadable" for d in result.diagnostics)


def test_message_language_does_not_choose_the_default_preset(tmp_path: Path) -> None:
    """`--lang en` 只换报错语言：中文稿仍应选 zh-academic。"""
    manuscript = _manuscript(tmp_path, "# 引言\n\n这是一段中文正文。\n")

    result = run_export_pipeline(
        ExportOptions(
            input_path=manuscript,
            output_path=tmp_path / "o.docx",
            lang="en",
        )
    )

    assert result.ok, result.errors
    assert result.lang == "en"
    assert any("zh-academic" in message for message in result.messages), result.messages
    assert not any("en-nature" in message for message in result.messages), result.messages


def test_language_detection_ignores_code_urls_and_math() -> None:
    """中文技术稿里夹大段英文代码，默认预设仍应是中文。"""
    from md_to_word.i18n import resolve_lang

    code = "```python\n" + "print('hello world')\n" * 80 + "```"
    inline = " ".join("`english_code`" for _ in range(40))
    text = (
        "# 引言\n\n本方法讨论确定性排版，正文是中文。\n\n"
        f"{inline}\n\n{code}\n\n详见 https://example.com/english/only 与 $E=mc^2$。\n"
    )
    assert resolve_lang(text) == "zh"


def test_contract_points_every_language_to_the_single_manual() -> None:
    for lang in ("zh", "en"):
        output = contract_cheatsheet(lang)
        assert "manual.md" in output
        assert "guide.md" not in output and "manual_en.md" not in output


def test_contract_section_marker_examples_match_builtin_roles() -> None:
    """英文默认预设没有 body 角色；速查不能给出抄用即报错的命名节示例。"""
    en = contract_cheatsheet("en")
    zh = contract_cheatsheet("zh")
    assert "{{< section body >}}" not in en
    assert "{{< section name >}}" in en and "declared in the format file" in en
    assert "节名须在格式文件中声明" in zh


def test_contract_includes_a_copyable_merged_table_example_in_each_language() -> None:
    zh = contract_cheatsheet("zh")
    en = contract_cheatsheet("en")
    assert '<th rowspan="2">指标</th><th colspan="2">结果</th>' in zh
    assert '<th rowspan="2">Metric</th><th colspan="2">Result</th>' in en


def test_legacy_r_flag_is_gone() -> None:
    with pytest.raises(SystemExit) as exc:
        build_parser().parse_args(["m.md", "-r", "format.txt"])
    assert exc.value.code == 2  # argparse 用法错误（未知参数），不是静默兼容


def test_validate_only_writes_no_docx(tmp_path: Path, capsys) -> None:
    manuscript = _manuscript(tmp_path, "# 引言\n\n正文。\n")
    out = tmp_path / "m.docx"

    code = main([str(manuscript), "--preset", "zh-academic", "--validate-only", "--json"])
    payload = json.loads(capsys.readouterr().out)

    assert code == payload["returncode"] == 0
    assert payload["output"] is None
    assert payload["warnings"] == []
    assert not out.exists()


@pytest.mark.parametrize("extra", [["-o", "out.docx"], ["--pdf"]])
def test_validate_only_rejects_output_and_pdf_switches(
    tmp_path: Path, capsys, extra: list[str],
) -> None:
    """验证不写文件也不渲染 PDF：无意义的开关必须报用法错误，不能静默忽略。"""
    manuscript = _manuscript(tmp_path, "# 引言\n\n正文。\n")

    code = main([
        str(manuscript), "--preset", "zh-academic", "--validate-only", "--json", *extra,
    ])
    captured = capsys.readouterr()

    assert code == 2
    assert captured.out == ""
    assert "--validate-only" in captured.err
    assert not (tmp_path / "out.docx").exists()


@pytest.mark.parametrize("content", [
    "# schema: 1\n",
    "# schema: 1\n# 只有注释，没有一条样式\n",
])
def test_validate_only_rejects_a_format_without_styles(
    tmp_path: Path, capsys, content: str
) -> None:
    """预检不能对“生成不出模板”的格式说没问题。

    空格式与只有注释的格式能过词表检查（稿件没用到样式），但导出时要生成样式模板，
    这一步必然失败。旧行为是 `--validate-only` 返回 0、真正导出返回 1——对用户是
    一个错误的安全信号。
    """
    manuscript = _manuscript(tmp_path, "# 引言\n\n正文。\n")
    fmt = tmp_path / "format.txt"
    fmt.write_text(content, encoding="utf-8")
    out = tmp_path / "o.docx"

    code = main([
        str(manuscript), "-f", str(fmt), "--validate-only", "--json",
    ])
    payload = json.loads(capsys.readouterr().out)

    assert code == payload["returncode"] == 1
    assert any("样式" in error for error in payload["errors"]), payload
    assert not out.exists()


def test_missing_default_preset_is_an_error_not_an_empty_success(
    tmp_path: Path, monkeypatch
) -> None:
    """包内预设缺失（安装损坏）必须报错，而不是 returncode=0 却没有产物。"""
    import md_to_word.pipeline as pipeline

    manuscript = _manuscript(tmp_path, "# 引言\n\n正文。\n")
    out = tmp_path / "o.docx"
    monkeypatch.setattr(pipeline, "resolve_preset_path", lambda _name: None)

    result = pipeline.run_export_pipeline(
        ExportOptions(input_path=manuscript, output_path=out)
    )

    assert result.returncode == 1
    assert result.output_docx is None
    assert any("zh-academic" in error for error in result.errors), result.errors
    assert not out.exists()


def test_validate_only_reports_blocking_errors(tmp_path: Path, capsys) -> None:
    manuscript = _manuscript(
        tmp_path,
        "---\ntitle: Positionless title\n---\n\n# 引言\n\n正文。\n",
    )

    code = main([str(manuscript), "--preset", "zh-academic", "--validate-only", "--json"])
    payload = json.loads(capsys.readouterr().out)

    assert code == payload["returncode"] == 1
    assert payload["ok"] is False
    assert payload["errors"]
    assert not (tmp_path / "m.docx").exists()


def test_json_separates_warnings_from_messages(tmp_path: Path, capsys) -> None:
    manuscript = _manuscript(tmp_path, "# 一级\n\n### 三级\n\n正文。\n")

    code = main([
        str(manuscript), "--preset", "zh-academic", "--json",
        "-o", str(tmp_path / "o.docx"),
    ])
    payload = json.loads(capsys.readouterr().out)

    assert code == 0
    assert payload["warnings"], payload
    assert all(warning in payload["messages"] for warning in payload["warnings"])


def test_failed_gate_keeps_the_previous_output(tmp_path: Path, monkeypatch) -> None:
    """门禁失败时目标位置必须还是上一版成品，不能留一份半成品或坏文件。"""
    import md_to_word.pipeline as pipeline

    manuscript = _manuscript(tmp_path, "# 引言\n\n正文。\n")
    out = tmp_path / "o.docx"
    out.write_bytes(b"previous-good-build")

    monkeypatch.setattr(
        pipeline, "_postflight_failure",
        lambda *_args, **_kwargs: ("pipeline.numeric_failed", "simulated gate failure"),
    )
    result = pipeline.run_export_pipeline(
        ExportOptions(input_path=manuscript, output_path=out, preset="zh-academic")
    )

    assert result.returncode == 1
    assert out.read_bytes() == b"previous-good-build"
    assert not list(tmp_path.glob(".o.*.docx")), "临时候选产物没清理干净"


def test_output_cannot_overwrite_the_manuscript(tmp_path: Path, capsys) -> None:
    manuscript = _manuscript(tmp_path, "# 引言\n\n正文。\n")
    before = manuscript.read_bytes()

    code = main([str(manuscript), "-o", str(manuscript), "--preset", "zh-academic"])

    assert code == 1
    assert manuscript.read_bytes() == before
    assert "稿件本身" in capsys.readouterr().err


def test_unclosed_code_fence_is_blocked(tmp_path: Path) -> None:
    from md_to_word.validator.check import validate_manuscript

    manuscript = _manuscript(tmp_path, "# 一\n\n```\ncode\n\n# 二\n")
    report = validate_manuscript(manuscript, lang="zh")
    assert not report.valid
    assert any("没有收尾" in error for error in report.errors), report.errors

    result = run_export_pipeline(
        ExportOptions(
            input_path=manuscript,
            output_path=tmp_path / "o.docx",
            preset="zh-academic",
            check_md=False,
        )
    )
    assert result.returncode == 1
    assert any("没有收尾" in error for error in result.errors), result.errors


def test_style_line_without_declaration_is_blocked(tmp_path: Path) -> None:
    from md_to_word.validator.check import validate_manuscript

    preset = Path(__file__).resolve().parents[1] / "src/md_to_word/presets/zh-academic.txt"
    fmt = tmp_path / "format.txt"
    fmt.write_text(
        "\n".join(
            line for line in preset.read_text(encoding="utf-8").splitlines()
            if not line.startswith("摘要：")
        ),
        encoding="utf-8",
    )
    manuscript = _manuscript(tmp_path, "%% 摘要 本文提出一种方法。\n")

    report = validate_manuscript(manuscript, spec_path=fmt, lang="zh")

    assert not report.valid
    assert any("摘要" in error and "回退" in error for error in report.errors), report.errors


def test_bad_image_is_a_gate_error_not_a_traceback(tmp_path: Path) -> None:
    from md_to_word.validator.check import validate_manuscript

    (tmp_path / "fig.png").write_text("not an image", encoding="utf-8")
    manuscript = _manuscript(tmp_path, "# 一\n\n![](fig.png)\n")

    report = validate_manuscript(manuscript, lang="zh")
    assert not report.valid
    assert any("无法解码" in error for error in report.errors), report.errors

    result = run_export_pipeline(
        ExportOptions(
            input_path=manuscript,
            output_path=tmp_path / "o.docx",
            preset="zh-academic",
        )
    )
    assert result.returncode == 1
    assert any("无法解码" in error for error in result.errors), result.errors


def test_no_check_still_reports_a_bad_format_file(tmp_path: Path) -> None:
    manuscript = _manuscript(tmp_path, "# 引言\n\n正文。\n")
    fmt = tmp_path / "bad.txt"
    fmt.write_text("# schema: 1\n正文：宋体 小四 火星词\n", encoding="utf-8")

    result = run_export_pipeline(
        ExportOptions(
            input_path=manuscript,
            output_path=tmp_path / "o.docx",
            format_path=fmt,
            check_md=False,
        )
    )

    assert result.returncode == 1
    assert any("火星词" in error for error in result.errors), result.errors
    assert not any("内部错误" in error for error in result.errors), result.errors
    assert not (tmp_path / "o.docx").exists()


def test_html_comments_are_ignored_by_preflight(tmp_path: Path) -> None:
    from md_to_word.validator.check import validate_manuscript

    manuscript = _manuscript(
        tmp_path,
        "# 一\n\n<!-- ![](missing.png) [@nope] [^1] %% 乱写的样式 说明 -->\n\n正文。\n",
    )

    report = validate_manuscript(manuscript, lang="zh")

    assert report.valid, report.errors


def test_validate_only_checks_the_base_template(tmp_path: Path, capsys) -> None:
    manuscript = _manuscript(tmp_path, "# 引言\n\n正文。\n")

    code = main([
        str(manuscript), "--preset", "zh-academic", "--validate-only",
        "--base-template", str(tmp_path / "missing.docx"),
        "--keep-until", "版权使用授权书",
    ])
    assert code == 1
    assert "底模" in capsys.readouterr().err


def test_keep_pages_is_no_longer_an_option(capsys) -> None:
    """`--keep-pages` 已删除：页不是文档的单位，按节/按内容切才可复现。"""
    with pytest.raises(SystemExit) as exc:
        main(["--keep-pages", "1"])

    assert exc.value.code == 2
    assert "unrecognized arguments" in capsys.readouterr().err


def test_encoding_error_message_is_bilingual() -> None:
    zh = t("textio.unreadable", "zh", label="稿件", path="m.md")
    en = t("textio.unreadable", "en", label="manuscript", path="m.md")
    assert "UTF-8" in zh and "UTF-8" in en


def test_unclosed_display_math_is_blocked_even_without_precheck(tmp_path: Path) -> None:
    """底层调用关闭预检时，未闭合的 $$ 不能把后面的正文吞进公式。"""
    manuscript = _manuscript(tmp_path, "# 一\n\n$$\nx=1\n\n# 二\n\n正文。\n")
    result = run_export_pipeline(
        ExportOptions(
            input_path=manuscript,
            output_path=tmp_path / "o.docx",
            preset="zh-academic",
            check_md=False,
        )
    )
    assert result.returncode == 1
    assert any("公式" in error and "没有收尾" in error for error in result.errors), result.errors
    assert not (tmp_path / "o.docx").exists()


def test_html_comments_do_not_shift_line_numbers(tmp_path: Path) -> None:
    """注释块占几行就空几行：清理后的行号必须与稿件一致。

    预检读原文、读取器读清理后的文本。两边基准不同时，同一个错误会报出两个行号，
    而用户只能按其中一个去改稿。
    """
    from md_to_word.preprocessor.cleaner import strip_html_comments

    text = "第1行\n<!-- 甲\n乙\n丙\n-->\n第6行\n"
    assert strip_html_comments(text).count("\n") == text.count("\n")

    manuscript = _manuscript(
        tmp_path, "# 标题\n\n<!-- 甲\n乙\n丙\n-->\n\n```python\nprint(1)\n"
    )
    result = run_export_pipeline(
        ExportOptions(
            input_path=manuscript,
            output_path=tmp_path / "o.docx",
            preset="zh-academic",
            check_md=False,
        )
    )
    assert result.returncode == 1
    # 围栏在第 8 行；错误必须指向它，而且说的是代码块，不是公式
    assert any("第 8 行" in e and "代码块" in e for e in result.errors), result.errors
    assert not any("公式" in e for e in result.errors), result.errors
    assert not (tmp_path / "o.docx").exists()


def test_mixed_fence_markers_do_not_close_early() -> None:
    """异标记不关围栏：~~~ 开、``` 行是代码内容，三层结论一致（2026 统一判据）。"""
    from md_to_word.model.reader import read_markdown
    from md_to_word.preprocessor.blocks import style_line_names
    from md_to_word.utils.masking import mask_code_fences, unclosed_code_fence_line

    md = "~~~\ncode\n```\n%% 乱写样式 测试\n~~~\n正文。\n"
    assert unclosed_code_fence_line(md) is None
    assert "%% 乱写样式" not in mask_code_fences(md)
    assert style_line_names(md) == []
    doc = read_markdown(md)
    assert any(getattr(b, "value", "").find("%% 乱写样式") >= 0 for b in doc.blocks)


def test_quote_tilde_fence_is_not_a_style_line() -> None:
    """引用块内的 ~~~ 围栏与 ``` 同等：围栏内的 %% 行是代码，不拦截。"""
    from md_to_word.model.reader import read_markdown

    doc = read_markdown("> ~~~\n> %% 摘要 正文内容\n> ~~~\n")
    assert len(doc.blocks) == 1


def test_cleaner_placeholder_never_collides_with_literal_text() -> None:
    """正文含占位符字面时，代码块还原不能把字面覆写成代码内容（串字）。"""
    from md_to_word.preprocessor.cleaner import strip_html_comments

    text = "前文 __MD2WORD_CODE_BLOCK_0__ 后文\n\n```py\ncode0\n```\n"
    out = strip_html_comments(text)
    assert "前文 __MD2WORD_CODE_BLOCK_0__ 后文" in out, out
    assert "code0" in out


def test_html_comment_inside_a_quoted_fence_is_code(tmp_path: Path) -> None:
    """引用块里的围栏同样是代码：`<!-- … -->` 是内容，不是要删的注释。"""
    from md_to_word.preprocessor.cleaner import strip_html_comments

    text = "> ```\n> <!-- keep -->\n> code line\n> ```\n"
    out = strip_html_comments(text)
    assert "<!-- keep -->" in out, out
    assert "code line" in out, out


def test_html_comment_markers_inside_inline_code_and_math_are_literal() -> None:
    """行内代码与公式里的 `<!-- ... -->` 不能被当成注释删掉。"""
    from md_to_word.model.document import inline_plain_text
    from md_to_word.model.reader import read_markdown
    from md_to_word.preprocessor.cleaner import strip_html_comments
    from md_to_word.utils.masking import mask_html_comments

    text = (
        "说明 `<!-- keep code -->` 与 $<!-- keep math -->$。\n"
        "<!-- drop me -->\n"
        "正文保留。\n"
    )
    for cleaned in (strip_html_comments(text), mask_html_comments(text)):
        assert "`<!-- keep code -->`" in cleaned
        assert "$<!-- keep math -->$" in cleaned
        assert "drop me" not in cleaned
        assert cleaned.count("\n") == text.count("\n")

    doc = read_markdown("说明 `<!-- keep code -->` 正常。\n")
    assert "<!-- keep code -->" in inline_plain_text(
        doc.blocks[0].inlines, include_code=True,
    )


def test_double_backtick_code_hides_citations_and_comments_from_preflight() -> None:
    """多反引号代码段里的 `[@key]` 和 HTML 注释都是字面量，不参与解析。"""
    from md_to_word.model.document import inline_plain_text
    from md_to_word.model.reader import read_markdown
    from md_to_word.preprocessor.cleaner import strip_html_comments
    from md_to_word.utils.skill_utils import cited_keys

    text = "``a ` b [@not-a-citation] <!-- keep --> c``\n"
    assert list(cited_keys(text)) == []
    assert "<!-- keep -->" in strip_html_comments(text)
    doc = read_markdown(text)
    assert inline_plain_text(doc.blocks[0].inlines, include_code=True) == (
        "a ` b [@not-a-citation] <!-- keep --> c"
    )


@pytest.mark.parametrize(
    ("literal", "value"),
    [
        ("`$$a$$`", "$$a$$"),
        ("``a $$b$$ ` c``", "a $$b$$ ` c"),
        ("```a $b$ `` c```", "a $b$ `` c"),
    ],
)
def test_math_delimiters_inside_inline_code_do_not_leak_placeholders(
    literal: str, value: str,
) -> None:
    """行内代码里的公式定界符是字面量，清理后不能残留内部占位符。"""
    from md_to_word.model.document import inline_plain_text
    from md_to_word.model.reader import read_markdown
    from md_to_word.preprocessor.cleaner import strip_html_comments
    from md_to_word.utils.masking import mask_html_comments

    text = f"说明：{literal}。\n"
    assert strip_html_comments(text) == text
    assert mask_html_comments(text) == text
    doc = read_markdown(text)
    assert inline_plain_text(doc.blocks[0].inlines, include_code=True) == f"说明：{value}。"


def test_quoted_fence_contents_are_masked_for_preflight() -> None:
    """围栏判定要把引用前缀算进去：引用块代码里的示例不能参与预检。"""
    from md_to_word.utils.masking import mask_code_fences, unclosed_code_fence_line

    masked = mask_code_fences("> ```\n> [@not-a-citation]\n> ```\n")
    assert "not-a-citation" not in masked, masked
    assert unclosed_code_fence_line("> ```\n> code\n") == 1


def test_a_quote_line_does_not_close_a_plain_fence() -> None:
    """未加引用的代码块里写一行 `> ``` `，它是代码，不是外层围栏的收尾。"""
    from md_to_word.model.reader import read_markdown

    doc = read_markdown("# 一\n\n```\n> ```\nstill code\n```\n")
    code = next(block for block in doc.blocks if getattr(block, "value", None) is not None)
    assert code.value == "> ```\nstill code", code.value


def test_citation_key_inside_a_quoted_fence_is_not_counted(tmp_path: Path) -> None:
    """引用块代码里的 `[@nope]` 是示例，不应报「文献库没有这个 key」。"""
    from md_to_word.validator.check import validate_manuscript

    (tmp_path / "refs.bib").write_text(
        "@article{alpha, author={Alpha, Ann}, title={T}, year={2020}}\n",
        encoding="utf-8",
    )
    path = _manuscript(
        tmp_path,
        "---\nbibliography: refs.bib\n---\n\n# 一\n\n正文 [@alpha]。\n\n"
        "> ```\n> 示例 [@nope]\n> ```\n",
    )
    report = validate_manuscript(
        path, spec_path=Path(__file__).resolve().parents[1]
        / "src/md_to_word/presets/zh-academic.txt"
    )
    assert not any(d.code == "gate.citation.key" for d in report.diagnostics), report.errors


@pytest.mark.parametrize("flag", ["--no-postflight", "--no-audit"])
def test_removed_escape_hatches_are_rejected(flag: str, capsys) -> None:
    """5.0 删除的历史逃生舱：CLI 必须明确拒绝，不能静默兼容。"""
    with pytest.raises(SystemExit) as exc:
        main([flag])

    assert exc.value.code == 2
    assert "unrecognized arguments" in capsys.readouterr().err
