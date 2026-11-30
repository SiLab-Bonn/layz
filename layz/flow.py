"""`layz --design DESIGN`: a design's flow, its @target functions (its steps) run in order.

    layz --design ivtx_rdl                        designs/ivtx_rdl/flow.py, every step: a new run
    layz --design path/to/flow.py                 a flow elsewhere (or the folder with it)
    layz --design ivtx_rdl --to lvs               from the first step to lvs
    layz --design ivtx_rdl --from dc              the last run resumed at dc: setup (the inputs) again,
                                                  then dc to the last step; the steps before dc keep
                                                  what the last run recorded of them
    layz --design ivtx_rdl --from drc --to lvs    drc to lvs, the others as the last run left them

--from and --to name a step (a target); --to is optional (the last step). From a step after the
first, the run resumes the last one: where it stopped or failed, give that step.

At the end, the run's report is written, results/NAME/report.html (and report.md): open the page
in a browser as it is (`layz --design NAME --report` writes it again).

A design's flow.py defines each step as a function without arguments or return value,
decorated with ``@target``; the function names its own inputs (layout, stack, schematic) and
outputs, and does its work by calling layz's Python API, one module per tool, each the same way:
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
    def dc():
        \"\"\"DC drop of the 3 V rails.\"\"\"
        run.dc(BOARD, RESULTS / "dc", nets=["/3V_1", "/3V_2"], ...)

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

TARGETS: dict[str, Callable[[], None]] = {}


def target(function: Callable[[], None]) -> Callable[[], None]:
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


INPUTS = ("LAYOUT", "STACK", "SCHEMATIC")  # what a flow's setup names as its inputs, for the report


class Skip(Exception):
    """Raised by a target that can't run with these inputs (``raise Skip("no KiCad board")``):
    the run notes it as skipped, and goes on."""


def run_targets(targets: dict[str, Callable[[], None]], record: Path | None = None, only: set[str] | None = None) -> str | None:
    """Run every target in order (with ``only``, those of them); the name of the one that failed,
    if one did. With ``record``, write the run there as it goes (run.json: the targets with status
    and time, the inputs setup named), which the report shows; targets not run keep what the last
    run recorded of them."""
    last = {}
    if only is not None and record is not None and record.exists():
        last = {t["name"]: t for t in json.loads(record.read_text()).get("targets", [])}
    run = {"flow": "", "started": time.strftime("%Y-%m-%d %H:%M:%S"), "inputs": {}, "targets": [last.get(n) if only is not None and n not in only and n in last else {"name": n, "doc": " ".join((f.__doc__ or "").split()), "status": "pending", "seconds": None, "error": None} for n, f in targets.items()]}
    if record is not None:
        run["flow"] = str(next(iter(targets.values())).__globals__.get("__file__", ""))
    if record is not None:  # recorded from the start: every step pending, then each as it ends
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps(run, indent=1))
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
        if record is not None:  # and its own log, among the step's files
            folder = record.parent / name
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "log.txt").write_text("\n".join(log.STEP) + "\n")
        log.STEP = None
        if record is not None:
            g = function.__globals__
            run["inputs"] = {k.lower(): str(g[k]) for k in INPUTS if g.get(k) is not None}
            if g.get("BOARD") is not None:  # the board the flow makes for HyperLynx: an output
                run["board"] = str(g["BOARD"])
            record.parent.mkdir(parents=True, exist_ok=True)
            record.write_text(json.dumps(run, indent=1))
        if failed:
            break
    return failed


DESIGNS = Path(__file__).resolve().parents[1] / "designs"  # the designs that come with layz


def resolve(design: str) -> Path:
    """A design's flow.py: ``design`` as a path (a flow.py, or the folder with one), else the folder
    of that name under layz's designs/."""
    for candidate in (Path(design), DESIGNS / design):
        flow = candidate / "flow.py" if candidate.is_dir() else candidate
        if flow.is_file() and flow.suffix == ".py":
            return flow
    known = sorted(p.name for p in DESIGNS.iterdir() if (p / "flow.py").is_file()) if DESIGNS.is_dir() else []
    raise SystemExit(f"no design {design}: give a flow.py, the folder with one, or one of {', '.join(known)}")


def results_of(found: dict[str, Callable[[], None]], flow: Path) -> Path:
    """Where the flow puts its results: its RESULTS (best set from its own place, so that a run from
    anywhere writes to the same folder), else results/<the flow's folder> here."""
    results = next(iter(found.values())).__globals__.get("RESULTS")
    return Path(results) if results is not None else Path("results") / flow.resolve().parent.name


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
    record = results_of(found, flow) / "run.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    if only is not None:
        kept = [n for n in names if n not in only]
        if first > 0 and not record.exists():
            log.warn("flow", f"no last run in {record.parent} to resume: the steps before {names[first]} have no results")
        log.info("flow", f"running {', '.join(n for n in names if n in only)}; {', '.join(kept)} keep{'s' if len(kept) == 1 else ''} the last run's results")
    with open(record.parent / "run.log", "w") as f:
        log.FILE.update(file=f, lines=0)
        try:
            failed = run_targets(found, record, only)
        finally:
            log.FILE.update(file=None, lines=0)
    ran_record = json.loads(record.read_text()) if record.exists() else {"targets": []}
    ran = [t for t in ran_record["targets"] if t and (only is None or t["name"] in only)]
    tally = {st: [t["name"] for t in ran if t["status"] == st] for st in ("errors", "warnings")}
    summary = f"stopped at {failed}" if failed else ("every step ran" if only is None else f"{', '.join(n for n in found if n in only)} ran") + "".join(f"; {', '.join(n)} with {st}" for st, n in tally.items() if n)
    (log.error if failed else log.warn if any(tally.values()) else log.info)("flow", f"{flow.resolve().parent.name}: {summary}; results in {record.parent}")
    report(flow, found)
    return 1 if failed else 0


def report(flow: Path, found: dict[str, Callable[[], None]] | None = None) -> int:
    """The flow's last run written as its report (report.html, report.md, layz.report.run) next to its
    run.json; 1 where it has no run yet or the page could not be written."""
    found = found if found is not None else load(flow)
    folder = results_of(found, flow)
    if not (folder / "run.json").exists():
        log.error("flow", f"{flow.resolve().parent.name} has no run yet in {folder}: layz --design {flow.resolve().parent.name}")
        return 1
    try:
        from layz.report import run as page

        log.info("flow", f"report: {page.write(folder).resolve()}")
    except Exception as e:  # noqa: BLE001 (the run is done; only its page is missing)
        log.warn("flow", f"no report page: {e}")
        return 1
    return 0
