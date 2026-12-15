#!/usr/bin/env python3
"""Build a thesis-shaped long manuscript and check the Word/PDF result.

The performance benchmark only measures compile time. This tool builds the
same kind of document users actually submit — front matter, TOC, sectioned
page numbering, chapter headers, equations, a table that spans pages, and a
bibliography — then exports through Word and checks the PDF:

- every chapter appears in the TOC with the page it starts on;
- body pages carry the current Heading 1 in the header;
- a long table repeats its header on the next page;
- equation numbers and cross-references are present.

macOS + Microsoft Word are required for the PDF half; without them the script
prints why the PDF was skipped. The DOCX is always produced.
"""

from __future__ import annotations

import argparse
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from md_to_word.pipeline import ExportOptions, run_export_pipeline  # noqa: E402

FORMAT = ROOT / "demo" / "01_chinese_thesis" / "format.txt"
TABLE_HEADER = "跨页表头列 | 数值 | 说明"


def _bib(count: int) -> str:
    return "".join(
        f"@article{{ref{i}, author={{作者{i}, 甲 and 合作者{i}, 乙}}, "
        f"title={{长稿验收文献 {i}}}, journal={{合成学报}}, "
        f"year={{20{10 + i % 20:02d}}}, volume={{{i}}}, "
        f"number={{{i % 6 + 1}}}, pages={{{100 + i}--{110 + i}}}}}\n"
        for i in range(1, count + 1)
    )


def _manuscript(chapters: int, paragraphs: int, references: int) -> str:
    lines = [
        "---",
        "bibliography: refs.bib",
        "csl: chinese-gb7714-2015-numeric.csl",
        "crossref:",
        '  eq-prefix: "式"',
        "  chapters: true",
        "---",
        "",
        "{{< section 前置 >}}",
        "",
        "%% 文档标题 长稿编译与版面验收合成样本",
        "",
        "%% 摘要标题 摘要",
        "",
        "%% 摘要 本样本用于长稿验收，包含前置件、目录、分节页码、章节页眉、公式编号、"
        "跨页表格和参考文献。它不追求内容价值，只要求结构足够接近真实学位论文。",
        "",
        "%% 关键词 长稿；目录；分节；表格；公式",
        "",
        "{{< pagebreak >}}",
        "",
        "%% 目录标题 目录",
        "",
        "{{< toc 2 >}}",
        "",
        "{{< pagebreak >}}",
        "",
        "{{< section 正文 >}}",
        "",
    ]
    for chapter in range(1, chapters + 1):
        title = f"第{chapter}章 长稿验收第{chapter}章"
        lines += [f"# {title}", "", f"## {chapter}.1 背景", ""]
        for index in range(paragraphs):
            ref = (chapter + index) % references + 1
            lines.append(
                "本段讨论长稿的确定性编译与版面一致性，引用合成文献 "
                f"[@ref{ref}]。目录、页眉和页码都应由同一次导出生成，"
                "不能依赖人工在 Word 里逐项调整；这也是本样本要验证的部分。"
            )
            lines.append("")
        lines += [
            f"$$E = mc^2 + {chapter}$$ {{#eq-{chapter}}}",
            "",
            f"如 @eq-{chapter} 所示，编号应与章号一致。",
            "",
        ]
        if chapter == 1:
            lines += [
                f"%% 表格题注 **表 {chapter}** 跨页表头验收",
                "",
                "| 跨页表头列 | 数值 | 说明 |",
                "|:--|--:|:--|",
            ]
            lines += [
                f"| 行 {row} | {row * 3} | 用于把表格推过一页 |"
                for row in range(1, 41)
            ]
            lines += [""]
        else:
            lines += [
                f"%% 表格题注 **表 {chapter}** 第 {chapter} 章数据表",
                "",
                "| 指标 | 数值 | 说明 |",
                "|:--|--:|:--|",
                "| 样本 | 1 | 单页表格 |",
                "| 验证 | 2 | 结构完整 |",
                "",
            ]
    lines += ["%% 参考文献标题 参考文献", ""]
    return "\n".join(lines)


def _pdf_pages_text(pdf: Path) -> list[str]:
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(str(pdf))
    try:
        pages = []
        for page in document:
            textpage = page.get_textpage()
            try:
                pages.append(textpage.get_text_range())
            finally:
                textpage.close()
        return pages
    finally:
        document.close()


def _chapter_pattern(chapter: int) -> re.Pattern[str]:
    # PDF extraction puts spaces around the number: `第 1 章 … 第 1 章`.
    return re.compile(
        rf"第\s*{chapter}\s*章\s*长稿验收第\s*{chapter}\s*章")


def _toc_page_number(toc_text: str, chapter: int) -> int | None:
    pattern = _chapter_pattern(chapter)
    for line in toc_text.splitlines():
        if not pattern.search(line):
            continue
        match = re.search(r"(\d+)\s*$", line.strip())
        if match:
            return int(match.group(1))
    return None


def _check(pages: list[str], chapters: int) -> list[str]:
    problems: list[str] = []
    toc_start = next(
        (index for index, text in enumerate(pages)
         if any(line.strip() == "目录" for line in text.splitlines())),
        None,
    )
    if toc_start is None:
        return ["PDF 中找不到目录页"]
    body_start = next(
        (index for index, text in enumerate(pages)
         if index > toc_start and _chapter_pattern(1).search(text)),
        None,
    )
    if body_start is None:
        return ["PDF 中找不到正文第 1 章"]
    toc_text = "\n".join(pages[toc_start:body_start])

    for chapter in range(1, chapters + 1):
        pattern = _chapter_pattern(chapter)
        listed = _toc_page_number(toc_text, chapter)
        actual = next(
            (index - body_start + 1 for index, text in enumerate(pages[body_start:], body_start)
             if pattern.search(text)),
            None,
        )
        if listed is None:
            problems.append(f"目录缺少第 {chapter} 章")
        elif actual is None:
            problems.append(f"正文缺少第 {chapter} 章")
        elif listed != actual:
            problems.append(
                f"第 {chapter} 章目录页码 {listed}，正文实际 {actual}")

    body_pages = pages[body_start:]
    chapter_pages = {
        chapter: actual
        for chapter in range(1, chapters + 1)
        if (actual := next(
            (index - body_start + 1
             for index, text in enumerate(pages[body_start:], body_start)
             if _chapter_pattern(chapter).search(text)),
            None,
        )) is not None
    }
    reference_start = next(
        (offset for offset, text in enumerate(body_pages)
         if any(line.strip() == "参考文献" for line in text.splitlines())),
        None,
    )
    bad_headers = []
    for offset, text in enumerate(body_pages):
        page_number = offset + 1
        lines = text.splitlines()
        header = lines[0].strip() if lines else ""
        started = [chapter for chapter, page in chapter_pages.items()
                   if page <= page_number]
        if not started:
            bad_headers.append((page_number, header or "（空）"))
            continue
        expected = max(started)
        chapter_ok = bool(re.match(rf"第\s*{expected}\s*章", header))
        reference_ok = (
            reference_start is not None and offset >= reference_start
            and header.startswith("参考文献")
        )
        if not (chapter_ok or reference_ok):
            bad_headers.append((page_number, header or "（空）"))
    if bad_headers:
        detail = "、".join(f"第 {page} 页为「{header}」"
                            for page, header in bad_headers[:5])
        problems.append(
            f"页眉与当前章节不一致：{detail}")

    repeated = sum(1 for text in body_pages if "跨页表头列" in text)
    if repeated < 2:
        problems.append(f"跨页表头只在 {repeated} 页出现，疑似未重复")

    first_body = body_pages[0] if body_pages else ""
    if "（1-1）" not in first_body:
        problems.append("第 1 章正文里找不到公式编号（1-1）")
    if "式（1-1）" not in first_body:
        problems.append("第 1 章正文里找不到交叉引用「式（1-1）」")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chapters", type=int, default=30)
    parser.add_argument("--paragraphs", type=int, default=3)
    parser.add_argument("--references", type=int, default=30)
    parser.add_argument("--keep", type=Path, help="copy the docx/pdf here for inspection")
    args = parser.parse_args(argv)
    if args.chapters < 1:
        parser.error("--chapters 必须 >= 1")
    if args.paragraphs < 0:
        parser.error("--paragraphs 必须 >= 0")
    if args.references < 1:
        parser.error("--references 必须 >= 1")

    with tempfile.TemporaryDirectory(prefix="md-to-word-long-") as tmp:
        root = Path(tmp)
        (root / "refs.bib").write_text(
            _bib(args.references), encoding="utf-8")
        manuscript = root / "long.md"
        manuscript.write_text(
            _manuscript(args.chapters, args.paragraphs, args.references),
            encoding="utf-8")
        result = run_export_pipeline(ExportOptions(
            input_path=manuscript,
            output_path=root / "long.docx",
            format_path=FORMAT,
            make_pdf=True,
        ))
        if not result.ok:
            for error in result.errors:
                print(error, file=sys.stderr)
            return 1
        print(f"docx: {result.output_docx}")
        if result.output_pdf is None:
            print(f"pdf skipped: {result.pdf_skip_reason}")
            if args.keep:
                args.keep.mkdir(parents=True, exist_ok=True)
                (args.keep / "long.docx").write_bytes(
                    Path(result.output_docx).read_bytes())
            return 3

        pages = _pdf_pages_text(Path(result.output_pdf))
        print(f"pdf: {result.output_pdf} ({len(pages)} pages)")
        problems = _check(pages, args.chapters)
        if args.keep:
            args.keep.mkdir(parents=True, exist_ok=True)
            (args.keep / "long.docx").write_bytes(
                Path(result.output_docx).read_bytes())
            (args.keep / "long.pdf").write_bytes(
                Path(result.output_pdf).read_bytes())
        if problems:
            print("FAIL")
            for problem in problems:
                print(f"  {problem}")
            return 1
        print("ok: TOC pages, headers, repeated table header and equation references")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
