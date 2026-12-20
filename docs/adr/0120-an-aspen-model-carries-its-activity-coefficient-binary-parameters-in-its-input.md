# 0120. An Aspen model carries its activity-coefficient binary parameters in its input

- **Status:** Accepted
- **Date:** 2026-12-20
- **Builds on:** [0097](0097-aspen-plus-and-aspen-dynamics-as-project-worker-adapters.md)
  (Aspen Plus as a project worker on a reviewed `.bkp`), [0109](0109-generated-aspen-plus-input-files.md)
  (the drafted `.inp`)

## Context

`cheme process aspen-input` drafts an NRTL or UNIQUAC model with `'APV140 VLE-IG'` in
`DATABANKS` and `PROP-SOURCES`, so that Aspen retrieves the binary parameters (core#577). The
engineer runs the `.inp` in Aspen's batch engine and saves the `.bkp` that `cheme process
simulate` and `crosscheck aspen-plus` run through COM.

The batch engine retrieves the pairs; **a COM run of the saved `.bkp` does not** (core#593). It
runs with every binary parameter zero, that is an ideal liquid, and reports nothing. On Aspen
Plus V14, a flash of methanol, DME and water at 368 K and 160 kPa gives a liquid with x(MeOH)
0.1905 in the engine and stays all liquid through COM. With the same parameters written as
`PROP-DATA NRTL-1`, the COM run gives 0.1905 too. Peng-Robinson gives the same result both
ways. In the COM tree, a pair given in the input is listed under
`\Data\Properties\Parameters\Binary Interaction\NRTL-1\Input\BDBANK2\NRTL\<i j>`; a model
relying on retrieval lists none.

Four library plants had been cross-checked this way with an ideal liquid (2-ethylhexanol-1,
ethyl-acetate-1, n-butyraldehyde-1, oxo-butanols-1), and RADFRAC designs were tuned against it.

## Decision

- **An Aspen model on an activity-coefficient method carries its binary parameters in its
  input**, as `PROP-DATA <parameter>-1` with one `BPVAL` row per ordered pair. They are Aspen's
  own databank values, printed by a run of the `.inp` with `PROPERTY-REP PARAMS`
  (`TABLE FOR NRTL SET = 1 ELEMENT = n`), or the plant's own where its `DESIGN.md` says why. A
  pair deliberately left ideal is named in the entry. Keeping the databank in `DATABANKS` is
  harmless.
- **The worker refuses a model without them.** It reads the pairs listed for the method's
  parameter (NRTL and UNIQUAC families) when the model opens. None at all is the error
  `cheme.aspen-binary-parameters-missing`: the run publishes nothing and a cross-check records
  nothing. Another method, or a tree the worker cannot read, is not judged.
- **The draft prepares it.** `aspen-input` writes `PROPERTY-REP PARAMS` for an NRTL or UNIQUAC
  model and a `cheme.aspen-input-review` warning to copy the printed tables into `PROP-DATA`
  before the `.bkp` is saved. The skill `aspen-plus-input-language` describes the step.

## Consequences

- Positive: an Aspen result never silently rests on an ideal liquid, and the parameters a
  study used are visible in its committed `.inp`, not only inside a licensed databank (ADR
  0097's model files are published with the study).
- Negative: one more manual step when an NRTL or UNIQUAC model is built; a copied value does
  not follow a later databank update.
- Negative: the check needs at least one pair, not every pair. A model with some pairs written
  and others left to retrieval still runs those others as ideal; review covers it.
- Follow-ups: the four plants are rebuilt with their parameters and cross-checked again
  (process-library, core#593). The UNIQUAC tree path is assumed to follow NRTL's
  (`UNIQ-1\Input\BDBANK2\UNIQ`) until a UNIQUAC model is run.

## Evidence

- core#593: the flash in the batch engine and through COM, with and without `PROP-DATA`, and the
  COM tree of each.
