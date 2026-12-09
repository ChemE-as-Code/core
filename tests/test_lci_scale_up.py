"""Tier 1b LCI: ``cheme assess lci-estimate --method piccinno`` scales a lab or patent recipe
up to an industrial inventory per kg of the isolated product (Piccinno et al. 2016), with every
default sourced or marked ASSUMED, the element balance mandatory and Tier 1's caps.

The worked example is ``examples/lci-scale-up-tris``: Example 1 of CN113200877A (Tris from
nitromethane, paraformaldehyde and hydrogen), its dataset written with ``--write``.
"""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError
from typer.testing import CliRunner

from chemeascode.domains.assessment.lca.estimate import compare_with_design, tier_findings
from chemeascode.domains.assessment.lca.report import load_dataset
from chemeascode.domains.assessment.lca.scale_up import (
    DEFAULTS_FILE,
    lci_scale_up,
    scale_up_defaults,
)
from chemeascode.domains.assessment.lca.schemas import LabRecipe, LciDataset
from chemeascode.domains.chemistry.formulas import molar_mass
from chemeascode.interfaces.cli import app

EXAMPLES = Path(__file__).parents[1] / "examples"
TRIS = EXAMPLES / "lci-scale-up-tris"
RECIPE = "lca/lab-recipe.yaml"
runner = CliRunner()


def _tris(tmp_path: Path, change=None) -> Path:
    root = tmp_path / "tris"
    shutil.copytree(TRIS, root)
    if change is not None:
        path = root / RECIPE
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        change(data)
        path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return root


def _amount(dataset: LciDataset, key: str) -> float:
    return next(e.amount for e in dataset.exchanges if e.key == key)


def test_the_patent_example_gives_a_labelled_tier_1b_inventory(tmp_path: Path) -> None:
    result = lci_scale_up(_tris(tmp_path))
    assert result.loaded, [f.format() for f in result.findings]
    dataset = result.dataset
    generation = dataset.generation
    assert generation.tier == 1 and generation.tier_label == "1b"
    assert "Piccinno et al. 2016" in generation.method
    assert generation.maturity_cap == "sourced"
    assert generation.pedigree_floor == [3, 4, 3, 3, 3]
    assert generation.balance.closed
    assert set(generation.balance.elements) == {"C", "H", "K", "N", "Ni", "O"}
    assert generation.defaults == f"cheme scale-up-defaults {scale_up_defaults().version}"
    # the patent's masses per g of isolated product, kept per kg
    assert _amount(dataset, "feed:CH3NO2") == pytest.approx(85 / 151.8)
    assert _amount(dataset, "feed:CH2O") == pytest.approx(149.6 / 151.8)
    # H2: the patent gives none, so the stoichiometric 3 mol per mol of Tris
    m_tris = molar_mass("C4H11NO3")
    assert _amount(dataset, "feed:H2") == pytest.approx(3 * molar_mass("H2") / m_tris)
    # 90 % molar yield: 10 % of the nitromethane leaves unconverted, to incineration
    consumed = molar_mass("CH3NO2") / m_tris
    assert _amount(dataset, "waste:CH3NO2") == pytest.approx(85 / 151.8 - consumed)
    assert (85 / 151.8 - consumed) / (85 / 151.8) == pytest.approx(0.1, abs=0.002)
    # methanol: 998 g used, 75 % recovered (ASSUMED), the make-up in and out to incineration
    methanol = (153 + 750 + 95) / 151.8
    assert _amount(dataset, "feed:CH3OH") == pytest.approx(0.25 * methanol)
    assert _amount(dataset, "waste:CH3OH") == pytest.approx(0.25 * methanol)
    # water is not recovered: charged in, and with the water of reaction to wastewater
    water = next(e for e in dataset.exchanges if e.key == "feed:H2O")
    assert water.amount == pytest.approx(395 / 151.8) and water.provenance == "calculated"
    formed = 2 * molar_mass("H2O") / m_tris
    assert _amount(dataset, "wastewater:H2O") == pytest.approx(395 / 151.8 + formed)
    # the distillation of the recovered solvents dominates the heat
    steam = 1.21 * 2256.4 / 3600
    distilled = {e.operation: e.kwh for e in result.energy if e.step == "work-up"}
    assert distilled["distillation of CH3OH"] == pytest.approx(0.75 * methanol * steam)
    heat = _amount(dataset, "input:heat")
    assert heat == pytest.approx(sum(e.kwh for e in result.energy if e.carrier == "heat"))
    assert 4 < heat < 7 and 0.05 < _amount(dataset, "input:electricity") < 0.3
    # the omitted materials are stated as excluded
    excluded = " ".join(dataset.system_boundary.excluded)
    assert "oxalic acid" in excluded and "activated carbon" in excluded
    rules = {f.rule for f in result.findings}
    assert {"cheme.lci-tier", "cheme.lci-scale-up-reflux", "cheme.lci-scale-up-pressure"} <= rules
    assert "cheme.lci-scale-up-property" in rules


def test_every_default_exchange_is_assumed_and_cites_its_sourced_rule(tmp_path: Path) -> None:
    dataset = lci_scale_up(_tris(tmp_path)).dataset
    defaults = scale_up_defaults()
    used = dataset.generation.defaults_used
    assert set(used) <= set(defaults.values)
    for exchange in dataset.exchanges:
        rule = exchange.pedigree.rule
        if rule.startswith("cheme scale-up-defaults"):
            assert exchange.provenance == "assumed"
            name = rule.split(": ", 1)[1]
            assert name in used and defaults.values[name].source in exchange.source
    assert all(f.level == "info" for f in tier_findings(dataset, "x.yaml"))


def test_every_default_states_its_source_and_status() -> None:
    data = yaml.safe_load(DEFAULTS_FILE.read_text(encoding="utf-8"))
    ids = {s["id"] for s in data["sources"]}
    assert {"piccinno-2016", "ansar-2025"} <= ids
    for name, entry in data["defaults"].items():
        assert entry["status"] in ("confirmed", "secondary", "ASSUMED"), name
        assert len(entry["source"]) > 20, name
        if entry["status"] != "ASSUMED":
            assert entry.get("checked"), f"{name}: a read value says where and when"
        # no number is attributed to a table of Piccinno et al. 2016, which was not read
        assert not re.search(r"Piccinno[^.;]*Table", entry["source"]), name


def test_the_heating_follows_the_sensible_heat_over_the_efficiency(tmp_path: Path) -> None:
    def heat_water(data: dict) -> None:
        data["steps"][2]["operations"] = [{"type": "heat", "temperature": 75}]

    result = lci_scale_up(_tris(tmp_path, heat_water))
    assert result.loaded, [f.format() for f in result.findings]
    # step C: the isolated product (default cp) in acetone, methanol and water
    grams = {"TRIS": 151.8, "ACETONE": 190, "CH3OH": 95, "H2O": 395}
    cp = {
        "TRIS": 2.0,
        "ACETONE": 125.45 / molar_mass("C3H6O"),
        "CH3OH": 81.13 / molar_mass("CH4O"),
        "H2O": 75.3 / molar_mass("H2O"),
    }
    mix = sum(g / 1000 * cp[n] for n, g in grams.items())  # kJ/K per 151.8 g of product
    item = next(e for e in result.energy if e.step == "C" and e.operation.startswith("heating"))
    assert item.kwh == pytest.approx(mix * 50 / 0.8 / 3600 / 0.1518, rel=1e-9)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            lambda d: d["steps"][2]["operations"].insert(0, {"type": "heat", "temperature": 250}),
            "outside the scale-up's validity",
        ),
        (
            lambda d: d["steps"][2]["operations"].append(
                {"type": "vacuum", "time": 1, "pressure": 0.5}
            ),
            "below the vacuum default's validity",
        ),
        (lambda d: d["steps"][0]["charge"][4].update(mass=60), "less than"),
        (
            lambda d: d["steps"][2]["operations"].append(
                {"type": "dry", "temperature": 60, "evaporate": {"TEA": 1}}
            ),
            "no heat_of_vaporization",
        ),
        (lambda d: d.update(byproducts={}), "give its fate in byproducts"),
    ],
)
def test_the_scale_up_refuses_rather_than_extrapolates(
    tmp_path: Path, change, message: str
) -> None:
    result = lci_scale_up(_tris(tmp_path, change))
    assert not result.loaded and result.dataset is None
    errors = [f for f in result.findings if f.level == "error"]
    assert errors[0].rule == "cheme.lci-scale-up" and message in errors[0].message


def test_the_recipe_schema_refuses_ambiguous_amounts() -> None:
    base = yaml.safe_load((TRIS / RECIPE).read_text(encoding="utf-8"))
    LabRecipe.model_validate(base)
    for material, message in (
        ({"component": "H2", "role": "reactant", "stoichiometric": True, "mass": 1}, "takes no"),
        ({"component": "X", "role": "solvent"}, "mass (g) or volume"),
        ({"component": "X", "role": "solvent", "mass": 1, "fate": "air"}, "reason"),
        ({"component": "X", "role": "solvent", "mass": 1, "stoichiometric": True}, "takes no"),
    ):
        data = yaml.safe_load((TRIS / RECIPE).read_text(encoding="utf-8"))
        data["steps"][0]["charge"].append(material)
        with pytest.raises(ValidationError, match=re.escape(message)):
            LabRecipe.model_validate(data)


def test_a_tier_1b_dataset_caps_the_design_maturity(tmp_path: Path) -> None:
    dataset = lci_scale_up(_tris(tmp_path)).dataset
    found = tier_findings(dataset, "x.yaml", "basic-engineering")
    capped = [f for f in found if f.rule == "cheme.lci-tier-maturity"]
    assert capped and "Tier 1b" in capped[0].message


def test_the_written_example_dataset_is_current_and_reloads(tmp_path: Path, monkeypatch) -> None:
    root = _tris(tmp_path)
    monkeypatch.chdir(root)
    plain = re.compile(r"\x1b\[[0-9;]*m")
    result = runner.invoke(app, ["assess", "lci-estimate", "--method", "piccinno", "--check"])
    assert result.exit_code == 0, plain.sub("", result.output)
    shown = runner.invoke(app, ["assess", "lci-estimate", "--method", "piccinno"])
    assert shown.exit_code == 0 and shown.stdout.startswith("# A Tier 1b LCI estimate")
    loaded = load_dataset(root, "lca/datasets/tris-cn113200877-ex1.yaml")
    assert isinstance(loaded, LciDataset) and loaded.generation.tier_label == "1b"
    wrong = runner.invoke(app, ["assess", "lci-estimate", "--method", "guess"])
    assert wrong.exit_code == 2


def test_compare_takes_a_tier_1b_dataset(tmp_path: Path) -> None:
    """--compare is the same function for every tier: a recipe of the ammonia synthesis (the
    makeup gas the design feeds, no operations) against the loop of process-ammonia."""
    root = tmp_path / "nh3"
    shutil.copytree(EXAMPLES / "process-ammonia", root)
    (root / "lca").mkdir()
    recipe = {
        "schema": "cheme/lab_recipe/v1",
        "kind": "lab_recipe",
        "id": "nh3-1b",
        "source": {"source": "a synthetic recipe for the test"},
        "product": "NH3",
        "isolated": 17.031 * 2,
        "reactions": ["NH3_SYN"],
        "steps": [
            {
                "id": "A",
                "charge": [
                    {"component": "N2", "role": "reactant", "mass": 28.014 * 1.1},
                    {"component": "H2", "role": "reactant", "mass": 2.016 * 3 * 1.1},
                ],
            }
        ],
    }
    (root / RECIPE).write_text(yaml.safe_dump(recipe, sort_keys=False), encoding="utf-8")
    result = lci_scale_up(root)
    assert result.loaded, [f.format() for f in result.findings]
    comparison = compare_with_design(result.dataset, root)
    errors = {d.quantity: d.error for d in comparison.deviations}
    assert errors["feed:N2"] == pytest.approx(1.1 * 28.014 / (2 * 17.031) / 0.9130 - 1, abs=0.01)


def test_the_scale_up_needs_neither_typer_nor_fastapi(tmp_path: Path) -> None:
    root = _tris(tmp_path)
    code = (
        "import sys\n"
        "from chemeascode.domains.assessment.lca.scale_up import lci_scale_up\n"
        f"r = lci_scale_up({str(root)!r})\n"
        "assert r.loaded\n"
        "assert 'typer' not in sys.modules and 'fastapi' not in sys.modules\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr


def test_a_lump_given_by_mass_fractions_has_a_molar_mass_in_the_scale_up():
    # review of #476: the properties read the lump's per-C-mol balance formula (ADR 0081)
    from chemeascode.domains.assessment.lca.scale_up import _Properties
    from chemeascode.domains.process.schema import Component
    from chemeascode.domains.process.screening_balance import Chemistry

    lump = Component.model_validate(
        {
            "id": "X",
            "name": "biomass",
            "elemental_composition": {
                "mass_fractions": {"C": 0.48, "H": 0.07, "O": 0.32, "N": 0.13},
                "source": "test fixture",
            },
        }
    )
    props = _Properties(
        Chemistry(components={"X": lump}), scale_up_defaults(), "lca/lab-recipe.yaml", None
    )
    assert props.molar_mass("X") == pytest.approx(molar_mass(lump.balance_formula()))
