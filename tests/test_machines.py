"""cheme process propagate writes a compressor's and a pump's shaft power on its energy stream
and its outlet temperature (core#411, ADR 0102), checked against hand calculations."""

import math

import pytest
import yaml
from pydantic import ValidationError

from chemeascode.domains.chemistry.thermochemistry import R
from chemeascode.domains.process.model import load, rules
from chemeascode.domains.process.propagate import run
from chemeascode.domains.process.schema import MachineEfficiency
from chemeascode.foundation.workspace import Workspace

MATERIALS = """\
schema: cheme/process/v1
kind: materials
components:
  - id: N2
    name: Nitrogen
    molar_mass: 28.014
    ideal_gas: {dHf_298: 0.0, S_298: 191.6, cp_R: [3.5]}
  - id: H2O
    name: Water
    molar_mass: 18.015
    liquid_molar_volume: 0.018069
    liquid_heat_capacity: 75.3
"""

EFFICIENCY = "{isentropic: 0.75, provenance: assumed, source: vendor curve}"


def _flowsheet(cls="Compressing", efficiency=EFFICIENCY, outlet="", p2=400.0, comp="N2"):
    flow = 2801.4 if comp == "N2" else 1801.5  # 100 kmol/h
    eff = f"\n    efficiency: {efficiency}" if efficiency else ""
    return f"""\
schema: cheme/process/v1
kind: flowsheet
feeds:
  - {{id: F, ports: [{{id: a, direction: out}}]}}
  - id: POWER
    category: utility
    utility: {{kind: electricity}}
    ports: [{{id: r, direction: out, kind: energy}}]
products:
  - {{id: P, ports: [{{id: a, direction: in}}]}}
blocks:
  - id: K
    class: {cls}{eff}
    ports:
      - {{id: in, direction: in}}
      - {{id: out, direction: out}}
      - {{id: power, direction: in, kind: energy}}
streams:
  - id: S1
    from: F.a
    to: K.in
    state:
      design:
        flow: {{value: {flow}, provenance: given}}
        composition: {{basis: mole_fraction, values: {{{comp}: 1.0}}, provenance: given}}
        temperature: {{value: 300, provenance: given}}
        pressure: {{value: 100, provenance: given}}
  - id: S2
    from: K.out
    to: P.a
    state:
      design:
        pressure: {{value: {p2}, provenance: given}}{outlet}
  - id: E1
    kind: energy
    from: POWER.r
    to: K.power
"""


def _plant(tmp_path, flowsheet):
    root = tmp_path / "plant"
    (root / "process").mkdir(parents=True)
    (root / "plant.yaml").write_text("name: machine-test\nstage: concept\nsheets: []\n")
    (root / "process/materials.yaml").write_text(MATERIALS)
    (root / "process/flowsheet.yaml").write_text(flowsheet)
    return Workspace(root)


def _run(ws, write=True):
    process, found = load(ws.root)
    assert process is not None, [f.format() for f in found]
    return run(ws, process, "design", write=write)


def _state(ws, sid):
    data = yaml.safe_load((ws.root / "process/flowsheet.yaml").read_text())
    stream = next(s for s in data["streams"] if s["id"] == sid)
    return stream.get("state", {}).get("design", {})


def _duty_findings(result):
    return [f for f in result.findings if f.rule == "cheme.process-duty"]


def test_isentropic_compression_of_nitrogen(tmp_path):
    """N2 at constant cp = 3.5 R from 300 K, 100 to 400 kPa(a), eta_s 0.75, 100 kmol/h:
    T2s = 300 x 4^(1/3.5) = 445.80 K, T2 = 300 + 145.80 / 0.75 = 494.40 K, the power 100 x
    3.5 R x 194.40 / 3600 = 157.14 kW."""
    ws = _plant(tmp_path, _flowsheet())
    result = _run(ws)
    assert not [f for f in result.findings if f.level != "info"], [
        f.format() for f in result.findings
    ]
    t2s = 300.0 * 4.0 ** (1 / 3.5)
    t2 = 300.0 + (t2s - 300.0) / 0.75
    power = 100.0 * 3.5 * R * (t2 - 300.0) / 3600.0
    assert t2 == pytest.approx(494.40, abs=0.01) and power == pytest.approx(157.14, abs=0.01)
    temperature = _state(ws, "S2")["temperature"]
    assert temperature["value"] == pytest.approx(t2, rel=1e-5)
    assert temperature["provenance"] == "calculated"
    assert temperature["source"] == "cheme process propagate: compressor K from S1"
    duty = _state(ws, "E1")["duty"]
    assert duty["value"] == pytest.approx(power, rel=1e-5)
    assert duty["provenance"] == "calculated"
    assert duty["source"] == "cheme process propagate: compressor duty K from S1"
    # written once: nothing stale, nothing left to write
    process, _ = load(ws.root)
    assert not [f for f in rules(process) if f.rule == "cheme.process-calculated-stale"]
    again = _run(ws, write=False)
    assert not [f for f in again.findings if f.rule == "cheme.process-propagate-not-filled"]
    # another efficiency makes both stale
    path = ws.root / "process/flowsheet.yaml"
    path.write_text(path.read_text().replace("isentropic: 0.75", "isentropic: 0.8"))
    process, _ = load(ws.root)
    stale = [f for f in rules(process) if f.rule == "cheme.process-calculated-stale"]
    assert {"S2", "E1"} <= {i for f in stale for i in f.ids}, [f.format() for f in stale]


def test_polytropic_compression_of_nitrogen(tmp_path):
    """Polytropic eta_p 0.8 at constant cp: T2 = T1 (P2/P1)^(R / (cp eta_p))."""
    eff = "{polytropic: 0.8, provenance: assumed, source: design rule}"
    ws = _plant(tmp_path, _flowsheet(efficiency=eff))
    _run(ws)
    t2 = 300.0 * 4.0 ** (1 / (3.5 * 0.8))
    assert _state(ws, "S2")["temperature"]["value"] == pytest.approx(t2, rel=1e-5)
    power = 100.0 * 3.5 * R * (t2 - 300.0) / 3600.0
    assert _state(ws, "E1")["duty"]["value"] == pytest.approx(power, rel=1e-5)


def test_pumping_water(tmp_path):
    """100 kmol/h of water, 100 to 1100 kPa(a), eta 0.6: P = 100 x 0.018069 x 1000 / 0.6 /
    3600 = 0.83653 kW; the outlet 0.018069 x 1000 x (1 / 0.6 - 1) / 75.3 = 0.15997 K warmer."""
    eff = "{isentropic: 0.6, provenance: assumed, source: pump curve}"
    ws = _plant(tmp_path, _flowsheet("Pumping", eff, p2=1100.0, comp="H2O"))
    _run(ws)
    assert _state(ws, "E1")["duty"]["value"] == pytest.approx(0.83653, rel=1e-4)
    assert _state(ws, "S2")["temperature"]["value"] == pytest.approx(300.15997, abs=1e-4)


def test_a_missing_efficiency_is_reported_not_defaulted(tmp_path):
    ws = _plant(tmp_path, _flowsheet(efficiency=""))
    result = _run(ws)
    (finding,) = _duty_findings(result)
    assert finding.level == "info" and finding.ids == ["K"] and finding.line
    assert "missing its efficiency" in finding.message and "efficiency" in finding.hint
    assert "temperature" not in _state(ws, "S2") and "state" not in _streams(ws)["E1"]


def test_missing_ideal_gas_data_is_reported(tmp_path):
    ws = _plant(tmp_path, _flowsheet(comp="H2O"))
    (finding,) = _duty_findings(_run(ws))
    assert "the ideal_gas data of H2O" in finding.message
    assert "temperature" not in _state(ws, "S2")


def test_a_given_outlet_temperature_is_compared_never_overwritten(tmp_path):
    outlet = "\n        temperature: {value: 450, provenance: assumed, source: hand}"
    ws = _plant(tmp_path, _flowsheet(outlet=outlet))
    result = _run(ws)
    (finding,) = [f for f in _duty_findings(result) if f.level == "warning"]
    assert "outlet S2 temperature 450 K (assumed)" in finding.message
    assert _state(ws, "S2")["temperature"]["value"] == 450
    # the power is the model's all the same
    assert _state(ws, "E1")["duty"]["value"] == pytest.approx(157.14, abs=0.01)


def test_a_given_power_is_compared(tmp_path):
    flowsheet = _flowsheet().replace(
        "to: K.power\n",
        "to: K.power\n    state: {design: {duty: {value: 120, provenance: assumed}}}\n",
    )
    ws = _plant(tmp_path, flowsheet)
    (finding,) = [f for f in _duty_findings(_run(ws)) if f.level == "warning"]
    assert "E1 duty 120 kW (assumed), the model gives 157.1" in finding.message
    assert _state(ws, "E1")["duty"]["value"] == 120


def test_efficiency_is_one_of_isentropic_or_polytropic():
    with pytest.raises(ValidationError):
        MachineEfficiency.model_validate(
            {"isentropic": 0.7, "polytropic": 0.8, "provenance": "assumed"}
        )
    with pytest.raises(ValidationError):
        MachineEfficiency.model_validate({"provenance": "assumed"})
    with pytest.raises(ValidationError):
        MachineEfficiency.model_validate({"isentropic": 1.2, "provenance": "assumed"})


def test_energy_port_on_a_compressor_with_efficiency_is_no_warning(tmp_path):
    flowsheet = _flowsheet().replace("    efficiency:", "    energy_port: power\n    efficiency:")
    ws = _plant(tmp_path, flowsheet)
    process, _ = load(ws.root)
    assert not [f for f in rules(process) if f.rule == "cheme.process-energy-port"]
    _run(ws)
    assert math.isclose(_state(ws, "E1")["duty"]["value"], 157.14, abs_tol=0.01)


def _streams(ws):
    data = yaml.safe_load((ws.root / "process/flowsheet.yaml").read_text())
    return {s["id"]: s for s in data["streams"]}
