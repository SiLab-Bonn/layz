# iVTX flex: the 45 cm flex cable from the RDL ladder (iVTX1) to the DAQ's connector (J1). KiCad's
# DRC and schematic parity, the board for HyperLynx, and HyperLynx's results. Run in the design's
# work folder (on juno: Andreas' Flex):
#
#   cd /users/aulm/ivtx/Flex && layz --run /users/aulm/layz/designs/ivtx_flex/flow.py
#
# Every path is relative to the work folder: the board and its schematic, the steps' results in
# results/, and HyperLynx's project in results/board (the .hyp the board step writes, the GUI's
# .bud and DC drop batches beside it). A HyperLynx step whose files are not there yet is skipped.

from pathlib import Path

from layz.drc import analysis as drc_analysis
from layz.drc import run as drc_run
from layz.flow import target
from layz.gds2hyp import convert as gds2hyp
from layz.hyperlynx import analysis, plots
from layz.hyperlynx.files import need, newest
from layz.lvs import analysis as lvs_analysis
from layz.lvs import run as lvs_run


@target
def drc():
    """KiCad's DRC of the flex, with the rules in its board."""
    layout = Path("flex_50um.kicad_pcb")
    out = Path("results/drc")
    drc_run.board(layout, out, refill_zones=True, all_track_errors=False)
    drc_analysis.violations(out, max_violations=0, out=out / "violations.csv")


@target
def lvs():
    """KiCad's schematic parity of the flex (footprints and nets against the schematic of the
    board's name beside it), and unconnected copper."""
    layout = Path("flex_50um.kicad_pcb")
    out = Path("results/lvs")
    lvs_run.board(layout, out, refill_zones=True)
    lvs_analysis.parity(out, out=out / "summary.csv")


@target
def board():
    """The board for HyperLynx (KiCad's exporter), its signal nets (up to 0.3 mm wide) as traces;
    GND and +3V0 stay pours. The pins their net's copper doesn't reach."""
    layout = Path("flex_50um.kicad_pcb")
    out = Path("results/board")
    hyp = out / "flex_50um.hyp"
    gds2hyp.hyp(layout, hyp, stack=None, refill=True, traces="auto", trace_max_width=0.3)
    analysis.connectivity(hyp, tolerance_m=25e-6, nets=None, out=out / "connectivity.csv")


@target
def power_integrity():
    """DC drop of the ladder's 3 V supply over the flex and its return: the newest HyperLynx DC
    drop batch, against the limits it ran with."""
    bud = need(Path("results/board/flex_50um.bud"), "the board's HyperLynx setup")  # its VRMs and sinks
    batch = newest(Path("results/board/BATCH_DCDROP_*"))
    out = Path("results/power_integrity")
    analysis.dc_setup(bud, out=out / "dc_setup.csv")
    analysis.dc_table(batch, out=out / "dc_table.csv")
    analysis.worst_pins(batch, count=15, out=out / "worst_pins.csv")
    analysis.worst_vias(batch, count=15, out=out / "worst_vias.csv")
    plots.dc(batch, out)
