"""layz's figures. Every plot is a spec in FRIDA's figure notation (layz.visual: a ``Plot``, or a
``Figure`` of panels), its values in base SI units with the unit ending its label ("Time (s)": the
renderers pick the prefix), and is written here, three files from the one spec:

    <stem>.json   the spec itself (a run's report draws it: layz.report.run)
    <stem>.svg    drawn for a page (layz.visual.svg)
    <stem>.pdf    the SVG itself as a PDF (rsvg-convert, in its light colours): the same drawing

    from layz.visual import Plot
    from layz import figures

    spec = Plot(name="drop", title="Drop along the rail", x_label="Distance (m)", y_label="Drop (V)", x=d, series={"/3V_1": v})
    paths = figures.write(spec, out / "drop")      # a suffixless stem

Used by layz.hyperlynx.plots, layz.pex.plots and layz.field; any new layz plot goes through it too.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np

from layz import visual as plot
from layz.visual import Figure, Plot


def _plain(value):
    """A spec's values as JSON holds them: a number that is none (NaN, infinite) null, a numpy
    scalar the Python number it holds."""
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def write(spec: Plot | Figure, stem: Path) -> list[Path]:
    """Write ``spec`` beside ``stem`` (a path without suffix; its name may hold dots) as .json,
    .svg and .pdf (the SVG printed: ``pdf``); their paths."""
    from layz.visual import svg

    stem = Path(stem)
    stem.parent.mkdir(parents=True, exist_ok=True)
    data, page = (stem.parent / (stem.name + suffix) for suffix in (".json", ".svg"))
    data.write_text(json.dumps(_plain(spec.to_json()), allow_nan=False))
    page.write_text(svg.svg(spec))
    printed = pdf(page)
    return [data, page] + ([printed] if printed else [])


_LIGHT_DARK = re.compile(r"light-dark\(\s*([^,()]+(?:\([^()]*\))?)\s*,\s*[^()]+(?:\([^()]*\))?\s*\)")
_PIN = re.compile(r'<g class="pin [^"]*">(?:(?!</g>).)*</g>', re.DOTALL)
_VAR_DEF = re.compile(r"(--[\w-]+)\s*:\s*([^;}]+)")
_VAR_USE = re.compile(r"var\(\s*(--[\w-]+)\s*(?:,\s*([^()]+))?\)")
_WARNED: list[str] = []


def printable(svg: str) -> str:
    """An SVG as a printed page shows it, for a converter that knows no colour scheme and no CSS
    variables: each light-dark() colour its light one, each var() its value, a layout's pin labels
    (shown on a page on request) left out."""
    svg = _LIGHT_DARK.sub(r"\1", svg)
    values = {name: value.strip() for name, value in _VAR_DEF.findall(svg)}
    for _ in range(4):  # a variable may name another
        svg = _VAR_USE.sub(lambda m: values.get(m.group(1), (m.group(2) or "").strip() or m.group(0)), svg)
    return _PIN.sub("", svg)


def pdf(svg: Path) -> Path | None:
    """The SVG ``svg`` as a PDF beside it, the same drawing (``printable``, printed by rsvg-convert):
    its path; None without rsvg-convert (said once) or where it fails (said)."""
    tool = shutil.which("rsvg-convert")
    if tool is None:
        if not _WARNED:
            _WARNED.append("rsvg-convert")
            print("warning: no rsvg-convert: no PDFs of the figures (sudo install/system.sh: librsvg2-tools or librsvg2-bin)")
        return None
    svg, printed = Path(svg), Path(svg).with_suffix(".pdf")
    light = svg.with_name(f".{svg.stem}.print.svg")
    light.write_text(printable(svg.read_text()))
    try:
        subprocess.run([tool, "-f", "pdf", "-o", str(printed), str(light)], check=True, capture_output=True)
        return printed
    except subprocess.CalledProcessError as e:
        print(f"warning: {svg.name}: no PDF ({e.stderr.decode(errors='replace').strip()[:200]})")
        return None
    finally:
        light.unlink(missing_ok=True)


def read(path: Path) -> Plot | Figure:
    """A figure's spec from its .json."""
    return plot.read(json.loads(Path(path).read_text()))


def is_spec(path: Path) -> bool:
    """Whether a .json file is a figure's spec (a run's folder holds other JSON too)."""
    try:
        head = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return False
    return isinstance(head, dict) and "name" in head and "title" in head and ("panels" in head or ("x_label" in head and "series" in head))
