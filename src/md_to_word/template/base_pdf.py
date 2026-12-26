"""版面验真使用的 PDF 读取层。

Word 仍然负责把 DOCX 渲染成 PDF；这里统一用已有的 pypdfium2 依赖读取页数、页文本与
逐词坐标，不再要求用户另装 Poppler。所有原件与产物都走同一套读取器，避免切词差异
制造误报。
"""

from __future__ import annotations

import re
from pathlib import Path


def _pdf_document(pdf: Path):
    """PDF 读取统一走 pypdfium2。

    它就是 PDF 图转位图已经在用的依赖，不再要求用户另外 `brew install poppler`。
    只换了读取器，Word 仍然是渲染器——页面验真依旧只在 macOS + Word 上做。
    """
    import pypdfium2 as pdfium

    return pdfium.PdfDocument(str(pdf))


def _text_of(page_obj) -> str:
    textpage = page_obj.get_textpage()
    try:
        return textpage.get_text_range()
    finally:
        textpage.close()


def _page_texts(pdf: Path) -> list[str]:
    """每一页的纯文本（空白压掉），用来判断某个串是不是也长在前置件里。

    一份底模可能有几百页；整份只打开一次，不按页反复开 PDF。
    """
    doc = _pdf_document(pdf)
    try:
        texts = []
        for index in range(len(doc)):
            page_obj = doc[index]
            try:
                texts.append(re.sub(r"\s+", "", _text_of(page_obj)))
            finally:
                page_obj.close()
        return texts
    finally:
        doc.close()


def _first_page_with(pdf: Path, needle: str) -> int | None:
    if not needle:
        return None
    doc = _pdf_document(pdf)
    try:
        for index in range(len(doc)):
            page_obj = doc[index]
            try:
                if needle in re.sub(r"\s+", "", _text_of(page_obj)):
                    return index + 1
            finally:
                page_obj.close()
        return None
    finally:
        doc.close()


def _pages(pdf: Path) -> int:
    try:
        doc = _pdf_document(pdf)
    except Exception:
        return 0
    try:
        return len(doc)
    finally:
        doc.close()


def _words(pdf: Path, page: int) -> list[tuple[str, str, str]]:
    """逐词坐标：同一行的词按 x 排序。

    不要求与任何外部工具的切词完全一致——原件和产物都由这里切、都用 pypdfium2 读，
    判据是「两份 PDF 切出来是否逐词同位」。因此表头、CJK 连写这些 Poppler 与
    pypdfium2 切法不同的地方不会制造误报。
    """
    doc = _pdf_document(pdf)
    page_obj = doc[page - 1]
    try:
        textpage = page_obj.get_textpage()
        height = page_obj.get_height()
        try:
            words: list[list] = []
            current: list | None = None

            def flush() -> None:
                nonlocal current
                if current is not None:
                    words.append(current)
                    current = None

            for i in range(textpage.count_chars()):
                ch = textpage.get_text_range(i, 1)
                if not ch or ch.isspace():
                    flush()
                    continue
                left, bottom, right, top = textpage.get_charbox(i)
                # PDF 坐标原点在左下，`pdftotext -bbox` 与人的直觉都是左上。
                x0, y0 = left, height - top
                x1, y1 = right, height - bottom
                if current is None:
                    current = [ch, x0, y0, x1, y1]
                else:
                    current[0] += ch
                    current[1] = min(current[1], x0)
                    current[2] = min(current[2], y0)
                    current[3] = max(current[3], x1)
                    current[4] = max(current[4], y1)
            flush()
        finally:
            textpage.close()
    finally:
        page_obj.close()
        doc.close()

    words.sort(key=lambda w: (round(w[2], 1), w[1]))
    return [(f"{w[1]:.3f}", f"{w[2]:.3f}", w[0]) for w in words]
