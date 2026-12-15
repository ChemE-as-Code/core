"""Aspen Plus as a project-worker adapter (ADR 0097): the ``aspen:`` schema, the static checks
against the flowsheet, the plan, and normalisation of the worker's reads, end to end through
``cheme process simulate`` on the compressed-air example with a fake Aspen."""

import json
import re
import shutil
import sys
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from chemeascode.domains.process.model import load
from chemeascode.domains.process.simulation import aspen, record
from chemeascode.domains.process.simulation.aspen import ASPEN_PLUS, AspenAdapter, classify
from chemeascode.domains.process.simulation.backends import BACKENDS
from chemeascode.domains.process.simulation.run import run
from chemeascode.domains.process.simulation.schema import Simulation
from chemeascode.foundation.units import convert_units
from chemeascode.foundation.workspace import Workspace
from chemeascode.integrations.aspen_session import AspenSessionTransport

from .aspen_fake import (
    EXAMPLE,
    FEED,
    SIMULATION,
    FakeAspenPlus,
    FakeControl,
    Script,
    World,
    in_process_worker,
    synthetic,
)


def spec() -> dict:
    return yaml.safe_load(SIMULATION)


@pytest.fixture
def plant(tmp_path):
    root = tmp_path / "plant"
    shutil.copytree(EXAMPLE, root)
    (root / "aspen").mkdir()
    (root / "aspen/air.bkp").write_bytes(b"synthetic Aspen backup\r\n")
    (root / "process/simulation.yaml").write_text(SIMULATION, encoding="utf-8")
    return root


def edit(root: Path, change) -> None:
    data = spec()
    change(data["aspen"])
    (root / "process/simulation.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")


@pytest.fixture
def aspen_run(plant, tmp_path, monkeypatch):
    """Runs ``simulate`` on *plant* through the real transport, a fake process API and core's
    worker on a fake Aspen; returns (app, world, control) of the last run."""
    made = {}

    def start(data=None, script=None, **host):
        app = FakeAspenPlus(data, script)
        world = World()
        control = FakeControl(world, in_process_worker(app, world, **host))
        transport = AspenSessionTransport(
            Path(sys.executable), control=control, grace_s=0.0, lock=tmp_path / "aspen.lock"
        )
        monkeypatch.setattr(AspenAdapter, "transport", lambda self, config: transport)
        made.update(app=app, world=world, control=control)
        return app, world, control

    start()
    return start


def simulate(root, write=True):
    process, _ = load(root)
    return run(Workspace(root), process, "design", write=write)


def rules(result, level="error"):
    return sorted({f.rule for f in result.findings if f.level == level})


def state(root, stream):
    process, _ = load(root)
    doc = process.flowsheet.model_dump(mode="json", by_alias=True, exclude_defaults=True)
    row = next(s for s in doc["streams"] if s["id"] == stream)
    return (row.get("state") or {}).get("design") or {}


def evidence(result) -> Path:
    line = next(x for x in result.lines if x.startswith("Evidence: "))
    return Path(line.removeprefix("Evidence: "))


# -- end to end ---------------------------------------------------------------------------------


def test_fill_writes_runs_and_publishes_mapped_outputs(plant, aspen_run):
    app, world, control = aspen_run()
    result = simulate(plant)
    assert not rules(result), result.findings
    assert rules(result, "info") == ["cheme.process-sim-method-unbenchmarked"]
    assert "PENG-ROB" in next(f.message for f in result.findings if f.level == "info")
    s2, s4 = state(plant, "S2"), state(plant, "S4")
    assert s2["temperature"]["value"] == pytest.approx(603.15)
    assert s2["temperature"]["provenance"] == "calculated"
    assert s2["pressure"]["value"] == pytest.approx(800)
    assert s4["flow"]["value"] == pytest.approx(700)
    assert s4["composition"]["values"] == {"N2": 0.7812, "O2": 0.2096, "AR": 0.0092}
    assert state(plant, "S1")["temperature"]["provenance"] == "given"
    entry = record.read(plant)["cases"]["design"]
    assert entry["converged"] is True
    assert entry["simulator"]["method"] == "PENG-ROB"
    # What was written, in Aspen's units, and the order of the session.
    calls = [c for c in app.script.calls if c[0] in ("SetValueAndUnit", "Value=")]
    # the columns V14 gives C (4) and bar (5)
    assert calls[0] == ("SetValueAndUnit", f"{FEED}\\Input\\TEMP\\MIXED", pytest.approx(25.0), 4)
    assert calls[1] == ("SetValueAndUnit", f"{FEED}\\Input\\PRES\\MIXED", 1.01325, 5)
    assert calls[3] == ("Value=", f"{FEED}\\Input\\FLOW\\MIXED\\NITROGEN", 0.7812)
    names = [c[0] for c in app.script.calls if c[0] not in ("SetValueAndUnit", "Value=")]
    assert names == ["connect", "InitFromArchive2", "Visible", "Reinit", "Run2", "Close", "Quit"]
    assert next(c for c in app.script.calls if c[0] == "InitFromArchive2")[2] == 1
    # The evidence: hashes of the model file, never a copy; the session; Aspen's reads.
    folder = evidence(result)
    inputs = json.loads((folder / "cheme-inputs.json").read_text())
    assert inputs["aspen/air.bkp"]["size"] == 24
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", inputs["aspen/air.bkp"]["sha256"])
    assert not (folder / "cheme-inputs").exists()
    assert not list(folder.rglob("*.bkp"))
    session = json.loads((folder / "aspen-session.json").read_text())
    assert session["ended"] == "quit" and len(session["server"]) == 1
    assert session["killed"] == session["leaked"] == session["previous"] == []
    reads = json.loads((folder / "aspen-reads.json").read_text())
    assert reads["schema"] == aspen.READS_SCHEMA and reads["stage"] == "complete"
    assert world.killed == [] and not world.processes


def test_check_only_leaves_the_plant_unchanged(plant, aspen_run):
    before = {p: p.read_bytes() for p in plant.rglob("*") if p.is_file()}
    result = simulate(plant, write=False)
    assert not rules(result), result.findings
    assert before == {p: p.read_bytes() for p in plant.rglob("*") if p.is_file()}


def _block(name, **values):
    def change(data):
        next(b for b in data["blocks"] if b["id"] == name).update(values)

    return change


def _tear(**values):
    def change(data):
        data["convergence"].append({"id": "$OLVER01", "code_after_run": 513, **values})

    return change


def _node(path, value):
    return Script(overwrite_during_run={path: value})


S2 = "\\Data\\Streams\\HOT\\Output"
FAILURES = {
    "unknown status code": (
        _block("K1", code_after_run=2105410),
        None,
        "cheme.aspen-not-converged",
    ),
    "results incompatible": (
        _block("K1", code_after_run=8321 | 16),
        None,
        "cheme.aspen-not-converged",
    ),
    "warning without results": (
        _block("E1", code_after_run=8324, no_results=True, message="invented warning text"),
        None,
        "cheme.aspen-not-converged",
    ),
    # a loop stopped at its cap, as V14 reported it: errors (160) and TOT_ITER == MAXIT
    "tear at its cap": (
        _tear(tot_iter=2, maxit=2, code_after_run=160),
        None,
        "cheme.aspen-not-converged",
    ),
    "tear capped by block": (
        _tear(tot_iter=50, maxit=50, code_after_run=129),
        None,
        "cheme.aspen-not-converged",
    ),
    "system loop failed": (
        _tear(tot_iter=6, maxit=None, code_after_run=544),
        None,
        "cheme.aspen-not-converged",
    ),
    "tear failed": (
        _tear(tot_iter=3, maxit=30, code_after_run=2105410),
        None,
        "cheme.aspen-not-converged",
    ),
    "write overwritten": (
        None,
        _node(f"{FEED}\\Input\\TEMP\\MIXED", 40.0),
        "cheme.aspen-write-adjusted",
    ),
    "write ignored": (
        None,
        _node(f"{FEED}\\Output\\RES_MASSFLOW", 900.0),
        "cheme.aspen-write-adjusted",
    ),
    "used unit": (
        None,
        Script(unit_override={f"{FEED}\\Output\\RES_PRES": "atm"}),
        "cheme.aspen-unit-mismatch",
    ),
    "output unit": (
        None,
        Script(unit_override={f"{S2}\\RES_TEMP": "K"}),
        "cheme.aspen-unit-mismatch",
    ),
    "output missing": (None, _node(f"{S2}\\RES_PRES", None), "cheme.aspen-output-missing"),
    "composition sum": (
        None,
        _node(f"{S2}\\MOLEFRAC\\MIXED\\NITROGEN", 0.5),
        "cheme.aspen-output-missing",
    ),
}


@pytest.mark.parametrize("case", FAILURES)
def test_failed_runs_publish_nothing(plant, aspen_run, case):
    change, script, rule = FAILURES[case]
    data = synthetic()
    if change:
        change(data)
    aspen_run(data, script)
    sheet = (plant / "process/flowsheet.yaml").read_bytes()
    result = simulate(plant)
    assert rule in rules(result), result.findings
    assert (plant / "process/flowsheet.yaml").read_bytes() == sheet
    assert not (plant / record.RUN_FILE).exists()
    found = next(f for f in result.findings if f.rule == rule)
    assert found.file == "process/simulation.yaml"
    if "write" in case or "output" in case or "unit" in case:
        assert found.line, found  # located at the aspen: entry
    if case == "warning without results":
        assert "invented warning text" in found.message


def test_warning_with_results_publishes_with_a_warning(plant, aspen_run):
    data = synthetic()
    _block("K1", code_after_run=8324, message="invented warning text")(data)
    aspen_run(data)
    result = simulate(plant)
    assert not rules(result), result.findings
    assert rules(result, "warning") == ["cheme.aspen-block-warning"]
    assert record.read(plant)["cases"]["design"]["converged"] is True


def test_a_system_loop_is_judged_by_its_code(plant, aspen_run):
    """A system block ($OLVER) has no MAXIT, and nested in a tear loop its TOT_ITER counts
    every outer iteration (V14: 50 against SEC_MAXIT 30 on a converged run): no method default
    is a limit for it, and its code shows the cap (verify-live item 9)."""
    data = synthetic()
    _tear(tot_iter=50, maxit=None)(data)
    aspen_run(data)
    result = simulate(plant)
    assert not rules(result), result.findings


def test_deviation_is_a_warning(plant, aspen_run):
    aspen_run(None, _node(f"{FEED}\\Output\\RES_TEMP", 25.5))
    result = simulate(plant)
    # RES_TEMP is also the default used node of the temperature write: the write is unproven
    assert "cheme.aspen-deviation" in rules(result, "warning")
    assert "cheme.aspen-write-adjusted" in rules(result)


def test_worker_stop_is_reported_with_its_entry_line(plant, aspen_run):
    aspen_run(None, Script(clamp={f"{FEED}\\Input\\PRES\\MIXED": 1.0}))
    result = simulate(plant)
    found = next(f for f in result.findings if f.rule == "cheme.aspen-write-adjusted")
    assert found.line == 1 + SIMULATION.splitlines().index(
        r"    - path: \Data\Streams\FEED\Input\PRES\MIXED"
    )
    assert found.message.startswith("Aspen Plus: ")
    assert not (plant / record.RUN_FILE).exists()


# -- refused before any transport ---------------------------------------------------------------


def _protect(root):
    path = root / "process/flowsheet.yaml"
    data = yaml.safe_load(path.read_text())
    s2 = next(s for s in data["streams"] if s["id"] == "S2")
    s2["state"] = {"design": {"temperature": {"value": 600, "provenance": "given", "source": "x"}}}
    path.write_text(yaml.safe_dump(data, sort_keys=False))


def test_protected_target_refuses_before_aspen_starts(plant, aspen_run):
    _, _, control = aspen_run()
    _protect(plant)
    result = simulate(plant)
    assert rules(result) == ["cheme.aspen-mapping-target-protected"]
    assert not control.spawned
    assert result.adapter.status == "refused"
    found = next(f for f in result.findings if f.level == "error")
    assert found.line and found.ids == ["S2"]


def static(root, case="design"):
    process, _ = load(root)
    doc = yaml.safe_load((root / "process/simulation.yaml").read_text())
    config = Simulation.model_validate(doc).aspen
    return aspen.static_findings(ASPEN_PLUS, config, process, None, case)


def test_the_example_mapping_is_clean(plant):
    assert static(plant) == [] and static(plant, None) == []


def _write(index, **values):
    return lambda a: a["writes"][index].update(values)


def _output(index, **values):
    return lambda a: a["outputs"][index].update(values)


def _literal(section, literal):
    section["writes"][0].pop("from")
    section["writes"][0]["literal"] = literal


STATIC = {
    "write basis": (
        _write(3, basis="mass_fraction"),
        "cheme.aspen-mapping-invalid",
        "mass_fraction",
    ),
    "output basis": (_output(3, basis="mass_fraction"), "cheme.aspen-mapping-invalid", "basis"),
    "unknown unit": (_write(0, unit="degC"), "cheme.aspen-unit-unknown", "degC"),
    "wrong dimension": (_write(0, unit="bar"), "cheme.aspen-mapping-invalid", "not a unit"),
    "untrusted node": (
        _output(0, path="\\Data\\Streams\\{stream}\\Output\\STR_MAIN\\TEMP\\MIXED"),
        "cheme.aspen-mapping-invalid",
        "trusts",
    ),
    "wrong quantity": (
        _output(0, path="\\Data\\Streams\\{stream}\\Output\\RES_PRES"),
        "cheme.aspen-mapping-invalid",
        "holds a pressure",
    ),
    "missing component": (
        lambda a: a["components"].pop("AR"),
        "cheme.aspen-mapping-invalid",
        "missing: AR",
    ),
    "duplicate Aspen id": (
        lambda a: a["components"].update(AR="OXYGEN"),
        "cheme.aspen-mapping-invalid",
        "twice",
    ),
    "flow without guard": (_write(2, require=[]), "cheme.aspen-mapping-invalid", "FLOWBASE"),
    "unmapped stream": (
        lambda a: a["mappings"]["streams"].pop("PLAIR"),
        "cheme.aspen-mapping-invalid",
        "no Aspen id",
    ),
    "template without list": (
        _output(0, to={"stream": "S2", "quantity": "temperature"}),
        "cheme.aspen-mapping-invalid",
        "{stream}",
    ),
    "write from empty cell": (
        _write(0, **{"from": {"stream": "S2", "quantity": "temperature"}}),
        "cheme.aspen-mapping-invalid",
        "no authored",
    ),
    "output into a given cell": (
        lambda a: a["outputs"].append(
            {
                "path": "\\Data\\Streams\\FEED\\Output\\RES_TEMP",
                "unit": "C",
                "to": {"stream": "S1", "quantity": "temperature"},
            }
        ),
        "cheme.aspen-mapping-target-protected",
        "S1.temperature in case design is given (site data)",
    ),
    "output twice": (
        lambda a: a["outputs"].append(dict(a["outputs"][0])),
        "cheme.aspen-mapping-invalid",
        "already filled",
    ),
    "compare unknown case": (
        lambda a: a["compare"][0]["against"].update(case="winter"),
        "cheme.aspen-mapping-invalid",
        "no case winter",
    ),
    "literal unit": (
        lambda a: _literal(a, {"value": 25, "unit": "bar", "provenance": "given", "source": "x"}),
        "cheme.aspen-mapping-invalid",
        "does not convert",
    ),
    "literal without unit": (
        lambda a: _literal(a, {"value": 25, "provenance": "given", "source": "x"}),
        "cheme.aspen-mapping-invalid",
        "or neither has",
    ),
    "composition without basis guard": (
        _write(3, require=[]),
        "cheme.aspen-mapping-invalid",
        "guard on BASIS (token MOLE-FRAC)",
    ),
    "composition with the other basis guard": (
        _write(3, require=[{"path": f"{FEED}\\Input\\BASIS\\MIXED", "token": "MASS-FRAC"}]),
        "cheme.aspen-mapping-invalid",
        "guard on BASIS",
    ),
    "sign on a temperature": (_output(0, sign=-1), "cheme.aspen-mapping-invalid", "duty only"),
    "composition guarded on another stream's BASIS": (
        _write(
            3,
            require=[{"path": "\\Data\\Streams\\OTHER\\Input\\BASIS\\MIXED", "token": "MOLE-FRAC"}],
        ),
        "cheme.aspen-mapping-invalid",
        "guard on BASIS (token MOLE-FRAC) of its own stream",
    ),
    "flow guarded on another stream's FLOWBASE": (
        _write(
            2, require=[{"path": "\\Data\\Streams\\OTHER\\Input\\FLOWBASE\\MIXED", "token": "MASS"}]
        ),
        "cheme.aspen-mapping-invalid",
        "FLOWBASE (MASS or MOLE) of its own stream",
    ),
}


def test_guards_and_used_paths_follow_the_stream_template():
    """A ``{stream}`` guard names each stream's own node; another stream's node is no guard."""
    from types import SimpleNamespace

    guard = SimpleNamespace(
        path="\\Data\\Streams\\{stream}\\Input\\BASIS\\MIXED", token="MOLE-FRAC"
    )
    item = SimpleNamespace(require=[guard])
    path = "\\Data\\Streams\\F1\\Input\\FLOW\\MIXED\\N2"
    assert aspen._guarded(item, "F1", path, "BASIS\\MIXED") == ["MOLE-FRAC"]
    assert aspen._guarded(item, "F2", path, "BASIS\\MIXED") == []
    assert aspen._on_stream(guard.path, "F1") == "\\Data\\Streams\\F1\\Input\\BASIS\\MIXED"


@pytest.mark.parametrize("case", STATIC)
def test_static_findings(plant, case):
    change, rule, text = STATIC[case]
    edit(plant, change)
    found = [f for f in static(plant) if f.level == "error"]
    assert any(f.rule == rule and text in f.message for f in found), found


def test_gauge_flowsheet_pressure_is_refused(plant):
    path = plant / "process/flowsheet.yaml"
    path.write_text(path.read_text().replace("pressure: kPa(a)", "pressure: kPa(g)"))
    assert "cheme.aspen-unit-unknown" in {f.rule for f in static(plant)}


def test_validate_reports_static_findings_once_with_lines(plant):
    from chemeascode.project.validate import validate_workspace

    edit(plant, _write(0, unit="degC"))
    report = validate_workspace(Workspace(plant))
    found = [f for f in report.findings if f.rule.startswith("cheme.aspen")]
    assert [f.rule for f in found] == ["cheme.aspen-unit-unknown"], found
    assert found[0].line and found[0].file == "process/simulation.yaml"


# -- the schema ---------------------------------------------------------------------------------


def _refused(change, text):
    data = spec()
    change(data["aspen"])
    with pytest.raises(ValidationError, match=text):
        Simulation.model_validate(data)


@pytest.mark.parametrize(
    ("change", "text"),
    [
        (lambda a: a.update(mode="steady-state"), "aspen.mode follows the simulator"),
        (lambda a: a.update(options={"x": 1}), "takes no options"),
        (lambda a: a.update(release="V99"), "unknown release V99"),
        (lambda a: a.update(input="aspen/air.apw", files=["aspen/air.apw"]), r"\.bkp"),
        (lambda a: a.update(worker="mine"), "worker"),
        (lambda a: a.update(timeout_s=7200), "timeout_s"),
        (lambda a: a.update(timeout_s=15), "timeout_s"),
        (lambda a: a.update(outputs=[]), "outputs"),
        (lambda a: a["writes"][0].update(path="Data\\Streams\\FEED"), "Variable Explorer path"),
        (lambda a: a["writes"][0].update(path="\\Data\\\\Streams"), "empty path segment"),
        (
            lambda a: a["writes"][0].update(
                literal={"value": 1, "provenance": "given", "source": "x"}
            ),
            "exactly one of from and literal",
        ),
        (
            lambda a: a["writes"][0]["from"].update(stream=None, streams=["S1"]),
            "one stream",
        ),
        (
            lambda a: a["compare"][0].update(
                against=None, expect={"value": 1, "unit": "K", "provenance": "given", "source": "x"}
            ),
            "same unit",
        ),
        (lambda a: a["compare"][0].update(tolerance={}), "absolute or relative"),
        (lambda a: a["outputs"][0]["to"].update(stream="S2"), "exactly one of stream"),
    ],
)
def test_schema_refusals(change, text):
    _refused(change, text)


def test_schema_defaults():
    config = Simulation.model_validate(spec()).aspen
    assert config.mode == "steady-state" and config.timeout_s == 900
    assert config.keep_estimates is False and config.worker is None


def test_an_aspen_simulation_may_leave_steps_out_and_nothing_else():
    """Its outlets are the drafted model's boundary feeds (ADR 0112)."""
    assert Simulation.model_validate({**spec(), "exclude": ["H101"]}).exclude == ["H101"]
    with pytest.raises(ValidationError, match="Unsupported fields for aspen-plus: tear_streams"):
        Simulation.model_validate({**spec(), "tear_streams": ["S1"]})


def test_aspen_section_needs_the_aspen_simulator():
    data = spec()
    data["simulator"] = "dwsim"
    with pytest.raises(ValidationError, match="project-worker adapter"):
        Simulation.model_validate(data)


# -- the plan and the adapter -------------------------------------------------------------------


def test_plan_converts_into_aspen_units_and_keys_lines(plant):
    process, _ = load(plant)
    doc = yaml.safe_load(SIMULATION)
    config = Simulation.model_validate(doc).aspen
    from chemeascode.domains.process.simulation.translate import load as load_simulation

    _, sim_doc, _ = load_simulation(plant)
    plan = aspen.build_plan(config, process, "design", sim_doc)
    assert plan["schema"] == "cheme/aspen-plan/v1"
    assert plan["progid"] == "Apwn.Document.40.0" and plan["file_version_prefix"] == "40."
    assert plan["components"] == ["NITROGEN", "OXYGEN", "ARGON"]
    temp = plan["writes"][0]
    assert temp["value"] == pytest.approx(25.0) and temp["unit"] == "C"
    assert temp["used"]["path"] == f"{FEED}\\Output\\RES_TEMP"
    assert temp["used"]["unit"] == "C" and temp["used"]["expected"] == temp["value"]
    flow = plan["writes"][2]
    assert flow["used"]["path"] == f"{FEED}\\Output\\RES_MASSFLOW"
    assert flow["require"] == [{"path": f"{FEED}\\Input\\FLOWBASE\\MIXED", "token": "MASS"}]
    assert [w["value"] for w in plan["writes"][3:]] == [0.7812, 0.2096, 0.0092]
    assert len(plan["outputs"]) == 4 * 3 + 4 * 3

    # Aspen uses each written fraction over their sum: the used check expects that (ADR 0112)
    value = aspen._value

    def off_by_one_percent(doc, units, stream, case, quantity, component=None):
        got = value(doc, units, stream, case, quantity, component)
        return got * 1.01 if quantity == "composition" else got

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(aspen, "_value", off_by_one_percent)
        writes = aspen.build_plan(config, process, "design", sim_doc)["writes"][3:]
    assert [w["value"] for w in writes] == pytest.approx([0.789012, 0.211696, 0.009292])
    assert [w["used"]["expected"] for w in writes] == pytest.approx([0.7812, 0.2096, 0.0092])
    first = plan["outputs"][0]
    assert first["key"] == "outputs[0]/S2" and first["stream"] == "HOT"
    assert first["target_unit"] == "K"
    assert plan["lines"]["writes[1]"] == 1 + SIMULATION.splitlines().index(
        r"    - path: \Data\Streams\FEED\Input\PRES\MIXED"
    )
    json.dumps(plan, allow_nan=False)


def test_used_unit_and_tolerance_are_honoured(plant):
    edit(
        plant,
        _write(
            0,
            used={
                "path": "\\Data\\Streams\\FEED\\Output\\RES_TEMP",
                "unit": "K",
                "tolerance": {"absolute": 0.5},
            },
        ),
    )
    process, _ = load(plant)
    doc = yaml.safe_load((plant / "process/simulation.yaml").read_text())
    config = Simulation.model_validate(doc).aspen
    used = aspen.build_plan(config, process, "design")["writes"][0]["used"]
    assert used["unit"] == "K" and used["expected"] == pytest.approx(298.15)
    assert used["absolute"] == 0.5


def test_mole_flow_guard_chooses_the_used_node():
    data = spec()
    data["aspen"]["writes"][2]["require"][0]["token"] = " mole "
    data["aspen"]["writes"][2]["unit"] = "kmol/hr"
    config = Simulation.model_validate(data).aspen
    entries, _ = aspen.expand(config)
    assert aspen._default_used(entries[2].paths[None], entries[2].item, entries[2].native) == (
        f"{FEED}\\Output\\RES_MOLEFLOW",
        "kmol/hr",
    )


@pytest.mark.parametrize(
    ("code", "results", "kind"),
    [
        (8321, True, "ok"),
        (8321, False, "ok"),
        (1, True, "failed"),
        (8324, True, "warning"),
        (8324, False, "failed"),
        (8324, None, "failed"),
        (2105410, True, "failed"),
        (8321 | 16, True, "failed"),
        (None, True, "failed"),
        (8321.0, True, "failed"),
        ("8321", True, "failed"),
    ],
)
def test_classify(code, results, kind):
    plan = {"status_codes": {"8321": "ok", "8324": "warning"}, "results_incompatible_bit": 16}
    assert classify(code, results, plan) == kind


def test_rules_pass_through_and_others_are_generic():
    assert ASPEN_PLUS.finding_rule("cheme.aspen-write-adjusted") == "cheme.aspen-write-adjusted"
    assert ASPEN_PLUS.finding_rule("cheme.not-ours") == "cheme.process-worker"
    assert ASPEN_PLUS.finding_rule(None) == "cheme.process-worker"


def test_aspen_names_and_units():
    assert aspen.aspen_unit("C") == "°C" and aspen.aspen_unit("bar") == "bar(a)"
    # the ENG set, checked against Aspen's own conversion (verify-live item 12)
    assert aspen.aspen_unit("F") == "degF" and aspen.aspen_unit("psia") == "psi(a)"
    assert convert_units(400.0, aspen.aspen_unit("F"), "K") == pytest.approx(477.594444)
    assert convert_units(315.0, aspen.aspen_unit("psia"), "Pa(a)") == pytest.approx(2171848.55)
    assert convert_units(13322.3919, aspen.aspen_unit("lb/hr"), "kg/s") == pytest.approx(1.67859315)
    assert convert_units(1409996.63, aspen.aspen_unit("Btu/hr"), "W") == pytest.approx(413229.221)
    assert convert_units(11.8610276, aspen.aspen_unit("tonne/hr"), "kg/s") == pytest.approx(
        3.2947299
    )
    # the pound-mole is the same avoirdupois pound in kmol
    assert convert_units(3600.0, aspen.aspen_unit("lbmol/hr"), "kmol/s") == pytest.approx(
        0.45359237
    )
    with pytest.raises(KeyError):
        aspen.aspen_unit("psig")
    assert aspen.tokens_equal(" mass ", "MASS") and not aspen.tokens_equal(1, "1")


def test_backend_flags_and_maturity(plant):
    backend = BACKENDS["aspen-plus"]
    assert backend.molecular and not backend.translates
    assert BACKENDS["qsdsan"].molecular is False and BACKENDS["dwsim"].translates
    from chemeascode.project.maturity import maturity_report

    reqs = {r.id: r for r in maturity_report(plant).requirements}
    assert reqs["predictive.property-package"].status == "unsupported"
    assert "not yet recorded by a run" in reqs["predictive.property-package"].detail


def test_maturity_names_the_recorded_property_method(plant, aspen_run):
    assert not rules(simulate(plant))
    from chemeascode.project.maturity import maturity_report

    reqs = {r.id: r for r in maturity_report(plant).requirements}
    assert "PENG-ROB" in reqs["predictive.property-regime"].detail


def test_the_schema_modules_import_on_their_own():
    """Each import starts a fresh interpreter: no module may need another imported first."""
    import subprocess

    for module in ("aspen_schema", "schema", "worker_schema", "aspen", "backends"):
        name = f"chemeascode.domains.process.simulation.{module}"
        done = subprocess.run(
            [sys.executable, "-c", f"import {name}"], capture_output=True, text=True, check=False
        )
        assert done.returncode == 0, (name, done.stderr[-2000:])


def test_recycle_follows_the_flowsheet_topology():
    loop = Path(__file__).resolve().parents[1] / "examples/process-purge-loop"
    process, _ = load(loop)
    assert aspen.recycle(process) == ["S2", "S3", "S5"]
    # a loop through a step the simulation leaves out, or its block, is no loop of the model
    assert aspen.recycle(process, ["R1"]) == []
    assert aspen.recycle(process, ["RXN"]) == []
    # the plan reads exclude: from the YAML node the simulation file loads as
    node = yaml.compose("schema: cheme/simulation/v1\nexclude: [R1, X1]\n")
    assert aspen._excluded(node) == ["R1", "X1"]
    assert aspen._excluded({"exclude": ["R1"]}) == ["R1"]
    assert aspen._excluded(yaml.compose("kind: simulation\n")) == [] == aspen._excluded(None)
    process, _ = load(EXAMPLE)
    assert aspen.recycle(process) == []


def test_worker_lines_are_trusted_only_from_adapters_that_key_them():
    from types import SimpleNamespace

    from chemeascode.domains.process.simulation.worker_adapters import ProjectAdapter
    from chemeascode.domains.process.simulation.worker_run import _worker_findings

    response = SimpleNamespace(
        findings=[{"level": "error", "rule": "x", "message": "m", "line": 5}]
    )
    assert _worker_findings(response, ASPEN_PLUS)[0].line == 5
    assert _worker_findings(response, ProjectAdapter("t", "Test"))[0].line is None


def test_the_guide_example_is_a_valid_aspen_section():
    import re

    guide = Path(__file__).resolve().parents[1] / "docs/framework/aspen.md"
    block = re.findall(r"```yaml\n(.*?)```", guide.read_text(encoding="utf-8"), re.S)[0]
    config = Simulation.model_validate(yaml.safe_load(block)).aspen
    assert config.writes and config.outputs and config.compare
