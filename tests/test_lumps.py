"""Lumps with fractional formulas or an elemental composition (ADR 0081): microbial biomass in a
growth reaction balances in cheme process propagate and passes the element gate."""

import pytest
import yaml
from pydantic import ValidationError

from chemeascode.domains.assessment.lca.carbon import carbon_fractions
from chemeascode.domains.chemistry.formulas import (
    formula_from_mass_fractions,
    is_fractional,
    mass_fractions,
    molar_mass,
    parse_formula,
)
from chemeascode.domains.chemistry.lumps import lump, lumps
from chemeascode.domains.chemistry.reactions import Reaction, element_change
from chemeascode.domains.process.model import load, rules
from chemeascode.domains.process.propagate import run
from chemeascode.domains.process.schema import ElementalComposition
from chemeascode.foundation.workspace import Workspace

BIOMASS = (
    "  - id: X\n    name: Biomass\n    formula: CH1.8O0.5N0.2\n    molar_mass: 24.626\n"
    "    elemental_composition: {ash: 0.05, source: 'Doran 2013, Section 4.6.1'}\n"
)

MATERIALS = """\
schema: cheme/process/v1
kind: materials
components:
  - {id: GLC, name: Glucose, formula: C6H12O6, molar_mass: 180.156}
  - {id: NH3, name: Ammonia, formula: NH3, molar_mass: 17.031}
  - {id: O2, name: Oxygen, formula: O2, molar_mass: 31.998}
  - {id: CO2, name: Carbon dioxide, formula: CO2, molar_mass: 44.009}
  - {id: H2O, name: Water, formula: H2O, molar_mass: 18.015}
BIOMASS
templates:
  - {id: broth, components: [GLC, NH3, O2, X, CO2, H2O]}
"""

# glucose + 0.6 NH3 + 2.85 O2 -> 3 CH1.8O0.5N0.2 + 3 CO2 + 4.2 H2O (yield 0.5 C-mol/C-mol)
REACTIONS = """\
schema: cheme/reactions/v1
kind: reactions
reactions:
  - id: GROWTH
    stoichiometry: {GLC: -1, NH3: -0.6, O2: -2.85, X: 3, CO2: 3, H2O: 4.2}
    conversion: {key: GLC, value: 0.9, provenance: assumed}
"""

FLOWSHEET = """\
schema: cheme/process/v1
kind: flowsheet
units: {flow: kmol/h}
feeds:
  - {id: F, ports: [{id: out, direction: out}]}
products:
  - {id: P, ports: [{id: in, direction: in}]}
blocks:
  - {id: B, class: ReactingChemicals, ports: [{id: in, direction: in}, {id: out, direction: out}]}
steps:
  - id: R
    block: B
    class: ReactingChemicals
    reactions: [GROWTH]
    ports: [{id: in, direction: in, delegates: in}, {id: out, direction: out, delegates: out}]
streams:
  - id: S1
    from: F.out
    to: R.in
    template: broth
    state:
      design:
        flow: {value: 100, provenance: given}
        composition:
          basis: mole_fraction
          values: {GLC: 0.1, NH3: 0.1, O2: 0.4, H2O: 0.4}
          provenance: given
  - id: S2
    from: R.out
    to: P.in
    template: broth
"""


def _plant(tmp_path, biomass=BIOMASS, reactions=REACTIONS):
    root = tmp_path / "plant"
    (root / "process").mkdir(parents=True)
    (root / "plant.yaml").write_text("name: lumps-test\nstage: concept\nsheets: []\n")
    (root / "process/materials.yaml").write_text(MATERIALS.replace("BIOMASS\n", biomass))
    (root / "process/flowsheet.yaml").write_text(FLOWSHEET)
    (root / "process/reactions.yaml").write_text(reactions)
    return Workspace(root)


def _findings(ws):
    process, found = load(ws.root)
    assert process is not None, [f.format() for f in found]
    return found + rules(process)


# -- formulas -----------------------------------------------------------------------------------


def test_fractional_counts_parse_and_whole_counts_stay_ints():
    assert parse_formula("CH1.8O0.5N0.2") == {"C": 1, "H": 1.8, "O": 0.5, "N": 0.2}
    assert parse_formula("C2H6O") == {"C": 2, "H": 6, "O": 1}
    assert all(type(n) is int for n in parse_formula("C12H18N4O7P2S(H2O)4").values())
    assert parse_formula("C1.") is None and parse_formula("H.5") is None
    assert is_fractional("CH1.8O0.5N0.2") and not is_fractional("C2H6O")
    assert molar_mass("CH1.8O0.5N0.2") == pytest.approx(24.626, abs=1e-3)


def test_hydrate_dot_notation_is_not_read_as_a_fractional_count():
    # MgSO4.7H2O would otherwise read as O4.7 (review of #476): not read, as before lumps
    for hydrate in ("MgSO4.7H2O", "CuSO4.5H2O", "CaCl2.2H2O"):
        assert parse_formula(hydrate) is None and molar_mass(hydrate) is None
    assert parse_formula("MgSO4(H2O)7") == {"Mg": 1, "S": 1, "O": 11, "H": 14}
    # a whole count written with a decimal stays whole
    assert parse_formula("Cl2.0") == {"Cl": 2} and not is_fractional("Cl2.0")


def test_formula_from_mass_fractions_round_trips_and_needs_carbon():
    fractions = mass_fractions("CH1.8O0.5N0.2")
    assert formula_from_mass_fractions(fractions) == "CH1.8O0.5N0.2"
    # ash dilutes every element; the per-C-mol formula is the same
    assert formula_from_mass_fractions(mass_fractions("CH1.8O0.5N0.2", 0.05)) == "CH1.8O0.5N0.2"
    assert formula_from_mass_fractions({"C": 0.5, "H": 0.06, "S": 0.01}) == "CH1.43S0.007"
    with pytest.raises(ValueError, match="carbon"):
        formula_from_mass_fractions({"H": 0.1, "O": 0.9})
    with pytest.raises(ValueError, match="Xy"):
        formula_from_mass_fractions({"C": 0.5, "Xy": 0.5})


# -- the schema ---------------------------------------------------------------------------------


def test_elemental_composition_wet_basis_and_refusals():
    wet = ElementalComposition(
        mass_fractions={"C": 0.24, "H": 0.03, "O": 0.17, "N": 0.02},
        ash=0.04,
        basis="wet",
        moisture=0.5,
        source="measured",
    )
    fractions, ash = wet.dry()
    assert fractions["C"] == pytest.approx(0.48) and ash == pytest.approx(0.08)
    assert wet.formula().startswith("CH1.")
    with pytest.raises(ValidationError, match="moisture"):
        ElementalComposition(mass_fractions={"C": 0.5, "O": 0.5}, basis="wet", source="x")
    with pytest.raises(ValidationError, match="sum to"):
        ElementalComposition(mass_fractions={"C": 0.5, "H": 0.06}, source="x")
    with pytest.raises(ValidationError, match="carbon"):
        ElementalComposition(mass_fractions={"H": 0.1, "O": 0.9}, source="x")
    with pytest.raises(ValidationError, match="source"):
        ElementalComposition()


# -- acceptance: the growth reaction in propagate and the element gate --------------------------


def test_growth_reaction_balances_in_propagate_and_passes_the_element_gate(tmp_path):
    reaction = Reaction.model_validate(yaml.safe_load(REACTIONS)["reactions"][0])
    formulas = {
        "GLC": "C6H12O6",
        "NH3": "NH3",
        "O2": "O2",
        "X": "CH1.8O0.5N0.2",
        "CO2": "CO2",
        "H2O": "H2O",
    }
    assert element_change(reaction, formulas) == {}

    ws = _plant(tmp_path)
    process, _ = load(ws.root)
    result = run(ws, process, "design", write=True)
    assert result.written == 1
    s2 = yaml.safe_load((ws.root / "process/flowsheet.yaml").read_text())["streams"][1]
    design = s2["state"]["design"]
    # 10 kmol/h glucose, 90 % converted: extent 9 kmol/h
    moles = {"GLC": 1.0, "NH3": 10 - 5.4, "O2": 40 - 25.65, "X": 27.0, "CO2": 27.0}
    moles["H2O"] = 40 + 37.8
    total = sum(moles.values())
    assert design["flow"] == {**design["flow"], "unit": "kg/h"}
    assert design["flow"]["value"] == pytest.approx(3972.39, rel=1e-5)  # the feed's mass
    for name, n in moles.items():
        assert design["composition"]["values"][name] == pytest.approx(n / total, rel=1e-5)
    found = _findings(ws)
    assert not [f.format() for f in found if f.level == "error"]
    assert not [f for f in found if "element" in f.rule or "lump" in f.rule]


def test_an_unbalanced_growth_reaction_fails_the_element_gate(tmp_path):
    ws = _plant(tmp_path, reactions=REACTIONS.replace("X: 3, CO2: 3", "X: 3, CO2: 2"))
    errors = [f for f in _findings(ws) if f.rule == "cheme.reaction-element-balance"]
    assert errors and "C -1" in errors[0].message


def test_a_lump_given_by_mass_fractions_gets_its_derived_formula(tmp_path):
    fractions = mass_fractions("CH1.8O0.5N0.2", 0.05)
    text = ", ".join(f"{e}: {v:.6f}" for e, v in fractions.items())
    biomass = (
        "  - id: X\n    name: Biomass\n    molar_mass: 24.626\n"
        f"    elemental_composition: {{mass_fractions: {{{text}}}, ash: 0.05, source: Doran}}\n"
    )
    ws = _plant(tmp_path, biomass=biomass)
    process, _ = load(ws.root)
    assert process.formulas()["X"] == "CH1.8O0.5N0.2"
    assert process.components()["X"].ash() == pytest.approx(0.05)
    run(ws, process, "design", write=True)
    assert not [f.format() for f in _findings(ws) if f.level in ("error", "warning")]


def test_a_fractional_formula_needs_a_declared_lump(tmp_path):
    ws = _plant(tmp_path, biomass="  - {id: X, name: Biomass, formula: CH1.8O0.5N0.2}\n")
    found = [f for f in _findings(ws) if f.rule == "cheme.process-lump-formula"]
    assert found and found[0].level == "error" and found[0].line


def test_lump_formula_and_molar_mass_checked_against_the_composition(tmp_path):
    biomass = (
        "  - id: X\n    name: Biomass\n    formula: CH1.6O0.5N0.2\n    molar_mass: 25.9\n"
        "    elemental_composition:\n"
        "      mass_fractions: {C: 0.4633, H: 0.0700, O: 0.3086, N: 0.1081}\n"
        "      ash: 0.05\n      source: measured\n"
    )
    found = {f.rule: f for f in _findings(_plant(tmp_path, biomass=biomass))}
    assert "in H" in found["cheme.process-lump-composition"].message
    assert found["cheme.process-lump-molar-mass"].level == "warning"


# -- LCA composition ----------------------------------------------------------------------------


def test_lca_carbon_content_reads_the_lump_formula(tmp_path):
    process, _ = load(_plant(tmp_path).root)
    fractions = carbon_fractions(process.formulas())
    assert fractions["X"] == pytest.approx(12.011 / 24.6263, rel=1e-6)


# -- the data file ------------------------------------------------------------------------------


def test_the_standard_lumps_are_sourced_and_consistent():
    assert {"microbial-biomass", "beet-molasses", "corn-steep-liquor", "yeast-extract"} <= set(
        lumps()
    )
    for name, entry in lumps().items():
        assert entry["source"] and entry["variability"] and entry["status"], name
        if entry.get("formula"):
            derived = mass_fractions(entry["formula"])
            for element, value in entry["mass_fractions"].items():
                assert value == pytest.approx(derived[element], abs=1e-4), (name, element)
            assert entry["molar_mass_ash_free"] == pytest.approx(
                molar_mass(entry["formula"]), abs=0.01
            )
            composition = ElementalComposition(
                mass_fractions=entry["mass_fractions"], source=entry["source"]
            )
            derived = parse_formula(composition.formula())
            for element, n in parse_formula(entry["formula"]).items():
                assert derived[element] == pytest.approx(n, abs=0.005), (name, element)
    assert lump("microbial-biomass")["formula"] == "CH1.8O0.5N0.2"
    assert lump("no-such-lump") is None
