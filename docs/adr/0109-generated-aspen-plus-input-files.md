# 0109. Draft the Aspen Plus model as an input file from the flowsheet

- **Status:** Proposed
- **Date:** 2026-12-11
- **Amended by:** [0112](0112-aspen-input-for-rigorous-columns-cooled-compressors-and-boundary-feeds.md) (more blocks, every component, no calculated feed written)
- **Builds on:** [0097](0097-aspen-plus-and-aspen-dynamics-as-project-worker-adapters.md) (a
  reviewed, mapped model file is what runs), [0014](0014-dwsim-as-an-out-of-process-simulation-worker.md)
  (one translated model for every simulator)
- **Amends:** [0097](0097-aspen-plus-and-aspen-dynamics-as-project-worker-adapters.md): its
  sentence "cheme-as-code does not build the Aspen flowsheet for you" and its out-of-scope item
  "Generating an Aspen flowsheet from cheme's model". cheme now drafts the model. The reviewed
  `.bkp` is still what runs.

## Context

ADR 0097 runs an Aspen Plus model that engineers built by hand. Building that model is the
expensive step: each library plant has 10–20 blocks, and the flowsheet, specs and feeds are
already in `process/flowsheet.yaml` and `process/simulation.yaml`. The DWSIM and IDAES workers
receive them as one translated model (`translate.translate`).

ADR 0097 rejected generating the flowsheet because closed PR #445 wrote each block through the
COM tree, and every block kind turned out to be a new probe with a silent correction. A COM test
on Aspen Plus V14 compared two routes:

- **Route A, an input file (`.inp`).** Aspen's input language is a documented text format.
  Aspen loads it (`InitFromArchive2`), and the batch engine (`aspen.exe`) checks it line by line
  and writes the errors to the `.his` file. One draft can be checked in 10–20 s without COM.
- **Route B, the COM tree.** `Blocks.Elements.Add("NAME!TYPE")`, the stream ports and the input
  nodes work. But the tree takes values in SI whatever the unit set, a stream's `BASIS` must be
  set before its fractions, and a model built in the tree ran only after a save and a reload.
  An error shows up as a block status, not as a line.

Route A gives a reviewable text file, line-level diagnostics and no COM session during drafting.

## Decision

- **`cheme process aspen-input [--case] [--output] [--release V14] [--alias id=ALIAS]`** drafts
  `process/aspen/<plant>.inp` from the case's translated model, the same model DWSIM gets. Next
  to it, it writes `<plant>.mapping.yaml`, a drafted `aspen:` section for `simulation.yaml`.
  - The draft is a starting point. The engineer opens it in Aspen Plus, reviews it, saves the
    reviewed `.bkp` and commits it under ADR 0097. **The `.inp` is never a run input.** ADR
    0097's adapter runs only the reviewed `.bkp`.
  - The draft is deterministic (ADR 0010): the same model gives the same text. Its header
    carries the translation's fingerprint.
- **Refuse rather than correct.** Where the input language cannot say what the model says, the
  draft refuses with an error `cheme.aspen-input-unsupported` and writes nothing. Examples: a
  multistage compressor, an isothermal equilibrium reactor, a component whose formula another
  component shares. Where Aspen's meaning differs from the model's, the draft writes the block
  and adds a warning `cheme.aspen-input-review`, which is also a `; REVIEW` line in the file.
  Examples: an equilibrium constant given as `ln_k`, `RSTOIC`'s sequential conversions, a duty
  `SEP` does not report. Ids Aspen cannot take (more than 8 characters, or other than
  `A-Z0-9-`) are renamed and listed (`cheme.aspen-input-renamed`).
- **Block forms are the ones observed on V14.** Each unit kind maps to one Aspen block, and its
  keywords were checked against the batch engine. Two forms deviate from the obvious mapping:
  - **A two-stream heat exchanger is two `HEATER` blocks joined by a heat stream**, not `HEATX`.
    On V14, a block on `HEATX`'s second (cold) outlet stops the batch engine in input
    processing without a message. The pair gives the same duty: +3.596 / −3.596 MW in the
    probe.
  - **A shortcut column is `DSTWU`, with two design specs** that vary its key recoveries to the
    model's key mole fractions. The recoveries start from the case's filled column products,
    since `DSTWU` fails far from the split.
- **The draft tears only the streams it needs.** Aspen refuses a tear that lies on no remaining
  cycle once the others are torn. The draft keeps a translated tear only if a cycle through the
  blocks, heat streams included, still remains without it.
- **The drafted mapping follows ADR 0097's rules.** Feeds become writes in `K`, `N/sqm` and
  `kg/sec`, with mole fractions behind `BASIS MOLE-FRAC`. Simulated outlets and duties become
  outputs in verified units. A cell the engineer authored in the case is not mapped and is listed
  in the file's header, since `cheme validate` refuses an output onto it.
- **Databanks are named.** The draft writes `DATABANKS 'APV140 PURE40' / 'APV140 AQUEOUS' /
  'APV140 SOLIDS' / 'APV140 INORGANIC' / NOASPENPCD`. Without it V14 uses only `ASPENPCD`, and
  the binary parameters (PRKBV, NRTL) stay zero.
- **Route B is documented, not implemented.** The skill `aspen-plus-com-tree` records what was
  observed, for an engineer who edits a model through COM. Core writes no COM-tree builder.

## Consequences

- Positive:
  - An engineer starts from a model that already runs, instead of an empty flowsheet. On
    library plant methanol-1, the draft ran in V14 with the loop converged. Shaft powers and
    exchanger, reactor and C-202 duties were within 1 % of the DWSIM-filled values, and C-201
    within 5–11 %, since Underwood's minimum reflux is negative there and Aspen resets it.
  - The text file can be diffed and reviewed in a pull request, like the plant's YAML.
  - CI needs no Aspen: the tests check the text.
- Negative:
  - Each block form is a claim about one Aspen release. Only V14 is in `RELEASES`. Another
    release is refused until its forms are checked.
  - Component aliases come from the formula (the `props` extra) or `--alias`. Isomers need
    `--alias`, and a formula with four or more carbons is flagged for review.
  - Property methods other than Peng-Robinson and NRTL are mapped but not yet run live.
- Known limitations:
  - No rigorous columns (`RADFRAC`), no `HEATX`, no utilities and no sizing.
  - `DSTWU` design specs can fail to converge far from the case's split. A case without filled
    column products starts them from 0.999 / 0.01 and says so.

## Evidence

- `src/chemeascode/domains/process/simulation/aspen_input.py` (the draft),
  `src/chemeascode/interfaces/cli/process.py` (`aspen-input`),
  `tests/test_process_aspen_input.py`.
- Skills `aspen-plus-input-language` (route A) and `aspen-plus-com-tree` (route B) in
  `src/chemeascode/domains/process/skills/`.
- [Aspen Plus and Aspen Dynamics](../framework/aspen.md#drafting-the-model-from-the-flowsheet).
- The methanol-1 pilot (local, on V14 build 40.0.0.359), reported in the pull request. Its model
  is not committed: an unreviewed draft is not a study's model file.
