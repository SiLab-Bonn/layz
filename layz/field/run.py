"""E-field and potential for a flow's targets (layz.flow): of a `layz.pex.run` folder solved with
charges=True, every option given.

    from layz.field import run as field

    field.field(caps, voltages={"D4_P": 1.0}, plane="x=1500", window=None, res=320, ...)

Writes into the pex folder: for a plane, section_*.json/.svg/.pdf (the potential over |E|, a
figure written through layz.figures) and section_*.vtk; for the 3-D grid, field.vtk and panels.vtk.
"""

from layz.field.compute import field  # noqa: F401
