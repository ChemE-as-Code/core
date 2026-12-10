# 0097. Aspen Plus and Aspen Dynamics as project-worker adapters on a reviewed, mapped model file

- **Status:** Proposed
- **Date:** 2026-12-10
- **Builds on:** [0072](0072-shared-project-worker-execution-and-results.md) (worker contract),
  [0039](0039-idaes-as-an-optional-second-simulation-backend.md) (out-of-process backend chosen
  in `simulation.yaml`), [0014](0014-dwsim-as-an-out-of-process-simulation-worker.md) (claims
  only where benchmarked)

## Context

Engineers run Aspen Plus (steady state) and Aspen Dynamics (dynamic) on Windows machines that
hold a licence. Core cannot install, ship or run either: they are licensed Windows software
driven through COM. [ADR 0072](0072-shared-project-worker-execution-and-results.md) prepared
the seam: a `ProjectAdapter` owns the simulator's semantics, a `WorkerTransport` owns
execution, and results are `cheme/adapter-result/v2`; it named Aspen Plus as a design target
and left licence handling, cancellation and native diagnostics to the session transport.

Closed pull request [core#445](https://github.com/ChemE-as-Code/core/pull/445) (its ADR 0080,
"Aspen Plus V14 as a Windows simulation backend") built the flowsheet in a blank Aspen
document from cheme's translated model, on the v1 path DWSIM and IDAES use. Its live probes on
V14 are the best evidence available and are reused here: the ProgID `Apwn.Document.40.0`; a
fresh document defaults to the ENG unit set and MET is K/atm, not degC/bar, so a value without
a verified unit is silently wrong; `PER_ERROR` is 1 on a clean solve, so it is not an error
count; a block's `AttributeValue(12)` status bits decide; HEATX's `VALUE` is in Aspen base
units whatever the unit set; messages come in the installed language. It also shows the cost
of generating the flowsheet: every unit kind needed its own probing (RSTOIC's table
dimensions, DSTWU's `COND`, a RadFrac `CONDENSER` that must be written), each a silent
correction, and none of the 35 library cases translated unchanged. Its transport split
`CHEME_ASPEN_COMMAND` with `shlex.split`, which drops the backslashes of a Windows path, and
its timeout killed the Python worker but not Aspen, which COM starts as a separate process.

The group's own Aspen code (ProOp-dynamic-simulator, Bayesian_opt, Flowsheet_Extraction,
Screening-for-Process-Design/Properties) opens a reviewed `.bkp` and writes named Variable
Explorer paths with `SetValueAndUnit`; it drives Aspen Dynamics through `AD Application`, run
modes and `Export(9/10)`; and it records the pywin32 failure modes (a stale `gen_py` cache,
late-binding `ERRORS_BAD_CONTEXT`).

Options considered:

1. **Rework #445**: keep generating the flowsheet from cheme's model on the v1 path. Every
   block kind is a new probe and a hidden correction; it bypasses ADR 0072's evidence,
   producer and v2 outcome; it cannot cover Aspen Dynamics, which needs a pressure-driven,
   controller-equipped model no translation produces.
2. **A reviewed, mapped model file on ADR 0072** (chosen): the engineer commits the `.bkp`,
   `.apw` or `.dynf` they reviewed; `simulation.yaml` declares which cheme values go to which
   Aspen variables and which Aspen results come back, each with an explicit unit. Core owns the
   mapping, its validation, unit conversion, publication and evidence; Aspen owns the model.
3. **Flowsheet generation first**: the flowsheet-as-code ideal, but it couples the first usable
   Aspen route to solving generation for every block kind. It becomes a later ADR that builds
   on this transport and evidence (see Consequences).
4. **CAPE-OPEN**: CAPE-OPEN lets a simulator host external unit operations and property
   packages; it does not let an outside program open, run and read a whole Aspen flowsheet. It
   could later put cheme's own models inside Aspen, but it is not a route to running the
   engineer's reviewed model.

## Decision

**Two adapters, one transport.**

- `simulator: aspen-plus` (`AspenPlusAdapter`, mode `steady-state`) and `simulator:
  aspen-dynamics` (`AspenDynamicsAdapter`, mode `dynamic`) are `ProjectAdapter`s registered
  through `ProjectWorkerBackend` in `BACKENDS`. Both publish `molecular` values and emit
  `cheme/adapter-result/v2`; Dynamics adds a `cheme/trajectory/v1` CSV manifest. Execution
  failures stay `cheme.process-worker`; Aspen-specific findings use `cheme.aspen-*` rule ids
  (below), each with `simulation.yaml`, the mapping entry's line, the rule id and a hint.
- One `AspenSessionTransport` (`integrations/aspen_session.py`) implements `WorkerTransport`
  for both. It runs core's own worker (`integrations/aspen_worker.py`, standard library and
  pywin32 only) in the Windows Python that `CHEME_ASPEN_PYTHON` names, outside plant YAML like
  `CHEME_IDAES_PYTHON`. The path is one argument of an argument list, never split or passed
  through a shell (#445's `shlex.split` defect); there is no command-string variable. Core
  never imports `win32com`, `pythoncom` or `winreg` (`tests/test_boundaries.py`).
- The transport owns the session: licence acquisition (opening the document) and release
  (`Quit` and process exit); the Aspen process ids, which the worker reports in a session file
  as soon as COM has started the server; a hard timeout that kills Aspen's own process tree
  (the server image from the ProgID's `LocalServer32`, e.g. `AspenPlus.exe` with its engine
  child, or the Aspen Dynamics server) and then the worker, because COM servers are not
  children of the worker; cleanup in `finally` that kills recorded Aspen processes still alive
  after a grace period and reports them; one run at a time per machine (a lock), so process
  attribution is unambiguous. The worker initialises a single-threaded COM apartment on its
  main thread, uses `DispatchEx` (a new server, never the user's open Aspen) with late binding
  (no `gen_py` cache), and touches COM from no other thread.
- The worker checks the session before opening the model: the ProgID for the declared release
  (`release: V14` resolves to `Apwn.Document.40.0`) is registered, the server's file version
  matches the release, and numeric values travel as doubles. It records the Windows UI
  language and user locale and never matches message text: success, failure and adjustments
  are decided from status bits, error codes (HRESULT) and read-back values. Message text
  (`BLKMSG`) travels as data in findings.

**A mapped model file first.**

- The `aspen:` section of `process/simulation.yaml` declares `release`, the model (`input`
  and `files`, staged and hashed as bytes per ADR 0072), `components` (cheme id to Aspen
  component id), native-to-cheme `mappings` for streams, units and instruments (ADR 0072's
  shape, validated against `flowsheet.yaml` and the instrument list), `inputs`, `outputs` and
  `compare`. Inline, not a separate file: it is already a fingerprinted input of every
  simulated value and gets schema validation with line numbers.
- An **input** maps a cheme value to an Aspen path with an explicit Aspen unit: a stream
  quantity of the run's case (`from: {stream, quantity, component?}`) or a literal value with
  provenance and source. Core converts it to the declared unit (`foundation.units`, through an
  explicit Aspen-unit alias table; an unknown Aspen unit is refused at validation). The worker
  writes it with `SetValueAndUnit` at the Unit Table column of that unit, reads it back, and
  refuses the run if the value or the unit differs (`cheme.aspen-input-adjusted`,
  `cheme.aspen-unit-mismatch`). Inputs the model already holds are not touched.
- An **output** maps an Aspen path and unit to a cheme stream quantity (`temperature`,
  `pressure`, `flow`, `duty`, or a `composition` assembled from per-component paths). The
  worker reads the value in the declared unit and the node's `UnitString`; core checks the two
  agree after conversion and publishes only into cells that are not given, assumed or another
  producer's (a protected target is `cheme.aspen-mapping-target-protected` at validation). A
  composition must sum to 1 within 1e-8; it is never renormalised silently.
- A **compare** entry reads an Aspen path and checks it against an authored cheme value with a
  tolerance, never publishing (`cheme.aspen-deviation`): this is how a reviewed model's
  pressures and specifications are held to `DESIGN.md`.
- Convergence is decided by status bits: every block and convergence block of the model must
  report success without the results-incompatible bit; `PER_ERROR` only corroborates. A block
  warning is `cheme.aspen-block-warning`; an unconverged block makes the result `failed`
  (`cheme.aspen-not-converged`) and it is never published. Any adjustment, by Aspen or by the
  worker, is a finding, never a silent message.

**Aspen Dynamics.**

- The engineer supplies a curated, pressure-driven `.dynf`. The worker runs `Initialization`,
  then `Steady State` or `Dynamic` to the case's `end_time`, as declared per case under
  `aspen.dynamics.cases`. Recorded output variables (`aspen.dynamics.record`) are sampled from their `History` at the
  declared interval into the v2 trajectory CSV, with stable stream, unit and instrument
  references; the last row is the final instantaneous snapshot ADR 0072 publishes to that
  case's stream state. A dynamic scenario is therefore a flowsheet case.
- Disturbances and events come from cheme's case data: an event at time `t` sets a mapped
  input to a stream quantity of a named case (e.g. the `turndown` case's feed flow) or to a
  literal with provenance. The worker pauses at `t`, records a `before` row, writes the value,
  records an `after` row (ADR 0072's event sides) and resumes.
- Creating the `.dynf` from a mapped `.bkp` with `Export(10)` (pressure-driven) is optional
  and verify-live; its file lands in evidence only, and becomes a model input only after the
  engineer reviews and commits it.

**Testability without Aspen.** The worker takes its COM connection as a parameter. A fake COM
tree in the tests models the `IHapp`/`IHNode` subset (`FindNode`, `Value`, `UnitString`,
`SetValueAndUnit`, `AttributeValue`, `Elements`, the Unit Table, the engine) and Aspen
Dynamics' `Simulation`, `Flowsheet`, blocks, variables and `History`, with scripted failures
(hangs, HRESULTs, clamped writes, unit mismatches). A live session writes a
`cheme/aspen-capture/v1` JSON capture (environment, touched nodes with units and status bits,
the status-bit constants, history samples) that the fake replays. CI runs everything but the
live tests, which need `CHEME_ASPEN_TESTS=1` and `CHEME_ASPEN_PYTHON` on a licensed machine.

**Provenance and evidence.** Each run's evidence holds `aspen-session.json`: release, server
file version and build, ProgID and CLSID, locale, the licence server or token information
where the session exposes it, process ids and how the session ended (quit, killed), the model
file hashes and the mapping hash (sha256 of the canonical JSON of `aspen:`). The solver
records Aspen's version and the property method the model declares. The solved native file is
archived in evidence only when the plant sets `archive_solved: true`
(`cheme.aspen-native-archived`, info, with the licence caution). Core ships no Aspen file,
databank or captured result. AspenTech's licence terms class simulation files and databanks
as Software and performance results as proprietary; a plant decides what it commits, and the
docs tell it to check its licence first. No Aspen property method is benchmarked (ADR 0014):
every run reports `cheme.process-sim-method-unbenchmarked` (info) and `methods.yml` claims
nothing for the Aspen route.

**Rule ids.** `cheme.aspen-mapping-invalid`, `cheme.aspen-mapping-target-protected`,
`cheme.aspen-unit-unknown` (validation); `cheme.aspen-session` (ProgID, release, locale,
leaked process), `cheme.aspen-licence-unavailable`, `cheme.aspen-unit-mismatch`,
`cheme.aspen-input-adjusted`, `cheme.aspen-not-converged`, `cheme.aspen-block-warning`,
`cheme.aspen-deviation`, `cheme.aspen-native-archived` (run).

**Out of scope.** Generating an Aspen flowsheet from cheme's model (a later ADR, block by
block, each correction a finding, reusing #445's probe results); HYSYS; remote or scheduled
transports; #445's simulator decision gate (`simulator_selection`), which would be a separate
pull request if wanted.

## Consequences

- Positive: a plant can run the Aspen model its engineers reviewed, with cheme's provenance,
  evidence, staleness and v2 outcomes, and Aspen Dynamics results arrive as trajectories with
  stable references. No commercial software is needed in CI.
- Positive: no value crosses the boundary without a declared and verified unit, and no
  adjustment is silent: the two classes of #445 defect (unit sets, quiet corrections) are
  closed by construction.
- Negative: the mapping is hand-written and must follow the model; a renamed Aspen block
  breaks it (refused, with the path). Mapped mode checks what is mapped, not the whole model:
  the reviewed `.bkp` stays the engineer's responsibility.
- Negative: results depend on the licensed binary and its databanks; two installs can differ.
  The evidence records which one ran.
- Negative: switching a plant from DWSIM to Aspen leaves DWSIM's calculated cells, which ADR
  0072 protects; they must be cleared before Aspen can publish into them (open question 1).
- Breaking? No, under [ADR 0032](0032-semantic-versioning-from-1-0-0.md): `aspen-plus` and
  `aspen-dynamics` were refused simulator names and become accepted ones; the `aspen:` section
  is a new optional field of `cheme/simulation/v1`; the new rule ids and the environment
  variable are additions. Results use v2, whose breaking label from ADR 0072 is unchanged and
  not widened: no existing consumer reads Aspen results. A minor release.
- Limitations: one simulator per `simulation.yaml`, so a plant cannot keep a DWSIM and an
  Aspen route side by side; the worker timeout is capped at 3600 s (ADR 0072); Windows only,
  local machine only.

### Open questions (before Accepted)

1. Switching simulator: should `cheme process simulate --fill` offer to clear the previous
   producer's calculated cells (with a finding per cell), or must the engineer clear them by
   hand?
2. Captures: may a plant (or core's tests) commit a capture with real Aspen numbers, given the
   licence's proprietary-results clause? This ADR assumes core's fixtures are synthetic.
3. Side by side: is one simulator per `simulation.yaml` enough, or does a plant need a DWSIM
   and an Aspen route at once (a later change to the simulation file, not to the adapters)?
4. Dynamics run length: is ADR 0072's 3600 s cap enough for Aspen Dynamics cases, or should an
   adapter be allowed a larger declared cap?
5. `Export(10)`: an option of `simulate`, or its own command that writes a `.dynf` for review?

### Verify live (Aspen Plus V14 and Aspen Dynamics V14, Windows)

Each item is decided in code only after a live session confirms it; the expected value is
what is known today. A mismatch changes the implementation, not this decision, and is recorded
as an update to this ADR.

1. Aspen Plus ProgID: `Apwn.Document.40.0` is registered and `DispatchEx` starts a new
   `AspenPlus.exe` (#445, registry).
2. Aspen Dynamics ProgID: `AD Application` (group code); whether a versioned ProgID exists
   for V14, and which server image it starts (expected `AspenModeler.exe`).
3. Process names to kill: the server image from `LocalServer32` and its children (expected
   `AspenPlus.exe` with `apmain.exe`; the Dynamics server); whether `apwn.exe` still exists in
   V14; whether a server started by COM carries `-Embedding` in its command line.
4. Licence release on kill: after `taskkill /T /F` of the server, a new session can check out
   a licence immediately (expected), or only after the licence manager's timeout (then the
   transport waits and reports `cheme.aspen-licence-unavailable` with the wait).
5. Licence failure: the HRESULT or error number when no licence is available, and whether the
   session exposes the licence server or token count.
6. `SuppressDialogs = 1` before `InitFromArchive2` suppresses every modal dialog of a mapped
   `.bkp` open and run (expected: yes; #445 used it before `InitNew`), and its equivalent for
   Aspen Dynamics.
7. `Engine.Run2(1)` returns at once and `Engine.IsRunning` falls to false at the end
   (asynchronous), and `Engine.Stop()` stops a running solve.
8. The status-bit constants of `HAP_COMPSTATUS` (`AttributeValue(12)`): success 1,
   results-incompatible 16 (#445); the values for warnings, errors and input incomplete,
   read from the type library once and pinned.
9. `PER_ERROR` on a clean solve (expected 1 on `testprob.bkp`, #445) and on a failed one.
10. `UnitString` paths: `\Data\Streams\<S>\Output\RES_TEMP` reads `K` under SI;
    `RES_PRES` `N/sqm`; `RES_MASSFLOW` `kg/sec`; `MOLEFRAC\MIXED\<c>` has no unit; block
    `Output\QCALC` `Watt`; `BRAKE_POWER` `Watt` (#445); RadFrac `Output\REB_DUTY` and
    `COND_DUTY` (group code) and their units.
11. `SetValueAndUnit(value, unitcol)` with the column from `\Unit Table\<quantity>` (group
    code) writes a feed `TEMP\MIXED` in `C` that reads back in `K` as value + 273.15, and
    `AttributeValue` for the unit row of a node (`HAP_UNITROW`) gives the row to look up.
12. HEATX `VALUE`: whether `SetValueAndUnit` honours the column there, given #445 found it in
    base units (degC, kcal/hr) whatever the unit set.
13. RadFrac condenser keyword: `PARTIAL-V` (accepted on V14, #445) versus `PARTIAL-V-L`
    (vapour and liquid distillate) versus `PARTIAL-VL` (rejected on V14, #445): which tokens
    `CONDENSER` accepts, so a compare entry against a reviewed column checks the right one.
14. Locale: a German or Chinese Windows UI changes `BLKMSG` text but not status bits, HRESULTs
    or numeric values (#445 saw Chinese messages).
15. `Export(10, path)` (pressure-driven) and `Export(9, path)` (flow-driven) work through COM
    from a converged document and write a `.dynf` (group code; expected yes, possibly with
    dialogs that `SuppressDialogs` must cover).
16. Aspen Dynamics run control: `Simulation.RunMode` takes `Initialization`, `Steady State`,
    `Dynamic`; `Simulation.EndTime` and `Simulation.Run(True)` block until done; the property
    that reports a successful run and the current time.
17. Aspen Dynamics `History`: setting `Record = True` on a variable before the run, the
    history's start, end and interval, and reading a value at a time; the variable property
    that gives its unit (`Value` is in base units: C, bar, kmol/hr expected).
18. Aspen Dynamics pause and resume at an event time without reinitialising.
19. Late binding with `DispatchEx`: whether the `DISP_E_EXCEPTION` (-2147352567) "bad
    context" errors of the group's notes occur, and whether adding the code to
    `win32com.client.dynamic.ERRORS_BAD_CONTEXT` at run time (never by editing
    site-packages) clears them.
20. `SaveAs`/`WriteArchive2` of the solved document into the evidence folder (for
    `archive_solved`).
21. Feed stream input nodes: `\Data\Streams\<S>\Input\TEMP\MIXED`, `PRES\MIXED`,
    `TOTFLOW\MIXED` with its basis node `FLOWBASE\MIXED` (`MASS`, `MOLE`), and the component
    values `FLOW\MIXED\<c>` with the composition basis node `BASIS\MIXED` (`MOLE-FRAC`,
    `MASS-FRAC`): the node names and tokens, and that fractions written there are not
    renormalised by Aspen.
22. Reading in a declared unit: whether `IHNode.ValueForUnit(row, column)` exists on V14 and
    returns the value in that Unit Table column. Without it an output's declared unit must equal
    the node's `UnitString`, and any other unit is `cheme.aspen-unit-mismatch`.

## Evidence

- To be implemented: `src/chemeascode/domains/process/simulation/aspen.py` (adapters,
  mapping validation, unit alias table, normalisation), `aspen_schema.py` (the `aspen:`
  section), `src/chemeascode/integrations/aspen_session.py` (transport),
  `src/chemeascode/integrations/aspen_worker.py` (Windows worker), `tests/aspen_fake.py`,
  `tests/test_process_aspen_*.py`, `tests/data/aspen/*.json`, `tests/test_boundaries.py`.
- User documentation: [Aspen Plus and Aspen Dynamics](../framework/aspen.md);
  [adapter author guide](../framework/project-workers.md).
- Review material: closed pull request #445 (its ADR 0080 and live probe notes); the group's
  Aspen code listed in Context (read, not copied).
