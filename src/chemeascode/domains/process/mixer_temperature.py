"""The outlet temperature of an adiabatic mixer (core#399, ADR 0104).

A ``Mixing`` step (or a subclass) with one material outlet and no energy stream exchanges no heat
and does no work: its outlet's enthalpy is its inlets', ``sum_in H(n_in, T_in) = H(n_out,
T_out)``, solved for ``T_out``. Each component's enthalpy is taken as the duties of a conversion
step take it (:func:`.duties._sensible`): its ``liquid_heat_capacity`` (constant), or its
ideal-gas enthalpy (``ideal_gas`` data) in a stream said to be vapour or for a component without a
liquid heat capacity. The outlet is vapour where it is said to be, or where every inlet that
carries flow is. Heats of mixing and of solution, and phase changes, are not in the balance: a
component on the liquid basis in one stream and the ideal-gas one in another (vapour mixed into a
liquid) leaves the temperature unknown, as does a component with neither datum. Inlets all at one
temperature give it to the outlet whatever the data.
"""

from __future__ import annotations

from typing import Any

from chemeascode.domains.process.duties import _stream_temperature

#: K: the reference temperature of the enthalpies (any one gives the same outlet temperature).
T_REF = 298.15


def _basis(comp: Any, vapour: bool) -> str | None:
    """``gas`` or ``liquid``: how a component's enthalpy is taken in a stream (vapour or
    not), as :func:`.duties._sensible` takes it; None without the data."""
    cp = getattr(comp, "liquid_heat_capacity", None)
    if getattr(comp, "ideal_gas", None) is not None and (vapour or not cp):
        return "gas"
    return "liquid" if cp else None


def _enthalpy(comps: Any, moles: dict[str, float], bases: dict[str, str], kelvin: float) -> float:
    """kJ/h of *moles* (kmol/h) at *kelvin* from :data:`T_REF`, each component on its basis."""
    total = 0.0
    for name, n in moles.items():
        c = comps.get(name)
        if bases[name] == "gas":
            total += n * (c.ideal_gas.enthalpy(kelvin) - c.ideal_gas.enthalpy(T_REF))
        else:
            total += n * c.liquid_heat_capacity * (kelvin - T_REF)
    return total


def _vapour(stream: Any, case: str) -> bool | None:
    phase = getattr(stream.state.get(case), "phase", None)
    return None if phase is None else phase.value == "vapor"


def outlet_temperature(
    process: Any, ins: list[Any], out: Any, case: str, moles: dict[str, dict[str, float]]
) -> tuple[float | None, str, dict[str, Any]]:
    """(K, why not, the inputs) of the adiabatic mixing of *ins* into *out* in *case*; *moles*
    the kmol/h by component of each inlet (stream id ->). The temperature is None, with what it
    lacks, when it cannot be found; the inputs are what it depends on besides the streams'
    flows and compositions (the fingerprint)."""
    live = [s for s in ins if any(moles[s.id].values())]
    temps = {s.id: _stream_temperature(process, s, case) for s in live}
    inputs: dict[str, Any] = {"temperature": temps}
    if not live:
        return None, "", inputs
    if lacking := [sid for sid, t in temps.items() if t is None]:
        # nothing said when no inlet has one (a flowsheet without temperatures)
        why = "the temperature of inlet(s) " + ", ".join(lacking)
        return None, why if len(lacking) < len(temps) else "", inputs
    if len({round(t, 9) for t in temps.values()}) == 1:  # type: ignore[arg-type]
        return next(iter(temps.values())), "", inputs
    comps = process.components()
    vapour = {s.id: bool(_vapour(s, case)) for s in live}
    said = _vapour(out, case)
    out_vapour = said if said is not None else all(vapour.values())
    total: dict[str, float] = {}
    for s in live:
        for n, v in moles[s.id].items():
            if v:
                total[n] = total.get(n, 0.0) + v
    names = sorted(total)
    inputs["phases"] = {**vapour, out.id: out_vapour}
    inputs["heat_capacity"] = {
        n: [
            getattr(comps.get(n), "liquid_heat_capacity", None),
            g.model_dump(mode="json")
            if (g := getattr(comps.get(n), "ideal_gas", None)) is not None
            else None,
        ]
        for n in names
    }
    out_bases = {n: _basis(comps.get(n), out_vapour) for n in names}
    in_bases = {
        s.id: {n: _basis(comps.get(n), vapour[s.id]) for n, v in moles[s.id].items() if v}
        for s in live
    }
    if no_data := [n for n in names if out_bases[n] is None]:
        return None, "the liquid_heat_capacity (or ideal_gas data) of " + ", ".join(no_data), inputs
    # a component vapour on one side and liquid on the other condenses or boils, whatever its
    # data; one on two enthalpy bases is the same in disguise
    changing = sorted(
        {
            n
            for s in live
            for n, b in in_bases[s.id].items()
            if b != out_bases[n] or vapour[s.id] != out_vapour
        }
    )
    if changing:
        return (
            None,
            "the latent heat of "
            + ", ".join(changing)
            + " (vapour in one stream, liquid in another: the mixer's balance has no phase "
            "change; give the outlet's temperature)",
            inputs,
        )
    h_in = sum(
        _enthalpy(comps, {n: v for n, v in moles[s.id].items() if v}, in_bases[s.id], temps[s.id])  # type: ignore[arg-type]
        for s in live
    )
    # H(out, T) rises with T: bisect between the coldest and the hottest inlet (no heat of
    # mixing, so the outlet lies between them)
    low, high = min(temps.values()), max(temps.values())  # type: ignore[type-var]
    for _ in range(200):
        mid = 0.5 * (low + high)  # type: ignore[operator]
        if _enthalpy(comps, total, out_bases, mid) < h_in:
            low = mid
        else:
            high = mid
        if high - low < 1e-9:  # type: ignore[operator]
            break
    return 0.5 * (low + high), "", inputs  # type: ignore[operator]
