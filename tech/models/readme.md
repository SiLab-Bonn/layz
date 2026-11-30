# models

SPICE models of drivers and receivers for HyperLynx's SI runs (`layz.hyperlynx.run.si`), named
in a flow by their path: `models={pin: {"lib": <path>, "device": <subcircuit>, "model": "", "io":
"output", "ports": {...}}}`. layz copies the file next to the board it simulates.

| File | Subcircuit | What |
| --- | --- | --- |
| `cmos_3v3.sp`, `cmos_2v5.sp`, `cmos_1v8.sp`, `cmos_1v2.sp` | `cmos_3v3`, ... | CMOS output, rail to rail open circuit, 50 ohm, 300 ps edges |
| `term_50.sp` | `term_50` | 50 ohm to ground, 5 pF |
| `hiz.sp` | `hiz` | 10 kohm, 2 pF to ground |

Drivers take HyperLynx's stimulus on `Vin` (0-5 V: "Stimulus", or "Inverted Stimulus" for the N
side of a pair), scale it to their rail behind 50 ohm: into a 50 ohm termination the receiver
sees half the rail. Ports for a driver: `{"Vin": "Stimulus", "Vout": <pin>, "Vcc": "", "Gnd":
"Gnd"}`; for a receiver: `{"Vin": <pin>, "Vcc": "", "Gnd": "Gnd"}`.
