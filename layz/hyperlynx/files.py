"""HyperLynx's own files, as its GUI writes them beside a board: read for the analyses and plots
(layz.hyperlynx.analysis, plots). Nothing here runs HyperLynx.

    <board>.hyp            the board (layz.gds2hyp writes it)
    <board>.bud            the GUI's setup: stackup, VRMs, DC sinks, pin models
    BATCH_DCDROP_<time>/   a DC drop batch, per net: report.txt (its limits and HyperLynx's verdict),
                           DCDrop_<net>.txt (every pin and via), DCResMatrix_<net>.txt (resistance
                           from the VRM to each load pin), DCDrop_<net>.tps (PowerScope's maps:
                           voltage and current density per layer, the return's as "<layer> <REF>")
    <name>.s<n>p           an S-parameter export, its ports' pins and nets in its header
    <name>.csv             an oscilloscope export: time, then a column per waveform

Values in base SI units (m, V, A, ohm, A/m²); pins as HyperLynx names them, "V1.101".
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np


def need(path: Path, what: str) -> Path:
    """``path`` where it exists; else the step that reads it is skipped (layz.flow.Skip): it is
    one HyperLynx's GUI writes, and nobody has run that yet."""
    from layz.flow import Skip

    if not Path(path).exists():
        raise Skip(f"no {what} {path}: run it in HyperLynx")
    return Path(path)


def newest(pattern: Path) -> Path:
    """The newest file or folder matching ``pattern`` (a path whose name holds wildcards:
    .../BATCH_DCDROP_*); the step is skipped (layz.flow.Skip) where none does."""
    from layz.flow import Skip

    pattern = Path(pattern)
    found = sorted(pattern.parent.glob(pattern.name), key=lambda p: (p.stat().st_mtime, p.name)) if pattern.parent.is_dir() else []
    if not found:
        raise Skip(f"nothing matches {pattern}: run it in HyperLynx")
    return found[-1]


def _pin(name: str) -> str:
    """A pin as HyperLynx's reports name it: V1.101 (the .bud writes V1|101)."""
    return name.replace("|", ".")


# ------------------------------------------------------------------------------------ the .bud


def _records(text: str, section: str) -> list[dict[str, str]]:
    """The records of one {SECTION ... } of a .bud (or .hyp), each (TAG K=V K="V" ...) as a dict
    with its tag under ""."""
    found = []
    for block in re.finditer(r"^\{" + re.escape(section) + r"\b(.*?)^\}", text, re.S | re.M):
        for rec in re.finditer(r"^\((\w+)\s*(.*?)\)\s*$", block.group(1), re.M):
            d = {"": rec.group(1)}
            d.update((k, v.strip('"')) for k, v in re.findall(r'([\w?]+)=("[^"]*"|\S+)', rec.group(2)))
            found.append(d)
    return found


def bud(path: Path) -> dict:
    """A .bud as {"stackup": [{name, type, thickness, er, material, resistivity}], "supplies":
    {net: V}, "vrms": [{voltage, R, L, net, ref_net, pins, ref_pins}], "sinks": [{pin, net,
    current, R, ref_net}], "models": [{pin, file, device, dir, ports: {port: pin}}], "nets": {pin:
    net} of the power pins it groups}."""
    text = Path(path).read_text(errors="replace")
    stackup = []
    for r in _records(text, "STACKUP"):
        metal = r[""] in ("SIGNAL", "PLANE")
        stackup.append({"name": r.get("L", ""), "type": "metal" if metal else "dielectric", "thickness": float(r.get("T", 0)), "er": None if metal else float(r.get("ER", 0)) or None, "material": r.get("M", ""), "resistivity": float(r["RB"]) if metal and "RB" in r else None})
    supplies = {r["NAME"]: float(r["VAL"]) for r in _records(text, "SUPPLIES") if "NAME" in r}
    vrms, phases = {}, []
    for r in _records(text, "PI_VRM"):
        if r[""] == "VRM":
            vrms[r["ID"]] = {"voltage": float(r["V"]), "type": r.get("TYPE", "")}
        elif r[""] == "PHASE":
            pins = [_pin(v) for k, v in r.items() if k.startswith("PWR_PIN")]
            refs = [_pin(v) for k, v in r.items() if k.startswith("REF_PIN")]
            phases.append(vrms[r["VRM"]] | {"R": float(r.get("R", 0)), "L": float(r.get("L", 0)), "net": r.get("PWR_NET", ""), "ref_net": r.get("REF_NET", ""), "pins": pins, "ref_pins": refs})
    sinks, refs = [], {}
    for r in _records(text, "PI_SIGNAL_SOURCES"):
        if r[""] == "DC":
            sinks.append({"pin": _pin(r["REF_PIN"]), "current": float(r["I"]), "R": float(r.get("R", 0)), "ref_net": ""})
        elif r[""] == "REF_DATA":
            refs[_pin(r["PIN"])] = r.get("REF_NET", "")
    for s in sinks:
        s["ref_net"] = refs.get(s["pin"], "")
    ports = {}
    for block in re.finditer(r"^\{SPICE_PORT_MAPPING=(\d+)(.*?)^\}", text, re.S | re.M):
        ports[block.group(1)] = {m.group(1): m.group(2).strip('"') for m in re.finditer(r'^\(M PORT=(\S+) PIN=("[^"]*"|\S+)\)', block.group(2), re.M)}
    models = []
    for r in _records(text, "PIN_MODELS"):
        file, _, device = r.get("DEV", "").partition("|")
        models.append({"pin": _pin(r["REF_PIN"]), "file": file, "device": device, "dir": r.get("DIR", ""), "ports": ports.get(r.get("SPICE", ""), {})})
    nets = {}
    for block in re.finditer(r'^\{PI_PIN_GROUP NAME="[^"]*" NET="([^"]*)"(.*?)^\}', text, re.S | re.M):
        nets.update((_pin(pin), block.group(1)) for pin in re.findall(r"\(PIN=(\S+?)\)", block.group(2)))
    for s in sinks:
        s["net"] = nets.get(s["pin"], "")
    return {"stackup": stackup, "supplies": supplies, "vrms": phases, "sinks": sinks, "models": models, "nets": nets}


def er(path: Path) -> float:
    """The relative permittivity of a .bud's dielectrics (their mean, weighted by thickness)."""
    layers = [layer for layer in bud(path)["stackup"] if layer["type"] == "dielectric" and layer["er"]]
    if not layers:
        raise SystemExit(f"{path}: no dielectric with a permittivity in its stackup")
    return float(np.average([layer["er"] for layer in layers], weights=[layer["thickness"] or 1.0 for layer in layers]))


# ------------------------------------------------------------------------------- a DC batch


def _text(path: Path) -> list[str]:
    """A HyperLynx report's lines without its markup (<message>, <link ...>, <coord>, ...)."""
    return [re.sub(r"<[^>]*>", "", line).rstrip() for line in Path(path).read_text(errors="replace").splitlines()]


def _si(value: str, unit: str) -> float:
    """``value`` with a unit and maybe a prefix (1000.0mA, 152.9mV) in the base unit."""
    m = re.fullmatch(r"([-+\d.eE]+)\s*([munk]?)" + unit, value.strip())
    if not m:
        raise ValueError(f"not a value in {unit}: {value!r}")
    return float(m.group(1)) * {"": 1.0, "m": 1e-3, "u": 1e-6, "n": 1e-9, "k": 1e3}[m.group(2)]


def batch(folder: Path) -> list[dict]:
    """A DC batch (report.txt), per net: its limits (max_drop as a share of the VRM's voltage,
    max_density A/m², max_via A), what HyperLynx found (drop V and share at a pin, the highest
    current density and where, the highest via current) and whether each met its limit, or why it
    was not simulated (``failed``), and the net's files (txt, tps, resistance)."""
    folder = Path(folder)
    nets: list[dict] = []
    for line in _text(folder / "report.txt"):
        if m := re.fullmatch(r"Net (\S+)", line):
            nets.append({"net": m.group(1), "failed": None, "txt": folder / f"DCDrop_{m.group(1)}.txt", "tps": folder / f"DCDrop_{m.group(1)}.tps", "resistance": folder / f"DCResMatrix_{m.group(1)}.txt"})
        elif not nets:
            continue
        elif m := re.fullmatch(r"Voltage Drop Threshold Percentage = ([\d.]+)%", line):
            nets[-1]["max_drop"] = float(m.group(1)) / 100
        elif m := re.fullmatch(r"Current Density Threshold = ([-+\d.eE]+)", line):
            nets[-1]["max_density"] = float(m.group(1))
        elif m := re.fullmatch(r"Via Current Threshold = (\S+)", line):
            nets[-1]["max_via"] = _si(m.group(1), "A")
        elif m := re.match(r"NET \S+: Max Voltage Drop ([\d.]+)% \((\S+)\) at pin (\S+)\. Constraint (met|violated)", line):
            nets[-1].update(drop_share=float(m.group(1)) / 100, drop=_si(m.group(2), "V"), drop_pin=m.group(3), drop_met=m.group(4) == "met")
        elif m := re.match(r"Max Current Density ([-+\d.eE]+) at \(([-\d.eE]+), ([-\d.eE]+)\), layer (\S+)\. Constraint (met|violated)", line):
            nets[-1].update(density=float(m.group(1)), density_at=(float(m.group(2)), float(m.group(3))), density_layer=m.group(4), density_met=m.group(5) == "met")
        elif m := re.match(r"Max Via Current (\S+) at \(([-\d.eE]+), ([-\d.eE]+)\) between layers (\d+) and (\d+)\. Constraint (met|violated)", line):
            nets[-1].update(via=_si(m.group(1), "A"), via_at=(float(m.group(2)), float(m.group(3))), via_layers=(int(m.group(4)), int(m.group(5))), via_met=m.group(6) == "met")
        elif m := re.match(r"Simulation failed due to following reason: (.*)", line):
            nets[-1]["failed"] = m.group(1).strip()
    if not nets:
        raise SystemExit(f"{folder}/report.txt: no nets (not a DC drop batch's report?)")
    return nets


def dc_report(path: Path) -> dict:
    """A net's DC report (DCDrop_<net>.txt): {"nets": [the net, its reference net], "pins": [{net,
    pin, x, y, current, voltage}], "ports": [{kind: source or sink, net, x, y, diameter, layer,
    current, voltage}], "vias": [{net, x, y, diameter, layers: (top, bottom), current, drop}]}.
    Places in m; currents as HyperLynx signs them (a sink's positive, the VRM's negative); layers
    numbered from the top, 1 up."""
    nets, pins, ports, vias = [], [], [], []
    section, net = None, None
    for line in _text(path):
        s = line.strip()
        if s.startswith("Pin ") and "Current(A)" in s:
            section = "pins"
        elif s.startswith("Voltage source vias"):
            section = "source"
        elif s.startswith("Current sink vias"):
            section = "sink"
        elif s.startswith("Other vias"):
            section = "vias"
        elif m := re.fullmatch(r"NET (\S+)", s):
            net = m.group(1)
            if net not in nets:
                nets.append(net)
        elif section == "pins" and (m := re.fullmatch(r"\d+\s+(\S+)\s+([-\d.]+)\s+([-\d.]+)", s)):
            pins.append({"net": net, "pin": m.group(1), "current": float(m.group(2)), "voltage": float(m.group(3))})
        elif section in ("source", "sink") and (m := re.fullmatch(r"\d+\s+\(([-\d.eE]+), ([-\d.eE]+)\)\s+([-\d.eE]+)\s+(\d+)\s+([-\d.]+)\s+([-\d.]+)", s)):
            ports.append({"kind": section, "net": net, "x": float(m.group(1)), "y": float(m.group(2)), "diameter": float(m.group(3)), "layer": int(m.group(4)), "current": float(m.group(5)), "voltage": float(m.group(6))})
        elif section == "vias" and (m := re.fullmatch(r"\d+\s+\(([-\d.eE]+), ([-\d.eE]+)\)\s+([-\d.eE]+)\s+(\d+) - (\d+)\s+([-\d.]+)\s+([-\d.]+)", s)):
            vias.append({"net": net, "x": float(m.group(1)), "y": float(m.group(2)), "diameter": float(m.group(3)), "layers": (int(m.group(4)), int(m.group(5))), "current": float(m.group(6)), "drop": float(m.group(7)) * 1e-3})
    places = {m.group(3): (float(m.group(1)), float(m.group(2))) for m in re.finditer(r"x=([-\d.eE]+) y=([-\d.eE]+) elemType=PIN>([^<]+)<", Path(path).read_text(errors="replace"))}
    for p in pins:
        p["x"], p["y"] = places.get(p["pin"], (None, None))
    return {"nets": nets, "pins": pins, "ports": ports, "vias": vias}


def resistance(path: Path) -> list[dict]:
    """A DC resistance matrix (DCResMatrix_<net>.txt): {net, source, load, R ohm} per load pin of
    the net and of its reference net."""
    rows, net, sources = [], None, []
    for line in Path(path).read_text(errors="replace").splitlines():
        s = line.strip()
        if m := re.match(r"DC Resistance matrix for net (\S+) \(mOhm\)", s):
            net, sources = m.group(1), []
        elif not s or s.startswith("-"):
            continue
        elif net and not sources:
            sources = s.split()
        elif net:
            parts = s.split()
            rows += [{"net": net, "source": src, "load": parts[0], "R": float(v) * 1e-3} for src, v in zip(sources, parts[1:])]
    return rows


def _numbers(block: str, key: str) -> np.ndarray:
    m = re.search(rf"\({key} ([^)]*)\)", block)
    return np.array(m.group(1).split(), dtype=float) if m else np.array([])


def tps(path: Path, kinds: tuple[str, ...] = ("DCDropVoltage", "DCDropDensity")) -> dict:
    """PowerScope's data (DCDrop_<net>.tps) as {"design": the .hyp it simulated, "planes": {name:
    {"layer", "ref": True on the reference net's plane ("<layer> <REF>"), "maps": {kind: {"units",
    "min", "max", "comment", "xy": vertices (m), "value": at each vertex, "triangles": vertex
    indices}}}}}, the planes in the stack's order, top first. A map is the copper of the net on
    that layer as triangles, a value at each corner: what PowerScope draws (the file's grid beside
    it is coarser, a sample of it). ``kinds``: the maps read (DCDropVoltage in mV, DCDropDensity:
    current density in A/m²)."""
    text = Path(path).read_text(errors="replace")
    design = re.search(r'\(design "([^"]*)"\)', text[:2000])
    starts = [(m.group(1), m.start()) for m in re.finditer(r'\(simPlane "([^"]+)"', text)]
    planes = {}
    for i, (name, start) in enumerate(starts):
        end = starts[i + 1][1] if i + 1 < len(starts) else len(text)
        maps = {}
        for kind in kinds:
            at = text.find(f"(representation {kind}", start, end)
            if at < 0:
                continue
            stop = text.find("(representation", at + 16, end)
            rep = text[at : stop if stop > 0 else end]
            head = rep[: rep.find("(zData")] if "(zData" in rep else rep
            lo, hi = _numbers(head, "minValue"), _numbers(head, "maxValue")
            lo, hi = (float(lo[0]) if lo.size else 0.0), (float(hi[0]) if hi.size else 0.0)
            mesh = rep[rep.find("(vertices") :] if "(vertices" in rep else ""
            v = _numbers(mesh, "vertices").reshape(-1, 3)
            tri = _numbers(mesh, "indices").astype(int).reshape(-1, 3)
            comment = re.search(r'\(comment "((?:[^"\\]|\\.)*)"\)', head)
            maps[kind] = {"units": (re.search(r"\(units ([^)]*)\)", head) or [None, ""])[1], "min": lo, "max": hi, "comment": comment.group(1) if comment else "", "xy": v[:, :2], "value": lo + v[:, 2] * (hi - lo) if hi > lo else np.full(len(v), lo), "triangles": tri}
        layer = name.removesuffix(" <REF>")
        planes[name] = {"layer": layer, "ref": name.endswith("<REF>"), "maps": maps}
    return {"design": design.group(1) if design else "", "planes": planes}


def raster(xy: np.ndarray, value: np.ndarray, triangles: np.ndarray, extent: tuple[float, float, float, float], shape: tuple[int, int]) -> np.ndarray:
    """A triangle map (tps()) sampled on a grid: (ny, nx) cells over ``extent`` (x0, x1, y0, y1),
    row 0 at y0, each cell the value at its centre (linear in its triangle), nan where no
    triangle covers it."""
    x0, x1, y0, y1 = extent
    ny, nx = shape
    dx, dy = (x1 - x0) / nx, (y1 - y0) / ny
    out = np.full(shape, np.nan)
    if not len(triangles):
        return out
    p = xy[triangles]  # (t, 3, 2)
    lo_i = np.clip(np.ceil((p[:, :, 0].min(1) - x0) / dx - 0.5), 0, nx).astype(int)
    hi_i = np.clip(np.floor((p[:, :, 0].max(1) - x0) / dx - 0.5), -1, nx - 1).astype(int)
    lo_j = np.clip(np.ceil((p[:, :, 1].min(1) - y0) / dy - 0.5), 0, ny).astype(int)
    hi_j = np.clip(np.floor((p[:, :, 1].max(1) - y0) / dy - 0.5), -1, ny - 1).astype(int)
    w, h = np.maximum(hi_i - lo_i + 1, 0), np.maximum(hi_j - lo_j + 1, 0)
    count = w * h
    keep = count > 0
    t = np.repeat(np.nonzero(keep)[0], count[keep])  # each (triangle, cell of its box)
    k = np.arange(len(t)) - np.repeat(np.cumsum(count[keep]) - count[keep], count[keep])
    i, j = lo_i[t] + k % w[t], lo_j[t] + k // w[t]
    cx, cy = x0 + (i + 0.5) * dx, y0 + (j + 0.5) * dy
    a, b, c = p[t, 0], p[t, 1], p[t, 2]
    det = (b[:, 1] - c[:, 1]) * (a[:, 0] - c[:, 0]) + (c[:, 0] - b[:, 0]) * (a[:, 1] - c[:, 1])
    ok = np.abs(det) > 0
    with np.errstate(divide="ignore", invalid="ignore"):
        l1 = ((b[:, 1] - c[:, 1]) * (cx - c[:, 0]) + (c[:, 0] - b[:, 0]) * (cy - c[:, 1])) / det
        l2 = ((c[:, 1] - a[:, 1]) * (cx - c[:, 0]) + (a[:, 0] - c[:, 0]) * (cy - c[:, 1])) / det
        l3 = 1 - l1 - l2
        inside = ok & (l1 >= -1e-9) & (l2 >= -1e-9) & (l3 >= -1e-9)
    tv = value[triangles[t[inside]]]
    out[j[inside], i[inside]] = l1[inside] * tv[:, 0] + l2[inside] * tv[:, 1] + l3[inside] * tv[:, 2]
    return out


def at(xy: np.ndarray, value: np.ndarray, triangles: np.ndarray, x: float, y: float) -> float:
    """A triangle map's value at (x, y) m (linear in the triangle holding it); nan off its copper."""
    p = xy[triangles]
    a, b, c = p[:, 0], p[:, 1], p[:, 2]
    det = (b[:, 1] - c[:, 1]) * (a[:, 0] - c[:, 0]) + (c[:, 0] - b[:, 0]) * (a[:, 1] - c[:, 1])
    with np.errstate(divide="ignore", invalid="ignore"):
        l1 = ((b[:, 1] - c[:, 1]) * (x - c[:, 0]) + (c[:, 0] - b[:, 0]) * (y - c[:, 1])) / det
        l2 = ((c[:, 1] - a[:, 1]) * (x - c[:, 0]) + (a[:, 0] - c[:, 0]) * (y - c[:, 1])) / det
        l3 = 1 - l1 - l2
        hit = np.nonzero((np.abs(det) > 0) & (l1 >= -1e-9) & (l2 >= -1e-9) & (l3 >= -1e-9))[0]
    if not len(hit):
        return float("nan")
    k = hit[-1]
    return float(l1[k] * value[triangles[k, 0]] + l2[k] * value[triangles[k, 1]] + l3[k] * value[triangles[k, 2]])


# ---------------------------------------------------------------------------- S-parameters


def touchstone(path: Path) -> tuple[np.ndarray, np.ndarray, list[dict], float]:
    """A Touchstone v1 file: (f Hz, S[f, n, n], its ports [{pin, net}], the reference impedance
    ohm). The ports from its header's HL_PORTMAP (a HyperLynx export: ``! PORT 1 (PIN V1.101,
    D1_P, S)``), else the .ports file beside it (pin only), else unnamed."""
    path = Path(path)
    n = int(re.fullmatch(r"\.s(\d+)p", path.suffix.lower()).group(1))
    nums, unit, fmt, ports, z0 = [], 1.0, "MA", {}, 50.0
    for raw in open(path, errors="replace"):
        if m := re.match(r"!\s*PORT\s+(\d+)\s+\(PIN\s+([^,]+),\s*([^,]+),", raw):
            ports[int(m.group(1))] = {"pin": m.group(2).strip(), "net": m.group(3).strip()}
        line = raw.split("!")[0].strip()
        if line.startswith("#"):
            tok = line[1:].upper().split()
            unit = {"HZ": 1, "KHZ": 1e3, "MHZ": 1e6, "GHZ": 1e9}.get(tok[0], 1.0)
            fmt = next((t for t in tok if t in ("RI", "MA", "DB")), "MA")
            z0 = float(tok[tok.index("R") + 1]) if "R" in tok[:-1] else z0
        elif line:
            nums += [float(t) for t in line.split()]
    if not ports and path.with_name(path.name + ".ports").exists():
        for line in path.with_name(path.name + ".ports").read_text().splitlines():
            if m := re.fullmatch(r"(\d+)\s+(\S+)", line.strip()):
                ports[int(m.group(1))] = {"pin": m.group(2), "net": ""}
    a = np.array(nums).reshape(-1, 1 + 2 * n * n)
    x, y = a[:, 1::2], a[:, 2::2]
    s = x + 1j * y if fmt == "RI" else (x if fmt == "MA" else 10 ** (x / 20)) * np.exp(1j * np.deg2rad(y))
    s = s.reshape(-1, n, n)
    return a[:, 0] * unit, (np.swapaxes(s, 1, 2) if n == 2 else s), [ports.get(k + 1, {"pin": f"port {k + 1}", "net": ""}) for k in range(n)], z0


def pair_order(ports: list[dict]) -> list[int]:
    """A 4-port pair's ports as (P, N at one end, P, N at the other): the ends by the pins' parts
    (V1.101 and V1.102 at V1), P and N by their nets (D1_P, D1_N; else the pins' order). The end of
    port 1 first."""
    if len(ports) != 4:
        raise SystemExit(f"a differential pair has 4 ports, not {len(ports)}")
    part = lambda k: ports[k]["pin"].rpartition(".")[0]
    ends = list(dict.fromkeys(part(k) for k in range(4)))
    if len(ends) != 2 or any(sum(part(k) == e for k in range(4)) != 2 for e in ends):
        raise SystemExit(f"ports {', '.join(p['pin'] for p in ports)}: not two pins at each of two ends")
    order = []
    for end in ends:
        mine = [k for k in range(4) if part(k) == end]
        p = [k for k in mine if ports[k]["net"].upper().endswith("_P")]
        n = [k for k in mine if k not in p]
        order += p + n if len(p) == 1 else mine
    return order


# --------------------------------------------------------------------------- oscilloscope


def scope(path: Path) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """An oscilloscope export (HyperLynx's CSV: .HEADER, ..NAMES, the names, .DATA, rows): (t s,
    {name: V}), each name as its pins: "VTX2.108 / VTX2.107" for a differential probe,
    "VTX2.108" for a pin's."""
    lines = Path(path).read_text(errors="replace").splitlines()
    head = next((i for i, line in enumerate(lines) if line.lower().startswith("time,")), None)
    if head is None:
        raise SystemExit(f"{path}: no 'Time,...' line naming its columns (not an oscilloscope export?)")
    names = [re.sub(r"\s*\(at (pin|die)\)", "", re.sub(r"^V V \[|\]$", "", n.strip())).strip() for n in lines[head].split(",")[1:]]
    rows = [line.split(",") for line in lines[head + 1 :] if line.strip() and not line.startswith(".")]
    a = np.array([[float(v) for v in row] for row in rows if len(row) == len(names) + 1])
    return a[:, 0], {name: a[:, k + 1] for k, name in enumerate(names)}
