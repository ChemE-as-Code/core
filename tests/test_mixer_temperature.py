"""cheme process propagate writes the outlet temperature of an adiabatic mixer (core#399):
the inlets' enthalpy at the components' liquid_heat_capacity (or ideal-gas enthalpy), checked
against hand-computed balances; what it lacks is a cheme.process-mixer-temperature finding."""

import pytest
import yaml

from chemeascode.domains.process.model import load, rules
from chemeascode.domains.process.propagate import run
from chemeascode.foundation.workspace import Workspace

MATERIALS = """\
schema: cheme/process/v1
kind: materials
components:
  - {id: W, name: water, formula: H2O, molar_mass: 18.0, liquid_heat_capacity: 75.0}
  - {id: E, name: ethanol, formula: C2H6O, molar_mass: 46.0, liquid_heat_capacity: 112.5}
  - {id: X, name: no data, formula: C7H8, molar_mass: 92.0}
  - {id: A, name: gas A, formula: N2, molar_mass: 28.0,
     ideal_gas: {dHf_298: 0, S_298: 191.6, cp_R: [3.5]}}
  - {id: B, name: gas B, formula: CO2, molar_mass: 44.0,
     ideal_gas: {dHf_298: -393510, S_298: 213.8, cp_R: [5.5]}}
templates:
  - {id: liquid, components: [W, E, X]}
  - {id: gas, components: [A, B]}
"""


def _state(t, flow, values, template="liquid", phase=""):
    temperature = f"        temperature: {{value: {t}, provenance: given}}\n" if t else ""
    return (
        f"    template: {template}\n    state:\n      design:\n{temperature}"
        f"        flow: {{value: {flow}, provenance: given}}\n"
        f"        composition: {{basis: mole_fraction, values: {values}, provenance: given}}\n"
        + (f"        phase: {{value: {phase}, provenance: given}}\n" if phase else "")
    )


def _flowsheet(s1, s2, template="liquid", out="", energy=False):
    ports = "{id: a, direction: in}, {id: b, direction: in}, {id: out, direction: out}"
    if energy:
        ports += ", {id: q, direction: in, kind: energy}"
    text = """\
schema: cheme/process/v1
kind: flowsheet
units: {flow: kmol/h}
feeds:
  - {id: F1, ports: [{id: out, direction: out}]}
  - {id: F2, ports: [{id: out, direction: out}]}
"""
    if energy:
        text += (
            "  - id: LPS\n    category: utility\n    utility: {kind: steam}\n"
            "    ports: [{id: s, direction: out, kind: energy}]\n"
        )
    text += f"""\
products:
  - {{id: P, ports: [{{id: in, direction: in}}]}}
blocks:
  - id: M
    class: Mixing
    ports: [{ports}]
streams:
  - id: S1
    from: F1.out
    to: M.a
{s1}  - id: S2
    from: F2.out
    to: M.b
{s2}  - id: S3
    from: M.out
    to: P.in
    template: {template}
{out}"""
    if energy:
        text += "  - {id: Q1, kind: energy, from: LPS.s, to: M.q}\n"
    return text


def _plant(tmp_path, flowsheet):
    root = tmp_path / "plant"
    (root / "process").mkdir(parents=True)
    (root / "plant.yaml").write_text("name: mixer-test\nstage: concept\nsheets: []\n")
    (root / "process/materials.yaml").write_text(MATERIALS)
    (root / "process/flowsheet.yaml").write_text(flowsheet)
    return Workspace(root)


def _run(tmp_path, flowsheet, write=True):
    ws = _plant(tmp_path, flowsheet)
    process, found = load(ws.root)
    assert process is not None, [f.format() for f in found]
    result = run(ws, process, "design", write=write)
    data = yaml.safe_load((ws.root / "process/flowsheet.yaml").read_text())
    state = next(s for s in data["streams"] if s["id"] == "S3").get("state", {}).get("design", {})
    mixer = [f for f in result.findings if f.rule == "cheme.process-mixer-temperature"]
    return ws, state, mixer


def test_two_water_streams_mix_to_their_flow_weighted_temperature(tmp_path):
    """1 kmol/h at 300 K and 3 kmol/h at 340 K, one heat capacity: (300 + 3 x 340) / 4 = 330 K."""
    flowsheet = _flowsheet(_state(300, 1, "{W: 1.0}"), _state(340, 3, "{W: 1.0}"))
    ws, state, mixer = _run(tmp_path, flowsheet)
    assert not mixer
    t = state["temperature"]
    assert t["value"] == pytest.approx(330.0, abs=1e-6)
    assert t["provenance"] == "calculated"
    assert t["source"] == "cheme process propagate: mixer M from S1 S2"
    # written once, then current: nothing stale, nothing more to fill
    process, _ = load(ws.root)
    assert not [f for f in rules(process) if f.rule == "cheme.process-calculated-stale"]
    again = run(ws, process, "design", write=False)
    assert not [f for f in again.findings if f.rule == "cheme.process-propagate-not-filled"]
    # a warmer inlet makes it stale
    path = ws.root / "process/flowsheet.yaml"
    path.write_text(path.read_text().replace("value: 340", "value: 350", 1))
    process, _ = load(ws.root)
    stale = [f for f in rules(process) if f.rule == "cheme.process-calculated-stale"]
    assert any("S3" in f.ids for f in stale), [f.format() for f in stale]


def test_water_and_ethanol_mix_at_their_heat_capacities(tmp_path):
    """2 kmol/h water (75 kJ/kmol/K) at 290 K and 1 kmol/h ethanol (112.5) at 350 K:
    T = (150 x 290 + 112.5 x 350) / 262.5 = 315.714 K."""
    flowsheet = _flowsheet(_state(290, 2, "{W: 1.0}"), _state(350, 1, "{E: 1.0}"))
    _, state, mixer = _run(tmp_path, flowsheet)
    assert not mixer
    assert state["temperature"]["value"] == pytest.approx(82875.0 / 262.5, rel=1e-6)


def test_ideal_gases_mix_on_their_ideal_gas_enthalpy(tmp_path):
    """1 kmol/h gas A (cp 3.5 R) at 300 K and 1 kmol/h gas B (cp 5.5 R) at 500 K, both vapour:
    T = (3.5 x 300 + 5.5 x 500) / 9 = 422.222 K."""
    flowsheet = _flowsheet(
        _state(300, 1, "{A: 1.0}", "gas", "vapor"),
        _state(500, 1, "{B: 1.0}", "gas", "vapor"),
        template="gas",
    )
    _, state, mixer = _run(tmp_path, flowsheet)
    assert not mixer
    assert state["temperature"]["value"] == pytest.approx(3800.0 / 9.0, rel=1e-6)


def test_inlets_at_one_temperature_need_no_heat_capacity(tmp_path):
    flowsheet = _flowsheet(_state(320, 1, "{X: 1.0}"), _state(320, 2, "{W: 1.0}"))
    _, state, mixer = _run(tmp_path, flowsheet)
    assert not mixer and state["temperature"]["value"] == pytest.approx(320.0)


def test_a_missing_heat_capacity_is_a_finding_and_nothing_is_written(tmp_path):
    flowsheet = _flowsheet(_state(300, 1, "{X: 1.0}"), _state(340, 1, "{W: 1.0}"))
    _, state, mixer = _run(tmp_path, flowsheet)
    assert "temperature" not in state
    (finding,) = mixer
    assert finding.level == "info" and finding.file == "process/flowsheet.yaml"
    assert finding.line and finding.hint and finding.ids == ["M"]
    assert "liquid_heat_capacity (or ideal_gas data) of X" in finding.message


def test_a_vapour_into_a_liquid_has_no_latent_heat(tmp_path):
    """Water vapour mixed into liquid water: the vapour's enthalpy is the ideal-gas one (no
    ideal_gas data here: the liquid's), the outlet's the liquid's; without a latent heat the
    balance would be wrong, so nothing is written."""
    flowsheet = _flowsheet(
        _state(400, 1, "{W: 1.0}", phase="vapor"),
        _state(300, 3, "{W: 1.0}", phase="liquid"),
    )
    _, state, mixer = _run(tmp_path, flowsheet)
    assert "temperature" not in state
    (finding,) = mixer
    assert "the latent heat of W" in finding.message


def test_a_partly_known_set_of_inlet_temperatures_is_reported_none_is_not(tmp_path):
    flowsheet = _flowsheet(_state(300, 1, "{W: 1.0}"), _state(None, 1, "{W: 1.0}"))
    _, state, mixer = _run(tmp_path / "a", flowsheet)
    assert "temperature" not in state
    (finding,) = mixer
    assert "the temperature of inlet(s) S2" in finding.message
    flowsheet = _flowsheet(_state(None, 1, "{W: 1.0}"), _state(None, 1, "{W: 1.0}"))
    _, state, mixer = _run(tmp_path / "b", flowsheet)
    assert "temperature" not in state and not mixer


def test_a_given_outlet_temperature_or_an_energy_stream_is_left_alone(tmp_path):
    given = "    state:\n      design:\n        temperature: {value: 310, provenance: assumed}\n"
    s1, s2 = _state(300, 1, "{W: 1.0}"), _state(340, 3, "{W: 1.0}")
    _, state, mixer = _run(tmp_path / "a", _flowsheet(s1, s2, out=given))
    assert state["temperature"]["value"] == 310 and not mixer
    # a mixer with heat is not adiabatic: nothing written, nothing said
    _, state, mixer = _run(tmp_path / "b", _flowsheet(s1, s2, energy=True))
    assert "temperature" not in state and not mixer


LOOP = """\
schema: cheme/process/v1
kind: flowsheet
units: {flow: kmol/h}
tears:
  - stream: S6
feeds:
  - {id: F1, ports: [{id: out, direction: out}]}
products:
  - {id: P, ports: [{id: in, direction: in}]}
blocks:
  - id: M
    class: Mixing
    ports: [{id: a, direction: in}, {id: b, direction: in}, {id: out, direction: out}]
  - id: E
    class: CLASS
    ports: [{id: in, direction: in}, {id: out, direction: out}]
  - id: X
    class: SplittingMaterial
    split: {recycle: 0.5}
    ports: [{id: in, direction: in}, {id: recycle, direction: out}, {id: product, direction: out}]
  - id: V
    class: TransportingMaterial
    ports: [{id: in, direction: in}, {id: out, direction: out}]
streams:
  - id: S1
    from: F1.out
    to: M.a
FEED  - id: S3
    from: M.out
    to: E.in
    template: liquid
MIXED  - id: S4
    from: E.out
    to: X.in
    template: liquid
COOLED  - id: S5
    from: X.recycle
    to: V.in
    template: liquid
  - id: S6
    from: V.out
    to: M.b
    template: liquid
  - id: S7
    from: X.product
    to: P.in
    template: liquid
"""


def _assumed(kelvin):
    if kelvin is None:
        return ""
    return (
        "    state:\n      design:\n"
        f"        temperature: {{value: {kelvin}, provenance: assumed}}\n"
    )


def _loop(tmp_path, cls="Cooling", cooled=None, mixed=None):
    """Feed 1 kmol/h water at 300 K, mixed with the recycle (M), through E (*cls*, its outlet
    at *cooled* K when given; the mixer's at *mixed*), half split back (X) through a pipe (V);
    torn at S6."""
    text = (
        LOOP.replace("CLASS", cls)
        .replace("FEED", _state(300, 1, "{W: 1.0}"))
        .replace("COOLED", _assumed(cooled))
        .replace("MIXED", _assumed(mixed))
    )
    ws = _plant(tmp_path, text)
    process, found = load(ws.root)
    assert process is not None, [f.format() for f in found]
    result = run(ws, process, "design", write=True)
    data = yaml.safe_load((ws.root / "process/flowsheet.yaml").read_text())
    states = {s["id"]: s.get("state", {}).get("design", {}) for s in data["streams"]}
    mixer = [f for f in result.findings if f.rule == "cheme.process-mixer-temperature"]
    return ws, states, mixer


def test_a_splitter_and_a_pipe_carry_the_temperature_round_a_recycle(tmp_path):
    """The cooled 290 K reaches the mixer through the splitter and the pipe; the recycle is
    the feed's 1 kmol/h, so the mixer gives (300 + 290) / 2 = 295 K."""
    ws, states, mixer = _loop(tmp_path, cooled=290)
    assert not mixer
    for sid, source in (("S5", "splitter X from S4"), ("S7", "splitter X from S4")):
        t = states[sid]["temperature"]
        assert t["value"] == 290 and t["provenance"] == "calculated"
        assert t["source"] == f"cheme process propagate: {source}" and t["fingerprint"]
    assert states["S6"]["temperature"]["value"] == 290
    assert states["S3"]["temperature"]["value"] == pytest.approx(295.0, abs=1e-4)
    assert states["S3"]["flow"]["value"] == pytest.approx(36.0, rel=1e-5)  # 2 kmol/h water
    # written once, then current; a colder outlet makes the carried values stale
    process, _ = load(ws.root)
    assert not [f for f in rules(process) if f.rule == "cheme.process-calculated-stale"]
    again = run(ws, process, "design", write=False)
    assert not [f for f in again.findings if f.rule == "cheme.process-propagate-not-filled"]
    path = ws.root / "process/flowsheet.yaml"
    path.write_text(path.read_text().replace("value: 290", "value: 280", 1))
    process, _ = load(ws.root)
    stale = {i for f in rules(process) if f.rule == "cheme.process-calculated-stale" for i in f.ids}
    assert {"S5", "S6", "S7"} <= stale


def test_an_adiabatic_loop_is_not_iterated_on_temperature(tmp_path):
    """Nothing in the loop sets a temperature: the mixer's needs the recycle's, which would be
    its own; nothing is written, and the mixer says what it lacks."""
    _, states, mixer = _loop(tmp_path, cooled=None)
    assert all("temperature" not in states[s] for s in ("S3", "S4", "S5", "S6", "S7"))
    (finding,) = mixer
    assert "the temperature of inlet(s) S6" in finding.message


@pytest.mark.parametrize(
    "cls", ["Cooling", "Compressing", "ExchangingThermalEnergy", "RegulatingFlow", "LimitingFlow"]
)
def test_a_step_that_changes_temperature_carries_none(tmp_path, cls):
    """The mixer's assumed outlet temperature does not pass a cooler, a compressor (no
    efficiency), an exchanger or a valve (isenthalpic: a gas cools, a liquid may flash)."""
    states = _loop(tmp_path, cls=cls, mixed=305)[1]
    assert states["S3"]["temperature"]["value"] == 305
    assert "temperature" not in states["S4"]


@pytest.mark.parametrize("cls", ["Filtering", "TransportingMaterial"])
def test_an_isothermal_step_carries_the_temperature(tmp_path, cls):
    """A filter or a pipe: the mixer's assumed 305 K passes it, the splitter and the pipe
    round to the mixer's recycle inlet."""
    _, states, mixer = _loop(tmp_path, cls=cls, mixed=305)
    assert not mixer
    assert states["S3"]["temperature"]["value"] == 305
    t = states["S4"]["temperature"]
    assert t["value"] == 305 and t["source"] == "cheme process propagate: pass-through E from S3"
    assert states["S6"]["temperature"]["value"] == 305


def test_no_temperature_to_an_outlet_of_another_phase(tmp_path):
    """A pipe whose outlet is said to be vapour (it flashes): the liquid's temperature
    is not carried."""
    flowsheet = (
        """\
schema: cheme/process/v1
kind: flowsheet
units: {flow: kmol/h}
feeds:
  - {id: F1, ports: [{id: out, direction: out}]}
products:
  - {id: P, ports: [{id: in, direction: in}]}
blocks:
  - id: V
    class: TransportingMaterial
    ports: [{id: in, direction: in}, {id: out, direction: out}]
streams:
  - id: S1
    from: F1.out
    to: V.in
"""
        + _state(300, 1, "{W: 1.0}", phase="liquid")
        + """\
  - id: S3
    from: V.out
    to: P.in
    template: liquid
    state:
      design:
        phase: {value: vapor, provenance: assumed}
"""
    )
    _, state, _ = _run(tmp_path, flowsheet)
    assert "temperature" not in state and state["flow"]["value"] == 1.0
