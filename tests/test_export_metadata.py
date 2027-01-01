"""Embedded export information: safe fields, Git context, and `info`."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from docx import Document as make_docx

import md_to_word
from md_to_word import vcs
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
    assert info["schema"] == 2
    assert "metadata_version" not in info
    assert "complete" not in info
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


@pytest.mark.skipif(sys.platform == "win32", reason="Windows 符号链接权限不稳定")
def test_git_capture_checks_both_a_symlink_and_its_target(git_repo: Path) -> None:
    """只提交目标文件不够；稿件实际引用的 symlink 也必须在提交里。"""
    assets = git_repo / "assets"
    assets.mkdir()
    target = assets / "figure.png"
    shutil.copyfile(
        Path(__file__).resolve().parent / "fixtures/images/tiny.png", target,
    )
    os.symlink("assets/figure.png", git_repo / "figure.png")
    manuscript = git_repo / "paper.md"
    manuscript.write_text(
        "# 一\n\n![](figure.png){width=1cm}\n\n正文。\n", encoding="utf-8",
    )
    _git(git_repo, "add", "paper.md", "assets/figure.png")
    _git(git_repo, "commit", "-qm", "target only")

    first = git_repo.parent / "first.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=first, preset="zh-academic",
    ))
    assert result.ok, result.errors
    assert read_export_info(first)["vcs"]["inputs_captured"] is False

    _git(git_repo, "add", "figure.png")
    _git(git_repo, "commit", "-qm", "include symlink")
    second = git_repo.parent / "second.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=second, preset="zh-academic",
    ))
    assert result.ok, result.errors
    assert read_export_info(second)["vcs"]["inputs_captured"] is True


def test_build_identity_normalizes_csl_newlines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Windows-crlf vs unix-lf checkout of a built-in CSL must keep the same build_id."""
    from md_to_word import pipeline as pipeline_mod
    from md_to_word.config import get_csl_dir

    manuscript = tmp_path / "cited.md"
    manuscript.write_text(
        "---\nbibliography: refs.bib\ncsl: apa.csl\n---\n\n# One\n\nText [@a].\n\n%% 参考文献标题 参考文献\n",
        encoding="utf-8",
    )
    (tmp_path / "refs.bib").write_text(
        "@book{a, author={A, B}, title={T}, year={2020}}\n",
        encoding="utf-8",
    )
    source = (get_csl_dir() / "apa.csl").read_text(encoding="utf-8")
    lf = tmp_path / "lf.csl"
    crlf = tmp_path / "crlf.csl"
    lf.write_bytes(source.replace("\r\n", "\n").encode("utf-8"))
    crlf.write_bytes(source.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8"))

    build_ids = []
    for index, csl_path in enumerate((lf, crlf)):
        monkeypatch.setattr(pipeline_mod, "resolve_builtin_csl", lambda _name, p=csl_path: p)
        out = tmp_path / f"out-{index}.docx"
        result = run_export_pipeline(ExportOptions(
            input_path=manuscript,
            output_path=out,
            preset="zh-academic",
            exported_at=FIXED_TIME,
        ))
        assert result.ok, result.errors
        build_ids.append(read_export_info(out)["build_id"])

    assert build_ids[0] == build_ids[1]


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
    assert info["vcs"] == {"type": "git", "commit": commit, "inputs_captured": True}
    with zipfile.ZipFile(out) as archive:
        assert commit in archive.read("customXml/mdw_meta.xml").decode("utf-8")
        for name in archive.namelist():
            if not name.endswith((".xml", ".rels")):
                continue
            xml = archive.read(name).decode("utf-8")
            for secret in (
                "TOP SECRET REVIEWER SUBJECT", "Secret Author", "secret@example.invalid",
                "private-project-name", "paper.md", str(git_repo),
            ):
                assert secret not in xml, (name, secret)


def test_repeated_deliveries_keep_commit_history_and_stable_content_identity(
    git_repo: Path,
) -> None:
    manuscript = _manuscript(git_repo, "paper.md")
    _git(git_repo, "add", "paper.md")
    _git(git_repo, "commit", "-q", "-m", "round 1")
    commit_a = _git(git_repo, "rev-parse", "HEAD")
    first = git_repo / "v1.docx"

    result_a = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=first, preset="zh-academic",
        exported_at=FIXED_TIME,
    ))
    assert result_a.ok, result_a.errors
    first_bytes = first.read_bytes()

    manuscript.write_text(
        manuscript.read_text(encoding="utf-8") + "\n第二轮修订。\n", encoding="utf-8",
    )
    dirty = git_repo / "v2-dirty.docx"
    result_dirty = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=dirty, preset="zh-academic",
        exported_at=FIXED_TIME,
    ))
    assert result_dirty.ok, result_dirty.errors

    _git(git_repo, "add", "paper.md")
    _git(git_repo, "commit", "-q", "-m", "round 2")
    commit_b = _git(git_repo, "rev-parse", "HEAD")
    second = git_repo / "v2.docx"
    result_b = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=second, preset="zh-academic",
        exported_at=FIXED_TIME,
    ))
    assert result_b.ok, result_b.errors

    info_a = md_to_word.read_export_info(first)
    info_dirty = md_to_word.read_export_info(dirty)
    info_b = md_to_word.read_export_info(second)
    assert info_a["vcs"] == {"type": "git", "commit": commit_a, "inputs_captured": True}
    assert info_dirty["vcs"] == {"type": "git", "commit": commit_a, "inputs_captured": False}
    assert info_b["vcs"] == {"type": "git", "commit": commit_b, "inputs_captured": True}
    assert info_a["build_id"] != info_b["build_id"]
    assert info_dirty["build_id"] == info_b["build_id"]
    assert first.read_bytes() == first_bytes


def test_git_context_uses_one_root_probe_and_one_status_probe(
    git_repo: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    manuscript = _manuscript(git_repo, "paper.md")
    _git(git_repo, "add", "paper.md")
    _git(git_repo, "commit", "-q", "-m", "initial")
    commit = _git(git_repo, "rev-parse", "HEAD")

    calls: list[tuple[str, ...]] = []
    real_git = vcs._git

    def counted(root: Path, *args: str):
        calls.append(args)
        return real_git(root, *args)

    monkeypatch.setattr(vcs, "_git", counted)
    assert vcs.detect_git_context(manuscript, [manuscript]) == {
        "type": "git", "commit": commit, "inputs_captured": True,
    }
    assert len(calls) == 2
    assert calls[0][:2] == ("rev-parse", "--show-toplevel")
    assert calls[1][0] == "status"


def test_git_failures_degrade_instead_of_blocking_export(
    git_repo: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    manuscript = _manuscript(git_repo, "paper.md")
    _git(git_repo, "add", "paper.md")
    _git(git_repo, "commit", "-q", "-m", "initial")
    commit = _git(git_repo, "rev-parse", "HEAD")

    real_git = vcs._git

    def status_fails(root: Path, *args: str):
        if args[0] == "status":
            return subprocess.CompletedProcess(["git", *args], 1, b"", b"")
        return real_git(root, *args)

    monkeypatch.setattr(vcs, "_git", status_fails)
    assert vcs.detect_git_context(manuscript, [manuscript]) == {
        "type": "git", "commit": commit, "inputs_captured": False,
    }

    def git_times_out(*_args, **_kwargs):
        raise subprocess.TimeoutExpired("git", 3)

    monkeypatch.setattr(vcs, "_git", git_times_out)
    assert vcs.detect_git_context(manuscript, [manuscript]) is None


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
    assert read_export_info(clean_out)["vcs"]["inputs_captured"] is True
    public = md_to_word.read_export_info(clean_out)
    assert public["vcs"]["inputs_captured"] is True
    assert not any(d.code == "pipeline.git_inputs_incomplete" for d in clean.diagnostics)

    manuscript.write_text(manuscript.read_text(encoding="utf-8") + "\n改了一句。\n", encoding="utf-8")
    dirty_out = git_repo / "dirty.docx"
    dirty = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=dirty_out, preset="zh-academic",
        exported_at=FIXED_TIME,
    ))
    assert dirty.ok, dirty.errors
    assert read_export_info(dirty_out)["vcs"]["inputs_captured"] is False
    assert any(d.code == "pipeline.git_inputs_incomplete" for d in dirty.diagnostics)
    assert any("当前提交未包含全部导出输入" in w for w in dirty.warnings)


def test_git_context_marks_external_user_inputs_as_unattested(git_repo: Path) -> None:
    manuscript = _manuscript(git_repo, "paper.md")
    _git(git_repo, "add", "paper.md")
    _git(git_repo, "commit", "-q", "-m", "initial")
    external_format = _custom_format(git_repo.parent, "external-format.txt")
    out = git_repo / "paper.docx"

    result = run_export_pipeline(ExportOptions(
        input_path=manuscript,
        output_path=out,
        format_path=external_format,
        exported_at=FIXED_TIME,
    ))

    assert result.ok, result.errors
    assert read_export_info(out)["vcs"] == {
        "type": "git",
        "commit": _git(git_repo, "rev-parse", "HEAD"),
        "inputs_captured": False,
    }


def test_git_context_ignores_repository_override_environment(
    git_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manuscript = _manuscript(git_repo, "paper.md")
    _git(git_repo, "add", "paper.md")
    _git(git_repo, "commit", "-q", "-m", "initial")
    expected = _git(git_repo, "rev-parse", "HEAD")

    other = tmp_path / "other-repository"
    other.mkdir()
    _git(other, "init", "-q")
    _git(other, "config", "user.name", "Other")
    _git(other, "config", "user.email", "other@example.invalid")
    (other / "other.txt").write_text("other\n", encoding="utf-8")
    _git(other, "add", "other.txt")
    _git(other, "commit", "-q", "-m", "other")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(other))
    monkeypatch.setenv("GIT_INDEX_FILE", str(other / ".git" / "index"))

    out = git_repo / "paper.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript,
        output_path=out,
        preset="zh-academic",
        exported_at=FIXED_TIME,
    ))

    assert result.ok, result.errors
    assert read_export_info(out)["vcs"] == {
        "type": "git", "commit": expected, "inputs_captured": True,
    }


def test_git_clean_state_treats_builtin_csl_as_packaged_input(git_repo: Path) -> None:
    (git_repo / "refs.bib").write_text(
        "@article{a2020, author={Doe, Jane}, title={A Paper}, journal={J}, year={2020}}\n",
        encoding="utf-8",
    )
    manuscript = git_repo / "paper.md"
    manuscript.write_text(
        "---\nbibliography: refs.bib\ncsl: apa.csl\n---\n\n"
        "# 一 引言\n\n见 [@a2020]。\n\n%% 参考文献标题 参考文献\n",
        encoding="utf-8",
    )
    _git(git_repo, "add", "paper.md", "refs.bib")
    _git(git_repo, "commit", "-q", "-m", "initial")
    commit = _git(git_repo, "rev-parse", "HEAD")
    # 同名本地文件不是输入，也不能覆盖包内受测样式；即使未跟踪也不影响捕获状态。
    (git_repo / "apa.csl").write_text("<style>local decoy", encoding="utf-8")

    out = git_repo / "clean.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=out, preset="zh-academic",
        exported_at=FIXED_TIME,
    ))
    assert result.ok, result.errors
    assert read_export_info(out)["vcs"] == {
        "type": "git", "commit": commit, "inputs_captured": True,
    }
    assert not any(d.code == "pipeline.git_inputs_incomplete" for d in result.diagnostics)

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
    assert read_export_info(out)["vcs"]["inputs_captured"] is False


def test_a_repository_without_commits_records_no_fake_hash(git_repo: Path) -> None:
    manuscript = _manuscript(git_repo, "paper.md")
    out = git_repo / "paper.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=out, preset="zh-academic",
        exported_at=FIXED_TIME,
    ))
    assert result.ok, result.errors
    assert read_export_info(out)["vcs"] == {
        "type": "git", "commit": None, "inputs_captured": False,
    }
    assert any(d.code == "pipeline.git_no_commit" for d in result.diagnostics)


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


def test_info_json_exposes_positive_input_capture_state(git_repo: Path, capsys) -> None:
    manuscript = _manuscript(git_repo, "paper.md")
    _git(git_repo, "add", "paper.md")
    _git(git_repo, "commit", "-q", "-m", "initial")

    clean_out = git_repo / "clean.docx"
    clean = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=clean_out, preset="zh-academic",
        exported_at=FIXED_TIME,
    ))
    assert clean.ok, clean.errors
    assert cli_main(["info", str(clean_out), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["vcs"]["inputs_captured"] is True

    manuscript.write_text(manuscript.read_text(encoding="utf-8") + "\n未提交。\n", encoding="utf-8")
    dirty_out = git_repo / "dirty.docx"
    dirty = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=dirty_out, preset="zh-academic",
        exported_at=FIXED_TIME,
    ))
    assert dirty.ok, dirty.errors
    assert cli_main(["info", str(dirty_out), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["vcs"]["inputs_captured"] is False


def test_info_rejects_an_external_docx(tmp_path: Path, capsys) -> None:
    external = tmp_path / "external.docx"
    make_docx().save(external)
    code = cli_main(["info", str(external), "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 1
    assert payload["ok"] is False
    assert payload["error"]["code"] == "info.not_mdw_product"


def test_product_without_current_export_record_is_rejected(tmp_path: Path, capsys) -> None:
    manuscript = _manuscript(tmp_path)
    out = tmp_path / "original.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=out, preset="zh-academic",
        exported_at=FIXED_TIME,
    ))
    assert result.ok, result.errors

    incomplete = tmp_path / "incomplete.docx"
    with zipfile.ZipFile(out) as src, zipfile.ZipFile(incomplete, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "customXml/mdw_meta.xml":
                text = data.decode("utf-8")
                start = text.index("<export-info>")
                end = text.index("</export-info>") + len("</export-info>")
                data = (text[:start] + text[end:]).encode("utf-8")
            dst.writestr(item, data)

    with pytest.raises(ExportInfoError) as exc:
        read_export_info(incomplete)
    assert exc.value.code == "info.incomplete_metadata"

    code = cli_main(["info", str(incomplete), "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 1
    assert payload["error"]["code"] == "info.incomplete_metadata"
    message = payload["error"]["message"].lower()
    assert "legacy" not in message
    assert "旧版" not in message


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
    assert info["schema"] == 2
    assert info["exported_at"] == FIXED_TIME
    assert info["build_id"].startswith("sha256:")


def test_invalid_embedded_record_is_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "bad.docx"
    make_docx().save(bad)
    with zipfile.ZipFile(bad, "a") as archive:
        archive.writestr("customXml/mdw_meta.xml", '<mdw-meta kind="product"><export-info>{bad json</export-info></mdw-meta>')
    with pytest.raises(ExportInfoError) as exc:
        read_export_info(bad)
    assert exc.value.code == "info.invalid_metadata"


def test_export_record_is_a_closed_current_schema(tmp_path: Path) -> None:
    manuscript = _manuscript(tmp_path)
    original = tmp_path / "original.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=original, preset="zh-academic",
        exported_at=FIXED_TIME,
    ))
    assert result.ok, result.errors

    def variant(name: str, transform) -> Path:
        target = tmp_path / name
        with zipfile.ZipFile(original) as src, zipfile.ZipFile(target, "w") as dst:
            for item in src.infolist():
                data = src.read(item.filename)
                if item.filename == "customXml/mdw_meta.xml":
                    data = transform(data.decode("utf-8")).encode("utf-8")
                dst.writestr(item, data)
        return target

    extra = variant(
        "extra.docx",
        lambda text: text.replace('"vcs":null}', '"vcs":null,"secret":"do-not-echo"}'),
    )
    with pytest.raises(ExportInfoError) as exc:
        read_export_info(extra)
    assert exc.value.code == "info.invalid_metadata"
    assert "do-not-echo" not in str(exc.value)

    for name, schema in (("legacy.docx", 1), ("future.docx", 3)):
        unsupported = variant(
            name, lambda text, value=schema: text.replace('"schema":2', f'"schema":{value}'),
        )
        with pytest.raises(ExportInfoError) as exc:
            read_export_info(unsupported)
        assert exc.value.code == "info.unsupported_schema"

    impossible_vcs = variant(
        "impossible-vcs.docx",
        lambda text: text.replace(
            '"vcs":null',
            '"vcs":{"type":"git","commit":null,"inputs_captured":true}',
        ),
    )
    with pytest.raises(ExportInfoError) as exc:
        read_export_info(impossible_vcs)
    assert exc.value.code == "info.invalid_metadata"


def test_info_rejects_a_plain_zip_with_a_forged_record(tmp_path: Path) -> None:
    manuscript = _manuscript(tmp_path)
    original = tmp_path / "original.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=original, preset="zh-academic",
        exported_at=FIXED_TIME,
    ))
    assert result.ok, result.errors
    with zipfile.ZipFile(original) as archive:
        meta = archive.read("customXml/mdw_meta.xml")

    forged = tmp_path / "forged.zip"
    with zipfile.ZipFile(forged, "w") as archive:
        archive.writestr("customXml/mdw_meta.xml", meta)
    with pytest.raises(ExportInfoError) as exc:
        read_export_info(forged)
    assert exc.value.code == "info.not_docx"


def test_info_maps_a_corrupt_member_to_a_stable_error(tmp_path: Path) -> None:
    manuscript = _manuscript(tmp_path)
    original = tmp_path / "original.docx"
    result = run_export_pipeline(ExportOptions(
        input_path=manuscript, output_path=original, preset="zh-academic",
        exported_at=FIXED_TIME,
    ))
    assert result.ok, result.errors

    corrupt = tmp_path / "corrupt.docx"
    with zipfile.ZipFile(original) as src, zipfile.ZipFile(corrupt, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "customXml/mdw_meta.xml":
                dst.writestr(item.filename, data, compress_type=zipfile.ZIP_STORED)
            else:
                dst.writestr(item, data)
    raw = bytearray(corrupt.read_bytes())
    needle = b'"md-to-word"'
    index = raw.find(needle)
    assert index >= 0
    raw[index + 1] = ord("X")
    corrupt.write_bytes(raw)

    with pytest.raises(ExportInfoError) as exc:
        read_export_info(corrupt)
    assert exc.value.code == "info.not_docx"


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
    assert info["schema"] == 2
    assert info["exported_at"] == FIXED_TIME
    assert read_meta_kind(renamed) == "product"
    assert read_header_styles_meta(renamed) is not None
