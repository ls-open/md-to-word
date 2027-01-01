#!/usr/bin/env bash
# release.sh — 一次发版的机械动作：升版本号 → 重出七份样例 → 重建样张页 → 跑门禁 → 提交并打 tag。
#
# 默认只做仓库内的事。推远端要 `--push`，传 PyPI 要 `--publish`，建 GitHub Release 要
# `--release`；都不带时，跑完就先停在那儿，你可以先看 diff 再决定。
#
# 用法:
#   bash scripts/release.sh 3.6.1 --dry-run          # 只报告将做什么，不落任何改动
#   bash scripts/release.sh 3.6.1                    # 改造 + 提交 + 打 tag（不推、不发）
#   bash scripts/release.sh 3.6.1 --push --publish   # 推送、等远端 CI 全绿、验收后上传
#   bash scripts/release.sh 3.6.1 --push --publish --release
#   bash scripts/release.sh 3.6.1 --full             # 提交前额外跑 acceptance.sh（建 wheel、干净 venv 装一遍）
#
# GitHub Release：`--release` 在推送后用 gh 创建（tag 必须已在远端，所以默认要求同时加 `--push`）。
# 上传 PyPI 或创建 GitHub Release 时，先在推进远端 main 后等该提交的 CI 全绿，再推 tag；
# `--publish` 自动包含 `--full` 安装验收，且必须同时加 `--push`。
# 发布说明优先用 `--notes-file <文件>`；没给就按上一个 tag 到本版的提交标题生成一份草稿。
# 标题可用 `--title <文字>` 覆盖，默认是 `v<版本号>`。--release 需要本机 gh 已登录。
#
# Python 默认用仓库 `.venv/bin/python`（存在时），否则用 `python3`；要换解释器就
#   PYTHON=/path/to/python bash scripts/release.sh 3.6.1
#
# PyPI 发布默认按现有凭据选工具：有 UV_PUBLISH_TOKEN 用 uv；否则有 ~/.pypirc
# 且装了 twine 就用 twine；都没有则试 uv。可 PUBLISHER=uv|twine 强制。
#
# 为什么必须重出样例：`docProps` 里记着版本号，升版之后仓库里提交的 `.docx` 与现场导出的
# 对不上，`test_committed_docx_matches_a_fresh_export` 会当场红——它红得对。
#
# 退出码: 0=完成 / 1=前置检查或门禁没过 / 2=用法错误
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
CALLER_PWD="$PWD"
cd "$ROOT"

# Python：优先用仓库自己的 .venv，避免系统 python3 缺依赖；可用 PYTHON=… 覆盖。
if [ -z "${PYTHON:-}" ] && [ -x "$ROOT/.venv/bin/python" ]; then
    PYTHON="$ROOT/.venv/bin/python"
fi
PYTHON="${PYTHON:-python3}"
export PYTHON

VERSION="${1:-}"
[ -n "$VERSION" ] || { echo "用法: bash scripts/release.sh <x.y.z> [--dry-run] [--push] [--publish] [--release] [--notes-file 文件] [--title 标题] [--full]" >&2; exit 2; }
shift

DRY_RUN=0 PUSH=0 PUBLISH=0 FULL=0 RELEASE=0 NOTES_FILE="" RELEASE_TITLE=""
while [ "$#" -gt 0 ]; do
    case "$1" in
        --dry-run) DRY_RUN=1 ;;
        --push)    PUSH=1 ;;
        --publish) PUBLISH=1 ;;
        --release) RELEASE=1 ;;
        --full)    FULL=1 ;;
        --notes-file)
            [ "$#" -ge 2 ] || { echo "--notes-file 需要一个路径" >&2; exit 2; }
            NOTES_FILE="$2"; shift ;;
        --notes-file=*) NOTES_FILE="${1#--notes-file=}" ;;
        --title)
            [ "$#" -ge 2 ] || { echo "--title 需要一段文字" >&2; exit 2; }
            RELEASE_TITLE="$2"; shift ;;
        --title=*) RELEASE_TITLE="${1#--title=}" ;;
        *) echo "未知参数: $1" >&2; exit 2 ;;
    esac
    shift
done

if [ "$PUBLISH" = 1 ]; then
    FULL=1
fi

if [ -n "$NOTES_FILE" ]; then
    case "$NOTES_FILE" in
        /*) ;;
        *) NOTES_FILE="$CALLER_PWD/$NOTES_FILE" ;;
    esac
fi

# 七份样例：目录 | 产物名 | 稿件 | 来源
# 来源三选一：`format.txt`（同目录格式文件）、`-`（按语言选默认预设）、`preset:<名字>`
DEMOS=(
    "00_quickstart      hello        hello.md        format.txt"
    "01_chinese_thesis  thesis_sample thesis_sample.md format.txt"
    "02_modern_report   report_sample report_sample.md format.txt"
    "03_english_paper   paper        paper.md        -"
    "04_zh_tw_paper     paper_zh_tw  paper_zh_tw.md  format.txt"
    "05_gb9704         gongwen_sample gongwen_sample.md preset:zh-gb9704"
    "06_apa_student     paper        paper.md        preset:en-apa-student"
)

die() { echo "✗ $*" >&2; exit 1; }
step() { echo; echo "── $* ──"; }

CI_WAIT_SECONDS="${CI_WAIT_SECONDS:-1800}"
CI_POLL_SECONDS="${CI_POLL_SECONDS:-10}"

wait_for_ci() {
    local sha="$1" deadline line run_id status conclusion
    deadline=$(( $(date +%s) + CI_WAIT_SECONDS ))
    echo "   等待 $sha 的 CI 结果…"
    while [ "$(date +%s)" -lt "$deadline" ]; do
        line="$(gh run list --workflow CI --event push --commit "$sha" --limit 1 \
            --json databaseId,status,conclusion \
            --jq '.[0] | "\(.databaseId)|\(.status)|\(.conclusion // "")"' \
            2>/dev/null || true)"
        if [ -n "$line" ]; then
            IFS='|' read -r run_id status conclusion <<< "$line"
            if [ "$status" = "completed" ]; then
                if [ "$conclusion" = "success" ]; then
                    echo "   CI #$run_id 通过"
                    return 0
                fi
                echo "   CI #$run_id 未通过：${conclusion:-unknown}" >&2
                return 1
            fi
        fi
        sleep "$CI_POLL_SECONDS"
    done
    echo "   等待 CI 超时（${CI_WAIT_SECONDS}s）" >&2
    return 1
}

# PyPI 发布工具：显式 PUBLISHER 优先；否则按现有凭据选。
if [ "$PUBLISH" = 1 ] && [ -z "${PUBLISHER:-}" ]; then
    if [ -n "${UV_PUBLISH_TOKEN:-}" ]; then
        PUBLISHER=uv
    elif [ -n "${HOME:-}" ] && [ -f "$HOME/.pypirc" ] \
        && grep -q '^\[pypi\]' "$HOME/.pypirc" \
        && command -v twine >/dev/null 2>&1; then
        PUBLISHER=twine
    else
        PUBLISHER=uv
    fi
fi
if [ "$PUBLISH" = 1 ]; then
    case "${PUBLISHER:-}" in
        uv|twine) ;;
        *) die "PUBLISHER 只能是 uv 或 twine，收到: ${PUBLISHER:-}" ;;
    esac
fi

# ── 1. 前置检查 ────────────────────────────────────────────────────────────────
step "前置检查"
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "版本号要写成 x.y.z，收到: $VERSION"
[ "$(git rev-parse --abbrev-ref HEAD)" = "main" ] || die "当前不在 main 分支"
[ -z "$(git status --porcelain)" ] || die "工作区不干净（含未跟踪文件），先提交或 stash"
command -v "$PYTHON" >/dev/null 2>&1 || die "找不到 Python 解释器：$PYTHON"
"$PYTHON" "$ROOT/scripts/runtime_dependencies.py" --check --with-test \
    || die "Python 依赖不满足：${PYTHON}；先给该解释器安装 pip install -e '.[test]'，或用 PYTHON=/path/to/python 指定"

CUR="$(grep -oE '__version__ = "[^"]+"' src/md_to_word/__init__.py | grep -oE '[0-9]+\.[0-9]+\.[0-9]+')"
[ -n "$CUR" ] || die "读不到当前版本号"
"$PYTHON" - "$CUR" "$VERSION" <<'PY' || die "新版本号必须大于当前版本号"
import sys
cur, new = (tuple(int(x) for x in v.split(".")) for v in sys.argv[1:3])
raise SystemExit(0 if new > cur else 1)
PY
echo "   $CUR → $VERSION"
if git rev-parse -q --verify "refs/tags/v$VERSION" >/dev/null; then
    die "tag v$VERSION 已存在"
fi

if [ "$PUBLISH" = 1 ] && [ "$PUSH" != 1 ]; then
    die "上传 PyPI 前必须推送候选提交并等远端 CI：请同时加 --push"
fi

if [ "$RELEASE" = 1 ]; then
    [ "$PUSH" = 1 ] || die "创建 GitHub Release 需要 tag 已在远端：请同时加 --push"
    [ -z "$NOTES_FILE" ] || [ -f "$NOTES_FILE" ] || die "--notes-file 指向的文件不存在：$NOTES_FILE"
    [ -n "$RELEASE_TITLE" ] || RELEASE_TITLE="v$VERSION"
fi

if [ "$PUBLISH" = 1 ] || [ "$RELEASE" = 1 ]; then
    command -v gh >/dev/null 2>&1 || die "远端 CI 门禁需要 gh CLI"
    gh auth status >/dev/null 2>&1 || die "gh 未登录：先 gh auth login"
fi

if [ "$PUBLISH" = 1 ]; then
    command -v uv >/dev/null 2>&1 || die "构建产物需要 uv；没装 uv"
    if [ "$PUBLISHER" = "twine" ]; then
        command -v twine >/dev/null 2>&1 || die "PUBLISHER=twine 但没装 twine"
    fi
fi

if [ "$DRY_RUN" = 1 ]; then
    step "dry-run：将要做的事"
    echo "  1. 改 src/md_to_word/__init__.py 与 .codebuddy-plugin/plugin.json 的版本号"
    echo "  2. 重出 ${#DEMOS[@]} 份样例的 .docx/.pdf 与 page-*.png 页图（需要本机 Word）"
    echo "  3. 重建样张页与 docs/assets（含首页图）"
    if [ "$FULL" = 1 ]; then
        echo "  4. 跑 pytest 与 scripts/acceptance.sh"
    else
        echo "  4. 跑 pytest"
    fi
    echo "  5. git commit「release: ${VERSION}」并打 tag v${VERSION}"
    if [ "$PUSH" = 1 ]; then
        if [ "$PUBLISH" = 1 ] || [ "$RELEASE" = 1 ]; then
            echo "  6. git push origin main；等该提交远端 CI 全绿后推送 tag v${VERSION}"
        else
            echo "  6. git push origin main --tags"
        fi
    fi
    if [ "$PUBLISH" = 1 ]; then echo "  7. 构建产物并用 ${PUBLISHER} 上传 PyPI"; fi
    if [ "$RELEASE" = 1 ]; then
        echo "  8. gh release create v${VERSION} --title「${RELEASE_TITLE}」"
        if [ -n "$NOTES_FILE" ]; then
            echo "     发布说明：$NOTES_FILE"
        else
            echo "     发布说明：按上一个 tag 到本版的提交标题自动生成"
        fi
    fi
    echo
    echo "   没有落任何改动。"
    exit 0
fi

# ── 2. 升版本号 ────────────────────────────────────────────────────────────────
# 只有两处是手写的：__version__ 是权威，plugin.json 是插件市场直接读的静态第二份。
# 样张页与 docProps 里的版本由 web/build.py 与导出器从 __version__ 算，不在这里改。
step "升版本号"
"$PYTHON" - "$VERSION" <<'PY'
import re, sys
from pathlib import Path

new = sys.argv[1]
for path, pattern in (
    (Path("src/md_to_word/__init__.py"), r'__version__ = "[^"]+"'),
    (Path(".codebuddy-plugin/plugin.json"), r'"version":\s*"[^"]+"'),
):
    text = path.read_text(encoding="utf-8")
    text2, n = re.subn(
        pattern,
        lambda m: re.sub(r'"[^"]+"$', f'"{new}"', m.group(0)),
        text,
    )
    assert n == 1, f"{path}: 找到 {n} 处版本号，应为一处"
    path.write_text(text2, encoding="utf-8")
    print(f"   {path}: {n} 处")
PY

# ── 3. 重出样例 ────────────────────────────────────────────────────────────────
step "重出样例（docx / pdf / 首页图）"
for row in "${DEMOS[@]}"; do
    read -r dir stem md fmt <<<"$row"
    (
        cd "demo/$dir"
        rm -f page-*.png
        set +e
        case "$fmt" in
            -)
                bash ../../scripts/export.sh "$md" -o "$stem.docx" --pdf
                ;;
            preset:*)
                bash ../../scripts/export.sh "$md" --preset "${fmt#preset:}" -o "$stem.docx" --pdf
                ;;
            *)
                bash ../../scripts/export.sh "$md" -f "$fmt" -o "$stem.docx" --pdf
                ;;
        esac
        rc=$?
        set -e
        [ "$rc" = 0 ] || die "demo/$dir 导出失败（退出码 ${rc}，3 = docx 出了但 PDF 没渲染，可能是本机没装 Word）"
        "$PYTHON" "$ROOT/scripts/pdf_pages.py" "$stem.pdf" --output-dir . --dpi 110 >/dev/null
        echo "   demo/$dir → $stem.docx / .pdf / $(ls page-*.png | wc -l | tr -d ' ') 页图"
    )
done

# ── 4. 重建样张页 ──────────────────────────────────────────────────────────────
step "重建样张页"
"$PYTHON" web/build.py --strict

# ── 5. 门禁 ────────────────────────────────────────────────────────────────────
step "门禁"
"$PYTHON" -m pytest -q
if [ "$FULL" = 1 ]; then
    step "安装验收（acceptance.sh）"
    bash scripts/acceptance.sh
fi

# ── 6. 提交并打 tag ────────────────────────────────────────────────────────────
step "提交并打 tag"
git add -A
git commit -q -m "release: $VERSION"
git tag -a "v$VERSION" -m "v$VERSION"
echo "   $(git log -1 --format='%h %s')"
echo "   变动 $(git show --stat --format='' HEAD | tail -1)"

# ── 7. 推送 / 上传（都要显式要求） ─────────────────────────────────────────────
if [ "$PUSH" = 1 ]; then
    step "推送到 origin"
    if [ "$PUBLISH" = 1 ] || [ "$RELEASE" = 1 ]; then
        git push origin main
        step "等待远端 CI"
        wait_for_ci "$(git rev-parse HEAD)" || die "远端 CI 未通过；未上传 PyPI，也未创建 GitHub Release"
        git push origin "v$VERSION"
    else
        git push origin main --tags
    fi
fi

if [ "$PUBLISH" = 1 ]; then
    step "构建并上传 PyPI（${PUBLISHER}）"
    rm -rf dist
    uv build
    case "$PUBLISHER" in
        uv) uv publish ;;
        twine) twine upload --non-interactive dist/* ;;
    esac
fi

if [ "$RELEASE" = 1 ]; then
    step "创建 GitHub Release"
    # gh --verify-tag 会核对远端 tag；本地 tag 推不上去时，这一步不能凭空造一个 release。
    git ls-remote --exit-code --tags origin "refs/tags/v$VERSION" >/dev/null 2>&1 \
        || die "远端还没有 v$VERSION tag；先 git push origin main --tags"

    REMOVE_NOTES=0
    if [ -n "$NOTES_FILE" ]; then
        NOTES_PATH="$NOTES_FILE"
    else
        # 没给说明就按提交标题生成草稿：至少保证 release 页面不是空的。
        # 需要正式措辞时用 --notes-file 传入手写稿。
        NOTES_PATH="$(mktemp "${TMPDIR:-/tmp}/md2word-release-notes.XXXXXX")"
        REMOVE_NOTES=1
        PREV_TAG="$(git describe --tags --abbrev=0 "v${VERSION}^" 2>/dev/null || true)"
        REPO="$(gh repo view --json nameWithOwner -q .nameWithOwner 2>/dev/null || echo ls-open/md-to-word)"
        {
            if [ -n "$PREV_TAG" ]; then
                echo "从 ${PREV_TAG#v} 到 ${VERSION}。"
                echo
                git log --format='- %s' "${PREV_TAG}..v${VERSION}" | grep -v '^- release:' || true
                echo
                echo "**完整变更**：https://github.com/${REPO}/compare/${PREV_TAG}...v${VERSION}"
            else
                echo "v${VERSION}"
            fi
        } > "$NOTES_PATH"
        echo "   自动生成发布说明：$NOTES_PATH（要手写就加 --notes-file <文件>）"
    fi

    # 有构建产物就一起挂上；没有就建纯说明页，不因缺 wheel 失败。
    assets=()
    for f in "dist/md_to_word_docx-${VERSION}-"*.whl "dist/md_to_word_docx-${VERSION}.tar.gz"; do
        if [ -f "$f" ]; then assets+=("$f"); fi
    done
    if [ "${#assets[@]}" -gt 0 ]; then
        gh release create "v$VERSION" --verify-tag \
            --title "$RELEASE_TITLE" --notes-file "$NOTES_PATH" "${assets[@]}"
    else
        gh release create "v$VERSION" --verify-tag \
            --title "$RELEASE_TITLE" --notes-file "$NOTES_PATH"
    fi
    echo "   $(gh release view "v$VERSION" --json url --jq .url)"
    [ "$REMOVE_NOTES" = 0 ] || rm -f "$NOTES_PATH"
fi

step "完成"
echo "   v$VERSION 已在本地提交并打 tag。"
[ "$PUSH" = 1 ] || echo "   还没推远端：git push origin main --tags"
[ "$PUBLISH" = 1 ] || echo "   还没发 PyPI：构建后用 twine 或 uv 上传（下次发版可加 --publish）"
[ "$RELEASE" = 1 ] || echo "   还没建 GitHub Release：加 --release（或到网页补）"
