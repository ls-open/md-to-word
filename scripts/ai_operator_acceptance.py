#!/usr/bin/env python3
"""Offline black-box acceptance for the real AI-operator workflow.

Only public entry points are exercised: the md-to-word CLI, the Python API,
and (when installed) the MCP server. No network, Microsoft Word, or real LLM
is used. Every scenario runs in an isolated temporary workspace.

Repository environment::

    .venv/bin/python scripts/ai_operator_acceptance.py

Installed environment or explicit executable::

    python scripts/ai_operator_acceptance.py --cli /path/to/md-to-word
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib
import importlib.util
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import traceback
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from xml.etree import ElementTree


REPO_ROOT = Path(__file__).resolve().parents[1]
DIAGNOSTIC_KEYS = {"severity", "code", "message", "file", "line"}
GIT_ENV_OVERRIDES = (
    "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE",
)

RICH_MANUSCRIPT = """---
bibliography: refs.bib
csl: chinese-gb7714-2015-numeric.csl
crossref:
  eq-prefix: "式"
---

%% 文档标题 冻干制剂稳定性与工艺鲁棒性评估

# 一 结果与讨论

稳定性结果见表 1，动力学模型见 @eq-decay；样品制备方式沿用文献 [@smith2024] 的记录[^note]。

%% 表格题注 **表 1** 不同随访时点的稳定性指标

<table>
  <thead>
    <tr><th rowspan="2">指标</th><th colspan="2">试验组</th><th colspan="2">对照组</th></tr>
    <tr><th>均值</th><th>标准差</th><th>均值</th><th>标准差</th></tr>
  </thead>
  <tbody>
    <tr><td rowspan="2">**含量**<br>（%）</td><td>98.2</td><td>0.4</td><td>97.9</td><td>0.5</td></tr>
    <tr><td>97.6</td><td>0.6</td><td>97.1</td><td>0.7</td></tr>
  </tbody>
</table>

%% 表注 注：数据为三次独立重复的均值与标准差。

衰减模型如 @eq-decay 所示：

$$C_t = C_0 e^{-k t}$$ {#eq-decay}

行内代码中的 HTML 注释字面量 `<!-- keep as code -->` 必须保留。

```text
<!-- fenced comment remains literal -->
```

%% 参考文献标题 参考文献

[^note]: 脚注说明：样品编号由实验室信息管理系统生成。
"""

RICH_BIB = """@article{smith2024,
  author = {Smith, Jane and Doe, John},
  title = {Freeze-Dried Formulation Robustness},
  journal = {Journal of Pharmaceutical Testing},
  year = {2024},
  volume = {12},
  pages = {101--112}
}
"""

BAD_MANUSCRIPT = """---
bibliography: refs.bib
---

%% 文档标题 分层诊断样例

# 一 结果

引文 [@smith2024]。

<table>
<tr><td colspan="0">x</td></tr>
</table>

%% 参考文献标题 参考文献
"""

BAD_BIB = """@article{smith2024,
  author = {Smith, Jane},
  title = {A Study},
  journal = {Journal of Tests},
  year = {2024}
}
"""

SIMPLE_MANUSCRIPT = """%% 文档标题 多入口一致性验收

# 一 结果

同一份 Markdown 经不同入口导出后，应当得到相同的正文身份。
"""


class AcceptanceError(AssertionError):
    pass


class ScenarioSkipped(Exception):
    pass


@dataclass(frozen=True)
class Context:
    cli: Path
    module: Any
    cli_json_keys: tuple[str, ...]
    mcp_available: bool
    mcp_reason: str | None


def need(condition: bool, message: str) -> None:
    if not condition:
        raise AcceptanceError(message)


def clip(text: str, limit: int = 800) -> str:
    value = text.strip()
    return value if len(value) <= limit else value[:limit] + "…"


def run(argv: list[str | Path], *, cwd: Path | None = None, timeout: int = 90):
    env = os.environ.copy()
    for key in GIT_ENV_OVERRIDES:
        env.pop(key, None)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    rendered = [str(item) for item in argv]
    try:
        return subprocess.run(
            rendered,
            cwd=str(cwd) if cwd else None,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise AcceptanceError(f"找不到可执行文件：{rendered[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise AcceptanceError(f"命令超时（{timeout}s）：{' '.join(rendered)}") from exc


def json_object(proc, label: str) -> dict[str, Any]:
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    need(
        len(lines) == 1,
        f"{label}：stdout 应只有一行 JSON，实际 {len(lines)} 行；"
        f"stdout={clip(proc.stdout)!r} stderr={clip(proc.stderr)!r}",
    )
    try:
        payload = json.loads(lines[0])
    except json.JSONDecodeError as exc:
        raise AcceptanceError(f"{label}：stdout 不是合法 JSON：{clip(lines[0])!r}") from exc
    need(isinstance(payload, dict), f"{label}：JSON 顶层必须是对象")
    return payload


def cli_json(ctx: Context, args: list[str | Path], label: str, cwd: Path | None = None):
    proc = run([ctx.cli, *args], cwd=cwd)
    payload = json_object(proc, label)
    need(
        tuple(payload.keys()) == ctx.cli_json_keys,
        f"{label}：CLI JSON 键集/顺序与契约不一致；"
        f"期望 {ctx.cli_json_keys!r}，实际 {tuple(payload.keys())!r}",
    )
    need(
        payload.get("returncode") == proc.returncode,
        f"{label}：JSON returncode={payload.get('returncode')!r}，进程退出码={proc.returncode}",
    )
    return proc, payload


def as_diag(item: Any) -> dict[str, Any]:
    if isinstance(item, dict):
        return item
    if hasattr(item, "as_dict"):
        return item.as_dict()
    return {key: getattr(item, key, None) for key in DIAGNOSTIC_KEYS}


def check_layers(
    errors: list[str],
    warnings: list[str],
    messages: list[str] | None,
    diagnostics: list[Any],
    label: str,
) -> list[dict[str, Any]]:
    need(isinstance(errors, list) and isinstance(warnings, list), f"{label}：错误/提醒层不是列表")
    need(isinstance(diagnostics, list), f"{label}：diagnostics 不是列表")
    if messages is not None:
        need(isinstance(messages, list), f"{label}：messages 不是列表")
    normalized: list[dict[str, Any]] = []
    for index, raw in enumerate(diagnostics):
        item = as_diag(raw)
        need(set(item) == DIAGNOSTIC_KEYS, f"{label}：diagnostics[{index}] 键集异常：{sorted(item)}")
        need(item["severity"] in {"error", "warning"}, f"{label}：非法 severity={item['severity']!r}")
        need(isinstance(item["code"], str) and item["code"].strip(), f"{label}：诊断缺少 code")
        need(isinstance(item["message"], str) and item["message"].strip(), f"{label}：诊断缺少 message")
        if item["severity"] == "error":
            need(item["message"] in errors, f"{label}：错误诊断未进入 errors：{item['code']}")
        else:
            need(item["message"] in warnings, f"{label}：提醒诊断未进入 warnings：{item['code']}")
            need(messages is None or item["message"] in messages, f"{label}：提醒未进入 messages：{item['code']}")
        normalized.append(item)
    warning_messages = {item["message"] for item in normalized if item["severity"] == "warning"}
    unbacked = [message for message in warnings if message not in warning_messages]
    need(not unbacked, f"{label}：warnings 没有结构化诊断：{unbacked!r}")
    return normalized


def result_layers(payload: dict[str, Any], label: str) -> list[dict[str, Any]]:
    return check_layers(
        payload["errors"], payload["warnings"], payload["messages"], payload["diagnostics"], label
    )


def diag_signature(items: list[dict[str, Any]]) -> set[tuple[str, str, int | None]]:
    return {(item["severity"], item["code"], item["line"]) for item in items}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_package() -> tuple[Any, bool]:
    try:
        return importlib.import_module("md_to_word"), False
    except ModuleNotFoundError as exc:
        if exc.name != "md_to_word":
            raise
        source = REPO_ROOT / "src"
        if not (source / "md_to_word").is_dir():
            raise
        sys.path.insert(0, str(source))
        return importlib.import_module("md_to_word"), True


def resolve_command(value: str) -> Path | None:
    path = Path(value).expanduser()
    if path.is_file():
        return path.resolve()
    found = shutil.which(value)
    return Path(found).resolve() if found else None


def find_cli(explicit: str | None, imported_from_repo: bool) -> Path:
    if explicit or os.environ.get("MD_TO_WORD_CLI"):
        value = explicit or os.environ["MD_TO_WORD_CLI"]
        found = resolve_command(value)
        need(found is not None, f"指定的 md-to-word 不存在：{value}")
        return found  # type: ignore[return-value]
    same_env = shutil.which("md-to-word", path=str(Path(sys.executable).parent))
    repo_bins = [
        REPO_ROOT / ".venv" / "bin" / "md-to-word",
        REPO_ROOT / ".venv" / "Scripts" / "md-to-word.exe",
    ]
    candidates: list[Path] = []
    if same_env:
        candidates.append(Path(same_env))
    if imported_from_repo:
        candidates.extend(repo_bins)
    path_cli = shutil.which("md-to-word")
    if path_cli:
        candidates.append(Path(path_cli))
    candidates.extend(repo_bins)
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise AcceptanceError(
        "找不到 md-to-word CLI。请激活已安装环境，或用 --cli / MD_TO_WORD_CLI 指定。"
    )


def mcp_call(tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    async def invoke():
        from md_to_word.mcp.server import create_mcp_server

        result = await create_mcp_server().call_tool(tool, arguments)
        return (
            bool(getattr(result, "is_error", False)),
            getattr(result, "structured_content", None),
            str(getattr(result, "content", "")),
        )

    is_error, structured, content = asyncio.run(invoke())
    need(not is_error, f"MCP {tool} 返回 ToolError：{clip(content)}")
    need(isinstance(structured, dict), f"MCP {tool} 没有返回结构化对象")
    return structured  # type: ignore[return-value]


def write_rich(directory: Path) -> Path:
    manuscript = directory / "paper.md"
    manuscript.write_text(RICH_MANUSCRIPT, encoding="utf-8")
    (directory / "refs.bib").write_text(RICH_BIB, encoding="utf-8")
    return manuscript


def write_bad(directory: Path) -> tuple[Path, int]:
    manuscript = directory / "bad.md"
    manuscript.write_text(BAD_MANUSCRIPT, encoding="utf-8")
    (directory / "refs.bib").write_text(BAD_BIB, encoding="utf-8")
    line = next(
        number for number, text in enumerate(BAD_MANUSCRIPT.splitlines(), 1) if 'colspan="0"' in text
    )
    return manuscript, line


def write_simple(directory: Path, name: str = "paper.md") -> Path:
    path = directory / name
    path.write_text(SIMPLE_MANUSCRIPT, encoding="utf-8")
    return path


def inspect_rich_docx(path: Path) -> dict[str, Any]:
    need(zipfile.is_zipfile(path), f"产物不是 DOCX/ZIP：{path}")
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        need("word/document.xml" in names, f"DOCX 缺少 document.xml：{path}")
        document = ElementTree.fromstring(archive.read("word/document.xml"))
        local = [element.tag.rsplit("}", 1)[-1] for element in document.iter()]
        text = "".join(document.itertext())
        foot_text, foot_local = "", []
        if "word/footnotes.xml" in names:
            footnotes = ElementTree.fromstring(archive.read("word/footnotes.xml"))
            foot_local = [element.tag.rsplit("}", 1)[-1] for element in footnotes.iter()]
            foot_text = "".join(footnotes.itertext())
    return {
        "text": text, "foot_text": foot_text, "grid": local.count("gridSpan"),
        "vmerge": local.count("vMerge"), "math": local.count("oMath"),
        "foot_ref": local.count("footnoteReference"), "foot_count": foot_local.count("footnote"),
        "has_foot_part": "word/footnotes.xml" in names,
    }


def assert_rich_docx(path: Path, label: str) -> None:
    info = inspect_rich_docx(path)
    text = info["text"]
    lower = text.lower()
    need(info["grid"] >= 2, f"{label}：合并表头没有原生 gridSpan")
    need(info["vmerge"] >= 2, f"{label}：纵向合并没有原生 vMerge")
    need(info["math"] >= 1, f"{label}：公式没有写成原生 OMML")
    need(info["has_foot_part"] and info["foot_count"] >= 1 and info["foot_ref"] >= 1, f"{label}：脚注结构缺失")
    need("样品编号由实验室信息管理系统生成" in info["foot_text"], f"{label}：脚注正文丢失")
    need("<!-- keep as code -->" in text, f"{label}：行内代码中的 HTML 注释字面量被误删")
    need("<!-- fenced comment remains literal -->" in text, f"{label}：围栏代码中的注释字面量被误删")
    need("@eq-decay" not in text and "式" in text, f"{label}：公式交叉引用未解析")
    need(
        "@smith2024" not in lower and "smith" in lower and "freeze" in lower and "robustness" in lower,
        f"{label}：CSL 引文或参考文献没有正确生成",
    )


def scenario_multi_template(workspace: Path, ctx: Context) -> str:
    manuscript = write_rich(workspace)
    seed = workspace / "template-seed"
    init = run([ctx.cli, "init", seed, "--preset", "zh-academic"], cwd=workspace)
    need(init.returncode == 0, f"init 失败：{clip(init.stdout + init.stderr)}")
    custom_format = seed / "format.txt"
    need(custom_format.is_file(), "init 没有生成 template-seed/format.txt")

    academic, report, repeat = (workspace / name for name in ("academic.docx", "report.docx", "academic-repeat.docx"))
    plan = [
        ("自定义格式 #1", [manuscript, "-f", custom_format, "-o", academic, "--json"], "file:"),
        ("zh-report", [manuscript, "--preset", "zh-report", "-o", report, "--json"], "preset:zh-report"),
        ("自定义格式 #2", [manuscript, "-f", custom_format, "-o", repeat, "--json"], "file:"),
    ]
    for label, args, prefix in plan:
        _, payload = cli_json(ctx, args, f"多模板导出 {label}", workspace)
        need(payload["ok"] is True and payload["returncode"] == 0, f"{label} 导出失败：{payload['errors']}")
        result_layers(payload, f"{label} 分层输出")
        need(payload["format_source"].startswith(prefix), f"{label} 格式来源异常：{payload['format_source']!r}")
        need(Path(payload["output"]).resolve().is_file(), f"{label} 没有生成输出文件")

    first = ctx.module.read_export_info(academic)
    second = ctx.module.read_export_info(report)
    repeated = ctx.module.read_export_info(repeat)
    need(first["format"]["kind"] == "file", "自定义格式未记录为 file")
    need(second["format"].get("kind") == "preset" and second["format"].get("id") == "zh-report", "zh-report 格式记录异常")
    need(first["build_id"] == repeated["build_id"], "同一 Markdown + 同一格式重复导出时 build_id 发生变化")
    need(first["build_id"] != second["build_id"], "切换模板后 build_id 未变化")
    assert_rich_docx(academic, "自定义中文学术格式")
    assert_rich_docx(report, "zh-report 格式")
    return (
        "同一稿件 3 次导出；同格式 build_id 稳定、不同模板可区分；"
        "HTML 合并表、脚注、OMML 公式、CSL 引文与注释字面量均保真"
    )


def scenario_layered_diagnostics(workspace: Path, ctx: Context) -> str:
    bad, bad_line = write_bad(workspace)
    proc, payload = cli_json(
        ctx, [bad, "--validate-only", "--preset", "zh-academic", "--json"], "CLI validate", workspace
    )
    need(proc.returncode == 1 and payload["ok"] is False, "CLI validate 失败退出码/ok 异常")
    need(payload["output"] is None, "validate-only 不应报告输出文件")
    cli_diags = result_layers(payload, "CLI validate")
    table = [d for d in cli_diags if d["severity"] == "error" and d["code"] == "gate.table.html"]
    warn = [d for d in cli_diags if d["severity"] == "warning" and d["code"] == "gate.csl.default"]
    need(len(table) == 1 and table[0]["line"] == bad_line, f"缺少正确的 gate.table.html@{bad_line}")
    need(len(warn) == 1 and payload["errors"] and payload["warnings"], "错误/提醒没有同时进入分层输出")

    human = run([ctx.cli, bad, "--validate-only", "--preset", "zh-academic"], cwd=workspace)
    need(human.returncode == 1, "人类可读 validate-only 退出码应为 1")
    need(table[0]["message"] in human.stderr, "人类可读模式没有把阻断错误送到 stderr")
    need(warn[0]["message"] in human.stdout, "人类可读模式没有把提醒送到 stdout")

    py = ctx.module.validate(bad, preset="zh-academic")
    py_diags = check_layers(py.errors, py.warnings, py.messages, py.diagnostics, "Python validate")
    need(py.returncode == 1 and not py.ok, "Python validate 漏报失败")
    need(diag_signature(py_diags) == diag_signature(cli_diags), "CLI 与 Python 的 validate 诊断不一致")

    mcp_note = "，MCP 不可用已跳过"
    if ctx.mcp_available:
        mcp = mcp_call(
            "validate_manuscript",
            {"manuscript_path": str(bad), "preset": "zh-academic"},
        )
        need(mcp["valid"] is False and mcp["returncode"] == 1, "MCP validate 漏报失败")
        need(mcp["format_source"] == "preset:zh-academic", "MCP validate 格式来源异常")
        mcp_diags = check_layers(mcp["errors"], mcp["warnings"], None, mcp["diagnostics"], "MCP validate")
        need(diag_signature(mcp_diags) == diag_signature(cli_diags), "CLI 与 MCP 的 validate 诊断不一致")
        mcp_note = "，MCP 诊断一致"
    return (
        "人类可读输出按警告/错误分流，CLI JSON 单行且键序稳定；"
        f"CLI/Python 均返回 gate.table.html@{bad_line} 与 gate.csl.default{mcp_note}"
    )


def scenario_failure_preserves_output(workspace: Path, ctx: Context) -> str:
    manuscript = write_simple(workspace, "manuscript.md")
    target = workspace / "stable.docx"
    _, first = cli_json(
        ctx, [manuscript, "--preset", "zh-academic", "-o", target, "--json"], "首次导出", workspace
    )
    need(first["ok"] is True and target.is_file(), "无法先创建旧产物")
    old_bytes = target.read_bytes()
    old_info = ctx.module.read_export_info(target)

    invalid = '# 一 结果\n\n<table>\n<tr><td colspan="0">x</td></tr>\n</table>\n'
    manuscript.write_text(invalid, encoding="utf-8")
    bad_line = next(n for n, line in enumerate(invalid.splitlines(), 1) if 'colspan="0"' in line)
    proc, failed = cli_json(
        ctx, [manuscript, "--preset", "zh-academic", "-o", target, "--json"], "失败重导出", workspace
    )
    need(proc.returncode != 0 and failed["ok"] is False and failed["output"] is None, "失败结果仍指向旧产物")
    diagnostics = result_layers(failed, "失败重导出")
    need(target.is_file() and target.read_bytes() == old_bytes, "失败重导出改动了旧产物")
    need(ctx.module.read_export_info(target) == old_info, "旧产物的导出信息发生了变化")
    table = next((d for d in diagnostics if d["code"] == "gate.table.html"), None)
    stale = next((d for d in diagnostics if d["code"] == "pipeline.stale_output"), None)
    need(table is not None and table["severity"] == "error" and table["line"] == bad_line, "失败诊断缺少正确行号")
    need(stale is not None and stale["severity"] == "warning", "旧产物仍在时必须返回 pipeline.stale_output")
    need(stale["message"] in failed["warnings"], "旧产物提醒未进入 warnings 层")
    return (
        f"无效输入在第 {bad_line} 行被阻断，稳定错误与旧产物提醒分层返回；"
        "目标文件字节和导出信息均保持不变"
    )


def scenario_entrances_and_info(workspace: Path, ctx: Context) -> str:
    manuscript = write_simple(workspace)
    cli_out, py_out, mcp_out = (workspace / name for name in ("cli.docx", "python.docx", "mcp.docx"))
    _, cli_payload = cli_json(
        ctx, [manuscript, "--preset", "zh-academic", "-o", cli_out, "--json"], "CLI 导出", workspace
    )
    need(cli_payload["ok"] is True, f"CLI 导出失败：{cli_payload['errors']}")
    result_layers(cli_payload, "CLI 导出")

    py = ctx.module.export(manuscript, py_out, preset="zh-academic")
    need(py.returncode == 0 and py.ok, f"Python 导出失败：{py.errors}")
    need(Path(py.output_docx).resolve() == py_out.resolve(), "Python 输出路径异常")
    check_layers(py.errors, py.warnings, py.messages, py.diagnostics, "Python 导出")

    outputs = [cli_out, py_out]
    mcp_note = "（MCP 不可用，已跳过）"
    if ctx.mcp_available:
        mcp = mcp_call(
            "compile_markdown",
            {
                "manuscript_path": str(manuscript),
                "output_path": str(mcp_out),
                "preset": "zh-academic",
            },
        )
        need(mcp["success"] is True and mcp["returncode"] == 0, f"MCP 导出失败：{mcp['errors']}")
        need(mcp["format_source"] == "preset:zh-academic", "MCP 格式来源异常")
        need(mcp["file_size_bytes"] == mcp_out.stat().st_size, "MCP 文件大小与实际产物不一致")
        need(Path(mcp["output_docx"]).resolve() == mcp_out.resolve(), "MCP 输出路径异常")
        check_layers(mcp["errors"], mcp["warnings"], mcp["messages"], mcp["diagnostics"], "MCP 导出")
        outputs.append(mcp_out)
        mcp_note = " + MCP"

    records = [ctx.module.read_export_info(path) for path in outputs]
    for path, record in zip(outputs, records):
        need(path.is_file(), f"入口未生成输出：{path}")
        need(record["build_id"].startswith("sha256:") and record["doc_lang"] == "zh", "导出信息字段异常")
        need(record["vcs"] is None, "临时无 Git 工作区不应记录 vcs")
    need(len({record["build_id"] for record in records}) == 1, "CLI/Python/MCP 的 build_id 不一致")

    proc = run([ctx.cli, "info", cli_out, "--json"], cwd=workspace)
    need(proc.returncode == 0, f"CLI info 失败：{clip(proc.stderr)}")
    info = json_object(proc, "CLI info")
    expected_hash = "sha256:" + sha256(cli_out)
    need(info.get("ok") is True and info.get("file_sha256") == expected_hash, "CLI info 成功标记/哈希异常")
    need(Path(info["file"]).resolve() == cli_out.resolve(), "CLI info 文件路径异常")
    cli_record = {k: v for k, v in info.items() if k not in {"ok", "file", "file_sha256"}}
    py_record = ctx.module.read_export_info(cli_out)
    need(cli_record == py_record, "CLI info 与 Python read_export_info 不一致")
    if ctx.mcp_available:
        mcp_info = mcp_call("read_export_info", {"docx_path": str(cli_out)})
        need(mcp_info.get("ok") is True and mcp_info.get("file_sha256") == expected_hash, "MCP info 异常")
        need(Path(mcp_info["path"]).resolve() == cli_out.resolve() and mcp_info.get("error") is None, "MCP info 路径/错误字段异常")
        need(mcp_info.get("record") == py_record, "MCP read_export_info 与 Python 不一致")
    return (
        f"CLI{mcp_note} 与 Python 导出 build_id 一致且 vcs=null；"
        "CLI info、Python/MCP read_export_info 读回同一记录与文件哈希"
    )


def git(repo: Path, *args: str) -> str:
    proc = run(["git", "-C", repo, *args], cwd=repo, timeout=20)
    need(proc.returncode == 0, f"git {' '.join(args)} 失败：{clip(proc.stdout + proc.stderr)}")
    return proc.stdout.strip()


def scenario_git_repository(workspace: Path, ctx: Context) -> str:
    if shutil.which("git") is None:
        raise ScenarioSkipped("本机未安装 git，跳过有 Git 分支")
    repo = workspace / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.name", "Sensitive Author")
    git(repo, "config", "user.email", "secret@example.invalid")
    manuscript = write_simple(repo)
    git(repo, "add", "paper.md")
    git(repo, "commit", "-q", "-m", "CONFIDENTIAL REVIEWER SUBJECT")
    head = git(repo, "rev-parse", "HEAD")

    clean_out = repo / "clean.docx"
    _, clean_payload = cli_json(
        ctx, ["paper.md", "--preset", "zh-academic", "-o", "clean.docx", "--json"], "Git 干净导出", repo
    )
    need(clean_payload["ok"] is True, f"Git 干净状态导出失败：{clean_payload['errors']}")
    result_layers(clean_payload, "Git 干净导出")
    clean_record = ctx.module.read_export_info(clean_out)
    need(
        clean_record["vcs"] == {"type": "git", "commit": head, "inputs_captured": True},
        f"干净提交 vcs 记录异常：{clean_record['vcs']!r}",
    )
    secrets = (b"CONFIDENTIAL REVIEWER SUBJECT", b"Sensitive Author", b"secret@example.invalid")
    with zipfile.ZipFile(clean_out) as archive:
        for name in archive.namelist():
            data = archive.read(name)
            for secret in secrets:
                need(secret not in data, f"DOCX 成员 {name} 泄漏敏感 Git 信息 {secret.decode()!r}")

    manuscript.write_text(manuscript.read_text(encoding="utf-8") + "\n未提交修订。\n", encoding="utf-8")
    dirty_out = repo / "dirty.docx"
    _, dirty_payload = cli_json(
        ctx, ["paper.md", "--preset", "zh-academic", "-o", "dirty.docx", "--json"], "Git 未提交导出", repo
    )
    need(dirty_payload["ok"] is True, "未提交输入不应阻断导出")
    dirty_diags = result_layers(dirty_payload, "Git 未提交导出")
    need(
        any(d["severity"] == "warning" and d["code"] == "pipeline.git_inputs_incomplete" for d in dirty_diags),
        "未提交输入没有给出 pipeline.git_inputs_incomplete 提醒",
    )
    dirty_record = ctx.module.read_export_info(dirty_out)
    need(
        dirty_record["vcs"] == {"type": "git", "commit": head, "inputs_captured": False},
        f"未提交导出 vcs 记录异常：{dirty_record['vcs']!r}",
    )
    need(dirty_record["build_id"] != clean_record["build_id"], "内容改变后 build_id 未变化")
    proc = run([ctx.cli, "info", dirty_out, "--json"], cwd=repo)
    need(proc.returncode == 0, f"Git 状态 CLI info 失败：{clip(proc.stderr)}")
    cli_info = json_object(proc, "Git 状态 CLI info")
    need(cli_info.get("ok") is True and cli_info.get("vcs") == dirty_record["vcs"], "Git 状态 CLI info 异常")

    # 真实论文不会只交付一次：提交本轮修订后再次导出，两次交付各自可追溯，旧成品保持不动。
    manuscript.write_text(
        manuscript.read_text(encoding="utf-8") + "\n第二轮审稿修订。\n", encoding="utf-8"
    )
    git(repo, "add", "paper.md")
    git(repo, "commit", "-q", "-m", "SECOND CONFIDENTIAL REVISION")
    next_head = git(repo, "rev-parse", "HEAD")
    next_out = repo / "clean-v2.docx"
    _, next_payload = cli_json(
        ctx, ["paper.md", "--preset", "zh-academic", "-o", "clean-v2.docx", "--json"],
        "Git 第二次交付", repo,
    )
    need(next_payload["ok"] is True, f"第二次交付失败：{next_payload['errors']}")
    result_layers(next_payload, "Git 第二次交付")
    next_record = ctx.module.read_export_info(next_out)
    need(
        next_record["vcs"] == {
            "type": "git", "commit": next_head, "inputs_captured": True,
        },
        f"第二次交付 vcs 记录异常：{next_record['vcs']!r}",
    )
    need(next_head != head and next_record["build_id"] != clean_record["build_id"],
         "提交修订后第二次交付仍沿用旧提交或旧构建标识")
    need(ctx.module.read_export_info(clean_out) == clean_record and clean_out.is_file(),
         "第二次交付改动了第一次交付及其导出记录")
    with zipfile.ZipFile(next_out) as archive:
        for name in archive.namelist():
            data = archive.read(name)
            for secret in (*secrets, b"SECOND CONFIDENTIAL REVISION"):
                need(secret not in data, f"第二次交付成员 {name} 泄漏敏感修订信息")
    return (
        f"干净提交 {head[:10]} 记录为 inputs_captured=true，且不泄漏提交标题/作者/邮箱；"
        "未提交输入仍可导出并标记 inputs_captured=false；再次提交修订后的第二次交付独立可追溯"
    )


def build_context(args: argparse.Namespace) -> Context:
    module, from_repo = load_package()
    cli = find_cli(args.cli, from_repo)
    version_proc = run([cli, "--version"], timeout=20)
    need(version_proc.returncode == 0, f"CLI --version 失败：{clip(version_proc.stderr)}")
    version_text = version_proc.stdout.strip()
    need(
        str(module.__version__) in version_text,
        f"CLI 与 Python 包版本不一致：CLI={version_text!r}，Python={module.__version__!r}；"
        "请使用匹配的解释器，或用 --cli 指定。",
    )
    contract_proc = run([cli, "--contract", "--json"], timeout=30)
    need(contract_proc.returncode == 0, f"CLI contract 失败：{clip(contract_proc.stderr)}")
    contract = json_object(contract_proc, "CLI contract")
    need(contract.get("version") == module.__version__, "契约版本与 Python 包不一致")
    keys = contract.get("cli_json_keys")
    need(
        isinstance(keys, list) and bool(keys) and all(isinstance(k, str) for k in keys),
        "契约缺少 cli_json_keys（已安装 CLI 可能不是当前版本）",
    )
    try:
        mcp_available = importlib.util.find_spec("mcp") is not None
        mcp_reason = None if mcp_available else "可选依赖 mcp 未安装"
    except (ImportError, ValueError) as exc:
        mcp_available, mcp_reason = False, f"无法检查可选依赖 mcp：{exc}"
    return Context(cli, module, tuple(keys), mcp_available, mcp_reason)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        except (AttributeError, ValueError, OSError):
            pass
    parser = argparse.ArgumentParser(description="Offline black-box AI-operator acceptance for md-to-word.")
    parser.add_argument("--cli", help="md-to-word executable path/name")
    parser.add_argument("--keep-temp", action="store_true", help="Keep the temporary workspace")
    args = parser.parse_args(argv)
    try:
        ctx = build_context(args)
    except Exception as exc:
        print(f"[FAIL] 环境准备: {type(exc).__name__}: {exc}")
        return 1

    # 场景结果使用结构化返回值；Python/MCP 内部 INFO 日志不应打断结果行。
    logging.getLogger("md2word").setLevel(logging.WARNING)
    print("md-to-word AI operator acceptance (offline, black-box)")
    print(f"  CLI      : {ctx.cli}")
    print(f"  Python   : {ctx.module.__version__} ({ctx.module.__file__})")
    print("  MCP      : available" if ctx.mcp_available else f"  MCP      : unavailable ({ctx.mcp_reason})")
    root = Path(tempfile.mkdtemp(prefix="md-to-word-ai-accept."))
    print(f"  Temp     : {root}")

    scenarios: list[tuple[str, Callable[[Path, Context], str]]] = [
        ("同一 Markdown 多模板重复导出与罕见格式", scenario_multi_template),
        ("分层输出与结构化诊断", scenario_layered_diagnostics),
        ("失败不破坏旧产物", scenario_failure_preserves_output),
        ("CLI + Python + MCP 与 info 读回", scenario_entrances_and_info),
        ("Git 仓库：干净提交与未提交输入", scenario_git_repository),
    ]
    passed = skipped = failed = 0
    try:
        for index, (name, function) in enumerate(scenarios, 1):
            workspace = root / f"scenario-{index:02d}"
            workspace.mkdir()
            try:
                detail = function(workspace, ctx)
            except ScenarioSkipped as exc:
                skipped += 1
                print(f"[SKIP] {name}: {exc}")
            except Exception as exc:
                failed += 1
                print(f"[FAIL] {name}: {type(exc).__name__}: {exc}")
                if not isinstance(exc, AcceptanceError):
                    for line in traceback.format_exc(limit=4).strip().splitlines():
                        print(f"       {line}")
            else:
                passed += 1
                print(f"[PASS] {name}: {detail}")
    finally:
        if args.keep_temp:
            print(f"临时验收目录已保留：{root}")
        else:
            shutil.rmtree(root, ignore_errors=True)
    print(f"\n结果：{passed} passed, {skipped} skipped, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
