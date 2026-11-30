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
from pathlib import Path

from layz import figures
from layz.visual import layout as corelayout
from layz.visual import page as corereport
from layz.visual.page import Drawing, Report, Status, Step
from layz.visual.table import Table
from layz.report import drawing

STATUS = {"ok": Status.OK, "warnings": Status.WARNINGS, "errors": Status.ERRORS, "failed": Status.FAILED, "skipped": Status.SKIPPED, "pending": Status.NOT_RUN}
MOST_ROWS = 60  # a longer table: a check's cut to this many rows, a listing (no pass, no finding) left to its file
WIDEST = 680  # px a table may take: the page's left column at its full width (43rem; on a printed sheet 44rem)


def write(folder: Path) -> Path:
    """Write FOLDER/report.html and FOLDER/report.md (FOLDER: a run's, with its run.json); the
    page's path."""
    folder = Path(folder)
    doc = build(folder)
    drawn = folder / "report"  # the Markdown's figures, apart from the steps' own folders
    for old in drawn.glob("*.svg") if drawn.is_dir() else []:
        old.unlink()
    lines = corereport.markdown(doc, drawn).splitlines()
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
            tables.append(_inputs(run, folder))
            if source:
                tables.append(_stack(source))
                shown.append(_views("layout", "layout, from above", source, keys))
            elif Path(inputs.get("layout") or "").suffix == ".kicad_pcb":
                shown += _kicad(Path(inputs["layout"]), folder, "board")
            wide += _schematic(run, folder, tables)
        if t["name"] == board_step:  # the board HyperLynx simulates; its stack where no layout showed it
            tables += [_facts(on_board, run)] + ([] if source else [_stack(on_board)]) + _counts(on_board)
            shown.append(_views("board", "board, from above", on_board, keys))
        own = _tables(out)  # the step's own tables, whole: what its result counts
        tables += [part for table in own for part in _fitted(table)]
        if t.get("error") and len(t["error"]) > 90:  # longer than the summary holds: whole, here
            tables.append(Table(["error"], [{"error": t["error"]}]))
        marked = _marked(out, t["name"], source, on_board, keys, tables)
        shown += [marked] if marked else []
        shown += _figures(out)
        steps.append(Step(t["name"], STATUS.get(t["status"]), _result(t, own, folder), t.get("seconds"), tables, shown, wide))
    flow = _short(run.get("flow", ""), folder)
    return Report(title=folder.name, line=" · ".join(x for x in (flow, run.get("started", "")) if x), steps=steps, layers=tuple(keys))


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

    source = drawn(lay, lambda: draw.gds(lay, inputs["stack"])) if lay.suffix.lower() in (".gds", ".gds2", ".oas") and inputs.get("stack") else None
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
        process = stackfile.load(inputs["stack"]) if inputs.get("stack") else None
    except (FileNotFoundError, KeyError):
        process = None
    return Table(["fact", "value"], [{"fact": k, "value": v} for k, v in facts.board(b, process, Path(inputs["layout"]) if inputs.get("layout") else None)])


def _counts(b: dict) -> list[Table]:
    """The board's trace widths, via sizes and via spans, each with how many it has."""
    s = b["stats"]
    found = [("trace_width_mm", "tracks", s["trace_widths"]), ("via_pad_drill_mm", "vias", s["via_profiles"]), ("via_span", "vias", s["via_spans"])]
    return [Table([what, count], [{what: k, count: n} for k, n in rows[:MOST_ROWS]]) for what, count, rows in found if rows]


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


def _inputs(run: dict, folder: Path) -> Table:
    """What the flow's setup named: the flow, its layout, stack and schematic, the board it makes."""
    rows = [{"input": "flow", "file": _short(run.get("flow", ""), folder)}]
    rows += [{"input": k, "file": _short(str(v), folder)} for k, v in run.get("inputs", {}).items()]
    rows += [{"input": "board", "file": _short(run["board"], folder)}] if run.get("board") and "board" not in run.get("inputs", {}) else []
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


def _schematic(run: dict, folder: Path, tables: list[Table]) -> list[Drawing]:
    """The schematic the setup named (else the one beside a KiCad board): KiCad's drawing of each
    sheet; a netlist's nets as a table."""
    from layz.report import layout as draw

    inputs = run.get("inputs", {})
    lay = Path(inputs.get("layout") or "")
    sch = Path(inputs["schematic"]) if inputs.get("schematic") else lay.with_suffix(".kicad_sch") if lay.suffix == ".kicad_pcb" else Path()
    if sch.suffix == ".kicad_sch":
        return _kicad(sch, folder, "schematic")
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


def _fitted(table: Table) -> list[Table]:
    """A table as the page's left column holds it: itself, or where it is wider than WIDEST (a
    number stays on one line, so its column is as wide as its name), several tables one under
    another, as few as hold it and about as wide as each other, each with the columns that name
    a row (the first, and the second where no numbers stand before it). The page would scroll a
    wider table inside its column, and on paper let it run under the figures. The ``pass`` column
    (not shown: a row that failed is coloured) goes with every part."""
    from layz.visual.table import shown

    def width(column: str) -> float:
        cells = [shown(row.get(column)) for row in table.rows]
        longest = max((len(cell) for cell in cells), default=0) if table.numeric(column) else max((len(word) for cell in cells for word in cell.split()), default=0)
        return 8.0 * max(len(column), longest) + 17

    seen = [c for c in table.columns if c != "pass"]
    verdict = [c for c in table.columns if c == "pass"]
    keys = seen[: 1 if table.numeric(seen[0]) or len(seen) < 2 or table.numeric(seen[1]) else 2]
    rest = seen[len(keys) :]
    room = WIDEST - sum(width(c) for c in keys)
    if sum(width(c) for c in seen) <= WIDEST or len(rest) < 2:
        return [table]

    def packed(most: float) -> list[list[str]]:
        """The columns in order, a new part where the next would pass ``most`` px."""
        parts: list[list[str]] = [[]]
        for column in rest:
            if parts[-1] and sum(width(c) for c in parts[-1]) + width(column) > most:
                parts.append([])
            parts[-1].append(column)
        return parts

    parts = packed(room)
    for share in range(10, 21):  # as even as it gets without one part more
        even = packed(min(room, sum(width(c) for c in rest) / len(parts) * share / 10))
        if len(even) == len(parts):
            parts = even
            break
    return [Table(keys + part + verdict, [{c: row.get(c) for c in keys + part + verdict} for row in table.rows]) for part in parts]


def _tables(out: Path) -> list[Table]:
    """A step's tables: the CSVs in its own folder (a run's raw files below are none), in the
    order it wrote them, lists of findings last; without one another holds with more columns
    (DRC's rules.csv beside violations.csv). A table longer than MOST_ROWS: a check's or a
    list of findings is cut there, its last row saying how many more its file holds; a plain
    listing (every pin, every resistance) is left to its file."""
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
        checked = "pass" in head or "what" in head
        if len(rows) > MOST_ROWS and not checked:
            continue
        body = [dict(zip(head, (_cell(c) for c in row))) for row in rows[:MOST_ROWS]]
        if len(rows) > MOST_ROWS:
            body.append({head[0]: f"… {len(rows) - MOST_ROWS} more in {f.name}"})
        tables.append(Table(head, body))
    return tables


def _figures(out: Path) -> list:
    """A step's figures (the specs layz.figures wrote into its folder), those of one kind together
    (eye__D1, eye__D2, ...), kinds and pairs in the order the step made them."""
    specs = [f for f in _files(out, ".json") if (f.parent / (f.name[:-5] + ".svg")).is_file() and figures.is_spec(f)] if out.is_dir() else []
    kinds = list(dict.fromkeys(f.name[:-5].split("__")[0] for f in specs))
    found, names = [], set()
    for f in (f for kind in kinds for f in specs if f.name[:-5].split("__")[0] == kind):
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
