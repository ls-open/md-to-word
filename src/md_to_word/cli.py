"""md_to_word.cli — 跨平台命令行交互入口。"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path

from md_to_word import __version__
from md_to_word.contract import contract_payload, style_names
from md_to_word.diagnostics import Diagnostic
from md_to_word.export_meta import ExportInfoError, file_sha256, read_export_info
from md_to_word.i18n import SUPPORTED, resolve_lang, t
from md_to_word.pipeline import (
    ExportOptions,
    ExportResult,
    run_export_pipeline,
    run_validation,
)
from md_to_word.status import EXIT_ERROR, EXIT_OK, EXIT_PDF_SKIPPED, EXIT_USAGE
from md_to_word.utils.skill_utils import configure_logging
from md_to_word.utils.textio import TextDecodeError, read_text_file


def _message_lang(argv: list[str]) -> str:
    """先粗读一遍参数，按稿件语种决定帮助文本用哪国话。

    只为把 `--help` 说清楚：完整解析还是交给 `build_parser`。读不到稿件时按项目
    主语言中文处理。
    """
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("input", nargs="?")
    # 与 build_parser 的取值选项保持一致：否则 `-o out.docx paper.md` 里的
    # `out.docx` 会被 parse_known_args 当成位置参数 input，语言也跟着认错文件。
    pre.add_argument("-o", "--output")
    pre.add_argument("-f", "--format", dest="format_path")
    pre.add_argument("--preset")
    pre.add_argument("--base-template", dest="base_template")
    pre.add_argument("--keep-until", dest="keep_until")
    pre.add_argument("--cover-sections", dest="cover_sections")
    pre.add_argument("--lang", default="auto")
    known, _ = pre.parse_known_args(argv)
    text = ""
    if known.input and Path(known.input).is_file():
        try:
            text, _ = read_text_file(known.input)
        except (OSError, TextDecodeError):
            text = ""
    override = None if known.lang == "auto" else known.lang
    return resolve_lang(text, override) if text else (override if override in SUPPORTED else "zh")


def _style_names(ascii_only: bool) -> list[str]:
    """速查表里的样式名；词表来自 `contract.style_names`，不在这里再维护一份。"""
    return style_names(ascii_only)


def contract_cheatsheet(lang: str = "zh") -> str:
    """稿件契约速查 + 手册与预设的真实路径。

    给「只装了包、手上没有任何文档」的调用方一个自足入口：一份够用的速查，加上
    去哪儿读全部内容、去哪儿拿一份现成的要求文件。路径从安装位置现算，不写死。
    """
    from md_to_word.config import resolve_preset_path
    from md_to_word.model.html_table import HTML_TABLE_EXAMPLE, HTML_TABLE_EXAMPLE_EN
    from md_to_word.spec.presets import list_available_presets

    # 手册按语言各一份：中文版 manual.md，英文版 manual_en.md。两份都随包发布。
    resources = Path(__file__).resolve().parent / "resources"
    manual = resources / ("manual_en.md" if lang == "en" else "manual.md")
    # 英文 guide 与技能入口 SKILL.md 是同一份流程（tests/test_resource_sync.py 盯着两者
    # 不许分叉）；中文读者拿 guide_zh.md——把人指到英文文档等于让他自己想办法。
    guide = resources / ("guide_zh.md" if lang == "zh" else "guide.md")
    # 名单来自预设目录，不手写：加了第五个预设，这里自动出现。
    # 英文预设排在最后——这是中文速查，先给中文稿的选项。
    names = sorted(list_available_presets(), key=lambda n: (n.startswith("en-"), n))
    presets = "\n".join(
        f"  {name:<15} {resolve_preset_path(name)}" for name in names
    )
    if lang == "en":
        table_format = t("contract.table.format", lang)
        return f"""A manuscript = plain Markdown + three conventions
===============================================

1. Headings: # / ## / … / ###### (at most six levels), consecutive levels, never skipped.
2. One line is one paragraph. To style a paragraph, start the line with
   `%% Style Name content` (no closing fence):
       %% Abstract-Title Abstract
       %% Abstract This paper proposes ...
       %% Table-Caption **Table 1** Comparison of methods
       %% Image-Caption Figure 1 System overview
3. A numbered equation is `$$formula$$ {{#eq-label}}`, referred to as `@eq-label`.
   Citations are `[@key]`, with `bibliography: refs.bib` and `csl: apa.csl` in the YAML.

Ordinary tables use Markdown pipes. Only when cells must be merged, replace that whole table with
this strict HTML table syntax (tags `table/thead/tbody/tr/th/td/br`; attributes only `rowspan` and
`colspan` on th/td). `--contract --json` exposes the same closed set and limits.

{HTML_TABLE_EXAMPLE_EN}

HTML expresses table structure only. Set borders, cell vertical alignment, padding, space after
and no-row-split in the format file's `Table:` row, for example:
`{table_format}`

A break inside one paragraph: end the line with a backslash or two spaces (otherwise every
line is its own paragraph).

Block markers (one per line, blank lines around): `{{{{< pagebreak >}}}}`, `{{{{< toc 2 >}}}}`,
`{{{{< section body >}}}}`.

Check without writing a file: `md-to-word manuscript.md --validate-only`.

Style names (a wrong name stops the export with a line number):
{', '.join(_style_names(ascii_only=True))}

These are valid style names; a preset declares only the styles that fit its template. If pre-flight
reports a missing style, add that style row to format.txt.

Format: without -f only a file named exactly `format.txt` beside the manuscript is
used, otherwise the built-in preset chosen by the manuscript's language (zh-academic for Chinese,
en-nature otherwise). One style per line, for example
`Body-Text: Times New Roman 12pt not-bold not-italic justify line-spacing 1.5 space-before 0pt space-after 0pt indent 0`.
Starting from a preset is recommended: copy the file below next to the manuscript and change only the lines you need.

Getting-started guide (identical to SKILL.md at the skill entry; one copy suffices): {guide}
Manual (full vocabulary, YAML keys, equation numbering, CSL inventory, limits,
and §9 for theses: cover, front matter, sections, `--base-template`): {manual}
Built-in presets:
{presets}
Inspect an exported Word file: md-to-word info manuscript.docx [--json]
Machine-readable contract (for agents): md-to-word --contract --json
"""
    table_format = t("contract.table.format", lang)
    return f"""稿件 = 普通 Markdown + 三条约定
================================

1. 标题用 # / ## / … / ######（最多六级），层级连续不跳级。
2. 一行一段；要给某一段指定样式，在行首写 `%% 样式名 内容`（一行即一段，没有闭合符号）：
       %% 摘要标题 摘要
       %% 摘要 本文提出……
       %% 表格题注 **表 1** 各方案对照
       %% 图片题注 图 1 系统架构
3. 带编号公式写 `$$公式$$ {{#eq-标签}}`，正文用 `@eq-标签` 引用。
   文献用 `[@key]`，在 YAML 里写 `bibliography: refs.bib` 与 `csl: apa.csl`。

普通表格用 Markdown 管道表。确有合并单元格需求时，才把整张表换成下面这种严格限定的 HTML
表格（标签只认 `table/thead/tbody/tr/th/td/br`，属性只认 `th/td` 上的 `rowspan` / `colspan`）。
`--contract --json` 给出同一份封闭标签、属性与上限。

{HTML_TABLE_EXAMPLE}

HTML 只表达表格结构；边框、单元格垂直对齐、内边距、表后间距和行不跨页写在 format.txt 的
`表格：` 行，例如：`{table_format}`

同一段落内换行：行尾写一个 `\\` 或两个空格（不写标记时，每一行各自成段）。

块级标记（独占一行，前后留空行）：`{{{{< pagebreak >}}}}`、`{{{{< toc 2 >}}}}`、
`{{{{< section 正文 >}}}}`。

只检查不导出：`md-to-word 稿件.md --validate-only`。

样式名（写错会带行号报错）：{'、'.join(_style_names(ascii_only=False))}

以上都是合法样式名；内置预设只声明适合自身版式的样式。预检提示缺少某个样式时，把对应样式行补进 format.txt 即可。

格式要求：不传 -f 时只认同目录的 format.txt，没有则用内置预设（按稿件语种：中文 zh-academic、其他 en-nature），
每一行一种样式，如 `正文：宋体/Times New Roman 小四 不加粗 不倾斜 两端对齐 行距1.5倍 段前0磅 段后0磅 首行缩进2字符`。
推荐从预设起步：将下面那份复制到稿件旁，仅修改需要的行。

中文速览（与 `--guide` 同文）：{guide}
手册（完整词表、YAML、公式编号、CSL 清单、能力边界；前置封面/多节页码与 `--base-template` 看 §9）：{manual}
内置预设：
{presets}
读取成品的导出时间、格式与 Git 信息：md-to-word info 稿件.docx [--json]
机器可读契约（给 Agent）：md-to-word --contract --json
"""


def contract_json(lang: str = "zh") -> str:
    """`--contract --json`：给 Agent 的一屏结构化契约。"""
    return json.dumps(contract_payload(lang), ensure_ascii=False)


def guide_document(lang: str = "zh") -> str:
    """入门文档。

    中文给中文速览（`guide_zh.md`）：英文那份是写给 AI Agent 的执行顺序，中文用户读它
    只会得到一份看不懂的流程。英文仍然是 `guide.md`——它与技能入口 `SKILL.md` 同一份
    正文，测试盯着两者不许分叉。
    """
    resources = Path(__file__).resolve().parent / "resources"
    if lang == "zh":
        text = (resources / "guide_zh.md").read_text(encoding="utf-8")
        return text + f"\n---\n\n中文细则见手册：{resources / 'manual.md'}\n"
    return (resources / "guide.md").read_text(encoding="utf-8")


def _non_negative_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(text) from exc
    if value < 0:
        raise argparse.ArgumentTypeError(text)
    return value


def build_parser(lang: str = "zh") -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="md-to-word",
        description=t("cli.description", lang),
        epilog=t("cli.epilog", lang),
        # 反参自己带换行：让 argparse 原样输出，别把两行压成一行
        formatter_class=argparse.RawDescriptionHelpFormatter,
        add_help=False,
    )
    parser.add_argument("-h", "--help", action="help", help=t("cli.help", lang))
    parser.add_argument("input", nargs="?", help=t("cli.input", lang))
    parser.add_argument("-o", "--output", help=t("cli.output", lang))
    parser.add_argument("-f", "--format", dest="format_path", help=t("cli.format", lang))
    parser.add_argument("--preset", help=t("cli.preset", lang))
    parser.add_argument("--base-template", dest="base_template", help=t("cli.base", lang))
    parser.add_argument(
        "--keep-until",
        dest="keep_until",
        default="",
        help=t("cli.keep_until", lang),
    )
    parser.add_argument(
        "--cover-sections",
        dest="cover_sections",
        type=_non_negative_int,
        default=0,
        help=t("cli.cover_sections", lang),
    )
    parser.add_argument("--lang", choices=["auto", *SUPPORTED], default="auto", help=t("cli.lang", lang))
    parser.add_argument(
        "--validate-only",
        dest="validate_only",
        action="store_true",
        help=t("cli.validate_only", lang),
    )
    parser.add_argument(
        "--blind-review",
        dest="blind_review",
        action="store_true",
        help=t("cli.blind_review", lang),
    )
    parser.add_argument("--no-check", action="store_true", help=t("cli.no_check", lang))
    parser.add_argument("--pdf", action="store_true", help=t("cli.pdf", lang))
    parser.add_argument("-v", "--verbose", action="store_true", help=t("cli.verbose", lang))
    parser.add_argument("--contract", action="store_true", help=t("cli.contract", lang))
    parser.add_argument("--json", dest="as_json", action="store_true", help=t("cli.json", lang))
    parser.add_argument("--guide", action="store_true", help=t("cli.guide", lang))
    parser.add_argument(
        "--version",
        action="version",
        version=f"md-to-word {__version__}",
        help=t("cli.version", lang),
    )
    return parser


def _run_init(args: list[str], lang: str) -> int:
    """`md-to-word init [目录]`：第一条命令就把可导出的文件放好。"""
    from md_to_word.scaffold import run_init

    parser = argparse.ArgumentParser(
        prog="md-to-word init",
        description=t("init.description", lang),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("directory", nargs="?", default=".", help=t("init.directory", lang))
    parser.add_argument("--preset", help=t("init.preset", lang))
    parser.add_argument("--force", action="store_true", help=t("init.force", lang))
    parser.add_argument("--lang", choices=["auto", *SUPPORTED], default="auto")
    parsed = parser.parse_args(args)
    effective = lang if parsed.lang == "auto" else parsed.lang
    return run_init(Path(parsed.directory), preset=parsed.preset, force=parsed.force, lang=effective)


def _info_message(code: str, lang: str) -> str:
    key = code if code.startswith("info.") else "info.invalid_metadata"
    if key not in {
        "info.not_docx", "info.not_mdw_product", "info.invalid_metadata",
        "info.incomplete_metadata", "info.unsupported_schema",
    }:
        key = "info.invalid_metadata"
    return t(key, lang)


def build_info_parser(lang: str = "zh") -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="md-to-word info",
        description=t("info.desc", lang),
    )
    parser.add_argument("file", help=t("info.file_arg", lang))
    parser.add_argument("--json", dest="as_json", action="store_true", help=t("cli.json", lang))
    parser.add_argument("--lang", choices=["auto", *SUPPORTED], default="auto")
    return parser


def _run_info(args: list[str], lang: str) -> int:
    """Read an embedded export record.  Read-only: it never opens or mutates Git."""

    parser = build_info_parser(lang)
    parsed = parser.parse_args(args)
    path = Path(parsed.file).expanduser()
    error_lang = lang if parsed.lang == "auto" else parsed.lang
    if not path.is_file():
        message = t("info.file_missing", error_lang, path=path)
        if parsed.as_json:
            print(json.dumps({
                "ok": False,
                "error": {"code": "info.file_missing", "message": message},
            }, ensure_ascii=False))
        else:
            print(f"❌ {message}", file=sys.stderr)
        return EXIT_ERROR
    try:
        record = read_export_info(path)
        digest = file_sha256(path)
    except ExportInfoError as exc:
        message = _info_message(exc.code, error_lang)
        if parsed.as_json:
            print(json.dumps({
                "ok": False,
                "error": {"code": exc.code, "message": message},
            }, ensure_ascii=False))
        else:
            print(f"❌ {message}", file=sys.stderr)
        return EXIT_ERROR
    except OSError as exc:
        message = str(exc)
        if parsed.as_json:
            print(json.dumps({
                "ok": False,
                "error": {"code": "info.read_failed", "message": message},
            }, ensure_ascii=False))
        else:
            print(f"❌ {message}", file=sys.stderr)
        return EXIT_ERROR

    if parsed.lang == "en":
        show_lang = "en"
    elif parsed.lang in ("zh", "zh-tw"):
        show_lang = "zh"
    else:
        show_lang = "en" if record.get("doc_lang") == "en" else "zh"

    if parsed.as_json:
        payload = {
            "ok": True,
            "file": str(path.resolve()),
            "file_sha256": digest,
            **record,
        }
        vcs = payload.get("vcs")
        if isinstance(vcs, dict):
            # `dirty` is kept because it is embedded in the product; this direct,
            # positive form is easier for agents to branch on.
            payload["vcs"] = {
                **vcs,
                "inputs_captured": (
                    vcs.get("commit") is not None and not bool(vcs.get("dirty"))
                ),
            }
        print(json.dumps(payload, ensure_ascii=False))
        return EXIT_OK

    def line(label_key: str, value: str) -> None:
        print(f"{t(label_key, show_lang)}: {value}")

    line("info.file", str(path.resolve()))
    line("info.file_hash", digest)
    tool = record["tool"]
    line("info.tool", f"{tool['name']} {tool['version']}")
    line("info.exported_at", record["exported_at"])
    line("info.build_id", record["build_id"])
    fmt = record["format"]
    if fmt["kind"] == "preset":
        line("info.format", f"{t('info.format_preset', show_lang)} ({fmt['id']})")
    else:
        line("info.format", t("info.format_file", show_lang))
    line("info.format_hash", "sha256:" + fmt["sha256"])
    line("info.doc_lang", record["doc_lang"])
    vcs = record.get("vcs")
    if vcs is None:
        line("info.vcs", t("info.not_recorded", show_lang))
    elif vcs.get("commit") is None:
        line("info.vcs", t("info.git_no_commit", show_lang))
    else:
        key = "info.git_dirty" if vcs.get("dirty") else "info.git_clean"
        line("info.vcs", t(key, show_lang, commit=vcs["commit"]))
    return EXIT_OK


def _make_output_never_crash() -> None:
    """让中文输出在任何 Windows 终端上都不会把命令打成 traceback。

    分两种情况，因为「输出到哪」决定了什么才是对的：

    - **重定向到管道/文件**（CI、脚本收集、`> log.txt`）：编码由 Python 默认取系统码页，
      英文版 Windows 是 cp1252，写中文直接 `UnicodeEncodeError`。这里定成 UTF-8——
      下游本来就要的是字节，UTF-8 才是不丢字的答案。
    - **真正的控制台**：Windows 的 console 路径（`_WindowsConsoleIO`）本来就是 UTF-16
      写屏，不动它；个别非 console 的终端（如 mintty）默认编码可能是 cp1252，那就只加
      `errors="replace"`，至少不炸。

    中文版 Windows 默认 cp936，中文照常可读，两种情况都不受影响。
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            if not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors="replace")
            else:
                stream.reconfigure(errors="replace")
        except (AttributeError, ValueError, OSError):
            # 被重定向成非 TextIOWrapper（例如某些测试替身）时没有 reconfigure
            pass


def main(args: list[str] | None = None) -> int:
    _make_output_never_crash()
    argv = list(sys.argv[1:] if args is None else args)
    lang = _message_lang(argv)
    if argv and argv[0] == "info":
        return _run_info(argv[1:], lang)
    if argv and argv[0] == "init":
        return _run_init(argv[1:], lang)
    # Accept the intuitive global-before-subcommand form: `--lang en init .`.
    # Only `--lang` is allowed ahead of `init`; other top-level flags keep their
    # normal meaning.
    lead = 0
    while lead < len(argv):
        if argv[lead] == "--lang" and lead + 1 < len(argv):
            lead += 2
        elif argv[lead].startswith("--lang="):
            lead += 1
        else:
            break
    if lead < len(argv) and argv[lead] == "init":
        # Keep the leading `--lang` tokens so `init`'s parser still validates
        # their values instead of silently accepting an unknown language.
        return _run_init([*argv[:lead], *argv[lead + 1:]], lang)
    parser = build_parser(lang)
    parsed = parser.parse_args(argv)
    configure_logging("DEBUG" if parsed.verbose else "INFO", force=True)

    if parsed.guide:
        print(guide_document(lang))
        return EXIT_OK
    if parsed.contract:
        print(contract_json(lang) if parsed.as_json else contract_cheatsheet(lang))
        return EXIT_OK
    if not parsed.input:
        # 没有参数时给人一段能照着敲的简述（描述 + 三条示例 + 去哪儿读全部），
        # 而不是 argparse 的 usage 加一句 "the following arguments are required"。
        print(t("cli.brief", lang, version=__version__), file=sys.stderr)
        return EXIT_USAGE
    if parsed.validate_only and parsed.no_check:
        print(t("cli.validate_only_conflict", lang), file=sys.stderr)
        return EXIT_USAGE

    options = ExportOptions(
        input_path=parsed.input,
        output_path=parsed.output,
        format_path=parsed.format_path,
        preset=parsed.preset,
        base_template=parsed.base_template,
        cover_sections=parsed.cover_sections,
        keep_until=parsed.keep_until,
        check_md=not parsed.no_check,
        make_pdf=parsed.pdf,
        # `_message_lang` 已经按稿件判好（读不到稿件时兜底中文）。把它传下去，
        # 「文件不存在 / 无法解码」这类**读稿前**的错误才不会在中文终端里说英文。
        lang=parsed.lang if parsed.lang != "auto" else lang,
        blind_review=parsed.blind_review,
    )

    try:
        result = run_validation(options) if parsed.validate_only else run_export_pipeline(options)
    except Exception as exc:
        # 兜底，只为守住 CLI 的输出契约：`--json` 承诺 stdout 恒有一行结果，
        # 一个没料到的内部异常不该把这一行连同退出码一起吞掉（库调用方仍收到异常）。
        # traceback 照旧走 stderr——它正是要报给维护者的东西，不在这里静默。
        traceback.print_exc()
        result = ExportResult(returncode=EXIT_ERROR, lang=lang)
        message = t("cli.internal_error", lang, reason=f"{type(exc).__name__}: {exc}")
        result.errors.append(message)
        # 与 pipeline/MCP 的出口保持一致：给人读的 errors 与给程序读的 diagnostics
        # 是同一条结论的两个视图，不能只有一边。
        result.diagnostics.append(Diagnostic(
            "error", "cli.internal_error", message,
            file=str(parsed.input) if parsed.input else None,
        ))

    return _emit_result(result, parsed)


def _emit_result(result: ExportResult, parsed) -> int:
    """把一次导出/预检的结果交给人和程序：两条出口共用，措辞不会一边多一边少。"""
    if parsed.as_json:
        if result.returncode == EXIT_USAGE:
            # `status.py` 把 2 定义为「解析阶段就返回，不产出 JSON」。同一份契约不能
            # 一半走 JSON、一半走空 stdout；用法错误一律只写 stderr。
            for err in result.errors:
                print(f"❌ {err}", file=sys.stderr)
            return EXIT_USAGE
        # 给程序与 Agent 用：stdout 只有这一行，键名是契约（不随版本改），值原样透传——
        # 消息按稿件语种可能中可能英，解析方读的是键，不是措辞。进度与报错仍走 stderr。
        print(json.dumps({
            "ok": result.ok,
            "returncode": result.returncode,
            "input": str(parsed.input),
            "output": str(result.output_docx) if result.output_docx else None,
            "pdf": str(result.output_pdf) if result.output_pdf else None,
            "pdf_skip_reason": result.pdf_skip_reason or None,
            "lang": result.lang,
            "doc_lang": result.doc_lang,
            "format_source": result.format_source,
            "messages": list(result.messages),
            "warnings": list(result.warnings),
            "errors": list(result.errors),
            "diagnostics": [d.as_dict() for d in result.diagnostics],
        }, ensure_ascii=False))
        return result.returncode

    for msg in result.messages:
        print(f"⚠️ {msg}" if msg in result.warnings else msg)
    # 进度走 stdout、错误走 stderr。管道里 stdout 是块缓冲的，不先 flush 的话
    # 「用了哪份要求文件」会印在报错后面，读起来像事后补的解释。
    sys.stdout.flush()

    if result.returncode not in (EXIT_OK, EXIT_PDF_SKIPPED):
        for err in result.errors:
            print(f"❌ {err}", file=sys.stderr)
        return result.returncode

    if result.returncode == EXIT_PDF_SKIPPED:
        from md_to_word.visual_qa.word_pdf import explain_unavailable

        hint = explain_unavailable(result.pdf_skip_reason, result.lang)
        print(f"⚠️ {t('pipeline.pdf_skipped', result.lang, hint=hint)}", file=sys.stderr)
        return EXIT_PDF_SKIPPED

    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
