"""The shared lists as cheme-as-code's lists (ADR 0081): the mapping both ways.

A plant's equipment, line, instrument and special-item lists may be written in the shared formats
(``pac/equipment-list``, ``pac/line-list``, ``pac/instrument-list``,
``pac/special-item-list``) at their conventional paths; the ``schema:`` header says which. The
tools keep cheme-as-code's models (``EquipmentList``, ``LineList``, ...): :func:`cheme_lists` maps
the shared data to them, and :func:`shared_entry` maps a cheme-as-code entry to its shared form for
``cheme migrate --to plant-formats``.

The mapping is exact both ways for every cheme-as-code entry: what the shared format has no place
for, or spells so that the way back would differ, goes under the entry's ``x-cheme`` key as the
cheme-as-code value (:func:`shared_entry` computes it by mapping back), and :func:`cheme_lists`
applies it last.

Only the unit grammar and the format check come from plant-formats (through
:mod:`chemeascode.integrations.plant_formats`, imported inside the functions).
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

#: cheme-as-code's list kind -> (the shared format's name, the key of its entries).
FORMATS = {
    "equipment": ("equipment-list", "equipment"),
    "lines": ("line-list", "lines"),
    "instruments": ("instrument-list", "instruments"),
    "piping_items": ("special-item-list", "special_items"),
}
#: The key of a shared list's tool data for cheme-as-code.
TOOL_KEY = "x-cheme"
#: The id prefix of each kind's shared ids.
_PREFIX = {"equipment": "eq", "lines": "ln", "instruments": "in", "piping_items": "sp"}
#: cheme-as-code's line-end words -> the shared boundary, and back (the first spelling of each).
BOUNDARIES = {
    "BL": "battery_limit",
    "B/L": "battery_limit",
    "ATM": "atmosphere",
    "ATMOSPHERE": "atmosphere",
    "DRAIN": "drain",
    "TANKER": "road_tanker",
}
_BOUNDARY_WORD = {
    "battery_limit": "BL",
    "atmosphere": "ATM",
    "drain": "DRAIN",
    "road_tanker": "TANKER",
}
#: cheme-as-code's support words that the shared ``support type`` spells otherwise.
_SUPPORT = {"base_plate": "baseplate"}
_SUPPORT_BACK = {v: k for k, v in _SUPPORT.items()}
#: The shared ``support type`` values cheme-as-code reads (the rest stay under ``x-cheme``).
_CHEME_SUPPORTS = {"skirt", "legs", "saddles", "base_plate", "none"}
#: A standard atmosphere, bar: an absolute pressure is read as gauge by subtracting it.
ATMOSPHERE_BAR = 1.01325
#: A line end that reads as a tag (an unlisted item) rather than words (a utility header).
_TAG_LIKE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9]*(?:[-/.][A-Za-z0-9]+)*$")


@dataclass
class Problem:
    """A value of a shared list cheme-as-code could not read: where (the data path) and why."""

    kind: str
    path: tuple[Any, ...]
    message: str
    hint: str


@dataclass
class Read:
    """The shared lists read as cheme-as-code data, by kind, and what could not be read."""

    data: dict[str, dict[str, Any]] = field(default_factory=dict)
    problems: list[Problem] = field(default_factory=list)


def format_of(kind: str) -> str:
    return FORMATS[kind][0]


def entries_key(kind: str) -> str:
    return FORMATS[kind][1]


def shared_id(kind: str, tag: str, taken: set[str]) -> str:
    """A readable shared id for *tag* (``eq_f1101`` of ``F-1101``), unique in *taken*."""
    joiner = "" if kind == "equipment" else "_"
    body = re.sub(r"[^a-z0-9]+", joiner, str(tag).lower()).strip("_") or "item"
    if not body[0].isalpha():
        body = f"n{body}"
    candidate = f"{_PREFIX[kind]}_{body}"
    found, n = candidate, 1
    while found in taken:
        n += 1
        found = f"{candidate}_{n}"
    taken.add(found)
    return found


# ---- quantities --------------------------------------------------------------------------------

#: cheme-as-code's unit of a field kind, as the shared unit that needs no conversion.
_CANONICAL = {"barg": "bar{g}", "degC": "Cel", "m": "m", "t": "t"}


def to_number(value: Any, target: str) -> tuple[float | None, str | None]:
    """A shared quantity in cheme-as-code's unit *target* (``barg``, ``degC``, ``m``, ``t``):
    ``(number, None)``, or ``(None, why)`` when it is no quantity cheme-as-code reads. A
    quantity in the target's own unit is taken as written, so a round trip keeps its digits."""
    from chemeascode.integrations.plant_formats import parse_unit

    if not isinstance(value, Mapping) or "value" not in value or "unit" not in value:
        return None, "it is no quantity ({value, unit})"
    number, unit = value["value"], str(value["unit"])
    if isinstance(number, bool) or not isinstance(number, (int, float)):
        return None, f"its value {number!r} is no number"
    if unit == _CANONICAL[target]:
        return number, None
    parsed, why = parse_unit(unit)
    if parsed is None:
        return None, why
    si = parsed.to_si(float(number))
    dimension = {
        "barg": "pressure",
        "degC": "temperature",
        "m": "length",
        "t": "mass",
    }[target]
    from chemeascode.integrations.plant_formats import unit_dimension

    if unit_dimension(parsed) != dimension:
        return None, f"{unit!r} is no unit of {dimension}"
    if target == "barg":
        reference = parsed.pressure_reference
        if reference is None:
            return None, f"{unit!r} says neither gauge {{g}} nor absolute {{a}}"
        return (si / 1e5 - ATMOSPHERE_BAR if reference == "absolute" else si / 1e5), None
    if target == "degC":
        return si - 273.15, None
    if target == "t":
        return si / 1000.0, None
    return si, None


# ---- shared -> cheme-as-code -------------------------------------------------------------------


def _text(value: Any) -> str | None:
    return None if value is None else str(value)


class _Reader:
    """Reads the entries of the shared lists, with the ids of every list for line ends."""

    def __init__(self, data: Mapping[str, Mapping[str, Any] | None], resolve: Callable[[str], Any]):
        self.data = data
        self.resolve = resolve
        self.problems: list[Problem] = []
        self.tags: dict[str, str] = {}  # every shared id -> the tag or line number it stands for
        for kind, document in data.items():
            tag_field = {"lines": "LineNumber", "instruments": "tag"}.get(kind, "TagName")
            for item in (document or {}).get(entries_key(kind)) or []:
                if isinstance(item, Mapping) and isinstance(item.get("id"), str):
                    tag = self.value(item.get(tag_field))
                    if isinstance(tag, (str, int, float)) and not isinstance(tag, bool):
                        self.tags[item["id"]] = str(tag)

    def value(self, value: Any) -> Any:
        """*value*, or what its ``{ref}`` names (references to references followed)."""
        for _ in range(8):
            if (
                isinstance(value, Mapping)
                and set(value) == {"ref"}
                and isinstance(value["ref"], str)
            ):
                value = self.resolve(value["ref"])
            else:
                break
        return value

    def number(self, kind: str, where: tuple[Any, ...], value: Any, target: str) -> float | None:
        value = self.value(value)
        if value is None:
            return None
        if isinstance(value, Mapping) and set(value) == {"ref"}:
            self.problems.append(
                Problem(
                    kind,
                    where,
                    f"the reference {value['ref']} does not resolve",
                    "fix the reference",
                )
            )
            return None
        number, why = to_number(value, target)
        if why is not None:
            self.problems.append(
                Problem(
                    kind,
                    where,
                    f"not read: {why}",
                    f"write a quantity cheme-as-code reads (in {_CANONICAL[target]})",
                )
            )
        return number

    def end(self, kind: str, where: tuple[Any, ...], value: Any) -> str:
        value = self.value(value)
        if value is None:
            return ""
        if isinstance(value, Mapping):
            boundary, description = value.get("boundary"), value.get("description")
            if description:
                return str(description)
            return _BOUNDARY_WORD.get(str(boundary), str(boundary))
        text = str(value)
        if text in _BOUNDARY_WORD:
            return _BOUNDARY_WORD[text]
        if text == "utility_header":
            return "utility header"
        if text in self.tags:
            return self.tags[text]
        self.problems.append(
            Problem(
                kind,
                where,
                f"{text!r} is no id of the plant's shared lists",
                "name a listed item, line or special item by its id",
            )
        )
        return text

    def equipment(self, item: Mapping[str, Any], i: int) -> dict[str, Any]:
        where = ("equipment", i)
        out: dict[str, Any] = {
            "tag": _text(self.value(item.get("TagName"))),
            "type": _text(self.value(item.get("type"))) or "",
            "service": _text(self.value(item.get("EquipmentDescription"))) or "",
            "sheet": _text(self.value(item.get("sheet"))),
            "design_pressure_barg": self.number(
                "equipment",
                (*where, "UpperLimitDesignPressure"),
                item.get("UpperLimitDesignPressure"),
                "barg",
            ),
            "material": _text(self.value(item.get("MaterialOfConstructionCode"))),
            "notes": _text(item.get("note")) or "",
        }
        upper = item.get("UpperLimitDesignTemperature")
        field_name = (
            "UpperLimitDesignTemperature" if upper is not None else "LowerLimitDesignTemperature"
        )
        out["design_temperature_degc"] = self.number(
            "equipment", (*where, field_name), item.get(field_name), "degC"
        )
        out["dimensions"] = self.dimensions(item.get("dimensions"), (*where, "dimensions"))
        return out

    def dimensions(self, value: Any, where: tuple[Any, ...]) -> dict[str, Any] | None:
        if not isinstance(value, Mapping):
            return None
        out: dict[str, Any] = {}
        for shared, cheme, target in (
            ("outside diameter", "diameter", "m"),
            ("height", "height", "m"),
            ("length", "length", "m"),
            ("width", "width", "m"),
            ("dry weight", "weight", "t"),
            ("lift weight", "lift_weight", "t"),
        ):
            if value.get(shared) is not None:
                out[cheme] = self.number("equipment", (*where, shared), value[shared], target)
        if value.get("head type") is not None:
            out["head"] = str(value["head type"])
        support = value.get("support type")
        if support is not None:
            back = _SUPPORT_BACK.get(str(support), str(support))
            if back in _CHEME_SUPPORTS:
                out["support"] = back
        if value.get("orientation") is not None:
            out["orientation"] = str(value["orientation"])
        if value.get("source"):
            out["source"] = str(value["source"])
        if value.get("provenance") == "assumed":
            out["assumed"] = True
        return out or None

    def line(self, item: Mapping[str, Any], i: int) -> dict[str, Any]:
        where = ("lines", i)
        fluid = _text(item.get("service")) or _text(self.value(item.get("FluidCode")))
        return {
            "number": _text(self.value(item.get("LineNumber"))),
            "from": self.end("lines", (*where, "from"), item.get("from")),
            "to": self.end("lines", (*where, "to"), item.get("to")),
            "nominal_diameter": _text(self.value(item.get("NominalDiameterRepresentation"))),
            "pressure_class": _text(self.value(item.get("PipingClassCode"))),
            "fluid": fluid,
            "insulation": _text(self.value(item.get("InsulationType"))),
            "sheet": _text(self.value(item.get("sheet"))),
            "notes": _text(item.get("note")) or "",
            "segments": [
                {
                    "number": _text(self.value(s.get("SegmentNumber"))),
                    "nominal_diameter": _text(self.value(s.get("NominalDiameterRepresentation"))),
                    "notes": _text(s.get("note")) or "",
                }
                for s in item.get("segments") or []
                if isinstance(s, Mapping)
            ],
        }

    def instrument(self, item: Mapping[str, Any], i: int) -> dict[str, Any]:
        return {
            "tag": _text(self.value(item.get("tag"))),
            "service": _text(item.get("service")) or "",
            "sheet": _text(self.value(item.get("sheet"))),
            "notes": _text(item.get("note")) or "",
        }

    def special_item(self, item: Mapping[str, Any], i: int) -> dict[str, Any]:
        where = ("special_items", i)
        line = self.value(item.get("line"))
        return {
            "tag": _text(self.value(item.get("TagName"))),
            "type": _text(self.value(item.get("type"))) or "",
            "line": self.tags.get(str(line), str(line)) if line is not None else None,
            "sheet": _text(self.value(item.get("sheet"))),
            "set_pressure_barg": self.number(
                "piping_items", (*where, "set pressure"), item.get("set pressure"), "barg"
            ),
            "notes": _text(item.get("note")) or "",
        }

    def read(self, kind: str) -> dict[str, Any] | None:
        document = self.data.get(kind)
        if document is None:
            return None
        convert = {
            "equipment": self.equipment,
            "lines": self.line,
            "instruments": self.instrument,
            "piping_items": self.special_item,
        }[kind]
        items = []
        for i, item in enumerate(document.get(entries_key(kind)) or []):
            if not isinstance(item, Mapping):
                continue
            items.append(apply_tool_data(convert(item, i), item.get(TOOL_KEY)))
        cheme_key = "piping_items" if kind == "piping_items" else entries_key(kind)
        return {cheme_key: items}


def apply_tool_data(entry: dict[str, Any], tool: Any) -> dict[str, Any]:
    """*entry* with the ``x-cheme`` values of its shared entry applied last: a mapping value
    (``dimensions``) merges key by key, any other replaces; a key whose value ends up None is
    left out, so the model's default applies."""
    if isinstance(tool, Mapping):
        for key, value in tool.items():
            if isinstance(value, Mapping) and isinstance(entry.get(key), Mapping):
                merged = dict(entry[key])
                merged.update(value)
                entry[key] = merged
            else:
                entry[key] = copy.deepcopy(value)
    return _drop_none(entry)


def _drop_none(entry: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for key, value in entry.items():
        if isinstance(value, Mapping):
            value = {k: v for k, v in value.items() if v is not None}
        if value is not None:
            out[key] = value
    return out


def cheme_lists(
    data: Mapping[str, Mapping[str, Any] | None], resolve: Callable[[str], Any] | None = None
) -> Read:
    """The shared lists *data* (kind -> the parsed shared document) as cheme-as-code's list data,
    with what could not be read. *resolve* reads a ``{ref}`` (None: none resolves)."""

    def unresolved(text: str) -> Any:
        return {"ref": text}

    reader = _Reader(data, resolve or unresolved)
    read = Read()
    for kind in data:
        found = reader.read(kind)
        if found is not None:
            read.data[kind] = found
    read.problems = reader.problems
    return read


# ---- cheme-as-code -> shared ------------------------------------------------------------------


@dataclass
class SharedEntry:
    """One cheme-as-code entry in its shared form: ``(key, value)`` pairs in order, each value
    either a plain value or a ``Source`` (a cheme-as-code value kept as written), and the
    cheme-as-code keys each pair comes from (for its comment)."""

    fields: list[tuple[str, Any, tuple[str, ...]]] = field(default_factory=list)

    def add(self, key: str, value: Any, *sources: str) -> None:
        self.fields.append((key, value, sources))

    def data(self) -> dict[str, Any]:
        return {key: _plain(value) for key, value, _ in self.fields}


@dataclass(frozen=True)
class Source:
    """A cheme-as-code value written as it is in the source file (its YAML text kept)."""

    value: Any
    text: str | None = None


@dataclass(frozen=True)
class SharedQuantity:
    """A quantity whose value is a cheme-as-code value written as it is."""

    value: Source
    unit: str
    provenance: str | None = None


def _plain(value: Any) -> Any:
    if isinstance(value, Source):
        return value.value
    if isinstance(value, SharedQuantity):
        out = {"value": value.value.value, "unit": value.unit}
        if value.provenance:
            out["provenance"] = value.provenance
        return out
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def _end_value(text: str, ids: Mapping[str, str]) -> Any:
    """A cheme-as-code line end in its shared form: an id, a boundary, a described utility header;
    None when it reads as an unlisted tag (kept under ``x-cheme``)."""
    stripped = text.strip()
    if stripped.upper() in BOUNDARIES:
        return BOUNDARIES[stripped.upper()]
    if stripped in ids:
        return ids[stripped]
    if not stripped or _TAG_LIKE.match(stripped):
        return None
    return {"boundary": "utility_header", "description": stripped}


def shared_entry(
    kind: str,
    entry: Mapping[str, Any],
    texts: Mapping[str, str],
    ids: Mapping[str, Mapping[str, str]],
    own_id: str,
) -> SharedEntry:
    """The shared form of the cheme-as-code *entry* of *kind*. *texts* holds the YAML text of its
    scalar values as written (key, or ``dimensions.<key>``), *ids* each kind's tag -> shared id.
    The fields without a shared place, and every value the way back would read otherwise, are
    left to :func:`tool_data`."""
    out = SharedEntry()
    out.add("id", own_id)

    def src(key: str) -> Source:
        return Source(entry[key], texts.get(key))

    if kind == "equipment":
        out.add("TagName", src("tag"), "tag")
        if entry.get("type"):
            out.add("type", src("type"), "type")
        if entry.get("service"):
            out.add("EquipmentDescription", src("service"), "service")
        if entry.get("sheet") is not None:
            out.add("sheet", src("sheet"), "sheet")
        if _is_number(entry.get("design_pressure_barg")):
            out.add(
                "UpperLimitDesignPressure",
                SharedQuantity(src("design_pressure_barg"), "bar{g}"),
                "design_pressure_barg",
            )
        temperature = entry.get("design_temperature_degc")
        if _is_number(temperature):
            # below 0 C cheme-as-code's one design temperature is the minimum (cryogenic items)
            name = (
                "LowerLimitDesignTemperature"
                if float(temperature) < 0
                else "UpperLimitDesignTemperature"
            )
            out.add(
                name,
                SharedQuantity(src("design_temperature_degc"), "Cel"),
                "design_temperature_degc",
            )
        if entry.get("material") is not None:
            out.add("MaterialOfConstructionCode", src("material"), "material")
        if entry.get("notes"):
            out.add("note", src("notes"), "notes")
        dimensions = entry.get("dimensions")
        if isinstance(dimensions, Mapping):
            shared_dims: dict[str, Any] = {}
            if dimensions.get("assumed") is True:
                shared_dims["provenance"] = "assumed"
            if dimensions.get("source"):
                shared_dims["source"] = Source(dimensions["source"], texts.get("dimensions.source"))
            for cheme, shared, unit in (
                ("diameter", "outside diameter", "m"),
                ("height", "height", "m"),
                ("length", "length", "m"),
                ("width", "width", "m"),
                ("weight", "dry weight", "t"),
                ("lift_weight", "lift weight", "t"),
            ):
                if _is_number(dimensions.get(cheme)):
                    shared_dims[shared] = SharedQuantity(
                        Source(dimensions[cheme], texts.get(f"dimensions.{cheme}")), unit
                    )
            if dimensions.get("head") is not None:
                shared_dims["head type"] = Source(dimensions["head"], texts.get("dimensions.head"))
            support = dimensions.get("support")
            if support is not None and support != "none":
                shared_dims["support type"] = _SUPPORT.get(str(support), str(support))
            if dimensions.get("orientation") is not None:
                shared_dims["orientation"] = Source(
                    dimensions["orientation"], texts.get("dimensions.orientation")
                )
            if shared_dims:
                out.add("dimensions", shared_dims, "dimensions")
    elif kind == "lines":
        number = str(entry.get("number"))
        out.add("LineNumber", src("number"), "number")
        prefix = number.split("-", 1)[0]
        if "-" in number and re.fullmatch(r"[A-Z]+", prefix):
            out.add("FluidCode", prefix)
        for key, shared in (
            ("nominal_diameter", "NominalDiameterRepresentation"),
            ("pressure_class", "PipingClassCode"),
            ("insulation", "InsulationType"),
        ):
            if entry.get(key) is not None:
                out.add(shared, src(key), key)
        for side in ("from", "to"):
            if entry.get(side) is not None:
                shared_end = _end_value(str(entry[side]), _all_ids(ids))
                if shared_end is not None:
                    out.add(side, shared_end, side)
        if entry.get("sheet") is not None:
            out.add("sheet", src("sheet"), "sheet")
        if entry.get("fluid") is not None:
            out.add("service", src("fluid"), "fluid")
        if entry.get("notes"):
            out.add("note", src("notes"), "notes")
        segments = []
        for segment in entry.get("segments") or []:
            if not isinstance(segment, Mapping):
                continue
            shared_segment: dict[str, Any] = {}
            if segment.get("number") is not None:
                shared_segment["SegmentNumber"] = str(segment["number"])
            if segment.get("nominal_diameter") is not None:
                shared_segment["NominalDiameterRepresentation"] = str(segment["nominal_diameter"])
            if segment.get("notes"):
                shared_segment["note"] = str(segment["notes"])
            segments.append(shared_segment)
        if segments:
            out.add("segments", segments, "segments")
    elif kind == "instruments":
        out.add("tag", src("tag"), "tag")
        if entry.get("service"):
            out.add("service", src("service"), "service")
        if entry.get("sheet") is not None:
            out.add("sheet", src("sheet"), "sheet")
        if entry.get("notes"):
            out.add("note", src("notes"), "notes")
    elif kind == "piping_items":
        out.add("TagName", src("tag"), "tag")
        if entry.get("type"):
            out.add("type", src("type"), "type")
        line = entry.get("line")
        if line is not None and str(line) in ids.get("lines", {}):
            out.add("line", ids["lines"][str(line)], "line")
        if entry.get("sheet") is not None:
            out.add("sheet", src("sheet"), "sheet")
        if _is_number(entry.get("set_pressure_barg")):
            out.add(
                "set pressure",
                SharedQuantity(src("set_pressure_barg"), "bar{g}"),
                "set_pressure_barg",
            )
        if entry.get("notes"):
            out.add("note", src("notes"), "notes")
    return out


def _all_ids(ids: Mapping[str, Mapping[str, str]]) -> dict[str, str]:
    """Every tag -> shared id a line end may name: equipment and special items before lines."""
    found: dict[str, str] = {}
    for kind in ("lines", "piping_items", "equipment"):
        found.update(ids.get(kind, {}))
    return found


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def tool_data(
    kind: str,
    entry: Mapping[str, Any],
    shared: SharedEntry,
    ids: Mapping[str, Mapping[str, str]],
    dump: Callable[[str, Mapping[str, Any]], dict[str, Any] | None],
) -> dict[str, Any]:
    """The ``x-cheme`` values that make the way back exact: each cheme-as-code value (after its
    model, *dump* the model dump of an entry, None if it does not validate) that mapping
    *shared* back would read otherwise. A mapping value (``dimensions``) differs key by key."""
    original = dump(kind, entry)
    if original is None:
        return {}
    data = {"equipment": {}, "lines": {}, "instruments": {}, "piping_items": {}}
    key = entries_key(kind)
    data[kind] = {key: [shared.data()]}
    # every id resolves to its tag on the way back
    tags = {shared_id: tag for k in ids for tag, shared_id in ids[k].items()}
    reader = _Reader({kind: data[kind]}, lambda text: {"ref": text})
    reader.tags.update(tags)
    back = reader.read(kind)
    cheme_key = "piping_items" if kind == "piping_items" else key
    back_entry = (back or {}).get(cheme_key, [{}])[0]
    back_dump = dump(kind, back_entry) or {}
    differs: dict[str, Any] = {}
    for name, value in original.items():
        other = back_dump.get(name)
        if value == other:
            continue
        if isinstance(value, Mapping) and isinstance(other, Mapping):
            inner = {k: v for k, v in value.items() if other.get(k) != v}
            inner.update({k: None for k in other if k not in value})
            differs[name] = inner
        else:
            differs[name] = value
    return differs
