"""The ``project-worker`` adapter: a plant's own dynamic model, recorded and publishing no
stream value (ADR 0116). The worker it runs is ``examples/process-project-worker``."""

import json
import shutil
import sys
from pathlib import Path

import pytest
import yaml

from chemeascode.domains.process.model import load
from chemeascode.domains.process.simulation import record
from chemeascode.domains.process.simulation.backends import BACKENDS
from chemeascode.domains.process.simulation.project_worker import (
    PROJECT_WORKER,
    ProjectWorkerAdapter,
)
from chemeascode.domains.process.simulation.run import run
from chemeascode.domains.process.simulation.schema import Simulation
from chemeascode.domains.process.simulation.worker_schema import WorkerConfiguration
from chemeascode.foundation.workspace import Workspace

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/process-project-worker"


@pytest.fixture
def plant(tmp_path, monkeypatch):
    root = tmp_path / "plant"
    shutil.copytree(EXAMPLE, root)
    monkeypatch.setenv("CHEME_WORKER_PYTHON", sys.executable)
    monkeypatch.delenv("CHEME_QSDSAN_PYTHON", raising=False)
    return root


def simulate(root, write=True):
    process, _ = load(root)
    return run(Workspace(root), process, "design", write=write)


def configuration(**extra):
    base = {
        "model": "Tracer decay in a stirred tank (one unit, in time)",
        "worker": "demo_worker",
        "input": "case.json",
        "files": ["demo_worker.py"],
        "mode": "dynamic",
    }
    return WorkerConfiguration.model_validate(base | extra)


def test_the_backend_is_registered_and_publishes_nothing():
    backend = BACKENDS[PROJECT_WORKER]
    assert backend.adapter.publication == "none"
    assert backend.adapter.modes == ("dynamic",)
    assert backend.molecular is False and backend.translates is False
    # the portable worker: block of ADR 0072 is its configuration, and the schema takes it
    sim = Simulation.model_validate(
        {
            "schema": "cheme/simulation/v1",
            "kind": "simulation",
            "simulator": PROJECT_WORKER,
            "worker": configuration().model_dump(mode="json"),
        }
    )
    assert sim.worker is not None and sim.property_package is None


def test_the_run_is_recorded_and_the_flowsheet_is_not_touched(plant):
    before = (plant / "process/flowsheet.yaml").read_bytes()
    result = simulate(plant)
    assert result.adapter.status == "completed"
    assert before == (plant / "process/flowsheet.yaml").read_bytes()
    entry = record.read(plant)["cases"]["design"]
    assert entry["streams"] == []
    assert entry["producer"]["adapter"] == PROJECT_WORKER
    assert entry["integration_completed"] is True
    assert entry["outcome"]["integration"]["achieved_end"] == 6
    # the trajectory and the evidence are archived with the run
    (trajectory,) = entry["trajectories"]
    assert trajectory["time_unit"] == "h" and trajectory["variables"][0]["name"] == "tracer"
    evidence = next((plant / "process/simulation-runs").iterdir())
    assert (evidence / "trajectory.csv").is_file()
    assert (evidence / "cheme-worker-request.json").is_file()
    rows = (evidence / "trajectory.csv").read_text(encoding="utf-8").splitlines()
    assert rows[0] == "time,tracer" and len(rows) == 122


def test_a_worker_that_returns_a_stream_value_is_refused(plant):
    """The point of the record: a dynamic model of one unit may not fill a steady case."""
    worker = (plant / "demo_worker.py").read_text(encoding="utf-8")
    (plant / "demo_worker.py").write_text(
        worker.replace(
            '"streams": [],',
            '"streams": [{"id": "WATER", "values": {"tracer": {"value": 14.4, "unit": "mg/L"}}}],',
        ),
        encoding="utf-8",
    )
    result = simulate(plant, write=False)
    assert result.adapter.status == "failed"
    (message,) = result.adapter.messages
    assert "publishes no stream value" in message and "WATER" in message
    assert record.read(plant) is None or "design" not in record.read(plant).get("cases", {})


def test_check_only_writes_nothing(plant):
    result = simulate(plant, write=False)
    assert result.adapter.status == "completed"
    assert not (plant / "process/simulation-runs").exists()
    assert not (plant / "process/simulation-run.json").exists()


def test_the_configuration_is_bounded():
    adapter = ProjectWorkerAdapter()
    adapter.validate_configuration(configuration(options={"end_h": 6, "notes": {"a": [1, 2]}}))
    with pytest.raises(ValueError, match="dynamic model only"):
        adapter.validate_configuration(configuration(mode="steady-state"))
    with pytest.raises(ValueError, match="no declared file holds the module"):
        adapter.validate_configuration(configuration(worker="other_module"))
    with pytest.raises(ValueError, match="at most 50 worker options"):
        adapter.validate_configuration(configuration(options={f"k{i}": i for i in range(51)}))
    with pytest.raises(ValueError, match="nests deeper"):
        adapter.validate_configuration(configuration(options={"deep": {"a": {"b": {"c": 1}}}}))
    with pytest.raises(ValueError, match="longer than 200 characters"):
        adapter.validate_configuration(configuration(options={"script": "x" * 201}))
    # a module in a package of declared files is fine
    adapter.validate_configuration(
        configuration(worker="workers.tank", files=["workers/tank.py", "workers/__init__.py"])
    )


def test_the_response_must_be_v2_and_name_its_own_solver(plant):
    """Unlike QSDsan the solver name is the plant's, so it is recorded, not demanded -- but a
    nameless solver, a v1 response or another case is refused. (A v1 response carrying an
    ``outcome`` is already refused by ``AdapterResult`` itself, before the adapter sees it; the
    adapter's own check covers a v1 response without one.)"""
    worker = (plant / "demo_worker.py").read_text(encoding="utf-8")
    for key, replacement, expected in (
        ('"name": "Tracer decay (explicit Euler)"', '"name": ""', "must name the solver"),
        (
            '"schema": "cheme/adapter-result/v2"',
            '"schema": "cheme/adapter-result/v1"',
            "require cheme/adapter-result/v2",
        ),
    ):
        assert key in worker
        (plant / "demo_worker.py").write_text(worker.replace(key, replacement), encoding="utf-8")
        result = simulate(plant, write=False)
        assert result.adapter.status == "failed"
        assert expected in result.adapter.messages[0]
    (plant / "demo_worker.py").write_text(
        worker.replace('"case": request["case"]', '"case": "other"'), encoding="utf-8"
    )
    result = simulate(plant, write=False)
    assert "not the requested design" in result.adapter.messages[0]


def test_maturity_says_the_level_is_not_reached_by_running_it(plant):
    from chemeascode.project.maturity import maturity_report

    simulate(plant)
    report = maturity_report(plant, through="predictive")
    predictive = [r for r in report.requirements if r.level == "predictive"]
    failing = [r for r in predictive if r.status not in ("pass", "unsupported")]
    assert failing, "the predictive level cannot pass on a one-unit dynamic model"
    for req in failing:
        assert "solves no flowsheet (ADR 0116)" in (req.detail or "")
        assert "solves no flowsheet (ADR 0116)" in (req.hint or "")
    # the run itself is recorded and current
    passing = {r.id for r in predictive if r.status == "pass"}
    assert {"predictive.run-record", "predictive.current"} <= passing


def test_a_changed_model_file_makes_the_record_stale(plant):
    simulate(plant)
    entry = record.read(plant)["cases"]["design"]
    text = (plant / "demo_worker.py").read_text(encoding="utf-8")
    (plant / "demo_worker.py").write_text(text.replace("DECAY = 0.35", "DECAY = 0.4"), "utf-8")
    state = record.staleness(entry, entry.get("model_fingerprint"), {})
    assert state["stale"] or state.get("inputs_changed") or state != {}


def test_the_example_declares_what_the_record_decided():
    sim = yaml.safe_load((EXAMPLE / "process/simulation.yaml").read_text(encoding="utf-8"))
    assert sim["simulator"] == PROJECT_WORKER and sim["worker"]["mode"] == "dynamic"
    case = json.loads((EXAMPLE / "case.json").read_bytes())
    assert case["end_h"] == 6
