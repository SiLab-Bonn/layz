# iVTX RDL ladder (obelix1 chips on the Uni Bonn RDL, Andreas Ulm): the full flow, from the
# GDS's design rules and connectivity to SI and power.
#
#   layz --run designs/ivtx_rdl/flow.py             (the HyperLynx steps: on juno or jupiter)
#
# The steps run in this file's order. setup copies the inputs and says where the run goes; each
# step after it names everything it uses itself (its paths, pins, models, every setting:
# layz.drc.run, layz.lvs.run, layz.hyperlynx.run document them), runs, checks the results against
# its limits and plots them, in results/<step>/ beside this file.

import json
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
    """The inputs: Andreas' latest layout and schematic (copied from /users/aulm/ivtx/RDL/files), the RDL's
    stack (here), his HyperLynx project and models next to the board HyperLynx simulates; HyperLynx's
    writable overlay."""
    results = Path(__file__).resolve().parent / "results"  # beside this file, a folder per step

    # Andreas' latest layout and schematic, copied in from his folder on every run
    andreas = Path("/users/aulm/ivtx/RDL/files")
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
    shutil.copy2("/users/aulm/iVTX_transmisstion_line/fast_drv.sp", board_folder / "fast_drv.sp")  # what his project names
    hyperlynx.prepare()

    # the RDL's stack, top to bottom (asiclab tech/uni-bonn-rdl, polyimide 6 um): TopPad 8/0 on
    # the P3 openings, M3 6/0, M2 3/0 (aluminium), the chip's pads 68/0; vias 7/0 (TopPad-M3), 4/0
    # (V2, M3-M2), 2/0 (V1, M2 onto the chip pads). M1 (1/0) isn't drawn: P1 and the M1 level make
    # the 7 um between M2 and the pads. To confirm: polyimide er 3.3, TopPad's 0.5 um. Written to
    # setup/stack.json for the steps after this one
    stack = {
        "name": "Uni Bonn RDL, M2 + M3 (obelix1)",
        "outline": "70/0",
        "halo_um": 200,
        "layer": [
            {"name": "TopPad", "type": "copper", "material": "Aluminium", "thickness_um": 0.5, "gds": "8/0", "pads": True, "zones": False},
            {"name": "P3", "type": "dielectric", "thickness_um": 5.0, "er": 3.3, "material": "Polyimide"},
            {"name": "M3", "type": "copper", "material": "Aluminium", "thickness_um": 6.0, "gds": "6/0"},
            {"name": "P2+P2.5", "type": "dielectric", "thickness_um": 12.0, "er": 3.3, "material": "Polyimide"},
            {"name": "M2", "type": "copper", "material": "Aluminium", "thickness_um": 6.0, "gds": "3/0"},
            {"name": "P1+M1", "type": "dielectric", "thickness_um": 7.0, "er": 3.3, "material": "Polyimide"},
            {"name": "ChipPad", "type": "copper", "material": "Aluminium", "thickness_um": 1.0, "gds": "68/0", "pads": True},
        ],
        "via": [
            {"gds": "7/0", "top": "TopPad", "bottom": "M3"},
            {"gds": "4/0", "top": "M3", "bottom": "M2"},
            {"gds": "2/0", "top": "M2", "bottom": "ChipPad"},
        ],
    }
    (results / "setup" / "stack.json").write_text(json.dumps(stack, indent=1))

    return {"results": results, "layout": layout, "stack": results / "setup" / "stack.json", "schematic": schematic}


@target
def drc():
    """The layout against the Uni Bonn RDL's design rules (gdscheck, tech/uni-bonn-rdl)."""
    results = Path(__file__).resolve().parent / "results"
    layout = results / "setup" / "inputs" / "obelix1_ivtx_ladder_v2.gds"
    checked = drc_run.drc(layout, results / "drc", kit="uni-bonn-rdl", suite="main", topcell=None, tile=20000.0)
    drc_analysis.violations(checked, max_violations=0, out=checked / "violations.csv")


@target
def lvs():
    """The layout's nets, named by its labels on the pin layers (6/1, 3/1, 8/1, 68/1), against
    the schematic."""
    results = Path(__file__).resolve().parent / "results"
    inputs = results / "setup" / "inputs"
    checked = lvs_run.lvs(inputs / "obelix1_ivtx_ladder_v2.gds", results / "lvs", stack=results / "setup" / "stack.json", schematic=inputs / "obelix1_ivtx_ladder_v2.kicad_sch")
    lvs_analysis.findings(checked, out=checked / "summary.csv")


@target
def board():
    """The board for HyperLynx, its signal nets (40 um wide) as traces: BoardSim simulates
    pours as no line; supplies stay pours. Then what HyperLynx sees in it (stackup, nets and
    lengths, VRMs, modelled pins), and the pins their net's copper doesn't reach."""
    results = Path(__file__).resolve().parent / "results"
    # the source: Andreas' KiCad export (in his HyperLynx project), until the GDS has a net label
    # on every net (its labels are on 80/7, the notes layer, today; then: the GDS itself)
    source = Path("/users/aulm/HyperLynx/simulations/VTX_Obelix_1/v3.1/obelix1_ivtx_ladder_with_nets_v3.1.hyp")
    board = results / "board" / "obelix1_ivtx_ladder_with_nets_v3.1.hyp"  # the name his project goes with
    gds2hyp.hyp(source, board, stack=results / "setup" / "stack.json", refill=False, traces="auto", trace_max_width=0.08)

    # what HyperLynx sees in it: stackup, nets with their lengths, VRMs, modelled pins
    # (info/info.json); pins their net's copper doesn't reach (more than 25 um away), and copper
    # on no net
    run.info(board, results / "board" / "info", license="HyperLynx SI/PI")
    analysis.connectivity(board, tolerance_m=25e-6, nets=None, out=results / "board" / "connectivity.csv")
    return {"board": board}


@target
def power_integrity():
    """DC drop and resistances of the four chips' 3 V rails and their returns: the sources at the
    connector (VTX2), each chip a load of 3 A; per net the resistance to each pin, drop, current
    density; pin voltages, via currents; the voltage-drop and current-density maps. (PSUB and
    PWell: not yet; their sources have no reference pin.)"""
    results = Path(__file__).resolve().parent / "results"
    board = results / "board" / "obelix1_ivtx_ladder_with_nets_v3.1.hyp"
    out = results / "power_integrity"

    # sources: the connector's pins VTX2.1, 3, 5, 7 (3 V), each with its return pin VTX2.2, 4, 6, 8
    # (simple model: 0 ohm, 2 nH). Loads: each chip draws 3 A, 0.1875 A on each of its 16 supply
    # pins (1 Mohm across each), returned through its pins on its GND net (pin 44 its reference).
    # Solved with the returns; HyperLynx's report flags more than 5 % drop, 1.5e7 A/m^2 and 1 A
    # per via
    supply = run.dc(
        board,
        out / "supply",
        license="HyperLynx SI/PI",
        sources={
            "VTX2_3V_1": {"voltage": 3.0, "net": "/3V_1", "pins": ["VTX2.1"], "ref_net": "/GND1", "ref_pins": ["VTX2.2"], "model": "simple", "resistance": 0.0, "inductance": 2e-9},
            "VTX2_3V_2": {"voltage": 3.0, "net": "/3V_2", "pins": ["VTX2.3"], "ref_net": "/GND2", "ref_pins": ["VTX2.4"], "model": "simple", "resistance": 0.0, "inductance": 2e-9},
            "VTX2_3V_3": {"voltage": 3.0, "net": "/3V_3", "pins": ["VTX2.5"], "ref_net": "/GND3", "ref_pins": ["VTX2.6"], "model": "simple", "resistance": 0.0, "inductance": 2e-9},
            "VTX2_3V_4": {"voltage": 3.0, "net": "/3V_4", "pins": ["VTX2.7"], "ref_net": "/GND4", "ref_pins": ["VTX2.8"], "model": "simple", "resistance": 0.0, "inductance": 2e-9},
        },
        loads={
            "V1": {"net": "/3V_1", "currents": {"V1.1": 0.1875, "V1.4": 0.1875, "V1.7": 0.1875, "V1.10": 0.1875, "V1.13": 0.1875, "V1.18": 0.1875, "V1.21": 0.1875, "V1.24": 0.1875, "V1.27": 0.1875, "V1.30": 0.1875, "V1.31": 0.1875, "V1.34": 0.1875, "V1.37": 0.1875, "V1.40": 0.1875, "V1.43": 0.1875, "V1.46": 0.1875}, "resistance": 1e6, "ref_net": "/GND1", "ref_pin": "V1.44"},
            "V2": {"net": "/3V_2", "currents": {"V2.1": 0.1875, "V2.4": 0.1875, "V2.7": 0.1875, "V2.10": 0.1875, "V2.13": 0.1875, "V2.18": 0.1875, "V2.21": 0.1875, "V2.24": 0.1875, "V2.27": 0.1875, "V2.30": 0.1875, "V2.31": 0.1875, "V2.34": 0.1875, "V2.37": 0.1875, "V2.40": 0.1875, "V2.43": 0.1875, "V2.46": 0.1875}, "resistance": 1e6, "ref_net": "/GND2", "ref_pin": "V2.44"},
            "V3": {"net": "/3V_3", "currents": {"V3.1": 0.1875, "V3.4": 0.1875, "V3.7": 0.1875, "V3.10": 0.1875, "V3.13": 0.1875, "V3.18": 0.1875, "V3.21": 0.1875, "V3.24": 0.1875, "V3.27": 0.1875, "V3.30": 0.1875, "V3.31": 0.1875, "V3.34": 0.1875, "V3.37": 0.1875, "V3.40": 0.1875, "V3.43": 0.1875, "V3.46": 0.1875}, "resistance": 1e6, "ref_net": "/GND3", "ref_pin": "V3.44"},
            "V4": {"net": "/3V_4", "currents": {"V4.1": 0.1875, "V4.4": 0.1875, "V4.7": 0.1875, "V4.10": 0.1875, "V4.13": 0.1875, "V4.18": 0.1875, "V4.21": 0.1875, "V4.24": 0.1875, "V4.27": 0.1875, "V4.30": 0.1875, "V4.31": 0.1875, "V4.34": 0.1875, "V4.37": 0.1875, "V4.40": 0.1875, "V4.43": 0.1875, "V4.46": 0.1875}, "resistance": 1e6, "ref_net": "/GND4", "ref_pin": "V4.44"},
        },
        include_ref=True,
        max_voltage_drop=5.0,
        max_current_density=1.5e7,
        max_via_current=1.0,
    )

    # HyperLynx maps the loss of supply nets only: the returns, re-solved as the supply with the
    # currents the supply run measured as loads, give theirs
    ret = run.dc_return(supply, out / "return")

    # the setup (sources and loads); per rail the current its loads draw, drop and return rise; per
    # net the resistance source -> load pins, drop over them, current density (median, max)
    analysis.dc_config(supply, out=out / "dc_config.csv")
    analysis.dc_drop(supply, out=out / "dc_drop.csv")
    analysis.dc_table(supply, ret, out=out / "dc_table.csv")

    # the power the copper loses, per net and in all (its loads' currents times their drop or rise)
    analysis.dc_loss(supply, out=out / "dc_loss.csv")

    # current density in the copper, and the drop per mm it causes, against 15 A/mm² (the limit
    # set in HyperLynx: a PCB value; thin aluminium takes some 1000 A/mm², to agree on)
    analysis.current_density([supply, ret], max_density=1.5e7, out=out / "current_density.csv")

    # the 15 pins furthest from their source's voltage and the 15 vias carrying the most current;
    # every pin's current and voltage, and the resistance from the source to each load pin
    analysis.worst_pins([supply], count=15, out=out / "pin_voltages.csv")
    analysis.worst_vias([supply], max_current=1.0, count=15, out=out / "via_currents.csv")
    analysis.pins([supply, ret], out=out / "pins.csv")
    analysis.resistance(supply, out=out / "resistance.csv")

    # the figures: pin voltages and via currents on the board; per layer the loss, the current
    # density and the voltage drop from the source, their colours over (origin, span) as in
    # HyperLynx's PowerScope
    plots.plot_dc(supply, out, ret, drop_scale_mV=(0.0, 400.0), density_scale_A_mm2=(0.0, 850.0))  # the RDL's drops reach some 370 mV (Andreas' PCB ladder: 35 mV)


@target
def sparams():
    """4-port S-parameters of each data pair (P, N at the chip, then at the connector), and of CLK
    and CMD to chip 4 (the farthest: the other branches as stubs); insertion and return loss at
    the Nyquist frequency, 80 MHz."""
    results = Path(__file__).resolve().parent / "results"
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
    """Each data pair at 320 Mb/s 8B/10B (order 15): its TDR, eye with loss, crosstalk and jitter, and the
    crosstalk from the ADC lines and rst onto it held low; CLK's waveforms and CMD's eye at every
    chip."""
    results = Path(__file__).resolve().parent / "results"
    board = results / "board" / "obelix1_ivtx_ladder_with_nets_v3.1.hyp"
    out = results / "signal_integrity"
    library = Path(__file__).resolve().parents[2] / "tech" / "models"  # layz's drivers and receivers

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
        # the models, not the HyperLynx project's (layz's tech/models): a 3.3 V CMOS driver at the
        # chip (50 ohm, 300 ps; its input the stimulus, inverted on N), a 50 ohm termination at the
        # connector
        models = {
            f"V{k}.101": {"lib": str(library / "cmos_3v3.sp"), "device": "cmos_3v3", "model": "", "io": "output", "ports": {"Vin": "Stimulus", "Vout": f"V{k}.101", "Vcc": "", "Gnd": "Gnd"}},
            f"V{k}.102": {"lib": str(library / "cmos_3v3.sp"), "device": "cmos_3v3", "model": "", "io": "output", "ports": {"Vin": "Inverted Stimulus", "Vout": f"V{k}.102", "Vcc": "", "Gnd": "Gnd"}},
            f"VTX2.{99 + 2 * k}": {"lib": str(library / "term_50.sp"), "device": "term_50", "model": "", "io": "input", "ports": {"Vin": f"VTX2.{99 + 2 * k}", "Vcc": "", "Gnd": "Gnd"}},
            f"VTX2.{100 + 2 * k}": {"lib": str(library / "term_50.sp"), "device": "term_50", "model": "", "io": "input", "ports": {"Vin": f"VTX2.{100 + 2 * k}", "Vcc": "", "Gnd": "Gnd"}},
        }
        # eye with loss, roughness, crosstalk (traces within 0.5 mm, area fills), Andreas'
        # stimulus: 8B/10B of order 15 at 320 Mb/s (32770 bits, once: some 5 min at 25 ps steps), 1 % of a UI
        # rms random jitter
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
            bit_sequence="8b10b",
            prbs_order=15,
            repetitions=1,
            frequency=320e6,
            duty_cycle=50.0,
            initial_state="low",
            stop_s=32770 / 320e6,  # the whole sequence (HyperLynx stops after one 10-bit word otherwise)
            step_s=25e-12,  # 125 points a bit (automatic: 10 ps, some 4x slower to hand over)
            jitter={"Gaussian": 31.25e-12, "GaussianFreq": 3.2e6, "Sine": 0.0, "SineFreq": 3.2e6, "SineInitPhase": 0.0, "Uniform": 0.0, "UniformMean": 0.0, "Distortion": 0.0},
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
            models=models,
            component_values={},
            save=[f"VTX2-{99 + 2 * k},VTX2-{100 + 2 * k}"],  # the receiver's differential wave alone (some 250 MB)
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
            models=models,
            component_values={},
            save=["VTX2"],
        )
        eyes.append(real)
        xts.append(xt)
        plots.plot_si([real, xt], out, at="VTX2", skip_ui=4, centre_window=0.05, edge_levels=(0.2, 0.8), settle=0.1, name=pair)

    # CLK and CMD: from the connector (VTX2.123/124, .121/122) past the four chips' coupling
    # capacitors (C3/C4, C103/C104, C203/C204, C303/C304 on CLK; C1/C2, C101/C102, ... on CMD) to
    # their pins k.123/124, k.121/122: a 3.3 V CMOS driver at the connector and a 50 ohm
    # termination at each chip (tech/models); the HyperLynx project has no values for the capacitors (an open): 0.2 nF each, the schematic's
    coupling_f = 0.2e-9  # F
    chips = ["V1-", "V2-", "V3-", "V4-"]  # the chips' waveforms (HyperLynx names them V(V1-123,V1-124))
    bus_eyes = []
    for name, pin in (("CLK", 123), ("CMD", 121)):
        driver = {
            f"VTX2.{pin}": {"lib": str(library / "cmos_3v3.sp"), "device": "cmos_3v3", "model": "", "io": "output", "ports": {"Vin": "Stimulus", "Vout": f"VTX2.{pin}", "Vcc": "", "Gnd": "Gnd"}},
            f"VTX2.{pin + 1}": {"lib": str(library / "cmos_3v3.sp"), "device": "cmos_3v3", "model": "", "io": "output", "ports": {"Vin": "Inverted Stimulus", "Vout": f"VTX2.{pin + 1}", "Vcc": "", "Gnd": "Gnd"}},
        }
        receivers = {f"V{k}.{pin + j}": {"lib": str(library / "term_50.sp"), "device": "term_50", "model": "", "io": "input", "ports": {"Vin": f"V{k}.{pin + j}", "Vcc": "", "Gnd": "Gnd"}} for k in (1, 2, 3, 4) for j in (0, 1)}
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
            save=chips,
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
