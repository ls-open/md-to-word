"""文本变量、宏、术语与生成变量的渲染元素。"""

from .model_base import CitationStylesElement
from .model_context import (
    _is_repressed,
    group_frames,
    item_language,
    sub_frames,
)
from .model_mixins import (
    Affixed,
    Formatted,
    Quoted,
    StrippedPeriods,
    TextCased,
)
from .model_numbers import FormatNumber
from .string import String


class Text(CitationStylesElement, FormatNumber, Formatted, Affixed, Quoted,
           TextCased, StrippedPeriods):
    generated_variables = ('year-suffix',)

    def render(self, *args, **kwargs):
        text, language = self.process(*args, **kwargs)
        return self._blockify(self.markup(text, language))

    def process(self, item, context=None, **kwargs):
        if context is None:
            context = self

        language = item_language(item) or self.get_root().get('default-locale', 'en')
        language = str(language)[:2]
        if 'variable' in self.attrib:
            text = self._variable(item, context)
        elif 'macro' in self.attrib:
            sort_options = kwargs.get('sort_options')
            text = self.get_macro(self.get('macro')).render(
                item, context,
                sort_options=(
                    sort_options
                    if sort_options and sort_options.get('pinyin')
                    else None
                ),
            )
        elif 'term' in self.attrib:
            text = self._term(item)
        elif 'value' in self.attrib:
            text = String(self.preformat(self.get('value')))

        return text, language

    def _term(self, item):
        form = self.get('form', 'long')
        plural = self.get('plural', 'false').lower() == 'true'
        variable = self.get('term')
        language = item_language(item)
        if plural:
            text = self.get_plural_term(name=variable,
                                        form=form if form != 'long' else None,
                                        language=language)
        else:
            text = self.get_single_term(name=variable,
                                        form=form if form != 'long' else None,
                                        language=language)

        return text

    def markup(self, text, language):
        if text:
            tmp = self.format(self.case(self.strip_periods(text), language))
            return self.wrap(self.quote(tmp, language))
        else:
            return None

    def _variable(self, item, context):
        variable = self.get("variable")
        is_generated = variable in self.generated_variables
        if group_frames and not is_generated:
            group_frames[-1][0] = True
        if _is_repressed(self, variable, context):
            return None

        repressed = context.get_layout().repressed
        if self.tag in repressed and variable in repressed[self.tag]:
            return None

        if self.get('form') == 'short':
            short_variable = variable + '-short'
            if short_variable.replace('-', '_') in item.reference:
                variable = short_variable

        if variable.startswith('page'):
            val = self._process(item.reference.page, variable,
                                language=item_language(item))
        elif variable == 'citation-number':
            val = item.number
        elif variable == 'locator':
            en_dash = self.unicode_character('EN DASH')
            val = str(item.locator.identifier).replace('-', en_dash)
        else:
            val = item.reference[variable.replace('-', '_')]

        if val is not None and str(val) != "":
            if group_frames and not is_generated:
                group_frames[-1][1] = True
            if sub_frames and variable and not is_generated:
                sub_frames[-1][1].setdefault(self.tag, set()).add(variable)
        return val
