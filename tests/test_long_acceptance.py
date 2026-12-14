"""Long-document Word acceptance: TOC pages, headers, table header, equations.

Marked `word`: CI skips it, and a machine without Word skips after the tool
reports that the PDF half was unavailable.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "long_acceptance.py"


@pytest.mark.word
def test_a_short_thesis_passes_the_long_document_checks(tmp_path: Path) -> None:
    proc = subprocess.run(
        [sys.executable, str(TOOL), "--chapters", "5", "--references", "5",
         "--keep", str(tmp_path / "out")],
        cwd=ROOT, capture_output=True, text=True, timeout=600,
    )
    output = proc.stdout + proc.stderr
    if "pdf skipped:" in proc.stdout:
        pytest.skip(proc.stdout.strip())
    assert proc.returncode == 0, output
    assert "ok: TOC pages, headers, repeated table header and equation references" in output
