# 0102. Propagate writes a compressor's and a pump's shaft power and outlet temperature

- **Status:** Proposed
- **Date:** 2026-12-11
- **Builds on:** [0059](0059-batch-models-write-their-energy-streams.md) (a model's duty on its energy
  stream)

## Context

`cheme process propagate` treats a `Compressing` or `Pumping` step as a pass-through: the
outlet keeps the inlet's flow and composition. It does not give the shaft power or the
discharge temperature. Plants type both by hand, or have a balance script compute them on the
`ideal_gas` data of `materials.yaml` at an assumed efficiency and cite the result as `assumed`
(core#411: process-library `polyethylene-1`, `propylene-pdh-1`, `catalytic-reforming-1`).
The discharge temperature then reaches the next step's duty only through a hand-copied value.

## Decision

- A block or step gets an optional `efficiency: {isentropic | polytropic, provenance,
  source}` (`MachineEfficiency`, exactly one of the two, a fraction in (0, 1]).
- A `Compressing` or `Pumping` pass-through (one material stream in, one out) with an
  efficiency is a machine for propagate (`chemeascode.domains.process.machines`):
  - compressor: ideal gas on each component's `ideal_gas` heat capacity. Isentropic: `T2s` at
    the inlet's entropy and the outlet pressure, `w = (h(T2s) - h(T1)) / eta_s`, `T2` from
    `h(T2) = h(T1) + w`. Polytropic: `int cp / T dT = R ln(P2 / P1) / eta_p`, `w = h(T2) -
    h(T1)`. One stage unless the step says `stages:` (below).
  - pump: incompressible liquid, `w = v dP / eta` on the `liquid_molar_volume`s (ideal mixing);
    `T2 = T1 + v dP (1 / eta - 1) / cp` where every `liquid_heat_capacity` is known.
- Propagate writes `T2` on the outlet's `temperature` and the shaft power `n w` on the energy
  stream at the node's `energy_port`, else its one energy stream in that is not heat (from the
  electricity utility or a driver). Both are `calculated`, with source `cheme process
  propagate: compressor|pump ...` and a fingerprint over the inlet's flow, composition and
  temperature, both pressures, the efficiency and the property data. A given or assumed
  outlet temperature or duty is compared (`cheme.process-duty` warning) and never overwritten,
  as for the models of ADR 0059.
- Multi-stage compression (amended, core#411): a compressor may give `stages: n` (an integer
  >= 1) and, from 2 stages, `intercooling: {temperature: K, provenance, source}` (`Machine`,
  `Intercooling`; `intercooling` with fewer than 2 stages is a schema error). The stages have
  equal pressure ratios `(P2 / P1)^(1/n)`, each at the step's efficiency, with the gas cooled to
  the intercooling temperature before stages 2 to n. The shaft power is the stages' sum, the
  outlet temperature the last stage's discharge, and the intercoolers remove `n sum_(k<n)
  (h(T_k) - h(Tc))`. Propagate writes that heat (out of the step) on its one heat energy
  stream that is not at `energy_port` (to or from a heating or cooling utility terminal), as
  `calculated` with source `cheme process propagate: compressor intercooler duty ...` and the
  compressor's fingerprint (with `stages` and `intercooling` in it), compared and never
  overwritten where given or assumed. Without such a stream, or with several, the heat and
  the stage discharges are reported in a `cheme.process-duty` info finding and not written:
  the intercoolers are drawn as one heat stream of the compressor step, not as separate
  steps. No default intercooler temperature: `stages: 2` or more without `intercooling` is a
  `cheme.process-duty` info finding naming the missing input, and nothing is written. A pump's
  `stages` change nothing (the same `v dP / eta`).
- No default efficiency. A compressor or pump whose two pressures are known and rise, but
  that has no `efficiency:`, gets a `cheme.process-duty` info finding naming the missing input.
  So does a machine lacking a pressure, the inlet temperature, the `ideal_gas` data or the
  `liquid_molar_volume`.
- `energy_port` on a compressor or pump with an efficiency is no `cheme.process-energy-port`
  warning.

## Consequences

- Positive: compressor and pump power and the discharge temperature come from the flowsheet's
  own data and go stale when they change. Plants no longer need balance scripts for one-stage
  machines, nor for intercooled multi-stage compressors of equal stage ratios.
- Negative: ideal gas only. Real-gas compressors (high pressure, near the dew point) are off by
  the compressibility. A plant then gives the values itself.
- Known limitations and follow-ups (core#411): unequal stage pressure ratios or efficiencies,
  interstage pressure drop, the condensate knocked out in an intercooler, and a warning for a
  condensable in the suction, are not done. Expanders are core#407.

## Evidence

- core#411.
- `src/chemeascode/domains/process/machines.py`, `propagate.py` (`discharge`,
  `_machine_duties`), `schema.py` (`MachineEfficiency`, `Machine`), `duties.py` (`rules`).
- `tests/test_machines.py`.
