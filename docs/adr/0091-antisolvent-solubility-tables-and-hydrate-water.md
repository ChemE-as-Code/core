# 0091. Antisolvent solubility tables over temperature and solvent fraction, and a hydrate's bound water at the dryer

- **Status:** Accepted
- **Date:** 2026-12-09

## Context

The crystallizer of ADRs 0025, 0056 and 0076 crystallizes one solute from one solvent. An
antisolvent could only be a spectator with Setschenow coefficients on the molal scale. That
form fits salting out by a dissolved salt, not a change of solvent composition. Three library
entries need drowning out: cyanocobalamin from acetone/water (process-library#1406), thiamine
diphosphate tetrahydrate with 4-5 volumes of methanol or ethanol (#1405), and Tris in
water-methanol (#1404). The tetrahydrate also raises a dryer question. A residual-moisture
specification below the crystal's water of crystallisation can only be met by dehydrating the
crystal, and nothing reported that (core#458).

Options considered:

- An activity-coefficient model of the mixed solvent (UNIFAC or NRTL for the solute): it needs
  the solid's fusion data and parameters that the entries do not have.
- A predictor (COSMO-RS or ML; core#385): it gives screening evidence, not design data.
- Measured solubility over temperature and solvent composition, as the literature reports it:
  chosen. The Jouyban-Acree model is an optional way across the composition, with fitted
  constants and their source.

## Decision

Every new field is optional and is left out of a model dump when it is not given. A flowsheet
without the new fields solves, fingerprints and reports as before.

- **`solubility.table: {antisolvent, temperatures, fractions, values, jouyban_acree}`** gives
  the solubility over temperature (K) and the antisolvent's mass fraction in the solute-free
  solvent mixture. Its basis is the solute-free mixture: kg per kg (`kg/kg_solvent`), mol per kg
  (`mol/kg_solvent`, a new unit allowed only with a table) or the solute's mass fraction in
  the saturated solution.
  - It replaces `points` and `value`. It cannot be combined with `measured_in`, `salting_out`,
    `transfer` or `unit: kg/kg_liquor`.
  - The antisolvent is the crystallizer's one spectator (`spectators: [ANTISOLVENT]`). It is
    carried unchanged with the liquor. Other spectators, a second liquid and evaporation are
    refused with a table: the vapour of a mixture and a three-solvent table are not modelled.
  - The mother liquor is saturated at its own solute-free composition, `w = A / (W_free + A)`.
    This gives `C = (S - s(w) (W + A)) / (a - s(w) (1 - a))`, the per-liquor form of ADR 0056.
    A hydrate takes its water from the free solvent and so raises `w`. That case is solved by
    successive substitution, the same way as the hydrate's salting-out correction.
  - Inside the data the table is read bilinearly. With `jouyban_acree: {constants: [J0, J1,
    J2], provenance, source}` it is read across the fractions by `ln s_m = f1 ln s1 + f2 ln s2 +
    (f1 f2 / T) sum_i J_i (f1 - f2)^i` (Jouyban 2008). In that form `f1` is the antisolvent's
    fraction and `s1`, `s2` are the table's neat-solvent columns, each linear in temperature.
    The constants must have been fitted on the table's unit. The report gives the model's
    largest deviation from the table's own intermediate values.
  - Outside the table's temperatures or fractions the case is refused, never extrapolated:
    `cheme.process-crystallizer` in validate (the temperature) and
    `cheme.process-crystallizer-unsupported` in the report (a composition the solution reaches).
- **The antisolvent's consumption and destination.** `cheme process crystallizers` reports
  `antisolvent` with these fields:
  - its solute-free mass fraction in the mother liquor;
  - how the table was read;
  - the kg fed per kg of product (the cake's crystals);
  - the kg/h leaving by each outlet role;
  - the stream and node each outlet goes to, and whether that node is a product.

  An info finding, `cheme.process-crystallizer-antisolvent`, says the same, so that the still
  or solvent recovery and the LCA are not forgotten. The antisolvent already travels on the
  mother liquor's stream as a component; nothing new is needed for the LCA to see it.
- **A hydrate at the dryer.** `dryer.hydrate: {crystal, anhydrous, water}` names a hydrate in
  the product.
  - The water per formula unit comes from the formulas: the crystal must be the anhydrous
    component plus n > 0 of the volatile `water`, otherwise `cheme.process-dryer` reports an
    error.
  - The crystal's water stays in the product, so the crystal is not a volatile.
  - The solution reports the bound water's mass fraction of the product.
  - A residual moisture below that fraction gives the warning `cheme.process-dryer-hydrate`.
    The moisture is the free volatiles' mass fraction. A total-water specification (loss on
    drying, Karl Fischer) that low is reached only by over-drying, which loses crystal water.
- **Hydrates at the crystallizer** stay as ADR 0025 declared them. The crystal's formula is the
  solute's plus n solvent, and the product's crystals include that water.
- **Predicted solubilities** are screening evidence only. A table built from a prediction
  carries `provenance: assumed` and names the method in `source`. The model basis is then not
  sourced. No predictor is part of the crystallizer.

## Consequences

- Positive: drowning-out crystallizations get a predictive basis within measured data, and the
  antisolvent's load on the still is visible per kg of product. Over-drying a hydrate is
  flagged at the dryer.
- Positive: the acceptance case is reproduced. The Tris table of Schindler, Robinson and Bates
  (1968) is read back exactly at every point, and the case is refused outside 15-35 C
  (`tests/test_antisolvent_crystallization.py`).
- Negative: a table must be measured (or ASSUMED). Linear interpolation between sparse
  fractions can be poor where the solubility falls steeply, which is what the Jouyban-Acree
  option is for. Jouyban-Acree constants are a fit and carry their own source.
- Left open:
  - A hydrate's transition (anhydrous and hydrate forms, a transition temperature or water
    activity): it needs phase data that the entries do not have, so the crystallizer keeps one
    declared form.
  - The dryer's dehydration kinetics: it needs data. The warning says the model keeps the
    crystal water.
  - A three-solvent table, or an antisolvent with other dissolved spectators.
  - Evaporation from a solvent mixture.
  - A predictor (core#385).
- The library entries do not change until they adopt these fields.

## Evidence

- core#458; this ADR's PR.
- `src/chemeascode/domains/process/crystallization.py` (`table_value`, `table_solubility`,
  `jouyban_acree`, `jouyban_deviation`, `antisolvent_entry`, `_equilibrium`), `dryer.py`
  (`hydrate_form`, `hydrate_entry`), `schema.py` (`SolubilityTable`, `JouybanAcree`,
  `DryerHydrate`), `model_basis.py`.
- `tests/test_antisolvent_crystallization.py`.
- Schindler, P., Robinson, R. A. and Bates, R. G. (1968), "Solubility of
  tris(hydroxymethyl)aminomethane in water-methanol solvent mixtures and medium effects in the
  dissociation of the protonated base", J. Res. Natl. Bur. Stand. 72A(2), 141-148,
  doi:10.6028/jres.072A.014, Table 2: solubility in mol per kg of solvent at 15, 25 and 35 C and
  0-100 wt % methanol. The entry at 35 C and 70 wt % is printed as 2.503, but the paper's own
  Table 3 (log m-gamma_B = 0.549) implies about 2.05. The test keeps the printed value; a
  plant should not take that entry without checking it.
- Jouyban, A. (2008), "Review of the cosolvency models for predicting solubility of drugs in
  water-cosolvent mixtures", J. Pharm. Pharm. Sci. 11(1), 32-58, doi:10.18433/j3pp4k (the
  Jouyban-Acree model).
