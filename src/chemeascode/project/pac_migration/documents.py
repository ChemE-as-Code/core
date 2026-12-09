"""Shared-format documents derived from cheme-as-code's files: the component list, the equipment,
line and instrument lists, and the simulation basis.

cheme-as-code's own tools (validate, lists-sync, layout, estimate, the simulators) keep reading
its own files, so these documents are derived, not moved: each records its sources with their
fingerprints (``# cheme-derived-from:``), ``cheme validate`` reports it once a source changes,
and running the migration again rewrites it. The source's header comment and the comment lines
between list entries are carried over; every value is copied as written, with the unit its key,
its field or the flowsheet's ``units:`` gives it. Making these documents the sources (and
cheme-as-code read them) is the later step of ADR 0080.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

from chemeascode.project.pac_migration.common import (
    ASSUMED,
    DROPPED,
    NOTE,
    UNCONVERTED,
    comments_between,
    compose,
    content_end,
    finding,
    is_number,
    leading_comments,
    line_comment,
    line_end,
    mapping_items,
    marker,
    node_data,
    quantity_text,
    raw,
    scalar,
    ucum,
    unit_text,
)

#: Where the derived documents go, and their names there.
DIRECTORY = "pac"
COMPONENTS = f"{DIRECTORY}/components.yaml"
EQUIPMENT = f"{DIRECTORY}/equipment-list.yaml"
LINES = f"{DIRECTORY}/line-list.yaml"
INSTRUMENTS = f"{DIRECTORY}/instrument-list.yaml"
SIMULATION = f"{DIRECTORY}/simulation-basis.yaml"

MATERIALS_FILE = "process/materials.yaml"
EQUIPMENT_FILE = "equipment/equipment-list.yaml"
LINES_FILE = "piping/line-list.yaml"
INSTRUMENTS_FILE = "control/instrument-list.yaml"
SIMULATION_FILE = "process/simulation.yaml"
FLOWSHEET_FILE = "process/flowsheet.yaml"

#: Where a line may start or end besides an item or a line (plant-formats' BOUNDARIES), by the
#: words cheme-as-code's line lists use.
BOUNDARIES = {
    "BL": "battery_limit",
    "B/L": "battery_limit",
    "ATM": "atmosphere",
    "ATMOSPHERE": "atmosphere",
    "DRAIN": "drain",
    "TANKER": "road_tanker",
}


def snake(text: str) -> str:
    """A readable shared id: lower case, ``_`` between words; ``''`` when nothing is left."""
    found = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return found if re.match(r"^[a-z]", found or "") else ""


def tag_id(prefix: str, tag: str, joiner: str = "") -> str:
    """``eq_f1101`` of ``F-1101`` (*joiner* ``''``), ``ln_air_1001`` of ``AIR-1001`` (``_``)."""
    body = re.sub(r"[^a-z0-9]+", joiner, tag.lower()).strip("_")
    return f"{prefix}_{body}"


def header(title: str, schema: str, sources: list[tuple[str, str]], source_text: str) -> list[str]:
    """The comment a derived document starts with, its sources and their fingerprints, the
    source's own header comment, and the ``schema:`` line."""
    lines = [
        f"# {title}, in {schema}: derived by `cheme migrate --to plant-formats` from the",
        "# cheme-as-code file(s) below. Edit those, not this file, and run the migration again;",
        "# `cheme validate` reports this file once they change (cheme.pac-derived-outdated).",
        *(f"# cheme-derived-from: {path} {fingerprint}" for path, fingerprint in sources),
    ]
    own = leading_comments(source_text)
    if own:
        lines += ["#", f"# The header of {sources[0][0]}:", *own]
    return [*lines, f"schema: {schema}"]


def fingerprint(root: Path, name: str) -> str:
    from chemeascode.foundation.provenance import file_fingerprint

    return file_fingerprint(root / name)


def block(fields: list[tuple[str, str]], indent: str = "  ") -> list[str]:
    """A list entry in block style; values are YAML text already."""
    lines = []
    for i, (key, value) in enumerate(fields):
        lead = f"{indent}- " if i == 0 else f"{indent}  "
        lines.append(f"{lead}{key}: {value}")
    return lines


def _version(name: str) -> str:
    from chemeascode.integrations.plant_formats import format_version

    return f"pac/{name}/{format_version(name)}"


class _Source:
    """A cheme-as-code YAML file: its text, node tree and data."""

    def __init__(self, root: Path, name: str) -> None:
        self.name = name
        self.text = (root / name).read_text(encoding="utf-8")
        self.node = compose(self.text)
        self.data = yaml.safe_load(self.text) or {}

    def entries(self, key: str) -> list[tuple[yaml.Node, list[str]]]:
        """The entries of the top-level list *key*, each with the comment lines before it."""
        items = {k: (key_node, v) for k, key_node, v in mapping_items(self.node)}
        if key not in items or not isinstance(items[key][1], yaml.SequenceNode):
            return []
        key_node, sequence = items[key]
        found, at = [], key_node.end_mark.index  # a comment before the first entry counts
        for item in sequence.value:
            found.append((item, comments_between(self.text, at, item.start_mark.index)))
            at = line_end(self.text, content_end(item))
        return found


# ---- components -------------------------------------------------------------------------------


class ComponentIds:
    """cheme-as-code's names of the components -> their shared ids.

    A component's own id names it exactly, case and all (``CO`` carbon monoxide, ``Co`` cobalt);
    a formula or a name names it in any case, but only when no other component has it too
    (``C4H8`` of both butenes names none: :meth:`ambiguous` says so).
    """

    def __init__(self) -> None:
        self.own: dict[str, str] = {}
        self.aliases: dict[str, set[str]] = {}

    def __bool__(self) -> bool:
        return bool(self.own)

    def get(self, name: str, default: str | None = None) -> str | None:
        if name in self.own:
            return self.own[name]
        shared = self.aliases.get(name.lower(), set())
        return next(iter(shared)) if len(shared) == 1 else default

    def ambiguous(self, name: str) -> bool:
        return name not in self.own and len(self.aliases.get(name.lower(), set())) > 1


#: A shared id made from a name longer than this is made from the component's own id instead.
_LONGEST_NAME_ID = 32


def component_ids(root: Path) -> ComponentIds:
    """The shared ids of the components of ``process/materials.yaml``."""
    found = ComponentIds()
    path = root / MATERIALS_FILE
    if not path.is_file():
        return found
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    taken: set[str] = set()
    for component in data.get("components") or []:
        if not isinstance(component, dict) or not component.get("id"):
            continue
        own = str(component["id"])
        if own in found.own:  # listed twice: its first entry names it
            continue
        named = snake(str(component.get("name") or ""))
        shared = named if 0 < len(named) <= _LONGEST_NAME_ID else snake(own)
        # an id YAML reads as other than text (no, on, null, true) is written as text nowhere
        if not shared or shared in taken or not isinstance(yaml.safe_load(shared), str):
            shared = snake(f"c_{own}")
        base, n = shared, 1
        while shared in taken:  # names and ids that read alike: number them
            n += 1
            shared = f"{base}_{n}"
        taken.add(shared)
        found.own[own] = shared
        for alias in (own, component.get("formula"), component.get("name")):
            if alias:
                found.aliases.setdefault(str(alias).lower(), set()).add(shared)
    return found


#: cheme-as-code component fields that have a shared place: field -> (shared name, unit).
_COMPONENT_FIELDS = {
    "name": ("Label", None),
    "chebi": ("ChEBI_identifier", None),
    "cas": ("CASRegistryNumber", None),
    "formula": ("MolecularFormula", None),
    "molar_mass": ("MolecularWeight", "kg/kmol"),
    "normal_boiling_point": ("NormalBoilingPoint", "K"),
}


def components_document(root: Path, ids: ComponentIds) -> tuple[str | None, list[Any]]:
    """``pac/components`` of ``process/materials.yaml``: identifiers and the two constants with
    a shared place (molar mass, normal boiling point), provenance ``given`` (facts)."""
    if not (root / MATERIALS_FILE).is_file():
        return None, []
    source = _Source(root, MATERIALS_FILE)
    schema = _version("components")
    lines = header(
        "Components", schema, [(MATERIALS_FILE, fingerprint(root, MATERIALS_FILE))], source.text
    )
    lines += ["provenance: given", ""]
    entries: list[str] = []
    dropped: Counter[str] = Counter()
    found_here: list[Any] = []
    listed = [
        (node, comments, node_data(node) or {}) for node, comments in source.entries("components")
    ]
    cas_count = Counter(
        str(d["cas"]) for _, _, d in listed if isinstance(d, dict) and d.get("cas") is not None
    )
    seen: set[str] = set()
    for node, comments, data in listed:
        if not isinstance(data, dict) or not data.get("id"):
            continue
        own = str(data["id"])
        if own in seen:
            found_here.append(
                finding(
                    MATERIALS_FILE,
                    "warning",
                    UNCONVERTED,
                    f"component {own!r} left out of {COMPONENTS}: its id is listed twice",
                    line=node.start_mark.line + 1,
                    ids=[own],
                    key=f"components:{own}",
                    hint="give each component one entry",
                )
            )
            continue
        seen.add(own)
        if data.get("cas") is not None and cas_count[str(data["cas"])] > 1:
            found_here.append(
                finding(
                    MATERIALS_FILE,
                    "warning",
                    UNCONVERTED,
                    f"{own}: CAS number {data['cas']} left out of {COMPONENTS}: another "
                    "component has it too, and a CAS number names one substance",
                    line=node.start_mark.line + 1,
                    ids=[own],
                    key=f"components:{own}:cas",
                    hint="correct the CAS number, or merge the components that are one substance",
                )
            )
            data = {k: v for k, v in data.items() if k != "cas"}
        fields = [("id", str(ids.own[own])), ("Label", scalar(str(data.get("name") or own)))]
        values = {k: v for k, _, v in mapping_items(node)}
        for key, (shared, unit) in _COMPONENT_FIELDS.items():
            if key == "name" or key not in values or key not in data:
                continue
            value = values[key]
            if unit is None:
                fields.append((shared, scalar(str(data[key]))))
            elif is_number(value):
                fields.append((shared, quantity_text(raw(source.text, value), unit)))
        dropped.update(k for k in data if k not in _COMPONENT_FIELDS and k != "id")
        entries += [f"  {c}" for c in comments]
        entries += block(fields)
    lines += ["components:", *entries] if entries else ["components: []"]
    findings = found_here + (
        [
            finding(
                DIRECTORY + "/components.yaml",
                "info",
                DROPPED,
                f"not carried from {MATERIALS_FILE} (no shared place yet): "
                + ", ".join(f"{k} ({n})" for k, n in sorted(dropped.items())),
                hint="cheme-as-code keeps reading them from its own file",
            )
        ]
        if dropped
        else []
    )
    other = [k for k in source.data if k not in ("schema", "kind", "components")]
    if other:
        findings.append(
            finding(
                COMPONENTS,
                "info",
                DROPPED,
                f"not carried from {MATERIALS_FILE}: {', '.join(other)} (the property "
                "method is in the simulation basis where the simulation states it)",
                hint="cheme-as-code keeps reading them from its own file",
            )
        )
    return "\n".join(lines) + "\n", findings


# ---- lists ------------------------------------------------------------------------------------


def _provenance_of(source: _Source, node: yaml.Node, value: yaml.Node, default: str) -> str | None:
    """A value's provenance from its own line's comment, else the entry's texts (ASSUMED), else
    None (the document's default *default* applies)."""
    found = marker(line_comment(source.text, value))
    if found and found != default:
        return found
    texts = [v.value for _, _, v in mapping_items(node) if isinstance(v, yaml.ScalarNode)]
    if default != "assumed" and any(ASSUMED in str(t).upper() for t in texts):
        return "assumed"
    return None


def _list_document(
    root: Path,
    source_name: str,
    target: str,
    title: str,
    format_name: str,
    key: str,
    convert: Callable[[_Source, yaml.Node, dict[str, Any], list[Any]], list[tuple[str, str]]],
    default: str | None,
    shared_key: str | None = None,
    also_from: tuple[str, ...] = (),
) -> tuple[str | None, list[Any]]:
    """A shared list derived from *source_name*; *also_from* are the other files its entries
    read (a line's ends are items of the equipment list), recorded as its sources too."""
    if not (root / source_name).is_file():
        return None, []
    source = _Source(root, source_name)
    schema = _version(format_name)
    sources = [
        (name, fingerprint(root, name))
        for name in (source_name, *also_from)
        if name == source_name or (root / name).is_file()
    ]
    lines = header(title, schema, sources, source.text)
    if default:
        lines.append(f"provenance: {default}")
    lines.append("")
    findings: list[Any] = []
    entries: list[str] = []
    for node, comments in source.entries(key):
        data = node_data(node) or {}
        if not isinstance(data, dict):
            continue
        fields = convert(source, node, data, findings)
        if not fields:
            continue
        entries += [f"  {c}" for c in comments]
        entries += block(fields)
    # An empty list is written as one: a bare key reads as null, which the format refuses.
    lines += [f"{shared_key or key}:", *entries] if entries else [f"{shared_key or key}: []"]
    return "\n".join(lines) + "\n", findings


def _dropped(found: list[Any], target: str, source: str, counts: Counter[str]) -> None:
    if counts:
        found.append(
            finding(
                target,
                "info",
                DROPPED,
                f"not carried from {source} (no place in the shared list): "
                + ", ".join(f"{k} ({n} entries)" for k, n in sorted(counts.items())),
                hint="cheme-as-code keeps reading them from its own list",
            )
        )


def equipment_document(root: Path) -> tuple[str | None, list[Any]]:
    """``pac/equipment-list`` of the equipment list: tag, DEXPI class, service, sheet, design
    pressure (gauge) and temperature, material, notes. Provenance ``assumed`` unless the source
    says otherwise (cheme-as-code's lists state none per value)."""
    dropped: Counter[str] = Counter()
    findings_out: list[Any] = []
    names = {
        "tag",
        "type",
        "service",
        "sheet",
        "design_pressure_barg",
        "design_temperature_degc",
        "material",
        "notes",
    }

    def convert(source: _Source, node: yaml.Node, data: dict[str, Any], found: list[Any]):
        tag = str(data.get("tag") or "")
        if not tag:
            return []
        values = {k: v for k, _, v in mapping_items(node)}
        fields = [("id", tag_id("eq", tag)), ("TagName", scalar(tag))]
        if data.get("type"):
            fields.append(("type", scalar(str(data["type"]))))
        if data.get("service"):
            fields.append(("EquipmentDescription", scalar(str(data["service"]))))
        if data.get("sheet"):
            fields.append(("sheet", scalar(str(data["sheet"]))))
        pressure = values.get("design_pressure_barg")
        if pressure is not None and is_number(pressure):
            extra = {}
            if prov := _provenance_of(source, node, pressure, "assumed"):
                extra["provenance"] = prov
            fields.append(
                (
                    "UpperLimitDesignPressure",
                    quantity_text(raw(source.text, pressure), "bar{g}", extra),
                )
            )
        temperature = values.get("design_temperature_degc")
        if temperature is not None and is_number(temperature):
            if float(data["design_temperature_degc"]) < 0:
                found.append(
                    finding(
                        EQUIPMENT_FILE,
                        "warning",
                        UNCONVERTED,
                        f"{tag}: design_temperature_degc {data['design_temperature_degc']} "
                        "left out: below 0 C it may be the minimum design temperature "
                        "(cryogenic items), which the field does not say",
                        line=temperature.start_mark.line + 1,
                        ids=[tag],
                        key=tag,
                        hint=f"write UpperLimitDesignTemperature or "
                        f"LowerLimitDesignTemperature in {EQUIPMENT_FILE}'s shared form",
                    )
                )
            else:
                extra = {}
                if prov := _provenance_of(source, node, temperature, "assumed"):
                    extra["provenance"] = prov
                fields.append(
                    (
                        "UpperLimitDesignTemperature",
                        quantity_text(raw(source.text, temperature), "Cel", extra),
                    )
                )
        if data.get("material"):
            fields.append(("MaterialOfConstructionCode", scalar(str(data["material"]))))
        if data.get("notes"):
            fields.append(("note", scalar(str(data["notes"]))))
        dropped.update(k for k in data if k not in names)
        return fields

    text, found = _list_document(
        root,
        EQUIPMENT_FILE,
        EQUIPMENT,
        "Equipment list",
        "equipment-list",
        "equipment",
        convert,
        "assumed",
    )
    _dropped(findings_out, EQUIPMENT, EQUIPMENT_FILE, dropped)
    return text, found + findings_out


def line_document(root: Path) -> tuple[str | None, list[Any]]:
    """``pac/line-list`` of the line list: line number, fluid code (the number's prefix), DN,
    pressure class, insulation, the two ends as shared ids (items of the equipment list, lines,
    ``battery_limit``, ``atmosphere``), sheet, service and notes."""
    equipment = _tags(root, EQUIPMENT_FILE, "equipment", "tag")
    numbers_ = _tags(root, LINES_FILE, "lines", "number")
    dropped: Counter[str] = Counter()
    extra_findings: list[Any] = []
    names = {
        "number",
        "from",
        "to",
        "nominal_diameter",
        "pressure_class",
        "fluid",
        "insulation",
        "sheet",
        "notes",
    }

    def end(value: Any, number: str, side: str, node: yaml.Node, found: list[Any]) -> str | None:
        text = str(value or "").strip()
        if text.upper() in BOUNDARIES:
            return BOUNDARIES[text.upper()]
        if text in equipment:
            return tag_id("eq", text)
        if text in numbers_:
            return tag_id("ln", text, "_")
        found.append(
            finding(
                LINES_FILE,
                "warning",
                UNCONVERTED,
                f"{number}: {side} {text!r} left out: neither an item of {EQUIPMENT_FILE}, "
                f"a line of {LINES_FILE} nor a battery limit",
                line=node.start_mark.line + 1,
                ids=[number],
                key=f"{number}:{side}",
                hint="list the item, or give the line's end as an item, a line or BL/ATM",
            )
        )
        return None

    def convert(source: _Source, node: yaml.Node, data: dict[str, Any], found: list[Any]):
        number = str(data.get("number") or "")
        if not number:
            return []
        fields = [("id", tag_id("ln", number, "_")), ("LineNumber", scalar(number))]
        prefix = number.split("-", 1)[0]
        if "-" in number and re.fullmatch(r"[A-Z]+", prefix):
            fields.append(("FluidCode", scalar(prefix)))
        for key, shared in (
            ("nominal_diameter", "NominalDiameterRepresentation"),
            ("pressure_class", "PipingClassCode"),
            ("insulation", "InsulationType"),
        ):
            if data.get(key):
                fields.append((shared, scalar(str(data[key]))))
        for side in ("from", "to"):
            if data.get(side) is not None:
                shared_end = end(data[side], number, side, node, found)
                if shared_end:
                    fields.append((side, shared_end))
        if data.get("sheet"):
            fields.append(("sheet", scalar(str(data["sheet"]))))
        if data.get("fluid"):
            fields.append(("service", scalar(str(data["fluid"]))))
        if data.get("notes"):
            fields.append(("note", scalar(str(data["notes"]))))
        dropped.update(k for k in data if k not in names)
        return fields

    text, found = _list_document(
        root,
        LINES_FILE,
        LINES,
        "Line list",
        "line-list",
        "lines",
        convert,
        None,
        also_from=(EQUIPMENT_FILE,),
    )
    _dropped(extra_findings, LINES, LINES_FILE, dropped)
    return text, found + extra_findings


def instrument_document(root: Path) -> tuple[str | None, list[Any]]:
    """``pac/instrument-list`` of the instrument list: tag, service, sheet, notes."""
    dropped: Counter[str] = Counter()
    extra_findings: list[Any] = []

    def convert(source: _Source, node: yaml.Node, data: dict[str, Any], found: list[Any]):
        tag = str(data.get("tag") or "")
        if not tag:
            return []
        fields = [("id", tag_id("in", tag, "_")), ("tag", scalar(tag))]
        for key, shared in (("service", "service"), ("sheet", "sheet"), ("notes", "note")):
            if data.get(key):
                fields.append((shared, scalar(str(data[key]))))
        dropped.update(k for k in data if k not in ("tag", "service", "sheet", "notes"))
        return fields

    text, found = _list_document(
        root,
        INSTRUMENTS_FILE,
        INSTRUMENTS,
        "Instrument list",
        "instrument-list",
        "instruments",
        convert,
        None,
    )
    _dropped(extra_findings, INSTRUMENTS, INSTRUMENTS_FILE, dropped)
    return text, found + extra_findings


def _tags(root: Path, name: str, key: str, field: str) -> set[str]:
    path = root / name
    if not path.is_file():
        return set()
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {str(e.get(field)) for e in data.get(key) or [] if isinstance(e, dict) and e.get(field)}


# ---- the simulation basis ---------------------------------------------------------------------

#: Step spec fields with a quantity, by the flowsheet unit they take when the source gives none:
#: ``pressure``, ``temperature``, ``flow``, ``duty`` (of the flowsheet's ``units:``), ``delta``
#: (a pressure difference: the pressure unit without gauge or absolute), or a fixed unit.
_SPEC_QUANTITIES = {
    "outlet_pressure": "pressure",
    "condenser_pressure": "pressure",
    "reboiler_pressure": "pressure",
    "outlet_temperature": "temperature",
    "pressure_drop": "delta",
    "duty": "duty",
    "efficiency": "1",
    "drive_efficiency": "1",
    "reflux_ratio": "1",
    "min_approach": "K",
    "vapor_flow": "flow",
}
#: Spec fields whose value is a mapping of quantities (by port or component).
_SPEC_MAPS = {
    "outlet_temperatures": "temperature",
    "pressure_drops": "delta",
    "split": "1",
    "recoveries": "1",
}
#: Spec fields copied as they are.
_SPEC_PLAIN = {
    "unit",
    "stages",
    "feed_stage",
    "feed_stages",
    "condenser",
    "reboiler",
    "pairs",
    "recovery_outlet",
    "basis_source",
    "operating_basis",
    "heat_integration",
}


class _Simulation:
    def __init__(self, root: Path, ids: ComponentIds, findings: list[Any]) -> None:
        self.source = _Source(root, SIMULATION_FILE)
        flowsheet = root / FLOWSHEET_FILE
        self.flowsheet = (
            yaml.safe_load(flowsheet.read_text(encoding="utf-8")) or {}
            if flowsheet.is_file()
            else {}
        )
        units = self.flowsheet.get("units") or {}
        pressure = ucum(str(units.get("pressure") or "bar(a)"))
        self.units = {
            "pressure": pressure,
            "temperature": ucum(str(units.get("temperature") or "°C")),
            "flow": ucum(str(units.get("flow") or "kg/h")),
            "duty": ucum(str(units.get("duty") or "kW")),
            "delta": re.sub(r"\{[ag]\}$", "", pressure),
        }
        self.ids = ids
        self.findings = findings
        self.defaulted = 0

    def unit(self, kind: str) -> str:
        return self.units.get(kind, kind)

    def quantity(self, value: yaml.Node, kind: str, where: str) -> str | None:
        """A spec value as a shared quantity: ``{value, unit?, provenance?, source?}`` or a
        bare number (the unit from *kind*)."""
        text = self.source.text
        if is_number(value):
            prov = marker(line_comment(text, value))
            extra = {"provenance": prov} if prov and prov != "assumed" else {}
            if not prov:
                self.defaulted += 1
            return quantity_text(raw(text, value), self.unit(kind), extra)
        items = {k: v for k, _, v in mapping_items(value)}
        if "value" not in items or not is_number(items["value"]):
            self.findings.append(
                finding(
                    SIMULATION_FILE,
                    "warning",
                    UNCONVERTED,
                    f"{where}: left out: not a number or a {{value}} mapping",
                    line=value.start_mark.line + 1,
                    key=where,
                    hint="give it as {value, unit, provenance} in the source",
                )
            )
            return None
        unit = str(items["unit"].value) if "unit" in items else self.unit(kind)
        extra: dict[str, str] = {}
        prov = items.get("provenance")
        if prov is not None and prov.value != "assumed":
            extra["provenance"] = scalar(str(prov.value))
        if prov is None:
            self.defaulted += 1
        if "source" in items:
            extra["source"] = scalar(str(items["source"].value))
        unknown = [k for k in items if k not in ("value", "unit", "provenance", "source")]
        if unknown:
            self.findings.append(
                finding(
                    SIMULATION_FILE,
                    "info",
                    DROPPED,
                    f"{where}: not carried: {', '.join(unknown)}",
                    line=value.start_mark.line + 1,
                    key=where,
                    hint="pac/simulation-basis has no place for them; cheme-as-code keeps "
                    "reading them from its own file",
                )
            )
        return quantity_text(raw(text, items["value"]), ucum(unit), extra)

    def flow(self, value: yaml.Node, where: str) -> str | None:
        return self.quantity(value, "flow", where)

    def spec(self, step: str, node: yaml.Node, start: int) -> list[str]:
        """The lines of one step's spec, indented under ``specs:``; *start* is where the comments
        above its first field may begin (the end of the step's own line)."""
        text = self.source.text
        out: list[str] = []
        at = start
        for key, key_node, value in mapping_items(node):
            # the comment lines above a field go with it
            out += [f"    {c}" for c in comments_between(text, at, key_node.start_mark.index)]
            at = line_end(text, content_end(value))
            where = f"specs.{step}.{key}"
            one_line = value.start_mark.line == value.end_mark.line
            # in a spec on one line ({efficiency: 0.8}  # note) the comment is the step's
            comment = line_comment(text, value) if one_line and not node.flow_style else ""
            emitted: list[str] = []
            if key in _SPEC_PLAIN:
                emitted.append(f"    {key}: {self.plain(node_data(value))}")
            elif key in _SPEC_QUANTITIES:
                if (q := self.quantity(value, _SPEC_QUANTITIES[key], where)) is not None:
                    emitted.append(f"    {key}: {q}")
            elif key in _SPEC_MAPS:
                parts = []
                for sub, sub_key, item in mapping_items(value):
                    name = sub
                    if key == "recoveries":
                        found = self.ids.get(sub)
                        if found is None:
                            self.findings.append(
                                finding(
                                    SIMULATION_FILE,
                                    "warning",
                                    UNCONVERTED,
                                    f"{where}.{sub}: left out: it names "
                                    + (
                                        "more than one component"
                                        if self.ids.ambiguous(sub)
                                        else "no component"
                                    )
                                    + f" of {MATERIALS_FILE}",
                                    line=sub_key.start_mark.line + 1,
                                    key=f"{where}.{sub}",
                                    hint=f"key it by a component id of {MATERIALS_FILE}",
                                )
                            )
                            continue
                        name = found
                    if (q := self.quantity(item, _SPEC_MAPS[key], f"{where}.{sub}")) is not None:
                        own = line_comment(text, item) if not value.flow_style else ""
                        parts.append(f"      {name}: {q}" + (f"  # {own}" if own else ""))
                emitted += [f"    {key}:", *parts] if parts else [f"    {key}: {{}}"]
            elif key in ("condenser_spec", "reboiler_spec"):
                out += self.end_spec(step, key, node, value, comment)
                continue  # it carries its comment itself
            elif key == "side_draws":
                draws: list[str] = []
                for port, _, draw in mapping_items(value):
                    fields = {k: v for k, _, v in mapping_items(draw)}
                    parts = [
                        f"{k}: {raw(text, fields[k])}" for k in ("stage", "phase") if k in fields
                    ]
                    if (
                        "flow" in fields
                        and (q := self.flow(fields["flow"], f"{where}.{port}.flow")) is not None
                    ):
                        parts.append(f"flow: {q}")
                    own = line_comment(text, draw) if not value.flow_style else ""
                    draws.append(
                        f"      {port}: {{{', '.join(parts)}}}" + (f"  # {own}" if own else "")
                    )
                emitted += [f"    {key}:", *draws] if draws else [f"    {key}: {{}}"]
            else:
                self.findings.append(
                    finding(
                        SIMULATION_FILE,
                        "info",
                        DROPPED,
                        f"{where}: not carried (no place in pac/simulation-basis)",
                        line=value.start_mark.line + 1,
                        key=where,
                        hint="cheme-as-code keeps reading it from its own file",
                    )
                )
            if comment:
                # every comment lands once: on the field's first line, or said to be on a field
                # that is not carried
                if emitted:
                    emitted[0] += f"  # {comment}"
                else:
                    emitted.append(f"    # {key} (not carried): {comment}")
            out += emitted
        return out

    def end_spec(
        self, step: str, key: str, step_node: yaml.Node, value: yaml.Node, comment: str
    ) -> list[str]:
        """A column's condenser or reboiler spec: its flow stays (``FlowSpec``), a reflux ratio
        goes to the step's own ``reflux_ratio`` (the shared spec's actual L/D), every other
        field is reported, never dropped without a word. The comment on its line goes along."""
        where = f"specs.{step}.{key}"
        tail = f"  # {comment}" if comment else ""
        out: list[str] = []
        own = {k for k, _, _ in mapping_items(step_node)}
        for field_name, field_key, field in mapping_items(value):
            if field_name == "flow":
                if (q := self.flow(field, f"{where}.flow")) is not None:
                    out += [f"    {key}:", f"      flow: {q}{tail}"]
                    tail = ""
            elif field_name == "reflux_ratio" and "reflux_ratio" not in own:
                if (q := self.quantity(field, "1", f"{where}.reflux_ratio")) is not None:
                    out.append(f"    reflux_ratio: {q}{tail}")
                    tail = ""
            else:
                self.findings.append(
                    finding(
                        SIMULATION_FILE,
                        "info",
                        DROPPED,
                        f"{where}.{field_name}: not carried (pac/simulation-basis's "
                        f"{key} holds a flow only"
                        + (
                            "; the step states its reflux_ratio already)"
                            if field_name == "reflux_ratio"
                            else ")"
                        ),
                        line=field_key.start_mark.line + 1,
                        key=f"{where}.{field_name}",
                        hint="cheme-as-code keeps reading it from its own file; give the "
                        "column's spec as a flow where the shared basis needs it",
                    )
                )
        if tail:  # nothing of it carried: its comment is not lost all the same
            out.append(f"    # {key} (not carried): {comment}")
        return out

    def plain(self, data: Any) -> str:
        if isinstance(data, dict):
            return "{" + ", ".join(f"{k}: {self.plain(v)}" for k, v in data.items()) + "}"
        if isinstance(data, list):
            return "[" + ", ".join(self.plain(v) for v in data) + "]"
        return scalar(data)


def simulation_document(root: Path, ids: ComponentIds) -> tuple[str | None, list[Any]]:
    """``pac/simulation-basis`` (profile ``pac-process``) of ``process/simulation.yaml`` and the
    flowsheet's cases: the simulator, the property package with its interaction parameters and
    method selection, the cases, the steps left out, the tear streams and every step spec, each
    value with the unit the flowsheet's ``units:`` gives it. A value that states no provenance is
    ``assumed`` (the file's default: a simulation input is the modeller's)."""
    if not (root / SIMULATION_FILE).is_file():
        return None, []
    findings: list[Any] = []
    sim = _Simulation(root, ids, findings)
    data = sim.source.data
    sources = [(SIMULATION_FILE, fingerprint(root, SIMULATION_FILE))]
    # the flowsheet gives the cases and units, the materials the component ids
    for name in (FLOWSHEET_FILE, MATERIALS_FILE):
        if (root / name).is_file():
            sources.append((name, fingerprint(root, name)))
    lines = header("Simulation basis", _version("simulation-basis"), sources, sim.source.text)
    lines += ["profiles: [pac-process/0.3]", "provenance: assumed"]
    if data.get("simulator"):
        lines.append(f"simulator: {scalar(str(data['simulator']))}")
    nodes = {k: v for k, _, v in mapping_items(sim.source.node)}
    package = data.get("property_package")
    if package:
        findings.append(
            finding(
                SIMULATION,
                "info",
                NOTE,
                "property_method.model is the property package's name "
                f"({package!r}); the shared format separates the model from the package",
                hint="write the thermodynamic model's own name (e.g. Peng-Robinson)",
            )
        )
        lines += [
            "",
            "property_method:",
            f"  model: {scalar(str(package))}",
            f"  package: {scalar(str(package))}",
        ]
        parameters = nodes.get("interaction_parameters")
        pairs = []
        # Each kij with its own entry: one left out must not shift the others.
        for item in parameters.value if isinstance(parameters, yaml.SequenceNode) else []:
            entry = node_data(item)
            named = entry.get("components") if isinstance(entry, dict) else None
            components = [ids.get(str(c)) for c in named or []]
            if None in components or len(components) != 2:
                findings.append(
                    finding(
                        SIMULATION_FILE,
                        "warning",
                        UNCONVERTED,
                        f"interaction parameter of {named} left out: a component is not in "
                        f"{MATERIALS_FILE}",
                        line=item.start_mark.line + 1,
                        key=f"interaction_parameters:{named}",
                        hint=f"name both components by their ids in {MATERIALS_FILE}",
                    )
                )
                continue
            kij = {k: v for k, _, v in mapping_items(item)}.get("kij")
            if kij is not None:
                pairs.append((components, kij))
        written = [
            (components, q)
            for components, kij in pairs
            if (q := sim.quantity(kij, "1", "interaction_parameters.kij")) is not None
        ]
        if written:
            lines.append("  interaction_parameters:")
            for components, q in written:
                lines.append(f"    - components: [{', '.join(components)}]")
                lines.append(f"      kij: {q}")
        selection = data.get("method_selection")
        if isinstance(selection, dict):
            chosen: list[str] = []
            facts = dict(selection.get("facts") or {})
            if facts:
                chosen.append("    facts:")
                for key in list(facts):
                    if key.endswith("_unit") and f"{key[:-5]}_value" in facts:
                        continue
                    value = facts[key]
                    if key.endswith("_value") and f"{key[:-6]}_unit" in facts:
                        unit = ucum(str(facts[f"{key[:-6]}_unit"]))
                        chosen.append(
                            f"      {key[:-6]}: {{value: {scalar(value)}, unit: {unit_text(unit)}}}"
                        )
                        sim.defaulted += 1
                    else:
                        chosen.append(f"      {key}: {scalar(value)}")
            if selection.get("substitution"):
                chosen.append(f"    substitution: {scalar(str(selection['substitution']).strip())}")
            lines += ["  selection:", *chosen] if chosen else ["  selection: {}"]
    cases = sim.flowsheet.get("cases") or []
    if cases:
        lines += ["", "cases:"]
        for case in cases:
            if not isinstance(case, dict) or not snake(str(case.get("id") or "")):
                continue
            fields = [("id", snake(str(case["id"])))]
            if case.get("description"):
                fields.append(("description", scalar(str(case["description"]))))
            if case.get("default"):
                fields.append(("default", "true"))
            lines += block(fields)
    for key in ("exclude", "tear_streams"):
        if data.get(key):
            lines += ["", f"{key}: [{', '.join(scalar(str(v)) for v in data[key])}]"]
    specs = nodes.get("specs")
    excluded = {str(v) for v in data.get("exclude") or []}
    if isinstance(specs, yaml.MappingNode):
        kept = []
        for step, step_key, spec in mapping_items(specs):
            if step in excluded:
                findings.append(
                    finding(
                        SIMULATION_FILE,
                        "warning",
                        UNCONVERTED,
                        f"specs.{step} left out: the step is also in exclude:, and an excluded "
                        "step has no spec",
                        line=step_key.start_mark.line + 1,
                        ids=[step],
                        key=f"specs.{step}",
                        hint="remove the step from exclude: or its spec from specs:",
                    )
                )
                continue
            kept.append((step, step_key, spec))
        lines += ["", "specs:" if kept else "specs: {}"]
        specs_key = next(k for name, k, _ in mapping_items(sim.source.node) if name == "specs")
        at = line_end(sim.source.text, specs_key.end_mark.index)
        for step, step_key, spec in kept:
            lines += [
                f"  {c}" for c in comments_between(sim.source.text, at, step_key.start_mark.index)
            ]
            at = line_end(sim.source.text, content_end(spec))
            comment = line_comment(sim.source.text, step_key)
            tail = f"  # {comment}" if comment else ""
            body = (
                sim.spec(step, spec, line_end(sim.source.text, step_key.end_mark.index))
                if isinstance(spec, yaml.MappingNode)
                else []
            )
            # a body of comments alone (its only field not carried) is no mapping: {} it is
            fields = [line for line in body if not line.lstrip().startswith("#")]
            lines.append(f"  {step}:{tail}" if fields else f"  {step}: {{}}{tail}")
            lines += body
    if sim.flowsheet.get("tolerance"):
        findings.append(
            finding(
                SIMULATION,
                "info",
                NOTE,
                f"{FLOWSHEET_FILE} tolerance: not carried as convergence: it is the "
                "balance tolerance, which need not be the simulator's",
                hint="give convergence: in the simulation basis if the simulation uses it",
            )
        )
    other = [
        k
        for k in data
        if k
        not in (
            "schema",
            "kind",
            "simulator",
            "property_package",
            "method_selection",
            "interaction_parameters",
            "exclude",
            "tear_streams",
            "specs",
        )
    ]
    if other:
        findings.append(
            finding(
                SIMULATION,
                "info",
                DROPPED,
                f"not carried from {SIMULATION_FILE}: {', '.join(other)}",
                hint="cheme-as-code keeps reading them from its own file",
            )
        )
    if sim.defaulted:
        findings.append(
            finding(
                SIMULATION,
                "info",
                "cheme.migrate-provenance",
                f"{sim.defaulted} value(s) state no provenance in the source and are "
                "assumed (the file's default)",
                hint="state provenance: given or specified where it applies",
            )
        )
    return "\n".join(lines) + "\n", findings


def derived(root: Path) -> tuple[list[tuple[str, str]], list[Any], ComponentIds]:
    """Every derived document ``(name, text)``, the findings, and the component id map."""
    ids = component_ids(root)
    out: list[tuple[str, str]] = []
    findings: list[Any] = []
    for name, (text, found) in (
        (COMPONENTS, components_document(root, ids)),
        (SIMULATION, simulation_document(root, ids) if ids else (None, [])),
        (EQUIPMENT, equipment_document(root)),
        (LINES, line_document(root)),
        (INSTRUMENTS, instrument_document(root)),
    ):
        findings += found
        if text is not None:
            out.append((name, text))
    return out, findings, ids
