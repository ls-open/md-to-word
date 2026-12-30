"""pytest configuration and fixtures for md-to-word tests."""

from __future__ import annotations

import sys
import struct
import zlib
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


@pytest.fixture
def make_solid_png():
    """生成指定像素尺寸与 DPI 的纯色 RGB PNG，供图片落版测试使用。"""
    def _make(
        path: Path, width: int, height: int,
        color: tuple[int, int, int] = (220, 30, 30), dpi: int = 300,
    ) -> Path:
        def chunk(kind: bytes, data: bytes) -> bytes:
            return (
                struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
            )

        row = b"\x00" + bytes(color) * width
        pixels = zlib.compress(row * height, 9)
        ppm = round(dpi / 0.0254)
        path.write_bytes(
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"pHYs", struct.pack(">IIB", ppm, ppm, 1))
            + chunk(b"IDAT", pixels)
            + chunk(b"IEND", b"")
        )
        return path

    return _make
