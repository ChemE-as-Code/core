"""ADR 0080's derivation of the lists into ``pac/`` (``pac/equipment-list``, ``pac/line-list``,
``pac/instrument-list``), kept only to tell a copy as derived from one edited by hand.

ADR 0095 made the lists themselves the shared source and removes these copies; before it does,
:func:`chemeascode.project.pac_migration.lists.migrate_lists` compares each copy with what this
derivation writes from the list now (while the copy's recorded source has not changed), so an
edit made to the copy is never removed silently. The code is ADR 0080's as it was.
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
    UNCONVERTED,
    finding,
    is_number,
    line_comment,
    mapping_items,
    marker,
    node_data,
    quantity_text,
    raw,
    scalar,
)
from chemeascode.project.pac_migration.documents import (
    BOUNDARIES,
    EQUIPMENT,
    EQUIPMENT_FILE,
    INSTRUMENTS,
    INSTRUMENTS_FILE,
    LINES,
    LINES_FILE,
    _Source,
    _version,
    block,
    fingerprint,
    header,
    tag_id,
)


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
