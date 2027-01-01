"""Synthetic XML for parser tests. Opt in to checking the cited NIST records."""

import json
import os
import time
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from chemeascode.integrations.http import HttpClient, Response
from chemeascode.integrations.thermoml import binary_vle, parse_thermoml, read_thermoml, tie_lines
from chemeascode.interfaces.cli import app

XML = """<DataReport xmlns="urn:test"><Citation><sDOI>10.1234/example</sDOI></Citation>
<Compound><RegNum><nCASRNum>64175</nCASRNum><nOrgNum>1</nOrgNum></RegNum><sCommonName>A</sCommonName></Compound>
<Compound><RegNum><nOrgNum>2</nOrgNum></RegNum><sCommonName>B</sCommonName></Compound>
<PureOrMixtureData><nPureOrMixtureDataNumber>8</nPureOrMixtureDataNumber>
<Component><RegNum><nOrgNum>1</nOrgNum></RegNum></Component>
<Component><RegNum><nOrgNum>2</nOrgNum></RegNum></Component>
<Constraint><nConstraintNumber>1</nConstraintNumber><ConstraintID><ConstraintType>
<eTemperature>Temperature, K</eTemperature></ConstraintType></ConstraintID>
<nConstraintValue>300</nConstraintValue></Constraint>
<Variable><nVarNumber>2</nVarNumber><VariableID><VariableType>
<eComponentComposition>Mole fraction</eComponentComposition></VariableType>
<RegNum><nOrgNum>1</nOrgNum></RegNum></VariableID>
<VarPhaseID><eVarPhase>Liquid</eVarPhase></VarPhaseID></Variable>
<Property><nPropNumber>1</nPropNumber><Property-MethodID>
<ePropName>Vapor or sublimation pressure, kPa</ePropName></Property-MethodID></Property>
<Property><nPropNumber>2</nPropNumber><Property-MethodID><ePropName>Mole fraction</ePropName>
<RegNum><nOrgNum>1</nOrgNum></RegNum></Property-MethodID>
<PropPhaseID><ePropPhase>Gas</ePropPhase></PropPhaseID></Property>
<NumValues><VariableValue><nVarNumber>2</nVarNumber><nVarValue>0.3</nVarValue></VariableValue>
<PropertyValue><nPropNumber>2</nPropNumber><nPropValue>0.5</nPropValue></PropertyValue>
<PropertyValue><nPropNumber>1</nPropNumber><nPropValue>12</nPropValue>
<CombinedUncertainty><nCombExpandUncertValue>0.1</nCombExpandUncertValue></CombinedUncertainty>
</PropertyValue></NumValues></PureOrMixtureData></DataReport>"""


def test_cas():
    compounds = parse_thermoml(XML)["compounds"]
    assert compounds["1"]["cas"] == "64175"
    assert compounds["2"]["cas"] is None


@pytest.mark.parametrize("combined", [False, True])
@pytest.mark.parametrize("kind", ["Std", "Expand"])
@pytest.mark.parametrize(("unit", "si"), [("kPa", "Pa"), ("mol/dm3", "mol/m3"), ("J/g", "J/kg")])
def test_asymmetric_uncertainty(combined, kind, unit, si):
    group = "CombinedUncertainty" if combined else "PropUncertainty"
    assessment = "nCombUncertAssessNum" if combined else "nUncertAssessNum"
    tag = f"Asym{'Comb' if combined else ''}{kind}Uncert"
    xml = XML.replace("kPa", unit).replace(
        "<CombinedUncertainty>",
        f"""<{group}><{assessment}>7</{assessment}>
        <{tag}><nPositiveValue>0.2</nPositiveValue><nNegativeValue>0.3</nNegativeValue></{tag}>
        </{group}><CombinedUncertainty>""",
    )
    row = parse_thermoml(xml)["sets"][0]["rows"][0]
    value = next(v for v in row.values() if v["source"]["unit"] == si)
    assert value["value"] == 12000
    assert value["uncertainties"] == [
        dict(type=tag, value=200, assessment="7"),
        dict(type=tag, value=-300, assessment="7"),
        dict(type="nCombExpandUncertValue", value=100, assessment=None),
    ]


def test_cli(tmp_path):
    file = tmp_path / "example.xml"
    file.write_text(XML)
    out = tmp_path / "ref.yaml"
    args = [
        "chemistry",
        "thermoml",
        str(file),
        "--set",
        "8",
        "--json",
        "--write-references",
        str(out),
    ]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    point = json.loads(result.output)["vle"][0]
    assert point["P"]["uncertainties"][0]["value"] == 100
    assert point["y"]["source"]["number"] == 2
    ref = yaml.safe_load(out.read_text())["set_8"]
    assert ref["values"] == [[300, 0.3, 12000, 0.5]]
    assert ref["sources"][2]["unit"] == "Pa"
    assert CliRunner().invoke(app, args[:4] + ["9"]).exit_code == 1


def test_liquids():
    xml = XML.replace(">Liquid<", ">Liquid mixture 1<").replace(">Gas<", ">Liquid mixture 2<")
    line = next(tie_lines(parse_thermoml(xml)))
    assert line["liquids"]["Liquid mixture 2"]["1"]["value"] == 0.5


def test_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("CHEME_CACHE_DIR", str(tmp_path))
    calls = []

    def transport(request):
        calls.append(request.url)
        return Response(200, XML, request.url)

    for _ in range(2):
        read_thermoml("10.1234/example", HttpClient(transport=transport))
    assert calls == ["https://trc.nist.gov/ThermoML/10.1234/example.xml"]


@pytest.mark.skipif(os.getenv("CHEME_NETWORK_TESTS") != "1", reason="live NIST archive")
def test_cited_sets():
    refs = yaml.safe_load(Path("tests/data/water_methanol_references.yaml").read_text())
    for ref in refs.values():
        report = read_thermoml(ref["doi"])
        time.sleep(2.1)
        n = int(ref["location"].split()[3]) + 1
        data = next(d for d in report["sets"] if d["number"] == n)
        columns = [k.replace("kPa", "Pa").replace("kJ", "J") for k in ref["columns"]]
        actual = sorted([row[c]["value"] for c in columns] for row in data["rows"])
        if ref["doi"] == "10.1016/j.jct.2009.11.020":
            # The benchmark excludes the twelve pure-component endpoints.
            assert len(actual) == 66
            actual = [row for row in actual if 0 < row[0] < 1]
        expected = sorted(
            [
                float(v) * (1000 if k != c else 1)
                for k, c, v in zip(ref["columns"], columns, row, strict=True)
            ]
            for row in ref["values"]
        )
        for a, b in zip(actual, expected, strict=True):
            assert a == pytest.approx(b, rel=1e-12)
    report = read_thermoml("10.1021/je900337a")
    lines = [line for line in tie_lines(report) if line["T"]["source"]["set"] == 27]
    assert all(line["T"]["value"] == 323.15 for line in lines)
    assert [
        [line["liquids"][f"Liquid mixture {i}"][c]["value"] for i in (1, 2) for c in ("1", "3")]
        for line in lines
    ] == [
        [0.9998, 0, 0.1305, 0],
        [0.9842, 0.0154, 0.2009, 0.1664],
        [0.9757, 0.0238, 0.2769, 0.2593],
        [0.9643, 0.0349, 0.4117, 0.3279],
        [0.958, 0.041, 0.4889, 0.3363],
    ]
    time.sleep(2.1)
    points = list(binary_vle(read_thermoml("10.1021/je2008704")))
    assert sum(p["T"]["source"]["set"] == 4 and p["y"]["source"]["set"] == 5 for p in points) == 21


def test_split_isobaric_sets_require_a_unique_match():
    xml = XML.replace("Temperature, K", "Pressure, kPa").replace(
        "Vapor or sublimation pressure, kPa", "Boiling temperature at pressure P, K"
    )
    report = parse_thermoml(xml)
    first = report["sets"][0]
    second = parse_thermoml(xml.replace("Number>8<", "Number>9<"))["sets"][0]
    del first["rows"][0]["y_A"]
    del second["rows"][0]["T_K"]
    report["sets"].append(second)
    (point,) = binary_vle(report)
    assert point["T"]["source"]["set"] == 8
    assert point["y"]["source"]["set"] == 9
    assert point["P"]["value"] == 300000
    second["rows"].append(second["rows"][0])
    assert not list(binary_vle(report))


def test_invalid_xml_number():
    with pytest.raises(ValueError, match="unknown"):
        parse_thermoml(XML.replace("<VariableValue><nVarNumber>2", "<VariableValue><nVarNumber>3"))
