"""Schema ``cheme/process/v1``: ``process/materials.yaml`` and ``process/flowsheet.yaml``.

Every object has a stable ``id`` (its title is free text: renaming it changes nothing else).
Every quantity carries a unit (its own, else the flowsheet's ``units``), flows a basis, and every
stream property its provenance: ``given`` (a design input), ``assumed`` or ``calculated``.
"""

from __future__ import annotations

import math
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from chemeascode.domains.chemistry.eos import Critical
from chemeascode.domains.chemistry.formulas import ATOMIC_MASS, formula_from_mass_fractions
from chemeascode.domains.chemistry.thermochemistry import IdealGas
from chemeascode.domains.process import SCHEMA
from chemeascode.foundation.schema_base import (
    INCHIKEY_RE,
    InputProvenance,
    Origin,
    UnitText,
    estimate_origin,
    shared_provenance,
    unit_of,
    unsupported_schema,
)
from chemeascode.foundation.schemas.worker import Producer
from chemeascode.foundation.uncertainty import Uncertainty
from chemeascode.foundation.units import PRESSURE_UNITS as PRESSURE_UNITS  # the unit convention
from chemeascode.foundation.units import TEMPERATURE_UNITS as TEMPERATURE_UNITS
from chemeascode.foundation.units import WASTEWATER_UNITS


class Strict(BaseModel):
    """Unknown keys are refused (as in ``chemeascode.schemas``, which imports this module)."""

    model_config = ConfigDict(extra="forbid")


#: The shared provenance words (foundation.schema_base.Provenance), kept here because the
#: generator's fingerprint covers this module; ``specified`` reads as ``given`` (ADR 0096).
Provenance = shared_provenance(Literal["given", "assumed", "calculated", "specified"])
Direction = Literal["in", "out"]
FlowKind = Literal["material", "energy", "information"]

#: Flow units: basis and factor to kg/h, kmol/h or Nm3/h.
FLOW_UNITS = {
    "kg/h": ("mass", 1.0),
    "kg/s": ("mass", 3600.0),
    "t/h": ("mass", 1000.0),
    "kmol/h": ("mole", 1.0),
    "kmol/s": ("mole", 3600.0),
    "Nm3/h": ("normal_volume", 1.0),
}
DUTY_UNITS = {"W": 0.001, "kW": 1.0, "MW": 1000.0}
ENTHALPY_UNITS = ("kJ/kmol",)
#: The one unit of each ``state.calculated`` property that is read as a number (energy
#: balances, exergy flows, sheets); another unit is ``cheme.process-unit``, never converted.
CALCULATED_UNITS = {
    **WASTEWATER_UNITS,
    "molar_mass": "kg/kmol",
    "density": "kg/m3",
    "enthalpy": "kJ/kmol",
    "exergy": "kJ/kmol",
}
FlowBasis = Literal["mass", "mole", "normal_volume"]


class Versioned(Strict):
    """What every process file starts with."""

    schema_: str = Field(alias="schema", description=f"Always {SCHEMA}.")

    @model_validator(mode="after")
    def _version(self) -> Versioned:
        if self.schema_ != SCHEMA:
            raise ValueError(unsupported_schema(self.schema_, SCHEMA))
        return self


# -- materials.yaml -----------------------------------------------------------------------------


#: kPa per unit of an Antoine pressure (mmHg as everywhere else in cheme, Pint's factor).
ANTOINE_PRESSURE = {"bar": 100.0, "kPa": 1.0, "Pa": 0.001, "mmHg": PRESSURE_UNITS["mmHg(a)"][0]}


class VapourPressure(Strict):
    """A component's vapour pressure, Antoine: ``log10(P) = a - b / (T + c)`` (or ``ln``), P in
    ``pressure_unit``, T in ``temperature_unit``. The default form is the NIST WebBook's (and
    ``cheme chemistry props``'): log10, bar, K."""

    a: float
    b: float
    c: float = 0.0
    form: Literal["log10", "ln"] = "log10"
    pressure_unit: unit_of("bar", "kPa", "Pa", "mmHg") = "bar"
    temperature_unit: unit_of("K", "degC") = "K"
    temperature_range: tuple[float, float] | None = Field(
        default=None, description="(K, K) the parameters were fitted over."
    )
    provenance: Provenance
    source: str = ""

    def kpa(self, kelvin: float) -> float:
        """kPa at *kelvin* K (0 where T + c is not positive: the form has no value there)."""
        t = kelvin - 273.15 if self.temperature_unit == "degC" else kelvin
        if t + self.c <= 0:
            return 0.0
        exponent = self.a - self.b / (t + self.c)
        value = 10.0**exponent if self.form == "log10" else math.exp(exponent)
        return value * ANTOINE_PRESSURE[self.pressure_unit]

    def covers(self, kelvin: float) -> bool:
        low, high = self.temperature_range or (0.0, math.inf)
        return low <= kelvin <= high


#: How far a lump's mass fractions (with ash, and moisture on a wet basis) may sum from 1.
#: ASSUMED: an ultimate analysis with oxygen by difference sums to 1 exactly; 1 % leaves room for
#: rounding and a measured oxygen.
LUMP_SUM_TOLERANCE = 0.01


class ElementalComposition(Strict):
    """A lump's composition by element (an ultimate analysis): microbial biomass, a medium
    (molasses, corn steep liquor), a solid fuel. The component is the material's dry matter (its
    water is the stream's H2O); its formula for element balances is per C-mol, given as
    ``formula`` (fractional counts allowed, e.g. CH1.8O0.5N0.2) or derived from
    ``mass_fractions``. Its molar mass is per C-mol of that formula, without ash: the ash (and
    the water) of the analysed material are components of their own, so that a reaction making
    or burning the lump conserves mass. ADR 0081; standard lumps in
    chemistry/data/biomass-and-media.yaml."""

    mass_fractions: dict[str, float] = Field(
        default_factory=dict,
        description="Element symbol -> kg per kg on basis (C, H, N, O, S, P, Cl, ...); the "
        "per-C-mol formula is derived from them. Empty: the component's formula is the "
        "composition.",
    )
    ash: float = Field(
        default=0.0,
        ge=0.0,
        lt=1.0,
        description="kg ash per kg on basis: the analysed material's mass in no element of the "
        "formula. Not part of the component (its molar mass is ash-free): a stream carries the "
        "ash as a component of its own.",
    )
    basis: Literal["dry", "wet"] = Field(
        default="dry",
        description="dry: fractions of the dry matter; wet: of the wet material, its water "
        "given as moisture (whose H and O are not in the H and O fractions).",
    )
    moisture: float | None = Field(
        default=None, ge=0.0, lt=1.0, description="kg water per kg wet material (basis wet)."
    )
    source: str = Field(min_length=1, description="Where the analysis comes from.")

    @model_validator(mode="after")
    def _consistent(self) -> ElementalComposition:
        unknown = sorted(set(self.mass_fractions) - set(ATOMIC_MASS))
        if unknown:
            raise ValueError(f"mass_fractions: no element {', '.join(unknown)}")
        if any(not 0.0 <= v <= 1.0 for v in self.mass_fractions.values()):
            raise ValueError("mass_fractions are in [0, 1]")
        if (self.basis == "wet") != (self.moisture is not None):
            raise ValueError("give moisture with basis wet, and only then")
        if self.mass_fractions:
            if self.mass_fractions.get("C", 0.0) <= 0.0:
                raise ValueError("mass_fractions need carbon: the formula is per C-mol")
            total = sum(self.mass_fractions.values()) + self.ash + (self.moisture or 0.0)
            if abs(total - 1.0) > LUMP_SUM_TOLERANCE:
                raise ValueError(
                    f"mass_fractions, ash and moisture sum to {total:.4f}, not 1 (within "
                    f"{LUMP_SUM_TOLERANCE:g})"
                )
        return self

    def dry(self) -> tuple[dict[str, float], float]:
        """(element -> kg per kg dry matter, kg ash per kg dry matter)."""
        scale = 1.0 / (1.0 - (self.moisture or 0.0))
        return {e: v * scale for e, v in self.mass_fractions.items()}, self.ash * scale

    def formula(self) -> str:
        """The per-C-mol formula derived from mass_fractions ('' when none are given)."""
        return formula_from_mass_fractions(self.dry()[0]) if self.mass_fractions else ""


class Component(Strict):
    id: str
    name: str
    formula: str = ""
    charge: int | None = Field(
        default=None,
        description="Ionic charge (Na+: 1, SO4-2: -2); unset is neutral. Reactions and reactive "
        "balances check the charge with it (cheme.reaction-charge-balance, ADR 0084).",
        exclude_if=lambda value: value is None,
    )
    elemental_composition: ElementalComposition | None = Field(
        default=None,
        description="Declares the component a lump (biomass, a medium, a solid fuel) and gives "
        "its composition by element; its formula may then be fractional, per C-mol (ADR 0081).",
        exclude_if=lambda value: value is None,
    )
    cas: str = ""
    chebi: str = ""
    inchikey: str | None = Field(
        default=None,
        pattern=INCHIKEY_RE.pattern,
        description="Standard InChIKey: the component's key across databases.",
    )
    smiles: str | None = Field(
        default=None,
        description="SMILES; with the RDKit extra, checked against inchikey and formula.",
    )
    molar_mass: float | None = Field(default=None, gt=0, description="kg/kmol")
    normal_boiling_point: float | None = Field(default=None, gt=0, description="K at 101.325 kPa")
    liquid_heat_capacity: float | None = Field(
        default=None,
        gt=0,
        description="kJ/(kmol K) of the liquid near the reaction temperature: adiabatic liquid "
        "tanks and batches (with the reactions' heat_of_reaction).",
    )
    liquid_molar_volume: float | None = Field(
        default=None,
        gt=0,
        description="m3/kmol near the reaction temperature: the concentrations of a liquid-phase "
        "reaction (ideal mixing).",
    )
    critical: Critical | None = Field(
        default=None,
        description="Critical constants: Peng-Robinson fugacities in equilibria (fugacity: "
        "peng_robinson); cheme chemistry thermo prints them.",
    )
    ideal_gas: IdealGas | None = Field(
        default=None,
        description="Formation data and ideal-gas heat capacity: heats of reaction, equilibrium "
        "constants and reactor duties (cheme chemistry thermo prints it).",
    )
    vapour_pressure: VapourPressure | None = Field(
        default=None,
        description="Antoine vapour pressure: Raoult's law in a batch still (still: with "
        "volatility: raoult).",
        exclude_if=lambda value: value is None,  # a component's dump stays as it was
    )
    heat_of_vaporization: float | None = Field(
        default=None,
        gt=0,
        description="kJ/kmol (not kJ/mol: NIST gives kJ/mol, multiply by 1000): a batch "
        "still's boil-up from its duty, and its duty from its boil-up (give it near the "
        "still's temperature); also the default MTT of a reactor away from atmospheric "
        "pressure (Clausius-Clapeyron from normal_boiling_point; give it near the normal "
        "boiling point; ADR 0058).",
        exclude_if=lambda value: value is None,
    )
    melting_point: float | None = Field(
        default=None,
        gt=0,
        description="K: the pure liquid's freezing point. A batch's vent condenser whose outlet "
        "or coolant supply, or a batch still's condenser whose coolant supply, lies below it may "
        "freeze shut (cheme.process-condenser-freezing, ADR 0071).",
        exclude_if=lambda value: value is None,  # a component's dump stays as it was
    )
    phase: Literal["solid"] | None = Field(
        default=None,
        description="solid: the component is a solid (a crystal, a hydrate with its water of "
        "crystallization in the formula, e.g. MgSO4(H2O)7), a separate component from the same "
        "substance dissolved. A stream's dry solid is the sum of its solid components, the rest "
        "is liquid (mother liquor or moisture): see chemeascode.domains.process.solids.",
    )
    pmi_class: Literal["reagent", "solvent", "water"] | None = Field(
        default=None,
        description="The class the component counts in when it enters the plant, for the "
        "process mass intensity (cheme assess metrics; ACS GCI Pharmaceutical Roundtable): "
        "reagent (reactants, reagents, catalysts, raw materials), solvent or water. Unset: "
        "water for formula H2O, reagent for a reactant of process/reactions.yaml, else "
        "unclassified (cheme.metrics-unclassified).",
        exclude_if=lambda value: value is None,  # a component's dump stays as it was
    )
    simulator_compound: Literal["user-defined"] | None = Field(
        default=None,
        description="user-defined: cheme process simulate may register the component in the "
        "simulator (DWSIM) as a compound of its own, where the simulator's database lacks it "
        "(ADR 0106): from molar_mass, critical, normal_boiling_point, ideal_gas (its cp_R, and "
        "dHf_298 where it reacts) and vapour_pressure as recorded here, else from chemicals and "
        "thermo (extra props), each constant with its source in the run record. Equation-of-"
        "state packages only. Unset: the simulator's own compound, found by CAS number or by "
        "the name process/simulation.yaml gives; none is invented.",
        exclude_if=lambda value: value is None,  # a component's dump stays as it was
    )

    def balance_formula(self) -> str:
        """The formula element balances use: formula, else the one derived from
        elemental_composition ('' when neither gives one)."""
        lump = self.elemental_composition
        return self.formula or (lump.formula() if lump is not None else "")

    def ash(self) -> float:
        """kg ash per kg of the analysed dry material (0 unless elemental_composition gives it);
        the component itself is ash-free."""
        lump = self.elemental_composition
        return lump.dry()[1] if lump is not None else 0.0


class Template(Strict):
    """An ordered component list a stream names."""

    id: str
    title: str = ""
    components: list[str] = Field(min_length=1)


class Region(Strict):
    """A temperature-pressure box a component is claimed in."""

    temperature: tuple[float, float] = Field(description="K, min and max")
    pressure: tuple[float, float] = Field(description="kPa(a), min and max")
    max_mole_fraction: float | None = Field(
        default=None,
        gt=0.0,
        le=1.0,
        description="The box holds only while the component's mole fraction is at most this "
        "(a box benchmarked in mixtures only). None: at any mole fraction.",
    )


class ApplicationRange(Strict):
    temperature: tuple[float, float] | None = Field(default=None, description="K, min and max")
    pressure: tuple[float, float] | None = Field(default=None, description="kPa(a), min and max")
    vle_pressure: tuple[float, float] | None = Field(
        default=None,
        description="kPa(a): where liquid and two-phase results are claimed (vapour: pressure).",
    )
    phases: list[str] = Field(default_factory=list)
    components: list[str] = Field(default_factory=list, description="CAS numbers.")
    component_regions: dict[str, list[Region]] | None = Field(
        default=None,
        description="CAS number -> the boxes the component is benchmarked in; a state is "
        "claimed only inside a box of every component present. None: temperature and pressure "
        "above apply to every component.",
    )
    pairs: list[str] | None = Field(
        default=None,
        description="Benchmarked binary pairs, 'CAS&CAS' (sorted); a mixture is claimed only "
        "when every pair of its components is listed. None: any mixture of the components.",
    )
    pair_limits: dict[str, dict[str, Annotated[float, Field(gt=0.0, le=1.0)]]] | None = Field(
        default=None,
        description="Pair ('CAS&CAS') -> CAS number -> the largest mole fraction of that "
        "component in a mixture holding both at which the pair is claimed. None: no limits.",
    )
    max_solute_mass_fraction: float | None = Field(
        default=None,
        gt=0.0,
        lt=1.0,
        description="A solvent package (dilute-aqueous): any component besides the listed "
        "solvent counts as a solute, and a liquid is claimed only while the solutes' total mass "
        "fraction is at most this. None: no solutes beyond the listed components (ADR 0092).",
    )


class Benchmark(Strict):
    """The evidence behind a property package's claim."""

    test: str = Field(description="The test file that benchmarks the claim.")
    reference: str = Field(description="What the values are compared against.")
    tolerances: dict[str, float] = Field(
        default_factory=dict, description="What the test asserts inside the claimed range."
    )


class PropertyMethod(Strict):
    """How properties are calculated: written by ``cheme process props --fill``
    (``status: configured``) with the package versions; a placeholder until then."""

    adapter: str = "thermo"
    status: Literal["placeholder", "configured"] = "placeholder"
    package: str | None = Field(
        default=None,
        description="The property package (cheme process props --coverage lists them); "
        "chosen from the streams' components when not given.",
    )
    phase_models: dict[str, str] = Field(default_factory=dict)
    eos: str = ""
    binary_interaction: str = ""
    application_range: ApplicationRange | None = None
    versions: dict[str, str] = Field(default_factory=dict)
    benchmark: Benchmark | None = None


class Materials(Versioned):
    """Components, templates and the property method of the process."""

    kind: Literal["materials"]
    components: list[Component] = Field(default_factory=list)
    templates: list[Template] = Field(default_factory=list)
    property_method: PropertyMethod | None = None


# -- flowsheet.yaml -----------------------------------------------------------------------------


class NormalConditions(Strict):
    temperature: float = Field(gt=0, description="K")
    pressure: float = Field(gt=0, description="kPa(a)")
    basis: Literal["ideal_gas"] = "ideal_gas"


class EnthalpyReference(Strict):
    state: str = Field(description="e.g. ideal_gas or elements")
    temperature: float = Field(gt=0, description="K")
    pressure: float | None = Field(default=None, gt=0, description="kPa(a)")


class Units(Strict):
    """The units a property without its own ``unit`` is in."""

    pressure: UnitText = "kPa(a)"
    temperature: UnitText = "K"
    flow: UnitText = "kg/h"
    duty: str = "kW"
    enthalpy: str = "kJ/kmol"
    normal_conditions: NormalConditions | None = Field(
        default=None, description="Required when any flow is in Nm3/h."
    )
    enthalpy_reference: EnthalpyReference | None = Field(
        default=None, description="Required once any enthalpy is given."
    )


#: How a case's operating point is known. ``extrapolated``: outside what a model or data were
#: checked for; such a case is labelled, never read as predictive.
CaseProvenance = shared_provenance(
    Literal["given", "calculated", "assumed", "extrapolated", "specified"]
)


class CaseApplicability(Strict):
    """Where a case's flows and duties hold: an envelope with its source, not a scaling law."""

    range: str = Field(min_length=1, description="e.g. 350-550 t/d GOX, 70-105 % load.")
    source: str = Field(min_length=3, description="What supports the envelope.")
    limitations: str = ""


class Case(Strict):
    id: str
    description: str = ""
    default: bool = False
    capacity: str | None = Field(
        default=None, description="The declared capacity of this case, e.g. 500 t/d GOX."
    )
    provenance: CaseProvenance | None = Field(
        default=None,
        description="How the case's operating point is known (given, calculated, assumed, "
        "extrapolated).",
    )
    applicability: CaseApplicability | None = None
    source: str | None = Field(
        default=None, description="What the case's operating point rests on."
    )


class Tolerance(Strict):
    """``|in - out| <= abs + rel * max(in, out)``, in kg/h."""

    abs: float = Field(default=1.0, ge=0)
    rel: float = Field(default=0.005, ge=0)


class Link(Strict):
    """What a process object is in the plant: equipment, a line, an instrument or a sheet."""

    target: Literal["equipment", "line", "instrument", "sheet"]
    ref: str
    sheet: str | None = None
    role: str = ""


class Port(Strict):
    id: str
    direction: Direction
    kind: FlowKind = "material"
    delegates: str | None = Field(
        default=None,
        description="Steps and nested blocks: the port of the step's block (the nested block's "
        "parent) this port stands for, when a stream crosses that boundary here.",
    )


class Node(Strict):
    id: str
    title: str = ""
    ports: list[Port] = Field(default_factory=list)
    links: list[Link] = Field(default_factory=list)


class Bed(Strict):
    """A packed catalyst bed (``reactor: pfr``; the model: :mod:`.fixed_bed`). Its size is the
    catalyst mass, else the bed volume, else ``tubes`` tubes of ``diameter`` and ``length``;
    the catalyst (``catalyst:``) gives the bulk density, particle and voidage."""

    catalyst_mass: float | None = Field(default=None, gt=0, description="kg")
    volume: float | None = Field(default=None, gt=0, description="m3 of bed")
    diameter: float | None = Field(
        default=None, gt=0, description="m, of a tube (or the vessel): pressure drop, cooling"
    )
    length: float | None = Field(default=None, gt=0, description="m")
    tubes: int = Field(default=1, ge=1)
    heat: Literal["adiabatic", "isothermal", "cooled"] = "adiabatic"
    coolant_temperature: float | None = Field(default=None, gt=0, description="K, cooled beds")
    heat_transfer_coefficient: float | None = Field(
        default=None, gt=0, description="W/(m2 K), overall, bed to coolant (cooled beds)"
    )
    viscosity: float | None = Field(
        default=None, gt=0, description="Pa s, of the gas (Ergun pressure drop)"
    )
    diffusivity: float | None = Field(
        default=None,
        gt=0,
        description="m2/s: the key reactants' diffusivity in the gas (effectiveness factor, "
        "Weisz-Prater, Mears)",
        exclude_if=lambda value: value is None,
    )
    time_on_stream: float | None = Field(
        default=None,
        ge=0,
        description="h: the catalyst's age the bed is solved at (its deactivation law); the "
        "end of run sizes the bed. None: fresh.",
        exclude_if=lambda value: value is None,  # a fresh bed's fingerprint stays as it was
    )
    provenance: Provenance
    source: str = ""


class Tank(Strict):
    """A continuous stirred tank (``reactor: cstr``; the model: :mod:`.stirred_tank`): its
    volume, or the space time V / Q0 on the inlet's volumetric flow, of each of ``count`` equal
    tanks in series; isothermal (at the outlet's temperature, else the inlet's) or adiabatic."""

    volume: float | None = Field(default=None, gt=0, description="m3 of liquid or gas, per tank")
    residence_time: float | None = Field(
        default=None, gt=0, description="s, V / Q0 per tank (instead of volume)"
    )
    count: int = Field(default=1, ge=1, description="Equal tanks in series.")
    heat: Literal["isothermal", "adiabatic"] = "isothermal"
    catalyst_loading: float | None = Field(
        default=None,
        gt=0,
        description="kg of catalyst per m3 of reactor: for rate laws per kg of catalyst.",
    )
    time_on_stream: float | None = Field(
        default=None,
        ge=0,
        description="h: the age of the step's catalyst (catalyst:, its deactivation law) the "
        "tank is solved at. None: fresh.",
        exclude_if=lambda value: value is None,  # a fresh tank's fingerprint stays as it was
    )
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _size(self) -> Tank:
        if (self.volume is None) == (self.residence_time is None):
            raise ValueError("give volume or residence_time, one of them")
        return self


class BatchTarget(Strict):
    key: str = Field(description="The component whose conversion ends the batch.")
    conversion: float = Field(gt=0, lt=1)


class HeatOfSolution(Strict):
    """The integral heat of solution, dilution or mixing of a dose's components as they mix into
    the batch's liquid (ADR 0063): per kmol of the component dosed (kJ/kmol = J/mol), at the
    batch's dilution and temperature, negative when mixing releases heat (as a heat of
    reaction). A dosed gas's heat of absorption (its dissolved share, ``absorbed``) goes here
    too; the heats of the reactions that consume it are then on the dissolved basis."""

    values: dict[str, float] = Field(
        min_length=1, description="Component of the dose -> kJ/kmol (J/mol) of it dosed."
    )
    unit: Literal["kJ/kmol"] = "kJ/kmol"
    provenance: Provenance
    source: str = ""


class AgitatorPower(Strict):
    """The power an agitator puts into a vessel's content, which ends there as heat (ADR
    0075): its shaft power, kW."""

    value: float = Field(gt=0, description="kW into the content while the model runs.")
    unit: Literal["kW"] = "kW"
    provenance: Provenance
    source: str = ""


class OnDemandGas(Strict):
    """A gas fed on demand at constant pressure (ADR 0087; a hydrogenator on its pressure
    regulator): the liquid takes up ``min(kinetic demand, kLa (c* - c_L))``, ``c*`` from
    Henry's law at the gas's partial ``pressure`` (``x* = p / H``), and the regulator supplies
    what the liquid takes up. The dose's stream is the supply: its flow the most the batch may
    draw (per hour of charge)."""

    gas: str = Field(description="The component fed on demand (the dose's stream carries only it).")
    pressure: float = Field(
        gt=0, description="kPa(a): the gas's partial pressure over the liquid, held constant."
    )
    kla: float = Field(
        gt=0,
        description="1/s: the volumetric gas-liquid mass-transfer coefficient on the liquid's "
        "volume, from a measurement or a source for this vessel, agitation and liquid.",
    )
    henry: HenryConstant = Field(
        description="The gas's Henry's-law constant in the batch's liquid (kPa per mole "
        "fraction), with its source: a value for water does not hold in an organic solvent."
    )
    provenance: Provenance
    source: str = ""


class Dosing(Strict):
    """A feed dosed into a semi-batch (``reactor: semibatch``): an inlet stream of the step,
    its flow the amount dosed per hour of charge, fed from ``start`` at a constant rate over
    ``time``, or in the ``profile``'s segments one after the other; or a gas fed ``on_demand``
    at constant pressure (ADR 0087), at the rate the liquid takes it up."""

    stream: str = Field(description="The inlet stream dosed (the step's other inlets: the charge).")
    time: float | None = Field(default=None, gt=0, description="s of dosing at a constant rate")
    profile: list[tuple[float, float]] = Field(
        default_factory=list,
        description="(s, share of the feed) segments, each at a constant rate, one after the "
        "other; the shares add up to 1.",
        exclude_if=lambda value: not value,
    )
    start: float = Field(default=0.0, ge=0, description="s after the charge the dosing starts")
    after_initiation: bool = Field(
        default=False,
        description="The dose waits for the reaction to initiate (batch.initiation, ADR 0074): "
        "its start counts from the initiation, as a feed interlocked on a positive initiation.",
        exclude_if=lambda value: not value,  # a dose's fingerprint stays as it was
    )
    absorbed: float | None = Field(
        default=None,
        gt=0,
        le=1,
        description="A dosed gas: the share of the dose the liquid takes up (it dissolves on "
        "entry); the rest passes through to batch.vent's stream. None: all of it dissolves.",
        exclude_if=lambda value: value is None,  # a dose's fingerprint stays as it was
    )
    heat_of_solution: HeatOfSolution | None = Field(
        default=None,
        description="The heat its components release (or take up) as they mix into the "
        "liquid, released at the dose's rate: in the semi-batch's heat, duty, peak cooling "
        "duty and dT_ad, not in the MTSR (ADR 0063).",
        exclude_if=lambda value: value is None,  # a dose's fingerprint stays as it was
    )
    on_demand: OnDemandGas | None = Field(
        default=None,
        description="A gas fed on demand at constant pressure, kLa-limited (ADR 0087): {gas, "
        "pressure kPa(a), kla 1/s, henry}; instead of time or profile.",
        exclude_if=lambda value: value is None,  # a dose's fingerprint stays as it was
    )

    @model_validator(mode="after")
    def _form(self) -> Dosing:
        if self.on_demand is not None:
            if self.time is not None or self.profile:
                raise ValueError("on_demand: the gas follows its uptake; no time or profile")
            if self.start or self.after_initiation:
                raise ValueError("on_demand: fed from the charge on (no start, after_initiation)")
            if self.absorbed is not None or self.heat_of_solution is not None:
                raise ValueError("on_demand: no absorbed share or heat_of_solution (ADR 0087)")
            return self
        if (self.time is None) == (not self.profile):
            raise ValueError("give time or profile, one of them")
        if any(d <= 0 or s < 0 for d, s in self.profile):
            raise ValueError("profile: durations positive, shares not negative")
        if self.profile and abs(sum(s for _, s in self.profile) - 1.0) > 1e-6:
            raise ValueError("profile: the shares add up to 1")
        return self

    def segments(self) -> list[tuple[float, float, float]]:
        """(start s, end s, share of the feed) of each segment; none fed on demand."""
        if self.on_demand is not None:
            return []
        found, clock = [], self.start
        for duration, share in self.profile or [(self.time or 0.0, 1.0)]:
            found.append((clock, clock + duration, share))
            clock += duration
        return found


class Initiation(Strict):
    """A reaction that initiates only after an induction period (ADR 0074; a Grignard
    formation on a passivated metal): before ``time`` the ``reactions``' rate laws run at
    ``factor`` of their rate (0: not at all), from then on at their own. A dose with
    ``after_initiation`` waits for it."""

    time: float = Field(gt=0, description="s after the charge the reaction initiates")
    factor: float = Field(
        default=0.0, ge=0, lt=1, description="The rate laws' share of their rate before it."
    )
    reactions: list[str] = Field(
        default_factory=list,
        description="The reactions it holds back (default: every reaction of the step).",
        exclude_if=lambda value: not value,
    )
    provenance: Provenance
    source: str = ""


class TemperatureProgram(Strict):
    """An isothermal batch or semi-batch held to a temperature programme (ADR 0074): ``points``
    of (s after the charge, K), the first at 0 s, the content's temperature linear between
    them and held at the last after it; e.g. a dose at one temperature and the post-reaction at
    another."""

    points: list[tuple[float, float]] = Field(
        min_length=1, description="(time s, temperature K) pairs, the first at 0 s."
    )
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _ordered(self) -> TemperatureProgram:
        times = [t for t, _ in self.points]
        if times[0] != 0.0:
            raise ValueError("program.points: the first at 0 s (the charge)")
        if any(b <= a for a, b in zip(times, times[1:], strict=False)):
            raise ValueError("program.points: times rising")
        if any(k <= 0 for _, k in self.points):
            raise ValueError("program.points: temperatures above 0 K")
        return self

    def at(self, time: float) -> float:
        """K at *time* s."""
        points = self.points
        for (a, ta), (b, tb) in zip(points, points[1:], strict=False):
            if time <= b:
                return ta + (tb - ta) * max(time - a, 0.0) / (b - a)
        return points[-1][1]


class SolidPhase(Strict):
    """A component a liquid batch or semi-batch carries as a solid phase (ADR 0074): out of the
    liquid's composition (its mole fractions, concentrations and activities), its volume ``n M
    / density`` in the content's, its ``liquid_heat_capacity`` (materials.yaml) in the content's
    heat capacity. A rate law per m2 of its surface (``basis: surface``) takes its particles at
    the charge, of ``diameter`` (equal spheres) or ``specific_area``, shrinking as they react
    (``A = A_0 (n / n_0)^(2/3)``, the particles' number constant)."""

    density: float = Field(gt=0, description="kg/m3 of the solid (not the bulk's)")
    diameter: float | None = Field(
        default=None, gt=0, description="m: of the particles charged, taken as equal spheres"
    )
    specific_area: float | None = Field(
        default=None, gt=0, description="m2/kg of the particles charged (instead of diameter)"
    )
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _size(self) -> SolidPhase:
        if self.diameter is not None and self.specific_area is not None:
            raise ValueError("solids: diameter or specific_area, not both")
        return self

    def area(self) -> float | None:
        """m2 per kg of the particles charged; None without their size."""
        if self.specific_area is not None:
            return self.specific_area
        if self.diameter is not None:
            return 6.0 / (self.density * self.diameter)
        return None


class Light(Strict):
    """The light of a photochemical batch or semi-batch (ADR 0074): ``power`` W of radiant power
    at ``wavelength`` entering the content per m3 of the charge, of which the content absorbs
    ``1 - 10^(-epsilon c l)`` (Beer-Lambert, decadic: the ``absorber``'s concentration, its
    ``absorptivity`` and the ``path_length``), or all of it without an absorber. The photons
    absorbed drive the photochemical rate laws; the power absorbed heats the content. The lamp
    is on in the ``on`` windows (default: throughout)."""

    power: float = Field(gt=0, description="W into the content per m3 of the charge")
    wavelength: float = Field(gt=0, description="nm (monochromatic, or the band's centre)")
    absorber: str | None = Field(
        default=None, description="The component that absorbs the light; none: all of it."
    )
    absorptivity: float | None = Field(
        default=None,
        gt=0,
        description="m2/kmol: the absorber's decadic molar absorption coefficient (one L/(mol "
        "cm) is 100 m2/kmol).",
    )
    path_length: float | None = Field(default=None, gt=0, description="m: the light's path")
    on: list[tuple[float, float]] = Field(
        default_factory=list,
        description="(s, s) windows the lamp is on, after the charge; default: throughout.",
        exclude_if=lambda value: not value,
    )
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _form(self) -> Light:
        if self.absorber is not None and (self.absorptivity is None or self.path_length is None):
            raise ValueError("light.absorber: give its absorptivity and the path_length")
        if self.absorber is None and (self.absorptivity or self.path_length):
            raise ValueError("light: absorptivity and path_length are the absorber's")
        ends = [x for window in self.on for x in window]
        if any(b <= a for a, b in zip(ends, ends[1:], strict=False)) or any(x < 0 for x in ends):
            raise ValueError("light.on: windows (start, end) in s, rising, not overlapping")
        return self

    def lit(self, time: float) -> bool:
        """Whether the lamp is on at *time* s."""
        return not self.on or any(a <= time < b for a, b in self.on)


class HenryConstant(Strict):
    """A vent gas's solubility in the batch's liquid, Henry's law ``p_g = H x_g`` (kPa per mole
    fraction): ``points`` of (K, kPa); ln H is interpolated linearly in 1/T between them (one
    point: H at every temperature)."""

    points: list[tuple[float, float]] = Field(
        min_length=1, description="(temperature K, H kPa per mole fraction) pairs."
    )
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _positive(self) -> HenryConstant:
        if any(t <= 0 or h <= 0 for t, h in self.points):
            raise ValueError("henry.points: temperatures and constants above 0")
        if len({t for t, _ in self.points}) != len(self.points):
            raise ValueError("henry.points: each temperature once")
        return self

    def kpa(self, kelvin: float) -> tuple[float, bool]:
        """kPa per mole fraction at *kelvin* K, and whether it is extrapolated (outside the
        points' temperatures; the end segment, or the one point, is carried on)."""
        points = sorted(self.points)
        if len(points) == 1:
            return points[0][1], abs(kelvin - points[0][0]) > 1e-9
        low, high = points[0][0], points[-1][0]
        k = 1
        while k < len(points) - 1 and kelvin > points[k][0]:
            k += 1
        (t1, h1), (t2, h2) = points[k - 1], points[k]
        share = (1 / kelvin - 1 / t1) / (1 / t2 - 1 / t1)
        value = math.exp(math.log(h1) + share * (math.log(h2) - math.log(h1)))
        return value, not low - 1e-9 <= kelvin <= high + 1e-9


class VentVapour(Strict):
    """The vent gas leaves the vessel saturated with the liquid's volatile components at its
    temperature and pressure (ADR 0062): ``y_i = gamma_i x_i P_i^sat(T) / P`` (Raoult, each
    component's Antoine ``vapour_pressure``; ``gamma_i`` 1, an ideal liquid, unless
    ``activity`` gives a sourced constant), so each kmol of vent gas carries ``Y / (1 - Y)``
    kmol of vapour, ``Y = sum_i y_i``."""

    components: list[str] = Field(
        default_factory=list,
        description="The volatile components the gas carries; default every component in the "
        "liquid with a vapour_pressure (a vent component is a gas, never one of them).",
        exclude_if=lambda value: not value,
    )
    activity: dict[str, float] = Field(
        default_factory=dict,
        description="Component -> a constant activity coefficient in the vessel's liquid, from "
        "a source (default 1: an ideal liquid).",
        exclude_if=lambda value: not value,
    )
    henry: dict[str, HenryConstant] = Field(
        default_factory=dict,
        description="Component -> its Henry's-law constant (ADR 0071): a dissolved gas with no "
        "Antoine vapour_pressure in materials.yaml (a dilute solute such as HCl, or a gas above "
        "its critical point) degasses into the gas leaving at y = H x / P instead of Raoult's "
        "law; it never condenses in a vent condenser.",
        exclude_if=lambda value: not value,  # a vapour's dump stays as in 1.10.0
    )
    source: str = ""

    @model_validator(mode="after")
    def _positive(self) -> VentVapour:
        if len(set(self.components)) != len(self.components):
            raise ValueError("vent.vapour.components: each component once")
        if self.components and (stray := sorted(set(self.henry) - set(self.components))):
            raise ValueError(
                "vent.vapour.henry of a component not in its components: " + ", ".join(stray)
            )
        if both := sorted(set(self.henry) & set(self.activity)):
            raise ValueError(
                "vent.vapour: henry or activity for a component, not both: " + ", ".join(both)
            )
        if any(g <= 0 for g in self.activity.values()):
            raise ValueError("vent.vapour.activity: a coefficient above 0")
        if self.components and (stray := sorted(set(self.activity) - set(self.components))):
            raise ValueError(
                "vent.vapour.activity of a component not in its components: " + ", ".join(stray)
            )
        return self


class VentCondenser(Strict):
    """A partial condenser on the vent (ADR 0062): the vapour-laden gas is cooled to
    ``temperature``, the non-condensables leave it saturated there over an ideal condensate
    (a flash with the vent's gases as inerts), and the condensate ``returns`` to the vessel
    (reflux), or leaves by an outlet stream of the step. Its duty goes on the step's energy
    stream at ``energy_port`` (ADR 0059)."""

    temperature: float = Field(gt=0, description="K: the gas and condensate leave at it.")
    returns: str = Field(
        default="vessel",
        description="vessel (the condensate runs back into the liquid), or the outlet stream "
        "of the step the condensate leaves by.",
    )
    energy_port: str | None = Field(
        default=None,
        description="The step's energy port whose stream takes the condenser's duty (the heat "
        "it removes); none: the duty is reported, not written.",
        exclude_if=lambda value: value is None,
    )
    provenance: Provenance
    source: str = ""


class HeadSpace(Strict):
    """The vessel's head space (ADR 0071): the gas over the liquid, held at the vessel's
    pressure and saturated with the liquid's vapour. Its inert gas (the pad) enters by
    ``stream``, an inlet of the step that carries only ``vent.inerts`` (kmol/h of it: the head
    space's inert at the start, on the batch's basis), so that the head space's volume follows
    as ``V = n R T / ((1 - Y) P)`` and the vessel's as the liquid's plus that. As the liquid
    grows (a dose displaces it), its vapour pressure rises or it warms, the head space expels
    its gas, vapour-laden, by the vent; what is left of it at the end leaves by the vent too
    (with the next charge or the purge, without vapour)."""

    stream: str = Field(description="The inlet stream of the step that pads the head space.")
    provenance: Provenance
    source: str = ""


class HeatOfAbsorption(Strict):
    """The heat a vent gas releases as it dissolves in the batch's liquid (ADR 0071): per kmol
    dissolved (kJ/kmol = J/mol), negative when dissolving releases heat. A formed gas's share
    kept dissolved (``fraction`` below 1, or ``henry``) releases it as it forms; a dissolved gas
    that degasses by ``vapour.henry`` takes it back as it leaves. The reactions' heats stay on
    the gas basis."""

    values: dict[str, float] = Field(
        min_length=1, description="Vent gas -> kJ/kmol (J/mol) dissolved."
    )
    unit: Literal["kJ/kmol"] = "kJ/kmol"
    provenance: Provenance
    source: str = ""


class Vent(Strict):
    """The gas a batch or semi-batch gives off (ADR 0054): the listed ``components`` leave the
    liquid as they form, by the outlet ``stream`` (the step's other outlet is the liquid). They
    do not accumulate in the liquid and count in neither its volume nor its concentrations; a
    ``fraction`` below 1 leaves that share of what forms and keeps the rest dissolved.

    ADR 0062: ``henry`` gives a component's dissolved share from its solubility instead (the
    liquid at the end saturated at the gas's partial pressure; ``fraction`` stays for a
    component without one); ``vapour`` saturates the gas with the liquid's volatile components;
    a ``condenser`` cools it and returns the condensate."""

    stream: str = Field(description="The outlet stream of the step the gas leaves by.")
    components: list[str] = Field(
        default_factory=list,
        description="The components that leave the liquid as they form (at least one, or inerts).",
    )
    inerts: list[str] = Field(
        default_factory=list,
        description="Gases that never dissolve (ADR 0071): a dose's share of them passes "
        "straight through to the vent (a sweep or purge gas, the nitrogen of a dosed air), "
        "the head space holds them; each carries the liquid's vapour like a formed gas.",
        exclude_if=lambda value: not value,  # a vent's fingerprint stays as in 1.10.0
    )
    fraction: dict[str, float] = Field(
        default_factory=dict,
        description="Component -> the share of what forms that leaves (default 1).",
        exclude_if=lambda value: not value,
    )
    henry: dict[str, HenryConstant] = Field(
        default_factory=dict,
        description="Component -> its Henry's-law constant in the liquid (ADR 0062): the share "
        "that stays dissolved follows from it, instead of a fraction.",
        exclude_if=lambda value: not value,  # a vent's fingerprint stays as in 1.9.0
    )
    vapour: VentVapour | None = Field(
        default=None,
        description="The gas leaves saturated with the liquid's volatile components (ADR 0062).",
        exclude_if=lambda value: value is None,
    )
    condenser: VentCondenser | None = Field(
        default=None,
        description="A partial vent condenser: {temperature K, returns: vessel or a stream, "
        "energy_port} (ADR 0062; needs vapour).",
        exclude_if=lambda value: value is None,
    )
    head_space: HeadSpace | None = Field(
        default=None,
        description="The vessel's head space, padded with inerts by an inlet stream: the gas "
        "it expels carries the vapour (ADR 0071; needs inerts).",
        exclude_if=lambda value: value is None,
    )
    heat_of_absorption: HeatOfAbsorption | None = Field(
        default=None,
        description="Of a vent gas that dissolves: released by a formed gas's dissolved share, "
        "taken back by a gas that degasses (ADR 0071).",
        exclude_if=lambda value: value is None,
    )

    @model_validator(mode="after")
    def _shares(self) -> Vent:
        if not self.components and not self.inerts:
            raise ValueError("vent: give the components that form, or inerts, or both")
        if len(set(self.components)) != len(self.components):
            raise ValueError("vent.components: each component once")
        if len(set(self.inerts)) != len(self.inerts):
            raise ValueError("vent.inerts: each component once")
        if both := sorted(set(self.inerts) & set(self.components)):
            raise ValueError(
                "vent: a component that forms or an inert, not both: " + ", ".join(both)
            )
        if self.head_space is not None and not self.inerts:
            raise ValueError("vent.head_space holds inerts: give vent.inerts too")
        if self.vapour is not None and (
            both := sorted(set(self.vapour.components) & set(self.inerts))
        ):
            raise ValueError("vent.vapour.components: an inert is a gas: " + ", ".join(both))
        if self.vapour is not None and (
            both := sorted(set(self.vapour.henry) & {*self.components, *self.inerts})
        ):
            raise ValueError(
                "vent.vapour.henry: a vent component or inert is no dissolved gas that "
                "degasses (vent.henry keeps a formed gas dissolved): " + ", ".join(both)
            )
        if self.heat_of_absorption is not None:
            degassing = set(self.vapour.henry) if self.vapour is not None else set()
            if stray := sorted(
                set(self.heat_of_absorption.values) - set(self.components) - degassing
            ):
                raise ValueError(
                    "vent.heat_of_absorption of a component that neither forms nor degasses "
                    "(vent.components, vent.vapour.henry): " + ", ".join(stray)
                )
        if stray := sorted(set(self.fraction) - set(self.components)):
            raise ValueError("vent.fraction of a component not in components: " + ", ".join(stray))
        if any(not 0 < f <= 1 for f in self.fraction.values()):
            raise ValueError("vent.fraction: a share above 0, at most 1")
        if stray := sorted(set(self.henry) - set(self.components)):
            raise ValueError("vent.henry of a component not in components: " + ", ".join(stray))
        if both := sorted(set(self.henry) & set(self.fraction)):
            raise ValueError(
                "vent: henry or fraction for a component, not both: " + ", ".join(both)
            )
        if self.vapour is not None and (
            both := sorted(set(self.vapour.components) & set(self.components))
        ):
            raise ValueError(
                "vent.vapour.components: a vent component is a gas: " + ", ".join(both)
            )
        if self.condenser is not None and self.vapour is None:
            raise ValueError("vent.condenser condenses the vapour: give vent.vapour too")
        if self.condenser is not None and self.condenser.returns == self.stream:
            raise ValueError("vent.condenser.returns: the condensate's stream is not the vent's")
        return self

    def shares(self) -> dict[str, float]:
        """Component -> the share of what forms that leaves."""
        return {n: self.fraction.get(n, 1.0) for n in self.components}


class Batch(Strict):
    """A batch (``reactor: batch``; the model: :mod:`.stirred_tank`): the inlet is the charge
    (its flow the charge per hour), the outlet its composition when the batch ends, after
    ``time`` or at the ``target`` conversion; isothermal or adiabatic. A liquid batch keeps its
    composition's volume (ideal mixing), a gas batch its volume (the pressure changes).

    A semi-batch (``reactor: semibatch``, liquid) adds the ``dosing`` feeds to the charge; its
    ``time`` or ``target`` is the post-reaction after the last dose (neither: it ends with the
    dosing). A liquid batch or semi-batch with a ``vent`` gives off the vent's components as
    they form, by a second outlet."""

    time: float | None = Field(default=None, gt=0, description="s of reaction")
    target: BatchTarget | None = None
    heat: Literal["isothermal", "adiabatic", "reflux"] = Field(
        default="isothermal",
        description="isothermal (at the outlet's temperature, or a program), adiabatic, or "
        "reflux: a liquid held at its bubble point at the vessel's pressure, its vapour "
        "condensed and returned (ADR 0074).",
    )
    catalyst_loading: float | None = Field(
        default=None, gt=0, description="kg of catalyst per m3: rate laws per kg of catalyst."
    )
    dosing: list[Dosing] = Field(
        default_factory=list,
        description="reactor: semibatch: the dosed feeds.",
        exclude_if=lambda value: not value,  # a batch's fingerprint stays as it was
    )
    vent: Vent | None = Field(
        default=None,
        description="A liquid batch or semi-batch that gives off gas: {stream, components, "
        "fraction} (ADR 0054), with henry, vapour and a condenser (ADR 0062).",
        exclude_if=lambda value: value is None,  # an unvented batch's fingerprint stays
    )
    heat_up: bool = Field(
        default=False,
        description="An isothermal batch or semi-batch: count the charge's heat-up from its "
        "inlet temperature to the batch's in the model's duty (ADR 0063); default: the model "
        "holds the batch at its temperature from the start and leaves it to the recipe.",
        exclude_if=lambda value: not value,  # a batch's fingerprint stays as it was
    )
    heat_up_port: str | None = Field(
        default=None,
        description="With heat_up: the energy port whose stream carries the charge's heat-up "
        "and the vessel's metal (steam for the warm-up), apart from the rest of the model's "
        "duty on energy_port (the reaction's cooling water; ADR 0075).",
        exclude_if=lambda value: value is None,  # a batch's fingerprint stays as it was
    )
    heat_of_solution: HeatOfSolution | None = Field(
        default=None,
        description="An isothermal batch or semi-batch: the heat the charge's components take "
        "up (or release) as they dissolve when charged, a solid's heat of solution, per kmol "
        "charged; in the model's duty, not in its peak cooling duty or the screening (ADR "
        "0075).",
        exclude_if=lambda value: value is None,  # a batch's fingerprint stays as it was
    )
    agitator_power: AgitatorPower | None = Field(
        default=None,
        description="An isothermal batch or semi-batch: the agitator's power that ends as heat "
        "in the content while the model runs (its dosing and reaction time); in the model's "
        "duty and the recipe's peak duty (ADR 0075).",
        exclude_if=lambda value: value is None,  # a batch's fingerprint stays as it was
    )
    initiation: Initiation | None = Field(
        default=None,
        description="An induction period: the rate laws held back until the reaction "
        "initiates (ADR 0074).",
        exclude_if=lambda value: value is None,
    )
    program: TemperatureProgram | None = Field(
        default=None,
        description="An isothermal batch's temperature programme: {points: [(s, K)]} (ADR 0074).",
        exclude_if=lambda value: value is None,
    )
    solids: dict[str, SolidPhase] = Field(
        default_factory=dict,
        description="Component -> its solid phase: carried out of the liquid, with its "
        "particles for a surface rate law (ADR 0074).",
        exclude_if=lambda value: not value,
    )
    light: Light | None = Field(
        default=None,
        description="The light of photochemical rate laws: lamp power, wavelength, absorber "
        "(ADR 0074).",
        exclude_if=lambda value: value is None,
    )
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _end(self) -> Batch:
        if self.time is not None and self.target is not None:
            raise ValueError("give time or target, one of them")
        if self.heat_up and self.heat == "adiabatic":
            raise ValueError("heat_up: an isothermal batch (an adiabatic one exchanges no heat)")
        if self.heat_up_port is not None and not self.heat_up:
            raise ValueError("heat_up_port: the charge's heat-up's stream, with heat_up: true")
        if self.heat == "adiabatic" and (
            self.heat_of_solution is not None or self.agitator_power is not None
        ):
            raise ValueError(
                "heat_of_solution and agitator_power: an isothermal batch (an adiabatic one's "
                "charge temperature is the one after it dissolved; it exchanges no heat)"
            )
        if not self.dosing and self.time is None and self.target is None:
            raise ValueError("give time or target, one of them")
        streams = [d.stream for d in self.dosing]
        if len(set(streams)) != len(streams):
            raise ValueError("dosing: each stream once")
        if self.program is not None and self.heat != "isothermal":
            raise ValueError("program: an isothermal batch (heat: isothermal)")
        if self.heat_up and self.heat == "reflux":
            raise ValueError("heat_up: an isothermal batch (at reflux it starts at its boil)")
        if self.initiation is None and any(d.after_initiation for d in self.dosing):
            raise ValueError("dosing.after_initiation: give batch.initiation")
        on_demand = [d for d in self.dosing if d.on_demand is not None]
        if len(on_demand) > 1:
            raise ValueError("dosing.on_demand: one gas fed on demand (ADR 0087)")
        alone = on_demand and len(on_demand) == len(self.dosing)
        if alone and self.time is None and self.target is None:
            raise ValueError("a gas fed on demand alone: give time or target, one of them")
        if on_demand and self.heat != "isothermal":
            raise ValueError("dosing.on_demand: an isothermal batch (ADR 0087)")
        return self

    def segments(self, dosing: Dosing) -> list[tuple[float, float, float]]:
        """(start s, end s, share) of *dosing*'s segments after the charge: from its start, or
        from the initiation with ``after_initiation`` (ADR 0074)."""
        found = dosing.segments()
        if dosing.after_initiation and self.initiation is not None:
            shift = self.initiation.time
            found = [(a + shift, b + shift, s) for a, b, s in found]
        return found

    def dosing_end(self) -> float:
        """s: when the last dose ends (0 without dosing)."""
        return max((b for d in self.dosing for _, b, _ in self.segments(d)), default=0.0)


class SelectivityUncertainty(Strict):
    """The uncertainty of a ``selectivity:``'s figures, each relative to its value: sampled by
    cheme process reactor-uncertainty, never part of an outlet's fingerprint."""

    conversion: Uncertainty | None = Field(default=None, description="Of the key's conversion.")
    products: dict[str, Uncertainty] = Field(
        default_factory=dict, description="Product id -> the uncertainty of its selectivity."
    )


class Selectivity(Strict):
    """A conversion reactor given as reported: the per-pass ``conversion`` of the ``key``
    component and the molar selectivity to each product, ``F_p formed / F_key converted``. The
    extents of the reactions follow (series and parallel side reactions in one step)."""

    key: str = Field(description="The component converted (a reactant of the reactions).")
    conversion: float = Field(gt=0, le=1, description="Per pass, of the key's inlet flow.")
    products: dict[str, float] = Field(
        min_length=1, description="Product id -> kmol formed per kmol of the key converted."
    )
    provenance: Provenance
    source: str = ""
    uncertainty: SelectivityUncertainty | None = Field(
        default=None,
        description="Of the conversion and the selectivities, e.g. {conversion: {gsd2: 1.1}, "
        "products: {B: {distribution: triangular, low: 0.9, high: 1.1}}}: sampled by cheme "
        "process reactor-uncertainty.",
        exclude_if=lambda value: value is None,
    )

    @model_validator(mode="after")
    def _positive(self) -> Selectivity:
        if any(v < 0 for v in self.products.values()):
            raise ValueError("a selectivity is not negative")
        uncertain = self.uncertainty.products if self.uncertainty is not None else {}
        if stray := [p for p in uncertain if p not in self.products]:
            raise ValueError(
                "an uncertainty of a selectivity not given: " + ", ".join(sorted(stray))
            )
        return self


class Decomposition(Strict):
    """Measured decomposition kinetics of the reaction mass (DSC, ARC; ADR 0088), from which
    ``cheme process reactor-hazards`` calculates TMRad(T) = cp R T^2 / (q(T) Ea) and TD24
    (Townsend and Tou 1980; Stoessel 2008): adiabatic, zero order, the heat release rate
    ``q(T) = w dH_d A exp(-Ea/(R T))`` or ``w q_ref exp(-Ea/R (1/T - 1/T_ref))``."""

    onset: float | None = Field(
        default=None,
        gt=0,
        description="K: the onset temperature of the exotherm as measured (state the scan rate "
        "or the ARC sensitivity in source); a TD24 at or above it is refused as inconsistent.",
    )
    dH_d: float | None = Field(
        default=None,
        gt=0,
        description="kJ/kg of the tested sample: the decomposition energy released (positive, "
        "as DSC reports it in J/g).",
    )
    Ea: float | None = Field(
        default=None, gt=0, description="kJ/mol: the apparent activation energy."
    )
    A: float | None = Field(
        default=None,
        gt=0,
        description="1/s: the zero-order pre-exponential factor of the conversion rate (with "
        "dH_d); or give q_ref at T_ref.",
    )
    q_ref: float | None = Field(
        default=None,
        gt=0,
        description="W/kg of the tested sample: the heat release rate measured at T_ref.",
    )
    T_ref: float | None = Field(default=None, gt=0, description="K: where q_ref was measured.")
    order: Literal["zero"] = Field(
        default="zero",
        description="The kinetic model: zero (the TMRad formula's; neglecting the consumption "
        "of the decomposing material shortens the TMRad, on the safe side).",
    )
    cp: float | None = Field(
        default=None,
        gt=0,
        description="kJ/(kg K): the specific heat capacity of the reaction mass.",
    )
    mass_fraction: float = Field(
        default=1.0,
        gt=0,
        le=1,
        description="The tested sample's mass share of the reaction mass (default 1: the "
        "sample is the reaction mass); the heat release scales with it.",
    )
    provenance: Provenance
    source: str = ""


class ReactionHazard(Strict):
    """What the thermal screening of a reactor (``cheme process reactor-hazards``) needs beyond
    the reactions: the decomposition and the technical limit, from calorimetry and the design."""

    td24: float | None = Field(
        default=None,
        gt=0,
        description="K: the temperature at which the decomposition's adiabatic time to maximum "
        "rate is 24 h (DSC, ARC; never estimated here). With decomposition as well, this "
        "value is used and a calculated TD24 that disagrees is reported.",
    )
    decomposition: Decomposition | None = Field(
        default=None,
        description="Measured decomposition kinetics (DSC, ARC): TD24 is calculated from them "
        "where td24 is not given (ADR 0088).",
        exclude_if=lambda value: value is None,
    )
    mtt: float | None = Field(
        default=None,
        gt=0,
        description="K: the maximum technical temperature (the boiling point at the reactor's "
        "pressure, a relief set temperature); default: the lowest boiling point of the "
        "liquid's components at the reactor's pressure (the normal boiling point at about "
        "atmospheric pressure, else Clausius-Clapeyron with heat_of_vaporization), leaving "
        "out a batch's vent components and inerts (and a head space's pad), a dosed gas and "
        "dissolved gases (a minor share of the liquid boiling below the process temperature, "
        "or a vent.vapour.henry gas; ADR 0058, 0071), and counting a product a counted "
        "reaction forms in the liquid (ADR 0069); hazard.mtt_from: bubble-point takes the "
        "content's bubble point instead.",
    )
    reactions: list[str] = Field(
        default_factory=list,
        description="The reactions of the step whose heat sets dT_ad and the MTSR (each run to "
        "completion, the largest counts), e.g. the main reaction without a slow side reaction "
        "(ADR 0058). Default: every reaction.",
        exclude_if=lambda value: not value,  # a reactor's dump stays as it was
    )
    vent_capacity: float | None = Field(
        default=None,
        gt=0,
        description="m3/h of gas the vent and its line pass at the vessel's pressure, from the "
        "vent sizing: compared with the gas a vented batch gives off at the MTSR (ADR 0058), "
        "for a semi-batch the larger of that and its largest release over the batch, and with "
        "a content's boil-up where it boils at the MTSR (ADR 0069).",
        exclude_if=lambda value: value is None,
    )
    potential: Literal["largest", "network"] | None = Field(
        default=None,
        description="How the counted reactions' heat sets dT_ad and the MTSR: largest (the "
        "default: each reaction alone run to completion, the largest counts) or network (the "
        "largest heat any forward extents of the counted reactions together release from the "
        "content: a consecutive reaction on a product counts, ADR 0069).",
        exclude_if=lambda value: value is None,
    )
    mtt_from: Literal["boiling-points", "bubble-point"] | None = Field(
        default=None,
        description="The default MTT without mtt: boiling-points (the default: the lowest "
        "boiling point of what boils in the liquid, ADR 0058) or bubble-point (the content's "
        "bubble point at the vessel's pressure from the components' vapour_pressure, else "
        "normal_boiling_point and heat_of_vaporization; the lower of the worst moment's "
        "content and the content once the reaction setting the MTSR ran to completion, "
        "ADR 0069).",
        exclude_if=lambda value: value is None,
    )
    provenance: Provenance
    source: str = ""


class Reacting(Strict):
    """What blocks and steps say about the reactions taking place in them."""

    reactions: list[str] = Field(
        default_factory=list,
        description="Reaction ids of process/reactions.yaml that take place here: the balance "
        "is reactive (elements and extents instead of components).",
    )
    conversion: dict[str, float] = Field(
        default_factory=dict,
        description="Reaction id -> conversion of its key component here, instead of the "
        "reaction's own conversion (cheme process propagate).",
    )
    reactor: (
        Literal["conversion", "equilibrium", "gibbs", "pfr", "cstr", "batch", "semibatch"] | None
    ) = Field(
        default=None,
        description="How cheme process propagate solves the outlet: conversion (of each "
        "reaction's key component), equilibrium (of the reactions, ideal gas, at the outlet's "
        "temperature and pressure), gibbs (every reaction among the stream's components) or "
        "pfr (a fixed bed: the reactions' rate laws along its bed), cstr (stirred tanks: the "
        "rate laws at the outlet), batch (the rate laws over the batch time) or semibatch (a "
        "batch with feeds dosed into its charge: batch.dosing); none: conversion when every "
        "reaction has one.",
    )
    bed: Bed | None = Field(default=None, description="reactor: pfr: the catalyst bed.")
    tank: Tank | None = Field(default=None, description="reactor: cstr: the tank(s).")
    hazard: ReactionHazard | None = Field(
        default=None, description="TD24 and MTT for the thermal screening of the reactor."
    )
    selectivity: Selectivity | None = Field(
        default=None,
        description="A conversion reactor by the key's conversion and the selectivities to its "
        "products (instead of a conversion per reaction).",
    )
    batch: Batch | None = Field(default=None, description="reactor: batch or semibatch: the batch.")
    catalyst: str | None = Field(
        default=None, description="The catalyst its bed holds: an id of process/catalysts.yaml."
    )
    fugacity: Literal["ideal", "peng_robinson"] = Field(
        default="ideal",
        description="Equilibrium and Gibbs reactors: the gas as ideal, or with Peng-Robinson "
        "fugacity coefficients (the components' critical constants) for high pressures.",
    )
    approach: float = Field(
        default=0.0,
        description="Equilibrium and Gibbs reactors: K is taken at the outlet temperature plus "
        "this approach, K (positive: less conversion of an exothermic reaction).",
    )


class SaltingOut(Strict):
    """The Setschenow correction of a pure-solvent solubility for the spectator solutes of the
    mother liquor: ``log10(s0 / s) = sum_i k_i m_i`` (``log: ln``: the natural logarithm), with
    ``m_i`` the molality of spectator ``i`` in the mother liquor (mol per kg of free solvent)
    and ``k_i`` its coefficient on the molal scale (kg/mol; a molar-scale constant in L/mol is
    converted with its source's liquor density beforehand)."""

    coefficients: dict[str, float] = Field(
        min_length=1,
        description="Spectator id -> k_i (kg/mol, positive salting out, negative salting in); "
        "every spectator of the crystallizer once, 0 stated where it has no effect.",
    )
    log: Literal["log10", "ln"] = "log10"
    provenance: Provenance
    source: str = ""


class SolubilityTransfer(Strict):
    """The transfer of one solubility point to the crystallizer's temperature (ADR 0076): the
    temperature dependence of an ideal solution's solubility at a constant heat of solution,
    ``ln(x / x0) = -(dH_sol / R) (1 / T - 1 / T0)``, on the solute's mole fraction ``x`` in the
    solute and its solvent. The value it gives is not a measurement at the operating
    conditions, and the report says so."""

    heat_of_solution: float = Field(
        description="kJ/kmol (J/mol) of solute dissolved at infinite dilution, the partial molar "
        "enthalpy of the dissolved solute less the crystal's: positive when dissolving takes "
        "heat (the solubility rises with temperature); 0 states no temperature dependence."
    )
    unit: Literal["kJ/kmol"] = "kJ/kmol"
    provenance: Provenance
    source: str = ""


class LiquorComposition(Strict):
    """The mother liquor a ``measured_in: mother_liquor`` solubility was measured in (ADR 0076):
    each named spectator's mass fraction in the saturated liquor (solute, solvent and
    spectators), as its source states. ``cheme process crystallizers`` compares the solved
    mother liquor with it (``cheme.process-crystallizer-liquor``)."""

    mass_fraction: dict[str, float] = Field(
        min_length=1, description="Spectator id -> its mass fraction in the source's liquor."
    )
    tolerance: float = Field(
        gt=0, description="Relative: how far the solved liquor may differ before it is reported."
    )
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _fractions(self) -> LiquorComposition:
        values = self.mass_fraction.values()
        if any(not 0 <= v < 1 for v in values) or sum(values) >= 1:
            raise ValueError("liquor.mass_fraction: each in [0, 1), together below 1")
        return self


class JouybanAcree(Strict):
    """The Jouyban-Acree model of a solubility in a binary solvent mixture (Jouyban 2008, J.
    Pharm. Pharm. Sci. 11(1):32-58): ``ln s_m = f1 ln s1 + f2 ln s2 + (f1 f2 / T) sum_i J_i
    (f1 - f2)^i``, with ``f1`` the antisolvent's mass fraction in the solute-free solvent
    mixture, ``f2 = 1 - f1``, ``s1`` and ``s2`` the solubilities in the neat antisolvent and the
    neat solvent at ``T`` (the table's columns at fractions 1 and 0) and ``J_i`` in K, fitted on
    the table's unit (ADR 0091). A source whose solvent 1 is water (the solvent here) gives the
    odd ``J_i`` with the opposite sign."""

    constants: list[float] = Field(
        min_length=1, max_length=3, description="J0, J1, J2 in K (J1 and J2 may be left out)."
    )
    provenance: Provenance
    source: str = ""


class SolubilityTable(Strict):
    """A solubility in a solvent mixture over temperature and the antisolvent's mass fraction
    on a solute-free basis (ADR 0091): ``values[i][j]`` at ``temperatures[i]`` and
    ``fractions[j]``, in the solubility's ``unit`` per kg of the solute-free solvent mixture
    (solvent and antisolvent). Interpolated bilinearly inside the data, or across the
    fractions by ``jouyban_acree:``; outside the data it is refused, never extrapolated."""

    antisolvent: str = Field(
        description="The antisolvent (a spectator of the crystallizer, carried in its liquor)."
    )
    temperatures: list[float] = Field(min_length=2, description="K, strictly increasing.")
    fractions: list[float] = Field(
        min_length=2,
        description="The antisolvent's mass fraction in the solute-free solvent mixture, "
        "strictly increasing in [0, 1].",
    )
    values: list[list[float]] = Field(
        description="One row per temperature, one value per fraction."
    )
    jouyban_acree: JouybanAcree | None = Field(
        default=None,
        description="Across the fractions by the Jouyban-Acree model on the neat solvents' "
        "columns (fractions 0 and 1) instead of linearly.",
        exclude_if=lambda value: value is None,
    )

    @model_validator(mode="after")
    def _grid(self) -> SolubilityTable:
        t, w = self.temperatures, self.fractions
        if any(x <= 0 for x in t) or t != sorted(set(t)):
            raise ValueError("table.temperatures: K, positive and strictly increasing")
        if any(not 0 <= x <= 1 for x in w) or w != sorted(set(w)):
            raise ValueError("table.fractions: in [0, 1] and strictly increasing")
        if len(self.values) != len(t) or any(len(row) != len(w) for row in self.values):
            raise ValueError("table.values: one row per temperature, one value per fraction")
        if any(v <= 0 for row in self.values for v in row):
            raise ValueError("table.values: positive")
        if self.jouyban_acree is not None and (w[0] != 0 or w[-1] != 1):
            raise ValueError(
                "table.jouyban_acree: needs the neat solvents' columns (fractions 0 and 1)"
            )
        return self


class Solubility(Strict):
    """The solubility of a crystallizer's solute in its solvent: ``points`` (temperature in K,
    value), interpolated linearly at the crystallizer's temperature and never extrapolated, or
    one ``value`` that holds at the crystallizer's conditions as stated by its source (the
    saturated mother liquor; no temperature dependence claimed). One point away from the
    crystallizer's temperature is refused unless ``transfer:`` states how it is carried there
    (ADR 0076).

    With spectator solutes (``crystallizer.spectators``), the solubility is either measured in
    that mother liquor (``measured_in: mother_liquor``) or the pure solvent's corrected by a
    ``salting_out:`` (Setschenow) coefficient per spectator; a pure-solvent value alone is
    refused (``cheme.process-crystallizer``).

    In a solvent mixture (an antisolvent, ADR 0091) a ``table:`` over temperature and the
    antisolvent's solute-free mass fraction replaces the points; the solvent is then the
    solute-free mixture."""

    unit: Literal["kg/kg_solvent", "mass_fraction", "kg/kg_liquor", "mol/kg_solvent"] = Field(
        description="kg of anhydrous solute per kg of solvent (g/100 g divided by 100), the "
        "solute's mass fraction in the saturated solution (spectators included), or kg per kg "
        "of solute-free liquor (solvent plus spectators; measured_in: mother_liquor); "
        "mol/kg_solvent (molality, with a table only)."
    )
    points: list[tuple[float, float]] = Field(
        default_factory=list, description="(K, value) pairs, increasing in temperature."
    )
    value: float | None = Field(default=None, gt=0)
    measured_in: Literal["pure_solvent", "mother_liquor"] = Field(
        default="pure_solvent",
        description="Where the data were measured: in the pure solvent, or in the crystallizer's "
        "mother liquor with its spectator solutes (at the composition its source states).",
        exclude_if=lambda value: value == "pure_solvent",  # fingerprints stay as they were
    )
    salting_out: SaltingOut | None = Field(
        default=None,
        description="Setschenow coefficients that correct the pure-solvent data for the "
        "spectators' molality in the mother liquor.",
        exclude_if=lambda value: value is None,
    )
    transfer: SolubilityTransfer | None = Field(
        default=None,
        description="One point carried to the crystallizer's temperature (van 't Hoff, an "
        "ideal solution at a constant heat of solution); reported as not at the operating "
        "conditions.",
        exclude_if=lambda value: value is None,  # fingerprints stay as they were
    )
    liquor: LiquorComposition | None = Field(
        default=None,
        description="measured_in: mother_liquor: the composition of the liquor the data were "
        "measured in, compared with the solved mother liquor.",
        exclude_if=lambda value: value is None,
    )
    table: SolubilityTable | None = Field(
        default=None,
        description="Over temperature and the antisolvent's solute-free mass fraction, in a "
        "solvent mixture (ADR 0091).",
        exclude_if=lambda value: value is None,
    )
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _form(self) -> Solubility:
        if sum((bool(self.points), self.value is not None, self.table is not None)) != 1:
            raise ValueError("give points, value or table, one of them")
        if self.unit == "mol/kg_solvent" and self.table is None:
            raise ValueError("unit mol/kg_solvent: with a table: only")
        if self.table is not None and (
            self.unit == "kg/kg_liquor"
            or self.measured_in != "pure_solvent"
            or self.salting_out is not None
            or self.transfer is not None
        ):
            raise ValueError(
                "table: is measured in the solute-free solvent mixture: unit kg/kg_solvent, "
                "mol/kg_solvent or mass_fraction, and no measured_in, salting_out or transfer"
            )
        if self.transfer is not None and len(self.points) != 1:
            raise ValueError(
                "transfer: carries one point (points: [[K, value]]) to the crystallizer's "
                "temperature; a value has no temperature, several points are interpolated"
            )
        if self.transfer is not None and self.measured_in != "pure_solvent":
            raise ValueError(
                "transfer: works on the solute's mole fraction in its solvent: a pure-solvent "
                "solubility (correct it for the liquor with salting_out:)"
            )
        if self.liquor is not None and self.measured_in != "mother_liquor":
            raise ValueError("liquor: is the liquor of data measured_in: mother_liquor")
        if self.unit == "kg/kg_liquor" and self.measured_in != "mother_liquor":
            raise ValueError(
                "unit kg/kg_liquor: data measured in the mother liquor (measured_in: mother_liquor)"
            )
        if self.salting_out is not None and self.measured_in != "pure_solvent":
            raise ValueError(
                "salting_out corrects pure-solvent data: not with measured_in: "
                "mother_liquor (the liquor's data already hold the spectators)"
            )
        temperatures = [t for t, _ in self.points]
        if any(t <= 0 for t in temperatures) or temperatures != sorted(set(temperatures)):
            raise ValueError("points: temperatures in K, positive and strictly increasing")
        values = [v for _, v in self.points] + ([self.value] if self.value is not None else [])
        values += [v for row in self.table.values for v in row] if self.table is not None else []
        if any(v <= 0 for v in values):
            raise ValueError("solubility values must be positive")
        if self.unit == "mass_fraction" and any(v >= 1 for v in values):
            raise ValueError("a mass fraction solubility must be below 1")
        return self


class ImposedYield(Strict):
    """The fraction of the anhydrous solute entering the crystallizer that crystallizes,
    specified (an empirical or vendor yield), not predicted."""

    value: float = Field(ge=0, lt=1)
    provenance: Provenance
    source: str = ""


class Evaporation(Strict):
    """Solvent removed as vapour before or in the crystallizer, one of: ``flow`` (kg/h),
    ``feed_fraction`` (of the crystallizer feed's total mass), ``solvent_fraction`` (of the
    feed's solvent) or ``concentration`` (the solute's mass fraction in the liquid after
    evaporation, crystals not yet formed)."""

    flow: float | None = Field(default=None, ge=0, description="kg/h of solvent")
    feed_fraction: float | None = Field(default=None, ge=0, lt=1)
    solvent_fraction: float | None = Field(default=None, ge=0, lt=1)
    concentration: float | None = Field(default=None, gt=0, lt=1)
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _one(self) -> Evaporation:
        given = [
            n
            for n in ("flow", "feed_fraction", "solvent_fraction", "concentration")
            if getattr(self, n) is not None
        ]
        if len(given) != 1:
            raise ValueError("give one of flow, feed_fraction, solvent_fraction or concentration")
        return self


class CakeLiquid(Strict):
    """The liquid (mother liquor) held in a filter or centrifuge cake."""

    value: float = Field(ge=0)
    basis: Literal["mass_fraction", "per_kg_solid"] = Field(
        description="mass_fraction: liquid over the wet cake's mass (below 1); per_kg_solid: kg "
        "of liquid per kg of dry solid."
    )

    @model_validator(mode="after")
    def _range(self) -> CakeLiquid:
        if self.basis == "mass_fraction" and self.value >= 1:
            raise ValueError("a cake liquid mass fraction must be below 1")
        return self


class Filtration(Strict):
    """A constant-pressure cake filtration (Ruth): the time to pass one batch's filtrate,
    ``t = mu (alpha M V / (2 A^2) + R_m V / A) / dP`` with M the dry solid of the cake and V
    the filtrate's volume per batch (:mod:`.dryer`; ``filter`` ``from:`` this step in
    ``process/recipe.yaml``). The split itself stays the specified one."""

    specific_cake_resistance: float = Field(gt=0, description="alpha, m/kg (incompressible)")
    medium_resistance: float = Field(default=0.0, ge=0, description="R_m, 1/m")
    pressure_difference: float = Field(gt=0, description="kPa across cake and medium")
    viscosity: float = Field(gt=0, description="mPa s of the filtrate")
    filtrate_density: float | None = Field(
        default=None, gt=0, description="kg/m3; default: the components' liquid_molar_volume"
    )
    area: float | None = Field(
        default=None, gt=0, description="m2; default: the recipe vessel's bottom (a Nutsche)"
    )
    provenance: Provenance
    source: str = ""


class WashDissolution(Strict):
    """The crystals a cake wash dissolves (ADR 0076): the wash leaves the cake at
    ``saturation`` of its solubility (1: saturated, the upper bound of the loss), the
    ``crystal`` going into its dissolved ``solute`` (the same formula: an anhydrous crystal)
    until the crystals are gone. The ``solubility`` is per kg of the wash liquid as fed
    (``kg/kg_solvent``, its solvent the wash liquid) or the solute's mass fraction in the
    saturated wash, at the wash's ``temperature``."""

    crystal: str = Field(description="The solid component that dissolves (phase: solid).")
    solute: str = Field(description="The dissolved component it becomes (the same formula).")
    solubility: Solubility
    temperature: float | None = Field(
        default=None, gt=0, description="K of the wash (needed for solubility points)"
    )
    saturation: float = Field(
        default=1.0,
        gt=0,
        le=1,
        description="The wash filtrate's approach to the solubility: 1 saturated (an upper "
        "bound of the loss), less where the contact is short.",
    )
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _data(self) -> WashDissolution:
        sol = self.solubility
        if sol.unit == "kg/kg_liquor" or sol.measured_in != "pure_solvent":
            raise ValueError(
                "wash dissolution: a solubility in the wash liquid (kg/kg_solvent or "
                "mass_fraction, measured_in: pure_solvent)"
            )
        if sol.salting_out is not None:
            raise ValueError("wash dissolution: no salting_out (the wash holds no spectators)")
        if sol.points and self.temperature is None:
            raise ValueError("wash dissolution: solubility points need the wash's temperature")
        return self


class CakeWash(Strict):
    """A displacement wash of the cake on the filter (ADR 0076): the wash liquid enters by the
    step's material inlet ``port``, passes through the cake and displaces its liquor. The
    fraction of the unwashed cake's liquor left in the washed cake is ``R = (1 - E)^n``, with
    ``E`` the wash ``efficiency`` and ``n`` the mass wash ratio (kg of wash per kg of liquor
    in the unwashed cake); the washed cake holds ``cake_liquid`` (default: the separation's),
    the rest of it wash liquid. With ``dissolution:`` the wash dissolves crystals on its way."""

    port: str = Field(description="The step's material inlet port of the wash liquid.")
    efficiency: float = Field(
        gt=0, lt=1, description="E: the wash efficiency per unit mass wash ratio."
    )
    cake_liquid: CakeLiquid | None = Field(
        default=None,
        description="The liquid the washed cake holds; default the separation's cake_liquid.",
        exclude_if=lambda value: value is None,
    )
    dissolution: WashDissolution | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    provenance: Provenance
    source: str = ""


class SecondLiquid(Strict):
    """A second liquid phase in a slurry (ADR 0076): an oil of the listed ``components``, apart
    from the liquor. A filter's cake holds its own ``cake_liquid`` of it (per kg of solid, or
    its mass fraction of the wet cake); a crystallizer leaves them out of its mother liquor
    (its solubility basis and the salting-out molality)."""

    components: list[str] = Field(min_length=1)
    cake_liquid: CakeLiquid | None = Field(
        default=None,
        description="A filter's: the second liquid the cake holds (required in a filter).",
        exclude_if=lambda value: value is None,
    )
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _once(self) -> SecondLiquid:
        if len(set(self.components)) != len(self.components):
            raise ValueError("second_liquid.components: each once")
        return self


class SolidSeparation(Strict):
    """A filter or centrifuge: the fraction of the solid that reaches the cake and the liquid
    the cake holds, specified (no filtration or centrifuge model); the liquid divides with the
    same composition between cake and filtrate. ``outlets`` maps ``cake`` and ``filtrate`` to
    the step's outlet ports (inside a ``crystallizer:``, the crystallizer's own outlets); with a
    ``wash:``, ``wash_filtrate`` may name the outlet of the wash filtrate (else it joins the
    filtrate)."""

    solid_recovery: float = Field(gt=0, le=1, description="Fraction of the solid to the cake.")
    cake_liquid: CakeLiquid
    outlets: dict[Literal["cake", "filtrate", "wash_filtrate"], str] = Field(default_factory=dict)
    provenance: Provenance
    source: str = ""
    filtration: Filtration | None = Field(
        default=None,
        description="The filtration time of a batch (Ruth), for a recipe's filter from:.",
        exclude_if=lambda value: value is None,  # a filter's fingerprint stays as it was
    )
    wash: CakeWash | None = Field(
        default=None,
        description="A displacement wash of the cake, with the wash's dissolution (ADR 0076).",
        exclude_if=lambda value: value is None,
    )
    second_liquid: SecondLiquid | None = Field(
        default=None,
        description="An oil apart from the liquor, held in the cake by its own cake_liquid.",
        exclude_if=lambda value: value is None,
    )

    @model_validator(mode="after")
    def _wash(self) -> SolidSeparation:
        if "wash_filtrate" in self.outlets and self.wash is None:
            raise ValueError("outlets.wash_filtrate: needs wash:")
        if self.second_liquid is not None and self.second_liquid.cake_liquid is None:
            raise ValueError("second_liquid: a filter needs its cake_liquid")
        if self.second_liquid is not None and self.wash is not None:
            raise ValueError("wash: of a cake that holds a second liquid is not modelled")
        return self


class MotherLiquorRecycle(Strict):
    """The fraction of the filtrate returned to the crystallizer's feed (before evaporation);
    the rest leaves as the purge."""

    fraction: float = Field(ge=0, le=1)
    provenance: Provenance
    source: str = ""


class CrystallizerEnergy(Strict):
    """Data of the crystallizer's lumped energy balance, from the feed's temperature to the
    crystallizer's (every outlet leaves at it)."""

    heat_capacity: float = Field(gt=0, description="kJ/(kg K) of the feed solution, constant")
    heat_of_crystallization: float = Field(
        description="kJ per kg of crystal formed, at the crystallizer's temperature: the "
        "enthalpy change, negative when crystallization releases heat."
    )
    latent_heat: float | None = Field(
        default=None, gt=0, description="kJ per kg of solvent evaporated (with evaporation)"
    )
    feed_temperature: float | None = Field(
        default=None, gt=0, description="K; default: the inlet stream's temperature"
    )
    provenance: Provenance
    source: str = ""


class Crystallizer(Strict):
    """A cooling or evaporative crystallizer for one solute in one solvent (the model:
    :mod:`.crystallization`; no population balance, no kinetics): the crystals are the solid
    component ``crystal`` (``phase: solid``; a hydrate's formula is the solute's plus n
    solvent). ``basis: solubility`` predicts the yield from the solubility at ``temperature``
    (the mother liquor leaves saturated); ``basis: yield`` imposes it. With ``separation`` a
    filter or centrifuge follows (outlets ``cake`` and ``mother_liquor``), else one ``slurry``
    outlet; ``recycle`` returns part of the filtrate to the feed. ``spectators`` are other
    dissolved components carried unchanged (a precipitation from a reaction liquor); its
    inlets are taken together (a reslurry wash: the cake and the wash liquid)."""

    solute: str = Field(description="The dissolved component that crystallizes.")
    solvent: str
    crystal: str = Field(description="The solid component formed (phase: solid).")
    basis: Literal["solubility", "yield"]
    temperature: float | None = Field(
        default=None, gt=0, description="K, the crystallizer's (the mother liquor's)"
    )
    solubility: Solubility | None = None
    yield_: ImposedYield | None = Field(default=None, alias="yield")
    evaporation: Evaporation | None = None
    separation: SolidSeparation | None = None
    recycle: MotherLiquorRecycle | None = None
    energy: CrystallizerEnergy | None = None
    spectators: list[str] = Field(
        default_factory=list,
        description="Dissolved components besides the solute and solvent (salts, base, "
        "unreacted reagent): carried unchanged in the mother liquor, never crystallized or "
        "evaporated; the solubility then needs measured_in: mother_liquor or salting_out:.",
        exclude_if=lambda value: not value,  # a single-solute crystallizer's fingerprint stays
    )
    second_liquid: SecondLiquid | None = Field(
        default=None,
        description="Spectators that form a liquid phase of their own (an oil): carried "
        "unchanged, left out of the mother liquor's solubility basis and molality (ADR 0076).",
        exclude_if=lambda value: value is None,
    )
    outlets: dict[Literal["slurry", "cake", "mother_liquor", "vapour"], str] = Field(
        description="Role -> the step's outlet port."
    )

    @model_validator(mode="after")
    def _consistent(self) -> Crystallizer:
        if self.basis == "solubility" and self.solubility is None:
            raise ValueError("basis: solubility needs solubility:")
        if self.basis == "yield" and self.yield_ is None:
            raise ValueError("basis: yield needs yield:")
        if (
            self.solubility is not None
            and (self.solubility.points or self.solubility.table is not None)
            and self.temperature is None
        ):
            raise ValueError("solubility points need the crystallizer's temperature:")
        if self.recycle is not None and self.separation is None:
            raise ValueError("recycle: needs separation: (the filtrate is what is recycled)")
        if self.separation is not None and self.separation.outlets:
            raise ValueError(
                "separation.outlets: inside a crystallizer the outlets are the crystallizer's "
                "(cake, mother_liquor)"
            )
        if self.separation is not None and (
            self.separation.wash is not None or self.separation.second_liquid is not None
        ):
            raise ValueError(
                "separation: a crystallizer's own filter has no wash: or second_liquid: (give "
                "them to a solid_separation: step of its own)"
            )
        roles = set(self.outlets)
        want = {"cake", "mother_liquor"} if self.separation is not None else {"slurry"}
        if self.evaporation is not None:
            want.add("vapour")
        if roles != want:
            raise ValueError(f"outlets: give exactly {', '.join(sorted(want))}")
        if len({self.solute, self.solvent, self.crystal}) != 3:
            raise ValueError("solute, solvent and crystal must be three different components")
        if len(set(self.spectators)) != len(self.spectators) or {
            self.solute,
            self.solvent,
            self.crystal,
        } & set(self.spectators):
            raise ValueError("spectators: each once, none the solute, solvent or crystal")
        oil = set(self.second_liquid.components) if self.second_liquid is not None else set()
        if oil - set(self.spectators):
            raise ValueError("second_liquid.components: spectators of the crystallizer")
        if self.second_liquid is not None and self.second_liquid.cake_liquid is not None:
            raise ValueError(
                "second_liquid.cake_liquid: a filter's (solid_separation:); a crystallizer's "
                "own separation divides the liquid with one composition"
            )
        salting = self.solubility.salting_out if self.solubility is not None else None
        if salting is not None and set(salting.coefficients) != set(self.spectators) - oil:
            raise ValueError(
                "solubility.salting_out.coefficients: one coefficient for each "
                + ("dissolved spectator, not the second liquid's" if oil else "spectator")
                + " (0 where it has no effect), no others"
            )
        table = self.solubility.table if self.solubility is not None else None
        if table is not None and (self.spectators != [table.antisolvent] or oil):
            raise ValueError(
                "solubility.table: the antisolvent is the crystallizer's one spectator "
                "(spectators: [ANTISOLVENT]); other dissolved components or a second liquid in "
                "a solvent mixture are not modelled"
            )
        if table is not None and self.evaporation is not None:
            raise ValueError(
                "solubility.table with evaporation: the vapour of a solvent mixture is not "
                "modelled (evaporate before the antisolvent is added)"
            )
        liquor = self.solubility.liquor if self.solubility is not None else None
        if liquor is not None and set(liquor.mass_fraction) - (set(self.spectators) - oil):
            raise ValueError(
                "solubility.liquor.mass_fraction: "
                + ("dissolved spectators, not the second liquid's" if oil else "spectators")
                + " of the crystallizer"
            )
        return self


class ResidualMoisture(Strict):
    """The volatiles a dried product keeps: the dryer's specification."""

    value: float = Field(ge=0)
    basis: Literal["mass_fraction", "per_kg_solid"] = Field(
        description="mass_fraction: volatiles over the dried product's mass (below 1); "
        "per_kg_solid: kg of volatiles per kg of dry solid (everything not volatile)."
    )
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _range(self) -> ResidualMoisture:
        if self.basis == "mass_fraction" and self.value >= 1:
            raise ValueError("a residual moisture mass fraction must be below 1")
        return self


class Declared(Strict):
    """One positive figure with its provenance."""

    value: float = Field(gt=0)
    provenance: Provenance
    source: str = ""


class DryingTime(Strict):
    value: float = Field(gt=0)
    unit: Literal["h", "min", "s"] = "h"
    provenance: Provenance
    source: str = ""


class DryerEnergy(Strict):
    """The dryer's heat: the wet cake from its inlet temperature to the drying temperature,
    the volatiles evaporated at it, and (per batch) the vessel, over an efficiency."""

    heat_capacity: float = Field(gt=0, description="kJ/(kg K) of the wet cake, constant")
    latent_heat: dict[str, float] = Field(
        default_factory=dict,
        description="kJ per kg evaporated, per volatile at the drying temperature; default: "
        "from the component's critical constants (Pitzer's corresponding states).",
    )
    inlet_temperature: float | None = Field(
        default=None, gt=0, description="K of the wet cake; default: the inlet stream's"
    )
    vessel_heat_capacity: float | None = Field(
        default=None,
        gt=0,
        description="kJ/K of the vessel heated with each batch (its metal mass x cp); "
        "counted per batch of process/recipe.yaml.",
    )
    efficiency: float = Field(
        default=1.0, gt=0, le=1, description="Heat to the cake over the heat supplied"
    )
    port: str | None = Field(
        default=None, description="The energy inlet port of the heat: its duty is compared."
    )
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _positive(self) -> DryerEnergy:
        if any(v <= 0 for v in self.latent_heat.values()):
            raise ValueError("latent_heat: kJ/kg, positive")
        return self


class DryerCooling(Strict):
    """What the dryer cools after drying, in the vessel (ADR 0076): the dried product to its
    discharge ``product_temperature`` (default: it leaves at the drying temperature) and the
    vessel's metal (``energy.vessel_heat_capacity``) back to ``vessel_temperature`` for the next
    batch (default: the wet cake's inlet temperature, from which the next batch heats it). With
    it, ``cheme process propagate`` writes the outlets' temperatures."""

    product_temperature: float | None = Field(
        default=None, gt=0, description="K of the product at discharge"
    )
    heat_capacity: float | None = Field(
        default=None,
        gt=0,
        description="kJ/(kg K) of the dried product (needed with product_temperature)",
    )
    vessel_temperature: float | None = Field(
        default=None, gt=0, description="K the vessel is cooled back to; default the cake's inlet"
    )
    port: str | None = Field(
        default=None, description="The energy outlet port of the cooling: its duty is compared."
    )
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _product(self) -> DryerCooling:
        if self.product_temperature is not None and self.heat_capacity is None:
            raise ValueError("cooling.product_temperature: needs the product's heat_capacity")
        return self


class DryerCondenser(Strict):
    """The dryer's vacuum condenser (ADR 0076): the vapour, at the drying temperature and the
    dryer's ``pressure``, cooled to ``temperature``, where an ideal condensate is in
    equilibrium with what passes to the vacuum pump (Raoult's law, each vapour's Antoine
    ``vapour_pressure``). Its duty is the vapour's latent heat (the dryer's) of what condenses
    and all of the vapour cooled as liquid at ``heat_capacity`` (what passes re-evaporated at
    the same latent heat, as a vent condenser's); a sublimate passes it uncounted."""

    temperature: float = Field(gt=0, description="K: the condensate and the gas leave at it.")
    heat_capacity: float = Field(
        gt=0, description="kJ/(kg K) of the vapour cooled as liquid (condensate), constant"
    )
    port: str | None = Field(
        default=None, description="The energy outlet port of the condenser: its duty is compared."
    )
    provenance: Provenance
    source: str = ""


class Sublimation(Strict):
    """Solid components of the product that sublime as the vapour leaves (ADR 0076): the
    vapour leaves saturated with them at the drying temperature and the dryer's pressure (an
    upper bound of the loss), each solid's ``vapour_pressure`` in materials.yaml its
    sublimation pressure. Each solid is counted in the vapour as the component it maps to (the
    same formula)."""

    components: dict[str, str] = Field(
        min_length=1, description="Solid component -> the component its vapour is counted as."
    )
    heat: dict[str, float] = Field(
        default_factory=dict,
        description="kJ per kg sublimed, per solid (needed in the duty when it sublimes)",
    )
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _heat(self) -> Sublimation:
        if set(self.heat) - set(self.components):
            raise ValueError("sublimation.heat: keyed by the subliming solids")
        if any(v <= 0 for v in self.heat.values()):
            raise ValueError("sublimation.heat: kJ/kg, positive")
        return self


class DryerHydrate(Strict):
    """A hydrate in the dried product (ADR 0091): the ``crystal`` (``phase: solid``) is the
    ``anhydrous`` component plus n of the volatile ``water``, read from the formulas (e.g.
    ``MgSO4(H2O)7``). The product's bound water is reported and a residual moisture
    below it is a warning (``cheme.process-dryer-hydrate``): over-drying loses crystal
    water."""

    crystal: str
    anhydrous: str
    water: str = Field(description="The volatile the crystal binds (a dryer volatile).")


class Dryer(Strict):
    """A batch (filter-)dryer or vacuum dryer (:mod:`.dryer`): one wet-cake inlet, the dried
    product and the vapour out. The ``volatiles`` leave as vapour down to the
    ``residual_moisture``; every other component (the solid, and what the cake liquid held
    dissolved) stays in the product. The energy (``energy:``) is the cake's sensible heat to
    the drying ``temperature``, the latent heat of the volatiles evaporated and the vessel's
    heat per batch. The drying time (a recipe's ``dry`` ``from:`` this step) is the vapour of a
    batch over the ``drying_rate`` times the heated area of the recipe's vessel, or the given
    ``drying_time``. ADR 0076 adds, each optional: the volatiles kept by their vapour pressures
    (``selectivity: raoult``), a subliming product, the cooling after drying and the vacuum
    condenser (with a ``condensate`` outlet)."""

    volatiles: list[str] = Field(min_length=1, description="The components that evaporate.")
    residual_moisture: ResidualMoisture
    temperature: float = Field(gt=0, description="K: the drying temperature (product, vapour)")
    energy: DryerEnergy | None = None
    drying_rate: Declared | None = Field(
        default=None, description="kg evaporated per m2 of heated area and hour, constant"
    )
    drying_time: DryingTime | None = None
    cake_density: Declared | None = Field(
        default=None,
        description="kg/m3 of the wet cake (bulk): sizes the recipe's vessel and its heated area",
    )
    outlets: dict[Literal["product", "vapour", "condensate"], str] = Field(
        description="Role -> the step's outlet port (condensate: with a condenser, the "
        "vapour then what passes it)."
    )
    pressure: float | None = Field(
        default=None,
        gt=0,
        description="kPa(a) of the dryer (its vacuum): the sublimation and the condenser",
        exclude_if=lambda value: value is None,
    )
    selectivity: Literal["inlet_ratio", "raoult"] = Field(
        default="inlet_ratio",
        description="The volatiles kept: in the inlet's ratio, or (raoult) what an open "
        "evaporation of an ideal cake liquid at the drying temperature leaves, by each "
        "volatile's vapour_pressure.",
        exclude_if=lambda value: value == "inlet_ratio",  # fingerprints stay as they were
    )
    sublimation: Sublimation | None = Field(default=None, exclude_if=lambda value: value is None)
    cooling: DryerCooling | None = Field(default=None, exclude_if=lambda value: value is None)
    condenser: DryerCondenser | None = Field(default=None, exclude_if=lambda value: value is None)
    hydrate: DryerHydrate | None = Field(
        default=None,
        description="A hydrate in the product: its bound water is checked against the residual "
        "moisture (ADR 0091).",
        exclude_if=lambda value: value is None,
    )

    @model_validator(mode="after")
    def _consistent(self) -> Dryer:
        if self.hydrate is not None and self.hydrate.water not in self.volatiles:
            raise ValueError("dryer.hydrate.water: one of the dryer's volatiles")
        if set(self.outlets) - {"condensate"} != {"product", "vapour"}:
            raise ValueError("dryer.outlets: give product and vapour")
        if "condensate" in self.outlets and self.condenser is None:
            raise ValueError("dryer.outlets.condensate: needs condenser:")
        if (self.sublimation is not None or self.condenser is not None) and self.pressure is None:
            raise ValueError("dryer sublimation: and condenser: need the dryer's pressure (kPa(a))")
        if self.sublimation is not None and set(self.sublimation.components.values()) & set(
            self.volatiles
        ):
            raise ValueError("sublimation: a sublimate is counted as a component not volatile")
        if self.drying_rate is not None and self.drying_time is not None:
            raise ValueError("give drying_rate or drying_time, not both")
        if len(set(self.volatiles)) != len(self.volatiles):
            raise ValueError("dryer.volatiles: each component once")
        return self


class Solids(Strict):
    """The solid-handling models of a block or step (:mod:`.crystallization`, :mod:`.dryer`)."""

    crystallizer: Crystallizer | None = Field(
        default=None, description="A crystallizer (with its filter and recycle)."
    )
    solid_separation: SolidSeparation | None = Field(
        default=None, description="A filter or centrifuge on its own."
    )
    dryer: Dryer | None = Field(
        default=None,
        description="A batch (filter-)dryer or vacuum dryer to a residual moisture.",
        exclude_if=lambda value: value is None,  # other nodes' fingerprints stay as they were
    )

    @model_validator(mode="after")
    def _one_model(self) -> Solids:
        given = [n for n in ("crystallizer", "solid_separation", "dryer") if getattr(self, n)]
        if len(given) > 1:
            if "dryer" not in given:
                raise ValueError("give crystallizer or solid_separation, not both")
            raise ValueError("give one of crystallizer, solid_separation or dryer")
        if self.solid_separation is not None and set(self.solid_separation.outlets) - {
            "wash_filtrate"
        } != {"cake", "filtrate"}:
            raise ValueError("solid_separation.outlets: give cake and filtrate")
        return self


class HeatLoss(Strict):
    """A vessel's heat loss to its surroundings (ADR 0075): its overall coefficient times its
    outer area, and the ambient temperature."""

    ua: float = Field(gt=0, description="W/K, the content to the surroundings.")
    ambient_temperature: float = Field(gt=0, description="K of the surroundings.")
    provenance: Provenance
    source: str = ""


class Volatility(Strict):
    """How a batch still's vapour follows from its liquid: ``raoult`` (each volatile
    component's ``vapour_pressure`` in materials.yaml, the still at its bubble point at its
    pressure) or ``constant`` (a relative volatility per volatile component, to any common
    reference: ``alpha``)."""

    model: Literal["raoult", "constant"]
    alpha: dict[str, float] = Field(
        default_factory=dict,
        description="constant: component -> relative volatility (positive).",
        exclude_if=lambda value: not value,
    )
    activity: Literal["unifac"] | None = Field(
        default=None,
        description="raoult: the liquid's activity coefficients, y_i P = gamma_i x_i P_i(T) "
        "(modified Raoult's law, ADR 0078): unifac (original UNIFAC from the components' CAS "
        "numbers, thermo, extra props); default: an ideal liquid (gamma 1).",
        exclude_if=lambda value: value is None,  # a still's fingerprint stays as it was
    )
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _form(self) -> Volatility:
        if (self.model == "constant") != bool(self.alpha):
            raise ValueError("alpha: with model constant, and only then")
        if self.activity is not None and self.model != "raoult":
            raise ValueError(
                "activity: with model raoult (the activity coefficients' vapour "
                "pressures), not constant"
            )
        if any(v <= 0 for v in self.alpha.values()):
            raise ValueError(
                "alpha: relative volatilities are positive (a non-volatile "
                "component goes in nonvolatile:)"
            )
        return self


class Boilup(Strict):
    """A batch still's boil-up: a vapour rate of one still (kmol/h, kmol/s, kg/h), its heat
    input (kW, with the components' heat_of_vaporization), a specific rate (1/h: kmol of vapour
    per hour per kmol of the charge) or a vapour volume (m3/h at the still's temperature and
    pressure, an ideal gas: a vacuum pump's capacity; volatility raoult, ADR 0068), each
    constant; or a jacket's (kW/K: its UA, with the heating medium's ``medium_temperature``,
    ADR 0078): the heat input ``UA (T_medium - T)`` falls as the still's temperature T rises.
    With a ``column`` it is the reboiler's: (R + 1) times the distillate (ADR 0061)."""

    value: float = Field(gt=0)
    unit: unit_of("kmol/h", "kmol/s", "kg/h", "kW", "1/h", "m3/h", "kW/K")
    medium_temperature: float | None = Field(
        default=None,
        gt=0,
        description="kW/K: K of the jacket's heating medium (taken as constant).",
        exclude_if=lambda value: value is None,  # a boil-up's dump stays as it was
    )
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _jacket(self) -> Boilup:
        if (self.unit == "kW/K") != (self.medium_temperature is not None):
            raise ValueError(
                "boilup: medium_temperature with unit kW/K (a jacket's UA), and only then"
            )
        return self


class ResidueEnd(Strict):
    key: str = Field(description="The component whose mole fraction in the still ends it.")
    mole_fraction: float = Field(ge=0, lt=1)


class PurityEnd(Strict):
    key: str = Field(description="The component whose share in the cut collected ends it.")
    fraction: float = Field(
        gt=0, lt=1, description="The cut's mean share of the key (on the end's basis)."
    )


class StillEnd(Strict):
    """When a batch still (or one of its cuts) stops, one of: ``distilled`` (the share of all
    charged and fed distilled so far, on ``basis`` mole or mass), ``residue`` (the key's mole
    fraction in the still reaches the value), ``time`` (s of boil-up from the start),
    ``temperature`` (K of the still, at its bubble point: volatility raoult) or ``purity`` (the
    cut's mean share of its key, on ``basis`` mole or mass, falls to the value: a product cut
    collected to its specification)."""

    distilled: float | None = Field(default=None, gt=0, lt=1)
    basis: Literal["mole", "mass"] = "mole"
    residue: ResidueEnd | None = None
    time: float | None = Field(default=None, gt=0, description="s of boil-up from the start")
    temperature: float | None = Field(default=None, gt=0, description="K of the still")
    purity: PurityEnd | None = Field(
        default=None,
        description="The cut's mean share of the key falls to the fraction (basis mole or mass).",
        exclude_if=lambda value: value is None,  # a still's fingerprint stays as it was
    )

    @model_validator(mode="after")
    def _one(self) -> StillEnd:
        names = ("distilled", "residue", "time", "temperature", "purity")
        given = [n for n in names if getattr(self, n)]
        if len(given) != 1:
            raise ValueError("give one of distilled, residue, time, temperature or purity")
        return self


class StillCut(Strict):
    """One distillate cut: its outlet port, collected until its ``end``; at its own
    ``pressure`` and ``boilup`` (ADR 0068: a vacuum ramp in steps, a forerun the vacuum pump
    limits), else the still's."""

    outlet: str = Field(description="The step's outlet port the cut leaves by.")
    end: StillEnd
    pressure: float | None = Field(
        default=None,
        gt=0,
        description="kPa(a) of the still while this cut is collected (volatility raoult); "
        "default: the still's.",
        exclude_if=lambda value: value is None,  # a still's fingerprint stays as it was
    )
    boilup: Boilup | None = Field(
        default=None,
        description="The boil-up while this cut is collected; default: the still's.",
        exclude_if=lambda value: value is None,
    )


class StillFeed(Strict):
    """A solvent swap: an inlet stream of the step fed into the still while it boils,
    ``constant_level`` (as fast as it boils up, the content's moles held at ``down_to`` of
    the charge's) or ``portions`` (put and take: distil down to ``down_to`` of the charge's
    moles, add one of the equal ``portions``, again, until all is in). The stream's flow is
    the amount fed per hour of charge (the flowsheet's basis, as a semi-batch's dose)."""

    stream: str
    mode: Literal["constant_level", "portions"]
    portions: int | None = Field(default=None, ge=1, description="portions: how many")
    down_to: float = Field(
        default=1.0,
        gt=0,
        le=1,
        description="The level: the still's content before each portion (constant_level: "
        "while fed), as a share of the charge's moles.",
    )

    @model_validator(mode="after")
    def _form(self) -> StillFeed:
        if (self.mode == "portions") != (self.portions is not None):
            raise ValueError("portions: with mode portions, and only then")
        if self.mode == "portions" and self.down_to >= 1:
            raise ValueError("mode portions: give down_to below 1 (the level to distil to)")
        return self


class ColumnDistillate(Strict):
    key: str = Field(description="The light key, the component the distillate is held in.")
    mole_fraction: float = Field(gt=0, lt=1)


class Column(Strict):
    """A batch still's rectifying column on the Fenske-Underwood-Gilliland shortcut (Diwekar's
    batch shortcut: :mod:`.batch_still`): ``stages`` theoretical stages, the still included (or
    ``minimum_reflux_factor``: the stages from Gilliland at the start, at that factor times
    Underwood's minimum reflux for ``distillate``), total condenser, no holdup. ``reflux:
    constant`` at ``ratio`` (L/D; with the factor: the factor times the minimum at the start),
    or ``constant_distillate``: the reflux ratio rises to hold the ``distillate``'s mole
    fraction of its key, up to ``maximum_ratio``, and stays there after."""

    stages: float | None = Field(
        default=None, ge=1, description="Theoretical stages, the still (reboiler) included."
    )
    minimum_reflux_factor: float | None = Field(
        default=None,
        gt=1,
        description="Instead of stages: R = factor x Rmin at the start for the distillate, the "
        "stages from Gilliland there.",
    )
    reflux: Literal["constant", "constant_distillate"]
    ratio: float | None = Field(
        default=None, ge=0, description="reflux constant with stages: the reflux ratio L/D."
    )
    distillate: ColumnDistillate | None = Field(
        default=None,
        description="constant_distillate: the distillate held; with minimum_reflux_factor: the "
        "distillate at the start the column is designed for.",
    )
    maximum_ratio: float | None = Field(
        default=None,
        gt=0,
        description="constant_distillate: the largest reflux ratio; past it the reflux stays "
        "there and the distillate's purity falls.",
    )
    heavy_key: str | None = Field(
        default=None,
        description="The heavy key of Underwood's minimum reflux (named: for the whole "
        "batch). Default: the next less volatile component of the charge after the "
        "distillate's key; without one, at each point the next less volatile one after the most "
        "volatile component that is not a trace (below 1 % of the still's vapour).",
    )
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _form(self) -> Column:
        if (self.stages is None) == (self.minimum_reflux_factor is None):
            raise ValueError("column: give stages or minimum_reflux_factor")
        if self.reflux == "constant":
            if self.stages is not None and self.ratio is None:
                raise ValueError("column: reflux constant with stages needs ratio")
            if self.minimum_reflux_factor is not None and self.ratio is not None:
                raise ValueError("column: give ratio or minimum_reflux_factor, not both")
            if self.maximum_ratio is not None:
                raise ValueError("column: maximum_ratio is for reflux constant_distillate")
        else:
            if self.ratio is not None:
                raise ValueError("column: reflux constant_distillate takes no ratio")
            if self.maximum_ratio is None:
                raise ValueError("column: reflux constant_distillate needs maximum_ratio")
        if self.distillate is None and (
            self.reflux == "constant_distillate" or self.minimum_reflux_factor is not None
        ):
            raise ValueError("column: give distillate {key, mole_fraction}")
        if self.distillate is not None and self.reflux == "constant" and self.stages is not None:
            raise ValueError("column: distillate is for constant_distillate or the factor")
        if self.distillate is not None and self.heavy_key == self.distillate.key:
            raise ValueError("column: the heavy key is not the distillate's key")
        return self


class Still(Strict):
    """A batch (Rayleigh) still, shortcut level (the model: :mod:`.batch_still`): one charge
    (the step's material inlet besides a ``feed``), boiled up at ``boilup`` and condensed
    totally: one equilibrium stage without reflux, or with ``column`` a rectifying column on
    the batch shortcut (ADR 0061; ``boilup`` is then the reboiler's, (R + 1) times the
    distillate, and the condenser's duty goes on ``condenser_port``); ``outlets`` maps
    ``distillate`` and ``residue`` to the step's outlet ports, or ``cuts`` collect the
    distillate in turn (then ``outlets`` names the residue only). With a ``feed`` it is a
    solvent swap: the ends apply once all of the feed is in (no end: it stops then; portions:
    down to the level)."""

    pressure: float | None = Field(
        default=None, gt=0, description="kPa(a) of the still; default: the charge's"
    )
    volatility: Volatility
    nonvolatile: list[str] = Field(
        default_factory=list,
        description="Components that stay in the still (solid components always do).",
    )
    separate_phase: list[str] = Field(
        default_factory=list,
        description="Components in a phase of their own (a suspended solid, an immiscible "
        "non-volatile liquid or salt): they stay in the still and do not count in the liquid's "
        "mole fractions (Raoult's law, the residue end, the column), ADR 0068.",
        exclude_if=lambda value: not value,  # a still's fingerprint stays as it was
    )
    boilup: Boilup
    end: StillEnd | None = None
    cuts: list[StillCut] = Field(default_factory=list)
    feed: StillFeed | None = None
    outlets: dict[Literal["distillate", "residue"], str] = Field(
        description="Role -> the step's outlet port."
    )
    heat_up: bool = Field(
        default=False,
        description="Count the charge's heat-up from its inlet temperature to its bubble point "
        "(volatility raoult), and a swap's feed warmed to the still's temperature as it mixes "
        "in, in the still's duty and its whole energy per batch (ADR 0063); default: the "
        "boil-up's latent heat alone.",
        exclude_if=lambda value: not value,  # a still's dump stays as it was
    )
    heat_up_time: bool = Field(
        default=False,
        description="The still's heat terms besides the boil-up (heat_up: the charge's and a "
        "swap's feed's; a recipe vessel's metal, ADR 0063) also take time, at the still's own "
        "boil-up's heat input (a boil-up in kW: its value; a jacket in kW/K: UA times the "
        "log-mean of T_medium - T_in and T_medium - T_0, ADR 0078; else the mean over the cuts "
        "at it; every cut with its own boil-up: the mean over the boil-up, or one jacket on "
        "every cut: that jacket's; what heats while a jacket boils up, ADR 0075's sensible rise "
        "and losses and the metal above T_0, at its driving force there), added to the still's "
        "time and to the recipe's distil time from it (ADR 0068); default: energy only.",
        exclude_if=lambda value: not value,  # a still's dump stays as it was
    )
    flash: bool = Field(
        default=False,
        description="A charge that enters above its bubble point at the still's pressure (the "
        "first cut's without a feed) flashes adiabatically to it first, differentially (the "
        "vapour leaving as it forms, at the liquid's bubble point): the charge cools to the "
        "flashed liquid's bubble point on its own sensible heat (liquid_heat_capacity), the "
        "vapour (heat_of_vaporization) joins the first cut through the condenser, and the "
        "boil-up starts from the flashed liquid, so its duty no longer evaporates it (volatility "
        "raoult, the charge's temperature; ADR 0077); default: no flash.",
        exclude_if=lambda value: not value,  # a still's fingerprint stays as it was
    )
    column: Column | None = Field(
        default=None,
        description="A rectifying column on the still (batch rectification, ADR 0061).",
        exclude_if=lambda value: value is None,  # a still's fingerprint stays as it was
    )
    condenser_port: str | None = Field(
        default=None,
        description="The energy port (out, to cooling) whose stream carries the condenser's "
        "duty; default with a column: its one heat stream out.",
        exclude_if=lambda value: value is None,
    )
    sensible_heat: bool = Field(
        default=False,
        description="Count the content's sensible heat as its bubble point rises while it "
        "boils (volatility raoult): the pot's liquid_heat_capacity times each step's rise, in "
        "the still's duty (ADR 0075); default: the boil-up's latent heat at constant "
        "temperature.",
        exclude_if=lambda value: not value,  # a still's dump stays as it was
    )
    heat_loss: HeatLoss | None = Field(
        default=None,
        description="The still's heat loss to its surroundings over the boil-up (volatility "
        "raoult), UA (T - T_ambient) along its temperatures, in the still's duty (ADR 0075).",
        exclude_if=lambda value: value is None,  # a still's dump stays as it was
    )
    agitator_power: AgitatorPower | None = Field(
        default=None,
        description="The pot's agitator power that ends as heat in the content over the "
        "boil-up's time, taken off the still's duty (ADR 0075).",
        exclude_if=lambda value: value is None,  # a still's dump stays as it was
    )
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _consistent(self) -> Still:
        if self.cuts and self.end is not None:
            raise ValueError("give end or cuts, not both")
        if self.cuts and set(self.outlets) != {"residue"}:
            raise ValueError("with cuts, outlets names the residue only (each cut its outlet)")
        if not self.cuts and set(self.outlets) != {"distillate", "residue"}:
            raise ValueError("outlets: give distillate and residue")
        if not self.cuts and self.end is None and self.feed is None:
            raise ValueError("give end (or cuts): when the still stops")
        ends = [self.end] if self.end is not None else [c.end for c in self.cuts]
        if self.volatility.model == "constant" and any(e.temperature for e in ends):
            raise ValueError("an end at a temperature needs volatility raoult")
        if self.heat_up and self.volatility.model == "constant":
            raise ValueError("heat_up needs volatility raoult (the charge's bubble point)")
        if self.heat_up_time and self.volatility.model == "constant":
            raise ValueError("heat_up_time needs volatility raoult (a still's temperatures)")
        if (self.sensible_heat or self.heat_loss) and self.volatility.model == "constant":
            raise ValueError(
                "sensible_heat and heat_loss need volatility raoult (a still's temperatures)"
            )
        if self.flash and self.volatility.model == "constant":
            raise ValueError("flash needs volatility raoult (the charge's bubble point)")
        raoult = self.volatility.model == "raoult"
        if not raoult and any(c.pressure is not None for c in self.cuts):
            raise ValueError("a cut's pressure needs volatility raoult")
        if not raoult and any(b.unit == "m3/h" for b in self.boilups()):
            raise ValueError("a boil-up in m3/h needs volatility raoult (the vapour's temperature)")
        if not raoult and any(b.unit == "kW/K" for b in self.boilups()):
            raise ValueError("a boil-up in kW/K needs volatility raoult (the still's temperature)")
        own = {c.outlet: c.boilup for c in self.cuts if c.boilup is not None}
        for port, end in self.ends():
            medium = (own.get(port) or self.boilup).medium_temperature
            hot = end.temperature if end is not None else None
            if medium is not None and hot is not None and hot >= medium:
                raise ValueError(
                    f"an end at {hot:g} K at or above the jacket's medium at {medium:g} K: the "
                    "jacket never heats the still there"
                )
        if set(self.separate_phase) & set(self.volatility.alpha):
            raise ValueError("separate_phase: a component in a phase of its own is non-volatile")
        ports = [c.outlet for c in self.cuts]
        if len(set(ports)) != len(ports):
            raise ValueError("cuts: each outlet once")
        return self

    def boilups(self) -> list[Boilup]:
        """The boil-ups the still runs at (ADR 0068): each cut's own, and the still's own
        where a cut has none, without cuts, or with a feed (the swap's feed phase runs at it).
        A still whose every cut has its own does not use its ``boilup``."""
        own = [c.boilup for c in self.cuts if c.boilup is not None]
        default = not self.cuts or self.feed is not None or len(own) < len(self.cuts)
        return ([self.boilup] if default else []) + own

    def ends(self) -> list[tuple[str, StillEnd | None]]:
        """(outlet port, end) of each cut in turn; one cut without cuts:."""
        if self.cuts:
            return [(c.outlet, c.end) for c in self.cuts]
        return [(self.outlets["distillate"], self.end)]


class Distilling(Strict):
    """The batch still of a block or step (:mod:`.batch_still`)."""

    still: Still | None = Field(
        default=None,
        description="A batch (Rayleigh) still, solvent swap or batch column (still.column).",
        exclude_if=lambda value: value is None,  # a node's dump stays as it was
    )


class Energetic(Strict):
    """Which energy stream carries the duty of a block's or step's model (ADR 0059)."""

    energy_port: str | None = Field(
        default=None,
        description="A batch or semi-batch reactor, batch still, crystallizer or conversion "
        "step: the energy port whose stream carries the model's year-average duty (cheme "
        "process propagate writes it, or compares a given one); default: its one heat stream "
        "(an energy stream from or to a heating or cooling utility). A stream from or to "
        "another block or step is heat only where energy_port names it.",
        exclude_if=lambda value: value is None,  # a node's dump stays as it was
    )
    vessel_metal: bool = Field(
        default=False,
        description="A conversion step in a recipe vessel with metal_heat_capacity: its duty "
        "holds the vessel's metal heated or cooled with the content, from its inlets' "
        "temperature to its outlets' (ADR 0075); default: the metal is left out.",
        exclude_if=lambda value: not value,  # a node's dump stays as it was
    )


class MachineEfficiency(Strict):
    """The efficiency of a compressor or pump (a ``Compressing`` or ``Pumping`` pass-through
    step, ADR 0102): one of isentropic or polytropic, a fraction in (0, 1]."""

    isentropic: float | None = Field(
        default=None,
        gt=0,
        le=1,
        description="The isentropic work over the actual (a pump: v dP over the actual work).",
    )
    polytropic: float | None = Field(
        default=None,
        gt=0,
        le=1,
        description="A compressor: the polytropic (small-stage) efficiency, dh = v dP / eta.",
    )
    provenance: Provenance
    source: str = Field(default="", description="Where it comes from (vendor, a design rule).")

    @model_validator(mode="after")
    def _one(self) -> MachineEfficiency:
        if (self.isentropic is None) == (self.polytropic is None):
            raise ValueError("efficiency: give one of isentropic or polytropic")
        return self


class Intercooling(Strict):
    """The gas temperature after each intercooler of a multi-stage compressor (ADR 0102)."""

    temperature: float = Field(
        gt=0, description="K: the gas leaving each intercooler (the suction of stages 2 to n)."
    )
    provenance: Provenance
    source: str = Field(default="", description="Where it comes from (cooling water + approach).")


class Machine(Strict):
    """The efficiency of a compressor or pump (ADR 0102), a compressor's stages and
    intercooling."""

    efficiency: MachineEfficiency | None = Field(
        default=None,
        description="A Compressing or Pumping step with one material stream in and one out: "
        "cheme process propagate writes its outlet temperature and its shaft power on its "
        "energy stream (energy_port, else its one energy stream in that is not heat) from the "
        "inlet and both pressures (ideal gas, or the liquid's molar volume).",
        exclude_if=lambda value: value is None,  # a node's dump stays as it was
    )
    stages: int | None = Field(
        default=None,
        ge=1,
        description="A compressor with efficiency: its number of stages, of equal pressure "
        "ratio, each at the efficiency; between stages the gas is cooled to "
        "intercooling.temperature (required from 2 stages).",
        exclude_if=lambda value: value is None,  # a node's dump stays as it was
    )
    intercooling: Intercooling | None = Field(
        default=None,
        description="A compressor of 2 or more stages: the gas temperature after each "
        "intercooler. cheme process propagate writes the intercoolers' heat on the step's one "
        "heat energy stream (to a cooling utility), else reports it.",
        exclude_if=lambda value: value is None,  # a node's dump stays as it was
    )

    @model_validator(mode="after")
    def _intercooled_stages(self) -> Machine:
        if self.intercooling is not None and (self.stages or 1) < 2:
            raise ValueError("intercooling: give stages: 2 or more")
        return self


class Recovery(Strict):
    """A component separator's specified split (ADR 0070): the share of each component's inlet
    flow that leaves by each outlet. ``cheme process propagate`` solves the outlets from it."""

    outlets: dict[str, dict[str, float]] = Field(
        min_length=1,
        description="Outlet port -> component -> fraction of that component's inlet flow (all "
        "material inlets together) that leaves by the port; a component a listed port does not "
        "name leaves none by it. One material outlet may be left out: it takes the rest.",
    )
    provenance: Provenance
    source: str = Field(
        default="",
        description="Where the fractions come from (vendor data, a balance script, a DESIGN.md "
        "decision).",
    )


class Separating(Strict):
    """The specified split of a component separator (ADR 0070)."""

    recovery: Recovery | None = Field(
        default=None,
        description="A separator (a Separating, Absorbing, Adsorbing ... step or a generic "
        "ProcessStep, without another model): the outlets solved from the share of each "
        "component's inlet flow to each outlet port.",
        exclude_if=lambda value: value is None,  # a node's dump stays as it was
    )


class BindingCapacity(Strict):
    """The dynamic binding capacity of a column's resin for one component (ADR 0083): g of it
    bound per L of packed bed at the breakthrough the value was measured to, at the residence
    time it was measured at."""

    component: str = Field(description="The component the capacity is of (what binds).")
    value: float = Field(gt=0, description="g of the component per L of packed resin bed.")
    residence_time: float | None = Field(
        default=None,
        gt=0,
        description="min (bed height over the load's velocity) the capacity was measured at: "
        "a load at a shorter residence time is refused (the capacity falls with it).",
    )
    provenance: Provenance
    source: str = ""


class Resin(Strict):
    """A column's resin: its lifetime in cycles and its bulk density, the resin used per batch
    for the LCA (ADR 0083)."""

    name: str = Field(default="", description="e.g. a protein A or strong-acid cation resin.")
    lifetime: int = Field(gt=0, description="Cycles before the resin is replaced.")
    bulk_density: float | None = Field(
        default=None,
        gt=0,
        description="kg of resin per L of packed bed (as bought, for the LCA consumable's "
        "mass); without it the resin is reported in L only.",
    )
    provenance: Provenance
    source: str = ""


class ColumnCut(Strict):
    """A fraction a column phase's outlet liquid is collected in (ADR 0083): its column volumes
    from the phase's start, and the share of each load component that leaves in it."""

    outlet: str = Field(description="The step's material outlet port the fraction leaves by.")
    start: float = Field(ge=0, description="Column volumes from the phase's start.")
    end: float = Field(gt=0, description="Column volumes from the phase's start.")
    yields: dict[str, float] = Field(
        default_factory=dict,
        description="Component -> the fraction of its flow in the load that leaves in this "
        "fraction (a step yield, measured or stated).",
    )

    @model_validator(mode="after")
    def _range(self) -> ColumnCut:
        if self.end <= self.start:
            raise ValueError(f"cut {self.outlet}: end after start (column volumes)")
        if any(not 0.0 <= v <= 1.0 for v in self.yields.values()):
            raise ValueError(f"cut {self.outlet}: yields in [0, 1]")
        return self


class ColumnPhase(Strict):
    """One phase of a column's cycle (ADR 0083): the liquid it pumps through the bed (column
    volumes of a buffer of the given composition, or the load), the inlet and outlet ports it
    takes, and the share of each load component that leaves with it."""

    id: str = Field(description="Unique in the column, e.g. equilibrate, load, wash, elute.")
    kind: Literal["equilibrate", "load", "wash", "elute", "strip", "regenerate", "cip", "other"] = (
        Field(description="One phase is the load; the others pump a buffer.")
    )
    inlet: str = Field(
        description="The step's material inlet port its liquid enters by (the load: the feed)."
    )
    outlet: str = Field(
        description="The step's material outlet port its liquid leaves by (outside its cuts)."
    )
    volumes: float | None = Field(
        default=None,
        gt=0,
        description="Column volumes of buffer per cycle; not for the load (its volume follows "
        "from the feed, the capacity and the load ratio).",
    )
    composition: dict[str, float] = Field(
        default_factory=dict,
        description="A buffer's mass fractions (component -> fraction, summing to 1).",
    )
    density: float | None = Field(
        default=None, gt=0, description="kg/m3 of the buffer, or of the load (its volume)."
    )
    velocity: float | None = Field(
        default=None, gt=0, description="cm/h, superficial; default: the column's velocity."
    )
    yields: dict[str, float] = Field(
        default_factory=dict,
        description="Component -> the fraction of its flow in the load that leaves with this "
        "phase by its outlet (bound and released: a wash's, a strip's); not for the load, "
        "which takes what no phase or cut takes (the flow-through).",
    )
    cuts: list[ColumnCut] = Field(
        default_factory=list,
        description="Fractions of the phase's liquid collected apart (an elution's main cut): "
        "each its column volumes and yields; the rest of the phase's buffer leaves by outlet.",
    )

    @model_validator(mode="after")
    def _phase(self) -> ColumnPhase:
        name = f"phase {self.id}"
        if self.kind == "load":
            if self.volumes is not None or self.composition or self.yields or self.cuts:
                raise ValueError(
                    f"{name}: the load's volume, composition and flow-through follow from the "
                    "feed: give only its inlet, outlet, density and velocity"
                )
        else:
            if self.volumes is None or not self.composition or self.density is None:
                raise ValueError(f"{name}: a buffer gives volumes, composition and density")
            total = sum(self.composition.values())
            if any(v < 0 for v in self.composition.values()) or abs(total - 1.0) > 1e-6:
                raise ValueError(f"{name}: composition: mass fractions summing to 1")
        if any(not 0.0 <= v <= 1.0 for v in self.yields.values()):
            raise ValueError(f"{name}: yields in [0, 1]")
        spans = sorted((c.start, c.end) for c in self.cuts)
        if any(b[0] < a[1] for a, b in zip(spans, spans[1:], strict=False)):
            raise ValueError(f"{name}: cuts overlap")
        if self.volumes is not None and spans and spans[-1][1] > self.volumes + 1e-9:
            raise ValueError(f"{name}: a cut ends after the phase's {self.volumes:g} volumes")
        return self


class ChromatographyColumn(Strict):
    """A packed chromatography, ion-exchange or resin-adsorption column run in bind-and-elute
    cycles (:mod:`.columns`, ADR 0083). The bed is sized from the load: the bound component's
    flow over its dynamic binding capacity times the load ratio, split into ``cycles`` per
    batch; every buffer is column volumes of that bed. Each load component leaves as its
    ``yields`` say (step yields, specified), the rest with the load's flow-through; each
    buffer leaves by its phase's outlet or cut. No isotherm or breakthrough model."""

    capacity: BindingCapacity = Field(description="The resin's dynamic binding capacity.")
    load_ratio: float = Field(
        gt=0, le=1, description="The load per cycle as a fraction of the dynamic capacity."
    )
    cycles: int = Field(gt=0, description="Cycles of the column per batch.")
    bed_height: float = Field(gt=0, description="cm of packed bed.")
    velocity: float = Field(gt=0, description="cm/h, superficial (linear), of every phase.")
    resin: Resin
    phases: list[ColumnPhase] = Field(min_length=2, description="In the order of the cycle.")
    provenance: Provenance
    source: str = Field(
        default="",
        description="Where the volumes, yields and cuts come from (vendor data, a balance "
        "script, a DESIGN.md decision).",
    )

    @model_validator(mode="after")
    def _cycle(self) -> ChromatographyColumn:
        ids = [p.id for p in self.phases]
        if len(set(ids)) != len(ids):
            raise ValueError("column phases: each id once")
        loads = [p for p in self.phases if p.kind == "load"]
        if len(loads) != 1:
            raise ValueError("column phases: one load phase")
        if loads[0].density is None:
            raise ValueError(f"phase {loads[0].id}: the load's density (kg/m3) gives its volume")
        return self

    @property
    def load(self) -> ColumnPhase:
        return next(p for p in self.phases if p.kind == "load")


class Chromatographic(Strict):
    """The chromatography or ion-exchange column of a block or step (ADR 0083)."""

    column: ChromatographyColumn | None = Field(
        default=None,
        description="A chromatography, ion-exchange or resin-adsorption column in cycles: "
        "buffers, eluate and step time from its capacity, column volumes and step yields.",
        exclude_if=lambda value: value is None,  # a node's dump stays as it was
    )


class FermenterComponents(Strict):
    """The component ids (process/materials.yaml) the fermenter's black-box balance reads."""

    substrate: str = Field(description="The carbon and energy source (glucose, sucrose).")
    biomass: str = Field(description="The cell mass: a lump with a per-C-mol formula (ADR 0081).")
    nitrogen: str = Field(description="The nitrogen source (NH3, urea).")
    oxygen: str = "O2"
    carbon_dioxide: str = "CO2"
    water: str = "H2O"
    product: str | None = Field(default=None, description="The product, if any is formed.")


class FermenterYields(Strict):
    """Black-box yields on the substrate (Pirt 1965): with ``maintenance`` the biomass yield is
    the true (growth) yield; without it, the observed overall one."""

    biomass: float = Field(gt=0, description="Y_x/s: kg dry cells (with ash) per kg substrate.")
    product: float | None = Field(
        default=None, gt=0, description="Y_p/s: kg product per kg substrate (with product)."
    )
    maintenance: float | None = Field(
        default=None,
        ge=0,
        description="m_s: kg substrate per (kg dry cells h), oxidised to CO2 and water.",
    )
    provenance: Provenance
    source: str = ""


class FermenterOxygen(Strict):
    """The dissolved oxygen the culture is held at, and the gas it is aerated with."""

    critical: float | None = Field(
        default=None,
        gt=0,
        description="mol/m3 (mmol/L): the dissolved O2 the culture must not fall below.",
    )
    saturation: float | None = Field(
        default=None,
        gt=0,
        lt=1,
        description="Instead of critical: the DO set point as a fraction of the air saturation "
        "at the vessel's head-space pressure and temperature (0.2 for 20 % DO).",
    )
    fraction: float = Field(
        default=0.2095,
        gt=0,
        le=1,
        description="Mole fraction of O2 in the dry inlet gas (default: dry air, 0.209476 in "
        "the U.S. Standard Atmosphere 1976).",
    )
    solubility_factor: float = Field(
        default=1.0,
        gt=0,
        le=1,
        description="C* of the broth over that of pure water (salting out by the medium); 1: "
        "pure water, ASSUMED unless measured.",
    )
    provenance: Provenance = "given"
    source: str = ""

    @model_validator(mode="after")
    def _one(self) -> FermenterOxygen:
        if (self.critical is None) == (self.saturation is None):
            raise ValueError("oxygen: give critical or saturation, one of them")
        return self


class DeclaredRate(Strict):
    """A declared figure with its source (a kLa, a UA)."""

    value: float = Field(gt=0)
    provenance: Provenance
    source: str = ""


class FermenterAir(Strict):
    """The aeration: a given air rate (vvm) or one derived from the O2 uptake at a stated
    transfer efficiency; the compressor that delivers it."""

    vvm: float | None = Field(
        default=None,
        gt=0,
        description="Normal m3 (0 degC, 101.325 kPa) of inlet gas per m3 of final broth per "
        "minute, constant over the run.",
    )
    transfer_efficiency: float | None = Field(
        default=None,
        gt=0,
        le=1,
        description="Instead of vvm: the share of the O2 fed that the broth takes up; the air "
        "rate follows from the O2 uptake.",
    )
    discharge_pressure: float | None = Field(
        default=None,
        gt=0,
        description="kPa(a) at the compressor's outlet (head space plus liquid head, sparger "
        "and filters); with efficiency, the compressor's electricity.",
    )
    efficiency: float | None = Field(
        default=None, gt=0, le=1, description="The compressor's isentropic efficiency."
    )
    suction_pressure: float = Field(default=101.325, gt=0, description="kPa(a)")
    suction_temperature: float = Field(default=293.15, gt=0, description="K")
    provenance: Provenance = "given"
    source: str = ""

    @model_validator(mode="after")
    def _one(self) -> FermenterAir:
        if (self.vvm is None) == (self.transfer_efficiency is None):
            raise ValueError("air: give vvm or transfer_efficiency, one of them")
        if self.discharge_pressure is not None and self.discharge_pressure <= (
            self.suction_pressure
        ):
            raise ValueError("air.discharge_pressure: above the suction pressure")
        return self


class FermenterAgitation(Strict):
    """The gassed agitator power (shaft) that ends as heat in the broth: a given kW, or kW per
    m3 of final broth."""

    power: float | None = Field(default=None, gt=0, description="kW, gassed, at the shaft.")
    power_per_volume: float | None = Field(
        default=None, gt=0, description="kW/m3 of final broth, gassed (instead of power)."
    )
    drive_efficiency: float | None = Field(
        default=None,
        gt=0,
        le=1,
        description="Shaft power over electric power (motor and gearbox); None: the "
        "electricity is reported at the shaft.",
    )
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _one(self) -> FermenterAgitation:
        if (self.power is None) == (self.power_per_volume is None):
            raise ValueError("agitation: give power or power_per_volume, one of them")
        return self


class FermenterCooling(Strict):
    """The jacket or coil's capacity: UA (kW/K) times the mean temperature difference between
    broth and coolant (K)."""

    ua: float = Field(gt=0, description="kW/K")
    delta_t: float = Field(gt=0, description="K, broth minus the coolant's mean.")
    provenance: Provenance
    source: str = ""


class FermenterVolume(Strict):
    initial: float = Field(gt=0, description="m3 of broth after inoculation.")
    final: float = Field(gt=0, description="m3 of broth at harvest.")

    @model_validator(mode="after")
    def _grows(self) -> FermenterVolume:
        if self.final < self.initial:
            raise ValueError("volume: final not below initial (no draw-off is modelled)")
        return self


class FermenterBiomass(Strict):
    initial: float = Field(default=0.0, ge=0, description="kg dry cells/m3 after inoculation.")
    final: float = Field(gt=0, description="kg dry cells/m3 at harvest.")


class Fermenter(Strict):
    """An aerobic fermenter at concept level (:mod:`.fermenter`, ADR 0082): the black-box
    stoichiometry from yields and maintenance (Pirt 1965) closed by element balance, the O2
    uptake, CO2 evolution and RQ, the required kLa against a declared one, the air rate,
    the gassed power, the metabolic heat (Cooney et al. 1969) against the cooling, the vent's
    water and the electricity per batch. A design check beside the step's balance: it does not
    write streams."""

    organism: str = ""
    mode: Literal["batch", "fed-batch"]
    duration: float = Field(gt=0, description="h from inoculation to harvest.")
    volume: FermenterVolume
    temperature: float = Field(gt=0, description="K of the broth.")
    pressure: float = Field(gt=0, description="kPa(a) of the head space.")
    components: FermenterComponents
    biomass: FermenterBiomass
    titre: float | None = Field(
        default=None, gt=0, description="kg product per m3 of final broth (with a product)."
    )
    yields: FermenterYields
    profile: list[tuple[float, float]] = Field(
        default_factory=list,
        description="(h, share of the growth and product formation) segments one after the "
        "other over the duration, each at a constant rate; default: one segment (constant "
        "rate, linear growth).",
        exclude_if=lambda value: not value,
    )
    trace_elements: list[str] = Field(
        default_factory=list,
        description="Elements of the product or biomass formula the medium's salts supply "
        "(Co, P, S): left out of the element balance and reported.",
        exclude_if=lambda value: not value,
    )
    oxygen: FermenterOxygen
    kla: DeclaredRate | None = Field(
        default=None, description="1/h: the kLa the vessel achieves, with its source."
    )
    air: FermenterAir
    agitation: FermenterAgitation | None = None
    cooling: FermenterCooling | None = None
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _consistent(self) -> Fermenter:
        if (self.components.product is None) != (self.titre is None):
            raise ValueError("give components.product and titre together")
        if (self.components.product is None) != (self.yields.product is None):
            raise ValueError("give components.product and yields.product together")
        if self.mode == "batch" and self.volume.final != self.volume.initial:
            raise ValueError("mode batch: volume.final equals volume.initial")
        if self.profile:
            if any(d <= 0 or s < 0 for d, s in self.profile):
                raise ValueError("profile: durations positive, shares not negative")
            if abs(sum(s for _, s in self.profile) - 1.0) > 1e-6:
                raise ValueError("profile: the shares add up to 1")
            if abs(sum(d for d, _ in self.profile) - self.duration) > 1e-6 * self.duration:
                raise ValueError("profile: the durations add up to duration")
        return self

    def segments(self) -> list[tuple[float, float]]:
        """(h, share) of each segment."""
        return list(self.profile) or [(self.duration, 1.0)]


class Fermenting(Strict):
    """The fermenter design check of a block or step (ADR 0082)."""

    fermenter: Fermenter | None = Field(
        default=None,
        description="An aerobic batch or fed-batch fermenter: black-box stoichiometry, OUR, "
        "required kLa, air, gassed power, metabolic heat (cheme process fermenter).",
        exclude_if=lambda value: value is None,  # a node's dump stays as it was
    )


class Block(
    Node,
    Reacting,
    Solids,
    Distilling,
    Energetic,
    Machine,
    Separating,
    Chromatographic,
    Fermenting,
):
    class_: str = Field(default="ProcessStep", alias="class", description="DEXPI step class.")
    method: str | None = Field(
        default=None, description="The class's method where DEXPI has one (e.g. Compressing)."
    )
    parent: str | None = Field(
        default=None,
        description="The block this block is drawn inside on the PFD (the BFD shows top-level "
        "blocks); its ports delegate the parent's ports where streams cross the parent boundary.",
    )
    balance_scope: Literal["steady_state_nonreactive", "reactive", "dynamic"] = (
        "steady_state_nonreactive"
    )
    tolerance: Tolerance | None = None
    split: dict[str, float] = Field(
        default_factory=dict,
        description="A splitter block without steps: outlet port -> fraction of the inlet flow.",
    )


class Step(
    Node,
    Reacting,
    Solids,
    Distilling,
    Energetic,
    Machine,
    Separating,
    Chromatographic,
    Fermenting,
):
    block: str
    class_: str = Field(default="ProcessStep", alias="class", description="DEXPI step class.")
    method: str | None = Field(
        default=None, description="The class's method where DEXPI has one (e.g. Cooling)."
    )
    split: dict[str, float] = Field(
        default_factory=dict,
        description="Splitters (SplittingMaterial): outlet port -> fraction of the inlet flow, "
        "for cheme process propagate.",
    )
    symbol: str | None = Field(
        default=None,
        description="PFD drawing only: the ISO 10628-2 symbol to draw the step with (a symbol "
        "name as `cheme fragment shape` takes it, e.g. TANK_CONE_ROOF_SHAPE, MIXER_SHAPE), "
        "`junction` (a mixing or splitting tee) or `box`; default: its class's symbol.",
        exclude_if=lambda value: (
            value is None
        ),  # fingerprints of steps without one stay as they were
    )


class Quantity(Strict):
    value: float
    unit: UnitText | None = None
    basis: FlowBasis | None = None
    provenance: Provenance
    source: str = ""
    producer: Producer | None = Field(default=None, exclude_if=lambda v: v is None)
    fingerprint: str | None = Field(
        default=None,
        description="Calculated values: the inputs (T, P, composition, method) they were "
        "calculated from; a mismatch is cheme.process-calculated-stale.",
    )
    uncertainty: Uncertainty | None = Field(
        default=None,
        description="Relative to the value, e.g. {gsd2: 1.2} or {distribution: triangular, "
        "low: 0.9, high: 1.1}; cheme assess lca samples a feed's or product's flow with it "
        "instead of the default for its provenance. No calculated value's fingerprint "
        "includes it.",
    )
    origin: Origin | None = Field(
        default=None,
        description="What kind of figure it is, refining the provenance: given measured, "
        "vendor or literature; assumed design-rule, estimate or literature; calculated "
        "simulated (cheme process simulate) or correlation (cheme process props). Another "
        "pairing is cheme.provenance-origin. No calculated value's fingerprint includes it.",
    )

    @model_validator(mode="before")
    @classmethod
    def _estimate_origin(cls, data: Any) -> Any:
        return estimate_origin(data)


#: What crosses the plant boundary at a terminal (``Terminal.category``): what the TEA and LCA
#: inventories need to know to count it, and what the boundary-completeness check
#: (:func:`chemeascode.domains.assessment.flows.boundary_gaps`) looks for.
TerminalCategory = Literal[
    "raw_material",
    "product",
    "by_product",
    "utility",
    "wastewater",
    "off_gas",
    "solid_waste",
    "emission",
]
#: The utilities a ``utility`` terminal supplies or takes back.
UtilityKind = Literal[
    "steam",
    "hot_oil",
    "fired_heat",
    "cooling_water",
    "air_cooling",
    "refrigerant",
    "electricity",
    "fuel",
    "other",
]


class UtilityLevel(Strict):
    """What a utility terminal supplies: its kind and, for heat, its temperature levels, which
    ``cheme process simulate`` checks against the temperatures of the duty it serves, and, for
    steam, its pressure. ``cheme assess lca`` gives the energy exchange's carrier the level,
    the supply temperature and the steam pressure (core#313)."""

    kind: UtilityKind
    level: str = Field(
        default="",
        description="The utility level's name in the design basis, e.g. LP, MP or HP steam, "
        "a hot-oil circuit or a refrigeration level.",
    )
    pressure: Quantity | None = Field(
        default=None,
        description="Steam: its supply pressure (flowsheet units; a gauge pressure is read "
        "against 101.325 kPa). It does not set the temperature: give supply_temperature "
        "(saturated steam: the saturation temperature at this pressure).",
    )
    supply_temperature: Quantity | None = Field(
        default=None, description="Where the utility enters the exchanger (flowsheet units)."
    )
    return_temperature: Quantity | None = Field(
        default=None,
        description="Where it leaves; not given: the same as the supply (condensing steam, "
        "a boiling refrigerant).",
    )
    min_approach: Quantity | None = Field(
        default=None, description="Least temperature difference to the process side, K."
    )


class Terminal(Node):
    """An external feed (DEXPI Source) or product (DEXPI Sink)."""

    category: TerminalCategory | None = Field(
        default=None,
        description="What crosses the boundary here; not given: unclassified (a gap the "
        "boundary-completeness check reports).",
    )
    utility: UtilityLevel | None = Field(
        default=None, description="category utility: the utility and its temperature levels."
    )


class CompositionValue(Strict):
    basis: Literal["mole_fraction", "mass_fraction"]
    values: dict[str, float] = Field(min_length=1)
    provenance: Provenance
    source: str = ""
    producer: Producer | None = Field(default=None, exclude_if=lambda v: v is None)
    fingerprint: str | None = Field(
        default=None,
        description="Calculated compositions: the inputs they were derived from (cheme "
        "process propagate); a mismatch is cheme.process-calculated-stale.",
    )
    uncertainty: Uncertainty | None = Field(
        default=None,
        description="Of every fraction, relative to it (as on a quantity).",
    )
    origin: Origin | None = Field(
        default=None, description="What kind of figure it is (as on a quantity)."
    )

    @model_validator(mode="before")
    @classmethod
    def _estimate_origin(cls, data: Any) -> Any:
        return estimate_origin(data)


class PhaseValue(Strict):
    value: Literal["vapor", "liquid", "two-phase"]
    vapor_fraction: float | None = Field(default=None, ge=0, le=1)
    provenance: Provenance
    source: str = ""
    fingerprint: str | None = None


class State(Strict):
    pressure: Quantity | None = None
    temperature: Quantity | None = None
    flow: Quantity | None = None
    composition: CompositionValue | None = None
    phase: PhaseValue | None = None
    duty: Quantity | None = Field(default=None, description="Energy streams.")
    calculated: dict[str, Quantity] = Field(default_factory=dict)


class StreamDef(Strict):
    id: str
    title: str = ""
    kind: FlowKind = "material"
    from_: str = Field(alias="from", description="NODE.port")
    to: str = Field(description="NODE.port")
    template: str | None = None
    state: dict[str, State] = Field(default_factory=dict, description="By case id.")
    links: list[Link] = Field(default_factory=list)


class ViewItem(Strict):
    """A persisted layout override of one object in one view.

    Blocks, feeds and products: ``x``/``y`` (top left, sheet mm), optional ``width``/``height``.
    PFD steps: ``x``/``y`` relative to their block's top left. Streams: ``waypoints``.
    """

    x: float | None = None
    y: float | None = None
    width: float | None = Field(default=None, gt=0)
    height: float | None = Field(default=None, gt=0)
    waypoints: list[tuple[float, float]] = Field(default_factory=list)
    label: tuple[float, float] | None = Field(default=None, description="Label offset, mm.")
    pinned: bool = True


class Layout(Strict):
    bfd: dict[str, ViewItem] = Field(default_factory=dict)
    pfd: dict[str, ViewItem] = Field(default_factory=dict)


class BfdView(Strict):
    """How the BFD draws the boundary streams."""

    aggregate: bool | list[tuple[str, str]] = Field(
        default=False,
        description="Draw parallel boundary streams between the same two BFD nodes as one "
        "connection: true for every pair, or a list of [NODE, NODE] pairs. Streams of different "
        "kinds (material, energy, information) or directions stay separate; balances use the "
        "streams, not the connections.",
    )

    def aggregates(self, a: str, b: str) -> bool:
        """Whether streams between BFD nodes *a* and *b* are drawn as one connection."""
        if isinstance(self.aggregate, bool):
            return self.aggregate
        return any({a, b} == set(pair) for pair in self.aggregate)


class TearGuess(Strict):
    """The first guess of a tear stream, where its loop's iterations start (ADR 0060)."""

    flow: float = Field(default=0.0, ge=0, description="In `unit`; 0: an empty recycle.")
    unit: UnitText | None = Field(default=None, description="A flow unit; default: units.flow.")
    basis: Literal["mole_fraction", "mass_fraction"] = "mass_fraction"
    composition: dict[str, float] = Field(
        default_factory=dict, description="Component id -> fraction on `basis`."
    )


class Tear(Strict):
    """A stream at which ``cheme process propagate`` tears a recycle loop (ADR 0060): its flow
    and composition are iterated until the loop closes, then written as calculated. A given or
    assumed flow or composition of the stream stays fixed (a design specification)."""

    stream: str = Field(description="A material stream between two steps (or blocks).")
    initial: TearGuess | None = Field(
        default=None,
        description="The first guess; default: an empty stream (flow 0).",
        exclude_if=lambda value: value is None,
    )


class Convergence(Strict):
    """How ``cheme process propagate`` converges the loops torn at ``tears`` (ADR 0060)."""

    method: Literal["wegstein", "substitution"] = Field(
        default="wegstein",
        description="Successive substitution, accelerated by Wegstein's method per component "
        "(q bounded to [-5, 0]) or not.",
    )
    max_iterations: int = Field(default=100, ge=1, le=10000)
    damping: float = Field(
        default=1.0,
        gt=0,
        le=1,
        description="Substitution only: the share of the step to the new iterate taken.",
    )
    tolerance: Tolerance | None = Field(
        default=None,
        description="Per component of every tear stream, kg/h; default: the flowsheet's.",
        exclude_if=lambda value: value is None,
    )


class SpecVariable(Strict):
    """What a design specification adjusts (ADR 0070): the flow of a feed stream, or the
    fraction of a splitter's inlet that leaves by one of its outlets."""

    stream: str | None = Field(
        default=None,
        description="A feed stream (from a feed terminal) whose flow is adjusted; its flow is "
        "then written by cheme process propagate (calculated), never given or assumed.",
    )
    node: str | None = Field(
        default=None,
        description="A splitter (SplittingMaterial) whose outlet fraction is adjusted.",
    )
    port: str | None = Field(
        default=None, description="With node: the outlet port, not in the splitter's split:."
    )
    initial: float = Field(
        ge=0, description="Where the iterations start: the flow (in unit) or the fraction."
    )
    unit: UnitText | None = Field(
        default=None,
        description="A stream's flow: the flow unit of initial, low, high and the written "
        "flow; default units.flow.",
    )
    low: float | None = Field(default=None, ge=0, description="Least value; default 0.")
    high: float | None = Field(
        default=None, gt=0, description="Largest value; default none (a fraction: 1)."
    )
    with_: dict[str, float] = Field(
        default_factory=dict,
        alias="with",
        description="A stream: other feed streams whose flow follows it, stream -> ratio (their "
        "flow is the ratio times the adjusted flow, in its unit): charge ratios kept.",
    )

    @model_validator(mode="after")
    def _one(self) -> SpecVariable:
        if (self.stream is None) == (self.node is None):
            raise ValueError("give stream (a feed's flow) or node and port (a split), not both")
        if self.node is not None and self.port is None:
            raise ValueError("node: give the splitter's outlet port too")
        if self.node is not None and (self.with_ or self.unit is not None):
            raise ValueError("with and unit are for a stream's flow, not a split")
        if any(v <= 0 for v in self.with_.values()):
            raise ValueError("with: ratios are positive")
        return self


class SpecPer(Strict):
    """The denominator of a ratio target: a stream, or one component of it."""

    stream: str
    component: str | None = None


class SpecTarget(Strict):
    """What a design specification holds (ADR 0070)."""

    stream: str = Field(description="The material stream the target is measured on.")
    component: str | None = Field(
        default=None, description="One component of it; default: the whole stream."
    )
    quantity: Literal["flow", "annual", "ratio", "fraction"] = Field(
        default="flow",
        description="flow: its flow in unit; annual: its amount per year (unit t or kg), the "
        "flow times hours (default the recipe's hours_per_year); ratio: its flow per the flow "
        "of per (basis mole or mass); fraction: its share of the stream (basis).",
    )
    value: float = Field(ge=0)
    unit: UnitText | None = Field(
        default=None,
        description="flow: a flow unit (default units.flow); annual: t (default) or kg.",
    )
    basis: Literal["mole", "mass"] | None = Field(
        default=None, description="ratio and fraction: on moles (default) or masses."
    )
    per: SpecPer | None = Field(default=None, description="ratio: the denominator.")
    hours: float | None = Field(
        default=None,
        gt=0,
        le=8784,
        description="annual: operating hours per year; default the recipe's hours_per_year.",
    )

    @model_validator(mode="after")
    def _fits(self) -> SpecTarget:
        if (self.quantity == "ratio") != (self.per is not None):
            raise ValueError("per: is the denominator of a ratio (and only of a ratio)")
        if self.quantity == "fraction" and self.component is None:
            raise ValueError("fraction: name the component")
        if self.quantity in ("ratio", "fraction") and (self.unit or self.hours):
            raise ValueError(f"{self.quantity}: no unit or hours (give basis)")
        if self.quantity in ("flow", "annual") and self.basis is not None:
            raise ValueError(f"{self.quantity}: no basis (the unit says it)")
        if self.quantity == "annual" and self.unit not in (None, "t", "kg"):
            raise ValueError("annual: unit t or kg (per year)")
        if self.quantity != "annual" and self.hours is not None:
            raise ValueError("hours: only for an annual target")
        return self


class DesignSpec(Strict):
    """A design specification (ADR 0070): ``cheme process propagate`` adjusts one variable
    (a feed's flow, or a split) until the target is met, solved together with the tears."""

    id: str
    vary: SpecVariable
    target: SpecTarget
    tolerance: float = Field(
        default=1e-6,
        gt=0,
        lt=1,
        description="Met when |value - target| <= tolerance x target (relative).",
    )
    cases: list[str] = Field(
        default_factory=list, description="The cases it holds in; default every case."
    )
    provenance: InputProvenance = Field(
        description="Of the target: a design input (given; specified reads as given) or an "
        "assumption."
    )
    source: str = Field(default="", description="Where the target comes from.")


class Flowsheet(Versioned):
    """Feeds, products, blocks, steps and streams: the source of the BFD and PFD."""

    kind: Literal["flowsheet"]
    title: str = ""
    units: Units = Field(default_factory=Units)
    cases: list[Case] = Field(default_factory=lambda: [Case(id="design", default=True)])
    tolerance: Tolerance = Field(default_factory=Tolerance)
    feeds: list[Terminal] = Field(default_factory=list)
    products: list[Terminal] = Field(default_factory=list)
    blocks: list[Block] = Field(default_factory=list)
    steps: list[Step] = Field(default_factory=list)
    streams: list[StreamDef] = Field(default_factory=list)
    tears: list[Tear] = Field(
        default_factory=list,
        description="Recycle loops torn for cheme process propagate (ADR 0060).",
        exclude_if=lambda value: not value,  # a plant without recycles dumps as it did
    )
    convergence: Convergence | None = Field(
        default=None,
        description="How propagate converges the torn loops; default: Wegstein, 100 "
        "iterations, the flowsheet's tolerance.",
        exclude_if=lambda value: value is None,
    )
    specs: list[DesignSpec] = Field(
        default_factory=list,
        description="Design specifications for cheme process propagate: feeds or splits "
        "adjusted until a stream target is met (ADR 0070).",
        exclude_if=lambda value: not value,  # a plant without specs dumps as it did
    )
    bfd: BfdView | None = Field(default=None, description="How the BFD draws the streams.")
    layout: Layout = Field(default_factory=Layout)

    def default_case(self) -> str:
        marked = [c.id for c in self.cases if c.default]
        return marked[0] if marked else (self.cases[0].id if self.cases else "design")
