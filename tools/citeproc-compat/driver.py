#!/usr/bin/env python3
"""Differential harness: md-to-word's CSL engine vs citeproc-js.

Each case is a JSON file under `cases/`.  The same job (style, locale, CSL-JSON
items, citation clusters) is rendered twice:

* citeproc-js through `runner.cjs`;
* md-to-word through `CitationEngine`.

The outputs are normalized to runs (text + inline formatting) and compared.
A mismatch is a failure unless `known-differences.json` has an entry for it
with a reason and the content signature of that exact difference.  A matching
case with a stale allowlist entry is also a failure, and a full run fails if
any allowlist entry was not exercised.  citeproc-js warnings are failures too.

Run all cases:

    python tools/citeproc-compat/driver.py

Run one case:

    python tools/citeproc-compat/driver.py tools/citeproc-compat/cases/apa-basic.json
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterable, Sequence

TOOL_DIR = Path(__file__).resolve().parent
ROOT = TOOL_DIR.parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from md_to_word.transform.citations import CitationEngine, CiteRequest  # noqa: E402

CSL_DIR = SRC / "md_to_word" / "resources" / "csl"
LOCALE_DIR = SRC / "md_to_word" / "csl" / "data" / "locales"
RUNNER = TOOL_DIR / "runner.cjs"
ALLOWLIST = TOOL_DIR / "known-differences.json"

FLAGS = ("bold", "italic", "subscript", "superscript")
Run = tuple[str, tuple[str, ...]]
_SIGNATURE_RE = re.compile(r"^[0-9a-f]{64}$")


def _normalize_text(text: str) -> str:
    # Word/citeproc-js disagree on the flavour of space in a few places; keep
    # word spaces intact, but fold no-break spaces so a typographic choice does
    # not look like a content difference.
    text = text.replace("\u00a0", " ").replace("\u202f", " ")
    return unicodedata.normalize("NFC", text)


def _flags(fmt: dict) -> tuple[str, ...]:
    return tuple(flag for flag in FLAGS if fmt.get(flag))


def _merge_runs(runs: Iterable[Run]) -> list[Run]:
    merged: list[Run] = []
    for text, flags in runs:
        text = _normalize_text(text)
        if not text:
            continue
        flags = tuple(sorted(flags))
        if merged and merged[-1][1] == flags:
            merged[-1] = (merged[-1][0] + text, flags)
        else:
            merged.append((text, flags))
    return merged


def _trim_runs(runs: list[Run]) -> list[Run]:
    runs = list(runs)
    if runs and runs[0][0]:
        runs[0] = (runs[0][0].lstrip(), runs[0][1])
        if not runs[0][0]:
            runs.pop(0)
    if runs and runs[-1][0]:
        runs[-1] = (runs[-1][0].rstrip(), runs[-1][1])
        if not runs[-1][0]:
            runs.pop()
    return runs


def _segments_to_runs(segments: Sequence[tuple[str, dict]]) -> list[Run]:
    return _trim_runs(_merge_runs((text, _flags(fmt)) for text, fmt in segments))


_FIRST_FIELD_TAB = re.compile(r"^(\[[^\]]+\]|\([^)]+\)|\d+\.?)\t")


def _strip_first_field_tab(runs: list[Run]) -> list[Run]:
    """Our numeric bibliography writes `[1]\\tEntry`; citeproc-js has no tab.

    The tab is Word's hanging-indent column, not content. Whether the style
    puts a space after the number (`1. Entry`) or not (`1.Entry`, `[1]Entry`)
    is not visible after the tab, so the comparison normalizes it separately.
    """
    if runs:
        match = _FIRST_FIELD_TAB.match(runs[0][0])
        if match:
            text, flags = runs[0]
            runs[0] = (match.group(1) + text[match.end():], flags)
    return runs


_FIRST_FIELD_SPACE = re.compile(r"^(\[[^\]]+\]|\([^)]+\)|\d{1,3}\.?)\s+")


def _normalize_first_field_space(runs: list[Run]) -> list[Run]:
    """Treat the gap after a numeric first field as layout, not text."""
    if runs:
        match = _FIRST_FIELD_SPACE.match(runs[0][0])
        if match:
            text, flags = runs[0]
            runs[0] = (match.group(1) + text[match.end():], flags)
    return runs


_VOID_TAGS = {"br", "hr", "img", "meta", "link", "input"}


class _HTMLRuns(HTMLParser):
    """Turn citeproc-js HTML into the same run shape as our segments."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._stack: list[tuple[str, ...]] = []
        self.runs: list[Run] = []

    def _current(self) -> tuple[str, ...]:
        return self._stack[-1] if self._stack else ()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in _VOID_TAGS:
            return
        flags = set(self._current())
        if tag in ("i", "em"):
            flags.add("italic")
        elif tag in ("b", "strong"):
            flags.add("bold")
        elif tag == "sup":
            flags.add("superscript")
        elif tag == "sub":
            flags.add("subscript")
        elif tag == "span":
            style = dict(attrs).get("style", "") or ""
            style = style.lower().replace(" ", "")
            if "font-style:italic" in style:
                flags.add("italic")
            if "font-weight:bold" in style:
                flags.add("bold")
            if "vertical-align:super" in style:
                flags.add("superscript")
            if "vertical-align:sub" in style:
                flags.add("subscript")
        self._stack.append(tuple(sorted(flags)))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag.lower() not in _VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if self._stack:
            self._stack.pop()

    def handle_data(self, data: str) -> None:
        if data:
            self.runs.append((html.unescape(data), self._current()))


def _html_to_runs(value: str) -> list[Run]:
    parser = _HTMLRuns()
    parser.feed(value)
    parser.close()
    return _trim_runs(_merge_runs(parser.runs))


def _fmt_runs(value: object) -> str:
    return repr(value)


def _resolve_style(value: str) -> Path:
    path = Path(value)
    if path.suffix == ".csl" or "/" in value:
        return path if path.is_absolute() else (TOOL_DIR / path).resolve()
    return CSL_DIR / f"{value}.csl"


def _warning_problems(name: str, expected: dict) -> list[str]:
    warnings = expected.get("warnings") or []
    if not isinstance(warnings, list):
        return [f"{name}: citeproc-js returned malformed warnings: {warnings!r}"]
    if warnings:
        return [f"{name}: citeproc-js warnings: {warnings!r}"]
    return []


def _diff_signature(expected, actual) -> str:
    """Stable fingerprint of the two normalized outputs being allowed."""
    payload = json.dumps(
        {"citeproc-js": expected, "md-to-word": actual},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _load_allowlist() -> dict[str, dict[str, str]]:
    if not ALLOWLIST.exists():
        return {}
    data = json.loads(ALLOWLIST.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise RuntimeError(f"{ALLOWLIST} must contain a JSON object")
    entries: dict[str, dict[str, str]] = {}
    for key, value in data.items():
        if not isinstance(value, dict):
            raise RuntimeError(
                f"{ALLOWLIST}: {key!r} must be an object with reason and signature")
        reason = value.get("reason")
        signature = value.get("signature")
        if not isinstance(reason, str) or not reason.strip():
            raise RuntimeError(f"{ALLOWLIST}: {key!r} needs a non-empty reason")
        if not isinstance(signature, str) or not _SIGNATURE_RE.match(signature):
            raise RuntimeError(
                f"{ALLOWLIST}: {key!r} needs a 64-character hex signature")
        entries[str(key)] = {"reason": reason, "signature": signature}
    return entries


def _run_node(job: dict) -> dict:
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("node not found on PATH")
    if not RUNNER.exists():
        raise RuntimeError(f"missing {RUNNER}")
    with tempfile.TemporaryDirectory(prefix="md-to-word-citeproc-") as tmp:
        job_path = Path(tmp) / "job.json"
        job_path.write_text(
            json.dumps(job, ensure_ascii=False), encoding="utf-8")
        proc = subprocess.run(
            [node, str(RUNNER), str(job_path)],
            capture_output=True, text=True, timeout=120,
        )
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip()
        raise RuntimeError(f"citeproc-js failed: {detail}")
    try:
        result = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"citeproc-js returned non-JSON output: {proc.stdout!r}") from exc
    if "error" in result:
        raise RuntimeError(f"citeproc-js error: {result['error']}")
    return result


def _citation_requests(cluster: dict) -> list[CiteRequest]:
    requests = []
    for item in cluster.get("items", []):
        if "id" not in item:
            raise RuntimeError(f"citation item without id: {item!r}")
        requests.append(CiteRequest(
            item["id"],
            item.get("locator", ""),
            item.get("prefix", ""),
            item.get("label", "page"),
            bool(item.get("suppress-author")),
        ))
    return requests


def _compare(
    actual, expected, key: str, allowlist: dict[str, dict[str, str]],
    problems: list[str], seen: set[str],
) -> None:
    seen.add(key)
    if actual == expected:
        if key in allowlist:
            problems.append(
                f"{key}: stale allowlist entry (outputs now match; remove it)")
        return
    entry = allowlist.get(key)
    if entry:
        signature = _diff_signature(expected, actual)
        if entry["signature"] == signature:
            print(f"  ALLOW {key}: {entry['reason']}")
            return
        problems.append(
            f"{key}: allowlisted difference changed; verify and update its "
            f"signature\n"
            f"    recorded signature: {entry['signature']}\n"
            f"    current signature:  {signature}\n"
            f"    citeproc-js: {_fmt_runs(expected)}\n"
            f"    md-to-word:  {_fmt_runs(actual)}")
        return
    problems.append(
        f"{key} mismatch\n"
        f"    citeproc-js: {_fmt_runs(expected)}\n"
        f"    md-to-word:  {_fmt_runs(actual)}")


def _case_variants(case: dict) -> list[dict]:
    """Expand a case with a `styles` array into one variant per style."""
    styles = case.get("styles")
    if not styles:
        return [case]
    defaults = {key: value for key, value in case.items() if key != "styles"}
    variants = []
    for entry in styles:
        if isinstance(entry, str):
            entry = {"style": entry}
        variant = dict(defaults)
        variant.update(entry)
        variant["name"] = f"{case.get('name', 'case')}/{variant['style']}"
        variants.append(variant)
    return variants


def _run_case(case_path: Path, allowlist: dict[str, dict[str, str]],
              only_styles: Sequence[str] = (),
              seen: set[str] | None = None) -> tuple[int, int, list[str]]:
    if seen is None:
        seen = set()
    case = json.loads(case_path.read_text(encoding="utf-8"))
    variants = _case_variants(case)
    if only_styles:
        wanted = set(only_styles)
        variants = [variant for variant in variants if variant["style"] in wanted]
        if not variants:
            raise RuntimeError(
                f"{case_path.name}: no style matched {sorted(wanted)}")
    comparisons = 0
    problems: list[str] = []
    for variant in variants:
        count, found = _run_case_variant(variant, allowlist, seen)
        comparisons += count
        problems.extend(found)
    return comparisons, len(problems), problems


def _run_case_variant(case: dict, allowlist: dict[str, dict[str, str]],
                      seen: set[str]) -> tuple[int, list[str]]:
    name = case.get("name") or "case"
    style = _resolve_style(case["style"])
    if not style.exists():
        raise RuntimeError(f"{name}: style not found: {style}")
    locale = case.get("locale", "en-US")
    locale_path = LOCALE_DIR / f"locales-{locale}.xml"
    if not locale_path.exists():
        raise RuntimeError(f"{name}: locale not found: {locale_path}")

    items = case.get("items", [])
    citations = case.get("citations", [])
    if not isinstance(items, list) or not isinstance(citations, list):
        raise RuntimeError(f"{name}: items and citations must be arrays")

    cited: list[str] = []
    for cluster in citations:
        for item in cluster.get("items", []):
            key = item.get("id")
            if key and key not in cited:
                cited.append(key)
    registered = cited or [item["id"] for item in items]

    expected = _run_node({
        "stylePath": str(style),
        "localePath": str(locale_path),
        "locale": locale,
        "items": items,
        "citations": citations,
    })

    problems: list[str] = _warning_problems(name, expected)

    engine = CitationEngine(
        json.dumps(items, ensure_ascii=False), style,
        lang=case.get("lang", "en"),
        citation_lang=locale.split("-")[0],
    )
    engine.reserve(registered)

    actual_citations = []
    for cluster in citations:
        if cluster.get("narrative"):
            raise RuntimeError(
                f"{name}: narrative citations are a md-to-word extension, "
                "not CSL; compare them with a focused unit test instead")
        actual_citations.append(
            _segments_to_runs(engine.cite(_citation_requests(cluster))))

    expected_citations = [_html_to_runs(value) for value in expected.get("citations", [])]
    if len(actual_citations) != len(expected_citations):
        problems.append(
            f"{name}: citation count {len(actual_citations)} != "
            f"{len(expected_citations)}")
    for index, (actual, want) in enumerate(zip(actual_citations, expected_citations)):
        _compare(
            actual, want, f"{name}::citation::{index}",
            allowlist, problems, seen)

    comparisons = len(actual_citations)
    if case.get("bibliography", True) and citations:
        actual_bib = engine.bibliography_segments()
        actual_ids = [key for key, _segments in actual_bib]
        expected_bib = expected.get("bibliography")
        if expected_bib is None:
            if actual_bib:
                problems.append(
                    f"{name}::bibliography: citeproc-js rendered none, "
                    f"md-to-word rendered {len(actual_bib)}")
        else:
            expected_ids = [key for group in expected_bib.get("ids", []) for key in group]
            _compare(
                actual_ids, expected_ids, f"{name}::order",
                allowlist, problems, seen)
            expected_entries = expected_bib.get("entries", [])
            for key, actual_segments in actual_bib:
                try:
                    index = expected_ids.index(key)
                except ValueError:
                    problems.append(f"{name}::bibliography::{key}: missing in citeproc-js")
                    continue
                if index >= len(expected_entries):
                    problems.append(f"{name}::bibliography::{key}: no citeproc-js entry")
                    continue
                actual_runs = _normalize_first_field_space(
                    _strip_first_field_tab(_segments_to_runs(actual_segments)))
                expected_runs = _normalize_first_field_space(
                    _strip_first_field_tab(_html_to_runs(expected_entries[index])))
                comparisons += 1
                _compare(
                    actual_runs, expected_runs,
                    f"{name}::bibliography::{key}", allowlist, problems, seen)

    return comparisons, problems


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", nargs="*", help="case JSON files (default: all)")
    parser.add_argument("--quiet", action="store_true", help="only print failures")
    parser.add_argument(
        "--only-style", action="append", default=[],
        help="with a multi-style case, run only this style (repeatable)")
    args = parser.parse_args(argv)

    if shutil.which("node") is None:
        print("node not found on PATH", file=sys.stderr)
        return 2
    paths = [Path(value) for value in args.cases] or sorted(
        (TOOL_DIR / "cases").glob("*.json"))
    if not paths:
        print(f"no cases under {TOOL_DIR / 'cases'}", file=sys.stderr)
        return 2

    try:
        allowlist = _load_allowlist()
    except (RuntimeError, json.JSONDecodeError) as exc:
        print(f"FAIL allowlist: {exc}", file=sys.stderr)
        return 2
    seen: set[str] = set()
    total_comparisons = 0
    failures = 0
    for path in paths:
        try:
            comparisons, count, problems = _run_case(
                path, allowlist, args.only_style, seen)
        except Exception as exc:  # keep going: one broken case shouldn't hide others
            failures += 1
            print(f"FAIL {path.name}: {exc}")
            continue
        total_comparisons += comparisons
        if count:
            failures += 1
            print(f"FAIL {path.name}")
            for problem in problems:
                print(f"  {problem}")
        elif not args.quiet:
            print(f"ok   {path.name} ({comparisons} outputs)")

    if not args.cases and not args.only_style:
        unused = sorted(set(allowlist) - seen)
        if unused:
            failures += 1
            print(f"FAIL allowlist: {len(unused)} unexercised entries")
            for key in unused:
                print(f"  {key}")

    if failures:
        print(f"\n{failures} case(s) failed; {total_comparisons} outputs compared")
        return 1
    print(f"\nall {len(paths)} case(s) passed; {total_comparisons} outputs compared")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
