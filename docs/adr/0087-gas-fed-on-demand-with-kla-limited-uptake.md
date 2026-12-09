# 0087. A gas fed on demand at constant pressure, its uptake limited by kLa

- **Status:** Accepted
- **Date:** 2026-12-09

## Context

A hydrogenator runs at constant pressure: the regulator feeds hydrogen as the liquid takes it
up, and the gas-liquid transfer, not the kinetics, often limits the rate. The semi-batch model
(ADR 0050, 0054, 0074) knew only scheduled doses and a dosed gas's fixed `absorbed` share, and
its rate laws were effective rates without interphase transfer. So the hydrogen per batch, its
peak rate (the compressor's and regulator's sizing), the gas-limited regime and the nitro
compound that accumulates while the gas limits could not be reported (core#454; process-library
`4-aminophenol-1` L-1/L-6, `ibuprofen-1` L-2, `hexamethylenediamine-1` L-5, #1404).

## Decision

- **Schema (optional, additive).** A `batch.dosing` entry may give `on_demand: {gas, pressure,
  kla, henry: {points, provenance, source}, provenance, source}` instead of `time` or
  `profile`: one per batch, an isothermal batch, no `start`, `after_initiation`, `absorbed` or
  `heat_of_solution`. Its stream carries only the gas; its flow is the supply, the most the
  batch may draw. A dose without `on_demand` dumps and fingerprints as before.
- **Uptake.** At each moment the dissolved gas is quasi-steady: the reactions' consumption at
  the dissolved amount `n` equals the transfer `kLa (n* - n)`, `n* = x*/(1 - x*) N_L` (the
  liquid's moles without the gas or a solid), `x* = pressure / H(T)` (Henry's law, the gas
  phase of the gas alone). Regula falsi on `n` in `(0, n*]`; where even an empty liquid's demand
  is above `kLa n*` (a rate of zero order in the gas) the uptake is `kLa n*` and the reactions
  consuming the gas are scaled to it by the existing used-up-reactant rule (#300). So the uptake
  is `min(kinetic demand, kLa (c* - c_L))`. The transfer **limits** a moment when the demand of a
  saturated liquid is above `kLa c* V_L` (for a law of first order in the gas: `c_L < c*/2`).
- **Dose follows consumption.** The gas's hold-up is not integrated (its derivative is 0); the
  uptake is a running total in the state, dosed after the run so that the extents and the outlet
  close. A batch drawing more than its supply (beyond `SUPPLY_TOLERANCE`, 1e-3) is refused with
  what it draws; what it does not draw leaves by the vent, else with the liquid, with a note and
  a `cheme.process-reactor` warning naming the flow to set.
- **Reported** (`process reactors`, `TankResult.on_demand`): the gas drawn (kmol and kg per hour
  of charge, the batch's basis), its peak rate (kmol/s, kg/h, kmol/(s m3) of the content at the
  end) and when, the time and share of the batch the transfer limited, `feed_limited_by` (the
  gas, or None) and a profile.
- **Hazards.** The cooling-failure potential leaves the gas's supply open: the gas never limits
  an extent (the accumulated reactants react with the gas they need; the gas cut-off is the
  interlock, conservative). `reactor-hazards` reports `on_demand` and warns
  `cheme.reactor-hazard-gas-limited` with `feed_limited_by` set: the dose outruns the uptake and
  the dosed reactant accumulates.
- **Catalyst.** A slurry catalyst is a component charged as a solid phase (`batch.solids`, ADR
  0074) and leaves with the liquid to the filter; nothing new.
- **Sources.** `kla` is a value with a source (a measurement, a vendor's figure). No kLa
  correlation is added: van't Riet's (1979) is for air-water in sparged vessels, and we did not
  verify its coefficients and ranges for this change. The example's Henry constant of H2 is
  water's from Sander (2023), `Hscp = 7.8e-6 mol/(m3 Pa)` at 298.15 K, `d ln Hscp / d(1/T) =
  530 K` (Fernandez-Prini et al. 2003, as listed there), converted with water's molar volume
  (ASSUMED at both temperatures); an organic solvent needs its own constant.

## Consequences

- A hydrogenation (or an oxidation with O2, a carbonylation with CO) at constant pressure is
  written as it runs; the example `examples/process-hydrogenation` (FIXTURE kinetics, kLa and
  liquid data) switches from kinetic control (kLa 1 1/s) to transfer control (0.3: part of the
  batch; 0.05: throughout, the nitro compound accumulating to 0.72).
- Assumptions (reported by the model basis): the gas phase is the gas alone at its partial
  pressure, its sensible heat and heat of solution are left out, its hold-up is not accumulated.
- Not covered: a kLa correlation, an adiabatic or reflux batch, a gas fed on demand into a batch
  without a scheduled dose screened as a semi-batch (no accumulation profile), the recipe's
  per-batch hydrogen line, the hazard screen's network and end-state contents (they take the
  vessel's content without the gas), a falling pressure (a dead-end reactor without regulator).

## References

- Sander, R. (2023) Compilation of Henry's law constants (version 5.0.0) for water as solvent,
  Atmos. Chem. Phys. 23, 10901-12440 (replaces version 4.0, Atmos. Chem. Phys. 15, 4399-4981,
  2015).
- Stoessel, F. (2008) Thermal Safety of Chemical Processes, Wiley-VCH (accumulation, MTSR).
- ADR 0050, 0054, 0071, 0074; core#300 (used-up reactants); core#454.
