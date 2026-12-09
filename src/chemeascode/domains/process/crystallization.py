"""A crystallizer and a filter or centrifuge: the bounded solid-liquid adapter.

One solute crystallizes from one solvent, as an anhydrous crystal or a hydrate (the crystal's
formula is the solute's plus n solvent, e.g. ``Na2CO3(H2O)10`` from ``Na2CO3`` and ``H2O``), in a
block or step with a ``crystallizer:`` (schema :class:`~.schema.Crystallizer`), from one or more
material inlets taken together. The train is, in this order: the feed joined by the recycled
mother liquor, evaporation of solvent (optional), crystallization at the crystallizer's
temperature, a filter or centrifuge (optional) that sends the crystals with the liquid the cake
holds to the cake, and the filtrate divided into the recycle and the purge (``mother_liquor``).
The model:

- **basis: solubility** (predictive within the solubility data): the mother liquor leaves
  saturated at the crystallizer's temperature, so the crystals are what the solute and solvent
  balances leave above the solubility, with the hydrate's water taken from the solvent:
  ``C = (S - s W) / (a - s (1 - a))`` (S anhydrous solute, W solvent, s kg solute per kg
  solvent, a the crystal's anhydrous solute mass fraction). An undersaturated feed gives no
  crystals. Solubility points are interpolated linearly in temperature and never extrapolated;
- **basis: yield** (specified): the fraction of the solute entering that crystallizes is
  imposed. With solubility data as well, an imposed yield beyond the equilibrium yield is
  reported (the liquor would be below its solubility);
- the filter or centrifuge is always specified: solid recovery and the liquid held in the cake
  (``solid_separation:`` alone: the same, for any slurry); the recycle is a fraction of the
  filtrate, solved by successive substitution;
- the energy balance (with ``energy:``) is lumped over the whole train: the fresh feed's
  sensible heat from its temperature to the crystallizer's (constant heat capacity), the heat of
  crystallization of the crystals formed and the latent heat of the solvent evaporated, every
  outlet at the crystallizer's temperature: ``Q = F cp (T - T_feed) + C dH_cryst + E lambda``
  (several inlets: their mass-weighted mean temperature, exact for one heat capacity);
- **a mixed liquor** (``spectators:``, ADR 0056): other dissolved components (a salt, a base,
  unreacted reagent) pass with the liquor unchanged, never crystallizing or evaporating. The
  solubility then holds in that liquor: measured in it (``measured_in: mother_liquor``; per kg
  of solvent, per kg of solute-free liquor ``L = W + P`` (P the spectators), or as the solute's
  mass fraction in the saturated liquor, which is ``x / (1 - x)`` per kg of L), so that
  ``C = (S - s (W + P)) / (a - s (1 - a))``; or the pure solvent's corrected by Setschenow
  coefficients, ``log10(s0 / s) = sum k_i m_i`` with ``m_i`` the spectator's molality in the
  mother liquor (mol per kg of free solvent; with a hydrate solved by successive substitution,
  the hydrate's water leaving the liquor). A pure-solvent solubility alone is refused;
- **a reslurry wash** is a crystallizer fed by the cake and the wash liquid (two inlets): the
  crystals dissolve until the liquid is saturated (all of them when it stays undersaturated),
  followed by its own or a separate filter.

ADR 0076 adds, each only where the flowsheet asks for it:

- **one solubility point carried** to the crystallizer's temperature (``transfer:``) by the
  temperature dependence of an ideal solution's solubility at a constant heat of solution,
  ``ln(x / x0) = -(dH_sol / R) (1 / T - 1 / T0)`` on the solute's mole fraction, reported as
  not at the operating conditions;
- **the liquor's composition** a ``mother_liquor`` solubility was measured in (``liquor:``),
  compared with the solved mother liquor;
- **a displacement wash** on a filter (``solid_separation.wash:``): ``R = (1 - E)^n`` of the
  unwashed cake's liquor stays (n the mass wash ratio), the washed cake holds its cake liquid,
  the rest of it wash; the wash may first dissolve crystals up to a stated approach to their
  solubility in it;
- **a second liquid phase** (``second_liquid:``): a filter's cake holds it at its own cake
  liquid; a crystallizer leaves it out of its mother liquor.

ADR 0091 adds **a solvent mixture** (an antisolvent, drowning out): ``solubility.table`` over
temperature and the antisolvent's mass fraction ``w`` in the solute-free solvent mixture, the
antisolvent the crystallizer's one spectator. The solubility is per kg of that mixture, so
``C = (S - s (W + A)) / (a - s (1 - a))`` with ``s`` read at the mother liquor's ``w = A / (W_free
+ A)`` (a hydrate takes its water from the free solvent: successive substitution). The table is
interpolated bilinearly inside its data, or across ``w`` by the Jouyban-Acree model on its neat
solvents' columns (``ln s_m = f1 ln s1 + f2 ln s2 + (f1 f2 / T) sum J_i (f1 - f2)^i``; Jouyban
2008, J. Pharm. Pharm. Sci. 11(1):32-58), and refused outside it. The report gives the
antisolvent fed per kg of product and where it leaves (the mother liquor's stream to the still).

Not modelled (and so never claimed): supersaturation, nucleation and growth kinetics, crystal
size distribution (no population balance), several crystallizing solutes, a spectator's own
solubility limit, common-ion effects beyond the declared data, electrolyte activity models,
solid solutions, polymorph or hydrate transitions (one crystal form, the one declared), the
solute's partition into a second liquid, the evaporator's own solubility limit, heats of
dilution, filtration or centrifuge rates.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

from chemeascode.domains.chemistry.formulas import ATOMIC_MASS, parse_formula
from chemeascode.domains.process import FLOWSHEET_FILE, MATERIALS_FILE
from chemeascode.foundation.findings import Finding
from chemeascode.foundation.provenance import SourceRevision, source_revision
from chemeascode.foundation.workspace import PLANT_FILE, NotAPlantRepository
from chemeascode.foundation.yamlsource import _yaml_line

REPORT_INPUTS = (MATERIALS_FILE, FLOWSHEET_FILE, PLANT_FILE)

#: What the crystallizer model assumes (listed with its model basis).
ASSUMPTIONS = (
    "steady state",
    "solid-liquid equilibrium at the crystallizer's temperature (basis: solubility): no "
    "supersaturation remains, the residence time suffices",
    "one solute in one solvent, one crystal form (anhydrous or the declared hydrate)",
    "no population balance: crystal size, shape and their effect on the cake are not modelled",
    "filter or centrifuge specified: solid recovery and cake liquid given, the liquid divides "
    "with one composition between cake and filtrate (no washing)",
)
#: What the crystallizer assumes besides, with spectator solutes (ADR 0056).
LIQUOR_ASSUMPTIONS = (
    "spectator solutes stay dissolved and non-volatile: they leave with the liquor unchanged and "
    "their own solubility limit is not checked",
    "the solute's solubility in the mixed liquor from data measured in it or from Setschenow "
    "salting-out coefficients on the molal scale (no electrolyte activity model)",
)
#: What the crystallizer assumes besides, in a solvent mixture (ADR 0091).
MIXTURE_ASSUMPTIONS = (
    "the antisolvent stays in the liquor (not evaporated, not in the crystals) and mixes with "
    "the solvent; the solubility holds at the mother liquor's solute-free composition",
    "the solubility table is interpolated bilinearly (or across the fractions by its "
    "Jouyban-Acree constants) inside its data and refused outside",
)
#: What a filter or centrifuge on its own assumes.
SEPARATION_ASSUMPTIONS = (
    "steady state",
    "solid recovery and cake liquid specified (no filtration or centrifuge model)",
    "the liquid divides with one composition between cake and filtrate (no washing)",
)
#: Relative tolerance of the recycle loop, on the fresh feed's mass flow.
RECYCLE_TOLERANCE = 1e-10
MAX_ITERATIONS = 200_000
#: A recycle of the whole filtrate (fraction 1) grows without bound when a component of the
#: feed cannot leave the loop as fast as it is fed: its outflow (evaporated, as crystals or in
#: the liquid the cake holds) does not grow as it accumulates. Checked every STALL_WINDOW
#: passes, for each component whose growth per pass is steady (at least STALL_RATIO of the one
#: a window earlier): the pass is run again with those components carried on at their current
#: growth for STALL_PROJECTION more passes (a growth dying away is not carried on); a component
#: whose outflow then grows by less than STALL_RESPONSE of what it gains is refused. A steady
#: growth alone is not enough: with the solvent evaporated, the solute builds up at its feed
#: rate for thousands of passes until the liquor saturates, then crystallizes and converges.
#: A fraction below 1 always keeps a purge and so a bounded recycle (at most r / (1 - r) times
#: the fresh feed), whatever its size.
STALL_WINDOW = 1000
STALL_RATIO = 0.999
STALL_PROJECTION = 10 * MAX_ITERATIONS
STALL_RESPONSE = 1e-7
#: The salting-out correction with a hydrate: successive substitution on the free solvent.
SALTING_TOLERANCE = 1e-13
SALTING_ITERATIONS = 1000


class CrystallizationError(ValueError):
    """The crystallizer or separator cannot be solved as declared."""


class Unsupported(CrystallizationError):
    """The case is outside what the model represents (several solutes, extrapolation, ...)."""


# -- the crystal --------------------------------------------------------------------------------


@dataclass(frozen=True)
class CrystalForm:
    """The crystal against its solute and solvent: ``hydrate`` solvent molecules per crystal."""

    solute_molar_mass: float
    solvent_molar_mass: float
    crystal_molar_mass: float
    hydrate: float
    atoms: dict[str, dict[str, int]]  # role -> atoms per element

    @property
    def solute_fraction(self) -> float:
        """kg of anhydrous solute per kg of crystal (a)."""
        return self.solute_molar_mass / self.crystal_molar_mass


def crystal_form(solute: str, solvent: str, crystal: str) -> CrystalForm:
    """The crystal form from the three formulas; CrystallizationError unless the crystal is the
    solute plus a non-negative number of solvent molecules."""
    atoms = {"solute": parse_formula(solute), "solvent": parse_formula(solvent)}
    atoms["crystal"] = parse_formula(crystal)
    unreadable = [
        f"{r} {f!r}" for r, f in zip(atoms, (solute, solvent, crystal), strict=True) if not atoms[r]
    ]
    if unreadable:
        raise CrystallizationError(
            "no readable formula for the " + ", ".join(unreadable) + " (write e.g. MgSO4(H2O)7)"
        )
    a, w, c = (atoms[r] or {} for r in ("solute", "solvent", "crystal"))
    extra = {e: c.get(e, 0) - a.get(e, 0) for e in {*a, *c}}
    ratios = {extra.get(e, 0) / n for e, n in w.items()}
    if (
        any(v < 0 for v in extra.values())
        or len(ratios) != 1
        or any(extra[e] and e not in w for e in extra)
    ):
        raise CrystallizationError(
            f"the crystal {crystal} is not the solute {solute} plus n {solvent}"
        )
    n = ratios.pop()

    def mass(atoms_of: dict[str, int]) -> float:
        return sum(ATOMIC_MASS[e] * k for e, k in atoms_of.items())

    return CrystalForm(mass(a), mass(w), mass(c), n, {r: dict(v or {}) for r, v in atoms.items()})


# -- the streams of the train -------------------------------------------------------------------


@dataclass(frozen=True)
class Slurry:
    """kg/h of dissolved (anhydrous) solute, free solvent and crystals, and of each spectator
    solute (dissolved, carried unchanged)."""

    solute: float = 0.0
    solvent: float = 0.0
    crystal: float = 0.0
    spectators: dict[str, float] = field(default_factory=dict)

    @property
    def others(self) -> float:
        """kg/h of the spectator solutes together (P)."""
        return sum(self.spectators.values())

    @property
    def total(self) -> float:
        return self.solute + self.solvent + self.crystal + self.others

    @property
    def liquid(self) -> float:
        return self.solute + self.solvent + self.others

    def __add__(self, other: Slurry) -> Slurry:
        names = dict.fromkeys([*self.spectators, *other.spectators])
        return Slurry(
            self.solute + other.solute,
            self.solvent + other.solvent,
            self.crystal + other.crystal,
            {n: self.spectators.get(n, 0.0) + other.spectators.get(n, 0.0) for n in names},
        )

    def scaled(self, factor: float) -> Slurry:
        return Slurry(
            self.solute * factor,
            self.solvent * factor,
            self.crystal * factor,
            {n: v * factor for n, v in self.spectators.items()},
        )

    def distance(self, other: Slurry) -> float:
        names = {*self.spectators, *other.spectators}
        return max(
            abs(self.solute - other.solute),
            abs(self.solvent - other.solvent),
            abs(self.crystal - other.crystal),
            *(abs(self.spectators.get(n, 0.0) - other.spectators.get(n, 0.0)) for n in names),
        )

    def entry(self) -> dict[str, Any]:
        """As the report gives it (``spectators`` only when there are any)."""
        found = asdict(self) | {"total": self.total}
        if not self.spectators:
            del found["spectators"]
        return found


@dataclass(frozen=True)
class Liquor:
    """The spectator solutes of a crystallizer's mother liquor (ADR 0056): their molar masses
    (kg/kmol) and atoms, what the solubility is per kg of (``solvent``, or ``liquor``: solvent
    plus spectators) and the Setschenow coefficients (log10 basis, kg/mol) that correct a
    pure-solvent solubility for them."""

    molar_mass: dict[str, float]
    atoms: dict[str, dict[str, int]] = field(default_factory=dict)
    basis: Literal["solvent", "liquor"] = "solvent"
    salting_out: dict[str, float] = field(default_factory=dict)
    #: spectators in a liquid phase of their own (ADR 0076): not in the mother liquor
    second_liquid: tuple[str, ...] = ()
    #: the mass fractions of the liquor the solubility was measured in, and how far (relative)
    #: the solved mother liquor may be from them (ADR 0076); empty: not checked
    measured: dict[str, float] = field(default_factory=dict)
    tolerance: float = 0.0
    #: a solvent mixture (ADR 0091): the antisolvent (the one spectator) and the solubility, kg
    #: per kg of the solute-free solvent mixture, as a function of its mass fraction there
    antisolvent: str | None = None
    composition: Callable[[float], float] | None = field(default=None, compare=False)

    def dissolved(self, spectators: dict[str, float]) -> dict[str, float]:
        """The spectators dissolved in the mother liquor (not a second liquid's)."""
        return {n: v for n, v in spectators.items() if n not in self.second_liquid}

    def salting_mass(self, spectators: dict[str, float]) -> float:
        """kg/h: ``sum_i k_i n_i`` (n_i in mol/h), so that the exponent is this over the free
        solvent in kg/h."""
        return sum(
            k * 1000.0 * spectators.get(n, 0.0) / self.molar_mass[n]
            for n, k in self.salting_out.items()
        )

    def molality(self, spectators: dict[str, float], free_solvent: float) -> dict[str, float]:
        """mol per kg of free solvent of each spectator dissolved in the mother liquor."""
        spectators = self.dissolved(spectators)
        if free_solvent <= 0:
            return dict.fromkeys(spectators, math.inf)
        return {n: 1000.0 * v / self.molar_mass[n] / free_solvent for n, v in spectators.items()}


#: kJ/(kmol K)
GAS_CONSTANT = 8.314462618


def transferred(
    value: float, t0: float, temperature: float, heat: float, solute_mw: float, solvent_mw: float
) -> float:
    """kg of solute per kg of solvent at *temperature* K from *value* (the same) at *t0* K by
    the temperature dependence of an ideal solution's solubility at a constant heat of solution
    *heat* (kJ/kmol): ``ln(x / x0) = -(heat / R) (1 / T - 1 / T0)`` on the solute's mole
    fraction in solute and solvent (molar masses kg/kmol); CrystallizationError when the mole
    fraction would reach 1."""
    r0 = value / solute_mw * solvent_mw  # kmol of solute per kmol of solvent
    x = r0 / (1.0 + r0) * math.exp(-heat / GAS_CONSTANT * (1.0 / temperature - 1.0 / t0))
    if x >= 1.0:
        raise CrystallizationError(
            f"the solubility transferred to {temperature:g} K reaches a mole fraction of 1: "
            "the solute would be miscible"
        )
    return x / (1.0 - x) * solute_mw / solvent_mw


def solubility_at(
    spec: Any, temperature: float | None, molar_masses: tuple[float, float] | None = None
) -> float:
    """kg of anhydrous solute per kg of solvent from a :class:`~.schema.Solubility` at
    *temperature* (K); Unsupported outside the points' range. One point with ``transfer:`` is
    carried to *temperature* (:func:`transferred`, *molar_masses* of solute and solvent)."""
    if spec.transfer is not None and temperature is not None:
        ((t0, v0),) = spec.points
        if molar_masses is None:
            raise CrystallizationError("a solubility transfer needs the solute's and solvent's")
        value = v0 / (1.0 - v0) if spec.unit == "mass_fraction" else v0
        return transferred(value, t0, temperature, spec.transfer.heat_of_solution, *molar_masses)
    if spec.value is not None:
        value = spec.value
    else:
        points = spec.points
        low, high = points[0][0], points[-1][0]
        if temperature is None:
            raise CrystallizationError("solubility points need the crystallizer's temperature")
        if not low - 1e-9 <= temperature <= high + 1e-9:
            raise Unsupported(
                f"the crystallizer's temperature {temperature:g} K is outside the solubility "
                f"data ({low:g}-{high:g} K): no extrapolation"
            )
        # within the tolerance of an end point: that end point's value
        temperature = min(max(temperature, low), high)
        value = points[-1][1]
        for (t0, v0), (t1, v1) in zip(points, points[1:], strict=False):
            if t0 <= temperature <= t1:
                value = v0 + (v1 - v0) * (temperature - t0) / (t1 - t0)
                break
        if len(points) == 1:
            value = points[0][1]
    return value / (1.0 - value) if spec.unit == "mass_fraction" else value


#: How far beyond a table's edge (K, or mass fraction) a value still counts as on it.
TABLE_EDGE = 1e-9


def _bracket(grid: list[float], x: float, what: str, unit: str) -> tuple[int, float]:
    """(i, u): *x* lies between ``grid[i]`` and ``grid[i + 1]``, at the share *u* of the way;
    Unsupported outside the grid (no extrapolation)."""
    if not grid[0] - TABLE_EDGE <= x <= grid[-1] + TABLE_EDGE:
        raise Unsupported(
            f"the {what} {x:.6g}{unit} is outside the solubility table ({grid[0]:g}-"
            f"{grid[-1]:g}{unit}): no extrapolation"
        )
    x = min(max(x, grid[0]), grid[-1])
    for i in range(len(grid) - 1):
        if x <= grid[i + 1]:
            return i, (x - grid[i]) / (grid[i + 1] - grid[i])
    raise AssertionError("unreachable")  # pragma: no cover


def _per_kg_solvent(value: float, unit: str, solute_mw: float) -> float:
    """kg of solute per kg of (solute-free) solvent from *value* in the solubility's *unit*."""
    if unit == "mol/kg_solvent":
        return value * solute_mw / 1000.0
    if unit == "mass_fraction":
        return value / (1.0 - value)
    return value


def jouyban_acree(
    s_solvent: float,
    s_antisolvent: float,
    fraction: float,
    temperature: float,
    constants: list[float],
) -> float:
    """The Jouyban-Acree solubility in a binary solvent mixture (Jouyban 2008, J. Pharm. Pharm.
    Sci. 11(1):32-58): ``ln s_m = f1 ln s1 + f2 ln s2 + (f1 f2 / T) sum_i J_i (f1 -
    f2)^i`` with ``f1`` = *fraction* (the antisolvent's), ``s1`` = *s_antisolvent*, ``s2`` =
    *s_solvent*, *temperature* in K and *constants* ``J_i`` in K; the same unit in and out."""
    f1, f2 = fraction, 1.0 - fraction
    excess = sum(j * (f1 - f2) ** i for i, j in enumerate(constants))
    return math.exp(
        f1 * math.log(s_antisolvent) + f2 * math.log(s_solvent) + f1 * f2 / temperature * excess
    )


def table_value(table: Any, temperature: float, fraction: float) -> float:
    """The value of a :class:`~.schema.SolubilityTable` in its own unit at *temperature* (K) and
    the antisolvent's solute-free mass *fraction*: bilinear inside the data, or across the
    fractions by its ``jouyban_acree`` on the neat solvents' columns (each linear in
    temperature); Unsupported outside the data."""
    i, u = _bracket(table.temperatures, temperature, "temperature", " K")
    j, v = _bracket(table.fractions, fraction, "antisolvent mass fraction", "")
    rows = table.values

    def along_t(column: int) -> float:
        return (1.0 - u) * rows[i][column] + u * rows[i + 1][column]

    if table.jouyban_acree is not None:
        t = min(max(temperature, table.temperatures[0]), table.temperatures[-1])
        w = min(max(fraction, 0.0), 1.0)
        return jouyban_acree(along_t(0), along_t(-1), w, t, table.jouyban_acree.constants)
    return (1.0 - v) * along_t(j) + v * along_t(j + 1)


def table_solubility(spec: Any, temperature: float, fraction: float, solute_mw: float) -> float:
    """kg of anhydrous solute per kg of the solute-free solvent mixture from the
    :class:`~.schema.Solubility` *spec*'s ``table`` (:func:`table_value`), converted from its
    ``unit`` (*solute_mw* kg/kmol for a molality)."""
    return _per_kg_solvent(table_value(spec.table, temperature, fraction), spec.unit, solute_mw)


def jouyban_deviation(table: Any) -> float | None:
    """The largest relative deviation of a table's Jouyban-Acree model from its own values
    between the neat solvents (None without such values or without the model): a check on the
    fit, reported with the solution."""
    if table.jouyban_acree is None or len(table.fractions) < 3:
        return None
    worst = 0.0
    for t, row in zip(table.temperatures, table.values, strict=True):
        for w, value in list(zip(table.fractions, row, strict=True))[1:-1]:
            model = jouyban_acree(row[0], row[-1], w, t, table.jouyban_acree.constants)
            worst = max(worst, abs(model / value - 1.0))
    return worst


@dataclass
class Stage:
    """One pass through evaporation and crystallization."""

    vapour: float
    slurry: Slurry
    #: Crystals formed at equilibrium (None without solubility data).
    equilibrium_crystal: float | None
    undersaturated: bool = False
    #: kg/kg (the solubility's basis): the solubility in the mother liquor at the solution (the
    #: declared one, or the salting-out corrected one).
    solubility: float | None = None


def _evaporated(feed: Slurry, evaporation: Any) -> float:
    if evaporation is None:
        return 0.0
    if evaporation.flow is not None:
        removed = evaporation.flow
    elif evaporation.feed_fraction is not None:
        removed = evaporation.feed_fraction * feed.total
    elif evaporation.solvent_fraction is not None:
        removed = evaporation.solvent_fraction * feed.solvent
    else:
        x = evaporation.concentration
        if feed.solute <= 0:
            raise CrystallizationError("evaporation to a concentration: the feed holds no solute")
        removed = feed.solvent - (feed.solute * (1.0 - x) / x - feed.others)
        if removed < -1e-9 * max(feed.total, 1.0):
            raise CrystallizationError(
                f"evaporation: the feed's liquid already holds more than {x:g} solute "
                f"({feed.solute / feed.liquid:.4g})"
            )
        removed = max(removed, 0.0)
    if removed > feed.solvent * (1 + 1e-12):
        raise CrystallizationError(
            f"evaporation removes {removed:.6g} kg/h, more than the {feed.solvent:.6g} kg/h of "
            "solvent fed"
        )
    return removed


def _equilibrium(
    solute: float,
    solvent: float,
    spectators: dict[str, float],
    a: float,
    solubility: float,
    liquor: Liquor | None,
) -> tuple[float, float]:
    """(crystals at equilibrium, kg/h, negative when undersaturated; the solubility in the
    mother liquor) for *solute* (anhydrous, dissolved and as crystals) and *solvent* (free and
    in the crystals): ``C = (S - s (W + beta P)) / (a - s (1 - a))``, beta 1 when the solubility
    is per kg of solute-free liquor. A salting-out correction makes ``s`` depend on the free
    solvent the hydrate leaves, solved by successive substitution."""
    per_liquor = liquor is not None and liquor.basis == "liquor"
    base = solvent + (sum(liquor.dissolved(spectators).values()) if per_liquor else 0.0)
    salting = liquor.salting_mass(spectators) if liquor is not None else 0.0
    mixture = liquor.composition if liquor is not None else None
    anti = spectators.get(liquor.antisolvent or "", 0.0) if liquor is not None else 0.0
    free = solvent
    for _ in range(SALTING_ITERATIONS):
        if (salting or mixture) and free <= 0:
            raise CrystallizationError("the mother liquor holds no free solvent")
        if mixture is not None:  # ADR 0091: at the mother liquor's solute-free composition
            solubility = mixture(anti / (free + anti))
        s = solubility * 10.0 ** (-salting / free) if salting else solubility
        denominator = a - s * (1.0 - a)
        if denominator <= 0:
            raise CrystallizationError(
                f"the crystal holds less solute ({a:.4g} kg/kg) than the saturated liquor: it "
                "cannot crystallize from it at this solubility"
            )
        crystal = (solute - s * base) / denominator
        if not (salting or mixture) or a >= 1.0:
            return crystal, s
        new = solvent - (1.0 - a) * max(crystal, 0.0)
        if abs(new - free) <= SALTING_TOLERANCE * max(solvent, 1e-9):
            return crystal, s
        free = new
    raise CrystallizationError(
        f"the salting-out correction did not converge in {SALTING_ITERATIONS} iterations"
    )


def crystallize(
    feed: Slurry,
    form: CrystalForm,
    *,
    solubility: float | None = None,
    imposed_yield: float | None = None,
    evaporation: Any = None,
    liquor: Liquor | None = None,
) -> Stage:
    """Evaporation, then crystallization: by *solubility* (kg/kg solvent, or per kg of
    solute-free liquor and corrected for salting-out as *liquor* says; the yield follows) or
    by *imposed_yield* (the fraction of the entering anhydrous solute, dissolved or as crystals,
    that leaves as crystals). Both given: the yield is imposed, the solubility only compared.
    The feed's spectators pass unchanged."""
    mixture = liquor is not None and liquor.composition is not None
    if solubility is None and imposed_yield is None and not mixture:
        raise CrystallizationError("neither a solubility nor an imposed yield")
    removed = _evaporated(feed, evaporation)
    a = form.solute_fraction
    solute = feed.solute + a * feed.crystal
    solvent = feed.solvent - removed + (1.0 - a) * feed.crystal
    equilibrium = None
    undersaturated = False
    effective = None
    if solubility is not None or mixture:
        equilibrium, effective = _equilibrium(
            solute, solvent, feed.spectators, a, solubility or 0.0, liquor
        )
        undersaturated = equilibrium < 0
        equilibrium = max(equilibrium, 0.0)
    crystal = imposed_yield * solute / a if imposed_yield is not None else equilibrium
    assert crystal is not None
    slurry = Slurry(
        solute - a * crystal, solvent - (1.0 - a) * crystal, crystal, dict(feed.spectators)
    )
    if slurry.solvent < -1e-9 * max(feed.total, 1.0):
        raise CrystallizationError(
            "the imposed yield binds more solvent in the hydrate than the liquor holds"
        )
    return Stage(removed, slurry, equilibrium, undersaturated, effective)


def cake_liquid_of(solid: float, cake_liquid: Any) -> float:
    """kg/h of liquid held by a cake of *solid* kg/h (:class:`~.schema.CakeLiquid`)."""
    if cake_liquid.basis == "per_kg_solid":
        return cake_liquid.value * solid
    return cake_liquid.value / (1.0 - cake_liquid.value) * solid


def separate_solids(
    mass: dict[str, float],
    solids: set[str],
    recovery: float,
    cake_liquid: Any,
    second_liquid: Any = None,
) -> tuple[dict[str, float], dict[str, float]]:
    """(cake, filtrate) kg/h by component: *recovery* of every solid component to the cake with
    the liquid it holds, the liquid divided with one composition; CrystallizationError when the
    cake would hold more liquid than there is. A *second_liquid* (:class:`~.schema.SecondLiquid`,
    ADR 0076) is a phase of its own that the cake holds at its own cake liquid."""
    solid = {n: v for n, v in mass.items() if n in solids}
    to_cake = recovery * sum(solid.values())
    oil = set(second_liquid.components) if second_liquid is not None else set()
    phases = [({n for n in mass if n not in solids and n not in oil}, cake_liquid, "")]
    if second_liquid is not None:
        phases.append((oil - solids, second_liquid.cake_liquid, " of the second liquid"))
    share: dict[str, float] = {}
    for names, held_by, what in phases:
        held = cake_liquid_of(to_cake, held_by)
        available = sum(v for n, v in mass.items() if n in names)
        if held > available * (1 + 1e-12) + 1e-12:
            raise CrystallizationError(
                f"the cake holds {held:.6g} kg/h of liquid{what}, the slurry has "
                f"{available:.6g} kg/h"
            )
        share |= dict.fromkeys(names, min(held / available, 1.0) if available > 0 else 0.0)
    cake = {n: v * recovery for n, v in solid.items()}
    cake |= {n: v * share[n] for n, v in mass.items() if n not in solids}
    filtrate = {n: v - cake[n] for n, v in mass.items()}
    return cake, filtrate


def wash_cake(
    cake: dict[str, float],
    wash: dict[str, float],
    solids: set[str],
    spec: Any,
    cake_liquid: Any,
    solubility: float | None = None,
) -> tuple[dict[str, float], dict[str, float], dict[str, Any]]:
    """(washed cake, wash filtrate, what the wash did) kg/h by component: a displacement wash
    (:class:`~.schema.CakeWash`, ADR 0076) of *cake* by the *wash* liquid. With a dissolution,
    the wash first dissolves crystals up to ``saturation`` x *solubility* (kg per kg of the
    wash liquid as fed, net of the solute it brings). The unwashed cake's liquor ``L`` then
    stays in the washed cake by ``R = (1 - E)^n``, n the mass wash ratio (wash fed over ``L``),
    and the washed cake holds *cake_liquid* (:class:`~.schema.CakeLiquid`) of liquid, its
    liquor's share at most ``R L`` and the rest wash; everything else leaves as the wash
    filtrate. CrystallizationError when the wash holds a solid or the cake would hold more
    liquid than its liquor and the wash bring."""
    if held := sorted(n for n, v in wash.items() if v and n in solids):
        raise CrystallizationError("the wash liquid holds the solid " + ", ".join(held))
    cake, wash = dict(cake), dict(wash)
    fed = sum(wash.values())
    dissolved = 0.0
    if spec.dissolution is not None and solubility is not None:
        d = spec.dissolution
        crystal, brought = cake.get(d.crystal, 0.0), wash.get(d.solute, 0.0)
        capacity = d.saturation * solubility * (fed - brought) - brought
        dissolved = min(max(capacity, 0.0), crystal)
        cake[d.crystal] = crystal - dissolved
        wash[d.solute] = brought + dissolved
    solid = {n: v for n, v in cake.items() if n in solids}
    liquor = {n: v for n, v in cake.items() if n not in solids}
    unwashed = sum(liquor.values())
    ratio = fed / unwashed if unwashed > 0 else None
    remaining = (1.0 - spec.efficiency) ** ratio if ratio is not None else 0.0
    holds = cake_liquid_of(sum(solid.values()), cake_liquid)
    kept = min(remaining * unwashed, holds)
    total = sum(wash.values())
    if holds - kept > total * (1 + 1e-12) + 1e-12:
        raise CrystallizationError(
            f"the washed cake holds {holds:.6g} kg/h of liquid, its liquor and the wash bring "
            f"{kept + total:.6g} kg/h"
        )
    of_liquor = kept / unwashed if unwashed > 0 else 0.0
    of_wash = min((holds - kept) / total, 1.0) if total > 0 else 0.0
    names = list(dict.fromkeys([*cake, *wash]))
    washed = {
        n: solid.get(n, 0.0) + liquor.get(n, 0.0) * of_liquor + wash.get(n, 0.0) * of_wash
        for n in names
    }
    filtrate = {
        n: liquor.get(n, 0.0) * (1 - of_liquor) + wash.get(n, 0.0) * (1 - of_wash)
        for n in names
        if n not in solids
    }
    summary = {
        "wash_kg_h": fed,
        "unwashed_liquor_kg_h": unwashed,
        "wash_ratio": ratio,
        "efficiency": spec.efficiency,
        "remaining_fraction": remaining,
        "cake_liquid_kg_h": holds,
        "liquor_kept_kg_h": kept,
        "wash_kept_kg_h": holds - kept,
        "dissolved_kg_h": dissolved,
        "solubility_kg_per_kg_wash": solubility,
    }
    return washed, filtrate, summary


def _separate(slurry: Slurry, separation: Any) -> tuple[Slurry, Slurry]:
    mass = {"solute": slurry.solute, "solvent": slurry.solvent, "crystal": slurry.crystal}
    mass |= {f"spectator:{n}": v for n, v in slurry.spectators.items()}
    cake, filtrate = separate_solids(
        mass, {"crystal"}, separation.solid_recovery, separation.cake_liquid
    )

    def rebuilt(part: dict[str, float]) -> Slurry:
        return Slurry(
            part["solute"],
            part["solvent"],
            part["crystal"],
            {n: part[f"spectator:{n}"] for n in slurry.spectators},
        )

    return rebuilt(cake), rebuilt(filtrate)


def _species(slurry: Slurry, form: CrystalForm, minus: Slurry | None = None) -> dict[str, float]:
    """kg/h of each component (the anhydrous solute and the solvent, dissolved or in the
    crystals, and each spectator) of *slurry*, less those of *minus* when given."""
    a = form.solute_fraction
    found = {
        "solute": slurry.solute + a * slurry.crystal,
        "solvent": slurry.solvent + (1.0 - a) * slurry.crystal,
    } | dict(slurry.spectators)
    if minus is not None:
        for name, value in _species(minus, form).items():
            found[name] = found.get(name, 0.0) - value
    return found


def _without_way_out(
    feed: Slurry,
    returned: Slurry,
    stage: Stage,
    cake: Slurry,
    growth: dict[str, float],
    marks: dict[str, float],
    form: CrystalForm,
    run: Callable[[Slurry], tuple[Stage, Slurry]],
) -> list[str]:
    """With the whole filtrate returned: the components of the feed that grow steadily and whose
    outflow does not grow with them (see STALL_WINDOW); none when the loop may still converge.
    *growth* is each component's growth per pass, *marks* the one a window earlier, *run* one
    pass of the train (the stage and the cake) on a combined feed."""
    floor = RECYCLE_TOLERANCE * max(feed.total, 1e-9)
    steady = [
        n for n, g in growth.items() if g > floor and g >= STALL_RATIO * marks.get(n, math.inf)
    ]
    if not steady:
        return []
    # only the steady growth is carried on: a growth that is dying away (the solvent settling
    # while the solute builds up toward saturation) is not
    grown = {n: growth[n] for n in steady}
    step = Slurry(grown.pop("solute", 0.0), grown.pop("solvent", 0.0), spectators=grown).scaled(
        STALL_PROJECTION
    )
    try:
        ahead, ahead_cake = run(feed + returned + step)
    except CrystallizationError:
        return []  # not a state the loop reaches by growing steadily: no verdict
    now = _species(cake + Slurry(solvent=stage.vapour), form)
    later = _species(ahead_cake + Slurry(solvent=ahead.vapour), form)
    return [
        n
        for n in steady
        if later.get(n, 0.0) - now.get(n, 0.0) <= STALL_RESPONSE * STALL_PROJECTION * growth[n]
    ]


@dataclass
class TrainResult:
    """The solved train: its streams (kg/h), yields, balances and energy."""

    streams: dict[str, Slurry]
    form: CrystalForm
    basis: str
    #: kg/kg of free solvent: the declared solubility, or with spectators the mother liquor's
    #: at the solution (per kg of solvent, salting out applied).
    solubility: float | None
    temperature: float | None
    crystals_formed: float
    equilibrium_crystals: float | None
    undersaturated: bool
    iterations: int
    loop_residual: float
    #: Anhydrous solute in the cake's crystals over the solute in the fresh feed.
    recovery: float | None
    #: The same with the solute dissolved in the cake's liquid (a dried product).
    product_recovery: float | None
    balances: dict[str, Any] = field(default_factory=dict)
    energy: dict[str, Any] | None = None
    notes: list[str] = field(default_factory=list)
    #: With spectator solutes: the mother liquor's solubility basis, the declared value and
    #: its value at the solution in that basis (``solubility`` above is then the mother
    #: liquor's per kg of free solvent), the salting-out factor and the spectators' molality
    #: (ADR 0056); None for one solute in one solvent.
    liquor: dict[str, Any] | None = None
    #: One solubility point carried to the crystallizer's temperature (ADR 0076): from where,
    #: the value there, the heat of solution; None without a transfer.
    transfer: dict[str, Any] | None = None
    #: A solvent mixture (ADR 0091): the antisolvent's composition, consumption per kg of
    #: product and where it leaves; None without a solubility table.
    antisolvent: dict[str, Any] | None = None

    def entry(self) -> dict[str, Any]:
        found = {
            "basis": self.basis,
            "temperature_K": self.temperature,
            "solubility_kg_per_kg_solvent": self.solubility,
            "hydrate_solvent_per_crystal": self.form.hydrate,
            "crystal_solute_mass_fraction": self.form.solute_fraction,
            "crystals_formed_kg_h": self.crystals_formed,
            "equilibrium_crystals_kg_h": self.equilibrium_crystals,
            "undersaturated": self.undersaturated,
            "recovery": self.recovery,
            "product_recovery": self.product_recovery,
            "iterations": self.iterations,
            "loop_residual_kg_h": self.loop_residual,
            "streams": {k: v.entry() for k, v in self.streams.items()},
            "balances": self.balances,
            "energy": self.energy,
            "notes": self.notes,
        }
        if self.liquor is not None:
            found["mother_liquor"] = self.liquor
        if self.transfer is not None:
            found["solubility_transfer"] = self.transfer
        if self.antisolvent is not None:
            found["antisolvent"] = self.antisolvent
        return found


def solve_train(
    feed: Slurry,
    form: CrystalForm,
    *,
    solubility: float | None = None,
    imposed_yield: float | None = None,
    evaporation: Any = None,
    separation: Any = None,
    recycle: float = 0.0,
    temperature: float | None = None,
    energy: Any = None,
    feed_temperature: float | None = None,
    liquor: Liquor | None = None,
) -> TrainResult:
    """The whole train for the fresh *feed*; see the module docstring. *recycle* is the
    fraction of the filtrate returned to the feed (needs *separation*); *liquor* describes the
    feed's spectator solutes (needed when it has any)."""
    if feed.spectators and liquor is None:
        raise CrystallizationError("spectator solutes need their liquor data (Liquor)")
    if recycle and separation is None:
        raise CrystallizationError("a recycle needs a filter or centrifuge (separation)")
    tolerance = RECYCLE_TOLERANCE * max(feed.total, 1e-9)
    returned = Slurry()
    stage: Stage | None = None
    cake = filtrate = Slurry()
    residual = 0.0
    iterations = 0
    # recycle of the whole filtrate: each component's growth per pass a STALL_WINDOW earlier
    marks: dict[str, float] | None = None
    previous = returned

    def run(combined: Slurry) -> tuple[Stage, Slurry]:
        """One pass on *combined* (fresh feed and recycle): the stage and the cake."""
        found = crystallize(
            combined,
            form,
            solubility=solubility,
            imposed_yield=imposed_yield,
            evaporation=evaporation,
            liquor=liquor,
        )
        return found, _separate(found.slurry, separation)[0]

    for iterations in range(1, MAX_ITERATIONS + 1):
        stage = crystallize(
            feed + returned,
            form,
            solubility=solubility,
            imposed_yield=imposed_yield,
            evaporation=evaporation,
            liquor=liquor,
        )
        if separation is None:
            break
        cake, filtrate = _separate(stage.slurry, separation)
        new = filtrate.scaled(recycle)
        residual = new.distance(returned)
        previous, returned = returned, new
        if residual <= tolerance or not recycle:
            break
        if recycle >= 1.0 and iterations % STALL_WINDOW == 0:
            growth = _species(returned, form, minus=previous)
            trapped = (
                _without_way_out(feed, returned, stage, cake, growth, marks, form, run)
                if marks is not None
                else []
            )
            if trapped:
                rates = ", ".join(f"{n} {growth[n]:.3g}" for n in trapped)
                raise CrystallizationError(
                    f"the recycle grows without bound ({returned.total:.6g} kg/h after "
                    f"{iterations} passes, growing by about {rates} kg/h per pass): with the "
                    "whole filtrate returned (fraction 1) and no purge, the "
                    f"{' and '.join(trapped)} of the feed cannot leave the loop as fast as "
                    f"{'it is' if len(trapped) == 1 else 'they are'} fed: what is evaporated, "
                    "carried by the crystals or held in the cake's liquid does not grow as "
                    f"{'it accumulates' if len(trapped) == 1 else 'they accumulate'}"
                )
            marks = growth
    else:
        raise CrystallizationError(
            f"the recycle did not converge in {MAX_ITERATIONS} iterations "
            f"(last change {residual:.3g} kg/h)"
        )
    assert stage is not None
    vapour = Slurry(solvent=stage.vapour)
    streams: dict[str, Slurry] = {"feed": feed}
    if separation is not None:
        # the loop's last pass: recycle, crystallizer feed and slurry agree to the tolerance
        purge = filtrate.scaled(1.0 - recycle)
        streams |= {
            "recycle": filtrate.scaled(recycle),
            # the fresh feed with the recycle, before evaporation
            "combined_feed": feed + filtrate.scaled(recycle),
            "vapour": vapour,
            "slurry": stage.slurry,
            "cake": cake,
            "filtrate": filtrate,
            "mother_liquor": purge,
        }
        outlets = {"vapour": vapour, "cake": cake, "mother_liquor": purge}
    else:
        streams |= {"vapour": vapour, "slurry": stage.slurry}
        outlets = {"vapour": vapour, "slurry": stage.slurry}
    a = form.solute_fraction
    fed = feed.solute + a * feed.crystal
    leaving = sum(s.crystal for s in outlets.values())
    result = TrainResult(
        streams=streams,
        form=form,
        basis="solubility" if imposed_yield is None else "yield",
        solubility=solubility,
        temperature=temperature,
        crystals_formed=leaving - feed.crystal,
        equilibrium_crystals=stage.equilibrium_crystal,
        undersaturated=stage.undersaturated,
        iterations=iterations,
        loop_residual=residual,
        recovery=(a * cake.crystal / fed if fed > 0 else None) if separation else None,
        product_recovery=(
            ((a * cake.crystal + cake.solute) / fed if fed > 0 else None) if separation else None
        ),
    )
    if stage.undersaturated:
        result.notes.append(
            "undersaturated at the crystallizer's temperature: no crystals form (basis: solubility)"
        )
    if (
        imposed_yield is not None
        and stage.equilibrium_crystal is not None
        and stage.slurry.crystal > stage.equilibrium_crystal * (1 + 1e-6) + 1e-9
    ):
        result.notes.append(
            f"the imposed yield gives {stage.slurry.crystal:.6g} kg/h of crystals, more than the "
            f"{stage.equilibrium_crystal:.6g} kg/h at equilibrium: the liquor would be below its "
            "solubility"
        )
    result.balances = train_balances(feed, outlets, form, liquor)
    if feed.spectators and liquor is not None:
        ml = stage.slurry
        free = ml.solvent
        # the report's solubility_kg_per_kg_solvent: the mother liquor's at the solution, per kg
        # of free solvent (the declared value may be per kg of liquor, or before salting out)
        per_solvent = stage.solubility
        dissolved = liquor.dissolved(ml.spectators)
        if per_solvent is not None and liquor.basis == "liquor":
            others = sum(dissolved.values())
            per_solvent = per_solvent * (free + others) / free if free > 0 else None
        result.solubility = per_solvent
        mother = ml.solute + ml.solvent + sum(dissolved.values())
        result.liquor = {
            "spectators": sorted(feed.spectators),
            "solubility_basis": "kg/kg_liquor" if liquor.basis == "liquor" else "kg/kg_solvent",
            "declared_solubility": solubility,
            "solubility": stage.solubility,
            "salting_out_factor": (
                stage.solubility / solubility
                if liquor.salting_out and solubility and stage.solubility is not None
                else None
            ),
            "molality_mol_per_kg_solvent": liquor.molality(ml.spectators, free),
            "solute_mass_fraction": ml.solute / mother if mother > 0 else None,
        }
        if liquor.second_liquid:  # ADR 0076: an oil apart from the mother liquor
            result.liquor["second_liquid"] = list(liquor.second_liquid)
        if liquor.measured:
            result.liquor["composition"] = liquor_check(liquor, dissolved, mother)
    if energy is not None:
        result.energy = energy_balance(
            feed, stage.vapour, result.crystals_formed, energy, temperature, feed_temperature
        )
    return result


def liquor_check(liquor: Liquor, dissolved: dict[str, float], mother: float) -> dict[str, Any]:
    """The solved mother liquor (*dissolved* spectators, kg/h, in *mother* kg/h of it) against
    the liquor the solubility was measured in (ADR 0076): each spectator's mass fraction, the
    declared one and the relative difference, and those beyond the tolerance (``outside``)."""
    found: dict[str, Any] = {"tolerance": liquor.tolerance, "mass_fraction": {}, "outside": []}
    for name, declared in liquor.measured.items():
        solved = dissolved.get(name, 0.0) / mother if mother > 0 else 0.0
        difference = (solved - declared) / declared if declared > 0 else None
        found["mass_fraction"][name] = {
            "declared": declared,
            "solved": solved,
            "relative_difference": difference,
        }
        if (abs(difference) if difference is not None else solved) > liquor.tolerance:
            found["outside"].append(name)
    return found


def train_balances(
    feed: Slurry, outlets: dict[str, Slurry], form: CrystalForm, liquor: Liquor | None = None
) -> dict[str, Any]:
    """Mass, anhydrous solute, total solvent (with the hydrate's), each spectator and elements,
    fresh feed against the outlets, as (in, out, residual) in kg/h (elements: kmol/h)."""
    a = form.solute_fraction

    def triple(x: float, y: float) -> dict[str, float]:
        return {"in": x, "out": y, "residual": y - x}

    out = list(outlets.values())

    def elements(s: Slurry) -> dict[str, float]:
        found: dict[str, float] = {}
        for role, kg, mw in (
            ("solute", s.solute, form.solute_molar_mass),
            ("solvent", s.solvent, form.solvent_molar_mass),
            ("crystal", s.crystal, form.crystal_molar_mass),
        ):
            for element, n in form.atoms[role].items():
                found[element] = found.get(element, 0.0) + kg / mw * n
        if liquor is not None:
            for name, kg in s.spectators.items():
                for element, n in liquor.atoms.get(name, {}).items():
                    found[element] = found.get(element, 0.0) + kg / liquor.molar_mass[name] * n
        return found

    e_in = elements(feed)
    e_out: dict[str, float] = {}
    for s in out:
        for k, v in elements(s).items():
            e_out[k] = e_out.get(k, 0.0) + v
    found = {
        "mass": triple(feed.total, sum(s.total for s in out)),
        "solute": triple(
            feed.solute + a * feed.crystal, sum(s.solute + a * s.crystal for s in out)
        ),
        "solvent": triple(
            feed.solvent + (1 - a) * feed.crystal,
            sum(s.solvent + (1 - a) * s.crystal for s in out),
        ),
        "elements_kmol_h": {
            e: triple(e_in.get(e, 0.0), e_out.get(e, 0.0)) for e in sorted({*e_in, *e_out})
        },
    }
    if feed.spectators:
        found["spectators"] = {
            n: triple(v, sum(s.spectators.get(n, 0.0) for s in out))
            for n, v in sorted(feed.spectators.items())
        }
    return found


def energy_balance(
    feed: Slurry,
    evaporated: float,
    crystals: float,
    data: Any,
    temperature: float | None,
    feed_temperature: float | None,
) -> dict[str, Any]:
    """The lumped duty (kW, positive added): every term, or what is missing."""
    missing = []
    t_feed = data.feed_temperature or feed_temperature
    if temperature is None:
        missing.append("the crystallizer's temperature")
    if t_feed is None:
        missing.append("the feed temperature (energy.feed_temperature or the inlet's)")
    if evaporated > 0 and data.latent_heat is None:
        missing.append("energy.latent_heat (solvent is evaporated)")
    if missing:
        return {"duty_kW": None, "missing": missing}
    assert temperature is not None and t_feed is not None
    sensible = feed.total * data.heat_capacity * (temperature - t_feed)  # kJ/h
    crystallization = crystals * data.heat_of_crystallization
    evaporation = evaporated * (data.latent_heat or 0.0)
    total = sensible + crystallization + evaporation
    return {
        "duty_kW": total / 3600.0,
        "duty_kJ_h": total,
        "sensible_kJ_h": sensible,
        "crystallization_kJ_h": crystallization,
        "evaporation_kJ_h": evaporation,
        "feed_temperature_K": t_feed,
        "temperature_K": temperature,
        "missing": [],
        "basis": "lumped over the train: constant heat capacity of the feed solution, heat of "
        "crystallization at the crystallizer's temperature, latent heat of the solvent; every "
        "outlet at the crystallizer's temperature; heats of dilution and the vapour's sensible "
        "heat not included",
    }


# -- the flowsheet: a block or step with crystallizer: or solid_separation: ---------------------


def _inlet_mass(process: Any, inlet: Any, case: str) -> dict[str, float]:
    from chemeascode.domains.process.model import stream_flows

    flows = stream_flows(process, inlet, case)
    if flows.components is None:
        raise CrystallizationError(
            f"inlet {inlet.id}: no flow per component ({', '.join(flows.missing)})"
        )
    return flows.components


def _temperature_of(process: Any, stream: Any, case: str) -> float | None:
    from chemeascode.foundation.units import to_kelvin

    state = stream.state.get(case)
    q = getattr(state, "temperature", None)
    if q is None:
        return None
    return to_kelvin(q.value, q.unit or process.flowsheet.units.temperature)


def _inlets(inlet: Any) -> list[Any]:
    return list(inlet) if isinstance(inlet, list | tuple) else [inlet]


def node_feed(process: Any, spec: Any, inlet: Any, case: str) -> Slurry:
    """The crystallizer's fresh feed from its inlet stream (or streams, taken together);
    Unsupported for a component other than its solute, solvent, crystal and spectators."""
    feed = Slurry()
    for stream in _inlets(inlet):
        mass = _inlet_mass(process, stream, case)
        known = {spec.solute, spec.solvent, spec.crystal, *spec.spectators}
        others = sorted(n for n, v in mass.items() if v and n not in known)
        if others:
            raise Unsupported(
                f"inlet {stream.id} holds {', '.join(others)}: the crystallizer models one "
                f"solute ({spec.solute}) in one solvent ({spec.solvent}); impurities and several "
                "solutes are not modelled unless declared as spectators: (dissolved, carried "
                "unchanged, with a solubility measured in that liquor or a salting_out:)"
            )
        feed = feed + Slurry(
            mass.get(spec.solute, 0.0),
            mass.get(spec.solvent, 0.0),
            mass.get(spec.crystal, 0.0),
            {n: mass.get(n, 0.0) for n in spec.spectators},
        )
    return feed


def _molar_mass(component: Any) -> float | None:
    from chemeascode.domains.chemistry.formulas import molar_mass

    if component.molar_mass:
        return component.molar_mass
    return molar_mass(component.formula) if component.formula else None


def liquor_of(process: Any, spec: Any) -> Liquor | None:
    """The crystallizer's :class:`Liquor` (None without spectators); CrystallizationError when a
    spectator is not a component or has no molar mass."""
    if not spec.spectators:
        return None
    comps = process.components()
    lacking = [n for n in spec.spectators if n not in comps]
    if lacking:
        raise CrystallizationError("spectators not in materials.yaml: " + ", ".join(lacking))
    masses = {n: _molar_mass(comps[n]) for n in spec.spectators}
    if unknown := [n for n, m in masses.items() if not m]:
        raise CrystallizationError(
            "no molar mass (molar_mass or formula) of the spectators " + ", ".join(unknown)
        )
    sol = spec.solubility
    per_liquor = (
        sol is not None and sol.measured_in == "mother_liquor" and sol.unit != "kg/kg_solvent"
    ) or (sol is not None and sol.table is not None)  # ADR 0091: per kg of the solvent mixture
    salting = sol.salting_out if sol is not None else None
    factor = 1.0 / math.log(10.0) if salting is not None and salting.log == "ln" else 1.0
    measured = sol.liquor if sol is not None else None
    return Liquor(
        molar_mass={n: m for n, m in masses.items() if m},
        atoms={n: dict(parse_formula(comps[n].formula) or {}) for n in spec.spectators},
        basis="liquor" if per_liquor else "solvent",
        salting_out={n: k * factor for n, k in (salting.coefficients if salting else {}).items()},
        second_liquid=tuple(spec.second_liquid.components) if spec.second_liquid else (),
        measured=dict(measured.mass_fraction) if measured is not None else {},
        tolerance=measured.tolerance if measured is not None else 0.0,
        antisolvent=sol.table.antisolvent if sol is not None and sol.table is not None else None,
    )


def dissolved_spectators(spec: Any) -> list[str]:
    """The crystallizer's spectators in its mother liquor: all but the second liquid's (ADR
    0076)."""
    oil = set(spec.second_liquid.components) if spec.second_liquid is not None else set()
    return [n for n in spec.spectators if n not in oil]


def pure_solvent_only(spec: Any) -> bool:
    """Whether the crystallizer's solubility is a pure-solvent value although its mother liquor
    holds spectators (refused: no silent pure-solvent value in a mixed liquor); a second
    liquid's spectators are not in it."""
    sol = spec.solubility
    return bool(
        dissolved_spectators(spec)
        and sol is not None
        and sol.measured_in == "pure_solvent"
        and sol.salting_out is None
        and sol.table is None
    )


def _feed_temperature(process: Any, inlets: list[Any], case: str) -> float | None:
    """K: the one inlet's temperature, or the mass-weighted mean of several (None when one is
    not known)."""
    if len(inlets) == 1:
        return _temperature_of(process, inlets[0], case)
    weighted = total = 0.0
    for stream in inlets:
        t = _temperature_of(process, stream, case)
        if t is None:
            return None
        kg = sum(_inlet_mass(process, stream, case).values())
        weighted += kg * t
        total += kg
    return weighted / total if total > 0 else None


def form_of(process: Any, spec: Any) -> CrystalForm:
    comps = process.components()
    lacking = [n for n in (spec.solute, spec.solvent, spec.crystal) if n not in comps]
    if lacking:
        raise CrystallizationError("components not in materials.yaml: " + ", ".join(lacking))
    return crystal_form(*(comps[n].formula for n in (spec.solute, spec.solvent, spec.crystal)))


def solve_node(process: Any, node: Any, inlet: Any, case: str) -> tuple[TrainResult, dict]:
    """The train of crystallizer *node* fed by stream *inlet* (or a list of streams, taken
    together) in *case*, and what its solution depends on besides the inlets (for the outlets'
    fingerprints)."""
    spec = node.crystallizer
    form = form_of(process, spec)
    inlets = _inlets(inlet)
    feed = node_feed(process, spec, inlets, case)
    liquor = liquor_of(process, spec)
    held = [n for n in dissolved_spectators(spec) if feed.spectators.get(n)]
    if held and pure_solvent_only(spec):
        raise Unsupported(
            f"the solubility of {spec.solute} is the pure solvent's, the liquor holds "
            + ", ".join(held)
            + ": no pure-solvent value in a mixed liquor (give data measured_in: mother_liquor "
            "or salting_out: coefficients)"
        )
    masses = (form.solute_molar_mass, form.solvent_molar_mass)
    table = spec.solubility.table if spec.solubility is not None else None
    if table is not None and liquor is not None:  # ADR 0091: a solvent mixture
        sol, temperature = spec.solubility, spec.temperature
        _bracket(table.temperatures, temperature, "crystallizer's temperature", " K")
        liquor = replace(
            liquor,
            composition=lambda w: table_solubility(sol, temperature, w, form.solute_molar_mass),
        )
    solubility = (
        solubility_at(spec.solubility, spec.temperature, masses)
        if spec.solubility is not None and table is None
        else None
    )
    imposed = spec.yield_.value if spec.basis == "yield" and spec.yield_ else None
    result = solve_train(
        feed,
        form,
        solubility=solubility,
        imposed_yield=imposed,
        evaporation=spec.evaporation,
        separation=spec.separation,
        recycle=spec.recycle.fraction if spec.recycle is not None else 0.0,
        temperature=spec.temperature,
        energy=spec.energy,
        feed_temperature=_feed_temperature(process, inlets, case),
        liquor=liquor,
    )
    if spec.solubility is not None and spec.solubility.transfer is not None:
        result.transfer = transfer_entry(spec.solubility, spec.temperature, solubility)
    if table is not None:
        result.antisolvent = antisolvent_entry(spec, result)
    formulas = {n: process.components()[n].formula for n in (spec.solute, spec.solvent)}
    formulas[spec.crystal] = process.components()[spec.crystal].formula
    for name in spec.spectators:  # none for one solute in one solvent: the fingerprint stays
        formulas[name] = process.components()[name].formula
    return result, {"crystallizer": spec.model_dump(mode="json"), "formulas": formulas}


def transfer_entry(spec: Any, temperature: float | None, value: float | None) -> dict[str, Any]:
    """A solubility point's transfer (ADR 0076) as the report gives it."""
    ((t0, v0),) = spec.points
    transfer = spec.transfer
    return {
        "from_temperature_K": t0,
        "temperature_K": temperature,
        "declared": v0,
        "unit": spec.unit,
        "kg_per_kg_solvent": value,
        "heat_of_solution_kJ_kmol": transfer.heat_of_solution,
        "provenance": transfer.provenance,
        "source": transfer.source,
        "basis": "van 't Hoff: an ideal solution's solubility at a constant heat of solution, "
        "ln(x / x0) = -(dH_sol / R) (1 / T - 1 / T0) on the solute's mole fraction; not "
        "measured at the operating conditions",
    }


def antisolvent_entry(spec: Any, result: TrainResult) -> dict[str, Any]:
    """A solvent mixture's antisolvent (ADR 0091) as the report gives it: its solute-free mass
    fraction in the mother liquor, how the solubility was read from the table, the antisolvent
    fed per kg of product (the cake's crystals, else the slurry's) and the kg/h leaving by each
    outlet role (to the still or solvent recovery downstream)."""
    sol = spec.solubility
    table = sol.table
    name = table.antisolvent
    liquor = result.streams["slurry"]
    anti = liquor.spectators.get(name, 0.0)
    mixture = liquor.solvent + anti
    product = result.streams.get("cake", liquor)
    fed = result.streams["feed"].spectators.get(name, 0.0)
    roles = [r for r in ("mother_liquor", "cake", "slurry") if r in spec.outlets]
    found: dict[str, Any] = {
        "component": name,
        "mass_fraction_solute_free": anti / mixture if mixture > 0 else None,
        "table": {
            "temperature_K": [table.temperatures[0], table.temperatures[-1]],
            "mass_fraction": [table.fractions[0], table.fractions[-1]],
            "unit": sol.unit,
        },
        "interpolation": "jouyban-acree" if table.jouyban_acree is not None else "bilinear",
        "fed_kg_h": fed,
        "product_crystals_kg_h": product.crystal,
        "per_kg_product": fed / product.crystal if product.crystal > 0 else None,
        "leaves_kg_h": {r: result.streams[r].spectators.get(name, 0.0) for r in roles},
    }
    if table.jouyban_acree is not None:
        found["jouyban_acree"] = {
            "constants_K": list(table.jouyban_acree.constants),
            "provenance": table.jouyban_acree.provenance,
            "source": table.jouyban_acree.source,
            "max_relative_deviation_from_table": jouyban_deviation(table),
        }
    return found


def node_outlets(spec: Any, result: TrainResult) -> dict[str, dict[str, float]]:
    """Outlet port -> kg/h by component (solute, solvent, crystal ids)."""
    found = {}
    for role, port in spec.outlets.items():
        s = result.streams[role]
        found[port] = {spec.solute: s.solute, spec.solvent: s.solvent, spec.crystal: s.crystal}
        found[port] |= {n: s.spectators.get(n, 0.0) for n in spec.spectators}
        if role == "vapour":
            found[port] = {spec.solvent: s.solvent}
    return found


def outlet_shape(spec: Any, role: str, result: TrainResult) -> dict[str, float]:
    """A composition for an outlet without flow (a vapour of nothing, a purge of nothing)."""
    if role == "vapour":
        return {spec.solvent: 1.0}
    source = result.streams.get("filtrate") or result.streams["slurry"]
    if role in ("cake",):
        return {spec.crystal: 1.0}
    liquid = source.liquid or 1.0
    shape = {spec.solute: source.solute / liquid, spec.solvent: source.solvent / liquid}
    return shape | {n: source.spectators.get(n, 0.0) / liquid for n in spec.spectators}


def separate_node(
    process: Any, node: Any, inlet: Any, case: str
) -> tuple[dict[str, dict[str, float]], dict]:
    """Outlet port -> kg/h by component of filter or centrifuge *node* (``solid_separation:``)
    fed by *inlet* (with a ``wash:``, the slurry's and the wash's streams); CrystallizationError
    when the slurry holds no solid component."""
    ports, extra, _ = filter_node(process, node, inlet, case)
    return ports, extra


def _wash_solubility(process: Any, dissolution: Any, wash: dict[str, float]) -> float:
    """kg of the dissolving solute per kg of the wash liquid (:class:`~.schema.WashDissolution`)
    at the wash's temperature; a transfer takes the wash liquid's mean molar mass."""
    comps = process.components()
    lacking = [n for n in (dissolution.crystal, dissolution.solute) if n not in comps]
    if lacking:
        raise CrystallizationError("components not in materials.yaml: " + ", ".join(lacking))
    crystal, solute = (comps[n] for n in (dissolution.crystal, dissolution.solute))
    if not crystal.formula or parse_formula(crystal.formula) != parse_formula(solute.formula):
        raise Unsupported(
            f"the wash dissolves {dissolution.crystal} into {dissolution.solute}: the same "
            "formula is needed (an anhydrous crystal; a hydrate's water is not modelled)"
        )
    masses = None
    if dissolution.solubility.transfer is not None:
        liquid = {n: v for n, v in wash.items() if v and n != dissolution.solute}
        moles = [v / (_molar_mass(comps[n]) or math.nan) for n, v in liquid.items() if n in comps]
        solvent = sum(liquid.values()) / sum(moles) if moles and sum(moles) > 0 else math.nan
        if math.isnan(solvent) or not _molar_mass(solute):
            raise CrystallizationError(
                "a solubility transfer in the wash needs the molar masses of the solute and of "
                "the wash liquid's components"
            )
        masses = (_molar_mass(solute) or 0.0, solvent)
    return solubility_at(dissolution.solubility, dissolution.temperature, masses)


def filter_node(
    process: Any, node: Any, inlet: Any, case: str
) -> tuple[dict[str, dict[str, float]], dict, dict[str, Any] | None]:
    """:func:`separate_node`, and what a ``wash:`` did (:func:`wash_cake`, with the mother
    liquor's own ``filtrate`` and the ``unwashed_cake`` it was filtered from; None without a
    wash)."""
    from chemeascode.domains.process.solids import solid_components

    spec = node.solid_separation
    washing = spec.wash
    streams = _inlets(inlet)
    washes = [
        s
        for s in streams
        if washing is not None
        and (end := process.ends(s)[1]) is not None
        and end.port == washing.port
    ]
    feeds = [s for s in streams if s not in washes]
    if len(feeds) != 1 or (washing is not None and len(washes) != 1):
        raise CrystallizationError(
            "a filter takes one slurry"
            + (f" and one wash (port {washing.port})" if washing is not None else "")
            + f": {len(feeds)} slurry and {len(washes)} wash streams"
        )
    (feed,) = feeds
    mass = _inlet_mass(process, feed, case)
    solids = solid_components(process)
    if not any(v for n, v in mass.items() if n in solids):
        raise CrystallizationError(
            f"inlet {feed.id} holds no solid component (phase: solid in materials.yaml)"
        )
    cake, filtrate = separate_solids(
        mass, solids, spec.solid_recovery, spec.cake_liquid, spec.second_liquid
    )
    ports = {spec.outlets["cake"]: cake, spec.outlets["filtrate"]: filtrate}
    extra = {"solid_separation": spec.model_dump(mode="json"), "solids": sorted(solids)}
    if washing is None:
        return ports, extra, None
    wash = _inlet_mass(process, washes[0], case)
    dissolution = washing.dissolution
    solubility = _wash_solubility(process, dissolution, wash) if dissolution else None
    washed, filtered, summary = wash_cake(
        cake, wash, solids, washing, washing.cake_liquid or spec.cake_liquid, solubility
    )
    summary["unwashed_cake"] = cake
    summary["filtrate"] = filtrate
    summary["wash_filtrate"] = filtered
    if dissolution is not None and dissolution.solubility.transfer is not None:
        summary["solubility_transfer"] = transfer_entry(
            dissolution.solubility, dissolution.temperature, solubility
        )
    ports[spec.outlets["cake"]] = washed
    if "wash_filtrate" in spec.outlets:
        ports[spec.outlets["wash_filtrate"]] = filtered
    else:
        names = list(dict.fromkeys([*filtrate, *filtered]))
        ports[spec.outlets["filtrate"]] = {
            n: filtrate.get(n, 0.0) + filtered.get(n, 0.0) for n in names
        }
    if dissolution is not None:
        extra["formulas"] = {
            n: process.components()[n].formula for n in (dissolution.crystal, dissolution.solute)
        }
    return ports, extra, summary


# -- rules (cheme validate) ---------------------------------------------------------------------


def _material_ports(node: Any, direction: str) -> list[str]:
    return [p.id for p in node.ports if p.direction == direction and p.kind == "material"]


def rules(process: Any) -> list[Finding]:
    """``cheme.process-crystallizer``, ``cheme.process-solid-separation`` and
    ``cheme.process-solid`` findings: references, ports and solubility ranges, and solid
    components in streams that are said to be one fluid phase."""
    from chemeascode.domains.process.solids import solid_components

    findings: list[Finding] = []
    fs = process.flowsheet
    doc = process.flowsheet_doc
    comps = process.components()
    solids = solid_components(process)

    def add(level: str, rule: str, message: str, loc: list[Any], ids: list[str], hint: str):
        findings.append(
            Finding(
                FLOWSHEET_FILE,
                level,  # type: ignore[arg-type]
                f"cheme.process-{rule}",
                message,
                line=_yaml_line(doc, loc),
                ids=ids,
                hint=hint,
            )
        )

    nodes = [("steps", i, n) for i, n in enumerate(fs.steps)]
    nodes += [("blocks", i, n) for i, n in enumerate(fs.blocks)]
    for key, index, node in nodes:
        spec = node.crystallizer
        loc = [key, index, "crystallizer"]
        outs = _material_ports(node, "out")
        if spec is not None:
            for name in ("solute", "solvent", "crystal"):
                cid = getattr(spec, name)
                if cid not in comps:
                    add(
                        "error",
                        "crystallizer",
                        f"{node.id}: crystallizer {name} {cid!r} is not a component",
                        [*loc, name],
                        [node.id],
                        f"declare {cid} in process/materials.yaml",
                    )
                elif (name == "crystal") != (cid in solids):
                    add(
                        "error",
                        "crystallizer",
                        f"{node.id}: crystallizer {name} {cid} "
                        + ("must be" if name == "crystal" else "must not be")
                        + " a solid component",
                        [*loc, name],
                        [node.id],
                        "phase: solid in materials.yaml marks the crystal, and only it",
                    )
            if all(getattr(spec, n) in comps for n in ("solute", "solvent", "crystal")):
                try:
                    form_of(process, spec)
                except CrystallizationError as failure:
                    add(
                        "error",
                        "crystallizer",
                        f"{node.id}: {failure}",
                        loc,
                        [node.id],
                        "give each component a formula; a hydrate's is the solute's plus n "
                        "solvent, e.g. Na2CO3(H2O)10",
                    )
            mapped = list(spec.outlets.values())
            wrong = sorted(set(mapped) - set(outs))
            unmapped = sorted(set(outs) - set(mapped))
            if wrong or unmapped or len(set(mapped)) != len(mapped):
                add(
                    "error",
                    "crystallizer",
                    f"{node.id}: crystallizer outlets must name each material outlet port once"
                    + (f"; not outlet ports: {', '.join(wrong)}" if wrong else "")
                    + (f"; not named: {', '.join(unmapped)}" if unmapped else ""),
                    [*loc, "outlets"],
                    [node.id],
                    "outlets: {cake: PORT, mother_liquor: PORT, vapour: PORT} or {slurry: PORT}",
                )
            if not _material_ports(node, "in"):
                add(
                    "error",
                    "crystallizer",
                    f"{node.id}: a crystallizer takes at least one material inlet",
                    [key, index, "ports"],
                    [node.id],
                    "give it an inlet port (its inlets are taken together, e.g. a cake and "
                    "its reslurry wash)",
                )
            for i, name in enumerate(spec.spectators):
                if name not in comps:
                    problem = "is not a component"
                elif name in solids:
                    problem = "is a solid component (a spectator stays dissolved)"
                else:
                    continue
                add(
                    "error",
                    "crystallizer",
                    f"{node.id}: crystallizer spectator {name!r} {problem}",
                    [*loc, "spectators", i],
                    [node.id],
                    "spectators are dissolved components of materials.yaml, not phase: solid",
                )
            if pure_solvent_only(spec):
                add(
                    "error",
                    "crystallizer",
                    f"{node.id}: the solubility of {spec.solute} is the pure solvent's, but the "
                    f"mother liquor holds the spectators {', '.join(dissolved_spectators(spec))}",
                    [*loc, "solubility"],
                    [node.id],
                    "give solubility data measured in that liquor (measured_in: mother_liquor) "
                    "or salting_out: {coefficients: {SPECTATOR: k}} (Setschenow, kg/mol), "
                    "each with its source",
                )
            sol = spec.solubility
            if (
                sol is not None
                and sol.points
                and sol.transfer is None
                and spec.temperature is not None
            ):
                low, high = sol.points[0][0], sol.points[-1][0]
                if not low <= spec.temperature <= high:
                    add(
                        "error",
                        "crystallizer",
                        f"{node.id}: temperature {spec.temperature:g} K is outside the "
                        f"solubility data ({low:g}-{high:g} K)",
                        [*loc, "temperature"],
                        [node.id],
                        "add solubility points that bracket the temperature: no extrapolation "
                        "(one point may be carried there by a stated transfer:)",
                    )
            table = sol.table if sol is not None else None
            if table is not None and spec.temperature is not None:  # ADR 0091
                low, high = table.temperatures[0], table.temperatures[-1]
                if not low <= spec.temperature <= high:
                    add(
                        "error",
                        "crystallizer",
                        f"{node.id}: temperature {spec.temperature:g} K is outside the "
                        f"solubility table ({low:g}-{high:g} K)",
                        [*loc, "temperature"],
                        [node.id],
                        "give table rows that bracket the temperature: no extrapolation",
                    )
            parts = [
                (part.rstrip("_"), getattr(spec, part), [*loc, part.rstrip("_")])
                for part in (
                    "solubility",
                    "yield_",
                    "separation",
                    "recycle",
                    "energy",
                    "evaporation",
                )
            ]
            if sol is not None and sol.salting_out is not None:
                parts.append(("salting_out", sol.salting_out, [*loc, "solubility", "salting_out"]))
            for part in ("transfer", "liquor"):
                if sol is not None and getattr(sol, part) is not None:
                    parts.append((part, getattr(sol, part), [*loc, "solubility", part]))
            if table is not None and table.jouyban_acree is not None:
                where = [*loc, "solubility", "table", "jouyban_acree"]
                parts.append(("jouyban_acree", table.jouyban_acree, where))
            if spec.second_liquid is not None:
                parts.append(("second_liquid", spec.second_liquid, [*loc, "second_liquid"]))
            for what, value, where in parts:
                if value is not None and value.provenance == "given" and not value.source.strip():
                    add(
                        "warning",
                        "crystallizer",
                        f"{node.id}: crystallizer {what} is given without a source",
                        where,
                        [node.id],
                        "give the source (handbook table, paper, vendor test)",
                    )
        sep = node.solid_separation
        if sep is not None:
            mapped = list(sep.outlets.values())
            if sorted(mapped) != sorted(outs) or len(set(mapped)) != len(sep.outlets):
                add(
                    "error",
                    "solid-separation",
                    f"{node.id}: solid_separation outlets must be its "
                    + ("material outlet ports" if sep.wash else "two material outlet ports"),
                    [key, index, "solid_separation", "outlets"],
                    [node.id],
                    "outlets: {cake: PORT, filtrate: PORT}"
                    + (" (and wash_filtrate: PORT)" if sep.wash else ""),
                )
            ins = _material_ports(node, "in")
            if sep.wash is not None and (sep.wash.port not in ins or len(ins) != 2):
                add(
                    "error",
                    "solid-separation",
                    f"{node.id}: a filter with a wash takes two material inlets, the slurry and "
                    f"the wash (port {sep.wash.port})",
                    [key, index, "solid_separation", "wash", "port"],
                    [node.id],
                    "name the wash's material inlet port in wash.port",
                )
            elif sep.wash is None and len(ins) != 1:
                add(
                    "error",
                    "solid-separation",
                    f"{node.id}: a filter or centrifuge takes one material inlet",
                    [key, index, "ports"],
                    [node.id],
                    "mix the feeds in a Mixing step before it (or give a wash: its own port)",
                )
            dissolution = sep.wash.dissolution if sep.wash is not None else None
            named = [*(sep.second_liquid.components if sep.second_liquid else [])]
            for name in named:
                if name not in comps or name in solids:
                    add(
                        "error",
                        "solid-separation",
                        f"{node.id}: second_liquid component {name!r} is not a liquid component",
                        [key, index, "solid_separation", "second_liquid"],
                        [node.id],
                        "list components of materials.yaml that are not phase: solid",
                    )
            if dissolution is not None:
                for name, solid in ((dissolution.crystal, True), (dissolution.solute, False)):
                    if name not in comps or (name in solids) != solid:
                        add(
                            "error",
                            "solid-separation",
                            f"{node.id}: wash dissolution {name!r} must be a "
                            + ("solid" if solid else "dissolved")
                            + " component",
                            [key, index, "solid_separation", "wash", "dissolution"],
                            [node.id],
                            "crystal: the phase: solid component, solute: the one it dissolves "
                            "as (the same formula)",
                        )
            parts = [("solid_separation", sep, [key, index, "solid_separation"])]
            for what, value, where in (
                ("wash", sep.wash, ["wash"]),
                ("wash dissolution", dissolution, ["wash", "dissolution"]),
                (
                    "wash solubility",
                    dissolution.solubility if dissolution else None,
                    ["wash", "dissolution", "solubility"],
                ),
                ("second_liquid", sep.second_liquid, ["second_liquid"]),
            ):
                if value is not None:
                    parts.append((what, value, [key, index, "solid_separation", *where]))
            for what, value, where in parts:
                if value.provenance == "given" and not value.source.strip():
                    add(
                        "warning",
                        "solid-separation",
                        f"{node.id}: {what} is given without a source",
                        where,
                        [node.id],
                        "give the source of the recovery and cake liquid (vendor or pilot test)"
                        if what == "solid_separation"
                        else "give the source (vendor or pilot test, handbook, paper)",
                    )
    for i, stream in enumerate(fs.streams):
        for case, state in stream.state.items():
            phase, comp = state.phase, state.composition
            if phase is None or comp is None or phase.value != "vapor":
                continue
            held = sorted(n for n, v in comp.values.items() if v and n in solids)
            if held:
                add(
                    "error",
                    "solid",
                    f"stream {stream.id} ({case}): phase vapor but it holds the solid "
                    + ", ".join(held),
                    ["streams", i, "state", case, "phase"],
                    [stream.id],
                    "remove the phase (a slurry has no single fluid phase) or the solid",
                )
    return findings


# -- the report: cheme process crystallizers ----------------------------------------------------


class UnknownCase(ValueError):
    """The case asked for is not declared in the flowsheet."""


@dataclass
class CrystallizerReport:
    root: Path
    case: str | None
    process: Any
    findings: list[Finding] = field(default_factory=list)
    units: list[dict[str, Any]] = field(default_factory=list)
    source: SourceRevision = field(default_factory=lambda: SourceRevision(None))

    @property
    def loaded(self) -> bool:
        return self.process is not None and not any(f.level == "error" for f in self.findings)

    def to_json(self) -> str:
        return json.dumps(
            {
                "case": self.case,
                "units": self.units,
                "findings": [{**asdict(f), "id": f.id} for f in self.findings],
                "source": self.source.as_dict(),
            },
            indent=2,
        )


def _slurry_entries(
    process: Any, ports: dict[str, dict[str, float]], volatiles: list[str] | None = None
) -> dict[str, Any]:
    """Outlet port -> its dry solid and liquid: the solid components and the rest, or for a
    dryer (*volatiles*) its own split, the volatiles the liquid and everything else the dry
    solid (what the cake liquid held dissolved is dried onto the crystals), so that the
    product's moisture is the dryer's."""
    from chemeascode.domains.process.solids import divide, solid_components

    if volatiles is None:
        solids = solid_components(process)
        return {port: divide(port, mass, solids).entry() for port, mass in ports.items()}
    return {
        port: divide(port, mass, {n for n in mass if n not in volatiles}).entry()
        for port, mass in ports.items()
    }


def _flowsheet_outlets(process: Any, node: Any, case: str) -> dict[str, Any]:
    """Outlet port -> its stream (the flowsheet's)."""
    found = {}
    for stream in process.flowsheet.streams:
        start, _ = process.ends(stream)
        if start is not None and start.node == node.id and stream.kind == "material":
            found[start.port] = stream
    return found


def _compare(process: Any, node: Any, case: str, ports: dict[str, dict[str, float]]) -> list[str]:
    """Where the flowsheet's given or assumed outlet values differ from the model's, beyond the
    flowsheet's tolerance (values propagate wrote are the model's and not compared)."""
    from chemeascode.domains.process.model import stream_flows
    from chemeascode.domains.process.propagate import ours

    tol = process.flowsheet.tolerance
    differ = []
    for port, stream in _flowsheet_outlets(process, node, case).items():
        state = stream.state.get(case)
        if state is None or ours(state.flow) or ours(state.composition):
            continue
        flows = stream_flows(process, stream, case)
        model = ports.get(port, {})
        if flows.total is None:
            continue
        names = set(model) | set(flows.components or {})
        pairs = [("flow", flows.total, sum(model.values()))]
        if flows.components is not None:
            pairs += [(n, flows.components.get(n, 0.0), model.get(n, 0.0)) for n in sorted(names)]
        for what, given, calc in pairs:
            if abs(given - calc) > tol.abs + tol.rel * max(abs(given), abs(calc)):
                differ.append(f"{stream.id} {what}: {given:.6g} kg/h written, {calc:.6g} model")
    return differ


def _destinations(
    process: Any, node: Any, case: str, roles: dict[str, float]
) -> dict[str, dict[str, Any]]:
    """Outlet role -> the stream that carries it and the node it goes to (``product``: true
    when that node is one of the flowsheet's products, the battery limit)."""
    streams = _flowsheet_outlets(process, node, case)
    products = {p.id for p in process.flowsheet.products}
    found = {}
    for role in roles:
        stream = streams.get(node.crystallizer.outlets[role])
        end = process.ends(stream)[1] if stream is not None else None
        found[role] = {
            "stream": stream.id if stream is not None else None,
            "to": end.node if end is not None else None,
            "product": end is not None and end.node in products,
        }
    return found


def _inlet(process: Any, node: Any) -> Any:
    """The material inlet stream of a filter (one), or a crystallizer's inlet streams (a
    list, at least one)."""
    ins = [
        s
        for s in process.flowsheet.streams
        if s.kind == "material" and (end := process.ends(s)[1]) is not None and end.node == node.id
    ]
    if node.crystallizer is not None:
        if not ins:
            raise CrystallizationError("no material inlet stream")
        return ins
    if getattr(node.solid_separation, "wash", None) is not None:
        return ins  # the slurry and the wash (filter_node sorts them out)
    if len(ins) != 1:
        raise CrystallizationError(f"{len(ins)} material inlet streams, one needed")
    return ins[0]


def unit_entry(process: Any, node: Any, case: str) -> dict[str, Any]:
    """One crystallizer, filter or dryer in *case*: its basis, solution, outlets as dry solid
    and liquid, balances, energy, assumptions and limitations (or the reason it is not solved).
    A dryer's heating stream that differs from its duty is in ``duty_differences``."""
    from chemeascode.domains.process.model_basis import solids_basis

    basis = solids_basis(process, node)
    model = (
        "crystallizer"
        if node.crystallizer is not None
        else "dryer"
        if node.dryer is not None
        else "solid_separation"
    )
    entry: dict[str, Any] = {
        "node": node.id,
        "model": model,
        "basis": basis.basis,
        "predictive": basis.predictive,
        "sourced": basis.sourced,
        "detail": basis.detail,
        "sources": basis.sources,
        "assumptions": basis.assumptions,
        "limitations": basis.limitations,
        "solution": None,
        "outlets": {},
        "differences": [],
        "duty_differences": [],
        "problem": None,
        "unsupported": False,
    }
    try:
        inlet = _inlet(process, node)
        if node.dryer is not None:
            from chemeascode.domains.process.dryer import DryerError, dryer_entry

            try:
                ports, entry["solution"], differ = dryer_entry(process, node, inlet, case)
            except DryerError as failure:
                raise CrystallizationError(str(failure)) from failure
            entry["duty_differences"] = differ
        elif node.crystallizer is not None:
            result, _ = solve_node(process, node, inlet, case)
            ports = node_outlets(node.crystallizer, result)
            entry["solution"] = result.entry()
            if result.antisolvent is not None:  # ADR 0091: where the antisolvent goes
                result.antisolvent["destinations"] = _destinations(
                    process, node, case, result.antisolvent["leaves_kg_h"]
                )
            _metal_entry(process, node, case, result, entry["solution"])
        else:
            ports, _, washed = filter_node(process, node, inlet, case)
            if washed is not None:  # ADR 0076: what the wash did
                entry["solution"] = {"wash": washed}
        volatiles = list(node.dryer.volatiles) if node.dryer is not None else None
        entry["outlets"] = _slurry_entries(process, ports, volatiles)
        entry["differences"] = _compare(process, node, case, ports)
    except CrystallizationError as failure:
        entry["problem"] = str(failure)
        entry["unsupported"] = isinstance(failure, Unsupported)
    return entry


def _metal_entry(process: Any, node: Any, case: str, result: Any, solution: dict[str, Any]) -> None:
    """In a recipe vessel with ``metal_heat_capacity`` (ADR 0063): the model's year-average
    duty its energy stream carries, the metal cooled or heated with the feed included
    (``model_duty``); a crystallizer outside such a vessel reports as before."""
    from chemeascode.domains.process.duties import crystallizer_duty
    from chemeascode.domains.process.recipe import metal_of

    try:
        if metal_of(process, node.id, case) is None:
            return
    except ValueError:
        pass  # declared, its batch's hours not known: the duty says so
    solution["model_duty"] = crystallizer_duty(node, result, process, case).entry()


def crystallizer_report(root: Path, case: str | None = None) -> CrystallizerReport:
    """Every crystallizer, filter or centrifuge and dryer (``crystallizer:``,
    ``solid_separation:``, ``dryer:``) of the plant repository at *root* in *case* (default:
    the default case). Raises
    :class:`NotAPlantRepository` and :class:`UnknownCase`; a process that does not load is
    reported through ``findings``."""
    from chemeascode.domains.process.model import load

    root = Path(root)
    if not (root / PLANT_FILE).is_file():
        raise NotAPlantRepository(f"No {PLANT_FILE} in {root}.")
    source = source_revision(root, REPORT_INPUTS)
    process, findings = load(root)
    report = CrystallizerReport(root, None, process, findings, source=source)
    if not report.loaded:
        return report
    case = case or process.flowsheet.default_case()
    if case not in {c.id for c in process.flowsheet.cases}:
        raise UnknownCase(f"unknown case {case!r}")
    report.case = case
    fs = process.flowsheet
    keys = {n.id: ("steps", i) for i, n in enumerate(fs.steps)}
    keys |= {n.id: ("blocks", i) for i, n in enumerate(fs.blocks)}
    for node in [*fs.blocks, *fs.steps]:
        if node.crystallizer is None and node.solid_separation is None and node.dryer is None:
            continue
        entry = unit_entry(process, node, case)
        report.units.append(entry)
        loc = list(keys[node.id])
        if entry["problem"]:
            report.findings.append(
                Finding(
                    FLOWSHEET_FILE,
                    "error",
                    "cheme.process-crystallizer-unsupported"
                    if entry["unsupported"]
                    else "cheme.process-crystallizer-unsolved",
                    f"{node.id} ({case}): {entry['problem']}",
                    line=_yaml_line(process.flowsheet_doc, loc),
                    ids=[node.id],
                    hint="the case is outside the model's scope: represent it with stream "
                    "values or a component_separator with a sourced split"
                    if entry["unsupported"]
                    else "correct the specification or the inlet",
                )
            )
        for text in entry["differences"]:
            report.findings.append(
                Finding(
                    FLOWSHEET_FILE,
                    "warning",
                    "cheme.process-crystallizer-outlet",
                    f"{node.id} ({case}): {text}",
                    line=_yaml_line(process.flowsheet_doc, loc),
                    ids=[node.id],
                    hint="let cheme process propagate --fill write the outlets, or correct "
                    "the specification",
                )
            )
        for text in entry["duty_differences"]:
            report.findings.append(
                Finding(
                    FLOWSHEET_FILE,
                    "warning",
                    "cheme.process-dryer-duty",
                    f"{node.id} ({case}): {text}",
                    line=_yaml_line(process.flowsheet_doc, [*loc, "dryer", "energy"]),
                    ids=[node.id],
                    hint="write the model's duty on the heating stream, or correct dryer.energy "
                    "(heat capacity, latent heats, efficiency)",
                )
            )
        solution = entry["solution"] or {}
        transfer = solution.get("solubility_transfer")
        where = [*loc, "crystallizer", "solubility"]
        if transfer is None and (
            transfer := (solution.get("wash") or {}).get("solubility_transfer")
        ):
            where = [*loc, "solid_separation", "wash", "dissolution", "solubility"]
        if transfer:
            report.findings.append(
                Finding(
                    FLOWSHEET_FILE,
                    "info",
                    "cheme.process-crystallizer-transfer",
                    f"{node.id} ({case}): the solubility {transfer['declared']:g} "
                    f"{transfer['unit']} at {transfer['from_temperature_K']:g} K is carried to "
                    f"{transfer['temperature_K']:g} K (van 't Hoff, heat of solution "
                    f"{transfer['heat_of_solution_kJ_kmol']:g} kJ/kmol, "
                    f"{transfer['provenance']}): {transfer['kg_per_kg_solvent']:.6g} kg/kg, "
                    "not a value at the operating conditions",
                    line=_yaml_line(process.flowsheet_doc, where),
                    ids=[node.id],
                    hint="replace it with solubility points that bracket the temperature when "
                    "measured data are found",
                )
            )
        if (hydrate := solution.get("hydrate")) and hydrate["below"]:  # ADR 0091
            report.findings.append(
                Finding(
                    FLOWSHEET_FILE,
                    "warning",
                    "cheme.process-dryer-hydrate",
                    f"{node.id} ({case}): the residual moisture "
                    f"{hydrate['moisture_mass_fraction']:.4g} is below the "
                    f"{hydrate['bound_water_mass_fraction']:.4g} of {hydrate['water']} that "
                    f"{hydrate['crystal']} binds ({hydrate['water_per_formula_unit']:g} per "
                    "formula unit): a total-water specification (loss on drying, Karl Fischer) "
                    "this low is reached only by dehydrating the crystal (over-drying loses "
                    "crystal water); the model keeps the crystal water in the product",
                    line=_yaml_line(process.flowsheet_doc, [*loc, "dryer", "residual_moisture"]),
                    ids=[node.id],
                    hint="state the moisture as free (unbound) water and check the hydrate's "
                    "stability at the drying temperature and pressure, or raise the moisture "
                    "to the bound water",
                )
            )
        if anti := solution.get("antisolvent"):  # ADR 0091
            report.findings.append(_antisolvent_finding(process, node, case, loc, anti))
        composition = (solution.get("mother_liquor") or {}).get("composition") or {}
        for name in composition.get("outside", []):
            fraction = composition["mass_fraction"][name]
            report.findings.append(
                Finding(
                    FLOWSHEET_FILE,
                    "warning",
                    "cheme.process-crystallizer-liquor",
                    f"{node.id} ({case}): the mother liquor holds {fraction['solved']:.4g} "
                    f"{name} (mass fraction), the solubility's liquor "
                    f"{fraction['declared']:.4g}: beyond the tolerance "
                    f"{composition['tolerance']:g}, the solubility may not hold there",
                    line=_yaml_line(
                        process.flowsheet_doc, [*loc, "crystallizer", "solubility", "liquor"]
                    ),
                    ids=[node.id],
                    hint="bring the liquor back to the measured composition (the still's end, "
                    "the purge) or give solubility data measured at this composition",
                )
            )
        for note in solution.get("notes", []):
            report.findings.append(
                Finding(
                    FLOWSHEET_FILE,
                    "warning" if "imposed yield" in note else "info",
                    "cheme.process-crystallizer-yield",
                    f"{node.id} ({case}): {note}",
                    line=_yaml_line(process.flowsheet_doc, loc),
                    ids=[node.id],
                    hint="check the yield against the solubility data and their sources",
                )
            )
    return report


def _antisolvent_finding(
    process: Any, node: Any, case: str, loc: list[Any], anti: dict[str, Any]
) -> Finding:
    """``cheme.process-crystallizer-antisolvent`` (info): the antisolvent per kg of product and
    where it goes, so that its recovery (a still) and its LCA are not forgotten."""
    per = anti["per_kg_product"]
    parts = []
    for role, kg in anti["leaves_kg_h"].items():
        where = anti.get("destinations", {}).get(role, {})
        to = where.get("to")
        parts.append(
            f"{kg:.6g} kg/h with the {role.replace('_', ' ')}"
            + (f" to {to}" if to else " (no stream)")
            + (" (a product: not recovered in the flowsheet)" if where.get("product") else "")
        )
    return Finding(
        FLOWSHEET_FILE,
        "info",
        "cheme.process-crystallizer-antisolvent",
        f"{node.id} ({case}): {anti['component']} "
        + (f"{per:.4g} kg per kg of product" if per is not None else "fed, no product formed")
        + "; "
        + ", ".join(parts),
        line=_yaml_line(process.flowsheet_doc, loc),
        ids=[node.id],
        hint="send the mother liquor to a still or solvent recovery and count the antisolvent "
        "lost there in the LCA",
    )


def report_text(report: CrystallizerReport) -> str:
    """The report as ``cheme process crystallizers`` prints it."""

    def num(v: float | None, unit: str = "", fmt: str = ".6g") -> str:
        return "?" if v is None else f"{v:{fmt}}{unit}"

    lines = []
    for u in report.units:
        kind = "predictive" if u["predictive"] else "specified"
        lines.append(
            f"{u['model']} {u['node']}: basis {u['basis']} ({kind}"
            + (", sourced" if u["sourced"] else ", not sourced")
            + f"); {u['detail']}"
        )
        if u["problem"]:
            lines.append(f"  not solved: {u['problem']}")
        sol = u["solution"]
        if sol and u["model"] == "dryer":
            from chemeascode.domains.process.dryer import solution_lines

            lines += solution_lines(sol)
        elif sol and u["model"] == "solid_separation":
            w = sol["wash"]
            lines.append(
                f"  wash {w['wash_kg_h']:.6g} kg/h, ratio {num(w['wash_ratio'], fmt='.4g')} "
                f"(efficiency {w['efficiency']:g}): {w['remaining_fraction']:.4g} of the cake's "
                f"liquor stays, {w['dissolved_kg_h']:.6g} kg/h of crystals dissolve"
            )
        elif sol:
            lines.append(
                f"  crystals formed {num(sol['crystals_formed_kg_h'], ' kg/h')}"
                + (
                    f" (equilibrium {num(sol['equilibrium_crystals_kg_h'], ' kg/h')})"
                    if sol["equilibrium_crystals_kg_h"] is not None
                    else ""
                )
                + f", recovery {num(sol['recovery'], fmt='.4g')}"
                + f", loop iterations {sol['iterations']}"
            )
            b = sol["balances"]
            lines.append(
                f"  balances: mass residual {b['mass']['residual']:.3g} kg/h, solute "
                f"{b['solute']['residual']:.3g} kg/h, elements max "
                + num(
                    max((abs(e["residual"]) for e in b["elements_kmol_h"].values()), default=0.0),
                    " kmol/h",
                    ".3g",
                )
            )
            if ml := sol.get("mother_liquor"):
                factor = ml.get("salting_out_factor")
                declared = num(ml.get("declared_solubility"), fmt=".4g")
                lines.append(
                    f"  mother liquor: solubility {num(ml['solubility'], fmt='.4g')} "
                    f"{ml['solubility_basis']} (declared {declared}"
                    + (f", salting-out factor {factor:.4g}" if factor is not None else "")
                    + f"), {num(sol['solubility_kg_per_kg_solvent'], fmt='.4g')} kg/kg_solvent"
                )
                for name, check in (
                    (ml.get("composition") or {}).get("mass_fraction") or {}
                ).items():
                    lines.append(
                        f"  liquor {name}: {check['solved']:.4g} (measured in "
                        f"{check['declared']:.4g})"
                        + (" outside the tolerance" if name in ml["composition"]["outside"] else "")
                    )
                spectators = b.get("spectators") or {}
                molality = ml.get("molality_mol_per_kg_solvent") or {}
                lines.append(
                    "  spectators: "
                    + ", ".join(
                        f"{n} {num(molality.get(n), ' mol/kg', '.4g')}" for n in ml["spectators"]
                    )
                    + "; max residual "
                    + num(
                        max((abs(v["residual"]) for v in spectators.values()), default=0.0),
                        " kg/h",
                        ".3g",
                    )
                )
            if anti := sol.get("antisolvent"):  # ADR 0091
                lines.append(
                    f"  antisolvent {anti['component']}: "
                    f"{num(anti['mass_fraction_solute_free'], fmt='.4g')} of the solute-free "
                    f"mother liquor ({anti['interpolation']}), "
                    f"{num(anti['per_kg_product'], ' kg', '.4g')} per kg of product"
                )
            if transfer := sol.get("solubility_transfer"):
                lines.append(
                    f"  solubility carried from {transfer['from_temperature_K']:g} K: "
                    f"{num(transfer['kg_per_kg_solvent'], fmt='.4g')} kg/kg_solvent at "
                    f"{transfer['temperature_K']:g} K (van 't Hoff, "
                    f"{transfer['provenance']}; not at the operating conditions)"
                )
            energy = sol["energy"]
            if model_duty := sol.get("model_duty"):  # with the vessel's metal (ADR 0063)
                terms = ", ".join(f"{k} {v:.6g}" for k, v in model_duty["terms_kW"].items())
                lines.append(
                    "  year-average duty "
                    + (
                        f"{model_duty['heat_in_kW']:.6g} kW ({terms} kW)"
                        if model_duty["heat_in_kW"] is not None
                        else "? (" + "; ".join(model_duty["missing"]) + ")"
                    )
                )
            if energy:
                if energy["duty_kW"] is None:
                    lines.append("  energy: missing " + "; ".join(energy["missing"]))
                else:
                    lines.append(
                        f"  duty {energy['duty_kW']:.6g} kW (sensible "
                        f"{energy['sensible_kJ_h']:.6g}, crystallization "
                        f"{energy['crystallization_kJ_h']:.6g}, evaporation "
                        f"{energy['evaporation_kJ_h']:.6g} kJ/h)"
                    )
        for port, o in u["outlets"].items():
            moisture = o["moisture_mass_fraction"]
            lines.append(
                f"  {port}: {o['total_kg_h']:.6g} kg/h, dry solid {o['dry_solid_kg_h']:.6g}, "
                f"liquid {o['liquid_kg_h']:.6g}"
                + (f", moisture {moisture:.4g}" if o["dry_solid_kg_h"] > 0 else "")
            )
        for text in u["differences"] + u.get("duty_differences", []):
            lines.append(f"  differs: {text}")
    if not report.units:
        lines.append(
            "no crystallizer, solid separation or dryer (crystallizer:, solid_separation:, dryer:)"
        )
    return "\n".join(lines)
