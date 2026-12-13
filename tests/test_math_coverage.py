"""常见 LaTeX 写法逐条过一遍：要么变成 OMML，要么一句话报错。

这些用例的来源是两次真实缺陷：`\\begin{aligned}` 因 `&` 漏成裸实体而抛 lxml 的 traceback，
`\\frac{a}{b` 因花括号不配对而静默渲染成 `ab`。两次都不是新写法不支持，而是**没人按构造
逐条试过**。

判据只有两条，都不看像素：
1. 能渲染的，产物里必须真有对应的 OMML 元素（不是被当成纯文本印出去）；
2. 不能渲染的，必须是 `UnsupportedMath`（一句话），不许是转换器自己的异常。
"""

from __future__ import annotations

import pytest
from lxml import etree

from md_to_word.transform.mathml2omml import latex_to_omml

# (名称, LaTeX, 产物里必须出现的 OMML 元素)
RENDERABLE = [
    ("fraction", r"\frac{a}{b}", "f"),
    ("superscript", r"x^{2}", "sSup"),
    ("subscript", r"x_{i}", "sSub"),
    ("sum", r"\sum_{i=1}^{n} x_i", "nary"),
    ("integral", r"\int_0^1 f(x)\,dx", "nary"),
    ("square root", r"\sqrt{x}", "rad"),
    ("greek", r"\alpha + \beta", "t"),
    ("accent", r"\hat{x} + \vec{v}", "acc"),
    ("matrix", r"\begin{matrix} a & b \\ c & d \end{matrix}", "m"),
    ("cases", r"\begin{cases} 1 & x>0 \\ 0 & x \le 0 \end{cases}", "m"),
    # 对齐环境落成 2 列右/左对齐矩阵：实测 Word 对 eqArr 里的 m:aln 不做跨行对齐，
    # 2 列 m:m 配合 m:mcs（right / left）与 m:cGp=0 才能在 Word 里精确对齐 `&`
    ("split", r"\begin{split} y &= ax + b \\ z &= c \end{split}", "m"),
    ("aligned", r"\begin{aligned} y &= ax + b \\ z &= c \end{aligned}", "m"),
    ("text", r"\text{其中 } x>0", "t"),
]


def _local_names(latex: str) -> list[str]:
    return [
        etree.QName(node).localname
        for top in latex_to_omml(latex)
        for node in top.iter()
    ]


@pytest.mark.parametrize(("name", "latex", "element"), RENDERABLE)
def test_common_constructs_render_to_omml(name: str, latex: str, element: str) -> None:
    assert element in _local_names(latex), f"{name} 没有落成 {element}"


def test_unknown_mathml_still_fails_loudly() -> None:
    """不认识的 MathML 元素必须是一句话，而不是转换器自己的异常。"""
    from md_to_word.transform.mathml2omml import UnsupportedMath, mathml_to_omml

    unsupported = (
        '<math xmlns="http://www.w3.org/1998/Math/MathML">'
        "<menclose><mi>x</mi></menclose></math>"
    )
    with pytest.raises(UnsupportedMath, match="menclose"):
        mathml_to_omml(unsupported)

    malformed = '<math xmlns="http://www.w3.org/1998/Math/MathML"><mi>&</mi></math>'
    with pytest.raises(UnsupportedMath, match="公式转换失败|xmlParse"):
        mathml_to_omml(malformed)


def test_function_names_are_upright_not_italic() -> None:
    r"""`\exp` / `\sin` 与 `\det` 一样是直立函数名，不能一半斜体一半直立。"""
    m_ns = "http://schemas.openxmlformats.org/officeDocument/2006/math"
    for latex in (r"\exp x", r"\sin x", r"\log x"):
        top = latex_to_omml(latex)[0]
        marks = [n.get(f"{{{m_ns}}}val") for n in top.iter(f"{{{m_ns}}}sty")]
        assert marks and all(value == "p" for value in marks), (latex, marks)


M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"


def _first(latex: str, tag: str):
    return next(iter(latex_to_omml(latex)[0].iter(M + tag)), None)


def test_nary_operand_is_the_whole_term_not_one_atom() -> None:
    r"""`\sum_i a_i b_i` 求和的是乘积；`\int f(x)\,dx` 的被积式也不止 `f`。"""
    cases = [
        (r"\int_0^1 f(x)\,dx", ("f(x)", "dx")),
        (r"\sum_i a_i b_i + c", ("aibi",)),
        (r"\sum_{i=1}^n (x_i-\bar{x})(y_i-\bar{y})", ("xi", "yi")),
    ]
    for latex, needles in cases:
        nary = _first(latex, "nary")
        assert nary is not None, latex
        operand = "".join(nary.find(M + "e").itertext())
        for needle in needles:
            assert needle in operand, (latex, operand)


def test_nary_stops_at_an_additive_operator() -> None:
    nary = _first(r"\sum_i a_i + b", "nary")
    operand = "".join(nary.find(M + "e").itertext())
    assert operand == "ai", operand


def test_limit_functions_put_their_subscript_below() -> None:
    for latex in (r"\lim_{x\to0} f(x)", r"\max_i x_i", r"\min_{i} x_i"):
        top = latex_to_omml(latex)[0]
        assert any(etree.QName(node).localname == "limLow" for node in top.iter()), latex
        assert not any(etree.QName(node).localname == "sSub" for node in top.iter()), latex


def test_function_names_get_a_thin_space_but_calls_do_not() -> None:
    def texts(latex: str) -> list[str]:
        return [node.text or "" for top in latex_to_omml(latex) for node in top.iter(M + "t")]

    assert any(" " in text for text in texts(r"\sin x")), texts(r"\sin x")
    assert any(" " in text for text in texts(r"\sin^2 x")), texts(r"\sin^2 x")
    assert not any(" " in text for text in texts(r"\sin(x)")), texts(r"\sin(x)")


def test_cases_keep_explicit_left_alignment() -> None:
    matrix = latex_to_omml(r"\begin{cases} 1 & x>0 \\ 10000 & y<0 \end{cases}")[0]
    jcs = [node.get(M + "val") for node in matrix.iter(M + "mcJc")]
    assert jcs == ["left", "left"], jcs


def test_multi_column_alignment_does_not_zero_every_gap() -> None:
    matrix = latex_to_omml(r"\begin{aligned} a &= b & c &= d \end{aligned}")[0]
    jcs = [node.get(M + "val") for node in matrix.iter(M + "mcJc")]
    assert jcs == ["right", "left", "right", "left"], jcs
    assert next(iter(matrix.iter(M + "cGp")), None) is None, "多列对齐不能把所有列距压成 0"


def test_aligned_relation_keeps_space_before_it() -> None:
    """`cGp=0` 对齐 `&` 后，关系符前仍要有间距；否则 Word 排成 `y=`。"""
    matrix = latex_to_omml(r"\begin{aligned} y &= ax+b \\ z &= c+d \end{aligned}")[0]
    for mr in matrix.iter(M + "mr"):
        cells = mr.findall(M + "e")
        assert len(cells) == 2
        first = cells[1][0]
        assert etree.QName(first).localname == "r"
        prefix = first.find(M + "t").text or ""
        assert prefix.startswith("​") and " " in prefix, prefix
        assert (cells[1][1].find(M + "t").text or "") == "="
