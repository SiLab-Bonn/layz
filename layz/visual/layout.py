"""A layout drawn for a page or for print, as SVG text: from above (``top``: each layer's shapes in
its palette colour, half clear, outlined; labels; marker boxes over a faded drawing) and as solids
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
from html import escape
from pathlib import Path
from typing import Any

from . import palette, pick, style
from .palette import LayerGroup

Ring = list[tuple[float, float]]
Polygon = list[Ring]  # its hull, then its holes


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
    its rule alone where none are given, several where one mark stands for several findings."""

    rule: str
    points: Ring
    note: str = ""
    keys: tuple[str, ...] = ()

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


def read_gds(path: Path, layers: Mapping[str, tuple[int, int] | None], cell: str | None = None) -> Geometry:
    """A GDS's cell (its top cell where none is named) flattened onto generic layer keys through a
    kit's map (key to layer and datatype; None where the kit has no such layer), each layer merged; framed by its ``BND`` layer where the
    map and the cell have one, else by all its shapes; its texts as labels. In database units."""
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
        ".layout .ly path { stroke-width: 1.2; stroke-linejoin: round; vector-effect: non-scaling-stroke; }",
        ".layout .ly { transition: opacity .15s; }",
        # no bounding box: the layout's own shapes are its edge
        ".layout .bnd { display: none; }",
        # a pin label: small plain text at the pin itself (no dot, no ring), the pad its point
        ".layout .pin circle.dot { display: none; } .layout .hit { fill: transparent; stroke: none; }",
        ".layout .pin text { font-size: 7px; font-weight: normal; }",
        ".layout .tip, .layout .named { visibility: hidden; pointer-events: none; }",
        ".layout .tip rect { fill: Canvas; stroke: var(--ink); stroke-width: 1; }",
        ".layout .pin:hover .tip { visibility: visible; }",
        ".layout.faded .ly { opacity: .35; }",
        ".layout .mark path { fill: var(--s2); fill-opacity: .15; stroke: var(--s2); stroke-width: 1.5; vector-effect: non-scaling-stroke; }",
        ".layout .mark text { fill: var(--s2); font-size: 12px; }",
        # a mark under the pointer, or picked by its table's row (``links``): ringed, its outline heavier
        ".layout .mark { transition: opacity .15s; }",
        ".layout .mark .halo { fill: none; stroke: var(--s2); stroke-width: 3; visibility: hidden; vector-effect: non-scaling-stroke; }",
        ".layout .mark:hover .halo { visibility: visible; } .layout .mark:hover path { stroke-width: 3.5; fill-opacity: .7; }",
        # a solid's face: its layer's colour mixed toward the page as the top view's half-clear fill is, then shaded
        (
            ".layout .solid path { fill: color-mix(in srgb, color-mix(in srgb, var(--c) 55%, Canvas) var(--l), black); "
            "fill-opacity: 1; stroke: var(--e); stroke-width: .8; stroke-dasharray: none; }"
        ),
        ".layout .solid path.top { stroke-width: 1.2; }",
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
            f".ly-{name} path {{ fill: {fill}; fill-opacity: {style.opacity}; stroke: var(--{name}-e);{dash} }}"
        )
        if style.group is LayerGroup.WELL:
            rules.append(f".ly-{name}.solid path {{ fill-opacity: .25; }}")
        rules.append(f":root:has(.show-{name}:not(:checked)) .ly-{name} {{ display: none; }}")
        rules.append(
            f":root:has(.name-{name}:hover) .ly:not(.ly-{name}), svg:has(.ly-{name}:hover) .ly:not(.ly-{name}) {{ opacity: .2; }}"
        )
        rules.append(f"svg:has(.ly-{name}:hover) .named-{name} {{ visibility: visible; }}")
    return "\n".join(rules)


def links(marks: Sequence[Mark]) -> str:
    """The rules that tie a table's rows to a drawing's marks inside one row of a report
    (``flow.visual.pick``; no script): while a row of the table is under the pointer or holds the
    focus, the layout under the marks fades and the marks of its key are ringed and filled strongly
    (the others stay as they are); a mark under the pointer tints its rows."""
    return pick.rules(
        (name for mark in marks for name in mark.names()),
        "mark",
        " .halo { visibility: visible; }\n path { stroke-width: 3.5; fill-opacity: .7; }",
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


def _fitted(wide: float, tall: float, pad: float) -> tuple[float, float, float]:
    """A drawing's scale, its box's height and its inset from the left in the page's figure box
    (``style.page_figure``): as wide as the box, or, where that would stand higher than the box's
    limit, as high as the limit and centred."""
    width, _, limit = style.page_figure()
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
) -> str:
    """The layout from above in the page's figure box (640 wide, at most 560 high), framed by its
    shapes alone (no boundary drawn): each layer's shapes in drawing order, each label its text at
    its point, small (its note beside it under the pointer), each mark's outline with its rule over a
    drawing ``faded`` for it. ``hidden``: layers left out (the implants)."""
    keys = [key for key in geometry.ordered() if key not in hidden and palette.layer(key).visible]
    x0, y0, x1, y1 = geometry.box
    # the shapes' own extent (the boundary's where there are none)
    points = [p for key in keys for polygon in geometry.layers[key] for p in polygon[0]] or [(x0, y0), (x1, y1)]
    left, right = min(x for x, _ in points), max(x for x, _ in points)
    low, high = min(y for _, y in points), max(y for _, y in points)
    pad = 14.0
    scale, height, inset = _fitted(right - left, high - low, pad)

    def at(x: float, y: float) -> tuple[float, float]:
        return (pad + inset + (x - left) * scale, pad + (high - y) * scale)

    groups = []
    for key in keys:
        body = "".join(
            f'<path d="{"".join(_path([at(x, y) for x, y in ring]) for ring in polygon)}" fill-rule="evenodd"/>'
            for polygon in geometry.layers[key]
        )
        groups.append(f'<g class="ly ly-{palette.css_name(key)}">{body}</g>')
    pins = []
    for label in geometry.labels:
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
        classes = " ".join(["mark", *(f"mark-{name}" for name in mark.names())])
        # a small mark is found by more than its own outline: a clear disc takes the pointer, a ring shows it
        found.append(
            f'<g class="{classes}"><circle class="hit" cx="{_n(cx)}" cy="{_n(cy)}" r="{_n(max(reach, 9))}"/>'
            f'<path d="{_path(ring)}"/><circle class="halo" cx="{_n(cx)}" cy="{_n(cy)}" r="{_n(max(reach + 6, 14))}"/>'
            f'<text x="{_n(mx)}" y="{_n(my - 4)}">{escape(text)}</text></g>'
        )
    tied = f"<style>{links(marks)}</style>" if marks else ""
    return (
        f'<svg class="layout{" faded" if faded else ""}" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 {_n(height)}" '
        f'role="img" aria-label="layout, top view">{_style(keys, standalone)}{tied}{"".join(groups)}'
        f"{''.join(found)}{''.join(pins)}{_named(keys, pad, height - 8)}</svg>"
    )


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


def solid(
    geometry: Geometry,
    heights: Mapping[str, tuple[float, float]],
    *,
    azimuth: float = -35.0,
    elevation: float = 35.0,
    stretch: float = 1.0,
    standalone: bool = True,
) -> str:
    """The layout as solids in the page's figure box, seen from ``azimuth`` degrees around it and ``elevation``
    above (orthographic): each layer's shapes extruded between its ``heights`` (in the geometry's
    unit, times ``stretch`` where a stack is thin beside its extent: a board's), the walls that face
    the viewer and the tops drawn far to near, layer by layer from the lowest."""
    turn, tilt = math.radians(azimuth), math.radians(elevation)
    keys = [key for key in geometry.ordered() if key in heights and palette.layer(key).visible]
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
    pad = 14.0
    scale, height, inset = _fitted(right - left, down - up, pad)

    def at(point: tuple[float, float, float]) -> tuple[float, float]:
        return (pad + inset + (point[0] - left) * scale, pad + (point[1] - up) * scale)

    lit = f"{_light(0.0, 0.0, 1.0) * 100:.0f}%"
    groups = []
    for key, walls, tops in drawn:
        body = "".join(
            f'<path d="{_path([at(p) for p in wall])}" style="--l:{shade * 100:.0f}%"/>' for _, wall, shade in walls
        )
        body += "".join(
            f'<path class="top" d="{"".join(_path([at(p) for p in ring]) for ring in rings)}" fill-rule="evenodd" style="--l:{lit}"/>'
            for rings in tops
        )
        groups.append(f'<g class="solid ly ly-{palette.css_name(key)}">{body}</g>')
    return (
        f'<svg class="layout" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 {_n(height)}" role="img" '
        f'aria-label="layout as solids, from {azimuth:g} degrees">{_style(keys, standalone)}{"".join(groups)}'
        f"{_named(keys, pad, height - 8)}</svg>"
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


SIDES = (-35, 55, 145, 235)  # the sides a report's solids are seen from
MOST_CORNERS = 8_000  # a layout's corners up to which a report draws its solids (each side draws every wall)
MOST_MARKS = 200  # a check's marks drawn on a layout
MOST_PINS_SHOWN = 24  # a layout's pin labels shown at first (more: hidden until their box is ticked)


def shown_keys(geometry: Geometry) -> list[str]:
    """The layout's layers its legend lists: those its palette shows."""
    return [key for key in geometry.ordered() if palette.layer(key).visible]


def toggles(geometry: Geometry, *, marks: bool = False) -> str:
    """A drawing's own boxes: one that shows its pin labels (ticked at first up to
    ``MOST_PINS_SHOWN`` of them), where it has any, and one that shows a check's marks on it (its
    annotations). They act on the drawing they stand in (``drawn``) and print as they are set."""
    boxes = []
    if geometry.labels:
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
) -> tuple[str, str]:
    """A layout as a report shows it: for a page, its layers' legend over its views behind a switch
    (``name`` tells it from the page's others): from above, then as solids seen from ``sides``
    where ``heights`` are given and it has at most ``most`` corners (None: any; ``stretch`` as
    ``solid`` takes it); for Markdown, the view from above."""
    made = [("top", top(geometry, standalone=False))]
    if heights and (most is None or geometry.points() <= most):
        made += [
            (f"{side:g}°", solid(geometry, heights, azimuth=side, stretch=stretch, standalone=False)) for side in sides
        ]
    shown = views(name, made) if len(made) > 1 else made[0][1]
    return drawn(toggles(geometry), legend(shown_keys(geometry)), shown), top(geometry)


@dataclass
class Finding:
    """One finding of a check on a layout: its rule, its box (left, bottom, right, top, in the
    geometry's unit; a point where both corners are one) and, where a table lists the findings one
    by one, its own text."""

    rule: str
    box: tuple[float, float, float, float]
    what: str = ""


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
    waived where all its rules are; at most ``most`` marks, and beyond a dozen a name stands at its
    first mark alone (on every one they would cover each other).

    A mark's keys are what a table's rows pick it by (``pick``): every rule it stands for (a table
    of rules: each row its rule's marks), and each of its findings' own text where a table lists
    the findings one by one (``listed``: the texts it lists; each row its own marks)."""
    least = 0.008 * (geometry.box[2] - geometry.box[0])
    places: dict[tuple[int, int], dict[str, Any]] = {}
    for finding in found:
        left, bottom, right, top_ = finding.box
        cx, cy = (left + right) / 2, (bottom + top_) / 2
        place = places.setdefault(
            (round(cx / least), round(cy / least)), {"rules": [], "whats": [], "box": [cx, cy, cx, cy]}
        )
        if finding.rule not in place["rules"]:
            place["rules"].append(finding.rule)
        if finding.what in listed and finding.what not in place["whats"]:
            place["whats"].append(finding.what)
        box = place["box"]
        place["box"] = [min(box[0], left), min(box[1], bottom), max(box[2], right), max(box[3], top_)]
    marks: list[Mark] = []
    named: set[str] = set()
    for place in list(places.values())[:most]:
        left, bottom, right, top_ = place["box"]
        cx, cy = (left + right) / 2, (bottom + top_) / 2
        w, h = max(right - left, least), max(top_ - bottom, least)
        rules = place["rules"]
        text = rules[0] if len(rules) == 1 else f"{len(rules)} rules"
        shown = "" if len(places) > 12 and text in named else text
        ring = [(cx - w / 2, cy - h / 2), (cx - w / 2, cy + h / 2), (cx + w / 2, cy + h / 2), (cx + w / 2, cy - h / 2)]
        note = "waived" if shown and all(rule in waived for rule in rules) else ""
        marks.append(Mark(shown, ring, note, (*rules, *place["whats"])))
        named.add(text)
    return marks


def marked(geometry: Geometry, marks: Sequence[Mark]) -> tuple[str, str, tuple[str, ...]]:
    """A layout from above, faded, with a check's marks on it: for a page (with its own boxes, pin
    labels and the marks, and its layers' legend, as ``overview``'s), for Markdown, and the keys
    the marks carry (what the step's tables' rows can pick)."""
    keys = tuple(dict.fromkeys(key for mark in marks for key in (mark.keys or (mark.rule,))))
    page = drawn(
        toggles(geometry, marks=True),
        legend(shown_keys(geometry)),
        top(geometry, marks=marks, faded=True, standalone=False),
    )
    return page, top(geometry, marks=marks, faded=True), keys
