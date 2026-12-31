"""Structured, privacy-safe information embedded in exported Word files.

The embedded record is a closed allowlist.  It may contain opaque hashes,
versions, timestamps and Git object ids, but never paths, commit messages,
branch/tag names, remotes, authors or free-form user labels.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from lxml import etree

from md_to_word.utils.xml import parse_xml

META_PART = "customXml/mdw_meta.xml"
EXPORT_INFO_ELEMENT = "export-info"
EXPORT_INFO_SCHEMA = 1

_SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_RAW_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_COMMIT_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_PRESET_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_VERSION_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.+_-]{0,63}$")
_DOC_LANGS = {"zh", "zh-tw", "en"}
_REQUIRED_DOCX_PARTS = {"[Content_Types].xml", "_rels/.rels", "word/document.xml"}


class ExportInfoError(ValueError):
    """A DOCX is unreadable or carries no usable md-to-word export record."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def canonical_json(value: Any) -> str:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )


def hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def normalize_exported_at(value: str) -> str:
    """Validate an override clock used by deterministic tests."""

    if not isinstance(value, str) or not _UTC_RE.fullmatch(value):
        raise ValueError("exported_at must be UTC RFC3339 seconds, e.g. 2026-01-02T03:04:05Z")
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        raise ValueError("exported_at is not a valid UTC timestamp") from exc
    return value


def make_build_id(components: dict[str, Any]) -> str:
    """Hash effective inputs into an opaque, stable build identity."""

    return "sha256:" + hash_bytes(canonical_json(components).encode("utf-8"))


def _format_block(format_source: str, format_sha256: str) -> dict[str, str]:
    if format_source.startswith("preset:"):
        preset = format_source.split(":", 1)[1]
        if _PRESET_RE.fullmatch(preset):
            return {"kind": "preset", "id": preset, "sha256": format_sha256}
    return {"kind": "file", "sha256": format_sha256}


def make_export_info(
    *,
    tool_version: str,
    exported_at: str,
    build_components: dict[str, Any],
    format_source: str,
    format_content: str,
    doc_lang: str,
    vcs: Optional[dict[str, object]] = None,
) -> dict[str, Any]:
    """Build the exact object that will be serialized into ``mdw_meta.xml``."""

    info: dict[str, Any] = {
        "schema": EXPORT_INFO_SCHEMA,
        "tool": {"name": "md-to-word", "version": tool_version},
        "exported_at": normalize_exported_at(exported_at),
        "build_id": make_build_id(build_components),
        "format": _format_block(format_source, hash_bytes(format_content.encode("utf-8"))),
        "doc_lang": doc_lang,
        "vcs": vcs,
    }
    return validate_export_info(info)


def validate_export_info(raw: Any) -> dict[str, Any]:
    """Validate an embedded object and return only allowlisted fields.

    This is used on both write and read.  The schema is closed: malformed,
    missing or unexpected content is rejected instead of being converted or
    echoed to a caller.
    """

    if not isinstance(raw, dict) or set(raw) != {
        "schema", "tool", "exported_at", "build_id", "format", "doc_lang", "vcs",
    }:
        raise ExportInfoError("info.invalid_metadata")
    schema = raw.get("schema")
    if type(schema) is not int or schema != EXPORT_INFO_SCHEMA:
        raise ExportInfoError("info.unsupported_schema")

    tool = raw.get("tool")
    if (
        not isinstance(tool, dict)
        or set(tool) != {"name", "version"}
        or tool.get("name") != "md-to-word"
    ):
        raise ExportInfoError("info.invalid_metadata")
    version = tool.get("version")
    if not isinstance(version, str) or not _VERSION_RE.fullmatch(version):
        raise ExportInfoError("info.invalid_metadata")

    exported_at = raw.get("exported_at")
    if not isinstance(exported_at, str):
        raise ExportInfoError("info.invalid_metadata")
    exported_at = normalize_exported_at(exported_at)

    build_id = raw.get("build_id")
    if not isinstance(build_id, str) or not _SHA256_RE.fullmatch(build_id):
        raise ExportInfoError("info.invalid_metadata")

    fmt = raw.get("format")
    if not isinstance(fmt, dict) or "kind" not in fmt or "sha256" not in fmt:
        raise ExportInfoError("info.invalid_metadata")
    kind = fmt.get("kind")
    fmt_hash = fmt.get("sha256")
    if not isinstance(fmt_hash, str) or not _RAW_SHA256_RE.fullmatch(fmt_hash):
        raise ExportInfoError("info.invalid_metadata")
    if kind == "preset":
        if set(fmt) != {"kind", "id", "sha256"}:
            raise ExportInfoError("info.invalid_metadata")
        preset = fmt.get("id")
        if not isinstance(preset, str) or not _PRESET_RE.fullmatch(preset):
            raise ExportInfoError("info.invalid_metadata")
        clean_format = {"kind": "preset", "id": preset, "sha256": fmt_hash}
    elif kind == "file":
        if set(fmt) != {"kind", "sha256"}:
            raise ExportInfoError("info.invalid_metadata")
        clean_format = {"kind": "file", "sha256": fmt_hash}
    else:
        raise ExportInfoError("info.invalid_metadata")

    doc_lang = raw.get("doc_lang")
    if doc_lang not in _DOC_LANGS:
        raise ExportInfoError("info.invalid_metadata")

    vcs = raw.get("vcs")
    clean_vcs: Optional[dict[str, Any]] = None
    if vcs is not None:
        if (
            not isinstance(vcs, dict)
            or set(vcs) != {"type", "commit", "dirty"}
            or vcs.get("type") != "git"
        ):
            raise ExportInfoError("info.invalid_metadata")
        commit = vcs.get("commit")
        dirty = vcs.get("dirty")
        if commit is not None and (
            not isinstance(commit, str) or not _COMMIT_RE.fullmatch(commit)
        ):
            raise ExportInfoError("info.invalid_metadata")
        if not isinstance(dirty, bool):
            raise ExportInfoError("info.invalid_metadata")
        if commit is None and not dirty:
            raise ExportInfoError("info.invalid_metadata")
        clean_vcs = {"type": "git", "commit": commit, "dirty": dirty}

    return {
        "schema": EXPORT_INFO_SCHEMA,
        "tool": {"name": "md-to-word", "version": version},
        "exported_at": exported_at,
        "build_id": build_id,
        "format": clean_format,
        "doc_lang": doc_lang,
        "vcs": clean_vcs,
    }


def with_capture_state(info: dict[str, Any]) -> dict[str, Any]:
    """给读取结果补上便于程序判断的正向字段 `vcs.inputs_captured`。"""
    vcs = info.get("vcs")
    if not isinstance(vcs, dict):
        return info
    return {
        **info,
        "vcs": {
            **vcs,
            "inputs_captured": (
                vcs.get("commit") is not None and not bool(vcs.get("dirty"))
            ),
        },
    }


def _find_meta_root(archive: zipfile.ZipFile):
    """Find our metadata part, including after Word renames it to customXml/itemN.xml."""

    names = archive.namelist()
    candidates: list[str] = []
    if META_PART in names:
        candidates.append(META_PART)
    candidates.extend(
        name for name in sorted(names)
        if name.startswith("customXml/")
        and "/_rels/" not in name
        and name.endswith(".xml")
        and not Path(name).name.startswith("itemProps")
        and name != META_PART
    )
    for name in candidates:
        try:
            root = parse_xml(archive.read(name))
        except (KeyError, etree.XMLSyntaxError):
            if name == META_PART:
                raise ExportInfoError("info.invalid_metadata") from None
            continue
        if root.tag == "mdw-meta":
            return root
    raise ExportInfoError("info.not_mdw_product")


def _read_export_info_from_zip(archive: zipfile.ZipFile) -> dict[str, Any]:
    if not _REQUIRED_DOCX_PARTS.issubset(archive.namelist()):
        raise ExportInfoError("info.not_docx")
    meta = _find_meta_root(archive)
    if meta.get("kind") != "product":
        raise ExportInfoError("info.not_mdw_product")

    info_el = meta.find(EXPORT_INFO_ELEMENT)
    if info_el is None or not (info_el.text or "").strip():
        raise ExportInfoError("info.incomplete_metadata")

    try:
        payload = json.loads(info_el.text or "")
        return validate_export_info(payload)
    except ExportInfoError:
        raise
    except (ValueError, TypeError) as exc:
        raise ExportInfoError("info.invalid_metadata") from exc


def read_export_info(docx_path: Path | str) -> dict[str, Any]:
    """Read the current embedded export record from a md-to-word product."""

    path = Path(docx_path)
    try:
        with zipfile.ZipFile(path) as archive:
            return _read_export_info_from_zip(archive)
    except zipfile.BadZipFile as exc:
        raise ExportInfoError("info.not_docx") from exc
    except (RuntimeError, NotImplementedError, EOFError) as exc:
        raise ExportInfoError("info.not_docx") from exc


_SINGLE_READ_MAX_BYTES = 64 * 1024 * 1024


def read_export_info_with_hash(docx_path: Path | str) -> tuple[dict[str, Any], str]:
    """Read the export record and ``sha256:<hex>`` from one consistent snapshot.

    For files up to 64 MiB, reads the bytes once so the hash and parsed record
    always describe the exact same content (avoiding a double read and TOCTOU
    mismatch). Larger files fall back to streaming hash + path-based zip read.
    """

    path = Path(docx_path)
    size = path.stat().st_size
    if size <= _SINGLE_READ_MAX_BYTES:
        data = path.read_bytes()
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                record = _read_export_info_from_zip(archive)
        except zipfile.BadZipFile as exc:
            raise ExportInfoError("info.not_docx") from exc
        except (RuntimeError, NotImplementedError, EOFError) as exc:
            raise ExportInfoError("info.not_docx") from exc
        return record, "sha256:" + hash_bytes(data)

    record = read_export_info(path)
    return record, file_sha256(path)


def format_for_embedding(info: dict[str, Any]) -> str:
    """Canonical serialization for tests and the XML writer."""

    return canonical_json(validate_export_info(info))


def file_sha256(path: Path | str) -> str:
    return "sha256:" + hash_file(Path(path))
