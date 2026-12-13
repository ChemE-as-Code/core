# 0105. The exergy of exported steam at the mean temperature of raising it

- **Status:** Proposed
- **Date:** 2026-12-13
- **Builds on:** core#313 (the energy carrier of an LCA exchange, from the flowsheet's utility)

## Context

`cheme assess lca` gives an energy co-product its exergy per kWh from its carrier
(`inventory._carrier_exergy`), and exergy allocation shares the burdens by it. The process
library allocates exported steam by exergy (library ADR 0056). Heat and steam were priced at the
Carnot factor of their supply temperature, `3600 (1 - T0/T)` kJ/kWh, T0 = 298.15 K.

For steam that is too high. The kWh of exported steam are the heat that boiler feed water takes
up: liquid heating from the feed temperature, evaporation at `Tsat(p)` and any superheat. Most
of it goes in well below the supply temperature. The work that heat could give is
`Δh - T0 Δs`, so the exergy per kWh is the Carnot factor of the mean thermodynamic temperature
of the heating, `Tm = Δh/Δs`. With feed water at 105 °C, against IAPWS-95:

| Steam (library entry) | Carnot at T | At Tm | Overstated |
|---|---|---|---|
| 115 bar(a), 520 °C (ethylene-1 SHP) | 0.624 | 0.473 | +32 % |
| 41 bar(a), saturated (acrylonitrile-1) | 0.432 | 0.406 | +6 % |
| 40 bar(a), saturated (mto-olefins-1) | 0.431 | 0.404 | +7 % |
| 15 bar(a), saturated (formaldehyde-1) | 0.368 | 0.355 | +3 % |

`Δh` and `Δs` need water properties. Core's runtime dependencies do not include a steam table:
CoolProp and thermo are in the optional `props` extra, and the LCA must run without them. Options
weighed, all checked for `Tm` against IAPWS-95 (CoolProp HEOS) over 1 to 150 bar(a) and
saturation to 600 °C:

- Saturation properties from short correlations plus superheat on the ideal-gas heat capacity:
  short, but superheated steam at high pressure is far from ideal (the real superheat enthalpy at
  115 bar(a) is 1.7 times the ideal-gas one), so `Tm` is off by 1.4 % at 115 bar(a), 520 °C and
  2.2 % at 150 bar(a), 600 °C: outside the 1 % aimed at.
- IAPWS-IF97 regions 1 (liquid), 2 (vapour) and 4 (saturation temperature): about 90
  coefficients of a free, published standard, a page of pure Python; agrees with IAPWS-95 to
  better than 0.01 % in `Tm` over the whole range, and reproduces the release's verification
  values. Chosen.

## Decision

`_carrier_exergy` prices an energy co-product's kWh as follows (T0 = 298.15 K), and its
`properties.source` says which way and with which inputs:

1. **Electricity:** 3600 kJ/kWh (unchanged).
2. **Steam with its pressure:** `3600 (1 - T0/Tm)`, with `Tm = Δh/Δs` from feed water at the
   steam's pressure and the feed temperature to the steam at its pressure and supply
   temperature, by IAPWS-IF97 (IAPWS R7-97(2012), regions 1, 2 and 4), implemented in
   `domains/process/thermodynamics/water.py`.
   - **Feed temperature:** the utility's `return_temperature` where the flowsheet gives one (the
     water the steam's heat is counted from; returned as saturated condensate, the kWh are the
     latent heat alone and `Tm` is the saturation temperature). Otherwise **105 °C, ASSUMED**: the
     outlet of a deaerator at about 1.2 bar(a), the usual last stage before the boiler feed pump
     on industrial steam systems. Feed water is often warmer after economisers, but those are
     part of the boiler that raises the steam, whose heat the kWh count; condensate returned cold
     or make-up water would be cooler. 105 °C is the common, round, stated value; a plant that
     knows better states its return temperature.
   - A supply temperature up to 2 K under the saturation temperature is read as dry saturated
     steam (a rounded saturation temperature); feed water at or above saturation is saturated
     liquid.
   - Outside the regions implemented (above 165.29 bar(a), where saturation enters IF97 region
     3, or above 800 °C) or more than 2 K under saturation: the Carnot factor at the supply
     temperature, as before, with the reason in the source.
3. **Steam without a pressure:** the Carnot factor at the supply temperature, as before; the
   source says it is not the mean temperature. (`cheme.lca-carrier-level` already reports the
   missing pressure.)
4. **Heat or cold with a return temperature** beyond the supply (lower for heat, higher for
   cold): a sensible-heat carrier, `Tm` the log-mean of supply and return; heat
   `3600 (1 - T0/Tm)`, cold `3600 (T0/Tm - 1)`.
5. **Otherwise** heat and cold at the Carnot factor of the supply temperature, as before.

The `Carrier` and the dataset schema are unchanged: the return temperature is read from the
flowsheet's utility when the exergy is computed, not stored on the carrier.

## Consequences

- Positive: exported steam no longer takes a share of the burdens it does not carry: high-
  pressure superheated steam the most (ethylene-1's SHP falls from 2247 to 1704 kJ/kWh).
- Positive: no new dependency; the water properties are a public standard, tested against its
  own verification values and, where CoolProp is installed, against IAPWS-95.
- Negative: the exergy of exported steam depends on an assumed feed temperature unless the
  flowsheet states one; 105 °C against 30 °C changes `Tm` of 40 bar(a) saturated steam by about
  6 % and its exergy per kWh by about 9 %.
- Negative: library datasets that allocate steam by exergy change on the next `cheme assess lca`
  (their published shares move by the percentages above).
- Limitations: wet steam is not represented (the carrier has no quality); the feed pump's work
  is not counted as heat; supercritical steam and steam above 800 °C keep the Carnot factor.
  Explicit `allocation.properties.<product>.exergy` values still override the carrier.

## Evidence

- Branch `feat/steam-exergy-mean-temperature`.
- `src/chemeascode/domains/process/thermodynamics/water.py`,
  `src/chemeascode/domains/assessment/lca/inventory.py` (`_carrier_exergy`,
  `_steam_mean_temperature`, `FEED_WATER_C`).
- Tests: `tests/test_water_if97.py`, `tests/test_lci_dataset_v2.py`.
- Docs: `docs/framework/lca.md` (Energy carriers).
- IAPWS R7-97(2012), *Revised Release on the IAPWS Industrial Formulation 1997 for the
  Thermodynamic Properties of Water and Steam*, www.iapws.org.
