"""Tests for Model Context Protocol (MCP) server."""

import pytest
from pathlib import Path
import asyncio
import json
import re
import subprocess

pytest.importorskip("mcp", reason="MCP 是可选依赖：pip install 'md-to-word-docx[mcp]'")

from md_to_word.mcp.server import (
    create_mcp_server,
    McpInputError,
    _resolve_markdown_source,
)


def _compat15(path: Path) -> Path:
    """python-docx 默认是兼容模式 14 + doNotCompress；对齐成本工具中文正文的设置。"""
    from tests.docx_helpers import align_base

    return align_base(path, punctuation="compressPunctuation")


def test_mcp_server_initialization():
    async def _run():
        server = create_mcp_server()
        assert server is not None
        assert server.name == "md-to-word"
    asyncio.run(_run())


def test_mcp_tools_declare_annotations_and_parameter_descriptions():
    """tools/list 本身要能读懂：行为标注齐全，每个参数都有 schema 说明。

    Glama 等目录只读工具定义，不看 SKILL 和手册；docstring 里的 Args 不进 JSON Schema，
    所以这里直接对运行时 tools/list 断言，防止元数据再次只剩源码注释。
    """
    expected_annotations = {
        "compile_markdown": (False, True, False),
        "validate_manuscript": (True, False, True),
        "get_manual": (True, False, True),
        "get_contract": (True, False, True),
        "extract_format_from_docx": (False, True, True),
        "read_export_info": (True, False, True),
        "inspect_base_template": (True, False, True),
        "list_presets": (True, False, True),
        "inspect_preset": (True, False, True),
    }

    async def _run():
        server = create_mcp_server()
        tools = {tool.name: tool for tool in await server.list_tools()}
        assert set(tools) == set(expected_annotations)

        for name, (read_only, destructive, idempotent) in expected_annotations.items():
            tool = tools[name]
            assert tool.annotations is not None, f"{name} 缺 annotations"
            assert tool.annotations.read_only_hint is read_only, name
            assert tool.annotations.destructive_hint is destructive, name
            assert tool.annotations.idempotent_hint is idempotent, name
            assert tool.annotations.open_world_hint is False, name
            for prop, spec in tool.input_schema.get("properties", {}).items():
                assert spec.get("description"), f"{name}.{prop} 缺参数说明"

        inspect = tools["inspect_preset"]
        assert "read-only" in inspect.description.lower()
        assert "ToolError" in inspect.description
        assert "ToolError" in inspect.input_schema["properties"]["preset"]["description"]

        validate = tools["validate_manuscript"]
        assert "read-only" in validate.description.lower()
        assert "valid=false" in validate.description

        manual = tools["get_manual"]
        assert "get_contract" in manual.description
        assert "every accepted syntax" not in manual.description.lower()

        presets = tools["list_presets"]
        lang = presets.input_schema["properties"]["lang"]["description"]
        assert "filter" in lang.lower() and "same id" in lang

        extract = tools["extract_format_from_docx"]
        output = extract.input_schema["properties"]["output_path"]["description"]
        assert "no file is written" in output and "replacing" in output
    asyncio.run(_run())


def test_mcp_list_presets():
    async def _run():
        server = create_mcp_server()
        res = await server.call_tool("list_presets", {})
        assert not res.is_error
        presets = res.structured_content["result"]
        assert len(presets) >= 4
        preset_ids = [p["id"] for p in presets]
        assert "zh-academic" in preset_ids
        assert "zh-tw-academic" in preset_ids
        assert "zh-report" in preset_ids
        assert "en-nature" in preset_ids
    asyncio.run(_run())


def test_mcp_tools_publish_concrete_output_schemas():
    """结构化返回值要把字段写进 outputSchema，不能只给一个宽泛 object。"""
    expected_fields = {
        "compile_markdown": {
            "success", "returncode", "output_docx", "output_pdf",
            "pdf_skip_reason", "file_size_bytes", "format_source", "notice",
            "messages", "warnings", "errors", "diagnostics", "lang", "doc_lang",
        },
        "validate_manuscript": {
            "valid", "returncode", "errors", "warnings", "diagnostics",
            "format_source", "lang", "doc_lang",
        },
        "get_contract": {
                "version", "lang", "manual", "presets", "csl_styles", "styles",
            "yaml_keys", "block_markers", "style_line_prefix", "tables", "figure_formats",
            "exit_codes", "cli_json_keys",
        },
        "extract_format_from_docx": {
            "success", "format_text", "output_format", "errors",
        },
        "read_export_info": {
            "ok", "path", "file_sha256", "record", "error",
        },
        "inspect_base_template": {
            "ok", "path", "section_count", "sections", "blocking", "notes",
            "compat_mode", "mirror_margins", "punctuation_compression",
            "odd_even_headers", "proofing_language",
        },
    }

    async def _run():
        server = create_mcp_server()
        tools = {tool.name: tool for tool in await server.list_tools()}

        for name, fields in expected_fields.items():
            schema = tools[name].output_schema
            assert schema is not None, f"{name} 缺 outputSchema"
            assert set(schema.get("properties", {})) == fields, name

        # 成功和失败返回同一组键，调用方不必猜 errors 在不在。
        assert "errors" in tools["extract_format_from_docx"].output_schema["required"]

        # 诊断与嵌套条目也要有具体字段，而不是 additionalProperties: true。
        diagnostics = tools["compile_markdown"].output_schema["$defs"]["DiagnosticItem"]
        assert set(diagnostics["properties"]) == {
            "severity", "code", "message", "file", "line",
        }
        contract_defs = tools["get_contract"].output_schema["$defs"]
        assert set(contract_defs["ContractPreset"]["properties"]) == {
            "id", "path", "sha256", "default_for",
        }
        assert set(contract_defs["StylePair"]["properties"]) == {
            "style", "zh", "en", "manuscript",
        }

        presets_schema = tools["list_presets"].output_schema
        result = presets_schema["properties"]["result"]
        assert result["items"]["$ref"] == "#/$defs/PresetItem"
        assert set(presets_schema["$defs"]["PresetItem"]["properties"]) == {
            "name", "target", "description", "id", "path", "sha256",
            "available_on_disk",
        }
    asyncio.run(_run())


def test_mcp_get_contract():
    async def _run():
        server = create_mcp_server()
        res = await server.call_tool("get_contract", {"lang": "en"})
        assert not res.is_error
        payload = res.structured_content
        assert payload["version"]
        assert Path(payload["manual"]).is_file()
        assert any(p["id"] == "zh-academic" for p in payload["presets"])
        assert any(s["style"] == "Body-Text" for s in payload["styles"])
        assert set(payload["exit_codes"]) == {"0", "1", "2", "3"}
        assert "diagnostics" in payload["cli_json_keys"]
    asyncio.run(_run())


def test_mcp_inspect_base_template():
    async def _run():
        from md_to_word.config import get_base_template_path

        server = create_mcp_server()
        res = await server.call_tool(
            "inspect_base_template", {"docx_path": str(get_base_template_path())}
        )
        assert not res.is_error
        payload = res.structured_content
        assert payload["ok"] is True
        assert payload["section_count"] >= 1
        assert len(payload["sections"]) >= 1
        assert payload["blocking"] == []
        assert payload["compat_mode"] == "15"
        assert payload["mirror_margins"] is False
        assert "punctuation_compression" in payload
        assert "proofing_language" in payload

        missing = await server.call_tool(
            "inspect_base_template", {"docx_path": "/nonexistent/base.docx"}
        )
        assert missing.structured_content["ok"] is False
        assert missing.structured_content["blocking"]
    asyncio.run(_run())


def test_mcp_inspect_preset():
    async def _run():
        server = create_mcp_server()
        res = await server.call_tool("inspect_preset", {"preset": "zh-academic"})
        assert not res.is_error
        content = res.structured_content["result"]
        assert "宋体" in content or "SimSun" in content or "font" in content
    asyncio.run(_run())


def test_mcp_inspect_preset_unknown_is_a_deliberate_tool_error():
    """未知预设是调用参数问题，应抛出带说明的 ToolError，而不是被 SDK 当成崩溃吞掉。"""
    from md_to_word.mcp.server import ToolError

    async def _run():
        server = create_mcp_server()
        with pytest.raises(ToolError) as exc:
            await server.call_tool("inspect_preset", {"preset": "not-a-preset"})
        assert "not-a-preset" in str(exc.value)
        assert "list_presets" in str(exc.value)
    asyncio.run(_run())


def test_mcp_inspect_preset_cannot_escape_the_preset_directory(tmp_path: Path):
    """预设参数只接受目录内的名字，绝对路径和 `../` 都不能变成任意文本读取器。"""
    from md_to_word.mcp.server import ToolError

    outside = tmp_path / "outside"
    outside.with_suffix(".txt").write_text("private", encoding="utf-8")

    async def _run():
        server = create_mcp_server()
        for preset in (str(outside), "../zh-academic"):
            with pytest.raises(ToolError):
                await server.call_tool("inspect_preset", {"preset": preset})

    asyncio.run(_run())


def test_mcp_inspect_shows_a_compat_mismatch(tmp_path: Path) -> None:
    """inspect 必须先把兼容模式不一致摆出来，不能让 Agent 导出时才撞墙。"""
    from docx import Document

    base = tmp_path / "old.docx"
    Document().save(base)  # python-docx 默认兼容模式 14

    async def _run():
        server = create_mcp_server()
        res = await server.call_tool(
            "inspect_base_template", {"docx_path": str(base), "lang": "en"})
        payload = res.structured_content
        assert payload["compat_mode"] == "14"
        assert payload["ok"] is False
        assert any("compatibility" in b.lower() for b in payload["blocking"]), payload["blocking"]
        # 文件本身可读：阻断归阻断，节数和文档级设置仍要返回，方便一次改齐。
        assert payload["section_count"] == 1
        assert len(payload["sections"]) == 1
        assert payload["mirror_margins"] is False
        assert payload["punctuation_compression"] == "doNotCompress"
        assert payload["odd_even_headers"] is False

    asyncio.run(_run())


def test_mcp_validate_manuscript():
    async def _run():
        server = create_mcp_server()
        valid_md = "# 标题\n\n## 一级标题\n\n正文内容测试。\n"
        res = await server.call_tool("validate_manuscript", {"markdown": valid_md})
        assert not res.is_error
        data = res.structured_content
        assert data["valid"] is True
        assert len(data["errors"]) == 0
    asyncio.run(_run())


def test_mcp_validate_rejects_a_format_that_cannot_build_a_template():
    """MCP 的 validate 必须和 CLI 的导出用同一套预检。

    空/只有注释的格式能过词表检查，但生成不了样式模板；这里若说 valid，Agent 会
    带着一份注定导不出的稿子继续走。
    """
    async def _run():
        server = create_mcp_server()
        res = await server.call_tool(
            "validate_manuscript",
            {"markdown": "# 一\n\n正文。\n", "format": "# 只有注释\n"},
        )
        assert not res.is_error
        data = res.structured_content
        assert data["valid"] is False
        assert data["errors"], data
    asyncio.run(_run())


def test_mcp_compile_markdown_success(tmp_path: Path):
    async def _run():
        server = create_mcp_server()
        md = """# 智能体论文标题

## 引言

这是智能体通过 MCP 调用的正文段落，包含一个内联公式 $f(x) = x^2$。

| 指标 | 基线模型 | 本文架构 |
| :--- | :---: | ---: |
| 准确率 | 85.2% | 96.8% |
"""
        out_docx = tmp_path / "compiled_output.docx"
        res = await server.call_tool("compile_markdown", {
            "markdown": md,
            "output_path": str(out_docx),
            "preset": "zh-academic"
        })
        assert not res.is_error
        data = res.structured_content
        assert data["success"] is True
        assert data["returncode"] == 0
        assert out_docx.is_file()
        assert out_docx.stat().st_size > 5000
    asyncio.run(_run())


def test_mcp_reports_why_the_pdf_was_skipped(tmp_path: Path):
    """PDF 没渲染时 CLI 给 `pdf_skip_reason`，MCP 也必须有：只有 `returncode=3`
    的话，Agent 无法区分「本机没 Word」和「Word 渲染失败」，也就没法决定要不要重试。"""
    async def _run():
        server = create_mcp_server()
        res = await server.call_tool("compile_markdown", {
            "markdown": "# 一\n\n正文。\n",
            "output_path": str(tmp_path / "o.docx"),
            "preset": "zh-academic",
            "generate_pdf": True,
        })
        assert not res.is_error
        data = res.structured_content
        assert data["success"] is True
        assert data["returncode"] == 3
        assert data["output_pdf"] is None
        assert data["pdf_skip_reason"] == "disabled in unit tests"
    asyncio.run(_run())


def test_mcp_extract_format_from_docx(tmp_path: Path):
    """模板反推是 MCP 的核心入口之一，不能只有 CLI 能用。"""
    from md_to_word.config import resolve_preset_path
    from md_to_word.template.builder import build_template

    template = tmp_path / "template.docx"
    preset = resolve_preset_path("zh-academic")
    build_template(preset.read_text(encoding="utf-8"), template)

    async def _run():
        server = create_mcp_server()
        res = await server.call_tool(
            "extract_format_from_docx", {"docx_path": str(template)}
        )
        assert not res.is_error
        data = res.structured_content
        assert data["success"] is True
        assert "纸张：" in data["format_text"]
    asyncio.run(_run())


def test_mcp_read_export_info(tmp_path: Path):
    """MCP 客户端也要能读取成品记录，不必依赖本机 PATH 上的 CLI。"""
    from md_to_word.pipeline import ExportOptions, run_export_pipeline

    manuscript = tmp_path / "paper.md"
    manuscript.write_text("# 一\n\n正文。\n", encoding="utf-8")
    out = tmp_path / "paper.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript,
        output_path=out,
        preset="zh-academic",
        exported_at="2026-01-02T03:04:05Z",
    ))
    assert result.ok, result.errors

    async def _run():
        server = create_mcp_server()
        res = await server.call_tool("read_export_info", {"docx_path": str(out)})
        assert not res.is_error
        data = res.structured_content
        assert data["ok"] is True
        assert data["file_sha256"].startswith("sha256:")
        assert data["record"]["exported_at"] == "2026-01-02T03:04:05Z"
        assert data["record"]["format"]["id"] == "zh-academic"
        assert data["error"] is None

        missing = await server.call_tool(
            "read_export_info", {"docx_path": str(tmp_path / "missing.docx")}
        )
        assert missing.structured_content["ok"] is False
        assert missing.structured_content["error"]["code"] == "info.file_missing"

        external = tmp_path / "external.docx"
        external.write_text("not a docx", encoding="utf-8")
        invalid = await server.call_tool("read_export_info", {"docx_path": str(external)})
        assert invalid.structured_content["ok"] is False
        assert invalid.structured_content["error"]["code"] == "info.not_docx"
    asyncio.run(_run())


def test_mcp_read_export_info_exposes_positive_capture_state(tmp_path: Path):
    """与 CLI 的 `info --json` 一致：读工具也提供正向的 inputs_captured。"""
    from md_to_word.pipeline import ExportOptions, run_export_pipeline

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=tmp_path, check=True)
    manuscript = tmp_path / "paper.md"
    manuscript.write_text("# 一\n\n正文。\n", encoding="utf-8")
    subprocess.run(["git", "add", "paper.md"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "initial"], cwd=tmp_path, check=True)

    clean_out = tmp_path / "clean.docx"
    clean = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=clean_out, preset="zh-academic",
        exported_at="2026-01-02T03:04:05Z",
    ))
    assert clean.ok, clean.errors

    async def _inspect(path: Path) -> dict:
        server = create_mcp_server()
        res = await server.call_tool("read_export_info", {"docx_path": str(path)})
        assert not res.is_error
        return res.structured_content

    clean_payload = asyncio.run(_inspect(clean_out))
    assert clean_payload["record"]["vcs"]["inputs_captured"] is True

    manuscript.write_text(manuscript.read_text(encoding="utf-8") + "\n未提交。\n", encoding="utf-8")
    dirty_out = tmp_path / "dirty.docx"
    dirty = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=dirty_out, preset="zh-academic",
        exported_at="2026-01-02T03:04:05Z",
    ))
    assert dirty.ok, dirty.errors
    dirty_payload = asyncio.run(_inspect(dirty_out))
    assert dirty_payload["record"]["vcs"]["inputs_captured"] is False


def test_mcp_rejects_format_and_preset_together(tmp_path: Path):
    """与 CLI 同一条规则：两个格式来源同时给，不替调用方猜，也不静默丢掉一个。"""
    fmt = tmp_path / "format.txt"
    fmt.write_text("# schema: 1\n正文：宋体 小四 行距1.5倍\n", encoding="utf-8")

    async def _run():
        server = create_mcp_server()
        res = await server.call_tool("compile_markdown", {
            "markdown": "# 一\n\n正文。\n",
            "format_path": str(fmt),
            "preset": "zh-academic",
        })
        assert not res.is_error
        data = res.structured_content
        assert data["success"] is False
        assert any("preset" in error.lower() for error in data["errors"]), data["errors"]
    asyncio.run(_run())


def test_mcp_compile_does_not_overwrite_existing(tmp_path: Path):
    """MCP 默认输出不能覆盖稿件旁边已有的同名 .docx。"""
    md = tmp_path / "doc.md"
    md.write_text("# 引言\n\n正文。\n", encoding="utf-8")
    existing = tmp_path / "doc.docx"
    existing.write_bytes(b"sentinel")

    async def _run():
        server = create_mcp_server()
        res = await server.call_tool("compile_markdown", {"manuscript_path": str(md)})
        assert not res.is_error
        data = res.structured_content
        assert data["success"] is True
        assert Path(data["output_docx"]).name == "doc.out.docx"
        assert existing.read_bytes() == b"sentinel"
    asyncio.run(_run())


def test_single_line_content_with_a_slash_is_not_a_missing_path(tmp_path: Path):
    """`Accuracy 3/4.` 与含 `/` 的字体对都不是文件路径。"""
    from md_to_word.mcp.server import _resolve_format_source

    path, is_tmp = _resolve_markdown_source("Accuracy improved to 3/4.", None)
    try:
        assert is_tmp is True and path.is_file()
    finally:
        path.unlink()

    fmt, fmt_tmp = _resolve_format_source("正文：宋体/Times New Roman 小四 行距1.5倍", None)
    try:
        assert fmt_tmp is True and fmt.is_file()
    finally:
        fmt.unlink()

    async def _run():
        server = create_mcp_server()
        out = tmp_path / "content.docx"
        res = await server.call_tool(
            "compile_markdown",
            {"markdown": "Accuracy improved to 3/4.", "output_path": str(out)},
        )
        assert res.structured_content["success"] is True, res.structured_content
    asyncio.run(_run())


@pytest.mark.parametrize(
    "raw",
    [r"$\alpha$", "a line ending in a markdown break\\", r"C: not a drive path"],
)
def test_single_line_markdown_with_backslashes_is_raw_content(raw: str):
    """LaTeX 与段内换行符不能被当成 Windows 文件路径。"""
    path, is_tmp = _resolve_markdown_source(raw, None)
    try:
        assert is_tmp is True and path.is_file()
        assert path.read_text(encoding="utf-8") == raw
    finally:
        path.unlink()


def test_mcp_file_paths_must_be_absolute():
    with pytest.raises(McpInputError, match="absolute path"):
        _resolve_markdown_source(None, r"drafts\paper.md")


def test_mcp_requires_explicit_manuscript_and_format_modes():
    async def _run():
        server = create_mcp_server()
        for params in (
            {},
            {"markdown": "text", "manuscript_path": "/tmp/paper.md"},
            {"markdown": "text", "format": "x", "format_path": "/tmp/f.txt"},
            {"markdown": "text", "output_path": "relative.docx"},
        ):
            res = await server.call_tool("compile_markdown", params)
            assert res.structured_content["success"] is False
            assert res.structured_content["returncode"] == 2
            assert res.structured_content["diagnostics"][0]["code"] == "mcp.invalid_argument"

    asyncio.run(_run())


def test_mcp_read_and_inspect_tools_reject_relative_paths():
    async def _run():
        server = create_mcp_server()
        info = await server.call_tool("read_export_info", {"docx_path": "paper.docx"})
        assert info.structured_content["ok"] is False
        assert info.structured_content["error"]["code"] == "mcp.invalid_argument"

        inspected = await server.call_tool(
            "inspect_base_template", {"docx_path": "base.docx"}
        )
        assert inspected.structured_content["ok"] is False
        assert any("absolute path" in item for item in inspected.structured_content["blocking"])

        extracted = await server.call_tool(
            "extract_format_from_docx", {"docx_path": "reference.docx"}
        )
        assert extracted.structured_content["success"] is False
        assert any("absolute path" in item for item in extracted.structured_content["errors"])

    asyncio.run(_run())


def test_single_line_sentence_ending_in_a_filename_is_raw_content():
    path, is_tmp = _resolve_markdown_source("See notes.md", None)
    try:
        assert is_tmp is True and path.is_file()
    finally:
        path.unlink()


def test_mcp_failure_does_not_report_a_previous_output_as_this_run(tmp_path: Path):
    out = tmp_path / "paper.docx"
    out.write_bytes(b"OLD-BUILD")

    async def _run():
        server = create_mcp_server()
        res = await server.call_tool(
            "compile_markdown",
            {
                "markdown": "# 一\n\n![](missing.png)\n",
                "output_path": str(out),
                "preset": "zh-academic",
            },
        )
        data = res.structured_content
        assert data["success"] is False
        assert data["output_docx"] is None
        assert data["file_size_bytes"] is None, data
        assert data["notice"] == ""
        assert data["errors"]
    asyncio.run(_run())


def test_mcp_validate_keeps_the_same_keys_on_success_and_failure(tmp_path: Path):
    async def _run():
        server = create_mcp_server()
        ok = await server.call_tool(
            "validate_manuscript", {"markdown": "# 一\n\n正文。\n", "preset": "zh-academic"}
        )
        bad = await server.call_tool(
            "validate_manuscript", {"manuscript_path": str(tmp_path / "missing.md")}
        )
        assert set(ok.structured_content) == set(bad.structured_content)
        assert bad.structured_content["valid"] is False
        assert bad.structured_content["diagnostics"][0]["code"] == "pipeline.input_missing"
    asyncio.run(_run())


def test_resolve_markdown_source_file(tmp_path: Path):
    f = tmp_path / "doc.md"
    f.write_text("# Test", encoding="utf-8")
    p, is_tmp = _resolve_markdown_source(None, str(f))
    assert p == f.resolve()
    assert is_tmp is False


def test_resolve_markdown_source_raw_content():
    p, is_tmp = _resolve_markdown_source("# Raw content\nline 2", None)
    assert is_tmp is True
    assert p.is_file()
    assert p.read_text(encoding="utf-8") == "# Raw content\nline 2"
    p.unlink()


def test_mcp_missing_markdown_path_is_an_error(tmp_path: Path) -> None:
    """路径拼错不能当成正文导出成一份“内容是路径”的 docx。"""
    missing = tmp_path / "definitely-missing" / "paper.md"

    async def _run():
        server = create_mcp_server()
        # 语种显式给：稿件不存在时没有正文可判语种，默认按项目主语言中文。
        res = await server.call_tool(
            "compile_markdown",
            {"manuscript_path": str(missing), "lang": "en"},
        )
        assert not res.is_error
        data = res.structured_content
        assert data["success"] is False
        assert any("not found" in error.lower() for error in data["errors"]), data["errors"]
        codes = [d["code"] for d in data["diagnostics"]]
        assert "pipeline.input_missing" in codes, codes
    asyncio.run(_run())


def test_mcp_format_accepts_a_path_or_text_not_a_preset_name() -> None:
    async def _run():
        server = create_mcp_server()
        res = await server.call_tool(
            "compile_markdown",
            {"markdown": "# Title\n\nBody.\n", "format": "zh-academic"},
        )
        assert not res.is_error
        data = res.structured_content
        assert data["success"] is False
        assert any("preset" in error.lower() for error in data["errors"]), data["errors"]
    asyncio.run(_run())


def test_mcp_invalid_preset_is_an_error_not_a_skipped_gate() -> None:
    async def _run():
        server = create_mcp_server()
        res = await server.call_tool(
            "validate_manuscript",
            {"markdown": "# 一\n\n正文。\n", "preset": "zh_academic"},
        )
        assert not res.is_error
        data = res.structured_content
        assert data["valid"] is False
        # 报错语言跟稿件走（中文稿），所以断言只认预设名，不认英文外壳
        assert any("zh_academic" in error for error in data["errors"]), data["errors"]
    asyncio.run(_run())


def test_mcp_gbk_file_is_rejected_with_utf8_message(tmp_path: Path) -> None:
    manuscript = tmp_path / "gbk.md"
    manuscript.write_bytes("# 引言\n\n这是一段中文正文。\n".encode("gbk"))

    async def _run():
        server = create_mcp_server()
        res = await server.call_tool(
            "validate_manuscript",
            {"manuscript_path": str(manuscript), "preset": "zh-academic", "lang": "zh"},
        )
        assert not res.is_error
        data = res.structured_content
        assert data["valid"] is False, data
        assert any("UTF-8" in error for error in data["errors"]), data["errors"]
    asyncio.run(_run())


def test_mcp_notice_uses_the_actual_preset_not_message_language(tmp_path: Path) -> None:
    manuscript = tmp_path / "paper.md"
    manuscript.write_text("# 引言\n\n这是一段中文正文。\n", encoding="utf-8")

    async def _run():
        server = create_mcp_server()
        res = await server.call_tool(
            "compile_markdown",
            {"manuscript_path": str(manuscript), "lang": "en"},
        )
        assert not res.is_error
        data = res.structured_content
        assert data["success"] is True, data
        assert data["doc_lang"] == "zh"
        assert data["format_source"] == "preset:zh-academic"
        assert "zh-academic" in data["notice"]
        assert "en-nature" not in data["notice"]
    asyncio.run(_run())


def test_mcp_raw_format_reports_a_stable_inline_source(tmp_path: Path) -> None:
    """原始格式文本用临时文件试导出，但返回给调用方的来源不能是已删除的 /tmp 路径。"""
    preset_text = (
        Path(__file__).resolve().parents[1]
        / "src" / "md_to_word" / "presets" / "zh-academic.txt"
    ).read_text(encoding="utf-8")

    async def _run():
        server = create_mcp_server()
        for tool_name, params in (
            ("compile_markdown", {
                "markdown": "# 引言\n\n正文。\n",
                "format": preset_text,
                "output_path": str(tmp_path / "out.docx"),
            }),
            ("validate_manuscript", {
                "markdown": "# 引言\n\n正文。\n",
                "format": preset_text,
            }),
        ):
            res = await server.call_tool(tool_name, params)
            assert not res.is_error
            assert res.structured_content["format_source"] == "inline:format"
            if tool_name == "compile_markdown":
                assert res.structured_content["returncode"] == 0
            else:
                assert res.structured_content["returncode"] == 0
    asyncio.run(_run())


def test_mcp_does_not_expose_a_drafting_prompt() -> None:
    """MCP 只承担成稿编译；不提供与产品范围相反的论文代写入口。"""
    async def _run():
        server = create_mcp_server()
        prompts = await server.list_prompts()
        assert prompts == []
    asyncio.run(_run())


def test_mcp_compile_can_pour_into_a_school_template(tmp_path: Path) -> None:
    """MCP 是第三个入口：命令行有的能力，这里也得有，否则走 MCP 的 Agent 用不了这条路。"""
    from docx import Document
    from docx.enum.section import WD_SECTION

    base = tmp_path / "base.docx"
    doc = Document()
    for i in range(2):
        doc.add_paragraph(f"封面第{i + 1}节")
        if i == 0:
            doc.add_section(WD_SECTION.NEW_PAGE)
    doc.add_paragraph("版权使用授权书 本人同意……")
    doc.add_section(WD_SECTION.NEW_PAGE)
    doc.add_paragraph("正文占位")
    doc.save(base)
    _compat15(base)

    async def _run():
        server = create_mcp_server()
        res = await server.call_tool("compile_markdown", {
            "markdown": "# 第一章 绪论\n\n正文。\n",
            "output_path": str(tmp_path / "out.docx"),
            "base_template": str(base),
            "keep_until": "版权使用授权书",
        })
        payload = res.structured_content
        assert payload["success"], payload["errors"]
        assert Path(payload["output_docx"]).is_file()

    asyncio.run(_run())


def test_mcp_returns_the_whole_manual_including_the_thesis_part() -> None:
    """手册只有一份：远端调用方拿到的那份里，学位论文那一章也得在。"""
    async def _run():
        server = create_mcp_server()
        out = await server.call_tool("get_manual", {})
        text = out.structured_content["result"]
        assert "--base-template" in text and "## 9. " in text
    asyncio.run(_run())


def test_all_three_entrances_offer_the_same_options() -> None:
    """CLI / Python / MCP 是同一个引擎的三张脸。少一张脸的门票，用户就得换入口才能用。

    以前 `--base-template` 只在命令行有：走 Python 的脚本和走 MCP 的 Agent 完全用不了。
    这里直接读 MCP 的 tool schema，不再对源码做子串搜索——注释里出现一个词不算支持。
    """
    import inspect

    import md_to_word
    from md_to_word.pipeline import ExportOptions

    async def _schema() -> dict:
        server = create_mcp_server()
        export_schema = None
        validate_schema = None
        for tool in await server.list_tools():
            if tool.name == "compile_markdown":
                export_schema = tool.input_schema
            if tool.name == "validate_manuscript":
                validate_schema = tool.input_schema
        if export_schema is None or validate_schema is None:
            raise AssertionError("MCP 缺少导出或验证工具")
        return export_schema, validate_schema

    schema, validation_schema = asyncio.run(_schema())
    fields = set(ExportOptions.__annotations__)
    api = set(inspect.signature(md_to_word.export).parameters)
    properties = set(schema["properties"])

    pairs = {
        "base_template": "base_template",
        "cover_sections": "cover_sections",
        "keep_until": "keep_until",
        "blind_review": "blind_review",
        # 同一个能力三个入口的历史叫法不同：Python/CLI 说 pdf，MCP 说 generate_pdf
        "make_pdf": "pdf",
    }
    for field, api_name in pairs.items():
        assert field in fields, f"ExportOptions 缺 {field}"
        assert api_name in api, f"Python API export() 缺 {api_name}"
    assert "generate_pdf" in properties, "MCP compile_markdown 缺 generate_pdf"
    for name in ("base_template", "cover_sections", "keep_until", "blind_review"):
        assert name in properties, f"MCP compile_markdown 缺 {name}"
        assert name in validation_schema["properties"], (
            f"MCP validate_manuscript 缺 {name}"
        )


def test_cli_python_and_mcp_produce_the_same_build_identity(tmp_path, capsys):
    import md_to_word
    from md_to_word.cli import main as cli_main
    from md_to_word.export_meta import read_export_info

    manuscript = tmp_path / "paper.md"
    manuscript.write_text("# 一\n\n同一份正文。\n", encoding="utf-8")
    py_out = tmp_path / "python.docx"
    cli_out = tmp_path / "cli.docx"
    mcp_out = tmp_path / "mcp.docx"

    python_result = md_to_word.export(manuscript, py_out, preset="zh-academic")
    assert python_result.returncode == 0, python_result.errors
    assert cli_main([
        str(manuscript), "-o", str(cli_out), "--preset", "zh-academic", "--json",
    ]) == 0
    cli_payload = json.loads(capsys.readouterr().out)

    async def export_via_mcp() -> dict:
        server = create_mcp_server()
        result = await server.call_tool("compile_markdown", {
            "manuscript_path": str(manuscript),
            "output_path": str(mcp_out),
            "preset": "zh-academic",
        })
        assert result.structured_content["success"] is True
        return result.structured_content

    mcp_payload = asyncio.run(export_via_mcp())
    records = [read_export_info(path) for path in (py_out, cli_out, mcp_out)]
    assert len({record["build_id"] for record in records}) == 1
    assert len({record["doc_lang"] for record in records}) == 1
    assert {python_result.returncode, cli_payload["returncode"], mcp_payload["returncode"]} == {0}


def test_python_and_mcp_reject_an_unknown_message_language(tmp_path: Path):
    """非法消息语言是用法错误，不能悄悄退回稿件语言检测。"""
    import md_to_word

    manuscript = tmp_path / "paper.md"
    manuscript.write_text("# 一\n\n正文。\n", encoding="utf-8")
    exported = md_to_word.export(manuscript, preset="zh-academic", lang="fr")
    assert exported.returncode == 2
    assert any(d.code == "pipeline.invalid_lang" for d in exported.diagnostics)

    async def _run():
        server = create_mcp_server()
        res = await server.call_tool("compile_markdown", {
            "markdown": "# 一\n\n正文。\n", "preset": "zh-academic", "lang": "fr",
        })
        assert res.structured_content["success"] is False
        assert res.structured_content["returncode"] == 2
        assert any(
            d["code"] == "pipeline.invalid_lang"
            for d in res.structured_content["diagnostics"]
        )

    asyncio.run(_run())


def test_mcp_validate_checks_base_template_and_output_policy(tmp_path: Path):
    """MCP 的验证和导出使用与 CLI/Python 相同的底模、切点和输出目录规则。"""
    async def _run():
        server = create_mcp_server()
        checked = await server.call_tool("validate_manuscript", {
            "markdown": "# 一\n\n正文。\n",
            "preset": "zh-academic",
            "base_template": str(tmp_path / "missing-base.docx"),
            "keep_until": "end of cover",
        })
        payload = checked.structured_content
        assert payload["valid"] is False
        assert any(d["code"] == "pipeline.base_missing" for d in payload["diagnostics"])

        missing = tmp_path / "missing" / "paper.docx"
        compiled = await server.call_tool("compile_markdown", {
            "markdown": "# 一\n\n正文。\n",
            "preset": "zh-academic",
            "output_path": str(missing),
        })
        payload = compiled.structured_content
        assert payload["success"] is False
        assert any(d["code"] == "pipeline.output_dir_missing" for d in payload["diagnostics"])
        assert not missing.parent.exists()

    asyncio.run(_run())


def test_the_manual_is_readable_as_a_resource() -> None:
    """资源模板也要能取到：工具（get_manual）和资源是两条路，只测一条等于没测。"""
    async def _run():
        server = create_mcp_server()
        out = await server.read_resource("manual://full")
        text = out[0].content if isinstance(out, list) else str(out)
        assert "--base-template" in text
        assert "--keep-until" in text

    asyncio.run(_run())


def test_unknown_preset_resource_is_a_protocol_error() -> None:
    """不存在的资源不能以成功文本返回，否则客户端会把错误说明当格式规范。"""
    async def _run():
        server = create_mcp_server()
        with pytest.raises(Exception):
            await server.read_resource("preset://not-a-preset")

    asyncio.run(_run())


def test_mcp_list_presets_speaks_the_requested_language() -> None:
    """预设说明是给 Agent 读的：英文请求不能拿回一屏中文。"""
    async def _run():
        server = create_mcp_server()
        en = (await server.call_tool("list_presets", {"lang": "en"})).structured_content["result"]
        zh = (await server.call_tool("list_presets", {"lang": "zh"})).structured_content["result"]

        blob = str([(p["name"], p["target"], p["description"]) for p in en])
        assert not re.search(r"[一-鿿]", blob), blob
        assert any(re.search(r"[一-鿿]", p["name"]) for p in zh)
    asyncio.run(_run())


def test_builtin_presets_have_one_line_metadata() -> None:
    """预设元数据只留一行用途；预设目录是名单与内容的来源。"""
    from md_to_word.mcp.server import PRESET_METADATA
    from md_to_word.spec.presets import list_available_presets

    for pid in list_available_presets():
        meta = PRESET_METADATA.get(pid)
        assert meta is not None, f"预设 {pid} 没有 MCP 元数据"
        assert "id" not in meta, f"{pid} 在字典键之外重复保存了 id"
        for key in ("name", "name_en", "target", "target_en", "description"):
            assert meta.get(key), f"{pid} 缺 {key}"
        assert "typography" not in meta, f"{pid} 仍在手写排版摘要（第二真相源）"


def test_mcp_format_preset_name_is_a_usage_error_not_internal_error() -> None:
    """调用方把预设名传给 format 是参数错误，不能记成 mcp.internal_error。"""
    async def _run():
        server = create_mcp_server()
        res = await server.call_tool(
            "compile_markdown",
            {"markdown": "# Title\n\nBody.\n", "format": "zh-academic"},
        )
        assert not res.is_error
        data = res.structured_content
        assert data["success"] is False
        assert data["returncode"] == 2
        assert data["diagnostics"][0]["code"] == "mcp.invalid_argument"

        res = await server.call_tool(
            "validate_manuscript",
            {"markdown": "# Title\n\nBody.\n", "format": "zh-academic"},
        )
        data = res.structured_content
        assert data["valid"] is False
        assert data["diagnostics"][0]["code"] == "mcp.invalid_argument"
    asyncio.run(_run())


def test_mcp_serve_passes_network_options_only_for_network_transports() -> None:
    from md_to_word.mcp.server import _serve

    class _Server:
        def __init__(self):
            self.calls = []

        def run(self, *args, **kwargs):
            self.calls.append((args, kwargs))

    server = _Server()
    _serve(server, "stdio", "127.0.0.1", 8000)
    _serve(server, "streamable-http", "127.0.0.1", 8001)
    assert server.calls == [
        (("stdio",), {}),
        (("streamable-http",), {"host": "127.0.0.1", "port": 8001}),
    ]
