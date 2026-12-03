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

With the layout's schematic, a part the export numbers as the schematic no longer does (parts
renumbered since the export: its C101 the schematic's C6) takes the schematic's number: the one
schematic part whose pins meet the same chip and connector pins and the same named nets.

    python -m layz.gds2hyp.pins EXPORT.hyp LAYOUT.gds OUT.gds B.Cu=68/0:68/2 F.Cu=8/0:8/2 [--schematic SCH] [--parts]

writes OUT.gds: LAYOUT.gds with the labels added (``B.Cu=68/0:68/2``: the export's B.Cu pads are
the GDS's 68/0, their numbers go on 68/2), and OUT.gds.csv, a row per pin (written or why not).
SCH: a .kicad_sch (read with kicad-cli) or a KiCad netlist (.net). --parts: the numbers alone
("121") and each part's name ("V1") on the part-name layer (x/3), as a layout keeps them when its
pin numbers sit in a cell placed several times (label's ``parts``).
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


def renumber(pins: list[dict], schematic) -> dict[str, str]:
    """{export ref: schematic ref} for the export's parts the schematic (layz.lvs.compare.Schematic)
    has no part of that name for: the one schematic part, not otherwise used, with the same pin
    numbers whose every pin's net holds the chip and connector pins the export's does (decoupling
    islands, which KiCad names per island and the schematic joins, included) and, where the export
    names the net (not Net-(...) or EmptyNet), the same name. Pins of those parts are renamed in
    place (``renumbered_from``); a part with no single match is left as it is (said)."""
    from layz.lvs.compare import norm

    sch_refs = {ref for ref, _ in schematic.pin_net}
    by_net = collections.defaultdict(set)
    for p in pins:
        by_net[p["net"]].add(tuple(p["pin"].split(".", 1)))
    export_refs = {p["pin"].split(".", 1)[0] for p in pins}
    used = export_refs & sch_refs

    def fits(eref: str, sref: str) -> bool:
        epins = {p["pin"].split(".", 1)[1]: p["net"] for p in pins if p["pin"].split(".", 1)[0] == eref}
        spins = {num: net for (ref, num), net in schematic.pin_net.items() if ref == sref}
        if epins.keys() != spins.keys():
            return False
        for num, enet in epins.items():
            met = {x for x in by_net[enet] if x[0] != eref and x[0] in sch_refs and not x[0].startswith("C")}
            if not met <= schematic.nets[spins[num]]:
                return False
            if not enet.startswith(("Net-", "EmptyNet")) and norm(enet) != norm(spins[num]):
                return False
        return True

    mapping = {}
    for eref in sorted(export_refs - sch_refs):
        found = [sref for sref in sorted(sch_refs - used) if fits(eref, sref)]
        if len(found) == 1:
            mapping[eref] = found[0]
            used.add(found[0])
        else:
            print(f"{eref}: not in the schematic, {'no' if not found else len(found)} parts of it match: its number kept")
    for p in pins:
        ref, num = p["pin"].split(".", 1)
        if ref in mapping:
            p["renumbered_from"], p["pin"] = p["pin"], f"{mapping[ref]}.{num}"
    if mapping:
        print(f"renumbered as the schematic: {', '.join(f'{a} -> {b}' for a, b in mapping.items())}")
    return mapping


def label(hyp: Path, gds: Path, out: Path, layers: dict[str, tuple[tuple[int, int], tuple[int, int]]], schematic: Path | None = None, parts: bool = False) -> list[dict]:
    """``gds`` with each wanted pin of ``hyp`` labelled on its pad (``layers``: the export's copper
    layer -> (the GDS's pad layer, the pin-number layer)), written to ``out``; a row per pin. With
    ``schematic``, parts renumbered since the export take the schematic's numbers (renumber).

    ``parts``: the pin's number alone ("121") on its pad, and each part's name ("V1") on the
    part-name layer (the pin-number layer's datatype + 1: 68/2 -> 68/3), at the middle of its pins:
    alone where the smallest placed cell there holds all its pins and no other part's (a
    capacitor's own cell), else with a box around its pins (the chips, in one cell together). As
    layz.connectivity.part_pins reads them back: V1.121."""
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
    if schematic is not None:
        from layz.lvs.compare import schematic_netlist

        renumber(pins, schematic_netlist(Path(schematic)))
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
            text = p["pin"].split(".", 1)[1] if parts else p["pin"]
            top.shapes(targets[p["layer"]]).insert(kdb.Text(text, kdb.Trans(round(gx / dbu), round(gy / dbu))))
            p["written"] = "yes"
    if parts:
        _part_names(ly, top, [p for p in pins if p["written"] == "yes"], layers)
    ly.write(str(out))
    with open(f"{out}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, ["pin", "renumbered_from", "net", "layer", "gds_x_um", "gds_y_um", "written"], extrasaction="ignore")
        w.writeheader()
        w.writerows(pins)
    done = collections.Counter(p["written"].split(":")[0] for p in pins)
    print(f"placed by {'flipping y and ' if sign < 0 else ''}shifting ({dx:.0f}, {dy:.0f}) um ({votes} of the sampled pins on a pad centre); {done['yes']} of {len(pins)} pins labelled, in {out} (rows: {out}.csv)")
    return pins


def _part_names(ly, top, written: list[dict], layers: dict) -> None:
    """Each part's name on the part-name layer of its pins' metal (pin-number datatype + 1), alone
    in the smallest placed cell holding all its pins and no other part's, else with a box."""
    import klayout.db as kdb

    dbu = ly.dbu
    cells = []
    it = top.begin_instances_rec()
    while not it.at_end():
        box = it.inst_cell().bbox().transformed(it.trans() * it.inst_trans())
        if not box.empty():
            cells.append(box)
        it.next()
    by_part = collections.defaultdict(list)
    for p in written:
        by_part[p["pin"].split(".", 1)[0]].append(p)
    points = {ref: [kdb.Point(round(p["gds_x_um"] / dbu), round(p["gds_y_um"] / dbu)) for p in ps] for ref, ps in by_part.items()}
    for ref, ps in by_part.items():
        number = layers[ps[0]["layer"]][1]
        target = ly.layer(number[0], number[1] + 1)
        box = kdb.Box()
        for q in points[ref]:
            box += q
        centre = box.center()
        others = [q for r, qs in points.items() if r != ref for q in qs]
        own = [c for c in cells if c.contains(centre)]
        cell = min(own, key=lambda c: c.area()) if own else None
        if cell is None or not all(cell.contains(q) for q in points[ref]) or any(cell.contains(q) for q in others):
            top.shapes(target).insert(box.enlarged(round(50 / dbu)))  # a box around its pins, 50 um out
        top.shapes(target).insert(kdb.Text(ref, kdb.Trans(centre)))


def as_parts(gds: Path, out: Path, numbers: list[tuple[int, int]]) -> int:
    """A GDS labelled with REF.PIN texts on its pin-number layers (``numbers``: 68/2, 8/2) turned
    into the numbers alone and each part's name on the part-name layer (label's ``parts``);
    written to ``out``; the count of pins."""
    import klayout.db as kdb

    from layz.connectivity import PIN

    ly = kdb.Layout()
    ly.read(str(gds))
    top = ly.top_cell()
    written = []
    for number in numbers:
        li = ly.find_layer(*number)
        if li is None:
            continue
        keep = []
        for sh in list(top.shapes(li).each()):
            if sh.is_text() and PIN.fullmatch(sh.text_string.strip()):
                written.append({"pin": sh.text_string.strip(), "layer": f"{number[0]}/{number[1]}", "gds_x_um": sh.text_pos.x * ly.dbu, "gds_y_um": sh.text_pos.y * ly.dbu})
                keep.append((sh.text_string.strip().split(".", 1)[1], sh.text_pos))
                top.shapes(li).erase(sh)
        for text, at in keep:
            top.shapes(li).insert(kdb.Text(text, kdb.Trans(at)))
    _part_names(ly, top, written, {f"{n[0]}/{n[1]}": (None, n) for n in numbers})
    ly.write(str(out))
    return len(written)


def _layers(args: list[str]) -> dict[str, tuple[tuple[int, int], tuple[int, int]]]:
    out = {}
    for a in args:
        name, spec = a.split("=")
        pad, number = spec.split(":")
        out[name] = (tuple(int(v) for v in pad.split("/")), tuple(int(v) for v in number.split("/")))
    return out


if __name__ == "__main__":
    args = sys.argv[1:]
    sch = None
    parts = "--parts" in args
    if parts:
        args.remove("--parts")
    if "--schematic" in args:
        i = args.index("--schematic")
        sch = Path(args[i + 1])
        del args[i : i + 2]
    if len(args) < 4:
        raise SystemExit(__doc__)
    label(Path(args[0]), Path(args[1]), Path(args[2]), _layers(args[3:]), sch, parts)
