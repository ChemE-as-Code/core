"""``cheme process rigorous-spec``: the rigorous column a shortcut column becomes (ADR 0118)."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from typer.testing import CliRunner

from chemeascode.domains.process.model import load as load_process
from chemeascode.domains.process.simulation.rigorous_spec import RULE, propose, text
from chemeascode.interfaces.cli import app

EXAMPLE = Path(__file__).parent.parent / "examples" / "process-simulation"


@pytest.fixture(scope="module")
def process():
    return load_process(EXAMPLE)[0]


def _model(condenser="total", reflux=1.5):
    return {
        "units": [
            {
                "id": "C1",
                "type": "shortcut_column",
                "inlets": ["S1"],
                "outlets": ["S2", "S3"],
                "spec": {
                    "light_key": "N2",
                    "heavy_key": "O2",
                    "light_key_in_bottoms": 0.01,
                    "heavy_key_in_distillate": 0.005,
                    "reflux_ratio": reflux,
                    "condenser": condenser,
                },
            }
        ],
        # the feed is the model's (no result of the run): 100 kmol/h of air by mass
        "streams": [
            {
                "id": "S1",
                "kind": "material",
                "feed": {
                    "mole_fractions": {"N2": 0.79, "O2": 0.21},
                    "mass_flow_kg_s": 100 * (0.79 * 28.014 + 0.21 * 31.998) / 3600,
                },
            }
        ],
    }


def _entry(stages=20.0, rmin=1.0):
    def stream(sid, kmol_h, n2):
        return {
            "id": sid,
            "values": {
                "flow": {"value": kmol_h, "unit": "kmol/h"},
                "composition": {"basis": "mole_fraction", "values": {"N2": n2, "O2": 1 - n2}},
            },
        }

    return {
        "run_at": "2026-12-19T00:00:00Z",
        "units": [{"id": "C1", "results": {"stages": stages, "min_reflux": rmin}}],
        "streams": [stream("S2", 79.0, 0.995), stream("S3", 21.0, 0.01)],
    }


def test_the_proposal_takes_stages_feed_stage_reflux_and_bottoms_flow(process):
    p = propose(process, _model(), _entry(), "C1", case="design")
    assert p.ok, p.findings
    spec = p.spec
    assert spec["unit"] == "distillation_column"
    assert spec["stages"] == math.ceil(1.1 * 20.0) + 1 == 23
    # Kirkbride: (zHK/zLK (xB,LK/xD,HK)^2 B/D)^0.206 over the 22 stages below the condenser
    ratio = ((0.21 / 0.79) * (0.01 / 0.005) ** 2 * (21 / 79)) ** 0.206
    assert spec["feed_stage"] == 2 + round(22 * ratio / (1 + ratio))
    assert spec["condenser_spec"] == {"reflux_ratio": 1.5}
    assert spec["reboiler_spec"]["flow"]["value"] == 21.0
    assert spec["reboiler_spec"]["flow"]["unit"] == "kmol/h"
    assert "light_key" in p.remove and "reflux_ratio" in p.remove
    out = text(p)
    assert out.startswith("# stages 23: ceil(1.1 x 20 Gilliland stages")
    assert "specs:\n  C1:\n    unit: distillation_column\n    stages: 23\n" in out


def test_a_reflux_near_the_minimum_is_warned_and_can_be_given(process):
    near = propose(process, _model(reflux=1.02), _entry(rmin=1.0), "C1", case="design")
    assert [f.level for f in near.findings] == ["warning"]
    assert "within 5 % of the shortcut's minimum" in near.findings[0].message
    given = propose(
        process, _model(reflux=1.02), _entry(rmin=1.0), "C1", case="design", reflux_ratio=1.4
    )
    assert given.findings == [] and given.spec["condenser_spec"] == {"reflux_ratio": 1.4}


@pytest.mark.parametrize(
    ("model", "entry", "unit", "says"),
    [
        (_model(condenser="partial"), _entry(), "C1", "vapour distillate"),
        (_model(), None, "C1", "no run of case design"),
        (_model(), _entry(stages=None), "C1", "no stage count"),
        (_model(), _entry(), "C9", "not a simulated unit"),
    ],
)
def test_what_cannot_be_proposed_is_refused(process, model, entry, unit, says):
    p = propose(process, model, entry, unit, case="design")
    assert not p.ok
    assert [f.rule for f in p.findings] == [RULE] and says in p.findings[0].message


def test_cli_says_when_the_case_has_no_shortcut_column(monkeypatch):
    monkeypatch.chdir(EXAMPLE)
    result = CliRunner().invoke(app, ["process", "rigorous-spec"])
    assert result.exit_code == 0, result.output
    assert "has no shortcut column" in result.output
