<!-- mcp-name: io.github.ls-open/md-to-word -->

# md-to-word

[![Skill: Nature Skills](https://img.shields.io/badge/Skill-Nature%20Skills-d9381e?logo=github&logoColor=white)](https://github.com/Yuan1z0825/nature-skills/tree/main/skills/nature-paper2word)
[![Listed in Academic Research Skills](https://img.shields.io/badge/Listed-Academic%20Research%20Skills-0969da?logo=github&logoColor=white)](https://github.com/Imbad0202/academic-research-skills/blob/main/THIRD_PARTY.md#listed-projects)
[![Featured in Chinese Indie Dev](https://img.shields.io/badge/Featured%20in-Chinese%20Indie%20Dev-238636?logo=github&logoColor=white)](https://github.com/1c7/chinese-independent-developer/blob/master/.github/pages/README-Programmer-Edition.md)
[![ls-open/md-to-word MCP server](https://glama.ai/mcp/servers/ls-open/md-to-word/badges/score.svg)](https://glama.ai/mcp/servers/ls-open/md-to-word)
[![Release](https://img.shields.io/github/v/release/ls-open/md-to-word)](https://github.com/ls-open/md-to-word/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://github.com/ls-open/md-to-word/blob/main/LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-brightgreen.svg)](https://www.python.org/)

[English](https://github.com/ls-open/md-to-word/blob/main/README_EN.md) | **简体中文** | [在线样张预览](https://ls-open.github.io/md-to-word/)

**改稿只改纯文本，交稿随时重编规范 Word（`.docx`）。**

面向学位论文、期刊投稿、技术报告、正式公文等**需要反复改稿的长文档**，也可作为 AI Agent 的确定性排版引擎。

Markdown 适合反复改稿，但论文和长报告最终通常仍要交 Word。常见导出工具容易出现格式漂移、公式不可编辑、表格跨页丢表头等问题。`md-to-word` 补上的正是导出兜底这一环——改字交给 AI，回查交给 Git，交稿时随时重新编译成规范 `.docx`。

<p align="center">
  <img src="https://raw.githubusercontent.com/ls-open/md-to-word/main/docs/assets/demo.gif" alt="md-to-word 演示：从 Markdown 编译为 GB/T 7714 与 APA 7 规范 Word" width="880">
  <br>
  <sub>演示：在 AI 智能体中调用 md-to-word</sub>
</p>

---

### 成品效果

以下为真实导出的 Word 样张（[在线样张页](https://ls-open.github.io/md-to-word/) 可直接下载 `.docx` 核对）：

| <a href="https://github.com/ls-open/md-to-word/blob/main/demo/00_quickstart/hello.docx"><img src="https://raw.githubusercontent.com/ls-open/md-to-word/main/demo/00_quickstart/page-1.png" width="220"></a> | <a href="https://github.com/ls-open/md-to-word/blob/main/demo/01_chinese_thesis/thesis_sample.docx"><img src="https://raw.githubusercontent.com/ls-open/md-to-word/main/demo/01_chinese_thesis/page-1.png" width="220"></a> | <a href="https://github.com/ls-open/md-to-word/blob/main/demo/02_modern_report/report_sample.docx"><img src="https://raw.githubusercontent.com/ls-open/md-to-word/main/demo/02_modern_report/page-1.png" width="220"></a> | <a href="https://github.com/ls-open/md-to-word/blob/main/demo/03_english_paper/paper.docx"><img src="https://raw.githubusercontent.com/ls-open/md-to-word/main/demo/03_english_paper/page-1.png" width="220"></a> |
|:--:|:--:|:--:|:--:|
| **最小起步样例**<br>一页纸最短路径 | **中文学位论文**<br>目录域 / 罗马页码 / 章名页眉 | **现代技术报告**<br>全网格表 / 引用块 / 彩色标题 | **英文期刊投稿**<br>APA 作者-年份制 / 交叉引用 |

> 另含繁体中文期刊、党政机关公文（GB/T 9704）与 APA 7 学生论文样例，7 套源码与成品见 [demo/](https://github.com/ls-open/md-to-word/tree/main/demo)。

---

### 快速开始

#### 1. AI 智能体（Claude Code / 终端 Agent）

不用自己背格式规则——直接告诉 AI 你的排版要求，它会自动调用本工具并按提示修正：

```bash
npx skills add ls-open/md-to-word
```

*若已集成 [Nature Skills](https://github.com/Yuan1z0825/nature-skills)，直接说“把论文导出为 Word”或“按学校规范排版”即可自动触发。*

#### 2. 终端命令行（生成 `.docx` 不依赖 Pandoc / Quarto / Office）

```bash
pip install md-to-word-docx
md-to-word init
md-to-word hello.md -f format.txt -o hello.docx
```

*没有格式文件时，可直接用内置预设快速出稿：`md-to-word hello.md --preset zh-academic -o hello.docx`。*

#### 3. Python 包

与 CLI 共用同一条导出和验证流水线，进程内返回 `ExportResult`：

```python
from md_to_word import export, read_export_info, validate

result = export("hello.md", "hello.docx", preset="zh-academic")
if not result.ok:
    raise RuntimeError("\n".join(result.errors))

checked = validate("hello.md", preset="zh-academic")  # 等价于 --validate-only
info = read_export_info("hello.docx")                 # 读取成品内嵌的构建与 Git 记录
```

#### 4. 桌面端 MCP（Claude Desktop / Cursor）

```json
{
  "mcpServers": {
    "md-to-word": {
      "command": "uvx",
      "args": ["--from", "md-to-word-docx[mcp]", "md-to-word-mcp"]
    }
  }
}
```

---

### 核心优势

- **内容与格式分离**：正文写在 Markdown，排版规则写在纯文本 `format.txt`（或内置预设）。换刊或换模板时，改规则后重新导出即可。
- **输出 Word 原生对象**：双击可编辑的 OMML 数学公式（绝对居中、编号右对齐）、可声明跨页重复表头的三线表、独立分节页码（罗马/阿拉伯）、动态目录域与随章页眉。
- **30 套 CSL 引文样式**：内置 GB/T 7714、APA、Nature、IEEE、《社会学研究》等 30 份经测试的样式，`csl:` 只接受这些内置样式的精确文件名；优先推荐 `CSL-JSON`（Zotero 等直接导出），也支持 `.bib`；简体中文著者—出版年制支持汉语拼音排序。
- **确定性编译与质量门禁**：导前语法预检、导后防丢核对、使用底模时的 XML 对账；语法与格式不合规时带行号报错中止，方便人类与 AI Agent 闭环修正；同一输入的正文、样式与对象确定性生成，每次导出嵌入不含路径和提交说明的构建信息。
- **自描述的 Word 成品**：`md-to-word info 稿件.docx` 可读取导出时间、构建标识、格式哈希，以及可选的 Git 提交号和所用输入是否全部纳入该提交。提交说明、作者、路径和分支等敏感信息不写入。

---

### 文档与适用边界

- **上手与完整规则**：[中文快速指引](https://github.com/ls-open/md-to-word/blob/main/src/md_to_word/resources/guide_zh.md) · [完整使用手册](https://github.com/ls-open/md-to-word/blob/main/src/md_to_word/resources/manual.md)（含全部语法、已有学校 `.docx` 模板保留封面/反推草稿、`--validate-only` / `--json` / `--contract` 等完整接口）。
- **适用边界**：普通表格用 Markdown 管道表，合并单元格改用严格 HTML 表格语法，仍走同一个导出命令。视觉版式、Word 原生操作和引文能力边界以[使用手册](https://github.com/ls-open/md-to-word/blob/main/src/md_to_word/resources/manual.md)为准；正式交付前用 Microsoft Word 打开核对版面。
- **需要其他 CSL 样式**：若常用期刊或出版社样式不在清单内，可在 [GitHub Issues](https://github.com/ls-open/md-to-word/issues) 提交需求，注明期刊名称，并附样式链接或 CSL 文件与典型引文。新增样式会先纳入内置清单并完成测试再发布，因为未经完整测试的 CSL 可能在没有提示的情况下产生排版偏差；急用时可先选最接近的内置样式，导出后在 Word 中局部调整。

---

### 协同生态

- **[Nature Skills](https://github.com/Yuan1z0825/nature-skills)**：科研论文全流程写作 Agent 技能集。本项目的技能版已收录于该仓库（即 `nature-paper2word` 技能），负责终稿阶段的规范 Word 编译交付。
- **[Academic Research Skills](https://github.com/Imbad0202/academic-research-skills)**：由五个研究技能组成、采用十阶段流水线的学术研究框架。本项目被收录在其第三方项目列表中，可用于将 Stage 5（FINALIZE）产出的 Markdown 草稿与参考文献编译为规范 `.docx`。
- **[中文独立开发者](https://github.com/1c7/chinese-independent-developer/blob/master/.github/pages/README-Programmer-Edition.md)**：收录于程序员专刊精选独立项目。

---

### 许可与第三方声明

本项目采用 [MIT License](https://github.com/ls-open/md-to-word/blob/main/LICENSE)。

内置 CSL 引文引擎位于 `src/md_to_word/csl/`，由项目直接维护；早期版本派生自 [citeproc-py 0.12.2](https://github.com/brechtm/citeproc-py)，按 BSD-2-Clause-Views 许可保留署名与许可全文（[src/md_to_word/csl/LICENSE](https://github.com/ls-open/md-to-word/blob/main/src/md_to_word/csl/LICENSE)）。内置 CSL 样式来自 [citation-style-language/styles](https://github.com/citation-style-language/styles)，CSL locale 来自 [citation-style-language/locales](https://github.com/citation-style-language/locales)，均为 CC BY-SA 3.0。完整清单与许可见 [THIRD_PARTY_NOTICES.md](https://github.com/ls-open/md-to-word/blob/main/THIRD_PARTY_NOTICES.md)。
