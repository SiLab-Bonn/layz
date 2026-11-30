# Plan: flows as command scripts (Python and Tcl)

Status: a plan for later, not started. Today a flow is a flow.py of `@target` step functions
(no module-level names; setup returns the results folder and inputs). This plan replaces those
functions with one flat script of commands.

## The goal

- **One script per design**, read top to bottom, configuration only, like an OpenROAD or Liberate
  Tcl script: a list of commands, one per line, each naming every setting it uses. No
  functions, classes, variables, loops or helpers in a design's script, even when values repeat.
  The tool keeps no list of designs, nets or topologies: everything design-specific is in the
  script.
- **Commands are `verb_noun`**, with the same names and meaning in both languages:
  - Tcl: `run_dc -nets {/3V_1 /3V_2} -sink_currents {/3V_1 3.0 /3V_2 3.0} -include_ref`
  - Python: `run_dc(nets=["/3V_1", "/3V_2"], sink_currents={"/3V_1": 3.0, "/3V_2": 3.0}, include_ref=True)`
- **Both forms come from one definition.** Python first; a Rust core with PyO3 bindings is possible
  later. Existing Tcl scripts (Liberate's, for the characterizer) should translate one to one.
- **Steps stay visible.** Every command that runs a tool records a step in run.json (name, doc,
  status, seconds, error, log), so `--from` and `--to`, `--view` and the report work as now. The
  CSV tables and figure specs in each step's folder stay the contract between commands and the
  report.
- **Close to frida.** frida's flows are heading the same way. Where the two overlap (reading
  layouts and schematics, DRC, LVS, writing reports), keep one vocabulary.

## What a script looks like

The RDL's flow, beginning (Tcl; the Python file is the same lines as calls):

```tcl
# iVTX RDL ladder (Andreas Ulm): layz --design designs/ivtx_rdl/flow.tcl
set_results     -dir ../../results/ivtx_rdl
copy_inputs     -from /users/aulm/ivtx/RDL -files {obelix1_ivtx_ladder_v2.gds obelix1_ivtx_ladder_v2.kicad_sch}
read_layout     -gds obelix1_ivtx_ladder_v2.gds -stack uni-bonn-rdl
read_schematic  -kicad obelix1_ivtx_ladder_v2.kicad_sch

check_drc       -kit uni-bonn-rdl -suite main -tile 20000 -max_violations 0
check_lvs

copy_inputs     -from /users/aulm/HyperLynx/simulations/VTX_Obelix_1/v3.1 -to board -files {obelix1_ivtx_ladder_with_nets_v3.1.bud obelix1_ivtx_ladder_with_nets_v3.1.bbd obelix1_ivtx_ladder_with_nets_v3.1.pjh}
write_hyp       -from /users/aulm/HyperLynx/simulations/VTX_Obelix_1/v3.1/obelix1_ivtx_ladder_with_nets_v3.1.hyp -out board/obelix1_ivtx_ladder_with_nets_v3.1.hyp -stack uni-bonn-rdl -traces auto -trace_max_width 0.08
report_board    -tolerance 25e-6

run_dc          -step power_integrity -nets {/3V_1 /3V_2 /3V_3 /3V_4} -sink_currents {/3V_1 3.0 /3V_2 3.0 /3V_3 3.0 /3V_4 3.0} -include_ref -max_voltage_drop 5.0 -max_current_density 1.5e7 -max_via_current 1.0
report_dc_drop
report_dc_loss
report_current_density -max_density 1.5e7
plot_dc

run_sparam      -step sparams -name D1 -pins {V1.101 V1.102 VTX2.101 VTX2.102} -fmin 1e6 -fmax 5e9 -sweep adaptive -tolerance medium -reference_impedance 50
...
write_report
```

```python
set_results(dir="../../results/ivtx_rdl")
read_layout(gds="obelix1_ivtx_ladder_v2.gds", stack="uni-bonn-rdl")
check_drc(kit="uni-bonn-rdl", suite="main", tile=20000, max_violations=0)
run_dc(step="power_integrity", nets=["/3V_1", "/3V_2", "/3V_3", "/3V_4"], sink_currents={"/3V_1": 3.0, ...}, include_ref=True)
```

The four data pairs and CLK/CMD are written out as blocks of their own: no loops.

## The commands

The current API stays the implementation; commands are thin, declared wrappers over it.

| Command | Today | A step? |
| --- | --- | --- |
| `set_results -dir` | setup's results folder | no (state) |
| `copy_inputs -from -to -files` | setup's `shutil.copy2` | no (state) |
| `read_layout -gds/-kicad_pcb -stack` | setup's layout, stack | no (state) |
| `read_schematic -kicad/-netlist` | setup's schematic | no (state) |
| `check_drc -kit -suite -tile -max_violations` | `drc.run.drc` + `drc.analysis.violations` | yes |
| `check_drc_board -refill_zones ...` | `drc.run.board` (KiCad) | yes |
| `check_lvs` | `lvs.run.lvs` + `lvs.analysis.findings` | yes |
| `check_parity` | `lvs.run.board` + `lvs.analysis.parity` | yes |
| `write_hyp -from -out -stack -traces -trace_max_width` | `gds2hyp.convert.hyp` | yes |
| `report_board -tolerance` | `hyperlynx.run.info` + `analysis.connectivity` | (with write_hyp) |
| `run_dc -nets -sink_currents -vrms -sinks ...` | `hyperlynx.run.dc` (supply and return) | yes |
| `report_dc_drop`, `report_dc_table`, `report_dc_loss`, `report_current_density`, `report_pins`, `report_resistance` | `hyperlynx.analysis.*` | (with run_dc) |
| `plot_dc` | `hyperlynx.plots.plot_dc` | (with run_dc) |
| `run_sparam -name -pins -fmin -fmax ...` | `hyperlynx.run.sparam` | yes |
| `report_sparams -at_hz -min_sdd21_db ...`, `plot_sparam` | analysis, plots | (with run_sparam) |
| `run_si -name -net -operation ... -models -component_values` | `hyperlynx.run.si` | yes |
| `pair_waves -pairs` | `plots.pair_waves` | (with run_si) |
| `report_eyes`, `report_crosstalk`, `report_tdr`, `plot_si`, `plot_tdr` | analysis, plots | (with run_si) |
| `run_capacitance`, `run_field` | `pex.run.capacitance`, `field.run` | yes |
| `write_report` | `report.run.write` | no (always at the end) |

Verbs: `set_` and `read_` change the session's state; `copy_` brings files in; `check_`, `run_`
and `write_` run a tool; `report_` writes a table (CSV); `plot_` writes a figure spec. These
match frida's (`write_netlist`, `read_raw_transient`, `check_identity`, `plot_spectrum`).

## The session: state without variables

The script has no variables, so the tool holds the state, as OpenROAD does: the results folder,
the layout and its stack, the schematic, the board, and the last run of each kind (the last
`run_dc`, the last `run_si` of a name). A `report_` or `plot_` command works on the last
matching run, or on the one its `-name` gives. Relative paths are read against the results folder
(outputs) or the script's folder (inputs).

## Steps

- A command that runs a tool starts a step. The step's name is its `-step` option, else the
  command's name with its `-name` option (`run_sparam_D1`). The `report_` and `plot_` commands
  after it belong to that step until the next one starts. A name must be unique in a script.
- run.json keeps today's shape: `targets` (each with name, doc, status, seconds, error and log),
  `inputs`, `board`, `flow`, `started`. The report and `--view` read it unchanged.
- `--from S --to T`: the script runs top to bottom. State commands (`set_`, `copy_`, `read_`) always
  run. Steps before S and after T are skipped, keeping the last run's record. A skipped step's
  `report_` and `plot_` commands are skipped with it.
- A failing step stops the script, as a failing target does today. `Skip` becomes a step status
  set by the command itself (no board: skipped).

## One definition, two languages

- A command is a Python function registered with `@command`. Each option has a name, a type,
  whether it's required, and one line of doc. The types are `str`, `float`, `int`, `bool` (a flag),
  `path` (resolved as above), `list`, `dict` and `table` (a list of records, e.g. aggressors).
- **Python:** the same function, called with keyword arguments. Required options have no default,
  so a script names every setting.
- **Tcl:** Python's embedded Tcl interpreter (`tkinter.Tcl()`: Tcl 8.6 on the laptops, 9.0 on juno)
  runs the `.tcl` script. Each command is registered with `createcommand`; the wrapper parses
  `-option value` by the declared types:
  - a `list` is a Tcl list;
  - a `dict` is a key–value Tcl list;
  - a `table` is a list of dicts;
  - a flag takes no value.

  Tcl's own `set`, `foreach` and `proc` exist but are not used in design scripts: the rule is a
  convention, which `layz` can lint for.
- **Help** comes from the same definitions: `layz --help run_dc` prints the options with types and
  docs, in Tcl form and Python form. The command table in readme.md is generated from them too.
- **Later, Rust:** the definitions are declarative (a name and typed options), so a Rust core with
  PyO3 can register the same commands. The Tcl front end stays in Python, or moves to Rust's Tcl
  bindings.
- **Liberate:** translating its scripts one to one means taking Liberate's own command names
  (`set_var`, `define_cell`, `char_library`, ...) as commands of the characterizer. Out of scope
  here; the same registry carries them.

## frida

Where frida is (juno, /local/kcaisley/frida, d7340495):

- Its flow is a fixed chain of steps per instance (`flow/steps.py`, an enum: netlist, presim,
  circuit, layout, drc, lvs, pex, postsim, results, figures, report). It isn't a script yet.
- Each step records itself in its own folder's `step.json`, make-style: a step is done when its
  `step.json` says so. layz records every step in one `run.json`.
- Its report code, `flow/visual`, is what layz/visual copies. It already shows a step's figures
  as `<kind>__<net>` with a net selector, as layz's figures are named.

So:

- Keep shared commands in a module both repos copy, as layz/visual is copied from frida's
  flow/visual today. The shared ones are `read_layout`, `read_schematic`, `check_drc`, `check_lvs`,
  `write_report` and the figure-spec plotting.
- Agree on one step record for both reports: frida's per-step `step.json`, layz's `run.json`
  targets, or `run.json` built from per-step `step.json` files. Per-step records also make
  `--from`/`--to` and partial runs simpler.

## Migration, in phases

1. **Registry and Python front end:** `@command`, the session, step recording and `--from`/`--to`
   over a script. Wrap today's API as commands. The RDL flow as `flow.py` of calls. The report and
   `--view` unchanged. Tests: a small script runs, resumes and reports as the step flows do now.
2. **Tcl front end:** the same RDL flow as `flow.tcl`. Tests: the Tcl and Python scripts give the
   same run.json.
3. **The other flows** (flex), the readme and docs generated from the definitions, help per
   command. The `@target` engine retires.
4. **Later:** a shared vocabulary with frida; Liberate commands; Rust.

## Open questions

- **Step names:** `-step` on every tool command, or automatic names (`run_dc`, `run_sparam_D1`)?
- **`report_` and `plot_` commands:** separate lines (as above), or options of the run command
  (`run_dc ... -report {dc_drop dc_loss}`)? Separate lines are closer to OpenROAD.
- **Every option named:** OpenROAD and Liberate have defaults. Naming every setting makes `run_si`
  about 25 options long. Either required options with no defaults (today's rule), or defaults
  plus a `write_settings` record of every value actually used.
- **Inputs from Andreas' folders:** `copy_inputs` with a `-newest` glob (the flex takes the newest
  board), or explicit file names only?
- **File name:** one script per design: `flow.tcl` or `flow.py`, or both side by side during the
  migration?
- **Tcl 8.6 vs 9.0:** check that list and dict parsing is the same on both.
