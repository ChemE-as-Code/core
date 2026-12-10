"""Schema ``cheme/recipe/v1`` (``process/recipe.yaml``): the batch basis and recipe of a batch
plant, and the cycle it gives (``cheme process recipe``).

A batch plant's flowsheet holds its rates averaged over the operating year: a stream's kg/h is
the amount one batch makes of it times the batches per year over the hours. The recipe says what
that rests on:

- ``batch_size``: the amount of one stream per batch (kg, t or m3; m3 from the liquid's molar
  volumes, ideal mixing);
- ``hours_per_year`` the batches fit in;
- the unit procedures (ISA-88 names only, no S88 model): per unit (a flowsheet block or step,
  or ``units:`` several steps that run in one vessel, a filter-dryer's filter, wash and dry,
  whose occupancy is counted once), how many run in parallel and its ordered operations
  (charge, heat, dose, react, cool, transfer, distil, filter, dry, column, clean, hold,
  other; ADR 0090: sterilise, cip, sip, inoculate), each with its ``duration`` or, for
  ``dose`` and ``react``, ``from:`` the step's batch or
  semi-batch model (its dosing time, its reaction time; :mod:`.stirred_tank`), for ``distil``
  ``from:`` a still step (its boil-up time; :mod:`.batch_still`), for ``dry`` ``from:`` a dryer
  (one batch's vapour over its drying rate times the vessel's heated area, or its drying time)
  and for ``filter`` ``from:`` a filter with ``filtration:`` (Ruth's time; :mod:`.dryer`),
  for ``column`` ``from:`` a chromatography or ion-exchange column (its cycles per batch times
  its cycle; :mod:`.columns`, ADR 0083).
  A filter-dryer's vessel is the dryer's wet cake over its cake density, rounded up like a
  reactor's (ADR 0057).

A unit procedure on a batch or semi-batch step may size its ``vessel``: the batch's largest
content (the model's volume per hour of flows times the hours of flows one batch makes, batch
size / the flowsheet's rate of the batch-size stream) over the fill fraction, rounded up to the
R10 preferred numbers (ISO 3) of m3, or a given volume; its ``jacket`` (U, area or the wetted
shell and flat bottom of a vessel of the given aspect ratio, the media's temperatures) is checked
against the model's peak duty, and a ``heat`` or ``cool`` operation may give ``temperatures``
instead of a duration: ``t = C / (U A) ln((T_m - T_0) / (T_m - T_1))`` with the medium at a
constant temperature, the content's heat capacity C (the charge's before the first ``dose``
or ``react``, else the end's; a unit procedure with neither: the end's).

A vessel's ``metal_heat_capacity`` (kJ/K, ADR 0063) heats and cools with the content: in the
jacket times (``C + C_m``) and each of its jacket-timed operations' heat per batch (``heats``,
reported only for a vessel with metal, so a recipe without reports as in 1.9.0), and in
the duty of each model in the vessel (:func:`metal_of`). A still's unit may give a vessel too,
sized from what its steps take in.

ADR 0075: a ``heat`` or ``cool`` with ``temperatures`` may name the energy ``stream`` its heat
goes on (the content's and the metal's, per hour of the flowsheet's flows, as the models'
duties): ``cheme process propagate`` writes it (:func:`stream_heats`); not a stream a model's
duty goes on, nor a heat a batch's or still's ``heat_up`` holds (:func:`_heated_up`). A dryer's
vessel takes a heat-up or cool-down with ``temperatures`` too (the wet cake before the drying,
the product after it, on the jacket's area or the vessel's heated area; after one before the
drying the dryer heats the wet cake on from its end, :func:`dryer_cake`), and its
``metal_heat_capacity`` is the dryer's metal, heated from the temperature the vessel was left
at (:func:`dryer_metal`). A
batch's ``agitator_power`` adds to the peak duty its jacket is checked against.

A vented batch or semi-batch unit (``batch.vent``, ADR 0054) reports its off-gas per batch:
the model's peak gas rate (kmol/s, and m3/h at the vessel's temperature and pressure) and
what one batch gives off, for sizing the off-gas line and scrubber.

ADR 0073: a vessel may hold several batch or semi-batch steps one after the other (a one-pot
sequence): it is sized from the largest content of any of them, its jacket checked against each
step's peak duty at that step's charge (``VesselResult.steps``), a jacket time takes the content of
the batch step its operation comes before (the charge before that step's first operation from its
model; after the last, the last's end; without any such operation, by the operations' kinds), and
each vented step reports its vent. With ``vessel.size_from: steps`` what each other step takes in
for one batch (a conversion step that adds a second portion) counts too.
``vessel.jacket.shortest_dosing`` reports the shortest dosing of each semi-batch step whose peak
duty the jacket removes (:mod:`.dosing`), and of a step coupled to another by a vent the pair's. A
``transfer`` may take ``from:`` the semi-batch whose dose takes what the unit makes: that dose's
time.

ADR 0090 (bioprocesses): a unit procedure's ``seed_train`` lists the stages that grow its
inoculum (each a vessel of its working volume, given or the previous transfer over its inoculum
ratio, sized at its fill fraction to the R10 sizes, its time given or its operations', counted
in the cycle as a unit of its own; the last's ``transfer`` starts the unit's first
``inoculate``). A ``sterilise`` operation's ``sterilise:`` heats the medium on the jacket to the
hold temperature (default 121 degC), holds and cools it (``mode: batch``, with the vessel's
metal, ADR 0063), or heats it in a continuous heat-and-hold (``mode: continuous``); a ``sip``
heats the empty vessel's metal with live steam (``mode: vessel``); each gives its steam per
batch (:mod:`.sterilisation`). Any operation's ``uses`` (a ``cip``'s caustic, acid and water)
gives a material or a solution of ``process/solutions.yaml`` per batch (:mod:`.solutions`); an
LCA consumable's ``from_recipe`` takes them (and the steam) by key.

Derived (:func:`evaluate`): each unit's occupancy per batch, its cycle (occupancy over its
parallel units), the plant's cycle time (the slowest unit: the bottleneck), the batches per
year (hours over cycle time), each unit's utilisation, one batch's timeline from start to end
(a unit procedure starts when the previous one starts its ``transfer``, else when it ends; or
at its own ``start``) and the rate of the batch-size stream that follows. :func:`gantt_svg`
draws one batch.

Rules (``cheme.recipe-*``), each finding naming the file, line, rule and a hint:

- ``recipe-schema``: the file does not follow ``cheme/recipe/v1``;
- ``recipe-reference``: a unit, stream or ``from:`` step that is not in the flowsheet, a
  ``from:`` on a step that is no batch or semi-batch (a ``distil``: no still; a ``dry``: no
  dryer; a ``filter``: no filter with filtration; a ``transfer``: no semi-batch with a dose of
  what the unit makes), a ``dose`` from a step without dosing, a ``start.after`` that is no
  earlier unit procedure, a duplicate id, a step in the ``units`` of one vessel and named by
  another unit procedure, a vessel or vent of a unit (a block, or ``units``) that holds several
  batch or semi-batch steps, an operation's ``stream`` (ADR 0075) a model's duty goes on or whose
  heat a model's ``heat_up`` holds;
- ``recipe-duration``: a ``from:`` duration the model cannot give (it does not solve);
- ``recipe-vessel`` (warning): a given vessel the batch fills beyond its fill fraction; another
  step of a batch step's vessel that takes in more than the batch the vessel is sized from
  (ADR 0073; ``vessel.size_from: steps`` sizes it from every step), or, in a given vessel,
  more than its fill fraction holds;
- ``recipe-jacket`` (warning): the peak duty to remove (the unit's model, isothermal) exceeds
  ``U A (T - T_coolant)`` of the jacket at the charge (the smallest wetted area; with a
  temperature programme at its lowest temperature over the batch, ADR 0074), for each batch step
  of the vessel; info without a coolant temperature;
- ``recipe-seed`` (warning, ADR 0090): a seed stage whose given volume and inoculum ratio do not
  match the previous stage's transfer;
- ``recipe-coupling`` (warning, ADR 0073): a dose fed by another batch step's vent
  (:func:`.dosing.couplings`) that does not start in the batch's timeline when the generator's
  dosing does;
- ``recipe-basis`` (warning): the flowsheet's flow of the batch-size stream differs from batch
  size x batches per year / hours by more than 1 % (the balance, the LCI per kg and the TEA
  then rest on different bases); info when the flow cannot be compared;
- ``recipe-operators`` (info, ADR 0089): some operations give ``operators`` and others do not
  (those count no operator-hours).

ADR 0089: an operation's ``operators`` (people attending it over its duration) sum to the
recipe's operator-hours per batch (``operator_hours``), the TEA's labour per batch.
"""

from __future__ import annotations

import math
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, model_validator

from chemeascode.foundation.findings import Finding
from chemeascode.foundation.schema_base import Provenance, Strict, unsupported_schema
from chemeascode.foundation.yamlsource import _yaml_line

SCHEMA = "cheme/recipe/v1"
RECIPE_FILE = "process/recipe.yaml"
#: A flowsheet rate within this share of the recipe's agrees with it.
TOLERANCE = 0.01
#: Hours per unit of a duration.
HOURS = {"h": 1.0, "min": 1 / 60, "s": 1 / 3600}
#: The operations whose duration may come ``from:`` a step's model.
FROM_KINDS = ("dose", "react", "distil", "filter", "dry", "transfer", "column")
OPERATIONS = (
    "charge",
    "heat",
    "dose",
    "react",
    "cool",
    "transfer",
    "distil",
    "filter",
    "dry",
    "column",
    "clean",
    "hold",
    "sterilise",
    "cip",
    "sip",
    "inoculate",
    "other",
)
#: kg or m3 per unit of a use's amount (ADR 0090).
USE_UNITS = {"kg": ("kg", 1.0), "t": ("kg", 1000.0), "m3": ("m3", 1.0), "L": ("m3", 0.001)}


class Duration(Strict):
    value: float = Field(ge=0)
    unit: Literal["h", "min", "s"] = "h"
    provenance: Provenance
    source: str = ""

    def hours(self) -> float:
        return self.value * HOURS[self.unit]


class Sterilisation(Strict):
    """A ``sterilise`` operation's moist-heat sterilisation of the medium (``mode: batch`` in
    situ on the jacket, or ``continuous`` heat-and-hold), or a ``sip`` operation's steam-in-place
    of the empty vessel (``mode: vessel``): its time and its steam per batch (ADR 0090,
    :mod:`.sterilisation`)."""

    mode: Literal["batch", "continuous", "vessel"] = "batch"
    hold_temperature: float = Field(
        default=394.15,
        gt=0,
        description="K held; default 121 degC (Doran 2013, ch. 14; assumed). 100 to 160 degC.",
    )
    hold: Duration | None = Field(
        default=None, description="batch and vessel: the hold at the hold temperature."
    )
    start_temperature: float = Field(
        gt=0, description="K of the medium before (vessel: of the vessel's metal)."
    )
    end_temperature: float | None = Field(
        default=None, gt=0, description="batch: K the medium is cooled to on the jacket."
    )
    volume: float | None = Field(
        default=None,
        gt=0,
        description="m3 of medium; default the vessel's working volume (a seed stage's volume).",
    )
    density: float = Field(
        default=1000.0, gt=0, description="kg/m3 of the medium; default water-like (assumed)."
    )
    heat_capacity: float = Field(
        default=4.18, gt=0, description="kJ/(kg K) of the medium; default water's (assumed)."
    )
    steam_latent_heat: float = Field(
        default=2163.5,
        gt=0,
        description="kJ/kg; default saturated steam at 300 kPa(a), 133.5 degC (IAPWS-95).",
    )
    flow: float | None = Field(default=None, gt=0, description="continuous: m3/h of medium.")
    heat_recovery: float = Field(
        default=0.0, ge=0, lt=1, description="continuous: the share an economiser recovers."
    )
    heat_up: Duration | None = Field(
        default=None, description="vessel: the given time of the heat-up with live steam."
    )
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _mode(self) -> Sterilisation:
        needs = {
            "batch": ("hold", "end_temperature"),
            "continuous": ("flow",),
            "vessel": ("hold", "heat_up"),
        }[self.mode]
        lacking = [n for n in needs if getattr(self, n) is None]
        if lacking:
            raise ValueError(f"sterilise mode {self.mode} needs {', '.join(lacking)}")
        return self


class Use(Strict):
    """What an operation uses per batch (ADR 0090): a material (NaOH, water, steam) by mass or
    volume, or a solution of process/solutions.yaml made up to an amount (default its own
    volume). An LCA consumable takes it with ``from_recipe``."""

    id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_\-]*$")
    material: str | None = Field(default=None, description="What it is: NaOH, water, steam.")
    solution: str | None = Field(
        default=None, description="A solution of process/solutions.yaml, made up per batch."
    )
    amount: float | None = Field(
        default=None, gt=0, description="Per batch, in unit; a solution: default its volume."
    )
    unit: Literal["kg", "t", "m3", "L"] = "kg"
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _what(self) -> Use:
        if (self.material is None) == (self.solution is None):
            raise ValueError(f"use {self.id}: give material or solution, one of them")
        if self.material is not None and self.amount is None:
            raise ValueError(f"use {self.id}: a material needs its amount per batch")
        return self


class Operation(Strict):
    """One operation of a unit procedure, its duration given or from the step's model."""

    id: str
    kind: Literal[
        "charge",
        "heat",
        "dose",
        "react",
        "cool",
        "transfer",
        "distil",
        "filter",
        "dry",
        "column",
        "clean",
        "hold",
        "other",
        "sterilise",
        "cip",
        "sip",
        "inoculate",
    ]
    title: str = ""
    duration: Duration | None = None
    from_: str | None = Field(
        default=None,
        alias="from",
        description="dose and react: the batch or semi-batch step whose model gives the "
        "duration (its dosing time; its reaction time, the post-reaction of a semi-batch); "
        "distil: the still step whose model gives its boil-up time (ADR 0055; with its "
        "heat_up_time, the heat-up's time too, ADR 0068); "
        "dry: a dryer step (its drying time); filter: a solid_separation step with "
        "filtration (Ruth's filtration time); transfer: the semibatch step whose dose takes "
        "what this unit makes (that dose's time, ADR 0073); column: a column step (its cycles "
        "per batch times its cycle time, ADR 0083).",
    )
    temperatures: tuple[float, float] | None = Field(
        default=None,
        description="heat and cool: (start K, end K) of the content; the duration follows "
        "from the unit's vessel.jacket (UA, the medium's temperature).",
    )
    stream: str | None = Field(
        default=None,
        description="heat and cool with temperatures: the energy stream (at a step or block of "
        "the unit) whose duty is this operation's heat, the content's and the vessel's metal, "
        "per hour of the flowsheet's flows; cheme process propagate writes it (ADR 0075).",
        exclude_if=lambda value: value is None,  # an operation stays as it was
    )
    operators: float | None = Field(
        default=None,
        ge=0,
        description="Operators attending the operation over its duration (0.5: half of one "
        "operator's time). Their hours summed over one batch are the recipe's operator-hours "
        "per batch, the TEA's labour per batch (ADR 0089).",
        exclude_if=lambda value: value is None,  # an operation stays as it was
    )
    sterilise: Sterilisation | None = Field(
        default=None,
        description="sterilise (mode batch or continuous) and sip (mode vessel): its time and "
        "steam per batch from the medium, the vessel's jacket and metal (ADR 0090), instead of "
        "a duration.",
        exclude_if=lambda value: value is None,  # an operation stays as it was
    )
    uses: list[Use] = Field(
        default_factory=list,
        description="What the operation uses per batch (a cip's caustic, acid and rinse "
        "water, a sip's steam): reported per batch, for LCA consumables' from_recipe (ADR 0090).",
        exclude_if=lambda value: not value,  # an operation stays as it was
    )

    @model_validator(mode="after")
    def _duration(self) -> Operation:
        given = [
            n
            for n in ("duration", "from_", "temperatures", "sterilise")
            if getattr(self, n) is not None
        ]
        if len(given) != 1:
            raise ValueError(
                f"operation {self.id}: give duration, from or temperatures, one of them"
                + (" (or sterilise)" if self.kind in ("sterilise", "sip") else "")
            )
        if self.sterilise is not None:
            modes = {"sterilise": ("batch", "continuous"), "sip": ("vessel",)}.get(self.kind, ())
            if self.sterilise.mode not in modes:
                raise ValueError(
                    f"operation {self.id}: sterilise: on a sterilise operation (mode batch or "
                    "continuous) or a sip (mode vessel)"
                )
        ids = [u.id for u in self.uses]
        if len(set(ids)) != len(ids):
            raise ValueError(f"operation {self.id}: uses: each id once")
        if self.temperatures is not None:
            if self.kind not in ("heat", "cool"):
                raise ValueError(
                    f"operation {self.id}: temperatures give a heat-up's or a cool-down's time only"
                )
            start, end = self.temperatures
            # a heat rises, a cool falls: equal temperatures are neither (core#302)
            if min(start, end) <= 0 or end == start or (end > start) != (self.kind == "heat"):
                raise ValueError(
                    f"operation {self.id}: temperatures in K, rising to heat, falling to cool"
                )
        if self.stream is not None and self.temperatures is None:
            raise ValueError(
                f"operation {self.id}: stream: the heat of a heat or cool with temperatures"
            )
        if self.from_ is not None and self.kind not in FROM_KINDS:
            raise ValueError(
                f"operation {self.id}: from: gives a dose's or a reaction's time only (and a "
                "distil's boil-up, a filtration's or a drying time, a transfer's dosing); give "
                "the duration of a " + self.kind
            )
        return self


class Start(Strict):
    """When a unit procedure starts in the batch: with an operation of an earlier one."""

    after: str = Field(description="An earlier unit procedure's id.")
    operation: str | None = Field(
        default=None, description="Its operation this one starts with (default: its end)."
    )


class Jacket(Strict):
    """The jacket (or coil) of a unit's vessel: its overall coefficient, its area (else the
    wetted area of the vessel's shell and bottom) and the medium's temperatures."""

    u: float = Field(gt=0, description="W/(m2 K), overall, content to the jacket's medium.")
    area: float | None = Field(
        default=None, gt=0, description="m2; else the wetted shell and flat bottom."
    )
    coolant_temperature: float | None = Field(
        default=None, gt=0, description="K of the cooling medium (taken as constant)."
    )
    heating_temperature: float | None = Field(
        default=None, gt=0, description="K of the heating medium (taken as constant)."
    )
    shortest_dosing: bool = Field(
        default=False,
        description="Report the shortest dosing time of each semibatch step in the vessel whose "
        "peak duty the jacket removes at the charge (its dosing schedule stretched in time; "
        "needs coolant_temperature; ADR 0073). The model keeps its declared dosing.",
        exclude_if=lambda value: not value,  # a jacket stays as it was
    )
    provenance: Provenance
    source: str = ""


class Vessel(Strict):
    """A unit's vessel, sized from its batch volume (the unit's batch, semi-batch or still
    model): the working volume over the fill fraction, rounded up to a preferred size."""

    fill_fraction: float = Field(
        default=0.8, gt=0, le=1, description="Largest working volume over the vessel's."
    )
    aspect_ratio: float = Field(
        default=1.0, gt=0, description="Straight-side height over diameter (the jacket's area)."
    )
    nominal: bool = Field(
        default=True, description="Round up to the R10 preferred numbers (ISO 3) in m3."
    )
    volume: float | None = Field(
        default=None, gt=0, description="m3: an existing vessel's, instead of sizing one."
    )
    heated_area: float | None = Field(
        default=None,
        gt=0,
        description="m2 heating the cake of a dryer (wall and plate); default: the jacket's "
        "area, else the shell and bottom wetted by the cake (the dryer's cake_density).",
        exclude_if=lambda value: value is None,  # a reactor's vessel stays as it was
    )
    jacket: Jacket | None = None
    metal_heat_capacity: float | None = Field(
        default=None,
        gt=0,
        description="kJ/K of the vessel's metal (its mass x cp) heated and cooled with the "
        "content: in the heat and cool times and duties, and in the duty of each model in the "
        "vessel (ADR 0063).",
        exclude_if=lambda value: value is None,  # a vessel stays as it was
    )
    size_from: Literal["batch", "steps"] | None = Field(
        default=None,
        description="A vessel of batch or semibatch steps: batch (the default) sizes it from "
        "their models' content; steps also from what each other step of the unit procedure "
        "takes in for one batch (a conversion step adding a second portion; ADR 0073).",
        exclude_if=lambda value: value is None,  # a vessel stays as it was
    )
    provenance: Provenance
    source: str = ""


class SeedStage(Strict):
    """One stage of a unit procedure's seed train (ADR 0090): a vessel of its own, its working
    volume given or from the inoculum it receives, its time given or its operations'."""

    id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_\-]*$")
    title: str = ""
    volume: float | None = Field(
        default=None,
        gt=0,
        description="m3 of culture at its transfer; else the previous stage's transfer over "
        "inoculum_ratio.",
    )
    inoculum_ratio: float | None = Field(
        default=None,
        gt=0,
        le=1,
        description="The inoculum it receives over its working volume (v/v); checked against "
        "the previous stage's transfer when volume is given too.",
    )
    transfer_fraction: float = Field(
        default=1.0, gt=0, le=1, description="The share of its culture sent on as inoculum."
    )
    parallel: int = Field(default=1, ge=1, description="Units that take batches in turn.")
    duration: Duration | None = Field(
        default=None, description="Its occupancy per batch, instead of operations."
    )
    operations: list[Operation] | None = Field(
        default=None,
        min_length=1,
        description="Its operations (duration, sterilise, cip, sip, uses); a transfer's start "
        "inoculates the next stage.",
    )
    vessel: Vessel | None = Field(
        default=None,
        description="Its vessel (fill fraction, a given volume, the jacket and metal of a "
        "sterilisation); default: sized at a fill fraction of 0.8 to the R10 sizes.",
    )

    @model_validator(mode="after")
    def _time(self) -> SeedStage:
        if (self.duration is None) == (self.operations is None):
            raise ValueError(f"seed stage {self.id}: give duration or operations, one of them")
        if self.volume is None and self.inoculum_ratio is None:
            raise ValueError(f"seed stage {self.id}: give volume or inoculum_ratio")
        for op in self.operations or []:
            if op.from_ is not None or op.temperatures is not None or op.stream is not None:
                raise ValueError(
                    f"seed stage {self.id}: operation {op.id}: no flowsheet step gives its time; "
                    "give its duration (or sterilise)"
                )
        return self


class UnitProcedure(Strict):
    """What one unit (a flowsheet block or step, or several steps in one vessel) does per
    batch."""

    id: str
    unit: str | None = Field(default=None, description="The flowsheet block or step.")
    units: list[str] | None = Field(
        default=None,
        min_length=1,
        description="Instead of unit: the flowsheet steps (or blocks) that run in one vessel, "
        "e.g. a filter-dryer's filter, wash, filter and dry; its occupancy is counted once.",
        exclude_if=lambda value: value is None,  # a one-unit procedure stays as it was
    )
    title: str = ""
    parallel: int = Field(
        default=1, ge=1, description="Units that take batches in turn (staggered)."
    )
    start: Start | None = Field(
        default=None,
        description="Default: when the previous unit procedure's transfer starts, else when "
        "it ends.",
    )
    operations: list[Operation] = Field(min_length=1)
    vessel: Vessel | None = Field(
        default=None,
        description="Size the unit's vessel and check its jacket (the unit: a batch or "
        "semibatch step, or a block or units holding exactly one), or a still's pot (sized from "
        "what its steps take in, or its volume; no jacket check; ADR 0063), or a dryer's vessel "
        "(its heated area, the filter's plate).",
    )
    seed_train: list[SeedStage] | None = Field(
        default=None,
        min_length=1,
        description="The seed stages that grow the inoculum, smallest first (ADR 0090): each "
        "a vessel counted in the cycle; the last's transfer starts this unit's first inoculate "
        "operation (else its first operation).",
        exclude_if=lambda value: value is None,  # a unit procedure stays as it was
    )

    @model_validator(mode="after")
    def _one_unit(self) -> UnitProcedure:
        if (self.unit is None) == (self.units is None):
            raise ValueError(f"unit procedure {self.id}: give unit or units, one of them")
        if self.units is not None and len(set(self.units)) != len(self.units):
            raise ValueError(f"unit procedure {self.id}: units: each step once")
        if self.seed_train is not None:
            ids = [s.id for s in self.seed_train]
            if len(set(ids)) != len(ids):
                raise ValueError(f"unit procedure {self.id}: seed_train: each stage id once")
            if self.seed_train[0].volume is None:
                raise ValueError(f"unit procedure {self.id}: the first seed stage needs its volume")
        return self

    def members(self) -> list[str]:
        """The flowsheet blocks or steps the procedure runs in (one vessel)."""
        return list(self.units) if self.units is not None else [self.unit or ""]

    @property
    def label(self) -> str:
        """The unit, or the units joined with +."""
        return "+".join(self.members())


class BatchSize(Strict):
    value: float = Field(gt=0)
    unit: Literal["kg", "t", "m3"]
    stream: str = Field(description="The stream this is the amount of, per batch.")
    provenance: Provenance
    source: str = ""


class Hours(Strict):
    value: float = Field(gt=0, le=8784)
    provenance: Provenance
    source: str = ""


class Recipe(Strict):
    """The batch basis and recipe of the plant."""

    schema_: str = Field(alias="schema", description=f"Always {SCHEMA}.")
    kind: Literal["recipe"]
    title: str = ""
    batch_size: BatchSize
    hours_per_year: Hours
    unit_procedures: list[UnitProcedure] = Field(min_length=1)

    @model_validator(mode="after")
    def _version(self) -> Recipe:
        if self.schema_ != SCHEMA:
            raise ValueError(unsupported_schema(self.schema_, SCHEMA))
        return self


@dataclass
class Step:
    """One operation in the timeline of a batch."""

    procedure: str
    unit: str
    operation: str
    kind: str
    start: float  # h from the batch's start
    end: float
    basis: str  # given, assumed, calculated (from the step's model)


@dataclass
class UnitCycle:
    procedure: str
    unit: str
    parallel: int
    occupancy: float  # h per batch
    cycle: float  # h: occupancy / parallel
    utilisation: float = 0.0  # cycle over the plant's cycle time


@dataclass
class VesselResult:
    """A unit's vessel sized for one batch, and its jacket against the peak duty."""

    procedure: str
    unit: str
    working_volume: float  # m3: the batch's largest content
    volume: float  # m3: the vessel's
    rounded: bool  # to a preferred size
    fill: float  # working volume over the vessel's
    diameter: float  # m
    process_temperature: float  # K (a temperature programme: its lowest, ADR 0074)
    peak_duty: float | None = None  # kW to remove at the peak (isothermal)
    jacket_area: float | None = None  # m2 at the smallest content (the charge)
    removable: float | None = None  # kW: U A (T - T_coolant) there
    coolant_temperature: float | None = None
    #: a vessel of several batch steps (ADR 0073): each step's content, peak duty and jacket
    #: (the fields above: the step with the least margin); None for one
    steps: list[dict[str, Any]] | None = None


@dataclass
class HeatResult:
    """A heat-up's or cool-down's heat per batch (ADR 0063): an operation with
    ``temperatures`` in a vessel with ``metal_heat_capacity``, the content's heat capacity and
    the vessel's metal times the change."""

    procedure: str
    unit: str
    operation: str
    kind: str  # heat or cool
    temperatures: tuple[float, float]  # K, start and end
    content_kJ: float  # kJ per batch into the content (negative: removed)
    metal_kJ: float  # kJ per batch into the vessel's metal
    hours: float  # h the operation takes
    year_average_kW: float | None = None  # its kJ per batch x batches per year / hours
    stream: str | None = None  # the energy stream its heat is written on (ADR 0075)

    @property
    def kJ(self) -> float:
        return self.content_kJ + self.metal_kJ

    @property
    def mean_kW(self) -> float | None:
        """kW over the operation: its heat over its time."""
        return self.kJ / (self.hours * 3600.0) if self.hours > 0 else None


@dataclass
class SterilisationResult:
    """A ``sterilise`` or ``sip`` operation per batch (ADR 0090): its phases and its steam."""

    procedure: str  # the unit procedure (a seed stage: <procedure>/<stage>)
    operation: str
    mode: str  # batch, continuous or vessel
    hold_temperature: float  # K
    volume: float | None  # m3 of medium
    heat_up_h: float
    hold_h: float
    cool_h: float
    heat_kJ: float  # per batch, into the medium and the metal
    cool_kJ: float
    steam_kg: float  # per batch
    assumed: list[str] = field(default_factory=list)

    @property
    def hours(self) -> float:
        """h the operation takes: heat-up, hold and cool-down (continuous: the fill)."""
        return self.heat_up_h + self.hold_h + self.cool_h


@dataclass
class UseResult:
    """What an operation uses per batch (ADR 0090): a given material, a solution's component
    (``<use>/<component>``) or a sterilisation's steam; ``key`` is what an LCA consumable's
    ``from_recipe`` matches."""

    key: str  # <procedure>/<operation>/<use>[/<component>]
    procedure: str
    operation: str
    material: str
    amount: float  # per batch, in unit
    unit: str  # kg or m3
    basis: str  # given, assumed, calculated
    source: str = ""


@dataclass
class SeedResult:
    """A seed stage of a unit procedure (ADR 0090): its vessel and its inoculum."""

    procedure: str  # <procedure>/<stage>
    stage: str
    working_volume: float  # m3 of culture at its transfer
    volume: float  # m3, its vessel's
    rounded: bool
    fill: float
    diameter: float  # m
    inoculum_ratio: float | None  # what it receives over its working volume (None: first)
    transfer: float  # m3 sent on as inoculum
    next_ratio: float | None  # transfer over the next stage's (or the unit's) working volume


@dataclass
class VentResult:
    """A vented unit's off-gas per batch (ADR 0054), for sizing its line and scrubber."""

    procedure: str
    unit: str
    stream: str
    peak_rate: float  # kmol/s at the peak, one batch
    peak_volume_flow: float  # m3/h at the vessel's (or vent condenser's) temperature, pressure
    peak_time: float | None  # s from the batch's start (the step's model)
    kmol: dict[str, float]  # given off per batch, by component
    kg: float  # given off per batch
    temperature: float  # K
    pressure: float  # kPa(a)


@dataclass
class GasDemand:
    """A gas fed on demand (ADR 0087) per batch, as the vent is: the model's peak and amount
    per hour of charge times the batch's hours of flows, for the regulator and compressor."""

    procedure: str
    unit: str
    gas: str
    peak_rate: float  # kmol/s at the peak, one batch
    peak_kg_h: float | None  # kg/h at the peak, one batch (None without the gas's molar mass)
    peak_time: float  # s from the batch's start (the step's model)
    kmol: float  # drawn per batch
    kg: float | None  # drawn per batch


@dataclass
class DosingLimit:
    """The shortest dosing of a semi-batch step its vessel's jacket allows (ADR 0073,
    ``vessel.jacket.shortest_dosing``): its schedule stretched in time until the peak duty of
    one batch equals what the jacket removes at the charge. A step coupled to another by a vent
    (:func:`.dosing.couplings`) doses with it: ``coupled`` names it, ``pair`` is the larger of
    the two shortest dosings."""

    procedure: str
    unit: str  # the semi-batch step
    declared: float  # h: from its first dose's start to its last dose's end, as declared
    removable: float | None  # kW: U A (T - T_coolant) at its charge
    shortest: float | None = None  # h, the same span; None: see reason
    peak_duty: float | None = None  # kW at the shortest (at the declared dosing without one)
    runs: int = 0  # models solved
    reason: str = ""
    coupled: str | None = None  # the step whose vent it doses, or that doses its vent
    pair: float | None = None  # h: the coupled pair's shortest dosing; None: not both known


@dataclass
class _Content:
    """What a unit's batch model gives per batch: kJ/K and m3 of the charge and of the content
    at the end, the peak duty (kW) and the process temperature (K)."""

    charge_capacity: float | None
    end_capacity: float | None
    charge_volume: float
    end_volume: float
    peak_duty: float | None
    temperature: float


#: The R10 preferred numbers (ISO 3) of one decade: the vessel sizes a volume is rounded to.
R10 = (1.0, 1.25, 1.6, 2.0, 2.5, 3.15, 4.0, 5.0, 6.3, 8.0)


def preferred(volume: float) -> float:
    """The smallest R10 preferred number (ISO 3) of m3 at or above *volume*."""
    decade = 10.0 ** math.floor(math.log10(volume))
    for _ in range(2):
        for r in R10:
            if r * decade >= volume * (1 - 1e-12):
                return r * decade
        decade *= 10.0
    return 10.0 * decade


def _diameter(volume: float, aspect: float) -> float:
    """m: the diameter of a cylinder of *volume* m3 with height = *aspect* x diameter."""
    return (4.0 * volume / (math.pi * aspect)) ** (1.0 / 3.0)


def wetted_area(content: float, diameter: float) -> float:
    """m2: the shell and flat bottom wetted by *content* m3 in a vessel of *diameter* m (a
    dished head's area is somewhat larger: a lower bound)."""
    bottom = math.pi * diameter**2 / 4.0
    return math.pi * diameter * content / bottom + bottom


def batch_hours(process: Any, recipe: Recipe, case: str) -> float:
    """h of the flowsheet's flows one batch makes: the batch size over the flowsheet's rate of
    the batch-size stream. Raises ValueError without that rate."""
    from chemeascode.domains.process.model import stream_flows

    size = recipe.batch_size
    stream = next((x for x in process.flowsheet.streams if x.id == size.stream), None)
    flows = stream_flows(process, stream, case) if stream is not None else None
    rate = None
    if flows is not None:
        rate = _volume_flow(process, flows.components) if size.unit == "m3" else flows.total
    if not rate:
        raise ValueError(f"no flow of {size.stream}: the batch's hours of flows are not known")
    trial = _TRIAL_BATCH.get()
    value = size.value if trial is None else trial
    return value * (1000.0 if size.unit == "t" else 1.0) / rate


def hours_per_batch(process: Any, case: str) -> float | None:
    """h of the flowsheet's flows one batch of ``process/recipe.yaml`` makes (its batch size
    over the flowsheet's rate of that stream); None without a recipe that loads. Raises
    ValueError when the batch-size stream has no flow. A batch still scales its boil-up time
    and energy per batch with it (:mod:`.batch_still`)."""
    recipe, _, _ = load_recipe(process.root)
    if recipe is None:
        return None
    return batch_hours(process, recipe, case)


def _vents(process: Any, recipe: Recipe, up: UnitProcedure, case: str) -> list[VentResult]:
    """The vent of each of *up*'s batch or semibatch steps per batch (ADR 0054; several steps,
    ADR 0073): :func:`_vent`."""
    found = [_vent(process, recipe, up, unit, case) for unit in _tanks(process, up)]
    return [v for v in found if v is not None]


def _vent(
    process: Any, recipe: Recipe, up: UnitProcedure, unit: str, case: str
) -> VentResult | None:
    """The vent of *up*'s batch or semibatch step *unit* per batch (ADR 0054): its model's peak
    gas rate (kmol/s per m3 of the content at the end) times the content one batch ends with,
    and what one batch gives off. None when the step has no vent or does not solve (its own
    findings say why)."""
    from chemeascode.domains.chemistry.thermochemistry import R
    from chemeascode.domains.process.stirred_tank import TankError, solve_node, tank_inlet

    node = process.nodes.get(unit)
    vent = getattr(getattr(node, "batch", None), "vent", None)
    if vent is None or getattr(node, "reactor", None) not in ("batch", "semibatch"):
        return None
    try:
        hours = batch_hours(process, recipe, case)
        solved, _ = solve_node(process, node, tank_inlet(node, _inlets(process, unit)), case)
    except (TankError, ValueError):
        return None
    comps = process.components()
    peak = (solved.peak_vent_flow or 0.0) * hours  # kmol/s of one batch
    # the gas leaves at the vessel's temperature, or a vent condenser's outlet (ADR 0062)
    leaving = solved.vent_temperature or solved.temperature
    return VentResult(
        up.id,
        unit,
        vent.stream,
        peak,
        peak * R * leaving / solved.pressure * 3600.0,
        solved.peak_vent_time,
        {n: v * hours for n, v in solved.vent.items()},
        sum(
            v * hours * (getattr(comps.get(n), "molar_mass", None) or 0.0)
            for n, v in solved.vent.items()
        ),
        leaving,
        solved.pressure,
    )


def _gas_demands(process: Any, recipe: Recipe, up: UnitProcedure, case: str) -> list[GasDemand]:
    """The gas fed on demand of each of *up*'s semibatch steps per batch (ADR 0087): the
    model's figures per hour of charge times the batch's hours of flows, as :func:`_vent`
    scales the vent; nothing for a step without one or that does not solve."""
    from chemeascode.domains.process.stirred_tank import TankError, solve_node, tank_inlet

    found: list[GasDemand] = []
    for unit in _tanks(process, up):
        node = process.nodes.get(unit)
        if not any(d.on_demand is not None for d in node.batch.dosing):
            continue
        try:
            hours = batch_hours(process, recipe, case)
            solved, _ = solve_node(process, node, tank_inlet(node, _inlets(process, unit)), case)
        except (TankError, ValueError):
            continue
        gas = solved.on_demand
        if not gas:
            continue
        found.append(
            GasDemand(
                up.id,
                unit,
                gas["gas"],
                gas["peak_kmol_s"] * hours,
                gas["peak_kg_h"] * hours if gas["peak_kg_h"] is not None else None,
                gas["peak_time_s"],
                gas["drawn_kmol_h"] * hours,
                gas["drawn_kg_h"] * hours if gas["drawn_kg_h"] is not None else None,
            )
        )
    return found


def _nodes(process: Any, up: UnitProcedure) -> list[Any]:
    """The flowsheet blocks and steps of *up*: its members and what is drawn inside them."""
    members = up.members()
    return [
        node
        for n, node in process.nodes.items()
        if process.kinds.get(n) in ("block", "step")
        and any(m in process.kinds and process.within(n, m) for m in members)
    ]


def _tanks(process: Any, up: UnitProcedure) -> list[str]:
    """The batch or semibatch steps of *up*: its members and what is drawn inside them."""
    return [
        node.id
        for node in _nodes(process, up)
        if getattr(node, "reactor", None) in ("batch", "semibatch") and node.batch is not None
    ]


def _tank(process: Any, up: UnitProcedure) -> str:
    """The batch or semibatch step of *up* (its unit, when it has none). Raises _Reference
    when *up* (a block, or its units) holds several (they size the vessel together,
    :func:`_contents`)."""
    tanks = _tanks(process, up)
    if len(tanks) > 1:
        raise _Reference(
            f"{up.label} holds {', '.join(tanks)}: several batch or semibatch steps, name one "
            "as unit: to size its vessel"
        )
    return tanks[0] if tanks else up.members()[0]


def batch_vessel(process: Any, recipe: Recipe, result: Any, node_id: str) -> Any:
    """The vessel *result* (of :func:`evaluate`) sizes from batch or semibatch step
    *node_id*'s batch: a unit procedure's unit, or a batch step of its block or units (of
    several, with that step's peak duty and jacket, ADR 0073); None when none does."""
    procedures = {up.id: up for up in recipe.unit_procedures}
    for vessel in result.vessels:
        up = procedures.get(vessel.procedure)
        if up is None:
            continue
        tanks = _tanks(process, up)
        if len(tanks) > 1 and node_id in tanks and vessel.steps is not None:
            own = next(s for s in vessel.steps if s["step"] == node_id)
            return replace(
                vessel,
                peak_duty=own["peak_duty"],
                jacket_area=own["jacket_area"],
                removable=own["removable"],
                process_temperature=own["process_temperature"],
            )
        if (tanks[0] if len(tanks) == 1 else up.members()[0]) == node_id and len(tanks) < 2:
            return vessel
    return None


def _inlets(process: Any, node_id: str) -> list[Any]:
    return [s for s in process.flowsheet.streams if (e := process.ends(s)[1]) and e.node == node_id]


def _content(process: Any, recipe: Recipe, up: UnitProcedure, case: str) -> _Content:
    """The batch content of unit procedure *up*'s unit, a batch or semibatch step:
    :func:`_content_of`. Raises ValueError."""
    return _content_of(process, recipe, _tank(process, up), case)


def _content_of(process: Any, recipe: Recipe, unit: str, case: str) -> _Content:
    """The batch content of batch or semibatch step *unit*: its model's figures (per hour of
    the flowsheet's flows) times the hours of flows one batch makes, batch size / the
    flowsheet's rate of the batch-size stream. Raises ValueError."""
    from chemeascode.domains.process.stirred_tank import (
        solve_node,
        split_inlets,
        stream_moles,
        tank_inlet,
    )

    node = process.nodes.get(unit)
    model = getattr(node, "reactor", None)
    if model not in ("batch", "semibatch") or node.batch is None:
        raise _Reference(f"{unit} is no batch or semibatch: no batch content to size")
    hours = batch_hours(process, recipe, case)
    inlets = _inlets(process, unit)
    inlet = tank_inlet(node, inlets)
    solved, _ = solve_node(process, node, inlet, case)
    # a semi-batch's, or a batch's with a head space's pad (ADR 0071): the charge stream
    charge = split_inlets(node, inlets)[0] if isinstance(inlet, list) else inlet
    comps = process.components()

    def capacity(moles: dict[str, float]) -> float | None:
        cps = [(v, getattr(comps.get(n), "liquid_heat_capacity", None)) for n, v in moles.items()]
        if any(v > 0 and not cp for v, cp in cps):
            return None
        return sum(v * (cp or 0.0) for v, cp in cps) * hours

    charged, _, _ = stream_moles(process, charge, case)
    end_volume = (solved.volume or 0.0) * hours
    charge_volume = (solved.charge_volume or solved.volume or 0.0) * hours
    rate = solved.peak_cooling_duty if model == "semibatch" else solved.peak_heat_rate
    # None: not isothermal, or the heat released is not known (no heat of reaction)
    peak = rate * end_volume if node.batch.heat == "isothermal" and rate is not None else None
    if peak is not None and node.batch.agitator_power is not None:
        peak += node.batch.agitator_power.value  # its heat is removed too (ADR 0075)
    temperature = solved.temperature
    if (program := getattr(node.batch, "program", None)) is not None:
        # ADR 0074: the jacket removes least where the programme is coldest, and the peak duty
        # may fall there (dosed cold, held warm): the lowest temperature over the batch
        end = solved.time or 0.0
        temperature = min(
            program.at(x) for x in (0.0, end, *(s for s, _ in program.points if s <= end))
        )
    return _Content(
        capacity(charged),
        capacity(solved.outlet),
        charge_volume,
        end_volume,
        peak,
        temperature,
    )


def _vessel(up: UnitProcedure, content: _Content, working: float | None = None) -> VesselResult:
    """The vessel of *up* for *content*: its volume (given, or the working volume over the
    fill fraction, rounded up), and its jacket at the charge against the peak duty. *working*
    (m3): the largest content of every step in the vessel (ADR 0073), else *content*'s."""
    vessel = up.vessel
    if working is None:
        working = max(content.charge_volume, content.end_volume)
    if vessel.volume is not None:
        volume, rounded = vessel.volume, False
    else:
        volume = working / vessel.fill_fraction
        rounded = vessel.nominal
        if rounded:
            volume = preferred(volume)
    diameter = _diameter(volume, vessel.aspect_ratio)
    found = VesselResult(
        up.id,
        up.label,
        working,
        volume,
        rounded,
        working / volume,
        diameter,
        content.temperature,
        content.peak_duty,
    )
    jacket = vessel.jacket
    if jacket is not None:
        found.jacket_area = jacket.area or wetted_area(content.charge_volume, diameter)
        found.coolant_temperature = jacket.coolant_temperature
        if jacket.coolant_temperature is not None:
            found.removable = (
                jacket.u * found.jacket_area * (content.temperature - jacket.coolant_temperature)
            ) / 1000.0
    return found


def _before_dose(up: UnitProcedure, index: int, kinds: tuple[str, ...] = ("dose", "react")) -> bool:
    """Whether *up*'s operation at *index* holds the charge rather than the end's content: it
    comes before the first ``dose`` or ``react`` (core#301: a batch has no dose, its heat-up
    before ``react`` is the charge's, as the model duty's ``heat_up``, ADR 0063). A unit
    procedure with neither keeps the end's content. In a dryer's vessel *kinds* is ``("dry",)``
    (ADR 0075): the wet cake before the drying, else the product."""
    changes = [j for j, o in enumerate(up.operations) if o.kind in kinds]
    return bool(changes) and index < changes[0]


def _jacket_time(
    up: UnitProcedure,
    op: Operation,
    content: _Content,
    before_dose: bool,
    vessel_volume: float | None = None,
    cake: VesselResult | None = None,
) -> float:
    """h to heat or cool the content by *op*'s temperatures in *up*'s jacketed vessel (of
    *vessel_volume* m3, else sized for *content*): ``t = C / (U A) ln((T_m - T_0) / (T_m -
    T_1))``, the medium at its constant temperature, the charge's content before the first dose
    or reaction (*before_dose*, :func:`_before_dose`), else the end's; in a dryer's vessel
    *cake* (ADR 0075) the wet cake before the drying, else the product, on the jacket's area or
    the vessel's heated area. Raises ValueError."""
    jacket = up.vessel.jacket if up.vessel is not None else None
    if jacket is None:
        raise ValueError(f"{up.id} has no vessel.jacket for a {op.kind} time")
    medium = jacket.heating_temperature if op.kind == "heat" else jacket.coolant_temperature
    if medium is None:
        raise ValueError(
            f"vessel.jacket has no {'heating' if op.kind == 'heat' else 'coolant'}_temperature"
        )
    start, end = op.temperatures or (0.0, 0.0)
    if (medium - end) * (end - start) <= 0:
        raise ValueError(f"the medium at {medium:g} K cannot {op.kind} the content to {end:g} K")
    capacity = content.charge_capacity if before_dose else content.end_capacity
    if capacity is None:
        raise ValueError("no liquid_heat_capacity of the content")
    capacity += up.vessel.metal_heat_capacity or 0.0  # the metal heats and cools with it
    if cake is not None:
        area = jacket.area or cake.jacket_area
        if not area:
            raise ValueError("no area: give vessel.jacket.area, or the dryer's heated area")
    else:
        volume = content.charge_volume if before_dose else content.end_volume
        if vessel_volume is None:
            vessel_volume = _vessel(up, content).volume
        diameter = _diameter(vessel_volume, up.vessel.aspect_ratio)
        area = jacket.area or wetted_area(volume, diameter)
    ua = jacket.u * area / 1000.0  # kW/K
    return capacity / ua * math.log((medium - start) / (medium - end)) / 3600.0


def _steps_vessel(up: UnitProcedure, contents: dict[str, _Content], working: float) -> VesselResult:
    """The vessel of *up*'s several batch steps (ADR 0073): sized for *working* m3, the largest
    content of its steps; each step's jacket at its own charge against its own peak duty in
    ``steps``, and the step with the least margin (removable less peak) in the fields."""
    found = {step: _vessel(up, content, working) for step, content in contents.items()}

    def margin(item: tuple[str, VesselResult]) -> float:
        r = item[1]
        if r.removable is None or r.peak_duty is None:
            return math.inf
        return r.removable - r.peak_duty

    _, governing = min(found.items(), key=margin)
    return replace(
        governing,
        steps=[
            {
                "step": step,
                "charge_volume": contents[step].charge_volume,
                "end_volume": contents[step].end_volume,
                "process_temperature": r.process_temperature,
                "peak_duty": r.peak_duty,
                "jacket_area": r.jacket_area,
                "removable": r.removable,
            }
            for step, r in found.items()
        ],
    )


def _jacketed_step(ops: list[Operation], j: int, tanks: list[str]) -> tuple[str, bool]:
    """Of a vessel of several batch steps *tanks* (ADR 0073): the step whose content operation
    *j* of *ops* heats or cools, and whether that is its charge. The step of the next operation
    from: one of them, its charge when none of its operations came before; after the last such
    operation, the end of its step. Without an operation from: any of them, by the kinds: the
    first step's charge before every dose and react, the last step's end after them; raises
    ValueError between them (which step's content is not known)."""
    following = next((o.from_ for o in ops[j + 1 :] if o.from_ in tanks), None)
    if following is not None:
        return following, not any(o.from_ == following for o in ops[:j])
    previous = next((o.from_ for o in reversed(ops[:j]) if o.from_ in tanks), None)
    if previous is not None:
        return previous, False
    reacting = ("dose", "react")
    if not any(o.kind in reacting for o in ops[j + 1 :]):
        return tanks[-1], False
    if not any(o.kind in reacting for o in ops[:j]):
        return tanks[0], True
    raise ValueError(
        f"no operation names one of {', '.join(tanks)} in from:, so the batch step whose "
        "content it heats or cools between the doses and reactions is not known"
    )


def _other_steps(
    process: Any, recipe: Recipe, up: UnitProcedure, tanks: list[str], case: str
) -> tuple[float, str] | None:
    """(m3, step): the most material one batch brings into a step of *up* that is none of its
    batch steps *tanks* (its material inlets from their components' liquid molar volumes; a
    filter with a displacement wash holds the slurry or the cake with the wash, never both:
    :func:`_displaced`, as :func:`_step_contents` takes it); None when there is none or no
    volume is known."""
    from chemeascode.domains.process.model import stream_flows

    try:
        hours = batch_hours(process, recipe, case)
    except ValueError:
        return None
    found = None
    for node in _nodes(process, up):
        if node.id in tanks:
            continue
        inlets = [s for s in _inlets(process, node.id) if s.kind == "material"]
        volumes = [
            (s, v)
            for s in inlets
            if (v := _volume_flow(process, stream_flows(process, s, case).components)) is not None
        ]
        if not volumes:
            continue
        flow = sum(v for _, v in volumes)
        if getattr(getattr(node, "solid_separation", None), "wash", None) is not None:
            flow = _displaced(process, node, inlets, volumes, case, flow)
        if found is None or flow * hours > found[0]:
            found = (flow * hours, node.id)
    return found


def _traced(process: Any, stream_id: str, members: set[str]) -> bool:
    """Whether stream *stream_id* comes out of one of *members*, directly or through steps with
    one material inlet each (:data:`.dosing.TRACE_DEPTH` at most)."""
    from chemeascode.domains.process.dosing import TRACE_DEPTH

    streams = {s.id: s for s in process.flowsheet.streams}
    stream = streams.get(stream_id)
    for _ in range(TRACE_DEPTH + 1):
        start = process.ends(stream)[0] if stream is not None else None
        if start is None:
            return False
        if start.node in members:
            return True
        upstream = [s for s in _inlets(process, start.node) if s.kind == "material"]
        if len(upstream) != 1:
            return False
        stream = upstream[0]
    return False


def _transfer_time(process: Any, up: UnitProcedure, step_id: str) -> float:
    """h of a ``transfer`` from: semibatch *step_id* (ADR 0073): the time of its dose of what
    *up*'s steps make (from the dose's start to its end). Raises _Reference."""
    node = process.nodes.get(step_id)
    if getattr(node, "reactor", None) != "semibatch" or node.batch is None:
        raise _Reference(f"{step_id} is no semibatch: no dose to take a transfer's time from")
    members = {n.id for n in _nodes(process, up)}
    for dose in node.batch.dosing:
        if dose.on_demand is None and _traced(process, dose.stream, members):
            segments = dose.segments()
            return (segments[-1][1] - segments[0][0]) / 3600.0
    raise _Reference(f"no dose of {step_id} takes what {up.label} makes")


def _dosing_limit(
    process: Any, recipe: Recipe, up: UnitProcedure, step: str, vessel: VesselResult, case: str
) -> DosingLimit | None:
    """The shortest dosing of semibatch step *step* whose peak duty the jacket of *vessel* (its
    figures for *step*) removes at the charge (ADR 0073, :func:`.dosing.shortest_factor`);
    None for a step that is no semibatch."""
    from chemeascode.domains.process.dosing import dosing_time, peak_at, shortest_factor
    from chemeascode.domains.process.stirred_tank import TankError

    node = process.nodes.get(step)
    if getattr(node, "reactor", None) != "semibatch" or node.batch is None:
        return None
    declared = dosing_time(node) / 3600.0
    found = DosingLimit(up.id, step, declared, vessel.removable)
    if node.batch.dosing and all(d.on_demand is not None for d in node.batch.dosing):
        found.reason = (  # ADR 0087: no dosing time to shorten
            "every dose is fed on demand: the gas follows its uptake, limited by kLa and the "
            "pressure, not by a dosing time"
        )
        return found
    if vessel.removable is None:
        found.reason = "no vessel.jacket.coolant_temperature"
        return found
    if vessel.removable <= 0:  # no dosing time helps a jacket that removes nothing
        found.reason = (
            f"the coolant at {vessel.coolant_temperature:g} K is not colder than the process at "
            f"{vessel.process_temperature:g} K: the jacket removes no heat"
        )
        return found
    if node.batch.heat != "isothermal":
        found.reason = "an adiabatic semi-batch has no cooling duty"
        return found
    try:
        peak = peak_at(
            process, node, _inlets(process, step), case, batch_hours(process, recipe, case)
        )
        limit = shortest_factor(peak, vessel.removable)
    except (TankError, ValueError) as failure:
        found.reason = f"the model does not solve: {failure}"
        return found
    found.runs, found.peak_duty, found.reason = limit.runs, limit.peak, limit.reason
    if limit.factor is not None:
        found.shortest = declared * limit.factor
    return found


def _jacket_heat(
    up: UnitProcedure, op: Operation, content: _Content, before_dose: bool, hours: float
) -> HeatResult:
    """The heat of *op* (a heat or cool with temperatures) per batch: the content's (the
    charge's before the first dose or reaction, else the end's) and the vessel's metal times
    the change."""
    start, end = op.temperatures or (0.0, 0.0)
    capacity = (content.charge_capacity if before_dose else content.end_capacity) or 0.0
    metal = (up.vessel.metal_heat_capacity if up.vessel is not None else None) or 0.0
    return HeatResult(
        up.id,
        up.label,
        op.id,
        op.kind,
        (start, end),
        capacity * (end - start),
        metal * (end - start) if metal else 0.0,  # no -0.0 for a cool-down
        hours,
    )


#: The sterilisation's defaults, reported as assumed when the recipe leaves them out.
_STERILISE_DEFAULTS = {
    "hold_temperature": "K, 121 degC (Doran 2013, ch. 14)",
    "density": "kg/m3, water-like",
    "heat_capacity": "kJ/(kg K), water's",
    "steam_latent_heat": "kJ/kg, saturated steam at 300 kPa(a) (IAPWS-95)",
}


def _sterilised(
    procedure: str,
    op: Operation,
    vessel: Vessel | None,
    working: float | None,
    vessel_volume: float | None,
) -> SterilisationResult:
    """*op*'s sterilisation (ADR 0090, :mod:`.sterilisation`) in *vessel*: of *working* m3 of
    medium unless it gives its volume, on the jacket of the vessel of *vessel_volume* m3 (else
    the vessel's given volume, else sized for the medium). Raises ValueError."""
    from chemeascode.domains.process import sterilisation as ster

    spec = op.sterilise
    assert spec is not None
    assumed = [
        f"{name} {getattr(spec, name):g} {why}"
        for name, why in _STERILISE_DEFAULTS.items()
        if name not in spec.model_fields_set
        and (spec.mode != "vessel" or name in ("hold_temperature", "steam_latent_heat"))
    ]
    metal = (vessel.metal_heat_capacity if vessel is not None else None) or 0.0
    latent = spec.steam_latent_heat
    if spec.mode == "vessel":
        if not metal:
            raise ValueError("a sip heats the vessel's metal: give vessel.metal_heat_capacity")
        done = ster.vessel(
            metal=metal,
            start=spec.start_temperature,
            hold=spec.hold_temperature,
            heat_up_h=spec.heat_up.hours(),  # type: ignore[union-attr]
            hold_h=spec.hold.hours(),  # type: ignore[union-attr]
            latent=latent,
        )
    else:
        volume = spec.volume or working
        if not volume:
            raise ValueError("no medium volume: give sterilise.volume, or size the vessel")
        if spec.mode == "continuous":
            done = ster.continuous(
                volume=volume,
                density=spec.density,
                heat_capacity=spec.heat_capacity,
                start=spec.start_temperature,
                hold=spec.hold_temperature,
                flow=spec.flow,  # type: ignore[arg-type]
                heat_recovery=spec.heat_recovery,
                latent=latent,
            )
        else:
            jacket = vessel.jacket if vessel is not None else None
            if jacket is None or jacket.heating_temperature is None:
                raise ValueError(
                    "an in situ sterilisation heats on the vessel's jacket: give vessel.jacket "
                    "(u, heating_temperature, coolant_temperature)"
                )
            if vessel_volume is None:
                vessel_volume = vessel.volume  # type: ignore[union-attr]
            if vessel_volume is None:
                vessel_volume = volume / vessel.fill_fraction  # type: ignore[union-attr]
                if vessel.nominal:  # type: ignore[union-attr]
                    vessel_volume = preferred(vessel_volume)
            diameter = _diameter(vessel_volume, vessel.aspect_ratio)  # type: ignore[union-attr]
            ua = jacket.u * (jacket.area or wetted_area(volume, diameter)) / 1000.0
            done = ster.batch(
                volume=volume,
                density=spec.density,
                heat_capacity=spec.heat_capacity,
                metal=metal,
                start=spec.start_temperature,
                hold=spec.hold_temperature,
                end=spec.end_temperature,  # type: ignore[arg-type]
                hold_h=spec.hold.hours(),  # type: ignore[union-attr]
                ua_heat=ua,
                heating_temperature=jacket.heating_temperature,
                ua_cool=ua,
                coolant_temperature=jacket.coolant_temperature,
                latent=latent,
            )
    return SterilisationResult(
        procedure,
        op.id,
        done.mode,
        done.hold_temperature,
        done.volume,
        done.heat_up_h,
        done.hold_h,
        done.cool_h,
        done.heat_kJ,
        done.cool_kJ,
        done.steam_kg,
        assumed,
    )


def _uses(
    procedure: str, op: Operation, solutions: Any, masses: dict[str, float | None]
) -> list[UseResult]:
    """What *op* uses per batch (ADR 0090): each material in kg or m3, each solution's
    components in kg (:func:`.solutions.expand`, at its amount, else its own volume). Raises
    ValueError for a solution that is not in *solutions* or cannot be made up."""
    from chemeascode.domains.process.solutions import expand

    found = []
    for use in op.uses:
        key = f"{procedure}/{op.id}/{use.id}"
        if use.material is not None:
            unit, factor = USE_UNITS[use.unit]
            found.append(
                UseResult(
                    key,
                    procedure,
                    op.id,
                    use.material,
                    (use.amount or 0.0) * factor,
                    unit,
                    use.provenance,
                    use.source,
                )
            )
            continue
        solution = next(
            (s for s in (solutions.solutions if solutions else []) if s.id == use.solution), None
        )
        if solution is None:
            raise _Reference(f"{use.solution} is no solution of process/solutions.yaml")
        unit, factor = USE_UNITS[use.unit]
        amount = use.amount * factor if use.amount is not None else None
        made = expand(
            solution,
            masses,
            volume=amount if unit == "m3" else None,
            mass=amount if unit == "kg" else None,
        )
        source = f"solution {solution.id}: {made.volume_m3:.6g} m3 at {made.density:g} kg/m3"
        for material, kg in made.kg.items():
            found.append(
                UseResult(
                    f"{key}/{material}",
                    procedure,
                    op.id,
                    material,
                    kg,
                    "kg",
                    "calculated",
                    "; ".join(s for s in (use.source, source) if s),
                )
            )
    return found


def _steam_use(done: SterilisationResult) -> UseResult:
    return UseResult(
        f"{done.procedure}/{done.operation}/steam",
        done.procedure,
        done.operation,
        "steam",
        done.steam_kg,
        "kg",
        "calculated",
        f"{done.mode} sterilisation: {done.heat_kJ / 1000:.6g} MJ over the latent heat",
    )


def _dryer_content(process: Any, recipe: Recipe, up: UnitProcedure, case: str) -> _Content:
    """The content of *up*'s dryer per batch (ADR 0075): the wet cake (its inlet) as the
    charge, at the dryer's ``energy.heat_capacity`` (else as the product), the dried product
    as the end, at the components' ``liquid_heat_capacity`` (kJ/K None when one is missing),
    at the drying temperature. Raises ValueError."""
    from chemeascode.domains.process import dryer as drying
    from chemeascode.domains.process.model import stream_flows

    node, _ = _solids(process, up)
    if node is None:
        raise ValueError(f"{up.label} holds no dryer: a jacket time needs a batch or a dryer")
    hours = batch_hours(process, recipe, case)
    inlet = _one_inlet(process, node)
    result, _ = drying.solve_node(process, node, inlet, case)
    comps = process.components()

    def capacity(kg: dict[str, float] | None) -> float | None:
        total = 0.0
        for n, v in (kg or {}).items():
            c = comps.get(n)
            mw, cp = getattr(c, "molar_mass", None), getattr(c, "liquid_heat_capacity", None)
            if v > 0 and not (mw and cp):
                return None
            total += v / mw * cp if v > 0 else 0.0  # type: ignore[operator]
        return total * hours

    wet = stream_flows(process, inlet, case).components
    energy = node.dryer.energy
    if energy is not None and wet is not None:
        # the dryer's own heat capacity of the wet cake, as its balance heats the cake on from
        # where a heat-up before the drying left it (dryer_cake)
        cake = sum(wet.values()) * energy.heat_capacity * hours
    else:
        cake = capacity(wet)
    return _Content(cake, capacity(result.product), 0.0, 0.0, None, node.dryer.temperature)


def dryer_metal(process: Any, node_id: str) -> tuple[float, float | None, str] | None:
    """The metal of the recipe vessel dryer *node_id* runs in (ADR 0075): (kJ/K of its
    ``metal_heat_capacity``, K the vessel was left at, the unit procedure's id); the
    temperature is the end of the last operation with ``temperatures`` before the ``dry`` in
    the procedure's cycle (a cool-down before the discharge: the next batch starts from it),
    None without one (the wet cake's then). None without such a vessel."""
    found = vessel_metal(process, node_id)
    if found is None:
        return None
    metal, procedure, recipe = found
    up = next(u for u in recipe.unit_procedures if u.id == procedure)
    ops = up.operations
    at = next((i for i, o in enumerate(ops) if o.kind == "dry" and o.from_ == node_id), None)
    if at is None:
        at = next((i for i, o in enumerate(ops) if o.kind == "dry"), len(ops))
    for k in range(1, len(ops) + 1):
        op = ops[(at - k) % len(ops)]
        if op.temperatures is not None:
            return metal, op.temperatures[1], procedure
    return metal, None, procedure


def dryer_cake(process: Any, node_id: str) -> tuple[float, str] | None:
    """(K, the operation's id) the recipe brings dryer *node_id*'s wet cake to before the
    drying (ADR 0075): the end of the last ``heat`` or ``cool`` with ``temperatures`` before
    the ``dry`` in the unit procedure that holds the dryer, in its order (the wet cake is new
    each batch: a cool-down after the ``dry`` acts on the product); that operation's heat is
    its own, so the dryer heats the cake from there. None without one."""
    recipe, _, _ = load_recipe(process.root)
    if recipe is None:
        return None
    for up in recipe.unit_procedures:
        if not any(node.id == node_id for node in _nodes(process, up)):
            continue
        ops = up.operations
        at = next((i for i, o in enumerate(ops) if o.kind == "dry" and o.from_ == node_id), None)
        if at is None:
            at = next((i for i, o in enumerate(ops) if o.kind == "dry"), 0)
        before = [o for o in ops[:at] if o.temperatures is not None]
        return (before[-1].temperatures[1], before[-1].id) if before else None  # type: ignore[index]
    return None


def dryer_cooled(process: Any, node_id: str) -> str | None:
    """The id of the first ``heat`` or ``cool`` with ``temperatures`` after the ``dry`` in the
    unit procedure that holds dryer *node_id*, in its order: it heats or cools the dried
    product, as the dryer's ``cooling.product_temperature`` does (each once: ADR 0075). None
    without one, or without a ``dry``."""
    recipe, _, _ = load_recipe(process.root)
    if recipe is None:
        return None
    for up in recipe.unit_procedures:
        if not any(node.id == node_id for node in _nodes(process, up)):
            continue
        ops = up.operations
        at = next((i for i, o in enumerate(ops) if o.kind == "dry" and o.from_ == node_id), None)
        if at is None:
            at = next((i for i, o in enumerate(ops) if o.kind == "dry"), len(ops))
        return next((o.id for o in ops[at + 1 :] if o.temperatures is not None), None)
    return None


def vessel_metal(process: Any, node_id: str) -> tuple[float, str, Recipe] | None:
    """The metal of the vessel step or block *node_id* runs in (ADR 0063): (kJ/K of the
    vessel's ``metal_heat_capacity``, the unit procedure's id, the recipe); None without a
    recipe, or a vessel with metal holding *node_id*."""
    recipe, _, _ = load_recipe(process.root)
    if recipe is None:
        return None
    for up in recipe.unit_procedures:
        metal = up.vessel.metal_heat_capacity if up.vessel is not None else None
        if metal is None:
            continue
        if any(node.id == node_id for node in _nodes(process, up)):
            return metal, up.id, recipe
    return None


def metal_of(process: Any, node_id: str, case: str) -> tuple[float, float, str] | None:
    """The metal of the vessel step or block *node_id* runs in (ADR 0063): (kJ/K of the
    vessel's ``metal_heat_capacity``, h of the flowsheet's flows one batch makes, the unit
    procedure's id); None without a recipe, or a vessel with metal holding *node_id*. Raises
    ValueError when the batch's hours are not known."""
    found = vessel_metal(process, node_id)
    if found is None:
        return None
    metal, procedure, recipe = found
    return metal, batch_hours(process, recipe, case), procedure


def _stills(process: Any, up: UnitProcedure) -> list[Any]:
    """The still steps among *up*'s steps."""
    return [n for n in _nodes(process, up) if getattr(n, "still", None) is not None]


def _solids(process: Any, up: UnitProcedure) -> tuple[Any, Any]:
    """(the dryer, the filter with a filtration) among *up*'s steps, either None."""
    nodes = _nodes(process, up)
    dryer = next((n for n in nodes if getattr(n, "dryer", None) is not None), None)
    separation = next(
        (n for n in nodes if getattr(getattr(n, "solid_separation", None), "filtration", None)),
        None,
    )
    return dryer, separation


def _one_inlet(process: Any, node: Any) -> Any:
    from chemeascode.domains.process.dryer import DryerError

    inlets = [s for s in _inlets(process, node.id) if s.kind == "material"]
    if len(inlets) != 1:
        raise DryerError(f"{node.id}: {len(inlets)} material inlet streams, one needed")
    return inlets[0]


def _step_contents(
    process: Any, recipe: Recipe, up: UnitProcedure, case: str, skip: str | None = None
) -> float | None:
    """m3: the largest material that one batch brings into a step of *up* (the slurry a
    filter-dryer takes, the reslurry wash; a displacement wash: :func:`_displaced`), each
    member's material inlets per batch from their components' liquid molar volumes; None when
    none can be calculated. *skip*: a step whose
    content is known otherwise (the dryer with a cake_density)."""
    from chemeascode.domains.process.model import stream_flows

    try:
        hours = batch_hours(process, recipe, case)
    except ValueError:
        return None
    found = None
    for node in _nodes(process, up):
        if node.id == skip:
            continue
        flow = 0.0
        known = False
        volumes = []
        inlets = [s for s in _inlets(process, node.id) if s.kind == "material"]
        for stream in inlets:
            volume = _volume_flow(process, stream_flows(process, stream, case).components)
            if volume is not None:
                flow += volume
                known = True
                volumes.append((stream, volume))
        if known and getattr(getattr(node, "solid_separation", None), "wash", None) is not None:
            flow = _displaced(process, node, inlets, volumes, case, flow)
        if known:
            found = max(found or 0.0, flow * hours)
    return found


def _displaced(
    process: Any,
    node: Any,
    inlets: list[Any],
    volumes: list[tuple[Any, float]],
    case: str,
    total: float,
) -> float:
    """m3/h that filter *node* with a displacement wash holds at once (ADR 0076): the slurry,
    or later the unwashed cake with the wash on it, never both (the slurry's filtrate drains
    before the wash passes). *inlets*: its material inlets, *volumes* the m3/h of those
    known; *total*, their sum, when the cake cannot be calculated."""
    from chemeascode.domains.process.crystallization import CrystallizationError, filter_node

    port = node.solid_separation.wash.port
    wash = sum(v for s, v in volumes if (end := process.ends(s)[1]) and end.port == port)
    try:
        _, _, washed = filter_node(process, node, inlets, case)
    except CrystallizationError:
        return total
    cake = _volume_flow(process, washed["unwashed_cake"]) if washed is not None else None
    return total if cake is None else max(total - wash, cake + wash)


def _wet_cake(process: Any, recipe: Recipe, dryer: Any, case: str) -> float | None:
    """m3: dryer step *dryer*'s wet cake of one batch (its inlet over its cake_density); None
    without a cake_density. Raises ValueError."""
    from chemeascode.domains.process.model import stream_flows

    density = dryer.dryer.cake_density
    if density is None:
        return None
    wet = stream_flows(process, _one_inlet(process, dryer), case).total
    if wet is None:
        raise ValueError(f"no flow of {dryer.id}'s wet cake")
    return wet * batch_hours(process, recipe, case) / density.value


def _heated_area(
    process: Any, recipe: Recipe, up: UnitProcedure, case: str, diameter: float
) -> float | None:
    """m2 heating the cake in *up*'s vessel of *diameter*: ``vessel.heated_area``, else the
    jacket's area, else the shell and bottom the dryer's wet cake wets; None when none is
    known. Raises ValueError."""
    vessel = up.vessel
    heated = vessel.heated_area or (vessel.jacket.area if vessel.jacket else None)
    dryer, _ = _solids(process, up)
    if heated is None and dryer is not None:
        cake = _wet_cake(process, recipe, dryer, case)
        if cake:
            heated = wetted_area(cake, diameter)
    return heated


def _cake_vessel(process: Any, recipe: Recipe, up: UnitProcedure, case: str) -> VesselResult:
    """The vessel of a filter-dryer or dryer procedure *up*: its largest content of one batch
    over the fill fraction, rounded up, or the given volume. The content is the largest of the
    wet cake (the dryer's inlet over its cake_density) and what each of its steps takes in (the
    slurry, the reslurry wash: :func:`_step_contents`). Its heated area is given, the jacket's,
    or the shell and bottom the cake wets (in ``jacket_area``). Raises ValueError."""

    vessel = up.vessel
    dryer, _ = _solids(process, up)
    cake = None
    temperature = 0.0
    measured = None
    if dryer is not None:
        temperature = dryer.dryer.temperature
        cake = _wet_cake(process, recipe, dryer, case)
        if cake is not None:
            measured = dryer.id
    contents = _step_contents(process, recipe, up, case, skip=measured)
    working = max(cake or 0.0, contents or 0.0) or None
    if vessel.volume is not None:
        volume, rounded = vessel.volume, False
    elif working:
        volume = working / vessel.fill_fraction
        rounded = vessel.nominal
        if rounded:
            volume = preferred(volume)
    else:
        raise ValueError(
            "no vessel volume: give vessel.volume, or the dryer's cake_density (or the "
            "liquid_molar_volume of what the steps take in) to size it"
        )
    diameter = _diameter(volume, vessel.aspect_ratio)
    heated = vessel.heated_area or (vessel.jacket.area if vessel.jacket else None)
    if heated is None and cake:
        heated = wetted_area(cake, diameter)
    return VesselResult(
        up.id,
        up.label,
        working or 0.0,
        volume,
        rounded,
        (working or 0.0) / volume,
        diameter,
        temperature,
        jacket_area=heated,
    )


def _solids_time(
    process: Any,
    recipe: Recipe,
    op: Operation,
    vessel: VesselResult | None,
    case: str,
) -> float:
    """h: the drying time (dry) of dryer *op.from_*, or the filtration time (filter, Ruth) of
    filter *op.from_*, of one batch in the unit procedure's *vessel*. Raises _Reference, or
    ValueError when it cannot be calculated."""
    from chemeascode.domains.process import dryer as drying
    from chemeascode.domains.process.crystallization import filter_node, separate_node
    from chemeascode.domains.process.solids import solid_components

    node = process.nodes.get(op.from_ or "")
    if op.kind == "dry":
        spec = getattr(node, "dryer", None)
        if spec is None:
            raise _Reference(f"{op.from_} is no dryer (dryer:)")
        if spec.drying_time is not None:
            return drying.drying_hours(spec, 0.0, None)
        result, _ = drying.solve_node(process, node, _one_inlet(process, node), case)
        evaporated = result.evaporated_kg_h * batch_hours(process, recipe, case)
        return drying.drying_hours(spec, evaporated, vessel.jacket_area if vessel else None)
    sep = getattr(node, "solid_separation", None)
    if sep is None or sep.filtration is None:
        raise _Reference(f"{op.from_} is no solid_separation with filtration:")
    if sep.wash is None:
        ports, _ = separate_node(process, node, _one_inlet(process, node), case)
        washed = None
    else:  # ADR 0076: the slurry's filtrate by Ruth, then the wash's at the final rate
        inlets = [s for s in _inlets(process, node.id) if s.kind == "material"]
        ports, _, washed = filter_node(process, node, inlets, case)
    hours = batch_hours(process, recipe, case)
    # the slurry's filtration builds the cake before the wash dissolves any of it
    cake = washed["unwashed_cake"] if washed is not None else ports[sep.outlets["cake"]]
    filtrate = washed["filtrate"] if washed is not None else ports[sep.outlets["filtrate"]]
    solid = sum(v for n, v in cake.items() if n in solid_components(process)) * hours
    volume = drying.filtrate_volume(process, filtrate, sep.filtration) * hours
    area = sep.filtration.area or (drying.filter_area(vessel.diameter) if vessel else None)
    if area is None:
        raise ValueError("no filter area: give filtration.area or the unit procedure's vessel")
    found = drying.ruth_hours(sep.filtration, solid, volume, area)
    if washed is not None:
        wash = drying.filtrate_volume(process, washed["wash_filtrate"], sep.filtration) * hours
        found += drying.wash_hours(sep.filtration, solid, wash, area)
    return found


@dataclass
class RecipeResult:
    title: str
    batch_size: float
    batch_unit: str
    stream: str
    hours_per_year: float
    cycle_time: float | None = None  # h
    bottleneck: str | None = None
    batches_per_year: float | None = None
    makespan: float | None = None  # h, one batch from start to end
    rate: float | None = None  # of the batch-size stream, kg/h (m3/h for m3)
    flowsheet_rate: float | None = None
    units: list[UnitCycle] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)
    vessels: list[VesselResult] = field(default_factory=list)
    vents: list[VentResult] = field(default_factory=list)
    #: the heat-ups' and cool-downs' heat per batch (ADR 0063), operations with temperatures
    heats: list[HeatResult] = field(default_factory=list)
    #: the shortest dosing the jackets allow (ADR 0073, vessel.jacket.shortest_dosing)
    dosing: list[DosingLimit] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    #: operator-hours per batch: each operation's hours x its ``operators`` (ADR 0089); None
    #: when no operation gives operators
    operator_hours: float | None = None
    #: ADR 0090: the seed stages, the sterilisations and what the operations use per batch
    seed: list[SeedResult] = field(default_factory=list)
    sterilisations: list[SterilisationResult] = field(default_factory=list)
    uses: list[UseResult] = field(default_factory=list)
    #: ADR 0087: the gases fed on demand per batch, as ``vents``
    gases: list[GasDemand] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        found = asdict(self)
        for name in ("seed", "sterilisations", "uses", "gases"):
            if not found[name]:
                del found[name]  # a recipe without them reports as in 1.12.0
        found["findings"] = [f.format() for f in self.findings]
        if self.operator_hours is None:
            del found["operator_hours"]  # a recipe without operators reports as in 1.12.0
        for vessel in found["vessels"]:
            if vessel["steps"] is None:
                del vessel["steps"]  # a vessel of one batch step reports as in 1.12.0
        if not self.dosing:
            del found["dosing"]
        if self.heats:
            for entry, heat in zip(found["heats"], self.heats, strict=True):
                entry["kJ"], entry["mean_kW"] = heat.kJ, heat.mean_kW
                if heat.stream is None:
                    del entry["stream"]  # a heat on no stream reports as in 1.12.0
        else:
            del found["heats"]  # a recipe without a vessel's metal reports as in 1.9.0
        return found


def load_recipe(root: Path) -> tuple[Recipe | None, Any, list[Finding]]:
    """process/recipe.yaml: its model, YAML nodes and schema findings (None without it)."""
    from chemeascode.domains.process.model import _load_optional

    return _load_optional(root, RECIPE_FILE, Recipe, SCHEMA, "cheme.recipe-schema", "recipe")


def _column_time(process: Any, step_id: str, case: str) -> float:
    """h: the step time of column *step_id* per batch, its cycles times its cycle (ADR 0083).
    Raises _Reference, or ValueError (ColumnError) when the column does not solve."""
    from chemeascode.domains.process.columns import solve_node

    node = process.nodes.get(step_id)
    if getattr(node, "column", None) is None:
        raise _Reference(f"{step_id} is no column (column:)")
    return solve_node(process, node, case).step_hours


class _Reference(ValueError):
    """A ``from:`` that names no step whose model gives the duration."""


def _duration_from(process: Any, step_id: str, kind: str, case: str) -> float:
    """h: the dosing time (dose) or reaction time (react) of batch or semi-batch *step_id*, or
    the boil-up time (distil) of still *step_id*. Raises _Reference, or ValueError (TankError,
    StillError) when the model does not solve."""
    from chemeascode.domains.process.stirred_tank import solve_node, tank_inlet

    node = process.nodes.get(step_id)
    still = getattr(node, "still", None)
    if kind == "distil" or still is not None:
        from chemeascode.domains.process.batch_still import inlets_of
        from chemeascode.domains.process.batch_still import solve_node as solve_still

        if still is None:
            raise _Reference(f"{step_id} is no still (still:): no boil-up time")
        if kind != "distil":
            raise _Reference(f"{step_id} is a still: from: it on a distil operation")
        solved, _ = solve_still(process, node, inlets_of(process, node), case)
        if getattr(still, "heat_up_time", False):  # the heat-up's time too (ADR 0068)
            if solved.heat_up_time is None:
                raise ValueError(f"{step_id}'s heat_up_time: no {solved.heat_up_time_missing}")
            return (solved.time + solved.heat_up_time) / 3600.0
        return solved.time / 3600.0
    model = getattr(node, "reactor", None)
    if model not in ("batch", "semibatch") or node.batch is None:
        raise _Reference(f"{step_id} is no batch or semibatch with batch:")
    batch = node.batch
    if kind == "dose":
        if model != "semibatch":
            raise _Reference(f"{step_id} doses nothing (reactor {model})")
        return batch.dosing_end() / 3600.0
    if batch.time is not None:
        return batch.time / 3600.0
    if batch.target is None:
        return 0.0  # a semi-batch that ends with its dosing
    inlets = [
        s for s in process.flowsheet.streams if (e := process.ends(s)[1]) and e.node == step_id
    ]
    solved, _ = solve_node(process, node, tank_inlet(node, inlets), case)
    return ((solved.time or 0.0) - (solved.dosing_time or 0.0)) / 3600.0


def evaluate(
    process: Any,
    recipe: Recipe,
    doc: Any = None,
    case: str | None = None,
    *,
    check_basis: bool = True,
) -> RecipeResult:
    """The cycle of *recipe* on *process* in *case* (default: the default case) with its
    ``cheme.recipe-*`` findings (see the module docstring); without the basis check unless
    *check_basis*."""
    case = case or process.flowsheet.default_case()
    size = recipe.batch_size
    result = RecipeResult(
        recipe.title, size.value, size.unit, size.stream, recipe.hours_per_year.value
    )

    def add(level: str, rule: str, message: str, loc: list[Any], hint: str, ids=()) -> None:
        result.findings.append(
            Finding(
                RECIPE_FILE,
                level,  # type: ignore[arg-type]
                f"cheme.recipe-{rule}",
                message,
                line=_yaml_line(doc, loc) if doc is not None else None,
                ids=list(ids),
                hint=hint,
            )
        )

    seen: set[str] = set()
    claimed: dict[str, tuple[str, bool]] = {}  # step -> (its unit procedure, in a units: list)
    timeline: dict[str, list[Step]] = {}
    clock_end = 0.0
    failed = False
    unstaffed: list[str] = []  # operations without operators (ADR 0089)
    uncounted: list[tuple[str, list[Any], list[str]]] = []  # seed stages given as a duration
    for k, up in enumerate(recipe.unit_procedures):
        at = ["unit_procedures", k]
        if up.id in seen:
            add("error", "reference", f"unit procedure {up.id} twice", [*at, "id"], "one id each")
        seen.add(up.id)
        many = up.units is not None
        for i, member in enumerate(up.members()):
            where = [*at, "units", i] if many else [*at, "unit"]
            if process.kinds.get(member) not in ("block", "step"):
                add(
                    "error",
                    "reference",
                    f"{up.id}: unit {member} is no block or step of the flowsheet",
                    where,
                    "name the flowsheet block or step the unit procedure runs in",
                    [up.id],
                )
                continue
            other = claimed.get(member)
            if other is not None and other[0] != up.id and (many or other[1]):
                add(
                    "error",
                    "reference",
                    f"{up.id}: {member} is in the vessel of {other[0]} already",
                    where,
                    "a step runs in one vessel: list it in one unit procedure's units",
                    [up.id],
                )
            claimed.setdefault(member, (up.id, many))
        ops: list[tuple[Operation, float, str]] = []
        names: set[str] = set()
        content: _Content | None = None
        contents: dict[str, _Content] = {}  # several batch steps' (ADR 0073)
        cake: VesselResult | None = None  # a filter-dryer's vessel
        found: VesselResult | None = None  # a batch or semibatch step's vessel
        tanks = _tanks(process, up)
        several = len(tanks) > 1
        tank = None if several else (tanks[0] if tanks else up.members()[0])
        reacts = several or getattr(process.nodes.get(tank), "reactor", None) in (
            "batch",
            "semibatch",
        )
        solids = _solids(process, up) if up.vessel is not None else (None, None)
        if any(solids) and not reacts:
            try:
                cake = _cake_vessel(process, recipe, up, case)
            except ValueError as failure:
                add(
                    "error",
                    "duration",
                    f"{up.id}: no vessel of {up.label}: {failure}",
                    [*at, "vessel"],
                    "give vessel.volume (and heated_area), or the dryer's cake_density",
                    [up.id],
                )
            if any(op.temperatures for op in up.operations) and solids[0] is None:
                failed = True
                add(
                    "error",
                    "duration",
                    f"{up.id}: a jacket time needs a batch, semibatch or dryer unit, {up.label} "
                    "holds a filter",
                    [*at, "operations"],
                    "give the heat-up's or cool-down's duration",
                    [up.id],
                )
            elif any(op.temperatures for op in up.operations) and cake is not None:
                # a heat-up or cool-down in a dryer's vessel (ADR 0075): of the wet cake
                # before the drying, of the product after it
                try:
                    content = _dryer_content(process, recipe, up, case)
                except ValueError as failure:
                    failed = True
                    add(
                        "error",
                        "duration",
                        f"{up.id}: no content of {up.label}'s dryer: {failure}",
                        [*at, "operations"],
                        "the dryer must solve, with the batch-size stream's flow",
                        [up.id],
                    )
            if solids[0] is not None and up.vessel.metal_heat_capacity is not None:
                energy = solids[0].dryer.energy
                if energy is not None and energy.vessel_heat_capacity is not None:
                    add(
                        "error",
                        "vessel",
                        f"{up.id}: the vessel's metal_heat_capacity and {solids[0].id}'s "
                        "energy.vessel_heat_capacity both give the dryer's metal",
                        [*at, "vessel", "metal_heat_capacity"],
                        "give the metal once: here (heated from the vessel's last temperature, "
                        "ADR 0075), or as the dryer's vessel_heat_capacity",
                        [up.id],
                    )
            cooling = solids[0].dryer.cooling if solids[0] is not None else None
            if (
                cooling is not None
                and cooling.product_temperature is not None
                and (after := dryer_cooled(process, solids[0].id)) is not None
            ):
                add(
                    "error",
                    "vessel",
                    f"{up.id}: the operation {after} after the dry and {solids[0].id}'s "
                    "cooling.product_temperature both cool the dried product",
                    [*at, "operations"],
                    "cool the product once: with the recipe's cool (on the jacket, with the "
                    "vessel's metal, ADR 0075), or with the dryer's cooling (ADR 0076)",
                    [up.id],
                )
        elif (
            up.vessel is not None
            and not reacts
            and _stills(process, up)
            and not any(op.temperatures for op in up.operations)
        ):
            # a still's pot (ADR 0063): sized from what its steps take in, its metal heated
            # with the charge in the still's duty; no jacket check (no peak duty to remove)
            try:
                cake = _cake_vessel(process, recipe, up, case)
            except ValueError:
                add(
                    "error",
                    "duration",
                    f"{up.id}: no vessel of {up.label}: no volume of what its still takes in",
                    [*at, "vessel"],
                    "give vessel.volume, or the liquid_molar_volume of the still's charge",
                    [up.id],
                )
        elif (up.vessel is not None or any(op.temperatures for op in up.operations)) and not (
            # a vessel that only sterilises its medium (ADR 0090): no batch model to size it
            not tanks
            and not any(op.temperatures for op in up.operations)
            and any(op.sterilise is not None for op in up.operations)
        ):
            for step in tanks if several else [None]:
                try:
                    if step is None:
                        content = _content(process, recipe, up, case)
                    else:
                        contents[step] = _content_of(process, recipe, step, case)
                except ValueError as failure:
                    failed |= any(op.temperatures for op in up.operations)
                    add(
                        "error",
                        "reference" if isinstance(failure, _Reference) else "duration",
                        f"{up.id}: no batch content of {step or up.label}: {failure}",
                        [*at, "vessel" if up.vessel is not None else "operations"],
                        "a vessel or a jacket time needs a batch or semibatch unit that solves, "
                        "and the batch-size stream's flow",
                        [up.id],
                    )
            if several and len(contents) < len(tanks):
                contents = {}  # a vessel of several steps needs every step's content
        solids_vessel = cake
        others = None
        if (content is not None or contents) and up.vessel is not None and cake is None:
            others = _other_steps(process, recipe, up, tanks, case)
            own = max(
                max(c.charge_volume, c.end_volume)
                for c in ([content] if content is not None else contents.values())
            )
            working = None
            if up.vessel.size_from == "steps" and others is not None:
                working = max(own, others[0])
            elif several:
                working = own
            given = up.vessel.volume
            if others is not None and up.vessel.size_from != "steps" and given is not None:
                # a given vessel is sized from nothing: the larger intake against its fill
                held = given * up.vessel.fill_fraction
                if others[0] > own and others[0] > held * (1 + 1e-9):
                    add(
                        "warning",
                        "vessel",
                        f"{up.id}: {others[1]} takes in {others[0]:.4g} m3 per batch, more than "
                        f"the batch steps' {own:.4g} m3: {others[0] / given:.2%} of the given "
                        f"{given:g} m3 vessel of {up.label} (fill fraction "
                        f"{up.vessel.fill_fraction:g})",
                        [*at, "vessel", "volume"],
                        "a larger vessel, a smaller batch or more parallel units",
                        [up.id, others[1]],
                    )
            elif (
                others is not None
                and up.vessel.size_from != "steps"
                and others[0] > own * (1 + TOLERANCE)
            ):
                add(
                    "warning",
                    "vessel",
                    f"{up.id}: {others[1]} takes in {others[0]:.4g} m3 per batch, more than "
                    f"the {own:.4g} m3 of batch the vessel of {up.label} is sized from",
                    [*at, "vessel"],
                    "vessel.size_from: steps sizes the vessel from every step's content too "
                    "(ADR 0073), or give vessel.volume for the larger content",
                    [up.id, others[1]],
                )
            if several:
                found = _steps_vessel(up, contents, working)
            else:
                found = _vessel(up, content, working)
            if any(solids):  # a filter or dryer in the reactor's vessel: its area, its plate
                try:
                    heated = _heated_area(process, recipe, up, case, found.diameter)
                except ValueError:
                    heated = None  # the dry operation says what is missing
                solids_vessel = replace(found, jacket_area=heated)
        drying = cake is not None and content is not None  # a dryer's content (ADR 0075)
        changing = ("dry",) if drying else ("dose", "react")  # the content changes with them
        for j, op in enumerate(up.operations):
            if op.id in names:
                add(
                    "error",
                    "reference",
                    f"{up.id}: operation {op.id} twice",
                    [*at, "operations", j, "id"],
                    "one id each",
                )
            names.add(op.id)
            if op.stream is not None:  # ADR 0075
                try:
                    _stream_end(process, up, op)
                except _Reference as failure:
                    add(
                        "error",
                        "reference",
                        f"{up.id}.{op.id}: stream {op.stream}: {failure}",
                        [*at, "operations", j, "stream"],
                        "drop the operation's stream (its heat is reported), or the model's "
                        "heat_up (the stream then holds the heat-up; heat_up_port puts the "
                        "model's on a stream of its own)"
                        if isinstance(failure, _Counted)
                        else "name the energy stream of the heat-up or cool-down at a step of "
                        "the unit (a heater's or cooler's), not one a model's duty goes on",
                        [up.id],
                    )
            if op.temperatures is not None:
                heated = content
                before = _before_dose(up, j, changing)
                if contents:  # several batch steps: the one it comes before (ADR 0073)
                    try:
                        step, before = _jacketed_step(up.operations, j, tanks)
                    except ValueError as failure:
                        failed = True
                        add(
                            "error",
                            "duration",
                            f"{up.id}.{op.id}: no {op.kind} time: {failure}",
                            [*at, "operations", j, "temperatures"],
                            "name the batch step of the vessel's dose and react operations in "
                            "their from:, or give the duration",
                            [up.id],
                        )
                        continue
                    heated = contents[step]
                if heated is None:
                    continue
                volume = found.volume if found is not None else None
                try:
                    hours = _jacket_time(
                        up, op, heated, before, volume, cake=cake if drying else None
                    )
                except ValueError as failure:
                    failed = True
                    add(
                        "error",
                        "duration",
                        f"{up.id}.{op.id}: no {op.kind} time: {failure}",
                        [*at, "operations", j, "temperatures"],
                        "give vessel.jacket (u, the medium's temperature), or the duration",
                        [up.id],
                    )
                    continue
                ops.append((op, hours, "calculated"))
                metal = up.vessel is not None and up.vessel.metal_heat_capacity is not None
                if metal or op.stream is not None:
                    # a vessel with its metal (ADR 0063), or a heat written on a stream (ADR
                    # 0075): the heat of its heat-up or cool-down; a recipe without either
                    # reports as in 1.9.0
                    heat = _jacket_heat(up, op, heated, before, hours)
                    heat.stream = op.stream
                    result.heats.append(heat)
                continue
            if op.sterilise is not None:  # ADR 0090
                try:
                    working = found.working_volume if found is not None else None
                    if working is None and up.vessel is not None and up.vessel.volume is not None:
                        working = up.vessel.volume * up.vessel.fill_fraction  # as the seed train
                    done = _sterilised(
                        up.id,
                        op,
                        up.vessel,
                        working,
                        found.volume if found is not None else None,
                    )
                except ValueError as failure:
                    failed = True
                    add(
                        "error",
                        "duration",
                        f"{up.id}.{op.id}: no {op.kind} time: {failure}",
                        [*at, "operations", j, "sterilise"],
                        "give the medium's volume, the vessel's jacket and metal, or the duration",
                        [up.id],
                    )
                    continue
                result.sterilisations.append(done)
                result.uses.append(_steam_use(done))
                ops.append((op, done.hours, "calculated"))
                continue
            if op.duration is not None:
                ops.append((op, op.duration.hours(), op.duration.provenance))
                continue
            try:
                if op.kind in ("dry", "filter"):
                    hours = _solids_time(process, recipe, op, solids_vessel, case)
                elif op.kind == "transfer":
                    hours = _transfer_time(process, up, op.from_ or "")
                elif op.kind == "column":
                    hours = _column_time(process, op.from_ or "", case)
                else:
                    hours = _duration_from(process, op.from_ or "", op.kind, case)
            except ValueError as failure:
                failed = True
                add(
                    "error",
                    "reference" if isinstance(failure, _Reference) else "duration",
                    f"{up.id}.{op.id}: no {op.kind} time from {op.from_}: {failure}",
                    [*at, "operations", j, "from"],
                    "from: names a dryer with drying_rate (and the vessel's heated area) or "
                    "drying_time; else give the duration"
                    if op.kind == "dry"
                    else "from: names a solid_separation with filtration (and its area or "
                    "the vessel); else give the duration"
                    if op.kind == "filter"
                    else "from: names the semibatch step whose dose takes what this unit makes; "
                    "else give the duration"
                    if op.kind == "transfer"
                    else "from: names a column step (column:) whose load is known; else give the "
                    "duration"
                    if op.kind == "column"
                    else "from: names a batch or semibatch step (a dose: a semibatch; a distil: a "
                    "still); else give the duration",
                    [up.id],
                )
                continue
            ops.append((op, hours, "calculated"))
        # when it starts in the batch
        begin = 0.0
        if up.start is not None:
            earlier = timeline.get(up.start.after)
            if earlier is None:
                add(
                    "error",
                    "reference",
                    f"{up.id}: start.after {up.start.after} is no earlier unit procedure",
                    [*at, "start", "after"],
                    "name a unit procedure listed before this one",
                    [up.id],
                )
            elif up.start.operation is None:
                begin = max(s.end for s in earlier)
            else:
                match = [s for s in earlier if s.operation == up.start.operation]
                if not match:
                    add(
                        "error",
                        "reference",
                        f"{up.id}: {up.start.after} has no operation {up.start.operation}",
                        [*at, "start", "operation"],
                        "name one of its operations",
                        [up.id],
                    )
                begin = match[0].start if match else max(s.end for s in earlier)
        elif k > 0:
            previous = timeline.get(recipe.unit_procedures[k - 1].id) or []
            transfer = [s for s in previous if s.kind == "transfer"]
            begin = transfer[0].start if transfer else max((s.end for s in previous), default=0)
        result.uses += _operation_uses(process, up.id, up.operations, [*at, "operations"], add)
        if up.seed_train is not None:  # ADR 0090: the seed stages before the unit
            working = found.working_volume if found is not None else None
            if working is None:
                working = next(
                    (o.sterilise.volume for o in up.operations if o.sterilise is not None), None
                )
            if working is None and up.vessel is not None and up.vessel.volume is not None:
                working = up.vessel.volume * up.vessel.fill_fraction
            seeds, broken = _seed_train(process, up, working, at, add, result)
            failed |= broken
            for name, stage, _, stage_ops in seeds:  # ADR 0089: the stages' operators
                spec = next(s for s in up.seed_train if s.id == stage)
                if spec.operations is None:
                    loc = [*at, "seed_train", up.seed_train.index(spec), "duration"]
                    uncounted.append((name, loc, [up.id, stage]))
                    continue
                for op, hours, _ in stage_ops:
                    if op.operators is not None:
                        result.operator_hours = (result.operator_hours or 0.0) + (
                            hours * op.operators
                        )
                    else:
                        unstaffed.append(f"{name}.{op.id}")
            begin, seeded = _place_seeds(seeds, ops, begin)
            result.steps += seeded
            for name, stage, parallel, stage_ops in seeds:
                occupied = sum(h for _, h, _ in stage_ops)
                result.units.append(UnitCycle(name, stage, parallel, occupied, occupied / parallel))
            clock_end = max([clock_end, *(s.end for s in seeded)])
        steps = []
        clock = begin
        for op, hours, basis in ops:
            steps.append(Step(up.id, up.label, op.id, op.kind, clock, clock + hours, basis))
            clock += hours
            if op.operators is not None:
                result.operator_hours = (result.operator_hours or 0.0) + hours * op.operators
            else:
                unstaffed.append(f"{up.id}.{op.id}")
        timeline[up.id] = steps or [Step(up.id, up.label, "", "other", begin, begin, "")]
        result.steps += steps
        # one vessel, one occupancy: the operations of all its steps in turn
        occupancy = sum(h for _, h, _ in ops)
        result.units.append(
            UnitCycle(up.id, up.label, up.parallel, occupancy, occupancy / up.parallel)
        )
        if up.vessel is not None and found is not None:
            result.vessels.append(found)
            if found.steps is None:
                _vessel_findings(up, found, at, add)
            else:  # each step's jacket at its own charge (ADR 0073)
                _vessel_findings(up, found, at, add, jacket=False)
                for own in _step_vessels(found):
                    _jacket_findings(up, own, at, add, own.unit)
            jacket = up.vessel.jacket
            if jacket is not None and jacket.shortest_dosing:
                for own in _step_vessels(found) if found.steps is not None else [found]:
                    step = own.unit if found.steps is not None else tank
                    limit = _dosing_limit(process, recipe, up, step or "", own, case)
                    if limit is not None:
                        result.dosing.append(limit)
        elif cake is not None:
            result.vessels.append(cake)
            _vessel_findings(up, cake, at, add, jacket=False)
        result.vents += _vents(process, recipe, up, case)
        result.gases += _gas_demands(process, recipe, up, case)
        clock_end = max(clock_end, clock)
    _coupling_findings(process, recipe, result, add)
    _coupled_limits(process, result)
    if result.operator_hours is not None and unstaffed:
        add(
            "info",
            "operators",
            f"{len(unstaffed)} operation(s) give no operators and count 0 operator-hours: "
            + ", ".join(unstaffed),
            ["unit_procedures"],
            "give operators: 0 where none attends, else the operators the operation needs",
            unstaffed,
        )
    if result.operator_hours is not None:
        for name, loc, ids in uncounted:
            add(
                "info",
                "operators",
                f"{name}: the seed stage is given as a duration; its operator-hours are not "
                "counted",
                loc,
                "give the stage's operations with their operators",
                ids,
            )
    if failed:
        return result
    slowest = max(result.units, key=lambda u: u.cycle)
    if slowest.cycle <= 0:
        add(
            "error", "duration", "the cycle time is zero", ["unit_procedures"], "give the durations"
        )
        return result
    result.cycle_time = slowest.cycle
    result.bottleneck = slowest.procedure
    result.batches_per_year = recipe.hours_per_year.value / slowest.cycle
    result.makespan = clock_end
    for u in result.units:
        u.utilisation = u.cycle / slowest.cycle
    for heat in result.heats:
        heat.year_average_kW = (
            heat.kJ * result.batches_per_year / recipe.hours_per_year.value / 3600.0
        )
    result.rate = size.value * (1000.0 if size.unit == "t" else 1.0) * result.batches_per_year
    result.rate /= recipe.hours_per_year.value
    if check_basis:
        _basis(process, recipe, result, case, add)
    return result


def _operation_uses(
    process: Any, procedure: str, operations: list[Operation], loc: list[Any], add: Any
) -> list[UseResult]:
    """What *operations* of *procedure* use per batch (ADR 0090, :func:`_uses`); a solution
    that is not in process/solutions.yaml, or cannot be made up, is a recipe-reference error."""
    from chemeascode.domains.process.solutions import load_solutions, molar_masses

    found: list[UseResult] = []
    solutions = None
    if any(u.solution is not None for op in operations for u in op.uses):
        solutions, _, _ = load_solutions(process.root)
    masses = molar_masses(process) if solutions is not None else {}
    for j, op in enumerate(operations):
        if op.sterilise is not None and any(u.id == "steam" for u in op.uses):
            add(
                "error",
                "reference",
                f"{procedure}.{op.id}: a use steam beside the sterilisation's own steam",
                [*loc, j, "uses"],
                "the sterilisation reports its steam as <operation>/steam: rename the use",
                [procedure],
            )
        try:
            found += _uses(procedure, op, solutions, masses)
        except ValueError as failure:
            add(
                "error",
                "reference",
                f"{procedure}.{op.id}: uses: {failure}",
                [*loc, j, "uses"],
                "name a solution of process/solutions.yaml (cheme process solutions), with "
                "every component's molar_mass for a molarity",
                [procedure],
            )
    return found


def _seed_train(
    process: Any,
    up: UnitProcedure,
    working: float | None,
    at: list[Any],
    add: Any,
    result: RecipeResult,
) -> tuple[list[tuple[str, str, int, list[tuple[Operation, float, str]]]], bool]:
    """The seed stages of *up* (ADR 0090): each one's working volume (given, or the previous
    transfer over its inoculum ratio; a given ratio that the volumes do not match within
    :data:`TOLERANCE` is a recipe-seed warning), its vessel (given, or sized at its fill fraction
    to the R10 sizes) in ``result.seed``, its operations' times and their sterilisations and
    uses in *result*. *working*: m3 of the unit's own culture, for the last stage's ratio.
    Returns ([(procedure, stage, parallel, [(operation, h, basis)])], whether a time failed)."""
    stages = up.seed_train or []
    volumes: list[float] = []
    for i, stage in enumerate(stages):
        if i == 0:
            volumes.append(stage.volume or 0.0)
            continue
        received = volumes[-1] * stages[i - 1].transfer_fraction
        if stage.volume is None:
            volumes.append(received / stage.inoculum_ratio)  # type: ignore[operator]
            continue
        volumes.append(stage.volume)
        if stage.inoculum_ratio is not None:
            ratio = received / stage.volume
            if abs(ratio - stage.inoculum_ratio) > TOLERANCE * stage.inoculum_ratio:
                add(
                    "warning",
                    "seed",
                    f"{up.id}: seed stage {stage.id} receives {received:.4g} m3 from "
                    f"{stages[i - 1].id}, {ratio:.4g} of its {stage.volume:g} m3, not its "
                    f"inoculum_ratio {stage.inoculum_ratio:g}",
                    [*at, "seed_train", i, "inoculum_ratio"],
                    "give the volume or the inoculum_ratio (the other follows), or the "
                    "previous stage's transfer_fraction",
                    [up.id, stage.id],
                )
    failed = False
    seeds = []
    for i, stage in enumerate(stages):
        loc = [*at, "seed_train", i]
        name = f"{up.id}/{stage.id}"
        vessel = stage.vessel or Vessel(provenance="assumed")
        work = volumes[i]
        if vessel.volume is not None:
            volume, rounded = vessel.volume, False
            if work / volume > vessel.fill_fraction * (1 + 1e-9):
                add(
                    "warning",
                    "vessel",
                    f"{name}: {work:.4g} m3 of culture in the {volume:g} m3 vessel, "
                    f"{work / volume:.0%} full (fill fraction {vessel.fill_fraction:g})",
                    [*loc, "vessel", "volume"],
                    "a larger vessel or a smaller stage",
                    [up.id, stage.id],
                )
        else:
            volume = work / vessel.fill_fraction
            rounded = vessel.nominal
            if rounded:
                volume = preferred(volume)
        transfer = work * stage.transfer_fraction
        following = volumes[i + 1] if i + 1 < len(stages) else working
        result.seed.append(
            SeedResult(
                name,
                stage.id,
                work,
                volume,
                rounded,
                work / volume,
                _diameter(volume, vessel.aspect_ratio),
                volumes[i - 1] * stages[i - 1].transfer_fraction / work
                if i > 0
                else stage.inoculum_ratio,
                transfer,
                transfer / following if following else None,
            )
        )
        if stage.operations is None:
            given = stage.duration
            culture = Operation(id=stage.id, kind="other", duration=given)
            seeds.append(
                (name, stage.id, stage.parallel, [(culture, given.hours(), given.provenance)])  # type: ignore[union-attr]
            )
            continue
        result.uses += _operation_uses(process, name, stage.operations, [*loc, "operations"], add)
        ops: list[tuple[Operation, float, str]] = []
        for j, op in enumerate(stage.operations):
            if op.sterilise is None:
                ops.append((op, op.duration.hours(), op.duration.provenance))  # type: ignore[union-attr]
                continue
            try:
                done = _sterilised(name, op, vessel, work, volume)
            except ValueError as failure:
                failed = True
                add(
                    "error",
                    "duration",
                    f"{name}.{op.id}: no {op.kind} time: {failure}",
                    [*loc, "operations", j, "sterilise"],
                    "give the stage's vessel jacket (and metal), or the duration",
                    [up.id, stage.id],
                )
                continue
            result.sterilisations.append(done)
            result.uses.append(_steam_use(done))
            ops.append((op, done.hours, "calculated"))
        seeds.append((name, stage.id, stage.parallel, ops))
    return seeds, failed


def _place_seeds(
    seeds: list[tuple[str, str, int, list[tuple[Operation, float, str]]]],
    ops: list[tuple[Operation, float, str]],
    begin: float,
) -> tuple[float, list[Step]]:
    """(when *up*'s own operations start, the seed stages' steps) in one batch (ADR 0090): each
    stage's (and the unit's) first ``inoculate`` operation, else its start, falls on the start of
    the previous stage's first ``transfer``, else its end; the unit starts at *begin* unless a
    stage would then start before the batch does."""

    def mark(chain: list[tuple[Operation, float, str]], kind: str, default: float) -> float:
        clock = 0.0
        for op, hours, _ in chain:
            if op.kind == kind:
                return clock
            clock += hours
        return default

    chains = [s[3] for s in seeds] + [ops]
    starts = [0.0]
    for previous, chain in zip(chains, chains[1:], strict=False):
        total = sum(h for _, h, _ in previous)
        starts.append(
            starts[-1] + mark(previous, "transfer", total) - mark(chain, "inoculate", 0.0)
        )
    own = max(begin, starts[-1] - min(starts))
    steps = []
    for (name, stage, _, chain), start in zip(seeds, starts, strict=False):
        clock = own - starts[-1] + start
        for op, hours, basis in chain:
            steps.append(Step(name, stage, op.id, op.kind, clock, clock + hours, basis))
            clock += hours
    return own, steps


def _coupled_limits(process: Any, result: RecipeResult) -> None:
    """ADR 0073: the shortest dosing of a step coupled to another by a vent (its generator or
    its absorber, :func:`.dosing.couplings`) holds only for the pair dosing together: each
    names the other, with the larger of the two where both are known."""
    from chemeascode.domains.process.dosing import couplings

    limits = {d.unit: d for d in result.dosing}
    for c in couplings(process):
        made, dosed = limits.get(c.generator.id), limits.get(c.absorber.id)
        both = [d.shortest for d in (made, dosed) if d is not None and d.shortest is not None]
        for own, other in ((made, c.absorber.id), (dosed, c.generator.id)):
            if own is not None:
                own.coupled = other
                own.pair = max(both) if len(both) == 2 else None


def _coupling_findings(process: Any, recipe: Recipe, result: RecipeResult, add: Any) -> None:
    """ADR 0073: a dose fed by another batch step's vent (:func:`.dosing.couplings`) whose
    operation from: it does not start in one batch's timeline when the generator's first dose
    (or reaction) operation from: it does (warning)."""
    from chemeascode.domains.process.dosing import couplings

    starts: dict[str, tuple[float, list[Any], str]] = {}
    for k, up in enumerate(recipe.unit_procedures):
        for j, op in enumerate(up.operations):
            if op.from_ is None or op.kind not in ("dose", "react") or op.from_ in starts:
                continue
            step = next(
                (s for s in result.steps if s.procedure == up.id and s.operation == op.id), None
            )
            if step is not None:
                starts[op.from_] = (step.start, ["unit_procedures", k, "operations", j], up.id)
    for c in couplings(process):
        dosed, made = starts.get(c.absorber.id), starts.get(c.generator.id)
        if dosed is None or made is None or abs(dosed[0] - made[0]) <= 1e-9 * max(1.0, made[0]):
            continue
        add(
            "warning",
            "coupling",
            f"{dosed[2]}: the dose of {c.absorber.id} starts at {dosed[0]:.4g} h, but "
            f"{c.generator.id}, whose vent it doses, starts at {made[0]:.4g} h in one batch",
            dosed[1],
            "start the two together (the unit procedure's start: {after, operation}) or align "
            "their charges' durations",
            [dosed[2], c.absorber.id, c.generator.id],
        )


def _step_vessels(found: VesselResult) -> list[VesselResult]:
    """A vessel of several batch steps (ADR 0073) as each step's: its jacket and peak duty, the
    step in ``unit``."""
    return [
        replace(
            found,
            unit=s["step"],
            peak_duty=s["peak_duty"],
            jacket_area=s["jacket_area"],
            removable=s["removable"],
            process_temperature=s["process_temperature"],
            steps=None,
        )
        for s in found.steps or []
    ]


def _vessel_findings(
    up: UnitProcedure, found: VesselResult, at: list[Any], add: Any, jacket: bool = True
) -> None:
    """An overfilled given vessel; a jacket that cannot remove the peak duty (*jacket*: a
    reactor's vessel, not a dryer's)."""
    vessel = up.vessel
    if vessel.volume is not None and found.fill > vessel.fill_fraction * (1 + 1e-9):
        add(
            "warning",
            "vessel",
            f"{up.id}: {found.working_volume:.4g} m3 of batch in the {found.volume:g} m3 vessel "
            f"of {up.label}, {found.fill:.0%} full (fill fraction {vessel.fill_fraction:g})",
            [*at, "vessel", "volume"],
            "a larger vessel, a smaller batch or more parallel units",
            [up.id],
        )
    if jacket:
        _jacket_findings(up, found, at, add)


def _jacket_findings(
    up: UnitProcedure, found: VesselResult, at: list[Any], add: Any, step: str | None = None
) -> None:
    """A jacket that cannot remove the peak duty (warning), or no check (info); of batch step
    *step* in a vessel of several (ADR 0073)."""
    vessel = up.vessel
    who = f"{up.id} ({step})" if step is not None else up.id
    if found.removable is not None and found.peak_duty is not None:
        if found.peak_duty > found.removable:
            add(
                "warning",
                "jacket",
                f"{who}: the peak duty {found.peak_duty:.4g} kW exceeds what the jacket removes "
                f"at the charge, {found.removable:.4g} kW (U A {found.jacket_area:.3g} m2 x "
                f"{found.process_temperature - (found.coolant_temperature or 0):.3g} K)",
                [*at, "vessel", "jacket"],
                "dose more slowly, a colder coolant, a coil or an external loop, or a smaller "
                "batch",
                [up.id],
            )
    elif vessel.jacket is not None and found.peak_duty is None:
        add(
            "info",
            "jacket",
            f"{who}: no jacket check: the model of {step or up.label} gives no peak duty (not "
            "isothermal, or no heat of reaction)",
            [*at, "vessel", "jacket"],
            "give the reactions' heat_of_reaction (an isothermal batch)",
            [up.id],
        )
    elif vessel.jacket is not None and found.peak_duty is not None:
        add(
            "info",
            "jacket",
            f"{who}: no jacket check without vessel.jacket.coolant_temperature",
            [*at, "vessel", "jacket"],
            "give the coolant's temperature",
            [up.id],
        )


def _basis(process: Any, recipe: Recipe, result: RecipeResult, case: str, add: Any) -> None:
    """The batch-size stream's flow in the flowsheet against the recipe's rate."""
    from chemeascode.domains.process.model import stream_flows

    size = recipe.batch_size
    at = ["batch_size", "stream"]
    stream = next((s for s in process.flowsheet.streams if s.id == size.stream), None)
    if stream is None:
        add(
            "error",
            "reference",
            f"batch_size.stream {size.stream} is no stream of the flowsheet",
            at,
            "name the stream the batch size is the amount of",
        )
        return
    flows = stream_flows(process, stream, case)
    unit = "m3/h" if size.unit == "m3" else "kg/h"
    if size.unit == "m3":
        volume = _volume_flow(process, flows.components)
        given = volume
    else:
        given = flows.total
    if given is None:
        add(
            "info",
            "basis",
            f"{size.stream}: no flow in case {case} to compare with the recipe's "
            f"{result.rate:.6g} {unit}",
            at,
            "give or propagate the stream's flow (and for m3 its components' liquid_molar_volume)",
            [size.stream],
        )
        return
    result.flowsheet_rate = given
    rate = result.rate or 0.0
    if abs(given - rate) > TOLERANCE * rate:
        fit = batch_for_rate(process, recipe, given, case)
        if fit.batch is not None and fit.cycle is not None:
            found = (
                f"; at the flowsheet's rate, a batch of {fit.batch:.6g} {size.unit} closes it "
                f"(cycle {fit.cycle:.4g} h at that batch: batch = rate x cycle, ADR 0070)"
            )
        elif fit.best_rate is not None and fit.best_batch is not None:
            found = (
                f"; no batch size makes the flowsheet's rate: the cycle grows about as fast as "
                f"the batch, and the batches tried made {fit.best_rate:.6g} {unit} at most (a "
                f"batch of {fit.best_batch:.6g} {size.unit}, ADR 0070)"
            )
        else:
            found = ""
        add(
            "warning",
            "basis",
            f"{size.stream}: {given:.6g} {unit} in the flowsheet (case {case}); the recipe gives "
            f"{size.value:g} {size.unit} x {result.batches_per_year:.6g} batches / "
            f"{recipe.hours_per_year.value:g} h = {rate:.6g} {unit}{found}",
            at,
            "scale the flowsheet's feeds to the recipe (a design specification, specs:), or "
            "change the batch size or the recipe: the balance, the LCI per kg and the TEA must "
            "share one basis",
            [size.stream],
        )


#: The batch size every batch model's hours of flows are taken from while
#: :func:`batch_for_rate` tries one (None: the recipe's).
_TRIAL_BATCH: ContextVar[float | None] = ContextVar("trial_batch", default=None)
#: Cycles :func:`batch_for_rate` evaluates at most.
BATCH_ITERATIONS = 16
#: :func:`batch_for_rate` closes ``batch = rate x cycle(batch)`` to this share of the batch.
BATCH_TOLERANCE = 1e-6
#: :func:`batch_for_rate`'s secant step stays within this factor of the batches tried.
BATCH_STEP = 2.0


@dataclass
class BatchFit:
    """The batch size that makes a rate (:func:`batch_for_rate`)."""

    #: The batch size (the recipe's unit) and its cycle (h); None when none was found.
    batch: float | None = None
    cycle: float | None = None
    #: The largest rate (kg/h, or m3/h) of the batch sizes tried, and that batch size: what
    #: the train makes at most, as far as the iterations saw, when no batch size was found.
    best_rate: float | None = None
    best_batch: float | None = None


def batch_for_rate(process: Any, recipe: Recipe, rate: float, case: str) -> BatchFit:
    """The batch size (the recipe's unit) whose cycle makes *rate* (kg/h, or m3/h for m3) of
    the batch-size stream, ``batch = rate x cycle(batch)``, and the cycle at it (ADR 0070). The
    cycle depends on the batch through the jacket and dosing times, a still's boil-up and a
    filter's or dryer's time, so the batch is solved by secant iterations on
    ``batch - rate x cycle(batch)`` from the recipe's batch size (one substitution first), every
    batch model's hours of flows taken from the batch tried. None found (:attr:`BatchFit.batch`)
    within :data:`BATCH_ITERATIONS` cycles: a unit whose time grows about as fast as its batch
    caps the train's rate below *rate*; :attr:`BatchFit.best_rate` is the most the batches tried
    made."""
    size = recipe.batch_size
    factor = 1000.0 if size.unit == "t" else 1.0
    fit = BatchFit()

    def residual(batch: float) -> tuple[float, float] | None:
        if batch <= 0:
            return None
        trial = recipe.model_copy(update={"batch_size": size.model_copy(update={"value": batch})})
        token = _TRIAL_BATCH.set(batch)
        try:
            found = evaluate(process, trial, None, case, check_basis=False)
        except ValueError:
            return None
        finally:
            _TRIAL_BATCH.reset(token)
        if not found.cycle_time or any(f.level == "error" for f in found.findings):
            return None
        made = batch * factor / found.cycle_time
        if fit.best_rate is None or made > fit.best_rate:
            fit.best_rate, fit.best_batch = made, batch
        return batch - rate * found.cycle_time / factor, found.cycle_time

    a = size.value
    first = residual(a)
    if first is None:
        return fit
    fa, cycle = first
    if abs(fa) <= BATCH_TOLERANCE * a:
        fit.batch, fit.cycle = a, cycle
        return fit
    b = rate * cycle / factor  # one substitution, then secants
    for _ in range(BATCH_ITERATIONS):
        second = residual(b)
        if second is None:
            return fit
        fb, cycle = second
        if abs(fb) <= BATCH_TOLERANCE * b:
            fit.batch, fit.cycle = b, cycle
            return fit
        if fb == fa:
            return fit
        # a secant step stays within a factor BATCH_STEP of the batches tried: an unbounded
        # one extrapolates far from the recipe's batch, to one its units cannot run (a still
        # that boils dry before a time end)
        step = b - fb * (b - a) / (fb - fa)
        a, fa, b = b, fb, min(max(step, min(a, b) / BATCH_STEP), BATCH_STEP * max(a, b))
    return fit


def _volume_flow(process: Any, components: dict[str, float] | None) -> float | None:
    """m3/h of a liquid of *components* (kg/h), ideal mixing; None without the data."""
    if components is None:
        return None
    comps = process.components()
    total = 0.0
    for n, kg in components.items():
        c = comps.get(n)
        if not kg:
            continue
        if not getattr(c, "molar_mass", None) or not getattr(c, "liquid_molar_volume", None):
            return None
        total += kg / c.molar_mass * c.liquid_molar_volume
    return total


@dataclass
class StreamHeat:
    """A heat or cool operation's heat on its energy stream (``stream:``, ADR 0075): kW into
    the content and the vessel's metal per hour of the flowsheet's flows, or why not known."""

    procedure: str
    operation: str
    stream: Any  # the energy stream (StreamDef)
    node: str  # the unit's block or step it joins
    port: str
    into: bool  # into that node
    heat_kW: float | None = None
    terms_kW: dict[str, float] = field(default_factory=dict)
    missing: str = ""
    used: list[Any] = field(default_factory=list)  # the streams it depends on
    inputs: dict[str, Any] = field(default_factory=dict)


def _model_streams(process: Any) -> dict[str, str]:
    """Energy stream id -> the block or step whose model gives its duty (ADR 0059, 0061,
    0062, 0075): writes it, or compares it (a dryer's ``energy.port``, ADR 0057)."""
    from chemeascode.domains.process import duties

    found: dict[str, str] = {}
    for node in [*process.flowsheet.steps, *process.flowsheet.blocks]:
        finds = (
            (
                duties.target,
                duties.still_condenser_target,
                duties.vent_condenser_target,
                duties.heat_up_target,
            )
            if duties.duty_model(node) is not None
            else ()
        )
        for find in (*finds, duties.dryer_target):
            goal, _ = find(process, node)
            if goal is not None:
                found.setdefault(goal.stream.id, node.id)
    return found


class _Counted(_Reference):
    """An operation's heat a model's duty holds already (``heat_up``, ADR 0075)."""


#: The operations a model's run in the recipe starts with: a batch's (dose, react) and a
#: still's (distil).
_RUNS = {"dose": "batch", "react": "batch", "distil": "still"}


def _heated_up(process: Any, up: UnitProcedure, op: Operation) -> str | None:
    """The batch or still of *up* whose model heats its content up itself (``heat_up``, ADR
    0063) over *op*: a heat or cool before that model's run (the first dose, react or distil
    after *op*: its ``from:``, else each batch or still of *up*), its duty holding the
    content's and the metal's heat from the charge's temperature to the model's (ADR 0075).
    None when no model's heat-up follows *op*."""
    ops = up.operations
    run = next((o for o in ops[ops.index(op) + 1 :] if o.kind in _RUNS), None)
    if run is None:
        return None
    what = _RUNS[run.kind]
    if run.from_ is not None:
        nodes = [n for n in [process.nodes.get(run.from_)] if n is not None]
    else:
        nodes = _nodes(process, up)
    for node in nodes:
        spec = getattr(node, what, None)
        if what == "batch" and getattr(node, "reactor", None) not in ("batch", "semibatch"):
            continue
        if getattr(spec, "heat_up", False):
            return node.id
    return None


def _stream_end(process: Any, up: UnitProcedure, op: Operation) -> tuple[Any, str, str, bool]:
    """(the energy stream, the unit's node and port it joins, into that node) of *op*'s
    ``stream``. Raises _Reference when it is no energy stream at a block or step of *up*, or a
    model gives its duty already; _Counted when a model's ``heat_up`` holds *op*'s heat."""
    stream = next((s for s in process.flowsheet.streams if s.id == op.stream), None)
    if stream is None or stream.kind != "energy":
        raise _Reference(f"{op.stream} is no energy stream of the flowsheet")
    members = {n.id for n in _nodes(process, up)}
    a, b = process.ends(stream)
    if b is not None and b.node in members:
        node, port, into = b.node, b.port, True
    elif a is not None and a.node in members:
        node, port, into = a.node, a.port, False
    else:
        raise _Reference(f"energy stream {op.stream} joins no block or step of {up.label}")
    if (model := _model_streams(process).get(stream.id)) is not None:
        raise _Reference(f"{model}'s model gives the duty of {op.stream} already")
    if (warm := _heated_up(process, up, op)) is not None:
        raise _Counted(
            f"{warm}'s model heats the content up itself (heat_up): its duty holds this "
            f"{op.kind}'s heat, the content's and the metal's, already"
        )
    return stream, node, port, into


def stream_heats(process: Any, case: str) -> list[StreamHeat]:
    """The heat of every ``heat`` or ``cool`` operation with ``temperatures`` and a ``stream``
    (ADR 0075): its content's heat capacity (a batch's charge before its first dose or react,
    else its end, as the jacket time; a dryer's wet cake before the drying, else its product)
    and the vessel's ``metal_heat_capacity`` times the change, per batch over the hours of
    flows one batch makes (as the models' duties). An operation whose stream is wrong is left
    out (``process recipe`` and validate report it)."""
    from chemeascode.domains.process.stirred_tank import split_inlets

    recipe, _, _ = load_recipe(process.root)
    if recipe is None:
        return []
    found: list[StreamHeat] = []
    for up in recipe.unit_procedures:
        named = [op for op in up.operations if op.stream is not None and op.temperatures]
        if not named:
            continue
        content, changing, used, why = None, ("dose", "react"), [], ""
        try:
            hours = batch_hours(process, recipe, case)
            tank = process.nodes.get(_tank(process, up))
            dryer, _ = _solids(process, up)
            if getattr(tank, "reactor", None) in ("batch", "semibatch"):
                content = _content(process, recipe, up, case)
                inlets = _inlets(process, tank.id)
                used = [s for s in inlets if s.kind == "material"]
                if tank.reactor == "semibatch":
                    used = [split_inlets(tank, used)[0]]
            elif dryer is not None:
                content, changing = _dryer_content(process, recipe, up, case), ("dry",)
                used = [_one_inlet(process, dryer)]
            else:
                raise ValueError(f"{up.label} holds no batch, semibatch or dryer")
            size = next(s for s in process.flowsheet.streams if s.id == recipe.batch_size.stream)
            used.append(size)
        except ValueError as failure:
            why = str(failure)
        for op in named:
            try:
                stream, node, port, into = _stream_end(process, up, op)
            except _Reference:
                continue
            heat = StreamHeat(up.id, op.id, stream, node, port, into, used=list(used))
            found.append(heat)
            if content is None:
                heat.missing = why
                continue
            # the charge before the first dose or reaction, as the jacket time (core#301)
            before = _before_dose(up, up.operations.index(op), changing)
            capacity = content.charge_capacity if before else content.end_capacity
            if capacity is None:
                heat.missing = "the liquid_heat_capacity of the content"
                continue
            metal = (up.vessel.metal_heat_capacity if up.vessel is not None else None) or 0.0
            start, end = op.temperatures  # type: ignore[misc]
            heat.terms_kW["content"] = capacity * (end - start) / (hours * 3600.0)
            if metal:
                heat.terms_kW["vessel metal"] = metal * (end - start) / (hours * 3600.0)
            heat.heat_kW = sum(heat.terms_kW.values())
            heat.inputs = {
                "recipe_heat": {
                    "procedure": up.id,
                    "operation": op.id,
                    "temperatures": list(op.temperatures),  # type: ignore[arg-type]
                    "content_kJ_K": capacity,
                    "metal_kJ_K": metal,
                    "hours": hours,
                }
            }
    return found


def recipe_report(root: Path, case: str | None = None) -> RecipeResult | None:
    """The recipe of the plant at *root* evaluated (None without process/recipe.yaml); its
    schema and the process's load findings in ``findings``."""
    from chemeascode.domains.process.model import load

    process, found = load(Path(root))
    recipe, doc, schema = load_recipe(Path(root))
    if recipe is None:
        if not schema:
            return None
        empty = RecipeResult("", 0.0, "", "", 0.0)
        empty.findings = schema
        return empty
    if process is None:
        empty = RecipeResult(recipe.title, 0.0, "", "", 0.0)
        empty.findings = found
        return empty
    return evaluate(process, recipe, doc, case)


def rules(process: Any) -> list[Finding]:
    """The ``cheme.recipe-*`` findings of the plant's recipe (none without one), and the
    ``cheme.solutions-*`` findings of its solutions (ADR 0090), which the recipe uses."""
    from chemeascode.domains.process.solutions import rules as solution_rules

    recipe, doc, found = load_recipe(process.root)
    found = solution_rules(process) + found
    if recipe is None:
        return found
    return found + evaluate(process, recipe, doc).findings


def recipe_text(result: RecipeResult) -> str:
    """The cycle as text: the plant's figures, then each unit and its operations."""
    lines = []
    if result.cycle_time is not None:
        lines.append(
            f"recipe{f' {result.title}' if result.title else ''}: batch {result.batch_size:g} "
            f"{result.batch_unit} of {result.stream}; cycle time {result.cycle_time:.4g} h "
            f"(bottleneck {result.bottleneck}), {result.batches_per_year:.4g} batches/a in "
            f"{result.hours_per_year:g} h; one batch takes {result.makespan:.4g} h"
        )
        unit = "m3/h" if result.batch_unit == "m3" else "kg/h"
        lines.append(
            f"  {result.stream}: {result.rate:.6g} {unit} averaged over the year"
            + (
                f" (flowsheet: {result.flowsheet_rate:.6g} {unit})"
                if result.flowsheet_rate is not None
                else ""
            )
        )
        if result.operator_hours is not None:
            lines.append(f"  operator-hours per batch: {result.operator_hours:.4g} h")
    for u in result.units:
        lines.append(
            f"  {u.procedure} on {u.unit}"
            + (f" (x{u.parallel})" if u.parallel > 1 else "")
            + f": occupied {u.occupancy:.4g} h per batch, cycle {u.cycle:.4g} h"
            + (f", utilisation {u.utilisation:.0%}" if result.cycle_time else "")
        )
        for s in result.steps:
            if s.procedure == u.procedure:
                lines.append(
                    f"    {s.operation} ({s.kind}) {s.start:.4g}-{s.end:.4g} h"
                    + (" (from the model)" if s.basis == "calculated" else "")
                )
    for v in result.vessels:
        held = (
            f"{v.working_volume:.4g} m3 of batch in "
            if v.working_volume
            else "batch volume not known, "
        )
        fill = f"{v.fill:.0%} full" if v.working_volume else "fill not known"
        lines.append(
            f"  vessel of {v.unit} ({v.procedure}): {held}"
            f"{v.volume:.4g} m3{' (preferred size)' if v.rounded else ''}, {fill}, "
            f"D {v.diameter:.3g} m"
            + (
                f"; peak duty {v.peak_duty:.4g} kW, jacket removes {v.removable:.4g} kW "
                f"({v.jacket_area:.3g} m2 at the charge)"
                if v.removable is not None and v.peak_duty is not None
                else f"; heated area {v.jacket_area:.3g} m2"
                if v.jacket_area is not None and v.coolant_temperature is None and _dries(result, v)
                else ""
            )
        )
        for own in v.steps or []:
            lines.append(
                f"    {own['step']}: {own['charge_volume']:.4g} -> {own['end_volume']:.4g} m3"
                + (
                    f"; peak duty {own['peak_duty']:.4g} kW, jacket removes "
                    f"{own['removable']:.4g} kW ({own['jacket_area']:.3g} m2 at its charge)"
                    if own["removable"] is not None and own["peak_duty"] is not None
                    else ""
                )
            )
    for d in result.dosing:
        lines.append(
            f"  shortest dosing of {d.unit} ({d.procedure}) the jacket allows: "
            + (
                f"{d.shortest:.4g} h (declared {d.declared:.4g} h; peak {d.peak_duty:.4g} kW "
                f"against {d.removable:.4g} kW removed at the charge)"
                if d.shortest is not None
                else f"none: {d.reason} (declared {d.declared:.4g} h)"
            )
            + (
                f"; it doses with {d.coupled} (a vent coupling): the pair no shorter than "
                f"{d.pair:.4g} h"
                if d.coupled is not None and d.pair is not None
                else f"; it doses with {d.coupled} (a vent coupling), whose shortest dosing is "
                "not known"
                if d.coupled is not None
                else ""
            )
        )
    for q in result.heats:
        lines.append(
            f"  {'heat-up' if q.kind == 'heat' else 'cool-down'} {q.operation} of {q.unit} "
            f"({q.procedure}) {q.temperatures[0]:.5g} -> {q.temperatures[1]:.5g} K: "
            f"{q.kJ / 1000:.4g} MJ per batch"
            + (
                f" (content {q.content_kJ / 1000:.4g}, vessel metal {q.metal_kJ / 1000:.4g} MJ)"
                if q.metal_kJ
                else ""
            )
            + (f", {q.mean_kW:.4g} kW over {q.hours:.3g} h" if q.mean_kW is not None else "")
            + (
                f", year average {q.year_average_kW:.4g} kW"
                if q.year_average_kW is not None
                else ""
            )
        )
    for s in result.seed:
        lines.append(
            f"  seed stage {s.procedure}: {s.working_volume:.4g} m3 of culture in "
            f"{s.volume:.4g} m3{' (preferred size)' if s.rounded else ''}, {s.fill:.0%} full, "
            f"D {s.diameter:.3g} m"
            + (f"; inoculum {s.inoculum_ratio:.3g} v/v" if s.inoculum_ratio is not None else "")
            + f"; sends {s.transfer:.4g} m3"
            + (f" ({s.next_ratio:.3g} v/v of the next)" if s.next_ratio is not None else "")
        )
    for z in result.sterilisations:
        lines.append(
            f"  {z.mode} sterilisation {z.operation} ({z.procedure}) at {z.hold_temperature:.5g} K"
            + (f" of {z.volume:.4g} m3" if z.volume is not None else "")
            + f": heat-up {z.heat_up_h:.3g} h, hold {z.hold_h:.3g} h, cool {z.cool_h:.3g} h; "
            f"{z.heat_kJ / 1000:.4g} MJ, steam {z.steam_kg:.4g} kg per batch"
            + (f" (assumed: {'; '.join(z.assumed)})" if z.assumed else "")
        )
    for u in result.uses:
        lines.append(f"  uses {u.key}: {u.amount:.6g} {u.unit} of {u.material} per batch")
    for g in result.vents:
        lines.append(
            f"  vent of {g.unit} ({g.procedure}) by {g.stream}: peak {g.peak_rate:.4g} kmol/s "
            f"({g.peak_volume_flow:.4g} m3/h at {g.temperature:.5g} K, {g.pressure:.5g} kPa)"
            + (f" at {g.peak_time / 3600:.4g} h" if g.peak_time is not None else "")
            + f"; {g.kg:.4g} kg per batch ("
            + ", ".join(f"{n} {v:.4g} kmol" for n, v in g.kmol.items())
            + ")"
        )
    for g in result.gases:
        kg = f" ({g.peak_kg_h:.4g} kg/h)" if g.peak_kg_h is not None else ""
        lines.append(
            f"  {g.gas} on demand to {g.unit} ({g.procedure}): peak {g.peak_rate:.4g} kmol/s{kg} "
            f"at {g.peak_time / 3600:.4g} h of one batch; {g.kmol:.4g} kmol"
            + (f" ({g.kg:.4g} kg)" if g.kg is not None else "")
            + " per batch"
        )
    lines += [f.format() for f in result.findings]
    if not lines:
        lines.append("no recipe (process/recipe.yaml)")
    return "\n".join(lines)


def _dries(result: RecipeResult, vessel: VesselResult) -> bool:
    """Whether *vessel*'s unit procedure dries or filters (a filter-dryer's vessel)."""
    return any(
        s.procedure == vessel.procedure and s.kind in ("dry", "filter") for s in result.steps
    )


#: Bar colours (light, dark) by operation kind: the reaction warm, the work-up cool, the
#: rest neutral.
_KINDS = {
    "charge": ("#7c8aa3", "#9aa8c2"),
    "heat": ("#c46a3a", "#e08a5a"),
    "dose": ("#b8452f", "#e0664f"),
    "react": ("#8f2f3a", "#d05a66"),
    "cool": ("#3a7ca5", "#64a6cf"),
    "transfer": ("#6b6b66", "#a3a29b"),
    "distil": ("#2f7f8a", "#5ab0bb"),
    "filter": ("#4b8a5c", "#73b384"),
    "dry": ("#a38a3a", "#cdb25e"),
    "column": ("#3f6f9a", "#6f9fca"),
    "clean": ("#8a6fa8", "#b29ad0"),
    "hold": ("#b5b3ab", "#5a5954"),
    "other": ("#9a9890", "#77766f"),
    "sterilise": ("#b5583a", "#d97d5c"),
    "cip": ("#6f5a96", "#9d88c4"),
    "sip": ("#9c4a6a", "#c97592"),
    "inoculate": ("#5f7f3a", "#8fb062"),
}


def gantt_svg(result: RecipeResult) -> str:
    """One batch as a Gantt chart: a row per unit procedure, a bar per operation (coloured by
    kind, its times in the tooltip), the bottleneck marked. Light and dark
    (prefers-color-scheme)."""
    from html import escape

    def label(u: UnitCycle) -> str:
        return f"{u.procedure} ({u.unit})" + (f" x{u.parallel}" if u.parallel > 1 else "")

    # the label column fits the longest name (11 px semibold, capitals and digits about 7 px
    # each; a units: list joined with +)
    longest = max((len(label(u)) for u in result.units), default=0)
    left, top, row, right = max(170, 12 + 7 * longest), 46, 30, 30
    width = 760 + left - 170
    span = max((s.end for s in result.steps), default=1.0) or 1.0
    scale = (width - left - right) / span

    def x(hours: float) -> float:
        return left + hours * scale

    def colours(column: int, indent: str) -> str:
        return "\n".join(
            f"{indent}.bar.{kind} {{ fill: {pair[column]}; }}" for kind, pair in _KINDS.items()
        )

    height = top + row * len(result.units) + 60
    style = f"""<style>
  svg {{ background: #fcfcfb; font-family: system-ui, sans-serif; }}
  .title {{ font-size: 13px; font-weight: 600; fill: #0b0b0b; }}
  .label, .legend {{ font-size: 11px; fill: #52514e; }}
  .tick {{ font-size: 10px; fill: #52514e; }}
  .grid {{ stroke: #e5e4e0; stroke-width: 1; }}
  .bar {{ stroke: #fcfcfb; stroke-width: 1; }}
  .neck {{ font-weight: 600; fill: #0b0b0b; }}
{colours(0, "  ")}
  @media (prefers-color-scheme: dark) {{
    svg {{ background: #1a1a19; }}
    .title, .neck {{ fill: #f0efec; }}
    .label, .legend, .tick {{ fill: #c3c2b7; }}
    .grid {{ stroke: #33332f; }}
    .bar {{ stroke: #1a1a19; }}
{colours(1, "    ")}
  }}
</style>"""
    body = []
    heading = f"One batch: {result.makespan or span:.3g} h"
    if result.cycle_time is not None:
        heading += (
            f"; cycle time {result.cycle_time:.3g} h (bottleneck {result.bottleneck}), "
            f"{result.batches_per_year:.4g} batches/a"
        )
    body.append(f'<text class="title" x="{left}" y="20">{escape(heading)}</text>')
    ticks = _ticks(span)
    bottom = top + row * len(result.units)
    for t in ticks:
        body.append(
            f'<line class="grid" x1="{x(t):.1f}" x2="{x(t):.1f}" y1="{top - 6}" y2="{bottom}"/>'
        )
        body.append(
            f'<text class="tick" x="{x(t):.1f}" y="{bottom + 14}" text-anchor="middle">{t:g}</text>'
        )
    body.append(
        f'<text class="label" x="{(left + width - right) / 2:.0f}" y="{bottom + 30}" '
        'text-anchor="middle">h from the start of the batch</text>'
    )
    for i, u in enumerate(result.units):
        y = top + row * i
        name = label(u)
        css = "label neck" if u.procedure == result.bottleneck else "label"
        body.append(
            f'<text class="{css}" x="{left - 8}" y="{y + row / 2 + 4:.0f}" '
            f'text-anchor="end">{escape(name)}</text>'
        )
        for s in (s for s in result.steps if s.procedure == u.procedure):
            w = max((s.end - s.start) * scale, 0.5)
            tip = f"{u.procedure} {s.operation} ({s.kind}): {s.start:.3g} to {s.end:.3g} h"
            if s.basis == "calculated":
                tip += ", from the model"
            body.append(
                f'<rect class="bar {s.kind}" x="{x(s.start):.1f}" y="{y + 4}" width="{w:.1f}" '
                f'height="{row - 8}"><title>{escape(tip)}</title></rect>'
            )
    kinds = list(dict.fromkeys(s.kind for s in result.steps))
    lx = left
    for kind in kinds:
        body.append(f'<rect class="bar {kind}" x="{lx}" y="{bottom + 40}" width="12" height="10"/>')
        body.append(f'<text class="legend" x="{lx + 16}" y="{bottom + 49}">{kind}</text>')
        lx += 22 + 7 * len(kind)
    total = max(width, lx + 20)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {height}" '
        f'width="{total}" height="{height}" role="img">'
        f"<title>{escape(heading)}</title>\n{style}\n" + "\n".join(body) + "\n</svg>\n"
    )


def _ticks(span: float) -> list[float]:
    """Round tick positions from 0 to *span* h, about 6 of them."""
    raw = span / 6
    step = next(s for s in (0.25, 0.5, 1, 2, 4, 6, 12, 24, 48, 96, 1e9) if s >= raw)
    count = int(span / step + 1e-9)
    return [k * step for k in range(count + 1)]
