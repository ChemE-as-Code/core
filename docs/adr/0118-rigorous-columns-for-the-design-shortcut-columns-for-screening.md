# 0118. Rigorous columns for the design, shortcut columns for screening

- **Status:** Accepted
- **Date:** 2026-12-19
- **Builds on:** [0113](0113-the-primary-simulator-and-settling-cross-check-differences.md)
  (settling cross-check differences; a plant is not final while a critical one is open),
  [0110](0110-cross-checking-a-case-in-a-second-simulator.md) (the cross-check)

## Context

The process-library plants model most distillation columns as shortcut columns
(Fenske-Underwood-Gilliland: DWSIM's `ShortcutColumn`, Aspen Plus's `DSTWU`). There are 49 such
columns in 20 plants, and rigorous columns in 7. A shortcut column needs only keys, key
fractions, a reflux ratio and pressures. That is all an early design knows, so the shortcut has
been the default.

The Aspen cross-check backlog (process-library#1942) showed where that stops being enough:

- In seven plants, Aspen's minimum reflux is clearly above DWSIM's. Several design reflux ratios,
  set at 1.1 to 1.3 times DWSIM's minimum, are at or below Aspen's (core#585).
- DWSIM's `ShortcutColumn` evaluates relative volatilities once, at feed conditions. When
  non-keys distribute, it brackets the Underwood roots in component order, not in order of
  volatility. Its partial-condenser duty leaves out the distillate's own condensation (core#585,
  core#586). The worker passes the specs correctly, so there is no worker bug to fix.
- A hand Underwood calculation (polybutadiene-1) disagrees with both simulators. Two shortcut
  methods cannot settle which minimum holds. A stage-by-stage column can.

Industry designs columns stage by stage, after a shortcut estimate has given the stage count and
feed stage. Both routes run rigorous columns: DWSIM's `DistillationColumn` and Aspen's `RADFRAC`
(ADR 0109). cumene-1 already converted a column by hand this way: the shortcut's stage count
with a margin, the reflux ratio, and the heavy ends' molar flow as the reboiler spec.

Going rigorous directly would mean guessing stages and feed stages for about 50 columns. Bad
guesses are the main reason a rigorous column fails to converge, and it would then fail in two
simulators.

## Decision

- **A plant's final design models every distillation column rigorously** (`distillation_column`)
  in its primary simulator and in its cross-check. A shortcut column is a screening model, used
  before the stages and feed stage are known. The rule reaches the plants through the library's
  conversion (process-library tracker #1942); no check enforces it yet (see Consequences).
- **The shortcut seeds the rigorous column.** `cheme process rigorous-spec [UNIT...]` reads the
  shortcut's last run (`process/simulation-run.json`) and prints the rigorous spec. It writes
  nothing; the engineer or agent puts the proposal into `process/simulation.yaml` and records it
  in `DESIGN.md`. The proposal is:
  - `stages`: the shortcut's Gilliland count (reboiler included) times `--margin` (default 1.1),
    rounded up, plus the condenser;
  - `feed_stage`: from Kirkbride's ratio of rectifying to stripping stages;
  - `condenser_spec`: the reflux ratio (the shortcut's, or `--reflux-ratio`);
  - `reboiler_spec`: the run's bottoms molar flow (kmol/h).

  The command warns (`cheme.process-rigorous-spec`) when the reflux ratio is within 5 % of the
  shortcut's minimum. It refuses a shortcut column with a vapour distillate (partial condenser),
  which is converted by hand.
- **The ends are a reflux ratio and a product flow, not product purities.** Both run in DWSIM and
  in RADFRAC as drafted. A mole-fraction spec needs a design spec in Aspen, which the draft
  refuses. The key fractions become results, checked against the flowsheet's values
  (`cheme.process-sim-deviation`). Where they are missed, the engineer raises the stages or the
  reflux, and does not relax the purities.
- **Exceptions are recorded.** A column that does not converge rigorously in a reasonable
  setup, or that is not a design-relevant unit, may stay a shortcut. Its `DESIGN.md` entry states
  why, and an ADR 0113 difference it causes is classified as model choice.

## Consequences

- Positive: the minimum-reflux pattern (core#585) is settled by the rigorous run, not by choosing
  between two Underwood implementations. The duties come from stage balances and need no
  shortcut energy balance. Stage counts and feed stages are no longer guesses.
- Positive: the cross-check compares RADFRAC with DWSIM's rigorous column, so the comparison
  is like with like (the model-choice differences of ADR 0113, such as hda-1's C-203, go away).
- Negative: rigorous runs are slower, and some columns will not converge at first
  (heat-integrated pairs, azeotropic separations, vapour distillates). Each conversion needs a
  rigorous run, a purity check and possibly another iteration.
- Negative: product flows become specified inputs. A change upstream changes the feed, but not
  the specified bottoms flow, until the engineer updates it.
- Follow-ups: the library conversion (process-library tracker #1942). A maturity check that
  flags a shortcut column in a plant marked final. Converting partial-condenser shortcut columns
  in `rigorous-spec`.

## Evidence

- `src/chemeascode/domains/process/simulation/rigorous_spec.py`; the CLI command in
  `src/chemeascode/interfaces/cli/process.py`; `tests/test_process_rigorous_spec.py`.
- core#585 (DWSIM's shortcut method), core#586 (shortcut duties).
