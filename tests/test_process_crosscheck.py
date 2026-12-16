"""``cheme process crosscheck``: a case solved again by a second simulator in a copy of the
plant and compared with the plant's values (ADR 0110). The second simulator is stood in for:
the runner writes a run record in the copy as ``cheme process simulate --fill`` would."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from chemeascode.domains.process.simulation import record
from chemeascode.domains.process.simulation.crosscheck import (
    _describe,
    _flagged,
    boundary_streams,
    check_crosscheck,
    clear_calculated,
    model_file,
    record_crosscheck,
    record_file,
    report_file,
)
from chemeascode.domains.process.simulation.run import PropsResult
from chemeascode.foundation.findings import Finding
from chemeascode.interfaces.cli import app

EXAMPLE = Path(__file__).parent.parent / "examples" / "process-simulation"
LABEL = "second"


@pytest.fixture
def plant(tmp_path, monkeypatch):
    root = tmp_path / "plant"
    shutil.copytree(EXAMPLE, root)
    flowsheet = root / "process/flowsheet.yaml"
    data = yaml.safe_load(flowsheet.read_text(encoding="utf-8"))
    s2 = next(s for s in data["streams"] if s["id"] == "S2")
    s2.setdefault("state", {})["design"] = {
        "temperature": {
            "value": 400.0,
            "provenance": "calculated",
            "source": "first simulator",
            "origin": "simulated",
        },
        "pressure": {"value": 500.0, "provenance": "given", "source": "design basis"},
    }
    flowsheet.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    shutil.copyfile(root / "process/simulation.yaml", root / model_file(LABEL))
    record.write(
        root,
        {
            "case": "design",
            "simulator": {"name": "dwsim", "version": "9", "method": "PR"},
            "model_fingerprint": "plant-fp",
            "run_at": "2026-12-01T00:00:00Z",
            "converged": True,
            "status": "converged",
            "streams": [],
        },
    )
    for name in ("USERNAME", "USER", "COMPUTERNAME"):
        monkeypatch.delenv(name, raising=False)
    return root


def _runner(seen):
    """A second simulator: S1 at 300 K, S2 at 410 K and 480 kPa, S1's flow 2 % higher."""

    def run(workspace, process, case, *, write):
        root = workspace.root
        seen["copy"] = root
        seen["flowsheet"] = yaml.safe_load((root / "process/flowsheet.yaml").read_text("utf-8"))
        seen["simulation"] = (root / "process/simulation.yaml").read_text("utf-8")
        record.write(
            root,
            {
                "case": case,
                "simulator": {"name": "other", "version": "1.0", "method": "PR"},
                "model_fingerprint": "second-fp",
                "converged": True,
                "status": "converged",
                "tool": "test",
                "streams": [
                    {
                        "id": "S1",
                        "values": {
                            "temperature": {"value": 300.0, "unit": "K"},
                            "flow": {"value": 1020.0, "unit": "kg/h"},
                            "composition": {
                                "basis": "mole_fraction",
                                "values": {"N2": 0.80, "O2": 0.19, "AR": 0.01},
                            },
                        },
                    },
                    {
                        "id": "S2",
                        "values": {
                            "temperature": {"value": 410.0, "unit": "K"},
                            "pressure": {"value": 4.8, "unit": "bar(a)"},
                        },
                    },
                ],
            },
        )
        found = PropsResult()
        found.findings.append(
            Finding("process/simulation.yaml", "warning", "cheme.x", f"ran in {root}")
        )
        return found

    return run


def test_clear_calculated_keeps_authored_values_and_boundary_streams():
    calc = {"provenance": "calculated"}
    data = {
        "streams": [
            {
                "id": "S",
                "state": {
                    "design": {
                        "temperature": {"value": 1, **calc, "origin": "simulated"},
                        "pressure": {"value": 2, "provenance": "given"},
                        "flow": {"value": 3, **calc},  # propagate's, inside: cleared too
                    },
                    "other": {"temperature": {"value": 1, **calc}},
                },
            },
            # a boundary feed from an excluded step: its values are the simulators' input
            {"id": "B", "state": {"design": {"flow": {"value": 3, **calc}}}},
        ]
    }
    assert clear_calculated(data, "design", {"B"}) == 2
    state = data["streams"][0]["state"]
    assert set(state["design"]) == {"pressure"} and "temperature" in state["other"]
    assert "flow" in data["streams"][1]["state"]["design"]


def test_boundary_streams_come_from_excluded_steps(plant):
    from chemeascode.domains.process.model import load as load_process
    from chemeascode.domains.process.simulation.schema import Simulation

    head = {"schema": "cheme/simulation/v1", "kind": "simulation", "simulator": "dwsim"}
    process, _ = load_process(plant)
    first = next(s for s in process.flowsheet.streams if s.id == "S2")
    start, _ = process.ends(first)
    sim = Simulation.model_validate({**head, "exclude": [start.node]})
    assert "S2" in boundary_streams(process, sim)
    # an energy stream from an excluded step is the duty of the unit it enters, not a feed
    energy = [s for s in process.flowsheet.streams if getattr(s, "kind", "") == "energy"]
    assert energy
    every = [n.id for n in process.flowsheet.steps]
    kept = boundary_streams(process, Simulation.model_validate({**head, "exclude": every}))
    assert kept and not kept & {s.id for s in energy}
    assert boundary_streams(process, Simulation.model_validate(head)) == set()


def test_record_compares_the_second_run_with_the_plant(plant):
    seen: dict = {}
    result = record_crosscheck(plant, "design", LABEL, runner=_runner(seen))
    assert not [f for f in result.findings if f.level == "error"], result.findings
    # the copy: the second file is its simulation, the calculated value is cleared
    assert seen["simulation"] == (plant / model_file(LABEL)).read_text("utf-8")
    s2 = next(s for s in seen["flowsheet"]["streams"] if s["id"] == "S2")
    assert "temperature" not in s2["state"]["design"] and "pressure" in s2["state"]["design"]
    # the plant is untouched but for the two generated files
    assert result.written == [record_file(LABEL), report_file(LABEL)]
    assert not (plant / "process/simulation-run.json").read_text("utf-8").count("second-fp")
    data = json.loads((plant / record_file(LABEL)).read_text("utf-8"))
    entry = data["cases"]["design"]
    assert data["schema"] == "cheme/simulation-crosscheck/v1"
    assert entry["simulator"]["name"] == "other"
    assert entry["plant_run"]["model_fingerprint"] == "plant-fp"
    assert model_file(LABEL) in entry["inputs"]["fingerprints"]
    rows = {(r["stream"], r["quantity"], r.get("component")): r for r in entry["values"]}
    assert rows[("S1", "temperature", None)]["difference"] == pytest.approx(1.85)
    assert rows[("S1", "flow", None)]["relative"] == pytest.approx(0.02)
    assert rows[("S1", "composition", "N2")]["difference"] == pytest.approx(0.0188)
    # S2's temperature was calculated in the plant: still the reference it is compared with
    assert rows[("S2", "temperature", None)]["provenance"] == "calculated"
    assert rows[("S2", "pressure", None)]["plant"] == pytest.approx(500.0)
    assert rows[("S2", "pressure", None)]["crosscheck"] == pytest.approx(480.0)
    assert entry["summary"]["composition"]["largest"]["component"] == "O2"
    # the second run's findings name the second file and never the temporary copy
    worker = next(f for f in entry["findings"] if f["rule"] == "cheme.x")
    assert worker["file"] == model_file(LABEL)
    assert str(seen["copy"]) not in json.dumps(data)
    text = (plant / report_file(LABEL)).read_text("utf-8")
    assert "# Cross-check `second`" in text and "| S2 | 400 / 410 | 500 / 480 |" in text


def _fraction(plant: float, crosscheck: float) -> dict:
    return {
        "stream": "S11",
        "quantity": "composition",
        "component": "BIPH",
        "unit": "1",
        "provenance": "calculated",
        "plant": plant,
        "crosscheck": crosscheck,
        "difference": crosscheck - plant,
        "relative": (crosscheck - plant) / plant if plant else None,
    }


def test_a_small_fraction_is_listed_when_it_differs_by_a_large_share():
    # hda-1's reactor effluent: 65 % more biphenyl, far below 0.01 in absolute terms (ADR 0113)
    row = _fraction(0.000942, 0.00155)
    assert _flagged(row)
    assert "(+64.5 % of the plant's)" in _describe(row)
    assert _flagged(_fraction(0.0, 0.002))
    assert "(next to none in the plant)" in _describe(_fraction(0.0, 0.002))
    assert "(next to none in the plant)" in _describe(_fraction(9.8e-10, 0.0062))
    assert not _flagged(_fraction(0.000942, 0.0011))  # +17 %: within the share
    assert not _flagged(_fraction(0.0002, 0.0008))  # +300 %, but a trace in both runs
    assert _flagged(_fraction(0.5, 0.52)) and not _flagged(_fraction(0.5, 0.505))


def test_record_needs_a_plant_run(plant):
    (plant / record.RUN_FILE).unlink()
    result = record_crosscheck(plant, "design", LABEL, runner=_runner({}))
    assert [f.rule for f in result.findings] == ["cheme.process-crosscheck-no-plant-run"]
    assert not (plant / record_file(LABEL)).exists()


def test_record_refuses_a_file_naming_the_user(plant, monkeypatch):
    monkeypatch.setenv("USERNAME", "someone")
    path = plant / model_file(LABEL)
    path.write_text(path.read_text("utf-8") + "# saved by SomeOne\n", encoding="utf-8")
    seen: dict = {}
    result = record_crosscheck(plant, "design", LABEL, runner=_runner(seen))
    assert [f.rule for f in result.findings] == ["cheme.process-crosscheck-identity"]
    assert not seen


def test_check_reports_missing_current_and_stale_records(plant):
    rules = [f.rule for f in check_crosscheck(plant, "design", LABEL).findings]
    assert rules == ["cheme.process-crosscheck-missing-record"]
    record_crosscheck(plant, "design", LABEL, runner=_runner({}))
    found = check_crosscheck(plant, "design", LABEL).findings
    assert not [f for f in found if f.level != "info"]
    # S1's flow (+2 %) is not listed; N2's fraction (+0.019) and S2's temperature (+10 K) are
    listed = {(f.ids[0], f.message.split(": ")[2].split(" ")[0]) for f in found}
    assert listed == {("S1", "composition"), ("S2", "temperature")}
    path = plant / model_file(LABEL)
    path.write_text(path.read_text("utf-8") + "\n", encoding="utf-8")
    stale = [f for f in check_crosscheck(plant, "design", LABEL).findings if f.level == "warning"]
    assert [f.rule for f in stale] == ["cheme.process-crosscheck-stale"]
    assert model_file(LABEL) in stale[0].message


def test_check_follows_the_plant_run(plant):
    record_crosscheck(plant, "design", LABEL, runner=_runner({}))
    entry = record.entry_of(record.read(plant), "design")
    record.write(plant, {**entry, "model_fingerprint": "changed"})
    stale = [f for f in check_crosscheck(plant, "design", LABEL).findings if f.level == "warning"]
    assert [f.rule for f in stale] == ["cheme.process-crosscheck-stale"]
    assert record.RUN_FILE in stale[0].message


def test_a_bad_label_or_missing_file_is_refused(plant):
    assert [f.rule for f in check_crosscheck(plant, "design", "Bad_Label").findings] == [
        "cheme.process-crosscheck-label"
    ]
    assert [f.rule for f in check_crosscheck(plant, "design", "absent").findings] == [
        "cheme.process-crosscheck-missing"
    ]


def test_cli_check(plant, monkeypatch):
    monkeypatch.chdir(plant)
    runner = CliRunner()
    missing = runner.invoke(app, ["process", "crosscheck", LABEL, "--check"])
    assert missing.exit_code == 1, missing.output
    assert "cheme.process-crosscheck-missing-record" in missing.output
    record_crosscheck(plant, "design", LABEL, runner=_runner({}))
    current = runner.invoke(app, ["process", "crosscheck", LABEL, "--check"])
    assert current.exit_code == 0, current.output
    assert "process/simulation-run.second.json: case design" in current.output
    neither = runner.invoke(app, ["process", "crosscheck", LABEL])
    assert neither.exit_code == 2


def _status_plan(tolerate: bool) -> dict:
    from chemeascode.domains.process.simulation import aspen

    return {
        "status_codes": {str(k): v for k, v in aspen.STATUS_CODES.items()},
        "results_incompatible_bit": aspen.RESULTS_INCOMPATIBLE,
        "status_only_convergence": aspen.STATUS_ONLY_CONVERGENCE,
        "recycle": [],
        "outputs": [],
        "tolerate_block_errors": tolerate,
    }


@pytest.mark.parametrize(
    ("kind", "has_results", "tolerate", "converged", "level"),
    [
        ("block", True, False, False, "error"),  # the plant's own run: refused
        ("block", True, True, True, "warning"),  # a cross-check: recorded, flagged
        ("block", None, True, False, "error"),  # no results to compare
        ("design-spec", True, True, False, "error"),  # only unit blocks
    ],
)
def test_a_block_with_errors_and_results_is_a_warning_only_in_a_crosscheck(
    kind, has_results, tolerate, converged, level
):
    from chemeascode.domains.process.simulation import aspen

    block = {
        "kind": kind,
        "path": "\\Data\\Blocks\\C1",
        "code": 8352,
        "has_results": has_results,
        "messages": ["MINIMUM REFLUX IS LESS THAN 0.  RESET TO .1"],
    }
    findings: list = []
    ok = aspen._convergence(
        {"blocks": [block], "convergence": []}, _status_plan(tolerate), findings, {}
    )
    assert ok is converged
    assert [f["level"] for f in findings if "C1" in f["message"]] == [level]
    assert aspen.TOLERATE_BLOCK_ERRORS.get() is False  # simulate never tolerates


def test_a_crlf_checkout_reads_as_current(plant):
    record_crosscheck(plant, "design", LABEL, runner=_runner({}))
    path = plant / model_file(LABEL)
    path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    found = check_crosscheck(plant, "design", LABEL).findings
    assert not [f for f in found if f.level != "info"]
