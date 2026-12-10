"""``cheme assess metrics``: PMI by class and step, E-factors, solvent fate, atom economy, RME.

The synthetic plant is a convergent three-step route, all flows in kg/h:

- STEP1: A (100) + B (60, 10 in excess) in THF (400) -> I1 (150) to STEP3; THF and the excess B
  to WASTE1, incinerated (lca/lca.yaml treatment).
- STEP2: C (80) + D (40) in toluene (300) -> I2 (102) + water (18); I2 to STEP3, toluene and
  water to RECOV (category by_product: recovered).
- STEP3: I1 + I2 -> P (252) to API, a water wash (200) to AQ (wastewater); steam (1000, a
  utility) in and its condensate out.
- lca/lca.yaml: activated carbon, 20160 kg/a over 8000 h = 2.52 kg/h.

Per kg of P (252 kg/h): reagents 280, solvents 700, water 200, consumables 2.52 kg/h, so PMI
1182.52 / 252 = 4.69254; cEF = 3.69254; sEF = (280 + 2.52) / 252 - 1 = 0.121111.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from chemeascode.domains.assessment.metrics import (
    METRICS_JSON,
    METRICS_MD,
    UnknownCase,
    UnknownProduct,
    metrics_report,
    text,
)
from chemeascode.foundation.workspace import NotAPlantRepository
from chemeascode.interfaces.cli import app

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
runner = CliRunner()

COMPONENTS = [
    {"id": "A", "name": "A", "molar_mass": 100},
    {"id": "B", "name": "B", "molar_mass": 50},
    {"id": "I1", "name": "Intermediate 1", "molar_mass": 150},
    {"id": "C", "name": "C", "molar_mass": 80},
    {"id": "D", "name": "D", "molar_mass": 40},
    {"id": "I2", "name": "Intermediate 2", "molar_mass": 102},
    {"id": "P", "name": "Product", "molar_mass": 252},
    {"id": "H2O", "name": "Water", "formula": "H2O", "molar_mass": 18},
    {"id": "THF", "name": "Tetrahydrofuran", "molar_mass": 72.11, "pmi_class": "solvent"},
    {"id": "TOL", "name": "Toluene", "molar_mass": 92.14, "pmi_class": "solvent"},
]
REACTIONS = [
    {"id": "R1", "stoichiometry": {"A": -1, "B": -1, "I1": 1}},
    {"id": "R2", "stoichiometry": {"C": -1, "D": -1, "I2": 1, "H2O": 1}},
    {"id": "R3", "stoichiometry": {"I1": -1, "I2": -1, "P": 1}},
]


def _port(name: str, direction: str) -> dict:
    return {"id": name, "direction": direction}


def _stream(sid: str, src: str, dst: str, flows: dict[str, float]) -> dict:
    total = sum(flows.values())
    return {
        "id": sid,
        "from": src,
        "to": dst,
        "state": {
            "design": {
                "flow": {"value": total, "provenance": "given"},
                "composition": {
                    "basis": "mass_fraction",
                    "values": {k: v / total for k, v in flows.items()},
                    "provenance": "given",
                },
            }
        },
    }


def _flowsheet() -> dict:
    feeds = ["FA", "FB", "FTHF", "FC", "FD", "FTOL", "FWATER"]
    products = [
        {"id": "API", "category": "product", "ports": [_port("in", "in")]},
        {"id": "WASTE1", "ports": [_port("in", "in")]},
        {"id": "RECOV", "category": "by_product", "ports": [_port("in", "in")]},
        {"id": "AQ", "category": "wastewater", "ports": [_port("in", "in")]},
        {"id": "CONDENSATE", "category": "utility", "ports": [_port("in", "in")]},
    ]
    ports = [_port("in", "in"), _port("out", "out"), _port("waste", "out")]
    return {
        "schema": "cheme/process/v1",
        "kind": "flowsheet",
        "title": "Convergent route",
        "units": {"flow": "kg/h"},
        "cases": [{"id": "design", "default": True}],
        "feeds": [{"id": f, "ports": [_port("out", "out")]} for f in feeds]
        + [{"id": "STEAM", "category": "utility", "ports": [_port("out", "out")]}],
        "products": products,
        "blocks": [
            {"id": "STEP1", "title": "Coupling", "reactions": ["R1"], "ports": ports},
            {"id": "STEP2", "title": "Condensation", "reactions": ["R2"], "ports": ports},
            {
                "id": "STEP3",
                "title": "Final step",
                "reactions": ["R3"],
                "ports": [*ports, _port("in2", "in"), _port("steam", "in"), _port("cond", "out")],
            },
        ],
        "streams": [
            _stream("S1", "FA.out", "STEP1.in", {"A": 100}),
            _stream("S2", "FB.out", "STEP1.in", {"B": 60}),
            _stream("S3", "FTHF.out", "STEP1.in", {"THF": 400}),
            _stream("S4", "STEP1.out", "STEP3.in", {"I1": 150}),
            _stream("S5", "STEP1.waste", "WASTE1.in", {"THF": 400, "B": 10}),
            _stream("S6", "FC.out", "STEP2.in", {"C": 80}),
            _stream("S7", "FD.out", "STEP2.in", {"D": 40}),
            _stream("S8", "FTOL.out", "STEP2.in", {"TOL": 300}),
            _stream("S9", "STEP2.out", "STEP3.in2", {"I2": 102}),
            _stream("S10", "STEP2.waste", "RECOV.in", {"TOL": 300, "H2O": 18}),
            _stream("S11", "FWATER.out", "STEP3.in", {"H2O": 200}),
            _stream("S12", "STEP3.out", "API.in", {"P": 252}),
            _stream("S13", "STEP3.waste", "AQ.in", {"H2O": 200}),
            _stream("S14", "STEAM.out", "STEP3.steam", {"H2O": 1000}),
            _stream("S15", "STEP3.cond", "CONDENSATE.in", {"H2O": 1000}),
        ],
    }


LCA = {
    "schema": "cheme/lca/v1",
    "kind": "lca",
    "functional_unit": {"product": "API", "amount": 1, "unit": "kg"},
    "flows": [
        {
            "key": "product:WASTE1",
            "factor": "incineration",
            "source": "test",
            "treatment": {"kind": "waste", "route": "incineration of spent solvent"},
        }
    ],
    "operation": {"hours_per_year": 8000, "life_years": 20},
    "consumables": [
        {
            "id": "carbon",
            "title": "Activated carbon",
            "unit": "kg",
            "per_year": 20160,
            "factor": "carbon",
            "source": "test",
        }
    ],
}


def _dump(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


@pytest.fixture
def route(tmp_path: Path) -> Path:
    root = tmp_path / "route"
    _dump(root / "plant.yaml", {"name": "route", "stage": "concept", "sheets": []})
    _dump(
        root / "process" / "materials.yaml",
        {"schema": "cheme/process/v1", "kind": "materials", "components": COMPONENTS},
    )
    _dump(
        root / "process" / "reactions.yaml",
        {"schema": "cheme/reactions/v1", "kind": "reactions", "reactions": REACTIONS},
    )
    _dump(root / "process" / "flowsheet.yaml", _flowsheet())
    _dump(root / "lca" / "lca.yaml", LCA)
    return root


def _cli(root: Path, *args: str):
    cwd = os.getcwd()
    os.chdir(root)
    try:
        return runner.invoke(app, ["assess", "metrics", *args])
    finally:
        os.chdir(cwd)


def _rules(report) -> list[str]:
    return [f.rule for f in report.findings]


def test_pmi_by_class_and_e_factors(route: Path) -> None:
    report = metrics_report(route)
    assert report.loaded, [f.format() for f in report.findings]
    assert report.product == "API" and report.product_kg_h == pytest.approx(252)
    by_class = report.pmi_by_class
    assert by_class["reagents"] == pytest.approx(280 / 252)
    assert by_class["solvents"] == pytest.approx(700 / 252)
    assert by_class["water"] == pytest.approx(200 / 252)
    assert by_class["consumables"] == pytest.approx(2.52 / 252)
    assert by_class["unclassified"] == 0
    assert report.pmi == pytest.approx(1182.52 / 252)
    assert report.cef == pytest.approx(1182.52 / 252 - 1)
    assert report.sef == pytest.approx(282.52 / 252 - 1)
    assert report.solvent_intensity == pytest.approx(700 / 252)
    assert report.water_intensity == pytest.approx(200 / 252)
    # steam is a utility: not a material of the product
    assert report.excluded == ["STEAM"]
    rules = {c.component: c.rule for c in report.classes}
    assert rules["THF"] == "declared pmi_class solvent"
    assert rules["H2O"] == "formula H2O"
    assert rules["A"] == "reactant of R1"


def test_solvent_fate_from_the_lca_treatment_and_the_category(route: Path) -> None:
    fate = metrics_report(route).solvent_fate_kg_h
    assert fate["incinerated"] == pytest.approx(400)
    assert fate["recovered"] == pytest.approx(300)
    assert fate["unknown"] == 0


def test_a_solvent_without_a_declared_fate_is_a_finding(route: Path) -> None:
    _dump(route / "lca" / "lca.yaml", {**LCA, "flows": []})
    report = metrics_report(route)
    assert report.solvent_fate_kg_h["unknown"] == pytest.approx(400)
    found = [f for f in report.findings if f.rule == "cheme.metrics-solvent-fate"]
    assert found and found[0].ids == ["WASTE1"] and found[0].line


def test_by_step_and_cumulative_pmi_of_the_convergent_route(route: Path) -> None:
    steps = {s.block: s for s in metrics_report(route).steps}
    assert steps["STEP1"].pmi == pytest.approx(560 / 252)
    assert steps["STEP1"].by_class["solvents"] == pytest.approx(400 / 252)
    assert steps["STEP2"].pmi == pytest.approx(420 / 252)
    assert steps["STEP3"].pmi == pytest.approx(200 / 252)
    assert steps["STEP1"].upstream == [] and steps["STEP1"].cumulative == steps["STEP1"].pmi
    assert steps["STEP3"].upstream == ["STEP1", "STEP2"]
    # the last step's cumulative PMI is the route's (consumables are plant-wide)
    assert steps["STEP3"].cumulative == pytest.approx(1180 / 252)


def test_atom_economy_and_reaction_mass_efficiency(route: Path) -> None:
    report = metrics_report(route)
    economy = {a.reaction: a for a in report.atom_economy}
    assert economy["R1"].by_product == {"I1": pytest.approx(1.0)}
    assert economy["R1"].desired == "I1"
    assert economy["R2"].by_product["I2"] == pytest.approx(102 / 120)
    assert economy["R2"].by_product["H2O"] == pytest.approx(18 / 120)
    # two products, neither the reference product's component: not chosen
    assert economy["R2"].desired is None
    rme = {r.node: r for r in report.rme}
    assert rme["STEP1"].rme == pytest.approx(150 / 160)  # 10 kg/h of B in excess
    assert rme["STEP3"].rme == pytest.approx(1.0)
    assert "STEP2" not in rme
    assert any(
        f.rule == "cheme.metrics-rme-product" and f.ids == ["STEP2"] for f in report.findings
    )
    # naming the desired product gives it
    assert {r.node: r.rme for r in metrics_report(route, component="I2").rme}[
        "STEP2"
    ] == pytest.approx(102 / 120)


def test_an_unclassified_component_is_a_finding_and_still_counted(route: Path) -> None:
    components = [{k: v for k, v in c.items() if k != "pmi_class"} for c in COMPONENTS]
    _dump(
        route / "process" / "materials.yaml",
        {"schema": "cheme/process/v1", "kind": "materials", "components": components},
    )
    report = metrics_report(route)
    assert report.pmi == pytest.approx(1182.52 / 252)
    assert report.pmi_by_class["unclassified"] == pytest.approx(700 / 252)
    found = {tuple(f.ids): f for f in report.findings if f.rule == "cheme.metrics-unclassified"}
    assert set(found) == {("THF",), ("TOL",)}
    assert found[("THF",)].file == "process/materials.yaml" and found[("THF",)].line


def test_a_consumable_not_in_a_mass_unit_is_not_counted(route: Path) -> None:
    consumable = {**LCA["consumables"][0], "unit": "m3", "per_year": 10}
    _dump(route / "lca" / "lca.yaml", {**LCA, "consumables": [consumable]})
    report = metrics_report(route)
    assert report.pmi_by_class["consumables"] == 0
    assert "cheme.metrics-consumable" in _rules(report)


def test_a_consumable_from_the_recipe_counts_its_uses_as_the_lca(tmp_path: Path) -> None:
    # review of #483: from_recipe was counted 0 kg/h without a finding
    from tests.test_lca_inventory import EXAMPLE as BLOCKS
    from tests.test_lca_inventory import _write, uses_recipe

    root = tmp_path / "plant"
    shutil.copytree(BLOCKS, root)
    scope = uses_recipe(root)
    report = metrics_report(root)
    # 50 kg of NaOH per batch, 1000 batches in 8000 h; the sip's steam per batch likewise
    assert report.consumables_kg_h["caustic"] == pytest.approx(50 / 8)
    assert report.consumables_kg_h["steam"] == pytest.approx(1000 * 96 / 2163.5 / 8, rel=1e-3)
    assert "cheme.metrics-consumable" not in _rules(report)
    scope["consumables"][-1]["from_recipe"] = ["*/nothing"]
    _write(root, scope)
    report = metrics_report(root)
    (found,) = [f for f in report.findings if f.rule == "cheme.metrics-consumable"]
    assert found.level == "warning" and found.line and "matches no use" in found.message
    assert "steam" not in report.consumables_kg_h


def test_without_lca_the_product_is_the_one_of_category_product(route: Path) -> None:
    (route / "lca" / "lca.yaml").unlink()
    report = metrics_report(route)
    assert report.product == "API"
    assert report.pmi == pytest.approx(1180 / 252)
    assert "cheme.metrics-lca" in _rules(report)


def test_product_basis_with_solvent_is_a_finding(route: Path) -> None:
    report = metrics_report(route, product="RECOV")
    assert report.product_kg_h == pytest.approx(318)
    assert "cheme.metrics-product-basis" in _rules(report)


def test_wrong_calls_raise(route: Path, tmp_path: Path) -> None:
    with pytest.raises(UnknownProduct):
        metrics_report(route, product="NOPE")
    with pytest.raises(UnknownCase):
        metrics_report(route, case="nope")
    with pytest.raises(NotAPlantRepository):
        metrics_report(tmp_path / "nothing")


def test_a_product_without_the_component_is_an_error(route: Path) -> None:
    report = metrics_report(route, component="A")
    assert not report.loaded
    assert "cheme.metrics-no-product" in _rules(report)
    assert _cli(route, "--component", "A").exit_code == 1


def test_cli_prints_the_report(route: Path) -> None:
    result = _cli(route, "--json")
    assert result.exit_code == 0, result.output
    assert result.stdout == metrics_report(route).to_json()
    data = json.loads(result.stdout)
    assert data["pmi"] == pytest.approx(4.69254)
    assert data["pmi_by_class"]["solvents"] == pytest.approx(2.77778)
    result = _cli(route, "--by-step")
    assert result.exit_code == 0, result.output
    assert result.stdout == text(metrics_report(route), by_step=True)
    assert "| STEP3 |" in result.stdout and "cumulative PMI" in result.stdout
    assert "| STEP3 |" not in _cli(route).stdout
    assert _cli(route, "--product", "NOPE").exit_code == 2


def test_write_and_check_results_in_checks(route: Path) -> None:
    assert _cli(route, "--check").exit_code == 1
    result = _cli(route, "--write")
    assert result.exit_code == 0, result.output
    assert (route / METRICS_JSON).is_file() and (route / METRICS_MD).is_file()
    for name in (METRICS_JSON, METRICS_MD):  # LF on every platform (#493)
        assert b"\r\n" not in (route / name).read_bytes(), name
    written = json.loads((route / METRICS_JSON).read_text(encoding="utf-8"))
    assert written["product"] == "API" and "process/flowsheet.yaml" in written["inputs"]
    assert "commit" not in written
    assert _cli(route, "--check").exit_code == 0
    _dump(route / "lca" / "lca.yaml", {**LCA, "consumables": []})
    assert _cli(route, "--check").exit_code == 1


def test_semibatch_example(tmp_path: Path) -> None:
    """examples/process-semibatch: acetic anhydride hydrolysed in excess water."""
    root = tmp_path / "semibatch"
    shutil.copytree(EXAMPLES / "process-semibatch", root)
    report = metrics_report(root, component="ACOH")
    assert report.loaded
    # 30 kmol/h water (540.45 kg/h) and 5 kmol/h anhydride (510.45 kg/h) in
    water, anhydride = 30 * 18.015, 5 * 102.09
    made = report.product_kg_h
    assert report.pmi == pytest.approx((water + anhydride) / made)
    assert report.water_intensity == pytest.approx(water / made)
    # water is incorporated into the acid: a negative sEF is refused, with a finding
    assert report.sef is None
    assert "cheme.metrics-product-basis" in _rules(report)
    (economy,) = report.atom_economy
    assert economy.by_product["ACOH"] == pytest.approx(2 * 60.052 / (102.09 + 18.015))
    (rme,) = report.rme
    assert rme.node == "R1" and rme.rme == pytest.approx(made / (water + anhydride))


def test_importable_without_typer(route: Path) -> None:
    code = (
        "import sys; from chemeascode.domains.assessment.metrics import metrics_report; "
        f"r = metrics_report({str(route)!r}); "
        "assert r.loaded; "
        "assert 'typer' not in sys.modules and 'fastapi' not in sys.modules"
    )
    subprocess.run([sys.executable, "-c", code], check=True)
