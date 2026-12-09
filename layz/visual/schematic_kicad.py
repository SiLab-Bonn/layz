"""A KiCad schematic (.kicad_sch) drawn as the report's own SVG, without KiCad: its symbols (each
library symbol's shapes and pins, placed by its position, rotation and mirror), wires, junctions,
labels, no-connect marks and texts, in the page's colours (``palette``'s CSS variables:
light or dark with the page), cropped to what it draws.

Every wire, junction, label and pin is classed by its net (``n-<net>``), the nets found as KiCad
finds them: wires joined at their ends, at a junction, where an end or a pin or a label lies on
another wire; labels of one name joined; a power symbol's pin named by its value. While one of
them is under the pointer its whole net is lit; and the layout of the same report row lights the
pads labelled with that net's name (``links``: the layout's pins carry ``net-<name>``), and a pad
under the pointer lights its net here. No script: CSS alone.

    from flow.visual import schematic_kicad as schematic
    sheet = schematic.read(Path("board.kicad_sch"))
    svg = schematic.svg(sheet)          # for a page (its rules inside)
    sheet.nets                          # {net: [(reference, pin number), ...]}

Ref: the file format and the symbol transform (rotation, then mirror, of the library's y-up
coordinates) are KiCad's (eeschema's sch_symbol.cpp, TRANSFORM; the S-expression schematic format
documentation, dev-docs.kicad.org "Schematic File Format").
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from html import escape
from pathlib import Path

from . import pick

Point = tuple[float, float]
PX_PER_MM = 4.0  # a drawing's own size (its "full size"): an A2 sheet some 2400 px wide


# ------------------------------------------------------------------------------------- S-expressions


def parse(text: str) -> list:
    """A KiCad file's S-expression as nested lists of atoms (quoted strings unquoted)."""
    stack: list[list] = [[]]
    for token in re.findall(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+', text):
        if token == "(":
            stack.append([])
        elif token == ")":
            done = stack.pop()
            stack[-1].append(done)
        elif token.startswith('"'):
            stack[-1].append(token[1:-1].replace('\\"', '"').replace("\\\\", "\\"))
        else:
            stack[-1].append(token)
    return stack[0][0]


def _all(node: list, head: str) -> list[list]:
    return [child for child in node[1:] if isinstance(child, list) and child and child[0] == head]


def _one(node: list, head: str) -> list | None:
    return next(iter(_all(node, head)), None)


def _xy(node: list | None) -> Point:
    return (float(node[1]), float(node[2])) if node else (0.0, 0.0)


def _hidden(node: list) -> bool:
    """Whether a property, a pin or its text is hidden: ``(hide yes)`` (KiCad 7 on), or ``hide`` in
    its effects (before)."""
    if any(child == "hide" for child in node[1:]) or any(len(h) > 1 and h[1] == "yes" for h in _all(node, "hide")):
        return True
    effects = _one(node, "effects")
    return bool(effects) and (
        any(child == "hide" for child in effects[1:])
        or any(len(h) > 1 and h[1] == "yes" for h in _all(effects, "hide"))
    )


# ------------------------------------------------------------------------------------- the sheet


@dataclass
class Pin:
    """A library pin: its connection point (library coordinates, y up), its direction into the body
    (degrees), length, name and number."""

    at: Point
    angle: float
    length: float
    name: str
    number: str
    hidden: bool = False


@dataclass
class Symbol:
    """A library symbol: its shapes and pins per unit (unit 0: every unit's), whether it is a power
    symbol (its pin's net its value), and whether its pins' names and numbers show."""

    shapes: dict[int, list[list]] = field(default_factory=dict)
    pins: dict[int, list[Pin]] = field(default_factory=dict)
    power: bool = False
    names: bool = True
    numbers: bool = True
    name_offset: float = 0.508


@dataclass
class Placed:
    """A symbol on the sheet: its library symbol, reference, value, unit, position, rotation and
    mirror, and its fields to draw (text, place, angle, justification)."""

    lib: str
    reference: str
    value: str
    unit: int
    at: Point
    angle: float
    mirror: str
    fields: list[tuple[str, Point, float, str]]


@dataclass
class Sheet:
    """A schematic sheet read: its library symbols, placed symbols, wires, junctions, labels (text,
    place, angle, kind), no-connect marks and texts; after ``connect``, each element's net and the
    nets' pins."""

    library: dict[str, Symbol]
    placed: list[Placed]
    wires: list[tuple[Point, Point]]
    junctions: list[Point]
    labels: list[tuple[str, Point, float, str]]
    no_connects: list[Point]
    texts: list[tuple[str, Point, float]]
    net_of: dict[tuple[int, int], str] = field(default_factory=dict)  # a point's key -> its net
    nets: dict[str, list[tuple[str, str]]] = field(default_factory=dict)


def _symbol(node: list) -> Symbol:
    """A library symbol from ``lib_symbols``: its sub-symbols ``<name>_<unit>_<style>`` (style 1:
    the normal one; De Morgan's alternate left out)."""
    made = Symbol(power=bool(_one(node, "power")))
    names, numbers = _one(node, "pin_names"), _one(node, "pin_numbers")
    made.names = not (names and _hidden(names))
    made.numbers = not (numbers and _hidden(numbers))
    if names and _one(names, "offset"):
        made.name_offset = float(_one(names, "offset")[1])
    for part in [node, *_all(node, "symbol")]:
        found = re.search(r"_(\d+)_(\d+)$", str(part[1])) if part is not node else None
        unit, style = (int(found.group(1)), int(found.group(2))) if found else (0, 1)
        if style not in (0, 1):
            continue
        for child in part[1:]:
            if not isinstance(child, list) or not child:
                continue
            if child[0] in ("rectangle", "polyline", "circle", "arc", "text"):
                made.shapes.setdefault(unit, []).append(child)
            elif child[0] == "pin":
                at = _one(child, "at")
                name, number = _one(child, "name"), _one(child, "number")
                made.pins.setdefault(unit, []).append(
                    Pin(
                        (float(at[1]), float(at[2])),
                        float(at[3]) if len(at) > 3 else 0.0,
                        float(_one(child, "length")[1]) if _one(child, "length") else 2.54,
                        str(name[1]) if name else "",
                        str(number[1]) if number else "",
                        _hidden(child),
                    )
                )
    return made


def read(path: Path) -> Sheet:
    """A .kicad_sch file as a ``Sheet``, its nets found (``connect``)."""
    root = parse(Path(path).read_text(errors="replace"))
    libs = _one(root, "lib_symbols") or ["lib_symbols"]
    library = {str(node[1]): _symbol(node) for node in _all(libs, "symbol")}
    placed = []
    for node in _all(root, "symbol"):
        lib_id = _one(node, "lib_id")
        if not lib_id:
            continue
        at = _one(node, "at")
        props = {str(p[1]): p for p in _all(node, "property")}
        fields = []
        for key in ("Reference", "Value"):
            prop = props.get(key)
            if prop is None or _hidden(prop) or not str(prop[2]):
                continue
            where = _one(prop, "at")
            effects = _one(prop, "effects")
            justify = _one(effects, "justify") if effects else None
            fields.append(
                (
                    str(prop[2]),
                    _xy(where),
                    float(where[3]) if where and len(where) > 3 else 0.0,
                    " ".join(str(j) for j in justify[1:]) if justify else "",
                )
            )
        mirror = _one(node, "mirror")
        unit = _one(node, "unit")
        placed.append(
            Placed(
                str(lib_id[1]),
                str(props["Reference"][2]) if "Reference" in props else "",
                str(props["Value"][2]) if "Value" in props else "",
                int(unit[1]) if unit else 1,
                _xy(at),
                float(at[3]) if at and len(at) > 3 else 0.0,
                str(mirror[1]) if mirror else "",
                fields,
            )
        )
    wires = [
        (_xy(pts[1]), _xy(pts[2]))
        for wire in _all(root, "wire")
        for pts in [_one(wire, "pts")]
        if pts and len(pts) >= 3
    ]
    labels = []
    for kind in ("label", "global_label", "hierarchical_label"):
        for node in _all(root, kind):
            at = _one(node, "at")
            labels.append((str(node[1]), _xy(at), float(at[3]) if at and len(at) > 3 else 0.0, kind))
    sheet = Sheet(
        library,
        placed,
        wires,
        [_xy(_one(node, "at")) for node in _all(root, "junction")],
        labels,
        [_xy(_one(node, "at")) for node in _all(root, "no_connect")],
        [
            (
                str(node[1]),
                _xy(_one(node, "at")),
                float(_one(node, "at")[3]) if _one(node, "at") and len(_one(node, "at")) > 3 else 0.0,
            )
            for node in _all(root, "text")
        ],
    )
    connect(sheet)
    return sheet


def sheet_files(path: Path) -> list[Path]:
    """The sheets a schematic holds (its ``sheet`` entries' files), beside it."""
    root = parse(Path(path).read_text(errors="replace"))
    found = []
    for node in _all(root, "sheet"):
        for prop in _all(node, "property"):
            if len(prop) > 2 and str(prop[1]) in ("Sheetfile", "Sheet file"):
                found.append(Path(path).parent / str(prop[2]))
    return [f for f in found if f.is_file()]


# ------------------------------------------------------------------------------------- placement


def place(symbol: Placed, point: Point) -> Point:
    """A library point (y up) on the sheet (y down): the library's y turned down, rotated by the
    symbol's angle (counter-clockwise on the sheet), then mirrored (``x``: about the x axis, ``y``:
    about the y axis), then moved to the symbol's place."""
    x, y = point[0], -point[1]
    a = math.radians(symbol.angle)
    c, s = round(math.cos(a)), round(math.sin(a))
    x, y = x * c + y * s, -x * s + y * c
    if symbol.mirror == "x":
        y = -y
    elif symbol.mirror == "y":
        x = -x
    return (symbol.at[0] + x, symbol.at[1] + y)


def pins_of(sheet: Sheet, symbol: Placed) -> list[tuple[Pin, Point, Point]]:
    """A placed symbol's pins (its unit's and its common ones): each with its connection point and
    the end of its line at the body, on the sheet."""
    lib = sheet.library.get(symbol.lib)
    if lib is None:
        return []
    found = []
    for pin in lib.pins.get(0, []) + lib.pins.get(symbol.unit, []):
        a = math.radians(pin.angle)
        inner = (pin.at[0] + pin.length * math.cos(a), pin.at[1] + pin.length * math.sin(a))
        found.append((pin, place(symbol, pin.at), place(symbol, inner)))
    return found


# ------------------------------------------------------------------------------------- nets


def _key(point: Point) -> tuple[int, int]:
    return (round(point[0] * 100), round(point[1] * 100))


def _on(point: Point, a: Point, b: Point) -> bool:
    """Whether ``point`` lies on the segment a-b (within 0.01 mm)."""
    (px, py), (ax, ay), (bx, by) = point, a, b
    if not (min(ax, bx) - 0.01 <= px <= max(ax, bx) + 0.01 and min(ay, by) - 0.01 <= py <= max(ay, by) + 0.01):
        return False
    return abs((bx - ax) * (py - ay) - (by - ay) * (px - ax)) <= 0.01 * max(math.hypot(bx - ax, by - ay), 1e-9)


def connect(sheet: Sheet) -> None:
    """The sheet's nets, as KiCad joins them: a wire's two ends; a wire with every point that lies
    on it (another wire's end, a junction, a label, a pin's connection point); labels of one name;
    a power symbol's pin by its value. Each net is named by its labels (a global one first), else
    by a power symbol's value, else after its first pin as KiCad names it (Net-(R1-Pad2))."""
    parent: dict[tuple[int, int], tuple[int, int]] = {}

    def find(k: tuple[int, int]) -> tuple[int, int]:
        parent.setdefault(k, k)
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    def union(a: tuple[int, int], b: tuple[int, int]) -> None:
        parent[find(a)] = find(b)

    pins = [(symbol, pin, end) for symbol in sheet.placed for pin, end, _ in pins_of(sheet, symbol)]
    points = (
        [p for wire in sheet.wires for p in wire]
        + sheet.junctions
        + [at for _, at, _, _ in sheet.labels]
        + [end for _, _, end in pins]
    )
    for a, b in sheet.wires:
        union(_key(a), _key(b))
    for p in points:
        find(_key(p))
        for a, b in sheet.wires:
            if _on(p, a, b):
                union(_key(p), _key(a))
    named: dict[str, tuple[int, int]] = {}
    for text, at, _, _ in sheet.labels:
        if text in named:
            union(_key(at), named[text])
        named[text] = _key(at)
    power = {}
    for symbol, pin, end in pins:
        lib = sheet.library.get(symbol.lib)
        if lib is not None and lib.power:
            if symbol.value in power:
                union(_key(end), power[symbol.value])
            power[symbol.value] = _key(end)
    names: dict[tuple[int, int], list[tuple[int, str]]] = {}
    for text, at, _, kind in sheet.labels:
        names.setdefault(find(_key(at)), []).append((0 if kind == "global_label" else 1, text))
    for value, at in power.items():
        names.setdefault(find(at), []).append((2, value))
    nets: dict[tuple[int, int], str] = {}
    for root, given in names.items():
        nets[root] = min(given)[1]
    for symbol, pin, end in sorted(pins, key=lambda p: (p[0].reference, p[1].number)):
        root = find(_key(end))
        if root not in nets:
            nets[root] = f"Net-({symbol.reference}-Pad{pin.number})"
    sheet.net_of = {k: nets.get(find(k), "") for k in list(parent)}
    sheet.nets = {}
    for symbol, pin, end in pins:
        lib = sheet.library.get(symbol.lib)
        if lib is not None and not lib.power:
            sheet.nets.setdefault(nets[find(_key(end))], []).append((symbol.reference, pin.number))


def net(sheet: Sheet, point: Point) -> str:
    return sheet.net_of.get(_key(point), "")


# ------------------------------------------------------------------------------------- drawing


def _n(value: float) -> str:
    return f"{value:.3f}".rstrip("0").rstrip(".")


def _classed(name: str) -> str:
    return f" n-{pick.name(name)}" if name else ""


def _text(text: str, at: Point, angle: float, size: float, anchor: str, cls: str) -> str:
    """A text at ``at``: horizontal, or turned to read upward where its angle is 90 or 270."""
    upright = round(angle) % 180 == 90
    turn = f' transform="rotate(-90 {_n(at[0])} {_n(at[1])})"' if upright else ""
    return f'<text class="{cls}" x="{_n(at[0])}" y="{_n(at[1])}" font-size="{_n(size)}" text-anchor="{anchor}" dominant-baseline="middle"{turn}>{escape(text)}</text>'


def _shape(node: list, symbol: Placed) -> str:
    """A library shape on the sheet: rectangle, polyline, circle, arc or text."""
    fill = _one(node, "fill")
    kind = str(_one(fill, "type")[1]) if fill and _one(fill, "type") else "none"
    cls = {"background": "body", "outline": "solid"}.get(kind, "line")
    if node[0] == "rectangle":
        (x0, y0), (x1, y1) = place(symbol, _xy(_one(node, "start"))), place(symbol, _xy(_one(node, "end")))
        return f'<rect class="{cls}" x="{_n(min(x0, x1))}" y="{_n(min(y0, y1))}" width="{_n(abs(x1 - x0))}" height="{_n(abs(y1 - y0))}"/>'
    if node[0] == "polyline":
        pts = [place(symbol, _xy(p)) for p in _all(_one(node, "pts") or ["pts"], "xy")]
        return f'<polyline class="{cls}" points="{" ".join(f"{_n(x)},{_n(y)}" for x, y in pts)}"/>' if pts else ""
    if node[0] == "circle":
        (cx, cy), radius = place(symbol, _xy(_one(node, "center"))), float(_one(node, "radius")[1])
        return f'<circle class="{cls}" cx="{_n(cx)}" cy="{_n(cy)}" r="{_n(radius)}"/>'
    if node[0] == "arc":
        a, m, b = (place(symbol, _xy(_one(node, k))) for k in ("start", "mid", "end"))
        return f'<path class="line" d="M{_n(a[0])} {_n(a[1])}Q{_n(2 * m[0] - (a[0] + b[0]) / 2)} {_n(2 * m[1] - (a[1] + b[1]) / 2)} {_n(b[0])} {_n(b[1])}"/>'
    if node[0] == "text" and not _hidden(node):
        at = _one(node, "at")
        return _text(
            str(node[1]),
            place(symbol, _xy(at)),
            (float(at[3]) if at and len(at) > 3 else 0.0) + symbol.angle,
            1.27,
            "middle",
            "t",
        )
    return ""


def _bounds(sheet: Sheet) -> tuple[float, float, float, float]:
    """What the sheet draws: its wires, symbols' pins and places, labels and texts (mm)."""
    pts = (
        [p for wire in sheet.wires for p in wire]
        + [at for _, at, _, _ in sheet.labels]
        + [at for _, at, _ in sheet.texts]
    )
    for symbol in sheet.placed:
        pts.append(symbol.at)
        pts += [p for _, end, inner in pins_of(sheet, symbol) for p in (end, inner)]
        lib = sheet.library.get(symbol.lib)
        for unit in (0, symbol.unit):
            for node in lib.shapes.get(unit, []) if lib else []:
                for key in ("start", "end", "center", "mid"):
                    if _one(node, key):
                        pts.append(place(symbol, _xy(_one(node, key))))
                pts += [place(symbol, _xy(p)) for p in _all(_one(node, "pts") or ["pts"], "xy")]
        pts += [at for _, at, _, _ in symbol.fields]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys)) if pts else (0.0, 0.0, 1.0, 1.0)


def css() -> str:
    """The drawing's own rules: wires and junctions green, symbols' outlines and pins red over a
    pale body, texts in the page's ink, a net under the pointer blue and heavier."""
    return ".sch { background: Canvas; }.sch .w { stroke: var(--s3); stroke-width: .18; fill: none; stroke-linecap: round; }.sch .j { fill: var(--s3); }.sch .line, .sch .solid, .sch .body { stroke: var(--s2); stroke-width: .2; }.sch .line { fill: none; } .sch .solid { fill: var(--s2); }.sch .body { fill: color-mix(in srgb, var(--s4) 14%, Canvas); }.sch .p { stroke: var(--s2); stroke-width: .18; }.sch .nc { stroke: var(--s1); stroke-width: .2; }.sch text { fill: var(--ink); font-family: serif; }.sch text.v, .sch text.pn { fill: var(--quiet); } .sch text.l { fill: var(--ink); font-weight: 600; }.sch .hit { stroke: transparent; stroke-width: 1.2; fill: none; pointer-events: stroke; }"


def links(names: list[str]) -> str:
    """The rules that light a net: under the pointer here, its wires, junctions, pins and labels
    blue and heavier; and in the layout of the same report row, its labelled pads (``net-<name>``,
    shown even where their box hides the pin labels); a pad under the pointer lights its net here."""
    rules = []
    for name in names:
        key = pick.name(name)
        # lit by a net under the pointer here, or by one of its pads on the layout of the same row
        on = f".sch:has(.n-{key}:hover), .row:has(.layout .net-{key}:hover) .sch"
        rules.append(f":is({on}) :is(.w, .p).n-{key} {{ stroke: var(--s1); stroke-width: .45; }}")
        rules.append(f":is({on}) .j.n-{key} {{ fill: var(--s1); }}")
        rules.append(f":is({on}) text.n-{key} {{ fill: var(--s1); }}")
        rules.append(f".row:has(.sch .n-{key}:hover) .layout .pin.net-{key} {{ display: inline !important; }}")
        rules.append(f".row:has(.sch .n-{key}:hover) .layout .pin.net-{key} circle.dot {{ r: 7px; fill: var(--s1); }}")
    return "\n".join(rules)


def svg(sheet: Sheet, *, standalone: bool = False) -> str:
    """The sheet as SVG, cropped to what it draws (1.5 mm round it), at its own size PX_PER_MM px a
    millimetre (a page scales it to its width): symbols, wires, junctions, labels, no-connect
    marks and texts, each wire, junction, pin and label classed by its net; its rules inside it
    (``css``, ``links``). ``standalone``: a file of its own (the page's colours named in it)."""
    x0, y0, x1, y1 = _bounds(sheet)
    pad = 1.5
    x0, y0, x1, y1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad
    out = []
    for symbol in sheet.placed:
        lib = sheet.library.get(symbol.lib)
        if lib is None:
            continue
        body = [_shape(node, symbol) for unit in (0, symbol.unit) for node in lib.shapes.get(unit, [])]
        for pin, end, inner in pins_of(sheet, symbol):
            if pin.hidden:
                continue
            name = net(sheet, end)
            body.append(
                f'<line class="p{_classed(name)}" x1="{_n(end[0])}" y1="{_n(end[1])}" x2="{_n(inner[0])}" y2="{_n(inner[1])}"/>'
            )
            body.append(
                f'<line class="hit{_classed(name)}" x1="{_n(end[0])}" y1="{_n(end[1])}" x2="{_n(inner[0])}" y2="{_n(inner[1])}"><title>{escape(f"{symbol.reference}.{pin.number} {pin.name} · {name}")}</title></line>'
            )
            horizontal = abs(end[1] - inner[1]) < 1e-6
            if lib.numbers and pin.number:
                mid = ((end[0] + inner[0]) / 2, (end[1] + inner[1]) / 2 - (0.5 if horizontal else 0))
                body.append(
                    _text(
                        pin.number,
                        mid if horizontal else (mid[0] - 0.5, mid[1]),
                        0 if horizontal else 90,
                        0.9,
                        "middle",
                        f"pn{_classed(name)}",
                    )
                )
            if lib.names and pin.name and pin.name != "~":
                dx, dy = inner[0] - end[0], inner[1] - end[1]
                length = math.hypot(dx, dy) or 1.0
                beyond = (inner[0] + dx / length * lib.name_offset * 2, inner[1] + dy / length * lib.name_offset * 2)
                anchor = "start" if (dx > 0 if horizontal else dy < 0) else "end"
                body.append(_text(pin.name, beyond, 0 if horizontal else 90, 1.0, anchor, "pn"))
        for text, at, angle, justify in symbol.fields:
            anchor = "start" if "left" in justify else "end" if "right" in justify else "middle"
            body.append(
                _text(
                    text,
                    at,
                    angle + (90 if round(symbol.angle) % 180 == 90 else 0),
                    1.27,
                    anchor,
                    "v" if text == symbol.value else "r",
                )
            )
        out.append(f'<g class="sym"><title>{escape(f"{symbol.reference} {symbol.value}")}</title>{"".join(body)}</g>')
    for a, b in sheet.wires:
        name = net(sheet, a)
        out.append(f'<line class="w{_classed(name)}" x1="{_n(a[0])}" y1="{_n(a[1])}" x2="{_n(b[0])}" y2="{_n(b[1])}"/>')
        out.append(
            f'<line class="hit{_classed(name)}" x1="{_n(a[0])}" y1="{_n(a[1])}" x2="{_n(b[0])}" y2="{_n(b[1])}"><title>{escape(name)}</title></line>'
        )
    for at in sheet.junctions:
        out.append(f'<circle class="j{_classed(net(sheet, at))}" cx="{_n(at[0])}" cy="{_n(at[1])}" r=".45"/>')
    for at in sheet.no_connects:
        x, y = at
        out.append(
            f'<path class="nc" d="M{_n(x - 0.6)} {_n(y - 0.6)}L{_n(x + 0.6)} {_n(y + 0.6)}M{_n(x - 0.6)} {_n(y + 0.6)}L{_n(x + 0.6)} {_n(y - 0.6)}"/>'
        )
    for text, at, angle, kind in sheet.labels:
        turn = round(angle) % 360
        anchor = "end" if turn in (180, 270) else "start"
        offset = {0: (0.4, -0.6), 180: (-0.4, -0.6), 90: (-0.6, -0.4), 270: (-0.6, 0.4)}.get(turn, (0.4, -0.6))
        out.append(
            _text(
                text, (at[0] + offset[0], at[1] + offset[1]), angle, 1.27, anchor, f"l{_classed(net(sheet, at))}"
            ).replace("<text ", f'<text data-kind="{kind}" ', 1)
        )
    for text, at, angle in sheet.texts:
        out.append(_text(text, at, angle, 1.27, "start", "t"))
    names = sorted({name for name in sheet.net_of.values() if name})
    width, height = x1 - x0, y1 - y0
    colours = ""
    if standalone:
        from . import palette

        colours = palette.css()
    return f'<svg class="sch" xmlns="http://www.w3.org/2000/svg" viewBox="{_n(x0)} {_n(y0)} {_n(width)} {_n(height)}" width="{_n(width * PX_PER_MM)}" height="{_n(height * PX_PER_MM)}" role="img" aria-label="schematic"><style>{colours}{css()}\n{links(names)}</style>{"".join(out)}</svg>'
