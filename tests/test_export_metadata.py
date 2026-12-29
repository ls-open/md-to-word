"""Embedded export information: safe fields, Git context, and `info`."""

from __future__ import annotations

import json
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
from docx import Document as make_docx

from md_to_word.cli import main as cli_main
from md_to_word.config import get_presets_dir
from md_to_word.export_meta import ExportInfoError, read_export_info
from md_to_word.pipeline import ExportOptions, run_export_pipeline


FIXED_TIME = "2026-01-02T03:04:05Z"


def _manuscript(folder: Path, name: str = "m.md") -> Path:
    path = folder / name
    path.write_text("%% 文档标题 测试\n\n# 一\n\n正文。\n", encoding="utf-8")
    return path


def _custom_format(folder: Path, name: str = "secret-university-format.txt") -> Path:
    target = folder / name
    shutil.copyfile(get_presets_dir() / "zh-academic.txt", target)
    return target


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True, capture_output=True, text=True,
    )
    return proc.stdout.strip()


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    repo = tmp_path / "private-project-name"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "Secret Author")
    _git(repo, "config", "user.email", "secret@example.invalid")
    return repo


def test_export_record_contains_only_allowlisted_metadata(tmp_path: Path) -> None:
    manuscript = _manuscript(tmp_path, "private-manuscript-name.md")
    fmt = _custom_format(tmp_path)
    out = tmp_path / "private-output-name.docx"

    result = run_export_pipeline(ExportOptions(
        input_path=manuscript,
        output_path=out,
        format_path=fmt,
        exported_at=FIXED_TIME,
    ))

    assert result.ok, result.errors
    info = read_export_info(out)
    assert info["complete"] is True
    assert info["tool"] == {"name": "md-to-word", "version": __import__("md_to_word").__version__}
    assert info["exported_at"] == FIXED_TIME
    assert info["build_id"].startswith("sha256:")
    assert info["format"]["kind"] == "file"
    assert "id" not in info["format"]
    assert info["doc_lang"] == "zh"
    assert info["vcs"] is None

    with zipfile.ZipFile(out) as archive:
        meta = archive.read("customXml/mdw_meta.xml").decode("utf-8")
        core = archive.read("docProps/core.xml").decode("utf-8")
    for secret in (
        "private-manuscript-name", "private-output-name", str(tmp_path),
        "secret-university-format", "Secret Author", "secret@example.invalid",
    ):
        assert secret not in meta
        assert secret not in core


def test_build_identity_is_stable_while_export_time_is_honest(tmp_path: Path) -> None:
    manuscript = _manuscript(tmp_path)
    first = tmp_path / "first.docx"
    second = tmp_path / "second.docx"
    for out, when in ((first, "2026-01-02T03:04:05Z"), (second, "2027-02-03T04:05:06Z")):
        result = run_export_pipeline(ExportOptions(
            input_path=manuscript, output_path=out,
            preset="zh-academic", exported_at=when,
        ))
        assert result.ok, result.errors

    a, b = read_export_info(first), read_export_info(second)
    assert a["build_id"] == b["build_id"]
    assert a["exported_at"] != b["exported_at"]
    assert first.read_bytes() != second.read_bytes()


def test_git_context_records_commit_without_message_or_identity(git_repo: Path) -> None:
    manuscript = _manuscript(git_repo, "paper.md")
    _git(git_repo, "add", "paper.md")
    _git(git_repo, "commit", "-q", "-m", "TOP SECRET REVIEWER SUBJECT")
    commit = _git(git_repo, "rev-parse", "HEAD")
    out = git_repo / "paper.docx"

    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=out, preset="zh-academic",
        exported_at=FIXED_TIME,
    ))

    assert result.ok, result.errors
    info = read_export_info(out)
    assert info["vcs"] == {"type": "git", "commit": commit, "dirty": False}
    with zipfile.ZipFile(out) as archive:
        meta = archive.read("customXml/mdw_meta.xml").decode("utf-8")
    assert commit in meta
    for secret in (
        "TOP SECRET REVIEWER SUBJECT", "Secret Author", "secret@example.invalid",
        "private-project-name", "paper.md", str(git_repo),
    ):
        assert secret not in meta


def test_git_clean_state_is_scoped_to_build_inputs(git_repo: Path) -> None:
    manuscript = _manuscript(git_repo, "paper.md")
    (git_repo / "unrelated.md").write_text("other project\n", encoding="utf-8")
    _git(git_repo, "add", "paper.md", "unrelated.md")
    _git(git_repo, "commit", "-q", "-m", "initial")
    (git_repo / "unrelated.md").write_text("uncommitted other project\n", encoding="utf-8")

    clean_out = git_repo / "clean.docx"
    clean = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=clean_out, preset="zh-academic",
        exported_at=FIXED_TIME,
    ))
    assert clean.ok, clean.errors
    assert read_export_info(clean_out)["vcs"]["dirty"] is False

    manuscript.write_text(manuscript.read_text(encoding="utf-8") + "\n改了一句。\n", encoding="utf-8")
    dirty_out = git_repo / "dirty.docx"
    dirty = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=dirty_out, preset="zh-academic",
        exported_at=FIXED_TIME,
    ))
    assert dirty.ok, dirty.errors
    assert read_export_info(dirty_out)["vcs"]["dirty"] is True


def test_git_clean_state_checks_the_original_custom_csl(git_repo: Path) -> None:
    (git_repo / "refs.bib").write_text(
        "@article{a2020, author={Doe, Jane}, title={A Paper}, journal={J}, year={2020}}\n",
        encoding="utf-8",
    )
    csl = git_repo / "private-style.csl"
    csl.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<style xmlns="http://purl.org/net/xbiblio/csl" class="in-text" version="1.0">\n'
        "<info><title>Mine</title><id>http://example.com/mine</id></info>\n"
        '<citation><layout><text variable="title"/></layout></citation>\n'
        '<bibliography hanging-indent="true">\n'
        '<layout><text variable="title"/></layout></bibliography></style>\n',
        encoding="utf-8",
    )
    manuscript = git_repo / "paper.md"
    manuscript.write_text(
        "---\nbibliography: refs.bib\ncsl: private-style.csl\n---\n\n"
        "# 一 引言\n\n见 [@a2020]。\n\n%% 参考文献标题 参考文献\n",
        encoding="utf-8",
    )
    _git(git_repo, "add", "paper.md", "refs.bib", "private-style.csl")
    _git(git_repo, "commit", "-q", "-m", "initial")

    clean_out = git_repo / "clean.docx"
    clean = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=clean_out, preset="zh-academic",
        exported_at=FIXED_TIME,
    ))
    assert clean.ok, clean.errors
    assert read_export_info(clean_out)["vcs"]["dirty"] is False

    # 规范化会剥掉 hanging-indent，临时副本甚至与修改前一致；Git 检查仍必须看源文件。
    csl.write_text(
        csl.read_text(encoding="utf-8").replace(
            'hanging-indent="true"', 'hanging-indent="false"'
        ),
        encoding="utf-8",
    )
    dirty_out = git_repo / "dirty.docx"
    dirty = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=dirty_out, preset="zh-academic",
        exported_at=FIXED_TIME,
    ))
    assert dirty.ok, dirty.errors
    assert read_export_info(dirty_out)["vcs"]["dirty"] is True


def test_git_clean_state_does_not_ignore_an_input_excluded_by_gitignore(
    git_repo: Path,
) -> None:
    (git_repo / ".gitignore").write_text("private-refs.bib\n", encoding="utf-8")
    (git_repo / "private-refs.bib").write_text(
        "@article{a2020, author={Doe, Jane}, title={A Paper}, journal={J}, year={2020}}\n",
        encoding="utf-8",
    )
    manuscript = git_repo / "paper.md"
    manuscript.write_text(
        "---\nbibliography: private-refs.bib\n---\n\n"
        "# 一 引言\n\n见 [@a2020]。\n\n%% 参考文献标题 参考文献\n",
        encoding="utf-8",
    )
    _git(git_repo, "add", "paper.md", ".gitignore")
    _git(git_repo, "commit", "-q", "-m", "initial")

    out = git_repo / "paper.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=out, preset="zh-academic",
        exported_at=FIXED_TIME,
    ))
    assert result.ok, result.errors
    assert read_export_info(out)["vcs"]["dirty"] is True


def test_a_repository_without_commits_records_no_fake_hash(git_repo: Path) -> None:
    manuscript = _manuscript(git_repo, "paper.md")
    out = git_repo / "paper.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=out, preset="zh-academic",
        exported_at=FIXED_TIME,
    ))
    assert result.ok, result.errors
    assert read_export_info(out)["vcs"] == {
        "type": "git", "commit": None, "dirty": True,
    }


def test_blind_review_does_not_embed_git_context(git_repo: Path) -> None:
    manuscript = _manuscript(git_repo, "paper.md")
    _git(git_repo, "add", "paper.md")
    _git(git_repo, "commit", "-q", "-m", "initial")
    commit = _git(git_repo, "rev-parse", "HEAD")
    out = git_repo / "blind.docx"

    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=out, preset="zh-academic",
        blind_review=True, exported_at=FIXED_TIME,
    ))
    assert result.ok, result.errors
    assert read_export_info(out)["vcs"] is None
    with zipfile.ZipFile(out) as archive:
        assert commit not in archive.read("customXml/mdw_meta.xml").decode("utf-8")


def test_info_cli_reads_embedded_record_as_json(tmp_path: Path, capsys) -> None:
    manuscript = _manuscript(tmp_path)
    out = tmp_path / "paper.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=out, preset="zh-academic",
        exported_at=FIXED_TIME,
    ))
    assert result.ok, result.errors

    code = cli_main(["info", str(out), "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["ok"] is True
    assert payload["exported_at"] == FIXED_TIME
    assert payload["format"]["id"] == "zh-academic"
    assert payload["file_sha256"].startswith("sha256:")


def test_info_rejects_an_external_docx(tmp_path: Path, capsys) -> None:
    external = tmp_path / "external.docx"
    make_docx().save(external)
    code = cli_main(["info", str(external), "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 1
    assert payload["ok"] is False
    assert payload["error"]["code"] == "info.not_mdw_product"


def test_legacy_v6_product_is_read_with_limited_fields(tmp_path: Path) -> None:
    manuscript = _manuscript(tmp_path)
    out = tmp_path / "legacy.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=out, preset="zh-academic",
        exported_at=FIXED_TIME,
    ))
    assert result.ok, result.errors

    legacy = tmp_path / "legacy-trimmed.docx"
    with zipfile.ZipFile(out) as src, zipfile.ZipFile(legacy, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "customXml/mdw_meta.xml":
                text = data.decode("utf-8")
                text = text.replace('version="2"', 'version="1"')
                start = text.index("<export-info>")
                end = text.index("</export-info>") + len("</export-info>")
                data = (text[:start] + text[end:]).encode("utf-8")
            if item.filename == "docProps/core.xml":
                text = data.decode("utf-8")
                marker = "<dc:description></dc:description>"
                if marker in text:
                    text = text.replace(marker, "<dc:description>md-to-word 6.0.0</dc:description>")
                data = text.encode("utf-8")
            dst.writestr(item, data)

    info = read_export_info(legacy)
    assert info["metadata_version"] == 1
    assert info["complete"] is False
    assert info["tool"] == {"name": "md-to-word", "version": "6.0.0"}
    assert info["exported_at"] is None
    assert info["vcs"] is None


def test_export_record_survives_base_template_injection(tmp_path: Path) -> None:
    from tests.test_base_inject import _school_base

    manuscript = tmp_path / "with-base.md"
    manuscript.write_text(
        "# 第一章 元数据保留验证\n\n这是正文里的唯一标记句，不会出现在学校底模中。\n",
        encoding="utf-8",
    )
    base = _school_base(tmp_path / "base.docx", sections=2)
    out = tmp_path / "with-base.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript,
        output_path=out,
        preset="zh-academic",
        base_template=base,
        cover_sections=1,
        exported_at=FIXED_TIME,
    ))
    assert result.ok, result.errors
    info = read_export_info(out)
    assert info["complete"] is True
    assert info["exported_at"] == FIXED_TIME
    assert info["build_id"].startswith("sha256:")


def test_invalid_embedded_record_is_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "bad.docx"
    with zipfile.ZipFile(bad, "w") as archive:
        archive.writestr("customXml/mdw_meta.xml", '<mdw-meta version="2" kind="product"><export-info>{bad json</export-info></mdw-meta>')
    with pytest.raises(ExportInfoError) as exc:
        read_export_info(bad)
    assert exc.value.code == "info.invalid_metadata"


def test_word_renamed_customxml_part_is_still_readable(tmp_path: Path) -> None:
    """Word re-saves mdw_meta.xml as customXml/item1.xml without changing its content."""
    from md_to_word.template.decor import read_header_styles_meta, read_meta_kind

    manuscript = _manuscript(tmp_path)
    out = tmp_path / "original.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=out, preset="zh-academic",
        exported_at=FIXED_TIME,
    ))
    assert result.ok, result.errors

    renamed = tmp_path / "word-saved.docx"
    with zipfile.ZipFile(out) as src, zipfile.ZipFile(renamed, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            name = "customXml/item1.xml" if item.filename == "customXml/mdw_meta.xml" else item.filename
            dst.writestr(name, data)

    info = read_export_info(renamed)
    assert info["complete"] is True
    assert info["exported_at"] == FIXED_TIME
    assert read_meta_kind(renamed) == "product"
    assert read_header_styles_meta(renamed) is not None
