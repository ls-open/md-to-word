"""分组、替代与回退渲染元素。"""

from .model_base import CitationStylesElement
from .model_context import (
    _is_csl,
    _join_blocks,
    group_frames,
    sub_frames,
)
from .model_mixins import Affixed, Delimited, Formatted
from .model_names import Names
from .model_rendering import Choose, If, Parent
from .source import VariableError


class Substitute(CitationStylesElement, Parent):

    @staticmethod
    def _candidates(child, item, context):
        """Rendering elements inside a `<choose>` are substitute alternatives too.

        CSL styles commonly put several `<names>`/`<text>` elements inside one
        `<choose><if>…</if></choose>` under `<substitute>` (e.g. Chicago lists
        editor, translator and collection-editor this way). citeproc-js takes
        the first non-empty one, not their concatenation.
        """
        if isinstance(child, Choose):
            for branch in child.getchildren():
                if isinstance(branch, If) and not branch.matches(item, context):
                    continue
                # The first matching branch decides; its children are tried in
                # order and nested choose elements are flattened the same way.
                for node in branch.getchildren():
                    yield from Substitute._candidates(node, item, context)
                return
        else:
            yield child

    def render(self, item, context=None, **kwargs):
        ctx = context if context is not None else self
        parent = self.getparent()
        parent_names = parent if _is_csl(parent, 'names') else None
        candidates = []
        for child in self.getchildren():
            candidates.extend(self._candidates(child, item, ctx))
        for child in candidates:
            staging: dict[str, set[str]] = {}
            sub_group_frame = [False, False]
            sub_frames.append((parent_names, staging))
            group_frames.append(sub_group_frame)
            text = None
            try:
                if isinstance(child, Names) and child.name is None and parent_names is not None:
                    text = child.render(item, names_context=parent_names, context=ctx, **kwargs)
                else:
                    text = child.render(item, context=ctx, **kwargs)
            except VariableError:
                continue
            finally:
                sub_frames.pop()
                group_frames.pop()
            if text:
                if group_frames and sub_group_frame[1]:
                    group_frames[-1][0] = True
                    group_frames[-1][1] = True
                try:
                    layout = ctx.get_layout()
                except Exception:
                    return text
                for rtag, rvars in staging.items():
                    bucket = layout.repressed.setdefault(rtag, [])
                    for rvar in rvars:
                        if rvar not in bucket:
                            bucket.append(rvar)
                direct_var = child.get("variable")
                if direct_var:
                    bucket = layout.repressed.setdefault(child.tag, [])
                    for rvar in direct_var.split():
                        if rvar not in bucket:
                            bucket.append(rvar)
                return text
        if group_frames:
            group_frames[-1][0] = True
        return None


class Group(CitationStylesElement, Parent, Formatted, Affixed, Delimited):

    def markup(self, text):
        if text:
            return self.wrap(self.format(text))
        else:
            return None

    def process(self, item, context=None, **kwargs):
        frame = [False, False]
        group_frames.append(frame)
        rendered = False
        try:
            output = []
            delimiter = self.get("delimiter", "")
            for child in self.iterchildren():
                try:
                    if isinstance(child, Choose):
                        child_text = child.render(item, context=context, delimiter=delimiter, **kwargs)
                    else:
                        child_text = child.render(item, context=context, **kwargs)
                    if child_text is not None:
                        output.append(child_text)
                except VariableError:
                    pass
            output = [part for part in output if part is not None]
            success = (not frame[0]) or frame[1]
            if output and success:
                rendered = True
                return _join_blocks(output, self.get('delimiter', ''))
            raise VariableError
        finally:
            group_frames.pop()
            if group_frames:
                if rendered:
                    # A non-empty nested group counts as a non-empty variable
                    # for the enclosing group (even when it only rendered
                    # static text/terms, as IEEE's `[Online]` group does).
                    group_frames[-1][0] = True
                    group_frames[-1][1] = True
                else:
                    # A suppressed nested group still reports that a variable
                    # was called inside it, so an enclosing group with only
                    # static text (APA's "Original work published") is
                    # suppressed as required by CSL.
                    group_frames[-1][0] = group_frames[-1][0] or frame[0]
