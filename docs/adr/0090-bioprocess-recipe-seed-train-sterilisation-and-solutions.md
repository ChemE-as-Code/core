# 0090. Bioprocess recipe: seed train, sterilisation, CIP/SIP uses and solutions

- **Status:** Accepted
- **Date:** 2026-12-09

## Context

A recipe unit procedure was one vessel and its operations had no sterilisation, inoculation or
cleaning-in-place semantics (core#457). Bioprocess entries of the process library
(process-library#1405, #1406; `monoclonal-antibody-1` lessons L-8 and L-9) lumped the seed
train into the fermenter, typed the steam of sterilisation by hand and wrote media, buffers,
eluents and cleaning solutions as hand-made stream compositions and per-batch masses.

Options considered: a separate seed-train file (a second place for one batch's timeline); a
Del-factor sterilisation model (needs the medium's contamination load and kill kinetics, which
concept-stage entries do not have); writing consumables into `lca/lca.yaml` from the recipe
(two copies of one figure). Chosen: everything in the recipe, the kill left to the stated hold,
and LCA consumables that reference the recipe's per-batch uses.

## Decision

- `process/recipe.yaml` (`cheme/recipe/v1`, optional fields only):
  - `UnitProcedure.seed_train: [{id, volume | inoculum_ratio, transfer_fraction, parallel,
    duration | operations, vessel}]`. Each stage's working volume is given or the previous
    stage's transfer over its inoculum ratio (both given and not matching within 1 %:
    `cheme.recipe-seed` warning); its vessel is given or sized at its fill fraction (default
    0.8) to the R10 sizes; it is a unit of its own (`<procedure>/<stage>`) in the cycle and the
    bottleneck. Each stage's (and the unit's) first `inoculate` operation, else its start, falls
    on the start of the previous stage's first `transfer`, else its end.
  - Operation kinds `sterilise`, `cip`, `sip` and `inoculate`; `ferment` is not added (`react`
    with a duration is the same).
  - `Operation.sterilise: {mode, hold_temperature, hold, start_temperature, end_temperature,
    volume, density, heat_capacity, steam_latent_heat, flow, heat_recovery, heat_up}` instead
    of a duration (`domains/process/sterilisation.py`): `batch` heats the medium and the
    vessel's `metal_heat_capacity` (ADR 0063) on the jacket, holds and cools it, each jacket
    time `C/(UA) ln((T_m - T_0)/(T_m - T_1))`; `continuous` fills at `flow`, the economiser
    recovering `heat_recovery`; `vessel` (a `sip`) heats the metal with live steam over a given
    heat-up. Steam per batch is the heat-up's heat over the latent heat (condensate saturated;
    hold losses not counted). Defaults, reported as assumed: 121 degC hold (Doran 2013, ch.
    14), water-like 1000 kg/m3 and 4.18 kJ/(kg K), 2163.5 kJ/kg (saturated steam at 300 kPa(a),
    IAPWS-95). A hold outside 100 to 160 degC is refused.
  - `Operation.uses: [{id, material | solution, amount, unit}]`: per batch, reported with the
    sterilisations' steam as `uses` keyed `<procedure>/<operation>/<use>[/<component>]`.
- `process/solutions.yaml` (`cheme/solutions/v1`, `cheme process solutions`,
  `domains/process/solutions.py`): solutions by molarity, g/L or wt% in a solvent (default
  water) that makes up the rest, with a volume and a density (default 1000 kg/m3, water-like,
  assumed), expanded to kg, mass and mole fractions. Rules `cheme.solutions-schema`,
  `-reference`, `-closure`, reported by validate with the recipe's.
- `lca/lca.yaml` consumables take `from_recipe: [glob, ...]` instead of `per_batch`: the
  matched uses summed (kg or m3, as the unit's kind) times the batches per year over the hours,
  as ADR 0053; no match is `cheme.lca-per-batch`.

## Consequences

- Positive: a seed train is sized and counted in the cycle; steam, caustic, acid and water per
  batch follow the recipe into the LCA without copies; media closes by construction.
- Negative: `recipe.py` grows further; a seed stage has no flowsheet step (its time is given).
- Known limitations: no Del factor or kill kinetics; no hold losses or condensate subcooling;
  continuous sterilisation's cooling water not reported; stage sterilisation steam is not
  written on an energy stream of the flowsheet; the TEA does not take the uses yet.

## Evidence

- core#457; `src/chemeascode/domains/process/recipe.py`, `sterilisation.py`, `solutions.py`,
  `src/chemeascode/domains/assessment/lca/inventory.py`.
- `tests/test_recipe_bio.py`,
  `tests/test_lca_inventory.py::test_a_consumable_from_the_recipe_takes_its_uses_per_batch`.
