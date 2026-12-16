"""``control/mtp.yaml`` (kind ``mtp``): the declared automation interface of the plant's modules.

A Module Type Package (VDI/VDE/NAMUR 2658, IEC 63280) describes what a process equipment assembly
offers an orchestration layer: its services with their procedures and parameters, its process
values, its alarms, and the OPC UA items each is addressed through.

This file is **declared, not derived** (ADR 0117). It is an interface contract with another
organisation's software, so it does not move when a loop is retagged; ``cheme mtp propose`` reads
the control register and the lists and proposes what they support, and a person accepts it here.
Every entry's ``from:`` names the plant item it answers to, which is what validation checks and
what ``propose`` fills -- ``cheme mtp build`` never reads it.

``typical:`` holds module **types** (what the package describes) and ``instances:`` the plant's
modules of each type (what the package is written for). A plant with nine identical fermenters
has one type and nine instances.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import Field, field_validator, model_validator

from chemeascode.foundation.schema_base import (
    Identifier,
    InputProvenance,
    Strict,
    UnitText,
    optional_schema,
)
from chemeascode.foundation.schemas.reviews import Basis

#: The MTP data-assembly kinds this writer emits, as the standard names them.
ValueKind = Literal["analogue", "digital", "string"]

#: An MTP element name: a service, procedure, parameter or process value as the orchestration
#: layer will address it. Letters, digits and underscores, starting with a letter -- not the
#: plant's tag spelling, because the tag may change and the interface may not.
ELEMENT = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


def _element(name: str) -> str:
    if not ELEMENT.match(name):
        raise ValueError(
            f"{name!r} is not an MTP element name: letters, digits and underscores, starting "
            "with a letter (the orchestration layer addresses it by this name)"
        )
    return name


class From(Strict):
    """The plant item an MTP element answers to: the evidence for it, not its definition.

    One of them, or none at all for an element the plant does not hold yet (then say why in
    ``note``). ``cheme mtp propose`` fills these; ``cheme validate`` checks that what they name
    still exists.
    """

    sequence: Identifier | None = Field(
        default=None, description="A sequence id of control/sequences.yaml."
    )
    step: Identifier | None = Field(
        default=None, description="With sequence: one of its steps (a procedure answers to it)."
    )
    loop: Identifier | None = Field(default=None, description="A loop id of control/loops.yaml.")
    instrument: Identifier | None = Field(
        default=None, description="An instrument tag of control/instrument-list.yaml."
    )
    equipment: Identifier | None = Field(
        default=None, description="An equipment tag of equipment/equipment-list.yaml."
    )
    interlock: Identifier | None = Field(
        default=None, description="An interlock id of control/cause-effect.yaml."
    )
    operation: Identifier | None = Field(
        default=None, description="A unit procedure or operation id of process/recipe.yaml."
    )
    note: str = Field(default="", description="Why this element has no plant item behind it.")

    @model_validator(mode="after")
    def _one(self) -> From:
        named = [
            n
            for n in ("sequence", "loop", "instrument", "equipment", "interlock", "operation")
            if getattr(self, n) is not None
        ]
        if len(named) > 1:
            raise ValueError(f"from: name one plant item, not {', '.join(named)}")
        if self.step is not None and self.sequence is None:
            raise ValueError("from: step belongs to a sequence; name the sequence too")
        if not named and not self.note:
            raise ValueError(
                "from: name the plant item this answers to, or say in note why there is none"
            )
        return self


class Parameter(Strict):
    """One procedure parameter: a value the orchestration layer sets before or while a procedure
    runs (an MTP ``ServiceParameter``)."""

    id: str = Field(description="Its MTP name, e.g. BatchVolume.")
    title: str = ""
    kind: ValueKind = "analogue"
    unit: UnitText | None = Field(
        default=None,
        description="Its unit; without one an analogue value carries MTP's 1998, 'not known "
        "during configuration' (cheme.mtp-incomplete).",
    )
    minimum: float | None = Field(default=None, description="Lower limit the module accepts.")
    maximum: float | None = Field(default=None, description="Upper limit the module accepts.")
    default: float | str | bool | None = Field(
        default=None, description="The value the module starts from."
    )
    from_: From | None = Field(
        default=None, alias="from", description="The plant item it answers to."
    )
    provenance: InputProvenance = "given"
    source: str = ""
    notes: str = ""

    _check_id = field_validator("id")(classmethod(lambda cls, v: _element(v)))

    @model_validator(mode="after")
    def _limits(self) -> Parameter:
        if self.kind != "analogue" and (self.minimum is not None or self.maximum is not None):
            raise ValueError(f"parameter {self.id}: only an analogue parameter has limits")
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError(f"parameter {self.id}: minimum is above maximum")
        for name in ("minimum", "maximum"):
            bound = getattr(self, name)
            if bound is None or not isinstance(self.default, int | float):
                continue
            if (name == "minimum" and self.default < bound) or (
                name == "maximum" and self.default > bound
            ):
                raise ValueError(f"parameter {self.id}: default is outside {name}")
        return self


class Report(Strict):
    """One report value: what a procedure tells the orchestration layer about its run (an MTP
    ``ReportValue``)."""

    id: str = Field(description="Its MTP name, e.g. BatchYield.")
    title: str = ""
    kind: ValueKind = "analogue"
    unit: UnitText | None = None
    from_: From | None = Field(default=None, alias="from")
    notes: str = ""

    _check_id = field_validator("id")(classmethod(lambda cls, v: _element(v)))


class Procedure(Strict):
    """One procedure of a service: a way of running it (an MTP ``ServiceProcedure``)."""

    id: str = Field(description="Its MTP name, e.g. Batch or Continuous.")
    title: str = ""
    default: bool = Field(
        default=False, description="True: the procedure the module runs when none is chosen."
    )
    self_completing: bool = Field(
        default=True,
        description="True: the procedure ends by itself; False: the orchestration layer "
        "completes it.",
    )
    parameters: list[Parameter] = Field(default_factory=list)
    reports: list[Report] = Field(default_factory=list)
    from_: From | None = Field(default=None, alias="from")
    notes: str = ""

    _check_id = field_validator("id")(classmethod(lambda cls, v: _element(v)))

    @model_validator(mode="after")
    def _unique(self) -> Procedure:
        for what, items in (("parameter", self.parameters), ("report value", self.reports)):
            ids = [item.id for item in items]
            if len(set(ids)) != len(ids):
                raise ValueError(f"procedure {self.id}: each {what} once")
        return self


class Service(Strict):
    """One service the module offers: what the orchestration layer starts, holds and stops."""

    id: str = Field(description="Its MTP name, e.g. Ferment.")
    title: str = ""
    procedures: list[Procedure] = Field(min_length=1)
    from_: From | None = Field(
        default=None, alias="from", description="Usually the sequence that runs it."
    )
    provenance: InputProvenance = "given"
    source: str = ""
    notes: str = ""

    _check_id = field_validator("id")(classmethod(lambda cls, v: _element(v)))

    @model_validator(mode="after")
    def _procedures(self) -> Service:
        ids = [procedure.id for procedure in self.procedures]
        if len(set(ids)) != len(ids):
            raise ValueError(f"service {self.id}: each procedure once")
        defaults = [procedure.id for procedure in self.procedures if procedure.default]
        if len(defaults) > 1:
            raise ValueError(f"service {self.id}: one default procedure, not {len(defaults)}")
        return self


class ProcessValue(Strict):
    """One process value the module publishes or accepts, outside any service."""

    id: str = Field(description="Its MTP name, e.g. BrothTemperature.")
    title: str = ""
    direction: Literal["in", "out"] = Field(
        default="out", description="out: the module publishes it; in: it accepts it."
    )
    kind: ValueKind = "analogue"
    unit: UnitText | None = None
    minimum: float | None = Field(default=None, description="Scale low (MTP VSclMin).")
    maximum: float | None = Field(default=None, description="Scale high (MTP VSclMax).")
    from_: From | None = Field(default=None, alias="from")
    provenance: InputProvenance = "given"
    source: str = ""
    notes: str = ""

    _check_id = field_validator("id")(classmethod(lambda cls, v: _element(v)))

    @model_validator(mode="after")
    def _scale(self) -> ProcessValue:
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError(f"process value {self.id}: minimum is above maximum")
        return self


class ModuleAlarm(Strict):
    """One alarm the module raises. It is not a safeguard: a protective function is an interlock
    of control/cause-effect.yaml, which ``from: {interlock: ...}`` points at."""

    id: str = Field(description="Its MTP name, e.g. BrothTemperatureHigh.")
    title: str = ""
    text: str = Field(default="", description="What the operator reads.")
    priority: int | None = Field(
        default=None, ge=1, le=1000, description="Alarm priority, as the module publishes it."
    )
    from_: From | None = Field(default=None, alias="from")
    notes: str = ""

    _check_id = field_validator("id")(classmethod(lambda cls, v: _element(v)))


class Typical(Strict):
    """A module **type**: what one module type package describes."""

    id: Identifier = Field(description="Stable type id, e.g. fermenter.")
    title: str = ""
    manufacturer: str = Field(default="", description="Who supplies the module.")
    product: str = Field(default="", description="The type's product name.")
    version: str = Field(default="", description="The type's version, as the supplier counts.")
    revision: str = Field(default="", description="The package's own revision.")
    description: str = ""
    services: list[Service] = Field(default_factory=list)
    process_values: list[ProcessValue] = Field(default_factory=list)
    alarms: list[ModuleAlarm] = Field(default_factory=list)
    unresolved: list[str] = Field(
        default_factory=list, description="What is still open (a draft finding each)."
    )
    notes: str = ""

    @model_validator(mode="after")
    def _unique(self) -> Typical:
        for what, items in (
            ("service", self.services),
            ("process value", self.process_values),
            ("alarm", self.alarms),
        ):
            ids = [item.id for item in items]
            if len(set(ids)) != len(ids):
                raise ValueError(f"typical {self.id}: each {what} once")
        if not self.services and not self.process_values:
            raise ValueError(
                f"typical {self.id}: a module type offers a service or publishes a process "
                "value; this one does neither"
            )
        return self


class Instance(Strict):
    """One module of a type: the plant's own, with the endpoint it is reached at."""

    id: Identifier = Field(description="Stable instance id, usually the module's tag.")
    typical: Identifier = Field(description="The type id it is a module of.")
    title: str = ""
    equipment: list[Identifier] = Field(
        default_factory=list, description="The plant tags this module covers."
    )
    endpoint: str = Field(
        default="",
        description="Its OPC UA endpoint, e.g. opc.tcp://fermenter-1:4840; empty: not yet "
        "commissioned.",
    )
    namespace: str = Field(
        default="",
        description="The namespace URI its items live in, e.g. urn:plant:fermenter-1.",
    )
    prefix: str = Field(
        default="",
        description="What its node identifiers start with (default: the instance id). A node "
        "identifier is <prefix>.<element>.<item>, the convention MTP tools read.",
    )
    items: dict[str, str] = Field(
        default_factory=dict,
        description="Node identifiers that do not follow the convention, by <element>.<item>.",
    )
    attributes: dict[str, str] = Field(
        default_factory=dict, description="Identification attributes of this module only."
    )
    notes: str = ""

    @field_validator("endpoint")
    @classmethod
    def _endpoint(cls, value: str) -> str:
        if value and not value.startswith(("opc.tcp://", "opc.https://", "http://", "https://")):
            raise ValueError(f"endpoint {value!r}: an OPC UA endpoint starts with opc.tcp://")
        return value


class ClassLibrary(Strict):
    """A CAEX class library the manifest's class paths are resolved against.

    A manifest names its classes by path -- ``MTPServiceSUCLib/Service``, ``MTPATLib/...`` -- and
    those libraries belong to the standard, not to us: a package we write may not carry a copy of
    them, so it says where they live instead (``ExternalReference``, CAEX 3.0). ``alias`` is the
    first segment of the paths the entry covers and ``path`` the CAEX document holding it. Declare
    one only for a document you know: a library nobody has declared is reported
    (``cheme.mtp-classlib``), never invented.
    """

    alias: str = Field(description="The library as the class paths name it, e.g. MTPServiceSUCLib.")
    path: str = Field(
        description="The CAEX document holding it: a URL, or a path relative to the .mtp."
    )
    note: str = Field(default="", description="Where this path comes from.")

    _check_alias = field_validator("alias")(classmethod(lambda cls, v: _element(v)))

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("a class library says where the library is; its path is empty")
        return value


class ModuleTypePackages(Strict, optional_schema("mtp")):
    """``control/mtp.yaml``: the module types and the plant's modules of each."""

    class_libraries: list[ClassLibrary] = Field(
        default_factory=list,
        description="CAEX libraries the manifests' class paths resolve against, written as "
        "ExternalReference; one referenced and not declared is cheme.mtp-classlib.",
    )
    typical: list[Typical] = Field(default_factory=list)
    instances: list[Instance] = Field(default_factory=list)
    basis: list[Basis] = Field(
        default_factory=list,
        description="Engineering inputs the declaration rests on, each at the revision used; a "
        "changed one is cheme.mtp-stale.",
    )
    notes: str = ""

    @model_validator(mode="after")
    def _unique(self) -> ModuleTypePackages:
        for what, items in (("typical", self.typical), ("instance", self.instances)):
            ids = [item.id for item in items]
            if len(set(ids)) != len(ids):
                raise ValueError(f"each {what} id once")
        aliases = [library.alias for library in self.class_libraries]
        if len(set(aliases)) != len(aliases):
            raise ValueError("each class library alias once")
        return self
