"""`layz --design FLOW.py --view STEP`: a step's output opened in the tool that shows it.

What a step made is found by its files (in RESULTS/<step>/, and the run's inputs for setup):

    a DRC marker database (.lyrdb)       KLayout, on the run's layout
    an LVS database (.lvsdb)             KLayout, on the run's layout
    a GDS or OASIS layout                KLayout
    a KiCad board (.kicad_pcb)           KiCad's pcbnew (layz's own KiCad, install/kicad.sh)
    a ParaView state (.pvsm), field      ParaView
    data (.vtk, .vtu)

Before anything opens, the tool must be where layz finds it and this terminal must have a display
(DISPLAY or WAYLAND_DISPLAY; macOS always has one): either missing, it says which and how to get
it, and opens nothing. A step with nothing a tool shows (HyperLynx's runs: their figures are the
report's) points at its section of the report instead.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from layz import log


def display() -> str | None:
    """Why this terminal cannot show a window (no DISPLAY or WAYLAND_DISPLAY on Linux), or None."""
    if sys.platform == "darwin":
        return None
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        return None
    return "this terminal has no display (DISPLAY is not set): log in with ssh -X, or run on a desktop"


def klayout() -> str | None:
    from layz.cli import find_klayout

    return find_klayout()


def pcbnew() -> str | None:
    """KiCad's board editor: beside layz's own kicad-cli, else on PATH."""
    from layz import kicad

    cli = kicad.cli()
    if cli:
        for name in ("pcbnew", "kicad"):
            beside = Path(cli).parent / name
            if beside.exists():
                return str(beside)
    return shutil.which("pcbnew") or shutil.which("kicad")


def paraview() -> str | None:
    return shutil.which("paraview")


TOOLS = {
    "klayout": (klayout, "KLayout", "sudo install/system.sh (or KLayout's own package)"),
    "pcbnew": (pcbnew, "KiCad's pcbnew", "install/kicad.sh"),
    "paraview": (paraview, "ParaView", "install/paraview.sh"),
}


def plan(step: str, folder: Path, inputs: dict[str, str]) -> tuple[str, list[str]] | None:
    """What opens a step's output: (the tool's key, its arguments), or None for a step with nothing a
    tool shows."""
    layout = inputs.get("layout", "")
    on_gds = layout if layout.lower().endswith((".gds", ".gds2", ".oas", ".gdsii")) else ""
    files = sorted(p for p in folder.rglob("*") if p.is_file()) if folder.is_dir() else []

    def first(*suffixes: str) -> Path | None:
        return next((p for p in files if p.name.lower().endswith(suffixes)), None)

    if step == "setup" or not files:
        if on_gds:
            return "klayout", [on_gds]
        if layout.lower().endswith(".kicad_pcb"):
            return "pcbnew", [layout]
    if (markers := first(".lyrdb")) is not None and on_gds:
        return "klayout", [on_gds, "-m", str(markers)]
    if (netlists := first(".lvsdb", ".l2n")) is not None and on_gds:
        return "klayout", [on_gds, "-mn", str(netlists)]
    if (layout_file := first(".gds", ".oas", ".gds2")) is not None:
        return "klayout", [str(layout_file)]
    if (board := first(".kicad_pcb")) is not None:
        return "pcbnew", [str(board)]
    if (state := first(".pvsm")) is not None:
        return "paraview", ["--state", str(state)]
    if (data := first(".vtk", ".vtu", ".vtp")) is not None:
        return "paraview", [str(data)]
    return None


def view(flow: Path, step: str) -> int:
    """Open ``step``'s output of the flow's last run in its tool (``plan``), after checking the tool
    and the display; 1 where it cannot."""
    from layz.flow import load, results_of

    found = load(flow)
    if step not in found:
        raise SystemExit(f"{flow}: no step {step} (its steps: {', '.join(found)})")
    results = results_of(found, flow)
    record = results / "run.json"
    if not record.exists():
        log.error("view", f"{flow} has no run yet in {results}: layz --design {flow}")
        return 1
    run = json.loads(record.read_text())
    done = {t["name"]: t for t in run.get("targets", []) if t}
    if done.get(step, {}).get("status") in (None, "pending"):
        log.warn("view", f"{step} has not run yet: its folder holds what an earlier run left, if anything")
    chosen = plan(step, results / step, run.get("inputs", {}))
    if chosen is None:
        from layz.report.run import anchor

        page = results / "report.html"
        log.info("view", f"{step} made nothing a layout or field tool shows: its figures and tables are in {page}#{anchor(step)}")
        return 0
    key, arguments = chosen
    find, name, how = TOOLS[key]
    exe = find()
    if exe is None:
        log.error("view", f"{name} is not installed where layz looks for it: {how} (layz --doctor lists the tools)")
        return 1
    if (why := display()) is not None:
        log.error("view", f"{why}; to open it by hand: {exe} {' '.join(arguments)}")
        return 1
    log.info("view", f"{step}: {name} {' '.join(arguments)}")
    # the tool runs on after layz returns (its own session: closing this terminal leaves it open)
    subprocess.Popen([exe, *arguments], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return 0
