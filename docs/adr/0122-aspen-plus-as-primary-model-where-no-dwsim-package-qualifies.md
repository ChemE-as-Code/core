# 0122. Aspen Plus as the primary model where no DWSIM package qualifies

- **Status:** Proposed
- **Date:** 2026-12-25
- **Amends:** [0113](0113-the-primary-simulator-and-settling-cross-check-differences.md) (a second
  reason for Aspen Plus to be the primary simulator, and no cross-check where there is no second
  simulator)
- **Builds on:** [0097](0097-aspen-plus-and-aspen-dynamics-as-project-worker-adapters.md) (a
  reviewed, mapped `.bkp` runs through the project worker),
  [0109](0109-generated-aspen-plus-input-files.md) (cheme drafts an input file),
  [0110](0110-cross-checking-a-case-in-a-second-simulator.md) (the cross-check),
  [0013](0013-calculation-maturity-separate-from-completeness-and-review.md) (claims follow
  evidence)

## Context

ADR 0113 makes DWSIM the default primary simulator and Aspen Plus the cross-check. It allows
Aspen to be primary when an engineer reviewed its model and the plant records a reason, such as
better data or a partner who needs Aspen. It then expects DWSIM to be the cross-check.

63 process-library plants have no simulator model at all
(process-library#1941). Their `process/simulation.yaml` records energy modes only. No DWSIM
property package is qualified for them:

- **Electrolytes.** Acids, bases and salts in water. The translation refuses them
  (`cheme.process-sim-electrolyte`), because a salt would be computed as a neutral molecule.
  `cheme process methods` lists ENRTL and Pitzer as unsupported, and the electrolyte route covers
  NaCl-H2O and HCl-H2O only.
- **Solids and melts.** `cheme process methods` marks the solid-equilibrium and
  high-temperature solid-reaction regimes unsupported for simulation.
- **Polymers.** No polymer model is qualified in the route.
- **Gases with soot**, and petroleum pseudocomponents beyond a characterised assay.

For these plants ADR 0113 gives nothing to cross-check. Aspen Plus has methods built for them
(ELECNRTL for electrolytes, solid substreams, polymer models). Without it the plant keeps hand
balances and no simulation record.

What Aspen needs from cheme today:

- `simulator: aspen-plus` with a reviewed `.bkp` and a mapping runs through the project worker
  (ADR 0097). It fills the flowsheet's calculated values and writes `process/simulation-run.json`
  as any other simulator does.
- `cheme process aspen-input` drafts an input file for PENG-ROB, RK-SOAVE, NRTL and UNIQUAC only,
  and only from a model the DWSIM translation accepts. For the regimes above it writes nothing.
  The engineer builds the model in Aspen and writes the `aspen:` mapping by hand.
- `cheme process crosscheck <label> --record` needs a run of the plant in
  `process/simulation-run.json` (`cheme.process-crosscheck-no-plant-run` otherwise) and a second
  simulation file that runs. For these plants there is no second simulator that runs.
- No Aspen property method is benchmarked by core. Every Aspen run reports
  `cheme.process-sim-method-unbenchmarked`, and `cheme project maturity` reports the predictive
  property requirements as `unsupported`.

## Decision

- **Aspen Plus is the plant's primary simulator only where no DWSIM package qualifies for its
  regime.** The evidence is `cheme process methods` and `cheme process phase` (property
  coverage) for the plant's components and conditions: the regime is an electrolyte, a solid,
  a melt, a polymer or a gas with soot, and the contract says `unsupported` for simulation, or a
  qualified package's box does not hold the plant's compositions. A plant that DWSIM can model
  stays on DWSIM, with Aspen as the cross-check (ADR 0113). A wish for Aspen's better data is
  still ADR 0113's reason, not this one.
- **`DESIGN.md` records the reason** as a `D-NNN` decision: the regime, the output of
  `cheme process methods` for it, the Aspen property method and its databanks, and the sentence
  that rerunning the plant needs an AspenTech licence. A review (ADR 0097) of the Aspen model by
  an engineer is still required before it fills any plant value.
- **The files.**
  - The committed model is the reviewed `.bkp` (`process/aspen/<plant>.bkp`) and the `aspen:`
    mapping in `process/simulation.yaml` (ADR 0097). It is the evidence, as the `.bkp` is for
    any Aspen plant.
  - An input file (`.inp`) is a draft (ADR 0109), written by `cheme process aspen-input` where it
    can. Where the draft refuses, there may be none. An input file exported from the `.bkp` may
    be committed beside it so that a reader without Aspen can read the model. No tool checks that
    it matches the `.bkp`; the `.bkp` is what runs.
  - The record is the plant's `process/simulation-run.json`, which a converged
    `cheme process simulate --fill` writes. It holds the Aspen version, the model fingerprint
    and the convergence verdict, and no more. The flowsheet's calculated values are what the
    mapped outputs publish, and only those. Nothing here needs `crosscheck`.
- **Aspen-primary plants have no cross-check.** `crosscheck --record` has nothing to compare
  with, since no second simulator runs the plant. A plant must not commit a
  `process/simulation.<label>.yaml` that cannot run. If part of the plant is in DWSIM's range (a
  distillation train beside an electrolyte reactor), `crosscheck` of that part is allowed, and
  the record says which values it compares.
- **A plant without a second simulator is checked in four ways.** Each result goes into the
  plant's `DESIGN.md` or its review record:
  1. **Hand balances.** Element and component balances of the flowsheet, and the energy balance
     of every block (`cheme process energy`), with `cheme process propagate --check` showing that
     what the simulator published and what propagate derives agree. A balance that does not close
     is a finding, not a note.
  2. **Aspen's own checks.** The run converged (`cheme.aspen-not-converged` absent), no unit
     block carries an error, the property-method diagnostics of the run are read (missing binary
     parameters, `cheme.aspen-binary-parameters-missing`, and parameters outside their range),
     and Aspen's mass and energy balance report of the run closes. The report and the diagnostics
     are read by a person in the `.bkp` until core records them (#614).
  3. **The plant's sourced data**, where it has any: product purities, yields, duties, operating
     temperatures and pressures from the plant's `given` values and cited literature or
     operating data. The model's results are compared with them.
  4. **A parameter source.** Any parameter Aspen's databank lacks and that the model needs is
     fitted to measured or published data, never copied from a paper's coefficient set in bulk
     (ADR 0113). The decision cites the data.
- **A critical difference** is any of the following on a critical unit (one sized or costed from
  the value, ADR 0113):
  - an element or component balance that does not close within the tolerance of core's balance
    findings, or an energy balance that does not close;
  - a non-converged run, or a unit block that finished with errors;
  - a missing binary or pure-component parameter on a pair that decides the unit (ADR 0120);
  - a result more than 5 %, 5 K or 0.01 in a fraction from a sourced value (the listing
    threshold of ADR 0110), with the source's own uncertainty stated.

  A critical difference goes into `DESIGN.md` as a decision with its class (property data, model
  choice or convention, ADR 0113), and into an issue in the plant's repository. Equipment sized from it uses the
  more demanding of the model value and the sourced value, as in ADR 0113. The plant is not
  called final while it is open.
- **Maturity stays as it is.** An Aspen-primary plant reports the property requirements as
  `unsupported` and the method as unbenchmarked. A plant says in `DESIGN.md` that its model is
  reviewed, not benchmarked. This ADR makes no claim of accuracy.

## Consequences

- Positive:
  - The 63 plants can have a rigorous simulation record where the physics needs one, with the
    same worker, fingerprints and staleness as any other simulator.
  - How such a plant is checked is written down: a reader knows what stands in for the second
    simulator.
- Negative:
  - Reproducibility is weaker. The model depends on a commercial licence. Anyone without Aspen
    can read the mapping, the run record, an input file if one is committed and `DESIGN.md`, but
    cannot rerun the plant or open the `.bkp` as a model. CI runs the file checks and the
    maturity report, not the simulation.
  - There is no independent simulator: an error in the Aspen model (a wrong spec, a wrong
    chemistry) gives a confident wrong answer that only the four checks can catch (ADR 0113).
  - The model, the chemistry set and the mapping are hand work for these regimes.
- Known limitations and follow-ups:
  - Aspen's mass and energy balance report and property diagnostics are not in the run record
    (core#614). Until then check 2 is manual.
  - `aspen-input` drafts no electrolyte, solid or melt model (core#615).
  - cheme does not check that an Aspen-primary plant has the `DESIGN.md` decision, nor that its
    critical differences have decisions. The rule is applied by people and agents, as in ADR
    0113.
  - Which of the 63 plants Aspen can model, and which stay on hand balances, is the library's
    triage (process-library#1941).

## Evidence

- process-library#1941 (the 63 plants and the decision requested), core#614 and core#615.
- `cheme process methods` and `cheme process phase` (coverage); `src/chemeascode/domains/process/simulation/crosscheck.py`
  (`no-plant-run`); `src/chemeascode/domains/process/simulation/aspen_input.py` (`METHODS`);
  `src/chemeascode/domains/process/simulation/translate.py` (`sim-electrolyte`).
- [Aspen Plus and Aspen Dynamics](../framework/aspen.md).
