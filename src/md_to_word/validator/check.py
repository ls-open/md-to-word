"""md_to_word.validator.check — 稿件导前校验门禁。

按后果分两级，判据只有一条：

- **阻断（error）**：产物会静默出错，而且错了看不出来——内容丢字、变成乱码、格式静默不生效。
- **提醒（warning）**：产物看得见，只是不合规——多出一页、宽度被钳、题注离得远、标题跳级。

提醒不阻塞导出：作者可能是有意为之，也可能打算在 Word 里收尾。把这类情况做成硬失败，
会让作者绕过整套预检，连真正的阻断也一起关掉。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
import yaml
from docx.image.exceptions import (
    InvalidImageStreamError,
    UnexpectedEndOfFileError,
    UnrecognizedImageError,
)
from docx.image.image import Image as DocxImage
from docx.shared import Emu

from md_to_word.config import resolve_builtin_csl
from md_to_word.diagnostics import Diagnostic
from md_to_word.i18n import style_name, t
# 残符提醒与解析器共用同一条行内判据：预检另写一套，迟早对不上。
from md_to_word.model.document import Math, inline_plain_text
from md_to_word.model.numbering import appendix_label, chapter_number_in_title
from md_to_word.model.reader import (
    MarkdownError, inline_residue, parse_inlines, read_markdown,
)
from md_to_word.model.html_table import (
    ends_html_table, scan_html_table_blocks, starts_html_table,
)
from md_to_word.spec.constants import (
    ROW_NAME_EN, STYLE_EN, YAML_KEYS, page_size_cm,
)
from md_to_word.utils.section_syntax import SectionSyntaxError, parse_section_arg
from md_to_word.utils.citation_syntax import CitationSyntaxError
from md_to_word.utils.text_syntax import UNLISTED_ATTR_RE, strip_heading_closing_hashes
from md_to_word.spec.models import TemplateSpec
from md_to_word.spec.parser import parse_format
from md_to_word.preprocessor.blocks import split_style_line, style_line_issues, style_line_names
from md_to_word.preprocessor.blocks import resolve_style_name
from md_to_word.template.checks import TOC_CN_BY_LEVEL, _has_heading_styleref, missing_styles_for_body
from md_to_word.template.core import content_width, max_doc_grid_lines
from md_to_word.utils.image_syntax import (
    IMAGE_HINT_RE,
    IMAGE_LINE_RE,
    image_target,
    parse_image_width,
    resolve_figure_width_cm,
)
from md_to_word.utils.pdf_figure import (
    PDF_SUFFIX, RASTER_SUFFIXES, PdfFigureError, page_count, page_size_pt,
)
from md_to_word.utils.textio import TextDecodeError, read_text_file

# 复用 utils 中的基础文本解析工具
from md_to_word.utils.masking import (
    mask_code, mask_code_fences, mask_display_math, mask_html_comments,
)
from md_to_word.utils.skill_utils import (
    TOC_MARKER_RE,
    block_marker_issues,
    soft_wrap_issues,
    bracketed_crossref_issues,
    citation_key_issues,
    citation_syntax_issues,
    citations_without_bibliography,
    dialect_issues,
    has_declared_image_width,
    heading_issues,
    image_width_syntax_issues,
    list_depth_issues,
    table_column_width_issues,
    malformed_table_issues,
    resolve_manuscript_path,
    section_pagebreak_issues,
    split_frontmatter,
    unbalanced_math_issues,
    math_comment_issues,
    undefined_crossref_issues,
    unknown_shortcode_issues,
)


_GROUP_LIMIT = 8  # 一类提醒最多列这么多个行号，其余只报数量


def _group_warn(
    report: ValidationReport,
    code: str,
    tag: str,
    items: list[tuple[int, str]],
    lang: str,
) -> None:
    """同一类提醒合并成一条：一处照旧逐行说，多处只列行号。

    门禁的提醒是按行产生的，一稿折行三十处就会刷三十行，真正要紧的东西被冲掉。
    合并后每类只有一条，行号照给，改起来一样清楚。`code` 是给程序读的类别名，
    合并后仍带首个行号。
    """
    if not items:
        return
    if len(items) == 1:
        report.warning(
            code,
            t("gate.line", lang, line=items[0][0], tag=tag, why=items[0][1]),
            line=items[0][0],
        )
        return
    sep = t("gate.list_sep", lang)
    lines = sep.join(str(line_no) for line_no, _ in items[:_GROUP_LIMIT])
    if len(items) > _GROUP_LIMIT:
        lines += t("gate.line_more", lang, count=len(items) - _GROUP_LIMIT)
    report.warning(
        code,
        t("gate.line_grouped", lang, tag=tag, count=len(items), lines=lines, why=items[0][1]),
        line=items[0][0],
    )

@dataclass
class ValidationReport:
    """导前校验结果报告。

    `errors` / `warnings` 给人读，`diagnostics` 给程序读——同一条问题只产生一次，
    两个视图由 `error()` / `warning()` 同时写入，避免两套判据各说各话。
    """

    valid: bool = True
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    diagnostics: list[Diagnostic] = field(default_factory=list)
    source_file: str = ""  # 没显式给 `file=` 的诊断默认指向这份稿件

    def error(
        self, code: str, message: str, *, line: Optional[int] = None,
        file: Optional[str] = None,
    ) -> None:
        """记一条阻断项。`code` 是稳定标识，`message` 是已按语言排版好的句子。"""
        self.valid = False
        self.errors.append(message)
        self.diagnostics.append(Diagnostic(
            "error", code, message, file=file or self.source_file or None, line=line,
        ))

    def warning(
        self, code: str, message: str, *, line: Optional[int] = None,
        file: Optional[str] = None,
    ) -> None:
        """记一条提醒。提醒不影响 `valid`。"""
        self.warnings.append(message)
        self.diagnostics.append(Diagnostic(
            "warning", code, message, file=file or self.source_file or None, line=line,
        ))


def caption_adjacency_issues(md_text: str, lang: str = "zh") -> list[tuple[int, str]]:
    """题注是否紧邻其实体（表格/图片）——孤立题注在成稿里很明显，提醒即可。

    题注是独立段落（`%% 表格题注 …` / `%% 图片题注 …`），所以"紧邻"要跨过空行与表注：
    中间只要夹了一句正文，就认为断开。
    """
    masked = mask_code(md_text)
    cleaned = mask_html_comments(masked)
    lines = cleaned.split("\n")

    def is_table_row(line: str) -> bool:
        s = line.strip()
        return (
            (s.startswith("|") and s.endswith("|"))
            or s.startswith("|---")
            or starts_html_table(s)
            # 表尾可以和最后一行写在一起（如 `</tr></table>`），不能只看独占一行的收尾。
            or (s.startswith("<") and ends_html_table(s))
        )

    def is_image_entity(line: str) -> bool:
        return bool(re.search(r"!\[[^\]]*\]\([^)]*\)", line))

    def kind_of(line: str) -> str | None:
        split = split_style_line(line)
        if split is None:
            return None
        resolved = resolve_style_name(split[0])
        return {
            "Table Caption": "table",
            "Image Caption": "image",
            "Table Note": "note",
        }.get(resolved)

    def scan(start: int, step: int) -> tuple[bool, bool]:
        """从 start 出发单向扫描，遇到正文就停；返回 (见到表格, 见到图片)。"""
        table = image = False
        i = start
        while 0 <= i < len(lines):
            line = lines[i].strip()
            if not line:
                i += step
                continue
            if kind_of(line) == "note":  # 表注夹在题注与表格之间是正常排版
                i += step
                continue
            if is_table_row(line):
                return True, image
            if is_image_entity(line):
                return table, True
            if kind_of(line) is not None:  # 另一条题注：继续，不算断开
                i += step
                continue
            break
        return table, image

    issues: list[tuple[int, str]] = []
    for i, line in enumerate(lines):
        kind = kind_of(line)
        if kind not in ("table", "image"):
            continue
        table_near = scan(i - 1, -1)[0] or scan(i + 1, 1)[0]
        image_near = scan(i - 1, -1)[1] or scan(i + 1, 1)[1]
        if kind == "table" and not table_near:
            issues.append((i + 1, t("gate.caption.table_far", lang)))
        elif kind == "image" and not image_near:
            issues.append((i + 1, t("gate.caption.image_far", lang)))
    return issues


def latex_tag_issues(md_text: str) -> list[tuple[int, str]]:
    """`\\tag{}` 不是本工具支持的编号写法，整条公式会退化成字面文本。

    公式编号只有 `{#eq-xxx}` 一种写法；写错就拦下，不做自动转换。
    行内代码里的 `\\tag{}` 是示例，不是写法。
    """
    issues: list[tuple[int, str]] = []
    for i, line in enumerate(mask_code(md_text).split("\n"), 1):
        if re.search(r"\\tag\s*\{", line):
            issues.append((i, line.strip()[:80]))
    return issues


# 「像强调、却没解析成强调」的配对：`*` 后不是空白、`*` 前不是空白，中间也不带空白——
# 与解析器的开/闭符规则同形，所以落成字面才可疑。加粗那一条同理。
_RESIDUE_EMPHASIS_RE = re.compile(
    r"\*(?=[^\s*])[^\s*]+?(?<=[^\s*])\*"
    r"|\*\*(?=[^\s*])[^\s*]+?(?<=[^\s*])\*\*"
)


def _residue_hit(residue: str, spans: list[tuple[int, int]]) -> Optional[tuple[int, int]]:
    """残符里可疑的星号区间：形态像强调的配对，或紧贴着已解析标记的孤星。

    孤星那一条专治「三颗星连写切不开」：`*a **b***` 里解析器吃掉 `**b**`，剩下的星号贴在
    它两侧——形态上就是没解析完的标记，不能无声印出去。
    """
    hit = _RESIDUE_EMPHASIS_RE.search(residue)
    if hit:
        return hit.span()
    for i, ch in enumerate(residue):
        if ch == "*" and any(i == end or i + 1 == start for start, end in spans):
            return (i, i + 1)
    return None


def literal_asterisk_issues(md_text: str) -> list[tuple[int, str]]:
    """形态像强调、却没被解析成强调的星号 → [(行号, 片段)]。

    这些星号会原样印进正文。判据只用解析器自己那份（`unparsed_stars`）：已经被当作语法
    的星号、`\\*` 转义、代码与公式里的星号都留不下来。所以符号注 `* P<0.05，** P<0.01`
    （开符后就是空格）与 `3*4` 这种孤立星号不会被报；报的是 `2*3*4`、`a*b*c` 这类词内
    乘号，以及历史上 `(1*S*,2*R*)` 那类漏解析。

    只提醒、不阻断：词内乘号的本意就是字面星号，写成 `\\*` 即可消掉本条。
    """
    issues: list[tuple[int, str]] = []
    masked = mask_code_fences(md_text)
    masked = mask_html_comments(masked)
    masked = mask_display_math(masked)
    for line_no, line in enumerate(masked.split("\n"), 1):
        if "*" not in line:
            continue
        hit = _residue_hit(*inline_residue(line))
        if hit:
            # 片段回原行取（残符与 `spans` 都按原行下标）：残符里被吃掉的位置是空格，
            # 拿它当片段会出现「与 (1 ,」这种半截字。
            snippet = re.sub(r"\s+", " ", line[max(0, hit[0] - 6) : hit[1] + 6]).strip()
            issues.append((line_no, snippet))
    return issues


def content_width_cm(spec: TemplateSpec) -> Optional[float]:
    """版心宽度（cm）= 纸张宽 − 左页边距 − 右页边距 − 装订线。取不到页边距时返回 None。"""
    if not spec.margins:
        return None
    width = page_size_cm(spec.page_size)[0]
    return content_width(width, spec.margins["left"], spec.margins["right"], spec.gutter_cm)


def content_height_cm(spec: TemplateSpec) -> Optional[float]:
    """版心可用高度（cm）= 纸张高 − 上页边距 − 下页边距。"""
    if not spec.margins:
        return None
    height = page_size_cm(spec.page_size)[1] - spec.margins["top"] - spec.margins["bottom"]
    return height if height > 0 else None


def _image_size_issue(
    attrs: str,
    natural_width_cm: float,
    aspect: float,
    content_w_cm: float,
    content_h_cm: float,
    lang: str,
) -> Optional[tuple[str, str]]:
    """按最终排版尺寸检查整张图是否落在版心内；返回 (code, 原因与改法)。"""
    parsed = parse_image_width(attrs)
    width_cm = width_percent = None
    if parsed is not None:
        value, unit = parsed
        if unit == "%":
            width_percent = value
        else:
            width_cm = value * {"cm": 1.0, "mm": 0.1, "in": 2.54, "pt": 2.54 / 72}[unit]
    target_width = resolve_figure_width_cm(width_cm, width_percent, content_w_cm)
    if target_width is None:
        target_width = natural_width_cm
    if target_width <= 0:
        return None
    target_height = target_width * aspect
    if target_height > content_h_cm + 0.001:
        max_width = min(
            content_w_cm,
            target_width * content_h_cm / target_height,
        )
        return ("gate.image.height", t(
            "gate.image_height.over", lang,
            height=target_height, limit=content_h_cm, width=max_width,
        ))
    if target_width > content_w_cm + 0.001:
        return ("gate.image.width", t(
            "gate.image_width.over", lang,
            width=target_width, content=content_w_cm,
        ))
    return None


def required_style_issues(
    md_text: str, spec: TemplateSpec, fm_data, lang: str = "zh"
) -> list[tuple[int, str]]:
    """稿件用到了结构、要求文件却没声明对应样式 → 导出会静默回退默认样式。

    这是本工具最要紧的一道门禁：产物外观正常，但格式根本没映射上。
    """
    declared = {s.get("style_name") for s in spec.styles}
    if spec.table:
        declared.add("__ROW_table__")
    if spec.table_header:
        declared.add("__ROW_table_header__")

    _, body = split_frontmatter(md_text)
    start_line = md_text.count("\n") - body.count("\n") + 1
    issues: list[tuple[int, str]] = []
    reported: set[str] = set()
    for line_no, feat, cn, en in missing_styles_for_body(
        mask_code(body), declared, start_line=start_line, lang=lang
    ):
        reported.add(en)
        label = (
            # 配置行（「表格：…」/「表头：…」）没有 Word 样式名可回显，英文稿另给一份名字
            t("gate.label.row_settings", lang, name=cn if lang != "en" else ROW_NAME_EN.get(cn, cn))
            if en.startswith("__ROW_")
            else t("gate.label.style_def", lang, cn=cn, en=STYLE_EN.get(en, en))
        )
        issues.append((line_no, t("gate.style.required_missing", lang, feat=feat, label=label)))

    # 显式目录深度：`{{< toc 4 >}}` 就必须有目录四级；隐式 `{{< toc >}}` 的深度
    # 由已声明的目录样式推出来，不需要这条。深度越界由 markers 门禁先拦。
    toc_names = TOC_CN_BY_LEVEL
    for line_no, line in enumerate(mask_code_fences(body).split('\n'), start_line):
        match = TOC_MARKER_RE.match(line)
        if not match or not match.group('depth'):
            continue
        depth = int(match.group('depth'))
        if not 1 <= depth <= len(toc_names):
            continue
        for level in range(1, depth + 1):
            style = f'TOC {level}'
            if style in declared or style in reported:
                continue
            reported.add(style)
            issues.append((
                line_no,
                t('gate.style.required_missing', lang,
                  feat=t('gate.feat.toc', lang),
                  label=t('gate.label.style_def', lang,
                          cn=toc_names[level], en=STYLE_EN.get(style, style))),
            ))

    # `%% 样式名 …` 是稿件真正使用的样式入口。`missing_styles_for_body` 只认标题、
    # 列表、表格、图片这些结构触发，样式行必须单独对一遍；否则格式文件漏写「摘要」
    # 或「表注」时，写出器会静默回退到底模的空壳样式，预检却是绿的。
    for line_no, style in style_line_names(mask_code_fences(body)):
        if style in declared or style in reported:
            continue
        reported.add(style)
        issues.append((
            line_no + start_line - 1,
            t("gate.style.style_line_missing", lang, name=style_name(style, lang)),
        ))

    if isinstance(fm_data, dict):
        for key, cn, en, feat_key in (
            ("bibliography", "参考文献", "Bibliography", "gate.feat.bibliography_yaml"),
        ):
            if fm_data.get(key) and en not in declared and en not in reported:
                reported.add(en)
                issues.append((
                    1,
                    t("gate.bib.required_missing", lang, cn=cn, en=en, feat=t(feat_key, lang)),
                ))
    return issues


_EQ_LABEL_RE = re.compile(r"\{#(eq-[\w:.\-]+)\}")


def _closes_labeled_display_math(line: str) -> bool:
    """这一行是不是一条带 `{#eq-…}` 标签的独立公式的收尾行。

    与读取器 `_read_equation` 同一条规则：先剥掉标签，再看剩下的部分是否以 `$$`
    收尾。正文里「`$$` 与 `{#eq-2}` 要写在同一行」这类说明句行尾不是 `$$`，不是公式。
    """
    m = _EQ_LABEL_RE.search(line)
    return bool(m and line[:m.start()].rstrip().endswith("$$"))


def _warn_polyphonic_literal_authors(
    report: ValidationReport,
    entries,
    bib_path: Path,
    csl_path: Path | None,
    body_text: str,
    fm_offset: int,
    lang: str,
) -> None:
    """Warn on cited unsplit literal authors starting with known polyphonic surnames.

    Only runs when the style uses Simplified Chinese collation and its
    bibliography sort is not citation-number-only. Numeric styles with an
    author-sorted bibliography still collate by pinyin, so the actual sort
    declaration decides. Reuses the already parsed entries and the
    `pinyin_sort` lookup tables without guessing from name length.
    """
    if not entries or csl_path is None or not Path(csl_path).is_file():
        return
    from md_to_word.csl.features import CSL_NS
    from md_to_word.csl.pinyin_sort import (
        is_chinese_collation_locale,
        is_chinese_item_language,
        polyphonic_literal_surname,
    )
    from md_to_word.utils.skill_utils import cited_keys as extract_cited_keys
    from md_to_word.utils.text_syntax import detect_script_language, is_han_char
    from md_to_word.utils.xml import parse_xml_tree

    try:
        root = parse_xml_tree(str(csl_path)).getroot()
    except Exception:
        return
    sort_locale = root.get("default-locale-sort") or root.get("default-locale")
    if not is_chinese_collation_locale(sort_locale):
        return
    bib_el = root.find(f"{{{CSL_NS}}}bibliography")
    sort_el = bib_el.find(f"{{{CSL_NS}}}sort") if bib_el is not None else None
    if sort_el is None:
        return
    sort_keys = sort_el.findall(f"{{{CSL_NS}}}key")
    if not sort_keys or all(k.get("variable") == "citation-number" for k in sort_keys):
        return

    cited = {key for _line, key in extract_cited_keys(body_text, fm_offset)}
    if not cited:
        return
    def entry_language(entry: dict) -> str | None:
        """Mirror CSL's item_language fallback: explicit, title, then names."""
        explicit = str(entry.get("language") or "").strip()
        if explicit:
            return explicit
        title = entry.get("title")
        if title:
            inferred = detect_script_language(str(title))
            if inferred:
                return inferred
        for role in ("author", "editor", "translator"):
            people = entry.get(role) or ()
            text = " ".join(
                str(person.get("family") or person.get("literal") or "")
                for person in people
                if isinstance(person, dict)
            )
            inferred = detect_script_language(text)
            if inferred:
                return inferred
        return None

    for entry in entries:
        entry_id = str(entry.get("id") or "")
        if entry_id not in cited:
            continue
        item_lang = entry_language(entry)
        if item_lang and not is_chinese_item_language(item_lang):
            continue
        for person in entry.get("author") or ():
            if not isinstance(person, dict) or "literal" not in person:
                continue
            author_text = str(person.get("literal") or "").strip()
            surname = polyphonic_literal_surname(author_text)
            if not surname:
                continue
            if not item_lang and not any(is_han_char(ch) for ch in author_text):
                continue
            report.warning(
                "gate.bib.literal_polyphonic",
                t(
                    "gate.bib.literal_polyphonic",
                    lang,
                    key=entry_id,
                    author=author_text,
                    surname=surname,
                ),
                file=str(bib_path),
            )


def _contains_math(nodes) -> bool:
    for node in nodes:
        if isinstance(node, Math):
            return True
        children = getattr(node, "children", None)
        if children and _contains_math(children):
            return True
    return False


def validate_manuscript(
    md_path: Path | str,
    *,
    spec: Optional[TemplateSpec] = None,
    spec_path: Optional[Path | str] = None,
    manuscript_text: Optional[str] = None,
    format_text: Optional[str] = None,
    bibliography_data=None,
    lang: str = "zh",
) -> ValidationReport:
    """对稿件进行全套严格校验，返回 ValidationReport。

    `lang` 决定报错语言（"zh"/"en"），默认中文——中文串是既有测试与既有用户的契约，
    英文只是新增的一条路径。判据、阈值、阻断/提醒的划分与语言无关。
    """
    md_path = Path(md_path)
    report = ValidationReport(source_file=str(md_path))

    if manuscript_text is None and not md_path.exists():
        report.error(
            "gate.manuscript.missing",
            t("gate.manuscript.missing", lang, path=md_path),
            line=None,
        )
        return report

    if manuscript_text is None:
        try:
            md_text, _ = read_text_file(md_path)
        except TextDecodeError:
            report.error(
                "textio.unreadable",
                t(
                    "textio.unreadable", lang,
                    label=t("textio.label.manuscript", lang), path=md_path,
                ),
                line=None,
            )
            return report
        except OSError as e:
            report.error(
                "gate.manuscript.unreadable",
                t("gate.manuscript.unreadable", lang, path=md_path, err=e),
                line=None,
            )
            return report
    else:
        md_text = manuscript_text

    # 注释在导出时会被无条件剔除；预检若还拿原文字面量去查图片、脚注、引文、样式行，
    # 合法稿件会被误拦。先挖掉、保留换行与行号，后面所有判据共用这一份。
    md_text = mask_html_comments(md_text)

    # 只看「作者真写的正文」的那几条判据用这个：围栏代码块与行内代码都掩成点号，
    # 行号与长度不变。稿件里用反引号演示语法（``` 里的 `![x](y.png)`、`%%注释`、
    # 重复的 `{#eq-x}`）是正当写法，不该被当成真内容去查磁盘或判重复。
    visible = mask_code(mask_display_math(md_text))

    # 0. 格式要求（有要求文件才谈得上「稿件结构是否有对应样式」）
    if spec is None and spec_path is not None:
        fmt_file = Path(spec_path)
        if not fmt_file.is_file():
            report.error(
                "gate.format.missing",
                t("gate.format.missing", lang, path=fmt_file),
                line=None,
                file=str(fmt_file),
            )
            return report
        if format_text is None:
            try:
                fmt_text, _ = read_text_file(fmt_file)
            except TextDecodeError:
                report.error(
                    "textio.unreadable",
                    t(
                        "textio.unreadable", lang,
                        label=t("textio.label.format", lang), path=fmt_file,
                    ),
                    line=None,
                    file=str(fmt_file),
                )
                return report
            except OSError as e:
                report.error(
                    "gate.format.parse_failed",
                    t("gate.format.parse_failed", lang, path=fmt_file, err=e),
                    line=None,
                    file=str(fmt_file),
                )
                return report
        else:
            fmt_text = format_text
        try:
            spec = parse_format(fmt_text, lang=lang)
        except ValueError as e:
            # 解析器对用户写错只抛 ValueError；其他异常是工具缺陷，必须冒出去，
            # 不能伪装成「格式文件写错」。
            report.error(
                "gate.format.parse_failed",
                t("gate.format.parse_failed", lang, path=fmt_file, err=e),
                line=None,
                file=str(fmt_file),
            )
            return report

    # 1. Frontmatter 检查
    fm_raw, body_text = split_frontmatter(md_text)
    if not body_text.strip():
        # 空文件、纯空白、整篇都被 HTML 注释吃掉：导出会得到一份空白 docx。
        # 这不是排版问题，是「指错文件」或「还没写」；让它绿着出门比报错更伤人。
        report.error(
            "gate.manuscript.empty",
            t("gate.manuscript.empty", lang, path=md_path),
            line=None,
            file=str(md_path),
        )
        return report
    fm_offset = md_text.count("\n") - body_text.count("\n")

    # 2z. 严格 HTML 表格子集。用与读取器同一个解析器，预检和关闭预检时
    #     不会对同一张表得出两套结构结论。
    _html_blocks, html_errors = scan_html_table_blocks(body_text)
    for exc in html_errors:
        reported_line = exc.line + fm_offset
        report.error(
            "gate.table.html",
            t(exc.code, lang, line=reported_line, **exc.params),
            line=reported_line,
        )
    fm_data = {}
    fm_key_lines: dict[str, int] = {}
    if fm_raw:
        # PyYAML 对重复键是「后者胜」，不报错。YAML 层面的重复键通常是合并两份配置
        # 留下的残渣，采用哪一条用户看不出来；直接阻断，不猜。
        seen_keys: dict[str, int] = {}
        for offset, raw_line in enumerate(fm_raw.splitlines()):
            m = re.match(r"^([A-Za-z_][\w-]*)\s*:", raw_line)
            if not m:
                continue
            key, line_no = m.group(1), 2 + offset
            fm_key_lines.setdefault(key, line_no)
            if key in seen_keys:
                report.error(
                    "gate.yaml.duplicate_key",
                    t("gate.yaml.duplicate_key", lang, key=key,
                      line=line_no, first=seen_keys[key]),
                    line=line_no,
                )
            else:
                seen_keys[key] = line_no
        try:
            fm_data = yaml.safe_load(fm_raw) or {}
        except Exception as e:
            # frontmatter 从稿件第 2 行开始；PyYAML 的 mark 是 0 起的相对行号。
            mark = getattr(e, "problem_mark", None)
            line = 2 + (mark.line if mark is not None else 0)
            report.error(
                "gate.yaml.parse_failed",
                t("gate.yaml.parse_failed", lang, err=e),
                line=line,
            )
            fm_data = {}
        if fm_raw and not isinstance(fm_data, dict):
            report.error(
                "gate.yaml.not_mapping",
                t("gate.yaml.not_mapping", lang, kind=type(fm_data).__name__),
                line=2,
            )
            fm_data = {}

    if isinstance(fm_data, dict):
        # 1d 里填；14d 判引文时要用同一份 key 集合读模型。
        known_keys: set[str] = set()

        # 1a. bibliography 必须是一个路径字符串；列表是 Pandoc 的多库写法，本工具不认。
        bib_value = fm_data.get("bibliography")
        if bib_value is not None and not isinstance(bib_value, str):
            report.error(
                "gate.bib.single_path",
                t("gate.bib.single_path", lang),
                    line=fm_key_lines.get("bibliography"),
            )
        elif bib_value:
            bib_path, how = resolve_manuscript_path(bib_value, md_path)
            if not how:
                report.error(
                    "gate.bib.missing",
                    t("gate.bib.missing", lang, path=bib_value),
                    line=fm_key_lines.get("bibliography"),
                )

        # 1b. 只接受包内内置 CSL，按精确文件名匹配。外部/自定义样式没有经过
        # citeproc-js 差分与规范化，不允许悄悄进入成品；内置样式仍过同一能力门。
        if fm_data.get("csl"):
            csl_path = resolve_builtin_csl(str(fm_data["csl"]))
            if csl_path is None:
                report.error(
                    "gate.csl.not_builtin",
                    t("gate.csl.not_builtin", lang, path=fm_data["csl"]),
                    line=fm_key_lines.get("csl"),
                )
            elif fm_data.get("bibliography"):
                from md_to_word.csl.features import (
                    CslFeatureError, CslParseError, check_style,
                )

                try:
                    check_style(csl_path)
                except CslParseError as exc:
                    report.error(
                        "gate.csl.parse_failed",
                        t("gate.csl.parse_failed", lang,
                          err=exc.err, path=fm_data["csl"]),
                        line=None,
                    )
                except CslFeatureError as exc:
                    report.error(
                        "gate.csl.unsupported",
                        t("gate.csl.unsupported", lang,
                          feature="; ".join(exc.errors), path=fm_data["csl"]),
                        line=fm_key_lines.get("csl"),
                    )

        # 1b2. 写在 YAML 里的内容性字段：引擎只认正文的样式行，这里不静默丢。
        # 判据是「位置」——标题、副标题、作者、日期、摘要、关键词各自该落在哪一页哪一段，
        # 由作者决定；YAML 没有位置，写在那里等于被钉死在正文最前面。
        for key, form_key in (
            ("title", "gate.yaml.form.title"),
            ("subtitle", "gate.yaml.form.subtitle"),
            ("author", "gate.yaml.form.author"),
            ("date", "gate.yaml.form.date"),
            ("abstract", "gate.yaml.form.abstract"),
            ("keywords", "gate.yaml.form.keywords"),
            ("reference-section-title", "gate.yaml.form.reference_section_title"),
        ):
            if fm_data.get(key):
                report.error(
                    "gate.yaml.key_unused",
                    t("gate.yaml.key_unused", lang, key=key, form=t(form_key, lang)),
                    line=fm_key_lines.get(key),
                )

        # 1c. 未写 csl 的提示（默认样式由格式的校对语言决定；格式没写才看正文）
        if fm_data.get("bibliography") and not fm_data.get("csl"):
            from md_to_word.config import (
                default_csl_path,
                default_csl_path_for_lang,
                lang_from_proofing,
            )

            # 两段判断只有一处政策：格式声明了校对语言就用它，否则按正文判——
            # 后半段就是 `default_csl_path` 本身，不在这里再写一遍。
            declared = lang_from_proofing(spec.proofing_lang) if spec else None
            csl_name = (
                default_csl_path_for_lang(declared) if declared else default_csl_path(md_text)
            ).name
            report.warning(
                "gate.csl.default",
                t("gate.csl.default", lang, name=csl_name),
                line=None,
            )

        known = set(YAML_KEYS)
        blocked = {
            "title", "subtitle", "author", "date", "abstract", "keywords",
            "reference-section-title",
        }
        unknown = [
            key for key in (fm_data or {})
            if key not in known and key not in blocked
        ]
        if unknown:
            first_line = next(
                (fm_key_lines[str(key)] for key in unknown
                 if str(key) in fm_key_lines),
                None,
            )
            report.error(
                "gate.yaml.unknown",
                t("gate.yaml.unknown", lang, keys=", ".join(sorted(map(str, unknown)))),
                line=first_line,
            )

        # 1b2. crossref 是一个封闭的小配置：只认 eq-prefix 与 chapters，
        # 拼错的子键不能静默变成「没写」。
        _cr = fm_data.get("crossref")
        if _cr is not None and not isinstance(_cr, dict):
            report.error(
                "gate.crossref.not_mapping",
                t("gate.crossref.not_mapping", lang, kind=type(_cr).__name__),
                line=fm_key_lines.get("crossref"),
            )
        elif isinstance(_cr, dict):
            unknown_crossref = sorted(set(map(str, _cr)) - {"eq-prefix", "chapters"})
            if unknown_crossref:
                report.error(
                    "gate.crossref.unknown",
                    t("gate.crossref.unknown", lang, keys=", ".join(unknown_crossref)),
                    line=None,
                )

        # YAML 布尔开关只接受 YAML 真布尔：字符串/数字在不同工具里解释不一，
        # 这里按硬错误拦下，让作者改成不带引号的 true/false。
        _bool_keys = {"link-citations": fm_data.get("link-citations")}
        if isinstance(_cr, dict):
            _bool_keys["crossref.chapters"] = _cr.get("chapters")
        for _k, _v in _bool_keys.items():
            if _v is None or isinstance(_v, bool):
                continue
            line = None
            if fm_raw:
                leaf = _k.rsplit(".", 1)[-1]
                for offset, raw_line in enumerate(fm_raw.splitlines(), start=2):
                    m = re.match(rf"^\s*{re.escape(leaf)}\s*:", raw_line)
                    if m:
                        line = offset
                        break
            if isinstance(_v, str) and _v.strip().lower() in ("true", "false"):
                report.error(
                    "gate.yaml.bool_string",
                    t("gate.yaml.bool_string", lang, key=_k, value=_v),
                    line=line,
                )
            else:
                report.error(
                    "gate.yaml.bool_type",
                    t("gate.yaml.bool_type", lang, key=_k, value=_v),
                    line=line,
                )

        # 1d. 正文引用的 key 是否在文献库里
        if fm_data.get("bibliography"):
            bib_path, how = resolve_manuscript_path(str(fm_data["bibliography"]), md_path)
            if how:
                from md_to_word.transform.biblio import load_bibliography

                if bibliography_data is None:
                    try:
                        bib_text, _ = read_text_file(bib_path)
                    except TextDecodeError:
                        report.error(
                            "textio.unreadable",
                            t(
                                "textio.unreadable", lang,
                                label=t("textio.label.bibliography", lang), path=bib_path,
                            ),
                            line=None,
                        )
                        bib_text = ""
                    except OSError:
                        bib_text = ""
                    bibliography_data = load_bibliography(bib_text, lang)
                problem = bibliography_data.problem
                if problem:
                    report.error(
                        "gate.bib.invalid",
                        problem,
                        file=str(bib_path),
                        line=bibliography_data.problem_line,
                    )
                known_keys = set() if problem else set(bibliography_data.keys)
                if not known_keys and not problem:
                    bare = citations_without_bibliography(body_text, fm_offset)
                    if bare:
                        report.error(
                            "gate.bib.empty",
                            t("gate.bib.empty", lang,
                              name=Path(bib_path).name, count=len(bare)),
                    line=bare[0],
                        )
                cite_issues = citation_key_issues(body_text, known_keys, fm_offset, lang)
                if cite_issues:
                    for line_no, why in cite_issues:
                        report.error(
                            "gate.citation.key",
                            t("gate.line", lang,
                              line=line_no, tag=t("gate.tag.citation_key", lang), why=why),
                            line=line_no,
                        )
                elif not problem and known_keys:
                    active_csl: Path | None = None
                    if fm_data.get("csl"):
                        active_csl = resolve_builtin_csl(str(fm_data["csl"]))
                    else:
                        from md_to_word.config import (
                            default_csl_path,
                            default_csl_path_for_lang,
                            lang_from_proofing,
                        )

                        declared = lang_from_proofing(spec.proofing_lang) if spec else None
                        active_csl = (
                            default_csl_path_for_lang(declared)
                            if declared else default_csl_path(md_text)
                        )
                    _warn_polyphonic_literal_authors(
                        report, bibliography_data.entries, Path(bib_path), active_csl,
                        body_text, fm_offset, lang,
                    )
        else:
            bare_cites = citations_without_bibliography(body_text, fm_offset)
            if bare_cites:
                sep = t("gate.list_sep", lang)
                shown = sep.join(t("gate.line_item", lang, line=n) for n in bare_cites[:5])
                report.error(
                    "gate.citation.no_bibliography",
                    t("gate.citation.no_bibliography", lang,
                      count=len(bare_cites), shown=shown),
                    line=bare_cites[0],
                )

    # 1d. 手写文献列表：不在样式表里，格式无从谈起。不阻断（可能是未完成的草稿），
    #     但必须说一声——否则交付时才发现列表是正文样式、且和生成的那份并存。
    lines = visible.split("\n")
    title_re = re.compile(r"^\s*%%\s*参考文献标题(?:\s|$)")
    entry_re = re.compile(r"^\s*(?:\[\d+\]|［\d+］|\d+[.、]\s*\S)")
    for idx, line in enumerate(lines):
        if not title_re.match(line):
            continue
        count = 0
        for follow in lines[idx + 1: idx + 41]:
            if title_re.match(follow) or follow.lstrip().startswith("#"):
                break
            if entry_re.match(follow):
                count += 1
        if count >= 2:
            report.warning(
                "gate.bib.handwritten",
                t("gate.bib.handwritten", lang, line=idx + 1, count=count),
                line=idx + 1,
            )

    # 1e. 编号格式用了 {c}（章号），稿件却没说按章编号：两个文件各写一半，等式不成立
    #     正文与附录两行都要查：附录里「按附录标识编号」同样依赖 {c}。
    for attr, name_key in (
        ("equation_number_format", "spec.line.equation_format"),
        ("appendix_equation_number_format", "spec.line.appendix_equation_format"),
    ):
        eq_format = getattr(spec, attr, "") or ""
        if "{c}" not in eq_format:
            continue
        crossref = fm_data.get("crossref") if isinstance(fm_data, dict) else None
        by_chapter = isinstance(crossref, dict) and bool(crossref.get("chapters"))
        if not by_chapter:
            report.error(
                "gate.equation.chapters",
                t("gate.equation.chapters", lang, fmt=eq_format, name=t(name_key, lang)),
                line=None,
            )

    # 1f. 文档网格：声明的行数超过版心能放下的行数时兑现不了，而且结果比不声明还差
    if spec and spec.doc_grid_lines:
        limit = max_doc_grid_lines(spec)
        if limit and spec.doc_grid_lines > limit:
            report.warning(
                "gate.doc_grid.unreachable",
                t("gate.doc_grid.unreachable", lang, want=spec.doc_grid_lines, limit=limit),
                line=None,
            )

    # 2. 图片路径与存在性（与读取器共用同一套目标语法）
    content_w_cm = content_width_cm(spec) if spec is not None else None
    content_h_cm = content_height_cm(spec) if spec is not None else None
    for i, line in enumerate(visible.split("\n"), 1):
        m = IMAGE_LINE_RE.match(line.strip())
        if m is None:
            continue
        raw_path = image_target(m.group("path"))
        # 远程图片本引擎不下载：放过去只会在写出阶段把它当本地路径，报成"磁盘满"
        if raw_path.startswith(("http://", "https://", "data:")):
            report.error(
                "gate.image.remote",
                t("gate.image.remote", lang, line=i, path=raw_path[:60]),
                line=i,
            )
            continue
        # 存在性检查
        clean_path = raw_path
        img_file = md_path.parent / clean_path
        if not img_file.exists():
            report.error(
                "gate.image.missing",
                t("gate.image.missing", lang, line=i, path=clean_path),
                line=i,
            )
            continue
        # 格式检查：Word 的内联图片只认位图，PDF 由导出流程在渲染阶段转成位图。
        # 其余格式（svg、webp、eps…）python-docx 会抛 UnrecognizedImageError——
        # 一屏 traceback、没有行号，所以在这里拦下并给出改法。
        suffix = img_file.suffix.lower()
        if suffix == PDF_SUFFIX:
            try:
                pages = page_count(img_file)
            except PdfFigureError as exc:
                report.error(
                    "gate.image.pdf_unreadable",
                    t("gate.image.pdf_unreadable", lang, line=i, path=clean_path, err=exc),
                    line=i,
                )
            else:
                if pages > 1:
                    report.warning(
                        "gate.image.pdf_multipage",
                        t("gate.image.pdf_multipage", lang, line=i, path=clean_path, pages=pages),
                        line=i,
                    )
                if content_w_cm and content_h_cm:
                    try:
                        page_w, page_h = page_size_pt(img_file)
                    except PdfFigureError:
                        pass
                    else:
                        issue = _image_size_issue(
                            m.group("attrs") or "",
                            page_w * 2.54 / 72.0, page_h / page_w,
                            content_w_cm, content_h_cm, lang,
                        )
                        if issue:
                            report.error(issue[0], issue[1], line=i)
        elif suffix not in RASTER_SUFFIXES:
            report.error(
                "gate.image.unsupported",
                t("gate.image.unsupported", lang, line=i, path=clean_path, ext=suffix or t("common.no_suffix", lang)),
                line=i,
            )
        else:
            # 扩展名对不代表文件能解码：把 txt 改名成 .png 很常见，python-docx
            # 会在写出阶段抛 UnrecognizedImageError，最后被误报成“工具缺陷”。
            try:
                image = DocxImage.from_file(str(img_file))
            except (
                UnrecognizedImageError, InvalidImageStreamError,
                UnexpectedEndOfFileError, OSError, ValueError,
            ) as exc:
                report.error(
                    "gate.image.unreadable",
                    t(
                        "gate.image.unreadable", lang,
                        line=i, path=clean_path, err=type(exc).__name__,
                    ),
                    line=i,
                )
            else:
                if content_w_cm and content_h_cm and image.width > 0 and image.height > 0:
                    issue = _image_size_issue(
                        m.group("attrs") or "",
                        Emu(image.width).cm, image.height / image.width,
                        content_w_cm, content_h_cm, lang,
                    )
                    if issue:
                        report.error(issue[0], issue[1], line=i)

    # 2b. 图片必须独立成行：行内图片不会落成图段，只会印出一个 `!`
    for i, line in enumerate(visible.split("\n"), 1):
        stripped = line.strip()
        if not IMAGE_HINT_RE.search(line):
            continue
        if IMAGE_LINE_RE.fullmatch(stripped) is None:
            report.error("gate.image.inline", t("gate.image.inline", lang, line=i), line=i)

    # 2c. 脚注：引用必须有定义；定义不能重复；定义了却没人引用要说一声。
    lines = visible.split("\n")
    defined: dict[str, int] = {}
    for i, line in enumerate(lines, 1):
        m = re.match(r"^\s*\[\^([^\]]+)\]:", line)
        if not m:
            continue
        label = m.group(1)
        if label in defined:
            report.error(
                "gate.footnote.duplicate",
                t("gate.footnote.duplicate", lang, line=i, label=label, first=defined[label]),
                line=i,
            )
        else:
            defined[label] = i
        if _contains_math(parse_inlines(line[m.end():])):
            report.error(
                "gate.footnote.math",
                t("gate.footnote.math", lang, line=i),
                line=i,
            )
        # 下一行若缩进，Markdown 会把它当成这条脚注的续行；本引擎只读单行，
        # 续行会被排成正文——宁可报错，也不能让注释的后半句悄悄跑到正文里。
        if i < len(lines) and lines[i].strip() and lines[i][:1] in (" ", "\t"):
            report.error(
                "gate.footnote.multiline",
                t("gate.footnote.multiline", lang, line=i),
                line=i,
            )
    referenced: set[str] = set()
    for i, line in enumerate(lines, 1):
        for label in re.findall(r"\[\^([^\]]+)\](?!:)", line):
            referenced.add(label)
            if label not in defined:
                report.error(
                    "gate.footnote.undefined",
                    t("gate.footnote.undefined", lang, line=i, label=label),
                    line=i,
                )
    for label, line_no in defined.items():
        if label not in referenced:
            report.warning(
                "gate.footnote.unused",
                t("gate.footnote.unused", lang, line=line_no, label=label),
                line=line_no,
            )

    # 2d. 表格行缺少行尾竖线：那一行会掉出表格、变成正文，竖线原样印出来
    for i, line in enumerate(visible.split("\n"), 1):
        stripped = line.strip()
        if stripped.startswith("|") and not stripped.endswith("|"):
            report.error(
                "gate.table.row_unclosed",
                t("gate.table.row_unclosed", lang, line=i),
                line=i,
            )

    # 2e. 样式行 `%%` 后面必须有空白，否则整行原样印成正文。
    #     空白种类不挑（半角、全角、制表符都收，与读取器同一条规则）；这里只管
    #     「一个空白都没有」——读取器接受行首缩进，所以判断前先去掉缩进，
    #     否则 `  %%文档标题` 会带着两个百分号印进正文而没人拦。
    for i, line in enumerate(visible.split("\n"), 1):
        stripped = line.lstrip()
        if stripped.startswith("%%") and (
            len(stripped) == 2 or not stripped[2].isspace()
        ):
            report.error(
                "gate.style_line.no_space",
                t("gate.style_line.no_space", lang, line=i),
                line=i,
            )

    # 2f. 分节标记只接受一个节名；节名必须是格式文件声明过的角色。
    #     写法不对或名字不存在时，读取器/写出器就没法给这一节定外观，必须在导前拦下。
    declared_roles = list(spec.section_roles) if spec is not None else []
    for i, line in enumerate(visible.split("\n"), 1):
        m = re.search(r"\{\{<\s*section\b([^>]*)>\}\}", line)
        if not m:
            continue
        try:
            role = parse_section_arg(m.group(1))
        except SectionSyntaxError as exc:
            report.error(
                "gate.section.argument",
                t("gate.section.argument", lang, line=i, arg=exc.arg),
                line=i,
            )
            continue
        if role is None or spec is None or role in spec.section_roles:
            continue
        report.error(
            "gate.section.role_unknown",
            t("gate.section.role_unknown", lang, line=i, role=role,
              roles=(", " if lang == "en" else "、").join(declared_roles)
              or t("common.none", lang)),
            line=i,
        )

    # 3. Obsidian WikiLinks 与 4. LaTeX 分页符：代码里是数据，不是写法。
    # 行内代码同样要掩：讲 Markdown 的稿子会用反引号演示 `[[x]]` / `\newpage`。
    for i, line in enumerate(visible.split("\n"), 1):
        if re.search(r"!\[\[.*?\]\]|\[\[.*?\]\]", line):
            report.error("gate.wikilink", t("gate.wikilink", lang, line=i), line=i)
        elif re.search(r"\\(?:newpage|pagebreak|clearpage)", line):
            report.error("gate.latex.pagebreak", t("gate.latex.pagebreak", lang, line=i), line=i)

    # 4b. 本引擎没实现的 Markdown 方言：写了不会报错，只会把原始语法印进成品
    for line_no, why in dialect_issues(md_text, lang):
        report.error(
            "gate.tag.unsupported_syntax",
            t("gate.line", lang, line=line_no,
              tag=t("gate.tag.unsupported_syntax", lang), why=why),
            line=line_no,
        )

    # 4c. 交叉引用写成了引文方括号：`[@eq-x]` 会被当条目去查，渲染期才炸
    for line_no, why in bracketed_crossref_issues(md_text, lang=lang):
        report.error(
            "gate.crossref.syntax",
            t("gate.line", lang, line=line_no,
              tag=t("gate.tag.crossref_syntax", lang), why=why),
            line=line_no,
        )

    # 4d. 括号引文里有多余或漏逗号的文字：读取器拒绝它，不能静默丢字
    for line_no, snippet in citation_syntax_issues(md_text):
        report.error(
            "gate.citation.syntax",
            t("gate.line", lang, line=line_no,
              tag=t("gate.tag.citation_syntax", lang),
              why=t("gate.citation.syntax", lang, snippet=snippet)),
            line=line_no,
        )

    # 5. 块级标记空行分隔
    for line_no, why in block_marker_issues(md_text, lang):
        report.error(
            "gate.block_marker",
            t("gate.line", lang, line=line_no,
              tag=t("gate.tag.block_marker", lang), why=why),
            line=line_no,
        )

    # 6. 未知短代码
    for line_no, why in unknown_shortcode_issues(md_text):
        report.error(
            "gate.shortcode.unknown",
            t("gate.line", lang, line=line_no,
              tag=t("gate.tag.unknown_shortcode", lang), why=why),
            line=line_no,
        )

    # 7. 分节符后又写分页：多顶出一页空白。看得见，只提醒
    _group_warn(report, "gate.section.pagebreak_after", t("gate.tag.section_marker", lang),
                section_pagebreak_issues(md_text, lang), lang)

    # 8. 标题层级：跳级会让大纲级别错位，但内容与样式都还在，提醒即可
    _group_warn(report, "gate.heading.level", t("gate.tag.heading", lang), heading_issues(md_text, lang), lang)

    # 8b. 列表层级：超过三级的结构无法落成可读缩进，直接阻断而非静默压平
    for line_no, why in list_depth_issues(md_text, lang):
        report.error(
            "gate.list.depth",
            t("gate.line", lang, line=line_no,
              tag=t("gate.tag.list_depth", lang), why=why),
            line=line_no,
        )

    # 9. 未定义交叉引用标签
    for line_no, why in undefined_crossref_issues(md_text, lang=lang):
        report.error(
            "gate.crossref.undefined",
            t("gate.line", lang, line=line_no, tag=t("gate.tag.crossref", lang), why=why),
            line=line_no,
        )

    # 10. 畸变表格
    for line_no, why in malformed_table_issues(md_text, lang):
        report.error(
            "gate.table.malformed",
            t("gate.line", lang, line=line_no, tag=t("gate.tag.table", lang), why=why),
            line=line_no,
        )

    # 10b. 公式标签重复：两条公式共用一个标签，后面那条的编号会盖掉前面，引用只能指到一条
    labels_seen: dict[str, int] = {}
    for i, line in enumerate(visible.split("\n"), 1):
        for label in re.findall(r"\{#(eq-[\w:.\-]+)\}", line):
            if label in labels_seen:
                report.error(
                    "gate.equation.duplicate_label",
                    t("gate.equation.duplicate_label", lang, label=label,
                      first=labels_seen[label], line=i),
                    line=i,
                )
            else:
                labels_seen[label] = i

    # 10c. 按章编号时，第一个一级标题之前的公式会编成「0-1」
    crossref = fm_data.get("crossref") if isinstance(fm_data, dict) else None
    if isinstance(crossref, dict) and crossref.get("chapters"):
        # 与写出器同一条判据：是否按章由**生效的编号格式**里有没有 `{c}` 决定。
        # `crossref.chapters: true` 只是默认格式的依据；格式文件显式写了连续编号
        # （`公式编号格式：（{n}）`）时，写出器不会分章，预检也不能拿 YAML 的开关拦。
        eq_format = getattr(spec, "equation_number_format", "") or ""
        chaptered = ("{c}" in eq_format) if eq_format else True
        # 用掩码文本扫：围栏/行内代码里的 `$$…{#eq-…}` 是语法示例，不是公式；
        # 代码里的 `# 标题` 也不能冒充一级标题。这里不能用 `visible`——它连
        # 显示公式一起掩了，`$$` 消失后这条判据就永远不命中。
        # 只扫正文：YAML 注释里的 `# 第二章` / `# 附录 A` 不是标题。行号要加上
        # frontmatter 占掉的行数，否则会把 YAML 行号报给作者。
        scan_text = mask_code(body_text)
        # 标题判据与读取器、heading_issues 一致：先 strip 再看 `# `，缩进标题也算。
        heading_re = re.compile(r"^\s*#\s+(.*)$")
        if chaptered:
            seen_heading = False
            for i, line in enumerate(scan_text.split("\n"), fm_offset + 1):
                if heading_re.match(line):
                    seen_heading = True
                elif not seen_heading and _closes_labeled_display_math(line):
                    # 按章编号时它前面还没有一级标题，拿不到章号；写出器会硬失败，
                    # 预检按 error 拦（与 duplicate_label 同级）
                    report.error(
                        "gate.equation.before_chapter",
                        t("gate.equation.before_chapter", lang, line=i),
                        line=i,
                    )

            # 10d. 标题里手写的章号与一级标题序号不一致：编号取序号，不读手写数字。
            # 与写出器同一条判据——附录不占正文章号；其余每个一级标题都算一章。
            chapter_issues = []
            chapter = 0
            for i, line in enumerate(scan_text.split("\n"), fm_offset + 1):
                match = heading_re.match(line)
                if match is None:
                    continue
                title = inline_plain_text(parse_inlines(
                    strip_heading_closing_hashes(UNLISTED_ATTR_RE.sub("", match.group(1)))
                ))
                if appendix_label(title) is not None:
                    continue
                chapter += 1
                written = chapter_number_in_title(title)
                if written is not None and written != chapter:
                    chapter_issues.append((
                        i,
                        t("gate.heading.chapter_mismatch", lang,
                          title=title[:30], written=written, actual=chapter),
                    ))
            _group_warn(report, "gate.heading.chapter_number",
                        t("gate.tag.heading", lang), chapter_issues, lang)

        # 10e. 附录里有带标签的公式，标题却没写标识：`{c}` 不替作者补 A、B、C。
        # 只看生效的附录编号格式：附录没单独写时沿用生效的正文格式（写出器同一条
        # `appendix or body`），正文显式连续编号不该把这条判据一起关掉。
        appendix_fmt = getattr(spec, "appendix_equation_number_format", "") or ""
        appendix_chaptered = ("{c}" in appendix_fmt) if appendix_fmt else chaptered
        if appendix_chaptered:
            unlabelled_at: int | None = None
            for i, line in enumerate(scan_text.split("\n"), fm_offset + 1):
                match = heading_re.match(line)
                if match is not None:
                    title = inline_plain_text(parse_inlines(
                        strip_heading_closing_hashes(UNLISTED_ATTR_RE.sub("", match.group(1)))
                    ))
                    unlabelled_at = i if appendix_label(title) == "" else None
                    continue
                # 写出器只给 Equation 块编号：标签前必须以 `$$` 收尾才算公式。
                # 正文里演示 `{#eq-2}` 写法不是公式，不能据此拦稿。
                if unlabelled_at is not None and _closes_labeled_display_math(line):
                    report.error(
                        "gate.appendix.label_missing",
                        t("gate.appendix.label_missing", lang, line=unlabelled_at),
                        line=unlabelled_at,
                    )
                    unlabelled_at = None

    # 11. 图表题注邻近性：题注离表格/图片远了，样式仍会生效，只是位置不对，提醒即可
    _group_warn(report, "gate.caption.adjacency", t("gate.tag.caption_adjacency", lang),
                caption_adjacency_issues(md_text, lang), lang)

    # 11b. 折行段落：按「一行一段」读取会拆成几段，每段都吃一次首行缩进，看得见但内容没丢
    _group_warn(report, "gate.paragraph.soft_wrap", t("gate.tag.soft_wrap", lang),
                [(line_no, t("gate.soft_wrap", lang, snippet=snippet))
                 for line_no, snippet in soft_wrap_issues(md_text)], lang)

    # 11c. 公式里的裸 `%`：LaTeX 当注释起始，后面整段静默消失
    for line_no, snippet in math_comment_issues(md_text):
        report.error(
            "gate.math.comment",
            t("gate.line", lang, line=line_no,
              tag=t("gate.tag.math_comment", lang),
              why=t("gate.math.comment", lang, snippet=snippet)),
            line=line_no,
        )

    # 11d. 公式花括号不配对：转换器不报错，只会静默丢内容
    for line_no, snippet in unbalanced_math_issues(md_text):
        report.error(
            "gate.equation.brace",
            t("gate.line", lang, line=line_no,
              tag=t("gate.tag.equation_brace", lang),
              why=t("gate.equation.brace", lang, snippet=snippet)),
            line=line_no,
        )

    # 11d. 星号形态像强调、却没被解析成强调：这些星号会原样印出。词内乘号本来就是字面
    # 星号，只提醒不阻断，并给出去路
    _group_warn(report, "gate.emphasis.literal_asterisk", t("gate.tag.literal_asterisk", lang),
                [(line_no, t("gate.literal_asterisk", lang, snippet=snippet))
                 for line_no, snippet in literal_asterisk_issues(md_text)], lang)

    # 12. `\tag{}` 公式编号（不认这个写法，整条公式退化成字面文本）
    for line_no, snippet in latex_tag_issues(md_text):
        report.error(
            "gate.equation.latex_tag",
            t("gate.line", lang, line=line_no,
              tag=t("gate.tag.equation_number", lang),
              why=t("gate.latex.tag", lang, snippet=snippet)),
            line=line_no,
        )

    # 12b. 图片宽度写法：与版心无关，畸形值不能留到读取器里抛 ValueError
    for line_no, code, why in image_width_syntax_issues(md_text, lang):
        report.error(code, why, line=line_no)

    # 13/14. 依赖格式要求文件的两道门禁
    if spec is not None:
        width_cm = content_width_cm(spec)
        # 12c. 列宽比例算出过窄的列：只提醒，不替作者改比例
        _group_warn(report, "gate.table.column_narrow", t("gate.tag.table", lang),
                    table_column_width_issues(md_text, width_cm, lang), lang)

        # 13. 没有页边距就算不出版心；声明过 width 时要说清未校验。
        if not width_cm and has_declared_image_width(md_text):
            report.warning(
                "gate.image_width.no_margins",
                t("gate.image_width.no_margins", lang),
                line=None,
            )

        # 14. 稿件结构 vs 要求文件声明的样式（缺一条就静默回退默认样式）
        for line_no, why in required_style_issues(md_text, spec, fm_data, lang):
            report.error(
                "gate.style.missing",
                t("gate.line", lang, line=line_no,
                  tag=t("gate.tag.style_missing", lang), why=why),
                line=line_no,
            )

        # 14a. {.unlisted} / {不入目录} 与 {样式标题:Heading ...} 并用提醒（非阻断）
        if _has_heading_styleref(spec):
            _, body = split_frontmatter(md_text)
            body_start = md_text.count("\n") - body.count("\n") + 1
            for offset_idx, raw_line in enumerate(mask_code_fences(body).split("\n")):
                m_unlisted = re.match(
                    r"^\s*(#{1,6})\s+(.*?)\s*\{(?:\.unlisted|不入目录)\}\s*$",
                    raw_line,
                )
                if m_unlisted:
                    title = strip_heading_closing_hashes(m_unlisted.group(2))
                    if title:
                        report.warning(
                            "gate.heading.unlisted_with_styleref",
                            t("gate.heading.unlisted_with_styleref", lang,
                              line=body_start + offset_idx, title=title[:30]),
                            line=body_start + offset_idx,
                        )

    # 14b. `:::` 不是本工具的写法
    for line_no, line in enumerate(visible.split("\n"), 1):
        if re.match(r"^\s*:::", line):
            report.error(
                "gate.style.triple_colon",
                t("gate.line", lang, line=line_no,
                  tag=t("gate.tag.style_line", lang),
                  why=t("gate.style.triple_colon", lang)),
                line=line_no,
            )

    # 14c. 题注写进图片的方括号里：方括号只放无障碍替代文字
    for line_no, line in enumerate(visible.split("\n"), 1):
        m = re.search(r"!\[([^\]]+)\]\(", line)
        if m and re.match(r"^\s*(?:图|圖|表|Figure|Table)\s*\d", m.group(1)):
            report.error(
                "gate.caption.in_alt",
                t("gate.line", lang, line=line_no,
                  tag=t("gate.tag.caption_image", lang),
                  why=t("gate.caption.in_alt", lang, text=m.group(1).strip())),
                line=line_no,
            )

    # 14d. 文献区标题：列表是引擎生成的，标题得稿子里用 `%% 参考文献标题` 写。
    # 认名字走词表：中文 `参考文献标题` 与英文 `References Title` 都指向同一个样式。
    # 写成中文字面量正则，英文稿写了 `%% References Title …` 照样被提醒
    # 「没写抬头」——而让他补的正是他已经写了的那一行，按提示改也清不掉。
    if isinstance(fm_data, dict) and fm_data.get("bibliography"):
        # 插点只在正文里算：YAML block scalar 里的 `%% 参考文献标题` 不是样式行。
        has_style_title = any(
            resolved == "References Title" for _, resolved in style_line_names(body_text)
        )
        if not has_style_title:
            # 有引文却没有插点，条目会无处安放——这是静默错输出，按阻断处理。
            # 引文判据走解析后的模型，与流水线读模型是同一套：`[@a]`、`[-@a]`、
            # 叙述式 `@a`、脚注都算；YAML 注释、display math、图片 alt 里的 `@`
            # 不是引文。预检另写一套正则，迟早和读取器对不上。
            from md_to_word.transform.citations import cited_keys

            try:
                cited = bool(cited_keys(read_markdown(body_text, citation_keys=known_keys)))
            except (MarkdownError, CitationSyntaxError):
                # 稿子读不成模型时已有具体门禁报错；这里不抢答，更不能冒成内部错误。
                cited = False
            if cited:
                # 没有引文时条目本来就是空的，标题写不写都不影响产物，不必提醒。
                report.error("gate.bib.title_missing", t("gate.bib.title_missing", lang),
                             line=None)

    # 15. 段落样式行 `%% 样式名 内容`
    for line_no, why in style_line_issues(md_text, lang):
        report.error(
            "gate.style_line.invalid",
            t("gate.line", lang, line=line_no,
              tag=t("gate.tag.style_line", lang), why=why),
            line=line_no,
        )

    return report
