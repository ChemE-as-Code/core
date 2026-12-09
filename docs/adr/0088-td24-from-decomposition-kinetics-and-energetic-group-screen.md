# 0088. TD24 from measured decomposition kinetics, and an energetic-group screen

- **Status:** Accepted
- **Date:** 2026-12-09

## Context

`cheme process reactor-hazards` took TD24 only from `hazard.td24` (ADR 0058 and before): a
team holding DSC or ARC kinetics of the decomposition had to work out TD24 by hand, and a step
with a nitro compound usually ended without a Stoessel class (core#455, seen in
process-library#1404 and #1406). Nothing flagged a component able to decompose violently.
Options considered: estimate TD24 from the DSC onset (the Keller rule, an empirical
correlation), or calculate it from measured kinetics with the adiabatic time to maximum rate of
Townsend and Tou (1980), the method Stoessel (2008) uses. An estimate would give a class
without data; the calculation gives one only from data.

## Decision

- The reactor's `hazard` takes an optional `decomposition: {onset, dH_d, Ea, A | q_ref at
  T_ref, order: zero, cp, mass_fraction, provenance, source}` (`domains/process/schema.py`,
  `Decomposition`). `domains/safety/decomposition.py` calculates TMRad(T) = cp R T^2 / (q(T)
  Ea) and TD24 where TMRad = 24 h, adiabatic and zero order (first-order kinetics enter with
  their rate at zero conversion, on the safe side), and labels the result as calculated from
  measured data with its assumptions. It refuses rather than extrapolates: incomplete kinetics
  (no Ea; no A with dH_d nor q_ref at T_ref; no cp), a TD24 at or above the measured onset,
  TMRad not passing 24 h between 200 and 900 K, or Ea/(R T) <= 2.
- Precedence: a given `hazard.td24` is used; a calculated TD24 more than 5 K (ASSUMED) from it
  is reported (`cheme.reactor-hazard-decomposition`, warning). Without `td24` the calculated
  TD24 sets Stoessel's class. TMRad at T_p and at the MTSR are reported.
- `domains/safety/energetic.py` screens every component with a `smiles` against the groups of
  `domains/safety/data/energetic-groups.yaml` (UN Manual of Tests and Criteria, Appendix 6,
  Table A6.1; Bretherick, Urben 2017), through RDKit in `integrations/rdkit.py` (extra
  `chemistry`, imported lazily), and gives the UN oxygen balance of a CHNO formula. A match is
  a finding asking for calorimetry, never a class: `cheme.reactor-hazard-energetic` (warning
  on a reactor without a TD24, info where the oxygen balance is below -200 %; info on
  `process/materials.yaml` for a component in no screened reactor, and without RDKit). A
  cyanide is a toxic-release hazard, `cheme.reactor-hazard-toxic` (info), not an energetic one.
- New JSON keys appear only when they hold something (`decomposition`, `energetic` per
  reactor, top-level `energetic`): a plant without them reports as before.
- Skill `reaction-calorimetry-and-energetic-materials` (domains/safety) covers the tests,
  recording the data, Keller and Yoshida as screening flags only, and nitroalkane hazards.

## Consequences

- Positive: a step with measured kinetics gets a class; an energetic component is visible
  before anyone heats it; the data's source is recorded on the reactor.
- Negative: a plant with a SMILES of a nitro compound, peroxide or acetylene in a reactor
  without TD24 gets a new warning (`reactor-hazards` exits 1) until calorimetry is recorded.
- Limitations: zero order only (nth-order and autocatalytic kinetics, the phi correction of a
  test cell and heat losses are not modelled); the screen needs a SMILES and RDKit; the SMARTS
  encode the named groups and are not exhaustive; Keller and Yoshida are not implemented.

## Evidence

- core#455.
- `src/chemeascode/domains/safety/decomposition.py`, `energetic.py`,
  `data/energetic-groups.yaml`, `reaction_hazards.py`; `tests/test_decomposition_td24.py`
  (nitroethane, Wang, Ng and Mannan, Ind. Eng. Chem. Res. 48 (2009) 8745: TD24 519.3 K).
