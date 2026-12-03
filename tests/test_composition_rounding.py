"""The fractions propagate and simulate write sum to 1 within the BFD/PFD export's tolerance
(core#418): each is rounded to six significant digits, and where that moves a composition's sum
by 1e-6 (pyDEXPI's ``pydexpi_composition_fractions``), the fractions with the largest remainders
are rounded the other way, none further than one unit in its sixth digit from its exact value."""

from __future__ import annotations

import math
import random
from pathlib import Path

import pytest
import yaml
from pydexpi.pydexpi_classes.pydexpi_classes import PhysicalQuantityVector, RatioUnit
from pydexpi.toolkits.qualified_values import check_fractions
from typer.testing import CliRunner

from chemeascode.domains.process.fill import FRACTION_CLOSURE, _fractions, _sig
from chemeascode.foundation.workspace import Workspace
from chemeascode.interfaces.cli import app
from chemeascode.project.validate import validate_workspace

#: plastic-pyrolysis-1's S19 as written by core 1.13.0 (ChemE-as-Code/process-library#647):
#: six digits each, summing to 1.000001138
PYROLYSIS_GAS = {
    "H2": 0.335556,
    "CH4": 0.182762,
    "C2H4": 0.163418,
    "C3H6": 0.215239,
    "C2H6": 0.0349421,
    "C3H8": 0.027687,
    "CO2": 0.0119923,
    "HCL": 0.000983338,
    "N2": 0.0274214,
    "H2O": 0.0,
}


def _unit(x: float) -> float:
    """One unit in the sixth significant digit of *x*."""
    return 10.0 ** (math.floor(math.log10(x)) - 5)


def _independent(values: dict[str, float]) -> dict[str, float]:
    return {n: _sig(x) for n, x in values.items()}


def _exported(values: dict[str, float]) -> list:
    """pyDEXPI's problems with *values* as the BFD/PFD's mole fraction vector."""
    vector = PhysicalQuantityVector(unit=RatioUnit.FRACTION, values=list(values.values()))
    return check_fractions(vector)


def _check(exact: dict[str, float], written: dict[str, float]) -> None:
    for name, x in exact.items():
        assert written[name] == _sig(written[name]), name  # six significant digits
        if x > 0:
            assert abs(written[name] - x) < _unit(x), (name, x, written[name])
        else:
            assert written[name] == x


def test_the_pyrolysis_gas_closes_within_the_exports_tolerance():
    # fractions that sum to 1 and round to the written ones: each a quarter unit below
    units = {n: _unit(x) for n, x in PYROLYSIS_GAS.items() if x > 0}
    excess = math.fsum(PYROLYSIS_GAS.values()) - 1
    exact = {
        n: x - excess * units[n] / sum(units.values()) if x else x for n, x in PYROLYSIS_GAS.items()
    }
    assert math.fsum(exact.values()) == pytest.approx(1, abs=1e-15)
    before = _independent(exact)
    assert before == PYROLYSIS_GAS  # what core 1.13.0 wrote
    assert _exported(before)  # the export's warning
    written = _fractions(exact)
    assert abs(math.fsum(written.values()) - 1) <= FRACTION_CLOSURE
    assert not _exported(written)
    _check(exact, written)
    # one fraction near 0.2 rounded the other way (1e-6 of the 1.138e-6) closes it; the rest
    # are written as they round
    moved = {n: written[n] - before[n] for n in exact if written[n] != before[n]}
    assert len(moved) == 1 and abs(next(iter(moved.values()))) == pytest.approx(1e-6)


def test_a_composition_whose_rounding_stays_inside_the_tolerance_is_written_as_it_rounds():
    exact = {"NC4": 0.866267 + 4e-7, "IC4": 0.00598892, "C3": 1 - 0.866267 - 4e-7 - 0.00598892}
    assert _fractions(exact) == _independent(exact)


def test_random_compositions_close_and_move_no_fraction_by_more_than_its_unit():
    rng = random.Random(418)
    reached = 0
    for _ in range(3000):
        raw = [rng.random() ** rng.choice((1, 4, 10)) for _ in range(rng.randint(2, 25))]
        raw += [0.0] * rng.randint(0, 2)
        exact = {f"C{i}": v / sum(raw) for i, v in enumerate(raw)}
        written = _fractions(exact)
        _check(exact, written)
        gap = abs(math.fsum(x - _sig(x) for x in exact.values()))
        if gap >= 0.999e-6:
            reached += 1
            assert abs(math.fsum(written.values()) - math.fsum(exact.values())) <= FRACTION_CLOSURE
        else:
            assert written == _independent(exact)
    assert reached > 50  # the correction was exercised


# -- propagate, build and validate: a mixer's outlet on the BFD and PFD --------------------------

MW = {
    "H2": 2.016,
    "CH4": 16.043,
    "C2H4": 28.054,
    "C3H6": 42.081,
    "C2H6": 30.07,
    "C3H8": 44.097,
    "CO2": 44.01,
    "N2": 28.014,
}
#: cracked gas (mass fractions) and hydrogen mixed in at 30.7 kg/h: the outlet's mole fractions,
#: rounded each on its own, sum to 1 - 1.32e-6
GAS = {"H2": 0.06, "CH4": 0.26, "C2H4": 0.23, "C3H6": 0.3, "C2H6": 0.05, "C3H8": 0.05}
GAS |= {"CO2": 0.02, "N2": 0.03}


def _state(flow: float, values: dict[str, float]) -> dict:
    given = {"provenance": "given", "source": "test"}
    return {
        "design": {
            "temperature": {"value": 310, **given},
            "pressure": {"value": 300, **given},
            "flow": {"value": flow, **given},
            "composition": {"basis": "mass_fraction", "values": values, **given},
        }
    }


@pytest.fixture
def plant(tmp_path, monkeypatch) -> Path:
    root = tmp_path / "plant"
    (root / "process").mkdir(parents=True)
    (root / "plant.yaml").write_text(
        yaml.safe_dump(
            {
                "name": "composition-rounding",
                "description": "A mixer whose outlet fractions round off their sum",
                "stage": "concept",
                "sheets": [
                    {"id": "BFD", "kind": "bfd", "title": "Block flow diagram"},
                    {"id": "PFD", "kind": "pfd", "title": "Process flow diagram"},
                ],
            },
            sort_keys=False,
        )
    )
    names = list(MW)
    materials = {
        "schema": "cheme/process/v1",
        "kind": "materials",
        "components": [{"id": n, "name": n, "molar_mass": m} for n, m in MW.items()],
        "templates": [{"id": "gas", "title": "Cracked gas", "components": names}],
    }
    (root / "process/materials.yaml").write_text(yaml.safe_dump(materials, sort_keys=False))
    out = [{"id": "out", "direction": "out"}]
    flowsheet = {
        "schema": "cheme/process/v1",
        "kind": "flowsheet",
        "title": "Hydrogen mixed into cracked gas",
        "units": {"pressure": "kPa(a)", "temperature": "K", "flow": "kg/h", "duty": "kW"},
        "cases": [{"id": "design", "description": "Design case", "default": True}],
        "feeds": [{"id": "GAS", "title": "Cracked gas", "ports": out}, {"id": "HYD", "ports": out}],
        "products": [{"id": "PROD", "ports": [{"id": "in", "direction": "in"}]}],
        "blocks": [
            {
                "id": "MIX",
                "title": "Mixing",
                "class": "Mixing",
                "ports": [
                    {"id": "a", "direction": "in"},
                    {"id": "b", "direction": "in"},
                    {"id": "out", "direction": "out"},
                ],
            }
        ],
        "steps": [
            {
                "id": "M1",
                "block": "MIX",
                "title": "Mixer",
                "class": "Mixing",
                "ports": [
                    {"id": "a", "direction": "in", "delegates": "a"},
                    {"id": "b", "direction": "in", "delegates": "b"},
                    {"id": "out", "direction": "out", "delegates": "out"},
                ],
            }
        ],
        "streams": [
            {"id": "S1", "from": "GAS.out", "to": "M1.a", "template": "gas"},
            {"id": "S2", "from": "HYD.out", "to": "M1.b", "template": "gas"},
            {"id": "S3", "from": "M1.out", "to": "PROD.in", "template": "gas"},
        ],
    }
    flowsheet["streams"][0]["state"] = _state(1000.0, GAS)
    flowsheet["streams"][1]["state"] = _state(30.7, {n: float(n == "H2") for n in names})
    (root / "process/flowsheet.yaml").write_text(yaml.safe_dump(flowsheet, sort_keys=False))
    monkeypatch.chdir(root)
    return root


def _cli(*args: str):
    return CliRunner().invoke(app, list(args))


def test_propagate_writes_a_mixed_gas_the_bfd_and_pfd_accept(plant):
    mass = {n: 1000.0 * w for n, w in GAS.items()}
    mass["H2"] += 30.7
    moles = {n: m / MW[n] for n, m in mass.items()}
    exact = {n: v / sum(moles.values()) for n, v in moles.items()}
    assert math.fsum(_independent(exact).values()) - 1 < -1e-6  # as core 1.13.0 wrote it

    for args in (("process", "propagate", "--fill"), ("process", "build")):
        result = _cli(*args)
        assert result.exit_code == 0, result.output
    data = yaml.safe_load((plant / "process/flowsheet.yaml").read_text())
    s3 = next(s for s in data["streams"] if s["id"] == "S3")["state"]["design"]["composition"]
    assert s3["basis"] == "mole_fraction" and s3["provenance"] == "calculated"
    written = s3["values"]
    assert abs(math.fsum(written.values()) - 1) <= FRACTION_CLOSURE
    _check(exact, written)

    report = validate_workspace(Workspace(plant))
    assert not [f.format() for f in report.findings if f.rule == "pydexpi_composition_fractions"]
