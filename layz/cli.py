"""layz: layout tools for SiLab's FR4 PCBs, RDL chips and flex PCBs.

    layz --run FLOW [--from STEP] [--to STEP]   run a design's flow, from its first step (a new run)
                                                or from STEP (the last run resumed there), to its
                                                last step or to STEP
    layz --report FLOW                          open the report the last --run of FLOW wrote (its
                                                report.html, in the browser; its path without a
                                                display); a run writes its report as it ends
    layz --view FLOW [--step STEP]              a step's output in its tool (KLayout, KiCad,
                                                ParaView), once the tool and a display are found;
                                                without --step, the furthest step the last run
                                                completed
    layz --doctor                               the external tools this machine has, whether this
                                                terminal has a display, then the tests

FLOW is the path to a design's flow.py (designs/ivtx_rdl/flow.py); the run goes into results/ in
the folder layz runs in. A flow.py's steps run in order (targets), each naming the files it reads
(absolute paths) and where it writes (results/<step>): DRC and LVS, the HyperLynx board,
capacitance and fields, and HyperLynx's DC drop, SI and S-parameter results as its GUI saves
them, each through layz's Python API (layz.drc.run, layz.lvs.run, layz.gds2hyp, layz.pex.run,
layz.field.run, layz.hyperlynx.analysis and plots; see layz/flow.py). Examples:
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
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--run", metavar="FLOW", help="run the flow (the path to a design's flow.py)")
    actions.add_argument("--report", metavar="FLOW", help="open the report the flow's last --run wrote (report.html in its results folder)")
    actions.add_argument("--view", metavar="FLOW", help="open a step's output of the flow's last run in its tool")
    actions.add_argument("--doctor", action="store_true", help="the external tools, the display, then the tests")
    parser.add_argument("--from", dest="start", metavar="STEP", help="--run: the first step to run (a later one resumes the last run)")
    parser.add_argument("--to", dest="stop", metavar="STEP", help="--run: the last step to run (default: the flow's last)")
    parser.add_argument("--step", metavar="STEP", help="--view: the step to show (default: the furthest the last run completed)")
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
    if args.run is None and args.report is None and args.view is None:
        print(__doc__.strip())
        return 2
    if (args.start or args.stop) and args.run is None:
        raise SystemExit("--from and --to go with --run")
    if args.step and args.view is None:
        raise SystemExit("--step goes with --view")
    from layz import flow

    if args.run is not None:
        return flow.run(flow.resolve(args.run), args.start, args.stop)
    if args.report is not None:
        return flow.open_report(flow.resolve(args.report))
    from layz import view

    design = flow.resolve(args.view)
    return view.view(design, args.step or flow.furthest(design))


if __name__ == "__main__":
    sys.exit(main())
