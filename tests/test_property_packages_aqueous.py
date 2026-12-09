"""The benchmark of package ``dilute-aqueous-iapws-liquid`` (IAPWS-95 water plus a generic solute,
ADR 0092), and its routing through ``cheme process props``.

The package as ``cheme process props`` runs it (``props_aqueous.AqueousAdapter``) against:

- pure water: CoolProp 8.0.0's IAPWS-95 (HEOS, Wagner-JPCRD-2002) density and heat capacity on a
  grid over the claim, and the ideal-gas offset at 298.15 K against the CODATA key values (Cox,
  Wagman, Medvedev 1989): dfH(H2O, g) - dfH(H2O, l) = -241.826 - (-285.830) = 44.004 kJ/mol;
- solutions: CoolProp 8.0.0's mass-based incompressible fits of Melinder's tables (A. Melinder,
  Properties of Secondary Working Fluids for Indirect Systems, IIF-IIR 2010) for 13 solutes,
  salts to alcohols, up to the claimed solute mass fraction, at 275.15 K to each fit's upper
  temperature (313.15 K; the glycols 373.15 K, ammonia 303.15 K). The heat capacity compared is
  the one the written enthalpies imply (a centred difference of the adapter's enthalpy).

A point inside the claim that misses its tolerance narrows the claim, never the tolerance.
"""

from pathlib import Path

import pytest

pytest.importorskip("chemicals")
CP = pytest.importorskip("CoolProp.CoolProp")

from chemeascode.domains.process import property_packages as packages  # noqa: E402
from chemeascode.domains.process.fill import coverage, run  # noqa: E402
from chemeascode.domains.process.model import load  # noqa: E402
from chemeascode.domains.process.property_packages import (  # noqa: E402
    DILUTE_AQUEOUS,
    DILUTE_MAX_SOLUTE,
    WATER,
)
from chemeascode.domains.process.props import (  # noqa: E402
    Inputs,
    Unsupported,
    adapter_for,
    choose_package,
    method_fingerprint,
    range_problems,
)
from chemeascode.domains.process.props_aqueous import AqueousAdapter  # noqa: E402
from chemeascode.domains.process.schema import ApplicationRange, PropertyMethod  # noqa: E402
from chemeascode.foundation.workspace import Workspace  # noqa: E402

TOL = DILUTE_AQUEOUS.benchmark.tolerances
M_W = packages.WATER_MOLAR_MASS
#: The benchmark solute's molar mass: any value, the package works by mass fraction.
M_S = 100.0
#: Melinder fit -> its upper temperature, K (CoolProp's Tmax; ammonia's fit stops at 303.15 K).
SOLUTIONS = {
    "MNA": 313.15,  # sodium chloride
    "MCA": 313.15,  # calcium chloride
    "MMG": 313.15,  # magnesium chloride
    "MLI": 313.15,  # lithium chloride
    "MKA": 313.15,  # potassium acetate
    "MKC": 313.15,  # potassium carbonate
    "MKF": 313.15,  # potassium formate
    "MAM": 303.15,  # ammonia
    "MGL": 313.15,  # glycerol
    "MEG": 373.15,  # ethylene glycol
    "MPG": 373.15,  # propylene glycol
    "MEA": 313.15,  # ethanol
    "MMA": 313.15,  # methanol
}
#: Above water's saturation pressure times the margin at every benchmark temperature.
P_BENCH = 300.0

MATERIALS = """\
schema: cheme/process/v1
kind: materials
components:
  - {{id: H2O, name: water, cas: 7732-18-5, molar_mass: 18.015}}
  - {{id: S, name: solute, cas: 50-99-7, molar_mass: {m_s}}}
  - {{id: X, name: protein, molar_mass: 60000}}
  - {{id: NOMW, name: unknown solute}}
property_method:
  adapter: iapws
  status: placeholder
{package}"""

FLOWSHEET = """\
schema: cheme/process/v1
kind: flowsheet
units: {{pressure: kPa(a), temperature: K, flow: kg/h, duty: kW, enthalpy: kJ/kmol,
  enthalpy_reference: {{state: ideal_gas, temperature: 298.15, pressure: 101.325}}}}
feeds:
  - {{id: IN, ports: [{ports_out}]}}
products:
  - {{id: OUT, ports: [{ports_in}]}}
streams:
{streams}"""


def _plant(root: Path, streams: dict, package: str | None = DILUTE_AQUEOUS.id) -> Workspace:
    """A plant with *streams* {id: (T K, P kPa(a), {component: mass fraction}, phase)}."""
    (root / "process").mkdir(parents=True)
    (root / "plant.yaml").write_text("name: aqueous-test\nstage: concept\n")
    (root / "process/materials.yaml").write_text(
        MATERIALS.format(m_s=M_S, package=f"  package: {package}\n" if package else "")
    )
    ports = [f"p{i}" for i in range(len(streams))]
    text = ""
    for (sid, (t, p, w, phase)), port in zip(streams.items(), ports, strict=True):
        values = ", ".join(f"{k}: {v:.8g}" for k, v in w.items())
        text += (
            f"  - id: {sid}\n    from: IN.{port}\n    to: OUT.{port}\n    state:\n      design:\n"
            f"        temperature: {{value: {t}, provenance: given}}\n"
            f"        pressure: {{value: {p}, provenance: given}}\n"
            f"        flow: {{value: 1000, provenance: given}}\n"
            f"        composition: {{basis: mass_fraction, values: {{{values}}}, "
            "provenance: given}\n"
        )
        if phase:
            text += f"        phase: {{value: {phase}, provenance: assumed}}\n"
    (root / "process/flowsheet.yaml").write_text(
        FLOWSHEET.format(
            ports_out=", ".join(f"{{id: {p}, direction: out}}" for p in ports),
            ports_in=", ".join(f"{{id: {p}, direction: in}}" for p in ports),
            streams=text,
        )
    )
    return Workspace(root)


def _process(ws):
    process, found = load(ws.root)
    assert process is not None, [f.format() for f in found]
    return process


@pytest.fixture(scope="module")
def adapter(tmp_path_factory) -> AqueousAdapter:
    ws = _plant(tmp_path_factory.mktemp("aq") / "plant", {"S1": (300.0, 200.0, {"H2O": 1}, None)})
    found = adapter_for(_process(ws))
    assert isinstance(found, AqueousAdapter)
    return found


def _x(w: float) -> dict[str, float]:
    """Mole fractions of water and the benchmark solute at solute mass fraction *w*."""
    n_w, n_s = (1 - w) / M_W, w / M_S
    return {k: v / (n_w + n_s) for k, v in (("H2O", n_w), ("S", n_s)) if v > 0}


def _mass_cp(adapter: AqueousAdapter, t: float, p: float, w: float, dt: float = 0.05) -> float:
    """kJ/(kg K) from the enthalpies the package writes (centred difference)."""
    up = adapter.flash(Inputs(t + dt, p, _x(w)))
    down = adapter.flash(Inputs(t - dt, p, _x(w)))
    return (up.enthalpy - down.enthalpy) / (2 * dt) / up.molar_mass


# -- the registry -------------------------------------------------------------------------------


def test_the_package_is_registered_and_only_chosen_when_recorded(tmp_path):
    assert packages.get(DILUTE_AQUEOUS.id) is DILUTE_AQUEOUS
    assert DILUTE_AQUEOUS.liquid_only and DILUTE_AQUEOUS.enthalpy
    assert DILUTE_AQUEOUS.solvent == WATER and not DILUTE_AQUEOUS.auto
    assert DILUTE_AQUEOUS.validated.max_solute_mass_fraction == DILUTE_MAX_SOLUTE
    assert DILUTE_AQUEOUS.benchmark.test == "tests/test_property_packages_aqueous.py"
    # a water stream with a solute: never chosen without being recorded
    ws = _plant(tmp_path / "plant", {"S1": (300.0, 200.0, {"H2O": 0.98, "S": 0.02}, None)}, None)
    assert choose_package(_process(ws)).package is not DILUTE_AQUEOUS
    assert packages.choose(None, False, [{WATER, "50-99-7"}]).package is not DILUTE_AQUEOUS
    assert packages.component_gaps(DILUTE_AQUEOUS, {WATER, "50-99-7", ""}) == []
    assert packages.component_gaps(DILUTE_AQUEOUS, {"67-56-1"})


def test_a_method_recorded_before_the_field_keeps_its_fingerprint():
    claim = ApplicationRange(temperature=(77.0, 315.0), components=["7727-37-9"])
    before = PropertyMethod(status="configured", application_range=claim)
    with_field = before.model_copy(
        update={"application_range": claim.model_copy(update={"max_solute_mass_fraction": None})}
    )
    assert method_fingerprint(before) == method_fingerprint(with_field)
    assert (
        "max_solute_mass_fraction"
        not in before.model_dump(mode="json", exclude_none=True)["application_range"]
    )


# -- pure water against IAPWS-95 (CoolProp) -----------------------------------------------------


@pytest.mark.parametrize("t", [273.16, 280.0, 298.15, 320.0, 350.0, 373.15])
@pytest.mark.parametrize("p", [200.0, 1000.0])
def test_pure_water_against_iapws95(adapter, t, p):
    result = adapter.flash(Inputs(t, p, {"H2O": 1.0}))
    reference = CP.PropsSI("D", "T", t, "P", p * 1e3, "Water")
    assert result.density == pytest.approx(reference, rel=TOL["water_density_rel"])
    cp = CP.PropsSI("C", "T", t, "P", p * 1e3, "Water") / 1000.0
    inside = min(max(t, 273.22), 373.09)  # the difference's two points inside the claim
    cp = CP.PropsSI("C", "T", inside, "P", p * 1e3, "Water") / 1000.0
    assert _mass_cp(adapter, inside, p, 0.0) == pytest.approx(
        cp, rel=TOL["water_heat_capacity_rel"]
    )
    assert result.molar_mass == pytest.approx(M_W)


def test_the_ideal_gas_offset_matches_codata(adapter):
    """Liquid water at 298.15 K and 1 bar lies 44.004 kJ/mol below the ideal gas (CODATA)."""
    liquid = adapter.flash(Inputs(298.15, 100.0, {"H2O": 1.0})).enthalpy
    assert liquid == pytest.approx(-44004.0, abs=15.0)


# -- solutions against Melinder (CoolProp incompressible fits) ---------------------------------


def _grid(top: float):
    t = 275.15
    while t <= top + 1e-9:
        yield t
        t += 5.0


@pytest.mark.parametrize("fluid", sorted(SOLUTIONS))
def test_solutions_hold_the_tolerances_up_to_the_claimed_mass_fraction(adapter, fluid):
    worst_rho = worst_cp = 0.0
    for t in _grid(SOLUTIONS[fluid]):
        for w in (0.01, 0.02, 0.03, 0.04, DILUTE_MAX_SOLUTE):
            name = f"INCOMP::{fluid}[{w}]"
            rho = CP.PropsSI("D", "T", t, "P", P_BENCH * 1e3, name)
            cp = CP.PropsSI("C", "T", t, "P", P_BENCH * 1e3, name) / 1000.0
            ours = adapter.flash(Inputs(t, P_BENCH, _x(w)))
            worst_rho = max(worst_rho, abs(ours.density / rho - 1))
            worst_cp = max(worst_cp, abs(_mass_cp(adapter, t, P_BENCH, w) / cp - 1))
            assert adapter.heat_capacity(Inputs(t, P_BENCH, _x(w))) == pytest.approx(
                _mass_cp(adapter, t, P_BENCH, w), rel=1e-4
            )
    assert worst_rho <= TOL["density_rel"], (fluid, worst_rho)
    assert worst_cp <= TOL["heat_capacity_rel"], (fluid, worst_cp)


def test_the_tolerances_are_not_loose():
    """At least one solute uses most of each tolerance: the claim says what the data show."""
    rho_worst = cp_worst = 0.0
    for fluid, top in SOLUTIONS.items():
        for t in (275.15, top):
            w = DILUTE_MAX_SOLUTE
            rho = CP.PropsSI("D", "T", t, "P", P_BENCH * 1e3, f"INCOMP::{fluid}[{w}]")
            rho_w = CP.PropsSI("D", "T", t, "P", P_BENCH * 1e3, "Water")
            ours = 1 / ((1 - w) / rho_w + w * packages.SOLUTE_SPECIFIC_VOLUME)
            rho_worst = max(rho_worst, abs(ours / rho - 1))
            cp = CP.PropsSI("C", "T", t, "P", P_BENCH * 1e3, f"INCOMP::{fluid}[{w}]") / 1000
            cp_w = CP.PropsSI("C", "T", t, "P", P_BENCH * 1e3, "Water") / 1000
            ours_cp = (1 - w) * cp_w + w * packages.SOLUTE_HEAT_CAPACITY
            cp_worst = max(cp_worst, abs(ours_cp / cp - 1))
    assert rho_worst > 0.75 * TOL["density_rel"]
    assert cp_worst > 0.75 * TOL["heat_capacity_rel"]


# -- refusals -----------------------------------------------------------------------------------


def test_refuses_outside_the_claim(adapter):
    process = adapter.process
    over = DILUTE_MAX_SOLUTE + 0.01
    (rule, message), *_ = range_problems(process, Inputs(300.0, 200.0, _x(over)))
    assert rule == "property-out-of-range" and "dilute solutions up to 0.05" in message
    assert not range_problems(process, Inputs(300.0, 200.0, _x(DILUTE_MAX_SOLUTE)))
    (rule, _), *_ = range_problems(process, Inputs(380.0, 2000.0, {"H2O": 1.0}))
    assert rule == "property-out-of-range"
    (rule, message), *_ = range_problems(process, Inputs(300.0, 200.0, {"S": 1.0}))
    assert rule == "property-unsupported" and "the solvent" in message
    (rule, message), *_ = range_problems(process, Inputs(300.0, 200.0, {"H2O": 0.99, "NOMW": 0.01}))
    assert rule == "property-unsupported" and "molar_mass of NOMW" in message
    # a large solute by mass, few moles: limited by mass fraction, not mole fraction
    x_protein = 0.02 / 60000 / (0.98 / M_W + 0.02 / 60000)
    assert not range_problems(process, Inputs(300.0, 200.0, {"H2O": 1 - x_protein, "X": x_protein}))
    with pytest.raises(Unsupported, match="1.5 times it"):  # 1.2 x Psat at 350 K
        adapter.flash(Inputs(350.0, 1.2 * 41.68, {"H2O": 1.0}))
    assert adapter.flash(Inputs(350.0, 1.2 * 41.68, {"H2O": 1.0}), "liquid").phase == "liquid"
    with pytest.raises(Unsupported) as below:
        adapter.flash(Inputs(350.0, 30.0, {"H2O": 1.0}), "liquid")
    assert below.value.rule == "property-phase"
    with pytest.raises(Unsupported, match="liquid only"):
        adapter.flash(Inputs(300.0, 200.0, {"H2O": 1.0}), "vapor")
    for call in (
        lambda: adapter.entropy(Inputs(300.0, 200.0, {"H2O": 1.0})),
        lambda: adapter.bubble_pressure(300.0, {"H2O": 1.0}),
        lambda: adapter.k_values(200.0, {"H2O": 1.0}),
        lambda: adapter.liquid_viscosity(300.0, {"H2O": 1.0}),
    ):
        with pytest.raises(Unsupported, match="claims liquid density and enthalpy only"):
            call()


# -- cheme process props ------------------------------------------------------------------------


def test_fill_writes_density_and_enthalpy_of_a_broth(tmp_path):
    streams = {
        "BROTH": (310.15, 200.0, {"H2O": 0.96, "S": 0.03, "X": 0.01}, None),
        "HOT": (360.15, 200.0, {"H2O": 0.96, "S": 0.03, "X": 0.01}, None),
        "THICK": (310.15, 200.0, {"H2O": 0.90, "S": 0.10}, None),
    }
    ws = _plant(tmp_path / "plant", streams)
    result = run(ws, _process(ws), "design", write=True)
    assert set(result.refused) == {"THICK"}
    process = _process(ws)
    by_id = {s.id: s.state["design"] for s in process.flowsheet.streams}
    broth, hot = by_id["BROTH"], by_id["HOT"]
    assert broth.phase.value == "liquid"
    for name in ("molar_mass", "density", "enthalpy"):
        q = broth.calculated[name]
        assert q.provenance == "calculated" and "IAPWS-95" in q.source
        assert "ASSUMED" in q.source and DILUTE_AQUEOUS.id in q.source
    assert "exergy" not in broth.calculated
    assert not by_id["THICK"].calculated
    # the duty of heating 1000 kg/h of broth from 37 to 87 degC, from the written enthalpies
    kmol_h = 1000.0 / broth.calculated["molar_mass"].value
    duty = kmol_h * (hot.calculated["enthalpy"].value - broth.calculated["enthalpy"].value) / 3600
    cp = 0.96 * 4.18 + 0.04 * packages.SOLUTE_HEAT_CAPACITY  # kJ/(kg K), rough
    assert duty == pytest.approx(1000.0 / 3600 * cp * 50.0, rel=0.01)
    method = process.materials.property_method
    assert method.package == DILUTE_AQUEOUS.id and method.adapter == "iapws"
    assert method.application_range.max_solute_mass_fraction == DILUTE_MAX_SOLUTE
    assert set(method.versions) == {"chemicals"}
    listed = coverage(process, "design")
    assert listed.coverage["package"] == DILUTE_AQUEOUS.id
    rows = {r["id"]: r for r in listed.coverage["streams"]}
    assert rows["BROTH"]["status"] == "covered" and rows["THICK"]["status"] == "not-covered"
