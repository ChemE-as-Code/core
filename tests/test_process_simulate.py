"""cheme process simulate: the simulator model (translate), fill and check with a stand-in
solver, and, with CHEME_DWSIM_TESTS=1, the real DWSIM (docker image or CHEME_DWSIM_PATH).

The integration test checks DWSIM against a hand calculation: ideal-gas compression of air,
T2 = T1 + T1 ((P2/P1)^((k-1)/k) - 1) / eta, k = 1.4, which Peng-Robinson follows within a few
kelvin at 8 bar(a) and ambient temperature.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from chemeascode.domains.process.model import load as load_process
from chemeascode.domains.process.simulation.run import run
from chemeascode.domains.process.simulation.translate import load, translate
from chemeascode.foundation.workspace import Workspace
from chemeascode.integrations import dwsim

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
dwsim_tests = pytest.mark.skipif(
    os.environ.get("CHEME_DWSIM_TESTS") != "1",
    reason="needs DWSIM (set CHEME_DWSIM_TESTS=1 with the docker image or a local install)",
)


@pytest.fixture
def plant(tmp_path):
    shutil.copytree(EXAMPLES / "process-simulation", tmp_path / "plant")
    return Workspace(tmp_path / "plant")


def _model(ws: Workspace, case: str = "design"):
    process, _ = load_process(ws.root)
    sim, doc, found = load(ws.root)
    assert not found
    return translate(process, sim, doc, case)


def _state(ws: Workspace, stream: str) -> dict:
    data = yaml.safe_load((ws.root / "process/flowsheet.yaml").read_text(encoding="utf-8"))
    return next(s for s in data["streams"] if s["id"] == stream).get("state", {}).get("design", {})


def _edit(ws: Workspace, path: str, edit) -> None:
    file = ws.root / path
    data = yaml.safe_load(file.read_text(encoding="utf-8"))
    edit(data)
    file.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


AIR = {"N2": 0.7812, "O2": 0.2096, "AR": 0.0092}


def fake(model, save=None, *, timeout_s=900, converged=True, t2=598.0):
    """What DWSIM returns for the example, near enough for the bookkeeping."""
    feed = next(s["feed"] for s in model["streams"] if s["feed"])
    m = feed["mass_flow_kg_s"]
    split = next(u["spec"]["fractions"] for u in model["units"] if u["type"] == "splitter")

    def stream(t, p, flow):
        return {
            "temperature_K": t,
            "pressure_Pa": p,
            "mass_flow_kg_s": flow,
            "mole_fractions": dict(AIR),
            "vapor_fraction": 1.0,
        }

    return {
        "ok": True,
        "version": "9.0.5.0",
        "converged": converged,
        "iterations": 1,
        "messages": [] if converged else ["E1: not calculated"],
        "streams": {
            "S2": stream(t2, 800000.0, m),
            "S3": stream(308.15, 780000.0, m),
            "S4": stream(308.15, 780000.0, m * split[0]),
            "S5": stream(308.15, 780000.0, m * split[1]),
        },
        "energies": {"W1": {"duty_kW": 84.2}},
        "units": {"K1": {"duty_kW": 84.2}, "E1": {"duty_kW": -81.0}},
    }


# -- translate ----------------------------------------------------------------------------------


def test_translate_the_example(plant):
    found = _model(plant)
    assert not [f for f in found.findings if f.level == "error"]
    model = found.model
    assert [(u["id"], u["type"]) for u in model["units"]] == [
        ("K1", "compressor"),
        ("E1", "cooler"),
        ("X1", "splitter"),
    ]
    k1, e1, x1 = model["units"]
    assert k1["spec"] == {"outlet_pressure_Pa": 800000.0, "efficiency": 0.78}
    assert k1["energies"] == {"energy": "W1"} and found.energies == {"W1": ("K1", "duty_kW")}
    assert e1["spec"] == {"outlet_temperature_K": 308.15, "pressure_drop_Pa": 20000.0}
    assert x1["outlets"] == ["S4", "S5"] and x1["spec"]["fractions"] == [0.7, 0.3]
    feed = model["streams"][0]["feed"]
    assert feed["pressure_Pa"] == pytest.approx(101325.0)
    assert feed["mass_flow_kg_s"] == pytest.approx(1000 / 3600)
    assert [c["cas"] for c in model["compounds"]] == ["7727-37-9", "7782-44-7", "7440-37-1"]
    assert found.outlets == ["S2", "S3", "S4", "S5"]


def test_fingerprint_follows_the_specs(plant):
    before = _model(plant).fingerprint
    _edit(
        plant,
        "process/simulation.yaml",
        lambda d: d["specs"]["K1"]["efficiency"].update(value=0.7),
    )
    assert _model(plant).fingerprint != before


def test_refusals_name_file_line_and_rule(plant):
    def spoil(d):
        d["specs"]["K1"].pop("efficiency")
        d["specs"]["E1"]["duty"] = {"value": -80, "provenance": "assumed"}

    _edit(plant, "process/simulation.yaml", spoil)
    _edit(plant, "process/flowsheet.yaml", lambda d: d["streams"][0]["state"]["design"].pop("flow"))
    found = _model(plant)
    assert found.model is None
    by_rule = {(f.rule, tuple(f.ids)): f for f in found.findings if f.level == "error"}
    assert ("cheme.process-sim-spec", ("K1",)) in by_rule
    assert (
        "exactly one of outlet_temperature, duty"
        in by_rule[("cheme.process-sim-spec", ("E1",))].message
    )
    feed = by_rule[("cheme.process-sim-feed-incomplete", ("S1",))]
    assert feed.file == "process/flowsheet.yaml" and feed.line and "flow" in feed.message
    assert all(f.line for f in by_rule.values())


def test_unmapped_class_and_unit_override(plant):
    _edit(plant, "process/flowsheet.yaml", lambda d: d["steps"][0].update({"class": "ProcessStep"}))
    found = _model(plant)
    assert found.model is None
    assert any(f.rule.endswith("sim-unmapped") and f.ids == ["K1"] for f in found.findings)
    _edit(plant, "process/simulation.yaml", lambda d: d["specs"]["K1"].update(unit="compressor"))
    assert _model(plant).model is not None


def _anti_surge(d):
    """20 % of the compressed air back to the suction through a valve: 1250 kg/h compressed,
    750 and 250 kg/h to the users, 250 kg/h recycled."""
    k1 = d["steps"][0]
    k1["ports"][0] = {"id": "in", "direction": "in"}
    d["steps"].append(
        {
            "id": "M1",
            "block": "COMP",
            "class": "MixingSimple",
            "ports": [
                {"id": "feed", "direction": "in", "delegates": "in"},
                {"id": "recycle", "direction": "in"},
                {"id": "out", "direction": "out"},
            ],
        }
    )
    x1 = d["steps"][2]
    x1["ports"].append({"id": "c", "direction": "out"})
    x1["split"] = {"a": 0.6, "b": 0.2}
    d["steps"].append(
        {
            "id": "V2",
            "block": "DIST",
            "class": "RegulatingFlow",
            "ports": [{"id": "in", "direction": "in"}, {"id": "out", "direction": "out"}],
        }
    )
    d["streams"][0]["to"] = "M1.feed"
    d["streams"] += [
        {"id": "S0", "from": "M1.out", "to": "K1.in", "template": "air"},
        {"id": "S8", "from": "X1.c", "to": "V2.in", "template": "air"},
        {"id": "S9", "from": "V2.out", "to": "M1.recycle", "template": "air"},
    ]


def _with_recycle(ws: Workspace) -> None:
    _edit(ws, "process/flowsheet.yaml", _anti_surge)
    _edit(
        ws,
        "process/simulation.yaml",
        lambda d: d["specs"].update(
            V2={"outlet_pressure": {"value": 101.325, "provenance": "given"}}
        ),
    )


def test_recycle_is_torn(plant):
    _with_recycle(plant)
    found = _model(plant)
    assert found.model is not None, found.findings
    assert found.model["recycles"] == [{"stream": "S0", "guess": None}]
    info = [f for f in found.findings if f.rule.endswith("sim-recycle")]
    assert info[0].level == "info" and info[0].ids == ["S0"] and "chosen by" in info[0].message
    _edit(plant, "process/simulation.yaml", lambda d: d.update(tear_streams=["S9"]))
    assert _model(plant).model["recycles"][0]["stream"] == "S9"
    _edit(plant, "process/simulation.yaml", lambda d: d.update(tear_streams=["S4"]))
    refused = _errors(_model(plant), "sim-recycle")
    assert refused and "run between no two simulated units" in refused[0].message


def test_tear_streams_named_twice_are_refused(plant):
    _with_recycle(plant)
    _edit(plant, "process/simulation.yaml", lambda d: d.update(tear_streams=["S0", "S0"]))
    assert "names a stream twice" in _errors(_model(plant), "sim-recycle")[0].message


def test_fingerprint_without_a_loop_is_unchanged_by_recycles(plant):
    import hashlib

    from chemeascode.domains.process.simulation.translate import round_floats

    found = _model(plant)
    assert found.model["recycles"] == []
    old = {k: v for k, v in found.model.items() if k != "recycles"}  # the M1 model
    old = round_floats(old)  # ADR 0125: floats hash rounded to 12 significant digits
    m1 = hashlib.sha256(json.dumps(old, sort_keys=True).encode()).hexdigest()[:16]
    assert found.fingerprint == m1


def test_guesses_in_the_simulation_file(plant):
    _with_recycle(plant)
    _edit(
        plant,
        "process/simulation.yaml",
        lambda d: d.update(guesses={"S0": {"flow": {"value": 1300, "provenance": "assumed"}}}),
    )
    guess = _model(plant).model["recycles"][0]["guess"]
    assert guess == {"mass_flow_kg_s": pytest.approx(1300 / 3600)}


def test_column_spec_mixups(separation):
    def shortcut_with_stages(d):
        d["specs"]["C1"].update(unit="shortcut_column", stages=18)

    _edit(separation, "process/simulation.yaml", shortcut_with_stages)
    assert "rigorous column's spec" in _errors(_model(separation), "sim-spec")[0].message


def test_tear_guess_comes_from_the_flowsheet_and_leaves_the_fingerprint(plant):
    _with_recycle(plant)
    before = _model(plant).fingerprint

    def guess(d):
        s0 = next(s for s in d["streams"] if s["id"] == "S0")
        s0["state"] = {"design": {"flow": {"value": 1200, "provenance": "assumed"}}}

    _edit(plant, "process/flowsheet.yaml", guess)
    found = _model(plant)
    assert found.model["recycles"][0]["guess"] == {"mass_flow_kg_s": pytest.approx(1200 / 3600)}
    assert found.fingerprint == before


# -- fill and check ----------------------------------------------------------------------------


def test_fill_writes_what_streams_lack_and_check_is_then_clean(plant):
    text = (plant.root / "process/flowsheet.yaml").read_text(encoding="utf-8")
    process, _ = load_process(plant.root)
    result = run(plant, process, "design", write=True, solver=fake)
    assert result.written == 5 and not result.refused
    assert not [f for f in result.findings if f.level in ("error", "warning")]
    s2 = _state(plant, "S2")
    assert s2["temperature"]["value"] == 598.0 and s2["pressure"]["value"] == 800.0
    assert s2["temperature"]["provenance"] == "calculated"
    assert s2["temperature"]["source"] == (
        "cheme process simulate: DWSIM 9.0.5.0, Peng-Robinson (PR)"
    )
    assert s2["composition"]["values"] == AIR
    assert _state(plant, "S4")["flow"]["value"] == pytest.approx(700.0)
    assert _state(plant, "W1")["duty"]["value"] == 84.2
    assert _state(plant, "S1")["flow"]["provenance"] == "given"
    after = (plant.root / "process/flowsheet.yaml").read_text(encoding="utf-8")
    assert after.startswith(text.split("\n", 1)[0])  # the comments stay
    assert "# Regenerate the sheets" in after

    process, _ = load_process(plant.root)
    check = run(plant, process, "design", write=False, solver=fake)
    assert not [f for f in check.findings if f.level != "info" or "not-filled" in f.rule]


def test_a_simulated_composition_that_does_not_close_is_reported(plant):
    """core#130: DWSIM's shortcut column returns product fractions that miss 1 (hda-1: S22 sums
    to 1.0001708, the key held at its spec and the rest not re-closed). simulate passed them on
    unchecked, so the gap first showed in the DEXPI writer (pydexpi_composition_fractions,
    1e-6). Recorded as DWSIM returned them, with a warning naming the stream and the unit."""

    def unclosed(model, save=None):
        out = fake(model, save)
        out["streams"]["S4"]["mole_fractions"] = {"N2": 0.7812, "O2": 0.2096, "AR": 0.0093708}
        return out

    process, _ = load_process(plant.root)
    result = run(plant, process, "design", write=True, solver=unclosed)
    found = [f for f in result.findings if f.rule == "cheme.process-composition-sum"]
    assert [(f.level, f.ids) for f in found] == [("warning", ["S4", "X1"])], found
    assert "S4 (design): the mole fractions X1 returned sum to 1.00017" in found[0].message
    # the values are what the simulator returned, not normalised
    assert _state(plant, "S4")["composition"]["values"]["AR"] == 0.0093708
    record = json.loads((plant.root / "process/simulation-run.json").read_text(encoding="utf-8"))
    shown = next(s for s in record["cases"]["design"]["streams"] if s["id"] == "S4")
    assert sum(shown["values"]["composition"]["values"].values()) == pytest.approx(1.0001708)

    # an outlet without flow (a drain with nothing in it) is not checked
    def idle(model, save=None):
        out = unclosed(model, save)
        out["streams"]["S4"]["mass_flow_kg_s"] = 0.0
        return out

    process, _ = load_process(plant.root)
    assert not [
        f
        for f in run(plant, process, "design", write=True, solver=idle).findings
        if f.rule == "cheme.process-composition-sum"
    ]
    # a closed composition (the other streams, within 1e-6) gives no finding
    process, _ = load_process(plant.root)
    assert not [
        f
        for f in run(plant, process, "design", write=True, solver=fake).findings
        if f.rule == "cheme.process-composition-sum"
    ]


def test_an_outlet_without_flow_gets_no_composition(plant):
    """core#654: cumene-1's vapour outlets S28/S29 carry no flow at design, DWSIM returns
    all-zero (or no) fractions, and --fill wrote a composition of zeros that validate rejects
    (cheme.process-composition-sum). A composition of nothing is undefined: none is written, the
    flow 0 still is, an existing composition stays, and check is then clean."""

    def drained(model, save=None, **kw):
        out = fake(model, save, **kw)
        out["streams"]["S5"]["mass_flow_kg_s"] = 0.0
        out["streams"]["S5"]["mole_fractions"] = dict.fromkeys(AIR, 0.0)
        return out

    process, _ = load_process(plant.root)
    result = run(plant, process, "design", write=True, solver=drained)
    assert not [f for f in result.findings if f.level in ("error", "warning")]
    s5 = _state(plant, "S5")
    assert s5["flow"]["value"] == 0.0 and "composition" not in s5
    assert "composition" in _state(plant, "S4")
    record = json.loads((plant.root / "process/simulation-run.json").read_text(encoding="utf-8"))
    shown = next(s for s in record["cases"]["design"]["streams"] if s["id"] == "S5")
    assert shown["values"]["flow"]["value"] == 0.0 and "composition" not in shown["values"]
    process, _ = load_process(plant.root)
    check = run(plant, process, "design", write=False, solver=drained)
    assert not [f for f in check.findings if f.level != "info" or "not-filled" in f.rule]

    # fractions that sum to 0 without a zero flow are not written either
    def nothing(model, save=None, **kw):
        out = fake(model, save, **kw)
        out["streams"]["S5"]["mole_fractions"] = dict.fromkeys(AIR, 0.0)
        return out

    process, _ = load_process(plant.root)
    run(plant, process, "design", write=True, refresh=True, solver=nothing)
    assert "composition" not in _state(plant, "S5")


def test_an_outlet_without_flow_keeps_its_composition(plant):
    process, _ = load_process(plant.root)
    run(plant, process, "design", write=True, solver=fake)
    kept = _state(plant, "S5")["composition"]
    assert kept["values"] == AIR

    def drained(model, save=None, **kw):
        out = fake(model, save, **kw)
        out["streams"]["S5"]["mass_flow_kg_s"] = 0.0
        out["streams"]["S5"]["mole_fractions"] = dict.fromkeys(AIR, 0.0)
        return out

    process, _ = load_process(plant.root)
    run(plant, process, "design", write=True, refresh=True, solver=drained)
    assert _state(plant, "S5")["composition"] == kept
    assert _state(plant, "S5")["flow"]["value"] == 0.0


@pytest.mark.parametrize("entering", [True, False])
def test_duty_is_written_only_in_its_streams_direction(plant, entering):
    """E1 as a heater (either direction) with an energy stream W2: the stand-in solver gives it
    -81 kW, heat removed. Out of E1 to a cooling water return W2 carries 81
    kW; into E1 from a steam supply it would say 81 kW added, so nothing is written and a warning
    says so."""

    def heater_with_w2(d):
        terminal = {"id": "UTIL", "title": "Utility", "ports": [{"id": "w", "kind": "energy"}]}
        terminal["ports"][0]["direction"] = "out" if entering else "in"
        d["feeds" if entering else "products"].append(terminal)
        e1 = next(s for s in d["steps"] if s["id"] == "E1")
        e1["ports"].append({"id": "w", "direction": "in" if entering else "out", "kind": "energy"})
        ends = {"from": "UTIL.w", "to": "E1.w"} if entering else {"from": "E1.w", "to": "UTIL.w"}
        d["streams"].append({"id": "W2", "title": "Duty", "kind": "energy", **ends})

    _edit(plant, "process/flowsheet.yaml", heater_with_w2)
    _edit(plant, "process/simulation.yaml", lambda d: d["specs"]["E1"].update(unit="heater"))
    process, _ = load_process(plant.root)
    result = run(plant, process, "design", write=True, solver=fake)
    warned = [f for f in result.findings if f.rule == "cheme.process-sim-energy-direction"]
    if entering:
        assert [(f.level, f.ids) for f in warned] == [("warning", ["E1", "W2"])]
        assert "runs into E1, but the simulated duty is 81 kW out of it" in warned[0].message
        assert "duty" not in _state(plant, "W2")
    else:
        assert not warned
        assert _state(plant, "W2")["duty"]["value"] == 81.0
    assert _state(plant, "W1")["duty"]["value"] == 84.2  # into the compressor, as before


def test_wrong_sign_duty_of_an_earlier_simulate_is_reported(plant):
    """A flowsheet filled before the direction was checked holds W2 81 kW into E1, written by
    simulate and current by its fingerprint: simulate no longer rewrites it,
    so the warning says it is wrong, with --fill and --check; a given duty is left to its owner."""

    def heater_with_w2(d, duty):
        d["feeds"].append(
            {
                "id": "STEAM",
                "title": "Steam",
                "ports": [{"id": "w", "direction": "out", "kind": "energy"}],
            }
        )
        e1 = next(s for s in d["steps"] if s["id"] == "E1")
        e1["ports"].append({"id": "w", "direction": "in", "kind": "energy"})
        d["streams"].append(
            {
                "id": "W2",
                "title": "Duty",
                "kind": "energy",
                "from": "STEAM.w",
                "to": "E1.w",
                "state": {"design": {"duty": duty}},
            }
        )

    earlier = {
        "value": 81.0,
        "provenance": "calculated",
        "origin": "simulated",
        "source": "cheme process simulate: DWSIM 9.0.5.0, Peng-Robinson (PR)",
        "fingerprint": "912bf32d6b53ff40",
    }
    _edit(plant, "process/flowsheet.yaml", lambda d: heater_with_w2(d, earlier))
    _edit(plant, "process/simulation.yaml", lambda d: d["specs"]["E1"].update(unit="heater"))
    process, _ = load_process(plant.root)
    for write in (True, False):
        result = run(plant, process, "design", write=write, solver=fake)
        warned = [f for f in result.findings if f.rule == "cheme.process-sim-energy-direction"]
        assert len(warned) == 1
        assert "the duty W2 holds (81, written by an earlier simulate) is wrong" in (
            warned[0].message
        )
        assert warned[0].hint.startswith("delete state.design.duty of W2")

    shutil.rmtree(plant.root)
    shutil.copytree(EXAMPLES / "process-simulation", plant.root)
    given = {"value": 81.0, "provenance": "given", "source": "utility list"}
    _edit(plant, "process/flowsheet.yaml", lambda d: heater_with_w2(d, given))
    _edit(plant, "process/simulation.yaml", lambda d: d["specs"]["E1"].update(unit="heater"))
    process, _ = load_process(plant.root)
    result = run(plant, process, "design", write=True, solver=fake)
    warned = [f for f in result.findings if f.rule == "cheme.process-sim-energy-direction"]
    assert len(warned) == 1 and "is wrong" not in warned[0].message
    assert _state(plant, "W2")["duty"] == given


def _duty_of(kind: str, key: str, duty: float, entering: bool):
    """The duty _values writes for one unit of *kind* whose result *key* is *duty*, its energy
    stream Q1 running into it or out of it, and the rules it reports."""
    from types import SimpleNamespace

    from chemeascode.domains.process.simulation.run import _values

    process = SimpleNamespace(
        flowsheet=SimpleNamespace(
            units=SimpleNamespace(duty="kW"), streams=[SimpleNamespace(id="Q1", state={})]
        ),
        templates=dict,
    )
    model = SimpleNamespace(
        model={"units": [{"id": "U1", "type": kind}]},
        energies={"Q1": ("U1", key)},
        entering={"Q1"} if entering else set(),
        outlets=[],
        fingerprint="f",
    )
    added = []
    out = {"units": {"U1": {key: duty}}}
    values = _values(process, model, out, "design", "test", lambda *a, **k: added.append(a[1]))
    written = values.get(("Q1", "duty"))
    return (written.value if written else None), added


@pytest.mark.parametrize(
    "kind, key, duty, entering, written",
    [
        ("compressor", "duty_kW", 84.2, True, 84.2),  # power taken
        ("pump", "duty_kW", 3.0, True, 3.0),
        ("expander", "duty_kW", 40.0, False, 40.0),  # power produced
        ("expander", "duty_kW", 40.0, True, None),
        ("compressor", "cooling_kW", 30.0, False, 30.0),  # intercooling: a magnitude, out
        ("compressor", "cooling_kW", -30.0, False, 30.0),
        ("distillation_column", "reboiler_kW", 350.0, True, 350.0),
        ("distillation_column", "condenser_kW", 300.0, False, 300.0),
        ("cooler", "duty_kW", -81.0, False, 81.0),  # heat added, negative: removed
        ("cooler", "duty_kW", 5.0, False, None),  # a cooler that heats: refused
        ("heater", "duty_kW", 81.0, True, 81.0),
        ("flash", "duty_kW", -12.0, False, 12.0),
        ("conversion_reactor", "duty_kW", -50.0, True, None),
        ("component_separator", "duty_kW", 5.0, False, None),  # EnergyImb: sign unknown
    ],
)
def test_duty_sign_against_the_stream_direction(kind, key, duty, entering, written):
    """Every result key's sign as energy into the unit: written as a
    magnitude where it agrees with the stream's direction, refused with sim-energy-direction where
    not."""
    value, added = _duty_of(kind, key, duty, entering)
    assert value == written
    assert added == ([] if written is not None else ["sim-energy-direction"])


def test_check_reports_unfilled_stale_and_deviating_values(plant):
    process, _ = load_process(plant.root)
    found = run(plant, process, "design", write=False, solver=fake)
    assert {f.ids[0] for f in found.findings if f.rule.endswith("sim-not-filled")} == {
        "S2",
        "S3",
        "S4",
        "S5",
        "W1",
    }
    run(plant, process, "design", write=True, solver=fake)
    _edit(
        plant,
        "process/simulation.yaml",
        lambda d: d["specs"]["K1"]["efficiency"].update(value=0.7),
    )

    def assume(d):
        s4 = next(s for s in d["streams"] if s["id"] == "S4")
        s4["state"]["design"]["temperature"] = {"value": 320.0, "provenance": "assumed"}

    _edit(plant, "process/flowsheet.yaml", assume)
    process, _ = load_process(plant.root)
    check = run(plant, process, "design", write=False, solver=fake)
    stale = {f.ids[0] for f in check.findings if f.rule.endswith("sim-stale")}
    assert {"S2", "S3", "S4", "S5", "W1"} <= stale
    deviation = [f for f in check.findings if f.rule.endswith("sim-deviation")]
    assert len(deviation) == 1 and deviation[0].ids == ["S4"]
    assert "simulated 308.15 K, assumed 320.00 K" in deviation[0].message
    run(plant, process, "design", write=True, solver=fake)
    assert _state(plant, "S4")["temperature"] == {"value": 320.0, "provenance": "assumed"}


def test_no_convergence_writes_nothing(plant):
    process, _ = load_process(plant.root)
    before = (plant.root / "process/flowsheet.yaml").read_text(encoding="utf-8")
    result = run(
        plant,
        process,
        "design",
        write=True,
        solver=lambda m, s: fake(m, s, converged=False),
    )
    assert result.refused == ["design"]
    assert any(f.rule.endswith("sim-not-converged") for f in result.findings)
    assert (plant.root / "process/flowsheet.yaml").read_text(encoding="utf-8") == before


def test_missing_simulation_file_and_missing_dwsim(plant, monkeypatch):
    (plant.root / "process/simulation.yaml").rename(plant.root / "process/other.yaml")
    process, _ = load_process(plant.root)
    found = run(plant, process, "design", write=False, solver=fake)
    assert [f.rule for f in found.findings] == ["cheme.process-sim-missing"]
    (plant.root / "process/other.yaml").rename(plant.root / "process/simulation.yaml")

    monkeypatch.delenv("CHEME_DWSIM_COMMAND", raising=False)
    monkeypatch.delenv("CHEME_DWSIM_PATH", raising=False)
    monkeypatch.setattr(dwsim.shutil, "which", lambda name: None)
    found = run(plant, process, "design", write=False)
    errors = [f for f in found.findings if f.level == "error"]
    assert [f.rule for f in errors] == ["cheme.process-sim-unavailable"]
    assert "docker" in errors[0].message


def test_cli_exit_codes(plant, monkeypatch):
    from typer.testing import CliRunner

    from chemeascode.interfaces.cli import app

    monkeypatch.chdir(plant.root)
    monkeypatch.setattr(dwsim, "solve", fake)
    runner = CliRunner()
    assert runner.invoke(app, ["process", "simulate"]).exit_code == 2
    check = runner.invoke(app, ["process", "simulate", "--check"])
    assert check.exit_code == 0 and "sim-not-filled" in check.output
    filled = runner.invoke(app, ["process", "simulate", "--fill"])
    assert filled.exit_code == 0 and "written for 5 stream(s)" in filled.output
    assert "K1: 84.2 kW" in filled.output
    _edit(plant, "process/simulation.yaml", lambda d: d["specs"]["K1"].pop("efficiency"))
    refused = runner.invoke(app, ["process", "simulate", "--fill"])
    assert refused.exit_code == 1 and "sim-spec" in refused.output


def _errors(found, rule):
    return [f for f in found.findings if f.rule.endswith(rule) and f.level == "error"]


def test_splitter_fractions_follow_the_connected_ports(plant):
    def middle(d):
        x1 = d["steps"][2]
        x1["ports"].insert(2, {"id": "spare", "direction": "out"})
        x1["split"] = {"a": 0.3, "spare": 0.0}

    _edit(plant, "process/flowsheet.yaml", middle)
    x1 = next(u for u in _model(plant).model["units"] if u["id"] == "X1")
    assert x1["outlets"] == ["S4", "S5"] and x1["spec"]["fractions"] == [0.3, 0.7]
    _edit(plant, "process/flowsheet.yaml", lambda d: d["steps"][2].update(split={"spare": 0.2}))
    assert "unconnected" in _errors(_model(plant), "sim-spec")[0].message
    _edit(plant, "process/flowsheet.yaml", lambda d: d["steps"][2].update(split={"a": -0.1}))
    assert "negative" in _errors(_model(plant), "sim-spec")[0].message


def test_splitter_split_spec_takes_quantities_with_provenance(plant):
    """#294: a split fraction in simulation.yaml carries provenance and source; bare numbers
    still read."""
    given = {"value": 0.04, "provenance": "calculated", "source": "outer purge script"}
    _edit(plant, "process/simulation.yaml", lambda d: d["specs"].update(X1={"split": {"a": given}}))
    sim, _, found = load(plant.root)
    assert not found and sim.specs["X1"].split["a"].source == "outer purge script"
    x1 = next(u for u in _model(plant).model["units"] if u["id"] == "X1")
    assert x1["spec"]["fractions"] == [0.04, 0.96]

    percent = {**given, "value": 25, "unit": "%"}
    _edit(
        plant, "process/simulation.yaml", lambda d: d["specs"].update(X1={"split": {"a": percent}})
    )
    x1 = next(u for u in _model(plant).model["units"] if u["id"] == "X1")
    assert x1["spec"]["fractions"] == [0.25, 0.75]

    _edit(plant, "process/simulation.yaml", lambda d: d["specs"].update(X1={"split": {"a": 0.3}}))
    x1 = next(u for u in _model(plant).model["units"] if u["id"] == "X1")
    assert x1["spec"]["fractions"] == [0.3, 0.7]

    wrong = {**given, "unit": "kg/h"}
    _edit(plant, "process/simulation.yaml", lambda d: d["specs"].update(X1={"split": {"a": wrong}}))
    assert "unit kg/h" in _errors(_model(plant), "sim-spec")[0].message


def test_unit_shapes_energy_streams_and_cooler_duty(plant):
    def four(d):
        x1 = d["steps"][2]
        for k in ("c", "d"):
            x1["ports"].append({"id": k, "direction": "out"})
            d["products"][0]["ports"].append({"id": k, "direction": "in"})
            d["streams"].append({"id": f"S{k}", "from": f"X1.{k}", "to": f"HP.{k}"})

    _edit(plant, "process/flowsheet.yaml", four)
    shape = _errors(_model(plant), "sim-unmapped")
    assert shape and "2 to 3 out" in shape[0].message and shape[0].hint

    shutil.rmtree(plant.root)
    shutil.copytree(EXAMPLES / "process-simulation", plant.root)

    def power_to_cooler(d):
        d["steps"][1]["ports"].append({"id": "w", "direction": "in", "kind": "energy"})
        d["feeds"][1]["ports"].append({"id": "w2", "direction": "out", "kind": "energy"})
        d["steps"][2]["ports"].append({"id": "w", "direction": "in", "kind": "energy"})
        d["streams"].append({"id": "W2", "kind": "energy", "from": "POWER.w2", "to": "X1.w"})

    _edit(plant, "process/flowsheet.yaml", power_to_cooler)
    found = _model(plant)
    assert found.model is not None and "W2" not in found.energies
    assert [f.ids for f in found.findings if f.rule.endswith("sim-energy-ignored")] == [["W2"]]
    _edit(
        plant,
        "process/simulation.yaml",
        lambda d: d["specs"].update(
            E1={"duty": {"value": 80, "provenance": "assumed"}},
        ),
    )
    assert "adds heat" in _errors(_model(plant), "sim-spec")[0].message


def test_a_failed_save_keeps_the_results(plant, tmp_path):
    process, _ = load_process(plant.root)

    def unsaved(model, save):
        return {**fake(model, save), "save_error": "IOException: read-only"}

    result = run(plant, process, "design", write=True, save=tmp_path / "x.dwxmz", solver=unsaved)
    assert result.written == 5
    assert [f.rule for f in result.findings if f.level == "warning"] == [
        "cheme.process-sim-not-saved"
    ]


def test_docker_states(monkeypatch, tmp_path):
    monkeypatch.delenv("CHEME_DWSIM_COMMAND", raising=False)
    monkeypatch.delenv("CHEME_DWSIM_PATH", raising=False)
    monkeypatch.setattr(dwsim.shutil, "which", lambda name: "/usr/bin/docker")

    def answer(code, stderr=""):
        return lambda docker, *a: subprocess.CompletedProcess(a, code, "", stderr)

    monkeypatch.setattr(dwsim, "_docker", answer(1, "Cannot connect to the Docker daemon"))
    with pytest.raises(dwsim.DwsimUnavailable, match="daemon is not running"):
        dwsim._command(None)
    monkeypatch.setattr(dwsim, "_docker", answer(1, "No such image"))
    with pytest.raises(dwsim.DwsimUnavailable, match="no Docker image"):
        dwsim._command(None)
    monkeypatch.setattr(dwsim, "_docker", answer(0))
    command, target, _, name = dwsim._command(tmp_path / "out" / "f.dwxmz")
    assert command[-1] == dwsim.IMAGE and name in command and target == "/out/f.dwxmz"
    assert f"{dwsim.WORKER.resolve()}:/opt/cheme/dwsim_worker.py:ro" in command
    local = tmp_path / "local DWSIM"
    monkeypatch.setenv("CHEME_DWSIM_PATH", str(local))
    command, target, env, name = dwsim._command(Path("rel/f.dwxmz"))
    assert Path(target).is_absolute() and name is None
    assert env["LD_LIBRARY_PATH"].startswith(f"{local}:{local / 'ThermoCS'}")


def test_validate_reads_the_simulation_file(plant, monkeypatch):
    from typer.testing import CliRunner

    from chemeascode.interfaces.cli import app
    from chemeascode.project.validate import validate_workspace

    def rename(d):
        d["specs"]["K2"] = d["specs"].pop("K1")
        d["specs"]["COMP"] = {"unit": "compressor"}

    _edit(plant, "process/simulation.yaml", rename)
    found = [f for f in validate_workspace(plant).findings if "sim-" in f.rule]
    assert [(f.rule, f.ids, f.file) for f in found] == [
        ("cheme.process-sim-unknown-step", ["K2"], "process/simulation.yaml"),
        ("cheme.process-sim-unknown-step", ["COMP"], "process/simulation.yaml"),
    ]
    assert "refined into steps" in found[1].message
    assert found[0].line
    monkeypatch.chdir(plant.root)
    shown = CliRunner().invoke(app, ["schema", "process-simulation"])
    assert shown.exit_code == 0 and "property_package" in shown.output


# -- the worker --------------------------------------------------------------------------------


def test_worker_reports_failures_as_json_on_stdout():
    done = subprocess.run(
        [sys.executable, "-I", str(dwsim.WORKER)],
        input="{}",
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    result = json.loads(done.stdout.strip().splitlines()[-1])
    assert done.returncode == 1 and result["ok"] is False and "model" in result["error"]


def test_tear_acceleration_follows_a_slow_loop_torn_three_times():
    """One loop torn at three streams in series, 0.995 of the gap left per circuit (a small
    purge): each copy is fed by the tear before it, so the slow mode has complex eigenvalues.
    Plain substitution needs about 12,000 passes to 1e-9; the acceleration a handful."""
    from chemeascode.integrations import dwsim_worker as worker

    c = 0.995 ** (1 / 3)

    def g(x):
        return [c * x[2] + 1.0, c * x[0] + 1.0, c * x[1] + 1.0]

    x, xs, gs, passes = [0.0, 0.0, 0.0], [], [], 0
    while passes < 30:
        passes += 1
        gx = g(x)
        if max(abs(a - b) for a, b in zip(gx, x, strict=True)) < 1e-9:
            break
        xs, gs = [*xs, x][-worker.ANDERSON_DEPTH - 1 :], [*gs, gx][-worker.ANDERSON_DEPTH - 1 :]
        x = worker._anderson(xs, gs) if len(xs) > 1 else gx
    assert passes < 10
    assert x == pytest.approx([1 / (1 - c)] * 3, rel=1e-9)


def test_tear_iteration_falls_back_to_the_last_tears_after_a_failed_accelerated_pass(
    monkeypatch,
):
    """Two tears around one slow loop; the first accelerated pass fails a unit. The next pass
    starts from every copy set plainly to its tear of the last pass that solved."""
    from types import SimpleNamespace as NS

    from chemeascode.integrations import dwsim_worker as worker

    class Array:  # System.Array[Double](values)
        def __class_getitem__(cls, item):
            return list

    monkeypatch.setitem(sys.modules, "System", NS(Array=Array, Double=float))
    weights = [2.0, 28.0]

    class Stream:
        def __init__(self, flows):
            self.t, self.p, self.flows = 300.0, 1e5, list(flows)

        @property
        def Phases(self):  # DWSIM's names
            values = [
                NS(MassFlow=w, ConstantProperties=NS(Molar_Weight=mw))
                for w, mw in zip(self.flows, weights, strict=True)
            ]
            return [NS(Compounds=NS(Values=values))]

        def GetTemperature(self):
            return self.t

        def GetPressure(self):
            return self.p

        def SetTemperature(self, t):
            self.t = t

        def SetPressure(self, p):
            self.p = p

        def SetMassFlow(self, m):
            self.total = m

        def SetOverallComposition(self, x):
            mass = [a * mw for a, mw in zip(x, weights, strict=True)]
            self.flows = [self.total * m / sum(mass) for m in mass]

    a, b = Stream([0.0, 0.0]), Stream([0.0, 0.0])
    a_copy, b_copy = Stream([0.0, 0.0]), Stream([0.0, 0.0])
    seen = []

    class Automation:
        def CalculateFlowsheet4(self, sim):
            seen.append([*a_copy.flows, *b_copy.flows, a_copy.t, b_copy.t])
            # A from B's copy, B from A's copy: 0.990 of the gap left per circuit
            a.flows = [0.995 * f + 1.0 for f in b_copy.flows]
            b.flows = [0.995 * f + 2.0 for f in a_copy.flows]
            return ["unit failed"] if len(seen) == 3 else []

    flowsheet = worker._Flowsheet(Automation(), None, {"A": (a, a_copy), "B": (b, b_copy)})
    assert flowsheet.solve() == []
    # pass 3 was the first accelerated one and failed: pass 4 starts from pass 2's tears
    assert seen[3] == pytest.approx([2.99, 2.99, 2.995, 2.995, 300.0, 300.0])
    assert a.flows[0] == pytest.approx(2.99 / (1 - 0.995**2), rel=1e-6)
    assert len(seen) < 20


def test_tear_tolerance_is_absolute_for_small_streams_and_relative_for_large():
    from chemeascode.integrations import dwsim_worker as worker

    # temperature, pressure, then the compounds' mass flows (kg/s)
    assert worker._tolerance([300.0, 1e5, 0.001, 0.002]) == (1e-7, 1e-4, 1e-2)
    mass, _, _ = worker._tolerance([300.0, 1.47e7, 60.0, 25.0])
    assert mass == pytest.approx(85.0 * worker.TEAR_RELATIVE)
    assert worker._tear_errors([300.0, 1e5, 1.0, 2.0], [300.5, 1e5, 1.5, 1.5]) == (1.0, 0.5, 0.0)


@dwsim_tests
def test_dwsim_solves_the_example(plant, tmp_path):
    process, _ = load_process(plant.root)
    save = tmp_path / "out" / "example.dwxmz"
    result = run(plant, process, "design", write=True, save=save)
    assert not [f for f in result.findings if f.level in ("error", "warning")], result.findings
    assert save.is_file()
    t1, ratio, eta = 298.15, 800 / 101.325, 0.78
    ideal = t1 + t1 * (ratio ** (0.4 / 1.4) - 1) / eta
    assert _state(plant, "S2")["temperature"]["value"] == pytest.approx(ideal, abs=8.0)
    assert _state(plant, "S3")["temperature"]["value"] == pytest.approx(308.15, abs=0.01)
    assert _state(plant, "S3")["pressure"]["value"] == pytest.approx(780.0, rel=1e-6)
    flows = [_state(plant, s)["flow"]["value"] for s in ("S4", "S5")]
    assert flows == pytest.approx([700.0, 300.0], abs=0.01)
    # ideal-gas compressor power: m cp (T2 - T1), cp of air 1.005 kJ/kg/K
    power = 1000 / 3600 * 1.005 * (ideal - t1)
    assert _state(plant, "W1")["duty"]["value"] == pytest.approx(power, rel=0.05)
    # no recycle: one pass of the sequential solver
    entry = json.loads((plant.root / "process/simulation-run.json").read_text(encoding="utf-8"))[
        "cases"
    ]["design"]
    assert entry["iterations"] == 1 and entry["status"] == "converged"


# -- separations: flash, heat exchanger, shortcut column ---------------------------------------


@pytest.fixture
def separation(tmp_path):
    shutil.copytree(EXAMPLES / "process-separation", tmp_path / "sep")
    return Workspace(tmp_path / "sep")


def test_translate_the_separation_example(separation):
    found = _model(separation)
    assert not [f for f in found.findings if f.level == "error"], found.findings
    units = {u["id"]: u for u in found.model["units"]}
    assert {k: u["type"] for k, u in units.items()} == {
        "V1": "valve",
        "D1": "flash",
        "E1": "heat_exchanger",
        "C1": "shortcut_column",
    }
    assert units["D1"]["outlets"] == ["S3", "S4"] and units["D1"]["spec"] == {}
    assert units["E1"]["inlets"] == ["S4", "H1"] and units["E1"]["outlets"] == ["S5", "H2"]
    assert units["E1"]["spec"]["cold_outlet_temperature_K"] == pytest.approx(343.15)
    assert units["E1"]["spec"]["hot_pressure_drop_Pa"] == pytest.approx(30000.0)
    c1 = units["C1"]
    assert c1["outlets"] == ["S6", "S7"]
    assert c1["energies"] == {"reboiler": "Q1", "condenser": "Q2"}
    assert found.energies == {"Q1": ("C1", "reboiler_kW"), "Q2": ("C1", "condenser_kW")}
    assert c1["spec"]["condenser_pressure_Pa"] == pytest.approx(520000.0)
    assert c1["spec"]["light_key"] == "C3" and c1["spec"]["condenser"] == "total"


def test_outlet_roles_and_pairs_by_spec_or_refused(separation):
    def rename(d):
        d["steps"][1]["ports"][1]["id"] = "a"
        d["steps"][1]["ports"][2]["id"] = "b"
        for s in d["streams"]:
            s["from"] = {"D1.vapour": "D1.a", "D1.liquid": "D1.b"}.get(s["from"], s["from"])
        d["steps"][2]["ports"][2]["id"] = "out1"
        for s in d["streams"]:
            s["from"] = {"E1.cold_out": "E1.out1"}.get(s["from"], s["from"])

    _edit(separation, "process/flowsheet.yaml", rename)
    _edit(
        separation, "process/flowsheet.yaml", lambda d: d["steps"][1]["ports"][1].pop("delegates")
    )
    found = _model(separation)
    why = {f.ids[0]: f for f in _errors(found, "sim-spec")}
    assert "which outlet is vapor" in why["D1"].message and "outlets:" in why["D1"].hint
    assert "belongs to inlet cold_in" in why["E1"].message and "pairs:" in why["E1"].hint

    def say(d):
        d["specs"]["D1"] = {"outlets": {"a": "liquid", "b": "vapor"}}
        d["specs"]["E1"]["pairs"] = {"cold_in": "out1", "hot_in": "hot_out"}

    _edit(separation, "process/simulation.yaml", say)
    found = _model(separation)
    units = {u["id"]: u for u in found.model["units"]}
    assert units["D1"]["outlets"] == ["S4", "S3"]  # vapour first, as DWSIM connects them
    assert units["E1"]["outlets"] == ["S5", "H2"]


def test_column_specs_are_checked(separation):
    def spoil(d):
        c1 = d["specs"]["C1"]
        c1.pop("reflux_ratio")
        c1["heavy_key"] = "C3"

    _edit(separation, "process/simulation.yaml", spoil)
    messages = " | ".join(f.message for f in _errors(_model(separation), "sim-spec"))
    assert "reflux_ratio not given" in messages and "the same component" in messages
    _edit(
        separation,
        "process/simulation.yaml",
        lambda d: d["specs"]["C1"].update(reflux_ratio=3.0, heavy_key="NC4", light_key="XX"),
    )
    assert "XX is not a component" in _errors(_model(separation), "sim-spec")[0].message


def test_two_stream_exchanger_class_without_spec_unit(separation):
    assert _model(separation).model["units"][2]["type"] == "heat_exchanger"
    from chemeascode.domains.process.simulation.translate import unit_of

    assert unit_of("ExchangingThermalEnergy") == "heater"
    assert unit_of("ExchangingThermalEnergy", 2) == "heat_exchanger"
    assert unit_of("SeparatingByGravity") == "flash"
    assert unit_of("VacuumDistilling") == "shortcut_column"


@dwsim_tests
def test_dwsim_solves_a_recycle(plant):
    _with_recycle(plant)
    process, _ = load_process(plant.root)
    result = run(plant, process, "design", write=True)
    assert not [f for f in result.findings if f.level in ("error", "warning")], result.findings
    flow = {k: _state(plant, k)["flow"]["value"] for k in ("S0", "S4", "S5", "S8", "S9")}
    assert flow["S0"] == pytest.approx(1250.0, abs=0.5)
    assert (flow["S4"], flow["S5"]) == pytest.approx((750.0, 250.0), abs=0.5)
    assert flow["S9"] == pytest.approx(flow["S8"], abs=1e-6)
    # the recycle, let down to 1 atm, mixes with the feed: S0 slightly warmer than ambient
    assert 298.15 < _state(plant, "S0")["temperature"]["value"] < 310.0
    # the recycle took several passes (DWSIM's Recycle.IterationsTaken)
    entry = json.loads((plant.root / "process/simulation-run.json").read_text(encoding="utf-8"))[
        "cases"
    ]["design"]
    assert entry["iterations"] > 1
    process, _ = load_process(plant.root)
    check = run(plant, process, "design", write=False)
    assert not [f for f in check.findings if f.level != "info"], check.findings


def _two_recycles(ws: Workspace) -> None:
    """Two recycles with one small purge (core#57): the anti-surge loop takes 99.2 % of the
    cooled air back through V2 to M1, and a second loop 50 % of the instrument air (X2) back
    through V3 to M2 ahead of the compressor. 1000 kg/h leave as 0.6 % + 0.2 % of the
    compressed air, half of the 0.6 % through X2: 1000 / 0.005 = 200,000 kg/h compressed. Each
    pass of plain substitution (DWSIM's Recycle) closes only 0.5 % of the gap."""

    def edit(d):
        _anti_surge(d)
        d["steps"][2]["split"] = {"a": 0.006, "b": 0.002}
        d["steps"][2]["ports"][1].pop("delegates", None)
        d["steps"] += [
            {
                "id": "M2",
                "block": "COMP",
                "class": "MixingSimple",
                "ports": [
                    {"id": "in", "direction": "in"},
                    {"id": "recycle", "direction": "in"},
                    {"id": "out", "direction": "out"},
                ],
            },
            {
                "id": "X2",
                "block": "DIST",
                "class": "SplittingMaterial",
                "split": {"a": 0.5},
                "ports": [
                    {"id": "in", "direction": "in"},
                    {"id": "a", "direction": "out", "delegates": "a"},
                    {"id": "b", "direction": "out"},
                ],
            },
            {
                "id": "V3",
                "block": "DIST",
                "class": "RegulatingFlow",
                "ports": [{"id": "in", "direction": "in"}, {"id": "out", "direction": "out"}],
            },
        ]
        streams = {s["id"]: s for s in d["streams"]}
        streams["S0"]["to"] = "M2.in"
        streams["S4"]["to"] = "X2.in"
        d["streams"] += [
            {"id": "S10", "from": "M2.out", "to": "K1.in", "template": "air"},
            {"id": "S11", "from": "X2.b", "to": "V3.in", "template": "air"},
            {"id": "S12", "from": "V3.out", "to": "M2.recycle", "template": "air"},
            {"id": "S13", "from": "X2.a", "to": "HP.in", "template": "air"},
        ]

    def specs(d):
        let_down = {"outlet_pressure": {"value": 101.325, "provenance": "given"}}
        d["specs"].update(V2=let_down, V3=dict(let_down))
        d["tear_streams"] = ["S9", "S12"]

    _edit(ws, "process/flowsheet.yaml", edit)
    _edit(ws, "process/simulation.yaml", specs)


def test_two_recycles_are_torn_as_given(plant):
    _two_recycles(plant)
    found = _model(plant)
    assert found.model is not None, found.findings
    assert [r["stream"] for r in found.model["recycles"]] == ["S9", "S12"]


@dwsim_tests
def test_dwsim_converges_two_recycles_with_a_small_purge(plant):
    _two_recycles(plant)
    process, _ = load_process(plant.root)
    result = run(plant, process, "design", write=True)
    assert not [f for f in result.findings if f.level in ("error", "warning")], result.findings
    flow = {k: _state(plant, k)["flow"]["value"] for k in ("S10", "S8", "S9", "S11", "S12")}
    flow.update({k: _state(plant, k)["flow"]["value"] for k in ("S5", "S13")})
    # each copy within 1e-5 of its tear's flow (TEAR_RELATIVE), the products exact
    assert flow["S10"] == pytest.approx(200_000.0, rel=2e-5)
    assert flow["S9"] == pytest.approx(0.992 * flow["S10"], rel=2e-5)
    assert flow["S12"] == pytest.approx(0.003 * flow["S10"], rel=2e-5)
    assert flow["S5"] + flow["S13"] == pytest.approx(1000.0, rel=1e-4)
    entry = json.loads((plant.root / "process/simulation-run.json").read_text(encoding="utf-8"))[
        "cases"
    ]["design"]
    # plain substitution would need thousands of passes (0.995 per pass)
    assert entry["status"] == "converged" and 1 < entry["iterations"] < 100


@dwsim_tests
def test_dwsim_expander_by_pressure_drop_and_outlet_pressure(plant):
    """K1 run backwards as an expander: 8 bar(a) air let down to 3 bar(a) does work and cools."""

    def as_expander(d):
        d["streams"][0]["state"]["design"]["pressure"]["value"] = 800

    _edit(plant, "process/flowsheet.yaml", as_expander)
    for spec in (
        {"pressure_drop": {"value": 5, "unit": "bar", "provenance": "assumed"}},
        {"outlet_pressure": {"value": 300, "provenance": "assumed"}},
    ):
        _edit(
            plant,
            "process/simulation.yaml",
            lambda d, spec=spec: d["specs"].update(
                K1={
                    "unit": "expander",
                    "efficiency": {"value": 0.8, "provenance": "assumed"},
                    **spec,
                }
            ),
        )
        process, _ = load_process(plant.root)
        result = run(plant, process, "design", write=False)
        assert not [f for f in result.findings if f.level == "error"], result.findings
        found = _model(plant)
        out = dwsim.solve(found.model)
        assert out["converged"], out["messages"]
        assert out["streams"]["S2"]["pressure_Pa"] == pytest.approx(300000.0)
        assert out["streams"]["S2"]["temperature_K"] < 298.15 - 50
        assert out["units"]["K1"]["duty_kW"] > 0


@dwsim_tests
def test_dwsim_solves_the_separation_example(separation):
    process, _ = load_process(separation.root)
    result = run(separation, process, "design", write=True)
    # core#130: DWSIM's shortcut column holds the key specs of its distillate (S6) and bottoms
    # (S7) without re-closing the other fractions, and simulate says so; nothing else warns
    warned = [f for f in result.findings if f.level in ("error", "warning")]
    assert sorted((f.rule, f.ids) for f in warned) == [
        ("cheme.process-composition-sum", ["S6", "C1"]),
        ("cheme.process-composition-sum", ["S7", "C1"]),
    ], result.findings
    s = {k: _state(separation, k) for k in ("S2", "S3", "S4", "S5", "S6", "S7", "H2")}
    flow = {k: v["flow"]["value"] for k, v in s.items()}
    # mass balances: flash, column; the exchanger keeps both flows
    assert flow["S3"] + flow["S4"] == pytest.approx(3600.0, abs=0.5)
    assert flow["S6"] + flow["S7"] == pytest.approx(flow["S4"], abs=0.5)
    assert flow["S5"] == pytest.approx(flow["S4"], abs=0.01)
    # the valve cools the feed (Joule-Thomson and flash), the flash is adiabatic at 6 bar(a)
    assert s["S2"]["pressure"]["value"] == pytest.approx(6.0)
    assert s["S2"]["temperature"]["value"] < 45.0
    assert s["S3"]["temperature"]["value"] == pytest.approx(s["S2"]["temperature"]["value"])
    assert s["S3"]["composition"]["values"]["C3"] > s["S4"]["composition"]["values"]["C3"]
    # the exchanger meets its spec and cools the pentane
    assert s["S5"]["temperature"]["value"] == pytest.approx(70.0, abs=0.01)
    assert s["S5"]["pressure"]["value"] == pytest.approx(5.7)
    assert s["H2"]["temperature"]["value"] < 150.0
    # the column meets its key specs; the distillate boils near propane's 5.2 bar(a) point
    assert s["S7"]["composition"]["values"]["C3"] == pytest.approx(0.01, abs=1e-4)
    assert s["S6"]["composition"]["values"]["NC4"] == pytest.approx(0.02, abs=1e-4)
    assert 0.0 < s["S6"]["temperature"]["value"] < 8.0
    assert _state(separation, "Q1")["duty"]["value"] > 0
    assert _state(separation, "Q2")["duty"]["value"] > 0
    assert any("minimum reflux ratio" in line for line in result.lines)


def _shortcut_distillate(torn: bool, condenser: str, heavy: float) -> dict:
    """A worker model: benzene off ethylbenzene in a shortcut column with a *condenser* (partial
    or total) at 4.5 bar(a), the mole fraction *heavy* of ethylbenzene in the distillate D. D is
    mixed with cold benzene C into M; *torn*: it is split first and half of it goes back to the
    column's feed, D being the tear. SAT is D's composition given as saturated vapour (partial)
    or saturated liquid (total)."""

    def feed(sid, mass, benzene, **state):
        fractions = {"BZ": benzene, "EB": 1.0 - benzene}
        state = {"pressure_Pa": 4.7e5, **state, "mass_flow_kg_s": mass}
        return {"id": sid, "kind": "material", "feed": state | {"mole_fractions": fractions}}

    def unit(uid, kind, inlets, outlets, **spec):
        duties = {"reboiler": None, "condenser": None} if kind == "shortcut_column" else {}
        ports = {"inlets": inlets, "outlets": outlets}
        return {"id": uid, "type": kind, **ports, "energies": duties, "spec": spec}

    saturated = 1.0 if condenser == "partial" else 0.0
    feeds = [
        feed("F", 10.0, 0.6, temperature_K=400.0),
        feed("C", 5.0, 1.0, temperature_K=300.0),
        feed("SAT", 1.0, 1.0 - heavy, vapor_fraction=saturated, pressure_Pa=4.5e5),
    ]
    column = unit(
        "COL",
        "shortcut_column",
        ["FC" if torn else "F"],
        ["D", "W"],
        light_key="BZ",
        heavy_key="EB",
        light_key_in_bottoms=0.001,
        heavy_key_in_distillate=heavy,
        reflux_ratio=2.0,
        condenser_pressure_Pa=4.5e5,
        reboiler_pressure_Pa=4.7e5,
        condenser=condenser,
    )
    units = [column, unit("M1", "mixer", ["DP" if torn else "D", "C"], ["M"])]
    if torn:
        units += [
            unit("SP", "splitter", ["D"], ["DP", "DR"], fractions=[0.5, 0.5]),
            unit("M0", "mixer", ["F", "DR"], ["FC"]),
        ]
    ids = ["D", "W", "M"] + (["DP", "DR", "FC"] if torn else [])
    return {
        "compounds": [{"id": "BZ", "cas": "71-43-2"}, {"id": "EB", "cas": "100-41-4"}],
        "property_package": "Peng-Robinson (PR)",
        "streams": feeds + [{"id": i, "kind": "material", "feed": None} for i in ids],
        "units": units,
        "recycles": [{"stream": "D"}] if torn else [],
    }


def _check_shortcut_distillate(torn: bool, condenser: str, heavy: float) -> None:
    """D is saturated (vapour for a partial condenser, liquid for a total one), and the mixer
    after it and the column's duties take that phase's enthalpy."""
    result = dwsim.solve(_shortcut_distillate(torn, condenser, heavy), details=True)
    assert result["converged"], result["messages"]
    s = result["streams"]
    hot = "DP" if torn else "D"
    # the outlet of an adiabatic mixer lies between its inlets
    assert s["C"]["temperature_K"] < s["M"]["temperature_K"] < s[hot]["temperature_K"]
    fraction = 1.0 if condenser == "partial" else 0.0
    # DWSIM gives a stream without vapour no vapour fraction
    assert (s["D"]["vapor_fraction"] or 0.0) == pytest.approx(fraction, abs=1e-9)
    saturated = s["SAT"]["molar_enthalpy_kJ_kmol"]
    for sid in {"D", hot}:
        assert s[sid]["molar_enthalpy_kJ_kmol"] == pytest.approx(saturated, abs=20.0)
        assert s[sid]["temperature_K"] == pytest.approx(s["SAT"]["temperature_K"], abs=0.05)

    def heat(*ids):  # kW
        return sum(
            s[i]["mass_flow_kg_s"] / s[i]["molar_mass_kg_kmol"] * s[i]["molar_enthalpy_kJ_kmol"]
            for i in ids
        )

    assert heat("M") == pytest.approx(heat(hot, "C"), abs=5.0)
    # the column's duties close its balance with the distillate in that phase
    column = result["units"]["COL"]
    net = column["reboiler_kW"] - column["condenser_kW"]
    assert net == pytest.approx(heat("D", "W") - heat("FC" if torn else "F"), abs=5.0)


@dwsim_tests
@pytest.mark.parametrize("torn", [False, True])
def test_dwsim_partial_condenser_distillate_is_vapour(torn):
    """A partial condenser's distillate leaves as vapour at its dew point. DWSIM 9.0.5 gave
    it the bubble temperature and flashed it by temperature and pressure: liquid, which the
    mixer after it, the recycle and the column's reboiler duty then carried (core#596)."""
    _check_shortcut_distillate(torn, "partial", 0.02)


@dwsim_tests
@pytest.mark.parametrize(("torn", "heavy"), [(False, 1e-3), (True, 1e-3), (False, 1e-5)])
def test_dwsim_total_condenser_distillate_is_liquid(torn, heavy):
    """A total condenser's distillate leaves as liquid at its bubble point, where a mixture has
    no vapour at equilibrium. DWSIM 9.0.5 flashed it by temperature and pressure; with the dew
    point only 0.1 K (0.1 mol% ethylbenzene) or 1 mK (10 ppm) higher, that flash's numerical
    error gave 12 % and 100 % vapour, and the mixer after it came out too hot (core#573)."""
    _check_shortcut_distillate(torn, "total", heavy)


def _shortcut_bottoms(torn: bool, light: float) -> dict:
    """A worker model: benzene off toluene in a shortcut column with a total condenser, the mole
    fraction *light* of benzene in the bottoms W at 1.05 bar(a). W is mixed with cold toluene C
    into M; *torn*: it is split first and half of it goes back to the column's feed, W being the
    tear. SAT is W's composition given as saturated liquid."""

    def feed(sid, mass, benzene, **state):
        fractions = {"BZ": benzene, "TOL": 1.0 - benzene}
        state |= {"pressure_Pa": 1.05e5, "mass_flow_kg_s": mass, "mole_fractions": fractions}
        return {"id": sid, "kind": "material", "feed": state}

    def unit(uid, kind, inlets, outlets, **spec):
        duties = {"reboiler": None, "condenser": None} if kind == "shortcut_column" else {}
        ports = {"inlets": inlets, "outlets": outlets}
        return {"id": uid, "type": kind, **ports, "energies": duties, "spec": spec}

    feeds = [
        feed("F", 10.0, 0.6, temperature_K=360.0),
        feed("C", 5.0, 0.0, temperature_K=280.0),
        feed("SAT", 1.0, light, vapor_fraction=0.0),
    ]
    column = unit(
        "COL",
        "shortcut_column",
        ["FC" if torn else "F"],
        ["D", "W"],
        light_key="BZ",
        heavy_key="TOL",
        light_key_in_bottoms=light,
        heavy_key_in_distillate=0.01,
        reflux_ratio=8.0,
        condenser_pressure_Pa=1.01e5,
        reboiler_pressure_Pa=1.05e5,
        condenser="total",
    )
    units = [column, unit("M1", "mixer", ["WP" if torn else "W", "C"], ["M"])]
    if torn:
        units += [
            unit("SP", "splitter", ["W"], ["WP", "WR"], fractions=[0.5, 0.5]),
            unit("M0", "mixer", ["F", "WR"], ["FC"]),
        ]
    ids = ["D", "W", "M"] + (["WP", "WR", "FC"] if torn else [])
    return {
        "compounds": [{"id": "BZ", "cas": "71-43-2"}, {"id": "TOL", "cas": "108-88-3"}],
        "property_package": "Peng-Robinson (PR)",
        "streams": feeds + [{"id": i, "kind": "material", "feed": None} for i in ids],
        "units": units,
        "recycles": [{"stream": "W"}] if torn else [],
    }


@dwsim_tests
@pytest.mark.parametrize(("torn", "light"), [(False, 1e-3), (True, 1e-3), (False, 1e-4)])
def test_dwsim_shortcut_bottoms_are_liquid(torn, light):
    """A shortcut column's bottoms leave as liquid at their bubble point. DWSIM 9.0.5 flashed
    them by temperature and pressure, and that flash's numerical error gave 4.7 % vapour with
    0.1 mol% benzene in toluene and 100 % with 0.01 mol%, which the reboiler duty and the mixer
    after the column then carried (core#609)."""
    result = dwsim.solve(_shortcut_bottoms(torn, light))
    assert result["converged"], result["messages"]
    s = result["streams"]
    hot = "WP" if torn else "W"
    # DWSIM gives a stream without vapour no vapour fraction
    assert (s["W"]["vapor_fraction"] or 0.0) == pytest.approx(0.0, abs=1e-9)
    liquid = s["SAT"]["mass_enthalpy_kJ_kg"]
    for sid in {"W", hot}:
        assert s[sid]["mass_enthalpy_kJ_kg"] == pytest.approx(liquid, abs=0.5)
        assert s[sid]["temperature_K"] == pytest.approx(s["SAT"]["temperature_K"], abs=0.05)

    def heat(*ids):  # kW
        return sum(s[i]["mass_flow_kg_s"] * s[i]["mass_enthalpy_kJ_kg"] for i in ids)

    # the mixer and the column's duties, both with the bottoms as liquid
    mixed = s[hot]["mass_flow_kg_s"] * liquid + heat("C")
    assert heat("M") == pytest.approx(mixed, abs=5.0)
    column = result["units"]["COL"]
    net = column["reboiler_kW"] - column["condenser_kW"]
    products = heat("D") + s["W"]["mass_flow_kg_s"] * liquid
    assert net == pytest.approx(products - heat("FC" if torn else "F"), abs=5.0)


def _rigorous(d):
    d["specs"]["C1"] = {
        "stages": 18,
        "feed_stage": 9,
        "condenser_pressure": {"value": 5.2, "provenance": "assumed"},
        "reboiler_pressure": {"value": 5.5, "provenance": "assumed"},
        "condenser_spec": {"reflux_ratio": 3.5},
        "reboiler_spec": {"mole_fraction": {"C3": 0.01}},
    }


def test_rigorous_column_translation(separation):
    _edit(separation, "process/simulation.yaml", _rigorous)
    c1 = next(u for u in _model(separation).model["units"] if u["id"] == "C1")
    assert c1["type"] == "distillation_column"
    assert c1["spec"]["feed_stages"] == [9] and c1["spec"]["stages"] == 18
    assert c1["spec"]["condenser_spec"] == {
        "type": "Stream_Ratio",
        "value": 3.5,
        "unit": "",
        "component": None,
    }
    assert c1["spec"]["reboiler_spec"] == {
        "type": "Component_Fraction",
        "value": 0.01,
        "unit": "M",
        "component": "C3",
    }

    def spoil(d):
        c = d["specs"]["C1"]
        c["feed_stage"] = 18
        c["reboiler_spec"] = {"reflux_ratio": 2.0}
        c["condenser_spec"] = {"flow": {"value": 900, "provenance": "assumed"}, "reflux_ratio": 2}

    _edit(separation, "process/simulation.yaml", spoil)
    messages = " | ".join(f.message for f in _errors(_model(separation), "sim-spec"))
    assert "feed stage of in is not between 2 and 17" in messages
    assert "reflux_ratio is a condenser spec" in messages
    assert "condenser_spec: give exactly one" in messages


@dwsim_tests
def test_dwsim_solves_a_rigorous_column(separation):
    _edit(separation, "process/simulation.yaml", _rigorous)
    process, _ = load_process(separation.root)
    result = run(separation, process, "design", write=True)
    assert not [f for f in result.findings if f.level in ("error", "warning")], result.findings
    s6, s7, s4 = (_state(separation, k) for k in ("S6", "S7", "S4"))
    assert s7["composition"]["values"]["C3"] == pytest.approx(0.01, abs=1e-5)
    assert s6["composition"]["values"]["C3"] > 0.9
    assert s6["flow"]["value"] + s7["flow"]["value"] == pytest.approx(s4["flow"]["value"], abs=0.5)
    assert s6["pressure"]["value"] == pytest.approx(5.2) and s7["pressure"][
        "value"
    ] == pytest.approx(5.5)
    assert any("reflux ratio 3.5" in line for line in result.lines)


# -- partial simulation, energy directions, component separator, multi-stream exchanger -------


def test_exclude_simulates_the_rest(plant):
    _edit(plant, "process/simulation.yaml", lambda d: d.update(exclude=["DIST"]))
    found = _model(plant)
    assert [u["id"] for u in found.model["units"]] == ["K1", "E1"]
    assert found.outlets == ["S2", "S3"]
    _edit(plant, "process/simulation.yaml", lambda d: d.update(exclude=["K1"]))
    found = _model(plant)
    assert any(f.ids == ["S2"] and f.rule.endswith("sim-feed-incomplete") for f in found.findings)


def test_second_service_energy_is_ignored(plant):
    def cooling_water(d):
        d["steps"][0]["ports"].append({"id": "cw", "direction": "out", "kind": "energy"})
        d["products"].append(
            {"id": "CW", "ports": [{"id": "q", "direction": "in", "kind": "energy"}]}
        )
        d["streams"].append({"id": "Q9", "kind": "energy", "from": "K1.cw", "to": "CW.q"})

    _edit(plant, "process/flowsheet.yaml", cooling_water)
    found = _model(plant)
    assert found.model is not None and found.energies == {"W1": ("K1", "duty_kW")}
    ignored = [f for f in found.findings if f.rule.endswith("sim-energy-ignored")]
    assert ignored[0].ids == ["Q9"] and "runs out of the unit" in ignored[0].message


def _second_supply(utility: str):
    """The separation example's column C1 with a second energy stream W9 into it (a reflux
    pump's or vacuum system's power) from a utility terminal of kind *utility*."""

    def edit(d):
        d["feeds"].append(
            {
                "id": "UTIL",
                "category": "utility",
                "utility": {"kind": utility},
                "ports": [{"id": "w", "direction": "out", "kind": "energy"}],
            }
        )
        c1 = next(s for s in d["steps"] if s["id"] == "C1")
        c1["ports"].append({"id": "aux", "direction": "in", "kind": "energy"})
        d["streams"].append({"id": "W9", "kind": "energy", "from": "UTIL.w", "to": "C1.aux"})

    return edit


def test_column_power_beside_its_reboiler_is_left_out(separation):
    """core#556, ADR 0124: a column's electricity stream beside its reboiler steam is not a
    second reboiler duty; it is left out of the simulation with an info, not refused."""
    _edit(separation, "process/flowsheet.yaml", _second_supply("electricity"))
    found = _model(separation)
    assert not [f for f in found.findings if f.level == "error"], found.findings
    c1 = next(u for u in found.model["units"] if u["id"] == "C1")
    assert c1["energies"] == {"reboiler": "Q1", "condenser": "Q2"}
    assert "W9" not in found.energies
    ignored = [f for f in found.findings if f.rule.endswith("sim-energy-ignored")]
    assert [(f.level, f.ids) for f in ignored] == [("info", ["W9"])]
    assert "electricity, not a reboiler duty" in ignored[0].message and ignored[0].hint


def test_column_second_heat_stream_is_still_refused(separation):
    _edit(separation, "process/flowsheet.yaml", _second_supply("steam"))
    refused = _errors(_model(separation), "sim-unmapped")
    assert len(refused) == 1 and "more than one reboiler energy stream (Q1, W9)" in (
        refused[0].message
    )
    assert "its own step" in refused[0].hint and "electricity" in refused[0].hint


def test_column_electric_reboiler_stays_its_reboiler(separation):
    """A column whose one reboiler stream is electricity (an electric reboiler) maps it as the
    reboiler, as before."""

    def electric(d):
        steam = next(f for f in d["feeds"] if f["id"] == "STEAM")
        steam.update(category="utility", utility={"kind": "electricity"})

    _edit(separation, "process/flowsheet.yaml", electric)
    found = _model(separation)
    assert not [f for f in found.findings if f.level == "error"], found.findings
    c1 = next(u for u in found.model["units"] if u["id"] == "C1")
    assert c1["energies"] == {"reboiler": "Q1", "condenser": "Q2"}
    assert not [f for f in found.findings if f.rule.endswith("sim-energy-ignored")]


def test_heater_power_is_left_out_and_its_given_duty_kept(plant):
    """E1 as a heater with a cooling water stream W2 out and trace-heating power W3 in, its duty
    given: --fill writes W2's duty and leaves W3's alone (ADR 0124)."""
    given = {"value": 5.0, "provenance": "given", "source": "utility list"}

    def heater(d):
        d["feeds"].append(
            {
                "id": "GRID",
                "category": "utility",
                "utility": {"kind": "electricity"},
                "ports": [{"id": "w", "direction": "out", "kind": "energy"}],
            }
        )
        d["products"].append(
            {"id": "CW", "ports": [{"id": "q", "direction": "in", "kind": "energy"}]}
        )
        e1 = next(s for s in d["steps"] if s["id"] == "E1")
        e1["ports"] += [
            {"id": "q", "direction": "out", "kind": "energy"},
            {"id": "w", "direction": "in", "kind": "energy"},
        ]
        d["streams"] += [
            {"id": "W2", "kind": "energy", "from": "E1.q", "to": "CW.q"},
            {
                "id": "W3",
                "kind": "energy",
                "from": "GRID.w",
                "to": "E1.w",
                "state": {"design": {"duty": given}},
            },
        ]

    _edit(plant, "process/flowsheet.yaml", heater)
    _edit(plant, "process/simulation.yaml", lambda d: d["specs"]["E1"].update(unit="heater"))
    found = _model(plant)
    e1 = next(u for u in found.model["units"] if u["id"] == "E1")
    assert e1["energies"] == {"energy": "W2"} and "W3" not in found.energies
    process, _ = load_process(plant.root)
    result = run(plant, process, "design", write=True, solver=fake)
    assert not [f for f in result.findings if f.level == "error"], result.findings
    assert any(f.ids == ["W3"] and f.rule.endswith("sim-energy-ignored") for f in result.findings)
    assert _state(plant, "W2")["duty"]["value"] == 81.0
    assert _state(plant, "W3")["duty"] == given


COLD_BOX = {
    "plant.yaml": """\
name: cold-box
stage: concept
sheets: []
""",
    "process/materials.yaml": """\
schema: cheme/process/v1
kind: materials
components:
  - {id: N2, name: Nitrogen, cas: 7727-37-9, molar_mass: 28.014}
  - {id: O2, name: Oxygen, cas: 7782-44-7, molar_mass: 31.998}
  - {id: AR, name: Argon, cas: 7440-37-1, molar_mass: 39.948}
  - {id: H2O, name: Water, cas: 7732-18-5, molar_mass: 18.015}
templates:
  - {id: air, components: [N2, O2, AR, H2O]}
""",
    "process/flowsheet.yaml": """\
# Wet air dried, then cooled against waste nitrogen and gaseous oxygen
schema: cheme/process/v1
kind: flowsheet
units: {pressure: kPa(a), temperature: K, flow: kg/h, duty: kW, enthalpy: kJ/kmol}
feeds:
  - {id: AIR, ports: [{id: out, direction: out}]}
  - {id: WN2, ports: [{id: out, direction: out}]}
  - {id: GOX, ports: [{id: out, direction: out}]}
products:
  - id: P
    ports:
      - {id: air, direction: in}
      - {id: water, direction: in}
      - {id: wn2, direction: in}
      - {id: gox, direction: in}
blocks:
  - id: A1
    class: Adsorbing
    ports: [{id: in, direction: in}, {id: dry, direction: out}, {id: water, direction: out}]
  - id: E1
    class: ExchangingThermalEnergy
    ports:
      - {id: air_in, direction: in}
      - {id: wn2_in, direction: in}
      - {id: gox_in, direction: in}
      - {id: air_out, direction: out}
      - {id: wn2_out, direction: out}
      - {id: gox_out, direction: out}
streams:
  - id: S1
    from: AIR.out
    to: A1.in
    template: air
    state:
      design:
        pressure: {value: 600, provenance: given}
        temperature: {value: 300, provenance: given}
        flow: {value: 1000, provenance: given}
        composition:
          basis: mole_fraction
          values: {N2: 0.776, O2: 0.208, AR: 0.0093, H2O: 0.0067}
          provenance: given
  - id: S2
    from: A1.dry
    to: E1.air_in
    template: air
  - id: S3
    from: A1.water
    to: P.water
    template: air
  - id: S4
    from: E1.air_out
    to: P.air
    template: air
  - id: W1
    from: WN2.out
    to: E1.wn2_in
    template: air
    state:
      design:
        pressure: {value: 130, provenance: given}
        temperature: {value: 160, provenance: given}
        flow: {value: 700, provenance: given}
        composition: {basis: mole_fraction, values: {N2: 1.0}, provenance: given}
  - id: W2
    from: E1.wn2_out
    to: P.wn2
    template: air
  - id: G1
    from: GOX.out
    to: E1.gox_in
    template: air
    state:
      design:
        pressure: {value: 150, provenance: given}
        temperature: {value: 160, provenance: given}
        flow: {value: 250, provenance: given}
        composition: {basis: mole_fraction, values: {O2: 1.0}, provenance: given}
  - id: G2
    from: E1.gox_out
    to: P.gox
    template: air
""",
    "process/simulation.yaml": """\
schema: cheme/simulation/v1
kind: simulation
specs:
  A1:
    recoveries: {H2O: 1.0}
    recovery_outlet: water
    basis_source: test fixture (a full drying split, not data)
    operating_basis: TSA at the inlet conditions
  E1:
    outlet_temperatures:
      air_in: {value: 200, provenance: assumed}
      wn2_in: {value: 290, provenance: assumed}
    pressure_drops:
      air_in: {value: 10, unit: kPa, provenance: assumed}
""",
}


@pytest.fixture
def cold_box(tmp_path):
    root = tmp_path / "cold-box"
    for name, text in COLD_BOX.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return Workspace(root)


def test_component_separator_and_multi_stream_exchanger_translation(cold_box):
    found = _model(cold_box)
    assert not [f for f in found.findings if f.level == "error"], found.findings
    a1, e1 = found.model["units"]
    assert (a1["type"], a1["outlets"], a1["spec"]) == (
        "component_separator",
        ["S2", "S3"],
        {"recoveries": {"H2O": 1.0}, "recovery_outlet": 1},
    )
    assert e1["type"] == "multi_stream_exchanger"
    assert e1["inlets"] == ["S2", "W1", "G1"] and e1["outlets"] == ["S4", "W2", "G2"]
    assert [s["outlet_temperature_K"] for s in e1["spec"]["sides"]] == [200.0, 290.0, None]
    assert e1["spec"]["sides"][0]["pressure_drop_Pa"] == pytest.approx(10000.0)

    _edit(
        cold_box, "process/simulation.yaml", lambda d: d["specs"]["E1"].pop("outlet_temperatures")
    )
    assert "at most one stream" in _errors(_model(cold_box), "sim-spec")[0].message


def test_specified_split_keeps_its_basis_apart_from_predictive_units(cold_box):
    from chemeascode.domains.process.simulation import record

    found = _model(cold_box)
    assert not [f for f in found.findings if f.level in ("error", "warning")], found.findings
    assert found.bases["A1"] == {
        "basis": "specified",
        "source": "test fixture (a full drying split, not data)",
        "operating_basis": "TSA at the inlet conditions",
    }
    assert found.bases["E1"] == {"basis": "predictive"}
    rows = {
        r["id"]: r for r in record.unit_rows(found.model, {"A1": {}}, True, [], [], {}, found.bases)
    }
    assert rows["A1"]["basis"] == "specified" and rows["A1"]["note"] == record.SPECIFIED_NOTE
    assert rows["A1"]["basis_source"].startswith("test fixture")
    assert rows["E1"]["basis"] == "predictive" and "note" not in rows["E1"]
    # the basis is not part of the model: its fingerprint stays
    fingerprint = found.fingerprint

    def unsourced(d):
        d["specs"]["A1"].pop("basis_source")
        d["specs"]["A1"].pop("operating_basis")

    _edit(cold_box, "process/simulation.yaml", unsourced)
    found = _model(cold_box)
    assert found.fingerprint == fingerprint
    warned = [f for f in found.findings if f.rule == "cheme.process-sim-specified-unsourced"]
    assert len(warned) == 1 and warned[0].level == "warning" and warned[0].line
    assert found.model is not None  # a warning, the model is still made

    _edit(
        cold_box, "process/simulation.yaml", lambda d: d["specs"]["A1"].update(basis="predictive")
    )
    errors = _errors(_model(cold_box), "sim-spec")
    assert "basis predictive, but a component_separator is specified" in errors[0].message
    _edit(cold_box, "process/simulation.yaml", lambda d: d["specs"]["A1"].update(basis="specified"))
    assert _model(cold_box).model is not None


@dwsim_tests
def test_dwsim_solves_the_cold_box(cold_box):
    process, _ = load_process(cold_box.root)
    result = run(cold_box, process, "design", write=True)
    assert not [f for f in result.findings if f.level in ("error", "warning")], result.findings
    state = {k: _state(cold_box, k) for k in ("S2", "S3", "S4", "W2", "G2")}
    assert state["S2"]["composition"]["values"]["H2O"] == pytest.approx(0.0, abs=1e-9)
    assert state["S3"]["composition"]["values"]["H2O"] == pytest.approx(1.0)
    assert state["S2"]["flow"]["value"] + state["S3"]["flow"]["value"] == pytest.approx(1000.0)
    assert state["S4"]["temperature"]["value"] == pytest.approx(200.0)
    assert state["S4"]["pressure"]["value"] == pytest.approx(590.0)
    assert state["W2"]["temperature"]["value"] == pytest.approx(290.0)
    # the oxygen closes the balance: it warms, but less than the air cools it could
    assert 160.0 < state["G2"]["temperature"]["value"] < 300.0
    assert any("imbalance" in line for line in result.lines)
    line = next(line for line in result.lines if line.startswith("E1:"))
    imbalance = float(line.split("imbalance ")[1].split()[0])
    assert abs(imbalance) < 1e-3


@dwsim_tests
def test_dwsim_reports_an_unbalanced_exchanger(cold_box):
    def all_fixed(d):
        d["specs"]["E1"]["outlet_temperatures"]["gox_in"] = {"value": 295, "provenance": "assumed"}

    _edit(cold_box, "process/simulation.yaml", all_fixed)
    process, _ = load_process(cold_box.root)
    result = run(cold_box, process, "design", write=False)
    assert [f.rule for f in result.findings if f.level == "warning"] == [
        "cheme.process-sim-unbalanced"
    ]


def _intercooled(d):
    d["specs"]["K1"].update(
        stages=3,
        outlet_temperature={"value": 308.15, "provenance": "assumed"},
        pressure_drop={"value": 10, "unit": "kPa", "provenance": "assumed"},
    )


def test_intercooled_compressor_translation(plant):
    _edit(plant, "process/simulation.yaml", _intercooled)
    k1 = _model(plant).model["units"][0]
    assert k1["spec"]["stages"] == 3 and k1["spec"]["outlet_temperature_K"] == 308.15
    assert k1["spec"]["cooler_pressure_drop_Pa"] == pytest.approx(10000.0)
    assert k1["energies"] == {"energy": "W1", "cooling": None}
    _edit(plant, "process/simulation.yaml", lambda d: d["specs"]["K1"].pop("outlet_temperature"))
    assert "stages without outlet_temperature" in _errors(_model(plant), "sim-spec")[0].message


@dwsim_tests
def test_dwsim_intercooled_compressor(plant):
    _edit(plant, "process/simulation.yaml", _intercooled)
    process, _ = load_process(plant.root)
    result = run(plant, process, "design", write=True)
    assert not [f for f in result.findings if f.level in ("error", "warning")], result.findings
    s2 = _state(plant, "S2")
    assert s2["temperature"]["value"] == pytest.approx(308.15)
    assert s2["pressure"]["value"] == pytest.approx(800.0, rel=1e-5)
    power = _state(plant, "W1")["duty"]["value"]
    # three stages of ratio ~2, ideal gas: about 3 x m cp dT = 70 kW, below one stage's 86 kW
    assert 60.0 < power < 80.0
    line = next(line for line in result.lines if line.startswith("K1:"))
    assert "cooling" in line


def test_review_fixes_m3(plant, separation):
    from chemeascode.domains.process.simulation.translate import unit_of

    assert unit_of("Evaporating") is None and unit_of("Drying") is None
    assert unit_of("Adsorbing") == "component_separator"
    assert unit_of("Filtering") == "component_separator"

    def heat_out(d):
        d["steps"][1]["class"] = "ExchangingThermalEnergy"
        d["steps"][1]["ports"].append({"id": "q", "direction": "out", "kind": "energy"})
        d["products"].append(
            {"id": "CW", "ports": [{"id": "q", "direction": "in", "kind": "energy"}]}
        )
        d["streams"].append({"id": "Q5", "kind": "energy", "from": "E1.q", "to": "CW.q"})

    _edit(plant, "process/flowsheet.yaml", heat_out)
    e1 = next(u for u in _model(plant).model["units"] if u["id"] == "E1")
    assert e1["type"] == "heater" and e1["energies"] == {"energy": "Q5"}

    _edit(
        plant,
        "process/simulation.yaml",
        lambda d: d["specs"]["E1"].update(pressure_drop={"value": -5, "provenance": "assumed"}),
    )
    assert "is negative" in _errors(_model(plant), "sim-spec")[0].message


def test_exclude_takes_values_of_an_earlier_simulation(plant):
    process, _ = load_process(plant.root)
    run(plant, process, "design", write=True, solver=fake)
    _edit(plant, "process/simulation.yaml", lambda d: d.update(exclude=["K1"]))
    found = _model(plant)
    assert found.model is not None, found.findings
    assert found.model["streams"][0]["id"] == "S2"
    assert found.model["streams"][0]["feed"]["temperature_K"] == pytest.approx(598.0)


def test_validate_points_at_exclude_entries_and_excluded_specs(plant):
    from chemeascode.project.validate import validate_workspace

    _edit(plant, "process/simulation.yaml", lambda d: d.update(exclude=["K1", "NOPE"]))
    found = [f for f in validate_workspace(plant).findings if "sim-" in f.rule]
    messages = {f.ids[0]: f for f in found}
    assert "no step or block NOPE" in messages["NOPE"].message
    assert "excluded; its specs are not used" in messages["K1"].message
    text = (plant.root / "process/simulation.yaml").read_text(encoding="utf-8").splitlines()
    assert "NOPE" in text[messages["NOPE"].line - 1]


@dwsim_tests
def test_dwsim_intercooled_train_by_pressure_increase_and_unreachable_target(plant):
    def increase(d):
        _intercooled(d)
        d["specs"]["K1"].pop("outlet_pressure")
        d["specs"]["K1"]["pressure_increase"] = {
            "value": 698.675,
            "unit": "kPa",
            "provenance": "assumed",
        }

    _edit(plant, "process/simulation.yaml", increase)
    process, _ = load_process(plant.root)
    result = run(plant, process, "design", write=True)
    assert not [f for f in result.findings if f.level in ("error", "warning")], result.findings
    assert _state(plant, "S2")["pressure"]["value"] == pytest.approx(800.0, rel=1e-5)

    def unreachable(d):
        d["specs"]["K1"].pop("pressure_increase")
        d["specs"]["K1"]["outlet_pressure"] = {"value": 50, "provenance": "assumed"}

    _edit(plant, "process/simulation.yaml", unreachable)
    process, _ = load_process(plant.root)
    result = run(plant, process, "design", write=False)
    stuck = [f for f in result.findings if f.rule.endswith("sim-not-converged")]
    assert stuck and "below the inlet" in stuck[0].message


def test_drive_efficiency_gives_electric_power(plant):
    _edit(
        plant,
        "process/simulation.yaml",
        lambda d: d["specs"]["K1"].update(
            drive_efficiency={"value": 0.95, "provenance": "assumed"}
        ),
    )
    process, _ = load_process(plant.root)
    result = run(plant, process, "design", write=True, solver=fake)
    assert _state(plant, "W1")["duty"]["value"] == pytest.approx(84.2 / 0.95, rel=1e-5)
    line = next(line for line in result.lines if line.startswith("K1:"))
    assert "shaft 84.2 kW" in line
    _edit(
        plant,
        "process/simulation.yaml",
        lambda d: d["specs"]["E1"].update(
            drive_efficiency={"value": 0.95, "provenance": "assumed"}
        ),
    )
    assert "drive_efficiency is for" in _errors(_model(plant), "sim-spec")[0].message


# -- the double column: partial condenser, no reboiler, no condenser, side draws ---------------


@pytest.fixture
def double(tmp_path):
    shutil.copytree(EXAMPLES / "process-double-column", tmp_path / "dc")
    return Workspace(tmp_path / "dc")


def test_translate_the_double_column(double):
    found = _model(double)
    assert not [f for f in found.findings if f.level == "error"], found.findings
    c1, c2 = found.model["units"]
    assert (c1["type"], c2["type"]) == ("distillation_column", "distillation_column")
    # vapour, distillate, bottoms, then the side draws
    assert c1["outlets"] == ["S2", "S4", "S5", "S3"]
    assert c1["spec"]["condenser"] == "partial" and c1["spec"]["reboiler"] is False
    assert c1["spec"]["vapor_flow"] == {"value": 12510.0, "basis": "mass"}
    assert c1["spec"]["side_draws"] == [
        {"stage": 2, "phase": "liquid", "value": 470.0, "basis": "mass"}
    ]
    assert c1["spec"].get("reboiler_spec") is None
    assert c2["outlets"] == ["S7", "S9", "S8"]
    assert c2["inlets"] == ["S4", "S5", "S6"] and c2["spec"]["feed_stages"] == [1, 22, 24]
    assert c2["spec"]["condenser"] == "none" and c2["spec"].get("condenser_spec") is None
    assert c2["spec"]["heat_integration"] == {"condenser_of": "C1", "min_approach_K": 1.0}


def test_double_column_specs_are_checked(double):
    def spoil(d):
        d["specs"]["C1"].pop("vapor_flow")
        d["specs"]["C1"]["reboiler_spec"] = {"reflux_ratio": 2}
        d["specs"]["C2"]["condenser_spec"] = {"reflux_ratio": 1}
        d["specs"]["C2"]["side_draws"]["gox"]["stage"] = 70

    _edit(double, "process/simulation.yaml", spoil)
    messages = " | ".join(f.message for f in _errors(_model(double), "sim-spec"))
    assert "vapor_flow not given" in messages
    assert "reboiler_spec is given, but the column has no reboiler" in messages
    assert "condenser_spec is given, but the column has no condenser" in messages
    assert "side draw gox at stage 70" in messages
    shutil.rmtree(double.root)
    shutil.copytree(EXAMPLES / "process-double-column", double.root)
    _edit(
        double,
        "process/simulation.yaml",
        lambda d: d["specs"]["C2"]["heat_integration"].update(condenser_of="C9"),
    )
    assert "condenser_of C9 is no other simulated" in _errors(_model(double), "sim-spec")[0].message


@dwsim_tests
def test_dwsim_solves_the_double_column(double):
    process, _ = load_process(double.root)
    result = run(double, process, "design", write=True)
    errors = [f for f in result.findings if f.level == "error" or "not-converged" in f.rule]
    assert not errors, result.findings
    # the condenser-reboiler: checked, warned about the duty difference, not the approach
    assert [f.rule for f in result.findings if f.level == "warning"] == [
        "cheme.process-sim-reboiler-unbalanced"
    ]
    s = {k: _state(double, k) for k in ("S2", "S3", "S4", "S5", "S7", "S8", "S9")}
    flow = {k: v["flow"]["value"] for k, v in s.items()}
    x = {k: v["composition"]["values"] for k, v in s.items()}
    assert flow["S2"] == pytest.approx(12510.0, rel=1e-3)  # GAN by mass, iterated
    assert flow["S3"] == pytest.approx(470.0, rel=1e-3)  # LIN side draw
    assert flow["S8"] == pytest.approx(20860.0, rel=1e-3)  # GOX side draw
    assert flow["S9"] == pytest.approx(470.0, rel=1e-3)  # LOX
    assert sum(flow[k] for k in ("S2", "S3", "S4", "S5")) == pytest.approx(83190.0, rel=1e-4)
    feed_lp = flow["S4"] + flow["S5"] + 14870.0
    assert flow["S7"] + flow["S8"] + flow["S9"] == pytest.approx(feed_lp, rel=1e-4)
    assert x["S2"]["N2"] > 0.998 and x["S4"]["N2"] > 0.998
    assert 0.35 < x["S5"]["O2"] < 0.42  # rich liquid
    assert x["S7"]["N2"] > 0.96 and x["S8"]["O2"] > 0.97
    # the HP column's top condenses above the LP sump's boiling point
    c1 = next(line for line in result.lines if line.startswith("C1:"))
    c2 = next(line for line in result.lines if line.startswith("C2:"))
    top = float(c1.split("top ")[1].split(" K")[0])
    bottom = float(c2.split("bottom ")[1].split(" K")[0])
    assert top - bottom > 1.0


def _column_unit(**spec) -> dict:
    base = {
        "stages": 59,
        "feed_stages": [1, 22],
        "condenser": "none",
        "reboiler": True,
        "reboiler_spec": {"type": "Product_Molar_Flow_Rate", "value": 36.0, "unit": "kmol/h"},
        "side_draws": [{"stage": 59, "phase": "vapor", "value": 72.0, "basis": "mole"}],
        "mw_guess": 28.0,
    }
    return {
        "id": "C2",
        "type": "distillation_column",
        "inlets": ["F1", "F2"],
        "outlets": ["V", "B", "D"],
        "roles": ["vapor", "bottoms"],
        "spec": base | spec,
    }


@pytest.mark.parametrize("condenser", ["none", "total"])
def test_worker_solves_the_specified_stage_count(monkeypatch, condenser):
    """core#576: no stage beyond the specified ones, with or without a condenser; feeds and side
    draws on the stages the plant names (DWSIM's index from 0)."""
    from types import SimpleNamespace as NS
    from unittest.mock import MagicMock

    from chemeascode.integrations import dwsim_worker as worker

    path = "DWSIM.UnitOperations.UnitOperations.Auxiliary.SepOps"
    parts = path.split(".")
    for k in range(1, len(parts) + 1):
        monkeypatch.setitem(sys.modules, ".".join(parts[:k]), MagicMock())
    made: dict = {"stages": [], "feeds": []}
    drawn: dict = {}

    class Unit:
        MaterialStreams = NS(Add=lambda key, info: drawn.update({key: info.AssociatedStage}))
        GraphicObject = None

        def SetNumberOfStages(self, n):
            made["count"] = n
            self.Stages = [NS(Name=f"stage {k + 1}") for k in range(n)]

        def ConnectFeed(self, stream, index):
            made["feeds"].append((stream.Name, index))

        def __getattr__(self, name):  # the products' connections
            return lambda stream: None

    objects = {s: NS(Name=s, GraphicObject=None) for s in ("F1", "F2", "V", "B", "D")}
    unit = _column_unit(condenser=condenser)
    worker._connect_column(NS(ConnectObjects=lambda *a: None), Unit(), unit, objects, {})
    assert made["count"] == 59
    assert made["feeds"] == [("F1", 0), ("F2", 21)]
    assert drawn == {"D": "stage 59"}


def test_top_ratio_starts_from_the_feed_on_stage_1():
    from types import SimpleNamespace as NS

    from chemeascode.integrations import dwsim_worker as worker

    def stream(mol_s, mw=28.0):
        compound = NS(ConstantProperties=NS(Molar_Weight=mw))
        return NS(
            GetOverallComposition=lambda: [1.0],
            GetMassFlow=lambda: mol_s * mw / 1000.0,
            Phases=[NS(Compounds=NS(Values=[compound]))],
        )

    inlets, known = [stream(40.0), stream(100.0)], [True, True]
    # 140 mol/s fed, 10 leave at the bottom and 20 as the side draw: 110 as the top's vapour
    assert worker._top_ratio(_column_unit(), inlets, known) == pytest.approx(40 / 110)
    # an absorber: about what goes in as liquid leaves at the bottom
    absorber = _column_unit(reboiler=False, reboiler_spec=None, side_draws=[])
    assert worker._top_ratio(absorber, inlets, known) == pytest.approx(40 / 100)
    dry, liquid = worker.TOP_START
    assert worker._top_ratio(_column_unit(feed_stages=[2, 22]), inlets, known) == dry
    assert worker._top_ratio(_column_unit(), inlets, [False, True]) == liquid


class _TopColumn:
    """A column whose top duty is 3500 (ratio - root) kW and that does not converge at the
    ratios *lost* says."""

    Vf = (600.0,)

    def __init__(self, root, lost=lambda ratio: False):
        from types import SimpleNamespace as NS

        self.root, self.lost, self.Stages, self.CondenserDuty = root, lost, [NS(T=80.0)], None
        self.tried: list[float] = []

    def SetCondenserSpec(self, kind, ratio, unit, compound):
        assert kind == "Stream_Ratio"
        self.ratio = ratio

    def solve(self):
        self.tried.append(self.ratio)
        if self.lost(self.ratio):
            return ["C2: Solver reached the maximum number of iterations without converging."]
        self.CondenserDuty = 3500.0 * (self.ratio - self.root)
        return []

    def search(self, start):
        from chemeascode.integrations import dwsim_worker as worker

        self.SetCondenserSpec("Stream_Ratio", start, "", "")
        assert self.solve() == []
        state = {"ratio": start}
        assert worker._adiabatic_top(self.solve, self, state) == []
        assert state["ratio"] == self.ratio  # what the column was last solved at
        assert not self.lost(self.ratio)
        return state


def test_top_stage_is_brought_to_zero_duty():
    from chemeascode.integrations import dwsim_worker as worker

    for start in (0.05, 0.3, 2.0):
        column = _TopColumn(root=0.31)
        assert column.search(start)["ratio"] == pytest.approx(0.31, rel=1e-3)
        assert len(column.tried) < 10
    # without liquid on the top stage: the least ratio DWSIM solves, the rest is the residual
    column = _TopColumn(root=0.0)
    assert column.search(worker.TOP_START[0])["ratio"] == worker.TOP_FLOOR
    assert column.CondenserDuty > 0


def test_top_stage_stops_short_of_a_ratio_that_does_not_converge():
    from chemeascode.integrations import dwsim_worker as worker

    column = _TopColumn(root=0.31, lost=lambda ratio: ratio < 0.317)
    state = column.search(0.36)
    assert 0.317 <= state["ratio"] < 0.317 * (1 + 3 * worker.TOP_RESOLUTION)
    # a changed flow loses the column at this ratio: more reflux, for the columns named only
    column.lost = lambda ratio: ratio < 0.34
    column.SetCondenserSpec("Stream_Ratio", state["ratio"], "", "")
    errors = column.solve()
    tops = {"C2": state}
    assert worker._raise_tops(column.solve, {"C2": column}, tops, errors) == []
    assert tops["C2"]["ratio"] == column.ratio >= 0.34
    tried = len(column.tried)
    other = ["R1: no convergence"]
    assert worker._raise_tops(column.solve, {"C2": column}, tops, other) == other
    assert len(column.tried) == tried


class _CoupledColumns:
    """Two condenser-less columns in one recycle: the zero of each top's duty moves with the
    other's ratio, by *pull* of it. No mass flow targets."""

    def __init__(self, roots, pull, lost=lambda a, b: False):
        self.roots, self.pull, self.lost = roots, pull, lost
        self.a, self.b = _TopColumn(roots[0]), _TopColumn(roots[1])
        self.objects = {"A": self.a, "B": self.b}
        self.solves = 0

    def solve(self):
        self.solves += 1
        a, b = self.a, self.b
        if self.lost(a.ratio, b.ratio):
            return ["A: Solver reached the maximum number of iterations without converging."]
        a.CondenserDuty = 3500.0 * (a.ratio - self.roots[0] - self.pull * b.ratio)
        b.CondenserDuty = 3500.0 * (b.ratio - self.roots[1] - self.pull * a.ratio)
        return []

    def run(self, start=0.3):
        from chemeascode.integrations import dwsim_worker as worker

        units = [
            _column_unit(side_draws=[], reboiler_spec=None) | {"id": uid} for uid in self.objects
        ]
        self.tops = {uid: {"ratio": start} for uid in self.objects}
        for column in self.objects.values():
            column.SetCondenserSpec("Stream_Ratio", start, "", "")
        assert self.solve() == []
        return worker._columns(self, self.objects, {"units": units}, self.tops)


def test_coupled_top_stages_are_both_brought_to_zero_duty():
    from chemeascode.integrations import dwsim_worker as worker

    pair = _CoupledColumns(roots=(0.2, 0.3), pull=0.4)
    assert pair.run() == []
    # both zeros at once: a = 0.2 + 0.4 b, b = 0.3 + 0.4 a
    assert pair.a.ratio == pytest.approx(0.32 / 0.84, rel=1e-3)
    assert pair.b.ratio == pytest.approx(0.38 / 0.84, rel=1e-3)
    for column in (pair.a, pair.b):
        duty, heat = worker._top_share(column)
        assert abs(duty) <= worker.TOP_TOLERANCE * heat
    assert pair.solves < 40


def test_coupled_top_stages_keep_an_unavoidable_residual():
    from chemeascode.integrations import dwsim_worker as worker

    # B's top is dry: it stays at the least ratio with its residual, A still reaches zero
    pair = _CoupledColumns(roots=(0.3, -0.5), pull=0.4)
    assert pair.run() == []
    assert pair.b.ratio == worker.TOP_FLOOR and pair.b.CondenserDuty > 0
    assert abs(pair.a.CondenserDuty) < 0.5
    # A does not converge below 0.35, short of its zero at 0.31 or so
    pair = _CoupledColumns(roots=(0.2, 0.2), pull=0.4, lost=lambda a, b: a < 0.35)
    assert pair.run(start=0.5) == []
    assert 0.35 <= pair.a.ratio < 0.35 * (1 + 3 * worker.TOP_RESOLUTION)
    assert pair.a.CondenserDuty > 0 and abs(pair.b.CondenserDuty) < 0.5
    assert pair.solves < 60


def test_a_ratio_lost_at_the_other_columns_old_ratio_is_tried_again():
    # A converges near its zero only once B's ratio has come down
    pair = _CoupledColumns(roots=(0.2, 0.2), pull=0.4, lost=lambda a, b: a < 0.5 and b > 0.5)
    assert pair.run(start=0.6) == []
    assert pair.a.ratio == pytest.approx(0.2 / 0.6, rel=1e-3)
    assert pair.b.ratio == pytest.approx(0.2 / 0.6, rel=1e-3)


def test_coupled_top_stages_that_do_not_settle_are_reported():
    from chemeascode.integrations import dwsim_worker as worker

    # each column moves the other's zero as far as its own: the rounds are bounded
    pair = _CoupledColumns(roots=(0.1, 0.1), pull=1.0)
    messages = pair.run()
    assert messages and all("did not settle at zero duty" in m for m in messages)
    assert pair.solves <= 1 + worker.COLUMN_ROUNDS * 2 * (worker.TOP_SOLVES + 1)


@dwsim_tests
def test_dwsim_absorber_top_is_an_adiabatic_stage(double):
    """Vapour washed with liquid nitrogen fed to stage 1, no condenser, no reboiler: the top
    exchanges nothing and the streams alone close the energy balance (core#576)."""
    model = _model(double).model
    column = next(u for u in model["units"] if u["id"] == "C2")
    column.update(inlets=["L", "G"], outlets=["V", "B"], energies={})

    def feed(fraction, x):
        state = {"pressure_Pa": 1.4e5, "mass_flow_kg_s": 5.0, "vapor_fraction": fraction}
        return state | {"mole_fractions": x}

    feeds = {
        "L": feed(0.0, {"N2": 0.999, "O2": 0.001, "AR": 0.0}),
        "G": feed(1.0, {"N2": 0.78, "O2": 0.21, "AR": 0.01}),
        "V": None,
        "B": None,
    }
    model["streams"] = [{"id": k, "kind": "material", "feed": v} for k, v in feeds.items()]
    model["units"] = [column]
    slip = []
    for stages in (5, 6):
        spec = {"stages": stages, "feed_stages": [1, stages], "side_draws": []}
        column["spec"].update(spec, reboiler=False, reboiler_spec=None, heat_integration=None)
        result = dwsim.solve(model)
        assert result["converged"], result["messages"]
        assert abs(result["units"]["C2"]["top_residual_kW"]) < 0.5  # about 1200 kW of vapour
        s = result["streams"]
        heat = {k: v["mass_flow_kg_s"] * v["mass_enthalpy_kJ_kg"] for k, v in s.items()}
        assert heat["V"] + heat["B"] == pytest.approx(heat["L"] + heat["G"], abs=5.0)
        slip.append(s["V"]["mole_fractions"]["O2"])
    assert slip[1] < 0.8 * slip[0]  # one stage more is a different column


@dwsim_tests
def test_dwsim_double_column_inside_the_balance_check(double):
    # 9 % more air: DWSIM's default column tolerances failed the HP column on a component
    # balance missing by 1.32e-4
    def more_air(d):
        s1 = next(s for s in d["streams"] if s["id"] == "S1")
        s1["state"]["design"]["flow"]["value"] = 91030

    _edit(double, "process/flowsheet.yaml", more_air)
    process, _ = load_process(double.root)
    result = run(double, process, "design", write=True)
    errors = [f for f in result.findings if f.level == "error" or "not-converged" in f.rule]
    assert not errors, result.findings
    assert _state(double, "S8")["composition"]["values"]["O2"] > 0.97  # GOX: a sensible column


KIJ_AR_O2 = {"components": ["AR", "O2"], "kij": {"value": 0.0143, "provenance": "assumed"}}


def test_interaction_parameters_translate(double):
    assert "interaction_parameters" not in _model(double).model  # the fingerprint stays
    _edit(double, "process/simulation.yaml", lambda d: d.update(interaction_parameters=[KIJ_AR_O2]))
    found = _model(double)
    assert found.model["interaction_parameters"] == [{"components": ["AR", "O2"], "kij": 0.0143}]
    # the pair in the other order: the same model, the same fingerprint
    reversed_ = KIJ_AR_O2 | {"components": ["O2", "AR"]}
    _edit(double, "process/simulation.yaml", lambda d: d.update(interaction_parameters=[reversed_]))
    assert _model(double).fingerprint == found.fingerprint

    def wrong(d):
        d["interaction_parameters"] = [
            KIJ_AR_O2 | {"components": ["AR", "AR"]},
            KIJ_AR_O2 | {"components": ["AR", "CO2"]},
            KIJ_AR_O2,
            reversed_,
        ]

    _edit(double, "process/simulation.yaml", wrong)
    messages = [f.message for f in _errors(_model(double), "sim-spec")]
    assert any("AR with itself" in m for m in messages)
    assert any("CO2 in no feed" in m for m in messages)
    assert any("O2 / AR: given twice" in m for m in messages)
    _edit(double, "process/simulation.yaml", lambda d: d.update(property_package="NRTL"))
    messages = [f.message for f in _errors(_model(double), "sim-spec")]
    assert sum("the NRTL package has none" in m for m in messages) == 4


@dwsim_tests
def test_dwsim_interaction_parameters(double):
    # the Ar/O2 kij fitted to the reference VLE (above DWSIM's 0.0107): argon is easier to
    # strip from the LP sump, so the same column makes purer GOX (a little: it is pinched)
    def gox():
        process, _ = load_process(double.root)
        result = run(double, process, "design", write=True)
        assert not [f for f in result.findings if f.level == "error"], result.findings
        return _state(double, "S8")["composition"]["values"]["O2"]

    default = gox()
    _edit(double, "process/simulation.yaml", lambda d: d.update(interaction_parameters=[KIJ_AR_O2]))
    assert gox() > default + 3e-4
    # SRK has no Ar/O2 entry: the pair is added
    _edit(
        double,
        "process/simulation.yaml",
        lambda d: d.update(property_package="Soave-Redlich-Kwong (SRK)"),
    )
    with_kij = gox()
    _edit(double, "process/simulation.yaml", lambda d: d.update(interaction_parameters=[]))
    assert with_kij > gox() + 3e-4


def test_rigorous_options_are_refused_elsewhere(double, separation):
    _edit(
        separation,
        "process/simulation.yaml",
        lambda d: d["specs"]["C1"].update(reboiler=False, heat_integration={"condenser_of": "C1"}),
    )
    message = _errors(_model(separation), "sim-spec")[0].message
    assert "reboiler: false, heat_integration: for rigorous columns only" in message
    _edit(
        double,
        "process/simulation.yaml",
        lambda d: d["specs"]["C1"].update(
            reboiler=True,
            reboiler_spec={"duty": {"value": 1, "provenance": "assumed"}},
            heat_integration={"condenser_of": "C1"},
        ),
    )
    assert any(
        "no other simulated rigorous column" in f.message
        for f in _errors(_model(double), "sim-spec")
    )


# -- condensate: coolers and intercooled compressors with a drain -------------------------------


def _wet(d_materials, d_flowsheet, d_simulation):
    d_materials["components"].append(
        {"id": "H2O", "name": "Water", "cas": "7732-18-5", "molar_mass": 18.015}
    )
    d_materials["templates"][0]["components"].append("H2O")
    s1 = d_flowsheet["streams"][0]["state"]["design"]
    s1["composition"]["values"] = {"N2": 0.7578, "O2": 0.2033, "AR": 0.0089, "H2O": 0.03}
    k1, e1 = d_flowsheet["steps"][0], d_flowsheet["steps"][1]
    k1["ports"].append({"id": "condensate", "direction": "out"})
    e1["ports"].append({"id": "drain", "direction": "out"})
    d_flowsheet["products"].append(
        {
            "id": "COND",
            "ports": [{"id": "k1", "direction": "in"}, {"id": "e1", "direction": "in"}],
        }
    )
    d_flowsheet["streams"] += [
        {"id": "C1", "from": "K1.condensate", "to": "COND.k1", "template": "air"},
        {"id": "C2", "from": "E1.drain", "to": "COND.e1", "template": "air"},
    ]
    d_simulation["specs"]["K1"].update(
        stages=2, outlet_temperature={"value": 313.15, "provenance": "assumed"}
    )


def _make_wet(ws):
    paths = ("process/materials.yaml", "process/flowsheet.yaml", "process/simulation.yaml")
    docs = [yaml.safe_load((ws.root / p).read_text(encoding="utf-8")) for p in paths]
    _wet(*docs)
    for p, d in zip(paths, docs, strict=True):
        (ws.root / p).write_text(yaml.safe_dump(d, sort_keys=False), encoding="utf-8")


def test_condensate_outlets_translate(plant):
    _make_wet(plant)
    units = {u["id"]: u for u in _model(plant).model["units"]}
    assert units["K1"]["outlets"] == ["S2", "C1"] and units["K1"]["roles"] == ["gas", "condensate"]
    assert units["E1"]["outlets"] == ["S3", "C2"] and units["E1"]["roles"] == ["gas", "condensate"]

    def uncooled(d):
        d["specs"]["K1"].pop("outlet_temperature")
        d["specs"]["K1"].pop("stages")

    _edit(plant, "process/simulation.yaml", uncooled)
    assert "needs coolers" in _errors(_model(plant), "sim-spec")[0].message


@dwsim_tests
def test_dwsim_condensate(plant):
    _make_wet(plant)
    process, _ = load_process(plant.root)
    result = run(plant, process, "design", write=True)
    assert not [f for f in result.findings if f.level in ("error", "warning")], result.findings
    s = {k: _state(plant, k) for k in ("S2", "S3", "C1", "C2")}
    flow = {k: v["flow"]["value"] for k, v in s.items()}
    assert flow["S3"] + flow["C1"] + flow["C2"] == pytest.approx(1000.0, abs=0.1)
    assert s["C1"]["composition"]["values"]["H2O"] > 0.99  # the drains are water
    assert flow["C1"] > 0 and flow["C2"] > 0
    # the gas leaves the aftercooler saturated: p_sat(35 C) 5.63 kPa at 780 kPa(a)
    assert s["S3"]["composition"]["values"]["H2O"] == pytest.approx(5.63 / 780, rel=0.1)


def _drains_only(ws):
    """The drains of _wet without the water: nothing condenses."""
    paths = ("process/materials.yaml", "process/flowsheet.yaml", "process/simulation.yaml")
    docs = [yaml.safe_load((ws.root / p).read_text(encoding="utf-8")) for p in paths]
    _wet(*docs)
    docs[0]["components"] = [c for c in docs[0]["components"] if c["id"] != "H2O"]
    docs[0]["templates"][0]["components"].remove("H2O")
    docs[1]["streams"][0]["state"]["design"]["composition"]["values"] = {
        "N2": 0.7812,
        "O2": 0.2096,
        "AR": 0.0092,
    }
    for p, d in zip(paths, docs, strict=True):
        (ws.root / p).write_text(yaml.safe_dump(d, sort_keys=False), encoding="utf-8")


def test_condensate_naming_and_limits(plant):
    _make_wet(plant)
    _edit(
        plant, "process/simulation.yaml", lambda d: d["specs"]["E1"].update(outlets={"out": "gas"})
    )
    e1 = next(u for u in _model(plant).model["units"] if u["id"] == "E1")
    assert e1["outlets"] == ["S3", "C2"]
    _edit(plant, "process/simulation.yaml", lambda d: d["specs"]["K1"].update(stages=7))
    found = _errors(_model(plant), "sim-spec")
    assert "at most six condensate drains" in found[0].message


def test_flash_models_keep_their_fingerprint(separation):
    flash = next(u for u in _model(separation).model["units"] if u["type"] == "flash")
    assert "roles" not in flash


@dwsim_tests
def test_dwsim_drains_without_condensate(plant):
    _drains_only(plant)
    process, _ = load_process(plant.root)
    result = run(plant, process, "design", write=True)
    assert not [f for f in result.findings if f.level in ("error", "warning")], result.findings
    assert _state(plant, "S3")["flow"]["value"] == pytest.approx(1000.0, abs=0.1)
    assert _state(plant, "C1")["flow"]["value"] == pytest.approx(0.0, abs=0.01)


# -- exclude_components (ADR 0114) ----------------------------------------------------------------

REASON = "4 ppm mole trace from the drying; takes no part in the chemistry (D-007)"


def _wet_feed(ws: Workspace, water: float = 4e-6, reason: str | None = REASON) -> None:
    """The example's feed with 1 % HCl and *water* of H2O: with water, an electrolyte."""

    def materials(d):
        d["components"] += [
            {"id": "H2O", "name": "Water", "formula": "H2O", "cas": "7732-18-5",
             "molar_mass": 18.0},
            {"id": "HCL", "name": "Hydrogen chloride", "formula": "HCl", "cas": "7647-01-0",
             "molar_mass": 36.461},
        ]  # fmt: skip

    def flowsheet(d):
        values = {"N2": 0.7712 - water, "O2": 0.2096, "AR": 0.0092, "HCL": 0.01, "H2O": water}
        d["streams"][0]["state"]["design"]["composition"]["values"] = values

    _edit(ws, "process/materials.yaml", materials)
    _edit(ws, "process/flowsheet.yaml", flowsheet)
    if reason is not None:
        entry = {"component": "H2O", "reason": reason}
        _edit(ws, "process/simulation.yaml", lambda d: d.update(exclude_components=[entry]))


def _rules(found, level):
    return [f for f in found.findings if f.level == level]


def test_without_exclude_components_a_wet_electrolyte_is_refused(plant):
    _wet_feed(plant, reason=None)
    found = _model(plant)
    assert found.model is None
    assert [f.rule for f in _rules(found, "error")] == ["cheme.process-sim-electrolyte"]


def test_exclude_components_leaves_a_trace_out_of_the_simulation_only(plant):
    _wet_feed(plant)
    flowsheet = (plant.root / "process/flowsheet.yaml").read_text(encoding="utf-8")
    found = _model(plant)
    assert not _rules(found, "error") and found.model is not None
    assert [c["cas"] for c in found.model["compounds"]] == [
        "7727-37-9", "7782-44-7", "7440-37-1", "7647-01-0",
    ]  # fmt: skip
    feed = found.model["streams"][0]["feed"]
    assert "H2O" not in feed["mole_fractions"]
    assert sum(feed["mole_fractions"].values()) == pytest.approx(1.0)
    # the retained components keep their flowsheet flow: only the water's mass is removed
    process, _ = load_process(plant.root)
    kept = 1000 - 1000 * 4e-6 * 18.0 / (
        0.7712 * 28.014 + 0.2096 * 31.998 + 0.0092 * 39.948 + 0.01 * 36.461 + 4e-6 * 18.0
    )  # fmt: skip
    assert feed["mass_flow_kg_s"] * 3600 == pytest.approx(kept, rel=1e-3)
    assert feed["mass_flow_kg_s"] * 3600 < 1000
    # the finding names the component, its largest mole fraction, the mass and the reason
    [info] = [f for f in found.findings if f.rule == "cheme.process-sim-exclude-component"]
    assert info.level == "warning" and info.file == "process/simulation.yaml" and info.line
    assert info.ids == ["H2O", "S1"]
    assert "4e-06 in S1" in info.message and "kg/h" in info.message and REASON in info.message
    # the flowsheet is not touched, and the fingerprint follows the exclusion
    assert (plant.root / "process/flowsheet.yaml").read_text(encoding="utf-8") == flowsheet
    assert process.flowsheet.streams[0].state["design"].composition.values["H2O"] == 4e-6
    assert found.excluded == ["H2O"] and found.fingerprint


def test_fill_writes_no_value_for_an_excluded_component(plant):
    _wet_feed(plant)
    # the template lists H2O: without the exclusion a written outlet would carry H2O: 0
    _edit(
        plant,
        "process/materials.yaml",
        lambda d: d["templates"][0]["components"].append("H2O"),
    )
    process, _ = load_process(plant.root)
    run(plant, process, "design", write=True, solver=fake)
    s1 = _state(plant, "S1")["composition"]
    assert s1["values"]["H2O"] == 4e-6 and s1["provenance"] == "given"
    for sid in ("S2", "S4"):
        written = _state(plant, sid)["composition"]  # a composition WAS written
        assert written["provenance"] == "calculated"
        assert set(written["values"]) >= {"N2", "O2", "AR"} and "H2O" not in written["values"]


@pytest.mark.parametrize("reason", [None, "", "  short  "])
def test_exclude_components_requires_a_reason(plant, reason):
    _wet_feed(plant, reason=None)
    entry = {"component": "H2O"} | ({} if reason is None else {"reason": reason})
    _edit(plant, "process/simulation.yaml", lambda d: d.update(exclude_components=[entry]))
    _, _, found = load(plant.root)
    assert [f.rule for f in found] and all(f.rule == "cheme.process-sim-schema" for f in found)
    assert any("reason" in f.message for f in found)
    # a bare list of ids is refused too
    _edit(plant, "process/simulation.yaml", lambda d: d.update(exclude_components=["H2O"]))
    assert load(plant.root)[2]


def test_exclude_components_names_a_component_once(plant):
    _wet_feed(plant)
    entry = {"component": "H2O", "reason": REASON}
    _edit(plant, "process/simulation.yaml", lambda d: d.update(exclude_components=[entry, entry]))
    [finding] = load(plant.root)[2]
    assert "names a component twice" in finding.message


def test_exclude_components_refuses_a_participant(plant):
    _wet_feed(plant, water=2e-4)  # above the 1e-4 limit
    found = _model(plant)
    assert found.model is None
    [refusal] = _rules(found, "error")
    assert refusal.rule == "cheme.process-sim-exclude-refused"
    assert refusal.ids[0] == "S1" and "participant" in refusal.message
    assert "never change a design value" in refusal.hint


@pytest.mark.parametrize(("scale", "refused"), [(1 - 1e-6, False), (1 + 1e-6, True)])
def test_the_limit_is_inclusive(plant, scale, refused):
    from chemeascode.domains.process.simulation.translate import EXCLUDE_LIMIT

    assert EXCLUDE_LIMIT == 1e-4
    _wet_feed(plant, water=EXCLUDE_LIMIT * scale)
    assert bool(_rules(_model(plant), "error")) is refused


def test_a_trace_that_concentrates_inside_is_refused(plant):
    _wet_feed(plant)

    def concentrated(d):  # the compressor outlet S2 carries 2e-4 H2O (a recycle, a purge)
        s2 = next(s for s in d["streams"] if s["id"] == "S2")
        values = {"N2": 0.7710, "O2": 0.2096, "AR": 0.0092, "HCL": 0.01, "H2O": 2e-4}
        s2["state"] = {
            "design": {
                "composition": {
                    "basis": "mole_fraction",
                    "values": values,
                    "provenance": "calculated",
                    "source": "a propagate run",
                }
            }
        }

    _edit(plant, "process/flowsheet.yaml", concentrated)
    found = _model(plant)
    [refusal] = _rules(found, "error")
    assert refusal.rule == "cheme.process-sim-exclude-refused" and refusal.ids[0] == "S2"
    assert "concentrates" in refusal.message and found.model is None


def test_exclude_components_refuses_unknown_components(plant):
    _wet_feed(plant)
    _edit(
        plant,
        "process/simulation.yaml",
        lambda d: d["exclude_components"].append({"component": "XX", "reason": REASON}),
    )
    [refusal] = _rules(_model(plant), "error")
    assert refusal.rule == "cheme.process-sim-exclude-refused" and "XX" in refusal.message


def test_exclude_components_refuses_a_component_a_unit_names(plant):
    _wet_feed(plant)

    def separator(d):
        d["specs"]["X1"] = {
            "unit": "component_separator",
            "recoveries": {"N2": 0.5, "H2O": 0.5},
            "basis": "specified",
            "basis_source": "a test",
            "operating_basis": "a test",
        }

    _edit(plant, "process/simulation.yaml", separator)
    found = _model(plant)
    named = [f for f in _rules(found, "error") if f.rule.endswith("sim-exclude-refused")]
    assert named and named[0].ids == ["X1", "H2O"] and "takes part" in named[0].message


def test_exclude_components_needs_the_molar_mass_to_take_the_mass_out(plant):
    _wet_feed(plant)
    _edit(
        plant,
        "process/materials.yaml",
        lambda d: next(c for c in d["components"] if c["id"] == "H2O").pop("molar_mass"),
    )
    found = _model(plant)
    refused = [f for f in _rules(found, "error") if f.rule.endswith("sim-exclude-refused")]
    assert refused and "cannot be taken out" in refused[0].message and found.model is None


def test_exclusion_is_in_the_fingerprint_even_without_a_feed_carrying_it(plant):
    def add_water(d):
        d["components"].append(
            {"id": "H2O", "name": "Water", "formula": "H2O", "cas": "7732-18-5", "molar_mass": 18.0}
        )

    _edit(plant, "process/materials.yaml", add_water)
    before = _model(plant).fingerprint
    entry = {"component": "H2O", "reason": REASON}
    _edit(plant, "process/simulation.yaml", lambda d: d.update(exclude_components=[entry]))
    found = _model(plant)
    assert found.fingerprint != before and found.model["excluded_components"] == ["H2O"]
    [info] = [f for f in found.findings if f.rule == "cheme.process-sim-exclude-component"]
    assert "no simulated feed carries it" in info.message


def test_a_tear_guess_leaves_the_excluded_component_out(plant):
    _wet_feed(plant)
    _with_recycle(plant)

    def guess(d):
        s0 = next(s for s in d["streams"] if s["id"] == "S0")
        comp = {"basis": "mole_fraction", "provenance": "assumed"}
        values = {"N2": 0.7712, "O2": 0.2096, "AR": 0.0092, "HCL": 0.01 - 4e-6, "H2O": 4e-6}
        s0["state"] = {"design": {"composition": comp | {"values": values}}}

    _edit(plant, "process/flowsheet.yaml", guess)
    found = _model(plant)
    assert found.model is not None, found.findings
    fractions = found.model["recycles"][0]["guess"]["mole_fractions"]
    assert "H2O" not in fractions and sum(fractions.values()) == pytest.approx(1.0)


def test_only_a_dwsim_or_idaes_model_takes_exclude_components():
    from pydantic import ValidationError

    from chemeascode.domains.process.simulation.schema import Simulation

    from .aspen_fake import SIMULATION

    data = yaml.safe_load(SIMULATION)
    data["exclude_components"] = [{"component": "H2O", "reason": REASON}]
    with pytest.raises(ValidationError, match="Unsupported fields for aspen-plus"):
        Simulation.model_validate(data)


@pytest.mark.parametrize("timeout", [None, 2400])
def test_dwsim_worker_timeout(plant, monkeypatch, timeout):
    original = _model(plant).fingerprint
    if timeout is not None:
        _edit(plant, "process/simulation.yaml", lambda data: data.update(timeout_s=timeout))
        assert _model(plant).fingerprint == original

    def expire(command, **kwargs):
        assert kwargs["timeout"] == (timeout or 900)
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    process, _ = load_process(plant.root)
    monkeypatch.setattr(dwsim, "_command", lambda save: (["worker"], None, {}, None))
    monkeypatch.setattr(subprocess, "run", expire)
    result = run(plant, process, "design", write=True)
    failure = next(f for f in result.findings if f.rule == "cheme.process-sim-failed")
    assert f"within {timeout or 900} s" in failure.message
    assert "timeout_s in process/simulation.yaml" in failure.message


@pytest.mark.parametrize("timeout", [0, -1, True, float("inf"), float("nan")])
def test_invalid_dwsim_timeout(plant, timeout):
    _edit(plant, "process/simulation.yaml", lambda data: data.update(timeout_s=timeout))
    sim, _, findings = load(plant.root)
    assert sim is None and findings


def test_refresh_rewrites_matching_simulation_values(plant):
    process, _ = load_process(plant.root)
    run(plant, process, "design", write=True, solver=fake)
    original = _state(plant, "S2")["temperature"]
    process, _ = load_process(plant.root)

    def corrected(model, save):
        return fake(model, save, t2=599.0)

    run(plant, process, "design", write=True, solver=corrected)
    assert _state(plant, "S2")["temperature"] == original
    run(plant, process, "design", write=True, solver=corrected, refresh=True)
    updated = _state(plant, "S2")["temperature"]
    assert updated["value"] == 599.0
    assert updated["fingerprint"] == original["fingerprint"]
    assert _state(plant, "S1")["flow"]["provenance"] == "given"


def _model_with(cp: float) -> dict:
    return {
        "compounds": [{"id": "A", "cp": [cp, 0.5], "antoine": [101325.0, 0.79, 350.15]}],
        "streams": [{"id": "s1", "feed": {"temperature_K": 350.15, "pressure_Pa": 101325.0}}],
        "units": [{"id": "u1", "spec": {"duty_kW": 0.79, "mw_guess": 1.0}}],
        "flags": [True, False, 1],
    }


def test_fingerprint_ignores_last_ulp_of_derived_floats():
    import math

    from chemeascode.domains.process.simulation.translate import fingerprint

    cp = 29.123456789012345
    base = fingerprint(_model_with(cp))
    assert fingerprint(_model_with(math.nextafter(cp, math.inf))) == base
    assert fingerprint(_model_with(math.nextafter(cp, -math.inf))) == base
    assert fingerprint(_model_with(cp * (1 + 1e-6))) != base


def test_round_floats_keeps_short_floats_bit_identical():
    import math

    from chemeascode.domains.process.simulation.translate import round_floats

    for x in (101325.0, 0.79, 350.15, 1e-7, 36.5335, 0.0, -2.5):
        assert round_floats(x) == x
    data = {"a": [True, 3, (1.5, math.inf)], "b": {"c": False}}
    out = round_floats(data)
    assert out == {"a": [True, 3, [1.5, math.inf]], "b": {"c": False}}
    assert out["a"][0] is True and type(out["a"][1]) is int
    assert math.isnan(round_floats(math.nan))
    assert round_floats(36.533500000000004) == 36.5335


def test_fingerprint_of_model_without_derived_floats_is_unchanged():
    from chemeascode.domains.process.simulation.translate import fingerprint
    from chemeascode.foundation.provenance import value_fingerprint

    model = _model_with(29.5)
    expected = value_fingerprint(
        {
            "compounds": model["compounds"],
            "streams": model["streams"],
            "flags": model["flags"],
            "units": [{"id": "u1", "spec": {"duty_kW": 0.79}}],
        }
    )
    assert fingerprint(model) == expected
