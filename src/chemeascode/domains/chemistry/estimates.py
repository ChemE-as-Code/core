"""Estimated pure-component properties for molecules no database holds: named, range-limited
methods, every value labelled ``estimated`` and ASSUMED (ADR 0092).

An estimate is a last resort, never evidence of the kind a measured or database value is. Each
method states the molecules it is claimed for; a molecule outside that range is refused with the
reason, not estimated with a warning:

- **Joback and Reid** (Chem. Eng. Commun. 57, 233, 1987), group contribution, through thermo
  (:mod:`chemeascode.integrations.group_contribution`): normal boiling point, critical
  temperature, pressure and volume, ideal-gas enthalpy of formation at 298.15 K and ideal-gas
  heat capacity. Claimed for a neutral, single organic molecule of the elements of its 41 groups
  whose every heavy atom is in exactly one group (thermo's fragmentation status ``OK``: no atom
  unassigned or matched twice), with at most :data:`JOBACK_MAX_HEAVY_ATOMS` heavy atoms and
  :data:`JOBACK_MAX_FUNCTIONAL_GROUPS` oxygen, nitrogen or sulfur groups. Both limits are
  ASSUMED: the method has no interaction terms and was regressed mostly on small,
  monofunctional compounds, so its errors grow with size and with neighbouring functional groups
  (Stein and Brown, J. Chem. Inf. Comput. Sci. 34, 581, 1994, corrected its boiling points for
  large molecules for that reason). The ideal-gas heat capacity only from 298.15 to 1000 K, the
  range of the data Joback fitted it to. Joback's own average errors over his test sets (as
  thermo documents them): Tb 12.9 K (3.6 %, 438 compounds), Tc 4.8 K (0.8 %, 409; with his
  estimated Tb, more), Pc 2.1 bar (5.2 %, 392), Vc 7.5 cm3/mol (2.3 %, 310), dHf 2.2 kcal/mol
  (370).
- **Lastovka, Fulem, Becerra and Shaw** (Fluid Phase Equilib. 268, 134, 2008), the solid's heat
  capacity from the similarity variable (atoms per mass), through chemicals: claimed only inside
  its training set as chemicals documents it (:data:`LASTOVKA_RANGE`: molar mass 12.24 to
  402.4 g/mol, mass fractions C 0.613 to 0.952, H 0.0373 to 0.152, N to 0.154, O to 0.188, S to
  0.296, no other element) and below the melting point, which must be given.

Kopp's rule as revised by Hurst and Harrison (1992) and Marrero and Gani (2001) are not
implemented: neither is in a dependency, and their tables are not re-typed here.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from chemeascode.integrations import group_contribution as gc

#: The provenance every value of this module carries, and its origin: assumed, an estimate, as a
#: plant file writes it (Plant as Code's "estimated", ADR 0096).
PROVENANCE = "assumed"
ORIGIN = "estimate"
#: ASSUMED: the largest molecule Joback is claimed for, heavy atoms.
JOBACK_MAX_HEAVY_ATOMS = 20
#: ASSUMED: the most oxygen, nitrogen or sulfur groups (Joback numbers 20 to 41) a molecule may
#: hold; halogens do not count.
JOBACK_MAX_FUNCTIONAL_GROUPS = 3
#: The elements of Joback's 41 groups.
JOBACK_ELEMENTS = frozenset({"C", "H", "O", "N", "S", "F", "Cl", "Br", "I"})
#: The first oxygen, nitrogen or sulfur group in Joback's numbering (``-OH (alcohol)``).
JOBACK_FIRST_FUNCTIONAL = 20
#: K: the ideal-gas heat capacity's range (Joback's fit used 9 points from 298 to 1000 K).
JOBACK_CP_RANGE = (298.15, 1000.0)
#: The training set of Lastovka et al. 2008 as chemicals documents it: molar mass, g/mol, and
#: element mass fractions (min, max).
LASTOVKA_RANGE: dict[str, tuple[float, float]] = {
    "molar_mass": (12.24, 402.4),
    "C": (0.613, 0.952),
    "H": (0.0373, 0.152),
    "N": (0.0, 0.154),
    "O": (0.0, 0.188),
    "S": (0.0, 0.296),
}
#: g/mol, for the element mass fractions of the Lastovka check (IUPAC standard atomic weights,
#: conventional values).
ATOMIC_MASS = {"C": 12.011, "H": 1.008, "N": 14.007, "O": 15.999, "S": 32.06}


@dataclass(frozen=True)
class Method:
    id: str
    title: str
    citation: str
    properties: tuple[str, ...]
    validity: str


JOBACK = Method(
    id="joback",
    title="Joback group contribution",
    citation="Joback, K.G.; Reid, R.C. Estimation of pure-component properties from "
    "group-contributions. Chem. Eng. Commun. 57 (1987) 233-243, "
    "doi:10.1080/00986448708960487 (thermo's Joback, SMARTS by J. Biggs)",
    properties=(
        "temperature_boil",
        "temperature_critical",
        "pressure_critical",
        "volume_critical",
        "enthalpy_formation_gas",
        "cp_ideal_gas",
    ),
    validity=f"neutral single organic molecule of {', '.join(sorted(JOBACK_ELEMENTS))}, every "
    f"heavy atom in exactly one group, at most {JOBACK_MAX_HEAVY_ATOMS} heavy atoms and "
    f"{JOBACK_MAX_FUNCTIONAL_GROUPS} O/N/S groups (both ASSUMED); cp_ideal_gas "
    f"{JOBACK_CP_RANGE[0]:g}-{JOBACK_CP_RANGE[1]:g} K",
)
LASTOVKA = Method(
    id="lastovka-solid",
    title="Lastovka similarity-variable solid heat capacity",
    citation="Lastovka, V.; Fulem, M.; Becerra, M.; Shaw, J.M. A similarity variable for "
    "estimating the heat capacity of solid organic compounds: Part II. Application: heat "
    "capacity calculation for ill-defined organic solids. Fluid Phase Equilib. 268 (2008) "
    "134-141, doi:10.1016/j.fluid.2008.03.018 (chemicals Lastovka_solid)",
    properties=("cp_solid",),
    validity="organic solid of C, H, N, O, S inside the training set (molar mass 12.24-402.4 "
    "g/mol; mass fractions C 0.613-0.952, H 0.0373-0.152, N <= 0.154, O <= 0.188, S <= 0.296), "
    "below its melting point (given)",
)
METHODS = {m.id: m for m in (JOBACK, LASTOVKA)}
#: Property -> (method, units); the names are those of ``properties.SOURCE_ORDER``.
PROPERTIES: dict[str, tuple[Method, str]] = {
    "temperature_boil": (JOBACK, "K"),
    "temperature_critical": (JOBACK, "K"),
    "pressure_critical": (JOBACK, "kPa"),
    "volume_critical": (JOBACK, "m3/kmol"),
    "enthalpy_formation_gas": (JOBACK, "kJ/kmol"),
    "cp_ideal_gas": (JOBACK, "kJ/(kmol K)"),
    "cp_solid": (LASTOVKA, "kJ/(kmol K)"),
}
#: Joback's average errors over his test sets (thermo's documentation of the method).
JOBACK_ACCURACY = {
    "temperature_boil": "Joback's test set: mean absolute error 12.9 K (3.6 %), 438 compounds",
    "temperature_critical": "Joback's test set: 4.8 K (0.8 %) with a measured Tb, 409 "
    "compounds; more with the estimated Tb",
    "pressure_critical": "Joback's test set: 2.1 bar (5.2 %), 392 compounds",
    "volume_critical": "Joback's test set: 7.5 cm3/mol (2.3 %), 310 compounds",
    "enthalpy_formation_gas": "Joback's test set: 2.2 kcal/mol (15 %), 370 compounds",
    "cp_ideal_gas": "Joback's fit: 288 compounds, no overall error reported",
}


@dataclass(frozen=True)
class Estimate:
    """One estimated property: *value* None and *refused* saying why when the molecule or the
    temperature is outside the method's claim."""

    smiles: str
    property: str
    value: float | None
    units: str
    method: str
    citation: str
    provenance: str = PROVENANCE
    origin: str = ORIGIN
    assumed: bool = True
    temperature: float | None = None
    refused: str | None = None
    accuracy: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.refused is None

    @property
    def source(self) -> str:
        """What to record next to the value (``source:`` in process/materials.yaml)."""
        return f"estimated (ASSUMED): {METHODS[self.method].title}, {self.citation}"

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "ok": self.ok, "source": self.source}


def joback_problems(mol: gc.Molecule, fragments: gc.JobackFragments) -> list[str]:
    """Why Joback is not claimed for *mol*; empty when it is."""
    found = []
    if "C" not in mol.elements:
        found.append("not an organic molecule (no carbon)")
    others = sorted(set(mol.elements) - JOBACK_ELEMENTS)
    if others:
        found.append(f"element(s) {', '.join(others)} are in no Joback group")
    if mol.charge:
        found.append(f"a charged species (formal charge {mol.charge:+d})")
    if mol.fragments > 1:
        found.append(f"{mol.fragments} fragments (a salt or mixture): estimate each molecule")
    if not found and (not fragments.success or fragments.status != "OK"):
        found.append(f"not every heavy atom is in exactly one Joback group ({fragments.status})")
    if mol.heavy_atoms > JOBACK_MAX_HEAVY_ATOMS:
        found.append(
            f"{mol.heavy_atoms} heavy atoms, above the {JOBACK_MAX_HEAVY_ATOMS} Joback is "
            "claimed for (ASSUMED: its errors grow with size)"
        )
    functional = sum(n for g, n in fragments.counts.items() if g >= JOBACK_FIRST_FUNCTIONAL)
    if functional > JOBACK_MAX_FUNCTIONAL_GROUPS:
        found.append(
            f"{functional} oxygen, nitrogen or sulfur groups, above the "
            f"{JOBACK_MAX_FUNCTIONAL_GROUPS} Joback is claimed for (ASSUMED: no interaction "
            "terms between neighbouring groups)"
        )
    return found


def lastovka_problems(
    mol: gc.Molecule, temperature: float, melting_point: float | None
) -> list[str]:
    """Why the Lastovka solid heat capacity is not claimed for *mol* at *temperature* K."""
    found = []
    others = sorted(set(mol.elements) - set(ATOMIC_MASS))
    if others:
        found.append(f"element(s) {', '.join(others)} are outside the training set (C, H, N, O, S)")
    if mol.charge or mol.fragments > 1:
        found.append("a charged species or several fragments: not a molecular organic solid")
    lo, hi = LASTOVKA_RANGE["molar_mass"]
    if not lo <= mol.molar_mass <= hi:
        found.append(f"molar mass {mol.molar_mass:.4g} g/mol outside {lo:g}-{hi:g} g/mol")
    if not others:
        total = sum(n * ATOMIC_MASS[e] for e, n in mol.elements.items())
        for element in ("C", "H", "N", "O", "S"):
            share = mol.elements.get(element, 0) * ATOMIC_MASS[element] / total
            lo, hi = LASTOVKA_RANGE[element]
            if not lo <= share <= hi:
                found.append(f"{element} mass fraction {share:.3f} outside {lo:g}-{hi:g}")
    if melting_point is None:
        found.append("no melting point given: the solid's range cannot be checked")
    elif temperature >= melting_point:
        found.append(f"{temperature:g} K is not below the melting point {melting_point:g} K")
    if temperature <= 0:
        found.append("temperature not positive")
    return found


def estimate(
    smiles: str,
    properties: list[str],
    temperature: float = 298.15,
    *,
    tb: float | None = None,
    melting_point: float | None = None,
) -> list[Estimate]:
    """Estimates of *properties* (keys of :data:`PROPERTIES`) for the molecule *smiles* at
    *temperature* K, each refused where the molecule or temperature is outside its method's
    claim. *tb* (K, measured) improves Joback's critical temperature; *melting_point* (K) is
    needed for a solid heat capacity. Raises ``KeyError`` for an unknown property and
    :class:`~chemeascode.integrations.group_contribution.EstimationError` when a library is
    missing or the SMILES does not parse."""
    unknown = [p for p in properties if p not in PROPERTIES]
    if unknown:
        raise KeyError(f"no estimate for {', '.join(unknown)}; known: {', '.join(PROPERTIES)}")
    mol = gc.molecule(smiles)
    results: list[Estimate] = []
    joback: dict[str, Any] | None = None
    joback_refused: list[str] | None = None
    for name in properties:
        method, units = PROPERTIES[name]
        base = {
            "smiles": mol.smiles,
            "property": name,
            "units": units,
            "method": method.id,
            "citation": method.citation,
        }
        if method is LASTOVKA:
            problems = lastovka_problems(mol, temperature, melting_point)
            value = None if problems else gc.lastovka_solid(temperature, mol)
            results.append(
                Estimate(
                    **base,
                    value=value,
                    temperature=temperature,
                    refused="; ".join(problems) or None,
                    accuracy="claimed inside its training set only (no error figure here)",
                    metadata={"formula": mol.formula, "molar_mass_g_mol": mol.molar_mass},
                )
            )
            continue
        if joback_refused is None:
            fragments = gc.joback_fragments(mol.smiles)
            joback_refused = joback_problems(mol, fragments)
            if not joback_refused:
                joback = gc.joback_estimates(mol.smiles, tb)
            groups = gc.joback_groups()
            counted = {groups[g]: n for g, n in sorted(fragments.counts.items())}
        problems = list(joback_refused)
        at = None
        if name == "cp_ideal_gas":
            at = temperature
            lo, hi = JOBACK_CP_RANGE
            if not lo <= temperature <= hi:
                problems.append(f"{temperature:g} K outside the fitted {lo:g}-{hi:g} K")
        value = None
        if not problems:
            assert joback is not None
            value = _joback_value(joback, name, temperature)
            if value is None:
                problems.append("a group present has no Joback contribution for it")
        results.append(
            Estimate(
                **base,
                value=value,
                temperature=at,
                refused="; ".join(problems) or None,
                accuracy=JOBACK_ACCURACY[name],
                metadata={
                    "formula": mol.formula,
                    "groups": counted,
                    "tb_measured": tb,
                    "heavy_atoms": mol.heavy_atoms,
                },
            )
        )
    return results


def _joback_value(found: dict[str, Any], name: str, temperature: float) -> float | None:
    """*name* from thermo's Joback estimates, in the units of :data:`PROPERTIES`."""
    if name == "cp_ideal_gas":
        coeffs = found.get("Cpig_coeffs")
        if not coeffs or any(c is None for c in coeffs):
            return None
        return sum(c * temperature**k for k, c in enumerate(coeffs))  # J/(mol K)
    key, scale = {
        "temperature_boil": ("Tb", 1.0),
        "temperature_critical": ("Tc", 1.0),
        "pressure_critical": ("Pc", 1e-3),  # Pa -> kPa
        "volume_critical": ("Vc", 1e3),  # m3/mol -> m3/kmol
        "enthalpy_formation_gas": ("Hf", 1.0),  # J/mol = kJ/kmol
    }[name]
    value = found.get(key)
    return None if value is None else float(value) * scale
