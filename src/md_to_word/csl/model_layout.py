"""宏与布局的顶层渲染编排。"""

from .model_base import CitationStylesElement
from .model_context import (
    AUTO_YEAR_SUFFIX,
    BLOCK_MODE,
    CITATION_ITEM_OUTPUTS,
    _PENDING_YEAR_SUFFIX,
    group_frames,
)
from .model_mixins import Affixed, Delimited, Formatted
from .model_rendering import Parent
from .source import VariableError
from .string import String


class Macro(CitationStylesElement, Parent):

    def render(self, item, context=None, sort_options=None):
        frame = [False, False]
        group_frames.append(frame)
        failed = False
        try:
            out = self.render_children(item, context=context,
                                       sort_options=sort_options)
        except VariableError:
            failed = True
            out = None
        finally:
            group_frames.pop()
        if failed or (frame[0] and not frame[1]):
            if group_frames and frame[0]:
                group_frames[-1][0] = True
            return None
        if out and group_frames:
            # CSL 1.0：非空 macro 自身未因变量全空失败时，在外层 `<group>` 中视同非空变量输出
            group_frames[-1][0] = True
            group_frames[-1][1] = True
        return out


class Layout(CitationStylesElement, Parent, Formatted, Affixed, Delimited):
    def render_citation(self, citation, callback, layout_for=None):
        # first sort citation items according to bibliography order
        bibliography = citation.bibliography
        good_cites = [cite for cite in citation.cites if not cite.is_bad()]
        bad_cites = [cite for cite in citation.cites if cite.is_bad()]
        # 只有数字制需要按编号升序排出（`[2], [1]` → `[1], [2]`）；作者-年份制
        # 没有 `<sort>` 时按作者在正文里的书写顺序，不能按文献表排序。
        try:
            numeric = bool(self.get_root().xpath_search(
                './/cs:text[@variable="citation-number"]'))
        except Exception:
            numeric = False
        if numeric and self.getparent().sort is None:
            good_cites.sort(key=lambda item: bibliography.keys.index(item.key))
        # sort using citation/sort element
        if self.getparent().sort is not None:
            good_cites = self.getparent().sort.sort(good_cites, self)
        captured = CITATION_ITEM_OUTPUTS.get() if numeric else None
        out = []
        for item in good_cites:
            layout = layout_for(item) if layout_for else self
            layout.repressed = {}
            prefix = item.get('prefix', '')
            suffix = item.get('suffix', '')
            pending_token = _PENDING_YEAR_SUFFIX.set(_auto_year_suffix(item))
            try:
                output = layout.render_children(item)
                if output is not None:
                    text = prefix + output + suffix
                    if captured is not None:
                        # This is exactly what a one-item layout render would
                        # return: the style's layout affixes and run format are
                        # applied before flattening. The complete citation still
                        # runs only once; no per-item engine pass is needed.
                        captured.append((
                            item.number,
                            self.format(self.wrap(self.join([text]))),
                        ))
                    out.append(text)
                    self.getparent().cites.append(item)
            except VariableError:
                pass
            finally:
                _PENDING_YEAR_SUFFIX.reset(pending_token)
        for item in bad_cites:
            callback_value = callback(item)
            out.append(callback_value or f'{item.key}?')
        joined = self.join(out)
        # 没有任何内容时不要只印 layout 的前后缀（那会留下一个孤零零的 `()`）。
        if not out or str(joined) == '':
            return String('')
        return self.format(self.wrap(joined))

    def render_bibliography(self, citation_items, layout_for=None):
        output_items = []
        token = BLOCK_MODE.set(True)
        try:
            for item in citation_items:
                layout = layout_for(item) if layout_for else self
                layout.repressed = {}
                pending_token = _PENDING_YEAR_SUFFIX.set(_auto_year_suffix(item))
                try:
                    text = layout.format(layout.wrap(layout.render_children(item)))
                finally:
                    _PENDING_YEAR_SUFFIX.reset(pending_token)
                if text is not None:
                    output_items.append(text)
        finally:
            BLOCK_MODE.reset(token)
        return output_items


def _auto_year_suffix(item) -> str | None:
    """当前条目要由引擎贴上的年份后缀；样式已显式渲染时 AUTO_YEAR_SUFFIX 为假。"""
    if not AUTO_YEAR_SUFFIX.get():
        return None
    value = item.reference.get('year_suffix')
    return str(value) if value else None
