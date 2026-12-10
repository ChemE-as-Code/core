"""Water on IAPWS-95 (Wagner and Pruss, J. Phys. Chem. Ref. Data 31, 387, 2002) through the
``chemicals`` package (extra ``props``, MIT licence): density, enthalpy, entropy and heat
capacity at (T, P), and the saturation pressure. chemicals is imported inside the functions."""

from __future__ import annotations

from dataclasses import dataclass


class WaterError(Exception):
    """chemicals is missing or IAPWS-95 failed at the state."""


@dataclass(frozen=True)
class WaterState:
    density: float  # kg/m3
    enthalpy: float  # kJ/kg on IAPWS-95's reference (liquid at the triple point: u = s = 0)
    heat_capacity: float  # kJ/(kg K), isobaric
    entropy: float | None = None  # kJ/(kg K) on IAPWS-95's reference


def installed() -> bool:
    from importlib.util import find_spec

    return find_spec("chemicals") is not None


def state(temperature: float, pressure: float) -> WaterState:
    """Water at *temperature* K and *pressure* kPa(a): the phase IAPWS-95 finds stable there."""
    try:
        from chemicals.iapws import iapws95_properties
    except ImportError as failure:  # pragma: no cover - the props extra is missing
        raise WaterError("chemicals is not installed (extra props)") from failure
    try:
        rho, _u, s, h, _cv, cp, *_ = iapws95_properties(temperature, pressure * 1000.0)
    except Exception as failure:  # noqa: BLE001 - IAPWS-95 did not converge
        raise WaterError(
            f"IAPWS-95 failed at {temperature:g} K, {pressure:g} kPa(a): {failure}"
        ) from None
    return WaterState(
        density=rho, enthalpy=h / 1000.0, heat_capacity=cp / 1000.0, entropy=s / 1000.0
    )


def saturation_pressure(temperature: float) -> float:
    """Water's saturation pressure at *temperature* K, kPa (IAPWS-95)."""
    from chemicals.iapws import iapws95_Psat

    return iapws95_Psat(temperature) / 1000.0


def version() -> str:
    from importlib.metadata import version as installed_version

    return installed_version("chemicals")
