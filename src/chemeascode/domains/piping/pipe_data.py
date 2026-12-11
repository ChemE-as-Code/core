"""Pipe sizes for the 3D model: outside diameter by DN (package data, ``data/pipe-od.yaml``),
insulation thickness by the line list's ``insulation`` (``piping/pipe-specs.yaml``, else
assumed defaults), and the pipe class of a line.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import yaml

DATA = Path(__file__).parent / "data" / "pipe-od.yaml"


@cache
def _table() -> dict[str, Any]:
    return yaml.safe_load(DATA.read_text(encoding="utf-8"))


#: DN of the nominal pipe sizes below NPS 4 (ISO 6708 / ASME B36.10M).
_NPS_TO_DN = {
    0.125: 6.0,
    0.25: 8.0,
    0.375: 10.0,
    0.5: 15.0,
    0.75: 20.0,
    1.0: 25.0,
    1.25: 32.0,
    1.5: 40.0,
    2.0: 50.0,
    2.5: 65.0,
    3.0: 80.0,
    3.5: 90.0,
}
#: The standard nominal pipe sizes from NPS 4 up (ASME B36.10M); their DN is 25 x NPS.
_NPS_LARGE = frozenset(
    (4, 5, 6, *range(8, 37, 2), *range(38, 49, 2), 52, 56, 60, 64, 68, 72, 76, 80)
)
_FRACTIONS = {"½": " 1/2", "¼": " 1/4", "¾": " 3/4", "⅛": " 1/8", "⅜": " 3/8"}
#: A size in a text: ``24"``, ``1 1/2"``, ``1-1/2"``, ``3/4"``, ``1.5 in``, ``NPS 24``, ``80``,
#: ``100/80`` (a metric reducer), with its inch mark or ``NPS`` prefix when it has one.
_SIZE = re.compile(
    r"(?P<nps>\bNPS\s*[:\-]?\s*)?"
    r"(?:(?P<whole>\d+)(?:\s*-\s*|\s+)(?P<num>\d+)\s*/\s*(?P<den>\d+)"
    r"|(?P<fnum>\d+)\s*/\s*(?P<fden>\d+)"
    r"|(?P<plain>\d*\.\d+|\d+))"
    r"(?P<unit>\s*(?:\"|”|“|″|＂|''|inch(?:es)?\b|in\b|NPS\b))?"
    r"(?P<mm>\s*mm\b)?",
    re.IGNORECASE,
)
#: A NominalDiameterTypeRepresentation that says the numerical value is in inches.
_INCH_KIND = re.compile(r"^\s*(?:NPS|inch(?:es)?|in|\"|NPS\s*inch)\s*$", re.IGNORECASE)


def nps_to_dn(nps: float) -> float | None:
    """The DN of a nominal pipe size in inches: 24 -> 600, 1.5 -> 40, 0.75 -> 20; None for a
    size that is not a standard one (4.5, 7, 1 3/4)."""
    for size, dn in _NPS_TO_DN.items():
        if abs(size - nps) < 1e-6:
            return dn
    if float(nps).is_integer() and int(nps) in _NPS_LARGE:
        return 25.0 * nps
    return None


def _inch_fraction(num: int, den: int) -> bool:
    """Whether a fraction without a unit reads as inches (``1/2``, ``3/4``, ``3/8``), not as a
    metric reducer (``100/80``)."""
    return 0 < num < den and den in (2, 4, 8)


def _sizes(value: str) -> list[re.Match[str]]:
    for char, spelled in _FRACTIONS.items():
        value = value.replace(char, spelled)
    return list(_SIZE.finditer(value))


def _is_inch(found: re.Match[str]) -> bool:
    return bool(found.group("unit") or found.group("nps")) and not found.group("mm")


def parse_dn(text: Any) -> float | None:
    """The DN of a nominal diameter, mm: ``DN80``, ``DN 80``, ``80``, ``80 mm``, 80 -> 80.0; an
    inch size (``24"``, ``1 1/2"``, ``3/4"``, ``1-1/2"``, ``1.5 in``, ``NPS 24``) -> its DN (600,
    40, 20, 40, 40, 600); a metric reducer ``100/80`` -> 100, its first DN. A size with an inch
    mark wins over a bare number (``Class 150 3"`` -> 80). None when there is none, or the inch
    size is not a standard one."""
    if text is None or isinstance(text, bool):
        return None
    if isinstance(text, int | float):
        return float(text) if math.isfinite(text) and text > 0 else None
    value = str(text).strip()
    metric = re.search(r"\bDN\s*(\d+(?:[.,]\d+)?)", value, re.IGNORECASE)
    if metric:
        return float(metric.group(1).replace(",", ".")) or None
    found = _sizes(value)
    if not found:
        return None
    size = next((m for m in found if _is_inch(m)), found[0])
    inch = _is_inch(size)
    metric_unit = bool(size.group("mm"))
    if size.group("num"):
        whole, num, den = (int(size.group(k)) for k in ("whole", "num", "den"))
        if den == 0:
            return None
        if (inch and 0 < num < den) or (not metric_unit and _inch_fraction(num, den)):
            return nps_to_dn(whole + num / den)
        if inch:
            return None
        return float(whole) or None
    if size.group("fnum"):
        num, den = int(size.group("fnum")), int(size.group("fden"))
        if den == 0:
            return None
        if (inch and 0 < num < den) or (not metric_unit and _inch_fraction(num, den)):
            return nps_to_dn(num / den)
        if inch:
            return None
        return float(num) or None
    number = float(size.group("plain"))
    if inch:
        return nps_to_dn(number)
    return number if number > 0 else None


def node_dn(numeric: Any, text: Any = None, kind: Any = None) -> float | None:
    """The DN of a DEXPI piping node, nozzle, segment or system from its
    NominalDiameterNumericalValueRepresentation *numeric*, NominalDiameterRepresentation *text*
    and NominalDiameterTypeRepresentation *kind*: a text with an inch size (``24"``) wins; a
    numerical value is in inches when the kind says so (``NPS``, ``inch``), else a DN; the text
    when the numerical value gives none."""
    if text is not None and not isinstance(text, bool):
        found = _sizes(str(text))
        if any(_is_inch(m) for m in found):
            from_text = parse_dn(text)
            if from_text is not None:
                return from_text
    if numeric is not None and not isinstance(numeric, bool):
        if kind is not None and _INCH_KIND.match(str(kind)):
            try:
                from_inches = nps_to_dn(float(str(numeric).strip().replace(",", ".")))
            except ValueError:
                from_inches = parse_dn(f'{numeric}"')
            if from_inches is not None:
                return from_inches
        else:
            from_number = parse_dn(numeric)
            if from_number is not None:
                return from_number
    return parse_dn(text)


def outside_diameter(dn: float | None) -> float:
    """Outside diameter of a pipe of nominal diameter *dn*, m: the table's value, the next
    larger DN's for a DN not in it, about 1.02 x DN above the table; 0.06 m (DN 50) when the
    DN is unknown."""
    if dn is None or dn <= 0:
        dn = 50.0
    table = {float(k): float(v) for k, v in _table()["od_mm"].items()}
    for size in sorted(table):
        if size >= dn - 1e-9:
            return table[size] / 1000.0
    return dn * 1.02 / 1000.0


@dataclass(frozen=True)
class Insulated:
    """Insulation of a line: thickness in m and where it comes from."""

    thickness: float
    basis: str


def insulation(text: str | None, dn: float | None, specs: Any = None) -> Insulated:
    """The insulation thickness of a line with the line list's *text* and *dn*: a rule of
    *specs* (a parsed ``piping/pipe-specs.yaml``) whose type is the text (any case), else the
    assumed defaults of the package table by keyword; none without text or for a text that
    says so (``none``, ``bare``, ``uninsulated``, ..., the table's ``no_insulation``)."""
    if not text or not str(text).strip():
        return Insulated(0.0, "")
    wanted = str(text).strip().lower()
    for entry in getattr(specs, "insulation", None) or ():
        if entry.type.strip().lower() != wanted:
            continue
        if entry.thickness_mm is not None:
            return Insulated(entry.thickness_mm / 1000.0, "piping/pipe-specs.yaml")
        for rule in entry.rules:
            if rule.dn_max is None or (dn is not None and dn <= rule.dn_max + 1e-9):
                return Insulated(rule.thickness_mm / 1000.0, "piping/pipe-specs.yaml")
        last = entry.rules[-1]
        return Insulated(last.thickness_mm / 1000.0, "piping/pipe-specs.yaml")
    if " ".join(wanted.split()) in {str(item).lower() for item in _table()["no_insulation"]}:
        return Insulated(0.0, "line list: no insulation")
    words = set(re.findall(r"[a-z]+", wanted))
    for row in _table()["insulation_defaults"]:
        if all(word in words for word in row["match"]):
            return Insulated(row["thickness_mm"] / 1000.0, f"ASSUMED: {row['basis']}")
    return Insulated(0.05, "ASSUMED")


def pipe_class(code: str | None, specs: Any = None) -> dict[str, Any]:
    """``{code, material?, colour?}`` of a line's pressure class, from *specs* where listed."""
    if not code:
        return {}
    found: dict[str, Any] = {"code": code}
    for entry in getattr(specs, "classes", None) or ():
        if entry.code.strip().lower() == code.strip().lower():
            if entry.material:
                found["material"] = entry.material
            if entry.colour:
                found["colour"] = entry.colour
            break
    return found


SPANS = Path(__file__).parent / "data" / "pipe-spans.yaml"


@cache
def span_table() -> dict[str, Any]:
    """The support span table (``data/pipe-spans.yaml``) as data."""
    return yaml.safe_load(SPANS.read_text(encoding="utf-8"))


def is_liquid(fluid: str | None) -> bool:
    """Whether a line's *fluid* counts as a liquid for :func:`max_span` (a word of the table's
    ``liquid_words`` in its name, any case)."""
    if not fluid:
        return False
    name = fluid.lower()
    words = set(re.findall(r"[a-z0-9]+", name))
    for word in span_table()["liquid_words"]:
        word = str(word).lower()
        if (" " in word and word in name) or word in words:
            return True
    return False


def max_span(dn: float | None, liquid: bool) -> float:
    """The longest span between supports of a pipe of nominal diameter *dn*, m (ASSUMED,
    package table): the row of the largest DN at or below *dn* (the smallest row below it;
    DN 50 when unknown), its ``liquid`` or ``gas`` column."""
    rows = sorted(span_table()["rows"], key=lambda row: row["dn"])
    dn = 50.0 if dn is None or dn <= 0 else dn
    chosen = rows[0]
    for row in rows:
        if row["dn"] <= dn + 1e-9:
            chosen = row
    return float(chosen["liquid" if liquid else "gas"])
