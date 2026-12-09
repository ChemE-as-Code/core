"""TMRad and TD24 from measured decomposition kinetics, and the energetic-group screen (ADR 0088,
core#455): domains/safety/decomposition.py, domains/safety/energetic.py and their findings in
cheme process reactor-hazards."""

import json
import math

import pytest
from typer.testing import CliRunner

from chemeascode.domains.process.schema import Decomposition
from chemeascode.domains.safety import decomposition as dec
from chemeascode.domains.safety.energetic import oxygen_balance
from chemeascode.domains.safety.reaction_hazards import screen
from chemeascode.interfaces.cli import app
from tests import test_reaction_hazards as plain

# Nitroethane, APTAC (adiabatic, heat-wait-search) in a 100 ml glass cell: decomposition from
# 270 C to a maximum of 388 C, first order, k = 10^13.5 exp(-46.2 kcal/mol / RT) 1/s (phi = 1
# as the authors assume). Wang, Ng and Mannan, Study on the reaction mechanism and kinetics of
# the thermal decomposition of nitroethane, Ind. Eng. Chem. Res. 48 (2009) 8745-8751 (also
# Q. Wang, PhD dissertation, Texas A&M University, 2010, chapter V, eq. 5.7). The paper gives
# the heat of decomposition as cp (T_max - T_onset); cp itself is not given: the 1.8 kJ/(kg K)
# here is a placeholder that cancels from TMRad, since dH_d is cp x 118 K.
ONSET = 270.0 + 273.15
RISE = 388.0 - 270.0
EA = 46.2 * 4.184  # kJ/mol
A = 10**13.5  # 1/s; the first-order rate at zero conversion is the zero-order one
CP = 1.8  # placeholder, cancels
NITROETHANE = {
    "onset": ONSET,
    "dH_d": CP * RISE,
    "Ea": EA,
    "A": A,
    "cp": CP,
    "provenance": "given",
    "source": "Wang, Ng, Mannan, Ind. Eng. Chem. Res. 48 (2009) 8745, APTAC",
}
R = 8.314462618


def _tmr_by_hand(t: float) -> float:
    """Townsend and Tou: R T^2 / (dT_ad k(T) Ea), cp cancelled, in s."""
    k = A * math.exp(-EA * 1000 / (R * t))
    return R * t * t / (RISE * k * EA * 1000)


def test_tmrad_is_townsend_tou():
    d = Decomposition(**NITROETHANE)
    for t in (450.0, 500.0, ONSET):
        assert dec.tmr_ad(d, t) == pytest.approx(_tmr_by_hand(t), rel=1e-12)
    # at the APTAC's onset the TMRad is hours, as an adiabatic calorimeter's onset is
    assert dec.tmr_ad(d, ONSET) / 3600 == pytest.approx(3.67, abs=0.01)


def test_td24_of_published_nitroethane_kinetics():
    result = dec.td24(Decomposition(**NITROETHANE))
    assert not result.missing and not result.refused
    assert result.td24 == pytest.approx(519.28, abs=0.01)  # 246.1 C, 24 K below the onset
    assert _tmr_by_hand(result.td24) == pytest.approx(dec.DAY, rel=1e-6)
    assert result.adiabatic_rise == pytest.approx(RISE)
    assert "zero order" in result.as_dict()["basis"]


def test_a_reference_heat_rate_gives_the_same_td24():
    d = Decomposition(**NITROETHANE)
    t_ref = 500.0
    q = dec.heat_rate(d, t_ref)
    other = Decomposition(Ea=EA, q_ref=q, T_ref=t_ref, cp=CP, provenance="given")
    assert dec.td24(other).td24 == pytest.approx(dec.td24(d).td24, abs=1e-6)
    # a sample diluted to half in the reaction mass releases half the heat: a higher TD24
    half = Decomposition(**{**NITROETHANE, "mass_fraction": 0.5})
    assert dec.td24(half).td24 > dec.td24(d).td24


def test_incomplete_kinetics_are_refused():
    d = Decomposition(onset=ONSET, dH_d=200, Ea=EA, provenance="given")
    result = dec.td24(d)
    assert result.td24 is None
    assert result.missing == ["A with dH_d, or q_ref at T_ref", "cp of the reaction mass"]


def test_a_td24_above_the_onset_is_refused():
    result = dec.td24(Decomposition(**{**NITROETHANE, "onset": 500.0}))
    assert result.td24 is None and "onset" in result.refused


def test_only_zero_order_is_accepted():
    with pytest.raises(ValueError):
        Decomposition(**{**NITROETHANE, "order": "first"})


def _hazard(text: str) -> str:
    return plain.FLOWSHEET.replace(
        '    hazard: {td24: 420, provenance: given, source: "ARC test 12"}\n', text
    )


DECOMPOSITION = (
    "    hazard:\n"
    "      provenance: given\n"
    f"      decomposition: {{onset: {ONSET}, dH_d: {CP * RISE}, Ea: {EA}, A: {A}, cp: {CP},\n"
    "                      provenance: given, source: 'Wang 2009 APTAC'}\n"
)


def test_the_class_follows_from_the_decomposition(tmp_path):
    report = screen(plain._plant(tmp_path, _hazard(DECOMPOSITION)))
    (entry,) = report.entries
    assert entry.td24 == pytest.approx(519.28, abs=0.01)
    # MTT 373 K < MTSR 472.9 K < TD24 519.3 K
    assert entry.criticality == 3
    assert entry.decomposition["td24_K"] == pytest.approx(entry.td24)
    assert set(entry.decomposition["tmrad_h"]) == {"T_p", "MTSR"}
    assert entry.decomposition["tmrad_h"]["MTSR"] == pytest.approx(
        _tmr_by_hand(entry.mtsr) / 3600, rel=1e-9
    )
    (finding,) = report.findings
    assert finding.rule == "cheme.reactor-hazard-class" and "class 3" in finding.message
    data = json.loads(report.to_json())["reactors"][0]
    assert data["decomposition"]["basis"].startswith("calculated from hazard.decomposition")


def test_a_given_td24_takes_precedence_and_a_disagreement_is_reported(tmp_path):
    text = DECOMPOSITION.replace("provenance: given\n", "provenance: given\n      td24: 420\n", 1)
    report = screen(plain._plant(tmp_path, _hazard(text)))
    (entry,) = report.entries
    assert entry.td24 == 420.0 and entry.criticality == 4
    assert entry.decomposition["given_td24_K"] == 420.0
    (warning,) = [f for f in report.findings if f.rule == "cheme.reactor-hazard-decomposition"]
    assert warning.level == "warning" and "differ by 99.3 K" in warning.message


def test_incomplete_decomposition_data_leave_the_class_open(tmp_path):
    text = DECOMPOSITION.replace(f", cp: {CP}", "")
    report = screen(plain._plant(tmp_path, _hazard(text)))
    (entry,) = report.entries
    assert entry.td24 is None and entry.criticality is None
    (missing,) = [f for f in report.findings if f.rule == "cheme.reactor-hazard-missing"]
    assert "hazard.decomposition lacks cp of the reaction mass" in missing.message


def test_oxygen_balance():
    assert oxygen_balance("CH3NO2") == pytest.approx(-39.3, abs=0.05)  # nitromethane
    assert oxygen_balance("C7H5N3O6") == pytest.approx(-74.0, abs=0.05)  # TNT
    assert oxygen_balance("CH3NO2Cl") is None  # not CHNO: refused
    assert oxygen_balance("") is None


NITRO_MATERIALS = plain.MATERIALS.replace(
    "{id: A, name: A, formula: C2H4O, molar_mass: 44.05,",
    "{id: A, name: Nitromethane, formula: CH3NO2, smiles: 'C[N+](=O)[O-]', molar_mass: 61.04,",
)


def test_a_reactor_with_nitromethane_and_no_decomposition_data_gets_a_finding(tmp_path):
    pytest.importorskip("rdkit")
    flowsheet = _hazard("    hazard: {mtt: 400, provenance: given}\n")
    report = screen(plain._plant(tmp_path, flowsheet, NITRO_MATERIALS))
    (entry,) = report.entries
    assert entry.energetic["A"]["groups"] == ["nitro"]
    assert entry.energetic["A"]["oxygen_balance"] == pytest.approx(-39.3, abs=0.05)
    (finding,) = [f for f in report.findings if f.rule == "cheme.reactor-hazard-energetic"]
    assert finding.level == "warning" and finding.file == "process/flowsheet.yaml"
    assert "A carries C-nitro" in finding.message and "no criticality class" in finding.message
    assert "hazard.decomposition" in finding.hint
    # with the kinetics measured, the class is given and the flag is answered
    report = screen(plain._plant(tmp_path / "b", _hazard(DECOMPOSITION), NITRO_MATERIALS))
    assert report.entries[0].criticality == 3
    assert not [f for f in report.findings if f.rule == "cheme.reactor-hazard-energetic"]


def test_nitromethane_outside_a_reactor_and_cyanide_are_flagged(tmp_path):
    pytest.importorskip("rdkit")
    materials = NITRO_MATERIALS.replace(
        "templates:",
        "  - {id: NM, name: Nitromethane, formula: CH3NO2, smiles: '[O-][N+](C)=O'}\n"
        "  - {id: HCN, name: Hydrogen cyanide, formula: CHN, smiles: C#N}\n"
        "  - {id: MeCN, name: Acetonitrile, formula: C2H3N, smiles: CC#N}\n"
        "templates:",
    )
    report = screen(plain._plant(tmp_path, materials=materials))
    rules = {(f.rule, tuple(f.ids)): f for f in report.findings}
    stored = rules[("cheme.reactor-hazard-energetic", ("NM",))]
    assert stored.file == "process/materials.yaml" and stored.level == "info"
    assert stored.line is not None and "thermal stability is not recorded" in stored.message
    toxic = rules[("cheme.reactor-hazard-toxic", ("HCN",))]
    assert "hydrogen cyanide" in toxic.message and "not an energetic hazard" in toxic.message
    assert ("cheme.reactor-hazard-toxic", ("MeCN",)) not in rules  # a nitrile is not cyanide
    data = json.loads(report.to_json())
    assert set(data["energetic"]) == {"A", "NM", "HCN"}
    assert data["energetic"]["HCN"]["toxic"] == ["cyanide"]


def test_the_cli_reports_the_calculated_td24(tmp_path, monkeypatch):
    monkeypatch.chdir(plain._plant(tmp_path, _hazard(DECOMPOSITION)))
    result = CliRunner().invoke(app, ["process", "reactor-hazards"])
    assert result.exit_code == 1  # class 3 is a warning
    assert "decomposition (hazard.decomposition): TD24 519.3 K" in result.output
    assert "class 3" in result.output


@pytest.mark.parametrize(
    "smiles, groups",
    [
        ("CC(C)[N+](=O)[O-]", ["nitro"]),  # 2-nitropropane
        ("OCC(CO)(CO)[N+](=O)[O-]", ["nitro"]),  # tris(hydroxymethyl)nitromethane
        ("C=[N+]([O-])[O-].[Na+]", ["aci-nitro"]),  # sodium methanenitronate
        ("CO[N+](=O)[O-]", ["nitrate-ester"]),
        ("CN(C)N=O", ["nitroso"]),
        ("C[N+]1([O-])CCOCC1", ["n-oxide"]),
        ("[N-]=[N+]=Nc1ccccc1", ["azide"]),
        ("C=[N+]=[N-]", ["diazo"]),
        ("OO", ["peroxide"]),
        ("C#C", ["acetylene"]),
        ("CC#N", []),
        ("Cc1ccccc1", []),
        ("CC(C)=NO", []),  # an oxime is not in the list
    ],
)
def test_energetic_groups(smiles, groups):
    pytest.importorskip("rdkit")
    from chemeascode.domains.safety.energetic import screen_component

    assert screen_component("X", smiles).groups == groups


def test_without_rdkit_the_screen_names_the_extra(tmp_path, monkeypatch):
    from chemeascode.domains.safety import energetic

    def missing(*args, **kwargs):
        raise ImportError("rdkit")

    monkeypatch.setattr(energetic, "screen_component", missing)
    report = screen(plain._plant(tmp_path, materials=NITRO_MATERIALS))
    (finding,) = [f for f in report.findings if f.rule == "cheme.reactor-hazard-energetic"]
    assert finding.level == "info" and "cheme-as-code[chemistry]" in finding.hint
