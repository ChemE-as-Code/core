# 0110. Cross-check a case in a second simulator

- **Status:** Proposed
- **Date:** 2026-12-14
- **Amended by:** [0112](0112-aspen-input-for-rigorous-columns-cooled-compressors-and-boundary-feeds.md) (only values a simulator calculated are cleared),
  [0113](0113-the-primary-simulator-and-settling-cross-check-differences.md) (a small fraction
  that differs by a large share is listed too)
- **Builds on:** [0097](0097-aspen-plus-and-aspen-dynamics-as-project-worker-adapters.md) (a
  mapped Aspen Plus model runs through the project worker),
  [0109](0109-generated-aspen-plus-input-files.md) (cheme drafts that model from the flowsheet),
  [0014](0014-dwsim-as-an-out-of-process-simulation-worker.md) (`simulate --fill` and its run
  record)

## Context

`process/simulation.yaml` selects one simulator. Its run fills the plant's stream values and
records itself in `process/simulation-run.json`. Each value that run calculated belongs to it:
ADR 0097 refuses an output onto a cell another producer calculated
(`cheme.aspen-mapping-target-protected`).

Since ADR 0109, an Aspen Plus model of a library plant can be drafted in seconds, and it is
worth running next to the plant's DWSIM model. Two simulators with their own property data and
unit models are a check on each other. On methanol-1, Aspen and DWSIM agreed within 1 % on
shaft powers and most duties and differed by 5–11 % on one column, which points at that column.
But the plant had nowhere to keep the second model or the comparison. Making Aspen the plant's
simulator would overwrite the DWSIM values, and the two runs could not be compared at all.

## Decision

- **A cross-check is a second simulation file, `process/simulation.<label>.yaml`.** It has
  the schema of `process/simulation.yaml` and may select any simulator. The label is lower-case
  letters, digits and `-`, for example `aspen-plus`. Model files it names, such as an Aspen
  `.bkp`, are committed with it (ADR 0097).
- **`cheme process crosscheck <label> --record [--case]` never writes to the plant's values.**
  It copies the plant to a temporary folder, makes the second file the copy's
  `process/simulation.yaml`, and clears the case's `calculated` stream values in the copy, so
  the second simulator fills them as its own. Then it runs `simulate --fill` in the copy. Each
  value that run gave is compared with the plant's value in `process/flowsheet.yaml`, with that
  value's provenance. The plant gets two generated files:
  - `process/simulation-run.<label>.json` (schema `cheme/simulation-crosscheck/v1`): the
    second simulator, its convergence and its warnings, the plant run it was compared with (its
    model fingerprint), the fingerprints of the second file and its model files, one row per
    compared value, and a summary per quantity.
  - `process/simulation-run.<label>.md`: the same as tables, for a reader.
- **`cheme process crosscheck <label> --check` runs nothing.** It needs no simulator, so CI can
  run it. It warns about a missing record (`cheme.process-crosscheck-missing-record`), and about
  one made from other inputs (`cheme.process-crosscheck-stale`): a changed second file or model
  file, or a plant run with another model fingerprint. It also warns about a second run that
  did not converge. Values beyond 5 % relative, 5 K or 0.01 in a fraction are listed as info
  (`cheme.process-crosscheck-deviation`). Two simulators differ, so a difference does not fail.
- **A cross-check model needs no engineer's review before it is committed.** It fills no
  plant value, and its record shows how far it agrees. A drafted Aspen model (ADR 0109) can be
  committed as a cross-check after it ran. The record says which simulator and model gave each
  number. Using that model as the plant's simulator still needs the review ADR 0097 asks for.
- **A unit block that finished with errors but has results is recorded, not refused.** In the
  plant's own run, ADR 0097 fails the run on any block error, since its values would be
  published. A cross-check publishes nothing to the plant. So, during its run only, an Aspen
  unit block with status 8352 (errors) and results becomes a warning (`cheme.aspen-block-warning`)
  in the record. An example is `DSTWU`'s "minimum reflux is less than 0, reset to .1", which
  Aspen reports as an error, though the column's results use the given reflux ratio. Failed
  convergence blocks and design specs, and blocks without results, still fail the run.
- **The drafted design specs converge to 1 % of their target** (amends ADR 0109's draft). Near
  full recovery a key's fraction follows 1 − `RECOVL`. Aspen V14's secant stopped at 1e-4 of the
  target with "manipulated parameter not changing".
- **A model file that names the user or the machine is refused** before anything runs
  (`cheme.process-crosscheck-identity`). Aspen Plus writes both into a `.bkp`. Committing it
  would publish them, so they are removed from the file first.

## Consequences

- Positive:
  - A plant can keep a DWSIM model and an Aspen model side by side. Each value of the
    comparison names its simulator, and the plant's values stay with the first.
  - The comparison is generated, so it is current or flagged stale. It is never a hand-made
    table that drifts.
  - CI checks the record's currency without Aspen.
- Negative:
  - `--record` needs the second simulator on the machine. Without it, the record cannot be
    refreshed, and `--check` keeps saying stale.
  - The copy holds the whole plant repository, except version control and run evidence. A very
    large plant takes a moment to copy.
- Known limitations:
  - Values are compared where both runs hold them, in the plant's flow basis. A mass flow is
    not compared with a mole flow, and fractions on another basis are skipped.
  - Unit results with no stream to hold them, such as a column's reflux ratio, are not compared
    unless the second model maps them to a stream.

## Evidence

- `src/chemeascode/domains/process/simulation/crosscheck.py`,
  `src/chemeascode/interfaces/cli/process.py` (`crosscheck`),
  `tests/test_process_crosscheck.py`.
- [Aspen Plus and Aspen Dynamics](../framework/aspen.md#cross-checking-the-plant-in-aspen-plus).
- The methanol-1 cross-check in the process library (`process/simulation.aspen-plus.yaml` and
  its record), run on Aspen Plus V14.
