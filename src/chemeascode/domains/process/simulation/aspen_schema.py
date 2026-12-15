"""The ``aspen:`` section of ``process/simulation.yaml`` (ADR 0097).

A reviewed Aspen Plus model file and what crosses its boundary: ``writes`` (cheme values put
into the model), ``outputs`` (Aspen results published into the flowsheet) and ``compare``
(Aspen values checked against authored ones, never published), each with an explicit Aspen
unit. Whether the entries fit the flowsheet is checked by
:meth:`~chemeascode.domains.process.simulation.aspen.AspenAdapter.static_findings`.
"""

from __future__ import annotations

import math
from typing import Literal

from pydantic import Field, field_validator, model_validator

from chemeascode.foundation.schema_base import Strict

from .worker_schema import WorkerConfiguration

Quantity = Literal["temperature", "pressure", "flow", "duty", "composition"]
Basis = Literal["mole_fraction", "mass_fraction"]

_PATH_HINT = (
    "an Aspen Plus Variable Explorer path such as \\Data\\Streams\\S1\\Output\\RES_TEMP; "
    "{stream} and {component} expand per stream and component"
)


def _aspen_path(value: str) -> str:
    if not value.startswith("\\Data\\") or any(ord(c) < 32 for c in value):
        raise ValueError(f"not {_PATH_HINT}")
    if "\\\\" in value or value.endswith("\\"):
        raise ValueError("an empty path segment")
    return value


class Tolerance(Strict):
    absolute: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    relative: float | None = Field(default=None, ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _one(self) -> Tolerance:
        if self.absolute is None and self.relative is None:
            raise ValueError("a tolerance needs absolute or relative")
        return self

    def accepts(self, actual: float, expected: float) -> bool:
        limit = max(self.absolute or 0.0, (self.relative or 0.0) * max(abs(actual), abs(expected)))
        return abs(actual - expected) <= limit


class _Streams(Strict):
    stream: str | None = None
    streams: list[str] | None = Field(default=None, min_length=1)
    quantity: Quantity

    @model_validator(mode="after")
    def _exactly_one(self):
        if (self.stream is None) == (self.streams is None):
            raise ValueError("give exactly one of stream and streams")
        if self.streams is not None and len(set(self.streams)) != len(self.streams):
            raise ValueError("a stream is listed twice")
        return self

    @property
    def ids(self) -> list[str]:
        return [self.stream] if self.stream is not None else list(self.streams or [])


class Source(_Streams):
    """A stream quantity read from a flowsheet case (the run's case unless *case* is given)."""

    case: str | None = None


class Target(_Streams):
    """A stream quantity an output fills, always in the run's case."""


class LiteralValue(Strict):
    """A value that is not a stream quantity, with where it comes from."""

    value: float = Field(allow_inf_nan=False)
    unit: str | None = Field(
        default=None, description="An Aspen unit; none only for a dimensionless number."
    )
    provenance: Literal["given", "assumed"]
    source: str = Field(min_length=1)


class Require(Strict):
    """A keyword the reviewed model must hold before anything is written (read, never
    written). Compared after trimming whitespace, ignoring case."""

    path: str
    token: str = Field(min_length=1)

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        return _aspen_path(value)


class Used(Strict):
    """The result node that shows the value Aspen actually used for a write."""

    path: str
    unit: str | None = None
    tolerance: Tolerance | None = None

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        return _aspen_path(value)


class Write(Strict):
    """A cheme value written into the reviewed model in an explicit Aspen unit."""

    path: str
    unit: str | None = None
    basis: Basis | None = None
    require: list[Require] = Field(default_factory=list)
    used: Used | None = None
    from_: Source | None = Field(default=None, alias="from")
    literal: LiteralValue | None = None

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        return _aspen_path(value)

    @model_validator(mode="after")
    def _source(self) -> Write:
        if (self.from_ is None) == (self.literal is None):
            raise ValueError("give exactly one of from and literal")
        if self.from_ is not None and self.from_.streams is not None:
            raise ValueError("a write names one stream (stream:), not streams")
        if self.literal is not None and math.isnan(self.literal.value):
            raise ValueError("a literal must be a number")
        return self


class Output(Strict):
    """An Aspen result published into a flowsheet stream cell."""

    path: str
    unit: str | None = None
    basis: Basis | None = None
    sign: Literal[1, -1] = 1
    to: Target

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        return _aspen_path(value)


class Compare(Strict):
    """An Aspen value checked against an authored one; never published."""

    path: str
    unit: str | None = None
    basis: Basis | None = None
    sign: Literal[1, -1] = 1
    against: Source | None = None
    expect: LiteralValue | None = None
    tolerance: Tolerance

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        return _aspen_path(value)

    @model_validator(mode="after")
    def _reference(self) -> Compare:
        if (self.against is None) == (self.expect is None):
            raise ValueError("give exactly one of against and expect")
        if self.expect is not None and self.expect.unit != self.unit:
            raise ValueError("expect is compared in the entry's own unit: give the same unit")
        return self


class AspenConfiguration(WorkerConfiguration):
    """A reviewed Aspen Plus model file and its mapping (ADR 0097). The first release runs
    ``.bkp`` files."""

    worker: None = Field(default=None, description="Core runs its own Aspen worker.")
    mode: Literal["steady-state", "dynamic"] | None = Field(
        default=None, description="Follows the simulator; not authored."
    )
    timeout_s: float = Field(
        default=900,
        ge=60,
        le=3600,
        allow_inf_nan=False,
        description="A hung run holds an Aspen licence until it times out. At least 60 s: the "
        "worker stops the engine 15 s before the limit, and opening Aspen takes time.",
    )
    release: str = Field(description="The Aspen release, e.g. V14 (its COM ProgID).")
    components: dict[str, str] = Field(
        min_length=1, description="cheme component id -> Aspen component id."
    )
    writes: list[Write] = Field(default_factory=list)
    outputs: list[Output] = Field(min_length=1)
    compare: list[Compare] = Field(default_factory=list)
    keep_estimates: bool = Field(
        default=False,
        description="Run without reinitialising first (only once verify-live item 18 shows "
        "that a run re-executes every block).",
    )
    acyclic: bool = Field(
        default=False,
        description="The model's own flowsheet has no cycle although the plant's has one, so "
        "Aspen needs no tear convergence block: its loops pass only through exchanger sides "
        "Aspen solves on their own (two heaters, an MHEATX side with an outlet temperature). "
        "Written by cheme process aspen-input only "
        "where its drafted blocks leave no cycle (ADR 0112).",
    )

    @field_validator("input")
    @classmethod
    def _bkp(cls, value: str) -> str:
        if not value.lower().endswith(".bkp"):
            raise ValueError("the first release runs Aspen Plus backup files (.bkp)")
        return value
