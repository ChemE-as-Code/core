"""cheme process simulate (ADR 0106): pumps and compressors from the flowsheet's outlet pressure
and the step's efficiency, an exchanger drawn as its two sides joined by one energy stream, a
reactor whose one outlet carries both phases (and a flash after it), and user-defined compounds
DWSIM's database lacks. The translation is tested always; with CHEME_DWSIM_TESTS=1 each feature
also runs end to end in DWSIM (docker image or local install).

Hand calculations the DWSIM runs are checked against:

- pump: shaft power = V dP / eta for liquid water (incompressible);
- compressor, polytropic: T2 = T1 (P2/P1)^((k-1)/(k eta_p)) for nitrogen as an ideal gas, k = 1.4;
- exchanger: equal flows of liquid water, so both sides change by the same temperature and,
  counter-current, the temperature difference is the same along the exchanger;
- user-defined compound: n-hexane registered from chemicals' constants against DWSIM's own
  (ChemSep) n-hexane in the same flash; dehydrochlorination of 1,3-dichloro-2-propanol (neither
  it nor epichlorohydrin is in DWSIM 9.0.5's database) against chemicals' formation enthalpies.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
import yaml

from chemeascode.domains.process.model import load as load_process
from chemeascode.domains.process.simulation.run import run
from chemeascode.domains.process.simulation.translate import load, translate
from chemeascode.foundation.workspace import Workspace

dwsim_tests = pytest.mark.skipif(
    os.environ.get("CHEME_DWSIM_TESTS") != "1",
    reason="needs DWSIM (set CHEME_DWSIM_TESTS=1 with the docker image or a local install)",
)

MATERIALS = """\
schema: cheme/process/v1
kind: materials
components:
  - {id: H2O, name: Water, formula: H2O, cas: 7732-18-5, molar_mass: 18.015}
  - {id: N2, name: Nitrogen, formula: N2, cas: 7727-37-9, molar_mass: 28.014}
templates:
  - {id: water, components: [H2O]}
  - {id: nitrogen, components: [N2]}
"""

SIMULATION = """\
schema: cheme/simulation/v1
kind: simulation
property_package: Peng-Robinson (PR)
"""


def _plant(
    tmp_path: Path,
    flowsheet: str,
    simulation: str = SIMULATION,
    materials: str = MATERIALS,
    reactions: str | None = None,
) -> Workspace:
    root = tmp_path / "plant"
    (root / "process").mkdir(parents=True)
    (root / "plant.yaml").write_text("name: units-sim\nstage: concept\nsheets: []\n")
    (root / "process/materials.yaml").write_text(materials)
    (root / "process/flowsheet.yaml").write_text(flowsheet)
    (root / "process/simulation.yaml").write_text(simulation)
    if reactions is not None:
        (root / "process/reactions.yaml").write_text(reactions)
    return Workspace(root)


def _translate(ws: Workspace):
    process, found = load_process(ws.root)
    assert process is not None, found
    sim, doc, found = load(ws.root)
    assert not found, found
    return translate(process, sim, doc, "design")


def _unit(model: dict, node: str) -> dict:
    return next(u for u in model["units"] if u["id"] == node)


def _errors(translation) -> list[str]:
    return [f.message for f in translation.findings if f.level == "error"]


def _state(ws: Workspace, stream: str) -> dict:
    data = yaml.safe_load((ws.root / "process/flowsheet.yaml").read_text())
    return next(s for s in data["streams"] if s["id"] == stream).get("state", {}).get("design", {})


def _run(ws: Workspace):
    process, found = load_process(ws.root)
    assert process is not None, found
    result = run(ws, process, "design", write=True)
    errors = [f.format() for f in result.findings if f.level == "error"]
    assert not errors, errors
    return result


def _record(ws: Workspace) -> dict:
    data = json.loads((ws.root / "process/simulation-run.json").read_text())
    return data["cases"]["design"]


def _unit_row(ws: Workspace, uid: str) -> dict:
    return next(u for u in _record(ws)["units"] if u["id"] == uid)


# -- pumps and compressors ----------------------------------------------------------------------

MACHINES = """\
schema: cheme/process/v1
kind: flowsheet
units: {flow: kg/h, pressure: kPa(a)}
feeds:
  - {id: FW, ports: [{id: out, direction: out}]}
  - {id: FG, ports: [{id: out, direction: out}]}
  - {id: EL, ports: [{id: out, direction: out}]}
products:
  - {id: PW, ports: [{id: in, direction: in}]}
  - {id: PG, ports: [{id: in, direction: in}]}
blocks:
  - {id: B, class: ProcessStep, ports: []}
steps:
  - id: P1
    block: B
    class: Pumping
    efficiency: {isentropic: 0.7, provenance: assumed, source: design rule}
    ports:
      - {id: in, direction: in}
      - {id: out, direction: out}
      - {id: w, direction: in, kind: energy}
  - id: K1
    block: B
    class: Compressing
    efficiency: {polytropic: 0.8, provenance: assumed, source: design rule}
    ports:
      - {id: in, direction: in}
      - {id: out, direction: out}
streams:
  - id: S1
    from: FW.out
    to: P1.in
    template: water
    state:
      design:
        temperature: {value: 300, provenance: given}
        pressure: {value: 150, provenance: given}
        flow: {value: 3600, provenance: given}
        composition: {basis: mole_fraction, values: {H2O: 1.0}, provenance: given}
  - id: S2
    from: P1.out
    to: PW.in
    template: water
    state:
      design:
        pressure: {value: 10200, provenance: assumed}
  - id: W1
    kind: energy
    from: EL.out
    to: P1.w
  - id: G1
    from: FG.out
    to: K1.in
    template: nitrogen
    state:
      design:
        temperature: {value: 300, provenance: given}
        pressure: {value: 100, provenance: given}
        flow: {value: 1000, provenance: given}
        composition: {basis: mole_fraction, values: {N2: 1.0}, provenance: given}
  - id: G2
    from: K1.out
    to: PG.in
    template: nitrogen
    state:
      design:
        pressure: {value: 500, provenance: given}
"""


def test_pump_and_compressor_take_the_outlet_pressure_and_the_step_efficiency(tmp_path):
    t = _translate(_plant(tmp_path, MACHINES))
    assert not _errors(t), _errors(t)
    pump, compressor = _unit(t.model, "P1"), _unit(t.model, "K1")
    assert pump["spec"] == {"outlet_pressure_Pa": 10_200_000.0, "efficiency": 0.7}
    assert compressor["spec"] == {
        "outlet_pressure_Pa": 500_000.0,
        "efficiency": 0.8,
        "path": "polytropic",
    }
    defaults = [f.message for f in t.findings if f.rule == "cheme.process-sim-default"]
    assert any("P1 (pump): outlet pressure from its outlet stream S2" in m for m in defaults)
    assert any("K1 (compressor): polytropic efficiency 0.8 from the step" in m for m in defaults)
    # the power reaches the pump's energy stream
    assert t.energies["W1"] == ("P1", "duty_kW")


def test_specs_override_the_flowsheet_and_a_pump_refuses_a_polytropic_efficiency(tmp_path):
    sim = SIMULATION + (
        "specs:\n  P1:\n    pressure_increase: {value: 5000, unit: kPa, provenance: assumed}\n"
        "    efficiency: {value: 0.6, provenance: assumed}\n"
    )
    t = _translate(_plant(tmp_path / "a", MACHINES, sim))
    assert not _errors(t), _errors(t)
    assert _unit(t.model, "P1")["spec"] == {"pressure_increase_Pa": 5_000_000.0, "efficiency": 0.6}
    text = MACHINES.replace(
        "efficiency: {isentropic: 0.7, provenance: assumed, source: design rule}",
        "efficiency: {polytropic: 0.7, provenance: assumed}",
    )
    t = _translate(_plant(tmp_path / "b", text))
    assert any("a pump's is isentropic" in m for m in _errors(t)), _errors(t)
    # neither a spec nor a stream pressure: refused, the hint names both ways
    text = MACHINES.replace("        pressure: {value: 10200, provenance: assumed}\n", "")
    text = text.replace("    state:\n      design:\n  - id: W1", "  - id: W1")
    t = _translate(_plant(tmp_path / "c", text))
    found = [f for f in t.findings if f.level == "error" and "P1" in f.ids]
    assert found and "outlet stream" in found[0].hint, [f.format() for f in found]


@dwsim_tests
def test_dwsim_pump_and_polytropic_compressor(tmp_path):
    ws = _plant(tmp_path, MACHINES)
    result = _run(ws)
    s2 = _state(ws, "S2")
    assert s2["pressure"]["value"] == pytest.approx(10200, rel=1e-6)  # assumed, kept
    # pump: V dP / eta, water at 300 K (996.5 kg/m3), 1 kg/s
    power = _unit_row(ws, "P1")["results"]["duty_kW"]
    assert power == pytest.approx((10_200 - 150) / 996.5 / 0.7, rel=0.05), result.lines
    assert _state(ws, "W1")["duty"]["value"] == pytest.approx(power, rel=1e-3)
    # compressor: polytropic, ideal gas k = 1.4
    t2 = _state(ws, "G2")["temperature"]["value"]
    assert t2 == pytest.approx(300 * 5 ** (0.4 / 1.4 / 0.8), abs=4.0)


# -- an exchanger drawn as its two sides ---------------------------------------------------------

EXCHANGER = """\
schema: cheme/process/v1
kind: flowsheet
units: {flow: kg/h, pressure: kPa(a)}
feeds:
  - {id: FH, ports: [{id: out, direction: out}]}
  - {id: FC, ports: [{id: out, direction: out}]}
products:
  - {id: PH, ports: [{id: in, direction: in}]}
  - {id: PC, ports: [{id: in, direction: in}]}
blocks:
  - {id: B, class: ProcessStep, ports: []}
steps:
  - id: E1H
    block: B
    class: Cooling
    ports:
      - {id: in, direction: in}
      - {id: out, direction: out}
      - {id: q, direction: out, kind: energy}
  - id: E1C
    block: B
    class: ExchangingThermalEnergy
    ports:
      - {id: in, direction: in}
      - {id: out, direction: out}
      - {id: q, direction: in, kind: energy}
streams:
  - id: H1
    from: FH.out
    to: E1H.in
    template: water
    state:
      design:
        temperature: {value: 360, provenance: given}
        pressure: {value: 500, provenance: given}
        flow: {value: 3600, provenance: given}
        composition: {basis: mole_fraction, values: {H2O: 1.0}, provenance: given}
  - id: H2
    from: E1H.out
    to: PH.in
    template: water
  - id: C1
    from: FC.out
    to: E1C.in
    template: water
    state:
      design:
        temperature: {value: 300, provenance: given}
        pressure: {value: 500, provenance: given}
        flow: {value: 3600, provenance: given}
        composition: {basis: mole_fraction, values: {H2O: 1.0}, provenance: given}
  - id: C2
    from: E1C.out
    to: PC.in
    template: water
  - id: Q1
    kind: energy
    from: E1H.q
    to: E1C.q
"""


def _exchanger_spec(spec: str) -> str:
    return SIMULATION + "specs:\n" + spec


def test_two_sides_joined_by_an_energy_stream_are_one_heat_exchanger(tmp_path):
    sim = _exchanger_spec(
        "  E1C:\n    outlet_temperature: {value: 330, provenance: assumed}\n"
        "    pressure_drop: {value: 20, unit: kPa, provenance: assumed}\n"
    )
    t = _translate(_plant(tmp_path, EXCHANGER, sim))
    assert not _errors(t), _errors(t)
    unit = _unit(t.model, "E1H+E1C")
    assert unit["type"] == "heat_exchanger" and unit["steps"] == ["E1H", "E1C"]
    assert unit["inlets"] == ["H1", "C1"] and unit["outlets"] == ["H2", "C2"]
    assert unit["spec"] == {
        "cold_outlet_temperature_K": 330.0,
        "hot_pressure_drop_Pa": 0.0,
        "cold_pressure_drop_Pa": 20_000.0,
    }
    assert t.energies["Q1"] == ("E1H+E1C", "duty_kW")
    # the energy stream joins the sides: no DWSIM stream of its own
    assert "Q1" not in {s["id"] for s in t.model["streams"]}
    assert not {"E1H", "E1C"} & {u["id"] for u in t.model["units"]}


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        ("  E1H:\n    outlet_temperature: {value: 320, provenance: assumed}\n", "hot_outlet"),
        ("  E1C:\n    approach: {value: 10, unit: K, provenance: assumed}\n", "approach_K"),
        ("  E1H:\n    duty: {value: -100, unit: kW, provenance: assumed}\n", "duty_kW"),
        ("  E1C:\n    duty: {value: 100, unit: kW, provenance: assumed}\n", "duty_kW"),
    ],
)
def test_one_spec_on_either_side_fixes_the_exchanger(tmp_path, spec, expected):
    t = _translate(_plant(tmp_path, EXCHANGER, _exchanger_spec(spec)))
    assert not _errors(t), _errors(t)
    values = _unit(t.model, "E1H+E1C")["spec"]
    assert any(k.startswith(expected) for k in values), values
    if expected == "duty_kW":
        assert values["duty_kW"] == 100.0


def test_exchanger_sides_refuse_too_much_too_little_and_a_wrong_sign(tmp_path):
    both = _exchanger_spec(
        "  E1H:\n    outlet_temperature: {value: 320, provenance: assumed}\n"
        "  E1C:\n    approach: {value: 10, unit: K, provenance: assumed}\n"
    )
    t = _translate(_plant(tmp_path / "a", EXCHANGER, both))
    assert any("give exactly one" in m for m in _errors(t)), _errors(t)
    t = _translate(_plant(tmp_path / "b", EXCHANGER))
    assert any("nothing fixes the duty" in m for m in _errors(t)), _errors(t)
    sign = _exchanger_spec("  E1C:\n    duty: {value: -100, unit: kW, provenance: assumed}\n")
    t = _translate(_plant(tmp_path / "c", EXCHANGER, sign))
    assert any("runs against the energy stream Q1" in m for m in _errors(t)), _errors(t)
    extra = _exchanger_spec(
        "  E1C:\n    outlet_temperature: {value: 330, provenance: assumed}\n"
        "    efficiency: {value: 0.5, provenance: assumed}\n"
    )
    t = _translate(_plant(tmp_path / "d", EXCHANGER, extra))
    assert any("efficiency do not apply" in m for m in _errors(t)), _errors(t)


def test_the_flowsheet_outlet_temperature_of_one_side_fixes_it(tmp_path):
    text = EXCHANGER.replace(
        "    from: E1H.out\n    to: PH.in\n    template: water\n",
        "    from: E1H.out\n    to: PH.in\n    template: water\n    state:\n      design:\n"
        "        temperature: {value: 320, provenance: assumed}\n",
    )
    t = _translate(_plant(tmp_path, text))
    assert not _errors(t), _errors(t)
    assert _unit(t.model, "E1H+E1C")["spec"]["hot_outlet_temperature_K"] == 320.0
    assert any(
        f.rule == "cheme.process-sim-default" and "hot side's outlet temperature" in f.message
        for f in t.findings
    )


@dwsim_tests
@pytest.mark.parametrize(
    ("spec", "hot_out", "cold_out"),
    [
        ("  E1C:\n    outlet_temperature: {value: 330, provenance: assumed}\n", 330.0, 330.0),
        ("  E1C:\n    approach: {value: 10, unit: K, provenance: assumed}\n", 310.0, 350.0),
    ],
)
def test_dwsim_exchanger_drawn_as_two_sides(tmp_path, spec, hot_out, cold_out):
    ws = _plant(
        tmp_path,
        EXCHANGER,
        _exchanger_spec(spec + "    min_approach: {value: 5, unit: K, provenance: assumed}\n"),
    )
    _run(ws)
    assert _state(ws, "H2")["temperature"]["value"] == pytest.approx(hot_out, abs=0.5)
    assert _state(ws, "C2")["temperature"]["value"] == pytest.approx(cold_out, abs=0.5)
    # 1 kg/s of water cooled by 30 or 50 K, on the energy stream joining the sides; Peng-Robinson
    # overstates liquid water's heat capacity (about 4.5 rather than 4.18 kJ/(kg K))
    duty = _state(ws, "Q1")["duty"]
    assert duty["value"] == pytest.approx(4.18 * abs(360.0 - hot_out), rel=0.12)
    row = _unit_row(ws, "E1H+E1C")
    assert row["steps"] == ["E1H", "E1C"] and row["converged"] is True
    exchangers = _record(ws)["energy"]["exchangers"]
    assert exchangers[0]["id"] == "E1H+E1C" and exchangers[0]["status"] == "ok"
    assert exchangers[0]["min_approach_K"] == 5


@dwsim_tests
def test_dwsim_refuses_sides_whose_hot_side_is_colder(tmp_path):
    text = EXCHANGER.replace("value: 360, provenance: given", "value: 290, provenance: given")
    spec = _exchanger_spec("  E1C:\n    outlet_temperature: {value: 295, provenance: assumed}\n")
    ws = _plant(tmp_path, text, spec)
    process, _ = load_process(ws.root)
    result = run(ws, process, "design", write=False)
    assert any(
        f.rule == "cheme.process-sim-not-converged" and "is colder than" in f.message
        for f in result.findings
    ), [f.format() for f in result.findings]


# -- a reactor whose outlet carries both phases --------------------------------------------------

AMMONIA = """\
schema: cheme/process/v1
kind: materials
components:
  - {id: N2, name: Nitrogen, formula: N2, cas: 7727-37-9, molar_mass: 28.014}
  - {id: H2, name: Hydrogen, formula: H2, cas: 1333-74-0, molar_mass: 2.016}
  - {id: NH3, name: Ammonia, formula: NH3, cas: 7664-41-7, molar_mass: 17.031}
templates:
  - {id: syngas, components: [N2, H2, NH3]}
"""

SYNTHESIS = """\
schema: cheme/reactions/v1
kind: reactions
reactions:
  - id: SYN
    stoichiometry: {N2: -1, H2: -3, NH3: 2}
    conversion: {key: N2, value: 0.6, provenance: assumed}
"""

TWO_PHASE = """\
schema: cheme/process/v1
kind: flowsheet
units: {flow: kmol/h, pressure: kPa(a)}
feeds:
  - {id: F, ports: [{id: out, direction: out}]}
products:
  - {id: PV, ports: [{id: in, direction: in}]}
  - {id: PL, ports: [{id: in, direction: in}]}
blocks:
  - {id: B, class: ProcessStep, ports: []}
steps:
  - id: R1
    block: B
    class: ReactingChemicals
    reactions: [SYN]
    ports: [{id: in, direction: in}, {id: out, direction: out}]
  - id: V1
    block: B
    class: SeparatingByFlash
    ports: [{id: in, direction: in}, {id: vapour, direction: out}, {id: liquid, direction: out}]
streams:
  - id: S1
    from: F.out
    to: R1.in
    template: syngas
    state:
      design:
        temperature: {value: 250, provenance: given}
        pressure: {value: 15000, provenance: given}
        flow: {value: 100, provenance: given}
        composition:
          basis: mole_fraction
          values: {N2: 0.25, H2: 0.75, NH3: 0.0}
          provenance: given
  - id: S2
    from: R1.out
    to: V1.in
    template: syngas
  - id: S3
    from: V1.vapour
    to: PV.in
    template: syngas
  - id: S4
    from: V1.liquid
    to: PL.in
    template: syngas
"""


def test_one_outlet_reactor_followed_by_a_flash_translates(tmp_path):
    t = _translate(_plant(tmp_path, TWO_PHASE, materials=AMMONIA, reactions=SYNTHESIS))
    assert not _errors(t), _errors(t)
    reactor = _unit(t.model, "R1")
    assert reactor["outlets"] == ["S2"] and reactor["roles"] == ["vapor"]
    assert reactor["spec"]["mode"] == "isothermal"
    assert _unit(t.model, "V1")["outlets"] == ["S3", "S4"]


@dwsim_tests
def test_dwsim_reactor_outlet_carries_both_phases_into_the_flash(tmp_path):
    # isothermal at 250 K and 150 bar(a): most of the ammonia made condenses in the reactor
    ws = _plant(tmp_path, TWO_PHASE, materials=AMMONIA, reactions=SYNTHESIS)
    _run(ws)
    s2, s3, s4 = (_state(ws, s) for s in ("S2", "S3", "S4"))
    assert s2["temperature"]["value"] == pytest.approx(250.0, abs=0.01)
    liquid, vapour = s4["flow"]["value"], s3["flow"]["value"]
    assert liquid > 0.3 * (liquid + vapour)  # kg/h: simulate writes mass flows
    assert s4["composition"]["values"]["NH3"] > 0.9
    # the reactor's outlet is the whole effluent: the flash's two outlets add up to it
    assert liquid + vapour == pytest.approx(
        s2["flow"]["value"], rel=1e-4
    )  # values rounded on write
    record = _record(ws)
    assert not record["messages"], record["messages"]
    assert {u["id"] for u in record["units"]} == {"R1", "V1"}  # the worker's mixer is internal


TWO_OUTLETS = (
    """\
schema: cheme/process/v1
kind: flowsheet
units: {flow: kmol/h, pressure: kPa(a)}
feeds:
  - {id: F, ports: [{id: out, direction: out}]}
products:
  - {id: PV, ports: [{id: in, direction: in}]}
  - {id: PL, ports: [{id: in, direction: in}]}
blocks:
  - {id: B, class: ProcessStep, ports: []}
steps:
  - id: R1
    block: B
    class: ReactingChemicals
    reactions: [SYN]
    ports: [{id: in, direction: in}, {id: gas, direction: out}, {id: liquid, direction: out}]
streams:
"""
    + TWO_PHASE.split("streams:\n")[1].split("  - id: S2\n")[0]
    + """\
  - id: S3
    from: R1.gas
    to: PV.in
    template: syngas
  - id: S4
    from: R1.liquid
    to: PL.in
    template: syngas
"""
)


@dwsim_tests
def test_dwsim_two_outlet_reactor_takes_the_liquid_itself(tmp_path):
    ws = _plant(tmp_path, TWO_OUTLETS, materials=AMMONIA, reactions=SYNTHESIS)
    _run(ws)
    s3, s4 = _state(ws, "S3"), _state(ws, "S4")
    assert s4["composition"]["values"]["NH3"] > 0.9
    assert s3["composition"]["values"]["NH3"] < 0.1


# -- user-defined compounds ----------------------------------------------------------------------

HEXANE = """\
schema: cheme/process/v1
kind: materials
components:
  - {id: N2, name: Nitrogen, formula: N2, cas: 7727-37-9, molar_mass: 28.014}
  - {id: C6, name: n-hexane, formula: C6H14, cas: 110-54-3, molar_mass: 86.175}
templates:
  - {id: gas, components: [N2, C6]}
"""

FLASH = """\
schema: cheme/process/v1
kind: flowsheet
units: {flow: kmol/h, pressure: kPa(a)}
feeds:
  - {id: F, ports: [{id: out, direction: out}]}
products:
  - {id: PV, ports: [{id: in, direction: in}]}
  - {id: PL, ports: [{id: in, direction: in}]}
blocks:
  - {id: B, class: ProcessStep, ports: []}
steps:
  - id: V1
    block: B
    class: SeparatingByFlash
    ports: [{id: in, direction: in}, {id: vapour, direction: out}, {id: liquid, direction: out}]
streams:
  - id: S1
    from: F.out
    to: V1.in
    template: gas
    state:
      design:
        temperature: {value: 300, provenance: given}
        pressure: {value: 500, provenance: given}
        flow: {value: 100, provenance: given}
        composition: {basis: mole_fraction, values: {N2: 0.7, C6: 0.3}, provenance: given}
  - id: S2
    from: V1.vapour
    to: PV.in
    template: gas
  - id: S3
    from: V1.liquid
    to: PL.in
    template: gas
"""

USER = "simulator_compound: user-defined, "


def test_a_user_defined_compound_takes_its_constants_with_their_sources(tmp_path):
    pytest.importorskip("chemicals")
    materials = HEXANE.replace("{id: C6, ", "{id: C6, " + USER)
    t = _translate(_plant(tmp_path, FLASH, materials=materials))
    assert not _errors(t), _errors(t)
    c6 = next(c for c in t.model["compounds"] if c["id"] == "C6")
    constants = c6["user_defined"]["constants"]
    assert constants["molar_mass"] == {
        "value": 86.175,
        "unit": "kg/kmol",
        "source": "process/materials.yaml: molar_mass",
    }
    assert constants["critical_temperature"]["value"] == pytest.approx(507.6, abs=1.0)
    assert constants["critical_temperature"]["source"].startswith("chemicals: Tc ")
    assert constants["vapour_pressure"]["equation"] == "dippr101"
    assert "ideal_gas_cp" in constants and "formation_enthalpy" not in constants  # not reacting
    assert not [c for c in t.model["compounds"] if c["id"] == "N2" and "user_defined" in c]
    info = [f.message for f in t.findings if f.rule == "cheme.process-sim-user-compound"]
    assert info and "registered in DWSIM as a user-defined compound" in info[0]


def test_materials_constants_come_first_and_need_no_chemicals(tmp_path, monkeypatch):
    import chemeascode.integrations.thermo as thermo

    def unavailable(cas):
        raise ImportError("no chemicals")

    monkeypatch.setattr(thermo, "simulation_compound", unavailable)
    materials = HEXANE.replace(
        "{id: C6, ",
        "{id: C6, "
        + USER
        + "normal_boiling_point: 341.88, critical: {Tc: 507.6, Pc: 3025, omega: 0.3, "
        "provenance: given, source: Poling}, ideal_gas: {dHf_298: -166940, S_298: 388.8, "
        "cp_R: [3.4, 0.05], provenance: given, source: test}, vapour_pressure: {a: 4.00266, "
        "b: 1171.53, c: -48.784, provenance: given, source: NIST}, ",
    )
    t = _translate(_plant(tmp_path, FLASH, materials=materials))
    assert not _errors(t), _errors(t)
    constants = next(c for c in t.model["compounds"] if c["id"] == "C6")["user_defined"]
    constants = constants["constants"]
    assert constants["critical_pressure"]["value"] == 3_025_000.0
    assert constants["critical_pressure"]["source"] == (
        "process/materials.yaml: critical (given, Poling)"
    )
    assert constants["ideal_gas_cp"]["coefficients"][:2] == pytest.approx(
        [8314.462618 * 3.4, 8314.462618 * 0.05]
    )
    # NIST's log10(P/bar) = a - b/(T + c) as DWSIM's ln(P/Pa) = A - B/(T + C)
    a, b, c = constants["vapour_pressure"]["coefficients"][:3]
    assert c == -48.784
    assert a - b / (341.88 + c) == pytest.approx(
        2.302585 * (4.00266 - 1171.53 / (341.88 - 48.784)) + 11.512925, rel=1e-6
    )
    assert "chemicals" not in json.dumps(constants)


def test_user_defined_compounds_are_refused_where_they_cannot_be_registered(tmp_path, monkeypatch):
    import chemeascode.integrations.thermo as thermo

    materials = HEXANE.replace("{id: C6, ", "{id: C6, " + USER)
    monkeypatch.setattr(thermo, "simulation_compound", lambda cas: {"molar_mass": {}})
    t = _translate(_plant(tmp_path / "a", FLASH, materials=materials))
    found = [f for f in t.findings if f.rule == "cheme.process-sim-user-compound"]
    assert found and found[0].level == "error" and found[0].file == "process/materials.yaml"
    assert "lacks critical temperature" in found[0].message and found[0].line is not None
    monkeypatch.undo()
    nrtl = SIMULATION.replace("Peng-Robinson (PR)", "NRTL")
    t = _translate(_plant(tmp_path / "b", FLASH, nrtl, materials))
    assert any("without interaction parameters" in m for m in _errors(t)), _errors(t)
    named = SIMULATION + "components: {C6: N-hexane}\n"
    t = _translate(_plant(tmp_path / "c", FLASH, named, materials))
    assert any("also names the DWSIM compound" in m for m in _errors(t)), _errors(t)


@dwsim_tests
def test_dwsim_user_defined_hexane_matches_its_own(tmp_path):
    pytest.importorskip("chemicals")
    ours = _plant(
        tmp_path / "user", FLASH, materials=HEXANE.replace("{id: C6, ", "{id: C6, " + USER)
    )
    _run(ours)
    theirs = _plant(tmp_path / "database", FLASH, materials=HEXANE)
    _run(theirs)
    vapour = [_state(ws, "S2")["flow"]["value"] for ws in (ours, theirs)]
    assert vapour[0] == pytest.approx(vapour[1], rel=0.01)
    y = [_state(ws, "S2")["composition"]["values"]["C6"] for ws in (ours, theirs)]
    assert y[0] == pytest.approx(y[1], rel=0.03)
    record = _record(ours)
    assert set(record["user_compounds"]) == {"C6"}
    assert "user_compounds" not in _record(theirs)


DCP = """\
schema: cheme/process/v1
kind: materials
components:
  - {id: DCP, name: "1,3-dichloro-2-propanol", formula: C3H6Cl2O, cas: 96-23-1, molar_mass: 128.98,
     simulator_compound: user-defined}
  - {id: ECH, name: epichlorohydrin, formula: C3H5ClO, cas: 106-89-8, molar_mass: 92.52,
     simulator_compound: user-defined}
  - {id: HCL, name: hydrogen chloride, formula: HCl, cas: 7647-01-0, molar_mass: 36.461}
  - {id: N2, name: Nitrogen, formula: N2, cas: 7727-37-9, molar_mass: 28.014}
templates:
  - {id: mix, components: [DCP, ECH, HCL, N2]}
"""

DEHYDROCHLORINATION = """\
schema: cheme/reactions/v1
kind: reactions
reactions:
  - id: R
    stoichiometry: {DCP: -1, ECH: 1, HCL: 1}
    conversion: {key: DCP, value: 0.9, provenance: assumed}
"""

REACTOR = """\
schema: cheme/process/v1
kind: flowsheet
units: {flow: kmol/h, pressure: kPa(a)}
feeds:
  - {id: F, ports: [{id: out, direction: out}]}
products:
  - {id: P, ports: [{id: in, direction: in}]}
blocks:
  - {id: B, class: ProcessStep, ports: []}
steps:
  - id: R1
    block: B
    class: ReactingChemicals
    reactions: [R]
    ports: [{id: in, direction: in}, {id: out, direction: out}]
streams:
  - id: S1
    from: F.out
    to: R1.in
    template: mix
    state:
      design:
        temperature: {value: 520, provenance: given}
        pressure: {value: 100, provenance: given}
        flow: {value: 10, provenance: given}
        composition: {basis: mole_fraction, values: {DCP: 0.1, N2: 0.9}, provenance: given}
  - id: S2
    from: R1.out
    to: P.in
    template: mix
"""


def test_a_reacting_user_defined_compound_needs_its_formation_enthalpy(tmp_path):
    pytest.importorskip("chemicals")
    t = _translate(_plant(tmp_path, REACTOR, materials=DCP, reactions=DEHYDROCHLORINATION))
    assert not _errors(t), _errors(t)
    by_id = {c["id"]: c for c in t.model["compounds"]}
    dcp = by_id["DCP"]["user_defined"]["constants"]
    assert dcp["formation_enthalpy"]["value"] == pytest.approx(-318_400, rel=1e-3)
    assert dcp["vapour_pressure"]["equation"] == "antoine"
    info = next(
        f.message
        for f in t.findings
        if f.rule == "cheme.process-sim-user-compound" and "DCP" in f.ids
    )
    assert "estimated, not data: ideal gas cp" in info  # Joback


def test_the_chlorohydrins_dwsim_lacks_register_but_one_without_a_vapour_pressure(tmp_path):
    # epichlorohydrin, 2,3- and 1,3-dichloropropanol have critical constants, a normal boiling
    # point, Joback's ideal-gas Cp and an Antoine vapour pressure in chemicals and thermo;
    # 3-chloro-1,2-propanediol has no vapour pressure there, so it needs one in materials.yaml
    pytest.importorskip("chemicals")
    chlorohydrins = DCP.replace(
        "templates:",
        '  - {id: DCP23, name: "2,3-dichloro-1-propanol", formula: C3H6Cl2O, cas: 616-23-9,\n'
        "     molar_mass: 128.98, simulator_compound: user-defined}\n"
        '  - {id: MCPD, name: "3-chloro-1,2-propanediol", formula: C3H7ClO2, cas: 96-24-2,\n'
        "     molar_mass: 110.54, simulator_compound: user-defined}\n"
        "templates:",
    ).replace("[DCP, ECH, HCL, N2]", "[DCP, ECH, HCL, N2, DCP23, MCPD]")
    flowsheet = REACTOR.replace(
        "{DCP: 0.1, N2: 0.9}", "{DCP: 0.1, DCP23: 0.05, MCPD: 0.05, N2: 0.8}"
    )
    plant = _plant(tmp_path, flowsheet, materials=chlorohydrins, reactions=DEHYDROCHLORINATION)
    t = _translate(plant)
    refused = [f for f in t.findings if f.level == "error"]
    assert len(refused) == 1 and refused[0].ids == ["MCPD"], [f.message for f in refused]
    assert "lacks vapour pressure" in refused[0].message
    assert refused[0].rule == "cheme.process-sim-user-compound"
    registered = {
        f.ids[0]
        for f in t.findings
        if f.rule == "cheme.process-sim-user-compound" and f.level == "info"
    }
    assert registered == {"DCP", "ECH", "DCP23"}


@dwsim_tests
def test_dwsim_reaction_of_user_defined_compounds(tmp_path):
    pytest.importorskip("chemicals")
    ws = _plant(tmp_path, REACTOR, materials=DCP, reactions=DEHYDROCHLORINATION)
    _run(ws)
    x = _state(ws, "S2")["composition"]["values"]
    assert x["ECH"] == pytest.approx(0.09 / 1.09, rel=1e-4)
    # isothermal at 520 K: the heat of reaction at 298 K from chemicals' formation enthalpies
    # (+118.1 kJ/mol), with the ideal-gas Cp from 298 to 520 K a few per cent off
    extent = 10 * 0.1 * 0.9 / 3600  # kmol/s
    duty = _unit_row(ws, "R1")["results"]["duty_kW"]
    assert duty == pytest.approx(extent * (-108_000 - 92_310 + 318_400), rel=0.1)
    record = _record(ws)
    assert set(record["user_compounds"]) == {"DCP", "ECH"}
    sources = record["user_compounds"]["ECH"]["constants"]
    assert sources["formation_enthalpy"]["source"].startswith("chemicals: Hfg")


@pytest.mark.parametrize(
    ("spec", "error"),
    [
        ("mode: adiabatic", None),
        ("mode: isothermal", "a flash takes mode: adiabatic only"),
        (
            "mode: adiabatic\n    pressure: {value: 200, unit: kPa(a), provenance: given}",
            "not adiabatic",
        ),
    ],
)
def test_a_flash_is_declared_adiabatic_without_a_temperature_or_pressure(tmp_path, spec, error):
    """A flash without temperature or pressure flashes at its inlets' enthalpy: mode:
    adiabatic says so for the energy balance; with either set it is not adiabatic (core#616)."""
    simulation = SIMULATION + f"specs:\n  V1:\n    {spec}\n"
    t = _translate(_plant(tmp_path, FLASH, simulation=simulation, materials=HEXANE))
    if error is None:
        assert not _errors(t), _errors(t)
        assert "temperature_K" not in _unit(t.model, "V1")["spec"]
    else:
        assert any(error in m for m in _errors(t)), _errors(t)


def test_quantised_polynomial_drops_fit_noise_and_is_stable():
    """ADR 0130: a term below 1e-12 of the largest term is exactly 0.0, and a relative
    perturbation of 1e-15 or a quartic of noise changes nothing."""
    from chemeascode.integrations.thermo import quantised_polynomial

    joback = [-61680.0094853712, 757.8000777148031, -0.42700003654879337, 8.080003086635018e-05]
    clean = quantised_polynomial([*joback, 0.0], 1000.0)
    assert clean[4] == 0.0
    for noise in (1.9e-20, -9.5e-21, 6.4e-21):
        assert quantised_polynomial([*joback, noise], 1000.0) == clean
    for factor in (1 + 1e-15, 1 - 1e-15):
        assert quantised_polynomial([a * factor for a in joback] + [1e-20], 1000.0) == clean
    real = [31676.35653743022, 92.65138273742119, 0.2753475641815206, -3.886578921858864e-4, 1.5e-7]
    assert all(q != 0.0 for q in quantised_polynomial(real, 1000.0))  # real terms are kept
    assert quantised_polynomial([0.0] * 5, 1000.0) == [0.0] * 5


def test_joback_compound_cp_is_platform_stable():
    pytest.importorskip("chemicals")
    pytest.importorskip("thermo")
    from chemeascode.integrations.thermo import _stated_deviation, simulation_compound

    cp = simulation_compound("108-91-8")["ideal_gas_cp"]  # cyclohexylamine, Joback
    assert cp["coefficients"][4] == 0.0
    assert cp["source"].endswith("(largest deviation below 1e-9)")
    assert _stated_deviation(2.6e-15) == _stated_deviation(4.1e-15)
    assert _stated_deviation(0.0057) == "0.0057"
    trc = simulation_compound("67-64-1")["ideal_gas_cp"]  # acetone, TRC: a real quartic
    assert trc["coefficients"][4] != 0.0 and trc["source"].endswith("(largest deviation 0.0057)")
