"""仓库工具脚本的参数边界：非法计数应当作为用法错误退出，而不是崩溃/假成功。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("args", [
    ["--chapters", "0"],
    ["--references", "0"],
    ["--repeat", "0"],
    ["--paragraphs", "-1"],
])
def test_bench_long_rejects_invalid_counts(args: list[str]) -> None:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "bench_long.py"), *args],
        cwd=ROOT, capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 2, proc.stdout + proc.stderr


@pytest.mark.parametrize("args", [
    ["--chapters", "0"],
    ["--references", "0"],
    ["--paragraphs", "-1"],
])
def test_long_acceptance_rejects_invalid_counts(args: list[str]) -> None:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "long_acceptance.py"), *args],
        cwd=ROOT, capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 2, proc.stdout + proc.stderr


def test_acceptance_checks_the_single_manual_and_removed_entry() -> None:
    """安装验收必须确认唯一手册进包，且旧 guide 入口确实已经删除。"""
    script = (ROOT / "scripts" / "acceptance.sh").read_text(encoding="utf-8")
    assert 'resources/manual.md' in script
    assert 'GUIDE_CODE=$?' in script and '"$GUIDE_CODE" -eq 2' in script
    assert 'unrecognized arguments: --guide' in script
    assert 'for f in resources/guide.md' not in script
    assert '| grep -q "Markdown" && echo' not in script


def test_release_resolves_notes_file_before_changing_directory() -> None:
    script = (ROOT / "scripts" / "release.sh").read_text(encoding="utf-8")
    assert 'CALLER_PWD="$PWD"' in script
    assert 'NOTES_FILE="$CALLER_PWD/$NOTES_FILE"' in script


def test_release_gates_external_publication_on_acceptance_and_remote_ci() -> None:
    """PyPI 上传前必须验收安装包，并等推送提交的远端全平台 CI 全绿。"""
    script = (ROOT / "scripts" / "release.sh").read_text(encoding="utf-8")
    assert 'if [ "$PUBLISH" = 1 ]; then\n    FULL=1\nfi' in script
    assert '[ "$PUBLISH" = 1 ] && [ "$PUSH" != 1 ]' in script
    assert 'gh run list --workflow CI --event push --commit "$sha"' in script
    assert 'BUILD_PYTHON="$PYTHON" bash scripts/acceptance.sh' not in script

    push_main = script.index('git push origin main\n', script.index('step "推送到 origin"'))
    wait_ci = script.index('wait_for_ci "$(git rev-parse HEAD)"', push_main)
    push_tag = script.index('git push origin "v$VERSION"', wait_ci)
    upload = script.index('uv publish', push_tag)
    assert push_main < wait_ci < push_tag < upload
