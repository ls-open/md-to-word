"""Tests for Simplified Chinese Hanyu Pinyin collation and shxyj.csl (issue #19)."""

from __future__ import annotations

import json
from pathlib import Path

from md_to_word.csl.pinyin_sort import (
    is_chinese_collation_locale,
    is_chinese_item_language,
    pinyin_name,
    pinyin_text,
)
from md_to_word.csl.source import Name
from md_to_word.transform.bibtex import parse_bibtex
from md_to_word.transform.citations import CitationEngine


def _render_bib(style_name: str, entries: list[dict], cite_keys: list[str]) -> list[str]:
    csl_path = Path("src/md_to_word/resources/csl") / style_name
    engine = CitationEngine(json.dumps(entries, ensure_ascii=False), csl_path)
    engine.reserve(cite_keys)
    for key in cite_keys:
        engine.cite([(key,)])
    return engine.bibliography()


def _zh_entry(key: str, author: list[dict], year: int = 2024, title: str = "测试文献") -> dict:
    return {
        "id": key,
        "type": "article-journal",
        "author": author,
        "title": title,
        "container-title": "示例期刊",
        "issued": {"date-parts": [[year]]},
        "language": "zh-CN",
    }


def test_locale_gating() -> None:
    for loc in ("zh", "zh-CN", "zh_cn", "zh-SG", "zh-Hans", "zh-Hans-CN"):
        assert is_chinese_collation_locale(loc), loc
    for loc in ("", None, "en-US", "zh-TW", "zh-HK", "zh-MO", "zh-Hant", "ja-JP"):
        assert not is_chinese_collation_locale(loc), loc


def test_item_language_gating() -> None:
    for lang in ("zh", "zh-CN", "zh_TW", "ZH-hans"):
        assert is_chinese_item_language(lang), lang
    for lang in ("", None, "en", "en-US", "ja", "ko", "fr"):
        assert not is_chinese_item_language(lang), lang


def test_tone_and_umlaut_order() -> None:
    # Per-syllable tone tie-break: 汪(wang1) < 王(wang2), even before next char.
    assert pinyin_text("汪洋") < pinyin_text("王安")
    assert pinyin_text("汪一") < pinyin_text("王一")
    # ü normalized to v matches 《现代汉语词典》: lu < luan < ... < lv.
    assert pinyin_text("卢一") < pinyin_text("路一") < pinyin_text("吕一")
    # Shorter prefix first.
    assert pinyin_text("王") < pinyin_text("王安") < pinyin_text("王一")


def test_polyphonic_surnames_and_organization_literal_guard() -> None:
    cases = [
        ({"family": "仇", "given": "英"}, "qiu2"),
        ({"family": "区", "given": "永祥"}, "ou1"),
        ({"family": "區", "given": "永祥"}, "ou1"),
        ({"family": "单", "given": "雄信"}, "shan4"),
        ({"family": "單", "given": "雄信"}, "shan4"),
        ({"family": "解", "given": "振华"}, "xie4"),
        ({"family": "查", "given": "良镛"}, "zha1"),
        ({"family": "曾", "given": "一"}, "zeng1"),
        ({"family": "朴", "given": "槿惠"}, "piao2"),
        ({"family": "乐", "given": "正"}, "yue4"),
        ({"family": "盖", "given": "丽丽"}, "ge3"),
        ({"family": "缪", "given": "斯"}, "miao4"),
        ({"family": "翟", "given": "志刚"}, "zhai2"),
        ({"family": "覃", "given": "伟"}, "qin2"),
        ({"family": "种", "given": "师道"}, "chong2"),
        ({"family": "種", "given": "師道"}, "chong2"),
        ({"family": "薄", "given": "一波"}, "bo2"),
        ({"family": "隗", "given": "嚣"}, "wei3"),
        ({"family": "纪", "given": "晓岚"}, "ji3"),
        ({"family": "紀", "given": "曉嵐"}, "ji3"),
        ({"family": "过", "given": "茂"}, "guo1"),
        ({"family": "過", "given": "茂"}, "guo1"),
        ({"family": "都", "given": "明"}, "du1"),
        ({"family": "要", "given": "离"}, "yao1"),
        ({"family": "黑", "given": "子"}, "he4"),
        ({"family": "能", "given": "英"}, "nai4"),
        ({"family": "欧阳", "given": "修"}, "ou1\x01yang2"),
        ({"family": "诸葛", "given": "亮"}, "zhu1\x01ge3"),
        ({"family": "諸葛", "given": "亮"}, "zhu1\x01ge3"),
        ({"family": "单于", "given": "明"}, "chan2\x01yu2"),
        ({"family": "乐正", "given": "明"}, "yue4\x01zheng4"),
        ({"family": "长孙", "given": "明"}, "zhang3\x01sun1"),
        ({"family": "万俟", "given": "明"}, "mo4\x01qi2"),
        ({"family": "尉迟", "given": "明"}, "yu4\x01chi2"),
    ]
    for data, expected_prefix in cases:
        key = pinyin_name(Name(**data))
        assert key is not None and key.startswith(expected_prefix), (data, key, expected_prefix)

    # CSL literal names are organizations by default; short ones must not get
    # personal-name surname overrides (乐山 le4, 解放军 jie3, 华为 hua2).
    for literal, expected_prefix in (
        ("单一窗口研究中心", "dan1"),
        ("乐山", "le4"),
        ("解放军", "jie3"),
        ("华为", "hua2"),
    ):
        org_key = pinyin_name(Name(literal=literal))
        assert org_key is not None and org_key.startswith(expected_prefix), (
            literal, org_key, expected_prefix
        )


def test_mixed_text_does_not_crash() -> None:
    key_num = pinyin_text("2024年中国经济")
    key_en = pinyin_text("AI赋能教育")
    assert key_num.startswith("2024\x01nian2")
    assert key_en.startswith("ai\x01fu4")


def test_macro_sort_preserves_generated_pinyin_boundaries() -> None:
    entries = [
        _zh_entry("ai_han", [{"literal": "AI阿"}]),
        _zh_entry("ai", [{"literal": "爱"}]),
    ]
    bib = _render_bib("shxyj.csl", entries, ["ai_han", "ai"])
    assert bib[0].startswith("AI阿"), bib
    assert bib[1].startswith("爱"), bib


def test_issue_19_repro_gbt_and_shxyj() -> None:
    entries = parse_bibtex(r"""
@article{a, author={{王一}}, title={测试文献A}, journal={示例期刊}, year={2024}, langid={chinese}}
@article{b, author={{陈一}}, title={测试文献B}, journal={示例期刊}, year={2024}, langid={chinese}}
@article{c, author={{刘一}}, title={测试文献C}, journal={示例期刊}, year={2024}, langid={chinese}}
@article{d, author={{黄一}}, title={测试文献D}, journal={示例期刊}, year={2024}, langid={chinese}}
""")
    assert [e["author"][0] for e in entries] == [
        {"literal": value} for value in ("王一", "陈一", "刘一", "黄一")
    ]
    assert [e["language"] for e in entries] == ["zh"] * 4
    for style in ("chinese-gb7714-2015-author-date.csl", "shxyj.csl"):
        bib = _render_bib(style, entries, ["a", "b", "c", "d"])
        authors = [line[:2] for line in bib]
        assert authors == ["陈一", "黄一", "刘一", "王一"], (style, bib)


def test_polyphonic_surname_readings_change_bibliography_order() -> None:
    entries = [
        _zh_entry("bai", [{"family": "白", "given": "一"}]),
        _zh_entry("bao", [{"family": "鲍", "given": "一"}]),
        _zh_entry("bo", [{"family": "薄", "given": "一波"}]),
        _zh_entry("chong", [{"family": "种", "given": "师道"}]),
        _zh_entry("wang", [{"family": "王", "given": "一"}]),
        _zh_entry("wei", [{"family": "隗", "given": "嚣"}]),
        _zh_entry("zhang", [{"family": "张", "given": "一"}]),
    ]
    bib = _render_bib("shxyj.csl", entries, [e["id"] for e in entries])
    assert [line[0] for line in bib] == ["白", "鲍", "薄", "种", "王", "隗", "张"], bib


def test_bibtex_explicit_comma_name_becomes_structured_and_org_stays_literal() -> None:
    entries = parse_bibtex(
        "@misc{k, author={单, 雄信 and {World Bank}}, year={2024}}"
    )
    assert entries[0]["author"] == [
        {"family": "单", "given": "雄信"},
        {"literal": "World Bank"},
    ]


def test_bibtex_free_text_han_is_not_guessed_by_length() -> None:
    entry = parse_bibtex("@misc{k, author={乐山 and 解放军 and 华为}, year={2024}}")[0]
    assert entry["author"] == [
        {"literal": "乐山"},
        {"literal": "解放军"},
        {"literal": "华为"},
    ]
    for person, prefix in zip(entry["author"], ("le4", "jie3", "hua2")):
        key = pinyin_name(Name(**person))
        assert key is not None and key.startswith(prefix), (person, key, prefix)


def test_shxyj_mixed_zh_and_en_and_coauthors() -> None:
    entries = [
        _zh_entry("en_z", [{"family": "Zhang", "given": "Wei"}], title="English Z"),
        _zh_entry("en_a", [{"family": "Adams", "given": "Bob"}], title="English A"),
        _zh_entry("zh_co", [{"family": "王", "given": "一"}, {"family": "李", "given": "二"}]),
        _zh_entry("zh_single", [{"family": "王", "given": "一"}]),
        _zh_entry("zh_shan", [{"family": "单", "given": "雄信"}]),
        _zh_entry("zh_zeng", [{"family": "曾", "given": "国藩"}]),
    ]
    entries[0]["language"] = "en"
    entries[1]["language"] = "en"

    bib = _render_bib("shxyj.csl", entries, [e["id"] for e in entries])
    assert len(bib) == 6
    # Chinese entries first (single before co-author, polyphonic shan4/wang2/zeng1).
    assert bib[0].startswith("单雄信")
    assert bib[1].startswith("王一")
    assert "李二" not in bib[1]
    assert bib[2].startswith("王一") and "李二" in bib[2]
    assert bib[3].startswith("曾国藩")
    # English entries follow in A-Z order.
    assert bib[4].startswith("Adams")
    assert bib[5].startswith("Zhang")


def test_numeric_style_keeps_citation_order() -> None:
    entries = [
        _zh_entry("wang", [{"literal": "王一"}]),
        _zh_entry("chen", [{"literal": "陈一"}]),
    ]
    bib = _render_bib("chinese-gb7714-2015-numeric.csl", entries, ["wang", "chen"])
    assert "王一" in bib[0]
    assert "陈一" in bib[1]


def test_same_author_multi_year_order() -> None:
    entries = [
        _zh_entry("y2024", [{"family": "陈", "given": "一"}], year=2024, title="晚论文"),
        _zh_entry("y2020", [{"family": "陈", "given": "一"}], year=2020, title="早论文"),
    ]
    for style in ("chinese-gb7714-2015-author-date.csl", "shxyj.csl"):
        bib = _render_bib(style, entries, ["y2024", "y2020"])
        assert "2020" in bib[0] and "2024" in bib[1], (style, bib)


def test_shxyj_cite_group_delimiter_fullwidth_comma() -> None:
    entries = [
        _zh_entry("y2024", [{"family": "王", "given": "一"}], year=2024, title="论文A"),
        _zh_entry("y2025", [{"family": "王", "given": "一"}], year=2025, title="论文B"),
    ]
    csl_path = Path("src/md_to_word/resources/csl/shxyj.csl")
    engine = CitationEngine(json.dumps(entries, ensure_ascii=False), csl_path)
    engine.reserve(["y2024", "y2025"])
    rendered = "".join(text for text, _fmt in engine.cite([("y2024",), ("y2025",)]))
    assert rendered == "（王一，2024，2025）", rendered


def test_polyphonic_literal_warning_structured(tmp_path: Path) -> None:
    """Unsplit literal authors starting with polyphonic surnames emit a warning."""
    from md_to_word.csl.pinyin_sort import polyphonic_literal_surname
    from md_to_word.validator.check import validate_manuscript

    assert polyphonic_literal_surname("单雄信") == "单"
    assert polyphonic_literal_surname("曾国藩") == "曾"
    assert polyphonic_literal_surname("诸葛亮") == "诸葛"
    assert polyphonic_literal_surname("王一") is None

    bib = tmp_path / "refs.bib"
    bib.write_text(
        """@article{shan,
  author = {单雄信},
  title = {测试A},
  journal = {历史研究},
  year = {2021},
  langid = {chinese}
}
@article{zeng_ok,
  author = {曾, 国藩},
  title = {测试B},
  journal = {近代史研究},
  year = {2020},
  langid = {chinese}
}
@article{wang,
  author = {王一},
  title = {测试C},
  journal = {社会学研究},
  year = {2024},
  langid = {chinese}
}
@article{unused_qiu,
  author = {仇英},
  title = {未被引用},
  journal = {美术研究},
  year = {2022},
  langid = {chinese}
}
""",
        encoding="utf-8",
    )
    md = tmp_path / "paper.md"
    md.write_text(
        """---
bibliography: refs.bib
csl: shxyj.csl
---

# 测试

引用[@shan; @zeng_ok; @wang]。

%% 参考文献标题 参考文献
""",
        encoding="utf-8",
    )
    report = validate_manuscript(md)
    assert report.valid
    poly_warnings = [d for d in report.diagnostics if d.code == "gate.bib.literal_polyphonic"]
    assert len(poly_warnings) == 1
    assert "shan" in poly_warnings[0].message
    assert "单雄信" in poly_warnings[0].message

    # Numeric style does not sort by pinyin, so it stays silent.
    md_num = tmp_path / "paper_num.md"
    md_num.write_text(
        md.read_text(encoding="utf-8").replace("shxyj.csl", "chinese-gb7714-2015-numeric.csl"),
        encoding="utf-8",
    )
    report_num = validate_manuscript(md_num)
    assert not any(d.code == "gate.bib.literal_polyphonic" for d in report_num.diagnostics)


def test_polyphonic_literal_warning_matches_item_language_inference(
    tmp_path: Path,
) -> None:
    """An English title without `language` makes the engine skip pinyin too."""
    from md_to_word.validator.check import validate_manuscript

    bib = tmp_path / "refs.bib"
    bib.write_text(
        """@article{english_title,
  author = {单雄信},
  title = {English Title},
  journal = {J},
  year = {2020}
}
@article{explicit_en,
  author = {单雄信},
  title = {中文题名},
  journal = {J},
  year = {2020},
  langid = {english}
}
@article{zh_title,
  author = {单雄信},
  title = {中文题名},
  journal = {J},
  year = {2020}
}
""",
        encoding="utf-8",
    )
    md = tmp_path / "paper.md"
    md.write_text(
        """---
bibliography: refs.bib
csl: shxyj.csl
---

# 测试

[@english_title; @explicit_en; @zh_title]

%% 参考文献标题 参考文献
""",
        encoding="utf-8",
    )
    report = validate_manuscript(md)
    warnings = [
        d for d in report.diagnostics if d.code == "gate.bib.literal_polyphonic"
    ]
    assert len(warnings) == 1
    assert "zh_title" in warnings[0].message


def test_polyphonic_literal_warning_covers_csl_json_and_institutions(
    tmp_path: Path,
) -> None:
    """CSL-JSON literal is warned too; institutions are advisory and non-blocking."""
    from md_to_word.validator.check import validate_manuscript

    entries = [
        {
            "id": "person", "type": "article-journal",
            "author": [{"literal": "单雄信"}], "title": "中文题名",
            "issued": {"date-parts": [[2020]]},
        },
        {
            "id": "institution", "type": "article-journal",
            "author": [{"literal": "解放军"}], "title": "中文题名",
            "language": "zh-CN", "issued": {"date-parts": [[2020]]},
        },
        {
            "id": "structured", "type": "article-journal",
            "author": [{"family": "单", "given": "雄信"}], "title": "中文题名",
            "language": "zh-CN", "issued": {"date-parts": [[2020]]},
        },
    ]
    bib = tmp_path / "refs.json"
    bib.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
    md = tmp_path / "paper.md"
    md.write_text(
        """---
bibliography: refs.json
csl: shxyj.csl
---

# 测试

[@person; @institution; @structured]

%% 参考文献标题 参考文献
""",
        encoding="utf-8",
    )
    report = validate_manuscript(md)
    assert report.valid
    warnings = [
        d for d in report.diagnostics if d.code == "gate.bib.literal_polyphonic"
    ]
    assert len(warnings) == 2
    assert any("person" in d.message for d in warnings)
    institution = next(d for d in warnings if "institution" in d.message)
    assert "机构" in institution.message

    md_apa = tmp_path / "paper_apa.md"
    md_apa.write_text(
        md.read_text(encoding="utf-8").replace("shxyj.csl", "apa.csl"),
        encoding="utf-8",
    )
    assert not any(
        d.code == "gate.bib.literal_polyphonic"
        for d in validate_manuscript(md_apa).diagnostics
    )


def test_shxyj_style_file_exists_in_resources() -> None:
    path = Path("src/md_to_word/resources/csl/shxyj.csl")
    assert path.is_file()
