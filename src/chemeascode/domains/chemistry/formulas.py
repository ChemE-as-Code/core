"""Molecular formulas: atoms per element and molar masses."""

from __future__ import annotations

import re
from collections.abc import Mapping

#: Standard atomic weights (IUPAC 2021, abridged to four decimals), kg/kmol.
ATOMIC_MASS = {
    "H": 1.008,
    "He": 4.0026,
    "Li": 6.94,
    "B": 10.81,
    "C": 12.011,
    "N": 14.007,
    "O": 15.999,
    "F": 18.998,
    "Ne": 20.180,
    "Na": 22.990,
    "Mg": 24.305,
    "Al": 26.982,
    "Si": 28.085,
    "P": 30.974,
    "S": 32.06,
    "Cl": 35.45,
    "Ar": 39.948,
    "K": 39.098,
    "Ca": 40.078,
    "Ti": 47.867,
    "V": 50.942,
    "Cr": 51.996,
    "Mn": 54.938,
    "Fe": 55.845,
    "Co": 58.933,
    "Ni": 58.693,
    "Cu": 63.546,
    "Zn": 65.38,
    "Br": 79.904,
    "Kr": 83.798,
    "Mo": 95.95,
    "Ru": 101.07,
    "Rh": 102.91,
    "Pd": 106.42,
    "Ag": 107.87,
    "I": 126.90,
    "Xe": 131.29,
    "Pt": 195.08,
}

_TOKEN = re.compile(r"([A-Z][a-z]?)(\d+\.\d+|\d*)|(\()|(\))(\d*)")
#: Hydrate dot notation (``MgSO4.7H2O``): the dot would otherwise read as a fractional count
#: (``O4.7``). Not read, as before fractional counts existed; write ``MgSO4(H2O)7`` instead.
_HYDRATE_DOT = re.compile(r"\.\d+H2O$")


def _count(text: str) -> float:
    """An atom count: an int when written as one (also ``2.0``), a float when fractional
    (``1.8``)."""
    if "." not in text:
        return int(text or 1)
    value = float(text)
    return int(value) if value.is_integer() else value


def parse_formula(formula: str) -> dict[str, float] | None:
    """Atoms per element of a molecular formula (``C2H6O``, ``Ca(OH)2``); None when the text is
    no formula this parser reads (charges, hydrates, isotopes, an unknown element).

    A count may be fractional (``CH1.8O0.5N0.2``): the per-C-mol formula of a lump such as
    microbial biomass, or one derived from an ultimate analysis
    (:func:`formula_from_mass_fractions`). Whole counts stay ints. A process component with a
    fractional formula must be declared a lump (``elemental_composition:``, ADR 0081)."""
    text = formula.replace(" ", "")
    if not text or _HYDRATE_DOT.search(text):
        return None
    stack: list[dict[str, float]] = [{}]
    at = 0
    while at < len(text):
        match = _TOKEN.match(text, at)
        if match is None or match.end() == at:
            return None
        element, count, opening, closing, multiplier = match.groups()
        if element:
            if element not in ATOMIC_MASS:
                return None
            top = stack[-1]
            top[element] = top.get(element, 0) + _count(count)
        elif opening:
            stack.append({})
        elif closing:
            if len(stack) < 2:
                return None
            group = stack.pop()
            for name, n in group.items():
                stack[-1][name] = stack[-1].get(name, 0) + n * int(multiplier or 1)
        at = match.end()
    if len(stack) != 1 or not stack[0]:
        return None
    return stack[0]


def is_fractional(formula: str) -> bool:
    """Whether *formula* reads with a fractional atom count (a lump's per-C-mol formula)."""
    atoms = parse_formula(formula)
    return atoms is not None and any(isinstance(n, float) for n in atoms.values())


def molar_mass(formula: str) -> float | None:
    """kg/kmol from the formula; None when :func:`parse_formula` cannot read it. For a lump's
    per-C-mol formula: kg per kmol of carbon (C-mol), ash not included."""
    atoms = parse_formula(formula)
    return sum(ATOMIC_MASS[e] * n for e, n in atoms.items()) if atoms else None


#: Element order of a derived lump formula: C, H, O, N first (the biomass convention,
#: CH1.8O0.5N0.2), then the rest alphabetically.
_LUMP_ORDER = ("C", "H", "O", "N")


def formula_from_mass_fractions(fractions: Mapping[str, float], digits: int = 3) -> str:
    """The per-C-mol formula (``CH1.8O0.5N0.2``) of a material whose elements are given as mass
    fractions (*fractions*, element -> kg per kg on any one basis; ash and water left out),
    counts rounded to *digits* decimals; elements that round to 0 are dropped. Raises
    ValueError without carbon or with an unknown element."""
    unknown = sorted(set(fractions) - set(ATOMIC_MASS))
    if unknown:
        raise ValueError(f"no element: {', '.join(unknown)}")
    if fractions.get("C", 0.0) <= 0:
        raise ValueError("no carbon: a per-C-mol formula needs a carbon mass fraction")
    per_c = fractions["C"] / ATOMIC_MASS["C"]
    order = [*_LUMP_ORDER, *sorted(set(fractions) - set(_LUMP_ORDER))]
    text = ""
    for element in order:
        if element not in fractions:
            continue
        n = round(fractions[element] / ATOMIC_MASS[element] / per_c, digits)
        if n <= 0:
            continue
        written = f"{n:.{digits}f}".rstrip("0").rstrip(".")
        text += element + ("" if written == "1" else written)
    return text


def mass_fractions(formula: str, ash: float = 0.0) -> dict[str, float] | None:
    """kg of each element per kg of a material of *formula* that holds *ash* kg of ash per kg
    (mass in no element of the formula); None when the formula is unreadable."""
    atoms, mass = parse_formula(formula), molar_mass(formula)
    if not atoms or not mass:
        return None
    return {e: n * ATOMIC_MASS[e] / mass * (1.0 - ash) for e, n in atoms.items()}
