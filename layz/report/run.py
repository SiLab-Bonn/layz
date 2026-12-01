"""A design's run as a report, in the format FRIDA's flows write theirs (layz.visual.page): in the
run's folder, report.html (one page that needs nothing else: no script, nothing fetched, the
browser's own fonts, its light or dark scheme) and report.md (the same as Markdown, its figures'
SVG files in report/). Open the page in a browser as it is, from the file manager (a machine
mounted over SFTP too).

First a summary of the flow's steps (status, result, time), then each step as a row: at the left
its tables (the CSVs it wrote, the board's facts and stack), at the right what it made: its
figures (the specs layz.figures wrote), the layout from above and as solids, a check's findings
marked on the layout (a row of the check's table picks its marks), KiCad's drawing of a board;
under both, across the page, KiCad's drawing of the schematic.
"""

from __future__ import annotations

import csv
import json
import os
import re
from pathlib import Path

from layz import figures
from layz.report import drawing, export
from layz.visual import layout as corelayout
from layz.visual import page as corereport
from layz.visual.page import Drawing, Report, Status, Step, slug
from layz.visual.table import Table

# the kinds of a step's results (its figures' names before "__"), each a section of the step where
# it has several: these first, in this order, under these headings; any other kind after them as
# the step made it, its name its heading
KINDS = {"dc_voltage_drop": "Voltage drop", "dc_current_density": "Current density", "dc_via_current": "Via current", "dc_loss_map": "Loss", "dc_pin_voltage": "Pin voltages", "tdr": "TDR", "eye": "Eye", "waveforms": "Waveforms", "crosstalk": "Crosstalk", "sparams": "S-parameters"}
# the kind each of a step's tables (its CSV's name) goes with; a table of none stays in the step's
# own row (power integrity's per-net review)
TABLE_KIND = {"dc_drop": "dc_voltage_drop", "resistance": "dc_voltage_drop", "current_density": "dc_current_density", "dc_loss": "dc_loss_map", "pin_voltages": "dc_pin_voltage", "via_currents": "dc_via_current", "pins": "dc_pin_voltage", "tdr": "tdr", "eyes": "eye", "eyes_clk_cmd": "eye", "crosstalk": "crosstalk", "sparams": "sparams"}
LEFT_OUT = {"dc_pin_voltage"}  # figures a report leaves out (the pins' table holds their values)
TABLES_LEFT_OUT = {"resistance", "pins", "connectivity"}  # tables a report leaves to their files (the per-net table has each net's R min and max; pin_voltages the worst pins; connectivity: the HyperLynx board's pins its copper misses)
WIDE_TABLES = {"dc_config"}  # tables across the page under the step's own row: a setup's overview
TITLES = {"sparams": "S-parameters", "board": "Mechanical analysis"}  # headings other than a step's name in words
ACRONYMS = {"drc": "DRC", "lvs": "LVS", "pex": "PEX", "dc": "DC", "si": "SI", "pi": "PI", "tdr": "TDR", "hyp": "HyperLynx"}

STATUS = {"ok": Status.OK, "warnings": Status.WARNINGS, "errors": Status.ERRORS, "failed": Status.FAILED, "skipped": Status.SKIPPED, "pending": Status.NOT_RUN}
MOST_ROWS = 60  # a longer table cut to this many rows, its last saying how many more its file holds


def title(name: str) -> str:
    """A step's name as its heading: words, its acronyms in capitals (power_integrity: Power
    integrity; drc: DRC; sparams: S-parameters; board: Mechanical analysis)."""
    if name in TITLES:
        return TITLES[name]
    words = " ".join(ACRONYMS.get(word, word) for word in name.split("_"))
    return words[:1].upper() + words[1:]


def anchor(name: str) -> str:
    """A step's place on its report page (report.html#<anchor>)."""
    return slug(title(name))


def write(folder: Path) -> Path:
    """Write FOLDER/report.html and FOLDER/report.md (FOLDER: a run's, with its run.json), and for
    slides and papers every figure as SVG and PDF in FOLDER/report/ and every table as LaTeX in
    FOLDER/report/tables/ (layz.report.export); the page's path."""
    folder = Path(folder)
    doc = build(folder)
    drawn = folder / "report"  # the Markdown's figures, apart from the steps' own folders
    for old in [*drawn.glob("*.svg"), *drawn.glob("*.pdf")] if drawn.is_dir() else []:
        old.unlink()
    drawn.mkdir(parents=True, exist_ok=True)
    lines = corereport.markdown(doc, drawn, pdf=True).splitlines()  # each plot's PDF beside its SVG
    export.drawings(drawn)  # and each drawing's (layouts, the schematic): for slides and papers
    export.tables(doc, drawn / "tables")  # every table as LaTeX
    for i, line in enumerate(lines):  # its images: in report/
        if line.startswith("![") and line.endswith(".svg)"):
            at = line.rindex("](") + 2
            lines[i] = f"{line[:at]}{drawn.name}/{line[at:]}"
    (folder / "report.md").write_text("\n".join(lines) + "\n")
    page = folder / "report.html"
    page.write_text(corereport.html(doc))
    return page


def build(folder: Path) -> Report:
    """A run's folder as a report: its steps in the flow's order, each with its tables and what it
    made."""
    run = json.loads((folder / "run.json").read_text())
    inputs = run.get("inputs", {})
    targets = [t for t in run.get("targets", []) if t]
    source, on_board = _layouts(run)
    hyp = Path(run.get("board") or inputs.get("board") or "")
    board_step = next((t["name"] for t in targets if t["name"] in hyp.parts), "board") if on_board else None
    keys: list[str] = []
    steps = []
    for index, t in enumerate(targets):
        out = folder / t["name"]
        tables: list[Table] = []
        shown: list = []
        wide: list = []  # under both columns, across the page: a schematic's sheets
        if index == 0:  # setup: the inputs it named
            tables.append(_inputs(run, folder, source))
            if source:
                tables.append(_stack(source))
                shown.append(_views("layout", "layout, from above", source, keys))
            elif Path(inputs.get("layout") or "").suffix == ".kicad_pcb":
                shown += _kicad(Path(inputs["layout"]), folder, "board")
            wide += _schematic(run, folder, tables)
        if t["name"] == board_step:  # the board HyperLynx simulates; its stack where no layout showed it
            tables += [_facts(on_board, run)] + ([] if source else [_stack(on_board)])
            shown.append(_views("board", "board, from above", on_board, keys))
        named = _tables(out)  # the step's own tables, whole: what its result counts
        own = [table for _, table in named]
        wide += [table for stem, table in named if stem in WIDE_TABLES]
        named = [(stem, table) for stem, table in named if stem not in WIDE_TABLES]
        made = _figures(out)
        kinds = _kinds(made, named)
        sections = []
        if len(kinds) > 1:  # several kinds of results: a section each, its tables beside its figures
            for kind in kinds:
                mine = [table for stem, table in named if TABLE_KIND.get(stem) == kind]
                figs = [spec for spec in made if spec.name.split("__")[0] == kind]
                sections.append(Step(KINDS.get(kind, kind.replace("_", " ")), tables=mine, shown=list(figs), tabs=_nets(kind, figs)))
            named = [(stem, table) for stem, table in named if TABLE_KIND.get(stem) not in kinds]
            made = []
        tables += [table for _, table in named]  # in the tables' column, at its width
        if t.get("error") and len(t["error"]) > 90:  # longer than the summary holds: whole, here
            tables.append(Table(["error"], [{"error": t["error"]}]))
        marked = _marked(out, t["name"], source, on_board, keys, tables + [w for w in wide if isinstance(w, Table)])
        shown += [marked] if marked else []
        shown += made
        tabs = _nets(kinds[0], made) if len(kinds) == 1 else {}
        steps.append(Step(title(t["name"]), STATUS.get(t["status"]), _result(t, own, folder), t.get("seconds"), tables, shown, wide, tabs=tabs, sections=sections))
    flow = _short(run.get("flow", ""), folder)
    return Report(title=Path(run["flow"]).parent.name if run.get("flow") else folder.name, line=" · ".join(x for x in (flow, run.get("started", "")) if x), steps=steps, layers=tuple(keys))


def _kinds(made: list, named: list[tuple[str, Table]]) -> list[str]:
    """The kinds of a step's results: its figures' (their names before "__") and those its tables
    go with (TABLE_KIND), KINDS' first in its order, then the others as the step made them."""
    found = list(dict.fromkeys([spec.name.split("__")[0] for spec in made] + [TABLE_KIND[stem] for stem, _ in named if stem in TABLE_KIND]))
    return sorted(found, key=lambda kind: list(KINDS).index(kind) if kind in KINDS else len(KINDS) + found.index(kind))


def _nets(kind: str, figs: list) -> dict[str, str]:
    """A kind's figures behind a selector of their nets (``<kind>__<net>``), where it has several."""
    return {kind: KINDS.get(kind, kind)} if len(figs) > 1 and any("__" in spec.name for spec in figs) else {}


# ------------------------------------------------------------------------------------- layouts


def _layouts(run: dict) -> tuple[dict | None, dict | None]:
    """The run's layouts, read: its input where that is a GDS on a stack (layz.report.layout.gds),
    and the board HyperLynx simulates (layz.report.board.read of its .hyp); None where there is none.
    Each with ``drawn``: its shapes for the drawings (layz.report.drawing.board)."""
    from layz import log
    from layz.report import board as boardfile
    from layz.report import layout as draw

    inputs = run.get("inputs", {})
    lay, hyp = Path(inputs.get("layout") or ""), Path(run.get("board") or inputs.get("board") or "")

    def drawn(path: Path, read) -> dict | None:
        if not path.is_file():
            return None
        try:
            b = read()
            b["drawn"] = drawing.board(b)
            return b
        except Exception as e:  # noqa: BLE001 (a layout that can't be read or drawn: the report stands without it)
            log.warn("layz", f"report: no drawing of {path.name}: {e}")
            return None

    source = drawn(lay, lambda: draw.gds(lay, inputs["stack"])) if lay.suffix.lower() in (".gds", ".gds2", ".oas") and isinstance(inputs.get("stack"), dict) else None  # a run from before stacks were inline (a stack file named): no drawing
    return source, drawn(hyp, lambda: boardfile.read(hyp))


def _views(name: str, about: str, b: dict, keys: list[str]) -> Drawing:
    """A layout's drawings (from above, as solids, behind a switch, under its layers' legend)."""
    keys += [key for key in b["drawn"].keys if key not in keys]
    page, file = drawing.views(name, b["drawn"])
    return Drawing(name, about, page, file)


def _marked(out: Path, name: str, source: dict | None, on_board: dict | None, keys: list[str], tables: list[Table]) -> Drawing | None:
    """A check's findings (the step's markers.json) marked on the layout they are on, and the
    step's tables tied to the marks (``Table.link``; layz.visual.pick): a table that lists the
    findings one by one (a ``what`` column) by each finding's text, so that a row picks its own
    marks; a table of rules or kinds (its first column) by the rule, a row all of its marks."""
    if not (out / "markers.json").is_file():
        return None
    found = json.loads((out / "markers.json").read_text())
    b = on_board if found.get("on") == "board" else source or on_board
    if not found.get("boxes") or b is None:
        return None
    rules, texts = {str(m["rule"]) for m in found["boxes"]}, {m.get("what") for m in found["boxes"]}
    listed: set[str] = set()
    for table in tables:
        if "what" in table.columns:
            mine = {row["what"] for row in table.rows if isinstance(row.get("what"), str)} & texts
            listed |= mine
            table.link = "what" if mine else table.link
        elif table.columns and {str(row.get(table.columns[0])) for row in table.rows} & rules:
            table.link = table.columns[0]
    keys += [key for key in b["drawn"].keys if key not in keys]
    page, file, picked = drawing.marked(found["boxes"], b["drawn"], listed)
    return Drawing(f"{name}-findings", f"{name}: findings on the layout", page, file, keys=picked)


def _stack(b: dict) -> Table:
    """A layout's stack, top to bottom, each copper layer with the name the drawings' legend gives it."""
    named = {own: corelayout.title(key) for key, own in b["drawn"].names.items()}
    rows = [{"layer": l["name"], "type": l["type"], "thickness_um": round(l["thickness_mm"] * 1000, 3), "er": l["er"], "material": l["material"] or None, "drawn": named.get(l["name"])} for l in b["stackup"]]
    return Table(["layer", "type", "thickness_um", "er", "material", "drawn"], rows)


def _facts(b: dict, run: dict) -> Table:
    """The board's facts (layz.report.facts), with the run's stack and GDS."""
    from layz import stack as stackfile
    from layz.report import facts

    inputs = run.get("inputs", {})
    try:
        process = stackfile.load(inputs["stack"]) if isinstance(inputs.get("stack"), dict) else None
    except (FileNotFoundError, KeyError):
        process = None
    return Table(["fact", "value"], [{"fact": k, "value": v} for k, v in facts.board(b, process, Path(inputs["layout"]) if inputs.get("layout") else None)])


# ------------------------------------------------------------------------------------- inputs


def _short(path: str, folder: Path) -> str:
    """A path as the report names it: from the run's folder, or from the clone it lies in
    (results/NAME's), where it is inside; else whole."""
    if not path or not os.path.isabs(path):
        return path
    for root in (folder.resolve(), folder.resolve().parent.parent):
        if root in Path(path).parents:
            return os.path.relpath(path, root)
    return path


def _inputs(run: dict, folder: Path, source: dict | None = None) -> Table:
    """What the flow's setup named: the flow and every file it reads (its layout, schematic, the
    source of its HyperLynx board, models), its stack (in the flow); not the board the flow makes
    (an output: the mechanical analysis shows it); and the layout's pins (its labels: each names the net of the pad it stands on)."""
    rows = [{"input": "flow", "file": _short(run.get("flow", ""), folder)}]
    rows += [{"input": k, "file": f"in the flow ({v.get('name', '')})" if isinstance(v, dict) else _short(str(v), folder)} for k, v in run.get("inputs", {}).items()]
    if source is not None:
        labels = [label["text"] for label in source.get("labels", [])]
        rows.append({"input": "pins", "file": f"{len(labels)} in the layout, on {len(set(labels))} nets"})
    return Table(["input", "file"], rows)


def _kicad(src: Path, folder: Path, kind: str) -> list[Drawing]:
    """KiCad's drawings of a schematic's sheets or of a board, light and dark (made with kicad-cli
    into the run's web/ folder, kept there)."""
    from layz.report import layout as draw

    if not src.is_file():
        return []
    pages = draw.drawings(src, folder / "kicad" / kind)
    made = []
    for i, light in enumerate(pages["light"]):
        dark = pages["dark"][i] if i < len(pages["dark"]) else None
        about = f"{kind}: {light.stem}"
        made.append(Drawing(f"kicad-{kind}-{light.stem}" if len(pages["light"]) > 1 else f"kicad-{kind}", about, drawing.kicad(light, dark, about, wide=kind == "schematic"), light.read_text(errors="replace")))
    return made


def _drawn(sch: Path, folder: Path) -> list[Drawing]:
    """A KiCad schematic drawn here (layz.report.schematic: the page's colours, cropped to what it
    draws, a net under the pointer lit here and its pads on the layout beside it), its sub-sheets
    after it; KiCad's own drawing of it where it cannot be read."""
    from layz import log
    from layz.report import schematic

    files, made = [sch], []
    for path in files:  # the sheet, then each sheet it holds, once
        try:
            sheet = schematic.read(path)
        except Exception as e:  # noqa: BLE001 (not drawn here: KiCad's drawing stands in)
            log.warn("layz", f"report: {path.name} not drawn here ({type(e).__name__}: {e}); KiCad's drawing of it instead")
            return _kicad(sch, folder, "schematic")
        name = "schematic" if path == sch else f"schematic-{path.stem}"
        made.append(Drawing(name, f"schematic: {path.stem}", schematic.svg(sheet), schematic.svg(sheet, standalone=True)))
        files += [found for found in schematic.sheet_files(path) if found not in files]
    return made


def _schematic(run: dict, folder: Path, tables: list[Table]) -> list[Drawing]:
    """The schematic the setup named (else the one beside a KiCad board): KiCad's drawing of each
    sheet; a netlist's nets as a table."""
    from layz.report import layout as draw

    inputs = run.get("inputs", {})
    lay = Path(inputs.get("layout") or "")
    sch = Path(inputs["schematic"]) if inputs.get("schematic") else lay.with_suffix(".kicad_sch") if lay.suffix == ".kicad_pcb" else Path()
    if sch.suffix == ".kicad_sch":
        return _drawn(sch, folder)
    if sch.is_file():
        nets = [{"net": n["net"], "pins": " ".join(n["pins"])} for n in draw.netlist(sch)]
        tables += [Table(["net", "pins"], nets)] if 0 < len(nets) <= MOST_ROWS else []
    return []


# ------------------------------------------------------------------------- tables, figures


def _files(folder: Path, suffix: str) -> list[Path]:
    """A step's files with this suffix, as it wrote them (oldest first), without HyperLynx's board
    copies (each run's board/ holds the whole project: slow to walk, and nothing to show)."""
    found = []
    for root, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d != "board" and not d.startswith("."))
        found += [Path(root) / n for n in sorted(names) if n.endswith(suffix)]
    return sorted(found, key=lambda f: f.stat().st_mtime)


def _cell(text: str):
    """A CSV's cell as its value: a truth, a number, else its text (none where empty)."""
    if text in ("True", "False"):
        return text == "True"
    for number in (int, float):
        try:
            return number(text)
        except ValueError:
            pass
    return text or None


def _tables(out: Path) -> list[tuple[str, Table]]:
    """A step's tables: the CSVs in its own folder (a run's raw files below are none), in the
    order it wrote them, lists of findings last; without one another holds with more columns
    (DRC's rules.csv beside violations.csv). A table longer than MOST_ROWS is cut there, its last
    row saying how many more its file holds."""
    if not out.is_dir():
        return []
    read = []
    for f in sorted((f for f in out.glob("*.csv") if f.stat().st_size < 64_000), key=lambda f: f.stat().st_mtime):
        with open(f, newline="") as fh:
            rows = list(csv.reader(fh))
        if len(rows) > 1 and len(rows[0]) <= 30:
            read.append((f, rows[0], rows[1:]))
    covered = lambda small, big: small is not big and len(small[2]) == len(big[2]) and len(small[1]) < len(big[1]) and all(c in big[1] for c in small[1])
    kept = [t for t in read if not any(covered(t, other) for other in read)]
    kept.sort(key=lambda t: "what" in t[1])
    tables = []
    for f, head, rows in kept:
        if f.stem in TABLES_LEFT_OUT:
            continue
        body = [dict(zip(head, (_cell(c) for c in row))) for row in rows[:MOST_ROWS]]
        if len(rows) > MOST_ROWS:
            body.append({head[0]: f"… {len(rows) - MOST_ROWS} more in {f.name}"})
        tables.append((f.stem, Table(head, body)))
    return tables


def _figures(out: Path) -> list:
    """A step's figures (the specs layz.figures wrote into its folder), those of one kind together
    (eye__D1, eye__D2, ...), kinds and pairs in the order the step made them."""
    specs = [f for f in _files(out, ".json") if (f.parent / (f.name[:-5] + ".svg")).is_file() and figures.is_spec(f)] if out.is_dir() else []
    kinds = list(dict.fromkeys(f.name[:-5].split("__")[0] for f in specs))
    found, names = [], set()
    natural = lambda f: [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", f.name[:-5].partition("__")[2])]
    for f in (f for kind in kinds for f in sorted((f for f in specs if f.name[:-5].split("__")[0] == kind), key=natural)):
        if f.name[:-5].split("__")[0] in LEFT_OUT:
            continue
        spec = figures.read(f)
        if spec.name in names:  # one name in two of the step's folders: told apart by its folder
            spec.name = f"{f.parent.name}-{spec.name}"
        names.add(spec.name)
        found.append(spec)
    return found


def _result(t: dict, tables: list[Table], folder: Path) -> str:
    """A step's result in a few words: why it failed or was skipped (a file of the run named from
    its folder); else what its checks found (DRC: violations per rule; LVS: each kind of finding;
    any other table with a pass column: how many of its rows fail)."""
    if t["status"] in ("failed", "skipped"):
        first = (t.get("error") or "").replace(f"{folder.resolve()}{os.sep}", "").strip().splitlines()[0] if (t.get("error") or "").strip() else ""
        return first if len(first) <= 90 else first[:89] + "…"
    said, checks, failed = [], 0, 0
    for table in tables:
        if "pass" not in table.columns:
            continue
        if table.columns == ["rule", "violations", "pass"]:
            counts = [row["violations"] for row in table.rows if isinstance(row.get("violations"), int)]
            said.append(f"{sum(counts)} violations in {sum(1 for c in counts if c)} of {len(counts)} rules")
        elif table.columns == ["check", "count", "pass"]:
            said.append(", ".join(f"{row['count']} {row['check']}" for row in table.rows if row.get("pass") is False) or "clean")
        else:
            checks += sum(1 for row in table.rows if isinstance(row.get("pass"), bool))
            failed += table.failed()
    if checks:
        said.append(f"{failed} of {checks} checks fail" if failed else f"{checks} checks pass")
    return "; ".join(said)
