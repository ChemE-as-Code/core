# 0116. A plant's own dynamic model runs as a project worker, and publishes no stream value

- **Status:** Accepted
- **Date:** 2026-12-16

## Context

[ADR 0072](0072-shared-project-worker-execution-and-results.md) built a portable `worker:`
configuration, a `LocalPythonTransport`, the `cheme/adapter-result/v2` response and the
`cheme/trajectory/v1` manifest so that a plant's own model could be run the way a simulator is.
[ADR 0097](0097-aspen-plus-and-aspen-dynamics-as-project-worker-adapters.md) added the adapter
hooks. Neither registered a backend for the portable configuration itself: `BACKENDS` holds
`dwsim`, `idaes`, `qsdsan` (which keeps its own `qsdsan:` key) and `aspen-plus` (`aspen:`), so
`worker:` is in the schema and no adapter uses it. A plant that writes its own model therefore
has nowhere to declare it (core#552).

The case that ran into it is `process-library/processes/penicillin-g-1`: a fed-batch
fermentation whose flowsheet holds four net conversions and no time, with a dynamic model of the
batch written beside it (five states, 230 h, standard library only) and the same model exported
as an FMI 2.0 co-simulation FMU. The model is written to this contract already — it reads a
`WorkerRequest` and writes a v2 result with a trajectory into the assigned evidence folder — and
nothing can run it, so its results reach the entry as paragraphs in `DESIGN.md` with no
provenance, no fingerprint and no evidence folder.

Three questions had to be settled before writing any code.

**What the adapter's subject is.** An FMU is run by `fmpy` or `PyFMI`, which is a different
thing from a project Python module that integrates ODEs. An `fmi` adapter would have to stage an
`.fmu` among `files`: a platform-specific binary (PythonFMU 0.7.0 ships `win64` and `linux64`
only, so one built on macOS does not run on either) that no reviewer can read, in a library whose
premise is that the files are the design. The plant's own module can drive an FMU itself, which
is what penicillin-g-1 does, so the binary buys nothing that is not already reachable.

**What such a run may publish.** The flowsheet of that plant is a steady average of nine vessels
on a staggered cycle; the model is one vessel in time. Its final snapshot is a harvest
composition, not a flow. Turning one into the other needs a batch-to-average step that nobody has
stated, and `publication: measured | molecular` offers no way to say "this run states no stream
value".

**What a run is worth to maturity.** core#552 says `cheme maturity` "neither sees nor credits"
the model. Reading the levels says otherwise: `predictive` asks that the *flowsheet* be
simulated — `predictive.coverage` (no step excluded), `predictive.model-basis` (no specified
split or conversion), `predictive.balances` — and a one-vessel dynamic model satisfies none of
them, whatever it publishes. The expectation in the issue was wrong, not the level.

## Decision

cheme-as-code registers one project-worker backend, `project-worker`, whose configuration is the
portable `worker:` block of ADR 0072:

```yaml
schema: cheme/simulation/v1
kind: simulation
simulator: project-worker
worker:
  model: Fed-batch penicillin fermentation (one vessel)
  worker: process.workers.penicillin_fermenter
  input: process/workers/fermenter-case.json
  files: [process/workers/penicillin_fermenter.py]
  mode: dynamic
  timeout_s: 600
  options: {t_end_h: 230}
```

1. **Its subject is the plant's Python module**, run by the shared `LocalPythonTransport`. An
   `.fmu` is not staged and no FMI runner is declared. A plant whose model is an FMU drives it
   from its own module and declares the module. An `fmi` adapter is not refused in principle; it
   is out of scope here and needs its own record, because the question it must answer is what a
   binary asset means in a reviewed repository, not how to call `fmpy`.
2. **The mode is `dynamic`.** A steady-state project worker is out of scope of this record for
   the same reason as (3): what it would publish has not been settled.
3. **The run publishes no stream value.** `ProjectAdapter.publication` takes a third value,
   `none`, and `project-worker` uses it: the backend is not molecular, the fill writes no
   `state.<case>.calculated` cell, and a result that carries stream values is refused with
   `cheme.process-worker-publication` naming the case and the first stream. The run is recorded
   in full — run record, input fingerprints, outcome, messages, findings and the trajectory
   manifest with its CSV — under `process/simulation-runs/<id>/` as any accepted run is.
4. **The record is the deliverable, and it is not a maturity level.** A `project-worker` run
   raises no maturity level and none of its requirements reads it. What it gives is provenance:
   the model, its files and its options are declared and hashed, a changed model file makes the
   record stale (`cheme.process-sim-record-stale`), `--check` says so without writing, and the
   trajectory is a file that later work can build on instead of a paragraph. `cheme maturity`
   says this in the `predictive` detail when the simulator is `project-worker`, so nobody reads
   the absence of a level as a missing feature.

## Consequences

- Positive: the portable configuration of ADR 0072 is reachable from a plant for the first time;
  a plant's own model gets the same staging, fingerprints, timeout, evidence rules and rollback
  as a simulator; the viewer shows the outcome and links the evidence; the trajectory has a
  place with a checked manifest.
- Positive: the question "may a batch model fill a steady flowsheet?" is answered once, in the
  interface, instead of per plant. A worker that tries is refused rather than believed.
- Negative: a plant whose project worker *is* a steady model of a unit cannot publish its
  streams, though nothing in the shared path prevents it. That is deliberate for this record and
  the first thing a follow-up should take up (core#561).
- Negative: `publication: none` adds a third publication shape to an interface that had two, so
  every adapter hook that branches on publication now has a case that fills nothing.
- Known limitations: no FMU is staged or run by core, and a plant that drives one does so from
  its own module with its own `fmpy` (core#553 asks the same question for OpenModelica); no
  remote or session transport is added; the nine-vessel envelope that motivated the
  penicillin model is still outside any flowsheet (process-library OI-33).

## Evidence

- Implements core#552; follow-ups core#561 (steady publication) and core#553 (OpenModelica).
- `src/chemeascode/domains/process/simulation/project_worker.py` (the adapter),
  `backends.py` (registration, `PROJECT_WORKER`), `worker_adapters.py` (`publication: none`),
  `project/maturity.py` (the `predictive` detail).
- `tests/test_process_project_worker.py`; the standard-library worker it runs,
  `examples/process-project-worker/demo_worker.py`.
- `docs/framework/project-workers.md` (the adapter's row and what `none` means).
