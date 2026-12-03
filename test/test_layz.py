"""layz's tests, run by `layz --doctor` (tests needing FasterCap or KiCad are skipped without them)."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from layz import cli, stack
from layz.gds2hyp import convert as gds2hyp

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "test"
# the tests' stacks, as a flow.py holds one (no stack files: layz.stack.load takes the dict)
ROUTE = {'name': 'route test, 4 copper',
 'outline': '70/0',
 'layer': [{'name': 'F.Cu', 'type': 'metal', 'thickness_um': 35, 'gds': '1/0', 'pads': True},
           {'name': 'prepreg1', 'type': 'dielectric', 'thickness_um': 100, 'er': 4.2},
           {'name': 'In1.Cu', 'type': 'metal', 'thickness_um': 18, 'gds': '2/0'},
           {'name': 'core', 'type': 'dielectric', 'thickness_um': 200, 'er': 4.5},
           {'name': 'In2.Cu', 'type': 'metal', 'thickness_um': 18, 'gds': '4/0'},
           {'name': 'prepreg2', 'type': 'dielectric', 'thickness_um': 100, 'er': 4.2},
           {'name': 'B.Cu', 'type': 'metal', 'thickness_um': 35, 'gds': '5/0'}],
 'via': [{'gds': '3/0', 'top': 'F.Cu', 'bottom': 'In1.Cu'}]}
PLATES = {'name': 'parallel plates, vacuum',
 'halo_um': 100,
 'layer': [{'name': 'TOP', 'type': 'metal', 'thickness_um': 1, 'gds': '2/0'},
           {'name': 'gap', 'type': 'dielectric', 'thickness_um': 10, 'er': 1.0},
           {'name': 'BOT', 'type': 'metal', 'thickness_um': 1, 'gds': '1/0'}]}
PLATES_DIEL = {'name': 'parallel plates, εr = 4',
 'halo_um': 100,
 'layer': [{'name': 'TOP', 'type': 'metal', 'thickness_um': 1, 'gds': '2/0'},
           {'name': 'gap', 'type': 'dielectric', 'thickness_um': 10, 'er': 4.0},
           {'name': 'BOT', 'type': 'metal', 'thickness_um': 1, 'gds': '1/0'}]}
RDL = {'name': 'Uni Bonn RDL, M2 + M3 (obelix1)',
 'outline': '70/0',
 'halo_um': 200,
 'layer': [{'name': 'TopPad',
            'type': 'metal',
            'material': 'Aluminium',
            'thickness_um': 0.5,
            'gds': '8/0',
            'pads': True,
            'zones': False},
           {'name': 'P3', 'type': 'dielectric', 'thickness_um': 5.0, 'er': 3.3, 'material': 'Polyimide'},
           {'name': 'M3', 'type': 'metal', 'material': 'Aluminium', 'thickness_um': 6.0, 'gds': '6/0'},
           {'name': 'P2+P2.5',
            'type': 'dielectric',
            'thickness_um': 12.0,
            'er': 3.3,
            'material': 'Polyimide'},
           {'name': 'M2', 'type': 'metal', 'material': 'Aluminium', 'thickness_um': 6.0, 'gds': '3/0'},
           {'name': 'P1+M1', 'type': 'dielectric', 'thickness_um': 7.0, 'er': 3.3, 'material': 'Polyimide'},
           {'name': 'ChipPad',
            'type': 'metal',
            'material': 'Aluminium',
            'thickness_um': 1.0,
            'gds': '68/0',
            'pads': True}],
 'via': [{'gds': '7/0', 'top': 'TopPad', 'bottom': 'M3'},
         {'gds': '4/0', 'top': 'M3', 'bottom': 'M2'},
         {'gds': '2/0', 'top': 'M2', 'bottom': 'ChipPad'}]}

from layz import kicad as _kicad

HAVE_PCBNEW = _kicad.python() is not None or _kicad.pcbnew_here()  # layz's own KiCad, or pcbnew here
HAVE_FASTERCAP = shutil.which("FasterCap") is not None
needs_kicad = pytest.mark.skipif(not HAVE_PCBNEW, reason="no KiCad: install/kicad.sh")
needs_fastercap = pytest.mark.skipif(not HAVE_FASTERCAP, reason="FasterCap not on PATH")


def test_cli_lists_commands(capsys):
    assert cli.main(["--help"]) == 0
    out = capsys.readouterr().out
    assert "layz --run FLOW" in out and "layz --report FLOW" in out and "layz --view FLOW [--step STEP]" in out and "layz --doctor" in out
    with pytest.raises(SystemExit) as refused:  # no other commands
        cli.main(["drc"])
    assert refused.value.code == 2


def test_stack_heights_from_order():
    p = stack.load(RDL)
    assert [l.name for l in p.copper] == ["TopPad", "M3", "M2", "ChipPad"]
    assert list(p.kicad_names().values()) == ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]
    # asiclab's z: chip pad top at 0 (here 1), M2 7..13, M3 25..31, P3 to 36 (here 37)
    assert p.thickness_um == pytest.approx(37.5)
    assert p.by_name("ChipPad").z_um == 0
    assert p.by_name("M2").z_um == pytest.approx(8)
    assert p.by_name("M3").z_um == pytest.approx(26)


def test_stack_in_kicad_names_keeps_their_order(tmp_path):
    bad = {"layer": [{"name": "B.Cu", "type": "metal", "thickness_um": 1}, {"name": "D", "type": "dielectric", "thickness_um": 1}, {"name": "F.Cu", "type": "metal", "thickness_um": 1}]}
    with pytest.raises(ValueError, match="another place"):
        stack.load(bad).kicad_names()


def test_stack_rejects_bad_stacks(tmp_path):
    bad = {"layer": [{"name": "a", "type": "metal", "thickness_um": 1}, {"name": "m", "type": "mask", "thickness_um": 1}, {"name": "b", "type": "copper", "thickness_um": 1}]}  # "copper": an older word for metal
    with pytest.raises(ValueError, match="first or last"):
        stack.load(bad)
    with pytest.raises(TypeError, match="flow"):  # no stack files: a stack is the dict a flow.py holds
        stack.load("multicb/4L-01")


def test_kicad_stackup_round_trip(tmp_path):
    p = stack.load(RDL)
    pcb = tmp_path / "s.kicad_pcb"
    pcb.write_text("(kicad_pcb\n    (setup\n" + p.kicad_stackup() + "    )\n)\n")
    back = stack.from_kicad_pcb(pcb)
    assert [(l.type, l.thickness_um, l.k) for l in back.layers] == [(l.type, pytest.approx(l.thickness_um), l.k) for l in p.layers]


@pytest.mark.parametrize("given", [ROUTE, PLATES, PLATES_DIEL, RDL], ids=["route", "plates", "plates_diel", "rdl"])
def test_every_stack(given, tmp_path):
    """Each test stack loads, is valid for KiCad, and survives the KiCad stackup round trip."""
    p = stack.load(given)
    p.kicad_names()
    pcb = tmp_path / "s.kicad_pcb"
    pcb.write_text("(kicad_pcb\n    (setup\n" + p.kicad_stackup() + "    )\n)\n")
    back = stack.from_kicad_pcb(pcb)
    assert [(l.type, round(l.thickness_um, 3), l.k) for l in back.layers] == [(l.type, round(l.thickness_um, 3), l.k) for l in p.layers]


def test_gds_to_hyp(tmp_path):
    """test/route.gds (two pads, a route, a via, a plane) straight to a .hyp, no KiCad: the
    STACKUP is ROUTE's layers, in inches, with their εr and names; the nets, pins and
    devices are the GDS's labels."""
    hyp = tmp_path / "route.hyp"
    gds2hyp.hyp(TESTS / "route.gds", hyp, stack=ROUTE, refill=False, traces="none", trace_max_width=0.08)
    text = hyp.read_text()
    assert text.startswith("{VERSION=2.14}\n{UNITS=ENGLISH LENGTH}\n")
    rows = re.findall(r"\((SIGNAL|DIELECTRIC) T=([\d.e-]+) .*?C=([\d.e-]+) L=\"([^\"]+)\"", text.split("{STACKUP", 1)[1].split("}", 1)[0])
    layers = [l for l in stack.load(ROUTE).layers if l.type in ("metal", "dielectric")]
    assert [r[0] for r in rows] == ["SIGNAL" if l.type == "metal" else "DIELECTRIC" for l in layers]
    assert [float(r[1]) * 25400 for r in rows] == pytest.approx([l.thickness_um for l in layers], rel=1e-4)
    assert [float(r[2]) for r in rows if r[0] == "DIELECTRIC"] == [l.er for l in layers if l.type == "dielectric"]
    assert [r[3] for r in rows] == [l.name for l in layers]
    assert re.findall(r'\{NET="([^"]+)"', text) == ["GND", "SIG"]
    sig = text.split('{NET="SIG"')[1]
    assert re.findall(r'R="([^"]+)"', sig) == ["U1.1", "U2.1"] and sig.count("{POLYGON") == 1  # pads and route merged into one pour
    assert text.count("(VIA ") == 1 and text.count('(? REF="') == 2


def test_gds_conversions_and_unlabelled_nets(tmp_path):
    """KiCad's board needs a label on every net; HyperLynx's names unlabelled copper itself."""
    from klayout import db

    from layz.gds2pcb import convert as gds2pcb

    ly = db.Layout()
    ly.read(str(TESTS / "route.gds"))
    ly.clear_layer(ly.find_layer(1, 1))  # the route's label
    ly.write(str(tmp_path / "bare.gds"))
    with pytest.raises(SystemExit, match="net without a label"):
        gds2pcb.convert(tmp_path / "bare.gds", tmp_path / "b.kicad_pcb", stack=ROUTE, scale_mm_per_um=1.0, drill_shrink_um=10.0, flip_y=True)
    gds2hyp.hyp(tmp_path / "bare.gds", tmp_path / "b.hyp", stack=ROUTE, refill=False, traces="none", trace_max_width=0.08)
    assert '{NET="EmptyNet0"' in (tmp_path / "b.hyp").read_text()  # the route, unlabelled: named as KiCad would


@needs_fastercap
def test_pex_and_field_api(tmp_path):
    """The flow API: run.capacitance -> analysis -> plots, then field.run on its charges."""
    from layz.field import run as field
    from layz.pex import analysis, plots
    from layz.pex import run as pex

    caps = pex.capacitance(TESTS / "plates.gds", tmp_path / "pex", stack=PLATES, cell=None, names={"TOP": ("TOP", 500.0, 500.0), "BOT": ("BOT", 500.0, 500.0)}, nets=None, split_nets=False, solver="fastercap", tolerance=0.01, mesh=0.5, d_coeff=0.5, galerkin=False, amax=None, delaunay_b=0.5, charges=True, stl=False, refill=False)
    rows = analysis.coupling(caps, max_coupling_fF=1000.0, out=caps / "coupling.csv")
    assert rows[0]["mutual_fF"] == pytest.approx(918.8, rel=0.02) and rows[0]["pass"]
    assert (caps / "coupling.csv").exists() and len(analysis.totals(caps, out=None)) == 2
    assert [p.name for p in plots.matrix(caps, caps)] == ["capacitance_matrix.json", "capacitance_matrix.svg", "capacitance_matrix.pdf"]
    top = next(n for n in analysis.matrix(caps)[0] if n.startswith("TOP"))
    field.field(caps, voltages={top: 1.0}, plane="y=500", window=(400.0, 1100.0, -5.0, 20.0), res=40, seeds=5, points=2000, box=None, z_stretch=None, threads=2, probes=[])
    assert all((caps / f"section_y500_window{suffix}").exists() for suffix in (".json", ".svg", ".pdf", ".vtk"))


def test_drc_and_lvs_api(tmp_path):
    """The flow API of the checks: drc on the RDL kit, lvs of test/route.gds against a netlist."""
    from layz.lvs import analysis as lvs_analysis
    from layz.lvs import run as lvs

    net = tmp_path / "route.net"
    net.write_text('(export (nets (net (code "1") (name "SIG") (node (ref "U1") (pin "1")) (node (ref "U2") (pin "1"))) (net (code "2") (name "GND"))))')
    checked = lvs.lvs(TESTS / "route.gds", tmp_path / "lvs", stack=ROUTE, schematic=net)
    rows = {r["check"]: r for r in lvs_analysis.findings(checked, out=checked / "summary.csv")}
    assert all(rows[k]["pass"] for k in ("open", "short", "unknown", "floating")) and (checked / "lvs.lyrdb").exists()
    if shutil.which("gdscheck") or (Path.home() / ".cargo/bin/gdscheck").exists():
        from layz.drc import analysis as drc_analysis
        from layz.drc import run as drc

        done = drc.drc(TESTS / "route.gds", tmp_path / "drc", kit="bonnrdl", suite="geometry", topcell=None, tile=20000.0)
        assert (done / "drc.lyrdb").exists() and drc_analysis.violations(done, max_violations=0, out=None)


@needs_kicad
def test_kicad_board_model(tmp_path):
    """The 10 mm PCB plate board becomes the validated 3-D model (3788 triangles, 1888 copper);
    solved at 1 % it gives 21.54 pF (9 min on 18 threads, so not repeated here)."""
    import argparse

    from layz.pex import run as pex
    from layz.pex import solve

    out = tmp_path / "run"
    layout, top, board_stack = pex._board(TESTS / "pcb_plates.kicad_pcb", refill=True)
    solve.run_flow(argparse.Namespace(split_nets=False, nets=None, solver="fastercap", amax=None, delaunay_b=0.5, tolerance=0.01, mesh=0.5, d_coeff=0.5, galerkin=False, charges=False, stl=False, list=False, dry_run=True, verbose=False), layout, top, board_stack, out)
    geo = list(out.glob("m*.geo"))
    count = lambda files: sum(f.read_text().count("\nT ") for f in files)
    assert count(geo) == 3788
    assert count([f for f in geo if "net=" in f.name]) == 1888


# ------------------------------------------------------------------ pours -> traces (layz.gds2hyp.traces)


def _l_route(w=0.04, pad=0.3):
    """An L-shaped 40 µm strip (2 mm then 1 mm) with a square pad at its start (mm)."""
    from shapely.geometry import LineString, box
    from shapely.ops import unary_union

    strip = LineString([(0, 0), (2, 0), (2, 1)]).buffer(w / 2, cap_style="flat", join_style="mitre")
    return unary_union([strip, box(-pad / 2, -pad / 2, pad / 2, pad / 2)])


def test_traces_l_route_with_pad():
    from shapely.geometry import Point

    from layz.gds2hyp.traces import split_route

    segs, keep = split_route(_l_route(), [Point(0, 0)])
    length = sum(((s.x2 - s.x1) ** 2 + (s.y2 - s.y1) ** 2) ** 0.5 for s in segs)
    assert all(abs(s.width - 0.04) < 0.002 for s in segs)
    assert abs(length - 3.0) < 0.1  # runs into the pad's pin, to the strip's end
    assert keep == []  # the pad holds the pin: its padstack models it
    ends = {(round(s.x1, 3), round(s.y1, 3)) for s in segs} | {(round(s.x2, 3), round(s.y2, 3)) for s in segs}
    assert (0.0, 0.0) in ends  # reaches the pin


def test_traces_leave_planes_alone():
    from shapely.geometry import box

    from layz.gds2hyp.traces import split_route

    assert split_route(box(0, 0, 5, 3)) is None  # a plane is not a route


def test_hyp_traces_pass_converts_signal_keeps_supply():
    from layz.gds2hyp.convert import add_traces

    def poly(pid, pts):
        lines = [f'  {{POLYGON T=POUR L="In1.Cu" ID={pid} X={pts[0][0]:.6f} Y={pts[0][1]:.6f}\n']
        lines += [f"    (LINE X={x:.6f} Y={y:.6f})\n" for x, y in pts + [pts[0]]]
        return "".join(lines) + "  }\n"

    inch = 1 / 25.4
    strip = [(0, 0), (4 * inch, 0), (4 * inch, 0.04 * inch), (0, 0.04 * inch)]  # 4 mm x 40 µm
    plane = [(0, 1 * inch), (4 * inch, 1 * inch), (4 * inch, 2 * inch), (0, 2 * inch)]
    hyp = f'{{VERSION=2.14}}\n{{UNITS=ENGLISH LENGTH}}\n\n{{NET="SIG"\n  (PIN X=0.000000 Y=0.000787 R="U1.1" P=0)\n  (PIN X={4 * inch:.6f} Y=0.000787 R="U2.1" P=0)\n' + poly(1, strip) + '}\n\n{NET="VDD"\n  (PIN X=0.01 Y=0.05 R="U1.2" P=0)\n  (PIN X=0.1 Y=0.05 R="U2.2" P=0)\n' + poly(2, plane) + "}\n\n"
    out, report = add_traces(hyp)
    sig = out.split('{NET="SIG"')[1].split("}\n\n")[0]
    vdd = out.split('{NET="VDD"')[1]
    assert [r[0] for r in report] == ["SIG"]
    assert "(SEG" in sig and "{POLYGON" not in sig
    assert "{POLYGON" in vdd and "(SEG" not in vdd
    assert abs(report[0][2] - 4.0) < 0.05 and abs(report[0][3] - 0.04) < 0.002  # mm
    assert add_traces(hyp, "none")[0] == hyp


# ----------------------------------------------------------------- layz.lvs


def test_lvs_finds_open_short_unknown(tmp_path):
    import klayout.db as kdb

    from layz.lvs import compare as lvs

    small = {"name": "t", "layer": [{"name": "M3", "type": "metal", "thickness_um": 1, "gds": "6/0"}, {"name": "D", "type": "dielectric", "thickness_um": 5}, {"name": "M2", "type": "metal", "thickness_um": 1, "gds": "3/0"}], "via": [{"gds": "4/0", "top": "M3", "bottom": "M2"}]}
    (tmp_path / "sch.net").write_text('(export (nets (net (code "1") (name "/A") (node (ref "U1") (pin "1")) (node (ref "U2") (pin "1"))) (net (code "2") (name "/B") (node (ref "U1") (pin "2")) (node (ref "U2") (pin "2"))) (net (code "3") (name "/C") (node (ref "U1") (pin "3"))) (net (code "4") (name "/D") (node (ref "U2") (pin "3")))))')
    ly = kdb.Layout()
    ly.dbu = 0.001
    top = ly.create_cell("TOP")
    m3, m2, v, l3 = (ly.layer(*ld) for ld in ((6, 0), (3, 0), (4, 0), (6, 1)))  # 6/1: M3's pin layer
    um = lambda *a: kdb.Box(*[int(x * 1000) for x in a])
    top.shapes(m3).insert(um(0, 0, 100, 10))
    top.shapes(v).insert(um(95, 0, 100, 10))
    top.shapes(m2).insert(um(95, 0, 200, 10))  # A: across the via
    top.shapes(l3).insert(kdb.Text("U1.1", kdb.Trans(5000, 5000)))
    top.shapes(m2).insert(kdb.Text("U2.1", kdb.Trans(195000, 5000)))  # text on a drawing layer
    top.shapes(m3).insert(um(0, 30, 90, 40))
    top.shapes(m3).insert(um(110, 30, 200, 40))  # B: open
    top.shapes(l3).insert(kdb.Text("U1.2", kdb.Trans(5000, 35000)))
    top.shapes(l3).insert(kdb.Text("U2.2", kdb.Trans(195000, 35000)))
    top.shapes(m3).insert(um(0, 60, 200, 70))  # C and D: short
    top.shapes(l3).insert(kdb.Text("C", kdb.Trans(5000, 65000)))
    top.shapes(l3).insert(kdb.Text("/D", kdb.Trans(195000, 65000)))
    top.shapes(l3).insert(kdb.Text("NOPE", kdb.Trans(100000, 5000)))
    ly.write(str(tmp_path / "t.gds"))
    from layz.lvs import run as lvs_run

    checked = lvs_run.lvs(tmp_path / "t.gds", tmp_path / "lvs", stack=small, schematic=tmp_path / "sch.net")
    assert (checked / "lvs.lyrdb").exists()
    nets, labels, _ = lvs.extract(tmp_path / "t.gds", stack.load(small))
    findings, stats = lvs.compare(lvs.read_netlist((tmp_path / "sch.net").read_text()), labels)
    kinds = sorted(f.kind for f in findings)
    assert kinds == ["open", "short", "unknown"]
    assert "/B" in next(f.what for f in findings if f.kind == "open")
    assert stats["checked nets"] == 4
    assert (tmp_path / "lvs" / "lvs.lyrdb").read_text().count("<item>") == 5


# ------------------------------------------------------------------ HyperLynx (no HyperLynx needed)


def test_hyperlynx_overlay(tmp_path, monkeypatch):
    from layz.hyperlynx import setup

    sdd = tmp_path / "install" / "SDD_HOME"
    (sdd / "Scripting" / "bin").mkdir(parents=True)
    (sdd / "Scripting" / "bin" / "pythonHL").write_text("#!/bin/sh\n")
    (sdd / "hyperlynx").mkdir()
    for f in ("Bsw.pak", "Bsw.alg", "bswConsole", "hyperlynx.so"):
        (sdd / "hyperlynx" / f).write_text(f)
    (sdd / "hyperlynx" / "Bsw.pak").chmod(0o444)
    monkeypatch.setenv("LAYZ_HYPERLYNX_HOME", str(sdd))
    monkeypatch.setenv("LAYZ_HYPERLYNX_OVERLAY", str(tmp_path / "ov"))
    monkeypatch.setenv("MGLS_LICENSE_FILE", "1@server")
    install, overlay, env = setup.prepare(quiet=True)
    assert (overlay / "Scripting").is_symlink()
    hl = overlay / "hyperlynx"
    assert hl.is_dir() and not hl.is_symlink()
    assert (hl / "bswConsole").is_symlink() and not (hl / "Bsw.pak").is_symlink()
    (hl / "Bsw.pak").write_text("written by BoardSim")  # writable copy, install untouched
    assert (sdd / "hyperlynx" / "Bsw.pak").read_text() == "Bsw.pak"
    assert env["HYP_HOME"].startswith(str(hl)) and env["MGLS_LICENSE_FILE"] == "1@server"
    assert setup.prepare(quiet=True)[1] == overlay  # second call reuses it


def _hyperlynx_runs(tmp_path):
    """Small synthetic run folders of each kind, as the runners write them."""
    import json

    import numpy as np

    dc = tmp_path / "dc"
    dc.mkdir()
    (dc / "job.json").write_text(json.dumps({"kind": "dc"}))
    (dc / "vrms.json").write_text(json.dumps([{"voltage": 3.0, "power_net": "/V", "power_pins": ["U1.1"], "ref_net": "/G", "ref_pins": ["U1.2"]}]))
    (dc / "summary.json").write_text(json.dumps({"nets": ["/V"], "max_current_density": {"value": 1.0, "layer": "F.Cu", "at": [0, 0]}}))
    (dc / "board").mkdir()
    # its board: one copper layer, the supply's pour under the loss map's two rows, a pin at each end
    (dc / "board" / "b.hyp").write_text('{STACKUP\n  (SIGNAL T=0.001 P=0 C=1.724e-08 L="F.Cu" M=COPPER)\n}\n{PADSTACK=0\n  ("F.Cu", 1, 0.01, 0.01, 0)\n}\n{NET="/V"\n  {POLYGON T=POUR L="F.Cu" ID=1 X=0 Y=0.01\n    (LINE X=0 Y=0.01)\n    (LINE X=0.4 Y=0.01)\n    (LINE X=0.4 Y=0.03)\n    (LINE X=0 Y=0.03)\n  }\n  (PIN X=0.0 Y=0.01 R="U1.1" P=0)\n  (PIN X=0.39 Y=0.01 R="U2.1" P=0)\n}\n')
    (dc / "ports.csv").write_text("pin,net,x,y,type,current_A,voltage_V\nU1.1,/V,0,0,0,-1.0,3.0\nU2.1,/V,0.01,0,1,1.0,2.9\nU1.2,/G,0,0.001,0,1.0,0.0\nU2.2,/G,0.01,0.001,1,-1.0,0.05\n")
    (dc / "vias.csv").write_text("net,type,layer1,layer2,x1,y1,x2,y2,current_A,drop_V\n/V,0,A,B,0.005,0,0.005,0,1.0,1e-6\n/G,0,A,B,0.005,0.001,0.005,0.001,1.0,1e-6\n")
    grid = "\n".join(f"Row {r}:," + ",".join("1e-4" if 1 <= r <= 2 else "" for _ in range(10)) for r in range(4))
    (dc / "Thermal__V.txt").write_text('Net = "/V", 3\nLayerCount = 1\nLayer: 0, "F.Cu", 0, 0.001\nX_offset = 0\nY_offset = 0\nDx = 0.04\nDy = 0.01\nN_x = 10\nN_y = 4\nLayer = 0\n' + grid + "\n")
    si = tmp_path / "eye"
    si.mkdir()
    t = np.arange(0, 400e-9, 50e-12)
    bits = np.random.default_rng(1).integers(0, 2, 64)
    v = np.where(bits[(t // 6.25e-9).astype(int) % 64], 0.4, -0.4)
    (si / "rx.csv").write_text("Time,V\n" + "\n".join(f"{a:.6e},{b:.4f}" for a, b in zip(t, v)))
    (si / "job.json").write_text(json.dumps({"kind": "si"}))
    (si / "si.json").write_text(json.dumps({"mode": "eye", "lossy": True, "jitter": {}, "waves": [{"name": "V(U2-1,U2-2)", "file": "rx.csv"}]}))
    xt = tmp_path / "crosstalk"  # the same pair held low while a neighbour switches
    xt.mkdir()
    (xt / "agg.csv").write_text("Time,V\n" + "\n".join(f"{a:.6e},{b:.4f}" for a, b in zip(t, 3.3 * bits[(t // 6.25e-9).astype(int) % 64])))
    (xt / "rx.csv").write_text("Time,V\n" + "\n".join(f"{a:.6e},{b:.5f}" for a, b in zip(t, 0.01 * np.sin(2 * np.pi * 80e6 * t))))
    (xt / "si.json").write_text(json.dumps({"mode": "standard", "lossy": True, "jitter": {}, "driver_states": {"U1.1": "low"}, "aggressors": [{"driver": "U3.1", "receivers": ["U4.1"]}], "waves": [{"name": "V(U3-1)", "file": "agg.csv"}, {"name": "V(U2-1,U2-2)", "file": "rx.csv"}]}))
    sp = tmp_path / "sp"
    sp.mkdir()
    (sp / "job.json").write_text(json.dumps({"kind": "sparam"}))
    (sp / "sparam.json").write_text(json.dumps({"pins": ["A", "B"], "lossy": True, "file": "sparams.s2p"}))
    (sp / "sparams.s2p").write_text("# HZ S RI R 50\n1e6 0.1 0 0.9 0 0.9 0 0.1 0\n1e9 0.3 0 0.7 0 0.7 0 0.3 0\n")
    return dc, si, sp


def test_hyperlynx_touchstone_and_plots(tmp_path):
    """Every HyperLynx figure from the synthetic runs: each a spec (.json) with its page's drawing
    (.svg) and its print's (.pdf), under the stems the flows and the report know."""
    import numpy as np

    from layz import figures
    from layz.hyperlynx import plots
    from layz.visual import Figure, Plot
    from layz.visual.palette import Ramp

    dc, si, sp = _hyperlynx_runs(tmp_path)
    f, S = plots.read_touchstone(sp / "sparams.s2p")
    assert f.tolist() == [1e6, 1e9] and np.isclose(S[0, 1, 0], 0.9) and np.isclose(S[1, 0, 0], 0.3)
    out = tmp_path / "plots"
    paths = plots.plot_dc(dc, out) + plots.plot_si([si, tmp_path / "crosstalk"], out, at=None, skip_ui=4, centre_window=0.05, edge_levels=(0.2, 0.8), settle=0.1, name="D1") + plots.plot_sparam(sp, out, name="D1") + plots.plot_tdr(sp, out, rise_ps=50.0, er_eff=4.0, name="D1")
    stems = ["dc_pin_voltage", "dc_via_current__supply", "dc_via_current__return", "dc_loss_map", "dc_current_density", "dc_voltage_drop", "eye__D1", "crosstalk__D1", "waveforms__D1", "sparams__D1", "tdr__D1"]
    assert [p.name for p in paths] == [f"{stem}{suffix}" for stem in stems for suffix in (".json", ".svg", ".pdf")]
    assert all(p.stat().st_size > 0 for p in paths) and not list(out.glob("*.png")) and not list(out.glob("*.plot.json"))
    spec = {stem: figures.read(out / f"{stem}.json") for stem in stems}
    assert all(s.name == stem for stem, s in spec.items())
    pins = spec["dc_pin_voltage"]  # supply over return: each pin where it is, coloured by its voltage (SI units)
    assert isinstance(pins, Figure) and pins.share_x and [p.points[0].values for p in pins.panels] == [[3.0, 2.9], [0.0, 0.05]] and pins.panels[0].x_label == "x (m)"
    via = spec["dc_via_current__supply"]  # a side to a plot (a page's selector switches them), on the board's copper, blue to red
    assert isinstance(via, Plot) and via.board and via.points[0].log and via.points[0].value_label == "Via current (A)" and via.points[0].ramp is Ramp.BLUE_RED
    assert via.shapes and all(shape.outline for shape in via.shapes) and spec["dc_via_current__return"].shapes == via.shapes  # one picture of the board for both
    for stem in ("dc_loss_map", "dc_current_density", "dc_voltage_drop"):  # one side, one net, one layer: a map, the board from above
        m = spec[stem]
        assert isinstance(m, Plot) and m.equal and m.board and (m.x_label, m.y_label) == ("x (m)", "y (m)") and m.title.endswith(", supply") and m.heatmap is None
        (h,) = m.maps
        assert h.keys == ["net /V", "layer F.Cu"] and len(h.z) == 4 and len(h.z[0]) == 10 and h.x[-1] == pytest.approx(0.4 * 25.4e-3) and h.y[-1] == pytest.approx(0.04 * 25.4e-3)
        # the map inside the copper's outline (the pour with a pad at each end: one ring), every cell under or beside it filled
        (ring,) = h.outline
        assert len(ring) >= 4 and min(y for _, y in ring) == pytest.approx(0.005 * 25.4e-3) and max(y for _, y in ring) == pytest.approx(0.03 * 25.4e-3) and max(x for x, _ in ring) == pytest.approx(0.4 * 25.4e-3)
        assert all(value is not None for row in h.z for value in row)
    # the drop and the current density blue (low) to red (high) behind a linear/log switch; the loss by decade in the density colours
    assert all(spec[s].maps[0].ramp is Ramp.BLUE_RED and spec[s].scales and not spec[s].maps[0].log for s in ("dc_current_density", "dc_voltage_drop"))
    assert spec["dc_loss_map"].maps[0].log and spec["dc_loss_map"].maps[0].ramp is Ramp.BLUE_RED and not spec["dc_loss_map"].scales
    assert spec["dc_current_density"].maps[0].label == "Current density (A/mm²)" and not spec["dc_current_density"].shapes  # no rings: one frame with the other maps
    assert spec["dc_current_density"].maps[0].z[0] == spec["dc_current_density"].maps[0].z[1]  # the row under the pour's edge without a value: its neighbour's
    eye = spec["eye__D1"]  # two-UI windows of the wave as clear traces (Plot.traces), each coloured by how common its path is; the opening outlined and measured
    tr = eye.traces
    assert isinstance(eye, Plot) and eye.heatmap is None and tr is not None and tr.label == "Path density" and len(tr.y) > 10 and all(len(row) == len(tr.x) for row in tr.y)
    assert tr.x[0] == 0 and abs(tr.x[-1] - 12.5e-9) < 1e-15 and all(0.0 <= w <= 1.0 for w in tr.weight) and len(eye.shapes[0].x) == 6 and "mV" in eye.notes[0].text
    xt = spec["crosstalk__D1"]  # the aggressor over the victim's noise
    assert [p.y_label for p in xt.panels] == ["Aggressor (V)", "Victim noise (V)"] and list(xt.panels[0].series) == ["aggressor U3.1"] and "20 mV p-p" in xt.panels[1].title
    assert spec["waveforms__D1"].panels[0].x_label == "Time (s)" and spec["sparams__D1"].x_log and next(iter(spec["sparams__D1"].series)).startswith("S11")
    tdr = spec["tdr__D1"]  # impedance, reflection, voltage over one time axis, distance along the top
    assert [p.y_label for p in tdr.panels] == ["Impedance (Ω)", "Reflection coefficient", "TDR voltage (V)"] and tdr.panels[0].x2.label == "Distance (m)" and abs(tdr.panels[0].x2.scale - 2.998e8 / 2 / 2) < 1
    assert tdr.switched and all(p.x2 is not None and p.x2.label == "Distance (m)" for p in tdr.panels)  # a page shows one at a time, each with its distance


def test_figures_write_and_read(tmp_path):
    """A spec's three files; its JSON reads back as the spec, a value that is none as null."""
    import json

    from layz import figures
    from layz.visual import Heatmap, Plot

    spec = Plot(name="drop", title="Drop along the rail", x_label="Distance (m)", y_label="Drop (V)", x=[0.0, 0.01, 0.02], series={"/3V_1": [0.0, float("nan"), 0.2]}, heatmap=Heatmap(x=[0.0, 0.01, 0.02], y=[0.0, 1.0], z=[[1.0, float("nan")]], label="Loss (W)"))
    paths = figures.write(spec, tmp_path / "sub" / "section_y12.5_edge")  # a stem may hold a dot
    assert [p.name for p in paths] == ["section_y12.5_edge.json", "section_y12.5_edge.svg", "section_y12.5_edge.pdf"] and paths[2].read_bytes().startswith(b"%PDF")
    assert json.loads(paths[0].read_text())["series"] == {"/3V_1": [0.0, None, 0.2]} and "NaN" not in paths[0].read_text()
    back = figures.read(paths[0])
    assert isinstance(back, Plot) and back.title == spec.title and back.heatmap.z == [[1.0, None]]
    assert figures.is_spec(paths[0]) and paths[1].read_text().startswith("<svg") and "<script" not in paths[1].read_text()
    (tmp_path / "job.json").write_text(json.dumps({"kind": "dc", "name": "x"}))
    assert not figures.is_spec(tmp_path / "job.json") and not figures.is_spec(paths[1])
    import numpy as np

    scalars = Plot(name="np", title="", x_label="x (m)", y_label="y (m)", x=[np.float64(0.0), np.float64(1.0)], series={"a": [np.int64(1), np.float32(2.0)]}, equal=np.bool_(True))
    assert json.loads(figures.write(scalars, tmp_path / "np")[0].read_text())["equal"] is True  # numpy's scalars: plain numbers in the JSON


def test_pex_matrix_plot(tmp_path):
    """The capacitance matrix of a run folder (no solver: its CSV written here) as a map, in farads,
    the first conductor's row on top, each cell's value written in it."""
    from layz import figures
    from layz.pex import plots

    (tmp_path / "maxwell_matrix_fF.csv").write_text(",TOP,BOT,GUARD\nTOP,950,-900,-20\nBOT,-900,940,-10\nGUARD,-20,-10,0\n")
    paths = plots.matrix(tmp_path, tmp_path / "out")
    assert [p.name for p in paths] == ["capacitance_matrix.json", "capacitance_matrix.svg", "capacitance_matrix.pdf"]
    spec = figures.read(paths[0])
    assert spec.x_labels == ["TOP", "BOT", "GUARD"] and spec.y_labels == ["GUARD", "BOT", "TOP"] and spec.heatmap.annotate and spec.heatmap.log and spec.heatmap.label == "Capacitance (F)"
    assert spec.heatmap.z[2][:2] == pytest.approx([950e-15, 900e-15]) and spec.heatmap.z[0][2] is None  # TOP's row on top; no capacitance: an empty cell


def test_field_cross_section_figure(tmp_path):
    """A cross-section's figure from panels and charges made here (no solver): the potential over
    |E|, each conductor's section outlined and named over them, the dielectric's interface dashed."""
    import numpy as np

    from layz import figures
    from layz.field import compute

    def box(x0, x1, y0, y1, z0, z1):
        c = np.array([[x, y, z] for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)], float)
        faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
        return [[c[a], c[b], c[d]] for a, b, d, _ in faces] + [[c[a], c[d], c[e]] for a, _, d, e in faces]

    top, bot = box(0, 100, 0, 100, 10, 12), box(0, 100, 0, 100, 0, 2)
    slab = [[[-50, -50, 6], [150, -50, 6], [150, 150, 6]], [[-50, -50, 6], [150, 150, 6], [-50, 150, 6]]]
    tris = np.array(top + bot + slab, float)
    sig = np.array([1e-9] * len(top) + [-1e-9] * len(bot) + [0.0] * len(slab))
    owner = ["TOP"] * len(top) + ["BOT"] * len(bot) + ["diel:4:1"] * len(slab)
    compute.cross_section(tmp_path, tris, sig, owner, {"TOP": 1.0}, 1, 50.0, 1, [("window", (-100.0, 200.0, -5.0, 20.0)), ("edge", (90.0, 110.0, -1.0, 13.0))], 24, 5)
    assert all((tmp_path / f"section_y50_{tag}{suffix}").exists() for tag in ("window", "edge") for suffix in (".json", ".svg", ".pdf", ".vtk", "_seeds.vtk")) and not list(tmp_path.glob("*.png"))
    flat, edge = (figures.read(tmp_path / f"section_y50_{tag}.json") for tag in ("window", "edge"))
    assert flat.panels[0].heatmap.label == "Potential (V)" and flat.panels[1].heatmap.label.startswith("|E|") and flat.panels[1].heatmap.label.endswith("V/mm)") and flat.share_x and flat.panels[0].x_label == "x (µm)"
    named = {s.label for s in flat.panels[0].shapes if s.filled}
    assert named == {"TOP 1 V", "BOT 0 V"} and sum(1 for s in flat.panels[0].shapes if not s.filled) == 1  # the interface: one dashed line
    assert not flat.panels[0].equal and edge.panels[0].equal  # a window flatter than six to one fills its frame, another is to scale
    assert max(x for s in flat.panels[0].shapes for x in s.x) <= 200.0 + 300.0 / 23  # outlines cut to the window (half a cell past it)


def test_hyperlynx_analysis(tmp_path):
    from layz.hyperlynx import analysis

    dc, si, sp = _hyperlynx_runs(tmp_path)
    (row,) = analysis.dc_drop(dc, out=tmp_path / "dc.csv")
    assert abs(row["drop_mV"] - 100) < 1e-6 and abs(row["return_rise_mV"] - 50) < 1e-6
    assert "pass" not in row and row["current_A"] >= 0 and (tmp_path / "dc.csv").exists()
    # the copper's loss: the supply's sink 1 A at 100 mV below the VRM, the return's 1 A at 50 mV
    supply, ret, total = analysis.dc_loss(dc, out=tmp_path / "loss.csv")
    assert (supply["net"], ret["net"], total["net"]) == ("/V", "/G", "total") and ret["kind"] == "return"
    assert supply["loss_mW"] == pytest.approx(100) and ret["loss_mW"] == pytest.approx(50) and total["loss_mW"] == pytest.approx(150)
    assert total["loss_pct"] == pytest.approx(5) and supply["loss_pct"] == pytest.approx(100 / 30)
    (eye,) = analysis.eyes([si], min_height=0.2, min_width_ui=0.7, at=None, skip_ui=4, centre_window=0.05, edge_levels=(0.2, 0.8), out=tmp_path / "eyes.csv")
    assert eye["height_mV"] > 700 and eye["width_ui"] > 0.9 and eye["pass"]
    assert 0 < eye["rise_ps"] <= 50 and 0 < eye["fall_ps"] <= 50  # one 50 ps sample per edge
    assert analysis.crosstalk([si], max_noise=0.1, at=None, settle=0.1, out=None)[0]["pass"] is False  # an eye is no quiet line
    assert analysis.sparams([sp], at_hz=1e9, min_sdd21_db=-3, max_sdd11_db=-10, out=None) == []  # a 2-port: no mixed mode


def test_current_density(tmp_path):
    """J = sqrt(P / (rho t A)) from the loss export: 1e-4 W in a 1.016 x 0.254 mm cell of 25.4 um copper."""
    import numpy as np

    from layz.hyperlynx import analysis, plots

    dc, _, _ = _hyperlynx_runs(tmp_path)
    J, rho, _ = plots.current_density(dc)["F.Cu"]
    expect = (1e-4 / (1.724e-8 * 25.4e-6 * 1.016e-3 * 0.254e-3)) ** 0.5
    assert rho == 1.724e-8 and abs(np.nanmax(J) / expect - 1) < 1e-9 and np.isnan(J[0, 0])
    (row,) = analysis.current_density([dc], max_density=1e7, out=None)  # J is 3e7
    assert row["side"] == dc.name and row["layer"] == "F.Cu" and row["pass"] is False and row["over_limit_pct"] == 100
    assert abs(row["max_drop_mV_per_mm"] - rho * expect) < 1e-9


def test_copper_and_connectivity(tmp_path):
    """A pour with a void, a trace, two pins on the copper and one 2.4 mm from the trace end; EmptyNet copper."""
    from layz.hyperlynx import analysis, copper

    hyp = tmp_path / "b.hyp"
    hyp.write_text('{NET="/V"\n  {POLYGON T=POUR L="In1.Cu" ID=1 X=0 Y=0\n    (LINE X=0 Y=0)\n    (LINE X=0.4 Y=0)\n    (LINE X=0.4 Y=0.1)\n    (LINE X=0 Y=0.1)\n  }\n  {POLYVOID ID=1 X=0.1 Y=0.02\n    (LINE X=0.1 Y=0.02)\n    (LINE X=0.2 Y=0.02)\n    (LINE X=0.2 Y=0.08)\n    (LINE X=0.1 Y=0.08)\n  }\n  (SEG X1=0.4 Y1=0.05 X2=0.6 Y2=0.05 W=0.01 L="In2.Cu")\n  (PIN X=0.05 Y=0.05 R="U1.1" P=0)\n  (PIN X=0.6 Y=0.05 R="U2.1" P=0)\n  (PIN X=0.7 Y=0.05 R="U3.1" P=0)\n}\n{NET="EmptyNet1"\n  {POLYGON T=POUR L="In1.Cu" ID=2 X=1 Y=1\n    (LINE X=1 Y=1)\n    (LINE X=1.1 Y=1)\n    (LINE X=1.1 Y=1.1)\n  }\n}\n')
    cu = copper.read(hyp)
    assert abs(cu["/V"]["In1.Cu"].area - (0.04 - 0.006)) < 1e-9  # the void is cut out
    assert abs(cu["/V"]["In2.Cu"].area - (0.2 * 0.01 + 3.14159 * 0.005**2)) < 1e-6
    (row,) = analysis.connectivity(hyp, tolerance_m=25e-6, nets=None, out=None)
    assert row["net"] == "/V" and row["unconnected"] == 1 and row["which"] == "U3.1(2.4mm)"  # 0.1 in less the trace end's round cap


def test_eye_densify_and_hexagon():
    import numpy as np

    from layz.hyperlynx import plots

    t, v = plots.densify([0, 1, 2], [0, 1, 1], 0.25)
    assert t.tolist() == [0, 0.25, 0.5, 0.75, 1, 2] and v.tolist() == [0, 0.25, 0.5, 0.75, 1, 1]
    ui, rng = 1e-9, np.random.default_rng(2)
    bits = rng.integers(0, 2, 200)
    t = np.arange(0, 200 * ui, 10e-12)
    k = np.minimum((t // ui).astype(int), 199)
    edge = np.clip((t % ui) / 100e-12, 0, 1)  # 100 ps linear edges
    prev = np.roll(bits, 1)[k]
    v = (prev + (bits[k] - prev) * edge) - 0.5
    e = plots.eye(t, v, ui, skip_ui=4, centre_window=0.05, edge_levels=(0.2, 0.8))
    assert abs(e["height"] - 1) < 0.02 and e["width"] > 0.85 * ui
    assert 50e-12 < e["rise"] < 70e-12 and 50e-12 < e["fall"] < 70e-12  # 20-80 % of 100 ps
    hx = np.array(e["hexagon"])
    assert len(hx) == 6 and hx[:, 1].max() <= 0.5 + 1e-9 and hx[:, 1].min() >= -0.5 - 1e-9


def test_flow_targets(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)  # the run is recorded in ./results/
    from layz import flow as targets

    monkeypatch.setattr(targets, "INDEX", tmp_path / "runs.json")

    flow = tmp_path / "flow.py"
    flow.write_text('from layz.flow import target\nDONE = []\n\n@target\ndef first():\n    """One."""\n    DONE.append("first")\n\n@target\ndef second():\n    """Two, after first."""\n    if "first" not in DONE:\n        first()\n    (DONE.append("second"), open(__file__ + ".out", "w").write(" ".join(DONE)))\n\n@target\ndef third():\n    """Fails."""\n    raise SystemExit("broken")\n\n@target\ndef fourth():\n    """After the failure."""\n    open(__file__ + ".4", "w").write("ran")\n')
    assert targets.run(flow) == 1  # every target in order, stopping at the failing third
    assert (tmp_path / "flow.py.out").read_text() == "first second" and not (tmp_path / "flow.py.4").exists()
    assert "first, second, third, fourth" in capsys.readouterr().out
    assert cli.main(["--run", str(flow)]) == 1  # the path to the flow.py
    with pytest.raises(SystemExit):  # not its folder
        cli.main(["--run", str(tmp_path)])
    with pytest.raises(SystemExit):  # --from and --to go with --run
        cli.main(["--report", str(flow), "--to", "second"])
    assert targets.furthest(flow) == "second"  # what --view shows without --step: the last step that completed
    import json

    run = json.loads((tmp_path / "results" / "run.json").read_text())
    assert [t["status"] for t in run["targets"]] == ["ok", "ok", "failed", "pending"] and run["targets"][2]["error"] == "broken"
    page = (tmp_path / "results" / "report.html").read_text()  # the run's report, written at its end
    assert '<a href="#first">First</a>' in page and all(f"<tr><td>{name}</td>" in page for name in ("Second", "Third", "Fourth")) and '<td class="fail">failed</td><td>broken</td>' in page and '<td class="held">not run</td>' in page
    assert re.findall(r'<h2 id="([^"]+)">', page) == ["first"]  # the first step's inputs; a step that wrote no table and no figure has no section
    assert (tmp_path / "results" / "report.md").read_text().startswith(f"# {tmp_path.name}\n")
    with pytest.raises(TypeError):
        targets.target(lambda x: None)


@pytest.mark.parametrize("flow", sorted((ROOT / "designs").glob("*/flow.py")), ids=lambda p: p.parent.name)
def test_flows_call_existing_api(flow):
    """Every module.function a design's flow calls exists (a rename elsewhere breaks no flow)."""
    import ast
    import importlib

    tree = ast.parse(flow.read_text())
    modules = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("layz"):
            for a in node.names:
                try:
                    modules[a.asname or a.name] = importlib.import_module(f"{node.module}.{a.name}")
                except ImportError:
                    pass
    missing = [f"{n.value.id}.{n.attr}" for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in modules and not hasattr(modules[n.value.id], n.attr)]
    assert not missing


def test_flow_returns(tmp_path, monkeypatch):
    """setup returns where the run goes and its inputs, the board step the board: run.json has them,
    and --report finds the folder again from anywhere."""
    import json

    from layz import flow as targets

    monkeypatch.setattr(targets, "INDEX", tmp_path / "runs.json")
    out = tmp_path / "elsewhere"
    flow = tmp_path / "design" / "flow.py"
    flow.parent.mkdir()
    flow.write_text(f'from pathlib import Path\nfrom layz.flow import target\n\n@target\ndef setup():\n    return {{"results": Path({str(out)!r}), "layout": "a.gds", "stack": "bonnrdl", "schematic": "a.kicad_sch"}}\n\n@target\ndef board():\n    return {{"board": Path({str(out)!r}) / "board" / "a.hyp"}}\n')
    monkeypatch.chdir(tmp_path)
    assert targets.run(flow) == 0
    run = json.loads((out / "run.json").read_text())
    assert run["inputs"] == {"layout": "a.gds", "stack": "bonnrdl", "schematic": "a.kicad_sch"} and run["board"].endswith("board/a.hyp")
    assert (out / "run.log").exists() and not (tmp_path / "results").exists()
    monkeypatch.chdir(tmp_path / "design")
    assert targets.results_of(targets.load(flow), flow) == out.resolve()


def test_flow_skip(tmp_path, monkeypatch):
    from layz import flow as targets

    monkeypatch.setattr(targets, "INDEX", tmp_path / "runs.json")
    monkeypatch.chdir(tmp_path)
    (tmp_path / "flow.py").write_text('from layz.flow import Skip, target\n\n@target\ndef a():\n    raise Skip("no board")\n\n@target\ndef b():\n    open("b.ran", "w").write("")\n')
    assert targets.run(tmp_path / "flow.py") == 0 and (tmp_path / "b.ran").exists()


def test_tdr(tmp_path):
    """A matched 1 ns line reads 50 ohm and its delay; a short at the port reads rho -1."""
    import json

    import numpy as np

    from layz.hyperlynx import plots

    f = np.linspace(1e6, 5e9, 5000)
    for name, s11 in (("line", np.zeros_like(f)), ("short", -np.ones_like(f)), ("mismatch", np.full_like(f, 0.2))):
        run = tmp_path / name
        run.mkdir()
        s21 = np.exp(-2j * np.pi * f * 1e-9)
        with open(run / "sparams.s2p", "w") as fh:
            fh.write("# HZ S RI R 50\n")
            for k, x in enumerate(f):  # 2-port order: S11 S21 S12 S22
                fh.write(f"{x} {s11[k]} 0 {s21[k].real} {s21[k].imag} {s21[k].real} {s21[k].imag} {s11[k]} 0\n")
        (run / "sparam.json").write_text(json.dumps({"pins": ["A", "B"], "file": "sparams.s2p", "reference_impedance": 50.0}))
        r = plots.tdr(run, rise_ps=50.0, er_eff=4.0)
        tr = r["traces"]["A"]
        assert abs(r["delay_s"] - 1e-9) < 1e-11
        late = tr["t"] > 0.2e-9
        if name == "line":
            assert np.allclose(tr["Z"][late], 50.0, atol=0.5)
        elif name == "mismatch":  # rho 0.2: 75 ohm
            assert np.allclose(tr["rho"][late], 0.2, atol=0.005) and np.allclose(tr["Z"][late], 75.0, atol=1.0)
        else:  # once the edge has settled
            assert np.allclose(tr["rho"][tr["t"] > 0.5e-9], -0.999, atol=0.01)
        assert abs(tr["d"][-1] / tr["t"][-1] - 2.998e8 / 2 / 2) < 1e3  # v/2 at er 4


def test_pair_waves(tmp_path):
    """P - N of two single-ended waveforms becomes the run's differential waveform."""
    import json

    import numpy as np

    from layz.hyperlynx import plots

    t = np.linspace(0, 1e-9, 11)
    (tmp_path / "p.csv").write_text("".join(f"{a},{b}\n" for a, b in zip(t, 1 + t * 1e9)))
    (tmp_path / "n.csv").write_text("".join(f"{a},{b}\n" for a, b in zip(t, 1 - t * 1e9)))
    (tmp_path / "si.json").write_text(json.dumps({"waves": [{"name": "V(A_1-Vin_x)", "file": "p.csv"}, {"name": "V(A_2-Vin_x)", "file": "n.csv"}, {"name": "V(X,Y)", "file": "p.csv"}]}))
    (made,) = plots.pair_waves(tmp_path, {"V(A-1,A-2)": ("V(A_1-Vin_x)", "V(A_2-Vin_x)")})
    assert plots._diff_waves(tmp_path) == [made]  # the made pair, not HyperLynx's V(X,Y)
    _, v = plots.wave(tmp_path / made["file"])
    assert np.allclose(v, 2 * t * 1e9)


# ------------------------------------------------------------------ the report (layz.report)


def _run_folder(tmp_path):
    """A small run as a flow leaves it (no tool needed): test/route.gds on its stack with a
    netlist, its HyperLynx board, and a step of each kind with its tables, markers and a figure."""
    import json
    import os

    from layz import figures
    from layz.visual import Plot

    folder = tmp_path / "results" / "demo"
    (folder / "setup").mkdir(parents=True)
    net = folder / "setup" / "route.net"
    net.write_text('(export (nets (net (code "1") (name "SIG") (node (ref "U1") (pin "1")) (node (ref "U2") (pin "1"))) (net (code "2") (name "GND"))))')
    hyp = folder / "board" / "route.hyp"
    hyp.parent.mkdir()
    gds2hyp.hyp(TESTS / "route.gds", hyp, stack=ROUTE, refill=False, traces="none", trace_max_width=0.08)
    (folder / "board" / "connectivity.csv").write_text("net,pins,unconnected,which\nSIG,2,1,U2.1(0.3mm)\n")
    (folder / "drc").mkdir()  # two rules violated at one place, one of them at another too
    (folder / "drc" / "rules.csv").write_text("rule,violations\nR.width,1\nR.space,2\nR.area,0\n")
    (folder / "drc" / "violations.csv").write_text("rule,violations,pass\nR.space,2,False\nR.width,1,False\nR.area,0,True\n")
    (folder / "drc" / "markers.json").write_text(json.dumps({"on": "layout", "boxes": [{"rule": "R.space", "what": "too near", "box": [1.4, 1.1, 1.6, 1.3]}, {"rule": "R.width", "what": "too thin", "box": [1.45, 1.15, 1.55, 1.25]}, {"rule": "R.space", "what": "too near", "box": [2.5, 1.5, 2.5, 1.5]}]}))
    (folder / "lvs").mkdir()  # an open marked at two places, a short at one
    (folder / "lvs" / "summary.csv").write_text("check,count,pass\nopen,1,False\nshort,1,False\nunknown,0,True\n")
    (folder / "lvs" / "findings.csv").write_text("kind,what\nopen,SIG is split over 2 layout nets\nshort,A and B are one layout net\n")
    (folder / "lvs" / "markers.json").write_text(json.dumps({"on": "board", "boxes": [{"rule": "open", "what": "SIG is split over 2 layout nets", "names": ["SIG"], "box": [0.5, 0.5, 0.5, 0.5]}, {"rule": "open", "what": "SIG is split over 2 layout nets", "names": ["SIG"], "box": [2.5, 1.5, 2.5, 1.5]}, {"rule": "short", "what": "A and B are one layout net", "names": ["A", "B"], "box": [1.5, 0.5, 1.5, 0.5]}]}))
    power = folder / "power"
    power.mkdir()
    wide = ["net", "kind"] + [f"quantity_{k}_per_mm2" for k in range(8)] + ["pass"]
    (power / "dc_table.csv").write_text(",".join(wide) + "\n" + "\n".join(",".join([f"/3V_{row}", "supply"] + [f"{row}.{k}5" for k in range(8)] + [str(row != 1)]) for row in range(3)) + "\n")
    (power / "pin_voltages.csv").write_text("pin,current_A\n" + "\n".join(f"U1.{k},0.{k}" for k in range(1, 100)) + "\n")  # a listing: left to its file
    (power / "supply").mkdir()
    (power / "supply" / "ports.csv").write_text("pin,net\nU1.1,/V\n")  # a run's raw file: no table
    (power / "summary.json").write_text(json.dumps({"name": "not a figure", "title": 1}))
    for k, stem in enumerate(("eye__D2", "tdr__D1", "eye__D1")):  # made in this order
        figures.write(Plot(name=stem, title=f"{stem} of the demo", x_label="Time (s)", y_label="Voltage (V)", x=[0.0, 1e-9, 2e-9], series={"V": [0.0, 0.4, 0.1]}), power / stem)
        os.utime(power / f"{stem}.json", (1_700_000_000 + k, 1_700_000_000 + k))
    target = lambda name, status, seconds, error=None: {"name": name, "doc": f"The {name} step.", "status": status, "seconds": seconds, "error": error, "log": [0, 0]}
    long_error = "no waveform to pair: " + ", ".join(f"V(U{k}-1)" for k in range(40))
    run = {"flow": str(tmp_path / "designs" / "demo" / "flow.py"), "started": "2026-01-02 03:04:05", "inputs": {"layout": str(TESTS / "route.gds"), "stack": ROUTE, "schematic": str(net)}, "board": str(hyp)}
    run["targets"] = [target("setup", "ok", 0.01), target("drc", "errors", 1.5), target("lvs", "errors", 0.5), target("board", "warnings", 12.0), target("power", "errors", 123.4), target("si", "failed", 3.0, long_error), target("later", "pending", None)]
    (folder / "run.json").write_text(json.dumps(run))
    return folder


def test_report_of_a_run(tmp_path):
    """A run's report: the summary, every step with its tables and what it made, a step of several
    kinds of results a section each; one page that needs nothing else (no script, no address but
    the SVG namespace, no font named), and the same as Markdown with its figures beside it."""
    from layz.report import run as report

    folder = _run_folder(tmp_path)
    page_path = report.write(folder)
    page = page_path.read_text()
    assert page_path == folder / "report.html" and "<title>demo</title>" in page and "designs/demo/flow.py · 2026-01-02 03:04:05" in page
    assert "<script" not in page and "font-family" not in page and "@import" not in page and "<link" not in page
    assert set(re.findall(r"https?://[^\s\"'<>)]+", page)) == {"http://www.w3.org/2000/svg"}
    # the summary: each step by its title, its status, result and time; a step that did not run has no section to link
    for row in ('<a href="#drc">DRC</a></td><td class="fail">errors</td><td>3 violations in 2 of 3 rules</td><td class="n">1.5 s</td>', '<a href="#lvs">LVS</a></td><td class="fail">errors</td><td>1 open, 1 short</td>', '<a href="#power">Power</a></td><td class="fail">errors</td><td>1 of 3 checks fail</td><td class="n">123 s</td>', '<a href="#si">SI</a></td><td class="fail">failed</td><td>no waveform to pair:', '<tr><td>Later</td><td class="held">not run</td>'):
        assert row in page, row
    # power's kinds of results a section each, in KINDS' order (pin voltages, TDR, eye: their own tables beside their own figures)
    assert re.findall(r'<h([23]) id="([^"]+)">', page) == [("2", "setup"), ("2", "drc"), ("2", "lvs"), ("2", "mechanical-analysis"), ("2", "power"), ("3", "power-pin-voltages"), ("3", "power-tdr"), ("3", "power-eye"), ("2", "si")]
    step = {name: page.split(f'<h2 id="{name}">')[1].split("<h2 id=")[0] for name in ("setup", "drc", "lvs", "mechanical-analysis", "power", "si")}
    heads = {name: re.findall(r"<thead><tr>(.*?)</tr></thead>", text) for name, text in step.items()}
    columns = lambda head: [c.replace("<wbr>", "") for c in re.findall(r"<th[^>]*>(.*?)</th>", head)]
    # setup: the inputs (the run's own files named from its folder) and the layout's pins, the stack with the legend's names, the netlist
    assert [columns(h) for h in heads["setup"]] == [["input", "file"], ["layer", "type", "thickness_um", "er", "material", "drawn"], ["net", "pins"]]
    assert "<td>setup/route.net</td>" in step["setup"] and "board/route.hyp" not in step["setup"].split("<table>")[1] and "<td>F.Cu</td><td>metal</td>" in step["setup"] and "<td>Metal 4</td>" in step["setup"] and "<td>U1.1 U2.1</td>" in step["setup"]
    assert re.search(r"<td>pins</td><td>\d+ in the layout, on \d+ nets</td>", step["setup"])
    # the layout: from above and as solids behind a switch, under its layers' legend and its own pin-labels box; its layers' colours in the page
    assert 'class="layers layout"' in step["setup"] and step["setup"].count('type="radio"') == 3 and step["setup"].count('<svg class="layout"') == 3 and 'class="solid ly ly-M4"' in step["setup"]
    assert all(f".ly-{key} " in page and f"--{key}-f:" in page for key in ("M3", "M4", "V3"))
    # the checks keep their columns but the verdict (a row's colour says it: failed red, kept green); rules.csv (inside violations.csv) is not shown again
    assert [columns(h) for h in heads["drc"]] == [["rule", "violations"]] and [columns(h) for h in heads["lvs"]] == [["check", "count"], ["kind", "what"]]
    assert '<tr class="pass"><td>R.area</td><td class="n">0</td></tr>' in step["drc"] and '<tr class="pass"><td>unknown</td><td class="n">0</td></tr>' in step["lvs"]
    # DRC as every step: its rules in the tables' column at their width, the layout beside them; a rule's row picks its marks on the faded layout, the mark at the place of two rules carries both
    assert '<div class="row">' in step["drc"] and "across" not in step["drc"] and 'class="show-marks" checked> annotations' in step["drc"] and 'class="layers layout"' in step["drc"]
    assert '<tr class="fail pick pick-R-space" tabindex="0"><td>R.space</td><td class="n">2</td></tr>' in step["drc"] and '<tr class="fail pick pick-R-width" tabindex="0"><td>R.width</td><td class="n">1</td></tr>' in step["drc"]
    assert '<svg class="layout faded"' in step["drc"] and re.findall(r'<g class="(mark[^"]*)">', step["drc"]) == ["mark mark-R-space mark-R-width", "mark mark-R-space"] and ">2 rules</text>" in step["drc"] and ">R.space</text>" in step["drc"]
    assert all(f".row:has(.pick-{key}:is(:hover, :focus)) .mark-{key} {{ opacity: 1; }}" in step["drc"] for key in ("R-space", "R-width"))
    # LVS: each finding's row picks its own marks (its text their key), a kind's row all marks of the kind
    assert '<tr class="pick pick-SIG-is-split-over-2-layout-nets" tabindex="0"><td>open</td><td>SIG is split over 2 layout nets</td></tr>' in step["lvs"]
    assert '<tr class="fail pick pick-open" tabindex="0"><td>open</td><td class="n">1</td></tr>' in step["lvs"] and '<tr class="fail pick pick-short" tabindex="0"><td>short</td><td class="n">1</td></tr>' in step["lvs"]
    assert sorted(re.findall(r'<g class="(mark[^"]*)">', step["lvs"])) == ["mark mark-open mark-SIG-is-split-over-2-layout-nets"] * 2 + ["mark mark-short mark-A-and-B-are-one-layout-net"]
    # the board: its facts alone (no trace widths, via sizes or spans) and the step's own table, its drawing
    # (the board step's heading "Mechanical analysis"; its HyperLynx connectivity check left to its file)
    assert [columns(h)[0] for h in heads["mechanical-analysis"]] == ["fact"] and "<td>total thickness</td><td>506.0 µm</td>" in step["mechanical-analysis"] and step["mechanical-analysis"].count('<svg class="layout"') == 3
    # a table wider than the column stays in it, whole (its headers break at underscores); a long listing cut, its last row naming its file; a run's raw files are no tables
    assert columns(heads["power"][0]) == ["net", "kind"] + [f"quantity_{k}_per_mm2" for k in range(8)] and "quantity_<wbr>0_<wbr>per_<wbr>mm2" in step["power"]
    assert step["power"].count('<tr class="fail"><td>/3V_1</td>') == 1 and "pin_voltages.csv" in step["power"] and "<td>U1.60</td>" in step["power"] and "<td>U1.61</td>" not in step["power"]
    # its figures a section per kind, in KINDS' order: TDR, then the eyes behind a selector of their nets in their natural order
    tdr, eye = (page.split(f'<h3 id="power-{kind}">')[1].split("<h3")[0] for kind in ("tdr", "eye"))
    assert re.findall(r'aria-label="([^"]*) of the demo"', tdr) == ["tdr__D1"] and re.findall(r'aria-label="([^"]*) of the demo"', eye) == ["eye__D1", "eye__D2"]
    assert 'class="pv-0" checked> D1' in eye and 'class="pv-1"> D2' in eye and 'class="kinds"' not in eye
    # a failed step: its whole error
    assert [columns(h) for h in heads["si"]] == [["error"]] and "V(U39-1)" in step["si"]
    # the same as Markdown, its images in report/, a section a subsection
    text = (folder / "report.md").read_text()
    assert text.startswith("# demo\n") and "| [DRC](#drc) | errors | 3 violations in 2 of 3 rules | 1.5 s |" in text and "| Later | not run |" in text and "| rule | violations |\n" in text and "| R.space | 2 |\n" in text and "## Later" not in text
    assert "## Power\n" in text and "### Eye\n" in text
    images = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", text)
    assert images == ["report/layout.svg", "report/drc-findings.svg", "report/lvs-findings.svg", "report/board.svg", "report/power-tdr-tdr__D1.svg", "report/power-eye-eye__D1.svg", "report/power-eye-eye__D2.svg"] and all((folder / image).read_text().startswith("<svg") for image in images)


def test_report_titles_its_steps():
    """A step's heading: its name in words, its acronyms in capitals; its place on the page from it."""
    from layz.report import run as report

    assert [report.title(n) for n in ("power_integrity", "signal_integrity", "drc", "lvs", "sparams", "setup")] == ["Power integrity", "Signal integrity", "DRC", "LVS", "S-parameters", "Setup"]
    assert report.anchor("power_integrity") == "power-integrity"


def test_marks_carry_the_keys_their_rows_pick_them_by():
    """A check's findings as marks: those at one place one mark, which carries every rule it stands
    for and, where a table lists the findings one by one, each finding's own text; KiCad's parity
    findings are named as their table names them."""
    from layz.lvs import run as lvs_run
    from layz.report import drawing
    from layz.visual.layout import Geometry

    board = drawing.Board(Geometry({"M1": [[[(0.0, 0.0), (0.0, 10.0), (100.0, 10.0), (100.0, 0.0)]]]}, (0.0, 0.0, 100.0, 10.0)), {"M1": (0.0, 0.035)}, 1.0, {"M1": "F.Cu"})
    boxes = [{"rule": "open", "what": "A is split", "box": [12.0, 5.0, 12.0, 5.0]}, {"rule": "short", "what": "B and C are one net", "box": [12.05, 5.0, 12.05, 5.0]}, {"rule": "open", "what": "A is split", "box": [60.0, 5.0, 60.0, 5.0]}, {"rule": "open", "what": "D is split", "box": [90.0, 2.0, 91.0, 3.0]}]
    by_rule = drawing.marks(boxes, board)  # a table of rules alone
    assert [mark.keys for mark in by_rule] == [("open", "short"), ("open",), ("open",)] and [mark.rule for mark in by_rule] == ["2 rules", "open", "open"]
    by_finding = drawing.marks(boxes, board, listed={"A is split", "B and C are one net"})  # and a table of the findings it lists
    assert [mark.keys for mark in by_finding] == [("open", "short", "A is split", "B and C are one net"), ("open", "A is split"), ("open",)]
    assert by_finding[1].names() == ("open", "A-is-split")  # as the classes a row and a mark share
    page, file, keys = drawing.marked(boxes, board, listed={"A is split"})
    assert keys == ("open", "short", "A is split") and 'class="mark mark-open mark-short mark-A-is-split"' in page and ".row:has(.pick-A-is-split:is(:hover, :focus)) .mark-A-is-split" in page and file.startswith("<svg")
    kicad = {"schematic_parity": [{"type": "net_conflict", "description": "Pad net differs", "items": [{"description": "Pad 102 [GND] of iVTX1 on F.Cu", "pos": {"x": 549.75, "y": 218.7}}]}, {"type": "missing_footprint", "description": "Missing footprint R9", "items": []}], "unconnected_items": [{"description": "Missing connection", "items": [{"description": "Zone [GND] on B.Cu", "pos": {"x": 121.4, "y": 208.2}}, {"description": "Pad 12 [GND] of J1 on B.Cu", "pos": {"x": 130.0, "y": 208.2}}]}]}
    rows, places = lvs_run.parity_findings(kicad)
    assert rows == [["net_conflict", "Pad 102 [GND] of iVTX1 on F.Cu"], ["missing_footprint", "Missing footprint R9"], ["unconnected", "Zone [GND] on B.Cu; Pad 12 [GND] of J1 on B.Cu"]]
    assert [(m["rule"], m["what"]) for m in places] == [("net_conflict", rows[0][1]), ("unconnected", rows[2][1])] and places[0]["box"] == pytest.approx([549.7, -218.75, 549.8, -218.65])


def test_maps_inside_the_copper(tmp_path):
    """A board's maps a chart, a map to each net and layer: each inside the outline of its net's
    copper on that layer (holes and all), cut to its cells, a cell under the copper without a value
    filled from its neighbour, all on one colour scale; a grid finer than a thousand cells drawn a
    thousand across."""
    import numpy as np
    from shapely.geometry import Polygon, box

    from layz.hyperlynx import plots
    from layz.report import board as boardfile
    from layz.visual import Plot, axes
    from layz.visual.palette import Ramp

    run = tmp_path / "supply"
    (run / "board").mkdir(parents=True)
    # two copper layers: on the first a 20 x 4 mm pour of /V with a 4 x 2 mm void, on the second a 10 x 1 mm trace; another net's pour beside them
    inch = lambda mm: f"{mm / 25.4:.6f}"
    pour = lambda pid, layer, pts: f'  {{POLYGON T=POUR L="{layer}" ID={pid} X={inch(pts[0][0])} Y={inch(pts[0][1])}\n' + "".join(f"    (LINE X={inch(x)} Y={inch(y)})\n" for x, y in pts) + "  }\n"
    void = lambda pid, pts: f"  {{POLYVOID ID={pid} X={inch(pts[0][0])} Y={inch(pts[0][1])}\n" + "".join(f"    (LINE X={inch(x)} Y={inch(y)})\n" for x, y in pts) + "  }\n"
    hyp = '{STACKUP\n  (SIGNAL T=0.001 P=0 C=1.724e-08 L="TOP" M=COPPER)\n  (DIELECTRIC T=0.004 C=4 L="D")\n  (SIGNAL T=0.001 P=0 C=1.724e-08 L="BOT" M=COPPER)\n}\n'
    hyp += '{NET="/V"\n' + pour(1, "TOP", [(0, 0), (20, 0), (20, 4), (0, 4)]) + void(1, [(8, 1), (12, 1), (12, 3), (8, 3)]) + f'  (SEG X1={inch(2)} Y1={inch(2)} X2={inch(12)} Y2={inch(2)} W={inch(1)} L="BOT")\n}}\n'
    hyp += '{NET="/OTHER"\n' + pour(2, "TOP", [(0, 5), (20, 5), (20, 6), (0, 6)]) + "}\n"
    (run / "board" / "b.hyp").write_text(hyp)
    copper = boardfile.net_copper(boardfile.read(run / "board" / "b.hyp"), {"/V"})
    assert copper["TOP"].area == pytest.approx(20 * 4 - 4 * 2, rel=1e-4) and copper["BOT"].bounds == pytest.approx((1.5, 1.5, 12.5, 2.5), abs=1e-3)  # its own nets' alone; a trace with its round ends

    ext = [-1.0, 21.0, -1.0, 7.0]  # 44 x 16 cells of 0.5 mm
    x, y = np.meshgrid(-1.0 + (np.arange(44) + 0.5) * 0.5, -1.0 + (np.arange(16) + 0.5) * 0.5)
    top = np.where((x > 0) & (x < 20) & (y > 0) & (y < 4) & ~((x > 8) & (x < 12) & (y > 1) & (y < 3)), 1.0 + x, np.nan)
    top[(x > 4) & (x < 5.5) & (y > 1) & (y < 2.5)] = np.nan  # cells under the copper that hold no value
    bot = np.where((x > 2) & (x < 12) & (y > 1.5) & (y < 2.5), 50.0, np.nan)
    spec = plots._net_maps("drop", "Drop", "Voltage drop (V)", [("Supply: /V", run, {"/V", "/OTHER"}, {"TOP": top, "BOT": bot}, ext, {"TOP": (19.75, 2.25)})])
    # one chart: a map to each net and layer holding values, the lowest layer first (none for /OTHER: no value on its copper)
    assert isinstance(spec, Plot) and spec.equal and spec.x_label == "x (m)" and spec.title == "Drop, supply" and spec.scales
    assert [h.keys for h in spec.maps] == [["net /V", "layer BOT"], ["net /V", "layer TOP"]] and all(h.ramp is Ramp.BLUE_RED for h in spec.maps)
    second, first = spec.maps
    # the outline: the pour's ring and its void's, in metres; the trace's on the other layer
    assert sorted(len(ring) for ring in first.outline) == [4, 4] and {(round(a * 1e3, 3), round(b * 1e3, 3)) for ring in first.outline for a, b in ring} == {(0, 0), (20, 0), (20, 4), (0, 4), (8, 1), (12, 1), (12, 3), (8, 3)}
    (trace,) = second.outline
    assert Polygon(trace).area * 1e6 == pytest.approx(10 * 1 + np.pi * 0.25, rel=0.05) and box(1.5e-3, 1.5e-3, 12.5e-3, 2.5e-3).buffer(1e-5).contains(Polygon(trace))
    # each map cut to its net's cells: under the copper every cell holds a value (those without: their nearest neighbour's)
    z = np.array([[np.nan if v is None else v for v in row] for row in first.z])
    cx, cy = np.meshgrid((np.array(first.x[:-1]) + np.array(first.x[1:])) / 2 * 1e3, (np.array(first.y[:-1]) + np.array(first.y[1:])) / 2 * 1e3)
    on = (cx > 0) & (cx < 20) & (cy > 0) & (cy < 4) & ~((cx > 8) & (cx < 12) & (cy > 1) & (cy < 3))
    assert np.isfinite(z[on]).all() and z[(cx > 4) & (cx < 5.5) & (cy > 1) & (cy < 2.5)].min() >= 1.0 + 3.5 and z[(cx > 4) & (cx < 5.5) & (cy > 1) & (cy < 2.5)].max() <= 1.0 + 6.0
    assert first.y[-1] * 1e3 < 7 and second.x[-1] * 1e3 <= 14 + 1e-9 and second.y[0] * 1e3 > -1  # cut to its net's copper and the cells round it (the grid: -1 to 21 by -1 to 7 mm)
    one = axes.maps_scale(spec.maps)
    assert (one.low, one.high) == (pytest.approx(1.25), pytest.approx(50.0))  # one colour scale to the chart's maps
    assert len(spec.shapes) == 1 and max(spec.shapes[0].x) == pytest.approx(19.75e-3 + 0.012 * 22e-3)  # the ringed place
    # a copper that does not cover what the map holds: the net's cells as they are, without an outline
    loose = plots._net_maps("drop", "Drop", "Voltage drop (V)", [("Supply", run, {"/OTHER"}, {"TOP": top}, ext, {})], log=True, scales=False)
    (h,) = loose.maps
    assert h.outline == [] and h.log and not loose.scales and np.nanmax(np.array(h.z, dtype=float)) == pytest.approx(np.nanmax(top))
    grid, wider = plots._pooled(np.arange(3 * 2500, dtype=float).reshape(3, 2500), [0.0, 250.0, 0.0, 3.0])
    assert grid.shape == (3, 834) and wider == pytest.approx([0.0, 250.2, 0.0, 3.0]) and grid[0, 0] == 2.0 and grid[2, 833] == 3 * 2500 - 1


def test_kicad_drawings_and_theme(tmp_path):
    """KiCad's drawing in a page: the light export, the dark one where the page's scheme is dark
    (without one: the light one on a white ground); a board's theme: its copper from the bottom
    up in the colours of the report's own layout drawings."""
    from layz.report import drawing, layout
    from layz.visual import palette
    from layz.visual.palette import Scheme

    light, dark = tmp_path / "light.svg", tmp_path / "dark.svg"
    light.write_text('<svg xmlns="http://www.w3.org/2000/svg"><!-- light --></svg>')
    dark.write_text('<svg xmlns="http://www.w3.org/2000/svg"><!-- dark --></svg>')
    both = drawing.kicad(light, dark, "schematic: top")
    assert both.startswith('<picture><source media="(prefers-color-scheme: dark)" srcset="data:image/svg+xml;base64,') and both.count("data:image/svg+xml;base64,") == 2 and 'alt="schematic: top"' in both and "http" not in both
    assert drawing.kicad(light, None, "board").startswith('<img class="paper" alt="board" src="data:image/svg+xml;base64,')
    assert drawing.kicad(light, dark, "schematic: top", wide=True).startswith("<picture>")  # a step's wide part: its full-size box acts on the image
    theme = layout.board_theme(["F.Cu", "In1.Cu", "B.Cu"], dark=False)
    hexed = lambda rgb: "#{:02X}{:02X}{:02X}".format(*(int(v) for v in re.findall(r"\d+", rgb)))
    assert theme["meta"]["name"] == "layz_adwaita_light" and {k: hexed(v) for k, v in theme["board"]["copper"].items()} == {"f": palette.layer("M3").fill(Scheme.LIGHT), "in1": palette.layer("M2").fill(Scheme.LIGHT), "b": palette.layer("M1").fill(Scheme.LIGHT)}
    assert hexed(layout.board_theme(["F.Cu", "B.Cu"], dark=True)["board"]["copper"]["f"]) == palette.layer("M2").fill(Scheme.DARK)
    assert layout.board_copper(TESTS / "pcb_plates.kicad_pcb") == ["F.Cu", "B.Cu"]


def test_a_kicad_schematic_drawn_with_its_nets(tmp_path):
    """A .kicad_sch drawn here: a symbol placed by its position and rotation (the library's y up),
    its pins joined to the wires that end on them, a wire's end on another wire's middle joined to
    it, a label naming its net, a power symbol's value naming its; every wire, pin and label
    classed by its net, a net's rules lighting it here and its pads on the layout beside it."""
    from layz.report import schematic

    lib = """(lib_symbols
  (symbol "Device:R" (pin_numbers (hide yes))
    (symbol "R_0_1" (rectangle (start -1 -2.54) (end 1 2.54) (stroke (width 0.2)) (fill (type background))))
    (symbol "R_1_1" (pin passive line (at 0 3.81 270) (length 1.27) (name "~") (number "1")) (pin passive line (at 0 -3.81 90) (length 1.27) (name "~") (number "2"))))
  (symbol "power:GND" (power)
    (symbol "GND_1_1" (pin power_in line (at 0 0 270) (length 0) (name "GND") (number "1")))))"""
    sheet = f"""(kicad_sch (version 20260306) {lib}
  (symbol (lib_id "Device:R") (at 50 50 90) (unit 1) (property "Reference" "R1" (at 50 46 0)) (property "Value" "10k" (at 50 54 0)))
  (symbol (lib_id "power:GND") (at 60 40 0) (unit 1) (property "Reference" "#PWR01" (at 60 44 0) (hide yes)) (property "Value" "GND" (at 60 43 0)))
  (wire (pts (xy 40 50) (xy 46.19 50)))
  (wire (pts (xy 53.81 50) (xy 60 50)))
  (wire (pts (xy 60 50) (xy 60 40)))
  (wire (pts (xy 40 50) (xy 40 60)))
  (wire (pts (xy 30 55) (xy 40 55)))
  (junction (at 40 55))
  (label "IN" (at 30 55 0))
)"""
    path = tmp_path / "r.kicad_sch"
    path.write_text(sheet)
    read = schematic.read(path)
    (r1,) = [p for p in read.placed if p.reference == "R1"]
    ends = {pin.number: end for pin, end, _ in schematic.pins_of(read, r1)}
    # rotated 90 degrees counter-clockwise on the sheet: pin 1 (up in the library) to the left
    assert ends["1"] == pytest.approx((46.19, 50.0)) and ends["2"] == pytest.approx((53.81, 50.0))
    # pin 1 on the wire to x=40, which the label's wire joins at its middle (the junction); pin 2 down to the power symbol
    assert read.nets == {"IN": [("R1", "1")], "GND": [("R1", "2")]}
    page = schematic.svg(read)
    assert page.startswith('<svg class="sch"') and 'class="w n-IN"' in page and 'class="p n-GND"' in page and 'class="l n-IN"' in page
    assert ":is(.sch:has(.n-IN:hover), .row:has(.layout .net-IN:hover) .sch) :is(.w, .p).n-IN" in page
    assert ".row:has(.sch .n-IN:hover) .layout .pin.net-IN { display: inline !important; }" in page
    x, y, w, h = (float(v) for v in re.search(r'viewBox="([^"]+)"', page).group(1).split())
    assert x == pytest.approx(28.5) and x + w < 63 and y > 35 and "--ink" in schematic.svg(read, standalone=True)  # cropped to what it draws


def test_report_exports():
    """A report's figures for print (light colours, no CSS variables, no pin labels) and its tables
    as LaTeX (special characters escaped, a failing row bold, pass hidden)."""
    from layz.report import export
    from layz.visual.table import Table

    svg = '<svg><style>:root { --ink: light-dark(#111, #eee); --m: var(--ink); }</style><path fill="var(--m)"/><g class="pin net-A"><circle class="dot"/><text>A</text></g></svg>'
    out = export.printable(svg)
    assert "light-dark" not in out and "var(" not in out and 'fill="#111"' in out and "pin" not in out
    tex = export.latex(Table(["net", "drop_mV", "pass"], [{"net": "/3V_1", "drop_mV": 284.0, "pass": True}, {"net": "GND_1 & 2%", "drop_mV": 1.5, "pass": False}], "DC drop"))
    assert tex.startswith("% DC drop\n\\begin{tabular}{lr}") and "/3V\\_1 & 284" in tex and "\\textbf{GND\\_1 \\& 2\\%} & \\textbf{1.5}" in tex and "pass" not in tex


def test_eye_traces():
    """Sampled eye traces: two-UI windows on one axis, centred like eye(), weights in 0..1."""
    import numpy as np

    from layz.hyperlynx import plots

    ui, n = 1e-9, 400
    bits = np.random.default_rng(0).integers(0, 2, n) * 2 - 1.0
    t = np.arange(n * 100) * ui / 100
    v = np.convolve(np.repeat(bits, 100), np.ones(15) / 15, mode="same")  # edges at whole UI
    e = plots.eye(t, v, ui, skip_ui=4, centre_window=0.05, edge_levels=(0.2, 0.8))
    hist = np.histogram2d(((t - t[0]) / ui - e["centre"] + 1) % 2, v, bins=(200, 100), range=((0, 2), (-1.1, 1.1)))[0]
    xs, ys, w = plots.eye_traces(t, v, ui, e["centre"], skip_ui=4, hist=hist, span=1.1, count=50)
    assert ys.shape == (50, 250) and xs[0] == 0 and xs[-1] == 2 and 0 <= w.min() and w.max() == 1
    middle = np.abs(ys[:, np.argmin(abs(xs - 1.0))])
    assert middle.min() > 0.9  # open at the centre: every trace near +-1


def test_pin_numbers_from_a_hyperlynx_export(tmp_path):
    """layz.gds2hyp.pins: an export's pins placed on the GDS's pads (one shift, y flipped), each
    labelled on the pin-number layer; unused pads and a number on two nets left out."""
    from klayout import db

    from layz.gds2hyp import pins

    ly = db.Layout()
    ly.dbu = 0.001
    top = ly.create_cell("TOP")
    pad = ly.layer(68, 0)
    for x in (0, 1000, 2000, 3000):  # four 100 um pads, 1 mm apart, at y = 500 um
        top.shapes(pad).insert(db.DBox(x - 50, 450, x + 50, 550))
    ly.write(str(tmp_path / "a.gds"))
    inch = 1 / 25400  # the export: inches, y flipped, shifted by (+5 mm, -2 mm)
    at = lambda x: f"X={(x - 5000) * inch:.9f} Y={-(500 + 2000) * inch:.9f}"
    hyp = ('{PADSTACK=0, 0.0\n  ("B.Cu", 1, 0.004, 0.004, 0.0, M)\n}\n'
           f'{{NET="/A"\n  (PIN {at(0)} R="U1.1" P=0)\n  (PIN {at(1000)} R="U1.2" P=0)\n}}\n'
           f'{{NET="EmptyNet3"\n  (PIN {at(2000)} R="U1.3" P=0)\n}}\n'
           f'{{NET="/G"\n  (PIN {at(3000)} R="U1.0" P=0)\n}}\n{{NET="/H"\n  (PIN X=9 Y=9 R="U1.0" P=0)\n}}\n')
    (tmp_path / "a.hyp").write_text(hyp)
    rows = pins.label(tmp_path / "a.hyp", tmp_path / "a.gds", tmp_path / "b.gds", {"B.Cu": ((68, 0), (68, 2))})
    assert {r["pin"]: r["written"] for r in rows} == {"U1.1": "yes", "U1.2": "yes", "U1.3": "no: on no net (an unused pad)", "U1.0": "no: the number is on 2 nets"}
    out = db.Layout()
    out.read(str(tmp_path / "b.gds"))
    texts = sorted((s.text_string, round(s.text_dpos.x), round(s.text_dpos.y)) for s in out.top_cell().shapes(out.find_layer(68, 2)).each())
    assert texts == [("U1.1", 0, 500), ("U1.2", 1000, 500)]


def test_pin_numbers_follow_the_schematic():
    """A part the export numbers as the schematic no longer does takes the schematic's number: the
    schematic part whose pins meet the same chip pins and named nets (P and N told apart)."""
    from layz.gds2hyp import pins
    from layz.lvs.compare import Schematic

    export = [{"pin": "C101.1", "net": "Net-(V2A-CMD_P)"}, {"pin": "C101.2", "net": "/CMD_P"}, {"pin": "V2.121", "net": "Net-(V2A-CMD_P)"},
              {"pin": "C102.1", "net": "Net-(V2A-CMD_N)"}, {"pin": "C102.2", "net": "/CMD_N"}, {"pin": "V2.122", "net": "Net-(V2A-CMD_N)"}]
    sch = Schematic({"/CMD_2_N": {("C5", "1"), ("V2", "122")}, "/CMD_N": {("C5", "2")}, "/CMD_2_P": {("C6", "1"), ("V2", "121")}, "/CMD_P": {("C6", "2")}})
    assert pins.renumber(export, sch) == {"C101": "C6", "C102": "C5"}
    assert [p["pin"] for p in export][:2] == ["C6.1", "C6.2"] and export[0]["renumbered_from"] == "C101.1"


def test_pin_numbers_named_by_their_part(tmp_path):
    """Pin numbers in a cell placed twice, each placement named by a part name: one in a box, one
    by its cell alone; read as REF.PIN (layz.connectivity.part_pins)."""
    from klayout import db

    from layz.connectivity import Connectivity

    ly = db.Layout()
    ly.dbu = 0.001
    chip = ly.create_cell("chip")
    chip.shapes(ly.layer(68, 0)).insert(db.DBox(0, 0, 100, 100))
    chip.shapes(ly.layer(68, 2)).insert(db.DText("121", 50, 50))
    top = ly.create_cell("TOP")
    top.insert(db.DCellInstArray(chip.cell_index(), db.DTrans(db.DVector(0, 0))))
    top.insert(db.DCellInstArray(chip.cell_index(), db.DTrans(db.DVector(1000, 0))))
    top.shapes(ly.layer(68, 3)).insert(db.DText("V1", 20, 20))  # V1: its cell is its region
    top.shapes(ly.layer(68, 3)).insert(db.DBox(950, -50, 1150, 150))  # V2: a box around it
    top.shapes(ly.layer(68, 3)).insert(db.DText("V2", 1120, 120))
    top.shapes(ly.layer(68, 2)).insert(db.DText("VTX2.7", 50, 50))  # a full REF.PIN stays as it is
    ly.write(str(tmp_path / "p.gds"))
    proc = stack.load({"layer": [{"name": "ChipPad", "type": "metal", "thickness_um": 1, "gds": "68/0", "labels": ["68/1"], "pin_numbers": ["68/2"], "part_names": ["68/3"]}]})
    conn = Connectivity(tmp_path / "p.gds", proc)
    assert sorted((l.text, round(l.x), round(l.y)) for l in conn.labels if l.is_pin) == [("V1.121", 50, 50), ("V2.121", 1050, 50), ("VTX2.7", 50, 50)] and conn.part_problems == []
