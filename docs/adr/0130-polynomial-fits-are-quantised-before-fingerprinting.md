# 0130. Fitted polynomials are quantised before the simulation fingerprint

- **Status:** Accepted
- **Date:** 2027-01-02
- **Amends:** [0125](0125-simulation-fingerprint-rounds-floats-to-12-significant-digits.md)

## Context

ADR 0125 rounds every model float to 12 significant digits so that a run record made on macOS
is current on linux. It did not hold for user-defined compounds whose ideal-gas Cp comes from
Joback (core#653; acetone-1, cyclohexylamine-1, fatty-amines-1, epichlorohydrin-1 of the process
library). `simulation_compound` fits a quartic in T to thermo's Cp, and Joback's Cp is cubic:
the quartic coefficient is fit noise (about 1e-20, a different value per platform), which
relative rounding keeps to 12 digits. The `source` text also embedded the fit's largest
deviation (2.6e-15 on one platform, 4.1e-15 on the other).

## Decision

- `simulation_compound` passes the Cp coefficients through `quantised_polynomial`: each term
  `a_k * T_max^k` is kept to 1e-12 of the largest term over the range (`a_k` is rounded to a
  multiple of `1e-12 * scale / T_max^k` by rounding to the nearest multiple, then written with 12
  significant digits). A term below half that step is exactly 0.0. The simulator input and the fingerprint therefore agree.
- The source text states a largest deviation below 1e-9 as "below 1e-9" (it is rounding noise
  of the least-squares solve); larger deviations (TRC, Poling fits, about 1e-3) keep two
  significant digits.
- `fitted_cp_R` (also used by `cheme chemistry thermochemistry`) is unchanged.
- The log-transformed Antoine constants are one multiplication of a table value by `ln(base)`;
  12-digit rounding (ADR 0125) is enough, so they are left as they are.

## Consequences

- Positive: a record made on one platform is current on the other for Joback compounds.
- Negative: the model, and with it the fingerprint, of every plant with user-defined compounds
  changes (their Cp coefficients are rounded and the source text differs); their DWSIM run
  records are re-recorded at the next library pin bump.
- Known limitation: a value that lands on a rounding boundary can still differ between
  platforms, as with ADR 0125.

## Evidence

- core#653; amends the fingerprint contract of ADR 0125.
- `integrations/thermo.py` (`quantised_polynomial`), `tests/test_process_simulate_units.py`.
