---
name: process-safety-lopa-and-sil
description: Take a HAZOP scenario into a layer of protection analysis - one cause and one consequence, an initiating-event frequency with its basis, conditional modifiers, the independent protection layers that pass the independent, auditable and effective test with an order-of-magnitude credit each, the mitigated frequency against the project's own tolerable-frequency target, and the gap that sets a safety instrumented function's required integrity level. Also what SIL verification asks and where reactive-hazard screening feeds in. Use when a scenario's residual risk is still too high after the HAZOP, when a trip needs a SIL target, or when a LOPA is to be prepared or reviewed. It prepares numbers for the team; it never sets a risk target or certifies a SIL.
---

# LOPA and SIL determination

## Purpose and when to use

A HAZOP says what can go wrong and what is drawn against it; a LOPA asks whether that is
enough, one scenario at a time, with frequencies rounded to orders of magnitude. Use it after
the HAZOP (`hazop-study`, `hazop-assessment`) for scenarios whose residual band still needs an
action or whose consequence is severe, and to give a proposed safety instrumented function
(SIF) a required safety integrity level (SIL). Whether a device counts as a layer at all is
`safeguard-crediting`; the order of layers and what a P&ID shows of a trip is
`control-safeguarding-and-interlocks`. This skill adds the arithmetic and its bookkeeping.
LOPA is a semi-quantitative screen: it sits between the qualitative risk matrix and a full
quantitative risk assessment, and a scenario that does not fit it (many causes sharing layers,
human-factors dominated, domino effects) goes to a QRA instead.

## Required inputs and missing inputs

The scenario from the study (cause by tag, consequence, safeguards by id), the P&ID and
`control/cause-effect.yaml`, and from the project, never from this skill:

- the **tolerable frequency** per consequence category (the target mitigated event
  likelihood), from the owner's risk criteria or the regulator's framework;
- the project's **LOPA rule set**: accepted initiating-event frequencies and layer credits;
- site data where it exists (demand history, proof-test records, operator staffing).

If the tolerable frequency is missing, stop at the mitigated frequency and say the target is
open. Do not pick one. The UK HSE's *Reducing risks, protecting people* (R2P2) is an example of
a published framework a project might adopt; adopting it is the owner's decision.

## Workflow and tools

Engineering guidance only: core has no LOPA or SIL calculation and no LOPA fields in the study
schema. `cheme safety hazop check` checks references, not frequencies.

1. **One scenario, one cause, one consequence.** Take it from the study as written. Several
   causes of one consequence are several LOPA rows; do not merge their frequencies before
   checking that the same layers protect against each.
2. **Initiating-event frequency (IEF)**, per year, with its basis: rule set, site history or
   a generic value named as such. Typical generic values used in practice are around 0.1 per
   year for a BPCS loop failure and about 1 per year or more for frequent operator tasks with
   no checks (general practice, ASSUMED; replace with the project rule set). For an event tied
   to a task, IEF is the task frequency times the probability of the error (the BSTG worked
   example takes 52 transfers a year, an error of 0.01 per transfer and 0.1 that cross-checks
   miss it: 0.05 per year). A cause that is
   itself the failure of a credited layer is not admissible twice.
3. **Enabling conditions and conditional modifiers** (fraction of time at risk, probability of
   ignition, of a person present, of a fatal outcome) only if the rule set allows them and each
   has its basis. They are often the least-defended numbers in a LOPA; list them separately so a
   reviewer sees them.
4. **Independent protection layers (IPL).** For each safeguard of the scenario ask the three
   questions, and credit only a layer that passes all of them:
   - *Independent*: of the initiating event and of every other credited layer, over sensor,
     logic and final element (`safeguard-crediting` steps 2-6). One BPCS cannot be both the
     cause and a layer, and two functions in one BPCS controller are usually credited once.
   - *Effective*: it detects this scenario, acts in time (process safety time against
     detection plus action time) and its action stops this consequence at this severity.
   - *Auditable*: its design, inspection and proof testing are documented so its performance
     can be checked. A layer nobody tests is not a layer.
   Orders of magnitude used in practice (general practice, ASSUMED; the project rule set
   governs): a BPCS control loop or an alarm with a trained operator response about 0.1 each
   (IEC 61511 lets a BPCS function claim at most a factor of 10; the BSTG worked example credits
   a tank gauge alarm with operator response at 0.1); a spring relief valve sized for this case
   or a dike about 0.01; a SIF according to its SIL.
   Procedures, training, inspection and PPE are not IPLs; they support the layers.
5. **Mitigated frequency** = IEF x modifiers x the product of the IPL PFDs. Keep one significant
   figure and the exponent; more digits suggest a precision LOPA does not have.
6. **Compare with the tolerable frequency.** If met, record it and stop. If not, the ratio is
   the risk-reduction gap. Prefer a design change that removes the cause or lowers the
   consequence (`process-safety` working rules) before adding a layer.
7. **SIL determination.** If the gap is to be closed by a SIF, its required average PFD is the
   tolerable frequency divided by the mitigated frequency without it. In low-demand mode each SIL
   is one decade of average PFD: SIL 1 covers 0.1 to 0.01, SIL 2 0.01 to 0.001, SIL 3 0.001 to
   0.0001 (IEC 61508 / IEC 61511 concept, see References). A gap larger than SIL 2 is usually a
   signal to revisit the design rather than to specify SIL 3; a need above SIL 3 means the
   scenario is not acceptable with a SIF alone. Also note the demand rate: more than about one
   demand a year moves the function to high-demand mode, where the target is a dangerous failure
   frequency rather than a PFD.
8. **SIL verification** (later, by the instrument and functional-safety engineers, not here):
   the designed SIF must reach the required PFD from its device failure rates, architecture
   (redundancy, voting), proof-test interval and coverage, common-cause factor and diagnostic
   coverage, and must meet the standard's architectural constraints and systematic-capability
   requirements. A SIL target on a tag means nothing until that verification exists; ask for the
   safety requirements specification (SRS) and the verification report.
9. **Reactive-hazard scenarios.** For runaway or decomposition scenarios take the severity basis
   from `cheme process reactor-hazards` (skill `reactions` step 8: dT_ad, MTSR, MTT, TD24,
   Stoessel class) and the layer stopping the dose from `safeguard-crediting` step 8. A
   screening value is not a reaction-hazard assessment; where it shows a high class, ask for
   calorimetry before the LOPA is trusted. Relief for a runaway is a two-phase sizing case
   (`relief-scenarios`), and a relief valve credited as an IPL must be sized for that case.

## Validation and failure handling

Raise as questions: a layer credited twice (same sensor or controller in cause and IPL, or two
IPLs on one BPCS), an operator response with no alarm or less time than needed to act, a relief
valve credited against a case it was not sized for, modifiers stacked without a basis, a
mitigated frequency quoted to more than one significant figure, a SIL on a drawing without an
SRS or verification, a tolerable frequency that appears in the LOPA without a project source.
None of these can be validated by `cheme validate`.

## Outputs and provenance

Core has no LOPA file. Record per scenario in the study:

- in the scenario's `notes:`: IEF and basis, modifiers and basis, credited IPLs by safeguard id
  with their PFD and source, mitigated frequency, the tolerable frequency with its project
  source, and the gap;
- in each safeguard's `notes:`: why it passes (or fails) the independent, effective, auditable
  test for that scenario; it stays `status: proposed` until the team accepts it;
- an `actions:` entry for each new SIF with its required SIL and the request for SRS and
  verification, and for each missing input (target, rule set, calorimetry).

A project that keeps a full LOPA worksheet elsewhere (owner template, spreadsheet) links it in
`notes:` with its revision. Every number carries its source or `ASSUMED`.

## Required human judgment

The tolerable frequency, the LOPA rule set, the credit given to each layer, acceptance of the
residual risk, the SIL assigned to a function and its verification belong to the owner, the
LOPA team and a competent functional-safety engineer. This skill prepares the rows and states
what is open; it never sets a risk target, certifies an IPL or confirms a SIL.

## References

- IEC 61511 (functional safety, safety instrumented systems for the process industry) and
  IEC 61508: named for the concepts of SIL, low and high demand mode, SRS and SIL verification.
  Not open; nothing is reproduced from them.
- CCPS, *Layer of Protection Analysis: Simplified Process Risk Assessment* (AIChE, 2001) and
  *Guidelines for Initiating Events and Independent Protection Layers in LOPA* (2015): the method
  and the independent, effective, auditable criteria. Not open; named as references only.
- Buncefield Standards Task Group, *Safety and environmental standards for fuel storage
  sites*, final report, HSE, 2007, Appendix 1 (example LOPA for tank overfill): an open worked
  example of IEF from task frequency and of operator and alarm credits (facts restated).
- UK HSE, *Reducing risks, protecting people* (R2P2), 2001,
  https://www.hse.gov.uk/managing/theory/r2p2.pdf: an example of a published tolerability framework.
- UK HSE Research Report RR716, *A review of Layers of Protection Analysis (LOPA) analyses of
  overfill of fuel storage tanks*, 2009, https://www.hse.gov.uk/research/rrpdf/rr716.pdf:
  common LOPA shortcomings (double-counted layers, unsupported modifiers and credits).
- Wikipedia, *Safety integrity level*, https://en.wikipedia.org/wiki/Safety_integrity_level:
  the one-decade-per-SIL bands of average PFD in low-demand mode (facts restated, not copied).
- US CSB, *Improving Reactive Hazard Management* (2002),
  https://www.csb.gov/improving-reactive-hazard-management/, and OSHA 29 CFR 1910.119 (process
  safety management), https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.119:
  public sources on reactive-hazard screening and on hazard analysis as a regulated activity.
- Typical IEF and IPL credits in steps 2 and 4 are general practice, ASSUMED, for orientation
  only; the project's rule set replaces them.
- Skills `process-safety`, `safeguard-crediting`, `hazop-study`, `hazop-assessment`,
  `control-safeguarding-and-interlocks`, `relief-scenarios`, `reactions`.
