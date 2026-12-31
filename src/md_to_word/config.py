"""md_to_word.config — 配置与资源路径解析器。

提供预设目录、CSL 目录、基础模板等的统一定位逻辑。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

# 包所在目录
PACKAGE_DIR = Path(__file__).resolve().parent

# 内置预设名：不传 -f 时按稿件语种二选一。名字只在这里写一次，
# 命令、提示与 `init` 都从这里取。
DEFAULT_PRESET_ZH = "zh-academic"
DEFAULT_PRESET_EN = "en-nature"
_PRESET_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


def default_preset_name(lang: str) -> str:
    """按**稿件语言**取默认预设。消息语言（`--lang`）不参与这个判断。

    只在完全没给格式时用，而自动语种只有 `zh` 与 `en`。繁体版式必须显式选
    `--preset zh-tw-academic` 或提供格式文件，不能由脚本语言或字符启发式分配。
    """
    if lang == "zh":
        return DEFAULT_PRESET_ZH
    if lang == "en":
        return DEFAULT_PRESET_EN
    raise ValueError(f"no automatic preset for language: {lang}")


def get_presets_dir() -> Path:
    """包内预设目录 presets/。预设与资源都只随包发布，仓库里没有第二份。"""
    return PACKAGE_DIR / "presets"


def get_resources_dir() -> Path:
    """包内资源目录 resources/（CSL、底模、手册）。"""
    return PACKAGE_DIR / "resources"


def get_csl_dir() -> Path:
    """获取 CSL 样式文件目录 resources/csl/。"""
    return get_resources_dir() / "csl"


def get_base_template_path() -> Path:
    """获取纯净现代底模 pure_modern_base.docx。"""
    return get_resources_dir() / "pure_modern_base.docx"


def resolve_preset_path(preset_name: str) -> Optional[Path]:
    """根据预设名称（如 zh-academic、en-nature）返回预设文件路径。"""
    if not isinstance(preset_name, str):
        return None
    clean_name = preset_name.strip()
    if not _PRESET_NAME_RE.fullmatch(clean_name):
        return None
    presets_dir = get_presets_dir()
    target = (presets_dir / f"{clean_name}.txt").resolve()
    if target.parent != presets_dir.resolve() or not target.is_file():
        return None
    return target


def resolve_builtin_csl(name: str) -> Optional[Path]:
    """Return one of the 30 packaged CSL styles by exact file name, else None.

    The product surface accepts built-in styles only: they are normalised and
    covered by the citeproc-js differential. Paths, subdirectories and local
    files that happen to share a built-in name never resolve here.
    """
    if not isinstance(name, str):
        return None
    clean = name.strip()
    if not clean or clean != Path(clean).name or not clean.endswith(".csl"):
        return None
    csl_dir = get_csl_dir().resolve()
    # 按目录里的真实文件名逐字匹配：macOS/Windows 的大小写不敏感文件系统上，
    # `APA.csl` 也能命中 `apa.csl`，只用 is_file() 会让契约随平台变化。
    if clean not in {p.name for p in csl_dir.glob("*.csl")}:
        return None
    return (csl_dir / clean).resolve()


# 稿件没写 `csl:` 时的兜底引文样式。默认值必须**可预期**：同一份稿子今天与明天导出，
# 文献表要一样长、一样排。
DEFAULT_CSL_ZH = "chinese-gb7714-2015-numeric.csl"
DEFAULT_CSL_EN = "apa.csl"


# 常见「只有繁体才这么写」的字。不是完整的简繁对照表，只用来在自动选预设前
# 提醒一句：简体稿里偶尔出现一两个（人名、书名）很常见，所以要求至少命中 3 个不同字。
# 只收**字形与简体不同**的字。`網路` 的「路」、`處理` 的「理」、`檔案` 的「案」、
# `編輯器` 的「器」、`軟硬體` 的「硬」、`澳門` 的「澳」在简体里也这么写，收进来会让
# 「文件处理 / 网络 / 硬件」这类简体技术稿误报。
def looks_chinese(text: str, threshold: float = 0.05) -> bool:
    """正文是不是中文写的。

    只数**自然语言正文**里的汉字占比：`%% 表格题注`、`%% 图片题注` 这些样式名是词表的一部分，
    英文稿里也会出现；代码、frontmatter、URL、公式与引文键同样不是正文。中文技术稿里
    夹着大段英文代码时，代码不该把中文稿判成英文稿。行首 `%%` 的行整行跳过。
    """
    from md_to_word.utils.masking import mask_prose_noise

    text = mask_prose_noise(text or "")
    lines = [line for line in text.split("\n") if not line.lstrip().startswith("%%")]
    # `mask_prose_noise` uses "." as a placeholder; it must not dilute the ratio.
    dense = [ch for ch in "".join(lines) if not ch.isspace() and ch != "."]
    if not dense:
        return False
    cjk = sum(1 for ch in dense if "\u4e00" <= ch <= "\u9fff")
    return cjk / len(dense) > threshold


def lang_from_proofing(value: Optional[str]) -> Optional[str]:
    """格式文件的 `校对语言：` → 文档语言（`zh` / `zh-tw` / `en`）。

    格式文件一旦显式声明了语言，它就是这份文档的语言；稿件里夹一段中文引文或英文附录
    不该把它翻过去。没有声明时才按正文判定。繁体（zh-TW/zh-HK/zh-MO/zh-Hant）保留为
    `zh-tw` 一档：它只影响默认 CSL 的选择（见 `default_csl_path_for_lang`），
    写出器的语种分支把 `zh-tw` 当中文处理（`docx_writer` 以 `!= "en"` 判中文）。
    """
    if not value:
        return None
    v = str(value).strip().lower().replace("_", "-")
    if v.startswith("en"):
        return "en"
    if v.startswith(("zh-tw", "zh-hk", "zh-mo", "zh-hant")):
        return "zh-tw"
    return "zh"


def default_csl_path_for_lang(lang: str) -> Path:
    """按文档语言挑默认 CSL：简体中文走 GB/T 7714 数字制，繁体与英文走 APA。

    繁体预设（`zh-tw-academic`）的注释示例是 `apa.csl`/`ieee.csl`，故无显式
    `csl:` 时繁体稿默认 APA，不再悄悄落入简体 GB/T 7714。显式 `csl:` 永远优先，
    本函数只在未声明时兜底。
    """
    return get_csl_dir() / (DEFAULT_CSL_ZH if lang == "zh" else DEFAULT_CSL_EN)


def default_csl_path(text: str) -> Path:
    """按稿件的字种挑默认 CSL（没有格式语言可依据时的兜底）。"""
    return default_csl_path_for_lang("zh" if looks_chinese(text) else "en")


def default_crossref_prefixes(chinese: bool) -> dict[str, str]:
    """交叉引用前缀的默认值：`@eq-a` 该长成「式1」还是「Equation 1」。"""
    if chinese:
        return {"eq-prefix": "式"}
    return {"eq-prefix": "Equation "}
