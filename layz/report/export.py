"""A run's figures and tables for slides and papers, written with its report (layz.report.run.write):
in FOLDER/report/, beside the SVGs the Markdown shows, a PDF of each drawing (a layout, the
schematic, a check's marks: the SVG in its light colours, without the pin labels a page shows on
request), and in FOLDER/report/tables/ every table of the report as LaTeX (booktabs), named by its
step and its place there. The plots' own PDFs come from the Markdown (layz.visual.page, pdf=True).
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from layz.visual import page as corereport
from layz.visual.table import Table, shown

_LIGHT_DARK = re.compile(r"light-dark\(\s*([^,()]+(?:\([^()]*\))?)\s*,\s*[^()]+(?:\([^()]*\))?\s*\)")
_PIN = re.compile(r'<g class="pin [^"]*">(?:(?!</g>).)*</g>', re.S)


_VAR_DEF = re.compile(r"(--[\w-]+)\s*:\s*([^;}]+)")
_VAR_USE = re.compile(r"var\(\s*(--[\w-]+)\s*(?:,\s*([^()]+))?\)")


def printable(svg: str) -> str:
    """An SVG of the report as a printed page shows it, for a converter that knows no colour scheme
    and no CSS variables: each light-dark() colour its light one, each var() its value, the pin
    labels left out."""
    svg = _LIGHT_DARK.sub(r"\1", svg)
    values = {name: value.strip() for name, value in _VAR_DEF.findall(svg)}
    for _ in range(4):  # a variable may name another
        svg = _VAR_USE.sub(lambda m: values.get(m.group(1), (m.group(2) or "").strip() or m.group(0)), svg)
    return _PIN.sub("", svg)


def drawings(folder: Path) -> list[Path]:
    """A PDF beside each SVG in ``folder`` that has none (the plots have theirs): with rsvg-convert;
    none without it (said once)."""
    tool = shutil.which("rsvg-convert")
    made = []
    svgs = [s for s in sorted(folder.glob("*.svg")) if not s.with_suffix(".pdf").exists()]
    if svgs and tool is None:
        print("warning: no rsvg-convert: the layouts' PDFs are not written (apt install librsvg2-bin)")
        return made
    for svg in svgs:
        light = svg.with_name(f".{svg.stem}.print.svg")
        light.write_text(printable(svg.read_text()))
        try:
            subprocess.run([tool, "-f", "pdf", "-o", str(svg.with_suffix(".pdf")), str(light)], check=True, capture_output=True)
            made.append(svg.with_suffix(".pdf"))
        except subprocess.CalledProcessError as e:
            print(f"warning: {svg.name}: no PDF ({e.stderr.decode(errors='replace').strip()[:200]})")
        finally:
            light.unlink(missing_ok=True)
    return made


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
