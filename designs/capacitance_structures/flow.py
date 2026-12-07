# PCB capacitance test boards (Danae Alivertis): two copper plates in an FR4 board, read through
# SMA connectors with an LCR meter, in six variants: the plates on F.Cu/B.Cu (2Layer), In1/In2
# (inner) or In2/B.Cu (bottom), each with a GNDREF guard around the top plate and without.
#
#   cd <where the results go> && layz --run <the layz clone>/designs/capacitance_structures/flow.py
#
# The boards are in layz's clone, beside this file (named from layz.REPO, wherever the clone
# lies); the results go under results/, relative to the folder layz runs in.

from pathlib import Path

from layz import REPO, stack
from layz.flow import target
from layz.pex import analysis, plots, run

# the FR4 thicknesses Danae measured on cross-sections, 25 Nov 2026 (the middle of each range), in
# place of the boards' nominal ones: 2-layer 1430-1444 um (nominal 1510); 4-layer core In1-In2
# 1034-1051 um (1240), prepregs F.Cu-In1 and In2-B.Cu 203-221 um (100)
MEASURED_UM = {
    "2Layer": {"dielectric 1": 1437.0},
    "4Layer": {"dielectric 1": 212.0, "dielectric 2": 1042.0, "dielectric 3": 212.0},
}


@target
def capacitance():
    """Each board's capacitance matrix between its nets (FasterCap, 1 % tolerance) on the measured
    stackup: the top plate to the bottom plate, each plate to GNDREF (the guard and the SMA
    shields), and to the noguard boards' own net of the top plate's shields."""
    boards = REPO / "designs" / "capacitance_structures"
    out = Path("results/capacitance")
    for name in ("2Layer_guard", "2Layer_noguard", "4Layer_In1+In2_guard", "4Layer_In1+In2_noguard", "4Layer_In2+Bottom_guard", "4Layer_In2+Bottom_noguard"):
        board = boards / name / f"{name}.kicad_pcb"
        # the board with its measured thicknesses (a copy in results/; the board itself unchanged)
        measured = stack.with_thicknesses(board, MEASURED_UM[name.split("_")[0]], out / "boards")
        caps = run.capacitance(measured, out / name, stack=None, cell=None, names={}, nets=None, split_nets=False, solver="fastercap", tolerance=0.01, mesh=0.5, d_coeff=0.5, galerkin=False, amax=None, delaunay_b=0.1, charges=False, stl=False, refill=True)
        analysis.totals(caps, out=caps / "totals.csv")
        plots.matrix(caps, out)
