# PCB capacitance test boards (Danae Alivertis): two copper plates in an FR4 board, read through
# SMA connectors with an LCR meter, in six variants: the plates on F.Cu/B.Cu (2Layer), In1/In2
# (inner) or In2/B.Cu (bottom), each with a GNDREF guard around the top plate and without.
#
#   layz --run designs/capacitance_structures/flow.py
#
# setup names the boards and the FR4 thicknesses measured on cross-sections; each step reads them
# from layz.flow.inputs() and writes into results/<step>/ beside this file.

from pathlib import Path

from layz import stack
from layz.flow import inputs, target
from layz.pex import analysis
from layz.pex import plots
from layz.pex import run


@target
def setup():
    """The six boards (beside this file) and the FR4 thicknesses Danae measured on cross-sections,
    25 Nov 2026 (the middle of each range), in place of the boards' nominal ones: 2-layer 1430-1444
    um (nominal 1510); 4-layer core In1-In2 1034-1051 um (1240), prepregs F.Cu-In1 and In2-B.Cu
    203-221 um (100)."""
    here = Path(__file__).resolve().parent
    return {
        "results": here / "results",
        "boards": {
            "2Layer_guard": here / "2Layer_guard" / "2Layer_guard.kicad_pcb",
            "2Layer_noguard": here / "2Layer_noguard" / "2Layer_noguard.kicad_pcb",
            "4Layer_In1+In2_guard": here / "4Layer_In1+In2_guard" / "4Layer_In1+In2_guard.kicad_pcb",
            "4Layer_In1+In2_noguard": here / "4Layer_In1+In2_noguard" / "4Layer_In1+In2_noguard.kicad_pcb",
            "4Layer_In2+Bottom_guard": here / "4Layer_In2+Bottom_guard" / "4Layer_In2+Bottom_guard.kicad_pcb",
            "4Layer_In2+Bottom_noguard": here / "4Layer_In2+Bottom_noguard" / "4Layer_In2+Bottom_noguard.kicad_pcb",
        },
        "measured_um": {
            "2Layer": {"dielectric 1": 1437.0},
            "4Layer": {"dielectric 1": 212.0, "dielectric 2": 1042.0, "dielectric 3": 212.0},
        },
    }


@target
def capacitance():
    """Each board's capacitance matrix between its nets (FasterCap, 1 % tolerance) on the measured
    stackup: the top plate to the bottom plate, each plate to GNDREF (the guard and the SMA
    shields), and to the noguard boards' own net of the top plate's shields."""
    given = inputs()
    out = given["results"] / "capacitance"
    for name, board in given["boards"].items():
        # the board with its measured thicknesses (a copy in results/; the board itself unchanged)
        measured = stack.with_thicknesses(board, given["measured_um"][name.split("_")[0]], out / "boards")
        caps = run.capacitance(measured, out / name, stack=None, cell=None, names={}, nets=None, split_nets=False, solver="fastercap", tolerance=0.01, mesh=0.5, d_coeff=0.5, galerkin=False, amax=None, delaunay_b=0.1, charges=False, stl=False, refill=True)
        analysis.totals(caps, out=caps / "totals.csv")
        plots.matrix(caps, out)
