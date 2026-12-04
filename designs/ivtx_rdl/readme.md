# ivtx_rdl: iVTX RDL ladder

The full flow of the iVTX RDL ladder (obelix1 chips on the Uni Bonn RDL, Andreas Ulm's design):
the GDS's design rules and connectivity, its HyperLynx board, then DC drop, SI and S-parameters,
all through layz's generic API. `flow.py` reads top to bottom, step by step, like an OpenROAD
flow script; it only names this design's files, nets, pins and aggressors.

```sh
layz --run designs/ivtx_rdl/flow.py          # every target, in order (HyperLynx: juno, jupiter)
```

`board` makes the HyperLynx board from the layout itself (`layz.gds2hyp`): its parts and pins
from the pads' pin numbers (8/2, 68/2) and part names (8/3, 68/3), its nets from the net labels.
It stops if the layout has no pin numbers. The capacitors are numbered as in the schematic
(C1-C16; Andreas' KiCad export numbered them C101-C304).

Each target names its inputs and limits itself, runs, checks and plots into its folder in
`results/` beside flow.py:

| Target | What | Checks |
| --- | --- | --- |
| `setup` | the inputs (layout, stack, schematic); Andreas' HyperLynx project (VRMs, DC sinks, driver models) from `/users/aulm`; HyperLynx's overlay | |
| `drc` | the layout against the Uni Bonn RDL's rules (gdscheck) | no violations |
| `lvs` | the layout's labelled nets against the schematic | no opens, shorts or unknown labels |
| `board` | the HyperLynx board, its 17 signal routes as traces; then what HyperLynx sees in it (stackup, nets, VRMs, pins) and the pins their copper doesn't reach |
| `dc` | DC drop of the four 3 V rails with their returns; the return re-solved as a supply for its loss map | drop + return rise ≤ 5 % (the HyperLynx constraint) |
| `si` | D4 eye at 160 Mb/s PRBS7, ideal and with loss, roughness, crosstalk and jitter (RJ 100 ps, SJ 300 ps at 5 MHz); D4 held low while ADC_4 and rst switch at 80 MHz | eye ≥ 200 mV, ≥ 0.7 UI; crosstalk ≤ 100 mV p-p |
| `sparams` | 4-port S-parameters of the D4 pair | SDD21 ≥ −3 dB, SDD11 ≤ −10 dB at 80 MHz |

The limits other than the DC drop are first guesses, to be agreed on.

Inputs: only the flow lives here; `setup` names the design's files where Andreas keeps them
(nothing is copied), and every step reads them from it (`layz.flow.inputs()`):

| File | Where |
| --- | --- |
| `obelix1_ivtx_ladder_v2.gds`, the layout, with its pads' pin numbers and part names (the source of the board for HyperLynx) | `/users/aulm/ivtx/RDL/files` |
| `obelix1_ivtx_ladder_v2.kicad_sch`, its schematic (the `lvs` target's) | `/users/aulm/ivtx/RDL/files` |
| `cmos_3v3.sp`, `term_50.sp`, the links' driver and receiver | `tech/models` |

The stack is in the flow (Andreas': gold TopPad, copper M3 and M2, polyimide, the chips'
aluminium pads); the sources, loads and models are set by the flow, not by a HyperLynx project.

Notes from the first runs (November 2026): the layout draws every route as copper areas, which
BoardSim cannot simulate as lines, so the `board` target writes the 17 signal nets as traces.
The jittered eye takes several minutes on 50 cores.
