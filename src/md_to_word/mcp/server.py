"""Model Context Protocol (MCP) server for md-to-word.

Exposes deterministic Word compilation, style inspection,
and preflight manuscript validation to AI agents (Claude Desktop, Claude Code,
Cursor, LibreChat, Antigravity, etc.).

Targets the MCP 2.x SDK (`MCPServer`).
"""

from __future__ import annotations

import argparse
import logging
import sys
import tempfile
from pathlib import Path
from typing import Annotated, Any

try:
    from typing_extensions import TypedDict
except ImportError:  # 基础安装没有 mcp/pydantic 时，模块仍可导入并给出安装提示
    from typing import TypedDict

import md_to_word
from md_to_word.config import (
    resolve_preset_path,
)
from md_to_word.contract import contract_payload
from md_to_word.export_meta import (
    ExportInfoError,
    read_export_info_with_hash,
)
from md_to_word.i18n import resolve_lang, t
from md_to_word.spec.presets import list_available_presets
from md_to_word.status import EXIT_USAGE
from md_to_word.template.extractor import extract_spec_from_docx

logger = logging.getLogger("md_to_word.mcp")

try:
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
    from mcp.types import ToolAnnotations
    from pydantic import Field
except ImportError:
    MCPServer = None
    ToolError = ValueError  # type: ignore[assignment,misc]
    ToolAnnotations = None  # type: ignore[assignment,misc]
    Field = None  # type: ignore[assignment,misc]


class McpInputError(ValueError):
    """调用方传入了无效参数：是工具用法错误，不是服务端内部异常。"""


class DiagnosticItem(TypedDict):
    """一条结构化诊断；键集固定，空值也保留。"""

    severity: str
    code: str
    message: str
    file: str | None
    line: int | None


class CompileResult(TypedDict):
    """`compile_markdown` 的返回结构。"""

    success: bool
    returncode: int
    output_docx: str | None
    output_pdf: str | None
    pdf_skip_reason: str | None
    file_size_bytes: int | None
    format_source: str
    notice: str
    messages: list[str]
    warnings: list[str]
    errors: list[str]
    diagnostics: list[DiagnosticItem]
    lang: str
    doc_lang: str


class ValidateResult(TypedDict):
    """`validate_manuscript` 的返回结构。"""

    valid: bool
    returncode: int
    errors: list[str]
    warnings: list[str]
    diagnostics: list[DiagnosticItem]
    format_source: str
    lang: str
    doc_lang: str


class ExtractResult(TypedDict):
    """`extract_format_from_docx` 的返回结构。"""

    success: bool
    format_text: str | None
    output_format: str | None
    errors: list[str]


class InspectBaseResult(TypedDict):
    """`inspect_base_template` 的返回结构。"""

    ok: bool
    path: str
    section_count: int | None
    sections: list[str]
    blocking: list[str]
    notes: list[str]
    compat_mode: str | None
    mirror_margins: bool | None
    punctuation_compression: str | None
    odd_even_headers: bool | None
    proofing_language: str | None


class ExportInfoTool(TypedDict):
    name: str
    version: str


class ExportInfoFormat(TypedDict, total=False):
    kind: str
    id: str
    sha256: str


class ExportInfoVcs(TypedDict):
    type: str
    commit: str | None
    inputs_captured: bool


class ExportInfoRecord(TypedDict):
    schema: int
    tool: ExportInfoTool
    exported_at: str
    build_id: str
    format: ExportInfoFormat
    doc_lang: str
    vcs: ExportInfoVcs | None


class ExportInfoErrorItem(TypedDict):
    code: str
    message: str


class ExportInfoResult(TypedDict):
    ok: bool
    path: str
    file_sha256: str | None
    record: ExportInfoRecord | None
    error: ExportInfoErrorItem | None


class PresetItem(TypedDict):
    """`list_presets` 返回的单个预设。"""

    name: str
    target: str
    description: str
    id: str
    path: str
    sha256: str
    available_on_disk: bool


class ContractPreset(TypedDict):
    """契约里的预设指纹条目。"""

    id: str
    path: str
    sha256: str
    default_for: list[str]


class StylePair(TypedDict):
    """一个样式的中英文正典名及稿件可写范围。"""

    style: str
    zh: str
    en: str
    manuscript: bool


class ContractResult(TypedDict):
    """`get_contract` 的返回结构。"""

    version: str
    lang: str
    manual: str
    presets: list[ContractPreset]
    csl_styles: list[str]
    styles: list[StylePair]
    yaml_keys: list[str]
    block_markers: list[str]
    style_line_prefix: str
    tables: dict[str, Any]
    figure_formats: list[str]
    exit_codes: dict[str, str]
    cli_json_keys: list[str]


PRESET_METADATA: dict[str, dict[str, Any]] = {
    "zh-academic": {
        "name": "简体中文学术期刊 / 学位论文",
        "name_en": "Simplified Chinese academic journal / thesis",
        "target": "中国知网、万方、高校硕博学位论文、CSCD/CSSCI 核心期刊",
        "target_en": "CNKI, Wanfang, university theses, CSCD/CSSCI journals",
        "description": "Default for Simplified Chinese academic manuscripts; GB/T 7714 numeric citations unless csl: overrides.",
    },
    "zh-thesis": {
        "name": "中文学位论文通用版式",
        "name_en": "Chinese degree thesis (generic)",
        "target": "高校硕博学位论文、毕业设计（按学校要求改）",
        "target_en": "University master's/doctoral theses and graduation projects (adjust to the school's rules)",
        "description": "Generic thesis layout: A4, 1cm gutter, 22 lines per page, double-line chapter header, dot-leader TOC and section-based page numbering; copy and adjust to the school's rules.",
    },
    "zh-tw-academic": {
        "name": "繁體中文學術期刊 / 學位論文",
        "name_en": "Traditional Chinese academic journal / thesis",
        "target": "台灣 / 香港 / 澳門繁體中文碩博士學位論文與學術期刊",
        "target_en": "Theses and journals in Taiwan, Hong Kong and Macau",
        "description": "Traditional Chinese academic preset; APA citations unless csl: overrides.",
    },
    "zh-report": {
        "name": "现代技术白皮书 / 机构分析报告（演示版式）",
        "name_en": "Modern technical whitepaper / institutional report (demo)",
        "target": "企业技术白皮书、行业研究报告、工程技术规范、解决方案",
        "target_en": "Corporate whitepapers, industry research, engineering specifications, proposals",
        "description": "Demonstration layout with a brand-coloured level-1 heading; use a neutral preset or drop the colour line for formal reports.",
    },
    "zh-gb9704": {
        "name": "党政机关公文正文版式 (GB/T 9704-2012)",
        "name_en": "Chinese official-document body (GB/T 9704-2012)",
        "target": "党政机关公文、通知、函件（正文版式）",
        "target_en": "Party and government documents, notices and letters (body layout)",
        "description": "GB/T 9704-2012 body layout; not the red letterhead or document-tail block.",
    },
    "en-apa-student": {
        "name": "APA 7（学生论文）",
        "name_en": "APA 7 (student paper)",
        "target": "美国高校课程论文与学期作业",
        "target_en": "US university coursework and term papers",
        "description": "APA 7 student paper: US Letter, double spacing, no running head.",
    },
    "en-nature": {
        "name": "国际英文期刊通用版式",
        "name_en": "International English journal (generic)",
        "target": "通用英文期刊与预印本投稿（按目标期刊调整数值）",
        "target_en": "General English journals and preprints (tune per venue)",
        "description": "Generic single-column English journal layout for submissions and preprints.",
    },
}

def _preset_view(meta: dict[str, Any], lang: str) -> dict[str, Any]:
    """预设说明按消息语言取：名字与适用场景分中英，说明统一一行（英文）。"""
    en = lang == "en"
    return {
        "name": meta.get("name_en") if en else meta.get("name"),
        "target": meta.get("target_en") if en else meta.get("target"),
        "description": meta.get("description"),
    }


RESOURCES_DIR = Path(__file__).resolve().parent.parent / "resources"


def _read_resource(name: str) -> str:
    """读取包内文档。MCP 不维护第二份契约。"""
    return (RESOURCES_DIR / name).read_text(encoding="utf-8")


def _read_manual() -> str:
    """Return the single English manual, including the thesis chapter."""
    return _read_resource("manual.md")



def _absolute_mcp_path(value: str, field: str) -> Path:
    """MCP clients and server processes can have different working directories."""

    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        raise McpInputError(
            f"`{field}` must be an absolute path; MCP clients and the server may have "
            "different working directories."
        )
    return candidate.resolve()


def _temp_text_file(text: str, suffix: str) -> Path:
    tmp = tempfile.NamedTemporaryFile(
        suffix=suffix,
        mode="w",
        encoding="utf-8",
        delete=False,
    )
    tmp.write(text)
    tmp.flush()
    tmp.close()
    return Path(tmp.name)


def _resolve_markdown_source(
    markdown: str | None, manuscript_path: str | None,
) -> tuple[Path, bool]:
    """Resolve the explicit raw-text or file-path manuscript input."""

    if (markdown is None) == (manuscript_path is None):
        raise McpInputError("Provide exactly one of `markdown` or `manuscript_path`.")
    if manuscript_path is not None:
        return _absolute_mcp_path(manuscript_path, "manuscript_path"), False
    assert markdown is not None
    return _temp_text_file(markdown, ".md"), True


def _resolve_format_source(
    format_text: str | None, format_path: str | None,
) -> tuple[Path | None, bool]:
    """Resolve an explicit format file or inline format specification."""

    if format_text is not None and format_path is not None:
        raise McpInputError("Provide at most one of `format` or `format_path`.")
    if format_path is not None:
        return _absolute_mcp_path(format_path, "format_path"), False
    if format_text is None:
        return None, False
    cleaned = format_text.strip()
    if "\n" not in cleaned and resolve_preset_path(cleaned):
        raise McpInputError(
            f"`format` received a preset name ({cleaned}). Pass it as `preset`; "
            "`format` is raw format text and `format_path` is a file path."
        )
    return _temp_text_file(format_text, ".txt"), True


def create_mcp_server() -> Any:
    """Create and configure the MCPServer instance with all tools, resources, and prompts."""
    if MCPServer is None:
        raise RuntimeError(
            "MCP Python SDK is not installed. Please install it with:\n"
            "    pip install \"md-to-word-docx[mcp]\" or pip install \"mcp>=2.3.0\""
        )

    server = MCPServer(
        name="md-to-word",
        title="md-to-word Word Compiler",
        description="Deterministic Markdown to Word (.docx) compiler with native formulas, tables, and CSL citations.",
        version=md_to_word.__version__,
        website_url="https://ls-open.github.io/md-to-word/",
    )

    # 工具标注是给客户端的副作用提示。读工具都只读、幂等、不访问外部世界；
    # 两个写工具会替换显式指定的已有输出，所以 destructive_hint 必须为真。
    read_only = ToolAnnotations(
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    )
    compile_annotations = ToolAnnotations(
        read_only_hint=False,
        destructive_hint=True,
        idempotent_hint=False,
        open_world_hint=False,
    )
    extract_annotations = ToolAnnotations(
        read_only_hint=False,
        destructive_hint=True,
        idempotent_hint=True,
        open_world_hint=False,
    )

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @server.tool(
        name="compile_markdown",
        title="Compile Markdown to Word (.docx)",
        description=(
            "Compile Markdown into a Word (.docx) document, writing the file to `output_path` or a "
            "computed path. "
            "Ensure structures beyond standard Markdown (e.g. captions, TOC, page breaks, abstract, "
            "math blocks) follow the manual (get_manual) and machine contract (get_contract). Uses "
            "the provided format file, or defaults to a built-in preset. With `base_template`, use exactly one of `keep_until` (cut after "
            "the named paragraph) or `cover_sections` (keep N whole sections); compatibility mode, "
            "mirror margins, punctuation compression and odd/even headers must match the format, or "
            "the export is refused. An explicit `output_path` is replaced if it already exists; "
            "omitting it avoids overwriting a neighbouring file. `generate_pdf` additionally renders "
            "a PDF beside the .docx through Word on macOS."
        ),
        annotations=compile_annotations,
    )
    def compile_markdown(
        markdown: Annotated[str | None, Field(description=(
            "Raw Markdown manuscript text. Provide exactly one of markdown or manuscript_path. "
            "Raw text is compiled from a temporary directory, so relative bibliography or image "
            "paths cannot resolve; use manuscript_path for those inputs."
        ))] = None,
        manuscript_path: Annotated[str | None, Field(description=(
            "Absolute path to an existing .md manuscript. Provide exactly one of manuscript_path "
            "or markdown. Required for relative bibliography or image paths."
        ))] = None,
        output_path: Annotated[str | None, Field(description=(
            "Absolute target .docx path; it must end in .docx. An existing file is replaced. "
            "If omitted, a file input is written beside the manuscript without overwriting an "
            "existing file (.out.docx is used on collision), while raw text is written to a new "
            "temporary .docx whose path is returned."
        ))] = None,
        format: Annotated[str | None, Field(description=(
            "Raw format.txt content supplied inline. A preset id such as 'zh-academic' is "
            "rejected here; pass it as preset. Cannot be combined with format_path or preset."
        ))] = None,
        format_path: Annotated[str | None, Field(description=(
            "Absolute path to a format file. Cannot be combined with inline format or preset."
        ))] = None,
        preset: Annotated[str | None, Field(description=(
            "Built-in preset id from list_presets, for example 'zh-academic'. Used only when "
            "format and format_path are absent; cannot be combined with either."
        ))] = None,
        generate_pdf: Annotated[bool, Field(description=(
            "Also render a PDF beside the .docx through Microsoft Word on macOS. If rendering "
            "fails, the .docx is kept, returncode is 3 and pdf_skip_reason explains why."
        ))] = False,
        lang: Annotated[str | None, Field(description=(
            "Message language, 'zh' or 'en'; auto-detected from the manuscript when omitted. "
            "Does not change the document language, default preset or CSL style."
        ))] = None,
        base_template: Annotated[str | None, Field(description=(
            "Absolute path to an existing .docx template whose leading sections (cover, declarations, "
            "front matter) are preserved while the generated body is poured in. Requires exactly "
            "one of keep_until or cover_sections; mismatched document-wide settings are refused "
            "and nothing is written."
        ))] = None,
        cover_sections: Annotated[int, Field(description=(
            "With base_template, keep its first N whole sections as front matter. Provide either "
            "this (N > 0) or keep_until, not both. Without base_template it is ignored with a warning."
        ))] = 0,
        keep_until: Annotated[str, Field(description=(
            "With base_template, keep everything through the last paragraph containing this text "
            "(inclusive), for example '作者签名'; the cut is placed after that paragraph. Text inside "
            "a table cannot be a cut point. Provide either this or cover_sections, not both. Without "
            "base_template it is ignored with a warning."
        ))] = "",
        blind_review: Annotated[bool, Field(description=(
            "Remove comments and their content, clear identifying document properties and the "
            "thumbnail, neutralise revision authors, and omit Git provenance. Body, cover and "
            "header text are not anonymised."
        ))] = False,
    ) -> CompileResult:
        in_path = None
        fmt_path = None
        in_is_tmp = fmt_is_tmp = False
        try:
            in_path, in_is_tmp = _resolve_markdown_source(markdown, manuscript_path)
            fmt_path, fmt_is_tmp = _resolve_format_source(format, format_path)

            explicit_output = (
                _absolute_mcp_path(output_path, "output_path")
                if output_path else None
            )
            explicit_base = (
                _absolute_mcp_path(base_template, "base_template")
                if base_template else None
            )

            result = md_to_word.export(
                manuscript=in_path,
                output=explicit_output,
                format=fmt_path,
                # `format` 与 `preset` 同时给时交给流水线当场拒绝。CLI 这么做，
                # MCP 旧行为是静默丢掉 preset——调用方以为预设生效了，拿到的却是
                # 另一份格式；两个入口对同一组参数不能有两个答案。
                preset=preset,
                pdf=generate_pdf,
                lang=lang,
                base_template=explicit_base,
                cover_sections=cover_sections,
                keep_until=keep_until,
                blind_review=blind_review,
            )

            from md_to_word.pipeline import resolve_output_path
            out_docx = result.output_docx or resolve_output_path(in_path, explicit_output)

            # 失败时目标路径上可能还躺着上一次的成品；它的字节数不是本次产物，
            # 不能跟着 `success=false` 一起返回——客户端只看这两个字段就会误判。
            success = result.ok
            file_size = (
                out_docx.stat().st_size
                if success and out_docx.exists()
                else None
            )
            pdf_str = (
                str(result.output_pdf)
                if success and result.output_pdf and result.output_pdf.exists()
                else None
            )
            format_source = (
                "inline:format" if fmt_is_tmp
                else (result.format_source or (
                    "format" if fmt_path
                    else ("preset:%s" % preset if preset else "none")
                ))
            )
            notice = ""
            if success and format_source.startswith("preset:"):
                used_preset = format_source.split(":", 1)[1]
                notice = t("mcp.preset_notice", result.lang, preset=used_preset)

            return {
                "success": success,
                "returncode": result.returncode,
                "output_docx": str(out_docx) if success else None,
                "output_pdf": pdf_str,
                # `returncode == 3` 只说「PDF 没做成」，不说为什么。CLI 的 `--json`
                # 已经把这个原因码交出去了（`no-word` / `word-error` / …），MCP 不能
                # 只留一个状态码让 Agent 去猜——同一个引擎的两个出口要能对上。
                "pdf_skip_reason": result.pdf_skip_reason or None,
                "file_size_bytes": file_size,
                "format_source": format_source,
                "notice": notice,
                "messages": result.messages,
                "warnings": result.warnings,
                "errors": result.errors,
                "diagnostics": [d.as_dict() for d in result.diagnostics],
                "lang": result.lang,
                "doc_lang": result.doc_lang,
            }
        except McpInputError as exc:
            from md_to_word.diagnostics import Diagnostic

            message = str(exc)
            return {
                "success": False,
                "returncode": EXIT_USAGE,
                "output_docx": None,
                "output_pdf": None,
                "pdf_skip_reason": None,
                "file_size_bytes": None,
                "format_source": "inline:format" if fmt_is_tmp else ("format" if fmt_path else "none"),
                "notice": "",
                "messages": [],
                "warnings": [],
                "errors": [message],
                "diagnostics": [
                    Diagnostic("error", "mcp.invalid_argument", message).as_dict()
                ],
                "lang": lang or "zh",
                "doc_lang": "",
            }
        except Exception as exc:
            logger.exception("Compilation failed: %s", exc)
            from md_to_word.diagnostics import Diagnostic

            message = str(exc)
            return {
                "success": False,
                "returncode": 1,
                "output_docx": None,
                "output_pdf": None,
                "pdf_skip_reason": None,
                "file_size_bytes": None,
                "format_source": "inline:format" if fmt_is_tmp else ("format" if fmt_path else "none"),
                "notice": "",
                "messages": [],
                "warnings": [],
                "errors": [message],
                "diagnostics": [
                    Diagnostic("error", "mcp.internal_error", message).as_dict()
                ],
                "lang": lang or "zh",
                "doc_lang": "",
            }
        finally:
            if in_is_tmp and in_path is not None and in_path.exists():
                try:
                    in_path.unlink()
                except OSError:
                    pass
            if fmt_is_tmp and fmt_path and fmt_path.exists():
                try:
                    fmt_path.unlink()
                except OSError:
                    pass

    @server.tool(
        name="validate_manuscript",
        title="Validate Markdown Manuscript",
        description=(
            "Validate a Markdown manuscript's syntax, non-standard Markdown structure mappings and "
            "format and base-template compatibility before export. Read-only: writes no target "
            "document and leaves the manuscript untouched. Returns valid, errors, warnings, "
            "diagnostics, format_source, lang and doc_lang; an invalid manuscript, preset, base "
            "template or cut point is reported with valid=false, not by raising."
        ),
        annotations=read_only,
    )
    def validate_manuscript(
        markdown: Annotated[str | None, Field(description=(
            "Raw Markdown manuscript text. Provide exactly one of markdown or manuscript_path. "
            "Raw text is checked from a temporary directory, so relative bibliography or image "
            "paths cannot resolve; use manuscript_path for those inputs."
        ))] = None,
        manuscript_path: Annotated[str | None, Field(description=(
            "Absolute path to an existing .md manuscript. Provide exactly one of manuscript_path "
            "or markdown. Required for relative bibliography or image paths."
        ))] = None,
        format: Annotated[str | None, Field(description=(
            "Raw format.txt content supplied inline. A preset id such as 'zh-academic' is "
            "rejected here; pass it as preset. Cannot be combined with format_path or preset."
        ))] = None,
        format_path: Annotated[str | None, Field(description=(
            "Absolute path to a format file. Cannot be combined with inline format or preset."
        ))] = None,
        preset: Annotated[str | None, Field(description=(
            "Built-in preset id from list_presets, used when inline format and format_path are "
            "absent. Cannot be combined with either. An unknown preset yields valid=false with "
            "diagnostic pipeline.preset_missing."
        ))] = None,
        lang: Annotated[str | None, Field(description=(
            "Message language, 'zh' or 'en'; auto-detected from the manuscript when omitted. "
            "Does not change the manuscript language or default preset."
        ))] = None,
        base_template: Annotated[str | None, Field(description=(
            "Optional absolute .docx base-template path to check with the format and cut point. "
            "Nothing is written; compatibility mismatches and missing sections yield valid=false."
        ))] = None,
        cover_sections: Annotated[int, Field(description=(
            "With base_template, check keeping its first N whole sections. Provide either this "
            "(N > 0) or keep_until, not both."
        ))] = 0,
        keep_until: Annotated[str, Field(description=(
            "With base_template, check cutting after the paragraph containing this text. Text "
            "inside a table cannot be a cut point. Provide either this or cover_sections."
        ))] = "",
        blind_review: Annotated[bool, Field(description=(
            "Validate the same blind-review path as export: comments and identifying metadata "
            "will be removed by export, and comments-based layout warnings are suppressed."
        ))] = False,
    ) -> ValidateResult:
        in_path = None
        fmt_path = None
        in_is_tmp = fmt_is_tmp = False
        try:
            in_path, in_is_tmp = _resolve_markdown_source(markdown, manuscript_path)
            fmt_path, fmt_is_tmp = _resolve_format_source(format, format_path)
            explicit_base = (
                _absolute_mcp_path(base_template, "base_template")
                if base_template else None
            )

            result = md_to_word.validate(
                in_path,
                format=fmt_path,
                preset=preset,
                lang=lang,
                base_template=explicit_base,
                cover_sections=cover_sections,
                keep_until=keep_until,
                blind_review=blind_review,
            )
            return {
                "valid": result.returncode == 0 and not result.errors,
                "returncode": result.returncode,
                "errors": result.errors,
                "warnings": result.warnings,
                "diagnostics": [d.as_dict() for d in result.diagnostics],
                "format_source": (
                    "inline:format" if fmt_is_tmp
                    else (result.format_source or ("format" if fmt_path else "none"))
                ),
                # 与 compile / CLI `--json` 同一语义：`lang` 是消息语言，
                # `doc_lang` 是文档语言。
                "lang": result.lang,
                "doc_lang": result.doc_lang,
            }
        except McpInputError as exc:
            from md_to_word.diagnostics import Diagnostic

            message = str(exc)
            return {
                "valid": False,
                "returncode": EXIT_USAGE,
                "errors": [message],
                "warnings": [],
                "diagnostics": [
                    Diagnostic("error", "mcp.invalid_argument", message).as_dict()
                ],
                "format_source": "inline:format" if fmt_is_tmp else ("format" if fmt_path else "none"),
                "lang": lang or "zh",
                "doc_lang": "",
            }
        except Exception as exc:
            logger.exception("Validation failed: %s", exc)
            from md_to_word.diagnostics import Diagnostic

            message = str(exc)
            return {
                "valid": False,
                "returncode": 1,
                "errors": [message],
                "warnings": [],
                "diagnostics": [
                    Diagnostic("error", "mcp.internal_error", message).as_dict()
                ],
                "format_source": "inline:format" if fmt_is_tmp else ("format" if fmt_path else "none"),
                "lang": lang or "zh",
                "doc_lang": "",
            }
        finally:
            if in_is_tmp and in_path is not None and in_path.exists():
                try:
                    in_path.unlink()
                except OSError:
                    pass
            if fmt_is_tmp and fmt_path and fmt_path.exists():
                try:
                    fmt_path.unlink()
                except OSError:
                    pass

    @server.tool(
        name="get_manual",
        title="Read the Full Manual",
        description=(
            "Read the manual before drafting or when a spelling or behaviour is uncertain: "
            "accepted syntax, semantics, gates, templates and known limits, including custom "
            "covers, front matter, section/page numbering and `--base-template`. Use "
            "get_contract for generated inventories such as styles, CSL files, markers and "
            "result keys. Read-only; returns the complete manual in one call."
        ),
        annotations=read_only,
    )
    def get_manual() -> str:
        """Return the complete English manual."""
        return _read_manual()

    @server.tool(
        name="get_contract",
        title="Read the machine-readable contract",
        description=(
            "Return the stable contract as one JSON object: version, manual path, built-in "
            "presets with sha256, style names (Chinese and English) with their manuscript-write "
            "flag, "
            "built-in CSL file names, YAML keys, block markers, figure formats, exit codes and "
            "the --json result keys. "
            "`cli_json_keys` lists the export/validate CLI --json top-level keys; `info --json` "
            "uses its own envelope and MCP tools publish their own output schemas. Read this "
            "instead of parsing prose; this response is authoritative for the installed "
            "version. Read-only."
        ),
        annotations=read_only,
    )
    def get_contract(lang: Annotated[str, Field(description=(
        "Language for exit-code descriptions and the returned lang: 'zh' (default) or 'en'. "
        "Any other value falls back to 'zh'; contract keys and style names are unchanged."
    ))] = "zh") -> ContractResult:
        """Same payload as `md-to-word --contract --json`."""
        return contract_payload(lang if lang in ("zh", "en") else "zh")

    @server.tool(
        name="extract_format_from_docx",
        title="Reverse-engineer a format file from a .docx",
        description=(
            "Read a reference .docx template (institution, journal, or organization) and produce "
            "a draft format file. Returns the draft text and, only when `output_path` is given, "
            "writes it there atomically, replacing an existing file; the draft writes every value "
            "it could determine and lists what it could read but cannot express. Direct formatting "
            "(hand-tuned spacing, indents, emphasis) lives outside styles and is neither read nor "
            "listed — compare the draft against the original before compiling. .docx files exported "
            "by md-to-word are refused: their styles are the compiler's own, not the reference "
            "template's."
        ),
        annotations=extract_annotations,
    )
    def extract_format_from_docx(
        docx_path: Annotated[str, Field(description=(
            "Absolute path to the reference .docx template. It must come from a word processor; .docx "
            "files exported by md-to-word are refused because their styles belong to the compiler."
        ))],
        output_path: Annotated[str | None, Field(description=(
            "Optional absolute destination for the draft format file. When omitted, no file is written and "
            "only format_text is returned. When given, the draft is written atomically, replacing "
            "any existing file at that path; it cannot be the same file as docx_path."
        ))] = None,
        lang: Annotated[str, Field(description=(
            "Language for draft notes, messages and matched style names: 'zh' (default) or 'en'. "
            "Format keywords keep the canonical Chinese vocabulary; other values use Chinese."
        ))] = "zh",
    ) -> ExtractResult:
        """Extract a draft format file from a reference .docx."""
        resolved_output = None
        try:
            source_docx = _absolute_mcp_path(docx_path, "docx_path")
            resolved_output = (
                _absolute_mcp_path(output_path, "output_path")
                if output_path else None
            )
            text = extract_spec_from_docx(
                str(source_docx), str(resolved_output) if resolved_output else None, lang
            )
            return {
                "success": True,
                "format_text": text,
                "output_format": str(resolved_output) if resolved_output else None,
                "errors": [],
            }
        except McpInputError as exc:
            return {
                "success": False,
                "format_text": None,
                "output_format": None,
                "errors": [str(exc)],
            }
        except Exception as exc:
            logger.exception("Format extraction failed: %s", exc)
            return {
                "success": False,
                "format_text": None,
                "output_format": None,
                "errors": [str(exc)],
            }

    @server.tool(
        name="read_export_info",
        title="Read export information from a md-to-word DOCX",
        description=(
            "Read-only inspection of an exported .docx: returns its embedded build record "
            "(tool version, export time, build identity, format hash, language and optional "
            "Git commit/clean state) and file sha256. It reads only the embedded record, never "
            "the current Git repository. Only the current record schema is accepted; missing, "
            "non-product, damaged or non-conforming files return ok=false with a specific "
            "`info.*` error code; not every failure means the file should be re-exported. The file "
            "is never modified."
        ),
        annotations=read_only,
    )
    def read_export_info(
        docx_path: Annotated[str, Field(description=(
            "Absolute path to a .docx exported by md-to-word. The file is opened read-only."
        ))],
        lang: Annotated[str | None, Field(description=(
            "Message language for errors: 'zh' (default when omitted) or 'en'. "
            "Any other value falls back to Chinese."
        ))] = None,
    ) -> ExportInfoResult:
        """Read the current embedded export record without touching Git."""
        message_lang = resolve_lang("", lang)
        try:
            path = _absolute_mcp_path(docx_path, "docx_path")
        except McpInputError as exc:
            return {
                "ok": False,
                "path": docx_path,
                "file_sha256": None,
                "record": None,
                "error": {"code": "mcp.invalid_argument", "message": str(exc)},
            }
        if not path.is_file():
            return {
                "ok": False,
                "path": str(path),
                "file_sha256": None,
                "record": None,
                "error": {
                    "code": "info.file_missing",
                    "message": t("info.file_missing", message_lang, path=path),
                },
            }
        try:
            record, digest = read_export_info_with_hash(path)
        except ExportInfoError as exc:
            return {
                "ok": False,
                "path": str(path),
                "file_sha256": None,
                "record": None,
                "error": {"code": exc.code, "message": t(exc.code, message_lang)},
            }
        except OSError as exc:
            return {
                "ok": False,
                "path": str(path),
                "file_sha256": None,
                "record": None,
                "error": {"code": "info.read_failed", "message": str(exc)},
            }
        return {
            "ok": True,
            "path": str(path),
            "file_sha256": digest,
            "record": record,
            "error": None,
        }

    @server.tool(
        name="inspect_base_template",
        title="Inspect a school/base .docx template",
        description=(
            "Read-only check of a .docx template before passing it as `base_template`: whether it can be "
            "read, how many sections it has, the first text of each section, and its document-wide "
            "settings (compatibility mode, mirror margins, punctuation compression, odd/even headers, "
            "proofing language). A compatibility mode other than 15 is reported as blocking. Run this "
            "instead of trial-and-error compilation; the template is never modified."
        ),
        annotations=read_only,
    )
    def inspect_base_template(
        docx_path: Annotated[str, Field(description=(
            "Absolute path to the .docx template to inspect. The file is opened read-only."
        ))],
        lang: Annotated[str | None, Field(description=(
            "Message language for blocking findings and notes: 'zh' (default when omitted) or 'en'. "
            "Any other value falls back to Chinese."
        ))] = None,
    ) -> InspectBaseResult:
        """Return readability, section count, settings and outline for a base template."""
        from md_to_word.template.base_inspect import inspect_base_details

        message_lang = resolve_lang("", lang)
        try:
            path = _absolute_mcp_path(docx_path, "docx_path")
        except McpInputError as exc:
            return {
                "ok": False, "path": docx_path, "section_count": None,
                "sections": [], "blocking": [str(exc)], "notes": [],
                "compat_mode": None, "mirror_margins": None,
                "punctuation_compression": None, "odd_even_headers": None,
                "proofing_language": None,
            }
        return inspect_base_details(path, message_lang)

    @server.tool(
        name="list_presets",
        title="List Built-in Style Presets",
        description=(
            "List every preset that exists on disk, with its id, path, sha256 and a one-line note. "
            "The preset directory is the only source of the list; `lang` changes display labels only "
            "and never filters results. Read-only."
        ),
        annotations=read_only,
    )
    def list_presets(lang: Annotated[str | None, Field(description=(
        "Display language for preset names and targets: 'zh' (default when omitted) or 'en'. "
        "It does not filter results: every preset on disk is returned in both cases with the same "
        "id, path and sha256. Other values fall back to Chinese."
    ))] = None) -> list[PresetItem]:
        """List the presets that actually exist, with their fingerprints.

        The preset directory is the only source of the list; `PRESET_METADATA` adds a
        curated note for the built-ins but never invents a preset that is not on disk.
        `lang` picks the display language of the note (`zh` by default).
        """
        import hashlib

        message_lang = resolve_lang("", lang or "zh")
        result = []
        for pid in list_available_presets():
            path = resolve_preset_path(pid)
            if path is None:
                continue
            meta = PRESET_METADATA.get(pid) or {
                "name": f"自定义预设（{pid}）" if message_lang != "en" else f"Custom preset ({pid})",
                "name_en": f"Custom Preset ({pid})",
                "target": "自定义格式文件" if message_lang != "en" else "Custom specification",
                "target_en": "Custom specification",
                "description": f"Preset file at {path}",
            }
            item = _preset_view(meta, message_lang)
            item["id"] = pid
            item["path"] = str(path)
            item["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
            item["available_on_disk"] = True
            result.append(item)
        return result

    @server.tool(
        name="inspect_preset",
        title="Inspect Style Specification (format.txt)",
        description=(
            "Read one preset's complete format.txt typography specification as raw UTF-8 text. "
            "Read-only and side-effect free, with the entire file returned in one call. `preset` "
            "must be an id from list_presets, not a file path; an unknown id raises ToolError with "
            "a pointer to list_presets."
        ),
        annotations=read_only,
    )
    def inspect_preset(preset: Annotated[str, Field(description=(
        "Preset id from list_presets or get_contract, for example 'zh-academic', "
        "'zh-tw-academic', 'zh-report' or 'en-nature'. Must be a name, not a file path; an "
        "unknown id raises ToolError."
    ))]) -> str:
        """Inspect the raw format.txt specification for a given preset name.

        Args:
            preset: Preset name (e.g. 'zh-academic', 'zh-tw-academic', 'zh-report', 'en-nature').

        Returns:
            Raw text of format.txt specification.
        """
        path = resolve_preset_path(preset)
        if not path or not path.is_file():
            raise ToolError(
                f"Preset '{preset}' not found in presets directory. "
                "Use list_presets to see the available presets."
            )
        return path.read_text(encoding="utf-8")

    # ------------------------------------------------------------------
    # Resources
    # ------------------------------------------------------------------

    @server.resource("preset://{preset}")
    def get_preset_resource(preset: str) -> str:
        """Access format.txt specification for a style preset."""
        path = resolve_preset_path(preset)
        if not path or not path.is_file():
            raise ValueError(
                f"Preset '{preset}' not found. Use list_presets to see available presets."
            )
        return path.read_text(encoding="utf-8")

    @server.resource("manual://full")
    def get_manual_resource() -> str:
        """Access the complete manual at `manual://full`."""
        return _read_manual()

    return server


def _serve(server: Any, transport: str, host: str, port: int) -> None:
    """启动服务：stdio 不带网络参数，SSE/HTTP 使用指定 host/port。"""
    if transport == "stdio":
        server.run("stdio")
        return
    server.run(transport, host=host, port=port)


def main() -> None:
    """CLI entry point for running the md-to-word MCP Server."""
    parser = argparse.ArgumentParser(
        description="md-to-word Model Context Protocol (MCP) Server"
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "sse", "streamable-http"],
        default="stdio",
        help="Transport protocol (default: stdio)",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host for SSE/HTTP transport (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Port for SSE/HTTP transport (default: 8000)",
    )
    args = parser.parse_args()

    try:
        server = create_mcp_server()
    except RuntimeError as e:
        sys.stderr.write(f"Error: {e}\n")
        sys.exit(1)

    _serve(server, args.transport, args.host, args.port)


if __name__ == "__main__":
    main()
