# 0103. Propagate writes the outlet temperature of an adiabatic mixer

- **Status:** Proposed
- **Date:** 2026-12-11
- **Builds on:** [0059](0059-batch-models-write-their-energy-streams.md) (a conversion step's duty on
  `liquid_heat_capacity` or the ideal-gas enthalpy)

## Context

`cheme process propagate` writes a mixer's outlet flow and composition, but no temperature.
Library entries (process-library `nitrobenzene-1`, `vinyl-acetate-1`, `benzyl-chloride-1`,
`pet-1`, `polyethylene-1`, `polycarbonate-1`, `propylene-glycol-1`, `sulfur-recovery-1` and
others, core#399) solve the adiabatic balance of their mixers in a `scripts/balance.py` and cite
the result as `assumed`. The temperature often feeds the duty propagate writes for a conversion
step downstream (ADR 0059), so the script and propagate had to be run in turn.

The data are already in `process/materials.yaml`: `liquid_heat_capacity` (the still and the
conversion-step duty read it) and `ideal_gas`.

## Decision

A `Mixing` step (or subclass, a step or block) with one material outlet and **no energy
stream** is adiabatic. Once its outlet's flow and composition are known and every inlet that
carries flow has a temperature, propagate solves `sum_in H(n_in, T_in) = H(n_out, T_out)` for
`T_out` and writes it as `calculated` (source `cheme process propagate: mixer <id> from
<inlets>`, fingerprint: the inlets' flows, compositions and temperatures and the components'
heat-capacity data). It never overwrites a given or assumed outlet temperature.

Enthalpies are taken as for a conversion step's duty (ADR 0059): a component's
`liquid_heat_capacity` (constant), or its ideal-gas enthalpy in a stream said to be vapour
(`phase: vapor`) or where it has no liquid heat capacity. The outlet is vapour where it is said
to be, or where every flowing inlet is. Inlets all at one temperature give it to the outlet
whatever the data.

Not in the balance: heats of mixing or solution, and phase changes. A component vapour in one
stream and liquid in another, or one with neither datum, leaves the temperature unknown, and
propagate reports it with the new rule **`cheme.process-mixer-temperature`** (info): the mixer,
what is missing (the heat capacity of named components, the latent heat of named components, or
the temperature of named inlets when some inlets have one), and the hint to give the data or the
outlet's temperature. A mixer whose inlets have no temperature at all says nothing.

## Consequences

- The mixers' balance scripts can be dropped where a constant liquid heat capacity or ideal
  gases suffice; the written temperature reaches a downstream conversion step's duty in the same
  run.
- A flowsheet whose mixer outlets had no temperature gets one on the next `--fill`, and
  `--check` reports it as derivable (`cheme.process-propagate-not-filled`).
- A given or assumed outlet temperature is not compared with the balance (left for later).
- Left of core#399: the adiabatic conversion step (`mode: adiabatic`, liquid and ideal-gas
  basis), which needs a declaration propagate reads, and a `heat_of_mixing` term.
