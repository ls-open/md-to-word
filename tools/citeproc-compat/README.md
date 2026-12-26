# citeproc-js compatibility harness

用 citeproc-js 当 oracle，对同一份样式、文献库和引用序列做差分。它回答的是：

> 我们**已经声明支持**的 CSL 行为，在固定用例上是否和业界参考实现一致？

它不是 CSL 合规认证，也不追求 100% 覆盖。不可支持的构造仍由 `csl/features.py`
的 gate 明确报错；这里只覆盖通过 gate 的 in-text 样式和特性。

## 契约

- 单条用例：要么输出完全一致，要么在 `known-differences.json` 里有一条带理由和
  差异内容签名的记录。差异内容变了，签名对不上，同样失败。
- 用例通过但 allowlist 里还留着记录：测试失败，提示删掉过期条目。  
- 跑全部用例时，allowlist 里没有被任何比较命中的 key 也失败，防止用例改坏后
  放行记录悄悄失效。
- citeproc-js 返回的 warnings 视为失败；不允许参考实现报错而差分仍然通过。

- 新增差异默认失败；不允许“差不多”悄悄放行。  

- 不支持的特性不进入差分：gate 报错就是它的测试。

## 目录

```text
tools/citeproc-compat/
├── driver.py                 # 跑 Node、跑我们的引擎、归一化并比较
├── runner.cjs                # citeproc-js 的 job JSON → stdout 适配器
├── package.json              # citeproc 固定 2.5.0
├── package-lock.json
├── smoke.cjs                 # runner 的最小冒烟测试
├── cases/                    # 每条用例一个 JSON
├── styles/                   # 用例专用的最小 CSL fixture
└── known-differences.json    # 有意分歧，必须写理由和内容签名
```

`node_modules/`、`smoke-job.json`、`smoke-out.json` 已在 `.gitignore` 里。

## 安装

```bash
cd tools/citeproc-compat
npm install
```

`package-lock.json` 必须提交；CI 用 `npm ci`。

## 运行

全部用例：

```bash
python tools/citeproc-compat/driver.py
```

单条：

```bash
python tools/citeproc-compat/driver.py tools/citeproc-compat/cases/apa-basic.json
```

通过 pytest（默认跳过）：

```bash
MD_TO_WORD_COMPAT=1 pytest -q -m compat
```

CI 的 `compat` job 会安装 Python 测试依赖、执行 `npm ci`，再运行 `MD_TO_WORD_COMPAT=1 pytest -m compat`。

## 覆盖范围

`cases/all-styles.json` 用同一组显式标注 `language: en-US` 的英文条目覆盖全部 30 个
内置 in-text 样式（引用簇 + 文献表）；先固定条目语言，才能把样式差异与脚本推断分开。
逐条目语言（中文条目的 `等` / 英文条目的 `et al.`）和 CJK 排版是有意的第一方行为：
仍无法由共享英文条目消除的差异在 `known-differences.json` 逐条登记，专门的边界再由
`apa-chinese-et-al`、`gbt-author-date`、`springer-chinese-et-al` 单独比较。

`cases/edge-cases.json` 覆盖无作者、只有编者、同作者反序、定位符等于年份、
`suppress-author` 和中文条目，跑 APA / Chicago / Harvard / ISO 690 / MLA / Emerald /
GB/T 共 8 个样式。它的 allowlist 同时记录逐条目语言行为和 citeproc-js 的标点怪癖。

边界用例单独成文件，避免只靠单测锁行为：

- `sort-keys.json`：排序键保留空格、忽略标点，覆盖 APA / MLA / Chicago / GB/T
  中文条目；
- `numeric-collapse-gaps.json`：覆盖全部打印 `citation-number` 的样式，检查连续
  编号折叠、带跳跃的编号保留（如 `1–3, 5`）以及 `suppress-author` 不改变编号；
- `locator-ranges.json`：定位符范围、列表与多条范围（`3-5`、`3, 4`、`3-5, 8`），
  覆盖 APA / Chicago / MLA / Harvard；
- `after-collapse-delimiter.json`：用 `styles/after-collapse-delimiter.csl` 让
  layout delimiter 与 `after-collapse-delimiter` 不同，检查组内与折叠组后的分隔符。
- `chicago-contributors.json`：编者 + 译者同时在场的 `substitute` / `<choose>` 候选；
- `mla-substitution.json`：MLA 的 `subsequent-author-substitute` 与 et-al 截断比较；
- `given-name-disambiguation.json`：无 `initialize-with` 展开全名、GB/T 姓名顺序；
- `iso-numeric-locators.json`：ISO 690 数字制带定位符时的 `after-collapse-delimiter`；
- `ieee-online-report.json`：IEEE 报告 URL 的 `[Online]. Available`；
- `et-al-sort.json`：ACM / MLA 的宏排序键 et-al 截断；
- `journal-series-letters.json`：对 6 套会在期刊文献表直接渲染 `container-title`
  title case 的内置样式对拍 `Part C`、`Part A`、`Journal of Physics A`，锁住已有
  大写不被停用词降级；
- `textcase-matrix.json`：用 `styles/text-case.csl` 对拍 title case 的词法组合，
  覆盖停用词、已有大写、缩写、品牌、连字符复合词和 `:?!` 后的首词。整段全大写
  折叠与多词停用短语按项目采用的 CSL 1.0.2 规则由 `tests/test_csl_text_case.py`
  单独锁定，不在差分里制造预期差异。Unicode 连字符（U+2010/U+2011）也走同一
  复合词规则，由单测锁定；citeproc-js 2.5.0 不把这两个字符当作复合词边界。

## 用例格式

```json
{
  "name": "apa-basic",
  "style": "apa",
  "locale": "en-US",
  "items": [ { "id": "smith2020", "type": "book", "...": "..." } ],
  "citations": [
    { "items": [ { "id": "smith2020" } ] },
    { "items": [ { "id": "smith2020", "locator": "12", "label": "page" } ] }
  ]
}
```

- `style`：内置样式名（`apa` → `src/md_to_word/resources/csl/apa.csl`），或相对
  `tools/citeproc-compat/` 的 `.csl` 路径（用例专用样式放在 `styles/`）。
- `styles`：可选。一个共用条目集要跑多个样式时，用数组代替 `style`：
  `["apa", {"style": "chinese-gb7714-2015-author-date", "locale": "zh-CN", "lang": "zh"}]`。
  每个样式单独比较，pytest 也按样式逐个报告；命令行走 `--only-style <名字>`。
- `locale`：必须是内置 locale，例如 `en-US`、`zh-CN`。
- `items`：CSL-JSON 数组。
- `citations`：按正文顺序排列的引用簇；每簇 `items` 里的字段会传给两边：
  `id`、`locator`、`label`、`prefix`、`suppress-author`。
- `narrative` 不参与差分：它是 md-to-word 的正文扩展，不是 CSL 行为，用单元测试锁。
- `bibliography` 默认为 `true`；如果样式没有文献表，可以显式关掉。

Node runner 会按引用首次出现顺序注册条目；citeproc-js 会把所有注册条目都放进
文献表，而我们的引擎只放被引条目，所以不能把 `items` 全量注册。

## 比较方式

两边都归一化成 `(text, flags)` run：

- flags：`bold`、`italic`、`superscript`、`subscript`；
- HTML 标签和 `span[style]` 映射到同一组 flags；
- 数字制文献表的 `[1]\t` 首字段分隔符会被去掉（citeproc-js 没有这个 tab）；
- NFC、NBSP/窄 NBSP 折成普通空格，首尾空白去掉。

暂不比较：

- 版式：缩进、行距、分页、`display="indent"`；
- Word 写出层：书签、域、TOC；
- `small-caps`、`underline`：我们的 run 目前不表达这两种格式，属于已知写出层
  限制，不能用“文本一致”掩盖；
- 叙述式引用。

## 有意分歧

`known-differences.json` 是扁平 map，key 形如：

```text
gbt-author-date::order
apa-basic::citation::0
apa-basic::bibliography::smith2020
```

value 是对象，必须同时写清楚“为什么保留我们的行为”和这条差异的内容签名：

```json
{
  "case::citation::0": {
    "reason": "为什么保留我们的行为，最好指向手册或单元测试",
    "signature": "64 位十六进制 SHA-256"
  }
}
```

`signature` 是归一化后 `(citeproc-js 输出, md-to-word 输出)` 的 SHA-256。只允许
**已经确认**的分歧进入；不要用它吞掉未定位的差异。差异内容变了会报出当前签名，
确认新输出仍是有意行为后再更新签名。只跑部分用例时不会检查未执行的 allowlist
条目；完整运行（不带参数、不带 `--only-style`）会检查每个条目都被命中。

## 加用例的顺序

1. 先写一个失败用例，确认差异真实存在；
2. 判断是哪一边的问题：我们的 bug、citeproc-js 的怪癖、还是有意分歧；
3. 我们的 bug → 改引擎，用例留着防回归；
4. 有意分歧 → 加 allowlist 理由，并补一条单元测试锁住行为；
5. citeproc-js 怪癖 → 记录理由，保留我们的行为，不要为了对齐而学它。

## 版本

- citeproc-js：`2.5.0`（`package.json` 精确固定）。
- 只作为开发期工具，不进入 wheel，也不是运行时依赖；它的许可是
  `CPAL-1.0 OR AGPL-1.0`，因此不随包分发。
