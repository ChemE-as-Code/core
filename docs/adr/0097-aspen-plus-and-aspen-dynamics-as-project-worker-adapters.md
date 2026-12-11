# 0097. Aspen Plus and Aspen Dynamics as project-worker adapters on a reviewed, mapped model file

- **Status:** Accepted (2026-12-11, with rule 2 of "Convergence without message text" as the
  verify-live session amended it on Aspen Plus V14; the Aspen Dynamics part stays gated by
  verify-live items 23–28)
- **Date:** 2026-12-10
- **Amended by:** [0103](0103-generated-aspen-plus-input-files.md) (cheme drafts the model as an
  input file; the reviewed `.bkp` still runs)
- **Builds on:** [0072](0072-shared-project-worker-execution-and-results.md) (worker contract),
  [0039](0039-idaes-as-an-optional-second-simulation-backend.md) (out-of-process backend chosen
  in `simulation.yaml`), [0014](0014-dwsim-as-an-out-of-process-simulation-worker.md) (claims
  only where benchmarked)
- **Amends:** [0072](0072-shared-project-worker-execution-and-results.md): adapters choose the
  rule ids of their findings, resolve their request and report static findings (four adapter
  hooks); the backend's `molecular` flag is split in two; a transport may keep hashes of native
  inputs instead of copies, where ADR 0072 keeps opaque native files as evidence (see "Changes
  to the ADR 0072 path")

## Context

Engineers run Aspen Plus (steady state) and Aspen Dynamics (dynamic) on Windows machines that
hold a licence. Core cannot install, ship or run either: they are licensed Windows software
driven through COM. [ADR 0072](0072-shared-project-worker-execution-and-results.md) prepared
the seam: a `ProjectAdapter` owns the simulator's semantics, a `WorkerTransport` owns
execution, and results are `cheme/adapter-result/v2`. It named Aspen Plus as a design target
and left licence handling, cancellation and native diagnostics to a session transport.

Closed pull request [core#445](https://github.com/ChemE-as-Code/core/pull/445) (its ADR 0080,
"Aspen Plus V14 as a Windows simulation backend") built the flowsheet in a blank Aspen
document from cheme's translated model, on the v1 path DWSIM and IDAES use. Its live probes on
V14 are the best evidence available, and this ADR reuses them:

- the ProgID is `Apwn.Document.40.0`;
- a fresh document defaults to the ENG unit set, and MET is K/atm rather than degC/bar, so a
  value without a verified unit is silently wrong;
- `PER_ERROR` is 1 on a clean solve, so it is not an error count;
- bit 1 of a block's `AttributeValue(12)` marks success and bit 16 marks incompatible results;
- status 8324 means "completed with warnings", and `8324 & 1 == 0`;
- a tear loop stopped at its iteration cap left every unit block reporting success. Only the
  convergence block's text (`ROWSTAT`) showed the failure, and the system convergence block
  `$OLVER01` was not reachable as a tree path;
- HEATX's `VALUE` is in Aspen base units whatever the unit set;
- messages come in the installed language.

#445 also shows the cost of generating the flowsheet. Every unit kind needed its own probing,
and each probe was a silent correction: RSTOIC's table dimensions, DSTWU's `COND`, a RadFrac
`CONDENSER` that must be written. None of the 35 library cases translated unchanged. Its
transport split `CHEME_ASPEN_COMMAND` with `shlex.split`, which drops the backslashes of a
Windows path. Its timeout killed the Python worker but not Aspen, which COM starts as a separate
process.

The group's own Aspen code (ProOp-dynamic-simulator, Bayesian_opt, Flowsheet_Extraction,
Screening-for-Process-Design/Properties) does three relevant things:

- it opens a reviewed `.bkp` and writes named Variable Explorer paths with `SetValueAndUnit`;
- it drives Aspen Dynamics through `AD Application`, run modes and `Export(9/10)`;
- it records the pywin32 failure modes: a stale `gen_py` cache, and late-binding
  `ERRORS_BAD_CONTEXT`.

Options considered:

1. **Rework #445**: keep generating the flowsheet from cheme's model on the v1 path.
   - Every block kind is a new probe and a hidden correction.
   - It bypasses ADR 0072's evidence, producer and v2 outcome.
   - It cannot cover Aspen Dynamics, which needs a pressure-driven, controller-equipped model
     that no translation produces.
2. **A reviewed, mapped model file on ADR 0072** (chosen): the engineer commits the model they
   reviewed. `simulation.yaml` declares which cheme values go to which Aspen variables and which
   Aspen results come back, each with an explicit unit. Core owns the mapping, its validation,
   unit conversion, publication and evidence. Aspen owns the model.
3. **Flowsheet generation first**: the flowsheet-as-code ideal. But it couples the first usable
   Aspen route to solving generation for every block kind. It becomes a later ADR that builds
   on this transport and evidence.
4. **CAPE-OPEN**: CAPE-OPEN lets a simulator host external unit operations and property
   packages. It does not let an outside program open, run and read a whole Aspen flowsheet. It
   could later put cheme's own models inside Aspen, but it does not run the engineer's reviewed
   model.

## Decision

### Scope and phasing

- This ADR designs both adapters. The **first implementation pull request covers Aspen Plus
  with `.bkp` files only**.
- `.apw` follows once its open call is verified (`InitFromFile2` is likely).
- Aspen Dynamics follows in a later pull request, after its own verify-live items (23–28)
  pass. Its section below is designed but not yet implemented.
- Cut from this design:
  - creating a `.dynf` with `Export(9/10)` (a later command of its own);
  - archiving the solved native file;
  - reading values in a unit other than the node's own;
  - string comparisons and a configurable comparison level;
  - a licence-HRESULT table in the plan;
  - a separate mapping hash: the `aspen:` section is already part of the worker fingerprint.

### Two adapters, one transport

- `simulator: aspen-plus` (`AspenPlusAdapter`, mode `steady-state`) and
  `simulator: aspen-dynamics` (`AspenDynamicsAdapter`, mode per case) are `ProjectAdapter`s,
  registered through `ProjectWorkerBackend` in `BACKENDS`.
  - Both have `publication: molecular`: they publish temperature, pressure, flow, duty and
    composition into the flowsheet's stream cells, the same cells DWSIM fills.
  - Both emit `cheme/adapter-result/v2`.
  - Execution failures stay `cheme.process-worker`. Aspen-specific findings use the
    `cheme.aspen-*` rule ids below. Each finding names `simulation.yaml`, the line of the
    mapping entry, the rule id and a hint.
- One `AspenSessionTransport` (`integrations/aspen_session.py`) implements `WorkerTransport`.
  - It runs core's own worker, `integrations/aspen_worker.py`, which uses only the standard
    library and pywin32.
  - The worker runs in the Windows Python that `CHEME_ASPEN_PYTHON` names (falling back to
    `CHEME_WORKER_PYTHON`). Like `CHEME_IDAES_PYTHON`, this is set outside the plant YAML.
  - The path is one element of an argument list. It is never split and never passed through a
    shell, which fixes #445's `shlex.split` defect. There is no command-string variable.
  - Core never imports `win32com`, `pythoncom`, `pywintypes` or `winreg`
    (`tests/test_boundaries.py`).
- The worker starts a new Aspen server with late binding only:
  `win32com.client.dynamic.Dispatch(pythoncom.CoCreateInstanceEx(clsid, None,
  CLSCTX_LOCAL_SERVER, None, (IID_IDispatch,))[0])`.
  - `DispatchEx` is not used, because pywin32 picks up a `gen_py` cache if one exists.
  - It never attaches to the user's open Aspen.
  - It runs in a single-threaded COM apartment on the main thread, and no other thread touches
    COM.
  - It appends `DISP_E_EXCEPTION` to `win32com.client.dynamic.ERRORS_BAD_CONTEXT` at run time,
    and only if verify-live item 22 shows that this is needed. Site-packages are never edited.
- Before opening the model, the worker checks the session:
  - the ProgID of the declared release (`release: V14` resolves to `Apwn.Document.40.0`) is
    registered, and the server's file version matches the release;
  - it records the Windows UI language and Aspen's own language. Aspen's message language
    follows its installed language pack, not Windows.
- It never matches message text. Success, failure and adjustments are decided from status
  codes, iteration counts, HRESULTs and read-back values. Message text (`BLKMSG`, `ROWSTAT`)
  travels only as data in findings.

### The session: processes, licence, timeout

The transport owns the session: licence acquisition and release, Aspen's processes, the hard
timeout and cleanup. COM servers are not children of the worker, so killing the worker alone
leaves Aspen running and holding the licence.

- **Attribution.** The worker identifies Aspen's processes in four steps:
  1. Before connecting, it writes a snapshot of the running server images to the session file
     (`session.json`).
  2. After connecting, it records the new server process as (pid, image, creation time,
     Windows session id, command line). It takes them from `CoGetServerPID` if verify-live
     item 3 confirms that call; otherwise from the processes that are new since the snapshot,
     have the server image from the ProgID's `LocalServer32`, carry `-Embedding` and belong to
     the worker's own Windows session.
  3. After `Run2` it adds the engine children of the recorded server (`apmain.exe`, which
     starts with the run). It repeats that at cleanup.
  4. Unless exactly one server is attributed, the worker stops before `InitFromArchive2`
     (`cheme.aspen-session`): it never opens, runs or quits a server it cannot call its own.
     - Two or more candidates are recorded as `ambiguous`. An ambiguous candidate is never
       killed automatically: it could be the user's own COM client. The finding names its pid
       so the user can end it.
     - No candidate (the process list could not be read, or COM attached to an Aspen already
       running) is reported by the transport too: no process was attributed, so none was
       checked or killed.
- **Kill.**
  - On timeout, the transport kills each attributed (not ambiguous) process tree, then the
    worker. It kills a
    recorded process only if its pid, image, creation time and session id still match, which
    guards against pid reuse.
  - In `finally`, it waits a grace period, then kills any recorded process that is still alive
    and reports it as leaked.
  - The worker itself never kills. It calls `Close` and `Quit` in `finally`.
- **Lock.** One Aspen run at a time per machine, so attribution among cheme runs is
  unambiguous.
  - The lock is an operating-system file lock: `msvcrt.locking`, through the helper behind
    ADR 0072's publication lock. Windows releases it when its holder dies.
  - The lock file sits at a machine-wide path (`%ProgramData%\cheme\aspen.lock`), not under
    the per-user `%LOCALAPPDATA%`. A lock file created by one Windows user may not be writable
    by another: a `PermissionError` on opening it counts as "held" and refuses the run with a
    hint to grant the `Users` group modify access to the folder. Core sets no ACL itself.
  - When a run takes over the lock of a dead run, it reads that run's session file and kills
    or reports the Aspen processes recorded there, under the same identity checks. The lock
    file is shared, so what it names is trusted only so far: a session file is read only from a
    `cheme-aspen-*` folder of the current user's temporary directory, and only Aspen's images
    (`AspenPlus.exe`, `apmain.exe`; `ASPEN_IMAGES`, item 3) in the transport's own Windows
    session are killed. A recorded identity without a start time never matches.
- **Timeout.**
  - `timeout_s` defaults to 900 s for Aspen: a hung run holds a licence until the timeout, and
    a reviewed steady-state model that needs more is the exception, which the plant declares.
    A Dynamics case can set its own value. The hard ceiling stays ADR 0072's 3600 s; the floor
    is 60 s, since the worker stops the engine 15 s before its budget ends.
  - At spawn, the transport hands the worker its remaining budget. The worker stops the Aspen
    Plus engine (`Engine.Stop()`) with a margin before that budget runs out and reports
    `failed`.
  - Aspen Dynamics' `Run(True)` blocks the apartment, so only the transport can stop it.
  - The transport's state for an expired run is ADR 0072's `timed-out`.
- **Licence.** The licence is checked out at the call that verify-live item 5 identifies. A
  failure there is `cheme.aspen-licence-unavailable` once item 5 pins its HRESULTs (the
  adapter's `LICENCE_HRESULTS`, empty until then); until then any COM failure while opening
  the session is `cheme.aspen-session` and names its HRESULT.
  - The session record says that a licence was obtained, and gives the HRESULT when it was
    not. The licence server's host name and token counts are recorded only when the machine
    sets `CHEME_ASPEN_RECORD_LICENCE=1`: a deployment setting, never plant YAML.
  - After a kill, the transport waits for the licence according to verify-live item 4.

### Changes to the ADR 0072 path (amends 0072)

These changes are additive. With their defaults, QSDsan and the generic `worker` adapter behave
as before.

1. `ProjectAdapter` gets four hooks:
   - `request_mode(config, case)`: defaults to `config.mode`. Aspen Dynamics returns the
     case's run mode.
   - `request_configuration(config, process, case, sim_doc=None)`: defaults to
     `config.options`. The Aspen adapters return the resolved plan: values already in Aspen
     units, paths expanded, one key per YAML entry, and that entry's line from `sim_doc`.
   - `finding_rule(rule)`: defaults to `cheme.process-worker`. The Aspen adapters pass their own
     `cheme.aspen-*` ids through. `worker_run._worker_findings` calls this hook instead of
     hard-coding the id, and places each finding at the YAML line its plan key names. Only an
     adapter that sets `located_findings` (Aspen does) has its worker's lines trusted; for any
     other a worker-supplied `line` is ignored.
   - `static_findings(config, process, sim_doc, case)`: defaults to none. Two callers, each
     once per invocation, so a finding is never repeated per case:
     - `worker_run.run` calls it for the run's case before it chooses the transport. An error
       refuses the run, so `--fill` and `--check` never start Aspen on a mapping that cannot
       publish (a protected target is caught here, not in `filled()`).
     - `cheme validate` (`sheets._simulation_findings`) calls it with `case=None`, which checks
       every case, and deduplicates by rule, line and message.

     `ProjectWorkerBackend.prepare` does not report them: it runs once per case and, on the
     snapshot path (`translate.prime`), without the YAML document, so it would repeat findings
     without lines.
2. `Backend.molecular` is split into two flags:
   - `translates`: the backend runs cheme's translation path. It is true for DWSIM and IDAES
     and false for project workers.
   - `molecular`: the backend publishes molecular values. For a `ProjectWorkerBackend` it is
     true when `adapter.publication == "molecular"`.

   The current readers move as follows:
   - `translate.py`, `record.py` and `sheets.py` choose between translating and
     `prepare()` on `translates`.
   - `model_basis.py` counts a step as simulated only when the backend translates. In the
     first release an Aspen step is not counted as simulated: the basis classifier
     (`_separator_basis`, the reactor branch) reads cheme's own unit kind and DWSIM-specific
     text, not the Aspen block that ran, so it would overclaim a predictive basis for an Aspen
     `Sep` or `SSplit`. A table from Aspen block types to bases is a later step.
   - `maturity.py` keeps "Dynamic process model without a molecular property package" for
     non-molecular workers. For the Aspen adapters it reports `predictive.property-package` and
     `predictive.property-regime` as `unsupported`, with the property method named in the last
     run record and the reason "not benchmarked by core (ADR 0014)". The method is never
     reported as a pass.
3. Two parts of `LocalPythonTransport.execute` are extracted, with unchanged behaviour:
   - `stage_inputs(root, request, stage, archive=True)`;
   - `limited_environment()`.

   Both transports call them. With `archive=False`, the evidence holds
   `cheme-inputs.json` (name, size and sha256 of each input) instead of copies of the native
   files. This departs from ADR 0072, which keeps opaque native files as evidence: the model
   file is committed with the plant (see "Model files are published with the study"), so the
   committed file at the recorded revision and hash is the reproducible input, and a copy per
   run would only duplicate it.

### A mapped model file first

The `aspen:` section of `process/simulation.yaml` holds the following keys:

- `release`;
- `model`, `input` and `files`: staged and hashed as bytes, as in ADR 0072;
- `components`: cheme id to Aspen component id;
- `mappings`: ADR 0072's native-to-cheme ids for streams, units and instruments, validated
  against `flowsheet.yaml` and the instrument list;
- `writes`, `outputs` and `compare`.

The section is inline rather than in a file of its own, because `simulation.yaml` is already a
fingerprinted input of every simulated value and is validated with line numbers. The key is
`writes`, not `inputs`: `WorkerConfiguration.inputs` already names the list of model files that
are hashed and staged.

**Units.**

- Every write, output and compare entry declares an Aspen unit. Mole and mass fractions take
  none.
- Core converts through an explicit alias table from Aspen spellings to cheme spellings
  (ADR 0096: writers keep cheme's spelling, so `C` becomes `°C` and `kPa` becomes `kPa(a)`; a
  bare `C` is never handed to the UCUM reader, which would read it as the coulomb).
- An alias enters the table only with a test that checks Aspen's own Unit Table factor
  (captured live) against `foundation.units`. The first table holds the SI family and `C`, `hr`,
  `bar` and `atm`. Calorie, Btu, °F, psia and lb wait for that check, because Pint's calorie is
  the thermochemical one.
- Aspen pressures are absolute. Gauge units are refused, and so are gauge pressure units in the
  flowsheet of an Aspen route (`cheme.aspen-unit-unknown`).
- Temperature differences are never mapped. A `compare` with `expect` is evaluated in its
  declared unit without conversion, so no offset can be applied to a difference.

**What paths may be mapped.** Only node kinds on a verified list may be mapped. A kind joins the
list when verify-live item 12 shows that its `Value` and `UnitString` change together when the
unit set changes. The first list:

- feed stream specifications: `TEMP`, `PRES`, `TOTFLOW`, `FLOW`;
- stream results: `RES_TEMP`, `RES_PRES`, `RES_MASSFLOW`, `RES_MOLEFLOW`, `MOLEFRAC`,
  `MASSFRAC`;
- block results: `QCALC`, `BRAKE_POWER`, `REB_DUTY`, `COND_DUTY`.

A path of any other kind is refused at validation (`cheme.aspen-mapping-invalid`). HEATX
`VALUE`, which #445 found in base units, is refused until item 14 passes.

**Writes.** A write puts a cheme value into the reviewed model, with an explicit Aspen unit.
The value is either a stream quantity of the run's case (`from: {stream, quantity}`) or a
literal with provenance and source. Values the model already holds are not touched. A write is
proven four times:

1. **Guards.** Before writing, each `require: [{path, token}]` guard must read its token: the
   flow basis (`FLOWBASE` = `MASS`), the composition basis (`BASIS` = `MOLE-FRAC`), the
   condenser type. A `TOTFLOW` write requires its `FLOWBASE` guard and a composition write its
   `BASIS` guard, with the token of its `basis:` (`BASIS_TOKENS`, item 16). A guard is only
   read, never written. Tokens are compared after trimming
   surrounding whitespace, case-insensitively (Aspen stores keywords in upper case); a
   non-string value never matches.
2. **Read-back.** The worker writes with `SetValueAndUnit` at the Unit Table column of the
   declared unit and reads the value back. A different value or unit refuses the run before it
   starts (`cheme.aspen-write-adjusted`, `cheme.aspen-unit-mismatch`).
3. **Re-read after the run.** A design spec, Calculator, Transfer or sensitivity block can
   overwrite a written value during the run, so the worker reads every written path again
   after the run, and core requires it unchanged.
4. **Use.** Each write names the result node that shows the value Aspen actually used, as
   `used: {path, unit, tolerance}`, for example `RES_TEMP` for a feed's `TEMP`. `used.unit`
   defaults to the write's unit and the tolerance to 1e-9 absolute or 1e-6 relative. Core
   converts the written value into `used.unit` and puts that expected value into the plan; the
   worker reads the used node after the run, and core requires its `UnitString` to equal
   `used.unit` and its value to agree within the tolerance.
   Defaults are supplied for the feed specification nodes: `TEMP` to `RES_TEMP`, `PRES` to
   `RES_PRES`, `FLOW` to `MOLEFRAC` or `MASSFRAC` by the write's basis, and `TOTFLOW` to
   `RES_MASSFLOW` or `RES_MOLEFLOW` by the token its `FLOWBASE` guard requires (a `TOTFLOW`
   write without that guard is refused). This catches a `TEMP` written to a stream that is
   specified by `P` and `VFRAC`: the write reads back correctly, but Aspen ignores it.

The worker also lists the model's design specs, Calculators, Transfers and sensitivity blocks.
It refuses a model in which one of them writes a mapped path, wherever the tree exposes their
targets (verify-live item 15). The re-read and the used value cover the rest.

**Components.** The worker lists the model's component ids and requires the set to equal the
values of `components:` (`cheme.aspen-mapping-invalid`). A composition write sets every
component, writing zero for those the case lacks, so no component keeps an old fraction.

**Composition basis.**

- A composition write or output declares `basis: mole_fraction` or `mass_fraction`.
- For a write, the case's composition must already have that basis, and a guard must show the
  matching Aspen token.
- An output reads `MOLEFRAC` or `MASSFRAC` to match, and publishes with that basis.
- A composition must sum to 1 within 1e-8 and is never renormalised.

**Outputs.**

- An output maps an Aspen path to a cheme stream quantity: `temperature`, `pressure`, `flow`,
  `duty`, or a `composition` assembled from per-component paths. `sign: -1` turns a removed
  heat into the duty of the flowsheet's energy stream; it is allowed on a duty only, since it
  is applied before the unit conversion, which is affine for a temperature.
- The declared unit must equal the node's `UnitString`. Any other unit is
  `cheme.aspen-unit-mismatch`. There is no reading in a second unit.
- Every mapped output is published, or none is. An empty, missing or non-numeric `Value` is
  `cheme.aspen-output-missing` (error), and the run publishes nothing. A skipped output must
  never let ADR 0072's publication delete the previous cell.
- `to:` takes no `case`: outputs always go to the run's case.
- An output whose cell is given, assumed or another producer's is refused at validation
  (`cheme.aspen-mapping-target-protected`). The finding names every such cell and says to clear
  it. Cells are never cleared automatically.

**Compare.** A compare entry reads an Aspen path and checks it within a tolerance against an
authored cheme value, either a stream quantity (`against`) or a literal with its source
(`expect`). It never publishes. A miss is `cheme.aspen-deviation` (warning). This is how a
reviewed model's pressures and specifications are held to `DESIGN.md`.

### Convergence without message text

A run is `converged` only when every one of these holds. Otherwise it is `failed`
(`cheme.aspen-not-converged`) and nothing is published.

1. **Status codes.** Every block reports a status code that the worker can classify. Blocks
   inside hierarchy blocks count, and so do design specs, Calculators and convergence blocks.
   A run from which no block was read fails: an empty list proves nothing.
   - Codes are classified as whole values against a table pinned from the type library and
     live runs (items 8 and 9); success is not read from bit 1 alone, because 8324, "completed
     with warnings", fails `& 1`. The results-incompatible bit (16) is the one bit tested on
     its own: it always fails.
   - The table is pinned from V14 (items 8 and 9): 8321 (clean), 9345 (clean RadFrac), 129 (a
     user convergence block, converged) and 513 (a system one, converged) are clean; 8324 and
     132 are warnings. `1` never occurs. 8324 is a warning only when the block has results;
     8324 without results (a block fed nothing) fails.
   - A warning code is `cheme.aspen-block-warning`, and the run continues.
   - An unknown code fails the run and names the code.
2. **Iteration counts.** Every convergence block, user-defined or system-generated, must
   classify as converged *and*, wherever its iteration count and limit are readable, report
   `TOT_ITER < MAXIT` (item 9) against the block's own `MAXIT`.
   - *Changed by the verify-live session.* The draft fell back on the method's global default
     (`WEG_MAXIT` and its equivalents) when the block left `MAXIT` unset. On V14 a system block
     has no `Input` folder, and a nested one counts its iterations across the outer loop
     (`TOT_ITER` 50 against `SEC_MAXIT` 30 on a clean run; 35 and 153 on the cumene example),
     so comparing it with the method default fails clean runs. Item 9 also showed that the code
     alone tells a loop at its cap (160) from a converged one (129, 513). A block without its
     own `MAXIT` is therefore judged by its status code alone.
   - A model whose system convergence block cannot be reached either way (`$OLVER01` in #445)
     is refused, with the hint to define the tear convergence block explicitly in the
     reviewed model. Core cannot see an unreachable block in the tree, so it finds the loop
     from the flowsheet: the plan lists the material streams on a loop of
     `process/flowsheet.yaml` (`recycle`, through block port delegation), and a run with a
     loop from which no convergence block was read fails (`cheme.aspen-not-converged`) with
     that hint. System blocks are listed under `\Data\Convergence\Convergence` with the user
     blocks (item 9), and core checks every block listed there.
   - A block "has results" when its `Output` folder holds a number with a unit (`UnitString`)
     other than its message (`BLKMSG`). Without results, V14 still fills `Output` with unitless
     placeholders (item 8).
3. **Deactivated blocks.** These are listed and reported (`cheme.aspen-block-warning`). A
   mapped output that reads from a deactivated block is an error.
4. **A run really happened.** By default the engine is reinitialised before the run, so no
   result is left over from the stored file. Keeping the stored results as initial estimates
   (`keep_estimates: true`) is allowed: item 18 showed that `Run2` re-executes every block
   after a write, starting from the stored solution.

`PER_ERROR` and the message texts go into diagnostics only.

### Aspen Dynamics (designed; a later pull request)

- **The model.** The engineer supplies a curated, pressure-driven `.dynf`.
- **The run.** The worker:
  1. opens the model and writes the `writes:` entries, proven as for Aspen Plus;
  2. runs `Initialization`;
  3. runs `Steady State` or `Dynamic` to the case's `end_time`, as declared under
     `aspen.dynamics.cases`.
- **Fixed variables only.** Every write and event target must be a Fixed variable (its `Spec`,
  item 25). A Free or Initial variable is refused, because only a Fixed variable keeps a written
  value.
- **Recorded variables** (`aspen.dynamics.record`).
  - They are sampled from their `History` into a CSV in Aspen's units, with stable stream, unit
    or instrument references.
  - Core then converts every column to the flowsheet's unit, in cheme's spelling, and the time
    column to `time_unit`. It rewrites the CSV and hashes it, and only then writes the
    `cheme/trajectory/v1` manifest. A published final value therefore equals the last row, in
    the published unit, as ADR 0072's evidence check requires.
- **Time.** The model's own time unit is read and must equal the declared `time_unit`
  (item 26).
  - The grid has no sample row at an event time, only the event's `before` and `after` rows.
  - The last row's time is snapped to `end_time` once the model reports reaching it within a
    tolerance. ADR 0072 compares `achieved_end` with `requested_end` exactly.
- **A dynamic scenario is a flowsheet case.** An event at time `t` sets a Fixed variable to a
  stream quantity of a named case or to a literal with provenance. The worker:
  1. runs to `t`;
  2. writes a `before` row;
  3. writes the value;
  4. writes an `after` row;
  5. resumes.

### Provenance, evidence and the licence

- **The session record.** Each run's evidence holds `aspen-session.json`:
  - release, server file version and build, ProgID and CLSID;
  - the Windows and Aspen languages;
  - whether a licence was obtained;
  - the process identities, and how the session ended (quit, killed, leaked);
  - the model file hashes.
- **The solver record.** The solver records Aspen's version and the property method that the
  model declares.
- **Evidence holds hashes, not copies.** The native model is not copied into the evidence: it
  is hashed in `cheme-inputs.json`, and the committed file at that revision is the input. The values read from Aspen (`aspen-reads.json`) are the
  values the run publishes, together with the compare readings.
- **Model files are published with the study.** The reviewed `.bkp` is committed with the
  plant, next to its `simulation.yaml` (by convention `process/aspen/`), and lives in the same
  repository and under the same licence as the rest of the study, public ones included. A
  mapped run is only reusable, and its results only findable and reproducible (FAIR), if the
  model it ran is there. This is common practice: models are published as paper supplements
  and in open repositories. The process library hosts the `.bkp` of its Aspen cases.
  - What a model file is not used for: shipping AspenTech's own material. AspenTech's
    standard terms list "simulation files" and "databases" in their definition of Software;
    that is read here as the example and template files and databanks AspenTech supplies, not
    a model an engineer built. So AspenTech's shipped example files, and captures made from
    them, are never committed, and a `.bkp` is never used to redistribute databank contents
    in bulk. Each institution checks its own licence agreement; the guide says so.
  - Core itself ships no Aspen file, databank or captured result: its tests use synthetic
    captures only, so CI needs no licence.
- **Benchmarking.** No Aspen property method is benchmarked (ADR 0014). Every run reports
  `cheme.process-sim-method-unbenchmarked` (info), and `methods.yml` claims nothing for the
  Aspen route.

### Rule ids

| Stage | Rule ids |
| --- | --- |
| Validation (static findings) | `cheme.aspen-mapping-invalid`, `cheme.aspen-mapping-target-protected`, `cheme.aspen-unit-unknown` |
| Run | `cheme.aspen-session`, `cheme.aspen-licence-unavailable`, `cheme.aspen-unit-mismatch`, `cheme.aspen-write-adjusted`, `cheme.aspen-output-missing`, `cheme.aspen-not-converged`, `cheme.aspen-block-warning`, `cheme.aspen-deviation` |

### Defaults for questions raised in review (revisable)

These are the coordinator's defaults; Artur confirmed item 2 (model files are published with
the study). Each can be revisited without changing the rest of this decision.

1. **Producer switch.** Another producer's calculated cells are never cleared automatically.
   The run is refused, and the finding names the cells to clear.
2. **Model files.** The reviewed `.bkp` is committed with the plant, public repositories
   included, and the library hosts its Aspen cases' models. AspenTech's shipped example files
   and captures from them are never committed. Core's tests stay synthetic.
3. **One simulator.** There is one simulator per `simulation.yaml`.
4. **Timeout.** The default is 900 s (a hung run holds a licence until it ends), configurable
   per run and per Dynamics case between 60 s and a hard ceiling, today ADR 0072's 3600 s.
5. **`Export(10)`.** Creating a `.dynf` from a mapped `.bkp` becomes its own later command. Its
   output goes to the engineer for review, never straight into a run.

### Out of scope

- Generating an Aspen flowsheet from cheme's model: a later ADR that goes block by block,
  reports each correction as a finding and reuses #445's probe results.
- HYSYS.
- Remote or scheduled transports.
- #445's simulator decision gate (`simulator_selection`), which would be a separate pull
  request if wanted.
- Archiving the solved native file.

## Consequences

- **Positive.**
  - A plant can run the Aspen Plus model its engineers reviewed, with cheme's provenance,
    evidence, staleness and v2 outcomes.
  - The later Aspen Dynamics results arrive as trajectories with stable references, in the
    flowsheet's units.
  - CI needs no commercial software.
- **Positive.**
  - No value crosses the boundary without a declared and verified unit.
  - No write is trusted until Aspen is shown to have used it.
  - No convergence is claimed from message text or from a single bit.
  - The two classes of #445 defect, unit sets and quiet corrections, are closed by
    construction, and its tear-loop false success is caught by the iteration counts.
- **Negative.**
  - The mapping is hand-written and must follow the model. A renamed Aspen block breaks it: the
    run is refused, with the path.
  - Mapped mode checks what is mapped, not the whole model. The reviewed `.bkp` stays the
    engineer's responsibility.
  - The verified list of path kinds and the unit table start small.
- **Negative.**
  - Results depend on the licensed binary and its databanks, and two installs can differ. The
    evidence records which one ran.
  - A plant that switches from DWSIM must clear DWSIM's calculated cells and `propagate`'s
    cells by hand, and the refusal names them.
- **Breaking?** No, under [ADR 0032](0032-semantic-versioning-from-1-0-0.md):
  - `aspen-plus` and `aspen-dynamics` were refused simulator names and become accepted ones;
  - the `aspen:` section is a new optional field of `cheme/simulation/v1`;
  - the rule ids, the adapter hooks and the environment variable are additions;
  - splitting `molecular` changes no result of an existing backend.

  Aspen's values land in the same flowsheet cells, with the same shape, that maturity, heat
  integration and the stream table already read, and they carry a new producer. Those readers
  change in nothing but the maturity requirement described above. v2 keeps the breaking label
  ADR 0072 gave it, and this ADR does not widen it. This is a minor release.
- **Limitations.**
  - One simulator per `simulation.yaml`.
  - A run lasts at most 3600 s.
  - Windows only, local machine only, `.bkp` only in the first release.

### Verify live (Aspen Plus V14 and Aspen Dynamics V14, Windows)

- Each item is decided in code only after a live session confirms it. The expected value is
  what is known today.
- A mismatch changes the implementation, not this decision, and is recorded as an update to
  this ADR.
- Items 1–22 gate the first (Aspen Plus) pull request. Items 23–28 gate Aspen Dynamics.
- The probe steps are in the [verify-live checklist](../framework/aspen-verify-live.md), with
  the constant each item pins.
- **Run on 2026-12-10** on Aspen Plus V14 (40.0.0.359), with AspenTech's shipped examples.
  The checklist records what each item showed. In short:
  - Items 1–19, 21 and 22 ran; item 5's licence-unreachable HRESULT and item 20 (no second
    language pack) did not. Items 23–28 did not run: Aspen Dynamics is not installed there.
  - Matched: items 1, 2, 4, 6 (dialogs), 7, 11, 14, 16–19, 21 and 22.
  - Differed, changing the implementation only: `apmain.exe` starts at open, not at `Run2`
    (3); `Close` alone ends the server (6); the status codes and the has-results test (8);
    `PER_ERROR` is a table (10); the unit-row attribute counts from 1 (13).
  - Not anticipated, changing the implementation: the `LocalServer32` value is unquoted, and
    COM activation needs `SYSTEMDRIVE` in the worker's environment (1).
  - **Changed this decision:** item 9 (rule 2 of "Convergence without message text").

**Aspen Plus**

1. **ProgID and late binding.** `Apwn.Document.40.0` is registered. `CoCreateInstanceEx` with
   `IID_IDispatch` wrapped in `dynamic.Dispatch` starts a new `AspenPlus.exe` and uses no
   `gen_py` module (#445, registry). Run it twice: without a `gen_py` cache, and with one made
   by makepy for the Aspen type library present, to show the worker ignores it.
2. **Opening files.** `InitFromArchive2` opens a `.bkp`. Which call opens an `.apw`
   (`InitFromFile2` expected).
3. **Processes.** Use `Get-CimInstance Win32_Process` (wmic is gone) to read the image,
   `ParentProcessId`, `CommandLine`, `SessionId` and `CreationDate` of each Aspen process:
   - whether the COM-started server carries `-Embedding`;
   - whether `CoGetServerPID` returns the server's pid;
   - when `apmain.exe` starts (expected at `Run2`, not at open) and which process is its
     parent;
   - whether `apwn.exe` still exists in V14.
4. **Licence release after a kill.** Record the licence mode (local file, network server or
   tokens). After `taskkill /T /F` of the server, retry a new session every 10 s for up to
   10 min, and record when the licence comes back. Expected: at once for a local licence, and
   after the server's timeout for a network licence. The transport's wait follows what is
   observed.
5. **Licence checkout.** At which call the licence is checked out (`CoCreateInstanceEx`,
   `InitFromArchive2` or `Run2`), and the HRESULT when none is available.
6. **Dialogs.**
   - Whether `SuppressDialogs = 1` before `InitFromArchive2` suppresses every modal dialog.
     Provoke the dialogs by opening a `.bkp` saved by an older release (the upgrade prompt),
     and one that references a missing user databank.
   - Whether `Quit` after unsaved writes raises a save prompt, and whether `Close` without
     saving avoids it.
7. **Asynchronous run.**
   - `Engine.Run2(1)` returns at once, and `Engine.IsRunning` falls to false at the end.
   - `Engine.Stop()` stops a running solve.
   - Whether polling `IsRunning` raises `RPC_E_CALL_REJECTED` (-2147418111). If it does, the
     worker registers a COM message filter.
8. **Status codes.**
   - Read the status enumeration (`HAP_COMPSTATUS` and the `AttributeValue(12)` values) from
     the type library.
   - Reproduce a clean block, a block with warnings (expected 8324), a block fed nothing
     (8324 without results, an error in #445), an error block and an input-incomplete block
     (2105410 seen in #445). Record the exact codes of clean blocks of several kinds.
   - Pin the classification table.
9. **Tear loop at its cap.** In a recycle model, lower the tear convergence block's maximum
   iterations (#445 saw the failure at WEG_MAXIT 200) until the loop stops at the cap. Then
   find a signal that is not text:
   - `TOT_ITER` against `MAXIT` on a user-defined convergence block, and the names of the
     per-method limit keywords and their global defaults (expected `WEG_MAXIT`, and Broyden,
     Newton and secant equivalents, under the convergence options);
   - its status code;
   - whether a system-generated block (`$OLVER01`) can be reached by enumerating
     `\Data\Convergence` or a results summary.
10. **`PER_ERROR`.** Its value on a clean solve (expected 1 on `testprob.bkp`, #445) and on a
    failed one. Diagnostics only.
11. **Output paths and units.** Under SI, record the `UnitString` of each result:
    - `\Data\Streams\<S>\Output\RES_TEMP`: `K`;
    - `RES_PRES`: `N/sqm`;
    - `RES_MASSFLOW`: `kg/sec`;
    - `MOLEFRAC\MIXED\<c>`: no unit;
    - block `Output\QCALC`: `Watt`;
    - `BRAKE_POWER`: `Watt` (#445);
    - RadFrac `Output\REB_DUTY` and `COND_DUTY` (group code).
12. **Unit-set swap and factors.**
    - For every node kind on the verified list, change the output unit set (SI, then ENG,
      then a custom set) and confirm that `Value` and `UnitString` change together.
    - Capture the Unit Table's conversion factors for every alias, and the ones waiting
      (calorie, Btu, °F, psia, lb), and check them against `foundation.units`.
13. **Writing in a unit.** `AttributeValue(HAP_UNITROW)` gives a node's unit row. The `C`
    column of `\Unit Table\TEMPERATURE` with `SetValueAndUnit(30, column)` on a feed's
    `TEMP\MIXED` reads back as 303.15 `K`, or as 30 with `UnitString` `C`.
14. **HEATX `VALUE`.** Whether `SetValueAndUnit` honours the column there. #445 found it in base
    units whatever the unit set.
15. **Overwritten and ignored writes.**
    - A `TEMP` written to a stream specified by `P` and `VFRAC` reads back unchanged, but
      `RES_TEMP` differs.
    - A design spec or Calculator that varies a written path changes it during the run.
    - How a design spec's, Calculator's, Transfer's and sensitivity block's targets can be
      listed from the tree.
16. **Feed input nodes and components.**
    - The names `TEMP\MIXED`, `PRES\MIXED`, `TOTFLOW\MIXED` and `FLOW\MIXED\<c>` exist, and so
      do the basis nodes `FLOWBASE\MIXED` (`MASS`, `MOLE`) and `BASIS\MIXED` (`MOLE-FRAC`,
      `MASS-FRAC`).
    - Fractions written there are not renormalised, and components that are not written keep
      their old values.
    - Find the path that lists the model's component ids (expected
      `\Data\Components\Specifications\Input\TYPE`).
17. **Unset values.** What `Value` returns for an unset input, and for an output of a block that
    did not run (expected `None` or an empty string).
18. **Re-execution.**
    - Whether `Run2` after `InitFromArchive2`, with unchanged inputs, re-executes the blocks.
    - A signal that a run took place, such as an iteration or run counter.
    - What `Engine.Reinit` takes to reinitialise everything.
19. **Side files.** Which files Aspen writes beside the staged `.bkp` and in its working folder,
    and whether `Close` or `Quit` modifies the staged `.bkp`.
20. **Language.** Run the same model with the Windows UI and Aspen's language pack in English,
    and then each in another language (German or Chinese). `BLKMSG` and `ROWSTAT` text follows
    Aspen's installed language, not Windows. Status codes, HRESULTs and numbers stay equal.
21. **RadFrac `CONDENSER` tokens** for `require` guards: `TOTAL`, `PARTIAL-V` and `NONE`
    accepted, `PARTIAL-VL` rejected (#445), `PARTIAL-V-L` unknown.
22. **`ERRORS_BAD_CONTEXT`.**
    - The group's note does not name the failing call. It records `com_error -2147352567` with
      source `AspenModeler` and "A string value was expected", so it comes from Aspen Dynamics.
    - Reproduce it with a late-bound read and write of `Flowsheet.Blocks("<id>").<var>.Value`
      and a `RunMode` assignment, with and without the run-time append.
    - Check that the Aspen Plus calls the worker uses do not need it.

**Aspen Dynamics** (before its pull request)

23. **ProgID and server.** `AD Application` (group code), whether a versioned ProgID exists for
    V14, and which server image it starts (expected `AspenModeler.exe`), with the same process
    facts as item 3.
24. **Run control.**
    - `Simulation.RunMode` takes `Initialization`, `Steady State` and `Dynamic`.
    - `Simulation.EndTime` with `Simulation.Run(True)` blocks until done.
    - Find the properties that report success and the current time.
25. **Variable specs.** A variable's `Spec` (Fixed, Free, Initial) can be read, and only a
    Fixed variable keeps a value written before `Initialization`.
26. **Time and history.**
    - The model's time unit (expected hours) and its communication interval.
    - `Record = True` before the run.
    - The history's start, end and interval, and its capacity.
    - Reading a value at a time.
    - The unit property of a variable (`Value` in base units: C, bar, kmol/hr expected).
27. **Pause and resume.** Run to an event time, write a Fixed variable, and resume without
    reinitialising.
28. **`OpenDocument` and closing.** `OpenDocument` on a staged `.dynf` and its side files, and
    `CloseDocument(False)` without a prompt.

## Evidence

- To be implemented in the first pull request (Aspen Plus, `.bkp`):
  - `src/chemeascode/domains/process/simulation/aspen.py`: the adapters, static findings, the
    unit alias table, the plan and normalisation;
  - `aspen_schema.py`: the `aspen:` section;
  - `src/chemeascode/integrations/aspen_session.py`: the transport;
  - `src/chemeascode/integrations/aspen_worker.py`: the Windows worker;
  - the hooks and the `translates`/`molecular` split in `worker_adapters.py`, `worker_run.py`,
    `backends.py`, `translate.py`, `record.py`, `sheets.py`, `model_basis.py` and
    `project/maturity.py`;
  - `stage_inputs` and `limited_environment` in `integrations/workers.py`;
  - `tests/aspen_fake.py` (the fake COM tree, host and process API, and the synthetic
    capture, built in code), `tests/test_process_aspen_*.py` and `tests/test_boundaries.py`;
  - the live tests (`tests/test_process_aspen_live.py`) and real captures come with the
    verify-live session, not with this pull request.
- User documentation: [Aspen Plus and Aspen Dynamics](../framework/aspen.md) and the
  [adapter author guide](../framework/project-workers.md).
- Review material: closed pull request #445 (its ADR 0080 and live probe notes); the group's
  Aspen code listed in Context, read and not copied; an independent review of this ADR's first
  draft.
