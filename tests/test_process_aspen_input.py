"""``cheme process aspen-input``: the drafted Aspen Plus input file and ``aspen:`` section
(ADR 0109). The text is checked here; the forms it writes were run on Aspen Plus V14 by hand."""

from __future__ import annotations

import copy
import dataclasses
import shutil
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from chemeascode.domains.process.model import load as load_process
from chemeascode.domains.process.simulation.aspen_input import (
    RENAMED,
    REVIEW,
    UNSUPPORTED,
    _cyclic,
    draft,
    num,
)
from chemeascode.domains.process.simulation.translate import load, translate
from chemeascode.interfaces.cli import app


def _as_column(model):
    """The splitter X1 drawn as a shortcut column: N2 over the top, O2 below."""
    x1 = next(u for u in model["units"] if u["id"] == "X1")
    x1["type"] = "shortcut_column"
    x1["spec"] = {
        "light_key": "N2",
        "heavy_key": "O2",
        "light_key_in_bottoms": 5e-5,
        "heavy_key_in_distillate": 0.002,
        "reflux_ratio": 1.5,
        "condenser": "total",
        "condenser_pressure_Pa": 110000.0,
        "reboiler_pressure_Pa": 130000.0,
    }


EXAMPLE = Path(__file__).parent.parent / "examples" / "process-simulation"
ALIASES = {"N2": "N2", "O2": "O2", "AR": "AR"}


@pytest.fixture(scope="module")
def air():
    process, _ = load_process(EXAMPLE)
    sim, doc, _ = load(EXAMPLE)
    return process, translate(process, sim, doc, "design")


def _draft(air, change=None, **kw):
    process, translation = air
    model = copy.deepcopy(translation.model)
    if change:
        change(model)
    t = dataclasses.replace(translation, model=model)
    return draft(process, t, case="design", plant="air", aliases=ALIASES, **kw)


def _rules(result) -> list[str]:
    return [f.rule for f in result.findings]


def test_num_writes_a_real_with_a_decimal_point():
    assert num(800000) == "800000."
    assert num(0.78) == "0.78"
    assert num(1e-10) == "1E-10"
    assert num(2 / 7) == "0.2857142857"


def test_the_example_drafts_its_blocks_feed_and_databanks(air):
    result = _draft(air)
    assert result.ok, [f.format() for f in result.findings]
    text = result.text
    assert "simulator model " + air[1].fingerprint in text
    assert "IN-UNITS SI" in text
    assert "DATABANKS 'APV140 PURE40'" in text and "NOASPENPCD" in text
    assert "PROPERTIES PENG-ROB" in text
    assert "BLOCK K1 COMPR\n    PARAM TYPE=ISENTROPIC PRES=800000. SEFF=0.78" in text
    assert "BLOCK E1 HEATER\n    PARAM TEMP=308.15 PRES=-20000." in text
    assert "BLOCK X1 FSPLIT\n    FRAC S4 0.7" in text
    assert "MOLE-FRAC N2 0.7812 / O2 0.2096 / AR 0.0092" in text
    assert text.isascii()


def test_the_example_mapping_writes_the_feed_and_reads_the_outlets(air):
    mapping = _draft(air).mapping
    assert mapping["input"] == "process/aspen/air.bkp"
    assert mapping["components"] == ALIASES
    paths = [w["path"] for w in mapping["writes"]]
    assert paths[0] == r"\Data\Streams\S1\Input\TEMP\MIXED"
    flow = next(w for w in mapping["writes"] if "TOTFLOW" in w["path"])
    assert flow["unit"] == "kg/sec"
    assert flow["require"] == [{"path": r"\Data\Streams\S1\Input\FLOWBASE\MIXED", "token": "MASS"}]
    frac = next(w for w in mapping["writes"] if w["from"]["quantity"] == "composition")
    assert frac["require"][0]["token"] == "MOLE-FRAC"
    temp = next(o for o in mapping["outputs"] if o["path"].endswith("RES_TEMP"))
    assert temp["path"] == r"\Data\Streams\{stream}\Output\RES_TEMP"
    assert set(temp["to"]["streams"]) <= {"S2", "S3", "S4", "S5"}
    power = [o for o in mapping["outputs"] if o["path"].endswith("BRAKE_POWER")]
    assert power == [
        {
            "path": r"\Data\Blocks\K1\Output\BRAKE_POWER",
            "unit": "Watt",
            "to": {"stream": "W1", "quantity": "duty"},
        }
    ]


def test_authored_cells_are_not_mapped_and_are_listed(air):
    process, translation = air
    authored = [
        f"{s.id}.{q}"
        for s in process.flowsheet.streams
        if s.id in translation.outlets
        for q, cell in (
            (s.model_dump(mode="json", by_alias=True).get("state") or {}).get("design") or {}
        ).items()
        if isinstance(cell, dict) and cell.get("provenance") not in (None, "calculated")
    ]
    result = _draft(air)
    assert sorted(result.skipped) == sorted(set(authored))
    for item in result.mapping["outputs"]:
        to = item["to"]
        for stream in to.get("streams", [to.get("stream")]):
            assert f"{stream}.{to['quantity']}" not in authored


def test_a_long_id_is_renamed_and_reported(air):
    def rename(model):
        model["units"][0]["id"] = "COMPRESSOR1"

    result = _draft(air, rename)
    assert result.ok
    assert RENAMED in _rules(result)
    assert ("block", "COMPRESSOR1") in result.renamed
    name = result.renamed[("block", "COMPRESSOR1")]
    assert len(name) <= 8 and f"BLOCK {name} COMPR" in result.text
    assert "; renamed block COMPRESSOR1 -> " + name in result.text


def test_an_intercooled_compressor_is_refused_and_nothing_written(air):
    def stages(model):
        model["units"][0]["spec"]["stages"] = 2

    result = _draft(air, stages)
    assert not result.ok and result.text == ""
    assert UNSUPPORTED in _rules(result)


def test_an_unknown_release_is_refused(air):
    result = _draft(air, release="V99")
    assert not result.ok
    assert UNSUPPORTED in _rules(result)


def test_a_heat_exchanger_is_two_heaters_joined_by_a_heat_stream(air):
    def exchanger(model):
        model["streams"].append(
            {
                "id": "S6",
                "kind": "material",
                "feed": {**model["streams"][0]["feed"], "temperature_K": 420.0},
            }
        )
        model["streams"] += [{"id": sid, "kind": "material", "feed": None} for sid in ("S7", "S8")]
        model["units"].append(
            {
                "id": "H1",
                "type": "heat_exchanger",
                "inlets": ["S1", "S6"],
                "outlets": ["S7", "S8"],
                "roles": [],
                "energies": {},
                "spec": {"cold_outlet_temperature_K": 350.0},
            }
        )
        model["units"][0]["inlets"] = ["S7"]

    result = _draft(air, exchanger)
    assert result.ok, [f.format() for f in result.findings]
    text = result.text
    assert "HEATX" not in text
    assert "DEF-STREAMS HEAT QH1" in text
    # S1 (298 K) is the cold side: its heater sets the temperature and gives the heat away
    assert "BLOCK H1-C IN=S1 OUT=S7 QH1" in text
    assert "BLOCK H1-H IN=S6 QH1 OUT=S8" in text
    assert "BLOCK H1-C HEATER\n    PARAM TEMP=350. PRES=0." in text


def test_a_heat_exchanger_without_inlet_temperatures_is_refused(air):
    def exchanger(model):
        model["units"].append(
            {
                "id": "H1",
                "type": "heat_exchanger",
                "inlets": ["S4", "S5"],
                "outlets": ["S7", "S8"],
                "roles": [],
                "energies": {},
                "spec": {"cold_outlet_temperature_K": 350.0},
            }
        )

    process, translation = air
    states = {s.id: s.state.get("design") for s in process.flowsheet.streams}
    if all(getattr(states.get(s), "temperature", None) is not None for s in ("S4", "S5")):
        pytest.skip("the example gives both temperatures")
    result = _draft(air, exchanger)
    assert UNSUPPORTED in _rules(result)


def test_an_isothermal_equilibrium_reactor_is_refused(air):
    def reactor(model):
        model["units"].append(
            {
                "id": "R1",
                "type": "equilibrium_reactor",
                "inlets": ["S5"],
                "outlets": ["S9"],
                "roles": [],
                "energies": {},
                "spec": {
                    "mode": "isothermal",
                    "pressure_Pa": 7e5,
                    "reactions": [{"stoichiometry": {"N2": -1, "O2": -1}}],
                },
            }
        )

    result = _draft(air, reactor)
    assert UNSUPPORTED in _rules(result)


def test_cyclic_sees_a_loop_through_a_heat_stream():
    edges = [
        ("A", ["S1", "S4"], ["S2"]),
        ("B", ["S2"], ["S3", "Q"]),
        ("C", ["S3", "Q"], ["S4", "S5"]),
    ]
    assert _cyclic(edges, set())
    assert not _cyclic(edges, {"S4"})
    # torn at S3 the loop still closes through the heat stream Q
    assert _cyclic(edges, {"S3"})
    assert not _cyclic(edges, {"S2"})


def test_only_needed_tears_are_written(air):
    def loop(model):
        model["streams"].append({"id": "S9", "kind": "material", "feed": None})
        model["units"].append(
            {
                "id": "M1",
                "type": "mixer",
                "inlets": ["S1", "S5"],
                "outlets": ["S9"],
                "roles": [],
                "energies": {},
                "spec": {},
            }
        )
        model["units"][0]["inlets"] = ["S9"]
        guess = {"temperature_K": 300.0, "pressure_Pa": 7e5, "mass_flow_kg_s": 0.1}
        guess["mole_fractions"] = {"N2": 0.78, "O2": 0.21, "AR": 0.01}
        model["recycles"] = [{"stream": "S5", "guess": guess}, {"stream": "S9", "guess": guess}]

    result = _draft(air, loop)
    assert result.ok, [f.format() for f in result.findings]
    tears = [line.strip() for line in result.text.splitlines() if line.strip().startswith("TEAR")]
    assert len(tears) == 1


def test_review_notes_go_into_the_header(air):
    def gibbs(model):
        model["streams"].append({"id": "S9", "kind": "material", "feed": None})
        model["units"].append(
            {
                "id": "R1",
                "type": "gibbs_reactor",
                "inlets": ["S5"],
                "outlets": ["S9"],
                "roles": [],
                "energies": {},
                "spec": {
                    "mode": "outlet_temperature",
                    "outlet_temperature_K": 600.0,
                    "components": ["N2", "O2"],
                },
            }
        )

    result = _draft(air, gibbs)
    assert result.ok, [f.format() for f in result.findings]
    assert [f.ids for f in result.findings if f.rule == REVIEW] == [["R1"]]
    assert "; REVIEW R1: RGIBBS considers every component a product" in result.text
    assert "BLOCK R1 RGIBBS\n    PARAM TEMP=600." in result.text


def test_cli_writes_the_input_and_the_mapping(tmp_path, monkeypatch):
    plant = tmp_path / "air"
    shutil.copytree(EXAMPLE, plant)
    monkeypatch.chdir(plant)
    args = ["process", "aspen-input"] + [f"--alias={k}={v}" for k, v in ALIASES.items()]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    inp = plant / "process" / "aspen" / "air.inp"
    assert inp.read_bytes().count(b"\r\n") == 0
    assert "BLOCK K1 COMPR" in inp.read_text(encoding="ascii")
    text = (plant / "process" / "aspen" / "air.mapping.yaml").read_text(encoding="utf-8")
    assert text.startswith("# The drafted aspen: section")
    assert yaml.safe_load(text)["aspen"]["release"] == "V14"


def test_cli_refuses_a_bad_alias(tmp_path, monkeypatch):
    plant = tmp_path / "air"
    shutil.copytree(EXAMPLE, plant)
    monkeypatch.chdir(plant)
    result = CliRunner().invoke(app, ["process", "aspen-input", "--alias", "N2"])
    assert result.exit_code == 2


def test_a_shortcut_column_is_dstwu_with_design_specs_at_one_percent(air):
    """Near full recovery a key's fraction follows 1 - RECOVL: a tolerance of 1e-4 of the target
    stopped V14's secant on methanol-1's C202 ("manipulated parameter not changing"), 1 %
    converged every spec."""
    result = _draft(air, _as_column)
    assert result.ok, result.findings
    text = result.text
    assert "BLOCK X1 DSTWU" in text and "LIGHTKEY=N2" in text and "HEAVYKEY=O2" in text
    assert 'SPEC "X" TO "5E-05"\n    TOL-SPEC "5E-07"' in text
    assert 'SPEC "X" TO "0.002"\n    TOL-SPEC "2E-05"' in text
    assert text.count('LIMITS "1E-10" "0.9999999999"') == 2
