"""md_to_word.preprocessor.cleaner — 稿件清理与注释剔除。"""

from __future__ import annotations

import re

from md_to_word.utils.masking import HTML_COMMENT_RE as _RE_HTML_COMMENT
from md_to_word.utils.masking import fence_marker


def _mask_fence_blocks(text: str, save_block) -> str:
    """把整段围栏代码块替换为占位符；未闭合则护到文末（与掩码语义一致）。"""
    lines = text.split("\n")
    out: list[str] = []
    block: list[str] | None = None
    marker: str | None = None
    for line in lines:
        fm = fence_marker(line.strip())
        if marker is None:
            if fm is not None:
                marker = fm
                block = [line]
            else:
                out.append(line)
        else:
            assert block is not None
            block.append(line)
            if fm == marker:
                out.append(save_block(_JoinBlock("\n".join(block))))
                block = None
                marker = None
    if block is not None:
        out.append(save_block(_JoinBlock("\n".join(block))))
    return "\n".join(out)


class _JoinBlock(str):
    """占位符替换用：str 子类只是为了让 save_block 的签名不变（取 group(0) 同义）。"""

    def group(self, _idx: int = 0) -> str:  # noqa: B027 - 与 re.Match.group 同形
        return str(self)


def strip_html_comments(text: str) -> str:
    """剔除稿件正文中的 HTML 注释 <!-- ... -->，严格保留代码块内部的注释。"""
    code_blocks: list[str] = []
    # 占位符前缀必须在原文里不存在：正文若恰含 __MD2WORD_CODE_BLOCK_0__
    # 字面，还原时会被真代码块覆写（串字）。选前缀因此看原文，找不到就
    # 在前缀后加下划线续试——原文有限，必然能找到不存在的前缀。
    prefix = "__MD2WORD_CODE_BLOCK_"
    while prefix in text:
        prefix += "_"

    def save_block(m: re.Match) -> str:
        code_blocks.append(m.group(0))
        return f"{prefix}{len(code_blocks)-1}__"

    # 保护围栏代码块：与 reader/masking 同一份判据——行 strip 后以 ``` 或 ~~~
    # 起头才进保护、同标记才退出；行中出现的三反引号不是围栏（以前无锚正则
    # 会把行内 ```…``` 也当代码块护住，正文注释反而删不掉）。
    masked = _mask_fence_blocks(text, save_block)
    # 清理正文中的 HTML 注释：内容删掉，换行留下。行号是报错与改稿的唯一线索，
    # 注释块占几行就要空几行——与 masking.mask_html_comments 同一口径，否则
    # 同一个错误在预检（读原文）与读取器（读清理后的文本）里会报出两个行号。
    cleaned = _RE_HTML_COMMENT.sub(lambda m: "\n" * m.group(0).count("\n"), masked)
    # 还原代码块
    for i, block in enumerate(code_blocks):
        cleaned = cleaned.replace(f"{prefix}{i}__", block)
    return cleaned
