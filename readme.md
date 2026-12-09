<p align="center"><img src="docs/logo.svg" alt="layz" width="360"></p>

Layout tools for SiLab's FR4 PCBs, in-house RDL chips (maskless lithography) and the flex PCBs
that connect them, as one command line tool. Install: [docs/install.md](docs/install.md).

```
layz --run FLOW [--from STEP] [--to STEP]   run a design's flow (FLOW: the path to its flow.py)
                                            into results/ here: its steps in order; --from a later
                                            step resumes the last run there, --to stops after STEP
layz --report FLOW                          open the report the last run wrote (its path, without a display)
layz --view FLOW [--step STEP]              a step's output in its tool (KLayout, KiCad, ParaView);
                                            without --step, the furthest step the last run completed
layz --doctor                               the external tools, whether this terminal has a display
                                            (none over a plain ssh login), then the tests
```

Everything else is layz's Python API, which a design's `flow.py` calls, one module per tool:

```
layz.drc         design rules: a GDS with gdscheck and every deck of a pdk.yml, a board with KiCad's DRC
layz.lvs         connectivity vs the KiCad schematic (net and pin labels; KiCad's parity for boards)
layz.gds2hyp     GDS, .kicad_pcb or .hyp -> HyperLynx .hyp (signal pours as traces)
layz.pex         3-D capacitance matrix with FasterCap/FastCap2 (GDS + stack, or .kicad_pcb)
layz.field       electric field and potential of a pex run solved with charges
layz.hyperlynx   HyperLynx's results, as its GUI saves them: DC drop, eyes, steps, S-parameters

utilities:
layz.gds2pcb     GDS -> KiCad .kicad_pcb (zones, footprints, vias, outline, stackup; nets from the GDS's labels)
layz.svg         GDS -> SVG preview
```

## Pipeline

Each box is a step of a flow (a target calling that module), which names the files it reads.

```mermaid
flowchart LR
    gds@{ shape: card, label: "GDS layout" }
    sch@{ shape: card, label: "KiCad schematic" }
    stack@{ shape: card, label: "stack (in flow.py)" }
    board@{ shape: card, label: "KiCad .kicad_pcb" }
    exthyp@{ shape: card, label: "exported .hyp" }

    drc(["drc: layz.drc"])
    lvs(["lvs: layz.lvs"])
    pcb(["layz.gds2pcb (utility)"])
    hyp(["board: layz.gds2hyp"])
    gui[["HyperLynx's GUI"]]
    hl(["power_integrity, sparams, signal_integrity: layz.hyperlynx"])
    pex(["layz.pex"])
    field(["layz.field"])
    svg(["layz.svg (utility)"])

    drcdb@{ shape: card, label: "DRC markers .lyrdb, violations .csv" }
    lvsdb@{ shape: card, label: "LVS report .lyrdb, findings .csv" }
    kpcb@{ shape: card, label: "KiCad board" }
    hypf@{ shape: card, label: "HyperLynx .hyp, signal routes as traces" }
    caps@{ shape: card, label: "capacitance matrix .csv" }
    fld@{ shape: card, label: "E-field, potential: figures, .vtk" }
    svgf@{ shape: card, label: "SVG preview" }

    gds & board --> drc --> drcdb
    gds & board & sch --> lvs --> lvsdb
    gds --> pcb --> kpcb
    gds & board & exthyp --> hyp --> hypf
    hypf --> gui --> guif@{ shape: card, label: ".bud, DC batch, .s4p, oscilloscope CSV" }
    guif --> hl --> hlres@{ shape: card, label: "DC drop maps, eyes, steps, S-parameters, TDR" }
    gds & board --> pex --> caps
    caps --> field --> fld
    drcdb & lvsdb --> klayout[["KLayout"]]
    fld --> paraview[["ParaView (pvpython)"]]
    gds --> svg --> svgf
    stack -.-> lvs & pcb & hyp & pex

    classDef cmd fill:#5E81AC,stroke:#4C566A,color:#fff
    class drc,lvs,pcb,hyp,hl,pex,field,svg cmd
```

## Repository

```text
layz/
├── layz/                 the layz package, one folder per tool:
│   ├── drc/  lvs/        design rules, connectivity
│   ├── gds2pcb/          GDS -> KiCad board (a utility)
│   ├── gds2hyp/          GDS, board or .hyp -> HyperLynx .hyp (traces.py: pours -> traces)
│   ├── hyperlynx/        HyperLynx's results (files.py: readers of what its GUI saves)
│   ├── pex/  field/      capacitance, fields (field/paraview/: scripts for pvpython)
│   ├── svg/              GDS -> SVG (a utility)
│   ├── report/           a run's report (run.py, drawing.py, board.py, layout.py)
│   └── cli.py, flow.py, doctor.py, stack.py, figures.py, solvers.py
├── tech/                 DRC decks (bonnrdl/: the Uni Bonn RDL's pdk.yml)
├── designs/              real designs and their flows (ivtx_rdl: the obelix1 ladder)
├── test/                 layz's tests and their small test designs (run by layz --doctor)
├── docs/                 install, the stack's format, images
├── install.sh            install layz and its tools, per user, no sudo
└── install/              system.sh (the system packages, once per machine, by an admin) and
                          the steps install.sh runs: layz, fastercap, gdscheck, paraview, kicad
```

A DRC deck is given as its pdk.yml (`tech/bonnrdl/pdk.yml`); a stack is written in the flow.py
itself, a dict (no stack files); the format is in [docs/stacks.md](docs/stacks.md).

## Flows

A design's whole flow, from DRC and LVS to SI and power, is the **targets** of its `flow.py`:
each step a function decorated `@target`, without arguments. Each names every file it reads and
writes, one to a variable, relative to the folder layz runs in: the design's **work folder**,
which holds its files (`files/top.gds`) and gets its results (`results/<step>`). A file layz
ships (a DRC deck) comes from `layz.REPO`, a file elsewhere by its absolute path. So a flow runs on
any machine where its work folder is, and a copy of it reads the same files; layz refuses
`__file__` (a path from where the flow file lies). A value two steps share (the stack) is a
module-level constant. `layz --run` runs the steps in the file's order, into `results/` here, and
stops at the first that fails; a step whose HyperLynx files are not there yet is skipped:

```sh
cd /users/aulm/ivtx/RDL/V2_tests                           # results/ goes here
layz --run /users/aulm/layz/designs/ivtx_rdl/flow.py       # every target, in order
layz --run /users/aulm/layz/designs/ivtx_rdl/flow.py --from power_integrity   # the HyperLynx steps again
```

From [designs/ivtx_rdl/flow.py](designs/ivtx_rdl/flow.py):

```python
from pathlib import Path
from layz import REPO
from layz.drc import analysis as drc_analysis
from layz.drc import run as drc_run
from layz.flow import target
from layz.hyperlynx import analysis, plots
from layz.hyperlynx.files import need, newest


@target
def drc():
    """The layout against every rule of the Uni Bonn RDL."""
    layout = Path("files/obelix1_ivtx_ladder_v2.gds")
    drc_deck = REPO / "tech" / "bonnrdl" / "pdk.yml"
    out = Path("results/drc")
    drc_run.drc(layout, drc_deck, out, topcell=None, tile=20000.0)
    drc_analysis.violations(out, max_violations=0, out=out / "violations.csv")


@target
def power_integrity():
    """DC drop of the supplies and their returns: the newest HyperLynx DC drop batch."""
    bud = need(Path("results/board/obelix1_ivtx_ladder_v2.bud"), "the board's HyperLynx setup")
    batch = newest(Path("results/board/BATCH_DCDROP_*"))
    out = Path("results/power_integrity")
    analysis.dc_setup(bud, out=out / "dc_setup.csv")
    analysis.dc_table(batch, out=out / "dc_table.csv")
    plots.dc(batch, out)
```

[designs/ivtx_flex/flow.py](designs/ivtx_flex/flow.py) is the same for a KiCad board. A tool
records what it read in its folder's `job.json`; the run keeps the layout, schematic, stack and
board from there (run.json) for the report.

## The log and the report

While a flow runs, every line of every tool it calls comes to the terminal, one line each with
its time, level and the tool that said it (`layz.log`):

```
13:41:04 INFO  [flow]       drc: The route against the Uni Bonn RDL rules (geometry suite).
13:41:04 INFO  [gdscheck]   [RDL.M1.width] Checking min_width >= 10.00 µm on layer M1 (1/0)
13:41:04 ERROR [gdscheck]   Status: FAIL (2 violation(s))
13:41:50 WARN  [fastercap]  dummy dielectric-dielectric interface found in the input file, skipping
```

INFO in green, WARN in yellow, ERROR in red (NO_COLOR turns the colours off); the level is the
tool's own where it tags its lines, else read from the words. The run is recorded in
`results/`: `run.json` (each target's status, time, error, and the inputs its tools read) and
`run.log` (the log).

At its end every `layz --run` writes the run's report next to them, in the format FRIDA's flows
write theirs (`layz.visual.page`), its path the run's last line:

* `report.html`: one page that needs nothing else (no script, nothing fetched, the browser's own
  fonts, its light or dark scheme). Open it in a browser as it is, from a machine that mounts juno
  over SFTP too (Nautilus: `sftp://juno.physik.uni-bonn.de/...`, then the file in Firefox).
* `report.md`: the same as Markdown, its figures as SVG files in `report/`.
* `report/`: every figure on its own, as SVG and PDF (for slides and papers), every table as
  LaTeX in `report/tables/`; each step's folder holds its own figures too (`.svg`, `.pdf`, and
  the spec `.vl.json`).

The report starts with a summary of the flow's steps (status, result, time), then the run's
inputs (the layout, its stack, the schematic). Then each step in one column, about 1536 px wide
(four fifths of a 1080p display): first its tables, then what it made:

* tables: the CSVs the step wrote (DRC rules, LVS findings, DC drop, eyes, ...); for the board
  step the board's facts. A row
  that failed its check is red (the page shows no `pass` column; the CSV keeps it). A table
  wider than the column comes in parts; a long listing (every pin) stays in its CSV file.
* figures: the step's plots, those of one kind together (the eyes of every pair, then the TDRs).
* the layout from above and as solids, behind a switch: a GDS on its stack in the inputs, the
  board HyperLynx simulates in the board step. Copper counts from the bottom, Metal 1 to n (the stack
  table says which is which); a box per layer hides it.
* DRC and LVS findings marked on the faded layout. A row of the check's table rings its marks
  while the pointer is on it, after a click, or reached with the Tab key: a DRC rule all of its
  violations, an LVS finding its own places; a mark tints its rows.
* KiCad's drawing of a KiCad board, in the same colours as the layout.
* KiCad's drawing of the schematic, in the inputs.

The page prints from the browser as A4 sheets on their side, in the same column.


## The API

Every tool has the same API, one package each: `run` runs it into a folder with every option
given (keyword-only, no defaults: each target says every setting it uses, so it reads on its
own), `analysis` checks the results against limits (a table, printed and written as CSV),
`plots` plots them as figures (`layz.figures`, below):

| | run | analysis | plots |
| --- | --- | --- | --- |
| design rules | `layz.drc.run.drc` (GDS), `board` (KiCad) | `layz.drc.analysis.violations` | KLayout markers (`drc.lyrdb`) |
| connectivity | `layz.lvs.run.lvs` (GDS), `board` (KiCad) | `layz.lvs.analysis.findings`, `parity` | KLayout markers (`lvs.lyrdb`) |
| HyperLynx board | `layz.gds2hyp.convert.hyp` | | |
| capacitance | `layz.pex.run.capacitance` | `layz.pex.analysis.coupling`, `totals` | `layz.pex.plots.matrix` |
| E-field | `layz.field.run.field` | | cross-sections (figures), VTK |
| DC, SI, S-parameters | HyperLynx's GUI (`layz.hyperlynx.files` reads it) | `layz.hyperlynx.analysis.*` | `layz.hyperlynx.plots.*` |

Each function's docstring documents its options. The markers open in KLayout over the GDS:
`klayout design.gds -m results/.../drc.lyrdb`.

### Figures: layz.figures

Every plot is one description, a spec in FRIDA's figure notation (`layz.visual`: a `Plot`,
or a `Figure` of panels), written three times by `layz.figures.write`:

```
eye__D1.vl.json  the spec as a Vega-Lite document: the run's report reads it back, the Vega
                 editor or an editor's preview opens it (layz.visual.vega)
eye__D1.svg      for a page (layz.visual.svg)
eye__D1.pdf      the same drawing, the SVG printed in its light colours (layz.visual.pdf)
```

The drawing has one look (a box frame, ticks inward, no grid, GNOME's Adwaita colours). A
spec's values are in base SI units, the unit ending the label (`"Time (s)"`): the drawing picks
the prefix (ns, mV). A new plot builds its spec and writes it the same way:

```python
from layz.visual import Plot
from layz import figures

spec = Plot(name="drop", title="Drop along the rail", x_label="Distance (m)", y_label="Drop (V)", x=distance, series={"/3V_1": drop})
figures.write(spec, RESULTS / "dc" / "drop")      # drop.vl.json, drop.svg, drop.pdf
```

`layz/visual` are copies of FRIDA's drawing code (its `flow/visual`),
kept equal to it by `install/drawing.sh`; `layz/visual/SOURCE` names the commit copied.

### Design rules: layz.drc

```python
drc_run.drc(LAYOUT, DRC_DECK, out, topcell=None, tile=20000.0)   # DRC_DECK: a pdk.yml, REPO / "tech/bonnrdl/pdk.yml"
drc_run.board(PCB, out, refill_zones=True, all_track_errors=False)
drc_analysis.violations(out, max_violations=0, out=out / "violations.csv")
```

A GDS goes through [gdscheck](https://github.com/aesc-silicon/gdscheck) with every deck its
pdk.yml lists (`decks:`), `tile` is gdscheck's merge tile (20 mm: board/RDL scale). A KiCad board goes through KiCad's own DRC, with the rules in the board. Rules of the RDL
kit: [tech/bonnrdl](tech/bonnrdl/readme.md).

### Connectivity: layz.lvs

Compares a layout's connectivity with a KiCad schematic, net by net (interconnect has no
devices to recognise). KLayout extracts the nets from the stack's copper and via layers; text
labels say what each net is meant to be.

```python
lvs_run.lvs(LAYOUT, out, stack=STACK, schematic=SCHEMATIC)  # .kicad_sch or .net
lvs_analysis.findings(out, out=out / "summary.csv")
lvs_run.board(PCB, out, refill_zones=True)  # KiCad's schematic parity (the schematic of the board's name beside it)
lvs_analysis.parity(out, out=out / "summary.csv")
```

**Labels.** A label names the net whose copper its **origin** lies on:

* **pin label**: text = `REF.PIN` of a schematic pin (`V4.102`); put one on the pad at each end
  of a route and every connection is checked against the schematic;
* **net label**: text = a schematic net name (`D4_N` or `/D4_N`, case-insensitive).

They go on each metal's **pin layer: the same layer number, datatype 1** (M3 drawn on 6/0 is
labelled on 6/1, M2 3/0 on 3/1, pads 8/0 on 8/1). Texts on the drawing layer itself count too;
a stack can name other label layers (`labels = [...]`).

**Reported:** open (one schematic net on several layout nets), short (one layout net carrying
several schematic nets), unknown (a label naming nothing in the schematic), floating (a label on
no copper), and the schematic nets no label covers. `analysis.findings` fails on opens, shorts
or unknown labels. A chip's own pad names (VINA, VDDA, …) are not board nets: label the board on
the pin layers.

### HyperLynx board: layz.gds2hyp

HyperLynx `.hyp` from a GDS (directly, with KLayout: no KiCad), a KiCad board, or an existing
`.hyp`.

```python
gds2hyp.hyp(LAYOUT, BOARD, stack=STACK, refill=False, traces="auto", trace_max_width=0.08)  # nets, pins from the GDS's labels
gds2hyp.hyp(PCB, BOARD, stack=None, refill=True, traces="auto", trace_max_width=0.08)       # the board's own stackup
gds2hyp.hyp(EXPORTED, BOARD, stack=None, refill=False, traces="auto", trace_max_width=0.08) # rewrite a .hyp exported elsewhere
```

`traces="none"` keeps KiCad's own output, `traces="/CLK_P,/CLK_N"` writes traces for just these
nets. From a GDS, every net is named by its net labels and every pin label (REF.PIN) becomes a
pin on the pad under it, a device per REF; layers keep the stack's names (M3, P3, ...). A net
without a label stops it, as in `layz.gds2pcb`. From a KiCad board, the writer reproduces KiCad's
GUI exporter (records and number format). **Signal routes as traces** (`traces="auto"`): a GDS
draws every route as a polygon, which KiCad exports as a pour, and HyperLynx BoardSim builds
transmission lines, loss and crosstalk only from traces. So strip-shaped pours of signal nets are
written as their centreline (SEG records), as wide as the strip and run into the pads, vias and
pins at their ends; supplies and planes stay pours (right for DC drop). `auto` takes nets with
≥ 2 pins that are ≥ 95 % strips no wider than `trace_max_width` (0.08 mm). On the obelix1 export
that is the 17 signal nets (CLK, CMD, rst, D1–D4, ADC_1–4: 40 µm, 9 to 131 mm), which HyperLynx
then sees with their lengths and coupling.

### DC, SI and S-parameters: layz.hyperlynx

HyperLynx runs in its GUI, on the `.hyp` the board step makes; layz reads what the GUI saves
beside it and checks and plots it. A step names the files it reads; `files.need(path, what)` and
`files.newest(pattern)` skip the step where they are not there yet (`newest`: the newest
`BATCH_DCDROP_*` folder, say).

```
board/
├── .hyp        # board geometry, stackup, nets, pins
├── .bud        # VRMs, sinks, models, stimulus
├── .bbd        # previous .bud, backup copy
├── .pjh        # GUI preferences, SI simulation settings
├── .dcs        # DC batch: nets and limits
├── .bse        # S-parameter export: ports, frequencies
└── Batch.gbs   # SI batch: nets, analyses
```

* DC drop batch (`BATCH_DCDROP_<time>/`: report.txt, DCDrop_<net>.txt and .tps):
  `analysis.dc_setup(bud)` the VRMs and sinks, `analysis.dc_table(batch)` per net the drop,
  current density and via current against the limits the batch ran with (a net whose simulation
  failed fails, with HyperLynx's reason), `analysis.worst_pins`, `analysis.worst_vias`;
  `plots.dc(batch)` per net and layer the voltage drop from the VRM (on a return net its rise)
  and the current density, PowerScope's own maps (the .tps triangles), each inside its copper,
  every net on one chart behind boxes and one colour scale over the values shown; the vias'
  currents where they are.
* S-parameter exports (`.s4p`, its ports named in its header): `analysis.sparams` mixed-mode
  SDD21, SDD11, SDD22, SCD21 at a frequency, `analysis.tdr`; `plots.sparams`, `plots.tdr`
  (impedance over time and distance, er from the .bud's dielectric).
* oscilloscope exports (CSV): `analysis.eyes` and `plots.eyes` the differential waveforms' eyes at
  the bit rate fitted to their crossings, `analysis.steps` and `plots.steps` a step's levels,
  10-90 % edge, overshoot, ringback and settling.

### Capacitance and fields: layz.pex, layz.field

3-D capacitance matrix (FasterCap, or FastCap2), and the field of a solved run.

```python
from layz.field import run as field
from layz.pex import analysis, plots, run as pex

caps = pex.capacitance(PCB, RESULTS / "pex", stack=None, ..., charges=True, ...)  # stack from the board
caps = pex.capacitance(LAYOUT, RESULTS / "pex", stack=STACK, ..., charges=True, ...)  # a GDS with its stack
analysis.coupling(caps, max_coupling_fF=50.0, out=caps / "coupling.csv")
plots.matrix(caps, caps)
field.field(caps, voltages={"TOP": 1.0}, plane=None, ...)       # 3-D grid -> field.vtk
field.field(caps, voltages={"TOP": 1.0}, plane="y=5000", ...)   # cross-section, figure + VTK
```

A conductor is any copper that touches or is joined by vias, named by net (KiCad), by GDS texts
or `names={NAME: (LAYER, X, Y)}`. Results: `maxwell_matrix_fF.csv` (Maxwell convention: diagonal
total, off-diagonal −mutual) and `spice_caps_fF.csv`. **Keep `tolerance` at 0.01 or tighter**:
with dielectrics FasterCap's first passes can be far off without an error. `charges=True` keeps
the panel charges `layz.field` needs. Its `voltages` set conductor voltages for the field only;
any bias is a superposition of the solved columns, so it needs no new solve; `probes` prints φ
and E at given points.

The field's results open in ParaView, with scripts run by ParaView's own Python (on Ubuntu with
`HWLOC_COMPONENTS=-gl` set); each takes `-h`:

```sh
pvpython layz/field/paraview/section.py RUN/section_y5000_edge.vtk   # heatmap + field lines
pvpython layz/field/paraview/geometry.py RUN                         # the 3-D model
pvpython layz/field/paraview/view.py RUN                             # conductors, a cut plane, arrows
```

### Utilities: layz.gds2pcb, layz.svg

A GDS as a KiCad board, to look at or edit in KiCad (no analysis needs it), and a GDS as SVG:

```python
from layz.gds2pcb.convert import convert
from layz.svg.render import render_gds_to_svg

convert(LAYOUT, Path("design.kicad_pcb"), stack="bonnrdl", scale_mm_per_um=1.0, drill_shrink_um=10.0, flip_y=True)
render_gds_to_svg(LAYOUT, Path("design.svg"), scale_mm_per_um=0.001, width_px=2000, flip_y=True)
```

GDS cells with pad-layer shapes become footprints (one per cell and orientation), top-level
copper becomes filled zones, via layers become blind/buried vias, the outline layer becomes
Edge.Cuts, and the stack becomes the board's physical stackup; Y is flipped so the board shows
the GDS top view (`flip_y=False` keeps it raw). Every zone, via and pad gets its net, named by
the GDS's net labels (the same labels `layz.lvs` reads): a net without one stops it, as does a
net with two names (a short) or a net label on no copper.

## layz --doctor

```sh
layz --doctor                                             # which tools are installed, then the tests
```
