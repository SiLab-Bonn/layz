"""matplotlib in the page's convention, for what the notation does not draw (a 3-D surface, a
one-off figure): ``use`` sets it up as the notation draws, ``svg_of`` writes a figure as the
notation's SVG (the palette's properties, light or dark with the page; the page's serif) and
``write`` writes it and prints it (``flow.visual.pdf``, as any SVG is printed); ``density_map`` is a
map's colours as a matplotlib colormap. The notation's own figures are drawn by ``flow.visual.svg``
alone.

    mpl.use()
    fig = plt.figure(); ax = fig.add_subplot(projection="3d"); ax.plot_surface(X, Y, Z, cmap=mpl.density_map())
    mpl.write(fig, Path("build/stuck_3d"))                     # stuck_3d.svg, stuck_3d.pdf: one drawing
    page_svg = mpl.svg_of(fig, "stuck_3d")                     # inline on a page
"""

from __future__ import annotations

import io
import os
import re
import tempfile
from collections.abc import Sequence
from pathlib import Path

os.environ.setdefault("MPLBACKEND", "Agg")

import matplotlib as mpl
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.figure import Figure as Drawn

from . import palette, style
from .palette import Scheme

PAGE = "#fefefe"  # a backing drawn in this colour (a label's box) lies on the page's own colour (Canvas)
_FAMILY = re.compile(r"font-family:\s*([^;\"]+);?\s*")
_SIZE = re.compile(r'<svg([^>]*?) width="[^"]*" height="[^"]*"')


def density_map(ramp: palette.Ramp = palette.Ramp.DENSITY) -> LinearSegmentedColormap:
    """A map's colours, least to greatest, along ``ramp`` (``palette.density``)."""
    return LinearSegmentedColormap.from_list(f"adwaita_{ramp.name.lower()}", palette.density(ramp))


def use(fonts: Path = style.FONTS) -> None:
    """matplotlib set to draw as the notation does: the documents' Latin Modern (from ``fonts``),
    the style's light colours and SciencePlots look (``style.rc``), no faces of its own (the page's
    colour shows through), and its text kept as text (``svg_of`` hands it the page's serif)."""
    style.register_fonts(fonts)
    mpl.rcParams.update(style.rc(Scheme.LIGHT))
    mpl.rcParams.update(
        {"figure.facecolor": "none", "axes.facecolor": "none", "savefig.facecolor": "none", "svg.fonttype": "none"}
    )


def _properties() -> list[tuple[str, str]]:
    """Each light colour a figure is drawn in and the page's property it stands for: the neutral
    ones, the curves', the page's own; the first property for a colour two share."""
    light = Scheme.LIGHT
    pairs = [
        (palette.ink(light), "var(--ink)"),
        (palette.quiet(light), "var(--quiet)"),
        (palette.guide(light), "var(--guide)"),
    ]
    pairs += [(palette.series(index, light), f"var(--s{index + 1})") for index in range(len(palette.series_hues()))]
    pairs.append((PAGE, "Canvas"))
    first: dict[str, str] = {}
    for colour, prop in pairs:
        first.setdefault(colour.lower(), prop)
    return list(first.items())


def _face(match: re.Match[str]) -> str:
    """A text's font as the page sets it: no face named (the page's serif, LaTeX's in print), a
    listing's monospace, matplotlib's math italic kept italic."""
    family = match.group(1).lower()
    if "mono" in family:
        return "font-family: monospace; "
    return "font-style: italic; " if "cmmi" in family or "italic" in family else ""


def svg_of(fig: Drawn, name: str, *, standalone: bool = False) -> str:
    """``fig`` as an SVG in the notation's convention (``flow.visual.svg``): its light colours the
    palette's properties (light or dark with the page), a backing in ``PAGE`` the page's colour,
    its text in the page's serif, its ids kept apart from the page's other figures by ``name``; for
    a page, as wide as its box; ``standalone``: a file of its own, its size kept and the palette's
    rules inside (``write`` prints it)."""
    buffer = io.StringIO()
    with mpl.rc_context({"svg.hashsalt": name, "svg.fonttype": "none"}):
        fig.savefig(buffer, format="svg", transparent=True)
    text = buffer.getvalue()
    text = re.sub(r"\s*<metadata>.*?</metadata>", "", text[text.index("<svg") :], count=1, flags=re.DOTALL)
    for colour, prop in _properties():
        text = re.sub(re.escape(colour), prop, text, flags=re.IGNORECASE)
    text = _FAMILY.sub(_face, text)
    if standalone:
        head = text.index(">") + 1
        return f"{text[:head]}<style>{palette.css()}</style>{text[head:]}"
    return _SIZE.sub(r'<svg\1 style="width: 100%; height: auto"', text, count=1)


def write(fig: Drawn, stem: Path, formats: Sequence[str] = ("svg", "pdf"), *, dpi: float = 96.0) -> tuple[Path, ...]:
    """``fig`` written beside ``stem`` (suffixless) in each of ``formats`` (svg, pdf, png at
    ``dpi``) and closed: its SVG (``svg_of``, a file of its own) and that SVG printed
    (``flow.visual.pdf``), the same drawing in the documents' Latin Modern."""
    from . import pdf

    stem = Path(stem)
    if stem.suffix:
        raise ValueError("a figure is written to a suffixless stem")
    stem.parent.mkdir(parents=True, exist_ok=True)
    drawing = svg_of(fig, stem.name, standalone=True)
    plt.close(fig)
    with tempfile.TemporaryDirectory() as folder:
        page = stem.with_suffix(".svg") if "svg" in formats else Path(folder) / "page.svg"
        page.write_text(drawing)
        return tuple(
            page if kind == "svg" else pdf.write(page, stem.with_suffix(f".{kind}"), dpi=dpi) for kind in formats
        )
