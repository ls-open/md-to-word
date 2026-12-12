# 设计原理

**适用范围**：本技能的**内部机制面**——底模机制、主题净化、公式引擎、缩进单位换算、reference-doc 携带机制、故障排查原理。

> **本文所有「实测」都是 macOS 上测的**：渲染要过本机 Microsoft Word，而 `--pdf` 这条通道
> 本身也只支持 macOS。Windows 版 Word 尚未试过——凡涉及 Word 排版行为的结论，跨平台时
> 请当成「待验证」，不要当成「已确定」。

---

## Contents

- 模板生成原理
- 深层故障排查
- 分发形态：一份实现，两个入口
- 为什么是 AI 原生

## 1. 模板生成原理

> **引擎关系**：导出由本技能自己的写出器完成——读取器把契约 Markdown 变成文档模型，写出器把模型直接写成 OOXML。没有中间引擎，所以"为什么长这样"都能在代码里指到具体一行。

### 1.1 纯净现代 Word 365 底模机制

本框架使用**纯净现代 Word 365 基础母版**（由 `create_pure_modern_base.py` 按 Word 365 规范直接构建 `pure_modern_base.docx`）。
- **原生现代架构**：基于 ISO/IEC 29500 与 Word 365（`AppVersion=16.0000`、`w14–w16du` 命名空间）组装 OPC 包，`compatibilityMode` 写 **15**——这是**真实 Word 365 新建文档**自己写的值（公开文档记载的合法值只有 11/12/14/15），导出文档打开无 `[兼容模式]` 警告；
- **标准槽位注册**：在纯净文档中预先注册 Word 365 核心根样式与全部标准学术样式 ID（如 `Title`, `Abstract`, `Heading 1..9`, `BodyText`, `Compact`, `TableCaption`, `TableNote`, `Bibliography`, `Table` 等），与 Word 内置样式名精确对接；
- **现代数学支持**：原生写入现代 OMML 数学公式配置，支持 Cambria Math 居中渲染。

### 1.2 主题属性工作原理与两道净化

在 Word 的 OOXML 规范中，**主题属性（Theme Attributes）优先级高于显式字体指定**：

```xml
<!-- 显式指定 → 会被主题覆盖 -->
<w:rFonts w:ascii="Times New Roman"/>

<!-- 主题引用 → 优先级更高，若残留会强制覆盖显式字体 -->
<w:rFonts w:asciiTheme="majorHAnsi"/>
```

为杜绝"设置了样式却不生效"的隐蔽 Bug，框架在两处净化：
1. **底模生成阶段（源头零污染）**：`create_pure_modern_base.py` 构建 `styles.xml` 时不写入任何 `asciiTheme`、`eastAsiaTheme`、`themeColor` 属性或非黑颜色；
2. **模板刷样阶段（过程净化）**：`src/md_to_word/template/core.py` 保存时刻对 `styles.xml` 再次执行递归清理。

写出器本身不再引入主题标记，所以没有第三处。剥除范围是字体（`asciiTheme` 等）、颜色
（`themeColor`/`themeTint`/`themeShade`）与底纹（`themeFill`/`themeFillTint`/`themeFillShade`）
三类：`w:shd` 同时写 `fill` 与 `themeFill` 时以主题色为准，漏掉它同样是"设了不生效"。

### 1.3 学术公式居中与编号靠右对齐

**靠右没有任何原生路径**：OMML 里的公式对象没有"对齐到右边"这个概念，编号如果塞在
公式对象内部，就只能跟着公式走。本技能的写法是**段落级的三段制表位**——左制表位靠版心
左边、中心制表位在版心中线、右制表位在版心右边，公式落在中间那段，编号落在右边那段：

```xml
<w:tabs><w:tab w:val="center" w:pos="4150"/><w:tab w:val="right" w:pos="8300"/></w:tabs>
<w:r><w:tab/></w:r><m:oMath>…</m:oMath><w:r><w:tab/></w:r><w:r>(1)</w:r>
```

比"用无边框表格摆三列"简单得多：没有列宽要算、没有 `tblLayout` 要钉，也不会因为
列宽随编号长度变化而折行。

代价是 Word 按**行内公式**排它：段落里除了公式还有别的东西（制表位、编号都算），Word
就缩小编排——分式变小、求和的上下限挪到右侧。要拿到显示样式，只能让段落里只剩公式，
而那样编号就没法停在同一行。本工具选的是 Word 的常规做法。**没有编号**的独立公式则
段落里只放公式（居中），因此按显示样式排。

**固定行距下的行高**：正文声明固定行距（如 `行距20磅`）时，公式比这一行高，
多出来的部分会压到上下两段正文上（#8 的实测）。写出器只对公式段落把 `w:lineRule`
从 `exact` 改成同值的 `atLeast`，让高公式自己撑开；单倍/倍数行距本来就会撑开，不写
直接格式。固定行距下 Word 把行距余量放在文字上方，公式盒子会贴得离下文近一些
（实测 20 磅固定行距 + 三行 `cases`：上方 8.0pt、下方 1.9pt）。这是 Word 的行盒行为，
不再用固定 6 磅去补：补了在单行、1.5 倍行距等组合下反而失衡，而且会覆盖模板段后。
需要更多留白时，由格式文件的正文「段后」决定。

**编号来源与编号外观分属两层**：

| | 谁定 | 在哪 |
|:--|:--|:--|
| 哪些公式有编号 | 只有带 `{#eq-标签}` 的公式进编号序列，没标签的不编号也不占号 | `writer/docx_writer.py::_collect_equation_numbers` |
| 章号与序号 | 写出器按出现顺序给序号；YAML 开 `crossref.chapters: true` 时再按一级标题数出章号 | 同上（存成 `(章号, 序号)` 二元组） |
| 括号与分隔符 | 要求文件的 `公式编号格式：`，一个 `{n}`／`{c}` 模板；不写按语种给默认 | `_render_eq_number` |
| 正文交叉引用 | 前缀（YAML `crossref.eq-prefix`）+ 同一份模板渲染，两处永远一致 | `_resolve_crossref` |

**为什么是模板而不是枚举**：「全角括号 / 半角括号 / 短横 / 点号 / 中间加空格」拆成开关就是
组合爆炸，每一种还得各配一条文档与一个测试。模板一行说完，且写错了当场报错（只认 `{n}`
与 `{c}`，缺 `{n}` 也报）。默认值按稿件语种给，所以多数稿件一个字都不用写。

### 1.4 工作流程图

```
格式要求.txt → parse_format() → 属性字典列表
                                               │
纯净 Word 365 底模 pure_modern_base.docx → Document(tmp.docx) │
                          ↓                    ↓
                   modify_style() ←────────────┘
                          │
                    设置字体/字号/行距/缩进
                    清除主题属性（关键！）
                          │
                   Table 三线表边框
                   Hyperlink 黑色
                   清理 Char 样式
                   Caption 基样式斜体清除
                   页面尺寸 pgSz + pgMar（修复图片宽度）
                   Captioned Figure 居中（原生图语法）
                          │
                   保存 → 模板.docx
```

### 1.5 页面尺寸、装订线与图片宽度（pgSz + pgMar）

版心宽 = `pgSz.w - pgMar.left - pgMar.right - pgMar.gutter`；模板保存前由
`src/md_to_word/template/core.py` 按 `纸张：`/`页边距：`/`装订线：` 写入 `pgSz` 与 `pgMar`。
纸张不写默认 A4，页边距不写默认上下左右各 2.54cm；**写了不支持的纸张名直接报错，不静默按 A4 排**。

**装订线改为原生 `w:gutter`**：`section.gutter = Cm(spec.gutter_cm or 0)`，不再把装订线折进
`pgMar/@w:left`。这样两边对齐直观、双面镜像时内侧装订线能由 Word 自动翻边。相应地，以下四处全部
统一扣减 `gutter`：`generator._content_width_twips`（含目录 `dot_leader_pos`）、`docx_writer._content_width_twips`、
`docx_writer._clamp`、`validator.check._content_width_cm`；`audit/inspector.py` 独立核对 `pgMar/@w:left` 与
`pgMar/@w:gutter`；`template/extractor.py` 读取原生 `w:gutter` 与 `settings.xml` 的 `w:mirrorMargins`。
当格式文件写 `对称页边距：开`（`Mirror Margins: on`）时，在 `word/settings.xml` 按 schema 顺序
（`_SETTINGS_ORDER`：`zoom` 之后、`bordersDoNotSurroundHeader` 之前，即 ECMA-376 `CT_Settings`
里 `saveFormsData` 与 `alignBordersAndEdges` 之间的那一格）写入 `<w:mirrorMargins/>`。

### 1.6 原生图语法居中

图片行 `![](path){width=Xcm}` 落成 Captioned Figure 段落，模板中已设为居中。

### 1.6.1 PDF 图为什么在导出时栅格化

Word 的内联图片只有位图这一种形态，PDF 的矢量内容没有直接嵌入方式；学术稿的图大多默认导出
PDF，所以转换放在导出流程里，三个决定都有具体理由：

| 决定 | 为什么 |
|:--|:--|
| 按**声明宽度的 300 dpi** 渲染 | 宽度越大、图上的小字越模糊；按页面尺寸渲染再缩放撑不住印刷 |
| 未声明宽度时按页面物理尺寸，并写 PNG 的 `pHYs` | python-docx 按 PNG 里的 DPI 还原尺寸，缺这个块会按 72 dpi 算，图大出四倍 |
| 自己写 PNG 编码器（`utils/pdf_figure.py`） | 只要 zlib 一行压缩，不值得为它拉 Pillow；顺带保证字节可复现 |

### 1.7 缩进单位换算技术细节

`src/md_to_word/template/core.py` 的缩进子句支持两种单位（单写法收敛，厘米单位已移除）：

| 单位 | OOXML 属性 | 换算关系 | 用途 |
|------|-----------|---------|------|
| 字符 | `firstLineChars` / `hangingChars` + `leftChars` | Word **根据段落字号自动计算**实际缩进量 | 中文正文首行缩进（`首行缩进2字符`）|
| 英寸 | `firstLine` / `hanging` | 1 inch = 72 pt | 英文首行缩进（`首行缩进0.5英寸`）与参考文献悬挂缩进（`悬挂缩进0.5英寸`）|

**字符单位的优势**：12pt 字号下 2 字符 = 24pt = 0.85cm；10.5pt 字号下 2 字符 = 21pt = 0.74cm。字号变化时缩进比例自动保持，比固定 pt 值更准确。

**关键数值对照**：
- 中文正文 `首行缩进2字符`（12pt 字号下 = 24pt = 0.85cm）
- 参考文献 `悬挂缩进0.5英寸`（= 36pt = 1.27cm，APA/MLA/Chicago/Vancouver 国际标准）
- **⚠️ 2 字符 ≠ 0.5 inch**：APA 标准的 0.5 inch = 36pt = 1.27cm，中文排版的 2 字符在 12pt 字号下 = 24pt = 0.85cm，两者是不同体系的数值，不能混用。英文论文用 `首行缩进0.5英寸`，中文论文用 `首行缩进2字符`。

### 1.8 底模里哪些东西会被带走（**改模板前必读**）

**为什么要自己生成模板**：Word 的样式槽位是封闭的，用的样式不在 `styles.xml` 里就只能退成普通段落。生成器只从底模拿走三类东西，其余一概不用：

| 会被带走 | 不会被带走 |
|:--|:--|
| `word/styles.xml` 样式表 | 正文内容（`document.xml` 的段落一概忽略） |
| 文档属性：页面尺寸、页边距、**页眉、页脚** | 多节结构（见 §1.8.1） |
| `word/header*.xml`、`word/footer*.xml` 全部部件 | 域的计算结果（域由 Word 更新） |

所以**页眉 / 页脚 / 页码是模板能力，不是导出后手工补的活**——`manual.md §6` 把它列进
「完全支持」的理由就在这里。

#### 1.8.1 模板只有一节，多节由标记在渲染层插入

模板由 `template/generator.py` 从要求文件生成，只包含正文那一个 `sectPr`，页眉页脚与页面
几何都写在这一节上；生成后强制校验单节。

- 单节内能做的全都能做：奇偶页不同页眉页脚（`evenAndOddHeaders` + `default`/`even`
  两个 `headerReference`）、首页不同、起始页码与页码格式；
- **跨节切换页码与页眉页脚**（前置罗马 → 正文阿拉伯）由格式文件的**节角色**声明：
  `分节：正文` 一行定义角色，`正文页码：阿拉伯 起始1`、`正文页眉内容：…`、`正文页脚内容：…`
  定义外观；稿件只写 `{{< section 正文 >}}`（§1.8.2）。写出器为每个角色生成自己的
  header/footer 部件，「无」是空部件而不是删引用；页面几何仍整段继承模板正文节。

#### 1.8.2 分节与目录：模型节点，不是字符串替换

`{{< section >}}` 与 `{{< toc >}}` 在读取阶段变成两个模型节点（`SectionBreak` / `Toc`），
写出器把它们落成原生 OOXML：

- **分节**：标记给**它下面那一节**命名（出现在文档最前面时直接命名第一节，不产生空节）。
  `sectPr` 在 OOXML 里描述的是**上面那一节**，所以标记落成的 `sectPr` 用的是「上一节」的角色：
  页面几何整段抄模板的正文节，页码与页眉页脚按角色替换；每一节都带显式引用，「无」挂空部件。
  同时
  **剥掉 `headerReference` 与 `titlePg`**（前置件不排页眉，`titlePg` 只属于文档起始页）。
- **目录**：写成 `w:sdt` 里的 TOC 域。Word 打开时算页码，所以每次打开都会问一次"是否更新
  这些域"——点"是"即得正确页码，`Ctrl+A` → `F9` 可强制重算。

模板只有一节，多节只能由正文标记产生，页面几何因此不会互相打架。

### 1.9 format.txt 是一门**封闭**的小语言

它是本技能唯一的用户界面，只有两级语法，各由 `src/md_to_word/spec/parser.py` 里的一张表实现：
行级键 `_LINE_KEYS`（`纸张：A4`）与样式行子句 `_CLAUSE_TABLE`（`正文：宋体 小四 …`）。

**规矩只有一条：认不出的东西一律报错**（行号 + 原词 + 应写形式），没有"静默忽略"这第三种结果。
**认得出来但没前提的，一样报错**：`边框粗` 没有下边框、`跨页重复` 不在 `表头：`、`加入目录` / `加入页眉` 挂在
正文类或 `一~六级标题` 样式上、`不入目录` 与 `加入页眉` 同写，都在解析期拦下——判据是**能否在 XML 里指出它落在哪**。

**为什么封闭**：用法是 AI 读要求原文 → 转写成 format.txt → 严格校验；多收一个同义写法就取消了
对转写的唯一验证手段。

**增补一个写法 = 四处同步**：① `_LINE_KEYS` / `_CLAUSE_TABLE`（必须）；② `manual.md §3.1`（必须）；
③ `audit/inspector.py` 能对账；④ `template/extractor.py` 能读进草稿。后两处可以空，但要写明为什么。
判据同上：这条写法落到哪个 XML 节点？指得出来就该能对账。

---

### 1.10 导出的 docx 为什么字节可复现

同一份稿件重跑要逐字节一致，否则 Git 里全是"内容没改却变了"的二进制 diff。底模不写 dcterms
时间戳，剩下的变量只有 zip 条目时间：`utils/docx_zip.py::normalize_zip` 统一钉成 `1980-01-01`
（DOS 起点），`tests/test_docx_writer.py` 用两次导出逐字节比对守着它。

### 1.11 文档网格为什么要按行距倍数补偿

Word 的「文档网格」（`w:docGrid`）只在**单倍行距**下才等于声明的行数：网格间距还会被
段落行距的**倍数**再乘一遍。实测声明 `每页22行`（A4 + 2.54cm 边距，linePitch=634）：

| 正文行距 | 第 1 页实际行数 |
|:--|:--|
| 1.0 倍 | 21 |
| 1.5 倍 | 14 |
| 2.0 倍 | 11 |

即 `实际行数 = N ÷ 行距倍数`。这是 Word 自己的行为（在 Word 里设「每页 22 行」再配 1.5 倍
行距，结果一样）。

与其要求作者把行距改成单倍，不如**按结果补偿**：`linePitch = 版心高 ÷ N ÷ 正文行距倍数`。
按正文（Body Text，退回 Normal）的倍数算，固定值行距不参与相乘（Word 只把行高向上取整到
网格，故不除）。补偿后三种行距实测都落 21 行（第一页另有标题占位），声明的 N 行就是 N 行。

**补偿只在 N 放得下时有效。** 版心高 ÷ 正文行高是能兑现的上限（小四 1.3 倍 = 34 行，
单倍 = 44 行）；N 超过它，网格间距就比文字本身还矮，Word 把行高向上取整到 2 个网格，
**实际行数比不声明网格更少**（实测声明 44 行配 1.3 倍：行距 24.5pt、每页 28 行，而不声明
时是 20.2pt、31 行）。预检在超过上限时提醒并给出真实行数，`max_doc_grid_lines` 是这个数的
唯一出处。

### 1.11.1 为什么不提供「每行 N 字」

Word 的「文档网格」除了每页行数，还能指定每行字数，落点是 `w:docGrid/@charSpace`
（配合 `w:type="linesAndChars"`）。实测下来这条路不宜接：

| charSpace | 渲染出的每行字数（A4、2.54cm 边距、12pt 宋体） |
|:--|:--|
| 0（`type="lines"`） | 37 |
| 34 | 37 |
| 343 | 37 |
| 3000 | 35 |

按「1/100 字符」推算，34 对应的正是 28 字/行，可 Word 无动于衷；退到 3000 才挪了两字。
也就是说，这个属性与字号、对齐方式的交互没有可靠的换算关系，照文档推出来的值会静默落空——
而落空的表现是「版面看着还行、行数不对」，正是本项目最想避免的那类失败。

实际的「每行 28 字」（GB/T 9704 公文）不是设出来的，**是算出来的**：三号字（16pt，约
320 twips）配 15.6cm 版心（约 8845 twips），8845 ÷ 320 ≈ 27.6，自然落 28 字。所以要求
文件里把字号写对就够了，网格只管「每页行数」这种与内容无关的度量。

### 1.12 引文引擎：借版面，自己补处理阶段

`citeproc-py` 只实现 CSL 的**版面与变量格式化**，不实现处理阶段：`disambiguate-add-names`、
`add-givenname`、`add-year-suffix`、`givenname-disambiguation-rule` 在它的源码里只出现在默认值
常量中，全库没有一处读取（`If.render` 还留着 `# TODO self.get('disambiguate')`）。缺的阶段
做不对时产物**看不出来错**，所以由我们补：

| 阶段 | 在哪 |
|:--|:--|
| 文献表排序（`sort_bibliography()` 实测不生效） | `citations.py::_ordered_keys` |
| 数字制合并 `[4,5,6]→[4–6]` | `_collapse_numeric_runs` |
| 终止标点后不补句点（`Automated?.` → `Automated?`，引号包住的同样） | `_merge_duplicate_period` |
| 同年份后缀 `2020a/b`（写进条目数据的 `year-suffix`） | `CitationEngine.reserve` |
| 同姓补首字母（条目副本）、同首作者补名字（样式副本）、分不开再加后缀 | `transform/disambiguation.py` |

`reserve()` 必须在第一次渲染前调用（形态与后缀都进缓存），所以流水线先读模型、交出真正引用到
的 key。首字母走条目副本（CSL 没有「只给第一个名字加首字母」的写法），补名字走样式副本（显示
几个名字是样式属性）；一个括号里混着两种形态时逐条渲染再按样式的分隔符合并。

---

## 2. 深层故障排查

### 2.1 中文字体不对

原因：底模的 Heading 样式 rFonts 带着 `eastAsiaTheme="majorEastAsia"` 这类主题引用，Word 的主题优先级**高于** `eastAsia` 的显式指定，中文字体因此被换掉。
解决：用 `src/md_to_word/template/generator.py` 重新生成模板——它改样式时会清掉 `eastAsiaTheme` 属性。

### 2.2 字体被主题属性覆盖

与 §2.1 同一原因、同一解法：症状表现为「标题设了 Times New Roman 却显示 Calibri Light」。

### 2.3 表格内外字体

写出器把表格单元格里的段落统一套 `Compact` 样式。正文段落落 `Body Text` / `First Paragraph`。

- **表格内外无特殊要求**：将 `Compact` 设为与 `Body Text`、`First Paragraph`、`Normal` 相同的字体、字号、行距，效果统一
- **表格内有特殊要求**（如表格内 10pt、表格外 12pt）：直接在 `format.txt` 中按表格内标准设 `Compact`，表格内文字自动跟着变

### 2.4 GB/T 7714 引用显示中文"等"而非英文"et al."

症状：使用 GB/T 7714 CSL 时，纯英文文献库的条目显示"等"而非"et al."。
原因：citeproc-py **不支持 CSL-M 多语种 layout**。GB/T 7714 CSL 中的多语种 layout 块已被注释掉（取消注释会导致 `CiteprocParseError: Multiple layout elements present in bibliography`）。`.bib` 条目中的 `language={en}` 字段**不会**触发自动切换。
解决：纯英文文献库 → 将 CSL 文件中的 `default-locale="zh-CN"` 改为 `default-locale="en-US"`，所有条目渲染"et al."。纯中文文献库 → 保持 `zh-CN`。中英文混排 → 不支持，需用户根据主体语言选一种 locale，或在 Word 中手动替换。

### 2.5 报「正文 w:sectPr 缺少纸张或页边距」

症状：导出中止，提示 `正文 w:sectPr 缺少纸张或页边距，无法计算版心宽度`。
原因与解决见 §1.5——模板的 `sectPr` 不完整时不再猜兜底值，避免按错误版心排版；
用 `src/md_to_word/template/core.py` 重新生成模板即可（它按格式文件的 `纸张：` 行写入 `pgSz`/`pgMar`）。

### 2.6 图片因文件名空格无法加载

症状：`![图 1](file name.png)` 导出后图片缺失，或报路径不存在。
原因：图片行的路径不允许空白，引擎按字面取路径；预检会在导出前拦下。
解决：将文件名中的空格替换为**下划线或连字符**（如 `file_name.png`）。

### 2.7 文档/论文主标题误用 `#` 导致标题层级整体错位

症状：文档/论文主标题用 `# 标题`，所有章节标题被挤到 `##`/`###`/`####`，编号与层级全部错位。
原因：`#` 固定映射到 Heading 1（章节标题样式），不是 Title（文档标题样式）。两者样式不同（本项目的表里 Title 通常**二号**（＝22pt）、Heading 1 通常**三号**（＝16pt）；14pt 是四号）。如果主标题用 `#`，会变成 Heading 1 样式，丢失 Title 样式，还会把所有章节标题挤到 `##`/`###`，导致标题层级整体错位。
解决：文档主标题写一行 `%% 文档标题 标题文字`（落 Title 样式），章节标题从 `# 1. 绪论`（1 级）开始。
主标题不放 YAML：YAML 没有位置，而主标题未必在第一页（学位论文常见「封面 → 标题页」两页结构）。

### 2.8 CSL direct formatting 属性覆盖模板样式

症状：同一个 format.txt 在不同 CSL 下，参考文献的悬挂缩进、行距、段间距行为不一致。
原因：CSL 有两种悬挂缩进机制——`hanging-indent="true"` 与 `second-field-align="flush"`，都会写成段落级 direct formatting，绕过模板，覆盖 Bibliography 样式的设置。
解决：内置 CSL 都已用 `scripts/normalize_csl.py` 去掉 `<bibliography>` 上的 `hanging-indent`、`second-field-align`、`line-spacing` 等 direct formatting 属性，悬挂缩进改由 format.txt 的 Bibliography 样式（`悬挂缩进0.5英寸`）统一控制。**新增 CSL 必须跑一次**：`python3 scripts/normalize_csl.py src/md_to_word/resources/csl/新期刊.csl`。

### 2.9 参考文献 Tab 残留导致悬挂失效

症状：每行内容都停在 `left_indent` 处，看起来像没有悬挂，实际连首行也缩进了。
原因与解决同 §2.8：CSL 里残留 `second-field-align="flush"`，编号后的 Tab 跳到了 `left_indent`。

### 2.10 静默失败防护（字号无单位、行距变体）

症状：format.txt 写 `12`（无单位）、`双倍行距`/`靠左`（非规范写法），或漏写某个必填字段。
原因：每个属性只有一种规范写法，全部列在 `_CLAUSE_TABLE` 子句表（与 manual.md §3.1 同一张表）。**认不出的词在解析期即当场报错**（给行号、原词、应写形式），不会静默丢弃——旧实现逐属性做子串探测，认不出就无声忽略：既漏（写了不生效）又错（`最小行距25磅` 被当成固定值用）。
解决：解析器与必填校验形成双层防线：① 写错的词（如 `12` 无单位、`双倍行距`）在词法消费阶段直接报错并给出应写形式；② 完全没写的属性由 `_check_required_fields` 直接拦截，确保每个声明样式的字体、字号、对齐、行距、段前段后、缩进（及标题类的加粗/倾斜）全部显式填写。

### 2.11 表格对齐 jc 继承机制

症状：format.txt 写了 `表格：居中`，但导出的表格仍左对齐，右边剩大片空白。
原因：写出器**不输出**表格级 `<w:jc>`，表格会**继承** Table 样式的 `tblPr/jc`（OOXML 规范 ECMA-376 §17.7.6 规定 Table 样式属性 "always applied" 除非被表格实例覆盖）。所以只要模板的 Table 样式 `tblPr` 里有 `<w:jc w:val="center"/>`，所有表格自动居中。
解决：在 format.txt 中写 `表格：居中`，`src/md_to_word/template/tables.py` 会在 Table 样式的 tblPr 中插入 jc 元素。

### 2.12 OOXML schema 顺序要求（jc 必须在 tblBorders 之前）

症状：Table 样式 tblPr 中有 jc 元素，但表格仍左对齐，Word 忽略了 jc。
原因：`jc` 元素必须在 `tblBorders` **之前**（OOXML schema 顺序：`tblStyle → tblW → jc → tblInd → tblBorders → tblLayout → tblLook`）。如果 jc 在 tblBorders 之后，Word 会忽略 jc。
解决：`src/md_to_word/template/tables.py` 按 OOXML schema 顺序插入（`ensure_ordered_child(tbl_pr, 'jc', _TBLPR_ORDER)`，`jc` 排在 `tblBorders` 之前）——不是 append/insert(0)：`w:tblPr` 的顺序错了 Word 会整段忽略。

### 2.13 First Paragraph 必填原理

症状：format.txt 只定义了 `正文 Body Text`，未定义 `首段 First Paragraph`，章节首段格式错误（无缩进或缩进错误）。
原因：章节首段落 `First Paragraph` 样式（不是 `Body Text`）。只定义 `Body Text` 而没定义 `First Paragraph` 时，首段会继承底模默认。
解决：format.txt 必须显式定义 `首段` 样式，通常 `首行缩进0字符`（APA 标准章节首段不缩进），与正文（`首行缩进2字符`）区分。`src/md_to_word/template/checks.py` 将 First Paragraph 列为必填样式之一（必填样式清单见 `REQUIRED_STYLES`，会随需求演进）。

### 2.14 间距清零原理（段前段后显式写 0）

症状：format.txt 写 `行距2倍` 但未写段前段后，导出后正文段落之间仍有额外间距，"双倍行距贯穿全文"未实现。
原因：底模里大多数样式自带段前/段后间距（如 Body Text 默认段前段后各 9pt）。仅设置行距不清零段间距，最终间距 = 双倍行距 + 段前 9pt + 段后 9pt。
解决：在 format.txt 中显式写 `段前0磅 段后0磅`（必须显式写 `0` 才能覆盖默认值）。`src/md_to_word/template/checks.py` 将段前段后列为必填字段。

### 2.15 LaTeX 分页符对 docx 无效

症状：MD 中用 `\newpage` 分页，导出的 docx 中不生效，段落连在一起。
原因：`\newpage` 是 LaTeX 命令，写出器不认它。
解决：改用 `{{< pagebreak >}}`（`src/md_to_word/validator/check.py` 会拦下 LaTeX 那几个写法
并给出这一句）。它在 docx 下产出 `<w:br w:type="page"/>`，与手写 raw openxml 块等效，
但不必写 XML。不生效时再在导出的 Word 文档中手动插入分页符。

### 2.16 参考文献不生成

症状：导出的 docx 中没有参考文献列表。
原因：YAML 没写 `bibliography:`，或正文引的 key 不在 `.bib` 里。
解决：两种都在导前预检拦下并给出行号；按报错补 `bibliography:`（路径相对稿件目录）或改 key。

### 2.17 样式映射不上

症状：导出的 docx 中某些段落格式不对（如关键词没有 Keywords 样式）。
原因：模板里没有这个样式（常见：要求文件漏写，或样式 ID 写错）。
解决：检查 `pure_modern_base.docx` 或通过 `create_pure_modern_base.py` 核对注册的标准样式名和 styleId，再用 `python-docx` 对比目标模板确认。

### 2.18 图片无法显示

症状：导出的 docx 中图片缺失（空白框或红叉），导出过程不报错。
原因：`![](path)` 中的路径不对，文件找不到。
解决：
1. 路径**相对稿件所在目录**解析（绝对路径也支持）。稿子放在哪里，图片就相对哪里写，与从哪个目录调用命令无关；
2. 图片文件不存在、路径含未转义空格时，预检会在导出前拦下，不会静默丢图。

### 2.19 代码块内 `:::` 包裹误检测

症状：预检把代码块内部的 `%% 样式名` 当成真的样式行来校验。
原因：脚本未跟踪代码块围栏状态，将代码块内的示例包裹误认为正文包裹。
`src/md_to_word/validator/check.py` 已跟踪代码块围栏状态，代码块内部出现的 `%% 样式名` 不会被误检测。

### 2.20 含目录的文档每次打开都弹「是否更新这些域」

**不是故障，是有意保留的行为**。目录域带 `w:dirty="true"`（`src/md_to_word/preprocessor/markers.py` 写入），
Word 见到脏域就询问一次，点「是」当场把页码算好。

这个提示**不会因为保存过就消失**（域可能引用外部文件，Word 出于安全不记住选择），
所以每次打开都会问。

去掉 `dirty` 就不再弹窗，代价是目录只剩占位文字「（打开文档后目录会自动生成）」，
必须手动 `Ctrl+A` → `F9` 才有内容。两害相权，保留弹窗。

### 2.21 读参考 .docx 为什么不能直接用 python-docx

`src/md_to_word/template/extractor.py` 走纯 XML，是因为这些格式在 python-docx 的 API 层够不着：

| 格式 | 真实位置 | API 读成什么 |
|:--|:--|:--|
| 中文字体 | `w:rFonts/@w:eastAsia` | `font.name` 只有西文槽 |
| 首行缩进 2 字符 | `w:ind/@w:firstLineChars` | `None` |
| 行距固定值 / 最小值 | `w:spacing/@lineRule` | 两者都是 Length，分不开 |
| 段落下边框、页码格式、表格边框、校对语言 | 各自的 XML 节点 | 没有 API |

### 2.22 图号为什么不支持 `{#fig-xxx}` 自动编号

本技能的交叉引用只覆盖公式（`{#eq-x}` + `@eq-x`）。图与表没有自动编号：图号手写在
题注里（`%% 图片题注 图 1 …`），表号手写在表题里。这样题注文字与正文里写的「如图 1 所示」
永远是同一个人写的，不会出现编号对不上。

### 2.23 目录条目样式必须声明成 Word 的**内置**样式

Word 更新目录域时按自己的内置定义重建条目样式，自建样式（`customStyle="1"`、大写 `TOC 1`）上写的
字体、字号、加粗、行距全部被覆盖。生成器（`template/core.py::_ensure_builtin_toc_style`）
因此去掉 `customStyle`，`styleId` 用 `TOC1/2/3`、`w:name` 用小写 `toc 1/2/3`；
`tests/test_template_toc.py` 断言这三条是内置形态。

### 2.24 单元格的对齐被表格分隔行盖掉

症状：格式文件写了 `紧凑：… 居中`，导出的表格单元格仍然靠左。

原因：Markdown 表格的分隔行（`|---|---|`）带对齐语义，写出器**逐列**把解析结果写成单元格
段落上的直接格式 `<w:jc>`。Word 里直接格式优先于样式，所以「紧凑：」里的对齐永远输。更麻烦的
是 `|---|` 本来的意思是「没表态」，被解析成 `left` 之后就从默认值变成了一道指令——作者没写过
这句话，产物却被它决定。这条错误是静默的：导出不报错，导出后对账也不查单元格对齐，只有真的
把 `紧凑` 写成居中的人才会撞上。

解决：`model/reader.py::_alignments` 对没写冒号的列返回 `None`（不表态），
`writer/docx_writer.py` 拿不到值就不写 `w:jc`，段落只剩 `pStyle`，对齐回到 `Compact` 样式；
显式写了 `:--:` / `--:` 的列照写直接格式——那是作者在分隔行上的明确表态，本来就该压过样式的
默认值。`tests/test_docx_writer.py` 两侧都钉住：普通分隔行的表格里不出现 `w:jc`，带冒号的
照旧落成 center / right。

### 2.25 灌进学校模板：七条只在渲染时才暴露的规矩

`md_to_word/template/base_inject.py`（`--base-template`）以学校模板为底模注入正文。反过来做——把封面拼进
我们的产物——坐标能对上，但**空白页会丢**：学校封面靠一堆空段落撑位置，文档级设置差一点点就错页。
所以方向只能是"以对方为底"。

以下七条全部是实测踩出来的，每条对应一次「Word 报文件损坏」或「整页位移」：

1. **样式名也要改**，不只是 ID。同名不同义的两条样式，Word 会挑错那一条，整页行高随之改变——
   表现为"空白页凭空消失"，从任何报错里都看不出来。
2. 一种类型只能有一个 `w:default="1"` 的样式，多一条 Word 判损坏。
3. 脚注/尾注部件要一起搬并重编号；底模没有该部件时得新建（含 -1/0 两个分隔符）。
   引用留下、部件没有 → Word 判损坏。
4. 编号定义要搬并重编号，`abstractNum` 必须全部排在 `num` 之前。写回时 **XmlPart 认 `_element`**，
   写 `_blob` 会静默丢弃（列表退化成 `1. 2.`）。
5. 页眉页脚部件按关系重挂；部件里的 `pStyle` 与 `STYLEREF "样式名"` 要跟着改名，否则双线页眉失效。
6. **「不要页眉」不能靠不写引用**：不写等于沿用上一节。接在别人模板后面必须给一个空页眉部件，
   且 `default / even / first` 三种都要给——开了奇偶页不同时，只给 default，偶数页仍会继承别人的页眉。
7. 页面几何各用各的：封面用它自己的 `sectPr`。

**验收分两层，缺一层说一层**：

- *结构*（跨平台）：前置件逐节点字节一致、原件样式/编号/主题一样不少、样式不重名且每种类型只有一个
  默认、脚注引用可解析、**每个 `r:id` 都解析得到且类型对得上**、body 末尾是 sectPr。保证"没动封面"。
- *版面*（要有 Word）：两边都渲染，逐词比前置件页面的坐标。保证"排出来也一样"。基准**不能**是
  "把前置件单独切出来"——实测切出来会多一页，前置件不是自足的；用正文里的句子定位边界再比它前面的页。
  哨兵必须**先证明不在前置件里**：学校模板常带示例目录，「第一章 绪论」既在目录里也在正文里，
  撞上就会把正文起点算到封面上——轻则少比几页，重则把正确的切点判成错的。所以候选给一串，
  用原件自己的渲染结果剔除掉在前置件里出现过的。

验不过就删掉产物，不产出"看着能用"的文件——它能当正式功能用，靠的是这一条，不是"实验性"三个字。
没有本机 Word 时只有结构那一层；PDF 渲染在 macOS 上用本机 Word，在 Linux/服务器上可用
LibreOffice（`--renderer libreoffice`：UNO 刷新索引后导出，域会展开、分页是它自己算的近似值）。
底模逐页比对仍只认本机 Word：**成功日志由验真结果决定，不由文案决定**，没排过版就只说
"逐节点一致"，不说"逐页一致"。


### 2.26 词内星号：判据只写了一半

症状：`(1*S*,2*R*)-4` 与 `y = 4054.1*x*` 的星号原样印出，同篇稿里 `(4″*R*)`、`*S*-adenosyl`
却是斜体——同一种记法一半生效，导出无提示。

原因：为防乘号 `2*3*4`、`a*b*c` 被吃成斜体，强调边界上加了「开符左边是字母数字就不算强调」。
乘号的特征却是**两头**都紧挨字母数字；只判左侧，化学记法与系数的开符左边同样是数字，一起被判成字面。

解决：`_emphasis()` 把判据补成两侧=字母数字才算乘号，其余恢复强调（中文紧邻不受影响）。
CommonMark 允许词内 `*`（`5*6*78`），本工具**故意**不跟：乘号变斜体是产物上看不出来的静默错。
剩下的字面星号不再无声——`unparsed_stars` + `literal_asterisk_issues` 用**解析器同一条正则**
判断哪些星号已被吃掉，残下的若仍有 `*文字*` 配对就提醒一行（不阻断），并给出 `\*` 出路；
符号注靠「开符后不能是空白」天然放过。

通则：**判据要覆盖形态的两端；判据只能有一份**——预检另写一套正则判断「星号是不是语法」，
迟早和解析器对不上。

已知边界：加粗与斜体共用一段 `***`（`**a *b***`）切不开——正则按分支配对，分不了三颗星的
连写（CommonMark 靠 delimiter run 才能分）。这类仍是字面星号，但残符提醒会出声：贴着已解析
标记的孤星也算可疑。写成 `**a *b* c**` 可避开。

### 2.27 表格没有段前段后

段落有 `w:spacing` 的 before/after，表格没有——`w:tblPr` 里没有任何「表前/表后留白」。Word 里
手工做这件事只有三条路：把留白加在**后一段**的段前；在表格后面敲一个空段落，把它的行距设成固定值；
或者把表格改成「文字环绕」的浮动表格，用定位里的「距正文」。第三条会把表格提出文本流，分页不再
由内容决定，与"导出确定"冲突。第一条会改掉全文的正文段前——作者只想让这一处留白。

所以只有第二条能用，引擎也是这样做的：`表后间距N磅` → 表格之后一个 `lineRule=exact`、
`w:line=20N` 的空段落。**固定值是这个做法成立的关键**：空段落的高度只由它自己的行距决定，
与字号、与样式继承来的行距都无关，声明 6 磅就正好 6 磅。

表注是表格的一部分（`Table Note` 紧跟表格），垫片落在它之后——否则被撑开的是表格与它自己的注。
文档以表格收尾时没有「之后」，不垫；对账也照这个判。

留白为什么不做默认值：写多少是排版判断，不是引擎能推出来的。预设里可以写，那也是一次显式声明。

### 2.28 公式里「看起来是空」的东西不是空

症状：`$0.893~1.092$` 在 Word 里变成 `0.8931.092`，`\,` `\;` `\quad` 一起没有。

原因：MathML→OMML 有两个 handler 在「判空」时用了 `strip()`——`_text_run` 把只含空白
的原子当占位符丢掉，`_on_mspace` 干脆 `return []`。占位符确实要丢（`<mi/>`、`<mo/>`
照直转换会在 Word 里留下看不见但占位的方框），但 `~` 变来的**不换行空格**也满足
`strip()==""`，跟着一起没了。`\,` 走的是另一条路：`<mspace>` 根本没有落成任何东西。

解决：判据只能是「元素里没有字」（`text is None or text == ""`），不能是「去掉空白后为空」；
`<mspace>` 按宽度换算成空格字符（1/6 em → U+2009、1/4 em → U+2005、1 em → U+2001），
负间距（`\!`）没有对应字符，按不占位处理。数学模式里的普通空格照 LaTeX 的规矩仍然不排版。

**加了一道转换后对账**（`_check_conserved`），但只比两样守恒量：字母数字的多重集、
纯空白 run 的处数。逐元素比对做不了，实测过——括号落成 `m:d` 的 `begChr`、求和号落成
`m:nary` 的 `m:chr`、`\hat{\theta}` 的重音落成组合字符，元素与输出从来不是一对一；照
「每个元素都要在输出里找到」去查，每条带括号的公式都会误报。

### 2.29 参考文献的 `[1]` 与正文之间那点空

症状：`[1]张三. …`，序号贴着条目正文。CSL 的 `<layout>` 里序号后面**故意不写空格**，
靠 `second-field-align="flush"` 让排版器把序号排成独立一栏；本引擎原本把这个属性当段落
直接格式剥掉，要求文件又只管缩进与行距——三方都没补这个分隔。补一句实情：`citeproc-py`
解析它、渲染时不理，把属性原样加回去，产物也一个字不变。

解决：剥掉的只该是**格式**那半，结构那半要留。`csl_clean` 不再去掉 `second-field-align`，
`citations` 读到它就按 citeproc 自己的分片边界（`entry[0]` 就是第一个字段）补一个制表符，
写出器把制表符落成 `<w:tab/>`。`参考文献` 写了悬挂缩进时制表位正落在缩进处，首行与折行
对齐成一列——正是 `second-field-align` 的效果。分片边界不用正则猜，`[1]` 长什么样由样式
自己决定。

---

### 2.30 文档级设置只有一份：单独导出可配，灌入底模则让位于底模

`docDefaults`、`w:compat`、`w:characterSpacingControl`、`w:mirrorMargins`、主题，这几样都是
**整份文件一份**，没有按节分叉的写法。前置件和正文从两份文档里来，取值不同时只能选一边。

**已经解耦并纳入格式规约的两项**（单独导出由 `format.txt` 决定）：

1. **`w:characterSpacingControl`（标点压缩）**：不再绑定死在 `apply_proofing_language` 里，而是由
   `apply_punctuation_compression(doc, mode=spec.punctuation_compression, proofing_lang=spec.proofing_lang)` 决定：
   - 格式文件显式声明 `标点压缩：压缩/不压缩/压缩含日文假名`（`Punctuation Compression: compress/none/kana`）时优先按声明写入；
   - 未写时按 `校对语言` 走地区默认：`zh-CN` → `compressPunctuation`（与简体中文 Word 一致，每行多排约一字），
     **`zh-TW`/`zh-HK`/`zh-MO`/`zh-hant` 与 `en-*` → `doNotCompress`**（保留繁体中文全角居中标点不被压成半角），
     `ja-*` → `compressPunctuationAndJapaneseKana`。
2. **`w:mirrorMargins`（对称页边距 / 双面装订镜像）**：由 `apply_mirror_margins(doc, spec.mirror_margins)`
   按 `对称页边距：开/关`（`Mirror Margins: on/off`）写入，与原生 `w:pgMar/@w:gutter` 协同工作。

**使用 `--base-template` 灌入时，文档级设置仍整体归底模**：

| 设置 | 后果 |
|:--|:--|
| `w:mirrorMargins`（双面装订镜像） | 它不改变风格，它**改变每节 `pgMar` 的含义**。底模开着而格式文件没开时，左右页边距会在对开页镜像——偶数页正文整块左右移 28pt |
| `compatibilityMode`（15 / 14） | 断行细节不同，整篇的分页会挪 |
| `w:characterSpacingControl`（标点压缩） | `settings.xml` 只有一份，以底模为准 |
| `docDefaults` 里的 `w:sz` | 底模未清且我们未显式声明字号的样式会继承到它 |

实测过把底模的 `settings.xml` 硬改成格式文件的配置：封面第 2 页会直接挪位而被逐页验真拒收。
**所以定案清晰**：

- **单独导出**（无 `--base-template`）：`w:mirrorMargins`、`w:characterSpacingControl`、`w:pgMar/@w:gutter` 全部由 `format.txt` 控制并写入对账；
- **灌入底模**（`--base-template`）：底模的前置节和全局 `settings.xml` 原封不动，正文节的样式、纸张与边距数值由 `format.txt` 控制。

所以 `--base-template` 的产物，正文的换行位置、对开页的左右边距会和单独导出有出入。写在手册
§9.3 里，不做成选项。

`tests/test_base_inject_render.py` 只验前置件，不验正文：正文的换行位置本来就会变，拿它当判据
会把每一份都判成失败。正文那一侧能确定的是**引用完整**——`_check_style_refs_resolvable` 保证
正文和页眉页脚引用的每条样式都在 `styles.xml` 里（改名漏一处，Word 会悄悄退回普通段落，
字体行距全丢，而包是完整的）。

### 2.31 目录与章名页眉的正交声明（不再隐式升级 `References Title`）

过去写出器把 `_CHAPTER_LEVEL_STYLES = ("References Title",)` 硬编码升为 `Heading 1` 以喂给 `{样式标题:Heading 1}`，并硬注 `outlineLvl=9` 来回避目录。这在用户只写正文报告时隐式生效，且在部分 Word 行为下与内置 `Heading 1` 的目录逻辑打架。现已收敛为**正交显式宣言 + 联动必填 + 单条标题退出**：

1. **正交开关**：目录（`加入目录`/`不入目录`）与页眉（`加入页眉`/`不入页眉`）拆开。声明目录样式时，已声明的 `摘要标题` / `参考文献标题` 须显式二选一；页眉使用 `{样式标题:Heading ...}` 时，同理须显式声明 `加入页眉` / `不入页眉`；两类结构都未用的普通文档零负担。
2. **Word Option 1 取舍（`TOC \o "1-N" \h \z \u`）**：标准 Word 目录域只按内置 `Heading 1..N` 抓取或 `\u` 大纲抓取，`Heading 1` 段落即使挂 `outlineLvl="9"` 仍可能进内置目录体系，故解析期直接拒绝 `不入目录 + 加入页眉`。确需某节不入目录又改页眉时，应以 `{{< section >}}` 切节控制。
3. **无状态猜测的包内元数据（`/customXml/mdw_meta.xml`）**：哪些样式声明了 `加入页眉`，在模板阶段随 JSON 元数据写进 `customXml/mdw_meta.xml`；写出器读取它来决定哪些段落需要以 `_adopt_style` 映射为 `Heading 1`（并抑制 `Heading 1` 自身带入的多余 `keepNext`/`keepLines`/`pageBreakBefore`/`pBdr`/非黑颜色）；`inspector` 核对元数据与段落实际 `pStyle`；`extractor` 反推草稿时若源文档含 `STYLEREF` 但无 `mdw_meta.xml`，保守写 `不入页眉` 并在末尾列待确认提示。
4. **单条 `#` 标题退出目录**：`# 致谢 {.unlisted}` / `# 致谢 {不入目录}` 落入动态克隆出的 `UnlistedHeading{N}`（`basedOn="Normal"`、`outlineLvl="9"`、完整拷贝 `Heading N` 视觉链）。保留章序与附录按章公式编号语义，且仍识别 `# 参考文献 {.unlisted}` 为文献插点。

## 3. 分发形态：一份实现，两个入口

| | pip 包 | 本仓库 |
|:--|:--|:--|
| 拿到什么 | `pip install md-to-word-docx` | 整个仓库，`src/` 就在里面 |
| 入口 | `md-to-word` 命令 | `SKILL.md` / `scripts/export.sh` |
| 事实从哪来 | 包内手册（`--contract` 给路径） | 同一份手册 |
| 更新 | `pip install -U md-to-word-docx` | `git pull` |

**代码只有一份，入口可以有几个**：`scripts/export.sh` 优先用自己所在目录的 `src/`，克隆后跑的就是
所见版本；版本号、词表、门禁判据只留在包里（`manual.md` 随 wheel 走），技能文件只写"按什么顺序做"。
冻结面只有命令与开关、退出码 `0/1/2/3`、`--json` 键名、稿件契约与要求文件词法；消息措辞与包内布局
不冻结——这解释了 `--json` 为什么必须存在：Agent 读键，不读会随语种变的中文。新入口都只是同一实现
的薄壳（命令行、`export`、技能目录、将来的 NPM 包）；要求改写实现的能力应该进包，不进壳。

## 4. 为什么是 AI 原生

使用者是 agent，不是人。判据因此不是「人能否操作」，而是「agent 仅凭一份文档能否把事做完」。下面四条
由这个判据推出，它们解释了这个仓库里的多数取舍。

**文档先于参数。** `--help` 只能罗列开关，表达不了「先做什么、读不懂去哪查、报错怎么改」。所以入口是
一份讲顺序的文档（`SKILL.md`），细节留在随包发布的手册里，由 `--contract` 给出路径。两者同版本，
升级引擎不需要同步技能文件。

**确定性优于宽容。** 一种写法只接受一种拼法，写错即报错并给出行号；不做「猜一个最接近的样式名」这类
容错。理由与 agent 是否可靠无关，而在错误形式的差别：人会卡住，agent 会产出**看起来正常**的产物。
容错会把这处错误变成静默结果，而报错能被立即改正——错误信息因此是交互的一部分，不是失败的证据。

**可机读优先。** 退出码固定为 `0/1/2/3`，`--json` 的键名固定，消息措辞随稿件语种变化。程序读键，
不读措辞；技能文件之所以能长期不改，靠的就是这一层。

**不为不存在的人工操作做优化。** 输入是一份格式要求文件，出错要按行号改稿；手工走一遍的成本高于在
Word 里直接调整。因此没有交互式向导与进阶提示，也没有为人工敲命令而设的别名。

结论：这是一个给 agent 使用的工具，与以自动化为主要使用方式的命令行工具同类；区别在于它的用法无法
由参数表表达，只能由文档表达。
