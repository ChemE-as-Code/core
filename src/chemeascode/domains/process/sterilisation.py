"""Moist-heat sterilisation of a medium and steam-in-place of a vessel, per batch (ADR 0090).

The recipe's ``sterilise`` and ``sip`` operations (:mod:`.recipe`) are worked out here, from
figures the recipe gives: no kinetics of the kill (no Del factor), only the times and the
steam.

- **Batch, in situ** (``mode: batch``): the medium (volume x density x heat capacity) and the
  vessel's ``metal_heat_capacity`` (ADR 0063) are heated on the jacket from the medium's
  temperature to the hold temperature, held, and cooled on the jacket to the end temperature.
  Each jacket time is the recipe's ``t = C / (U A) ln((T_m - T_0) / (T_m - T_1))``, the medium
  at a constant temperature; the steam is the heat-up's heat over the steam's latent heat (the
  condensate leaves saturated: its subcooling is not counted, which overstates the steam a
  little). The hold's heat losses are not counted.
- **Continuous heat-and-hold** (``mode: continuous``): the medium flows through a heater and a
  hold tube at ``flow`` m3/h; the fermenter fills for volume / flow. The steam heats it from its
  temperature to the hold temperature, less the share an economiser recovers.
- **Steam-in-place of the empty vessel** (``mode: vessel``, a ``sip``): live steam heats the
  vessel's metal to the hold temperature; the heat-up's time and the hold are given.

Defaults (each reported as assumed):

- hold temperature 121 degC: the usual batch sterilisation of media (Doran, P. M. 2013,
  *Bioprocess Engineering Principles*, 2nd ed., Academic Press, ch. 14 Reactor Engineering,
  its section on sterilisation; ASSUMED);
- the medium water-like: density 1000 kg/m3 (water: 997.0 kg/m3 at 25 degC, IAPWS-95) and
  heat capacity 4.18 kJ/(kg K) (water: 4.18 to 4.22 kJ/(kg K) from 20 to 100 degC, IAPWS-95;
  ASSUMED for a dilute medium);
- the steam's latent heat 2163.5 kJ/kg, saturated steam at 300 kPa(a), 133.5 degC (IAPWS-95
  through the Clapeyron equation; the steam tables, e.g. Cengel and Boles, *Thermodynamics*,
  table A-5, give 2163.5 kJ/kg): give it for another steam pressure.

The hold temperature is refused outside 100 to 160 degC, the scope of a moist-heat
sterilisation of a liquid under its own steam pressure that this water-like model covers.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

#: K: the default hold temperature, 121 degC (Doran 2013, ch. 14; ASSUMED).
HOLD_TEMPERATURE = 394.15
#: kg/m3 of a water-like medium (ASSUMED; water 997.0 kg/m3 at 25 degC, IAPWS-95).
WATER_DENSITY = 1000.0
#: kJ/(kg K) of a water-like medium (ASSUMED; water 4.18 to 4.22 kJ/(kg K), 20 to 100 degC).
WATER_HEAT_CAPACITY = 4.18
#: kJ/kg: the latent heat of saturated steam at 300 kPa(a), 133.5 degC (IAPWS-95).
STEAM_LATENT_HEAT = 2163.5
#: K: the hold temperatures this module accepts (100 to 160 degC).
HOLD_RANGE = (373.15, 433.15)


class SterilisationError(ValueError):
    """A sterilisation that cannot be worked out: the message says what is missing."""


@dataclass
class Sterilised:
    """One sterilisation per batch: its phases' hours and its heat and steam."""

    mode: str  # batch, continuous or vessel
    hold_temperature: float  # K
    volume: float | None  # m3 of medium (None for a vessel's SIP)
    heat_up_h: float
    hold_h: float
    cool_h: float
    heat_kJ: float  # into the medium and the metal, per batch
    cool_kJ: float  # out of them, per batch
    steam_kg: float  # per batch
    assumed: list[str] = field(default_factory=list)  # the defaults it rests on

    @property
    def hours(self) -> float:
        return self.heat_up_h + self.hold_h + self.cool_h


def _check_hold(hold: float) -> None:
    low, high = HOLD_RANGE
    if not low <= hold <= high:
        raise SterilisationError(
            f"hold temperature {hold:g} K is outside {low:g} to {high:g} K (100 to 160 degC), "
            "the moist-heat sterilisation this model covers"
        )


def jacket_hours(capacity: float, ua: float, medium: float, start: float, end: float) -> float:
    """h to take *capacity* kJ/K from *start* to *end* K on a jacket of *ua* kW/K with its
    medium at *medium* K (constant): ``C / (U A) ln((T_m - T_0) / (T_m - T_1))``."""
    if (medium - end) * (end - start) <= 0:
        raise SterilisationError(f"a jacket medium at {medium:g} K cannot take it to {end:g} K")
    return capacity / ua * math.log((medium - start) / (medium - end)) / 3600.0


def batch(
    *,
    volume: float,
    density: float,
    heat_capacity: float,
    metal: float,
    start: float,
    hold: float,
    end: float,
    hold_h: float,
    ua_heat: float,
    heating_temperature: float,
    ua_cool: float | None,
    coolant_temperature: float | None,
    latent: float,
) -> Sterilised:
    """In situ: *volume* m3 of medium and *metal* kJ/K heated on the jacket (*ua_heat* kW/K,
    its steam at *heating_temperature* K) from *start* to *hold* K, held *hold_h* h, cooled on
    the jacket (*ua_cool* kW/K, coolant at *coolant_temperature* K) to *end* K; the steam is
    the heat-up's heat over *latent* kJ/kg. Raises SterilisationError."""
    _check_hold(hold)
    if not start < hold or not end < hold:
        raise SterilisationError("the medium starts and ends below the hold temperature")
    capacity = volume * density * heat_capacity + metal
    heat_up = jacket_hours(capacity, ua_heat, heating_temperature, start, hold)
    if ua_cool is None or coolant_temperature is None:
        raise SterilisationError("no coolant_temperature on the vessel's jacket to cool it")
    cool = jacket_hours(capacity, ua_cool, coolant_temperature, hold, end)
    heat = capacity * (hold - start)
    return Sterilised(
        "batch",
        hold,
        volume,
        heat_up,
        hold_h,
        cool,
        heat,
        capacity * (hold - end),
        heat / latent,
    )


def continuous(
    *,
    volume: float,
    density: float,
    heat_capacity: float,
    start: float,
    hold: float,
    flow: float,
    heat_recovery: float,
    latent: float,
) -> Sterilised:
    """Continuous heat-and-hold of *volume* m3 at *flow* m3/h from *start* to *hold* K, an
    economiser recovering *heat_recovery* of the heat: the fill takes volume / flow, the steam
    the rest of the heat over *latent*. Raises SterilisationError."""
    _check_hold(hold)
    if not start < hold:
        raise SterilisationError("the medium starts below the hold temperature")
    heat = volume * density * heat_capacity * (hold - start) * (1.0 - heat_recovery)
    return Sterilised("continuous", hold, volume, volume / flow, 0.0, 0.0, heat, 0.0, heat / latent)


def vessel(
    *, metal: float, start: float, hold: float, heat_up_h: float, hold_h: float, latent: float
) -> Sterilised:
    """Steam-in-place of an empty vessel: *metal* kJ/K heated by live steam from *start* to
    *hold* K over the given *heat_up_h*, held *hold_h*. Raises SterilisationError."""
    _check_hold(hold)
    if not start < hold:
        raise SterilisationError("the vessel starts below the hold temperature")
    heat = metal * (hold - start)
    return Sterilised("vessel", hold, None, heat_up_h, hold_h, 0.0, heat, 0.0, heat / latent)
