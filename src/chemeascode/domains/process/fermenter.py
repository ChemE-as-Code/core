"""An aerobic batch or fed-batch fermenter at concept level (``fermenter:``, ADR 0082).

A block or step with ``fermenter:`` (schema :class:`~.schema.Fermenter`) states what a source or
the design gives: the broth volume at inoculation and harvest, the biomass and the titre at
harvest, the yields on the substrate and the maintenance coefficient, the growth profile, the
dissolved-oxygen limit, the aeration, the agitator and the cooling. The fermenter gives what
follows from them, per batch:

- **Black-box stoichiometry** (Pirt 1965): the substrate is ``G / Y_x/s + P / Y_p/s + m_s
  integral(X V dt)`` kg, with ``G`` the dry cells grown and ``P`` the product. The growth and
  product part and the maintenance part (the substrate oxidised to CO2 and water) are each
  closed by an element balance over C, H, O and N with the component formulas
  (``Process.formulas()``, the biomass a per-C-mol lump of ADR 0081, its ash taken off the dry
  cells): the nitrogen source, the O2, the CO2 and the water follow. A balance that needs O2 to
  be released, carbon to appear or nitrogen to be released, or an element beyond C, H, O, N
  that ``trace_elements`` does not name, is refused.
- **OUR, CER and RQ**: the growth and product formation run in the ``profile``'s segments at a
  constant rate each (default: one segment, linear growth); the maintenance at the biomass
  present; the broth volume grows with the growth share (ASSUMED: the feed follows growth).
  OUR per m3 at both ends of each segment (the biomass and volume there; in fed-batch the
  start's smaller volume can give the peak), the peak the largest, mean OUR over the run.
- **Oxygen transfer**: ``C* = f H(T) y_O2 (P - p_w)`` with the Henry constant of O2 in water
  ``H = 1.3e-5 mol/(m3 Pa) exp(1500 K (1/T - 1/298.15 K))`` (Sander 2023 compilation; the
  values of Rettich et al. 2000 and Burkholder et al. 2019 it lists; valid 274 to 328 K, the
  range Rettich et al. measured), ``p_w`` the water vapour pressure at the broth temperature,
  ``f`` the broth's solubility factor. The required ``kLa = OUR / (C*_out - C_min)``, the
  largest over every segment end, with ``C*_out`` at the outlet gas's O2 fraction there (the
  gas taken as well mixed, conservative, ASSUMED), compared with a declared kLa. No kLa
  correlation is built in.
- **Air**: a given ``vvm`` (normal m3 at 0 degC, 101.325 kPa per m3 of final broth per min) or
  the air the O2 uptake needs at a stated transfer efficiency; the outlet gas from the O2 and
  CO2 balance, saturated with water at the broth temperature. The compressor's electricity
  from the ideal-gas isentropic work (heat capacity ratio 1.4, a diatomic ideal gas) over its
  stated efficiency.
- **Heat**: the metabolic heat 460 kJ per mol of O2 taken up (Cooney, Wang and Mateles 1969;
  Doran 2013, Ch. 5) plus the agitator's shaft power, against the cooling's ``UA dT``. The
  evaporation into the vent gas is reported, not credited (on the safe side).
- **Electricity per batch**: the agitator (at the shaft, or over the drive efficiency) and the
  air compressor.

It is a design check beside the step's balance: it writes no streams, and it has no growth
kinetics (Monod, Luedeking-Piret) or kLa correlation; see ADR 0082.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from chemeascode.domains.process import FLOWSHEET_FILE, MATERIALS_FILE
from chemeascode.foundation.findings import Finding
from chemeascode.foundation.provenance import SourceRevision, source_revision
from chemeascode.foundation.workspace import PLANT_FILE, NotAPlantRepository
from chemeascode.foundation.yamlsource import _yaml_line

#: mol/(m3 Pa): the Henry solubility of O2 in water at 298.15 K, and its temperature dependence
#: d ln H / d(1/T) in K. Sander, R. (2023) Compilation of Henry's law constants (version 5.0.0)
#: for water as solvent, Atmos. Chem. Phys. 23, 10901-12440 (https://www.henrys-law.org, O2,
#: CAS 7782-44-7: 1.3e-5 and 1500 K from the evaluations it lists, Burkholder et al. 2019,
#: Rettich et al. 2000).
HENRY_O2_298 = 1.3e-5
HENRY_O2_SLOPE = 1500.0
#: K: the temperatures the O2 solubility holds over: Rettich, Battino and Wilhelm (2000), J.
#: Chem. Thermodyn. 32, 1145-1156, measured from 274 to 328 K. Outside: refused.
HENRY_RANGE = (274.0, 328.0)
#: kPa(a): the head-space pressures Henry's law is applied at. ASSUMED: ideal dilute solution
#: and ideal gas, well within the 1 to 3 bar(a) of fermenters; refused outside.
PRESSURE_RANGE = (50.0, 1000.0)
#: kJ per mol of O2 taken up: the heat of aerobic growth (Cooney, C. L., Wang, D. I. C. and
#: Mateles, R. I. (1969) Biotechnol. Bioeng. 11(3), 269-281, doi:10.1002/bit.260110302; the
#: 460 kJ/mol of Doran, P. M. (2013) Bioprocess Engineering Principles, 2nd ed., Ch. 5).
HEAT_PER_O2 = 460.0
#: m3/kmol of an ideal gas at 0 degC and 101.325 kPa (R T / p with CODATA 2018 R).
NORMAL_VOLUME = 22.414
#: kJ/(kmol K), CODATA 2018.
R = 8.314462618
#: The heat capacity ratio of air as a diatomic ideal gas (cp/cv = 7/5).
KAPPA_AIR = 1.4
#: The O2 mole fraction of dry air, for the DO set point as a share of air saturation (U.S.
#: Standard Atmosphere 1976, Table 3: 0.209476).
AIR_O2 = 0.209476
#: kW/m3: the gassed power per volume of large aerobic microbial fermenters, ASSUMED general
#: practice (about 1 to 5); outside it is noted, not refused.
POWER_PER_VOLUME_TYPICAL = (0.5, 5.0)
#: The elements the black-box balance closes.
BALANCED = ("C", "H", "O", "N")
#: Relative tolerance of a sign test in the balance.
TOLERANCE = 1e-9
#: The inputs of a fermenter report (its source revision).
REPORT_INPUTS = (MATERIALS_FILE, FLOWSHEET_FILE, PLANT_FILE)
#: What the model assumes (listed with the report).
ASSUMPTIONS = (
    "black-box yields (Pirt 1965) closed by an element balance over C, H, O, N; the growth and "
    "product formation at a constant rate within each profile segment, the broth volume growing "
    "with the growth share; maintenance substrate oxidised to CO2 and water; the gas phase well "
    "mixed (C* at the outlet gas's O2 fraction and the head-space pressure, no hydrostatic "
    "head); metabolic heat 460 kJ/mol O2; evaporation into the vent not credited to the cooling"
)


class FermenterError(ValueError):
    """The fermenter cannot be solved as declared."""


class OutOfRange(FermenterError):
    """A condition outside the range a constant or correlation holds over: refused."""


def henry_o2(temperature: float) -> float:
    """mol/(m3 Pa): the Henry solubility of O2 in water at *temperature* K (Sander 2023);
    raises :class:`FermenterError` outside :data:`HENRY_RANGE`."""
    low, high = HENRY_RANGE
    if not low <= temperature <= high:
        raise OutOfRange(
            f"broth temperature {temperature:g} K outside {low:g} to {high:g} K, the range of the "
            "O2 solubility (Rettich et al. 2000): C* and the required kLa are refused"
        )
    return HENRY_O2_298 * math.exp(HENRY_O2_SLOPE * (1.0 / temperature - 1.0 / 298.15))


def water_vapour_pressure(water: Any, temperature: float) -> tuple[float | None, str]:
    """(kPa, source) of water at *temperature* K: the water component's Antoine
    ``vapour_pressure`` of process/materials.yaml, else the IAPWS-95 saturation pressure
    (``chemicals``, the props extra); (None, why) without either."""
    if water is not None and getattr(water, "vapour_pressure", None) is not None:
        return water.vapour_pressure.kpa(temperature), "materials.yaml vapour_pressure"
    try:
        from chemicals.iapws import iapws95_Psat
    except ImportError:
        return None, "no vapour_pressure on the water component and no IAPWS-95 (props extra)"
    return float(iapws95_Psat(temperature)) / 1000.0, "IAPWS-95 (chemicals)"


def _solve4(matrix: list[list[float]], rhs: list[float]) -> list[float]:
    import numpy as np

    a = np.array(matrix, dtype=float)
    if abs(np.linalg.det(a)) < 1e-12:
        raise FermenterError(
            "the element balance has no unique solution: the nitrogen source, O2, CO2 and water "
            "formulas do not span C, H, O and N"
        )
    return [float(v) for v in np.linalg.solve(a, np.array(rhs, dtype=float))]


def close_balance(
    atoms: dict[str, dict[str, float]],
    substrate: float,
    biomass: float = 0.0,
    product: float = 0.0,
) -> dict[str, float]:
    """kmol of the nitrogen source and O2 taken up and of CO2 and water formed when *substrate*
    kmol give *biomass* kmol (per C-mol formula) and *product* kmol: the C, H, O, N balance.
    *atoms* maps the roles (substrate, biomass, product, nitrogen, oxygen, carbon_dioxide,
    water) to their balanced atoms. Raises :class:`FermenterError` when it does not close."""
    known = {e: substrate * atoms["substrate"].get(e, 0.0) for e in BALANCED}
    for role, amount in (("biomass", biomass), ("product", product)):
        for e in BALANCED:
            known[e] -= amount * atoms.get(role, {}).get(e, 0.0)
    # unknowns: nitrogen in, O2 in, CO2 out, water out; sum(in) - sum(out) = 0 per element
    roles = (("nitrogen", 1.0), ("oxygen", 1.0), ("carbon_dioxide", -1.0), ("water", -1.0))
    matrix = [[sign * atoms[r].get(e, 0.0) for r, sign in roles] for e in BALANCED]
    n_n, n_o2, n_co2, n_h2o = _solve4(matrix, [-known[e] for e in BALANCED])
    scale = max(substrate, biomass, product, 1e-30)
    if n_co2 < -TOLERANCE * scale:
        raise FermenterError(
            "the carbon balance does not close: the biomass and product hold more carbon than "
            "the substrate gives (a yield too high)"
        )
    if n_o2 < -TOLERANCE * scale:
        raise FermenterError(
            "the balance releases O2: the yields describe no aerobic growth (biomass and product "
            "more oxidised than the substrate allows); check the yields and the formulas"
        )
    if n_n < -TOLERANCE * scale:
        raise FermenterError(
            "the balance releases nitrogen: the substrate carries more N than the cells and the "
            "product take up; the black-box balance does not cover it"
        )
    return {
        "nitrogen": max(n_n, 0.0),
        "oxygen": max(n_o2, 0.0),
        "carbon_dioxide": max(n_co2, 0.0),
        "water": n_h2o,
    }


@dataclass
class Species:
    """A role of the balance: its component id, balanced atoms and kg/kmol."""

    id: str
    atoms: dict[str, float]
    molar_mass: float


def _species(spec: Any, components: dict[str, Any], formulas: dict[str, str]) -> dict[str, Species]:
    """Role -> its component (id, balanced atoms, molar mass); refuses missing components and
    formulas and elements beyond C, H, O, N that trace_elements does not name."""
    from chemeascode.domains.chemistry.formulas import molar_mass, parse_formula

    roles = spec.components.model_dump()
    found: dict[str, Species] = {}
    for role, cid in roles.items():
        if cid is None:
            continue
        comp = components.get(cid)
        if comp is None:
            raise FermenterError(f"components.{role}: {cid} is no component of materials.yaml")
        formula = formulas.get(cid, "")
        atoms = parse_formula(formula) if formula else None
        if not atoms:
            raise FermenterError(f"components.{role}: {cid} has no formula the balance reads")
        extra = sorted(set(atoms) - set(BALANCED) - set(spec.trace_elements))
        if extra:
            raise FermenterError(
                f"components.{role}: {cid} holds {', '.join(extra)}, which the C, H, O, N "
                "balance cannot close; name them in trace_elements if the medium's salts "
                "supply them"
            )
        mass = comp.molar_mass or molar_mass(formula)
        found[role] = Species(cid, {e: float(atoms.get(e, 0.0)) for e in BALANCED}, float(mass))
    if found["biomass"].atoms["C"] <= 0:
        raise FermenterError("components.biomass: its formula has no carbon (per C-mol)")
    return found


def solve(spec: Any, components: dict[str, Any], formulas: dict[str, str]) -> dict[str, Any]:
    """The fermenter *spec* (:class:`~.schema.Fermenter`) per batch: the balance, the rates, the
    oxygen transfer, the air, the heat and the electricity. Raises :class:`FermenterError` when
    the balance is refused; a refused oxygen-transfer or heat check is in ``refused``."""
    species = _species(spec, components, formulas)
    atoms = {role: s.atoms for role, s in species.items()}
    notes: list[str] = []
    refused: list[str] = []

    v0, vf = spec.volume.initial, spec.volume.final
    xv0, xvf = spec.biomass.initial * v0, spec.biomass.final * vf
    grown = xvf - xv0  # kg dry cells (with ash)
    if grown <= 0:
        raise FermenterError("biomass: no growth (final x volume not above initial x volume)")
    product = (spec.titre or 0.0) * vf
    ash = components[species["biomass"].id].ash()
    y = spec.yields

    segments = spec.segments()
    cum, t, points = 0.0, 0.0, [(0.0, xv0, v0)]  # (h, kg cells, m3) at each segment's end
    integral = 0.0  # kg cells h
    for hours, share in segments:
        cum += share
        t += hours
        xv = xv0 + cum * grown
        integral += hours * (points[-1][1] + xv) / 2.0
        points.append((t, xv, v0 + cum * (vf - v0)))

    sub = species["substrate"]
    s_growth = grown / y.biomass + (product / y.product if product and y.product else 0.0)
    m_s = y.maintenance or 0.0
    s_maint = m_s * integral
    growth = close_balance(
        atoms,
        s_growth / sub.molar_mass,
        grown * (1.0 - ash) / species["biomass"].molar_mass,
        product / species["product"].molar_mass if "product" in species else 0.0,
    )
    per_kg_maint = close_balance(atoms, 1.0 / sub.molar_mass)  # kmol per kg substrate oxidised
    totals = {k: growth[k] + per_kg_maint[k] * s_maint for k in growth}  # kmol per batch

    # rates at both ends of each segment: the growth part constant in kmol/h, the maintenance at
    # the biomass there; per m3 the start (smallest volume) or the end (most cells) is the peak
    rates = []
    for (hours, share), start, end in zip(segments, points, points[1:], strict=False):
        for _, xv, vol in (start, end):
            o2 = share * growth["oxygen"] / hours + per_kg_maint["oxygen"] * m_s * xv  # kmol/h
            co2 = (
                share * growth["carbon_dioxide"] / hours + per_kg_maint["carbon_dioxide"] * m_s * xv
            )
            rates.append({"o2": o2, "co2": co2, "volume": vol, "our": 1000.0 * o2 / vol})
    volume_hours = sum(
        h * (a[2] + b[2]) / 2.0 for (h, _), a, b in zip(segments, points, points[1:], strict=False)
    )
    peak = max(rates, key=lambda r: r["our"])
    peak_rate = max(rates, key=lambda r: r["o2"])

    def kg(role: str, kmol: float) -> float:
        return kmol * species[role].molar_mass

    c_sub = (s_growth + s_maint) / sub.molar_mass * sub.atoms["C"]
    balance = {
        "substrate_kg": s_growth + s_maint,
        "substrate_growth_kg": s_growth,
        "substrate_maintenance_kg": s_maint,
        "biomass_grown_kg": grown,
        "biomass_ash_free_kg": grown * (1.0 - ash),
        "biomass_ash_fraction": ash,
        "product_kg": product,
        "nitrogen_source_kg": kg("nitrogen", totals["nitrogen"]),
        "oxygen_kg": kg("oxygen", totals["oxygen"]),
        "oxygen_kmol": totals["oxygen"],
        "carbon_dioxide_kg": kg("carbon_dioxide", totals["carbon_dioxide"]),
        "carbon_dioxide_kmol": totals["carbon_dioxide"],
        "water_formed_kg": kg("water", totals["water"]),
        "carbon_to_biomass": grown
        * (1.0 - ash)
        / species["biomass"].molar_mass
        * species["biomass"].atoms["C"]
        / c_sub,
        "carbon_to_product": (
            product / species["product"].molar_mass * species["product"].atoms["C"] / c_sub
            if "product" in species
            else 0.0
        ),
        "carbon_to_co2": totals["carbon_dioxide"] * species["carbon_dioxide"].atoms["C"] / c_sub,
        "trace_elements": list(spec.trace_elements),
        "rq": totals["carbon_dioxide"] / totals["oxygen"] if totals["oxygen"] > 0 else None,
    }
    oxygen = {
        "our_peak": peak["our"],  # mol/(m3 h) = mmol/(L h)
        "our_mean": 1000.0 * totals["oxygen"] / volume_hours,
        "cer_peak": 1000.0 * peak["co2"] / peak["volume"],
        "rq_peak": peak["co2"] / peak["o2"] if peak["o2"] > 0 else None,
        "o2_rate_peak": peak_rate["o2"],  # kmol/h
        "volume_at_peak": peak["volume"],
        "c_star_in": None,
        "c_star_out": None,
        "c_min": None,
        "y_o2_out": None,
        "kla_required": None,
        "kla_declared": spec.kla.value if spec.kla is not None else None,
        "otr_max": None,
        "water_vapour_kpa": None,
        "water_vapour_source": None,
    }

    # aeration
    air = spec.air
    y_in = spec.oxygen.fraction
    if air.vvm is not None:
        flow = air.vvm * vf * 60.0 / NORMAL_VOLUME  # kmol/h, constant

        def flow_at(rate: dict[str, float]) -> float:
            return flow

        air_kmol = flow * spec.duration
        flow_peak = flow
    else:
        eff = air.transfer_efficiency

        def flow_at(rate: dict[str, float]) -> float:
            return rate["o2"] / (y_in * eff)

        air_kmol = totals["oxygen"] / (y_in * eff)
        flow_peak = flow_at(peak_rate)
    aeration = {
        "air_kmol": air_kmol,
        "air_nm3": air_kmol * NORMAL_VOLUME,
        "air_peak_kmol_h": flow_peak,
        "vvm_peak": flow_peak * NORMAL_VOLUME / 60.0 / vf,
        "transfer_efficiency_peak": peak_rate["o2"] / (flow_at(peak_rate) * y_in),
        "transfer_efficiency_mean": totals["oxygen"] / (air_kmol * y_in),
        "vent_water_kg": None,
        "vent_water_peak_kg_h": None,
        "compressor_kw_peak": None,
        "compressor_kwh": None,
    }
    if aeration["transfer_efficiency_peak"] > 1.0 + 1e-9:
        refused.append(
            {
                "rule": "-oxygen",
                "message": f"air: the inlet gas carries {flow_at(peak_rate) * y_in:.4g} kmol/h O2 "
                f"at the peak, "
                f"the broth takes up {peak_rate['o2']:.4g} kmol/h: more air (or O2 enrichment) is "
                "needed",
            }
        )

    # oxygen solubility and the required kLa
    pressure = spec.pressure
    p_w, p_w_source = water_vapour_pressure(components.get(spec.components.water), spec.temperature)
    oxygen["water_vapour_source"] = p_w_source
    if p_w is None:
        notes.append(f"water vapour pressure: {p_w_source}; the gas is taken dry")
    else:
        oxygen["water_vapour_kpa"] = p_w
    dry_pressure = pressure - (p_w or 0.0)
    try:
        if not PRESSURE_RANGE[0] <= pressure <= PRESSURE_RANGE[1]:
            raise OutOfRange(
                f"head-space pressure {pressure:g} kPa(a) outside {PRESSURE_RANGE[0]:g} to "
                f"{PRESSURE_RANGE[1]:g} kPa(a) (ASSUMED range of the ideal Henry's law here): "
                "C* and the required kLa are refused"
            )
        if dry_pressure <= 0:
            raise FermenterError("the broth boils at the head-space pressure")
        henry = henry_o2(spec.temperature) * spec.oxygen.solubility_factor  # mol/(m3 Pa)
        c_in = henry * y_in * dry_pressure * 1000.0
        c_air = henry * AIR_O2 * dry_pressure * 1000.0
        c_min = (
            spec.oxygen.critical
            if spec.oxygen.critical is not None
            else spec.oxygen.saturation * c_air
        )
        # every segment end: with a fixed air rate the outlet O2 falls with the kmol/h taken up,
        # so the kLa needed is the largest over all of them, not the one at the peak OUR
        governing = None
        for rate in rates:
            f_rate = flow_at(rate)
            o2_out = f_rate * y_in - rate["o2"]
            if o2_out <= 0:
                raise FermenterError(
                    f"no O2 is left in the outlet gas at {rate['o2']:.4g} kmol/h O2 taken up: "
                    "the air rate is too low"
                )
            y_out = o2_out / (f_rate - rate["o2"] + rate["co2"])
            c_out = henry * y_out * dry_pressure * 1000.0
            if c_out <= c_min:
                oxygen.update(c_star_in=c_in, c_star_out=c_out, c_min=c_min, y_o2_out=y_out)
                raise FermenterError(
                    f"C* at the outlet gas {c_out:.4g} mol/m3 is not above the dissolved O2 "
                    f"limit {c_min:.4g} mol/m3: no kLa can transfer the O2"
                )
            need = rate["our"] / (c_out - c_min)
            if governing is None or need > governing[0]:
                governing = (need, c_out, y_out)
        need, c_out, y_out = governing
        oxygen.update(c_star_in=c_in, c_star_out=c_out, c_min=c_min, y_o2_out=y_out)
        oxygen["kla_required"] = need
        if spec.kla is not None:
            oxygen["otr_max"] = spec.kla.value * (c_out - c_min)
    except OutOfRange as failure:
        refused.append({"rule": "-range", "message": str(failure)})
    except FermenterError as failure:
        refused.append({"rule": "-oxygen", "message": str(failure)})

    # vent water: the outlet gas saturated at the broth temperature
    if p_w is not None and dry_pressure > 0:
        ratio = p_w / dry_pressure
        dry_total = air_kmol - totals["oxygen"] + totals["carbon_dioxide"]
        water_mass = components.get(spec.components.water)
        mw = getattr(water_mass, "molar_mass", None) or species["water"].molar_mass
        aeration["vent_water_kg"] = dry_total * ratio * mw
        dry_peak = flow_peak - peak_rate["o2"] + peak_rate["co2"]
        aeration["vent_water_peak_kg_h"] = dry_peak * ratio * mw

    # compressor
    if air.discharge_pressure is not None and air.efficiency is not None:
        exponent = (KAPPA_AIR - 1.0) / KAPPA_AIR
        work = (
            R
            * air.suction_temperature
            / exponent
            * ((air.discharge_pressure / air.suction_pressure) ** exponent - 1.0)
            / air.efficiency
        )  # kJ/kmol
        aeration["compressor_kw_peak"] = work * flow_peak / 3600.0
        aeration["compressor_kwh"] = work * air_kmol / 3600.0
    else:
        notes.append(
            "air compressor: give air.discharge_pressure and air.efficiency for its electricity"
        )

    # agitation
    agitation = None
    if spec.agitation is not None:
        a = spec.agitation
        shaft = a.power if a.power is not None else a.power_per_volume * vf
        agitation = {
            "shaft_kw": shaft,
            "power_per_volume_final": shaft / vf,
            "power_per_volume_initial": shaft / v0,
            "shaft_kwh": shaft * spec.duration,
            "electric_kwh": shaft * spec.duration / (a.drive_efficiency or 1.0),
            "at_shaft": a.drive_efficiency is None,
        }
        low, high = POWER_PER_VOLUME_TYPICAL
        if not low <= shaft / vf <= high:
            notes.append(
                f"gassed power {shaft / vf:.3g} kW/m3 outside the {low:g} to {high:g} kW/m3 of "
                "large aerobic fermenters (ASSUMED general practice): check the source"
            )
    else:
        notes.append("agitation: give the gassed shaft power for the heat and the electricity")

    # heat
    agit_kw = agitation["shaft_kw"] if agitation else 0.0
    metabolic_kw_peak = HEAT_PER_O2 * 1000.0 * peak_rate["o2"] / 3600.0
    heat = {
        "metabolic_gj": HEAT_PER_O2 * totals["oxygen"] / 1000.0,  # kJ/mol x kmol = MJ -> GJ
        "agitation_gj": agit_kw * spec.duration * 3.6 / 1000.0,
        "metabolic_kw_peak": metabolic_kw_peak,
        "duty_kw_peak": metabolic_kw_peak + agit_kw,
        "cooling_kw": None,
    }
    heat["duty_gj"] = heat["metabolic_gj"] + heat["agitation_gj"]
    if spec.cooling is not None:
        heat["cooling_kw"] = spec.cooling.ua * spec.cooling.delta_t

    electricity = {
        "agitation_kwh": agitation["electric_kwh"] if agitation else None,
        "compressor_kwh": aeration["compressor_kwh"],
    }
    parts = [v for v in electricity.values() if v is not None]
    electricity["total_kwh"] = sum(parts) if parts else None
    electricity["per_kg_product"] = (
        electricity["total_kwh"] / product if parts and product > 0 else None
    )
    if product > 0:
        hours = spec.duration
        productivity = product / vf / hours
    else:
        productivity = None
    return {
        "balance": balance,
        "oxygen": oxygen,
        "aeration": aeration,
        "agitation": agitation,
        "heat": heat,
        "electricity": electricity,
        "productivity": productivity,  # kg/(m3 h) over the run, final volume
        "segments": [
            {
                "hours": h,
                "share": s,
                "our": r["our"],
                "o2_kmol_h": r["o2"],
                "volume": r["volume"],
                "our_start": r0["our"],
                "volume_start": r0["volume"],
            }
            for (h, s), r0, r in zip(segments, rates[0::2], rates[1::2], strict=True)
        ],
        "refused": refused,
        "notes": notes,
    }


# -- the report: cheme process fermenter -------------------------------------------------------


class UnknownNode(ValueError):
    """The node asked for has no fermenter."""


@dataclass
class FermenterReport:
    root: Path
    process: Any
    findings: list[Finding] = field(default_factory=list)
    units: list[dict[str, Any]] = field(default_factory=list)
    source: SourceRevision = field(default_factory=lambda: SourceRevision(None))

    @property
    def loaded(self) -> bool:
        return self.process is not None and not any(f.level == "error" for f in self.findings)

    def to_json(self) -> str:
        return json.dumps(
            {
                "units": self.units,
                "findings": [{**asdict(f), "id": f.id} for f in self.findings],
                "source": self.source.as_dict(),
            },
            indent=2,
        )


def _finding(level: str, rule: str, node: str, message: str, line: int | None, hint: str):
    return Finding(
        FLOWSHEET_FILE,
        level,
        f"cheme.process-fermenter{rule}",
        f"{node}: {message}",
        line=line,
        ids=[node],
        hint=hint,
    )


def unit_findings(node_id: str, entry: dict[str, Any], line: int | None) -> list[Finding]:
    """The findings of one fermenter's *entry* (see :func:`fermenter_report`)."""
    if entry["problem"]:
        return [
            _finding(
                "error",
                "-unsolved",
                node_id,
                entry["problem"],
                line,
                "correct the fermenter's yields, components or formulas",
            )
        ]
    sol = entry["solution"]
    found = []
    for item in sol["refused"]:
        found.append(
            _finding(
                "error",
                item["rule"],
                node_id,
                item["message"],
                line,
                "change the aeration, the pressure or the DO limit, or state the range the "
                "data hold over",
            )
        )
    ox = sol["oxygen"]
    if ox["kla_required"] is not None:
        if ox["kla_declared"] is None:
            found.append(
                _finding(
                    "info",
                    "-oxygen",
                    node_id,
                    f"required kLa {ox['kla_required']:.4g} 1/h; no kLa declared",
                    line,
                    "declare fermenter.kla with its source (a measurement or a correlation "
                    "within its range) to check the transfer",
                )
            )
        elif ox["kla_required"] > ox["kla_declared"]:
            found.append(
                _finding(
                    "error",
                    "-oxygen",
                    node_id,
                    f"O2 transfer limits: the peak OUR {ox['our_peak']:.4g} mmol/(L h) needs kLa "
                    f"{ox['kla_required']:.4g} 1/h, the vessel's is {ox['kla_declared']:.4g} 1/h",
                    line,
                    "raise kLa (power, air, pressure, O2 enrichment), lower the DO limit or "
                    "flatten the feed profile",
                )
            )
    heat = sol["heat"]
    if heat["cooling_kw"] is None:
        found.append(
            _finding(
                "info",
                "-heat",
                node_id,
                f"peak heat duty {heat['duty_kw_peak']:.4g} kW; no cooling declared",
                line,
                "declare fermenter.cooling (UA and the mean temperature difference) to check it",
            )
        )
    elif heat["duty_kw_peak"] > heat["cooling_kw"]:
        found.append(
            _finding(
                "error",
                "-heat",
                node_id,
                f"heat removal limits: peak duty {heat['duty_kw_peak']:.4g} kW, the cooling's "
                f"UA dT {heat['cooling_kw']:.4g} kW",
                line,
                "add coil area, colder coolant or a flatter feed profile",
            )
        )
    for note in sol["notes"]:
        found.append(
            _finding("info", "-note", node_id, note, line, "complete the fermenter's inputs")
        )
    return found


def fermenter_report(root: Path, node: str | None = None) -> FermenterReport:
    """Every fermenter (``fermenter:``) of the plant repository at *root*, or the one of
    *node*. Raises :class:`NotAPlantRepository` and :class:`UnknownNode`; a process that does
    not load is reported through ``findings``."""
    from chemeascode.domains.process.model import load

    root = Path(root)
    if not (root / PLANT_FILE).is_file():
        raise NotAPlantRepository(f"No {PLANT_FILE} in {root}.")
    source = source_revision(root, REPORT_INPUTS)
    process, findings = load(root)
    report = FermenterReport(root, process, findings, source=source)
    if not report.loaded:
        return report
    fs = process.flowsheet
    keys = {n.id: ["steps", i] for i, n in enumerate(fs.steps)}
    keys |= {n.id: ["blocks", i] for i, n in enumerate(fs.blocks)}
    nodes = [n for n in [*fs.blocks, *fs.steps] if getattr(n, "fermenter", None) is not None]
    if node is not None:
        nodes = [n for n in nodes if n.id == node]
        if not nodes:
            raise UnknownNode(f"no block or step {node!r} with fermenter:")
    components, formulas = process.components(), process.formulas()
    for n in nodes:
        spec = n.fermenter
        entry: dict[str, Any] = {
            "id": n.id,
            "basis": "black-box-yields",
            "assumptions": ASSUMPTIONS,
            "fermenter": spec.model_dump(mode="json"),
            "solution": None,
            "problem": None,
        }
        try:
            entry["solution"] = solve(spec, components, formulas)
        except FermenterError as failure:
            entry["problem"] = str(failure)
        report.units.append(entry)
        line = _yaml_line(process.flowsheet_doc, [*keys[n.id], "fermenter"])
        report.findings += unit_findings(n.id, entry, line)
    return report


def _num(value: float | None, fmt: str = ".4g", unit: str = "") -> str:
    return "-" if value is None else f"{value:{fmt}}{unit}"


def report_text(report: FermenterReport) -> str:
    """The fermenters of *report* as plain text."""
    lines = ["Fermenters (per batch)"]
    if not report.units:
        lines.append("  none (no block or step with fermenter:)")
    for unit in report.units:
        spec = unit["fermenter"]
        lines.append(
            f"{unit['id']}: {spec['organism'] or 'organism not named'}, {spec['mode']}, "
            f"{spec['duration']:g} h, {spec['volume']['initial']:g} -> "
            f"{spec['volume']['final']:g} m3, {spec['temperature']:g} K, "
            f"{spec['pressure']:g} kPa(a); basis {unit['basis']}"
        )
        if unit["problem"]:
            lines.append(f"  not solved: {unit['problem']}")
            continue
        sol = unit["solution"]
        b, ox, ae, ht, el = (
            sol["balance"],
            sol["oxygen"],
            sol["aeration"],
            sol["heat"],
            sol["electricity"],
        )
        lines.append(
            f"  substrate {b['substrate_kg']:.5g} kg (growth and product "
            f"{b['substrate_growth_kg']:.5g}, maintenance {b['substrate_maintenance_kg']:.5g}); "
            f"cells {b['biomass_grown_kg']:.5g} kg dry; product {b['product_kg']:.5g} kg"
        )
        lines.append(
            f"  takes up {b['nitrogen_source_kg']:.5g} kg N source, {b['oxygen_kg']:.5g} kg O2; "
            f"gives {b['carbon_dioxide_kg']:.5g} kg CO2, {b['water_formed_kg']:.5g} kg water; "
            f"carbon to cells {b['carbon_to_biomass']:.3f}, product {b['carbon_to_product']:.3f}, "
            f"CO2 {b['carbon_to_co2']:.3f}; RQ {_num(b['rq'], '.3f')}"
            + (f"; not balanced: {', '.join(b['trace_elements'])}" if b["trace_elements"] else "")
        )
        lines.append(
            f"  OUR peak {ox['our_peak']:.4g}, mean {ox['our_mean']:.4g} mmol/(L h); CER peak "
            f"{ox['cer_peak']:.4g} mmol/(L h); RQ at peak {_num(ox['rq_peak'], '.3f')}"
        )
        lines.append(
            f"  C* {_num(ox['c_star_in'])} (inlet gas) / {_num(ox['c_star_out'])} (outlet gas, "
            f"y_O2 {_num(ox['y_o2_out'], '.4f')}) mol/m3, DO limit {_num(ox['c_min'])} mol/m3; "
            f"kLa required {_num(ox['kla_required'])} 1/h, declared "
            f"{_num(ox['kla_declared'])} 1/h"
        )
        lines.append(
            f"  air {ae['air_nm3']:.5g} Nm3 per batch, peak {ae['vvm_peak']:.3g} vvm (final "
            f"volume); O2 transfer efficiency peak {ae['transfer_efficiency_peak']:.3f}, mean "
            f"{ae['transfer_efficiency_mean']:.3f}; vent water {_num(ae['vent_water_kg'], '.4g')}"
            f" kg"
        )
        ag = sol["agitation"]
        if ag:
            lines.append(
                f"  agitation {ag['shaft_kw']:.4g} kW gassed, P/V "
                f"{ag['power_per_volume_final']:.3g} kW/m3 at harvest "
                f"({ag['power_per_volume_initial']:.3g} at inoculation)"
            )
        lines.append(
            f"  heat {ht['duty_gj']:.4g} GJ per batch (metabolic {ht['metabolic_gj']:.4g}, "
            f"agitation {ht['agitation_gj']:.4g}); peak duty {ht['duty_kw_peak']:.4g} kW, "
            f"cooling UA dT {_num(ht['cooling_kw'])} kW"
        )
        lines.append(
            f"  electricity {_num(el['total_kwh'], '.5g')} kWh per batch (agitation "
            f"{_num(el['agitation_kwh'], '.5g')}"
            + (" at the shaft" if ag and ag["at_shaft"] else "")
            + f", compressor {_num(el['compressor_kwh'], '.5g')}); "
            f"{_num(el['per_kg_product'], '.4g')} kWh per kg product"
        )
    return "\n".join(lines)
