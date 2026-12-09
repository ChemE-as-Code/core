"""The aerobic fermenter design check (``fermenter:``, ``cheme process fermenter``, ADR 0082,
core#449).

Hand calculations (not values computed with the code). Glucose C6H12O6 (180.156 kg/kmol), NH3,
O2, CO2, H2O and the biomass CH1.8O0.5N0.2 (24.63 kg per C-mol, ash-free) at Y_x/s 0.5 g/g:
1 kmol glucose gives 90.078 kg = 3.657247 C-mol cells, and the element balance

- C: 6 = 3.657247 + CO2, CO2 = 2.342753
- N: NH3 = 0.2 x 3.657247 = 0.731449
- H: 12 + 3 NH3 = 1.8 x 3.657247 + 2 H2O, H2O = 3.805652
- O: 6 + 2 O2 = 0.5 x 3.657247 + 2 CO2 + H2O, O2 = 2.159891

so RQ = 2.342753 / 2.159891 = 1.08466. The complete oxidation of glucose (maintenance) takes
6 O2 and gives 6 CO2 and 6 H2O per kmol.

The yields, titre, kLa, power and cooling of the worked example (examples/process-fermenter)
are FIXTURES, not sourced fermentation data.
"""

from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from chemeascode.domains.chemistry.evidence import Observation
from chemeascode.domains.process.fermenter import (
    HEAT_PER_O2,
    FermenterError,
    OutOfRange,
    close_balance,
    fermenter_report,
    henry_o2,
    solve,
    unit_findings,
)
from chemeascode.domains.process.schema import Component, Fermenter

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "process-fermenter"

GLUCOSE_GROWTH = {"O2": 2.159891, "CO2": 2.342753, "NH3": 0.731449, "H2O": 3.805652}


def _components(ash: float = 0.0) -> dict[str, Component]:
    lump = {"ash": ash, "source": "test"}
    rows = [
        {"id": "GLC", "name": "glucose", "formula": "C6H12O6", "molar_mass": 180.156},
        {"id": "NH3", "name": "ammonia", "formula": "NH3", "molar_mass": 17.031},
        {"id": "O2", "name": "oxygen", "formula": "O2", "molar_mass": 31.998},
        {"id": "CO2", "name": "carbon dioxide", "formula": "CO2", "molar_mass": 44.009},
        {
            "id": "H2O",
            "name": "water",
            "formula": "H2O",
            "molar_mass": 18.015,
            # NIST WebBook, Stull (1947): log10(P/bar) = 4.6543 - 1435.264 / (T - 64.848)
            "vapour_pressure": {
                "a": 4.6543,
                "b": 1435.264,
                "c": -64.848,
                "provenance": "given",
            },
        },
        {
            "id": "X",
            "name": "biomass",
            "formula": "CH1.8O0.5N0.2",
            "molar_mass": 24.63,
            "elemental_composition": lump,
        },
        {"id": "B12", "name": "cobalamin", "formula": "C63H88CoN14O14P", "molar_mass": 1355.38},
        {"id": "GLA", "name": "gluconic acid", "formula": "C6H12O7", "molar_mass": 196.155},
    ]
    return {r["id"]: Component.model_validate(r) for r in rows}


def _formulas(components: dict[str, Component]) -> dict[str, str]:
    return {k: c.balance_formula() for k, c in components.items()}


def _spec(**changes) -> Fermenter:
    base = {
        "mode": "batch",
        "duration": 10,
        "volume": {"initial": 10, "final": 10},
        "temperature": 303.15,
        "pressure": 101.325,
        "components": {"substrate": "GLC", "nitrogen": "NH3", "biomass": "X"},
        "biomass": {"initial": 0.0, "final": 10.0},
        "yields": {"biomass": 0.5, "provenance": "assumed"},
        "oxygen": {"critical": 0.02},
        "air": {"transfer_efficiency": 0.2},
        "provenance": "assumed",
    }
    for key, value in changes.items():
        base[key] = value
    return Fermenter.model_validate(base)


def _solve(spec: Fermenter, ash: float = 0.0) -> dict:
    comps = _components(ash)
    return solve(spec, comps, _formulas(comps))


def test_black_box_balance_of_glucose_growth_closes_by_hand():
    comps = _components()
    atoms = {
        "substrate": {"C": 6, "H": 12, "O": 6, "N": 0},
        "biomass": {"C": 1, "H": 1.8, "O": 0.5, "N": 0.2},
        "nitrogen": {"C": 0, "H": 3, "O": 0, "N": 1},
        "oxygen": {"C": 0, "H": 0, "O": 2, "N": 0},
        "carbon_dioxide": {"C": 1, "H": 0, "O": 2, "N": 0},
        "water": {"C": 0, "H": 2, "O": 1, "N": 0},
    }
    assert comps["X"].ash() == 0.0
    found = close_balance(atoms, 1.0, 90.078 / 24.63)
    assert found["oxygen"] == pytest.approx(GLUCOSE_GROWTH["O2"], rel=1e-5)
    assert found["carbon_dioxide"] == pytest.approx(GLUCOSE_GROWTH["CO2"], rel=1e-5)
    assert found["nitrogen"] == pytest.approx(GLUCOSE_GROWTH["NH3"], rel=1e-5)
    assert found["water"] == pytest.approx(GLUCOSE_GROWTH["H2O"], rel=1e-5)
    burn = close_balance(atoms, 1.0)
    assert (burn["oxygen"], burn["carbon_dioxide"], burn["water"]) == pytest.approx((6, 6, 6))


def test_batch_without_maintenance_gives_substrate_o2_rq_and_our():
    # 100 kg cells over 10 h in 10 m3: 200 kg glucose = 1.110149 kmol
    sol = _solve(_spec())
    kmol = 200.0 / 180.156
    b = sol["balance"]
    assert b["substrate_kg"] == pytest.approx(200.0)
    assert b["oxygen_kmol"] == pytest.approx(GLUCOSE_GROWTH["O2"] * kmol, rel=1e-5)
    assert b["rq"] == pytest.approx(1.08466, rel=1e-4)
    assert b["nitrogen_source_kg"] == pytest.approx(GLUCOSE_GROWTH["NH3"] * kmol * 17.031, 1e-5)
    our = 1000 * GLUCOSE_GROWTH["O2"] * kmol / 10 / 10  # mol/(m3 h), constant rate
    assert sol["oxygen"]["our_peak"] == pytest.approx(our, rel=1e-5)
    assert sol["oxygen"]["our_mean"] == pytest.approx(our, rel=1e-5)
    assert b["carbon_to_biomass"] + b["carbon_to_co2"] == pytest.approx(1.0)
    # metabolic heat 460 kJ/mol O2
    assert sol["heat"]["metabolic_gj"] == pytest.approx(
        HEAT_PER_O2 * GLUCOSE_GROWTH["O2"] * kmol / 1000, rel=1e-5
    )


def test_ash_of_the_dry_cells_is_taken_off_the_balance():
    sol = _solve(_spec(), ash=0.05)
    assert sol["balance"]["biomass_ash_free_kg"] == pytest.approx(95.0)
    assert sol["balance"]["oxygen_kmol"] > _solve(_spec())["balance"]["oxygen_kmol"]


def test_maintenance_adds_substrate_oxidised_to_co2_by_pirt():
    # fed-batch 5 -> 10 m3, cells 1 -> 10 kg/m3 (5 -> 100 kg) over 10 h, linear:
    # integral X V dt = 10 (5 + 100) / 2 = 525 kg h; m_s 0.04 -> 21 kg glucose oxidised
    spec = _spec(
        mode="fed-batch",
        volume={"initial": 5, "final": 10},
        biomass={"initial": 1.0, "final": 10.0},
        yields={"biomass": 0.5, "maintenance": 0.04, "provenance": "assumed"},
    )
    sol = _solve(spec)
    b = sol["balance"]
    assert b["substrate_growth_kg"] == pytest.approx(190.0)
    assert b["substrate_maintenance_kg"] == pytest.approx(21.0)
    growth = 190.0 / 180.156
    assert b["oxygen_kmol"] == pytest.approx(
        GLUCOSE_GROWTH["O2"] * growth + 6 * 21.0 / 180.156, rel=1e-5
    )
    # growth part constant over the 10 h; maintenance of 5 kg cells in 5 m3 at the start, of
    # 100 kg in 10 m3 at the end: 46.9 against 36.1 mol/(m3 h), the start is the peak
    o2_start = GLUCOSE_GROWTH["O2"] * growth / 10 + 6 * 0.04 * 5 / 180.156
    o2_end = GLUCOSE_GROWTH["O2"] * growth / 10 + 6 * 0.04 * 100 / 180.156
    assert 1000 * o2_start / 5 > 1000 * o2_end / 10
    assert sol["oxygen"]["our_peak"] == pytest.approx(1000 * o2_start / 5, rel=1e-5)
    assert sol["oxygen"]["o2_rate_peak"] == pytest.approx(o2_end, rel=1e-5)


def test_fed_batch_peak_our_is_at_the_smallest_volume():
    # no maintenance: 1.110149 kmol glucose grown at a constant rate over 10 h while the broth
    # goes 7 -> 10 m3; the same kmol/h O2 in 7 m3 is the peak, not the end's 10 m3
    sol = _solve(_spec(mode="fed-batch", volume={"initial": 7, "final": 10}))
    o2 = GLUCOSE_GROWTH["O2"] * 200.0 / 180.156 / 10
    assert sol["oxygen"]["our_peak"] == pytest.approx(1000 * o2 / 7, rel=1e-5)
    assert sol["oxygen"]["volume_at_peak"] == pytest.approx(7.0)


def test_required_kla_is_the_largest_over_all_segment_ends():
    # fixed air (vvm 0.04 on 10 m3): the outlet O2 falls with the kmol/h taken up, so segment 2
    # (lower OUR per m3, more kmol/h) needs more kLa than segment 1 at the peak OUR
    spec = _spec(
        mode="fed-batch",
        duration=19,
        volume={"initial": 4, "final": 10},
        profile=[[6.6, 0.3], [12.4, 0.7]],
        air={"vvm": 0.04},
    )
    sol = _solve(spec)
    t = 303.15
    p_w = 100 * 10 ** (4.6543 - 1435.264 / (t - 64.848))
    henry = 1.3e-5 * math.exp(1500 * (1 / t - 1 / 298.15))
    flow = 0.04 * 10 * 60 / 22.414  # kmol/h
    total = GLUCOSE_GROWTH["O2"] * 200.0 / 180.156
    r1, r2 = 0.3 * total / 6.6, 0.7 * total / 12.4
    ends = [(r1, 4.0), (r1, 5.8), (r2, 5.8), (r2, 10.0)]

    def kla(rate: float, vol: float) -> float:
        y_out = (flow * 0.2095 - rate) / (flow - rate + 1.08466 * rate)
        return 1000 * rate / vol / (henry * y_out * (101.325 - p_w) * 1000 - 0.02)

    assert sol["oxygen"]["our_peak"] == pytest.approx(1000 * r1 / 4.0, rel=1e-5)
    assert kla(r2, 5.8) > kla(r1, 4.0)  # 309 against 262 1/h
    assert sol["oxygen"]["kla_required"] == pytest.approx(max(kla(*e) for e in ends), rel=1e-4)


def test_profile_sets_the_peak_our():
    flat = _solve(_spec())
    shaped = _solve(_spec(profile=[[4, 0.2], [6, 0.8]]))
    # 0.8 of the growth in 6 h: 0.8 / 6 against 1 / 10 of the flat rate
    assert shaped["oxygen"]["our_peak"] == pytest.approx(
        flat["oxygen"]["our_peak"] * (0.8 / 6) / 0.1, rel=1e-6
    )
    assert shaped["balance"]["oxygen_kmol"] == pytest.approx(flat["balance"]["oxygen_kmol"])


def test_required_kla_from_henry_and_the_outlet_gas():
    sol = _solve(_spec())
    ox, ae = sol["oxygen"], sol["aeration"]
    t = 303.15
    p_w = 100 * 10 ** (4.6543 - 1435.264 / (t - 64.848))  # kPa
    henry = 1.3e-5 * math.exp(1500 * (1 / t - 1 / 298.15))
    assert henry_o2(t) == pytest.approx(henry)
    o2 = ox["o2_rate_peak"]
    co2 = o2 * 1.08466
    air = o2 / (0.2095 * 0.2)  # kmol/h at 20 % transfer
    y_out = (air * 0.2095 - o2) / (air - o2 + co2)
    c_out = henry * y_out * (101.325 - p_w) * 1000
    assert ox["y_o2_out"] == pytest.approx(y_out, rel=1e-4)
    assert ox["c_star_out"] == pytest.approx(c_out, rel=1e-4)
    assert ox["kla_required"] == pytest.approx(ox["our_peak"] / (c_out - 0.02), rel=1e-4)
    assert ae["transfer_efficiency_peak"] == pytest.approx(0.2)
    assert ae["vent_water_kg"] == pytest.approx(
        (ae["air_kmol"] - sol["balance"]["oxygen_kmol"] + sol["balance"]["carbon_dioxide_kmol"])
        * p_w
        / (101.325 - p_w)
        * 18.015,
        rel=1e-6,
    )


def test_oxygen_solubility_is_of_the_textbook_order():
    # air at 37 degC and 1 atm: of the order 0.2 mmol/L (Doran 2013, Ch. 10)
    c = henry_o2(310.15) * 0.2095 * (101325 - 6280)
    assert 0.19 < c < 0.23


@pytest.mark.parametrize(
    ("changes", "words"),
    [
        ({"yields": {"biomass": 1.3, "provenance": "assumed"}}, "carbon balance"),
        (
            {
                "components": {
                    "substrate": "GLC",
                    "nitrogen": "NH3",
                    "biomass": "X",
                    "product": "B12",
                },
                "titre": 0.1,
                "yields": {"biomass": 0.5, "product": 0.01, "provenance": "assumed"},
            },
            "trace_elements",
        ),
        (
            {"components": {"substrate": "GLC", "nitrogen": "NH3", "biomass": "NOPE"}},
            "no component",
        ),
        ({"biomass": {"initial": 10.0, "final": 10.0}}, "no growth"),
    ],
)
def test_balance_refusals(changes, words):
    with pytest.raises(FermenterError, match=words):
        _solve(_spec(**changes))


def test_trace_elements_let_a_cobalamin_balance_close():
    spec = _spec(
        components={"substrate": "GLC", "nitrogen": "NH3", "biomass": "X", "product": "B12"},
        titre=0.1,
        yields={"biomass": 0.5, "product": 0.01, "provenance": "assumed"},
        trace_elements=["Co", "P"],
    )
    b = _solve(spec)["balance"]
    assert b["product_kg"] == pytest.approx(1.0)
    assert b["substrate_growth_kg"] == pytest.approx(200.0 + 100.0)
    assert b["trace_elements"] == ["Co", "P"]


def test_a_product_more_oxidised_than_allowed_is_refused():
    # gluconic acid at 1.2 g/g of glucose alone: the balance would release O2
    spec = _spec(
        components={"substrate": "GLC", "nitrogen": "NH3", "biomass": "X", "product": "GLA"},
        biomass={"initial": 0.0, "final": 0.01},
        titre=100.0,
        yields={"biomass": 0.5, "product": 1.2, "provenance": "assumed"},
    )
    with pytest.raises(FermenterError):
        _solve(spec)


def test_out_of_range_temperature_and_pressure_are_refused():
    with pytest.raises(OutOfRange):
        henry_o2(340.0)
    hot = _solve(_spec(temperature=335.0))
    assert hot["oxygen"]["kla_required"] is None
    assert [r["rule"] for r in hot["refused"]] == ["-range"]
    high = _solve(_spec(pressure=1500.0))
    assert [r["rule"] for r in high["refused"]] == ["-range"]
    findings = unit_findings("F", {"problem": None, "solution": hot}, None)
    assert any(f.rule == "cheme.process-fermenter-range" and f.level == "error" for f in findings)


def test_findings_when_o2_transfer_or_heat_removal_limit():
    spec = _spec(
        kla={"value": 5, "provenance": "assumed"},
        cooling={"ua": 1, "delta_t": 1, "provenance": "assumed"},
        agitation={"power": 10, "provenance": "assumed"},
    )
    sol = _solve(spec)
    findings = unit_findings("F", {"problem": None, "solution": sol}, 3)
    rules = {(f.rule, f.level) for f in findings}
    assert ("cheme.process-fermenter-oxygen", "error") in rules
    assert ("cheme.process-fermenter-heat", "error") in rules
    assert sol["heat"]["duty_kw_peak"] == pytest.approx(sol["heat"]["metabolic_kw_peak"] + 10)
    ok = _solve(
        _spec(
            kla={"value": 1000, "provenance": "assumed"},
            cooling={"ua": 100, "delta_t": 20, "provenance": "assumed"},
        )
    )
    levels = {f.level for f in unit_findings("F", {"problem": None, "solution": ok}, 3)}
    assert "error" not in levels


def test_too_little_air_is_refused():
    sol = _solve(_spec(air={"vvm": 0.01}))
    assert sol["aeration"]["transfer_efficiency_peak"] > 1
    assert {r["rule"] for r in sol["refused"]} == {"-oxygen"}


@pytest.mark.parametrize(
    "changes",
    [
        {"oxygen": {"critical": 0.02, "saturation": 0.1}},
        {"oxygen": {}},
        {"air": {"vvm": 1, "transfer_efficiency": 0.2}},
        {"profile": [[5, 0.5], [5, 0.4]]},
        {"profile": [[5, 0.5], [4, 0.5]]},
        {"volume": {"initial": 10, "final": 12}},  # batch with a growing volume
        {"titre": 1.0},  # titre without product
        {"agitation": {"provenance": "given"}},
    ],
)
def test_schema_refuses_inconsistent_inputs(changes):
    with pytest.raises(ValidationError):
        _spec(**changes)


def test_worked_example_reports_per_batch(tmp_path, monkeypatch):
    """examples/process-fermenter: FIXTURE yields and titre, 70 -> 100 m3 over 190 h."""
    root = tmp_path / "plant"
    shutil.copytree(EXAMPLE, root)
    report = fermenter_report(root)
    assert report.loaded
    (unit,) = report.units
    sol = unit["solution"]
    assert sol is not None and not sol["refused"]
    # agitation 2 kW/m3 x 100 m3 = 200 kW for 190 h over 0.9 drive efficiency
    assert sol["agitation"]["shaft_kw"] == pytest.approx(200.0)
    assert sol["electricity"]["agitation_kwh"] == pytest.approx(200 * 190 / 0.9)
    # air 0.5 vvm on 100 m3: 3000 Nm3/h = 133.846 kmol/h; isentropic work from 101.325 to 250
    # kPa(a) at 293.15 K, kappa 1.4, efficiency 0.75
    flow = 3000 / 22.414
    work = 8.314462618 * 293.15 / (0.4 / 1.4) * ((250 / 101.325) ** (0.4 / 1.4) - 1) / 0.75
    assert sol["electricity"]["compressor_kwh"] == pytest.approx(work * flow * 190 / 3600)
    ox = sol["oxygen"]
    assert ox["kla_required"] < ox["kla_declared"]
    assert sol["heat"]["duty_kw_peak"] < sol["heat"]["cooling_kw"]
    assert sol["balance"]["product_kg"] == pytest.approx(20.0)
    assert sol["electricity"]["per_kg_product"] == pytest.approx(
        sol["electricity"]["total_kwh"] / 20.0
    )
    assert not [f for f in report.findings if f.level == "error"]

    from chemeascode.interfaces.cli import app

    monkeypatch.chdir(root)
    result = CliRunner().invoke(app, ["process", "fermenter"])
    assert result.exit_code == 0, result.output
    for words in ("OUR peak", "kLa required", "vvm", "P/V", "peak duty", "kWh per batch"):
        assert words in result.output
    result = CliRunner().invoke(app, ["process", "fermenter", "F1", "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["units"][0]["id"] == "F1"
    result = CliRunner().invoke(app, ["process", "fermenter", "NOPE"])
    assert result.exit_code == 2


def test_worked_example_fails_when_the_vessel_kla_is_too_low(tmp_path, monkeypatch):
    root = tmp_path / "plant"
    shutil.copytree(EXAMPLE, root)
    flowsheet = root / "process" / "flowsheet.yaml"
    text = flowsheet.read_text(encoding="utf-8")
    flowsheet.write_text(text.replace("kla: {value: 150,", "kla: {value: 60,"), encoding="utf-8")
    from chemeascode.interfaces.cli import app

    monkeypatch.chdir(root)
    result = CliRunner().invoke(app, ["process", "fermenter"])
    assert result.exit_code == 1
    assert "cheme.process-fermenter-oxygen" in result.output


def test_reaction_evidence_takes_bio_fields():
    obs = Observation.model_validate(
        {
            "id": "O1",
            "source": "S1",
            "route": "R1",
            "kind": "experiment",
            "bio": {
                "organism": "fixture strain",
                "mode": "fed-batch",
                "titre": {"value": 0.2, "unit": "g/L", "status": "reported"},
                "duration": {"value": 190, "unit": "h", "status": "reported"},
                "yield_xs": {"value": 0.5, "unit": "g/g", "status": "reported"},
                "scale": "120 m3",
                "medium": "glucose, corn steep liquor",
            },
        }
    )
    kinds = {tuple(path): kind for path, kind, _ in obs.values()}
    assert kinds[("bio", "duration")] == "time"
    assert kinds[("bio", "titre")] == "other"
