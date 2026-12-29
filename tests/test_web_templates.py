"""官网展示页（`docs/`）必须与真实预设、稿件契约、以及现场导出的成品对得上。

页面是静态的：没有后端，只有 `web/build.py` 生成出来的 html 与四份成品。于是它是预设的
**第四份真相源**（CLI / MCP / 包里 / 展示页）——新增 `zh-tw-academic` 那一轮，CLI 与 MCP
都跟上了，官网样张页还停在三个模板，没人报错，因为没有任何东西在检查它。

这里锁住这些事实：
- 每个模板引用的预设真的存在（preset 名字写错时，导出会退回默认预设悄悄跑通）；
- 样张字段齐全（页面靠它们渲染，缺一个就是空白块）；
- 样张拼出来的 Markdown 自己能过预检——样张是给人抄的，它自己不合规就没有说服力；
- 页面里的卡片与下载链接，和模板清单一一对应；
- **提交进仓库的 .docx 与现场重新导出拥有相同正文、样式、图片、关系与构建标识**——
  页面上那四份「真导出」经得起复核，一旦谁改了样张却忘了重建产物，这条就红；
- 首页图走包内 pypdfium2 渲染器；`--strict` 构建在 PDF 缺失时返回非零。

只有 docx 重导出（不渲染 PDF），所以在没有 Word 的机器上也能跑。
"""

from __future__ import annotations

import importlib.util
import re
import sys
import zipfile
from pathlib import Path

import pytest

from md_to_word.config import resolve_preset_path
from md_to_word.validator.check import validate_manuscript

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCS = REPO_ROOT / "docs"
ASSETS = DOCS / "assets"
FIELD_KEYS = (
    "doc_title",
    "abstract",
    "keywords",
    "intro_heading",
    "intro_body",
    "equation",
    "table_caption",
    "table_content",
    "table_note",
    "conclusion_heading",
    "conclusion_body",
    "references",
)


def _load(module: str):
    """`web/` 不是一个包，两个模块都是裸脚本；按文件加载，不往全局 sys.path 塞路径。

    `build.py` 里是延迟 `from catalog import …`，所以把 catalog 注册进 sys.modules，
    后面的导入自然命中同一份，不用为它改造生产脚本。
    """
    if module == "catalog" and "catalog" in sys.modules:
        return sys.modules["catalog"]
    path = REPO_ROOT / "web" / f"{module}.py"
    name = f"_md2w_web_{module}"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[name] = loaded
    try:
        spec.loader.exec_module(loaded)
    except Exception:
        sys.modules.pop(name, None)
        raise
    if module == "catalog":
        sys.modules["catalog"] = loaded
    return loaded


@pytest.fixture(scope="module")
def catalog():
    return _load("catalog")


@pytest.fixture(scope="module")
def build():
    return _load("build")


def test_every_template_points_at_a_real_preset(catalog) -> None:
    """模板引用的预设必须真的存在——preset 名字写错时，导出会退回默认预设悄悄跑通。"""
    for tpl_id, tpl in catalog.TEMPLATES.items():
        assert tpl["id"] == tpl_id, f"{tpl_id} 的 id 字段与键不一致"
        path = Path(tpl["preset_file"])
        assert path.is_file(), f"{tpl_id} 指向的预设文件不存在：{path}"
        resolved = resolve_preset_path(tpl["preset_name"])
        assert resolved is not None and resolved.is_file(), (
            f"{tpl_id} 的 preset_name「{tpl['preset_name']}」不是内置预设"
        )


def test_template_metadata_is_complete(catalog) -> None:
    """页面直接读这些字段，缺一个就是空白块。"""
    for tpl_id, tpl in catalog.TEMPLATES.items():
        for key in ("name", "badge", "desc", "header_content"):
            assert str(tpl.get(key, "")).strip(), f"{tpl_id} 缺少 {key}"
        for key in FIELD_KEYS:
            assert str(tpl.get(key, "")).strip(), f"{tpl_id} 缺少样张字段 {key}"
        assert tpl.get("specs_zh"), f"{tpl_id} 缺少 specs_zh"


@pytest.mark.parametrize("tpl_id", ["zh-journal", "zh-tw-journal", "zh-report", "en-paper"])
def test_sample_manuscript_passes_preflight(catalog, tpl_id: str, tmp_path: Path) -> None:
    """样张是给人抄的：它拼出来的 Markdown + format 必须自己先过预检。"""
    tpl = catalog.TEMPLATES[tpl_id]
    markdown = catalog._assemble_markdown(
        template_id=tpl_id,
        doc_title=tpl["doc_title"],
        abstract=tpl["abstract"],
        keywords=tpl["keywords"],
        intro_heading=tpl["intro_heading"],
        intro_body=tpl["intro_body"],
        equation=tpl["equation"],
        table_caption=tpl["table_caption"],
        table_content=tpl["table_content"],
        table_note=tpl["table_note"],
        conclusion_heading=tpl["conclusion_heading"],
        conclusion_body=tpl["conclusion_body"],
        references=tpl["references"],
    )
    format_text = catalog._build_dynamic_format(tpl_id, tpl["header_content"])

    manuscript = tmp_path / "m.md"
    manuscript.write_text(markdown, encoding="utf-8")
    requirements = tmp_path / "format.txt"
    requirements.write_text(format_text, encoding="utf-8")

    report = validate_manuscript(
        manuscript,
        spec_path=requirements,
        lang="en" if tpl_id == "en-paper" else "zh",
    )
    assert report.valid, f"{tpl_id} 的样张过不了预检：{report.errors}"


def test_dynamic_header_is_a_top_level_declaration(catalog) -> None:
    """页眉必须写在顶层，而不是被塞进某一节。

    预设 `zh-academic` 末尾声明了封面/前置两节，节级键叫 `封面页眉内容：无`。旧代码用
    子串找 `页眉内容：`，把这两行当成顶层页眉一起改掉，顶层反而没写——成品里一行页眉
    都没有，页面上的「双线页眉」也就无从谈起。
    """
    for tpl_id, tpl in catalog.TEMPLATES.items():
        fmt = catalog._build_dynamic_format(tpl_id, tpl["header_content"])
        top = re.findall(r"^页眉内容：(.*)$", fmt, re.M)
        assert top == [tpl["header_content"]], f"{tpl_id} 的顶层页眉不对：{top}"
        for role, value in re.findall(r"^(封面页眉内容|前置页眉内容)：(.*)$", fmt, re.M):
            assert value == "无", f"{tpl_id} 的节级声明被改写了：{role}：{value}"


@pytest.mark.parametrize("tpl_id", ["zh-journal", "zh-tw-journal", "zh-report", "en-paper"])
def test_committed_sample_has_the_header_it_advertises(catalog, tpl_id: str) -> None:
    """页面上写着有页眉，下载的 .docx 里就得真有——格式生成了不等于写进了成品。"""
    with zipfile.ZipFile(ASSETS / f"{tpl_id}.docx") as z:
        assert "headerReference" in z.read("word/document.xml").decode("utf-8"), (
            f"{tpl_id}.docx 没有页眉引用"
        )
        headers = [n for n in z.namelist() if n.startswith("word/header")]
        assert headers, f"{tpl_id}.docx 没有页眉部件"
        text = "".join(z.read(n).decode("utf-8") for n in headers)
        content = catalog.TEMPLATES[tpl_id]["header_content"]
        assert content in text, f"{tpl_id}.docx 的页眉文字不是样张声明的那一行"


def test_page_offers_every_template(catalog) -> None:
    """页面是生成物，少一套不会报错——只是那套模板在页面上根本不存在。"""
    html = (DOCS / "index.html").read_text(encoding="utf-8")
    for tpl_id in catalog.TEMPLATES:
        for needle in (
            f'id="tab-{tpl_id}"',
            f'id="panel-{tpl_id}"',
            f'href="assets/{tpl_id}.docx"',
            f'href="assets/{tpl_id}.pdf"',
        ):
            assert needle in html, f"页面缺少 {needle}"


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="提交的产物是在 macOS 上生成的；deflate 压缩流的字节取决于 zlib 的实现与版本，"
           "换平台必然不同（内容一致、字节不同）。这条检查的是「源码与产物同步」，"
           "在 ubuntu / macOS 上跑就够了",
)
@pytest.mark.parametrize("tpl_id", ["zh-journal", "zh-tw-journal", "zh-report", "en-paper"])
def test_committed_docx_matches_a_fresh_export(catalog, build, tpl_id: str, tmp_path: Path) -> None:
    """页面上写着「这不是效果图」——那就得能复核。

    提交进仓库的那份 .docx，必须包含当前规范的结构化导出记录，并与现场导出拥有相同的
    正文、样式、图片、关系和构建标识。只有真实导出时间允许不同。
    """
    from md_to_word.export_meta import read_export_info

    committed = ASSETS / f"{tpl_id}.docx"
    assert committed.is_file(), f"缺少 {committed.relative_to(REPO_ROOT)}：先跑 python3 web/build.py"

    tpl = catalog.TEMPLATES[tpl_id]
    out = tmp_path / f"{tpl_id}.docx"
    ok, _ = build._export(
        build._assemble(tpl),
        catalog._build_dynamic_format(tpl_id, tpl["header_content"]),
        out,
        pdf=False,
    )
    assert ok, f"{tpl_id} 重导出失败"

    committed_record = read_export_info(committed)
    fresh_record = read_export_info(out)
    assert committed_record["exported_at"]
    assert committed_record["build_id"] == fresh_record["build_id"]
    for key in ("schema", "tool", "format", "doc_lang", "vcs"):
        assert committed_record[key] == fresh_record[key], key

    def parts(path: Path) -> dict[str, bytes]:
        with zipfile.ZipFile(path) as archive:
            return {
                name: archive.read(name)
                for name in archive.namelist()
                if name != "customXml/mdw_meta.xml"
            }

    assert parts(out) == parts(committed), (
        f"{tpl_id}.docx 的文档内容与现场导出一致性失败：样张改过了？跑 python3 web/build.py 重建"
    )


def test_preview_image_uses_the_packaged_renderer(build, tmp_path: Path) -> None:
    """首页图与发版页图走同一条 pypdfium2 路径，输出是合法 PNG。"""
    out = tmp_path / "preview.png"
    assert build._pdf_to_png(ASSETS / "zh-journal.pdf", out)
    assert out.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_page_is_up_to_date(catalog, build) -> None:
    """页面是生成的：改了 `catalog.py` 或 `page.html` 而没重建，用户看到的就是旧页面。"""
    templates = catalog.TEMPLATES
    built = {t for t in templates if (ASSETS / f"{t}.docx").exists()}
    expected = build._render_page(templates, built)
    actual = (DOCS / "index.html").read_text(encoding="utf-8")
    assert actual == expected, "docs/index.html 落后了：跑 python3 web/build.py 重建"


def test_strict_build_fails_when_a_pdf_is_missing(build, tmp_path: Path, monkeypatch) -> None:
    """发版调用 web/build.py --strict：任一 PDF/首页图未生成就不能返回 0。"""
    monkeypatch.setattr(build, "DOCS", tmp_path / "docs")
    monkeypatch.setattr(build, "ASSETS", tmp_path / "docs" / "assets")
    monkeypatch.setattr(build, "_templates", lambda: {"x": {"header_content": "H"}})
    monkeypatch.setattr(build, "_assemble", lambda tpl: "# t")
    monkeypatch.setattr(build, "_render_page", lambda templates, built: "<html>")

    def fake_export(md, fmt, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"docx")
        return True, False

    monkeypatch.setattr(build, "_export", fake_export)
    assert build.build(["x"], strict=True) == 1
    assert build.build(["x"], strict=False) == 0
