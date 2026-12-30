"""md_to_word.preprocessor.cleaner — 稿件清理与注释剔除。"""

from __future__ import annotations

from md_to_word.utils.masking import mask_html_comments


def strip_html_comments(text: str) -> str:
    """剔除正文 HTML 注释并保留行号；代码与公式里的字面量原样保留。

    与预检共用 `masking.mask_html_comments` 这一份判据，避免读取器与门禁对
    `` `<!-- literal -->` `` 这类内容得出不同结论。
    """
    return mask_html_comments(text)
