#!/usr/bin/env bash
# acceptance.sh — 发布前的安装验收：建包 → 干净 venv 安装 → 把所有入口跑一遍。
#
# 为什么单独一遍：测试跑的是源码树，用户拿到的是 wheel。两者之间会漏东西——
# `manual.md` 没进包、控制台脚本指向错的模块、依赖少写一个，测试全绿但装完不能用。
# 每次发版前跑一次，比事后去 PyPI 上发现问题便宜得多。
#
# 用法: bash scripts/acceptance.sh
# 退出码: 0 通过 / 1 有一项没过
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# 构建 wheel 只需要 pip/venv，不需要项目依赖；默认用 PATH 上的 python3。
# 要换解释器：BUILD_PYTHON=/path/to/python bash scripts/acceptance.sh
BUILD_PYTHON="${BUILD_PYTHON:-python3}"
"$BUILD_PYTHON" -m pip --version >/dev/null 2>&1 || {
    echo "构建 wheel 需要 pip：${BUILD_PYTHON} -m pip 不可用；请换一个带 pip 的 Python" >&2
    exit 1
}
# 建在 /tmp 下：Word for Mac 是沙箱应用，读不到系统临时目录（/var/folders/…），
# 那样 --pdf 会一直按"跳过"返回 3，验收就白测了。
TMP="$(mktemp -d /tmp/md-to-word-accept.XXXXXX)"
trap 'rm -rf "$TMP"' EXIT

step() { printf '\n== %s\n' "$1"; }

step "构建 wheel"
# `build/` 里的旧产物不会被 `build_py` 清掉：源文件删了，`build/lib` 里还留着，
# 打出来的 wheel 就会带上已经不存在的文档（3.5.0 合并手册后实测如此）。
# 每次从干净目录构建，wheel 的内容才等于源码树的内容。
rm -rf "$ROOT/build"
"$BUILD_PYTHON" -m pip wheel "$ROOT" --no-deps -w "$TMP/dist" -q
WHEEL=$(ls "$TMP"/dist/*.whl)
echo "   $WHEEL"

step "装进干净 venv"
"$BUILD_PYTHON" -m venv "$TMP/venv"
"$TMP/venv/bin/pip" install -q "$WHEEL"
BIN="$TMP/venv/bin"

step "命令行入口"
"$BIN/md-to-word" --version
"$BIN/md-to-word" --contract >/dev/null && echo "   --contract ok"
set +e
"$BIN/md-to-word" --guide >"$TMP/guide.out" 2>"$TMP/guide.err"
GUIDE_CODE=$?
set -e
[ "$GUIDE_CODE" -eq 2 ] || { echo "   --guide 应以用法错误退出 2，实际为 $GUIDE_CODE"; exit 1; }
test ! -s "$TMP/guide.out" || { echo "   --guide 不应写出指南内容"; exit 1; }
grep -q "unrecognized arguments: --guide" "$TMP/guide.err" || {
    echo "   --guide 失败原因不是未知参数："; cat "$TMP/guide.err"; exit 1;
}
echo "   旧 --guide 入口已按未知参数删除"
"$BIN/md-to-word-template" --help >/dev/null && echo "   md-to-word-template ok"
# MCP 的 SDK 是可选依赖，这里只验入口点接线：参数表在 import SDK 之前建好，
# 没装 `[mcp]` 时 `--help` 也应当可用。
"$BIN/md-to-word-mcp" --help >/dev/null && echo "   md-to-word-mcp ok"

step "AI 操作员黑盒场景"
"$TMP/venv/bin/python" "$ROOT/scripts/ai_operator_acceptance.py" \
    --cli "$BIN/md-to-word"

step "包内文档"
SITE=$("$TMP/venv/bin/python" -c "import md_to_word, pathlib; print(pathlib.Path(md_to_word.__file__).parent)")
test -f "$SITE/resources/manual.md" || { echo "   缺少 resources/manual.md"; exit 1; }
# 反向也查一遍：源里已经没有的文档，不能因为 build/ 残留又混进 wheel。
for stale in resources/guide.md resources/guide_zh.md resources/manual_en.md resources/SKILL.md; do
    if [ -e "$SITE/$stale" ]; then
        echo "   wheel 里混入了已删除的文档：$stale"
        exit 1
    fi
done
if find "$SITE/resources" -maxdepth 1 -name 'manual-thesis*' | grep -q .; then
    echo "   wheel 里混入了已删除的文档：manual-thesis*"
    exit 1
fi
echo "   唯一手册已在包内，且没有残留旧文档"

step "init → 导出"
mkdir "$TMP/work" && cd "$TMP/work"
"$BIN/md-to-word" init
"$BIN/md-to-word" hello.md -o hello.docx --json |
    "$TMP/venv/bin/python" -c 'import json,sys; d=json.load(sys.stdin); assert d["ok"] and d["output"], d'
test -f hello.docx

step "契约 JSON、导前预检与失败路径"
"$BIN/md-to-word" --contract --json |
    "$TMP/venv/bin/python" -c 'import json,sys,pathlib; d=json.load(sys.stdin); assert d["version"] and d["presets"] and d["cli_json_keys"] and pathlib.Path(d["manual"]).is_file() and "guides" not in d and "manuals" not in d, d'
echo "   --contract --json 可解析"
"$BIN/md-to-word" hello.md --validate-only >/dev/null
echo "   --validate-only 通过"
printf '# 标题\n\n- [ ] 待办\n' > invalid.md
set +e
INVALID_JSON=$("$BIN/md-to-word" invalid.md -o invalid.docx --json 2>/dev/null)
INVALID_CODE=$?
set -e
[ "$INVALID_CODE" -ne 0 ] || { echo "   待办列表本应失败"; exit 1; }
printf '%s' "$INVALID_JSON" |
    "$TMP/venv/bin/python" -c 'import json,sys; d=json.load(sys.stdin); assert not d["ok"] and d["errors"], d'
echo "   失败时 --json 仍是一行可解析结果（退出码 ${INVALID_CODE}）"

step "PDF 核对（不可用时跳过，退出码 3）"
set +e
"$BIN/md-to-word" hello.md -o proof.docx --pdf >/dev/null 2>&1
PDF_CODE=$?
set -e
case "$PDF_CODE" in
    0) echo "   PDF 已渲染" ;;
    3) echo "   本机不可用，按契约跳过（退出码 3）" ;;
    *) echo "   非预期退出码: $PDF_CODE"; exit 1 ;;
esac

step "反推器的边界：成品拒绝，生成的模板可用"
set +e
"$BIN/md-to-word-template" hello.docx -o derived.txt >/dev/null 2>derived.err
DERIVED_CODE=$?
set -e
[ "$DERIVED_CODE" -eq 1 ] || { echo "   成品本应被拒绝，退出码 $DERIVED_CODE"; exit 1; }
grep -q "成品\|product" derived.err || {
    echo "   成品被拒绝，但理由没说清："; cat derived.err; exit 1;
}
test ! -e derived.txt || { echo "   拒绝时不应写出草稿"; exit 1; }
echo "   成品被拒绝，且没有写出假草稿"
"$TMP/venv/bin/python" - <<'PY'
from pathlib import Path
from md_to_word.template.builder import build_template

build_template(Path("format.txt").read_text(encoding="utf-8"), "template.docx")
PY
"$BIN/md-to-word-template" template.docx -o derived.txt >/dev/null
grep -q "纸张\|Paper" derived.txt && echo "   生成的模板仍可反推"

printf '\n验收通过。\n'
