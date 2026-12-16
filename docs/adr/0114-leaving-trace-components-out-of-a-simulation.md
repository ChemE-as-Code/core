# 0114. Leaving trace components out of a simulation, with a reason

- **Status:** Proposed
- **Date:** 2026-12-16
- **Builds on:** [0014](0014-dwsim-as-an-out-of-process-simulation-worker.md) (the DWSIM route
  and its refusals), [0106](0106-dwsim-units-from-the-flowsheet-and-user-defined-compounds.md)
  (what the translation passes to DWSIM)

## Context

`cheme process simulate` builds the simulated component list from every component the simulated
feeds and units use, and refuses what the route cannot model. One refusal is
`cheme.process-sim-electrolyte`: a salt, acid or base together with water, because no property
package of the route models ions. The refusal is blind to concentration. On a vinyl chloride
plant, 4 ppm (mole) of water carried with HCl made DWSIM refuse the whole EDC cracking train
(a reactor and two columns), although the water is a boundary trace that takes no part in the
chemistry. The only way forward was to edit a design value, the drying column's water recovery
from 0.999 to 1.0, so the trace vanished. That moves a plant's design to satisfy a tool and is
not acceptable: the value is an engineering decision (`DESIGN.md`), the translator is not.

The existing `exclude:` list leaves out whole steps. Nothing leaves out a component.

## Decision

- **`process/simulation.yaml` takes `exclude_components`**, a list of
  `{component, reason}`. The named components are left out of the simulated component set; the
  flowsheet keeps them, with all their values. The simulator never sees them, so the electrolyte
  check (and every other per-component check) runs on the remaining set.
- **The reason is required**, at least 10 characters, and states why the component is a trace
  here: that it takes no part in the chemistry, and what it does to phase behaviour and to the
  energy balance of the simulated part (a `D-NNN` decision). The software can check the length,
  not the content; a reviewer reads it. A bare list of ids, an entry without a
  reason and a duplicate entry are `cheme.process-sim-schema` errors.
- **Guard rail: `EXCLUDE_LIMIT = 1e-4` (100 ppm, mole fraction), inclusive.** A component
  whose mole fraction exceeds it in any stream of the simulated part is not excluded:
  `cheme.process-sim-exclude-refused` (error) names the stream. The streams are every feed (a
  stream entering the part from a feed or from a step left out by `exclude:`) and every stream
  the simulation calculates that carries a composition in the flowsheet (given, assumed,
  propagated or from an earlier simulate), tear streams included: a trace that is 1e-5 in the
  feed can reach percent levels in a recycle, a purge or a column's bottoms, and there it is a
  participant. A component a unit's specification names is refused the same way: a reaction's
  stoichiometry, a key component, a recovery, and the species list of a Gibbs reactor (which
  is the set DWSIM minimises over, and so what the reactor may form). An id that is not in
  `process/materials.yaml` is refused too. The author narrows the simulated scope or keeps the
  refusal.
- **Why 1e-4, and what it does not bound.** It is the usual boundary between an impurity
  specification (ppm) and a component of the mixture. At or below it, dropping a component and
  renormalising shifts each other mole fraction by a factor of at most 1/(1-1e-4), 1.0001, so
  the inputs the simulator sees differ from the flowsheet's by 0.01 %, a tenth of the 1e-3
  absolute composition tolerance a simulated value is checked against
  (`SimTolerance.composition`). That bounds the perturbation of the inputs, not the error of
  the results: a near-sharp separation can amplify it well past the tolerance at an outlet. And
  a mole fraction bounds none of the following, which the author must address in the `reason`:
  the mass share (a heavy trace in a light carrier is a larger share by mass, the 0.5 %
  default flow tolerance is the scale to compare with), the latent heat it carries, a second
  liquid phase (100 ppm of water in a hydrocarbon can be one), and anything significant per ppm
  such as corrosion, hydrates, catalyst poisons and inhibitors. The motivating case, water with
  HCl, is a corrosion case: the exclusion is for the simulation, and does not make the water
  unimportant to the plant. The limit is a constant in `simulation/translate.py`, not a
  setting: a plant cannot raise it from its own `simulation.yaml`. Changing it is a change to
  this decision.
- **Nothing is silent.** Every excluded component gives
  `cheme.process-sim-exclude-component` (warning) naming the component, its largest mole
  fraction in the simulated feeds and the stream, the mass flow of it (kg/h, and its share of the
  simulated feeds) that is not simulated, and the reason.
- **The exclusion touches the simulation only.** The flowsheet keeps the component, its stream
  compositions and flows. `--fill` writes no composition value for an excluded component
  (not a 0): it was not calculated. Tear guesses drop it. The exclusion is part of the
  model, so the fingerprint changes with it and a value an earlier simulate wrote with the
  component is stale.
- **Mass.** The simulated feed carries the flowsheet's flow of every other component unchanged;
  the excluded component's mass is removed from the feed's mass flow, not redistributed, and the
  other mole fractions are renormalised. So the simulated feeds sum to the flowsheet's by
  exactly the reported amount less, and each simulated outlet lacks whatever of the component
  would have left with it. A flowsheet balance over the simulated subset closes only with the
  reported mass added back; the finding states the amount for that reason.
- **Why it exists.** The feature exists to stop authors editing design values to satisfy the
  translator. A reason and a visible warning make the simplification reviewable; the limit stops
  it being used on a component that matters.

## Consequences

- Positive: a boundary trace no longer blocks a train; the reason sits next to the exclusion
  and in the run's findings; no design value has to change.
- Negative: a model with an excluded component is a slightly different model: its fingerprint
  differs, and its values do not include the component. The warning persists for as long as the
  exclusion does.
- Known limitations: the check reads the flowsheet's values. An internal stream without a
  composition in the flowsheet is not checked, and the simulation's own result for a stream is
  not checked against the limit: the simulator never carried the component, so it cannot say
  where it would have gone. `cheme maturity` still reads a plant with an excluded component as
  fully simulated if no step is excluded; the warning is the only record. Only the DWSIM and
  IDAES routes read the key; Aspen Plus and worker simulations reject it as an unsupported
  field.
- The first consumer is process-library's vcm-1 (the EDC cracking train). That library pins an
  older core, so using the key there needs a pin bump first.

## Evidence

- `src/chemeascode/domains/process/simulation/schema.py` (`ExcludedComponent`),
  `translate.py` (`EXCLUDE_LIMIT`, the feed loop), `run.py` (`_values`);
  `tests/test_process_simulate.py` (`exclude_components` tests);
  skill `process-simulation`; `cheme schema process-simulation`.
