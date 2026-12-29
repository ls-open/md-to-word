"""md_to_word — 把 Markdown 编译成符合声明格式的 Word (.docx)，导出确定性。

提供 Python API 与命令行接口，支持中英文双语声明式排版与全流程质量门禁。
"""

from pathlib import Path

from md_to_word.export_meta import (
    ExportInfoError,
    read_export_info as _read_export_info,
    with_capture_state,
)
from md_to_word.pipeline import (
    ExportOptions,
    ExportResult,
    run_export_pipeline,
    run_validation,
)
from md_to_word.spec.models import TemplateSpec
from md_to_word.spec.parser import parse_format
from md_to_word.spec.serializer import serialize_format
from md_to_word.template.builder import build_template

# 包元数据从这里取这一行（pyproject 的 version 是 dynamic），不维护第二份
__version__ = "6.0.0"


def export(
    manuscript,
    output=None,
    *,
    format=None,
    preset=None,
    pdf=False,
    lang=None,
    base_template=None,
    cover_sections=0,
    keep_until="",
    blind_review=False,
) -> "ExportResult":
    """一行导出：`export("稿.md", "稿.docx", format="format.txt")`。

    这是命令行同一条导出流水线的高层 Python 包装，返回 `ExportResult`，不退出进程。
    `result.returncode` 为 0 即成功；3 表示 `.docx` 已写出但 PDF 未渲染。
    相对路径仍按当前进程解析，稿件里的图片、文献与 CSL 路径按稿件所在目录解析。

    `base_template` / `cover_sections` / `keep_until` 与命令行同名同义；
    `blind_review=True` 只清文件元数据，正文、封面和页眉里的姓名仍需自行替换。
    """
    return run_export_pipeline(
        ExportOptions(
            input_path=manuscript,
            output_path=output,
            format_path=format,
            preset=preset,
            make_pdf=pdf,
            lang=lang,
            base_template=base_template,
            cover_sections=cover_sections,
            keep_until=keep_until,
            blind_review=blind_review,
        )
    )


def validate(
    manuscript,
    *,
    format=None,
    preset=None,
    lang=None,
    base_template=None,
    cover_sections=0,
    keep_until="",
    blind_review=False,
) -> "ExportResult":
    """完整预检并在临时目录试导出一次；等价于 `md-to-word --validate-only`。

    不写目标 `.docx`。与 `export()` 共用格式解析、底模切点、预检和正式写出器，
    返回同一个 `ExportResult` 类型。
    """
    return run_validation(ExportOptions(
        input_path=manuscript,
        format_path=format,
        preset=preset,
        lang=lang,
        base_template=base_template,
        cover_sections=cover_sections,
        keep_until=keep_until,
        blind_review=blind_review,
    ))


def read_export_info(docx_path) -> dict:
    """读取本工具导出的 `.docx` 内嵌记录，不访问当前 Git 仓库。

    返回的字典与 CLI `info --json`、MCP `read_export_info` 的 `record` 一致；
    Git 可用时，`vcs.inputs_captured` 给出本次导出输入是否全部被记录提交捕获。
    文件缺失抛出 `FileNotFoundError`；不是本工具成品或记录不符合当前规范时抛出
    `ExportInfoError`。
    """
    return with_capture_state(_read_export_info(Path(docx_path).expanduser()))


__all__ = [
    "export",
    "validate",
    "read_export_info",
    "ExportInfoError",
    "run_export_pipeline",
    "ExportOptions",
    "ExportResult",
    "build_template",
    "parse_format",
    "serialize_format",
    "TemplateSpec",
    "__version__",
]
