"""The report every flow writes, in one format: a title, a line of its conditions, a summary of
its steps (each one's status, result and time), then each step as a row, its tables at the left
and what it made at the right (plots, a layout's views, a netlist). A narrow page shows one
column, a step's tables first; so does every page of a report of one column (``Report.columns``).

A report is written twice from one description (``Report``): as Markdown (``markdown``: pipe
tables and images of the figures' SVG files, readable as it is and by pandoc, for LaTeX too), and
as one HTML page that needs nothing else (``html``: the figures inline, the palette and every rule
inside it, no script, the browser's own fonts, following its light or dark scheme).
"""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field, replace
from enum import Enum, auto
from html import escape
from pathlib import Path

from . import Figure, Plot, Timing, code, layout, palette, pick, svg
from . import pdf as printing
from .code import Language
from .table import Table


class Status(Enum):
    """How a step ended."""

    OK = auto()
    WARNINGS = auto()
    ERRORS = auto()
    FAILED = auto()
    REJECTED = auto()
    SKIPPED = auto()
    NOT_RUN = auto()

    def __str__(self) -> str:
        return self.name.lower().replace("_", " ")


@dataclass
class Code:
    """A text shown as it is (a netlist), its parts told apart where its language is known
    (``flow.visual.code``: a SPICE netlist's statements, instances and parameters; its instances'
    lines and nets then pick the parts of the step's drawings that carry their names). ``title``
    its button's label where it shares the tables' column with others (``Step.tables``)."""

    text: str
    language: Language = Language.PLAIN
    title: str = ""


@dataclass
class Drawing:
    """A figure drawn elsewhere (a layout's views, a schematic): ``page`` what an HTML page holds
    (a fragment: one SVG or several behind a switch), ``file`` the SVG a Markdown page shows, under
    ``name``; ``about`` what it is, for a reader who cannot see it; ``keys`` what it marks by name (a
    check's rules, ``flow.visual.layout.Mark.keys``), which the step's tables' rows can then pick
    (``Table.link``)."""

    name: str
    about: str
    page: str
    file: str
    keys: tuple[str, ...] = ()


Shown = Plot | Figure | Timing | Drawing | Code | Table


@dataclass
class Step:
    """One step of a flow: its name, how it ended, its result in a few words and its seconds (the
    summary's row), its tables and what it made: ``shown`` beside the tables, ``wide`` under both
    across the page's width (a schematic too wide for a column, a table too wide for its column).
    ``across``: its tables across the page, what it made under them. ``tabs``: the kinds of its
    figures (a figure ``<kind>`` or ``<kind>__<net>``, ``tab_kind``) shown behind tabs, in this
    order, each with its tab's label; a tab of several nets a selector of them. ``sections``: its
    results one kind at a time, each a step of its own (its name its heading, under the step's
    own row; no status, not in the summary). ``tables`` may hold listings too (a netlist beside
    its device table): several then take the column one at a time, a radio button to each (its
    ``title``), the first shown at first."""

    name: str
    status: Status | None = None
    result: str = ""
    seconds: float | None = None
    tables: Sequence[Table | Code] = field(default_factory=list)
    shown: list[Shown] = field(default_factory=list)
    wide: list[Shown] = field(default_factory=list)
    across: bool = False
    tabs: dict[str, str] = field(default_factory=dict)
    sections: list[Step] = field(default_factory=list)

    def any(self) -> bool:
        """Whether it has anything to show under its own heading (one that did not run has not)."""
        return bool(self.tables or self.shown or self.wide or self.sections)

    def own(self) -> bool:
        """Whether it has a row of its own (tables or figures beside its sections)."""
        return bool(self.tables or self.shown or self.wide)


@dataclass
class Report:
    """A flow's report: its title, the line under it (the kit, the corner, the conditions), its
    steps in order, the layout layers its drawings use (their colours go into the page), and its
    columns (``columns``: two, or one)."""

    title: str
    line: str = ""
    steps: list[Step] = field(default_factory=list)
    layers: tuple[str, ...] = ()
    # 2: each step's tables at the left and its figures at the right; 1: one column, each step's
    # tables over its figures (layz's reports, owner 2026-12-07)
    columns: int = 2


def slug(name: str) -> str:
    """A heading's anchor, as GitHub and pandoc make it: lower case, spaces to hyphens."""
    return re.sub(r"[^a-z0-9 -]", "", name.lower()).replace(" ", "-")


def tab_kind(item: Shown) -> tuple[str, str]:
    """A figure's kind and its net (the parts of its name around ``__``; no net where it has none)."""
    name = getattr(item, "name", "")
    kind, _, net = name.partition("__")
    return kind, net


def tabbed(name: str, items: list[tuple[int, Shown]], tabs: dict[str, str], draw) -> str:
    """Figures behind tabs (no script): a radio button per kind (``tabs``' labels, in its order),
    the first shown at first; in a kind's tab a radio button per net where it has several, each
    showing its own figure. ``draw`` makes an item's HTML from its index and itself; ``name`` tells
    this step's tabs from the page's others. A sheet prints the tab and net that are chosen."""
    sid = slug(name) or "step"
    kinds = [kind for kind in tabs if any(tab_kind(item)[0] == kind for _, item in items)]
    alone = len(kinds) == 1  # one kind: its nets' selector alone, its tab always shown
    rules = [f".tabs-{sid} .tab, .tabs-{sid} .tv {{ display: none; }}"]
    buttons, panels = [], []
    for i, kind in enumerate(kinds):
        checked = " checked" if i == 0 else ""
        buttons.append(
            f'<label><input type="radio" name="tab-{sid}" class="tk-{i}"{checked}> {escape(tabs[kind])}</label> '
        )
        rules.append(f".tabs-{sid}:has(.tk-{i}:checked) .tab-{i} {{ display: block; }}")
        mine = [(index, item) for index, item in items if tab_kind(item)[0] == kind]
        if len(mine) == 1:
            panels.append(f'<div class="tab tab-{i}">{draw(*mine[0])}</div>')
            continue
        nets = "".join(
            f'<label><input type="radio" name="net-{sid}-{i}" class="pv-{j}"{" checked" if j == 0 else ""}> '
            f"{escape(tab_kind(item)[1] or str(j + 1))}</label> "
            for j, (_, item) in enumerate(mine)
        )
        shown = "".join(f'<div class="tv tv-{j}">{draw(index, item)}</div>' for j, (index, item) in enumerate(mine))
        rules += [
            f".tabs-{sid} .tab-{i}:has(.pv-{j}:checked) > .tv-{j} {{ display: block; }}" for j in range(len(mine))
        ]
        panels.append(f'<div class="tab tab-{i}"><fieldset class="nets">{nets}</fieldset>{shown}</div>')
    if alone:
        rules[0] = f".tabs-{sid} .tv {{ display: none; }}"
        return f'<div class="tabs tabs-{sid}"><style>{" ".join(rules)}</style>{"".join(panels)}</div>'
    return (
        f'<div class="tabs tabs-{sid}"><style>{" ".join(rules)}</style>'
        f'<fieldset class="kinds">{"".join(buttons)}</fieldset>{"".join(panels)}</div>'
    )


def seconds(value: float | None) -> str:
    """A run time as a summary states it."""
    if value is None:
        return ""
    return f"{value:.0f} s" if value >= 100 else f"{value:.1f} s"


def summary(report: Report) -> Table:
    """The steps' summary: each one's name, status, result and time."""
    rows = [
        {
            "step": step.name,
            "status": "" if step.status is None else str(step.status),
            "result": step.result,
            "time": seconds(step.seconds),
        }
        for step in report.steps
    ]
    return Table(["step", "status", "result", "time"], rows)


ONE_COLUMN = (
    # one centred column at most 96rem wide (1536 px: four fifths of a 1080p display's width), a
    # step's tables first and what it made under them; a plot (drawn for a 640 px box) at most
    # 64rem wide, its text no larger than a table's headings; a board from above and a layout the
    # column's whole width (flat: their detail)
    "body { max-width: 96rem; }\n"
    ".row { grid-template-columns: minmax(0, 1fr); gap: 1.5em; }\n"
    ".row svg.plot { max-width: 64rem; } .row svg.plot.board { max-width: none; }\n"
    ".row.across svg.layout, .row.across svg.plot { max-width: 64rem; } .row.across svg.plot.board { max-width: none; }\n"
    "@media print { .row { grid-template-columns: minmax(0, 1fr); } }\n"
)


def page_css(columns: int = 2) -> str:
    """The page's own rules: a centred column at most 99rem wide of two parts, the tables' at the
    left and the figures' at the right in the share 44 to 52 (44rem and 52rem at the page's full
    width; both narrower alike in a narrower window); one column under 60em, tables first. Every
    table is its column's width (one too wide for it scrolls inside it); every plot and layout is
    the figures' column's width from one left edge (each drawn in one box, ``style.page_figure``).
    A step's wide part lies under both across the page. ``columns`` 1: one column instead
    (``ONE_COLUMN``), each step's tables over its figures, on a screen and on paper."""
    return (
        "body { max-width: 99rem; margin: 0 auto; padding: 0 1rem 2rem; background: Canvas; color: CanvasText; }\n"
        # a host that sets the theme itself (data-theme on the root: a viewer's light or dark) over
        # the system's; its background the page's own either way (a page left without one is white)
        ':root[data-theme="dark"] { color-scheme: dark; } :root[data-theme="light"] { color-scheme: light; }\n'
        "html { background: Canvas; }\n"
        "img, svg { max-width: 100%; height: auto; }\n"
        # a line under each heading and none over it, as a Markdown viewer draws the report's Markdown
        "h1, h2 { border-bottom: 1px solid var(--guide); padding-bottom: .2em; } h2 { margin-top: 1.6em; }\n"
        "table { border-collapse: collapse; } th, td { border: 1px solid CanvasText; padding: .2em .5em; text-align: left; }\n"
        "th.n, td.n { text-align: right; white-space: nowrap; }\n"
        "td.fail, tr.fail td { color: var(--s2); }\n"  # red for what failed alone: nothing green, nothing amber
        ".summary td:nth-child(2) { white-space: nowrap; }\n"
        "pre { overflow-x: auto; margin: 0; }\n"
        # an image drawn for a white page keeps one on a dark page
        "img.paper { background: #fff; }\n"
        ".row { display: grid; grid-template-columns: minmax(0, 44fr) minmax(0, 52fr); gap: 1em 3rem; align-items: start; }\n"
        "@media (max-width: 60em) { .row { grid-template-columns: minmax(0, 1fr); } }\n"
        # the tables' column scrolls with the page (held in view, a column taller than the window
        # would hide its last rows until the row's end)
        ".row > :first-child { overflow-x: auto; }\n"
        ".row > :first-child table { width: 100%; } .row table + table { margin-top: 1em; }\n"
        ".row svg[viewBox] { display: block; }\n"
        ".row svg.plot { width: 100%; height: auto; }\n"
        ".row svg.layout { width: 100%; height: auto; }\n"
        ".row > div > * + * { margin-top: 1em; }\n"
        # a step laid out across: its tables over the page's width, what it made under them
        ".row.across > * { grid-column: 1 / -1; position: static; }\n"
        ".row.across svg.layout, .row.across svg.plot { max-width: 52rem; }\n"
        # tabs: a row of radio buttons, a tab's nets under it
        ".tabs fieldset { border: 0; padding: 0; margin: .3em 0; } .tabs label { white-space: nowrap; margin-right: .8em; }\n"
        ".tabs fieldset.kinds { border-bottom: 1px solid var(--guide); padding-bottom: .3em; }\n"
        ".views .group { margin-right: .6em; }\n"
        # a step's wide part: under its tables and figures across both columns, fitted to the page's
        # width, or the window's while its box is ticked (a schematic seen large)
        ".row > .wide { grid-column: 1 / -1; overflow-x: auto; position: static; }\n"
        ".row > .wide > label { display: block; margin-bottom: .3em; }\n"
        ".row > .wide:has(.wide-full:checked) { width: 100vw; position: relative; left: 50%; transform: translateX(-50%); }\n"
        ".row > .wide:has(.wide-full:checked) svg { width: 100%; max-width: none; height: auto; }\n"
        # a listing in the tables' column at the tables' size (a monospace face would else shrink it)
        ".row > :first-child pre { font-size: 1rem; }\n" + pick.css() + code.css() + print_css()
        # what picks a part of a drawing (a table's row, a listing's line), a listing's colours, the page on paper
    ) + (ONE_COLUMN if columns == 1 else "")


def print_css() -> str:
    """The page on paper (a browser's Print, to a printer or a PDF): an A4 sheet on its side, the
    page's 99rem its width inside 10 mm margins (the root's text 10.5 px: 8 pt, a printed figure's
    own), so the two columns print as they stand on a screen; always the light scheme; a table, a
    figure and a listing kept whole on a sheet, a heading with what follows it; the boxes that
    switch layers and views left out."""
    return (
        "@page { size: A4 landscape; margin: 10mm; }\n"
        "@media print {\n"
        ":root { font-size: 10.5px; color-scheme: light; }\n"
        "body { max-width: none; padding: 0; }\n"
        # the two columns whatever width a browser first lays a sheet out at
        ".row { grid-template-columns: minmax(0, 44fr) minmax(0, 52fr); }\n"
        ".row > :first-child { overflow: visible; }\n"
        "h1, h2 { break-after: avoid; }\n"
        "table, svg, pre, img, picture { break-inside: avoid; }\n"
        "input, .wide > label, .views fieldset, .tabs fieldset { display: none; }\n"
        # a table wider than its column breaks its words there: nothing scrolls on a sheet
        "th, td, th.n, td.n { white-space: normal; overflow-wrap: anywhere; }\n"
        "pre { overflow: visible; white-space: pre-wrap; }\n"
        "}\n"
    )


def _table_html(table: Table, picks: Collection[str] = ()) -> str:
    """A table as HTML, its numeric columns' headers to the right as their cells; its rows that
    name one of ``picks`` (what the step's drawings mark) can be picked."""
    text = table.html(picks, hide=("pass",))  # a failed check's row is red; others plain
    for column in table.columns:
        if table.numeric(column):
            text = text.replace(f"<th>{escape(column)}</th>", f'<th class="n">{escape(column)}</th>', 1)
    # a header breaks after its underscores (J_median_A_mm2), so a table keeps to its column's width
    return re.sub(
        r"<th([^>]*)>([^<]*)</th>", lambda m: f"<th{m.group(1)}>{m.group(2).replace('_', '_<wbr>')}</th>", text
    )


def _status_table(report: Report) -> str:
    """The summary as HTML: each step's name a link to its row, its status coloured."""
    rows = []
    for step in report.steps:
        state = "" if step.status is None else str(step.status)
        colour = {Status.OK: "pass", Status.FAILED: "fail", Status.ERRORS: "fail", Status.REJECTED: "fail"}.get(
            step.status, "held"
        )
        named = f'<a href="#{slug(step.name)}">{escape(step.name)}</a>' if step.any() else escape(step.name)
        rows.append(
            f"<tr><td>{named}</td>"
            f'<td class="{colour if state else ""}">{escape(state)}</td><td>{escape(step.result)}</td>'
            f'<td class="n">{seconds(step.seconds)}</td></tr>'
        )
    head = '<tr><th>step</th><th>status</th><th>result</th><th class="n">time</th></tr>'
    return f'<table class="summary"><thead>{head}</thead><tbody>{"".join(rows)}</tbody></table>'


def html(report: Report) -> str:
    """The report as one HTML page that needs nothing else."""
    parts = [
        "<!doctype html>",
        '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<meta name="color-scheme" content="light dark">',
        f"<title>{escape(report.title)}</title>",
        f"<style>\n{palette.css(report.layers)}\n{page_css(report.columns)}{svg.css()}{layout.css(report.layers)}\n</style>",
        "</head><body>",
        f"<h1>{escape(report.title)}</h1>",
    ]
    if report.line:
        parts.append(f"<p>{escape(report.line)}</p>")
    parts.append(f'<div class="row"><div>{_status_table(report)}</div></div>')
    for step in report.steps:
        if not step.any():
            continue
        parts.append(f'<h2 id="{slug(step.name)}">{escape(step.name)}</h2>')
        if step.own():
            parts.append(_row_html(step, slug(step.name)))
        for section in step.sections:
            if section.own():
                place = f"{slug(step.name)}-{slug(section.name)}"
                parts.append(f'<h3 id="{place}">{escape(section.name)}</h3>{_row_html(section, place)}')
    parts.append("</body></html>")
    return "\n".join(parts) + "\n"


def maps_html(plot: Plot, ident: str) -> str:
    """A plot of keyed maps (``Heatmap.keys``) or of two scales (``Plot.scales``) for a page: a row
    of boxes to each group of its maps' keys (its nets, its layers), each box showing or hiding
    the maps it names, over the plot; where it asks, the plot drawn linear and by decade behind a
    switch, the boxes acting on both. Anything else is the plot alone."""
    keys = list(dict.fromkeys(key for heatmap in plot.every_map() for key in heatmap.keys))
    if not keys and not plot.scales:
        return svg.svg(plot, standalone=False, ident=ident)
    groups: dict[str, list[str]] = {}
    for key in keys:
        word, _, name = key.partition(" ")
        groups.setdefault(word, []).append(name or word)
    rows = "".join(
        '<fieldset class="layers maps">'  # the boxes' names say what they are: no "nets:", "layers:"
        + "".join(
            f'<label><input type="checkbox" class="show-map-{pick.name(f"{word} {name}")}" checked> {escape(name)}</label> '
            for name in names
        )
        + "</fieldset>"
        for word, names in groups.items()
    )
    rules = " ".join(
        f".drawn:has(.show-map-{pick.name(key)}:not(:checked)) .map-{pick.name(key)} {{ display: none; }}"
        for key in keys
    )
    if plot.scales:

        def scaled(log: bool) -> Plot:
            maps = [replace(heatmap, log=log) for heatmap in plot.maps]
            return replace(plot, heatmap=replace(plot.heatmap, log=log) if plot.heatmap else None, maps=maps)

        shown = layout.views(
            f"{ident}-scale",
            [
                ("linear", svg.svg(scaled(False), standalone=False, ident=f"{ident}-linear")),
                ("log", svg.svg(scaled(True), standalone=False, ident=f"{ident}-log")),
            ],
            title="colour scale",
        )
    else:
        shown = svg.svg(plot, standalone=False, ident=ident)
    return layout.drawn(f"<style>{rules}</style>" if rules else "", rows, shown)


def _row_html(step: Step, place: str) -> str:
    """A step's (or a section's) row: its tables at the left, what it made at the right (its tabs
    where their figures stood), its wide part under both; ``place`` tells its figures and tabs from
    the page's others."""
    picks = {key for item in (*step.shown, *step.wide) if isinstance(item, Drawing) for key in item.keys}

    def left(item: Table | Code) -> str:
        return _table_html(item, picks) if isinstance(item, Table) else code.listing(item.text, item.language, picks)

    if len(step.tables) > 1 and any(isinstance(item, Code) for item in step.tables):
        tables = layout.views(
            f"{place}-tables", [(item.title or f"{index + 1}", left(item)) for index, item in enumerate(step.tables)]
        )
    else:
        tables = "".join(left(item) for item in step.tables)

    def one(index: int, item: Shown) -> str:
        if isinstance(item, Plot):
            return maps_html(item, f"{place}-{index}")
        if isinstance(item, Figure) and item.switched:  # a panel at a time, each its own plot
            return layout.views(
                f"{place}-{index}-panels",
                [
                    (
                        panel.title or panel.y_label,
                        maps_html(replace(panel, title=item.title), f"{place}-{index}-{number}"),
                    )
                    for number, panel in enumerate(item.panels)
                ],
            )
        if isinstance(item, (Figure, Timing)):
            return svg.svg(item, standalone=False, ident=f"{place}-{index}")
        if isinstance(item, Drawing):
            return item.page
        if isinstance(item, Table):
            return _table_html(item, picks)
        return code.listing(item.text, item.language, picks)

    def drawn(items: list[Shown], start: int) -> str:
        numbered = list(enumerate(items, start))
        behind = [(index, item) for index, item in numbered if tab_kind(item)[0] in step.tabs]
        made, placed = [], False
        for index, item in numbered:
            if (index, item) not in behind:
                made.append(one(index, item))
            elif not placed:  # the tabs where the first of their figures stood
                made.append(tabbed(place, behind, step.tabs, one))
                placed = True
        return "".join(made)

    right = f"<div>{drawn(step.shown, 0)}</div>" if step.shown or step.wide else ""
    wide = (
        f'<div class="wide"><label><input type="checkbox" class="wide-full"> full width</label>'
        f"{drawn(step.wide, len(step.shown))}</div>"
        if step.wide
        else ""
    )  # fitted to the page's width, or the window's while its box is ticked
    return f'<div class="row{" across" if step.across else ""}"><div>{tables}</div>{right}{wide}</div>'


def markdown(report: Report, folder: Path, *, pdf: bool = False) -> str:
    """The report as Markdown, its figures written into ``folder`` as SVG files of their own (a
    plot as PDF beside it where asked, for LaTeX) and shown as images. A step's row is a pair of
    plain ``<div>`` wrappers, which a Markdown viewer and LaTeX pass over: they read one column, a
    step's tables then its figures."""
    folder.mkdir(parents=True, exist_ok=True)
    lines = [f"# {report.title}", ""]
    if report.line:
        lines += [report.line, ""]
    links = summary(report)
    for row, step in zip(links.rows, report.steps, strict=True):
        row["step"] = f"[{step.name}](#{slug(step.name)})" if step.any() else step.name
    lines += [links.markdown(), ""]
    for step in report.steps:
        if not step.any():
            continue
        lines += [f"## {step.name}", ""]
        if step.own():
            lines += _row_markdown(step, slug(step.name), folder, pdf)
        for section in step.sections:
            if section.own():
                lines += [f"### {section.name}", ""]
                lines += _row_markdown(section, f"{slug(step.name)}-{slug(section.name)}", folder, pdf)
    return "\n".join(lines)


def _row_markdown(step: Step, place: str, folder: Path, pdf: bool) -> list[str]:
    """A step's (or a section's) row as Markdown: its tables, then what it made, its figures written
    into ``folder`` under ``place`` (each also as PDF where ``pdf``: its SVG printed)."""
    lines = ['<div class="row">', "<div>", ""]
    for table in step.tables:
        if isinstance(table, Code):
            fence = "```spice" if table.language is Language.SPICE else "```"
            lines += [fence, table.text.rstrip("\n"), "```", ""]
        else:
            lines += [table.markdown(hide=("pass",)), ""]
    lines += ["</div>"]
    if step.shown or step.wide:
        lines += ["<div>", ""]
        for index, item in enumerate([*step.shown, *step.wide]):
            if isinstance(item, Code):
                fence = "```spice" if item.language is Language.SPICE else "```"
                lines += [fence, item.text.rstrip("\n"), "```", ""]
                continue
            if isinstance(item, Table):  # a table too wide for the tables' column
                lines += [item.markdown(hide=("pass",)), ""]
                continue
            stem = f"{place}-{item.name}" if not isinstance(item, Drawing) else item.name
            if isinstance(item, Drawing):
                (folder / f"{stem}.svg").write_text(item.file)
                about = item.about
            else:
                (folder / f"{stem}.svg").write_text(svg.svg(item, ident=f"{place}-{index}"))
                about = item.title or item.name
            if pdf:
                printing.write(folder / f"{stem}.svg")  # the same drawing, printed
            lines += [f"![{about}]({stem}.svg)", ""]
        lines += ["</div>"]
    lines += ["</div>", ""]
    return lines


def write(report: Report, folder: Path, stem: str = "report", *, pdf: bool = False) -> tuple[Path, Path]:
    """The report written into ``folder``: ``<stem>.md`` with its figures' files, and ``<stem>.html``."""
    folder.mkdir(parents=True, exist_ok=True)
    text, page = folder / f"{stem}.md", folder / f"{stem}.html"
    text.write_text(markdown(report, folder, pdf=pdf))
    page.write_text(html(report))
    return text, page
