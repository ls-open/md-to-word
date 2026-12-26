"""CSL 模型拆分的结构、兼容与解析器注册契约。"""

from __future__ import annotations

import inspect
from contextvars import ContextVar
from io import BytesIO

import md_to_word.csl.model as model
from md_to_word.csl import (
    model_base,
    model_context,
    model_dates,
    model_groups,
    model_labels,
    model_layout,
    model_mixins,
    model_names,
    model_numbers,
    model_rendering,
    model_sorting,
    model_text,
)
from md_to_word.csl.frontend import CitationStylesXML


# 拆分前 `md_to_word.csl.model` 的全部非 dunder 名称。保留这份清单是为了
# 防止重构顺手删掉外部或测试依赖的再导出，而不是鼓励继续扩大 façade。
_LEGACY_EXPORT_NAMES = (
    "ACTIVE_NAME_PARTS",
    "AUTO_YEAR_SUFFIX",
    "Affixed",
    "BLOCK_MODE",
    "Bibliography",
    "Block",
    "CSL_NAMESPACE",
    "Choose",
    "Citation",
    "CitationStylesElement",
    "ConditionFailed",
    "ContextVar",
    "DATES",
    "DISAMBIGUATE_KEYS",
    "Date",
    "DateRange",
    "Date_Part",
    "Delimited",
    "Else",
    "Else_If",
    "Et_Al",
    "FIRST_NAMES",
    "FormatNumber",
    "Formatted",
    "FormattingInstructions",
    "Group",
    "If",
    "Key",
    "LANGUAGE_NAMES",
    "LANG_KEY",
    "LINE_BREAK",
    "Label",
    "Layout",
    "LiteralDate",
    "Locale",
    "Macro",
    "MixedString",
    "NAMES",
    "NAME_BOUNDARY",
    "NUMBERS",
    "Name",
    "Name_Part",
    "Names",
    "Number",
    "PRIMARY_DIALECTS",
    "Parent",
    "Quoted",
    "SEAM_PUNCTUATION",
    "SUBSTITUTE_NAME_PARTS",
    "SomewhatObjectifiedElement",
    "Sort",
    "String",
    "StrippedPeriods",
    "Style",
    "Substitute",
    "Term",
    "Text",
    "TextCased",
    "VariableError",
    "_ANY_GENDER",
    "_CJK_RE",
    "_PENDING_YEAR_SUFFIX",
    "_SORT_PUNCT_RE",
    "_SORT_SPACE_RE",
    "_TERM_FORM_FALLBACK",
    "_ThreadLocalList",
    "_ancestor",
    "_auto_year_suffix",
    "_flatten_key_text",
    "_is_cjk_text",
    "_is_csl",
    "_is_repressed",
    "_join_blocks",
    "_script_language",
    "_sort_key_text",
    "_term_forms",
    "_variable_repressed",
    "case_text",
    "cmp_to_key",
    "detect_script_language",
    "etree",
    "group_frames",
    "initialize_given",
    "is_chinese_collation_locale",
    "is_chinese_item_language",
    "item_language",
    "itemgetter",
    "join",
    "normalize_seam",
    "pad_expanded_page_end",
    "pinyin_name",
    "pinyin_sort_key",
    "pinyin_text",
    "re",
    "romanize",
    "sub_frames",
    "threading",
    "to_ordinal",
    "unicodedata",
)


_OWNERS = {
    model_context: (
        "LANG_KEY",
        "_ANY_GENDER",
        "_TERM_FORM_FALLBACK",
        "_term_forms",
        "CSL_NAMESPACE",
        "_is_csl",
        "_ancestor",
        "_script_language",
        "item_language",
        "DISAMBIGUATE_KEYS",
        "FIRST_NAMES",
        "ACTIVE_NAME_PARTS",
        "SUBSTITUTE_NAME_PARTS",
        "BLOCK_MODE",
        "AUTO_YEAR_SUFFIX",
        "_PENDING_YEAR_SUFFIX",
        "Block",
        "_join_blocks",
        "_ThreadLocalList",
        "group_frames",
        "sub_frames",
        "_is_repressed",
        "_variable_repressed",
    ),
    model_base: (
        "SomewhatObjectifiedElement",
        "CitationStylesElement",
        "Style",
        "Locale",
        "FormattingInstructions",
        "Citation",
        "Bibliography",
        "Term",
    ),
    model_mixins: (
        "Formatted",
        "Affixed",
        "Delimited",
        "Quoted",
        "StrippedPeriods",
        "TextCased",
    ),
    model_numbers: ("FormatNumber", "Number", "to_ordinal", "romanize"),
    model_text: ("Text",),
    model_dates: ("Date", "Date_Part"),
    model_names: ("Names", "Name", "Name_Part", "Et_Al", "_CJK_RE", "_is_cjk_text"),
    model_sorting: (
        "_SORT_PUNCT_RE",
        "_SORT_SPACE_RE",
        "_sort_key_text",
        "_flatten_key_text",
        "Sort",
        "Key",
    ),
    model_rendering: (
        "Parent",
        "ConditionFailed",
        "Choose",
        "If",
        "Else_If",
        "Else",
    ),
    model_labels: ("Label",),
    model_groups: ("Substitute", "Group"),
    model_layout: ("Macro", "Layout", "_auto_year_suffix"),
}


# 每个具体元素都必须直接继承 CitationStylesElement；frontend.py 只读取
# `CitationStylesElement.__subclasses__()`，多包一层抽象基类就会漏注册。
_ELEMENT_BASES = {
    "Style": ("CitationStylesElement",),
    "Locale": ("CitationStylesElement",),
    "Citation": ("FormattingInstructions", "CitationStylesElement"),
    "Bibliography": ("FormattingInstructions", "CitationStylesElement"),
    "Term": ("CitationStylesElement",),
    "Sort": ("CitationStylesElement",),
    "Key": ("CitationStylesElement",),
    "Macro": ("CitationStylesElement", "Parent"),
    "Layout": ("CitationStylesElement", "Parent", "Formatted", "Affixed", "Delimited"),
    "Text": (
        "CitationStylesElement",
        "FormatNumber",
        "Formatted",
        "Affixed",
        "Quoted",
        "TextCased",
        "StrippedPeriods",
    ),
    "Date": ("CitationStylesElement", "Parent", "Formatted", "Affixed", "Delimited"),
    "Date_Part": (
        "CitationStylesElement",
        "Formatted",
        "Affixed",
        "TextCased",
        "StrippedPeriods",
    ),
    "Number": (
        "CitationStylesElement",
        "FormatNumber",
        "Formatted",
        "Affixed",
        "TextCased",
        "StrippedPeriods",
    ),
    "Names": ("CitationStylesElement", "Parent", "Formatted", "Affixed", "Delimited"),
    "Name": ("CitationStylesElement", "Formatted", "Affixed", "Delimited"),
    "Name_Part": ("CitationStylesElement", "Formatted", "Affixed", "TextCased"),
    "Et_Al": ("CitationStylesElement", "Formatted", "Affixed"),
    "Substitute": ("CitationStylesElement", "Parent"),
    "Label": (
        "CitationStylesElement",
        "Formatted",
        "Affixed",
        "StrippedPeriods",
        "TextCased",
    ),
    "Group": ("CitationStylesElement", "Parent", "Formatted", "Affixed", "Delimited"),
    "Choose": ("CitationStylesElement", "Parent"),
    "If": ("CitationStylesElement", "Parent"),
    "Else_If": ("If", "CitationStylesElement"),
    "Else": ("CitationStylesElement", "Parent"),
}


_ELEMENT_MROS = {
    "Style": ("Style", "CitationStylesElement", "SomewhatObjectifiedElement"),
    "Locale": ("Locale", "CitationStylesElement", "SomewhatObjectifiedElement"),
    "Citation": (
        "Citation", "FormattingInstructions", "CitationStylesElement",
        "SomewhatObjectifiedElement",
    ),
    "Bibliography": (
        "Bibliography", "FormattingInstructions", "CitationStylesElement",
        "SomewhatObjectifiedElement",
    ),
    "Term": ("Term", "CitationStylesElement", "SomewhatObjectifiedElement"),
    "Number": (
        "Number", "CitationStylesElement", "SomewhatObjectifiedElement",
        "FormatNumber", "Formatted", "Affixed", "TextCased", "StrippedPeriods",
    ),
    "Text": (
        "Text", "CitationStylesElement", "SomewhatObjectifiedElement",
        "FormatNumber", "Formatted", "Affixed", "Quoted", "TextCased",
        "StrippedPeriods",
    ),
    "Choose": (
        "Choose", "CitationStylesElement", "SomewhatObjectifiedElement", "Parent",
    ),
    "If": ("If", "CitationStylesElement", "SomewhatObjectifiedElement", "Parent"),
    "Else_If": (
        "Else_If", "If", "CitationStylesElement", "SomewhatObjectifiedElement",
        "Parent",
    ),
    "Else": ("Else", "CitationStylesElement", "SomewhatObjectifiedElement", "Parent"),
    "Date": (
        "Date", "CitationStylesElement", "SomewhatObjectifiedElement", "Parent",
        "Formatted", "Affixed", "Delimited",
    ),
    "Date_Part": (
        "Date_Part", "CitationStylesElement", "SomewhatObjectifiedElement",
        "Formatted", "Affixed", "TextCased", "StrippedPeriods",
    ),
    "Names": (
        "Names", "CitationStylesElement", "SomewhatObjectifiedElement", "Parent",
        "Formatted", "Affixed", "Delimited",
    ),
    "Name": (
        "Name", "CitationStylesElement", "SomewhatObjectifiedElement",
        "Formatted", "Affixed", "Delimited",
    ),
    "Name_Part": (
        "Name_Part", "CitationStylesElement", "SomewhatObjectifiedElement",
        "Formatted", "Affixed", "TextCased",
    ),
    "Et_Al": (
        "Et_Al", "CitationStylesElement", "SomewhatObjectifiedElement",
        "Formatted", "Affixed",
    ),
    "Sort": ("Sort", "CitationStylesElement", "SomewhatObjectifiedElement"),
    "Key": ("Key", "CitationStylesElement", "SomewhatObjectifiedElement"),
    "Label": (
        "Label", "CitationStylesElement", "SomewhatObjectifiedElement",
        "Formatted", "Affixed", "StrippedPeriods", "TextCased",
    ),
    "Substitute": (
        "Substitute", "CitationStylesElement", "SomewhatObjectifiedElement", "Parent",
    ),
    "Group": (
        "Group", "CitationStylesElement", "SomewhatObjectifiedElement", "Parent",
        "Formatted", "Affixed", "Delimited",
    ),
    "Macro": (
        "Macro", "CitationStylesElement", "SomewhatObjectifiedElement", "Parent",
    ),
    "Layout": (
        "Layout", "CitationStylesElement", "SomewhatObjectifiedElement", "Parent",
        "Formatted", "Affixed", "Delimited",
    ),
}


def test_facade_keeps_every_legacy_name() -> None:
    missing = [name for name in _LEGACY_EXPORT_NAMES if not hasattr(model, name)]

    assert missing == []


def test_each_definition_has_one_semantic_home_and_is_reexported() -> None:
    for module, names in _OWNERS.items():
        for name in names:
            exported = getattr(model, name)
            defined = getattr(module, name)
            assert exported is defined, name
            if inspect.isclass(defined) or inspect.isfunction(defined):
                assert defined.__module__ == module.__name__, name


def test_shared_context_state_and_mixins_keep_identity() -> None:
    assert model.ContextVar is ContextVar
    assert model._ThreadLocalList is model_context._ThreadLocalList
    assert model.group_frames is model_context.group_frames
    assert model.sub_frames is model_context.sub_frames
    assert isinstance(model.group_frames, model._ThreadLocalList)
    assert isinstance(model.sub_frames, model._ThreadLocalList)

    for name in (
        "DISAMBIGUATE_KEYS",
        "FIRST_NAMES",
        "ACTIVE_NAME_PARTS",
        "SUBSTITUTE_NAME_PARTS",
        "BLOCK_MODE",
        "AUTO_YEAR_SUFFIX",
        "_PENDING_YEAR_SUFFIX",
    ):
        assert getattr(model, name) is getattr(model_context, name)
        assert isinstance(getattr(model, name), ContextVar)

    for name in _OWNERS[model_mixins]:
        assert getattr(model, name) is getattr(model_mixins, name)


def test_element_bases_and_mro_are_unchanged() -> None:
    registered = {cls.__name__: cls for cls in model.CitationStylesElement.__subclasses__()}

    assert set(registered) == set(_ELEMENT_BASES)
    for name, expected_bases in _ELEMENT_BASES.items():
        cls = registered[name]
        assert tuple(base.__name__ for base in cls.__bases__) == expected_bases, name
        model_mro = tuple(
            c.__name__ for c in cls.__mro__
            if c.__module__.startswith("md_to_word.csl.")
        )
        assert model_mro == _ELEMENT_MROS[name], name

    assert model.SomewhatObjectifiedElement.__bases__ == (model.etree.ElementBase,)
    assert model.CitationStylesElement.__bases__ == (model.SomewhatObjectifiedElement,)


def test_frontend_registers_every_split_element_class() -> None:
    tags = {
        cls.__name__.replace("_", "-").lower(): cls
        for cls in model.CitationStylesElement.__subclasses__()
    }
    assert set(tags) == {
        name.replace("_", "-").lower() for name in _ELEMENT_BASES
    }

    children = "".join(f"<{tag}/>" for tag in tags if tag != "style")
    xml = (
        f'<style xmlns="{model.CSL_NAMESPACE}">{children}</style>'
    ).encode("utf-8")
    root = CitationStylesXML(BytesIO(xml)).root

    assert type(root) is model.Style
    for tag, cls in tags.items():
        if tag == "style":
            continue
        node = root.find(f"{{{model.CSL_NAMESPACE}}}{tag}")
        assert node is not None, tag
        assert type(node) is cls, tag
