"""`layz --run FLOW`: a design's flow, its @target functions (its steps) run in order. FLOW is the
path to its flow.py.

    layz --run designs/ivtx_rdl/flow.py                       every step: a new run
    layz --run designs/ivtx_rdl/flow.py --to lvs              from the first step to lvs
    layz --run designs/ivtx_rdl/flow.py --from dc             the last run resumed at dc: setup (the
                                                              inputs) again, then dc to the last
                                                              step; the steps before dc keep what
                                                              the last run recorded of them
    layz --run designs/ivtx_rdl/flow.py --from drc --to lvs   drc to lvs, the others as the last
                                                              run left them

--from and --to name a step (a target); --to is optional (the last step). From a step after the
first, the run resumes the last one: where it stopped or failed, give that step.

At the end, the run's report is written next to its run.json (report.html, report.md): open the
page in a browser as it is (`layz --report FLOW` writes it again).

A design's flow.py has no module-level names: each step is a function without arguments,
decorated with ``@target``, that names everything it uses itself (its paths, pins, models,
limits), even where that repeats another step. The first step, setup, returns where the run goes
and its inputs, ``{"results": folder, "layout": ..., "stack": ..., "schematic": ...}``; a step that
makes the board HyperLynx simulates returns ``{"board": path}``; the run records these (run.json)
for the report. A step does its work by calling layz's Python API, one module per tool, each the
same way:
``run`` runs the tool into a folder with every option given, ``analysis`` checks the results
against limits (a table, printed and written as CSV), ``plots`` plots them as figure specs (layz.figures):

    layz.drc.run / analysis                       design rules (gdscheck; KiCad's for boards)
    layz.lvs.run / analysis                       connectivity vs the schematic
    layz.gds2hyp                                  the board for HyperLynx
    layz.pex.run / analysis / plots               capacitance matrix (FasterCap)
    layz.field.run                                E-field and potential of a pex run
    layz.hyperlynx.run / analysis / plots         DC drop, SI, crosstalk, S-parameters

    from layz.flow import target
    from layz.hyperlynx import run

    @target
    def setup():
        \"\"\"The inputs.\"\"\"
        results = Path(__file__).resolve().parent / "results"
        ...
        return {"results": results, "layout": layout, "stack": stack, "schematic": sch}

    @target
    def dc():
        \"\"\"DC drop of the 3 V rails.\"\"\"
        results = Path(__file__).resolve().parent / "results"
        run.dc(results / "board" / "my_board.hyp", results / "dc", sources={...}, loads={...}, ...)

The targets run in file order; the run stops at the first that fails. A target that can't run
with the inputs it has raises ``Skip(why)``: noted as skipped, and the run goes on.
"""

from __future__ import annotations

import importlib.util
import json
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


def load(flow: Path) -> dict[str, Callable[[], None]]:
    """Import a flow file (its targets register themselves) and return its targets in order."""
    TARGETS.clear()
    spec = importlib.util.spec_from_file_location(f"layz_flow_{flow.parent.name}", flow)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    if not TARGETS:
        raise SystemExit(f"{flow}: no @target functions")
    return dict(TARGETS)


CURRENT: dict = {}  # the run under way: its run.json record ("run") and what its steps returned ("given")


def _plain(value):
    """A setup's value as run.json keeps it: paths as text, inside dicts and lists too."""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value if isinstance(value, (str, int, float, bool)) or value is None else str(value)


def inputs() -> dict:
    """What this run's steps have returned so far, by name: setup's inputs (every external file a
    flow uses, its stack) and later steps' outputs (the board); a step a run with --from left out
    as the last run recorded it. Paths as Paths, the rest (a stack's content) as given. A flow's
    steps read their files from it, so setup alone names them:

        @target
        def drc():
            given = inputs()
            drc_run.drc(given["layout"], given["results"] / "drc", ...)
    """
    run = CURRENT.get("run")
    if run is None:
        raise SystemExit("layz.flow.inputs(): no run under way (a flow's steps call it while layz --run runs them)")
    found = {k: Path(v) if isinstance(v, str) else v for k, v in run.get("inputs", {}).items()}
    if run.get("board"):
        found["board"] = Path(run["board"])
    return found | CURRENT.get("given", {})


class Skip(Exception):
    """Raised by a target that can't run with these inputs (``raise Skip("no KiCad board")``):
    the run notes it as skipped, and goes on."""


def run_targets(targets: dict[str, Callable[[], dict | None]], record: Path | None = None, only: set[str] | None = None, flow: Path | None = None) -> str | None:
    """Run every target in order (with ``only``, those of them); the name of the one that failed,
    if one did. The first (setup) returns the results folder and the inputs; with ``record`` (or,
    without, in the folder setup returns), write the run there as it goes (run.json: the targets
    with status and time, the inputs, the board), which the report shows; targets not run keep what
    the last run recorded of them. ``flow``: the flow file, remembered with its results folder."""
    run = {"flow": str(next(iter(targets.values())).__globals__.get("__file__", "")), "started": time.strftime("%Y-%m-%d %H:%M:%S"), "inputs": {}, "targets": [{"name": n, "doc": " ".join((f.__doc__ or "").split()), "status": "pending", "seconds": None, "error": None} for n, f in targets.items()]}

    def start_record(at: Path) -> None:  # the steps the last run there recorded and this one doesn't run; pending from here
        last = {t["name"]: t for t in json.loads(at.read_text()).get("targets", [])} if only is not None and at.exists() else {}
        run["targets"] = [last.get(t["name"]) if only is not None and t["name"] not in only and t["name"] in last else t for t in run["targets"]]
        if only is not None and at.exists():
            old = json.loads(at.read_text())
            run["inputs"], run["board"] = old.get("inputs", {}), old.get("board")
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_text(json.dumps(run, indent=1))

    CURRENT.clear()
    CURRENT.update(run=run, given={})
    if record is not None:  # recorded from the start: every step pending, then each as it ends
        start_record(record)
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
        returned = None
        try:
            with log.capture("layz"):
                returned = function()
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
        out = returned if isinstance(returned, dict) else {}
        if record is None:  # after the first step: where setup said the run goes (else the default)
            record = (Path(out["results"]) if out.get("results") is not None else default_results(flow)).resolve() / "run.json"
            start_record(record)
            if flow is not None:
                remember(flow, record.parent)
        CURRENT["given"].update({k: v for k, v in out.items() if v is not None})  # for the steps after it (inputs())
        # what setup names, for the report and a later run with --from: paths as text, a stack's content as it is
        run["inputs"].update({k: _plain(v) for k, v in out.items() if k not in ("results", "board") and v is not None})
        if out.get("board") is not None:  # the board the flow makes for HyperLynx: an output
            run["board"] = str(out["board"])
        if record is not None:  # its own log, among the step's files
            folder = record.parent / name
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "log.txt").write_text("\n".join(log.STEP) + "\n")
        log.STEP = None
        if record is not None:
            record.parent.mkdir(parents=True, exist_ok=True)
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
    """Note where ``flow``'s run went (its setup's results folder), for --report and --view."""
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


def default_results(flow: Path | None) -> Path:
    """Where a run goes when its setup returns no results folder: results/ beside the flow file."""
    return flow.resolve().parent / "results" if flow is not None else Path("results")


def results_of(found: dict[str, Callable[[], dict | None]], flow: Path) -> Path:
    """Where the flow's runs go: the results folder its setup returned on its last run (remembered
    in INDEX), else the default (default_results) where a run is there. Exits where it has never
    run."""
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
    there, setup, the first, run again for its inputs) to ``stop`` (the last), both included. The
    run is recorded in the flow's results folder (``results_of``), run.json, and written as a report
    (report.html, report.md) next to it."""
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
    only = None if (first, last) == (0, len(names) - 1) else {names[0], *names[first : last + 1]}
    if only is not None:
        kept = [n for n in names if n not in only]
        log.info("flow", f"running {', '.join(n for n in names if n in only)}; {', '.join(kept)} keep{'s' if len(kept) == 1 else ''} the last run's results")
    # the log goes to run.log in the results folder setup returns: kept in memory until then
    import io

    buffer = io.StringIO()
    log.FILE.update(file=buffer, lines=0)
    try:
        failed = run_targets(found, None, only, flow)
    finally:
        text = buffer.getvalue()
        log.FILE.update(file=None, lines=0)
    try:
        folder = results_of(found, flow)
    except SystemExit:  # setup never said (it failed first): the log stays on the terminal
        return 1
    (folder / "run.log").write_text(text)
    record = folder / "run.json"
    ran_record = json.loads(record.read_text()) if record.exists() else {"targets": []}
    ran = [t for t in ran_record["targets"] if t and (only is None or t["name"] in only)]
    tally = {st: [t["name"] for t in ran if t["status"] == st] for st in ("errors", "warnings")}
    summary = f"stopped at {failed}" if failed else ("every step ran" if only is None else f"{', '.join(n for n in found if n in only)} ran") + "".join(f"; {', '.join(n)} with {st}" for st, n in tally.items() if n)
    (log.error if failed else log.warn if any(tally.values()) else log.info)("flow", f"{flow.resolve().parent.name}: {summary}; results in {record.parent}")
    write_report(flow, found)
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


def write_report(flow: Path, found: dict[str, Callable[[], None]] | None = None) -> int:
    """The flow's last run written as its report (report.html, report.md, layz.report.run) next to its
    run.json, as ``layz --run`` does at its end; 1 where it has no run yet or the page could not be
    written."""
    found = found if found is not None else load(flow)
    folder = results_of(found, flow)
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
