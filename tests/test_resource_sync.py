"""同一份事实在几处分发时不许分叉。

预设与资源只存在于包内（`src/md_to_word/`），仓库根不再放第二份。剩下的重复都来自**分发形态**
——技能入口、插件入口、市场清单——它们各自要一份实物文件，改一处忘另一处就会「本地跑对、装完跑错」。
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PKG_RESOURCES = REPO_ROOT / "src" / "md_to_word" / "resources"


def test_plugin_skill_entry_is_the_same_file() -> None:
    """插件按 `skills/<名>/SKILL.md` 的目录形态分发，仓库根那份是技能入口。"""
    root = (REPO_ROOT / "SKILL.md").read_bytes()
    plugin = (REPO_ROOT / "skills" / "md-to-word" / "SKILL.md").read_bytes()
    assert plugin == root, (
        "skills/md-to-word/SKILL.md 与根 SKILL.md 不一致：改了一处要同步另一处"
    )


def test_package_ships_one_manual_and_no_duplicate_entry_docs() -> None:
    """包内只有一册英文手册；guide、中文速览和双语副本不再随包分发。"""
    assert (PKG_RESOURCES / "manual.md").is_file()
    assert not (PKG_RESOURCES / "SKILL.md").exists(), "技能入口不随 Python 包分发"
    for removed in ("manual_en.md", "guide.md", "guide_zh.md"):
        assert not (PKG_RESOURCES / removed).exists(), f"已删除的 {removed} 不应回到包内"


def test_skill_stays_a_thin_workflow_entry() -> None:
    """语法和动态清单属于手册与契约；技能入口只保留 Agent 完成工作所需的决策。"""
    text = (REPO_ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert len(text.splitlines()) < 150
    for required in (
        "--contract --json",
        "--validate-only",
        "--base-template",
        "`exit_codes`",
        "visual layout check",
    ):
        assert required in text
    for duplicated in ("manuals[", "guide.md", "guide_zh.md", "manual_en.md"):
        assert duplicated not in text


def test_marketplace_entry_matches_the_plugin_manifest() -> None:
    """仓库同时当插件和当市场：市场条目是 plugin.json 的摘要，两处不能分叉。"""
    import json

    manifest = json.loads((REPO_ROOT / ".codebuddy-plugin" / "plugin.json").read_text(encoding="utf-8"))
    market = json.loads((REPO_ROOT / ".codebuddy-plugin" / "marketplace.json").read_text(encoding="utf-8"))

    entries = {plugin.get("name"): plugin for plugin in market["plugins"]}
    assert manifest["name"] in entries, f"市场清单里没有 {manifest['name']}"
    entry = entries[manifest["name"]]

    for key in ("description", "description_en", "version", "category",
                "author", "homepage", "repository", "license"):
        assert entry.get(key, manifest.get(key)) == manifest.get(key), (
            f"市场条目与 plugin.json 的 {key} 不一致：改了一处要同步另一处"
        )

    for rel in manifest.get("skills", []):
        assert (REPO_ROOT / rel).is_dir(), f"plugin.json 指向的技能目录不存在：{rel}"


def test_plugin_manifest_version_matches_the_package() -> None:
    """插件清单里的版本号是手写的第二份，全仓只有它在管自己。"""
    import json

    import md_to_word

    manifest = json.loads(
        (REPO_ROOT / ".codebuddy-plugin" / "plugin.json").read_text(encoding="utf-8")
    )
    assert manifest["version"] == md_to_word.__version__, (
        f"plugin.json 写着 {manifest['version']}，包是 {md_to_word.__version__}："
        "发版要两处一起改"
    )
