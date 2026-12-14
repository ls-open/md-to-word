#!/usr/bin/env python3
"""Generate a long manuscript, export it, and report time / peak memory.

The previous performance work used a 240-chapter synthetic document; keeping
the generator in the repo makes the number repeatable instead of anecdotal.

    python tools/bench_long.py --chapters 60
    python tools/bench_long.py --chapters 240 --repeat 2 --json
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from md_to_word.pipeline import ExportOptions, run_export_pipeline  # noqa: E402

try:
    import resource
except ImportError:  # Windows has no resource module
    resource = None


def _bib(count: int) -> str:
    entries = []
    for index in range(1, count + 1):
        entries.append(
            "@article{ref%d, author={Author%d, Anna and Coauthor%d, Bob}, "
            "title={A Study of Long Documents, Part %d}, "
            "journal={Journal of Document Engineering}, volume={%d}, "
            "number={%d}, pages={%d--%d}, year={%d}, doi={10.1000/bench.%d}}"
            % (index, index, index, index, 10 + index % 20, index % 12 + 1,
               100 + index, 110 + index, 2000 + index % 25, index)
        )
    return "\n".join(entries) + "\n"


def _manuscript(chapters: int, paragraphs: int, equations: int,
                tables: int, references: int) -> tuple[str, str]:
    lines = [
        "---",
        "bibliography: refs.bib",
        "csl: apa.csl",
        "---",
        "",
    ]
    for chapter in range(1, chapters + 1):
        lines.append(f"# Chapter {chapter}")
        lines.append("")
        for paragraph in range(paragraphs):
            ref = (chapter + paragraph) % references + 1
            lines.append(
                "This paragraph discusses deterministic document compilation, "
                "formatting contracts, and reproducible output for long "
                "manuscripts. It cites the benchmark library [@ref%d] and keeps "
                "enough prose to span multiple lines in the final document. "
                "The same paragraph is repeated with a different citation so "
                "the bibliography grows with the document rather than staying "
                "at a handful of keys." % ref
            )
            lines.append("")
        for equation in range(equations):
            label = f"eq-{chapter}-{equation + 1}"
            lines.append(f"$$E = mc^2 + {chapter} + {equation}$$ {{#{label}}}")
            lines.append("")
            lines.append(f"Equation @{label} is referenced from the body.")
            lines.append("")
        for table in range(tables):
            lines.append(f"%% Table Caption **Table {chapter}-{table + 1}** Benchmark table")
            lines.append("")
            lines.append("| Item | Value | Note |")
            lines.append("|:--|--:|:--|")
            for row in range(4):
                lines.append(f"| Row {row + 1} | {chapter * 10 + row} | Sample |")
            lines.append("")
            lines.append(f"%% Table Note Table {chapter}-{table + 1} is synthetic.")
            lines.append("")
    lines.append("%% References Title References")
    lines.append("")
    return "\n".join(lines), _bib(references)


def _peak_rss_mb() -> float | None:
    """Process-wide peak RSS (reported by the OS; not reset per --repeat run)."""
    if resource is None:
        return None
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # macOS reports bytes; Linux reports KiB.
    return value / (1024 * 1024) if sys.platform == "darwin" else value / 1024


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chapters", type=int, default=60)
    parser.add_argument("--paragraphs", type=int, default=3)
    parser.add_argument("--equations", type=int, default=1)
    parser.add_argument("--tables", type=int, default=1)
    parser.add_argument("--references", type=int, default=60)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--preset", default="en-nature")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    for name, value, minimum in (
        ("--chapters", args.chapters, 1),
        ("--paragraphs", args.paragraphs, 0),
        ("--equations", args.equations, 0),
        ("--tables", args.tables, 0),
        ("--references", args.references, 1),
        ("--repeat", args.repeat, 1),
    ):
        if value < minimum:
            parser.error(f"{name} 必须 >= {minimum}，收到 {value}")

    text, bib = _manuscript(
        args.chapters, args.paragraphs, args.equations,
        args.tables, args.references)
    runs = []
    with tempfile.TemporaryDirectory(prefix="md-to-word-bench-") as tmp:
        root = Path(tmp)
        (root / "refs.bib").write_text(bib, encoding="utf-8")
        manuscript = root / "long.md"
        manuscript.write_text(text, encoding="utf-8")
        output = root / "long.docx"
        for _ in range(args.repeat):
            started = time.perf_counter()
            result = run_export_pipeline(ExportOptions(
                input_path=manuscript, output_path=output,
                preset=args.preset,
            ))
            elapsed = time.perf_counter() - started
            if not result.ok:
                for error in result.errors:
                    print(error, file=sys.stderr)
                return 1
            from docx import Document

            document = Document(output)
            peak = _peak_rss_mb()
            runs.append({
                "seconds": round(elapsed, 3),
                "peak_rss_mb": round(peak, 1) if peak is not None else None,
                "docx_bytes": output.stat().st_size,
                "docx_paragraphs": len(document.paragraphs),
                "docx_tables": len(document.tables),
            })

    summary = {
        "chapters": args.chapters,
        "paragraphs": args.chapters * args.paragraphs,
        "equations": args.chapters * args.equations,
        "tables": args.chapters * args.tables,
        "references": args.references,
        "runs": runs,
        "median_seconds": round(statistics.median(r["seconds"] for r in runs), 3),
        "max_peak_rss_mb": max(
            (r["peak_rss_mb"] for r in runs if r["peak_rss_mb"] is not None),
            default=None,
        ),
    }
    if args.json:
        print(json.dumps(summary, ensure_ascii=False))
    else:
        print(
            f"{summary['chapters']} chapters / {summary['paragraphs']} paragraphs / "
            f"{summary['equations']} equations / {summary['tables']} tables / "
            f"{summary['references']} references"
        )
        for index, run in enumerate(runs, start=1):
            peak_text = (
                f"peak {run['peak_rss_mb']:.0f} MB"
                if run["peak_rss_mb"] is not None else "peak n/a"
            )
            print(
                f"  run {index}: {run['seconds']:.2f}s, {peak_text}, "
                f"docx {run['docx_bytes'] / 1024:.0f} KB, "
                f"{run['docx_paragraphs']} paragraphs, "
                f"{run['docx_tables']} tables"
            )
        print(f"  median: {summary['median_seconds']:.2f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
