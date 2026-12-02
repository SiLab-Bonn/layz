"""DC drop (HyperLynx PowerSI DC): pin currents and voltages, every via's current, the resistance
from each source pin to each load pin, HyperLynx's CSV report, its PowerScope file (.tps, for the
GUI) and its thermal export (loss per cell).

Every setting comes from the job (layz.hyperlynx.run.dc documents them). The job's sources and
loads replace whatever the board's project holds on their nets: the flow is the one place they are
set. With return_from, the return nets are solved as the supply instead (the thermal export covers
supply nets only; DC is linear, so with the source moved to the return pins and the measured return
currents as loads, this is the return path's map: its pin voltages are the source voltage minus
the ground rise).

Outputs: ports.csv, vias.csv, resistance.csv (source to each load pin, supply runs), report.csv,
powerscope.tps, Thermal_<net>.txt ("/" becomes "_"), sources.json, loads.json, summary.json
"""

import csv
import os

from common import board_net, enum, h, load_job, open_board, say, vrms, write_csv, write_json

job = load_job()
out = os.path.abspath(job["out"])
app = open_board(job)
d, dc = app.Design, app.DCSimulator
for part in [*job["sources"].values(), *job["loads"].values()]:  # the flow's net names as the board spells them
    part["net"], part["ref_net"] = board_net(d, part["net"]), board_net(d, part["ref_net"])


def pin_of(name, what):
    pin = d.FindPin(name)
    if pin is None:
        raise SystemExit(f"{what}: no pin {name!r} on the board")
    return pin


def supply_nets():
    """The sources' nets, in order."""
    nets = list(dict.fromkeys(s["net"] for s in job["sources"].values()))
    if not nets:
        raise SystemExit("define a source")
    return nets


def set_sources():
    """The job's sources (HyperLynx's VRMs), in place of the project's on their nets."""
    nets = {s["net"] for s in job["sources"].values()}
    for v in list(d.VRMs):
        if any(ph.PowerNet in nets for ph in v.VRMPhases):
            d.RemoveVRM(v)
    for name, s in job["sources"].items():
        for p in s["pins"]:
            if pin_of(p, f"source {name}").Net.Name != s["net"]:
                raise SystemExit(f"source {name}: {p} is on {pin_of(p, name).Net.Name}, not {s['net']}")
        if not s["ref_pins"]:
            raise SystemExit(f"source {name}: HyperLynx needs a reference pin on {s['ref_net']}")
        for p in s["ref_pins"]:
            if pin_of(p, f"source {name}").Net.Name != s["ref_net"]:
                raise SystemExit(f"source {name}: reference pin {p} is on {pin_of(p, name).Net.Name}, not {s['ref_net']}")
        v = d.CreateVRM(float(s["voltage"]), enum("vrm_type", s["model"]), name)
        if v.VRMPhases.Count == 0:
            v.SetPhaseCount(1)
        ph = next(iter(v.VRMPhases))
        for p in s["pins"]:
            ph.AddPowerPin(p)
        ph.SetRefNet(s["ref_net"])
        for p in s["ref_pins"]:
            ph.AddRefPin(p)
        ph.SetElecParams(float(s["resistance"]), float(s["inductance"]))  # the simple model's R and L
        d.AddNewVRM(v)
        say(f"source {name}: {s['voltage']} V on {s['net']} at {', '.join(s['pins'])}, reference {s['ref_net']} at {', '.join(s['ref_pins'])}, {s['resistance']} ohm, {s['inductance']} H")


def set_loads():
    """The job's loads (HyperLynx's DC sinks), in place of the project's on their nets. HyperLynx
    returns a load's current through its component's pins on the reference net (the source's):
    the component needs one, and ref_pin, if given, must be one of them."""
    nets = {ld["net"] for ld in job["loads"].values()}
    for n in nets:
        net = d.FindNet(n)
        if net is None:
            raise SystemExit(f"loads: no net {n!r}")
        for p in net.Pins:
            if p.DCSink is not None:
                p.RemoveDCSink()
    for name, ld in job["loads"].items():
        comp = d.FindComponent(name)
        if comp is None:
            raise SystemExit(f"load {name}: no component {name!r}")
        refs = [p.FullName for p in comp.Pins if p.Net is not None and p.Net.Name == ld["ref_net"]]
        if not refs:
            raise SystemExit(f"load {name}: no pin on its reference net {ld['ref_net']}")
        if ld["ref_pin"] is not None and ld["ref_pin"] not in refs:
            raise SystemExit(f"load {name}: {ld['ref_pin']} is not one of its pins on {ld['ref_net']}")
        for p, amps in ld["currents"].items():
            pin = pin_of(p, f"load {name}")
            if pin.Net.Name != ld["net"]:
                raise SystemExit(f"load {name}: {p} is on {pin.Net.Name}, not {ld['net']}")
            pin.AssignDCSink(float(amps), float(ld["resistance"]))
        say(f"load {name}: {sum(ld['currents'].values()):.4g} A on {ld['net']} over {len(ld['currents'])} pins, returned on {ld['ref_net']} ({len(refs)} pins)")


set_sources()
set_loads()
write_json(os.path.join(out, "sources.json"), [dict(s, name=n) for n, s in job["sources"].items()])
write_json(os.path.join(out, "loads.json"), [dict(ld, name=n) for n, ld in job["loads"].items()])
write_json(os.path.join(out, "vrms.json"), vrms(d))  # every VRM phase as HyperLynx holds it now


def swap_to_return(ports):
    """Replace each selected supply's VRM by one sourcing its return net at the old reference
    pins, move the sinks to the return pins (their measured currents). Returns the return nets."""
    chosen = set(supply_nets())
    swaps = []
    for v in list(d.VRMs):
        for ph in v.VRMPhases:
            if ph.PowerNet in chosen and ph.RefPins.Count:
                swaps.append((v, v.Voltage, ph.PowerNet, ph.RefNet, [str(p) for p in ph.PowerPins], [str(p) for p in ph.RefPins]))
    if not swaps:
        raise SystemExit("no VRM with a reference net among the chosen supplies")
    returns, vrm_pins = [], set()
    for v, volts, pnet, rnet, ppins, rpins in swaps:
        kind = v.Type
        d.RemoveVRM(v)
        nv = d.CreateVRM(volts, kind, "ret_" + rnet.strip("/"))
        if nv.VRMPhases.Count == 0:
            nv.SetPhaseCount(1)
        ph = next(iter(nv.VRMPhases))
        for p in rpins:
            if p not in [str(x) for x in ph.PowerPins]:
                ph.AddPowerPin(p)
        ph.SetRefNet(pnet)
        for p in ppins:
            ph.AddRefPin(p)
        d.AddNewVRM(nv)
        returns.append(rnet)
        vrm_pins.update(ppins + rpins)
    supplies = {s[2] for s in swaps}
    for p in ports:  # sinks off the supplies ...
        if p["net"] in supplies and p["pin"] not in vrm_pins:
            pin = d.FindPin(p["pin"])
            if pin is not None and pin.DCSink is not None:
                pin.RemoveDCSink()
    total = 0.0
    for p in ports:  # ... onto the return pins (a sink: a current source with a resistance across)
        i = abs(float(p["current_A"]))
        if p["net"] in returns and p["pin"] not in vrm_pins and i > 0:
            load = job["loads"].get(p["pin"].split(".")[0])
            d.FindPin(p["pin"]).AssignDCSink(i, float(load["resistance"]) if load else 1e6)
            total += i
    say(f"return run: {', '.join(returns)} sourced at the old reference pins, {total:.4f} A of loads")
    return returns


if job["return_from"] is not None:
    with open(job["return_from"]) as f:
        nets = swap_to_return(list(csv.DictReader(f)))
    include_ref = False  # the old supplies are now the reference: the run covers both
else:
    nets = supply_nets()
    include_ref = bool(job["include_ref"])

dc.OutputFolder = out
dc.WritePowerMap = True  # the loss map layz plots
dc.IncludeRefNets = include_ref
dc.Constraint.MaxVoltageDrop = float(job["max_voltage_drop"])
dc.Constraint.MaxCurrentDensity = float(job["max_current_density"])
dc.Constraint.MaxViaCurrent = float(job["max_via_current"])
for n in nets:
    dc.AddNet(d.FindNet(n))
say(f"DC drop: {', '.join(nets)}" + (" (+ reference nets)" if include_ref else ""))
if not dc.Run():
    raise SystemExit(f"DC drop failed: {app.LastError}")
r = dc.Result


def xy(p):
    return (p.X, p.Y) if p is not None else ("", "")


rows = []
for q in r.Ports:
    pin = d.FindPin(q.Pin)
    rows.append([q.Pin, pin.Net.Name if pin else "", *(xy(pin) if pin else ("", "")), q.Type, q.Current, q.Voltage])
write_csv(os.path.join(out, "ports.csv"), ["pin", "net", "x", "y", "type", "current_A", "voltage_V"], rows)
write_csv(os.path.join(out, "vias.csv"), ["net", "type", "layer1", "layer2", "x1", "y1", "x2", "y2", "current_A", "drop_V"], ([c.Net, c.Type, c.Layer1, c.Layer2, *xy(c.Location1), *xy(c.Location2), c.Current, c.VoltageDrop] for c in r.Connectors))
dc.GenerateReport(h.hlReportFormatCSV, os.path.join(out, "report.csv"))
dc.SaveGraph(os.path.join(out, "powerscope.tps"))

# the resistance from each source (VRM) pin to each sink pin of the same net (supply runs: with
# their reference nets); the return run's swapped VRMs would give the same paths again. HyperLynx
# returns one matrix per side, all supply nets in one (labelled with the first); pairs across
# nets come out at ~1e5 ohm, unconnected, and are left out
res = []
if job["return_from"] is None:
    pin_net = {}
    for mat in dc.CalcResMatrices():
        srcs, sinks = [str(x) for x in mat.Sources], [str(x) for x in mat.Sinks]
        for p in srcs + sinks:
            pin_net.setdefault(p, d.FindPin(p).Net.Name)
        for i, a in enumerate(srcs, 1):
            for j, b in enumerate(sinks, 1):
                if pin_net[a] == pin_net[b]:
                    res.append([pin_net[b], a, b, mat.GetResistance(i, j)])  # HyperLynx counts from 1
    write_csv(os.path.join(out, "resistance.csv"), ["net", "source", "load", "resistance_ohm"], res)
    say(f"resistance: {len(res)} source-load paths")

m = r.MaxCurrentDensity
write_json(os.path.join(out, "summary.json"), {"nets": nets, "include_ref": include_ref, "return_run": job["return_from"] is not None, "constraint": {"max_voltage_drop": dc.Constraint.MaxVoltageDrop, "max_current_density": dc.Constraint.MaxCurrentDensity, "max_via_current": dc.Constraint.MaxViaCurrent}, "max_current_density": {"value": m.Density, "layer": m.Layer, "at": list(xy(m.Location))}})
say(f"{r.Ports.Count} pins, {r.Connectors.Count} vias; max current density {m.Density:.3g} on {m.Layer}")
