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
    KNOWN_ALIASES,
    RENAMED,
    REVIEW,
    UNSUPPORTED,
    _cyclic,
    _Names,
    _stage_discharges,
    _Writer,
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


def test_an_outlet_without_flow_reads_back_its_flow_only(air, monkeypatch):
    """Aspen gives an empty stream no state: its RES_TEMP reads None (seen on V14)."""
    monkeypatch.setattr(_Writer, "_no_flow", lambda self, s: s == "S4")
    result = _draft(air)
    reads = {
        o["path"].rsplit("\\", 1)[1]: o["to"].get("streams", []) for o in result.mapping["outputs"]
    }
    assert "S4" in reads["RES_MASSFLOW"]
    assert "S4" not in reads["RES_TEMP"] and "S4" not in reads["RES_PRES"]
    assert "S4.temperature" in result.stateless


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


def _cooled(model, stages=2, outlets=None):
    k1 = model["units"][0]
    k1["spec"] |= {"stages": stages, "outlet_temperature_K": 313.15}
    k1["spec"]["cooler_pressure_drop_Pa"] = 10000.0
    k1["energies"] = {"energy": "W1", "cooling": "Q1"}
    if outlets:
        model["streams"] += [{"id": s, "kind": "material", "feed": None} for s in outlets]
        k1["outlets"] = [k1["outlets"][0], *outlets]


def test_stage_discharges_take_the_coolers_drops_as_dwsim():
    p = _stage_discharges(100000.0, 800000.0, 10000.0, 2)
    assert p is not None and len(p) == 2
    ratio = p[0] / 100000.0
    assert p[1] == pytest.approx((p[0] - 10000.0) * ratio)
    assert p[1] - 10000.0 == pytest.approx(800000.0)
    assert _stage_discharges(800000.0, 100000.0, 0.0, 2) is None


def test_a_cooled_compressor_is_mcompr_with_its_stage_pressures(air):
    result = _draft(air, lambda m: _cooled(m, outlets=["S9"]))
    assert result.ok, [f.format() for f in result.findings]
    text = result.text
    start = air[1].model["streams"][0]["feed"]["pressure_Pa"]
    p = _stage_discharges(start, 800000.0, 10000.0, 2)
    assert f"BLOCK K1 MCOMPR\n    PARAM NSTAGE=2 TYPE=ISENTROPIC PRES={num(p[1])}" in text
    assert f"COMPR-SPECS 1 PRES={num(p[0])} SEFF=0.78 / &\n        2 PRES=" in text
    assert "COOLER-SPECS 1 TEMP=313.15 PDROP=10000." in text
    # the condensate of every cooler leaves by the second outlet
    assert "PRODUCTS S2 2 / S9 GLOBAL L" in text
    outputs = {o["path"]: o for o in result.mapping["outputs"]}
    assert outputs[r"\Data\Blocks\K1\Output\WNET"]["to"] == {"stream": "W1", "quantity": "duty"}
    cooling = outputs[r"\Data\Blocks\K1\Output\QNET"]
    assert cooling["sign"] == -1 and cooling["to"]["stream"] == "Q1"


def test_a_polytropic_cooled_compressor_is_refused(air):
    def poly(model):
        _cooled(model)
        model["units"][0]["spec"]["path"] = "polytropic"

    assert UNSUPPORTED in _rules(_draft(air, poly))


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


def _reactor(kind, inlets, outlets, spec):
    def change(model):
        model["streams"] += [
            {"id": s, "kind": "material", "feed": None}
            for s in outlets
            if s not in {x["id"] for x in model["streams"]}
        ]
        model["units"].append(
            {
                "id": "R1",
                "type": kind,
                "inlets": inlets,
                "outlets": outlets,
                "roles": [],
                "energies": {},
                "spec": spec,
            }
        )

    return change


EQUILIBRIUM = {"mode": "isothermal", "reactions": [{"stoichiometry": {"N2": -1, "O2": -1}}]}


def test_an_isothermal_reactor_is_written_at_its_inlet_temperature(air):
    t = air[1].model["streams"][0]["feed"]["temperature_K"]
    result = _draft(air, _reactor("equilibrium_reactor", ["S1"], ["S9"], EQUILIBRIUM))
    assert result.ok, [f.format() for f in result.findings]
    assert f"BLOCK R1 REQUIL\n    PARAM NREAC=1 TEMP={num(t)}" in result.text
    assert [f.ids for f in result.findings if f.rule == REVIEW] == [["R1"]]


def test_an_isothermal_reactor_of_two_inlet_temperatures_is_refused(air):
    def two(model):
        model["streams"].append(
            {"id": "S6", "kind": "material", "feed": {**model["streams"][0]["feed"]}}
        )
        model["streams"][-1]["feed"]["temperature_K"] = 420.0
        _reactor("equilibrium_reactor", ["S1", "S6"], ["S9"], EQUILIBRIUM)(model)

    assert UNSUPPORTED in _rules(_draft(air, two))


def test_a_reactor_with_vapour_and_liquid_outlets_is_followed_by_a_flash(air):
    spec = {
        "mode": "adiabatic",
        "reactions": [{"stoichiometry": {"N2": -1, "O2": -1}, "base": "O2", "conversion": 0.1}],
    }
    result = _draft(air, _reactor("conversion_reactor", ["S5"], ["S9", "S10"], spec))
    assert result.ok, [f.format() for f in result.findings]
    text = result.text
    assert "BLOCK R1 IN=S5 OUT=R1P" in text
    assert "BLOCK R1-F IN=R1P OUT=S9 S10" in text
    assert "BLOCK R1-F FLASH2\n    PARAM PRES=0. DUTY=0." in text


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


def test_the_plants_kij_are_written_as_prop_data(air):
    """The plant's kij replace what Aspen retrieves for those pairs (PRKBV ran on V14, asu-1's
    Ar/O2); without any, no PROP-DATA is written."""

    def kij(model):
        model["interaction_parameters"] = [{"components": ["AR", "O2"], "kij": 0.0143}]

    result = _draft(air, kij)
    assert result.ok, [f.format() for f in result.findings]
    assert REVIEW not in _rules(result)
    assert (
        "PROPERTIES PENG-ROB\nPROP-DATA PRKBV-1\n    IN-UNITS SI\n    PROP-LIST PRKBV\n"
        "    BPVAL AR O2 0.0143 0. 0. 0. 1000.\nFLOWSHEET" in result.text
    )
    assert "; PRKBV: the kij of process/simulation.yaml for AR/O2" in result.text
    assert "PROP-DATA" not in _draft(air).text


def test_kij_of_a_method_without_a_drafted_parameter_are_left_to_review(air):
    def nrtl(model):
        model["property_package"] = "NRTL"
        model["interaction_parameters"] = [{"components": ["AR", "O2"], "kij": 0.0143}]

    result = _draft(air, nrtl)
    assert "PROP-DATA" not in result.text
    assert any("no kij parameter is drafted for NRTL" in f.message for f in result.findings)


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


def test_activity_shortcut_requires_outlet_flows(air):
    def change(model):
        _as_column(model)
        model["property_package"] = "NRTL"

    result = _draft(air, change)
    assert not result.ok
    assert "DSTWU" not in result.text


@pytest.mark.parametrize("method", ["NRTL", "UNIQUAC"])
def test_activity_shortcut_uses_case_split(air, method, monkeypatch):
    from types import SimpleNamespace

    flows = {"S4": {"N2": 9, "O2": 2}, "S5": {"N2": 1, "O2": 8}}
    monkeypatch.setattr(
        "chemeascode.domains.process.model.stream_flows",
        lambda process, stream, case: SimpleNamespace(components=flows.get(stream.id, {})),
    )

    def change(model):
        _as_column(model)
        model["property_package"] = method

    result = _draft(air, change)
    assert result.ok, result.findings
    assert "BLOCK X1 SEP" in result.text
    assert "FRACS=0.9 0.2" in result.text
    assert "RECOVL" not in result.text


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


def _rigorous(**spec):
    """The splitter X1 drawn as a rigorous column (its outlets distillate S4, bottoms S5)."""

    def change(model):
        x1 = next(u for u in model["units"] if u["id"] == "X1")
        x1["type"] = "distillation_column"
        x1["energies"] = {"condenser": "QC", "reboiler": "QR"}
        x1["spec"] = {
            "stages": 10,
            "feed_stages": [5],
            "condenser_pressure_Pa": 110000.0,
            "reboiler_pressure_Pa": 130000.0,
            "condenser": "total",
            "reboiler": True,
            "condenser_spec": {"type": "Stream_Ratio", "value": 1.5, "unit": "", "component": None},
            "reboiler_spec": {
                "type": "Product_Mass_Flow_Rate",
                "value": 360.0,
                "unit": "kg/h",
                "component": None,
            },
            "vapor_flow": None,
            "side_draws": [],
            **spec,
        }

    return change


def test_a_rigorous_column_is_radfrac(air):
    result = _draft(air, _rigorous())
    assert result.ok, [f.format() for f in result.findings]
    text = result.text
    assert "BLOCK X1 RADFRAC\n    PARAM NSTAGE=10\n    COL-CONFIG CONDENSER=TOTAL\n" in text
    assert "FEEDS S3 5 ON-STAGE" in text
    assert "PRODUCTS S4 1 L / S5 10 L" in text
    assert "P-SPEC 1 110000. / 10 130000." in text
    assert "COL-SPECS MOLE-RR=1.5 MASS-B=0.1" in text  # 360 kg/h in kg/s
    paths = {o["path"] for o in result.mapping["outputs"]}
    assert {r"\Data\Blocks\X1\Output\COND_DUTY", r"\Data\Blocks\X1\Output\REB_DUTY"} <= paths


def test_a_partial_condenser_takes_the_vapour_share_and_side_draws_their_flow(air):
    def partial(model):
        _rigorous(
            condenser="partial",
            reboiler=False,
            condenser_spec={
                "type": "Product_Mass_Flow_Rate",
                "value": 300.0,
                "unit": "kg/h",
                "component": None,
            },
            reboiler_spec=None,
            vapor_flow={"value": 100.0, "basis": "mass"},
            side_draws=[{"stage": 2, "phase": "liquid", "value": 36.0, "basis": "mass"}],
        )(model)
        model["streams"] += [{"id": s, "kind": "material", "feed": None} for s in ("S8", "S9")]
        x1 = next(u for u in model["units"] if u["id"] == "X1")
        x1["outlets"] = ["S8", "S4", "S5", "S9"]  # vapour, distillate, bottoms, side draw

    result = _draft(air, partial)
    assert result.ok, [f.format() for f in result.findings]
    text = result.text
    assert "COL-CONFIG CONDENSER=PARTIAL-V-L REBOILER=NONE" in text
    assert "PRODUCTS S8 1 V / S4 1 L / S5 10 L / S9 2 L MASS-FLOW=0.01" in text
    assert "COL-SPECS MASS-D=0.1111111111 MASS-RDV=0.25" in text


def test_a_column_spec_needing_a_design_spec_is_refused(air):
    fraction = {"type": "Component_Fraction", "value": 0.99, "unit": "M", "component": "N2"}
    assert UNSUPPORTED in _rules(_draft(air, _rigorous(condenser_spec=fraction)))


def test_a_multi_stream_exchanger_is_mheatx_of_four_characters(air, monkeypatch):
    def exchanger(model):
        feed = model["streams"][0]["feed"]
        for sid, t in (("S6", 420.0), ("S7", 250.0)):
            model["streams"].append(
                {"id": sid, "kind": "material", "feed": {**feed, "temperature_K": t}}
            )
        model["streams"] += [
            {"id": s, "kind": "material", "feed": None} for s in ("S8", "S9", "S10")
        ]
        model["units"].append(
            {
                "id": "E3101",
                "type": "multi_stream_exchanger",
                "inlets": ["S6", "S7", "S1"],
                "outlets": ["S8", "S9", "S10"],
                "roles": [],
                "energies": {},
                "spec": {
                    "sides": [
                        {"outlet_temperature_K": 300.0, "pressure_drop_Pa": 10000.0},
                        {"outlet_temperature_K": 280.0, "pressure_drop_Pa": 0.0},
                        {"outlet_temperature_K": None, "pressure_drop_Pa": 0.0},
                    ]
                },
            }
        )

    temperatures = {"S6": 420.0, "S7": 250.0, "S1": 290.0, "S10": 330.0}
    monkeypatch.setattr(_Writer, "_temperature", lambda self, sid: temperatures.get(sid))
    result = _draft(air, exchanger)
    assert result.ok, [f.format() for f in result.findings]
    text = result.text
    # S6 cools to 300 K, S7 warms to 280 K, S1 takes the balance and warms (330 K in the case)
    assert "BLOCK E310 IN=S6 S7 S1 OUT=S8 S9 S10" in text
    assert "HOT-SIDE S6 S8 TEMP=300. PRES=-10000." in text
    assert "COLD-SIDE S7 S9 TEMP=280. PRES=0. / &\n        S1 S10 PRES=0." in text
    # Aspen joins the sides only in the free side's heater: no cycle through S6 -> S8
    assert ("E310#2", ["S1", "E310#Q0", "E310#Q1"], ["S10"]) in _edges(air, exchanger)
    assert "acyclic" not in result.mapping
    # a loop of the plant through S6 -> S8 that Aspen's flowsheet does not have
    from chemeascode.domains.process.simulation import aspen

    monkeypatch.setattr(aspen, "recycle", lambda process, exclude=(): ["S6", "S8"])
    looped = _draft(air, exchanger)
    assert looped.mapping["acyclic"] is True and "CONVERGENCE" not in looped.text

    del temperatures["S10"]  # the free side's direction comes from the case
    assert UNSUPPORTED in _rules(_draft(air, exchanger))


def _edges(air, change):
    process, translation = air
    model = copy.deepcopy(translation.model)
    change(model)
    writer = _Writer(
        process,
        dataclasses.replace(translation, model=model),
        model,
        "design",
        "air",
        "V14",
        ALIASES,
    )
    writer.run()
    return writer.edges


def test_names_keep_an_mheatx_id_to_four_characters():
    names = _Names()
    assert names("block", "E3101", 4) == "E310"
    assert names("block", "E3102", 4) == "E311"
    assert names("block", "E1", 4) == "E1"


def test_known_aliases_name_the_isomers_seen_on_v14():
    assert KNOWN_ALIASES["100-41-4"] == "C8H10-4"  # ethylbenzene, not a xylene
    assert KNOWN_ALIASES["98-82-8"] == "C9H12-2"  # cumene


def test_cli_writes_no_calculated_feed_value_and_every_component(tmp_path, monkeypatch):
    """A feed value calculated outside the simulated part (propagate's boundary stream) stays
    the input file's: the mapping writes only authored values. A component in no feed is still
    an Aspen component, since the mapping lists every one of materials.yaml."""
    plant = tmp_path / "air"
    shutil.copytree(EXAMPLE, plant)
    flowsheet = plant / "process" / "flowsheet.yaml"
    text = flowsheet.read_text(encoding="utf-8")
    text = text.replace(
        "flow: {value: 1000, provenance: given, source: basis of design}",
        "flow: {value: 1000, provenance: calculated, source: 'cheme process propagate'}",
    )
    flowsheet.write_text(text, encoding="utf-8")
    materials = plant / "process" / "materials.yaml"
    text = materials.read_text(encoding="utf-8").replace(
        "templates:",
        '  - {id: H2O, name: Water, formula: H2O, cas: 7732-18-5, chebi: "CHEBI:15377", '
        "molar_mass: 18.015, normal_boiling_point: 373.12}\ntemplates:",
    )
    materials.write_text(text, encoding="utf-8")
    monkeypatch.chdir(plant)
    aliases = {**ALIASES, "H2O": "H2O"}
    args = ["process", "aspen-input"] + [f"--alias={k}={v}" for k, v in aliases.items()]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    text = (plant / "process" / "aspen" / "air.mapping.yaml").read_text(encoding="utf-8")
    assert "# not written (calculated in case design, the input file's value): S1.flow" in text
    mapping = yaml.safe_load(text)["aspen"]
    assert not any("TOTFLOW" in w["path"] for w in mapping["writes"])
    assert mapping["components"] == aliases
    inp = (plant / "process" / "aspen" / "air.inp").read_text(encoding="ascii")
    assert "    H2O H2O" in inp


def test_an_activity_coefficient_method_names_its_binary_bank(air):
    """Without the VLE-IG bank V14 says every NRTL pair is zero (GM05I.1); core#577."""

    def nrtl(model):
        model["property_package"] = "NRTL"

    text = _draft(air, nrtl).text
    assert "DATABANKS 'APV140 PURE40' / 'APV140 AQUEOUS' / 'APV140 SOLIDS' / " in text
    assert "'APV140 INORGANIC' / 'APV140 VLE-IG' / NOASPENPCD\n" in text
    assert "PROP-SOURCES " in text and text.count("'APV140 VLE-IG'") == 2
    assert "VLE-IG" not in _draft(air).text  # Peng-Robinson retrieves no NRTL set


def test_an_activity_coefficient_draft_prints_its_parameters_for_review(air):
    """A COM run does not retrieve the VLE-IG pairs the engine does (core#593): the draft asks
    the engine to print them and leaves copying them into PROP-DATA to review."""

    def nrtl(model):
        model["property_package"] = "NRTL"

    result = _draft(air, nrtl)
    assert "PROPERTIES NRTL\nPROPERTY-REP PARAMS\n" in result.text
    review = [f for f in result.findings if f.rule == REVIEW and "core#593" in f.message]
    assert len(review) == 1 and "PROP-DATA NRTL-1" in review[0].hint
    assert "PROPERTY-REP" not in _draft(air).text


def test_known_aliases_name_the_oxygenates_and_naoh_seen_on_v14():
    """core#578: the bare formula is another compound (C8H18O a 380 K ether) or none."""
    assert KNOWN_ALIASES["104-76-7"] == "C8H18O-3"  # 2-ethylhexanol
    assert KNOWN_ALIASES["109-21-7"] == "C8H16O2-D1"  # n-butyl butyrate
    assert KNOWN_ALIASES["75-21-8"] == "C2H4O-2"  # ethylene oxide, not acetaldehyde
    assert KNOWN_ALIASES["64-17-5"] == "C2H6O-2"  # ethanol
    assert KNOWN_ALIASES["1310-73-2"] == "NAOH"


def test_a_formula_alias_of_two_carbons_is_reviewed_with_its_boiling_point(air, monkeypatch):
    """A formula alias names the compound Aspen finds first: from two carbons on (C2H6O is
    no alias) it is left to review, with materials.yaml's normal boiling point to compare."""
    from chemeascode.domains.process.simulation import aspen_input

    monkeypatch.setattr(aspen_input, "_formula", lambda cas: "C2H6O")
    process, translation = air
    result = draft(
        process, translation, case="design", plant="air", aliases={"O2": "O2", "AR": "AR"}
    )
    review = [f for f in result.findings if f.rule == REVIEW]
    assert [f.ids for f in review] == [["N2"]]
    assert "N2 (C2H6O, Tb 77.4 K): the alias is the formula" in review[0].message


def test_a_feed_given_in_mass_fractions_is_written_and_mapped_as_mass_fractions(
    tmp_path, monkeypatch
):
    """core#579: the draft writes the case's basis, so the mapping's write of the composition
    matches the case (crosscheck refuses a mole_fraction write of a mass_fraction case)."""
    plant = tmp_path / "air"
    shutil.copytree(EXAMPLE, plant)
    flowsheet = plant / "process" / "flowsheet.yaml"
    text = flowsheet.read_text(encoding="utf-8")
    assert "composition: {basis: mole_fraction, values: {N2: 0.7812" in text
    text = text.replace(
        "composition: {basis: mole_fraction, values: {N2: 0.7812",
        "composition: {basis: mass_fraction, values: {N2: 0.7812",
    )
    flowsheet.write_text(text, encoding="utf-8")
    monkeypatch.chdir(plant)
    args = ["process", "aspen-input"] + [f"--alias={k}={v}" for k, v in ALIASES.items()]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    inp = (plant / "process" / "aspen" / "air.inp").read_text(encoding="ascii")
    assert "    MASS-FRAC N2 0.7812 / O2 0.2096 / AR 0.0092" in inp
    mapping = yaml.safe_load(
        (plant / "process" / "aspen" / "air.mapping.yaml").read_text(encoding="utf-8")
    )["aspen"]
    write = next(w for w in mapping["writes"] if w["from"]["quantity"] == "composition")
    assert write["basis"] == "mass_fraction"
    assert write["require"][0]["token"] == "MASS-FRAC"


def test_energy_only_compressor(tmp_path, monkeypatch):
    from chemeascode.integrations import dwsim
    from tests.test_process_simulate import fake

    monkeypatch.setattr(dwsim, "solve", fake)
    plant = tmp_path / "air"
    shutil.copytree(EXAMPLE, plant)
    monkeypatch.chdir(plant)
    path = plant / "process" / "flowsheet.yaml"
    fs = yaml.safe_load(path.read_text())
    fs["blocks"].append(
        {
            "id": "VAC301",
            "title": "Vacuum system",
            "class": "Compressing",
            "ports": [{"id": "w", "direction": "in", "kind": "energy"}],
        }
    )
    fs["streams"].append(
        {
            "id": "W2",
            "title": "Vacuum power",
            "kind": "energy",
            "from": "POWER.w",
            "to": "VAC301.w",
        }
    )
    path.write_text(yaml.safe_dump(fs))
    runner = CliRunner()
    check = runner.invoke(app, ["process", "simulate", "--check"])
    assert check.exit_code == 0, check.output
    args = ["process", "aspen-input"] + [f"--alias={k}={v}" for k, v in ALIASES.items()]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    inp = (plant / "process" / "aspen" / "air.inp").read_text()
    assert "BLOCK K1 COMPR" in inp
    assert "VAC301" not in inp


def test_pr_water_sulfide_bottoms_use_case_split(air, monkeypatch):
    from chemeascode.domains.process import model as process_model

    def change(model):
        _as_column(model)
        model["property_package"] = "Peng-Robinson (PR)"

    def flows(process, stream, case):
        if stream.id == "S4":
            return process_model.Flows(3, {"N2": 2, "O2": 1}, [])
        return process_model.Flows(10, {"N2": 8, "O2": 2}, [])

    monkeypatch.setattr(process_model, "stream_flows", flows)
    monkeypatch.setitem(ALIASES, "N2", "H2O")
    monkeypatch.setitem(ALIASES, "O2", "C2H6S-2")
    result = _draft(air, change)
    assert result.ok, result.findings
    assert "BLOCK X1 SEP" in result.text
    assert "DESIGN-SPEC" not in result.text
    assert "FRACS=0.2 0.333333" in result.text
    assert any("column duties" in f.message for f in result.findings)


def test_pr_shortcut_reviews_negative_reflux(air):
    def change(model):
        _as_column(model)
        model["property_package"] = "Peng-Robinson (PR)"

    result = _draft(air, change)
    assert "BLOCK X1 DSTWU" in result.text
    assert any(f.rule == REVIEW and "negative Underwood Rmin" in f.message for f in result.findings)
