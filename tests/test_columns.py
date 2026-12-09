"""Chromatography and ion-exchange columns as ``column:`` steps (ADR 0083, core#450).

Two steps of the issue: a protein A capture of a monoclonal antibody (bind and elute, one
eluate cut, a CIP) and a cocarboxylase-like cation exchange that separates thiamine diphosphate
(ThDP) from thiamine monophosphate (TMP) in two cuts of one elution, the resin regenerated with
HCl. Every expected value is a hand calculation from the closed forms of
:mod:`chemeascode.domains.process.columns`, not a value computed with the code.

The inputs are ASSUMED test values. The protein A figures are of the order a platform process
states (binding capacity 30-50 g/L at a few minutes' residence time, 5 CV buffers, load to
80 % of the capacity, 20 cm beds at 300 cm/h; Shukla, Hubbard, Tressel, Guhan and Low,
"Downstream processing of monoclonal antibodies - application of platform approaches",
J. Chromatogr. B 848 (2007) 28-39), not values taken from it; the ion-exchange figures are
illustrative only.

mAb capture, 200 kg/h of harvest with 0.3 wt% mAb (0.6 kg/h), capacity 35 g/L x 0.8:
B = 600 / 28 = 21.428571 L of bed per h of flows; the load 200 kg/h / 1000 kg/m3 = 0.2 m3/h,
9.3333 CV; phases of n CV: n B / 1000 m3/h; times n x 20 cm / u.
"""

from __future__ import annotations

import json
import math

import pytest
import yaml
from pydantic import ValidationError
from typer.testing import CliRunner

from chemeascode.domains.process.columns import ColumnError, column_report, report_text, solve
from chemeascode.domains.process.model import balances, load, rules
from chemeascode.domains.process.propagate import run
from chemeascode.domains.process.recipe import recipe_report
from chemeascode.domains.process.schema import ChromatographyColumn
from chemeascode.foundation.workspace import Workspace

MAB_MATERIALS = """\
schema: cheme/process/v1
kind: materials
components:
  - {id: mAb, name: monoclonal antibody (IgG1), molar_mass: 148000}
  - {id: HCP, name: host cell protein (lumped)}
  - {id: H2O, name: water, formula: H2O, molar_mass: 18.015}
  - {id: NaCl, name: sodium chloride, formula: NaCl, molar_mass: 58.44}
  - {id: Tris, name: tris(hydroxymethyl)aminomethane, formula: C4H11NO3, molar_mass: 121.14}
  - {id: AcOH, name: acetic acid, formula: C2H4O2, molar_mass: 60.05}
  - {id: NaOH, name: sodium hydroxide, formula: NaOH, molar_mass: 40.00}
"""

EQ = "{H2O: 0.9888, Tris: 0.0024, NaCl: 0.0088}"  # 20 mM Tris, 150 mM NaCl
MAB_FLOWSHEET = f"""\
schema: cheme/process/v1
kind: flowsheet
units: {{temperature: K, pressure: kPa(a), flow: kg/h, duty: kW}}
feeds:
  - {{id: HCCF, ports: [{{id: out, direction: out}}]}}
  - {{id: EQB, ports: [{{id: out, direction: out}}]}}
  - {{id: ELB, ports: [{{id: out, direction: out}}]}}
  - {{id: CIPS, ports: [{{id: out, direction: out}}]}}
products:
  - {{id: ELUATE, ports: [{{id: in, direction: in}}]}}
  - {{id: FT, ports: [{{id: in, direction: in}}]}}
  - {{id: WASTE, ports: [{{id: in, direction: in}}]}}
blocks:
  - id: PUR
    ports:
      - {{id: load, direction: in}}
      - {{id: eq, direction: in}}
      - {{id: el, direction: in}}
      - {{id: cip, direction: in}}
      - {{id: eluate, direction: out}}
      - {{id: ft, direction: out}}
      - {{id: waste, direction: out}}
steps:
  - id: CAPTURE
    block: PUR
    class: Adsorbing
    ports:
      - {{id: load, direction: in, delegates: load}}
      - {{id: eq, direction: in, delegates: eq}}
      - {{id: el, direction: in, delegates: el}}
      - {{id: cip, direction: in, delegates: cip}}
      - {{id: eluate, direction: out, delegates: eluate}}
      - {{id: ft, direction: out, delegates: ft}}
      - {{id: waste, direction: out, delegates: waste}}
    column:
      capacity: {{component: mAb, value: 35, residence_time: 4, provenance: assumed,
                  source: "ASSUMED test value"}}
      load_ratio: 0.8
      cycles: 3
      bed_height: 20
      velocity: 300
      resin: {{name: protein A agarose, lifetime: 200, bulk_density: 0.3, provenance: assumed,
              source: "ASSUMED test value"}}
      phases:
        - {{id: equilibrate, kind: equilibrate, inlet: eq, outlet: waste, volumes: 5,
            composition: {EQ}, density: 1005}}
        - {{id: load, kind: load, inlet: load, outlet: ft, density: 1000}}
        - {{id: wash, kind: wash, inlet: eq, outlet: ft, volumes: 5, composition: {EQ},
            density: 1005}}
        - id: elute
          kind: elute
          inlet: el
          outlet: waste
          volumes: 5
          composition: {{H2O: 0.997, AcOH: 0.003}}
          density: 1000
          cuts: [{{outlet: eluate, start: 1, end: 3, yields: {{mAb: 0.95, HCP: 0.02}}}}]
        - {{id: cip, kind: cip, inlet: cip, outlet: waste, volumes: 3, velocity: 150,
            composition: {{H2O: 0.98, NaOH: 0.02}}, density: 1020, yields: {{HCP: 0.03}}}}
      provenance: assumed
      source: "ASSUMED test values (Shukla et al. 2007 for the order of magnitude)"
streams:
  - id: S1
    from: HCCF.out
    to: CAPTURE.load
    state:
      design:
        flow: {{value: 200, provenance: given, source: test}}
        composition: {{basis: mass_fraction, values: {{mAb: 0.003, HCP: 0.001, H2O: 0.996}},
                      provenance: given, source: test}}
  - id: S2
    from: EQB.out
    to: CAPTURE.eq
  - id: S3
    from: ELB.out
    to: CAPTURE.el
  - id: S4
    from: CIPS.out
    to: CAPTURE.cip
  - id: S5
    from: CAPTURE.eluate
    to: ELUATE.in
  - id: S6
    from: CAPTURE.ft
    to: FT.in
  - id: S7
    from: CAPTURE.waste
    to: WASTE.in
"""


def _h(value):
    return {"value": value, "unit": "h", "provenance": "assumed"}


MAB_RECIPE = {
    "schema": "cheme/recipe/v1",
    "kind": "recipe",
    "batch_size": {"value": 2000, "unit": "kg", "stream": "S1", "provenance": "assumed"},
    "hours_per_year": {"value": 8000, "provenance": "assumed"},
    "unit_procedures": [
        {
            "id": "CAPTURE-UP",
            "unit": "CAPTURE",
            "operations": [
                {"id": "pack-check", "kind": "other", "duration": _h(0.5)},
                {"id": "cycles", "kind": "column", "from": "CAPTURE"},
            ],
        }
    ],
}

# -- hand calculation ------------------------------------------------------------------------
B = 1000 * 0.6 / (35 * 0.8)  # L of bed per h of flows
LOAD_CV = 200 / B  # 0.2 m3/h over B/1000 m3
EQ_KG = 5 * B / 1000 * 1005  # equilibrate, and the wash the same
EL_KG = 5 * B / 1000 * 1000
CIP_KG = 3 * B / 1000 * 1020
CYCLE = (5 * 20 / 300) + LOAD_CV * 20 / 300 + 5 * 20 / 300 + 5 * 20 / 300 + 3 * 20 / 150
HOURS = 2000 / 200  # of flows per batch


def _plant(tmp_path, materials, flowsheet, recipe=None, propagate=True):
    root = tmp_path / "plant"
    (root / "process").mkdir(parents=True)
    (root / "plant.yaml").write_text("name: column-test\nstage: concept\nsheets: []\n")
    (root / "process/materials.yaml").write_text(materials)
    (root / "process/flowsheet.yaml").write_text(flowsheet)
    if recipe is not None:
        (root / "process/recipe.yaml").write_text(yaml.safe_dump(recipe, sort_keys=False))
    ws = Workspace(root)
    if propagate:
        process, found = load(root)
        assert process is not None, [f.format() for f in found]
        result = run(ws, process, "design", write=True)
        assert not [f for f in result.findings if f.level != "info"], [
            f.format() for f in result.findings
        ]
    return ws


def _flows(ws):
    from chemeascode.domains.process.model import stream_flows

    process, _ = load(ws.root)
    return {s.id: stream_flows(process, s, "design").components for s in process.flowsheet.streams}


def test_the_mab_capture_fills_its_buffers_and_outlets_and_closes_the_balance(tmp_path):
    ws = _plant(tmp_path, MAB_MATERIALS, MAB_FLOWSHEET, MAB_RECIPE)
    process, found = load(ws.root)
    assert not [f.format() for f in found + rules(process) if f.level == "error"]
    flows = _flows(ws)
    # the buffers, from the bed the capacity gives
    assert sum(flows["S2"].values()) == pytest.approx(2 * EQ_KG, rel=1e-5)
    assert flows["S2"]["NaCl"] == pytest.approx(2 * EQ_KG * 0.0088, rel=1e-5)
    assert sum(flows["S3"].values()) == pytest.approx(EL_KG, rel=1e-5)
    assert flows["S4"]["NaOH"] == pytest.approx(CIP_KG * 0.02, rel=1e-5)
    # the eluate: 2 of the 5 CV of elution buffer, 95 % of the mAb, 2 % of the HCP
    assert flows["S5"]["mAb"] == pytest.approx(0.95 * 0.6, rel=1e-5)
    assert flows["S5"]["HCP"] == pytest.approx(0.02 * 0.2, rel=1e-5)
    assert flows["S5"]["AcOH"] == pytest.approx(EL_KG * 2 / 5 * 0.003, rel=1e-5)
    # the flow-through takes the rest of the load and the wash
    assert flows["S6"]["mAb"] == pytest.approx(0.05 * 0.6, rel=1e-5)
    assert flows["S6"]["HCP"] == pytest.approx(0.95 * 0.2, rel=1e-5)
    assert flows["S6"]["Tris"] == pytest.approx(EQ_KG * 0.0024, rel=1e-5)
    # the waste: equilibration, the elution's rest, the CIP with 3 % of the HCP
    assert flows["S7"]["HCP"] == pytest.approx(0.03 * 0.2, rel=1e-5)
    assert sum(flows["S7"].values()) == pytest.approx(
        EQ_KG + EL_KG * 3 / 5 + CIP_KG + 0.006, rel=1e-5
    )
    for node in ("CAPTURE", "PUR"):
        (balance,) = [b for b in balances(process, "design") if b.node == node]
        assert balance.status == "ok", balance


def test_the_report_gives_the_bed_the_times_and_the_resin_per_batch(tmp_path):
    ws = _plant(tmp_path, MAB_MATERIALS, MAB_FLOWSHEET, MAB_RECIPE)
    report = column_report(ws.root)
    assert not [f for f in report.findings if f.level != "info"], report.findings
    (unit,) = report.units
    sol = unit["solution"]
    assert sol["bed_l_h"] == pytest.approx(B, rel=1e-12)
    assert sol["load_volumes"] == pytest.approx(LOAD_CV, rel=1e-12)
    assert sol["residence_min"] == pytest.approx(4.0)
    assert sol["cycle_hours"] == pytest.approx(CYCLE, rel=1e-12)
    assert sol["step_hours"] == pytest.approx(3 * CYCLE, rel=1e-12)
    # the eluate's mAb: yield x capacity x load ratio over the cut's CV (g/L)
    assert sol["concentrations"]["eluate"] == pytest.approx(0.95 * 28 / 2, rel=1e-6)
    assert sol["resin_l_h"] == pytest.approx(B / 200, rel=1e-12)
    for name, b in sol["balance"].items():
        assert b["in"] == pytest.approx(b["out"], rel=1e-12, abs=1e-15), name
    batch = unit["per_batch"]
    bed = B * HOURS / 3
    assert batch["bed_volume_L"] == pytest.approx(bed, rel=1e-6)
    assert batch["bed_diameter_m"] == pytest.approx(math.sqrt(4 * bed / 1000 / (math.pi * 0.2)))
    assert batch["resin_L"] == pytest.approx(B * HOURS / 200, rel=1e-6)
    assert batch["resin_kg"] == pytest.approx(0.3 * B * HOURS / 200, rel=1e-6)
    assert batch["phases"]["elute"]["volume_L"] == pytest.approx(5 * B * HOURS, rel=1e-6)
    text = report_text(report)
    assert "CAPTURE" in text and "per batch" in text
    json.loads(report.to_json())


def test_the_recipe_takes_the_step_time_from_the_column(tmp_path):
    ws = _plant(tmp_path, MAB_MATERIALS, MAB_FLOWSHEET, MAB_RECIPE)
    result = recipe_report(ws.root)
    assert not [f.format() for f in result.findings if f.level == "error"]
    (unit,) = result.units
    assert unit.occupancy == pytest.approx(0.5 + 3 * CYCLE, rel=1e-9)


def test_the_cli_prints_the_columns(tmp_path, monkeypatch):
    from chemeascode.interfaces.cli import app

    ws = _plant(tmp_path, MAB_MATERIALS, MAB_FLOWSHEET, MAB_RECIPE)
    monkeypatch.chdir(ws.root)
    out = CliRunner().invoke(app, ["process", "columns"])
    assert out.exit_code == 0, out.output
    assert "CAPTURE" in out.output and "eluate" in out.output
    out = CliRunner().invoke(app, ["process", "columns", "--json"])
    assert out.exit_code == 0, out.output
    data = json.loads(out.output)
    assert data["units"][0]["solution"]["bed_l_h"] == pytest.approx(B, rel=1e-12)


def test_a_load_faster_than_the_capacity_was_measured_at_is_refused(tmp_path):
    flowsheet = MAB_FLOWSHEET.replace("velocity: 300", "velocity: 400")
    ws = _plant(tmp_path, MAB_MATERIALS, flowsheet, propagate=False)
    process, _ = load(ws.root)
    found = [f for f in rules(process) if f.rule == "cheme.process-column"]
    assert any("residence time 3 min" in f.message for f in found), found
    result = run(ws, process, "design", write=False)
    assert any("column" in f.message and "residence" in f.message for f in result.findings)
    spec = process.nodes["CAPTURE"].column
    with pytest.raises(ColumnError, match="shorter than"):
        solve(spec, {"mAb": 0.6, "H2O": 199.4})
    with pytest.raises(ColumnError, match="holds no mAb"):
        solve(spec.model_copy(update={"velocity": 300}), {"H2O": 200.0})


def test_rules_name_ports_components_and_yields(tmp_path):
    bad = (
        MAB_FLOWSHEET.replace("outlet: eluate, start", "outlet: nowhere, start")
        .replace("yields: {HCP: 0.03}", "yields: {HCP: 0.99, Gold: 0.1}")
        .replace("inlet: cip, outlet: waste", "inlet: load, outlet: waste")
    )
    ws = _plant(tmp_path, MAB_MATERIALS, bad, propagate=False)
    process, _ = load(ws.root)
    messages = [f.message for f in rules(process) if f.rule == "cheme.process-column"]
    assert any("cut outlet nowhere" in m for m in messages), messages
    assert any("undeclared component(s) ['Gold']" in m for m in messages), messages
    assert any("yields of HCP sum to 1.01" in m for m in messages), messages
    assert any("load's inlet load is also a buffer's" in m for m in messages), messages
    assert any("of no phase or cut" in m for m in messages), messages


def test_the_schema_refuses_an_incomplete_cycle():
    base = yaml.safe_load(MAB_FLOWSHEET)["steps"][0]["column"]
    ChromatographyColumn.model_validate(base)
    no_load = {**base, "phases": [p for p in base["phases"] if p["kind"] != "load"]}
    with pytest.raises(ValidationError, match="one load phase"):
        ChromatographyColumn.model_validate(no_load)
    phases = [dict(p) for p in base["phases"]]
    phases[0]["composition"] = {"H2O": 0.5}
    with pytest.raises(ValidationError, match="summing to 1"):
        ChromatographyColumn.model_validate({**base, "phases": phases})
    phases = [dict(p) for p in base["phases"]]
    phases[3] = {**phases[3], "cuts": [{"outlet": "eluate", "start": 1, "end": 6}]}
    with pytest.raises(ValidationError, match="ends after"):
        ChromatographyColumn.model_validate({**base, "phases": phases})
    phases = [dict(p) for p in base["phases"]]
    phases[1] = {**phases[1], "volumes": 10}
    with pytest.raises(ValidationError, match="the load's volume"):
        ChromatographyColumn.model_validate({**base, "phases": phases})
    with pytest.raises(ValidationError):
        ChromatographyColumn.model_validate({**base, "load_ratio": 1.2})


# -- a cocarboxylase-like cation exchange: two cuts of one elution ---------------------------

IEX_MATERIALS = """\
schema: cheme/process/v1
kind: materials
components:
  - {id: ThDP, name: thiamine diphosphate (cocarboxylase), molar_mass: 424.31}
  - {id: TMP, name: thiamine monophosphate}
  - {id: H3PO4, name: phosphoric acid, formula: H3PO4, molar_mass: 97.995}
  - {id: HCl, name: hydrogen chloride, formula: HCl, molar_mass: 36.46}
  - {id: H2O, name: water, formula: H2O, molar_mass: 18.015}
"""

IEX_FLOWSHEET = """\
schema: cheme/process/v1
kind: flowsheet
units: {temperature: K, pressure: kPa(a), flow: kg/h, duty: kW}
feeds:
  - {id: HYD, ports: [{id: out, direction: out}]}
  - {id: DIW, ports: [{id: out, direction: out}]}
  - {id: ACID, ports: [{id: out, direction: out}]}
products:
  - {id: THDP, ports: [{id: in, direction: in}]}
  - {id: TMPP, ports: [{id: in, direction: in}]}
  - {id: FT, ports: [{id: in, direction: in}]}
  - {id: WASTE, ports: [{id: in, direction: in}]}
blocks:
  - id: IEX
    class: Adsorbing
    ports:
      - {id: load, direction: in}
      - {id: water, direction: in}
      - {id: acid, direction: in}
      - {id: thdp, direction: out}
      - {id: tmp, direction: out}
      - {id: ft, direction: out}
      - {id: waste, direction: out}
    column:
      capacity: {component: ThDP, value: 40, provenance: assumed, source: "ASSUMED test value"}
      load_ratio: 0.7
      cycles: 2
      bed_height: 100
      velocity: 200
      resin: {name: strong-acid cation resin, lifetime: 500, provenance: assumed,
              source: "ASSUMED test value"}
      phases:
        - {id: equilibrate, kind: equilibrate, inlet: water, outlet: waste, volumes: 3,
           composition: {H2O: 1.0}, density: 998}
        - {id: load, kind: load, inlet: load, outlet: ft, density: 1030}
        - id: elute
          kind: elute
          inlet: water
          outlet: waste
          volumes: 8
          composition: {H2O: 1.0}
          density: 998
          cuts:
            - {outlet: thdp, start: 1, end: 4, yields: {ThDP: 0.9, TMP: 0.05}}
            - {outlet: tmp, start: 4.5, end: 8, yields: {ThDP: 0.05, TMP: 0.85}}
        - {id: regenerate, kind: regenerate, inlet: acid, outlet: waste, volumes: 2,
           composition: {H2O: 0.9643, HCl: 0.0357}, density: 1016, yields: {TMP: 0.05}}
        - {id: rinse, kind: wash, inlet: water, outlet: waste, volumes: 3,
           composition: {H2O: 1.0}, density: 998}
      provenance: assumed
      source: "illustrative cut points and yields (ASSUMED)"
streams:
  - id: S1
    from: HYD.out
    to: IEX.load
    state:
      design:
        flow: {value: 100, provenance: given, source: test}
        composition: {basis: mass_fraction, values: {ThDP: 0.02, TMP: 0.03, H3PO4: 0.01,
                      H2O: 0.94}, provenance: given, source: test}
  - id: S2
    from: DIW.out
    to: IEX.water
  - id: S3
    from: ACID.out
    to: IEX.acid
  - id: S4
    from: IEX.thdp
    to: THDP.in
  - id: S5
    from: IEX.tmp
    to: TMPP.in
  - id: S6
    from: IEX.ft
    to: FT.in
  - id: S7
    from: IEX.waste
    to: WASTE.in
"""


def test_the_cocarboxylase_exchange_separates_two_cuts_and_closes(tmp_path):
    """2 kg/h ThDP at 40 g/L x 0.7: B = 2000 / 28 = 71.428571 L/h; 14 CV of water (3 + 8 + 3),
    2 CV of 1 M HCl; cut 1 takes 3 of the 8 elution CV, cut 2 3.5."""
    ws = _plant(tmp_path, IEX_MATERIALS, IEX_FLOWSHEET)
    process, found = load(ws.root)
    assert not [f.format() for f in found + rules(process) if f.level == "error"]
    flows = _flows(ws)
    b = 2000 / 28
    water = 14 * b / 1000 * 998
    assert sum(flows["S2"].values()) == pytest.approx(water, rel=1e-5)
    assert flows["S3"]["HCl"] == pytest.approx(2 * b / 1000 * 1016 * 0.0357, rel=1e-5)
    assert flows["S4"]["ThDP"] == pytest.approx(0.9 * 2.0, rel=1e-5)
    assert flows["S4"]["TMP"] == pytest.approx(0.05 * 3.0, rel=1e-5)
    assert flows["S4"]["H2O"] == pytest.approx(3 * b / 1000 * 998, rel=1e-5)
    assert flows["S5"]["TMP"] == pytest.approx(0.85 * 3.0, rel=1e-5)
    assert flows["S5"]["H2O"] == pytest.approx(3.5 * b / 1000 * 998, rel=1e-5)
    # the phosphoric acid does not bind: all of it flows through
    assert flows["S6"]["H3PO4"] == pytest.approx(1.0, rel=1e-5)
    assert flows["S6"]["ThDP"] == pytest.approx(0.05 * 2.0, rel=1e-5)
    assert flows["S7"]["TMP"] == pytest.approx(0.05 * 3.0, rel=1e-5)
    (balance,) = [x for x in balances(process, "design") if x.node == "IEX"]
    assert balance.status == "ok", balance
    report = column_report(ws.root)
    (unit,) = report.units
    # no recipe: per hour only, said so; no bulk density: the resin in L only
    assert unit["per_batch"] is None
    assert any(f.rule == "cheme.process-column-batch" for f in report.findings)
    assert unit["solution"]["resin_kg_h"] is None
    assert unit["solution"]["resin_l_h"] == pytest.approx(b / 500)
    # ThDP in its cut: 0.9 x 28 g/L over 3 CV
    assert unit["solution"]["concentrations"]["thdp"] == pytest.approx(0.9 * 28 / 3, rel=1e-6)


# -- the LCA: the resin as a consumable of the column ------------------------------------------


def test_the_resin_is_an_lca_consumable_of_the_column(tmp_path):
    from chemeascode.domains.assessment.lca.report import lca_report
    from chemeascode.domains.assessment.lca.schemas import Consumable

    ws = _plant(tmp_path, MAB_MATERIALS, MAB_FLOWSHEET, MAB_RECIPE)
    factor = {"status": "ASSUMED", "source": "test", "year": 2025}
    factors = {
        "schema": "cheme/lca/v1",
        "kind": "lca_factors",
        "categories": [{"id": "gwp", "unit": "kg CO2-eq"}],
        "factors": [
            {"id": "f", "unit": "kg", "values": {"gwp": 1.0}, **factor},
            {"id": "resin", "unit": "kg", "values": {"gwp": 100.0}, **factor},
            {"id": "incineration", "unit": "kg", "values": {"gwp": 2.0}, **factor},
        ],
    }
    flows = [
        {"key": f"feed:{t}", "factor": "f", "source": "test"}
        for t in ("HCCF", "EQB", "ELB", "CIPS")
    ] + [{"key": f"product:{t}", "free": True, "source": "test"} for t in ("FT", "WASTE")]
    scope = {
        "schema": "cheme/lca/v1",
        "kind": "lca",
        "functional_unit": {"product": "ELUATE", "amount": 1, "unit": "kg"},
        "allocation": {"method": "none"},
        "flows": flows,
        "operation": {"hours_per_year": 8000, "life_years": 20},
        "consumables": [
            {
                "id": "protein-a",
                "title": "Protein A resin",
                "unit": "kg",
                "column": "CAPTURE",
                "factor": "resin",
                "source": "resin (ASSUMED)",
                "disposal": {
                    "route": "incineration",
                    "factor": "incineration",
                    "source": "spent resin incinerated (ASSUMED)",
                },
            }
        ],
    }
    (ws.root / "lca").mkdir()
    (ws.root / "lca" / "factors.yaml").write_text(yaml.safe_dump(factors, sort_keys=False))
    (ws.root / "lca" / "lca.yaml").write_text(yaml.safe_dump(scope, sort_keys=False))
    report = lca_report(ws.root)
    assert report.loaded, [f.format() for f in report.findings]
    rows = {r.key: r for r in report.inventory.rows}
    eluate = sum(_flows(ws)["S5"].values())  # kg/h of the functional unit's product
    resin = 0.3 * B / 200  # kg/h of flows
    assert rows["consumable:protein-a"].quantity == pytest.approx(resin / eluate, rel=1e-5)
    assert rows["disposal:consumable.protein-a"].quantity == pytest.approx(resin / eluate, rel=1e-5)
    # cheme assess metrics counts the same resin in the PMI's consumables (review of #476)
    from chemeascode.domains.assessment.metrics import metrics_report

    metrics = metrics_report(ws.root)
    assert metrics.consumables_kg_h["protein-a"] == pytest.approx(resin, rel=1e-5)
    base = {"id": "r", "unit": "kg", "column": "CAPTURE", "factor": "resin", "source": "test"}
    with pytest.raises(ValidationError, match="column"):
        Consumable.model_validate({**base, "per_batch": 1.0})
    with pytest.raises(ValidationError, match="mass unit"):
        Consumable.model_validate({**base, "unit": "kWh"})


def test_the_model_basis_lists_the_column_as_specified(tmp_path):
    from chemeascode.domains.process.model_basis import model_bases

    ws = _plant(tmp_path, MAB_MATERIALS, MAB_FLOWSHEET, MAB_RECIPE)
    process, _ = load(ws.root)
    (unit,) = [u for u in model_bases(process) if u.id == "CAPTURE"]
    assert unit.basis == "step-yields" and not unit.predictive
    assert not unit.sourced  # assumed test values
