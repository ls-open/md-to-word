"""md_to_word.visual_qa.libreoffice_pdf — 驱动本机 LibreOffice 展开域并渲染 PDF。

这是服务器/CI 上的日常验真通道：`soffice --convert-to pdf` 不刷新目录，所以走
UNO 脚本（包内 `resources/render_via_libreoffice.py`）先更新索引再导出。

能力边界写在这里，由 `renderers.RenderReport` 带到调用方：分页是 LibreOffice
自己算的，与 Word 是近似关系；域会展开，字体按本机替换。
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


def _render_script() -> Path:
    """UNO 渲染脚本：随 wheel 发布，pip 装的人也要能用 `--pdf`。"""
    return Path(__file__).resolve().parents[1] / "resources" / "render_via_libreoffice.py"


def _soffice() -> Optional[str]:
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            return found
    for candidate in (
        "/usr/bin/soffice",
        "/usr/lib64/libreoffice/program/soffice",
        "/opt/libreoffice/program/soffice",
    ):
        if Path(candidate).is_file():
            return candidate
    return None


def _uno_python() -> Optional[str]:
    """找一个能 `import uno` 的解释器。

    常见情况是系统 Python 装了 python3-uno，而项目 venv 里没有——所以不能直接用
    `sys.executable`，要逐个试。`MD2WORD_UNO_PYTHON` 可以强制指定。
    """
    candidates = [
        os.environ.get("MD2WORD_UNO_PYTHON"),
        sys.executable,
        shutil.which("python3"),
        "/usr/bin/python3",
    ]
    seen: set[str] = set()
    for candidate in candidates:
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        try:
            probe = subprocess.run(
                [candidate, "-c", "import uno"],
                capture_output=True,
                timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if probe.returncode == 0:
            return candidate
    return None


def can_render_libreoffice_pdf() -> tuple[bool, str]:
    """当前环境能不能用 LibreOffice 渲染。返回 (可用, 原因码)。"""
    if not _soffice():
        return False, "no-soffice"
    if not _uno_python():
        return False, "no-uno"
    if not _render_script().is_file():
        return False, "no-render-script"
    return True, "ok"


def render_pdf_via_libreoffice(
    docx_path: Path | str, pdf_path: Optional[Path | str] = None
) -> tuple[bool, Optional[str]]:
    """用 LibreOffice 打开 docx、刷新目录与域、导出 PDF。"""
    supported, reason = can_render_libreoffice_pdf()
    if not supported:
        return False, reason

    docx_p = Path(docx_path).resolve()
    pdf_p = Path(pdf_path).resolve() if pdf_path else docx_p.with_suffix(".pdf")
    interpreter = _uno_python()
    if interpreter is None:  # can_render 已经查过，这里只是类型收窄
        return False, "no-uno"

    try:
        # 脚本内部自己等 60 秒连接；外面再包一层，防止 soffice 启动阶段弹模态框。
        res = subprocess.run(
            [interpreter, str(_render_script()), str(docx_p), str(pdf_p)],
            capture_output=True,
            text=True,
            timeout=300,
        )
    except subprocess.TimeoutExpired:
        return False, "timeout"
    except OSError as exc:
        logger.warning("LibreOffice PDF 渲染失败：%s", exc)
        return False, "libreoffice-error"
    if res.returncode == 0 and pdf_p.exists():
        return True, None

    detail = (res.stderr or res.stdout or "").strip()
    if detail:
        logger.warning("LibreOffice PDF 渲染失败：%s", detail[:2000])
    return False, "libreoffice-error"
