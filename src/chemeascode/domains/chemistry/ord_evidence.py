"""Records of the Open Reaction Database as candidate entries of
``process/reaction-evidence.yaml`` (``cheme chemistry ord-search``, ADR 0127).

:func:`ord_search` asks ORD through :mod:`chemeascode.integrations.ord`; :func:`fragment` turns
each record into one ``Source`` (``kind: database``) and one ``Observation`` per outcome.
Nothing is written: the agent or engineer decides what goes into the file.

What a record does not say is listed under ``missing``, never filled in:

- **conversion** is relative to the limiting reactant (ORD's definition); without an input
  flagged as limiting it is only quoted in the notes;
- **selectivity**: a stereochemical one (ee, er, dr, E/Z) is not a reaction selectivity and is
  quoted in the notes;
- **yield** is ``isolated`` or ``analytical`` only where the record's analysis says so; one that
  text mining calculated is ``derived``;
- **percentages** outside 0 to 100 are quoted in the notes, not carried as values;
- **pressure**: ORD does not say absolute or gauge, which this file requires, so a pressure is
  quoted in the notes;
- an **amount** of 0 is a placeholder of the mined patents for "not stated".

A source is ``access: abstract``: the structured record was read, not the publication behind it.
``cheme maturity`` therefore does not count it as a basis until someone has read the publication.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from chemeascode.domains.chemistry.evidence import (
    DOI_RE,
    Conditions,
    Conversion,
    Observation,
    Search,
    Selectivity,
    Source,
    Value,
    Yield,
)
from chemeascode.domains.chemistry.kinetics.identification import resolve_smiles
from chemeascode.integrations import ord as ord_db
from chemeascode.integrations import pubchem
from chemeascode.integrations.http import HttpClient, HttpError
from chemeascode.integrations.rdkit import smiles_identity, validate_smiles

INCHIKEY_RE = re.compile(r"^[A-Z]{14}-[A-Z]{10}-[A-Z]$")
TOOL = "Open Reaction Database (cheme chemistry ord-search)"

_TIME = {"SECOND": "s", "MINUTE": "min", "HOUR": "h"}
_AMOUNT = {
    "KILOGRAM": "kg",
    "GRAM": "g",
    "MILLIGRAM": "mg",
    "MICROGRAM": "ug",
    "MOLE": "mol",
    "MILLIMOLE": "mmol",
    "MICROMOLE": "umol",
    "NANOMOLE": "nmol",
    "LITER": "L",
    "MILLILITER": "mL",
    "MICROLITER": "uL",
    "NANOLITER": "nL",
}
_PRESSURE = {
    "BAR": "bar",
    "ATMOSPHERE": "atm",
    "PSI": "psi",
    "KPSI": "kpsi",
    "PASCAL": "Pa",
    "KILOPASCAL": "kPa",
    "TORR": "Torr",
    "MM_HG": "mmHg",
}
#: Product measurements quoted in the notes; the others carry no evidence of the reaction.
_QUOTED = ("YIELD", "SELECTIVITY", "PURITY", "AREA", "AMOUNT", "CUSTOM")
_STEREO = ("EE", "ER", "DR", "EZ", "ZE")


@dataclass(frozen=True)
class Species:
    """A component of the search: the plant's component id and its canonical SMILES."""

    id: str
    smiles: str


@dataclass
class OrdEvidence:
    """The result of :func:`ord_search`, as entries of ``process/reaction-evidence.yaml``."""

    search: Search
    sources: list[Source] = field(default_factory=list)
    observations: list[Observation] = field(default_factory=list)
    more: bool = False
    """Whether ORD holds further matches beyond the limit."""

    def fragment(self) -> dict[str, Any]:
        """The ``searches``, ``sources`` and ``observations`` to paste, defaults left out."""
        found = {
            "searches": [self.search],
            "sources": self.sources,
            "observations": self.observations,
        }
        return {
            key: [item.model_dump(mode="json", by_alias=True, exclude_defaults=True) for item in v]
            for key, v in found.items()
            if v
        }


def resolve_species(
    entries: Sequence[tuple[str, str]], *, client: HttpClient | None = None
) -> list[Species]:
    """*entries* (component id, identifier) with the SMILES of each identifier: a SMILES, an
    InChIKey (through PubChem) or a name (PubChem, then CACTUS). ``ValueError`` for one that
    does not resolve."""
    found = []
    for cid, identifier in entries:
        if INCHIKEY_RE.match(identifier):
            smiles = validate_smiles(_inchikey_smiles(identifier, client))
        else:
            smiles = resolve_smiles([identifier], client=client)[0]
        found.append(Species(cid, smiles))
    return found


def _inchikey_smiles(key: str, client: HttpClient | None) -> str:
    try:
        cids = pubchem.search_cids(key, "inchikey", max_records=1, client=client)
        rows = pubchem.get_properties(
            cids[:1], ("CanonicalSMILES", "IsomericSMILES"), client=client
        )
    except HttpError as failure:
        raise ValueError(f"PubChem request failed for {key}: {failure}") from failure
    smiles = (rows[0].isomeric_smiles or rows[0].canonical_smiles) if rows else None
    if not smiles:
        raise ValueError(f"PubChem knows no compound with the InChIKey {key}; give its SMILES")
    return smiles


def ord_search(
    reactants: Sequence[Species],
    products: Sequence[Species],
    *,
    route: str,
    limit: int = 10,
    today: dt.date | None = None,
    client: HttpClient | None = None,
) -> OrdEvidence:
    """At most *limit* ORD records with every one of *reactants* and *products*, mapped to
    evidence for the candidate route *route*. Raises
    :class:`~chemeascode.integrations.http.HttpError` when ORD cannot be reached."""
    known = known_components([*reactants, *products])
    today = today or dt.date.today()
    client = client or HttpClient()
    matches = ord_db.search(
        [s.smiles for s in reactants], [s.smiles for s in products], limit=limit, client=client
    )
    records = ord_db.fetch(matches.reaction_ids, client=client)
    query = "; ".join(
        f"{what} " + ", ".join(f"{s.id} = {s.smiles}" for s in species)
        for what, species in (("reactants", reactants), ("products", products))
        if species
    )
    result = OrdEvidence(
        Search(query=query, tool=TOOL, date=today, status="done" if records else "no-results"),
        more=matches.more,
    )
    for record in records:
        source, observations = map_record(record, known, route=route, today=today)
        result.sources.append(source)
        result.observations += observations
    result.search.found = [s.id for s in result.sources]
    return result


def map_record(
    record: ord_db.OrdRecord, known: dict[str, str], *, route: str, today: dt.date
) -> tuple[Source, list[Observation]]:
    """The source and the observations (one per outcome; one without values for a record that
    has no outcome) of *record*. *known*: :func:`known_components` of the search; any other
    component goes by the name the record gives it."""
    source = _source(record, today)
    reaction = record.reaction
    components = _Components(reaction, known)
    inputs = _Inputs(reaction, components)
    from_patent = bool(source.patent)
    outcomes = reaction.get("outcomes") or [{}]
    observations = []
    for number, outcome in enumerate(outcomes, 1):
        missing: list[str] = []
        notes = list(components.notes)
        conditions = _conditions(reaction.get("conditions", {}), inputs, outcome, missing)
        results = _results(outcome, inputs, components, missing, notes)
        observations.append(
            Observation(
                id=f"{source.id}-{number}",
                source=source.id,
                route=route,
                location=f"record {record.reaction_id}"
                + (f", outcome {number}" if len(outcomes) > 1 else ""),
                kind="operating-example" if from_patent else "experiment",
                scale="patent-example" if from_patent else None,
                conditions=conditions,
                missing=missing,
                notes="; ".join(notes),
                **results,
            )
        )
    return source, observations


def _source(record: ord_db.OrdRecord, today: dt.date) -> Source:
    provenance = record.reaction.get("provenance", {})
    patent = re.sub(r"\s", "", provenance.get("patent", ""))
    doi = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", provenance.get("doi", "").strip())
    notes = ["structured record read, not the publication behind it"]
    if patent and doi and provenance.get("is_mined"):
        # the mined patents give the DOI of the text-mined data set, not of a publication
        notes.append(f"DOI of the mined data set: {doi}")
        doi = ""
    if doi and not DOI_RE.match(doi):
        notes.append(f"the record gives the DOI as {doi!r}")
        doi = ""
    link = provenance.get("publication_url", "")
    if link:
        notes.append(f"publication: {link}")
    if not (patent or doi or link):
        notes.append("the record names no publication or patent")
    if provenance.get("is_mined"):
        notes.append("extracted from the text by software: check it against the original")
    dataset = f" (data set {record.dataset_id})" if record.dataset_id else ""
    return Source(
        id=f"ORD-{record.reaction_id.removeprefix('ord-')[:8]}",
        kind="database",
        title=f"Open Reaction Database record {record.reaction_id}{dataset}",
        doi=doi,
        patent=patent,
        url=record.url,
        accessed=today,
        access="abstract",
        reuse=f"{ord_db.ORD_LICENCE} (Open Reaction Database)",
        notes="; ".join(notes),
    )


# -- components ---------------------------------------------------------------------------------


def known_components(species: Sequence[Species]) -> dict[str, str]:
    """The component id of each searched structure, by its InChIKey. ``ValueError`` when two ids
    share one structure or one id names two: the evidence could not tell them apart."""
    known: dict[str, str] = {}
    smiles: dict[str, str] = {}
    for item in species:
        key = smiles_identity(item.smiles)[0]
        if known.setdefault(key, item.id) != item.id:
            raise ValueError(f"{known[key]} and {item.id} are the same compound ({item.smiles})")
        if item.id in smiles and smiles_identity(smiles[item.id])[0] != key:
            raise ValueError(f"{item.id} names two compounds: {smiles[item.id]} and {item.smiles}")
        smiles[item.id] = item.smiles
    return known


def _skeleton(key: str) -> str:
    """An InChIKey without its protonation letter: one for an acid and its anion."""
    return key[:25]


def _identifiers(compound: dict[str, Any]) -> dict[str, str]:
    """The first identifier of each type."""
    found: dict[str, str] = {}
    for identifier in compound.get("identifiers", []):
        if identifier.get("value", "").strip():
            found.setdefault(identifier.get("type", ""), identifier["value"].strip())
    return found


def _inchikey(names: dict[str, str]) -> str:
    """The InChIKey of a compound's SMILES, else the one recorded; empty without a structure."""
    if "SMILES" in names:
        with contextlib.suppress(ValueError):  # a SMILES RDKit refuses
            return smiles_identity(names["SMILES"])[0]
    key = names.get("INCHI_KEY", "")
    return key if INCHIKEY_RE.match(key) else ""


class _Components:
    """The component id of each compound of one record.

    A compound has the id of the searched structure it equals. ORD's ``same_compound`` also
    matches another protonation state (acetate for acetic acid); that one takes the id only when
    nothing else could claim it: one searched structure of this skeleton, and one form of it in
    the record. It is then named in ``notes``. Every other compound goes by its own name."""

    def __init__(self, reaction: dict[str, Any], known: dict[str, str]) -> None:
        self.known = known
        self.notes: list[str] = []
        compounds = [
            c for item in reaction.get("inputs", {}).values() for c in item.get("components", [])
        ]
        compounds += [p for o in reaction.get("outcomes", []) for p in o.get("products", [])]
        names = [_identifiers(compound) for compound in compounds]
        structures = {key: n for n in names if (key := _inchikey(n))}
        self.other_forms: dict[str, str] = {}
        for key, identifiers in structures.items():
            if key in known:
                continue
            searched = [k for k in known if _skeleton(k) == _skeleton(key)]
            recorded = [k for k in structures if _skeleton(k) == _skeleton(key)]
            if len(searched) == len(recorded) == 1:
                cid = self.other_forms[key] = known[searched[0]]
                self.notes.append(
                    f"{cid} is recorded in another protonation state: {_own_name(identifiers)}"
                )

    def id(self, compound: dict[str, Any]) -> str:
        names = _identifiers(compound)
        key = _inchikey(names)
        found = self.known.get(key) or self.other_forms.get(key)
        if found:
            return found
        name = _own_name(names)
        if name in self.known.values():
            # a compound not identified as the searched one must not pass for it by its name
            return f"{name} [{names.get('SMILES') or key or 'structure not recorded'}]"
        return name


def _own_name(names: dict[str, str]) -> str:
    for kind in ("NAME", "IUPAC_NAME", "SMILES", "CAS_NUMBER", "INCHI_KEY", "INCHI"):
        if kind in names:
            return names[kind]
    return "unnamed"


def _value(quantity: dict[str, Any], unit: str, **more: Any) -> Value:
    return Value(
        value=quantity["value"], unit=unit, uncertainty=quantity.get("precision") or None, **more
    )


def _amount(amount: dict[str, Any]) -> Value | None:
    """The amount as recorded; None without one (0 stands for "not stated" in the mined data)."""
    for kind in ("moles", "mass", "volume"):
        quantity = amount.get(kind, {})
        unit = _AMOUNT.get(quantity.get("units", ""))
        if unit and quantity.get("value"):
            return _value(quantity, unit)
    return None


def _text(value: Value) -> str:
    return f"{value.value:g} {value.unit}"


class _Inputs:
    """The inputs of a record by what they are in the observation's conditions."""

    def __init__(self, reaction: dict[str, Any], components: _Components) -> None:
        self.feed: dict[str, Value] = {}
        self.no_amount: list[str] = []
        self.solvents: list[str] = []
        self.catalysts: list[str] = []
        self.loading: list[Value] = []
        limiting: list[str] = []
        for item in reaction.get("inputs", {}).values():
            for compound in item.get("components", []):
                role = compound.get("reaction_role", "UNSPECIFIED")
                name = components.id(compound)
                amount = _amount(compound.get("amount", {}))
                if compound.get("is_limiting"):
                    limiting.append(name)
                if role == "SOLVENT":
                    self._add(self.solvents, name, amount)
                elif role == "CATALYST":
                    self._add(self.catalysts, name, amount)
                    if amount is not None:
                        self.loading.append(amount)
                elif role in ("REACTANT", "REAGENT", "UNSPECIFIED"):
                    self._feed(name, amount)
        #: The limiting reactant, where the record flags exactly one.
        self.limiting = limiting[0] if len(set(limiting)) == 1 else ""
        self.no_amount = [n for n in dict.fromkeys(self.no_amount) if n not in self.feed]

    @staticmethod
    def _add(found: list[str], name: str, amount: Value | None) -> None:
        text = f"{name} ({_text(amount)})" if amount is not None else name
        if text not in found:
            found.append(text)

    def _feed(self, name: str, amount: Value | None) -> None:
        if amount is None:
            self.no_amount.append(name)
        elif name not in self.feed:
            self.feed[name] = amount
        else:
            first = self.feed[name]
            note = f"{first.note}; " if first.note else ""
            self.feed[name] = first.model_copy(
                update={"note": f"{note}the record adds another {_text(amount)}"}
            )


# -- conditions ---------------------------------------------------------------------------------


def _conditions(
    given: dict[str, Any], inputs: _Inputs, outcome: dict[str, Any], missing: list[str]
) -> Conditions:
    notes: list[str] = []
    temperature = _temperature(given.get("temperature", {}), notes)
    if temperature is None:
        missing.append("temperature")
    _pressure(given.get("pressure", {}), notes, missing)
    flow = given.get("flow", {})
    if flow:
        notes.append(f"flow: {_kind(flow)}")
    if given.get("reflux"):
        notes.append("under reflux")
    if "ph" in given:
        notes.append(f"pH {given['ph']:g}")
    if given.get("conditions_are_dynamic"):
        notes.append("the conditions change during the reaction")
    time = _time(outcome.get("reaction_time", {}))
    if time is None:
        missing.append("reaction time")
    if not inputs.catalysts:
        missing.append("catalyst (the record lists none)")
    if inputs.no_amount:
        missing.append("amount of " + ", ".join(inputs.no_amount))
    return Conditions(
        temperature=temperature,
        solvent=", ".join(inputs.solvents),
        catalyst_formulation=", ".join(inputs.catalysts),
        catalyst_loading=inputs.loading[0]
        if len(inputs.catalysts) == len(inputs.loading) == 1
        else None,
        feed=inputs.feed,
        residence_time=time,
        notes="; ".join(notes),
    )


def _kind(typed: dict[str, Any]) -> str:
    """A ``type`` and ``details`` pair of ORD as text."""
    kind = typed.get("type", "UNSPECIFIED")
    words = "" if kind in ("UNSPECIFIED", "CUSTOM") else kind.lower().replace("_", " ")
    return ", ".join(part for part in (words, typed.get("details", "").strip()) if part) or "other"


def _temperature(given: dict[str, Any], notes: list[str]) -> Value | None:
    control = given.get("control")
    if control:
        notes.append(f"temperature control: {_kind(control)}")
    setpoint = _degrees(given.get("setpoint", {}))
    if setpoint is not None:
        return setpoint
    measured = [_degrees(m.get("temperature", {})) for m in given.get("measurements", [])]
    values = [m for m in measured if m is not None]
    if len(values) == 1:
        return values[0].model_copy(update={"note": "measured"})
    if values:
        notes.append("temperatures measured: " + ", ".join(_text(v) for v in values))
    return None


def _degrees(quantity: dict[str, Any]) -> Value | None:
    if "value" not in quantity:
        return None
    unit = quantity.get("units")
    if unit == "FAHRENHEIT":
        span = quantity.get("precision")
        return Value(
            value=round((quantity["value"] - 32) / 1.8, 2),
            unit="°C",
            status="derived",
            derived_from=f"{quantity['value']:g} °F in the record",
            uncertainty=round(span / 1.8, 2) if span else None,
        )
    known = {"CELSIUS": "°C", "KELVIN": "K"}.get(unit or "")
    return _value(quantity, known) if known else None


def _pressure(given: dict[str, Any], notes: list[str], missing: list[str]) -> None:
    """Quote the pressure: the record does not say absolute or gauge, so it is no value here."""
    control = given.get("control")
    if control:
        notes.append(f"pressure control: {_kind(control)}")
    atmosphere = given.get("atmosphere")
    if atmosphere:
        notes.append(f"atmosphere: {_kind(atmosphere)}")
    quantities = [given.get("setpoint", {})]
    quantities += [m.get("pressure", {}) for m in given.get("measurements", [])]
    found = [
        f"{q['value']:g} {_PRESSURE[q['units']]}"
        for q in quantities
        if "value" in q and q.get("units") in _PRESSURE
    ]
    if found:
        notes.append(f"pressure {', '.join(found)}, absolute or gauge not stated")
        missing.append("whether the pressure is absolute or gauge")
    else:
        missing.append("pressure")


def _time(quantity: dict[str, Any]) -> Value | None:
    if "value" not in quantity:
        return None
    note = "reaction time of the record"
    unit = quantity.get("units", "")
    if unit == "DAY":
        span = quantity.get("precision")
        return Value(
            value=quantity["value"] * 24,
            unit="h",
            status="derived",
            derived_from=f"{quantity['value']:g} d in the record",
            uncertainty=span * 24 if span else None,
            note=note,
        )
    return _value(quantity, _TIME[unit], note=note) if unit in _TIME else None


# -- outcome ------------------------------------------------------------------------------------


def _results(
    outcome: dict[str, Any],
    inputs: _Inputs,
    components: _Components,
    missing: list[str],
    notes: list[str],
) -> dict[str, Any]:
    """The ``conversion``, ``selectivity``, ``yield`` and ``byproducts`` of *outcome*, each from
    its own quantity of the record; none is computed from another."""
    conversions, selectivities, yields = [], [], []
    byproducts: list[str] = []
    percent = outcome.get("conversion", {})
    if "value" in percent:
        if not _is_percentage(percent):
            notes.append(f"conversion {percent['value']:g} %, outside 0 to 100: not carried")
        elif inputs.limiting:
            conversions.append(Conversion(component=inputs.limiting, value=_value(percent, "%")))
            missing.append("basis of the conversion (per pass, overall)")
        else:
            notes.append(f"conversion {percent['value']:g} % of a limiting reactant not named")
    for product in outcome.get("products", []):
        name = components.id(product)
        if product.get("reaction_role") in ("BYPRODUCT", "SIDE_PRODUCT"):
            byproducts.append(name)
        for item in product.get("measurements", []):
            kind = item.get("type", "UNSPECIFIED")
            percent = item.get("percentage", {})
            stereo = item.get("selectivity", {}).get("type") in _STEREO
            if kind not in ("YIELD", "SELECTIVITY") or stereo or not _is_percentage(percent):
                if kind in _QUOTED:
                    notes.append(_quoted(name, item))
                continue
            details = item.get("details", "").strip()
            calculated = details.upper().startswith("CALCULATED")
            value = _value(
                percent,
                "%",
                status="derived" if calculated else "reported",
                derived_from=f"{details} in the record, computed from its amounts"
                if calculated
                else "",
            )
            analysis = outcome.get("analyses", {}).get(item.get("analysis_key", ""), {})
            common = {
                "product": name,
                "value": value,
                "relative_to": inputs.limiting,
                "measurement": _measured(item, analysis),
            }
            if kind == "YIELD":
                yields.append(Yield(type=_yield_type(item, analysis), **common))
            else:
                selectivities.append(Selectivity(**common))
    if not conversions:
        missing.append("conversion")
    if not selectivities:
        missing.append("selectivity")
    if not yields:
        missing.append("yield")
    if any(y.type is None for y in yields):
        missing.append("whether the yield is isolated or analytical")
    if (yields or selectivities) and not inputs.limiting:
        missing.append("the limiting reactant (denominator of the yield or selectivity)")
    return {
        "conversion": conversions,
        "selectivity": selectivities,
        "yield": yields,
        "byproducts": list(dict.fromkeys(byproducts)),
    }


def _is_percentage(quantity: dict[str, Any]) -> bool:
    return "value" in quantity and 0 <= quantity["value"] <= 100


def _yield_type(item: dict[str, Any], analysis: dict[str, Any]) -> Any:
    if analysis.get("is_of_isolated_species"):
        return "isolated"
    if item.get("uses_internal_standard") or "is_of_isolated_species" in analysis:
        return "analytical"
    return None


def _measured(item: dict[str, Any], analysis: dict[str, Any]) -> str:
    parts = [item.get("details", "").strip()]
    if analysis:
        parts.append(_kind(analysis).upper() if not analysis.get("details") else _kind(analysis))
    if item.get("uses_internal_standard"):
        parts.append("internal standard")
    return ", ".join(part for part in parts if part)


def _quoted(name: str, item: dict[str, Any]) -> str:
    """A measurement this file has no field for, as the record states it."""
    what = item.get("type", "").lower()
    stereo = item.get("selectivity", {}).get("type", "")
    if stereo in _STEREO:
        what = f"stereoselectivity ({stereo.lower()})"
    details = item.get("details", "").strip()
    percent, number = item.get("percentage", {}), item.get("float_value", {})
    amount = _amount(item.get("amount", {}))
    outside = ""
    if "value" in percent:
        stated = f"{percent['value']:g} %"
        outside = "" if _is_percentage(percent) else ", outside 0 to 100: not carried"
    elif "value" in number:
        stated = f"{number['value']:g}"
    elif amount is not None:
        stated = _text(amount)
    else:
        stated = item.get("string_value", "").strip() or "no value"
    return f"{name}: {what} {stated}" + (f" ({details})" if details else "") + outside
