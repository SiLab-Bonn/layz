"""Plots of HyperLynx run folders (layz.hyperlynx.run): each a figure spec (layz.visual), written
through layz.figures as <stem>.json, .svg and .pdf. Each folder's job.json says what it holds;
nothing here knows a design's net names.

    dc       pin voltages and via currents (supply | return); per layer the loss, the current
             density and the voltage drop from the VRM, each inside the outline of the layer's
             copper (with a return run: both sides)
    si       waveforms at each differential pin pair, the eye (eye mode), crosstalk (with
             aggressors: their waveforms over the victim's noise); several SI folders overlay
    sparam   |S| of each port pair; a 4-port P/N pair also as mixed-mode SDD21, SDD11, SCD21
    tdr      impedance, reflection and voltage over time and distance, from the S-parameters

The values are in base SI units (s, V, A, Hz, m), the unit ending each label: the renderers pick
the prefix. A map's densities are per mm² (A/mm², W/mm²): no prefix fits a compound unit.
"""

from __future__ import annotations

import csv
import json
import warnings
from pathlib import Path

import numpy as np

from layz import figures
from layz.visual import Figure, Heatmap, Note, Plot, Points, SecondAxis, Shape, axes
from layz.visual.palette import Ramp

MM, IN = 1e3, 25.4


def _rows(path: Path) -> list[dict]:
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def wave(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """A HyperLynx/EZwave waveform CSV: (time s, value)."""
    t, v = [], []
    for line in Path(path).read_text().splitlines():
        p = line.split(",")
        if len(p) == 2:
            try:
                t.append(float(p[0]))
                v.append(float(p[1]))
            except ValueError:
                pass
    return np.array(t), np.array(v)


def load_thermal(path: Path):
    """HyperLynx's thermal export: per-layer grids of watts per cell (inches) -> (grids, cell mm²,
    extent mm)."""
    lines = Path(path).read_text().splitlines()
    hdr = {k.strip(): v.strip() for k, v in (l.split("=", 1) for l in lines[:12] if "=" in l)}
    nx, ny = int(hdr["N_x"]), int(hdr["N_y"])
    x0, y0, dx, dy = (float(hdr[k]) for k in ("X_offset", "Y_offset", "Dx", "Dy"))
    names = [l.split(",")[1].strip().strip('"') for l in lines if l.startswith("Layer:")]
    grids, cur = {}, None
    for l in lines:
        if l.startswith("Layer = "):
            cur = names[int(l.split("=")[1])]
            grids[cur] = np.full((ny, nx), np.nan)
        elif l.startswith("Row ") and cur is not None:
            k, vals = l[4:].split(":", 1)
            a = np.array([float(t) if t else np.nan for t in vals.split(",")[1 : nx + 1]])
            grids[cur][int(k), : len(a)] = a
    return grids, dx * dy * IN * IN, [x0 * IN, (x0 + nx * dx) * IN, y0 * IN, (y0 + ny * dy) * IN]


def current_density(run: Path) -> dict[str, tuple[np.ndarray, float, list[float]]]:
    """Per layer of a DC run: (current density in A/m² per grid cell, the layer's resistivity in
    ohm·m, extent in mm), from HyperLynx's loss export.

    That export holds, per cell, the loss density at the cell's sample point times the cell's
    copper volume: P = J²·ρ·t·A (its total runs some 20 % above I·ΔV at 180 µm cells, as cells at
    copper edges count whole). So J = √(P / (ρ·t·A)), which reproduces the maximum current density
    HyperLynx reports itself; ρ·J is the voltage drop per length along the copper (V/m = mV/mm).
    t comes from the export's layer table, ρ from the board's STACKUP."""
    import re

    hyp = next((run / "board").glob("*.hyp"))
    rho = {m.group(2): float(m.group(1)) for m in re.finditer(r'\(SIGNAL [^)]*?C=([-\d.eE+]+) L="([^"]+)"', hyp.read_text())}
    out: dict[str, tuple[np.ndarray, float, list[float]]] = {}
    for f in sorted(run.glob("Thermal_*.txt")):  # Thermal_<net>.txt: "/3V_1" makes Thermal__3V_1
        lines = f.read_text().splitlines()
        thick = {l.split(",")[1].strip().strip('"'): float(l.split(",")[3]) * IN / MM for l in lines if l.startswith("Layer:")}
        grids, cell, ext = load_thermal(f)
        for lay, P in grids.items():
            J = np.sqrt(np.where(P > 0, P, np.nan) / (rho[lay] * thick[lay] * cell / MM**2))
            out[lay] = (np.fmax(out[lay][0], J) if lay in out else J, rho[lay], ext)
    return out


# ------------------------------------------------------------------------------------------ DC


def _sides(run: Path):
    """(supply nets, reference nets, {net: VRM voltage}) of a DC run."""
    vrms = json.loads((run / "vrms.json").read_text())
    nets = set(json.loads((run / "summary.json").read_text())["nets"])
    sup = {v["power_net"]: v["voltage"] for v in vrms if v["power_net"] in nets}
    ref = {v["ref_net"]: 0.0 for v in vrms if v["power_net"] in nets and v["ref_net"]}
    return sup, ref


def _loss(ports, volts: dict) -> float:
    return abs(sum(float(p["current_A"]) * (volts[p["net"]] - float(p["voltage_V"])) for p in ports if p["net"] in volts))


def _shown(panels: list[Plot], name: str, title: str) -> Plot | Figure:
    """Panels as one figure, one above another over one x axis (panels drawn to one scale, a
    board's maps: over one y range as well); a single panel as a plot of its own."""
    if len(panels) == 1:
        panel = panels[0]
        panel.name, panel.title = name, f"{title}: {panel.title}" if title and panel.title else title or panel.title
        return panel
    return Figure(name=name, title=title, panels=panels, share_x=True, share_y=all(panel.equal for panel in panels))


def _solved(run: Path) -> set[str]:
    """The nets a DC run solved (a supply run: the supply nets; a return run: the returns)."""
    return set(json.loads((run / "summary.json").read_text())["nets"])


def _digits(a, digits: int = 4) -> np.ndarray:
    """An array to ``digits`` significant digits (a map's cells in a spec: what a colour shows)."""
    a = np.asarray(a, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        mag = 10.0 ** (digits - 1 - np.floor(np.log10(np.abs(a))))
        return np.where(np.isfinite(a) & (a != 0), np.round(a * mag) / mag, a)


def _thinned(x, y, value, cells: int = 1000) -> list[int]:
    """Of points drawn as dots on a map, one per cell of a grid ``cells`` across its longer side
    (the one with the highest value: dots closer than that cover each other), lowest value first,
    so the highest are drawn last, on top."""
    x, y, value = np.asarray(x, float), np.asarray(y, float), np.asarray(value, float)
    if not len(x):
        return []
    step = max(np.ptp(x), np.ptp(y), 1e-12) / cells
    cell = np.round((x - x.min()) / step).astype(np.int64) * (cells + 2) + np.round((y - y.min()) / step).astype(np.int64)
    order = np.argsort(value, kind="stable")
    kept = {int(c): int(k) for c, k in zip(cell[order], order)}  # the last of each cell: its highest
    return sorted(kept.values(), key=lambda k: value[k])


def plot_dc(run: Path, out: Path, ret: Path | None = None, *, drop_scale_mV: tuple[float, float] | None = None, density_scale_A_mm2: tuple[float, float] | None = None) -> list[Path]:
    """A DC run's figures (``ret``: its return run, layz.hyperlynx.run.dc_return):
    dc_pin_voltage and dc_via_current (each pin, each via, where it is on the board), and per layer
    dc_loss_map, dc_current_density and dc_voltage_drop (the drop from the VRM,
    layz.hyperlynx.drop). ``drop_scale_mV`` and ``density_scale_A_mm2``: the colour scale of the
    drop and current-density maps as (origin, span), as HyperLynx's PowerScope sets it (values past
    it take its end colours); None: from the lowest to the highest value."""
    ports, vias = _rows(run / "ports.csv"), [c for c in _rows(run / "vias.csv") if c["x1"]]
    sup, ref = _sides(run)
    paths: list[Path] = []

    panels = []
    for side, name in ((sup, "Supply"), (ref, "Return")):
        pins = [p for p in ports if p["net"] in side and p["x"]]
        if not pins:
            continue
        v = [float(p["voltage_V"]) for p in pins]
        points = Points(x=[float(p["x"]) for p in pins], y=[float(p["y"]) for p in pins], values=v, value_label="Pin voltage (V)")
        panels.append(_board_plot(name.lower(), f"{name} pins, {', '.join(sorted(side))}: {min(v):.4g} to {max(v):.4g} V, loss {_loss(ports, side):.3g} W", points))
    if panels:
        paths += figures.write(_shown(panels, "dc_pin_voltage", ""), out / "dc_pin_voltage")

    cur = np.array([abs(float(c["current_A"])) for c in vias])
    if len(cur) and cur.max() > 0:
        floor = max(1e-6, cur[cur > 0].min())  # a via without current: the scale's low end
        outline = _outline(run, set(sup) | set(ref))  # both sides' copper: one picture of the board for each
        for side, name in ((sup, "supply"), (ref, "return")):
            sel = [k for k, c in enumerate(vias) if c["net"] in side]
            if not sel:  # a side may have no vias (a board's return run of a supply without any)
                continue
            x, y = np.array([float(vias[k]["x1"]) for k in sel]), np.array([float(vias[k]["y1"]) for k in sel])
            keep = _thinned(x, y, cur[sel])
            points = Points(x=x[keep].tolist(), y=y[keep].tolist(), values=np.maximum(cur[sel][keep], floor).tolist(), value_label="Via current (A)", log=True, ramp=Ramp.BLUE_RED)
            spec = _board_plot(f"dc_via_current__{name}", f"Via current, {name}: {len(sel)} vias, max {cur[sel].max():.3g} A", points)
            spec.shapes = outline
            paths += figures.write(spec, out / f"dc_via_current__{name}")  # a page's selector switches the sides

    runs = [("Supply", run, sup)] + ([("Return", ret, ref)] if ret is not None else [])
    losses = [(side, r, load_thermal(f), _loss(ports, volts)) for side, r, volts in runs for f in sorted(r.glob("Thermal_*.txt"))]
    if losses:
        paths += _plot_loss(losses, out)
        paths += _plot_current([(side, r, current_density(r)) for side, r, _ in runs], out, density_scale_A_mm2)
        try:
            paths += _plot_drop([(side, r) for side, r, _ in runs], out, drop_scale_mV)
        except Exception as e:  # noqa: BLE001 (the drop map is layz's own estimate: the run's other figures stand without it)
            print(f"warning: no voltage-drop map: {e}")
    return paths


def _to_scale(spec: Plot) -> Plot:
    """A plot of a board from above, x and y in metres, at one scale for both (unless its axes take
    different prefixes: x in mm beside y in µm), drawn as a picture of the board (``Plot.board``:
    no frame or ticks, a scale bar)."""
    spec.equal = axes.x_axis(spec).factor == axes.y_axis(spec).factor
    spec.board = True
    return spec


def _outline(run: Path, nets: set[str]) -> list[Shape]:
    """The copper of ``nets`` on every layer of a run's board, seen from above, as quiet outlines
    (``Shape.outline``) in metres: what a board's points are plotted on."""
    import shapely

    from layz.report import board as boardfile

    board = boardfile.read(next((run / "board").glob("*.hyp")))
    found = [g for g in boardfile.net_copper(board, nets).values() if not g.is_empty]
    if not found:
        return []
    union = shapely.union_all(found)
    bounds = union.bounds
    tol = max(bounds[2] - bounds[0], bounds[3] - bounds[1]) / 2000
    return [Shape(x=[p[0] for p in ring], y=[p[1] for p in ring], outline=True) for ring in _rings(union, tol)]


def _board_plot(name: str, title: str, points: Points) -> Plot:
    """Points on a board from above, where they are: x and y in metres, to one scale."""
    return _to_scale(Plot(name=name, title=title, x_label="x (m)", y_label="y (m)", x=[], series={}, points=[points]))


def _pooled(grid: np.ndarray, ext: list[float], most: int = 1000) -> tuple[np.ndarray, list[float]]:
    """A grid no finer than ``most`` cells either way, each cell the highest of those it covers,
    and its extent (the grid is filled up to whole cells, which hold nothing)."""
    ny, nx = grid.shape
    ky, kx = -(-ny // most), -(-nx // most)
    if ky == 1 and kx == 1:
        return grid, ext
    padded = np.pad(grid, ((0, -ny % ky), (0, -nx % kx)), constant_values=np.nan)
    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # a block without copper: NaN
        joined = np.nanmax(padded.reshape(padded.shape[0] // ky, ky, padded.shape[1] // kx, kx), axis=(1, 3))
    dx, dy = (ext[1] - ext[0]) / nx, (ext[3] - ext[2]) / ny
    return joined, [ext[0], ext[0] + padded.shape[1] * dx, ext[2], ext[2] + padded.shape[0] * dy]


def _rings(copper, tol: float) -> list[list[tuple[float, float]]]:
    """A layer's copper (shapely, mm) as a map's outline: each shape's ring and its holes' rings,
    in metres, corners finer than ``tol`` (mm) smoothed away."""
    shapes = copper.simplify(tol)
    shapes = shapes if shapes.is_valid else shapes.buffer(0)
    rings = []
    for shape in getattr(shapes, "geoms", [shapes]):
        if shape.geom_type == "Polygon" and not shape.is_empty:
            rings += [[(round(x / MM, 7), round(y / MM, 7)) for x, y in ring.coords[:-1]] for ring in (shape.exterior, *shape.interiors)]
    return [ring for ring in rings if len(ring) >= 3]


def _on_copper(grid: np.ndarray, ext: list[float], copper) -> tuple[np.ndarray, np.ndarray] | None:
    """A layer's map made ready to be shown inside its copper's outline: every cell the copper
    touches or within two cells of one holds a value (one that had none: its nearest neighbour's,
    so the outline alone decides the map's form, and no cell without a value frays it from
    inside), every other cell none. With it, the cells clear of the copper by four cells or more
    (where a value is never seen). None where the copper found does not cover what the map holds
    (under nine tenths of its cells with a value): the layer is then shown as its cells."""
    import shapely
    from scipy import ndimage

    ny, nx = grid.shape
    dx, dy = (ext[1] - ext[0]) / nx, (ext[3] - ext[2]) / ny
    x, y = ext[0] + (np.arange(nx) + 0.5) * dx, ext[2] + (np.arange(ny) + 0.5) * dy
    # a cell touches the copper where its centre lies within half its diagonal of it (a pad smaller than a cell too)
    on = shapely.contains_xy(copper.buffer(0.5 * float(np.hypot(dx, dy)), 2), *np.meshgrid(x, y))
    near = ndimage.binary_dilation(on, iterations=2)
    valid = np.isfinite(grid)
    if not valid.any() or (valid & near).sum() < 0.9 * valid.sum():
        return None
    nearest = ndimage.distance_transform_edt(~valid, return_distances=False, return_indices=True)
    return np.where(near, grid[tuple(nearest)], np.nan), ~ndimage.binary_dilation(on, iterations=4)


def _net_maps(
    name: str,
    title: str,
    label: str,
    sides: list[tuple[str, Path, set[str], dict[str, np.ndarray], list[float], dict[str, tuple[float, float]]]],
    *,
    log: bool = False,
    ramp: Ramp = Ramp.BLUE_RED,
    scales: bool = True,
    scale: tuple[float, float] | None = None,
) -> Plot:
    """A board's maps as one chart from above at its own form (x and y in metres, one scale): a map
    to each net and copper layer of each side (the supply run, the return run), on one colour scale
    in ``ramp`` (``scales``: a page's switch between linear and log colours), the layers drawn from
    the lowest up. Each map is its net's cells alone (a cell goes to the net whose copper lies
    nearest), shown inside the outline of that net's copper on that layer and smooth
    (``Heatmap.outline``: the copper is the run's own board's, layz.report.board), cut to those
    cells, and keyed by its net and layer (``Heatmap.keys``: a page's boxes show or hide it).
    ``sides``: (its title, its run, its nets, {layer: grid, row 0 at the bottom}, extent [x0, x1,
    y0, y1] in mm, {layer: a place to ring (x mm, y mm)}). A grid finer than 1000 cells is drawn
    1000 across. ``scale``: the colours' (origin, span) in the maps' unit; None: their range."""
    import shapely

    from layz.report import board as boardfile

    maps, shapes = [], []
    turn = np.linspace(0, 2 * np.pi, 25)[:-1]
    for side, run, nets, grids, ext, ringed in sides:
        board = boardfile.read(next((run / "board").glob("*.hyp")))
        copper = {net: boardfile.net_copper(board, {net}) for net in sorted(nets)}
        tol = max(ext[1] - ext[0], ext[3] - ext[2]) / 2000
        for lay in [layer for layer in reversed(board["copper"]) if layer in grids]:  # the lowest first
            grid, own = _pooled(grids[lay], ext)
            on = [(net, shapes_of[lay]) for net, shapes_of in copper.items() if lay in shapes_of]
            valid = np.isfinite(grid)
            if not on or not valid.any():
                continue
            ny, nx = grid.shape
            dx, dy = (own[1] - own[0]) / nx, (own[3] - own[2]) / ny
            xc, yc = np.meshgrid(own[0] + (np.arange(nx) + 0.5) * dx, own[2] + (np.arange(ny) + 0.5) * dy)
            points = shapely.points(xc[valid], yc[valid])
            owner = np.full(grid.shape, -1)
            owner[valid] = np.argmin(np.stack([shapely.distance(metal, points) for _, metal in on]), axis=0)
            for k, (net, metal) in enumerate(on):
                mine = np.where(owner == k, grid, np.nan)
                if not np.isfinite(mine).any():
                    continue
                ready = _on_copper(mine, own, metal)
                z = ready[0] if ready is not None else mine
                rows, columns = np.nonzero(np.isfinite(z))
                r0, r1, c0, c1 = rows.min(), rows.max() + 1, columns.min(), columns.max() + 1
                maps.append(
                    Heatmap(
                        x=((own[0] + np.arange(c0, c1 + 1) * dx) / MM).tolist(),
                        y=((own[2] + np.arange(r0, r1 + 1) * dy) / MM).tolist(),
                        z=_digits(z[r0:r1, c0:c1]).tolist(),
                        label=label,
                        log=log,
                        outline=_rings(metal, tol) if ready is not None else [],
                        keys=[f"net {net}", f"layer {lay}"],
                        ramp=ramp,
                        range=(scale[0], scale[0] + scale[1]) if scale is not None else None,
                    )
                )
        r = 0.012 * (ext[1] - ext[0]) / MM
        shapes += [Shape(x=(px / MM + r * np.cos(turn)).tolist(), y=(py / MM + r * np.sin(turn)).tolist()) for px, py in ringed.values()]
    sides_said = " and ".join(side.split(":")[0].lower() for side, *_ in sides)
    return _to_scale(Plot(name=name, title=f"{title}, {sides_said}", x_label="x (m)", y_label="y (m)", x=[], series={}, maps=maps, shapes=shapes, scales=scales))


def _plot_current(maps, out: Path, scale: tuple[float, float] | None = None) -> list[Path]:
    """Current density per layer (dc_current_density), each layer's highest ringed: the layers
    carrying at least a thousandth of the highest."""
    top = max((np.nanmax(J) for _, _, dens in maps for J, _, _ in dens.values() if np.isfinite(J).any()), default=0.0)
    sides = []
    for side, run, dens in maps:
        layers = [n for n, (J, _, _) in dens.items() if np.isfinite(J).any() and np.nanmax(J) > 1e-3 * top]
        if not layers:
            continue
        ext = dens[layers[0]][2]
        ringed = {}
        for lay in layers:
            J = dens[lay][0]
            k = np.unravel_index(np.nanargmax(J), J.shape)
            ringed[lay] = (ext[0] + (k[1] + 0.5) * (ext[1] - ext[0]) / J.shape[1], ext[2] + (k[0] + 0.5) * (ext[3] - ext[2]) / J.shape[0])
        sides.append((side, run, _solved(run), {lay: dens[lay][0] / MM**2 for lay in layers}, ext, ringed))
    return figures.write(_net_maps("dc_current_density", "Current density", "Current density (A/mm²)", sides, scale=scale), out / "dc_current_density") if sides else []


def _plot_loss(maps, out: Path) -> list[Path]:
    """Joule loss density per layer (dc_loss_map), over four decades below the highest: the layers
    holding at least a thousandth of their run's loss."""
    top = max(np.nanmax(a / cell) for _, _, (g, cell, _), _ in maps for a in g.values() if np.isfinite(a).any())
    sides = []
    for side, run, (g, cell, ext), exact in maps:
        total = sum(np.nansum(a) for a in g.values())
        layers = [n for n, a in g.items() if np.nansum(a) > 1e-3 * total]
        if not layers:
            continue
        with np.errstate(invalid="ignore"):
            grids = {lay: np.where(g[lay] > 0, np.maximum(g[lay] / cell, top * 1e-4), np.nan) for lay in layers}
        sides.append((f"{side}: map total {total:.3g} W, I·ΔV {exact:.3g} W", run, _solved(run), grids, ext, {}))
    return figures.write(_net_maps("dc_loss_map", "Joule loss density", "Loss density (W/mm²)", sides, log=True, ramp=Ramp.DENSITY, scales=False), out / "dc_loss_map") if sides else []


def _plot_drop(runs: list[tuple[str, Path]], out: Path, scale_mV: tuple[float, float] | None = None) -> list[Path]:
    """The voltage drop from the VRM at every place of the copper (dc_voltage_drop;
    layz.hyperlynx.drop: a supply run's drop from its VRM's voltage, a return run's rise from its
    reference), per layer carrying current. Each run's sink pins check it against HyperLynx's
    own pin voltages: said in the log."""
    from layz import log
    from layz.hyperlynx import drop

    sides = []
    for side, r in runs:
        m = drop.drop_map(r)
        c = m["check"]
        if c["pins"]:
            errs = np.array([abs(me - hl) for hl, me, _ in m["pins"]]) * 1e3
            log.info("layz", f"voltage-drop map ({side.lower()}): {c['pins']} sinks, against HyperLynx's: median {np.median(errs):.1f} mV off, at most {errs.max():.0f} mV, of up to {c['max_drop_mV']:.0f} mV")
        grids = {lay: g["drop"] for lay, g in m["layers"].items() if np.isfinite(g["drop"]).any()}
        if grids:
            sides.append((f"{side}: {', '.join(m['nets'])}", r, set(m["nets"]), grids, m["extent"], {}))
    return figures.write(_net_maps("dc_voltage_drop", "Voltage drop from the source", "Voltage drop (V)", sides, scale=(scale_mV[0] / 1e3, scale_mV[1] / 1e3) if scale_mV is not None else None), out / "dc_voltage_drop") if sides else []


# ------------------------------------------------------------------------------------------ SI


def _diff_waves(run: Path) -> list[dict]:
    """A run's differential waveforms: the pairs layz made (pair_waves), else HyperLynx's own
    (named V(A,B)), else every waveform."""
    si = json.loads((run / "si.json").read_text())
    if si.get("pairs"):
        return si["pairs"]
    waves = si.get("waves", [])
    diff = [w for w in waves if "," in w["name"]]
    return diff or waves


def pair_waves(run: Path, pairs: dict[str, tuple[str | list[str], str | list[str]]]) -> list[dict]:
    """Differential waveforms of a run made from its single-ended ones, {name: (P wave, N wave)}
    (HyperLynx's names): P - N, written into the run; from then on they are its differential
    waveforms (_diff_waves). For pins HyperLynx pairs wrongly or not at all, e.g. a multi-drop
    net's receivers behind coupling capacitors. P and N may each be a list of names, the first
    the run has taken: the pin's probe V(V1-121), else its model's input node V(V1_121-Vin_x)."""
    si = json.loads((run / "si.json").read_text())
    files = {w["name"]: w["file"] for w in si.get("waves", [])}
    made = []
    for name, ends in pairs.items():
        found = [next((c for c in ([e] if isinstance(e, str) else e) if c in files), None) for e in ends]
        if None in found:
            missing = ends[found.index(None)]
            raise SystemExit(f"{run}: no waveform {missing} to pair (has {', '.join(sorted(files))})")
        p, n = found
        tp, vp = wave(run / files[p])
        tn, vn = wave(run / files[n])
        f = "pair_" + "".join(c if c.isalnum() or c in "-_" else "_" for c in name) + ".csv"
        (run / f).write_text("".join(f"{t:.6e},{v:.6e}\n" for t, v in zip(tp, vp - np.interp(tp, tn, vn))))
        made.append({"name": name, "file": f})
    si["pairs"] = made
    (run / "si.json").write_text(json.dumps(si, indent=1))
    return made


def unit_interval(t, v) -> tuple[float, float]:
    """(UI, a nominal crossing time) from the shortest run between crossings of a PRBS waveform."""
    zc = t[1:][np.diff(np.sign(v - 0.5 * (v.min() + v.max()))) != 0]
    gaps = np.diff(zc)
    return float(np.median(gaps[gaps < 1.25 * np.percentile(gaps, 5)])), float(zc[0])


def _edge_times(t, v, lo: float, hi: float, rising: bool, max_s: float) -> np.ndarray:
    """Times from ``lo`` to ``hi`` (rising) or ``hi`` to ``lo`` (falling) of each edge, by linear
    interpolation; edges that don't make it within ``max_s`` are left out."""
    a, b = (lo, hi) if rising else (hi, lo)
    sgn = 1 if rising else -1

    def cross(level):  # times v passes ``level`` in the edge's direction
        i = np.nonzero((sgn * (v[:-1] - level) < 0) & (sgn * (v[1:] - level) >= 0))[0]
        return t[i] + (level - v[i]) / (v[i + 1] - v[i]) * (t[i + 1] - t[i])

    ta, tb = cross(a), cross(b)
    if not len(ta) or not len(tb):
        return np.array([])
    # each edge: the first end-level crossing after a start-level crossing, from the last start
    # before it (a reflection that dips and comes back is no new edge)
    k = np.searchsorted(tb, ta)
    ok = k < len(tb)
    nxt = np.append(ta[1:], np.inf)
    ok &= nxt > np.where(ok, tb[np.minimum(k, len(tb) - 1)], np.inf)
    d = tb[k[ok]] - ta[ok]
    return d[(d > 0) & (d < max_s)]


def _hexagon(x, up, lo, mid, gap, top, bot) -> list[tuple[float, float]]:
    """The eye opening as the largest hexagon no trace enters. ``up``/``lo`` are the lowest high
    and highest low sample per phase ``x`` (UI from the centre). For a top level T, the flat top
    edge spans the phases around the centre whose traces stay above T (the bottom likewise); the
    corners at the mid level start at the crossings (-gap/2, +gap/2) and move in until the sides
    clear the traces. Of a few top and bottom levels, the largest hexagon wins."""
    h = gap / 2
    c = int(np.argmin(np.abs(x)))

    def flat(env, level, sign):  # phases around the centre whose traces stay beyond ``level``
        ok = sign * (env - level) >= 0
        if not ok[c]:
            return None
        l = r = c
        while l > 0 and ok[l - 1] and x[l - 1] > -h:
            l -= 1
        while r < len(x) - 1 and ok[r + 1] and x[r + 1] < h:
            r += 1
        return x[l], x[r]

    def corner(xe, need, room, side):
        """The mid-level corner of the side from the flat edge's end ``xe``: the side passes x at
        need (x - xv) / (xe - xv) from mid, which must stay within ``room``."""
        sel = (x < xe) & (x > -h) if side < 0 else (x > xe) & (x < h)
        q = np.clip(room[sel] / need, 0, None)
        xs = x[sel]
        bad = q < 1
        if side < 0:
            lim = (xs[bad] - q[bad] * xe) / (1 - q[bad])
            return max([-h, *lim])
        lim = (xs[bad] - q[bad] * xe) / (1 - q[bad])
        return min([h, *lim])

    best, area = [], 0.0
    for f in (1.0, 0.95, 0.9, 0.8, 0.7, 0.6, 0.5):
        T = mid + f * (top - mid)
        ft = flat(up, T, 1)
        if ft is None:
            continue
        for g in (1.0, 0.95, 0.9, 0.8, 0.7, 0.6, 0.5):
            B = mid + g * (bot - mid)
            fb = flat(lo, B, -1)
            if fb is None:
                continue
            ru, rl = up - mid, mid - lo
            xl = max(corner(ft[0], T - mid, ru, -1), corner(fb[0], mid - B, rl, -1))
            xr = min(corner(ft[1], T - mid, ru, 1), corner(fb[1], mid - B, rl, 1))
            pts = [(xl, mid), (ft[0], T), (ft[1], T), (xr, mid), (fb[1], B), (fb[0], B)]
            px, py = np.array(pts).T
            a = 0.5 * abs(np.dot(px, np.roll(py, 1)) - np.dot(py, np.roll(px, 1)))
            if a > area:
                best, area = [tuple(map(float, p)) for p in pts], a
    return best


def eye(t, v, ui, *, skip_ui: float, centre_window: float, edge_levels: tuple[float, float], bins: int = 200) -> dict:
    """The eye of a waveform, skipping its first ``skip_ui`` UI, measured on its joined-up trace:
    width   the widest gap between the mid-level crossings folded into one UI;
    centre  that gap's middle, as a phase (0..1 UI from the first sample);
    height  the opening within ±``centre_window`` UI of the centre;
    hexagon the opening as (phase from the centre in UI, V) points, clear of every trace;
    rise, fall  median edge times between ``edge_levels`` (shares of the swing, (0.2, 0.8) for
            20-80 %), between the levels at the centre.
    ``bins`` is the phase resolution of the measurement (200 per UI).
    Independent of where the waveform starts, so jittered and ideal runs are measured alike."""
    t, v = np.asarray(t, float), np.asarray(v, float)
    t0 = t[0]
    keep = t > t0 + skip_ui * ui
    t, v = t[keep], v[keep]
    nan = {"height": np.nan, "width": np.nan, "centre": np.nan, "hexagon": [], "rise": np.nan, "fall": np.nan}
    if len(t) < 4:
        return nan
    mid = 0.5 * (v.max() + v.min())
    ph = ((t - t0) % ui) / ui
    zc = np.sort(ph[1:][np.diff(np.sign(v - mid)) != 0])
    if not len(zc):
        return nan
    gaps = np.diff(np.append(zc, zc[0] + 1))
    k = int(np.argmax(gaps))
    centre, gap = (zc[k] + 0.5 * gaps[k]) % 1, gaps[k]

    td, vd = densify(t, v, dv=np.ptp(v) / 400, dt=ui / bins)
    x = ((td - t0) / ui - centre + 0.5) % 1 - 0.5  # phase from the centre, -0.5..0.5
    idx = np.clip(((x + 0.5) * bins).astype(int), 0, bins - 1)
    up, lo = np.full(bins, np.inf), np.full(bins, -np.inf)
    hi_m, lo_m = vd > mid, vd < mid
    np.minimum.at(up, idx[hi_m], vd[hi_m])
    np.maximum.at(lo, idx[lo_m], vd[lo_m])
    up, lo = np.where(np.isinf(up), mid, up), np.where(np.isinf(lo), mid, lo)
    c = bins // 2
    w = max(1, int(centre_window * bins))
    top, bot = up[c - w : c + w + 1].min(), lo[c - w : c + w + 1].max()
    hexagon = _hexagon((np.arange(bins) + 0.5) / bins - 0.5, up, lo, mid, gap, top, bot)

    cw = np.abs(((t - t0) / ui - centre + 0.5) % 1 - 0.5) < centre_window
    one, zero = np.median(v[cw & (v > mid)]), np.median(v[cw & (v < mid)])
    lo_level, hi_level = zero + edge_levels[0] * (one - zero), zero + edge_levels[1] * (one - zero)
    rise, fall = (_edge_times(t, v, lo_level, hi_level, s, ui) for s in (True, False))
    return {"height": float(top - bot), "width": float(gap * ui), "centre": float(centre), "hexagon": hexagon, "rise": float(np.median(rise)) if len(rise) else np.nan, "fall": float(np.median(fall)) if len(fall) else np.nan}


def densify(t, v, dv: float, dt: float | None = None) -> tuple[np.ndarray, np.ndarray]:
    """The waveform with linear steps of at most ``dv`` (V) and ``dt`` (s) between samples.

    HyperLynx samples on a fixed step (10 ps) and moves jittered edges by whole steps, so a fast
    edge is a few samples at the same voltages every time: histogrammed raw, an eye shows dashes
    at discrete levels. Joined up, as a scope draws them, each edge is a line."""
    t, v = np.asarray(t, float), np.asarray(v, float)
    steps = np.abs(np.diff(v)) / dv
    if dt:
        steps = np.maximum(steps, np.diff(t) / dt)
    n = np.maximum(1, np.ceil(steps).astype(int))
    seg = np.repeat(np.arange(len(n)), n)
    frac = (np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)) / np.repeat(n, n)
    tt = np.append(t[seg] + frac * np.diff(t)[seg], t[-1])
    vv = np.append(v[seg] + frac * np.diff(v)[seg], v[-1])
    return tt, vv


def run_ui(run: Path, t, v) -> float:
    """The unit interval of an eye run: from its bit rate, else from its waveform."""
    bitrate = json.loads((run / "si.json").read_text()).get("bitrate")
    return 1 / bitrate if bitrate else unit_interval(t, v)[0]


def _label(run: Path) -> str:
    """A run in a few words: its name, its line models, crosstalk, and the jitter put on it."""
    si = json.loads((run / "si.json").read_text())
    parts = ["real lines" if si.get("lossy") else "ideal lines"]
    if si.get("crosstalk"):
        parts.append("crosstalk")
    j = si.get("jitter", {})
    jit = []  # the jitter amounts (s); their frequencies, phase and mean are no amounts
    if j.get("Gaussian"):
        jit.append(f"random {j['Gaussian'] * 1e12:.0f} ps rms")
    if j.get("Sine"):
        jit.append(f"sine {j['Sine'] * 1e12:.0f} ps at {j.get('SineFreq', 0) / 1e6:g} MHz")
    if j.get("Uniform"):
        jit.append(f"uniform {j['Uniform'] * 1e12:.0f} ps")
    if j.get("Distortion"):
        jit.append(f"duty-cycle distortion {j['Distortion'] * 1e12:.0f} ps")
    label = f"{run.name}: " + ", ".join(parts)
    return label + ("; jitter " + ", ".join(jit) if jit else "")


def names_at(name: str, at: str | list[str] | None) -> bool:
    """Whether a waveform's name is at ``at``: contains it, or one of a list; None: any."""
    return at is None or any(a in name for a in ([at] if isinstance(at, str) else at))


def _stem(kind: str, name: str | None) -> str:
    """A figure's file name: its kind, and the pair (net) it is of: eye__D1."""
    return f"{kind}__{name}" if name else kind


def _eye_plot(run: Path, w: dict, ui: float, title: str, *, skip_ui: float, centre_window: float, edge_levels: tuple[float, float]) -> Plot:
    """One eye: the waveform's joined-up trace folded into two unit intervals, as a map of how
    often it passes each place (each eye centred at 1 UI, its crossings near 0.5 and 1.5), the
    opening outlined (eye()'s hexagon) with its height and width inside; a waveform that carries
    nothing (an unconnected pin, no driver) says so."""
    t, v = wave(run / w["file"])
    e = eye(t, v, ui, skip_ui=skip_ui, centre_window=centre_window, edge_levels=edge_levels)
    span = max(abs(v).max(), 1e-3) * 1.1
    nx, ny = 480, 300  # about a cell to a pixel of the page: the eye's traces, not boxes
    td, vd = densify(t, v, dv=span / ny, dt=ui / (nx / 2))  # a point in every cell it crosses
    keep = td > td[0] + skip_ui * ui
    x = ((td[keep] - t[0]) / ui - e["centre"] + 1) % 2
    hist, xe, ye = np.histogram2d(x, vd[keep], bins=(nx, ny), range=((0, 2), (-span, span)))
    if not (hist > 0).any() or np.ptp(v) == 0:
        return Plot(name=run.name, title=title, x_label="Time (s)", y_label="Voltage (V)", x=[0.0, 2 * ui], series={}, y_range=(-span, span), notes=[Note(0.1 * ui, 0.0, "no signal")])
    shapes, notes = [], []
    if e["hexagon"]:
        shapes.append(Shape(x=[(1 + p[0]) * ui for p in e["hexagon"]], y=[p[1] for p in e["hexagon"]]))
        # the values inside the opening, from its top's left end at mid height
        notes.append(Note((1 + e["hexagon"][1][0]) * ui, e["hexagon"][0][1], f"{e['height'] * 1e3:.0f} mV, {e['width'] * 1e9:.2f} ns ({e['width'] / ui:.2f} UI)"))
    traces = eye_traces(t, v, ui, e["centre"], skip_ui=skip_ui, hist=hist, span=span)
    import layz.visual as visual

    if traces is not None and "traces" in Plot.__dataclass_fields__ and hasattr(visual, "Traces"):  # vector traces, once layz.visual draws them
        xs, ys, weights = traces
        return Plot(name=run.name, title=title, x_label="Time (s)", y_label="Voltage (V)", x=[], series={}, traces=visual.Traces(x=(xs * ui).tolist(), y=_digits(ys).tolist(), weight=_digits(weights).tolist(), ramp=Ramp.BLUE_RED, label="Path density"), y_range=(-span, span), shapes=shapes, notes=notes)
    return Plot(name=run.name, title=title, x_label="Time (s)", y_label="Voltage (V)", x=[], series={}, heatmap=Heatmap(x=(xe * ui).tolist(), y=ye.tolist(), z=hist.T.astype(int).tolist(), label="Samples", log=True), shapes=shapes, notes=notes)


def eye_traces(t, v, ui: float, centre: float, *, skip_ui: float, hist: np.ndarray, span: float, count: int = 300, points: int = 250, seed: int = 1):
    """``count`` two-UI windows of a waveform picked at random (``seed``: the same each run), each
    resampled onto one axis of ``points`` from 0 to 2 UI, the eye centred at 1 UI as in eye():
    (x in UI, a row of volts per trace, each trace's weight 0..1: the mean of the eye's histogram
    ``hist`` along its path, from the rarest path's 0 to the commonest's 1: a common path red, a
    rare one blue). None where the waveform holds no two whole UI after ``skip_ui``."""
    start = t[0] + (skip_ui + centre - 1) * ui  # windows begin a UI before a centre
    windows = int((t[-1] - start) / ui) - 2
    if windows < 1:
        return None
    rng = np.random.default_rng(seed)
    picks = np.sort(rng.choice(windows, size=min(count, windows), replace=False))
    xs = np.linspace(0.0, 2.0, points)
    ys = np.array([np.interp(start + (k + xs) * ui, t, v) for k in picks])
    nx, ny = hist.shape
    ix = np.clip((xs / 2 * nx).astype(int), 0, nx - 1)
    iy = np.clip(((ys + span) / (2 * span) * ny).astype(int), 0, ny - 1)
    along = np.log1p(hist[ix[None, :], iy]).mean(axis=1)
    spread = along.max() - along.min()
    weights = (along - along.min()) / spread if spread > 0 else np.ones(len(picks))  # rarest 0, commonest 1
    return xs, ys, weights


def plot_si(runs: list[Path], out: Path, *, at: str | list[str] | None, skip_ui: float, centre_window: float, edge_levels: tuple[float, float], settle: float, name: str | None = None) -> list[Path]:
    """The eyes at the receiver (waveforms naming ``at``; None: every one), one per eye run;
    crosstalk runs (those with aggressors) on their own; every run's waveforms, per pair.
    skip_ui, centre_window, edge_levels: as for eye(); settle: share of a crosstalk run's time
    left out as start-up. Written in that order: eye, crosstalk, waveforms."""
    paths: list[Path] = []
    # runs with aggressors (a quiet victim, another stimulus) get their own crosstalk plot
    signal = [r for r in runs if not json.loads((r / "si.json").read_text()).get("aggressors")]
    waves = {r: _diff_waves(r) for r in signal}
    names = [w["name"] for w in waves[signal[0]]] if signal else []
    if not names:
        return paths + [p for r in runs for p in _plot_crosstalk(r, json.loads((r / "si.json").read_text()), out, settle, name)]

    eyes = [r for r in signal if json.loads((r / "si.json").read_text()).get("mode") == "eye"]
    if eyes:
        first = eyes[0]
        here = [n for n in names if names_at(n, at)] or names
        t0, v0 = wave(first / waves[first][0]["file"])
        ui = run_ui(first, t0, v0)
        # each eye run at the receiver: a panel names what tells it from the others (its waveform,
        # its run), the figure's title the rest
        panels = []
        for wave_name in here:
            for r in eyes:
                w = next((w for w in waves[r] if w["name"] == wave_name), None)
                if w is not None:
                    own = ([wave_name] if len(here) > 1 else []) + ([r.name] if len(eyes) > 1 else [])
                    panels.append(_eye_plot(r, w, ui, ", ".join(own), skip_ui=skip_ui, centre_window=centre_window, edge_levels=edge_levels))
        if panels:
            shared = ([f"at {here[0]}"] if len(here) == 1 else []) + [f"{1 / ui / 1e6:.0f} Mb/s"] + ([_label(eyes[0])] if len(eyes) == 1 else [])
            title = f"{'Eye' if len(panels) == 1 else 'Eyes'} {', '.join(shared)}"
            spec = _shown(panels, _stem("eye", name), title) if len(panels) == 1 else Figure(name=_stem("eye", name), title=title, panels=panels, columns=2 if len(panels) > 2 else 1, share_x=True, share_y=True, switched=True)
            paths += figures.write(spec, out / _stem("eye", name))

    for r in runs:
        si = json.loads((r / "si.json").read_text())
        if si.get("aggressors"):
            paths += _plot_crosstalk(r, si, out, settle, name)
    panels = []
    for wave_name in names:
        t, series = None, {}
        for r, ws in waves.items():
            w = next((w for w in ws if w["name"] == wave_name), None)
            if w is None:
                continue
            tr, v = wave(r / w["file"])
            m = tr < min(tr[-1], tr[0] + 150e-9 + (tr[-1] - tr[0]) * 0.1)  # the first 150 ns and a tenth of the run
            if t is None:
                t = tr[m]
            series[_label(r)] = np.interp(t, tr[m], v[m], left=np.nan, right=np.nan).tolist()  # on the first run's times
        if t is not None:
            panels.append(Plot(name=wave_name, title=wave_name, x_label="Time (s)", y_label="Voltage (V)", x=t.tolist(), series=series))
    if panels:
        only = _label(next(iter(waves))) if len(waves) == 1 else ""
        paths += figures.write(Figure(name=_stem("waveforms", name), title=f"Waveforms, {only}" if only else "Waveforms", panels=panels, share_x=True), out / _stem("waveforms", name))
    return paths


def _plot_crosstalk(run: Path, si: dict, out: Path, settle: float, name: str | None = None) -> list[Path]:
    """A crosstalk run: its aggressors' waveforms over the victim's noise (its last differential
    waveform, about its median after the first ``settle`` share of the run)."""
    t, series = None, {}
    for g in si["aggressors"]:
        stem = g["driver"].replace(".", "-")
        w = next((w for w in si["waves"] if w["name"] in (f"V({stem})", g["driver"])), None)
        if w:
            ta, v = wave(run / w["file"])
            if t is None:
                t = ta
            series[f"aggressor {g['driver']}"] = np.interp(t, ta, v, left=np.nan, right=np.nan).tolist()  # on the first one's times
    victim = _diff_waves(run)[-1]
    tv, v = wave(run / victim["file"])
    k = tv > tv[0] + settle * (tv[-1] - tv[0])
    states = f" (drivers {', '.join(f'{p} {s}' for p, s in si['driver_states'].items())})" if si.get("driver_states") else ""
    panels = [Plot(name="aggressors", title="", x_label="Time (s)", y_label="Aggressor (V)", x=t.tolist(), series=series)] if t is not None else []
    panels.append(Plot(name="victim", title=f"{victim['name']}{states}: {np.ptp(v[k]) * 1e3:.0f} mV p-p, {v[k].std() * 1e3:.0f} mV rms", x_label="Time (s)", y_label="Victim noise (V)", x=tv.tolist(), series={victim["name"]: (v - np.median(v[k])).tolist()}))
    stem = _stem("crosstalk" if run.name == "crosstalk" else f"crosstalk_{run.name}", name)
    return figures.write(Figure(name=stem, title="Crosstalk", panels=panels, share_x=True), out / stem)


# ------------------------------------------------------------------------------------- S-parameters


def read_touchstone(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """(f Hz, S[f, n, n]) of an RI/MA/DB Touchstone v1 file."""
    n = int(Path(path).suffix[2:-1])
    nums, unit, fmt = [], 1.0, "MA"
    for line in open(path):
        line = line.split("!")[0].strip()
        if line.startswith("#"):
            tok = line[1:].upper().split()
            unit = {"HZ": 1, "KHZ": 1e3, "MHZ": 1e6, "GHZ": 1e9}.get(tok[0], 1.0)
            fmt = next((t for t in tok if t in ("RI", "MA", "DB")), "MA")
        elif line:
            nums += [float(t) for t in line.split()]
    a = np.array(nums).reshape(-1, 1 + 2 * n * n)
    x, y = a[:, 1::2], a[:, 2::2]
    s = x + 1j * y if fmt == "RI" else (x if fmt == "MA" else 10 ** (x / 20)) * np.exp(1j * np.deg2rad(y))
    s = s.reshape(-1, n, n)
    return a[:, 0] * unit, (np.swapaxes(s, 1, 2) if n == 2 else s)  # 2-port files are column-major


def tdr(run: Path, *, rise_ps: float, er_eff: float) -> dict:
    """Time-domain reflectometry from an S-parameter run: a step of ``rise_ps`` (10-90 %, a
    Gaussian edge) into each port, and for a 4-port (P, N at one end, then the other) into each
    end's pair, differentially. Per trace (label): t (s), the distance (m; t·v/2, v = c/√er_eff),
    the reflection coefficient ρ, the impedance Z = Z0·(1+ρ)/(1-ρ) and the TDR voltage (1+ρ)/2 of
    a 1 V step. Shown up to 1.5 round trips (the line's delay: S21's phase)."""
    info = json.loads((run / "sparam.json").read_text())
    f, S = read_touchstone(run / info["file"])
    pins, n, z0 = info["pins"], S.shape[1], float(info.get("reference_impedance", 50.0))
    df = f.min()
    fu = np.arange(0.0, f.max() + df / 2, df)
    # the edge: a Gaussian (10-90 % rise = 2.563 sigma), no sharper than the data's bandwidth
    # allows, and tapered to nothing over its top fifth (a cut spectrum rings)
    sigma = max(rise_ps * 1e-12 / 2.563, 0.6 / (np.pi * f.max()))
    edge = np.exp(-2 * (np.pi * fu * sigma) ** 2) * np.where(fu > 0.8 * f.max(), 0.5 * (1 + np.cos(np.pi * (fu - 0.8 * f.max()) / (0.2 * f.max()))), 1.0)

    def step(s: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        su = np.interp(fu, f, s.real) + 1j * np.interp(fu, f, s.imag)  # DC: the lowest frequency's
        pad = 8  # zeros above the data's top frequency: time steps of 1/(16 fmax), not 1/(2 fmax)
        h = np.fft.irfft(su * edge, n=2 * (len(fu) - 1) * pad)  # its sum stays the DC value, whatever its length
        m = len(h) // 8  # the response's ringing before t = 0 sits at the period's end: summed first
        return np.arange(len(h) - m) / (len(h) * df), np.cumsum(np.roll(h, m))[m:]

    traces = {}
    if n == 4:  # ports 1,2 at one end, 3,4 at the other, P before N
        M = np.array([[1, -1, 0, 0], [0, 0, 1, -1], [1, 1, 0, 0], [0, 0, 1, 1]]) / np.sqrt(2)
        Smm = M @ S @ M.T
        traces[f"{pins[0]}/{pins[1]} (diff)"] = (Smm[:, 0, 0], 2 * z0)
        traces[f"{pins[2]}/{pins[3]} (diff)"] = (Smm[:, 1, 1], 2 * z0)
        thru = S[:, 2, 0]
    else:
        thru = S[:, 1, 0] if n > 1 else S[:, 0, 0]
    for k in range(n):
        traces[pins[k]] = (S[:, k, k], z0)
    w = 2 * np.pi * f
    low = f <= max(f.min() * 50, 1e8)  # the line's delay from S21's phase at low frequencies
    delay = float(-np.polyfit(w[low], np.unwrap(np.angle(thru[low])), 1)[0]) if low.sum() > 2 and n > 1 else 1e-9
    v = 2.998e8 / np.sqrt(er_eff)
    out = {"delay_s": delay, "v": v, "rise_ps": sigma * 2.563e12, "traces": {}}
    for label, (s, zref) in traces.items():
        t, rho = step(s)
        keep = t <= 3 * max(delay, 1e-10)
        rho = np.clip(rho[keep], -0.999, 0.999)
        out["traces"][label] = {"t": t[keep], "d": t[keep] * v / 2, "rho": rho, "Z": zref * (1 + rho) / (1 - rho), "V": (1 + rho) / 2, "z0": zref}
    return out


def plot_tdr(run: Path, out: Path, *, rise_ps: float, er_eff: float, name: str | None = None) -> list[Path]:
    """TDR (tdr()): impedance, reflection coefficient and voltage over time (bottom) and distance
    (top: half the way a round trip covers), every port and pair; on a page one at a time behind a
    switch (``Figure.switched``)."""
    r = tdr(run, rise_ps=rise_ps, er_eff=er_eff)
    own = next(iter(r["traces"].values()))["t"]  # every trace on the same times
    # a short line's few time steps joined up to 200 points: drawn as curves, like a long line's
    t = own if len(own) > 100 else np.linspace(own[0], own[-1], 201)
    panels = [Plot(name=key, title="", x_label="Time (s)", y_label=label, x=t.tolist(), series={trace: np.interp(t, own, tr[key]).tolist() for trace, tr in r["traces"].items()}) for key, label in (("Z", "Impedance (Ω)"), ("rho", "Reflection coefficient"), ("V", "TDR voltage (V)"))]
    for panel in panels:  # each shown alone on a page: each its distance along the top
        panel.x2 = SecondAxis("Distance (m)", r["v"] / 2)
    stem = _stem("tdr", name)
    return figures.write(Figure(name=stem, title=f"TDR, {r['rise_ps']:.0f} ps step, one-way delay {r['delay_s'] * 1e9:.2f} ns", panels=panels, share_x=True, switched=True), out / stem)


def plot_sparam(run: Path, out: Path, name: str | None = None) -> list[Path]:
    """|S| over frequency: a 4-port P/N pair's mixed-mode insertion and return loss and its mode
    conversion, else every port pair; the largest singular value (above 1: not passive) in the
    title."""
    info = json.loads((run / "sparam.json").read_text())
    f, S = read_touchstone(run / info["file"])
    pins, n = info["pins"], S.shape[1]
    db = lambda x: 20 * np.log10(np.abs(x) + 1e-30)
    if n == 4:  # ports 1,2 at one end, 3,4 at the other, P before N
        M = np.array([[1, -1, 0, 0], [0, 0, 1, -1], [1, 1, 0, 0], [0, 0, 1, 1]]) / np.sqrt(2)
        Smm = M @ S @ M.T
        curves = [("SDD21, insertion", Smm[:, 1, 0]), ("SDD11, return", Smm[:, 0, 0]), ("SCD21, diff to common", Smm[:, 3, 0])]
    else:
        curves = [(f"S{i + 1}{j + 1} ({pins[i]} <- {pins[j]})", S[:, i, j]) for i in range(n) for j in range(i + 1)]
    stem = _stem("sparams", name)
    title = f"S-parameters {', '.join(pins)}, {'lossy' if info.get('lossy') else 'lossless'}, max singular value {np.linalg.svd(S, compute_uv=False).max():.3f}"
    return figures.write(Plot(name=stem, title=title, x_label="Frequency (Hz)", y_label="Magnitude (dB)", x=f.tolist(), series={label: db(s).tolist() for label, s in curves}, x_log=True), out / stem)
