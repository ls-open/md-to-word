---
name: md-to-word
description: Turn a Markdown manuscript into a compliant Word (.docx) with declared typography, native equations, CSL citations and export gates.
---

# Markdown → compliant Word

Turns a Markdown manuscript into a `.docx` whose typography comes from a declared format file. The
document body is deterministic: the same manuscript and declarations produce the same text, styles,
objects and layout rules. Exports also carry a privacy-safe record of when and from which build
inputs they were produced. Run this pipeline instead of substituting a hand-written python-docx
script.

**Read this before the first run.** Check the engine with `md-to-word --version`; if it is missing,
install it with `pip install md-to-word-docx`. This file gives the order of work. Run
`md-to-word --contract --json` to get the installed guide and manual paths, preset paths and closed
names. Read `manuals[lang]` when syntax or behaviour is uncertain; a spelling outside the closed
vocabulary is a hard error with a line number, so do not guess. `md-to-word --contract` prints a
short human summary and the same paths. `md-to-word --guide` prints this Agent guide regardless of
`--lang`; the separate Chinese human quickstart is linked from README and `--contract`.

## Execution channels

| Channel | How to invoke it | What differs |
|:--|:--|:--|
| CLI | `md-to-word …` | Complete terminal interface with exit codes and `--json` for export, validate, `info` and `--contract`; also CLI-only `init`, `--verbose`, `info` and the format extractor |
| MCP | `compile_markdown`, `validate_manuscript`, `read_export_info`, `extract_format_from_docx` and supporting tools | Accepts paths or raw Markdown/format text where documented, returns structured objects and never exits a process |
| Python | `md_to_word.export()`, `md_to_word.validate()`, `md_to_word.read_export_info()` | Embedded in-process calls; they run the same pipeline and return `ExportResult` or the embedded export record |
| This skill | `SKILL.md` / `--guide` | No engine of its own; choose CLI or MCP and apply the policy below |

All channels share the same format resolution, pre-flight, trial export, writer and diagnostics.
Explicit output paths replace atomically. An omitted output path leaves an existing same-name
`.docx` untouched and chooses `.out.docx`, `.out-2.docx`, and so on. The parent directory must exist.

Read status by channel, never by prose:

| Channel | Success field | Status | Artifacts and failure data |
|:--|:--|:--|:--|
| CLI `--json` | `ok` | `returncode` `0`/`1`/`3` | `output`/`pdf`; `errors` and dict `diagnostics`; usage error `2` is stderr only |
| Python | `result.ok` | `result.returncode` | `result.output_docx`/`result.output_pdf`; `result.errors` is `list[str]`; `result.diagnostics` is a list of `Diagnostic` objects (fields are attributes, or call `.as_dict()`) |
| MCP `compile_markdown` | `success` | `returncode` | `output_docx`/`output_pdf`; `errors` and dict `diagnostics` |
| MCP `validate_manuscript` | `valid` | `returncode` | `errors` and dict `diagnostics`; no artifact fields |

Other MCP tools (`inspect_base_template`, `inspect_preset`, `extract_format_from_docx`, `list_presets`, `get_contract`) publish their own schemas in `tools/list`; do not apply the compile/validate key names to them.
MCP input-schema failures (missing or wrongly typed fields) are tool errors without these envelopes. Argument errors that reach a handler, such as an unknown preset, still return the normal envelope with `returncode=2`.

Recovery order: fix call arguments for `2`; fix the reported source or format line for
diagnostics with `line`; fix the path or configuration for file-level `pipeline.*`/`textio.*`
findings; inspect every warning and either resolve it or report why it is acceptable. A success
flag does not mean the warning list is empty.

## 1. The work, in order

Three inputs combine to produce the final `.docx`:

| Layer | File | What it controls |
|:--|:--|:--|
| **Content & inline** | Manuscript `.md` | Text, headings, structure, YAML configuration and inline formatting. |
| **Format & page** | `format.txt` or `--preset` | Page geometry, language and punctuation, headers/footers, and style-level typography. |
| **Cover / base** *(optional)* | `--base-template x.docx` | Keeps an institutional cover and front matter verbatim. Document-wide settings must match the format. |

Workflow:

1. **Confirm the deliverable**: identify the requested format, whether an existing `.docx` cover
   or front matter must be preserved, and therefore the format source and optional base template.
   Check for an existing `format.txt` before creating one. Every format file begins with
   `# schema: 1`; a missing or different value is rejected and must be regenerated.
2. **Normalize the manuscript**: map the user's content to the closed manuscript contract. Write a
   new file when adapting a source. Never overwrite the user's manuscript.
3. **Validate while iterating**: run `md-to-word manuscript.md --validate-only --json`, or the
   channel's validation tool, after structural edits or to diagnose a failure. Fix every blocking
   diagnostic by line number. Once validation passes and nothing changed, export directly: the
   formal export runs the same pre-flight and trial write again.
4. **Prepare version history before the first traceable export (Git optional)**: finish edits first.
   If the manuscript is already in Git, use that context without explanation. If it is not and
   repeated revisions are likely, explain that versioning makes later deliveries easier to recover
   and offer once to initialize a repository; create it only after the user agrees. Never configure
   Git identity, commit unrelated files, or make Git a prerequisite. When a repository exists and
   commits are allowed, commit the manuscript, format, images, bibliography, CSL and base template.
   Keep generated deliveries out of Git and use an explicit delivery path such as
   `dist/paper-r23.docx`; omitted output only avoids overwriting and its `.out-N` suffix is not a
   version name. If inputs remain external or uncommitted, continue and report that provenance is
   incomplete; for a traceable delivery, commit or move them and re-export.
5. **Export**: run the pipeline. Add `--base-template` only when required, together with exactly
   one of `--keep-until` or `--cover-sections`. Parse structured results by keys and diagnostic
   `code` values, never by prose.
6. **Read the result**: use the channel status fields above. Return code `0` means the gates
   passed, possibly with warnings. Return code `3` means the `.docx` exists and only the optional
   PDF was skipped. `1` or `2` is failure. Validation cannot predict the final output path's
   writability, final post-flight/audit findings or Git provenance; handle warnings from the real
   export, especially `pipeline.git_inputs_incomplete`.
7. **Continue version history on later deliveries**: when the repository already exists, commit
   the changed inputs before each traceable re-export. Omit further Git explanations when the user
   already accepted the workflow, and never let versioning block a non-traceable export.
8. **Report**: state the format source, citation style, return state and every warning. Say that
   visual layout still needs a check in Word.

Nothing here accepts arbitrary Markdown and returns a finished document. A preset supplies
formatting, not missing structure. Pre-flight stops with a line number instead of emitting a
document that looks acceptable while its formatting was never mapped.

## 2. Manuscript contract

The manuscript contract is closed. Run `md-to-word --contract --json` (or MCP `get_contract`), then
read `manuals[lang]` when preparing a non-trivial manuscript or when a spelling or placement is
uncertain. The stable shape is:

- Headings use `#` through `######`. Paragraph style lines start with `%% `. One line is one
  paragraph.
- Inline emphasis, super/subscript, code and links stay in Markdown.
- Equations, cross-references, figures, tables, captions, lists, block quotes and block markers
  use the manual's exact syntax.
- `{{< toc >}}` inserts only the TOC field; add `%% TOC-Heading Contents` before it when a visible contents heading is wanted.
- Pipe tables are the normal table form. If a table genuinely needs merged cells, replace that
  whole table with the strict HTML table syntax (`rowspan` / `colspan`; `md-to-word --contract`
  prints a minimal example); do not invent merge markers or add CSS, styling attributes or other
  HTML.
- Citations use `[@key]` or `@key` and require `bibliography:`. `csl:` selects a style; without it,
  the default follows the document language. CSL-JSON is recommended; BibTeX is supported.
  Hand-written reference lists are not supported.
- YAML carries position-independent configuration only. Title, author, abstract and keywords are
  body style lines.

The manual is authoritative for the full vocabulary, accepted forms and rejection rules. Do not
guess a spelling from `--help`.

## 3. Format file

Each property has one canonical spelling in Chinese and one in English. The manual contains the
closed vocabulary and the hard rules. Use `--contract --json` when exact style names are needed.

Choose the format source by what the user supplied:

| Situation | Action |
|:--|:--|
| An explicit format file or written requirements | Use that file, or copy a preset and edit only the requested properties |
| A reference `.docx` template | Run `md-to-word-template target.docx -o format.txt`, then compare the draft with the original; it is a starting point, not an automatic match |
| No format requirements | Use the preset selected by manuscript language, or `md-to-word init` to create an editable starting pair |

Without `-f`, the only file picked up is one named exactly `format.txt` beside the manuscript.
During export and validation, `--lang` changes only the message language; it never changes the
document language, default preset or default CSL. `init --lang` is the exception: it selects the
starter preset and sample language. The manual covers preset names, reverse-engineering limits and
language defaults.

## 4. Export, then the gates

```bash
md-to-word manuscript.md -o manuscript.docx --json
md-to-word manuscript.md -f format.txt -o manuscript.docx --json
md-to-word manuscript.md --validate-only --json
md-to-word info manuscript.docx --json
md-to-word --contract --json
```

Paths written inside the manuscript (images, bibliography, CSL) resolve against the manuscript's
directory. CLI argument paths and explicit `-o` resolve against the current process directory;
an omitted output is placed beside the manuscript. MCP raw Markdown has no manuscript directory, so
send a path when relative image, bibliography or CSL references must resolve. Prefer absolute paths
and do not `chdir` for parallel jobs. Add `--pdf` on macOS with Word to expand fields and spot-check
the result. Use `--json` for programmatic results and branch on stable keys and diagnostic codes,
never on prose.

`--validate-only` runs the same pre-flight and a full trial export in a temporary directory without
writing the target `.docx`; it rejects `-o` and `--pdf`. MCP `validate_manuscript` and Python `validate()` call the same path.
`--blind-review` removes comments and their content, clears identifying document properties and the
thumbnail, neutralises revision authors, and omits the Git block. It does not anonymise body, cover
or header text and cannot rewrite an existing `.docx`.

Every normal export embeds a fixed privacy-safe record; `info` reads only that embedded record and
never inspects the current Git repository. Commit ids are not a security boundary: a public
repository can be looked up.

Blocking diagnostics prevent export and must be fixed by line number. Warnings allow exit `0` or
`3`; decide whether each is acceptable, then report it and fix it when appropriate.

Exit codes: `0` gates passed; `1` manuscript, gate or dependency error; `2` usage error; `3`
`.docx` written but the optional PDF was skipped. CLI exits with the code; Python and MCP return
it as `returncode`. A CLI usage error (`2`) writes only stderr and no JSON. Messages follow `--lang`
(`auto` uses the manuscript language). Invalid option values such as conflicting format sources,
an unknown `lang`, or `--validate-only` with output flags use `2`. Path, extension and
template-relationship checks reported as `pipeline.*` diagnostics use `1` and remain structured.

## 5. Verify before delivery

- Confirm the `.docx` exists and the command returned `0` or `3`. Report the format source,
  citation style, return state and every warning.
- When the caller asks where an exported file came from, use the MCP `read_export_info` tool
  when working through MCP, or run `md-to-word info FILE --json` instead of guessing from the
  filename or the current Git checkout.
- Export info has transport-specific envelopes: CLI `info --json` flattens the record on success
  with `ok`, `file` and `file_sha256`, and returns `{ok:false, error:{code,message}}` on failure.
  Python returns only the embedded record (MCP's `record`) and raises `FileNotFoundError` or
  `ExportInfoError`; MCP always returns `{ok, path, file_sha256, record, error}`, with null fields
  and `error.code` on failure. The record itself is the same allowlisted object.
- Say plainly that layout still needs a check in Word: row heights, column widths, and where
  equations and captions settle are only visible in a real renderer.
- With a TOC, style-title headers or per-section page numbers, run once with `--pdf` and check the
  first page, the widest table, an equation-heavy page and the references.

## 6. Boundaries

- Custom graphical covers and declarations cannot be authored in `format.txt` alone. Use an
  existing `.docx` base or finish the cover in Word.
- Merged cells use the manual's strict HTML table syntax and still run through the normal export
  command; diagonal headers, shading, multi-column layouts and floating figures belong in Word or
  a template. Inline per-word colour and automatic figure/table numbers are outside the syntax;
  only equation cross-references are automatic.
- Images are never stretched, clamped or shrunk silently. Without `width`, the original physical
  size is used. An image wider or taller than the text block blocks export with its allowed maximum
  width; edit `width` in the manuscript or adjust the format and re-export.
- A reference `.docx` is reverse-engineered into a draft format only. Hand-tuned direct formatting
  is outside styles; compare the draft with the original instead of treating extraction as exact.
- Exported `.docx` files are build artifacts. When requirements change, edit the Markdown or
  format and re-export. Do not treat a previous export or its embedded record as a compatibility
  input. `info` accepts only the current export record; `info.*` error codes distinguish a missing
  file, a non-product or damaged DOCX, and an obsolete or malformed record.
- A `.docx` records font names, not font files. Microsoft Word is the acceptance target. Check the
  delivered file in the software the recipient will use.

## 7. Scope

This skill compiles a finished manuscript into a `.docx` and nothing else. Drafting, rewriting,
polishing, searching for sources and verifying reference metadata belong to the user's writing
tools. Take the Markdown they hand you, produce the `.docx`, and return it. The interface in both
directions is a Markdown file plus a `format.txt`.

## 8. What this file may rely on

Command and flag names (`init`, `info`, `--preset`, `--json`, `--pdf`, `--lang`, `--validate-only`,
`--blind-review`, `--base-template`, `--keep-until`, `--cover-sections`, `-f`, `-o`, `--contract`,
`--guide`), exit codes `0`–`3`, the export/validate CLI `--json` keys, diagnostic `code` values
(`gate.*`, `pipeline.*`, `bib.*`, `textio.*`, `info.*`, `mcp.*`, and `cli.internal_error`), the
manuscript contract, the format vocabulary, the preset names `zh-academic` and
`en-nature` (plus `zh-thesis`, `zh-tw-academic`, `zh-report`, `zh-gb9704`, `en-apa-student`), and
the fixed file name `format.txt` are stable. Message wording, package layout and the version number
may change. Pass `--json` and read the keys, never the prose.
