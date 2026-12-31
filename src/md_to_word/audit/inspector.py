#!/usr/bin/env python3
"""导出后抽查：拿**产物 docx** 与格式要求文件逐条对账。

只查"XML 里的确定值"——字体、字号、加粗、倾斜、纸张、页边距、页码格式与起始、
奇偶页开关、首页留白。这些正是**实际出过问题**的地方（例如要求"不加粗"而产物
是加粗：样式属性写进去没生效，链路上不报任何错）。

**不查**：域展开后的样子、奇偶页实际版式、页眉双线粗细、表格跨页断行、图是否
压扁——这些只有真正渲染成 PDF 才看得出来，交给人工/渲染核对。

用法:
  python3 -m md_to_word.audit.inspector <产物.docx> --format <格式要求.txt> [--quiet]
退出码: 0=全部对上 / 1=有对不上的（逐条打印）/ 2=用法或读取错误
"""

from __future__ import annotations
import argparse
import sys
import zipfile
from pathlib import Path

from lxml import etree

from md_to_word.utils.xml import parse_xml

from md_to_word.spec.models import MinLineSpacing, TemplateSpec
from md_to_word.template.core import (
    BOTTOM_BORDER_STYLE, _pt_to_border_sz, doc_grid_pitch, page_size_twips,
    resolve_punctuation_compression,
)
from md_to_word.template.decor import read_header_styles_meta
from md_to_word.template.tables import (
    TABLE_BORDER_SIDES, TABLE_DEFAULT_WIDTHS, cell_margin_twips, table_border_widths,
)

from md_to_word.config import looks_chinese
from md_to_word.spec.constants import (
    ALIGN_ENUM_VAL, ROW_NAME_EN, is_cjk_font,
)
from md_to_word.spec.parser import parse_format
from md_to_word.i18n import style_name, t
from md_to_word.utils.textio import TextDecodeError, read_text_file

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'

# 纸张与对齐表都从生成器 import：同一件事不写两份——写两份，改一处就会漏另一处。



EQUATION_TABLE_CAPTION = "md2word-equation"


def _is_equation_table(tbl) -> bool:
    """编排用的三栏公式表不是内容表格，不能按三线表/表头重复去核对。"""
    cap = tbl.find(f"{W}tblPr/{W}tblCaption")
    return cap is not None and cap.get(W + "val") == EQUATION_TABLE_CAPTION


def _tbl_cond(styles: dict, cond: str):
    """Table 样式里的 w:tblStylePr[type=cond]（表头行条件格式）。"""
    tbl = styles.get('table')
    if tbl is None:
        return None
    for sp in tbl.findall(W + 'tblStylePr'):
        if sp.get(W + 'type') == cond:
            return sp
    return None


def _styles_by_name(z: zipfile.ZipFile) -> dict:
    """产物 styles.xml → {名字小写: <w:style>}，同时按 styleId 索引。

    两个都要：查样式用 w:name（小写——底模里是 `heading 1`，而要求文件写
    `Heading 1`，大小写敏感会全部查不到）；沿 basedOn 链上溯用的是 styleId。
    """
    root = parse_xml(z.read('word/styles.xml'))
    out = {}
    for s in root.iter(W + 'style'):
        sid = s.get(W + 'styleId')
        if sid:
            out[sid.lower()] = s
        for n in s.findall(W + 'name'):
            v = n.get(W + 'val')
            if v:
                out[v.lower()] = s
    return out


def _walk(styles: dict, name: str):
    """沿 basedOn 链自下而上产出样式元素（先自身，再父级，防环）；表头行产出 firstRow 条件格式。"""
    if name == '表头':
        fr = _tbl_cond(styles, 'firstRow')
        if fr is not None:
            yield fr
        return
    seen = set()
    cur = styles.get((name or '').lower())
    while cur is not None:
        sid = (cur.get(W + 'styleId') or '').lower()
        if sid in seen:
            break
        seen.add(sid)
        yield cur
        based = cur.find(W + 'basedOn')
        cur = styles.get((based.get(W + 'val') or '').lower()) if based is not None else None


def _first(elements, getter):
    """沿链取第一个"有值"的属性。None 表示整条链都没写。"""
    for el in elements:
        v = getter(el)
        if v is not None:
            return v
    return None


# OOXML 的开关值：val 缺省、1、true、on 都是开；0、false、off 是关
_OFF_VALUES = {'0', 'false', 'off'}


def _effective(styles: dict, name: str, tag: str):
    """rPr 下某属性的有效值：'on' / '0' / 具体值 / None(整条链都没写)。

    必须上溯：属性没写不等于"关"——它继承 basedOn。例如 Table Caption 若继承
    底模的 caption（自带加粗），不写 b 的实际效果就是**加粗**。把"没写"一律当成
    "对不上"会刷出一堆误报（实测 37 条里只有 2 条是真的）；一律当成"没事"又会
    漏掉真正继承来的加粗。
    """
    def g(el):
        rpr = el.find(W + 'rPr')
        if rpr is None:
            return None
        e = rpr.find(W + tag)
        if e is None:
            return None
        return e.get(W + 'val') or 'on'
    return _first(_walk(styles, name), g)


def _is_on(styles: dict, name: str, tag: str) -> bool:
    """属性的有效开关状态。整条链都没写 = 关（OOXML 里 b/i 的默认值就是关）。

    注意 val 的写法不止一种：`<w:b/>`（缺省）、`val="1"`、`val="true"` 都是**开**。
    只认 'on' 会把 val="1" 误判成关——真实 docx 里这种写法很常见。
    """
    v = _effective(styles, name, tag)
    return v is not None and v not in _OFF_VALUES


def _pattr(styles: dict, name: str, tag: str, attr: str):
    """pPr 下某元素某属性的有效值（行距/段前段后/缩进/对齐都走这里）。

    `attr` 传**已带命名空间**的属性名（`W + 'val'`），这里不再补——补了就是
    `{ns}{ns}val`，查什么都是 None。
    """
    def g(el):
        ppr = el.find(W + 'pPr')
        if ppr is None:
            return None
        e = ppr.find(W + tag)
        return e.get(attr) if e is not None else None
    return _first(_walk(styles, name), g)


def _element_on(el) -> bool:
    """开关型元素**真的**开着吗。

    只看「元素在不在」会把 `val="0"` 判成开：`<w:keepNext w:val="0"/>` 与
    `<w:keepNext/>` 是两回事，前者是**明确关掉**——从 basedOn 继承来一个关掉的开关，
    正是这种写法最常见的来源。同一个文件里 `_is_on` / `_effective` 早就按三种 val
    写法判断了，这两条判据得用同一套。
    """
    if el is None:
        return False
    return (el.get(W + 'val') or 'on') not in _OFF_VALUES


def _pelement(styles: dict, name: str, tag: str):
    """pPr 下某元素的**有效元素**（沿 basedOn 上溯）；None = 整条链都没写。

    与 `_pattr` 同理，只是要的是元素本身（制表位、边框要读元素内部的子节点）：
    本样式没写不等于没有——继承来的制表位/边框会被直接 find 误报成"产物缺少"。
    """
    def g(el):
        ppr = el.find(W + 'pPr')
        return ppr.find(W + tag) if ppr is not None else None
    return _first(_walk(styles, name), g)


def _rfonts(styles: dict, name: str) -> tuple:
    """rFonts 的 (eastAsia, ascii) 有效值，没写的一侧为 None。"""
    def g(el):
        rpr = el.find(W + 'rPr')
        f = rpr.find(W + 'rFonts') if rpr is not None else None
        if f is None:
            return None
        return (f.get(W + 'eastAsia'), f.get(W + 'ascii'))
    val = _first(_walk(styles, name), lambda el: g(el))
    return val or (None, None)


def audit(
    docx: Path, fmt_path: Path, lang: str = "zh", *, spec: TemplateSpec | None = None,
) -> list:
    """返回不符项列表，每项 (类别, 说明)。空列表 = 全部对上。

    `lang` 决定类别与说明的语言（中文/英文）；判据与阈值与语言无关。
    流水线传入本次构建已经解析的 `spec`，避免对账阶段重读可能已被改写的格式文件。
    """
    problems = []
    if spec is None:
        fmt_text, _ = read_text_file(fmt_path)
        spec = parse_format(fmt_text, lang=lang)
    with zipfile.ZipFile(docx) as z:
        return _audit_open_zip(z, spec, lang)


def _audit_open_zip(z: zipfile.ZipFile, spec, lang: str):
    problems = []
    styles = _styles_by_name(z)

    # ── 1. 样式（含表头行 firstRow 条件格式）：字体 / 字号 / 加粗 / 倾斜 / 段落属性 ──
    targets = list(spec.styles) + ([spec.table_header] if spec.table_header else [])
    for r in targets:
        name = r['style_name']
        # 回显名与查找名分开：`表头` 是这一行的内部名（没有对应的 Word 样式名），
        # 英文稿要回显 `Table Header`；其余样式名本身就是正典名，原样用。
        shown = ROW_NAME_EN.get(name, name) if lang == 'en' else name
        st = _tbl_cond(styles, 'firstRow') if name in ('表头', 'Table Header') else styles.get(name.lower())
        if st is None:
            problems.append((t('audit.cat.style', lang),
                             t('audit.msg.style_missing', lang, name=shown)))
            continue

        want_fonts = r.get('font_name') or []
        east, ascii_ = _rfonts(styles, name)
        if want_fonts:
            got = [x for x in (east, ascii_) if x]
            # 中文字体落 eastAsia、西文落 ascii；单字体时两者相同
            for f in want_fonts:
                if f not in got:
                    problems.append((t('audit.cat.font', lang),
                                     t('audit.msg.font', lang, name=shown, want=f, got=got)))

        if r.get('font_size'):
            want_sz = str(int(round(r['font_size'].pt * 2)))
            # 字号要沿 basedOn 上溯：从学校模板反推出的 format.txt 常把字号写在父样式上，
            # 直读本样式会把完全合规的产物报成「产物 None」并据此拒绝交付。
            got_sz = _effective(styles, name, 'sz')
            if got_sz != want_sz:
                problems.append((t('audit.cat.font_size', lang),
                                 t('audit.msg.font_size', lang, name=shown, want=want_sz, got=got_sz)))

        if r.get('color'):
            got_c = _effective(styles, name, 'color')
            if (got_c or '').upper() != r['color'].upper():
                problems.append((t('audit.cat.color', lang),
                                 t('audit.msg.color', lang, name=shown,
                                   want=r['color'], got=got_c)))

        want_b, want_i = r.get('bold'), r.get('italic')
        on_b, on_i = _is_on(styles, name, 'b'), _is_on(styles, name, 'i')
        src_b, src_i = _effective(styles, name, 'b'), _effective(styles, name, 'i')
        if want_b is True and not on_b:
            problems.append((t('audit.cat.bold', lang),
                             t('audit.msg.bold_missing', lang, name=shown, src=src_b)))
        if want_b is False and on_b:
            problems.append((t('audit.cat.bold', lang),
                             t('audit.msg.bold_extra', lang, name=shown, src=src_b)))
        if want_i is True and not on_i:
            problems.append((t('audit.cat.italic', lang),
                             t('audit.msg.italic_missing', lang, name=shown, src=src_i)))
        if want_i is False and on_i:
            problems.append((t('audit.cat.italic', lang),
                             t('audit.msg.italic_extra', lang, name=shown, src=src_i)))

        # 对齐：要求文件写中/英文，OOXML 落 jc 的英文值
        if r.get('alignment') is not None:
            want_jc = ALIGN_ENUM_VAL.get(r['alignment'])
            got_jc = _pattr(styles, name, 'jc', W + 'val')
            if want_jc and got_jc != want_jc:
                problems.append((t('audit.cat.alignment', lang),
                                 t('audit.msg.alignment', lang, name=shown,
                                   want=want_jc, got=got_jc)))

        # 行距：倍数落 line=倍数*240/auto；磅值落 line=pt*20/exact；最小值落 line=pt*20/atLeast
        if r.get('line_spacing') is not None:
            ls = r['line_spacing']
            if isinstance(ls, MinLineSpacing):
                want_line, want_rule = str(int(round(ls.pt * 20))), 'atLeast'
            elif hasattr(ls, 'pt'):
                want_line, want_rule = str(int(round(ls.pt * 20))), 'exact'
            else:
                want_line, want_rule = str(int(round(float(ls) * 240))), 'auto'
            got_line = _pattr(styles, name, 'spacing', W + 'line')
            got_rule = _pattr(styles, name, 'spacing', W + 'lineRule')
            if got_line != want_line or (got_rule or 'auto') != want_rule:
                problems.append((t('audit.cat.line_spacing', lang),
                                 t('audit.msg.line_spacing', lang, name=shown,
                                   want_line=want_line, want_rule=want_rule,
                                   got_line=got_line, got_rule=got_rule)))

        # 段前 / 段后（pt → twips = pt*20）
        for key, attr in (('space_before', W + 'before'),
                          ('space_after', W + 'after')):
            if key in r and hasattr(r[key], 'pt'):
                want_sb = str(int(round(r[key].pt * 20)))
                got_sb = _pattr(styles, name, 'spacing', attr)
                if got_sb != want_sb:
                    label = t(f'audit.cat.{key}', lang)
                    problems.append((label, t('audit.msg.twips', lang, name=shown,
                                               want=want_sb, got=got_sb)))

        # 缩进：中文字符单位落 firstLineChars/hangingChars（值=字符数*100）；
        # 英寸/磅绝对单位落 firstLine/hanging（值=pt*20 twips）
        if r.get('indent') is not None and r.get('indent_unit') == 'chars':
            itype = r.get('indent_type')
            if itype == 'first_line':
                want_ind = str(int(r['indent'] * 100))
                got_ind = _pattr(styles, name, 'ind', W + 'firstLineChars')
                if got_ind != want_ind:
                    problems.append((t('audit.cat.indent', lang),
                                     t('audit.msg.first_line_chars', lang, name=shown,
                                       indent=r['indent'], got=got_ind)))
            elif itype == 'hanging':
                want_ind = str(int(r['indent'] * 100))
                got_ind = _pattr(styles, name, 'ind', W + 'hangingChars')
                if got_ind != want_ind:
                    problems.append((t('audit.cat.indent', lang),
                                     t('audit.msg.hanging_chars', lang, name=shown,
                                       indent=r['indent'], got=got_ind)))
        elif r.get('indent') is not None and r.get('indent_unit') == 'pt':
            want_ind = str(int(round(r['indent'] * 20)))
            itype = r.get('indent_type')
            if itype == 'first_line':
                got_ind = _pattr(styles, name, 'ind', W + 'firstLine')
                if got_ind != want_ind:
                    problems.append((t('audit.cat.indent', lang),
                                     t('audit.msg.first_line_pt', lang, name=shown,
                                       indent=r['indent'], want=want_ind, got=got_ind)))
            elif itype == 'hanging':
                got_ind = _pattr(styles, name, 'ind', W + 'hanging')
                if got_ind != want_ind:
                    problems.append((t('audit.cat.indent', lang),
                                     t('audit.msg.hanging_pt', lang, name=shown,
                                       indent=r['indent'], want=want_ind, got=got_ind)))

        # 左缩进（目录条目逐级右移）：leftChars = 字符数 * 100
        if r.get('left_indent_chars') is not None:
            want_lc = str(int(r['left_indent_chars'] * 100))
            got_lc = _pattr(styles, name, 'ind', W + 'leftChars')
            if got_lc != want_lc:
                problems.append((t('audit.cat.indent', lang),
                                 t('audit.msg.left_indent', lang, name=shown,
                                   indent=r['left_indent_chars'], got=got_lc)))

        # 点线制表位（目录条目页码右对齐引导线）
        if r.get('dot_leader_tab'):
            tabs = _pelement(styles, name, 'tabs')
            has_dot = any(t.get(W + 'leader') == 'dot' and t.get(W + 'val') == 'right'
                          for t in (tabs.findall(W + 'tab') if tabs is not None else ()))
            if not has_dot:
                problems.append((t('audit.cat.tabs', lang),
                                 t('audit.msg.dot_leader', lang, name=shown)))

        # 目录纳入状态（join_toc=True → outlineLvl 0–8；join_toc=False / no-toc → 9 或无）
        if 'join_toc' in r:
            got_ol = _pattr(styles, name, 'outlineLvl', W + 'val')
            in_toc = got_ol in ('0', '1', '2', '3', '4', '5', '6', '7', '8')
            if r['join_toc'] and not in_toc:
                problems.append((t('audit.cat.toc', lang),
                                 t('audit.msg.join_toc', lang, name=shown, got=got_ol)))
            elif not r['join_toc'] and in_toc:
                problems.append((t('audit.cat.toc', lang),
                                 t('audit.msg.no_toc', lang, name=shown, got=got_ol)))

        # 与下段同页（keepNext）：题注跟表、目录标题跟条目——不写就随底模继承定，静默
        if r.get('keep_next') and not _element_on(_pelement(styles, name, 'keepNext')):
            problems.append((t('audit.cat.keep_next', lang),
                             t('audit.msg.keep_next', lang, name=shown)))

        # 段落下边框（如页眉下双线、或显式声明无边框）
        if r.get('bottom_border') in BOTTOM_BORDER_STYLE:
            want_bdr = BOTTOM_BORDER_STYLE[r['bottom_border']]
            pbdr = _pelement(styles, name, 'pBdr')
            bot = pbdr.find(W + 'bottom') if pbdr is not None else None
            got_bdr = bot.get(W + 'val') if bot is not None else None
            if got_bdr != want_bdr:
                problems.append((t('audit.cat.border', lang),
                                 t('audit.msg.bottom_border', lang, name=shown,
                                   want=want_bdr, got=got_bdr)))
            elif r.get('border_width_pt') is not None:
                want_sz = _pt_to_border_sz(r['border_width_pt'])
                got_sz = bot.get(W + 'sz') if bot is not None else None
                if got_sz != want_sz:
                    problems.append((t('audit.cat.border', lang),
                                     t('audit.msg.border_width', lang, name=shown,
                                       pt=r['border_width_pt'], want=want_sz, got=got_sz)))
        elif r.get('no_border') or r.get('bottom_border') == 'none':
            pbdr = _pelement(styles, name, 'pBdr')
            bot = pbdr.find(W + 'bottom') if pbdr is not None else None
            if bot is not None and bot.get(W + 'val') not in (None, 'none', 'nil'):
                problems.append((t('audit.cat.border', lang),
                                 t('audit.msg.no_border_residue', lang, name=shown,
                                   got=bot.get(W + 'val'))))

        # 西文字体（全局默认 `西文字体：X`）：**自己没指定西文的样式**，西文槽应落它。
        # 判定与写入侧的 split_fonts 同一把尺子（is_cjk_font）。
        if spec.default_latin and r.get('font_name') is not None:
            names = r['font_name']
            if not any(not is_cjk_font(f) for f in names):
                got_ascii = _rfonts(styles, name)[1]
                if got_ascii != spec.default_latin:
                    problems.append((t('audit.cat.latin_font', lang),
                                     t('audit.msg.latin_font', lang, name=shown,
                                       want=spec.default_latin, got=got_ascii)))

        # 字符间距（`字距<N>磅`）：rPr/spacing 的 val 是二十分之一磅
        if r.get('char_spacing_pt') is not None:
            want_v = str(int(round(r['char_spacing_pt'] * 20)))
            # 同上：字符间距也可能是继承来的
            got_v = _effective(styles, name, 'spacing')
            if got_v != want_v:
                problems.append((t('audit.cat.char_spacing', lang),
                                 t('audit.msg.char_spacing', lang, name=shown,
                                   pt=r['char_spacing_pt'], want=want_v, got=got_v)))

        # 换行与分页的三个复选框：keepLines / pageBreakBefore / widowControl
        # （「与下段同页」keepNext 在上一段单独查）
        for key, tag in (('keep_lines', 'keepLines'),
                         ('page_break_before', 'pageBreakBefore')):
            if r.get(key) and not _element_on(_pelement(styles, name, tag)):
                label = t(f'audit.cat.{key}', lang)
                problems.append((label, t('audit.msg.para_flag', lang, name=shown,
                                          label=label, tag=tag)))
        if r.get('widow_control') is not None:
            # OOXML 里 widowControl **缺省为开**，故"要求开、产物没写"是合规的；
            # 反过来"要求关、产物没写"等于没关，得报。
            got_wc = _pattr(styles, name, 'widowControl', W + 'val')
            is_on = got_wc not in _OFF_VALUES      # None 也算开（缺省）
            if is_on != bool(r['widow_control']):
                problems.append((t('audit.cat.widow_control', lang), t(
                    'audit.msg.widow_control', lang, name=shown,
                    flag=t('audit.flag.on' if r['widow_control'] else 'audit.flag.off', lang),
                    val=1 if r['widow_control'] else 0,
                    got=got_wc or t('audit.flag.default_on', lang))))

    # ── 1b. 校对语言：写了 zh-CN 而产物仍是 en-US 时，Word 拿英文校对器查中文 ──
    if spec.proofing_lang:
        st_root = parse_xml(z.read('word/styles.xml'))
        lang_el = (
            st_root.find(f'{W}docDefaults/{W}rPrDefault/{W}rPr/{W}lang')
            if st_root is not None else None
        )
        got = lang_el.get(W + 'eastAsia') if lang_el is not None else None
        if got != spec.proofing_lang:
            problems.append((t('audit.cat.proofing_lang', lang),
                             t('audit.msg.proofing_lang', lang,
                               want=spec.proofing_lang, got=got)))

    # ── 2. 页面：纸张 / 页边距 ──
    doc = parse_xml(z.read('word/document.xml'))
    # 取 **body 末尾那个** sectPr，不是文档里第一个：要求文件里的纸张/页边距/页码描述的是
    # 正文节（参考模板给的那套）。正文里用 {{< section >}} 分出来的节另带自己的 sectPr，
    # 出现在它之前，按"第一个"取就会拿前置节的页码去对正文的要求。
    body = doc.find(W + 'body')
    sect = body.find(W + 'sectPr') if body is not None else None
    if sect is not None:
        pgsz = sect.find(W + 'pgSz')
        if pgsz is not None:
            got = (int(pgsz.get(W + 'w') or 0), int(pgsz.get(W + 'h') or 0))
            want = page_size_twips(spec.page_size)
            if want and got != want:
                problems.append((t('audit.cat.page_size', lang),
                                 t('audit.msg.page_size', lang, size=spec.page_size,
                                   want=want, got=got)))
        pgmar = sect.find(W + 'pgMar')
        if spec.margins:
            expect = dict(spec.margins)
            for en in ('top', 'bottom', 'left', 'right'):
                if en not in expect:
                    continue
                want_tw = int(round(expect[en] * 567))   # cm → twips
                got_tw = int(pgmar.get(W + en) or 0) if pgmar is not None else 0
                if abs(got_tw - want_tw) > 2:                  # 容忍 2 twips 取整
                    problems.append((t('audit.cat.page_margin', lang), t(
                        'audit.msg.page_margin', lang, side=t(f'audit.side.{en}', lang),
                        want=expect[en], twips=want_tw, got=got_tw)))

        if spec.gutter_cm is not None:
            want_gut_tw = int(round(spec.gutter_cm * 567))
            got_gut_tw = int(pgmar.get(W + 'gutter') or 0) if pgmar is not None else 0
            if abs(got_gut_tw - want_gut_tw) > 2:
                problems.append((t('audit.cat.gutter', lang), t(
                    'audit.msg.gutter', lang,
                    want=spec.gutter_cm, twips=want_gut_tw, got=got_gut_tw)))

        # 文档网格：linePitch 由版心高 ÷ 行数 ÷ 正文行距倍数算出。
        # 这里**直接调写入侧那个函数**——两边各算一遍的话，算法一漂移就互相看不出来
        # （「每页几行」正是靠这条 pitch 兑现的，pitch 错了页面就是错的，而它看不见）。
        if spec.doc_grid_lines and spec.margins:
            grid = sect.find(W + 'docGrid')
            got_pitch = grid.get(W + 'linePitch') if grid is not None else None
            want_pitch = str(doc_grid_pitch(spec, spec.margins))
            if got_pitch != want_pitch:
                problems.append((t('audit.cat.doc_grid', lang), t(
                    'audit.msg.doc_grid', lang, lines=spec.doc_grid_lines,
                    want=want_pitch, got=got_pitch)))

        # 页眉/页脚距边界（与页边距是 pgMar 上的两组属性，别混）
        for attr, key in (('header', 'header_distance'), ('footer', 'footer_distance')):
            want_cm = getattr(spec, key, None)
            if want_cm is None:
                continue
            want_tw = int(round(want_cm * 567))
            got_tw = int(pgmar.get(W + attr) or 0) if pgmar is not None else 0
            if abs(got_tw - want_tw) > 2:
                problems.append((t(f'audit.cat.{key}', lang),
                                 t('audit.msg.distance', lang, want=want_cm,
                                   twips=want_tw, got=got_tw)))

        # 页码格式 / 起始 / 首页不同
        if spec.page_number:
            want_fmt, want_start = spec.page_number
            pg = sect.find(W + 'pgNumType')
            got_fmt = pg.get(W + 'fmt') if pg is not None else None
            got_start = pg.get(W + 'start') if pg is not None else None
            if got_fmt != want_fmt:
                problems.append((t('audit.cat.page_number', lang),
                                 t('audit.msg.page_number_format', lang,
                                   want=want_fmt, got=got_fmt)))
            if want_start is not None and str(got_start) != str(want_start):
                # 有分节符时「起始」由各分节标记各自声明，最后一节只是接着上一节编；
                # 拿格式文件那个值去核对，会把这个正确行为判成不符。
                if len(list(doc.iter(W + 'sectPr'))) < 2:
                    problems.append((t('audit.cat.page_number', lang),
                                     t('audit.msg.page_number_start', lang,
                                       want=want_start, got=got_start)))
        # 只有要求文件写了「首页页眉/页脚内容」时 titlePg 才有意义：整篇不加页眉页脚的
        # 文档（要求里一条页眉页脚行都没有）根本谈不上「首页带出页眉页脚」。
        if any(which == 'first' for _, which in spec.decor) \
                and not _element_on(sect.find(W + 'titlePg')):
            problems.append((t('audit.cat.title_page', lang),
                             t('audit.msg.title_pg_missing', lang)))
    else:
        # 没有 body 级 sectPr，上面那一整块（纸张、页边距、装订线、文档网格、页眉页脚距、
        # 页码格式与起始、titlePg）全部**无从判断**。不写 else 就等于它们自动通过——
        # 一份没写 sectPr 的产物会拿到「格式逐条对上」的绿灯，而它的纸张和页边距
        # 根本没被看过一眼。结构不对就明说，不装作验过了。
        problems.append((t('audit.cat.page_size', lang),
                         t('audit.msg.no_sectpr', lang)))

    # ── 4. 表格：边框样式 / 单元格垂直对齐 / 表头跨页重复 ──
    if spec.table:
        tbl = styles.get('table')
        if tbl is None:
            problems.append((t('audit.cat.table', lang),
                             t('audit.msg.table_style_missing', lang)))
        else:
            tbl_pr = tbl.find(W + 'tblPr')
            want_align = spec.table.get('align')
            if want_align:
                jc = tbl_pr.find(W + 'jc') if tbl_pr is not None else None
                got = jc.get(W + 'val') if jc is not None else None
                if got != want_align:
                    problems.append((t('audit.cat.table', lang),
                                     t('audit.msg.table_alignment', lang,
                                       want=want_align, got=got)))
            tstyle = spec.table.get('style')
            declared = spec.table.get('widths') or {}
            borders = tbl_pr.find(W + 'tblBorders') if tbl_pr is not None else None
            if tstyle in ('three-line', 'top-bottom', 'grid'):
                # 期望线宽从生成器那张表取（**同一份规则**）——本处各自推一遍时，
                # 全网格线的上下外框会按 `线宽内` 取期望，把"写了线宽上却不生效"判成通过。
                label = t(f'audit.table_style.{tstyle}', lang)
                for side, want_pt in table_border_widths(tstyle, declared).items():
                    if want_pt is None:
                        continue
                    want_sz = _pt_to_border_sz(want_pt)
                    e = borders.find(W + side) if borders is not None else None
                    got_sz = e.get(W + 'sz') if e is not None else None
                    if got_sz != want_sz:
                        problems.append((t('audit.cat.table', lang), t(
                            'audit.msg.table_border_side', lang, label=label, side=side,
                            want=want_sz, pt=want_pt, got=got_sz)))
                # 表头下线在 firstRow 条件格式的**单元格级**（表级会被 insideH 压掉）；
                # 三线表按定义就有（默认 0.75 磅），其余样式只有显式声明才写
                if tstyle == 'three-line' or 'header_bottom' in declared:
                    want_hb_pt = declared.get('header_bottom', TABLE_DEFAULT_WIDTHS['three-line']['header_bottom'])
                    fr = _tbl_cond(styles, 'firstRow')
                    tc = fr.find(W + 'tcPr') if fr is not None else None
                    tcb = tc.find(W + 'tcBorders') if tc is not None else None
                    e = tcb.find(W + 'bottom') if tcb is not None else None
                    got_hb = e.get(W + 'sz') if e is not None else None
                    want_hb = _pt_to_border_sz(want_hb_pt)
                    if got_hb != want_hb:
                        problems.append((t('audit.cat.table', lang), t(
                            'audit.msg.table_header_border', lang, label=label,
                            want=want_hb, pt=want_hb_pt, got=got_hb)))
            elif tstyle == 'none' and borders is not None:
                for side in TABLE_BORDER_SIDES:
                    e = borders.find(W + side)
                    if e is not None and e.get(W + 'val') not in (None, 'none', 'nil'):
                        problems.append((t('audit.cat.table', lang), t(
                            'audit.msg.table_border_residue', lang, side=side,
                            got=e.get(W + 'val'))))

            want_va = spec.table.get('valign')
            if want_va:
                wt = _tbl_cond(styles, 'wholeTable')
                tc = wt.find(W + 'tcPr') if wt is not None else None
                va = tc.find(W + 'vAlign') if tc is not None else None
                got_va = va.get(W + 'val') if va is not None else None
                if got_va != want_va:
                    problems.append((t('audit.cat.table', lang),
                                     t('audit.msg.table_valign', lang,
                                       want=want_va, got=got_va)))

            # 单元格内边距：显式 `单元格内边距Ncm`（cell_margin_cm）按四周同值；
            # 不写时按 Word 默认（左右 0.19、上下 0）。两者都由 cell_margin_twips 折算，
            # **不写也要对账**，不让底模继承链替我们决定。
            want = cell_margin_twips(spec.table)
            cell_mar = tbl_pr.find(W + 'tblCellMar') if tbl_pr is not None else None
            for side in ('top', 'left', 'bottom', 'right'):
                e = cell_mar.find(W + side) if cell_mar is not None else None
                got_w = e.get(W + 'w') if e is not None else None
                if got_w != str(want[side]):
                    problems.append((t('audit.cat.table', lang),
                                     t('audit.msg.table_cell_margin', lang, side=side,
                                       want=str(want[side]), got=got_w)))

    # ── 5. 表头跨页重复 ──
    # `w:tblHeader` 是**行属性**，要写在正文第一行的 `<w:tr>` 上；写进表样式的
    # tblStylePr 里 Word 不认。从前生成器和对账看的是同一个错位置，等于自己出题自己答。
    if (spec.table_header or {}).get('repeat_header'):
        for tbl in doc.findall(f'.//{W}tbl'):
            if _is_equation_table(tbl):
                continue
            first_row = tbl.find(W + 'tr')
            trpr = first_row.find(W + 'trPr') if first_row is not None else None
            if first_row is not None and not _element_on(
                None if trpr is None else trpr.find(W + 'tblHeader')
            ):
                problems.append((t('audit.cat.table', lang),
                                 t('audit.msg.repeat_header', lang)))
                break

    # ── 6. 行不跨页 ──
    # `w:cantSplit` 也是行属性：写在每行 `<w:tr>` 的 trPr 里，表样式管不到。
    if (spec.table or {}).get('no_row_split'):
        trs = [
            tr
            for tbl in doc.findall(f'.//{W}tbl')
            if not _is_equation_table(tbl)
            for tr in tbl.findall(W + 'tr')
        ]
        if trs and any(not _element_on(tr.find(f'{W}trPr/{W}cantSplit')) for tr in trs):
            problems.append((t('audit.cat.table', lang),
                             t('audit.msg.no_row_split', lang)))

    # ── 7. 表后间距 ──
    want_gap = (spec.table or {}).get('space_after_pt')
    body = doc.find(W + 'body')
    if want_gap and body is not None:
        note = styles.get('table note')
        note_id = note.get(W + 'styleId') if note is not None else None
        want_line = str(int(round(float(want_gap) * 20)))
        for tbl in body.findall(W + 'tbl'):
            if _is_equation_table(tbl):
                continue
            nxt = tbl.getnext()
            while nxt is not None and nxt.tag == W + 'p' and note_id:
                ps = nxt.find(f'{W}pPr/{W}pStyle')
                if ps is None or ps.get(W + 'val') != note_id:
                    break
                nxt = nxt.getnext()          # 表注属于这条表格，留白在它之后
            if nxt is None or nxt.tag == W + 'sectPr':
                continue                     # 文档以表格收尾，没有「之后」
            sp = nxt.find(f'{W}pPr/{W}spacing') if nxt.tag == W + 'p' else None
            if (sp is None or sp.get(W + 'lineRule') != 'exact'
                    or sp.get(W + 'line') != want_line):
                problems.append((t('audit.cat.table', lang),
                                 t('audit.msg.table_space_after', lang, want=want_gap)))

    # ── 8. 奇偶页不同 / 对称页边距 / 标点压缩 ──
    settings = parse_xml(z.read('word/settings.xml'))
    wants_even = any(k[1] == 'even' for k in spec.decor)
    has_even = _element_on(settings.find(W + 'evenAndOddHeaders'))
    if wants_even and not has_even:
        problems.append((t('audit.cat.even_odd', lang),
                         t('audit.msg.even_headers_missing', lang)))
    if has_even and sect is not None:
        types = {r.get(W + 'type') or 'default' for r in sect
                 if etree.QName(r).localname.endswith('Reference')}
        if 'even' not in types:
            problems.append((t('audit.cat.even_odd', lang),
                             t('audit.msg.even_reference_missing', lang)))

    has_mirror = _element_on(settings.find(W + 'mirrorMargins'))
    if bool(spec.mirror_margins) != has_mirror:
        problems.append((t('audit.cat.mirror_margins', lang), t(
            'audit.msg.mirror_margins', lang,
            want=t('audit.flag.on' if spec.mirror_margins else 'audit.flag.off', lang),
            got=t('audit.flag.on' if has_mirror else 'audit.flag.off', lang))))

    if spec.punctuation_compression is not None or spec.proofing_lang is not None:
        want_csc = resolve_punctuation_compression(spec.punctuation_compression, spec.proofing_lang)
        csc_el = settings.find(W + 'characterSpacingControl')
        got_csc = csc_el.get(W + 'val') if csc_el is not None else 'doNotCompress'
        if got_csc != want_csc:
            problems.append((t('audit.cat.punctuation_compression', lang), t(
                'audit.msg.punctuation_compression', lang,
                want=want_csc, got=got_csc)))

    # ── 9. 页眉联动（join_header）：元数据集合一致 + 正文中已升格为 Heading 1 ──
    want_header = {r['style_name'] for r in targets if r.get('join_header')}
    got_header_meta = read_header_styles_meta(z)
    if want_header or got_header_meta is not None:
        got_set = got_header_meta if got_header_meta is not None else set()
        if got_set != want_header:
            problems.append((
                t('audit.cat.header_promote', lang),
                t('audit.msg.join_header_meta', lang,
                  want=sorted(want_header) or '[]',
                  got=sorted(got_set) if got_header_meta is not None else 'missing'),
            ))
    if want_header:
        doc_root = parse_xml(z.read('word/document.xml'))
        for r in targets:
            if not r.get('join_header'):
                continue
            name = r['style_name']
            st = styles.get(name.lower())
            if st is None:
                continue
            style_id = st.get(W + 'styleId')
            if not style_id:
                continue
            unpromoted = sum(
                1 for ps in doc_root.findall(f'.//{W}pPr/{W}pStyle')
                if ps.get(W + 'val') == style_id
            )
            if unpromoted:
                shown = style_name(name, lang)
                problems.append((
                    t('audit.cat.header_promote', lang),
                    t('audit.msg.join_header_unpromoted', lang, name=shown, count=unpromoted),
                ))
    return problems


def _cli_lang(override: str, fmt_path: Path) -> str:
    """脚本的报错语言：`--lang` 优先，`auto` 时按**要求文件**的语种（不是产物）。"""
    if override in ('zh', 'en'):
        return override
    try:
        return 'zh' if looks_chinese(read_text_file(fmt_path)[0]) else 'en'
    except (OSError, TextDecodeError):
        return 'zh'


def main(argv=None):
    # 先粗读一遍 `--lang`：帮助文本本身也要用最后选定的语言打印
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument('--lang', default='auto')
    pre.add_argument('--format', '-f')
    known, _ = pre.parse_known_args(argv)
    early = _cli_lang(known.lang, Path(known.format)) if known.format else (
        known.lang if known.lang in ('zh', 'en') else 'zh')

    ap = argparse.ArgumentParser(description=t('audit.cli.description', early))
    ap.add_argument('docx', help=t('audit.cli.docx', early))
    ap.add_argument('--format', '-f', required=True, help=t('audit.cli.format', early))
    ap.add_argument('--quiet', '-q', action='store_true', help=t('audit.cli.quiet', early))
    ap.add_argument('--lang', default='auto', help=t('audit.cli.lang', early))
    args = ap.parse_args(argv)

    docx, fmt = Path(args.docx), Path(args.format)
    lang = _cli_lang(args.lang, fmt)
    for p in (docx, fmt):
        if not p.exists():
            print(t('audit.cli.file_missing', lang, path=p), file=sys.stderr)
            return 2
    try:
        problems = audit(docx, fmt, lang)
    except (KeyError, etree.XMLSyntaxError) as e:
        print(t('audit.cli.not_a_docx', lang, err=e), file=sys.stderr)
        return 2

    if not problems:
        print(t('audit.cli.pass', lang, docx=docx.name, req=fmt.name))
        return 0
    print(t('audit.cli.fail', lang, count=len(problems), docx=docx.name, req=fmt.name))
    if not args.quiet:
        for cat, msg in problems:
            print(f'   [{cat}] {msg}')
    return 1


def audit_docx_against_spec(
    docx_path: Path | str,
    fmt_path: Path | str,
    lang: str = "zh",
    *,
    spec: TemplateSpec | None = None,
) -> tuple[bool, list[tuple[str, str]]]:
    """供流水线调用的标准函数：返回 (matched: bool, problems: list)。"""
    problems = audit(Path(docx_path), Path(fmt_path), lang, spec=spec)
    return (len(problems) == 0, problems)


if __name__ == '__main__':
    sys.exit(main())
