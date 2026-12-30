# 0113. The primary simulator, and settling cross-check differences

- **Status:** Proposed
- **Date:** 2026-12-16
- **Amended by:** [0122](0122-aspen-plus-as-primary-model-where-no-dwsim-package-qualifies.md)
  (Aspen Plus is primary where no DWSIM package qualifies, and then has no cross-check)
- **Builds on:** [0110](0110-cross-checking-a-case-in-a-second-simulator.md) (a second
  simulator checks a case and fills no plant value),
  [0097](0097-aspen-plus-and-aspen-dynamics-as-project-worker-adapters.md) (an Aspen model that
  fills plant values needs an engineer's review),
  [0013](0013-calculation-maturity-separate-from-completeness-and-review.md) (claims follow
  evidence)

## Context

Nine process-library plants now have a DWSIM model that fills their values and an Aspen Plus
model that checks them (ADR 0110). Most values agree within the listing threshold. Some don't,
and the differences come from three sources:

- **Property data.** In ammonia-1, the H2, N2, CH4 and Ar dissolved in liquid ammonia depend on
  binary interaction parameters. DWSIM's Peng-Robinson set and Aspen's differ. The recovered
  ammonia differs by 11 %, and the refrigeration duty by more.
- **Model choices.** A shortcut column against a rigorous one (hda-1's C-203 reboiler, +23 %;
  cumene-1's C-202), or reactions applied in parallel against in series.
- **Conventions.** For example, the pressure Aspen gives a compressor's condensate drain
  (asu-1's S1C). These are not physical. Stage counts are not one of them: they are totals of
  equilibrium stages as specified, and a condenser-less column has no condenser stage in either
  route (core#576). DWSIM's column always has a condenser object; it occupies stage 1 of the
  specified count, feeds and side draws are indexed against that count, and any residual top
  duty is reported and warned on.

DWSIM fills the values because anyone can rerun it: it is open source and runs in CI without a
licence. The plants' specs and decisions were also written for it. That is a reason of
reproducibility, not of accuracy.

Industry trusts Aspen Plus more, with reason. Its binary parameters are mostly regressed from
DECHEMA and NIST data, where many DWSIM defaults are zero or generic. Its rigorous unit models
have decades of validation, and clients and reviewers accept its numbers more readily. But the
trust belongs to the program, not to a model cheme drafted and nobody reviewed (ADR 0109). A
wrong spec or component set in Aspen gives a confident wrong answer.

Without a rule, a difference beyond the threshold is either ignored, because DWSIM is primary,
or settled by trusting the better-known name. Neither is evidence.

## Decision

- **DWSIM stays the default primary simulator.** A plant records which simulator fills its
  values, and why, in a `DESIGN.md` decision. Reproducibility without a licence is a valid
  reason; it is stated, not assumed.
- **A cross-check difference beyond the listing threshold is an open question.** It is never
  averaged away or dismissed because one simulator is primary. The plant records each one on a
  unit that matters for design (a critical unit: one sized or costed from the value) in
  `DESIGN.md`, classified by source: property data, model choice or convention. A convention
  difference is recorded once, with the reason, and needs nothing more.
- **A property-data difference is settled with measured or published data.** The parameters
  are fitted to that data and go into the primary model. Until then, Aspen's result is the
  working reference for that difference: the DWSIM model must explain why it differs, not the
  other way round. Aspen's databank values are not copied into a plant in bulk; the sources
  they cite are fitted.
- **A small fraction is listed when it differs by a large share** (amends ADR 0110's listing
  threshold). Beyond 0.01 absolute, a fraction of at least 0.001 in either run is listed as
  info when it differs by more than 25 % of the plant's value. On hda-1, 65 % more biphenyl in
  the reactor effluent (0.0015 against 0.0009) stayed below 0.01 and went unlisted, yet it
  drove a column 23 % apart downstream. A fraction below 0.001 in both runs stays unlisted.
- **The Aspen draft carries a plant's own kij** (amends ADR 0109, which left them to review).
  `cheme process aspen-input` writes `interaction_parameters` from `process/simulation.yaml` as
  a `PROP-DATA` paragraph (`PRKBV` for `PENG-ROB`, `RKSKBV` for `RK-SOAVE`), so the second
  model uses the parameters a plant fitted to data, and a difference already settled that way
  does not return. Every other pair keeps Aspen's own. On asu-1 (Ar/O2 kij 0.0143, fitted to the
  reference mixture model), V14 ran the paragraph without a message, and argon in the liquid
  oxygen went from 1.15 % to 0.65 % (DWSIM 0.29 %).
- **A model-choice difference is settled with the better model.** A rigorous model replaces
  the shortcut in the primary simulator, with the reason recorded.
- **Equipment sized from an open difference is sized against the more demanding of the two
  results.** The design basis names the difference and both values. This uses the second result
  as a margin without letting it fill a plant value: ADR 0110 still holds.
- **A plant is not called final while a critical-unit difference is open.** A cross-check that
  agrees, or a difference settled by data or a better model, is part of the evidence that the
  plant's values hold.
- **Aspen Plus may be a plant's primary simulator** when an engineer has reviewed that plant's
  Aspen model (ADR 0097), and the plant records the reason, such as a better match to data on
  its critical units or an industry partner who needs Aspen results. Its `DESIGN.md` then states
  that rerunning the plant needs an AspenTech licence. DWSIM then becomes the cross-check
  (`process/simulation.dwsim.yaml`, ADR 0110).

## Consequences

- Positive:
  - A disagreement between two simulators becomes a recorded question with a way to settle it,
    not a matter of which program a reader trusts.
  - Equipment sized from an unsettled value carries the gap as margin, so neither simulator's
    error reaches a datasheet unchecked.
  - Aspen's credibility counts where it is earned (property data, rigorous models) without
    making the library depend on a licence.
- Negative:
  - Fitting parameters to data is work, and some data (gas solubility in liquid ammonia at
    loop conditions) is sparse.
  - Sizing against the more demanding result can oversize equipment until a difference is
    settled.
- Known limitations and follow-ups:
  - The rule is applied by people and agents through `DESIGN.md`. cheme does not yet check that
    each listed difference on a critical unit has a decision, nor does the maturity report
    (ADR 0013) block on an open one. Both are candidates for a later check.
  - "Critical unit" is judged per plant; the record names which units were judged critical.
  - The share rule lists more values: on the nine library plants it added 0 to 15 rows each,
    mostly gases dissolved in a liquid. A difference the plant has settled stays listed; the
    plant's decision says why it needs no further work.
  - Only the plant's own kij are carried. A plant whose primary model takes its parameters
    from DWSIM's database compares two parameter sets, which is the point of the
    cross-check for property data.

## Evidence

- The cross-check records of the nine process-library plants (`process/simulation-run.aspen-plus.md`)
  and their `DESIGN.md` decisions on them, run on Aspen Plus V14 on 2026-12-15.
- [Aspen Plus and Aspen Dynamics](../framework/aspen.md#cross-checking-the-plant-in-aspen-plus).
