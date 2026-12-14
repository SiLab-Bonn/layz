"""A layout drawn for a page or for print, as SVG text: from above (``top``: each layer's shapes in
its palette colour, half clear, outlined; labels; a check's findings in red over a faded drawing) and as solids
(``solid``: each shape extruded between its layer's heights and lit, seen from a chosen side). No
script and no image: a layer's shapes are one SVG group (``ly ly-<key>``), which a page hides,
fades or names through CSS (``css``; ``views`` gives a page's switch between the views).

A ``Geometry`` holds the shapes by generic layer key (``flow.visual.palette.layer``), read from a GDS
through a layer map (``read_gds``) or from the JSON a flow exports (``Geometry.from_json``).

A report draws a layout through ``overview`` (its legend over its views) and a check's findings
through ``finding_marks`` and ``marked``: FRIDA's instance report and layz's run report alike.

Ref: the solids are drawn far to near, each face shaded by its normal under a sun and a fill light
(the painter's algorithm with flat shading), as FRIDA's WebGL view lit them.
"""

from __future__ import annotations

import math
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum, auto
from html import escape
from pathlib import Path
from typing import Any

from . import palette, pick, style
from .palette import LayerGroup

Ring = list[tuple[float, float]]
Polygon = list[Ring]  # its hull, then its holes


class Edges(Enum):
    """How a drawing's shapes are edged: an option, both read well up close (owner, 2026-12-06)."""

    AUTO = auto()  # BLACK while its black edges would cover no more than ``MOST_INK`` of it, LAYER past it
    BLACK = auto()  # every shape edged thin and black
    LAYER = auto()  # every shape edged in its layer's own colour, as KLayout draws it


@dataclass
class Label:
    """A text of the layout (a pin's name), at its place."""

    text: str
    x: float
    y: float
    note: str = ""  # what a page shows beside it under the pointer (its direction, its capacitance)


@dataclass
class Mark:
    """A check's finding on the layout (a DRC rule's violation, an LVS mismatch): its outline, its
    rule and what became of it ("waived"). ``keys`` are what a table's rows name it by
    (``Table.link``: a row under the pointer lights the marks of its key, and a mark its rows);
    its rule alone where none are given, several where one mark stands for several findings.
    ``quiet``: a part's place rather than a finding (an LVS device or net), unseen until its key is
    picked or the pointer is on it. ``shapes``: what it shows in red (``finding_marks``): the
    layout's own shapes its findings lie on, cut to their surroundings, else the findings' own
    geometry; where it has none, its outline (``points``)."""

    rule: str
    points: Ring
    note: str = ""
    keys: tuple[str, ...] = ()
    quiet: bool = False
    shapes: tuple[Polygon, ...] = ()

    def names(self) -> tuple[str, ...]:
        """Its keys as class names (``pick-<name>`` on a table's row, ``mark-<name>`` on the mark)."""
        return tuple(dict.fromkeys(pick.name(key) for key in (self.keys or (self.rule,)) if key))


@dataclass
class Geometry:
    """A layout's shapes by generic layer key, each a list of polygons (hull and holes) in one
    unit throughout (a chip's nm, a board's mm); ``box`` the extent a drawing frames (the cell's
    boundary where it has one, else every shape's)."""

    layers: dict[str, list[Polygon]]
    box: tuple[float, float, float, float]
    labels: list[Label] = field(default_factory=list)
    micron: float = 1000.0  # its units to a µm (a GDS's nm: 1000), for what is given in µm (a check's boxes, heights)

    def points(self) -> int:
        """How many corners its shapes have in all (what a drawing of it weighs)."""
        return sum(len(ring) for polygons in self.layers.values() for polygon in polygons for ring in polygon)

    @classmethod
    def from_json(cls, record: Mapping[str, Any]) -> Geometry:
        """The layout a flow exported (its layers' ``rects`` as flat left, bottom, right, top runs
        and ``polys`` as rings of flat x, y runs; ``bbox``; ``labels``)."""
        layers: dict[str, list[Polygon]] = {}
        for layer in record["layers"]:
            polygons: list[Polygon] = []
            rects = layer.get("rects", [])
            for i in range(0, len(rects), 4):
                left, bottom, right, top = rects[i : i + 4]
                polygons.append([[(left, bottom), (left, top), (right, top), (right, bottom)]])
            for rings in layer.get("polys", []):
                polygons.append([[(ring[i], ring[i + 1]) for i in range(0, len(ring), 2)] for ring in rings])
            layers[layer["key"]] = polygons
        labels = [Label(label["text"], label["x"], label["y"]) for label in record.get("labels", [])]
        x0, y0, x1, y1 = record["bbox"]
        return cls(layers, (x0, y0, x1, y1), labels, 1 / record.get("dbu", 0.001))

    def ordered(self) -> list[str]:
        """The layers that hold shapes, in drawing order (``palette.layer``'s)."""
        return sorted(
            (key for key, polygons in self.layers.items() if polygons), key=lambda key: palette.layer(key).order
        )


def read_gds(
    path: Path, layers: Mapping[str, tuple[int, int] | None], cell: str | None = None, *, least: float = 0.0
) -> Geometry:
    """A GDS's cell (its top cell where none is named) flattened onto generic layer keys through a
    kit's map (key to layer and datatype; None where the kit has no such layer), each layer merged; framed by its ``BND`` layer where the
    map and the cell have one, else by all its shapes; its texts as labels. In database units.
    ``least`` (µm): a merged shape whose longer side is shorter is left out (a chip's millions of
    contacts and vias, under a pixel of its drawing)."""
    import klayout.db as kdb

    layout = kdb.Layout()
    layout.read(str(path))
    top = layout.cell(cell) if cell else layout.top_cells()[0]
    shapes: dict[str, list[Polygon]] = {}
    for key, number in layers.items():
        if not number:
            continue
        index = layout.find_layer(kdb.LayerInfo(*number))
        if index is None:
            continue
        region = kdb.Region(top.begin_shapes_rec(index)).merged()
        if least:
            region = region.with_bbox_max(round(least / layout.dbu), None, False)
        shapes[key] = [
            [[(p.x, p.y) for p in polygon.each_point_hull()]]
            + [[(p.x, p.y) for p in polygon.each_point_hole(hole)] for hole in range(polygon.holes())]
            for polygon in region.each()
        ]
    labels = []
    for index in layout.layer_indexes():
        for found in kdb.Texts(top.begin_shapes_rec(index)).each():
            labels.append(Label(found.string, found.position().x, found.position().y))
    frame = shapes.pop("BND", None)
    if frame:
        xs = [x for polygon in frame for x, _ in polygon[0]]
        ys = [y for polygon in frame for _, y in polygon[0]]
        box = (min(xs), min(ys), max(xs), max(ys))
    else:
        bbox = top.bbox()
        box = (bbox.left, bbox.bottom, bbox.right, bbox.top)
    return Geometry(shapes, box, labels, 1 / layout.dbu)


def title(key: str) -> str:
    """A layer's name as a reader knows it."""
    metal, cut = re.fullmatch(r"M(\d+)", key), re.fullmatch(r"V(\d+)", key)
    if metal:
        return f"Metal {metal[1]}"
    if cut:
        return f"Via {cut[1]}"
    named = {
        "NW": "N-well",
        "DNW": "Deep N-well",
        "PP": "P implant",
        "NP": "N implant",
        "OD": "Active",
        "PO": "Poly gate",
        "CO": "Contact",
        "BND": "Boundary",
    }
    return named.get(key, key)


def nominal_heights(keys: Sequence[str], unit: float = 1000.0) -> dict[str, tuple[float, float]]:
    """Each layer's bottom and top for the solids where no stack is given: an even stack, the same
    for every kit (the active area thin on the wells, the gate over it, the contacts up to metal 1,
    each metal 0.14 thick and 0.28 over the last, the cuts between), in µm times ``unit`` (1000: a
    chip's nm)."""

    def metal(level: int) -> tuple[float, float]:
        bottom = 0.3 + (level - 1) * 0.28
        return (bottom, bottom + 0.14)

    fixed = {"DNW": (-0.12, -0.08), "NW": (-0.06, 0.0), "OD": (0.0, 0.06), "PO": (0.06, 0.14), "CO": (0.06, 0.3)}
    heights: dict[str, tuple[float, float]] = {}
    for key in keys:
        level, cut = re.fullmatch(r"M(\d+)", key), re.fullmatch(r"V(\d+)", key)
        if level:
            low, high = metal(int(level[1]))
        elif cut:
            low, high = metal(int(cut[1]))[1], metal(int(cut[1]) + 1)[0]
        elif key in fixed:
            low, high = fixed[key]
        else:
            continue
        heights[key] = (low * unit, high * unit)
    return heights


def _n(value: float) -> str:
    return f"{value:.1f}".rstrip("0").rstrip(".")


def _path(ring: Sequence[tuple[float, float]]) -> str:
    return "M" + "L".join(f"{_n(x)} {_n(y)}" for x, y in ring) + "Z"


def css(keys: Sequence[str]) -> str:
    """The rules a page's layout drawings share (beside ``palette.css(keys)``): each layer's fill
    and edge, a layer hidden while its box in a legend is unticked and the others faded while its
    name or one of its shapes is under the pointer (its name then shown under the drawing), the
    solids' faces shaded, the marks, and the switch between a drawing's views."""
    rules = [
        ".layout text { fill: var(--ink); font-size: 14px; stroke: none; }",
        # every shape and face edged thin and black, as FRIDA's former 3-D page drew them (owner, 2026-12-04)
        f".layout .ly path {{ stroke-width: var(--w, {EDGE_WIDTH}); stroke-linejoin: round; vector-effect: non-scaling-stroke; }}",
        # a dense drawing (``MOST_INK``): each shape edged in its layer's own colour, as KLayout draws it
        ".layout.dense .ly path { stroke: var(--e); }",
        ".layout .ly { transition: opacity .15s; }",
        # a drawing's dimensions (``_dimensions``) and its legend's names (``_extras``)
        ".layout .bar { fill: none; stroke: var(--ink); } .layout text.key { font-size: 12px; }",
        # a drawing's title block (``_heading``)
        ".layout text.head { font-size: 16px; font-weight: bold; }",
        # no bounding box: the layout's own shapes are its edge
        ".layout .bnd { display: none; }",
        # a pin label: small plain text at the pin itself (no dot, no ring), the pad its point
        ".layout .pin circle.dot { display: none; } .layout .hit { fill: transparent; stroke: none; }",
        ".layout .pin text { font-size: 7px; font-weight: normal; }",
        ".layout .tip, .layout .named { visibility: hidden; pointer-events: none; }",
        ".layout .tip rect { fill: Canvas; stroke: var(--ink); stroke-width: 1; }",
        ".layout .pin:hover .tip { visibility: visible; }",
        ".layout.faded .ly { opacity: .35; }",
        # a finding's shapes in red, no ring round them (owner, 2026-12-04: "just highlight in red the actual structure")
        ".layout .mark path { fill: var(--s2); fill-opacity: .55; stroke: var(--s2); stroke-width: 1.5; stroke-linejoin: round; vector-effect: non-scaling-stroke; }",
        ".layout .mark text { fill: var(--s2); font-size: 12px; }",
        # a mark under the pointer, or picked by its table's row (``links``): its shapes edged heavier, filled stronger
        ".layout .mark { transition: opacity .15s; }",
        ".layout .mark:hover path { stroke-width: 3.5; fill-opacity: .85; }",
        # a quiet mark (``Mark.quiet``): unseen, yet under the pointer, until picked or pointed at
        ".layout .mark.quiet path, .layout .mark.quiet text { visibility: hidden; }",
        ".layout .mark.quiet path { pointer-events: all; }",
        ".layout .mark.quiet:hover path, .layout .mark.quiet:hover text { visibility: visible; }",
        # a solid's face: its layer's colour mixed toward the page as the top view's half-clear fill is, then
        # shaded; edged in its layer's own colour (owner, 2026-12-04: the comparisons' B)
        (
            ".layout .solid path { fill: color-mix(in srgb, color-mix(in srgb, var(--c) 55%, Canvas) var(--l), black); "
            f"fill-opacity: 1; stroke: var(--e); stroke-width: var(--w, {EDGE_WIDTH}); stroke-dasharray: none; }}"
        ),
        ".views .view { display: none; } .views fieldset { border: 0; padding: 0; margin: .3em 0; }",
        ".layers { border: 0; padding: 0; margin: .3em 0; } .layers label { white-space: nowrap; margin-right: .6em; }",
        ".layers svg { vertical-align: -2px; }",
        # a drawing's own boxes (``toggles``): its pin labels, a check's marks on it
        ".drawn:has(.show-pins:not(:checked)) .layout .pin { display: none; }",
        ".drawn:has(.show-marks:not(:checked)) .layout .mark { display: none; }",
    ]
    for key in keys:
        style, name = palette.layer(key), palette.css_name(key)
        dash = f" stroke-dasharray: {style.dash[0]} {style.dash[1]};" if style.dash else ""
        fill = f"var(--{name}-f)" if style.opacity else "none"
        rules.append(
            f".ly-{name} {{ --c: var(--{name}-f); --e: var(--{name}-e); }} "
            f".ly-{name} path {{ fill: {fill}; fill-opacity: {style.opacity}; stroke: {EDGE};{dash} }}"
        )
        if style.group is LayerGroup.WELL:
            rules.append(f".ly-{name}.solid path {{ fill-opacity: .25; }}")
        rules.append(f":root:has(.show-{name}:not(:checked)) .ly-{name} {{ display: none; }}")
        rules.append(
            f":root:has(.name-{name}:hover) .ly:not(.ly-{name}), svg:has(.ly-{name}:hover) .ly:not(.ly-{name}) {{ opacity: .2; }}"
        )
        rules.append(f"svg:has(.ly-{name}:hover) .named-{name} {{ visibility: visible; }}")
    return "\n".join(rules)


# a picked mark: its shapes and label shown, its shapes edged heavier and filled stronger
LIT = " path { visibility: visible; stroke-width: 3.5; fill-opacity: .85; }\n text { visibility: visible; }"


def links(marks: Sequence[Mark]) -> str:
    """The rules that tie a table's rows to a drawing's marks inside one row of a report
    (``flow.visual.pick``; no script): while a row of the table is under the pointer or holds the
    focus, the layout under the marks fades and the marks of its key are edged heavier and filled strongly
    (the others stay as they are); a mark under the pointer tints its rows."""
    return pick.rules(
        (name for mark in marks for name in mark.names()),
        "mark",
        LIT,
        fade=".layout .ly",
        faded=0.25,
    )


def _style(keys: Sequence[str], standalone: bool) -> str:
    """A drawing's own style where it is a file of its own."""
    return (
        f"<style>{palette.css(tuple(keys))}\n{css(keys)}\n.layout text {{ font-family: serif; }}</style>"
        if standalone
        else ""
    )


def _named(keys: Sequence[str], x: float, y: float) -> str:
    """Each layer's name under a drawing, shown while one of its shapes is under the pointer."""
    return "".join(
        f'<text class="named named-{palette.css_name(key)}" x="{_n(x)}" y="{_n(y)}">{escape(key)} · {escape(title(key))}</text>'
        for key in keys
    )


def _width(ink: float) -> float:
    """A solid's edges' width: ``EDGE_WIDTH`` while its edges cover no more than ``MOST_INK`` of it
    (``_ink``), past that thinner by the square root of how far past, so a large layout's edges do
    not drown its faces (owner, 2026-12-04: thinner the larger the structure, but not so much);
    never under ``THINNEST``. A top view keeps ``EDGE_WIDTH``: its fills are half clear, and its
    dense edges are what keep a capacitor array's stacked metals from fading toward the page."""
    return EDGE_WIDTH if ink <= MOST_INK else max(THINNEST, EDGE_WIDTH * math.sqrt(MOST_INK / ink))


def _crowded(ink: float, edges: Edges) -> bool:
    """Whether a drawing is drawn dense, each shape edged in its layer's own colour: as ``edges``
    says, or, for ``Edges.AUTO``, where its black edges would cover more than ``MOST_INK`` of it (``_ink``)."""
    return ink > MOST_INK if edges is Edges.AUTO else edges is Edges.LAYER


def _w(width: float) -> str:
    """An edge's width as written: to a hundredth (``_n``'s tenth would make 0.25 a 0.2)."""
    return f"{width:.2f}".rstrip("0").rstrip(".")


INK_CELL = 10.0  # the side of a cell of the figure box (640 wide) ``_ink`` counts as taken or empty


def _ink(rings: Iterable[Sequence[tuple[float, float]]], height: float) -> float:
    """The share of the part of a drawing's figure box (640 wide, ``height`` high) its shapes take
    that their edges would cover: every ring's length times the edge's width, over the area of the
    ``INK_CELL`` squares some ring's bounding box reaches. Over the whole box, a packed structure
    beside empty room (a unit-capacitor column on a wide driver band) would count as sparse, its
    shapes edged black into a black block."""
    length, taken = 0.0, set()
    for ring in rings:
        length += sum(math.dist(ring[index - 1], point) for index, point in enumerate(ring))
        xs, ys = [point[0] for point in ring], [point[1] for point in ring]
        taken.update(
            (column, row)
            for column in range(math.floor(min(xs) / INK_CELL), math.floor(max(xs) / INK_CELL) + 1)
            for row in range(math.floor(min(ys) / INK_CELL), math.floor(max(ys) / INK_CELL) + 1)
        )
    area = min(len(taken) * INK_CELL * INK_CELL, 640 * height) or 640 * height
    return length * EDGE_WIDTH / area


AWAY = 16.0  # a dimension line's distance from its edge, on screen (owner, 2026-12-04: a little farther out)
ROOM = AWAY + 22.0  # the room a dimension takes beside its edge: its line, then its length written along it


def _dimensions(
    edges: Sequence[
        tuple[tuple[tuple[float, float], tuple[float, float]], tuple[tuple[float, float], tuple[float, float]]]
    ],
    micron: float,
    scheme: palette.Scheme | None,
) -> tuple[str, float]:
    """Each of ``edges`` (two corners, each its layout point and its place in the drawing)
    dimensioned as a drawing office does: a line beside it, a little outside the block, ticked at
    both ends, its length (to the nearest µm, a tenth under one) written along it outside; and the
    lowest point they reach."""
    centre = (
        sum(at[0] for edge in edges for _, at in edge) / (2 * len(edges)),
        sum(at[1] for edge in edges for _, at in edge) / (2 * len(edges)),
    )
    stroke = f' stroke="{palette.ink(scheme)}" fill="none"' if scheme else ""
    ink = f' fill="{palette.ink(scheme)}" font-family="serif"' if scheme else ""
    parts, lowest = [], 0.0
    for (start, (x0, y0)), (end, (x1, y1)) in edges:
        run = math.hypot(x1 - x0, y1 - y0)
        if not run:
            continue
        d = ((x1 - x0) / run, (y1 - y0) / run)
        n = (-d[1], d[0])
        if n[0] * ((x0 + x1) / 2 - centre[0]) + n[1] * ((y0 + y1) / 2 - centre[1]) < 0:
            n = (-n[0], -n[1])  # outward, away from the block
        a = (x0 + AWAY * n[0], y0 + AWAY * n[1])
        b = (x1 + AWAY * n[0], y1 + AWAY * n[1])
        ticks = "".join(
            f"M{_n(x - 4 * n[0])} {_n(y - 4 * n[1])}L{_n(x + 4 * n[0])} {_n(y + 4 * n[1])}" for x, y in (a, b)
        )
        parts.append(
            f'<path class="bar" d="M{_n(a[0])} {_n(a[1])}L{_n(b[0])} {_n(b[1])}{ticks}" stroke-width="1"{stroke}/>'
        )
        length = math.hypot(end[0] - start[0], end[1] - start[1]) / micron
        words = f"{round(length)} µm" if length >= 1 else f"{length:.1f} µm"
        at = ((a[0] + b[0]) / 2 + 13 * n[0], (a[1] + b[1]) / 2 + 13 * n[1])
        turn = math.degrees(math.atan2(d[1], d[0]))
        if abs(turn) > 90:
            turn -= math.copysign(180, turn)  # upright, read left to right
        parts.append(
            f'<text class="key" x="{_n(at[0])}" y="{_n(at[1])}" font-size="12" text-anchor="middle" '
            f'dominant-baseline="middle" transform="rotate({_n(turn)} {_n(at[0])} {_n(at[1])})"{ink}>{escape(words)}</text>'
        )
        lowest = max(lowest, a[1] + 8, b[1] + 8, at[1] + 10)
    return "".join(parts), lowest


def _value(value: object) -> str:
    """A field's value as a title block writes it: a whole float without its point, an enum member
    by its name, anything else as it prints."""
    if isinstance(value, float):
        return f"{value:g}"
    return str(getattr(value, "name", value))


def _heading(
    heading: str, fields: Mapping[str, object], wide: float, scheme: palette.Scheme | None
) -> tuple[str, float]:
    """A drawing's title block over it (owner, 2026-12-04: "the title of the block plus the
    parameters that generated it and the technology it's in ... under the title as a list of
    field=value, comma"; at the top, as the legend takes the right and the dimensions the left and
    the bottom): ``heading`` in 16 px, then ``fields`` as ``field=value`` joined by commas, broken
    between fields to stay within ``wide``; and the height it takes (none without either)."""
    if not heading and not fields:
        return "", 0.0
    ink = f' fill="{palette.ink(scheme)}" font-family="serif"' if scheme else ""
    parts, y = [], 0.0
    if heading:
        y += 18
        parts.append(
            f'<text class="head" x="2" y="{_n(y)}" font-size="16" font-weight="bold"{ink}>{escape(heading)}</text>'
        )
    lines, line = [], ""
    for word in (f"{name}={_value(value)}" for name, value in fields.items()):
        longer = f"{line}, {word}" if line else word
        if line and _words(longer) > wide - 4:
            lines.append(f"{line},")
            line = word
        else:
            line = longer
    lines += [line] if line else []
    for text in lines:
        y += 16
        parts.append(f'<text class="key" x="2" y="{_n(y)}" font-size="12"{ink}>{escape(text)}</text>')
    return "".join(parts), y + 10


def _under(head: tuple[str, float], drawing: str) -> str:
    """``drawing`` moved down under its title block (``_heading``), the block over it."""
    text, tall = head
    return f'{text}<g transform="translate(0 {_n(tall)})">{drawing}</g>' if tall else drawing


def _words(words: str) -> float:
    """About how wide ``words`` run in a legend's 12 px serif (a capital, a digit wider)."""
    return sum(8.0 if c.isupper() or c in "_0123456789" else 6.6 for c in words)


def legend_width(names: Sequence[str]) -> float:
    """The width a legend of ``names`` takes right of its figure: a gap, a swatch, the longest name."""
    return 16 + 20 + max((_words(name) for name in names), default=0.0) + 4


def legend_column(
    rows: Sequence[tuple[str, str, str]], x: float, y: float, scheme: palette.Scheme | None
) -> tuple[str, float]:
    """A legend's column from (``x``, ``y``) down, its rows 20 apart: each row a 14 px swatch, drawn
    in its ``<g ...>`` with its own paint (attributes, or none), and its name in 12 px (printed in
    ``scheme``, a serif); and the y under its last row. A layout drawing's legend (``_extras``) and
    a 3-D section's (``section.legend``) alike."""
    ink = f' fill="{palette.ink(scheme)}" font-family="serif"' if scheme else ""
    parts = []
    for opened, paint, name in rows:
        swatch = f"M{_n(x)} {_n(y)}H{_n(x + 14)}V{_n(y + 14)}H{_n(x)}Z"
        parts.append(
            f'{opened}<path d="{swatch}"{paint}/></g>'
            f'<text class="key" x="{_n(x + 20)}" y="{_n(y + 12)}" font-size="12"{ink}>{escape(name)}</text>'
        )
        y += 20
    return "".join(parts), y


def _aside(keys: Sequence[str]) -> float:
    """The width a legend of ``keys`` takes right of its drawing (``legend_width``)."""
    return legend_width([title(key) for key in keys])


def _extras(
    keys: Sequence[str],
    top: float,
    pad: float,
    scheme: palette.Scheme | None,
    dense: bool,
    *,
    aside: float,
    solid: bool = False,
    lowest: int = 1,
) -> tuple[str, float]:
    """A drawing's legend right of it (on a page, or printed in ``scheme``), and the height the
    whole figure takes from ``top`` down: with an ``aside`` (the legend's width, ``_aside``) each of
    ``keys``' layers in a column in the stack's order, the highest on top (owner, 2026-12-04): a
    swatch drawn as its shapes are (as a solid's top with ``solid``) and its name; a layer the
    drawing leaves out (hidden, an implant) is not listed (owner, 2026-12-04)."""
    parts, low = [], top
    if aside:
        rows = [
            (
                _printed(key, scheme, dense, solid=solid, lowest=lowest)
                if scheme
                else f'<g class="{"solid " if solid else ""}ly ly-{palette.css_name(key)}">',
                f" {_paint(_light(0.0, 0.0, 1.0), key, scheme, lowest)}" if solid else "",
                title(key),
            )
            for key in reversed(keys)
        ]
        column, y = legend_column(rows, style.page_figure()[0] - aside + 16, pad + 2, scheme)
        parts.append(column)
        low = max(low, y + pad)
    return "".join(parts), low


def _tight(wide: float, tall: float, pad: float, aside: float = 0.0) -> tuple[float, float, float]:
    """A printed drawing's scale, height and inset (none): as wide as the page's figure box less
    ``aside`` on the right (a legend's) and ``pad`` each side, as high as that makes it, its shapes
    at its edges (a document sizes it)."""
    scale = (style.page_figure()[0] - aside - 2 * pad) / wide
    return scale, tall * scale + 2 * pad, 0.0


INKSCAPE = ' xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"'  # on a drawing's root: its layers named


def _layer_named(opened: str, key: str, named: bool = True) -> str:
    """A layer's group (``opened``, its ``<g ...>``) named as Inkscape shows a layer where ``named``
    (a drawing's own file, not a page's inline copy): its name and its key ("Metal 3 (M3)"), so a
    drawing opened in an editor lists its layers by name."""
    if not named:
        return opened
    label = escape(f"{title(key)} ({key})" if title(key) != key else key, quote=True)
    return opened.replace("<g ", f'<g inkscape:groupmode="layer" inkscape:label="{label}" ', 1)


def _printed(
    key: str, scheme: palette.Scheme, dense: bool, *, solid: bool = False, width: float | None = None, lowest: int = 1
) -> str:
    """A layer's group opened as a printed drawing has it (a document's figure through
    rsvg-convert: a PDF, or a PNG for a dense layout), its colours as attributes and no stylesheet
    (no ``light-dark()``, no ``color-mix()``): the page's look in ``scheme``'s fixed colours, its
    edges ``width`` wide (``EDGE_WIDTH`` unless given), black or, in a ``dense`` drawing and on a solid, its own; a solid's faces
    each their own fill (``_paint``), a well's a quarter opaque; a metal's hue counted from the
    stack's ``lowest`` metal (``palette.lowest_metal``)."""
    style = palette.layer(key, lowest)
    width = EDGE_WIDTH if width is None else width
    edge = style.edge(scheme) if dense or solid else EDGE
    if solid:
        fill, opacity, dash = "", 0.25 if style.group is LayerGroup.WELL else 1.0, ""
    else:
        fill = f' fill="{style.fill(scheme) if style.opacity else "none"}"'
        opacity = style.opacity
        dash = f' stroke-dasharray="{_n(style.dash[0])} {_n(style.dash[1])}"' if style.dash else ""
    return (
        f'<g{fill} fill-opacity="{_n(opacity)}" stroke="{edge}" stroke-width="{_w(width)}" '
        f'stroke-linejoin="round"{dash}>'
    )


def _paint(shade: float, key: str, scheme: palette.Scheme | None, lowest: int = 1) -> str:
    """A solid's face's colour: on a page its share of its layer's colour for the stylesheet to mix
    (``--l``); printed, the colour itself, mixed as the stylesheet would: the layer's colour 55 %
    toward the paper, then that much of it toward black."""
    if scheme is None:
        return f'style="--l:{shade * 100:.0f}%"'
    colour, paper, share = palette.layer(key, lowest).fill(scheme), palette.paper(scheme), round(shade * 100) / 100
    mixed = (round((0.55 * int(colour[i : i + 2], 16) + 0.45 * int(paper[i : i + 2], 16)) * share) for i in (1, 3, 5))
    return f'fill="#{"".join(f"{value:02x}" for value in mixed)}"'


def _fitted(wide: float, tall: float, pad: float, aside: float = 0.0) -> tuple[float, float, float]:
    """A drawing's scale, its box's height and its inset from the left in the page's figure box
    (``style.page_figure``) less ``aside`` on the right (a legend's): as wide as that, or, where
    that would stand higher than the box's limit, as high as the limit and centred."""
    width, _, limit = style.page_figure()
    width -= aside
    scale = (width - 2 * pad) / wide
    height = tall * scale + 2 * pad + 26
    if height <= limit:
        return scale, height, 0.0
    scale = (limit - 2 * pad - 26) / tall
    return scale, limit, (width - 2 * pad - wide * scale) / 2


def top(
    geometry: Geometry,
    *,
    marks: Sequence[Mark] = (),
    faded: bool = False,
    standalone: bool = True,
    hidden: Sequence[str] = (),
    labels: bool = False,
    scheme: palette.Scheme | None = None,
    dimensions: bool = False,
    legend: bool = False,
    heading: str = "",
    fields: Mapping[str, object] | None = None,
    edges: Edges = Edges.AUTO,
) -> str:
    """The layout from above in the page's figure box (640 wide, at most 560 high), framed by its
    shapes alone (no boundary drawn): each layer's shapes in drawing order, each mark's outline with
    its rule over a drawing ``faded`` for it. ``hidden``: layers left out (the implants). With
    ``labels``, each of the GDS's text labels at its point, small (its note beside it under the
    pointer); without (the thesis's and the reports' views: owner, 2026-12-04), none. With a
    ``scheme``, printed (``_printed``): shapes and marks (``_printed_marks``), in its fixed colours,
    framed tight, the shapes ``faded`` there too; no labels. With ``dimensions``, its left and
    bottom edges dimensioned as the solids' are (``_dimensions``; owner, 2026-12-04: "the same as
    you show the dimensions on both ends in the 3D view"), the shapes' extent to the nearest µm;
    with ``legend``, its layers' colours in a column right of it, the stack's highest on top
    (``_extras``). With a ``heading`` or ``fields`` (the block's name; the kit and the parameters
    that made it), a title block over it (``_heading``). ``edges``: how its shapes are edged (``Edges``)."""
    keys = [key for key in geometry.ordered() if key not in hidden and palette.layer(key).visible]
    lowest = palette.lowest_metal(geometry.layers)
    x0, y0, x1, y1 = geometry.box
    # the shapes' own extent (the boundary's where there are none)
    points = [p for key in keys for polygon in geometry.layers[key] for p in polygon[0]] or [(x0, y0), (x1, y1)]
    left, right = min(x for x, _ in points), max(x for x, _ in points)
    low, high = min(y for _, y in points), max(y for _, y in points)
    pad = EDGE_WIDTH if scheme else 14.0
    aside = _aside(keys) if legend else 0.0
    room = ROOM if dimensions else 0.0  # the left edge's dimension
    scale, height, inset = (_tight if scheme else _fitted)(right - left, high - low, pad, aside + room)
    inset += room

    def at(x: float, y: float) -> tuple[float, float]:
        return (pad + inset + (x - left) * scale, pad + (high - y) * scale)

    placed = {
        key: [[[at(x, y) for x, y in ring] for ring in polygon] for polygon in geometry.layers[key]] for key in keys
    }
    ink = _ink((ring for polygons in placed.values() for polygon in polygons for ring in polygon), height)
    crowded = _crowded(ink, edges)
    dense = " dense" if crowded else ""
    groups = [
        _layer_named(
            _printed(key, scheme, crowded, lowest=lowest) if scheme else f'<g class="ly ly-{palette.css_name(key)}">',
            key,
            standalone,
        )
        + "".join(f'<path d="{"".join(_path(ring) for ring in polygon)}" fill-rule="evenodd"/>' for polygon in polygons)
        + "</g>"
        for key, polygons in placed.items()
    ]
    extra, total = _extras(keys, height, pad, scheme, crowded, aside=aside, lowest=lowest)
    if dimensions:  # the bottom edge left to right, the left edge bottom to top
        corner = ((left, low), at(left, low))
        dimensioned, lowest = _dimensions(
            [(corner, ((right, low), at(right, low))), (corner, ((left, high), at(left, high)))],
            geometry.micron,
            scheme,
        )
        extra += dimensioned
        total = max(total, lowest)
    if scheme:
        wide = room + scale * (right - left) + 2 * pad
        head = _heading(heading, fields or {}, wide + aside, scheme)
        shapes = f'<g opacity="0.35">{"".join(groups)}</g>' if faded else "".join(groups)
        drawing = f"{shapes}{_printed_marks(marks, at, scheme, wide)}{extra}"
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg"{INKSCAPE} viewBox="0 0 {_n(wide + aside)} {_n(total + head[1])}" role="img" '
            f'aria-label="layout, top view">{_under(head, drawing)}</svg>'
        )
    pins = []
    for label in geometry.labels if labels else ():
        px, py = at(label.x, label.y)
        tip = ""
        if label.note:
            text = f"{label.text} · {label.note}"
            width = len(text) * 7.0 + 12
            tx = min(max(px - width / 2, 2), 638 - width)
            tip = (
                f'<g class="tip"><rect x="{_n(tx)}" y="{_n(py - 36)}" width="{_n(width)}" height="20" rx="3"/>'
                f'<text x="{_n(tx + width / 2)}" y="{_n(py - 21.5)}" text-anchor="middle" style="font-size:13px">{escape(text)}</text></g>'
            )
        # its net's name a class too (``net-<name>``): a schematic's net under the pointer lights it
        pins.append(
            f'<g class="pin net-{pick.name(label.text)}"><circle class="hit" cx="{_n(px)}" cy="{_n(py)}" r="5"/>'
            f'<text x="{_n(px)}" y="{_n(py)}">{escape(label.text)}</text>{tip}</g>'
        )
    found = []
    for mark in marks:
        ring = [at(x, y) for x, y in mark.points]
        mx, my = min(x for x, _ in ring), min(y for _, y in ring)
        wide, tall = max(x for x, _ in ring) - mx, max(y for _, y in ring) - my
        cx, cy, reach = mx + wide / 2, my + tall / 2, math.hypot(wide, tall) / 2
        text = f"{mark.rule}, {mark.note}" if mark.note else mark.rule
        classes = " ".join(["mark", *(["quiet"] if mark.quiet else []), *(f"mark-{name}" for name in mark.names())])
        if mark.quiet:  # its own outline alone takes the pointer: no disc, no ring
            found.append(
                f'<g class="{classes}"><path d="{_path(ring)}"/><text x="{_n(mx)}" y="{_n(my - 4)}">{escape(text)}</text></g>'
            )
            continue
        # its shapes in red (``Mark.shapes``, else its outline); a small mark is found by more than
        # its shapes: a clear disc under them takes the pointer
        shapes = (
            "".join(
                f'<path d="{"".join(_path([at(x, y) for x, y in part]) for part in polygon)}" fill-rule="evenodd"/>'
                for polygon in mark.shapes
            )
            or f'<path d="{_path(ring)}"/>'
        )
        found.append(
            f'<g class="{classes}"><circle class="hit" cx="{_n(cx)}" cy="{_n(cy)}" r="{_n(max(reach, 9))}"/>'
            f'{shapes}<text x="{_n(mx)}" y="{_n(my - 4)}">{escape(text)}</text></g>'
        )
    tied = f"<style>{links(marks)}</style>" if marks else ""
    head = _heading(heading, fields or {}, 640.0, scheme)
    drawing = f"{''.join(groups)}{''.join(found)}{''.join(pins)}{extra}{_named(keys, pad, height - 8)}"
    return (
        f'<svg class="layout{" faded" if faded else ""}{dense}" xmlns="http://www.w3.org/2000/svg"{INKSCAPE if standalone else ""} viewBox="0 0 640 {_n(total + head[1])}" '
        f'role="img" aria-label="layout, top view">{_style(keys, standalone)}{tied}{_under(head, drawing)}</svg>'
    )


def _printed_marks(marks: Sequence[Mark], at: Any, scheme: palette.Scheme, wide: float) -> str:
    """A check's marks as a printed drawing shows them (a status figure of a layout that fails its
    DRC): each mark's shapes (``Mark.shapes``: the layout's own shapes its findings lie on, else
    their geometry; else its outline) filled and edged in the series' second colour (red, the
    page's ``--s2``) over the faded drawing, with no ring round them (owner, 2026-12-04: "just
    highlight in red the actual structure"); its rule centred above them (below at the top edge),
    left out where it would cover a name already written. A quiet mark (a part's place, seen only
    when picked) is left out: print has no pointer."""
    red, parts, taken = palette.series(1, scheme), [], []
    for mark in marks:
        if mark.quiet:
            continue
        polygons = [[[at(x, y) for x, y in part] for part in polygon] for polygon in mark.shapes] or [
            [[at(x, y) for x, y in mark.points]]
        ]
        xs = [x for polygon in polygons for part in polygon for x, _ in part]
        ys = [y for polygon in polygons for part in polygon for _, y in part]
        mx, my, mw, mh = min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
        text = f"{mark.rule}, {mark.note}" if mark.note else mark.rule
        named = ""
        if text:
            span = 6.0 * len(text)
            tx = min(max(mx + mw / 2 - span / 2, 2.0), wide - span)
            ty = my - 4 if my >= 16 else my + mh + 14
            box = (tx, ty - 11, tx + span, ty + 2)
            if not any(box[0] < o[2] and o[0] < box[2] and box[1] < o[3] and o[1] < box[3] for o in taken):
                taken.append(box)
                named = (
                    f'<text x="{_n(tx)}" y="{_n(ty)}" font-size="12" font-family="serif" stroke="none" '
                    f'fill-opacity="1">{escape(text)}</text>'
                )
        shapes = "".join(
            f'<path d="{"".join(_path(part) for part in polygon)}" fill-rule="evenodd"/>' for polygon in polygons
        )
        parts.append(
            f'<g fill="{red}" stroke="{red}" stroke-width="1.5" stroke-linejoin="round" fill-opacity="0.55">{shapes}{named}</g>'
        )
    return "".join(parts)


def _unit(vector: Sequence[float]) -> list[float]:
    length = math.sqrt(sum(v * v for v in vector))
    return [v / length for v in vector]


def _light(nx: float, ny: float, nz: float) -> float:
    """A face's share of its colour by its outward normal: an ambient part, more from above, a sun
    from the front left and above, a fill light from behind."""
    sun, fill = _unit([0.6, -1, 1.4]), _unit([-1, 0.8, 0.6])
    return min(
        1.0,
        0.28
        + 0.22 * (0.5 + 0.5 * nz)
        + 0.5 * max(0.0, nx * sun[0] + ny * sun[1] + nz * sun[2])
        + 0.12 * max(0.0, nx * fill[0] + ny * fill[1] + nz * fill[2]),
    )


# the true isometric view, as FRIDA's former 3-D page (render_layout3d.py) took it: from a corner's diagonal
# (azimuth -45 degrees), as high above as it is out (owner, 2026-12-04)
ISOMETRIC = math.degrees(math.atan(1 / math.sqrt(2)))  # 35.26 degrees


def solid(
    geometry: Geometry,
    heights: Mapping[str, tuple[float, float]],
    *,
    azimuth: float = -45.0,
    elevation: float = ISOMETRIC,
    stretch: float = 1.0,
    standalone: bool = True,
    scheme: palette.Scheme | None = None,
    dimensions: bool = False,
    legend: bool = False,
    heading: str = "",
    fields: Mapping[str, object] | None = None,
    edges: Edges = Edges.AUTO,
) -> str:
    """The layout as solids in the page's figure box, seen from ``azimuth`` degrees around it and ``elevation``
    above (orthographic): each layer's shapes extruded between its ``heights`` (in the geometry's
    unit, times ``stretch`` where a stack is thin beside its extent: a board's), the walls that face
    the viewer and the tops drawn far to near, layer by layer from the lowest. With a ``scheme``,
    printed (``_printed``): in its fixed colours, each face's shade mixed in, framed tight. With
    ``dimensions``, its two near bottom edges dimensioned, the block's length along each to the
    nearest µm (``_dimensions``; owner, 2026-12-04: a length across the screen is no length of the
    layout, and a bar under the box stood too far from it); with ``legend``, its layers right of it
    (``_extras``); with a ``heading`` or ``fields``, a title block over it (``_heading``). ``edges``: as
    ``top``'s; a solid's faces are edged in their layer's colour either way."""
    turn, tilt = math.radians(azimuth), math.radians(elevation)
    keys = [key for key in geometry.ordered() if key in heights and palette.layer(key).visible]
    lowest = palette.lowest_metal(geometry.layers)
    keys.sort(key=lambda key: (heights[key][1], heights[key][0]))

    def project(x: float, y: float, z: float) -> tuple[float, float, float]:
        across = x * math.cos(turn) - y * math.sin(turn)
        away = x * math.sin(turn) + y * math.cos(turn)
        return (
            across,
            -(away * math.sin(tilt) + z * stretch * math.cos(tilt)),
            away * math.cos(tilt) - z * stretch * math.sin(tilt),
        )

    drawn: list[
        tuple[
            str,
            list[tuple[float, list[tuple[float, float, float]], float]],
            list[list[list[tuple[float, float, float]]]],
        ]
    ] = []
    every: list[tuple[float, float, float]] = []
    for key in keys:
        low, high = heights[key]
        walls, tops = [], []
        for polygon in geometry.layers[key]:
            rings = []
            for ring in polygon:
                rings.append([project(x, y, high) for x, y in ring])
                for index, (x1, y1) in enumerate(ring):
                    x2, y2 = ring[(index + 1) % len(ring)]
                    length = math.hypot(x2 - x1, y2 - y1) or 1.0
                    nx, ny = -(y2 - y1) / length, (x2 - x1) / length  # outward: hulls run clockwise, holes counter
                    if nx * math.sin(turn) + ny * math.cos(turn) >= 0:  # faces away from the viewer
                        continue
                    wall = [project(x1, y1, low), project(x2, y2, low), project(x2, y2, high), project(x1, y1, high)]
                    walls.append((sum(p[2] for p in wall) / 4, wall, _light(nx, ny, 0.0)))
            tops.append(rings)
            every += [p for ring in rings for p in ring]
        every += [p for _, wall, _ in walls for p in wall]
        walls.sort(key=lambda wall: -wall[0])
        drawn.append((key, walls, tops))
    if not every:
        return '<svg class="layout" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 40"></svg>'
    left, right = min(p[0] for p in every), max(p[0] for p in every)
    up, down = min(p[1] for p in every), max(p[1] for p in every)
    pad = max(EDGE_WIDTH if scheme else 14.0, 14.0 if dimensions else 0.0)  # room for the dimensions
    aside = _aside(keys) if legend else 0.0
    scale, height, inset = (_tight if scheme else _fitted)(right - left, down - up, pad, aside)

    def at(point: tuple[float, float, float]) -> tuple[float, float]:
        return (pad + inset + (point[0] - left) * scale, pad + (point[1] - up) * scale)

    lit = _light(0.0, 0.0, 1.0)
    placed = [[at(p) for p in wall] for _, walls, _ in drawn for _, wall, _ in walls]
    placed += [[at(p) for p in ring] for _, _, tops in drawn for rings in tops for ring in rings]
    ink = _ink(placed, height)
    crowded, width = _crowded(ink, edges), _width(ink)
    dense = " dense" if crowded else ""
    thinned = f' style="--w: {_w(width)}"' if width < EDGE_WIDTH else ""
    groups = []
    for key, walls, tops in drawn:
        body = "".join(
            f'<path d="{_path([at(p) for p in wall])}" {_paint(shade, key, scheme, lowest)}/>'
            for _, wall, shade in walls
        )
        body += "".join(
            f'<path class="top" d="{"".join(_path([at(p) for p in ring]) for ring in rings)}" fill-rule="evenodd" {_paint(lit, key, scheme, lowest)}/>'
            for rings in tops
        )
        opened = (
            _printed(key, scheme, crowded, solid=True, width=width, lowest=lowest)
            if scheme
            else f'<g class="solid ly ly-{palette.css_name(key)}">'
        )
        groups.append(f"{_layer_named(opened, key, standalone)}{body}</g>")
    extra, total = _extras(keys, height, pad, scheme, crowded, aside=aside, solid=True, lowest=lowest)
    if dimensions and keys:  # the block's two near bottom edges, dimensioned
        floor = min(heights[key][0] for key in keys)
        xs = [x for key in keys for polygon in geometry.layers[key] for x, _ in polygon[0]]
        ys = [y for key in keys for polygon in geometry.layers[key] for _, y in polygon[0]]
        corners = [((x, y), at(project(x, y, floor))) for x in (min(xs), max(xs)) for y in (min(ys), max(ys))]
        nearest = max(corners, key=lambda corner: corner[1][1])
        ends = (min(corners, key=lambda corner: corner[1][0]), max(corners, key=lambda corner: corner[1][0]))
        dimensioned, lowest = _dimensions([(ends[0], nearest), (nearest, ends[1])], geometry.micron, scheme)
        extra += dimensioned
        total = max(total, lowest)
    if scheme:
        wide = scale * (right - left) + 2 * pad + aside
        head = _heading(heading, fields or {}, wide, scheme)
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg"{INKSCAPE} viewBox="0 0 {_n(wide)} {_n(total + head[1])}" '
            f'role="img" aria-label="layout as solids, from {azimuth:g} degrees">{_under(head, "".join(groups) + extra)}</svg>'
        )
    head = _heading(heading, fields or {}, 640.0, scheme)
    drawing = f"{''.join(groups)}{extra}{_named(keys, pad, height - 8)}"
    return (
        f'<svg class="layout{dense}"{thinned} xmlns="http://www.w3.org/2000/svg"{INKSCAPE if standalone else ""} viewBox="0 0 640 {_n(total + head[1])}" role="img" '
        f'aria-label="layout as solids, from {azimuth:g} degrees">{_style(keys, standalone)}{_under(head, drawing)}</svg>'
    )


def legend(keys: Sequence[str]) -> str:
    """A page's legend of layers: each a box that hides the layer when unticked, a swatch and its
    name, the other layers fading while it is under the pointer."""
    rows = "".join(
        f'<label class="name-{palette.css_name(key)}"><input type="checkbox" class="show-{palette.css_name(key)}" checked> '
        f'<svg width="14" height="14" class="ly ly-{palette.css_name(key)}"><path d="M1 1H13V13H1Z"/></svg> '
        f"{escape(title(key))}</label> "
        for key in keys
    )
    return f'<fieldset class="layers layout">{rows}</fieldset>'


def views(name: str, drawings: Sequence[tuple[str, str]], title: str = "") -> str:
    """Several drawings of one layout in one place on a page, a radio button to each (its label and
    its SVG): the first shown at first; ``title`` the switch's label, left of its buttons. ``name``
    tells this switch from a page's others."""
    slug = palette.css_name(name)
    buttons = "".join(
        f'<label><input type="radio" name="view-{slug}" class="pick-{index}"{" checked" if index == 0 else ""}> {escape(label)}</label> '
        for index, (label, _) in enumerate(drawings)
    )
    shown = "".join(f'<div class="view view-{index}">{drawing}</div>' for index, (_, drawing) in enumerate(drawings))
    rules = " ".join(
        f".views-{slug}:has(.pick-{index}:checked) .view-{index} {{ display: block; }}"
        for index in range(len(drawings))
    )
    said = f'<span class="group">{escape(title)}</span> ' if title else ""
    return f'<div class="views views-{slug}"><style>{rules}</style><fieldset>{said}{buttons}</fieldset>{shown}</div>'


EDGE = "#000000"  # every layout shape's edge, the same on a light and a dark page
EDGE_WIDTH = 0.6  # its width on screen (non-scaling)
# the share of a drawing its black edges may cover; past it (a channel's thousands of small shapes would
# darken under them) each shape is edged in its layer's own colour instead (owner, 2026-12-04)
MOST_INK = 0.6  # past it: the ADC digital, a channel, a capacitor array as solids; short of it: a comparator
# a solid's edges' least width, however dense it is: the owner's best for a large layout (2026-12-04)
THINNEST = 0.25
SIDES = (-45, 45, 135, 225)  # the sides a report's solids are seen from: the four isometric diagonals
MOST_CORNERS = 8_000  # a layout's corners up to which a report draws its solids (each side draws every wall)
MOST_MARKS = 200  # a check's marks drawn on a layout
MOST_PINS_SHOWN = 24  # a layout's pin labels shown at first (more: hidden until their box is ticked)


def shown_keys(geometry: Geometry) -> list[str]:
    """The layout's layers its legend lists: those its palette shows."""
    return [key for key in geometry.ordered() if palette.layer(key).visible]


def toggles(geometry: Geometry, *, marks: bool = False, labels: bool = False) -> str:
    """A drawing's own boxes: one that shows its pin labels (ticked at first up to
    ``MOST_PINS_SHOWN`` of them), where it has any and draws them (``labels``, as ``top`` takes it),
    and one that shows a check's marks on it (its annotations). They act on the drawing they stand
    in (``drawn``) and print as they are set."""
    boxes = []
    if labels and geometry.labels:
        ticked = " checked" if len(geometry.labels) <= MOST_PINS_SHOWN else ""
        boxes.append(
            f'<label><input type="checkbox" class="show-pins"{ticked}> pin labels ({len(geometry.labels)})</label> '
        )
    if marks:
        boxes.append('<label><input type="checkbox" class="show-marks" checked> annotations</label> ')
    return f'<fieldset class="layers toggles">{"".join(boxes)}</fieldset>' if boxes else ""


def drawn(*parts: str) -> str:
    """A drawing's parts in the box its own boxes act on (``toggles``)."""
    return f'<div class="drawn">{"".join(parts)}</div>'


def overview(
    name: str,
    geometry: Geometry,
    heights: Mapping[str, tuple[float, float]] | None = None,
    *,
    stretch: float = 1.0,
    sides: Sequence[float] = SIDES,
    most: int | None = MOST_CORNERS,
    edges: Edges = Edges.AUTO,
) -> tuple[str, str]:
    """A layout as a report shows it: for a page, its layers' legend over its views behind a switch
    (``name`` tells it from the page's others): from above, then as solids seen from ``sides``
    where ``heights`` are given and it has at most ``most`` corners (None: any; ``stretch`` as
    ``solid`` takes it); for Markdown, the view from above. ``edges``: how its shapes are edged (``Edges``)."""
    made = [("top", top(geometry, standalone=False, edges=edges))]
    if heights and (most is None or geometry.points() <= most):
        made += [
            (f"{side:g}°", solid(geometry, heights, azimuth=side, stretch=stretch, standalone=False, edges=edges))
            for side in sides
        ]
    shown = views(name, made) if len(made) > 1 else made[0][1]
    return drawn(toggles(geometry), legend(shown_keys(geometry)), shown), top(geometry, edges=edges)


@dataclass
class Finding:
    """One finding of a check on a layout: its rule, its box (left, bottom, right, top, in the
    geometry's unit; a point where both corners are one), where a table lists the findings one by
    one its own text, and where the checker gave it, its own geometry (``shape``: an edge's two
    ends; an edge pair's two edges as one outline, the gap or the width between them; a polygon's
    or a box's outline)."""

    rule: str
    box: tuple[float, float, float, float]
    what: str = ""
    shape: tuple[tuple[float, float], ...] = ()


# how far round a finding the layout's shapes it lies on are drawn red: a share of the layout's
# width each side (its surroundings, not a die-wide rail)
AROUND = 0.02


def _on(
    edge: tuple[tuple[float, float], tuple[float, float]],
    side: tuple[tuple[float, float], tuple[float, float]],
    near: float,
) -> bool:
    """Whether ``edge`` lies in part on ``side`` (both on one line, ``near`` apart at most, sharing
    more than ``near`` of their length): a checker's edge on a shape's edge."""
    (ax, ay), (bx, by) = side
    dx, dy = bx - ax, by - ay
    length = math.hypot(dx, dy)
    if not length:
        return False
    (px, py), (qx, qy) = edge
    if abs((px - ax) * dy - (py - ay) * dx) > near * length or abs((qx - ax) * dy - (qy - ay) * dx) > near * length:
        return False
    first, last = ((px - ax) * dx + (py - ay) * dy) / length, ((qx - ax) * dx + (qy - ay) * dy) / length
    return min(max(first, last), length) - max(min(first, last), 0.0) > near


def _clip(ring: Ring, box: tuple[float, float, float, float]) -> Ring:
    """``ring`` cut to ``box`` (left, bottom, right, top), its outline along the box's edges where
    it runs out of it.

    Ref: I. E. Sutherland and G. W. Hodgman, "Reentrant polygon clipping", Commun. ACM 17(1),
    32-42, 1974 (one window edge at a time)."""
    left, bottom, right, top_ = box
    sides = (
        (lambda p: p[0] >= left, lambda p, q: (left, p[1] + (q[1] - p[1]) * (left - p[0]) / (q[0] - p[0]))),
        (lambda p: p[0] <= right, lambda p, q: (right, p[1] + (q[1] - p[1]) * (right - p[0]) / (q[0] - p[0]))),
        (lambda p: p[1] >= bottom, lambda p, q: (p[0] + (q[0] - p[0]) * (bottom - p[1]) / (q[1] - p[1]), bottom)),
        (lambda p: p[1] <= top_, lambda p, q: (p[0] + (q[0] - p[0]) * (top_ - p[1]) / (q[1] - p[1]), top_)),
    )
    for inside, cross in sides:
        points, ring = ring, []
        for index, point in enumerate(points):
            last = points[index - 1]
            if inside(point):
                if not inside(last):
                    ring.append(cross(last, point))
                ring.append(point)
            elif inside(last):
                ring.append(cross(last, point))
        if not ring:
            return []
    return ring


class _Near:
    """A layout's shapes by the squares of a grid over it that their boxes reach: the shapes round
    a place, found without going through them all."""

    def __init__(self, geometry: Geometry, squares: int = 64) -> None:
        x0, y0, x1, y1 = geometry.box
        self.origin, self.side = (x0, y0), max(x1 - x0, y1 - y0, 1e-9) / squares
        self.shapes: list[tuple[Polygon, tuple[float, float, float, float]]] = []
        self.grid: dict[tuple[int, int], list[int]] = {}
        for polygons in geometry.layers.values():
            for polygon in polygons:
                xs, ys = [x for x, _ in polygon[0]], [y for _, y in polygon[0]]
                box = (min(xs), min(ys), max(xs), max(ys))
                for square in self._squares(box):
                    self.grid.setdefault(square, []).append(len(self.shapes))
                self.shapes.append((polygon, box))

    def _squares(self, box: tuple[float, float, float, float]) -> Iterable[tuple[int, int]]:
        (x0, y0), side = self.origin, self.side
        for i in range(math.floor((box[0] - x0) / side), math.floor((box[2] - x0) / side) + 1):
            for j in range(math.floor((box[1] - y0) / side), math.floor((box[3] - y0) / side) + 1):
                yield i, j

    def around(self, box: tuple[float, float, float, float]) -> list[Polygon]:
        """The shapes whose boxes meet ``box``."""
        found = {index for square in self._squares(box) for index in self.grid.get(square, ())}
        return [
            polygon
            for polygon, (l, b, r, t) in (self.shapes[index] for index in sorted(found))
            if l <= box[2] and box[0] <= r and b <= box[3] and box[1] <= t
        ]


def _touches(point: tuple[float, float], side: tuple[tuple[float, float], tuple[float, float]], near: float) -> bool:
    """Whether ``point`` lies on ``side`` (``near`` from it at most)."""
    (ax, ay), (bx, by), (px, py) = side[0], side[1], point
    dx, dy = bx - ax, by - ay
    length = dx * dx + dy * dy
    along = 0.0 if not length else min(max(((px - ax) * dx + (py - ay) * dy) / length, 0.0), 1.0)
    return math.hypot(ax + along * dx - px, ay + along * dy - py) <= near


def _inside(point: tuple[float, float], ring: Sequence[tuple[float, float]]) -> bool:
    """Whether ``point`` lies in ``ring`` (on its outline counts as in).

    Ref: M. Shimrat, "Algorithm 112: Position of point relative to polygon", Commun. ACM 5(8), 434,
    1962 (the crossing-number test: a ray from the point crosses the outline an odd number of times)."""
    px, py = point
    crossed = False
    for index, (bx, by) in enumerate(ring):
        ax, ay = ring[index - 1]
        if _touches(point, ((ax, ay), (bx, by)), 1e-9):
            return True
        if (ay > py) != (by > py) and px < ax + (py - ay) * (bx - ax) / (by - ay):
            crossed = not crossed
    return crossed


def _area(ring: Sequence[tuple[float, float]]) -> float:
    """The area ``ring`` encloses (the shoelace formula)."""
    return abs(sum(ring[index - 1][0] * y - x * ring[index - 1][1] for index, (x, y) in enumerate(ring))) / 2


def _holding(near: _Near, point: tuple[float, float]) -> Polygon | None:
    """The smallest of the layout's shapes (any layer's) ``point`` lies in, out of its holes: the
    structure a checker's point names (an antenna finding's gate), not every layer stacked over it."""
    holding = [
        polygon
        for polygon in near.around((point[0], point[1], point[0], point[1]))
        if _inside(point, polygon[0]) and not any(_inside(point, hole) for hole in polygon[1:])
    ]
    return min(holding, key=lambda polygon: _area(polygon[0]), default=None)


def _lying_on(
    near: _Near, shapes: Sequence[Sequence[tuple[float, float]]], box: tuple[float, float, float, float], close: float
) -> list[Polygon]:
    """The layout's shapes (any layer's) that ``shapes`` (a place's findings' own geometry) lie on,
    each cut to ``box``: the structures at fault. A shape lies under a finding where an edge of the
    finding runs along one of its edges (a width, or an edge pair's two facing edges) or a corner
    of the finding touches it (the checker's edge across a gap, its ends on the two shapes); a
    finding that is one point (an antenna finding's gate) lies on the smallest shape it is in."""
    points = [shape[0] for shape in shapes if shape and all(point == shape[0] for point in shape)]
    shapes = [shape for shape in shapes if not (shape and all(point == shape[0] for point in shape))]
    edges = [
        (shape[index - 1], shape[index]) for shape in shapes for index in range(len(shape)) if len(shape) > 2 or index
    ]
    corners = [point for shape in shapes for point in shape]
    found = []
    for point in points:
        if (holding := _holding(near, point)) is not None:
            cut = [ring for ring in (_clip(part, box) for part in holding) if len(ring) > 2]
            if cut and cut not in found:
                found.append(cut)
    for polygon in near.around(box) if edges or corners else ():
        sides = (
            (part[index - 1], part[index])
            for part in polygon
            for index in range(len(part))
            if min(part[index - 1][0], part[index][0]) <= box[2]
            and box[0] <= max(part[index - 1][0], part[index][0])
            and min(part[index - 1][1], part[index][1]) <= box[3]
            and box[1] <= max(part[index - 1][1], part[index][1])
        )
        if any(
            any(_on(edge, side, close) for edge in edges) or any(_touches(point, side, close) for point in corners)
            for side in sides
        ):
            cut = [ring for ring in (_clip(part, box) for part in polygon) if len(ring) > 2]
            if cut:
                found.append(cut)
    return found


def finding_marks(
    found: Iterable[Finding],
    geometry: Geometry,
    *,
    listed: Collection[str] = (),
    waived: Collection[str] = (),
    most: int = MOST_MARKS,
) -> list[Mark]:
    """A check's findings as marks on a layout: those at one place (within 0.8 % of the layout's
    width) one mark, at least that wide, named by its rule (of several, their number) and said
    waived where all its rules are; at most ``most`` marks, evenly spaced through the places (a
    checker lists its findings left to right: the first alone would show one side), and beyond a
    dozen a name stands at its first mark alone (on every one they would cover each other).

    A mark shows the structure at fault in red (owner, 2026-12-04): where its findings carry their
    own geometry (``Finding.shape``), the layout's shapes they lie on (``_lying_on``), cut to
    ``AROUND`` of the layout's width round them (a finding that is one point: the smallest shape it
    is in); where they lie on none (a layer the checker derives), that geometry itself; where they carry none (an LVS finding's point), its box.

    A mark's keys are what a table's rows pick it by (``pick``): every rule it stands for (a table
    of rules: each row its rule's marks), and each of its findings' own text where a table lists
    the findings one by one (``listed``: the texts it lists; each row its own marks)."""
    least = 0.008 * (geometry.box[2] - geometry.box[0])
    found = list(found)
    near = _Near(geometry) if any(finding.shape for finding in found) else None
    places: dict[tuple[int, int], dict[str, Any]] = {}
    for finding in found:
        left, bottom, right, top_ = finding.box
        cx, cy = (left + right) / 2, (bottom + top_) / 2
        place = places.setdefault(
            (round(cx / least), round(cy / least)), {"rules": [], "whats": [], "shapes": [], "box": [cx, cy, cx, cy]}
        )
        if finding.rule not in place["rules"]:
            place["rules"].append(finding.rule)
        if finding.shape:
            place["shapes"].append(finding.shape)
        if finding.what in listed and finding.what not in place["whats"]:
            place["whats"].append(finding.what)
        box = place["box"]
        place["box"] = [min(box[0], left), min(box[1], bottom), max(box[2], right), max(box[3], top_)]
    marks: list[Mark] = []
    named: set[str] = set()
    found_places = list(places.values())
    # at most ``most``, evenly spaced through them: the first alone would be one side of the layout
    if len(found_places) > most:
        found_places = [found_places[index * len(found_places) // most] for index in range(most)]
    for place in found_places:
        left, bottom, right, top_ = place["box"]
        cx, cy = (left + right) / 2, (bottom + top_) / 2
        w, h = max(right - left, least), max(top_ - bottom, least)
        rules = place["rules"]
        text = rules[0] if len(rules) == 1 else f"{len(rules)} rules"
        shown = "" if len(places) > 12 and text in named else text
        ring = [(cx - w / 2, cy - h / 2), (cx - w / 2, cy + h / 2), (cx + w / 2, cy + h / 2), (cx + w / 2, cy - h / 2)]
        note = "waived" if shown and all(rule in waived for rule in rules) else ""
        shapes: tuple[Polygon, ...] = ()
        if near is not None and place["shapes"]:
            reach = AROUND * (geometry.box[2] - geometry.box[0])
            around = (left - reach, bottom - reach, right + reach, top_ + reach)
            shapes = tuple(_lying_on(near, place["shapes"], around, geometry.micron * 1e-3)) or tuple(
                [list(shape)] for shape in place["shapes"]
            )
        marks.append(Mark(shown, ring, note, (*rules, *place["whats"]), shapes=shapes))
        named.add(text)
    return marks


def marked(geometry: Geometry, marks: Sequence[Mark], edges: Edges = Edges.AUTO) -> tuple[str, str, tuple[str, ...]]:
    """A layout from above, faded, with a check's marks on it: for a page (with its own boxes, pin
    labels and the marks, and its layers' legend, as ``overview``'s), for Markdown, and the keys
    the marks carry (what the step's tables' rows can pick). ``edges``: as ``top``'s."""
    keys = tuple(dict.fromkeys(key for mark in marks for key in (mark.keys or (mark.rule,))))
    page = drawn(
        toggles(geometry, marks=True),
        legend(shown_keys(geometry)),
        top(geometry, marks=marks, faded=True, standalone=False, edges=edges),
    )
    return page, top(geometry, marks=marks, faded=True, edges=edges), keys
