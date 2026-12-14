"""User-defined compounds: a component the simulator's database lacks, registered from its
pure-component constants (ADR 0106).

Only a component that ``process/materials.yaml`` marks ``simulator_compound: user-defined`` is
registered, so that nothing is invented silently. Its constants come from the component itself
where ``materials.yaml`` records them (``molar_mass``, ``critical``, ``normal_boiling_point``,
``ideal_gas``, ``vapour_pressure``, each with the source recorded there), else from
``chemicals`` and ``thermo`` (extra ``props``, :func:`chemeascode.integrations.thermo.
simulation_compound`), which are consulted only when a needed constant is not in
``materials.yaml``. Every constant goes into the simulator model with its source, so it is part
of the model's fingerprint and of the run record.

Needed: the molar mass, the critical temperature and pressure, the acentric factor, the normal
boiling point, the ideal-gas heat capacity and the vapour pressure; the ideal-gas formation
enthalpy as well where the compound takes part in a simulated reaction. Optional (where
chemicals has them): the critical volume and compressibility and the Rackett Z. A needed
constant that neither gives refuses the case (``cheme.process-sim-user-compound``).
"""

from __future__ import annotations

import math
from typing import Any

#: The universal gas constant, J/(kmol K).
R_J_KMOL_K = 8314.462618
#: The constants every user-defined compound needs, with their units.
REQUIRED = {
    "molar_mass": "kg/kmol",
    "critical_temperature": "K",
    "critical_pressure": "Pa",
    "acentric_factor": "1",
    "normal_boiling_point": "K",
    "ideal_gas_cp": "J/(kmol K)",
    "vapour_pressure": "Pa",
}
#: Needed where the compound takes part in a simulated reaction (the heat of reaction).
FORMATION = {"formation_enthalpy": "kJ/kmol"}
#: Taken from chemicals where it is consulted anyway.
OPTIONAL = {
    "critical_volume": "m3/kmol",
    "critical_compressibility": "1",
    "rackett_z": "1",
}
#: Property packages a user-defined compound may be used with: the cubic equations of state,
#: which need nothing beyond these constants and the (default zero) kij. The activity
#: coefficient packages would run it without interaction parameters, as an ideal solution.
PACKAGES = ("Peng-Robinson (PR)", "Peng-Robinson 1978 (PR78)", "Soave-Redlich-Kwong (SRK)")
#: Methods of chemicals and thermo that estimate rather than measure or correlate data.
ESTIMATES = ("JOBACK", "LASTOVKA", "LEE_KESLER", "AMBROSE_WALTON", "EDALAT", "SANCHEZ")
#: kPa, Pa, bar, mmHg -> Pa (ANTOINE_PRESSURE is kPa per unit).
_KPA_TO_PA = 1000.0


def _materials(component: Any) -> dict[str, Any]:
    """The constants process/materials.yaml records for *component*, as the model takes them."""
    from chemeascode.domains.process.schema import ANTOINE_PRESSURE

    here = "process/materials.yaml"
    found: dict[str, Any] = {}

    def put(key: str, value: float | None, source: str) -> None:
        if value is not None:
            found[key] = {"value": float(value), "unit": _unit(key), "source": source}

    put("molar_mass", component.molar_mass, f"{here}: molar_mass")
    put("normal_boiling_point", component.normal_boiling_point, f"{here}: normal_boiling_point")
    crit = component.critical
    if crit is not None:
        where = f"{here}: critical ({crit.provenance}{', ' + crit.source if crit.source else ''})"
        put("critical_temperature", crit.Tc, where)
        put("critical_pressure", crit.Pc * _KPA_TO_PA, where)
        put("acentric_factor", crit.omega, where)
    gas = component.ideal_gas
    if gas is not None:
        where = f"{here}: ideal_gas ({gas.provenance}{', ' + gas.source if gas.source else ''})"
        coefficients = [R_J_KMOL_K * a for a in gas.cp_R] + [0.0] * (5 - len(gas.cp_R))
        found["ideal_gas_cp"] = {
            "equation": "polynomial",
            "coefficients": coefficients,
            "unit": REQUIRED["ideal_gas_cp"],
            "range": list(gas.temperature_range) if gas.temperature_range else None,
            "source": where,
        }
        put("formation_enthalpy", gas.dHf_298, where)
    vp = component.vapour_pressure
    if vp is not None:
        # log10 or ln of P in its unit = a - b / (T + c), T in K or degC -> ln Pa, K
        scale = math.log(10.0) if vp.form == "log10" else 1.0
        offset = math.log(ANTOINE_PRESSURE[vp.pressure_unit] * _KPA_TO_PA)
        c = vp.c - 273.15 if vp.temperature_unit == "degC" else vp.c
        rng = vp.temperature_range  # K whatever temperature_unit
        found["vapour_pressure"] = {
            "equation": "antoine",
            "coefficients": [scale * vp.a + offset, scale * vp.b, c, 0.0, 0.0],
            "unit": REQUIRED["vapour_pressure"],
            "range": list(rng) if rng else None,
            "source": f"{here}: vapour_pressure ({vp.provenance}"
            f"{', ' + vp.source if vp.source else ''})",
        }
    return found


def _unit(key: str) -> str:
    return {**REQUIRED, **FORMATION, **OPTIONAL}[key]


def constants(component: Any, reacting: bool) -> tuple[dict[str, Any], list[str], str]:
    """The constants of the user-defined *component* (key -> ``{"value" | "equation",
    "coefficients", "range"; "unit", "source"}``), the needed ones that neither materials.yaml
    nor chemicals gives, and why chemicals could not be consulted ('' where it was not needed
    or answered). *reacting*: the compound takes part in a simulated reaction."""
    needed = [*REQUIRED, *(FORMATION if reacting else ())]
    found = _materials(component)
    if not reacting:
        found.pop("formation_enthalpy", None)
    lacking = [k for k in needed if k not in found]
    problem = ""
    if lacking:
        try:
            from chemeascode.integrations.thermo import simulation_compound

            looked = simulation_compound(component.cas)
        except ImportError:
            looked, problem = {}, "chemicals and thermo are not installed (extra props)"
        except ValueError as failure:
            looked, problem = {}, str(failure)
        for key in [*lacking, *OPTIONAL]:
            if key in looked and key not in found:
                found[key] = {**looked[key], "unit": _unit(key)}
                if key == "ideal_gas_cp":
                    found[key]["equation"] = "polynomial"
    return found, [k for k in needed if k not in found], problem


def estimated(found: dict[str, Any]) -> list[str]:
    """The constants whose source is an estimation method (group contribution, corresponding
    states), not data."""
    return [k for k, v in found.items() if any(m in v.get("source", "") for m in ESTIMATES)]


def summary(found: dict[str, Any]) -> str:
    """The constants and their sources in one line, for a finding."""
    parts = []
    for key, entry in found.items():
        label = key.replace("_", " ")
        if "value" in entry:
            parts.append(f"{label} {entry['value']:.6g} {entry['unit']} ({entry['source']})")
        else:
            parts.append(f"{label} {entry['equation']} ({entry['source']})")
    return "; ".join(parts)
