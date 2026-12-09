"""GMP facility utilities: cleanroom grades in ``layout/hvac.yaml`` (default air changes, the
rule ``layout-hvac-grade-air-changes``), the fan and thermal energy of the air handling units,
WFI and clean steam (``cheme assess facility-utilities``), the refusals outside the validity
ranges and the LCA overhead entries."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from chemeascode.domains.assessment.facility_utilities import (
    FACILITY_FILE,
    DegreeHours,
    OutOfRange,
    clean_steam_intensity,
    degree_hours,
    facility_utilities_report,
    unit_energy,
    utilities_table,
    wfi_intensity,
)
from chemeascode.domains.assessment.lca.schemas import Consumable
from chemeascode.domains.assessment.schemas import FacilityUtilities
from chemeascode.domains.spatial.hvac import cleanroom_table, grade_air_changes, hvac_findings
from chemeascode.domains.spatial.model import build_model, write_model
from chemeascode.domains.spatial.schemas import HvacRoom, HvacUnit, LayoutModelFile
from chemeascode.foundation.workspace import Workspace
from chemeascode.interfaces.cli import app
from tests.test_hvac_ducts import BUILDING, EQUIPMENT, LINES, PLACEMENT, SHEET, SITE

runner = CliRunner()

#: A small cleanroom: 8 x 6 x 3 m (144 m3) of grade C in the hall of test_hvac_ducts, at the
#: default air changes of its grade; the unit's fans at 1500 W/(m3/s) each.
HVAC = """\
units:
  - {id: AHU-1, building: H-1, position: [21, 7], rotation_deg: 90, intake: LV1, exhaust: LV2,
     sfp_w_per_m3s: 1500}
rooms:
  - {id: CR-1, building: H-1, unit: AHU-1, extent: [24, 4, 32, 10], height: 3, grade: C}
"""
#: Fixture climate: four hours, not real weather.
CLIMATE = "t_c,x_g_kg\n-2,2\n8,4\n18,8\n28,12\n"
FACILITY = """\
climate: {file: lca/climate.csv, source: "test fixture: four hours, not a real climate"}
heat_to_c: 18
cool_to_c: 20
humidity_min_g_kg: 6
humidity_max_g_kg: 10
batches_per_year: 100
cooling_cop: 4
wfi:
  - {id: WFI-1, route: med, m3_per_batch: 2}
clean_steam:
  - {id: CS-1, kg_per_year: 5000}
"""


@pytest.fixture
def cleanroom(plant: Path) -> Path:
    shutil.copy(SHEET, plant / "pid" / "P-01.xml")
    (plant / "equipment" / "equipment-list.yaml").write_text(EQUIPMENT)
    (plant / "piping" / "line-list.yaml").write_text(LINES)
    (plant / "layout" / "site-plan.yaml").write_text(SITE)
    (plant / "layout" / "equipment-placement.yaml").write_text(PLACEMENT)
    (plant / "layout" / "building.yaml").write_text(BUILDING)
    (plant / "layout" / "hvac.yaml").write_text(HVAC)
    (plant / "lca").mkdir(exist_ok=True)
    (plant / "lca" / "climate.csv").write_text(CLIMATE)
    (plant / FACILITY_FILE).write_text(FACILITY)
    workspace = Workspace(plant)
    write_model(workspace, build_model(workspace))
    return plant


# -- grades and air changes -------------------------------------------------------------------


def test_the_grade_table_maps_annex_1_and_its_air_changes_are_assumed():
    table = cleanroom_table()
    assert table["status"] == "ASSUMED"
    assert {g: (r["at_rest"], r["in_operation"]) for g, r in table["grades"].items()} == {
        "A": (5, 5),
        "B": (5, 7),
        "C": (7, 8),
        "D": (8, None),
    }
    assert grade_air_changes("D", None)["default"] == 20  # FDA 2004: at least 20 /h, ISO 8
    assert grade_air_changes(None, 7)["range"] == [20, 60]
    with pytest.raises(ValueError, match="unidirectional"):
        grade_air_changes("A", None)


def test_a_room_with_a_grade_needs_no_air_but_grade_a_gives_its_flow():
    room = HvacRoom.model_validate({"id": "R", "building": "B", "unit": "U", "grade": "C"})
    assert room.air_changes_per_h is None
    with pytest.raises(ValueError, match="unidirectional"):
        HvacRoom.model_validate({"id": "R", "building": "B", "unit": "U", "grade": "A"})
    HvacRoom.model_validate(
        {"id": "R", "building": "B", "unit": "U", "grade": "A", "flow_m3h": 3000}
    )
    with pytest.raises(ValueError, match="ISO 7 at rest"):
        HvacRoom.model_validate(
            {"id": "R", "building": "B", "unit": "U", "grade": "C", "iso_class": 8}
        )
    with pytest.raises(ValueError, match="or a grade"):
        HvacRoom.model_validate({"id": "R", "building": "B", "unit": "U"})
    for bad in ({"outdoor_air_fraction": 0}, {"heat_recovery": 0.95}):
        with pytest.raises(ValueError):
            HvacUnit.model_validate({"id": "U", "building": "B", "position": [0, 0], **bad})
    with pytest.raises(ValueError, match="not both"):
        HvacUnit.model_validate(
            {"id": "U", "building": "B", "position": [0, 0], "sfp_category": 4,
             "sfp_w_per_m3s": 1500}
        )  # fmt: skip


def test_the_model_carries_the_grade_and_the_default_air(cleanroom: Path):
    document = yaml.safe_load((cleanroom / "layout" / "plant-model.yaml").read_text())
    LayoutModelFile.model_validate(document)
    (room,) = document["hvac_rooms"]
    assert room["volume_m3"] == 144 and room["air_changes_per_h"] == 40
    assert room["supply_m3h"] == 5760
    assert (room["grade"], room["iso_class"], room["air_changes_source"]) == ("C", 7, "assumed")
    (unit,) = document["hvac_units"]
    assert unit["sfp_w_per_m3s"] == 1500 and "outdoor_air_fraction" not in unit
    assert not [f for f in hvac_findings(document) if "grade" in f.rule]


def test_air_changes_outside_the_grade_range_are_an_error_without_a_basis(cleanroom: Path):
    hvac = cleanroom / "layout" / "hvac.yaml"
    hvac.write_text(HVAC.replace("grade: C}", "grade: D, air_changes_per_h: 6}"))
    workspace = Workspace(cleanroom)
    (found,) = [f for f in hvac_findings(build_model(workspace).document) if "grade" in f.rule]
    assert (found.rule, found.level, found.ids) == (
        "cheme.layout-hvac-grade-air-changes",
        "error",
        ["CR-1"],
    )
    assert "15-30 /h" in found.message and found.hint
    hvac.write_text(
        HVAC.replace("grade: C}", "grade: D, air_changes_per_h: 6, basis: 'recovery test'}")
    )
    (found,) = [f for f in hvac_findings(build_model(workspace).document) if "grade" in f.rule]
    assert found.level == "warning"


# -- the calculation --------------------------------------------------------------------------


def test_fans_and_thermal_loads_of_a_unit():
    air = utilities_table()["air"]
    climate = DegreeHours(65700, 17520, 13140, 4380)
    unit = {"id": "AHU", "supply_m3h": 5760, "extract_m3h": 5760, "sfp_w_per_m3s": 1500}
    result = unit_energy(unit, 8760, climate)
    assert result.fan_kw == pytest.approx(4.8)  # 1500 W/(m3/s) x 3.2 m3/s
    assert result.fan_kwh == pytest.approx(4.8 * 8760)
    assert result.heating_kwh == pytest.approx(air["sensible_kj_per_m3_k"] * 1.6 * 65700)
    assert result.cooling_kwh == pytest.approx(1.23 * 1.6 * 17520)
    assert result.humidification_kwh == pytest.approx(3.01 * 1.6 * 13140)
    assert result.dehumidification_kwh == pytest.approx(3.01 * 1.6 * 4380)
    assert result.humidification_water_kg == pytest.approx(5760 * 1.2 * 13140 / 1000)
    assert any("once-through" in a for a in result.assumed)
    # recirculation and heat recovery shrink only the thermal loads
    half = unit_energy(unit | {"outdoor_air_fraction": 0.5, "heat_recovery": 0.5}, 8760, climate)
    assert half.fan_kwh == result.fan_kwh
    assert half.heating_kwh == pytest.approx(result.heating_kwh / 4)
    assert half.humidification_kwh == pytest.approx(result.humidification_kwh / 2)
    # no fan data: EN 16798-3 SFP 4, assumed; a category: its upper limit
    assert unit_energy(unit | {"sfp_w_per_m3s": None}, 8760, None).sfp_w_per_m3s == 2000
    assert unit_energy(unit | {"sfp_category": 2, "sfp_w_per_m3s": None}, 1, None).sfp_w_per_m3s
    assert unit_energy(unit | {"sfp_category": 2, "sfp_w_per_m3s": None}, 1, None).assumed == [
        "outdoor_air_fraction 1: once-through, as the ducts are sized (ASSUMED)"
    ]


def test_degree_hours_from_hourly_rows_scale_to_the_hours_of_operation():
    rows = [(-2.0, 2.0), (8.0, 4.0), (18.0, 8.0), (28.0, 12.0)]
    dh = degree_hours(rows, heat_to_c=18, cool_to_c=20, humidity_min_g_kg=6, humidity_max_g_kg=10)
    assert (dh.heating_kh, dh.cooling_kh) == (30 * 2190, 8 * 2190)
    assert (dh.humidification_g_kg_h, dh.dehumidification_g_kg_h) == (6 * 2190, 2 * 2190)
    assert degree_hours(rows, heat_to_c=18, cool_to_c=20, hours_per_year=4).heating_kh == 30


@pytest.mark.parametrize(
    "call",
    [
        lambda: degree_hours([(60.0, None)], heat_to_c=18, cool_to_c=20),
        lambda: degree_hours([(0.0, None)], heat_to_c=35, cool_to_c=36),
        lambda: degree_hours([(0.0, None)], heat_to_c=18, cool_to_c=20, humidity_min_g_kg=6),
        lambda: unit_energy(
            {"id": "U", "supply_m3h": 1, "extract_m3h": 1, "sfp_w_per_m3s": 9000}, 8760, None
        ),
        lambda: wfi_intensity("med", effects=12),
        lambda: wfi_intensity("membrane", recovery=0.99),
        lambda: wfi_intensity("vapour_compression", lift_k=30),
        lambda: clean_steam_intensity(pressure_bar_g=10),
        lambda: clean_steam_intensity(feed_c=99),
    ],
    ids=[
        "outdoor-60C",
        "setpoint",
        "humidity-without-x",
        "sfp",
        "med-effects",
        "ro-recovery",
        "vc-lift",
        "steam-pressure",
        "feed-temperature",
    ],
)
def test_values_outside_the_validity_ranges_are_refused(call):
    with pytest.raises(OutOfRange, match="outside|no x_g_kg"):
        call()


def test_wfi_and_clean_steam_per_unit():
    med = wfi_intensity("med")
    # six effects, plant steam at 3 bar(g), feed 20 C: (2675.6 - 84.2) / (6 x 2133.0) kg/kg
    assert med["steam_kg_per_m3"] == pytest.approx(1000 * (2675.6 - 84.2) / (6 * 2133.0))
    assert med["heat_kwh_per_m3"] == pytest.approx(med["steam_kg_per_m3"] * 2133.0 / 3600)
    assert med["electricity_kwh_per_m3"] == 0 and med["assumed"]
    vc = wfi_intensity("vapour_compression")
    assert vc["electricity_kwh_per_m3"] == pytest.approx(2256.4 * 8 / 373.15 / 0.6 / 3.6)
    ro = wfi_intensity("membrane", pressure_bar=10, pump_efficiency=0.8, recovery=0.8)
    assert ro["electricity_kwh_per_m3"] == pytest.approx(10e5 / 0.64 / 3.6e6 + 0.3)
    assert vc["electricity_kwh_per_m3"] > 10 * ro["electricity_kwh_per_m3"]
    steam = clean_steam_intensity()
    assert steam["heat_kwh_per_kg"] == pytest.approx((2738.2 - 84.2) / 0.95 / 3600)
    with pytest.raises(ValueError, match="route"):
        wfi_intensity("ion-exchange")


# -- the report and the command ---------------------------------------------------------------


def test_a_small_cleanroom_gives_airflow_fan_and_thermal_energy(cleanroom: Path):
    report = facility_utilities_report(cleanroom)
    assert report.loaded and report.findings == []
    (room,) = report.rooms
    assert room["supply_m3h"] == 5760 and room["grade"] == "C"
    (unit,) = report.units
    assert unit.fan_kwh == pytest.approx(4.8 * 8760)
    assert unit.heating_kwh == pytest.approx(1.23 * 1.6 * 65700)
    assert unit.cooling_kwh == pytest.approx(1.23 * 1.6 * 17520)
    wfi, steam = report.water
    assert (wfi.id, wfi.per_year, steam.per_year) == ("WFI-1", 200, 5000)
    totals = report.totals()
    cooling = unit.cooling_kwh + unit.dehumidification_kwh
    assert totals["electricity"] == pytest.approx(unit.fan_kwh + cooling / 4)
    assert totals["heat"] == pytest.approx(
        unit.heating_kwh + unit.humidification_kwh + wfi.heat_kwh + steam.heat_kwh
    )
    assert totals["cooling"] == 0  # the chillers' COP turned it into electricity
    assert report.per_batch()["heat"] == pytest.approx(totals["heat"] / 100)
    assert set(report.source.fingerprints) >= {
        FACILITY_FILE,
        "layout/plant-model.yaml",
        "lca/climate.csv",
    }
    for basis in ("year", "batch"):
        entries = report.lca_consumables(basis)
        assert [e["id"] for e in entries] == ["facility-electricity", "facility-heat"]
        for entry in entries:
            Consumable.model_validate(entry)
            assert entry["missing"] and entry["unit"] == "kWh"
    assert report.lca_consumables("batch")[1]["per_batch"] == pytest.approx(
        totals["heat"] / 100, abs=1e-3
    )


def test_refusals_and_missing_inputs_are_findings(cleanroom: Path):
    path = cleanroom / FACILITY_FILE
    path.write_text(
        FACILITY.replace("m3_per_batch: 2}", "m3_per_batch: 2, effects: 12}").replace(
            "cooling_cop: 4\n", "cooling_cop: 4\nunits: [AHU-9]\n"
        )
    )
    report = facility_utilities_report(cleanroom)
    found = {(f.rule, f.level, tuple(f.ids)) for f in report.findings}
    assert ("cheme.facility-out-of-range", "error", ("WFI-1",)) in found
    assert ("cheme.facility-input", "error", ("AHU-9",)) in found
    refused = next(f for f in report.findings if f.ids == ["WFI-1"])
    assert refused.line == 10 and refused.hint and "effects 12" in refused.message
    assert [w.id for w in report.water] == ["CS-1"]
    path.write_text("wfi:\n  - {id: W, route: med}\n")
    report = facility_utilities_report(cleanroom)
    assert not report.loaded
    assert [(f.rule, f.line) for f in report.findings] == [("cheme.facility-input", 2)]
    path.unlink()
    assert not facility_utilities_report(cleanroom).loaded
    with pytest.raises(ValueError, match="batches_per_year"):
        FacilityUtilities.model_validate({"clean_steam": [{"id": "C", "kg_per_batch": 1}]})


def test_the_command_prints_the_report(cleanroom: Path, monkeypatch):
    monkeypatch.chdir(cleanroom)
    report = facility_utilities_report(cleanroom)
    shown = runner.invoke(app, ["assess", "facility-utilities", "--json"])
    assert shown.exit_code == 0, shown.output
    data = json.loads(shown.output)
    assert data["totals_kwh_per_year"] == pytest.approx(report.totals())
    assert data["rooms"] == report.rooms
    markdown = runner.invoke(app, ["assess", "facility-utilities"])
    assert markdown.output == report.markdown() and "| CR-1 | AHU-1 | C | 7 |" in markdown.output
    lca = runner.invoke(app, ["assess", "facility-utilities", "--lca", "--basis", "batch"])
    assert yaml.safe_load(lca.output) == {"consumables": report.lca_consumables("batch")}
    assert runner.invoke(app, ["assess", "facility-utilities", "--basis", "week"]).exit_code == 2


def test_the_function_needs_neither_typer_nor_fastapi(cleanroom: Path, tmp_path: Path):
    code = (
        "import sys; from pathlib import Path\n"
        "from chemeascode.domains.assessment.facility_utilities import "
        "facility_utilities_report\n"
        f"r = facility_utilities_report(Path({str(cleanroom)!r}))\n"
        "assert r.loaded and r.units\n"
        "assert not {'typer', 'fastapi'} & set(sys.modules)\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True, cwd=tmp_path)


def test_a_refused_unit_names_its_line_in_the_hvac_file(cleanroom: Path):
    # review of #483: the refusal of an air handling unit had no line
    hvac = cleanroom / "layout" / "hvac.yaml"
    hvac.write_text("# the units\n" + HVAC.replace("sfp_w_per_m3s: 1500", "sfp_w_per_m3s: 99999"))
    workspace = Workspace(cleanroom)
    write_model(workspace, build_model(workspace))
    report = facility_utilities_report(cleanroom)
    (refused,) = [f for f in report.findings if f.ids == ["AHU-1"]]
    assert refused.rule == "cheme.facility-out-of-range" and refused.file == "layout/hvac.yaml"
    assert refused.line == 3


def test_batches_per_year_unlike_the_recipes_are_a_warning(tmp_path: Path):
    # review of #483: the facility's batches per year against process/recipe.yaml's (1000)
    from tests.test_assessment_tea import EXAMPLE
    from tests.test_tea_batch_costs import _recipe

    root = tmp_path / "batch"
    shutil.copytree(EXAMPLE, root)
    (root / "process/recipe.yaml").write_text(yaml.safe_dump(_recipe(), sort_keys=False))
    (root / "lca").mkdir(exist_ok=True)
    path = root / FACILITY_FILE
    path.write_text("cooling_cop: 4\nbatches_per_year: 1005\n")
    found = facility_utilities_report(root).findings
    assert not [f for f in found if f.ids == ["batches_per_year"]]  # within 1 %
    path.write_text("cooling_cop: 4\nbatches_per_year: 900\n")
    report = facility_utilities_report(root)
    (found,) = [f for f in report.findings if f.ids == ["batches_per_year"]]
    assert found.level == "warning" and found.line == 2 and found.hint
    assert "900" in found.message and "1000" in found.message
    assert "process/recipe.yaml" in report.source.fingerprints
