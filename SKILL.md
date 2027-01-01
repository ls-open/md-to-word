---
name: md-to-word
description: Turn a Markdown manuscript into a compliant Word (.docx) with declared typography, native equations, tables, CSL citations and export gates.
---

# Markdown → compliant Word

Use this skill when a Markdown manuscript must be compiled into a `.docx` with explicit typography,
native Word objects and repeatable output. This file is the workflow entry point; it does not
maintain a second copy of the manual.

## Discover the installed contract

1. Run `md-to-word --version` and `md-to-word --contract --json`. This workflow requires
   version 6.2.0 or newer, a string `manual` path and `cli_json_keys`. If the command is missing
   or its contract lacks those fields, run
   `pip install -U "md-to-word-docx>=6.2.0"` and check again.
2. Use `md-to-word --contract` to locate the installed manual and built-in presets, and the
   JSON contract for generated inventories.
3. Read the file named by `manual` before the first non-trivial edit and whenever a spelling,
   placement or behaviour is uncertain. It is authoritative for syntax, accepted values, output
   shape and limits. Do not guess a name from `--help` or copy a list from memory.

When MCP tools are available, inspect `tools/list` and use the corresponding manual, contract,
validation, compilation and export-record tools without a subprocess. With MCP-only access,
require version 6.2.0 or newer and the same string `manual` and `cli_json_keys` fields from
`get_contract`, then call `get_manual` without a language argument. If the server exposes an
older contract, update the server package and reconnect before continuing.

## Workflow

1. **Confirm the inputs and format source.** Identify the manuscript, whether the caller supplied
   explicit format requirements, and whether an existing `.docx` cover must be preserved. Use
   exactly one of explicit `-f` or `--preset` when supplied; otherwise use `format.txt` beside the
   manuscript, then the built-in preset. Without explicit requirements,
   Simplified Chinese defaults to `zh-academic` and other languages to `en-nature`; Traditional
   Chinese needs an explicit format.
2. **Prepare the manuscript without overwriting the source.** When conversion is needed, write a
   new manuscript. Follow the accepted Markdown contract, keep paragraph and page rules in the
   format file, and use `--base-template` only when an existing cover or front matter must be
   retained.
   Before choosing a cut point, run `md-to-word inspect-base TEMPLATE.docx --json` (or the MCP
   `inspect_base_template` tool) to see its sections and document-wide compatibility settings.
3. **Validate while editing.** Run
   `md-to-word manuscript.md --validate-only --json` (with `-f` or `--preset` when selected). It
   performs pre-flight plus a full trial export without writing the target. Fix every blocking
   diagnostic at its reported line.
4. **Use Git only with consent.** Git is optional provenance, never a delivery prerequisite. If
   the manuscript is already tracked, use that context. If repeated revisions are likely and it is
   not tracked, explain once that version history makes later deliveries recoverable and offer to
   initialize a repository; run `git init` only after agreement. Never configure Git identity and
   never stage or commit without a request or explicit agreement. When a traceable commit is
   requested, include the manuscript, format file, images, bibliography and any custom base
   template, while keeping generated deliveries outside the tracked inputs. Use an explicit path
   such as `dist/paper-r23.docx` for the delivery. Continue without Git when inputs remain external
   and disclose that provenance is incomplete.
5. **Export once validation is clean.** Run `md-to-word manuscript.md -o delivery.docx --json`,
   adding the selected format and, only for a retained cover or front matter, `--base-template`
   with exactly one of `--keep-until` or `--cover-sections`. On macOS with local Word, add `--pdf`
   when checking dynamic fields or wide tables. If rendering is unavailable or fails, status 3
   keeps the valid `.docx` but produces no PDF. Do not edit generated OOXML to work around a gate.
6. **Report the actual result.** State the output path, format source, citation style, return status
   and every warning. Resolve warnings or explain why they are acceptable. A successful export
   still needs a visual layout check in Microsoft Word.

## Status and recovery

Read status from structured fields, not prose:

- CLI `--json` writes one result object to stdout and progress logs to stderr. Use the contract's
  `cli_json_keys` for the authoritative top-level fields. Branch on diagnostic `code` values and
  fix the reported source or format line.
- Python returns `ExportResult`; MCP tools publish their own schemas in `tools/list`. The manual
  explains their status and artifact fields.
- `md-to-word info FILE --json` reads the embedded export record without inspecting the current
  repository. Use it when the caller asks which inputs or commit produced an existing `.docx`.

Use the contract's `exit_codes` to interpret results. A usage error writes no JSON. A skipped
optional PDF still leaves a valid `.docx`. A successful status does not mean layout was checked by
eye, and validation cannot predict final output-path writability, post-flight findings or Git
provenance.

For usage errors, fix the arguments. For diagnostics with a source or format line, fix that line.
For path, base-template, dependency or environment errors, fix the referenced file or setup and
rerun; if an internal error occurs, stop and report its diagnostic. Do not deliver a missing or
incomplete output as if it succeeded.
