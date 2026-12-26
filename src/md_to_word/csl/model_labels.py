"""标签元素及其变量状态、单复数判定。"""

import re

from .model_base import CitationStylesElement
from .model_context import (
    _variable_repressed,
    group_frames,
    item_language,
)
from .model_mixins import (
    Affixed,
    Formatted,
    StrippedPeriods,
    TextCased,
)
from .source import VariableError


class Label(CitationStylesElement, Formatted, Affixed, StrippedPeriods,
            TextCased):

    def markup(self, text):
        if text:
            return self.wrap(self.format(self.case(self.strip_periods(text))))
        else:
            return None

    # Content is plural when it holds multiple numbers separated by a list or
    # range separator (e.g. "1, 2" or "1-3"). A period is not such a separator:
    # it is part of a single dotted number/version (e.g. "2.0"), which stays
    # singular ("Version 2.0", not "Versions 2.0").
    RE_MULTIPLE_NUMBERS = re.compile(r'\d+[^\d.]+\d+')

    def _variable_is_set(self, item, variable):
        """Whether the labelled variable holds a value for this item.

        The lookup follows the one in `Text._variable`: `locator` lives on the
        citation item rather than the reference, `citation-number` is generated
        and is set for every registered item, and the `page-first` virtual
        variable is derived from `page`.
        """
        if variable == 'locator':
            return item.has_locator
        elif variable == 'citation-number':
            return True
        elif variable.startswith('page'):
            variable = 'page'

        try:
            value = item.reference[variable.replace('-', '_')]
        except VariableError:
            return False

        return value is not None and str(value) != ''

    def process(self, item, variable=None, plural=None, context=None, **kwargs):
        var = variable or self.get("variable")
        standalone = variable is None
        if var == "locator":
            if group_frames:
                group_frames[-1][0] = True
            if not getattr(item, "has_locator", False):
                return None
        elif var and standalone and group_frames:
            # 独立 `<label variable="X"/>` 在变量为空时不渲染——`_variable_is_set`
            # 认 `page-first` / `citation-number` 这些派生变量，这里只补 group 的
            # 运行期变量追踪。
            group_frames[-1][0] = True

        if variable is None:
            variable = self.get('variable')
            if not self._variable_is_set(item, variable):
                return None
        if _variable_repressed(variable, context if context is not None else self):
            return None
        form = self.get('form', 'long')
        plural_option = self.get('plural', 'contextual')
        if plural is None:
            plural = self._is_plural(item)
        if variable == 'locator' and item.has_locator:
            variable = item.locator.label

        language = item_language(item)
        if (plural_option == 'contextual' and plural or
            plural_option == 'always'):
            val = self.get_plural_term(name=variable,
                                       form=form if form != 'long' else None,
                                       language=language)
        else:
            val = self.get_single_term(name=variable,
                                       form=form if form != 'long' else None,
                                       language=language)

        if val is not None and str(val) != "" and (var == "locator" or (var and standalone)) and group_frames:
            group_frames[-1][1] = True
        return val

    def _is_plural(self, item):
        var = self.get("variable")
        if var in ("version", "number", "collection-number"):
            try:
                value = item.reference[var.replace("-", "_")]
            except VariableError:
                return False
            # 复数 = 整串就是「数字 分隔符 数字…」：`3-5` / `1, 2` / `1 & 2` / `1/2`。
            # 用整串匹配：`3.5.0--rc1` 是版本号不是区间，`TR-2023-04` 是编号不是区间，
            # 都不该按复数渲染。
            return bool(
                re.fullmatch(
                    r"\d+(?:\s*[-–—,;，；/、&]\s*\d+)+",
                    str(value).strip(),
                )
            )
        variable = self.get('variable')
        if variable == 'locator':
            value = item.locator.identifier
        else:
            try:
                value = item.reference[variable.replace('-', '_')]
            except VariableError:
                return False

        if variable.startswith('number-of'):
            try:
                return int(str(value)) > 1
            except (TypeError, ValueError):
                return False
        return self.RE_MULTIPLE_NUMBERS.search(str(value)) is not None

    def render(self, *args, **kwargs):
        text = self.process(*args, **kwargs)
        if not text:
            return None
        item = kwargs.get("item") if "item" in kwargs else (args[0] if args else None)
        lang = item_language(item)
        if not lang:
            root = self.get_root()
            default_locale = root.get("default-locale", "en") if root is not None else "en"
            lang = default_locale
        lang = str(lang)[:2].lower()
        return self._blockify(self.wrap(self.format(self.case(self.strip_periods(text), lang))))
