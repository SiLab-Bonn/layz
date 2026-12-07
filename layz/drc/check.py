"""A GDS's top cell, for layz.drc.run.

Decks are gdscheck PDKs, in the repo's tech/<process>/ (pdk.yml, decks/, suites/), in gdscheck's
own format; layz.drc.run.drc runs gdscheck with every deck of one's pdk.yml.
"""

from __future__ import annotations

from pathlib import Path


def top_cell(gds: Path) -> str:
    from klayout import db

    layout = db.Layout()
    layout.read(str(gds))
    tops = layout.top_cells()
    if len(tops) != 1:
        raise SystemExit(f"{gds}: {len(tops)} top cells ({', '.join(c.name for c in tops)}); pick one with topcell=")
    return tops[0].name
