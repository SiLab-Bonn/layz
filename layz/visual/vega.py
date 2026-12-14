"""The notation as files in standard formats: a ``Plot`` or a ``Figure`` as a Vega-Lite v5 document
(``vega_lite``), a ``Timing`` as WaveDrom's WaveJSON (``wavejson``), and either read back to the
spec it came from, field for field (``read``).

A Vega-Lite viewer (the Vega editor, an editor's preview) draws the document as a plot: each part
of the spec a layer named by what it holds (``series``, ``spreads``, ``paths``, ``heatmap``, ...),
its numbers and labels in the layer's data rows (a curve's or an outline's values an array in one
row, which a ``flatten`` transform spreads into points) and in its encodings (the axes' titles and
scales, the colours by curve, the categories' names). What Vega-Lite has no words for (a board's
look, the tick kinds, an outline's fill, a map's page keys, a second x axis) is kept under the
document's ``usermeta.flow``, by the layer's name and, for repeated parts, their index; a WaveJSON
document keeps what a timing diagram adds to its waves under the same key. NaN is written as null
and reads back as None, as a record's JSON keeps it.

Ref: Vega-Lite 5, https://vega.github.io/vega-lite/docs/ (``flatten``, ``scale.domain.unionWith``,
``axis.labelExpr``, ``resolve``); WaveDrom's WaveJSON, https://wavedrom.com/tutorial.html.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import MISSING, fields
from enum import Enum
from typing import Any

from . import (
    Band,
    Figure,
    Heatmap,
    LineStyle,
    Marker,
    Note,
    Plot,
    Points,
    RightAxis,
    SecondAxis,
    Shape,
    Timing,
    Traces,
    axes,
    palette,
)
from .palette import Ramp, Scheme

SCHEMA = "https://vega.github.io/schema/vega-lite/v5.json"
PANEL = 300.0  # a panel's frame height in px, of which ``Figure.heights`` are shares
_WHOLE = ("integer", "code", "step")  # the tick kinds that count whole numbers
_INDEXED = "[datum.value]"  # a categories' axis labels: a JSON array of names indexed by the tick
_GROUPED = "[datum.group]"  # a set of traces' name: a JSON array of names indexed by its set


# ---------------------------------------------------------------- values


def _num(value: float | None) -> float | None:
    """A number as a document holds it: a float, NaN as None (JSON's null)."""
    if value is None:
        return None
    number = float(value)
    return None if math.isnan(number) else number


def _nums(values: Iterable[float | None]) -> list[float | None]:
    return [_num(value) for value in values]


def _defaults(kind: Any) -> dict[str, Any]:
    """A dataclass's defaults by field name (a factory's made)."""
    out: dict[str, Any] = {}
    for item in fields(kind):
        if item.default is not MISSING:
            out[item.name] = item.default
        elif item.default_factory is not MISSING:
            out[item.name] = item.default_factory()
    return out


def _changed(part: Any, names: Sequence[str]) -> dict[str, Any]:
    """The fields ``names`` of a part that differ from their defaults, as JSON (an enum by name)."""
    defaults = _defaults(type(part))
    return {
        name: value.name if isinstance(value, Enum) else value
        for name in names
        if (value := getattr(part, name)) != defaults[name]
    }


def _given(kept: Mapping[str, Any]) -> dict[str, Any]:
    """Fields kept by ``_changed`` as the spec takes them (a ramp by name)."""
    return {name: Ramp[value] if name == "ramp" else value for name, value in kept.items()}


def _scheme(ramp: Ramp) -> dict[str, Any]:
    """A ramp as a Vega colour scheme: the density colours plasma's, blue to red redblue reversed."""
    return {"scheme": "plasma"} if ramp is Ramp.DENSITY else {"scheme": "redblue", "reverse": True}


def _ramp(scale: Mapping[str, Any]) -> Ramp:
    """The ramp a Vega colour scheme stands for (``_scheme``)."""
    if scale.get("scheme") == "plasma":
        return Ramp.DENSITY
    if scale.get("scheme") == "redblue" and scale.get("reverse"):
        return Ramp.BLUE_RED
    raise ValueError(f"no ramp is drawn in the colour scheme {scale}")


def _parsed(expression: str, suffix: str) -> list[Any]:
    """The JSON array an expression indexes (``["a","b"][datum.value]``: ``["a", "b"]``)."""
    return json.loads(expression.removesuffix(suffix))


# ---------------------------------------------------------------- a plot's encodings


def _scale(log: bool, span: Sequence[float] | None = None) -> dict[str, Any]:
    """A position scale: by decade or linear (not stretched to zero), over at least ``span``."""
    scale: dict[str, Any] = {"type": "log"} if log else {"zero": False}
    if span is not None:
        scale["domain"] = {"unionWith": [float(span[0]), float(span[1])]}
    return scale


def _ticks(names: Sequence[str] | None, kind: str | None, *, across: bool) -> dict[str, Any]:
    """An axis's ticks: categories by their names (a tick at each index, its label the name it
    indexes, angled where they would collide), whole numbers at least a step apart, or Vega's own."""
    if names is not None:
        axis: dict[str, Any] = {
            "values": list(range(len(names))),
            "labelExpr": json.dumps(list(names), ensure_ascii=False) + _INDEXED,
        }
        if across and axes.crowded(names):
            axis["labelAngle"] = -45
        return {"axis": axis}
    return {"axis": {"tickMinStep": 1}} if kind in _WHOLE else {}


def _x(plot: Plot, field: str) -> dict[str, Any]:
    """The x encoding of a layer's ``field``: every layer's alike, so that Vega merges one axis."""
    return {
        "field": field,
        "type": "quantitative",
        "title": plot.x_label,
        "scale": _scale(plot.x_log),
        **_ticks(plot.x_labels, plot.x_ticks, across=True),
    }


def _y(plot: Plot, field: str) -> dict[str, Any]:
    """The y encoding of a layer's ``field`` on the left axis."""
    return {
        "field": field,
        "type": "quantitative",
        "title": plot.y_label,
        "scale": _scale(plot.y_log, plot.y_range),
        **_ticks(plot.y_labels, plot.y_ticks, across=False),
    }


def _right(right: RightAxis, field: str) -> dict[str, Any]:
    """The y encoding of a layer's ``field`` on the right axis (``Plot.y2``)."""
    return {
        "field": field,
        "type": "quantitative",
        "title": right.label,
        "scale": _scale(right.log, right.range),
        "axis": {"orient": "right"},
    }


def _colour(plot: Plot, field: str = "series") -> dict[str, Any]:
    """The curves' colours, by the label in ``field``: one scale and one legend over the curves (a
    paired right axis's taking their partners'), the labelled sets of points and the sets of
    traces, in that order."""
    paired = plot.y2 is not None and plot.y2.paired
    order = [
        *plot.series,
        *(plot.y2.series if plot.y2 is not None and not paired else ()),
        *(points.label for points in plot.points if points.label and points.values is None),
        *(plot.traces.groups if plot.traces is not None else ()),
    ]
    return {
        "field": field,
        "type": "nominal",
        "sort": list(dict.fromkeys(order)),
        "legend": {"title": plot.legend_title},
    }


# ---------------------------------------------------------------- a plot's layers


def _curves(plot: Plot, name: str, curves: Mapping[str, Sequence[float]], y: dict[str, Any]) -> dict[str, Any]:
    """Curves over the plot's x, a row to each (its label, whether dashed, its instance and its
    analysis where named, x and its values); the series' layer, without curves, a row of x alone
    (the plot's x, which paths and maps draw on)."""
    x = _nums(plot.x)
    rows: list[dict[str, Any]] = [
        {
            "series": label,
            **({"dashed": label in plot.dashed} if plot.dashed else {}),
            **({"instance": plot.instances[label]} if label in plot.instances else {}),
            **({"analysis": plot.analyses[label]} if label in plot.analyses else {}),
            "x": x,
            "y": _nums(values),
        }
        for label, values in curves.items()
    ]
    if not rows and name == "series" and x:
        rows = [{"x": x, "y": []}]
    mark: dict[str, Any] = {"type": "line", "strokeWidth": 2}
    mark |= {"interpolate": "step"} if plot.histogram else {"point": not plot.dense()}
    encoding = {"x": _x(plot, "x"), "y": y, "color": _colour(plot)}
    if name == "y2" and plot.y2 is not None and plot.y2.paired:
        # each right curve in its left partner's colour (the left curve in its place), dashed
        partners = list(plot.series)
        for index, row in enumerate(rows):
            row["partner"] = partners[index] if index < len(partners) else row["series"]
        encoding["color"] = _colour(plot, "partner")
        mark["strokeDash"] = LineStyle.DASHED.dash
    elif plot.grouped():
        encoding |= _grouped(plot)
    elif plot.dashed:
        encoding["strokeDash"] = _dash()
    return {
        "name": name,
        "data": {"values": rows},
        "transform": [{"flatten": ["x", "y"]}],
        "mark": mark,
        "encoding": encoding,
    }


def _dash() -> dict[str, Any]:
    """The dashed curves' dashes, by the ``dashed`` column (no legend of its own)."""
    return {
        "field": "dashed",
        "type": "nominal",
        "scale": {"domain": [False, True], "range": [LineStyle.SOLID.dash, LineStyle.DASHED.dash]},
        "legend": None,
    }


def _grouped(plot: Plot) -> dict[str, Any]:
    """Curves named by instance and analysis (``Plot.instances``, ``analyses``): the colour by the
    ``instance`` column (the one blue where there are analyses alone), the dashes by the
    ``analysis`` column, each analysis its line; the legend title over the instances, else the
    analyses."""
    encoding: dict[str, Any] = {"color": {"value": palette.series(0, Scheme.LIGHT)}}
    if plot.instances:
        names = plot.instance_names()
        encoding["color"] = {
            "field": "instance",
            "type": "nominal",
            "sort": names,
            "legend": {"title": plot.legend_title},
        }
    if plot.analyses:
        names = plot.analysis_names()
        encoding["strokeDash"] = {
            "field": "analysis",
            "type": "nominal",
            "sort": names,
            "scale": {"domain": names, "range": [style.dash for style in list(LineStyle)[: len(names)]]},
            "legend": {"title": None if plot.instances else plot.legend_title},
        }
    return encoding


def _spreads(
    plot: Plot, name: str, spreads: Mapping[str, tuple[list[float | None], list[float | None]]], y: dict[str, Any]
) -> dict[str, Any]:
    """Curves' spreads shaded in their colours, a row to each (its curve's label, x, lows, highs)."""
    rows = [
        {"series": label, "x": _nums(plot.x), "low": _nums(low), "high": _nums(high)}
        for label, (low, high) in spreads.items()
    ]
    return {
        "name": name,
        "data": {"values": rows},
        "transform": [{"flatten": ["x", "low", "high"]}],
        "mark": {"type": "area", "opacity": 0.2},
        "encoding": {"x": _x(plot, "x"), "y": y, "y2": {"field": "high"}, "color": _colour(plot)},
    }


def _paths(plot: Plot) -> dict[str, Any]:
    """Decision paths as step lines in the guides' grey, a row to each (its index, its own keys:
    its values and its count), weighted by count."""
    x = _nums(plot.x)
    rows = [
        {"path": index, **path, "y": _nums(path["y"]), "x": x[: len(path["y"])]}
        for index, path in enumerate(plot.paths)
    ]
    return {
        "name": "paths",
        "data": {"values": rows},
        "transform": [{"flatten": ["x", "y"]}],
        "mark": {"type": "line", "interpolate": "step-after", "color": palette.guide(Scheme.LIGHT)},
        "encoding": {
            "x": _x(plot, "x"),
            "y": _y(plot, "y"),
            "detail": {"field": "path", "type": "nominal"},
            "opacity": {"field": "count", "type": "quantitative", "scale": {"range": [0.15, 1.0]}, "legend": None},
            "strokeWidth": {"field": "count", "type": "quantitative", "scale": {"range": [1.0, 4.0]}, "legend": None},
        },
    }


def _text(**mark: Any) -> dict[str, Any]:
    return {"type": "text", "fontSize": 12, **mark}


def _markers(plot: Plot, which: str) -> dict[str, Any]:
    """Labelled lines at an x or a y (``Plot.x_markers``, ``y_markers``), a row to each: dashed
    rules, each label along its x's at the top or over its y's at the right."""
    across = which == "x"
    markers = plot.x_markers if across else plot.y_markers
    guide = palette.guide(Scheme.LIGHT)
    at = _x(plot, "at") if across else _y(plot, "at")
    label = {"text": {"field": "label", "type": "nominal"}}
    text = (
        {
            "mark": _text(angle=270, align="right", baseline="bottom", color=guide),
            "encoding": {"x": at, "y": {"value": 5}, **label},
        }
        if across
        else {
            "mark": _text(align="right", baseline="bottom", dx=-5, color=guide),
            "encoding": {"x": {"value": "width"}, "y": at, **label},
        }
    )
    return {
        "name": f"{which}_markers",
        "data": {"values": [{"at": _num(marker.at), "label": marker.label} for marker in markers]},
        "layer": [
            {"mark": {"type": "rule", "strokeDash": [5, 4], "color": guide}, "encoding": {"x" if across else "y": at}},
            text,
        ],
    }


def _bands(plot: Plot) -> dict[str, Any]:
    """Labelled ranges of x shaded behind the curves, a row to each, its label at the top."""
    guide = palette.guide(Scheme.LIGHT)
    middle = "sqrt(datum.low * datum.high)" if plot.x_log else "(datum.low + datum.high) / 2"
    return {
        "name": "x_bands",
        "data": {
            "values": [{"low": _num(band.low), "high": _num(band.high), "label": band.label} for band in plot.x_bands]
        },
        "layer": [
            {
                "mark": {"type": "rect", "color": guide, "opacity": 0.15},
                "encoding": {"x": _x(plot, "low"), "x2": {"field": "high"}},
            },
            {
                "transform": [{"calculate": middle, "as": "middle"}],
                "mark": _text(baseline="top", color=guide),
                "encoding": {"x": _x(plot, "middle"), "y": {"value": 5}, "text": {"field": "label", "type": "nominal"}},
            },
        ],
    }


def _map(plot: Plot, heatmap: Heatmap) -> dict[str, Any]:
    """A map as its cells, a row to each row of cells (its y edges, its cells' x edges and values),
    filled on the ramp's colours (by decade, over its fixed range, clamped), titled; each cell's
    value written in it where the map asks."""
    rows = [
        {
            "y": _num(heatmap.y[j]),
            "y2": _num(heatmap.y[j + 1]),
            "x": _nums(heatmap.x[:-1]),
            "x2": _nums(heatmap.x[1:]),
            "z": _nums(row),
        }
        for j, row in enumerate(heatmap.z)
    ]
    scale = _scheme(heatmap.ramp) | ({"type": "log"} if heatmap.log else {})
    if heatmap.range is not None:
        scale |= {"domain": [float(heatmap.range[0]), float(heatmap.range[1])], "clamp": True}
    cells = {
        "mark": {"type": "rect"},
        "encoding": {
            "x": _x(plot, "x"),
            "x2": {"field": "x2"},
            "y": _y(plot, "y"),
            "y2": {"field": "y2"},
            "fill": {"field": "z", "type": "quantitative", "scale": scale, "legend": {"title": heatmap.label}},
        },
    }
    layer: dict[str, Any] = {"data": {"values": rows}, "transform": [{"flatten": ["x", "x2", "z"]}]}
    if not heatmap.annotate:
        return layer | cells
    values = {
        "transform": [
            {"calculate": "(datum.x + datum.x2) / 2", "as": "across"},
            {"calculate": "(datum.y + datum.y2) / 2", "as": "up"},
        ],
        "mark": {"type": "text", "fontSize": 11},
        "encoding": {
            "x": _x(plot, "across"),
            "y": _y(plot, "up"),
            "text": {"field": "z", "type": "quantitative", "format": ".4g"},
        },
    }
    return layer | {"layer": [cells, values]}


def _map_kept(heatmap: Heatmap) -> dict[str, Any]:
    """What a map's layer cannot say: the page's keys, the outlines it shows inside."""
    kept: dict[str, Any] = {"keys": list(heatmap.keys)} if heatmap.keys else {}
    if heatmap.outline:
        kept["outline"] = [[[float(px), float(py)] for px, py in ring] for ring in heatmap.outline]
    return kept


def _traces(plot: Plot, traces: Traces) -> tuple[dict[str, Any], dict[str, Any]]:
    """Traces as thin see-through lines, a row to each (its index, x, its values, its weight and
    set where it has them; a row of x alone where there are none), coloured by set (its name from
    the sets' array), else by weight on the ramp, else all in the ramp's middle colour; and what
    the layer cannot then say (the ramp and the colour bar's title)."""
    x = _nums(traces.x)
    rows: list[dict[str, Any]] = [
        {
            "trace": index,
            "x": x,
            "y": _nums(row),
            **({"weight": _num(traces.weight[index])} if traces.weight else {}),
            **({"group": traces.group[index]} if traces.group else {}),
        }
        for index, row in enumerate(traces.y)
    ]
    if not rows and x:
        rows = [{"x": x, "y": []}]
    mark: dict[str, Any] = {"type": "line", "strokeWidth": traces.width, "strokeOpacity": traces.opacity}
    encoding = {"x": _x(plot, "x"), "y": _y(plot, "y"), "detail": {"field": "trace", "type": "nominal"}}
    transform: list[dict[str, Any]] = [{"flatten": ["x", "y"]}]
    kept: dict[str, Any] = {}
    if traces.groups:
        transform.append({"calculate": json.dumps(traces.groups, ensure_ascii=False) + _GROUPED, "as": "series"})
        encoding["color"] = _colour(plot)
        kept = _changed(traces, ("ramp", "label"))
    elif traces.weight:
        encoding["stroke"] = {
            "field": "weight",
            "type": "quantitative",
            "scale": _scheme(traces.ramp) | {"domain": [0.0, 1.0]},
            "legend": {"title": traces.label} if traces.label else None,
        }
    else:
        mark["color"] = palette.density(traces.ramp)[2]  # the ramp's middle
        kept = _changed(traces, ("ramp", "label"))
    layer = {"name": "traces", "data": {"values": rows}, "transform": transform, "mark": mark, "encoding": encoding}
    return layer, kept


def _points(plot: Plot, points: Points) -> tuple[dict[str, Any], dict[str, Any]]:
    """A set of points as dots, one row (its label, x, y and values where it has them): filled by
    value on the ramp (by decade), titled; else in its label's colour; and what the layer cannot
    then say (the values' title, scale and ramp, where they have none)."""
    valued = points.values is not None
    row = {"series": points.label, "x": _nums(points.x), "y": _nums(points.y)}
    if points.values is not None:
        row["value"] = _nums(points.values)
    encoding: dict[str, Any] = {"x": _x(plot, "x"), "y": _y(plot, "y")}
    if valued:
        scale = _scheme(points.ramp) | ({"type": "log"} if points.log else {})
        encoding["fill"] = {
            "field": "value",
            "type": "quantitative",
            "scale": scale,
            "legend": {"title": points.value_label},
        }
    elif points.label:
        encoding["color"] = _colour(plot)
    layer = {
        "data": {"values": [row]},
        "transform": [{"flatten": ["x", "y", *(["value"] if valued else [])]}],
        "mark": {"type": "circle", "size": 20, "opacity": 1},
        "encoding": encoding,
    }
    return layer, {} if valued else _changed(points, ("value_label", "log", "ramp"))


def _shape(plot: Plot, shape: Shape) -> dict[str, Any]:
    """An outline as a line through its corners in order, one row (its label, its curve, x, y),
    closed or open; dashed in the ink, filled with the paper, or a board's copper in grey; in its
    curve's colour where it names one; its label over its highest corner."""
    row = {"label": shape.label, "series": shape.series, "x": _nums(shape.x), "y": _nums(shape.y)}
    if shape.filled:
        look: dict[str, Any] = {"fill": palette.paper(Scheme.LIGHT), "strokeWidth": 1.2}
    elif shape.outline:
        look = {"fill": palette.quiet(Scheme.LIGHT), "fillOpacity": 0.35, "strokeOpacity": 0}
    else:
        look = {"strokeDash": [5, 4], "strokeWidth": 1.2}
    line = {
        "mark": {
            "type": "line",
            "interpolate": "linear-closed" if shape.closed else "linear",
            "color": palette.ink(Scheme.LIGHT),
            **look,
        },
        "encoding": {
            "x": _x(plot, "x"),
            "y": _y(plot, "y"),
            "order": {"value": None},  # the corners in their order, not sorted by x
            **({"color": _colour(plot)} if shape.series else {}),
        },
    }
    layer: dict[str, Any] = {"data": {"values": [row]}, "transform": [{"flatten": ["x", "y"]}]}
    if not shape.label:
        return layer | line
    label = {
        "transform": [
            {"window": [{"op": "row_number", "as": "rank"}], "sort": [{"field": "y", "order": "descending"}]},
            {"filter": "datum.rank == 1"},
        ],
        "mark": _text(baseline="bottom", dy=-5),
        "encoding": {"x": _x(plot, "x"), "y": _y(plot, "y"), "text": {"field": "label", "type": "nominal"}},
    }
    return layer | {"layer": [line, label]}


def _notes(plot: Plot) -> dict[str, Any]:
    """Short texts at points, a row to each."""
    return {
        "name": "notes",
        "data": {"values": [{"x": _num(note.x), "y": _num(note.y), "text": note.text} for note in plot.notes]},
        "mark": _text(align="left", baseline="bottom", dx=3, dy=-3),
        "encoding": {"x": _x(plot, "x"), "y": _y(plot, "y"), "text": {"field": "text", "type": "nominal"}},
    }


def _plot_document(plot: Plot) -> tuple[dict[str, Any], dict[str, Any]]:
    """A plot's Vega-Lite document without its ``$schema``, and what goes under its ``usermeta.flow``.
    Its layers in drawing order: the maps, the traces, the bands, the paths, the spreads, the
    series (always: they carry the axes), the points, the outlines, the notes, the markers; with a
    right axis these under one layer and its curves under another, their y scales independent."""
    kept = _changed(plot, ("figure", "x_ticks", "y_ticks", "scales", "equal", "board"))
    if plot.x2 is not None:  # no Vega-Lite axis is linear in another
        kept["x2"] = _changed(plot.x2, ("offset",)) | {"label": plot.x2.label, "scale": plot.x2.scale}
    right_curves = list(plot.y2.series) if plot.y2 is not None else []
    right_spreads = {
        label: spread for label, spread in plot.spreads.items() if label in right_curves and label not in plot.series
    }
    left_spreads = {label: spread for label, spread in plot.spreads.items() if label not in right_spreads}
    left: list[dict[str, Any]] = []
    if plot.heatmap is not None:
        left.append({"name": "heatmap", **_map(plot, plot.heatmap)})
        if part := _map_kept(plot.heatmap):
            kept["heatmap"] = part
    if plot.maps:
        left.append({"name": "maps", "layer": [_map(plot, heatmap) for heatmap in plot.maps]})
        if part := {str(index): own for index, heatmap in enumerate(plot.maps) if (own := _map_kept(heatmap))}:
            kept["maps"] = part
    if plot.traces is not None:
        layer, part = _traces(plot, plot.traces)
        left.append(layer)
        if part:
            kept["traces"] = part
    if plot.x_bands:
        left.append(_bands(plot))
    if plot.paths:
        left.append(_paths(plot))
    if left_spreads:
        left.append(_spreads(plot, "spreads", left_spreads, _y(plot, "low")))
    left.append(_curves(plot, "series", plot.series, _y(plot, "y")))
    if plot.points:
        sets = [_points(plot, points) for points in plot.points]
        left.append({"name": "points", "layer": [layer for layer, _ in sets]})
        if part := {str(index): own for index, (_, own) in enumerate(sets) if own}:
            kept["points"] = part
    if plot.shapes:
        left.append({"name": "shapes", "layer": [_shape(plot, shape) for shape in plot.shapes]})
        if part := {
            str(index): own
            for index, shape in enumerate(plot.shapes)
            if (own := _changed(shape, ("filled", "outline")))
        }:
            kept["shapes"] = part
    if plot.notes:
        left.append(_notes(plot))
    if plot.x_markers:
        left.append(_markers(plot, "x"))
    if plot.y_markers:
        left.append(_markers(plot, "y"))
    # what the rows' columns cannot say: the dashed curves' order, or a label of no curve's
    if plot.dashed != [label for label in plot.curves() if label in plot.dashed]:
        kept["series"] = {"dashed": list(plot.dashed)}
    if list(plot.spreads) != [*left_spreads, *right_spreads]:
        kept["spreads"] = {"order": list(plot.spreads)}
    document: dict[str, Any] = {"name": plot.name, "title": plot.title}
    if plot.y2 is None:
        return document | {"layer": left}, kept
    right = [_curves(plot, "y2", plot.y2.series, _right(plot.y2, "y"))]
    if right_spreads:
        right.insert(0, _spreads(plot, "y2_spreads", right_spreads, _right(plot.y2, "low")))
    # the two sides unnamed: Vega-Lite names a side's own y scale after its layer, and a figure's
    # panels each have both
    return document | {"layer": [{"layer": left}, {"layer": right}], "resolve": {"scale": {"y": "independent"}}}, kept


def _figure_document(figure: Figure) -> dict[str, Any]:
    """A figure as Vega-Lite's concatenation of its panels' documents, in its grid, its axes'
    scales shared or each panel's own; each panel as high as its row's share of 300 px."""
    columns = max(1, figure.columns)
    panels: list[dict[str, Any]] = []
    kept: dict[str, Any] = {}
    own: dict[str, Any] = {}
    for index, panel in enumerate(figure.panels):
        document, part = _plot_document(panel)
        if figure.heights:
            document["height"] = PANEL * figure.heights[index // columns]
        if part:
            own[str(index)] = part
        panels.append(document)
    if figure.switched:
        kept["switched"] = True
    if own:  # a panel's own, as only a document's top may hold usermeta
        kept["panels"] = own
    if any(PANEL * height / PANEL != height for height in figure.heights):
        kept["heights"] = list(figure.heights)
    shared = {True: "shared", False: "independent"}
    document = {
        "$schema": SCHEMA,
        "name": figure.name,
        "title": figure.title,
        "concat": panels,
        "columns": figure.columns,
        "resolve": {"scale": {"x": shared[figure.share_x], "y": shared[figure.share_y]}},
    }
    return document | ({"usermeta": {"flow": kept}} if kept else {})


def vega_lite(spec: Plot | Figure) -> dict[str, Any]:
    """A plot or a figure as a Vega-Lite v5 document (plain JSON: NaN as null), which ``read``
    turns back into ``spec``."""
    if isinstance(spec, Figure):
        return _figure_document(spec)
    document, kept = _plot_document(spec)
    return {"$schema": SCHEMA, **document, **({"usermeta": {"flow": kept}} if kept else {})}


# ---------------------------------------------------------------- reading a plot back


def _named(node: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    """Every named layer under ``node``, at any depth, by its name."""
    found: dict[str, Mapping[str, Any]] = {}
    for child in node.get("layer", ()):
        if "name" in child:
            found[child["name"]] = child
        found |= _named(child)
    return found


def _rows(layer: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    return list(layer["data"]["values"]) if layer is not None else []


def _marked(layer: Mapping[str, Any], kind: str) -> Mapping[str, Any]:
    """A layer's own mark layer, or its sublayer of that ``kind`` of mark."""
    if "mark" in layer:
        return layer
    return next(child for child in layer["layer"] if child["mark"]["type"] == kind)


def _span(encoding: Mapping[str, Any]) -> tuple[float, float] | None:
    union = encoding.get("scale", {}).get("domain", {}).get("unionWith")
    return (union[0], union[1]) if union else None


def _log(encoding: Mapping[str, Any]) -> bool:
    return encoding.get("scale", {}).get("type") == "log"


def _names(encoding: Mapping[str, Any]) -> list[str] | None:
    expression = encoding.get("axis", {}).get("labelExpr")
    return None if expression is None else _parsed(expression, _INDEXED)


def _read_map(layer: Mapping[str, Any], kept: Mapping[str, Any]) -> Heatmap:
    rows = _rows(layer)
    fill = _marked(layer, "rect")["encoding"]["fill"]
    scale = fill.get("scale", {})
    fixed = scale.get("domain")
    return Heatmap(
        x=[*rows[0]["x"], rows[0]["x2"][-1]],
        y=[*(row["y"] for row in rows), rows[-1]["y2"]],
        z=[list(row["z"]) for row in rows],
        label=fill["legend"]["title"],
        log=scale.get("type") == "log",
        annotate="layer" in layer,
        outline=[[(corner[0], corner[1]) for corner in ring] for ring in kept.get("outline", [])],
        keys=list(kept.get("keys", [])),
        ramp=_ramp(scale),
        range=(fixed[0], fixed[1]) if fixed else None,
    )


def _read_traces(layer: Mapping[str, Any], kept: Mapping[str, Any]) -> Traces:
    rows = _rows(layer)
    traced = [row for row in rows if "trace" in row]
    groups = [
        name for step in layer["transform"] if "calculate" in step for name in _parsed(step["calculate"], _GROUPED)
    ]
    stroke = layer["encoding"].get("stroke")
    given = _given(kept)
    return Traces(
        x=list(rows[0]["x"]) if rows else [],
        y=[list(row["y"]) for row in traced],
        weight=[row["weight"] for row in traced] if traced and "weight" in traced[0] else [],
        ramp=_ramp(stroke["scale"]) if stroke else given.get("ramp", Ramp.BLUE_RED),
        width=layer["mark"]["strokeWidth"],
        opacity=layer["mark"]["strokeOpacity"],
        label=(stroke["legend"] or {}).get("title", "") if stroke else given.get("label", ""),
        group=[row["group"] for row in traced] if traced and "group" in traced[0] else [],
        groups=groups,
    )


def _read_points(layer: Mapping[str, Any], kept: Mapping[str, Any]) -> Points:
    row = _rows(layer)[0]
    fill = layer["encoding"].get("fill")
    if fill is None:
        return Points(x=list(row["x"]), y=list(row["y"]), label=row["series"], **_given(kept))
    return Points(
        x=list(row["x"]),
        y=list(row["y"]),
        label=row["series"],
        values=list(row["value"]),
        value_label=fill["legend"]["title"],
        log=fill["scale"].get("type") == "log",
        ramp=_ramp(fill["scale"]),
    )


def _read_shape(layer: Mapping[str, Any], kept: Mapping[str, Any]) -> Shape:
    row = _rows(layer)[0]
    return Shape(
        x=list(row["x"]),
        y=list(row["y"]),
        label=row["label"],
        series=row["series"],
        closed=_marked(layer, "line")["mark"]["interpolate"] == "linear-closed",
        **kept,
    )


def _read_right(layer: Mapping[str, Any]) -> RightAxis:
    y = layer["encoding"]["y"]
    return RightAxis(
        label=y["title"],
        series={row["series"]: list(row["y"]) for row in _rows(layer)},
        log=_log(y),
        range=_span(y),
        paired=layer["encoding"]["color"]["field"] == "partner",
    )


def _spread_rows(layer: Mapping[str, Any] | None) -> dict[str, tuple[list[float | None], list[float | None]]]:
    return {row["series"]: (list(row["low"]), list(row["high"])) for row in _rows(layer)}


def _plot(document: Mapping[str, Any], kept: Mapping[str, Any]) -> Plot:
    """A plot from its Vega-Lite document (``vega_lite``) and what its ``usermeta.flow`` keeps."""
    named = _named(document)
    series = named["series"]
    encoding = series["encoding"]
    x, y = encoding["x"], encoding["y"]
    rows = _rows(series)
    curves = [row for row in rows if "series" in row]
    right = named.get("y2")
    dashed = [row["series"] for row in [*curves, *_rows(right)] if row.get("dashed")]
    # the legend's title: over the curves' colours, or over their lines where all are one blue
    legend = encoding["color"].get("legend") or encoding.get("strokeDash", {}).get("legend") or {}
    spreads = _spread_rows(named.get("spreads")) | _spread_rows(named.get("y2_spreads"))
    if "spreads" in kept:
        spreads = {label: spreads[label] for label in kept["spreads"]["order"]}
    maps = named.get("maps")
    points = named.get("points")
    shapes = named.get("shapes")
    second = kept.get("x2")
    return Plot(
        name=document["name"],
        title=document.get("title", ""),
        x_label=x["title"],
        y_label=y["title"],
        x=list(rows[0]["x"]) if rows else [],
        series={row["series"]: list(row["y"]) for row in curves},
        x_log=_log(x),
        y_log=_log(y),
        y_range=_span(y),
        figure=kept.get("figure"),
        paths=[
            {key: value for key, value in row.items() if key not in ("path", "x")} for row in _rows(named.get("paths"))
        ],
        x_ticks=kept.get("x_ticks"),
        y_ticks=kept.get("y_ticks"),
        x_labels=_names(x),
        y_labels=_names(y),
        histogram=series["mark"].get("interpolate") == "step",
        legend_title=legend.get("title"),
        x_markers=[Marker(row["at"], row["label"]) for row in _rows(named.get("x_markers"))],
        y_markers=[Marker(row["at"], row["label"]) for row in _rows(named.get("y_markers"))],
        x_bands=[Band(row["low"], row["high"], row["label"]) for row in _rows(named.get("x_bands"))],
        heatmap=_read_map(named["heatmap"], kept.get("heatmap", {})) if "heatmap" in named else None,
        maps=[
            _read_map(layer, kept.get("maps", {}).get(str(index), {}))
            for index, layer in enumerate(maps["layer"] if maps is not None else ())
        ],
        scales=kept.get("scales", False),
        traces=_read_traces(named["traces"], kept.get("traces", {})) if "traces" in named else None,
        dashed=list(kept.get("series", {}).get("dashed", dashed)),
        spreads=spreads,
        points=[
            _read_points(layer, kept.get("points", {}).get(str(index), {}))
            for index, layer in enumerate(points["layer"] if points is not None else ())
        ],
        shapes=[
            _read_shape(layer, kept.get("shapes", {}).get(str(index), {}))
            for index, layer in enumerate(shapes["layer"] if shapes is not None else ())
        ],
        notes=[Note(row["x"], row["y"], row["text"]) for row in _rows(named.get("notes"))],
        x2=SecondAxis(second["label"], second["scale"], second.get("offset", 0.0)) if second else None,
        y2=_read_right(right) if right is not None else None,
        equal=kept.get("equal", False),
        board=kept.get("board", False),
        instances={row["series"]: row["instance"] for row in curves if "instance" in row},
        analyses={row["series"]: row["analysis"] for row in curves if "analysis" in row},
    )


def _flow(document: Mapping[str, Any]) -> Mapping[str, Any]:
    return document.get("usermeta", {}).get("flow", {})


def _figure(document: Mapping[str, Any]) -> Figure:
    """A figure from its Vega-Lite document (``vega_lite``): its panels, grid, shares, switch, and
    each row's height from its first panel's."""
    kept = _flow(document)
    columns = document.get("columns", 1)
    concat = document["concat"]
    own = kept.get("panels", {})
    rows = math.ceil(len(concat) / max(1, columns))
    heights = kept.get("heights") or (
        [concat[row * max(1, columns)]["height"] / PANEL for row in range(rows)]
        if concat and "height" in concat[0]
        else []
    )
    shared = document.get("resolve", {}).get("scale", {})
    return Figure(
        name=document["name"],
        title=document.get("title", ""),
        panels=[_plot(panel, own.get(str(index), {})) for index, panel in enumerate(concat)],
        columns=columns,
        share_x=shared.get("x") == "shared",
        share_y=shared.get("y") == "shared",
        switched=kept.get("switched", False),
        heights=list(heights),
    )


# ---------------------------------------------------------------- a timing diagram


def _wave(levels: str) -> str:
    """A row's bits as a WaveDrom wave: a level held from the symbol before written ``.``
    (``"0011"``: ``"0.1."``)."""
    return "".join("." if index and bit == levels[index - 1] else bit for index, bit in enumerate(levels))


def _bits(wave: str) -> str:
    """A WaveDrom wave of 0, 1 and ``.`` as its bits, each ``.`` the level before it (``_wave``)."""
    out: list[str] = []
    for symbol in wave:
        out.append(out[-1] if symbol == "." and out else symbol)
    return "".join(out)


def wavejson(spec: Timing) -> dict[str, Any]:
    """A timing diagram as a WaveJSON document: a signal to each row, its wave its period's bits
    (``_wave``), its title the head's text; what WaveDrom has no field for (the spec's name, the
    periods shown around it, the arrowheads, the counts' step, the rules') under ``usermeta.flow``,
    which WaveDrom ignores."""
    kept = {"name": spec.name, **_changed(spec, ("before", "after", "arrows", "tick", "rule"))}
    return {
        "signal": [{"name": row, "wave": _wave(levels)} for row, levels in spec.rows.items()],
        "head": {"text": spec.title},
        "usermeta": {"flow": kept},
    }


def _timing(document: Mapping[str, Any]) -> Timing:
    """A timing diagram from its WaveJSON (``wavejson``): a row to each named signal."""
    kept = _flow(document)
    return Timing(
        name=kept.get("name", ""),
        title=document.get("head", {}).get("text", ""),
        rows={signal["name"]: _bits(signal["wave"]) for signal in document["signal"] if "wave" in signal},
        before=kept.get("before", 0),
        after=kept.get("after", 0),
        arrows=dict(kept.get("arrows", {})),
        tick=kept.get("tick"),
        rule=kept.get("rule", 4),
    )


def read(document: Mapping[str, Any]) -> Plot | Figure | Timing:
    """A plot, a figure or a timing diagram from its document, whichever it is: WaveJSON's (its
    ``signal``), Vega-Lite's concatenation of panels (its ``concat``) or a layered plot."""
    if "signal" in document:
        return _timing(document)
    if "concat" in document:
        return _figure(document)
    return _plot(document, _flow(document))
