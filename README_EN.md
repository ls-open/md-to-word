# md-to-word

[![Skill: Nature Skills](https://img.shields.io/badge/Skill-Nature%20Skills-d9381e?logo=github&logoColor=white)](https://github.com/Yuan1z0825/nature-skills/tree/main/skills/nature-paper2word)
[![Listed in Academic Research Skills](https://img.shields.io/badge/Listed-Academic%20Research%20Skills-0969da?logo=github&logoColor=white)](https://github.com/Imbad0202/academic-research-skills/blob/main/THIRD_PARTY.md#listed-projects)
[![Featured in Chinese Indie Dev](https://img.shields.io/badge/Featured%20in-Chinese%20Indie%20Dev-238636?logo=github&logoColor=white)](https://github.com/1c7/chinese-independent-developer/blob/master/.github/pages/README-Programmer-Edition.md)
[![ls-open/md-to-word MCP server](https://glama.ai/mcp/servers/ls-open/md-to-word/badges/score.svg)](https://glama.ai/mcp/servers/ls-open/md-to-word)
[![Release](https://img.shields.io/github/v/release/ls-open/md-to-word)](https://github.com/ls-open/md-to-word/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://github.com/ls-open/md-to-word/blob/main/LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-brightgreen.svg)](https://www.python.org/)

**English** | [简体中文](README.md) | [Sample Gallery](https://ls-open.github.io/md-to-word/)

Compile Markdown into compliant Word (`.docx`) documents matching strict formatting specifications. Designed for academic papers, theses, technical reports, and official documents — and built as a deterministic Word compilation engine for AI Agents.

Solves common issues in generic Markdown-to-Word conversions: styling drifts, non-editable equations, tables losing header rows across page breaks, and section-based pagination. Content stays in Markdown; typography rules live in a plain-text `format.txt` tracked in Git.

---

### Sample Gallery

Real documents exported by the compiler (rendered via PDF, not mockups; download `.docx` files on the [Sample Gallery](https://ls-open.github.io/md-to-word/)):

| <a href="demo/00_quickstart/hello.docx"><img src="https://raw.githubusercontent.com/ls-open/md-to-word/main/demo/00_quickstart/page-1.png" width="220"></a> | <a href="demo/01_chinese_thesis/thesis_sample.docx"><img src="https://raw.githubusercontent.com/ls-open/md-to-word/main/demo/01_chinese_thesis/page-1.png" width="220"></a> | <a href="demo/02_modern_report/report_sample.docx"><img src="https://raw.githubusercontent.com/ls-open/md-to-word/main/demo/02_modern_report/page-1.png" width="220"></a> | <a href="demo/03_english_paper/paper.docx"><img src="https://raw.githubusercontent.com/ls-open/md-to-word/main/demo/03_english_paper/page-1.png" width="220"></a> |
|:--:|:--:|:--:|:--:|
| **Minimal Quickstart**<br>One-page shortest path | **Chinese Thesis**<br>TOC field / Roman pages / Header rules | **Modern Technical Report**<br>Grid tables / Callouts / Heading colors | **English Journal Paper**<br>APA author-date / Cross-references |

> 💡 Also includes Traditional Chinese journal, GB/T 9704 official-document body and APA 7 student-paper samples ([`demo/04_zh_tw_paper`](demo/04_zh_tw_paper), [`demo/05_gb9704`](demo/05_gb9704), [`demo/06_apa_student`](demo/06_apa_student)); see [demo/](demo/) for the sources and built files (05 and 06 use built-in presets for their specs).

---

### Quick Start

Choose your preferred workflow:

#### 1. Command Line (CLI)

Pure Python, no Pandoc, Quarto, or Office required:

```bash
# 1. Install
pip install md-to-word-docx

# 2. Initialize sample project (creates format.txt and a sample manuscript)
md-to-word init

# 3. Compile
md-to-word hello.md -f format.txt -o hello.docx

# (Optional) Run the pre-flight check only; write no file
md-to-word hello.md --validate-only

# (Optional) Export with a built-in preset when no format file is ready
md-to-word hello.md --preset zh-academic -o hello.docx

# (Optional) Machine-readable contract and structured diagnostics for agents
md-to-word --contract --json
md-to-word hello.md -o hello.docx --json
```

#### 2. AI Agents (Claude Code / Terminal Agents)

Install as an Agent Skill so the model typesets according to contract and self-corrects on line-numbered gate errors:

```bash
npx skills add ls-open/md-to-word
```

*(If using [Nature Skills](https://github.com/Yuan1z0825/nature-skills), prompt the agent with requests like "export paper to Word" or "format as submission docx" to trigger automatically.)*

#### 3. Desktop MCP Clients (Claude Desktop / Cursor)

Add to your `mcpServers` configuration (`uvx` runs in an isolated virtual environment automatically):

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

### Key Capabilities

- **Native Vector Equations**: Renders native Word OMML math objects (vector, double-click editable in Word, not raster images), centered with equation numbers right-aligned, supporting `@eq-` cross-references.
- **Three-Line Tables**: Rule weights declared per style; with `repeat header` (`跨页重复`) in the format file, header rows repeat across page breaks (built-in presets enable it).
- **Independent Section Pagination**: Roman front-matter numerals (`i, ii`) and Arabic body numerals (`1, 2`) with native Word Table of Contents field (F9 to refresh) and dynamic chapter running headers.
- **30 Built-in CSL Styles**: Supports GB/T 7714, *Sociological Studies* (`shxyj.csl`), Nature, IEEE, APA, Science, and more; bibliography generated automatically from `.bib` or CSL-JSON (Zotero, Mendeley, Crossref exports).
- **Line-Numbered Quality Gates**: Pre-flight manuscript validation, post-flight content-loss check, and OpenXML styling reconciliation with line numbers for fast remediation. `--validate-only` runs the pre-flight check without writing a file.
- **UTF-8 input only**: Manuscripts, format files and `.bib` files must be UTF-8 (with or without BOM); other encodings fail with a clear error asking you to save the file as UTF-8 instead of guessing.
- **Byte-Identical on Same Platform**: Fixed timestamps, file permissions, and packaging sequencing ensure byte-identical outputs on the same platform for reliable Git diffs.

---

### Existing Word Templates

When you already hold a school or institutional `.docx` template, you can keep its cover (body injected into the base) or reverse-engineer a format draft from it — see manual §5.1 and §9.3.

---

### Syntax Quick Reference

| Element | Markdown Syntax | Description |
|:--|:--|:--|
| **Paragraph Style** | `%% Abstract This paper presents...` | `%% StyleName` at line start assigns specific Word style |
| **Numbered Equation** | `$$E=mc^2$$ {#eq-mass}` | Standalone line; referenced in body text via `@eq-mass` |
| **Captions** | `%% Table-Caption **Table 1** Performance`<br>`%% Image-Caption Figure 1 Architecture` | The caption stays on the same page as its figure or table |
| **Citations** | Body `[@smith2024]`, YAML `bibliography: refs.bib` | Formatted according to selected CSL style |
| **Structure Tags** | `{{< toc >}}`, `{{< section body >}}` | Table of contents; named sections (declare `Section: body` in the format file first) |

> For the full vocabulary and contract specifications, see the [Manual](src/md_to_word/resources/manual_en.md) or run `md-to-word --contract`.

---

### Known Limitations

- **Byte-identical scope**: Binaries are byte-identical on the same operating system platform; cross-platform builds differ in underlying zlib deflate compression streams.
- **Unsupported layouts**: Markdown and the single-column document model do not support merged cells, diagonal table headers, multi-column mixing, or text-wrapped floating shapes.
- **PDF rendering**: The `--pdf` flag requires Word on macOS to expand Word fields; without Word, the `.docx` is produced and PDF is skipped.
- **Fonts and office suites**: a `.docx` records font names, not the fonts themselves; if the opening machine lacks one, Word substitutes it and pagination can shift. WPS opens the file, but does not expand the TOC field and may show an error in a `STYLEREF` chapter header. Microsoft Word is the acceptance target.
- **Citations**: citations and the bibliography are static text written at export time, not Word fields; re-export after editing, and use a Zotero plugin if you need live updates inside Word. CSL `class="note"` (footnote/ibid) styles and a few advanced constructs are refused with a clear error; Simplified Chinese author-date styles sort Chinese entries by Hanyu Pinyin (with common polyphonic surname readings and tone tie-breaking), while Traditional Chinese and other locales sort by code point. See manual §4/§6 for details.

### Ecosystem

- **[Nature Skills](https://github.com/Yuan1z0825/nature-skills)**: Academic research and writing agent toolkit. The skill version is merged into that repository (as `nature-paper2word`) to deliver compliant Word documents in the final stage.
- **[Academic Research Skills](https://github.com/Imbad0202/academic-research-skills)**: a suite of five research skills with a 10-stage pipeline. Listed among its third-party projects, directly compiling Stage 5 (FINALIZE) Markdown and `.bib` outputs into Word.
- **[Chinese Independent Developer](https://github.com/1c7/chinese-independent-developer/blob/master/.github/pages/README-Programmer-Edition.md)**: Featured in the developer showcase.

---

### License and third-party notices

This project is [MIT licensed](LICENSE).

The built-in CSL citation engine lives in `src/md_to_word/csl/` and is maintained directly by this project; it was originally derived from [citeproc-py 0.12.2](https://github.com/brechtm/citeproc-py), and the BSD-2-Clause-Views attribution and license text are kept in [src/md_to_word/csl/LICENSE](src/md_to_word/csl/LICENSE). Built-in CSL styles come from [citation-style-language/styles](https://github.com/citation-style-language/styles), and CSL locales from [citation-style-language/locales](https://github.com/citation-style-language/locales), both CC BY-SA 3.0. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for the complete list and licenses.
