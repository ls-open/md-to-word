"""样式事实只有一个读取口：`StyleProfile`。

以前 `CitationEngine` 一半读解析后的 `<citation>` 属性，一半用正则扫原文；两套
读法对单引号、注释和宏的处理不同，改动一处就容易和另一处漂开。
"""

from __future__ import annotations

import pytest

from md_to_word.config import get_csl_dir
from md_to_word.csl.frontend import CitationStylesStyle
from md_to_word.csl.profile import StyleProfile
from md_to_word.transform.citations import CitationEngine, CiteRequest

CSL = get_csl_dir()


def _profile(name: str) -> StyleProfile:
    path = CSL / f"{name}.csl"
    style = CitationStylesStyle(str(path))
    return StyleProfile.read(style, path.read_text(encoding="utf-8"))


def test_apa_profile_reads_root_and_citation_options() -> None:
    profile = _profile("apa")
    assert profile.page_range_format == "expanded"
    assert profile.initialize_with == ". "
    assert profile.initialize_with_set is True
    assert profile.punctuation_in_quote is True
    assert profile.collapse == "year"
    assert profile.collapse_delimiter == ", "
    assert profile.renders_citation_number is False


def test_iso690_profile_keeps_after_collapse_delimiter() -> None:
    profile = _profile("iso690-author-date-en")
    assert profile.collapse == "year"
    assert profile.collapse_delimiter == "; "


def test_gbt_numeric_profile_reads_number_affixes() -> None:
    profile = _profile("chinese-gb7714-2015-numeric")
    assert profile.number_affixes == ("[", "]")
    assert profile.renders_citation_number is True
    assert profile.first_field_column is True
    assert profile.gbt_language_groups is False


def test_gbt_author_date_profile_is_the_language_grouping_style() -> None:
    profile = _profile("chinese-gb7714-2015-author-date")
    assert profile.gbt_language_groups is True


def test_profile_records_initialize_with_and_name_sort_order() -> None:
    iso = _profile("iso690-author-date-en")
    assert iso.initialize_with_set is False
    assert iso.name_as_sort_order is None
    gbt = _profile("chinese-gb7714-2015-author-date")
    assert gbt.initialize_with_set is True
    assert gbt.name_as_sort_order == "all"
    assert gbt.sort_separator == " "


def test_cite_accepts_named_requests_only() -> None:
    engine = CitationEngine(
        "@book{smith2020, author={Smith, John}, title={Book}, year={2020}}",
        CSL / "apa.csl",
        lang="en",
    )
    request = CiteRequest(
        "smith2020", "12", "see", "chapter", True,
    )
    assert request.key == "smith2020" and request.suppress_author
    with pytest.raises(TypeError, match="CiteRequest"):
        engine.cite([("smith2020", "")])
    assert "".join(text for text, _fmt in engine.cite([CiteRequest("smith2020")])) == (
        "(Smith, 2020)"
    )


def test_gbt_language_grouping_survives_a_localized_title(tmp_path) -> None:
    """GB/T 的识别不能只看英文 title；本地化标题/store id 改了仍要分组。"""
    path = CSL / "chinese-gb7714-2015-author-date.csl"
    text = path.read_text(encoding="utf-8").replace(
        "<title>China National Standard GB/T 7714-2015 (author-date, 中文)</title>",
        "<title>文献著录规则</title>",
    )
    style_path = tmp_path / "localized.csl"
    style_path.write_text(text, encoding="utf-8")
    style = CitationStylesStyle(str(style_path))
    profile = StyleProfile.read(style, text)
    assert profile.gbt_language_groups is True
