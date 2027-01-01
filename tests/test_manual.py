"""单册手册与机器契约必须互补，不能各自维护一份动态清单。

手册写给 AI Agent，随包发布：它解释语法、语义、能力边界与静默错误。预设、样式名、
CSL 文件名、图片格式、机器名单、退出码与 JSON 键由 `--contract --json` 同源生成；手册只
解释它们的用法、默认值与后果，不再抄完整清单。
"""

from __future__ import annotations

import re
from pathlib import Path

import md_to_word
from md_to_word.cli import contract_cheatsheet
from md_to_word.contract import contract_payload
from md_to_word.config import get_csl_dir
from md_to_word.spec.constants import STYLE_CANONICAL

RESOURCES = Path(md_to_word.__file__).resolve().parent / "resources"
MANUAL = RESOURCES / "manual.md"
REPO_ONLY = ("references/", "demo/", "scripts/", "tests/")
YAML_KEYS = ("bibliography", "csl", "crossref", "link-citations")
BLOCK_MARKERS = ("pagebreak", "toc", "section")
CSL_REF = re.compile(r"`([a-z0-9\-]+\.csl)`")


def test_manual_ships_inside_the_package() -> None:
    assert MANUAL.is_file(), f"手册没随包发布: {MANUAL}"
    text = MANUAL.read_text(encoding="utf-8")
    assert len(text.splitlines()) > 200, "手册被削得太薄，已不足以说明写稿规则"
    assert "## 9. Theses" in text and "### 9.2 Cover and front matter" in text


def test_manual_documents_structure_and_configuration() -> None:
    text = MANUAL.read_text(encoding="utf-8")
    for marker in BLOCK_MARKERS:
        assert f"{{{{< {marker}" in text, f"手册没写 {marker} 标记"
    for key in YAML_KEYS:
        assert f"`{key}:" in text, f"手册没写 YAML 键 {key}:"


def test_contract_carries_the_generated_lists() -> None:
    """动态事实从包内真实文件与常量生成；手册只说明语义和查询指针。"""
    payload = contract_payload("en")
    text = MANUAL.read_text(encoding="utf-8")

    assert Path(payload["manual"]).is_file()
    assert "`--contract --json`" in text
    for key in ("styles", "csl_styles", "figure_formats", "cli_json_keys"):
        assert f"`{key}`" in text, f"手册没有说明如何处理契约中的 {key}"

    on_disk = {p.name for p in get_csl_dir().glob("*.csl")}
    assert set(payload["csl_styles"]) == on_disk
    assert payload["csl_styles"]
    assert len(set(CSL_REF.findall(text))) < 5, "手册不应抄录内置 CSL 完整清单"
    assert {item["style"] for item in payload["styles"]} == {
        en for _zh, en in STYLE_CANONICAL.values()
    }
    assert len(payload["styles"]) == len(STYLE_CANONICAL)


def test_manual_is_independent_of_installation_and_skill_routing() -> None:
    """手册只有装好后才能读到，因此只解释引擎行为，不教安装或技能入口。"""
    lower = MANUAL.read_text(encoding="utf-8").lower()
    for term in ("pip install", "md-to-word-docx", "skill.md", "marketplace"):
        assert term not in lower, term
    compact = " ".join(lower.split())
    assert "against the manuscript directory" in compact
    assert "mcp raw markdown has no manuscript directory" in compact
    assert "usage errors are stderr-only" in compact
    assert "if rendering is unavailable or fails, status 3" in compact


def test_manual_has_no_repository_only_paths() -> None:
    found = [p for p in REPO_ONLY if p in MANUAL.read_text(encoding="utf-8")]
    assert not found, f"手册里出现了只有仓库才有的路径：{found}"


def test_runtime_only_advisory_is_not_copied_into_manual() -> None:
    """Rare, self-explanatory warnings live at runtime and in design notes."""
    from md_to_word.i18n import t

    runtime_only = (
        "gate.bib.literal_polyphonic",
        "gate.csl.not_builtin",
        "pipeline.git_inputs_incomplete",
        "pipeline.stale_output",
    )
    assert all(t(code, "zh") and t(code, "en") for code in runtime_only)
    text = MANUAL.read_text(encoding="utf-8")
    assert not [code for code in runtime_only if code in text]
    for phrase in (
        "follow the runtime notice to commit or move",
        "Readings absent from the built-in dictionary",
        "historical name",
        "external CSL",
    ):
        assert phrase.lower() not in text.lower(), phrase

    design = Path(md_to_word.__file__).resolve().parents[2] / "references" / "design.md"
    design_text = design.read_text(encoding="utf-8")
    assert "gate.bib.literal_polyphonic" in design_text
    assert "gate.csl.not_builtin" in design_text


def test_contract_points_at_the_single_manual() -> None:
    payload = contract_payload("zh")
    assert "guides" not in payload and "manuals" not in payload
    for lang in ("zh", "en"):
        out = contract_cheatsheet(lang)
        assert MANUAL.as_posix() in out.replace("\\", "/")
        assert "guide.md" not in out and "manual_en.md" not in out
        for name in ("zh-academic", "en-nature"):
            assert re.search(rf"{name}\s+\S+{name}\.txt", out), (
                f"没给 {name} 预设的路径"
            )


def test_agent_documents_do_not_use_section_number_cross_references() -> None:
    """Agent 文档就地写清规则，不靠 § 跳转。"""
    repo_root = Path(md_to_word.__file__).resolve().parents[2]
    docs = (repo_root / "SKILL.md", MANUAL)
    hits = [path.name for path in docs if "§" in path.read_text(encoding="utf-8")]
    assert not hits, f"这些 Agent 文档还有 § 章节引用：{hits}"


def test_manual_is_written_for_one_linear_reading() -> None:
    """手册面向一次通读：不靠静态目录或“见某节/上文/下文”带路。"""
    text = MANUAL.read_text(encoding="utf-8")
    assert "## 目录" not in text and "## Contents" not in text
    for phrase in ("见「", "做法见", "described above", "export as usual (below)", "see “"):
        assert phrase not in text, phrase


def test_every_flag_is_documented_somewhere() -> None:
    """加了参数却没人写进文档，用户看 --help 也只有一行，出了事只能来问。"""
    from md_to_word.cli import build_parser

    DELIBERATELY_HIDDEN = set()
    SHORT_FORM = {"--format": "-f", "--output": "-o"}

    repo_root = Path(md_to_word.__file__).resolve().parents[2]
    corpus = "\n".join([
        (repo_root / "SKILL.md").read_text(encoding="utf-8"),
        MANUAL.read_text(encoding="utf-8"),
    ])

    flags = sorted({
        opt
        for action in build_parser("zh")._actions
        for opt in action.option_strings
        if opt.startswith("--")
    } - {"--help"} - DELIBERATELY_HIDDEN)

    missing = [
        flag for flag in flags
        if not re.search(re.escape(SHORT_FORM.get(flag, flag)) + r"\b", corpus)
    ]
    assert not missing, f"这些参数没有任何文档提到：{missing}"
