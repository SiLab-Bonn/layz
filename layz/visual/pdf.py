"""A drawing's PDF: its SVG printed, the same drawing, not a second one. A page's SVG is drawn for
both colour schemes (``light-dark()``, the palette's CSS variables) in the reader's serif; its PDF
is the SVG as a printed page shows it (``printable``: the light colours, every variable's value),
converted by rsvg-convert with the serif named as the documents' face, Latin Modern Roman, and
the monospace as Latin Modern Mono, from the font files beside this module (``flow/visual/fonts``,
GUST Font License), so a figure's text is the text around it in a LaTeX document.

    pdf.write(Path("noise.svg"))                 # noise.pdf beside it
    pdf.write(Path("noise.svg"), Path("out/noise.pdf"))
    pdf.write(Path("noise.svg"), Path("noise.png"), dpi=500)   # the same print as an image
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .style import FONTS, serif_faces

FACE = serif_faces()[0]  # Latin Modern Roman, from FONTS
MONO = "Latin Modern Mono"  # a signal's name, a listing: LaTeX's \ttfamily, from FONTS

_LIGHT_DARK = re.compile(r"light-dark\(\s*([^,()]+(?:\([^()]*\))?)\s*,\s*[^()]+(?:\([^()]*\))?\s*\)")
_PIN = re.compile(r'<g class="pin [^"]*">(?:(?!</g>).)*</g>', re.DOTALL)
_CANVAS = re.compile(r"(?<=[:,(])(\s*)Canvas\b")  # the page's colour, as a CSS value
_COLOUR = r"(#[0-9a-fA-F]{6}|#[0-9a-fA-F]{3}|black|white)"
_MIX = re.compile(rf"color-mix\(\s*in srgb\s*,\s*{_COLOUR}\s*([\d.]+)%\s*,\s*{_COLOUR}\s*(?:([\d.]+)%)?\s*\)")


def _rgb(colour: str) -> tuple[int, int, int]:
    named = {"black": "#000000", "white": "#ffffff"}
    digits = named.get(colour, colour).lstrip("#")
    digits = "".join(c * 2 for c in digits) if len(digits) == 3 else digits
    return int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16)


def _mixed(match: re.Match[str]) -> str:
    """A ``color-mix(in srgb, A p%, B [q%])`` of two known colours, as the one colour it makes."""
    first, second = _rgb(match.group(1)), _rgb(match.group(3))
    share = float(match.group(2))
    other = float(match.group(4)) if match.group(4) else 100.0 - share
    total = share + other or 1.0
    return "#" + "".join(f"{round((a * share + b * other) / total):02x}" for a, b in zip(first, second, strict=True))


_VAR_DEF = re.compile(r"(--[\w-]+)\s*:\s*([^;}]+)")
_VAR_USE = re.compile(r"var\(\s*(--[\w-]+)\s*(?:,\s*([^()]+))?\)")


def printable(svg: str) -> str:
    """An SVG as a printed page shows it, for a converter that knows no colour scheme and no CSS
    variables, nor ``color-mix()`` (rsvg draws one black): each ``light-dark()`` colour its light
    one, each ``var()`` its value, the page's colour (``Canvas``: a legend's backing, a board's
    copper mixed with it) white, each mix of two known colours the colour it makes, a layout's pin
    labels (shown on a page on request) left out."""
    svg = _CANVAS.sub(r"\1#ffffff", _LIGHT_DARK.sub(r"\1", svg))
    values = {name: value.strip() for name, value in _VAR_DEF.findall(svg)}
    for _ in range(4):  # a variable may name another
        svg = _VAR_USE.sub(lambda m: values.get(m.group(1), (m.group(2) or "").strip() or m.group(0)), svg)
    for _ in range(4):  # a mix may hold another
        svg = _MIX.sub(_mixed, svg)
    return _PIN.sub("", svg)


def _cache() -> Path | None:
    """The prints' cache home: ``build/.cache`` in this checkout (fontconfig's ``fontconfig/`` in it,
    made here), so each checkout warms its own on a local disk; None where it cannot be made (a
    read-only install: the user's own then)."""
    home = Path(__file__).resolve().parents[2] / "build" / ".cache"
    try:
        (home / "fontconfig").mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    return home


def _environment(folder: Path) -> dict[str, str]:
    """rsvg-convert's environment: ``_fontconfig``'s file in ``folder``, and its cache home in this
    checkout (``_cache``). The user's, ``~/.cache``, may be a slow network home whose every font
    cache each print reads again; a ``<cachedir>`` in the file would not do, as fontconfig still
    reads the valid caches it finds in the user's and writes none of its own."""
    env = {**os.environ, "FONTCONFIG_FILE": str(_fontconfig(folder))}
    home = _cache()
    if home is not None:
        env["XDG_CACHE_HOME"] = str(home)
    return env


def _fontconfig(folder: Path) -> Path:
    """A fontconfig file in ``folder``: the system's fonts and this module's, ``serif`` set in
    Latin Modern Roman and ``monospace`` in Latin Modern Mono (the system's faces for a glyph they
    lack)."""
    conf = folder / "fonts.conf"
    conf.write_text(
        '<?xml version="1.0"?>\n<!DOCTYPE fontconfig SYSTEM "fonts.dtd">\n<fontconfig>\n'
        '  <include ignore_missing="yes">/etc/fonts/fonts.conf</include>\n'
        f"  <dir>{FONTS}</dir>\n"
        + "".join(
            f'  <match target="pattern"><test qual="any" name="family"><string>{generic}</string></test>'
            f'<edit name="family" mode="prepend_first" binding="strong"><string>{face}</string></edit></match>\n'
            for generic, face in (("serif", FACE), ("monospace", MONO))
        )
        + "</fontconfig>\n"
    )
    return conf


def write(svg: Path, out: Path | None = None, *, dpi: float = 96.0) -> Path:
    """The SVG file ``svg`` printed as a PDF (``out``, else beside it), or as a PNG at ``dpi``
    where ``out`` ends in .png: its path. Needs rsvg-convert (librsvg: Debian's librsvg2-bin,
    RHEL's librsvg2-tools, Homebrew's librsvg)."""
    tool = shutil.which("rsvg-convert")
    if tool is None:
        raise RuntimeError("no rsvg-convert: install librsvg (librsvg2-bin, librsvg2-tools or librsvg)")
    svg = Path(svg)
    out = Path(out) if out is not None else svg.with_suffix(".pdf")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        light = Path(folder) / "print.svg"
        light.write_text(printable(svg.read_text()))
        env = _environment(Path(folder))
        # a PNG on white, as a printed page (a viewer would else show it on its own colour, black in a dark one)
        kind = ["-f", "png", "--zoom", f"{dpi / 96.0:g}", "-b", "white"] if out.suffix == ".png" else ["-f", "pdf"]
        done = subprocess.run(
            [tool, *kind, "-o", str(out), str(light)], check=False, env=env, capture_output=True, text=True
        )
    if done.returncode:
        raise RuntimeError(f"{svg}: rsvg-convert failed: {done.stderr.strip()[:300]}")
    return out
