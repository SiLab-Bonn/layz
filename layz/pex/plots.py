"""Plots of a `layz.pex.run` folder: figure specs (frida_core.plot), written through layz.figures."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from frida_core.plot import Heatmap, Plot

from layz import figures
from layz.pex.analysis import matrix as read_matrix


def matrix(run: Path, out: Path) -> list[Path]:
    """The capacitance matrix as a map (capacitance_matrix): totals on the diagonal, mutuals off
    it, coloured by decade, the first conductor's row on top; each cell's value written in it
    where there are at most 16 conductors."""
    names, C = read_matrix(run)
    M = np.abs(np.array(C)) * 1e-15  # fF -> F
    n = len(names)
    edges = [i - 0.5 for i in range(n + 1)]
    z = np.where(M > 0, M, np.nan)[::-1]  # a map's rows count from the bottom
    heatmap = Heatmap(x=edges, y=edges, z=z.tolist(), label="Capacitance (F)", log=True, annotate=n <= 16)
    return figures.write(Plot(name="capacitance_matrix", title=f"{run.name}: capacitance matrix", x_label="Conductor", y_label="Conductor", x=[], series={}, x_labels=names, y_labels=names[::-1], heatmap=heatmap), out / "capacitance_matrix")
