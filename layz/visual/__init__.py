"""A figure's notation, backend-neutral: what a plot shows (``Plot``: its curves over a shared x, a
map under them, scattered points, outlines, notes, labelled lines and ranges, a second x axis) and
how several share a figure (``Figure``: panels in a grid). ``flow.visual.svg`` draws the notation
in one style (``flow.visual.style``) for a page (HTML and SVG, no script); its PDF is that SVG
printed (``flow.visual.pdf``), the same drawing. A spec is data alone, kept on disk as a Vega-Lite
document (a timing diagram as WaveJSON) and read back from it (``flow.visual.vega``).

Everything that draws lives in this folder (``flow/visual``): the notation, its SVG renderer and
its printing, report pages and tables, layouts from above and as solids, a layout's cross-sections as
3-D scenes rendered by Blender, schematics from netlists, and KLayout layer files. Its files import
each other and nothing else of the flow or of a kit (a kit's devices reach a schematic as
``schematic.Devices``), so another project copies the folder. What a plot shows is defined beside
its analysis (``flow/analysis``); reports are built from run records in ``flow/report``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any

import numpy as np

from .palette import Ramp


class LineStyle(Enum):
    """A curve's line, its value the dashes and gaps along it in px (none: solid): an analysis's on a
    chart of several (``Plot.analyses``), in this order as the analyses pile up; ``DASHED`` also a
    dashed curve's (``Plot.dashed``, a paired right axis's)."""

    SOLID = ()
    DASHED = (6, 4)
    DOTTED = (2, 3)
    DASH_DOT = (6, 3, 2, 3)
    LONG_DASH = (12, 4)
    LONG_DASH_DOT = (12, 3, 2, 3)

    @property
    def dasharray(self) -> str:
        """Its dashes as SVG's ``stroke-dasharray``."""
        return " ".join(str(length) for length in self.value) or "none"

    @property
    def dash(self) -> list[int]:
        """Its dashes as Vega-Lite's ``strokeDash`` (solid: one dash, no gap)."""
        return list(self.value) or [1, 0]

    @property
    def css(self) -> str:
        """Its class on a page's curve."""
        return self.name.lower().replace("_", "-")


@dataclass(frozen=True)
class Marker:
    """A labelled line across a plot at one value of an axis, in the axis's unit: in
    ``Plot.x_markers`` at an x (the bandwidth, Nyquist, a tone), in ``Plot.y_markers`` at a y (a
    noise floor, a detection limit). Drawn dashed over the curves, its label along it at the top (an
    x's) or over it at the right (a y's)."""

    at: float
    label: str = ""  # none drawn where empty


@dataclass(frozen=True)
class Band:
    """A labelled range of x shaded behind the curves (``Plot.x_bands``: a line's bins, a decade),
    in x's unit, its label at the top."""

    low: float
    high: float
    label: str = ""


@dataclass(frozen=True)
class Heatmap:
    """A map over a plot's x and y (``Plot.heatmap``): a value in each cell of a grid (an eye's
    samples, the conversions through each code estimate at each decision, the codes at each input),
    drawn under the curves in the density colours beside its colour bar. ``x`` and ``y`` are the
    cells' edges in the axes' units, one more than the cells (as ``calc.histogram2D`` gives them);
    ``z`` a row of values for each row of cells (``z[j][i]`` the cell from ``y[j]`` to ``y[j + 1]``
    and from ``x[i]`` to ``x[i + 1]``: a 2-D histogram's counts transposed), NaN where a cell holds
    nothing (the paper shows)."""

    x: list[float]
    y: list[float]
    z: list[list[float]]
    label: str  # the colour bar's title, with its unit where it has one: "Conversions"
    log: bool = False  # the colours by decade (counts over decades): a cell at or under 0 holds nothing
    annotate: bool = False  # each cell's value written in it (a small matrix: a capacitance between each pair)
    # outlines in the axes' units, each a ring of corners (a hole a ring inside another): the map shows
    # inside them alone and its cells' values run smoothly into each other, so that it takes the
    # form of what it is a map of (a board's copper, a layout's metal) and not of its grid
    outline: list[list[tuple[float, float]]] = field(default_factory=list)
    # what a page's boxes show or hide it by, each a group's word and a name ("net /3V_1", "layer
    # M3"): a box to each name, a row of boxes to each group (``Plot.maps``)
    keys: list[str] = field(default_factory=list)
    ramp: Ramp = Ramp.DENSITY
    # the colour scale fixed to (low, high) in the values' unit, values past it in its end colours
    # (as HyperLynx's PowerScope sets a map's origin and span); None: the values' own range
    range: tuple[float, float] | None = None

    def __post_init__(self) -> None:
        columns, rows = len(self.x) - 1, len(self.y) - 1
        if columns < 1 or rows < 1 or len(self.z) != rows or any(len(row) != columns for row in self.z):
            raise ValueError(
                f"a heatmap on {len(self.x)} x and {len(self.y)} y edges holds {rows} rows of {columns} values, "
                f"not {len(self.z)} rows of {sorted({len(row) for row in self.z})}"
            )


@dataclass(frozen=True)
class Traces:
    """Many traces over one x (``Plot.traces``: an eye diagram's sampled windows, two unit
    intervals each): ``y`` a row of values to each trace on ``x``, drawn as thin lines ``width``
    px wide and ``opacity`` clear, so that where many run together they build up; each coloured by
    its ``weight`` (0 to 1: how common its path is) on ``ramp``, all one colour where there are no
    weights; a colour bar titled ``label`` where it has one. Several sets of traces in one plot
    (several nets' eyes overlaid, layz #12): ``group`` each trace's set, an index into ``groups``,
    their names; each set then in a curve's colour of its own and named in the legend (the next
    colours after the plot's curves and points), its weights and colour bar not drawn."""

    x: list[float]
    y: list[list[float]]
    weight: list[float] = field(default_factory=list)
    ramp: Ramp = Ramp.BLUE_RED
    width: float = 0.6
    opacity: float = 0.25
    label: str = ""
    group: list[int] = field(default_factory=list)
    groups: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if any(len(row) != len(self.x) for row in self.y):
            raise ValueError(f"traces on {len(self.x)} x hold rows of {sorted({len(row) for row in self.y})} values")
        if self.weight and len(self.weight) != len(self.y):
            raise ValueError(f"{len(self.y)} traces carry {len(self.weight)} weights")
        if bool(self.group) != bool(self.groups) or (self.group and len(self.group) != len(self.y)):
            raise ValueError(f"{len(self.y)} traces carry {len(self.group)} sets' indices of {len(self.groups)} sets")
        if any(not 0 <= index < len(self.groups) for index in self.group):
            raise ValueError(f"a trace's set is not one of the {len(self.groups)} sets {self.groups}")

    @property
    def barred(self) -> bool:
        """Whether a colour bar shows the traces' weights: titled, and not drawn in their sets' colours."""
        return bool(self.label) and not self.groups


@dataclass(frozen=True)
class Points:
    """Points scattered over a plot's axes (``Plot.points``: a board's pins, its vias), in the axes'
    units: all in one colour (the next curve's), or each by its value in the density colours beside
    a colour bar titled ``value_label`` (a pin's voltage, a via's current)."""

    x: list[float]
    y: list[float]
    label: str = ""  # its legend entry, none where empty
    values: list[float] | None = None
    value_label: str = ""
    log: bool = False  # the values' colours by decade
    ramp: Ramp = Ramp.DENSITY  # the values' colours (Ramp.BLUE_RED: as a board's maps)


@dataclass(frozen=True)
class Shape:
    """An outline over a plot (``Plot.shapes``: an eye's mask, a conductor's section), its corners in
    the axes' units, closed (or ``closed`` False: a line of its own x, a fit's Gaussian beside its
    histogram); dashed, or filled with the paper where it hides what lies under it; in the ink, or
    in the colour of the curve ``series`` names (the curve it belongs to)."""

    x: list[float]
    y: list[float]
    label: str = ""
    filled: bool = False
    outline: bool = (
        False  # a board's copper under what is plotted on it: the metal filled in a quiet grey, under the points
    )
    series: str = ""
    closed: bool = True


@dataclass(frozen=True)
class Note:
    """A short text at a point of a plot (``Plot.notes``), in the axes' units."""

    x: float
    y: float
    text: str


@dataclass(frozen=True)
class SecondAxis:
    """A second x axis along a plot's top, linear in the first (``Plot.x2``): its value at x is
    ``scale * x + offset`` in its own unit (a reflection's distance over its time)."""

    label: str
    scale: float
    offset: float = 0.0


@dataclass(frozen=True)
class RightAxis:
    """A y axis along a plot's right (``Plot.y2``, matplotlib's twinx): curves of another quantity
    over the plot's x on a scale of their own (an output resistance beside its current), with its
    label (its unit SI-prefixed as the left's), log or linear, over a range it spans at least.
    Its curves take the colours after the left's and join the legend; where each axis holds one
    curve, each axis's label takes its curve's colour (and no legend repeats them). ``paired``:
    each of its curves belongs to the left curve in its place (a drive's supply current beside its
    output) and takes that curve's colour, dashed, with no legend entry of its own (its label says
    "dashed")."""

    label: str
    series: dict[str, list[float]]
    log: bool = False
    range: tuple[float, float] | None = None
    paired: bool = False

    def __post_init__(self) -> None:
        if self.paired and not self.series:
            raise ValueError(f"{self.label}: a paired right axis holds curves")


@dataclass
class Plot:
    """One plot, backend-neutral: each series' y over the shared x, drawn as SVG for a page
    (``flow.visual.svg``) and printed from it (``flow.visual.pdf``), with what it marks, shades or
    maps. A record's plots are its condition sweeps."""

    name: str  # stable key, the same for every instance of a block
    title: str
    x_label: str  # with its unit: "Common mode (V)"
    y_label: str
    x: list[float]
    series: dict[str, list[float]]  # label -> y at each x (NaN where the point failed)
    x_log: bool = False
    y_log: bool = False
    # an extent the y axis spans at least, low and high in the series' own unit, padded as the data
    # are (a share: 0 to 1, though every point lies near 1); None: the data's alone
    y_range: tuple[float, float] | None = None
    figure: str | None = None  # an SVG under build/ shown in place of the plot (x, series empty)
    # step lines over x, each {"y": [...], "count": n}: how many records took it (the ADC's decision
    # paths), drawn weighted by their counts beside or instead of the series
    paths: list[dict[str, Any]] = field(default_factory=list)
    # each axis's ticks where its values alone do not say: "integer" (whole-number ticks, never an
    # exponent), "code" (an output code or a code estimate: as "integer", whatever the values),
    # "step" (a decision or stage index: 0 and at least every even step labelled, every step
    # ticked) or "real" (continuous, though the values are whole)
    x_ticks: str | None = None
    y_ticks: str | None = None
    # x is categories, not a quantity: x the indices 0, 1, 2, ... and these their names, the ticks
    # (each category ticked by its name, angled where they would collide; x_ticks unused)
    x_labels: list[str] | None = None
    # y is categories (a map's rows: a rate, a signal): y the indices 0, 1, 2, ..., bottom first, and
    # these their names, the ticks (a map's row j between the edges j - 0.5 and j + 0.5; y_ticks unused)
    y_labels: list[str] | None = None
    # the series are a histogram: each y the count (or share) in its bin, centred on its x and as
    # wide as x's even step (an output code; a voltage's 25 µV), drawn as a step outline without
    # markers or fill, so compared instances overlay
    histogram: bool = False
    # the legend's title, where the series are values of one quantity (the common modes)
    legend_title: str | None = None
    # labelled lines across the plot (``Marker``: at an x, a bandwidth or a tone; at a y, a floor)
    # and labelled ranges of x shaded behind the curves (``Band``: a line's bins)
    x_markers: list[Marker] = field(default_factory=list)
    y_markers: list[Marker] = field(default_factory=list)
    x_bands: list[Band] = field(default_factory=list)
    # a map over x and y (``Heatmap``: an eye, a decision-path density), x and series empty or
    # curves over it
    heatmap: Heatmap | None = None
    # further maps over the same axes on the one colour scale, drawn in order over ``heatmap`` (a
    # board's maps per net and layer, each shown or hidden by a page's boxes: ``Heatmap.keys``)
    maps: list[Heatmap] = field(default_factory=list)
    # a page shows the maps' colours linear and by decade behind a switch
    scales: bool = False
    # many traces over one x, thin and see-through (``Traces``: an eye diagram's sampled windows)
    traces: Traces | None = None
    # the series drawn dashed (a reference beside what is measured), by their labels
    dashed: list[str] = field(default_factory=list)
    # a series' spread, shaded in its colour under it: its low and high at each x (a median's 5 to
    # 95 % of draws), by the series' label; None where a point has none
    spreads: dict[str, tuple[list[float | None], list[float | None]]] = field(default_factory=dict)
    # points scattered over the axes, outlines and short texts on them
    points: list[Points] = field(default_factory=list)
    shapes: list[Shape] = field(default_factory=list)
    notes: list[Note] = field(default_factory=list)
    # a second x axis along the top, linear in the first
    x2: SecondAxis | None = None
    # a second y axis along the right, its own curves on their own scale (``RightAxis``)
    y2: RightAxis | None = None
    # x and y to one scale (a board's map in mm: a square stays square)
    equal: bool = False
    # a board (or a chip) from above: drawn as a picture of it, the figure's full width, no frame,
    # ticks or axis labels, a scale bar under it (implies ``equal``)
    board: bool = False
    # curves of several instances or analyses over the same axes, each curve's by its label (every
    # curve named, or none): an instance's colour is its place among them (blue first), an
    # analysis's line its place among them (``LineStyle``, solid first, six at most); with analyses
    # alone, every curve in blue (one instance's). A legend names the instances by colour and the
    # analyses by line, in ink where both are named
    instances: dict[str, str] = field(default_factory=dict)
    analyses: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.grouped():
            return
        for kind, names in (("instances", self.instances), ("analyses", self.analyses)):
            if names and set(names) != set(self.series):
                raise ValueError(f"{self.name}: {kind} name each of its curves {list(self.series)}, not {list(names)}")
        coloured = [
            what
            for what, held in (
                ("a right axis", self.y2 is not None),
                ("dashed curves", self.dashed),
                ("spreads", self.spreads),
                ("points", self.points),
                ("traces", self.traces is not None),
                ("shapes in a curve's colour", any(shape.series for shape in self.shapes)),
            )
            if held
        ]
        if coloured:
            # their colours and lines would read as an instance's or an analysis's
            raise ValueError(f"{self.name}: curves named by instance or analysis take no {', '.join(coloured)}")
        pairs = [(self.instances.get(label), self.analyses.get(label)) for label in self.series]
        if len(set(pairs)) < len(pairs):
            raise ValueError(f"{self.name}: two curves of one instance and one analysis would be drawn alike")
        if len(self.analysis_names()) > len(LineStyle):
            raise ValueError(
                f"{self.name}: {len(self.analysis_names())} analyses on one chart, {len(LineStyle)} line styles "
                "(LineStyle); what a seventh takes is not decided"
            )

    def grouped(self) -> bool:
        """Whether its curves are named by instance or analysis (``instances``, ``analyses``)."""
        return bool(self.instances or self.analyses)

    def instance_names(self) -> list[str]:
        """Its curves' instances, each once, in the curves' order (their colours')."""
        return list(dict.fromkeys(self.instances[label] for label in self.series if label in self.instances))

    def analysis_names(self) -> list[str]:
        """Its curves' analyses, each once, in the curves' order (their lines')."""
        return list(dict.fromkeys(self.analyses[label] for label in self.series if label in self.analyses))

    def curves(self) -> list[str]:
        """Its curves' labels: the left axis's, then the right's (``y2``)."""
        return [*self.series, *(self.y2.series if self.y2 is not None else ())]

    def hue(self, label: str) -> int:
        """The colour a curve takes, counted from 0 (the palette's wrapping not applied): the
        left's in order, the right's after them, or a paired right curve its left partner's; a
        named instance's curves its place among the instances, a named analysis's alone the first."""
        if self.grouped() and label in self.series:
            return self.instance_names().index(self.instances[label]) if self.instances else 0
        if label in self.series:
            return list(self.series).index(label)
        right = list(self.y2.series) if self.y2 is not None else []
        if label not in right:
            raise ValueError(f"{self.name}: {label!r} is none of its curves {self.curves()}")
        return right.index(label) + (0 if self.y2 is not None and self.y2.paired else len(self.series))

    def hues(self) -> int:
        """How many colours its curves take: the next set's (points, traces) first."""
        if self.grouped():
            return len(self.instance_names()) or 1
        paired = self.y2 is None or self.y2.paired
        return len(self.series) + (0 if paired or self.y2 is None else len(self.y2.series))

    def style(self, label: str) -> LineStyle:
        """The line a curve takes: its analysis's in their order, dashed where it is (``dashed``, a
        paired right axis's), else solid."""
        if label in self.analyses:
            return list(LineStyle)[self.analysis_names().index(self.analyses[label])]
        paired = self.y2 is not None and self.y2.paired and label in self.y2.series
        return LineStyle.DASHED if label in self.dashed or paired else LineStyle.SOLID

    def dense(self) -> bool:
        """Whether its curves are more points than are marked (over 100: an INL over every code, a
        spectrum), each drawn as a plain line."""
        return len(self.x) > 100

    def every_map(self) -> list[Heatmap]:
        """Its maps in drawing order: ``heatmap``, then ``maps``."""
        return [*([self.heatmap] if self.heatmap is not None else []), *self.maps]


@dataclass
class Figure:
    """Several plots as one figure's panels, in a grid ``columns`` wide, row by row (one column: one
    above another, as a waveform's aggressors over its victim): sharing x (one x axis under the last
    row, every panel over one range) or y (one y axis at the first column) where they are the same
    quantity. Its title stands over the panels, each panel's own over it. ``switched``: a page
    shows one panel at a time behind a switch, each a plot of its own under the figure's title (a
    TDR's impedance, reflection and voltage; an eye's waveforms); on paper and in Markdown, all.
    ``heights``: each row's height as a share of a panel's own (300 px), every row 1 where empty (a
    spectrum's densities 1.5 over its decades' 0.75, as a figure of unequal parts)."""

    name: str
    title: str
    panels: list[Plot]
    columns: int = 1
    share_x: bool = False
    share_y: bool = False
    switched: bool = False
    heights: list[float] = field(default_factory=list)

    def __post_init__(self) -> None:
        rows = math.ceil(len(self.panels) / max(1, self.columns))
        if self.heights and (len(self.heights) != rows or any(not height > 0 for height in self.heights)):
            raise ValueError(f"{self.name}: {rows} rows of panels take {rows} positive heights, not {self.heights}")


@dataclass(frozen=True)
class Timing:
    """A timing diagram: digital signals over one period of symbols, each row a string of ``0``
    and ``1`` (one symbol each, every row one length), drawn as a timing chart is (tikz-timing's
    look): each row's name at its left, its wave between dotted low and high levels, a light rule
    every ``rule`` symbols, the symbols counted under the rows. ``before`` and ``after``: how many
    symbols of the period before and after are shown (the rows repeat), the period's edges then
    dashed; ``arrows``: a row's edges marked with arrowheads, ``"edges"`` every one, ``"rising"``
    its rises alone (a clock's active edges); ``tick``: a count every that many symbols (None:
    about twelve over the period, a power of two)."""

    name: str
    title: str
    rows: dict[str, str]
    before: int = 0
    after: int = 0
    arrows: dict[str, str] = field(default_factory=dict)
    tick: int | None = None
    rule: int = 4

    def __post_init__(self) -> None:
        lengths = {len(bits) for bits in self.rows.values()}
        if not self.rows or len(lengths) != 1 or any(set(bits) - {"0", "1"} for bits in self.rows.values()):
            raise ValueError(f"{self.name}: a timing's rows are strings of 0 and 1, all one length")
        if not 0 <= self.before <= lengths.pop() or self.after < 0:
            raise ValueError(f"{self.name}: before is 0 to a period, after at least 0")
        if set(self.arrows) - set(self.rows) or set(self.arrows.values()) - {"edges", "rising"}:
            raise ValueError(f'{self.name}: arrows name rows, each "edges" or "rising"')

    @property
    def period(self) -> int:
        """Symbols in one period."""
        return len(next(iter(self.rows.values())))

    def ticks(self) -> list[int]:
        """The counted symbols: every ``tick`` from 0, and the period's last."""
        step = self.tick or 2 ** max(0, round(math.log2(self.period / 12)))
        counted = list(range(0, self.period + 1, step))
        return counted if counted[-1] == self.period else [*counted, self.period]

    def shown(self, row: str) -> str:
        """A row's bits as drawn: the last ``before`` of the period before, the period, the first
        ``after`` of the one after (repeating)."""
        bits = self.rows[row]
        return bits[len(bits) - self.before :] + bits + (bits * (self.after // len(bits) + 1))[: self.after]


def rounded(value: float) -> float:
    """``value`` to six significant digits (NaN and infinities as they are): a spec's numbers at the
    precision a figure shows them."""
    value = float(value)
    return float(f"{value:.6g}") if math.isfinite(value) else value


def rounded_plot(
    name: str, title: str, x_label: str, y_label: str, x, series: Mapping[str, Any], **options: Any
) -> Plot:
    """A figure's spec, its x values and every series to six significant digits (``rounded``); the
    other fields as ``Plot`` takes them."""
    return Plot(
        name=name,
        title=title,
        x_label=x_label,
        y_label=y_label,
        x=[rounded(value) for value in x],
        series={label: [rounded(value) for value in ys] for label, ys in series.items()},
        **options,
    )


def shared(specs: Sequence[Plot | Figure | Timing]) -> list[Plot | Figure | Timing]:
    """A record's figures with its analyses over the same axes on one chart: the plots of one curve
    and nothing more whose axes agree (``_axes``) merged in the first one's place, each curve
    named by what its plot's title says apart from the others' (``_apart``), its line its
    analysis's in the one blue (``Plot.analyses``); the rest as they were. Dense curves
    (``Plot.dense``: an INL over every code, a spectrum) keep a plot each, their lines in one
    blue not told apart, as do curves one chart would flatten (``_flattened``: adc's energy beside
    its DAC's), the owner's (2026-12-14)."""
    groups: dict[tuple[Any, ...], list[Plot]] = {}
    for spec in specs:
        if isinstance(spec, Plot) and _alone(spec):
            groups.setdefault(_axes(spec), []).append(spec)
    together = [group for group in groups.values() if len(group) > 1 and not _flattened(group)]
    merged = {id(group[0]): _merged(group) for group in together}
    gone = {id(plot) for group in together for plot in group[1:]}
    return [merged.get(id(spec), spec) for spec in specs if id(spec) not in gone]


def _axes(plot: Plot) -> tuple[Any, ...]:
    """What two plots must agree in to share a chart: each axis's label (its quantity and its unit:
    ``Max |INL| (LSB)`` is not ``Max |INL| (DAC LSB)``), scale (log or linear), ticks and
    categories, the range y spans at least, x's values (one x under every curve), and whether the
    curves are a histogram's steps."""
    return (
        plot.x_label,
        plot.y_label,
        plot.x_log,
        plot.y_log,
        plot.x_ticks,
        plot.y_ticks,
        tuple(plot.x_labels or ()),
        tuple(plot.y_labels or ()),
        plot.y_range,
        tuple(plot.x),
        plot.histogram,
    )


def _alone(plot: Plot) -> bool:
    """Whether a plot is one curve of few points over its axes and nothing more (no legend title,
    marker, band, map, point or second axis to merge)."""
    bare = Plot(
        plot.name,
        plot.title,
        plot.x_label,
        plot.y_label,
        plot.x,
        plot.series,
        x_log=plot.x_log,
        y_log=plot.y_log,
        y_range=plot.y_range,
        x_ticks=plot.x_ticks,
        y_ticks=plot.y_ticks,
        x_labels=plot.x_labels,
        y_labels=plot.y_labels,
        histogram=plot.histogram,
    )
    return len(plot.series) == 1 and not plot.dense() and plot == bare


def _flattened(plots: list[Plot]) -> bool:
    """Whether one chart of these plots' curves would flatten one: a curve that rises or falls
    spanning less than a tenth of the chart's height (adc's energy per conversion, 28.9 pJ, beside
    its DAC's 1 pJ, each varying by 0.12 pJ), in decades on a log axis."""
    spans = []
    for plot in plots:
        values = [
            math.log10(value) if plot.y_log else value
            for value in next(iter(plot.series.values()))
            if value is not None and math.isfinite(value) and (value > 0 or not plot.y_log)
        ]
        if values:
            spans.append((min(values), max(values)))
    if not spans:
        return False
    height = max(top for _, top in spans) - min(bottom for bottom, _ in spans)
    return any(0 < top - bottom < 0.1 * height for bottom, top in spans)


def _merged(plots: list[Plot]) -> Plot:
    """Plots of one curve over the same axes as one chart of their analyses, named ``a_and_b``."""
    title, names = _apart([plot.title for plot in plots])
    if not all(names) or len(set(names)) < len(names):  # their titles do not tell them apart
        title, names = plots[0].title, [plot.name for plot in plots]
    return replace(
        plots[0],
        name="_and_".join(plot.name for plot in plots),
        title=title,
        series={name: next(iter(plot.series.values())) for name, plot in zip(names, plots, strict=True)},
        analyses={name: name for name in names},
    )


def _apart(titles: list[str]) -> tuple[str, list[str]]:
    """The words titles share before and after what tells them apart, as one title over them all,
    and each one's own words: ``Delay at 0.5 mV over the supply`` and ``Delay at 100 mV over the
    supply`` are ``Delay at 0.5 mV and 100 mV over the supply``, ``0.5 mV`` and ``100 mV`` (a
    number keeps the word after it, its unit, and the one before it)."""
    words = [title.split() for title in titles]
    shortest = min(len(each) for each in words)
    head = 0
    while head < shortest and len({each[head] for each in words}) == 1:
        head += 1
    tail = 0
    while head + tail < shortest and len({each[-1 - tail] for each in words}) == 1:
        tail += 1
    number = re.compile(r"[-+]?\d+(?:\.\d+)?")
    if head and number.fullmatch(words[0][head - 1]):
        head -= 1  # a number they share keeps its unit (``at 1 MHz``, ``at 1 GHz``: ``1 MHz``, ``1 GHz``)
    while tail and any(number.fullmatch(each[len(each) - tail - 1]) for each in words if len(each) > tail):
        tail -= 1  # its unit
    own = [" ".join(each[head : len(each) - tail]) for each in words]
    together = own[0] if len(own) == 1 else f"{', '.join(own[:-1])} and {own[-1]}"
    title = " ".join(
        part for part in (" ".join(words[0][:head]), together, " ".join(words[0][len(words[0]) - tail :])) if part
    )
    return title, own


def true_runs(mask) -> list[tuple[int, int]]:
    """The first and the last index of each run of True in ``mask``, in order (a band's span)."""
    edges = np.flatnonzero(np.diff(np.concatenate(([0], np.asarray(mask, dtype=np.int8), [0]))))
    return [(int(start), int(stop) - 1) for start, stop in zip(edges[::2], edges[1::2], strict=True)]


def floats(array) -> list[float]:
    """An array as a spec's list of floats."""
    return [float(value) for value in array]


def finite_markers(points: Mapping[str, float]) -> list[Marker]:
    """A labelled marker at each finite value of ``points`` (label -> value)."""
    return [Marker(value, label) for label, value in points.items() if math.isfinite(value)]
