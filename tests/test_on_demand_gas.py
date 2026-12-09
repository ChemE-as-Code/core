"""ADR 0087: a gas fed on demand at constant pressure (``dosing.on_demand``), its uptake
``min(kinetic demand, kLa (c* - c_L))``, the hydrogen drawn and its peak, the share of the
batch the gas-liquid transfer limits, and the hazard flag ``feed_limited_by``. The example
``examples/process-hydrogenation`` is a FIXTURE (illustrative kinetics and kLa)."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from chemeascode.domains.process.model import load as load_process
from chemeascode.domains.process.schema import Batch, Dosing
from chemeascode.domains.process.stirred_tank import (
    TankError,
    dissolved_gas,
    solve_node,
    tank_inlet,
)
from chemeascode.domains.safety.reaction_hazards import screen
from chemeascode.foundation.workspace import Workspace
from chemeascode.project.validate import validate_workspace

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/process-hydrogenation"
HENRY = {"points": [[298.15, 7.0949e6]], "provenance": "given", "source": "fixture"}
GAS = {"gas": "H2", "pressure": 1000, "kla": 1.0, "henry": HENRY, "provenance": "assumed"}


def _solve(kla: float | None = None, supply: float | None = None):
    process, _ = load_process(EXAMPLE)
    node = process.nodes["R1"]
    if kla is not None:
        dose = node.batch.dosing[1]
        spec = dose.on_demand.model_copy(update={"kla": kla})
        doses = [node.batch.dosing[0], dose.model_copy(update={"on_demand": spec})]
        node = node.model_copy(update={"batch": node.batch.model_copy(update={"dosing": doses})})
    inlets = [
        s
        for s in process.flowsheet.streams
        if (end := process.ends(s)[1]) is not None and end.node == "R1"
    ]
    if supply is not None:
        s3 = next(s for s in inlets if s.id == "S3")
        state = s3.state["design"]
        state.flow = state.flow.model_copy(update={"value": supply})
    return solve_node(process, node, tank_inlet(node, inlets), "design")[0]


def _copy(tmp_path: Path, kla: float) -> Path:
    root = tmp_path / "plant"
    shutil.copytree(EXAMPLE, root)
    path = root / "process/flowsheet.yaml"
    path.write_text(path.read_text().replace("kla: 1.0", f"kla: {kla}"))
    return root


def test_the_schema_takes_one_gas_on_demand_instead_of_a_schedule():
    dose = Dosing(stream="S3", on_demand=GAS)
    assert dose.segments() == []
    with pytest.raises(ValidationError, match="no time or profile"):
        Dosing(stream="S3", time=10, on_demand=GAS)
    with pytest.raises(ValidationError, match="absorbed share"):
        Dosing(stream="S3", absorbed=0.5, on_demand=GAS)
    with pytest.raises(ValidationError, match="one gas fed on demand"):
        Batch(
            dosing=[{"stream": "A", "on_demand": GAS}, {"stream": "B", "on_demand": GAS}],
            time=10,
            provenance="assumed",
        )
    with pytest.raises(ValidationError, match="isothermal"):
        Batch(
            dosing=[{"stream": "A", "on_demand": GAS}],
            time=10,
            heat="adiabatic",
            provenance="assumed",
        )
    with pytest.raises(ValidationError, match="time or target"):
        Batch(dosing=[{"stream": "A", "on_demand": GAS}], provenance="assumed")
    assert "on_demand" not in Dosing(stream="S2", time=10).model_dump()  # fingerprint kept


def test_dissolved_gas_balances_transfer_and_demand():
    # first order in the dissolved gas: k n = kla (n* - n), n = kla n* / (k + kla)
    n, uptake, limited = dissolved_gas(lambda n: 3.0 * n, 1.0, 2.0)
    assert n == pytest.approx(0.5, rel=1e-8)
    assert uptake == pytest.approx(1.5, rel=1e-8)
    assert limited  # the demand of a saturated liquid (6) above the transfer's capacity (2)
    n, uptake, limited = dissolved_gas(lambda n: 0.5 * n, 1.0, 2.0)
    assert not limited and uptake == pytest.approx(2.0 / 1.5 * 0.5, rel=1e-8)
    # zero order above the capacity: an empty liquid, the uptake the capacity
    assert dissolved_gas(lambda n: 5.0, 1.0, 2.0) == (0.0, 2.0, True)
    # zero order below it: the liquid stays partly saturated, the uptake the demand
    n, uptake, limited = dissolved_gas(lambda n: 1.0, 1.0, 2.0)
    assert (n, uptake, limited) == (pytest.approx(1.0), pytest.approx(1.0), False)
    assert dissolved_gas(lambda n: 0.0, 1.0, 2.0) == (2.0, 0.0, False)


def test_kinetic_control_draws_the_stoichiometric_hydrogen_and_reports_its_peak():
    solved = _solve()
    gas = solved.on_demand
    assert gas["gas"] == "H2" and gas["feed_limited_by"] is None
    assert gas["gas_limited_fraction"] == 0.0
    assert gas["drawn_kmol_h"] == pytest.approx(6.0, rel=1e-3)  # 3 H2 per nitro, 2 kmol
    assert gas["drawn_kg_h"] == pytest.approx(6.0 * 2.016, rel=1e-3)
    # the peak follows the nitro dose: 3 x 2 kmol over 2 h
    assert gas["peak_kmol_s"] == pytest.approx(6.0 / 7200.0, rel=0.02)
    assert gas["peak_kg_h"] == pytest.approx(gas["peak_kmol_s"] * 3600 * 2.016)
    assert gas["peak_kmol_s_m3"] > 0 and gas["profile"]
    assert solved.outlet["NITRO"] < 1e-6 and solved.outlet["TRIS"] == pytest.approx(2.0, 1e-4)
    assert solved.outlet.get("H2", 0.0) < 1e-6  # all drawn reacted
    assert solved.max_accumulation < 0.02
    assert "H2" not in solved.dosed_reactants


def test_transfer_control_limits_the_reaction_and_the_nitro_compound_accumulates():
    kinetic = _solve()
    mixed = _solve(kla=0.3)
    limited = _solve(kla=0.05)
    # switches: kinetic, then transfer-limited part of the batch, then throughout
    assert 0.2 < mixed.on_demand["gas_limited_fraction"] < 0.8
    assert mixed.on_demand["feed_limited_by"] == "H2"
    states = {p["gas_limited"] for p in mixed.on_demand["profile"]}
    assert states == {True, False}
    assert limited.on_demand["gas_limited_fraction"] > 0.9
    # the uptake is capped by kLa c* V_L: the peak falls, the nitro compound accumulates
    assert limited.on_demand["peak_kmol_s"] < 0.5 * kinetic.on_demand["peak_kmol_s"]
    assert limited.max_accumulation > 10 * kinetic.max_accumulation
    # the cooling failure leaves the hydrogen open: the accumulated nitro raises the MTSR
    assert limited.cooling_failure[2] > kinetic.cooling_failure[2] + 100
    # what is not drawn leaves with the liquid (no vent), noted
    assert limited.on_demand["drawn_kmol_h"] < 3.0
    assert limited.outlet["H2"] == pytest.approx(6.0 - limited.on_demand["drawn_kmol_h"])
    assert any("the rest leaves with the liquid" in n for n in limited.notes)


def test_a_batch_drawing_more_than_its_supply_is_refused():
    with pytest.raises(TankError, match="more than its stream supplies"):
        _solve(supply=3.0)


def test_the_example_validates_clean_and_flags_a_gas_limited_batch(tmp_path):
    assert not [f for f in validate_workspace(Workspace(EXAMPLE)).findings if f.level != "info"]
    report = screen(EXAMPLE)
    (entry,) = report.entries
    assert entry.on_demand["feed_limited_by"] is None
    assert not [f for f in report.findings if f.rule == "cheme.reactor-hazard-gas-limited"]
    root = _copy(tmp_path, 0.05)
    report = screen(root)
    (entry,) = report.entries
    assert entry.on_demand["feed_limited_by"] == "H2"
    (found,) = [f for f in report.findings if f.rule == "cheme.reactor-hazard-gas-limited"]
    assert found.level == "warning" and found.line and found.hint
    assert '"on_demand"' in report.to_json()
    supply = [
        f
        for f in validate_workspace(Workspace(root)).findings
        if f.rule == "cheme.process-reactor" and "on demand" in f.message
    ]
    assert supply and supply[0].level == "warning" and "S3" in supply[0].hint


def test_reactors_report_names_the_gas_on_demand():
    from chemeascode.domains.process.reactors import kinetics_entry, kinetics_lines

    entry = kinetics_entry(_solve())
    assert "on_demand" in entry
    (line,) = [x for x in kinetics_lines(entry) if "on demand" in x]
    assert "drawn 6 kmol" in line and "peak" in line
    data = yaml.safe_load((EXAMPLE / "process/flowsheet.yaml").read_text())
    assert data["steps"][0]["batch"]["dosing"][1]["on_demand"]["gas"] == "H2"


def _recipe(root: Path, shortest: bool = False) -> None:
    """A recipe of two hours of the example's flows per batch (its slurry S4)."""
    jacket = {"u": 500, "coolant_temperature": 290, "provenance": "assumed"}
    recipe = {
        "schema": "cheme/recipe/v1",
        "kind": "recipe",
        "title": "hydrogenation",
        "batch_size": {"value": 2 * 1134.99, "unit": "kg", "stream": "S4", "provenance": "assumed"},
        "hours_per_year": {"value": 8000, "provenance": "assumed"},
        "unit_procedures": [
            {
                "id": "UP1",
                "unit": "HYDROGENATION",
                "vessel": {
                    "jacket": jacket | {"shortest_dosing": shortest},
                    "provenance": "assumed",
                },
                "operations": [
                    {"id": "charge", "kind": "charge", "duration": _hours(0.5)},
                    {"id": "react", "kind": "react", "from": "R1"},
                ],
            }
        ],
    }
    (root / "process/recipe.yaml").write_text(yaml.safe_dump(recipe, sort_keys=False))


def _hours(value: float) -> dict:
    return {"value": value, "unit": "h", "provenance": "assumed"}


def test_the_recipe_reports_the_gas_peak_per_batch_as_its_vents(tmp_path):
    # review of #483: the model's peak is per hour of charge; the recipe's figures per batch
    from chemeascode.domains.process.reactors import kinetics_entry, kinetics_lines
    from chemeascode.domains.process.recipe import recipe_report, recipe_text

    root = _copy(tmp_path, 1.0)
    _recipe(root)
    result = recipe_report(root)
    (gas,) = result.gases
    model = _solve().on_demand
    assert (gas.procedure, gas.unit, gas.gas) == ("UP1", "R1", "H2")
    assert gas.peak_rate == pytest.approx(2 * model["peak_kmol_s"], rel=1e-6)
    assert gas.peak_kg_h == pytest.approx(2 * model["peak_kg_h"], rel=1e-6)
    assert gas.kmol == pytest.approx(2 * model["drawn_kmol_h"], rel=1e-6)
    assert "H2 on demand to R1 (UP1): peak" in recipe_text(result)
    assert "per batch" in recipe_text(result)
    assert result.as_dict()["gases"][0]["peak_kg_h"] == gas.peak_kg_h
    (line,) = [x for x in kinetics_lines(kinetics_entry(_solve())) if "on demand" in x]
    assert "kg/h) per hour of charge" in line


def test_a_semibatch_fed_only_on_demand_has_no_shortest_dosing(tmp_path):
    # review of #483: no dosing time to shorten when the gas follows its uptake
    from chemeascode.domains.process.recipe import recipe_report, recipe_text

    root = _copy(tmp_path, 1.0)
    path = root / "process/flowsheet.yaml"
    # the nitro solution charged with the water: the hydrogen is the only dose
    text = path.read_text().replace("        - {stream: S2, time: 7200}\n", "")
    text = re.sub(r"  - id: S2\n.*?(?=  - id: S3\n)", "", text, flags=re.S)
    text = text.replace("flow: {value: 30.17,", "flow: {value: 47.17,").replace(
        "{H2O: 0.994365, NI: 0.005635}", "{H2O: 0.953996, NI: 0.003604, NITRO: 0.0424}"
    )
    path.write_text(text)
    _recipe(root, shortest=True)
    result = recipe_report(root)
    (limit,) = result.dosing
    assert limit.shortest is None and limit.runs == 0
    assert "fed on demand" in limit.reason and "kLa" in limit.reason
    assert "none: every dose is fed on demand" in recipe_text(result)
