"""The shaft power and discharge temperature of a compressor or pump (core#411, ADR 0102).

A ``Compressing`` or ``Pumping`` step (or a block without steps inside) with one material stream
in and one out is a pass-through for ``cheme process propagate``: its outlet keeps the inlet's
flow and composition. With an ``efficiency:`` it is also a machine:

- a **compressor** (``Compressing``), ideal gas with each component's ``ideal_gas`` heat
  capacity, from the inlet's temperature ``T1`` and pressure ``P1`` to the outlet pressure
  ``P2``. Isentropic: ``T2s`` from ``sum y_i (s_i(T2s, P2) - s_i(T1, P1)) = 0`` (the mixing
  terms cancel: the composition does not change), ``w = (h(T2s) - h(T1)) / eta_s`` and ``T2``
  from ``h(T2) = h(T1) + w``. Polytropic: ``dh = v dP / eta_p`` integrated along the path,
  ``int_T1^T2 cp / T dT = R ln(P2 / P1) / eta_p``, ``w = h(T2) - h(T1)``;
- a **pump** (``Pumping``), incompressible liquid of ideal mixing (each component's
  ``liquid_molar_volume``): ``w = v (P2 - P1) / eta``; the outlet ``T2 = T1 + v (P2 - P1) (1 /
  eta - 1) / cp`` where every ``liquid_heat_capacity`` is known (else only the power).

The shaft power ``P = n w`` (kW from kmol/h) is the step's duty into it, written by propagate
on its energy stream (``energy_port``, else its one energy stream in that is not heat: from
the electricity utility or a driver), like a model's duty (ADR 0059); ``T2`` goes on the
outlet stream as ``calculated``. One stage, no intercooling; no check of condensation in the
suction.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from chemeascode.foundation.provenance import NOT_INPUTS

COMPRESSOR_BASIS = "compressor: ideal gas, {how} efficiency {eta:g}, one stage"
PUMP_BASIS = "pump: incompressible liquid (liquid_molar_volume), efficiency {eta:g}"


@dataclass
class Machine:
    """What a compressor or pump gives, or what it lacks (*missing*)."""

    model: str  # compressor or pump
    power_kW: float | None = None
    temperature: float | None = None  # K, the outlet's
    basis: str = ""
    missing: list[str] = field(default_factory=list)
    #: what the result depends on besides the inlet's flow and composition (the fingerprint)
    inputs: dict[str, Any] = field(default_factory=dict, repr=False)


def machine_model(node: Any) -> str | None:
    """compressor or pump for a node of class ``Compressing`` or ``Pumping`` (or a
    subclass); None for any other."""
    from chemeascode.domains.process.build import C, step_class

    cls = step_class(getattr(node, "class_", "") or "")
    if cls is None:
        return None
    for model, name in (("compressor", "Compressing"), ("pump", "Pumping")):
        base = getattr(C, name, None)
        if base is not None and issubclass(cls, base):
            return model
    return None


def target(process: Any, node: Any) -> tuple[Any, str]:
    """The energy stream the machine's shaft power goes on (:class:`.duties.Target`): the one
    at ``energy_port``, else its one energy stream in that is not heat; None and why ('' when
    it has none: nothing to say)."""
    from chemeascode.domains.process.duties import Target, _energy_ends, is_heat

    ends = _energy_ends(process, node)
    port = getattr(node, "energy_port", None)
    if port is not None:
        at = [e for e in ends if e[1] == port]
        if not at:
            return None, f"no energy stream at its energy_port {port}"
        stream, _, into, _ = at[0]
        return Target(stream, port, into, "energy_port"), ""
    power = [e for e in ends if e[2] and not is_heat(process, e[3])]
    if len(power) == 1:
        stream, at_port, into, _ = power[0]
        return Target(stream, at_port, into, "its one power stream"), ""
    if power:
        return None, (
            f"{len(power)} energy streams in that are not heat ("
            + ", ".join(e[0].id for e in power)
            + "): name the drive's in energy_port"
        )
    return None, ""


def _bisect(f: Any, lo: float, hi: float) -> float:
    """The root of increasing *f* between *lo* and *hi* (the bracket widened upwards)."""
    while f(hi) < 0:
        lo, hi = hi, hi * 2.0
        if hi > 1e5:
            raise ValueError("no temperature below 100000 K")
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if f(mid) < 0:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-9 * hi:
            break
    return 0.5 * (lo + hi)


def _kelvin(process: Any, q: Any) -> float | None:
    from chemeascode.foundation.units import to_kelvin

    return to_kelvin(q.value, q.unit or process.flowsheet.units.temperature) if q else None


def _kpa(process: Any, q: Any) -> float | None:
    from chemeascode.foundation.units import to_kpa_abs

    return to_kpa_abs(q.value, q.unit or process.flowsheet.units.pressure) if q else None


def solve(process: Any, node: Any, case: str, inlet: Any, outlet: Any) -> Machine | None:
    """The shaft power and outlet temperature of machine *node* from *inlet* to *outlet* in
    *case*; None when *node* is no compressor or pump, or has no ``efficiency:`` and its
    pressures are not both known (nothing to say)."""
    from chemeascode.domains.process.reactors import _moles

    model = machine_model(node)
    if model is None:
        return None
    eff = getattr(node, "efficiency", None)
    s_in, s_out = inlet.state.get(case), outlet.state.get(case)
    p1 = _kpa(process, getattr(s_in, "pressure", None))
    p2 = _kpa(process, getattr(s_out, "pressure", None))
    found = Machine(model)
    if eff is None:
        if p1 is None or p2 is None or p2 <= p1:
            return None
        found.missing = ["its efficiency (efficiency: {isentropic: ..., provenance, source})"]
        return found
    t1 = _kelvin(process, getattr(s_in, "temperature", None))
    lacking = [
        what
        for what, value in (
            (f"the pressure of {inlet.id}", p1),
            (f"the pressure of {outlet.id}", p2),
            (f"the temperature of {inlet.id}", t1),
        )
        if value is None
    ]
    if lacking:
        found.missing = lacking
        return found
    if p2 <= p1:  # type: ignore[operator]
        found.missing = [f"an outlet pressure above the inlet's ({p2:g} <= {p1:g} kPa(a))"]
        return found
    moles = _moles(process, inlet, case)
    if not moles:
        found.missing = [f"the composition, flow and molar masses of {inlet.id}"]
        return found
    phase = getattr(getattr(s_in, "phase", None), "value", None)
    found.inputs = {
        "machine": model,
        "efficiency": eff.model_dump(mode="json", exclude=NOT_INPUTS),
        "pressure": [p1, p2],
        "temperature": t1,
        "phase": phase,
    }
    try:
        if model == "compressor":
            if phase in ("liquid", "two-phase"):
                found.missing = [f"a vapour inlet ({inlet.id} is said to be {phase})"]
                return found
            _compress(process, found, moles, t1, p1, p2, eff)  # type: ignore[arg-type]
        else:
            if phase in ("vapor", "two-phase"):
                found.missing = [f"a liquid inlet ({inlet.id} is said to be {phase})"]
                return found
            _pump(process, found, moles, t1, p1, p2, eff)  # type: ignore[arg-type]
    except ValueError as failure:
        found.missing, found.power_kW, found.temperature = [str(failure)], None, None
    return found


def _compress(
    process: Any,
    found: Machine,
    moles: dict[str, float],
    t1: float,
    p1: float,
    p2: float,
    eff: Any,
) -> None:
    from chemeascode.domains.chemistry.thermochemistry import R, missing, outside

    data = process.ideal_gas()
    names = sorted(moles)
    if lacking := missing(names, data):
        found.missing = ["the ideal_gas data of " + ", ".join(lacking)]
        return
    total = sum(moles.values())
    y = {n: v / total for n, v in moles.items()}
    found.inputs["ideal_gas"] = {n: data[n].model_dump(mode="json") for n in names}

    def h(t: float) -> float:
        return sum(y[n] * data[n].enthalpy(t) for n in names)

    def s(t: float) -> float:  # R int cp/R / T dT, the temperature part of the entropy
        return sum(y[n] * data[n].entropy(t) for n in names)

    lift = R * math.log(p2 / p1)
    if eff.isentropic is not None:
        eta, how = eff.isentropic, "isentropic"
        t2s = _bisect(lambda t: s(t) - s(t1) - lift, t1, 2.0 * t1)
        work = (h(t2s) - h(t1)) / eta
        t2 = _bisect(lambda t: h(t) - h(t1) - work, t1, 2.0 * t1)
    else:
        eta, how = eff.polytropic, "polytropic"
        t2 = _bisect(lambda t: s(t) - s(t1) - lift / eta, t1, 2.0 * t1)
        work = h(t2) - h(t1)
    if beyond := sorted({*outside(names, data, t1), *outside(names, data, t2)}):
        found.missing = ["a temperature inside the ideal_gas range of " + ", ".join(beyond)]
        return
    found.power_kW = total * work / 3600.0
    found.temperature = t2
    found.basis = COMPRESSOR_BASIS.format(how=how, eta=eta)


def _pump(
    process: Any,
    found: Machine,
    moles: dict[str, float],
    t1: float,
    p1: float,
    p2: float,
    eff: Any,
) -> None:
    comps = process.components()
    volume = {n: getattr(comps.get(n), "liquid_molar_volume", None) for n in moles}
    if lacking := sorted(n for n, v in volume.items() if v is None):
        found.missing = ["the liquid_molar_volume of " + ", ".join(lacking)]
        return
    eta = eff.isentropic if eff.isentropic is not None else eff.polytropic
    total = sum(moles.values())
    v = sum(n * volume[name] for name, n in moles.items()) / total  # type: ignore[operator]
    work = v * (p2 - p1) / eta  # kJ/kmol: m3/kmol x kPa
    found.inputs["liquid_molar_volume"] = volume
    found.power_kW = total * work / 3600.0
    found.basis = PUMP_BASIS.format(eta=eta)
    cp = {n: getattr(comps.get(n), "liquid_heat_capacity", None) for n in moles}
    if all(cp.values()):
        mixed = sum(n * cp[name] for name, n in moles.items()) / total  # type: ignore[operator]
        found.inputs["liquid_heat_capacity"] = cp
        found.temperature = t1 + v * (p2 - p1) * (1.0 / eta - 1.0) / mixed
