"""UCUM units and the shared provenance words (ADR 0096): every UCUM spelling converts to the
same number as cheme's own, cheme's spellings are unchanged, ``specified`` reads as ``given``
and ``estimated`` as ``assumed`` with a warning."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from chemeascode.domains.control.schemas import Amount, Target
from chemeascode.domains.equipment.schemas.datasheet import Quantity as SheetQuantity
from chemeascode.domains.process.model import load as load_process
from chemeascode.domains.process.schema import Case, Quantity, Units
from chemeascode.foundation.units import (
    UnitError,
    cheme_unit,
    convert_units,
    pressure_kind,
    to_kelvin,
    to_kpa_abs,
)
from chemeascode.foundation.workspace import Workspace
from chemeascode.project.validate import validate_workspace

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"

#: (value, UCUM, cheme's spelling, a target unit): both must give the same number.
SAME = [
    (3.0, "bar{g}", "bar(g)", "kPa(g)"),
    (3.0, "bar{a}", "bar(a)", "kPa(a)"),
    (250.0, "kPa{g}", "kPa(g)", "bar(g)"),
    (2.0, "MPa{a}", "MPa(a)", "kPa(a)"),
    (50.0, "[psi]{g}", "psi(g)", "kPa(g)"),
    (14.7, "[psi]{a}", "psi(a)", "kPa(a)"),
    (760.0, "mm[Hg]", "mmHg", "kPa"),
    (25.0, "Cel", "°C", "K"),
    (100.0, "[degF]", "degF", "K"),
    (1000.0, "m3{normal}/h", "Nm3/h", "Nm3/d"),
    (450.0, "W/(m2.K)", "W/(m2*K)", "kW/(m2*K)"),
    (2.0, "kJ/(kg.K)", "kJ/(kg*K)", "J/(kg*K)"),
    (3.0, "s-1", "1/s", "1/h"),
    (9.81, "m/s2", "m/s**2", "m/s**2"),
    (1.0, "kg.m-3", "kg/m**3", "g/L"),
    (1.0, "[ft_i]", "ft", "m"),
    (1.0, "[in_i]", "inch", "mm"),
    (1.0, "[lb_av]/h", "lb/h", "kg/h"),
    (1.0, "[gal_us]", "gallon", "L"),
    (250.0, "[ppm]", "ppm", "%"),
    (2.0, "wk", "week", "d"),
    (1.0, "kW.h", "kWh", "MJ"),
]

#: cheme's own spellings, which cheme_unit leaves as they are.
CHEME = [
    "kPa(a)", "bar(g)", "psi(a)", "°C", "K", "degC", "Celsius", "kg/h", "Nm3/h", "t/d",
    "m3/day", "%", "kg CO2-eq", "mg COD/L", "W/(m2*K)", "1/s", "mol/s", "kWh", "",
]  # fmt: skip


@pytest.mark.parametrize(("value", "ucum", "cheme", "target"), SAME)
def test_ucum_converts_to_the_same_number(value, ucum, cheme, target):
    assert convert_units(value, ucum, target) == pytest.approx(
        convert_units(value, cheme, target), rel=1e-12
    )
    # and the other way round
    assert convert_units(1.0, target, ucum) == pytest.approx(
        convert_units(1.0, target, cheme), rel=1e-12
    )


@pytest.mark.parametrize("unit", CHEME)
def test_cheme_spellings_are_unchanged(unit):
    assert cheme_unit(unit) == unit


def test_the_pressure_and_temperature_helpers_read_ucum():
    assert cheme_unit("bar{g}") == "bar(g)"
    assert cheme_unit("[psi]{a}") == "psi(a)"
    assert cheme_unit("Cel") == "°C"
    assert cheme_unit("m3{normal}/h") == "Nm3/h"
    assert pressure_kind("bar{g}") == pressure_kind("bar(g)") == ("bar", "gauge")
    assert pressure_kind("kPa{a}") == ("kPa", "absolute")
    assert to_kpa_abs(2.0, "bar{g}") == to_kpa_abs(2.0, "bar(g)")
    assert to_kelvin(25.0, "Cel") == to_kelvin(25.0, "°C")


def test_gauge_stays_gauge_and_needs_an_ambient():
    # gauge and absolute stay apart: UCUM's {g} is not read as absolute
    assert convert_units(1.0, "bar{g}", "bar(g)") == pytest.approx(1.0)
    assert to_kpa_abs(1.0, "bar{g}") is None
    with pytest.raises(UnitError):
        convert_units(1.0, "bar{g}", "kPa(a)")
    assert convert_units(1.0, "bar{g}", "kPa(a)", ambient_kpa=101.325) == pytest.approx(
        convert_units(1.0, "bar(g)", "kPa(a)", ambient_kpa=101.325)
    )


def test_an_unknown_unit_is_still_refused():
    with pytest.raises(UnitError, match="bananas"):
        convert_units(1.0, "bananas", "kg")


def test_the_models_read_ucum_and_specified():
    q = Quantity(value=3, unit="bar{g}", provenance="specified")
    assert (q.unit, q.provenance) == ("bar(g)", "given")
    assert Quantity(value=1, provenance="estimated").provenance == "assumed"
    assert Units(pressure="bar{a}", temperature="Cel", flow="m3{normal}/h").model_dump(
        include={"pressure", "temperature", "flow"}
    ) == {"pressure": "bar(a)", "temperature": "°C", "flow": "Nm3/h"}
    assert SheetQuantity(value=5, unit="bar{g}").unit == "bar(g)"
    assert Amount(value=60, unit="Cel").unit == "°C"
    target = Target(value=60, unit="Cel", provenance="specified")
    assert (target.unit, target.provenance) == ("°C", "given")
    assert Case(id="c", provenance="specified").provenance == "given"
    with pytest.raises(ValueError):
        Quantity(value=1, provenance="guessed")


def _plant(tmp_path: Path, old: str, new: str) -> Workspace:
    root = tmp_path / "plant"
    shutil.copytree(EXAMPLES / "process-simulation", root)
    path = root / "process/flowsheet.yaml"
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))
    return Workspace(root)


def test_a_flowsheet_in_ucum_loads_to_the_same_values(tmp_path):
    before, _ = load_process(_plant(tmp_path / "a", "", "").root)
    after, problems = load_process(
        _plant(
            tmp_path / "b",
            "pressure: {value: 101.325, provenance: given",
            "pressure: {value: 1.01325, unit: 'bar{a}', provenance: specified",
        ).root
    )
    assert not [p for p in problems if p.level == "error"]
    old = before.flowsheet.streams[0].state["design"].pressure
    new = after.flowsheet.streams[0].state["design"].pressure
    assert convert_units(new.value, new.unit, "kPa(a)") == pytest.approx(old.value)
    assert new.provenance == "given"


def test_estimated_is_reported_where_it_is_read(tmp_path):
    ws = _plant(tmp_path, "temperature: {value: 298.15, provenance: given", "temperature: "
                "{value: 298.15, provenance: estimated")  # fmt: skip
    found = [f for f in validate_workspace(ws).findings if f.rule == "cheme.provenance-estimated"]
    assert [(f.file, f.level) for f in found] == [("process/flowsheet.yaml", "warning")]
    assert found[0].line is not None and "assumed" in found[0].hint
    assert not [
        f
        for f in validate_workspace(ws).findings
        if f.level == "error" and "provenance" in f.message
    ]


def test_estimated_in_an_lca_file_is_its_own_word(tmp_path):
    ws = _plant(tmp_path, "", "")
    (ws.root / "lca").mkdir()
    (ws.root / "lca/dataset.yaml").write_text("exchanges:\n  - {provenance: estimated}\n")
    assert not [
        f for f in validate_workspace(ws).findings if f.rule == "cheme.provenance-estimated"
    ]


def test_estimated_keeps_its_kind_as_origin():
    assert (Quantity(value=1, provenance="estimated").origin) == "estimate"
    assert Quantity(value=1, provenance="estimated", origin="literature").origin == "literature"
    assert Quantity(value=1, provenance="assumed").origin is None
    target = Target(value=1, unit="K", provenance="estimated")
    assert (target.provenance, target.origin) == ("assumed", "estimate")


def test_the_lca_uncertainty_defaults_keep_estimated_apart_from_assumed():
    from chemeascode.domains.assessment.lca.schemas import StudyUncertainty

    study = StudyUncertainty(
        defaults={"assumed": {"gsd2": 1.5}, "estimated": {"gsd2": 3.0}, "measured": {"gsd2": 1.02}}
    )
    assert {k: v.gsd2 for k, v in study.defaults.items()} == {
        "assumed": 1.5,
        "estimated": 3.0,
        "measured": 1.02,
    }
    with pytest.raises(ValueError):
        StudyUncertainty(defaults={"specified": {"gsd2": 1.1}})  # not an LCA word


def test_maturity_counts_estimated_as_assumed():
    from chemeascode.project.maturity import _assumed_count

    data = {"a": {"provenance": "assumed"}, "b": [{"provenance": "estimated"}], "c": "given"}
    assert _assumed_count(data) == 2


# -- the review of ADR 0096: every annotated pressure, the text lookups, UCUM's notation --------


@pytest.mark.parametrize(
    ("ucum", "cheme"),
    [
        ("[psi]{g}", "psi(g)"),
        ("[psi]{a}", "psi(a)"),
        ("mbar{a}", "mbar(a)"),
        ("hPa{a}", "hPa(a)"),
        ("atm{a}", "atm(a)"),
        ("mm[Hg]{a}", "mmHg(a)"),
        ("mm[Hg]{g}", "mmHg(g)"),
    ],
)
def test_every_annotated_pressure_is_a_plant_pressure(ucum, cheme):
    from chemeascode.foundation.units import PRESSURE_UNITS

    assert cheme_unit(ucum) == cheme and cheme in PRESSURE_UNITS
    if cheme.endswith("(a)"):
        assert to_kpa_abs(2.0, ucum) == pytest.approx(convert_units(2.0, ucum, "kPa(a)"))
    else:
        assert to_kpa_abs(2.0, ucum) is None  # gauge: needs the ambient


def test_a_flowsheet_pressure_in_psi_loads(tmp_path):
    process, problems = load_process(
        _plant(
            tmp_path,
            "pressure: {value: 101.325, provenance: given",
            "pressure: {value: 14.6959, unit: '[psi]{a}', provenance: given",
        ).root
    )
    assert not [p for p in problems if p.level == "error"]
    p = process.flowsheet.streams[0].state["design"].pressure
    assert convert_units(p.value, p.unit, "kPa(a)") == pytest.approx(101.325, rel=1e-5)


@pytest.mark.parametrize(
    ("value", "ucum", "target", "expected"),
    [
        (1.0, "10*6/mL", "1/L", 1e9),  # Pint alone reads 10*6 as 60
        (1.0, "10*3.kg", "t", 1.0),
        (1.0, "10*-3.L", "mL", 1.0),
        (1.0, "kt/a", "t/a", 1000.0),  # as cheme migrate writes it
        (1.0, "Mt/a", "kt/a", 1000.0),
        (5.0, "[ppb]", "ppm", 0.005),
        (2.0, "/h", "1/s", 2 / 3600),
        (1.0, "[in_i]2", "cm2", 6.4516),
        (1000.0, "L{normal}/h", "m3{normal}/h", 1.0),
        (1.0, "h-1", "1/s", 1 / 3600),
        # 10*n after a product's "." (Pint alone reads ".10" as 0.10)
        (1.0, "kg.10*3", "kg", 1000.0),
        (1.0, "g.10*-3", "g", 0.001),
        (1.0, "m2.10*3", "m2", 1000.0),
        (1.0, "[lb_av].10*3", "lb", 1000.0),
        # a digit exponent on the kelvin and on micrometres and inches
        (1.0, "J/(mol.K2)", "J/(mol*K**2)", 1.0),
        (1.0, "um2", "m2", 1e-12),
        (1.0, "µm2", "m2", 1e-12),
        (1.0, "lbf/in2", "[psi]", 1.0),
        (1000.0, "Nl/h", "Nm3/h", 1.0),  # the normal litre in lower case too
    ],
)
def test_ucum_notation_reads_right(value, ucum, target, expected):
    assert convert_units(value, ucum, target) == pytest.approx(expected, rel=1e-12)


def test_a_decimal_before_10_stays_a_decimal():
    assert cheme_unit("0.10*3") == "0.10*3"
    assert cheme_unit("kg.10*3") == "kg*1e3"


@pytest.mark.parametrize("unit", ["kmol/0", "kg/0", "bar\x00"])
def test_a_malformed_unit_is_a_unit_error(unit):
    from pydantic import TypeAdapter, ValidationError

    from chemeascode.domains.process.schema import Boilup, VapourPressure
    from chemeascode.domains.process.thermodynamics.assay import TemperatureUnit
    from chemeascode.foundation.units import known_unit

    with pytest.raises(UnitError):
        convert_units(1.0, unit, "kmol/h")
    assert known_unit(unit, ["kmol/h", "kW", "bar"]) == unit
    with pytest.raises(ValidationError):
        Boilup.model_validate({"value": 1, "unit": unit, "provenance": "given"})
    for field in ("pressure_unit", "temperature_unit"):
        with pytest.raises(ValidationError):
            VapourPressure.model_validate({"a": 1, "b": 1, "provenance": "given", field: unit})
    with pytest.raises(ValidationError):
        TypeAdapter(TemperatureUnit).validate_python(unit)


def test_the_knot_stays_a_knot_where_it_converts():
    assert convert_units(1.0, "kt", "m/s") == pytest.approx(1852 / 3600)


@pytest.mark.parametrize(
    ("ucum", "cheme"),
    [
        ("%{mass}", "wt%"),
        ("%{mole}", "mol%"),
        ("%{volume}", "vol%"),
        ("{each}", "ea"),
        ("kg/kg{dry}", "kg/kg dry"),
        ("[pH]", "pH"),
    ],
)
def test_annotated_codes_are_cheme_spellings(ucum, cheme):
    assert cheme_unit(ucum) == cheme


@pytest.mark.parametrize(
    ("source", "target"),
    [("Nm3/h", "m3/h"), ("%{mass}", "%{mole}"), ("kg/kg{dry}", "kg/kg"), ("{foo}", "1")],
)
def test_what_is_not_the_same_is_refused(source, target):
    with pytest.raises(UnitError):
        convert_units(1.0, source, target)


def test_the_text_lookups_read_ucum():
    from pydantic import TypeAdapter

    from chemeascode.domains.process.electrolysis_duty import _KLA, _PRESSURE
    from chemeascode.domains.process.furnace import SPECIFIC_ENERGY_UNITS
    from chemeascode.domains.process.schema import Boilup, VapourPressure
    from chemeascode.domains.process.thermodynamics.assay import TemperatureUnit
    from chemeascode.foundation.units import known_unit

    assert known_unit("h-1", _KLA) == "1/h"
    assert known_unit("bar{a}", _PRESSURE) == "bar"
    assert known_unit("bar{g}", _PRESSURE) == "bar{g}"  # gauge is no absolute pressure
    assert known_unit("kW.h/t", SPECIFIC_ENERGY_UNITS) == "kWh/t"
    assert known_unit("kJ/(kg.K)", ["kJ/(kg K)", "J/(kg K)"]) == "kJ/(kg K)"
    assert known_unit("kg/kg", ["mol/mol", "-"]) == "kg/kg"  # dimensionless is not matched
    assert Boilup(value=2, unit="h-1", provenance="given").unit == "1/h"
    vp = VapourPressure(
        a=4, b=1000, pressure_unit="mm[Hg]", temperature_unit="Cel", provenance="given"
    )
    assert (vp.pressure_unit, vp.temperature_unit) == ("mmHg", "degC")
    assert TypeAdapter(TemperatureUnit).validate_python("[degF]") == "°F"
    assert TypeAdapter(TemperatureUnit).validate_python("Cel") == "°C"
    with pytest.raises(ValueError):
        TypeAdapter(TemperatureUnit).validate_python("bananas")


def test_the_electrochemistry_lookups_read_ucum():
    """The measured series, the cell and the stack read a UCUM unit as the electrolysis duty
    does (ADR 0096): ``A.m-2`` is ``A/m2``, ``mA.cm-2`` is ``mA/cm2``, ``cm3`` is ``mL``."""
    from chemeascode.domains.equipment.electrolyser_stack import _DENSITY, _Inputs
    from chemeascode.domains.equipment.electrolyser_stack import _Out as StackOut
    from chemeascode.domains.process.electrochemical_cell import _Out as CellOut
    from chemeascode.domains.process.electrochemical_cell import _value
    from tests.test_electrochemical_measurements import _run, _titration_point

    def point(density: dict, voltage: dict, volumes: str):
        data = _titration_point({"V0": 10.0, "V1": 9.8085, "V2": 9.9504, "unit": volumes})
        data["points"][0]["current_density"] = density
        data["points"][0]["replicates"][0]["voltage"] = voltage
        report = _run(data)
        assert not [f.message for f in report.findings if f.level == "error"]
        return report.as_dict()["points"]

    reference = point({"value": 25, "unit": "mA/cm2"}, {"value": 3, "unit": "V"}, "mL")
    assert reference[0]["current_density_a_m2"] == 250.0
    assert reference[0]["replicates"][0]["water_dissociation_efficiency"] is not None
    ucum = point({"value": 250, "unit": "A.m-2"}, {"value": 3000, "unit": "mV"}, "cm3")
    assert ucum == reference
    assert point({"value": 25, "unit": "mA.cm-2"}, {"value": 3, "unit": "V"}, "mL") == reference

    density = Quantity(value=1.2, unit="g.cm-3", provenance="given")
    out = StackOut(None)
    got = _Inputs("S1", out, []).get(density, _DENSITY, "density", [])
    assert got is not None and got[0] == pytest.approx(1200.0)
    assert not out.findings
    cell = CellOut(None)
    assert _value(density, _DENSITY, "density", cell, [], "C1") == pytest.approx(1200.0)
    mass = Quantity(value=1, unit="kg", provenance="given")
    assert _value(mass, _DENSITY, "density", cell, [], "C1") is None
    assert [f.rule for f in cell.findings] == ["cheme.cell-schema"]
