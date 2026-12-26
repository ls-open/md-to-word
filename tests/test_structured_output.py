"""数字制引文的区间折叠：按本次渲染事实组装，不在最终文本上猜数字。"""

from __future__ import annotations

import re
from pathlib import Path

from md_to_word.transform import citations
from md_to_word.transform.citations import CitationEngine


BIB = """
@article{a, author={Alpha, Ann}, title={An Article}, journal={J}, year={2011}}
@article{b, author={Beta, Bob}, title={Article B}, journal={J}, year={2012}}
@article{c, author={Gamma, Gus}, title={Article C}, journal={J}, year={2013}}
@article{d, author={Delta, Dee}, title={Article D}, journal={J}, year={2014}}
@article{e, author={Epsilon, Eve}, title={Article E}, journal={J}, year={2015}}
"""
KEYS = ("a", "b", "c", "d", "e")


def _style(
    tmp_path: Path,
    name: str,
    *,
    delimiter: str = ", ",
    prefix: str = "[",
    suffix: str = "]",
    number_attrs: str = "",
    layout_attrs: str = "",
    sort: str | None = None,
) -> Path:
    sort_xml = sort or '<sort><key variable="citation-number"/></sort>'
    attrs = f'prefix="{prefix}" suffix="{suffix}" delimiter="{delimiter}"'
    if layout_attrs:
        attrs += " " + layout_attrs
    xml = f"""<style xmlns="http://purl.org/net/xbiblio/csl" class="in-text"
       version="1.0" default-locale="en-US">
  <info><title>{name}</title><id>http://example.com/{name}</id>
    <updated>2024-01-01T00:00:00+00:00</updated></info>
  <citation collapse="citation-number">{sort_xml}
    <layout {attrs}>
      <text variable="citation-number" {number_attrs}/>
    </layout>
  </citation>
  <bibliography><layout suffix="."><group delimiter=". ">
    <names variable="author"><name name-as-sort-order="all"/></names>
    <text variable="title" quotes="true"/>
  </group></layout></bibliography>
</style>"""
    path = tmp_path / f"{name}.csl"
    path.write_text(xml, encoding="utf-8")
    return path


def _engine(style: Path) -> CitationEngine:
    engine = CitationEngine(BIB, style, lang="en")
    # Fix citation-number assignment in bibliography registration order before
    # rendering the combined groups under test.
    for key in KEYS:
        engine.cite([(key, "")])
    return engine


def _text(engine: CitationEngine, *pairs: tuple) -> str:
    return "".join(part for part, _fmt in engine.cite(list(pairs)))


def test_numeric_ranges_use_known_numbers_and_style_delimiter(tmp_path: Path) -> None:
    """区间来自 citation-number，组间分隔符来自 layout，而不是从文本里找逗号。"""
    style = _style(tmp_path, "slash", prefix="", suffix="", delimiter=" / ")
    engine = _engine(style)
    assert _text(engine, ("a", ""), ("b", ""), ("c", "")) == "1–3"
    assert _text(
        engine, ("a", ""), ("b", ""), ("c", ""), ("e", "")
    ) == "1–3 / 5"
    assert _text(engine, ("a", ""), ("b", "")) == "1 / 2"


def test_structured_numeric_path_does_not_call_text_collapse(
    tmp_path: Path, monkeypatch,
) -> None:
    """标准数字制在正常路径根本不进入旧的最终字符串正则。"""
    style = _style(tmp_path, "structured", delimiter=", ")
    engine = CitationEngine(BIB, style, lang="en")

    def fail(*_args, **_kwargs):
        raise AssertionError("numeric text-regex fallback should not run")

    monkeypatch.setattr(citations, "_collapse_numeric_segments", fail)
    assert _text(engine, ("a", ""), ("b", ""), ("c", "")) == "[1–3]"


def test_every_bundled_collapsing_style_uses_the_structured_path(
    monkeypatch,
) -> None:
    """All shipped numeric styles move off the final-text regex, not only a toy style."""
    styles = sorted(
        (Path(__file__).resolve().parents[1] / "src/md_to_word/resources/csl")
        .glob("*.csl")
    )
    checked = 0

    def fail(*_args, **_kwargs):
        raise AssertionError("bundled numeric style fell back to final-text regex")

    monkeypatch.setattr(citations, "_collapse_numeric_segments", fail)
    for style in styles:
        engine = CitationEngine(BIB, style, lang="en")
        if not engine._numeric:
            continue
        checked += 1
        engine.reserve(KEYS)
        singles = {key: _text(engine, (key, "")) for key in KEYS}
        numbers = {
            key: int(re.search(r"\d+", text).group())
            for key, text in singles.items()
        }
        # Layout sorts numeric cites by bibliography key order. Align that
        # order with the style's assigned citation numbers so the same four
        # semantic probes apply to every bibliography sort.
        engine._bibliography.keys = sorted(KEYS, key=numbers.get)
        ordered = sorted(KEYS, key=numbers.get)

        range_text = _text(engine, *((key, "") for key in ordered[:3]))
        duplicate_text = _text(
            engine, (ordered[0], ""), (ordered[0], ""), (ordered[1], ""))
        sparse_text = _text(
            engine, (ordered[0], ""), (ordered[2], ""), (ordered[4], ""))
        reversed_text = _text(
            engine, *((key, "") for key in reversed(ordered[:3])))

        assert "–" in range_text
        assert "–" not in duplicate_text
        assert "–" not in sparse_text
        assert reversed_text == range_text

    assert checked == 18


def test_structured_numeric_renders_the_complete_citation_only_once(
    tmp_path: Path, monkeypatch,
) -> None:
    """Per-item facts come from the same layout pass; no N+1 probe renders."""
    style = _style(tmp_path, "single-pass")
    engine = _engine(style)
    original = citations.CitationStylesBibliography.cite
    calls: list[tuple[str, ...]] = []

    def counted(bibliography, citation, callback):
        calls.append(tuple(item.key for item in citation.cites))
        return original(bibliography, citation, callback)

    monkeypatch.setattr(citations.CitationStylesBibliography, "cite", counted)
    assert _text(engine, ("b", ""), ("c", ""), ("d", "")) == "[2–4]"
    assert calls == [("b", "c", "d")]


def test_layout_superscript_covers_brackets_and_range(tmp_path: Path) -> None:
    style = _style(
        tmp_path,
        "superscript",
        delimiter=", ",
        layout_attrs='vertical-align="sup"',
    )
    engine = _engine(style)
    segments = engine.cite([("a", ""), ("b", ""), ("c", "")])
    assert "".join(part for part, _fmt in segments) == "[1–3]"
    assert all(fmt == {"superscript": True} for part, fmt in segments if part.strip())


def test_layout_and_citation_number_formatting_stay_separate(tmp_path: Path) -> None:
    """layout 的上标作用于区间符，citation-number 的斜体只作用于数字。"""
    style = _style(
        tmp_path,
        "mixed-format",
        prefix="",
        suffix="",
        delimiter=", ",
        number_attrs='font-style="italic"',
        layout_attrs='vertical-align="sup"',
    )
    engine = _engine(style)
    segments = engine.cite([("a", ""), ("b", ""), ("c", "")])
    assert segments == [
        ("1", {"italic": True, "superscript": True}),
        ("–", {"superscript": True}),
        ("3", {"italic": True, "superscript": True}),
    ]
    assert all(
        set(fmt) <= {"italic", "bold", "superscript", "subscript"}
        for _text_part, fmt in segments
    )


def test_citation_number_affixes_wrap_range_endpoints(tmp_path: Path) -> None:
    """编号自身带括号时折成 `[1]–[3]`；间隔仍用样式分隔符逐条列出。"""
    style = _style(
        tmp_path,
        "number-affix",
        prefix="",
        suffix="",
        number_attrs='prefix="[" suffix="]"',
    )
    engine = _engine(style)
    assert _text(engine, ("a", ""), ("b", ""), ("c", "")) == "[1]–[3]"
    assert _text(
        engine, ("a", ""), ("b", ""), ("d", "")
    ) == "[1], [2], [4]"


def test_duplicate_numbers_do_not_form_a_range(tmp_path: Path) -> None:
    style = _style(tmp_path, "duplicates")
    engine = _engine(style)
    assert _text(
        engine, ("a", ""), ("a", ""), ("b", ""), ("c", "")
    ) == "[1, 1, 2, 3]"


def test_descending_citation_sort_is_not_reordered_into_a_range(tmp_path: Path) -> None:
    style = _style(
        tmp_path,
        "descending",
        sort='<sort><key variable="issued" sort="descending"/></sort>',
    )
    engine = _engine(style)
    assert _text(engine, ("a", ""), ("b", ""), ("c", "")) == "[3, 2, 1]"


def test_locators_and_prefixes_keep_numeric_items_unfolded(tmp_path: Path) -> None:
    """位置符或作者前缀存在时，即使编号连续也不能把整组当编号区间。"""
    style = _style(tmp_path, "extras", delimiter=", ")
    engine = _engine(style)
    assert _text(
        engine, ("a", "3"), ("b", "4"), ("c", "")
    ) == "[1, 2, 3]"
    assert _text(
        engine, ("a", "", "see"), ("b", ""), ("c", "")
    ) == "[see 1, 2, 3]"


def test_numeric_narrative_keeps_structured_output(tmp_path: Path) -> None:
    style = _style(
        tmp_path,
        "narrative",
        prefix="",
        suffix="",
        delimiter=", ",
        layout_attrs='vertical-align="sup"',
    )
    engine = _engine(style)
    segments = engine.cite([("a", "")], narrative=True)
    assert segments == [("1", {"superscript": True})]


def test_punctuation_in_quote_remains_a_final_text_pass(tmp_path: Path) -> None:
    """引号后标点仍由样式 locale 的最终整理处理：嵌套分隔符角色尚未进入 run。"""
    style = _style(tmp_path, "quotes")
    engine = _engine(style)
    entry = dict(engine.bibliography_entries())["a"]
    assert "".join(part for part, _fmt in entry) == "Alpha, Ann. “An Article.”"


def test_mixed_run_fallback_rejects_duplicate_numbers() -> None:
    """兼容用的旧 helper 也不能在带格式 run 的重复编号里局部并区间。"""
    from md_to_word.csl.output import _collapse_numeric_segments

    italic = {"italic": True}
    segments = [
        ("1", italic), (", ", {}), ("2", italic), (", ", {}),
        ("2", italic), (", ", {}), ("3", italic), (", ", {}),
        ("4", italic),
    ]
    assert _collapse_numeric_segments(segments, bare=True) == segments
