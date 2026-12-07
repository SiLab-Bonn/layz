"""LVS for a flow's targets (layz.flow): the layout's nets, named by its labels, against a KiCad
schematic, into one folder.

    from layz.lvs import analysis, run

    checked = run.lvs(GDS, RESULTS / "lvs", stack=STACK, schematic=SCH)
    analysis.findings(checked, out=checked / "summary.csv")

Writes lvs.lyrdb (KLayout markers), findings.csv (kind, what; their places in markers.json), summary.json (the
counts) and job.json. A PCB is compared with its schematic by KiCad itself (its schematic
parity: the .kicad_sch next to the board, by the project's name):

    checked = run.board(PCB, RESULTS / "lvs", refill_zones=True)
    analysis.parity(checked, out=checked / "summary.csv")

which writes parity.json (KiCad's DRC report with schematic parity) and parity.csv.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path


def lvs(layout: Path, out: Path, *, stack: dict, schematic: Path) -> Path:
    """Compare ``layout`` (copper, vias and labels of ``stack``) with ``schematic`` (.kicad_sch,
    read with kicad-cli, or its .net netlist)."""
    import klayout.db as kdb

    from layz import stack as stackfile
    from layz.lvs.compare import compare, extract, schematic_netlist, write_report

    out.mkdir(parents=True, exist_ok=True)
    (out / "job.json").write_text(json.dumps({"layout": str(layout), "stack": stack, "schematic": str(schematic)}, indent=1))
    sch = schematic_netlist(Path(schematic))
    nets, labels, _ = extract(Path(layout), stackfile.load(stack))
    found, stats = compare(sch, labels)
    with open(out / "findings.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["kind", "what"])  # where: markers.json, every place of each (a finding can have several)
        w.writerows([x.kind, x.what] for x in found)
    kinds = ("open", "short", "unknown", "floating")
    summary = {"layout nets": len(nets), **stats, **{k: sum(1 for x in found if x.kind == k) for k in kinds}}
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    # each finding at its labels, with the names it involves (net names, REF.PIN): the report marks
    # them on the layout
    boxes = [{"rule": x.kind, "what": x.what, "names": sorted({text for _, _, text in x.where}), "box": [px / 1000 - 0.005, py / 1000 - 0.005, px / 1000 + 0.005, py / 1000 + 0.005]} for x in found for px, py, _ in x.where[:4]]
    (out / "markers.json").write_text(json.dumps({"on": "layout", "boxes": boxes}))
    ly = kdb.Layout()
    ly.read(str(layout))
    write_report(out / "lvs.lyrdb", ly.top_cell().name, found)
    return out


def board(pcb: Path, out: Path, *, refill_zones: bool) -> Path:
    """KiCad's schematic parity of ``pcb`` (kicad-cli pcb drc --schematic-parity): footprints,
    nets and values against the project's schematic, and the copper's unconnected items."""
    from layz import kicad, log

    cli = kicad.cli()
    if not cli:
        raise SystemExit("kicad-cli not found: run install/kicad.sh")
    if not Path(pcb).with_suffix(".kicad_sch").exists():
        from layz.flow import Skip

        raise Skip(f"no {Path(pcb).with_suffix('.kicad_sch').name} next to {pcb}: KiCad compares the board with its project's schematic, of the board's name")
    out.mkdir(parents=True, exist_ok=True)
    (out / "job.json").write_text(json.dumps({"layout": str(pcb), "refill_zones": refill_zones}, indent=1))
    report = out / "parity.json"
    if log.run("kicad-cli", [cli, "pcb", "drc", "--format", "json", "--schematic-parity", "--severity-all", "--units", "mm", "-o", str(report), *(["--refill-zones"] if refill_zones else []), str(pcb)]):
        raise SystemExit("kicad-cli pcb drc --schematic-parity failed")
    rows, boxes = parity_findings(json.loads(report.read_text()))
    with open(out / "parity.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["kind", "what"])
        w.writerows(rows)
    (out / "markers.json").write_text(json.dumps({"on": "board", "boxes": boxes}))
    return out


def parity_findings(d: dict) -> tuple[list[list[str]], list[dict]]:
    """KiCad's parity report as parity.csv's rows (each finding's kind, and what it says: the
    items it names) and the findings' places on the board (markers.json's boxes, mm, Y up; a
    finding's first item's), each named by its row's kind and text: the report's rows pick it."""
    found = [(p["type"], "; ".join(i["description"] for i in p.get("items", [])) or p["description"], p) for p in d["schematic_parity"]]
    found += [("unconnected", "; ".join(i["description"] for i in u.get("items", [])), u) for u in d["unconnected_items"]]
    boxes = [{"rule": kind, "what": what, "box": [i["pos"]["x"] - 0.05, -i["pos"]["y"] - 0.05, i["pos"]["x"] + 0.05, -i["pos"]["y"] + 0.05]} for kind, what, v in found for i in v.get("items", [])[:1] if "pos" in i]
    return [[kind, what] for kind, what, _ in found], boxes
