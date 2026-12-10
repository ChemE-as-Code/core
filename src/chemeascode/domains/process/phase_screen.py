"""Screening estimates of a stream's phase and density from ``process/materials.yaml`` alone.

No property package is needed: the rules of ``cheme validate`` that compare a value with a phase
or a density (a product delivered as a liquid, a line's velocity) use these. They are screening
estimates, never written into a plant file:

- **Vapour pressure.** A component's Antoine parameters where they cover the temperature, else
  the two-point Clausius-Clapeyron line through the normal boiling point (101.325 kPa) and the
  critical point, ``ln P = A - B / T`` (Poling, Prausnitz and O'Connell, *The Properties of Gases
  and Liquids*, 5th ed., McGraw-Hill 2001, section 7-2, eq. 7-2.3 with the two anchor points).
  Near the normal boiling point it is within about 1 K of the boiling temperature (NH3 at 110
  kPa(a): 241.5 K against 241.6 K; water at 200 kPa(a): 394.2 K against 393.4 K). A component
  with critical constants and no normal boiling point (CO2) takes the Lee-Kesler correlation
  (Lee and Kesler, AIChE J. 21 (1975) 510).
- **Phase.** Raoult's law with those vapour pressures: a stream is liquid when
  ``sum z_i K_i <= 1`` (at or below its bubble point), vapour when ``sum z_i / K_i <= 1`` (at or
  above its dew point), else two-phase (``K_i = P_sat,i / P``; Smith, Van Ness and Abbott,
  *Introduction to Chemical Engineering Thermodynamics*, 7th ed., 2005, section 10.4). A phase
  the stream states (``state.phase``) wins.
- **Density.** A vapour by the Peng-Robinson compressibility of the mixture (k_ij = 0,
  :mod:`chemeascode.domains.chemistry.eos`); a liquid from each component's
  ``liquid_molar_volume`` where given, else the Rackett equation with the Yamada-Gunn
  ``Z_RA = 0.29056 - 0.08775 omega`` (Poling et al. 2001, eq. 4-11.1 and 4-11.3), mixed by
  volume (Amagat). None where a component that matters lacks the data.

A component that ``process/materials.yaml`` gives without a normal boiling point or critical
constants takes them from ``chemicals`` by its CAS number where the ``props`` extra is
installed (single facts of a reference compilation; :func:`constants`).
"""

from __future__ import annotations

import functools
import math
from dataclasses import dataclass, replace
from typing import Any

#: kPa
ATMOSPHERE = 101.325
#: kJ/(kmol K)
GAS_CONSTANT = 8.314462618
#: A component below this mole fraction may lack data without making the estimate unknown.
TRACE = 1e-3


@dataclass(frozen=True)
class Critical:
    """Critical constants looked up for a component that does not state them."""

    Tc: float  # K
    Pc: float  # kPa
    omega: float


def constants(component: Any) -> tuple[float | None, Any]:
    """``(normal boiling point K, critical constants)`` of *component*: what materials.yaml
    states, else what ``chemicals`` gives for its CAS number (None for what neither has)."""
    tb = getattr(component, "normal_boiling_point", None)
    critical = getattr(component, "critical", None)
    cas = getattr(component, "cas", None)
    if (tb and critical is not None) or not cas:
        return tb, critical
    found_tb, found_critical = _looked_up(str(cas))
    return tb or found_tb, critical if critical is not None else found_critical


@functools.lru_cache(maxsize=512)
def _looked_up(cas: str) -> tuple[float | None, Critical | None]:
    try:
        from chemicals import phase_change

        from chemeascode.integrations.thermo import critical_constants
    except ImportError:  # the props extra is not installed
        return None, None
    try:
        tb = phase_change.Tb(cas)
    except Exception:  # noqa: BLE001 - chemicals raises its own errors for an unknown CAS
        tb = None
    try:
        found = critical_constants(cas)
        critical = Critical(found["Tc"], found["Pc"], found["omega"])
    except Exception:  # noqa: BLE001 - as above; a ValueError when a constant is missing
        critical = None
    return (float(tb) if tb else None), critical


def vapour_pressure_kpa(component: Any, kelvin: float) -> float | None:
    """The vapour pressure (kPa) of *component* at *kelvin*, or None without the data."""
    antoine = getattr(component, "vapour_pressure", None)
    if antoine is not None and antoine.covers(kelvin):
        value = antoine.kpa(kelvin)
        return value if value > 0 else None
    tb, critical = constants(component)
    if not tb and critical is not None:  # no boiling point (CO2 sublimes): Lee-Kesler
        return _lee_kesler(critical, kelvin)
    if not tb or critical is None or critical.Tc <= tb or critical.Pc <= ATMOSPHERE:
        if antoine is not None:  # outside its range, still better than nothing near it
            value = antoine.kpa(kelvin)
            return value if value > 0 else None
        return None
    slope = math.log(critical.Pc / ATMOSPHERE) / (1.0 / tb - 1.0 / critical.Tc)
    return ATMOSPHERE * math.exp(slope * (1.0 / tb - 1.0 / kelvin))


def _lee_kesler(critical: Any, kelvin: float) -> float:
    """kPa by Lee and Kesler below the critical point; above it, the line in 1/T through the
    critical point and Lee-Kesler's value at Tr = 0.7 (a supercritical component: only that
    its K-value is large matters)."""

    def ln_pr(tr: float) -> float:
        f0 = 5.92714 - 6.09648 / tr - 1.28862 * math.log(tr) + 0.169347 * tr**6
        f1 = 15.2518 - 15.6875 / tr - 13.4721 * math.log(tr) + 0.43577 * tr**6
        return f0 + critical.omega * f1

    tr = kelvin / critical.Tc
    if tr < 1.0:
        return critical.Pc * math.exp(ln_pr(tr))
    slope = -ln_pr(0.7) / (1 / 0.7 - 1.0)  # d ln Pr / d (1 - 1/Tr)
    return critical.Pc * math.exp(min(slope * (1.0 - 1.0 / tr), 50.0))


def boiling_temperature_k(component: Any, kpa: float) -> float | None:
    """The temperature (K) at which *component*'s vapour pressure is *kpa*, or None."""
    tb, critical = constants(component)
    low = 0.3 * (tb or 300.0)
    high = critical.Tc if critical is not None else 3.0 * (tb or 300.0)
    p_low, p_high = vapour_pressure_kpa(component, low), vapour_pressure_kpa(component, high)
    if p_low is None or p_high is None or not p_low <= kpa <= p_high:
        return None
    for _ in range(80):
        mid = 0.5 * (low + high)
        p_mid = vapour_pressure_kpa(component, mid)
        if p_mid is None:
            return None
        if p_mid < kpa:
            low = mid
        else:
            high = mid
    return 0.5 * (low + high)


@dataclass(frozen=True)
class Mixture:
    """A stream's state for the screening estimates: T (K), P (kPa(a)), mole fractions."""

    temperature: float
    pressure: float
    fractions: dict[str, float]
    molar_mass: float  # kg/kmol
    mass_flow: float  # kg/h


def mixture(process: Any, stream: Any, case: str) -> Mixture | None:
    """*stream*'s state in *case*, or None where its T, P, flow or composition is missing."""
    from chemeascode.domains.process.model import stream_flows
    from chemeascode.foundation.units import convert_units

    fs = process.flowsheet
    state = stream.state.get(case)
    if state is None or state.temperature is None or state.pressure is None:
        return None
    try:
        kelvin = convert_units(
            float(state.temperature.value), state.temperature.unit or fs.units.temperature, "K"
        )
        kpa = convert_units(
            float(state.pressure.value),
            state.pressure.unit or fs.units.pressure,
            "kPa(a)",
            ambient_kpa=ATMOSPHERE,
        )
    except (ValueError, TypeError):
        return None
    flows = stream_flows(process, stream, case)
    if not flows.total or not flows.components or kelvin <= 0 or kpa <= 0:
        return None
    comps = process.components()
    moles: dict[str, float] = {}
    for name, kg in flows.components.items():
        mw = getattr(comps.get(name), "molar_mass", None)
        if kg and mw:
            moles[name] = kg / mw
    total = sum(moles.values())
    if total <= 0:
        return None
    return Mixture(
        temperature=kelvin,
        pressure=kpa,
        fractions={n: m / total for n, m in moles.items()},
        molar_mass=flows.total / total,
        mass_flow=flows.total,
    )


def phase(process: Any, stream: Any, case: str, state: Mixture | None = None) -> str | None:
    """``vapor``, ``liquid`` or ``two-phase``: the stated phase, else Raoult's estimate; None
    without the data."""
    stated = stream.state.get(case)
    if stated is not None and stated.phase is not None:
        return stated.phase.value
    state = state or mixture(process, stream, case)
    if state is None:
        return None
    comps = process.components()
    bubble = dew = 0.0
    for name, z in state.fractions.items():
        psat = vapour_pressure_kpa(comps.get(name), state.temperature) if name in comps else None
        if psat is None:
            if z >= TRACE:
                return None
            continue
        k = psat / state.pressure
        bubble += z * k
        dew += z / k
    if bubble <= 1.0:
        return "liquid"
    if dew <= 1.0:
        return "vapor"
    return "two-phase"


def clear_phase(process: Any, stream: Any, case: str, margin_k: float) -> str | None:
    """The stated phase, else the estimated one where it holds *margin_k* either side of the
    stream's temperature; None near a bubble or dew point (column bottoms, a saturated header),
    where the screening cannot tell."""
    stated = stream.state.get(case)
    if stated is not None and stated.phase is not None:
        return stated.phase.value
    state = mixture(process, stream, case)
    if state is None:
        return None
    found = {
        phase(process, stream, case, replace(state, temperature=state.temperature + shift))
        for shift in (-margin_k, 0.0, margin_k)
    }
    return found.pop() if len(found) == 1 else None


def density(process: Any, stream: Any, case: str, phase_value: str) -> float | None:
    """kg/m3 of *stream* in *case* as *phase_value* (vapor or liquid); a current calculated
    density wins. None without the data."""
    from chemeascode.domains.process.props import stale

    stated = stream.state.get(case)
    calculated = stated.calculated.get("density") if stated is not None else None
    if (
        calculated is not None
        and (calculated.unit in (None, "kg/m3"))
        and calculated.value > 0
        and "density" not in set(stale(process, stream, case))
    ):
        return float(calculated.value)
    state = mixture(process, stream, case)
    if state is None:
        return None
    comps = process.components()
    if phase_value == "vapor":
        z = _vapour_z(comps, state)
        if z is None:
            return None
        return state.pressure * state.molar_mass / (z * GAS_CONSTANT * state.temperature)
    if phase_value == "liquid":
        volume = 0.0  # m3/kmol of the mixture
        for name, x in state.fractions.items():
            v = _liquid_volume(comps.get(name), state.temperature)
            if v is None:
                if x >= TRACE:
                    return None
                continue
            volume += x * v
        return state.molar_mass / volume if volume > 0 else None
    return None


def _vapour_z(comps: dict[str, Any], state: Mixture) -> float | None:
    """The Peng-Robinson compressibility of the vapour (k_ij = 0), 1 where every component
    is far from its critical point and lacks constants (ideal gas only below 1 % of them)."""
    from chemeascode.domains.chemistry.eos import OMEGA_A, OMEGA_B, R, _cubic_largest

    a_mix = b_mix = 0.0
    terms: list[tuple[float, float, float]] = []
    known = 0.0
    for name, y in state.fractions.items():
        critical = constants(comps.get(name))[1] if name in comps else None
        if critical is None:
            continue
        known += y
        kappa = 0.37464 + 1.54226 * critical.omega - 0.26992 * critical.omega**2
        alpha = (1 + kappa * (1 - math.sqrt(state.temperature / critical.Tc))) ** 2
        a = OMEGA_A * R**2 * critical.Tc**2 / critical.Pc * alpha
        b = OMEGA_B * R * critical.Tc / critical.Pc
        terms.append((y, a, b))
    if known < 0.99:
        return None
    terms = [(y / known, a, b) for y, a, b in terms]
    for yi, ai, _ in terms:
        for yj, aj, _ in terms:
            a_mix += yi * yj * math.sqrt(ai * aj)
    b_mix = sum(y * b for y, _, b in terms)
    big_a = a_mix * state.pressure / (R * state.temperature) ** 2
    big_b = b_mix * state.pressure / (R * state.temperature)
    z = _cubic_largest(
        -(1 - big_b), big_a - 3 * big_b**2 - 2 * big_b, -(big_a * big_b - big_b**2 - big_b**3)
    )
    return z if z > 0 else None


def _liquid_volume(component: Any, kelvin: float) -> float | None:
    """m3/kmol of the pure liquid: ``liquid_molar_volume`` where given, else Rackett."""
    if component is None:
        return None
    given = getattr(component, "liquid_molar_volume", None)
    if given:
        return float(given)
    critical = constants(component)[1]
    if critical is None or kelvin >= critical.Tc:
        return None
    z_ra = 0.29056 - 0.08775 * critical.omega
    exponent = 1 + (1 - kelvin / critical.Tc) ** (2.0 / 7.0)
    return GAS_CONSTANT * critical.Tc / critical.Pc * z_ra**exponent
