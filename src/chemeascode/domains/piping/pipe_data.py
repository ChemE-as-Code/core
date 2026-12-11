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
#: The standard nominal pipe sizes from NPS 4 up; their DN is 25 x NPS. ASME B36.10M lists
#: NPS 4 to 36 (8 and up in steps of 2), 38 to 48 in steps of 2 and 52 to 80 in steps of 4;
#: ASME B16.47 (large-diameter flanges) covers every even size from NPS 26 to 60, so NPS 50,
#: 54 and 58 are standard too (DN 1250, 1350, 1450).
_NPS_LARGE = frozenset((4, 5, 6, *range(8, 61, 2), 64, 68, 72, 76, 80))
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
#: A NominalDiameterTypeRepresentation that says the numerical value is a metric DN.
_DN_KIND = re.compile(r"\bDN|\bmm\b|\bmetric\b", re.IGNORECASE)
#: A DEXPI NominalDiameterStandard value (the enumeration literal, alone or as the end of its
#: ``Plant/Enumerations.NominalDiameterStandardClassification.`` reference): a metric DN
#: (``Iso6708ObjectDn600``, ``Din2448ObjectDn80``) or a nominal pipe size (``Nps24Artefact``,
#: ``Nps1_1_PER_2Artefact``, ``Nps3_PER_4Artefact``).
_STANDARD_DN = re.compile(r"(?:^|\.)(?:Iso6708|Din2448)ObjectDn(?P<dn>\d+)\s*$", re.IGNORECASE)
_STANDARD_NPS = re.compile(
    r"(?:^|\.)Nps(?:(?P<whole>\d+)(?:_(?P<num>\d+)_PER_(?P<den>\d+))?"
    r"|(?P<fnum>\d+)_PER_(?P<fden>\d+))Artefact\s*$",
    re.IGNORECASE,
)
#: A bare number, with no unit or prefix (``24``, ``1.5``).
_BARE = re.compile(r"^\s*(?:\d+(?:[.,]\d+)?|[.,]\d+)\s*$")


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


def standard_dn(standard: Any) -> tuple[float | None, bool]:
    """The DN a DEXPI NominalDiameterStandard value names, and whether it is an inch size:
    ``Iso6708ObjectDn600`` -> (600, False), ``Nps24Artefact`` -> (600, True),
    ``Nps1_1_PER_2Artefact`` -> (40, True); (None, False) for anything else."""
    if standard is None or isinstance(standard, bool):
        return None, False
    text = str(getattr(standard, "value", standard)).strip()
    metric = _STANDARD_DN.search(text)
    if metric:
        dn = float(metric.group("dn"))
        return (dn if dn > 0 else None), False
    inch = _STANDARD_NPS.search(text)
    if not inch:
        return None, False
    if inch.group("fnum") is not None:
        den = int(inch.group("fden"))
        nps = int(inch.group("fnum")) / den if den else math.inf
    else:
        nps = float(inch.group("whole"))
        if inch.group("num") is not None:
            den = int(inch.group("den"))
            nps = nps + int(inch.group("num")) / den if den else math.inf
    return (nps_to_dn(nps) if math.isfinite(nps) else None), True


def node_dn(numeric: Any, text: Any = None, kind: Any = None, standard: Any = None) -> float | None:
    """The DN of a DEXPI piping node, nozzle, segment or system from its
    NominalDiameterNumericalValueRepresentation *numeric*, NominalDiameterRepresentation *text*,
    NominalDiameterTypeRepresentation *kind* and NominalDiameterStandard *standard*:

    - a text with an inch size (``24"``) wins;
    - a bare numerical value or text that is the standard's size read as a DN or as an NPS
      (``80`` or ``3`` with ``Nps3Artefact``) is that size;
    - else a bare numerical value (or bare text) is in inches when the kind says so (``NPS``,
      ``inch``), or when the standard is an inch size (``Nps24Artefact``) and the kind does not
      say DN or mm; otherwise it is a DN;
    - the text when the numerical value gives none;
    - the standard's own size when neither gives one.

    The standard is a hint and a fallback, not an override: a numerical value that disagrees
    with it is still read as written."""
    if text is not None and not isinstance(text, bool):
        found = _sizes(str(text))
        if any(_is_inch(m) for m in found):
            from_text = parse_dn(text)
            if from_text is not None:
                return from_text
    from_standard, standard_inch = standard_dn(standard)
    kind_text = "" if kind is None or isinstance(kind, bool) else str(kind)
    inches = bool(_INCH_KIND.match(kind_text)) or (standard_inch and not _DN_KIND.search(kind_text))
    if from_standard is not None:
        # a bare value that is the standard's size read either way (80 or 3 with Nps3Artefact)
        for value in (numeric, text):
            if value is None or isinstance(value, bool) or not _BARE.match(str(value)):
                continue
            number = float(str(value).strip().replace(",", "."))
            if from_standard in (number, nps_to_dn(number)):
                return from_standard
    if numeric is not None and not isinstance(numeric, bool):
        if inches:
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
    if text is not None and not isinstance(text, bool):
        if inches and _BARE.match(str(text)):
            from_text = parse_dn(f'{str(text).strip().replace(",", ".")}"')
        else:
            from_text = parse_dn(text)
        if from_text is not None:
            return from_text
    return from_standard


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


#: Where to declare a fluid's phase for the span table when its name does not say it.
PHASE_RULES = "liquid_fluids or gas_fluids in the rules of piping/routing.yaml"


def span_phase(
    fluid: str | None,
    liquid_fluids: Any = (),
    gas_fluids: Any = (),
) -> tuple[bool, str]:
    """Whether a line's *fluid* takes the ``liquid`` column of :func:`max_span`, and why.

    In this order: the fluid named in *liquid_fluids* or *gas_fluids* (the routing rules'
    lists, whole name, any case); a phrase of the table's ``liquid_words`` or ``gas_words``
    (``rich liquid``, ``water vapour``) in its name; a single liquid word (``water``,
    ``condensate``); a single gas word (``steam``, ``air``); else unknown, read as liquid, the
    shorter and so conservative span. A liquid word beats a gas word: ``steam condensate`` and
    ``liquid nitrogen`` are liquids."""
    name = (fluid or "").strip().lower()
    if name:
        if name in {str(f).strip().lower() for f in liquid_fluids or ()}:
            return True, "liquid_fluids of piping/routing.yaml"
        if name in {str(f).strip().lower() for f in gas_fluids or ()}:
            return False, "gas_fluids of piping/routing.yaml"
        table = span_table()
        liquid = [str(w).lower() for w in table.get("liquid_words", [])]
        gas = [str(w).lower() for w in table.get("gas_words", [])]
        words = set(re.findall(r"[a-z0-9]+", name))
        for phrases, is_liq in ((liquid, True), (gas, False)):
            for phrase in phrases:
                if " " in phrase and phrase in name:
                    return is_liq, f"'{phrase}' in its name"
        for candidates, is_liq in ((liquid, True), (gas, False)):
            for word in candidates:
                if " " not in word and word in words:
                    return is_liq, f"'{word}' in its name"
    return True, f"phase not known, read as liquid (the shorter span): set it in {PHASE_RULES}"


def is_liquid(fluid: str | None, liquid_fluids: Any = (), gas_fluids: Any = ()) -> bool:
    """Whether a line's *fluid* takes the ``liquid`` column of :func:`max_span`
    (:func:`span_phase`; a fluid of unknown phase does)."""
    return span_phase(fluid, liquid_fluids, gas_fluids)[0]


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
