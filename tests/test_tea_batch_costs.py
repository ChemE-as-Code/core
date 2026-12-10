"""TEA for low-volume batch products (core#456, ADR 0089): batch plant cost classes of the
equipment estimate, labour from the recipe's operator-hours per batch, QC/QA as a share of the
operating labour by facility class, and the cost per kg at a campaign's share of the year.

The small batch plant is a fixture: ``examples/process-blocks`` (its product S3 400 kg/h) with
a one-unit recipe of 8 h per batch of 3200 kg, 1000 batches in 8000 h (as ``test_recipe``).
Every number below is a test value, not a price.
"""

from __future__ import annotations

import math
import shutil
from pathlib import Path

import pytest
import yaml

from chemeascode.domains.assessment.equipment_cost import (
    capcost,
    choose,
    estimate_equipment,
    purchased_cost,
)
from chemeascode.domains.assessment.schemas import CostBasis
from chemeascode.domains.assessment.tea import model
from chemeascode.domains.assessment.tea.model import Line, Premises, evaluate
from chemeascode.domains.assessment.tea.report import tea_report
from chemeascode.domains.assessment.tea.schemas import Batch, FixedOpex
from chemeascode.domains.equipment.schemas.equipment import EquipmentList
from chemeascode.domains.process.recipe import recipe_report, recipe_text
from tests.test_assessment_tea import EXAMPLE, _v, premises, write


def _hours(value):
    return {"value": value, "unit": "h", "provenance": "assumed"}


def _recipe(operators: dict[str, float] | None = None) -> dict:
    operators = operators or {}
    ops = [("charge", "charge", 1), ("run", "other", 6), ("clean", "clean", 1)]
    return {
        "schema": "cheme/recipe/v1",
        "kind": "recipe",
        "batch_size": {"value": 3200, "unit": "kg", "stream": "S3", "provenance": "assumed"},
        "hours_per_year": {"value": 8000, "provenance": "assumed"},
        "unit_procedures": [
            {
                "id": "SEPARATE",
                "unit": "SEP",
                "operations": [
                    {
                        "id": op,
                        "kind": kind,
                        "duration": _hours(h),
                        **({"operators": operators[op]} if op in operators else {}),
                    }
                    for op, kind, h in ops
                ],
            }
        ],
    }


@pytest.fixture
def plant(tmp_path: Path) -> Path:
    """The batch plant fixture: 1000 batches of 8 h a year (see the module docstring)."""
    root = tmp_path / "batch"
    shutil.copytree(EXAMPLE, root)
    recipe = _recipe({"charge": 2, "run": 0.5, "clean": 2})  # 2 + 3 + 2 = 7 operator-h
    (root / "process/recipe.yaml").write_text(yaml.safe_dump(recipe, sort_keys=False))
    return root


def _batch_tea(**fixed) -> dict:
    data = premises()
    data["operation"]["batch"] = {"recipe": True, "source": "process/recipe.yaml"}
    data["fixed_opex"] = {"maintenance": _v(0.03), **fixed}
    return data


def opex(report, title_start: str):
    return next(line for line in report.opex if line.title.startswith(title_start))


# -- (a) cost classes ------------------------------------------------------------------------


BATCH_ROWS = (
    "reactor_jacketed_agitated",
    "reactor_jacketed_nonagitated",
    "reactor_autoclave",
    "crystallizer_batch",
    "dryer_tray",
    "filter_plate_frame",
    "filter_leaf",
)


def test_batch_rows_are_turton_rows_with_two_transcriptions_and_no_module_factor():
    data = capcost()
    for name in BATCH_ROWS:
        row = data["correlations"][name]
        assert row["table"] == "A.1" and "OpenPyTEA" in row["check"] and "difflow" in row["check"]
        # no bare module factor was cross-checked: purchased cost only
        assert name not in data.get("bare_module", {})


def test_hand_calculated_jacketed_agitated_reactor_and_its_range():
    # 2 m3: log10 Cp0 = 4.1052 + 0.5320 x 0.30103 - 0.0005 x 0.30103^2 (USD, CEPCI 397)
    x = math.log10(2.0)
    expected = 10 ** (4.1052 + 0.5320 * x - 0.0005 * x * x)
    assert purchased_cost("reactor_jacketed_agitated", 2.0) == pytest.approx(expected, rel=1e-12)
    assert expected == pytest.approx(18_421, rel=1e-4)  # 10^4.26530
    sheets = {}
    items = [
        {"tag": "R-1", "type": "JacketedAgitatedReactor", "material": "SS 316L"},
        {"tag": "R-2", "type": "JacketedAgitatedReactor", "material": "SS 316L"},
    ]
    basis = CostBasis.model_validate(
        {
            "items": [
                {"tag": "R-1", "size": 2.0, "size_source": "recipe vessel 2 m3"},
                {"tag": "R-2", "size": 0.05, "size_source": "a 50 L reactor"},
            ]
        }
    )
    result = estimate_equipment(EquipmentList.model_validate({"equipment": items}), sheets, basis)
    r1, r2 = result.lines
    assert r1.correlation == "reactor_jacketed_agitated" and r1.status == "purchased only"
    assert r1.cp0_base == pytest.approx(expected) and r1.bare_module is None
    # below 0.1 m3: refused, not extrapolated
    assert r2.status == "not covered" and r2.cp0_base is None
    assert any(
        f.rule == "cheme.estimate-equipment-range" and f.key == "R-2" for f in result.findings
    )


@pytest.mark.parametrize(
    ("cls", "corr"),
    [
        ("Autoclave", "reactor_autoclave"),
        ("JacketedAgitatedReactor", "reactor_jacketed_agitated"),
        ("JacketedStirredVessel", "reactor_jacketed_agitated"),
        ("JacketedNonAgitatedReactor", "reactor_jacketed_nonagitated"),
        ("BatchCrystallizer", "crystallizer_batch"),
        ("TrayDryer", "dryer_tray"),
        ("FilterPress", "filter_plate_frame"),
        ("LeafFilter", "filter_leaf"),
    ],
)
def test_batch_classes_choose_their_rows(cls, corr):
    assert choose(cls, None)[0] == corr


@pytest.mark.parametrize(
    "cls",
    [
        "GlassLinedReactor",
        "Fermenter",
        "Bioreactor",
        "NutscheFilterDryer",
        "DiscStackCentrifuge",
        "ChromatographyColumn",
        "VacuumTrayDryer",
        "AgitatedVacuumDryer",
        "Crystallizer",
    ],
)
def test_batch_classes_without_a_checked_row_are_never_costed_as_a_vessel(cls):
    corr, why = choose(cls, None)
    assert corr is None and why


def test_the_vendor_quote_route_covers_every_class():
    items = [
        {"tag": "R-1", "type": "GlassLinedReactor"},
        {"tag": "Z-1", "type": "ChromatographySkid"},
        {"tag": "F-1", "type": "NutscheFilterDryer"},
    ]
    listed = EquipmentList.model_validate({"equipment": items})
    bare = estimate_equipment(listed, {}, None)
    assert {line.tag for line in bare.lines if line.status == "not covered"} == {
        "R-1",
        "Z-1",
        "F-1",
    }
    quoted = CostBasis.model_validate(
        {
            "items": [
                {
                    "tag": tag,
                    "cost": cost,
                    "currency": "EUR",
                    "year": 2026,
                    "status": "QUOTED",
                    "source": f"test quotation for {tag}",
                }
                for tag, cost in (("R-1", 250_000), ("Z-1", 400_000), ("F-1", 300_000))
            ]
        }
    )
    result = estimate_equipment(listed, {}, quoted)
    assert all(line.status == "project cost" for line in result.lines)
    assert not result.uncovered()


# -- (b) labour from the recipe's operator-hours ----------------------------------------------


def test_the_recipe_sums_its_operator_hours(plant: Path):
    result = recipe_report(plant)
    assert result.operator_hours == pytest.approx(2 * 1 + 0.5 * 6 + 2 * 1)
    assert "operator-hours per batch: 7 h" in recipe_text(result)
    assert not [f for f in result.findings if f.rule == "cheme.recipe-operators"]
    # one operation without operators: it counts none, and an info finding says so
    (plant / "process/recipe.yaml").write_text(
        yaml.safe_dump(_recipe({"charge": 2, "clean": 2}), sort_keys=False)
    )
    result = recipe_report(plant)
    assert result.operator_hours == pytest.approx(4)
    (found,) = [f for f in result.findings if f.rule == "cheme.recipe-operators"]
    assert found.level == "info" and found.ids == ["SEPARATE.run"]
    # a recipe without operators reports as before
    (plant / "process/recipe.yaml").write_text(yaml.safe_dump(_recipe(), sort_keys=False))
    result = recipe_report(plant)
    assert result.operator_hours is None and "operator_hours" not in result.as_dict()


def test_labour_per_batch_from_the_recipe(plant: Path):
    labour = {"recipe": True, "cost_per_hour": _v(50), "supervision": _v(0.2)}
    write(plant, _batch_tea(labour_per_batch=labour))
    report = tea_report(plant)
    assert report.loaded, [f.format() for f in report.findings]
    line = opex(report, "Operating labour (per batch)")
    # 7 operator-h x 50 EUR/h x 1.2 x 1000 batches
    assert line.per_year == pytest.approx(7 * 50 * 1.2 * 1000)
    assert "process/recipe.yaml" in line.basis
    assert report.premises.labour_per_batch == pytest.approx(7 * 50 * 1.2)
    assert float(report.baseline.fixed_cost[0]) == pytest.approx(
        7 * 50 * 1.2 * 1000 + 0.03 * float(report.baseline.fixed_capital[0])
    )
    assert "opex:labour" in report.premises.inputs()
    # given operator-hours instead of the recipe's
    labour = {"operator_hours": _v(10), "cost_per_hour": _v(50)}
    write(plant, _batch_tea(labour_per_batch=labour))
    assert opex(tea_report(plant), "Operating labour (per batch)").per_year == pytest.approx(
        10 * 50 * 1000
    )


def test_labour_per_batch_needs_operator_hours_and_a_batch(plant: Path):
    (plant / "process/recipe.yaml").write_text(yaml.safe_dump(_recipe(), sort_keys=False))
    write(plant, _batch_tea(labour_per_batch={"recipe": True, "cost_per_hour": _v(50)}))
    report = tea_report(plant)
    assert not report.loaded
    assert any(f.rule == "cheme.tea-labour-per-batch" for f in report.findings)
    data = premises()
    data["fixed_opex"]["labour_per_batch"] = {"operator_hours": _v(5), "cost_per_hour": _v(50)}
    write(plant, data)
    assert any(f.rule == "cheme.tea-labour-per-batch" for f in tea_report(plant).findings)
    with pytest.raises(ValueError, match="operator_hours or recipe"):
        FixedOpex.model_validate({"labour_per_batch": {"cost_per_hour": _v(50)}})
    with pytest.raises(ValueError, match="not both"):
        FixedOpex.model_validate(
            {
                "labour": {"operators": _v(5), "cost_per_operator": _v(60000)},
                "labour_per_batch": {"operator_hours": _v(5), "cost_per_hour": _v(50)},
            }
        )


def test_labour_per_batch_refuses_a_recipe_with_errors(plant: Path):
    # review of #483: a recipe that fails sums the operator-hours of what did evaluate only
    recipe = _recipe({"charge": 2, "run": 0.5, "clean": 2})
    ops = recipe["unit_procedures"][0]["operations"]
    ops.insert(2, {"id": "dose", "kind": "dose", "from": "NOPE", "operators": 1})
    (plant / "process/recipe.yaml").write_text(yaml.safe_dump(recipe, sort_keys=False))
    assert recipe_report(plant).operator_hours == pytest.approx(7)  # the partial sum
    data = _batch_tea(labour_per_batch={"recipe": True, "cost_per_hour": _v(50)})
    data["operation"]["batch"] = {"cycle_time": _v(8), "basis_hours": 8, "source": "fixture"}
    write(plant, data)
    report = tea_report(plant)
    assert not report.loaded
    (found,) = [f for f in report.findings if f.rule == "cheme.tea-labour-per-batch"]
    assert found.level == "error" and "error(s)" in found.message and "not known" in found.message
    assert found.file == "estimate/tea.yaml" and found.line and found.hint


def test_batch_labour_follows_the_load():
    batch = model.Batch(cycle_time=10.0, basis_hours=10.0)
    p = Premises(
        isbl=1000.0,
        main="product:P",
        hours=1000.0,
        life=3,
        discount_rate=0.1,
        lines=[Line("product:P", 1.0, 5.0, True, unit="kg")],
        batch=batch,
        labour_per_batch=20.0,
        ramp_up=[0.5],
    )
    o = evaluate(p)
    # 100 batches a year: 2000 at full load, 1000 in the half-load first year
    assert o.flows["fixed_cost"][0].tolist() == pytest.approx([0, 1000, 2000, 2000])
    assert evaluate(p, {"opex:labour": 2.0}).fixed_cost[0] == pytest.approx(4000)


# -- (c) QC/QA --------------------------------------------------------------------------------


def test_qc_qa_default_for_a_chemical_facility(plant: Path):
    labour = {"operator_hours": _v(10), "cost_per_hour": _v(50)}
    write(plant, _batch_tea(labour_per_batch=labour, qc_qa={"facility": "chemical"}))
    report = tea_report(plant)
    assert report.loaded, [f.format() for f in report.findings]
    qc = opex(report, "QC/QA")
    assert qc.per_year == pytest.approx(0.15 * 10 * 50 * 1000)
    assert qc.status == "ASSUMED" and "Peters" in qc.source
    assert report.inputs["opex:qc_qa"].status == "ASSUMED"
    assert any(f.rule == "cheme.tea-qc-qa" and f.level == "info" for f in report.findings)


def test_qc_qa_of_a_gmp_facility_is_given_never_defaulted(plant: Path):
    labour = {"operator_hours": _v(10), "cost_per_hour": _v(50)}
    write(plant, _batch_tea(labour_per_batch=labour, qc_qa={"facility": "biopharma"}))
    report = tea_report(plant)
    assert not report.loaded
    assert any(f.rule == "cheme.tea-qc-qa" and f.level == "error" for f in report.findings)
    qc = {"facility": "pharma", "share": _v(0.6, status="QUOTED")}
    write(plant, _batch_tea(labour_per_batch=labour, qc_qa=qc))
    report = tea_report(plant)
    assert report.loaded
    assert opex(report, "QC/QA").per_year == pytest.approx(0.6 * 10 * 50 * 1000)
    with pytest.raises(ValueError, match="share of the operating labour"):
        FixedOpex.model_validate({"qc_qa": {"facility": "chemical"}})


def test_qc_qa_on_the_headcount():
    p = Premises(
        isbl=0.0,
        main="product:P",
        hours=100.0,
        life=2,
        discount_rate=0.1,
        lines=[Line("product:P", 1.0, 5.0, True)],
        labour=1000.0,
        qc_qa=0.2,
    )
    assert evaluate(p).fixed_cost[0] == pytest.approx(1200)


# -- (d) the campaign ---------------------------------------------------------------------------


def _campaign(campaign=None, allocated=False, **extra) -> Premises:
    batch = model.Batch(cycle_time=8.0, basis_hours=8.0)
    values = dict(
        isbl=1.0e6,
        main="product:P",
        hours=8000.0,
        life=10,
        discount_rate=0.08,
        lines=[
            Line("product:P", 10.0, 50.0, True, unit="kg", saleable=True),
            Line("feed:F", 20.0, 2.0, False, unit="kg", category="feed"),
        ],
        batch=batch,
        maintenance=0.04,
        labour=2.0e5,
        labour_per_batch=100.0,
        campaign=campaign,
        campaign_allocated=allocated,
    )
    values.update(extra)
    return Premises(**values)


def test_the_campaign_takes_its_share_of_the_batches():
    full, half = evaluate(_campaign()), evaluate(_campaign(0.25))
    assert half.main_per_year[0] == pytest.approx(full.main_per_year[0] * 0.25)
    assert half.variable_cost[0] == pytest.approx(full.variable_cost[0] * 0.25)
    # the product bears the whole train: the cost per kg rises
    assert half.lcop[0] > full.lcop[0] * 1.5
    assert "operation:campaign" in _campaign(0.25).inputs()
    assert evaluate(_campaign(0.25), {"operation:campaign": 4.0}).lcop[0] == pytest.approx(
        full.lcop[0]
    )


def test_a_multipurpose_train_bears_its_share_only():
    full = evaluate(_campaign())
    shared = evaluate(_campaign(0.25, allocated=True))
    assert shared.fixed_capital[0] == pytest.approx(0.25 * full.fixed_capital[0])
    assert shared.fixed_cost[0] == pytest.approx(0.25 * full.fixed_cost[0])
    # everything in proportion: the cost per kg of a dedicated train at full use
    assert shared.lcop[0] == pytest.approx(full.lcop[0], rel=1e-9)


def test_the_campaign_in_the_report(plant: Path):
    data = _batch_tea()
    data["operation"]["batch"].update({"campaign": _v(0.4), "campaign_allocation": "share"})
    write(plant, data)
    report = tea_report(plant)
    assert report.loaded, [f.format() for f in report.findings]
    assert report.batches == pytest.approx(400)
    assert report.operation()["campaign"] == 0.4
    assert report.operation()["campaign_allocation"] == "share"
    assert "campaign 0.4 of the year (bearing its share)" in report.premises_of_basis()["operation"]
    with pytest.raises(ValueError, match="needs a campaign"):
        Batch.model_validate({"recipe": True, "campaign_allocation": "share", "source": "abc"})
