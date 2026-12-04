"""The simulator decision gate: dwsim is the default when the user does not name a backend,
and every simulate run reminds (`cheme.process-sim-simulator-unconfirmed`) until the choice
is recorded in `simulator_selection` (who confirmed it, and why)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from chemeascode.domains.process.model import load as load_process
from chemeascode.domains.process.simulation.translate import load, translate
from chemeascode.foundation.workspace import Workspace

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture
def plant(tmp_path):
    shutil.copytree(EXAMPLES / "process-simulation", tmp_path / "plant")
    return Workspace(tmp_path / "plant")


def _translate(ws: Workspace):
    process, _ = load_process(ws.root)
    sim, doc, found = load(ws.root)
    assert not found
    return translate(process, sim, doc, process.flowsheet.default_case())


def _edit(ws: Workspace, edit) -> None:
    file = ws.root / "process/simulation.yaml"
    data = yaml.safe_load(file.read_text())
    edit(data)
    file.write_text(yaml.safe_dump(data, sort_keys=False))


def _rule(out, rule):
    return [f for f in out.findings if f.rule == f"cheme.process-{rule}"]


def test_the_default_is_reminded_until_confirmed(plant):
    out = _translate(plant)
    [finding] = _rule(out, "sim-simulator-unconfirmed")
    assert finding.level == "info" and out.model is not None
    assert "default" in finding.message and "dwsim" in finding.message
    assert finding.file == "process/simulation.yaml" and finding.line
    assert "simulator_selection" in finding.hint


def test_a_recorded_confirmation_closes_the_gate(plant):
    _edit(
        plant,
        lambda d: d.update(
            simulator_selection={
                "confirmed_by": "the user, 2026-11-20, in conversation",
                "reason": "no Aspen licence on this machine",
            }
        ),
    )
    out = _translate(plant)
    assert not _rule(out, "sim-simulator-unconfirmed")
    assert out.model is not None


def test_an_empty_record_still_reminds(plant):
    _edit(plant, lambda d: d.update(simulator_selection={"reason": "pending"}))
    [finding] = _rule(_translate(plant), "sim-simulator-unconfirmed")


def test_a_chosen_aspen_needs_its_record_too(plant):
    _edit(plant, lambda d: d.update(simulator="aspen"))
    [finding] = _rule(_translate(plant), "sim-simulator-unconfirmed")
    assert "aspen" in finding.message and "not the default" in finding.message
