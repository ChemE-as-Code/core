"""Estimated properties (ADR 0092): Joback and Reid 1987 and Lastovka et al. 2008 through
thermo and chemicals, every value labelled estimated (ASSUMED), refused outside the stated range.

Reference values: the worked examples thermo documents for its Joback implementation (acetone:
Tb 322.11 K, Tc 500.559 K, Vc 209.5 cm3/mol, dHf -217.83 kJ/mol; 2-methylphenol with the
measured Tb 464.15 K: Tc 692.64 K, Pc 50.30 bar, Vc 285.5 cm3/mol, as Elliott et al., The
Properties of Gases and Liquids, 6th ed., 2023, give them by hand) and chemicals' example for
Lastovka_solid. These check the wiring and units, not the methods' accuracy, which their
authors report (estimates.JOBACK_ACCURACY).
"""

import json

import pytest

pytest.importorskip("rdkit")
pytest.importorskip("thermo")

from typer.testing import CliRunner

from chemeascode.domains.chemistry import estimates
from chemeascode.domains.chemistry.estimates import estimate
from chemeascode.integrations import group_contribution as gc
from chemeascode.interfaces.cli.chemistry import chemistry_app

ALL = list(estimates.PROPERTIES)


def _by_name(results):
    return {r.property: r for r in results}


def test_acetone_matches_the_documented_joback_example():
    found = _by_name(estimate("CC(C)=O", [p for p in ALL if p != "cp_solid"], 300.0))
    assert all(r.ok for r in found.values()), {k: r.refused for k, r in found.items()}
    assert found["temperature_boil"].value == pytest.approx(322.11)
    assert found["temperature_critical"].value == pytest.approx(500.559, abs=1e-3)
    assert found["pressure_critical"].value == pytest.approx(4802.4996, rel=1e-6)  # kPa
    assert found["volume_critical"].value == pytest.approx(0.2095)  # m3/kmol
    assert found["enthalpy_formation_gas"].value == pytest.approx(-217830.0)  # kJ/kmol
    assert found["cp_ideal_gas"].value == pytest.approx(75.32642)  # kJ/(kmol K) at 300 K
    for r in found.values():
        assert (r.provenance, r.origin) == ("assumed", "estimate")
        assert r.assumed and r.method == "joback"
        assert "Chem. Eng. Commun. 57" in r.citation and "ASSUMED" in r.source
        assert r.metadata["groups"] == {"-CH3": 2, ">C=O (nonring)": 1}
    assert "12.9 K" in found["temperature_boil"].accuracy


def test_a_measured_boiling_point_feeds_the_critical_temperature():
    found = _by_name(
        estimate(
            "Cc1ccccc1O",
            ["temperature_critical", "pressure_critical", "volume_critical"],
            tb=464.15,
        )
    )
    assert found["temperature_critical"].value == pytest.approx(692.64, abs=0.01)
    assert found["pressure_critical"].value == pytest.approx(5030.0, abs=1.0)
    assert found["volume_critical"].value == pytest.approx(0.2855)


@pytest.mark.parametrize(
    ("smiles", "reason"),
    [
        ("C" * 21, "21 heavy atoms"),  # too large (ASSUMED limit)
        ("OCC(CO)(CO)[N+](=O)[O-]", "4 oxygen, nitrogen or sulfur groups"),  # polyfunctional
        ("CC(=O)O[Si](C)(C)C", "Si are in no Joback group"),
        ("OP(=O)(O)O", "no carbon"),
        ("CC(=O)[O-].[Na+]", "2 fragments"),
        ("CC(=O)[O-]", "charged species"),
        ("CCC(=O)OC(=O)CC", "exactly one Joback group"),  # thermo: atoms matched twice
    ],
)
def test_joback_refuses_molecules_outside_its_claim(smiles, reason):
    (result,) = estimate(smiles, ["temperature_boil"])
    assert not result.ok and result.value is None
    assert reason in result.refused


def test_ideal_gas_heat_capacity_only_in_the_fitted_range():
    (inside,) = estimate("CCO", ["cp_ideal_gas"], 1000.0)
    (cold,) = estimate("CCO", ["cp_ideal_gas"], 250.0)
    assert inside.ok and cold.value is None and "298.15-1000 K" in cold.refused


def test_lastovka_solid_heat_capacity_and_its_range():
    mol = gc.molecule("c1ccc2ccccc2c1")  # naphthalene, inside the training set
    (found,) = estimate(mol.smiles, ["cp_solid"], 300.0, melting_point=353.4)
    assert (
        found.ok and found.method == "lastovka-solid" and "Fluid Phase Equilib." in found.citation
    )
    from chemicals.elements import similarity_variable
    from chemicals.heat_capacity import Lastovka_solid

    alpha = similarity_variable(mol.elements, mol.molar_mass)
    assert found.value == pytest.approx(Lastovka_solid(300.0, alpha, mol.molar_mass))
    assert 120.0 < found.value < 200.0  # J/(mol K): the order of naphthalene's 165 at 300 K
    # chemicals' documented example: 1682.06 J/(kg K) at 300 K and alpha 0.2139 mol/g
    assert Lastovka_solid(300, 0.2139) == pytest.approx(1682.0637, rel=1e-6)
    (molten,) = estimate(mol.smiles, ["cp_solid"], 360.0, melting_point=353.4)
    assert "not below the melting point" in molten.refused
    (unknown,) = estimate(mol.smiles, ["cp_solid"], 300.0)
    assert "no melting point" in unknown.refused
    (sugar,) = estimate("OCC1OC(O)C(O)C(O)C1O", ["cp_solid"], 300.0, melting_point=419.0)
    assert "O mass fraction" in sugar.refused


def test_unknown_property_and_unreadable_smiles():
    with pytest.raises(KeyError):
        estimate("CCO", ["viscosity"])
    with pytest.raises(gc.EstimationError):
        estimate("not a smiles", ["temperature_boil"])


def test_cli_labels_every_value_and_exits_1_on_a_refusal():
    runner = CliRunner()
    ok = runner.invoke(chemistry_app, ["estimate", "CC(C)=O", "-p", "temperature_boil"])
    assert ok.exit_code == 0, ok.output
    assert "temperature_boil: 322.11 K [estimated, ASSUMED: joback]" in ok.output
    assert "Chem. Eng. Commun. 57" in ok.output
    refused = runner.invoke(
        chemistry_app, ["estimate", "C" * 25, "-p", "temperature_boil", "--json"]
    )
    assert refused.exit_code == 1
    (row,) = json.loads(refused.output)
    assert (row["provenance"], row["origin"]) == ("assumed", "estimate")
    assert row["value"] is None and not row["ok"]
    bad = runner.invoke(chemistry_app, ["estimate", "CCO", "-p", "nope"])
    assert bad.exit_code == 2
