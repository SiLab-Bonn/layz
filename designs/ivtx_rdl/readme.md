# ivtx_rdl: iVTX RDL ladder

The flow of the iVTX RDL ladder (obelix1 chips on the Uni Bonn RDL): the GDS's design rules and
connectivity, the board HyperLynx opens, then the results HyperLynx's GUI saved beside it, checked
and plotted. Run it in the design's folder; its results go into `results/` there:

```sh
cd /users/aulm/ivtx/RDL/V2_tests
layz --run /users/aulm/layz/designs/ivtx_rdl/flow.py                          # every step
layz --run /users/aulm/layz/designs/ivtx_rdl/flow.py --from power_integrity   # HyperLynx's results again
```

| Step | Reads | Writes |
| --- | --- | --- |
| `drc` | the GDS, `tech/bonnrdl/pdk.yml` (every deck) | violations |
| `lvs` | the GDS, the `.kicad_sch` | opens, shorts, unknown labels |
| `board` | the GDS | `results/board/obelix1_ivtx_ladder_v2.hyp`, its 17 signal routes as traces; pins their copper doesn't reach |
| `power_integrity` | the `.bud`, the newest `BATCH_DCDROP_*` | per net the drop, current density and via current against the batch's limits; maps of drop and density per net and layer; via currents |
| `sparams` | the `.bud` (er), `D1_N.s4p` … `D4_N.s4p` | SDD21, SDD11, SDD22, SCD21 at 160 MHz; TDR |
| `signal_integrity` | the oscilloscope exports of the eyes and a step | eye height and width at the fitted bit rate; step levels, edge, overshoot, ringback, settling |

`board` makes the .hyp from the layout itself (`layz.gds2hyp`): its parts and pins from the pads'
pin numbers (8/2, 68/2) and part names (8/3, 68/3), its nets from the net labels. Run in
V2_tests it writes the .hyp where HyperLynx's project is (`results/board`); HyperLynx's own files
there (.bud, .pjh, batches, exports) are left as they are. A HyperLynx step whose files are not
there yet is skipped.

Every path is relative to the work folder (`files/` for the layout and schematic, `results/board`
for HyperLynx's project; the DRC deck is layz's own, `layz.REPO`), so the flow runs on any machine
where the folder is, and a copy of the flow reads the same files. The stack is
in the flow (`STACK`: gold TopPad, copper M3 and M2, polyimide, the chips' aluminium pads). The
limits of the eyes and S-parameters are first guesses, to be agreed on; the DC limits are the
ones the batch ran with.
