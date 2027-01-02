"""openLCA data as Brightway datasets: olca-schema 2 JSON-LD, and the matrices of a library.

:func:`convert` takes a JSON-LD package and the openLCA library it links to, and returns plain
dictionaries in the form bw2data writes; it needs neither Brightway nor bw2io. It changes no
value: it converts units, signs and the file format, and applies the allocation the data
specify. What does not resolve is an error in the list :class:`ImportRefused` carries, and what
a reader should know about the result is a finding of :class:`Conversion` (ADR 0133).

**An openLCA library** keeps its exchanges out of the JSON-LD: each process of its ``meta.zip``
holds its quantitative reference only. The inputs are the technosphere matrix ``A.npz``, the
elementary flows the intervention matrix ``B.npz``, with the processes and flows of their rows
and columns in ``index_A.bin`` and ``index_B.bin`` (protocol buffers). Both are in the flows'
reference units, outputs positive and inputs negative.

**Signs.** As Brightway has ecoinvent 3: a treatment process produces -1 of the waste it takes
in, and the process that makes the waste has a technosphere exchange of a negative amount. An
avoided product is a technosphere exchange of a negative amount too. An elementary flow is
positive in its own direction (a resource taken, an emission released), so carbon dioxide that
is taken up as an *emission* flow is a negative emission.

**Cut-offs.** A product or waste exchange without a provider is a cut-off. It is not dropped:
it becomes a biosphere exchange with a node of type ``inventory indicator`` for its flow
(categories ``("cut-off", "product" | "waste")``), so an inventory shows it, as openLCA's does.

The archives are untrusted: read as data, in memory, each member and their sum up to a limit;
nothing is extracted, unpickled or evaluated (an exchange's formula is ignored, its amount is
the evaluated one).
"""

from __future__ import annotations

import io
import json
import math
import zipfile
import zlib
from collections import Counter
from collections.abc import Collection, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from chemeascode.foundation.findings import Finding, Level

#: Limits on what is read from an archive: members, bytes of one member, bytes in all.
MAX_MEMBERS = 50_000
MAX_MEMBER = 64 * 1024 * 1024
MAX_TOTAL = 512 * 1024 * 1024

#: openLCA's unit names -> Brightway's. A unit without one keeps its own name.
UNITS = {
    "kg": "kilogram",
    "MJ": "megajoule",
    "kWh": "kilowatt hour",
    "m": "meter",
    "m2": "square meter",
    "m2*a": "square meter-year",
    "m3": "cubic meter",
    "kBq": "kilo Becquerel",
    "Item(s)": "unit",
    "t*km": "ton kilometer",
}

#: Allocation factors of a process sum to 1 within this (published factors are rounded).
SUM_TOLERANCE = 1e-3

_KINDS = ("flows", "flow_properties", "unit_groups", "locations", "processes")
_ELEMENTARY, _PRODUCT, _WASTE = "ELEMENTARY_FLOW", "PRODUCT_FLOW", "WASTE_FLOW"


class ImportRefused(ValueError):
    """The data cannot be imported as they are; ``findings`` lists why."""

    def __init__(self, findings: list[Finding]) -> None:
        super().__init__(f"{len(findings)} problem(s)")
        self.findings = findings


@dataclass
class Conversion:
    """Two Brightway databases, code -> dataset, and what there is to know about them."""

    activities: dict[str, dict[str, Any]]
    flows: dict[str, dict[str, Any]]
    findings: list[Finding]
    #: processes, activities, biosphere flows, cut-off flows, exchanges.
    counts: dict[str, int]


def _refuse(file: str, message: str, hint: str = "download it again") -> ImportRefused:
    return ImportRefused([Finding(file, "error", "cheme.lca-import-file", message, hint=hint)])


class Archive:
    """A zip read member by member in memory, within the limits above."""

    def __init__(self, source: Path | bytes, name: str) -> None:
        self.name = name
        self._read = 0
        try:
            self._zip = zipfile.ZipFile(io.BytesIO(source) if isinstance(source, bytes) else source)
        except (zipfile.BadZipFile, OSError) as failure:
            raise _refuse(name, f"no readable zip: {failure}") from failure
        self.members = [i.filename for i in self._zip.infolist() if not i.is_dir()]
        if len(self.members) > MAX_MEMBERS:
            self.close()
            raise _refuse(name, f"{len(self.members)} members, more than {MAX_MEMBERS}")

    def __enter__(self) -> Archive:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._zip.close()

    def read(self, member: str) -> bytes:
        limit = min(MAX_MEMBER, MAX_TOTAL - self._read)
        where = f"{self.name}!{member}"
        try:
            # the size a member declares may be wrong: the bytes read are what is counted
            with self._zip.open(member) as stream:
                data = stream.read(limit + 1)
        except KeyError as failure:
            raise _refuse(self.name, f"holds no {member}") from failure
        except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, OSError) as failure:
            # RuntimeError, NotImplementedError: an encrypted or oddly compressed member
            raise _refuse(where, f"not readable: {failure}") from failure
        if len(data) > limit:
            raise _refuse(where, "larger than the size limit of an import")
        self._read += len(data)
        return data

    def json(self, member: str) -> dict[str, Any]:
        try:
            value = json.loads(self.read(member))
        except (ValueError, RecursionError) as failure:
            raise _refuse(f"{self.name}!{member}", f"no JSON: {failure}") from failure
        if not isinstance(value, dict):
            raise _refuse(f"{self.name}!{member}", "no JSON object")
        return value


@dataclass
class Package:
    """The entities of one JSON-LD package by kind and UUID."""

    name: str
    flows: dict[str, dict] = field(default_factory=dict)
    flow_properties: dict[str, dict] = field(default_factory=dict)
    unit_groups: dict[str, dict] = field(default_factory=dict)
    locations: dict[str, dict] = field(default_factory=dict)
    processes: dict[str, dict] = field(default_factory=dict)
    #: The ids of the libraries ``openlca.json`` says it links to.
    libraries: list[str] = field(default_factory=list)


def read_package(archive: Archive) -> Package:
    """The entities :func:`convert` needs; sources, actors and attached files are not read."""
    package = Package(archive.name)
    for member in archive.members:
        kind, _, rest = member.partition("/")
        if kind not in _KINDS or "/" in rest or not rest.endswith(".json"):
            continue
        entity = archive.json(member)
        key = entity.get("@id")
        held = getattr(package, kind)
        if not isinstance(key, str) or not key or key in held:
            raise _refuse(f"{archive.name}!{member}", f"no or a repeated @id: {key!r}")
        held[key] = entity
    if "openlca.json" in archive.members:
        info = archive.json("openlca.json")
        package.libraries = [str(x.get("id")) for x in info.get("libraries") or []]
    return package


@dataclass(frozen=True)
class _Sparse:
    """A matrix in compressed columns."""

    shape: tuple[int, int]
    starts: list[int]
    rows: list[int]
    values: list[float]

    def column(self, j: int) -> Iterator[tuple[int, float]]:
        span = slice(self.starts[j], self.starts[j + 1])
        return zip(self.rows[span], self.values[span], strict=True)


def _sparse(archive: Archive, member: str) -> _Sparse:
    """A scipy-style ``.npz`` in CSC form, read with numpy alone and without pickles."""
    import numpy as np

    where = f"{archive.name}!{member}"
    with Archive(archive.read(member), where) as inner:
        arrays = {}
        for name in ("format", "shape", "indptr", "indices", "data"):
            try:
                arrays[name] = np.load(io.BytesIO(inner.read(f"{name}.npy")), allow_pickle=False)
            except (ValueError, EOFError, MemoryError) as failure:
                raise _refuse(where, f"{name} is no numpy array: {failure}") from failure
    form = arrays["format"].item()
    form = form.decode("ascii", "replace") if isinstance(form, bytes) else form
    if form != "csc" or arrays["shape"].shape != (2,):
        raise _refuse(where, f"a {form!r} matrix; only csc is read")
    rows, columns = (int(n) for n in arrays["shape"])
    starts, indices, data = arrays["indptr"], arrays["indices"], arrays["data"]
    if (
        starts.shape != (columns + 1,)
        or starts[0] != 0
        or (np.diff(starts) < 0).any()
        or indices.shape != data.shape
        or indices.shape != (int(starts[-1]),)
        or (indices.size and (indices.min() < 0 or indices.max() >= rows))
        or not np.isfinite(data).all()
    ):
        raise _refuse(where, "an inconsistent matrix")
    return _Sparse((rows, columns), starts.tolist(), indices.tolist(), data.tolist())


def _message(data: bytes) -> dict[int, Any]:
    """The fields of one protocol buffer message (varint and length-delimited ones, which is
    all an index has); of a repeated field, the list under ``-number``."""
    found: dict[int, Any] = {}
    at = 0

    def varint() -> int:
        nonlocal at
        value = shift = 0
        while True:
            if at >= len(data) or shift > 63:
                raise ValueError("a truncated message")
            byte = data[at]
            at += 1
            value |= (byte & 0x7F) << shift
            shift += 7
            if byte < 0x80:
                return value

    while at < len(data):
        tag = varint()
        number, wire = tag >> 3, tag & 7
        if wire == 0:
            value: Any = varint()
        elif wire == 2:
            size = varint()
            if at + size > len(data):
                raise ValueError("a truncated message")
            value = data[at : at + size]
            at += size
        else:
            raise ValueError(f"wire type {wire}")
        found[number] = value
        found.setdefault(-number, []).append(value)
    return found


@dataclass(frozen=True)
class _Entry:
    """A row or column of a library matrix: a process's product, or a flow (at a location)."""

    flow: str
    unit: str
    process: str = ""
    location: str = ""


def _index(archive: Archive, member: str, technosphere: bool) -> list[_Entry]:
    """``index_A.bin`` ({1: index, 2: process, 3: product}) or ``index_B.bin`` ({1: index,
    2: flow, 3: location}); of each, field 1 is the UUID, and field 5 of a flow its unit."""
    where = f"{archive.name}!{member}"
    try:
        entries = []
        for at, raw in enumerate(_message(archive.read(member)).get(-1, [])):
            entry = _message(raw)
            if entry.get(1, 0) != at:
                raise ValueError(f"entry {at} has the index {entry.get(1, 0)}")
            second, third = _message(entry.get(2, b"")), _message(entry.get(3, b""))
            flow, other = (third, second) if technosphere else (second, third)
            uuid = other.get(1, b"").decode()
            entries.append(
                _Entry(
                    flow[1].decode(),
                    flow[5].decode(),
                    process=uuid if technosphere else "",
                    location="" if technosphere else uuid,
                )
            )
    except (ValueError, KeyError, TypeError, AttributeError) as failure:
        raise _refuse(where, f"no library index as openLCA 2 writes it: {failure}") from failure
    return entries


@dataclass
class Library:
    """An openLCA library: its JSON-LD metadata and its matrices."""

    package: Package
    products: list[_Entry]
    flows: list[_Entry]
    a: _Sparse
    b: _Sparse
    #: Distribution type and its two parameters by (row, column) of ``b``, as published.
    uncertainty: dict[tuple[int, int], tuple[int, float, float]]


def read_library(archive: Archive) -> Library:
    with Archive(archive.read("meta.zip"), f"{archive.name}!meta.zip") as meta:
        package = read_package(meta)
    products = _index(archive, "index_A.bin", technosphere=True)
    flows = _index(archive, "index_B.bin", technosphere=False)
    a, b = _sparse(archive, "A.npz"), _sparse(archive, "B.npz")
    if a.shape != (len(products),) * 2 or b.shape != (len(flows), len(products)):
        raise _refuse(archive.name, f"matrices {a.shape}, {b.shape} do not fit their indices")
    uncertainty: dict[tuple[int, int], tuple[int, float, float]] = {}
    if "B_utype.npz" in archive.members:
        parts = [_sparse(archive, f"{n}.npz") for n in ("B_utype", "B_u0", "B_u1")]
        if any(p.shape != b.shape for p in parts):
            raise _refuse(archive.name, "B's uncertainties do not fit B")
        first, second = (
            {(i, j): v for j in range(p.shape[1]) for i, v in p.column(j)} for p in parts[1:]
        )
        for j in range(b.shape[1]):
            for i, kind in parts[0].column(j):
                if kind:
                    found = (int(kind), first.get((i, j), 0.0), second.get((i, j), 0.0))
                    uncertainty[i, j] = found
    return Library(package, products, flows, a, b, uncertainty)


def uncertainty_fields(published: dict[str, Any], scale: float, amount: float) -> dict | None:
    """Brightway's fields for an olca *published* uncertainty whose values are multiplied by
    *scale*, beside the converted *amount*; ``{}`` for none, None for a distribution without
    a width or that is no distribution (minimum above maximum, mode outside)."""

    def number(key: str) -> float:
        value = published.get(key)
        return float(value) if isinstance(value, (int, float)) else math.nan

    kind = published.get("distributionType")
    if kind in (None, "NO_DISTRIBUTION"):
        return {}
    if kind == "LOG_NORMAL_DISTRIBUTION":
        mean, deviation = number("geomMean") * scale, number("geomSd")
        if not (mean * amount > 0 and deviation > 1 and math.isfinite(mean * deviation)):
            return None
        fields = {"uncertainty type": 2, "loc": math.log(abs(mean)), "scale": math.log(deviation)}
        return {**fields, "negative": True} if mean < 0 else fields
    if kind == "NORMAL_DISTRIBUTION":
        mean, deviation = number("mean") * scale, number("sd") * abs(scale)
        if not (deviation > 0 and math.isfinite(mean * deviation)):
            return None
        return {"uncertainty type": 3, "loc": mean, "scale": deviation}
    if kind not in ("UNIFORM_DISTRIBUTION", "TRIANGLE_DISTRIBUTION"):
        return None
    low, high = sorted((number("minimum") * scale, number("maximum") * scale))
    if not (number("minimum") < number("maximum") and low < high and math.isfinite(high - low)):
        return None
    if kind == "UNIFORM_DISTRIBUTION":
        return {"uncertainty type": 4, "minimum": low, "maximum": high}
    mode = number("mode") * scale
    if not low <= mode <= high:
        return None
    return {"uncertainty type": 5, "loc": mode, "minimum": low, "maximum": high}


def _ref(entity: dict[str, Any], key: str) -> str:
    value = entity.get(key)
    return str(value.get("@id") or "") if isinstance(value, dict) else ""


def _name(entity: dict[str, Any], key: str) -> str:
    value = entity.get(key)
    return str(value.get("name") or value.get("@id")) if isinstance(value, dict) else "none"


@dataclass
class _Line:
    """One exchange of a process, in the reference unit of its flow."""

    raw: dict[str, Any]
    flow: str
    kind: str
    amount: float
    #: amount / the published amount
    scale: float
    avoided: bool

    @property
    def function(self) -> bool:
        """Whether the process exists for it: a product it makes, a waste it treats."""
        makes = self.raw.get("isInput") is not True
        return not self.avoided and (
            (self.kind == _PRODUCT and makes) or (self.kind == _WASTE and not makes)
        )


class _Converter:
    def __init__(
        self,
        package: Package,
        library: Library | None,
        database: str,
        biosphere: str,
        mislinked: Collection[tuple[str, str]],
        unallocated: Collection[tuple[str, str]],
    ) -> None:
        self.package, self.library = package, library
        self.database, self.biosphere = database, biosphere
        self.mislinked, self.unallocated = mislinked, unallocated
        self.findings: list[Finding] = []
        self.tally: Counter[str] = Counter()
        self.activities: dict[str, dict[str, Any]] = {}
        self.nodes: dict[str, dict[str, Any]] = {}
        #: (process, flow) -> the code of the activity that makes the product or treats the waste
        self.makers: dict[tuple[str, str], str] = {}
        self.held = {kind: self._merged(kind) for kind in _KINDS}
        self.units = {
            unit.get("@id"): (group, unit)
            for group, entity in self.held["unit_groups"].items()
            for unit in entity.get("units") or []
        }

    def _report(self, level: Level, rule: str, message: str, process: str = "", hint="") -> None:
        # a library's own problems name its archive, those of one process the process's file
        in_library = self.library is not None and (
            rule in ("library", "library-uncertainty", "empty")
            or process in self.library.package.processes
        )
        file = (self.library.package if in_library else self.package).name
        if process:
            file += f"!processes/{process}.json"
        self.findings.append(Finding(file, level, f"cheme.lca-import-{rule}", message, hint=hint))

    def _error(self, rule: str, message: str, process: str = "") -> None:
        hint = "the import changes no data: import the release as published, with its library"
        self._report("error", rule, message, process, hint)

    def _merged(self, kind: str) -> dict[str, dict]:
        merged = dict(getattr(self.package, kind))
        for key, entity in getattr(self.library.package, kind).items() if self.library else ():
            if key in merged and (kind == "processes" or merged[key] != entity):
                self._error("duplicate", f"{kind} {key} is in the package and in its library")
            merged[key] = entity
        return merged

    # -- flows ---------------------------------------------------------------------------

    def _unit(self, flow: dict[str, Any]) -> tuple[str, str]:
        """The name of *flow*'s reference unit ("" when it does not resolve), and why not."""
        for factor in flow.get("flowProperties") or []:
            if factor.get("isRefFlowProperty"):
                quantity = self.held["flow_properties"].get(_ref(factor, "flowProperty"), {})
                group = self.held["unit_groups"].get(_ref(quantity, "unitGroup"), {})
                for unit in group.get("units") or []:
                    if unit.get("isRefUnit"):
                        return str(unit.get("name") or ""), ""
                return "", f"flow property {_name(factor, 'flowProperty')} or its unit"
        return "", "no reference flow property"

    def _node(self, flow: str) -> tuple[str, str]:
        """The biosphere node of *flow*, made when it is not there yet."""
        if flow not in self.nodes:
            entity = self.held["flows"][flow]
            kind, path = entity.get("flowType"), str(entity.get("category") or "").split("/")
            unit, problem = self._unit(entity)
            if problem:
                self._error("unit", f"flow {entity.get('name')} ({flow}): {problem} not found")
            type_, categories = "inventory indicator", ("cut-off", "product")
            if kind == _WASTE:
                categories = ("cut-off", "waste")
            elif kind == _ELEMENTARY:
                direction = path[1] if len(path) > 1 else ""
                if path[0] != "Elementary flows" or direction not in ("emission", "resource"):
                    message = f"flow {entity.get('name')} ({flow}) is in {'/'.join(path)!r}"
                    self._error("flow", f"{message}, neither an emission nor a resource")
                # Brightway's own names of the compartments, which a study's emissions use
                if direction == "emission":
                    media = ["soil" if p == "ground" else p for p in path[2:3]] + path[3:]
                    type_, categories = "emission", tuple(media)
                else:
                    type_, categories = "natural resource", ("natural resource", *path[2:])
            node = {
                "name": str(entity.get("name") or ""),
                "unit": UNITS.get(unit, unit),
                "type": type_,
                "categories": categories,
                "olca category": "/".join(path),
            }
            cas = str(entity.get("cas") or "")
            if cas[:1].isdigit():
                node["CAS number"] = cas
            self.nodes[flow] = node
        return (self.biosphere, flow)

    def _to_flow(self, flow: str, output: float) -> float:
        """The signed amount of a biosphere exchange for *output* of *flow* (negative: an input):
        positive in the flow's own direction."""
        inward = self.nodes[flow]["type"] == "natural resource"
        inward = inward or self.nodes[flow]["categories"] == ("cut-off", "product")
        return -output if inward else output

    # -- processes -----------------------------------------------------------------------

    def _location(self, entity: dict[str, Any], process: str) -> dict[str, str]:
        if entity.get("location") is None:
            return {}
        name = self.held["locations"].get(_ref(entity, "location"), {}).get("name")
        if not name:
            self._error("location", f"location {_name(entity, 'location')} not found", process)
        return {"location": str(name)}

    def _line(self, raw: dict[str, Any], process: str) -> _Line | None:
        """*raw* in its flow's reference unit, or None (reported) when something is missing."""
        flow = self.held["flows"].get(_ref(raw, "flow"))
        if flow is None:
            self._error("flow", f"flow {_name(raw, 'flow')} not found", process)
            return None
        about = f"flow {flow.get('name')}"
        kind = flow.get("flowType")
        if kind not in (_ELEMENTARY, _PRODUCT, _WASTE):
            self._error("flow", f"{about}: flow type {kind!r}", process)
            return None
        quantity = _ref(raw, "flowProperty")
        group, unit = self.units.get(_ref(raw, "unit"), ("", {}))
        factors = [
            factor.get("conversionFactor")
            for factor in flow.get("flowProperties") or []
            if quantity and _ref(factor, "flowProperty") == quantity
        ]
        if not group or _ref(self.held["flow_properties"].get(quantity, {}), "unitGroup") != group:
            unit_name, property_name = _name(raw, "unit"), _name(raw, "flowProperty")
            self._error("unit", f"{about}: unit {unit_name} of {property_name} not found", process)
            return None
        values = [raw.get("amount"), unit.get("conversionFactor"), *(factors or [None])[:1]]
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in values) or not (
            values[1] and values[2]
        ):
            self._error("unit", f"{about}: no amount or factor to the reference unit", process)
            return None
        # a unit's factor is to its group's reference unit; a flow property's is its amount per
        # one of the flow's reference property
        scale = values[1] / values[2]
        avoided = raw.get("isAvoidedProduct") is True
        return _Line(raw, _ref(raw, "flow"), kind, values[0] * scale, scale, avoided)

    def _activity(self, process: str, flow: str, amount: float, code: str) -> dict[str, Any]:
        """The dataset without its exchanges other than the production of *amount*."""
        entity = self.held["processes"][process]
        documentation = entity.get("processDocumentation") or {}
        product = self.held["flows"][flow]
        unit, problem = self._unit(product)
        if problem:
            self._error("unit", f"flow {product.get('name')}: {problem} not found", process)
        found = {
            "name": str(entity.get("name") or ""),
            "reference product": str(product.get("name") or ""),
            "unit": UNITS.get(unit, unit),
            "production amount": amount,
            **self._location(entity, process),
            "comment": str(entity.get("description") or ""),
            "olca process": process,
            "olca process type": str(entity.get("processType") or ""),
            "olca category": str(entity.get("category") or ""),
            "restrictions": str(documentation.get("restrictionsDescription") or ""),
            "copyright": bool(documentation.get("isCopyrightProtected")),
            "exchanges": [{"input": (self.database, code), "amount": amount, "type": "production"}],
        }
        self.activities[code] = found
        return found

    def _functions(self, process: str, lines: list[_Line]) -> tuple[list[_Line], bool]:
        """The products (and treated wastes) *process* gets an activity for, and whether its
        burdens are split between them."""
        entity = self.held["processes"][process]
        functions = [line for line in lines if line.function]
        reference = [line for line in lines if line.raw.get("isQuantitativeReference") is True]
        if len(reference) != 1 or not reference[0].function:
            self._error("reference", "no single product or treated waste as reference", process)
            return [], False
        flows = [line.flow for line in functions]
        if len(set(flows)) < len(flows) or any(line.amount <= 0 for line in functions):
            self._error("reference", "a product twice, or of an amount not above 0", process)
            return [], False
        if len(functions) == 1:
            return functions, False
        method = entity.get("defaultAllocationMethod")
        if method == "NO_ALLOCATION":
            others = ", ".join(
                str(self.held["flows"][f]["name"]) for f in flows if f != reference[0].flow
            )
            self._report(
                "warning",
                "no-allocation",
                f"{entity.get('name')}: NO_ALLOCATION is its default, so it is not split; "
                f"{others} is kept as a cut-off",
                process,
            )
            return reference, False
        return functions, True

    def _shares(self, process: str, lines: list[_Line], functions: list[_Line]) -> dict:
        """{product flow: [share of each line]} by the default allocation method."""
        entity = self.held["processes"][process]
        method = entity.get("defaultAllocationMethod")
        named = f"{entity.get('name')}: {len(functions)} products"
        flows = [line.flow for line in functions]
        factors: dict[tuple[str, Any], float] = {}
        for factor in entity.get("allocationFactors") or []:
            if factor.get("allocationType") != method:
                continue
            exchange = factor.get("exchange")
            at = exchange.get("internalId") if isinstance(exchange, dict) else None
            value = factor.get("value")
            key = (_ref(factor, "product"), at)
            usable = isinstance(value, (int, float)) and math.isfinite(value) and key not in factors
            # a factor of 0 for a waste the process makes says nothing and is published so
            if not usable or (key[0] not in flows and value):
                self._error("allocation", f"{named}, an unusable {method} factor", process)
                return {}
            factors[key] = float(value)
        if method in ("PHYSICAL_ALLOCATION", "ECONOMIC_ALLOCATION"):
            total = sum(factors.get((flow, None), math.nan) for flow in flows)
            if not abs(total - 1) <= SUM_TOLERANCE:
                text = f"{named}, {method} factors missing or not summing to 1"
                self._error("allocation", text, process)
                return {}
            return {flow: [factors[flow, None]] * len(lines) for flow in flows}
        if method != "CAUSAL_ALLOCATION":
            self._error("allocation", f"{named} and no default allocation method", process)
            return {}
        shares: dict[str, list[float]] = {flow: [] for flow in flows}
        for line in lines:
            each = [factors.get((flow, line.raw.get("internalId")), math.nan) for flow in flows]
            if line in functions:
                each = [0.0] * len(flows)  # a product is not an input of the others
            elif not abs(sum(each) - 1) <= SUM_TOLERANCE:
                name = self.held["flows"][line.flow]["name"]
                text = f"{named}, {method} factors of {name} missing or not summing to 1"
                if (process, line.flow) not in self.unallocated or math.isnan(sum(each)):
                    self._error("allocation", text, process)
                    return {}
                hint = "applied as published; the rest of it is in no activity"
                self._report("warning", "allocation", text, process, hint)
            for flow, share in zip(flows, each, strict=True):
                shares[flow].append(share)
        return shares

    def _exchange(self, line: _Line, process: str, factor: float) -> dict[str, Any] | None:
        """The Brightway exchange of *line* times *factor* (the allocation and normalisation)."""
        raw, sign = line.raw, 1.0
        output = raw.get("isInput") is not True
        target = None
        provider = _ref(raw, "defaultProvider")
        named = f"flow {self.held['flows'][line.flow]['name']}"
        if line.kind == _ELEMENTARY:
            pass
        elif line.avoided:
            output = line.kind == _PRODUCT  # a credit, whichever way it was written down
        if line.kind != _ELEMENTARY and not line.function and raw.get("defaultProvider"):
            code = self.makers.get((provider, line.flow))
            if code is not None:
                target = (self.database, code)
            elif (process, line.flow) in self.mislinked and provider in self.held["processes"]:
                self.tally["mislinked"] += 1
                other = self.held["processes"][provider]["name"]
                text = f"{named}: its provider {other} makes no such flow; kept as a cut-off"
                self._report("warning", "provider", text, process)
            else:
                other = _name(raw, "defaultProvider")
                known = provider in self.held["processes"]
                why = "makes no such flow" if known else "not found"
                self._error("provider", f"{named}: provider {other} {why}", process)
                return None
        if target is not None:
            kind = "technosphere"
            sign = -1.0 if output else 1.0
        else:
            kind = "biosphere"
            target = self._node(line.flow)
            sign = self._to_flow(line.flow, 1.0 if output else -1.0)
            if line.kind != _ELEMENTARY:
                self.tally["cut-off"] += 1
        amount = line.amount * sign * factor
        found = {"input": target, "amount": amount, "type": kind, **self._location(raw, process)}
        if line.avoided:
            found["avoided product"] = True
        if raw.get("description"):
            found["comment"] = str(raw["description"])
        self._add_uncertainty(found, raw, line.scale * sign * factor)
        return found

    def _add_uncertainty(self, exchange: dict, raw: dict[str, Any], scale: float) -> None:
        published = raw.get("uncertainty")
        if not isinstance(published, dict) or not scale:
            return
        fields = uncertainty_fields(published, scale, exchange["amount"])
        if fields is None:
            self.tally["uncertainty"] += 1
            kept = {k: v for k, v in published.items() if k != "@type"}
            exchange["olca uncertainty"] = kept
        else:
            exchange.update(fields)

    def _package_processes(self) -> None:
        planned = []
        for process, entity in self.package.processes.items():
            lines = [self._line(raw, process) for raw in entity.get("exchanges") or []]
            if None in lines:
                continue
            functions, split = self._functions(process, lines)
            shares = self._shares(process, lines, functions) if split else {}
            if split and not shares:
                continue
            for line in functions:
                code = f"{process}_{line.flow}" if split else process
                self.makers[process, line.flow] = code
            planned.append((process, lines, functions, shares))
        # all makers are known only now
        for process, lines, functions, shares in planned:
            for function in functions:
                sign = -1.0 if function.kind == _WASTE else 1.0
                code = self.makers[process, function.flow]
                activity = self._activity(process, function.flow, sign, code)
                self._add_uncertainty(
                    activity["exchanges"][0], function.raw, sign * function.scale / function.amount
                )
                for at, line in enumerate(lines):
                    if line is function or (shares and line in functions):
                        continue
                    share = shares[function.flow][at] if shares else 1.0
                    exchange = self._exchange(line, process, share / function.amount)
                    if exchange is not None:
                        activity["exchanges"].append(exchange)

    def _library_references(self) -> None:
        """Check the library's matrices against its JSON-LD; its products become makers."""
        library = self.library
        assert library is not None
        columns: dict[str, int] = {}
        for j, entry in enumerate(library.products):
            if entry.process in columns or entry.process not in library.package.processes:
                self._error("library", f"product {j} of A: process {entry.process} not found once")
                continue
            columns[entry.process] = j
            exchanges = library.package.processes[entry.process].get("exchanges") or []
            lines = [self._line(raw, entry.process) for raw in exchanges]
            if (
                len(lines) != 1
                or lines[0] is None
                or not lines[0].function
                or lines[0].flow != entry.flow
            ):
                text = "its JSON-LD is not the one reference exchange its matrix column has"
                self._error("library", text, entry.process)
                continue
            self.makers[entry.process, entry.flow] = entry.process
        for process in library.package.processes.keys() - columns.keys():
            self._error("library", "has no column in the library's matrices", process)
        for entry in {(e.flow, e.unit) for e in (*library.products, *library.flows)}:
            flow = self.held["flows"].get(entry[0])
            if flow is None:
                self._error("flow", f"flow {entry[0]} of the library's index not found")
            elif self._unit(flow)[0] != entry[1]:
                text = f"flow {flow.get('name')}: {entry[1]} in the index is no reference unit"
                self._error("unit", text)
        for location in {e.location for e in library.flows if e.location}:
            if not self.held["locations"].get(location, {}).get("name"):
                self._error("location", f"location {location} of the library's index not found")

    def _library_processes(self) -> None:
        library = self.library
        assert library is not None
        empty = []
        for j, entry in enumerate(library.products):
            column = dict(library.a.column(j))
            waste = self.held["flows"][entry.flow]["flowType"] == _WASTE
            made = column.pop(j, 0.0)
            if not (made < 0 if waste else made > 0):
                self._error("library", f"A has {made} of its own product", entry.process)
                continue
            size = abs(made)
            activity = self._activity(entry.process, entry.flow, made / size, entry.process)
            exchanges = activity["exchanges"]
            for i, value in column.items():
                target = (self.database, library.products[i].process)
                amount = -value / size
                exchanges.append({"input": target, "amount": amount, "type": "technosphere"})
            for i, value in library.b.column(j):
                row = library.flows[i]
                target = self._node(row.flow)
                amount = self._to_flow(row.flow, value / size)
                exchange = {"input": target, "amount": amount, "type": "biosphere"}
                if row.location:
                    exchange["location"] = self.held["locations"][row.location]["name"]
                if self.nodes[row.flow]["type"] == "inventory indicator":
                    self.tally["cut-off"] += 1
                if (i, j) in library.uncertainty:
                    kind, first, second = library.uncertainty[i, j]
                    exchange["olca uncertainty"] = {"type": kind, "u0": first, "u1": second}
                    self.tally["library uncertainty"] += 1
                exchanges.append(exchange)
            if len(exchanges) == 1:
                empty.append(activity["name"])
        if empty:
            text = f"{len(empty)} library processes have no input and no flow as published"
            self._report("warning", "empty", f"{text}: {'; '.join(sorted(empty))}")

    def run(self) -> Conversion:
        if self.library is not None:
            self._library_references()
        for flow, entity in self.held["flows"].items():
            if entity.get("flowType") == _ELEMENTARY:
                self._node(flow)
        self._package_processes()
        # with an unresolved row or column the library's own exchanges cannot be built
        if self.library is not None and not self._errors():
            self._library_processes()
        if self._errors():
            raise ImportRefused(self._errors())
        self._notes()
        cut_off = sum(n["type"] == "inventory indicator" for n in self.nodes.values())
        counts = {
            "processes": len(self.held["processes"]),
            "activities": len(self.activities),
            "biosphere flows": len(self.nodes) - cut_off,
            "cut-off flows": cut_off,
            "exchanges": sum(len(a["exchanges"]) for a in self.activities.values()),
        }
        return Conversion(self.activities, self.nodes, self.findings, counts)

    def _errors(self) -> list[Finding]:
        return [f for f in self.findings if f.level == "error"]

    def _notes(self) -> None:
        if count := self.tally["cut-off"]:
            text = f"{count} product and waste exchanges have no provider: kept as cut-offs"
            self._report("info", "cut-off", text, hint="they carry no upstream burden")
        if count := self.tally["uncertainty"]:
            text = f"{count} exchanges have a distribution of no width or contradictory bounds"
            hint = "no distribution is set; the published one is in `olca uncertainty`"
            self._report("info", "uncertainty", text, hint=hint)
        if count := self.tally["library uncertainty"]:
            text = f"{count} library exchanges have uncertainty parameters on another basis"
            hint = "no distribution is set; the published ones are in `olca uncertainty`"
            self._report("warning", "library-uncertainty", text, hint=hint)


def convert(
    package: Package,
    library: Library | None,
    database: str,
    biosphere: str,
    *,
    mislinked: Collection[tuple[str, str]] = (),
    unallocated: Collection[tuple[str, str]] = (),
) -> Conversion:
    """*package* and *library* as the Brightway databases *database* and *biosphere*. Raises
    :class:`ImportRefused` with every problem found.

    Two defects of a release may be named, as (process, flow) UUIDs; both are then kept as
    published and reported, and any other one is an error: *mislinked*, an exchange whose
    provider does not make its flow (kept as a cut-off), and *unallocated*, an exchange whose
    causal factors do not sum to 1.
    """
    return _Converter(package, library, database, biosphere, mislinked, unallocated).run()
