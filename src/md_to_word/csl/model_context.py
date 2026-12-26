"""CSL 求值共享的上下文状态、项语言推断与变量抑制工具。

这里只保存跨元素共享的不可变常量、ContextVar、线程局部帧栈和纯辅助函数；
渲染元素从更上层模块定义，避免模型模块之间互相初始化。
"""

import threading
from contextvars import ContextVar

from .source import VariableError
from .string import LINE_BREAK, MixedString, normalize_seam
from md_to_word.utils.text_syntax import detect_script_language


LANG_KEY = '{http://www.w3.org/XML/1998/namespace}lang'

# 查术语性数变体时的“不限”——样例：locale 只有 `1ʳᵉ`/`1ᵉʳ`、没有中性变体。
_ANY_GENDER = object()

# CSL 1.0.2：请求的 form 在 locale 里没有时逐级回退，最后才是 long。
_TERM_FORM_FALLBACK = {
    'verb-short': ('verb-short', 'verb', None),
    'verb': ('verb', None),
    'symbol': ('symbol', 'short', None),
    'short': ('short', None),
    'long': (None,),
}


def _term_forms(form):
    return _TERM_FORM_FALLBACK.get(form, (form,))

CSL_NAMESPACE = 'http://purl.org/net/xbiblio/csl'


def _is_csl(node, *names):
    """`node` 是 CSL 命名空间下的 `names` 之一。"""
    tag = node.tag if node is not None else None
    return (isinstance(tag, str)
            and tag.startswith('{' + CSL_NAMESPACE + '}')
            and tag.rsplit('}', 1)[-1] in names)


def _ancestor(node, *names, include_self=False):
    """最近的 CSL 祖先（或自身）；xpath 的 `ancestor::…[1]` 慢在每次重新求值。"""
    if not include_self:
        node = node.getparent()
    while node is not None and not _is_csl(node, *names):
        node = node.getparent()
    return node


def _script_language(text):
    return detect_script_language(text)


def item_language(item):
    """CSL-JSON `language` of the item, or a script-based inference.

    Terms are looked up per item, not per document: a Chinese paper can cite an
    English work, and GB/T 7714 requires `et al.` for that entry while Chinese
    entries use `等`. Many BibTeX entries omit `language`, so fall back to the
    script of the title (then the names) rather than the document locale.
    """
    if item is None:
        return None
    reference = getattr(item, 'reference', None)
    if reference is None:
        return None
    try:
        language = str(reference.language).strip()
    except (AttributeError, VariableError, KeyError):
        language = ''
    if language:
        return language

    title = reference.get('title')
    if title:
        inferred = _script_language(str(title))
        if inferred:
            return inferred
    for role in ('author', 'editor', 'translator'):
        people = reference.get(role) or []
        text = ' '.join(
            str(person.get('family') or person.get('literal') or '')
            for person in people
        )
        inferred = _script_language(text)
        if inferred:
            return inferred
    return None

# 消歧阶段由引文编排层写入；`<if disambiguate="true">` 在渲染期读取。
DISAMBIGUATE_KEYS: ContextVar[frozenset[str]] = ContextVar(
    "md2word_disambiguate_keys", default=frozenset()
)

# 文献表渲染期间收集 `<names>` 的输出，供 `subsequent-author-substitute` 判断
# 相邻两条的作者是否相同。引文编排层在渲染单条前后设置/复位。
FIRST_NAMES: ContextVar[list[str] | None] = ContextVar(
    "md2word_first_names", default=None
)
# 当前 `<names>` 元素里实际渲染出的姓名列表（不含 et al. / and / label）。
# citeproc-js 的 subsequent-author-substitute 也按这个列表比较，所以
# “Brown, Alex” 与 “Brown, Alex, et al.” 视为同一位作者。
ACTIVE_NAME_PARTS: ContextVar[list[str] | None] = ContextVar(
    "md2word_active_name_parts", default=None
)
# 每条文献表条目渲染完后，收集第一段作者名单的姓名列表；由引文编排层设置。
SUBSTITUTE_NAME_PARTS: ContextVar[list[list[str]] | None] = ContextVar(
    "md2word_substitute_name_parts", default=None
)

# 数字制引文完整布局一次时，顺手保存每条引用单独套用 layout 后的值。结构化
# 区间折叠需要“已知编号 + 每条实际 run”，但另起 N 次渲染会把一次引文变成 N+1
# 次。这里挂的是同一次布局已经算出的值，出口仍是普通 MixedString，不改变公共 run。
CITATION_ITEM_OUTPUTS: ContextVar[list[tuple[int, object]] | None] = ContextVar(
    "md2word_citation_item_outputs", default=None
)

# `display="block"` 只在文献表里有意义；正文引用不受影响。
BLOCK_MODE: ContextVar[bool] = ContextVar("md2word_block_mode", default=False)

# 样式没有显式渲染 `year-suffix` 时，由引擎把后缀贴在 issued 日期实际渲染出的
# 年份后面（CSL 的默认位置）。前一个 ContextVar 由引文编排层打开；后一个只在一次
# `Date` 渲染期间携带本轮要贴的后缀，由第一个 year date-part 取走。
AUTO_YEAR_SUFFIX: ContextVar[bool] = ContextVar(
    "md2word_auto_year_suffix", default=False
)
_PENDING_YEAR_SUFFIX: ContextVar[str | None] = ContextVar(
    "md2word_pending_year_suffix", default=None
)


class Block(MixedString):
    """由 `display="block"` 元素渲染出的值：父级在它前后断行。"""


def _join_blocks(parts, delimiter=''):
    """按 `display="block"` 组装子元素：块与相邻元素之间用换行代替分隔符。

    非块分支与 `string.join()` 一样做两次边界归一化：先接分隔符、再接内容。直接把
    `output + delimiter + part` 拼起来会跳过其中一次，`"Things. "` 后接 `". "`
    就会留下两个空格。
    """
    output = None
    previous_block = False
    for part in parts:
        # 空串不是内容：留着它会多出分隔符和多余空格（`2017.  University`）。
        if part is None or str(part) == '':
            continue
        is_block = isinstance(part, Block)
        if output is None:
            output = part
        elif is_block or previous_block:
            output = output + LINE_BREAK + part
        else:
            output = output + normalize_seam(output, delimiter)
            output = output + normalize_seam(output, part)
        previous_block = is_block
    return output


class _ThreadLocalList:
    """每个线程一份的列表，接口与 `list` 相同。

    渲染期的 `<group>` / `<substitute>` 帧栈是可变状态；MCP 会在线程池里并发导出，
    模块级列表会让两个导出互相串帧，所以按线程转发。
    """

    def __init__(self) -> None:
        self._local = threading.local()

    @property
    def _items(self) -> list:
        try:
            return self._local.items
        except AttributeError:
            items: list = []
            self._local.items = items
            return items

    def __getitem__(self, index):
        return self._items[index]

    def __setitem__(self, index, value) -> None:
        self._items[index] = value

    def __delitem__(self, index) -> None:
        del self._items[index]

    def __len__(self) -> int:
        return len(self._items)

    def __bool__(self) -> bool:
        return bool(self._items)

    def __iter__(self):
        return iter(self._items)

    def __repr__(self) -> str:
        return repr(self._items)

    def append(self, value) -> None:
        self._items.append(value)

    def pop(self, index=-1):
        return self._items.pop(index)

    def clear(self) -> None:
        self._items.clear()


# [var_called, var_rendered]
group_frames = _ThreadLocalList()
# (parent_names_elem, staging_repressed)
sub_frames = _ThreadLocalList()


def _is_repressed(elem, var, context) -> bool:
    if not var:
        return False
    ctx = context if context is not None else elem
    try:
        repressed = getattr(ctx.get_layout(), "repressed", {})
    except Exception:
        return False
    for item_var in repressed.get(elem.tag, ()):
        if item_var and var in item_var.split():
            return True
    return False


def _variable_repressed(var, context) -> bool:
    """变量是否在 substitute 里已经渲染过——不限于同一元素类型。

    `<substitute>` 用题名替掉作者时，会同时把 edition 渲染进替身；后文的
    `<label variable="edition"/>` 若只按自己的 tag 查，标签会留下来（APA 的
    `(ed.).` 就是这么来的）。
    """
    if not var:
        return False
    try:
        layout = context.get_layout()
    except Exception:
        return False
    for variables in getattr(layout, "repressed", {}).values():
        for entry in variables or ():
            if var in str(entry).split():
                return True
    return False
