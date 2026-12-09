"""Plots of HyperLynx's results, from the files its GUI writes (layz.hyperlynx.files): each a figure
spec (layz.visual), written through layz.figures as <stem>.vl.json, .svg and .pdf.

    dc        a DC drop batch: per net and layer the voltage drop from the VRM (on a return net its
              rise) and the current density, each inside its copper, supply and return; the vias'
              currents (PowerScope's own maps: DCDrop_<net>.tps)
    eyes      an oscilloscope export's differential waveforms folded into eyes
    steps     an oscilloscope export's step responses
    sparams   |S| of each S-parameter export; a 4-port pair's as mixed-mode SDD21, SDD11, SCD21
    tdr       impedance, reflection and voltage over time and distance, from the S-parameters

The values are in base SI units (s, V, A, Hz, m), the unit ending each label: the renderers pick
the prefix. A map's current densities are per mm² (A/mm²): no prefix fits a compound unit. The
colour scales run over the values shown.
"""

from __future__ import annotations

import warnings
from pathlib import Path

import numpy as np

from layz import figures
from layz.hyperlynx import files
from layz.visual import Figure, Heatmap, Note, Plot, Points, SecondAxis, Shape, Traces, axes
from layz.visual.palette import Ramp

MM = 1e3  # mm per m
CELLS = 1000  # a map's cells across the board's longer side
FINE = 4  # each cell sampled FINE x FINE times (a trace narrower than a cell still shows)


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


def _to_scale(spec: Plot) -> Plot:
    """A plot of a board from above, x and y in metres, at one scale for both (unless its axes take
    different prefixes: x in mm beside y in µm), drawn as a picture of the board (``Plot.board``:
    no frame or ticks, a scale bar)."""
    spec.equal = axes.x_axis(spec).factor == axes.y_axis(spec).factor
    spec.board = True
    return spec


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


def _on_copper(grid: np.ndarray, ext: list[float], copper) -> np.ndarray | None:
    """A layer's map made ready to be shown inside its copper's outline: every cell the copper
    touches or within two cells of one holds a value (one that had none: its nearest neighbour's,
    so the outline alone decides the map's form, and no cell without a value frays it from
    inside), every other cell none. None where the copper does not cover what the map holds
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
    return np.where(near, grid[tuple(nearest)], np.nan)


# ------------------------------------------------------------------------------------------ DC


def _copper(plane: dict):
    """A plane's copper (its maps' triangles, the same in each) as one shapely shape in mm, kept
    in the plane once found."""
    import shapely

    if "copper" not in plane:
        mesh = next((m for m in plane["maps"].values() if len(m["triangles"])), None)
        if mesh is None:
            plane["copper"] = shapely.Polygon()
        else:
            polys = shapely.polygons(mesh["xy"][mesh["triangles"]] * MM)
            plane["copper"] = shapely.union_all(shapely.make_valid(polys[shapely.area(polys) > 0]), grid_size=1e-4)
    return plane["copper"]


def nets(batch: Path) -> list[dict]:
    """A DC batch's solved nets, each {"net", "ref" (its reference net), "source" and "ref_source"
    (the VRM's voltages there, V), "report" (files.dc_report), "tps" (files.tps)}; a net whose
    simulation failed is left out (report.txt and layz.hyperlynx.analysis.dc say why)."""
    found = []
    for n in files.batch(batch):
        if n["failed"]:
            continue
        rep = files.dc_report(n["txt"])
        vrm = {p["net"]: p["voltage"] for p in rep["ports"] if p["kind"] == "source"}
        net, ref = rep["nets"][0], rep["nets"][1] if len(rep["nets"]) > 1 else None
        source = vrm.get(net, max(p["voltage"] for p in rep["pins"] if p["net"] == net))
        found.append({"net": net, "ref": ref, "source": source, "ref_source": vrm.get(ref, 0.0), "report": rep, "tps": files.tps(n["tps"])})
    return found


def _extent(solved: list[dict]) -> list[float]:
    """The extent of every map of a batch, [x0, x1, y0, y1] in mm."""
    xy = np.vstack([m["xy"] for n in solved for plane in n["tps"]["planes"].values() for m in plane["maps"].values() if len(m["xy"])]) * MM
    return [float(xy[:, 0].min()), float(xy[:, 0].max()), float(xy[:, 1].min()), float(xy[:, 1].max())]


def _map(xy, value, triangles, ext: list[float], cell: float, pool: str):
    """A plane's map on the batch's grid (cells of ``cell`` mm from ``ext``'s corner), each cell
    the mean (``pool`` "mean") or highest ("max") of FINE x FINE samples, cut to the cells it
    covers: (grid, its extent in mm), None where it holds nothing."""
    nx, ny = max(1, round((ext[1] - ext[0]) / cell)), max(1, round((ext[3] - ext[2]) / cell))
    fine = files.raster(xy * MM, value, triangles, (ext[0], ext[0] + nx * cell, ext[2], ext[2] + ny * cell), (ny * FINE, nx * FINE))
    blocks = fine.reshape(ny, FINE, nx, FINE)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # a cell without copper: nan
        grid = np.nanmean(blocks, axis=(1, 3)) if pool == "mean" else np.nanmax(blocks, axis=(1, 3))
    rows, cols = np.nonzero(np.isfinite(grid))
    if not len(rows):
        return None
    r0, r1, c0, c1 = max(rows.min() - 3, 0), min(rows.max() + 4, ny), max(cols.min() - 3, 0), min(cols.max() + 4, nx)
    return grid[r0:r1, c0:c1], [ext[0] + c0 * cell, ext[0] + c1 * cell, ext[2] + r0 * cell, ext[2] + r1 * cell]


def _maps(solved: list[dict], kind: str, label: str, value) -> list[Heatmap]:
    """Every net's and its return's map of one kind (``kind``: "DCDropVoltage", "DCDropDensity"),
    each on its copper, keyed by its net and layer (a page's boxes show or hide it), the layers
    drawn from the lowest up. ``value(n, ref, v)``: the map's values from the file's ``v`` (n: the
    net's entry of nets(), ref: True on its return's plane)."""
    ext = _extent(solved)
    cell = max(ext[1] - ext[0], ext[3] - ext[2]) / CELLS
    found = []
    for n in solved:
        for plane in reversed(list(n["tps"]["planes"].values())):
            mesh = plane["maps"].get(kind)
            if mesh is None or not len(mesh["triangles"]):
                continue
            made = _map(mesh["xy"], value(n, plane["ref"], mesh["value"]), mesh["triangles"], ext, cell, "max" if kind == "DCDropDensity" else "mean")
            if made is None:
                continue
            grid, own = made
            copper = _copper(plane)
            ready = _on_copper(grid, own, copper)
            z = ready if ready is not None else grid
            net = n["ref"] if plane["ref"] else n["net"]
            found.append(Heatmap(x=(np.linspace(own[0], own[1], z.shape[1] + 1) / MM).tolist(), y=(np.linspace(own[2], own[3], z.shape[0] + 1) / MM).tolist(), z=_digits(z).tolist(), label=label, outline=_rings(copper, cell / 2) if ready is not None else [], keys=[f"net {net}", f"layer {plane['layer']}"], ramp=Ramp.BLUE_RED))
    return found


def dc(batch: Path, out: Path) -> list[Path]:
    """A DC drop batch's figures (BATCH_DCDROP_<time>/, as HyperLynx's GUI writes it):
    dc_voltage_drop     per net and layer, the drop from its VRM's voltage (on a return net, the
                        rise above its VRM pin's), V
    dc_current_density  per net and layer, A/mm²
    dc_via_current__supply, __return  each via where it is, its current (log colours)
    each map inside its copper (PowerScope's triangles), every net and its return on one chart
    and one colour scale; a page's boxes show or hide each net and layer."""
    batch = Path(batch)
    solved = nets(batch)
    if not solved:
        return []
    paths: list[Path] = []
    # the file's voltages in mV: a supply's drop below its VRM, a return's rise above its VRM pin
    drop = _maps(solved, "DCDropVoltage", "Voltage drop (V)", lambda n, ref, v: v * 1e-3 - n["ref_source"] if ref else n["source"] - v * 1e-3)
    if drop:
        paths += figures.write(_to_scale(Plot(name="dc_voltage_drop", title=f"Voltage drop from the VRM, a return's rise ({batch.name})", x_label="x (m)", y_label="y (m)", x=[], series={}, maps=drop)), out / "dc_voltage_drop")
    density = _maps(solved, "DCDropDensity", "Current density (A/mm²)", lambda n, ref, v: v * 1e-6)
    if density:
        paths += figures.write(_to_scale(Plot(name="dc_current_density", title=f"Current density ({batch.name})", x_label="x (m)", y_label="y (m)", x=[], series={}, maps=density)), out / "dc_current_density")

    vias = [(v, "supply" if v["net"] == n["net"] else "return") for n in solved for v in n["report"]["vias"]]
    current = np.array([abs(v["current"]) for v, _ in vias])
    if len(current) and current.max() > 0:
        floor = current[current > 0].min()  # a via without current: the scale's low end
        # the copper under the vias in grey: every net's, every layer's
        outline = [Shape(x=[p[0] for p in ring], y=[p[1] for p in ring], outline=True) for n in solved for plane in n["tps"]["planes"].values() for ring in _rings(_copper(plane), 0.02)]
        for side in ("supply", "return"):
            sel = np.array([k for k, (_, s) in enumerate(vias) if s == side])
            if not len(sel):
                continue
            x, y = np.array([vias[k][0]["x"] for k in sel]), np.array([vias[k][0]["y"] for k in sel])
            keep = _thinned(x, y, current[sel])
            points = Points(x=x[keep].tolist(), y=y[keep].tolist(), values=_digits(np.maximum(current[sel][keep], floor)).tolist(), value_label="Via current (A)", log=True, ramp=Ramp.BLUE_RED)
            spec = _to_scale(Plot(name=f"dc_via_current__{side}", title=f"Via current, {side} nets: {len(sel)} vias, max {current[sel].max():.3g} A ({batch.name})", x_label="x (m)", y_label="y (m)", x=[], series={}, points=[points], shapes=outline))
            paths += figures.write(spec, out / f"dc_via_current__{side}")
    return paths


# ------------------------------------------------------------------------------------------ SI


def differential(path: Path) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """An oscilloscope export's differential waveforms (its columns named "A / B"), (t, {name: V});
    every waveform where it has none."""
    t, waves = files.scope(path)
    diff = {name: v for name, v in waves.items() if " / " in name}
    return t, diff or waves


def unit_interval(t, v) -> float:
    """A data waveform's unit interval (s): the period that puts its mid-level crossings at one
    phase, fitted over all of them (a waveform sampled a dozen times a bit still gives its rate
    to a part in a thousand); the shortest run between crossings is the first guess."""
    t, v = np.asarray(t, float), np.asarray(v, float)
    mid = 0.5 * (v.max() + v.min())
    i = np.nonzero(np.diff(np.sign(v - mid)) != 0)[0]
    tc = t[i] + (mid - v[i]) / (v[i + 1] - v[i]) * (t[i + 1] - t[i])
    if len(tc) < 3:
        raise SystemExit("too few edges in the waveform to find its bit rate")
    gaps = np.diff(tc)
    best = float(np.median(gaps[gaps < 1.25 * np.percentile(gaps, 5)]))
    for spread, count in ((0.1, 4001), (2e-4, 2001)):
        trial = best * np.linspace(1 - spread, 1 + spread, count)
        coherence = np.abs(np.exp(2j * np.pi * (tc[None, :] - tc[0]) / trial[:, None]).mean(axis=1))
        best = float(trial[np.argmax(coherence)])
    return best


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
        lim = (xs[bad] - q[bad] * xe) / (1 - q[bad])
        return max([-h, *lim]) if side < 0 else min([h, *lim])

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


SKIP_UI = 4  # an eye leaves out its waveform's first unit intervals (the line charging up)
CENTRE_WINDOW = 0.05  # an eye's height: within this share of a UI of its centre
EDGE_LEVELS = (0.2, 0.8)  # an eye's rise and fall times: between these shares of its swing


def eye(t, v, ui, *, skip_ui: float = SKIP_UI, centre_window: float = CENTRE_WINDOW, edge_levels: tuple[float, float] = EDGE_LEVELS, bins: int = 200) -> dict:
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
    if len(t) < 4 or np.ptp(v) == 0:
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

    HyperLynx samples on a fixed step and moves jittered edges by whole steps, so a fast edge is a
    few samples at the same voltages every time: histogrammed raw, an eye shows dashes at
    discrete levels. Joined up, as a scope draws them, each edge is a line."""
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


def _eye_plot(name: str, t, v, ui: float, span: float) -> Plot:
    """One eye: two-UI windows of the waveform drawn over each other, each coloured by how common
    its path is (eye_traces; each eye centred at 1 UI, its crossings near 0.5 and 1.5), the
    opening outlined (eye()'s hexagon) with its height and width inside, on a voltage axis from
    -``span`` to ``span``; a waveform that carries nothing (an unconnected pin, no driver) says so."""
    e = eye(t, v, ui)
    if not np.isfinite(e["centre"]):
        return Plot(name=name, title=name, x_label="Time (s)", y_label="Voltage (V)", x=[0.0, 2 * ui], series={}, y_range=(-span, span), notes=[Note(0.1 * ui, 0.0, "no signal")])
    nx, ny = 480, 300
    td, vd = densify(t, v, dv=span / ny, dt=ui / (nx / 2))  # a point in every cell it crosses
    keep = td > td[0] + SKIP_UI * ui
    x = ((td[keep] - t[0]) / ui - e["centre"] + 1) % 2
    hist, _, _ = np.histogram2d(x, vd[keep], bins=(nx, ny), range=((0, 2), (-span, span)))
    shapes, notes = [], []
    if e["hexagon"]:
        shapes.append(Shape(x=[(1 + p[0]) * ui for p in e["hexagon"]], y=[p[1] for p in e["hexagon"]]))
        # the values inside the opening, from its top's left end at mid height
        notes.append(Note((1 + e["hexagon"][1][0]) * ui, e["hexagon"][0][1], f"{e['height'] * 1e3:.0f} mV, {e['width'] * 1e9:.2f} ns ({e['width'] / ui:.2f} UI)"))
    xs, ys, weights = eye_traces(t, v, ui, e["centre"], skip_ui=SKIP_UI, hist=hist, span=span)
    return Plot(name=name, title=name, x_label="Time (s)", y_label="Voltage (V)", x=[], series={}, traces=Traces(x=(xs * ui).tolist(), y=_digits(ys).tolist(), weight=_digits(weights).tolist(), ramp=Ramp.BLUE_RED, label="Path density"), y_range=(-span, span), shapes=shapes, notes=notes)


def eyes(path: Path, out: Path) -> list[Path]:
    """The eye of each differential waveform of an oscilloscope export (eye: one panel each, a
    page switches between them), at the bit rate fitted to the first's crossings
    (unit_interval), all on one voltage scale: the largest waveform's."""
    t, waves = differential(path)
    if not waves:
        return []
    ui = unit_interval(t, next(iter(waves.values())))
    span = max(max(float(np.abs(v).max()) for v in waves.values()), 1e-3) * 1.1  # one voltage scale for every eye: they compare at a glance
    panels = [_eye_plot(name, t, v, ui, span) for name, v in waves.items()]
    title = f"Eyes at {1 / ui / 1e6:.1f} Mb/s ({Path(path).name})"
    if len(panels) == 1:
        panels[0].name, panels[0].title = "eye", f"{title}: {panels[0].title}"
        return figures.write(panels[0], out / "eye")
    return figures.write(Figure(name="eye", title=title, panels=panels, share_x=True, share_y=True, switched=True), out / "eye")


def step_response(t, v, settle: float = 0.05) -> dict:
    """A step response's levels and edge: ``start`` (V, its first sample: the level before the
    step) and ``end`` (V, the mean of its last tenth), ``delay`` (s, where it first crosses half way), ``edge`` (s, 10 to 90 % of the way),
    ``overshoot`` (past the end level, share of the swing), ``ringback`` (back toward the start
    after it first reaches the end level, share of the swing; none where it never does), ``settling`` (s from the half-way crossing
    until it stays within ``settle`` of the swing of the end level)."""
    t, v = np.asarray(t, float), np.asarray(v, float)
    start, end = float(v[0]), float(v[-max(1, len(t) // 10) :].mean())
    swing = end - start
    nan = {"start": start, "end": end, "delay": np.nan, "edge": np.nan, "overshoot": np.nan, "ringback": np.nan, "settling": np.nan}
    if abs(swing) < 1e-6:
        return nan
    y = (v - start) / swing  # 0 to 1 whichever way it steps

    def first(level: float, after: int = 0) -> tuple[int, float]:
        i = after + int(np.argmax(y[after:] >= level))
        if y[i] < level:
            return -1, np.nan
        if i == 0:
            return 0, float(t[0])
        return i, float(t[i - 1] + (level - y[i - 1]) / (y[i] - y[i - 1]) * (t[i] - t[i - 1]))

    i50, t50 = first(0.5)
    if i50 < 0:
        return nan
    i10 = int(np.nonzero(y[: i50 + 1] < 0.1)[0][-1]) if (y[: i50 + 1] < 0.1).any() else 0  # the edge's start: its last 10 % before half way
    _, t10 = first(0.1, i10)
    _, t90 = first(0.9, i50)
    i100, _ = first(1.0, i50)
    after = y[i50:]
    out_of = np.nonzero(np.abs(after - 1) > settle)[0]
    return {"start": start, "end": end, "delay": t50 - t[0], "edge": t90 - t10, "overshoot": max(0.0, float(after.max()) - 1), "ringback": max(0.0, 1 - float(y[i100:].min())) if i100 >= 0 else 0.0, "settling": float(t[i50 + out_of[-1]] - t50) if len(out_of) else 0.0}


def steps(path: Path, out: Path) -> list[Path]:
    """Each differential waveform of an oscilloscope export's step response over time, one chart,
    up to twice the time the slowest takes to settle (step_response; the export's whole time where
    one never does)."""
    t, waves = differential(path)
    if not waves:
        return []
    found = [step_response(t, v) for v in waves.values()]
    settled = [s["delay"] + s["settling"] for s in found if np.isfinite(s["delay"] + s["settling"])]
    shown = t <= t[0] + 2 * max(settled) if settled and len(settled) == len(found) else np.ones(len(t), bool)
    ts = t[shown]
    every = max(1, len(ts) // 4000)  # the chart's points: a few thousand
    spec = Plot(name="step", title=f"Step response ({Path(path).name})", x_label="Time (s)", y_label="Voltage (V)", x=ts[::every].tolist(), series={name: _digits(v[shown][::every], 5).tolist() for name, v in waves.items()})
    return figures.write(spec, out / "step")


# ------------------------------------------------------------------------------------- S-parameters


def mixed_mode(path: Path) -> tuple[np.ndarray, np.ndarray, list[dict], float]:
    """A 4-port pair's S-parameters as mixed-mode, (f, Smm, its ports in the order used: P, N at
    one end, P, N at the other (files.pair_order), Z0): Smm's [0, 1] differential at the two ends,
    [2, 3] common."""
    f, S, ports, z0 = files.touchstone(path)
    order = files.pair_order(ports)
    S = S[:, order][:, :, order]
    M = np.array([[1, -1, 0, 0], [0, 0, 1, -1], [1, 1, 0, 0], [0, 0, 1, 1]]) / np.sqrt(2)
    return f, M @ S @ M.T, [ports[k] for k in order], z0


def ends(ports: list[dict]) -> str:
    """A pair's ports as its two ends: V1.101/V1.102 to VTX2.101/VTX2.102."""
    return f"{ports[0]['pin']}/{ports[1]['pin']} to {ports[2]['pin']}/{ports[3]['pin']}"


def sparams(paths: list[Path], out: Path) -> list[Path]:
    """|S| over frequency of each S-parameter export (sparams__<its name>): a 4-port pair's
    mixed-mode insertion and return loss and mode conversion, else every port pair."""
    made: list[Path] = []
    db = lambda x: 20 * np.log10(np.abs(x) + 1e-30)
    for path in map(Path, paths):
        f, S, ports, _ = files.touchstone(path)
        if S.shape[1] == 4:
            f, Smm, ports, _ = mixed_mode(path)
            curves = [("SDD21, insertion", Smm[:, 1, 0]), ("SDD11, return", Smm[:, 0, 0]), ("SDD22, return", Smm[:, 1, 1]), ("SCD21, diff to common", Smm[:, 3, 0])]
            about = ends(ports)
        else:
            curves = [(f"S{i + 1}{j + 1}", S[:, i, j]) for i in range(S.shape[1]) for j in range(i + 1)]
            about = ", ".join(p["pin"] for p in ports)
        stem = f"sparams__{path.stem}"
        made += figures.write(Plot(name=stem, title=f"S-parameters of {path.stem}, {about}", x_label="Frequency (Hz)", y_label="Magnitude (dB)", x=f.tolist(), series={label: _digits(db(s), 5).tolist() for label, s in curves}, x_log=True), out / stem)
    return made


RISE_PS = 50.0  # a TDR's step, 10-90 %


def tdr_of(path: Path, er_eff: float, rise_ps: float = RISE_PS) -> dict:
    """Time-domain reflectometry from an S-parameter export: a step of ``rise_ps`` (10-90 %, a
    Gaussian edge, no sharper than the data's bandwidth allows) into each port, and for a 4-port
    pair into each end's pair, differentially. {"delay_s": the line's one-way delay (S21's phase),
    "v": the speed (m/s; c/√er_eff), "rise_ps": the step used, "traces": {label: {t (s), d (m;
    t·v/2), rho, Z (Z0·(1+ρ)/(1-ρ)), V ((1+ρ)/2 of a 1 V step), z0}}}, up to 3 one-way delays."""
    f, S, ports, z0 = files.touchstone(path)
    n = S.shape[1]
    df = f.min()
    fu = np.arange(0.0, f.max() + df / 2, df)
    sigma = max(rise_ps * 1e-12 / 2.563, 0.6 / (np.pi * f.max()))  # 10-90 % = 2.563 sigma
    # the edge's spectrum, tapered to nothing over the data's top fifth (a cut spectrum rings)
    edge = np.exp(-2 * (np.pi * fu * sigma) ** 2) * np.where(fu > 0.8 * f.max(), 0.5 * (1 + np.cos(np.pi * (fu - 0.8 * f.max()) / (0.2 * f.max()))), 1.0)

    def step(s: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        su = np.interp(fu, f, s.real) + 1j * np.interp(fu, f, s.imag)  # DC: the lowest frequency's
        h = np.fft.irfft(su * edge, n=2 * (len(fu) - 1) * 8)  # zero-padded: time steps of 1/(16 fmax)
        m = len(h) // 8  # the response's ringing before t = 0 sits at the period's end: summed first
        return np.arange(len(h) - m) / (len(h) * df), np.cumsum(np.roll(h, m))[m:]

    traces = {}
    if n == 4:
        _, Smm, ordered, _ = mixed_mode(path)
        traces[f"{ordered[0]['pin']}/{ordered[1]['pin']} (diff)"] = (Smm[:, 0, 0], 2 * z0)
        traces[f"{ordered[2]['pin']}/{ordered[3]['pin']} (diff)"] = (Smm[:, 1, 1], 2 * z0)
        order = files.pair_order(ports)
        thru = S[:, order[2], order[0]]
    else:
        thru = S[:, 1, 0] if n > 1 else S[:, 0, 0]
    for k in range(n):
        traces[ports[k]["pin"]] = (S[:, k, k], z0)
    w = 2 * np.pi * f
    low = f <= max(f.min() * 50, 1e8)  # the line's delay from S21's phase at low frequencies
    delay = float(-np.polyfit(w[low], np.unwrap(np.angle(thru[low])), 1)[0]) if low.sum() > 2 and n > 1 else 1e-9
    v = 2.998e8 / np.sqrt(er_eff)
    found = {"delay_s": delay, "v": v, "rise_ps": sigma * 2.563e12, "traces": {}}
    for label, (s, zref) in traces.items():
        t, rho = step(s)
        keep = t <= 3 * max(delay, 1e-10)
        rho = np.clip(rho[keep], -0.999, 0.999)
        found["traces"][label] = {"t": t[keep], "d": t[keep] * v / 2, "rho": rho, "Z": zref * (1 + rho) / (1 - rho), "V": (1 + rho) / 2, "z0": zref}
    return found


def tdr(paths: list[Path], bud: Path, out: Path, *, rise_ps: float = RISE_PS) -> list[Path]:
    """TDR of each S-parameter export (tdr__<its name>; tdr_of): impedance, reflection coefficient
    and voltage over time (bottom) and distance (top: half the way a round trip covers, at the
    speed the .bud's dielectric gives), every port and pair, one at a time behind a switch."""
    er_eff = files.er(bud)
    made: list[Path] = []
    for path in map(Path, paths):
        r = tdr_of(path, er_eff, rise_ps)
        own = next(iter(r["traces"].values()))["t"]  # every trace on the same times
        t = own if len(own) > 100 else np.linspace(own[0], own[-1], 201)  # a short line's few steps joined up
        panels = [Plot(name=key, title="", x_label="Time (s)", y_label=label, x=t.tolist(), series={trace: _digits(np.interp(t, own, tr[key]), 5).tolist() for trace, tr in r["traces"].items()}, x2=SecondAxis("Distance (m)", r["v"] / 2)) for key, label in (("Z", "Impedance (Ω)"), ("rho", "Reflection coefficient"), ("V", "TDR voltage (V)"))]
        stem = f"tdr__{path.stem}"
        made += figures.write(Figure(name=stem, title=f"TDR of {path.stem}, {r['rise_ps']:.0f} ps step, one-way delay {r['delay_s'] * 1e9:.2f} ns, er {er_eff:.2g}", panels=panels, share_x=True, switched=True), out / stem)
    return made
