"""layz: layout tools for SiLab's FR4 PCBs, RDL chips and flex PCBs.

    layz --design DESIGN [--from STEP] [--to STEP]   run a design's flow, from its first step (a new
                                                     run) or from STEP (the last run resumed there),
                                                     to its last step or to STEP
    layz --design DESIGN --view STEP                 a step's output in its tool (KLayout, KiCad,
                                                     ParaView), once the tool and a display are found
    layz --design DESIGN --report                    the last run's report, written again
    layz --doctor                                    which external tools this machine has, then the tests

DESIGN is a design under designs/ by its name (ivtx_rdl), or a flow.py, or the folder with one. A
flow.py names its layout (GDS or KiCad board), stack, schematic and limits, and runs its steps
(targets) in order: DRC and LVS, the HyperLynx board, capacitance and fields, DC drop, SI and
S-parameters, each through layz's Python API (layz.drc.run, layz.lvs.run, layz.gds2hyp,
layz.pex.run, layz.field.run, layz.hyperlynx.run; see layz/flow.py). Examples:
designs/ivtx_rdl/flow.py, designs/ivtx_flex/flow.py.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path


def find_klayout() -> str | None:
    """KLayout's program: on PATH, else inside a macOS app in /Applications (klayout.app,
    KLayout.app, ...: a .dmg puts no command on PATH)."""
    exe = shutil.which("klayout")
    if exe:
        return exe
    apps = Path("/Applications")
    for app in sorted(apps.iterdir()) if apps.is_dir() else []:
        exe = app / "Contents" / "MacOS" / "klayout"
        if app.name.lower().startswith("klayout") and app.suffix.lower() == ".app" and exe.exists():
            return str(exe)
    return None


def parser():
    import argparse

    parser = argparse.ArgumentParser(prog="layz", description=__doc__.split("\n", 1)[0], usage=__doc__.split("\n\n")[1])
    parser.add_argument("--design", metavar="DESIGN", help="a design under designs/ by name, or a flow.py, or the folder with one")
    parser.add_argument("--from", dest="start", metavar="STEP", help="the first step to run (a later one resumes the last run)")
    parser.add_argument("--to", dest="stop", metavar="STEP", help="the last step to run (default: the flow's last)")
    parser.add_argument("--view", metavar="STEP", help="open a step's output in its tool")
    parser.add_argument("--report", action="store_true", help="write the last run's report again")
    parser.add_argument("--doctor", action="store_true", help="which external tools this machine has, then the tests")
    parser.add_argument("-V", "--version", action="store_true", help="layz's version")
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv in (["-h"], ["--help"]):
        print(__doc__.strip())
        return 0
    args = parser().parse_args(argv)
    if args.version:
        from layz import __version__

        print(f"layz {__version__}")
        return 0
    if args.doctor:
        from layz import doctor

        return doctor.main([]) or 0
    if args.design is None:
        print(__doc__.strip())
        return 2
    from layz import flow

    design = flow.resolve(args.design)
    if args.view is not None or args.report:
        if args.start or args.stop:
            raise SystemExit("--view and --report show the last run: give them without --from or --to")
        if args.view is not None:
            from layz import view

            return view.view(design, args.view)
        return flow.report(design)
    return flow.run(design, args.start, args.stop)


if __name__ == "__main__":
    sys.exit(main())
