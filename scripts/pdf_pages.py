#!/usr/bin/env python3
"""Render every page of a PDF to `page-N.png`.

Release tooling used `pdftoppm` (poppler) for the demo page images. pypdfium2 is
already a runtime dependency and writes deterministic PNGs, so this keeps one
renderer for both the package and the release script.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from md_to_word.utils.pdf_figure import PdfFigureError, render_pages  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--output-dir", type=Path, default=Path("."))
    parser.add_argument("--prefix", default="page")
    parser.add_argument("--dpi", type=int, default=110)
    args = parser.parse_args(argv)

    try:
        pages = render_pages(
            args.pdf, args.output_dir, prefix=args.prefix, dpi=args.dpi)
    except (PdfFigureError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    keep = {page.name for page in pages}
    for old in args.output_dir.glob(f"{args.prefix}-*.png"):
        index = old.name[len(args.prefix) + 1:-4]
        if index.isdigit() and old.name not in keep:
            old.unlink()
    print(f"{len(pages)} page(s) -> {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
