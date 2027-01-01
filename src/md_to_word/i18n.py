"""md_to_word.i18n — 面向用户的全部消息双语，唯一真相源。

覆盖「人直接看到」的每一层：命令行帮助、流水线进度与结论、导出后的核对提醒，
以及**导前预检门禁**的逐条说明（`gate.*`）。门禁细节不只是转述给用户的旁注——
英文作者被拦下时读到的必须是英文，举的样式名也得是 `Abstract` 而不是「摘要」。

两条记账规则：

- `t(key, lang, **kw)` 只在给了 `kw` 时才 `.format()`。所以带占位符的消息里，
  字面量花括号要写成 `{{`/`}}`；不带占位符的消息按原样写（`{{< pagebreak >}}`
  这种语法字面量本来就双花括号）。
- 词表里不写中文提示语，只写「这条讲什么」的 key；写法一律 `t(key, lang, ...)`。

语种判定复用 `config.looks_chinese`：数正文汉字占比，跳过 `%%` 样式行。所以同一份
英文稿不会因为 `%% 表格题注` 这类词表写法被认成中文稿。
"""

from __future__ import annotations

import re

from md_to_word.config import looks_chinese

# 任意文种的字母（不含数字、下划线）。只用来判断「有没有可判定的文字」。
_LETTER_RE = re.compile(r"[^\W\d_]", re.UNICODE)

SUPPORTED = ("zh", "en")

_MESSAGES: dict[str, tuple[str, str]] = {
    # ── 命令行 ──────────────────────────────────────────────────────
    "cli.description": (
        "把 Markdown 编译成符合声明格式的 Word（.docx）",
        "Compile Markdown into Word (.docx) that matches a declared format",
    ),
    "cli.epilog": (
        "退出码: 0=成功 / 1=稿件或门禁问题 / 2=参数用法错误 / 3=docx 已生成但 PDF 未渲染\n"
        "快速起步：`md-to-word init` 生成一份格式声明与样例稿件；\n"
        "表格：普通表用 Markdown 管道表；需要合并单元格时，整表改用严格 HTML 表格语法，"
        "运行 `md-to-word --contract` 可看示例；\n"
        "查看导出 Word 的构建信息：`md-to-word info 稿件.docx`；\n"
        "流程、词表与边界：`md-to-word --contract` 给出手册路径。",
        "Exit codes: 0=ok / 1=manuscript or gate failure / 2=usage error / 3=docx written, PDF skipped\n"
        "To start quickly: `md-to-word init` writes a format file and a sample manuscript;\n"
        "Tables: use Markdown pipes normally; for merged cells replace the whole table with strict "
        "HTML table syntax (`md-to-word --contract` prints an example);\n"
        "Inspect an exported DOCX: `md-to-word info paper.docx`;\n"
        "workflow, vocabulary and limits: `md-to-word --contract` prints the manual path.",
    ),
    "cli.help": ("显示本帮助后退出", "show this help message and exit"),
    "cli.version": ("显示版本号后退出", "show program's version number and exit"),
    "cli.input": ("输入的 Markdown 稿件 (.md)", "Input Markdown manuscript (.md)"),
    "cli.output": ("输出的 Word 文档路径 (.docx)", "Output .docx path"),
    "cli.format": (
        "格式文件 (.txt)；未传时只认同目录的 format.txt，没有则用内置预设",
        "Format file (.txt); without it, only a format.txt beside the manuscript is used, else a preset",
    ),
    "cli.preset": (
        "内置格式预设：zh-academic / zh-thesis / zh-tw-academic / zh-report / zh-gb9704 / en-nature / en-apa-student",
        "Built-in preset: zh-academic / zh-thesis / zh-tw-academic / zh-report / zh-gb9704 / en-nature / en-apa-student",
    ),
    "cli.lang": ("消息语言：auto=按稿件语种 / zh / en", "Message language: auto / zh / en"),
    "cli.validate_only": (
        "预检 + 临时目录里试导出一次，不写目标 .docx（可配 --json 给程序读）",
        "Pre-flight plus one trial export in a temporary directory; the target .docx is not written (pair with --json for programs)",
    ),
    "cli.validate_only_conflict": (
        "--validate-only 不写出文件，也不渲染 PDF；请去掉 -o/--output 与 --pdf",
        "--validate-only writes no output and renders no PDF; remove -o/--output and --pdf",
    ),
    "cli.blind_review": (
        "清理文档属性（作者/单位/自定义属性/缩略图，批注含内容一并删除），用于盲审提交；正文中的姓名仍需自行替换",
        "Strip identifying document properties (author, company, custom properties, thumbnail; comments including their content) for blind review; names in the text are not anonymised",
    ),
    "cli.pdf": ("导出后再渲染一份 PDF 供核对（macOS + 本机 Word）", "Also render a PDF for review (macOS + local Word)"),
    "cli.brief": (
        "md-to-word {version} — 把 Markdown 编译成符合声明格式的 Word（.docx）\n\n"
        "  md-to-word init                            生成一份格式声明与可直接导出的样例稿件\n"
        "  md-to-word 稿件.md -o 稿件.docx             按稿件语种选内置预设导出\n"
        "  md-to-word info 稿件.docx                   读取成品中的导出时间、格式与 Git 信息\n"
        "  md-to-word 稿件.md -o 稿件.docx --json      结果写成一行 JSON\n\n"
        "流程、门禁与全部写法：md-to-word --contract 给出手册路径\n"
        "全部选项：md-to-word --help",
        "md-to-word {version} — compile Markdown into Word (.docx) that matches a declared format\n\n"
        "  md-to-word init                            write a format file and a sample manuscript\n"
        "  md-to-word paper.md -o paper.docx          export with the preset for the manuscript's language\n"
        "  md-to-word info paper.docx                 read export time, format and Git information\n"
        "  md-to-word paper.md -o paper.docx --json   result as one JSON object\n\n"
        "Workflow, gates and full vocabulary: md-to-word --contract\n"
        "All options: md-to-word --help",
    ),
    "cli.verbose": (
        "输出逐样式明细（排查格式没生效时用）",
        "Log every style as it is applied (for diagnosing formats that did not take effect)",
    ),
    "cli.contract": (
        "打印稿件契约速查、手册与预设的路径后退出（--lang en 得英文版；--json 得机器可读版本）",
        "Print the manuscript contract, manual and preset paths, then exit (--lang en for English; --json for a machine-readable object)",
    ),
    "init.description": (
        "在当前目录生成一份格式声明与一份能直接导出的样例稿件",
        "Write a format file and a sample manuscript into a directory, ready to export",
    ),
    "init.directory": ("目标目录（默认当前目录）", "Target directory (default: current)"),
    "init.preset": (
        "内置格式预设：zh-academic / zh-thesis / zh-tw-academic / zh-report / zh-gb9704 / en-nature / en-apa-student（默认按语种）",
        "Built-in preset: zh-academic / zh-thesis / zh-tw-academic / zh-report / zh-gb9704 / en-nature / en-apa-student (default: by language)",
    ),
    "init.force": ("覆盖已存在的同名文件", "Overwrite existing files"),
    "init.done": (
        "已生成：\n  {directory}/format.txt（{preset} 预设，整份都可以改）\n"
        "  {directory}/hello.md（能直接导出）\n\n下一步：{command}\n"
        "流程与全部写法：md-to-word --contract 给出手册路径",
        "Created:\n  {directory}/format.txt (the {preset} preset — edit it in place)\n"
        "  {directory}/hello.md (exports as-is)\n\nNext: {command}\n"
        "Workflow and full vocabulary: md-to-word --contract prints the manual path",
    ),
    "init.preset_missing": (
        "未找到预设: {name}\n  内置预设是 zh-academic、zh-thesis、zh-tw-academic、zh-report、zh-gb9704、en-nature 与 en-apa-student。",
        "Preset not found: {name}\n  Built-in presets are zh-academic, zh-thesis, zh-tw-academic, zh-report, zh-gb9704, en-nature, and en-apa-student.",
    ),
    "init.exists": (
        "未覆盖已存在的文件：{paths}（要覆盖加 --force）",
        "Not overwriting existing files: {paths} (add --force to replace them)",
    ),
    "init.dir_failed": ("无法创建目录 {dir}：{err}", "Cannot create directory {dir}: {err}"),
    "init.write_failed": (
        "写入 {path} 失败：{err}\n  目录只读、磁盘已满、或目标位置被同名目录占着时都会这样。",
        "Could not write {path}: {err}\n"
        "  The directory may be read-only, the disk full, or a same-name directory may occupy the path.",
    ),
    "inspect_base.desc": (
        "只读检查学校或期刊底模的节数、各节开头与文档级兼容设置",
        "Inspect a school or journal base template without modifying it",
    ),
    "inspect_base.file_arg": (
        "要检查的 .docx 底模",
        ".docx base template to inspect",
    ),
    "inspect_base.summary": (
        "底模：{path}（{count} 节）",
        "Base template: {path} ({count} section(s))",
    ),
    "cli.json": (
        "把结果写成一行 JSON 到 stdout（给程序与 Agent 解析；键名见当前契约）",
        "Print the result as one JSON object on stdout (for programs and agents; see the current contract for keys)",
    ),
    "contract.exit.ok": ("0 = 全部门禁通过", "0 = every gate passed"),
    "contract.exit.error": (
        "1 = 稿件、门禁或依赖问题（错误带行号）",
        "1 = manuscript, gate or dependency problem (errors carry line numbers)",
    ),
    "contract.exit.usage": ("2 = 参数用法错误", "2 = usage error"),
    "contract.exit.pdf_skipped": (
        "3 = .docx 已写出，--pdf 未渲染",
        "3 = .docx written, --pdf not rendered",
    ),
    "cli.internal_error": (
        "导出中断，发生了未预料到的内部错误：{reason}\n"
        "  这是本工具的缺陷，不是稿件的写法问题。请把上面的 traceback 与稿件、格式文件一并发给维护者。",
        "Export aborted by an unexpected internal error: {reason}\n"
        "  This is a defect in this tool, not a problem with the manuscript. "
        "Please report the traceback above together with the manuscript and format file.",
    ),
    # ── 流水线：路径与配置 ──────────────────────────────────────────
    # ── 用户文本的编码 ────────────────────────────────────────────
    "textio.label.manuscript": ("稿件", "manuscript"),
    "textio.label.format": ("格式文件", "format file"),
    "textio.label.bibliography": ("文献库", "bibliography"),
    "textio.unreadable": (
        "无法读取{label}「{path}」：只支持 UTF-8（可带 BOM）文本，请另存为 UTF-8 后重试",
        "Cannot read the {label} {path}: only UTF-8 text (with or without BOM) is supported; save it as UTF-8 and retry",
    ),
    "pipeline.read_failed": (
        "无法读取{label}「{path}」：{err}",
        "Cannot read the {label} {path}: {err}",
    ),
    "pipeline.input_missing": ("输入稿件不存在: {path}", "Input manuscript not found: {path}"),
    "pipeline.input_not_file": (
        "输入稿件不是一个文件：{path}（如果指的是目录，请指到里面的 .md 文件）",
        "The input manuscript is not a file: {path} (if this is a folder, point at the .md "
        "file inside it)",
    ),
    "pipeline.input_word_document": (
        "输入是 Word 文档（{suffix}），本工具的输入是 Markdown（.md）。要保留它的封面，"
        "请把正文写成 Markdown，并用 `--base-template` 把它当底模。",
        "The input is a Word document ({suffix}); the input here is Markdown (.md). To keep "
        "its cover, write the body in Markdown and pass the file as `--base-template`.",
    ),
    "pipeline.invalid_lang": (
        "消息语言 {value!r} 无效；可用 None/auto、zh 或 en。",
        "Invalid message language {value!r}; use None/auto, zh or en.",
    ),
    "pipeline.write_failed": (
        "写出 {path} 失败：{err}\n  目录只读、磁盘已满、或文件正被 Word 打开时都会这样。",
        "Could not write {path}: {err}\n  This happens when the directory is read-only, the disk is full, or Word has the file open.",
    ),
    "pipeline.output_is_dir": (
        "输出路径是一个目录: {path}\n  用 -o 指到一个文件名，例如 -o 稿件.docx。",
        "The output path is a directory: {path}\n  Point -o at a file name, e.g. -o paper.docx.",
    ),
    "pipeline.output_is_input": (
        "输出路径就是稿件本身：{path}\n"
        "  继续会覆盖原稿。用 -o 指到一个 .docx 文件，例如 -o 稿件.docx。",
        "The output path is the manuscript itself: {path}\n"
        "  This would overwrite the source. Point -o at a .docx file, e.g. -o paper.docx.",
    ),
    "pipeline.markdown_error": (
        "稿件无法读成文档模型：{reason}",
        "The manuscript could not be read into the document model: {reason}",
    ),
    "pipeline.stale_output": (
        "本次没有写出新的 docx：{path} 还是上一次的成品（{when}），别把它当成这次的结果。",
        "No new docx was written: {path} is still the previous build ({when}); "
        "do not treat it as this run's output.",
    ),
    "pipeline.output_dir_missing": (
        "输出目录不存在: {dir}\n  先建目录，或用 -o 指到已存在的目录里。",
        "Output directory does not exist: {dir}\n  Create it first, or point -o at an existing directory.",
    ),
    "pipeline.output_not_docx": (
        "输出路径必须以 .docx 结尾: {path}\n"
        "  本工具产出 Word 文档；要同时出 PDF 请加 --pdf，PDF 会写在同名的 .pdf。",
        "The output path must end in .docx: {path}\n"
        "  This tool produces a Word document; add --pdf for a review PDF, written as the same-name .pdf.",
    ),
    "pipeline.output_is_dependency": (
        "输出路径就是本次导出依赖的输入文件：{path}\n"
        "  继续会毁掉这份输入。用 -o 指到另一个 .docx 文件。",
        "The output path is an input this export depends on: {path}\n"
        "  Continuing would destroy that input. Point -o at a different .docx file.",
    ),
    "pipeline.output_pdf_is_dependency": (
        "PDF 输出路径同时是本次导出的输入文件：{path}\n"
        "  继续会覆盖稿件引用的文件。去掉 --pdf，或用 -o 换一个输出位置。",
        "The PDF output path is also an input to this export: {path}\n"
        "  Continuing would overwrite a file used by the manuscript. Remove --pdf or choose another -o location.",
    ),
    "pipeline.input_changed": (
        "导出期间输入文件发生了变化：{path}\n"
        "  本次成品和来源记录可能不一致，因此没有发布。确认文件稳定后重新导出。",
        "A build input changed during export: {path}\n"
        "  The output and provenance record could disagree, so nothing was published. Re-run after the file is stable.",
    ),
    "pipeline.stale_pdf": (
        "本次没有生成新的 PDF：{path} 还是上一次的（{when}），别把它当成这次的结果。",
        "No new PDF was produced: {path} is still the previous one ({when}); "
        "do not treat it as this run's output.",
    ),
    "pipeline.format_missing": ("指定的格式文件不存在: {path}", "Format file not found: {path}"),
    "pipeline.preset_missing": ("未找到预设: {name}", "Preset not found: {name}"),
    "pipeline.format_preset_conflict": (
        "同时给了 -f/--format 与 --preset：两者只能选一个。\n"
        "  -f 指向一份格式文件，--preset 指向一个内置预设；同时给时不知道该听谁的。",
        "Both -f/--format and --preset were given: choose one.\n"
        "  -f names a format file, --preset names a built-in preset; with both it is unclear which wins.",
    ),
    "pipeline.optional_font": (
        "格式声明了「{font}」：它不是 Windows/macOS 自带字体，未安装时 Word 会替换成"
        "其他字体，字形与分页可能变化。请在最终打开文件的机器上安装该字体。",
        "The format declares \"{font}\": it is not a system font on Windows or macOS. "
        "Without it Word substitutes another face, changing glyphs and pagination; "
        "install it on the machine that will open the file.",
    ),
    "pipeline.option_negative": (
        "--cover-sections 不能是负数",
        "--cover-sections cannot be negative",
    ),
    "pipeline.cut_without_base": (
        "{flags} 只对 --base-template 生效；本次没有给底模，这些参数已忽略，正文按整篇导出。",
        "{flags} only applies with --base-template; no base template was given, so it was "
        "ignored and the whole manuscript was exported.",
    ),
    "pipeline.doc_lang_format": (
        "格式文件的校对语言是「{fmt}」，与按正文判定的「{detected}」不同："
        "默认文献样式、交叉引用前缀与公式编号按「{fmt}」处理。",
        "The format file declares proofing language {fmt}, which differs from the manuscript's {detected}: "
        "default citation style, cross-reference prefixes and equation numbering follow {fmt}.",
    ),
    "pipeline.preset_auto": (
        "未指定格式文件，按语种采用内置预设 {name}；要定制或固定格式，请复制为稿件旁的 format.txt 或用 -f 指定。",
        "No format file given; using the built-in {name} preset. To customize or pin the format, "
        "copy it to format.txt beside the manuscript or pass -f.",
    ),
    "pipeline.git_inputs_incomplete": (
        "Git 版本记录：当前提交未包含全部导出输入（包括未提交、未跟踪、被忽略或位于仓库外的输入）。"
        "成品仍会生成，但无法仅凭该提交完整重建；补齐并提交这些输入后再导出，可得到完整可追溯的版本。",
        "Git provenance: the current commit does not contain every build input. The document is "
        "still written, but that commit cannot fully reconstruct it. Commit all build inputs and "
        "move external inputs into the repository before exporting a fully traceable version.",
    ),
    "pipeline.git_no_commit": (
        "Git 版本记录：稿件位于 Git 仓库中，但仓库还没有提交。成品仍会生成，版本记录只标记为未纳入提交；"
        "完成首次提交后再导出可得到可追溯的版本。",
        "Git provenance: the manuscript is in a Git repository, but the repository has no commit "
        "yet. The document is still written and marked as not captured by a commit; commit first "
        "for a traceable export.",
    ),
    "pipeline.txt_named": (
        "格式文件：同目录的 format.txt（换一份用 -f）。",
        "Format: the format.txt beside the manuscript (pass -f to use another).",
    ),
    "pipeline.txt_ignored": (
        "同目录有 {names}，但本工具只认 format.txt，未采用（要用其中一份请加 -f）。",
        "The manuscript's directory has {names}, but only a file named format.txt is picked up; "
        "pass -f to use one of them.",
    ),
    "pipeline.no_spec": ("未提供格式文件或模板，无法生成样式文档。", "No format file or template: cannot build the style template."),
    "pipeline.csl_error": ("文献库或 CSL 样式无法使用：{reason}", "Bibliography or CSL style unusable: {reason}"),
    "pipeline.format_template_failed": (
        "格式文件无法生成样式模板：{reason}",
        "Could not build a style template from the format file: {reason}",
    ),
    # ── 流水线：进度与结论 ──────────────────────────────────────────
    "template.decor_inherited": (
        "✓ {label}{kind}：未单独指定，已沿用默认{kind}内容",
        "✓ {label} {kind}: not set separately; reusing the default {kind} content",
    ),
    "mcp.preset_notice": (
        "已套用内置预设「{preset}」完成排版。建议在 Word 中打开核对效果；"
        "若目标方（高校、期刊或机构）有专属格式要求，可提供 format 文件或参考 .docx 重新编译。",
        "Compiled with the built-in preset \"{preset}\". Open it in Word to check the layout; "
        "if the target (university, journal or organization) has its own format, provide a "
        "format file or a reference .docx and compile again.",
    ),
    "pipeline.precheck": ("执行导出前语法与排版契约预检…", "Running the pre-flight check…"),
    "pipeline.validate_ok": (
        "导前预检通过（{count} 条提醒）。",
        "Pre-flight passed ({count} warning(s)).",
    ),
    "pipeline.validate_failed": (
        "导前预检发现 {count} 个问题；未生成 .docx。",
        "Pre-flight found {count} problem(s); no .docx was written.",
    ),
    "pipeline.rejected": (
        "稿件共有 {count} 处不符合契约，导出已中止。请按下列行号修改后重新导出。",
        "The manuscript violates the contract in {count} place(s); export stopped. "
        "Amend the lines below and export again.",
    ),
    "pipeline.success": ("Word 文档导出成功: {path}", "Word document written: {path}"),
    "pipeline.numeric_ok": ("数值完整性检查通过。", "Numeric integrity passed."),
    "pipeline.postflight_unreadable": (
        "产物中的 {part} 无法解码（{err}），防丢检查无法进行；已中止导出而不是假报通过",
        "part {part} of the output could not be decoded ({err}); the integrity check cannot "
        "run, so the export was stopped instead of falsely passing",
    ),
    "pipeline.numeric_failed": (
        "产物完整性检查未通过：原稿中 {count} 处数值未在产物中找到（{sample}）。",
        "Numeric integrity check failed: {count} value(s) from the manuscript are missing ({sample}).",
    ),
    "pipeline.chinese_failed": (
        "产物完整性检查未通过：原稿中有 {count} 个汉字没出现在产物里（{sample}）。",
        "Content integrity check failed: {count} Chinese character(s) from the manuscript "
        "never reached the output ({sample}).",
    ),
    "pipeline.latin_failed": (
        "产物完整性检查未通过：原稿中有 {count} 个英文/拉丁词没出现在产物里（{sample}）。",
        "Content integrity check failed: {count} Latin-script word(s) from the manuscript "
        "never reached the output ({sample}).",
    ),
    "pipeline.audit_ok": ("格式对账通过。", "Audit against the format file passed."),
    "pipeline.audit_failed": (
        "导出后抽查未通过：产物与格式要求存在 {count} 处不符。",
        "Post-export audit failed: {count} mismatch(es) against the format file.",
    ),
    "pipeline.unsupported": ("稿件包含当前无法写出的结构：{reason}", "A structure could not be written: {reason}"),
    # ── 写出器 / 公式 / 文献渲染：异常原文会经 `pipeline.unsupported` 漏给用户 ──
    "writer.unsupported_block": ("未支持的块类型：{type}", "unsupported block type: {type}"),
    "writer.equation_failed": (
        "独立公式「{snippet}」解析失败：{err}",
        "the display equation `{snippet}` could not be parsed: {err}",
    ),
    "writer.figure_pdf_failed": (
        "PDF 图「{path}」渲染成位图失败：{err}",
        "the PDF figure {path} could not be rasterised: {err}",
    ),
    "writer.figure_unreadable": (
        "图片「{path}」无法解码（{err}）；请确认文件没有损坏，或另存为 PNG/JPEG",
        "the image {path} could not be decoded ({err}); check that the file is intact or save it as PNG/JPEG",
    ),
    "reader.style_unknown": (
        "第 {line} 行：不认识样式名「{name}」；请写词表里的样式名，或改用 `# 标题`。",
        "Line {line}: unknown style name \"{name}\"; use a style name from the vocabulary, or a `#` heading.",
    ),
    "reader.quote_style_unsupported": (
        "第 {line} 行：引用块里不支持 `%% 样式行`。引用块只支持普通段落、列表与代码块；"
        "需要指定样式的段落请移出引用块。",
        "Line {line}: `%% style lines` are not supported inside a blockquote. "
        "A blockquote holds paragraphs, lists and code blocks; move styled paragraphs out of it.",
    ),
    "reader.quote_footnote_unsupported": (
        "第 {line} 行：引用块里不支持脚注定义；请把 `[^注]:` 移到引用块外。",
        "Line {line}: footnote definitions are not supported inside a blockquote; "
        "move `[^note]:` outside it.",
    ),
    "reader.quote_unsupported": (
        "第 {line} 行起的引用块含不支持的块：引用块只支持普通段落、列表与代码块。",
        "The blockquote starting at line {line} contains an unsupported block: "
        "a blockquote holds paragraphs, lists and code blocks only.",
    ),
    "reader.yaml_parse_failed": (
        "YAML 前置区无法解析（{err}）",
        "the YAML frontmatter could not be parsed ({err})",
    ),
    "reader.unclosed_code_fence": (
        "第 {line} 行打开的代码块没有收尾，后面的内容都成了代码",
        "the code block opened on line {line} is never closed, so everything after it becomes code",
    ),
    "reader.unclosed_display_math": (
        "第 {line} 行打开的独立公式（$$）没有收尾，后面的内容都成了公式",
        "the display formula opened on line {line} is never closed, so everything after it becomes math",
    ),
    "reader.table_column_count": (
        "第 {line} 行：这一行有 {actual} 个表格单元格，表头有 {expect} 个；列数不一致时不能导出",
        "Line {line}: this table row has {actual} cells but the header has {expect}; fix the column count before export",
    ),
    "reader.html_table.attr": (
        "第 {line} 行：`<{tag}>` 使用了不允许的属性 {names}；`th` / `td` 只允许 {allowed}。"
        "HTML 只表达表格结构，外观请在 format.txt 的“表格：”行设置（如 单元格垂直底端、行不跨页）",
        "Line {line}: `<{tag}>` uses disallowed attributes {names}; `th` / `td` accept only {allowed}. "
        "HTML expresses structure only; set appearance in the format file's `Table:` row "
        "(for example `valign-bottom`, `no-row-split`)",
    ),
    "reader.html_table.attr_duplicate": (
        "第 {line} 行：`<{tag}>` 重复写了属性 {names}；每个属性只能写一次",
        "Line {line}: repeated attributes on `<{tag}>`: {names}; write each attribute once",
    ),
    "reader.html_table.no_attr": (
        "第 {line} 行：`<{tag}>` 不接受属性 `{name}`；这个标签必须直接写 `<{tag}>`",
        "Line {line}: `<{tag}>` accepts no attributes (`{name}`); write it as `<{tag}>`",
    ),
    "reader.html_table.span": (
        "第 {line} 行：`<{tag}>` 的 {name}=\"{value}\" 无效；只接受从 1 开始的正整数",
        "Line {line}: {name}=\"{value}\" on `<{tag}>` is invalid; use a positive integer starting at 1",
    ),
    "reader.html_table.span_limit": (
        "第 {line} 行：`<{tag}>` 的 {name}={value} 超过上限 {limit}",
        "Line {line}: {name}={value} on `<{tag}>` exceeds the limit of {limit}",
    ),
    "reader.html_table.tag": (
        "第 {line} 行：严格 HTML 表格语法不支持 `<{tag}>`；只允许 {allowed}。"
        "若 `<` 是公式、代码或普通文字的一部分，请写成 `&lt;`",
        "Line {line}: the strict HTML table syntax does not support `<{tag}>`; allowed tags: {allowed}. "
        "If `<` is literal text in math, code or prose, write it as `&lt;`",
    ),
    "reader.html_table.content_after": (
        "第 {line} 行：`</table>` 后还有非空白内容；表格块必须独立，前后只留空行",
        "Line {line}: non-whitespace content follows `</table>`; keep the table block separate with blank lines around it",
    ),
    "reader.html_table.nested": (
        "第 {line} 行：不支持嵌套表格（又出现 `<table>`）",
        "Line {line}: nested tables are not supported (another `<table>` appeared)",
    ),
    "reader.html_table.outside": (
        "第 {line} 行：`<{tag}>` 出现在 `<table>` 外；表格必须从 `<table>` 开始",
        "Line {line}: `<{tag}>` appears outside `<table>`; start the table with `<table>`",
    ),
    "reader.html_table.nesting": (
        "第 {line} 行：`<{tag}>` 不能放在 `{parent}` 里；请按 table → thead/tbody → tr → th/td 的层级书写",
        "Line {line}: `<{tag}>` cannot sit inside `{parent}`; use table → thead/tbody → tr → th/td",
    ),
    "reader.html_table.section_once": (
        "第 {line} 行：`<{tag}>` 只能出现一次",
        "Line {line}: `<{tag}>` may appear only once",
    ),
    "reader.html_table.mixed": (
        "第 {line} 行：`<{tag}>` 不能和直接写在 table 里的 `<tr>` 混用；请统一使用 thead/tbody 或直接 tr",
        "Line {line}: `<{tag}>` cannot be mixed with bare `<tr>` rows; use thead/tbody throughout or bare tr rows",
    ),
    "reader.html_table.section_order": (
        "第 {line} 行：`<thead>` 必须写在 `<tbody>` 之前",
        "Line {line}: `<thead>` must come before `<tbody>`",
    ),
    "reader.html_table.self_closing": (
        "第 {line} 行：`<{tag}/>` 这种自闭合写法不在严格 HTML 表格语法内；请写完整的开始和结束标签（`<br>` 除外）",
        "Line {line}: self-closing `<{tag}/>` is outside the strict HTML table syntax; write explicit start and end tags (except `<br>`)",
    ),
    "reader.html_table.br_close": (
        "第 {line} 行：`<br>` 是换行，不需要 `</br>`；写 `<br>` 或 `<br/>` 即可",
        "Line {line}: `<br>` is a line break and takes no `</br>`; write `<br>` or `<br/>`",
    ),
    "reader.html_table.close": (
        "第 {line} 行：结束标签 `</{tag}>` 对不上当前打开的 `{parent}`；请检查标签是否成对",
        "Line {line}: closing tag `</{tag}>` does not match the open `{parent}`; check that tags are paired",
    ),
    "reader.html_table.text": (
        "第 {line} 行：文字不能直接写在 `{parent}` 里；内容只能放进 `<th>` 或 `<td>`",
        "Line {line}: text cannot sit directly inside `{parent}`; put content inside `<th>` or `<td>`",
    ),
    "reader.html_table.markup": (
        "第 {line} 行：严格 HTML 表格语法不接受{markup}；单元格内只写文字、行内 Markdown 或 `<br>`",
        "Line {line}: the strict HTML table syntax does not accept a {markup}; cells contain text, inline Markdown or `<br>`",
    ),
    "reader.html_table.parse": (
        "第 {line} 行：HTML 表格无法解析（{err}）",
        "Line {line}: the HTML table could not be parsed ({err})",
    ),
    "reader.html_table.missing": (
        "第 {line} 行：缺少 `<table>` 开始标签",
        "Line {line}: missing the opening `<table>` tag",
    ),
    "reader.html_table.unclosed": (
        "表格从第 {line} 行开始但没有 `</table>` 收尾，后面的内容无法判断属于哪里",
        "The table starting on line {line} has no closing `</table>`, so the content after it cannot be delimited",
    ),
    "reader.html_table.empty": (
        "第 {line} 行：HTML 表格没有 `<tr>` 或单元格",
        "Line {line}: the HTML table has no `<tr>` rows or cells",
    ),
    "reader.html_table.row_limit": (
        "第 {line} 行：HTML 表格超过 {limit} 行上限",
        "Line {line}: the HTML table exceeds the {limit}-row limit",
    ),
    "reader.html_table.empty_row": (
        "第 {line} 行：空表行 `<tr>` 没有任何 `<th>` 或 `<td>`",
        "Line {line}: empty `<tr>` row has no `<th>` or `<td>`",
    ),
    "reader.html_table.empty_section": (
        "第 {line} 行：`<{tag}>` 里没有任何 `<tr>` 行；不需要分组时直接省略这一层",
        "Line {line}: `<{tag}>` contains no `<tr>` rows; omit the wrapper when no rows are grouped",
    ),
    "reader.html_table.mixed_row": (
        "第 {line} 行：同一行混用了 `<th>` 和 `<td>`；表头行只用 th、数据行只用 td",
        "Line {line}: the row mixes `<th>` and `<td>`; use th only for header rows and td only for data rows",
    ),
    "reader.html_table.header_tag": (
        "第 {line} 行：这里只允许 `<{expected}>`，实际写的是 `<{got}>`",
        "Line {line}: only `<{expected}>` is allowed here, but `<{got}>` was written",
    ),
    "reader.html_table.header_order": (
        "第 {line} 行：表头行必须放在所有数据行之前；没有 `<thead>` 时用 `<tr>` 里的 `<th>` 表示表头",
        "Line {line}: header rows must come before every data row; without `<thead>`, mark header rows with `<th>`",
    ),
    "reader.html_table.span_bounds": (
        "第 {line} 行：{attr}={value} 超出了表格的 {rows} 行；合并区域必须落在表内",
        "Line {line}: {attr}={value} runs past the table's {rows} rows; merged regions must stay inside the table",
    ),
    "reader.html_table.header_span": (
        "第 {line} 行：rowspan={value} 跨过了表头与数据行的边界；表头合并只能留在表头内",
        "Line {line}: rowspan={value} crosses the boundary between header and data; header merges must stay within the header",
    ),
    "reader.html_table.column_limit": (
        "第 {line} 行：HTML 表格超过 {limit} 列上限",
        "Line {line}: the HTML table exceeds the {limit}-column limit",
    ),
    "reader.html_table.overlap": (
        "第 {line} 行：这个单元格的合并区域会覆盖第 {row} 行已经占用的位置；合并区域不能重叠",
        "Line {line}: this cell's merged region overlaps an occupied position on row {row}; merged regions cannot overlap",
    ),
    "reader.html_table.gap": (
        "第 {line} 行：第 {row} 行没有铺满表格的 {columns} 个逻辑列；请补齐单元格或修正跨度，不能留下空洞",
        "Line {line}: row {row} does not cover all {columns} logical columns; add cells or fix the spans so no gaps remain",
    ),
    "reader.toc_depth": (
        "第 {line} 行：目录只接受数字级数，例如 {{{{< toc 2 >}}}}；无法识别「{arg}」",
        "Line {line}: the table-of-contents marker takes a numeric depth, e.g. {{{{< toc 2 >}}}}; "
        "{arg!r} cannot be read",
    ),
    "reader.list_depth": (
        "第 {line} 行：列表最多 {limit} 级；第四级及更深会让层级读不清，请拆成多个列表或降为正文",
        "Line {line}: lists support at most {limit} levels; deepen no further or the hierarchy "
        "becomes unreadable — split the list or use body paragraphs",
    ),
    "writer.quote_children": (
        "引用块里目前只支持段落、列表与代码块",
        "a blockquote currently supports only paragraphs, lists and code blocks",
    ),
    "writer.list_item_children": ("列表项里目前只支持段落", "a list item currently supports only paragraphs"),
    "writer.footnote_paragraph_only": (
        "脚注内容目前只支持段落",
        "footnote content currently supports only paragraphs",
    ),
    "writer.footnote_placeholder_collision": (
        "脚注正文里出现了与链接占位符同形的字面「{token}」，无法区分真链接与这段文字；"
        "请改写这几个字符（加空格或换写法）后重新导出",
        "the footnote text contains the literal {token}, indistinguishable from a link "
        "placeholder; rewrite those characters and export again",
    ),
    "writer.footnote_node": (
        "脚注里的 {type} 尚未支持；请把它移到正文，脚注只保留普通文字、行内格式、链接与引文",
        "{type} inside a footnote is not supported; move it into the body and keep footnotes to "
        "plain text, inline formatting, links and citations",
    ),
    # 写出器用 `t(key, lang)` 调用、不带 kwargs；`{c}` 是编号格式里的语法字面量，
    # 按原样写即可（写成 `{{c}}` 会连同双花括号一起印给用户）
    "writer.appendix_label_missing": (
        "附录里有带标签的公式，但附录标题没写标识（如 `# 附录 A`）：`{c}` 取不到前缀。"
        "请在标题里补标识，或把「附录公式编号格式」改成不含 `{c}`",
        "an appendix contains a labelled equation, but the appendix heading has no label "
        "(such as `# Appendix A`): `{c}` has nothing to take. Add the label to the heading, "
        "or use an appendix equation format without `{c}`",
    ),
    "writer.equation_before_first_heading": (
        "公式 {label} 写在第一个一级标题之前，按章编号时它前面还没有一级标题，拿不到章号；"
        "请把它移到第一章之后，或关掉 YAML 里的 crossref: chapters",
        "equation {label} comes before the first level-1 heading; with chapter numbering there "
        "is no level-1 heading before it, so it has no chapter number. Move it after the first "
        "chapter, or drop crossref: chapters",
    ),
    "writer.equation_chapter_without_yaml": (
        "要求文件的「公式编号格式」用了 {c}（章号），但稿件 YAML 的 crossref 下没有 chapters: true",
        "the equation number format uses {c} (chapter number), but the manuscript YAML has no "
        "chapters: true under crossref",
    ),
    "writer.crossref_type": (
        "交叉引用 {target} 的类型尚未支持",
        "cross-references to {target} are not supported yet",
    ),
    "writer.crossref_missing": ("交叉引用 {target} 指向的标签不存在", "the label {target} does not exist"),
    "writer.inline_equation_failed": (
        "行内公式「${snippet}$」解析失败：{err}",
        "the inline math `${snippet}$` could not be parsed: {err}",
    ),
    "writer.bibliography_title_missing": (
        "正文有文献引用，但稿子里没有 `%% 参考文献标题` 这一行：文献条目无处安放"
        "（不会自动排到文末）。请在文献应出现的位置补这一行",
        "the body cites sources, but the manuscript has no `%% References-Title` line: "
        "the bibliography has nowhere to go (it is not appended at the end). "
        "Add the line where the references should appear",
    ),
    "writer.citation_without_bibliography": (
        "稿件声明了 citation，但未提供文献库或 CSL 样式；请检查 YAML 的 bibliography/csl",
        "the manuscript cites sources but no bibliography or CSL style was provided; "
        "check bibliography/csl in the YAML",
    ),
    "writer.link_child": ("超链接里放不下 {type}", "{type} cannot be placed inside a hyperlink"),
    "writer.inline_format_child": (
        "「{type}」还不能写在行内格式里",
        "{type} cannot be written inside inline formatting yet",
    ),
    "writer.inline_node": ("未支持的行内节点：{type}", "unsupported inline node: {type}"),
    "writer.toc_failed": ("目录域生成失败：{err}", "the table of contents could not be generated: {err}"),
    "writer.style_missing": (
        "模板里没有样式「{style}」，无法按格式文件写出该段落；请检查格式文件是否声明了该样式，或模板是否生成完整",
        "the template has no style {style}; the paragraph cannot be written as declared — "
        "check that the format file declares it and the template was built completely",
    ),
    "writer.empty_table": (
        "表格为空（没有行或列），无法写出；请检查稿件中的表格行",
        "the table is empty (no rows or columns) and cannot be written; check the table rows in the manuscript",
    ),
    "writer.table_shape": (
        "第 {row} 行表格网格不合法：应有 {expect} 列，实际为 {actual} 列（或合并跨度越界）",
        "Table row {row} has an invalid grid: expected {expect} columns, got {actual} (or a span runs out of bounds)",
    ),
    "markers.toc_depth": (
        "目录收录级数要在 1–{max} 之间，收到 {depth}",
        "the TOC depth must be between 1 and {max}; got {depth}",
    ),
    "markers.toc_placeholder": (
        "（打开文档后目录会自动生成）",
        "(The table of contents will be generated automatically when opened)",
    ),
    "mathml.unknown_element": (
        "尚未支持的 MathML 元素：{name}",
        "unsupported MathML element: {name}",
    ),
    "mathml.mtable_child": ("mtable 里出现了 {name}", "unexpected {name} inside mtable"),
    "mathml.latex_failed": ("LaTeX 语法解析失败（{err}）", "LaTeX could not be parsed ({err})"),
    "mathml.structure_invalid": (
        "公式结构不完整（{name}）：{err}",
        "the equation structure is incomplete ({name}): {err}",
    ),
    "mathml.lost_chars": (
        "公式转换丢了字符：{chars}",
        "equation conversion dropped characters: {chars}",
    ),
    "mathml.lost_spacing": (
        "公式里的间距（`~` `\\,` `\\;` `\\quad`）转换后没了",
        "spacing in the equation (`~`, `\\,`, `\\;`, `\\quad`) was lost in conversion",
    ),
    "mathml.malformed": (
        "公式转换失败（{err}）。多行公式请用 `cases`、`matrix` 或 `split` 环境，"
        "也可以拆成多条公式分别编号。",
        "equation conversion failed ({err}). For multi-line equations use the `cases`, `matrix` or "
        "`split` environment, or split it into separate numbered equations.",
    ),
    "citations.empty_library": ("文献库里没有可用条目", "the bibliography has no usable entries"),
    "biblio.duplicate_keys": (
        "文献库里有重复的引用键：{keys}。导出只会保留其中一条，正文的引用指向哪条"
        "取决于实现顺序——请合并成一条。",
        "The bibliography defines duplicate citation keys: {keys}. Only one entry survives "
        "the export, so citations point at an arbitrary one; merge each pair into one entry.",
    ),
    "biblio.bib_unclosed": (
        "BibTeX 条目「{key}」（第 {line} 行起）没有闭合；继续解析会把后续字段误当成值，"
        "请补齐花括号或改用结构化 BibTeX 工具重新导出。",
        "BibTeX entry {key!r} starting at line {line} is not closed; continuing would fold later "
        "fields into a wrong value. Balance the braces or re-export it from a BibTeX tool.",
    ),
    "biblio.bib_field_syntax": (
        "BibTeX 条目「{key}」（第 {line} 行）的字段写法不完整：{detail}。"
        "字段需写成 `name = {{value}}`，字段之间用逗号分隔。",
        "BibTeX entry {key!r} has an incomplete field at line {line}: {detail}. "
        "Write fields as `name = {{value}}` and separate them with commas.",
    ),
    "biblio.json_invalid": (
        "CSL-JSON 文献库无法解析：{reason}",
        "the CSL-JSON bibliography could not be parsed: {reason}",
    ),
    "biblio.json_shape": (
        "CSL-JSON 顶层应是条目数组，或含 items 数组的对象",
        "CSL-JSON must be an array of items, or an object with an `items` array",
    ),
    "biblio.json_item": (
        "CSL-JSON 的每个条目都应是对象",
        "every CSL-JSON item must be an object",
    ),
    "biblio.json_id": (
        "CSL-JSON 有条目缺少 id（引用键）；正文里 `[@id]` 靠它对应",
        "a CSL-JSON item has no `id` (citation key); `[@id]` in the text resolves by it",
    ),
    "bib.crossref_not_inherited": (
        "这些条目用了 `crossref`（从父条目继承会议名、出版社、年份等字段）：{keys}。"
        "本工具不做继承，文献表里这几条会缺项——把字段直接写进每个条目里",
        "these entries use `crossref` (inheriting booktitle, publisher, year … from a parent "
        "entry): {keys}. This tool does not inherit fields, so those references will come out "
        "incomplete — copy the fields into each entry",
    ),
    "citations.style_unparsable": (
        "CSL 样式无法解析：{path}（{err}）",
        "the CSL style could not be parsed: {path} ({err})",
    ),
    "citations.key_missing": ("文献库里没有条目：{key}", "the bibliography has no entry for {key}"),
    "citations.style_unsupported": (
        "CSL 样式使用了本工具未实现的构造：{feature}（{path}）。请换用受支持的样式，"
        "或去掉该构造；不会静默少印内容。",
        "the CSL style uses a construct this tool does not implement: {feature} ({path}). "
        "Use a supported style or remove that construct; the export will not silently drop content.",
    ),
    "pipeline.pdf_ok": ("PDF 核对版已生成: {path}", "Review PDF written: {path}"),
    "pipeline.pdf_skipped": (
        "docx 已生成；PDF 核对版未做——{hint}",
        "docx written; no review PDF — {hint}",
    ),
    "word_pdf.not_darwin": (
        "需要 macOS 上的 Microsoft Word。docx 没问题：用 Word 打开另存 PDF 即可。",
        "it needs Microsoft Word on macOS. The docx is fine — save it as PDF from Word.",
    ),
    "word_pdf.no_word": (
        "本机没有可用的 Microsoft Word（未安装，或装好后从未启动过）。docx 没问题。",
        "No usable Microsoft Word here (not installed, or never launched). The docx is fine.",
    ),
    "word_pdf.no_script": (
        "包里缺渲染脚本（安装不完整），重装一次 md-to-word。",
        "The render script is missing from the package (incomplete install); reinstall md-to-word.",
    ),
    "word_pdf.word_error": (
        "Word 渲染 PDF 失败；docx 本身没问题，可用 Word 打开后另存为 PDF。详细原因见 stderr 日志",
        "Word failed to render the PDF; the docx itself is fine — open it in Word and save as PDF. "
        "See the stderr log for details",
    ),
    "word_pdf.timeout": (
        "Word 超过 4 分钟没有响应（可能弹出了首次运行/登录/宏提示）。docx 没问题；"
        "先在 Word 里处理弹窗，或手动另存 PDF。",
        "Word did not respond within four minutes (a first-run, sign-in or macro prompt may be open). "
        "The docx is fine; clear the prompt in Word, or save the PDF manually.",
    ),
    "cli.base": (
        "前置底模（.docx，如学校/机构模板）：正文灌进它，保留其封面/声明等前置节（验不过就不产出）",
        "Base template (.docx, e.g. institutional cover): pour the body into it, keeping its front-matter sections "
        "(nothing is written if verification fails)",
    ),
    "cli.cover_sections": (
        "底模的前几节是前置件（封面、声明…），原样保留；配合 --base-template 使用",
        "How many leading sections of the base template are front matter (used with --base-template)",
    ),
    "cli.keep_until": (
        "按内容说：以这段文字所在的段落为最后一行（含这一段），在它之后插入分节符，之后丢弃。"
        "要留整节请改用 --cover-sections N；表格里的文字不能当切点",
        "Say it by content: the paragraph containing this text is the last kept line (inclusive); "
        "a section break is inserted after it and everything after is dropped. To keep whole "
        "sections, use --cover-sections N; text inside a table cannot be a cut point",
    ),
    "pipeline.base_paragraph_cut": (
        "以「{text}」所在的段落为最后一行（含这一段），在它之后插入分节符；之后的内容不会保留。"
        "想保留整页，请写成这一页的最后一行。",
        "{text!r} is the last kept paragraph (inclusive); a section break is inserted after it "
        "and everything after is discarded. To keep a whole page, name that page's last line.",
    ),
    "pipeline.base_missing": (
        "找不到底模文件：{path}",
        "Base template not found: {path}",
    ),
    "pipeline.base_multi_cut": (
        "同时给了两个切点（--keep-until / --cover-sections）：只能选一个。\n"
        "  --keep-until 按内容、--cover-sections 按节数；同时给时不知道该听谁的。",
        "More than one cut point was given (--keep-until / --cover-sections): choose one.\n"
        "  --keep-until cuts by content, --cover-sections by section count.",
    ),
    "pipeline.base_need_sections": (
        "用 --base-template 时要说清前置件到哪儿结束：--keep-until 某段文字（推荐，"
        "按内容说）或 --cover-sections N（按节说）。猜错会切坏封面，所以不猜",
        "--base-template needs to know where the front matter ends: --keep-until <text> "
        "(recommended) or --cover-sections N",
    ),
    "pipeline.base_failed": (
        "没有产出文件——底模这条路走不通：{reason}",
        "No file written — the base-template path does not hold: {reason}",
    ),
    "pipeline.base_ok": (
        "前置件 {pages} 节与原件逐页一致，正文已灌入",
        "Front matter ({pages} sections) matches the original page by page; body poured in",
    ),
    # 没有 Word 的机器上只做了结构那一层，说「逐页一致」就是在撒谎
    "pipeline.base_ok_structure": (
        "前置件 {pages} 节的内容与原件逐节点一致（这台机器没有 Word，没做版面验真），正文已灌入",
        "Front matter ({pages} sections) matches the original node by node; no Word here, so "
        "the layout was not checked. Body poured in",
    ),
    "pipeline.base_ok_structure_markup": (
        "前置件 {pages} 节的内容与原件逐节点一致（底模含批注或修订标记，已跳过版面验真），正文已灌入",
        "Front matter ({pages} sections) matches the original node by node; the base contains "
        "comments or tracked revisions, so layout verification was skipped. Body poured in",
    ),
    "pipeline.blind_review_done": (
        "已清理文档属性（盲审）：作者、单位、自定义属性、缩略图、批注（含内容）与修订作者不再随成品带出。"
        "正文、封面与页眉里的姓名仍需作者自己替换。",
        "Document properties were stripped for blind review: author, company, custom properties, "
        "thumbnail, comments (including their content) and revision authors no longer travel with "
        "the file. Names in the body, cover and headers still need to be replaced by the author.",
    ),
    "pipeline.blind_review_failed": (
        "清理文档属性失败：{reason}",
        "Could not strip document properties: {reason}",
    ),
    "pipeline.base_metadata": (
        "底模带有可识别信息（{fields}）：盲审提交请加 --blind-review；正文里的姓名仍需自行替换。",
        "The base template carries identifying metadata ({fields}): add --blind-review for blind "
        "submission; names in the text still need to be replaced.",
    ),
    "metadata.verify.missing_rel": (
        "关系目标不存在：{name} → {target}",
        "Relationship target is missing: {name} → {target}",
    ),
    "metadata.verify.comment_anchor": (
        "批注锚点未清理：{tag}",
        "A comment anchor was left behind: {tag}",
    ),
    "metadata.verify.identity_part": (
        "身份部件未删除：{name}",
        "An identity-bearing part was not removed: {name}",
    ),
    "metadata.field.title": ("标题", "title"),
    "metadata.field.subject": ("主题", "subject"),
    "metadata.field.creator": ("作者", "author"),
    "metadata.field.keywords": ("关键词", "keywords"),
    "metadata.field.description": ("备注", "description"),
    "metadata.field.lastModifiedBy": ("最后修改者", "last modified by"),
    "metadata.field.category": ("类别", "category"),
    "metadata.field.contentStatus": ("内容状态", "content status"),
    "metadata.field.lastPrinted": ("上次打印时间", "last printed"),
    "metadata.field.company": ("单位", "company"),
    "metadata.field.manager": ("经理", "manager"),
    "metadata.field.template": ("模板", "template"),
    "metadata.field.hyperlinkBase": ("超链接基址", "hyperlink base"),
    "metadata.field.custom": ("自定义属性", "custom properties"),
    "metadata.field.thumbnail": ("封面缩略图", "thumbnail"),
    "metadata.field.comments": ("批注", "comments"),
    "metadata.field.people": ("修订作者", "revision authors"),
    "pipeline.reminder": (
        "版面仍须在 Word 中人工核验。",
        "The layout still needs a manual check in Word.",
    ),
    # ── 模板生成 ────────────────────────────────────────────────────
    "template.built": (
        "✓ 样式模板已生成：{count} 个样式",
        "Style template built: {count} styles",
    ),
    "template.styles_only": (
        "该模板只提供样式（styles.xml）。导出命令：md-to-word 稿件.md -o 输出.docx",
        "This template carries styles only (styles.xml). Export with: md-to-word paper.md -o out.docx",
    ),
    # 必填项诊断（`_check_required_fields`）
    "template.missing_styles_header": (
        "⚠️ 必填样式缺失（将沿用 Word 默认值，可能不符合期刊要求）:",
        "⚠️ Missing required styles (Word defaults are used, which may not meet the journal requirements):",
    ),
    "template.style_item": (" - {alias}（{style}）", " - {alias}"),
    "template.missing_styles_hint": (
        " 建议在 format.txt 中补充这些样式的定义",
        " Add these style definitions to format.txt",
    ),
    "template.missing_rows_header": (
        "⚠️ 必填行缺失（不写就会套用默认样式）:",
        "⚠️ Missing required rows (the default style applies without them):",
    ),
    "template.row_item": (" - {name}: 应写「{example}」", " - {name}: write `{example}`"),
    "template.missing_fields_header": (
        "⚠️ 必填字段缺失（缺失会沿用 Word 默认值，可能导致格式不合规）:",
        "⚠️ Missing required fields (Word defaults are used, so the format may not comply):",
    ),
    "template.field_where": ("第 {line} 行 ", "line {line} "),
    "template.field_item": (" - {where}{alias}: 缺少{field}", " - {where}{alias}: missing {field}"),
    "template.field_fix": (" 应写: {hint}", " should be: {hint}"),
    "template.abort": (
        "❌ 必填项或必填字段缺失，终止生成。",
        "❌ Required styles or fields are missing; generation stopped.",
    ),
    "template.abort_hint": (
        " 请按上方提示补齐缺失项（不需要间距或缩进时，也须显式填 0，如「段前0磅」「首行缩进0字符」）。",
        " Fill in the items listed above (spacing and indent must be stated explicitly as 0 even when "
        "none is wanted, e.g. `space-before 0pt`, `indent 0`).",
    ),
    "template.check_ok": ("必填字段校验通过", "required-field check passed"),
    # 条件成套必填里「为什么也要它」的那半句
    "template.style.toc_group": (
        "{name}（已声明目录样式，须成套配齐）",
        "{name} (a TOC style is declared, so the whole TOC group must be declared)",
    ),
    "template.style.toc_prev_level": (
        "{name}（已声明{this}，须先有上一级）",
        "{name} (declared together with {this}, so the level above must come first)",
    ),
    "template.style.compact_group": (
        "{name}（已声明表格样式，须同时声明表内单元格文字样式）",
        "{name} (a table style is declared, so the cell-text style must be declared too)",
    ),
    "template.style.figure_group": (
        "{name}（已声明图片题注，须同时声明图片段落样式）",
        "{name} (an image-caption style is declared, so the figure paragraph style must be declared too)",
    ),
    "template.style.image_caption_group": (
        "{name}（已声明图样式，须同时声明图片题注样式）",
        "{name} (a figure style is declared, so the image caption style must be declared too)",
    ),
    "template.style.abstract_group": (
        "{name}（已声明摘要标题，须同时声明摘要正文样式）",
        "{name} (an abstract-title style is declared, so the abstract body style must be declared too)",
    ),
    "template.style.bibliography_group": (
        "{name}（已声明参考文献标题，须同时声明参考文献条目样式）",
        "{name} (a references-title style is declared, so the bibliography style must be declared too)",
    ),
    # 联动必填（目录样式 / 页眉 {样式标题:Heading ...} ↔ 摘要标题 / 参考文献标题开关）
    "template.linkage.join_toc_missing": (
        " - {alias}（{style}）：已声明目录样式，须显式写明「加入目录」或「不入目录」"
        "（常规选择：摘要标题写「不入目录」，参考文献标题写「加入目录」）",
        " - {style}: TOC styles are declared, so add `join-toc` or `no-toc` explicitly "
        "(typical choice: `no-toc` for Abstract-Title, `join-toc` for References-Title)",
    ),
    "template.linkage.join_header_missing": (
        " - {alias}（{style}）：页眉/页脚使用了「{{样式标题:Heading …}}」，须显式写明「加入页眉」或「不入页眉」",
        " - {style}: headers/footers use `{{style-title:Heading ...}}`, so add `join-header` or `no-header` explicitly",
    ),
    "template.linkage.unknown_styleref": (
        " - 页眉/页脚里的「样式标题:{name}」不是可用的 Word 样式名；"
        "写「样式标题:{canonical}」这样的英文样式名（中文别名不认）",
        " - header/footer `style-title:{name}` is not a Word style name; "
        "write `style-title:{canonical}` (localized aliases are not accepted)",
    ),
    "template.linkage.conflict_no_toc_join_header": (
        " - {alias}（{style}）：「不入目录」与「加入页眉」在标准 Word 目录域（TOC \\o \\u）下冲突"
        "（映射为 Heading 1 必然进入目录）；请改为「加入目录 加入页眉」或「不入目录 不入页眉」",
        " - {style}: `no-toc` and `join-header` conflict under Word's standard TOC field (`TOC \\o \\u`, "
        "where `Heading 1` enters the TOC); use `join-toc join-header` or `no-toc no-header`",
    ),
    # 要求文件里「该写的那一行」的示例。英文一律用 parser 认得的英文词法，
    # 测试里真的过一遍 `parse_format`——教人写出解析不了的行比中文更糟。
    "template.example.table": (
        "表格：居中 三线表 线宽上1磅 线宽底1磅 线宽表头下0.25磅 单元格垂直居中",
        "Table: center three-line border-top 1pt border-bottom 1pt border-header 0.25pt valign-center",
    ),
    "contract.table.format": (
        "表格：居中 三线表 单元格垂直底端 行不跨页",
        "Table: center three-line valign-bottom no-row-split",
    ),
    "contract.table.header_format": (
        "表头：宋体/Times New Roman 五号 加粗 不倾斜 居中 行距1.0倍 段前0磅 段后0磅 首行缩进0字符 跨页重复",
        "Table Header: Times New Roman 10.5pt bold not-italic center line-spacing 1.0 "
        "space-before 0pt space-after 0pt indent 0 repeat-header",
    ),
    "template.example.table_header": (
        "表头：宋体/Times New Roman 五号 加粗 不倾斜 居中 行距1.0倍 段前0磅 段后0磅 首行缩进0字符",
        "Table Header: Times New Roman 10.5pt bold not-italic center line-spacing 1.0 "
        "space-before 0pt space-after 0pt indent 0",
    ),
    "template.example.header": (
        "页眉：宋体/Times New Roman 小五 不加粗 不倾斜 居中 行距1.0倍 段前0磅 段后0磅 首行缩进0字符",
        "Header: Times New Roman 9pt not-bold not-italic center line-spacing 1.0 "
        "space-before 0pt space-after 0pt indent 0",
    ),
    "template.example.footer": (
        "页脚：宋体/Times New Roman 小五 不加粗 不倾斜 居中 行距1.0倍 段前0磅 段后0磅 首行缩进0字符",
        "Footer: Times New Roman 9pt not-bold not-italic center line-spacing 1.0 "
        "space-before 0pt space-after 0pt indent 0",
    ),
    # 字段名
    "template.field.font_name": ("字体", "font"),
    "template.field.font_size": ("字号", "font size"),
    "template.field.alignment": ("对齐方式", "alignment"),
    "template.field.line_spacing": ("行距", "line spacing"),
    "template.field.space_before": ("段前", "space before"),
    "template.field.space_after": ("段后", "space after"),
    "template.field.indent": (
        "缩进（首行缩进/悬挂缩进，不需则填0）",
        "indent (first-line or hanging; write 0 if none)",
    ),
    "template.field.bold": ("加粗状态", "bold setting"),
    "template.field.italic": ("倾斜状态", "italic setting"),
    # 字段该怎么写。英文那栏是**能直接放进样式行**的片段，测试里逐个过 parse_format。
    "template.hint.font_name": (
        '字体（如"宋体"或"Times New Roman"或"宋体/Times New Roman"）',
        "Times New Roman",
    ),
    "template.hint.font_size": ('字号（如"12pt"或"小四"）', "12pt"),
    "template.hint.alignment": (
        '对齐方式（如"居中"/"左对齐"/"右对齐"/"两端对齐"）',
        "center",
    ),
    "template.hint.line_spacing": (
        '行距（"行距2倍" / "行距20磅" / "行距最小值25磅"，不能用0）',
        "line-spacing 1.5",
    ),
    "template.hint.space_before": ('段前（如"段前0磅"，不需段间距填0）', "space-before 0pt"),
    "template.hint.space_after": ('段后（如"段后6磅"，不需段间距填0）', "space-after 6pt"),
    "template.hint.indent": (
        '缩进（正文写"首行缩进2字符"，参考文献写"悬挂缩进0.5英寸"，表格写"首行缩进0字符"）',
        "indent 0",
    ),
    "template.hint.bold": ('加粗状态（如"加粗"或"不加粗"，标题类样式必须显式指定）', "bold"),
    "template.hint.italic": ('倾斜状态（如"倾斜"或"不倾斜"，标题类样式必须显式指定）', "not-italic"),
    # 模板生成过程中的报错
    "template.no_styles_parsed": (
        "未解析到任何样式要求；格式应为「样式名：属性」，"
        "如「一级标题：黑体 三号 加粗 不倾斜 左对齐 行距1.5倍 段前12磅 段后6磅 首行缩进0字符」。",
        "No style declarations were parsed; each line should read `Style: properties`, e.g. "
        "`Heading-1: SimHei 16pt bold not-italic left line-spacing 1.5 space-before 12pt "
        "space-after 6pt indent 0`.",
    ),
    "template.required_missing": (
        "必填样式或必填字段缺失：",
        "Required styles or fields are missing:",
    ),
    "template.base_template_missing": (
        "未找到内置底模 {path}：安装不完整。请重新安装 md-to-word-docx，"
        "或检查包内 resources/ 是否齐全。",
        "Bundled base template not found: {path}. The installation is incomplete; reinstall "
        "md-to-word-docx or check that resources/ in the package is intact.",
    ),
    "template.section_page_number_without_field": (
        "节「{role}」声明了页码，但这一节的页脚（或全局「页脚内容：」）里没有 {{页码}} 域，"
        "页码不会印出来。补上 {{页码}}，或删掉「{role}页码：」这一行。",
        "Section {role!r} declares page numbering, but its footer (or the global `Footer Content:` row) "
        "carries no {{page}} field, so no number reaches the page. Add {{page}}, or drop the "
        "`{role} page-number:` row.",
    ),
    "template.multiple_sections": (
        "模板必须是单节（当前 {count} 节），多节模板的页眉页脚会错位。",
        "The template must have a single section (this one has {count}); "
        "headers and footers would be misaligned.",
    ),
    "template.styleref_unknown": (
        "页眉/页脚域 {{样式标题:{name}}} 指向的样式在模板里不存在。"
        "STYLEREF 只认 Word 样式名（如 Heading 1）。{hint}",
        "The header/footer field {{style-title:{name}}} points to a style that is not in the template. "
        "STYLEREF only accepts Word style names (e.g. Heading 1).{hint}",
    ),
    "template.styleref_alias_hint": (
        "\n  「{name}」是本工具的中文写法，对应 Word 样式名「{cn}」——域里要写后者：{{样式标题:{cn}}}",
        "\n  `{name}` is this tool's Chinese spelling; the Word style name is `{cn}` — "
        "the field must use the latter: {{style-title:{cn}}}",
    ),
    # 这条不带占位符，`{页码}` / `{page}` 都是语法字面量，按原样写
    "template.page_number_without_field": (
        "写了「页码：」，但没有任何页眉/页脚内容带 {页码} 域。"
        "「页码：」只定格式与起始值，把页码画到纸上的是 {页码} 域；"
        "补一行「页脚内容：{页码}」，或删掉「页码：」这一行。",
        "A `Page Number:` row is declared, but no header/footer content carries the {page} field. "
        "`Page Number:` only sets the format and the starting value; what puts the number on paper is "
        "the {page} field. Add a `Footer Content: {page}` row, or drop the `Page Number:` row.",
    ),
    "template.table_style_unsupported": (
        '不支持的表格样式 "{style}"；可用：三线表 / 全网格线 / 顶底线 / 无边框。',
        'Unsupported table style "{style}"; use one of three-line / grid / top-bottom / none.',
    ),
    "template.table_widths_without_lines": (
        "表格样式为「无边框」，不画任何线，不能写线宽（收到 {widths}）；"
        "要保留某条线请改用「三线表」或「顶底线」。",
        'The table style is "none", which draws no lines at all, so widths cannot be set '
        '(got {widths}); to keep a line use "three-line" or "top-bottom".',
    ),
    "template.table_no_inside_line": (
        "表格样式为「{style}」，没有内部横线，不能写「线宽内」；三线表的表头下线请用「线宽表头下」。",
        'The table style is "{style}", which has no inside horizontal lines, so an inside width '
        "cannot be set; for a three-line table use the header-bottom width (`border-header`).",
    ),
    "template.theme_cleanup_failed": (
        "模板已写出，但「styles.xml 主题属性清理」失败，产物不合格：{err}",
        "the template was written, but cleaning the theme attributes in styles.xml failed, "
        "so the result is unusable: {err}",
    ),
    "template.table_style_missing": (
        '表格样式 "Table" 不存在（跳过表格边框和对齐设置）',
        'The "Table" style does not exist (skipping table borders and alignment)',
    ),
    # ── 反推参考 docx（template/extractor.py，控制台入口 md-to-word-template） ──
    # 只翻**给人看的消息**与「需人工确认」清单；草稿正文仍用本工具的（中文）词表写法，
    # 那是 format.txt 的合法语法，不随消息语言变。
    "extractor.undefined_style": (
        "{raw}（样式表里没有定义）",
        "{raw} (not defined in the styles part)",
    ),
    "extractor.note.header_row_failed": (
        "第一行（表头）样式读取失败",
        "the header-row style could not be read",
    ),
    "extractor.note.no_sectpr": (
        "找不到 sectPr，页面设置读不出来",
        "no sectPr found; page setup cannot be read",
    ),
    "extractor.draft.title": (
        "# 由 md-to-word-template 从参考文件读出的草稿，**请核对**",
        "# Draft read by md-to-word-template from the reference file — **please check**",
    ),
    "extractor.draft.source": (
        "# 来源: {name}",
        "# Source: {name}",
    ),
    "extractor.not_docx": (
        "{path} 不是 Word 文档（.docx 是 zip 包）。请传一份 .docx 模板。",
        "{path} is not a Word document (.docx is a zip archive). Pass a .docx template.",
    ),
    "extractor.no_styles": (
        "{path} 里没有 word/styles.xml，读不出样式表。请换一份完整的 .docx。",
        "{path} has no word/styles.xml, so there is no style table to read. Use a complete .docx.",
    ),
    "extractor.own_product": (
        "「{path}」是 md-to-word 导出的成品（或灌过底模的产物），不是学校/期刊下发的原始模板。"
        "反推成品只会读回我们自己写进去的样式；底模里有同名 Heading 1 时还会读错那一条。"
        "请沿用导出时用的 format.txt，或换原始模板反推。",
        "{path} was exported by md-to-word (or is a product with a base template injected), not an "
        "original school/publisher template. Reverse-engineering a product only reads back the styles "
        "we wrote, and a same-named Heading 1 from the base can be read instead. Keep the format.txt "
        "used for the export, or reverse-engineer the original template.",
    ),
    "extractor.cli.description": (
        "从参考 .docx 反推 format.txt 草稿（只读样式；手调的直接格式读不出，表达不了的列在末尾）",
        "Draft a format.txt from a reference .docx (styles only; direct formatting is not read; "
        "inexpressible items are listed)",
    ),
    "extractor.cli.docx": ("参考 .docx 路径", "path to the reference .docx"),
    "extractor.cli.output": ("输出路径（默认打印到 stdout）", "output path (prints to stdout by default)"),
    "extractor.cli.lang": (
        "消息语言：auto=按参考文件语种 / zh / en",
        "Message language: auto (follows the reference file) / zh / en",
    ),
    "extractor.output_is_input": (
        "输出路径就是参考模板本身：{path}\n  继续会毁掉这份 .docx。换一个 .txt 路径。",
        "The output path is the reference template itself: {path}\n"
        "  Continuing would destroy that .docx. Choose a .txt path.",
    ),
    "extractor.write_failed": (
        "写入 {path} 失败：{err}",
        "Could not write {path}: {err}",
    ),
    "extractor.draft_written": (
        "已写出草稿: {path}（样式 {styled} 条，需确认 {notes} 项）",
        "draft written: {path} ({styled} style(s), {notes} item(s) to confirm)",
    ),
    "extractor.notes_header": ("需人工确认", "needs a human check"),
    "extractor.note.font_undefined": (
        "字体未定义（参考文件里这条样式没有设字体，生效值取决于打开它的软件）",
        "font undefined (this style sets none in the reference file; the effective font depends on "
        "the app that opens it)",
    ),
    "extractor.note.sections_differ": (
        "参考文件的各节页眉（或页脚）内容不同，已按最后一节（正文节）取值，其余需人工确认",
        "the sections of the reference file use different headers (or footers); the last section "
        "(the body) was taken and the rest need a manual check",
    ),
    "extractor.note.size_undefined": (
        "字号未定义（参考文件里这条样式没有设字号）",
        "font size undefined (this style sets none in the reference file)",
    ),
    "extractor.note.alignment_unsupported": (
        "对齐方式「{value}」本工具不支持（如分散对齐），已按左对齐处理",
        'alignment "{value}" is not supported by this tool (distributed, for example); '
        "left-aligned was assumed",
    ),
    "extractor.note.table_valign_unknown": (
        "表格垂直对齐「{value}」本工具不支持，已跳过这一项",
        'table cell vertical alignment "{value}" is not supported by this tool; skipped',
    ),
    "extractor.note.line_spacing_default": (
        "行距未显式设置，按单倍（未写 spacing 时的默认，内容更高也不会被裁）",
        "line spacing is not set explicitly, so single is assumed (the default when no spacing is "
        "written; taller content will not be clipped)",
    ),
    "extractor.draft.vocabulary_note": (
        "# 字段名用中文词表（导出侧直接可用），样式名跟随参考文件",
        "# Field names use the Chinese format vocabulary (accepted as-is); style names follow "
        "the reference file.",
    ),
    "extractor.note.no_styles": (
        "参考文件里没有可读的样式（格式可能写在直接格式里）。这份草稿只含页面设置，"
        "不能当完整的要求文件；请手工编写样式行。",
        "The reference file has no readable styles (its formatting may live in direct "
        "formatting). This draft covers page setup only and is not a usable format file; "
        "write the style rows by hand.",
    ),
    "extractor.note.section_roles": (
        "参考文件有 {count} 节；稿件若用 {{{{< section >}}}}，需在格式文件里补"
        "「分节：名字」（这里读到的页眉页脚按正文节取值）。",
        "The reference file has {count} sections; if the manuscript uses "
        "{{{{< section >}}}}, declare `Section: name` rows in the format file "
        "(headers and footers here were read from the body section).",
    ),
    "extractor.note.header_row_prefix": (
        "表头行：{note}",
        "Header row: {note}",
    ),
    "extractor.note.line_unit_converted": (
        "{label}原文件用「行」为单位（{lines:g} 行），已折算为磅，请核对",
        "{label} the reference uses lines ({lines:g}), which was converted to points — please check",
    ),
    "extractor.note.hanging_chars_converted": (
        "悬挂缩进原文件用「字符」为单位，本工具只支持英寸，已换算",
        "the reference gives the hanging indent in characters; this tool only supports inches, "
        "so it was converted",
    ),
    "extractor.note.left_indent_converted": (
        "左缩进原文件用绝对值（磅）而非「字符」，本工具只支持字符，已按字号折算",
        "the reference gives the left indent as an absolute value (points) instead of characters; "
        "this tool only supports characters, so it was derived from the font size",
    ),
    "extractor.note.border_kind_unknown": (
        "下边框样式「{value}」不认识，已按单线处理",
        'bottom border style "{value}" is not recognised; a single line was assumed',
    ),
    "extractor.note.tabs_limited": (
        "用了 {count} 个制表位（{where}）——本工具的 `点线制表位` 只能表达"
        "「右对齐 + 点线 + 落在版心右边界」那一种，其余的草稿里没法表达，"
        "需要在 Word 里手工设",
        "{count} tab stop(s) found ({where}) — this tool's `dot-leader-tab` can only express "
        "right-aligned + dot leader + at the right edge of the text block; the rest cannot be "
        "expressed in the draft and must be set by hand in Word",
    ),
    "extractor.note.table_border_default": (
        "表格边框不是四种标准样式之一，已按三线表处理",
        "the table borders are not one of the four standard styles; a three-line table was assumed",
    ),
    "extractor.note.table_cell_margin_uneven": (
        "表格样式「{name}」的四边单元格内边距不同，格式文件只有一个值，草稿没写",
        'the table style "{name}" uses different cell margins per side; the format '
        "file has only one value, so the draft leaves cell padding out",
    ),
    "extractor.note.table_border_undefined": (
        "参考文件的表格样式「{name}」没有边框定义（表格可能靠直接格式描的）",
        'the table style "{name}" in the reference file defines no borders (the table may be '
        "styled with direct formatting)",
    ),
    "extractor.note.decor_distance_negative": (
        "参考文件的页眉/页脚距边界是负值（{value}cm）——格式文件表达不了负值，"
        "草稿已跳过这一行，需在 Word 里核对",
        "the header/footer distance in the reference file is negative ({value}cm) — the format "
        "file cannot express a negative value; the draft skipped this row, check it in Word",
    ),
    "extractor.note.table_style_undefined": (
        "文档里的表格引用了样式「{names}」，但参考文件里没有它的定义——表格行没读出来，"
        "表格样式可能靠直接格式做的",
        'the tables in the document reference the style "{names}", but the reference file does '
        "not define it, so table rows were not read (the table may be styled with direct "
        "formatting)",
    ),
    "extractor.note.table_no_style": (
        "文档里的表格没有挂样式（边框可能是直接格式描的）——本工具只读样式，"
        "表格行没法读出，需按学校要求自己写",
        "the tables in the document carry no style (their borders may be direct formatting) — "
        "this tool reads styles only, so table rows cannot be read; write them yourself",
    ),
    "extractor.note.table_styles_multiple": (
        "文档里用了不止一种表格样式（{names}）——表格行按「{chosen}」读的，其余的自己核对",
        "the document uses more than one table style ({names}) — table rows were read from "
        '"{chosen}"; check the others yourself',
    ),
    "extractor.note.border_sides_limited": (
        "参考文件里这些样式用了下边框以外的边框：{sides}——本工具的格式文件只能表达"
        "「下边框」，其余几边表达不了，需在 Word 里手工设",
        "these styles use borders other than the bottom one: {sides} — the format file can only "
        "express a bottom border, so the other sides must be set by hand in Word",
    ),
    "extractor.note.shading_not_supported": (
        "参考文件里这些样式用了底纹（段落底色 / 表头灰底）：{names}——本工具不表达底纹，"
        "草稿里没有这一项",
        "these styles use shading (paragraph fill / table-header grey): {names} — this tool does "
        "not express shading, so the draft has no row for it",
    ),
    "extractor.note.decor_drawing": (
        "{where}里有 {count} 处图片或图形（学校 logo、横线等）——这部分没有读出，"
        "草稿里不会出现，需在 Word 里自己补",
        "{where} contains {count} picture(s) or shape(s) (logo, rule line, …); they were not read "
        "and do not appear in the draft — add them by hand in Word",
    ),
    "extractor.note.decor_unsupported_field": (
        "{where}里有本工具不支持的域「{field}」——已按参考文件保存的显示结果保留，"
        "生成模板后不会自动更新，需在 Word 里人工核对",
        "{where} contains an unsupported field ({field}); its saved display result was kept as "
        "plain text, so it will not update in the generated template — check it in Word",
    ),
    "extractor.note.multi_section": (
        "参考文件是 {count} 节的，页面设置只读了**正文节**那一份"
        "（与导出侧同一口径）；前置节（目录/摘要）的页码、页边距没读，需要的话自己补",
        "the reference file has {count} sections; page setup was read from the body section only "
        "(same convention as the export side). Page numbers and margins of the front sections "
        "(TOC/abstract) were not read — add them yourself if needed",
    ),
    "extractor.note.paper_unsupported": (
        "纸张尺寸 {width}×{height}cm 不在本工具的 A4/Letter 之内",
        "paper size {width}×{height}cm is not one of this tool's A4/Letter sizes",
    ),
    "extractor.note.page_number_format_unknown": (
        "页码格式「{value}」不在本工具词表里",
        'page number format "{value}" is not in this tool\'s vocabulary',
    ),
    "extractor.note.doc_grid_skipped": (
        "读到了文档网格（linePitch），但纸张不是 A4/Letter 或缺页边距，"
        "算不出「每页几行」，草稿已跳过这一行",
        "a document grid (linePitch) was found, but the paper is not A4/Letter or margins are "
        "missing, so lines-per-page cannot be computed; the draft skipped this row",
    ),
    "extractor.note.styles_skipped": (
        "参考文件里这些样式**没有定义属性**（字体/字号都没有），草稿已跳过：{names}",
        "these styles define no properties (no font, no size) in the reference file and were "
        "skipped in the draft: {names}",
    ),
    "extractor.note.styles_unmapped": (
        "参考文件里这些样式没映射到本工具词汇（要不要用请自行判断）：{names}",
        "these styles do not map to this tool's vocabulary (decide yourself whether you need "
        "them): {names}",
    ),
    "extractor.note.header_inclusion_unverified": (
        "参考文件使用了「{{样式标题:Heading …}}」动态章名页眉，但缺少本工具元数据（customXml/mdw_meta.xml），"
        "无法从第三方 .docx 自动判定「{name}」是否切换章名页眉；草稿已保守预设为「不入页眉」，"
        "若原模板在该节切换了页眉请改为「加入页眉」",
        "the reference .docx uses a `{{style-title:Heading ...}}` header without tool metadata (`customXml/mdw_meta.xml`), "
        "so header participation for `{name}` could not be verified from OOXML alone; defaulted to `no-header` "
        "— change to `join-header` if that section switches the running header",
    ),
    # ── 导出后对账（audit/inspector.py） ───────────────────────────
    # 类别标签与逐条明细分成两类：pipeline 把明细拼成 `  [类别] 说明`，
    # 两栏都得跟语言走，否则英文稿会看到英文标题下跟着中文行。
    "audit.cat.style": ("样式", "style"),
    "audit.cat.font": ("字体", "font"),
    "audit.cat.font_size": ("字号", "font size"),
    "audit.cat.color": ("颜色", "color"),
    "audit.cat.bold": ("加粗", "bold"),
    "audit.cat.italic": ("倾斜", "italic"),
    "audit.cat.alignment": ("对齐", "alignment"),
    "audit.cat.line_spacing": ("行距", "line spacing"),
    "audit.cat.space_before": ("段前", "space before"),
    "audit.cat.space_after": ("段后", "space after"),
    "audit.cat.indent": ("缩进", "indent"),
    "audit.cat.tabs": ("制表位", "tab stop"),
    "audit.cat.toc": ("目录", "TOC"),
    "audit.cat.header_promote": ("页眉联动", "header linkage"),
    "audit.cat.keep_next": ("同页", "keep with next"),
    "audit.cat.border": ("边框", "border"),
    "audit.cat.latin_font": ("西文字体", "Latin font"),
    "audit.cat.char_spacing": ("字距", "letter spacing"),
    "audit.cat.keep_lines": ("段中不分页", "keep lines together"),
    "audit.cat.page_break_before": ("段前分页", "page break before"),
    "audit.cat.widow_control": ("孤行控制", "widow control"),
    "audit.cat.proofing_lang": ("校对语言", "proofing language"),
    "audit.cat.page_size": ("纸张", "paper size"),
    "audit.cat.page_margin": ("页边距", "page margin"),
    "audit.cat.gutter": ("装订线", "gutter"),
    "audit.cat.doc_grid": ("文档网格", "document grid"),
    "audit.cat.header_distance": ("页眉距边界", "header distance"),
    "audit.cat.footer_distance": ("页脚距边界", "footer distance"),
    "audit.cat.page_number": ("页码", "page number"),
    "audit.cat.title_page": ("首页", "title page"),
    "audit.cat.table": ("表格", "table"),
    "audit.cat.even_odd": ("奇偶页", "odd/even pages"),
    "audit.cat.mirror_margins": ("对称页边距", "mirror margins"),
    "audit.cat.punctuation_compression": ("标点压缩", "punctuation compression"),
    # 页边距的四边（中文说「上边」）
    "audit.side.top": ("上", "top"),
    "audit.side.bottom": ("下", "bottom"),
    "audit.side.left": ("左", "left"),
    "audit.side.right": ("右", "right"),
    # 开关与缺省值
    "audit.flag.on": ("开", "on"),
    "audit.flag.off": ("关", "off"),
    "audit.flag.default_on": ("缺省(开)", "default (on)"),
    # 表格样式名
    "audit.table_style.three-line": ("三线表", "three-line table"),
    "audit.table_style.top-bottom": ("顶底线", "top-and-bottom rules"),
    "audit.table_style.grid": ("全网格线", "full grid"),
    # ── 逐条明细 ──
    "audit.msg.style_missing": (
        "{name}：产物里没有这个样式（要求文件写了，导出后不存在）",
        "{name}: the output has no such style (the format file declares it, but it does "
        "not exist after export)",
    ),
    "audit.msg.font": (
        "{name}：要求 {want}，产物 rFonts={got}",
        "{name}: expected {want}, but the output has rFonts={got}",
    ),
    "audit.msg.font_size": (
        "{name}：要求 {want}(半磅)，产物 {got}",
        "{name}: expected {want} (half-points), but the output is {got}",
    ),
    "audit.msg.color": (
        "{name}：要求颜色 #{want}，产物是 #{got}",
        "{name}: color #{want} was required, but the output is #{got}",
    ),
    "audit.msg.bold_missing": (
        "{name}：要求加粗，产物没加粗（链上 b={src}）",
        "{name}: bold was required, but the output is not bold (chain b={src})",
    ),
    "audit.msg.bold_extra": (
        "{name}：要求不加粗，产物是加粗（b={src}——来自底模或继承，没被显式关闭）",
        "{name}: not-bold was required, but the output is bold (b={src} — inherited from the base "
        "template and never explicitly turned off)",
    ),
    "audit.msg.italic_missing": (
        "{name}：要求斜体，产物没斜体（链上 i={src}）",
        "{name}: italic was required, but the output is not italic (chain i={src})",
    ),
    "audit.msg.italic_extra": (
        "{name}：要求不倾斜，产物是斜体（i={src}）",
        "{name}: not-italic was required, but the output is italic (i={src})",
    ),
    "audit.msg.alignment": (
        "{name}：要求 {want}，产物 {got}",
        "{name}: expected {want}, but the output is {got}",
    ),
    "audit.msg.line_spacing": (
        "{name}：要求 line={want_line}/{want_rule}，产物 line={got_line}/{got_rule}",
        "{name}: expected line={want_line}/{want_rule}, but the output is "
        "line={got_line}/{got_rule}",
    ),
    "audit.msg.twips": (
        "{name}：要求 {want}(twips)，产物 {got}",
        "{name}: expected {want} (twips), but the output is {got}",
    ),
    "audit.msg.first_line_chars": (
        "{name}：要求首行缩进 {indent} 字符，产物 firstLineChars={got}",
        "{name}: expected a first-line indent of {indent} characters, but the output is "
        "firstLineChars={got}",
    ),
    "audit.msg.hanging_chars": (
        "{name}：要求悬挂缩进 {indent} 字符，产物 hangingChars={got}",
        "{name}: expected a hanging indent of {indent} characters, but the output is "
        "hangingChars={got}",
    ),
    "audit.msg.first_line_pt": (
        "{name}：要求首行缩进 {indent} pt(twips={want})，产物 firstLine={got}",
        "{name}: expected a first-line indent of {indent} pt (twips={want}), but the output is "
        "firstLine={got}",
    ),
    "audit.msg.hanging_pt": (
        "{name}：要求悬挂缩进 {indent} pt(twips={want})，产物 hanging={got}",
        "{name}: expected a hanging indent of {indent} pt (twips={want}), but the output is "
        "hanging={got}",
    ),
    "audit.msg.left_indent": (
        "{name}：要求左缩进 {indent} 字符，产物 leftChars={got}",
        "{name}: expected a left indent of {indent} characters, but the output is leftChars={got}",
    ),
    "audit.msg.dot_leader": (
        "{name}：要求点线制表位，产物缺少 right+dot 制表位",
        "{name}: a dot-leader tab stop was required, but the output has no right+dot tab",
    ),
    "audit.msg.join_toc": (
        "{name}：要求加入目录（outlineLvl 0–8），产物 outlineLvl={got}",
        "{name}: the style should join the TOC (outlineLvl 0–8), but the output has outlineLvl={got}",
    ),
    "audit.msg.no_toc": (
        "{name}：要求不入目录（outlineLvl=9），但产物 outlineLvl={got}（会误入目录）",
        "{name}: expected no-toc (outlineLvl=9), but the output has outlineLvl={got} (would enter the TOC)",
    ),
    "audit.msg.join_header_meta": (
        "页眉联动样式集合：要求 {want}，但产物元数据记录为 {got}",
        "header-promoted styles: expected {want}, but the output metadata recorded {got}",
    ),
    "audit.msg.join_header_unpromoted": (
        "{name}：要求加入页眉（映射为 Heading 1），但产物正文仍有 {count} 处保留原样式（STYLEREF 将抓不到它）",
        "expected {name} (`join-header`) paragraphs to be promoted to `Heading 1`, "
        "but the output still has {count} unpromoted paragraph(s)",
    ),
    "audit.msg.keep_next": (
        "{name}：要求与下段同页（keepNext），产物未设置",
        "{name}: keep-with-next (keepNext) was required, but the output does not set it",
    ),
    "audit.msg.bottom_border": (
        "{name}：要求下边框 {want}，产物 {got}",
        "{name}: expected a {want} bottom border, but the output is {got}",
    ),
    "audit.msg.border_width": (
        "{name}：要求下边框粗 {pt}磅(sz={want})，产物 sz={got}",
        "{name}: expected a bottom border width of {pt}pt (sz={want}), but the output is sz={got}",
    ),
    "audit.msg.no_border_residue": (
        "{name}：要求无下边框，产物仍残留 bottom={got}",
        "{name}: no bottom border was required, but the output still has bottom={got}",
    ),
    "audit.msg.latin_font": (
        "{name}：要求全局西文字体 {want}，产物 ascii={got}",
        "{name}: expected the global Latin font {want}, but the output has ascii={got}",
    ),
    "audit.msg.char_spacing": (
        "{name}：要求 {pt}磅(val={want})，产物 {got}",
        "{name}: expected {pt}pt letter spacing (val={want}), but the output is {got}",
    ),
    "audit.msg.para_flag": (
        "{name}：要求{label}（{tag}），产物未设置",
        "{name}: {label} ({tag}) was required, but the output does not set it",
    ),
    "audit.msg.widow_control": (
        "{name}：要求 {flag}（val={val}），产物 {got}",
        "{name}: {flag} was required (val={val}), but the output is {got}",
    ),
    "audit.msg.proofing_lang": (
        "要求 eastAsia={want}，产物 {got}",
        "expected eastAsia={want}, but the output is {got}",
    ),
    "audit.msg.no_sectpr": (
        "产物里没有正文节属性（w:sectPr）：纸张、页边距、装订线、文档网格、页眉页脚距、"
        "页码格式全都无从判断。这份产物不是按常规流程写的，请重新导出或换一份底模",
        "The output has no body-level section properties (w:sectPr): paper size, margins, "
        "gutter, document grid, header/footer distance and page numbering cannot be checked. "
        "This file was not produced by the normal path; re-export it or use another base template",
    ),
    "audit.msg.page_size": (
        "要求 {size}{want}，产物 {got}",
        "expected {size}{want}, but the output is {got}",
    ),
    "audit.msg.page_margin": (
        "{side}边：要求 {want}cm({twips})，产物 {got}",
        "{side} margin: expected {want}cm ({twips} twips), but the output is {got}",
    ),
    "audit.msg.gutter": (
        "要求 {want}cm({twips})，产物 {got}",
        "expected {want}cm ({twips} twips), but the output is {got}",
    ),
    "audit.msg.doc_grid": (
        "要求每页 {lines} 行(linePitch={want})，产物 {got}",
        "expected {lines} lines per page (linePitch={want}), but the output is {got}",
    ),
    "audit.msg.distance": (
        "要求 {want}cm({twips})，产物 {got}",
        "expected {want}cm ({twips} twips), but the output is {got}",
    ),
    "audit.msg.page_number_format": (
        "格式：要求 {want}，产物 {got}",
        "format: expected {want}, but the output is {got}",
    ),
    "audit.msg.page_number_start": (
        "起始：要求 {want}，产物 {got}",
        "start: expected {want}, but the output is {got}",
    ),
    "audit.msg.title_pg_missing": (
        "产物没有 titlePg——「首页页眉/页脚内容」不会生效，首页会带出页眉页脚",
        "the output has no titlePg — the first-page header/footer content will not take effect, "
        "and the first page will carry the normal header/footer",
    ),
    "audit.msg.table_style_missing": (
        "产物里没有 Table 样式（表格边框与对齐无处落）",
        "the output has no Table style (table borders and alignment have nowhere to land)",
    ),
    "audit.msg.table_alignment": (
        "表格对齐：要求 {want}，产物 {got}",
        "table alignment: expected {want}, but the output is {got}",
    ),
    "audit.msg.table_border_side": (
        "{label} {side} 线：要求 sz={want}（{pt}磅），产物 sz={got}",
        "{label} {side} rule: expected sz={want} ({pt}pt), but the output is sz={got}",
    ),
    "audit.msg.table_header_border": (
        "{label}表头下线：要求 sz={want}（{pt}磅），产物 sz={got}",
        "{label} header bottom rule: expected sz={want} ({pt}pt), but the output is sz={got}",
    ),
    "audit.msg.table_border_residue": (
        "无边框表格残留 {side}={got}",
        "the borderless table still has {side}={got}",
    ),
    "audit.msg.table_valign": (
        "单元格垂直对齐：要求 {want}，产物 {got}",
        "cell vertical alignment: expected {want}, but the output is {got}",
    ),
    "audit.msg.table_cell_margin": (
        "单元格内边距{side}：要求 {want}(twips)，产物 {got}",
        "cell margin {side}: expected {want} (twips), but the output is {got}",
    ),
    "audit.msg.table_space_after": (
        "表后间距：要求 {want} 磅，表格之后没有对应高度的空段落",
        "space after table: expected {want} pt, but no empty paragraph of that "
        "height follows the table",
    ),
    "audit.msg.no_row_split": (
        "要求了「行不跨页」，产物里有表格行没写 cantSplit",
        "row splitting was disallowed, but some table rows lack cantSplit",
    ),
    "audit.msg.repeat_header": (
        "要求表头跨页重复（tblHeader），产物没有",
        "the header row should repeat across pages (tblHeader), but the output has none",
    ),
    "audit.msg.even_headers_missing": (
        "要求了偶数页页眉/页脚，但产物没开「奇偶页不同」",
        "even-page headers/footers are required, but the output does not enable "
        "different odd and even pages",
    ),
    # 对账脚本自己的命令行（`python -m md_to_word.audit.inspector`）
    "audit.cli.description": (
        "导出后抽查：产物 docx ↔ 格式要求文件",
        "Post-export audit: the output .docx vs. the format file",
    ),
    "audit.cli.docx": ("导出的产物 .docx", "the exported .docx"),
    "audit.cli.format": ("生成模板用的格式文件", "format file the template came from"),
    "audit.cli.quiet": ("只报结论，不逐条列", "report the verdict only, without the item list"),
    "audit.cli.lang": ("消息语言：auto=按要求文件语种 / zh / en", "Message language: auto / zh / en"),
    "audit.cli.file_missing": ("错误: 文件不存在 {path}", "error: file not found: {path}"),
    "audit.cli.not_a_docx": (
        "错误: 产物不是可解析的 docx（{err}）",
        "error: the output is not a readable .docx ({err})",
    ),
    "audit.cli.pass": (
        "✓ 导出后抽查通过：{docx} 与 {req} 逐条对上",
        "✓ Post-export audit passed: {docx} matches {req} item by item",
    ),
    "audit.cli.fail": (
        "⚠ 导出后抽查发现 {count} 处不符（{docx} ↔ {req}）：",
        "⚠ Post-export audit found {count} mismatch(es) ({docx} ↔ {req}):",
    ),
    "audit.msg.even_reference_missing": (
        "产物开了「奇偶页不同」但没有任何 even 页眉/页脚引用",
        "the output enables different odd and even pages but has no even header/footer reference",
    ),
    "audit.msg.mirror_margins": (
        "要求 {want}，产物 {got}",
        "expected {want}, but the output is {got}",
    ),
    "audit.msg.punctuation_compression": (
        "要求 {want}，产物 {got}",
        "expected {want}, but the output is {got}",
    ),
    # ── 导前预检门禁 ────────────────────────────────────────────────
    # 行号前缀与方括号里的小标签各自成条：同一个「行 N [标签]: 说明」外壳被十几道门禁
    # 复用，标签也只翻一次，改口径时不会漏掉某一道。
    "gate.line": ("行 {line} [{tag}]: {why}", "Line {line} [{tag}]: {why}"),
    "gate.line_item": ("行 {line}", "line {line}"),
    "gate.line_grouped": (
        "「{tag}」{count} 处（行 {lines}）：{why}",
        "{count} × [{tag}] (lines {lines}): {why}",
    ),
    "gate.line_more": (" 等 {count} 处", " and {count} more"),
    "gate.list_sep": ("、", ", "),
    # 方括号里的标签
    "gate.tag.citation_key": ("引文 key 缺失", "citation key missing"),
    "gate.tag.citation_syntax": ("引文写法", "citation syntax"),
    "gate.tag.crossref_syntax": ("交叉引用写法", "cross-reference syntax"),
    "gate.tag.unsupported_syntax": ("写法不支持", "unsupported syntax"),
    "gate.tag.block_marker": ("块级标记写法", "block marker syntax"),
    "gate.tag.unknown_shortcode": ("未知短代码", "unknown shortcode"),
    "gate.tag.section_marker": ("分节标记", "section marker"),
    "gate.tag.heading": ("标题/分级", "heading level"),
    "gate.tag.list_depth": ("列表层级", "list depth"),
    "gate.tag.crossref": ("交叉引用缺失目标", "cross-reference target missing"),
    "gate.tag.table": ("表格格式异常", "malformed table"),
    "gate.tag.caption_adjacency": ("图表题注邻近性", "caption adjacency"),
    "gate.tag.soft_wrap": ("折行段落", "wrapped paragraph"),
    "gate.tag.literal_asterisk": ("星号未解析", "asterisk not parsed"),
    "gate.tag.math_comment": ("公式里的百分号", "percent sign inside math"),
    "gate.math.comment": (
        "公式里的 `%` 是 LaTeX 的注释起始符，它**后面整段内容都会被丢掉**（「{snippet}」）："
        "字面百分号写成 `\\%`",
        "`%` starts a LaTeX comment inside math, so **everything after it is dropped** "
        '("{snippet}"): write a literal percent as `\\%`',
    ),
    "gate.tag.equation_brace": ("公式括号不配对", "unbalanced equation braces"),
    "gate.equation.brace": (
        "公式里的花括号不配对（「{snippet}」）：转换器不会报错，只会静默丢掉内容"
        "（如 `\\frac{{a}}{{b` 只剩 `ab`）。补上缺失的 `}}` 后重新导出。",
        "the braces in this equation do not pair up (\"{snippet}\"); the converter reports nothing "
        "and silently drops content (e.g. `\\frac{{a}}{{b` renders as `ab`). Add the missing `}}`.",
    ),
    "gate.tag.equation_number": ("公式编号", "equation number"),
    "gate.tag.style_missing": ("结构样式缺失", "missing structural style"),
    "gate.tag.style_line": ("段落样式", "paragraph style"),
    "gate.tag.caption_image": ("图片题注", "image caption"),
    # 短代码名（块级标记的提示里要点名是哪一个）
    "gate.marker.pagebreak": ("分页", "pagebreak"),
    "gate.marker.toc": ("目录", "toc"),
    "gate.marker.section": ("分节", "section"),
    # ── 稿件与要求文件本身 ──
    "gate.manuscript.empty": (
        "稿件里没有正文内容：{path}\n  确认文件没指错，且正文没有被 HTML 注释整段包住。",
        "The manuscript has no body content: {path}\n"
        "  Check that you pointed at the right file and that the body is not entirely inside HTML comments.",
    ),
    "gate.manuscript.missing": ("稿件文件不存在: {path}", "Manuscript file not found: {path}"),
    "gate.manuscript.unreadable": ("无法读取稿件 {path}: {err}", "Cannot read the manuscript {path}: {err}"),
    "gate.format.missing": ("格式文件不存在: {path}", "Format file not found: {path}"),
    "gate.format.parse_failed": (
        "格式文件解析失败（{path}）: {err}",
        "Could not parse the format file ({path}): {err}",
    ),
    "gate.yaml.parse_failed": ("YAML frontmatter 解析失败: {err}", "Could not parse the YAML frontmatter: {err}"),
    "gate.yaml.duplicate_key": (
        "行 {line}: YAML 键 `{key}` 重复（前一次在第 {first} 行）；请只保留一条配置，工具不会猜用哪一条。",
        "Line {line}: YAML key `{key}` is duplicated (first at line {first}); keep one declaration — the tool will not guess which to use.",
    ),
    "gate.yaml.bool_type": (
        "`{key}` 只接受 YAML 真布尔 true/false，这里写的是 {value!r}",
        "`{key}` accepts a YAML boolean true/false, but got {value!r}",
    ),
    "gate.yaml.bool_string": (
        "YAML 的 `{key}` 写成了字符串 {value!r} 而不是布尔值；"
        "请改写为不带引号的 true/false。",
        "`{key}` in YAML is a string ({value!r}), not a boolean; "
        "write true/false without quotes.",
    ),
    "gate.yaml.not_mapping": (
        "YAML frontmatter 必须是一组「键: 值」，现在解析出来的是 {kind}。",
        "The YAML frontmatter must be a mapping of `key: value` pairs; it parsed as {kind}.",
    ),
    "gate.bib.handwritten": (
        "行 {line}: 参考文献标题之后有 {count} 条手写条目。本工具不排版手写列表："
        "没有 bibliography 时它们按正文样式排，有 bibliography 时生成的列表会和它们并存。"
        "请改用 `.bib` 或 CSL-JSON 文献库。",
        "Line {line}: {count} hand-written entries follow the references title. Hand-written "
        "lists are not typeset: without `bibliography:` they use body styles, and with it the "
        "generated list will sit next to them. Use a `.bib` or CSL-JSON bibliography instead.",
    ),
    "gate.bib.missing": ("文献库不存在: {path}", "Bibliography file not found: {path}"),
    "gate.bib.literal_polyphonic": (
        "文献 `{key}` 的作者「{author}」为未拆分文本（literal），开头命中多音姓氏「{surname}」，"
        "拼音排序将按常规词读音处理；若是个人姓名，请在 CSL-JSON 中拆分 `family`/`given` "
        "或在 `.bib` 中写成「{surname}, …」；若是机构名可忽略。",
        "Entry `{key}` author \"{author}\" is an unsplit literal starting with polyphonic "
        "surname \"{surname}\", so pinyin sorting uses the default text reading. If this is "
        "a person, split `family`/`given` in CSL-JSON or write \"{surname}, …\" in `.bib`; "
        "ignore if it is an organization.",
    ),
    "gate.csl.not_builtin": (
        "`csl:` 只接受内置 CSL 的精确文件名（如 apa.csl），当前值「{path}」不是内置样式。"
        "外部或自定义 CSL 文件不受支持；可用样式见 `md-to-word --contract --json` 的 csl_styles。",
        "`csl:` accepts only the exact file name of a built-in CSL style (for example apa.csl); "
        "{path} is not built in. External or custom CSL files are not supported; list the "
        "available styles with `md-to-word --contract --json` (csl_styles).",
    ),
    "gate.csl.unsupported": (
        "CSL 样式使用了本工具未实现的构造：{feature}（{path}）。请换用受支持的样式，"
        "或去掉该构造；不会静默少印内容。",
        "the CSL style uses a construct this tool does not implement: {feature} ({path}). "
        "Use a supported style or remove that construct; the export will not silently drop content.",
    ),
    "gate.csl.parse_failed": (
        "CSL 样式文件无法解析：{err}（{path}）。请检查文件是否完整、编码是否正确。",
        "the CSL style could not be parsed: {err} ({path}). "
        "Check that the file is complete and correctly encoded.",
    ),
    # YAML 里写了内容性字段：引擎只认正文的样式行，位置由作者定
    "gate.yaml.key_unused": (
        "YAML 的 `{key}` 不参与排版（YAML 管不住位置），正文要写成：{form}。"
        "请把内容移到正文，或删掉这个键。",
        "`{key}` in YAML is not typeset (YAML cannot carry position); write it in the body as: {form}. "
        "Move the content into the body, or drop the key.",
    ),
    "gate.yaml.form.title": ("`%% 文档标题 标题文字`", "`%% Title Your title`"),
    "gate.yaml.form.subtitle": ("`%% 副标题 副标题文字`", "`%% Subtitle Your subtitle`"),
    "gate.yaml.form.author": ("`%% 作者 姓名`（多位作者各写一行）", "`%% Author Name` (one line per author)"),
    "gate.yaml.form.date": ("`%% 日期 2026 年 1 月`", "`%% Date January 2026`"),
    "gate.yaml.form.abstract": (
        "`%% 摘要标题 摘要` + 每段一行 `%% 摘要 正文…`",
        "`%% Abstract-Title Abstract` + one line per paragraph `%% Abstract Text...`",
    ),
    "gate.yaml.form.keywords": ("一行 `%% 关键词 词一；词二`", "one line `%% Keywords word one; word two`"),
    "gate.yaml.form.reference_section_title": (
        "一行 `%% 参考文献标题 参考文献`",
        "one line `%% References-Title References`",
    ),
    # ── 文献与交叉引用 ──
    "gate.crossref.not_mapping": (
        "`crossref:` 必须是映射（缩进写 `eq-prefix` / `chapters`），这里写的是 {kind}",
        "`crossref:` must be a mapping (indent `eq-prefix` / `chapters`), but got {kind}",
    ),
    "gate.crossref.unknown": (
        "`crossref:` 里只认 `eq-prefix` 与 `chapters`，不认识「{keys}」",
        "`crossref:` accepts only `eq-prefix` and `chapters`; unknown key(s): {keys}",
    ),
    "gate.csl.default": (
        "未写 csl:，按默认样式排版：{name}（简体中文稿 GB/T 7714，繁体与英文稿 APA）。",
        "No csl: given; using the default style: {name} (GB/T 7714 for Simplified Chinese, APA for Traditional Chinese and English).",
    ),
    "gate.bib.empty": (
        "文献库 {name} 里一条条目都没有，但正文有 {count} 处引用",
        "The bibliography file {name} has no entries, yet the body cites {count} place(s)",
    ),
    "gate.citation.unknown_key": (
        "引用了 {key}，但文献库里没有这个条目",
        "cited {key}, but the bibliography has no such entry",
    ),
    "gate.citation.bracketed_crossref": (
        "「[@{key}]」是引文写法，交叉引用不加方括号：改成「@{key}」，否则会被当成一条文献去查",
        "`[@{key}]` is citation syntax; cross-references take no brackets — write `@{key}`",
    ),
    "gate.citation.syntax": (
        "括号引文「{snippet}」写法不受支持：分号分隔的每一项只能有一个 @key，"
        "可带前缀和逗号后的定位符（如 [see @a]、[@a, p. 33]）；多写的文字不会被自动猜测",
        "Unsupported bracketed citation `{snippet}`: each semicolon-separated item must contain "
        "exactly one @key, with an optional prefix and comma locator (e.g. [see @a], "
        "[@a, p. 33]); unparsed text is rejected instead of guessed",
    ),
    "pipeline.citation_failed": (
        "引用没能渲染：{reason}\n"
        "  通常是有 key 在文献库里找不到，或引用写成了「[@eq-…]」这种方括号交叉引用。",
        "citation rendering failed: {reason}\n"
        "  Usually a key missing from the bibliography, or a bracketed cross-reference "
        "(`[@eq-...]`), which is citation syntax.",
    ),
    "gate.key.cjk_swallowed": (
        "——`@` 后面要留一个空格或标点：紧跟着的汉字会被并进 key 里",
        " — leave a space or punctuation after `@`; the Chinese characters that follow "
        "were swallowed into the key",
    ),
    "gate.citation.no_bibliography": (
        "正文有 {count} 处 `[@key]` 引用语法，但稿件未声明 `bibliography:`（{shown}）；"
        "不处理会把这几个字符原样印进 docx。文献表只能由文献库生成"
        "（支持 .bib 与 CSL-JSON）：在 YAML 里加 `bibliography: refs.bib`（配合 `csl:` 选样式），"
        "若只是想展示语法字面量，用反引号包起来",
        "The body has {count} `[@key]` citation(s) but the manuscript declares no `bibliography:` ({shown}); "
        "left as is, those characters are printed into the docx verbatim. Reference lists come only from "
        "a bibliography file (.bib or CSL-JSON): add `bibliography: refs.bib` to the YAML (with `csl:` "
        "to pick a style); to show the syntax literally, wrap it in backticks",
    ),
    "gate.crossref.undefined": (
        "引用了 {key}，但稿子里没有 {{#{key}}} 这个标签定义",
        "referenced {key}, but the manuscript defines no {{#{key}}} label",
    ),
    "gate.bib.title_missing": (
        "有 bibliography，但正文没有 `%% 参考文献标题` 这一行：文献条目无处安放"
        "（不会自动排到文末）。请在文献应出现的位置补这一行",
        "bibliography is declared, but the body has no `%% References-Title` line: "
        "the bibliography has nowhere to go (it is not appended at the end). "
        "Add the line where the references should appear",
    ),
    # ── 公式编号 ──
    "spec.line.equation_format": ("公式编号格式", "Equation Number Format"),
    "spec.line.appendix_equation_format": (
        "附录公式编号格式",
        "Appendix Equation Number Format",
    ),
    "gate.doc_grid.unreachable": (
        "「文档网格：每页{want}行」做不到：按正文的字号与行距，版心最多放 {limit} 行。"
        "Word 会把行高向上取整到网格整数倍，实际行数反而比不声明网格更少。"
        "要么把行距调小，要么把这个行数改成 {limit} 以内",
        "The requested document grid ({want} lines per page) is unreachable: with the body font size and line "
        "spacing the text block holds at most {limit} lines. Word rounds the line height up to whole "
        "grid units, so the result is worse than declaring no grid at all. Either reduce the line "
        "spacing or set this to {limit} or fewer",
    ),
    "gate.equation.chapters": (
        "要求文件的「{name}」是 {fmt}，里面有 {{c}}（章号），"
        "但稿件 YAML 的 crossref 下没有 chapters: true。二选一："
        "在 `crossref:` 下加 `chapters: true`，或把格式改成不含 {{c}} 的写法（如 （{{n}}））",
        "The {name} line in the format file is {fmt}, which contains "
        "{{c}} (chapter number), but the manuscript YAML has no chapters: true under crossref. Either add "
        "`chapters: true` under `crossref:`, or change the format to one without {{c}} (e.g. ({{n}}))",
    ),
    "gate.latex.tag": (
        "发现 `\\tag{{}}`，这不是本工具的编号写法，整条公式会退化成字面文本（{snippet}）；"
        "删掉 `\\tag{{X}}`，改写成 `$$…$$ {{#eq-标签}}`，编号由 crossref 生成",
        "found `\\tag{{}}`, which is not how this tool numbers equations: the whole equation degrades to "
        "literal text ({snippet}). Delete `\\tag{{X}}` and write `$$...$$ {{#eq-label}}` instead; the number "
        "is generated by crossref",
    ),
    # ── 图片与表格 ──
    "gate.image.remote": (
        "行 {line}: 远程图片不支持（{path}），请先下载到稿件目录再引用",
        "line {line}: remote images are not supported ({path}); download it next to the "
        "manuscript and reference it locally",
    ),
    "gate.bib.single_path": (
        "`bibliography:` 只接受一个路径字符串（如 `bibliography: references.bib`）",
        "`bibliography:` accepts a single path string (e.g. `bibliography: references.bib`)",
    ),
    "gate.image.missing": (
        "行 {line}: 图片文件不存在「{path}」",
        "Line {line}: image file not found: {path}",
    ),
    "gate.image.unsupported": (
        "行 {line}: 图片是 {ext} 格式，Word 的内联图片只接受 PNG/JPEG/GIF/BMP/TIFF，"
        "导出会在这里中断。另存为 PNG 后再引用；PDF 也可以直接引用，导出时会按 300 dpi 转成位图",
        "Line {line}: the image is {ext}, and Word's inline pictures accept only PNG, JPEG, GIF, BMP "
        "or TIFF, so the export would stop here. Save it as PNG first, or reference a PDF directly "
        "(PDF figures are rasterised at 300 dpi during export)",
    ),
    "common.no_suffix": ("无扩展名", "no extension"),
    "common.none": ("（无）", "(none)"),
    "base.common.unset": ("未设置", "unset"),
    "base.common.on": ("开", "on"),
    "base.common.off": ("关", "off"),
    "base.common.empty": ("（空）", "(empty)"),
    "base.cut.spot": ("  第 {section} 节：{text}…", "  section {section}: {text}…"),
    "base.verify.rel_wrong_type": (
        "{member} 里的 <{tag}> 指向的 {rid} 是另一种关系，不是它要的那种",
        "<{tag}> in {member} points to {rid}, which is a different kind of relationship.",
    ),
    "base.inspect.suffix": (
        "只收 .docx，不收 {suffix}。请在 Word 里另存为 .docx（旧版 .doc 也是）；"
        "带宏的文档（vbaProject.bin）不处理",
        "Only .docx is accepted; {suffix} files are refused. Save it as .docx in Word first "
        "(older .doc included); macro documents (vbaProject.bin) are not handled.",
    ),
    "base.inspect.unreadable": (
        "打不开这个 .docx（不是有效的 Word 文件）",
        "This .docx cannot be opened (it is not a valid Word file).",
    ),
    "base.inspect.encrypted": (
        "打不开这个 .docx：它像是设置了打开密码的文档，或旧版 .doc。"
        "请先在 Word 里解密并另存为 .docx。",
        "This .docx cannot be opened: it looks like a password-protected document or an older "
        ".doc. Decrypt it in Word and save it as .docx first.",
    ),
    "base.inspect.macro": (
        "这是带宏的文档（vbaProject.bin），改不了也不该改",
        "This document carries macros (vbaProject.bin); it cannot be rewritten and should not be.",
    ),
    "base.inspect.dangling": (
        "包里的关系指向不存在的部件（{first}），这份文件本身是坏的",
        "A relationship points to a missing part ({first}); the file itself is broken.",
    ),
    "base.inspect.not_enough_sections": (
        "文件里只有 {count} 节，切不出前 {need} 节做前置件",
        "The file has only {count} section(s), so {need} front-matter sections cannot be kept.",
    ),
    "base.inspect.single_section": (
        "这份模板只有 1 节（用分页符分页），按节切不开。"
        "改用 --keep-until 某段文字：工具会在那一段之后插入分节符再灌入；"
        "或者换一份用分节符把前置件单独分开的模板",
        "This template has a single section (it pages with manual breaks), so it cannot be cut by "
        "section. Use --keep-until <text>: a section break is inserted after that paragraph; or use "
        "a template that separates the front matter with a section break.",
    ),
    "base.inspect.all_sections": (
        "前 {need} 节已经是整份文件，切完没有正文节可换。少留一节，或者换一份带正文的模板",
        "The first {need} sections are the whole file, leaving no body section to replace. "
        "Keep one section fewer, or use a template that has a body.",
    ),
    "base.inspect.toc_first": (
        "底模的目录就在第 1 节，没有能保留的前置件——先把目录挪到正文之后再来",
        "The base's contents page is in section 1, leaving no front matter to keep; move the TOC "
        "after the body first.",
    ),
    "base.inspect.toc_section": (
        "底模第 {toc} 节是目录。目录由你的稿件生成（{{{{< toc >}}}}），模板那份留着只会印出"
        "模板作者的条目——最多保留前 {limit} 节",
        "Section {toc} of the base is its contents page. The manuscript generates the TOC "
        "({{{{< toc >}}}}); keeping the template's copy would print its own entries, so at most "
        "{limit} sections can be kept.",
    ),
    "base.inspect.no_trailing_sectpr": (
        "这份模板的末节分节符不在正文末尾（挂在段落上），注入时切不开正文节。"
        "请用 Word「另存为」一次再试，或换一份模板",
        "The base's final section break is not at the end of the body (it hangs on a paragraph), so "
        "the body cannot be cut. Save it once from Word and try again, or use another template.",
    ),
    "base.inspect.altchunk": (
        "含有 altChunk（外部文档块），合并后内容会错位",
        "It contains an altChunk (external document block), which would shift content when merged.",
    ),
    "base.inspect.revisions": (
        "文件里有修订痕迹，封面可能显示为“修订状态”，提交前请在 Word 里接受修订",
        "The file carries tracked changes; the front matter may show them as revisions. Accept them "
        "in Word before submitting.",
    ),
    "base.inspect.protection": (
        "底模开着文档保护，产物也带着它——导出后在 Word 里「限制编辑 → 停止保护」再改",
        "The base has document protection and the result keeps it — stop protection in Word "
        "(Review → Restrict Editing) before editing.",
    ),
    "base.inspect.comments": (
        "文件里有批注，封面会带批注气泡，提交前请删除",
        "The file has comments; the front matter will show their balloons. Delete them before "
        "submitting.",
    ),
    "base.inspect.external": (
        "前置件里有 {count} 个外部链接，会原样保留",
        "The front matter has {count} external link(s); they are kept as they are.",
    ),
    "base.settings.proofing": (
        "校对语言没搬进底模：要求 {want}，产物 {got}",
        "The proofing language did not carry into the base: expected {want}, got {got}.",
    ),
    "base.settings.option": (
        "{label}没搬进底模：要求 {want}，产物 {got}",
        "{label} did not carry into the base: expected {want}, got {got}.",
    ),
    "base.settings.punctuation_mismatch": (
        "底模的标点压缩是「{base}」，格式文件是「{format}」。标点压缩是文档级设置，"
        "改它会同时改前置件的断行；请把格式文件改成与底模一致，或换一份底模。",
        "The base uses punctuation compression \"{base}\", the format file uses \"{format}\". "
        "This is document-wide: changing it also changes line breaks in the front matter. "
        "Make the format file match the base, or use another base.",
    ),
    "base.settings.mirror_mismatch": (
        "底模的对称页边距是「{base}」，格式文件是「{format}」。这是文档级设置，"
        "改它会同时移动前置件的偶数页；请把格式文件改成与底模一致，或换一份底模。",
        "The base has mirror margins \"{base}\", the format file has \"{format}\". This is "
        "document-wide: changing it also moves even pages in the front matter. Make the format "
        "file match the base, or use another base.",
    ),
    "base.settings.even_mismatch": (
        "底模的奇偶页页眉/页脚设置是「{base}」，格式文件是「{format}」。这是文档级设置，"
        "改它会让前置件或正文的偶数页页眉/页脚对不上；请把格式文件改成与底模一致，或换一份底模。",
        "The base's odd/even header setting is \"{base}\", the format file's is \"{format}\". "
        "This is document-wide: changing it breaks even-page headers/footers in the front matter "
        "or body. Make the format file match the base, or use another base.",
    ),
    "base.compat_mismatch": (
        "底模的 Word 兼容模式是 {base}，本工具排出的正文是 {body}。兼容模式是文档级设置，"
        "没法只给正文换：留着 {base}，正文分页会和单独导出不同；换成 {body}，封面位置会变。"
        "请用 Word 打开底模，走「文件 > 信息 > 转换」转换到当前格式（普通保存不会升级）；"
        "转换可能重排封面，转换后请重新检查切点。",
        "The base uses Word compatibility mode {base}, while the body is laid out in mode {body}. "
        "Compatibility mode is document-wide: keeping {base} changes body pagination versus a "
        "standalone export; switching to {body} shifts the cover. Open the base in Word and use "
        "File > Info > Convert (a normal save does not upgrade it); conversion may reflow the "
        "cover, so re-check the cut point afterwards.",
    ),
    "base.compat_unknown": (
        "底模没有写 Word 兼容模式（读到 {base}，正文是 {body}），没法判断它和正文是否同一套排版。"
        "请用 Word 打开底模，走「文件 > 信息 > 转换」转换到当前格式后再试。",
        "The base does not declare a Word compatibility mode (base {base}, body {body}), so there "
        "is no way to tell whether it lays out like the body. Open the base in Word and use "
        "File > Info > Convert, then try again.",
    ),
    "base.settings.label.punctuation": ("标点压缩", "Punctuation compression"),
    "base.settings.label.mirror": ("对称页边距", "Mirror margins"),
    "base.settings.label.even": ("奇偶页页眉/页脚", "Odd/even headers"),
    "base.verify.unreadable": ("打不开文件：{err}", "The file cannot be opened: {err}"),
    "base.verify.node_count": (
        "前置件的节点数变了：原件 {want}，产物 {got}",
        "The front matter's node count changed: {want} in the original, {got} in the result.",
    ),
    "base.verify.node_changed": (
        "前置件第 {index} 个节点被改动了",
        "Node {index} of the front matter was modified.",
    ),
    "base.verify.last_sectpr": (
        "前置件最后一节的分节属性被改动了",
        "The last section's properties in the front matter were modified.",
    ),
    "base.verify.style_missing": (
        "产物里丢了原件样式 {style}",
        "The result lost the original style {style}.",
    ),
    "base.verify.style_changed": (
        "原件样式 {style} 的定义被改动了",
        "The definition of the original style {style} was modified.",
    ),
    "base.verify.style_duplicate_name": (
        "样式名重复：{name}（Word 会挑错定义）",
        "Duplicate style name: {name} (Word may pick the wrong definition).",
    ),
    "base.verify.style_duplicate_default": (
        "同一类型有两个默认样式：{kind}",
        "Two default styles of the same type: {kind}.",
    ),
    "base.verify.numbering_missing": ("产物里丢了 numbering.xml", "The result lost numbering.xml."),
    "base.verify.numbering_def_missing": (
        "原件的编号定义 {id} 丢了",
        "The original numbering definition {id} is missing.",
    ),
    "base.verify.theme_changed": ("主题部件被改动了", "The theme part was modified."),
    "base.verify.document_unparsable": ("document.xml 解析不了", "document.xml cannot be parsed."),
    "base.verify.notes_part_missing": (
        "有 {ref} 却没有 {part}",
        "There is a {ref} but no {part}.",
    ),
    "base.verify.footnote_missing": (
        "脚注引用指向不存在的脚注：{ids}",
        "Footnote references point to missing footnotes: {ids}.",
    ),
    "base.verify.rel_missing": (
        "{member} 里的 <{tag}> 指向不存在的 {rid}，Word 会判文件损坏",
        "<{tag}> in {member} points to missing {rid}; Word will treat the file as corrupted.",
    ),
    "base.verify.style_ref_missing": (
        "{member} 引用了不存在的样式「{style}」",
        "{member} references a missing style {style!r}.",
    ),
    "base.verify.no_body": ("document.xml 里没有 body", "document.xml has no body."),
    "base.verify.last_not_sectpr": (
        "body 的最后一个元素不是 sectPr",
        "The last element of the body is not sectPr.",
    ),
    "base.verify.multiple_body_sectpr": ("body 层有多个 sectPr", "The body has more than one sectPr."),
    "base.verify.prefix": ("结构验真没通过：{why}", "Structure verification failed: {why}"),
    "base.layout.need_word": (
        "需要本机 Microsoft Word 才能验真（{why}）；验不了就不产出文件",
        "Verifying the layout needs Microsoft Word on this machine ({why}); without it no file is written.",
    ),
    "base.layout.word_failed": (
        "Word 打不开 {name}：{reason}",
        "Word cannot open {name}: {reason}.",
    ),
    "base.layout.anchors_in_front": (
        "正文前几句话在底模的前置件里也出现过（模板里常带示例目录），"
        "没法用它定位正文从哪一页开始。请人工核对前置件页数",
        "The body's opening sentences also appear in the base's front matter (templates often carry "
        "a sample contents page), so the page where the body starts cannot be located. Check the "
        "front-matter page count by hand.",
    ),
    "base.layout.anchor_missing": (
        "产物里找不到正文首句「{text}」，没法定位前置件到哪一页",
        "The body's opening {text!r} is not found in the result, so the front-matter pages cannot "
        "be located.",
    ),
    "base.layout.zero_pages": (
        "前置件在产物里只有 0 页，说明切点不对",
        "The front matter takes 0 pages in the result, so the cut point is wrong.",
    ),
    "base.layout.page_words": (
        "第 {page} 页对不上：原件 {want} 个词，产物 {got} 个",
        "Page {page} does not match: {want} words in the original, {got} in the result.",
    ),
    "base.layout.extra_blank": (
        "第 {page} 页在原始底模里有内容，产物里却是空白页：切点后多插了一页。"
        "请检查切点附近的分页符/分节符，或把切点移到这一页的最后一行。",
        "Page {page} has content in the original base but is blank in the result: an extra "
        "page was inserted after the cut. Check the page/section breaks near the cut, or move "
        "the cut to the last line of that page.",
    ),
    "base.layout.extra_page": (
        "产物前置件比原始底模多出第 {page} 页：切点后多插了一页。",
        "The result's front matter has an extra page {page} that the original base does not.",
    ),
    "base.layout.page_position": (
        "第 {page} 页位置对不上：「{word}」",
        "Page {page} does not match at {word!r}.",
    ),
    "base.cut.too_few_sections": ("切不出前 {keep} 节", "Cannot keep {keep} sections."),
    "base.note.retained": (
        "前置件已保留；切点之后的内容**不会保留**，第一段是「{head}」。"
        "如果这段仍属于前置件，请换一段更靠后的文字作切点。",
        "The front matter is kept; everything after the cut is **not kept**, "
        "starting with {head!r}. If that paragraph still belongs to the front matter, "
        "choose a later phrase as the cut point.",
    ),
    "base.note.layout_skipped_markup": (
        "底模带批注或修订标记：它们会改变 Word 排版的占位，逐页比对不可靠，"
        "已跳过版面验真；请在 Word 里人工核对封面。",
        "The base carries comments or tracked changes; they shift Word's layout, so page-by-page "
        "comparison is unreliable and layout verification was skipped. Check the cover in Word.",
    ),
    "base.note.layout_skipped": (
        "这台机器没有 Microsoft Word，只做了结构验真（封面内容逐节点一致）；"
        "版面请自己用 Word 打开对照原件看一遍",
        "This machine has no Microsoft Word, so only the structure was verified (front matter "
        "identical node by node); open both files in Word to compare the layout.",
    ),
    "base.cut.no_paragraph": (
        "在底模的正文段落里找不到「{text}」：这段文字可能只在表格、页眉或脚注里；"
        "全半角与大小写已归一，繁简需一致。换一段正文里的文字。",
        "The text {text!r} does not appear in any body paragraph of the base (it may only be in a "
        "table, header or footnote). Full-width/half-width and case are normalised; Traditional "
        "and Simplified must match. Pick a phrase from the body text.",
    ),
    "base.cut.ambiguous": (
        "「{text}」出现在 {count} 个段落里，切点不唯一：\n{spots}\n换一段更独特的文字。",
        "{text!r} appears in {count} paragraphs, so the cut point is ambiguous:\n{spots}\n"
        "Pick a more distinctive phrase.",
    ),
    "base.cut.no_trailing_sectpr": (
        "底模正文末尾没有分节符，无法复制出前置件那一节的页面设置。请用 Word「另存为」一次再试。",
        "The base has no trailing section break, so the front matter's page setup cannot be "
        "copied. Save it once from Word and try again.",
    ),
    "base.cut.toc_hit": (
        "「{text}」是底模的目录（或目录条目）。切点要写在目录之前，"
        "例如封面/声明页最后一段的文字；目录由稿件自己用 {{{{< toc >}}}} 生成。",
        "{text!r} is the base's contents page (or one of its entries). Put the cut point before "
        "the contents page, e.g. the last paragraph of the cover/declaration page; the contents "
        "are generated from the manuscript with {{{{< toc >}}}}.",
    ),
    "base.cut.toc_retained": (
        "底模的目录在「{text}」之前，切点之后目录会留在前置件里，和稿件自己的目录重复。"
        "把切点放在目录之前，或先删掉底模的目录。",
        "The base's contents page comes before {text!r}, so cutting there keeps it next to the "
        "manuscript's own TOC. Cut before the contents page, or delete the template's TOC first.",
    ),
    "gate.section.argument": (
        "行 {line}: 分节标记只接受一个节名，例如 {{{{< section 正文 >}}}}；无法识别「{arg}」。"
        "节名由格式文件用「分节：正文」这一行声明。",
        "Line {line}: a section marker takes one section name, e.g. {{{{< section body >}}}}; "
        "{arg!r} cannot be read. Section names are declared in the format file with a `Section: body` row.",
    ),
    "gate.section.role_unknown": (
        "行 {line}: 格式文件没有声明节「{role}」。已声明：{roles}。"
        "在格式文件里补一行「分节：{role}」，再给这一节写页眉页脚与页码。",
        "Line {line}: the format file has no section named {role!r}. Declared: {roles}. "
        "Add a `Section: body` row to the format file (with the name used here), then give that "
        "section its header, footer and page numbering.",
    ),
    "gate.table.row_unclosed": (
        "行 {line}: 表格行缺少行尾竖线——这一行会掉出表格变成正文，竖线原样印出来。补上结尾的 `|`",
        "Line {line}: the table row has no closing pipe — it falls out of the table and is printed as "
        "a body paragraph with the pipes showing. Add the trailing `|`",
    ),
    "gate.style_line.no_space": (
        "行 {line}: `%%` 后面少了空格，整行会原样印成正文。写成 `%% 样式名 内容`",
        "Line {line}: the `%%` style line has no space after the marker, so the whole line is printed "
        "as body text. Write `%% Style Name content`",
    ),
    "gate.yaml.unknown": (
        "YAML 里有认不出的键「{keys}」；只认 bibliography、csl、crossref、link-citations。"
        "拼写错误会改变输出，直接报错而不是忽略",
        "Unrecognised YAML keys ({keys}); only bibliography, csl, crossref and link-citations "
        "are read. A typo would change the output, so this is an error rather than a warning",
    ),
    "gate.image.unreadable": (
        "行 {line}: 图片无法解码「{path}」（{err}）；请确认文件没有损坏，或另存为 PNG/JPEG",
        "Line {line}: the image could not be decoded ({path}; {err}); check that the file is intact "
        "or save it as PNG/JPEG",
    ),
    "gate.image.inline": (
        "行 {line}: 图片没有独立成行——行内图片不会落成图段，只会印出一个 `!`。"
        "把 `![](…)` 单独放一行，题注用 `%% 图片题注` 另起一段",
        "Line {line}: the image is not on its own line — an inline image does not become a figure "
        "paragraph, only a stray `!` is printed. Put `![](…)` on its own line and give the caption "
        "its own `%% Image-Caption` paragraph",
    ),
    "gate.footnote.duplicate": (
        "行 {line}: 脚注 `[^{label}]` 重复定义（前一次在第 {first} 行）。"
        "导出只会留下一条，引用指向哪条取决于实现顺序——请合并成一条。",
        "Line {line}: footnote `[^{label}]` is defined twice (first at line {first}). "
        "Only one survives the export; merge them into one definition.",
    ),
    "gate.footnote.unused": (
        "行 {line}: 脚注 `[^{label}]` 定义了但正文没有引用，导出后不会出现。"
        "不需要就删掉，需要就补 `[^{label}]`。",
        "Line {line}: footnote `[^{label}]` is defined but never referenced; it will not appear. "
        "Delete it, or add `[^{label}]` in the text.",
    ),
    "gate.footnote.multiline": (
        "行 {line}: 脚注定义只支持单行，下一行的缩进续行会被排成正文。"
        "请把整条脚注写在同一行，或拆成多条。",
        "Line {line}: footnote definitions must fit on one line; an indented continuation "
        "would be typeset as body text. Keep the footnote on one line, or split it.",
    ),
    "gate.footnote.undefined": (
        "行 {line}: 脚注引用 `[^{label}]` 没有对应定义（`[^{label}]: …`），"
        "导出后是一个空号，整段注释文字会丢",
        "Line {line}: the footnote reference `[^{label}]` has no definition "
        "(`[^{label}]: …`); the export would print an empty mark and drop the note",
    ),
    "gate.footnote.math": (
        "行 {line}: 脚注里的行内公式暂不支持。请把公式移到正文，脚注只保留普通文字、行内格式、链接与引文。",
        "Line {line}: inline math inside a footnote is not supported. Move it into the body and keep footnotes to plain text, inline formatting, links and citations.",
    ),
    "gate.equation.before_chapter": (
        "行 {line}: 这条公式写在第一个一级标题之前，按章编号时它前面还没有一级标题，"
        "拿不到章号。把它移到第一章之后，或关掉 YAML 里的 `crossref: chapters`",
        "Line {line}: this equation comes before the first level-1 heading; with chapter "
        "numbering there is no level-1 heading before it, so it has no chapter number. Move "
        "it after the first chapter, or drop `crossref: chapters`",
    ),
    "gate.equation.duplicate_label": (
        "公式标签 `{{#{label}}}` 重复：第 {first} 行已有同名标签，两条公式会抢同一个编号，"
        "引用只能指到其中一条",
        "Duplicate equation label `{{#{label}}}`: line {first} already defines it; the two equations "
        "compete for one number and a reference can only reach one of them",
    ),
    "gate.image.pdf_unreadable": (
        "行 {line}: 打不开 PDF「{path}」（{err}）——加密、损坏，或者根本不是 PDF",
        "Line {line}: cannot open the PDF at {path} ({err}) — encrypted, damaged, or not a PDF",
    ),
    "gate.image.pdf_multipage": (
        "行 {line}: PDF「{path}」有 {pages} 页，只取第 1 页；一页一图请拆成单页文件再引用",
        "Line {line}: the PDF at {path} has {pages} pages but only page 1 is used — split it into "
        "one figure per file",
    ),
    "gate.image_width.over": (
        "图片按当前尺寸排版宽 {width:.2f}cm，超过版心可用宽度 {content:.2f}cm，不能按当前尺寸导出。"
        "请把该图 width 改到 {content:.2f}cm 以内，或把格式文件的左右页边距或装订线调小",
        "At its current size the image would be {width:.2f} cm wide, exceeding the {content:.2f} cm "
        "text-block width, so it cannot be exported as declared. Set its width to {content:.2f} cm "
        "or less, or reduce the left/right margins or gutter in the format file",
    ),
    "gate.image_width.no_margins": (
        "要求文件没写页边距，算不出版心，图片宽度未校验",
        "The format file declares no page margins, so the text block width is unknown "
        "and image widths were not checked",
    ),
    "gate.image_width.malformed": (
        "第 {line} 行：图片宽度「{attrs}」写法不对；应写 {{width=12cm}}、{{width=50%}} 这类完整值",
        "Line {line}: the image width in \"{attrs}\" is malformed; write a complete value such "
        "as {{width=12cm}} or {{width=50%}}",
    ),
    "gate.image_width.non_positive": (
        "第 {line} 行：图片宽度必须大于 0；请写正的 width，或删掉 width 使用图片原始尺寸",
        "Line {line}: image width must be greater than 0; write a positive width or omit width "
        "to use the image's original physical size",
    ),
    "gate.image_height.over": (
        "图片按最终排版宽度会排到 {height:.2f}cm 高，超过整块版心可用高度 {limit:.2f}cm，"
        "单页放不下。请把该图 width 改到不超过 {width:.2f}cm，或调整格式文件的上下页边距或纸张",
        "At its final layout width the image would be {height:.2f} cm tall, exceeding the "
        "{limit:.2f} cm available text-block height, so it cannot fit on one page. Set its width "
        "to {width:.2f} cm or less, or change the top/bottom margins or page size in the format file",
    ),
    "gate.table.column_narrow": (
        "表格有 {count} 列，按分隔行比例最窄的一列约 {width:.2f}cm（建议至少 {min:g}cm）；"
        "表头可能被竖排、数字会粘连。把该列的分隔短横线写长一些",
        "This {count}-column table makes its narrowest column about {width:.2f}cm "
        "(at least {min:g}cm recommended); headers may stack vertically and numbers touch. "
        "Lengthen that column's separator dashes",
    ),
    "gate.table.column_count": (
        "表格第 1 行有 {expect} 列，第 {line} 行是 {actual} 列——"
        "列数对不上时多出来的单元格会被静默丢掉（连字一起丢）",
        "Table row 1 has {expect} column(s) but line {line} has {actual} — when the column counts "
        "disagree, the extra cells are silently dropped (text and all)",
    ),
    # ── 标题层级 ──
    "gate.heading.first_level": (
        "首个章节标题是 {level} 级（`{hashes} {title}`），必须从 1 级（`#`）开始",
        "the first section heading is level {level} (`{hashes} {title}`); it must start at level 1 (`#`)",
    ),
    "gate.heading.level_jump": (
        "标题层级跳级：从 {prev} 级直接跳到 {level} 级（`{hashes} {title}`），应为 `{expected}`",
        "heading level jumps from {prev} straight to {level} (`{hashes} {title}`); it should be `{expected}`",
    ),
    "gate.heading.number_depth": (
        "章节编号深度与 `#` 数量不匹配：`{hashes} {title}` 有 {level} 个 `#`，"
        "但编号 `{number}` 深度为 {depth}（常见原因：把论文主标题写成了 `# 标题`，"
        "主标题应写成正文的 `%% 文档标题 标题`，正文一级章节用 `# 1. ...`）",
        "the section number depth does not match the number of `#`: `{hashes} {title}` has {level} `#`, "
        "but the number `{number}` is {depth} level(s) deep (common cause: the paper title was written as "
        "`# Title`; write the title as a body line `%% Title Your title`, and top-level sections use `# 1. ...`)",
    ),
    "gate.list.depth": (
        "列表超过 {max} 级；第四级及更深会让层级读不清，请拆成新的三级列表或改成正文段落",
        "the list nests beyond {max} levels; split it into new three-level lists or use body paragraphs",
    ),
    "gate.heading.chapter_mismatch": (
        "一级标题「{title}」写的是第 {written} 章，但它是正文第 {actual} 个一级标题；"
        "公式按章编号取第 {actual} 章（编号取标题序号，不读手写数字）",
        "heading `{title}` is numbered {written}, but it is chapter {actual} of the body; "
        "chaptered equations use chapter {actual} (numbering follows heading order, "
        "not the handwritten number)",
    ),
    "gate.appendix.label_missing": (
        "第 {line} 行附录标题没写标识（如 `# 附录 A`），但附录里有带标签的公式："
        "`{{c}}` 取不到前缀。补上标识，或把附录编号格式改成不含 `{{c}}`",
        "the appendix heading on line {line} has no label (such as `# Appendix A`), "
        "but the appendix contains labelled equations: `{{c}}` has nothing to take. "
        "Add the label, or use an appendix equation format without `{{c}}`",
    ),
    "gate.heading.unlisted_with_styleref": (
        "第 {line} 行标题「{title}」标记了不入目录（{{.unlisted}} / {{不入目录}}）：因页眉使用了动态样式标题，"
        "该标题不进目录时也不会触发章名页眉切换（将沿用上一章页眉；若需切换页眉请用 `{{{{< section >}}}}` 分节）",
        "Line {line}: heading `{title}` is marked `{{.unlisted}}` while headers/footers use `{{style-title:Heading ...}}`: "
        "because unlisted headings do not map to built-in `Heading` styles, the running header will keep showing the "
        "previous chapter's title (use a section shortcode if this section needs a distinct header)",
    ),
    # ── 块级标记与空行 ──
    "gate.block.math_close_no_blank": ("公式收尾行后无空行", "no blank line after the closing `$$`"),
    "gate.block.math_in_quote": (
        "引用块里不支持独立公式：引用块只承载普通段落、列表与代码块",
        "a display equation inside a blockquote is not supported: a blockquote holds "
        "paragraphs, lists and code blocks only",
    ),
    "gate.block.math_inline_with_text": (
        "公式与文字同行（未独立成行）",
        "a display equation shares its line with text (it must stand on its own line)",
    ),
    "gate.block.math_no_blank": ("公式后无空行", "no blank line after the equation"),
    "gate.block.marker_not_alone": (
        "{label}短代码未独占一行",
        "the {label} shortcode must be alone on its line",
    ),
    "gate.block.marker_no_blank": (
        "{label}短代码后无空行",
        "no blank line after the {label} shortcode",
    ),
    "gate.block.image_no_blank_before": ("图片行前无空行", "no blank line before the image line"),
    "gate.block.image_no_blank_after": ("图片行后无空行", "no blank line after the image line"),
    "gate.block.table_no_blank": ("表格首行前无空行", "no blank line before the first table row"),
    "gate.section.extra_page": (
        "分节标记（行 {section}）之后紧跟分页短代码，会多顶出一页",
        "a pagebreak shortcode directly follows the section marker (line {section}); this adds an extra page",
    ),
    # ── 段落样式行 ──
    "gate.style.unknown_name": (
        "不认识样式名「{name}」；请写词表里的名字（如 {examples}）。"
        "正文内容可以写繁体，样式名要用简体或英文。",
        "unknown style name \"{name}\"; use a name from the vocabulary (e.g. {examples}). "
        "Body text may be Traditional Chinese, but style names are Simplified or English.",
    ),
    "gate.style.heading_style": (
        "「{name}」是标题类样式，章节层级请用 Markdown 的 # 写法（## 为二级，依此类推）",
        "\"{name}\" is a heading style; encode section levels with Markdown # instead "
        "(## is level 2, and so on)",
    ),
    "gate.style.manual_bibliography": (
        "手写文献列表已不支持：在 YAML 里写 `bibliography: refs.bib` 与 `csl:`，"
        "文献列表由引擎生成（样式仍由要求文件的「参考文献」行控制）",
        "hand-written reference lists are no longer supported: put `bibliography: refs.bib` and `csl:` "
        "in the YAML and the engine generates the list (styling still comes from the `Bibliography` "
        "row of the format file)",
    ),
    "gate.style.empty_content": (
        "「{name}」后面没有正文；这一行要写成「%% {name} 内容」",
        "\"{name}\" has no body text; the line must read \"%% {name} content\"",
    ),
    "gate.style.continuation": (
        "「{name}」的下一行紧接正文，疑似软换行；本工具的段落样式以这一行为界，"
        "续行不会被并进来。请把整段合并到这一行",
        "the line right after \"{name}\" continues the prose, which looks like a soft wrap; a style line "
        "ends the paragraph here, so the next line is not merged in. Put the whole paragraph on this line",
    ),
    "gate.style.triple_colon": (
        "`:::` 不是本工具的写法。需要段落样式就写成一行 `%% 样式名 内容`；"
        "文献列表由引擎放在文末，不需要定位标记。",
        "`:::` is not part of this tool's syntax. For a paragraph style, write a single line "
        "`%% StyleName content`; the reference list is placed at the end by the engine and needs no anchor.",
    ),
    "gate.style.required_missing": (
        "用到了 {feat}，要求文件缺少 {label}，将静默回退默认样式",
        "used {feat} but the format file is missing {label}; it will silently fall back to the "
        "default style",
    ),
    "gate.style.style_line_missing": (
        "样式行「{name}」用到的样式，要求文件缺少对应定义，将静默回退默认样式",
        "\"{name}\" is used by a `%%` style line but the format file does not define it; it will "
        "silently fall back to a default style",
    ),
    "gate.label.row_settings": ("「{name}：…」配置行", "the `{name}: ...` settings row"),
    "gate.label.style_def": ("「{cn}」（{en}）定义", "the `{en}` style definition"),
    "gate.bib.required_missing": (
        "{feat}，要求文件缺少「{cn}」（{en}）定义，将静默回退默认样式",
        "{feat}, but the format file is missing the `{en}` style definition; it will silently fall "
        "back to the default style",
    ),
    # ── 题注 ──
    "gate.caption.table_far": (
        "表格题注未紧邻表格（上下均未检测到表格实体），会被排成孤立题注。",
        "the table caption is not adjacent to a table (none found above or below); it becomes an orphan "
        "caption.",
    ),
    "gate.caption.image_far": (
        "图片题注未紧邻图片（上下均未检测到图片实体），会被排成孤立题注。",
        "the image caption is not adjacent to an image (none found above or below); it becomes an orphan "
        "caption.",
    ),
    "gate.caption.in_alt": (
        "方括号里的文字是无障碍替代文字，不会被排成题注。"
        "题注另起一行：`%% 图片题注 {text}`（写在图片上方或下方都可），"
        "`![](…)` 的方括号留空或写一句替代文字",
        "the text in square brackets is alt text, not a caption. Put the caption on its own line: "
        "`%% Image-Caption {text}` (above or below the image, either way), and leave `![](...)` "
        "empty or give it a one-line alt text",
    ),
    # ── 折行与方言 ──
    "gate.literal_asterisk": (
        "这里的星号没被当作强调（「{snippet}」），会原样印进正文。本意是斜体，就让星号与"
        "相邻字符之间留出空白，或挪到行内公式里；本意是乘号或字面星号，写成 `\\*` 即可消掉本条",
        "these asterisks were not read as emphasis (\"{snippet}\") and will print literally. For "
        "italics, put a space between the asterisk and the neighbouring character; for multiplication "
        "or a literal asterisk, write `\\*` to clear this reminder",
    ),
    "gate.soft_wrap": (
        "上一行没有句末标点而本行紧随其后（「{snippet}」）。本引擎按「一行一段」读取，"
        "这两行会拆成两段、各吃一次首行缩进。若本意是同一段落内换行，把上一行行尾加一个 `\\`；"
        "若本意是同一段落的一整句，合并成一行；若本意就是两个短段落，不必处理",
        "the previous line has no sentence-ending punctuation and this line follows it (\"{snippet}\"); "
        "this engine reads one line as one paragraph, so the two become separate paragraphs, each with "
        "its own first-line indent. For a line break inside one paragraph, end the previous line with a "
        "backslash; to make them one running paragraph, join the lines; if they are meant to be two "
        "short paragraphs, no action is needed",
    ),
    "gate.wikilink": (
        "行 {line}: 发现未转换的 Obsidian WikiLink 语法（请改用标准 Markdown 链接）",
        "Line {line}: unconverted Obsidian WikiLink syntax (use a standard Markdown link instead)",
    ),
    "gate.latex.pagebreak": (
        "行 {line}: 发现 LaTeX 分页命令（请改用 `{{{{< pagebreak >}}}}`）",
        "Line {line}: LaTeX page-break command found (use `{{{{< pagebreak >}}}}` instead)",
    ),
    "gate.dialect.html": (
        "不支持 HTML 标签；换行用行尾两空格，换页用 `{{< pagebreak >}}`，"
        "网址直接写或写成 `[文字](网址)`",
        "HTML tags are not supported; for a line break end the line with two spaces, for a page break "
        "use `{{< pagebreak >}}`, and write URLs bare or as `[text](url)`",
    ),
    "gate.dialect.link_title": (
        "链接不能带 title（`[文字](网址 \"标题\")`）；Word 里没有对应落点，请删掉 title",
        "link titles (`[text](url \"title\")`) are not supported; Word has no place for them, "
        "so drop the title",
    ),
    "gate.dialect.latex_text": (
        "LaTeX 文本命令 `\\text…` 不是本工具的写法；直接写对应字符（如 `~`、`<`、`>`、`\\`）",
        "LaTeX text commands such as `\\textasciitilde` are not part of this tool's syntax; "
        "write the character directly (`~`, `<`, `>`, `\\`)",
    ),
    "gate.dialect.ref_link": (
        "引用式链接（`[文字][ref]` 与 `[ref]: url`）不支持，请写成 `[文字](url)`",
        "reference-style links (`[text][ref]` and `[ref]: url`) are not supported; "
        "write `[text](url)` instead",
    ),
    "gate.dialect.hr": (
        "不支持横向分隔线；需要分页用 `{{< pagebreak >}}`，需要分段用空行",
        "horizontal rules are not supported; use `{{< pagebreak >}}` for a page break and a blank line "
        "to start a new paragraph",
    ),
    "gate.dialect.setext": (
        "不支持 `====` 下划线式标题；标题一律写成 `# 标题`",
        "`====` underline headings are not supported; always write headings as `# Heading`",
    ),
    "gate.dialect.def_list": (
        "不支持定义列表（`术语` + `: 定义`）；两项各写成一段",
        "definition lists (`term` + `: definition`) are not supported; write each item as its own paragraph",
    ),
    "gate.dialect.task_item": (
        "不支持待办勾选框（`- [ ]`）；去掉 `[ ]` 写成普通无序列表",
        "task checkboxes (`- [ ]`) are not supported; drop the `[ ]` and write a plain bulleted list",
    ),
    "gate.dialect.heading_no_space": (
        "标题的 `#` 后面要空一格；不空格的 `#` 会连同井号一起当成正文印出来",
        "a heading's `#` must be followed by a space; without one the `#` is printed as body text",
    ),
    "gate.dialect.highlight": (
        "不支持 `==高亮==`；去掉等号即可，重点靠正文样式表达",
        "`==highlight==` is not supported; drop the equals signs and let the body style carry emphasis",
    ),
    "gate.dialect.span_attr": (
        "行内属性只支持 `[文字]{.underline}`；`{.{类名}}`、`{#标识}` 其余写法会连同花括号印出来，"
        "要改样式请整段写成 `%% 样式名 内容`",
        "the only inline attribute is `[text]{.underline}`; other `{.{class}}` or `{#id}` forms are "
        "printed with their braces — for a different style write the paragraph as `%% Style content`",
    ),
    "gate.dialect.inline_math_paren": (
        "行内公式用 `$…$`，不支持 `\\(…\\)`（会连同括号当成正文印出来）",
        "inline math uses `$...$`; `\\(...\\)` is not supported and is printed as body text",
    ),
    "gate.dialect.block_math_bracket": (
        "块级公式用 `$$…$$`，不支持 `\\[…\\]`（会连同方括号当成正文印出来）",
        "display math uses `$$...$$`; `\\[...\\]` is not supported and is printed as body text",
    ),
    "gate.dialect.image_attr": (
        "图片行只认 `{width=…}`；对齐请写要求文件的「图：… 左对齐」",
        "an image line only accepts `{width=...}`; for alignment add `left` to the `Figure:` row "
        "of the format file",
    ),
    "gate.dialect.empty_heading": (
        "标题只有 `#` 没有文字；补上标题文字，或删掉这一行",
        "the heading has `#` but no text; add the heading text or delete the line",
    ),
    "gate.dialect.table_no_edge": (
        "表格首尾都要加竖线：把 `名称 | 值` 写成 `| 名称 | 值 |`",
        "tables need pipes at both ends: write `Name | Value` as `| Name | Value |`",
    ),
    "gate.dialect.nested_quote": (
        "不支持引用块再套引用块；把内层内容改成普通段落",
        "nested blockquotes are not supported; turn the inner quote into a normal paragraph",
    ),
    "gate.dialect.wide_style_marker": (
        "样式行开头是全角 `％％`，请改用半角 `%% 样式名 内容`",
        "the style line starts with full-width `％％`; use the half-width `%% Style Name content`",
    ),
    "gate.dialect.indented_code": (
        "不支持四空格缩进的代码块；代码一律用 ``` 围栏包起来",
        "four-space indented code blocks are not supported; always wrap code in ``` fences",
    ),
    "gate.dialect.unclosed_dollar": (
        "`$` 没有在同一行内闭合；行内公式要写成 `$公式$`，与文字在同一行",
        "`$` is not closed on the same line; write inline math as `$math$` on the same line as the text",
    ),
    "gate.dialect.unclosed_display_math": (
        "独占行公式 `$$` 未闭合；必须成对出现，结尾也应单独一行 `$$`",
        "the display-math `$$` is never closed; `$$` must come in pairs, with a lone `$$` on its own line "
        "at the end",
    ),
    "gate.dialect.unclosed_code_fence": (
        "代码块围栏（``` 或 ~~~）没有收尾；从这里到文末都会被当成代码，后面的标题、表格、"
        "公式、图片与引文都不会进入产物。补上同一种围栏后重新导出",
        "the code fence (``` or ~~~) is never closed; everything to the end of the file is treated as "
        "code, so later headings, tables, equations, images and citations never reach the output. "
        "Close it with the same fence and export again",
    ),
    "gate.dialect.table_needs_pipes": (
        "表格每一行都要以 `|` 开头、以 `|` 结尾；否则整行会当成正文印出来",
        "every table row must start and end with `|`; otherwise the whole line is printed as body text",
    ),
    "gate.dialect.list_second_paragraph": (
        "列表项里不支持第二段（空行加缩进）；把它写成列表项之外的一段，或用第二个列表项",
        "a second paragraph inside a list item (blank line plus indent) is not supported; write it as a "
        "paragraph after the list, or as another list item",
    ),
    # ── 稿件结构 → 要求文件该声明的样式 ──
    "gate.feat.heading2": ("二级标题 (##)", "level-2 heading (##)"),
    "gate.feat.heading3": ("三级标题 (###)", "level-3 heading (###)"),
    "gate.feat.heading4": ("四级标题 (####)", "level-4 heading (####)"),
    "gate.feat.heading5": ("五级标题 (#####)", "level-5 heading (#####)"),
    "gate.feat.heading6": ("六级标题 (######)", "level-6 heading (######)"),
    "gate.feat.toc": ("目录短代码 ({{< toc >}})", "toc shortcode ({{< toc >}})"),
    "gate.feat.block_text": ("引用块 (>)", "blockquote (>)"),
    "gate.feat.bibliography_yaml": ("YAML bibliography 文献库", "`bibliography:` in YAML"),
    "gate.feat.image": ("图片 (![](...))", "image (![](...))"),
    "gate.feat.markdown_table": ("Markdown 表格 (|...|)", "Markdown table (|...|)"),
    # ── 读取导出 Word 中的构建信息 ──
    "info.desc": ("读取 md-to-word 导出文件中的构建信息", "Read export information embedded in a md-to-word DOCX"),
    "info.file_arg": ("要读取的 md-to-word Word 文档 (.docx)", "md-to-word Word document (.docx) to inspect"),
    "info.file": ("文件", "File"),
    "info.file_hash": ("文件 SHA-256", "File SHA-256"),
    "info.tool": ("生成工具", "Generated by"),
    "info.exported_at": ("导出时间", "Exported at"),
    "info.build_id": ("构建标识", "Build identity"),
    "info.format": ("格式来源", "Format source"),
    "info.format_preset": ("内置预设", "Built-in preset"),
    "info.format_file": ("外部格式文件", "External format file"),
    "info.format_hash": ("格式哈希", "Format hash"),
    "info.doc_lang": ("文档语言", "Document language"),
    "info.vcs": ("版本记录 (Git)", "Version record (Git)"),
    "info.git_clean": ("提交 {commit}，导出所用输入均已纳入该提交且无未提交修改", "commit {commit}, all build inputs are captured with no uncommitted changes"),
    "info.git_dirty": ("提交 {commit}，但导出所用输入未全部包含在该提交中", "commit {commit}, but not all build inputs were captured by that commit"),
    "info.git_no_commit": ("仓库尚无提交，导出时内容仍未进入版本历史", "repository has no commit yet, so the inputs were not versioned at export"),
    "info.incomplete_metadata": ("DOCX 中的导出记录不符合当前规范，请重新导出。", "This DOCX's export record does not match the current format. Re-export it."),
    "info.not_recorded": ("未记录", "not recorded"),
    "info.not_docx": ("无法读取：DOCX 已损坏或格式无效。", "Cannot read: the DOCX is damaged or invalid."),
    "info.file_missing": ("文件不存在：{path}", "File does not exist: {path}"),
    "info.not_mdw_product": ("这份 DOCX 没有 md-to-word 的成品记录，可能是外部文件或模板。", "This DOCX has no md-to-word product record; it may be an external file or a template."),
    "info.invalid_metadata": ("DOCX 中的导出信息损坏或不符合当前规范，请重新导出。", "The export information in this DOCX is malformed or does not match the current format. Re-export it."),
    "info.unsupported_schema": ("DOCX 中的导出信息不符合当前规范，请重新导出。", "The export information in this DOCX does not match the current format. Re-export it."),
}


def resolve_lang(manuscript: str | None = None, override: str | None = None) -> str:
    """决定消息语言。`override` 是 `--lang` 的原值；`auto`/None 时按稿件语种。

    稿件里一个字母都没有（空稿、纯空白、纯符号）时按项目主语言中文：这不是“英文稿”，
    而是没有可判定的证据。CLI 在「文件读不到」时也兜底中文，两条路径要给出同一个答案。
    """
    if override in SUPPORTED:
        return override
    text = manuscript or ""
    if looks_chinese(text):
        return "zh"
    return "en" if _LETTER_RE.search(text) else "zh"


def t(message_key: str, lang: str, **kwargs) -> str:
    """取一条消息。缺 key 直接抛——静默回退到另一种语言更难查。

    首参叫 `message_key` 而不是 `key`：好几条门禁消息自己要带一个 `{key}` 占位符
    （引文 key、交叉引用标签），重名会让 `t(..., key=...)` 直接炸。
    """
    zh, en = _MESSAGES[message_key]
    text = en if lang == "en" else zh
    return text.format(**kwargs) if kwargs else text


def join_terms(parts, lang: str = "zh") -> str:
    """把若干名称/键拼成一项列表：分隔符跟着消息语言走（顿号 / 逗号）。

    英文消息里出现 `a、b` 是同一类漏翻：不是文案，是标点。与 `template.core.join_reasons`
    分工不同——那个拼的是句子（分号），这里拼的是列表项。
    """
    return t("gate.list_sep", lang).join(parts)


# 报错里举例用的样式（中文名见 `STYLE_CN`，英文正典名见 `STYLE_EN`）
EXAMPLE_STYLES = ("Abstract", "Keywords", "Table Caption", "Table Note", "References Title")


def style_name(style: str, lang: str) -> str:
    """样式名按消息语言回显：英文稿写 `Abstract` / `Figure`，中文稿写「摘要」/「图」。

    词表是唯一真相源（`spec/constants.STYLE_CANONICAL`）；传入 Word 内部样式名
    （如 `Captioned Figure`）时也按消息语言换成对应的正典名，不把内部名直接印出来。
    """
    from md_to_word.spec.constants import STYLE_CN, STYLE_EN

    return STYLE_EN.get(style, style) if lang == "en" else STYLE_CN.get(style, style)


def style_examples(lang: str) -> str:
    """「如 摘要 / 关键词 / …」这一串示例名，跟消息语言一起走。"""
    return " / ".join(style_name(s, lang) for s in EXAMPLE_STYLES)
