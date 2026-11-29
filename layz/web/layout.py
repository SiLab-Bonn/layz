"""A design's inputs for its report (layz.web.report): a GDS's copper on its stack's layers
(KLayout), a KiCad board or schematic as SVG (kicad-cli), a netlist as its nets."""

from __future__ import annotations

import re
from pathlib import Path

MM = 1e-3  # GDS µm -> mm


def gds(path: Path, stack: str | Path) -> dict:
    """The GDS's copper (merged, per layer of the stack), via cuts, labels, outline and the stack."""
    import klayout.db as kdb

    from layz import stack as stackfile

    process = stackfile.load(stack)
    ly = kdb.Layout()
    ly.read(str(path))
    top = ly.top_cell()
    dbu = ly.dbu

    def region(spec: str):
        li = ly.find_layer(*(int(x) for x in spec.split("/")))
        return kdb.Region(top.begin_shapes_rec(li)).merged() if li is not None else kdb.Region()

    def rings(poly) -> tuple[list, list]:
        hull = [[p.x * dbu * MM, p.y * dbu * MM] for p in poly.each_point_hull()]
        holes = [[[p.x * dbu * MM, p.y * dbu * MM] for p in poly.each_point_hole(k)] for k in range(poly.holes())]
        return hull, holes

    polys, cuts, labels = [], [], []
    for layer in process.copper:
        if not layer.gds:
            continue
        for poly in region(layer.gds).each():
            hull, holes = rings(poly)
            polys.append({"net": "", "layer": layer.name, "pts": hull, "holes": holes})
        for spec in [layer.gds, *layer.labels]:
            li = ly.find_layer(*(int(x) for x in spec.split("/")))
            if li is None:
                continue
            it = top.begin_shapes_rec(li)
            while not it.at_end():
                sh = it.shape()
                if sh.is_text():
                    p = it.trans() * sh.text_pos
                    labels.append({"text": sh.text_string, "x": p.x * dbu * MM, "y": p.y * dbu * MM, "layer": layer.name})
                it.next()
    for via in process.vias:
        for poly in region(via.gds).each():
            hull, _ = rings(poly)
            cuts.append({"layers": [via.top, via.bottom], "pts": hull})
    outline = []
    if process.outline:
        for poly in region(process.outline).each():
            hull, _ = rings(poly)
            outline += [[a[0], a[1], b[0], b[1]] for a, b in zip(hull, hull[1:] + hull[:1])]
    box = top.dbbox()
    stackup = [{"name": l.name, "type": l.type, "thickness_mm": l.thickness_um * MM, "er": l.er if l.type != "copper" else None, "material": l.material or ""} for l in process.layers]
    copper = [l.name for l in process.copper]
    count = lambda name: sum(1 for p in polys if p["layer"] == name)
    return {"name": Path(path).name, "kind": "gds", "bbox": [box.left * MM, box.bottom * MM, box.right * MM, box.top * MM], "outline": outline, "stackup": stackup, "copper": copper, "polys": polys, "segs": [], "vias": [], "pins": [], "cuts": cuts, "labels": labels, "stats": {"thickness_mm": sum(l["thickness_mm"] for l in stackup), "size_mm": [box.width() * MM, box.height() * MM], "copper_layers": len(copper), "shapes per layer": {n: count(n) for n in copper}, "via cuts": len(cuts), "labels": len(labels)}}


THEMES = Path(__file__).parent / "kicad"  # KiCad colour themes (colors/*.json) for the drawings
DARK = "wDark_2"  # a schematic's theme on a dark page; on a light one KiCad's own colours


def board_copper(pcb: Path) -> list[str]:
    """A KiCad board's copper layers, top to bottom (F.Cu, In1.Cu, ..., B.Cu): its stackup's, else
    those its layer table lists."""
    from layz import stack as stackfile

    try:
        names = [l.name for l in stackfile.from_kicad_pcb(pcb).copper]
    except Exception:  # noqa: BLE001 (a board without a stackup: its layer table)
        names = []
    names = names or re.findall(r'\(\d+ "((?:F|B|In\d+)\.Cu)"', Path(pcb).read_text(errors="replace"))
    return [n for n in names if n == "F.Cu"] + sorted((n for n in names if n.startswith("In")), key=lambda n: int(n[2:-3])) + [n for n in names if n == "B.Cu"]


def board_theme(copper: list[str], dark: bool) -> dict:
    """A KiCad colour theme for a board's drawing in the report's palette (layz.visual.palette,
    GNOME's Adwaita): each copper layer in the colour the report's own layout drawings give it
    (the bottom layer M1's, ..., the top one Mn's), for a light or a dark page; the outline in the
    page's ink, the silkscreen quiet. Every other colour is KiCad's own."""
    from layz.visual import palette
    from layz.visual.palette import Scheme

    scheme = Scheme.DARK if dark else Scheme.LIGHT
    rgb = lambda colour: "rgb({}, {}, {})".format(*(int(colour[i : i + 2], 16) for i in (1, 3, 5)))
    colours = {name.split(".")[0].lower(): rgb(palette.layer(f"M{len(copper) - i}").fill(scheme)) for i, name in enumerate(copper)}
    name = f"layz_adwaita_{'dark' if dark else 'light'}"
    return {"board": {"copper": colours, "edge_cuts": rgb(palette.ink(scheme)), "f_silks": rgb(palette.quiet(scheme))}, "meta": {"name": name, "version": 5}}


def kicad_svg(path: Path, out: Path, dark: bool) -> list[Path]:
    """A KiCad schematic (every sheet) or board as SVG in ``out`` (kicad-cli), without drawing
    sheet or background, for a light or a dark page. A schematic: KiCad's own colours, a dark
    theme (wDark_2) for a dark page. A board: its copper from the bottom up, then its outline and
    front silkscreen, in the report's palette (board_theme). The themes go into layz's own KiCad
    config folder, so the user's KiCad settings are left alone."""
    import json
    import os

    from layz import kicad, log

    cli = kicad.cli()
    if not cli:
        raise FileNotFoundError("kicad-cli not found (install/kicad.sh)")
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.svg"):
        old.unlink()
    path = Path(path)
    made = {}
    if path.suffix == ".kicad_sch":
        cmd = [cli, "sch", "export", "svg", "--exclude-drawing-sheet", "--no-background-color", *(["-t", DARK] if dark else []), "-o", str(out), str(path)]
    else:
        copper = board_copper(path)
        theme = board_theme(copper, dark)
        made[f"{theme['meta']['name']}.json"] = json.dumps(theme, indent=1).encode()
        cmd = [cli, "pcb", "export", "svg", "--mode-single", "--fit-page-to-board", "--exclude-drawing-sheet", "-t", theme["meta"]["name"], "-l", ",".join([*reversed(copper), "Edge.Cuts", "F.Silkscreen"]), "-o", str(out / "board.svg"), str(path)]
    config = out.parent / "kicad-config"  # KICAD_CONFIG_HOME: <it>/<version>/colors/<theme>.json
    for version in ("10.0", "9.0"):
        (config / version / "colors").mkdir(parents=True, exist_ok=True)
        for name, text in {**{f.name: f.read_bytes() for f in (THEMES / "colors").glob("*.json")}, **made}.items():
            (config / version / "colors" / name).write_bytes(text)
    if log.run("kicad-cli", cmd, env={**os.environ, "KICAD_CONFIG_HOME": str(config)}):
        raise FileNotFoundError(f"kicad-cli could not draw {path}")
    return sorted(out.glob("*.svg"))


def drawings(src: Path, folder: Path) -> dict[str, list[Path]]:
    """KiCad's drawings of a schematic or board, {"light": its pages, "dark": the same}, in
    ``folder``-<file>-<theme>/: made once, again when the file is newer. Without kicad-cli, those
    made before (none: no drawings)."""
    out = {}
    for theme in ("light", "dark"):
        where = folder.with_name(f"{folder.name}-{src.stem}-{theme}")  # per source: another file, another drawing
        pages = sorted(where.glob("*.svg"))
        if not pages or pages[0].stat().st_mtime < src.stat().st_mtime:
            try:
                kicad_svg(src, where, dark=theme == "dark")
            except FileNotFoundError as e:  # no kicad-cli here, or it could not draw the file
                if not pages:
                    from layz import log

                    log.warn("layz", f"no drawing of {src.name}: {e}")
            pages = sorted(where.glob("*.svg"))  # without kicad-cli: what an earlier report drew
        out[theme] = pages
    return out


def netlist(path: Path) -> list[dict]:
    """A KiCad netlist's nets and their pins."""
    text = Path(path).read_text(errors="replace")
    nets = []
    for block in re.split(r"\(net\s+\(code", text)[1:]:
        m = re.search(r'\(name\s+"((?:\\.|[^"\\])*)"\)', block)
        if m:
            nets.append({"net": m[1], "pins": [f"{r}.{p}" for r, p in re.findall(r'\(node\s+\(ref\s+"([^"]*)"\)\s+\(pin\s+"([^"]*)"\)', block)]})
    return nets
