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
install it with `pip install md-to-word-docx`. This file gives the order of work. The facts live in
the manual: `md-to-word --contract` prints its path, the built-in preset paths and a one-screen
summary; `--contract --json` returns the same facts as one object. A spelling outside the closed
vocabulary is a hard error with a line number, so read the manual rather than guess. This guide
is available from the CLI as `md-to-word --guide --lang en`. Without `--lang en`,
`--guide` prints the shorter Chinese quickstart.

## 1. The work, in order

Three inputs combine to produce the final `.docx`:

| Layer | File | What it controls |
|:--|:--|:--|
| **Content & inline** | Manuscript `.md` | Text, headings, structure, YAML configuration and inline formatting. |
| **Format & page** | `format.txt` or `--preset` | Page geometry, language and punctuation, headers/footers, and style-level typography. |
| **Cover / base** *(optional)* | `--base-template x.docx` | Keeps an institutional cover and front matter verbatim. Document-wide settings must match the format. |

Workflow:

0. **Offer version history when it helps.** Check whether the manuscript directory is already in a
   Git work tree. If it is, use that context without explanation. If it is not and the manuscript
   is likely to be revised, mention that saving versions would make later revisions and different
   deliveries easier to recover, and offer to set it up. Create the repository only after the user
   agrees. Commit only files belonging to this manuscript; never configure Git identity, commit
   unrelated files, or make Git a prerequisite for export.
1. **Confirm requirements and choose a format**: use the user's `format.txt`, a built-in preset, or
   a copy of one. Check for an existing format file before writing a new one. Every format file
   must begin with the current header `# schema: 1`; a missing or different value is rejected and
   must be regenerated against the current format.
2. **Normalize the manuscript**: map the user's content to the closed manuscript contract. Write a
   new file when adapting a source. Never overwrite the user's manuscript.
3. **Export**: run the pipeline. Add `--base-template` only when an existing `.docx` cover or
   front matter must be preserved.
4. **Read the gates**: fix reported line numbers and re-run until the exit code is `0`.
5. **Report**: state the format source, citation style and every warning. Say that visual layout
   still needs a check in Word.

Nothing here accepts arbitrary Markdown and returns a finished document. A preset supplies
formatting, not missing structure. Pre-flight stops with a line number instead of emitting a
document that looks acceptable while its formatting was never mapped.

## 2. Manuscript contract

The manuscript contract is closed. Before writing or normalizing a manuscript, read its section in
the manual through `--contract`. The stable shape is:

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

Ways to obtain a format file:

0. `md-to-word init` writes a complete preset copy plus a one-page manuscript that exports as-is.
1. A built-in preset is selected by manuscript language when no format file is supplied.
2. Copy and edit a preset, changing only what the user specified.
3. Reverse-engineer a target `.docx` with `md-to-word-template target.docx -o format.txt`, then
   compare the draft with the original. The draft is a starting point, not an automatic match.

Without `-f`, the only file picked up is one named exactly `format.txt` beside the manuscript.
`--lang` changes the message language only. It never changes the document language, default preset
or default CSL. The manual covers preset names, reverse-engineering limits and language defaults.

## 4. Export, then the gates

```bash
md-to-word manuscript.md -o manuscript.docx
md-to-word manuscript.md -f format.txt -o manuscript.docx
md-to-word manuscript.md --validate-only
md-to-word info manuscript.docx
md-to-word info manuscript.docx --json
md-to-word --contract --json
```

Run commands from the manuscript's directory: relative image and bibliography paths resolve against
it. Add `--pdf` on macOS with Word to expand fields and spot-check the result. Add `--json` when the
result must be read programmatically: branch on stable keys and diagnostic codes, never on prose.

`--validate-only` runs the same pre-flight and a full trial export in a temporary directory without
writing the target `.docx`. `--blind-review` strips identifying document metadata at export time,
not names in the body, cover or headers; it cannot directly rewrite an existing `.docx`. The manual
gives the full flag and output contract.

Every normal export embeds a fixed allowlist of export information: tool version, export time,
build identity, format hash (and preset id when applicable), document language, and — when the
inputs are in a Git work tree — the source commit id and whether every build input was captured by it.
Commit messages, branches, tags, remotes, authors, paths, filenames and dirty-file lists are never
embedded. `info` is read-only and does not inspect Git, so the same file gives the same answer on
any machine. `--blind-review` omits the Git block entirely.

Two gate levels:

- **Blocking**: the mistake would be invisible afterwards, such as dropped content, literal syntax
  or unmapped formatting. Fix the reported line.
- **Warning**: the result is visible but non-compliant. Report it and fix it when appropriate.

Exit codes: `0` every gate passed; `1` manuscript, gate or dependency problem; `2` a usage error
(bad flags or a missing argument); `3` the `.docx` was written but the optional `--pdf` proof was
skipped. Messages follow `--lang` (`auto` uses the manuscript language).

## 5. Verify before delivery

- Confirm the `.docx` exists and the command exited `0`. Report the format source, citation style
  and every warning.
- When the caller asks where an exported file came from, use the MCP `read_export_info` tool
  when working through MCP, or run `md-to-word info FILE --json` instead of guessing from the
  filename or the current Git checkout.
- Say plainly that layout still needs a check in Word: row heights, column widths, and where
  equations and captions settle are only visible in a real renderer.
- With a TOC, style-title headers or per-section page numbers, run once with `--pdf` and check the
  first page, the widest table, an equation-heavy page and the references.

## 6. Boundaries

- Custom graphical covers and declarations cannot be authored in `format.txt` alone. Use an
  existing `.docx` base or finish the cover in Word.
- Merged cells use the manual's strict HTML table syntax and still run through the normal export
  command. Diagonal headers, cell shading, multi-column layouts and floating figures remain out
  of the manuscript syntax and belong in Word or a document template.
- Inline per-word colour is not supported. Style-level colour is supported in `format.txt`.
- Only equation cross-references are automatic. Figure and table numbers are typed into captions.
- Export metadata is technical provenance, not a security boundary. Commit ids are opaque without
  the repository, but a public repository can still be looked up by its commit id. Use
  `--blind-review` when repository linkage itself must not travel.
- Exported `.docx` files are build artifacts. When requirements change, edit the Markdown or
  format and re-export. Do not treat a previous export or its embedded record as a compatibility
  input. `info` accepts only the current export record and returns a generic re-export error
  otherwise.
- A `.docx` records font names, not font files. Microsoft Word is the acceptance target. Check the
  delivered file in the software the recipient will use.

The manual's capability-limits and wrong-output sections have the full statements.

## 7. Scope

This skill compiles a finished manuscript into a `.docx` and nothing else. Drafting, rewriting,
polishing, searching for sources and verifying reference metadata belong to the user's writing
tools. Take the Markdown they hand you, produce the `.docx`, and return it. The interface in both
directions is a Markdown file plus a `format.txt`.

## 8. What this file may rely on

Command and flag names (`init`, `info`, `--preset`, `--json`, `--pdf`, `--lang`, `--validate-only`,
`--blind-review`, `--base-template`, `--keep-until`, `--cover-sections`, `-f`, `-o`, `--contract`,
`--guide`), exit codes `0`–`3`, the `--json` keys, diagnostic `code` values (`gate.*`, `pipeline.*`,
`textio.*`, `info.*`), the manuscript contract, the format vocabulary, the preset names `zh-academic` and
`en-nature` (plus `zh-thesis`, `zh-tw-academic`, `zh-report`, `zh-gb9704`, `en-apa-student`), and
the fixed file name `format.txt` are stable. Message wording, package layout and the version number
may change. Pass `--json` and read the keys, never the prose.
