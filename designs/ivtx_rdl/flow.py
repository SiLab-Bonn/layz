# iVTX RDL ladder (obelix1 chips on the Uni Bonn RDL): DRC, LVS, the board for HyperLynx, and
# HyperLynx's results. HyperLynx runs in its GUI on the board's .hyp; the steps after board read
# what the GUI saved beside it.
#
#   cd /users/aulm/ivtx/RDL/V2_tests && layz --run /users/aulm/layz/designs/ivtx_rdl/flow.py
#
# Every input is an absolute path, so a copy of this file reads the same files. Every output is
# under results/, relative to the folder layz runs in. Run in V2_tests, the board step writes the
# .hyp where the GUI's project is (results/board), as before; the HyperLynx steps read the GUI's
# files there. A HyperLynx step whose files are not there yet is skipped.

from pathlib import Path

from layz.drc import analysis as drc_analysis
from layz.drc import run as drc_run
from layz.flow import target
from layz.gds2hyp import convert as gds2hyp
from layz.hyperlynx import analysis, plots
from layz.hyperlynx.files import need, newest
from layz.lvs import analysis as lvs_analysis
from layz.lvs import run as lvs_run

# The RDL's stack, top to bottom: gold pads, copper M3 and M2 between polyimide, the chips'
# aluminium pads. Labels on the pad metals: net names on x/1, pin numbers on x/2, part names on x/3.
STACK = {
    "name": "Uni Bonn RDL, M2 + M3 (obelix1)",
    "outline": "70/0",
    "halo_um": 200,
    "layer": [
        {"name": "TopPad", "type": "metal", "material": "Gold", "thickness_um": 0.5, "gds": "8/0", "pads": True, "zones": False, "labels": ["8/1"], "pin_numbers": ["8/2"], "part_names": ["8/3"]},
        {"name": "P3", "type": "dielectric", "material": "Polyimide", "thickness_um": 5.0, "er": 3.3},
        {"name": "M3", "type": "metal", "material": "Copper", "thickness_um": 6.0, "gds": "6/0"},
        {"name": "P2", "type": "dielectric", "material": "Polyimide", "thickness_um": 10.0, "er": 3.3},
        {"name": "M2", "type": "metal", "material": "Copper", "thickness_um": 6.0, "gds": "3/0"},
        {"name": "P1", "type": "dielectric", "material": "Polyimide", "thickness_um": 10.0, "er": 3.3},
        {"name": "ChipPad", "type": "metal", "material": "Aluminium", "thickness_um": 1.0, "gds": "68/0", "pads": True, "labels": ["68/1"], "pin_numbers": ["68/2"], "part_names": ["68/3"]},
    ],
    "via": [
        {"gds": "7/0", "top": "TopPad", "bottom": "M3"},
        {"gds": "4/0", "top": "M3", "bottom": "M2"},
        {"gds": "2/0", "top": "M2", "bottom": "ChipPad"},
    ],
}


@target
def drc():
    """The layout against every rule of the Uni Bonn RDL."""
    layout = Path("/users/aulm/ivtx/RDL/V2_tests/files/obelix1_ivtx_ladder_v2.gds")
    drc_deck = Path("/users/aulm/layz/tech/bonnrdl/pdk.yml")
    out = Path("results/drc")
    drc_run.drc(layout, drc_deck, out, topcell=None, tile=20000.0)
    drc_analysis.violations(out, max_violations=0, out=out / "violations.csv")


@target
def lvs():
    """The layout's nets, named by its labels on the pin layers, against the schematic."""
    layout = Path("/users/aulm/ivtx/RDL/V2_tests/files/obelix1_ivtx_ladder_v2.gds")
    schematic = Path("/users/aulm/ivtx/RDL/V2_tests/files/obelix1_ivtx_ladder_v2.kicad_sch")
    out = Path("results/lvs")
    lvs_run.lvs(layout, out, stack=STACK, schematic=schematic)
    lvs_analysis.findings(out, out=out / "summary.csv")


@target
def board():
    """The .hyp HyperLynx's GUI opens, and the pins their net's copper doesn't reach."""
    layout = Path("/users/aulm/ivtx/RDL/V2_tests/files/obelix1_ivtx_ladder_v2.gds")
    out = Path("results/board")
    hyp = out / "obelix1_ivtx_ladder_v2.hyp"
    gds2hyp.hyp(layout, hyp, stack=STACK, refill=False, traces="auto", trace_max_width=0.08)
    analysis.connectivity(hyp, tolerance_m=25e-6, nets=None, out=out / "connectivity.csv")


@target
def power_integrity():
    """DC drop of the supplies and their returns: the newest HyperLynx DC drop batch, against the
    limits it ran with."""
    bud = need(Path("/users/aulm/ivtx/RDL/V2_tests/results/board/obelix1_ivtx_ladder_v2.bud"), "the board's HyperLynx setup")  # its VRMs and sinks
    batch = newest(Path("/users/aulm/ivtx/RDL/V2_tests/results/board/BATCH_DCDROP_*"))  # results, and the limits it ran with
    out = Path("results/power_integrity")
    analysis.dc_setup(bud, out=out / "dc_setup.csv")
    analysis.dc_table(batch, out=out / "dc_table.csv")
    analysis.worst_pins(batch, count=15, out=out / "worst_pins.csv")
    analysis.worst_vias(batch, count=15, out=out / "worst_vias.csv")
    plots.dc(batch, out)


@target
def sparams():
    """Mixed-mode loss and TDR of the data pairs: HyperLynx's S-parameter exports (their ports,
    pins and pairs in their headers), at the Nyquist frequency of 320 Mb/s."""
    bud = need(Path("/users/aulm/ivtx/RDL/V2_tests/results/board/obelix1_ivtx_ladder_v2.bud"), "the board's HyperLynx setup")  # stackup: er for TDR distances
    d1 = need(Path("/users/aulm/ivtx/RDL/V2_tests/results/board/D1_N.s4p"), "D1's S-parameters")
    d2 = need(Path("/users/aulm/ivtx/RDL/V2_tests/results/board/D2_N.s4p"), "D2's S-parameters")
    d3 = need(Path("/users/aulm/ivtx/RDL/V2_tests/results/board/D3_N.s4p"), "D3's S-parameters")
    d4 = need(Path("/users/aulm/ivtx/RDL/V2_tests/results/board/D4_N.s4p"), "D4's S-parameters")
    out = Path("results/sparams")
    analysis.sparams([d1, d2, d3, d4], at_hz=160e6, min_sdd21_db=-3.0, max_sdd11_db=-10.0, out=out / "sparams.csv")
    analysis.tdr([d1, d2, d3, d4], bud, out=out / "tdr.csv")
    plots.sparams([d1, d2, d3, d4], out)
    plots.tdr([d1, d2, d3, d4], bud, out)


@target
def signal_integrity():
    """Eyes and step responses at both ends of the data pairs: HyperLynx's oscilloscope exports
    (the bit rate fitted to the eyes' crossings)."""
    eye = need(Path("/users/aulm/ivtx/RDL/V2_tests/results/board/Oszilloscope_sims/all_latest_eye.csv"), "the eye export")
    step = need(Path("/users/aulm/ivtx/RDL/V2_tests/results/board/Oszilloscope_sims/step_latest_2.csv"), "the step export")
    out = Path("results/signal_integrity")
    analysis.eyes(eye, min_height=0.2, min_width_ui=0.7, out=out / "eyes.csv")
    analysis.steps(step, out=out / "steps.csv")  # 10-90 % edge, overshoot, ringback, settling
    plots.eyes(eye, out)
    plots.steps(step, out)
