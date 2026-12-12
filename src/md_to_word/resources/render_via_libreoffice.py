#!/usr/bin/env python3
"""用 LibreOffice 打开 docx、刷新目录与域、导出 PDF（UNO 驱动）。

由 `md_to_word.visual_qa.libreoffice_pdf` 调用；解释器必须能 `import uno`。
无 GUI、无 root；每次调用用独立 UserInstallation，避免并发请求抢同一份配置目录。

为什么不能只跑 `soffice --convert-to pdf`：那条路不刷新域，目录会停在
「（打开文档后目录会自动生成）」。只有 UNO 的 `XDocumentIndex.update()` 会按
LibreOffice 自己的分页把页码算进去。
"""

from __future__ import annotations

import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _fail(code: str, detail: str = "") -> int:
    print(f"{code}: {detail}" if detail else code, file=sys.stderr)
    return 1


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        return _fail("usage", "render_via_libreoffice.py DOCX PDF")

    import uno
    from com.sun.star.beans import PropertyValue

    src = Path(argv[1]).resolve()
    dst = Path(argv[2]).resolve()
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return _fail("no-soffice")

    port = _free_port()
    profile = Path(tempfile.mkdtemp(prefix="md2word_lo_"))
    proc = subprocess.Popen(
        [
            soffice,
            "--headless",
            "--invisible",
            "--norestore",
            "--nologo",
            "--nodefault",
            "--nofirststartwizard",
            f"-env:UserInstallation={uno.systemPathToFileUrl(str(profile))}",
            f"--accept=socket,host=127.0.0.1,port={port};urp;StarOffice.ComponentContext",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    def prop(name: str, value):
        item = PropertyValue()
        item.Name = name
        item.Value = value
        return item

    try:
        local = uno.getComponentContext()
        resolver = local.ServiceManager.createInstanceWithContext(
            "com.sun.star.bridge.UnoUrlResolver", local
        )
        ctx = None
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                ctx = resolver.resolve(
                    f"uno:socket,host=127.0.0.1,port={port};urp;StarOffice.ComponentContext"
                )
                break
            except Exception:
                if proc.poll() is not None:
                    return _fail("soffice-exited")
                time.sleep(0.3)
        if ctx is None:
            return _fail("connect-timeout")

        desktop = ctx.ServiceManager.createInstanceWithContext(
            "com.sun.star.frame.Desktop", ctx
        )
        doc = desktop.loadComponentFromURL(
            uno.systemPathToFileUrl(str(src)), "_blank", 0, (prop("Hidden", True),)
        )
        if doc is None:
            return _fail("load-failed")

        doc.refresh()
        try:
            indexes = doc.getDocumentIndexes()
            for i in range(indexes.getCount()):
                indexes.getByIndex(i).update()
        except Exception as exc:  # 没有目录的文档也要继续导出
            print(f"index-update: {exc}", file=sys.stderr)
        try:
            fields = doc.getTextFields()
            for i in range(fields.getCount()):
                try:
                    fields.getByIndex(i).update()
                except Exception:
                    pass
        except Exception:
            pass
        try:
            doc.updateLinks()
        except Exception:
            pass
        doc.refresh()

        doc.storeToURL(
            uno.systemPathToFileUrl(str(dst)),
            (prop("FilterName", "writer_pdf_Export"),),
        )
        doc.close(True)
    except Exception as exc:
        return _fail("export-failed", f"{type(exc).__name__}: {exc}")
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=10)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        shutil.rmtree(profile, ignore_errors=True)

    return 0 if dst.is_file() else _fail("no-output")


if __name__ == "__main__":
    sys.exit(main(sys.argv))
