"""Checks of HyperLynx's results, read from the files its GUI writes (layz.hyperlynx.files), against
a design's limits: DC drop, current density and via current per net, eye opening, step response,
insertion and return loss, TDR. Each returns rows (dicts), prints them as a table and writes them
as CSV (layz.table); a row's ``pass`` False counts as the step's error. Nothing here knows a
design's net names: the files name them.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from layz.hyperlynx import files, plots
from layz.table import table


def connectivity(hyp: Path, *, tolerance_m: float, nets: list[str] | None, out: Path | None) -> list[dict]:
    """Pins their net's copper doesn't reach (farther than ``tolerance_m`` from it on every layer),
    per net with copper (``nets``: only these), and the copper that belongs to no net (KiCad's
    EmptyNet...). Needs no HyperLynx: it reads the board's .hyp."""
    import shapely

    from layz.hyperlynx import copper

    cu = copper.read(hyp)
    rows = []
    for net, ps in sorted(copper.pins(hyp).items()):
        if (nets is not None and net not in nets) or net not in cu:
            continue
        g = shapely.union_all([x for x in cu[net].values() if not x.is_empty])
        far = [(r, g.distance(shapely.Point(x, y)) * 25.4e-3) for r, x, y in ps]
        far = [(r, d) for r, d in far if d > tolerance_m]
        if far:
            rows.append({"net": net, "pins": len(ps), "unconnected": len(far), "which": " ".join(f"{r}({d * 1e3:.1f}mm)" for r, d in far)})
    unassigned = [n for n in cu if n.startswith("EmptyNet")]
    area = sum(g.area for n in unassigned for g in cu[n].values()) * 645.16
    return table(f"Connectivity ({Path(hyp).name}): pins farther than {tolerance_m * 1e6:.0f} um from their net's copper; {len(unassigned)} pieces of copper ({area:.1f} mm²) on no net", rows, out)


# ------------------------------------------------------------------------------------------ DC


def dc_setup(bud: Path, *, out: Path | None) -> list[dict]:
    """What a .bud sets up for DC drop: per VRM its net and voltage, its return net, how many pins
    each has, and the sinks on its net with the current they draw in all."""
    b = files.bud(bud)
    rows = []
    for v in b["vrms"]:
        sinks = [s for s in b["sinks"] if s["net"] == v["net"]]
        rows.append({"net": v["net"], "vrm_V": v["voltage"], "vrm_pins": len(v["pins"]), "return": v["ref_net"] or None, "return_pins": len(v["ref_pins"]), "sinks": len(sinks), "current_A": round(sum(s["current"] for s in sinks), 6)})
    return table(f"DC setup ({Path(bud).name}): VRMs and sinks", rows, out)


def dc_table(batch: Path, *, out: Path | None) -> list[dict]:
    """Per net of a DC drop batch (BATCH_DCDROP_<time>/), against the limits it ran with (its
    report.txt): the largest drop below the VRM (V and share) and the pin it is at, the largest
    rise of the return, the largest current density and its layer, the largest via current. A net
    whose simulation failed: why, and it fails."""
    batch = Path(batch)
    solved = {n["net"]: n for n in plots.nets(batch)}
    rows = []
    for n in files.batch(batch):
        if n["failed"]:
            rows.append({"net": n["net"], "return": None, "drop_mV": None, "drop_pct": None, "at_pin": None, "limit_pct": n["max_drop"] * 100, "return_rise_mV": None, "J_A_mm2": None, "J_layer": None, "limit_A_mm2": n["max_density"] / 1e6, "via_A": None, "limit_A": n["max_via"], "pass": False, "note": f"simulation failed: {n['failed']}"})
            continue
        s = solved[n["net"]]
        ret = [p["voltage"] for p in s["report"]["pins"] if p["net"] == s["ref"]]
        rise = (max(ret) - s["ref_source"]) if ret else None
        ok = bool(n["drop_met"] and n["density_met"] and n["via_met"])
        rows.append({"net": n["net"], "return": s["ref"], "drop_mV": round(n["drop"] * 1e3, 2), "drop_pct": round(n["drop_share"] * 100, 3), "at_pin": n["drop_pin"], "limit_pct": n["max_drop"] * 100, "return_rise_mV": round(rise * 1e3, 2) if rise is not None else None, "J_A_mm2": round(n["density"] / 1e6, 2), "J_layer": n["density_layer"], "limit_A_mm2": n["max_density"] / 1e6, "via_A": round(n["via"], 4), "limit_A": n["max_via"], "pass": ok, "note": None})
    return table(f"DC drop per net ({batch.name}): drop, HyperLynx's: a pin's supply less its return below the VRM's voltage, its share and pin; the return's largest rise; the largest current density and via current; against the limits the batch ran with", rows, out)


def worst_pins(batch: Path, *, count: int, out: Path | None) -> list[dict]:
    """The ``count`` pins farthest from their VRM's voltage in a DC drop batch: a supply pin's drop
    below it, a return pin's rise above it."""
    rows = []
    for n in plots.nets(batch):
        for p in n["report"]["pins"]:
            ref = p["net"] != n["net"]
            off = p["voltage"] - n["ref_source"] if ref else n["source"] - p["voltage"]
            rows.append({"net": p["net"], "pin": p["pin"], "side": "return" if ref else "supply", "voltage_V": round(p["voltage"], 5), "off_mV": round(off * 1e3, 2), "current_A": round(p["current"], 5)})
    rows = sorted(rows, key=lambda r: -abs(r["off_mV"]))[:count]
    return table(f"The {count} pins farthest from their VRM's voltage ({Path(batch).name})", rows, out)


def worst_vias(batch: Path, *, count: int, out: Path | None) -> list[dict]:
    """The ``count`` vias carrying the most current in a DC drop batch, where they are and the
    layers they join, against the batch's via current limit."""
    limits = {n["net"]: n["max_via"] for n in files.batch(batch)}
    rows = []
    for n in plots.nets(batch):
        metals = [plane["layer"] for plane in n["tps"]["planes"].values() if not plane["ref"]]  # top first: the report's layer 1 the first
        for v in n["report"]["vias"]:
            rows.append({"net": v["net"], "x_mm": round(v["x"] * 1e3, 3), "y_mm": round(v["y"] * 1e3, 3), "layers": " - ".join(metals[k - 1] if 0 < k <= len(metals) else str(k) for k in v["layers"]), "current_A": round(abs(v["current"]), 4), "drop_mV": round(v["drop"] * 1e3, 3) + 0.0, "limit_A": limits.get(n["net"]), "pass": bool(abs(v["current"]) <= limits.get(n["net"], np.inf))})
    rows = sorted(rows, key=lambda r: -r["current_A"])[:count]
    return table(f"The {count} vias with the most current ({Path(batch).name})", rows, out)


# ------------------------------------------------------------------------------------------ SI


def eyes(path: Path, *, min_height: float, min_width_ui: float, out: Path | None) -> list[dict]:
    """Eye height, width, rise and fall times (plots.eye) of each differential waveform of an
    oscilloscope export, at the bit rate fitted to its first (plots.unit_interval), against the
    limits (V, share of a UI)."""
    t, waves = plots.differential(path)
    ui = plots.unit_interval(t, next(iter(waves.values())))
    step = float(np.median(np.diff(t)))
    rows = []
    for name, v in waves.items():
        e = plots.eye(t, v, ui)
        height, width = e["height"], e["width"]
        rows.append({"wave": name, "height_mV": round(height * 1e3, 1), "width_ns": round(width * 1e9, 3), "width_UI": round(width / ui, 3), "rise_ps": round(e["rise"] * 1e12, 1), "fall_ps": round(e["fall"] * 1e12, 1), "pass": bool(height >= min_height and width / ui >= min_width_ui)})
    return table(f"Eyes at {1 / ui / 1e6:.2f} Mb/s, sampled every {step * 1e12:.0f} ps ({ui / step:.0f} per UI) ({Path(path).name}; limits: height >= {min_height * 1e3:.0f} mV, width >= {min_width_ui:.2f} UI)", rows, out)


def steps(path: Path, *, out: Path | None) -> list[dict]:
    """Each differential waveform's step response of an oscilloscope export (plots.step_response): its
    levels, delay to half way, 10-90 % edge, overshoot, ringback and settling to 5 %."""
    t, waves = plots.differential(path)
    rows = []
    for name, v in waves.items():
        s = plots.step_response(t, v)
        rows.append({"wave": name, "start_V": round(s["start"], 4), "end_V": round(s["end"], 4), "edge": "rising" if s["end"] > s["start"] else "falling", "delay_ns": round(s["delay"] * 1e9, 4), "t10_90_ps": round(s["edge"] * 1e12, 1), "overshoot_pct": round(s["overshoot"] * 100, 2), "ringback_pct": round(s["ringback"] * 100, 2), "settling_ns": round(s["settling"] * 1e9, 3)})
    step = float(np.median(np.diff(t)))
    return table(f"Step responses, sampled every {step * 1e12:.2f} ps ({Path(path).name})", rows, out)


# ------------------------------------------------------------------------------------- S-parameters


def sparams(paths: list[Path], *, at_hz: float, min_sdd21_db: float, max_sdd11_db: float, out: Path | None) -> list[dict]:
    """Of each 4-port S-parameter export (a pair, its ports named in its header), the mixed-mode
    insertion and return loss and mode conversion at ``at_hz`` (the frequency nearest it), whether
    it is passive (its largest singular value at any frequency at most 1), against the limits."""
    db = lambda x: round(float(20 * np.log10(abs(x) + 1e-30)), 3)
    rows = []
    for path in map(Path, paths):
        f, S, _, _ = files.touchstone(path)
        if S.shape[1] != 4:
            continue
        f, Smm, ports, _ = plots.mixed_mode(path)
        k = int(np.argmin(abs(f - at_hz)))
        sdd21, sdd11, sdd22 = db(Smm[k, 1, 0]), db(Smm[k, 0, 0]), db(Smm[k, 1, 1])
        largest = float(np.linalg.svd(S, compute_uv=False).max())
        rows.append({"pair": path.stem, "ends": plots.ends(ports), "f_MHz": round(f[k] / 1e6, 3), "SDD21_dB": sdd21, "SDD11_dB": sdd11, "SDD22_dB": sdd22, "SCD21_dB": db(Smm[k, 3, 0]), "max_singular": round(largest, 4), "pass": bool(sdd21 >= min_sdd21_db and max(sdd11, sdd22) <= max_sdd11_db)})
    return table(f"S-parameters at {at_hz / 1e6:.0f} MHz (limits: SDD21 >= {min_sdd21_db} dB, SDD11 and SDD22 <= {max_sdd11_db} dB)", rows, out)


def tdr(paths: list[Path], bud: Path, *, out: Path | None, rise_ps: float = plots.RISE_PS) -> list[dict]:
    """Per port and pair of each S-parameter export (plots.tdr_of, the speed from the .bud's
    dielectric): the reference impedance, the lowest and highest impedance on the line and how far
    along, the impedance at the far end, and the line's one-way delay."""
    er_eff = files.er(bud)
    rows = []
    for path in map(Path, paths):
        r = plots.tdr_of(path, er_eff, rise_ps)
        for label, t in r["traces"].items():
            inside = t["t"] <= 2 * r["delay_s"]  # the line itself, up to its round trip
            z, d = t["Z"][inside], t["d"][inside]
            lo, hi = int(np.argmin(z)), int(np.argmax(z))
            rows.append({"pair": path.stem, "trace": label, "Z0_ohm": t["z0"], "Z_min_ohm": round(float(z[lo]), 2), "at_min_mm": round(float(d[lo] * 1e3), 2), "Z_max_ohm": round(float(z[hi]), 2), "at_max_mm": round(float(d[hi] * 1e3), 2), "Z_end_ohm": round(float(t["Z"][-1]), 2), "delay_ns": round(r["delay_s"] * 1e9, 4)})
    return table(f"TDR ({rise_ps:.0f} ps step asked, no sharper than the data's bandwidth; er {er_eff:.2g} from the .bud)", rows, out)
