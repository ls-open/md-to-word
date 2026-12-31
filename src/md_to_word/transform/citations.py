"""md_to_word.transform.citations — 文献引用的编译（CSL）。

CSL 渲染由 `md_to_word.csl` 完成：引擎是项目自有源码，语义规则直接写在引擎方法中。
BibTeX / CSL-JSON 先解析成条目（见 transform/bibtex.py），再交给引擎。

已知边界：叙述式引用（`@key` 作句子主语）只处理单条作者-年份引文，且样式本次渲染以
作者开头：把渲染期捕获的作者段移到样式自己的 layout 括号外，括号内保留年份、定位符等
其余部分。括号与分隔符都取自样式本身，所以全角/半角标点不需要逐样式特判。数字制
（与括号式相同）、括号里除作者外没有内容（如无定位符的 MLA）、作者不在开头的样式
保持括号式原样。`[-@key]`（只出年份）走条目级的 suppress-author：照常渲染后去掉这次
渲染出的作者段，数字制里与普通引用相同。这条边界写在手册里，不藏着。

分阶段：`csl/` 负责求值、排序、样式画像（`profile.py`）、消歧
（`disambiguation.py`）、结构化数字引用组装（`structured_output.py`）、运行输出
归一化（`output.py`，年份折叠、标点、年份后缀等）和 GB/T 文种分组
（`sort_policy.py`）；本文件只做文档级编排与公开 API。
"""

from __future__ import annotations

import dataclasses
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable, Sequence

from md_to_word.csl import (
    Citation, CitationItem, CitationStylesBibliography, CitationStylesStyle, formatter,
)
from md_to_word.csl.formatter.segments import (
    join_segments, merge_segments, replace_first, segments_text, slice_segments,
    strip_prefix, strip_suffix, to_segments,
)
from md_to_word.csl.features import CslFeatureError, CslParseError, check_style
from md_to_word.csl.source import Locator
from md_to_word.csl.source.json import CiteProcJSON

from md_to_word.transform.biblio import parse_bibliography
from md_to_word.csl.profile import StyleProfile
from md_to_word.csl.output import (
    _as_narrative_segments, _collapse_numeric_segments,
    _expand_range, _join_dates, _merge_period_segments,
    _normalize_spaces_segments, _punctuation_in_quote_segments,
    _strip_author_segments, separate_first_field,
)
from md_to_word.csl.structured_output import (
    assemble_numeric_citation, layout_run_format, rendered_item,
)
from md_to_word.csl.sort_policy import _language_group
from md_to_word.csl.disambiguation import (
    BASE, StyleCloner, Variant, _suffix_label, groups,
    max_extra_names, name_variants, resolve_given_variants, with_names,
)
from md_to_word.i18n import t

from md_to_word.csl.model_context import (
    AUTO_YEAR_SUFFIX,
    CITATION_ITEM_OUTPUTS,
    DISAMBIGUATE_KEYS as _DISAMBIGUATE_KEYS,
    FIRST_NAMES,
    SUBSTITUTE_NAME_PARTS,
    _script_language,
)
from md_to_word.csl.string import LINE_BREAK


class CitationError(RuntimeError):
    """文献库或 CSL 样式无法使用。"""


@dataclasses.dataclass(frozen=True)
class CiteRequest:
    """One citation item: the key plus what the author wrote around it.

    The public API still accepts the historical positional tuple
    `(key, locator, prefix, label, suppress-author)`, but inside the engine
    there is one named shape. `len(pair) > 3` scattered through the renderer is
    how a label silently became a prefix.
    """

    key: str
    locator: str = ""
    prefix: str = ""
    label: str = "page"
    suppress_author: bool = False

    @classmethod
    def coerce(cls, value) -> "CiteRequest":
        if isinstance(value, cls):
            return value
        parts = tuple(value)
        if not parts:
            raise CitationError("citation item has no key")
        def text(index: int, default: str = "") -> str:
            if len(parts) <= index or parts[index] is None:
                return default
            return str(parts[index])

        return cls(
            key=text(0),
            locator=text(1),
            prefix=text(2),
            label=text(3, "page"),
            suppress_author=bool(parts[4]) if len(parts) > 4 else False,
        )


class CitationEngine:
    """一份文献库 + 一个 CSL 样式 = 一个渲染器。"""

    def __init__(
        self, bib_text: str, csl_path: Path | str, lang: str = "zh",
        citation_lang: str | None = None,
        *, entries: Sequence[dict] | None = None,
    ) -> None:
        self.lang = lang
        # 消息语言与引文语言是两件事：`--lang en` 只该改提示语，不该把中文稿的
        # CSL term 换成英文（反之亦然）。流水线把文档语言单独传进来。
        self.citation_lang = citation_lang or lang
        # BibTeX / BibLaTeX 与 CSL-JSON 走同一个入口（按内容判断，不看扩展名）。
        self.entries = list(entries) if entries is not None else parse_bibliography(bib_text, lang)
        if not self.entries:
            raise CitationError(t("citations.empty_library", lang))
        try:
            check_style(csl_path)
        except CslParseError as exc:
            raise CitationError(t(
                "citations.style_unparsable", lang, path=csl_path, err=exc.err,
            )) from exc
        except CslFeatureError as exc:
            raise CitationError(t(
                "citations.style_unsupported", lang,
                feature="; ".join(exc.errors), path=csl_path,
            )) from exc
        self._style_locale = "en-US" if self.citation_lang == "en" else None
        try:
            style = CitationStylesStyle(str(csl_path), locale=self._style_locale)
        except Exception as exc:  # 样式文件本身有问题
            raise CitationError(t("citations.style_unparsable", lang, path=csl_path, err=exc)) from exc
        # segments 而不是 plain：CSL 里的斜体、上标（Nature 的引文编号就是上标）
        # 直接作为 run 属性返回，写出器不用再从标记串里还原。
        self._style = style
        # en-US 的 locale 声明 punctuation-in-quote="true"：引号后的句点/逗号进引号内。
        self._punctuation_in_quote = str(
            style.root.get_locale_option("punctuation-in-quote")
        ).lower() == "true"
        # 条目数据只解析一次：CiteProcJSON 会把每条字符串拆成结构化 run，120 条就要
        # 几毫秒。原先每次试探渲染都重建一遍，reserve() 的耗时基本都是它。
        self._source = CiteProcJSON(self.entries)
        self._name_sources: dict[tuple, CiteProcJSON] = {}
        self._cloned_styles: dict[tuple[int, int], CitationStylesStyle] = {}
        self._bibliography = CitationStylesBibliography(
            style, self._source, formatter.segments
        )
        self._known = {entry["id"] for entry in self.entries}
        self._rendered: dict[tuple, str] = {}
        self._order: list[str] = []          # 首次引用顺序（数字制就用它）
        self._by_key = {entry["id"]: entry for entry in self.entries}
        style_text = Path(csl_path).read_text(encoding="utf-8")
        # One record for every style fact. Regexes over the raw XML used to be
        # a second, subtly different reader of the parsed tree.
        profile = StyleProfile.read(self._style, style_text)
        self._profile = profile
        self._citation_names_count = profile.names_count
        self._number_prefix, self._number_suffix = profile.number_affixes
        self._first_field_column = profile.first_field_column
        # 排序交给引擎：`<key>` 指向的是宏，按名字猜类别会漏掉 `issued-year`、
        # `responsability` 这类宏名。引擎的 `Sort` 会真的渲染宏，并按
        # `names-min` / `sort="descending"` 求值。
        self._bib_sort = profile.bibliography_sort
        self._bib_layout = profile.bibliography_layout
        # 空串是规范里的一种写法（重复作者整个不印），不能和「没设置」混为一谈。
        self._substitute = profile.substitute
        self._cite_sort = profile.citation_sort
        self._cite_layout = profile.citation_layout
        self._renders_citation_number = profile.renders_citation_number
        self._numbers: dict[str, int] | None = None
        # 只有 GB/T 7714 的著者-年制要求按文种分组；数字制仍按引用顺序。
        self._gbt_language_groups = profile.gbt_language_groups
        self._year_suffix = profile.year_suffix
        self._add_names = profile.add_names
        self._collapse = profile.collapse in (
            "year", "year-suffix", "year-suffix-ranged")
        # `year-suffix` 只省略重复年份（`2020a, b, c`）；把后缀折成区间是
        # `year-suffix-ranged` 的事，前者的 `a–c` 不符合规范。
        self._collapse_mode = profile.collapse
        # 同一作者组内部的年份分隔（`collapse="year"` 下默认 `, `；样式声明
        # `after-collapse-delimiter` 时组内跟随 layout delimiter）与折叠组之后的
        # 组间分隔分开记。
        self._collapse_delimiter = profile.collapse_delimiter
        self._group_collapse_delimiter = profile.after_collapse_delimiter
        # 数字制的连续编号合并：方括号形态（GB/T、IEEE）与上标形态（Nature、AMA）
        self._numeric = profile.numeric
        layout_el = profile.citation_layout
        layout_attrs = set(layout_el.attrib) if layout_el is not None else set()
        self._numeric_locator_delimiters = bool(
            self._numeric
            and profile.collapse == "citation-number"
            and profile.citation_options.get("after-collapse-delimiter") is not None
            and profile.after_collapse_delimiter != profile.layout[2]
            and layout_attrs <= {"prefix", "suffix", "delimiter", "locale"}
        )
        self._expand_pages = profile.page_range_format == "expanded"
        self._add_givenname = profile.add_givenname
        # by-cite 只按引用消歧；其余四种规则连「名字」一起消歧（APA 用的就是后者）
        self._rule_names = profile.rule_names
        self._initials_all = profile.initials_all
        self._initials_only = profile.initials_only
        # 消歧补的首字母要跟样式一致（`.`/`. `/`""`，连字符缩写与否）。
        self._initialize_with = profile.initialize_with
        self._initialize_with_set = profile.initialize_with_set
        self._initialize_with_hyphen = profile.initialize_with_hyphen
        self._name_as_sort_order = profile.name_as_sort_order
        self._sort_separator = profile.sort_separator
        # 数字制样式（30 份里 19 份）没有任何消歧设置：reserve() 的逐条探针渲染
        # 只为消歧服务，样式不用就可以整段跳过。
        self._needs_disambiguation = profile.needs_disambiguation
        self._cloner = StyleCloner(style_text, profile.et_al_use_first)
        self._layout = profile.layout
        # 哪一节没有显式渲染 year-suffix，那一节的隐式后缀由引擎贴在 issued 年份后面
        self._auto_citation_year_suffix = not profile.renders_citation_year_suffix
        self._auto_bibliography_year_suffix = not profile.renders_bibliography_year_suffix
        self._variants: dict[str, Variant] = {}
        self._variant_cache: dict[tuple, str] = {}
        self._disambiguate_keys: set[str] = set()

    def reserve(self, keys: Iterable[str]) -> None:
        """过一遍消歧，必须在第一次 cite 之前调用。

        CSL 的顺序是：补首字母 → 补名字 → `<if disambiguate="true">` → 年份后缀。
        前两条落在引用的**名字形态**上（样式副本/临时名），第三条通过上下文激活样式的
        `disambiguate="true"` 条件分支，第四条落在**条目数据**上（`year-suffix`）。

        首字母在 `primary-name*` 规则下是名字级的：同姓不同人即使年份不同也要补（APA 8.20），
        所以按「第一作者姓」分组判定；在 `by-cite` 规则（如 MLA、Harvard）下仅对撞车的引用组补。
        """
        keys = list(keys)
        self._assign_numbers(keys)
        if not self._needs_disambiguation:
            return
        cited = [key for key in dict.fromkeys(keys) if key in self._known]
        if not cited:
            return

        self._disambiguate_keys = set()
        if self._add_givenname:
            if self._rule_names:
                for key, variant in name_variants(
                        cited, self._by_key, initials_only=self._initials_only,
                        initialize_with_set=self._initialize_with_set).items():
                    self._variants[key] = variant
            else:
                for group in groups({k: segments_text(self._render_single(k, self._variant(k))) for k in cited}):
                    for key, variant in resolve_given_variants(
                            group, self._by_key,
                            initials_only=self._initials_only,
                            initialize_with_set=self._initialize_with_set).items():
                        self._variants[key] = variant

        if self._add_givenname and not self._rule_names:
            # by-cite：首位作者同名时，CSL 要求继续把第 2、3…位作者展开成全名，
            # 直到这组引用能分开。逐位尝试，取第一个能让全组都不同的位次。
            pending = groups({
                k: segments_text(self._render_single(k, self._variant(k)))
                for k in cited
            })
            for group in pending:
                max_names = max(
                    len(self._by_key[k].get("author") or self._by_key[k].get("editor") or [])
                    for k in group
                )
                for index in range(1, max_names):
                    base = self._variant(group[0])
                    variant = Variant(
                        full_given_at=index,
                        initials=base.initials,
                        full_names=base.full_names,
                        extra_names=base.extra_names,
                        names_index=base.names_index,
                    )
                    texts = {
                        k: segments_text(self._render_single(k, variant))
                        for k in group
                    }
                    if len(set(texts.values())) == len(group):
                        for k in group:
                            cur = self._variant(k)
                            self._variants[k] = Variant(
                                full_given_at=index,
                                initials=cur.initials,
                                full_names=cur.full_names,
                                extra_names=cur.extra_names,
                                names_index=cur.names_index,
                            )
                        break

        if self._add_names:
            names_count = max(self._citation_names_count, 1)
            for group in groups({k: segments_text(self._render_single(k, self._variant(k))) for k in cited}):
                chosen: tuple[int, int] | None = None
                max_extra = max_extra_names([self._by_key[k] for k in group])
                for extra in range(1, max_extra + 1):
                    for names_index in range(names_count):
                        shown = len({
                            segments_text(self._render_single(
                                k,
                                Variant(
                                    extra_names=extra,
                                    names_index=names_index,
                                    initials=self._variant(k).initials,
                                    full_names=self._variant(k).full_names,
                                    full_given_at=self._variant(k).full_given_at,
                                ),
                            ))
                            for k in group
                        })
                        if shown == len(group):
                            chosen = (extra, names_index)
                            break
                    if chosen is not None:
                        break
                if chosen is not None:
                    extra, names_index = chosen
                    for key in group:
                        base = self._variant(key)
                        self._variants[key] = Variant(
                            extra_names=extra,
                            names_index=names_index,
                            initials=base.initials,
                            full_names=base.full_names,
                            full_given_at=base.full_given_at,
                        )

        remaining = groups({k: segments_text(self._render_single(k, self._variant(k))) for k in cited})
        if remaining:
            self._disambiguate_keys = {k for group in remaining for k in group}
            self._variant_cache.clear()

        if self._year_suffix:
            final = {key: segments_text(self._render_single(key, self._variant(key))) for key in cited}
            for group in groups(final):
                group = self._sorted_keys(group)
                for index, key in enumerate(group):
                    self._by_key[key]["year-suffix"] = _suffix_label(index)
            # 条目数据变了，重建引用源：CiteProcJSON 的条目在构造时已抓走
            self._source = CiteProcJSON(self.entries)
            if self._numbers is not None:
                self._source._numbers = self._numbers
            self._name_sources.clear()
            self._bibliography = CitationStylesBibliography(
                self._style, self._source, formatter.segments
            )
            self._variant_cache.clear()

    def _assign_numbers(self, keys: list[str]) -> None:
        """数字制样式按文献表顺序编号。

        CSL 的 `citation-number` 跟着文献表走。文献表按作者排的样式（如 ACM）里，
        第三条被引的文献可以印成 `[1]`，文内引用与文献表必须一致。引擎默认按首次
        引用顺序编号，所以这里在第一次渲染之前先排一遍，把结果挂到共享文献源上。
        文献表没声明 `<sort>`、或样式不印编号时不用动。
        """
        if not self._renders_citation_number or self._bib_sort is None:
            return
        items = [CitationItem(key) for key in dict.fromkeys(keys) if key in self._known]
        if not items:
            return
        # 排序键可能是 `citation-number`，先给一组按引用顺序的临时编号让它能求值
        scratch = CitationStylesBibliography(self._style, self._source, formatter.segments)
        scratch.register(Citation(items))
        ordered = self._bib_sort.sort(items, self._bib_layout)
        self._numbers = {
            item.key: number for number, item in enumerate(ordered, start=1)
        }
        self._source._numbers = self._numbers

    def _variant(self, key: str) -> Variant:
        return self._variants.get(key, BASE)

    def _render_group(self, requests: Sequence[CiteRequest],
                      captured: list[str] | None = None) -> list[tuple[str, dict]]:
        """逐条渲染再按样式的布局合起来：这条路上消歧形态与 collapse 归我们自己管。

        CSL 的 `collapse="year"`：同一括号里作者部分相同的几条，年份并到一处
        （`(Kim & Park, 2019, 2020a)`）。同一括号里各条可能需要不同的名字形态，因此逐条
        渲染后再按样式布局合并。
        """
        prefix, suffix, delimiter = self._layout
        ordered = self._sort_pairs(requests)
        pieces = []
        # 叙述式单条引文进入消歧/补全名字分支时，调用方已把同一个列表挂到
        # FIRST_NAMES 上等作者段。这里不能另起列表，否则渲染结束后外层拿不到作者，
        # `@key` 会悄悄退回括号式。多条合引仍逐条捕获，不能共用第一位的作者。
        shared_capture = captured if len(requests) == 1 else None
        for request in ordered:
            suppress_author = (
                request.suppress_author and not self._renders_citation_number
            )
            # 捕获本次渲染出的作者段，collapse 归并时按作者切分而不是再在最终文本里
            # 找年份（定位符恰好等于年份时，rfind 会把页码当成年份）。
            captured = shared_capture if shared_capture is not None else []
            names_token = FIRST_NAMES.set(captured) if not suppress_author else None
            try:
                text = self._render(
                    request.key, self._variant(request.key),
                    request.locator, request.prefix, request.label,
                    # Citation-number styles print no author, so there is nothing
                    # to suppress; forwarding the flag would take the manual group
                    # path and lose the layout's superscript on the brackets.
                    suppress_author=suppress_author,
                )
            finally:
                if names_token is not None:
                    FIRST_NAMES.reset(names_token)
            text = strip_prefix(text, prefix)
            text = strip_suffix(text, suffix)
            pieces.append((request.key, text, captured[0] if captured else ""))

        if not self._collapse:
            body = join_segments([text for _key, text, _author in pieces], delimiter)
            return merge_segments([(prefix, {})] + body + [(suffix, {})])

        groups: list[dict] = []
        for key, text, author in pieces:
            names, date = self._split_author(key, text, author)
            if names is None:
                groups.append({"names": None, "segments": text, "dates": [text]})
                continue
            names_text = segments_text(names)
            if groups and groups[-1]["names"] == names_text:
                groups[-1]["dates"].append(date)
            else:
                groups.append({"names": names_text, "segments": names, "dates": [date]})

        body_pieces = []
        for group in groups:
            if group["names"] is None:
                body_pieces.append(group["segments"])
            else:
                body_pieces.append(
                    group["segments"]
                    + [(_join_dates(
                        group["dates"], self._collapse_mode,
                        self._collapse_delimiter,
                    ), {})]
                )
        body = join_segments(body_pieces, self._group_collapse_delimiter)
        return merge_segments([(prefix, {})] + body + [(suffix, {})])

    def _sort_pairs(self, requests: Sequence[CiteRequest]) -> list[CiteRequest]:
        """按样式声明的 `<sort>` 排；没声明就保持输入顺序（CSL 的规矩）。

        `_render_group` 是逐条渲染的，引擎的 `render_citation` 那套排序用不上，
        所以把这一组的条目交给引擎的 `Sort` 排一次，再按条目对象换回请求。
        """
        if self._cite_sort is None:
            return list(requests)
        items = [self._citation_item(request) for request in requests]
        citation = Citation(items)
        citation.bibliography = self._bibliography   # 只供 item.reference 用，不登记
        ordered = self._cite_sort.sort(items, self._cite_layout)
        by_item = {
            id(item): request for item, request in zip(items, requests)
        }
        return [by_item[id(item)] for item in ordered]

    def _render_numeric_with_locators(
            self, requests: Sequence[CiteRequest]) -> list[tuple[str, dict]]:
        """Numeric citation with locators and a distinct after-collapse delimiter.

        citeproc-js uses the layout delimiter between cites unless both the
        preceding and current cite carry a locator, in which case a numeric
        style's `after-collapse-delimiter` separates them (ISO 690 numeric:
        `(1, p. 3; 2, p. 4)`).
        """
        prefix, suffix, delimiter = self._layout
        ordered = self._sort_pairs(requests)
        pieces: list[tuple[CiteRequest, list[tuple[str, dict]]]] = []
        # 按首次引用顺序编号且无 <sort> 的数字制样式没有预先设置 self._source._numbers；
        # 逐条调用 `_render()` 会新建只含单条的文献表，导致所有编号都变成 1。
        # 这里用主文献表已登记的真实顺序临时兜底，渲染完立即还原。
        had_numbers = hasattr(self._source, "_numbers")
        temporary_numbers = (
            self._renders_citation_number
            and getattr(self._source, "_numbers", None) is None
        )
        if temporary_numbers:
            self._source._numbers = {
                key: number for number, key in enumerate(self._bibliography.keys, start=1)
            }
        try:
            for request in ordered:
                text = self._render(
                    request.key, self._variant(request.key),
                    request.locator, request.prefix, request.label,
                )
                text = strip_suffix(strip_prefix(text, prefix), suffix)
                pieces.append((request, text))
        finally:
            if temporary_numbers:
                if had_numbers:
                    self._source._numbers = None
                else:
                    delattr(self._source, "_numbers")

        body: list[tuple[str, dict]] = []
        for index, (request, text) in enumerate(pieces):
            if index:
                previous = pieces[index - 1][0]
                if previous.locator and request.locator:
                    body.append((self._profile.after_collapse_delimiter, {}))
                else:
                    body.append((delimiter, {}))
            body.extend(text)
        return merge_segments(
            [(prefix, {})] + body + [(suffix, {})])

    def _render_structured_numeric(
            self, citation: Citation) -> list[tuple[str, dict]]:
        """Render numeric cites from known item numbers instead of guessing.

        The complete layout runs once. While it renders each item, it captures
        that item's independently formatted layout value in the same ContextVar
        list. Rebuilding the uncollapsed citation from those known pieces and
        comparing it with the complete render is the compatibility check: an
        unusual style falls back to the old helper instead of changing output.
        """
        captured: list[tuple[int, object]] = []
        token = CITATION_ITEM_OUTPUTS.set(captured)
        try:
            rendered_output = self._bibliography.cite(citation, lambda item: item)
        finally:
            CITATION_ITEM_OUTPUTS.reset(token)

        baseline = merge_segments(to_segments(rendered_output))
        if len(captured) != len(citation.cites):
            return _collapse_numeric_segments(baseline, bare=True, enabled=True)
        rendered = [
            rendered_item(number, to_segments(output))
            for number, output in captured
        ]

        prefix, suffix, delimiter = self._layout
        layout_format = layout_run_format(self._profile.citation_layout)
        kwargs = dict(
            prefix=prefix,
            suffix=suffix,
            delimiter=delimiter,
            layout_format=layout_format,
        )
        uncollapsed = assemble_numeric_citation(rendered, collapse=False, **kwargs)
        if uncollapsed is None or merge_segments(uncollapsed) != baseline:
            return _collapse_numeric_segments(baseline, bare=True, enabled=True)
        collapsed = assemble_numeric_citation(rendered, collapse=True, **kwargs)
        if collapsed is None:
            return baseline
        return collapsed

    def _split_author(self, key: str, segments: list[tuple[str, dict]],
                      author: str = ""):
        """把一条渲染好的引用拆成「作者部分」与「年份部分」，供 collapse 归并。

        优先按渲染期捕获的作者段切：作者之后（连同分隔符）归作者组，其余是日期与
        定位符。捕获不到或样式不是作者开头时，退回按年份 token 从右找。
        """
        text = segments_text(segments)
        if author and text.startswith(author):
            rest = len(author)
            while rest < len(text) and text[rest] in " \u00a0,;，；、:：":
                rest += 1
            if rest < len(text):
                return slice_segments(segments, 0, rest), text[rest:]
        entry = self._by_key.get(key, {})
        year = str((entry.get("issued") or {}).get("date-parts", [[None]])[0][0])
        if not year or year == "None":
            # 无年份条目印的是「n.d.」/「日期不详」这类术语，collapse 也得能按它归并
            # （`(Smith, n.d.-a, n.d.-b)`，与 citeproc-js 一致）。
            return self._split_no_date(segments, text, entry)
        suffix = str(entry.get("year-suffix", ""))
        token = year + suffix
        index = text.rfind(token)
        if index <= 0:
            return None, ""
        return slice_segments(segments, 0, index), text[index:]

    def _split_no_date(self, segments, text: str, entry: dict):
        candidates = []
        status = entry.get("status")
        if status:
            candidates.append(str(status).strip())
        languages = [str(entry.get("language") or "")[:2] or None]
        title = str(entry.get("title") or "")
        languages.append(_script_language(title) if title else None)
        languages.append(None)
        for language in dict.fromkeys(languages):
            for form in (None, "short"):
                try:
                    term = self._style.root.get_single_term(
                        name="no date", form=form, language=language)
                except Exception:
                    continue
                term = str(term or "").strip()
                if term:
                    candidates.append(term)
        for token in dict.fromkeys(sorted(candidates, key=len, reverse=True)):
            index = text.rfind(token)
            if index <= 0:
                continue
            tail = text[index + len(token):]
            # 术语后面只允许年份后缀（`-a` / `a` / `-aa`）。
            if re.fullmatch(r"[\s\-–]*[a-z]{0,3}", tail):
                return slice_segments(segments, 0, index), text[index:]
        return None, ""

    def _render_single(self, key: str, variant: Variant = BASE) -> list[tuple[str, dict]]:
        """单独渲染一条引用（不带定位符），用于判断两条会不会撞。"""
        cache_key = (key, variant)
        if cache_key in self._variant_cache:
            return self._variant_cache[cache_key]
        rendered = self._render(key, variant, "", "")
        self._variant_cache[cache_key] = rendered
        return rendered

    def _render(self, key: str, variant: Variant, locator: str = "",
                prefix: str = "", label: str = "page",
                suppress_author: bool = False) -> list[tuple[str, dict]]:
        """用指定的名字形态渲染一条引用，返回结构化片段。

        补首字母走**条目数据**（只改这条引用用的副本，文献表用的原条目不动）：CSL 没有
        「只给第一个名字加首字母」的写法，`primary-name-with-initials` 只能这么做。
        补名字走**样式副本**：显示几个名字是样式属性，条目数据改不了。

        `[-@key]`（只出年份）走条目级的 suppress-author：照常渲染，然后把这次渲染出的
        那一段 `<names>` 去掉。渲染用主文献表，数字制的 `citation-number` 才不会重排成 1。
        """
        style = self._style
        if variant.extra_names and not suppress_author:
            style = self._cloned_style(variant)
        bibliography = (
            self._bibliography if suppress_author
            else CitationStylesBibliography(
                style, self._source_for(key, variant), formatter.segments)
        )
        citation = Citation([self._citation_item(
            CiteRequest(key, locator, prefix, label))])
        bibliography.register(citation)
        names: list[str] = []
        token = FIRST_NAMES.set(names) if suppress_author else None
        auto_token = AUTO_YEAR_SUFFIX.set(self._auto_citation_year_suffix)
        try:
            with self._disambiguation_context():
                rendered = to_segments(bibliography.cite(citation, lambda item: item))
        finally:
            AUTO_YEAR_SUFFIX.reset(auto_token)
            if token is not None:
                FIRST_NAMES.reset(token)
        if suppress_author and names:
            rendered = _strip_author_segments(rendered, names[0])
        return rendered

    def _source_for(self, key: str, variant: Variant):
        """这条引用用的条目源；补首字母/展开全名的条目副本各建一次。"""
        if not (variant.initials or variant.full_names
                or variant.full_given_at is not None):
            return self._source
        cache_key = (key, self._initials_all, variant.initials,
                     variant.full_names, variant.full_given_at)
        source = self._name_sources.get(cache_key)
        if source is None:
            entries = with_names(
                self.entries, key, initials_all=self._initials_all,
                full=variant.full_names, mark=self._initialize_with,
                hyphen=self._initialize_with_hyphen,
                add_initials=variant.initials,
                full_given_at=variant.full_given_at,
                name_as_sort_order=self._name_as_sort_order,
                sort_separator=self._sort_separator,
            )
            source = self._name_sources[cache_key] = CiteProcJSON(entries)
        return source

    def _cloned_style(self, variant: Variant):
        """`et-al-use-first` 改过的样式副本；同一形态只解析一次。"""
        key = (variant.extra_names, variant.names_index)
        style = self._cloned_styles.get(key)
        if style is None:
            style = CitationStylesStyle(
                str(self._cloner.path(variant)),
                locale=self._style_locale,
            )
            self._cloned_styles[key] = style
        return style

    @contextmanager
    def _disambiguation_context(self):
        token = _DISAMBIGUATE_KEYS.set(frozenset(self._disambiguate_keys))
        try:
            yield
        finally:
            _DISAMBIGUATE_KEYS.reset(token)

    def _citation_item(self, request: CiteRequest) -> CitationItem:
        args: dict = {}
        locator = request.locator
        if locator:
            if request.label == "page" and self._expand_pages:
                locator = _expand_range(locator)
            args["locator"] = Locator(request.label, locator)
        if request.prefix:
            # CSL 把 prefix 当原样文本，空格要自己带
            args["prefix"] = request.prefix.strip() + " "
        return CitationItem(request.key, **args)

    def has(self, key: str) -> bool:
        return key in self._known

    def cite(self, keys: Sequence[CiteRequest | tuple],
             narrative: bool = False) -> list[tuple[str, dict]]:
        """`keys` 是 CiteRequest 或 (key, locator[, prefix[, label[, -@]]]) 序列。

        同一组只注册一次，避免重复计入编号。

        locator 与 prefix 是作者写进引用的东西（页码、`见`），丢了就是丢内容，
        所以一律带到渲染里；页码按 CSL 的 page 标签走（终稿里成 `, p. 33`）。

        返回 (文本, 格式) 片段序列——上标/斜体这类格式由 CSL 决定，不能丢成纯文本。
        """
        requests = tuple(CiteRequest.coerce(pair) for pair in keys)
        cache_key = (requests, narrative)
        if cache_key in self._rendered:
            return self._rendered[cache_key]

        for request in requests:
            if request.key not in self._known:
                raise CitationError(
                    t("citations.key_missing", self.lang, key=request.key))
        for request in requests:
            if request.key not in self._order:
                self._order.append(request.key)
        items = [self._citation_item(request) for request in requests]
        citation = Citation(items)
        # 先登记：文献表的成员与数字制编号都靠这一步，跟怎么渲染文内引用无关
        self._bibliography.register(citation)
        # 叙述式要从本次渲染里拿「作者段」：捕获的 <names> 输出与样式 layout 的括号
        # 一起决定作者怎么移出括号，不解析最终文本猜标点。
        narrative_names: list[str] = []
        capture_names = narrative and len(requests) == 1
        names_token = FIRST_NAMES.set(narrative_names) if capture_names else None
        numeric_structured = False
        try:
            with self._disambiguation_context():
                # 样式没显式渲染 `year-suffix` 时，后缀由 `_render` 补；单条引用也必须走
                # 这条路，否则同一份稿子里正文 `(Smith, 2020)`、文献表 `(2020a)`。
                needs_suffix = any(
                    self._by_key.get(request.key, {}).get("year-suffix")
                    for request in requests
                )
                if self._collapse and len(requests) > 1 and not self._numeric:
                    segments = self._render_group(
                        requests,
                        narrative_names if capture_names else None,
                    )
                elif (
                    self._numeric_locator_delimiters
                    and len(requests) > 1
                    and any(request.locator for request in requests)
                    and not narrative
                ):
                    segments = self._render_numeric_with_locators(requests)
                elif (
                    self._numeric
                    and not any(
                        request.locator or request.prefix
                        for request in requests
                    )
                ):
                    segments = self._render_structured_numeric(citation)
                    numeric_structured = True
                elif (
                    needs_suffix
                    or any(
                        not self._variant(request.key).plain
                        for request in requests
                    )
                    or (
                        not self._renders_citation_number
                        and any(request.suppress_author for request in requests)
                    )
                ):
                    segments = self._render_group(
                        requests,
                        narrative_names if capture_names else None,
                    )
                else:
                    segments = to_segments(
                        self._bibliography.cite(citation, lambda item: item))
        finally:
            if names_token is not None:
                FIRST_NAMES.reset(names_token)
        if narrative:
            entry = (
                self._by_key.get(requests[0].key, {})
                if len(requests) == 1 else {}
            )
            creators = entry.get("author") or entry.get("editor") or []
            and_word = "and" if self.citation_lang == "en" and len(creators) >= 2 else None
            prefix, suffix, _delimiter = self._layout
            segments = _as_narrative_segments(
                segments,
                narrative_names[0] if narrative_names else "",
                prefix=prefix, suffix=suffix, and_word=and_word,
            )
        # 前缀/定位符里的数字不是引用编号：有它们时不合并，避免把 `see 2019, 2020`
        # 或页码 `1, 2, 3` 并成区间。
        has_extra = any(
            request.locator or request.prefix for request in requests
        )
        # Structured numeric rendering already folded known citation-number
        # runs. Extra locator/prefix content must stay verbatim; other numeric
        # styles without collapse semantics never enter the structured branch.
        if not numeric_structured:
            segments = _collapse_numeric_segments(
                segments, bare=self._numeric,
                enabled=self._numeric and not has_extra)
        segments = self._finish(segments)
        self._rendered[cache_key] = segments
        return segments

    def _finish(self, segments: list[tuple[str, dict]]
                ) -> list[tuple[str, dict]]:
        """Final run-level fixes shared by citations and bibliography entries."""
        segments = _merge_period_segments(segments)
        if self._punctuation_in_quote:
            segments = _punctuation_in_quote_segments(segments)
        return _normalize_spaces_segments(segments)

    def bibliography_entries(self):
        """(key, 片段序列)——写出器要用 key 建书签、用片段还原斜体。"""
        return self.bibliography_segments()

    def _sorted_keys(self, keys) -> list[str]:
        """用样式声明的 `<sort>` 排一组 key（年份后缀分配要用同一套次序）。"""
        if self._bib_sort is None:
            return list(keys)
        items = []
        by_item = {}
        for key in keys:
            item = CitationItem(key)
            items.append(item)
            by_item[id(item)] = key
        citation = Citation(items)
        citation.bibliography = self._bibliography
        return [by_item[id(item)] for item in self._bib_sort.sort(items, self._bib_layout)]

    def _ordered_items(self) -> list[tuple[str, CitationItem]]:
        """(原始 key, 条目)：先按样式 `<sort>`，再按 GB/T 的文种分组。"""
        items = list(self._bibliography.items)
        # CitationItem.key 是小写化的；原始拼写只在上面的 `_order` 里，用身份对齐。
        by_item = {id(item): key for item, key in zip(items, self._order)}
        if self._bib_sort is not None:
            items = self._bib_sort.sort(items, self._bib_layout)
        if self._gbt_language_groups:
            # GB/T 7714-2015 §9.2：著者-年制先按文种集中，再按作者/年份。
            # 稳定排序保留组内已有的 `<sort>` 次序。
            items.sort(
                key=lambda item: _language_group(
                    self._by_key.get(by_item[id(item)], {}))
            )
        return [(by_item[id(item)], item) for item in items]

    def bibliography_segments(self) -> list[tuple[str, list[tuple[str, dict]]]]:
        """(key, 片段序列)——写出器要用 key 建书签、用片段还原斜体。"""
        ordered = self._ordered_items()
        items = [item for _key, item in ordered]
        if self._substitute is None:
            auto_token = AUTO_YEAR_SUFFIX.set(self._auto_bibliography_year_suffix)
            try:
                rendered = [(entry, None, None) for entry in self._style.render_bibliography(items)]
            finally:
                AUTO_YEAR_SUFFIX.reset(auto_token)
        else:
            # 重复作者替换要按相邻两条判断，所以逐条渲染并收下 names 输出
            rendered = [self._render_entry_with_names(item) for item in items]
        if len(rendered) != len(ordered):
            return [
                (f"item{i}", to_segments(entry))
                for i, (entry, _names, _parts) in enumerate(rendered)
            ]
        output = []
        previous_parts = None
        for (key, item), (entry, names, parts) in zip(ordered, rendered):
            segments = self._finish_bibliography_entry(entry, key, item.number)
            if names and parts and parts == previous_parts:
                substitute = self._substitute
                if substitute and names:
                    # Names ending in `et al.` already contributed the terminal
                    # period that made the following `. ` delimiter collapse.
                    # Keep that period when the substitute itself has none.
                    tail = names.rstrip()
                    stripped = substitute.rstrip()
                    if (
                        tail and tail[-1] in ".!?:"
                        and stripped and stripped[-1] not in ".!?:"
                    ):
                        substitute = stripped + tail[-1]
                segments = replace_first(segments, names, substitute)
                if not self._substitute:
                    # 替身是空串：作者块删掉后，它留下的那次块内换行也一起去掉。
                    segments = _strip_leading_break(segments)
            previous_parts = parts
            output.append((key, segments))
        return output

    def _render_entry_with_names(self, item):
        """渲染一条文献表条目，同时记下它渲染出的第一段作者名。

        `subsequent-author-substitute` 比较的是**渲染结果**，不是原始条目数据：
        样式把名缩写成首字母、把编者换成作者，判断都得跟着变。比较用的是实际
        渲染出的姓名列表（不含 et al. / and / label），所以 `Brown, Alex` 与
        `Brown, Alex, et al.` 按 citeproc-js 的口径视为同一组作者。
        """
        names: list[str] = []
        name_parts: list[list[str]] = []
        token = FIRST_NAMES.set(names)
        parts_token = SUBSTITUTE_NAME_PARTS.set(name_parts)
        auto_token = AUTO_YEAR_SUFFIX.set(self._auto_bibliography_year_suffix)
        try:
            rendered = self._style.render_bibliography([item])
        finally:
            AUTO_YEAR_SUFFIX.reset(auto_token)
            FIRST_NAMES.reset(token)
            SUBSTITUTE_NAME_PARTS.reset(parts_token)
        entry = rendered[0] if rendered else None
        return (
            entry,
            names[0] if names else None,
            tuple(name_parts[0]) if name_parts else None,
        )

    def _finish_bibliography_entry(self, entry, key: str, number: int):
        segments = self._separate_first_field(entry, number)
        return self._finish(segments)

    def bibliography(self) -> list[str]:
        """文末文献列表（纯文本；要片段用 bibliography_segments）。

        顺序分两种：`<bibliography>` 里声明了 `<sort>` 的按声明的键序与方向排（宏由引擎
        求值，`names-min`、`sort="descending"` 都在其中）；没声明的（数字顺序制，如
        GB/T 7714、Nature）按首次引用顺序。GB/T 7714 著者-年制再按文种分组。
        """
        return [
            segments_text(segs).replace(LINE_BREAK, "\n")
            for _key, segs in self.bibliography_segments()
        ]

    def _separate_first_field(self, entry, number: int) -> list[tuple[str, dict]]:
        return separate_first_field(
            entry, number,
            number_prefix=self._number_prefix,
            number_suffix=self._number_suffix,
            first_field_column=self._first_field_column,
        )


def _strip_leading_break(segments: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
    """去掉条目开头的块内换行（`subsequent-author-substitute=""` 留下的空块）。"""
    output = []
    dropping = True
    for text, fmt in segments:
        if dropping:
            text = text.lstrip(LINE_BREAK + " ")
            if not text:
                continue
            dropping = False
        output.append((text, fmt))
    return output


def cited_keys(model) -> list[str]:
    """文档模型里引用到的文献 key，按出现顺序去重。

    年份后缀必须在第一次渲染之前定下来，而引擎是在模型读出来之前建的，
    所以由调用方读完模型再把 key 交回去（`CitationEngine.reserve`）。
    """
    from md_to_word.model.document import Citation as CitationNode  # 与 citeproc 的 Citation 同名，别混

    found: list[str] = []

    def walk(node) -> None:
        if isinstance(node, CitationNode):
            found.extend(item.key for item in node.items)
            return
        if node is None or isinstance(node, str):
            return
        if isinstance(node, (list, tuple)):
            for child in node:
                walk(child)
            return
        if dataclasses.is_dataclass(node) and not isinstance(node, type):
            for field in dataclasses.fields(node):
                walk(getattr(node, field.name))

    walk(model)
    return list(dict.fromkeys(found))



