"""Pin numbers for a GDS, from a HyperLynx export of the same layout: each pin's ``REF.PIN`` text
(``V1.121``) put on its pad, on the pin-number layer of the pad's metal, so that layz.gds2hyp can
make the board's parts and pins from the GDS alone.

The export is HyperLynx's .hyp (KiCad's HyperLynx exporter): its ``{PADSTACK=n, ...}`` sections
name the copper layer of each pad, its ``{NET="..." (PIN X= Y= R="REF.PIN" P=n)}`` records each
pin's position (inches) and padstack. The two are placed on each other by one offset, y flipped or
not, found from where the export's pins land on the GDS's pads; every pin is then checked to lie
on a pad of its metal.

Only pins worth a label are written: those on a net (not KiCad's EmptyNet or unconnected-(...):
a pad nothing connects to). A number on several pads of one net is one pin of several pads (a
connector's supply pin, VTX2.7 on four pads): each pad gets it. A number on pads of different
nets names no single pin and is left out.

    python -m layz.gds2hyp.pins EXPORT.hyp LAYOUT.gds OUT.gds B.Cu=68/0:68/2 F.Cu=8/0:8/2

writes OUT.gds: LAYOUT.gds with the labels added (``B.Cu=68/0:68/2``: the export's B.Cu pads are
the GDS's 68/0, their numbers go on 68/2), and OUT.gds.csv, a row per pin (written or why not).
"""

from __future__ import annotations

import collections
import csv
import re
import sys
from pathlib import Path

INCH_UM = 25400.0


def export_pins(hyp: Path) -> list[dict]:
    """Every pin of a .hyp: its REF.PIN, net, position (um) and the copper layer of its pad."""
    text = Path(hyp).read_text(encoding="utf-8", errors="replace")
    layers = {int(m[1]): re.findall(r'\("([^"]+)"', m[2]) for m in re.finditer(r"\{PADSTACK=(\d+),[^\n]*\n((?:\s*\([^\n]*\n)*)", text)}
    pins = []
    for net in re.finditer(r'\{NET="([^"]*)"(.*?)\n\}', text, re.S):
        for p in re.finditer(r'\(PIN X=([-\d.eE+]+) Y=([-\d.eE+]+) R="([^"]+)" P=(\d+)', net[2]):
            pins.append({"pin": p[3], "net": net[1], "x": float(p[1]) * INCH_UM, "y": float(p[2]) * INCH_UM, "layer": (layers.get(int(p[4])) or [""])[0]})
    return pins


def placement(pins: list[dict], pads: dict[str, list[tuple[float, float]]]) -> tuple[int, float, float, int]:
    """(y sign, x offset, y offset, votes): the shift (and flip) that puts the most export pins on a
    GDS pad centre, found from up to 80 pins of each layer."""
    import numpy as np

    best = (1, 0.0, 0.0, -1)
    for sign in (1, -1):
        votes: collections.Counter = collections.Counter()
        for layer, centres in pads.items():
            q = np.array(centres)
            p = np.array([[pin["x"], sign * pin["y"]] for pin in pins if pin["layer"] == layer][:80])
            if len(q) and len(p):
                votes.update(map(tuple, np.round((q[None] - p[:, None]).reshape(-1, 2), 0)))
        if votes:
            (dx, dy), n = votes.most_common(1)[0]
            if n > best[3]:
                best = (sign, float(dx), float(dy), n)
    return best


def label(hyp: Path, gds: Path, out: Path, layers: dict[str, tuple[tuple[int, int], tuple[int, int]]]) -> list[dict]:
    """``gds`` with each wanted pin of ``hyp`` labelled on its pad (``layers``: the export's copper
    layer -> (the GDS's pad layer, the pin-number layer)), written to ``out``; a row per pin."""
    import klayout.db as kdb

    ly = kdb.Layout()
    ly.read(str(gds))
    top = ly.top_cell()
    dbu = ly.dbu
    pads, regions = {}, {}
    for name, (pad, _) in layers.items():
        li = ly.find_layer(*pad)
        r = kdb.Region(top.begin_shapes_rec(li)) if li is not None else kdb.Region()
        r.merged_semantics = False  # each pad its own shape
        regions[name] = r
        pads[name] = [(q.bbox().center().x * dbu, q.bbox().center().y * dbu) for q in r.each()]
    pins = export_pins(hyp)
    sign, dx, dy, votes = placement(pins, pads)
    nets_of = collections.defaultdict(set)  # each number's nets: one, a pin (of one or several pads)
    for p in pins:
        nets_of[p["pin"]].add(p["net"])
    targets = {name: ly.layer(*number) for name, (_, number) in layers.items()}
    for p in pins:
        gx, gy = p["x"] + dx, sign * p["y"] + dy
        p.update(gds_x_um=round(gx, 3), gds_y_um=round(gy, 3))
        if p["layer"] not in layers:
            p["written"] = f"no: its layer {p['layer']} is not mapped"
        elif p["net"].startswith(("EmptyNet", "unconnected-")):
            p["written"] = "no: on no net (an unused pad)"
        elif len(nets_of[p["pin"]]) > 1:
            p["written"] = f"no: the number is on {len(nets_of[p['pin']])} nets"
        elif not regions[p["layer"]].interacting(kdb.Region(kdb.Box(round(gx / dbu) - 1, round(gy / dbu) - 1, round(gx / dbu) + 1, round(gy / dbu) + 1))).count():
            p["written"] = "no: on no pad of its layer"
        else:
            top.shapes(targets[p["layer"]]).insert(kdb.Text(p["pin"], kdb.Trans(round(gx / dbu), round(gy / dbu))))
            p["written"] = "yes"
    ly.write(str(out))
    with open(f"{out}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, ["pin", "net", "layer", "gds_x_um", "gds_y_um", "written"], extrasaction="ignore")
        w.writeheader()
        w.writerows(pins)
    done = collections.Counter(p["written"].split(":")[0] for p in pins)
    print(f"placed by {'flipping y and ' if sign < 0 else ''}shifting ({dx:.0f}, {dy:.0f}) um ({votes} of the sampled pins on a pad centre); {done['yes']} of {len(pins)} pins labelled, in {out} (rows: {out}.csv)")
    return pins


def _layers(args: list[str]) -> dict[str, tuple[tuple[int, int], tuple[int, int]]]:
    out = {}
    for a in args:
        name, spec = a.split("=")
        pad, number = spec.split(":")
        out[name] = (tuple(int(v) for v in pad.split("/")), tuple(int(v) for v in number.split("/")))
    return out


if __name__ == "__main__":
    if len(sys.argv) < 5:
        raise SystemExit(__doc__)
    label(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), _layers(sys.argv[4:]))
