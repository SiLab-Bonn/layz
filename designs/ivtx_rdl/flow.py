# iVTX RDL ladder (obelix1 chips on the Uni Bonn RDL, Andreas Ulm): the full flow, from the
# GDS's design rules and connectivity to SI and power.
#
#   layz --design designs/ivtx_rdl/flow.py          (the HyperLynx steps: on juno or jupiter)
#
# The steps run in this file's order. setup copies the inputs and says where the run goes; each
# step after it names everything it uses itself (its paths, pins, models, every setting:
# layz.drc.run, layz.lvs.run, layz.hyperlynx.run document them), runs, checks the results against
# its limits and plots them, in this clone's results/ivtx_rdl/<step>/.

import shutil
from pathlib import Path

from layz.drc import analysis as drc_analysis
from layz.drc import run as drc_run
from layz.flow import target
from layz.gds2hyp import convert as gds2hyp
from layz.hyperlynx import analysis, plots, run
from layz.hyperlynx import setup as hyperlynx
from layz.lvs import analysis as lvs_analysis
from layz.lvs import run as lvs_run


@target
def setup():
    """The inputs: Andreas' latest layout and schematic (copied from /users/aulm/ivtx/RDL), the RDL's
    stack, his HyperLynx project and models next to the board HyperLynx simulates; HyperLynx's
    writable overlay."""
    results = Path(__file__).resolve().parents[2] / "results" / "ivtx_rdl"  # this clone's results, from wherever it runs

    # Andreas' latest layout and schematic, copied in from his folder on every run
    andreas = Path("/users/aulm/ivtx/RDL")
    inputs = results / "setup" / "inputs"
    inputs.mkdir(parents=True, exist_ok=True)
    layout = Path(shutil.copy2(andreas / "obelix1_ivtx_ladder_v2.gds", inputs))
    schematic = Path(shutil.copy2(andreas / "obelix1_ivtx_ladder_v2.kicad_sch", inputs))

    # Andreas' HyperLynx project next to the board (the board step makes it): VRMs, DC sinks and
    # pin models set in the GUI; the SPICE driver and receiver of the data links
    project = Path("/users/aulm/HyperLynx/simulations/VTX_Obelix_1/v3.1")
    board_folder = results / "board"
    board_folder.mkdir(parents=True, exist_ok=True)
    for suffix in (".bud", ".bbd", ".pjh"):
        shutil.copy2(project / f"obelix1_ivtx_ladder_with_nets_v3.1{suffix}", board_folder)
    shutil.copy2("/users/aulm/iVTX_transmisstion_line/fast_drv.sp", board_folder / "fast_drv.sp")
    shutil.copy2("/users/aulm/iVTX_transmisstion_line/fast_rcv.sp.txt", board_folder / "fast_rcv.sp")
    hyperlynx.prepare()

    return {"results": results, "layout": layout, "stack": "uni-bonn-rdl", "schematic": schematic}  # the stack: tech/uni-bonn-rdl/stack.toml


@target
def drc():
    """The layout against the Uni Bonn RDL's design rules (gdscheck, tech/uni-bonn-rdl)."""
    results = Path(__file__).resolve().parents[2] / "results" / "ivtx_rdl"
    layout = results / "setup" / "inputs" / "obelix1_ivtx_ladder_v2.gds"
    checked = drc_run.drc(layout, results / "drc", kit="uni-bonn-rdl", suite="main", topcell=None, tile=20000.0)
    drc_analysis.violations(checked, max_violations=0, out=checked / "violations.csv")


@target
def lvs():
    """The layout's nets, named by its labels on the pin layers (6/1, 3/1, 8/1, 68/1), against
    the schematic."""
    results = Path(__file__).resolve().parents[2] / "results" / "ivtx_rdl"
    inputs = results / "setup" / "inputs"
    checked = lvs_run.lvs(inputs / "obelix1_ivtx_ladder_v2.gds", results / "lvs", stack="uni-bonn-rdl", schematic=inputs / "obelix1_ivtx_ladder_v2.kicad_sch")
    lvs_analysis.findings(checked, out=checked / "summary.csv")


@target
def board():
    """The board for HyperLynx, its signal nets (40 um wide) as traces: BoardSim simulates
    pours as no line; supplies stay pours. Then what HyperLynx sees in it (stackup, nets and
    lengths, VRMs, modelled pins), and the pins their net's copper doesn't reach."""
    results = Path(__file__).resolve().parents[2] / "results" / "ivtx_rdl"
    # the source: Andreas' KiCad export (in his HyperLynx project), until the GDS has a net label
    # on every net (its labels are on 80/7, the notes layer, today; then: the GDS itself)
    source = Path("/users/aulm/HyperLynx/simulations/VTX_Obelix_1/v3.1/obelix1_ivtx_ladder_with_nets_v3.1.hyp")
    board = results / "board" / "obelix1_ivtx_ladder_with_nets_v3.1.hyp"  # the name his project goes with
    gds2hyp.hyp(source, board, stack="uni-bonn-rdl", refill=False, traces="auto", trace_max_width=0.08)

    # what HyperLynx sees in it: stackup, nets with their lengths, VRMs, modelled pins
    # (info/info.json); pins their net's copper doesn't reach (more than 25 um away), and copper
    # on no net
    run.info(board, results / "board" / "info", license="HyperLynx SI/PI")
    analysis.connectivity(board, tolerance_m=25e-6, nets=None, out=results / "board" / "connectivity.csv")
    return {"board": board}


@target
def power_integrity():
    """DC of the four chips' 3 V rails at 3 A each and their returns: per net the resistance to
    each pin, drop, current density; pin voltages, via currents; the voltage-drop and
    current-density maps. (PSUB and PWell: their VRMs have no reference
    pin, and HyperLynx wants one shared with every chip they feed; how to set that up is open.)"""
    results = Path(__file__).resolve().parents[2] / "results" / "ivtx_rdl"
    board = results / "board" / "obelix1_ivtx_ladder_with_nets_v3.1.hyp"
    out = results / "power_integrity"

    # the four 3 V rails, one per chip, at 3 A each, with their returns; HyperLynx's report flags
    # more than 5 % drop, 1.5e7 A/m^2 and 1 A per via
    supply = run.dc(board, out / "supply", license="HyperLynx SI/PI", nets=["/3V_1", "/3V_2", "/3V_3", "/3V_4"], include_ref=True, vrms={}, sinks={}, vrm_references={}, sink_currents={"/3V_1": 3.0, "/3V_2": 3.0, "/3V_3": 3.0, "/3V_4": 3.0}, max_voltage_drop=5.0, max_current_density=1.5e7, max_via_current=1.0, return_from=None, return_vrm_type="simple", return_sink_resistance=1e6)

    # HyperLynx maps the loss of supply nets only: the returns, re-solved as the supply with the
    # currents the first run measured as sinks (1 Mohm across each), give theirs
    ret = run.dc(board, out / "return", license="HyperLynx SI/PI", nets=["/3V_1", "/3V_2", "/3V_3", "/3V_4"], include_ref=True, vrms={}, sinks={}, vrm_references={}, sink_currents={}, max_voltage_drop=5.0, max_current_density=1.5e7, max_via_current=1.0, return_from=supply / "ports.csv", return_vrm_type="simple", return_sink_resistance=1e6)

    # per rail: the current its sinks draw, drop and return rise; per net: resistance VRM -> sink
    # pins, drop over them, current density (median, max)
    analysis.dc_drop(supply, out=out / "dc_drop.csv")
    analysis.dc_table(supply, ret, out=out / "dc_table.csv")

    # the power the copper loses, per net and in all (its sinks' currents times their drop or rise)
    analysis.dc_loss(supply, out=out / "dc_loss.csv")

    # current density in the copper, and the drop per mm it causes, against 15 A/mm² (the limit
    # set in HyperLynx: a PCB value; thin aluminium takes some 1000 A/mm², to agree on)
    analysis.current_density([supply, ret], max_density=1.5e7, out=out / "current_density.csv")

    # every pin's current and voltage, and the resistance from the VRM to each sink pin
    analysis.pins([supply, ret], out=out / "pins.csv")
    analysis.resistance(supply, out=out / "resistance.csv")

    # the figures: pin voltages and via currents on the board; per layer the loss, the current
    # density and the voltage drop from the VRM
    plots.plot_dc(supply, out, ret)


@target
def sparams():
    """4-port S-parameters of each data pair (P, N at the chip, then at the connector), and of CLK
    and CMD to chip 4 (the farthest: the other branches as stubs); insertion and return loss at
    the Nyquist frequency, 80 MHz."""
    results = Path(__file__).resolve().parents[2] / "results" / "ivtx_rdl"
    board = results / "board" / "obelix1_ivtx_ladder_with_nets_v3.1.hyp"
    out = results / "sparams"

    # the ports: chip k's data pair D<k> from its pins .101/.102 to the connector VTX2.99+2k,
    # 100+2k; CLK (VTX2.123/124) and CMD (VTX2.121/122) to chip 4's coupling capacitors' line side
    # (C303/C304 on CLK, C301/C302 on CMD)
    ports = {f"D{k}": [f"V{k}.101", f"V{k}.102", f"VTX2.{99 + 2 * k}", f"VTX2.{100 + 2 * k}"] for k in (1, 2, 3, 4)}
    ports["CLK"] = ["VTX2.123", "VTX2.124", "C303.2", "C304.2"]
    ports["CMD"] = ["VTX2.121", "VTX2.122", "C301.2", "C302.2"]

    # 1 MHz to 5 GHz, adaptive sweep at medium tolerance, 50 ohm ports, real line models
    runs = [run.sparam(board, out / name, license="HyperLynx SI/PI", pins=pins, fmin=1e6, fmax=5e9, sweep="adaptive", steps=500, steps_per_decade=100, tolerance="medium", reference_impedance=50.0, lossy=True, roughness=True, trapezoid=True, nonfunctional_pads=False) for name, pins in ports.items()]

    # SDD21 at least -3 dB, SDD11 at most -10 dB (first guesses, to agree on)
    analysis.sparams(runs, at_hz=80e6, min_sdd21_db=-3.0, max_sdd11_db=-10.0, out=out / "sparams.csv")
    for r in runs:
        plots.plot_sparam(r, out, name=r.name)


@target
def signal_integrity():
    """Each data pair at 160 Mb/s PRBS7: its TDR, eye with loss, crosstalk and jitter, and the
    crosstalk from the ADC lines and rst onto it held low; CLK's waveforms and CMD's eye at every
    chip."""
    results = Path(__file__).resolve().parents[2] / "results" / "ivtx_rdl"
    board = results / "board" / "obelix1_ivtx_ladder_with_nets_v3.1.hyp"
    out = results / "signal_integrity"

    # TDR of each pair from its S-parameters (the sparams step): a 50 ps step into each port and
    # each end's pair; distance at v = c/sqrt(eps_eff), eps_eff 3.3 (the dielectric's, to agree on)
    sps = [results / "sparams" / name for name in ("D1", "D2", "D3", "D4", "CLK", "CMD")]
    for sp in sps:
        plots.plot_tdr(sp, out, rise_ps=50.0, er_eff=3.3, name=sp.name)
    analysis.tdr(sps, rise_ps=50.0, er_eff=3.3, out=out / "tdr.csv")

    # the data pairs: chip k drives D<k>_P/N from its pins .101/.102 to the connector VTX2, beside
    # its ADC line (k.114 -> VTX2.110+k); rst (VTX2.100) runs past all four
    adc = [{"driver": f"V{k}.114", "receivers": [f"VTX2.{110 + k}"], "lib": "modvsez.ibs", "device": "MODvsEZIBIS", "model": "3"} for k in (1, 2, 3, 4)]
    rst = {"driver": "VTX2.100", "receivers": ["V1.100", "V2.100", "V3.100", "V4.100"], "lib": "modvsez.ibs", "device": "MODvsEZIBIS", "model": "3"}
    eyes, xts = [], []
    for k in (1, 2, 3, 4):
        pair = f"D{k}"
        # eye with loss, roughness, crosstalk (traces within 0.5 mm, area fills), and jitter:
        # 100 ps rms random, 300 ps at 5 MHz sine
        real = run.si(
            board,
            out / pair / "eye_real",
            license="HyperLynx SI/PI",
            net=f"/{pair}_N",
            operation="eye",
            simulator="auto",
            corner="typical",
            probe="pin",
            stimulus_scope="global",
            bit_sequence="prbs",
            prbs_order=7,
            repetitions=4,
            frequency=160e6,
            duty_cycle=50.0,
            initial_state="low",
            stop_s=None,
            step_s=None,
            jitter={"Gaussian": 100e-12, "GaussianFreq": 1e6, "Sine": 300e-12, "SineFreq": 5e6, "SineInitPhase": 0.0, "Uniform": 0.0, "UniformMean": 0.0, "Distortion": 0.0},
            lossy=True,
            roughness=True,
            trapezoid=True,
            nonfunctional_pads=False,
            crosstalk=True,
            trace_coupling={"enabled": True, "method": "geometric", "threshold": 0.001, "max_distance": 0.5e-3, "min_segment": 0.0127, "horizontal_neighbours": 1, "vertical_neighbours": 1, "nonparallel": False, "self": True},
            area_fill_coupling={"enabled": True, "grid": 0.001016, "search_distance": 0.001016},
            sparameter_coupling={"connector": False, "connector_threshold": -20.0, "package": False, "package_threshold": -20.0, "em": False, "em_threshold": -20.0, "fmin": 1e5, "fmax": 2e10},
            driver_states={},
            aggressors=[],
            models={},
            component_values={},
        )

        # the pair's drivers held low while every ADC line and rst switch as an 80 MHz clock
        # (HyperLynx brings in those that couple: D4's own ADC_4 and rst, 95 and 100 um away over
        # 25 mm; D1's ADC_2), with HyperLynx's stock IBIS CMOS driver and receivers
        xt = run.si(
            board,
            out / pair / "crosstalk",
            license="HyperLynx SI/PI",
            net=f"/{pair}_N",
            operation="standard",
            simulator="auto",
            corner="typical",
            probe="pin",
            stimulus_scope="global",
            bit_sequence="oscillator",
            prbs_order=7,
            repetitions=1,
            frequency=80e6,
            duty_cycle=50.0,
            initial_state="low",
            stop_s=200e-9,
            step_s=None,
            jitter={"Gaussian": 0.0, "GaussianFreq": 1e6, "Sine": 0.0, "SineFreq": 1e6, "SineInitPhase": 0.0, "Uniform": 0.0, "UniformMean": 0.0, "Distortion": 0.0},
            lossy=True,
            roughness=True,
            trapezoid=True,
            nonfunctional_pads=False,
            crosstalk=True,
            trace_coupling={"enabled": True, "method": "geometric", "threshold": 0.001, "max_distance": 0.5e-3, "min_segment": 0.0127, "horizontal_neighbours": 1, "vertical_neighbours": 1, "nonparallel": False, "self": True},
            area_fill_coupling={"enabled": True, "grid": 0.001016, "search_distance": 0.001016},
            sparameter_coupling={"connector": False, "connector_threshold": -20.0, "package": False, "package_threshold": -20.0, "em": False, "em_threshold": -20.0, "fmin": 1e5, "fmax": 2e10},
            driver_states={f"V{k}.101": "low", f"V{k}.102": "low"},
            aggressors=[*adc, rst],
            models={},
            component_values={},
        )
        eyes.append(real)
        xts.append(xt)
        plots.plot_si([real, xt], out, at="VTX2", skip_ui=4, centre_window=0.05, edge_levels=(0.2, 0.8), settle=0.1, name=pair)

    # CLK and CMD: from the connector (VTX2.123/124, .121/122) past the four chips' coupling
    # capacitors (C3/C4, C103/C104, C203/C204, C303/C304 on CLK; C1/C2, C101/C102, ... on CMD) to
    # their pins k.123/124, k.121/122. The HyperLynx project has no models on them: D1's SPICE
    # driver at the connector and the connector's receiver at each chip, their ports wired as on
    # D1 ("like"); and no values for the capacitors (an open): 0.2 nF each, the schematic's
    coupling_f = 0.2e-9  # F
    chips = ["V1-", "V2-", "V3-", "V4-"]  # the chips' waveforms (HyperLynx names them V(V1-123,V1-124))
    bus_eyes = []
    for name, pin in (("CLK", 123), ("CMD", 121)):
        driver = {f"VTX2.{pin}": {"like": "V1.101", "io": "output"}, f"VTX2.{pin + 1}": {"like": "V1.101", "io": "output"}}
        receivers = {f"V{k}.{pin + j}": {"like": "VTX2.101", "io": "input"} for k in (1, 2, 3, 4) for j in (0, 1)}
        coupling = {f"C{base + i}": coupling_f for base in (0, 100, 200, 300) for i in (1, 2, 3, 4)}
        # with loss, roughness, crosstalk (traces within 0.5 mm, area fills), and jitter: 100 ps
        # rms random, 300 ps at 5 MHz sine; CLK an 80 MHz clock (160 Mb/s DDR, to agree on) as
        # waveforms (HyperLynx makes no eye of a clock), CMD an eye of 160 Mb/s PRBS7
        real = run.si(
            board,
            out / name / "eye_real",
            license="HyperLynx SI/PI",
            net=f"/{name}_N",
            operation="standard" if name == "CLK" else "eye",
            simulator="auto",
            corner="typical",
            probe="pin",
            stimulus_scope="global",
            bit_sequence="oscillator" if name == "CLK" else "prbs",
            prbs_order=7,
            repetitions=4,
            frequency=80e6 if name == "CLK" else 160e6,
            duty_cycle=50.0,
            initial_state="low",
            stop_s=200e-9 if name == "CLK" else None,
            step_s=None,
            jitter={"Gaussian": 100e-12, "GaussianFreq": 1e6, "Sine": 300e-12, "SineFreq": 5e6, "SineInitPhase": 0.0, "Uniform": 0.0, "UniformMean": 0.0, "Distortion": 0.0},
            lossy=True,
            roughness=True,
            trapezoid=True,
            nonfunctional_pads=False,
            crosstalk=True,
            trace_coupling={"enabled": True, "method": "geometric", "threshold": 0.001, "max_distance": 0.5e-3, "min_segment": 0.0127, "horizontal_neighbours": 1, "vertical_neighbours": 1, "nonparallel": False, "self": True},
            area_fill_coupling={"enabled": True, "grid": 0.001016, "search_distance": 0.001016},
            sparameter_coupling={"connector": False, "connector_threshold": -20.0, "package": False, "package_threshold": -20.0, "em": False, "em_threshold": -20.0, "fmin": 1e5, "fmax": 2e10},
            driver_states={},
            aggressors=[],
            models={**driver, **receivers},
            component_values=coupling,
        )
        # each chip's differential wave at its pins (HyperLynx pairs these pins wrongly): the pin's
        # probe, else its receiver model's input node
        plots.pair_waves(real, {f"V(V{k}-{pin},V{k}-{pin + 1})": tuple([f"V(V{k}-{pin + j})", f"V(V{k}_{pin + j}-Vin_x)"] for j in (0, 1)) for k in (1, 2, 3, 4)})
        bus_eyes.append(real)
        plots.plot_si([real], out, at=chips, skip_ui=4, centre_window=0.05, edge_levels=(0.2, 0.8), settle=0.1, name=name)

    # at the receiver (VTX2; for CLK and CMD the chips): eye at least 200 mV and 0.7 UI, crosstalk
    # at most 100 mV p-p (first guesses, to agree on); eyes measured after 4 UI, height within
    # +-5 % UI of the centre, rise and fall 20-80 %; crosstalk after the first 10 % of the run
    analysis.eyes(eyes, min_height=0.2, min_width_ui=0.7, at="VTX2", skip_ui=4, centre_window=0.05, edge_levels=(0.2, 0.8), out=out / "eyes.csv")
    analysis.eyes(bus_eyes, min_height=0.2, min_width_ui=0.7, at=chips, skip_ui=4, centre_window=0.05, edge_levels=(0.2, 0.8), out=out / "eyes_clk_cmd.csv")
    analysis.crosstalk(xts, max_noise=0.1, at="VTX2", settle=0.1, out=out / "crosstalk.csv")
