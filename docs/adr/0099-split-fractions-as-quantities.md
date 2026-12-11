# 0099. Splitter fractions in simulation.yaml are quantities with provenance

- **Status:** Proposed
- **Date:** 2026-12-11

## Context

Every specification in `process/simulation.yaml` (`cheme/simulation/v1`) is a `Quantity` with
`provenance` and `source`, except a splitter's `split`, which mapped an outlet port to a bare
number (#294). A split fraction is often the one value of a loop an outer calculation sets (a
purge, a recycle ratio, a bypass); a bare number cannot say whether it is assumed, calculated
or given, nor where it comes from.

## Decision

`UnitSpec.split` takes, per outlet port, either a `Quantity` (`value`, `provenance`, `source`;
`unit` none, `1` or `%`) or a bare number. Bare numbers stay valid, so the schema version stays
`cheme/simulation/v1`. The translation reads the quantity's value (a `%` value divided by 100);
another unit is `cheme.process-sim-spec` (error).

## Consequences

- Positive: a split fraction's provenance and source are in the file, where tools read them,
  not in a YAML comment.
- Negative: two forms for one value; a bare number carries no provenance and raises no finding.
- Known limitations: the flowsheet's own `split:` on blocks and steps stays a bare number; the
  run record does not copy spec provenance (as for the other specs).

## Evidence

- Issue #294.
- `src/chemeascode/domains/process/simulation/schema.py` (`UnitSpec.split`),
  `src/chemeascode/domains/process/simulation/translate.py` (splitter),
  `tests/test_process_simulate.py::test_splitter_split_spec_takes_quantities_with_provenance`.
