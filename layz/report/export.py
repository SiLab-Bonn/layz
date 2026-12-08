"""A run's figures and tables for slides and papers, written with its report (layz.report.run.write):
in FOLDER/report/, beside the SVGs the Markdown shows, a PDF of each (a plot, a layout, the
schematic, a check's marks: the SVG itself in its light colours, layz.figures.pdf), and in
FOLDER/report/tables/ every table of the report as LaTeX (booktabs), named by its step and its
place there.
"""

from __future__ import annotations

from pathlib import Path

from layz.visual import page as corereport
from layz.visual.table import Table, shown


def drawings(folder: Path) -> list[Path]:
    """A PDF beside each SVG in ``folder`` (the report's plots and drawings), the same drawing
    (layz.figures.pdf)."""
    from layz import figures

    return [p for p in (figures.pdf(svg) for svg in sorted(folder.glob("*.svg"))) if p]


_TEX = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}


def tex_text(value, column: str = "") -> str:
    """A cell as LaTeX text: as the report writes it, LaTeX's special characters escaped."""
    return "".join(_TEX.get(c, c) for c in shown(value, column))


def latex(table: Table, hide: tuple[str, ...] = ("pass",)) -> str:
    """A table as a LaTeX tabular (booktabs: \\toprule, \\midrule, \\bottomrule), numbers right,
    text left; its title a comment above it. A failing row's cells in bold."""
    columns = [c for c in table.columns if c not in hide]
    spec = "".join("r" if table.numeric(c) else "l" for c in columns)
    lines = [f"% {table.title}"] if table.title else []
    lines += [f"\\begin{{tabular}}{{{spec}}}", "\\toprule", " & ".join(tex_text(c) for c in columns) + r" \\", "\\midrule"]
    for row in table.rows:
        cells = [tex_text(row.get(c), c) for c in columns]
        if row.get("pass") is False:
            cells = [f"\\textbf{{{c}}}" for c in cells]
        lines.append(" & ".join(cells) + r" \\")
    lines += ["\\bottomrule", "\\end{tabular}", ""]
    return "\n".join(lines)


def tables(report: corereport.Report, folder: Path) -> list[Path]:
    """Every table of ``report`` as LaTeX in ``folder`` (emptied first): <step>[-<section>]-<n>.tex."""
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.tex"):
        old.unlink()
    made = []

    def write(step, place: str) -> None:
        found = [*step.tables, *(t for t in [*step.shown, *step.wide] if isinstance(t, Table))]
        for n, table in enumerate(found, 1):
            if table.rows:
                path = folder / f"{place}-{n}.tex"
                path.write_text(latex(table))
                made.append(path)

    for step in report.steps:
        write(step, corereport.slug(step.name))
        for section in step.sections:
            write(section, f"{corereport.slug(step.name)}-{corereport.slug(section.name)}")
    return made
