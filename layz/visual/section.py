"""A layout's cross-section as a 3-D scene, rendered by Blender: a section through a piece of a real
layout, each of its roles (a well, an implant, a gate, a contact, a metal, a via) extruded to its
height in the section's look and cut where the section ends, with what a layout does not draw (the
silicon, the oxide and the passivation, the etch stops between the dielectric's levels) as boxes
over its footprint; or a layout's layers whole, at nominal heights (``nominal_stack``: a die on
its board). A scene is data alone: its parts, a camera and a look, as a dict that ``render``
writes as JSON for ``section_blender.py``, which builds it inside Blender (its docstring lists the
parts) and renders it to a PNG, and to GLB for a web page. Blender is its own back end, apart from
the SVG drawings of a layout (``layout.py``).

The caller brings what belongs to a kit or a site: a piece's GDS and the layer of each role in it,
the folder a section's role pieces are written to, and Blender (its executable, and the paths its
Python needs for KLayout and the BlenderGDS add-on); the thesis's scenes are an example
(docs/thesis/drawings/render_stackup.py). Nothing of any foundry's process is written here: the
silicon's depths come with each section, the metal stack's height is a round size after
published cross-sections (``BEOL``), the metals spread evenly over it.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from . import palette


def _tone(key: str) -> str:
    """A layer's colour as a layout drawing gives it (``palette.layer``: the light page's fill), so a
    3-D stack's layers are the colours of every other drawing of them (owner, 2026-12-04)."""
    return palette.layer(key).fill(palette.Scheme.LIGHT)


# the layers the palette colours take its colours; the others (a p-well, a capacitor's plate, a pad)
# and the materials theirs
FIXED = {
    "OD": {"color": _tone("OD"), "roughness": 0.6},
    "PO": {"color": _tone("PO"), "roughness": 0.55},
    "CO": {"color": _tone("CO"), "metallic": 0.5, "roughness": 0.4},
    "NW": {"color": _tone("NW"), "roughness": 0.7, "alpha": 0.55},
    "PW": {"color": "#D08770", "roughness": 0.7, "alpha": 0.35},
    "DNW": {"color": _tone("DNW"), "roughness": 0.7, "alpha": 0.45},
    "NP": {"color": _tone("NP"), "roughness": 0.7, "alpha": 0.6},
    "PP": {"color": _tone("PP"), "roughness": 0.7, "alpha": 0.6},
    "MIM": {"color": "#EBCB8B", "metallic": 0.6, "roughness": 0.35},
    "DPW": {"color": "#D08770", "roughness": 0.7, "alpha": 0.45},
    "NLAYER": {"color": "#88C0D0", "roughness": 0.7, "alpha": 0.5},
    "PAD": {"color": "#D8DEE9", "metallic": 0.85, "roughness": 0.3},
}
SILICON = {"color": "#9AA3B5", "roughness": 0.55}
SURFACE = {"color": "#C9D1DE", "roughness": 0.5, "alpha": 0.28}  # the silicon holding the wells
SENSOR = {"color": "#C3CEDC", "roughness": 0.5}
EPI = {"color": "#A9B6C9", "roughness": 0.55}
SOLDER = {"color": "#C5C9CF", "metallic": 0.9, "roughness": 0.25}
COPPER = {"color": "#D08770", "metallic": 0.9, "roughness": 0.3}
ALUMINIUM = {"color": "#D8DEE9", "metallic": 0.9, "roughness": 0.3}


def metal(n: int) -> dict[str, Any]:
    return {"color": _tone(f"M{n}"), "metallic": 0.55, "roughness": 0.35}


def via(n: int) -> dict[str, Any]:
    """Via ``n`` (from metal ``n`` up), in its own metal's colour."""
    return {"color": _tone(f"V{n}"), "metallic": 0.55, "roughness": 0.35}


def nominal_stack(roles: dict[str, list[int]], scale: float) -> list[dict[str, Any]]:
    """The piece's layers at the web viewer's nominal heights (µm, times ``scale``): metal n from
    0.3 + 0.28 (n - 1) up 0.14, its via up to the next, the front end under them, wells below the
    surface; a pad (PAD) a little above the top metal."""

    def metal_z(n: int) -> tuple[float, float]:
        bottom = 0.3 + (n - 1) * 0.28
        return bottom, 0.14

    top = max((int(role[1:]) for role in roles if role[0] == "M" and role[1:].isdigit()), default=0)
    layers = []
    for role, number in roles.items():
        if role == "BUMP":  # an opening, where a bump goes: placed, not drawn
            continue
        if role[0] == "M" and role[1:].isdigit():
            z, height = metal_z(int(role[1:]))
            style = metal(int(role[1:]))
        elif role[0] == "V" and role[1:].isdigit():
            n = int(role[1:])
            below, above = metal_z(n), metal_z(n + 1)
            z, height = below[0] + below[1], above[0] - below[0] - below[1]
            style = via(n)
        elif role == "PAD":
            z, height = metal_z(top)[0] + 0.14, 0.3
            style = FIXED[role]
        else:
            z, height = {
                "OD": (0.0, 0.06),
                "PO": (0.06, 0.08),
                "CO": (0.06, 0.24),
                "MIM": (metal_z(max(top - 1, 1))[0] + 0.16, 0.04),
                "NW": (-0.5, 0.5),
                "PW": (-0.45, 0.45),
                "DNW": (-0.9, 0.35),
                "NP": (-0.08, 0.08),
                "PP": (-0.08, 0.08),
                "DPW": (-1.0, 0.6),
                "NLAYER": (-1.9, 0.6),
            }[role]
            style = FIXED[role]
        layers.append({"name": role, "gds": number, "z": z * scale, "height": height * scale, "material": style})
    return layers


def shapes(gds: str, layer: list[int], cell: str | None = None) -> list[tuple[float, float, float, float]]:
    """A layer's merged shapes in a piece, as boxes (µm): where its bumps or pixels are."""

    import klayout.db as kdb

    layout = kdb.Layout()
    layout.read(gds)
    top = layout.cell(cell) if cell else layout.top_cells()[0]
    region = kdb.Region(top.begin_shapes_rec(layout.find_layer(*layer))).merged()
    return [(b.left, b.bottom, b.right, b.top) for b in (p.bbox().to_dtype(layout.dbu) for p in region.each())]


def centre(box: tuple[float, float, float, float]) -> tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


# ----------------------------------------------------------------------- the cross-sections' look
# as pixel cross-sections are usually drawn: n-type red and p-type blue (the deeper wells darker,
# the low-dose silicon light), the transistors' gates green, the metals grey (their vias and
# contacts lighter) in a cream dielectric under a pale green passivation, as a foundry draws its
# stack. Each role's last number is how far (µm)
# it stands proud of the cut and of the visible side, so overlapping wells and implants show in
# order (implants over wells over deep wells) instead of flickering in one plane.
METAL_LOOK = {"color": "#7D838C", "roughness": 0.6}
VIA_LOOK = {"color": "#AEB3BA", "roughness": 0.6}
LOOK = {
    "NPLUS": ({"color": "#C8414F", "roughness": 0.6}, 0.09),
    "PPLUS": ({"color": "#3D6CC0", "roughness": 0.6}, 0.09),
    "NW": ({"color": "#E27D86", "roughness": 0.6}, 0.06),
    "PW": ({"color": "#7FA6E6", "roughness": 0.6}, 0.06),
    "DPW": ({"color": "#2A4BA6", "roughness": 0.6}, 0.045),
    "DNW": ({"color": "#A3283A", "roughness": 0.6}, 0.03),
    "NLAYER": ({"color": "#F2C7CB", "roughness": 0.6}, 0.02),
    "PO": ({"color": "#8CBF6A", "roughness": 0.5}, 0.1),
    "CO": (VIA_LOOK, 0.11),
    "MIM": (METAL_LOOK, 0.08),
    "PAD": ({"color": "#969CA4", "roughness": 0.6}, 0.07),
}
LOW_P = {"color": "#D5E3F3", "roughness": 0.6}  # low-dose p: an epitaxial layer, a high-resistivity substrate
P_SUBSTRATE = {"color": "#B3C8E3", "roughness": 0.6}  # the substrate under an epitaxial layer
OXIDE = {"color": "#F4EDD3", "roughness": 0.8}
PASSIVATION = {"color": "#CFEBCF", "roughness": 0.8}
UBM = {"color": "#5E636B", "roughness": 0.6}  # the metal under a bump, lining its opening
ETCH_STOP = {"color": "#DCD1A8", "roughness": 0.8}  # the thin layers between the dielectric's levels
DRAWN = {"matte": True, "outline": 1.2}  # a section's look: flat colours, every structure edged
BEOL = 14.0  # µm from the silicon to the top metal's top, whatever the metal count (some 10 µm, drawn taller)
PASSIVATION_THICKNESS = 8.0
BUMP = 30.0  # µm across


def section_stack(
    roles: list[str], depths: dict[str, tuple[float, float]], top_ratio: float = 1.8
) -> list[dict[str, Any]]:
    """The roles' heights (µm): the silicon's from ``depths`` (top, bottom; below the surface at
    0), the gates and contacts on it, the metals evenly up to BEOL (the top metal thicker, each via
    above its metal), a pad (PAD) on the top metal; each with its look and its priority. The top
    metal is ``top_ratio`` times as thick as the others."""

    metals = [int(role[1:]) for role in roles if role[0] == "M" and role[1:].isdigit()]
    top = max(metals, default=1)
    pitch = (BEOL - 1.0) / (top - 1 + 0.45 * top_ratio)

    def metal_z(n: int) -> float:
        return 1.0 + (n - 1) * pitch

    layers = []
    for role in roles:
        if role[0] == "M" and role[1:].isdigit():
            n = int(role[1:])
            z, height, look = metal_z(n), 0.45 * (top_ratio if n == top else 1.0) * pitch, (METAL_LOOK, 0.06)
        elif role[0] == "V" and role[1:].isdigit():
            n = int(role[1:])
            z, height, look = metal_z(n) + 0.45 * pitch, 0.55 * pitch, (VIA_LOOK, 0.07)
        elif role in depths:
            upper, lower = depths[role]
            z, height, look = lower, upper - lower, LOOK[role]
        else:
            z, height = {
                "PO": (0.0, 0.25),
                "CO": (0.0, 1.0),
                "MIM": (metal_z(max(top - 1, 1)) + 0.55 * pitch, 0.12 * pitch),
                "PAD": (BEOL, 1.5),
            }[role]
            look = LOOK[role]
        layers.append({"name": role, "z": z, "height": height, "material": look[0], "priority": look[1]})
    return layers


def role_piece(
    name: str,
    gds: str,
    numbers: dict[str, list[int]],
    sources: tuple[str, ...],
    derived: dict[str, str],
    box: list[float],
    keep: tuple[str, ...],
    folder: Path,
) -> tuple[str, dict[str, list[int]]]:
    """A section's area of a piece (``gds``, its roles' layers ``numbers``) with only the roles it
    draws, each on a layer of its own (1000 + its index, nothing of the foundry's numbering),
    written into ``folder`` as ``<name>_<key>.gds``, the key a hash of what it holds: the source
    roles as the piece has them, the derived ones (``derived``: "A & B", "A - B", "A | B" of
    source roles) such as a diffusion's n+ part or the deep p-well under the electronics."""

    import klayout.db as kdb

    layout = kdb.Layout()
    layout.read(gds)
    top = layout.top_cells()[0]
    clip = kdb.Region(kdb.DBox(*box).to_itype(layout.dbu))

    def region(role: str) -> kdb.Region:
        index = layout.find_layer(*numbers[role]) if role in numbers else None
        return (kdb.Region(top.begin_shapes_rec(index)) & clip).merged() if index is not None else kdb.Region()

    regions = {role: region(role) for role in sources}
    for role, expression in derived.items():
        left, operator, right = expression.split()
        a, b = regions[left], regions[right]
        regions[role] = {"&": a & b, "-": a - b, "|": a | b}[operator]
    key = hashlib.sha1(json.dumps([name, sources, derived, box, keep]).encode()).hexdigest()[:10]
    out = folder / f"{name}_{key}.gds"
    out.parent.mkdir(parents=True, exist_ok=True)
    target = kdb.Layout()
    target.dbu = layout.dbu
    cell = target.create_cell("section")
    layers = {}
    for index, role in enumerate(keep):
        layers[role] = [1000 + index, 0]
        cell.shapes(target.layer(1000 + index, 0)).insert(regions.get(role, kdb.Region()))
    target.write(str(out))
    return str(out), layers


def section_part(
    name: str,
    gds: str,
    layers: dict[str, list[int]],
    stack: list[dict[str, Any]],
    crop: list[float],
    origin: list[float],
    grow: tuple[str, ...],
    **place,
) -> dict[str, Any]:
    """A layout part of a role piece: each layer cropped to the section, standing proud of the
    cut and the visible side (``grow``: of x0, y0, x1, y1) by its priority."""

    sides = {"x0": (0, -1), "y0": (1, -1), "x1": (2, 1), "y1": (3, 1)}
    parts = []
    for layer in stack:
        if layer["name"] not in layers:
            continue
        box = list(crop)
        for side in grow:
            index, sign = sides[side]
            box[index] += sign * layer["priority"]
        parts.append({**{k: v for k, v in layer.items() if k != "priority"}, "gds": layers[layer["name"]], "crop": box})
    return {"kind": "layout", "name": name, "gds": gds, "crop": crop, "origin": origin, "layers": parts, **place}


def slabs(
    x: tuple[float, float],
    y: tuple[float, float],
    spans: list[tuple[float, float, dict[str, Any]]],
    name: str = "silicon",
) -> list[dict[str, Any]]:
    """Boxes over the section's footprint: silicon under the surface, oxide and passivation
    over it (``spans``: bottom, top, look)."""

    return [
        {"kind": "box", "name": f"{name}{n}", "min": [x[0], y[0], z0], "max": [x[1], y[1], z1], "material": look}
        for n, (z0, z1, look) in enumerate(spans)
    ]


def busiest_cut(
    gds: str,
    layers: dict[str, list[int]],
    roles: tuple[str, ...],
    axis: str,
    candidates: list[float],
    span: tuple[float, float],
) -> float:
    """Of the candidate lines (x = c for axis "x", y = c for "y") over ``span``, the one crossing
    the most of the given roles (their lengths along it summed): a section's most telling cut."""

    import klayout.db as kdb

    layout = kdb.Layout()
    layout.read(gds)
    top = layout.top_cells()[0]
    regions = [
        kdb.Region(top.begin_shapes_rec(layout.find_layer(*layers[role]))).merged() for role in roles if role in layers
    ]

    def score(c: float) -> float:
        line = (
            kdb.DBox(c - 0.01, span[0], c + 0.01, span[1])
            if axis == "x"
            else kdb.DBox(span[0], c - 0.01, span[1], c + 0.01)
        )
        probe = kdb.Region(line.to_itype(layout.dbu))
        return sum((region & probe).area() for region in regions)

    return max(candidates, key=score)


def etch_stops(
    stack: list[dict[str, Any]],
    x: tuple[float, float],
    y: tuple[float, float],
    z: float = 0.0,
    flip: bool = False,
    proud: tuple[str, ...] = ("y1", "x1"),
) -> list[dict[str, Any]]:
    """Thin layers across the oxide at each metal level's foot (as a dielectric is built level by
    level), standing a little proud of the oxide's faces but behind the metals' (``proud``)."""

    lo, hi = [x[0], y[0]], [x[1], y[1]]
    for side in proud:
        index = {"x": 0, "y": 1}[side[0]]
        if side[1] == "1":
            hi[index] += 0.02
        else:
            lo[index] -= 0.02
    parts = []
    for layer in stack:
        if layer["name"][0] == "M" and layer["name"][1:].isdigit():
            foot = layer["z"] - 0.08
            z0, z1 = (z - foot - 0.16, z - foot) if flip else (z + foot, z + foot + 0.16)
            box = {"min": [lo[0], lo[1], z0], "max": [hi[0], hi[1], z1]}
            parts.append({"kind": "box", "name": f"etch_stop_{layer['name']}", **box, "material": ETCH_STOP})
    return parts


SECTION_CAMERA = {"elevation": 12, "fov": 16}  # nearly square on to the cut: a drawn section with a little depth


def render(
    scene: dict[str, Any],
    out: Path,
    blender: str,
    sys_path: list[str],
    size: tuple[int, int] = (1600, 1200),
    samples: int = 96,
    threads: int | None = None,
) -> Path:
    """A scene rendered by Blender (``blender``, headless, running section_blender.py on the scene
    written as JSON) to ``out``, a PNG, and to GLB beside it unless the scene says ``"glb": None``;
    ``sys_path`` the paths Blender's Python needs (KLayout and the BlenderGDS add-on), ``threads``
    by default as many as the processors, at most 32. Blender's progress lines are printed; if it
    fails, its last output too, and a RuntimeError is raised."""

    spec = dict(scene)
    glb = spec.pop("glb", True)
    spec.update(
        {
            "sys_path": sys_path,
            "out": str(out),
            "glb": str(out.with_suffix(".glb")) if glb else None,
            "size": list(size),
            "samples": samples,
            "threads": threads or min(32, os.cpu_count() or 8),
        }
    )
    script = Path(__file__).resolve().with_name("section_blender.py")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "scene.json"
        path.write_text(json.dumps(spec))
        result = subprocess.run(
            [blender, "-b", "--factory-startup", "--python", str(script), "--", str(path)],
            capture_output=True,
            text=True,
            check=False,
        )
    lines = [
        line
        for line in result.stdout.splitlines()
        if line.startswith(("scene built", "rendered", "exported", "Traceback", "  File", "Error")) or "Error" in line
    ]
    print("\n".join(lines))
    if result.returncode or not out.exists():
        print(result.stdout[-3000:], result.stderr[-2000:])
        raise RuntimeError(f"{out.name}: Blender failed")
    return out
