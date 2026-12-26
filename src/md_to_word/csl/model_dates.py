"""日期与日期部分的渲染、范围和本地化回退。"""

from .model_base import CitationStylesElement
from .model_context import (
    _PENDING_YEAR_SUFFIX,
    _ancestor,
    _is_repressed,
    group_frames,
    sub_frames,
)
from .model_mixins import (
    Affixed,
    Delimited,
    Formatted,
    StrippedPeriods,
    TextCased,
)
from .model_numbers import to_ordinal
from .model_rendering import Parent
from .source import DateRange, LiteralDate, VariableError
from .string import String


class Date(CitationStylesElement, Parent, Formatted, Affixed, Delimited):

    def is_locale_date(self):
        return _ancestor(self, 'locale') is not None

    def render_single_date(self, date, show_parts=None, context=None, *,
                           skip_first_prefix=False, skip_last_suffix=False):
        if context != self:
            parts = self.parts(date, show_parts, context,
                               skip_first_prefix=skip_first_prefix,
                               skip_last_suffix=skip_last_suffix)
        else:
            parts = self.parts(date, show_parts,
                               skip_first_prefix=skip_first_prefix,
                               skip_last_suffix=skip_last_suffix)
        if parts:
            style_context = context if self.is_locale_date() else self
            return style_context.join(parts)
        else:
            return None

    def render_date_range(self, date_range, show_parts=None, context=None):
        if date_range.end.is_nil():
            return self.render_single_date(date_range.begin, show_parts, context)

        show_parts = show_parts or ['year', 'month', 'day']
        order = [part.get('name') for part in self.iterchildren()
                 if part.get('name') in show_parts]
        if not order:
            return None

        def value(date, name):
            try:
                return getattr(date, name)
            except AttributeError:
                return None

        differing = [
            index for index, name in enumerate(order)
            if value(date_range.begin, name) != value(date_range.end, name)
        ]
        if not differing:
            return self.render_single_date(date_range.begin, show_parts, context)

        first, last = differing[0], differing[-1]

        def render_part(name, date, **flags):
            for part in self.iterchildren():
                if part.get('name') == name:
                    return part.render(date, context, **flags)
            return None

        # 相同部分只印一次；从第一个不同的部分到最后一个不同的部分整体成区间。
        # 前后缀只包住区间一次：`(2020–2021)`，不是 `(2020)–(2021)`。
        parts = [render_part(name, date_range.begin) for name in order[:first]]
        parts += [
            render_part(name, date_range.begin, skip_suffix=(index == last))
            for index, name in enumerate(order) if first <= index <= last
        ]
        parts.append(String(self._range_delimiter(date_range)))
        parts += [
            render_part(name, date_range.end, skip_prefix=(index == first))
            for index, name in enumerate(order) if first <= index <= last
        ]
        parts += [render_part(name, date_range.begin) for name in order[last + 1:]]
        parts = [part for part in parts if part is not None]
        if not parts:
            return None

        style_context = context if self.is_locale_date() else self
        return style_context.join(parts)

    def _range_delimiter(self, date_range) -> str:
        """日期区间用的分隔符：取「第一个不同的日期部分」上的 `range-delimiter`。

        CSL 把分隔符写在 date-part 上，而不是 `<date>` 上；年份不同就用年份那一条，
        同年不同月就用月份那一条。样式没声明时按规范用短横线。
        """
        begin, end = date_range.begin, date_range.end
        if begin.get('year') != end.get('year'):
            part_name = 'year'
        elif begin.get('month') != end.get('month'):
            part_name = 'month'
        else:
            part_name = 'day'
        part = self.find(f'cs:date-part[@name="{part_name}"]', self.nsmap)
        if part is not None:
            delimiter = part.get('range-delimiter')
            if delimiter:
                return delimiter
        return self.unicode_character('EN DASH')

    def parts(self, date, show_parts, context=None, *,
              skip_first_prefix=False, skip_last_suffix=False):
        rendered = []
        for part in self.iterchildren():
            if part.get('name') in show_parts:
                try:
                    part_text = part.render(date, context)
                    if part_text is not None:
                        rendered.append([part, part_text])
                except VariableError:
                    pass
        # 区间的 date-part 前后缀要包住整个区间一次（`(2020–2021)`），
        # 不能两头各包一次（`(2020)–(2021)`）：首端不印前缀、末端不印后缀。
        if rendered and skip_first_prefix:
            part = rendered[0][0]
            rendered[0][1] = part.render(date, context, skip_prefix=True)
        if rendered and skip_last_suffix:
            part = rendered[-1][0]
            rendered[-1][1] = part.render(date, context, skip_suffix=True)
        return [text for _part, text in rendered]

    def markup(self, text):
        # Wrapping happens in process(): locale dates use the style date's affixes.
        return text

    def process(self, item, variable=None, show_parts=None, context=None, **kwargs):
        var = variable or self.get("variable")
        ctx = context if context is not None else self
        track_var = not self.is_locale_date()
        if track_var and group_frames:
            group_frames[-1][0] = True
        if _is_repressed(self, var, ctx):
            return None

        if variable is None:
            variable = self.get('variable')
        if show_parts is None:
            show_parts = ['year', 'month', 'day']
        if context is None:
            context = self

        form = self.get('form')
        date_parts = self.get('date-parts')
        if not self.is_locale_date() and form is not None:
            localized_date = self.get_date(form)
            if date_parts is not None:
                show_parts = date_parts.split('-')
            val = localized_date.render(item, variable,
                                        show_parts=show_parts, context=self)
        else:
            date_or_range = item.reference[variable.replace('-', '_')]
            if not date_or_range:
                text = None
            elif isinstance(date_or_range, LiteralDate):
                text = date_or_range.text
            elif isinstance(date_or_range, DateRange):
                text = self.render_date_range(date_or_range, show_parts,
                                              context)
            else:
                text = self.render_single_date(date_or_range, show_parts,
                                               context)
            if text is not None:
                style_context = context if self.is_locale_date() else self
                val = style_context.wrap(text)
            else:
                val = None

        if val is not None and str(val) != "" and track_var:
            if group_frames:
                group_frames[-1][1] = True
            if sub_frames and var:
                sub_frames[-1][1].setdefault(self.tag, set()).add(var)
        return val


class Date_Part(CitationStylesElement, Formatted, Affixed, TextCased,
                StrippedPeriods):
    def render(self, date, context=None, *, skip_prefix=False, skip_suffix=False):
        return self.markup(self.process(date, context),
                           skip_prefix=skip_prefix, skip_suffix=skip_suffix)

    def process(self, date, context=None):
        name = self.get('name')
        attrib = self.attrib

        if context is None:
            context = self
        try:
            expr = f'./cs:date-part[@name="{name}"]'
            attrib.update(dict(context.xpath_search(expr)[0].attrib))
        except (AttributeError, IndexError):
            pass

        if name == 'day':
            form = self.get('form', 'numeric')
            if (form == 'ordinal'
                and self.get_locale_option('limit-day-ordinals-to-day-1')
                    .lower() == 'true'
                and date.day > 1):
                form = 'numeric'

            if form == 'numeric':
                text = date.day
            elif form == 'numeric-leading-zeros':
                text = f'{date.day:02}'
            elif form == 'ordinal':
                # 日期序数的性数跟月份术语走（法语 `1ᵉʳ janvier`）。
                gender = None
                try:
                    month = date.month
                except VariableError:
                    month = None
                if month:
                    term = context.get_term(f'month-{month:02}')
                    if term is not None:
                        gender = term.get('gender')
                text = to_ordinal(date.day, context, gender=gender)
        elif name == 'month':
            form = self.get('form', 'long')
            try:
                index = date.month
                term = 'month'
            except VariableError:
                index = date.season
                term = 'season'

            if form == 'long' or form == 'short':
                text = context.get_single_term(name=f'{term}-{index:02}',
                                               form='short' if form == 'short' else None)
            else:
                assert term == 'month'
                if form == 'numeric':
                    text = f'{index}'
                elif form == 'numeric-leading-zeros':
                    text = f'{index:02}'
        elif name == 'year':
            form = self.get('form', 'long')
            if form == 'long':
                text = str(abs(date.year))
                if date.year < 0:
                    text += context.get_single_term(name='bc')
                elif date.year < 1000:
                    text += context.get_single_term(name='ad')
            elif form == 'short':
                text = str(date.year)[-2:]
            pending = _PENDING_YEAR_SUFFIX.get()
            if pending and text:
                text = f"{text}{pending}"
                _PENDING_YEAR_SUFFIX.set(None)

        return text

    def markup(self, text, *, skip_prefix=False, skip_suffix=False):
        if text:
            return self.wrap(self.format(self.case(self.strip_periods(text))),
                             skip_prefix=skip_prefix, skip_suffix=skip_suffix)
        else:
            return None
