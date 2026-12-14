#!/usr/bin/env bash
# coverage.sh — 本地覆盖率诊断，不是 CI 门槛。
#
# 项目默认不跑 coverage：`pytest` 只回答“测试过没过”，不回答“哪些代码从没被
# 执行过”。这里补上后者。Word/localdata 用例在普通环境里会跳过，所以和 CI 用
# 同一组排除标记；没有设置百分比阈值——平台分支、明确的错误路径和 Word 验真
# 会让阈值变成数字游戏，而不是质量门禁。
#
# 用法:
#   bash scripts/coverage.sh                 # 全量（默认测试集）
#   bash scripts/coverage.sh tests/test_citation_details.py
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$ROOT"

# Python：优先用仓库自己的 .venv，避免系统 python3 缺依赖；可用 PYTHON=… 覆盖。
if [ -z "${PYTHON:-}" ] && [ -x "$ROOT/.venv/bin/python" ]; then
    PYTHON="$ROOT/.venv/bin/python"
fi
PYTHON="${PYTHON:-python3}"
export PYTHON

"$PYTHON" -c 'import pytest_cov' >/dev/null 2>&1 || {
    echo "缺少 pytest-cov：$PYTHON -m pip install -e '.[test]'" >&2
    exit 1
}

exec "$PYTHON" -m pytest -q \
    -m "not word and not localdata" \
    --cov=md_to_word \
    --cov-report=term-missing:skip-covered \
    "$@"
