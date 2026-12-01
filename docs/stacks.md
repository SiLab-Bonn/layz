# Stacks

A GDS carries only 2-D shapes; heights, thicknesses and permittivities come from the **stack**:
the process's layers top to bottom, z positions derived from the order. There are no stack files:
a flow's user writes the stack in the flow.py, as a dict its `setup` returns with its other inputs
(`"stack": {...}`), and every step passes it on (`layz.flow.inputs()["stack"]`) to
`layz.lvs`, `layz.gds2hyp`, `layz.pex` and `layz.gds2pcb`.

```python
"stack": {
    "name": "Uni Bonn RDL, M2 + M3 (obelix1)",
    "outline": "70/0",              # GDS layer of the board/die outline
    "halo_um": 200,                 # layz.pex: dielectric slabs this far past the metal
    "layer": [                      # top to bottom
        {"name": "TopPad", "type": "metal", "material": "Gold", "thickness_um": 0.5, "gds": "8/0",
         "pads": True,              # layz.gds2pcb: GDS sub-cells with these shapes become footprint pads
         "zones": False},           # layz.gds2pcb: top-level shapes become zones (default True)
        {"name": "P3", "type": "dielectric", "material": "Polyimide", "thickness_um": 5.0, "er": 3.3},
        {"name": "M3", "type": "metal", "material": "Copper", "thickness_um": 6.0, "gds": "6/0"},
        # ... more layers ...
    ],
    "via": [
        {"gds": "7/0", "top": "TopPad", "bottom": "M3"},   # the P3 opening
    ],
}
```

A layer's `type` is its role: `metal`, `dielectric` or `mask`; its `material` what it is
(aluminium, copper, gold; polyimide, FR4, BCB, ...): a metal's material sets its resistivity in
the HyperLynx board. A metal's label layers (`"labels"`, for layz.lvs) default to datatype 1 of
its drawing layer (6/0: 6/1). Units are µm. Metal layers go to KiCad by their order, top to
bottom: F.Cu, In1.Cu, ..., B.Cu; a `.hyp` made from a GDS names them as the stack does (M3, M2,
...).

`layz.gds2pcb.convert.convert` writes the stack into the board as its KiCad physical stackup,
so the `.kicad_pcb`, the `.hyp` and the FasterCap model all carry it; a board made in KiCad uses
its own stackup (Board Setup > Physical Stackup), and its flow needs none. Every key is
documented in [layz/stack.py](../layz/stack.py).
