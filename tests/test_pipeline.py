"""Unit and integration tests for md_to_word.pipeline."""

from __future__ import annotations

from pathlib import Path
import shutil

import pytest

from md_to_word.pipeline import ExportOptions, run_export_pipeline, run_validation


def test_pipeline_fails_on_invalid_manuscript(tmp_path: Path):
    bad_md = tmp_path / "bad.md"
    bad_md.write_text("""---
title: Broken
---

## 1. Wrong heading level
![](missing_image.png)
""", encoding="utf-8")

    output = tmp_path / "bad.docx"
    options = ExportOptions(
        input_path=bad_md,
        output_path=output,
        preset="zh-academic",
    )
    result = run_export_pipeline(options)
    assert result.returncode == 1
    # 稿件是英文，门禁也按英文报（`--preset zh-academic` 只决定版式，不决定消息语言）
    assert any("image file not found" in e for e in result.errors)


def _write_bib(directory: Path) -> None:
    (directory / "refs.bib").write_text(
        "@article{smith2024,\n  author={Smith, John},\n  title={A Study},\n"
        "  year={2024},\n  journal={Journal of Tests}\n}\n",
        encoding="utf-8",
    )


def _paragraph_texts(docx_path: Path) -> list[str]:
    from docx import Document

    return [p.text for p in Document(docx_path).paragraphs]


def test_default_csl_is_shared_by_both_writers(tmp_path: Path) -> None:
    """稿件没写 `csl:` 时，两条通道必须用同一个默认样式。

    否则同一份稿子换个后端就换出两种文献表——作者只会觉得"怎么又变了"。
    """
    _write_bib(tmp_path)
    (tmp_path / "m.md").write_text(
        '---\nbibliography: refs.bib\n---\n\n# 一 引言\n\n'
        "中文正文引用一次 [@smith2024] 即可。\n\n"
        "%% 参考文献标题 参考文献\n",
        encoding="utf-8",
    )
    native = tmp_path / "native.docx"
    result = run_export_pipeline(
        ExportOptions(input_path=tmp_path / "m.md", output_path=native, check_md=False)
    )
    assert result.returncode == 0, result.errors
    text = "\n".join(_paragraph_texts(native))
    assert "[1]" in text, "中文稿未写 csl: 时应走 GB/T 数字制"
    assert "Smith, John. (2024)" not in text, "不该走作者-年份制"


def test_default_csl_follows_language(tmp_path: Path) -> None:
    """英文稿不写 `csl:` 走 APA：同一个机制，按字种选样式。"""
    from md_to_word.config import default_csl_path

    assert default_csl_path("这是一份中文稿件。" * 20).name == "chinese-gb7714-2015-numeric.csl"
    assert default_csl_path("This is an English manuscript. " * 20).name == "apa.csl"


def test_export_reminds_to_open_the_result(tmp_path: Path) -> None:
    """门禁全绿不等于版面合格。行高列宽、公式与题注的落版只能目视核对，
    因此每次成功导出都必须附一条核对提醒，使其成为交付流程的一环。

    措辞只给一句整体提醒，不列举该看哪里：逐项列举既啰嗦，又会让「看过了」变成
    「按清单看过、清单外没看」——真要看的是整份版面。"""
    (tmp_path / "m.md").write_text('---\n---\n\n# 一 引言\n\n正文。\n', encoding="utf-8")
    result = run_export_pipeline(
        ExportOptions(input_path=tmp_path / "m.md", output_path=tmp_path / "o.docx", preset="zh-academic")
    )
    assert result.returncode == 0, result.errors
    assert any("版面仍须在 Word 中人工核验" in m for m in result.messages), result.messages


def test_image_paths_are_relative_to_the_manuscript(tmp_path: Path, monkeypatch) -> None:
    """稿里的图片路径相对稿件目录，不相对进程 cwd——否则换个目录调用就全是"图不存在"。"""
    work = tmp_path / "paper"
    (work / "figures").mkdir(parents=True)
    shutil.copy(
        Path(__file__).resolve().parents[1] / "demo/01_chinese_thesis/figures/qa_pipeline.png",
        work / "figures" / "x.png",
    )
    (work / "m.md").write_text(
        '---\n---\n\n![](figures/x.png){width=8cm}\n\n%% 图片题注 图 1 示意图\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)  # 站在别的目录调用
    result = run_export_pipeline(
        ExportOptions(input_path=work / "m.md", output_path=work / "o.docx", preset="zh-academic")
    )
    assert result.returncode == 0, result.errors
    assert "drawing" in __import__("zipfile").ZipFile(work / "o.docx").read("word/document.xml").decode()


def test_bad_format_returns_error_instead_of_exiting(tmp_path: Path) -> None:
    """作为库调用时，写错的格式文件必须返回错误码，不能 sys.exit 掉调用方的进程。"""
    (tmp_path / "m.md").write_text('---\n---\n\n# 一\n\n正文。\n', encoding="utf-8")
    (tmp_path / "req.txt").write_text("# schema: 1\n正文：宋体 小四\n", encoding="utf-8")

    try:
        result = run_export_pipeline(
            ExportOptions(input_path=tmp_path / "m.md", output_path=tmp_path / "o.docx",
                          format_path=tmp_path / "req.txt")
        )
    except SystemExit:  # pragma: no cover - 旧实现会走到这里
        pytest.fail("写错的格式文件不应终止进程，应返回 returncode=1")

    assert result.returncode == 1
    assert any("格式文件" in e for e in result.errors), result.errors
    assert not (tmp_path / "o.docx").exists()


def test_default_preset_follows_the_manuscript_language(tmp_path: Path) -> None:
    """不给 -f 也不给 --preset 时，中文稿走 zh-academic、英文稿走 en-nature。

    英文稿套上中文学位论文的格式（首行缩进两字符 + 宋体 fallback）是错的，而这个错
    看不出来：文档能打开、样式都在，只是每段都被顶了两个字符。
    """
    import re
    import zipfile

    def body_text_style(docx: Path) -> str:
        with zipfile.ZipFile(docx) as archive:
            styles = archive.read("word/styles.xml").decode("utf-8")
        match = re.search(r'<w:style [^>]*w:styleId="BodyText".*?</w:style>', styles, re.S)
        assert match, "模板里没有 Body Text 样式"
        return match.group(0)

    (tmp_path / "en.md").write_text("# 1 Introduction\n\nEnglish body.\n", encoding="utf-8")
    en = run_export_pipeline(
        ExportOptions(input_path=tmp_path / "en.md", output_path=tmp_path / "en.docx")
    )
    assert en.returncode == 0, en.errors
    assert any("en-nature" in m for m in en.messages), en.messages
    assert 'w:firstLineChars="0"' in body_text_style(tmp_path / "en.docx")

    (tmp_path / "zh.md").write_text("# 一 引言\n\n中文正文。\n", encoding="utf-8")
    zh = run_export_pipeline(
        ExportOptions(input_path=tmp_path / "zh.md", output_path=tmp_path / "zh.docx")
    )
    assert zh.returncode == 0, zh.errors
    assert any("zh-academic" in m for m in zh.messages), zh.messages
    assert 'w:firstLineChars="200"' in body_text_style(tmp_path / "zh.docx")


def test_missing_output_directory_is_reported_not_raised(tmp_path: Path) -> None:
    """输出目录不存在时要给一句话，而不是等流水线跑完再抛 FileNotFoundError。

    对着 traceback 的人不会想到自己只是漏建了一个目录。
    """
    manuscript = tmp_path / "m.md"
    manuscript.write_text("# 引言\n\n正文。\n", encoding="utf-8")

    result = run_export_pipeline(
        ExportOptions(
            input_path=manuscript,
            output_path=tmp_path / "no_such_dir" / "out.docx",
            preset="zh-academic",
        )
    )

    assert result.returncode == 1
    assert any("输出目录不存在" in e for e in result.errors), result.errors
def test_template_reader_rejects_non_docx(tmp_path: Path) -> None:
    """把 .md 当成模板传进去时给一句话，而不是 BadZipFile 的 traceback。"""
    from md_to_word.template.extractor import main as extract_main

    not_docx = tmp_path / "notes.md"
    not_docx.write_text("# 引言\n", encoding="utf-8")

    assert extract_main([str(not_docx)]) == 1


def test_library_and_cli_reverse_engineer_identically(tmp_path: Path, capsys) -> None:
    """反推要求文件只有一份实现：库调用与命令行必须给出同一份草稿。

    从前 `main()` 与 `extract_spec_from_docx()` 各写了一遍，改一边另一边就悄悄落后；
    这条把它们钉在同一份输出上。
    """
    import io
    from contextlib import redirect_stdout

    from md_to_word.template import extract_spec_from_docx
    from md_to_word.template.builder import build_template
    from md_to_word.template.extractor import main as extract_main

    source = tmp_path / "seed.docx"
    preset = (Path(__file__).resolve().parents[1]
              / "src" / "md_to_word" / "presets" / "zh-academic.txt").read_text(encoding="utf-8")
    build_template(preset, source)

    from_library = extract_spec_from_docx(source)
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        assert extract_main([str(source)]) == 0
    from_cli = buffer.getvalue()

    assert from_cli == from_library


def test_reverse_engineering_refuses_an_exported_product(tmp_path: Path) -> None:
    """成品带 kind=product：反推器直接拒绝，不给一份读错样式的草稿。"""
    from md_to_word.template.extractor import Ref, main as extract_main

    product = tmp_path / "product.docx"
    assert run_export_pipeline(
        ExportOptions(
            input_path=_write_manuscript(tmp_path),
            output_path=product,
            preset="zh-academic",
        )
    ).returncode == 0

    with pytest.raises(ValueError, match="成品"):
        Ref(product)
    assert extract_main([str(product)]) == 1


def _write_manuscript(tmp_path: Path) -> Path:
    manuscript = tmp_path / "seed.md"
    manuscript.write_text("%% 文档标题 题目\n\n# 一\n\n正文。\n", encoding="utf-8")
    return manuscript


def test_unpicked_txt_files_are_named(tmp_path: Path) -> None:
    """没传 -f 时只认 `format.txt`；旁边的格式草稿不猜，但要在提醒里点名。

    猜「唯一那个 .txt 大概是格式文件」看着贴心，实则是把笔记当格式用——静默用错格式，
    比直接不认它难查得多。不猜，但也不能装作没看见：用户以为它生效了才是真问题。
    """
    (tmp_path / "doc.md").write_text("# 引言\n\n正文。\n", encoding="utf-8")
    (tmp_path / "随手记.txt").write_text(
        "# schema: 1\n正文：宋体 12pt\n坏行：不存在\n", encoding="utf-8",
    )

    result = run_export_pipeline(
        ExportOptions(input_path=tmp_path / "doc.md", output_path=tmp_path / "doc.docx")
    )

    assert result.returncode == 0, result.errors
    assert any("随手记.txt" in msg for msg in result.messages), result.messages
    assert any("格式文件" in msg for msg in result.messages), result.messages


def test_prose_txt_files_do_not_create_repeated_warnings(tmp_path: Path) -> None:
    (tmp_path / "paper.md").write_text("# 引言\n\n正文。\n", encoding="utf-8")
    (tmp_path / "README.txt").write_text("Project notes, not a format spec.\n", encoding="utf-8")

    result = run_export_pipeline(ExportOptions(
        input_path=tmp_path / "paper.md",
        output_path=tmp_path / "paper.docx",
    ))

    assert result.ok, result.errors
    assert not any(d.code == "pipeline.txt_ignored" for d in result.diagnostics)


def test_contract_cheatsheet_needs_no_manuscript(capsys) -> None:
    """只装了包、手上没有技能文档的调用方，要能自己问出稿件怎么写。"""
    from md_to_word.cli import main

    assert main(["--contract"]) == 0
    out = capsys.readouterr().out
    assert "%% 样式名" in out and "文档标题" in out and "@eq-" in out


def test_json_output_is_one_machine_readable_object(tmp_path: Path, capsys) -> None:
    """Agent 与脚本读键，不读措辞：stdout 只有一行 JSON，键名固定。"""
    import json

    from md_to_word.cli import main

    fixture_dir = Path(__file__).resolve().parent / "fixtures"
    for name in ("manuscript.md", "refs.bib"):
        shutil.copy(fixture_dir / name, tmp_path / name)

    code = main([str(tmp_path / "manuscript.md"), "-o", str(tmp_path / "out.docx"), "--json"])
    payload = json.loads(capsys.readouterr().out)

    assert code == payload["returncode"] == 0
    assert payload["ok"] is True
    assert payload["output"].endswith("out.docx")
    assert payload["errors"] == []
    from md_to_word.contract import RESULT_JSON_KEYS

    assert tuple(payload) == RESULT_JSON_KEYS


def test_json_output_reports_a_missing_manuscript(tmp_path: Path, capsys) -> None:
    import json

    from md_to_word.cli import main

    code = main([str(tmp_path / "nope.md"), "--json"])
    payload = json.loads(capsys.readouterr().out)

    assert code == payload["returncode"] == 1
    assert payload["ok"] is False and payload["errors"]
    assert payload["output"] is None


def test_json_output_survives_an_internal_error(tmp_path: Path, capsys, monkeypatch) -> None:
    """没料到的异常也要留下一行 JSON：`--json` 是给程序读的契约，不能被 traceback 吞掉。"""
    import json

    import md_to_word.cli as cli

    def boom(_options):
        raise TypeError("模拟内部异常")

    monkeypatch.setattr(cli, "run_export_pipeline", boom)
    code = cli.main([str(tmp_path / "nope.md"), "--json"])
    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert code == payload["returncode"] == 1
    assert payload["ok"] is False
    assert any("TypeError" in error for error in payload["errors"]), payload["errors"]
    assert payload["diagnostics"], "内部错误也必须有一条结构化诊断"
    assert payload["diagnostics"][0]["code"] == "cli.internal_error"
    assert "Traceback" in captured.err, "traceback 仍要留给维护者，不能静默"


def test_contract_points_to_the_manual_and_guide_option_is_gone(capsys) -> None:
    """包内只有一册手册；旧的分发副本不再以命令入口出现。"""
    from md_to_word.cli import build_parser, main

    assert main(["--contract"]) == 0
    out = capsys.readouterr().out
    assert "manual.md" in out and "guide" not in out.lower()

    with pytest.raises(SystemExit) as exc:
        build_parser("zh").parse_args(["--guide"])
    assert exc.value.code == 2


def test_init_writes_an_exportable_pair(tmp_path: Path, capsys) -> None:
    """第一条命令就要能出成品：init 生成的稿件与格式声明必须直接导出成功。"""
    from md_to_word.cli import main

    assert main(["init", str(tmp_path)]) == 0
    assert (tmp_path / "format.txt").exists() and (tmp_path / "hello.md").exists()

    out = tmp_path / "hello.docx"
    assert main([str(tmp_path / "hello.md"), "-o", str(out)]) == 0
    assert out.exists()
    # 第一次导出不该有任何告警：样例本身必须是范本，不能一上手就「折行段落」。
    assert "⚠️" not in capsys.readouterr().err


def test_init_does_not_overwrite_and_speaks_the_chosen_language(tmp_path: Path, capsys) -> None:
    from md_to_word.cli import main

    assert main(["init", str(tmp_path), "--lang", "en"]) == 0
    assert "Created:" in capsys.readouterr().out
    assert (tmp_path / "hello.md").read_text(encoding="utf-8").startswith("%% Title")

    second = tmp_path / "second"
    assert main(["--lang", "en", "init", str(second)]) == 0
    assert "Created:" in capsys.readouterr().out
    assert (second / "hello.md").read_text(encoding="utf-8").startswith("%% Title")

    invalid = tmp_path / "invalid"
    with pytest.raises(SystemExit) as caught:
        main(["--lang", "fr", "init", str(invalid)])
    assert caught.value.code == 2
    assert not invalid.exists()

    code = main(["init", str(tmp_path)])
    assert code == 1
    assert "未覆盖" in capsys.readouterr().out
    assert main(["init", str(tmp_path), "--force"]) == 0


def test_init_sample_follows_the_preset_not_the_message_language(tmp_path: Path, capsys) -> None:
    """格式词表是英文（Table Caption、Body Text），样例里也必须是英文样式名。"""
    from md_to_word.cli import main

    assert main(["init", str(tmp_path), "--preset", "en-nature"]) == 0
    assert (tmp_path / "hello.md").read_text(encoding="utf-8").startswith("%% Title")
    assert main([str(tmp_path / "hello.md"), "-o", str(tmp_path / "out.docx")]) == 0


def test_init_unknown_preset_is_reported(tmp_path: Path, capsys) -> None:
    from md_to_word.cli import main

    assert main(["init", str(tmp_path), "--preset", "nope"]) == 1
    assert "nope" in capsys.readouterr().out


def test_global_lang_before_info_is_accepted(tmp_path: Path, capsys) -> None:
    import json

    from md_to_word.cli import main

    manuscript = tmp_path / "paper.md"
    manuscript.write_text("# 一\n\n正文。\n", encoding="utf-8")
    output = tmp_path / "paper.docx"
    assert main([str(manuscript), "-o", str(output), "--preset", "zh-academic"]) == 0
    capsys.readouterr()

    assert main(["--lang", "en", "info", str(output), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True


def test_theme_attrs_are_stripped_for_fonts_colors_and_fills() -> None:
    """字体、颜色、底纹三类主题属性都要剥：`w:shd` 同时有 fill 与 themeFill 时以主题色为准。"""
    from md_to_word.utils.skill_utils import strip_theme_attrs_from_xml

    xml = (
        b'<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        b'<w:style w:styleId="a"><w:rPr><w:rFonts w:ascii="Times New Roman" w:asciiTheme="majorHAnsi"/>'
        b'<w:color w:val="000000" w:themeColor="text1" w:themeTint="99"/>'
        b'<w:shd w:fill="FFFFFF" w:themeFill="background1" w:themeFillTint="33"/></w:rPr></w:style>'
        b"</w:styles>"
    )
    cleaned = strip_theme_attrs_from_xml(xml).decode("utf-8")
    for attr in ("asciiTheme", "themeColor", "themeTint", "themeFill", "themeFillTint"):
        assert f"w:{attr}=" not in cleaned, cleaned
    assert 'w:ascii="Times New Roman"' in cleaned and 'w:fill="FFFFFF"' in cleaned


def _two_section_base(path: Path) -> Path:
    import zipfile

    from docx import Document
    from docx.enum.section import WD_SECTION
    from lxml import etree

    doc = Document()
    for i in range(2):
        doc.sections[-1].header.paragraphs[0].text = "某某大学学位论文"
        doc.add_paragraph(f"封面第{i + 1}节")
        if i == 0:
            doc.add_section(WD_SECTION.NEW_PAGE)
    doc.save(path)
    # python-docx 建出来是兼容模式 14；本工具正文是 15，底模要先对齐
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    root = etree.fromstring(parts["word/settings.xml"])
    for el in root.iter(w + "compatSetting"):
        if el.get(w + "name") == "compatibilityMode":
            el.set(w + "val", "15")
    parts["word/settings.xml"] = etree.tostring(
        root, xml_declaration=True, encoding="UTF-8", standalone=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, blob in parts.items():
            z.writestr(name, blob)
    from tests.docx_helpers import set_character_spacing

    return set_character_spacing(path, "compressPunctuation")


def test_the_success_line_does_not_claim_a_page_check_that_never_ran(
    tmp_path: Path, monkeypatch
) -> None:
    """没有 Word 时只能验结构，就不能说「与原件逐页一致」——那行字正是这条路径的信任来源。"""
    import logging

    from md_to_word.visual_qa import word_pdf

    # 直接挂在 logger 上取，别依赖 caplog：别的用例会把日志配置成不向上传播
    lines: list[str] = []
    handler = logging.Handler()
    handler.emit = lambda record: lines.append(record.getMessage())
    sink = logging.getLogger("md2word")
    sink.addHandler(handler)
    monkeypatch.setattr(sink, "level", logging.INFO)

    monkeypatch.setattr(word_pdf, "can_render_word_pdf", lambda: (False, "not-darwin"))
    manuscript = tmp_path / "m.md"
    manuscript.write_text("# 第一章 绪论\n\n正文。\n", encoding="utf-8")

    try:
        result = run_export_pipeline(ExportOptions(
            input_path=manuscript,
            output_path=tmp_path / "o.docx",
            base_template=str(_two_section_base(tmp_path / "base.docx")),
            cover_sections=1,
        ))
    finally:
        sink.removeHandler(handler)

    assert result.returncode == 0, result.errors
    text = " | ".join(lines)
    assert "逐页一致" not in text, f"没排过版却说逐页一致：{text}"
    assert "逐节点一致" in text, text


def test_markup_skip_is_not_reported_as_missing_word(
    tmp_path: Path, monkeypatch,
) -> None:
    """有 Word 但主动跳过版面验真时，不能说成这台机器没有 Word。"""
    import zipfile

    import md_to_word.pipeline as pipeline_mod
    from md_to_word.visual_qa import word_pdf

    keys: list[str] = []
    real_t = pipeline_mod.t

    def record(key, *args, **kwargs):
        keys.append(key)
        return real_t(key, *args, **kwargs)

    monkeypatch.setattr(pipeline_mod, "t", record)
    monkeypatch.setattr(word_pdf, "can_render_word_pdf", lambda: (True, "ok"))

    base = _two_section_base(tmp_path / "base.docx")
    with zipfile.ZipFile(base, "a") as archive:
        archive.writestr("word/comments.xml", "<comments/>")
    manuscript = tmp_path / "m.md"
    manuscript.write_text("# 第一章 绪论\n\n正文。\n", encoding="utf-8")

    result = run_export_pipeline(ExportOptions(
        input_path=manuscript,
        output_path=tmp_path / "o.docx",
        base_template=str(base),
        cover_sections=1,
    ))

    assert result.returncode == 0, result.errors
    assert "pipeline.base_ok_structure_markup" in keys
    assert "pipeline.base_ok_structure" not in keys


def test_the_output_says_which_version_and_format_made_it(tmp_path: Path) -> None:
    """产物要能自证出处：版本、预设和格式哈希进入结构化导出信息。"""
    from md_to_word.export_meta import read_export_info

    (tmp_path / "m.md").write_text("---\n---\n\n# 一\n\n正文。\n", encoding="utf-8")
    out = tmp_path / "o.docx"
    result = run_export_pipeline(ExportOptions(input_path=tmp_path / "m.md", output_path=out,
                                               preset="zh-academic",
                                               exported_at="2026-01-02T03:04:05Z"))
    assert result.returncode == 0, result.errors

    info = read_export_info(out)
    assert info["tool"]["name"] == "md-to-word"
    assert info["exported_at"] == "2026-01-02T03:04:05Z"
    assert info["format"]["id"] == "zh-academic"
    assert len(info["format"]["sha256"]) == 64


def test_a_skipped_pdf_says_why_and_what_to_do(tmp_path: Path, capsys, monkeypatch) -> None:
    """`--pdf` 没做成时不能只说"未执行"。

    用户既不知道缺什么，也不知道换条路行不行。这条盯着两件事：退出码还是 3（docx 是好的），
    以及屏幕上要说清"为什么非 Word 不可"——LibreOffice 之类不展开域，目录会空着。
    """
    from md_to_word.cli import main as cli_main
    import md_to_word.pipeline as pipeline_mod

    monkeypatch.setattr(
        pipeline_mod, "render_pdf_via_word", lambda *a, **k: (False, "not-darwin")
    )

    md = tmp_path / "m.md"
    md.write_text("# 一\n\n正文。\n", encoding="utf-8")
    code = cli_main([str(md), "-o", str(tmp_path / "o.docx"), "--pdf"])
    err = capsys.readouterr().err

    assert code == 3
    assert (tmp_path / "o.docx").is_file()
    assert "Word" in err and "另存" in err, err


def test_cli_has_no_preflight_bypass(tmp_path: Path) -> None:
    """公开 CLI 不再提供绕过整套门禁的 `--no-check`。"""
    from md_to_word.cli import main as cli_main

    md = tmp_path / "m.md"
    md.write_text("# 一\n\n正文。\n", encoding="utf-8")
    with pytest.raises(SystemExit) as caught:
        cli_main([str(md), "--no-check"])
    assert caught.value.code == 2


def test_an_unreadable_base_is_refused_before_sections_are_counted(tmp_path: Path) -> None:
    """底模不是有效的 docx 时，按内容换算节数那一步不能先撞上去。

    以前 `--keep-until` 在体检之前就去读这份文件，BadZipFile 从深处抛出去，
    CLI 兜底成「这是本工具的缺陷，请把 traceback 发给维护者」——用户拿到的是一句我们自己的
    道歉，而不是「你给的文件打不开」。
    """
    manuscript = tmp_path / "m.md"
    manuscript.write_text("# 第一章 绪论\n\n正文。\n", encoding="utf-8")
    base = tmp_path / "base.docx"
    base.write_bytes(b"Forbidden")          # 网盘/邮件里下坏的那种

    for kwargs in ({"keep_until": "版权使用授权书"}, {"cover_sections": 2}):
        result = run_export_pipeline(ExportOptions(
            input_path=manuscript,
            output_path=tmp_path / "o.docx",
            base_template=str(base),
            **kwargs,
        ))

        joined = " ".join(result.errors)
        assert result.returncode != 0
        assert "打不开" in joined, joined
        assert "本工具的缺陷" not in joined, joined
        assert not (tmp_path / "o.docx").exists()


def _invalid_manuscript(path: Path) -> None:
    # 分节标记不接受参数：读取器与预检都会拦，必然导不出东西
    path.write_text("# 一\n\n{{< section 页眉=无 >}}\n\n正文。\n", encoding="utf-8")


def test_a_failed_export_says_the_old_docx_is_stale(tmp_path: Path) -> None:
    """失败时目标位置若还躺着上一次的成品，必须点名说清——它看起来完全正常。"""
    manuscript = tmp_path / "m.md"
    out = tmp_path / "m.docx"
    manuscript.write_text("# 一\n\n正文。\n", encoding="utf-8")
    first = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=out, preset="zh-academic",
    ))
    assert first.ok, first.errors
    old_bytes = out.read_bytes()

    _invalid_manuscript(manuscript)
    again = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=out, preset="zh-academic",
    ))

    assert not again.ok
    assert any(d.code == "pipeline.stale_output" for d in again.diagnostics), again.diagnostics
    assert any(out.name in w and "上一次" in w for w in again.warnings), again.warnings
    assert any(out.name in m for m in again.messages), again.messages
    assert out.read_bytes() == old_bytes, "失败不能动上一次的成品"


def test_a_failed_export_without_an_old_docx_adds_no_stale_notice(tmp_path: Path) -> None:
    manuscript = tmp_path / "m.md"
    _invalid_manuscript(manuscript)

    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=tmp_path / "m.docx", preset="zh-academic",
    ))

    assert not result.ok
    assert not any(d.code == "pipeline.stale_output" for d in result.diagnostics)


def test_traditional_proofing_defaults_to_apa_csl():
    """繁体校对语言无显式 csl 时默认 APA，不再悄悄落简体 GB/T 7714。"""
    from md_to_word.config import default_csl_path_for_lang, lang_from_proofing

    assert lang_from_proofing("zh-TW") == "zh-tw"
    assert lang_from_proofing("zh-HK") == "zh-tw"
    assert lang_from_proofing("zh-MO") == "zh-tw"
    assert lang_from_proofing("zh-CN") == "zh"
    assert default_csl_path_for_lang("zh-tw").name == "apa.csl"
    assert default_csl_path_for_lang("zh").name == "chinese-gb7714-2015-numeric.csl"
    assert default_csl_path_for_lang("en").name == "apa.csl"


def test_message_lang_ignores_option_values_before_the_manuscript(tmp_path, monkeypatch) -> None:
    """`-o out text.md` / `-f format.txt text.md` 的选项值不能被当成稿件路径。"""
    from md_to_word.cli import _message_lang

    (tmp_path / "paper.md").write_text("# Hello\n\nThis is English prose.\n", encoding="utf-8")
    (tmp_path / "format.txt").write_text("正文: 宋体 12pt\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    assert _message_lang(["paper.md"]) == "en"
    assert _message_lang(["-o", "out.docx", "paper.md"]) == "en"
    assert _message_lang(["-f", "format.txt", "paper.md"]) == "en"
    assert _message_lang(["--preset", "en-nature", "paper.md"]) == "en"


@pytest.mark.parametrize("validation_only", [False, True])
def test_one_build_reads_manuscript_and_format_once(
    tmp_path: Path, monkeypatch, validation_only: bool,
) -> None:
    """预检、试导出与正式写出消费同一份内存快照，不重新读可能已被改掉的路径。"""
    import md_to_word.pipeline as pipeline

    preset = Path(__file__).resolve().parents[1] / "src/md_to_word/presets/zh-academic.txt"
    manuscript = tmp_path / "paper.md"
    manuscript.write_text("# 一\n\n正文。\n", encoding="utf-8")
    fmt = tmp_path / "format.txt"
    shutil.copy(preset, fmt)
    output = tmp_path / "paper.docx"

    real_read = pipeline.read_text_file
    calls: dict[Path, int] = {}

    def changing_read(path):
        path = Path(path)
        calls[path] = calls.get(path, 0) + 1
        if calls[path] > 1:
            if path == manuscript:
                return "# 一\n\n### 跳级标题\n", "utf-8"
            return "# schema: 999\n", "utf-8"
        return real_read(path)

    monkeypatch.setattr(pipeline, "read_text_file", changing_read)
    options = ExportOptions(
        input_path=manuscript,
        output_path=output,
        format_path=fmt,
    )
    result = run_validation(options) if validation_only else run_export_pipeline(options)

    assert result.ok, result.errors
    assert calls[manuscript] == 1
    assert calls[fmt] == 1
    assert output.exists() is (not validation_only)


@pytest.mark.parametrize("validation_only", [False, True])
def test_one_build_parses_bibliography_once(
    tmp_path: Path, monkeypatch, validation_only: bool,
) -> None:
    """预检、试导出与引文引擎共享一份已解析文献库，不再重复分词。"""
    import md_to_word.transform.biblio as biblio
    import md_to_word.transform.bibtex as bibtex

    _write_bib(tmp_path)
    manuscript = tmp_path / "paper.md"
    manuscript.write_text(
        "---\nbibliography: refs.bib\n---\n\n# 一\n\n见 [@smith2024]。\n\n"
        "%% 参考文献标题 参考文献\n",
        encoding="utf-8",
    )
    real_load = biblio.load_bibliography
    real_iter = bibtex._iter_entries_located
    calls = 0
    iter_calls = 0

    def counted_load(text, lang="en"):
        nonlocal calls
        calls += 1
        return real_load(text, lang)

    def counted_iter(text):
        nonlocal iter_calls
        iter_calls += 1
        yield from real_iter(text)

    monkeypatch.setattr(biblio, "load_bibliography", counted_load)
    monkeypatch.setattr(bibtex, "_iter_entries_located", counted_iter)
    options = ExportOptions(
        input_path=manuscript,
        output_path=tmp_path / "paper.docx",
        preset="zh-academic",
    )
    result = run_validation(options) if validation_only else run_export_pipeline(options)

    assert result.ok, result.errors
    assert calls == 1
    assert iter_calls == 1, "一次 BibTeX 解析不能为 crossref 提示再遍历整库"


def test_postflight_uses_the_manuscript_snapshot(tmp_path: Path, monkeypatch) -> None:
    """模型写出后外部改稿，不应改变本次防丢检查的基准。"""
    import md_to_word.pipeline as pipeline

    manuscript = tmp_path / "paper.md"
    original = "# 一\n\n原始正文甲乙丙。\n"
    manuscript.write_text(original, encoding="utf-8")
    real_verify = pipeline.verify_integrity
    seen: list[str | None] = []

    def verify_after_external_edit(
        in_p, target, citation_keys=None, *, manuscript_text=None,
    ):
        seen.append(manuscript_text)
        manuscript.write_text("# 一\n\n后来替换为完全不同的内容。\n", encoding="utf-8")
        return real_verify(in_p, target, citation_keys, manuscript_text=manuscript_text)

    monkeypatch.setattr(pipeline, "verify_integrity", verify_after_external_edit)
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript,
        output_path=tmp_path / "paper.docx",
        preset="zh-academic",
    ))

    assert result.ok, result.errors
    assert seen == [original]


def test_audit_uses_the_parsed_format_snapshot(tmp_path: Path, monkeypatch) -> None:
    """模板生成后再改格式文件，不应让本次对账重读新内容或抛出裸异常。"""
    import md_to_word.pipeline as pipeline

    preset = Path(__file__).resolve().parents[1] / "src/md_to_word/presets/zh-academic.txt"
    manuscript = tmp_path / "paper.md"
    manuscript.write_text("# 一\n\n正文。\n", encoding="utf-8")
    fmt = tmp_path / "format.txt"
    shutil.copy(preset, fmt)
    real_audit = pipeline.audit_docx_against_spec
    seen_specs = []

    def audit_after_external_edit(docx_path, fmt_path, lang="zh", *, spec=None):
        seen_specs.append(spec)
        fmt.write_text("# schema: 1\nUnsupported Key: x\n", encoding="utf-8")
        return real_audit(docx_path, fmt_path, lang, spec=spec)

    monkeypatch.setattr(pipeline, "audit_docx_against_spec", audit_after_external_edit)
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript,
        output_path=tmp_path / "paper.docx",
        format_path=fmt,
    ))

    assert result.ok, result.errors
    assert len(seen_specs) == 1 and seen_specs[0] is not None


def test_export_record_hashes_the_bibliography_snapshot(tmp_path: Path, monkeypatch) -> None:
    """构建标识必须对应实际渲染的文献库，不能改读稍后落盘的版本。"""
    import md_to_word.pipeline as pipeline
    from md_to_word.export_meta import hash_bytes

    _write_bib(tmp_path)
    bib = tmp_path / "refs.bib"
    original = bib.read_text(encoding="utf-8")
    manuscript = tmp_path / "paper.md"
    manuscript.write_text(
        "---\nbibliography: refs.bib\n---\n\n# 一\n\n见 [@smith2024]。\n\n"
        "%% 参考文献标题 参考文献\n",
        encoding="utf-8",
    )
    real_build = pipeline._build_export_info
    real_make = pipeline.make_export_info
    captured: dict = {}

    def build_after_external_edit(**kwargs):
        bib.write_text(
            "@article{smith2024, title={Replacement Title}, year={2024}}\n",
            encoding="utf-8",
        )
        return real_build(**kwargs)

    def capture_components(**kwargs):
        captured.update(kwargs["build_components"])
        return real_make(**kwargs)

    monkeypatch.setattr(pipeline, "_build_export_info", build_after_external_edit)
    monkeypatch.setattr(pipeline, "make_export_info", capture_components)
    out = tmp_path / "paper.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript,
        output_path=out,
        preset="zh-academic",
    ))

    assert result.ok, result.errors
    assert captured["bibliography_sha256"] == hash_bytes(original.encode("utf-8"))
    rendered = "\n".join(_paragraph_texts(out))
    assert "A Study" in rendered and "Replacement Title" not in rendered
