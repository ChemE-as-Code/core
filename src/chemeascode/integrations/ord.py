"""The Open Reaction Database (ORD, open-reaction-database.org): structure search and records
through its public web API, without a key (ADR 0127).

1. :func:`search` posts one query in ORD's search grammar (``POST /api/search``) and returns
   the ids of the matching records;
2. :func:`fetch` reads records by id (``GET /api/reactions``). The API returns each one as a
   serialized ``ord.Reaction`` protocol buffer, which :func:`decode_reaction` reads.

``ord-schema``, ORD's own package, brings pandas, pyarrow and protobuf with it. Only a part of a
record is needed here, so :data:`_MESSAGES` lists those fields by their numbers in ORD's
``reaction.proto`` (a field number never changes its meaning in a protocol buffer schema) and a
reader of the wire format skips every other one. The persons a record names (experimenter,
creator) are among the fields skipped.

ORD data is CC BY-SA 4.0: nothing of it is stored in this package.
"""

from __future__ import annotations

import base64
import binascii
import struct
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from chemeascode.integrations.http import HttpClient, HttpError

ORD_URL = "https://open-reaction-database.org"
ORD_LICENCE = "CC BY-SA 4.0"
#: Records one ``GET /api/reactions`` returns at most.
MAX_RECORDS = 100
#: The roles under which an input counts as a reactant; a solvent or a workup input does not.
REACTANT_ROLES = ("REACTANT", "REAGENT")


@dataclass(frozen=True)
class OrdRecord:
    """One record: ``reaction`` has the field names and enum names of ORD's schema, as its
    protobuf JSON does; a field the record does not set is absent."""

    reaction_id: str
    dataset_id: str
    reaction: dict[str, Any]

    @property
    def url(self) -> str:
        return f"{ORD_URL}/reactions/{self.reaction_id}"


@dataclass(frozen=True)
class OrdMatches:
    reaction_ids: list[str]
    more: bool
    """Whether ORD holds further matches beyond the limit."""


# -- the web API --------------------------------------------------------------------------------


def component_query(reactants: Sequence[str], products: Sequence[str]) -> dict[str, Any]:
    """The ``where`` clause for records with every one of *reactants* among the inputs (in a
    :data:`REACTANT_ROLES` role) and every one of *products* among the products; all SMILES.

    ``same_compound`` compares structures, not spellings; it ignores protonation and tautomers."""
    if not reactants and not products:
        raise ValueError("give at least one reactant or product")
    roles = [
        {"op": "eq", "path": "reaction_role", "value": {"literal": role}} for role in REACTANT_ROLES
    ]
    clauses: list[dict[str, Any]] = [
        {
            "op": "exists",
            "path": "inputs.components",
            "where": {"op": "and", "clauses": [_same(smiles), {"op": "or", "clauses": roles}]},
        }
        for smiles in reactants
    ]
    clauses += [
        {"op": "exists", "path": "outcomes.products", "where": _same(smiles)} for smiles in products
    ]
    return clauses[0] if len(clauses) == 1 else {"op": "and", "clauses": clauses}


def _same(smiles: str) -> dict[str, Any]:
    return {"op": "same_compound", "path": "smiles", "smiles": smiles}


def search(
    reactants: Sequence[str],
    products: Sequence[str],
    *,
    limit: int = 10,
    client: HttpClient | None = None,
) -> OrdMatches:
    """The ids of at most *limit* records matching :func:`component_query`, in ORD's order
    (which is no ranking). Raises :class:`HttpError` when ORD does not answer, ``ValueError``
    for a query or an answer that cannot be used."""
    if not 1 <= limit <= MAX_RECORDS:
        raise ValueError(f"the limit is 1 to {MAX_RECORDS}, not {limit}")
    client = client or HttpClient()
    # one more than asked for tells whether there are more
    query = {"where": component_query(reactants, products), "limit": limit + 1}
    answer = _json(client.post_json(f"{ORD_URL}/api/search", {"query": query}))
    ids = answer.get("reaction_ids") if isinstance(answer, dict) else None
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise ValueError("the Open Reaction Database answered without a list of reaction ids")
    return OrdMatches(ids[:limit], len(ids) > limit)


def fetch(reaction_ids: Sequence[str], *, client: HttpClient | None = None) -> list[OrdRecord]:
    """The records of *reaction_ids* (at most :data:`MAX_RECORDS`), in that order; an id ORD
    does not know is left out. Raises like :func:`search`."""
    if not reaction_ids:
        return []
    if len(reaction_ids) > MAX_RECORDS:
        raise ValueError(f"at most {MAX_RECORDS} records at a time, not {len(reaction_ids)}")
    client = client or HttpClient()
    url = f"{ORD_URL}/api/reactions?" + "&".join(f"id={i}" for i in reaction_ids)
    rows = _json(client.get(url, timeout_s=60.0))
    try:
        return [
            OrdRecord(
                row["reaction_id"],
                row.get("dataset_id") or "",
                decode_reaction(base64.b64decode(row["binpb"], validate=True)),
            )
            for row in rows
        ]
    except (KeyError, TypeError, AttributeError, binascii.Error) as failure:
        raise ValueError(
            f"the Open Reaction Database answered with records of another form: {failure!r}"
        ) from failure


def _json(response: Any) -> Any:
    try:
        return response.json()
    except ValueError as failure:
        raise HttpError(f"{response.url}: the answer is not JSON", url=response.url) from failure


# -- the record: ord.Reaction in protobuf's wire format --------------------------------------------

_ROLES = (
    "UNSPECIFIED REACTANT REAGENT SOLVENT CATALYST WORKUP INTERNAL_STANDARD AUTHENTIC_STANDARD "
    "PRODUCT BYPRODUCT SIDE_PRODUCT"
)
#: The enums read, their names in the order of their numbers from 0.
_ENUMS = {
    name: names.split()
    for name, names in {
        "role": _ROLES,
        "identifier": "UNSPECIFIED CUSTOM SMILES INCHI MOLBLOCK IUPAC_NAME NAME CAS_NUMBER "
        "PUBCHEM_CID CHEMSPIDER_ID CXSMILES INCHI_KEY XYZ UNIPROT_ID PDB_ID "
        "AMINO_ACID_SEQUENCE HELM MDL",
        "unmeasured": "UNSPECIFIED CUSTOM SATURATED CATALYTIC TITRATED",
        "temperature-control": "UNSPECIFIED CUSTOM AMBIENT OIL_BATH WATER_BATH SAND_BATH ICE_BATH "
        "DRY_ALUMINUM_PLATE MICROWAVE DRY_ICE_BATH AIR_FAN LIQUID_NITROGEN",
        "pressure-control": "UNSPECIFIED CUSTOM AMBIENT SLIGHT_POSITIVE SEALED PRESSURIZED",
        "atmosphere": "UNSPECIFIED CUSTOM AIR NITROGEN ARGON OXYGEN HYDROGEN CARBON_MONOXIDE "
        "CARBON_DIOXIDE METHANE AMMONIA OZONE ETHYLENE ACETYLENE",
        "flow": "UNSPECIFIED CUSTOM PLUG_FLOW_REACTOR CONTINUOUS_STIRRED_TANK_REACTOR "
        "PACKED_BED_REACTOR",
        "measurement": "UNSPECIFIED CUSTOM IDENTITY YIELD SELECTIVITY PURITY AREA COUNTS "
        "INTENSITY AMOUNT",
        "selectivity": "UNSPECIFIED CUSTOM EE ER DR EZ ZE",
        "analysis": "UNSPECIFIED CUSTOM LC GC IR NMR_1H NMR_13C NMR_OTHER MP UV TLC MS HRMS MSMS "
        "WEIGHT LCMS GCMS ELSD CD SFC EPR XRD RAMAN ED OPTICAL_ROTATION CAD",
        "time": "UNSPECIFIED HOUR MINUTE SECOND DAY",
        "mass": "UNSPECIFIED KILOGRAM GRAM MILLIGRAM MICROGRAM",
        "moles": "UNSPECIFIED MOLE MILLIMOLE MICROMOLE NANOMOLE",
        "volume": "UNSPECIFIED LITER MILLILITER MICROLITER NANOLITER",
        "pressure": "UNSPECIFIED BAR ATMOSPHERE PSI KPSI PASCAL KILOPASCAL TORR MM_HG",
        "temperature": "UNSPECIFIED CELSIUS FAHRENHEIT KELVIN",
    }.items()
}


def _quantity(units: str = "") -> dict[int, tuple[str, str]]:
    fields = {1: ("value", "float"), 2: ("precision", "float")}
    return {**fields, 3: ("units", f"enum {units}")} if units else fields


def _typed(enum: str) -> dict[int, tuple[str, str]]:
    return {1: ("type", f"enum {enum}"), 2: ("details", "string")}


#: Message -> field number -> (name, type). A type is ``string``, ``bool``, ``float``,
#: ``enum <name of _ENUMS>`` or a message; ``[]`` after it marks a repeated field, ``{}`` a map.
_MESSAGES: dict[str, dict[int, tuple[str, str]]] = {
    "Reaction": {
        2: ("inputs", "Input{}"),
        4: ("conditions", "Conditions"),
        8: ("outcomes", "Outcome[]"),
        9: ("provenance", "Provenance"),
        10: ("reaction_id", "string"),
    },
    "Input": {1: ("components", "Compound[]")},
    "Compound": {
        1: ("identifiers", "Identifier[]"),
        2: ("amount", "Amount"),
        3: ("reaction_role", "enum role"),
        4: ("is_limiting", "bool"),
    },
    "Identifier": {**_typed("identifier"), 3: ("value", "string")},
    "Amount": {
        1: ("mass", "Mass"),
        2: ("moles", "Moles"),
        3: ("volume", "Volume"),
        5: ("unmeasured", "Unmeasured"),
    },
    "Unmeasured": _typed("unmeasured"),
    "Conditions": {
        1: ("temperature", "TemperatureConditions"),
        2: ("pressure", "PressureConditions"),
        6: ("flow", "Flow"),
        7: ("reflux", "bool"),
        8: ("ph", "float"),
        9: ("conditions_are_dynamic", "bool"),
    },
    "TemperatureConditions": {
        1: ("control", "TemperatureControl"),
        2: ("setpoint", "Temperature"),
        3: ("measurements", "TemperatureMeasurement[]"),
    },
    "TemperatureControl": _typed("temperature-control"),
    "TemperatureMeasurement": {4: ("temperature", "Temperature")},
    "PressureConditions": {
        1: ("control", "PressureControl"),
        2: ("setpoint", "Pressure"),
        3: ("atmosphere", "Atmosphere"),
        4: ("measurements", "PressureMeasurement[]"),
    },
    "PressureControl": _typed("pressure-control"),
    "PressureMeasurement": {4: ("pressure", "Pressure")},
    "Atmosphere": _typed("atmosphere"),
    "Flow": _typed("flow"),
    "Outcome": {
        1: ("reaction_time", "Time"),
        2: ("conversion", "Percentage"),
        3: ("products", "Product[]"),
        4: ("analyses", "Analysis{}"),
    },
    "Product": {
        1: ("identifiers", "Identifier[]"),
        2: ("is_desired_product", "bool"),
        3: ("measurements", "Measurement[]"),
        7: ("reaction_role", "enum role"),
    },
    "Measurement": {
        1: ("analysis_key", "string"),
        2: ("type", "enum measurement"),
        3: ("details", "string"),
        4: ("uses_internal_standard", "bool"),
        8: ("percentage", "Percentage"),
        9: ("float_value", "FloatValue"),
        10: ("string_value", "string"),
        11: ("amount", "Amount"),
        14: ("selectivity", "SelectivityKind"),
    },
    "SelectivityKind": _typed("selectivity"),
    "Analysis": {**_typed("analysis"), 4: ("is_of_isolated_species", "bool")},
    "Provenance": {
        4: ("doi", "string"),
        5: ("patent", "string"),
        6: ("publication_url", "string"),
        10: ("is_mined", "bool"),
    },
    "Time": _quantity("time"),
    "Mass": _quantity("mass"),
    "Moles": _quantity("moles"),
    "Volume": _quantity("volume"),
    "Pressure": _quantity("pressure"),
    "Temperature": _quantity("temperature"),
    "Percentage": _quantity(),
    "FloatValue": _quantity(),
}


def decode_reaction(data: bytes) -> dict[str, Any]:
    """The fields of :data:`_MESSAGES` of a serialized ``ord.Reaction``; ``ValueError`` when
    *data* is not one."""
    return _decode("Reaction", data)


def _decode(message: str, data: bytes) -> dict[str, Any]:
    fields = _MESSAGES[message]
    found: dict[str, Any] = {}
    for number, wire, raw in _wire(data):
        if number not in fields:
            continue
        name, kind = fields[number]
        base = kind.rstrip("[]{}")
        if wire != _WIRE_TYPES.get(base.split()[0], 2):
            raise ValueError(f"not an ORD reaction: {message}.{name} has wire type {wire}")
        if kind.endswith("{}"):
            entry = {n: value for n, wire, value in _wire(raw) if wire == 2}
            key = entry.get(1, b"").decode("utf-8", "replace")
            found.setdefault(name, {})[key] = _decode(base, entry.get(2, b""))
        elif kind.endswith("[]"):
            found.setdefault(name, []).append(_decode(base, raw))
        elif base in _MESSAGES:
            # a message field given twice is merged, as protobuf does
            found[name] = {**found.get(name, {}), **_decode(base, raw)}
        else:
            found[name] = _scalar(base, raw)
    return found


#: The wire type of each scalar kind; strings and messages are length-delimited (2).
_WIRE_TYPES = {"bool": 0, "enum": 0, "float": 5}


def _scalar(kind: str, raw: Any) -> Any:
    if kind == "string":
        return raw.decode("utf-8", "replace")
    if kind == "bool":
        return bool(raw)
    if kind == "float":
        return _shortest(raw)
    names = _ENUMS[kind.removeprefix("enum ")]
    return names[raw] if raw < len(names) else f"UNKNOWN_{raw}"


def _shortest(raw: bytes) -> float:
    """A 32-bit float as the shortest decimal that stores as the same 32 bits: 87.3, not
    87.30000305175781."""
    value = struct.unpack("<f", raw)[0]
    for digits in range(6, 9):
        short = float(f"{value:.{digits}g}")
        try:
            if struct.pack("<f", short) == raw:
                return short
        except OverflowError:
            continue
    return value


def _wire(data: bytes) -> Iterator[tuple[int, int, Any]]:
    """(field number, wire type, value) of each field of a message: an int for a varint, bytes
    for the others."""
    at = 0
    while at < len(data):
        tag, at = _varint(data, at)
        number, wire = tag >> 3, tag & 7
        if wire == 0:
            value, at = _varint(data, at)
            yield number, wire, value
            continue
        if wire == 2:
            size, at = _varint(data, at)
        elif wire in (1, 5):
            size = 8 if wire == 1 else 4
        else:
            raise ValueError(f"not an ORD reaction: wire type {wire}")
        if at + size > len(data):
            raise ValueError("not an ORD reaction: the record is cut short")
        yield number, wire, data[at : at + size]
        at += size


def _varint(data: bytes, at: int) -> tuple[int, int]:
    value = 0
    for shift in range(0, 70, 7):
        if at >= len(data):
            raise ValueError("not an ORD reaction: the record is cut short")
        byte = data[at]
        at += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, at
    raise ValueError("not an ORD reaction: a number of more than 10 bytes")
