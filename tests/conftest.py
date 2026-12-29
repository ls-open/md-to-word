"""pytest configuration and fixtures for md-to-word tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


@pytest.fixture(autouse=True)
def _disable_live_word_outside_word_tests(request, monkeypatch):
    """Only tests explicitly marked ``word`` may launch Microsoft Word.

    Base-template exports otherwise perform layout verification whenever Word is
    installed, making the ordinary suite machine-dependent and about 10 seconds
    slower. A test may still patch the detector to ``True`` locally to exercise
    the control flow without launching Word.
    """
    if request.node.get_closest_marker("word") is not None:
        return
    from md_to_word.visual_qa import word_pdf

    monkeypatch.setattr(
        word_pdf,
        "can_render_word_pdf",
        lambda: (False, "disabled in unit tests"),
    )
