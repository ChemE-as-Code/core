"""Pure-component properties from the ``thermo`` package (extra ``props``, the same pinned thermo
as ``cheme process props``). Local correlations, no network. thermo is imported inside the
function."""

from __future__ import annotations

import functools
import math
import warnings
from typing import Any

#: thermo's ``Chemical.phase`` code -> phase name.
_PHASES = {"l": "liquid", "g": "gas", "s": "solid"}


def _number(value: Any) -> float | None:
    if isinstance(value, list | tuple):
        value = value[0] if value else None
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def chemical_properties(
    identifier: str, temperature_K: float = 298.15, pressure_Pa: float = 101325.0
) -> dict[str, Any]:
    """Properties of *identifier* (name, CAS number, SMILES) at T and P, each as
    ``{"value": float | None, "units": str}``, plus ``name``, ``formula``, ``cas``,
    ``molar_mass_g_mol`` and ``phase``. A property thermo cannot give has value None.

    ``liquid_viscosity`` is the liquid's at (T, P), else, where the compound is vapour at P, the
    saturated liquid's at T. Molar heat capacities (J/mol/K): ``cp_ideal_gas`` at any T, and
    ``cp_liquid`` or ``cp_solid`` only for the phase thermo predicts at (T, P). Raises
    ``ValueError`` when thermo does not know the compound.
    """
    from thermo import Chemical

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            chem = Chemical(identifier, T=temperature_K, P=pressure_Pa)
    except Exception as failure:
        raise ValueError(f"thermo does not know {identifier!r}: {failure}") from failure

    def read(attribute: str, scale: float = 1.0) -> float | None:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                value = _number(getattr(chem, attribute, None))
        except Exception:  # noqa: BLE001 - a correlation that cannot evaluate: no value
            return None
        return None if value is None else value * scale

    phase = _PHASES.get(getattr(chem, "phase", None) or "")
    found: dict[str, Any] = {
        "name": getattr(chem, "name", None) or identifier,
        "formula": getattr(chem, "formula", None),
        "cas": getattr(chem, "CAS", None),
        "molar_mass_g_mol": read("MW"),
        "phase": phase,
        "temperature_K": temperature_K,
        "pressure_Pa": pressure_Pa,
    }
    try:
        vapor_pressure = _number(chem.VaporPressure(T=temperature_K))
    except Exception:  # noqa: BLE001 - a correlation that cannot evaluate: no value
        vapor_pressure = None
    # the liquid at (T, P), else on the saturation line at T: thermo's pressure-dependent
    # method (CoolProp when installed) gives none for a state that is vapour at P
    liquid_viscosity = read("mul", 1e3)
    if liquid_viscosity is None:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                mu = _number(chem.ViscosityLiquid.T_dependent_property(temperature_K))
        except Exception:  # noqa: BLE001 - a correlation that cannot evaluate: no value
            mu = None
        liquid_viscosity = None if mu is None else mu * 1e3
    values = {
        "boiling_point": (read("Tb"), "K"),
        "melting_point": (read("Tm"), "K"),
        "flash_point": (read("Tflash"), "K"),
        "critical_temperature": (read("Tc"), "K"),
        "critical_pressure": (read("Pc"), "Pa"),
        "vapor_pressure": (vapor_pressure, "Pa"),
        "heat_of_vaporization": (read("Hvapm", 1e-3), "kJ/mol"),
        "heat_of_fusion": (read("Hfusm", 1e-3), "kJ/mol"),
        "liquid_viscosity": (liquid_viscosity, "mPa*s"),
        "cp_ideal_gas": (read("Cpgm"), "J/mol/K"),
        "cp_liquid": (read("Cpm") if phase == "liquid" else None, "J/mol/K"),
        "cp_solid": (read("Cpm") if phase == "solid" else None, "J/mol/K"),
    }
    found.update({k: {"value": v, "units": u} for k, (v, u) in values.items()})
    return found


def ideal_gas_formation(identifier: str) -> dict[str, Any]:
    """Standard ideal-gas formation data of *identifier* (name or CAS number) from
    ``chemicals``: ``cas``, ``name``, ``formula``, ``molar_mass`` (kg/kmol), ``dHf_298``
    (kJ/kmol), ``S_298`` (kJ/(kmol K)), ``cp_R`` (Poling's Cp/R polynomial), ``temperature_range``
    (K, None: every temperature; ``cp_R`` None where chemicals has no Poling coefficients) and
    ``sources`` (the method of each). Raises ValueError when a formation value is not known."""
    from chemicals import heat_capacity, identifiers, reaction

    try:
        cas = identifiers.CAS_from_any(identifier)
    except Exception as failure:
        raise ValueError(f"chemicals does not know {identifier!r}: {failure}") from failure
    meta = identifiers.search_chemical(cas)
    hf_method = (reaction.Hfg_methods(cas) or [None])[0]
    s_method = (reaction.S0g_methods(cas) or [None])[0]
    hf = reaction.Hfg(cas, method=hf_method) if hf_method else None
    s0 = reaction.S0g(cas, method=s_method) if s_method else None
    if hf is None or s0 is None:
        raise ValueError(f"{identifier}: no ideal-gas formation enthalpy or entropy in chemicals")
    table = heat_capacity.Cp_data_Poling
    coefficients: list[float] | None = None
    lo = hi = math.nan
    if cas in table.index:
        row = table.loc[cas]
        coefficients = [float(row[f"a{k}"]) for k in range(5)]
        lo, hi = float(row["Tmin"]), float(row["Tmax"])
        if any(math.isnan(c) for c in coefficients):
            coefficients, lo, hi = None, math.nan, math.nan
    while coefficients and len(coefficients) > 1 and coefficients[-1] == 0.0:
        coefficients.pop()
    return {
        "cas": cas,
        "name": meta.common_name,
        "formula": meta.formula,
        "molar_mass": meta.MW,
        "dHf_298": float(hf),  # J/mol = kJ/kmol
        "S_298": float(s0),  # J/(mol K) = kJ/(kmol K)
        "cp_R": coefficients,
        "temperature_range": None if math.isnan(lo) or math.isnan(hi) else (lo, hi),
        "sources": {
            "dHf_298": hf_method,
            "S_298": s_method,
            "cp_R": "Poling (5th ed.)" if coefficients else None,
        },
    }


def critical_constants(identifier: str) -> dict[str, Any]:
    """Tc (K), Pc (kPa) and the acentric factor of *identifier* from ``chemicals``, with the
    method of each. Raises ValueError when one is not known."""
    from chemicals import acentric, critical, identifiers

    try:
        cas = identifiers.CAS_from_any(identifier)
    except Exception as failure:
        raise ValueError(f"chemicals does not know {identifier!r}: {failure}") from failure
    tc, pc, omega = critical.Tc(cas), critical.Pc(cas), acentric.omega(cas)
    if tc is None or pc is None or omega is None:
        raise ValueError(f"{identifier}: no critical constants or acentric factor in chemicals")
    return {
        "Tc": float(tc),
        "Pc": float(pc) / 1000.0,
        "omega": float(omega),
        "sources": {
            "Tc": (critical.Tc_methods(cas) or ["?"])[0],
            "Pc": (critical.Pc_methods(cas) or ["?"])[0],
            "omega": (acentric.omega_methods(cas) or ["?"])[0],
        },
    }


#: Psat methods of thermo whose correlation is Antoine's form, in the order they are taken; a
#: DIPPR 101 correlation (Perry's, to the critical point) is taken before any of them.
_ANTOINE_METHODS = ("ANTOINE_POLING", "ANTOINE_WEBBOOK", "LANDOLT")


#: Resolution of a fitted polynomial's terms, relative to its largest term (ADR 0130).
POLYNOMIAL_RESOLUTION = 1e-12


def quantised_polynomial(coefficients: list[float], t_max: float) -> list[float]:
    """*coefficients* (``sum a_k T^k``, up to *t_max* K) with each term ``a_k T_max^k`` kept to
    :data:`POLYNOMIAL_RESOLUTION` times the largest term, rounded to the nearest multiple: a term
    below half that step becomes exactly 0.0 (a quartic term of a fit to Joback's cubic is fit
    noise, different per platform), the others are multiples of their step, written with 12
    significant digits."""
    scale = max(abs(a) * t_max**k for k, a in enumerate(coefficients))
    if not scale > 0.0:
        return [float(a) for a in coefficients]
    result = []
    for k, a in enumerate(coefficients):
        step = POLYNOMIAL_RESOLUTION * scale / t_max**k
        result.append(float(f"{round(a / step) * step:.12g}") + 0.0)
    return result


def _stated_deviation(deviation: float) -> str:
    """The fit's largest relative deviation as the source text states it: below 1e-9 it is
    rounding noise of the least-squares solve (it differs between platforms), so not a number."""
    return "below 1e-9" if deviation < 1e-9 else f"{deviation:.2g}"


@functools.cache
def simulation_compound(cas: str) -> dict[str, Any]:
    """The pure-component constants a simulator needs to register *cas* as a user-defined
    compound, from ``chemicals`` and ``thermo`` (extra ``props``; local data, no network), each
    as ``{"value", "source"}`` (absent where neither package has it):

    - ``name``, ``formula``; ``molar_mass`` (kg/kmol); ``critical_temperature`` (K),
      ``critical_pressure`` (Pa), ``acentric_factor``, ``normal_boiling_point`` (K),
      ``formation_enthalpy`` (kJ/kmol, ideal gas at 298.15 K), ``critical_volume``
      (m3/kmol), ``critical_compressibility``, ``rackett_z`` (COSTALD's Z_RA);
    - ``ideal_gas_cp``: ``{"coefficients": [a0..a4], "range": [lo, hi]}`` with Cp in
      J/(kmol K) = a0 + a1 T + ... + a4 T^4 (:func:`fitted_cp_R` over 250 to 1000 K, or the
      part thermo's best method covers);
    - ``vapour_pressure``: ``{"equation", "coefficients", "range"}``, Pa and K: ``dippr101``
      (``exp(A + B/T + C ln T + D T^E)``, Perry's) where chemicals has it, else ``antoine``
      (``exp(A - B/(T + C))``) from thermo's Antoine sets (Poling, WebBook, Landolt), the
      widest range first.

    Raises ImportError without the packages, ValueError when chemicals does not know *cas*."""
    from chemicals import acentric, critical, identifiers, phase_change, reaction, volume
    from chemicals import vapor_pressure as psat
    from thermo import VaporPressure

    try:
        meta = identifiers.search_chemical(cas)
    except Exception as failure:
        raise ValueError(f"chemicals does not know {cas!r}: {failure}") from failure
    found: dict[str, Any] = {"name": meta.common_name, "formula": meta.formula}

    def put(key: str, value: Any, source: str, scale: float = 1.0) -> None:
        number = _number(value)
        if number is not None and math.isfinite(number):
            found[key] = {"value": number * scale, "source": source}

    def first(methods: Any) -> str:
        return (methods or ["?"])[0]

    put("molar_mass", meta.MW, "chemicals: molar mass of the formula")
    put(
        "critical_temperature", critical.Tc(cas), f"chemicals: Tc {first(critical.Tc_methods(cas))}"
    )
    put("critical_pressure", critical.Pc(cas), f"chemicals: Pc {first(critical.Pc_methods(cas))}")
    put(
        "acentric_factor",
        acentric.omega(cas),
        f"chemicals: omega {first(acentric.omega_methods(cas))}",
    )
    put(
        "normal_boiling_point",
        phase_change.Tb(cas),
        f"chemicals: Tb {first(phase_change.Tb_methods(cas))}",
    )
    method = first(reaction.Hfg_methods(cas))
    if method != "?":
        put("formation_enthalpy", reaction.Hfg(cas, method=method), f"chemicals: Hfg {method}")
    put(
        "critical_volume",
        critical.Vc(cas),
        f"chemicals: Vc {first(critical.Vc_methods(cas))}",
        1000.0,  # m3/mol -> m3/kmol
    )
    put(
        "critical_compressibility",
        critical.Zc(cas),
        f"chemicals: Zc {first(critical.Zc_methods(cas))}",
    )
    if cas in volume.rho_data_COSTALD.index:
        put("rackett_z", volume.rho_data_COSTALD.loc[cas, "Z_RA"], "chemicals: COSTALD Z_RA")
    try:
        cp = fitted_cp_R(cas, (250.0, 1000.0), narrower=True)
    except ValueError:
        cp = None
    if cp is not None:
        found["ideal_gas_cp"] = {
            "coefficients": quantised_polynomial(
                [8314.462618 * a for a in cp["cp_R"]], cp["range"][1]
            ),
            "range": list(cp["range"]),
            "source": f"thermo: ideal-gas Cp {cp['method']}, fitted as a quartic in T "
            f"(largest deviation {_stated_deviation(cp['max_deviation'])})",
        }
    if cas in psat.Psat_data_Perrys2_8.index:
        row = psat.Psat_data_Perrys2_8.loc[cas]
        found["vapour_pressure"] = {
            "equation": "dippr101",
            "coefficients": [float(row[f"C{k}"]) for k in range(1, 6)],
            "range": [float(row["Tmin"]), float(row["Tmax"])],
            "source": "chemicals: Psat DIPPR 101, Perry's 8th ed. (Perrys2_8)",
        }
    else:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            sets = getattr(VaporPressure(CASRN=cas), "Antoine_parameters", None) or {}
        usable = [m for m in _ANTOINE_METHODS if m in sets]
        if usable:
            name = max(usable, key=lambda m: sets[m]["Tmax"] - sets[m]["Tmin"])
            p = sets[name]
            ln = math.log(p["base"])  # Antoine in the package's base, P in Pa, T in K
            found["vapour_pressure"] = {
                "equation": "antoine",
                "coefficients": [p["A"] * ln, p["B"] * ln, p["C"], 0.0, 0.0],
                "range": [p["Tmin"], p["Tmax"]],
                "source": f"thermo: Psat {name} (Antoine)",
            }
    return found


def fitted_cp_R(
    cas: str, temperature_range: tuple[float, float], narrower: bool = False
) -> dict[str, Any]:
    """Poling's polynomial form ``Cp/R = a0 + ... + a4 T^4`` fitted to thermo's ideal-gas heat
    capacity (its first method valid over the whole range, e.g. TRC to 3000 K) in
    *temperature_range* K: ``cp_R``, ``method``, ``max_deviation`` (relative) and ``range``
    (K). With *narrower*, the method covering most of the range is fitted over the part it
    covers (at least 200 K). Raises ValueError when no method covers it."""
    import numpy as np
    from thermo import HeatCapacityGas

    lo, hi = temperature_range
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = HeatCapacityGas(CASRN=cas)
    # all_methods is a set: rank it (thermo's ranking, then by name), so a fit is reproducible
    ranked = [m for m in getattr(model, "ranked_methods", []) if m in model.all_methods]
    order = ranked + sorted(m for m in model.all_methods if m not in ranked)
    method = next(
        (
            m
            for m in order
            if model.T_limits.get(m, (math.inf, 0))[0] <= lo
            and model.T_limits.get(m, (0, 0))[1] >= hi
        ),
        None,
    )
    if method is None and narrower:
        spans = {
            m: (max(lo, model.T_limits[m][0]), min(hi, model.T_limits[m][1]))
            for m in order
            if m in model.T_limits
        }
        spans = {m: span for m, span in spans.items() if span[1] - span[0] >= 200.0}
        if spans:
            method = max(spans, key=lambda m: spans[m][1] - spans[m][0])
            lo, hi = spans[method]
    if method is None:
        raise ValueError(f"{cas}: no ideal-gas heat capacity in thermo covers {lo:g} to {hi:g} K")
    temperatures = np.linspace(lo, hi, 60)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        values = np.array([model.calculate(t, method) for t in temperatures]) / 8.314462618
    coefficients = np.polynomial.polynomial.polyfit(temperatures, values, 4)
    fitted = np.polynomial.polynomial.polyval(temperatures, coefficients)
    return {
        "cp_R": [float(f"{c:.6g}") for c in coefficients],
        "method": method,
        "max_deviation": float(np.max(np.abs(fitted - values) / values)),
        "range": (float(lo), float(hi)),
    }


def unifac_activity_coefficients(
    cas: list[str], temperature: float, fractions: list[float]
) -> list[float]:
    """UNIFAC (original, DDBST group assignments) activity coefficients of the components
    *cas* (CAS numbers) at *temperature* K and mole *fractions* (normalised here), from
    ``thermo``. Raises ValueError naming a component without UNIFAC groups."""
    try:
        from thermo.unifac import UFIP, UFSG, UNIFAC, UNIFAC_group_assignment_DDBST
    except ImportError as failure:
        raise ValueError(
            "activity coefficients need thermo: pip install 'cheme-as-code[props]'"
        ) from failure
    groups = []
    for number in cas:
        found = _unifac_groups(number, UNIFAC_group_assignment_DDBST)
        if not found:
            raise ValueError(f"no UNIFAC groups for CAS {number}")
        groups.append(dict(found))
    total = sum(fractions)
    if total <= 0:
        raise ValueError("the mole fractions are empty")
    if len(cas) == 1:
        return [1.0]
    model = UNIFAC.from_subgroups(
        T=temperature,
        xs=[x / total for x in fractions],
        chemgroups=groups,
        subgroups=UFSG,
        interaction_data=UFIP,
        version=0,
    )
    return [float(g) for g in model.gammas()]


def unifac_gammas(cas: list[str]) -> Any:
    """UNIFAC (original, DDBST group assignments, ``thermo``) of the components *cas* (CAS
    numbers), set up once: a function of the temperature K and the mole fractions (in the
    order of *cas*, summing to 1, zeros allowed: infinite dilution) that returns the activity
    coefficients. For a batch still's many evaluations (ADR 0078): thermo's ``to_T_xs`` on the
    groups found once. Raises ValueError without thermo, naming a component without UNIFAC
    groups, or naming a pair of the liquid's main groups without interaction parameters
    (thermo would take them as 0, part of an ideal liquid)."""
    try:
        from thermo.unifac import UFIP, UFMG, UFSG, UNIFAC, UNIFAC_group_assignment_DDBST
    except ImportError as failure:
        raise ValueError(
            "activity coefficients need thermo: pip install 'cheme-as-code[props]'"
        ) from failure
    groups = []
    for number in cas:
        found = _unifac_groups(number, UNIFAC_group_assignment_DDBST)
        if not found:
            raise ValueError(f"no UNIFAC groups for CAS {number}")
        groups.append(dict(found))
    if len(cas) == 1:
        return lambda temperature, fractions: [1.0]
    owners: dict[int, list[str]] = {}  # main group -> the CAS numbers holding it
    for number, found in zip(cas, groups, strict=True):
        for subgroup in found:
            owners.setdefault(UFSG[subgroup].main_group_id, []).append(number)
    for first in sorted(owners):
        for second in sorted(owners):
            if first != second and second not in UFIP.get(first, {}):
                names = [UFMG[m][0] if m in UFMG else str(m) for m in (first, second)]
                raise ValueError(
                    f"UNIFAC has no interaction parameters between main groups {first} "
                    f"({names[0]}, of CAS {', '.join(dict.fromkeys(owners[first]))}) and "
                    f"{second} ({names[1]}, of CAS {', '.join(dict.fromkeys(owners[second]))})"
                )
    base = UNIFAC.from_subgroups(
        T=298.15,
        xs=[1.0 / len(cas)] * len(cas),
        chemgroups=groups,
        subgroups=UFSG,
        interaction_data=UFIP,
        version=0,
    )

    def gammas(temperature: float, fractions: list[float]) -> list[float]:
        return [float(g) for g in base.to_T_xs(temperature, list(fractions)).gammas()]

    return gammas


@functools.cache
def _unifac_groups(cas: str, lookup: Any) -> tuple[tuple[int, int], ...]:
    """The DDBST UNIFAC groups of *cas*, looked up once per process."""
    return tuple(sorted((lookup(cas, "UNIFAC") or {}).items()))


def nrtl_ln_gammas(
    temperature: float,
    tau_a: list[list[float]],
    tau_b: list[list[float]],
    alpha: list[list[float]],
    tau_e: list[list[float]] | None = None,
    tau_f: list[list[float]] | None = None,
) -> Any:
    """NRTL (Renon and Prausnitz) from ``thermo`` at *temperature* K, with
    ``tau_ij = tau_a[i][j] + tau_b[i][j] / T + tau_e[i][j] ln(T) + tau_f[i][j] T`` and the
    non-randomness ``alpha[i][j]``: a function of the mole fractions (normalised here) that
    returns ``(ln gamma_i, gE/RT)``. The parameters are the caller's; nothing is read from a
    database. Raises ValueError without thermo."""
    try:
        from thermo import NRTL
        from thermo.activity import R
    except ImportError as failure:
        raise ValueError(
            "the NRTL model needs thermo: pip install 'cheme-as-code[props]'"
        ) from failure
    n = len(tau_b)
    base = NRTL(
        T=temperature,
        xs=[1.0 / n] * n,
        tau_as=tau_a,
        tau_bs=tau_b,
        tau_es=tau_e,
        tau_fs=tau_f,
        alpha_cs=alpha,
    )

    def evaluate(fractions: Any) -> tuple[list[float], float]:
        total = float(sum(fractions))
        model = base.to_T_xs(temperature, [float(x) / total for x in fractions])
        gamma = model.gammas()
        return [math.log(g) for g in gamma], model.GE() / (R * temperature)

    return evaluate
