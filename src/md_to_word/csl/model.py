"""CSL 求值模型的兼容入口。

实现按职责拆分到同目录的 `model_*` 模块。本模块保留拆分前的全部导入路径、
全局对象与类名，外部代码和 lxml 元素类自动发现无需感知内部布局。
"""

# 保留旧模块对外可见的标准库、依赖与 package 级导入名。
import re  # noqa: F401
import threading  # noqa: F401
import unicodedata  # noqa: F401
from contextvars import ContextVar  # noqa: F401
from functools import cmp_to_key  # noqa: F401
from operator import itemgetter  # noqa: F401

from lxml import etree  # noqa: F401

from . import DATES, LANGUAGE_NAMES, NAMES, NUMBERS, PRIMARY_DIALECTS  # noqa: F401
from .pinyin_sort import (  # noqa: F401
    NAME_BOUNDARY,
    is_chinese_collation_locale,
    is_chinese_item_language,
    pinyin_name,
    pinyin_sort_key,
    pinyin_text,
)
from .source import DateRange, LiteralDate, VariableError  # noqa: F401
from .string import (  # noqa: F401
    LINE_BREAK,
    SEAM_PUNCTUATION,
    MixedString,
    String,
    case_text,
    join,
    normalize_seam,
)
from md_to_word.utils.text_syntax import detect_script_language  # noqa: F401
from ..utils.names import initialize_given  # noqa: F401
from ..utils.pages import pad_expanded_page_end  # noqa: F401

from .model_context import (  # noqa: F401
    ACTIVE_NAME_PARTS,
    AUTO_YEAR_SUFFIX,
    BLOCK_MODE,
    CSL_NAMESPACE,
    DISAMBIGUATE_KEYS,
    FIRST_NAMES,
    LANG_KEY,
    SUBSTITUTE_NAME_PARTS,
    Block,
    _ANY_GENDER,
    _PENDING_YEAR_SUFFIX,
    _TERM_FORM_FALLBACK,
    _ThreadLocalList,
    _ancestor,
    _is_csl,
    _is_repressed,
    _join_blocks,
    _script_language,
    _term_forms,
    _variable_repressed,
    group_frames,
    item_language,
    sub_frames,
)
from .model_base import (  # noqa: F401
    Bibliography,
    Citation,
    CitationStylesElement,
    FormattingInstructions,
    Locale,
    SomewhatObjectifiedElement,
    Style,
    Term,
)
from .model_mixins import (  # noqa: F401
    Affixed,
    Delimited,
    Formatted,
    Quoted,
    StrippedPeriods,
    TextCased,
)
from .model_numbers import (  # noqa: F401
    FormatNumber,
    Number,
    romanize,
    to_ordinal,
)
from .model_text import Text  # noqa: F401
from .model_dates import Date, Date_Part  # noqa: F401
from .model_names import (  # noqa: F401
    Et_Al,
    Name,
    Name_Part,
    Names,
    _CJK_RE,
    _is_cjk_text,
)
from .model_sorting import (  # noqa: F401
    Key,
    Sort,
    _SORT_PUNCT_RE,
    _SORT_SPACE_RE,
    _flatten_key_text,
    _sort_key_text,
)
from .model_rendering import (  # noqa: F401
    Choose,
    ConditionFailed,
    Else,
    Else_If,
    If,
    Parent,
)
from .model_labels import Label  # noqa: F401
from .model_groups import Group, Substitute  # noqa: F401
from .model_layout import Layout, Macro, _auto_year_suffix  # noqa: F401
