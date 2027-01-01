"""NIST ThermoML PureOrMixtureData, keyed by XML numbers (ADR 0127)."""

import math
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote

from chemeascode.foundation.userdata import user_cache_dir
from chemeascode.integrations.http import HttpClient

ARCHIVE = "https://trc.nist.gov/ThermoML/"
AGENT = (
    "ChemE-as-Code-Atlas/1.0 (+https://github.com/ChemE-as-Code/process-library; "
    "research crawler for an open process library; contact via repository issues)"
)
SCALES = {
    "mol/dm3": ("mol/m3", 1000),
    "J/g": ("J/kg", 1000),
    "kPa": ("Pa", 1000),
    "MPa": ("Pa", 1e6),
    "bar": ("Pa", 1e5),
    "kJ/mol": ("J/mol", 1000),
    "cm3/mol": ("m3/mol", 1e-6),
    "mPa*s": ("Pa*s", 0.001),
    "mN/m": ("N/m", 0.001),
}
LABELS = {
    "Temperature": "T",
    "Boiling temperature at pressure P": "T",
    "Pressure": "p",
    "Vapor or sublimation pressure": "p",
    "Mass density": "density",
    "Excess molar volume": "excess_volume",
    "Excess molar enthalpy (molar enthalpy of mixing)": "excess_enthalpy",
}


def _required(node: ET.Element, path: str) -> str:
    value = node.findtext(path)
    if not value or not value.strip():
        raise ValueError(f"missing {path} in {node.tag}")
    return value.strip()


def _measurement(node: ET.Element, field: str, column: dict) -> dict:
    scale = SCALES.get(column["original_unit"], ("", 1))[1]

    def number(raw):
        result = float(raw) * scale
        if not math.isfinite(result):
            raise ValueError(f"nonfinite {field}")
        return result

    uncertainties = []
    for group in node.iter():
        assessment = next((e.text for e in group if e.tag.endswith("UncertAssessNum")), None)
        for e in group:
            if e.tag in {
                "AsymStdUncert",
                "AsymExpandUncert",
                "AsymCombStdUncert",
                "AsymCombExpandUncert",
            }:
                for side, sign in (("nPositiveValue", 1), ("nNegativeValue", -1)):
                    uncertainties.append(
                        dict(
                            type=e.tag,
                            value=sign * abs(number(_required(e, side))),
                            assessment=assessment,
                        )
                    )
            elif "Uncert" in e.tag and e.tag.endswith("Value") and e.tag.startswith("n"):
                uncertainties.append(
                    dict(type=e.tag, value=number(_required(e, ".")), assessment=assessment)
                )
    return {
        "value": number(_required(node, field)),
        "uncertainties": uncertainties,
        "source": column,
    }


def _column(node: ET.Element, doi: str, number: int, names: dict) -> dict:
    kind = node.tag
    prefix = {"Property": "Prop", "Variable": "Var", "Constraint": "Constraint"}[kind]
    label = _required(node, ".//ePropName" if kind == "Property" else f".//{kind}Type/*")
    name, sep, raw = label.rpartition(", ")
    if not sep:
        name, raw = label, "1" if label.endswith("fraction") else ""
    unit = SCALES.get(raw, (raw, 1))[0]
    phase = node.findtext(f".//e{prefix}Phase", "")
    component = node.findtext(".//nOrgNum")
    key = LABELS.get(name, name)
    if name == "Mole fraction":
        key = "y" if phase in ("Gas", "Vapor") else "x"
    suffix = names.get(component, component) if component and name not in LABELS else unit
    if name == "Mole fraction" and phase.startswith("Liquid mixture"):
        key += phase.removeprefix("Liquid mixture ")
    assessments = [
        {child.tag: child.text for child in group if child.tag.startswith("n")}
        for group in node
        if group.tag.endswith("Uncertainty")
    ]
    return dict(
        assessments=assessments,
        doi=doi,
        set=number,
        kind=kind,
        number=int(_required(node, f"n{prefix}Number")),
        variable=label,
        component=component,
        phase=phase,
        unit=unit,
        original_unit=raw,
        column=re.sub(r"[^\w]+", "_", f"{key}_{suffix}").strip("_"),
    )


def _dataset(node: ET.Element, doi: str, names: dict) -> dict:
    number = int(_required(node, "nPureOrMixtureDataNumber"))
    columns = {}
    fixed = {}
    for kind in ("Constraint", "Variable", "Property"):
        for item in node.findall(kind):
            col = _column(item, doi, number, names)
            key = kind, col["number"]
            if key in columns:
                raise ValueError(f"duplicate {key}")
            if any(c["column"] == col["column"] for c in columns.values()):
                col["column"] += f"_{kind}{key[1]}"
            columns[key] = col
            if kind == "Constraint":
                fixed[col["column"]] = _measurement(item, "nConstraintValue", col)
    rows = []
    for values in node.findall("NumValues"):
        row = fixed.copy()
        for kind, prefix in (("Variable", "Var"), ("Property", "Prop")):
            for item in values.findall(kind + "Value"):
                key = kind, int(_required(item, f"n{prefix}Number"))
                if key not in columns or columns[key]["column"] in row:
                    raise ValueError(f"unknown or duplicate {key} in set {number}")
                col = columns[key]
                row[col["column"]] = _measurement(item, f"n{prefix}Value", col)
        rows.append(row)
    return dict(
        number=number,
        components=[_required(c, "RegNum/nOrgNum") for c in node.findall("Component")],
        phases=[p.text for p in node.findall("PhaseID/ePhase")],
        columns=list(columns.values()),
        rows=rows,
    )


def parse_thermoml(xml: str | bytes) -> dict:
    """Parse all mixture and pure-compound sets without consulting the network."""
    root = ET.fromstring(xml)
    for item in root.iter():
        item.tag = item.tag.split("}")[-1]
    if root.tag != "DataReport":
        raise ValueError("expected ThermoML DataReport")
    doi = root.findtext("Citation/sDOI", "").strip()
    compounds = {}
    for c in root.findall("Compound"):
        key = _required(c, "RegNum/nOrgNum")
        compounds[key] = dict(
            name=c.findtext("sCommonName") or c.findtext("sIUPACName") or key,
            cas=c.findtext("RegNum/nCASRNum"),
            inchi=c.findtext("sStandardInChI") or c.findtext("sInChI"),
        )
    names = {k: v["name"] for k, v in compounds.items()}
    sets = [_dataset(d, doi, names) for d in root.findall("PureOrMixtureData")]
    if not sets or len({d["number"] for d in sets}) != len(sets):
        raise ValueError("missing or duplicate PureOrMixtureData sets")
    return dict(
        doi=doi, citation=root.findtext("Citation/sTitle", doi), compounds=compounds, sets=sets
    )


def read_thermoml(source: str | Path, client: HttpClient | None = None) -> dict:
    """Paths are local. Bare DOI strings use the per-user XML cache."""
    doi = str(source)
    if (
        isinstance(source, Path)
        or not re.fullmatch(r"10\.\d{4,9}/[\w.();+-]+", doi)
        or Path(source).is_file()
    ):
        return parse_thermoml(Path(source).read_bytes())
    path = user_cache_dir() / "thermoml" / (quote(doi, safe="") + ".xml")
    cached = path.is_file()
    xml = (
        path.read_text(encoding="utf8")
        if cached
        else (client or HttpClient(attempts=1, user_agent=AGENT)).get(ARCHIVE + doi + ".xml").text
    )
    report = parse_thermoml(xml)
    if report["doi"].lower() != doi.lower():
        raise ValueError("archive DOI mismatch")
    if not cached:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(xml, encoding="utf8", newline="")
    return report


def references(report: dict) -> dict:
    """Sources parallel columns, uncertainty lists parallel individual values."""
    result = {}
    for dataset in report["sets"]:
        n = dataset["number"]
        columns = [c["column"] for c in dataset["columns"]]
        rows = dataset["rows"]
        result[f"set_{n}"] = dict(
            citation=report["citation"],
            doi=report["doi"],
            url=ARCHIVE + report["doi"] + ".xml" if report["doi"] else None,
            location=f"ThermoML data set {n}",
            columns=columns,
            values=[[row[k]["value"] if k in row else None for k in columns] for row in rows],
            sources=dataset["columns"],
            uncertainties=[
                [row[k]["uncertainties"] if k in row else None for k in columns] for row in rows
            ],
        )
    return result


def tie_lines(report: dict) -> Iterator[dict]:
    """Keep only reported fractions, keyed by liquid phase and compound number."""
    for dataset in report["sets"]:
        for row in dataset["rows"]:
            phases = {}
            for cell in row.values():
                c = cell["source"]
                if (
                    c["variable"] == "Mole fraction"
                    and c["phase"].startswith("Liquid")
                    and c["component"]
                ):
                    phases.setdefault(c["phase"], {})[c["component"]] = cell
            if len(phases) == 2:
                yield {"T": row.get("T_K"), "P": row.get("p_Pa"), "liquids": phases}


def binary_vle(report: dict) -> Iterator[dict]:
    """Match split measurements only at unique, identical experimental coordinates."""
    parts = {}
    for dataset in report["sets"]:
        pair = sorted(dataset["components"])
        if len(pair) != 2 or (
            dataset["phases"]
            and "Gas" not in dataset["phases"]
            and "Vapor" not in dataset["phases"]
        ):
            continue
        for row in dataset["rows"]:
            x = [v for k, v in row.items() if k.startswith("x_")]
            y = [v for k, v in row.items() if k.startswith("y_")]
            if (
                len(x) != 1
                or len(y) > 1
                or any(
                    cell["source"]["kind"] != "Property"
                    and k not in ("T_K", "p_Pa")
                    and cell is not x[0]
                    for k, cell in row.items()
                )
            ):
                continue
            component = x[0]["source"]["component"]
            if component not in pair or (y and y[0]["source"]["component"] != component):
                continue
            point = {"x": x[0]}
            if y:
                point["y"] = y[0]
            for key, column in [("P", "p_Pa"), ("T", "T_K")]:
                if column in row:
                    point[key] = row[column]
            if len(point) == 4:
                yield point
            elif len(point) == 3:
                for key in ("P", "T"):
                    if key in point and point[key]["source"]["kind"] != "Property":
                        index = (*pair, component, x[0]["value"], key, point[key]["value"])
                        parts.setdefault(index, []).append(point)
    for matches in parts.values():
        if len(matches) == 2:
            merged = matches[0] | matches[1]
            if len(merged) == 4:
                yield merged
