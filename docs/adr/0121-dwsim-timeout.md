# 0121. A per-plant DWSIM timeout

- **Status:** Proposed
- **Date:** 2026-12-23

## Context

Issue #600 reports that the three recycles in p-xylene-1 converge after the
900-second DWSIM limit expires.

## Decision

Allow a positive finite number of seconds in the optional top-level `timeout_s`
field of `process/simulation.yaml` for DWSIM. Keep the 900-second default.
Apply the limit to each worker invocation and name the setting on timeout.

## Consequences

Plants can allow longer solves without changing the model fingerprint.
A stalled worker can also run longer. A coupled calculation can invoke the
worker several times and exceed this limit in total.

## Evidence

- [Issue #600](https://github.com/ChemE-as-Code/core/issues/600)
- `domains/process/simulation/schema.py`, `domains/process/simulation/run.py`,
  `integrations/dwsim.py` and `tests/test_process_simulate.py`
