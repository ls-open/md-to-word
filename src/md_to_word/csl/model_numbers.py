"""数字、页码区间、序数与罗马数字渲染。"""

import re
import unicodedata

from .model_base import CitationStylesElement
from .model_context import _is_repressed, group_frames, item_language, sub_frames
from .model_mixins import Affixed, Formatted, StrippedPeriods, TextCased
from .string import join
from ..utils.pages import pad_expanded_page_end


class FormatNumber:
    def _process(self, value, variable, language=None):
        # The range delimiter is typography, not a property of the cited work:
        # an English style keeps its en dash for a Chinese article. Looking the
        # term up without a language keeps in-style declarations first (GB/T's
        # generic `-`) and falls back to the document/style locale, not zh-CN.
        page_range_delimiter = self.get_single_term(
            name='page-range-delimiter') \
            if variable.startswith('page') else None
        range_delimiter = (page_range_delimiter
                           or self.unicode_character('EN DASH'))

        en_dash = unicodedata.lookup('EN DASH')

        def format_number_or_range(item):
            try:
                first, last = (number.strip() for number
                               in item.replace(en_dash, '-').split('-'))
            except ValueError:
                return self.format_number(item.strip(), language=language)
            first = self.format_number(first, language=language)
            if variable == 'page-first':
                return first
            last = self.format_number(self._format_last_page(first, last)
                                      if variable == 'page' else last,
                                      language=language)
            return join((first, last), range_delimiter)

        amp_delimiter = ' ' + self.unicode_character('AMPERSAND') + ' '
        return join((join((format_number_or_range(item)
                           for item in comma_item.split('&')), amp_delimiter)
                     for comma_item in str(value).split(',')), delimiter=', ')

    def _format_last_page(self, first, last):
        def find_common(first, last):
            for index, (first_char, last_char) in enumerate(zip(first, last)):
                if first_char != last_char:
                    return index
            return len(first)

        range_format = self.get_root().get_option('page-range-format')
        # 末页缩写（`321-8`）先补成与首页等长；位数更多说明没有公共前缀。
        if range_format and first.isdigit() and last.isdigit():
            if len(last) < len(first):
                last = first[:len(first) - len(last)] + last
            elif len(last) > len(first):
                return last
        common = find_common(first, last)

        if range_format in ('chicago', 'chicago-15', 'chicago-16'):
            m = re.search(r'\d+', first)
            if not m:
                return last
            first_number = int(m.group())
            if first_number < 100 or first_number % 100 == 0:
                range_format = 'expanded'
            elif range_format != 'chicago-16' and len(first) >= 4 and common < 2:
                range_format = 'expanded'
            elif first_number % 100 in range(1, 10):
                range_format = 'minimal'
            elif first_number % 100 in range(10, 100):
                range_format = 'minimal-two'

        if range_format == 'expanded':
            return pad_expanded_page_end(first, last)
        if range_format == 'minimal':
            if len(first) != len(last) or common == len(last):
                return last
            return last[common:]
        if range_format == 'minimal-two':
            keep = max(0, min(common, len(last) - 2))
            return last[keep:]
        return last

    def format_number(self, number, language=None):
        return str(number)


class Number(CitationStylesElement, FormatNumber, Formatted, Affixed,
             TextCased, StrippedPeriods):

    def format_number(self, number, language=None):
        form = self.get('form', 'numeric')
        try:
            number = int(number)
        except ValueError:
            return number
        gender = (self._noun_gender(language)
                  if form in ('ordinal', 'long-ordinal') else None)
        if form == 'numeric':
            text = str(number)
        elif form == 'ordinal' or form == 'long-ordinal' and number > 10:
            text = to_ordinal(number, self, language=language, gender=gender)
        elif form == 'long-ordinal':
            text = self.get_single_term(
                name=f'long-ordinal-{number:02}', language=language,
                gender=gender)
            # `long-ordinal-01`..`10` 缺项时按规范退回普通序数。
            if not text:
                text = to_ordinal(number, self, language=language,
                                  gender=gender)
        elif form == 'roman':
            text = romanize(number).lower()
        return text

    def _noun_gender(self, language):
        """数字变量的名词性别（locale 术语上的 `gender`），用于序数变体。"""
        variable = self.get('variable')
        if not variable:
            return None
        try:
            term = self.get_term(variable, language=language)
        except (AttributeError, IndexError):
            return None
        return term.get('gender') if term is not None else None

    def markup(self, text):
        if text:
            return self.wrap(self.format(self.case(self.strip_periods(text))))
        else:
            return None

    def process(self, item, context=None, **kwargs):
        var = self.get("variable")
        ctx = context if context is not None else self
        if group_frames:
            group_frames[-1][0] = True
        if _is_repressed(self, var, ctx):
            return None

        variable = var
        if variable == 'locator':
            try:
                variable = item.locator.label
                value = item.locator.identifier
            except KeyError:
                return None
        elif variable == 'page-first':
            value = item.reference.page
        else:
            # CSL 变量名带连字符，Reference 的键是下划线。
            value = item.reference[variable.replace('-', '_')]
        val = self._process(value, variable, language=item_language(item))

        if val is not None and str(val) != "":
            if group_frames:
                group_frames[-1][1] = True
            if sub_frames and var:
                sub_frames[-1][1].setdefault(self.tag, set()).add(var)
        return val


# utility functions

def to_ordinal(number, context, language=None, gender=None):
    lg_key = "{http://www.w3.org/XML/1998/namespace}lang"

    def _find(fallback_locale: bool):
        locales = (context._locales_for(language) if language
                   else context.get_root().locales)
        if not fallback_locale and locales:
            main_lg = (locales[0].get(lg_key) or "").split("-")[0]
            if main_lg:
                candidates = [
                    loc for loc in locales
                    if (loc.get(lg_key) or main_lg).split("-")[0] == main_lg
                ]
            else:
                candidates = list(locales[:1])
        else:
            candidates = list(locales)

        keys = [
            (f"ordinal-{number:02}" if len(str(number)) == 1 else f"ordinal-{number}", False),
            (f"ordinal-{int(str(number)[-1]):02}", True),
            ("ordinal", False),
        ]
        for term_name, zp in keys:
            for loc in candidates:
                try:
                    t_el = loc.get_term(term_name, zero_padded=zp,
                                        gender=gender)
                except IndexError:
                    continue
                if t_el is not None:
                    return True, str(t_el.single)
        return False, ""

    found, suffix = _find(fallback_locale=False)
    if not found:
        _f2, suffix = _find(fallback_locale=True)
    return str(number) + suffix


def romanize(n):
    # by Kay Schluehr - from http://billmill.org/python_roman.html
    numerals = (('M', 1000), ('CM', 900), ('D', 500), ('CD', 400),
                ('C', 100), ('XC', 90), ('L', 50), ('XL', 40), ('X', 10),
                ('IX', 9), ('V', 5), ('IV', 4), ('I', 1))
    roman = []
    for ltr, num in numerals:
        (k, n) = divmod(n, num)
        roman.append(ltr * k)
    return ''.join(roman)
