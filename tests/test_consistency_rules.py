"""The consistency rules of ADR 0098, each on a small plant that reproduces one fault of the
platform paper's evaluation (held-out faults H01-H09, negative controls N1-N2) or one of its
reported gaps (the H-101 duty, line velocities). Expected numbers are worked by hand in the
comments."""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from chemeascode.domains.assessment.report_totals import estimate_total_findings
from chemeascode.domains.control import fail_position
from chemeascode.domains.equipment.design_checks import design_findings, material_class_of
from chemeascode.domains.piping.relief import relief_findings
from chemeascode.domains.piping.sheet_query import DrawnItem
from chemeascode.domains.piping.velocity import velocity_findings
from chemeascode.domains.process import phase_screen
from chemeascode.domains.process.delivery import delivery_findings
from chemeascode.domains.process.model import load
from chemeascode.foundation.workspace import Workspace
from chemeascode.interfaces.cli import app

from .conftest import git

runner = CliRunner()

MATERIALS = """\
schema: cheme/process/v1
kind: materials
components:
  - {id: NH3, name: Ammonia, cas: 7664-41-7, molar_mass: 17.031, normal_boiling_point: 239.82,
     critical: {Tc: 405.56, Pc: 11363.4, omega: 0.256}}
  - {id: H2O, name: Water, cas: 7732-18-5, molar_mass: 18.015, normal_boiling_point: 373.12,
     critical: {Tc: 647.096, Pc: 22064.0, omega: 0.3443}}
  - {id: N2, name: Nitrogen, cas: 7727-37-9, molar_mass: 28.0134, normal_boiling_point: 77.36,
     critical: {Tc: 126.192, Pc: 3395.8, omega: 0.0372}}
  - {id: H2, name: Hydrogen, cas: 1333-74-0, molar_mass: 2.01588, normal_boiling_point: 20.37,
     critical: {Tc: 33.145, Pc: 1296.4, omega: -0.219}}
"""


def _state(p, t, flow, comp, duty=None):
    if duty is not None:
        return {"design": {"duty": {"value": duty, "provenance": "given", "source": "basis"}}}
    return {
        "design": {
            "pressure": {"value": p, "provenance": "given", "source": "basis"},
            "temperature": {"value": t, "provenance": "given", "source": "basis"},
            "flow": {"value": flow, "provenance": "given", "source": "basis"},
            "composition": {"basis": "mole_fraction", "values": comp, "provenance": "given"},
        }
    }


def _block(node_id, tag, ins, outs):
    return {
        "id": node_id,
        "links": [{"target": "equipment", "ref": tag}],
        "ports": [{"id": p, "direction": "in"} for p in ins]
        + [{"id": p, "direction": "out"} for p in outs],
    }


#: A loop separator V-501 at 14,700 kPa(a), its liquid let down to V-502, a heater H-101 with
#: its energy stream Q9, and steam exported (STEAM).
FLOWSHEET = {
    "schema": "cheme/process/v1",
    "kind": "flowsheet",
    "title": "Consistency rules",
    "units": {"pressure": "kPa(a)", "temperature": "K", "flow": "kg/h", "duty": "kW"},
    "cases": [{"id": "design", "default": True}],
    "feeds": [
        {"id": "LOOP", "ports": [{"id": "out", "direction": "out"}]},
        {"id": "BFW", "ports": [{"id": "out", "direction": "out"}]},
    ],
    "products": [
        {"id": "NH3", "category": "product", "ports": [{"id": "in", "direction": "in"}]},
        {"id": "GAS", "category": "emission", "ports": [{"id": "in", "direction": "in"}]},
        {"id": "STEAM", "category": "by_product", "ports": [{"id": "in", "direction": "in"}]},
    ],
    "blocks": [
        _block("V501", "V-501", ["in"], ["gas", "liq"]),
        _block("V502", "V-502", ["in"], ["out"]),
        _block("H101", "H-101", ["in"], ["out", "rad"]),
    ],
    "streams": [
        {
            "id": "S48",
            "from": "LOOP.out",
            "to": "V501.in",
            "state": _state(14700, 263.15, 10000, {"NH3": 0.2, "N2": 0.2, "H2": 0.6}),
        },
        {
            "id": "S49",
            "from": "V501.gas",
            "to": "GAS.in",
            "links": [{"target": "line", "ref": "PG-1"}],
            "state": _state(14700, 263.15, 6000, {"N2": 0.25, "H2": 0.75}),
        },
        {
            "id": "S52",
            "from": "V501.liq",
            "to": "V502.in",
            "state": _state(14700, 263.15, 4000, {"NH3": 1.0}),
        },
        {
            "id": "S60",
            "from": "V502.out",
            "to": "NH3.in",
            "links": [{"target": "line", "ref": "AL-1"}],
            "state": _state(110, 240.15, 4000, {"NH3": 1.0}),
        },
        {
            "id": "S64",
            "from": "BFW.out",
            "to": "H101.in",
            "state": _state(4600, 400, 60000, {"H2O": 1.0}),
        },
        {
            "id": "S68",
            "from": "H101.out",
            "to": "STEAM.in",
            "state": _state(4600, 673.15, 60000, {"H2O": 1.0}),
        },
        {"id": "Q9", "kind": "energy", "from": "H101.rad", "to": "STEAM.in", "state": None},
    ],
}
FLOWSHEET["streams"][-1] = {
    "id": "Q9",
    "kind": "energy",
    "from": "H101.rad",
    "to": "GAS.in",
    "state": _state(None, None, None, None, duty=69829.0),
}

EQUIPMENT = """\
schema: cheme/equipment/v1
equipment:
  - {tag: V-501, type: Vessel, design_pressure_barg: 161, design_temperature_degc: 20,
     material: "low-temperature carbon steel, impact tested"}
  - {tag: V-502, type: Vessel, design_pressure_barg: 26.5, design_temperature_degc: 70,
     material: "low-temperature carbon steel, impact tested"}
  - {tag: V-701, type: Vessel, design_pressure_barg: 26.5, design_temperature_degc: 70,
     material: "low-temperature carbon steel, impact tested"}
  - {tag: H-101, type: Furnace, design_temperature_degc: 1080}
  - {tag: P-301A, type: CentrifugalPump, design_temperature_degc: 180}
  - {tag: P-301B, type: CentrifugalPump, design_temperature_degc: 180}
"""

LINES = """\
schema: cheme/lines/v1
lines:
  - {number: PG-1, from: V-501, to: flare, nominal_diameter: DN 100}
  - {number: PG-2, from: PG-1, to: flare, nominal_diameter: DN 100}
  - {number: AL-1, from: V-502, to: battery limit, nominal_diameter: DN 50}
  - {number: AL-2, from: V-501 N3, to: V-502, nominal_diameter: DN 50}
"""


def _sheet(tag, type_, operating=None, design=None, materials=None, type_specific=None):
    data = {"tag": tag, "type": type_, "operating": operating or {}}
    if design is not None:
        data["design"] = design
    if materials is not None:
        data["materials"] = materials
    if type_specific is not None:
        data["type_specific"] = type_specific
    return data


def q(value, unit, source="basis"):
    return {"value": value, "unit": unit, "source": source}


def v501(design_barg=161.0, mdmt=-25.0):
    return _sheet(
        "V-501",
        "Vessel",
        operating={
            "inlet_pressure": q(
                14700.0, "kPa(a)", "process/flowsheet.yaml stream S48 (case design)"
            ),
            "inlet_temperature": q(263.15, "K", "process/flowsheet.yaml stream S48 (case design)"),
            "case": "design",
        },
        design={
            "pressure_barg": q(design_barg, "barg"),
            "temperature_degc": q(20.0, "degC"),
            "minimum_design_metal_temperature_degc": q(mdmt, "degC"),
        },
        materials={
            "main": {
                "value": "low-temperature carbon steel, impact tested",
                "material_class": "low_temperature_carbon_steel",
            }
        },
    )


def pump(tag, pressure):
    return _sheet(
        tag,
        "CentrifugalPump",
        operating={"operating_pressure": q(pressure, "kPa(a)", "absorber pressure (D-009)")},
        type_specific={"flow_m3_h": q(800.0, "m3/h"), "shaft_power_kw": q(1539.5, "kW")},
    )


@pytest.fixture
def unit(plant: Path) -> Path:
    """The plant with the process, lists and datasheets of the faults' setting."""
    (plant / "process").mkdir(exist_ok=True)
    (plant / "process" / "materials.yaml").write_text(MATERIALS)
    (plant / "process" / "flowsheet.yaml").write_text(yaml.safe_dump(FLOWSHEET, sort_keys=False))
    (plant / "equipment" / "datasheets").mkdir(parents=True, exist_ok=True)
    (plant / "equipment" / "equipment-list.yaml").write_text(EQUIPMENT)
    (plant / "piping" / "line-list.yaml").write_text(LINES)
    write_sheet(plant, v501())
    write_sheet(plant, pump("P-301A", 3100.0))
    write_sheet(plant, pump("P-301B", 3100.0))
    return plant


def write_sheet(root: Path, data: dict) -> None:
    path = root / "equipment" / "datasheets" / f"{data['tag']}.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False))


def run_design(root: Path) -> list:
    workspace = Workspace.find(root)
    process, _ = load(root)
    return design_findings(workspace, workspace.parsed_lists(("equipment",))["equipment"], process)


def rules(findings, prefix="cheme.") -> list[str]:
    return sorted(f.rule for f in findings if f.rule.startswith(prefix))


# -- screening estimates ------------------------------------------------------------------------


def test_boiling_temperature_two_point_clapeyron_by_hand():
    process_like = yaml.safe_load(MATERIALS)["components"]
    from chemeascode.domains.process.schema import Component

    nh3 = Component.model_validate(process_like[0])
    water = Component.model_validate(process_like[1])
    # NH3: B = ln(11363.4 / 101.325) / (1/239.82 - 1/405.56) = 4.71983 / 1.70404e-3 = 2769.8 K
    # at 110 kPa(a): 1/T = 1/239.82 - ln(110/101.325) / 2769.8 = 4.16979e-3 - 2.9660e-5
    # = 4.14013e-3, T = 241.54 K (the plant's thermo value: about 241.6 K)
    assert phase_screen.boiling_temperature_k(nh3, 110.0) == pytest.approx(241.54, abs=0.02)
    # water at 200 kPa(a): B = ln(22064/101.325) / (1/373.12 - 1/647.096) = 5.38340 / 1.13469e-3
    # = 4744.4 K; 1/T = 2.68010e-3 - 0.68017 / 4744.4 = 2.53674e-3, T = 394.21 K (IAPWS 393.36)
    assert phase_screen.boiling_temperature_k(water, 200.0) == pytest.approx(394.21, abs=0.03)
    # Rackett, water at 298.15 K: Z_RA = 0.29056 - 0.08775 x 0.3443 = 0.26035; Tr = 0.46075,
    # 1 + (1 - Tr)^(2/7) = 1.83838; V = 8.314463 x 647.096 / 22064 x 0.26035^1.83838
    # = 0.243844 x 0.084334 = 0.020564 m3/kmol: 876.0 kg/m3 (true 997: Rackett is a screening)
    assert phase_screen._liquid_volume(water, 298.15) == pytest.approx(0.020564, rel=2e-3)


# -- N2, H03: design pressure and MDMT ----------------------------------------------------------


def test_n2_design_pressure_below_operating(unit: Path):
    assert rules(run_design(unit), "cheme.datasheet-design") == []
    write_sheet(unit, v501(design_barg=100.0))
    found = [f for f in run_design(unit) if f.rule == "cheme.datasheet-design-pressure"]
    # 14700 kPa(a) = (14700 - 101.325) / 100 = 145.99 barg > 100 barg
    assert len(found) == 1 and found[0].level == "error"
    assert "145.99 barg" in found[0].message and found[0].file.endswith("V-501.yaml")


def test_design_pressure_skips_vacuum_and_sided_designs(unit: Path):
    sheet = v501(design_barg=-1.0)
    write_sheet(unit, sheet)
    assert [f for f in run_design(unit) if f.rule == "cheme.datasheet-design-pressure"] == []
    sheet = v501(design_barg=100.0)
    sheet["design"]["shell_pressure_barg"] = q(161.0, "barg")
    write_sheet(unit, sheet)
    assert [f for f in run_design(unit) if f.rule == "cheme.datasheet-design-pressure"] == []


def test_h03_mdmt_above_minimum_operating(unit: Path):
    write_sheet(unit, v501(mdmt=-5.0))
    found = [f for f in run_design(unit) if f.rule == "cheme.datasheet-mdmt"]
    # -5 degC = 268.15 K > the operating 263.15 K
    assert len(found) == 1 and found[0].level == "error" and "263.15 K" in found[0].message
    write_sheet(unit, v501(mdmt=25.0))  # above the design temperature 20 degC as well
    assert len([f for f in run_design(unit) if f.rule == "cheme.datasheet-mdmt"]) == 2


# -- H02: carbon steel below -29 degC -----------------------------------------------------------


def test_material_class_of_plain_text():
    assert material_class_of("carbon steel (grade by the materials review)") == "carbon_steel"
    assert (
        material_class_of("low-temperature carbon steel, impact tested (grade by the review)")
        == "low_temperature_carbon_steel"
    )
    assert material_class_of("Killed carbon steel, impact-tested to -46 degC") == (
        "low_temperature_carbon_steel"
    )
    assert material_class_of("carbon steel with stainless cladding") is None
    assert material_class_of("austenitic stainless steel") is None


def test_h02_list_downgraded_to_carbon_steel(unit: Path):
    sheet = v501(mdmt=-50.0)
    sheet["tag"] = "V-701"
    write_sheet(unit, sheet)
    assert [f for f in run_design(unit) if f.rule == "cheme.datasheet-material-temperature"] == []
    text = (unit / "equipment" / "equipment-list.yaml").read_text()
    text = text.replace(
        "{tag: V-701, type: Vessel, design_pressure_barg: 26.5, design_temperature_degc: 70,\n"
        '     material: "low-temperature carbon steel, impact tested"}',
        "{tag: V-701, type: Vessel, design_pressure_barg: 26.5, design_temperature_degc: 70,\n"
        '     material: "carbon steel (grade by the materials review)"}',
    )
    (unit / "equipment" / "equipment-list.yaml").write_text(text)
    found = [f for f in run_design(unit) if f.rule == "cheme.datasheet-material-temperature"]
    assert [(f.file, f.level, f.ids) for f in found] == [
        ("equipment/equipment-list.yaml", "warning", ["V-701"])
    ]
    assert "MDMT -50 degC" in found[0].message
    # and the list and the datasheet now disagree on the material
    from chemeascode.domains.equipment.datasheets import check_datasheets

    workspace = Workspace.find(unit)
    mismatch = [
        f
        for f in check_datasheets(workspace, workspace.parsed_lists(("equipment",))["equipment"])
        if f.rule == "cheme.datasheet-mismatch" and "material" in f.message
    ]
    assert [f.ids for f in mismatch] == [["V-701"]]


def test_carbon_steel_class_on_the_datasheet(unit: Path):
    sheet = v501(mdmt=-46.0)
    sheet["materials"]["main"]["material_class"] = "carbon_steel"
    write_sheet(unit, sheet)
    found = [f for f in run_design(unit) if f.rule == "cheme.datasheet-material-temperature"]
    assert len(found) == 1 and found[0].file == "equipment/datasheets/V-501.yaml"


# -- N1: identical installed items --------------------------------------------------------------


def test_n1_spare_datasheets_disagree(unit: Path):
    assert [f for f in run_design(unit) if f.rule == "cheme.datasheet-spare-mismatch"] == []
    write_sheet(unit, pump("P-301A", 310.0))
    found = [f for f in run_design(unit) if f.rule == "cheme.datasheet-spare-mismatch"]
    assert len(found) == 1
    assert found[0].file == "equipment/datasheets/P-301B.yaml"
    assert "3100 kPa(a) differs from P-301A's 310 kPa(a)" in found[0].message


def test_spare_tolerance_from_checks(unit: Path):
    write_sheet(unit, pump("P-301A", 3110.0))  # 0.3 %: inside the default 1 %
    assert [f for f in run_design(unit) if f.rule == "cheme.datasheet-spare-mismatch"] == []
    checks = unit / "checks" / "checks.yaml"
    data = yaml.safe_load(checks.read_text()) or {}
    data["tolerances"] = {"spare_relative": 0.001}
    checks.write_text(yaml.safe_dump(data, sort_keys=False))
    assert len([f for f in run_design(unit) if f.rule == "cheme.datasheet-spare-mismatch"]) == 1


# -- the H-101 duty and values that name their stream ------------------------------------------


def test_duty_against_its_energy_stream(unit: Path):
    sheet = _sheet(
        "H-101",
        "Furnace",
        operating={"case": "design"},
        type_specific={
            "duty_kw": q(68616.0, "kW", "absorbed radiant duty = R-101 duty Q9"),
            "process_streams": [{"stream": "S64", "direction": "in"}, {"stream": "Q9"}],
        },
    )
    write_sheet(unit, sheet)
    found = [f for f in run_design(unit) if f.rule == "cheme.datasheet-process-mismatch"]
    # |68616 - 69829| / 69829 = 1.74 % > 1 %
    assert len(found) == 1 and "Q9" in found[0].message and "69829 kW" in found[0].message
    sheet["type_specific"]["duty_kw"]["value"] = 69829.0
    write_sheet(unit, sheet)
    assert [f for f in run_design(unit) if f.rule == "cheme.datasheet-process-mismatch"] == []


def test_value_naming_its_stream(unit: Path):
    sheet = v501()
    sheet["operating"]["inlet_pressure"]["value"] = 1470.0  # a factor of ten off S48
    write_sheet(unit, sheet)
    found = [f for f in run_design(unit) if f.rule == "cheme.datasheet-process-mismatch"]
    assert len(found) == 1 and "stream S48" in found[0].message
    assert found[0].line is not None


# -- H06: set pressure above the protected item's design pressure -----------------------------


def write_items(root: Path, set_barg: float, line: str = "PG-1") -> None:
    (root / "piping" / "special-items.yaml").write_text(
        "piping_items:\n"
        f"  - {{tag: PSV-1911, type: SpringLoadedGlobeSafetyValve, line: {line}, sheet: P-01,"
        f" set_pressure_barg: {set_barg}}}\n"
    )


def run_relief(root: Path) -> list:
    workspace = Workspace.find(root)
    parsed = workspace.parsed_lists(("equipment", "lines", "piping_items"))
    return relief_findings(workspace, parsed)


def test_h06_set_above_design_pressure(unit: Path):
    write_items(unit, 161)
    assert run_relief(unit) == []
    write_items(unit, 168.5)
    found = run_relief(unit)
    # no MAWP stated on V-501's datasheet: above the design pressure is a warning
    # (test_relief_against_a_stated_mawp gives the error)
    assert [(f.rule, f.level, f.ids, f.line) for f in found] == [
        ("cheme.relief-set-pressure", "warning", ["PSV-1911", "V-501"], 2)
    ]
    # on a line that starts at another line (a header, or the device's own outlet line): what it
    # protects is not stated, so nothing is inferred
    write_items(unit, 168.5, line="PG-2")
    assert run_relief(unit) == []
    # on a pump's discharge: the pump is the pressure source, the device protects the piping
    lines = unit / "piping" / "line-list.yaml"
    lines.write_text(
        LINES + "  - {number: AL-9, from: P-301A, to: V-502, nominal_diameter: DN 50}\n"
    )
    write_items(unit, 168.5, line="AL-9")
    assert run_relief(unit) == []


# -- H04: a level valve that fails open across a pressure break ---------------------------------


LOOPS = """\
loops:
  - id: LIC-1903
    title: Ammonia separator V-501 level
    variable: level
    measurement: [{tag: LIC-1903}]
    controller: LIC-1903
    final_elements:
      - {tag: LV-1903, kind: valve, actuator: pneumatic, fail: FAIL}
"""


def test_h04_letdown_fails_open(unit: Path, monkeypatch):
    drawn = {
        "LV-1903": [
            DrawnItem(
                "LV-1903", "GlobeValve", ("GlobeValve",), "V1", "piping", True, "P-01", "AL-2"
            )
        ]
    }
    monkeypatch.setattr(
        "chemeascode.domains.piping.piping_items.drawn_piping_items", lambda sheets: drawn
    )
    workspace = Workspace.find(unit)
    loops = unit / "control" / "loops.yaml"
    for fail, expected in (("closed", []), ("open", [["LIC-1903", "LV-1903"]])):
        loops.write_text(LOOPS.replace("FAIL", fail))
        parsed = workspace.parsed_lists(("equipment", "lines"))
        from chemeascode.schemas import LIST_SCHEMAS

        parsed["loops"] = LIST_SCHEMAS["loops"].model_validate(yaml.safe_load(loops.read_text()))
        found = fail_position.fail_position_findings(workspace, {"P-01": None}, parsed)
        assert [f.ids for f in found] == expected
    assert "161 barg" in found[0].message and "26.5 barg" in found[0].message
    assert found[0].line == 8


# -- H08: the estimate total --------------------------------------------------------------------


ESTIMATE_MD = """\
# Estimate (bulk materials, factor method)

## Summary

| | XXX |
|---|---:|
| materials | 33786.13 |
| direct (materials and direct factors) | 65003.84 |
| indirect | 21451.27 |
| contingency | 12968.27 |
| **total** | **TOTAL** |

## Factors
"""
ESTIMATE_CSV = """\
section,id,description,quantity,unit,rate,basis,cost,status,source,year
material,pipe,pipe,1,m,1,pipe,33786.13,ASSUMED,x,2026
direct,erection,Erection,1,XXX,1,erection,31217.71,ASSUMED,x,2026
indirect,de,Design,1,XXX,0.33,de,21451.27,ASSUMED,x,2026
contingency,contingency,Contingency,1,XXX,0.15,contingency,12968.27,ASSUMED,x,2026
"""


def test_h08_estimate_total_with_transposed_digits(plant: Path):
    (plant / "estimate").mkdir(exist_ok=True)
    (plant / "estimate" / "estimate.csv").write_text(ESTIMATE_CSV)
    md = plant / "estimate" / "estimate.md"
    # 65003.84 + 21451.27 + 12968.27 = 99423.38
    md.write_text(ESTIMATE_MD.replace("TOTAL", "99423.38"))
    assert estimate_total_findings(Workspace.find(plant)) == []
    md.write_text(ESTIMATE_MD.replace("TOTAL", "99432.38"))
    found = estimate_total_findings(Workspace.find(plant))
    assert [(f.rule, f.level, f.line) for f in found] == [("cheme.estimate-total", "error", 11)]
    assert "99423.38" in found[0].message
    md.write_text(ESTIMATE_MD.replace("TOTAL", "99423.38").replace("21451.27", "21541.27"))
    assert {f.ids[0] for f in estimate_total_findings(Workspace.find(plant))} == {
        "total",
        "indirect",
    }


# -- H09: an enthalpy written for an exergy -----------------------------------------------------


LCA = """\
schema: cheme/lca/v1
kind: lca
functional_unit: {product: NH3, amount: 1, unit: kg}
case: design
allocation:
  method: exergy
  coproducts: [NH3, STEAM]
  properties:
    STEAM: {exergy: EXERGY, source: "kJ per kg"}
"""


def test_h09_steam_exergy_replaced_by_its_enthalpy(unit: Path):
    pytest.importorskip("chemicals")
    from chemeascode.domains.assessment.lca.exergy_check import lca_exergy_findings, stream_exergy
    from chemeascode.schemas import LIST_SCHEMAS

    process, _ = load(unit)
    value, how = stream_exergy(process, "STEAM", "design")
    # IAPWS-95 at 673.15 K, 4600 kPa(a): h 3203.7, s 6.6947; at 298.15 K, 101.325 kPa: h0 104.93,
    # s0 0.3672 (kJ/kg, kJ/(kg K)): 3098.8 - 298.15 x 6.3275 = 1212.2 kJ/kg, plus 900 / 18.015 =
    # 50.0 kJ/kg chemical: 1262 kJ/kg (the plant's own derivation)
    assert value == pytest.approx(1262.3, abs=1.0) and "IAPWS-95" in how
    workspace = Workspace.find(unit)
    (unit / "lca").mkdir(exist_ok=True)
    for exergy, expected in (("1262", 0), ("3204", 1)):
        (unit / "lca" / "lca.yaml").write_text(LCA.replace("EXERGY", exergy))
        study = LIST_SCHEMAS["lca"].model_validate(yaml.safe_load(LCA.replace("EXERGY", exergy)))
        found = lca_exergy_findings(workspace, study, process)
        assert len(found) == expected
    assert found[0].rule == "cheme.lca-exergy-mismatch" and "2.54 times" in found[0].message


# -- H01: a liquid product above its boiling point ----------------------------------------------


BASIS = """\
products:
  - name: Anhydrous liquid ammonia
    terminal: NH3
    delivery:
      pressure: {value: 110, unit: "kPa{a}"}
      temperature: {value: TEMP, unit: K}
      phase: liquid
"""


def test_h01_delivery_above_the_boiling_point(unit: Path):
    basis = unit / "process" / "design-basis.yaml"
    workspace = Workspace.find(unit)
    process, _ = load(unit)
    for temperature, expected in (
        ("240.15", []),
        (
            "245.15",
            ["cheme.design-basis-delivery-mismatch", "cheme.design-basis-delivery-phase"],
        ),
    ):
        basis.write_text(BASIS.replace("TEMP", temperature))
        parsed = workspace.parsed_lists(("design_basis",))
        found = delivery_findings(workspace, parsed["design_basis"], process)
        assert sorted(f.rule for f in found) == expected
    # 245.15 K - 2 K margin = 243.15 K > the estimated boiling point 241.54 K at 110 kPa(a)
    assert "vapor" in [f for f in found if f.rule.endswith("phase")][0].message


# -- line velocities ----------------------------------------------------------------------------


def run_velocity(root: Path) -> list:
    workspace = Workspace.find(root)
    process, _ = load(root)
    parsed = workspace.parsed_lists(("equipment", "lines", "design_basis"))
    return velocity_findings(workspace, parsed, process)


def test_line_velocity_against_screening_and_plant_limits(unit: Path):
    # PG-1, DN 100 sch 40: ID = 114.3 - 2 x 6.02 = 102.26 mm, A = 8.2130e-3 m2.
    # S49 (N2 0.25, H2 0.75, 14,700 kPa(a), 263.15 K): M = 0.25 x 28.0134 + 0.75 x 2.01588
    # = 8.5153 kg/kmol; ideal gas rho = 14700 x 8.5153 / (8.314463 x 263.15) = 57.21 kg/m3,
    # Peng-Robinson Z about 1.07: about 53.5 kg/m3; v = 6000 / 3600 / 53.5 / 8.2130e-3
    # = 3.8 m/s, well inside 30 m/s.
    assert run_velocity(unit) == []
    data = copy.deepcopy(FLOWSHEET)
    data["streams"][1]["state"]["design"]["flow"]["value"] = 60000.0  # 38 m/s
    (unit / "process" / "flowsheet.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
    found = run_velocity(unit)
    assert [(f.rule, f.ids) for f in found] == [("cheme.line-velocity", ["PG-1"])]
    # a plant without line_flow_shares: the message and id of 1.16.0
    assert found[0].message == (
        "PG-1 DN 100: 37.0 m/s (gas, stream S49, case design: 60000 kg/h at 54.86 kg/m3; DN 100 "
        "schedule 40 (ASSUMED), ID 102 mm) above 30 m/s"
    )
    assert found[0].id == "piping/line-list.yaml#line-velocity:PG-1/gas"
    speed = float(found[0].message.split(": ")[1].split(" m/s")[0])
    rho = phase_screen.density(load(unit)[0], load(unit)[0].flowsheet.streams[1], "design", "vapor")
    assert speed == pytest.approx(60000 / 3600 / rho / (math.pi * 0.10226**2 / 4), rel=1e-3)
    assert 50 < rho < 57.3  # below the ideal gas: Z > 1 for hydrogen-rich gas
    (unit / "process" / "design-basis.yaml").write_text(
        "line_velocities:\n"
        "  - {service: gas, max_m_s: 50, source: D-027}\n"
        "  - {service: gas, max_m_s: 20, lines: ['AL-*'], source: D-027}\n"
    )
    assert run_velocity(unit) == []


# -- the whole of it, through cheme validate and cheme impact -----------------------------------


def test_validate_reports_the_rules(unit: Path, monkeypatch):
    monkeypatch.chdir(unit)
    write_sheet(unit, v501(design_barg=100.0, mdmt=-5.0))
    write_items(unit, 168.5)
    result = runner.invoke(app, ["validate", "--json"])
    found = {f["rule"] for f in json.loads(result.output)["findings"]}
    assert {
        "cheme.datasheet-design-pressure",
        "cheme.datasheet-mdmt",
        "cheme.relief-set-pressure",
    } <= found
    assert result.exit_code != 0


def test_impact_names_what_rests_on_a_changed_datasheet(unit: Path, monkeypatch):
    monkeypatch.chdir(unit)
    (unit / "electrical").mkdir(exist_ok=True)
    (unit / "electrical" / "electrical-list.yaml").write_text(
        "motors:\n  - {driven: P-301A, tag: M-301A, power_kw: 1600}\n"
    )
    (unit / "estimate").mkdir(exist_ok=True)
    (unit / "estimate" / "cost-basis.yaml").write_text(
        "equipment:\n  - {tag: P-301A, cost: 100000, currency: USD, year: 2023, source: quote}\n"
    )
    git(unit, "add", "-A")
    git(unit, "commit", "-qm", "plant")
    write_sheet(unit, pump("P-301A", 3875.0))  # re-rated
    git(unit, "commit", "-qam", "P-301A re-rated")
    result = runner.invoke(app, ["impact", "--json"])
    found = {
        f["file"]: f
        for f in json.loads(result.output)["findings"]
        if f["rule"] == "cheme.upstream-changed"
    }
    assert {
        "equipment/datasheets/P-301B.yaml",
        "electrical/electrical-list.yaml",
        "estimate/cost-basis.yaml",
    } <= set(found)
    assert "datasheet P-301A" in found["equipment/datasheets/P-301B.yaml"]["message"]
    assert all(f["level"] == "info" for f in found.values())


def test_impact_names_what_rests_on_a_stale_stream(unit: Path, monkeypatch):
    from chemeascode.project import dependencies

    monkeypatch.setattr(
        "chemeascode.domains.process.props.stale",
        lambda process, stream, case: ["density"] if stream.id == "S48" else [],
    )
    found = dependencies.dependency_findings(Workspace.find(unit))
    stale = [f for f in found if f.rule == "cheme.upstream-stale"]
    assert [(f.file, f.ids) for f in stale] == [("equipment/datasheets/V-501.yaml", ["S48"])]


def test_parallel_lines_share_their_stream(unit: Path):
    from types import SimpleNamespace as NS

    from chemeascode.domains.piping.velocity import parallel_branches

    def line(number, start, end):
        return NS(number=number, from_=start, to=end)

    lines = [
        line("LNG-4001", "LNG-2001 (P-02)", "LNG-5001 (P-05)"),
        line("LNG-4002", "LNG-3001 (P-03)", "LNG-6001 (P-06)"),
        line("AIR-1", "V-1", "F-1"),
        line("AIR-2", "F-1", "E-1"),
    ]
    s3, s4 = NS(id="S3"), NS(id="S4")
    linked = {"LNG-4001": [s3], "LNG-4002": [s3], "AIR-1": [s4], "AIR-2": [s4]}
    # two loading lines side by side: parallel; AIR-1 ends at F-1 where AIR-2 starts: series
    assert parallel_branches(lines, linked) == {
        ("S3", "LNG-4001"): 2,
        ("S3", "LNG-4002"): 2,
        ("S4", "AIR-1"): 1,
        ("S4", "AIR-2"): 1,
    }


def _two_flare_lines(unit: Path, shares: str = "") -> None:
    """S49 at 60,000 kg/h (38 m/s in one DN 100 line) linked to PG-1 and a second flare line
    PG-3 that does not chain with it: two parallel branches. A gas limit of 10 m/s, and the
    design basis's *shares*."""
    data = copy.deepcopy(FLOWSHEET)
    data["streams"][1]["state"]["design"]["flow"]["value"] = 60000.0
    data["streams"][1]["links"] = [
        {"target": "line", "ref": "PG-1"},
        {"target": "line", "ref": "PG-3"},
    ]
    (unit / "process" / "flowsheet.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
    (unit / "piping" / "line-list.yaml").write_text(
        LINES + "  - {number: PG-3, from: V-501, to: flare, nominal_diameter: DN 100}\n"
    )
    (unit / "process" / "design-basis.yaml").write_text(
        "line_velocities:\n  - {service: gas, max_m_s: 10, source: D-027}\n" + shares
    )


def _speeds(found) -> dict[str, float]:
    return {f.ids[0]: float(f.message.split(": ")[1].split(" m/s")[0]) for f in found}


def test_parallel_lines_split_equally_unless_a_share_is_stated(unit: Path):
    # without shares: 1/2 of 60,000 kg/h on each, about 19 m/s
    _two_flare_lines(unit)
    found = run_velocity(unit)
    assert sorted(f.ids[0] for f in found) == ["PG-1", "PG-3"]
    assert all("1/2 of it on each of 2 parallel lines (ASSUMED)" in f.message for f in found)
    assert all("30000 kg/h" in f.message for f in found)
    assert "line_flow_shares: [{stream: S49, lines: [PG-1], share: <fraction>" in found[0].hint
    equal = _speeds(found)
    assert equal["PG-1"] == pytest.approx(equal["PG-3"])
    # the flares take the gas in turn: PG-1 states the whole flow, PG-3 one of three arms; a
    # stated share wins over the equal split, and the finding quotes its source
    _two_flare_lines(
        unit,
        "line_flow_shares:\n"
        "  - {stream: S49, lines: [PG-1], share: 1, source: D-031 one flare at a time}\n"
        "  - {stream: S49, lines: [PG-3], share: 0.333, provenance: assumed,\n"
        "     source: 'D-032: three tips, each with a third of the flow, never more than one "
        "flare'}\n",
    )
    found = {f.ids[0]: f for f in run_velocity(unit)}
    assert set(found) == {"PG-1", "PG-3"}
    assert (
        "stream S49, 1 of it on this line (stated: D-031 one flare at a time), case design: "
        "60000 kg/h" in found["PG-1"].message
    )
    # a long source is cut short in the message; an assumed share says so
    assert (
        "0.333 of it on this line (ASSUMED: D-032: three tips, each with a third of the f...)"
        in found["PG-3"].message
    )
    assert "19980 kg/h" in found["PG-3"].message
    assert not any("parallel lines (ASSUMED)" in f.message for f in found.values())
    assert all("<fraction>" not in f.hint for f in found.values())
    speeds = _speeds(found.values())
    # the message gives 0.1 m/s
    assert speeds["PG-1"] == pytest.approx(2 * equal["PG-1"], abs=0.1)
    assert speeds["PG-3"] == pytest.approx(0.666 * equal["PG-3"], abs=0.1)
    # one entry for both lines; then a line without one keeps the equal split
    _two_flare_lines(
        unit, "line_flow_shares:\n  - {stream: S49, lines: [PG-1, PG-3], share: 1, source: D-031}\n"
    )
    assert _speeds(run_velocity(unit)) == pytest.approx(speeds | {"PG-3": speeds["PG-1"]})
    _two_flare_lines(
        unit, "line_flow_shares:\n  - {stream: S49, lines: [PG-1], share: 0.25, source: D-031}\n"
    )
    found = {f.ids[0]: f for f in run_velocity(unit)}
    assert "(ASSUMED)" in found["PG-3"].message
    assert _speeds(found.values())["PG-3"] == pytest.approx(equal["PG-3"])
    assert "PG-1" not in found  # 1/4: 9.5 m/s, inside 10


def test_a_share_the_rule_cannot_use_is_reported(unit: Path):
    _two_flare_lines(
        unit,
        "line_flow_shares:\n"
        "  - {stream: S49, lines: [PG-1], share: 0.5, source: D-031}\n"
        "  - {stream: S99, lines: [PG-1], share: 0.5, source: D-031}\n"
        "  - {stream: Q9, lines: [PG-1], share: 0.5, source: D-031}\n"
        "  - {stream: S49, lines: [PG-9, AL-1, PG-1], share: 0.5, source: D-031}\n",
    )
    found = run_velocity(unit)
    shares = [f for f in found if f.rule == "cheme.line-flow-share"]
    assert [(f.file, f.line, f.level, f.ids) for f in shares] == [
        ("process/design-basis.yaml", 5, "warning", ["S99", "PG-1"]),
        ("process/design-basis.yaml", 6, "warning", ["Q9", "PG-1"]),
        ("process/design-basis.yaml", 7, "warning", ["S49", "PG-9"]),
        ("process/design-basis.yaml", 7, "warning", ["S49", "AL-1"]),
        ("process/design-basis.yaml", 7, "warning", ["S49", "PG-1"]),
    ]
    assert "no material stream of process/flowsheet.yaml" in shares[0].message
    assert "no material stream" in shares[1].message  # an energy stream
    assert "the line list has no such line" in shares[2].message
    assert "S49 does not link the line" in shares[3].message
    assert "stream S49: links: [{target: line, ref: AL-1}]" in shares[3].hint
    assert "an earlier entry states it already" in shares[4].message
    # the first entry counts: PG-1 at 0.5
    velocity = {f.ids[0]: f for f in found if f.rule == "cheme.line-velocity"}
    assert "0.5 of it on this line (stated: D-031)" in velocity["PG-1"].message
    # without a flowsheet's line links, the entries are still reported
    data = copy.deepcopy(FLOWSHEET)
    for stream in data["streams"]:
        stream.pop("links", None)
    (unit / "process" / "flowsheet.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
    assert [f.ids for f in run_velocity(unit)][:1] == [["S49", "PG-1"]]


def test_the_provenance_of_a_share(unit: Path):
    # the file's provenance holds where the entry states none; the entry's wins
    _two_flare_lines(
        unit,
        "provenance: assumed\n"
        "line_flow_shares:\n"
        "  - {stream: S49, lines: [PG-1], share: 0.75, source: D-031}\n"
        "  - {stream: S49, lines: [PG-3], share: 0.75, provenance: specified, source: D-032}\n",
    )
    found = {f.ids[0]: f.message for f in run_velocity(unit)}
    assert "0.75 of it on this line (ASSUMED: D-031)" in found["PG-1"]
    assert "0.75 of it on this line (stated: D-032)" in found["PG-3"]


def test_a_share_holds_for_the_lines_in_series(unit: Path):
    # S49 at 60,000 kg/h through PG-1 then PG-2 (in series), and PG-3 beside them; 5 m/s
    _two_flare_lines(
        unit, "line_flow_shares:\n  - {stream: S49, lines: [PG-1], share: 0.25, source: D-031}\n"
    )
    data = yaml.safe_load((unit / "process" / "flowsheet.yaml").read_text())
    data["streams"][1]["links"].insert(1, {"target": "line", "ref": "PG-2"})
    (unit / "process" / "flowsheet.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
    basis = (unit / "process" / "design-basis.yaml").read_text().replace("10, source", "5, source")
    (unit / "process" / "design-basis.yaml").write_text(basis)
    found = {f.ids[0]: f for f in run_velocity(unit)}
    assert "stream S49, 0.25 of it on this line (stated: D-031), case design: 15000 kg/h" in (
        found["PG-1"].message
    )
    assert (
        "stream S49, 0.25 of it on this line (stated for PG-1, in series: D-031), case design: "
        "15000 kg/h" in found["PG-2"].message
    )
    # PG-3 is the other branch: the equal split over the chain and PG-3
    assert "1/2 of it on each of 2 parallel lines (ASSUMED)" in found["PG-3"].message
    assert "<fraction>" not in found["PG-2"].hint
    # lines in series that state different shares: a warning on the later entry; each stated
    # line keeps its own
    (unit / "process" / "design-basis.yaml").write_text(
        basis
        + "  - {stream: S49, lines: [PG-2], share: 0.5, source: D-032}\n"
        + "  - {stream: S49, lines: [PG-3], share: 0.5, source: D-033}\n"
    )
    found = run_velocity(unit)
    (warning,) = [f for f in found if f.rule == "cheme.line-flow-share"]
    assert (warning.line, warning.ids) == (5, ["S49", "PG-2"])
    assert "in series with PG-1, whose share 0.25 an earlier entry states" in warning.message
    velocity = {f.ids[0]: f.message for f in found if f.rule == "cheme.line-velocity"}
    assert "0.25 of it on this line (stated: D-031)" in velocity["PG-1"]
    assert "0.5 of it on this line (stated: D-032)" in velocity["PG-2"]


def test_shares_name_one_stream_and_material_streams_only(unit: Path):
    from chemeascode.domains.piping.velocity import stated_shares

    _two_flare_lines(
        unit,
        "line_flow_shares:\n"
        "  - {stream: S49, lines: [PG-1, PG-1], share: 0.5, source: D-031}\n"
        "  - {stream: I1, lines: [PG-3], share: 0.5, source: D-031}\n",
    )
    data = yaml.safe_load((unit / "process" / "flowsheet.yaml").read_text())
    # S52 shares PG-1 with S49; I1, a signal, links PG-3
    data["streams"][2]["links"] = [{"target": "line", "ref": "PG-1"}]
    data["blocks"][0]["ports"].append({"id": "sig", "direction": "out", "kind": "information"})
    data["blocks"][1]["ports"].append({"id": "sig", "direction": "in", "kind": "information"})
    data["streams"].append(
        {
            "id": "I1",
            "kind": "information",
            "from": "V501.sig",
            "to": "V502.sig",
            "links": [{"target": "line", "ref": "PG-3"}],
        }
    )
    (unit / "process" / "flowsheet.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
    found = run_velocity(unit)
    shares = [f for f in found if f.rule == "cheme.line-flow-share"]
    assert [(f.line, f.ids) for f in shares] == [(4, ["S49", "PG-1"]), (5, ["I1", "PG-3"])]
    assert "stated twice in this entry" in shares[0].message
    assert "no material stream" in shares[1].message
    # the share is S49's alone: S52 in the same line keeps the whole of its flow
    workspace = Workspace.find(unit)
    process, _ = load(unit)
    parsed = workspace.parsed_lists(("lines", "design_basis"))
    linked = {
        "PG-1": [process.flowsheet.streams[1], process.flowsheet.streams[2]],
        "PG-3": [process.flowsheet.streams[1]],
    }
    stated, _ = stated_shares(
        workspace, parsed["design_basis"], process, list(parsed["lines"].lines), linked
    )
    assert set(stated) == {("S49", "PG-1")}
    # the signal adds no branch: S49 still splits over PG-1 and PG-3
    velocity = {f.ids[0]: f.message for f in found if f.rule == "cheme.line-velocity"}
    assert "0.5 of it on this line (stated: D-031)" in velocity["PG-1"]
    assert "1/2 of it on each of 2 parallel lines (ASSUMED)" in velocity["PG-3"]


@pytest.mark.parametrize(
    "entry",
    [
        "{stream: S49, lines: [PG-1], share: 0, source: D-031}",
        "{stream: S49, lines: [PG-1], share: -0.5, source: D-031}",
        "{stream: S49, lines: [PG-1], share: 1.5, source: D-031}",
        "{stream: S49, lines: [PG-1], share: half, source: D-031}",
        "{stream: S49, lines: [], share: 0.5, source: D-031}",
        "{stream: S49, lines: [PG-1], share: 0.5}",
        "{stream: S49, lines: [PG-1], share: 0.5, source: D-031, provenance: guessed}",
        "{stream: S49, lines: [PG-1], share: 0.5, source: D-031, case: design}",
        "{stream: '', lines: [PG-1], share: 0.5, source: D-031}",
        "{stream: S49, lines: [''], share: 0.5, source: D-031}",
    ],
)
def test_an_invalid_share_is_refused(entry: str):
    from pydantic import ValidationError

    from chemeascode.domains.requirements.schemas import DesignBasis

    data = yaml.safe_load(f"line_flow_shares:\n  - {entry}\n")
    with pytest.raises(ValidationError, match="line_flow_shares"):
        DesignBasis.model_validate(data)


def test_validate_refuses_a_share_out_of_range(unit: Path, monkeypatch):
    monkeypatch.chdir(unit)
    (unit / "process" / "design-basis.yaml").write_text(
        "line_flow_shares:\n  - {stream: S49, lines: [PG-1], share: 2, source: D-031}\n"
    )
    result = runner.invoke(app, ["validate", "--json"])
    errors = [f for f in json.loads(result.output)["findings"] if f["level"] == "error"]
    assert any(
        f["file"] == "process/design-basis.yaml" and "share" in f["message"] for f in errors
    ), errors
    assert result.exit_code != 0


def test_velocity_skips_a_stream_at_its_bubble_point(unit: Path):
    data = copy.deepcopy(FLOWSHEET)
    # S60, liquid NH3 at 110 kPa(a), 60,000 kg/h in DN 50: about 13 m/s as a liquid
    data["streams"][3]["state"]["design"]["flow"]["value"] = 60000.0
    (unit / "process" / "flowsheet.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
    assert [f.ids for f in run_velocity(unit)] == [["AL-1"]]
    # at 241.5 K it sits on its estimated bubble point (241.54 K): liquid or vapour within 1 K,
    # a factor of hundreds in density, so it is not judged
    data["streams"][3]["state"]["design"]["temperature"]["value"] = 241.5
    (unit / "process" / "flowsheet.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
    assert run_velocity(unit) == []


def test_constants_from_chemicals_when_materials_lack_them():
    pytest.importorskip("chemicals")
    from types import SimpleNamespace as NS

    bare = NS(id="N2", cas="7727-37-9", normal_boiling_point=None, critical=None)
    tb, critical = phase_screen.constants(bare)
    assert tb == pytest.approx(77.355, abs=0.1)
    assert critical.Tc == pytest.approx(126.2, abs=0.1) and critical.Pc == pytest.approx(
        3394, abs=5
    )
    # what materials.yaml states wins
    stated = NS(id="N2", cas="7727-37-9", normal_boiling_point=77.0, critical=None)
    assert phase_screen.constants(stated)[0] == 77.0


def test_a_vessel_inlet_let_down_at_the_nozzle_does_not_count(unit: Path):
    # V-502 (26.5 barg) is fed by S52 at 14,700 kPa(a), let down at its nozzle; it runs at the
    # pressure of what leaves it, S60 at 110 kPa(a)
    sheet = _sheet(
        "V-502",
        "Vessel",
        operating={
            "inlet_pressure": q(
                14700.0, "kPa(a)", "process/flowsheet.yaml stream S52 (case design)"
            )
        },
        design={"pressure_barg": q(26.5, "barg")},
    )
    write_sheet(unit, sheet)
    assert [f for f in run_design(unit) if f.rule == "cheme.datasheet-design-pressure"] == []
    # V-501's own outlets are at 14,700 kPa(a): found without any operating value on its sheet
    sheet = v501(design_barg=100.0)
    sheet["operating"] = {}
    write_sheet(unit, sheet)
    found = [f for f in run_design(unit) if f.rule == "cheme.datasheet-design-pressure"]
    assert len(found) == 1 and "outlet stream S" in found[0].message


def test_a_node_of_several_items_gives_no_outlet_pressure(unit: Path):
    data = copy.deepcopy(FLOWSHEET)
    data["blocks"][0]["links"].append({"target": "equipment", "ref": "V-502"})
    (unit / "process" / "flowsheet.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
    sheet = v501(design_barg=100.0)
    sheet["operating"] = {}
    write_sheet(unit, sheet)
    assert [f for f in run_design(unit) if f.rule == "cheme.datasheet-design-pressure"] == []


def test_a_reflux_valve_after_its_pump_is_judged_from_the_drum(unit: Path, monkeypatch):
    # V-701 (26.5 barg) -> P-301A (pump, its own design pressure set high) -> AL-3 -> V-502
    # (26.5 barg): one pressure system, no blowby whatever the pump's rating
    (unit / "piping" / "line-list.yaml").write_text(
        LINES
        + "  - {number: AL-3, from: P-301A, to: V-502, nominal_diameter: DN 50}\n"
        + "  - {number: AL-4, from: V-701, to: P-301A, nominal_diameter: DN 80}\n"
    )
    text = (unit / "equipment" / "equipment-list.yaml").read_text()
    text = text.replace(
        "{tag: P-301A, type: CentrifugalPump, design_temperature_degc: 180}",
        "{tag: P-301A, type: CentrifugalPump, design_pressure_barg: 60, "
        "design_temperature_degc: 180}",
    )
    (unit / "equipment" / "equipment-list.yaml").write_text(text)
    drawn = {
        "LV-1903": [
            DrawnItem(
                "LV-1903", "GlobeValve", ("GlobeValve",), "V1", "piping", True, "P-01", "AL-3"
            )
        ]
    }
    monkeypatch.setattr(
        "chemeascode.domains.piping.piping_items.drawn_piping_items", lambda sheets: drawn
    )
    from chemeascode.schemas import LIST_SCHEMAS

    workspace = Workspace.find(unit)
    loops = LIST_SCHEMAS["loops"].model_validate(yaml.safe_load(LOOPS.replace("FAIL", "open")))
    parsed = workspace.parsed_lists(("equipment", "lines")) | {"loops": loops}
    assert fail_position.fail_position_findings(workspace, {"P-01": None}, parsed) == []
    # the drum itself designed above V-502: a pressure break across pump and valve
    text = text.replace(
        "{tag: V-701, type: Vessel, design_pressure_barg: 26.5",
        "{tag: V-701, type: Vessel, design_pressure_barg: 40",
    )
    (unit / "equipment" / "equipment-list.yaml").write_text(text)
    parsed = workspace.parsed_lists(("equipment", "lines")) | {"loops": loops}
    found = fail_position.fail_position_findings(workspace, {"P-01": None}, parsed)
    assert len(found) == 1 and "from V-701 (design 40 barg)" in found[0].message


# -- review: what makes a design-pressure or relief finding an error ----------------------------


def design_pressure(root: Path) -> list[tuple[str, str]]:
    return [
        (f.level, f.message)
        for f in run_design(root)
        if f.rule == "cheme.datasheet-design-pressure"
    ]


def test_a_value_without_its_unit_is_not_read(unit: Path):
    # no unit, or a bare kPa (absolute or gauge not said): not known, so not compared
    for unit_text in ("", "kPa"):
        sheet = v501(design_barg=100.0)
        sheet["operating"] = {"operating_pressure": q(17000.0, unit_text)}
        write_sheet(unit, sheet)
        data = copy.deepcopy(FLOWSHEET)
        data["blocks"][0]["links"].append({"target": "equipment", "ref": "V-502"})
        (unit / "process" / "flowsheet.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
        assert design_pressure(unit) == []
    sheet["operating"] = {"operating_pressure": q(17000.0, "kPa(a)")}
    write_sheet(unit, sheet)
    assert [level for level, _ in design_pressure(unit)] == ["error"]
    # a temperature without a unit is not kelvin: 200 (K) would be colder than the MDMT -25 degC
    sheet = v501()
    sheet["operating"]["inlet_temperature"] = q(200.0, "")
    write_sheet(unit, sheet)
    assert [f for f in run_design(unit) if f.rule == "cheme.datasheet-mdmt"] == []
    sheet["operating"]["inlet_temperature"] = q(200.0, "K")
    write_sheet(unit, sheet)
    assert len([f for f in run_design(unit) if f.rule == "cheme.datasheet-mdmt"]) == 1


def test_the_design_pressure_of_the_equipment_list(unit: Path):
    # no design pressure on the sheet: the list's 161 barg, against an operating 17,000 kPa(a)
    sheet = v501()
    del sheet["design"]["pressure_barg"]
    sheet["operating"] = {"operating_pressure": q(17000.0, "kPa(a)")}
    write_sheet(unit, sheet)
    found = [f for f in run_design(unit) if f.rule == "cheme.datasheet-design-pressure"]
    # (17000 - 101.325) / 100 = 168.99 barg > 161 barg
    assert [f.level for f in found] == ["error"]
    assert "161 barg (in the equipment list)" in found[0].message
    assert "168.99 barg" in found[0].message and found[0].line == 1


def add_item(root: Path, tag: str, type_: str, outlets: dict[str, float], design_barg: float):
    """A node linking *tag*, fed from a new feed, each outlet port to a new product with its
    pressure (kPa(a)), and *tag*'s datasheet at *design_barg*."""
    data = yaml.safe_load((root / "process" / "flowsheet.yaml").read_text())
    node = tag.replace("-", "")
    data["feeds"].append({"id": f"F{node}", "ports": [{"id": "out", "direction": "out"}]})
    data["blocks"].append(_block(node, tag, ["in"], list(outlets)))
    data["streams"].append(
        {
            "id": f"{node}in",
            "from": f"F{node}.out",
            "to": f"{node}.in",
            "state": _state(max(outlets.values()), 300.0, 1000.0, {"N2": 1.0}),
        }
    )
    for port, kpa in outlets.items():
        data["products"].append(
            {
                "id": f"P{node}{port}",
                "category": "product",
                "ports": [{"id": "in", "direction": "in"}],
            }
        )
        data["streams"].append(
            {
                "id": f"{node}{port}",
                "from": f"{node}.{port}",
                "to": f"P{node}{port}.in",
                "state": _state(kpa, 300.0, 1000.0 / len(outlets), {"N2": 1.0}),
            }
        )
    (root / "process" / "flowsheet.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
    write_sheet(root, _sheet(tag, type_, design={"pressure_barg": q(design_barg, "barg")}))


def test_one_side_of_an_exchanger_gives_a_warning(unit: Path):
    # E-1's one design pressure, 10 barg, may be its cold side's: the hot side's 3000 kPa(a)
    # (28.99 barg) above it is not a sure violation
    add_item(unit, "E-1", "ShellAndTubeExchanger", {"hot": 3000.0, "cold": 500.0}, 10.0)
    found = design_pressure(unit)
    assert [level for level, _ in found] == ["warning"]
    assert "28.99 barg" in found[0][1] and "one side of an exchanger" in found[0][1]
    # one stream leaving it: its own pressure
    add_item(unit, "E-2", "ShellAndTubeExchanger", {"out": 3000.0}, 10.0)
    assert sorted(level for level, _ in design_pressure(unit)) == ["error", "warning"]


def test_a_column_is_judged_at_its_top(unit: Path):
    # C-1's top leaves at 1000 kPa(a) (8.99 barg), its bottoms at 1300 kPa(a) (11.99 barg); the
    # design pressure is stated at the top, the bottom adds the liquid head
    add_item(unit, "C-1", "DistillationColumn", {"top": 1000.0, "bot": 1300.0}, 10.0)
    found = design_pressure(unit)
    assert [level for level, _ in found] == ["warning"] and "below its top" in found[0][1]
    add_item(unit, "C-2", "DistillationColumn", {"top": 1000.0, "bot": 1300.0}, 8.0)
    found = [m for level, m in design_pressure(unit) if level == "error"]
    assert len(found) == 1 and "C-2" in found[0] and "8.99 barg" in found[0]
    # a stated bottom pressure, or a column's outlet pressure: a warning at most
    for key in ("bottom_pressure", "outlet_pressure"):
        sheet = _sheet(
            "C-3",
            "PackedColumn",
            operating={key: q(1300.0, "kPa(a)")},
            design={"pressure_barg": q(10.0, "barg")},
        )
        write_sheet(unit, sheet)
        assert [level for level, m in design_pressure(unit) if "C-3" in m] == ["warning"]


def test_an_atmospheric_tank_gives_a_warning(unit: Path):
    # 120 kPa(a) = 0.19 barg above a 0.05 barg tank: ASME VIII-1 does not apply below 15 psig
    sheet = _sheet(
        "T-1",
        "StorageTank",
        operating={"operating_pressure": q(120.0, "kPa(a)")},
        design={"pressure_barg": q(0.05, "barg")},
    )
    write_sheet(unit, sheet)
    found = design_pressure(unit)
    assert [level for level, _ in found] == ["warning"] and "15 psig" in found[0][1]


def test_a_study_case_gives_a_warning(unit: Path):
    data = copy.deepcopy(FLOWSHEET)
    data["cases"].append({"id": "study"})
    gas = data["streams"][1]["state"]
    gas["study"] = copy.deepcopy(gas["design"])
    gas["study"]["pressure"]["value"] = 17000.0  # 168.99 barg, above V-501's 161
    (unit / "process" / "flowsheet.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
    found = design_pressure(unit)
    assert [level for level, _ in found] == ["warning"]
    assert "case study, not the design case design" in found[0][1]


def test_relief_against_a_stated_mawp(unit: Path):
    # no MAWP stated: above the design pressure is a warning (the MAWP is often higher)
    write_items(unit, 168.5)
    assert [f.level for f in run_relief(unit)] == ["warning"]
    sheet = v501()
    sheet["design"]["mawp_barg"] = q(161.0, "barg")
    write_sheet(unit, sheet)
    # 105 % of 161 = 169.05, 110 % = 177.1 barg
    for set_barg, expected in ((161, []), (169, ["warning"]), (177, ["warning"]), (178, ["error"])):
        write_items(unit, set_barg)
        found = run_relief(unit)
        assert [f.level for f in found] == expected, set_barg
    assert "110 % of the MAWP 161 barg" in found[0].message


def test_relief_on_a_nozzle_line(unit: Path):
    # AL-2 starts at "V-501 N3": the device protects V-501
    write_items(unit, 168.5, line="AL-2")
    assert [(f.level, f.ids) for f in run_relief(unit)] == [("warning", ["PSV-1911", "V-501"])]


def test_material_compared_by_class(unit: Path):
    from chemeascode.domains.equipment.datasheets import check_datasheets

    def mismatch(material: str) -> list:
        text = EQUIPMENT.replace(
            "{tag: V-501, type: Vessel, design_pressure_barg: 161, design_temperature_degc: 20,\n"
            '     material: "low-temperature carbon steel, impact tested"}',
            "{tag: V-501, type: Vessel, design_pressure_barg: 161, design_temperature_degc: 20,\n"
            f'     material: "{material}"}}',
        )
        (unit / "equipment" / "equipment-list.yaml").write_text(text)
        workspace = Workspace.find(unit)
        return [
            f
            for f in check_datasheets(
                workspace, workspace.parsed_lists(("equipment",))["equipment"]
            )
            if f.rule == "cheme.datasheet-mismatch" and "material" in f.message
        ]

    # worded otherwise, the same class: no finding
    assert mismatch("Killed carbon steel, impact-tested to -46 degC") == []
    # a class the classifier does not know: nothing to compare
    assert mismatch("austenitic stainless steel") == []
    found = mismatch("carbon steel")
    assert len(found) == 1 and "low temperature carbon steel" in found[0].message


def test_schema_invalid_sheets_do_not_stop_the_checks(unit: Path):
    write_sheet(
        unit,
        {
            "tag": "V-502",
            "type": "Vessel",
            "operating": ["not", "a", "mapping"],
            "design": "TBD",
            "materials": ["carbon steel"],
            "type_specific": "none",
        },
    )
    run_design(unit)
    from chemeascode.domains.equipment.datasheets import check_datasheets

    workspace = Workspace.find(unit)
    check_datasheets(workspace, workspace.parsed_lists(("equipment",))["equipment"])
    from chemeascode.project.dependencies import dependency_findings

    dependency_findings(workspace)


def test_impact_ignores_a_list_written_otherwise(unit: Path, monkeypatch):
    monkeypatch.chdir(unit)
    git(unit, "add", "-A")
    git(unit, "commit", "-qm", "plant")
    # the same equipment list in block style, with its keys reordered: nothing moved
    listed = yaml.safe_load(EQUIPMENT)
    listed["equipment"] = [dict(reversed(list(e.items()))) for e in listed["equipment"]]
    (unit / "equipment" / "equipment-list.yaml").write_text(
        yaml.safe_dump(listed, sort_keys=False, default_flow_style=False)
    )
    git(unit, "commit", "-qam", "list reformatted")

    def changed() -> dict:
        result = runner.invoke(app, ["impact", "--json"])
        return {
            f["file"]: f
            for f in json.loads(result.output)["findings"]
            if f["rule"] == "cheme.upstream-changed"
        }

    assert changed() == {}
    listed["equipment"][0]["design_pressure_barg"] = 170
    (unit / "equipment" / "equipment-list.yaml").write_text(yaml.safe_dump(listed))
    git(unit, "commit", "-qam", "V-501 re-rated")
    found = changed()
    assert list(found) == ["equipment/datasheets/V-501.yaml"]
    assert "item V-501" in found["equipment/datasheets/V-501.yaml"]["message"]
