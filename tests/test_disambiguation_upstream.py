"""citeproc-py 0.13 的消歧边界：先在我们的引擎上复现，再只修失败项。

这些用例不是照搬上游实现，而是把上游 0.13 新增的行为翻译成我们自己的
`CitationEngine` 断言。上游的消歧模块和我们 `transform/` 的实现是两套代码，
只有这里真的失败的行为才值得移植。
"""

from __future__ import annotations

import json
from pathlib import Path

from md_to_word.transform.citations import CitationEngine

HEADER = """<style xmlns="http://purl.org/net/xbiblio/csl" class="in-text" version="1.0">
  <info><title>t</title><id>t</id><updated>2026-01-01T00:00:00+00:00</updated></info>
"""


def _engine(tmp_path: Path, body: str, items: list[dict], keys: list[str]) -> CitationEngine:
    style = tmp_path / "s.csl"
    style.write_text(HEADER + body + "\n</style>", encoding="utf-8")
    engine = CitationEngine(json.dumps(items), style, lang="en")
    engine.reserve(keys)
    return engine


def _text(engine: CitationEngine, keys: list[str]) -> str:
    return "".join(segment[0] for segment in engine.cite([(key, "") for key in keys]))


def test_by_cite_givenname_expands_second_author(tmp_path: Path) -> None:
    """首位作者同名时，by-cite 规则要把第二位作者展开到能区分。"""
    items = [
        {"id": "a", "type": "book",
         "author": [{"given": "Alan", "family": "Smith"},
                    {"given": "John", "family": "Jones"}]},
        {"id": "b", "type": "book",
         "author": [{"given": "Alan", "family": "Smith"},
                    {"given": "Jane", "family": "Jones"}]},
    ]
    engine = _engine(
        tmp_path,
        """  <citation disambiguate-add-givenname="true"
                givenname-disambiguation-rule="by-cite">
    <layout delimiter="; ">
      <names variable="author"><name initialize-with="."/></names>
    </layout>
  </citation>""",
        items, ["a", "b"],
    )
    assert _text(engine, ["a"]) == "A. Smith, John Jones"
    assert _text(engine, ["b"]) == "A. Smith, Jane Jones"


def test_year_suffix_follows_the_year_part(tmp_path: Path) -> None:
    """隐式年份后缀要贴在 year 后面，不能跑到 month 后面。"""
    items = [
        {"id": "a", "type": "book", "author": [{"family": "Smith"}],
         "issued": {"date-parts": [[1980, 5]]}},
        {"id": "b", "type": "book", "author": [{"family": "Smith"}],
         "issued": {"date-parts": [[1980, 5]]}},
    ]
    engine = _engine(
        tmp_path,
        """  <citation disambiguate-add-year-suffix="true">
    <layout delimiter="; ">
      <names variable="author"><name form="short"/></names>
      <date variable="issued" prefix=" ">
        <date-part name="year"/>
        <date-part name="month" prefix=" " form="short"/>
      </date>
    </layout>
  </citation>""",
        items, ["a", "b"],
    )
    assert _text(engine, ["a", "b"]) == "Smith 1980a May; Smith 1980b May"


def test_bibliography_only_year_suffix_keeps_citation_suffix(tmp_path: Path) -> None:
    """文献表显式写 year-suffix，不该关掉文内引用的隐式后缀。"""
    items = [
        {"id": "a", "type": "book", "author": [{"family": "Smith"}],
         "issued": {"date-parts": [[1980]]}},
        {"id": "b", "type": "book", "author": [{"family": "Smith"}],
         "issued": {"date-parts": [[1980]]}},
    ]
    engine = _engine(
        tmp_path,
        """  <citation disambiguate-add-year-suffix="true">
    <layout delimiter="; ">
      <names variable="author"><name form="short"/></names>
      <date variable="issued" prefix=" ">
        <date-part name="year"/>
      </date>
    </layout>
  </citation>
  <bibliography>
    <layout>
      <names variable="author"><name form="short"/></names>
      <date variable="issued" prefix=" ">
        <date-part name="year"/>
      </date>
      <text variable="year-suffix"/>
    </layout>
  </bibliography>""",
        items, ["a", "b"],
    )
    assert _text(engine, ["a", "b"]) == "Smith 1980a; Smith 1980b"


def test_disambiguate_condition_inside_a_macro(tmp_path: Path) -> None:
    """`<if disambiguate="true">` 藏在宏里也要生效。"""
    items = [
        {"id": "a", "type": "book", "author": [{"family": "Smith"}],
         "title": "Book A", "issued": {"date-parts": [[1980]]}},
        {"id": "b", "type": "book", "author": [{"family": "Smith"}],
         "title": "Book B", "issued": {"date-parts": [[1980]]}},
    ]
    engine = _engine(
        tmp_path,
        """  <macro name="author-year">
    <group delimiter=" ">
      <names variable="author"><name form="short"/></names>
      <choose><if disambiguate="true"><text variable="title"/></if></choose>
      <date variable="issued"><date-part name="year"/></date>
    </group>
  </macro>
  <citation>
    <layout delimiter="; "><text macro="author-year"/></layout>
  </citation>""",
        items, ["a", "b"],
    )
    assert _text(engine, ["a", "b"]) == "Smith Book A 1980; Smith Book B 1980"


def test_add_names_expands_only_the_clashing_nameset(tmp_path: Path) -> None:
    """作者撞车时只展开作者；相同的编者列表应保持截断。"""
    items = [
        {"id": "a", "type": "book",
         "author": [{"family": "Smith"}, {"family": "Jones"}],
         "editor": [{"family": "Adams"}, {"family": "Baker"}, {"family": "Clark"}]},
        {"id": "b", "type": "book",
         "author": [{"family": "Smith"}, {"family": "Brown"}],
         "editor": [{"family": "Adams"}, {"family": "Baker"}, {"family": "Clark"}]},
    ]
    engine = _engine(
        tmp_path,
        """  <citation disambiguate-add-names="true">
    <layout delimiter="; ">
      <names variable="author">
        <name form="short" et-al-min="2" et-al-use-first="1"/>
      </names>
      <names variable="editor" prefix=" (" suffix=")">
        <name form="short" et-al-min="2" et-al-use-first="1"/>
      </names>
    </layout>
  </citation>""",
        items, ["a", "b"],
    )
    assert _text(engine, ["a"]) == "Smith, Jones (Adams et al.)"
    assert _text(engine, ["b"]) == "Smith, Brown (Adams et al.)"
