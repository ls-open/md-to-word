"""CSL 文件的规范化：去掉会覆盖模板样式的 direct formatting。

CSL 的 `<bibliography>` 上，`hanging-indent` 与 `line-spacing` 是**段落级直接格式**，
优先级高于样式——同一份 `format.txt` 换个 CSL，悬挂缩进和行距就变了。判据是
**段落格式归模板管，CSL 只管条目里写什么**，所以这两个一律去掉。

`second-field-align` 不在其中：它声明的是「首个字段自成一栏」，是结构不是格式，
`citations` 靠它把序号和条目正文分开。
"""

from __future__ import annotations

from lxml import etree

DIRECT_FORMAT_ATTRS = ("hanging-indent", "line-spacing")


def _parse(text: str):
    parser = etree.XMLParser(
        resolve_entities=False, no_network=True, remove_blank_text=False
    )
    try:
        return etree.fromstring(text.encode("utf-8"), parser)
    except (etree.XMLSyntaxError, ValueError):
        return None


def _local_name(element) -> str:
    return etree.QName(element).localname if isinstance(element.tag, str) else ""


def strip_direct_formatting(text: str) -> tuple[str, list[str]]:
    """去掉 `<bibliography>` 上的 direct formatting 属性。

    返回 (清理后的文本, 被去掉的属性名)。没找到 `<bibliography>` 时原样返回、属性列表为空
    ——「不是 CSL」由调用方另行判断，不能和「已经干净」混为一谈。
    """
    root = _parse(text)
    if root is None:
        return text, []
    bibliography = next(
        (
            element
            for element in root.iter()
            if _local_name(element) == "bibliography"
        ),
        None,
    )
    if bibliography is None:
        return text, []

    removed: list[str] = []
    for attr in DIRECT_FORMAT_ATTRS:
        if attr in bibliography.attrib:
            removed.append(attr)
            del bibliography.attrib[attr]

    if not removed:
        return text, []
    cleaned = etree.tostring(
        root, encoding="utf-8", xml_declaration=True
    ).decode("utf-8")
    return cleaned, removed


def is_csl(text: str) -> bool:
    """Return whether the XML root is a CSL style containing a bibliography."""
    root = _parse(text)
    if root is None or _local_name(root) != "style":
        return False
    return any(_local_name(element) == "bibliography" for element in root.iter())
