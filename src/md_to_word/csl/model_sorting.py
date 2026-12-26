"""排序键与排序元素。"""

import re
from functools import cmp_to_key
from operator import itemgetter

from . import DATES, NAMES, NUMBERS
from .model_base import CitationStylesElement
from .model_context import FIRST_NAMES, item_language
from .model_names import _is_cjk_text
from .model_numbers import Number
from .pinyin_sort import (
    NAME_BOUNDARY,
    is_chinese_collation_locale,
    is_chinese_item_language,
    pinyin_name,
    pinyin_sort_key,
    pinyin_text,
)


# Sorting elements

_SORT_PUNCT_RE = re.compile(r'[^\w\s]', re.UNICODE)
_SORT_SPACE_RE = re.compile(r'\s+')


def _sort_key_text(value, *, pinyin=False) -> str:
    """Flatten a rendered macro to the text used for comparison.

    A macro renders to runs, not a string. Comparing those runs as a list
    compares their reprs, and stripping each run would glue words together
    (`Smith, John, and Jane Doe` → `Smith, John,andJane Doe`). citeproc-js
    compares sort keys with `ignorePunctuation: true`, so flatten first,
    then drop punctuation and collapse whitespace.
    """
    if value is None:
        return ''
    text = _flatten_key_text(value)
    if pinyin:
        # Names are already encoded as pinyin keys during macro evaluation;
        # preserve their syllable/name boundaries while converting raw text.
        return pinyin_sort_key(text)
    text = _SORT_PUNCT_RE.sub('', text)
    return _SORT_SPACE_RE.sub(' ', text).strip()


def _flatten_key_text(value) -> str:
    if value is None:
        return ''
    if isinstance(value, (list, tuple)):
        return ''.join(_flatten_key_text(part) for part in value)
    inner = getattr(value, 'inner', None)
    if inner is not None:
        return _flatten_key_text(inner)
    return str(value)


class Sort(CitationStylesElement):
    def sort(self, items, context):
        # custom sort function to push items with None keys to bottom
        def multi_key_sort(items, keys, descending):
            lst = zip(items, *keys)
            comparers = [(itemgetter(i + 1), descending[i])
                         for i in range(len(keys))]

            def mycmp(left, right):
                for getter, desc in comparers:
                    left_key, right_key = getter(left), getter(right)
                    if left_key is not None and right_key is not None:
                        try:
                            left_key = str(left_key.lower())
                            right_key = str(right_key.lower())
                        except AttributeError:
                            pass
                        try:
                            left_key, right_key = (int(str(left_key)),
                                                   int(str(right_key)))
                        except ValueError:
                            pass
                        result = (left_key > right_key) - (left_key < right_key)
                        if result:
                            return -1 * result if desc else result
                    elif left_key is not None:
                        return -1
                    elif right_key is not None:
                        return 1
                    else:
                        continue
                else:
                    return 0

            sorted_lst = sorted(lst, key=cmp_to_key(mycmp))
            return [item[0] for item in sorted_lst]

        sort_descending = []
        sort_keys = []
        for key in self.findall('cs:key', self.nsmap):
            descending = key.get('sort', 'ascending').lower() == 'descending'
            sort_descending.append(descending)
            sort_keys.append(key.sort_keys(items, context))

        return multi_key_sort(items, sort_keys, sort_descending)


class Key(CitationStylesElement):
    def sort_keys(self, items, context):
        root = self.get_root()
        sort_locale = root.get('default-locale-sort') or root.get('default-locale')
        chinese_collation = is_chinese_collation_locale(sort_locale)

        def use_pinyin(item):
            return chinese_collation and is_chinese_item_language(item_language(item))

        if 'variable' in self.attrib:
            variable = self.get('variable').replace('-', '_')
            if variable in NAMES:
                sort_keys = [self._format_name(item, variable, pinyin=use_pinyin(item))
                             for item in items]
            elif variable in DATES:
                sort_keys = []
                for item in items:
                    date = item.reference.get(variable)
                    if date is not None:
                        sort_keys.append(date.sort_key())
                    else:
                        sort_keys.append(None)
            elif variable in NUMBERS:
                sort_keys = [self._format_number(item, variable)
                             for item in items]
            elif variable == 'citation_number':
                sort_keys = [item.number for item in items]
            else:
                sort_keys = [item.get_field(variable) for item in items]
                sort_keys = [
                    pinyin_text(_flatten_key_text(value))
                    if value is not None and use_pinyin(item) else value
                    for item, value in zip(items, sort_keys)
                ]
        elif 'macro' in self.attrib:
            layout = context.get_layout()
            # override name options
            # 排序键不继承正文的 and 连接词（避免把 "and" 拼进排序字符串）；
            # et-al 截断按样式（以及 key 上 names-min / names-use-first 的覆盖）
            # 生效，与 CSL 规范一致；截断后的 et-al 术语本身不进入排序键。
            sort_options = {'name-as-sort-order': 'all', 'and': None}
            for option in ('names-min', 'names-use-first', 'names-use-last'):
                if option in self.attrib:
                    name = option.replace('names', 'et-al')
                    sort_options[name] = self.get(option)
            macro = self.get_macro(self.get('macro'))
            sort_keys = []
            for item in items:
                pinyin = use_pinyin(item)
                item_options = dict(sort_options, pinyin=True) if pinyin else sort_options
                layout.repressed = {}
                # 排序用的宏也是 `<names>`；不隔离的话，suppress-author 捕获到的
                # 「第一段作者名」会是排序键里的全名，而不是正文里显示的那段。
                token = FIRST_NAMES.set(None)
                try:
                    sort_key = macro.render(item, context=context,
                                            sort_options=item_options)
                finally:
                    FIRST_NAMES.reset(token)
                text = _sort_key_text(sort_key, pinyin=pinyin)
                # An unrenderable key is missing, not an empty string: the
                # comparator puts None at the bottom (Springer has no title
                # substitute in its author macro, so no-author entries go last).
                sort_keys.append(text or None)

        return sort_keys

    def _format_name(self, item, variable, *, pinyin=False):
        names = item.reference.get(variable)
        if names is not None:
            output = []
            for name in names:
                if pinyin:
                    order_name = pinyin_name(name)
                    if order_name is not None:
                        output.append(order_name)
                        continue
                demote_ndp = self.get_root().get('demote-non-dropping-particle',
                                                 'display-and-sort').lower()
                sort_separator = self._default_options['sort-separator']

                given, family, dp, ndp, suffix = name.parts()
                if _is_cjk_text(family) or _is_cjk_text(given):
                    output.append(''.join(str(n) for n in (family, given, suffix) if n))
                    continue
                if demote_ndp in ('sort-only', 'display-and-sort'):
                    given = ' '.join([n for n in (given, dp, ndp) if n])
                else:
                    family = ' '.join([n for n in (ndp, family) if n])
                    given = ' '.join([n for n in (given, dp) if n])

                order = family, given, suffix
                output.append(sort_separator.join([n for n in order if n]))
            return (NAME_BOUNDARY if pinyin else ';').join(output)
        else:
            return None

    def _format_number(self, item, variable):
        date = item.reference.get(variable)
        if date is not None:
            try:
                return str(Number.re_numeric.match(date).group(1))
            except AttributeError:
                return date
        else:
            return None
