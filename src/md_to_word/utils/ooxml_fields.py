"""Structural traversal of WordprocessingML complex and simple fields.

Word stores complex fields as a stream of ``w:fldChar`` markers rather than as
containing XML elements.  A field can span runs, paragraphs, and even nested
fields; its instruction can be split over multiple ``w:instrText`` nodes, and
everything after ``w:separate`` is cached display text rather than instruction.

This module turns that stream into one deterministic semantic tree.  Callers
inspect field instructions or render cached results without maintaining their
own stacks or matching XML text with regular expressions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Iterator, Literal, TypeAlias

from lxml import etree

from md_to_word.utils.xml import parse_xml


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

_FLD_SIMPLE = W + "fldSimple"
_FLD_CHAR = W + "fldChar"
_INSTR_TEXT = W + "instrText"
_TEXT = W + "t"
_PARAGRAPH = W + "p"
_TAB = W + "tab"
_TABS = W + "tabs"
_BREAK = W + "br"
_CARRIAGE_RETURN = W + "cr"

_GRAPHIC_TAGS = frozenset({
    W + "drawing",
    W + "pict",
    W + "object",
})

BoundaryKind: TypeAlias = Literal["paragraph", "tab", "line-break"]


@dataclass(frozen=True, slots=True)
class WordFieldText:
    """Visible text in document order."""

    text: str


@dataclass(frozen=True, slots=True)
class WordFieldBoundary:
    """A visible paragraph, tab, or line-break boundary."""

    kind: BoundaryKind


@dataclass(frozen=True, slots=True)
class WordField:
    """A completed complex or simple field.

    ``result`` contains only the content between ``separate`` and ``end`` (or
    the children of ``fldSimple``).  Rendered instructions and nested fields
    are preserved as semantic nodes so callers can decide whether to replace
    the field with a dynamic token or keep its cached visible text.
    """

    instruction: str
    result: tuple["WordFieldPart", ...] = ()
    simple: bool = False


WordFieldPart: TypeAlias = WordFieldText | WordFieldBoundary | WordField


@dataclass(frozen=True, slots=True)
class ParsedWordFields:
    """Semantic top-level field content plus graphic-object count."""

    parts: tuple[WordFieldPart, ...]
    graphic_count: int = 0


@dataclass(slots=True)
class _Frame:
    instruction_parts: list[str] = field(default_factory=list)
    result: list[WordFieldPart] = field(default_factory=list)
    in_result: bool = False


def _iter_semantic_elements(parent) -> Iterator:
    """Yield descendants while making each ``fldSimple`` an atomic subtree."""

    for child in parent:
        yield child
        if child.tag != _FLD_SIMPLE:
            yield from _iter_semantic_elements(child)


def _boundary_kind(element) -> BoundaryKind | None:
    tag = element.tag
    if tag == _PARAGRAPH:
        return "paragraph"
    if tag == _TAB:
        # ``w:pPr/w:tabs/w:tab`` declares a tab stop; it is not visible content.
        parent = element.getparent()
        if parent is not None and parent.tag == _TABS:
            return None
        return "tab"
    if tag in (_BREAK, _CARRIAGE_RETURN):
        return "line-break"
    return None


def _append_completed_field(
    root: list[WordFieldPart],
    frames: list[_Frame],
    completed: WordField,
) -> None:
    if frames:
        parent = frames[-1]
        if parent.in_result:
            # A field in the displayed result remains a visible semantic node.
            parent.result.append(completed)
        else:
            # A field inside an instruction is an operand used to evaluate the
            # outer field (for example ``IF { PAGE } = 1 ...``), not something
            # rendered by the outer field. Its cached value contributes to the
            # instruction, while its dynamic field identity must stay out of
            # the visible result tree.
            parent.instruction_parts.append(_cached_text(completed))
    else:
        root.append(completed)


def _cached_text(field: WordField) -> str:
    """Flatten a field's cached result for use as another field's operand."""
    chunks: list[str] = []
    for part in field.result:
        if isinstance(part, WordFieldText):
            chunks.append(part.text)
        elif isinstance(part, WordFieldBoundary):
            chunks.append(" ")
        else:
            chunks.append(_cached_text(part))
    return "".join(chunks)


def _parse_stream(container) -> tuple[list[WordFieldPart], int]:
    root: list[WordFieldPart] = []
    frames: list[_Frame] = []
    graphics = 0

    for element in _iter_semantic_elements(container):
        tag = element.tag
        if tag in _GRAPHIC_TAGS:
            graphics += 1

        if tag == _FLD_SIMPLE:
            children, nested_graphics = _parse_stream(element)
            graphics += nested_graphics
            instruction = element.get(W + "instr") or ""
            _append_completed_field(
                root,
                frames,
                WordField(instruction=instruction, result=tuple(children), simple=True),
            )
            continue

        if tag == _FLD_CHAR:
            kind = element.get(W + "fldCharType")
            if kind == "begin":
                frames.append(_Frame())
            elif kind == "separate" and frames:
                frames[-1].in_result = True
            elif kind == "end" and frames:
                frame = frames.pop()
                completed = WordField(
                    instruction="".join(frame.instruction_parts),
                    result=tuple(frame.result),
                    simple=False,
                )
                _append_completed_field(root, frames, completed)
            continue

        if tag == _INSTR_TEXT:
            if frames and not frames[-1].in_result and element.text:
                frames[-1].instruction_parts.append(element.text)
            continue

        if tag == _TEXT:
            if not element.text:
                continue
            if not frames:
                root.append(WordFieldText(element.text))
            elif frames[-1].in_result:
                frames[-1].result.append(WordFieldText(element.text))
            continue

        boundary = _boundary_kind(element)
        if boundary is None:
            continue
        if not frames:
            root.append(WordFieldBoundary(boundary))
        elif frames[-1].in_result:
            frames[-1].result.append(WordFieldBoundary(boundary))

    # An unterminated field never reaches its ``end`` marker.  Its instruction
    # and cached content stay withheld, matching Word's incomplete-field state.
    return root, graphics


def parse_word_fields(
    source: etree._Element | etree._ElementTree | str | bytes | bytearray,
) -> ParsedWordFields:
    """Parse an XML part or element into a semantic Word field tree."""

    if isinstance(source, etree._ElementTree):
        root = source.getroot()
    elif isinstance(source, etree._Element):
        root = source
    else:
        root = parse_xml(source)
    if root.tag == _FLD_SIMPLE:
        children, graphics = _parse_stream(root)
        field = WordField(
            instruction=root.get(W + "instr") or "",
            result=tuple(children),
            simple=True,
        )
        return ParsedWordFields(parts=(field,), graphic_count=graphics)
    parts, graphics = _parse_stream(root)
    return ParsedWordFields(parts=tuple(parts), graphic_count=graphics)


def split_field_instruction(instruction: str) -> tuple[str, str]:
    """Return the uppercased field name and the remaining instruction text."""

    text = instruction.strip()
    if not text:
        return "", ""
    fields = text.split(None, 1)
    return fields[0].upper(), (fields[1].strip() if len(fields) > 1 else "")


def iter_word_fields(parts: Iterable[WordFieldPart]) -> Iterator[WordField]:
    """Yield every field, including nested fields, in document order."""

    for part in parts:
        if isinstance(part, WordField):
            yield part
            yield from iter_word_fields(part.result)


def contains_word_field(parsed: ParsedWordFields, name: str) -> bool:
    """Whether any field has the exact, whole-word instruction name."""

    target = name.upper()
    return any(
        split_field_instruction(item.instruction)[0] == target
        for item in iter_word_fields(parsed.parts)
    )
