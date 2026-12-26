"""Structured organization for numeric CSL citations.

The engine renders a citation item into styled runs. Once those runs are
flattened into one string, a regex can only guess which digits are citation
numbers and which comma is the style delimiter. This module keeps the facts
that are already known at render time instead:

* the citation item and its assigned ``citation-number``;
* the layout prefix, suffix and delimiter;
* the formatting on each rendered item.

The public citation layer still receives ordinary ``(text, format)`` runs.
The small dataclasses here are internal, and the format tuple contains only
normal CSL/Word run properties (italic, bold, superscript, subscript).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from md_to_word.csl.formatter.segments import (
    merge_segments, segments_text, slice_segments,
)
from md_to_word.csl.string import SEAM_PUNCTUATION, normalize_seam


Run = tuple[str, dict]
_EN_DASH = "\u2013"


@dataclass(frozen=True)
class OutputRun:
    """One immutable, public-format text run."""

    text: str
    styles: tuple[tuple[str, Any], ...] = ()


def _pack_runs(segments: Sequence[Run]) -> tuple[OutputRun, ...]:
    return tuple(
        OutputRun(text, tuple(sorted(fmt.items())))
        for text, fmt in merge_segments(segments)
    )


def _unpack_runs(runs: Sequence[OutputRun]) -> list[Run]:
    return [(run.text, dict(run.styles)) for run in runs if run.text]


@dataclass(frozen=True)
class RenderedCitationItem:
    """A single cited item's run-level rendering, before layout joining."""

    number: int
    runs: tuple[OutputRun, ...]


@dataclass(frozen=True)
class CitationNumberAtom:
    """The known citation-number inside one rendered item."""

    number: int
    leading: tuple[OutputRun, ...]
    digits: tuple[OutputRun, ...]
    trailing: tuple[OutputRun, ...]

    @property
    def runs(self) -> tuple[OutputRun, ...]:
        return self.leading + self.digits + self.trailing


@dataclass(frozen=True)
class NumericCitationFrame:
    """Style-owned layout runs shared by every item in a citation group."""

    prefix: tuple[OutputRun, ...]
    suffix: tuple[OutputRun, ...]
    delimiter: tuple[OutputRun, ...]


def rendered_item(number: int, segments: Sequence[Run]) -> RenderedCitationItem:
    """Wrap the engine's normal run output for structured assembly."""
    return RenderedCitationItem(number=int(number), runs=_pack_runs(segments))


def layout_run_format(layout: Any | None) -> dict[str, bool]:
    """Public run properties applied by ``<layout>`` around the joined cites.

    These are the same properties the segment formatter represents on runs.
    Small caps, underline and light weight have no Word property in this
    project and therefore intentionally produce no key here.
    """
    if layout is None:
        return {}
    result: dict[str, bool] = {}
    if layout.get("font-style") in ("italic", "oblique"):
        result["italic"] = True
    if layout.get("font-weight") == "bold":
        result["bold"] = True
    vertical = layout.get("vertical-align")
    if vertical in ("sup", "sub"):
        result["superscript" if vertical == "sup" else "subscript"] = True
    return result


def _split_layout(
    item: RenderedCitationItem, prefix: str, suffix: str,
) -> tuple[tuple[OutputRun, ...], list[Run], tuple[OutputRun, ...]] | None:
    raw = _unpack_runs(item.runs)
    text = segments_text(raw)
    if not text.startswith(prefix) or not text.endswith(suffix):
        return None
    if len(text) < len(prefix) + len(suffix):
        return None
    body_end = len(text) - len(suffix) if suffix else len(text)
    return (
        _pack_runs(slice_segments(raw, 0, len(prefix))),
        slice_segments(raw, len(prefix), body_end),
        _pack_runs(slice_segments(raw, body_end, len(text))),
    )


def _number_atom(
    item: RenderedCitationItem, body: Sequence[Run],
) -> CitationNumberAtom | None:
    text = segments_text(body)
    token = str(item.number)
    # Exactly one occurrence makes the attribution unambiguous. An affix that
    # happens to contain the same digits makes this item unsafe for structured
    # folding; the caller then keeps the engine's complete rendering.
    if not token or text.count(token) != 1:
        return None
    start = text.find(token)
    end = start + len(token)
    return CitationNumberAtom(
        number=item.number,
        leading=_pack_runs(slice_segments(body, 0, start)),
        digits=_pack_runs(slice_segments(body, start, end)),
        trailing=_pack_runs(slice_segments(body, end, len(text))),
    )


def _append_with_seam(
    left: Sequence[Run], right: Sequence[Run],
) -> list[Run] | None:
    """Append runs with the same seam normalization as CSL string joining."""
    if not left:
        return list(right)
    if not right:
        return list(left)
    left_text = segments_text(left)
    right_text = segments_text(right)
    adjusted = str(normalize_seam(left_text, right_text))
    if adjusted == right_text:
        return list(left) + list(right)
    if adjusted == right_text[1:]:
        return list(left) + slice_segments(right, 1, len(right_text))
    return None


def _rstrip_runs(segments: Sequence[Run]) -> list[Run]:
    output = list(segments)
    while output:
        text, fmt = output[-1]
        stripped = text.rstrip()
        if stripped:
            output[-1] = (stripped, fmt)
            break
        output.pop()
    return output


def _join_items(items: Sequence[Sequence[Run]], delimiter: Sequence[Run]) -> list[Run] | None:
    output = list(items[0])
    for item in items[1:]:
        output = _append_with_seam(output, delimiter)
        if output is None:
            return None
        output = _append_with_seam(output, item)
        if output is None:
            return None
    return output


def _wrap_frame(frame: NumericCitationFrame, body: Sequence[Run]) -> list[Run] | None:
    prefix = _unpack_runs(frame.prefix)
    suffix = _unpack_runs(frame.suffix)
    body = list(body)
    if suffix and suffix[0][0] and suffix[0][0][0] in SEAM_PUNCTUATION:
        body = _rstrip_runs(body)
    wrapped = _append_with_seam(prefix, body)
    if wrapped is None:
        return None
    return _append_with_seam(wrapped, suffix)


def _range_groups(numbers: Sequence[int]) -> list[tuple[int, int]]:
    """Partition strictly increasing citation numbers into index ranges."""
    groups: list[tuple[int, int]] = []
    start = 0
    for index in range(1, len(numbers)):
        if numbers[index] != numbers[index - 1] + 1:
            groups.append((start, index - 1))
            start = index
    groups.append((start, len(numbers) - 1))
    return groups


def assemble_numeric_citation(
    rendered_items: Sequence[RenderedCitationItem],
    *,
    prefix: str,
    suffix: str,
    delimiter: str,
    layout_format: Mapping[str, Any],
    collapse: bool = True,
) -> list[Run] | None:
    """Assemble a numeric citation from known item runs, then fold ranges.

    Returns ``None`` when the style's single-item render cannot be represented
    as the known citation number plus stable affixes. The caller can then use
    the engine's complete rendering unchanged instead of guessing at digits.
    """
    if not rendered_items:
        return []

    prefixes: list[tuple[OutputRun, ...]] = []
    suffixes: list[tuple[OutputRun, ...]] = []
    atoms: list[CitationNumberAtom] = []
    for item in rendered_items:
        split = _split_layout(item, prefix, suffix)
        if split is None:
            return None
        item_prefix, body, item_suffix = split
        atom = _number_atom(item, body)
        if atom is None:
            return None
        prefixes.append(item_prefix)
        suffixes.append(item_suffix)
        atoms.append(atom)

    if any(part != prefixes[0] for part in prefixes[1:]):
        return None
    if any(part != suffixes[0] for part in suffixes[1:]):
        return None
    if any(atom.leading != atoms[0].leading for atom in atoms[1:]):
        return None
    if any(atom.trailing != atoms[0].trailing for atom in atoms[1:]):
        return None
    digit_styles = atoms[0].digits[0].styles if len(atoms[0].digits) == 1 else None
    if digit_styles is None or any(
        len(atom.digits) != 1 or atom.digits[0].styles != digit_styles
        for atom in atoms[1:]
    ):
        return None

    delimiter_runs = (
        (OutputRun(delimiter, tuple(sorted(layout_format.items()))),)
        if delimiter else ()
    )
    frame = NumericCitationFrame(prefixes[0], suffixes[0], delimiter_runs)
    delimiter_raw = _unpack_runs(frame.delimiter)

    numbers = [atom.number for atom in atoms]
    can_collapse = (
        collapse
        and len(numbers) >= 3
        and numbers == sorted(numbers)
        and len(set(numbers)) == len(numbers)
    )

    group_pieces: list[list[Run]] = []
    if can_collapse:
        # The range delimiter belongs to the layout, so it carries the
        # layout's own run properties. Inner citation-number italic remains
        # on the endpoint digits instead of leaking onto the dash.
        dash = [(_EN_DASH, dict(layout_format))]
        groups = _range_groups(numbers)
        for first, last in groups:
            if last - first >= 2:
                group = _append_with_seam(
                    _unpack_runs(atoms[first].runs), dash)
                if group is not None:
                    group = _append_with_seam(
                        group, _unpack_runs(atoms[last].runs))
                if group is None:
                    return None
                group_pieces.append(group)
            else:
                members: list[list[Run]] = []
                for position in range(first, last + 1):
                    members.append(_unpack_runs(atoms[position].runs))
                group = _join_items(members, delimiter_raw)
                if group is None:
                    return None
                group_pieces.append(group)
    else:
        group_pieces = [_unpack_runs(atom.runs) for atom in atoms]

    body = _join_items(group_pieces, delimiter_raw)
    if body is None:
        return None
    wrapped = _wrap_frame(frame, body)
    return merge_segments(wrapped) if wrapped is not None else None
