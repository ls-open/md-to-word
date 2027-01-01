"""md_to_word.contract — 机器可读的契约。

`--contract` 的人读速查在 `cli.contract_cheatsheet`；这里给程序与 Agent 一份
同源的结构化版本：版本号、文档路径、预设指纹、样式词表、退出码、JSON 键。

单一真相源：样式来自 `spec.constants.STYLE_CANONICAL`，预设来自预设目录，退出码来自
`status`，JSON 键与 CLI 出口共用 `RESULT_JSON_KEYS`。这里不手写第二份名单。
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from md_to_word import __version__
from md_to_word.config import (
    default_preset_name,
    get_csl_dir,
    get_resources_dir,
    resolve_preset_path,
)
from md_to_word.i18n import t
from md_to_word.model.html_table import (
    ALLOWED_CELL_ATTRS, ALLOWED_TAGS, HTML_TABLE_EXAMPLE, HTML_TABLE_EXAMPLE_EN,
    MAX_HTML_TABLE_COLUMNS, MAX_HTML_TABLE_ROWS, MAX_HTML_TABLE_SPAN,
)
from md_to_word.spec.constants import (
    BLOCK_MARKERS as BLOCK_MARKER_DEFS,
    GENERATED_STYLES,
    HEADING_STYLE_NAMES,
    STYLE_CANONICAL,
    YAML_KEYS,
)
from md_to_word.spec.presets import list_available_presets
from md_to_word.status import EXIT_ERROR, EXIT_OK, EXIT_PDF_SKIPPED, EXIT_USAGE
from md_to_word.utils.pdf_figure import PDF_SUFFIX, RASTER_SUFFIXES

# `--json` 结果对象的键集。CLI 出口按这份顺序构造；tests 盯着两边不许分叉。
RESULT_JSON_KEYS = (
    "ok",
    "returncode",
    "input",
    "output",
    "pdf",
    "pdf_skip_reason",
    "lang",
    "doc_lang",
    "format_source",
    "messages",
    "warnings",
    "errors",
    "diagnostics",
)

BLOCK_MARKERS = tuple(example for _name, example in BLOCK_MARKER_DEFS)

# 稿件里本引擎能读的图片格式；PDF 会在导出时栅格化。
FIGURE_FORMATS = tuple(sorted(RASTER_SUFFIXES | {PDF_SUFFIX}))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def style_pairs() -> list[dict[str, str | bool]]:
    """样式词表：每个样式只给中英两个正典名，按词表声明顺序。

    这里列出格式文件的全部正典名，并标明稿件 `%%` 行能否直接写；不给已经删除的
    同义写法或内部样式名——Agent 从契约里抄出来的名字必须落在正确作用域。
    """
    return [
        {
            "style": en,
            "zh": zh,
            "en": en,
            "manuscript": (
                target not in HEADING_STYLE_NAMES and target not in GENERATED_STYLES
            ),
        }
        for target, (zh, en) in STYLE_CANONICAL.items()
    ]


def style_names(ascii_only: bool) -> list[str]:
    """稿件 `%%` 可写样式名，按词表顺序；`--contract` 速查使用。"""
    return [
        str(p["en" if ascii_only else "zh"])
        for p in style_pairs() if p["manuscript"]
    ]


def contract_payload(lang: str = "zh") -> dict[str, Any]:
    """`--contract --json` 与 MCP `get_contract` 的返回体。"""
    resources = get_resources_dir()
    presets = []
    for name in list_available_presets():
        path = resolve_preset_path(name)
        if path is None:
            continue
        default_for = [code for code in ("zh", "en") if default_preset_name(code) == name]
        presets.append({
            "id": name,
            "path": str(path),
            "sha256": _sha256(path),
            "default_for": default_for,
        })
    csl_styles = sorted(path.name for path in get_csl_dir().glob("*.csl"))
    return {
        "version": __version__,
        "lang": lang,
        "manual": str(resources / "manual.md"),
        "presets": presets,
        "csl_styles": csl_styles,
        "styles": style_pairs(),
        "yaml_keys": list(YAML_KEYS),
        "block_markers": list(BLOCK_MARKERS),
        "style_line_prefix": "%% ",
        "tables": {
            "pipe": {"merges": False},
            "html": {
                "tags": list(ALLOWED_TAGS),
                "cell_attributes": list(ALLOWED_CELL_ATTRS),
                "merges": True,
                "cell_content": "inline-markdown-plus-br",
                "example": HTML_TABLE_EXAMPLE_EN if lang == "en" else HTML_TABLE_EXAMPLE,
                "limits": {
                    "rows": MAX_HTML_TABLE_ROWS,
                    "columns": MAX_HTML_TABLE_COLUMNS,
                    "span": MAX_HTML_TABLE_SPAN,
                },
            },
            "format": {
                "owner": "format.txt",
                "example": t("contract.table.format", lang),
                "header_example": t("contract.table.header_format", lang),
            },
        },
        "figure_formats": list(FIGURE_FORMATS),
        "exit_codes": {
            str(EXIT_OK): t("contract.exit.ok", lang),
            str(EXIT_ERROR): t("contract.exit.error", lang),
            str(EXIT_USAGE): t("contract.exit.usage", lang),
            str(EXIT_PDF_SKIPPED): t("contract.exit.pdf_skipped", lang),
        },
        # 这是 CLI 导出/校验 `--json` 的顶层键；`info --json`、MCP 与 Python 各有自己的信封。
        "cli_json_keys": list(RESULT_JSON_KEYS),
    }
