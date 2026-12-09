"""An antisolvent crystallizer and a hydrate's bound water at the dryer (ADR 0091).

The Tris table is Table 2 of Schindler, P., Robinson, R. A. and Bates, R. G. (1968), "Solubility
of tris(hydroxymethyl)aminomethane in water-methanol solvent mixtures and medium effects in the
dissociation of the protonated base", J. Res. Natl. Bur. Stand. 72A(2), 141-148,
doi:10.6028/jres.072A.014: the solubility S in moles per kilogram of solvent (the solute-free
water-methanol mixture) at 15, 25 and 35 C and 0 to 100 wt % methanol, transcribed from the
printed table. The 35 C, 70 wt % entry is printed as 2.503 although the paper's own Table 3
(log m-gamma_B = 0.549 = log(7.261 / S)) implies about 2.05: it is kept as printed here.

Every other value is a hand calculation written out in the test, or a test value labelled as
such (the Jouyban-Acree constants and the hydrate's table are not any substance's).
"""

from __future__ import annotations

import math

import pytest
import yaml

from chemeascode.domains.chemistry.formulas import ATOMIC_MASS
from chemeascode.domains.process.crystallization import (
    Liquor,
    Slurry,
    Unsupported,
    crystal_form,
    crystallizer_report,
    jouyban_acree,
    jouyban_deviation,
    report_text,
    solve_train,
    table_solubility,
    table_value,
)
from chemeascode.domains.process.model import load, rules, stream_flows
from chemeascode.domains.process.model_basis import model_bases
from chemeascode.domains.process.propagate import run
from chemeascode.domains.process.schema import Crystallizer, Dryer, Solubility
from chemeascode.foundation.workspace import Workspace

#: Schindler, Robinson and Bates 1968, Table 2: mol of Tris per kg of solvent
METHANOL_WT = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
TRIS_15C = [4.593, 3.940, 3.363, 2.845, 2.382, 1.920, 1.455, 1.022, 0.6727, 0.3700, 0.2186]
TRIS_25C = [5.780, 5.092, 4.450, 3.821, 3.223, 2.622, 2.009, 1.440, 0.9359, 0.5368, 0.2918]
TRIS_35C = [7.261, 6.550, 5.827, 5.087, 4.366, 3.610, 2.813, 2.503, 1.356, 0.8443, 0.4266]
TEMPERATURES = [288.15, 298.15, 308.15]
#: kg/kmol of Tris, C4H11NO3, from the atomic masses the package uses
TRIS = 4 * ATOMIC_MASS["C"] + 11 * ATOMIC_MASS["H"] + ATOMIC_MASS["N"] + 3 * ATOMIC_MASS["O"]
SOURCE = (
    "Schindler, Robinson, Bates 1968, J. Res. NBS 72A(2):141-148, Table 2 "
    "(doi:10.6028/jres.072A.014)"
)


def _table(**extra):
    return {
        "antisolvent": "MEOH",
        "temperatures": TEMPERATURES,
        "fractions": METHANOL_WT,
        "values": [TRIS_15C, TRIS_25C, TRIS_35C],
        **extra,
    }


def _solubility(**extra):
    return Solubility(
        unit="mol/kg_solvent", table=_table(**extra), provenance="given", source=SOURCE
    )


# -- the table: Schindler, Robinson and Bates 1968 reproduced, refused outside -------------------


def test_the_tris_table_reproduces_the_paper_at_every_point():
    spec = _solubility()
    for t, row in zip(TEMPERATURES, [TRIS_15C, TRIS_25C, TRIS_35C], strict=True):
        for w, m in zip(METHANOL_WT, row, strict=True):
            assert table_value(spec.table, t, w) == pytest.approx(m, rel=1e-12)
            # mol/kg -> kg of Tris per kg of the solute-free water-methanol mixture
            assert table_solubility(spec, t, w, TRIS) == pytest.approx(m * TRIS / 1000, rel=1e-12)


def test_the_table_is_bilinear_inside_against_a_hand_calculation():
    spec = _solubility()
    # 20 C, 45 wt % methanol: halfway between 15 and 25 C and between 40 and 50 %:
    # 15 C: (2.382 + 1.920) / 2 = 2.151; 25 C: (3.223 + 2.622) / 2 = 2.9225; mean 2.53675
    assert table_value(spec.table, 293.15, 0.45) == pytest.approx(2.53675, rel=1e-12)
    # 30 C, 72 wt %: 25 C: 1.440 + 0.2 (0.9359 - 1.440) = 1.33918; 35 C: 2.503 + 0.2 (1.356 -
    # 2.503) = 2.2736; mean 1.80639
    assert table_value(spec.table, 303.15, 0.72) == pytest.approx(1.80639, rel=1e-12)


@pytest.mark.parametrize("temperature", [288.15 - 0.01, 308.15 + 0.01, 278.15, 323.15])
def test_the_tris_table_refuses_outside_15_to_35_c(temperature):
    with pytest.raises(Unsupported, match="outside the solubility table .*no extrapolation"):
        table_value(_solubility().table, temperature, 0.5)


def test_a_fraction_outside_the_table_is_refused():
    narrow = Solubility(
        unit="mol/kg_solvent",
        table={
            "antisolvent": "MEOH",
            "temperatures": TEMPERATURES,
            "fractions": METHANOL_WT[2:6],
            "values": [r[2:6] for r in (TRIS_15C, TRIS_25C, TRIS_35C)],
        },
        provenance="given",
        source=SOURCE,
    )
    assert table_value(narrow.table, 298.15, 0.2) == pytest.approx(4.450)
    with pytest.raises(Unsupported, match="antisolvent mass fraction 0.1 is outside"):
        table_value(narrow.table, 298.15, 0.1)
    with pytest.raises(Unsupported, match="antisolvent mass fraction 0.6 is outside"):
        table_value(narrow.table, 298.15, 0.6)


def test_the_schema_checks_the_table_and_where_it_may_be_used():
    with pytest.raises(ValueError, match="one row per temperature"):
        _solubility(values=[TRIS_15C, TRIS_25C])
    with pytest.raises(ValueError, match="strictly increasing"):
        _solubility(fractions=list(reversed(METHANOL_WT)))
    with pytest.raises(ValueError, match="points, value or table"):
        Solubility(unit="mol/kg_solvent", table=_table(), value=1.0, provenance="given")
    with pytest.raises(ValueError, match="with a table: only"):
        Solubility(unit="mol/kg_solvent", value=1.0, provenance="given")
    with pytest.raises(ValueError, match="solute-free solvent mixture"):
        Solubility(
            unit="kg/kg_solvent", table=_table(), measured_in="mother_liquor", provenance="given"
        )
    with pytest.raises(ValueError, match="neat solvents' columns"):
        Solubility(
            unit="mol/kg_solvent",
            table=_table(
                fractions=METHANOL_WT[:-1],
                values=[r[:-1] for r in (TRIS_15C, TRIS_25C, TRIS_35C)],
                jouyban_acree={"constants": [100.0], "provenance": "assumed"},
            ),
            provenance="given",
        )
    base = {
        "solute": "TRIS",
        "solvent": "H2O",
        "crystal": "TRIS_S",
        "basis": "solubility",
        "temperature": 288.15,
        "solubility": _solubility().model_dump(),
        "outlets": {"slurry": "out"},
    }
    with pytest.raises(ValueError, match="the antisolvent is the crystallizer's one spectator"):
        Crystallizer(**base)
    with pytest.raises(ValueError, match="one spectator"):
        Crystallizer(**base, spectators=["MEOH", "NACL"])
    with pytest.raises(ValueError, match="vapour of a solvent mixture"):
        Crystallizer(
            **{**base, "outlets": {"slurry": "out", "vapour": "v"}},
            spectators=["MEOH"],
            evaporation={"flow": 1.0, "provenance": "assumed"},
        )
    spec = Crystallizer(**base, spectators=["MEOH"])
    # the old forms dump as before: no table key unless one is given
    plain = Solubility(unit="kg/kg_solvent", points=[(298.15, 0.01)], provenance="assumed")
    assert "table" not in plain.model_dump(mode="json")
    assert spec.model_dump(mode="json")["solubility"]["table"]["antisolvent"] == "MEOH"


# -- the train: drowning out against a hand calculation ------------------------------------------


def _liquor(spec, temperature):
    return Liquor(
        molar_mass={"MEOH": 32.042},
        basis="liquor",
        antisolvent="MEOH",
        composition=lambda w: table_solubility(spec, temperature, w, TRIS),
    )


def test_drowning_out_tris_with_methanol_against_a_hand_calculation():
    # 80 kg/h Tris in 100 kg/h water (0.80 kg/kg, below its 35 C solubility 7.261 x 0.121136 =
    # 0.8796) drowned out with 100 kg/h methanol at 15 C: 50 wt % methanol solute-free, s =
    # 1.920 mol/kg = 1.920 x TRIS / 1000 kg/kg of the mixture, C = 80 - s x 200 (anhydrous)
    form = crystal_form("C4H11NO3", "H2O", "C4H11NO3")
    feed = Slurry(solute=80.0, solvent=100.0, spectators={"MEOH": 100.0})
    result = solve_train(feed, form, temperature=288.15, liquor=_liquor(_solubility(), 288.15))
    s = 1.920 * TRIS / 1000
    assert result.crystals_formed == pytest.approx(80 - s * 200, rel=1e-12)
    assert result.liquor["solubility"] == pytest.approx(s, rel=1e-12)
    # per kg of free water: s x (100 + 100) / 100
    assert result.solubility == pytest.approx(2 * s, rel=1e-12)
    assert abs(result.balances["mass"]["residual"]) < 1e-9


def test_a_hydrate_takes_its_water_from_the_mixture_and_shifts_its_composition():
    # a test table (not a substance's), a dihydrate X(H2O)2 of X = NaCl only for the formulas:
    # the crystals take water out of the liquor, raising its methanol fraction; the solved
    # mother liquor is saturated at its own solute-free composition
    spec = Solubility(
        unit="kg/kg_solvent",
        table={
            "antisolvent": "MEOH",
            "temperatures": [280.0, 300.0],
            "fractions": [0.0, 0.5, 1.0],
            "values": [[0.30, 0.10, 0.02], [0.30, 0.10, 0.02]],
        },
        provenance="assumed",
        source="test values",
    )
    form = crystal_form("NaCl", "H2O", "NaCl(H2O)2")
    feed = Slurry(solute=60.0, solvent=200.0, spectators={"MEOH": 150.0})
    liquor = Liquor(
        molar_mass={"MEOH": 32.042},
        basis="liquor",
        antisolvent="MEOH",
        composition=lambda w: table_solubility(spec, 290.0, w, 58.44),
    )
    result = solve_train(feed, form, temperature=290.0, liquor=liquor)
    ml = result.streams["slurry"]
    w = 150.0 / (ml.solvent + 150.0)
    assert w > 150.0 / 350.0  # the hydrate's water left the liquor
    # saturated at its own composition: s(w) per kg of the solute-free mixture
    s = 0.30 + (0.10 - 0.30) * w / 0.5
    assert ml.solute == pytest.approx(s * (ml.solvent + 150.0), rel=1e-9)
    # the crystal's mass includes its water: anhydrous share a = 58.44 / (58.44 + 2 x 18.015)
    a = form.solute_fraction
    assert ml.crystal * a + ml.solute == pytest.approx(60.0, rel=1e-12)
    assert ml.crystal * (1 - a) + ml.solvent == pytest.approx(200.0, rel=1e-12)


# -- Jouyban-Acree across the fractions -----------------------------------------------------------


def test_jouyban_acree_against_a_hand_calculation():
    # f1 = 0.3, f2 = 0.7, s1 = 0.2918, s2 = 5.780 at 298.15 K, J = [100, -50, 20] K (test values):
    # sum J_i (f1 - f2)^i = 100 + 20 + 3.2 = 123.2; ln s = 0.3 ln 0.2918 + 0.7 ln 5.780 +
    # 0.21 x 123.2 / 298.15
    expected = math.exp(0.3 * math.log(0.2918) + 0.7 * math.log(5.780) + 0.21 * 123.2 / 298.15)
    assert jouyban_acree(5.780, 0.2918, 0.3, 298.15, [100.0, -50.0, 20.0]) == pytest.approx(
        expected, rel=1e-12
    )
    # no constants: log-linear in the fraction; the neat solvents are returned at the ends
    assert jouyban_acree(4.0, 1.0, 0.5, 300.0, [0.0]) == pytest.approx(2.0, rel=1e-12)
    assert jouyban_acree(4.0, 1.0, 0.0, 300.0, [123.0]) == pytest.approx(4.0, rel=1e-12)
    spec = _solubility(
        jouyban_acree={"constants": [0.0], "provenance": "assumed", "source": "test value"}
    )
    # the table's neat columns, linear in temperature, then across the fraction
    assert table_value(spec.table, 298.15, 0.5) == pytest.approx(
        math.sqrt(5.780 * 0.2918), rel=1e-12
    )
    # the fit is reported against the table's own values between the neat solvents
    worst = jouyban_deviation(spec.table)
    assert worst == pytest.approx(
        max(
            abs(math.exp((1 - w) * math.log(r[0]) + w * math.log(r[-1])) / v - 1)
            for r in (TRIS_15C, TRIS_25C, TRIS_35C)
            for w, v in list(zip(METHANOL_WT, r, strict=True))[1:-1]
        ),
        rel=1e-12,
    )


# -- the flowsheet: Tris drowned out with methanol, propagated and reported -----------------------


MATERIALS = """\
schema: cheme/process/v1
kind: materials
components:
  - {id: TRIS, name: tris(hydroxymethyl)aminomethane (dissolved), formula: C4H11NO3}
  - {id: TRIS_S, name: Tris crystals, formula: C4H11NO3, phase: solid}
  - {id: H2O, name: water, formula: H2O}
  - {id: MEOH, name: methanol, formula: CH4O}
  - {id: MGSO4, name: magnesium sulfate (dissolved), formula: MgSO4}
  - {id: EPSOM, name: magnesium sulfate heptahydrate, formula: MgSO4(H2O)7, phase: solid}
templates:
  - {id: liquor, components: [TRIS, TRIS_S, H2O, MEOH]}
"""


def _flowsheet(temperature=288.15):
    table = yaml.safe_dump(
        {
            "unit": "mol/kg_solvent",
            "table": _table(),
            "provenance": "given",
            "source": SOURCE,
        },
        default_flow_style=True,
        width=10_000,
    ).strip()
    return f"""\
schema: cheme/process/v1
kind: flowsheet
feeds:
  - {{id: AQ, ports: [{{id: out, direction: out}}]}}
  - {{id: AS, ports: [{{id: out, direction: out}}]}}
products:
  - {{id: P, ports: [{{id: in, direction: in}}]}}
blocks:
  - id: CR
    class: Crystallizing
    ports:
      - {{id: in, direction: in}}
      - {{id: anti, direction: in}}
      - {{id: cake, direction: out}}
      - {{id: ml, direction: out}}
    crystallizer:
      solute: TRIS
      solvent: H2O
      crystal: TRIS_S
      basis: solubility
      temperature: {temperature}
      spectators: [MEOH]
      solubility: {table}
      separation:
        solid_recovery: 1.0
        cake_liquid: {{value: 0.2, basis: per_kg_solid}}
        provenance: assumed
      outlets: {{cake: cake, mother_liquor: ml}}
  - id: STILL
    class: Distilling
    ports: [{{id: in, direction: in}}]
streams:
  - id: S1
    from: AQ.out
    to: CR.in
    template: liquor
    state:
      design:
        temperature: {{value: 308.15, provenance: given}}
        flow: {{value: 180, provenance: given}}
        composition: {{basis: mass_fraction, values: {{TRIS: 0.4444444444444444,
                      H2O: 0.5555555555555556}}, provenance: given}}
  - id: S2
    from: AS.out
    to: CR.anti
    template: liquor
    state:
      design:
        temperature: {{value: 288.15, provenance: given}}
        flow: {{value: 100, provenance: given}}
        composition: {{basis: mass_fraction, values: {{MEOH: 1.0}}, provenance: given}}
  - id: S3
    from: CR.cake
    to: P.in
    template: liquor
  - id: S4
    from: CR.ml
    to: STILL.in
    template: liquor
"""


def _plant(tmp_path, flowsheet, materials=MATERIALS):
    root = tmp_path / "plant"
    (root / "process").mkdir(parents=True)
    (root / "plant.yaml").write_text("name: antisolvent-test\nstage: concept\nsheets: []\n")
    (root / "process/materials.yaml").write_text(materials)
    (root / "process/flowsheet.yaml").write_text(flowsheet)
    return Workspace(root)


def test_tris_drowned_out_with_methanol_propagates_and_reports(tmp_path):
    ws = _plant(tmp_path, _flowsheet())
    process, found = load(ws.root)
    assert process is not None, [f.format() for f in found]
    assert not [f.format() for f in found + rules(process) if f.level == "error"]
    result = run(ws, process, "design", write=True)
    assert not [f.format() for f in result.findings if f.level == "error"]
    process, _ = load(ws.root)
    # the hand calculation of test_drowning_out_tris_with_methanol_against_a_hand_calculation:
    # 80 kg/h Tris, 100 water, 100 methanol; C = 80 - 200 s at 15 C and 50 wt % methanol
    s = 1.920 * TRIS / 1000
    crystals = 80 - 200 * s
    cake = stream_flows(
        process, next(x for x in process.flowsheet.streams if x.id == "S3"), "design"
    )
    assert cake.components["TRIS_S"] == pytest.approx(crystals, rel=1e-5)  # as written
    report = crystallizer_report(ws.root)
    (cr,) = [u for u in report.units if u["node"] == "CR"]
    anti = cr["solution"]["antisolvent"]
    assert anti["mass_fraction_solute_free"] == pytest.approx(0.5, rel=1e-9)
    assert anti["interpolation"] == "bilinear"
    assert anti["per_kg_product"] == pytest.approx(100 / crystals, rel=1e-6)
    # the cake holds 0.2 kg of liquor per kg of crystals, at the mother liquor's composition
    liquor = 200 + 200 * s
    held = 0.2 * crystals
    assert anti["leaves_kg_h"]["cake"] == pytest.approx(100 * held / liquor, rel=1e-6)
    assert anti["leaves_kg_h"]["mother_liquor"] == pytest.approx(
        100 * (1 - held / liquor), rel=1e-6
    )
    assert anti["destinations"]["mother_liquor"] == {
        "stream": "S4",
        "to": "STILL",
        "product": False,
    }
    assert anti["destinations"]["cake"]["product"] is True
    (finding,) = [f for f in report.findings if f.rule == "cheme.process-crystallizer-antisolvent"]
    assert finding.level == "info" and "kg per kg of product" in finding.message
    assert "to STILL" in finding.message and finding.hint and finding.file
    assert "antisolvent MEOH: 0.5 of the solute-free mother liquor" in report_text(report)
    (basis,) = [u for u in model_bases(process) if u.id == "CR"]
    assert "solubility table 288.15-308.15 K" in basis.detail
    # the table is sourced; the filter's recovery and cake liquid are assumed here
    assert basis.sourced is False and basis.detail.endswith("not sourced: separation")
    assert any("solvent mixture" in x for x in basis.limitations)


@pytest.mark.parametrize("temperature", [283.15, 313.15])
def test_the_tris_crystallizer_refuses_outside_15_to_35_c(tmp_path, temperature):
    ws = _plant(tmp_path, _flowsheet(temperature))
    process, _ = load(ws.root)
    (outside,) = [f for f in rules(process) if "outside the solubility table" in f.message]
    assert outside.level == "error" and outside.rule == "cheme.process-crystallizer"
    assert outside.line is not None and "no extrapolation" in outside.hint
    report = crystallizer_report(ws.root)
    assert not report.units or all(u["solution"] is None for u in report.units)


# -- the dryer: a hydrate's bound water against the residual moisture ----------------------------


DRYER_FLOWSHEET = """\
schema: cheme/process/v1
kind: flowsheet
feeds:
  - {id: W, ports: [{id: out, direction: out}]}
products:
  - {id: P, ports: [{id: in, direction: in}]}
  - {id: V, ports: [{id: in, direction: in}]}
blocks:
  - id: D
    class: Drying
    ports:
      - {id: in, direction: in}
      - {id: product, direction: out}
      - {id: vapour, direction: out}
    dryer:
      volatiles: [H2O]
      residual_moisture: {value: MOISTURE, basis: mass_fraction, provenance: assumed}
      temperature: 313.15
      hydrate: {crystal: EPSOM, anhydrous: MGSO4, water: H2O}
      outlets: {product: product, vapour: vapour}
streams:
  - id: S1
    from: W.out
    to: D.in
    state:
      design:
        temperature: {value: 298.15, provenance: given}
        flow: {value: 100, provenance: given}
        composition: {basis: mass_fraction, values: {EPSOM: 0.9, H2O: 0.1}, provenance: given}
  - id: S2
    from: D.product
    to: P.in
  - id: S3
    from: D.vapour
    to: V.in
"""


def test_a_moisture_below_the_hydrates_bound_water_is_a_warning(tmp_path):
    ws = _plant(tmp_path, DRYER_FLOWSHEET.replace("MOISTURE", "0.005"))
    process, _ = load(ws.root)
    assert not [f.format() for f in rules(process) if f.level == "error"]
    report = crystallizer_report(ws.root)
    (d,) = report.units
    hydrate = d["solution"]["hydrate"]
    assert hydrate["water_per_formula_unit"] == 7
    # 7 x 18.015 / (MgSO4 + 7 H2O), from the package's atomic masses
    water = 2 * ATOMIC_MASS["H"] + ATOMIC_MASS["O"]
    mgso4 = ATOMIC_MASS["Mg"] + ATOMIC_MASS["S"] + 4 * ATOMIC_MASS["O"]
    per_kg = 7 * water / (mgso4 + 7 * water)
    assert hydrate["bound_water_per_kg_crystal"] == pytest.approx(per_kg, rel=1e-12)
    # the product: 90 kg/h of crystals and 0.005 / 0.995 x 90 of free water
    product = 90 / 0.995
    assert hydrate["bound_water_mass_fraction"] == pytest.approx(90 * per_kg / product, rel=1e-9)
    assert hydrate["below"] is True
    (finding,) = [f for f in report.findings if f.rule == "cheme.process-dryer-hydrate"]
    assert finding.level == "warning" and "over-drying loses crystal water" in finding.message
    assert finding.line is not None and finding.hint
    assert "hydrate EPSOM: 7 H2O per formula unit" in report_text(report)
    # a moisture above the bound water: reported, no warning
    ws = _plant(
        tmp_path / "wet",
        DRYER_FLOWSHEET.replace("MOISTURE", "0.6").replace(
            "EPSOM: 0.9, H2O: 0.1", "EPSOM: 0.3, H2O: 0.7"
        ),
    )
    report = crystallizer_report(ws.root)
    assert report.units[0]["solution"]["hydrate"]["below"] is False
    assert not [f for f in report.findings if f.rule == "cheme.process-dryer-hydrate"]


def test_a_dryer_hydrate_must_be_one(tmp_path):
    with pytest.raises(ValueError, match="one of the dryer's volatiles"):
        Dryer(
            volatiles=["MEOH"],
            residual_moisture={"value": 0.01, "basis": "mass_fraction", "provenance": "assumed"},
            temperature=313.15,
            hydrate={"crystal": "EPSOM", "anhydrous": "MGSO4", "water": "H2O"},
            outlets={"product": "p", "vapour": "v"},
        )
    wrong = DRYER_FLOWSHEET.replace("MOISTURE", "0.005").replace(
        "anhydrous: MGSO4", "anhydrous: MEOH"
    )
    ws = _plant(tmp_path, wrong)
    process, _ = load(ws.root)
    (finding,) = [f for f in rules(process) if "hydrate" in f.message]
    assert finding.level == "error" and finding.rule == "cheme.process-dryer"
    # without hydrate: the dryer dumps as before
    plain = Dryer(
        volatiles=["H2O"],
        residual_moisture={"value": 0.01, "basis": "mass_fraction", "provenance": "assumed"},
        temperature=313.15,
        outlets={"product": "p", "vapour": "v"},
    )
    assert "hydrate" not in plain.model_dump(mode="json")
