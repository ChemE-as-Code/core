"""Bioprocess recipes (ADR 0090): a seed train of vessels counted in the cycle, in situ and
continuous sterilisation and steam-in-place with their steam per batch, cleaning uses, and
media, buffers and cleaning solutions made up from process/solutions.yaml.

Every figure here is a test fixture (volumes, jacket, metal, concentrations), not a design
value; the molar masses are the components' usual ones."""

import copy
import math

import pytest
import yaml
from typer.testing import CliRunner

from chemeascode.domains.process.model import load
from chemeascode.domains.process.recipe import Recipe, evaluate, load_recipe, recipe_text
from chemeascode.domains.process.solutions import (
    SolutionError,
    Solutions,
    expand,
    solutions_report,
    solutions_text,
)
from chemeascode.domains.process.sterilisation import STEAM_LATENT_HEAT, SterilisationError
from tests.test_recipe import RECIPE, _plant

#: the recipe fixture's materials plus water, NaOH, NaCl and glucose (molar masses in kg/kmol)
EXTRA = """\
  - {id: water, name: water, formula: H2O, molar_mass: 18.015}
  - {id: NaOH, name: sodium hydroxide, formula: NaOH, molar_mass: 39.997}
  - {id: NaCl, name: sodium chloride, formula: NaCl, molar_mass: 58.44}
  - {id: glucose, name: glucose, formula: C6H12O6, molar_mass: 180.156}
templates:
"""

SOLUTIONS = {
    "schema": "cheme/solutions/v1",
    "kind": "solutions",
    "solutions": [
        {
            "id": "medium",
            "role": "medium",
            "volume": {"value": 110, "unit": "m3", "provenance": "assumed"},
            "density": {"value": 1030, "provenance": "assumed", "source": "fixture"},
            "components": [
                {"material": "glucose", "g_per_L": 40, "provenance": "assumed"},
                {"material": "NaCl", "molarity": 0.1, "provenance": "assumed"},
                {"material": "NaOH", "wt_percent": 0.5, "provenance": "assumed"},
            ],
        },
        {
            "id": "caustic",
            "role": "cleaning",
            "components": [{"material": "NaOH", "wt_percent": 2, "provenance": "assumed"}],
        },
    ],
}


def _hours(value, unit="h"):
    return {"value": value, "unit": unit, "provenance": "assumed"}


def _jacket(area):
    return {
        "u": 500,
        "area": area,
        "heating_temperature": 413.15,
        "coolant_temperature": 293.15,
        "provenance": "assumed",
    }


def _sterilise(**extra):
    return {
        "mode": "batch",
        "hold": _hours(30, "min"),
        "start_temperature": 298.15,
        "end_temperature": 310.15,
        "provenance": "assumed",
        **extra,
    }


#: a fermenter on the flowsheet's block C: 110 m3 of medium sterilised in its 160 m3 vessel,
#: inoculated with 10 m3 from a seed train of 1 m3 and 10 m3, fermented, harvested, cleaned
#: (2 wt% caustic and a rinse) and steamed in place
FERMENTER = {
    "id": "FERM",
    "unit": "C",
    "vessel": {
        "volume": 160,
        "jacket": _jacket(60),
        "metal_heat_capacity": 20000,
        "provenance": "assumed",
    },
    "seed_train": [
        {
            "id": "S1",
            "volume": 1,
            "vessel": {"jacket": _jacket(4), "provenance": "assumed"},
            "operations": [
                {"id": "sterilise", "kind": "sterilise", "sterilise": _sterilise()},
                {"id": "grow", "kind": "react", "duration": _hours(20)},
                {"id": "transfer", "kind": "transfer", "duration": _hours(0.5)},
                {"id": "cip", "kind": "cip", "duration": _hours(1)},
            ],
        },
        {
            "id": "S2",
            "volume": 10,
            "inoculum_ratio": 0.1,
            "vessel": {"jacket": _jacket(15), "provenance": "assumed"},
            "operations": [
                {"id": "sterilise", "kind": "sterilise", "sterilise": _sterilise()},
                {"id": "inoculate", "kind": "inoculate", "duration": _hours(0.5)},
                {"id": "grow", "kind": "react", "duration": _hours(24)},
                {"id": "transfer", "kind": "transfer", "duration": _hours(1)},
            ],
        },
    ],
    "operations": [
        {"id": "charge", "kind": "charge", "duration": _hours(2)},
        {"id": "sterilise", "kind": "sterilise", "sterilise": _sterilise(volume=110)},
        {"id": "inoculate", "kind": "inoculate", "duration": _hours(1)},
        {"id": "ferment", "kind": "react", "duration": _hours(40)},
        {"id": "harvest", "kind": "transfer", "duration": _hours(3)},
        {
            "id": "cip",
            "kind": "cip",
            "duration": _hours(3),
            "uses": [
                {
                    "id": "caustic",
                    "solution": "caustic",
                    "amount": 5,
                    "unit": "m3",
                    "provenance": "assumed",
                },
                {
                    "id": "rinse",
                    "material": "water",
                    "amount": 20,
                    "unit": "m3",
                    "provenance": "assumed",
                },
            ],
        },
        {
            "id": "sip",
            "kind": "sip",
            "sterilise": {
                "mode": "vessel",
                "start_temperature": 298.15,
                "heat_up": _hours(1),
                "hold": _hours(30, "min"),
                "provenance": "assumed",
            },
        },
    ],
}


def _bio_plant(tmp_path, procedures=None, solutions=SOLUTIONS):
    recipe = copy.deepcopy(RECIPE)
    recipe["unit_procedures"] = [recipe["unit_procedures"][0], *(procedures or [FERMENTER])]
    ws = _plant(tmp_path, recipe)
    path = ws.root / "process/materials.yaml"
    path.write_text(path.read_text().replace("templates:\n", EXTRA, 1))
    if solutions is not None:
        (ws.root / "process/solutions.yaml").write_text(yaml.safe_dump(solutions, sort_keys=False))
    return ws


def _evaluate(ws):
    process, found = load(ws.root)
    assert process is not None, [f.format() for f in found]
    recipe, doc, schema = load_recipe(ws.root)
    assert recipe is not None, [f.format() for f in schema]
    return evaluate(process, recipe, doc, check_basis=False)


def _batch_steam(volume, metal, start=298.15, hold=394.15):
    return (volume * 1000 * 4.18 + metal) * (hold - start) / STEAM_LATENT_HEAT


def _jacket_hours(capacity, area, medium, start, end):
    return capacity / (0.5 * area) * math.log((medium - start) / (medium - end)) / 3600


def test_a_seed_train_with_sterilisation_and_cip_gives_its_cycle_and_its_uses(tmp_path):
    result = _evaluate(_bio_plant(tmp_path))
    assert not [f for f in result.findings if f.level in ("warning", "error")], [
        f.format() for f in result.findings
    ]
    # each stage a vessel: 1 m3 / 0.8 -> 1.25 m3, 10 m3 / 0.8 -> 12.5 m3 (R10)
    seed = {s.stage: s for s in result.seed}
    assert seed["S1"].volume == pytest.approx(1.25) and seed["S2"].volume == pytest.approx(12.5)
    assert seed["S2"].inoculum_ratio == pytest.approx(0.1)
    assert seed["S1"].next_ratio == pytest.approx(0.1)
    # into the fermenter: its sterilised medium, 110 m3 (the vessel is not sized from a model)
    assert seed["S2"].next_ratio == pytest.approx(10 / 110)
    # the fermenter's in situ sterilisation: jacket times with the medium and the metal
    steril = {(z.procedure, z.operation): z for z in result.sterilisations}
    main = steril[("FERM", "sterilise")]
    capacity = 110 * 1000 * 4.18 + 20000
    assert main.heat_up_h == pytest.approx(_jacket_hours(capacity, 60, 413.15, 298.15, 394.15))
    assert main.cool_h == pytest.approx(_jacket_hours(capacity, 60, 293.15, 394.15, 310.15))
    assert main.hold_h == pytest.approx(0.5)
    assert main.steam_kg == pytest.approx(_batch_steam(110, 20000))
    assert any(a.startswith("hold_temperature 394.15") for a in main.assumed)
    # a seed stage's medium is its working volume, without metal given
    assert steril[("FERM/S1", "sterilise")].steam_kg == pytest.approx(_batch_steam(1, 0))
    # the SIP heats the empty vessel's metal with live steam
    sip = steril[("FERM", "sip")]
    assert sip.steam_kg == pytest.approx(20000 * 96 / STEAM_LATENT_HEAT)
    assert sip.hours == pytest.approx(1.5)
    # uses per batch: the steam, the caustic made up (2 wt% of 5 m3 at 1000 kg/m3), the rinse
    uses = {u.key: u for u in result.uses}
    assert uses["FERM/sterilise/steam"].amount == pytest.approx(main.steam_kg)
    assert uses["FERM/S2/sterilise/steam"].unit == "kg"
    assert uses["FERM/cip/caustic/NaOH"].amount == pytest.approx(100.0)
    assert uses["FERM/cip/caustic/water"].amount == pytest.approx(4900.0)
    assert (uses["FERM/cip/rinse"].amount, uses["FERM/cip/rinse"].unit) == (20.0, "m3")
    # every stage counts in the cycle as a unit of its own
    occupancy = {u.procedure: u.occupancy for u in result.units}
    s1 = steril[("FERM/S1", "sterilise")].hours + 21.5
    assert occupancy["FERM/S1"] == pytest.approx(s1)
    assert occupancy["FERM"] == pytest.approx(2 + main.hours + 1 + 40 + 3 + 3 + 1.5)
    assert result.bottleneck == "FERM" and result.cycle_time == pytest.approx(occupancy["FERM"])
    # the seed stages come first: S2's inoculation starts when S1's transfer does, and the
    # fermenter's inoculation when S2's transfer does
    steps = {(s.procedure, s.operation): s for s in result.steps}
    assert steps[("FERM/S2", "inoculate")].start == pytest.approx(
        steps[("FERM/S1", "transfer")].start
    )
    assert steps[("FERM", "inoculate")].start == pytest.approx(steps[("FERM/S2", "transfer")].start)
    assert min(s.start for s in result.steps) == pytest.approx(0.0)
    text = recipe_text(result)
    assert "seed stage FERM/S2: 10 m3 of culture in 12.5 m3" in text
    assert "uses FERM/cip/caustic/NaOH: 100 kg of NaOH per batch" in text
    assert set(result.as_dict()) >= {"seed", "sterilisations", "uses"}


def test_a_recipe_without_them_reports_as_before(tmp_path):
    ws = _plant(tmp_path)
    result = _evaluate(ws)
    assert not ({"seed", "sterilisations", "uses"} & set(result.as_dict()))


def test_inoculum_ratio_volume_and_vessel_findings(tmp_path):
    fermenter = copy.deepcopy(FERMENTER)
    fermenter["seed_train"][1]["inoculum_ratio"] = 0.05  # 1 m3 into 10 m3 is 0.1
    fermenter["seed_train"][0]["vessel"]["volume"] = 1.1  # 1 m3 is 91 % of 1.1 m3
    result = _evaluate(_bio_plant(tmp_path, [fermenter]))
    rules = {f.rule for f in result.findings if f.level == "warning"}
    assert {"cheme.recipe-seed", "cheme.recipe-vessel"} <= rules
    seed = next(f for f in result.findings if f.rule == "cheme.recipe-seed")
    assert seed.line is not None and "0.1 of its 10 m3" in seed.message
    # a volume from the inoculum ratio: 1 m3 at 0.08 v/v is 12.5 m3
    fermenter = copy.deepcopy(FERMENTER)
    del fermenter["seed_train"][1]["volume"]
    fermenter["seed_train"][1]["inoculum_ratio"] = 0.08
    result = _evaluate(_bio_plant(tmp_path / "b", [fermenter]))
    assert {s.stage: s.working_volume for s in result.seed}["S2"] == pytest.approx(12.5)


def test_a_sterilisation_without_its_jacket_or_out_of_range_is_refused(tmp_path):
    fermenter = copy.deepcopy(FERMENTER)
    del fermenter["vessel"]["jacket"]
    result = _evaluate(_bio_plant(tmp_path, [fermenter]))
    (error,) = [f for f in result.findings if f.level == "error"]
    assert error.rule == "cheme.recipe-duration" and "jacket" in error.message
    assert result.cycle_time is None
    fermenter = copy.deepcopy(FERMENTER)
    fermenter["operations"][1]["sterilise"]["hold_temperature"] = 453.15  # 180 degC
    result = _evaluate(_bio_plant(tmp_path / "b", [fermenter]))
    assert any("outside" in f.message for f in result.findings if f.level == "error")
    with pytest.raises(SterilisationError):
        from chemeascode.domains.process.sterilisation import vessel

        vessel(metal=1.0, start=400.0, hold=394.15, heat_up_h=1, hold_h=1, latent=2000)
    # a sterilise block on another kind, and a batch mode without its hold, are schema errors
    bad = copy.deepcopy(RECIPE)
    op = {"id": "x", "kind": "cip", "sterilise": _sterilise()}
    bad["unit_procedures"][0]["operations"] = [op]
    with pytest.raises(ValueError, match="sterilise: on a sterilise operation"):
        Recipe.model_validate(bad)
    op = {"id": "x", "kind": "sterilise", "sterilise": _sterilise(hold=None)}
    bad["unit_procedures"][0]["operations"] = [op]
    with pytest.raises(ValueError, match="needs hold"):
        Recipe.model_validate(bad)


def test_a_continuous_sterilisation_fills_at_its_flow(tmp_path):
    fermenter = copy.deepcopy(FERMENTER)
    fermenter["operations"][1]["sterilise"] = {
        "mode": "continuous",
        "hold_temperature": 413.15,
        "start_temperature": 298.15,
        "volume": 110,
        "flow": 20,
        "heat_recovery": 0.6,
        "provenance": "assumed",
    }
    result = _evaluate(_bio_plant(tmp_path, [fermenter]))
    done = next(z for z in result.sterilisations if z.procedure == "FERM" and z.mode != "vessel")
    assert done.hours == pytest.approx(110 / 20)
    assert done.steam_kg == pytest.approx(110 * 1000 * 4.18 * 115 * 0.4 / STEAM_LATENT_HEAT)


def test_a_use_of_a_missing_solution_is_a_finding(tmp_path):
    result = _evaluate(_bio_plant(tmp_path, solutions=None))
    (error,) = [f for f in result.findings if f.level == "error"]
    assert error.rule == "cheme.recipe-reference" and "caustic" in error.message
    assert error.line is not None


def test_a_medium_expands_to_masses_that_close(tmp_path):
    ws = _bio_plant(tmp_path)
    report = solutions_report(ws.root)
    assert not report.findings, [f.format() for f in report.findings]
    medium = next(s for s in report.solutions if s.id == "medium")
    # 110 m3 at 1030 kg/m3: 113300 kg; glucose 40 g/L, NaCl 0.1 mol/L, NaOH 0.5 wt%
    assert medium.mass_kg == pytest.approx(110 * 1030)
    assert medium.kg["glucose"] == pytest.approx(40 * 110)
    assert medium.kg["NaCl"] == pytest.approx(0.1 * 110 * 58.44)
    assert medium.kg["NaOH"] == pytest.approx(0.005 * 110 * 1030)
    assert medium.kg["water"] == pytest.approx(
        110 * 1030 - 4400 - 0.1 * 110 * 58.44 - 0.005 * 110 * 1030
    )
    assert sum(medium.mass_fractions.values()) == pytest.approx(1.0)
    assert sum(medium.mole_fractions.values()) == pytest.approx(1.0)
    assert medium.kmol["NaCl"] == pytest.approx(11.0)  # 0.1 kmol/m3 x 110 m3
    assert medium.density_basis == "assumed"
    caustic = next(s for s in report.solutions if s.id == "caustic")
    assert caustic.volume_m3 == 1.0 and caustic.density == 1000.0  # per m3, water-like
    text = solutions_text(report)
    assert "solution medium: 110 m3 at 1030 kg/m3 (assumed) = 113300 kg" in text
    assert "water (solvent, the rest)" in text


def test_solutions_that_do_not_close_or_name_unknown_components(tmp_path):
    bad = copy.deepcopy(SOLUTIONS)
    bad["solutions"][1]["components"] = [
        {"material": "NaOH", "wt_percent": 60, "provenance": "assumed"},
        {"material": "glucose", "g_per_L": 500, "provenance": "assumed"},
    ]
    bad["solutions"][0]["components"].append(
        {"material": "yeast_extract", "g_per_L": 5, "provenance": "assumed"}
    )
    ws = _bio_plant(tmp_path, solutions=bad)
    report = solutions_report(ws.root)
    rules = {f.rule for f in report.findings}
    assert rules == {"cheme.solutions-closure", "cheme.solutions-reference"}
    assert all(f.line is not None for f in report.findings)
    # validate reports them with the recipe's
    process, _ = load(ws.root)
    from chemeascode.domains.process.model import rules as process_rules

    assert any(f.rule == "cheme.solutions-closure" for f in process_rules(process))
    solution = Solutions.model_validate(bad).solutions[1]
    with pytest.raises(SolutionError, match="more than"):
        expand(solution, {})
    with pytest.raises(ValueError, match="one of them"):
        Solutions.model_validate(
            bad
            | {
                "solutions": [
                    {
                        "id": "x",
                        "components": [
                            {"material": "NaOH", "molarity": 1, "g_per_L": 1, "provenance": "given"}
                        ],
                    }
                ]
            }
        )


def test_the_solutions_command(tmp_path, monkeypatch):
    from chemeascode.interfaces.cli import app

    ws = _bio_plant(tmp_path)
    monkeypatch.chdir(ws.root)
    runner = CliRunner()
    out = runner.invoke(app, ["process", "solutions"])
    assert out.exit_code == 0, out.output
    assert out.output.strip() == solutions_text(solutions_report(ws.root))
    out = runner.invoke(app, ["process", "solutions", "--json"])
    assert out.exit_code == 0 and '"mass_kg"' in out.output
    (ws.root / "process/solutions.yaml").unlink()
    assert runner.invoke(app, ["process", "solutions"]).exit_code == 2


def test_the_seed_stages_operators_count_in_the_operator_hours(tmp_path):
    # review of #483: the seed stages' operations with operators were left out of the sum
    ferm = copy.deepcopy(FERMENTER)
    for op in ferm["seed_train"][0]["operations"]:
        op["operators"] = 2
    for op in ferm["operations"]:
        op["operators"] = 1
    result = _evaluate(_bio_plant(tmp_path, [ferm]))
    own = sum(s.end - s.start for s in result.steps if s.procedure == "FERM")
    first = sum(s.end - s.start for s in result.steps if s.procedure == "FERM/S1")
    assert result.operator_hours == pytest.approx(own + 2 * first)
    (info,) = [f for f in result.findings if f.rule == "cheme.recipe-operators"]
    assert "FERM/S2.sterilise" in info.message and "FERM/S1" not in info.message
    assert info.level == "info"
    # a stage given as a duration: its operator-hours are not counted, said
    ferm["seed_train"][1] = {"id": "S2", "volume": 10, "duration": _hours(26)}
    result = _evaluate(_bio_plant(tmp_path / "duration", [ferm]))
    (said,) = [
        f for f in result.findings if f.rule == "cheme.recipe-operators" and "FERM/S2" in f.message
    ]
    assert "not counted" in said.message and said.line and said.hint
    assert result.operator_hours == pytest.approx(own + 2 * first, rel=1e-6)


def test_a_sterilisation_without_its_volume_takes_the_given_vessels_working_volume(tmp_path):
    # review of #483: the unit's vessel.volume x fill fraction, as the seed train's last stage
    ferm = copy.deepcopy(FERMENTER)
    del ferm["seed_train"]
    ferm["operations"][1]["sterilise"].pop("volume")
    result = _evaluate(_bio_plant(tmp_path, [ferm]))
    assert not [f for f in result.findings if f.level == "error"], [
        f.format() for f in result.findings
    ]
    done = next(s for s in result.sterilisations if s.operation == "sterilise")
    assert done.volume == pytest.approx(160 * 0.8)
