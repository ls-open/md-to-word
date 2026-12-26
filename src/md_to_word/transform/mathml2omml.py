"""md_to_word.transform.mathml2omml — LaTeX → MathML → OMML。

为什么中间过一道 MathML：LaTeX 解析是公共难题，MathML 是 W3C 标准，两者的解析器都有
成熟实现；而 **MathML → OMML 没有标准**，各家写法互不相同——这一段必须自己写，也正是
"标准化部分可以借、非标准化部分必须自研"的判据所在。

当前覆盖学术写作里常见的结构：上下标、分式、根式、求和/积分、括号、矩阵与多行公式。
遇到没覆盖的 MathML 元素抛 `UnsupportedMath`，不做静默降级（公式错了比排版错更难发现）。
"""

from __future__ import annotations

import re
from collections import Counter

from lxml import etree

from md_to_word.utils.xml import parse_xml

from md_to_word.i18n import t
from md_to_word.utils.xml import local_name as _local

M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"

# latex2mathml 把 sin/cos/exp 这类函数名落成 `<mi>`，而 OMML 的 `<mi>` 默认斜体。
# 这些名字是排版里的“直立词”，不转正就会出现 `exp` 斜体、`\det` 直立两套。
_UPRIGHT_FUNCTIONS = frozenset({
    "sin", "cos", "tan", "cot", "sec", "csc",
    "sinh", "cosh", "tanh", "coth", "arcsin", "arccos", "arctan",
    "exp", "log", "ln", "lg", "lim", "limsup", "liminf",
    "max", "min", "sup", "inf", "arg", "deg", "dim", "hom", "ker", "gcd", "Pr",
})

# 这些名字下面的下标是**极限位置**（正下方），不是普通右下标。
_LIMIT_FUNCTIONS = frozenset({
    "lim", "limsup", "liminf", "max", "min", "sup", "inf", "argmax", "argmin",
})

# 函数名后面要留一个细空格：`\sin x` 不能排成 `sinx`。`det` 在 MathML 里是 mo，
# 不在 _UPRIGHT_FUNCTIONS 里，也一并算进来。
_FUNCTION_NAMES = _UPRIGHT_FUNCTIONS | frozenset({
    "det", "tr", "rank", "diag", "sgn", "erf", "Var", "Cov",
})

# `&` 对齐后，关系符会成为格子里的第一个字符。OMML 不会在 m:e 的开头补
# 运算符间距，`y &= ax` 会排成 `y=`；这些符号前要自己补一个细空格。
_RELATION_OPERATORS = frozenset(
    "=<>≤≥≠≈≡∼≃≅∈∉∋⊂⊃⊆⊇≪≫≺≻→⇒⇔↔±∓"
)


def _starts_with_relation(cell) -> bool:
    """格子第一个**有字**的原子是不是关系符。

    `split` 的 `&` 会先落成一个空的 `<mi/>` 占位，不能只看 `cell[0]`。
    """
    for atom in cell:
        if _local(atom) in _TEXT_ATOMS and not (atom.text or "").strip():
            continue
        if _local(atom) != "mo":
            return False
        return (atom.text or "").strip() in _RELATION_OPERATORS
    return False


class UnsupportedMath(NotImplementedError):
    """MathML 里出现了尚未覆盖的结构。"""


def _m(tag: str) -> str:
    return f"{{{M_NS}}}{tag}"


def _el(tag: str, *children, **attrs):
    node = etree.Element(_m(tag))
    for key, value in attrs.items():
        node.set(_m(key), value)
    for child in children:
        if child is not None:
            node.append(child)
    return node


def _run(text: str, upright: bool = False):
    """一个数学 run。变量默认斜体（OMML 不写 sty 即斜体），数字与运算符要直立。"""
    run = _el("r")
    if upright:
        rpr = etree.SubElement(run, _m("rPr"))
        etree.SubElement(rpr, _m("sty")).set(_m("val"), "p")
    t = etree.SubElement(run, _m("t"))
    t.text = text
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    return run


def _space_text(width: str) -> str:
    r"""`<mspace width>` → 宽度相当的空格字符。

    OOXML 没有间距元素，`\,` `\;` `\quad` 只能落成一个字符：细空格（1/6 em）、
    四分之一全角（1/4 em）、全身空格（1 em），够不到更多档。负间距（`\!`）没有对应
    字符，返回空串——它只是让排版更紧，不是丢字。`em`/`ex`/`pt`/`px`/`mu` 与百分比
    按近似换算；宽度为 0 或无法识别的单位返回空串。
    """
    if width.startswith("negative"):
        return ""
    match = re.fullmatch(r"\s*([0-9]*\.?[0-9]+)\s*(em|ex|pt|px|mu|%)?\s*", width)
    if not match:
        return ""
    unit = match.group(2) or "em"
    em = float(match.group(1)) * {
        "em": 1.0, "ex": 0.5, "pt": 0.1, "px": 0.0625,
        "mu": 1.0 / 18.0, "%": 0.01,
    }[unit]
    if em <= 0:
        return ""
    if em < 0.2:
        return "\u2009"          # 细空格：`\,`
    if em < 0.4:
        return "\u2005"          # 四分之一全角：`\:` `\;`
    return "\u2001" * max(1, round(em))   # 全身空格：`\quad` `\qquad`


_TEXT_ATOMS = {"mi", "mn", "mo", "mtext"}


def _source_facts(root) -> tuple:
    """MathML 里的守恒量：字母数字的多重集，与「声明了间距」的处数。"""
    chars = Counter(ch for ch in "".join(root.itertext()) if ch.isalnum())
    spaces = 0
    for element in root.iter():
        name = _local(element)
        text = element.text or ""
        if name in _TEXT_ATOMS and text and not text.strip():
            spaces += 1
        elif name == "mspace" and _space_text(element.get("width") or ""):
            spaces += 1
    return chars, spaces


def _output_facts(nodes: list) -> tuple:
    """OMML 侧的同一个量：`m:t` 里的字母数字，与纯空白的 run。"""
    texts = [t.text or "" for n in nodes for t in n.iter(_m("t"))]
    chars = Counter(ch for text in texts for ch in text if ch.isalnum())
    spaces = sum(1 for text in texts if text and not text.strip())
    return chars, spaces


def _check_conserved(root, nodes: list, lang: str) -> None:
    """转换后对账：字母数字一个不能少，声明的间距一处不能丢。

    逐个元素核对做不了——括号落成 `m:d` 的 `begChr`、求和号落成 `m:nary` 的 `m:chr`、
    重音变成组合字符，元素与输出从来不是一对一。能守恒的只有「字」和「间距」两样，
    也只比这两样：丢一个变量、少一个空格都算，换个写法保存不算。
    """
    want_chars, want_spaces = _source_facts(root)
    got_chars, got_spaces = _output_facts(nodes)
    if want_chars != got_chars:
        missing = "".join(sorted((want_chars - got_chars).elements()))[:8]
        raise UnsupportedMath(t("mathml.lost_chars", lang, chars=missing))
    if want_spaces != got_spaces:
        raise UnsupportedMath(t("mathml.lost_spacing", lang))


class _Converter:
    def __init__(self, lang: str = "zh") -> None:
        self.lang = lang

    def convert(self, element) -> list:
        handler = getattr(self, f"_on_{_local(element)}", None)
        if handler is None:
            raise UnsupportedMath(t("mathml.unknown_element", self.lang, name=_local(element)))
        try:
            return handler(element)
        except UnsupportedMath:
            raise                      # 已经说清是哪个元素了，别再包一层
        except (ValueError, IndexError, KeyError) as exc:
            # 结构不完整（如 `\frac{1}` 只有一个参数）会在各 `_on_*` 里炸成 ValueError；
            # 那是**公式写坏了**，不是本程序的 bug——统一包成 UnsupportedMath，走
            # 「这个结构写不出来」的正常报错路径，而不是甩一个 traceback 给作者。
            raise UnsupportedMath(
                t("mathml.structure_invalid", self.lang, name=_local(element), err=exc)
            ) from exc

    # ── 基础 ────────────────────────────────────────────────────────
    def _on_math(self, element) -> list:
        return self._children(element)

    def _on_mrow(self, element) -> list:
        return self._children(element)

    def _children(self, element) -> list:
        return self._convert_list(list(element))

    @staticmethod
    def _function_text(element) -> str | None:
        r"""这个元素是不是函数名（含带上下标的 `\sin^2` / `\log_2`）。"""
        name = _local(element)
        if name in ("mi", "mo"):
            text = (element.text or "").strip()
            return text if text in _FUNCTION_NAMES else None
        if name in ("msup", "msub", "msubsup"):
            first = list(element)[:1]
            return _Converter._function_text(first[0]) if first else None
        return None

    @staticmethod
    def _needs_function_space(next_kid) -> bool:
        """函数名后面紧跟普通原子才补细空格；紧跟 `(`、`+`、空格时不补。"""
        name = _local(next_kid)
        if name == "mo":
            return False
        if name == "mspace":
            return False
        return name in {
            "mi", "mn", "mtext", "mfrac", "msqrt", "mroot", "mfenced",
            "mtable", "mover", "munder", "munderover",
        }

    @staticmethod
    def _function_space_run():
        # 带一个零宽字符：排版上是细空格，字符对账时不算“凭空多出来的间距”。
        run = _el("r")
        t = etree.SubElement(run, _m("t"))
        t.text = "\u200b\u2009"
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        return run

    def _convert_list(self, kids: list) -> list:
        r"""逐个子元素转换；大型运算符吃掉后面的**整个项**当被运算体。

        OMML 的 `m:nary` 自带 `m:e`（被运算体）。`\sum_i a_i b_i` 在 TeX 里求和的是
        `a_i b_i`，不是单独一个 `a_i`；`\int f(x)\,dx` 的被积式也不止 `f`。只吃紧邻
        一个元素会把 `(x)`、`dx` 留在 nary 外面，Word 于是在 `f` 与 `(` 之间补一段
        运算符间距，排成 `∫ f (x) dx`，并且双击求和号时只选中一个字符。

        项的边界按 TeX 的 atom 类判：加/减、关系符、逗号、分号处断开；乘号、除号、
        相邻隐式乘法留在项内。开括号先配对成整组再作为项的一部分，避免 nary 只吃到
        一个字面 `(`。
        """
        out: list = []
        i = 0
        while i < len(kids):
            if _is_fence(kids[i]):
                paired = self._delimiter(kids, i)
                if paired is not None:
                    nodes, i = paired
                    out.extend(nodes)
                    continue
            nodes = self.convert(kids[i])
            if (self._function_text(kids[i]) is not None
                    and i + 1 < len(kids) and self._needs_function_space(kids[i + 1])):
                nodes = [*nodes, self._function_space_run()]
            nary = nodes[0] if len(nodes) == 1 and _is_nary(nodes[0]) else None
            if nary is not None and len(nary.find(_m("e"))) == 0:
                end = self._term_end(kids, i + 1)
                if end > i + 1:
                    operand = nary.find(_m("e"))
                    for node in self._convert_list(kids[i + 1:end]):
                        operand.append(node)
                    out.extend(nodes)
                    i = end
                    continue
            out.extend(nodes)
            i += 1
        return out

    @staticmethod
    def _term_end(kids: list, start: int) -> int:
        """n-ary 被运算体的结束下标：在加减、关系符、逗号、分号处断开。"""
        breaks = frozenset("=+−-<>≤≥≠≈≡∈∉⊂⊆∪∩→⇒↔±∓,;:：，；")
        j = start
        while j < len(kids):
            kid = kids[j]
            name = _local(kid)
            if name == "mspace":
                if kid.get("linebreak") is not None:
                    break
                j += 1
                continue
            if name == "mtext":
                break
            if name == "mo":
                plain = _Converter._plain_group_end(kids, j)
                if plain is not None:
                    j = plain
                    continue
            if _is_open_fence(kid):
                paired = _Converter._delimiter_for_scan(kids, j)
                if paired is not None:
                    j = paired
                    continue
            if _is_close_fence(kid):
                break
            if name == "mo":
                text = (kid.text or "").strip()
                # 项首的一元正负号属于项；`\sum_i -x_i` 不能把 `-` 留在外面。
                if text in ("+", "−", "-") and j == start:
                    j += 1
                    continue
                if text in breaks:
                    break
            j += 1
        return j

    @staticmethod
    def _delimiter_for_scan(kids: list, start: int) -> int | None:
        """只做配对扫描（不转换），返回开括号组的结束下标；找不到返回 None。"""
        beg = _fence_char(kids[start])
        expected_close = OPEN_FENCES.get(beg, beg)
        depth = 0
        for j in range(start + 1, len(kids)):
            kid = kids[j]
            char = _fence_char(kid)
            if beg in SYMMETRIC_FENCES and char == beg:
                if depth == 0:
                    return j + 1
                depth -= 1
            elif _is_open_fence(kid) and char == beg:
                depth += 1
            elif _is_close_fence(kid, expected_close):
                if depth == 0:
                    return j + 1
                depth -= 1
        return None

    @staticmethod
    def _plain_group_end(kids: list, start: int) -> int | None:
        r"""普通括号组（`stretchy="false"` 的 `(` `[`）也要整体跳过。

        它们不是可伸缩定界符，不进 `m:d`，但在项边界判断里仍是**一个组**：
        `\sum_i (x_i-\bar x)(y_i-\bar y)` 不能被组内的减号截断。
        """
        if _local(kids[start]) != "mo":
            return None
        open_chr = (kids[start].text or "").strip()
        close_chr = OPEN_FENCES.get(open_chr)
        if close_chr is None:
            return None
        depth = 0
        for j in range(start, len(kids)):
            if _local(kids[j]) != "mo":
                continue
            text = (kids[j].text or "").strip()
            if text == open_chr:
                depth += 1
            elif text == close_chr:
                depth -= 1
                if depth == 0:
                    return j + 1
        return None

    def _delimiter(self, kids: list, start: int):
        r"""把 `\left…\right`（含 `\middle`）、`cases` 以及矩阵环境（`pmatrix`/`bmatrix` 等）
        的括号落成 ECMA-376 规范的 `m:d` 弹性定界符。

        为什么必须配对成 delimiter：可伸缩括号在 OOXML 里是 `m:d` + `begChr`/`endChr`/
        `grow`；字面印一个 `{` 的 `m:r` 不会随内容长高，`cases` 的两行条件会把花括号
        留在半行高，`\middle` 也没有落成 `sepChr` 的地方。`cases` 不给它单开一套：它就是
        `\left\{ … \right.`——latex2mathml 对两者同样只写一个 fence 左括号，找不到右括号
        时把 `endChr` 留空、包住本层剩下的内容即可。

        返回 `(节点列表, 下一个待处理下标)`；遇到无主的右括号返回 `None`（按普通字符走，
        免得把后面不属于它的内容都吞进 delimiter）。
        """
        if not _is_open_fence(kids[start]):
            return None
        beg = _fence_char(kids[start])
        expected_close = OPEN_FENCES.get(beg, beg)
        end, end_at = "", len(kids)
        depth = 0
        for j in range(start + 1, len(kids)):
            kid = kids[j]
            char = _fence_char(kid)
            if beg in SYMMETRIC_FENCES and char == beg:
                if depth == 0:
                    end, end_at = char, j
                    break
                depth -= 1
            elif _is_open_fence(kid) and char == beg:
                depth += 1
            elif _is_close_fence(kid, expected_close):
                if depth == 0:
                    end, end_at = char, j
                    break
                depth -= 1

        sections: list = [[]]
        sep = None
        for kid in kids[start + 1 : end_at]:
            if _is_fence(kid) and kid.get("form") not in ("prefix", "postfix") and not _is_close_fence(kid):
                # `\middle|` 是括号内的分隔符，OMML 里对应 m:d 的 sepChr 与多个 m:e；
                # sepChr 只有一个字符，取第一个 \middle 的即可。
                sep = _fence_char(kid) if sep is None else sep
                sections.append([])
                continue
            sections[-1].append(kid)
        body = [self._convert_list(section) for section in sections]
        return [_delimiter(beg, end, body, sep)], end_at + 1

    def _text_run(self, text, *, upright: bool) -> list:
        """空的占位原子不落成 run。

        为什么：latex2mathml 用 `<mi/>`（`&` 拆出来的空格子）、空的 `<mo/>`（`\right.`）
        表示"这里什么都没有"。照直转换会得到空 `<m:r>`，Word 里是一个看不见但占位的框，
        `aligned` 每行都会多一个。

        判据只能是「元素里没有字」：`~` 变来的是**不换行空格**，`strip()` 把它当空白，
        跟着占位符一起丢掉，`0.893~1.092` 就在 Word 里粘成 `0.8931.092`。
        """
        if not text:
            return []
        return [_run(text, upright=upright)]

    def _on_mi(self, element) -> list:
        text = element.text or ""
        return self._text_run(text, upright=text.strip() in _UPRIGHT_FUNCTIONS)

    def _on_mn(self, element) -> list:
        return self._text_run(element.text, upright=True)

    def _on_mo(self, element) -> list:
        text = (element.text or "").strip()
        # 大型运算符（求和/积分）在 MathML 里也是 mo，但 OMML 有专门的 nary
        if text in ("∑", "∏", "∫", "∬", "∮"):
            return [_nary(text)]
        return self._text_run(text, upright=True)

    def _on_mtext(self, element) -> list:
        return self._text_run(element.text, upright=True)

    def _on_mspace(self, element) -> list:
        """`\\,` `\\;` `\\quad` 也是一处内容：OMML 没有间距元素，落成一个空格 run。"""
        text = _space_text(element.get("width") or "")
        return [_run(text)] if text else []

    def _on_mstyle(self, element) -> list:
        return self._children(element)

    # ── 结构 ────────────────────────────────────────────────────────
    def _on_mfrac(self, element) -> list:
        num, den = list(element)[:2]
        frac = _el("f")
        num_el = etree.SubElement(frac, _m("num"))
        for node in self.convert(num):
            num_el.append(node)
        den_el = etree.SubElement(frac, _m("den"))
        for node in self.convert(den):
            den_el.append(node)
        return [frac]

    def _on_msup(self, element) -> list:
        base, sup = list(element)[:2]
        base_nodes = self.convert(base)
        if len(base_nodes) == 1 and _is_nary(base_nodes[0]):
            nary = base_nodes[0]
            _fill(nary.find(_m("sup")), self.convert(sup))
            _hide(nary, sup=True)
            return [nary]
        node = _el("sSup")
        e = etree.SubElement(node, _m("e"))
        for child in self.convert(base):
            e.append(child)
        sup_el = etree.SubElement(node, _m("sup"))
        for child in self.convert(sup):
            sup_el.append(child)
        return [node]

    @staticmethod
    def _is_limit_base(element) -> bool:
        return _local(element) in ("mi", "mo") and (element.text or "").strip() in _LIMIT_FUNCTIONS

    def _on_msub(self, element) -> list:
        base, sub = list(element)[:2]
        base_nodes = self.convert(base)
        if len(base_nodes) == 1 and _is_nary(base_nodes[0]):
            nary = base_nodes[0]
            _fill(nary.find(_m("sub")), self.convert(sub))
            _hide(nary, sub=True)
            return [nary]
        if self._is_limit_base(base):
            lim = _el("limLow")
            e = etree.SubElement(lim, _m("e"))
            for child in base_nodes:
                e.append(child)
            lim_el = etree.SubElement(lim, _m("lim"))
            for child in self.convert(sub):
                lim_el.append(child)
            return [lim]
        node = _el("sSub")
        e = etree.SubElement(node, _m("e"))
        for child in self.convert(base):
            e.append(child)
        sub_el = etree.SubElement(node, _m("sub"))
        for child in self.convert(sub):
            sub_el.append(child)
        return [node]

    def _on_msubsup(self, element) -> list:
        base, sub, sup = list(element)[:3]
        base_nodes = self.convert(base)
        # 求和/积分的上下限要进 nary 自己的 sub/sup，不能在外面套一层 sSubSup
        if len(base_nodes) == 1 and _is_nary(base_nodes[0]):
            nary = base_nodes[0]
            _fill(nary.find(_m("sub")), self.convert(sub))
            _fill(nary.find(_m("sup")), self.convert(sup))
            _hide(nary, sub=True, sup=True)
            return [nary]

        node = _el("sSubSup")
        e = etree.SubElement(node, _m("e"))
        for child in self.convert(base):
            e.append(child)
        sub_el = etree.SubElement(node, _m("sub"))
        for child in self.convert(sub):
            sub_el.append(child)
        sup_el = etree.SubElement(node, _m("sup"))
        for child in self.convert(sup):
            sup_el.append(child)
        return [node]

    # munderover 与 msubsup 在 OMML 里落点相同：都是上下标，求和/积分上下限进 nary。
    _on_munderover = _on_msubsup

    def _on_msqrt(self, element) -> list:
        rad = _el("rad")
        etree.SubElement(rad, _m("radPr")).append(_el("degHide", val="1"))
        etree.SubElement(rad, _m("deg"))
        e = etree.SubElement(rad, _m("e"))
        for child in self._children(element):
            e.append(child)
        return [rad]

    def _on_mroot(self, element) -> list:
        base, deg = list(element)[:2]
        rad = _el("rad")
        etree.SubElement(rad, _m("radPr"))
        deg_el = etree.SubElement(rad, _m("deg"))
        for child in self.convert(deg):
            deg_el.append(child)
        e = etree.SubElement(rad, _m("e"))
        for child in self.convert(base):
            e.append(child)
        return [rad]

    def _on_mfenced(self, element) -> list:
        r"""`mfenced` → `m:d` 弹性定界符（W3C MathML 定界符容器）。"""
        open_chr = element.get("open", "(")
        close_chr = element.get("close", ")")
        sep_chr = element.get("separators", ",")
        body = [self.convert(c) for c in element]
        if not body:
            return [_delimiter(open_chr, close_chr, [[]])]
        return [_delimiter(open_chr, close_chr, body, sep_chr if len(body) > 1 and sep_chr else None)]

    def _on_mover(self, element) -> list:
        kids = list(element)
        if len(kids) < 2:
            return self._children(element)
        base, over = kids[0], kids[1]
        over_text = (over.text or "").strip()
        # 重音符号映射：上面的字符 → 微软 OMML 的 accPr 字符
        acc_map = {
            "^": "\u0302",      # \hat
            "¯": "\u0304",      # \bar (macron)
            "→": "\u20d7",      # \vec
            "˙": "\u0307",      # \dot
            "¨": "\u0308",      # \ddot
            "~": "\u0303",      # \tilde
            "―": "\u0304",      # horizontal bar
            "‾": "\u0305",      # overline
        }
        # 判据是「上面是一个单独的符号」，不是「上面的文字很短」：`\overset{def}{=}` 的
        # 上面是一个 mrow（text 为空），按长度判会被当成重音符，把 `=` 变成 `≙`。
        mark = acc_map.get(over_text)
        is_single_symbol = len(over) == 0 and len(over_text) == 1
        if mark or (element.get("accent") == "true" and is_single_symbol):
            acc = _el("acc")
            pr = etree.SubElement(acc, _m("accPr"))
            val = mark or over_text
            etree.SubElement(pr, _m("chr")).set(_m("val"), val)
            e = etree.SubElement(acc, _m("e"))
            for child in self.convert(base):
                e.append(child)
            return [acc]
        lim = _el("limUpp")
        e = etree.SubElement(lim, _m("e"))
        for child in self.convert(base):
            e.append(child)
        lim_el = etree.SubElement(lim, _m("lim"))
        for child in self.convert(over):
            lim_el.append(child)
        return [lim]

    def _on_munder(self, element) -> list:
        kids = list(element)
        if len(kids) < 2:
            return self._children(element)
        base, under = kids[0], kids[1]
        under_text = (under.text or "").strip()
        if element.get("accentunder") == "true" or under_text in ("―", "_", "\u2015", "\u0332"):
            acc = _el("acc")
            pr = etree.SubElement(acc, _m("accPr"))
            etree.SubElement(pr, _m("chr")).set(_m("val"), "\u0332")
            e = etree.SubElement(acc, _m("e"))
            for child in self.convert(base):
                e.append(child)
            return [acc]
        lim = _el("limLow")
        e = etree.SubElement(lim, _m("e"))
        for child in self.convert(base):
            e.append(child)
        lim_el = etree.SubElement(lim, _m("lim"))
        for child in self.convert(under):
            lim_el.append(child)
        return [lim]

    def _on_mtable(self, element) -> list:
        r"""`mtable` → `m:m`，列对齐取自**所有行**的并集，而不是第一行。

        `aligned`/`split` 把 `&` 左边写成 `columnalign="right"`、右边写成 `"left"`；
        `cases`/`array` 的格子也带 `left`，不能因为“没有 right→left 转折”就把显式
        左对齐丢掉。只有 2 列的 `aligned`/`split` 才把列间距压到 0（`&` 两侧要贴紧）；
        多列或 array/cases 保留默认列距，否则 `b` 和 `c` 会粘在一起。
        """
        rows = []
        for row in element:
            if _local(row) != "mtr":
                raise UnsupportedMath(t("mathml.mtable_child", self.lang, name=_local(row)))
            rows.append(row)

        cols = max((len(row) for row in rows), default=0)
        aligns: list[str | None] = []
        for index in range(cols):
            value = None
            for row in rows:
                cells = list(row)
                if index < len(cells):
                    align = cells[index].get("columnalign")
                    if align in ("left", "right", "center"):
                        value = align
                        break
            aligns.append(value)

        matrix = _el("m")
        if cols and any(align is not None for align in aligns):
            mpr = etree.SubElement(matrix, _m("mPr"))
            if (cols == 2 and aligns == ["right", "left"]
                    and element.get("columnspacing") == "0em"):
                etree.SubElement(mpr, _m("cGpRule")).set(_m("val"), "3")
                etree.SubElement(mpr, _m("cGp")).set(_m("val"), "0")
            mcs = etree.SubElement(mpr, _m("mcs"))
            for align in aligns:
                jc = align or "center"
                mc = etree.SubElement(mcs, _m("mc"))
                mc_pr = etree.SubElement(mc, _m("mcPr"))
                etree.SubElement(mc_pr, _m("count")).set(_m("val"), "1")
                etree.SubElement(mc_pr, _m("mcJc")).set(_m("val"), jc)

        for row in rows:
            mr = etree.SubElement(matrix, _m("mr"))
            # 一个格子必须是一个 `m:e`（CT_MR = e+）：直接把这些 run 平铺进 `m:mr`，
            # 整行就成了一个格子，cases 的"条件"和"取值"会挤在一列里。
            for cell in row:
                cell_el = etree.SubElement(mr, _m("e"))
                if (cell.get("columnalign") == "left"
                        and _starts_with_relation(cell)):
                    # `y &= ax` 的 `=` 是格子首字符；cGp=0 让两列贴紧对齐 `&`，
                    # 但不补间距会排成 `y=`。补一个细空格（带零宽字符，不参与
                    # 字符对账），两行等号仍对齐。
                    cell_el.append(self._function_space_run())
                for node in self.convert(cell):
                    cell_el.append(node)
        return [matrix]

    def _on_mtr(self, element) -> list:
        return self._children(element)

    def _on_mtd(self, element) -> list:
        return self._children(element)


def _is_nary(node) -> bool:
    return hasattr(node, "tag") and node.tag == _m("nary")


OPEN_FENCES = {
    "(": ")",
    "[": "]",
    "{": "}",
    "⟨": "⟩",
    "⌊": "⌋",
    "⌈": "⌉",
}
CLOSE_FENCES = {
    ")": "(",
    "]": "[",
    "}": "{",
    "⟩": "⟨",
    "⌋": "⌊",
    "⌉": "⌈",
}
SYMMETRIC_FENCES = {"|", "‖"}


def _is_fence(element) -> bool:
    r"""判断元素是否为可伸缩数学定界符（可伸缩括号/竖线/范数符号等）。

    遵循 W3C MathML 规范（3.2.5 节与附录 C 算子字典）以及 ECMA-376 OMML 规范：
    1. 若显式声明 `stretchy="false"`，则为普通单行文本字符算子（如普通 `(a+b)`、`f(x)`），不作为弹性定界符；
    2. 若显式声明 `fence="true"`（如 `\left` / `\right` / `cases`），确认为定界符；
    3. 若为标准定界字符（如 `pmatrix` / `bmatrix` / `vmatrix` / `binom` 等所生成的括号），且未显式关闭 stretchy，
       按 W3C 算子字典默认视为定界符。
    """
    if _local(element) != "mo":
        return False
    if element.get("stretchy") == "false":
        return False
    if element.get("fence") == "true":
        return True
    text = (element.text or "").strip()
    return text in OPEN_FENCES or text in CLOSE_FENCES or text in SYMMETRIC_FENCES


def _is_open_fence(element) -> bool:
    if not _is_fence(element):
        return False
    form = element.get("form")
    if form == "prefix":
        return True
    if form == "postfix":
        return False
    text = (element.text or "").strip()
    return text in OPEN_FENCES or text in SYMMETRIC_FENCES


def _is_close_fence(element, expected: str | None = None) -> bool:
    if not _is_fence(element):
        return False
    form = element.get("form")
    if form == "postfix":
        return True
    if form == "prefix":
        return False
    text = (element.text or "").strip()
    if expected is not None and text == expected:
        return True
    return text in CLOSE_FENCES or text in SYMMETRIC_FENCES


def _fence_char(element) -> str:
    r"""括号字符；`\left.` / `\right.` 是空元素，得到空串（OMML 里表示那一侧不画）。"""
    return (element.text or "").strip()


def _delimiter(beg: str, end: str, sections: list, sep: str | None = None):
    r"""`m:d`：可伸缩定界符。`grow` 让括号按内容高度拉伸。

    `begChr`/`endChr` 是空串时 Word 不画那一侧——`cases` 的右界、`\left.` 的左界都靠它。
    """
    node = _el("d")
    pr = etree.SubElement(node, _m("dPr"))
    pr.append(_el("begChr", val=beg))
    if sep is not None:
        pr.append(_el("sepChr", val=sep))
    pr.append(_el("endChr", val=end))
    pr.append(_el("grow"))
    for section in sections:
        e = etree.SubElement(node, _m("e"))
        for child in section:
            e.append(child)
    return node


def _fill(slot, nodes) -> None:
    for node in nodes:
        slot.append(node)


def _hide(nary, *, sub: bool = False, sup: bool = False) -> None:
    """标明哪一侧的上下限是真的有内容。

    nary 里没有内容的 sub/sup 会留下一个空占位框，Word 里看得到；`*Hide=on` 让 Word
    不画它。texmath 同样如此（`supHide=on`）。
    """
    pr = nary.find(_m("naryPr"))
    for tag, present in (("subHide", sub), ("supHide", sup)):
        node = pr.find(_m(tag))
        if node is None:
            node = etree.SubElement(pr, _m(tag))
        node.set(_m("val"), "off" if present else "on")


def _nary(symbol: str):
    """求和/积分：OMML 的 nary。

    sub/sup 先留空，由外层的上下标填；`m:e` 由 `_children` 用紧随其后的一项填。
    三项都缺时 Word 会画空占位框，所以填过之后要用 `_hide()` 标出哪侧真的有内容。
    """
    nary = _el("nary")
    pr = etree.SubElement(nary, _m("naryPr"))
    etree.SubElement(pr, _m("chr")).set(_m("val"), symbol)
    etree.SubElement(pr, _m("limLoc")).set(_m("val"), "undOvr" if symbol in "∑∏" else "subSup")
    etree.SubElement(nary, _m("sub"))
    etree.SubElement(nary, _m("sup"))
    etree.SubElement(nary, _m("e"))
    return nary


def mathml_to_omml(mathml: str | bytes, lang: str = "zh"):
    """MathML 字符串 → OMML 元素列表（`m:r` / `m:f` / `m:sSup` …）。

    `lang` 决定解析失败时的报错语言：英文稿的公式出错，读到的得是英文。
    """
    data = mathml.encode("utf-8") if isinstance(mathml, str) else mathml
    try:
        root = parse_xml(data)
    except etree.XMLSyntaxError as exc:
        # 转换器偶有产出非法 XML 的情形（`aligned` 里的 `&` 会漏成裸实体）。这类失败要
        # 一句话说清是哪条公式，不能把 lxml 的 traceback 甩给作者。
        raise UnsupportedMath(t("mathml.malformed", lang, err=exc)) from exc
    nodes = _Converter(lang).convert(root)
    _check_conserved(root, nodes, lang)
    return nodes


# `aligned` 是 latex2mathml 唯一没吃干净的写法：`&` 对齐符会被当成 `<mi>&</mi>`，产出非法
# XML。改用 `split`——语义相同（多行、按 `&` 对齐），产出的是带 `columnalign` 的 mtable。
_ENV_ALIASES = (("\\begin{aligned}", "\\begin{split}"), ("\\end{aligned}", "\\end{split}"))


def latex_to_omml(latex: str, lang: str = "zh") -> list:
    """LaTeX 公式 → OMML 元素列表。"""
    from latex2mathml.converter import convert as latex_to_mathml

    for old, new in _ENV_ALIASES:
        latex = latex.replace(old, new)
    try:
        mathml = latex_to_mathml(latex)
    except Exception as exc:
        # latex2mathml 的异常 `str()` 可能为空，直接插值只剩一对空括号；类名本身可读。
        raise UnsupportedMath(
            t("mathml.latex_failed", lang, err=str(exc) or type(exc).__name__)
        ) from exc
    return mathml_to_omml(mathml, lang)
