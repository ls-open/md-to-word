# scripts/ —— 开发与验收工具

这些脚本**不进包**：用户拿到的是 `pip install "md-to-word-docx>=6.2.0"` 之后的 `md-to-word` 命令。脚本把包内
已有的能力转成命令行或黑盒验收，供仓库内调试与发布检查使用；产品能力仍在 `src/md_to_word/`。
详细用法看各脚本的 `--help`。

| 脚本 | 做什么 | 等价的包内命令 |
|:--|:--|:--|
| `export.sh` | 导出。先用仓库里的 `src/`，没有源码时退回已安装的 `md-to-word` | `md-to-word` / `python3 -m md_to_word` |
| `acceptance.sh` | **发版前的安装验收**：建 wheel → 干净 venv 安装 → 跑 --version/--contract/init/导出/--json/--pdf/反推与 AI 操作员黑盒场景 | —（这一步只有安装后才成立） |
| `ai_operator_acceptance.py` | **AI 操作员黑盒回归**：多模板重复导出、罕见格式、分层诊断、失败保旧、CLI/Python/MCP 身份、Git 与 `info` 读回 | —（可用 `--cli` 指向任意已安装入口） |
| `release.sh` | **发版一条命令**：升版本号 → 重出七份样例 → 重建样张页 → 跑门禁 → 提交并打 tag。推远端/发 PyPI/建 GitHub Release 要显式加 `--push` / `--publish` / `--release`；对外发布先推 main，等同一提交的远端 CI 全绿，再推 tag；`--publish` 自动跑安装验收。发布说明用 `--notes-file` 给，不给则按提交标题自动生成 | —（编排上面这些步骤） |
| `runtime_dependencies.py` | 从 `pyproject.toml` 读取依赖下限：检查当前解释器，或输出 CI 最低版本安装清单 | —（`export.sh`、`release.sh` 与 CI 共用） |
| `pdf_pages.py` | PDF 逐页转 PNG（pypdfium2，确定性写出），供发版与样例页图使用 | —（与导出时 PDF 图栅格化同一渲染器） |
| `coverage.sh` | 本地覆盖率诊断：跑默认测试集并输出包内模块的 term-missing 报告（跳过已全覆盖的模块），不设阈值 | —（诊断工具，不是门禁） |
| `read_reference_docx.py` | 从参考 `.docx` 反推 `format.txt` 草稿 | `md-to-word-template` |
| `check_md.py` | 单独跑导前预检 | —（每次导出都会跑） |
| `bib_lint.py` | 单独体检 `.bib`：重复键、缺字段、作者没用 `and` 分隔、缩写没保护 | —（导出前自查，不进导出流程） |
| `normalize_csl.py` | 规范化内置 CSL（剥掉 `<bibliography>` 上的直接格式属性） | —（维护新增或更新内置样式时执行，导出不接收外部 CSL） |
| `docx_diff.py` | 语义级比对两份 docx：剥掉 `rsid`/`paraId` 这类随机 ID 后逐行 diff | —（排错专用） |
| `create_pure_modern_base.py` | 重新生成 `src/md_to_word/resources/pure_modern_base.docx` | —（底模已随包发布） |

## 测试分层

- 默认（无 Word、无本地模板数据）：`pytest -q -m "not word and not localdata"`
- 发版前有 Word 的机器：`pytest -q -m word`（目录展开、底模逐页、跨页表头）
- 本地真实底模：`pytest -q -m localdata`（依赖被 gitignore 的 `testdata/base_templates/`）

## 视觉核验的轻重

全篇逐页翻看不现实，改一个错字就渲染也浪费。按改动面决定：

| 改了什么 | 怎么做 |
|:--|:--|
| 正文文字、错别字 | 不渲染。导出后的对账已经比过样式与数字 |
| 要求文件、大表格、长公式、CSL | 渲染并只看受影响的那几页 |
| 正式提交前 | 完整渲染一次，按下面四点抽查 |

四点抽查（直击风险截面，不翻全篇）：

1. **首页**：大标题居中、摘要与关键词、首段与次段的缩进对比、"首页不同"是否生效；
2. **最宽的表**：表格两端在版心内、数字列对齐、跨页处表头重复且没有断行错位；
3. **公式与图密集页**：公式居中且编号靠右、图片不变形、图题与图同页；
4. **参考文献起止页**：页眉章名（`STYLEREF`）不出「错误!未找到引用源」、页码连续、悬挂缩进平整。

**为什么必须用 Word**：目录、页眉章名、页码都是域，只有 Word 会把它们真正展开；LibreOffice 能转
PDF 但不展开域，核对这些内容时不能用。Word for Mac 是沙箱应用，脚本先把文件拷进它的容器目录再渲染，
避免逐次弹窗；中转文件带进程号并在退出时清理。抽查页面转图用 `scripts/pdf_pages.py`（pypdfium2，
确定性 PNG 写出），不要用 PyMuPDF——内嵌字体容易报乱码。
