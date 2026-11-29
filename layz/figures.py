"""layz's figures. Every plot is a spec in FRIDA's figure notation (frida_core.plot: a ``Plot``, or a
``Figure`` of panels), its values in base SI units with the unit ending its label ("Time (s)": the
renderers pick the prefix), and is written here, three files from the one spec:

    <stem>.json   the spec itself (a run's report draws it: layz.web.report)
    <stem>.svg    drawn for a page (frida_core.svg)
    <stem>.pdf    drawn for print (frida_core.mpl)

    from frida_core.plot import Plot
    from layz import figures

    spec = Plot(name="drop", title="Drop along the rail", x_label="Distance (m)", y_label="Drop (V)", x=d, series={"/3V_1": v})
    paths = figures.write(spec, out / "drop")      # a suffixless stem

Used by layz.hyperlynx.plots, layz.pex.plots and layz.field; any new layz plot goes through it too.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
from frida_core import plot
from frida_core.plot import Figure, Plot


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
    .svg and .pdf; their paths."""
    import matplotlib.pyplot as plt
    from frida_core import mpl, svg

    stem = Path(stem)
    stem.parent.mkdir(parents=True, exist_ok=True)
    data, page, printed = (stem.parent / (stem.name + suffix) for suffix in (".json", ".svg", ".pdf"))
    data.write_text(json.dumps(_plain(spec.to_json()), allow_nan=False))
    page.write_text(svg.svg(spec))
    drawn = mpl.draw(spec)
    drawn.savefig(printed)
    plt.close(drawn)
    return [data, page, printed]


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
