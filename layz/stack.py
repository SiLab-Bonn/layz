"""Process stacks: the layers of a process (an FR4 PCB, the RDL, a flex), written in the flow.py that
uses it, as a dict, and read by every layz tool. There are no stack files: a flow's user defines
its stack where the flow names its other inputs (its setup), and passes it on.

A stack lists the physical layers top to bottom, each with its thickness; heights (z) are
derived from the order, never typed. Metal layers (aluminium, copper, gold: their ``material``)
name the GDS layer they're drawn on, via layers the two metal layers they join; between them the
insulators (``dielectric``: polyimide, FR4, BCB, ... by their ``material``). From this one
description layz writes the KiCad board stackup (layz.gds2pcb), the HyperLynx .hyp
(layz.gds2hyp) and the FasterCap model (layz.pex), so they all carry the same stack.

    stack = {
        "name": "Uni Bonn RDL",        # free text
        "outline": "70/0",              # GDS layer of the board/die outline (optional)
        "halo_um": 200,                 # pex: dielectric slabs extend this far past the metal
        "layer": [                      # top to bottom
            {"name": "TopPad", "type": "metal", "material": "Gold", "thickness_um": 0.5, "gds": "8/0",
             "pads": True,              # layz.gds2pcb: shapes in sub-cells become footprint pads
             "zones": False},           # layz.gds2pcb: top-level shapes become zones (default True)
            {"name": "P3", "type": "dielectric", "material": "Polyimide", "thickness_um": 5.0,
             "er": 3.3,                 # relative permittivity (mask, dielectric)
             "loss_tangent": 0.02},     # optional (Df), written to KiCad
            {"name": "M3", "type": "metal", "material": "Copper", "thickness_um": 6.0, "gds": "6/0",
             "labels": ["6/1"],         # layz.lvs: text layers naming its nets; default: the
                                        # drawing layer's datatype 1 (6/0 -> 6/1), [] for none
             "pin_numbers": ["6/2"],    # its pads' pin numbers: "121" (with a part name), or "V1.121"
             "part_names": ["6/3"]},    # part names ("V1"): each claims the box drawn around it on
                                        # this layer, else the smallest placed cell holding it; a
                                        # pin number takes the name of the smallest one holding it
            ...
        ],
        "via": [{"gds": "4/0", "top": "M3", "bottom": "M2"}, ...],
    }

A layer's ``type`` is its role: ``metal`` ("copper", the older word, reads as metal),
``dielectric`` or ``mask``; its ``material`` what it is (a metal's resistivity,
RESISTIVITY_OHM_M; the material budget's X0). Units are µm throughout. Masks may only be the first
and last layers. Where the stack goes to KiCad (layz.gds2pcb, layz.gds2hyp), the metal layers
become KiCad's in order, top to bottom: F.Cu, In1.Cu, ..., B.Cu (`Process.kicad_names`); a .hyp
from a GDS names them as the stack does again.

This module also reads the stackup out of a .kicad_pcb (the reverse direction), which is how
layz.pex and layz.gds2hyp get the stack of a KiCad board.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

K_DEFAULT = {"mask": 3.3, "dielectric": 4.5}  # KiCad's own defaults when no εr is given

# radiation lengths X0 (mm) for the material budget, by a word in a layer's material (PDG's
# tables; FR4, solder mask and adhesive are typical values): a layer's own x0_mm comes first
X0_MM = {"alumin": 88.97, "copper": 14.36, "gold": 3.344, "nickel": 14.24, "silicon": 93.7, "polyimide": 285.6, "kapton": 285.6, "coverlay": 285.6,
         "fr4": 175.0, "fr-4": 175.0, "prepreg": 175.0, "core": 175.0, "mask": 300.0, "adhesive": 344.1, "acryl": 344.1}


def x0_mm(material: str | None, kind: str) -> float | None:
    """A material's radiation length (mm), from a word in its name; a metal layer without one is
    copper. None: not known."""
    m = (material or "").lower()
    for word, x0 in X0_MM.items():
        if word in m:
            return x0
    return X0_MM["copper"] if kind == "metal" and not m else None


# metals' bulk resistivity (ohm m) at 20 C, by a word in a layer's material; a metal layer without a
# known one is copper (KiCad's constant)
RESISTIVITY_OHM_M = {"copper": 1.724e-8, "alumin": 2.65e-8, "gold": 2.44e-8, "silver": 1.59e-8, "nickel": 6.99e-8, "tungsten": 5.6e-8, "titanium": 4.2e-7}


def resistivity(material: str | None) -> float:
    """A metal's bulk resistivity (ohm m) from a word in its material's name; copper's otherwise."""
    m = (material or "").lower()
    return next((rho for word, rho in RESISTIVITY_OHM_M.items() if word in m), RESISTIVITY_OHM_M["copper"])


TYPES = ("metal", "dielectric", "mask")


@dataclass
class Layer:
    name: str
    type: str  # metal | dielectric | mask
    thickness_um: float
    er: float | None = None
    material: str | None = None
    loss_tangent: float | None = None
    gds: str | None = None  # copper only: "L/D"
    pads: bool = False  # copper only: sub-cell shapes become footprint pads
    zones: bool = True  # copper only: top-level shapes become zones
    labels: list[str] = field(default_factory=list)  # copper only: text layers naming its nets
    pin_numbers: list[str] = field(default_factory=list)  # metal only: text layers of its pads' pin numbers ("121", or "V1.121")
    part_names: list[str] = field(default_factory=list)  # metal only: layers of part names ("V1"), each a text and optionally a box around the part
    x0_mm: float | None = None  # radiation length, where its material's (X0_MM) isn't right
    z_um: float = 0.0  # bottom face, filled in by Process (z = 0 at the bottom)

    @property
    def k(self) -> float:
        return self.er or K_DEFAULT["mask" if self.type == "mask" else "dielectric"]


@dataclass
class ViaLayer:
    gds: str
    top: str
    bottom: str


@dataclass
class Process:
    name: str
    layers: list[Layer]
    vias: list[ViaLayer] = field(default_factory=list)
    outline: str | None = None
    halo_um: float = 200.0

    def __post_init__(self):
        z = 0.0
        for layer in reversed(self.layers):
            layer.z_um = z
            z += layer.thickness_um

    @property
    def copper(self) -> list[Layer]:
        return [l for l in self.layers if l.type == "metal"]

    def by_name(self, name: str) -> Layer:
        for l in self.layers:
            if l.name == name:
                return l
        raise KeyError(name)

    @property
    def thickness_um(self) -> float:
        return sum(l.thickness_um for l in self.layers)

    # ----------------------------------------------------------------- KiCad

    def kicad_names(self) -> dict[str, str]:
        """Each copper layer's KiCad layer, by its place top to bottom: F.Cu, In1.Cu, ..., B.Cu."""
        n = len(self.copper)
        names = {l.name: "F.Cu" if i == 0 else "B.Cu" if i == n - 1 else f"In{i}.Cu" for i, l in enumerate(self.copper)}
        for name, kicad in names.items():  # a stack in KiCad's names must have them in KiCad's order
            if re.fullmatch(r"F\.Cu|B\.Cu|In\d+\.Cu", name) and name != kicad:
                raise ValueError(f"copper layer {name} is KiCad's name for another place in the stack (here it is {kicad})")
        return names

    def kicad_stackup(self) -> str:
        """The (stackup ...) block of a .kicad_pcb (KiCad lengths in mm)."""
        kicad = self.kicad_names()
        out = ["\t\t(stackup"]
        n_diel = 0
        for i, l in enumerate(self.layers):
            mm = f"{l.thickness_um / 1000:.6g}"
            mat = f' (material "{l.material}")' if l.material else ""
            if l.type == "mask":
                side = "F" if i == 0 else "B"
                kind = "Top Solder Mask" if side == "F" else "Bottom Solder Mask"
                out.append(f'\t\t\t(layer "{side}.Mask" (type "{kind}") (thickness {mm}){mat} (epsilon_r {l.k:g}))')
            elif l.type == "metal":
                out.append(f'\t\t\t(layer "{kicad[l.name]}" (type "copper") (thickness {mm}))')  # KiCad's word
            else:
                n_diel += 1
                out.append(f'\t\t\t(layer "dielectric {n_diel}" (type "core") (thickness {mm}){mat} (epsilon_r {l.k:g}) (loss_tangent {l.loss_tangent or 0:g}))')
        out += ['\t\t\t(copper_finish "None")', "\t\t\t(dielectric_constraints no)", "\t\t)"]
        return "\n".join(out) + "\n"

    def gds_layer_maps(self):
        """layz.gds2pcb's maps, in KiCad layers: zones {gds: copper}, vias {gds: (a, b)}, pads {gds: copper}."""
        key = lambda s: tuple(int(x) for x in s.split("/"))
        kicad = self.kicad_names()
        zones = {key(l.gds): kicad[l.name] for l in self.copper if l.gds and l.zones}
        pads = {key(l.gds): kicad[l.name] for l in self.copper if l.gds and l.pads}
        vias = {key(v.gds): (kicad[v.top], kicad[v.bottom]) for v in self.vias}
        return zones, vias, pads


def _check(p: Process, path: str) -> Process:
    names = [l.name for l in p.layers]
    if len(set(names)) != len(names):
        raise ValueError(f"{path}: layer names must be unique")
    for i, l in enumerate(p.layers):
        if l.type not in TYPES:
            raise ValueError(f"{path}: layer {l.name}: type must be one of {TYPES}")
        if l.thickness_um <= 0:
            raise ValueError(f"{path}: layer {l.name}: thickness_um must be > 0")
        if l.type == "mask" and 0 < i < len(p.layers) - 1:
            raise ValueError(f"{path}: mask layer {l.name} must be the first or last layer")
        if l.gds and not re.fullmatch(r"\d+/\d+", l.gds):
            raise ValueError(f'{path}: layer {l.name}: gds must look like "8/0"')
        for lab in l.labels:
            if not re.fullmatch(r"\d+/\d+", lab):
                raise ValueError(f'{path}: layer {l.name}: labels entries must look like "8/25"')
    copper = {l.name for l in p.copper}
    for v in p.vias:
        if v.top not in copper or v.bottom not in copper:
            raise ValueError(f"{path}: via {v.gds}: top/bottom must be copper layers")
        if names.index(v.top) > names.index(v.bottom):
            raise ValueError(f"{path}: via {v.gds}: top ({v.top}) must be above bottom ({v.bottom})")
    return p


def _pin_layer(gds: str | None) -> list[str]:
    """The default label layer of a copper drawing layer: its datatype 1 (6/0 -> 6/1)."""
    return [f"{gds.split('/')[0]}/1"] if gds else []


def load(stack: dict | Process) -> Process:
    """A stack from the dict a flow.py defines ({"name", "outline", "halo_um", "layer": [...],
    "via": [...]}: the module's docstring), checked; a Process as it is."""
    if isinstance(stack, Process):
        return stack
    if not isinstance(stack, dict):
        raise TypeError(f"a stack is the dict a flow defines (its setup's), not {stack!r}: layz has no stack files")
    d, path = stack, "<flow>"
    if "layer" not in d:
        raise ValueError(f"{path}: no \"layer\" list (a layz stack lists its layers top to bottom)")
    layers = [Layer(name=x["name"], type="metal" if x["type"] == "copper" else x["type"], thickness_um=float(x["thickness_um"]), er=x.get("er"), material=x.get("material"), loss_tangent=x.get("loss_tangent"), gds=x.get("gds"), pads=bool(x.get("pads", False)), zones=bool(x.get("zones", True)), labels=[str(v) for v in x["labels"]] if "labels" in x else _pin_layer(x.get("gds")), pin_numbers=[str(v) for v in x.get("pin_numbers", [])], part_names=[str(v) for v in x.get("part_names", [])], x0_mm=x.get("x0_mm")) for x in d["layer"]]
    vias = [ViaLayer(gds=v["gds"], top=v["top"], bottom=v["bottom"]) for v in d.get("via", [])]
    return _check(Process(name=d.get("name", "stack"), layers=layers, vias=vias, outline=d.get("outline"), halo_um=float(d.get("halo_um", 200.0))), str(path))


# ------------------------------------------------------------------- from a .kicad_pcb


def _sexp(text: str) -> list:
    tokens = re.findall(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()]+', text)
    stack: list[list] = [[]]
    for t in tokens:
        if t == "(":
            stack.append([])
        elif t == ")":
            done = stack.pop()
            stack[-1].append(done)
        else:
            stack[-1].append(t.strip('"'))
    return stack[0]


def with_thicknesses(pcb: str | Path, thicknesses_um: dict[str, float], out: str | Path) -> Path:
    """A copy of a .kicad_pcb in the folder ``out`` with layers of its stackup set to other
    thicknesses (``{"dielectric 2": 1042.0}``: as measured, where the board's file has nominal
    ones); the rest as it is. Its path."""
    pcb, out = Path(pcb), Path(out)
    text = pcb.read_text()
    for layer, um in thicknesses_um.items():
        pattern = re.compile(r'(\(layer "' + re.escape(layer) + r'"[^()]*(?:\([^()]*\)[^()]*)*?\(thickness )([\d.]+)')
        text, n = pattern.subn(lambda m: f"{m.group(1)}{um / 1000:g}", text, count=1)
        if n != 1:
            raise SystemExit(f"{pcb.name}: its stackup has no layer {layer!r} to set to {um} um")
    out.mkdir(parents=True, exist_ok=True)
    (out / pcb.name).write_text(text)
    return out / pcb.name


def from_kicad_pcb(pcb_path: str | Path) -> Process | None:
    """The board's (stackup ...) as a Process, or None if the board has no stackup."""
    text = Path(pcb_path).read_text()
    start = text.find("(stackup")
    if start < 0:
        return None
    depth = 0
    for end in range(start, len(text)):
        depth += {"(": 1, ")": -1}.get(text[end], 0)
        if depth == 0:
            break
    layers = []
    for node in _sexp(text[start : end + 1])[0][1:]:
        if not isinstance(node, list) or node[0] != "layer":
            continue
        d = {"name": node[1]}
        for kv in node[2:]:
            if isinstance(kv, list) and len(kv) >= 2:
                d.setdefault(kv[0], kv[1])  # first sublayer of a multi-sublayer dielectric
        t = d.get("type", "")
        kind = "metal" if t == "copper" else "mask" if "Mask" in t else "dielectric" if t in ("core", "prepreg") or d["name"].startswith("dielectric") else None
        mm = float(d.get("thickness", 0) or 0)
        if kind is None or mm <= 0:
            continue  # silkscreen, paste, ...
        layers.append(Layer(name=d["name"], type=kind, thickness_um=mm * 1000, er=float(d["epsilon_r"]) if "epsilon_r" in d else None, material=d.get("material"), loss_tangent=float(d["loss_tangent"]) if "loss_tangent" in d else None))
    return Process(name=Path(pcb_path).stem, layers=layers)


def kicad_default(cu_names: list[str], board_mm: float) -> Process:
    """KiCad's default stack: 35 µm copper, FR4 4.5, 10 µm mask 3.3, total = board thickness."""
    n = len(cu_names)
    diel = (board_mm * 1000 - n * 35 - 20) / max(n - 1, 1)
    layers = [Layer("F.Mask", "mask", 10)]
    for i, name in enumerate(cu_names):
        layers.append(Layer(name, "metal", 35))
        if i < n - 1:
            layers.append(Layer(f"dielectric {i + 1}", "dielectric", diel, material="FR4"))
    layers.append(Layer("B.Mask", "mask", 10))
    return Process(name="KiCad default", layers=layers)
