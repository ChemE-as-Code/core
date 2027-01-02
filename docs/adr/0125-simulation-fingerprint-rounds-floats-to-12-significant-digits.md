# 0125. The simulation fingerprint rounds floats to 12 significant digits

- **Status:** Accepted
- **Date:** 2026-12-28
- **Amended by:** [0130](0130-polynomial-fits-are-quantised-before-fingerprinting.md) (fitted Cp coefficients are quantised before the fingerprint)

## Context

The model fingerprint (`translate.fingerprint`) hashes the simulator model as JSON. The model
holds derived floats: the Joback ideal-gas Cp fitted at run time and the log-transformed
Antoine constants of user-defined compounds
(`domains/process/simulation/user_compounds.py`). They are computed with libm functions
(`log`, `exp`, `pow`) that differ in the last ulp between macOS and glibc, so a record made on
one platform was reported `cheme.process-sim-run-stale` on another with identical inputs
([issue #536](https://github.com/ChemE-as-Code/core/issues/536)).

Rounding inside `value_fingerprint` would fix it but that function fingerprints every
calculated value of every domain: all of them would go stale.

## Decision

`translate.fingerprint` passes the model through `round_floats` before `value_fingerprint`:
every float (in dicts, lists, tuples) becomes `float(f"{x:.12g}")`. Bools, ints, NaN and
infinities are left alone. `value_fingerprint` is unchanged. A float whose repr has at most 12
significant digits (`101325.0`, `0.79`, `350.15`) is returned bit-identical.

The IDAES worker fingerprint (`worker_model.fingerprint`) is unchanged: it hashes the
flowsheet, the configuration and the byte fingerprints of input files, not derived model
floats. The crosscheck fingerprints hash files and copy the recorded model fingerprint.

## Consequences

- Positive: the fingerprint no longer depends on libm; one record is valid on every platform.
- Negative: a change of a model float below the 12th significant digit is not detected
  (acceptable: far below any input precision).
- Negative, once: floats that are not exact decimals (a unit conversion giving
  `36.533500000000004`) now hash rounded, so existing run records go stale. Measured on the
  process library: all 13 records change. They are refreshed by `cheme process simulate --fill`.

## Evidence

- [Issue #536](https://github.com/ChemE-as-Code/core/issues/536)
- `tests/test_process_simulate.py` (`test_fingerprint_*`)
