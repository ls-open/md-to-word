"""姓名变量、姓名、姓名部分与 et-al 术语的渲染。"""

import re

from .model_base import CitationStylesElement
from .model_context import (
    ACTIVE_NAME_PARTS,
    FIRST_NAMES,
    SUBSTITUTE_NAME_PARTS,
    _ancestor,
    group_frames,
    item_language,
    sub_frames,
)
from .model_mixins import (
    Affixed,
    Delimited,
    Formatted,
    TextCased,
)
from .model_rendering import Parent
from .pinyin_sort import NAME_BOUNDARY, pinyin_name
from .source import VariableError
from .string import String, join
from ..utils.names import initialize_given


_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")


def _is_cjk_text(text) -> bool:
    """东亚文字姓名：CSL 规定按「姓在前、名在后」显示，不缩写、不插分隔符。"""
    return bool(text and _CJK_RE.search(str(text)))


class Names(CitationStylesElement, Parent, Formatted, Affixed, Delimited):

    def render(self, *args, **kwargs):
        parts: list[str] = []
        token = ACTIVE_NAME_PARTS.set(parts)
        try:
            output = super().render(*args, **kwargs)
        finally:
            ACTIVE_NAME_PARTS.reset(token)
        bucket = FIRST_NAMES.get()
        if bucket is not None and output is not None:
            bucket.append(str(output))
            sub_bucket = SUBSTITUTE_NAME_PARTS.get()
            if sub_bucket is not None:
                sub_bucket.append(list(parts))
        return output

    def get_parent_delimiter(self, context=None):
        if context is None:
            context = self
        parent = _ancestor(context, 'citation', 'bibliography')
        if parent is None:
            raise IndexError('no enclosing citation or bibliography')
        # The delimiter on this `<names>` element separates its name variables
        # (e.g. `editor translator`); the inherited `names-delimiter` is only
        # the fallback when the element does not set one of its own.
        delimiter = self.get('delimiter')
        if delimiter is not None:
            return delimiter
        return parent.get_option('names-delimiter')

    def substitute(self):
        expr = './cs:substitute[1]'
        try:
            result = self.xpath_search(expr)[0]
        except IndexError:
            result = None
        return result

    def markup(self, text):
        if text:
            return self.wrap(self.format(text))
        else:
            return None

    def process(self, item, names_context=None, context=None, **kwargs):
        ctx = context if context is not None else self
        if names_context is None and self.name is None and sub_frames:
            parent_names = sub_frames[-1][0]
            if parent_names is not None and parent_names is not self:
                names_context = parent_names

        try:
            layout = ctx.get_layout()
            repressed_list = getattr(layout, "repressed", {}).get(self.tag, [])
        except Exception:
            repressed_list = []
        repressed_vars: set[str] = set()
        for var in repressed_list:
            if var:
                repressed_vars.update(var.split())

        orig_var = self.get("variable") or ""
        roles = orig_var.split()
        filtered = [role for role in roles if role not in repressed_vars]
        if group_frames:
            group_frames[-1][0] = True
        if roles and not filtered:
            # 声明的 role 全被前一个 `<substitute>` 抑制掉了：这里本来就不该出东西。
            # 不能把 `variable` 改成空串再交给渲染器——它会当成「变量缺失」，把本元素
            # 自己的 `<substitute>` 再渲染一遍。
            return None
        present = [r for r in filtered if r in item.reference and item.reference[r]]
        context = ctx
        if names_context is None:
            names_context = self

        def render_roles(active_roles):
            try:
                ed_trans = (
                    set(active_roles) == {'editor', 'translator'}
                    and item.reference.editor == item.reference.translator
                    and self.get_term('editortranslator',
                                      language=item_language(item)) is not None
                )
                if ed_trans:
                    active_roles = ['editor']
            except (VariableError, IndexError):
                ed_trans = False

            output = []
            for role in active_roles:
                if role in item.reference:
                    name_elem = names_context.name
                    if name_elem is None:
                        name_elem = Name()
                        names_context.insert(0, name_elem)
                    text = name_elem.render(item, role, context=context, **kwargs)
                    plural = len(item.reference[role]) > 1
                    # 排序键只取姓名本身：`eds.` 之类的术语不参与比较
                    # （citeproc-js 生成排序键时也跳过 label）。
                    if kwargs.get('sort_options') is None:
                        try:
                            if ed_trans:
                                role = 'editortranslator'
                            label_element = names_context.label
                            label = label_element.render(item, role, plural,
                                                         **kwargs)
                            if label is not None:
                                if label_element is names_context.getchildren()[0]:
                                    text = label + text
                                else:
                                    text = text + label
                        except AttributeError:
                            pass
                    output.append(text)

            if output:
                try:
                    total = sum(output)
                except TypeError:
                    is_int = False
                else:
                    is_int = isinstance(total, int)
                if is_int:
                    text = str(total) if total > 0 else None
                else:
                    text = self.join(output, self.get_parent_delimiter(context))
            else:
                substitute = self.substitute()
                if substitute is not None:
                    text = substitute.render(item, context=context, **kwargs)

            try:
                return text
            except NameError:
                raise VariableError from None

        out = render_roles(filtered)
        if out:
            if group_frames:
                group_frames[-1][1] = True
            if present and sub_frames:
                sub_frames[-1][1].setdefault(self.tag, set()).update(present)
        return out

class Name(CitationStylesElement, Formatted, Affixed, Delimited):
    def get_option(self, name, context=None, sort_options=None):
        try:
            value = sort_options[name]
        except (TypeError, KeyError):
            if context is None:
                context = self
            parent = _ancestor(context, 'citation', 'bibliography')
            if parent is None:
                raise IndexError('no enclosing citation or bibliography') from None
            if name in ('form', 'delimiter'):
                value = self.get(name, parent.get_option('name-' + name))
            else:
                value = self.get(name, parent.get_option(name))

        if name in ('initialize-with-hyphen', 'et-al-use-last'):
            value = value.lower() == 'true'
        elif name.startswith('et-al'):
            value = int(value)

        return value

    def et_al(self, item=None):
        expr = './following-sibling::cs:et-al[1]'
        try:
            result = self.xpath_search(expr)[0].render(item)
        except IndexError:
            result = self.get_single_term(name='et-al',
                                          language=item_language(item))
        return result

    def process(self, item, variable, context=None, sort_options=None, **kwargs):
        def get_option(name):
            return self.get_option(name, context, sort_options)

        and_ = get_option('and')
        delimiter = get_option('delimiter')
        delimiter_precedes_et_al = get_option('delimiter-precedes-et-al')
        delimiter_precedes_last = get_option('delimiter-precedes-last')

        et_al_min = get_option('et-al-min')
        et_al_use_first = get_option('et-al-use-first')
        # et_al_subseq_min = get_option('et-al-subsequent-min')
        # et_al_subseq_use_first = get_option('et-al-subsequent-use-first')
        et_al_use_last = get_option('et-al-use-last')

        initialize_with = get_option('initialize-with')
        name_as_sort_order = get_option('name-as-sort-order')
        sort_separator = get_option('sort-separator')
        demote_ndp = get_option('demote-non-dropping-particle')

        # `sort-only` 只在生成排序键时把 particle 降级；正文里仍跟着 family。
        # 排序键由 `Key.sort_keys` 以 `sort_options` 调用本方法。
        sorting = sort_options is not None
        pinyin = sorting and bool(sort_options.get('pinyin', False))
        demote_particle = (
            demote_ndp != 'never' if sorting
            else demote_ndp == 'display-and-sort'
        )

        form = get_option('form')

        def format_name_parts(given, family):
            for part in self.findall('cs:name-part', self.nsmap):
                given, family = part.format_part(given, family)
            return given, family

        names = item.reference.get(variable, [])

        language = item_language(item)
        if and_ == 'text':
            and_term = self.get_single_term(name='and', language=language)
        elif and_ == 'symbol':
            and_term = self.preformat('&')

        et_al = String('') if sorting else self.et_al(item)
        output = []
        if form == 'count':
            # 规范：count 是「本来会渲染出来的名字数」，所以没触发 et-al 时就是全部。
            truncates = (len(names) > 1 and et_al_min and
                         len(names) >= et_al_min)
            if not truncates:
                count = len(names)
            elif et_al_use_last and et_al_use_first <= et_al_min - 2:
                count = et_al_use_first + 1
            else:
                count = et_al_use_first
            output.append(count)
            return sum(output)
        else:
            et_al_truncate = (len(names) > 1 and et_al_min and
                              len(names) >= et_al_min
                              and et_al_use_first < len(names))
            et_al_last = et_al_use_last and et_al_use_first <= et_al_min - 2
            if et_al_truncate:
                if et_al_last:
                    names = names[:et_al_use_first] + [names[-1]]
                else:
                    names = names[:et_al_use_first]
            last_cjk = False
            for i, name in enumerate(names):
                if pinyin:
                    order_name = pinyin_name(name, short=form == 'short')
                    if order_name is not None:
                        output.append(String(order_name))
                        continue
                given, family, dp, ndp, suffix = name.parts()

                # 东亚姓名不缩写：`张` + `三` 就是 `张三`，不能变成 `张, . 三`。
                cjk = _is_cjk_text(family) or _is_cjk_text(given)
                last_cjk = cjk
                if given is not None and initialize_with is not None and not cjk:
                    given = self.initialize(given, initialize_with, context)

                if form == 'long':
                    if cjk:
                        text = join([n for n in (family, given, suffix) if n], '')
                    elif (name_as_sort_order == 'all' or
                            (name_as_sort_order == 'first' and i == 0)):
                        if not demote_particle:
                            family = join([n for n in (ndp, family) if n], ' ')
                            given = join([n for n in (given, dp) if n], ' ')
                        else:
                            given = join([n for n in (given, dp, ndp) if n], ' ')

                        given, family = format_name_parts(given, family)
                        order = family, given, suffix
                        text = join([n for n in order if n], sort_separator)
                    else:
                        family = join([n for n in (dp, ndp, family) if n], ' ')
                        given, family = format_name_parts(given, family)
                        order = given, family, suffix
                        text = join([n for n in order if n], ' ')
                elif form == 'short':
                    family = join([n for n in (ndp, family) if n], ' ')
                    given, family = format_name_parts(given, family)
                    text = family

                output.append(text)

            if not sorting:
                parts = ACTIVE_NAME_PARTS.get()
                if parts is not None:
                    parts.extend(str(part) for part in output)

            if sorting:
                # 排序键里只按 name-delimiter 连姓名：不插 "and"，也不加 et-al 术语
                # （citeproc-js 的 sort_key_flag 同样跳过这两样）。
                text = self.join(output, NAME_BOUNDARY if pinyin else delimiter)
            elif et_al_truncate and et_al:
                if et_al_last:
                    ellipsis = self.unicode_character('horizontal ellipsis')
                    output[-1] = ellipsis + ' ' + output[-1]
                    text = self.join(output, delimiter)
                elif (delimiter_precedes_et_al == 'always' or
                      (delimiter_precedes_et_al == 'contextual' and
                     len(output) >= 2)):
                    output.append(et_al)
                    text = self.join(output, delimiter)
                else:
                    head = self.join(output, delimiter)
                    # 中文「王等」之间不加空格；西文「Smith et al.」要空格。
                    # 判据是 et-al 术语本身：中文作者遇到英文 `et al.`（Springer
                    # 这类样式）仍然要空格，不能只看姓名。
                    # `et-al-use-first="0"`：名单为空，不能再补一个分隔符
                    seam = '' if last_cjk and _is_cjk_text(et_al) else ' '
                    text = head + seam + et_al if head else et_al
            elif and_ is not None and len(output) > 1:
                text = self.join(output[:-1], ', ')
                if (delimiter_precedes_last == 'always'
                    or (delimiter_precedes_last == 'contextual' and len(output) > 2)):
                    text = self.join([text, ''], ', ')
                else:
                    text += ' '
                text = text + and_term + ' ' + output[-1]
            else:
                text = self.join(output, delimiter)

            return text

    def markup(self, text):
        if text:
            return self.wrap(self.format(text))
        else:
            return None

    def initialize(self, given, mark, context=None):
        init_opt = self.get("initialize")
        if init_opt is None:
            ctx = context if context is not None else self
            parent = _ancestor(ctx, 'citation', 'bibliography')
            init_opt = parent.get("initialize") if parent is not None else None
            if init_opt is None:
                try:
                    init_opt = self.get_root().get("initialize")
                except Exception:
                    init_opt = None
        if init_opt is not None and str(init_opt).lower() == "false":
            # 规范：initialize="false" 不缩写全名，但仍要在**已有的**首字母后补
            # `initialize-with`（`.` + `James T Kirk` → `James T. Kirk`）。
            if mark is None:
                return given
            words = []
            for word in given.split():
                stem = word.rstrip('.')
                if len(stem) == 1 and stem.isalpha() and stem.isupper():
                    words.append(stem + mark)
                else:
                    words.append(word)
            return ' '.join(words)
        # 空 given（中文作者常见：`{"family": "王伟伟", "given": ""}`）没有可缩写的
        # 词，不能凭一个 mark 造出孤立句点。
        if not given.strip():
            return given

        return initialize_given(
            given, mark, self.get_option('initialize-with-hyphen', context))


class Name_Part(CitationStylesElement, Formatted, Affixed, TextCased):
    def format_part(self, given, family):
        if self.get('name') == 'given':
            given = self.wrap(self.format(self.case(given)))
        elif self.get('name') == 'family':
            family = self.wrap(self.format(self.case(family)))
        return given, family


class Et_Al(CitationStylesElement, Formatted, Affixed):
    def process(self, item=None):
        variable = self.get('term', 'et-al')
        return self.get_single_term(variable, language=item_language(item))

    def markup(self, text):
        if text:
            return self.wrap(self.format(text))
        else:
            return None
