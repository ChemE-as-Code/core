"""Aqueous acid-base speciation: pH, species fractions, buffer capacity and acid or base demand
from the charge balance with pK data and Davies activity coefficients (a screening method).

The data are package data next to this module, ``acid_base.yml`` (version in ``meta.version``):
the thermodynamic ionization constants at 298.15 K and I = 0 with their standard enthalpy and
heat-capacity change (Goldberg, Kishore and Lennen 2002, and the sources named per system), the
strong (spectator) ions and the reagents a user adds.

The method:

- **Composition.** Reagents in mol per kg of water (molality). A reagent puts its acid-base
  system, if any, into solution in one form and its strong ions beside it (``Tris-HCl``: the
  system ``tris`` as TrisH+, and Cl-); the protons it releases follow from electroneutrality.
- **Constants at T.** ``ln K(T) = ln K(Tr) - dH/R (1/T - 1/Tr) + dCp/R (Tr/T - 1 + ln(T/Tr))``,
  Tr = 298.15 K (constant heat-capacity change), inside ``temperature_range_K`` only.
- **Activities.** Davies: ``log10 gamma_z = -A z^2 (sqrt(I)/(1 + sqrt(I)) - 0.3 I)``; neutral
  species and water have activity coefficient and activity 1. A from CODATA constants, the
  dielectric constant (Malmberg and Maryott 1956) and density (Kell 1975) of water at T. Above
  I = 0.5 mol/kg (the Davies equation's usual limit) the calculation is refused.
- **Charge balance.** ``sum z m = 0`` over the strong ions, H+, OH- and every form of every
  system, solved for log10 a(H+) by bisection (it is strictly increasing in a(H+), so the root
  is unique), with the ionic strength iterated to a fixed point. ``pH = -log10 a(H+)``, the
  activity pH; ``-log10 m(H+)`` is reported beside it.
- **Fractions.** Of form j of a system: ``m_j = m_(j-1) K_j gamma_(j-1) / (a_H gamma_j)``,
  normalised over the forms. The apparent pK' of step j (the pH at which its two forms have
  equal molality) is ``pK_j(T) + log10 gamma_j - log10 gamma_(j-1)``.
- **Buffer capacity.** ``beta = dC_B/dpH``, mol per kg of water per pH unit: a central
  difference of a strong base (Na+) and acid (Cl-), the activity coefficients following the
  ionic strength; beside it Van Slyke's ``ln 10 (m_H + m_OH + sum_s T_s Var_s(z))`` at fixed
  activity coefficients.
- **Demand.** Of a titrant (a reagent of strong ions only, HCl or NaOH by default) to reach a
  target pH, or to convert an acid-base system to one form (salt formation, stoichiometric: the
  protons the system's reagents need to reach that form), with the pH at that end point.

Everything outside the data or the validity range raises :class:`SpeciationError` (a
``ValueError`` with a rule id and a hint). Pure Python, deterministic, no optional dependency.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from functools import cache
from importlib.resources import files
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

#: The data, package data next to this module.
ACID_BASE_FILE = files("chemeascode.domains.chemistry") / "acid_base.yml"
R = 8.314462618  # J/(mol K), CODATA 2018
_LN10 = math.log(10.0)
# CODATA 2018 exact constants for the Debye-Hueckel slope
_E = 1.602176634e-19  # C
_EPS0 = 8.8541878128e-12  # F/m
_KB = 1.380649e-23  # J/K
_NA = 6.02214076e23  # 1/mol


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Step(_Model):
    pK: float
    dH_kJ_per_mol: float
    dCp_J_per_K_mol: float | None = None
    approximate: bool = False


class AcidBaseSystem(_Model):
    id: str
    name: str
    forms: list[str]
    charges: list[int]
    steps: list[Step]
    source: str
    note: str = ""


class Water(_Model):
    id: str
    note: str
    pK: float
    pK_source: str
    dH_kJ_per_mol: float
    dH_source: str
    dCp_J_per_K_mol: float
    dCp_source: str


class Activity(_Model):
    model: Literal["davies"]
    davies_coefficient: float
    max_ionic_strength_mol_per_kg: float
    source: str


class Reagent(_Model):
    id: str
    name: str
    cas: str = ""
    system: str | None = None
    form: str | None = None
    ions: dict[str, int] = Field(default_factory=dict)


class AcidBaseTable(_Model):
    meta: dict[str, Any]
    reference_temperature_K: float
    temperature_range_K: tuple[float, float]
    activity: Activity
    water: Water
    goldberg_2002: str
    systems: list[AcidBaseSystem]
    ions: dict[str, int]
    reagents: list[Reagent]

    def system(self, system_id: str) -> AcidBaseSystem:
        for s in self.systems:
            if s.id == system_id:
                return s
        raise SpeciationError(
            "unknown",
            f"no acid-base system {system_id!r}",
            "the systems are " + ", ".join(s.id for s in self.systems) + " (acid_base.yml)",
        )

    def reagent(self, reagent_id: str) -> Reagent:
        for r in self.reagents:
            if r.id == reagent_id:
                return r
        raise SpeciationError(
            "unknown",
            f"no reagent {reagent_id!r}",
            "the reagents are " + ", ".join(r.id for r in self.reagents) + " (acid_base.yml)",
        )

    def acid_equivalents(self, reagent: Reagent) -> int:
        """Protons a mol of *reagent* releases beyond its form and ions (HCl 1, NaOH -1)."""
        charge = sum(self.ions[i] * n for i, n in reagent.ions.items())
        if reagent.system is not None:
            system = self.system(reagent.system)
            charge += system.charges[system.forms.index(reagent.form or "")]
        return -charge


class SpeciationError(ValueError):
    """A request outside the data or the validity range; ``rule`` and ``hint`` say which."""

    def __init__(self, rule: str, message: str, hint: str) -> None:
        super().__init__(f"{message} -- {hint}")
        self.rule = f"cheme.chemistry-speciation-{rule}"
        self.message = message
        self.hint = hint


class SystemSpeciation(_Model):
    """One acid-base system in the solution."""

    system: str
    total_mol_per_kg: float
    fractions: dict[str, float] = Field(description="Form -> mole fraction of the system")
    molalities: dict[str, float] = Field(description="Form -> mol per kg of water")
    pK: list[float] = Field(description="Thermodynamic pK of each step at T (I = 0)")
    apparent_pK: list[float] = Field(
        description="pH at which the two forms of each step have equal molality, at this I"
    )


class Demand(_Model):
    """The titrant that reaches an end point, with the solution there."""

    titrant: str
    basis: Literal["target-pH", "salt"]
    target: str = Field(description="The target pH, or system:form for a salt")
    amount_mol_per_kg: float = Field(description="Titrant added, mol per kg of water")
    end_point_pH: float
    end_point_ionic_strength_mol_per_kg: float


class Speciation(_Model):
    """The equilibrium state of an aqueous solution, with the data's provenance."""

    temperature_K: float
    composition_mol_per_kg: dict[str, float] = Field(description="Reagent -> mol/kg water")
    pH: float = Field(description="-log10 a(H+), activity basis")
    p_mH: float = Field(description="-log10 m(H+), molality basis")
    pKw: float = Field(description="-log10 Kw at T (I = 0)")
    ionic_strength_mol_per_kg: float
    activity_coefficients: dict[str, float] = Field(description="|charge| -> Davies gamma")
    debye_hueckel_A: float = Field(description="kg^1/2 mol^-1/2, log10 basis")
    strong_ions_mol_per_kg: dict[str, float]
    systems: list[SystemSpeciation]
    buffer_capacity_mol_per_kg_pH: float = Field(
        description="dC_B/dpH of a strong base (Na+) or acid (Cl-), the activities following I"
    )
    buffer_capacity_fixed_gamma_mol_per_kg_pH: float = Field(
        description="Van Slyke's ln10 (m_H + m_OH + sum T Var(z)) at fixed activity coefficients"
    )
    charge_residual_mol_per_kg: float
    demand: Demand | None = None
    data_version: int
    sources: dict[str, str] = Field(description="System or water -> source of its constants")
    assumptions: list[str]
    limitations: list[str]
    notes: list[str] = Field(default_factory=list)


class Fractions(_Model):
    """The forms of one system at a given pH and ionic strength (no charge balance)."""

    system: str
    temperature_K: float
    pH: float
    ionic_strength_mol_per_kg: float
    fractions: dict[str, float]
    pK: list[float]
    apparent_pK: list[float]
    source: str


ASSUMPTIONS = (
    "molality basis (mol per kg of water); the activity of water is 1",
    "Davies activity coefficients for ions, 1 for neutral species (no salting out)",
    "pH is the activity pH, -log10 a(H+), on the single-ion Davies convention: comparable to a "
    "measured pH to within the liquid-junction and convention uncertainty (some 0.02-0.05)",
    "strong ions fully dissociated, no ion pairs or complexes; a closed system (no gas phase, "
    "no solids)",
    "constants carried in temperature with a constant heat-capacity change of ionization",
)
LIMITATIONS = (
    "screening: refused above I = 0.5 mol/kg (Davies); concentrated electrolytes need a "
    "Pitzer system (cheme process electrolyte, electrolytes.yml) or measured data",
    "only the systems and reagents of acid_base.yml; no metal complexation, precipitation or "
    "CO2 / NH3 / HCN exchange with a gas phase",
    "0-50 C only; no pressure dependence",
)


@cache
def acid_base_table() -> AcidBaseTable:
    """The packaged data (validated, cached)."""
    data = yaml.safe_load(ACID_BASE_FILE.read_text(encoding="utf-8"))
    table = AcidBaseTable.model_validate(data)
    for s in table.systems:
        if not (len(s.forms) == len(s.charges) == len(s.steps) + 1):
            raise ValueError(f"acid_base.yml: system {s.id} has inconsistent forms and steps")
        if any(b != a - 1 for a, b in zip(s.charges, s.charges[1:], strict=False)):
            raise ValueError(f"acid_base.yml: system {s.id}: each step must release one proton")
    for r in table.reagents:
        unknown = [i for i in r.ions if i not in table.ions]
        if unknown or (r.system is not None and r.form not in table.system(r.system).forms):
            raise ValueError(f"acid_base.yml: reagent {r.id} names an unknown ion or form")
    return table


def _log10_k(pK: float, dH_kJ: float, dCp: float | None, temperature_K: float, tr: float) -> float:
    ln_k = -pK * _LN10 - dH_kJ * 1000.0 / R * (1.0 / temperature_K - 1.0 / tr)
    if dCp:
        ln_k += dCp / R * (tr / temperature_K - 1.0 + math.log(temperature_K / tr))
    return ln_k / _LN10


def _check_temperature(table: AcidBaseTable, temperature_K: float) -> None:
    lo, hi = table.temperature_range_K
    if not lo <= temperature_K <= hi:
        raise SpeciationError(
            "range",
            f"{temperature_K:.6g} K is outside {lo:g}-{hi:g} K",
            "the pK data are claimed from 0 to 50 C only (acid_base.yml); give measured "
            "constants at this temperature",
        )


def debye_hueckel_A(temperature_K: float) -> float:
    """The Debye-Hueckel slope A (log10 basis, kg^1/2 mol^-1/2) of water at *temperature_K*:
    CODATA constants, Malmberg and Maryott's (1956) dielectric constant, Kell's (1975)
    density at 0.1 MPa."""
    t = temperature_K - 273.15
    eps = 87.740 - 0.40008 * t + 9.398e-4 * t**2 - 1.410e-6 * t**3
    rho = (
        999.83952
        + 16.945176 * t
        - 7.9870401e-3 * t**2
        - 46.170461e-6 * t**3
        + 105.56302e-9 * t**4
        - 280.54253e-12 * t**5
    ) / (1.0 + 16.879850e-3 * t)  # kg/m3
    bjerrum = _E**2 / (4.0 * math.pi * _EPS0 * eps * _KB * temperature_K)
    return bjerrum / 2.0 * math.sqrt(8.0 * math.pi * bjerrum * _NA * rho) / _LN10


def _log_gamma(table: AcidBaseTable, a: float, ionic: float) -> dict[int, float]:
    """log10 gamma per |charge| 0..3 (Davies)."""
    root = math.sqrt(max(ionic, 0.0))
    shape = root / (1.0 + root) - table.activity.davies_coefficient * ionic
    return {z: -a * z * z * shape for z in range(4)}


def _check_ionic(table: AcidBaseTable, ionic: float) -> None:
    limit = table.activity.max_ionic_strength_mol_per_kg
    if ionic > limit:
        raise SpeciationError(
            "ionic-strength",
            f"ionic strength {ionic:.4g} mol/kg is above {limit:g} mol/kg",
            "the Davies equation is a screening estimate up to 0.5 mol/kg; use a qualified "
            "Pitzer system (cheme process electrolyte) or measured activity data",
        )


def _forms_log(
    system: AcidBaseSystem, log_k: list[float], log_a_h: float, log_g: Mapping[int, float]
) -> list[float]:
    """log10 of the relative molality of each form."""
    out = [-log_g[abs(system.charges[0])]]
    activity = 0.0
    for j, lk in enumerate(log_k, start=1):
        activity += lk - log_a_h
        out.append(activity - log_g[abs(system.charges[j])])
    return out


def _normalise(logs: list[float]) -> list[float]:
    top = max(logs)
    weights = [10.0 ** (v - top) for v in logs]
    total = sum(weights)
    return [w / total for w in weights]


class _Solution:
    """Strong ions and system totals at one temperature; solves the charge balance."""

    def __init__(self, table: AcidBaseTable, temperature_K: float) -> None:
        self.table = table
        self.temperature_K = temperature_K
        tr = table.reference_temperature_K
        w = table.water
        self.log_kw = _log10_k(w.pK, w.dH_kJ_per_mol, w.dCp_J_per_K_mol, temperature_K, tr)
        self.log_k = {
            s.id: [
                _log10_k(p.pK, p.dH_kJ_per_mol, p.dCp_J_per_K_mol, temperature_K, tr)
                for p in s.steps
            ]
            for s in table.systems
        }
        self.a = debye_hueckel_A(temperature_K)

    def state(
        self, ions: Mapping[str, float], totals: Mapping[str, float]
    ) -> tuple[float, float, dict[int, float]]:
        """(log10 a_H, I, log10 gamma by |z|) at equilibrium."""
        table = self.table
        strong = sum(table.ions[i] * m for i, m in ions.items())
        ionic = 0.5 * sum(table.ions[i] ** 2 * m for i, m in ions.items())
        _check_ionic(table, ionic)  # the strong ions alone are already too many
        for _ in range(200):
            log_g = _log_gamma(table, self.a, ionic)
            log_a_h = self._root(strong, totals, log_g)
            new = self._ionic(ions, totals, log_a_h, log_g)
            if abs(new - ionic) <= 1e-13 + 1e-11 * new:
                ionic = new
                break
            ionic = new if new <= 1.0 else 0.5 * (ionic + new)
        else:  # pragma: no cover - the fixed point is a contraction for I <= 0.5
            raise SpeciationError("convergence", "the ionic strength did not converge", "report")
        log_g = _log_gamma(table, self.a, ionic)
        log_a_h = self._root(strong, totals, log_g)
        _check_ionic(table, ionic)
        return log_a_h, ionic, log_g

    def _molalities(self, totals, log_a_h, log_g):
        m_h = 10.0 ** (log_a_h - log_g[1])
        m_oh = 10.0 ** (self.log_kw - log_a_h - log_g[1])
        forms = {}
        for sid, total in totals.items():
            system = self.table.system(sid)
            fr = _normalise(_forms_log(system, self.log_k[sid], log_a_h, log_g))
            forms[sid] = [f * total for f in fr]
        return m_h, m_oh, forms

    def residual(self, strong, totals, log_a_h, log_g) -> float:
        m_h, m_oh, forms = self._molalities(totals, log_a_h, log_g)
        charge = strong + m_h - m_oh
        for sid, ms in forms.items():
            charge += sum(z * m for z, m in zip(self.table.system(sid).charges, ms, strict=True))
        return charge

    def _root(self, strong, totals, log_g) -> float:
        lo, hi = -16.0, 2.0
        if (
            self.residual(strong, totals, lo, log_g) > 0
            or self.residual(strong, totals, hi, log_g) < 0
        ):
            raise SpeciationError(
                "range",
                "no pH between -2 and 16 balances the charges",
                "the composition is far outside the screening range",
            )
        for _ in range(200):
            mid = 0.5 * (lo + hi)
            if self.residual(strong, totals, mid, log_g) > 0:
                hi = mid
            else:
                lo = mid
            if hi - lo < 1e-14:
                break
        return 0.5 * (lo + hi)

    def _ionic(self, ions, totals, log_a_h, log_g) -> float:
        m_h, m_oh, forms = self._molalities(totals, log_a_h, log_g)
        ionic = 0.5 * (m_h + m_oh)
        ionic += 0.5 * sum(self.table.ions[i] ** 2 * m for i, m in ions.items())
        for sid, ms in forms.items():
            charges = self.table.system(sid).charges
            ionic += 0.5 * sum(z * z * m for z, m in zip(charges, ms, strict=True))
        return ionic


def _resolve(table: AcidBaseTable, composition: Mapping[str, float]):
    """(strong ions, system totals) of a reagent composition."""
    ions: dict[str, float] = {}
    totals: dict[str, float] = {}
    for rid, m in composition.items():
        reagent = table.reagent(rid)
        if not (isinstance(m, int | float) and math.isfinite(m) and m >= 0):
            raise SpeciationError(
                "composition",
                f"molality of {rid} {m!r} is not a non-negative number",
                "give mol per kg of water",
            )
        for ion, n in reagent.ions.items():
            ions[ion] = ions.get(ion, 0.0) + n * m
        if reagent.system is not None:
            totals[reagent.system] = totals.get(reagent.system, 0.0) + m
    return ions, totals


def _apparent(system: AcidBaseSystem, log_k: list[float], log_g: Mapping[int, float]):
    return [
        -lk + log_g[abs(system.charges[j])] - log_g[abs(system.charges[j - 1])]
        for j, lk in enumerate(log_k, start=1)
    ]


def _solve(table, solution, composition):
    ions, totals = _resolve(table, composition)
    log_a_h, ionic, log_g = solution.state(ions, totals)
    return ions, totals, log_a_h, ionic, log_g


def _titrant(table: AcidBaseTable, titrant: str | None, sign: int) -> tuple[Reagent, int]:
    reagent = table.reagent(titrant or ("HCl" if sign > 0 else "NaOH"))
    if reagent.system is not None:
        raise SpeciationError(
            "titrant",
            f"titrant {reagent.id} is not a strong acid or base",
            "titrate with a reagent of strong ions only (HCl, HNO3, NaOH, KOH)",
        )
    eq = table.acid_equivalents(reagent)
    if eq == 0 or (eq > 0) != (sign > 0):
        need = "an acid" if sign > 0 else "a base"
        raise SpeciationError(
            "titrant",
            f"the end point needs {need}; {reagent.id} is not one",
            f"give {need} as titrant (HCl or NaOH)",
        )
    return reagent, eq


def speciate(
    composition: Mapping[str, float],
    temperature_K: float = 298.15,
    *,
    target_ph: float | None = None,
    salt: tuple[str, str] | None = None,
    titrant: str | None = None,
) -> Speciation:
    """The equilibrium speciation of *composition* (reagent id -> mol per kg of water) at
    *temperature_K*; with *target_ph* or *salt* (system id, form), also the demand of
    *titrant* (default HCl or NaOH, as the end point needs) and the solution at that end point.

    Raises :class:`SpeciationError` (``rule`` ``cheme.chemistry-speciation-unknown``,
    ``-composition``, ``-range``, ``-ionic-strength``, ``-titrant``, ``-end-point``)."""
    table = acid_base_table()
    if target_ph is not None and salt is not None:
        raise SpeciationError(
            "end-point", "give a target pH or a salt, not both", "one end point per call"
        )
    if not composition:
        raise SpeciationError("composition", "no reagent given", "e.g. Tris=0.1 (mol per kg water)")
    _check_temperature(table, temperature_K)
    solution = _Solution(table, temperature_K)
    ions, totals, log_a_h, ionic, log_g = _solve(table, solution, composition)
    notes: list[str] = []
    demand = None
    if salt is not None:
        demand = _salt_demand(table, solution, composition, salt, titrant)
    elif target_ph is not None:
        demand = _ph_demand(table, solution, composition, -log_a_h, target_ph, titrant)
    m_h, m_oh, forms = solution._molalities(totals, log_a_h, log_g)
    systems = []
    variance = 0.0
    for sid, ms in forms.items():
        system = table.system(sid)
        total = totals[sid]
        fr = [m / total if total else 0.0 for m in ms]
        if total == 0:
            fr = _normalise(_forms_log(system, solution.log_k[sid], log_a_h, log_g))
        mean = sum(z * f for z, f in zip(system.charges, fr, strict=True))
        variance += total * sum(
            f * (z - mean) ** 2 for z, f in zip(system.charges, fr, strict=True)
        )
        systems.append(
            SystemSpeciation(
                system=sid,
                total_mol_per_kg=total,
                fractions=dict(zip(system.forms, fr, strict=True)),
                molalities=dict(zip(system.forms, ms, strict=True)),
                pK=[-lk for lk in solution.log_k[sid]],
                apparent_pK=_apparent(system, solution.log_k[sid], log_g),
            )
        )
        if any(p.approximate for p in system.steps):
            notes.append(f"{sid}: a heat-capacity change is approximate in the source")
        if system.note:
            notes.append(f"{sid}: {system.note}")
    strong = sum(table.ions[i] * m for i, m in ions.items())
    residual = solution.residual(strong, totals, log_a_h, log_g)
    # dC_B/dpH: a central difference of Na+ (strong base) and Cl- (strong acid), the activity
    # coefficients following the ionic strength; the step moves the pH by about 0.001
    fixed = _LN10 * (m_h + m_oh + variance)
    step = 1e-3 * fixed
    up, _, _ = solution.state({**ions, "Na+": ions.get("Na+", 0.0) + step}, totals)
    down, _, _ = solution.state({**ions, "Cl-": ions.get("Cl-", 0.0) + step}, totals)
    buffer_capacity = 2.0 * step / (down - up)
    sources = {"water": f"{table.water.pK_source}; {table.water.dH_source}"}
    sources.update({sid: table.system(sid).source for sid in totals})
    return Speciation(
        temperature_K=temperature_K,
        composition_mol_per_kg=dict(composition),
        pH=-log_a_h,
        p_mH=-math.log10(m_h),
        pKw=-solution.log_kw,
        ionic_strength_mol_per_kg=ionic,
        activity_coefficients={str(z): 10.0**g for z, g in log_g.items() if z},
        debye_hueckel_A=solution.a,
        strong_ions_mol_per_kg=ions,
        systems=systems,
        buffer_capacity_mol_per_kg_pH=buffer_capacity,
        buffer_capacity_fixed_gamma_mol_per_kg_pH=fixed,
        charge_residual_mol_per_kg=residual,
        demand=demand,
        data_version=int(table.meta["version"]),
        sources=sources,
        assumptions=list(ASSUMPTIONS),
        limitations=list(LIMITATIONS),
        notes=notes,
    )


def _salt_demand(table, solution, composition, salt, titrant) -> Demand:
    sid, form = salt
    system = table.system(sid)
    if form not in system.forms:
        raise SpeciationError(
            "end-point",
            f"system {sid} has no form {form!r}",
            "its forms are " + ", ".join(system.forms),
        )
    target_charge = system.charges[system.forms.index(form)]
    protons = 0.0
    for rid, m in composition.items():
        reagent = table.reagent(rid)
        if reagent.system == sid:
            protons += m * (target_charge - system.charges[system.forms.index(reagent.form)])
    if not any(table.reagent(r).system == sid and m > 0 for r, m in composition.items()):
        raise SpeciationError(
            "end-point",
            f"no reagent of system {sid} in the composition",
            "add the base or acid whose salt is formed, e.g. Tris=0.1",
        )
    if abs(protons) < 1e-15:
        raise SpeciationError(
            "end-point",
            f"system {sid} is already added as {form}",
            "nothing to titrate: the composition is the salt",
        )
    reagent, eq = _titrant(table, titrant, 1 if protons > 0 else -1)
    amount = protons / eq
    end = dict(composition)
    end[reagent.id] = end.get(reagent.id, 0.0) + amount
    _, _, log_a_h, ionic, _ = _solve(table, solution, end)
    return Demand(
        titrant=reagent.id,
        basis="salt",
        target=f"{sid}:{form}",
        amount_mol_per_kg=amount,
        end_point_pH=-log_a_h,
        end_point_ionic_strength_mol_per_kg=ionic,
    )


def _ph_demand(table, solution, composition, ph_now, target, titrant) -> Demand:
    if not 0.0 < target < 14.0:
        raise SpeciationError("end-point", f"target pH {target:g} is outside 0-14", "give a pH")
    reagent, eq = _titrant(table, titrant, 1 if target < ph_now else -1)

    def ph_with(amount: float) -> tuple[float, float]:
        mix = dict(composition)
        mix[reagent.id] = mix.get(reagent.id, 0.0) + amount
        _, _, log_a_h, ionic, _ = _solve(table, solution, mix)
        return -log_a_h, ionic

    if abs(ph_now - target) < 1e-12:
        amount, (ph, ionic) = 0.0, ph_with(0.0)
    else:
        sign = 1.0 if eq > 0 else -1.0  # the pH falls with an acid, rises with a base
        lo, hi = 0.0, 1e-6
        while True:
            try:
                ph, _ = ph_with(hi)
            except SpeciationError as refused:
                raise SpeciationError(
                    "end-point",
                    f"pH {target:g} is not reached with {reagent.id} inside the validity range "
                    f"({refused.message})",
                    refused.hint,
                ) from refused
            if sign * (ph - target) <= 0:
                break
            lo, hi = hi, hi * 2.0
        for _ in range(200):
            mid = 0.5 * (lo + hi)
            ph, _ = ph_with(mid)
            if sign * (ph - target) > 0:
                lo = mid
            else:
                hi = mid
            if hi - lo <= 1e-14 + 1e-12 * hi:
                break
        amount = 0.5 * (lo + hi)
        ph, ionic = ph_with(amount)
    return Demand(
        titrant=reagent.id,
        basis="target-pH",
        target=f"{target:g}",
        amount_mol_per_kg=amount,
        end_point_pH=ph,
        end_point_ionic_strength_mol_per_kg=ionic,
    )


def species_fractions(
    system: str, ph: float, temperature_K: float = 298.15, ionic_strength: float = 0.0
) -> Fractions:
    """The fractions of the forms of *system* at a given activity *ph* and *ionic_strength*
    (mol/kg; the activity coefficients follow from it), without a charge balance."""
    table = acid_base_table()
    sys_ = table.system(system)
    _check_temperature(table, temperature_K)
    if ionic_strength < 0:
        raise SpeciationError("composition", "negative ionic strength", "give I >= 0 mol/kg")
    _check_ionic(table, ionic_strength)
    tr = table.reference_temperature_K
    log_k = [
        _log10_k(p.pK, p.dH_kJ_per_mol, p.dCp_J_per_K_mol, temperature_K, tr) for p in sys_.steps
    ]
    log_g = _log_gamma(table, debye_hueckel_A(temperature_K), ionic_strength)
    fr = _normalise(_forms_log(sys_, log_k, -ph, log_g))
    return Fractions(
        system=system,
        temperature_K=temperature_K,
        pH=ph,
        ionic_strength_mol_per_kg=ionic_strength,
        fractions=dict(zip(sys_.forms, fr, strict=True)),
        pK=[-lk for lk in log_k],
        apparent_pK=_apparent(sys_, log_k, log_g),
        source=sys_.source,
    )
