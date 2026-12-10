"""The shared lists as cheme-as-code's lists (ADR 0095): the mapping both ways.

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
    "BATTERY LIMIT": "battery_limit",
    "BATTERYLIMIT": "battery_limit",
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
#: The shared boundaries: a described one reads as its description.
_BOUNDARIES = {*_BOUNDARY_WORD, "utility_header"}
#: The words of a described line end -> its shared boundary, in this order: where a line ends
#: comes before what it carries (a steam silencer vents to the atmosphere, a condensate drain is a
#: drain, an N2 tanker a tanker), and an end no word names is at the battery limit. Each entry is
#: matched as whole words, any case, the end's punctuation as spaces (``BL (site N2)``).
END_WORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("atmosphere", ("atmosphere", "atm", "vent to atmosphere", "silencer")),
    ("drain", ("drain", "drains", "sewer", "ows", "cds", "oily water")),
    ("road_tanker", ("tanker", "truck")),
    (
        "utility_header",
        (
            # cooling water, steam and condensate
            "cw", "cws", "cwr", "cooling water", "steam", "lps", "mps", "hps", "ls", "ms",
            "bfw", "boiler feed water", "condensate", "lcr", "mcr",
            # gases, air, flare
            "n2", "nitrogen", "instrument air", "plant air", "ia", "pa", "fuel gas", "flare",
            # water
            "fire water", "demin", "demineralised", "demineralized", "dmw", "pw",
            # a header and its users
            "header", "users",
        ),
    ),
)  # fmt: skip
#: cheme-as-code's support words that the shared ``support type`` spells otherwise.
_SUPPORT = {"base_plate": "baseplate"}
_SUPPORT_BACK = {v: k for k, v in _SUPPORT.items()}
#: The shared ``support type`` values cheme-as-code reads (the rest stay under ``x-cheme``).
_CHEME_SUPPORTS = {"skirt", "legs", "saddles", "base_plate", "none"}
#: A standard atmosphere, bar: an absolute pressure is read as gauge by subtracting it.
ATMOSPHERE_BAR = 1.01325
#: A line end that reads as a tag (an unlisted item) rather than words (a described boundary).
_TAG_LIKE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9]*(?:[-/.][A-Za-z0-9]+)*$")


@dataclass
class Problem:
    """A value of a shared list cheme-as-code could not read: where (the data path) and why.
    *rule* is ``value`` (a value not read: a unit, a reference, an ``x-cheme`` value that
    disagrees) or ``unread`` (a value cheme-as-code has no place for)."""

    kind: str
    path: tuple[Any, ...]
    message: str
    hint: str
    rule: str = "value"


@dataclass
class Read:
    """The shared lists read as cheme-as-code data, by kind, and what could not be read."""

    data: dict[str, dict[str, Any]] = field(default_factory=dict)
    problems: list[Problem] = field(default_factory=list)
    #: each kind's entries as the shared fields say them, without their x-cheme values (for an
    #: entry whose x-cheme values do not make a valid item)
    plain: dict[str, list[dict[str, Any]]] = field(default_factory=dict)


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
        found = si / 1e5 - ATMOSPHERE_BAR if reference == "absolute" else si / 1e5
    elif target == "degC":
        found = si - 273.15
    elif target == "t":
        found = si / 1000.0
    else:
        found = si
    # a converted value to twelve significant digits: 300 K is 26.85 degC, not 26.850000000000023
    return float(f"{found:.12g}"), None


# ---- shared -> cheme-as-code -------------------------------------------------------------------

#: The keys of a shared entry cheme-as-code reads, by kind; any other key is reported, never
#: dropped silently. ``provenance`` and ``source`` of an entry are plant-formats' (cheme-as-code
#: keeps its basis in the notes).
_READ_KEYS = {
    "equipment": {
        "TagName",
        "type",
        "EquipmentDescription",
        "sheet",
        "UpperLimitDesignPressure",
        "UpperLimitDesignTemperature",
        "LowerLimitDesignTemperature",
        "MaterialOfConstructionCode",
        "note",
        "dimensions",
    },
    "lines": {
        "LineNumber",
        "FluidCode",
        "NominalDiameterRepresentation",
        "PipingClassCode",
        "InsulationType",
        "from",
        "to",
        "sheet",
        "service",
        "note",
        "segments",
    },
    "instruments": {"tag", "service", "sheet", "note"},
    "piping_items": {"TagName", "type", "line", "sheet", "set pressure", "note"},
}
_ALWAYS = {"id", TOOL_KEY, "provenance", "source"}
#: The source of the dimensions a tool sized to hold a volume (``domains.equipment.
#: electrolyser_stack.STACK_MARK``, which this layer may not import; a test keeps them equal):
#: their ``diameter`` is that of a flat-ended cylinder holding the volume, the wall not added,
#: so an inside diameter, not the outside one cheme-as-code's ``diameter`` is otherwise.
VOLUME_SIZED = "cheme process stack"
#: The ``x-cheme`` dimension that says which face a diameter kept there is (``inside``).
DIAMETER_FACE = "diameter_face"
_FACES = ("inside", "outside")
#: The shared dimension -> cheme-as-code's, and its unit.
_DIMENSIONS = {
    "outside diameter": ("diameter", "m"),
    "height": ("height", "m"),
    "length": ("length", "m"),
    "width": ("width", "m"),
    "dry weight": ("weight", "t"),
    "lift weight": ("lift_weight", "t"),
}
_DIMENSION_TEXTS = {"head type": "head", "orientation": "orientation", "source": "source"}
_SEGMENT_KEYS = {"SegmentNumber", "NominalDiameterRepresentation", "note"}


class _Reader:
    """Reads the entries of the shared lists, with the ids of every list for line ends."""

    def __init__(
        self,
        data: Mapping[str, Mapping[str, Any] | None],
        resolve: Callable[[str], Any],
        also: Mapping[str, Any] | None = None,
    ):
        """*data* the shared lists to read, by kind; *also* lists not read (plant-formats
        refused them) whose ids the line ends of the others may still name."""
        self.data = data
        self.resolve = resolve
        self.problems: list[Problem] = []
        self.plain: dict[str, list[dict[str, Any]]] = {}
        self.tags: dict[str, str] = {}  # every shared id -> the tag or line number it stands for
        self.kind_tags: dict[str, dict[str, str]] = {}  # by kind: tag -> id
        for kind, document in {**(also or {}), **data}.items():
            tag_field = {"lines": "LineNumber", "instruments": "tag"}.get(kind, "TagName")
            entries = document.get(entries_key(kind)) if isinstance(document, Mapping) else None
            for item in entries if isinstance(entries, list) else []:
                if isinstance(item, Mapping) and isinstance(item.get("id"), str):
                    tag = self.value(item.get(tag_field))
                    if isinstance(tag, (str, int, float)) and not isinstance(tag, bool):
                        self.tags[item["id"]] = str(tag)
                        self.kind_tags.setdefault(kind, {}).setdefault(str(tag), item["id"])

    def problem(
        self, kind: str, where: tuple[Any, ...], message: str, hint: str, rule: str = "value"
    ) -> None:
        self.problems.append(Problem(kind, where, message, hint, rule))

    def unread(self, kind: str, where: tuple[Any, ...], message: str, hint: str) -> None:
        self.problem(kind, where, message, hint, "unread")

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

    def text(self, kind: str, where: tuple[Any, ...], value: Any) -> str | None:
        """A text field: its value (a ``{ref}`` followed) as text, or None, with a problem for
        a reference that does not resolve or a value that is no text."""
        value = self.value(value)
        if value is None:
            return None
        if isinstance(value, Mapping) and set(value) == {"ref"}:
            self.problem(
                kind, where, f"the reference {value['ref']} does not resolve", "fix the reference"
            )
            return None
        if isinstance(value, (Mapping, list)):
            self.unread(
                kind,
                where,
                "not read: cheme-as-code takes text here",
                "write the value as text",
            )
            return None
        return str(value)

    def number(self, kind: str, where: tuple[Any, ...], value: Any, target: str) -> float | None:
        value = self.value(value)
        if value is None:
            return None
        if isinstance(value, Mapping) and set(value) == {"ref"}:
            self.problem(
                kind, where, f"the reference {value['ref']} does not resolve", "fix the reference"
            )
            return None
        number, why = to_number(value, target)
        if why is not None:
            self.problem(
                kind,
                where,
                f"not read: {why}",
                f"write a quantity cheme-as-code reads (in {_CANONICAL[target]})",
            )
        return number

    def end(self, kind: str, where: tuple[Any, ...], value: Any) -> str:
        value = self.value(value)
        if value is None:
            return ""
        if isinstance(value, Mapping):
            if set(value) == {"ref"}:
                self.problem(
                    kind,
                    where,
                    f"the reference {value['ref']} does not resolve",
                    "fix the reference",
                )
                return ""
            boundary, description = value.get("boundary"), value.get("description")
            if boundary == "utility_header" and not description:
                return "utility header"  # as a bare utility_header reads
            if description:
                if boundary is not None and boundary not in _BOUNDARIES:
                    self.unread(
                        kind,
                        where,
                        f"the boundary {boundary} is not read: cheme-as-code keeps the "
                        f"description {description!r} as the line end",
                        "name the boundary in the description too",
                    )
                return str(description)
            return _BOUNDARY_WORD.get(str(boundary), str(boundary))
        text = str(value)
        if text in _BOUNDARY_WORD:
            return _BOUNDARY_WORD[text]
        if text == "utility_header":
            return "utility header"
        if text in self.kind_tags.get("instruments", {}).values():
            self.problem(
                kind,
                where,
                f"{text!r} is an instrument: a line end names an item, a line or a special item",
                "name what the line connects to",
            )
            return self.tags[text]
        if text in self.tags:
            return self.tags[text]
        # an unknown id is not read, as a special item's unknown line
        self.problem(
            kind,
            where,
            f"{text!r} is no id of the plant's shared lists: not read",
            "name a listed item, line or special item by its id",
        )
        return ""

    def others(self, kind: str, where: tuple[Any, ...], item: Mapping[str, Any], known) -> None:
        """A problem for every key of *item* cheme-as-code does not read."""
        for key in item:
            if key not in known and key not in _ALWAYS:
                self.unread(
                    kind,
                    (*where, key),
                    f"{key} is not read: cheme-as-code's list has no place for it",
                    "keep it for the other tools, or carry it in the note",
                )

    def equipment(self, item: Mapping[str, Any], i: int) -> dict[str, Any]:
        where = ("equipment", i)
        out: dict[str, Any] = {
            "tag": self.text("equipment", (*where, "TagName"), item.get("TagName")),
            "type": self.text("equipment", (*where, "type"), item.get("type")) or "",
            "service": self.text(
                "equipment", (*where, "EquipmentDescription"), item.get("EquipmentDescription")
            )
            or "",
            "sheet": self.text("equipment", (*where, "sheet"), item.get("sheet")),
            "design_pressure_barg": self.number(
                "equipment",
                (*where, "UpperLimitDesignPressure"),
                item.get("UpperLimitDesignPressure"),
                "barg",
            ),
            "material": self.text(
                "equipment",
                (*where, "MaterialOfConstructionCode"),
                item.get("MaterialOfConstructionCode"),
            ),
            "notes": self.text("equipment", (*where, "note"), item.get("note")) or "",
        }
        upper = item.get("UpperLimitDesignTemperature")
        lower = item.get("LowerLimitDesignTemperature")
        field_name = (
            "UpperLimitDesignTemperature" if upper is not None else "LowerLimitDesignTemperature"
        )
        if upper is not None and lower is not None:
            self.unread(
                "equipment",
                (*where, "LowerLimitDesignTemperature"),
                "not read: cheme-as-code keeps one design temperature, the upper limit here",
                "give the minimum design temperature in the note too",
            )
        temperature = self.number("equipment", (*where, field_name), item.get(field_name), "degC")
        if upper is None and temperature is not None and temperature >= 0:
            # a lower limit is cheme-as-code's design temperature only below 0 C (a cryogenic
            # item's minimum, as the migration writes it); at or above it, it is no maximum
            self.problem(
                "equipment",
                (*where, "LowerLimitDesignTemperature"),
                f"not read: a minimum design temperature of {temperature:g} degC is no design "
                "maximum, which cheme-as-code keeps",
                "give the UpperLimitDesignTemperature",
            )
            temperature = None
        out["design_temperature_degc"] = temperature
        out["dimensions"] = self.dimensions(item.get("dimensions"), (*where, "dimensions"))
        self.others("equipment", where, item, _READ_KEYS["equipment"])
        return out

    def dimensions(self, value: Any, where: tuple[Any, ...]) -> dict[str, Any] | None:
        value = self.value(value)
        if value is None:
            return None
        if not isinstance(value, Mapping):
            self.unread("equipment", where, "not read: no mapping", "write the dimensions")
            return None
        out: dict[str, Any] = {}
        for shared, (cheme, target) in _DIMENSIONS.items():
            if value.get(shared) is not None:
                out[cheme] = self.number("equipment", (*where, shared), value[shared], target)
        for shared, cheme in _DIMENSION_TEXTS.items():
            if value.get(shared) is not None:
                out[cheme] = self.text("equipment", (*where, shared), value[shared])
        support = self.text("equipment", (*where, "support type"), value.get("support type"))
        if support is not None:
            back = _SUPPORT_BACK.get(support, support)
            if back in _CHEME_SUPPORTS:
                out["support"] = back
            else:
                self.unread(
                    "equipment",
                    (*where, "support type"),
                    f"the support type {support} is not read: cheme-as-code's supports are "
                    "skirt, legs, saddles and baseplate",
                    "give the nearest of them, and the support in the note",
                )
        if value.get("provenance") == "assumed":
            out["assumed"] = True
        self.others(
            "equipment",
            where,
            value,
            {*_DIMENSIONS, *_DIMENSION_TEXTS, "support type", "provenance"},
        )
        return out or None

    def line(self, item: Mapping[str, Any], i: int) -> dict[str, Any]:
        where = ("lines", i)
        # the service as given (an empty one too), else a hand-written FluidCode
        fluid = self.text("lines", (*where, "service"), item.get("service"))
        if fluid is None:
            fluid = self.text("lines", (*where, "FluidCode"), item.get("FluidCode"))
        segments = []
        for j, segment in enumerate(item.get("segments") or []):
            if not isinstance(segment, Mapping):
                continue
            at = (*where, "segments", j)
            segments.append(
                {
                    "number": self.text(
                        "lines", (*at, "SegmentNumber"), segment.get("SegmentNumber")
                    ),
                    "nominal_diameter": self.text(
                        "lines",
                        (*at, "NominalDiameterRepresentation"),
                        segment.get("NominalDiameterRepresentation"),
                    ),
                    "notes": self.text("lines", (*at, "note"), segment.get("note")) or "",
                }
            )
            self.others("lines", at, segment, _SEGMENT_KEYS)
        self.others("lines", where, item, _READ_KEYS["lines"])
        return {
            "number": self.text("lines", (*where, "LineNumber"), item.get("LineNumber")),
            "from": self.end("lines", (*where, "from"), item.get("from")),
            "to": self.end("lines", (*where, "to"), item.get("to")),
            "nominal_diameter": self.text(
                "lines",
                (*where, "NominalDiameterRepresentation"),
                item.get("NominalDiameterRepresentation"),
            ),
            "pressure_class": self.text(
                "lines", (*where, "PipingClassCode"), item.get("PipingClassCode")
            ),
            "fluid": fluid,
            "insulation": self.text(
                "lines", (*where, "InsulationType"), item.get("InsulationType")
            ),
            "sheet": self.text("lines", (*where, "sheet"), item.get("sheet")),
            "notes": self.text("lines", (*where, "note"), item.get("note")) or "",
            "segments": segments,
        }

    def instrument(self, item: Mapping[str, Any], i: int) -> dict[str, Any]:
        where = ("instruments", i)
        self.others("instruments", where, item, _READ_KEYS["instruments"])
        return {
            "tag": self.text("instruments", (*where, "tag"), item.get("tag")),
            "service": self.text("instruments", (*where, "service"), item.get("service")) or "",
            "sheet": self.text("instruments", (*where, "sheet"), item.get("sheet")),
            "notes": self.text("instruments", (*where, "note"), item.get("note")) or "",
        }

    def special_item(self, item: Mapping[str, Any], i: int) -> dict[str, Any]:
        where = ("special_items", i)
        line = self.text("piping_items", (*where, "line"), item.get("line"))
        if line is not None and line not in self.kind_tags.get("lines", {}).values():
            self.problem(
                "piping_items",
                (*where, "line"),
                f"{line!r} is no id of the plant's line list",
                "name the line by its id (ln_...)",
            )
        self.others("piping_items", where, item, _READ_KEYS["piping_items"])
        return {
            "tag": self.text("piping_items", (*where, "TagName"), item.get("TagName")),
            "type": self.text("piping_items", (*where, "type"), item.get("type")) or "",
            "line": self.tags.get(line)
            if line in self.kind_tags.get("lines", {}).values()
            else None,
            "sheet": self.text("piping_items", (*where, "sheet"), item.get("sheet")),
            "set_pressure_barg": self.number(
                "piping_items", (*where, "set pressure"), item.get("set pressure"), "barg"
            ),
            "notes": self.text("piping_items", (*where, "note"), item.get("note")) or "",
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
        plain = self.plain.setdefault(kind, [])
        for i, item in enumerate(document.get(entries_key(kind)) or []):
            if not isinstance(item, Mapping):
                continue
            where = (entries_key(kind), i, TOOL_KEY)
            read = convert(item, i)
            plain.append(_drop_none(copy.deepcopy(read)))
            items.append(self.apply(kind, where, read, item.get(TOOL_KEY)))
        cheme_key = "piping_items" if kind == "piping_items" else entries_key(kind)
        return {cheme_key: items}

    # -- x-cheme: only what the shared fields do not say ---------------------------------------

    def end_ids(self) -> dict[str, str]:
        """Tag -> id of what a line end may name: equipment, special items and lines."""
        found: dict[str, str] = {}
        for kind in ("lines", "piping_items", "equipment"):
            found.update(self.kind_tags.get(kind, {}))
        return found

    def canon(self, key: str, value: Any) -> Any:
        """What *value* of cheme-as-code's *key* says as a shared field holds it: a line end or a
        special item's line written as :func:`shared_entry` writes it and read back (``B/L`` and
        ``BL`` alike, ``P-101 N2`` as ``P-101``), ``("unheld", text)`` for one no shared field
        holds; a support's name; a number; else the text."""
        if value is None:
            return None
        if key in ("from", "to"):
            text = str(value).strip()
            shared = _end_value(text, self.end_ids())
            if shared is None:
                return ("unheld", text)
            if isinstance(shared, Mapping):
                return str(shared.get("description"))
            return _BOUNDARY_WORD.get(shared) or self.tags.get(shared, shared)
        if key == "line":
            text = str(value).strip()
            return text if text in self.kind_tags.get("lines", {}) else ("unheld", text)
        if key == "support":
            return _SUPPORT_BACK.get(str(value), str(value))
        if _is_number(value):
            return float(value)
        return value if isinstance(value, (Mapping, list)) else str(value)

    def apply(
        self, kind: str, where: tuple[Any, ...], entry: dict[str, Any], tool: Any
    ) -> dict[str, Any]:
        """*entry* with its ``x-cheme`` values: each fills what the shared fields leave unsaid,
        or respells what they say alike (``B/L`` for ``battery_limit``); one that says something
        else is not applied (a problem): the shared field wins."""
        if not isinstance(tool, Mapping):
            if tool is not None:
                self.problem(
                    kind,
                    where,
                    f"x-cheme is not read: a mapping of cheme-as-code's fields, not {tool!r}",
                    "write x-cheme as a mapping, or remove it",
                )
            return _drop_none(entry)
        for key, value in tool.items():
            if isinstance(value, Mapping) and key == "dimensions":
                merged = dict(entry.get(key) or {})
                value = self.face(kind, (*where, key), value)
                for inner, inner_value in value.items():
                    if self.agrees(
                        kind, (*where, key, inner), inner, inner_value, merged.get(inner)
                    ):
                        merged[inner] = copy.deepcopy(inner_value)
                entry[key] = merged
            elif self.agrees(kind, (*where, key), key, value, entry.get(key)):
                entry[key] = copy.deepcopy(value)
        return _drop_none(entry)

    def face(
        self, kind: str, where: tuple[Any, ...], value: Mapping[str, Any]
    ) -> Mapping[str, Any]:
        """The ``x-cheme`` dimensions *value* without its :data:`DIAMETER_FACE`, which says
        which face the diameter kept beside it is (``inside``: no shared field holds it, as the
        shared list has only an ``outside diameter``); cheme-as-code's ``diameter`` takes it as
        written, its face told by its source (:func:`diameter_face`). A face that is neither
        ``inside`` nor ``outside`` is a problem."""
        if DIAMETER_FACE not in value:
            return value
        found = value[DIAMETER_FACE]
        if found not in _FACES:
            self.problem(
                kind,
                (*where, DIAMETER_FACE),
                f"x-cheme {DIAMETER_FACE}: {found!r} is not read: a diameter's face is inside "
                "or outside",
                "write inside or outside, or remove it",
            )
        return {k: v for k, v in value.items() if k != DIAMETER_FACE}

    def agrees(self, kind: str, where: tuple[Any, ...], key: str, value: Any, read: Any) -> bool:
        """Whether the ``x-cheme`` *value* of *key* applies over *read*, what the shared fields
        give: it fills a field they leave unsaid, or says what they say, spelt as cheme-as-code
        wrote it; one that says something else is a problem and is not applied."""
        if read in (None, "", []):
            return value is not None  # a gap the shared fields leave: x-cheme fills it
        if value is not None and self.canon(key, value) == self.canon(key, read):
            return True  # the same, spelt as cheme-as-code wrote it
        self.problem(
            kind,
            where,
            f"x-cheme {key}: {value!r} is not read: the shared field says {read!r}",
            "remove the value from x-cheme (the shared field is read)",
        )
        return False


def diameter_face(dimensions: Mapping[str, Any] | None) -> str:
    """Which face cheme-as-code's ``dimensions.diameter`` is: ``inside`` for one a tool sized to
    hold a volume (its ``source`` starts with :data:`VOLUME_SIZED`), else ``outside`` (the
    schema's outside shell diameter, as given or filled from a datasheet)."""
    source = str((dimensions or {}).get("source") or "").strip()
    return "inside" if source.startswith(VOLUME_SIZED) else "outside"


def _drop_none(entry: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for key, value in entry.items():
        if isinstance(value, Mapping):
            value = {k: v for k, v in value.items() if v is not None}
        if value is not None:
            out[key] = value
    return out


def cheme_lists(
    data: Mapping[str, Mapping[str, Any] | None],
    resolve: Callable[[str], Any] | None = None,
    also: Mapping[str, Any] | None = None,
) -> Read:
    """The shared lists *data* (kind -> the parsed shared document) as cheme-as-code's list data,
    with what could not be read. *resolve* reads a ``{ref}`` (None: none resolves); *also* holds
    lists not read whose ids a line end may name (a list plant-formats refused)."""

    def unresolved(text: str) -> Any:
        return {"ref": text}

    reader = _Reader(data, resolve or unresolved, also)
    read = Read()
    for kind in data:
        found = reader.read(kind)
        if found is not None:
            read.data[kind] = found
    read.problems = reader.problems
    read.plain = reader.plain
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
    """A cheme-as-code line end in its shared form: an id (also of a nozzle's item: ``P-101 N2``
    is ``P-101``'s, the nozzle kept under ``x-cheme``), a boundary, a described boundary
    (:func:`end_boundary`); None when it reads as an unlisted tag (kept under ``x-cheme``)."""
    stripped = text.strip()
    boundary = _boundary(stripped)
    if boundary is not None:
        return boundary
    if stripped in ids:
        return ids[stripped]
    words = stripped.split()
    if len(words) > 1 and words[0] in ids:
        return ids[words[0]]
    if not stripped or _is_tag(words[0]):
        return None  # an unlisted item, or its nozzle (E-999 N1): kept under x-cheme
    return {"boundary": end_boundary(stripped), "description": stripped}


def end_boundary(text: str) -> str:
    """The shared boundary of a described line end, by its words (:data:`END_WORDS`):
    ``CW return`` is a ``utility_header``, ``atmosphere (roof)`` the ``atmosphere``, ``BL (jetty
    drain)`` a ``drain``, ``LIN tanker`` a ``road_tanker``, anything else (``BL (trains)``,
    ``carrier manifold``) the ``battery_limit``."""
    words = f" {' '.join(re.sub(r'[^a-z0-9]+', ' ', text.lower()).split())} "
    for boundary, names in END_WORDS:
        if any(f" {name} " in words for name in names):
            return boundary
    return "battery_limit"


def _boundary(text: str) -> str | None:
    """The shared boundary a line end's words name (``BL``, ``B/L``, ``battery limit``), or
    None."""
    words = re.sub(r"[\s_-]+", " ", text.strip().upper())
    return BOUNDARIES.get(words) or BOUNDARIES.get(words.replace(" ", ""))


def _is_tag(word: str) -> bool:
    """Whether a line end's word reads as an item's tag (``S-9``, ``P4712``): letters and digits
    with a digit; a word without one (``CW``, ``flare``) names a header."""
    return bool(_TAG_LIKE.match(word)) and any(c.isdigit() for c in word)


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
        """The value of *key* as written; a text field as text (cheme-as-code's model reads
        ``number: 47121`` as ``"47121"``, and so must the shared list)."""
        value = entry[key]
        if key in _QUANTITY_KEYS:
            return _number_source(value, texts.get(key))
        if not isinstance(value, str):
            return Source(_as_text(value))
        return Source(value, texts.get(key))

    if kind == "equipment":
        out.add("TagName", src("tag"), "tag")
        if entry.get("type"):
            out.add("type", src("type"), "type")
        if entry.get("service"):
            out.add("EquipmentDescription", src("service"), "service")
        if entry.get("sheet") is not None:
            out.add("sheet", src("sheet"), "sheet")
        if _as_number(entry.get("design_pressure_barg")) is not None:
            out.add(
                "UpperLimitDesignPressure",
                SharedQuantity(src("design_pressure_barg"), "bar{g}"),
                "design_pressure_barg",
            )
        temperature = _as_number(entry.get("design_temperature_degc"))
        if temperature is not None:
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
            # the shared list's one diameter is the outside one: an inside diameter (a volume's,
            # cheme process stack) stays under x-cheme with its face (tool_data)
            outside = diameter_face(dimensions) == "outside"
            for cheme, shared, unit in (
                ("diameter", "outside diameter" if outside else None, "m"),
                ("height", "height", "m"),
                ("length", "length", "m"),
                ("width", "width", "m"),
                ("weight", "dry weight", "t"),
                ("lift_weight", "lift weight", "t"),
            ):
                if shared is not None and _as_number(dimensions.get(cheme)) is not None:
                    shared_dims[shared] = SharedQuantity(
                        _number_source(dimensions[cheme], texts.get(f"dimensions.{cheme}")), unit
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
        # no FluidCode: cheme-as-code's line has none, and its number's prefix is no sure one
        out.add("LineNumber", src("number"), "number")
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
                shared_segment["SegmentNumber"] = _as_text(segment["number"])
            if segment.get("nominal_diameter") is not None:
                shared_segment["NominalDiameterRepresentation"] = _as_text(
                    segment["nominal_diameter"]
                )
            if segment.get("notes"):
                shared_segment["note"] = _as_text(segment["notes"])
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
        if line is not None and _as_text(line) in ids.get("lines", {}):
            out.add("line", ids["lines"][_as_text(line)], "line")
        if entry.get("sheet") is not None:
            out.add("sheet", src("sheet"), "sheet")
        if _as_number(entry.get("set_pressure_barg")) is not None:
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


#: cheme-as-code's fields that are quantities (every other is text).
_QUANTITY_KEYS = {"design_pressure_barg", "design_temperature_degc", "set_pressure_barg"}


def _as_text(value: Any) -> str:
    """A text field's value as cheme-as-code's model reads it (``1.50`` is ``"1.5"``)."""
    return value if isinstance(value, str) else str(value)


def _as_number(value: Any) -> float | int | None:
    """A quantity field's number as cheme-as-code's model reads it: a number, or a text that
    reads as one (``"3.5"``, PyYAML's ``1e3``); else None."""
    if _is_number(value):
        return value
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _number_source(value: Any, text: str | None) -> Source:
    """A quantity's value: a number with its text as written, or a text's number."""
    if _is_number(value):
        return Source(value, text)
    return Source(_as_number(value))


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
    for other, found in ids.items():
        reader.kind_tags.setdefault(other, {}).update(found)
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
    dimensions = original.get("dimensions")
    kept = differs.get("dimensions")
    if (
        isinstance(dimensions, Mapping)
        and isinstance(kept, dict)
        and kept.get("diameter") is not None
        and diameter_face(dimensions) == "inside"
    ):
        # no shared field holds an inside diameter: x-cheme keeps it and says, next to it, which
        # face it is
        faced: dict[str, Any] = {}
        for key, value in kept.items():
            faced[key] = value
            if key == "diameter":
                faced[DIAMETER_FACE] = "inside"
        differs["dimensions"] = faced
    return differs
