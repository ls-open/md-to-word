"""CSL 元素的格式化、缀饰、分隔、引号与大小写 mixin。

这些类不携带 lxml 元素注册语义，只按混入顺序参与具体元素的方法解析。
"""

from .string import SEAM_PUNCTUATION, String, case_text, join, normalize_seam


# Style behavior

class Formatted:
    def format(self, string):
        if isinstance(string, (int, float)):
            string = str(string)
        text = self.font_style(string)
        text = self.font_variant(text)
        text = self.font_weight(text)
        text = self.text_decoration(text)
        text = self.vertical_align(text)
        return text

    def font_style(self, text):
        formatter = self.get_formatter()
        font_style = self.get('font-style', 'normal')
        if font_style == 'normal':
            formatted = text
        elif font_style == 'italic':
            formatted = formatter.Italic(text)
        elif font_style == 'oblique':
            formatted = formatter.Oblique(text)
        return formatted

    def font_variant(self, text):
        formatter = self.get_formatter()
        font_variant = self.get('font-variant', 'normal')
        if font_variant == 'normal':
            formatted = text
        elif font_variant == 'small-caps':
            formatted = formatter.SmallCaps(text)
        return formatted

    def font_weight(self, text):
        formatter = self.get_formatter()
        font_weight = self.get('font-weight', 'normal')
        if font_weight == 'normal':
            formatted = text
        elif font_weight == 'bold':
            formatted = formatter.Bold(text)
        elif font_weight == 'light':
            formatted = formatter.Light(text)
        return formatted

    def text_decoration(self, text):
        formatter = self.get_formatter()
        text_decoration = self.get('text-decoration', 'none')
        if text_decoration == 'none':
            formatted = text
        elif text_decoration == 'underline':
            formatted = formatter.Underline(text)
        return formatted

    def vertical_align(self, text):
        formatter = self.get_formatter()
        vertical_align = self.get('vertical-align', 'baseline')
        if vertical_align == 'baseline':
            formatted = text
        elif vertical_align == 'sup':
            formatted = formatter.Superscript(text)
        elif vertical_align == 'sub':
            formatted = formatter.Subscript(text)
        return formatted


class Affixed:
    def wrap(self, string, *, skip_prefix=False, skip_suffix=False):
        if string is not None:
            prefix = '' if skip_prefix else self.get('prefix', '')
            suffix = '' if skip_suffix else self.get('suffix', '')
            # 样式常用 `suffix=" "` 撑开与下一段的距离；若紧接着是标点后缀，
            # 那个空格必须让位（`Self-published .` → `Self-published.`）。
            if suffix and suffix[0] in SEAM_PUNCTUATION:
                string = string.rstrip()
            string = normalize_seam(prefix, string)
            # `String.__add__` keeps formatting objects intact; a raw `str +`
            # would flatten a structured run back to plain text.
            text = String(prefix) + string
            return text + normalize_seam(text, suffix)
        return None


class Delimited:
    def join(self, strings, default_delimiter=''):
        delimiter = self.get('delimiter', default_delimiter)
        try:
            text = join((s for s in strings if s is not None), delimiter)
        except Exception:
            text = String('')
        return text


class Quoted:
    def quote(self, string, language=None):
        # `punctuation-in-quote` is handled once on the final runs (see
        # csl/output.py): the punctuation can come from a
        # group delimiter outside this element, so it is not visible here.
        if self.get('quotes', 'false').lower() == 'true':
            open_quote = self.get_single_term(name='open-quote', language=language)
            close_quote = self.get_single_term(name='close-quote', language=language)
            string = open_quote + string + close_quote
        return string


class StrippedPeriods:
    def strip_periods(self, string):
        strip_periods = self.get('strip-periods', 'false').lower() == 'true'
        if strip_periods:
            string = string.replace('.', '')
        return string


class TextCased:
    _text_cases = ('lowercase', 'uppercase', 'capitalize-first',
                   'capitalize-all', 'sentence', 'title')

    def case(self, text, language=None):
        text_case = self.get('text-case')
        if text_case not in self._text_cases:
            return text
        # 规范：title case 只作用于英文条目；其余转换与语言无关。
        if text_case == 'title' and language != 'en':
            return text
        return case_text(text, text_case)
