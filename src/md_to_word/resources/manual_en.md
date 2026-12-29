# md-to-word Manual

Journal papers, course reports, technical notes and theses — all in this one file.

Chinese edition: `manual.md`

Markdown → compliant Word (`.docx`). Content and layout are separate: Markdown is the source,
every format decision is declared in the format file. Text, styles and objects are generated
deterministically. Each export also embeds its export time, build identity, format hash and
available Git summary, so two exports at different times intentionally have different bytes.

`md-to-word --contract` prints the contract cheatsheet, the absolute paths of the getting-started
guide and of this file, and the built-in preset paths.

One export combines **three input layers** (the third is optional):

| Layer | File | What it controls (Agent decision rule) |
|:--|:--|:--|
| **1. Content & inline spans** | Manuscript `*.md` | Body prose, headings (`#`), structure (`%% Style`, `{{< toc >}}`, `{{< section >}}`, `$$…$$ {#eq-}`), YAML (`bibliography:`, `csl:`, `crossref:`), and **inline formatting** (`**bold**`, `*italic*`, `~~strike~~`, `[text]{.underline}`, `^sup^`, `~sub~`, `` `code` ``, `[text](url)`, `[^1]`). |
| **2. Styles & page setup** | Format `*.txt` (without `-f`, only a `format.txt` beside the manuscript is picked up; else a built-in preset) | Page geometry (`Paper`, `Margins`, `Gutter`, `Mirror Margins`), language/punctuation (`Proofing Language`, `Punctuation Compression`), header/footer content (`{page}`, `{total-pages}`, `{style-title:Heading 1}`), and **style-level** typography (fonts, sizes, paragraph `color#RRGGBB`, spacing, indents, tables). |
| **3. Front-matter base** *(optional)* | `--base-template base.docx` | Preserves an existing institutional/publisher `.docx` cover, logos, and declarations verbatim in leading sections (`--keep-until` / `--cover-sections`). The base supplies front sections, theme and default font; document-wide settings must match the format. |

Rule of thumb: **write span-level tweaks (bolding two words, subscript) in `.md`; write paragraph/page rules (fonts, style-level colour, gutter, mirror margins, punctuation compression) in `format.txt`; preserve complex graphical covers via `--base-template`; use pipe tables by default and see “Figures, tables and captions” when cells must be merged; leave inline per-word colour, multi-column layouts and floating wrapped figures to Word or a template.**

This manual has two layers: the **common path** is five chapters that take you to a finished
export; the **reference and task topics** are consulted when the task touches them, not read through. Long-tail problems
are named by pre-flight and export errors (with a line number and the expected form), so the
manual does not list them one by one.

---

## Contents

**Common path** (these five chapters take you to an export)

1. Entry points and exit codes
2. Manuscript contract
3. The format file
4. References (`.bib` / CSL-JSON)
5. Export and gates

**Reference** (look it up when needed)

6. Capability limits
7. Built-in CSL
8. Wrong output with no error
9. Theses (a specialized path)

---

## 1. Entry points and exit codes

| Entry point | How to use it |
|:--|:--|
| Command line | `md-to-word manuscript.md -o out.docx` |
| Python | `from md_to_word import export` |
| Reverse-engineer a format-file draft from a reference `.docx` | `md-to-word-template reference.docx -o format.txt` |
| Getting-started guide | `guide.md` inside the package (in a Chinese environment, `guide_zh.md`): order of work, how to read the gates, boundaries. Read it first when only the package is installed: `md-to-word --guide` prints it |
| Starting from nothing | `md-to-word init [dir]`: writes a `format.txt` and a `hello.md` that exports as-is |
| Read export information | `md-to-word info paper.docx [--json]`: read export time, build identity, format hash and available Git summary; read-only and does not inspect Git |

```bash
md-to-word manuscript.md -o out.docx                     # auto preset: zh-academic (zh) / en-nature (other)
md-to-word manuscript.md --preset zh-tw-academic -o out.docx  # Traditional Chinese academic preset (zh-TW)
md-to-word manuscript.md --preset zh-report -o out.docx       # Chinese technical report preset
md-to-word manuscript.md --preset en-nature -o out.docx       # international journal preset
md-to-word manuscript.md --preset en-apa-student -o out.docx  # APA 7 student paper
md-to-word gongwen.md --preset zh-gb9704 -o out.docx          # GB/T 9704 official-document body
md-to-word manuscript.md -f format.txt -o out.docx            # explicit format file
md-to-word manuscript.md --validate-only                      # pre-flight + trial export; no target .docx
md-to-word init                                               # format.txt + a hello.md that exports as-is
md-to-word info paper.docx                                    # read embedded export information
md-to-word info paper.docx --json                             # machine-readable version
md-to-word --guide                                            # getting-started guide (pipeline entry)
md-to-word --contract                                         # cheatsheet + guide, manual and preset paths
md-to-word --contract --lang en                               # same, in English (style names as written in the format file)
md-to-word --contract --json                                  # the same contract, machine-readable (agents)
md-to-word manuscript.md -o out.docx --verbose                # per-style log, for "the format had no effect"
md-to-word thesis.md --base-template base.docx --cover-sections 3 -o thesis.docx
```

- **Format source, in order**: explicit `-f` > explicit `--preset` > `format.txt` beside the manuscript > built-in preset (Chinese: `zh-academic`; other languages: `en-nature`). Passing `-f` and `--preset` together is a usage error (exit `2`) instead of a guess; other `.txt` files are not picked up. `--json`'s `format_source` records which one was used (`file:` / `preset:`).
- **Three language settings are separate**: `--lang` is the message language only; the default preset follows the manuscript's language; the default CSL, cross-reference prefixes and equation-number appearance follow `doc_lang` (format `Proofing language:` first, otherwise the prose).
- **Encoding**: manuscripts, format files and `.bib` files must be UTF-8 (with or without BOM); other encodings fail with an error asking you to save the file as UTF-8.

**Exit codes**: `0` done; `1` manuscript/gate/dependency error; `2` usage error; `3` `.docx` written but `--pdf` not rendered. `0` means the gates passed, not that the layout was checked by eye.

**`--json`**: for programs and agents. stdout carries one JSON object; progress and errors still go
to stderr:

```json
{"ok": true, "returncode": 0, "input": "paper.md", "output": "…/paper.docx", "pdf": null,
 "pdf_skip_reason": null,
 "lang": "en", "doc_lang": "en", "format_source": "preset:en-nature",
 "messages": ["…"], "warnings": [], "errors": [],
 "diagnostics": [{"severity": "warning", "code": "gate.heading.level",
                  "file": "…/paper.md", "line": 7, "message": "…"}]}
```

Keys are fixed. `messages` holds human-readable progress and reminders (one merged line per kind, up to eight line numbers); `warnings` contains only reminders; `lang` is the message language, `doc_lang` the document language, `format_source` `file:/abs/path` or `preset:name`; `pdf_skip_reason` is the reason code when `--pdf` was skipped, else `null`. Parse keys, not wording.

`diagnostics` has five fixed keys per finding: `severity`, `code`, `file`, `line`, `message`. **Branch on `code`**; use `message` for display. `--contract --json` returns the full contract (version, paths, `sha256`, style names, YAML keys, markers, exit codes, key set). A usage error (exit code `2`) produces no JSON.

**Library call**:

```python
from md_to_word import export

result = export("manuscript.md", "out.docx", preset="en-nature")
if not result.ok:            # ok = the docx was written (a skipped --pdf is not a failure)
    raise SystemExit("\n".join(result.errors))
print(result.output_docx)    # result.messages carries progress and reminders
```

---

## 2. Manuscript contract

A manuscript is ordinary Markdown plus three conventions: headings use `#`, paragraph styles use
`%%`, and numbered equations use `{#eq-}`. **There is no path from arbitrary Markdown to a finished
document**: when the contract is violated, the pre-flight check stops before export and points at
the line number; it never produces a document that looks normal while the formatting was never
mapped.

### 2.1 Headings and levels

- The document title is one line, `%% Title My Document Title`; its position is decided by that
  line (it may come after a cover page). Subtitle, author and date work the same way, one line
  each: `%% Subtitle …` / `%% Author …` / `%% Date …`. **Do not put these four in YAML**; the
  pre-flight check rejects them.
- In the body, `#` starts the section headings; levels are consecutive and never skipped.
- To opt a single heading (such as `# Acknowledgements`) out of the TOC while keeping `#` hierarchy
  and chapter equation numbering, append `{.unlisted}` or `{不入目录}` (e.g.
  `# Acknowledgements {.unlisted}`). It keeps the heading appearance, but will not trigger
  `{style-title:Heading 1}` header updates (use `{{< section >}}` if a separate header is needed).
- If headings carry their own Arabic numbering (`1.`, `2.1`, `2.1.1`), the depth of the numbering
  equals the number of `#` characters.

### 2.2 The paragraph style line `%%`

To style a paragraph, start the line with `%% Style Name content`:

```markdown
%% Abstract-Title Abstract

%% Abstract This paper proposes a method …

%% Keywords Keywords: alpha; beta; gamma
```

- Symbol, style name and content on the same line; **one line is one paragraph and a blank line
  ends it**; there is no closing symbol.
- Style names come from the closed vocabulary (the full list is available from `md-to-word --contract --json`); a wrong name is an error with a line number.
  **Heading styles (`Heading-1` etc.) cannot be written here**; the level is set by `#` only.
- `Bibliography` cannot be written here either: the reference list is generated from a bibliography
  file (`.bib` or CSL-JSON) and is **inserted after the `%% References-Title` line**, so appendices
  and acknowledgements can follow the references normally.
- Whether `%% Abstract-Title` and `%% References-Title` enter the TOC or drive
  `{style-title:Heading 1}` running headers is explicitly declared in the format file via
  `join-toc`/`no-toc` and `join-header`/`no-header` (no hidden promotion). Choosing `join-header`
  maps those paragraphs to `Heading-1` so the header's `{style-title:…}` field can find them while
  preserving every declared look property verbatim; `no-toc` and `join-header` **cannot** be combined.
- Every block-level element (`$$` equation, first table row, standalone image line, short code,
  `%%` line) **must be separated from adjacent body text by a blank line**. `%% Table-Caption` may
  sit directly above the first table row.

### 2.3 Equations

**There is only one numbering syntax**: `$$…$$ {#eq-label}`; the number is generated by the writer
in order of appearance.

A bare `%` inside an equation starts a LaTeX comment, so **everything after it is dropped**; write a
literal percent as `\%` (pre-flight rejects a bare `%`). Inline `$…$` and display `$$…$$` follow
exactly the same escaping rules.

Write **variables, symbols and expressions** in running text as inline math (`$x$`); a backtick
(`` `x` ``) becomes monospace code text and will not read like prose.

```markdown
$$Y_{ij} = \alpha_0 + \beta_1 X_{1,ij} + \varepsilon_{ij}$$ {#eq-model1}
```

- Refer to it in the body as `@eq-model1`; the rendered prefix follows the document language
  (`doc_lang`): `Equation` for English, 「式」 for Chinese. **The prefix is added by the engine**:
  write `see @eq-model1`, not `see Equation @eq-model1`, which would render `see Equation Equation 1`.
  To override the prefix, write `crossref:` explicitly in YAML; YAML wins.
- **No brackets on cross-references**: `[@eq-model1]` is citation syntax and would be looked up as a bibliography entry; pre-flight rejects it and asks for `@eq-model1`.
- **Numbering by chapter** (a thesis `(2-1)` rather than `(1)`): in YAML, put `chapters: true` on
  an indented line under `crossref:`. **`crossref: chapters: true` on a single line is not valid
  YAML** and fails to parse. The chapter number is the ordinal of the level-1 heading the equation
  belongs to; a hand-typed number in the heading is not read. An equation before the first
  level-1 heading is rejected by preflight (with chapter numbering there is no level-1 heading
  before it, so it has no chapter number).
- **Number appearance**: write one line in the format file,
  `Equation Number Format: ({c}.{n})` — `{n}` is the ordinal (required) and `{c}` the chapter
  number (optional). Without it the document-language default applies: `(5.1)` / `(1)` for English,
  `（5-1）` / `（1）` for Chinese. The number beside the equation and `@eq-x` in the body use the
  same format — never parenthesised in one place and not in another.
- **Appendices number their own equations**: a level-1 heading such as `# Appendix B Proof` or
  `# 附录2 …` is treated as an appendix chapter — `{c}` becomes the label from the heading (B / 2),
  and the ordinal restarts at 1 inside each appendix. For a prefix such as `(App 2.1)`, add
  `Appendix Equation Number Format: (App {c}.{n})` (without it the body format applies).
  Appendices take no chapter number.
- An unnumbered equation is simply `$$…$$`: it gets no number and consumes none. Writing a label
  without referring to it is allowed; the number still appears.
- **Equation paragraphs inherit the body style's space before/after**: set `space-before` /
  `space-after` on `Body-Text:` and equations follow. When the body uses fixed line spacing
  (`line-spacing 20pt`), equation paragraphs switch to the same value as minimum spacing so a tall
  equation can expand instead of colliding with surrounding text; single/multiple spacing adds no
  direct formatting.
- Spacing commands `~` `\,` `\:` `\;` `\quad` `\qquad` are preserved (`~` and `\ ` are
  non-breaking spaces); a plain space in math mode is not typeset, as in LaTeX.
- **Multi-line equations** use the `cases`, `matrix` or `split` environment (`aligned` is treated as
  `split`). Unbalanced braces are not reported by the converter — it silently drops content — so the
  pre-flight check stops them by line.
- **Do not write `\tag{…}`**: the whole equation degrades into literal text in Word; the pre-flight
  check stops it and shows how to rewrite it.

### 2.4 Figures, tables and captions

| Element | How to write it | Style it lands in |
|:--|:--|:--|
| Table caption | one line above the table: `%% Table-Caption **Table 1** Comparison of methods` | `Table-Caption` |
| Table note | one line below the table: `%% Table-Note Note: …` | `Table-Note` |
| Image | `![](path/img.png){width=14cm}` | `Figure` |
| Image (percentage of text block) | `![](path/img.png){width=50%}` | `Figure` |
| Image (vector PDF) | `![](path/fig.pdf){width=14cm}` | `Figure` |
| Image caption | one line above or below the image: `%% Image-Caption Figure 1 System overview` | `Image-Caption` |

- A caption is a **separate paragraph**, not a field attached to the table or image; a leading
  `%%` is the only styling entry point. A caption and its table/figure are kept on the same page
  automatically, whatever the caption style declares (Word only has that one direction).
- A table note goes on the line after the table. Export tries to keep the last row and the note on one page, but Word may still push the note to the next page when a long table exactly fills a page; check it in Word before delivery.
- The image line describes the image itself only: the square brackets hold the accessible
  alternative text, and `{width=…}` is clamped to the text block (an over-wide value is clamped to
  the text-block width and reported as a reminder). Width may be absolute (`cm` / `mm` / `in` /
  `pt`) or a percentage of the text block (`{width=50%}`); over 100% is clamped to full width and
  reported.
- **An image may point straight at a PDF** — the default export of matplotlib, MATLAB, Origin,
  Visio and TikZ. The export renders page 1 at 300 dpi for the declared width; a multi-page PDF
  uses page 1 with a reminder. Rasters may be `.png`, `.jpg/.jpeg/.jpe/.jfif`, `.gif`, `.bmp`,
  `.tif/.tiff`; formats Word cannot hold (`.svg`, `.webp`, `.eps`, `.emf`, `.wmf`) are blocked in
  pre-flight.
- **Do not add a `{#fig-xxx}` label to an image line**: an image line accepts `width` only, so any
  other attribute is stopped by pre-flight. Type the figure number into the caption text instead.
- Local formatting inside a caption is written directly in the text (`**Table 1**` for a bold
  number, `*Title*` for an italic title) and is preserved faithfully in the export.
- Column widths are left alone by default (sized by content). **To set column-width ratios, make
  the dashes in the separator row uneven** (`|:--|:--|:------|` ≈ 2:2:6, spread across the text
  block; only the dashes are counted). Identical dashes = not specified, which is also why equal
  widths cannot be forced.
- Colons in the separator row declare the alignment **of that column** (`:--` left, `:--:` centre,
  `--:` right). **No colon means "no opinion"**, and the column follows the `Compact:` row instead.
  A colon is an explicit instruction and overrides `Compact:` for whichever column it is written in.
- Tables need leading and trailing pipes (`| a | b |`); a table without outer borders is not
  recognised.

**Merged cells**: keep using pipe tables normally. When a table genuinely needs horizontal or vertical spans, replace the **whole table** with this strict HTML table syntax. It still runs through the same `md-to-word` command, with no flag and no second file. Captions and table notes stay outside the table.

```markdown
<table>
  <thead>
    <tr><th rowspan="2">Metric</th><th colspan="2">Treatment</th><th colspan="2">Control</th></tr>
    <tr><th>Mean</th><th>SD</th><th>Mean</th><th>SD</th></tr>
  </thead>
  <tbody>
    <tr><td rowspan="2">Follow-up</td><td>2.0</td><td>0.40</td><td>2.1</td><td>0.50</td></tr>
    <tr><td>3.0</td><td>0.60</td><td>3.1</td><td>0.70</td></tr>
  </tbody>
</table>
```

- Only `table`, `thead`, `tbody`, `tr`, `th`, `td` and `br` are accepted. Only `th` / `td` may carry `rowspan` or `colspan`, with integers from 1 to 256; tables are capped at 4096 rows and 256 columns. `style`, `class`, `align`, `width`, colours, CSS, scripts and every other tag are errors rather than silently ignored attributes.
- Cells keep ordinary inline Markdown (bold, math, links, citations and so on); `<br>` inserts a line break inside a cell. Paragraphs, lists, images and nested tables are not allowed inside a cell. Write a literal `<` as `&lt;`, including in math and inline code; HTML entities such as `&amp;` decode to characters.
- `thead` may contain multiple rows and only `th`; `tbody` contains `td`. Without `thead`, leading all-`th` rows are the header. Header rows must precede data rows, and a vertical span cannot cross the header/data boundary.
- Every logical grid slot must be covered by exactly one cell. Missing cells, overlap and out-of-range spans fail with a line number. A multi-row header repeats on later pages when the format declares `repeat-header`.
- HTML expresses table structure only; appearance comes from `format.txt`. Put whole-table alignment, borders, cell vertical alignment, padding, space after and no-row-split in the `Table:` row (for example `valign-bottom`, `no-row-split`), header formatting in `Table Header:`, and body-cell paragraphs in `Compact:`. Merged anchor cells inherit the `Table:` row's `valign` setting (`center` / `top` / `bottom`). Vertical span groups of up to 12 rows are kept together on one page when possible; longer groups may split across pages. Do not put `class`, `style`, `align` or `width` on table tags. Diagonal headers, shading, arbitrary column widths and per-cell fonts remain Word or template work.

### 2.5 Block markers

Only three are recognised, **each on its own line** and separated from body text by blank lines:

| Marker | Effect |
|:--|:--|
| `{{< pagebreak >}}` | page break |
| `{{< toc >}}` / `{{< toc 2 >}}` | table-of-contents field; the depth follows the `TOC-1/2/3` styles declared in the format file, or is given directly by the number (1–5; writing N requires the matching `TOC N` style) |
| `{{< section >}}` | plain section break; the section uses the format file's global settings |
| `{{< section body >}}` | names **the section below it**; page numbering, header and footer come from that name's declarations in the format file |

**A section name is a name, not a parameter.** Declare it once in the format file (`Section: body`),
then add `body page-number: lowerRoman start 1`, `body header: none`, `body footer: {page}` as
needed; the manuscript only says which section starts where. The `zh-academic`, `zh-thesis` and `zh-tw-academic` presets declare 封面 / 前置 / 正文 / 附录
out of the box. A name that was never
declared stops the export and lists the declared ones.

- **It names the section below it**: to close the front matter, write `{{< section 正文 >}}` after
  the contents and before chapter one; write `{{< section 前置 >}}` after the cover and the front
  matter follows the front-matter header, footer and page numbering. With your own format file,
  use the names you declared there.
- **At the very start of the manuscript**, it names the first section directly and does not add a
  blank page.
- **Do not put a `{{< pagebreak >}}` after it**: the section break already starts a new page, and
  stacking them pushes out an extra page (the pre-flight check warns). A single-section document
  (report, technical proposal) can use decimal numbering throughout and does not need this marker.

- These three markers are this tool's own syntax and are valid only in this tool.
- `\newpage` / `\pagebreak` / `\clearpage` have no effect in docx.
- The TOC uses a **field**, not a static list: page numbers must be computed by Word. It updates
  once when the document is opened; **to be fully accurate press F9 once more**.
- `{{< toc >}}` inserts only the TOC field and does not create a visible heading. For a “Contents” heading, write `%% TOC-Heading Contents` on a line before it, usually with `{{< pagebreak >}}`.
- Entries come from the **outline level**: `#` headings have one natively (opt a single heading out
  by appending `{.unlisted}` or `{不入目录}`); non-heading section-title styles use `join-toc` /
  `no-toc` (not valid on body styles or `Heading-1–6`).

**Which side must be blank** (varies by marker; each case was checked against the output):

| Marker | Side where it breaks | Consequence |
|:--|:--|:--|
| `$$…$$` equation | after | the next heading or body line is merged into the same paragraph |
| `{{< pagebreak >}}`, `{{< toc >}}`, `{{< section … >}}` | after | same as above |
| standalone image line | before, after | before: merged into the previous paragraph and inherits its style; after: the heading is merged into the image paragraph |
| first table row | before | the table degrades to literal text |
| headings, closing fence line, last table row | none | either way is harmless |

### 2.6 Lists, block quotes, code and inline formatting

- **Lists**: `- ` / `1. ` land in `Body-Text`; numbering and indentation come from the engine's
  three-level numbering definition (Enter, changing the level and changing the number format all
  still work in Word); **two spaces of indentation is the next level, at most three levels**; the
  fourth level and beyond merge into the third. Lists inside block quotes are supported too.
- **Equivalent spellings**: list markers `*` / `+` / `1)` and `~~~` code fences are accepted;
  a closing `###` on a heading line is ignored. They land in the same structure, not separate syntax.
- **Block quotes**: write `> ` as usual; the format file must declare a `Block-Text:` style
  line (the built-in presets already do).
- **Code blocks**: a ``` fence lands in `SourceCode`; the base template already gives it a
  monospace font, zero indentation, single line spacing and left alignment, so **it works without a
  `SourceCode:` line**; write one only to change size or colour. Inline `` `code` `` uses
  `VerbatimChar`; its font is fixed in the base template as Consolas/宋体 and is **not in the
  format file** — change that character style in Word to alter it.
- **HTML comments**: `<!-- … -->` is removed before export and never reaches Word; comments
  inside code blocks are kept verbatim. Apart from the strict HTML table syntax above, HTML tags themselves are not supported; HTML entities such
  as `&amp;` are decoded to characters.
- **Footnotes**: write `[^1]` in the body plus `[^1]: the note text`; **nothing has to be declared
  in the format file** (without it the style is inferred from the body: same font and
  alignment as the body, one size smaller, single line spacing, superscript number). Inline
  formatting, links and citations work inside a note; **math is not supported there** and fails the
  export with a message instead of being printed as plain text.
- **Paragraphs and line breaks**: **one line is one paragraph**; consecutive plain lines are never
  joined — a short one-sentence paragraph per line is a normal way to write, and each one can carry
  its own `%%` style. For a break *inside* one paragraph (an address, verse, a long title), end the
  line with a backslash or two spaces: it becomes a line break within the same paragraph, with the
  paragraph properties unchanged. **A multi-line address needs only one style line**:

  ```markdown
  %% 作者 北京大学计算机学院\
  北京市海淀区颐和园路 5 号\
  100871
  ```

  The later lines omit `%%`; they continue the first, and the result is still one paragraph with
  one set of paragraph properties. Suspected wrapping (a line without closing punctuation followed
  by another plain line) arrives as one grouped warning with the line numbers; leave it alone when
  the lines really are short paragraphs.
- **Inline formatting is written directly in the text**: `**bold**`, `*italic*`,
  `~~strikethrough~~`, `[underline]{.underline}`, `H~2~O`, `x^2^` — the renderer writes them
  straight as character properties; no declaration in the format file is needed and they do
  not conflict with style-level settings.
- **Links**: write `[text](url)`; a title (`[text](url "title")`) is not supported — Word has no
  place for it, and pre-flight rejects it.
- **Asterisks are read on both ends**: `(1*S*,2*R*)` and `y = 4054.1*x*` are italic; only when
  **both** runs touch a letter or digit is it multiplication and printed literally (`2*3*4`,
  `a*b*c`) — CommonMark reads that as italics, this engine deliberately does not. Write `\*` (a
  backslash escape, available for any ASCII punctuation) for a literal asterisk; an asterisk that
  looks like emphasis but is not parsed draws a reminder.
- **Fonts are free**: any font installed locally (`SimSun`/`宋体`, `FangSong`/`仿宋`,
  `仿宋_GB2312`, `方正小标宋简体`, `Microsoft YaHei`/`微软雅黑`, `KaiTi`/`楷体`).

### 2.7 Manuscript header: YAML carries configuration only, never position

There is one criterion: **YAML has no position.** Anything whose "which page, which paragraph" is
decided by the author goes into a body style line. The title especially — it may be the first line
of page 1, or it may come after a cover page; in YAML it can only be the former.

| Element | How to write it |
|:--|:--|
| Bibliography, CSL style | YAML `bibliography:` / `csl:` |
| Cross-reference prefixes, numbering by chapter | YAML `crossref:` (`eq-prefix`, `chapters`; figure/table cross-references are not supported) |
| Whether citations are hyperlinked | YAML `link-citations:`, on by default; with `false` the in-text citation gets no hyperlink (the bibliography bookmark stays) |
| Title, subtitle, author, date, abstract, keywords, references section title | body style lines |

Unknown keys are errors (a typo such as `bibliograph:` must not silently become “not written”).
The frontmatter is delimited by `---`; both `---` and `...` end it.

```markdown
---
bibliography: references.bib
csl: apa.csl
---

%% Title My Document Title

%% Author Jane Doe

%% Abstract The abstract text …
```

> **`title` / `subtitle` / `author` / `date` / `abstract` / `keywords` / `reference-section-title`
> in YAML are rejected by the pre-flight check**, and the error names the exact line to write
> instead. This is not a compatibility gap.

### 2.8 Unsupported syntax

These do not raise an error on their own; they would print the raw syntax into Word unchanged, so
the pre-flight check always stops them and gives an alternative:

HTML tags outside the strict HTML table syntax and `<https://…>` autolinks, horizontal rules `---`, setext (`====`) headings,
definition lists, task checkboxes `- [ ]`, tables without leading and trailing pipes, a block quote
inside a block quote, full-width `％％`, four-space indented code blocks, inline maths spanning two lines, a second paragraph in a list item (blank line +
indentation), a fenced code block directly after a list item's text (no blank line), a heading with no space after `#`, a heading with only `#` and no text, properties
other than `width` on an image line (such as `{align=right}`), image formats Word cannot hold
(`.svg`, `.webp`, `.eps`, `.emf`, `.wmf` — save them as PNG, or reference a PDF), `==highlight==`,
`[text]{.class}` (other than `.underline`), `\(...\)` inline maths (write `$...$`), `\[...\]` display
maths (write `$$...$$`), reference-style links `[text][ref]` with `[ref]: url` (write `[text](url)`).

---

## 3. The format file

The format file (`format.txt` throughout this manual — the name is free) is a small language: one style per line, every property written on that line.
Four rules:

1. **Start with the current schema**: the first line must be `# schema: 1`. A missing header, a header after another comment, an older value or a future value is rejected as non-conforming; there is no migration for older formats, so regenerate the format against the current rule.
2. **Write every property on one line**: each style line must contain
   `font size [bold/not-bold italic/not-italic] alignment line-spacing space-before Npt
   space-after Npt indent Nchars`. When there is no paragraph spacing or indent, **still write it
   explicitly**: `space-before 0pt space-after 0pt indent 0`.
3. **Assemble in complete sets by structure**: the five base lines are needed by every document
   tables / figures / abstract and keywords / references / TOC / block quotes / footnotes
   are added in complete sets for the structures the manuscript actually uses. If a structure is
   used but its lines are missing, the pre-flight check reports it.
4. **Start from a preset**: do not start from a blank file. Copy a built-in preset (its path is
   printed by `md-to-word --contract`) next to the manuscript and change only the lines the user
   explicitly mentioned.

**Comments**: a whole line starting with `#` is a comment; **a `#` inside a line is not** — in
`Body-Text: Times New Roman 12pt #bold` the `#bold` is reported as an unknown word (the only
in-line use of `#` is colour, `color#1F4E79`).

### 3.1 Vocabulary (one canonical spelling per property per language)

A style line has the form `<style name>: <property 1> <property 2> …` (either `:` or the full-width
`：` works). **Keywords accept Simplified Chinese and English only — Traditional Chinese key names are
not accepted in `format.txt`** (write `Paper: A4` / `Proofing Language: zh-TW` or Simplified `纸张：A4`
/ `校对语言：zh-TW`; the `.md` manuscript itself can freely use Traditional Chinese). **Any word outside
this table is an error with its line number** — parsing consumes whole words, so an unrecognised word
is reported: it is neither silently dropped nor misread by another rule.

| Property | Canonical spelling | Example | Wrong spelling or note |
|:--|:--|:--|:--|
| Font | `<CJK font>/<Latin font>`, or a single font | `SimSun/Times New Roman` | — |
| Font size | `<number>pt`, or a Chinese size name | `12pt`, `小四`, `三号` | `12` (no unit), `12lb`, `12磅` |
| Bold | `bold` / `not-bold` | `bold` | `notbold`, `bold=true` |
| Italic | `italic` / `not-italic` | `italic` | `notitalic`, `oblique` |
| Alignment | `center` / `left` / `right` / `justify` | `left` | `centre`, `middle`, `justified`, `both` |
| Colour | `color#<six hex digits>` | `color#1F4E79` | `color blue` (colour names are interpreted differently across devices, so only hex values are accepted); inline `{color=…}` has no effect |
| Line spacing (multiple) | `line-spacing <number>` | `line-spacing 1.5` | `line-spacing 1.5x`, `line-spacing single` |
| Line spacing (fixed) | `line-spacing <number>pt` | `line-spacing 20pt` | `fixed-line-spacing 20pt` (pins the line height at N pt, so content taller than it is clipped) |
| Line spacing (minimum) | `min-line-spacing <number>pt` | `min-line-spacing 25pt` | `line-spacing-min 25pt` — reported on the spot with the expected form |
| Space before / after | `space-before <number>pt` `space-after <number>pt` | `space-before 0pt space-after 6pt` | — |
| Indent (required; one kind per line) | `indent <number>chars` (Chinese manuscripts) / `indent <number>in` (English) / `hanging-indent <number>in` | `indent 2chars`, `indent 0` | `indent 1cm`, **writing both first-line and hanging indent on the same line** |
| Left indent | `left-indent <number>chars` | `left-indent 2chars` | `indent-left 2chars`, `left-indent 2cm` |
| Dot-leader tab | `dot-leader-tab` | add it to a hand-typed line: the page number is right-aligned at the end, with a dot leader | writing a position number; writing it on `TOC-1/2/3` has no effect |
| Pagination control | `keep-with-next`, `page-break-before`, `keep-lines`, `widow-control` / `no-widow-control` | `Heading-1: … keep-with-next page-break-before` | — (`page-break-before` is more robust than a hand-written `{{< pagebreak >}}`: after content is added or removed the heading still starts on a new page automatically) |
| TOC inclusion | `join-toc` / `no-toc` | `References-Title: … join-toc`, `Abstract-Title: … no-toc` | Required on `Abstract-Title` / `References-Title` whenever TOC styles are declared; invalid on body styles (`Body-Text` / `First-Paragraph` / `Normal` / `Compact`) or `Heading-1–6` (per-heading opt-out uses `{.unlisted}`) |
| Header inclusion | `join-header` / `no-header` | `References-Title: … join-header`, `Abstract-Title: … no-header` | Required on `Abstract-Title` / `References-Title` whenever headers use `{style-title:Heading ...}`; cannot combine with `no-toc`, and invalid on body styles or `Heading-1–6` |
| Repeat across pages | `repeat-header` | `Table Header: … repeat-header` | writing it on any style line other than `Table Header:` (it describes the header row) |
| No border | `no-border` (removes the bottom border built into the base template) | `Title: … no-border` | `border-bottom-none` — identical output to `no-border`, so only one spelling is kept |
| Bottom border | `border-bottom-<single\|double\|even-double\|thick-thin\|triple>` `[border-width <N>pt]` | `Header: … border-bottom-double border-width 1.5pt` | `underline` (that is a character property); `border-width` on its own (nowhere to land without a bottom border) |
| Character spacing | `char-spacing <N>pt` (positive widens, negative tightens) | `char-spacing 0.5pt`, `char-spacing -0.2pt` | `letter-spacing 0.5pt` |
| Paper | `Paper: <A4\|Letter>` (defaults to A4) | `Paper: A4` | `Paper: B5` |
| Margins | `Margins: top <N>cm bottom <N>cm left <N>cm right <N>cm` | `Margins: top 2.54cm bottom 2.54cm left 2.54cm right 2.54cm` | — |
| Gutter | `Gutter: <N>cm` | `Gutter: 1cm` | Subtracted from usable text-block width (sits on the inside edge when `Mirror Margins: on` is enabled) |
| Mirror margins | `Mirror Margins: <on\|off>` | `Mirror Margins: on` | For double-sided printing, so `Margins:` `left`/`right` become inside/outside margins |
| Header / footer distance from the edge | `Header Distance: <N>cm` / `Footer Distance: <N>cm` | `Header Distance: 1.40cm` | — |
| Document grid | `Document Grid: <N> lines` | `Document Grid: 22 lines` | the ceiling is "text-block height ÷ body line height" (12 pt at 1.3 spacing = 34 lines); beyond it you get a warning; **there is no "characters per line" switch** |
| Latin font | `Font: <typeface>` (global Latin default) | `Font: Times New Roman` | — |
| Proofing language | `Proofing Language: <language code>` | `Proofing Language: en-US`, `zh-CN`, `zh-TW` | `Proofing Language: English` (without it the base template proofreads as English, and Word flags Chinese text as misspelled throughout). **It also decides the language of the default CSL, cross-reference prefixes and equation-number appearance**: an explicit format wins; the manuscript is used only when the format declares no proofing language |
| Punctuation compression | `Punctuation Compression: <compress\|none\|kana>` | `Punctuation Compression: none` | Defaults by proofing language when omitted: `zh-CN` → `compress`, `zh-TW`/`zh-HK`/`zh-MO`/`en-*` → `none` (keeps centred Traditional Chinese full-width punctuation intact), `ja-*` → `kana` |
| Table (required when the manuscript has tables) | `Table: <center\|left\|right> <three-line\|grid\|top-bottom\|none> [border-top/border-bottom/border-header <N>pt (rule widths)] [border-inside <N>pt (grid only)] [valign center\|top\|bottom] [cell-margin <N>cm] [space-after <N>pt] [no-row-split]` | `Table: center three-line border-top 1pt border-bottom 1pt border-header 0.25pt valign center` | writing `border-inside` for three-line or top-bottom (there are no inner rules); writing any border width for `none`; `cell-margin` applies to all four sides and is in cm, not pt; without it the default is Word's Normal Table (0.19 cm left/right, 0 top/bottom); `space-after` falls after the table, table notes included |
| Paragraphs in tables | `Compact: <paragraph properties, same syntax as a style line>` | `Compact: Times New Roman 10pt center …` | — (the font, size and alignment of table text **can only come from this line**; without it a paragraph inherits the body's 2-character first-line indent) |
| Header row (required when the manuscript has tables) | `Table Header: <paragraph properties> [repeat-header]` | `Table Header: Times New Roman 10pt bold not-italic center line-spacing 1.0 space-before 0pt space-after 0pt indent 0 repeat-header` | — |
| Table width | **Do not declare it** — sized by content by default | — | to set column-width ratios, vary the dashes in the separator row |
| Header / footer styles | `Header: <paragraph properties>` / `Footer: <paragraph properties>` | `Header: Times New Roman 9pt center line-spacing 1.0 space-before 0pt space-after 0pt indent 0` | putting content into a style line — the font segment is the only free text, so in `Header: Some University 9pt …` the words `Some University` are silently accepted as a font name |
| Header / footer content | `Header Content:` / `Footer Content:`, plus `Even Header Content:` / `First Header Content:` / `Even Footer Content:` / `First Footer Content:` | `Header Content: {style-title:Heading 1}` | `{style-title:一级标题}` (only a Word style name is accepted); writing a content line without its style line counts as a missing required line |
| Page number format | `Page Number: <decimal\|roman\|lowerRoman\|lowerLetter\|upperLetter> [start <N>]` | `Page Number: decimal start 1` | `Page Number: 1,2,3`; declaring it without `{page}` (the number appears only through header/footer content) |
| Equation number position | `Equation Number: <right\|inline>` | `Equation Number: inline` | without it the default is `right` (the number sits at the right edge of the text block) |
| Equation number format | `Equation Number Format: <template>`, `{n}` = ordinal (required), `{c}` = chapter (optional) | `Equation Number Format: ({c}.{n})` | writing `{c}` while the manuscript does not enable `crossref.chapters` (the pre-flight check stops it) |
| Appendix equation number format | `Appendix Equation Number Format: <template>`; falls back to `Equation Number Format` when omitted | `Appendix Equation Number Format: (App {c}.{n})` | only meaningful when the manuscript has an appendix; `{c}` takes the appendix heading's identifier |
| Footnote (optional) | `Footnote: <paragraph properties>` | `Footnote: Times New Roman 9pt not-bold not-italic left line-spacing 1.0 space-before 0pt space-after 0pt indent 0` | writing half of it (`Footnote: Times New Roman 9pt`) — once declared, every field must be present |

Chinese spellings parse as well and may be mixed into the same line: `加粗` / `不加粗`, `倾斜` /
`不倾斜`, `居中` / `左对齐` / `右对齐` / `两端对齐`, `行距1.5倍`, `行距20磅`, `段前0磅`, `段后6磅`,
`首行缩进2字符`, `悬挂缩进0.5英寸`, `左缩进2字符`, `颜色#1F4E79`, `无边框`, `下边框双线`,
`边框粗1.5磅`, `字距0.5磅`, `与下段同页`, `段前分页`, `段中不分页`, `孤行控制`, `取消孤行控制`,
`加入目录`, `不入目录`, `加入页眉`, `不入页眉`, `跨页重复`, `点线制表位`. The configuration keys have Simplified Chinese forms too (`纸张：`,
`页边距：`, `对称页边距：`, `西文字体：`, `校对语言：`, `标点压缩：`, `页眉距边界：`, `页脚距边界：`,
`装订线：`, `文档网格：`, `页码：`, `表格：`, `表头：`, `页眉：`, `页脚：`, `页眉内容：`, `页脚内容：`,
`公式编号：`, `公式编号格式：`, `附录公式编号格式：`, `脚注：`); the Chinese column of the vocabulary is
in the Chinese manual.

**Fields available in headers and footers** (closed set; anything else is an error): `{page}`,
`{total-pages}`, `{style-title:<Word style name>}` (e.g. `{style-title:Heading 1}` = the current
chapter title). Field values are computed by Word and updated when the document is opened or shown
in print preview.

### 3.2 A few hard rules that are easy to trip over

- **Units**: a font size is written `12pt`; line spacing, space before/after, border width and rule
  widths also take `pt` in English input (`磅` in Chinese input). A font size written as `12磅` is
  an error with the expected form. Note that a bare number after `line-spacing` is a multiple:
  `line-spacing 20` means 20×, not 20 pt — write `line-spacing 20pt` for an exact height.
- **Indent is a required field on every style line**: omitting it fails at template generation; it
  does not silently inherit `Normal`.
- **`Figure` and `Image-Caption` are two different styles**: `Figure` is the paragraph holding the
  image (its alignment is controlled by its style line); `Image-Caption` is the caption text.
  When the alignment of `Figure:` is not `center`, the image sits left or right and looks like
  "the image is not centred".
- **`Compact` governs table paragraphs only**; **list items go through `Body-Text`** and do not
  follow `Compact` (otherwise every item would be centred line by line).
- **TOC entry styles take effect**: font and indentation survive a TOC update; the dot leader and
  page number are generated by the TOC itself, so `dot-leader-tab` does nothing for TOC entries.
- **First-line indent and hanging indent are mutually exclusive**; if both appear on one line only
  one takes effect, so the generator reports an error.
- **Without a width, the border style's built-in default is used**; 1/4 pt is Word's thinnest
  single line.
- **With "different odd and even pages" / "different first page" enabled, containers you did not
  write explicitly are "empty" rather than "inherit the default"**: writing only
  `Footer Content: {page}` and then `Even Header Content: …` leaves even pages without any page
  number at all. The generator fills the empty slots automatically and says so.

### 3.3 The four ways to obtain a format file

| What you have | What to do |
|:--|:--|
| An empty directory, and you want to see output first | `md-to-word init` writes a complete preset as `format.txt` plus a `hello.md` that exports as-is; edit from there |
| A reference `.docx` template | `md-to-word-template reference.docx -o format.txt` reverse-engineers a draft; **items it can read but not express are listed at its end**; hand-applied direct formatting is invisible — compare against the original line by line |
| Format instructions in text or given verbally | fill in whatever the user stated explicitly; derive and fill the unmentioned required fields of the same set |
| Nothing at all | use a built-in preset, export a standard `.docx` first, then adjust from feedback |

Built-in presets: `zh-academic` (Chinese default), `zh-thesis` (generic degree thesis: 22-line grid, double-line chapter header, dot-leader TOC; adjust to the school's rules), `zh-tw-academic` (Traditional Chinese: `PMingLiU`
body, `Microsoft JhengHei` headings, `zh-TW` proofing, no punctuation compression), `zh-report`
(modern technical report, demonstration layout: the level-1 heading carries a brand colour —
drop the colour for formal reports), `zh-gb9704` (GB/T 9704-2012 official-document body: A4,
16pt 仿宋, 22 lines per page — not the red-header letterhead or 版记),
`en-nature` (default for other languages; generic single-column journal layout — the id is a
historical name, not the Nature publisher template) and `en-apa-student` (APA 7 student paper). Without `--preset`, the default follows the
manuscript's language only, never `--lang`.

### 3.4 Style names (closed vocabulary)

`Title` `Subtitle` `Author` `Date` `Abstract` `Abstract-Title` `Keywords` `Heading-1`
`Heading-2` `Heading-3` `Heading-4` `Heading-5` `Heading-6` `Body-Text` `First-Paragraph`
`Normal` `Compact` `Table-Caption` `Table-Note` `Figure` `Image-Caption` `Bibliography`
`References-Title` `Block-Text` `Header` `Footer` `Footnote` `SourceCode` `TOC-Heading` `TOC-1`
`TOC-2` `TOC-3` `TOC-4` `TOC-5`

Chinese names are accepted as well (`正文`, `一级标题`, …). `md-to-word --contract --json` returns
every style name in both languages, and the built-in presets (`zh-academic.txt`, `en-nature.txt`)
show the full spelling in context.

There are no synonyms in either language: any name outside the lists above is an error.
- Every property and style name also has a Chinese canonical spelling, so the two vocabularies can
  be mixed (`正文：宋体/Times New Roman 小四 行距1.5倍`). Negations must keep the hyphen:
  `not-bold`, `not-italic`. Error messages follow the message language `--lang` (`auto` uses the
  input language); it does not change `doc_lang`.
- **Always required**: `Title`, `Heading-1`, `Body-Text`, `First-Paragraph`, `Normal`.
- **Required when used**: `Heading-2`–`Heading-6` by the actual heading depth; tables →
  `Table` + `Table Header` + `Compact`; figures → `Figure` + `Image-Caption`; TOC →
  `TOC-Heading` + `TOC-1/2/3` (4 and 5 are optional but must be consecutive); abstract →
  `Abstract-Title` + `Abstract`; references → `References-Title` + `Bibliography` (when using
  `.bib`); block quotes → `Block-Text`; `Header Content` requires `Header` (same for the footer,
  including section-level `… Header Content` rows).
- `Table` and `Table Header` are table-configuration rows, not paragraph-style names; their
  syntax is in the vocabulary section above. The style list above contains paragraph and character styles.
- **Linked requiredness**: `join-toc` / `no-toc` is required on declared `Abstract-Title` /
  `References-Title` **only when TOC styles are declared**; `join-header` / `no-header` is
  required on them **only when headers use `{style-title:Heading ...}`**. Plain documents that use
  neither need no TOC or header clauses.

### 3.5 Deriving the rest when the user only specified part of it

1. **Explicit wins**: whatever the user or journal states is filled in verbatim.
2. **Disciplinary fallback**: when unspecified, borrow the authoritative standard for the field
   (APA 7th for English social sciences, IEEE for engineering, GB/T 7714 for Chinese).
3. **Derive relatively from the body**: data and notes (`Compact` / table note / code / footnote)
   one size smaller than the body, line spacing tightened to single, 0 pt before and after;
   captions 1 pt smaller than the body or the same size in bold; Heading-1 is 2–3 pt larger than
   the body, the document title 4–6 pt larger.

Defaults come from the built-in presets.

---

## 4. References (`.bib` / CSL-JSON)

The engine generates the bibliography; the author supplies the library and the citation keys. The
order of work is in `--guide`; with no explicit format requirements, use a built-in preset, ship a
compliant `.docx` first, then fine-tune from feedback.

- **No references**: do not write `bibliography:` or `csl:` in YAML, and do not use `[@key]` in the
  body.
- **With references**: write `bibliography: refs.json` (recommended) or `refs.bib` and `csl: <style>.csl` in YAML. The reference
  list is generated by the engine; the user **does not write** the list and does not write
  `%% Bibliography` (the pre-flight check rejects it) — the engine inserts it after the references
  section title line.
- **Prefer CSL-JSON** (e.g. Zotero: `File → Export Library → CSL JSON`, also supported by Mendeley and Crossref `.json` exports):
  the top level is an array of items, or `{"items": [...]}`; every item needs an `id` (the
  `[@id]` key). CSL-JSON preserves `family`/`given` vs. `literal`, which avoids ambiguity for Chinese
  polyphonic surnames under pinyin sorting. The **content** decides, not the extension — a `.json`
  file holding BibTeX works too. Malformed JSON is reported by pre-flight as `gate.bib.invalid` with
  the file; CSL-JSON has no `crossref` inheritance.
- **`.bib` is also supported, with lenient parsing**: a small BibTeX syntax error (a missing brace, a
  malformed entry) may be skipped, or may swallow later entries; it does not produce a
  `gate.bib.invalid` error. Check hand-written `.bib` files with a BibTeX tool first; Zotero exports
  are usually fine.
- **Hand-written reference lists are not supported**: if only hand-written entries exist, first turn
  them into `references.json` (CSL-JSON, recommended) or `references.bib`, then cite from it.
- When `csl:` names a built-in file (such as `apa.csl`), the package looks it up automatically; it
  also accepts a path relative to the manuscript's directory or an absolute path. **A CSL you bring
  is normalised automatically**: `hanging-indent` and `line-spacing` are removed from
  `<bibliography>`, and one line says so.
- **Unsupported CSL constructs stop the export**: if a style uses an element or attribute this
  tool does not implement, pre-flight names the construct and stops; it will not silently drop
  content. Current hard boundaries are `class="note"` (note/ibid styles), `institution`,
  `suppress-author` (style-level; the body's `[-@key]` is unaffected), `et-al-subsequent-*`,
  `gender` / `gender-form`, `display="indent"`,
  `givenname-disambiguation-rule="all-names"`, and
  `subsequent-author-substitute-rule` rules other than `complete-all`.
- **Numeric styles**: the engine puts a tab after `[n]`, which lands on the `Bibliography`
  hanging indent and lines the entry text up in a column.
- **Without `csl:`**: Simplified Chinese manuscripts (`doc_lang=zh`) default to GB/T 7714-2015
  numeric; Traditional Chinese (`zh-tw`) and other languages default to APA 7th.
- **Citation syntax**:

  | Syntax | Rendered as |
  |:--|:--|
  | `[@key]` | parenthetical citation; several `[@a; @b]`, with a page `[@a, p. 33]` (`[@a, 33]` is the same), with a prefix `[see @a]` |
  | `[-@a]` | year only: `[-@a]` renders as `(2020)`; mix with full citations as `[@a; -@b]`, or add a prefix `[see -@a]` |
  | `@key` | narrative citation (`as @a points out`); with a page `@a [p. 33]` |
  | `user@example.com` | emitted verbatim — an `@` preceded by an ASCII letter or digit is not a citation (Chinese characters do not count, so `见@eq-1` is a reference) |

- **Keys that do not match are stopped by the pre-flight check**: citing a key that is not in the
  `.bib`, or omitting `bibliography:` from YAML, is reported before export with a line number.

---

## 5. Export and gates

### 5.1 Six things in one command

```
pre-flight check → build the style template → read into the document model → write OOXML
→ content-integrity check → audit the product against the format file line by line
```

The style template is generated fresh on every export; styles come from the format file only.

- Check without writing: `md-to-word manuscript.md --validate-only` runs the same format resolution, pre-flight and full trial export in a temporary directory. Exit `0` / `1` with line-numbered errors. Add `--json` for CI or agents.
- A failed export leaves no half-written `.docx`: it is written to a temporary file and swapped in only after every gate passes. An existing target is left untouched; `warnings` reports `pipeline.stale_output`.
- Every normal export writes a fixed allowlist into `customXml/mdw_meta.xml`: tool version, export time, content build identity, format hash (plus the public preset id when applicable), document language, and — when available — the Git commit id and whether every build input was captured by it. Commit messages, branches, tags, remotes, authors, paths, filenames and dirty-file lists are never written. `--blind-review` omits the entire Git block.
- `build_id` hashes the actual manuscript, format, bibliography/CSL, assets, base template and relevant options: it is stable for the same inputs and options, excludes export time and final ZIP bytes, and is not a signature. `info --json` exposes both `vcs.dirty` and the positive `vcs.inputs_captured`. `info` prints the inspected file's path in the terminal, but never embeds paths in the document; a public repository's commit id can still be looked up, so use `--blind-review` when repository linkage itself must not travel.
- An exported file is a snapshot of one build and is not a migration target for older versions. When requirements change, edit the Markdown or format and re-export. `info` reads only the current record format and gives a generic re-export message when a record is missing, damaged or non-conforming.

The post-flight check compares every digit string, Chinese character and Latin-script word, counting occurrences: it catches losses, not additions, and ignores generated content (TOC, caption numbers, bibliography). It does not verify order, position, layout, the `.bib` library, headers or footers. Spot-check beyond that.

A `.docx` supplied by an institution, university or journal has two ways:

- **Styles only** — read it into a format file and export as usual (below).
- **Keep its cover too** — use that `.docx` as the base and pour the body in with `--base-template`.
  Styles still come from the format file; the base supplies the front matter and global document
  settings.

```
md-to-word-template template.docx -o format.txt   # reverse-engineered draft; check it item by item
md-to-word paper.md -f format.txt -o paper.docx
```

Reads **effective style values**: paper size, margins, gutter, mirror margins, punctuation compression, header/footer distances, page-number format, document grid, proofing language, header/footer text and fields, table styles (the style the tables actually reference), and each style's fonts, size, spacing, indent and alignment after walking `basedOn` and `docDefaults`. The export still builds its own template; mark multi-section templates with `{{< section >}}`.

Extraction limits (listed at the end of the draft):

- Not read: direct paragraph formatting (hand-tuned spacing, manual indents, a single bold word) and tables without a style.
- Read but not expressible: borders other than the bottom one, shading, pictures/shapes in headers and footers. Add them in Word after export.
- Headers and footers are resolved by reference; when sections differ, the body's is used with a note.

**Do not extract this tool's own products**: they carry `customXml/mdw_meta.xml` (`kind="product"`) and are refused. Keep the exported `format.txt` or use the original template. Treat the draft as a draft: check it item by item before typesetting.

### 5.2 Two pre-flight levels; the criterion is "would the mistake be visible?"

| Level | Criterion | Examples |
|:--|:--|:--|
| **Blocking** | A silent error you cannot see afterwards | Lost characters (a table row with the wrong column count), degradation to literal text (`\tag{}`, undefined cross-references), formatting that never takes effect (a style name missing from the template, a table style missing from the format file), an abstract or keywords written in YAML, a caption written into the image's square brackets |
| **Reminder** | Visible, just non-compliant | An over-wide image (it gets clamped), a caption too far from its figure or table, skipped heading levels, an extra page break after a section break, a wrapped paragraph, a word-internal asterisk printed literally |

Reminders do not block export. `--no-check` exists only for debugging the tool; do not use it for delivery. Reminders are merged into one line per kind (up to eight line numbers) and carried in `--json` `messages`. Diagnostics follow the message language `--lang` (`auto` uses the manuscript language; explicit `zh`/`en` overrides it); the bracketed category tag is stable.

### 5.3 Check with your own eyes before delivery

Exit `0` only means the gates passed. Table row heights and column widths, equation/caption placement, headers and footers still need a check in Word.

With dynamic fields (TOC, `{style-title}` headers, cross-section page numbers) or wide complex tables, run `--pdf` before delivery:

```bash
md-to-word manuscript.md -o out.docx --pdf
```

Check four places: first page / widest table page / equation-heavy page / references page.

## 6. Capability limits

**Fonts and the opening environment**: a `.docx` records font *names*, not the fonts themselves;
what the reader sees depends on the machine that opens the file. The presets declare the fonts
found on Chinese Windows + Microsoft Word (SimSun/SimHei/FangSong/KaiTi, Times New Roman; PMingLiU
and Microsoft JhengHei for zh-TW; FangZheng XiaoBiaoSong is not a system font and must be installed
for GB/T 9704 titles). When a font is missing, Word substitutes it and pagination may shift; the
declaration inside the file does not change. Check the delivered file on the target machine or with
`--pdf` before formal delivery. **Microsoft Word is the acceptance target**: WPS opens the `.docx`,
but does not expand the table of contents and may show `Error! The style is not specified.` in a
chapter header; if the recipient uses WPS, check the file there too.

**Supported**: every paragraph property a style line can declare (font, size, bold and italic,
style-level colour, alignment, indentation, line spacing, paragraph spacing, borders and table rule
widths, character spacing, pagination control); paper size, native gutter, and double-sided mirror
margins; proofing language and punctuation compression; headers, footers and the three kinds of
field; different odd/even pages and a different first page, per-section page numbers; tables
(three-line, full grid, top-and-bottom rules, borderless, repeating header rows, cell alignment and
margins, column-width ratios, plus native horizontal/vertical spans and multi-row headers from the
strict HTML table syntax); native OMML equations and cross-references; figures and captions;
`.bib` + CSL references; inline formatting (`**bold**`, `*italic*`, `~~strike~~`, `[text]{.underline}`,
`^sup^`, `~sub~`, inline code, links); three-level lists and lists inside block quotes; footnotes;
and preserving existing `.docx` covers/front matter via `--base-template`.

**Sort the responsibility first**: the three tables below separate what this tool deliberately does
not do, what Word/the format itself limits, and what is a configurable design parameter. Rows marked
"Word" are not defects of this tool; rows marked "not supported" either leave the text verbatim or
stop the export instead of dropping content.

**Requires all three layers**: whole-style font/colour/spacing/alignment changes are declared in
`format.txt` (`color#1F4E79` etc.) and triggered with `#` or `%% Style Name` in the manuscript;
local bold/italic/sub-superscript/underline/monospace is written directly in Markdown
(`**bold**`, `*italic*`, `H~2~O`, `x^2^`, `[text]{.underline}`, `` `code` ``). Custom graphical
covers, crests, signature pages and fill-in underlines: **pass an existing `.docx` via
`--base-template` to keep the front matter verbatim while compiling the body**; without a
`.docx` base, only plain-text covers (via `%%` + `{{< section >}}`) are possible, so merge graphical
covers in Word.

**Not supported by this tool**:

| Requirement | What happens |
|:--|:--|
| Inline per-word text colour (e.g. two red words inside a paragraph) | No `{color=…}` inline syntax; the text **stays verbatim** and does not change colour. Apply it in Word afterwards or use a dedicated paragraph style |
| Diagonal header cells, cell shading and HTML/CSS table styling | Use the strict HTML table syntax above for merged cells; attributes outside that syntax fail. Add purely visual diagonal splits and shading in Word |
| Multi-column layouts, floating figures with text wrapping | Single-column layout and standalone centred figures only; double-sided `Mirror Margins: on` and `Gutter` *are* supported |
| Arbitrary tab stops | The format file recognises `dot-leader-tab` only (right-aligned with a dot leader); add other tab stops in Word |
| Fenced code block directly after a list item's text (no blank line) | A list item carries paragraphs only; the export stops and asks you to move the code block out of the list. Put a blank line before the indented fence instead: the block is then written as a standalone paragraph after the list (no longer part of the item) |
| Equations inside footnotes | Footnotes support inline formatting, links and citations; an equation stops the export |
| Automatic splitting of over-long equations | Not split; Word wraps at an operator — split it into several equations if the break is awkward |
| Vector PDF figures | Rasterised at 300 dpi; replace it in Word after export if you need the vector |
| Automatic updates of citations and the bibliography (Word fields / Zotero plugin) | Citations and the bibliography are written as text at export time, not Word fields; edits in Word do not update them — re-export after changing the manuscript. Use the Zotero plugin if you need live updating inside Word |
| Right-to-left scripts (Arabic, Hebrew) | Laid out left to right (no paragraph bidi): nothing is lost, but alignment and punctuation direction do not follow RTL convention; set paragraph direction in Word after export |
| A style declaring both `no-toc` and `join-header` | Format validation fails: the two conflict. Change the declaration, or split sections with `{{< section >}}` to set that section's header |

**Limits of Word / the format itself** (not something this tool can change):

| What you see | Why |
|:--|:--|
| Inline math containing sums/integrals/roots makes that line taller | Line spacing is a paragraph property; Word will not shrink a single inline formula (often about 1.5×) |

**Design parameters (configurable, not defects)**:

| Parameter | Default | How to change it |
|:--|:--|:--|
| Table cell padding | 0.19 cm left/right, 0 top/bottom (Word's Normal Table) | Declare `cell-margin <N>cm` to use one value on all four sides; narrow columns shrink accordingly |
| Table column widths | Proportional to the dashes in the separator row | More columns mean narrower columns; pre-flight warns about narrow ones. Reduce columns or add padding |
| List depth | Three levels; the fourth level and beyond merge into the third | Split into a new three-level list, or demote to body paragraphs |
| Image wider than the text block | Clamped to the text block (15.92 cm on A4 with 2.54 cm margins, less any gutter) | Reduce `width=` or widen the text block before export |

Pre-flight computes the real text block from the format file and warns when an absolute width or a
percentage above 100% will overflow (a warning, not a stop).

**Known CSL differences (not hard boundaries)**:

| What you will see | What to do instead |
|:--|:--|
| Simplified Chinese author-date bibliographies sort Chinese entries by Hanyu Pinyin (enabled when `default-locale-sort` or `default-locale` is `zh`/`zh-CN`/`zh-SG`/`zh-Hans`, including common polyphonic surname readings and per-syllable tone tie-breaking; Traditional Chinese locales such as `zh-TW`/`zh-HK` still sort by code point) | Adjust rare polyphonic surnames or Traditional Chinese stroke order in Word if required, or use a numeric style |
| `left-margin` / `right-inline` drive the number column of numeric styles; other layouts flow inline | Adjust the layout in Word, or edit the style |

CSL-JSON `literal` authors are read as organization/whole names without surname overrides.
BibTeX has one untyped author field: comma form `author={单, 雄信}` becomes `family` / `given`,
while other free text stays `literal` and is never guessed as personal by character count. Use
comma form or CSL-JSON when personal surname readings are required. Readings absent from the
built-in dictionary still need the manual adjustment described above.

A narrative citation takes a **single `@key`** (optionally with a locator, `@a [p. 33]`) and puts
the author outside the selected style's brackets (`(Smith, 2020)` → `Smith (2020)`); `[@a; @b]`
remains a parenthetical multi-reference citation. Numeric styles, citations with nothing after the
author (MLA without a locator), and layouts that do not put the author first stay parenthetical.

**Per-entry language**: Chinese entries print 等 and Western entries print et al. in the same
bibliography. The language comes from the entry's `language` / `langid` field (CSL-JSON:
`language`); when absent it is inferred from the title (then the names): Han characters mean
Chinese, kana Japanese, Cyrillic Russian, Latin is treated as English. Chinese journals often give
an English title — add `language = {chinese}` to those entries or they will be treated as Western.
The same language selects the terms a style uses (Chinese 佚名, 卷/期/页 and 《》; Western Anon,
vol./no./pp. and `“ ”`); fixed punctuation written directly in a style (brackets, delimiters) does
not depend on it.

**What determinism means**: the same source and declarations produce the same text, styles,
equations, citations and object relationships. Normal exports embed an export time and Git state,
so byte identity across time is not promised. Zip permissions, entry order and platform marker are
still pinned to avoid incidental differences. Compare unpacked content when checking across
machines.

---

## 7. Built-in CSL

`resources/csl/` inside the package holds 30 styles; every `<bibliography>` has been normalised
(direct-formatting attributes removed, paragraph formatting controlled by the template's
`Bibliography` style). The inventory:

| Group | File name (write this in `csl:`) |
|:--|:--|
| General (start here) | `apa.csl` (default for English and Traditional Chinese manuscripts), `chicago-author-date.csl`, `modern-language-association.csl`, `harvard-cite-them-right.csl`, `ieee.csl`, `acm-sig-proceedings.csl`, `nature.csl`, `science.csl`, `cell.csl` |
| Medicine and life sciences | `american-medical-association.csl`, `bmj.csl`, `the-lancet.csl`, `elsevier-vancouver.csl`, `sage-vancouver.csl`, `springer-vancouver.csl`, `american-chemical-society.csl` |
| Publisher-generic | `elsevier-with-titles.csl`, `elsevier-harvard.csl`, `emerald-harvard.csl`, `springer-basic-author-date.csl`, `springer-mathphys-brackets.csl`, `springer-lecture-notes-in-computer-science.csl`, `multidisciplinary-digital-publishing-institute.csl`, `frontiers.csl` |
| Chinese national standard | `chinese-gb7714-2015-numeric.csl` (default for Simplified Chinese manuscripts), `chinese-gb7714-2015-author-date.csl`, `china-national-standard-gb-t-7714-2025-numeric.csl` |
| Chinese social science journal | `shxyj.csl` (*Sociological Studies* / 《社会学研究》 author-date, by Zeping Lee, CC BY-SA 3.0) |
| Other | `iso690-author-date-en.csl`, `iso690-numeric-en.csl` |

If a journal is missing from the list, download its CSL from <https://www.zotero.org/styles> and
point `csl:` at it; it is normalised automatically on export.

**The three CSL disambiguation methods are implemented here** (the citation engine has none of
them): initials for same-surname first authors (`(D. Zhang et al., 2024)`), extra names when a first
author is shared (`(Bai, Sun, et al., 2024)`), and year suffixes when those still collide
(`2020a` / `2020b`, in the text and in the reference list). Only what the style declares is applied;
numeric styles are untouched.

---

## 8. Wrong output with no error

Diagnostics already carry the line number, the original word and the expected form; they are not
repeated here. The cases below raise no error at all — they only make the output wrong, and they
are the ones the visual check most often misses.

| Symptom | Cause and fix |
|:--|:--|
| Image is not centred | The `Figure:` style line's alignment is not `center` (the figure paragraph's alignment comes from this row) |
| A Chinese manuscript is underlined in red throughout | The format file has no `Proofing Language: zh-CN` (or `zh-TW` for Traditional Chinese) |
| `dot-leader-tab` on a TOC entry has no effect | It is ignored on TOC entries; Word's TOC field generates dot leaders and page numbers |
| References missing from the table of contents | `References-Title` omitted `join-toc` (or declares `no-toc`) |
| The font looks right but is wrong in Word | The reference template's theme attributes override the explicit font; the generator strips `asciiTheme` / `eastAsiaTheme` / `themeColor` / `themeFill` and the rest |
| A table is set to centred but stays left | Whole-table alignment comes from the `Table:` row; `Compact:` and separator colons only affect cell text |
| Inline equations make their line taller or get clipped | Inline math follows the paragraph's line spacing; under fixed spacing (`line-spacing 20pt`) the overflow is clipped, so use `min-line-spacing` or a larger value |
| Declared "22 lines per page" but nothing changed | There is a ceiling: body-height ÷ line-height. Declarations beyond it do not take effect, and the pre-check says so |
| Page numbers continue from the front matter | The body restarts from the format file's `start` |
| Appendix equations numbered (1-1) | The appendix heading was written as a level-2 heading (`## Appendix A`) and treated as an ordinary subsection; write it as a level-1 (`#`) heading |
| Front matter needs page numbers but no header | Declare only `front header: none`; keep `front footer: {page}`, do not write `front footer: none` |
| Two exports of the same manuscript differ | On one platform this should not happen; report a defect. Different bytes across platforms are not a defect |

---

## 9. Theses

### 9.1 What a thesis has that a journal paper does not

Start from the `zh-thesis` preset and adjust it to the school's rules; the rest of this section covers each part.

### 9.2 Cover and front matter

A cover is usually a set (Chinese/English cover, originality statement, authorisation), and `format.txt` cannot express absolute positioning, text boxes or exact alignment in a fixed line grid. Three routes:

1. `--base-template`: keep the school/journal `.docx` as front matter and replace the rest with our body.
2. Text-only cover: with plain text and a simple picture, use `%%` style lines and a picture, then `{{< section front >}}` (or the name your format file declares); confirm first that this is allowed.
3. Merge the cover in Word after export. Never paste an existing cover into the output: same-named styles are redefined and the body follows.

### 9.3 Pour the body into an existing cover template (`--base-template`)

```bash
md-to-word manuscript.md -f format.txt --base-template base.docx --keep-until "author signature" -o out.docx
```

- `--keep-until <text>`: the paragraph containing that text is the last kept line (inclusive); a section break is inserted after it and the rest is dropped. To keep whole sections use `--cover-sections N`. To keep a whole page, name that page's last line. Missing, ambiguous, or a cut after the contents page is refused. The cut point must be a body paragraph: text inside a table cannot be used; pick a phrase after the table, or split the cover into its own section in Word first.
- The contents page is never kept: if the base has one, cut before it; the manuscript writes `{{< toc >}}`.
- The base contributes the front-matter sections (page setup, headers, footers, page numbering), theme, default font/size and undeclared styles. The body's paper, margins, gutter, page numbering, mirroring, punctuation compression, proofing language and declared styles come from the format file.
- `Mirror Margins`, `Punctuation Compression`, odd/even headers and Word compatibility mode must match the base, otherwise the export is refused. For a compatibility mismatch, use Word File > Info > Convert (a normal save does not upgrade), then re-check the cut point.
- Front matter is preserved node-for-node, but body pagination can differ from a standalone export; front-matter pages are verified on a Word machine, the body still needs a look in Word.
- No file is produced unless it verifies. The structural check runs everywhere; the layout check needs Word. Comments or tracked changes in the base skip layout verification and ask for a manual check. The cut point and any fields/macro buttons need a manual check.
- Blind submission: `--blind-review` strips `docProps/` author, company, custom properties, thumbnail, comments and revision authors. It does not anonymise text: names in the body, cover and headers must be handled separately. It applies only during export and cannot directly rewrite an existing `.docx`; re-export from Markdown, using the existing file as `--base-template` when its front matter is needed.

### 9.4 Sections and page numbers

**One rule**: a section marker names **the section below it**, and the format file defines that
name's look. So "front matter in lower-case Roman" is declared as `front page-number: lowerRoman
start 1` (`front header: none`, `front footer: {page}`), and the manuscript writes
`{{< section body >}}` after the contents, before chapter one.

```
# schema: 1
Section: cover
cover footer: none
Section: front
front page-number: lowerRoman start 1
front footer: {page}
```

- `zh-academic`, `zh-thesis` and `zh-tw-academic` declare 封面 / 前置 / 正文 / 附录 for you; in your own format file, name the
  sections as you like (`front`, `body`, `appendix`) and declare each with a `Section:` row.
- When the cover is its own section, write `{{< section cover >}}` at the very start, then
  `{{< section front >}}` after the cover and give `front` no header. A marker at the very start only
  names the first section and adds no blank page; use the built-in `zh-thesis` names `封面` / `前置`
  there if you have not declared `cover` / `front` in your own format file.
- A marker at the very start names the first section without adding a blank page.
- A section break already starts a new page: **do not add a `{{< pagebreak >}}` after it**, or you
  get one extra page (the pre-check warns).

### 9.5 Numbering equations by chapter and by appendix

- By chapter: in YAML write `crossref:` and, on the next line, indent `chapters: true` (the single-line form `crossref: chapters: true` is invalid YAML); an equation before the first level-1 heading is rejected by preflight. The chapter number comes from the enclosing
  level-1 heading, never from digits typed into the heading.
- Appendices: a level-1 heading such as `# Appendix A Data` is treated as an appendix chapter; `{c}`
  takes `A`, and numbering restarts at 1 inside it. Appendices do not consume chapter numbers.
- For a prefix such as `(App 2.1)`, add `Appendix Equation Number Format: (App {c}.{n})`; without it
  the body's format applies.

### 9.6 Double-ruled chapter headers

Write `Header Content: {style-title:Heading 1}` in the format file and the header follows each chapter
title. Two things must hold at once:

- every chapter in the manuscript uses `#` (level 1); `##` will not be found;
- `References-Title` (or `Abstract-Title`) must explicitly declare `join-toc join-header` (or
  `no-header` to keep it out of headers), otherwise references pages keep showing the previous
  chapter header; similarly, `{.unlisted}` `#` headings stay outside `Heading-1` and do not switch
  running headers unless separated by `{{< section >}}`.
