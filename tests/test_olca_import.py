"""``cheme assess lca-import``: the conversions of olca-schema 2 data into Brightway datasets
(ADR 0133), on a package and an openLCA library written by hand. Every flow, process and number
is made up. The import of the real release is the last test of ``test_uslci_profile.py``.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import subprocess
import sys
import textwrap
import zipfile
from pathlib import Path

import numpy as np
import pytest

from chemeascode.integrations import brightway, olca, uslci
from chemeascode.integrations.olca import Archive, ImportRefused

KG, GRAM, MJ, KWH, M3 = "u-kg", "u-g", "u-mj", "u-kwh", "u-m3"
MASS, ENERGY, VOLUME = "fp-mass", "fp-energy", "fp-volume"
PROPERTY = {KG: MASS, GRAM: MASS, MJ: ENERGY, KWH: ENERGY, M3: VOLUME}


def _units(key: str, *units: tuple[str, str, float]) -> dict:
    return {
        "@id": key,
        "name": key,
        "units": [
            {"@id": u, "name": name, "conversionFactor": f, "isRefUnit": f == 1}
            for u, name, f in units
        ],
    }


def _flow(key: str, kind: str, category: str, *factors: tuple[str, float], **extra) -> dict:
    """A flow; the first of *factors* is its reference property."""
    return {
        "@id": key,
        "name": f"{key} name",
        "flowType": f"{kind}_FLOW",
        "category": category,
        "flowProperties": [
            {
                "flowProperty": {"@id": p},
                "conversionFactor": f,
                **({"isRefFlowProperty": True} if not i else {}),
            }
            for i, (p, f) in enumerate(factors or ((MASS, 1.0),))
        ],
        **extra,
    }


def _ex(number: int, flow: str, amount: float, unit: str = KG, *, input: bool = True, **extra):
    provider = extra.pop("provider", None)
    return {
        "internalId": number,
        "flow": {"@id": flow, "name": flow},
        "amount": amount,
        "unit": {"@id": unit, "name": unit},
        "flowProperty": {"@id": PROPERTY.get(unit, MASS)},
        "isInput": input,
        "isAvoidedProduct": False,
        **({"defaultProvider": {"@id": provider, "name": provider}} if provider else {}),
        **extra,
    }


def _ref(flow: str, amount: float, unit: str = KG, **extra) -> dict:
    return _ex(1, flow, amount, unit, **{"input": False, "isQuantitativeReference": True, **extra})


def _process(key: str, *exchanges: dict, **extra) -> dict:
    return {
        "@id": key,
        "name": f"{key} name",
        "processType": "UNIT_PROCESS",
        "location": {"@id": "l-here"},
        "exchanges": list(exchanges),
        **extra,
    }


def _factor(method: str, product: str, value: float, exchange: int | None = None) -> dict:
    at = {} if exchange is None else {"exchange": {"internalId": exchange}}
    return {"allocationType": method, "product": {"@id": product}, "value": value, **at}


SHARED = {
    "unit_groups": [
        _units("ug-mass", (KG, "kg", 1.0), (GRAM, "g", 0.001)),
        _units("ug-energy", (MJ, "MJ", 1.0), (KWH, "kWh", 3.6)),
        _units("ug-volume", (M3, "m3", 1.0)),
    ],
    "flow_properties": [
        {"@id": MASS, "name": "Mass", "unitGroup": {"@id": "ug-mass"}},
        {"@id": ENERGY, "name": "Energy", "unitGroup": {"@id": "ug-energy"}},
        {"@id": VOLUME, "name": "Volume", "unitGroup": {"@id": "ug-volume"}},
    ],
    "locations": [
        {"@id": "l-here", "name": "Land of Here (the)"},
        {"@id": "l-there", "name": "There"},
    ],
}
TECH = "Technosphere flows/made up"
FLOWS = [
    _flow("gizmo", "PRODUCT", TECH),
    _flow("cog", "PRODUCT", TECH),
    # 0.002 m3 and 50 MJ per kg
    _flow("syrup", "PRODUCT", TECH, (MASS, 1.0), (VOLUME, 0.002), (ENERGY, 50.0)),
    _flow("sludge", "WASTE", TECH),
    _flow("fume", "ELEMENTARY", "Elementary flows/emission/air/urban", cas="000111-22-3"),
    _flow("dust", "ELEMENTARY", "Elementary flows/emission/ground"),
    _flow("ore", "ELEMENTARY", "Elementary flows/resource/ground"),
]
POWER = _flow("power", "PRODUCT", TECH, (ENERGY, 1.0))


def _zip(members: dict[str, bytes | str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def _package(processes: list[dict], flows: list[dict] = FLOWS, **shared) -> bytes:
    entities = {"processes": processes, "flows": flows, **shared}
    members = {
        f"{kind}/{e['@id']}.json": json.dumps(e) for kind, found in entities.items() for e in found
    }
    return _zip({**members, "openlca.json": json.dumps({"libraries": [{"id": "lib"}]})})


def _message(*fields: tuple[int, int | str | bytes]) -> bytes:
    """A protocol buffer message, as the index files of a library hold them."""

    def varint(value: int) -> bytes:
        found = b""
        while value > 0x7F:
            found += bytes([value & 0x7F | 0x80])
            value >>= 7
        return found + bytes([value])

    out = b""
    for number, value in fields:
        if isinstance(value, int):
            out += varint(number << 3) + varint(value)
        else:
            data = value.encode() if isinstance(value, str) else value
            out += varint(number << 3 | 2) + varint(len(data)) + data
    return out


def _npz(matrix: list[list[float]]) -> bytes:
    dense = np.array(matrix, dtype=float)
    columns = [np.flatnonzero(column) for column in dense.T]
    arrays = {
        "format": np.array(b"csc"),
        "shape": np.array(dense.shape, dtype=np.int32),
        "indptr": np.cumsum([0, *map(len, columns)], dtype=np.int32),
        "indices": np.concatenate(columns).astype(np.int32),
        "data": np.concatenate([dense[rows, j] for j, rows in enumerate(columns)]),
    }
    buffer = io.BytesIO()
    np.savez(buffer, **arrays)
    return buffer.getvalue()


def _library(**changes: bytes) -> bytes:
    """Two processes: a grid that takes 1.25 MJ of a generator's power per MJ, and the
    generator with its flows; all in the matrices, as openLCA writes a library."""
    processes = [
        _process("grid", _ref("power", 1.0, MJ)),
        _process("plant", _ref("power", 1.0, MJ), processType="LCI_RESULT"),
    ]
    products = [
        _message(
            *([(1, j)] if j else []),
            (2, _message((1, key), (2, key))),
            (3, _message((1, "power"), (2, "power"), (4, "PRODUCT_FLOW"), (5, "MJ"))),
        )
        for j, key in enumerate(("grid", "plant"))
    ]
    rows = [("fume", "l-here", 0), ("fume", "l-there", 0), ("ore", "", 1), ("cog", "", 1)]
    flows = [
        _message(
            *([(1, i)] if i else []),
            (2, _message((1, flow), (5, "kg"))),
            (3, _message((1, place)) if place else b""),
            *([(4, 1)] if taken else []),
        )
        for i, (flow, place, taken) in enumerate(rows)
    ]
    return _zip(
        {
            "meta.zip": _package(processes, [POWER]),
            "index_A.bin": _message(*((1, entry) for entry in products)),
            "index_B.bin": _message(*((1, entry) for entry in flows)),
            "A.npz": _npz([[1, 0], [-1.25, 1]]),
            "B.npz": _npz([[0, 0.5], [0, 0.25], [0, -2], [0, -3]]),
            "B_utype.npz": _npz([[0, 1], [0, 0], [0, 0], [0, 0]]),
            "B_u0.npz": _npz([[0, 1800], [0, 0], [0, 0], [0, 0]]),
            "B_u1.npz": _npz([[0, 1.5], [0, 0], [0, 0], [0, 0]]),
            **changes,
        }
    )


def _convert(
    *processes: dict, library: bytes | None = None, flows: list[dict] = FLOWS, **known
) -> olca.Conversion:
    with Archive(_package(list(processes), flows, **SHARED), "data.zip") as archive:
        package = olca.read_package(archive)
    held = None
    if library is not None:
        with Archive(library, "library.zip") as archive:
            held = olca.read_library(archive)
    return olca.convert(package, held, "db", "bio", **known)


def _refused(*processes: dict, **options) -> str:
    with pytest.raises(ImportRefused) as refused:
        _convert(*processes, **options)
    assert all(f.level == "error" and f.hint for f in refused.value.findings)
    return "\n".join(f.format() for f in refused.value.findings)


def _amounts(activity: dict) -> dict[tuple[str, str], float]:
    """(type, code of the input) -> amount."""
    return {(e["type"], e["input"][1]): e["amount"] for e in activity["exchanges"]}


COG = _process("make-cog", _ref("cog", 1.0))


def test_the_reference_is_the_production_and_amounts_are_per_unit_of_it() -> None:
    found = _convert(
        COG,
        _process(
            "make-gizmo",
            _ref("gizmo", 4000.0, GRAM),
            _ex(2, "cog", 8.0, provider="make-cog"),
            _ex(3, "fume", 500.0, GRAM, input=False),
            _ex(4, "ore", 12.0),
            description="made up",
        ),
    )
    activity = found.activities["make-gizmo"]
    assert _amounts(activity) == pytest.approx(
        {
            ("production", "make-gizmo"): 1.0,
            ("technosphere", "make-cog"): 2.0,
            ("biosphere", "fume"): 0.125,
            ("biosphere", "ore"): 3.0,
        }
    )
    assert [e["input"][0] for e in activity["exchanges"]] == ["db", "db", "bio", "bio"]
    assert activity["name"] == "make-gizmo name"
    assert activity["reference product"] == "gizmo name"
    assert (activity["unit"], activity["location"]) == ("kilogram", "Land of Here (the)")
    assert found.counts["processes"] == found.counts["activities"] == 2


def test_units_and_flow_properties_are_converted_to_the_flows_reference_unit() -> None:
    syrup = _process("make-syrup", _ref("syrup", 1.0))
    for amount, unit, kilograms in (
        (3000.0, GRAM, 3.0),
        (0.004, M3, 2.0),  # 0.002 m3 per kg
        (100.0, MJ, 2.0),  # 50 MJ per kg
        (50.0, KWH, 3.6),  # 180 MJ
    ):
        taken = _ex(2, "syrup", amount, unit, provider="make-syrup")
        found = _convert(syrup, _process("use", _ref("gizmo", 1.0), taken))
        amounts = _amounts(found.activities["use"])
        assert amounts["technosphere", "make-syrup"] == pytest.approx(kilograms), unit


def test_the_biosphere_nodes_carry_brightways_names() -> None:
    flows = _convert(COG).flows
    assert flows["fume"]["type"] == "emission" and flows["fume"]["categories"] == ("air", "urban")
    assert flows["fume"]["CAS number"] == "000111-22-3"
    assert flows["dust"]["categories"] == ("soil",)
    assert flows["dust"]["olca category"] == "Elementary flows/emission/ground"
    assert flows["ore"]["type"] == "natural resource"
    assert flows["ore"]["categories"] == ("natural resource", "ground")
    assert set(flows) == {"fume", "dust", "ore"}  # elementary flows only, used or not


def test_an_elementary_flow_against_its_direction_is_negative() -> None:
    found = _convert(
        _process("grow", _ref("gizmo", 1.0), _ex(2, "fume", 2.0), _ex(3, "ore", 1.0, input=False))
    )
    amounts = _amounts(found.activities["grow"])
    assert amounts["biosphere", "fume"] == -2.0  # taken up from air
    assert amounts["biosphere", "ore"] == -1.0  # put back


def _joint(method: str | None, *factors: dict, **extra) -> dict:
    """2 kg gizmo and 4 kg cog from 10 kg ore and 6 kg of fume."""
    return _process(
        "joint",
        _ref("gizmo", 2.0),
        _ex(2, "cog", 4.0, input=False),
        _ex(3, "ore", 10.0),
        _ex(4, "fume", 6.0, input=False),
        allocationFactors=list(factors),
        **({"defaultAllocationMethod": method} if method else {}),
        **extra,
    )


PHYSICAL = [_factor("PHYSICAL_ALLOCATION", "gizmo", 0.25)]
PHYSICAL += [_factor("PHYSICAL_ALLOCATION", "cog", 0.75)]
ECONOMIC = [_factor("ECONOMIC_ALLOCATION", "gizmo", 0.9)]
ECONOMIC += [_factor("ECONOMIC_ALLOCATION", "cog", 0.1)]


@pytest.mark.parametrize(
    ("method", "gizmo", "cog"), [("PHYSICAL", 0.25, 0.75), ("ECONOMIC", 0.9, 0.1)]
)
def test_products_are_split_by_the_default_method(method: str, gizmo: float, cog: float) -> None:
    user = _process("use", _ref("syrup", 1.0), _ex(2, "cog", 1.0, provider="joint"))
    found = _convert(_joint(f"{method}_ALLOCATION", *PHYSICAL, *ECONOMIC), user)
    assert set(found.activities) == {"joint_gizmo", "joint_cog", "use"}
    first, second = found.activities["joint_gizmo"], found.activities["joint_cog"]
    assert _amounts(first) == pytest.approx(
        {
            ("production", "joint_gizmo"): 1.0,
            ("biosphere", "ore"): 10 * gizmo / 2,
            ("biosphere", "fume"): 6 * gizmo / 2,
        }
    )
    assert _amounts(second)["biosphere", "ore"] == pytest.approx(10 * cog / 4)
    assert first["name"] == second["name"] == "joint name"
    assert second["reference product"] == "cog name"
    # a provider of a product links to the activity of that product
    assert _amounts(found.activities["use"])["technosphere", "joint_cog"] == 1.0
    assert found.counts["processes"] == 2 and found.counts["activities"] == 3


def _causal(ore: tuple[float, float], fume: tuple[float, float]) -> list[dict]:
    return [
        _factor("CAUSAL_ALLOCATION", product, share[at], number)
        for number, share in ((3, ore), (4, fume))
        for at, product in enumerate(("gizmo", "cog"))
    ]


def test_causal_factors_are_per_exchange() -> None:
    found = _convert(_joint("CAUSAL_ALLOCATION", *_causal((1.0, 0.0), (0.5, 0.5))))
    gizmo, cog = (_amounts(found.activities[f"joint_{p}"]) for p in ("gizmo", "cog"))
    assert gizmo["biosphere", "ore"] == 5.0 and cog["biosphere", "ore"] == 0.0
    assert gizmo["biosphere", "fume"] == 1.5 and cog["biosphere", "fume"] == 0.75


@pytest.mark.parametrize(
    "process",
    [
        _joint("PHYSICAL_ALLOCATION"),  # no factors
        _joint("PHYSICAL_ALLOCATION", *ECONOMIC),  # of another method only
        _joint("PHYSICAL_ALLOCATION", PHYSICAL[0]),  # one product without
        _joint(
            "PHYSICAL_ALLOCATION", PHYSICAL[0], _factor("PHYSICAL_ALLOCATION", "cog", 0.5)
        ),  # the sum is 0.75
        _joint(None, *PHYSICAL),  # no default method
        _joint("CAUSAL_ALLOCATION", *_causal((1.0, 0.0), (0.5, 0.5))[:2]),  # an exchange without
        _joint("CAUSAL_ALLOCATION", *_causal((1.0, 0.0), (0.0, 0.0))),
    ],
)
def test_products_without_usable_factors_are_an_error_naming_the_process(process: dict) -> None:
    text = _refused(process)
    assert "data.zip!processes/joint.json: error cheme.lca-import-allocation" in text
    assert "joint name: 2 products" in text


def test_a_known_defect_of_the_causal_factors_is_applied_and_reported() -> None:
    process = _joint("CAUSAL_ALLOCATION", *_causal((1.0, 0.0), (0.0, 0.0)))
    found = _convert(process, unallocated={("joint", "fume")})
    assert _amounts(found.activities["joint_gizmo"])["biosphere", "fume"] == 0.0
    assert [(f.level, f.rule) for f in found.findings] == [
        ("warning", "cheme.lca-import-allocation")
    ]


def test_no_allocation_keeps_the_process_whole_and_says_so() -> None:
    found = _convert(_joint("NO_ALLOCATION", *PHYSICAL))
    amounts = _amounts(found.activities["joint"])
    assert amounts["biosphere", "ore"] == 5.0  # all of it
    assert amounts["biosphere", "cog"] == -2.0  # made, not consumed: a cut-off
    assert "cheme.lca-import-no-allocation" in [f.rule for f in found.findings]


TREAT = _process(
    "treat", _ref("sludge", 5.0, input=True), _ex(2, "fume", 10.0, input=False), name="Treatment"
)


def test_waste_follows_the_sign_convention_of_ecoinvent_3() -> None:
    found = _convert(
        TREAT,
        _process("make", _ref("gizmo", 1.0), _ex(2, "sludge", 3.0, input=False, provider="treat")),
    )
    assert _amounts(found.activities["treat"]) == {
        ("production", "treat"): -1.0,
        ("biosphere", "fume"): 2.0,
    }
    assert found.activities["treat"]["production amount"] == -1.0
    assert _amounts(found.activities["make"])["technosphere", "treat"] == -3.0


def test_an_avoided_product_is_a_credit() -> None:
    avoided = _ex(2, "cog", 3.0, provider="make-cog", isAvoidedProduct=True)
    found = _convert(COG, _process("make", _ref("gizmo", 1.0), avoided))
    exchange = found.activities["make"]["exchanges"][1]
    assert (exchange["type"], exchange["amount"]) == ("technosphere", -3.0)
    assert exchange["avoided product"] is True


def test_exchanges_without_a_provider_are_kept_as_cut_offs() -> None:
    found = _convert(
        COG,  # makes the flow, but is not named as its provider
        _process(
            "make", _ref("gizmo", 1.0), _ex(2, "cog", 3.0), _ex(3, "sludge", 2.0, input=False)
        ),
    )
    amounts = _amounts(found.activities["make"])
    assert amounts["biosphere", "cog"] == 3.0 and amounts["biosphere", "sludge"] == 2.0
    assert found.flows["cog"]["type"] == "inventory indicator"
    assert found.flows["cog"]["categories"] == ("cut-off", "product")
    assert found.flows["sludge"]["categories"] == ("cut-off", "waste")
    assert found.counts["cut-off flows"] == 2 and found.counts["biosphere flows"] == 3
    (note,) = found.findings
    assert note.rule == "cheme.lca-import-cut-off" and note.message.startswith("2 ")


def test_everything_that_does_not_resolve_is_listed() -> None:
    text = _refused(
        COG,
        _process(
            "broken",
            _ref("gizmo", 1.0),
            _ex(2, "cog", 1.0, provider="nobody"),
            _ex(3, "syrup", 1.0, provider="make-cog"),
            _ex(4, "fume", 1.0, location={"@id": "l-lost", "name": "Lost"}),
            location={"@id": "l-gone", "name": "Gone"},
        ),
        _process("no-flow", _ref("gizmo", 1.0), _ex(2, "nothing", 1.0)),
        _process("no-unit", _ref("gizmo", 1.0), _ex(2, "cog", 1.0, "u-furlong")),
        _process("other-unit", _ref("gizmo", 1.0), _ex(2, "cog", 1.0, MJ)),
        _process("no-reference", _ex(2, "cog", 1.0)),
    )
    for expected in (
        "broken.json: error cheme.lca-import-provider: flow cog name: provider nobody not found",
        "broken.json: error cheme.lca-import-provider: flow syrup name: provider make-cog makes no",
        "broken.json: error cheme.lca-import-location: location Lost not found",
        "broken.json: error cheme.lca-import-location: location Gone not found",
        "no-flow.json: error cheme.lca-import-flow: flow nothing not found",
        "no-unit.json: error cheme.lca-import-unit: flow cog name: unit u-furlong",
        "other-unit.json: error cheme.lca-import-unit",
        "no-reference.json: error cheme.lca-import-reference",
    ):
        assert expected in text


def test_a_known_wrong_provider_becomes_a_reported_cut_off() -> None:
    wrong = _process("make", _ref("gizmo", 1.0), _ex(2, "syrup", 1.0, provider="make-cog"))
    found = _convert(COG, wrong, mislinked={("make", "syrup")})
    assert _amounts(found.activities["make"])["biosphere", "syrup"] == 1.0
    assert "cheme.lca-import-provider" in [f.rule for f in found.findings]


def _uncertain(amount: float, published: dict, **extra) -> dict:
    """The exchange of one ore of *amount* per 2 kg of product, in g."""
    ore = _ex(2, "ore", amount, GRAM, uncertainty={"@type": "Uncertainty", **published}, **extra)
    found = _convert(_process("make", _ref("gizmo", 2.0), ore))
    exchange = found.activities["make"]["exchanges"][1]
    keys = ("uncertainty type", "loc", "scale", "minimum", "maximum", "negative")
    return {
        "amount": exchange["amount"],
        **{k: exchange[k] for k in (*keys, "olca uncertainty") if k in exchange},
    }


def test_uncertainty_is_scaled_with_its_amount() -> None:
    # 4000 g per 2 kg: 2 kg per kg, a scale of 1/2000
    lognormal = {"distributionType": "LOG_NORMAL_DISTRIBUTION", "geomMean": 3000, "geomSd": 1.2}
    assert _uncertain(4000, lognormal) == pytest.approx(
        {"amount": 2.0, "uncertainty type": 2, "loc": math.log(1.5), "scale": math.log(1.2)}
    )
    normal = {"distributionType": "NORMAL_DISTRIBUTION", "mean": 4000, "sd": 400}
    assert _uncertain(4000, normal) == pytest.approx(
        {"amount": 2.0, "uncertainty type": 3, "loc": 2.0, "scale": 0.2}
    )
    uniform = {"distributionType": "UNIFORM_DISTRIBUTION", "minimum": 2000, "maximum": 6000}
    assert _uncertain(4000, uniform) == pytest.approx(
        {"amount": 2.0, "uncertainty type": 4, "minimum": 1.0, "maximum": 3.0}
    )
    triangle = {**uniform, "distributionType": "TRIANGLE_DISTRIBUTION", "mode": 5000}
    assert _uncertain(4000, triangle) == pytest.approx(
        {"amount": 2.0, "uncertainty type": 5, "loc": 2.5, "minimum": 1.0, "maximum": 3.0}
    )
    # against the flow's direction the sign turns: bounds swap, a lognormal becomes negative
    assert _uncertain(4000, triangle, input=False) == pytest.approx(
        {"amount": -2.0, "uncertainty type": 5, "loc": -2.5, "minimum": -3.0, "maximum": -1.0}
    )
    assert _uncertain(4000, lognormal, input=False)["negative"] is True


def test_a_distribution_without_width_is_kept_but_not_set() -> None:
    flat = {"distributionType": "LOG_NORMAL_DISTRIBUTION", "geomMean": 4000, "geomSd": 1.0}
    assert _uncertain(4000, flat) == {"amount": 2.0, "olca uncertainty": flat}
    upside = {"distributionType": "UNIFORM_DISTRIBUTION", "minimum": 5, "maximum": 1}
    assert _uncertain(4000, upside) == {"amount": 2.0, "olca uncertainty": upside}
    assert _uncertain(4000, {"distributionType": "NO_DISTRIBUTION"}) == {"amount": 2.0}


USER = _process("use", _ref("gizmo", 1.0), _ex(2, "power", 1.0, KWH, provider="grid"))


def test_library_processes_take_their_exchanges_from_the_matrices() -> None:
    found = _convert(USER, library=_library())
    assert _amounts(found.activities["use"])["technosphere", "grid"] == 3.6  # MJ
    assert _amounts(found.activities["grid"]) == {
        ("production", "grid"): 1.0,
        ("technosphere", "plant"): 1.25,
    }
    plant = found.activities["plant"]
    assert plant["olca process type"] == "LCI_RESULT"
    # one exchange per location of a regionalised flow, and the library's cut-off kept
    flows = [
        (e["input"][1], e["amount"], e.get("location"))
        for e in plant["exchanges"]
        if e["type"] == "biosphere"
    ]
    assert flows == [
        ("fume", 0.5, "Land of Here (the)"),
        ("fume", 0.25, "There"),
        ("ore", 2.0, None),
        ("cog", 3.0, None),
    ]
    # its uncertainty is on another basis than its amounts: kept, not set
    fume = plant["exchanges"][1]
    assert fume["olca uncertainty"] == {"type": 1, "u0": 1800.0, "u1": 1.5}
    assert "uncertainty type" not in fume
    (note,) = [f for f in found.findings if f.rule == "cheme.lca-import-library-uncertainty"]
    assert note.file == "library.zip!meta.zip" and note.level == "warning"


def test_a_location_of_a_package_exchange_is_kept() -> None:
    fume = _ex(2, "fume", 1.0, input=False, location={"@id": "l-there", "name": "There"})
    found = _convert(_process("make", _ref("gizmo", 1.0), fume))
    assert found.activities["make"]["exchanges"][1]["location"] == "There"


def test_a_library_that_does_not_agree_with_itself_is_refused() -> None:
    # an input in the JSON-LD, which the matrices would count a second time
    double = _package(
        [
            _process("grid", _ref("power", 1.0, MJ), _ex(2, "power", 1.0, MJ, provider="plant")),
            _process("plant", _ref("power", 1.0, MJ)),
        ],
        [POWER],
    )
    text = _refused(USER, library=_library(**{"meta.zip": double}))
    assert "grid.json: error cheme.lca-import-library" in text
    with pytest.raises(ImportRefused, match="1 problem"):
        _convert(USER, library=_library(**{"A.npz": _npz([[1.0]])}))  # not the index's shape
    with pytest.raises(ImportRefused):
        _convert(USER, library=_library(**{"index_A.bin": b"\x0a\x7f"}))  # truncated
    pickled = io.BytesIO()
    np.savez(pickled, format=np.array([{"a": 1}], dtype=object))
    with pytest.raises(ImportRefused) as refused:
        _convert(USER, library=_library(**{"A.npz": pickled.getvalue()}))
    assert "no numpy array" in refused.value.findings[0].message


def test_an_archive_is_read_within_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    data = _zip({"flows/a.json": "{" + " " * 5000, "b": "x" * 600, "c": "x" * 600})
    with Archive(data, "z") as archive, pytest.raises(ImportRefused):
        archive.json("flows/a.json")  # no JSON
    monkeypatch.setattr(olca, "MAX_MEMBER", 1000)
    with Archive(data, "z") as archive, pytest.raises(ImportRefused) as refused:
        archive.read("flows/a.json")
    assert "size limit" in refused.value.findings[0].message
    monkeypatch.setattr(olca, "MAX_TOTAL", 1000)
    with Archive(data, "z") as archive:
        archive.read("b")
        with pytest.raises(ImportRefused):
            archive.read("c")
    monkeypatch.setattr(olca, "MAX_MEMBERS", 2)
    with pytest.raises(ImportRefused):
        Archive(data, "z")
    with pytest.raises(ImportRefused):
        Archive(b"no zip", "z")


def _release(data: bytes, library: bytes) -> uslci.Release:
    def pin(name: str, content: bytes) -> uslci.RemoteFile:
        digest = hashlib.sha256(content).hexdigest()
        return uslci.RemoteFile(f"https://example.invalid/{name}", len(content), digest)

    return uslci.Release("0.test", pin("data.zip", data), pin("library.zip", library), "lib")


def test_download_keeps_only_the_pinned_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(uslci, "user_cache_dir", lambda: tmp_path)
    data, library = _package([COG, USER], **SHARED), _library()
    release = _release(data, library)
    content = {release.data.url: data, release.library.url: library}
    asked = []

    def fetch(url: str, max_bytes: int) -> bytes:
        asked.append((url, max_bytes))
        return content[url]

    folder = uslci.download(release, fetch)
    assert asked == [(f.url, f.size) for f in release.files]
    assert uslci.download(release, fetch) == folder and len(asked) == 2  # from the cache
    assert uslci.read(release, folder).counts["processes"] == 4
    # a file that is not the pinned one is refused, whether it is downloaded or given
    (folder / "data.zip").write_bytes(data + b"x")
    with pytest.raises(ImportRefused) as refused:
        uslci.read(release, folder)
    assert "not the pinned file" in refused.value.findings[0].message
    (folder / "data.zip").unlink()
    content[release.data.url] = b"something else"
    with pytest.raises(ImportRefused):
        uslci.download(release, fetch)
    assert sorted(p.name for p in folder.iterdir()) == ["library.zip"]


def test_the_pinned_release() -> None:
    release = uslci.RELEASES["1.2025-06.0"]
    assert (release.database, release.biosphere) == (
        "uslci-1.2025-06.0",
        "uslci-1.2025-06.0-biosphere",
    )
    assert [f.size for f in release.files] == [23_006_824, 19_231_416]
    for file in release.files:
        assert file.url.startswith("https://raw.githubusercontent.com/FLCAC-admin/uslci-content/")
        assert len(file.sha256) == 64


DRIVER = """
import sys
from chemeascode.integrations import uslci
from chemeascode.interfaces.cli import app
release = uslci.Release(
    "0.test",
    *(uslci.RemoteFile(f"https://example.invalid/{n}", int(s), h) for n, s, h in
      (a.split(",") for a in sys.argv[1:3])),
    "lib",
)
uslci.RELEASES = {"0.test": release}
app(["assess", *sys.argv[3:]])
"""


def test_the_command_writes_what_brightway_calculates_with(tmp_path: Path) -> None:
    if not brightway.available():
        pytest.skip("extra lca (bw2data, bw2calc) not installed")
    make = _process(
        "make",
        _ref("gizmo", 1.0),
        _ex(2, "power", 1.0, KWH, provider="grid"),
        _ex(3, "sludge", 2.0, input=False, provider="treat"),
        _ex(4, "cog", 0.5, provider="joint", isAvoidedProduct=True),
    )
    joint = _joint("PHYSICAL_ALLOCATION", *PHYSICAL)
    data, library = _package([make, joint, TREAT], **SHARED), _library()
    (tmp_path / "data.zip").write_bytes(data)
    (tmp_path / "library.zip").write_bytes(library)
    pins = [f"{f.name},{f.size},{f.sha256}" for f in _release(data, library).files]
    (tmp_path / "bw").mkdir()
    env = {**os.environ, "BRIGHTWAY2_DIR": str(tmp_path / "bw")}

    def python(code: str, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-c", code, *args],
            env=env,
            cwd=tmp_path,
            check=False,
            capture_output=True,
            text=True,
        )

    options = ["lca-import", "uslci", "--release", "0.test", "--project", "p"]
    neither = python(DRIVER, *pins, *options)
    assert neither.returncode == 2 and "--download" in neither.stderr
    done = python(DRIVER, *pins, *options, "--files", ".")
    assert done.returncode == 0, done.stderr
    assert "wrote uslci-0.test and uslci-0.test-biosphere to Brightway project p" in done.stdout
    assert "5 processes, 6 activities, 3 biosphere flows, 1 cut-off flows" in done.stdout
    again = python(DRIVER, *pins, *options, "--files", ".")
    assert again.returncode == 1 and "cheme.lca-import-exists" in again.stderr
    replaced = python(DRIVER, *pins, *options, "--files", ".", "--replace")
    assert replaced.returncode == 0 and "cheme.lca-import-replaced" in replaced.stderr
    found = python(DRIVER, *pins, "lca-search", "make", "--project", "p")
    assert "database: uslci-0.test, name: make name" in found.stdout, found.stderr
    assert "location: Land of Here (the)" in found.stdout

    score = textwrap.dedent(
        """
        import json
        import bw2data as bd
        from chemeascode.integrations import brightway as bw
        bd.projects.set_current("p")
        method = bd.Method(("fume",))
        method.register(unit="kg")
        method.write([(("uslci-0.test-biosphere", "fume"), 1.0)])
        refs = {
            0: bw.ActivityRef("uslci-0.test", "make name"),
            1: bw.ActivityRef("uslci-0.test", "Treatment", "sludge name", "Land of Here (the)"),
        }
        scores = bw.unit_scores("p", [("fume",)], refs, {})
        identity = bw.databases("p", ["uslci-0.test"])["uslci-0.test"]
        found = {i: [u, s["fume",]] for i, (u, s) in scores.found.items()}
        print("RESULT" + json.dumps([found, scores.problems, identity]))
        """
    )
    run = python(score)
    assert run.returncode == 0, run.stderr
    scores, problems, identity = json.loads(run.stdout.rpartition("RESULT")[2])
    assert problems == {}
    # power: 3.6 MJ x 1.25 x (0.5 + 0.25); sludge: 2 kg x 2; cog, avoided: 0.5 x 6 x 0.75 / 4
    assert scores["0"] == ["kilogram", pytest.approx(3.375 + 4.0 - 0.5625)]
    assert scores["1"] == ["kilogram", pytest.approx(2.0)]  # treating 1 kg is a burden
    assert (identity["provider"], identity["version"]) == ("USLCI", "0.test")


def test_fetch_bytes_reads_a_binary_file_up_to_its_size() -> None:
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from chemeascode.integrations.http import HttpError, fetch_bytes

    content = bytes(range(256))

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200 if self.path == "/data" else 404)
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, *args: object) -> None:
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            assert fetch_bytes(f"{base}/data", max_bytes=256) == content
            with pytest.raises(HttpError, match="more than 255 bytes"):
                fetch_bytes(f"{base}/data", max_bytes=255)
            with pytest.raises(HttpError, match="HTTP 404"):
                fetch_bytes(f"{base}/none", max_bytes=256)
        finally:
            server.shutdown()
            thread.join()
