"""TMRad and TD24 from measured decomposition kinetics (``hazard.decomposition``, ADR 0088).

The adiabatic time to maximum rate of a zero-order reaction (Townsend and Tou, Thermochimica
Acta 37 (1980) 1-30, the ARC's time to maximum rate; Stoessel, Thermal Safety of Chemical
Processes, Wiley-VCH, 2008)::

    TMRad(T) = cp R T^2 / (q(T) Ea)

with ``cp`` the specific heat capacity of the reaction mass, ``q(T)`` the heat release rate of
the decomposition per mass at ``T`` and ``Ea`` its activation energy. TD24 is the temperature at
which TMRad is 24 h, found by bisection. This is a calculation on measured data, not an
estimate: without the kinetics nothing is calculated.

Assumptions, stated with every result: adiabatic (no heat loss, phi = 1: a large vessel),
zero order (the consumption of the decomposing material neglected, which shortens the TMRad
and is on the safe side), the heat capacity ``cp`` given for the reaction mass, the heat release
of a diluted sample scaling with its ``mass_fraction``. ``q(T)`` is ``w dH_d A exp(-Ea/(R T))``
or ``w q_ref exp(-Ea/R (1/T - 1/T_ref))``.

Validity: TMRad falls with T only while ``Ea / (R T) > 2``; a TD24 outside that, or outside
:data:`T_LOW` to :data:`T_HIGH`, is refused. So is a TD24 at or above the measured ``onset``
(inconsistent kinetics: a DSC onset is reached within minutes, far faster than 24 h). The
extrapolation from the measured range down to TD24 is the method's own (Stoessel 2008); the
nearer TD24 is to the measured range, the better it is founded.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from math import exp
from typing import Any

#: J/(mol K)
R = 8.314462618
#: s: 24 h.
DAY = 86400.0
#: K: the search range of TD24 (beyond it the kinetics are not credible for a process
#: temperature; ASSUMED bounds of the bisection, not a property of the method).
T_LOW, T_HIGH = 200.0, 900.0
ASSUMPTIONS = (
    "adiabatic, zero order (consumption neglected: on the safe side), cp of the reaction mass, "
    "Townsend-Tou TMRad = cp R T^2 / (q(T) Ea)"
)


@dataclass
class Td24Result:
    """TD24 (K) where calculated, else why not (``missing``: inputs lacking, ``refused``: out
    of the method's validity)."""

    td24: float | None = None
    adiabatic_rise: float | None = None  # K, of the decomposition: w dH_d / cp
    missing: list[str] = field(default_factory=list)
    refused: str = ""
    source: str = ""

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "td24_K": self.td24,
            "basis": "calculated from hazard.decomposition: " + ASSUMPTIONS,
            "decomposition_rise_K": self.adiabatic_rise,
            "source": self.source,
        }
        if self.missing:
            out["missing"] = self.missing
        if self.refused:
            out["refused"] = self.refused
        return out


def lacking(d: Any) -> list[str]:
    """What *d* (a ``Decomposition``) lacks for a TMRad."""
    out = []
    if d.Ea is None:
        out.append("Ea")
    if not ((d.A is not None and d.dH_d is not None) or (d.q_ref is not None and d.T_ref)):
        out.append("A with dH_d, or q_ref at T_ref")
    if d.cp is None:
        out.append("cp of the reaction mass")
    return out


def heat_rate(d: Any, t: float) -> float:
    """W/kg of the reaction mass at *t* K (zero order)."""
    ea = d.Ea * 1000.0
    if d.A is not None and d.dH_d is not None:
        q = d.dH_d * 1000.0 * d.A * exp(-ea / (R * t))
    else:
        q = d.q_ref * exp(-ea / R * (1.0 / t - 1.0 / d.T_ref))
    return d.mass_fraction * q


def tmr_ad(d: Any, t: float) -> float:
    """s: the adiabatic time to maximum rate from *t* K (Townsend and Tou 1980)."""
    return d.cp * 1000.0 * R * t * t / (heat_rate(d, t) * d.Ea * 1000.0)


def td24(d: Any) -> Td24Result:
    """TD24 of the decomposition *d*, or why it is not calculated."""
    result = Td24Result(source=d.source)
    result.missing = lacking(d)
    if result.missing:
        return result
    if d.dH_d is not None:
        result.adiabatic_rise = d.mass_fraction * d.dH_d / d.cp
    low, high = T_LOW, T_HIGH
    if not (tmr_ad(d, low) > DAY > tmr_ad(d, high)):
        result.refused = f"TMRad does not pass 24 h between {T_LOW:.0f} and {T_HIGH:.0f} K"
        return result
    for _ in range(200):
        mid = 0.5 * (low + high)
        if tmr_ad(d, mid) > DAY:
            low = mid
        else:
            high = mid
        if high - low < 1e-6:
            break
    t = 0.5 * (low + high)
    if d.Ea * 1000.0 / (R * t) <= 2.0:
        result.refused = (
            f"Ea/(R T) = {d.Ea * 1000.0 / (R * t):.2f} at {t:.1f} K: TMRad does not fall with T"
        )
        return result
    if d.onset is not None and t >= d.onset:
        result.refused = (
            f"the calculated TD24 {t:.1f} K is not below the measured onset {d.onset:.1f} K: "
            "the kinetics are inconsistent with it"
        )
        return result
    result.td24 = t
    return result
