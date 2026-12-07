"""`layz --run FLOW`: a design's flow, its @target functions (its steps) run in order. FLOW is the
path to its flow.py. The run goes into results/ in the folder layz runs in.

    layz --run designs/ivtx_rdl/flow.py                       every step: a new run
    layz --run designs/ivtx_rdl/flow.py --to lvs              from the first step to lvs
    layz --run designs/ivtx_rdl/flow.py --from sparams        sparams to the last step; the steps
                                                              before it keep what the last run
                                                              recorded of them
    layz --run designs/ivtx_rdl/flow.py --from drc --to lvs   drc to lvs, the others as the last
                                                              run left them

At the end, the run's report is written next to its run.json (results/report.html, report.md, and
every figure as SVG and PDF in results/report/): open the page in a browser as it is (`layz
--report FLOW` opens it again).

A design's flow.py is a list of steps: each a function without arguments, decorated with
``@target``, that names every file it reads and writes itself, one to a variable. A file it reads
(a layout, a schematic, a HyperLynx result) is an absolute path; what it writes is under
``results/<step>``, relative to the folder layz runs in. So a copy of a flow.py reads the same
files and gives the same results; ``load`` refuses any other relative path, and ``__file__``. A
value two steps share (a stack) is a module-level constant. A step does its work by calling
layz's Python API, one module per tool, each the same way: ``run`` runs the tool into a folder
with every option given, ``analysis`` checks the results against limits (a table, printed and
written as CSV), ``plots`` plots them as figure specs (layz.figures):

    layz.drc.run / analysis                       design rules (gdscheck; KiCad's for boards)
    layz.lvs.run / analysis                       connectivity vs the schematic
    layz.gds2hyp                                  the board for HyperLynx
    layz.pex.run / analysis / plots               capacitance matrix (FasterCap)
    layz.field.run                                E-field and potential of a pex run
    layz.hyperlynx.analysis / plots               HyperLynx's results, as its GUI saves them

    from pathlib import Path
    from layz.drc import analysis, run
    from layz.flow import target

    @target
    def drc():
        \"\"\"The layout against every rule of its process.\"\"\"
        layout = Path("/data/chip/top.gds")
        drc_deck = Path("/data/layz/tech/bonnrdl/pdk.yml")
        out = Path("results/drc")
        run.drc(layout, drc_deck, out, topcell=None, tile=20000.0)
        analysis.violations(out, max_violations=0, out=out / "violations.csv")

The targets run in file order; the run stops at the first that fails. A target that can't run
with what it is given (a HyperLynx result not there yet) raises ``Skip(why)``: noted as skipped,
and the run goes on. A tool records what it read in its folder's job.json; the run keeps the
layout, schematic, stack and board found there (run.json) for the report.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path

from layz import log

TARGETS: dict[str, Callable[[], dict | None]] = {}


def target(function: Callable[[], dict | None]) -> Callable[[], dict | None]:
    """Register ``function`` as a target, by its name."""
    if function.__code__.co_argcount or function.__code__.co_kwonlyargcount:
        raise TypeError(f"target {function.__name__} takes arguments: a target takes none")
    TARGETS[function.__name__] = function
    return function


def check_paths(flow: Path) -> None:
    """Refuse a flow whose paths depend on where it lies: a ``Path("...")`` neither absolute (a file
    it reads) nor under results/ (what it writes, in the folder layz runs in), or a use of
    ``__file__``."""
    bad = []
    for node in ast.walk(ast.parse(Path(flow).read_text(), str(flow))):
        if isinstance(node, ast.Name) and node.id == "__file__":
            bad.append(f"line {node.lineno}: __file__ (a path beside the flow file)")
        elif isinstance(node, ast.Call) and (getattr(node.func, "id", None) or getattr(node.func, "attr", None)) == "Path" and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
            text = node.args[0].value
            if not os.path.isabs(text) and Path(text).parts[:1] != (RESULTS,):
                bad.append(f"line {node.lineno}: Path({text!r})")
    if bad:
        raise SystemExit(f"{flow}: every path must be absolute (a file it reads) or under {RESULTS}/ (what it writes), so a copy of the flow reads the same files:\n  " + "\n  ".join(bad))


def load(flow: Path) -> dict[str, Callable[[], None]]:
    """Import a flow file (its targets register themselves) and return its targets in order; its
    paths checked first (check_paths)."""
    check_paths(flow)
    TARGETS.clear()
    spec = importlib.util.spec_from_file_location(f"layz_flow_{flow.parent.name}", flow)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    if not TARGETS:
        raise SystemExit(f"{flow}: no @target functions")
    return dict(TARGETS)


RESULTS = "results"  # a run's folder, in the folder layz runs in
KEPT = ("layout", "schematic", "stack", "board")  # what the run keeps of its tools' job.json, for the report


def _found(folder: Path) -> dict:
    """What the tool of a step recorded in its folder (its job.json) of the files the report
    shows: its layout, schematic, stack and board, a file's path absolute (a tool records an
    output under results/ as the flow named it, relative to where layz runs: the report may be
    written from elsewhere)."""
    try:
        given = json.loads((folder / "job.json").read_text())
    except (OSError, ValueError):
        return {}
    kept = {k: given[k] for k in KEPT if isinstance(given, dict) and given.get(k) not in (None, "")}
    return {k: str(Path(v).resolve()) if isinstance(v, str) else v for k, v in kept.items()}


class Skip(Exception):
    """Raised by a target that can't run with these inputs (``raise Skip("no KiCad board")``):
    the run notes it as skipped, and goes on."""


def run_targets(targets: dict[str, Callable[[], None]], record: Path | None = None, only: set[str] | None = None, flow: Path | None = None) -> str | None:
    """Run every target in order (with ``only``, those of them); the name of the one that failed,
    if one did. The run is written as it goes into ``record`` (default: results/run.json in the
    folder layz runs in): the targets with status and time, and the layout, schematic, stack and
    board its tools recorded (``_found``), which the report shows; targets not run keep what the
    last run recorded of them. ``flow``: the flow file, remembered with its results folder."""
    record = (record or default_results(flow) / "run.json").resolve()
    run = {"flow": str(Path(flow).resolve()) if flow is not None else str(next(iter(targets.values())).__globals__.get("__file__", "")), "started": time.strftime("%Y-%m-%d %H:%M:%S"), "inputs": {}, "targets": [{"name": n, "doc": " ".join((f.__doc__ or "").split()), "status": "pending", "seconds": None, "error": None} for n, f in targets.items()]}
    if only is not None and record.exists():  # the steps the last run recorded and this one doesn't run
        old = json.loads(record.read_text())
        last = {t["name"]: t for t in old.get("targets", []) if t}
        run["targets"] = [last[t["name"]] if t["name"] not in only and t["name"] in last else t for t in run["targets"]]
        run["inputs"], run["board"] = old.get("inputs", {}), old.get("board")
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps(run, indent=1))
    if flow is not None:
        remember(flow, record.parent)
    failed = None
    for i, (name, function) in enumerate(targets.items()):
        if only is not None and name not in only:
            continue
        entry = run["targets"][i]
        start = time.monotonic()
        first = log.FILE["lines"]
        log.info("flow", f"{name}: {entry['doc'].split('. ')[0]}")
        log.COUNTS.update(INFO=0, WARN=0, ERROR=0, fail=0)
        log.STEP = []
        try:
            with log.capture("layz"):
                function()
            # it ran: ok, or with warnings (its tools warned), or with errors (checks failed,
            # its tools reported errors); a crash is "failed"
            entry["errors"], entry["warnings"] = log.COUNTS["fail"] + log.COUNTS["ERROR"], log.COUNTS["WARN"]
            entry["status"] = "errors" if entry["errors"] else "warnings" if entry["warnings"] else "ok"
        except Skip as e:
            entry["status"], entry["error"] = "skipped", str(e)
        except (Exception, SystemExit) as e:  # a target stops with SystemExit or any error
            entry["status"], entry["error"] = "failed", str(e) or type(e).__name__
            failed = name
        entry["seconds"] = round(time.monotonic() - start, 2)
        if failed:
            for line in entry["error"].splitlines():
                log.error("flow", line)
            log.error("flow", f"{name}: failed after {entry['seconds']:.0f} s")
        elif entry["status"] == "skipped":
            log.warn("flow", f"{name}: skipped: {entry['error']}")
        else:
            say = log.warn if entry["status"] != "ok" else log.info
            say("flow", f"{name}: {entry['status']} in {entry['seconds']:.0f} s" + (f" ({entry['errors']} errors, {entry['warnings']} warnings)" if entry["status"] != "ok" else ""))
        entry["log"] = [first, log.FILE["lines"]]  # its lines in run.log
        folder = record.parent / name
        found = _found(folder)  # what its tools read and made, for the report
        if "board" in found:
            run["board"] = found.pop("board")
        run["inputs"].update(found)
        folder.mkdir(parents=True, exist_ok=True)  # its own log, among the step's files
        (folder / "log.txt").write_text("\n".join(log.STEP) + "\n")
        log.STEP = None
        record.write_text(json.dumps(run, indent=1))
        if failed:
            break
    return failed


def resolve(design: str) -> Path:
    """A design's flow.py: ``design``, its path."""
    flow = Path(design)
    if not (flow.is_file() and flow.suffix == ".py"):
        raise SystemExit(f"no flow {design}: give the path to a flow.py")
    return flow


INDEX = Path.home() / ".cache" / "layz" / "runs.json"  # each flow file's results folder, as its last run had it


def remember(flow: Path, folder: Path) -> None:
    """Note where ``flow``'s run went (results/ in the folder it ran in), for --report and --view."""
    try:
        runs = json.loads(INDEX.read_text()) if INDEX.exists() else {}
    except ValueError:
        runs = {}
    runs[str(flow.resolve())] = str(folder.resolve())
    INDEX.parent.mkdir(parents=True, exist_ok=True)
    INDEX.write_text(json.dumps(runs, indent=1))


def furthest(flow: Path) -> str:
    """The furthest step (in the flow's order) its last run completed (ok, warnings or errors): what
    `layz --view FLOW` shows without --step."""
    found = load(flow)
    record = results_of(found, flow) / "run.json"
    done = {t["name"] for t in json.loads(record.read_text()).get("targets", []) if t and t.get("status") in ("ok", "warnings", "errors")} if record.exists() else set()
    finished = [n for n in found if n in done]
    if not finished:
        raise SystemExit(f"{flow}: its last run completed no step yet: layz --run {flow}")
    return finished[-1]


def default_results(flow: Path | None = None) -> Path:
    """Where a run goes: results/ in the folder layz runs in (wherever the flow file lies)."""
    return Path.cwd() / RESULTS


def results_of(found: dict[str, Callable[[], dict | None]], flow: Path) -> Path:
    """Where the flow's last run went (remembered in INDEX), else results/ here (default_results)
    where a run is there. Exits where it has never run."""
    try:
        folder = json.loads(INDEX.read_text()).get(str(flow.resolve())) if INDEX.exists() else None
    except ValueError:
        folder = None
    if folder is not None:
        return Path(folder)
    if (default_results(flow) / "run.json").exists():
        return default_results(flow)
    raise SystemExit(f"{flow} has not run yet: layz --run {flow}")


def run(flow: Path, start: str | None = None, stop: str | None = None) -> int:
    """The flow's steps from ``start`` (the first: a new run; a later one: the last run resumed
    there) to ``stop`` (the last), both included. The run is recorded in results/ in the folder
    layz runs in (run.json, run.log), and written as a report (report.html, report.md) next to it."""
    found = load(flow)
    names = list(found)
    log.info("flow", f"{flow}: {len(found)} steps: {', '.join(found)}")
    for given in (start, stop):
        if given is not None and given not in found:
            raise SystemExit(f"{flow}: no step {given} (its steps: {', '.join(names)})")
    first = names.index(start) if start else 0
    last = names.index(stop) if stop else len(names) - 1
    if first > last:
        raise SystemExit(f"{flow}: --from {names[first]} comes after --to {names[last]} (the steps: {', '.join(names)})")
    only = None if (first, last) == (0, len(names) - 1) else set(names[first : last + 1])
    if only is not None:
        kept = [n for n in names if n not in only]
        log.info("flow", f"running {', '.join(n for n in names if n in only)}; {', '.join(kept)} keep{'s' if len(kept) == 1 else ''} the last run's results")
    # the log goes to run.log in the results folder: kept in memory until the run ends
    import io

    buffer = io.StringIO()
    log.FILE.update(file=buffer, lines=0)
    try:
        failed = run_targets(found, None, only, flow)
    finally:
        text = buffer.getvalue()
        log.FILE.update(file=None, lines=0)
    folder = default_results(flow)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "run.log").write_text(text)
    record = folder / "run.json"
    ran_record = json.loads(record.read_text()) if record.exists() else {"targets": []}
    ran = [t for t in ran_record["targets"] if t and (only is None or t["name"] in only)]
    tally = {st: [t["name"] for t in ran if t["status"] == st] for st in ("errors", "warnings")}
    summary = f"stopped at {failed}" if failed else ("every step ran" if only is None else f"{', '.join(n for n in found if n in only)} ran") + "".join(f"; {', '.join(n)} with {st}" for st, n in tally.items() if n)
    (log.error if failed else log.warn if any(tally.values()) else log.info)("flow", f"{flow.resolve().parent.name}: {summary}; results in {record.parent}")
    write_report(flow, found, folder)
    return 1 if failed else 0


def open_report(flow: Path) -> int:
    """The report the flow's last run wrote (``layz --run`` writes it at its end: report.html next to
    its run.json), opened in the browser where this terminal has a display, its path said either
    way; 1 where the flow has no run or no report yet."""
    import webbrowser

    from layz import doctor

    folder = results_of(load(flow), flow)
    page = folder / "report.html"
    if not page.exists():
        log.error("flow", f"{flow.resolve().parent.name} has no report yet in {folder}: layz --run {flow}")
        return 1
    log.info("flow", f"report: {page.resolve()}")
    shown, _ = doctor._display()
    if shown:
        webbrowser.open(page.resolve().as_uri())
    else:
        log.warn("flow", "no display here: open the page above in a browser (or copy it to a machine with one)")
    return 0


def write_report(flow: Path, found: dict[str, Callable[[], None]] | None = None, folder: Path | None = None) -> int:
    """The flow's last run (in ``folder``, else where it went: results_of) written as its report
    (report.html, report.md, layz.report.run) next to its run.json, as ``layz --run`` does at its
    end; 1 where it has no run yet or the page could not be written."""
    found = found if found is not None else load(flow)
    folder = folder if folder is not None else results_of(found, flow)
    if not (folder / "run.json").exists():
        log.error("flow", f"{flow.resolve().parent.name} has no run yet in {folder}: layz --run {flow}")
        return 1
    try:
        from layz.report import run as page

        log.info("flow", f"report: {page.write(folder).resolve()}")
    except Exception as e:  # noqa: BLE001 (the run is done; only its page is missing)
        log.warn("flow", f"no report page: {e}")
        return 1
    return 0
