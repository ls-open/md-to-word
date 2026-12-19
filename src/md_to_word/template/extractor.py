#!/usr/bin/env python3
"""md-to-word-template — 从一份「参考 .docx」反推 format.txt 草稿。

用法:
    md-to-word-template 参考.docx [-o 草稿.txt]        # 装包后
    python3 scripts/read_reference_docx.py 参考.docx      # 源码检出

目标方给的参考文件（学校模板 / 期刊样例 / 客户旧文档）里的格式，靠人肉目测抄写既慢又漏。
本脚本把**能确定的**读出来写成本工具的写法，把**读得出、但格式文件表达不了的**单独列在末尾
注释块里（不猜值填空）。**直接格式（手敲的行距、缩进）读不到，也不会出现在清单里**——读完
请照着原文件过一遍。

口径（这三条是实测踩出来的，别用 python-docx 的现成 API 代替）：
  1. **中文字体在 `w:rFonts/@w:eastAsia`**：`font.name` 只给西文槽（ascii/hAnsi），
     中文文档的宋体/黑体它一个字都读不到；
  2. **缩进的「字符」形态在 `w:ind/@w:firstLineChars`**：python-docx 只认 twips 的
     `firstLine`，而生成器写的是 Chars —— 用它的 API 会把「首行缩进2字符」读成 `None`；
  3. **行距三态靠 `w:spacing/@w:lineRule`**：`exact`（固定值）与 `atLeast`（最小值）在
     API 层都是 Length，读回来一模一样；两者的差别在内容更高时才显形（固定值会裁掉）。

一并解决的还有：继承（样式属性沿 `basedOn` 链与 `docDefaults` 生效，API 读到的是 None）、
以及段落下边框 / 页码格式 / 表格边框 / 校对语言这些 API 根本没有的属性。
"""

from __future__ import annotations
import argparse
import re
import sys
import zipfile
from pathlib import Path
from typing import Optional

from lxml import etree

from md_to_word.i18n import join_terms, t
from md_to_word.spec.constants import (
    PAGE_NUMBER_FMT,
    PAGE_SIZES_CM,
    PAGE_SIZE_MAP,
    PUNCT_COMPRESSION_CN,
    STYLE_CN,
    STYLE_EN,
    STYLE_MAP,
    TWIPS_PER_CM,
    is_cjk_font,
)
from md_to_word.template.tables import (
    TABLE_CELL_MARGIN_DEFAULT_LR_CM,
    TABLE_CELL_MARGIN_DEFAULT_TB_CM,
)
from md_to_word.template.checks import (
    REQUIRED_STYLES,
    TOC_ALL_STYLES,
    _LINKED_SECTION_TITLES,
)
from md_to_word.template.core import content_width, doc_grid_lines_from_pitch
from md_to_word.template.decor import read_header_styles_meta, read_meta_kind

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'

# 页码格式词表：OOXML 值 → 本工具写法。由正向词表 PAGE_NUMBER_FMT 反转派生（中文键优先），
# 不再手写第二份——两份表各写一遍必然漂移。
PGNUM_FMT = {}
for _cn, _ooxml in PAGE_NUMBER_FMT.items():
    if not _cn.isascii():
        PGNUM_FMT[_ooxml] = _cn
ALIGN = {'both': '两端对齐', 'justify': '两端对齐', 'center': '居中',
         'left': '左对齐', 'right': '右对齐'}
# 尺寸反查表由 constants.PAGE_SIZES_CM 派生：纸张尺寸只有那一处是真的，
# 这里只负责把它翻成写进草稿的名字（`a4` → `A4`）。
PAPER = {size: name.title() for name, size in PAGE_SIZES_CM.items()}
BORDER_STYLE = {'single': '单线', 'double': '双线', 'thinThickMediumGap': '双线',
                'none': '无', 'nil': '无'}
# 段落边框除下边框外的四边：格式文件表达不了，读到就要报出来（标签跟消息语言走）
_P_BORDER_SIDES = (('top', '上边框', 'top border'), ('left', '左边框', 'left border'),
                   ('right', '右边框', 'right border'), ('between', '段间横线', 'between border'),
                   ('bar', '侧边竖线', 'paragraph bar'))
# 底纹的「等于没有」取值：auto 与纯白都算没上色
_NO_FILL = {'auto', 'ffffff', ''}


def q(tag: str) -> str:
    return W + tag


def _on_off(el) -> bool:
    """ST_OnOff：元素在且没有 val，或 val 不是 0/false/off，才算开。"""
    if el is None:
        return False
    val = el.get(q('val'))
    return val is None or val.strip().lower() not in ('0', 'false', 'off')


class Ref:
    """一份参考 docx 的读取器：先解包，再沿样式继承链取**生效值**。"""

    def __init__(self, path: Path, lang: str = "zh"):
        self.notes: list[str] = []
        self.path = Path(path)   # 草稿开头要写出「来源: 文件名」
        # 消息语言：草稿正文始终是本工具的中文词表写法（那是 format.txt 的合法
        # 语法），变的只是「需人工确认」清单与命令行提示。
        self.lang = lang
        # 不是 .docx（多半是把 .md 或别的文件丢进来了）时要说清楚：直接抛 BadZipFile
        # 的 traceback，用户只会看见 "File is not a zip file"。
        try:
            with zipfile.ZipFile(path) as z:
                self.parts = {n: z.read(n) for n in z.namelist()}
            self.styles = etree.fromstring(self.parts['word/styles.xml'])
        except (zipfile.BadZipFile, KeyError) as exc:
            raise ValueError(
                t("extractor.not_docx", lang, path=path.name)
                if exc.__class__ is zipfile.BadZipFile
                else t("extractor.no_styles", lang, path=path.name)
            ) from exc
        # 成品里的样式是我们自己写进去的，不是参考模板。反推它只会把预设原样读回来；
        # 灌过底模的成品还会有两套同名样式，容易读错那一条。直接拒绝，别给假草稿。
        if read_meta_kind(self.parts) == "product":
            raise ValueError(t("extractor.own_product", lang, path=path.name))
        self.doc_defaults = self.styles.find(q('docDefaults'))
        self.by_id = {}
        for st in self.styles.findall(q('style')):
            sid = (st.get(q('styleId')) or '').replace(' ', '').lower()
            if sid:
                self.by_id[sid] = st
            name_el = st.find(q('name'))
            if name_el is not None:
                val = (name_el.get(q('val')) or '').replace(' ', '').lower()
                if val and val not in self.by_id:
                    self.by_id[val] = st
            alias_el = st.find(q('aliases'))
            if alias_el is not None:
                for alias in (alias_el.get(q('val')) or '').split(','):
                    aval = alias.replace(' ', '').lower()
                    if aval and aval not in self.by_id:
                        self.by_id[aval] = st
        self.theme = self._theme_fonts()
        # 页面设置一律取 **body 末尾那个 sectPr**（正文节），与导出后的对账同一口径。
        # 多节文档里第一个 sectPr 是**前置节**（目录、摘要），
        # 按"第一个"取会把前置节的小写罗马页码当成正文的页码读出来。
        doc_root = etree.fromstring(self.parts['word/document.xml'])
        self.document = doc_root      # 正文 XML：表格用的是哪个样式，只能从这儿看
        body = doc_root.find(q('body'))
        self.all_sects = doc_root.findall(f'.//{q("sectPr")}')
        self.sect = (body.find(q('sectPr')) if body is not None
                     else (self.all_sects[0] if self.all_sects else None))
        self.base_borders = self._base_border_styles()

    def _base_border_styles(self) -> set:
        """底模（resources/pure_modern_base.docx）里**带下边框**的样式。

        参考文件不写边框时，这些样式要显式写「无边框」把底模继承来的下边框去掉；
        底模本来就没有的样式不必挂（对参考文件不忠实，也是噪音）。
        """
        base = Path(__file__).resolve().parent.parent / 'resources' / 'pure_modern_base.docx'
        if not base.exists():
            return set()
        try:
            with zipfile.ZipFile(base) as z:
                styles = etree.fromstring(z.read('word/styles.xml'))
        except Exception:
            return set()
        ids = {(st.get(q('styleId')) or '').replace(' ', '').lower(): st
               for st in styles.findall(q('style'))}
        out = set()
        for sid in ids:
            cur, seen = sid, set()
            while cur and cur not in seen:
                seen.add(cur)
                st = ids.get(cur)
                if st is None:
                    break
                if st.find(f'{q("pPr")}/{q("pBdr")}/{q("bottom")}') is not None:
                    out.add(sid)
                    break
                b = st.find(q('basedOn'))
                cur = ((b.get(q('val')) if b is not None else '') or '').replace(' ', '').lower()
        return out

    # ── 继承链：样式 → basedOn… → docDefaults ──
    def chain(self, style_id: str) -> list:
        out, seen = [], set()
        sid = (style_id or '').replace(' ', '').lower()
        while sid and sid not in seen:
            seen.add(sid)
            st = self.by_id.get(sid)
            if st is None:
                break
            out.append(st)
            based = st.find(q('basedOn'))
            # `basedOn` 的值也是样式 ID，同样要归一化：`by_id` 的键是小写去空格的，
            # 直接拿原值去查会在这条链的第一步就断掉——派生样式于是"没有属性"，
            # 与 `by_id` 里明明有它这件事矛盾（表样式 basedOn 基础三线样式就撞这条）。
            sid = ((based.get(q('val')) if based is not None else '') or '').replace(' ', '').lower()
        if self.doc_defaults is not None:
            out.append(self.doc_defaults)
        return out

    def _eff_elements(self, chain: list, sub: str):
        """沿继承链产出设置了 `sub`（如 'pPr/ind'）的元素，近层在前。

        `docDefaults` 是继承链的终点，但它的属性分两个桶：`rPrDefault/rPr/…` 与
        `pPrDefault/pPr/…`。按 `sub` 头一段选桶——只认 rPr 那个桶，行距、段前段后、
        缩进、对齐这些 pPr 属性就永远读不到；读不到会被下面各处的兜底当成"没设置"，
        于是 Word 里明明是 1.15 倍 / 段后 10 磅的段落，草稿写成"行距1.0倍"，还附一句
        "未显式设置，按单倍"的说明——用户照草稿生成，模板就跟参考文件不一样了。
        """
        path = '/'.join(q(p) for p in sub.split('/'))
        bucket = 'rPrDefault' if sub.startswith('rPr/') else 'pPrDefault'
        for el in chain:
            found = el.find(path)
            if found is None and el is self.doc_defaults:
                found = el.find(f'{q(bucket)}/{path}')
            if found is not None:
                yield found

    def eff(self, chain: list, sub: str):
        """取链上第一个设置了 `sub`（如 'pPr/ind'）的元素。"""
        return next(self._eff_elements(chain, sub), None)

    def eff_attrs(self, chain: list, sub: str, attrs: tuple) -> dict:
        """按属性取生效值：链上第一个定义了该属性的元素说了算。

        只按元素整块继承会出错：子样式写 `<w:spacing w:after="240"/>` 时，父级的
        `line`/`before` 仍应生效；`<w:ind w:left="0"/>` 也不该抹掉继承来的首行缩进。
        同族属性（如 `hanging*` 与 `firstLine*`）一起取——近层元素定义了其中任一，
        就整体覆盖远层的同族属性。
        """
        for found in self._eff_elements(chain, sub):
            values = {
                name: found.get(q(name)) for name in attrs
                if found.get(q(name)) is not None
            }
            if values:
                return values
        return {}

    # ── 主题字体：Word 默认样式用的常是 `*Theme` 引用而非字体名 ──
    def _theme_fonts(self) -> dict:
        out = {}
        raw = self.parts.get('word/theme/theme1.xml')
        if not raw:
            return out
        scheme = etree.fromstring(raw).find(f'.//{A}fontScheme')
        if scheme is None:
            return out
        for key, slot in (('majorAscii', 'majorFont'), ('minorAscii', 'minorFont')):
            el = scheme.find(f'{A}{slot}/{A}latin')
            if el is not None and el.get('typeface'):
                out[key] = el.get('typeface')
            ea = scheme.find(f'{A}{slot}/{A}ea')
            if ea is not None and ea.get('typeface'):
                out[key.replace('Ascii', 'EastAsia')] = ea.get('typeface')
        return out

    def font_of(self, chain: list) -> tuple:
        rf = self.eff(chain, 'rPr/rFonts')
        if rf is None:
            return None, None
        def pick(name, theme_name):
            v = rf.get(q(name))
            if v:
                return v
            theme_key = rf.get(q(theme_name))
            return self.theme.get(theme_key) if theme_key else None
        return pick('eastAsia', 'eastAsiaTheme'), (pick('ascii', 'asciiTheme')
                                                  or pick('hAnsi', 'hAnsiTheme'))


def _content_width_twips(ref: Ref):
    """正文可用宽度（twips），取自参考文件的正文节。取不全返回 None。

    与写入侧 `template.core._content_width_twips` 同一条公式（含减掉装订线）——
    判断"这个制表位是不是落在版心右边界"要用它。
    """
    sect = ref.sect
    if sect is None:
        return None
    sz, mar = sect.find(q('pgSz')), sect.find(q('pgMar'))
    if sz is None or mar is None or not sz.get(q('w')):
        return None

    def tw(el, name, default=0):
        v = el.get(q(name))
        return int(v) if v is not None else default
    return content_width(tw(sz, 'w'), tw(mar, 'left'), tw(mar, 'right'), tw(mar, 'gutter'))


def clauses_for(ref: Ref, sid: str) -> tuple:
    """把一份参考样式的生效属性翻译成本工具的子句串。→ (子句列表, 该样式的疑问)"""
    chain = ref.chain(sid)
    out, doubt = [], []

    cjk, latin = ref.font_of(chain)
    if cjk and latin and cjk != latin:
        out.append(f'{cjk}/{latin}')
    elif cjk or latin:
        out.append(cjk or latin)
    else:
        doubt.append(t('extractor.note.font_undefined', ref.lang))

    sz = ref.eff(chain, 'rPr/sz')
    if sz is not None and sz.get(q('val')):
        out.append(f'{int(sz.get(q("val"))) / 2:g}pt')
    else:
        doubt.append(t('extractor.note.size_undefined', ref.lang))
    defined = bool(cjk or latin) and sz is not None and bool(sz.get(q('val')))

    for tag, on, off in (('b', '加粗', '不加粗'), ('i', '倾斜', '不倾斜')):
        el = ref.eff(chain, f'rPr/{tag}')
        # 链上没人设过 = 生效值就是不启用；其余统一按 OOXML ST_OnOff 判。
        out.append(on if _on_off(el) else off)

    jc = ref.eff(chain, 'pPr/jc')
    if jc is not None and jc.get(q('val')):
        got = ALIGN.get(jc.get(q('val')))
        if got:
            out.append(got)
        else:
            doubt.append(t('extractor.note.alignment_unsupported', ref.lang,
                           value=jc.get(q('val'))))
    else:
        out.append('左对齐')

    line_attrs = ref.eff_attrs(chain, 'pPr/spacing', ('line', 'lineRule'))
    if line_attrs.get('line'):
        line = int(line_attrs['line'])
        rule = line_attrs.get('lineRule') or 'auto'
        if rule == 'auto':
            out.append(f'行距{line / 240:g}倍')
        elif rule == 'exact':
            out.append(f'行距{line / 20:g}磅')
        else:
            out.append(f'行距最小值{line / 20:g}磅')
    else:
        out.append('行距1.0倍')
        doubt.append(t('extractor.note.line_spacing_default', ref.lang))

    def twips_to_pt(name, lines_name, label, note_label):
        attrs = ref.eff_attrs(chain, 'pPr/spacing', (name, lines_name))
        if attrs.get(name) is not None:
            out.append(f'{label}{int(attrs[name]) / 20:g}磅')
        elif attrs.get(lines_name) is not None:
            n = int(attrs[lines_name]) / 100
            doubt.append(t('extractor.note.line_unit_converted', ref.lang,
                           label=note_label, lines=n))
            # `sz` 存在却没有 `@w:val` 是可能的（手改过的模板），别在这里抛 TypeError
            base = int(sz.get(q('val'))) / 2 if sz is not None and sz.get(q('val')) else 12
            out.append(f'{label}{n * base:g}磅')
        else:
            # 整条链上都没有该段距：生效值就是 0。**不能跳过不写**——少一个
            # 「段前」/「段后」就是必填字段缺失，这份草稿喂回去直接被生成器拒掉。
            out.append(f'{label}0磅')
    # 草稿正文用中文词表（格式文件的正典写法），"需确认"是给人读的消息，跟着消息语言走。
    twips_to_pt('before', 'beforeLines', '段前',
                'space-before' if ref.lang == 'en' else '段前')
    twips_to_pt('after', 'afterLines', '段后',
                'space-after' if ref.lang == 'en' else '段后')

    # 缩进也按族取生效值：近层元素写了 left 时，远层的首行/悬挂缩进仍要继承；
    # 近层写了 firstLineChars="0" 中和时，远层的 firstLine 不能再冒出来。
    lead = ref.eff_attrs(
        chain, 'pPr/ind', ('hangingChars', 'hanging', 'firstLineChars', 'firstLine'))
    # **悬挂缩进要先判**。写悬挂缩进时会同时写 `firstLineChars="0"` 去中和继承来的首行缩进
    # （见 template.core 的 _neutralize_inherited_first_line），而 `"0"` 是个真值字符串，
    # 先判 firstLineChars 那一支就永远命中——实测写「悬挂缩进0.5英寸」读回来变成
    # 「首行缩进0字符 左缩进3.4字符」，悬挂整个丢掉。
    def ind_int(values, name):
        return int(values.get(name) or 0)

    hang_chars, hang_tw = ind_int(lead, 'hangingChars'), ind_int(lead, 'hanging')
    if hang_chars or hang_tw:
        if hang_chars:
            doubt.append(t('extractor.note.hanging_chars_converted', ref.lang))
            out.append(f'悬挂缩进{hang_chars / 100:g}字符')
        else:
            out.append(f'悬挂缩进{hang_tw / 1440:g}英寸')
    elif 'firstLineChars' in lead:
        out.append(f'首行缩进{int(lead["firstLineChars"]) / 100:g}字符')
    elif 'firstLine' in lead:
        out.append(f'首行缩进{int(lead["firstLine"]) / 1440:g}英寸')
    else:
        out.append('首行缩进0字符')
    # 悬挂缩进在 Word 里就写作 `left` + `hanging` 一对（生成器也是这么写的：两者取同一个值）。
    # 左缩进等于悬挂值时，它是悬挂缩进的另一半，不是独立的左缩进——重复报出来会让草稿多一条
    # 本来就由悬挂缩进决定的值（读回来是「悬挂缩进0.5英寸 左缩进3.4字符」）。
    left = ref.eff_attrs(chain, 'pPr/ind', ('leftChars', 'left'))
    left_chars, left_tw = ind_int(left, 'leftChars'), ind_int(left, 'left')
    if left_chars and left_chars != hang_chars:
        out.append(f'左缩进{left_chars / 100:g}字符')
    elif left_tw and left_tw != hang_tw:
        doubt.append(t('extractor.note.left_indent_converted', ref.lang))
        base = int(sz.get(q('val'))) / 2 if sz is not None else 12
        out.append(f'左缩进{round(left_tw / 20 / base, 1):g}字符')

    # 段落下边框：底模自带下边框（如 Word 的 Title）时，参考文件没写就得**显式去掉**
    # ——但底模本来就没有的样式不必挂一句多余的「无边框」（对参考文件不忠实）
    bottom = ref.eff(chain, 'pPr/pBdr/bottom')
    if bottom is None:
        if sid in ref.base_borders:
            out.append('无边框')
    else:
        kind = BORDER_STYLE.get(bottom.get(q('val')))
        if kind is None:
            doubt.append(t('extractor.note.border_kind_unknown', ref.lang,
                           value=bottom.get(q('val'))))
            kind = '单线'
        # 参考文件显式写了「无下边框」→ 折算成「无边框」。两者在本工具里产物一致
        # （都清掉整段 pBdr），只保留一种写法。
        out.append('无边框' if kind == '无' else f'下边框{kind}')
        if kind != '无' and bottom.get(q('sz')):
            out.append(f'边框粗{int(bottom.get(q("sz"))) / 8:g}磅')

    # 其余三边与底纹不在这里报：它们顺着 basedOn 会在每个派生样式上重复一遍（一条写在
    # 「正文」上的底纹能刷出二十几条一样的提示，把真正要看的那几条淹掉）。由
    # `read_limitations()` 按文档汇总一次。

    # 制表位：本工具只能声明**一种**（`点线制表位`，右对齐 + 点线、落在版心右边界，
    # 目录条目靠它顶页码）。参考文件里别的制表位表达不了——**要说出来**，不能静默丢：
    # 用户拿学校模板来读，草稿少一条却毫无提示，正是这套实现一直在防的那种失败。
    tabs = ref.eff(chain, 'pPr/tabs')
    tab_list = tabs.findall(q('tab')) if tabs is not None else []
    if tab_list:
        cw = _content_width_twips(ref)
        t0 = tab_list[0]
        canonical = (len(tab_list) == 1 and t0.get(q('val')) == 'right'
                     and t0.get(q('leader')) == 'dot'
                     and cw is not None and abs(int(t0.get(q('pos')) or 0) - cw) <= 20)
        if canonical:
            out.append('点线制表位')
        else:
            leader = ' dot' if ref.lang == 'en' else '点线'
            where = join_terms(
                [f"{stop.get(q('val')) or 'left'} "
                 f"{int(stop.get(q('pos')) or 0) / TWIPS_PER_CM:.2f}cm"
                 f"{leader if stop.get(q('leader')) == 'dot' else ''}"
                 for stop in tab_list],
                ref.lang,
            )
            doubt.append(t('extractor.note.tabs_limited', ref.lang,
                           count=len(tab_list), where=where))

    # 字符间距（Word「字体 → 高级 → 字符间距」）：rPr/spacing 的 val 是二十分之一磅。
    # 注意别拿成 pPr/spacing——那是行距，同名不同容器（`.//` 会先撞上 pPr 那个）。
    rsp = ref.eff(chain, 'rPr/spacing')
    if rsp is not None and rsp.get(q('val')):
        pt = int(rsp.get(q('val'))) / 20
        if pt:
            out.append(f'字距{pt:g}磅')
    return out, doubt, defined


def _used_style_ids(ref: Ref) -> set:
    """文档里**实际引用到**的样式 ID：正文、页眉页脚，外加默认段落样式。

    只看 `document.xml` 会漏掉页眉/页脚样式——学校模板常把底纹、上边框写在「页眉」上，
    而那条样式只在 `header1.xml` 里被引用。
    样式表里躺着几十条内置表格样式（Medium Grid 1、Colorful Shading…），每条都带底纹；
    不按"用没用"过滤，一条提示能把这些名字全列出来——比不提示还糟。
    """
    roots = [ref.document]
    for name, raw in ref.parts.items():
        if name.startswith(('word/header', 'word/footer')) and name.endswith('.xml'):
            roots.append(etree.fromstring(raw))
    used = set()
    for root in roots:
        for tag in ('pStyle', 'rStyle', 'tblStyle'):
            for el in root.iter(q(tag)):
                sid = (el.get(q('val')) or '').replace(' ', '').lower()
                if sid:
                    used.add(sid)
    for sid, style in ref.by_id.items():
        if style.get(q('type')) == 'paragraph' and style.get(q('default')) in ('1', 'true'):
            used.add(sid)          # 没写 pStyle 的段落用的就是它
    return used


def read_limitations(ref: Ref) -> tuple:
    """参考文件里用了、而格式文件表达不了的属性 —— **按文档汇总一次**。

    段落边框本工具只写「下边框」，底纹一个字都写不了。表达不了就得说出来：静默丢的话，
    用户照草稿排完版才发现学校模板上的方框、表头灰底不见了，而草稿里一个字都没提。

    沿 `basedOn` 上溯去找**声明者**，按声明者去重：既不会漏掉"派生样式在用、属性写在
    基础样式上"这种最常见形态，也不会因为派生样式各自报一遍而刷屏。去重的依据是
    "哪个样式写的"（元素身份），不是"哪个样式在用"。
    """
    sides, shaded = [], []
    voted_sides, voted_shading = set(), set()
    for sid in sorted(_used_style_ids(ref)):
        for style in ref.chain(sid):
            if style is ref.doc_defaults:
                continue
            mark = id(style)
            if mark not in voted_sides:
                borders = style.find(f'{q("pPr")}/{q("pBdr")}')
                labels = [(zh if ref.lang != 'en' else en)
                          for tag, zh, en in _P_BORDER_SIDES
                          if borders is not None and borders.find(q(tag)) is not None
                          and borders.find(q(tag)).get(q('val')) not in ('none', 'nil')]
                if labels:
                    voted_sides.add(mark)
                    joined = join_terms(labels, ref.lang)
                    sides.append(
                        f'{_style_label(style)} ({joined})' if ref.lang == 'en'
                        else f'{_style_label(style)}（{joined}）'
                    )
            if mark not in voted_shading and _has_shading(style):
                voted_shading.add(mark)
                shaded.append(_style_label(style))
    doubt = []
    if sides:
        doubt.append(t('extractor.note.border_sides_limited', ref.lang, sides='；'.join(sides)))
    if shaded:
        doubt.append(t('extractor.note.shading_not_supported', ref.lang,
                       names='、'.join(shaded)))
    return [], doubt


def _style_label(style) -> str:
    name = style.find(q('name'))
    return (name.get(q('val')) if name is not None else '') or style.get(q('styleId')) or '?'


def _filled(shading) -> bool:
    """这条 `w:shd` 是不是真的上了色（auto 与纯白都等于没上）。"""
    return shading is not None and (shading.get(q('fill')) or '').lower() not in _NO_FILL


def _has_shading(style) -> bool:
    """样式上有没有真正上了色的底纹。

    「表头灰底」这一种最常见，而 Word 把它写在**条件格式**里
    （`tblStylePr[@w:type="firstRow"]/tcPr/shd`），不在 `pPr`/`tblPr`/`tcPr` 任何一个
    直挂位置上——只查那三处的话，学校三线表的表头底色一律读不出来也报不出来。
    字符底纹（`rPr/shd`，灰底字）同理。
    """
    for path in (('pPr', 'shd'), ('rPr', 'shd'), ('tblPr', 'shd'), ('tcPr', 'shd')):
        if _filled(style.find('/'.join(q(p) for p in path))):
            return True
    return any(_filled(conditional.find('/'.join(q(p) for p in (bucket, 'shd'))))
               for conditional in style.findall(q('tblStylePr'))
               for bucket in ('tcPr', 'tblPr'))


def read_table(ref: Ref) -> tuple:
    """文档里表格实际引用的样式 → 表格行 / 表头行 / 单元格垂直对齐"""
    out, doubt = [], []
    # **按文档里表格实际引用的样式取**，不是按"样式 ID 恰好叫 table"。学校/期刊模板的
    # 表格样式各有各的名字（Table Grid、三线表A…），只认 `table` 的话，这类文件读出来
    # 既没有表格行、也没有任何提示——最坏的一种失败。样式名从 `w:tblStyle` 拿，是文档
    # 自己写下来的事实，不是猜。
    used = []          # [(归一化 ID, 文档里写的原名)]，报给用户时用原名
    for el in ref.document.iter(q('tblStyle')):
        raw = el.get(q('val')) or ''
        sid = raw.replace(' ', '').lower()
        if sid and all(sid != seen for seen, _ in used):
            used.append((sid, raw))
    chosen = next((sid for sid, _ in used if sid in ref.by_id), None)
    if chosen is None and not used:
        # 文档里没有表格，或表格没挂样式：这时"没读到"是正常的，不用打扰用户
        chosen = 'table' if 'table' in ref.by_id else None
    if chosen is None:
        if used:      # 有表格却找不到样式定义：这才是要报的那种"没读到"
            doubt.append(t('extractor.note.table_style_undefined', ref.lang,
                           names='、'.join(raw for _, raw in used)))
        elif any(True for _ in ref.document.iter(q('tbl'))):
            # 表格没挂样式：边框可能是直接格式描上去的，本工具读的是样式，这一项读不出来
            doubt.append(t('extractor.note.table_no_style', ref.lang))
        return out, doubt
    if len(used) > 1:
        # 说清**读的是哪一个**：`chosen` 是第一个有定义的，未必是文档里第一个
        described = []
        for sid, raw in used:
            style = ref.by_id.get(sid)
            described.append(_style_label(style) if style is not None
                             else t('extractor.undefined_style', ref.lang, raw=raw))
        doubt.append(t('extractor.note.table_styles_multiple', ref.lang,
                       names='、'.join(described), chosen=_style_label(ref.by_id[chosen])))
    tbl = ref.by_id[chosen]

    def inherited(sub):
        """表样式也能 `basedOn`（学校模板常是「基于表格网格改两笔」），沿链找第一处设置。

        只看最外面那层的话，派生样式的边框会被判成"没定义"，草稿少一行、用户拿到的
        模板表格就没线了；这类静默丢失正是这套实现一直在防的。
        """
        path = '/'.join(q(p) for p in sub.split('/'))
        for st in ref.chain(chosen):
            found = st.find(path)
            if found is not None:
                return found
        return None


    first_row = [e for e in tbl.findall(q('tblStylePr')) if e.get(q('type')) == 'firstRow']

    pr = inherited('tblPr/tblBorders')
    if pr is not None:
        def side(name):
            el = pr.find(q(name))
            if el is None:
                return None
            v = el.get(q('val'))
            return None if v in ('none', 'nil') else (int(el.get(q('sz'))) / 8 if el.get(q('sz')) else None)
        top, bottom = side('top'), side('bottom')
        left, right, ih, iv = side('left'), side('right'), side('insideH'), side('insideV')
        if top and bottom and not any((left, right, ih, iv)):
            style = '三线表'
        elif top and bottom and left and right and ih and iv:
            style = '全网格线'
        elif top and bottom and ih and iv and left is None and right is None:
            style = '顶底线'
        elif not any((top, bottom, left, right, ih, iv)):
            style = '无边框'
        else:
            style = '三线表'
            doubt.append(t('extractor.note.table_border_default', ref.lang))
        jc = inherited('tblPr/jc')
        align = ALIGN.get(jc.get(q('val')) if jc is not None else 'center', '居中')
        line = [f'表格：{align} {style}']
        for label, v in (('线宽上', top), ('线宽底', bottom)):
            if v:
                line.append(f'{label}{v:g}磅')
        hb = None
        if first_row:
            e = first_row[0].find(f'{q("tcPr")}/{q("tcBorders")}/{q("bottom")}')
            if e is not None and e.get(q('sz')):
                hb = int(e.get(q('sz'))) / 8
        if hb:
            line.append(f'线宽表头下{hb:g}磅')
        wt = [e for e in tbl.findall(q('tblStylePr')) if e.get(q('type')) == 'wholeTable']
        if wt:
            va = wt[0].find(f'{q("tcPr")}/{q("vAlign")}')
            if va is not None and va.get(q('val')):
                valign = {'center': '单元格垂直居中', 'top': '单元格垂直顶端',
                          'bottom': '单元格垂直底端'}
                got = valign.get(va.get(q('val')))
                if got:
                    line.append(got)
                else:
                    doubt.append(t('extractor.note.table_valign_unknown', ref.lang,
                                   value=va.get(q('val'))))
        mar = inherited('tblPr/tblCellMar')
        if mar is not None:
            twips = []
            for side in ('top', 'left', 'bottom', 'right'):
                e = mar.find(q(side))
                raw = (e.get(q('w')) or '').strip() if e is not None else ''
                twips.append(int(raw) if raw.isdigit() else None)
            default_lr = int(round(TABLE_CELL_MARGIN_DEFAULT_LR_CM * TWIPS_PER_CM))
            default_tb = int(round(TABLE_CELL_MARGIN_DEFAULT_TB_CM * TWIPS_PER_CM))
            if len(set(twips)) == 1 and twips[0] is not None:
                line.append(f'单元格内边距{round(twips[0] / TWIPS_PER_CM, 2):g}cm')
            elif twips == [default_tb, default_lr, default_tb, default_lr]:
                # Word 的常规默认（左右 0.19、上下 0）：不写就是它，不必写进草稿
                pass
            else:
                # 四边不同值，或只有左右有非默认值：格式文件只有一个四边同值的数，读不出来就要说
                doubt.append(t('extractor.note.table_cell_margin_uneven', ref.lang,
                               name=_style_label(tbl)))
        out.append(' '.join(line))
    else:
        doubt.append(t('extractor.note.table_border_undefined', ref.lang,
                       name=_style_label(tbl)))

    # 表头行样式（firstRow 条件格式）
    if first_row and (first_row[0].find(q('rPr')) is not None
                      or first_row[0].find(q('pPr')) is not None):
        repeats = any(
            tr.find(f'{q("trPr")}/{q("tblHeader")}') is not None
            for tbl in ref.document.iter(q('tbl'))
            for tr in tbl.findall(q('tr'))[:1]
        )
        ref.by_id['__firstrow__'] = first_row[0]
        try:
            head, hd, _ = clauses_for(ref, '__firstrow__')
        except Exception:
            head, hd = [], [t('extractor.note.header_row_failed', ref.lang)]
        out.append('表头：' + ' '.join(head) + (' 跨页重复' if repeats else ''))
        doubt += [t('extractor.note.header_row_prefix', ref.lang, note=d) for d in hd]
        ref.by_id.pop('__firstrow__', None)     # 只在真的塞进去过时才清
    return out, doubt


def body_line_multiple(ref: Ref) -> float:
    """正文的行距**倍数**——把参考文件里的 `linePitch` 反推成「每页 N 行」要用它。

    复用样式读取那一套（不另写一遍 XML 解析），优先级与写入侧
    `template.core.body_line_spacing_multiple` 一致：先「正文」，退回「普通」。
    """
    for canonical in ('正文', '普通'):
        target = STYLE_MAP.get(canonical)
        if not target:
            continue
        sid = target.replace(' ', '').lower()
        if sid not in ref.by_id:
            continue
        cs, _, _ = clauses_for(ref, sid)          # 丢弃 doubt：主流程还会再读一次
        for clause in cs:
            m = re.fullmatch(r'行距(\d+(?:\.\d+)?)倍', clause)
            if m:
                return float(m.group(1))
    return 1.0


def read_page(ref: Ref, line_multiple: float = 1.0) -> tuple:
    out, doubt = [], []
    sect = ref.sect
    if sect is None:
        return out, [t('extractor.note.no_sectpr', ref.lang)]
    if len(ref.all_sects) > 1:
        doubt.append(t('extractor.note.multi_section', ref.lang, count=len(ref.all_sects)))
    paper = None
    top = bottom = left = right = None          # 文档网格要拿它们算版心高，先占位
    sz = sect.find(q('pgSz'))
    if sz is not None and sz.get(q('w')) and sz.get(q('h')):
        cm = (round(int(sz.get(q('w'))) / TWIPS_PER_CM, 2),
              round(int(sz.get(q('h'))) / TWIPS_PER_CM, 2))
        paper = PAPER.get(cm)
        out.append(f'纸张：{paper}' if paper else f'# 纸张：{cm[0]}×{cm[1]}cm（不是 A4/Letter）')
        if not paper:
            doubt.append(t('extractor.note.paper_unsupported', ref.lang,
                           width=cm[0], height=cm[1]))
    mar = sect.find(q('pgMar'))
    if mar is not None:
        def cm_of(name):
            return round(int(mar.get(q(name))) / TWIPS_PER_CM, 2) if mar.get(q(name)) else None
        top, bottom, left, right = (cm_of(x) for x in ('top', 'bottom', 'left', 'right'))
        if None not in (top, bottom, left, right):
            out.append(f'页边距：上{top:g}cm 下{bottom:g}cm 左{left:g}cm 右{right:g}cm')
        for name, label in (('header', '页眉距边界'), ('footer', '页脚距边界')):
            v = cm_of(name)
            if v is None:
                continue
            if v < 0:
                # OOXML 允许负值，格式文件的词表不允许：照写会得到一份生成器拒收的草稿
                doubt.append(t('extractor.note.decor_distance_negative', ref.lang, value=v))
                continue
            out.append(f'{label}：{v:g}cm')   # 显式写 0cm 也要照写：0 是值，不是"没设置"
        # 装订线（pgMar/@w:gutter）
        gut = cm_of('gutter')
        if gut:
            out.append(f'装订线：{gut:g}cm')
    raw_settings = ref.parts.get('word/settings.xml')
    settings_root = etree.fromstring(raw_settings) if raw_settings else None
    if settings_root is not None and _on_off(settings_root.find(q('mirrorMargins'))):
        out.append('对称页边距：开')
    pn = sect.find(q('pgNumType'))
    if pn is not None:
        raw_fmt = pn.get(q('fmt'))
        start = pn.get(q('start'))
        if raw_fmt:
            fmt = PGNUM_FMT.get(raw_fmt)
            if fmt:
                out.append(f'页码：{fmt}' + (f' 起始{start}' if start else ''))
            else:
                doubt.append(t('extractor.note.page_number_format_unknown', ref.lang,
                               value=raw_fmt))
        elif start:
            # Word 对十进制起始页码只写 start、不写 fmt
            out.append(f'页码：{PGNUM_FMT["decimal"]} 起始{start}')
    # 文档网格：`linePitch` 是「每行多少 twips」，本工具的写法是「每页 N 行」，
    # 中间隔着行距倍数那一步补偿——用写入侧同一个函数反推（doc_grid_lines_from_pitch）。
    grid = sect.find(q('docGrid'))
    # `linePitch="0"` 合法（等于不设网格），但字符串 `"0"` 是真值，只判非空会一路走到除法。
    raw_pitch = (grid.get(q('linePitch')) if grid is not None else "") or ""
    try:
        pitch = int(raw_pitch)
    except ValueError:
        pitch = 0
    if pitch > 0:
        page_size = PAGE_SIZE_MAP.get(paper) if paper else None
        if None in (top, bottom, left, right) or page_size is None:
            doubt.append(t('extractor.note.doc_grid_skipped', ref.lang))
        else:
            n = doc_grid_lines_from_pitch(pitch, line_multiple,
                                          page_size, dict(top=top, bottom=bottom,
                                                          left=left, right=right))
            out.append(f'文档网格：每页{n}行')

    lang = ref.eff([ref.doc_defaults] if ref.doc_defaults is not None else [], 'rPr/lang')
    if lang is not None and lang.get(q('eastAsia')):
        out.append(f'校对语言：{lang.get(q("eastAsia"))}')
    if settings_root is not None:
        csc = settings_root.find(q('characterSpacingControl'))
        if csc is not None:
            val = csc.get(q('val'))
            if val in PUNCT_COMPRESSION_CN:
                out.append(f'标点压缩：{PUNCT_COMPRESSION_CN[val]}')
    return out, doubt


_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

_DECOR_LABELS = {
    ("header", "default"): "页眉内容",
    ("header", "even"): "偶数页页眉内容",
    ("header", "first"): "首页页眉内容",
    ("footer", "default"): "页脚内容",
    ("footer", "even"): "偶数页页脚内容",
    ("footer", "first"): "首页页脚内容",
}
# 只有"需人工确认"里的指代跟语言走；草稿正文那几行永远是格式文件的词表写法
_DECOR_LABELS_EN = {
    ("header", "default"): "the default header",
    ("header", "even"): "the even-page header",
    ("header", "first"): "the first-page header",
    ("footer", "default"): "the default footer",
    ("footer", "even"): "the even-page footer",
    ("footer", "first"): "the first-page footer",
}


def _document_rels(ref: Ref) -> dict:
    """rId → word/ 下的部件名。"""
    raw = ref.parts.get("word/_rels/document.xml.rels")
    if not raw:
        return {}
    out = {}
    for rel in etree.fromstring(raw):
        target = (rel.get("Target") or "").lstrip("/")
        out[rel.get("Id")] = target if target.startswith("word/") else f"word/{target}"
    return out


def _decor_parts(ref: Ref) -> tuple[dict, bool]:
    """(header|footer, default|even|first) → 部件名，以及「各节写的不一样」的标记。

    **按 sectPr 里的引用解析，不按部件名猜**：多节模板里每节可能各有自己的页眉，
    `header1/2/3.xml` 只是打包顺序，把三个章名当成默认/偶数页/首页会张冠李戴。
    从最后一节往回找，与 Word 的「沿用上一节」同一条链；找到即止。
    """
    rels = _document_rels(ref)
    found: dict = {}
    conflicting = False
    for sect in reversed(ref.all_sects or []):
        for tag, kind in (("headerReference", "header"), ("footerReference", "footer")):
            for el in sect.findall(q(tag)):
                key = (kind, el.get(q("type")) or "default")
                part = rels.get(el.get(f"{{{_R_NS}}}id"))
                if not part or part not in ref.parts:
                    continue
                if key in found:
                    conflicting = conflicting or found[key] != part
                else:
                    found[key] = part
    return found, conflicting


def read_decor(ref: Ref) -> tuple:
    """页眉/页脚内容 → 页眉内容：… 等行（含 {页码} {总页数} {样式标题:X} 三种域）"""
    out, doubt = [], []
    parts, conflicting = _decor_parts(ref)
    for (kind, which), name in _DECOR_LABELS.items():
        raw = ref.parts.get(parts.get((kind, which), ""))
        if not raw:
            continue
        root = etree.fromstring(raw)
        # 同一段里相邻 run 直接相连；换段、制表、显式换行才是分隔。把所有
        # `<w:t>` 一律用空格串起来会凭空改原文，把整份 XML 直接拼起来又会把
        # 两段文字黏成一个词——先按可见边界分组，组内原样连接，组间补一个空格。
        groups: list[str] = []
        current: list[str] = []
        field_stack: list[dict] = []
        unsupported: set[str] = set()

        def flush() -> None:
            if not current:
                return
            text = ''.join(current).strip()
            current.clear()
            if text:
                groups.append(text)

        def boundary() -> None:
            if field_stack:
                # 不支持域的缓存结果里若有 Tab/换行，同样只留下一个分隔。
                frame = field_stack[-1]
                if frame['state'] == 'result':
                    frame['result'].append(' ')
            else:
                flush()

        drawings = 0
        for el in root.iter():
            tag = el.tag
            if tag == q('p'):
                boundary()
            elif tag in (q('br'), q('cr'), q('tab')):
                boundary()
            elif tag == q('fldChar'):
                kind_ = el.get(q('fldCharType'))
                if kind_ == 'begin':
                    field_stack.append({'instr': [], 'state': 'instr', 'result': []})
                elif kind_ == 'separate' and field_stack:
                    field_stack[-1]['state'] = 'result'
                elif kind_ == 'end' and field_stack:
                    frame = field_stack.pop()
                    instr = ''.join(frame['instr']).strip()
                    token = _decor_field(instr)
                    parent = field_stack[-1] if field_stack else None
                    if token:
                        # 只收最外层域的写法定本；嵌套域若在缓存结果里，按可见文本处理。
                        target = current if parent is None else parent['result']
                        target.append(token)
                    else:
                        if instr:
                            unsupported.add(instr)
                        # 未知域不能把缓存结果也一起丢掉。静态保留至少忠实于参考
                        # 文件当前显示的内容，再由 doubt 提醒它不会自动更新。
                        visible = ''.join(frame['result'])
                        if visible:
                            target = current if parent is None else parent['result']
                            target.append(visible)
            elif tag == q('instrText') and el.text:
                # 一个域指令常被 Word 按格式边界拆成多个 instrText。必须拼完整
                # 再判断，不能拿第一段 ` STYLEREF  "` 当整条指令。
                if field_stack and field_stack[-1]['state'] == 'instr':
                    field_stack[-1]['instr'].append(el.text)
            elif tag == q('t') and el.text:
                if field_stack:
                    # 缓存结果先收在域帧里：已知域稍后丢弃并改用动态标记，未知域再保留。
                    if field_stack[-1]['state'] == 'result':
                        field_stack[-1]['result'].append(el.text)
                elif not _inside_simple_field(el):
                    current.append(el.text)
            elif tag == q('fldSimple'):
                instr = (el.get(q('instr')) or '').strip()
                token = _decor_field(instr)
                if token:
                    target = (field_stack[-1]['result'] if field_stack
                              and field_stack[-1]['state'] == 'result' else current)
                    target.append(token)
                else:
                    if instr:
                        unsupported.add(instr)
                    visible = ''.join(t.text or '' for t in el.iter(q('t')))
                    if field_stack:
                        if field_stack[-1]['state'] == 'result':
                            field_stack[-1]['result'].append(visible)
                    elif visible:
                        current.append(visible)
            elif tag in (q('drawing'), q('pict'), q('object')):
                drawings += 1          # 学校 logo、页眉横线常在这里：读不出也表达不了
        flush()
        content = ' '.join(groups).strip()
        if content:
            out.append(f'{name}：{content}')
        if drawings:
            where = _DECOR_LABELS_EN[(kind, which)] if ref.lang == 'en' else name
            doubt.append(t('extractor.note.decor_drawing', ref.lang,
                           where=where, count=drawings))
        for instr in sorted(unsupported):
            where = _DECOR_LABELS_EN[(kind, which)] if ref.lang == 'en' else name
            doubt.append(t('extractor.note.decor_unsupported_field', ref.lang,
                           where=where, field=instr))
    if conflicting:
        doubt.append(t("extractor.note.sections_differ", ref.lang))
    return out, doubt


def _decor_field(instr: str) -> str | None:
    """页眉/页脚域指令 → 草稿域写法；只认整词，不把 `SECTIONPAGES` 当成 `PAGE`。"""
    text = instr.strip()
    head = text.split(None, 1)[0].upper() if text else ''
    if head == 'NUMPAGES':
        return '{总页数}'
    if head == 'STYLEREF':
        rest = text[len(head):].strip()
        if rest.startswith('"'):
            end = rest.find('"', 1)
            arg = rest[1:end] if end >= 0 else rest[1:]
        else:
            # Word 也写不带引号的 STYLEREF 主题 / STYLEREF 1；旧实现只拆引号，
            # 真实中文模板因此读成 {样式标题:}。取首个参数即可，后面的开关不要。
            arg = rest.split(None, 1)[0] if rest else ''
        return '{样式标题:' + arg + '}' if arg else None
    if head == 'PAGE':
        return '{页码}'
    return None


def _inside_simple_field(el) -> bool:
    """这个节点是不是落在 `<w:fldSimple>` 里面——那种域没有 fldChar，缓存结果直接挂在里面。"""
    node = el.getparent()
    while node is not None:
        if node.tag == q('fldSimple'):
            return True
        node = node.getparent()
    return False


def _auto_lang(docx: Path) -> str:
    """`--lang auto` 时按**参考文件**判语种：校对语言是 zh-* 或用的是中日韩字体就算中文。

    这里没有稿件正文可数汉字，只能看参考 docx 自己留下的痕迹。
    """
    try:
        probe = Ref(docx)
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return 'zh'
    lang_el = probe.eff([probe.doc_defaults] if probe.doc_defaults is not None else [],
                        'rPr/lang')
    east = lang_el.get(q('eastAsia')) if lang_el is not None else None
    if east:
        return 'zh' if east.lower().startswith('zh') else 'en'
    fonts = {f.get(q('eastAsia')) for f in probe.styles.iter(q('rFonts'))}
    return 'zh' if any(is_cjk_font(f) for f in fonts if f) else 'en'


def build_parser(lang: str = 'zh') -> argparse.ArgumentParser:
    """命令行参数。单独成函数，测试才能拿它核对手册里的示例是否还写得对。"""
    ap = argparse.ArgumentParser(description=t('extractor.cli.description', lang))
    ap.add_argument('docx', help=t('extractor.cli.docx', lang))
    ap.add_argument('-o', '--output', help=t('extractor.cli.output', lang))
    ap.add_argument('--lang', default='auto', help=t('extractor.cli.lang', lang))
    return ap


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    # 帮助文本要先按 `--lang`（或参考文件的语种）选好：参数表是解析时才建的，
    # 解析前不预扫一遍，`--lang en --help` 仍然给一份中文帮助。
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument('docx', nargs='?')
    pre.add_argument('--lang', default='auto')
    known, _ = pre.parse_known_args(argv)
    if known.lang in ('zh', 'en'):
        help_lang = known.lang
    elif known.docx and Path(known.docx).is_file():
        help_lang = _auto_lang(Path(known.docx))
    else:
        help_lang = 'zh'
    ap = build_parser(help_lang)
    args = ap.parse_args(argv)

    lang = args.lang if args.lang in ('zh', 'en') else _auto_lang(Path(args.docx))
    try:
        ref = Ref(Path(args.docx), lang)
    except ValueError as exc:      # 不是 .docx / 没有样式表：一句话说清楚，别甩 traceback
        print(f'❌ {exc}', file=sys.stderr)
        return 1
    text, styled, notes = _build_draft(ref, lang)

    if args.output:
        out = Path(args.output)
        if out.resolve() == Path(args.docx).resolve():
            print(t('extractor.output_is_input', lang, path=out), file=sys.stderr)
            return 1
        try:
            _write_text_atomic(out, text)
        except OSError as exc:
            print(t('extractor.write_failed', lang, path=out, err=exc), file=sys.stderr)
            return 1
        print(t('extractor.draft_written', lang, path=args.output, styled=styled, notes=notes))
    else:
        print(text, end='')
    return 0


def _write_text_atomic(path: Path, text: str) -> None:
    """先写同目录临时文件再替换：中途失败不留半份草稿。"""
    import os
    import tempfile

    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(name, path)
    except Exception:
        try:
            os.unlink(name)
        except OSError:
            pass
        raise


def _build_draft(ref: Ref, lang: str) -> tuple[str, int, int]:
    """参考文件 → 草稿全文与两项计数 (已写出样式数, 需确认项数)。

    CLI 与库调用共用这一份，不另写第二遍。
    """
    # 草稿的样式名按**参考文件的语种**出，与对应预设一致（zh-academic 写「正文」，
    # en-nature 写 Body Text）；两套写法都取自词表的规范映射，不在这里另立一份。
    primary, fallback = (STYLE_EN, STYLE_CN) if lang == 'en' else (STYLE_CN, STYLE_EN)
    word_to_cn: dict[str, str] = {}
    for table in (fallback, primary):
        for word, name in table.items():
            word_to_cn[word.replace(' ', '').lower()] = name
    lines = [t('extractor.draft.title', lang),
             t('extractor.draft.source', lang, name=ref.path.name)]
    if lang == 'en':
        # 字段名始终是中文词表（格式文件的正典写法），消息与样式名才跟着语种走。
        # 不说这一句，英文用户会以为草稿读坏了。
        lines.append(t('extractor.draft.vocabulary_note', lang))
    decor_lines, decor_doubt = read_decor(ref)
    for part in (read_page(ref, body_line_multiple(ref)), read_table(ref),
                 (decor_lines, decor_doubt), read_limitations(ref)):
        lines += part[0]
        ref.notes += part[1]
    has_heading_styleref = any('{样式标题:heading' in line.lower() for line in decor_lines)

    required_cn = set(REQUIRED_STYLES.values())
    emitted: list[tuple[str, str, str, list[str]]] = []
    skipped = []
    for sid_norm, cn in word_to_cn.items():
        if sid_norm not in ref.by_id:
            continue
        canonical = STYLE_MAP.get(cn, cn)
        # pure_modern_base.docx 自带空壳 TOCHeading（仅 basedOn Normal、无自有属性）；
        # 非目录模板若原样发出孤立的「目录标题」，不仅误判「已声明目录」还会因缺 TOC1–3 无法重生模板。
        if (
            canonical == 'TOC Heading'
            and not any(s in ref.by_id for s in ('toc1', 'toc2', 'toc3', 'toc4', 'toc5'))
            and ref.by_id[sid_norm].find(q('pPr')) is None
            and ref.by_id[sid_norm].find(q('rPr')) is None
        ):
            skipped.append(cn)
            continue
        cs, doubt, defined = clauses_for(ref, sid_norm)
        if not defined and cn not in required_cn:
            # 参考文件没给这条样式定义属性 → 整条跳过。硬凑一份"字体=?"的行去生成模板，
            # 只会得到一份必填校验不过、或格式凭空的草稿。
            # 它带的边框、底纹这类"表达不了"的东西归 `read_limitations()` 汇总，不在这里报：
            # 这里能把 `doubt` 放出来的只有行距/制表位/对齐，而这几条对一条已经跳过的样式
            # 没有意义（下面那句"这些样式已跳过"已经说完了）。
            skipped.append(cn)
            continue
        emitted.append((canonical, cn, sid_norm, cs))
        colon = ': ' if lang == 'en' else '：'
        ref.notes += [f'{cn}{colon}{d}' for d in doubt]

    emitted_canonical = {canonical for canonical, _, _, _ in emitted}
    has_toc = any(s in emitted_canonical for s in TOC_ALL_STYLES)
    meta = read_header_styles_meta(ref.parts)
    styled = []
    for canonical, cn, sid_norm, cs in emitted:
        if canonical in _LINKED_SECTION_TITLES:
            ol = ref.eff(ref.chain(sid_norm), 'pPr/outlineLvl')
            ol_val = ol.get(q('val')) if ol is not None else None
            in_toc = ol_val in ('0', '1', '2', '3', '4', '5', '6', '7', '8')
            if has_toc or in_toc:
                cs.append('加入目录' if in_toc else '不入目录')
            if meta is not None:
                if canonical in meta and (in_toc or not has_toc):
                    cs.append('加入页眉')
                elif has_heading_styleref:
                    cs.append('不入页眉')
            elif has_heading_styleref:
                cs.append('不入页眉')
                ref.notes.append(t('extractor.note.header_inclusion_unverified', ref.lang, name=cn))
        lines.append(f'{cn}：' + ' '.join(cs))
        styled.append(cn)
    if not styled:
        ref.notes.insert(0, t("extractor.note.no_styles", ref.lang))
    if len(ref.all_sects) > 1:
        ref.notes.append(t("extractor.note.section_roles", ref.lang,
                           count=len(ref.all_sects)))
    if skipped:
        ref.notes.append(t('extractor.note.styles_skipped', ref.lang,
                           names=join_terms(skipped, ref.lang)))
    used = {(st.get(q('val')) or '').replace(' ', '').lower()
            for st in ref.document.iter(q('pStyle'))}
    # 一个样式在 `by_id` 里可能有好几个键（ID、名称、别名），认出一个就算认出来了。
    mapped = {id(ref.by_id[sid]) for sid in word_to_cn if sid in ref.by_id}
    leftover = sorted(k for k in ref.by_id
                      if k in used and k not in word_to_cn and not k.startswith('_')
                      and id(ref.by_id[k]) not in mapped)
    if leftover:
        ref.notes.append(t('extractor.note.styles_unmapped', ref.lang,
                           names=join_terms(sorted(leftover), ref.lang)))

    if ref.notes:
        lines += ['', f'# ── {t("extractor.notes_header", lang)} ──'] + [f'# {n}' for n in ref.notes]
    return '\n'.join(lines) + '\n', len(styled), len(ref.notes)


def extract_spec_from_docx(
    docx_path: Path | str, output_path: Optional[Path | str] = None, lang: str = "zh"
) -> str:
    """从给定的 docx 模板反推单行 format.txt 草稿。``lang`` 只管消息，草稿正文用中文词表。"""
    ref = Ref(Path(docx_path), lang)
    text, _, _ = _build_draft(ref, lang)
    if output_path:
        out = Path(output_path)
        if out.resolve() == Path(docx_path).resolve():
            raise ValueError(t('extractor.output_is_input', lang, path=out))
        _write_text_atomic(out, text)
    return text


if __name__ == '__main__':
    sys.exit(main())
