"""md_to_word.utils.masking — 行号安全的文本掩码。

把「不该被当成正文」的部分换成等量换行：内容不参与后面的检查，行号一个不挪。
预检（validator）、防丢内容（audit）、方言检查（utils）、清理器（preprocessor）四层
都要用同一份判据，各写一份就会出现「同一份稿子，两层给出不同结论」。

单独成一个模块而不是挂在哪一层上：这四处互相导入，放在任何一处都会绕出循环导入。
"""

from __future__ import annotations

import re

from md_to_word.utils.text_syntax import INLINE_CODE_PATTERN

HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)

# 与读取器共用同一套行内代码判据。
_INLINE_CODE_RE = re.compile(INLINE_CODE_PATTERN)
_URL_RE = re.compile(r"https?://\S+")
_MATH_BLOCK_RE = re.compile(r"\$\$.*?\$\$", re.DOTALL)
# 行内公式的唯一判据：开 `$` 后不是空白，闭 `$` 前不是空白、后面不紧跟数字
# （`$5–$10` 是金额区间，不是公式）。读取器与预检共用这一条。
INLINE_MATH_PATTERN = r"(?<!\\)\$(?=\S)(?:\\.|[^$\\\n])+(?<!\s)\$(?!\d)"
INLINE_MATH_RE = re.compile(INLINE_MATH_PATTERN)
_CITATION_KEY_RE = re.compile(r"@[\w:.\-]+")
_LABEL_RE = re.compile(r"\{#[^}]*\}")
_HTML_TABLE_NOISE_RE = re.compile(
    r"</?(?:table|thead|tbody|tr|th|td|br)\b[^>]*>", re.IGNORECASE,
)
_FRONTMATTER_RE = re.compile(
    r"\A\ufeff?---[ \t]*\r?\n.*?^(?:---|\.\.\.)[ \t]*(?:\r?\n|$)", re.DOTALL | re.MULTILINE
)


def mask_html_comments(text: str) -> str:
    """剔除 HTML 注释并保留行号；围栏代码、行内代码和公式里的内容是字面量。"""
    def remove(text_part: str) -> str:
        return HTML_COMMENT_RE.sub(
            lambda m: "\n" * m.group(0).count("\n"), text_part,
        )

    return _transform_outside_code(text, remove)


def unclosed_code_fence_line(content: str) -> int | None:
    """未闭合围栏的起始行号（从 1 起）；全部闭合返回 None。

    与 `mask_code_fences`、清理器共用 `FenceTracker`：同标记关闭，引用块里的围栏
    也按同一套规则跟踪。
    """
    tracker = FenceTracker()
    opened_at = 0
    for i, line in enumerate((content or "").split("\n"), 1):
        was_in_fence = tracker.in_fence
        tracker.feed(line)
        if tracker.in_fence and not was_in_fence:
            opened_at = i
    return opened_at if tracker.in_fence else None


def fence_marker(stripped_line: str) -> str | None:
    """一行（已 strip）是不是围栏行：是则返回其标记（``` 或 ~~~），否则 None。

    全仓唯一的围栏判据：行首任意缩进、两种标记都认、只看前 3 字符。
    关闭必须同标记——异标记的行是代码内容，不是收尾（与 reader 一致）。
    """
    if stripped_line.startswith("```"):
        return "```"
    if stripped_line.startswith("~~~"):
        return "~~~"
    return None


# 块引用前缀：`> `、`>>`、`> > ` 都算，可有前导缩进。
_BLOCKQUOTE_PREFIX_RE = re.compile(r"^[ \t]*(?:>[ \t]?)+")


def _fence_marker_in_line(line: str) -> tuple[str | None, int]:
    """一行 → (围栏标记, 块引用深度)。

    引用块里的围栏行形如 `> ``` ，直接对整行调用 `fence_marker` 永远认不出来。
    识别时剥掉引用前缀，深度用于区分「同一层引用里的围栏」与代码内容里恰好带 `>`
    的另一行（例如未加引用的围栏里写 `> ``` `，它不能关闭外层围栏）。
    """
    match = _BLOCKQUOTE_PREFIX_RE.match(line)
    if match is None:
        return fence_marker(line.strip()), 0
    depth = match.group(0).count(">")
    return fence_marker(line[match.end():].strip()), depth


class FenceTracker:
    """逐行跟踪围栏代码块；引用块里的围栏按同层引用前缀开闭。

    只有「同一深度 + 同一种标记」才算关闭。围栏内容里出现的异深度围栏行是代码，
    不是收尾——否则未加引用的代码块里写一行 `> ``` ` 就会把后面整段吞掉。
    """

    def __init__(self) -> None:
        self.marker: str | None = None
        self.depth = 0

    @property
    def in_fence(self) -> bool:
        return self.marker is not None

    def feed(self, line: str) -> tuple[bool, bool]:
        """喂一行，返回 (喂完后是否仍在围栏内, 这一行本身是否围栏行)。"""
        marker, depth = _fence_marker_in_line(line)
        if self.marker is None:
            if marker is not None:
                self.marker, self.depth = marker, depth
                return True, True
            return False, False
        if marker == self.marker and depth == self.depth:
            self.marker, self.depth = None, 0
            return False, True
        return True, False


def _transform_outside_code(text: str, transform) -> str:
    """只对代码与公式之外的正文运行 transform，字面量原样还原。

    围栏块、`` `行内代码` ``、`$$公式$$` 与 `$行内公式$` 都先换成原文中不存在的
    占位符；否则 HTML 注释清理会把代码示例里的 `<!-- ... -->` 当成真注释删掉。
    """
    prefix = "__MD2WORD_LITERAL_"
    while prefix in text:
        prefix += "_"
    saved: list[str] = []

    def stash(value: str) -> str:
        saved.append(value)
        return f"{prefix}{len(saved) - 1}__"

    out: list[str] = []
    tracker = FenceTracker()
    block: list[str] | None = None
    for line in text.split("\n"):
        in_fence, is_fence = tracker.feed(line)
        if block is None:
            if is_fence:
                block = [line]
            else:
                out.append(line)
        else:
            block.append(line)
            if not in_fence:
                out.append(stash("\n".join(block)))
                block = None
    if block is not None:
        out.append(stash("\n".join(block)))

    protected = "\n".join(out)
    # 先屏蔽行内代码：否则 `` `$$` `` 会被误当成块级公式定界符，吞掉两处之间的真实注释。
    protected = _INLINE_CODE_RE.sub(lambda m: stash(m.group(0)), protected)
    protected = _MATH_BLOCK_RE.sub(lambda m: stash(m.group(0)), protected)
    protected = INLINE_MATH_RE.sub(lambda m: stash(m.group(0)), protected)
    transformed = transform(protected)
    # 后暂存的字面量可能包含更早占位符（例如行内代码里的 `$$a$$`）：先恢复外层，
    # 再向内恢复；正序会让内层占位符随外层正文返回后永远错过替换。
    for index in range(len(saved) - 1, -1, -1):
        value = saved[index]
        transformed = transformed.replace(f"{prefix}{index}__", value)
    return transformed


def mask_code_fences(content: str) -> str:
    """围栏代码块（``` / ~~~）内各行掩码为 '.'，保留总行数与行号不变。

    同标记关闭；引用块里的围栏也掩码（预检不应把示例代码里的 key/公式当真）。
    """
    out = []
    tracker = FenceTracker()
    for line in content.split("\n"):
        in_fence, is_fence = tracker.feed(line)
        out.append("." if in_fence or is_fence else line)
    return "\n".join(out)


def mask_inline_code(content: str) -> str:
    """行内代码的内容掩码为 '.'，保留长度与行号。

    判据只该看「作者真写的正文」时用它：稿件里用反引号演示语法（`` `![alt](x.png)` ``）是
    正当的，不该被当成真图片去查磁盘。
    """
    return _INLINE_CODE_RE.sub(lambda m: "." * len(m.group(0)), content)


def mask_code(content: str) -> str:
    """围栏代码块 + 行内代码一起掩码。"""
    return mask_inline_code(mask_code_fences(content))


def mask_display_math(content: str) -> str:
    """`$$…$$`（含跨行）替换成等量点号，保留行号与长度。

    公式里的 `|x|`、`&`、`\\` 不是 Markdown 表格/转义，预检查表格与块级标记时必须先遮掉。
    """
    return _MATH_BLOCK_RE.sub(
        lambda m: "".join("\n" if ch == "\n" else "." for ch in m.group(0)),
        content,
    )


def mask_inline_math(content: str) -> str:
    """行内公式整段换成等量点号（长度与行号不变）：公式里的 `[i][j]` 不是引用式链接。"""
    return INLINE_MATH_RE.sub(lambda m: "." * len(m.group(0)), content)


def mask_prose_noise(text: str) -> str:
    """只留「自然语言正文」：去掉代码、frontmatter、URL、公式、引文键、标签与 HTML 注释。

    语言判定用它：中文技术稿里夹着大段英文代码时，代码不该把中文判成英文稿。
    """
    text = _FRONTMATTER_RE.sub(" ", text)
    text = mask_code(text)
    text = HTML_COMMENT_RE.sub(" ", text)
    # 严格 HTML 表格是结构壳；语言只数单元格里的正文，标签名和 rowspan/colspan 不参与。
    text = _HTML_TABLE_NOISE_RE.sub(" ", text)
    text = _URL_RE.sub(" ", text)
    text = _MATH_BLOCK_RE.sub(" ", text)
    text = INLINE_MATH_RE.sub(" ", text)
    text = _CITATION_KEY_RE.sub(" ", text)
    text = _LABEL_RE.sub(" ", text)
    return text
