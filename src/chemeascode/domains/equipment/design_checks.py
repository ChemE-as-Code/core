"""Design conditions, materials and process values of the datasheets against what they rest on.

The consistency rules of ADR 0098. Each compares two values the plant already states and that
must agree, or a value with the code limit it is bound by; none sizes or rates anything.

- ``cheme.datasheet-design-pressure``: the design pressure below the highest operating pressure
  the sheet states or the flowsheet gives the streams leaving the item. ASME BPVC VIII-1 UG-21:
  a vessel is designed for at least the most severe coincident pressure expected in normal
  operation. A vessel's, tank's or column's inlet pressure does not count: the arriving line may
  be let down at the nozzle. An **error** only where the comparison is unambiguous: the
  pressure is the item's own (not a column's bottom, where static head is added to a design
  pressure stated at the top; not one side of an exchanger whose single design pressure may be
  either side's), it is the design case's, and the item is above 1.03 barg (15 psig, below which
  Section VIII-1 does not apply, U-1(c)(2)(h), and API 650/620 tanks are designed otherwise).
  Else a **warning**.
- ``cheme.datasheet-mdmt`` (error): the minimum design metal temperature (MDMT) warmer than the
  coldest operating temperature the sheet states, or than its design temperature. ASME BPVC
  VIII-1 UG-20(b): the MDMT is not warmer than the coldest metal temperature expected in
  service. A coincident-pressure MDMT (UCS-66(b), a colder MDMT at reduced pressure) is not
  considered.
- ``cheme.datasheet-material-temperature`` (warning): carbon steel, not impact tested, at a
  coldest metal temperature below -29 degC (-20 degF), the lowest MDMT at which ASME BPVC VIII-1
  UG-20(f) exempts carbon steel from impact testing; below it UCS-66 and its curves decide, a
  screening, not a verdict.
- ``cheme.datasheet-process-mismatch`` (warning): a datasheet process value that names the
  flowsheet stream it comes from (``process/flowsheet.yaml stream S48 (case design)``, as
  ``cheme datasheets draft`` writes it), or a ``duty_kw`` whose sheet lists one energy stream,
  differing from that stream beyond the plant's tolerance (``tolerances:`` of checks.yaml).
- ``cheme.datasheet-spare-mismatch`` (warning): a set of installed identical items, tags that
  differ only in a final letter (P-101A, P-101B) of the same class, whose datasheets give
  different process values.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from chemeascode.foundation.findings import Finding
from chemeascode.foundation.workspace import Workspace
from chemeascode.foundation.yamlsource import _compose, _entries, _yaml_line

#: kPa: a gauge pressure is read against the standard atmosphere.
ATMOSPHERE = 101.325
#: degC: the lowest MDMT at which ASME VIII-1 UG-20(f) exempts carbon steel from impact testing
#: (-20 degF).
CARBON_STEEL_EXEMPT_DEGC = -29.0
#: barg: 15 psig. At or below it ASME VIII-1 does not apply (U-1(c)(2)(h)); API 650 and 620
#: tanks are designed otherwise: a design pressure there gives no error.
LOW_PRESSURE_BARG = 1.03
#: Slack for numbers written rounded: 0.01 bar, 0.01 K.
SLACK_BAR = 0.01
SLACK_K = 0.01

#: Operating keys that state the item's own pressure (not a utility side, not a difference).
PRESSURE_KEYS = (
    "pressure",
    "operating_pressure",
    "inlet_pressure",
    "outlet_pressure",
    "suction_pressure",
    "discharge_pressure",
    "maximum_pressure",
    "maximum_operating_pressure",
    "top_pressure",
    "bottom_pressure",
)
#: Equipment types (substrings of the datasheet's ``type``) whose inlet may be let down at the
#: nozzle (a flash drum, a storage tank fed from a higher-pressure line): their inlet pressure
#: is the arriving line's, not theirs. Their own pressure is that of what leaves them.
LETDOWN_TYPES = (
    "Vessel",
    "Tank",
    "Drum",
    "Separator",
    "Column",
    "Tower",
    "Flash",
    "Sphere",
    "Silo",
    "Receiver",
    "Accumulator",
)
INLET_KEYS = ("inlet_pressure",)
#: Column types: their design pressure is stated at the top; the bottom adds static head.
COLUMN_TYPES = ("Column", "Tower")
#: Operating keys of a pressure below a liquid head (a column's or vessel's bottom).
HEAD_KEYS = ("bottom_pressure",)
#: Exchanger types: a node of one has a stream per side, and a single design pressure may be
#: either side's.
EXCHANGER_TYPES = (
    "Exchanger",
    "Cooler",
    "Condenser",
    "Reboiler",
    "Boiler",
    "Heater",
    "Vaporizer",
    "Vaporiser",
    "Evaporator",
    "Furnace",
    "Economizer",
    "Economiser",
    "Superheater",
)
#: Operating keys that state a temperature the metal sees at its coldest (not a maximum).
TEMPERATURE_KEYS = (
    "temperature",
    "operating_temperature",
    "inlet_temperature",
    "outlet_temperature",
    "suction_temperature",
    "discharge_temperature",
    "minimum_temperature",
    "minimum_operating_temperature",
    "top_temperature",
    "bottom_temperature",
)
#: Design keys of the MDMT.
MDMT_KEYS = ("minimum_design_metal_temperature_degc", "mdmt_degc", "mdmt")
#: ``source`` text that names the stream a value was copied from.
STREAM_SOURCE = re.compile(r"process/flowsheet\.yaml stream (\S+?) \(case ([\w.-]+)\)")
#: Datasheet keys whose spares must agree: process quantities, not counts or names.
SPARE_WORDS = (
    "pressure",
    "temperature",
    "flow",
    "head",
    "power",
    "duty",
    "npsh",
    "speed",
    "density",
    "viscosity",
)
#: A tag of one of a set of identical installed items: its base and the final letter.
SPARE_TAG = re.compile(r"^(?P<base>.*\d)(?P<letter>[A-Z])$")


@dataclass
class _Sheet:
    tag: str
    name: str
    path: Path
    data: dict[str, Any]
    document: Any = None

    def line(self, where: list[str | int]) -> int | None:
        if self.document is None:
            self.document = _compose(self.path)
        return _yaml_line(self.document, where)


def _sheets(workspace: Workspace) -> list[_Sheet]:
    from chemeascode.domains.equipment.datasheets import datasheet_paths

    found = []
    for path in datasheet_paths(workspace):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue  # validate reports the file
        if not isinstance(data, dict) or not data.get("tag"):
            continue
        found.append(_Sheet(str(data["tag"]).strip(), workspace.relative(path), path, data))
    return found


def _value(entry: Any) -> tuple[float | None, str]:
    """A datasheet field's number and unit (None for TBD, supplier, text)."""
    unit = ""
    if isinstance(entry, dict):
        unit = str(entry.get("unit") or "")
        entry = entry.get("value")
    if isinstance(entry, bool) or not isinstance(entry, int | float):
        return None, unit
    return float(entry), unit


def to_kpa_a(value: float, unit: str) -> float | None:
    """An absolute pressure in kPa; gauge units read against the standard atmosphere."""
    from chemeascode.foundation.units import UnitError, convert_units

    text = unit.strip()
    text = {"barg": "bar(g)", "bara": "bar(a)", "kPag": "kPa(g)", "kPaa": "kPa(a)"}.get(text, text)
    if text in ("", "kPa"):
        return None  # not said whether absolute or gauge
    try:
        return convert_units(value, text, "kPa(a)", ambient_kpa=ATMOSPHERE)
    except (UnitError, ValueError):
        return None


def to_kelvin(value: float, unit: str) -> float | None:
    from chemeascode.foundation.units import UnitError, convert_units

    text = {"degC": "°C", "C": "°C", "degc": "°C"}.get(unit.strip(), unit.strip())
    if not text:
        return None
    try:
        return convert_units(value, text, "K")
    except (UnitError, ValueError):
        return None


def _operating(sheet: _Sheet, keys: tuple[str, ...]) -> Iterator[tuple[str, float, str]]:
    operating = sheet.data.get("operating") or {}
    if not isinstance(operating, dict):
        return
    for key in keys:
        if key in operating:
            value, unit = _value(operating[key])
            if value is not None:
                yield key, value, unit


def _finding(sheet: _Sheet, level: str, rule: str, message: str, where, hint: str, key: str):
    return Finding(
        sheet.name,
        level,  # type: ignore[arg-type]
        rule,
        f"{sheet.tag} {message}",
        line=sheet.line(where),
        ids=[sheet.tag],
        hint=hint,
        key=f"{sheet.tag}/{key}",
    )


# -- design pressure and temperature ----------------------------------------------------------


def _design_pressure(sheet: _Sheet, listed: Any) -> tuple[float | None, list[str | int]]:
    """The one design pressure (barg) of the sheet, else the list's; None when the sheet gives
    one per side (a two-side exchanger: which side an operating value is on is not said)."""
    design = sheet.data.get("design") or {}
    if not isinstance(design, dict):
        return None, []
    sided = [k for k in design if k.endswith("pressure_barg") and k != "pressure_barg"]
    if sided:
        return None, []
    if "pressure_barg" in design:
        value, unit = _value(design["pressure_barg"])
        if value is not None and unit in ("", "barg", "bar(g)"):
            return value, ["design", "pressure_barg"]
        return None, []
    if listed is not None and listed.design_pressure_barg is not None:
        return float(listed.design_pressure_barg), ["tag"]
    return None, []


def letdown_type(sheet: _Sheet) -> bool:
    """Whether the item's inlet may be let down at its nozzle (:data:`LETDOWN_TYPES`)."""
    kind = str(sheet.data.get("type") or "")
    return any(word in kind for word in LETDOWN_TYPES)


def outlet_pressures(process: Any, tag: str) -> Iterator[tuple[float, str, str, str]]:
    """``(kPa(a), "stream S (case C)", stream id, case)`` of each material stream that leaves a
    flowsheet node linking *tag* and no other item, in each case: the pressure the item itself
    runs at. (A node standing for several items, an absorber with its regenerator, gives no
    pressure of any one of them.)"""
    from chemeascode.domains.equipment.fill import _linked_nodes
    from chemeascode.foundation.units import convert_units

    if process is None:
        return
    nodes = {
        node_id
        for node_id in _linked_nodes(process, tag)
        if sum(lk.target == "equipment" for lk in process.nodes[node_id].links) == 1
    }
    unit = process.flowsheet.units.pressure
    for stream in process.flowsheet.streams:
        if stream.kind == "energy" or stream.from_.split(".", 1)[0] not in nodes:
            continue
        for case, state in stream.state.items():
            if state is None or state.pressure is None:
                continue
            try:
                kpa = convert_units(
                    float(state.pressure.value),
                    state.pressure.unit or unit,
                    "kPa(a)",
                    ambient_kpa=ATMOSPHERE,
                )
            except (TypeError, ValueError):
                continue
            yield kpa, f"stream {stream.id} (case {case})", stream.id, case


def _kind(sheet: _Sheet, words: tuple[str, ...]) -> bool:
    kind = str(sheet.data.get("type") or "")
    return any(word in kind for word in words)


def _design_case(process: Any) -> str | None:
    return process.flowsheet.default_case() if process is not None else None


def design_pressure_findings(sheet: _Sheet, listed: Any, process: Any = None) -> list[Finding]:
    """``cheme.datasheet-design-pressure``: an error where the highest unambiguous operating
    pressure exceeds the design pressure, else a warning where any does (module docstring)."""
    design, where = _design_pressure(sheet, listed)
    if design is None or design < 0:  # a vacuum rating is an external design case
        return []
    keys = PRESSURE_KEYS
    if letdown_type(sheet):
        keys = tuple(k for k in PRESSURE_KEYS if k not in INLET_KEYS)
    column = _kind(sheet, COLUMN_TYPES)
    # (kPa(a), what it is, why it is not unambiguous: "" when it is)
    candidates: list[tuple[float, str, str]] = []
    for key, value, unit in _operating(sheet, keys):
        kpa = to_kpa_a(value, unit)
        if kpa is None:
            continue
        why = "a bottom pressure, with the liquid head" if key in HEAD_KEYS else ""
        if column and key == "outlet_pressure":
            why = "a column outlet, which may be its bottom"
        candidates.append((kpa, key, why))
    outlets = list(outlet_pressures(process, sheet.tag))
    design_case = _design_case(process)
    sides = _kind(sheet, EXCHANGER_TYPES) and len({o[2] for o in outlets}) > 1
    top = {}  # a column's lowest outlet in each case: its overhead
    for kpa, _, stream_id, case in outlets:
        if case not in top or kpa < top[case][0]:
            top[case] = (kpa, stream_id)
    for kpa, origin, stream_id, case in outlets:
        why = ""
        if case != design_case:
            why = f"case {case}, not the design case {design_case}"
        elif sides:
            why = "one side of an exchanger with one design pressure for both"
        elif column and top[case][1] != stream_id:
            why = "a column outlet below its top, with the liquid head"
        candidates.append((kpa, f"outlet {origin}", why))
    over = [c for c in candidates if (c[0] - ATMOSPHERE) / 100.0 > design + SLACK_BAR]
    if not over:
        return []
    low = design <= LOW_PRESSURE_BARG
    sure = [c for c in over if not c[2]]
    level = "error" if sure and not low else "warning"
    kpa, what, why = max(sure if level == "error" else over, key=lambda c: c[0])
    gauge = (kpa - ATMOSPHERE) / 100.0
    origin = "here" if where and where[0] == "design" else "in the equipment list"
    if level == "error":
        note = ""
    elif low:
        note = (
            f" (a warning: at {design:g} barg, at most 15 psig, ASME VIII-1 does not apply and "
            "a tank is designed to API 650/620)"
        )
    else:
        note = f" (a warning: {why})"
    return [
        _finding(
            sheet,
            level,
            "cheme.datasheet-design-pressure",
            f"design pressure {design:g} barg ({origin}) is below its operating "
            f"{what} {kpa:g} kPa(a) = {gauge:.2f} barg{note}",
            where or (["operating", what] if what in PRESSURE_KEYS else ["tag"]),
            "the design pressure covers the highest pressure in normal operation (ASME VIII-1 "
            "UG-21): raise it in the datasheet and the equipment list, or correct the "
            "operating value",
            f"design-pressure/{what}",
        )
    ]


def _coldest(sheet: _Sheet) -> tuple[float, str] | None:
    coldest: tuple[float, str] | None = None
    for key, value, unit in _operating(sheet, TEMPERATURE_KEYS):
        kelvin = to_kelvin(value, unit)  # no unit: not known, not kelvin
        if kelvin is not None and (coldest is None or kelvin < coldest[0]):
            coldest = (kelvin, key)
    return coldest


def _mdmt(sheet: _Sheet) -> tuple[float, str] | None:
    """The sheet's MDMT in K and its key."""
    design = sheet.data.get("design") or {}
    if not isinstance(design, dict):
        return None
    for key in MDMT_KEYS:
        if key in design:
            value, unit = _value(design[key])
            if value is None:
                return None
            kelvin = to_kelvin(value, unit or ("°C" if key.endswith("degc") else ""))
            return (kelvin, key) if kelvin is not None else None
    return None


def mdmt_findings(sheet: _Sheet) -> list[Finding]:
    mdmt = _mdmt(sheet)
    if mdmt is None:
        return []
    kelvin, key = mdmt
    findings = []
    coldest = _coldest(sheet)
    if coldest is not None and kelvin > coldest[0] + SLACK_K:
        findings.append(
            _finding(
                sheet,
                "error",
                "cheme.datasheet-mdmt",
                f"MDMT {kelvin - 273.15:g} degC is warmer than its operating {coldest[1]} "
                f"{coldest[0]:g} K ({coldest[0] - 273.15:.1f} degC)",
                ["design", key],
                "the MDMT is not warmer than the coldest metal temperature in service (ASME "
                "VIII-1 UG-20(b)): lower it, or correct the operating value (a coincident-"
                "pressure MDMT by UCS-66(b) is not considered here)",
                "mdmt/operating",
            )
        )
    section = sheet.data.get("design")
    design = section.get("temperature_degc") if isinstance(section, dict) else None
    value, unit = _value(design)
    top = to_kelvin(value, unit or "°C") if value is not None else None
    if top is not None and kelvin > top + SLACK_K:
        findings.append(
            _finding(
                sheet,
                "error",
                "cheme.datasheet-mdmt",
                f"MDMT {kelvin - 273.15:g} degC is warmer than its design temperature "
                f"{top - 273.15:g} degC",
                ["design", key],
                "the MDMT is the lower and the design temperature the upper limit of the "
                "metal temperature: one of them is wrong",
                "mdmt/design",
            )
        )
    return findings


# -- materials ---------------------------------------------------------------------------------


def material_class_of(text: str) -> str | None:
    """The class a material's text names, where it is plainly said: carbon steel (not impact
    tested), low-temperature carbon steel, or None (another class, or not clear)."""
    t = " ".join(str(text).lower().replace("-", " ").split())
    if any(
        k in t
        for k in (
            "low temperature carbon steel",
            "ltcs",
            "impact tested",
            "impact test",
            "charpy",
        )
    ):
        return "low_temperature_carbon_steel"
    if "carbon steel" in t and not any(
        k in t
        for k in ("alloy", "stainless", "clad", "lined", "lining", "refractory", "duplex", "nickel")
    ):
        return "carbon_steel"
    return None


def _sheet_classes(sheet: _Sheet) -> list[tuple[str, str]]:
    """(part, class) of every material of the sheet with a class or a plainly said one."""
    found = []
    materials = sheet.data.get("materials")
    if not isinstance(materials, dict):
        return []  # not the schema's shape: validate reports it
    for part, entry in materials.items():
        if isinstance(entry, dict):
            cls = entry.get("material_class") or material_class_of(str(entry.get("value") or ""))
        else:
            cls = material_class_of(str(entry))
        if cls:
            found.append((str(part), cls))
    return found


def coldest_metal(sheet: _Sheet) -> tuple[float, str] | None:
    """The coldest metal temperature the sheet states (K): its MDMT, else its coldest
    operating temperature; with what it is."""
    mdmt = _mdmt(sheet)
    if mdmt is not None:
        return mdmt[0], f"MDMT {mdmt[0] - 273.15:g} degC"
    coldest = _coldest(sheet)
    if coldest is not None:
        return coldest[0], f"operating {coldest[1]} {coldest[0] - 273.15:.1f} degC"
    return None


def material_temperature_findings(sheet: _Sheet) -> list[Finding]:
    cold = coldest_metal(sheet)
    if cold is None or cold[0] - 273.15 >= CARBON_STEEL_EXEMPT_DEGC:
        return []
    return [
        _finding(
            sheet,
            "warning",
            "cheme.datasheet-material-temperature",
            f"materials.{part} is carbon steel, not impact tested, at {cold[1]}, below "
            f"{CARBON_STEEL_EXEMPT_DEGC:g} degC",
            ["materials", part],
            "below -29 degC (-20 degF) carbon steel needs impact testing (ASME VIII-1 UG-20(f), "
            "UCS-66): choose impact-tested low-temperature carbon steel (material_class "
            "low_temperature_carbon_steel) or confirm the exemption by UCS-66",
            f"material/{part}",
        )
        for part, cls in _sheet_classes(sheet)
        if cls == "carbon_steel"
    ]


def list_material_findings(
    workspace: Workspace, equipment: Any, sheets: dict[str, _Sheet]
) -> list[Finding]:
    """``cheme.datasheet-material-temperature`` on the equipment list: an item the list gives
    plain carbon steel whose datasheet states a coldest metal temperature below -29 degC."""
    path = workspace.list_file("equipment")
    if equipment is None or path is None:
        return []
    items = list(equipment.equipment)
    entries = None
    findings = []
    for index, item in enumerate(items):
        sheet = sheets.get(item.tag.strip())
        if sheet is None or not item.material or material_class_of(item.material) != "carbon_steel":
            continue
        cold = coldest_metal(sheet)
        if cold is None or cold[0] - 273.15 >= CARBON_STEEL_EXEMPT_DEGC:
            continue
        if entries is None:
            entries = _entries(path, workspace.list_key("equipment"), len(items))
        findings.append(
            Finding(
                workspace.relative(path),
                "warning",
                "cheme.datasheet-material-temperature",
                f"{item.tag}: material {item.material!r} is carbon steel, not impact tested, "
                f"and its datasheet gives {cold[1]}, below {CARBON_STEEL_EXEMPT_DEGC:g} degC",
                line=entries[index].line if index < len(entries) else None,
                ids=[item.tag],
                hint="below -29 degC (-20 degF) carbon steel needs impact testing (ASME VIII-1 "
                "UG-20(f), UCS-66): impact-tested low-temperature carbon steel, as the "
                "datasheet should say too",
                key=f"{item.tag}/material",
            )
        )
    return findings


# -- process values against the flowsheet ------------------------------------------------------


def _stream_quantity(process: Any, stream: Any, case: str, kind: str) -> tuple[float, str] | None:
    """The stream's pressure (kPa(a)), temperature (K), mass flow (kg/h) or duty (kW)."""
    from chemeascode.domains.process.model import stream_flows
    from chemeascode.foundation.units import UnitError, convert_units

    fs = process.flowsheet
    state = stream.state.get(case)
    if state is None:
        return None
    try:
        if kind == "pressure" and state.pressure is not None:
            unit = state.pressure.unit or fs.units.pressure
            return convert_units(
                float(state.pressure.value), unit, "kPa(a)", ambient_kpa=ATMOSPHERE
            ), "kPa(a)"
        if kind == "temperature" and state.temperature is not None:
            unit = state.temperature.unit or fs.units.temperature
            return convert_units(float(state.temperature.value), unit, "K"), "K"
        if kind == "duty" and state.duty is not None:
            unit = state.duty.unit or fs.units.duty
            return abs(convert_units(float(state.duty.value), unit, "kW")), "kW"
    except (UnitError, ValueError, TypeError):
        return None
    if kind == "flow":
        flows = stream_flows(process, stream, case)
        return (flows.total, "kg/h") if flows.total is not None else None
    return None


def _sheet_quantity(key: str, value: float, unit: str) -> tuple[str, float] | None:
    """What a datasheet value is (pressure, temperature, flow, duty) in the stream's unit."""
    from chemeascode.foundation.units import UnitError, convert_units

    name = key.lower()
    if "pressure" in name and not any(w in name for w in ("drop", "differential", "delta")):
        kpa = to_kpa_a(value, unit)
        return ("pressure", kpa) if kpa is not None else None
    if "temperature" in name:
        kelvin = to_kelvin(value, unit)  # no unit: not known
        return ("temperature", kelvin) if kelvin is not None else None
    if "duty" in name:
        try:
            return "duty", abs(convert_units(value, unit or "kW", "kW"))
        except (UnitError, ValueError):
            return None
    if "flow" in name and unit in ("kg/h", "t/h", "kg/s", "t/d"):
        factor = {"kg/h": 1.0, "t/h": 1000.0, "kg/s": 3600.0, "t/d": 1000.0 / 24.0}[unit]
        return "flow", value * factor
    return None


def _differs(kind: str, sheet_value: float, stream_value: float, tol: Any) -> bool:
    if kind == "temperature":
        return abs(sheet_value - stream_value) > tol.datasheet_process_kelvin
    scale = max(abs(sheet_value), abs(stream_value))
    return scale > 0 and abs(sheet_value - stream_value) > tol.datasheet_process_relative * scale


def _energy_streams(sheet: _Sheet, process: Any) -> list[Any]:
    """The energy streams the sheet lists (type_specific.process_streams, operating.streams),
    else those at the flowsheet nodes that link its tag."""
    from chemeascode.domains.equipment.fill import linked_streams

    streams = {s.id: s for s in process.flowsheet.streams}
    named: list[str] = []
    specific = sheet.data.get("type_specific")
    listed = (specific.get("process_streams") if isinstance(specific, dict) else None) or []
    if isinstance(listed, list):
        named += [str(x.get("stream")) for x in listed if isinstance(x, dict) and x.get("stream")]
    operating = sheet.data.get("operating") or {}
    if isinstance(operating, dict) and isinstance(operating.get("streams"), list):
        named += [str(x) for x in operating["streams"]]
    found = [streams[n] for n in dict.fromkeys(named) if n in streams]
    if not found:
        found = linked_streams(process, sheet.tag)
    return [s for s in found if s.kind == "energy"]


def datasheet_streams(data: dict[str, Any], process: Any, tag: str) -> list[str]:
    """The flowsheet streams a datasheet (its parsed YAML) rests on: those its values name as
    their source, its ``type_specific.process_streams`` and ``operating.streams``, and the
    streams at the flowsheet nodes that link its tag."""
    from chemeascode.domains.equipment.fill import linked_streams

    named: list[str] = []
    for section in ("operating", "type_specific"):
        values = data.get(section) or {}
        if not isinstance(values, dict):
            continue
        for entry in values.values():
            if isinstance(entry, dict):
                named += [s for s, _ in STREAM_SOURCE.findall(str(entry.get("source") or ""))]
    specific = data.get("type_specific")
    listed = (specific.get("process_streams") if isinstance(specific, dict) else None) or []
    if isinstance(listed, list):
        named += [str(x.get("stream")) for x in listed if isinstance(x, dict) and x.get("stream")]
    operating = data.get("operating") or {}
    if isinstance(operating, dict) and isinstance(operating.get("streams"), list):
        named += [str(x) for x in operating["streams"]]
    named += [s.id for s in linked_streams(process, tag)]
    known = {s.id for s in process.flowsheet.streams}
    return [s for s in dict.fromkeys(named) if s in known]


def process_mismatch_findings(sheets: list[_Sheet], process: Any, tol: Any) -> list[Finding]:
    if process is None:
        return []
    streams = {s.id: s for s in process.flowsheet.streams}
    cases = [c.id for c in process.flowsheet.cases]
    findings: list[Finding] = []
    for sheet in sheets:
        for section in ("operating", "type_specific"):
            values = sheet.data.get(section) or {}
            if not isinstance(values, dict):
                continue
            for key, entry in values.items():
                if not isinstance(entry, dict):
                    continue
                value, unit = _value(entry)
                if value is None:
                    continue
                named = set(STREAM_SOURCE.findall(str(entry.get("source") or "")))
                if len(named) != 1:
                    continue
                ((stream_id, case),) = named
                stream = streams.get(stream_id)
                quantity = _sheet_quantity(key, value, unit)
                if stream is None or case not in cases or quantity is None:
                    continue
                kind, sheet_value = quantity
                found = _stream_quantity(process, stream, case, kind)
                if found is None or not _differs(kind, sheet_value, found[0], tol):
                    continue
                findings.append(
                    _finding(
                        sheet,
                        "warning",
                        "cheme.datasheet-process-mismatch",
                        f"{section}.{key} {value:g} {unit} differs from stream {stream_id} "
                        f"(case {case}): {found[0]:.6g} {found[1]}",
                        [section, key],
                        "the value names the stream it comes from: copy the stream's current "
                        "value (cheme datasheets draft or fill), or give the source it really "
                        "has",
                        f"process/{section}.{key}",
                    )
                )
        findings += _duty_findings(sheet, process, cases, tol)
    return findings


def _duty_findings(sheet: _Sheet, process: Any, cases: list[str], tol: Any) -> list[Finding]:
    specific = sheet.data.get("type_specific") or {}
    if not isinstance(specific, dict) or "duty_kw" not in specific:
        return []
    value, unit = _value(specific["duty_kw"])
    if value is None:
        return []
    entry = specific["duty_kw"]
    if isinstance(entry, dict) and STREAM_SOURCE.search(str(entry.get("source") or "")):
        return []  # compared above, with the stream it names
    energy = _energy_streams(sheet, process)
    if len(energy) != 1:
        return []  # none, or several: which one the duty is is not said
    stream = energy[0]
    operating = sheet.data.get("operating") or {}
    case = operating.get("case") if isinstance(operating, dict) else None
    case = case if case in cases else (cases[0] if cases else None)
    quantity = _sheet_quantity("duty_kw", value, unit or "kW")
    if case is None or quantity is None:
        return []
    found = _stream_quantity(process, stream, case, "duty")
    if found is None or not _differs("duty", quantity[1], found[0], tol):
        return []
    return [
        _finding(
            sheet,
            "warning",
            "cheme.datasheet-process-mismatch",
            f"type_specific.duty_kw {value:g} {unit or 'kW'} differs from its energy stream "
            f"{stream.id} (case {case}): {found[0]:.6g} kW",
            ["type_specific", "duty_kw"],
            "the duty is the energy stream's: copy its current value, or say in the source "
            "why it differs (and name the stream there as process/flowsheet.yaml stream "
            f"{stream.id} (case {case}) only if it is the stream's)",
            "process/type_specific.duty_kw",
        )
    ]


# -- identical installed items ---------------------------------------------------------------


def _process_values(sheet: _Sheet) -> dict[tuple[str, str], tuple[float, str]]:
    found = {}
    for section in ("operating", "design", "type_specific"):
        values = sheet.data.get(section) or {}
        if not isinstance(values, dict):
            continue
        for key, entry in values.items():
            if not any(w in key.lower() for w in SPARE_WORDS):
                continue
            value, unit = _value(entry)
            if value is not None:
                found[(section, key)] = (value, unit)
    return found


def spare_findings(sheets: list[_Sheet], tol: Any) -> list[Finding]:
    groups: dict[tuple[str, str], list[_Sheet]] = {}
    for sheet in sheets:
        match = SPARE_TAG.match(sheet.tag)
        if match:
            key = (match["base"], str(sheet.data.get("type") or ""))
            groups.setdefault(key, []).append(sheet)
    findings: list[Finding] = []
    for members in groups.values():
        if len(members) < 2:
            continue
        members.sort(key=lambda s: s.tag)
        first = members[0]
        reference = _process_values(first)
        for other in members[1:]:
            values = _process_values(other)
            for where in sorted(set(reference) & set(values)):
                (a, unit_a), (b, unit_b) = reference[where], values[where]
                scale = max(abs(a), abs(b))
                if unit_a != unit_b or scale == 0 or abs(a - b) <= tol.spare_relative * scale:
                    continue
                section, key = where
                findings.append(
                    _finding(
                        other,
                        "warning",
                        "cheme.datasheet-spare-mismatch",
                        f"{section}.{key} {b:g} {unit_b} differs from {first.tag}'s {a:g} "
                        f"{unit_a} ({first.name}): installed identical items have one duty",
                        [section, key],
                        f"change {first.tag} and {other.tag} together; if they are not "
                        "identical, give them tags that are not one base with a letter",
                        f"spare/{first.tag}/{section}.{key}",
                    )
                )
    return findings


# -- the entry point --------------------------------------------------------------------------


def design_findings(workspace: Workspace, equipment: Any | None, process: Any) -> list[Finding]:
    """Every rule of this module on the plant's datasheets (and the equipment list); *process*
    is the flowsheet as last loaded (None: the process-value rule does not run)."""
    from chemeascode.foundation.acceptance import tolerances

    sheets = _sheets(workspace)
    if not sheets:
        return []
    listed = {item.tag.strip(): item for item in equipment.equipment} if equipment else {}
    findings: list[Finding] = []
    for sheet in sheets:
        findings += design_pressure_findings(sheet, listed.get(sheet.tag), process)
        findings += mdmt_findings(sheet)
        findings += material_temperature_findings(sheet)
    findings += list_material_findings(workspace, equipment, {s.tag: s for s in sheets})
    tol = tolerances(workspace)
    findings += spare_findings(sheets, tol)
    findings += process_mismatch_findings(sheets, process, tol)
    return findings
