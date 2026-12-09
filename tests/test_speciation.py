"""Aqueous acid-base speciation (domains/chemistry/speciation.py, `cheme chemistry speciation`)
and the ionic charge of a component (process/materials.yaml `charge:`, ADR 0084).

The acceptance cases of #451: Tris with HCl to the 1:1 salt (end-point pH and HCl demand) and
the HCN fraction against pH (50 % at pH = pK at I = 0; at I > 0 at the apparent pK', the pK
corrected with the Davies activity coefficient of CN-). Independent checks: the pH of the
IUPAC primary and secondary standard buffers (Buck et al. 2002) and the ion product of water
at 0 and 50 C (Harned and Owen 1958).
"""

from __future__ import annotations

import json
import math
import re
import subprocess
import sys

import pytest
from typer.testing import CliRunner

from chemeascode.domains.chemistry import speciation as sp

runner = CliRunner()


# -- the data -------------------------------------------------------------------------------------


def test_the_data_are_versioned_and_sourced():
    table = sp.acid_base_table()
    assert table.meta["version"] == 1
    assert table.temperature_range_K == (273.15, 323.15)
    assert table.activity.max_ionic_strength_mol_per_kg == 0.5
    assert "Davies" in table.activity.source and "Stumm" in table.activity.source
    # transcribed from Goldberg, Kishore and Lennen (2002), Section 8, as printed
    goldberg = {
        "tris": [(8.072, 47.45, -59)],
        "acetate": [(4.756, -0.41, -142)],
        "ammonia": [(9.245, 51.95, 8)],
        "phosphate": [(2.148, -8.0, -141), (7.198, 3.6, -230), (12.35, 16.0, -242)],
        "carbonate": [(6.351, 9.15, -371), (10.329, 14.70, -249)],
    }
    for sid, steps in goldberg.items():
        system = table.system(sid)
        assert "Goldberg" in system.source
        assert [(p.pK, p.dH_kJ_per_mol, p.dCp_J_per_K_mol) for p in system.steps] == steps
    assert table.system("cyanide").steps[0].pK == 9.21
    assert "Izatt" in table.system("cyanide").source
    for s in table.systems:
        assert s.source.strip()
    # every reagent is electroneutral by construction: its released protons are whole numbers
    assert table.acid_equivalents(table.reagent("HCl")) == 1
    assert table.acid_equivalents(table.reagent("NaOH")) == -1
    assert table.acid_equivalents(table.reagent("H2SO4")) == 1
    assert table.acid_equivalents(table.reagent("Tris")) == 0
    assert table.acid_equivalents(table.reagent("Na3PO4")) == 0


def test_the_reagents_are_the_compounds_named():
    identifiers = pytest.importorskip("chemicals.identifiers")
    checked = 0
    for reagent in sp.acid_base_table().reagents:
        try:
            cas = identifiers.CAS_from_any(reagent.cas)
        except ValueError:
            continue  # not in chemicals' database
        assert cas == reagent.cas, reagent.id
        checked += 1
    assert checked >= 20


def test_debye_hueckel_slope():
    # 3 A_phi / ln 10 with Pitzer's A_phi = 0.3915 at 25 C is 0.5100; Robinson and Stokes' 0.5091
    assert sp.debye_hueckel_A(298.15) == pytest.approx(0.5108, abs=0.001)
    assert sp.debye_hueckel_A(273.15) < sp.debye_hueckel_A(298.15) < sp.debye_hueckel_A(323.15)


def test_the_ion_product_of_water_against_harned_and_owen():
    """pKw 14.943 (0 C), 13.995 (25 C), 13.262 (50 C): H. S. Harned and B. B. Owen, The Physical
    Chemistry of Electrolytic Solutions, 3rd ed., Reinhold 1958, Table 15-2-1A; 25 C Bandura and
    Lvov (2006)."""
    for t, pkw in ((273.15, 14.943), (298.15, 13.995), (323.15, 13.262)):
        state = sp.speciate({"NaCl": 0.001}, t)
        assert state.pKw == pytest.approx(pkw, abs=0.02), t
        # pure water (with a trace of a spectator salt) is neutral: pH = pKw / 2 + log gamma
        assert state.pH == pytest.approx(state.pKw / 2, abs=0.02)


# -- acceptance -----------------------------------------------------------------------------------


def test_tris_with_hcl_to_the_one_to_one_salt():
    """Tris 0.1 mol/kg + HCl to TrisH+ Cl-: the HCl demand is 0.1 mol/kg, and the end point is a
    0.1 mol/kg Tris-HCl solution, pH = (pK - log10 m)/2 - log10 gamma_1 (weak acid, Davies)."""
    result = sp.speciate({"Tris": 0.1}, salt=("tris", "TrisH+"))
    demand = result.demand
    assert demand is not None and demand.titrant == "HCl" and demand.basis == "salt"
    assert demand.amount_mol_per_kg == pytest.approx(0.1, rel=1e-12)
    a = sp.debye_hueckel_A(298.15)
    ionic = 0.1
    log_g1 = -a * (math.sqrt(ionic) / (1 + math.sqrt(ionic)) - 0.3 * ionic)
    expected = 0.5 * (8.072 - math.log10(0.1)) - log_g1
    assert demand.end_point_pH == pytest.approx(expected, abs=0.003)
    assert demand.end_point_pH == pytest.approx(4.64, abs=0.01)
    # the same end point from the salt itself, and from Tris with the HCl added
    salt = sp.speciate({"Tris-HCl": 0.1})
    both = sp.speciate({"Tris": 0.1, "HCl": 0.1})
    assert salt.pH == pytest.approx(demand.end_point_pH, abs=1e-9)
    assert both.pH == pytest.approx(demand.end_point_pH, abs=1e-9)
    assert salt.systems[0].fractions["TrisH+"] > 0.999
    # the base itself: pH 10.53, a weak base 0.1 mol/kg
    assert result.pH == pytest.approx(10.53, abs=0.01)
    # half neutralised: the buffer at its apparent pK', the largest buffer capacity
    half = sp.speciate({"Tris": 0.1, "HCl": 0.05})
    tris = half.systems[0]
    assert half.pH == pytest.approx(tris.apparent_pK[0], abs=0.01)
    assert half.buffer_capacity_mol_per_kg_pH > 0.05  # ln10 * 0.1 / 4 = 0.0576 at the pK
    # from the salt back to the base needs a base
    back = sp.speciate({"Tris-HCl": 0.1}, salt=("tris", "Tris"))
    assert back.demand.titrant == "NaOH"
    assert back.demand.amount_mol_per_kg == pytest.approx(0.1)


def test_hcn_fraction_against_ph_reproduces_its_pk():
    """At I = 0 the HCN and CN- fractions are equal at pH = pK = 9.21 (25 C); at I = 0.1 mol/kg
    at the apparent pK' = pK + log10 gamma(CN-) (Davies, HCN neutral), about 9.10."""
    sweep = [round(7.0 + 0.01 * i, 2) for i in range(401)]
    fractions = [sp.species_fractions("cyanide", ph).fractions["HCN"] for ph in sweep]
    assert all(a > b for a, b in zip(fractions, fractions[1:], strict=False))  # falls with pH
    half = next(ph for ph, f in zip(sweep, fractions, strict=True) if f <= 0.5)
    assert half == pytest.approx(9.21, abs=0.005)
    at_pk = sp.species_fractions("cyanide", 9.21)
    assert at_pk.fractions["HCN"] == pytest.approx(0.5, abs=1e-12)
    assert at_pk.apparent_pK == pytest.approx([9.21])
    # one pH unit below the pK: 10/11 HCN
    assert sp.species_fractions("cyanide", 8.21).fractions["HCN"] == pytest.approx(10 / 11)
    salty = sp.species_fractions("cyanide", 9.21, ionic_strength=0.1)
    a = sp.debye_hueckel_A(298.15)
    log_g1 = -a * (math.sqrt(0.1) / (1 + math.sqrt(0.1)) - 0.3 * 0.1)
    assert salty.apparent_pK[0] == pytest.approx(9.21 + log_g1, abs=1e-9)
    assert salty.apparent_pK[0] == pytest.approx(9.10, abs=0.01)
    assert sp.species_fractions("cyanide", salty.apparent_pK[0], ionic_strength=0.1).fractions[
        "HCN"
    ] == pytest.approx(0.5, abs=1e-9)
    # in a solution: NaCN brought to pH 9.21 with HCl is at its apparent pK, not half HCN
    cyanide = sp.speciate({"NaCN": 0.01}, target_ph=9.21)
    end = sp.speciate({"NaCN": 0.01, "HCl": cyanide.demand.amount_mol_per_kg})
    assert end.pH == pytest.approx(9.21, abs=1e-6)
    assert end.systems[0].fractions["HCN"] < 0.5
    # at cyanidation pH (10.5-11) nearly all cyanide is CN-
    assert sp.species_fractions("cyanide", 10.5).fractions["CN-"] > 0.95


# -- independent checks ---------------------------------------------------------------------------

#: pH(S) at 25 C of the IUPAC standards: R. P. Buck et al., Measurement of pH. Definition,
#: standards and procedures (IUPAC Recommendations 2002), Pure Appl. Chem. 74 (2002) 2169-2200,
#: Tables 2 and 3 (molality basis).
STANDARDS = [
    ({"KH2PO4": 0.025, "Na2HPO4": 0.025}, 6.865),
    ({"KH2PO4": 0.008695, "Na2HPO4": 0.03043}, 7.413),
    ({"boric-acid": 0.04, "NaOH": 0.02}, 9.180),  # 0.01 mol/kg borax = 2 B(OH)3 + 2 B(OH)4-
    ({"NaHCO3": 0.025, "Na2CO3": 0.025}, 10.012),
]


@pytest.mark.parametrize(("composition", "ph"), STANDARDS)
def test_standard_buffers(composition, ph):
    """The screening reproduces the standards within 0.02 (the Davies convention against the
    Bates-Guggenheim convention of pH(S) and the transcribed pKs)."""
    assert sp.speciate(composition).pH == pytest.approx(ph, abs=0.02)


def test_temperature_dependence_follows_van_t_hoff():
    """Tris: dH = 47.45 kJ/mol makes its pK fall by about 0.028 per K."""
    cold = sp.species_fractions("tris", 8.0, 283.15).pK[0]
    warm = sp.species_fractions("tris", 8.0, 310.15).pK[0]
    slope = (warm - cold) / 27.0
    assert slope == pytest.approx(-0.028, abs=0.002)
    # acetic acid barely moves (dH = -0.41 kJ/mol): the heat-capacity term dominates
    pk = [sp.species_fractions("acetate", 4.0, t).pK[0] for t in (273.15, 298.15, 323.15)]
    assert max(pk) - min(pk) < 0.05 and pk[1] == pytest.approx(4.756)


def test_buffer_capacity_matches_a_finite_difference():
    composition = {"NaH2PO4": 0.02, "Na2HPO4": 0.02}
    state = sp.speciate(composition)
    step = 1e-5
    up = sp.speciate({**composition, "NaOH": step}).pH
    down = sp.speciate({**composition, "HCl": step}).pH
    numeric = 2 * step / (up - down)
    assert state.buffer_capacity_mol_per_kg_pH == pytest.approx(numeric, rel=1e-3)
    # Van Slyke's at fixed activity coefficients misses the change of I (here 4 %) ...
    fixed = state.buffer_capacity_fixed_gamma_mol_per_kg_pH
    assert fixed == pytest.approx(numeric, rel=0.06) and fixed != pytest.approx(numeric, rel=0.01)
    assert abs(state.charge_residual_mol_per_kg) < 1e-12
    # ... which vanishes in a dilute solution, where both are ln10 C / 4 at the pK
    dilute = sp.speciate({"acetic-acid": 1e-4, "sodium-acetate": 1e-4})
    assert dilute.buffer_capacity_mol_per_kg_pH == pytest.approx(
        dilute.buffer_capacity_fixed_gamma_mol_per_kg_pH, rel=0.01
    )


def test_target_ph_demand():
    result = sp.speciate({"H3PO4": 0.05}, target_ph=7.0)
    demand = result.demand
    assert demand.titrant == "NaOH" and demand.basis == "target-pH"
    check = sp.speciate({"H3PO4": 0.05, "NaOH": demand.amount_mol_per_kg})
    assert check.pH == pytest.approx(7.0, abs=1e-6)
    # between one and two equivalents of the triprotic acid
    assert 0.05 < demand.amount_mol_per_kg < 0.10
    acid = sp.speciate({"NH3": 0.01}, target_ph=5.0, titrant="HNO3").demand
    assert acid.titrant == "HNO3" and acid.amount_mol_per_kg == pytest.approx(0.01, rel=0.01)


# -- refusals -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("args", "kwargs", "rule", "text"),
    [
        (({"NaCl": 0.6},), {}, "ionic-strength", "above 0.5 mol/kg"),
        (({"Na2HPO4": 0.3},), {}, "ionic-strength", "above 0.5 mol/kg"),
        (({"Tris": 0.1}, 353.15), {}, "range", "outside 273.15-323.15 K"),
        (({"sugar": 0.1},), {}, "unknown", "no reagent 'sugar'"),
        (({},), {}, "composition", "no reagent given"),
        (({"Tris": -1.0},), {}, "composition", "not a non-negative number"),
        (({"Tris": 0.1},), {"salt": ("tris", "Tris")}, "end-point", "already added as Tris"),
        (({"Tris": 0.1},), {"salt": ("acetate", "CH3COO-")}, "end-point", "no reagent of"),
        (({"Tris": 0.1},), {"salt": ("tris", "X")}, "end-point", "has no form 'X'"),
        (({"Tris": 0.1},), {"salt": ("tris", "TrisH+"), "titrant": "NaOH"}, "titrant", "acid"),
        (({"Tris": 0.1},), {"salt": ("tris", "TrisH+"), "titrant": "NH4Cl"}, "titrant", "strong"),
        (({"Tris": 0.1},), {"target_ph": 7, "salt": ("tris", "TrisH+")}, "end-point", "not both"),
        (({"Tris": 0.4},), {"target_ph": 1.0}, "end-point", "not reached"),
    ],
)
def test_outside_the_range_is_refused(args, kwargs, rule, text):
    with pytest.raises(sp.SpeciationError, match=re.escape(text)) as refused:
        sp.speciate(*args, **kwargs)
    assert refused.value.rule == f"cheme.chemistry-speciation-{rule}"
    assert refused.value.hint


def test_fractions_refusals():
    with pytest.raises(sp.SpeciationError, match="above 0.5"):
        sp.species_fractions("cyanide", 9.0, ionic_strength=1.0)
    with pytest.raises(sp.SpeciationError, match="no acid-base system"):
        sp.species_fractions("arsenate", 9.0)


def test_the_module_needs_neither_typer_nor_an_extra():
    code = (
        "import sys\n"
        "from chemeascode.domains.chemistry.speciation import speciate\n"
        "speciate({'Tris': 0.1})\n"
        "print(sorted(m for m in ('typer', 'scipy', 'cantera', 'thermo') if m in sys.modules))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], check=False, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "[]"


# -- the CLI --------------------------------------------------------------------------------------


def test_cli_matches_the_function(tmp_path, monkeypatch):
    from chemeascode.interfaces.cli import app

    monkeypatch.chdir(tmp_path)  # needs no plant repository
    shown = runner.invoke(
        app, ["chemistry", "speciation", "-a", "Tris=0.1", "--salt", "tris:TrisH+", "--json"]
    )
    assert shown.exit_code == 0, shown.output
    direct = sp.speciate({"Tris": 0.1}, salt=("tris", "TrisH+"))
    assert json.loads(shown.output) == json.loads(direct.model_dump_json())
    text = runner.invoke(
        app, ["chemistry", "speciation", "-a", "Tris=0.1", "--salt", "tris:TrisH+",
              "--temperature", "25", "--temperature-unit", "°C"],
    )  # fmt: skip
    assert text.exit_code == 0, text.output
    assert "demand (salt tris:TrisH+): 0.1 mol HCl per kg water; end point pH 4.643" in text.output
    fractions = runner.invoke(
        app, ["chemistry", "speciation", "--system", "cyanide", "--ph", "9.21"]
    )
    assert fractions.exit_code == 0 and "HCN: 0.500000" in fractions.output
    refused = runner.invoke(app, ["chemistry", "speciation", "-a", "NaCl=1"])
    assert refused.exit_code == 3
    assert "refused cheme.chemistry-speciation-ionic-strength" in refused.output
    bad = runner.invoke(app, ["chemistry", "speciation", "-a", "Tris"])
    assert bad.exit_code == 2
    listed = runner.invoke(app, ["chemistry", "speciation", "--list"])
    assert "system cyanide: HCN / CN- (pK 9.21 at 25 C)" in listed.output
    assert "reagent Tris-HCl" in listed.output


# -- the charge of a component --------------------------------------------------------------------

MATERIALS = """\
schema: cheme/process/v1
kind: materials
components:
  - {id: NH3, name: ammonia, formula: NH3, molar_mass: 17.031}
  - {id: HCl, name: hydrogen chloride, formula: HCl, molar_mass: 36.461}
  - {id: NH4+, name: ammonium, formula: NH4, charge: 1, molar_mass: 18.039}
  - {id: Cl-, name: chloride, formula: Cl, charge: -1, molar_mass: 35.453}
"""

REACTIONS = """\
schema: cheme/reactions/v1
kind: reactions
reactions:
  - id: R1
    stoichiometry: {NH3: -1, HCl: -1, NH4+: 1, Cl-: 1}
    phase: liquid
"""

FLOWSHEET = """\
schema: cheme/process/v1
kind: flowsheet
feeds:
  - {id: F, ports: [{id: out, direction: out}]}
products:
  - {id: P, ports: [{id: in, direction: in}]}
blocks:
  - id: N
    class: ReactingChemicals
    reactions: [R1]
    ports:
      - {id: in, direction: in}
      - {id: out, direction: out}
streams:
  - id: S1
    from: F.out
    to: N.in
    state:
      design:
        flow: {value: 53.492, provenance: given}
        composition: {basis: mass_fraction, values: {NH3: 0.318384, HCl: 0.681616},
                      provenance: given}
  - id: S2
    from: N.out
    to: P.in
    state:
      design:
        flow: {value: 53.492, provenance: given}
        composition: {basis: mass_fraction, values: {NH4+: 0.337228, Cl-: 0.662772},
                      provenance: given}
"""


def _plant(tmp_path, materials=MATERIALS):
    root = tmp_path / "plant"
    (root / "process").mkdir(parents=True)
    (root / "plant.yaml").write_text("name: charge-test\nstage: concept\nsheets: []\n")
    (root / "process/materials.yaml").write_text(materials)
    (root / "process/reactions.yaml").write_text(REACTIONS)
    (root / "process/flowsheet.yaml").write_text(FLOWSHEET)
    return root


def test_component_charge_balances_reactions_and_reactive_nodes(tmp_path):
    from chemeascode.domains.process.model import balances, load, rules
    from chemeascode.domains.process.schema import Component

    # optional: a component without it is neutral and dumps as before
    assert "charge" not in Component(id="W", name="water").model_dump()
    assert Component(id="X", name="x", charge=-2).charge == -2
    process, found = load(_plant(tmp_path))
    assert process.charges() == {"NH4+": 1, "Cl-": -1}
    findings = found + rules(process)
    assert not [f.format() for f in findings if f.level == "error"]
    (balance,) = [b for b in balances(process, "design") if b.node == "N"]
    assert balance.status == "ok", balance.failing
    # chloride declared without its charge: the reaction and the node no longer balance charge
    process, found = load(_plant(tmp_path / "b", MATERIALS.replace(" charge: -1,", "")))
    [finding] = [f for f in rules(process) if f.rule == "cheme.reaction-charge-balance"]
    assert finding.level == "error" and finding.line and finding.ids == ["R1"]
    assert "+1 created" in finding.message and "charge:" in finding.hint
    (balance,) = [b for b in balances(process, "design") if b.node == "N"]
    assert balance.failing == ["charge +0 kmol/h in, +1 kmol/h out"], balance


def test_reaction_charge_rule_alone():
    from chemeascode.domains.chemistry.reactions import Reactions, charge_change
    from chemeascode.domains.chemistry.reactions import rules as reaction_rules

    reactions = Reactions.model_validate(
        {
            "schema": "cheme/reactions/v1",
            "kind": "reactions",
            "reactions": [{"id": "D", "stoichiometry": {"H3PO4": -1, "H2PO4-": 1, "H+": 1}}],
        }
    )
    formulas = {"H3PO4": "H3PO4", "H2PO4-": "H2PO4", "H+": "H"}
    rules_of = {f.rule for f in reaction_rules(reactions, None, formulas)}
    assert "cheme.reaction-charge-balance" not in rules_of  # no charges given: neutral
    found = reaction_rules(reactions, None, formulas, {"H2PO4-": -1, "H+": 1})
    assert "cheme.reaction-charge-balance" not in {f.rule for f in found}
    found = reaction_rules(reactions, None, formulas, {"H2PO4-": -1})
    assert "cheme.reaction-charge-balance" in {f.rule for f in found}
    assert charge_change({"A": -1, "B": 2}, {"B": -1}) == -2
