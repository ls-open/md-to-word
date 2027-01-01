# md-to-word Manual
Markdown → compliant Word (`.docx`). Content and layout are separate: Markdown is the source,
format decisions are declared in the format file, and text, styles and objects are generated
deterministically. Exports embed their export time, build identity, format hash and optional Git
summary, so files exported at different times may have different bytes.

`md-to-word --contract` prints this manual's path and the built-in preset paths.
`--contract --json` is the machine contract for generated inventories and fixed interface data.
This manual owns meaning and behavior. A contract violation stops at the reported line, and
diagnostics state the expected form where the rule defines one; rare reminders are not repeated here.

One export combines three input layers (the third is optional):

| Layer | File | Controls |
|:--|:--|:--|
| Content and inline spans | Manuscript `*.md` | Prose, headings, `%%` style lines, block markers, YAML and inline formatting |
| Styles and page setup | Format `*.txt`, else a preset | Page geometry, language, headers/footers, paragraph and table styles |
| Front-matter base | `--base-template base.docx` | Preserves existing cover and front matter; document-wide settings must match the format |

Put inline emphasis and sub/superscripts in Markdown, paragraph and page rules in the format file,
and an existing graphical cover in `--base-template`. Use pipe tables normally and strict HTML
table syntax only when cells must be merged. Per-word colour, multi-column layouts and floating
figures belong in Word or a template.

## 1. Entry points and status
CLI, MCP and the Python package share format resolution, pre-flight, the writer and diagnostics;
their validation entry points also share one full trial export.

| Entry point | Call | Scope |
|:--|:--|:--|
| CLI | `md-to-word …` | Export, validate, `info`, `inspect-base`, `--contract`, `init`, `--verbose` and `--pdf` |
| CLI extractor | `md-to-word-template …` | Reverse-engineer a format draft from a reference `.docx` |
| MCP | `compile_markdown`, `validate_manuscript`, `read_export_info`, `get_manual`, `get_contract` and supporting tools | Paths or raw text in, structured objects out; `tools/list` is the current schema |
| Python | `md_to_word.export()`, `validate()`, `read_export_info()` | In-process wrappers returning `ExportResult` or the embedded export record |

```bash
md-to-word manuscript.md -o out.docx                     # automatic preset for the manuscript language
md-to-word manuscript.md --preset en-apa-student -o out.docx
md-to-word manuscript.md -f format.txt -o out.docx
md-to-word manuscript.md --validate-only
md-to-word info paper.docx --json
md-to-word --contract
md-to-word --contract --json
md-to-word thesis.md --base-template base.docx --cover-sections 3 -o thesis.docx
```

- **Format source**: use exactly one of `-f` or `--preset` when supplied; otherwise use
  `format.txt` beside the manuscript, then the built-in preset (Simplified Chinese `zh-academic`,
  other languages `en-nature`). Traditional Chinese must explicitly use `zh-tw-academic` or a
  format file. `-f` and `--preset` together are a usage error; other `.txt` files beside the
  manuscript are not picked up. `format_source` records `file:…` or `preset:…`.
- **Output path**: explicit `-o` / `output_path` is replaced atomically. Without one, an existing
  same-name `.docx` is left untouched and the output becomes `.out.docx`, `.out-2.docx`, and so on.
  The parent directory must exist. An output path, and the PDF target created by `--pdf`, must not
  identify any input used by the build; such a collision is refused before writing. CLI, Python
  and MCP share this rule.
- **Path bases**: paths written inside a manuscript, including images and bibliography files, resolve
  against the manuscript directory. CLI argument paths and explicit `-o` resolve against the current
  working directory. An omitted output goes beside a manuscript. MCP raw Markdown has no manuscript
  directory and compiles from a temporary directory: use MCP `manuscript_path` for a file with
  relative resources. MCP `markdown` and `format` are inline text only, `format_path` is a file,
  and every MCP filesystem argument must be an absolute path because client and server working
  directories may differ.
- **Language settings**: during export and validation, `--lang` changes only the message language.
  The default preset follows the manuscript language. Default CSL, cross-reference prefixes and
  equation-number appearance follow `doc_lang` (format `Proofing language:` first, else the prose).
  `init --lang` is the exception: it selects the starter preset and sample language.
- **Encoding**: every text input (manuscript, format and bibliography) must be UTF-8, with or
  without BOM.

**Exit status**: the machine contract's `exit_codes` maps every process or structured-result
status to its meaning. A successful export proves the gates passed, not that the layout was checked
by eye. A skipped optional PDF still leaves a valid `.docx` and records `pdf_skip_reason`.

**`--json`** writes one JSON object to stdout and progress logs to stderr. Compile and validation
failures stay inside that object, including caught internal exceptions with diagnostic code
`cli.internal_error`; their tracebacks also go to stderr. Usage errors are stderr-only. The machine
contract's `cli_json_keys` lists the authoritative export/validate top-level keys. `messages`
carries progress and reminders, `warnings` only reminders, and each diagnostic has `severity`,
`code`, `file`, `line` and `message`. Branch on `code`, not prose. `info --json` has its own
envelope (`{ok, file, file_sha256, ...record}` or `{ok:false, error}`), and MCP schemas come from
`tools/list`.

**Python**:

```python
from md_to_word import export, validate, read_export_info

result = export("manuscript.md", "out.docx", preset="en-nature")
if not result.ok:
    raise SystemExit("\n".join(result.errors))
print(result.output_docx)   # result.messages carries progress and reminders

checked = validate("manuscript.md", preset="en-nature")   # same as --validate-only
info = read_export_info("out.docx")                        # embedded export record
```

## 2. Manuscript contract
A manuscript is ordinary Markdown plus three conventions: headings use `#`, paragraph styles use
`%%`, and numbered equations use `{#eq-}`. **Arbitrary Markdown does not become a finished
document**: a contract violation stops pre-flight at the line number rather than producing a file
whose formatting was never mapped. When an accepted alternative exists, the diagnostic names it.

### 2.1 Headings and levels
- Document title, subtitle, author and date are body style lines: `%% Title …`, `%% Subtitle …`,
  `%% Author …`, `%% Date …`. Their position is decided by where the line appears, so putting them
  in YAML is rejected.
- Body headings start with `#`; levels run consecutively through `######` and never skip.
- Append `{.unlisted}` or `{不入目录}` to a heading to keep its `#` hierarchy and equation chapter
  numbering while excluding it from the TOC. It does not switch a `{style-title:Heading 1}` header;
  to give its section a different header, use a named section role that declares `header:`.
- If headings carry Arabic numbers (`1.`, `2.1`, `2.1.1`), the numbering depth must equal the
  number of `#` characters.

### 2.2 The paragraph style line `%%`
To style a paragraph, start the line with `%% Style Name content`:

```markdown
%% Abstract-Title Abstract

%% Abstract This paper proposes a method …

%% Keywords Keywords: alpha; beta; gamma
```

- Symbol, style name and content share one line. **One line is one paragraph and a blank line ends
  it**; there is no closing fence.
- Style names come from the closed vocabulary in `--contract --json` `styles`; only entries with
  `manuscript: true` may follow `%%`. A wrong name is an error with a line number. Heading styles
  (`Heading-1` etc.) are set by `#`; `Bibliography` is generated from the bibliography file and
  inserted after `%% References-Title`.
- `%% Abstract-Title` and `%% References-Title` enter the TOC or drive a `{style-title:Heading 1}`
  header only when declared with `join-toc`/`no-toc` and `join-header`/`no-header`. `join-header`
  maps the paragraph to Word's `Heading 1` while preserving its declared look; `no-toc` and
  `join-header` cannot be combined.
- Use blank lines between block-level elements and surrounding prose; a `%% Table-Caption` may sit
  directly above the first table row.

### 2.3 Equations
There is one numbering syntax: `$$…$$ {#eq-label}`. The writer numbers equations in order of
appearance.

A bare `%` inside an equation is rejected because LaTeX would treat it as a comment and drop the
rest of the line; write a literal percent as `\%`. Inline `$…$` and display `$$…$$` share the
same escaping rules. Write variables and expressions in running text as inline math (`$x$`); a
backtick becomes monospace code text.

```markdown
$$Y_{ij} = \alpha_0 + \beta_1 X_{1,ij} + \varepsilon_{ij}$$ {#eq-model1}
```

- Refer with `@eq-model1`. The prefix is added by the engine: Chinese `式`, English `Equation `
  (trailing space). Write `see @eq-model1`, never `see Equation @eq-model1`. Override the literal
  prefix with `crossref.eq-prefix` in YAML; the value is not space-padded, so `"Eq. "` needs the
  trailing space explicitly.
- `[@eq-model1]` is citation syntax and is rejected; use `@eq-model1`.
- For per-chapter numbers (`(2-1)`), put `chapters: true` on an indented line under `crossref:` in
  YAML (a single-line `crossref: chapters: true` is invalid YAML). The chapter number is the
  ordinal of the level-1 heading containing the equation; an equation before the first level-1
  heading is rejected. Hand-typed numbers in headings are not read.
- **Number appearance** is one format-file line, `Equation Number Format: ({c}.{n})`: `{n}` is the
  ordinal (required), `{c}` the chapter number (optional). Without it English uses `(5.1)` / `(1)`
  and Chinese uses `（5-1）` / `（1）`. The equation label and `@eq-x` use the same format.
- Level-1 headings such as `# Appendix B Proof` or `# 附录2 …` restart equation ordinals at 1 and set
  `{c}` to the appendix identifier. Set `Appendix Equation Number Format: (App {c}.{n})` when the
  appendix needs a different prefix; appendices take no chapter number.
- An unlabeled `$$…$$` consumes no number. A label that is never referenced is allowed.
- Equations inherit the body style's `space-before` / `space-after`. Under fixed body line spacing
  (`line-spacing 20pt`), equation paragraphs use the same value as minimum spacing so tall
  equations expand instead of colliding; single/multiple spacing adds no direct formatting.
- Spacing commands `~`, `\,`, `\:`, `\;`, `\quad`, `\qquad` are preserved. Multi-line equations use
  `cases`, `matrix` or `split` (`aligned` is treated as `split`); unbalanced braces are rejected by
  pre-flight. `\tag{…}` is rejected; it would degrade into literal text.

### 2.4 Figures, tables and captions
| Element | Write it as | Style |
|:--|:--|:--|
| Table caption | Line above the table: `%% Table-Caption **Table 1** Comparison of methods` | `Table-Caption` |
| Table note | Line below the table: `%% Table-Note Note: …` | `Table-Note` |
| Image | `![](path/img.png){width=14cm}`; PDF figures are supported | `Figure` |
| Image caption | Line above or below the image: `%% Image-Caption Figure 1 System overview` | `Image-Caption` |

Captions and notes are separate `%%` paragraphs. Export keeps them with their object where possible;
page-spanning cases still need a Word check.

- The image line accepts alternative text and only `{width=…}`: absolute lengths (`cm`, `mm`, `in`,
  `pt`) or a percentage of the text block such as `{width=50%}`. Without `width`, the original
  physical size is used. If width or height exceeds the text block, export stops and reports the
  maximum allowed width; nothing is scaled automatically.
- An image may point at a PDF; page 1 is rendered at 300 dpi for the declared width, with a warning
  when more pages exist. Supported image formats come from the contract's `figure_formats`. Other
  formats are blocked; save them as PNG or use a PDF.
- Do not add `{#fig-xxx}` to an image line. Type figure numbers in captions and table numbers in
  table captions; only equations have automatic cross-references.
- Separator-row dash counts set automatic column widths when they differ (`|:--|:--|:------|` equal
  dashes mean automatic). Colons set alignment (`:--` left, `:--:` centre, `--:` right); no colon
  follows `Compact:`. Tables require leading and trailing pipes.

**Merged cells**: keep pipe tables normally. When a table needs spans or a multi-row header,
replace the whole table with strict HTML table syntax; it runs through the same export command and
captions and notes stay outside it. The contract's `tables.html` gives the accepted tags,
`rowspan`/`colspan` limits and a copyable example. `style`, `class`, `align`, `width`, colours, CSS
and scripts fail. Cells accept inline Markdown and `<br>`, not paragraphs, lists, images or nested
tables. `thead` holds `th` rows, `tbody` holds `td` rows; without `thead`, leading all-`th` rows
form the header. A multi-row header repeats with `repeat-header`. Appearance belongs to `Table:`,
`Table Header:` and `Compact:`; diagonal headers, shading, arbitrary widths and per-cell fonts
belong in Word or a template.

### 2.5 Block markers
Three shortcode types are recognised, in the four forms below: pagebreak, TOC, plain section and
named section. `toc` takes an optional depth. Each marker must occupy its own line and be followed
by a blank line before prose or a heading:

| Marker | Effect |
|:--|:--|
| `{{< pagebreak >}}` | Page break |
| `{{< toc >}}` / `{{< toc N >}}` | TOC field. Without N, depth is the highest declared `TOC-1`–`TOC-5` style; with N (1–5), every level through N must be declared. Levels 1–3 are always required |
| `{{< section >}}` | Plain section break using the format file's global settings |
| `{{< section body >}}` | Names the section below it; declared role settings override the global page numbering, header and footer |

- A section name must be declared in the format file (`Section: body`, then `body page-number:
  lowerRoman start 1`, `body header: none`, `body footer: {page}`). `zh-academic`, `zh-thesis`
  and `zh-tw-academic` declare `封面` / `前置` / `正文` / `附录`. An undeclared name stops export.
- Omitted role settings keep the global page-number format, header and footer and continue the
  current numbering. Write `none` to clear a role's header or footer explicitly.
- The marker names the section **below** it. At the top of the manuscript it names the first
  section and adds no blank page. Do not put `{{< pagebreak >}}` after a section marker; the break
  already starts a new page.
- A single-section document can use decimal numbering throughout and needs no section marker.
- The TOC is a Word field: Word recalculates it on open; press F9 if page numbers have not fully
  populated. `{{< toc >}}` inserts only the field; write `%% TOC-Heading Contents` before it for a
  visible heading.
- TOC entries come from outline levels. `#` headings qualify natively (opt one out with
  `{.unlisted}` or `{不入目录}`); non-heading title styles use `join-toc` / `no-toc`.

### 2.6 Lists, block quotes, code and inline formatting
- **Lists**: `- ` and `1. ` land in `Body-Text`; numbering and indentation use the engine's
  three-level definition. Two spaces indent the next level; a fourth level is rejected. Lists
  inside block quotes work.
- **Block quotes**: write `> `; the format file must declare `Block-Text:` (presets do).
- **Code blocks**: a fenced block uses `SourceCode` with a monospace font, zero indent, single
  spacing and left alignment from the base template; add `SourceCode:` only to change size or
  colour. Inline code uses `VerbatimChar`, which is changed in Word rather than `format.txt`.
- **Footnotes**: write `[^1]` and `[^1]: the note text`. No format declaration is required; default
  styling follows the body at one size smaller with a superscript number, single spacing and zero
  paragraph spacing. Inline formatting, links and citations work inside notes; equations are rejected.
- **Paragraphs and line breaks**: one line is one paragraph; consecutive plain lines are never
  joined. For a break within a paragraph, end a line with a backslash or two spaces; later lines
  omit `%%` and continue the same paragraph:

  ```markdown
  %% 作者 北京大学计算机学院\
  北京市海淀区颐和园路 5 号\
  100871
  ```

- **Inline formatting**: `**bold**`, `*italic*`, `~~strikethrough~~`, `[underline]{.underline}`,
  `H~2~O` and `x^2^` need no format declaration. Links are `[text](url)`; a title in the link is
  rejected.
- Fonts may be any font installed where Word opens the document.

### 2.7 Manuscript header: YAML carries configuration only
YAML has no position: anything whose page or paragraph position is chosen by the author goes in a
body style line. Unknown YAML keys are errors; frontmatter starts and ends with `---` (both `---`
and `...` end it).

| Element | Where it goes |
|:--|:--|
| Bibliography, CSL style | YAML `bibliography:` / `csl:` |
| Cross-reference prefixes, chapter numbering | YAML `crossref:` (`eq-prefix`, `chapters`; no figure/table cross-references) |
| Hyperlinked in-text citations | YAML `link-citations:`, on by default; `false` leaves the bibliography bookmark |
| Title, subtitle, author, date, abstract, keywords, references title | Body style lines |

```markdown
---
bibliography: references.bib
csl: apa.csl
---

%% Title My Document Title

%% Author Jane Doe

%% Abstract The abstract text …
```

`title`, `subtitle`, `author`, `date`, `abstract`, `keywords` and `reference-section-title` in YAML
are rejected with the exact body line to use instead.

## 3. The format file
The format file (`format.txt` throughout; any name works with `-f`) is a closed language with one
style per line:

- The first line is `# schema: 1`. A missing, late or different version is rejected without migration.
- Every style line is a complete property set: font, size, bold/not-bold, italic/not-italic,
  alignment, line spacing, `space-before`, `space-after` and indentation. Write zero values explicitly.
- Five base styles are always required. Tables, figures, abstract/keywords, references, TOC, block
  quotes and footnotes require their own complete sets when used.
- Copy a built-in preset (paths from `--contract`) and change only what the request specifies.

A whole line starting with `#` is a comment; in-line `#` is valid only in colour (`color#1F4E79`).
`Body-Text: Times New Roman 12pt #bold` is rejected.

### 3.1 Vocabulary (one canonical spelling per property per language)
A style line has the form `<style name>: <property 1> <property 2> …` (`:` or full-width `：`).
Keywords accept English or Simplified Chinese only; Traditional Chinese key names are not accepted
in `format.txt` (manuscripts can use Traditional Chinese freely). Any word outside this table is an
error with its line number—never silently dropped or misread.

| Property | Canonical spelling | Example | Notes / rejected forms |
|:--|:--|:--|:--|
| Font | `<CJK font>/<Latin font>` or one font | `SimSun/Times New Roman` | — |
| Font size | `<number>pt` or Chinese size name | `12pt`, `小四`, `三号` | `12`, `12lb`, `12磅` |
| Bold / italic | `bold`/`not-bold`, `italic`/`not-italic` | `bold` | `notbold`, `bold=true`, `notitalic`, `oblique` |
| Alignment | `center` / `left` / `right` / `justify` | `left` | `centre`, `middle`, `justified`, `both` |
| Colour | `color#<six hex digits>` | `color#1F4E79` | colour names; inline `{color=…}` has no effect |
| Line spacing | `line-spacing <number>` (multiple), `line-spacing <number>pt` (fixed), `min-line-spacing <number>pt` | `line-spacing 1.5`, `line-spacing 20pt`, `min-line-spacing 25pt` | `line-spacing 1.5x`, `line-spacing single`; bare `20` is 20×; `fixed-line-spacing`, `line-spacing-min` |
| Space before/after | `space-before <number>pt` `space-after <number>pt` | `space-before 0pt space-after 6pt` | — |
| Indent | `indent <number>chars` (Chinese) or `<number>in` (English), or `hanging-indent <number>in` | `indent 2chars`, `indent 0`, `hanging-indent 0.5in` | `indent 1cm`; first-line and hanging indent on one line |
| Left indent | `left-indent <number>chars` | `left-indent 2chars` | `indent-left 2chars`, `left-indent 2cm` |
| Dot-leader tab | `dot-leader-tab` | Add to a hand-typed TOC line | A position number; on `TOC-1/2/3` it has no effect |
| Pagination | `keep-with-next`, `page-break-before`, `keep-lines`, `widow-control` / `no-widow-control` | `Heading-1: … keep-with-next page-break-before` | — |
| TOC inclusion | `join-toc` / `no-toc` | `References-Title: … join-toc`, `Abstract-Title: … no-toc` | Required on `Abstract-Title` / `References-Title` whenever TOC styles are declared; invalid on body styles or `Heading-1–6` |
| Header inclusion | `join-header` / `no-header` | `References-Title: … join-header`, `Abstract-Title: … no-header` | Required when headers use `{style-title:Heading ...}`; cannot combine with `no-toc`; invalid on body styles or `Heading-1–6` |
| Repeat header | `repeat-header` | `Table Header: … repeat-header` | Only on `Table Header:` |
| Border | `no-border` or `border-bottom-<single\|double\|even-double\|thick-thin\|triple> [border-width <N>pt]` | `Header: … border-bottom-double border-width 1.5pt` | `border-bottom-none`; `border-width` without a border |
| Character spacing | `char-spacing <N>pt` | `char-spacing 0.5pt`, `char-spacing -0.2pt` | `letter-spacing 0.5pt` |
| Paper | `Paper: <A4\|Letter>` (default A4) | `Paper: A4` | `Paper: B5` |
| Margins | `Margins: top <N>cm bottom <N>cm left <N>cm right <N>cm` | `Margins: top 2.54cm bottom 2.54cm left 2.54cm right 2.54cm` | — |
| Gutter | `Gutter: <N>cm` | `Gutter: 1cm` | Subtracted from text width; inside edge when `Mirror Margins: on` |
| Mirror margins | `Mirror Margins: <on\|off>` | `Mirror Margins: on` | `left`/`right` become inside/outside |
| Header/footer distance | `Header Distance: <N>cm` / `Footer Distance: <N>cm` | `Header Distance: 1.40cm` | — |
| Document grid | `Document Grid: <N> lines` | `Document Grid: 22 lines` | Ceiling is text-block height ÷ body line height (12pt at 1.3 = 34 lines); no characters-per-line switch |
| Latin font | `Font: <typeface>` | `Font: Times New Roman` | — |
| Proofing language | `Proofing Language: <language code>` | `Proofing Language: zh-CN`, `en-US`, `zh-TW` | `Proofing Language: English`; also sets default CSL, cross-reference prefix and equation-number language |
| Punctuation compression | `Punctuation Compression: <compress\|none\|kana>` | `Punctuation Compression: none` | Defaults: `zh-CN` compress; `zh-TW`/`zh-HK`/`zh-MO`/`en-*` none; `ja-*` kana |
| Table | `Table: <center\|left\|right> <three-line\|grid\|top-bottom\|none> [border-top/bottom/header <N>pt] [border-inside <N>pt] [valign center\|top\|bottom] [cell-margin <N>cm] [space-after <N>pt] [no-row-split]` | `Table: center three-line border-top 1pt border-bottom 1pt border-header 0.25pt valign center` | Borders invalid for incompatible line types; `cell-margin` is cm and all four sides; `space-after` follows table notes |
| Paragraphs in tables | `Compact: <paragraph properties>` | `Compact: Times New Roman 10pt center …` | Font, size and alignment of table text come only from this line |
| Table header | `Table Header: <paragraph properties> [repeat-header]` | `Table Header: Times New Roman 10pt bold not-italic center line-spacing 1.0 space-before 0pt space-after 0pt indent 0 repeat-header` | — |
| Header/footer styles | `Header: <paragraph properties>` / `Footer: …` | `Header: Times New Roman 9pt center line-spacing 1.0 space-before 0pt space-after 0pt indent 0` | Text placed before the font can be read as a font name |
| Header/footer content | `Header Content:` / `Footer Content:` plus `Even`/`First` variants | `Header Content: {style-title:Heading 1}` | Only Word style names in `{style-title:…}`; style line is required with a content line |
| Page-number format | `Page Number: <decimal\|roman\|lowerRoman\|lowerLetter\|upperLetter> [start <N>]` | `Page Number: decimal start 1` | `Page Number: 1,2,3`; must appear through `{page}` in header/footer content |
| Equation number position | `Equation Number: <right\|inline>` | `Equation Number: inline` | Default `right` |
| Equation number format | `Equation Number Format: <template>`, `{n}` required, `{c}` optional | `Equation Number Format: ({c}.{n})` | `{c}` without `crossref.chapters` is rejected |
| Appendix equation format | `Appendix Equation Number Format: <template>` | `Appendix Equation Number Format: (App {c}.{n})` | Falls back to `Equation Number Format` |
| Footnote | `Footnote: <paragraph properties>` | `Footnote: Times New Roman 9pt not-bold not-italic left line-spacing 1.0 space-before 0pt space-after 0pt indent 0` | Partial property lists are rejected |

The text block must have positive width and height; margins cannot exceed the paper. Each setting
may appear only once—Chinese and English key names refer to the same setting. Chinese spellings
can be mixed into the same line: `加粗`/`不加粗`, `倾斜`/`不倾斜`, `居中`/`左对齐`/`右对齐`/`两端对齐`,
`行距1.5倍`, `行距20磅`, `段前0磅`, `段后6磅`, `首行缩进2字符`, `悬挂缩进0.5英寸`, `左缩进2字符`,
`颜色#1F4E79`, `无边框`, `下边框双线`, `边框粗1.5磅`, `字距0.5磅`, `与下段同页`, `段前分页`,
`段中不分页`, `孤行控制`, `取消孤行控制`, `加入目录`, `不入目录`, `加入页眉`, `不入页眉`, `跨页重复`,
`点线制表位`. Configuration keys also have Simplified Chinese forms: `纸张：`, `页边距：`,
`对称页边距：`, `西文字体：`, `校对语言：`, `标点压缩：`, `页眉距边界：`, `页脚距边界：`, `装订线：`,
`文档网格：`, `页码：`, `表格：`, `表头：`, `页眉：`, `页脚：`, `页眉内容：`, `页脚内容：`, `公式编号：`,
`公式编号格式：`, `附录公式编号格式：`, `脚注：`.

**Fields in headers and footers** (closed set): `{page}`, `{total-pages}` and
`{style-title:<Word style name>}` (for example `{style-title:Heading 1}` for the current chapter
title). Field values are computed by Word on open or print preview.

### 3.2 Cross-property rules
- `Figure` holds the image and `Image-Caption` its caption; a non-centred `Figure:` places it left
  or right. `Compact` governs table paragraphs only, while list items use `Body-Text`.
- A border without a width uses Word's default; 1/4 pt is the thinnest single line.
- With odd/even or first-page headers enabled, unwritten slots are empty rather than inherited.

### 3.3 Obtaining a format file
- `md-to-word init` writes a complete preset as `format.txt` and an exportable `hello.md`.
- `md-to-word-template reference.docx -o format.txt` drafts a format from a reference `.docx`;
  read its to-confirm list and compare it with the original. The result is a reviewable draft,
  not automatically exportable: add any missing required styles or rows before using it with
  `-f`.
- Written or verbal requirements become explicit properties for the same complete set.
- With no requirements, use a built-in preset, inspect a standard export, then adjust from feedback.

`--contract --json` returns every preset ID, path, SHA-256 and default language. Without `--preset`,
Simplified Chinese defaults to `zh-academic`, other manuscripts to `en-nature`; Traditional Chinese
must explicitly use `zh-tw-academic` or a format file. `--lang` never selects the preset.

### 3.4 Style names
`--contract --json` returns the closed `styles` list (`style`, `zh`, `en`, `manuscript`). Names
outside it are errors; `Table` and `Table Header` are configuration rows, not paragraph styles.

- **Always required**: `Title`, `Heading-1`, `Body-Text`, `First-Paragraph`, `Normal`.
- **Required when used**: deeper headings; tables (`Table`, `Table Header`, `Compact`); figures
  (`Figure`, `Image-Caption`); TOC (`TOC-Heading`, `TOC-1/2/3`, optional consecutive 4 and 5);
  abstract (`Abstract-Title`, `Abstract`); references (`References-Title`, `Bibliography`); quotes
  (`Block-Text`); and the matching header/footer style for any content line.
- **Scopes**: the document start, every heading and every section marker open a scope. Its first
  ordinary unstyled paragraph uses `First-Paragraph`, later ones `Body-Text`. Captions, notes,
  figures, tables, equations, lists, code, quotes, page breaks and TOC do not count or open a scope;
  `%% First-Paragraph …` forces it.
- Declared `Abstract-Title` / `References-Title` require `join-toc` or `no-toc` when TOC styles are
  declared, and `join-header` or `no-header` when headers use `{style-title:Heading ...}`.

### 3.5 Deriving unspecified rules
1. Copy explicit user or journal requirements.
2. Otherwise use the authoritative disciplinary standard (for example APA 7, IEEE or GB/T 7714).
3. Otherwise derive from body: data, notes, code and footnotes one size smaller with single spacing
   and zero paragraph spacing; captions 1 pt smaller or same-size bold; headings 2–3 pt larger and
   the title 4–6 pt larger. Built-in presets are the defaults.

## 4. References (`.bib` / CSL-JSON)
The engine generates the bibliography; the author supplies a library and citation keys.

- With no citations, omit `bibliography:` and `csl:` and do not write `[@key]`.
- With citations, set `bibliography: refs.json` (recommended) or `refs.bib`. Never write the list or
  `%% Bibliography`; the engine inserts it after `%% References-Title`.
- **CSL-JSON** is preferred. The top level is an array or `{"items": [...]}`; each item needs `id`.
  Use `family`/`given` for personal names and `literal` for organisations or unambiguous names.
  Content, not extension, decides the format. Malformed JSON reports the file name; CSL-JSON has no
  `crossref` inheritance. Zotero exports CSL-JSON directly; Crossref metadata can be requested
  through its API. Other reference managers can export `.bib` or convert their output first.
- **`.bib`** ignores unknown fields and accepts common exported variants, but an unclosed entry or
  structurally malformed field is rejected with its key and line. Validate hand-written `.bib`
  metadata with a BibTeX tool first; the compiler checks structure, not bibliographic accuracy.
- Hand-written reference lists are unsupported; convert them to CSL-JSON or BibTeX first.
- `csl:` takes an exact file name from the styles bundled with the package. `--contract --json`
  returns their generated `csl_styles` list. Without `csl:`, Simplified Chinese uses GB/T
  7714-2015 numeric; Traditional Chinese and other languages use APA 7th. Numeric styles insert a
  tab after `[n]`, aligning continuation lines to the `Bibliography` hanging indent.

| Citation syntax | Result |
|:--|:--|
| `[@key]`, `[@a; @b]`, `[@a, p. 33]`, `[see @a]` | Parenthetical citation |
| `[-@a]`, `[@a; -@b]`, `[see -@a]` | Year-only citation |
| `@key`, `@a [p. 33]` | Narrative citation |
| `user@example.com` | Verbatim; `@` after an ASCII letter or digit is not a citation |

Unknown keys and citations without `bibliography:` stop pre-flight with a line number.

## 5. Export and gates
### 5.1 One command and the export record
An export resolves the format and base template, runs pre-flight, writes a staged OOXML copy,
checks content integrity and audits it against the format file, then publishes atomically. Its
validation entry point runs pre-flight and the same writer once in a temporary directory.

- `--validate-only` runs format resolution, pre-flight and a full trial export in a temporary
  directory. It writes no target `.docx`, rejects `-o` and `--pdf`, and supports `--json`.
- Output is swapped in atomically only after every gate passes. A failed export leaves no partial
  file and does not alter an existing target.
- Each normal export writes `customXml/mdw_meta.xml` with an allowlist: version, export time,
  `build_id`, format hash, `doc_lang`, optional Git commit and `inputs_captured`. Paths, branches,
  tags, remotes, authors and commit messages are never written. `--blind-review` omits the Git
  block. A public commit can be looked up, so use it when repository linkage must not travel.
- `build_id` is stable for the same input content; export time and ZIP bytes are excluded.
  `inputs_captured` is true only when the recorded commit contains every user-provided build
  input; bundled presets and default styles are fixed by the tool version and their hashes.
- Git is optional and affects provenance only. When requested or agreed, commit manuscript,
  format, figures, bibliography and custom base first, then export outside the tracked inputs:
  `git add paper.md format.txt figures references.bib && git commit -m "round 23"`;
  `md-to-word paper.md -o dist/paper-r23.docx --json`; `md-to-word info dist/paper-r23.docx --json`.
- Post-flight compares every digit string, Chinese character and Latin-script word by occurrence.
  It catches losses rather than additions and ignores generated TOC, caption numbers and
  bibliography. It does not verify order, position, layout, bibliography syntax, headers or footers.

**Existing `.docx` files**: styles alone → run `md-to-word-template template.docx -o format.txt`,
review the draft, fill any missing required styles or rows, then export with `-f`; keep the cover
too → pass the original with
`--base-template` and one of `--keep-until` / `--cover-sections`.

The extractor reads effective values after `basedOn` and `docDefaults`: paper, margins, gutter,
mirror margins, punctuation compression, header/footer distance, page numbers, document grid,
proofing language, header/footer content and fields, tables, and each style's font, size, spacing,
indent and alignment. It cannot read direct paragraph formatting or unstyled tables. It reports but
cannot express non-bottom borders, shading and header/footer pictures. Headers/footers are resolved
by reference, with a note when sections differ. This tool's own exported products are refused.

### 5.2 Pre-flight levels
- **Blocking** findings stop export: they identify an error that would otherwise be silent or a
  declaration that would never take effect.
- **Reminders** describe visible non-compliance. They do not block export; equal kinds are merged
  into one line with up to eight line numbers in `messages`.

Diagnostics follow `--lang` (`auto` follows the manuscript); within this version, branch on
`code`, not wording or bracketed category tags.

### 5.3 Check with your own eyes
A successful exit only means the gates passed. Table row heights and widths, equation and caption
placement, headers and footers require Microsoft Word. On macOS with local Microsoft Word, use
`--pdf` when there are dynamic fields (TOC, `{style-title}` headers, section page numbers) or wide
tables. If rendering is unavailable or fails, status 3 keeps the `.docx` valid but produces no PDF;
read `pdf_skip_reason`, and do not treat the missing PDF as visual verification. Inspect the first
page, widest table, equation-heavy
page and references:

```bash
md-to-word manuscript.md -o out.docx --pdf
```

## 6. Capability limits
**Fonts and the reading environment**: a `.docx` records font names, not fonts. Presets assume
fonts found on Chinese Windows + Word (SimSun/SimHei/FangSong/KaiTi, Times New Roman; PMingLiU and
Microsoft JhengHei for zh-TW; FangZheng XiaoBiaoSong is not a system font and must be installed
for GB/T 9704 titles). Missing fonts are substituted by Word and can shift pagination. **Microsoft
Word is the acceptance target**: WPS opens `.docx` but may not expand the TOC and can show
`Error! The style is not specified.` in a chapter header; check there if the recipient uses WPS.

**Not supported by this tool**:

| Requirement | What happens |
|:--|:--|
| Inline per-word text colour | No `{color=…}` syntax; text stays verbatim. Use Word or a dedicated paragraph style |
| Diagonal headers, cell shading, HTML/CSS styling | Merged cells use strict HTML table syntax; attributes outside it fail. Add visual splits and shading in Word |
| Multi-column layouts, floating wrapped figures | Single-column layout and standalone centred figures only; `Mirror Margins: on` and `Gutter` are supported |
| Splitting over-long equations | Not split; Word wraps at an operator—split into several equations if needed |
| Live citation/bibliography updates | Written as text at export time, not Word fields; re-export after edits. Use Zotero if live updating in Word is required |
| Right-to-left scripts | Laid out left-to-right; nothing is lost, but alignment/punctuation direction needs Word |

**Limits of Word / format**:

| What you see | Constraint |
|:--|:--|
| Inline maths with sums/integrals/roots makes a line taller | Line spacing is a paragraph property; Word will not shrink a single inline formula (often about 1.5×) |

**Design parameters**:

| Parameter | Default | How to change |
|:--|:--|:--|
| Table cell padding | 0.19 cm left/right, 0 top/bottom (Normal Table) | Declare `cell-margin <N>cm` for all four sides; narrow columns shrink |
| Table column widths | Proportional to separator dashes | Reduce columns or add padding (pre-flight warns about narrow columns) |
| List depth | Three levels; fourth and beyond block export | Split into a new three-level list or demote to paragraphs |
| Image wider/taller than text block | Export blocked; max width reported | Reduce `width` as reported, or change margins/gutter/paper |

**Known CSL differences (not hard boundaries)**:

| What you will see | What to do |
|:--|:--|
| Simplified Chinese author-date bibliographies sort by Hanyu Pinyin; Traditional Chinese by code point | Adjust in Word if stroke order is required, or use a numeric style |
| `left-margin` / `right-inline` drive the numeric number column; other layouts flow inline | Adjust in Word or edit the style |

A narrative citation takes a single `@key` (optionally with a locator, `@a [p. 33]`) and puts the
author outside the selected style's brackets (`(Smith, 2020)` → `Smith (2020)`); `[@a; @b]`
remains parenthetical. Numeric styles, citations with nothing after the author (MLA without a
locator), and layouts that do not put the author first stay parenthetical.

**Per-entry language**: Chinese entries print 等 and Western entries et al. in one bibliography.
Language comes from `language` / `langid` (CSL-JSON `language`); when absent it is inferred from
the title, then names (Han = Chinese, kana = Japanese, Cyrillic = Russian, Latin = English).
Chinese journals often give English titles—add `language = {chinese}` to avoid Western treatment.
The same language selects terms (Chinese 佚名, 卷/期/页, 《》; Western Anon, vol./no./pp., “ ”);
fixed punctuation in a style does not depend on it.

**Determinism**: the same source and declarations produce the same text, styles, equations,
citations and object relationships. Normal exports embed export time and Git state, so byte identity
across time is not promised. ZIP permissions, entry order and platform marker remain pinned.

## 7. Built-in CSL
`csl:` accepts an exact file name from the bundled styles; `--contract --json` returns the
complete `csl_styles` list. The collection covers common general, medical, publisher
and Chinese-standard styles. Simplified Chinese defaults to GB/T 7714-2015 numeric; Traditional
Chinese and other languages default to APA 7th. To request another frequently used style, open an
issue with the journal or publisher name; new styles enter the bundled set after validation.

The citation engine implements three CSL disambiguation methods: initials for same-surname first
authors, additional names for shared first authors, and year suffixes (`2020a` / `2020b`). Only
what the selected style declares is applied; numeric styles are untouched.

## 8. Wrong output with no error
Diagnostics already carry line, original word and expected form. These raise no error and only
make the output wrong:

| Symptom | Cause and fix |
|:--|:--|
| The font looks right but is wrong in Word | Reference template theme attributes override the explicit font; the generator strips `asciiTheme` / `eastAsiaTheme` / `themeColor` / `themeFill` |
| Inline equations make a line taller or clipped | Inline math follows paragraph line spacing; under fixed spacing (`line-spacing 20pt`) overflow is clipped, so use `min-line-spacing` or a larger value |
| Appendix equations numbered (1-1) | The appendix heading was written as level-2 (`## Appendix A`); write a level-1 (`#`) heading |
| Front matter needs page numbers but no header | Declare only `front header: none`; keep `front footer: {page}`, do not write `front footer: none` |

## 9. Theses
### 9.1 What a thesis has that a journal paper does not
Start from `zh-thesis` and adjust to the school's rules. The rest of this section covers the
structures that differ from a journal paper.

### 9.2 Cover and front matter
A cover is usually a set: Chinese and English covers, originality statement and authorisation.
`format.txt` cannot express absolute positioning, text boxes or fixed-grid alignment. Keep the
school `.docx` with `--base-template`; build a text-only cover with `{{< section cover >}}`, body
style lines and simple pictures followed by `{{< section front >}}`; or merge the cover in Word
after export. Do not paste an existing cover into the output: same-named styles are redefined and
the body follows.

### 9.3 Pour the body into an existing cover template (`--base-template`)
Run `md-to-word inspect-base base.docx --json` before choosing a cut point; it reports the
section count, the first text in each section, document-wide settings and blocking problems.

```bash
md-to-word manuscript.md -f format.txt --base-template base.docx --keep-until "author signature" -o out.docx
```

- `--keep-until <text>` keeps through the paragraph containing that text inclusive, inserts a
  section break and drops the rest. `--cover-sections N` keeps whole leading sections. Missing,
  ambiguous or after-contents cuts are refused. The cut point must be a body paragraph, not text
  inside a table. The contents page is never kept; cut before it and write `{{< toc >}}` in the
  manuscript.
- The base supplies front-matter sections, theme, default font/size and undeclared styles. The
  format file supplies body paper, margins, gutter, page numbering, mirroring, punctuation
  compression, proofing language and declared styles.
- `Mirror Margins`, `Punctuation Compression`, odd/even headers and compatibility mode must match
  the base or export is refused. Convert the base in Word (File > Info > Convert) for a
  compatibility mismatch, then re-check the cut point.
- Front matter is preserved node-for-node, but body pagination can differ from standalone export;
  front-matter pages are verified on a Word machine and the body still needs a Word check.
- No output is produced unless verification passes. Structural checks run everywhere; layout checks
  require Word. Comments or tracked changes in the base skip layout verification; check the cut
  point, fields and macro buttons manually.
- `--blind-review` removes comments and their content, custom properties, the thumbnail and
  identifying document properties, neutralises revision authors and omits Git data. It does not
  anonymise body, cover or header names. It applies only at export time and cannot rewrite an
  existing `.docx`; re-export from Markdown, optionally using the old file as `--base-template`.

### 9.4 Sections and page numbers
Declare roles in `format.txt`:

```
# schema: 1
Section: cover
cover footer: none
Section: front
front page-number: lowerRoman start 1
front header: none
front footer: {page}
Section: body
body page-number: decimal start 1
```

Mark them in the manuscript:

```markdown
{{< section cover >}}

%% Title Thesis title

{{< section front >}}

%% TOC-Heading Contents
{{< toc >}}

{{< section body >}}

# 1 Introduction
```

`zh-academic`, `zh-thesis` and `zh-tw-academic` declare `封面` / `前置` / `正文` / `附录`; use those
with built-in presets or declare `cover` / `front` / `body` yourself. A leading marker only names
the first section and adds no blank page. A section break already starts a new page, so do not
follow it with `{{< pagebreak >}}`.

### 9.5 Numbering equations by chapter and by appendix
Set `crossref.chapters: true` on nested YAML lines. Use
`Equation Number Format: ({c}-{n})` for body equations and
`Appendix Equation Number Format: (App {c}.{n})` for appendices.

### 9.6 Double-ruled chapter headers
Write `Header Content: {style-title:Heading 1}` in the format file. Every chapter must use `#`
(`##` does not supply the title); `References-Title` and any declared `Abstract-Title` must use
`join-toc join-header` or explicitly `no-header`; `{.unlisted}` headings do not switch the running
header—give their section a different header with a named section role that declares `header:`.
