<!-- mcp-name: io.github.ls-open/md-to-word -->

# md-to-word

[![Skill: Nature Skills](https://img.shields.io/badge/Skill-Nature%20Skills-d9381e?logo=github&logoColor=white)](https://github.com/Yuan1z0825/nature-skills/tree/main/skills/nature-paper2word)
[![Listed in Academic Research Skills](https://img.shields.io/badge/Listed-Academic%20Research%20Skills-0969da?logo=github&logoColor=white)](https://github.com/Imbad0202/academic-research-skills/blob/main/THIRD_PARTY.md#listed-projects)
[![Featured in Chinese Indie Dev](https://img.shields.io/badge/Featured%20in-Chinese%20Indie%20Dev-238636?logo=github&logoColor=white)](https://github.com/1c7/chinese-independent-developer/blob/master/.github/pages/README-Programmer-Edition.md)
[![ls-open/md-to-word MCP server](https://glama.ai/mcp/servers/ls-open/md-to-word/badges/score.svg)](https://glama.ai/mcp/servers/ls-open/md-to-word)
[![Release](https://img.shields.io/github/v/release/ls-open/md-to-word)](https://github.com/ls-open/md-to-word/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://github.com/ls-open/md-to-word/blob/main/LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-brightgreen.svg)](https://www.python.org/)

**English** | [简体中文](https://github.com/ls-open/md-to-word/blob/main/README.md) | [Live Sample Gallery](https://ls-open.github.io/md-to-word/)

**Edit plain text. Recompile a compliant Word (`.docx`) document whenever you need to deliver.**

Built for **iterative long-form documents**—theses, journal manuscripts, technical reports, and official documents—and as a deterministic typesetting engine for AI agents.

Markdown works well for drafting and revision, yet final submissions still require Word. General exporters often drift in formatting, turn equations into static images, or lose repeated table headers across page breaks. `md-to-word` provides a deterministic compilation layer—so you can revise text with AI, track history with Git, and recompile a compliant `.docx` on demand.

<p align="center">
  <img src="https://raw.githubusercontent.com/ls-open/md-to-word/main/docs/assets/demo-en.gif" alt="md-to-word demo: compiling Markdown into Nature and APA 7 compliant Word documents" width="880">
  <br>
  <sub>Demo: calling md-to-word from an AI agent</sub>
</p>

---

### Rendered Samples

Real Word outputs rendered from generated PDFs (download `.docx` files directly from the [live sample gallery](https://ls-open.github.io/md-to-word/)):

| <a href="https://github.com/ls-open/md-to-word/blob/main/demo/00_quickstart/hello.docx"><img src="https://raw.githubusercontent.com/ls-open/md-to-word/main/demo/00_quickstart/page-1.png" width="220"></a> | <a href="https://github.com/ls-open/md-to-word/blob/main/demo/01_chinese_thesis/thesis_sample.docx"><img src="https://raw.githubusercontent.com/ls-open/md-to-word/main/demo/01_chinese_thesis/page-1.png" width="220"></a> | <a href="https://github.com/ls-open/md-to-word/blob/main/demo/02_modern_report/report_sample.docx"><img src="https://raw.githubusercontent.com/ls-open/md-to-word/main/demo/02_modern_report/page-1.png" width="220"></a> | <a href="https://github.com/ls-open/md-to-word/blob/main/demo/03_english_paper/paper.docx"><img src="https://raw.githubusercontent.com/ls-open/md-to-word/main/demo/03_english_paper/page-1.png" width="220"></a> |
|:--:|:--:|:--:|:--:|
| **Quickstart**<br>One-page shortest path | **Chinese Thesis**<br>TOC field / Roman pages / chapter headers | **Technical Report**<br>Full grid table / block quote / colored headings | **English Journal**<br>APA author-date / cross-references |

> Also includes Traditional Chinese journal, GB/T 9704 official document, and APA 7 student paper samples. See all 7 sources and outputs in [demo/](https://github.com/ls-open/md-to-word/tree/main/demo).

---

### Quick Start

#### 1. AI Agents (Claude Code / Terminal Agents)

No need to memorize formatting rules—tell the agent what you want and it invokes the compiler and fixes reported issues:

```bash
npx skills add ls-open/md-to-word
```

*If [Nature Skills](https://github.com/Yuan1z0825/nature-skills) is already installed, asking to export a paper to Word triggers it automatically.*

#### 2. CLI (Generating `.docx` does not require Pandoc, Quarto, or Office)

```bash
pip install md-to-word-docx
md-to-word init --preset en-nature --lang en
md-to-word hello.md -f format.txt -o hello.docx
```

*Without a custom format file, start with a built-in preset: `md-to-word hello.md --preset en-nature -o hello.docx`.*

#### 3. Python package

Uses the same export and validation pipeline as the CLI and returns `ExportResult` in process:

```python
from md_to_word import export, read_export_info, validate

result = export("hello.md", "hello.docx", preset="en-nature")
if not result.ok:
    raise RuntimeError("\n".join(result.errors))

checked = validate("hello.md", preset="en-nature")  # same as --validate-only
info = read_export_info("hello.docx")                # embedded build and Git record
```

#### 4. Desktop MCP (Claude Desktop / Cursor)

```json
{
  "mcpServers": {
    "md-to-word": {
      "command": "uvx",
      "args": ["--from", "md-to-word-docx[mcp]", "md-to-word-mcp"]
    }
  }
}
```

---

### Why md-to-word

- **Content and layout separation**: prose lives in Markdown; typography rules live in plain-text `format.txt` (or a built-in preset). When switching journals or templates, update the rules and re-export.
- **Native Word objects**: editable OMML equations (centered with right-aligned numbers), three-line tables with opt-in repeated headers across page breaks, per-section Roman/Arabic page numbering, dynamic TOC fields, and chapter running headers.
- **30 CSL citation styles**: ships with 30 tested styles including GB/T 7714, APA, Nature, IEEE, and *Sociological Studies* (`shxyj.csl`); `csl:` accepts only these built-in exact file names. `CSL-JSON` is preferred (direct Zotero/Mendeley/Crossref export); `.bib` is also supported. Simplified Chinese author-date styles sort by Hanyu Pinyin.
- **Deterministic compilation & quality gates**: pre-flight validation, post-export content-loss checks, and XML reconciliation when using a base template; syntax and format violations stop with line numbers for closed-loop fixes; the same inputs produce the same text, styles and objects, while each export embeds privacy-safe build information without paths or commit messages.
- **Self-describing Word output**: `md-to-word info paper.docx` reads the export time, build identity, format hash and optional Git commit with whether every build input was captured by it. Commit messages, authors, paths and branch names are never embedded.

---

### Documentation & Boundaries

- **Guides & full specification**: [Agent guide](https://github.com/ls-open/md-to-word/blob/main/src/md_to_word/resources/guide.md) · [Full manual](https://github.com/ls-open/md-to-word/blob/main/src/md_to_word/resources/manual_en.md) (complete vocabulary, preserving an existing `.docx` cover with `--base-template`, reverse-engineering style drafts, `--validate-only` / `--json` / `--contract`).
- **Boundaries**: ordinary tables use Markdown pipes and merged cells use strict HTML table syntax through the same export command. Visual layout, Word-native operations and citation limits are specified in the [manual](https://github.com/ls-open/md-to-word/blob/main/src/md_to_word/resources/manual_en.md). Verify final layout in Microsoft Word.
- **Requesting another CSL style**: if a journal or publisher style you need is missing, open a [GitHub Issue](https://github.com/ls-open/md-to-word/issues) with the journal name and a style link or CSL file plus sample citations. New styles enter the built-in set and pass testing before release, because an untested CSL can produce typesetting deviations without warning. For an immediate task, use the closest built-in style and adjust locally in Word after export.

---

### Ecosystem

- **[Nature Skills](https://github.com/Yuan1z0825/nature-skills)**: end-to-end research-paper agent skill suite. This project's skill is listed in that repository (`nature-paper2word`) for final compliant `.docx` delivery.
- **[Academic Research Skills](https://github.com/Imbad0202/academic-research-skills)**: a five-skill, ten-stage academic research framework. Listed under third-party projects; can compile Stage 5 (`FINALIZE`) Markdown drafts and references into compliant `.docx`.
- **[Chinese Independent Developers](https://github.com/1c7/chinese-independent-developer/blob/master/.github/pages/README-Programmer-Edition.md)**: featured in the Programmer Edition.

---

### License & Third-Party Notices

This project is licensed under the [MIT License](https://github.com/ls-open/md-to-word/blob/main/LICENSE).

The bundled CSL citation engine lives in `src/md_to_word/csl/` and is maintained directly in this repository; its earlier base was derived from [citeproc-py 0.12.2](https://github.com/brechtm/citeproc-py) under the BSD-2-Clause-Views license ([src/md_to_word/csl/LICENSE](https://github.com/ls-open/md-to-word/blob/main/src/md_to_word/csl/LICENSE)). Bundled CSL styles come from [citation-style-language/styles](https://github.com/citation-style-language/styles) and CSL locales from [citation-style-language/locales](https://github.com/citation-style-language/locales), both under CC BY-SA 3.0. See [THIRD_PARTY_NOTICES.md](https://github.com/ls-open/md-to-word/blob/main/THIRD_PARTY_NOTICES.md) for the full list.
