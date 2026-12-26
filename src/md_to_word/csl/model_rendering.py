"""渲染树编排与条件分支。

`Parent` 只依赖子元素的渲染协议，条件分支实现 `Choose`/`If` 的匹配与透明转发。
具体元素从这一层获得父级遍历与条件能力，反向依赖被切断。
"""

import re

from .model_base import CitationStylesElement
from .model_context import (
    DISAMBIGUATE_KEYS,
    _ancestor,
    _join_blocks,
)
from .source import VariableError


# Rendering elements

class Parent:

    def render_children(self, item, delimiter='', **kwargs):
        # `delimiter` is the delimiter inherited from an enclosing element (a
        # `cs:group`). `cs:choose` is transparent, so this delimiter has to be
        # threaded through `cs:if`/`cs:else-if`/`cs:else` to delimit their
        # rendered children (and any nested `cs:choose`).
        output = []
        for child in self.iterchildren():
            try:
                if isinstance(child, Choose):
                    text = child.render(item, delimiter=delimiter, **kwargs)
                else:
                    text = child.render(item, **kwargs)
                if text is not None:
                    output.append(text)
            except VariableError:
                pass
        if output:
            return _join_blocks(output, delimiter)
        else:
            return None


class ConditionFailed(Exception):
    pass


class Choose(CitationStylesElement, Parent):
    def render(self, item, context=None, delimiter='', **kwargs):
        # `cs:choose` is transparent: the delimiter of the enclosing element is
        # forwarded to the children of the matching branch.
        for child in self.getchildren():
            try:
                return child.render(item, context=context,
                                    delimiter=delimiter, **kwargs)
            except ConditionFailed:
                continue

        return None


class If(CitationStylesElement, Parent):
    def _type(self, item):
        return [typ.lower() == item.reference.type
                for typ in self.get('type').split()]

    def _variable(self, item):
        variables = [var.replace('-', '_')
                     for var in self.get('variable').split()]
        output = []
        for variable in variables:
            if variable == 'locator':
                output.append('locator' in item)
                continue
            try:
                value = item.reference[variable]
            except (KeyError, VariableError):
                output.append(False)
                continue
            if isinstance(value, str):
                output.append(bool(value.strip()))
            elif isinstance(value, (list, tuple)):
                output.append(bool(value))
            else:
                output.append(value is not None)
        return output

    re_numeric = re.compile(r'^([A-Z]*\d+[A-Z]*)$', re.I)
    re_numeric_part = re.compile(r'^[A-Z]*\d+[A-Z]*$', re.I)
    re_numeric_split = re.compile(r'\s*[-–—,;，；/、&]\s*')

    @classmethod
    def _numeric_value(cls, value) -> bool:
        text = str(value).strip()
        if not text:
            return False
        return all(
            cls.re_numeric_part.fullmatch(part)
            for part in cls.re_numeric_split.split(text)
        )

    def _is_numeric(self, item):
        results = []
        for var in self.get('is-numeric').split():
            if var == 'locator':
                # `locator` lives on the citation item, not on the reference.
                # Without this APA's `is-numeric="locator"` branch never fires,
                # so `[@a, chap. 3]` loses the "Chapter" label.
                value = item.locator.identifier if item.has_locator else None
            else:
                try:
                    value = item.reference[var.replace('-', '_')]
                except (KeyError, VariableError):
                    value = None
            results.append(
                value is not None and self._numeric_value(value))
        return results

    def _is_uncertain_date(self, item):
        result = []
        for date in self.get('is-uncertain-date').split():
            date_variable = date.replace('-', '_')
            try:
                circa = item.reference[date_variable].get('circa', False)
            except VariableError:
                circa = False
            except AttributeError:
                circa = False
            result.append(circa)
        return result

    def _locator(self, item):
        return [item.has_locator and var.replace('-', ' ') == item.locator.label
                for var in self.get('locator').split()]

    def _position(self, item, context):
        if context is None:
            context = self
        if _ancestor(context, 'bibliography') is not None:
            return [False]
        # citation node
        cites = context.get_layout().getparent().cites
        last_cite = cites[-1] if cites else None
        already_cited = item.key in (cite.key for cite in cites)
        possibly_ibid = (already_cited
                         and item.key == last_cite.key
                         and (item.citation is last_cite.citation
                              or len(last_cite.citation.cites) == 1))
        results = []
        for position in self.get('position').split():
            result = False
            if position == 'first':
                result = not already_cited
            elif position == 'subsequent':
                result = already_cited
            elif possibly_ibid and position == 'ibid':
                result = item.has_locator or not last_cite.has_locator
            elif possibly_ibid and position == 'ibid-with-locator':
                result = (item.has_locator and not last_cite.has_locator
                          or (item.has_locator and last_cite.has_locator
                              and item.locator != last_cite.locator))
            elif already_cited and position == 'near-note':
                max_distance = self.get_root().get_option('near-note-distance')
                citations = 1
                last_citation = None
                for cite in reversed(cites):
                    if item.key == cite.key and citations <= max_distance:
                        result = True
                        break
                    elif cite.citation is not last_citation:
                        citations += 1
                        last_citation = cite.citation
            results.append(result)
        return results

    def matches(self, item, context=None) -> bool:
        results: list[bool] = []
        if "disambiguate" in self.attrib:
            want = str(self.get("disambiguate")).lower() == "true"
            results.append((item.key in DISAMBIGUATE_KEYS.get()) == want)
        if "type" in self.attrib:
            results += self._type(item)
        if "variable" in self.attrib:
            results += self._variable(item)
        if "is-numeric" in self.attrib:
            results += self._is_numeric(item)
        if "is-uncertain-date" in self.attrib:
            results += self._is_uncertain_date(item)
        if "locator" in self.attrib:
            results += self._locator(item)
        if "position" in self.attrib:
            results += self._position(item, context)
        match_mode = self.get("match")
        if match_mode == "any":
            return any(results)
        elif match_mode == "none":
            return not any(results)
        return all(results)

    def render(self, item, context=None, delimiter="", **kwargs):
        if not self.matches(item, context):
            raise ConditionFailed
        return self.render_children(item, context=context, delimiter=delimiter, **kwargs)


class Else_If(If, CitationStylesElement):
    pass


class Else(CitationStylesElement, Parent):
    def render(self, item, context=None, delimiter='', **kwargs):
        return self.render_children(item, context=context,
                                    delimiter=delimiter, **kwargs)
