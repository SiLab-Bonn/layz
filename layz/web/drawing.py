"""A run's layouts as the report's drawings (layz.visual.layout): a board (layz.web.board.read, a
.hyp) or a GDS on its stack (layz.web.layout.gds) as shapes by generic layer key, drawn from
above, as solids and with a check's findings marked; KiCad's own drawings of a schematic or board,
one per colour scheme.

The copper layers count from the bottom, M1 to Mn, and the cuts between two of them V1 to Vn-1 (V1
joins M1 and M2): the keys layz.visual.palette colours. A drawing is 640 wide, so the shapes are
merged and smoothed to a third of a pixel of it: a via field is one shape, not ten thousand.
"""

from __future__ import annotations

import base64
import math
from collections.abc import Collection
from dataclasses import dataclass
from html import escape
from pathlib import Path

from layz.visual import layout
from layz.visual.layout import Geometry, Label, Mark
from layz.web.board import NM, copper

MOST_MARKS = 200  # findings drawn on a layout
MOST_LABELS = 24  # a layout's labels drawn (more would cover it)


@dataclass
class Board:
    """A layout ready to draw: its shapes (mm), each layer's bottom and top (mm), how far the
    solids' heights are stretched (a board is thin beside its extent), and each key's own name
    (M4: TopPad)."""

    geometry: Geometry
    heights: dict[str, tuple[float, float]]
    stretch: float
    names: dict[str, str]

    @property
    def keys(self) -> list[str]:
        return self.geometry.ordered()


def _circle(x: float, y: float, d: float):
    """A round pad or hole as an octagon (its corners on the circle)."""
    import klayout.db as kdb

    r = d / 2
    return kdb.DPolygon([kdb.DPoint(x + r * math.cos(a), y + r * math.sin(a)) for a in (math.pi / 8 + k * math.pi / 4 for k in range(8))]).to_itype(NM)


def board(b: dict) -> Board:
    """A board or a GDS's layout (the dict layz.web.board.read and layz.web.layout.gds make) as
    shapes by generic key, with its stack's heights."""
    import klayout.db as kdb

    names = b["copper"]  # top to bottom, as the stackup lists them
    level = {name: len(names) - i for i, name in enumerate(names)}  # M1 at the bottom
    metal = copper(b)
    cuts = {k: kdb.Region() for k in range(1, len(names))}  # V<k>: between M<k> and M<k+1>

    def span(layers: list[str]) -> range:
        """The cuts a via through these copper layers makes (a padstack on every layer: all)."""
        on = [level[n] for n in layers if n in level] or list(level.values())
        return range(min(on), max(on))

    for c in b.get("cuts", []):  # a GDS's via shapes
        for k in span(c["layers"]):
            cuts[k].insert(kdb.DPolygon([kdb.DPoint(x, y) for x, y in c["pts"]]).to_itype(NM))
    for v in b["vias"]:  # a board's vias: the hole through its span, its pad on each copper layer
        on = span(v["layers"])
        if (v["drill"] or v["d"]) > 0:
            for k in on:
                cuts[k].insert(_circle(v["x"], v["y"], v["drill"] or v["d"]))
        for name, n in level.items():
            if on.start <= n <= on.stop and v["d"] > 0:
                metal[name].insert(_circle(v["x"], v["y"], v["d"]))

    x0, y0, x1, y1 = b["bbox"]
    tol = max(1, round(max(x1 - x0, y1 - y0) / 2000 / NM))  # a third of a pixel of the drawing

    def shapes(region) -> list:
        """A region's polygons (hull and holes, mm): merged, shapes nearer than ``tol`` joined,
        corners finer than it smoothed away."""
        drawn = region.merged().sized(tol).sized(-tol).smoothed(tol, True)
        return [[[(p.x * NM, p.y * NM) for p in poly.each_point_hull()]] + [[(p.x * NM, p.y * NM) for p in poly.each_point_hole(h)] for h in range(poly.holes())] for poly in drawn.each()]

    layers = {f"M{level[name]}": shapes(region) for name, region in metal.items()}
    layers.update({f"V{k}": shapes(region) for k, region in cuts.items()})
    layers = {key: polygons for key, polygons in layers.items() if polygons}

    z, tops = 0.0, {}
    for l in reversed(b["stackup"]):  # from the bottom up
        if l["type"] == "copper":
            tops[l["name"]] = (z, z + l["thickness_mm"])
        z += l["thickness_mm"]
    heights = {f"M{level[name]}": tops[name] for name in names if name in tops}
    by_level = {n: tops[name] for name, n in level.items() if name in tops}
    heights.update({f"V{k}": (by_level[k][1], by_level[k + 1][0]) for k in cuts if k in by_level and k + 1 in by_level})
    labels = [Label(l["text"], l["x"], l["y"]) for l in b.get("labels", [])]
    geometry = Geometry(layers, (x0, y0, x1, y1), labels if len(labels) <= MOST_LABELS else [], micron=1e-3)  # mm
    stretch = max(1.0, 0.04 * max(x1 - x0, y1 - y0) / z) if z > 0 else 1.0  # the stack about a twenty-fifth of the board's length
    own = {f"M{n}": name for name, n in level.items()}
    own.update({f"V{k}": f"{own[f'M{k + 1}']} / {own[f'M{k}']}" for k in cuts})
    return Board(geometry, heights, stretch, {key: own[key] for key in layers})


def views(name: str, b: Board) -> tuple[str, str]:
    """A layout's drawings for a page (its layers' legend, then from above and as solids from two
    sides behind a switch) and the one a Markdown page shows (from above)."""
    keys = b.keys
    shown = [("top", layout.top(b.geometry, standalone=False))]
    shown += [(f"{azimuth}°", layout.solid(b.geometry, b.heights, azimuth=azimuth, stretch=b.stretch, standalone=False)) for azimuth in (-35, 145)]
    return layout.legend(keys) + layout.views(name, shown), layout.top(b.geometry)


def marks(boxes: list[dict], b: Board, listed: Collection[str] = ()) -> list[Mark]:
    """A check's findings (markers.json: rule, what, box in mm) as marks on a layout: each at least
    five pixels of the drawing across, those at one place one mark (its rule named; of several,
    their number), at most MOST_MARKS of them. Beyond a dozen marks a name stands at its first
    mark alone (on every one they would cover each other).

    A mark's keys are what a table's rows pick it by (layz.visual.pick): every rule it stands for
    (a table of rules: each row its rule's marks), and each of its findings' own text where a table
    lists the findings one by one (``listed``: the texts it lists; each row its own marks)."""
    least = 0.008 * (b.geometry.box[2] - b.geometry.box[0])
    places: dict[tuple[int, int], dict] = {}
    for m in boxes:
        left, bottom, right, top = m["box"]
        cx, cy = (left + right) / 2, (bottom + top) / 2
        place = places.setdefault((round(cx / least), round(cy / least)), {"rules": [], "whats": [], "box": [cx, cy, cx, cy]})
        if m["rule"] not in place["rules"]:
            place["rules"].append(m["rule"])
        if m.get("what") in listed and m["what"] not in place["whats"]:
            place["whats"].append(m["what"])
        place["box"] = [min(place["box"][0], left), min(place["box"][1], bottom), max(place["box"][2], right), max(place["box"][3], top)]
    found, named = [], set()
    for place in list(places.values())[:MOST_MARKS]:
        left, bottom, right, top = place["box"]
        cx, cy, w, h = (left + right) / 2, (bottom + top) / 2, max(right - left, least), max(top - bottom, least)
        rules = place["rules"]
        text = rules[0] if len(rules) == 1 else f"{len(rules)} rules"
        ring = [(cx - w / 2, cy - h / 2), (cx - w / 2, cy + h / 2), (cx + w / 2, cy + h / 2), (cx + w / 2, cy - h / 2)]
        found.append(Mark("" if len(places) > 12 and text in named else text, ring, keys=(*rules, *place["whats"])))
        named.add(text)
    return found


def marked(boxes: list[dict], b: Board, listed: Collection[str] = ()) -> tuple[str, str, tuple[str, ...]]:
    """A layout from above, faded, a check's findings marked on it: for a page, for Markdown, and
    the keys its marks carry (what the step's tables' rows can pick)."""
    found = marks(boxes, b, listed)
    keys = tuple(dict.fromkeys(key for mark in found for key in mark.keys))
    return layout.top(b.geometry, marks=found, faded=True, standalone=False), layout.top(b.geometry, marks=found, faded=True), keys


def kicad(light: Path, dark: Path | None, about: str, wide: bool = False) -> str:
    """KiCad's drawing of a sheet or board for a page: its light export, and its dark one where
    the page's scheme is dark (without one, the light one on a white ground); each an image inside
    the page (no file beside it). ``wide``: for a step's wide part, where the page's "full size"
    box shows a drawing at its own size behind a scroll bar (the page's rule names its own
    drawings alone: this adds an image's)."""
    uri = lambda path: "data:image/svg+xml;base64," + base64.b64encode(Path(path).read_bytes()).decode()
    full = "<style>.row > .wide:has(.full:checked) img { max-width: none; }</style>" if wide else ""
    if dark is None:  # drawn for a white page alone: it keeps one on a dark page
        return f'{full}<img class="paper" alt="{escape(about, quote=True)}" src="{uri(light)}">'
    return f'{full}<picture><source media="(prefers-color-scheme: dark)" srcset="{uri(dark)}"><img alt="{escape(about, quote=True)}" src="{uri(light)}"></picture>'
