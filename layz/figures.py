"""layz's figures. Every plot is a spec in FRIDA's figure notation (layz.visual: a ``Plot``, or a
``Figure`` of panels), its values in base SI units with the unit ending its label ("Time (s)": the
renderers pick the prefix), and is written here, three files from the one spec:

    <stem>.vl.json  the spec as a Vega-Lite document (layz.visual.vega: the Vega editor or an
                    editor's preview opens it; a run's report reads it back: layz.report.run)
    <stem>.svg      drawn for a page (layz.visual.svg)
    <stem>.pdf      the SVG itself as a PDF (layz.visual.pdf, in its light colours): the same drawing

    from layz.visual import Plot
    from layz import figures

    spec = Plot(name="drop", title="Drop along the rail", x_label="Distance (m)", y_label="Drop (V)", x=d, series={"/3V_1": v})
    paths = figures.write(spec, out / "drop")      # a suffixless stem

Used by layz.hyperlynx.plots, layz.pex.plots and layz.field; any new layz plot goes through it too.
"""

from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

import numpy as np

from layz.visual import Figure, Plot, vega

SPEC = ".vl.json"  # a figure's spec beside its drawing
_WARNED: list[str] = []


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
    """Write ``spec`` beside ``stem`` (a path without suffix; its name may hold dots) as .vl.json
    (Vega-Lite), .svg and .pdf (the SVG printed: ``pdf``); their paths."""
    from layz.visual import svg

    stem = Path(stem)
    stem.parent.mkdir(parents=True, exist_ok=True)
    data, page = (stem.parent / (stem.name + suffix) for suffix in (SPEC, ".svg"))
    data.write_text(json.dumps(_plain(vega.vega_lite(spec)), allow_nan=False))
    page.write_text(svg.svg(spec))
    printed = pdf(page)
    return [data, page] + ([printed] if printed else [])


def pdf(svg: Path) -> Path | None:
    """The SVG ``svg`` as a PDF beside it, the same drawing (layz.visual.pdf: its light colours,
    Latin Modern): its path; None without rsvg-convert (said once) or where it fails (said)."""
    from layz.visual import pdf as printer

    if shutil.which("rsvg-convert") is None:
        if not _WARNED:
            _WARNED.append("rsvg-convert")
            print("warning: no rsvg-convert: no PDFs of the figures (sudo install/system.sh: librsvg2-tools or librsvg2-bin)")
        return None
    try:
        return printer.write(Path(svg), Path(svg).with_suffix(".pdf"))
    except RuntimeError as e:
        print(f"warning: {Path(svg).name}: no PDF ({str(e)[:200]})")
        return None


def read(path: Path) -> Plot | Figure:
    """A figure's spec from its .vl.json."""
    spec = vega.read(json.loads(Path(path).read_text()))
    if not isinstance(spec, (Plot, Figure)):
        raise TypeError(f"{path}: a timing diagram, not a figure")
    return spec


def is_spec(path: Path) -> bool:
    """Whether a file is a figure's spec: a Vega-Lite document by its name (.vl.json) that reads."""
    if not Path(path).name.endswith(SPEC):
        return False
    try:
        read(path)
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return True
