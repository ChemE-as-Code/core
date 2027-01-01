# Aspen Plus and Aspen Dynamics (experimental)

!!! warning "Experimental: verified on Aspen Plus V14 build 40.0.0.359"
    `simulator: aspen-plus` is implemented after
    [ADR 0097](../adr/0097-aspen-plus-and-aspen-dynamics-as-project-worker-adapters.md). Its
    paths, ProgIDs, status codes and other constants were verified on Aspen Plus V14 build
    40.0.0.359 with AspenTech's shipped examples (the [verify-live checklist](aspen-verify-live.md)
    records what each item showed); the ADR is Accepted with the convergence rule the session
    amended. CI tests against a fake COM tree; the live tests run on a licensed machine.

    - It covers Aspen Plus with `.bkp` files. `simulator: aspen-dynamics` and `.apw` files are
      still refused; Aspen Dynamics below is design only and has not run against Aspen.
    - Other Aspen Plus versions and language packs are not verified.

cheme-as-code runs an Aspen Plus model that your engineers built and reviewed. It can draft
that model from the flowsheet as an input file
([below](#drafting-the-model-from-the-flowsheet), ADR 0109), but only the reviewed model runs.
You commit the model file, and `process/simulation.yaml` declares four things, each with a
unit:

- which cheme values are written into which Aspen variables;
- which Aspen results come back into `process/flowsheet.yaml`;
- which authored values are only compared;
- the unit of each of them.

The run goes through the shared project-worker path
([ADR 0072](../adr/0072-shared-project-worker-execution-and-results.md)). It gets the same
fingerprints, staleness, run record and `cheme/adapter-result/v2` outcome as any other worker.

## Commit your model with the study

Commit the reviewed `.bkp` with the plant, next to `process/simulation.yaml` (by convention
`process/aspen/<plant>.bkp`), in the same repository as the rest of the study. A mapped run is
only reusable and reproducible if the model it ran is there: the run's evidence records the
model's hash, not a copy, and the committed file at that revision is the input. Publishing
models with a study, in a paper's supplement or an open repository, is common practice.

Two things not to commit:

- AspenTech's own shipped example and template files, or captures made from them;
- databank contents in bulk. A `.bkp` carries the parameters your model retrieved, which is
  fine; it is not a way to redistribute a databank.

AspenTech's standard terms list "simulation files" and "databases" in their definition of
Software. This guide reads that as the files and databanks AspenTech supplies, not a model you
built, but your institution's licence agreement is what applies: check it once.

Core ships no Aspen file, databank or result; its tests use synthetic data only. The run's
evidence records your licence server's host name only if the machine sets
`CHEME_ASPEN_RECORD_LICENCE=1`.

## Installing on Windows

Core never imports pywin32. The Aspen worker (`src/chemeascode/integrations/aspen_worker.py`,
standard library and pywin32 only) runs in a separate Windows Python, on the machine that
holds the licence:

```bat
py -3.12 -m venv C:\aspen-env
C:\aspen-env\Scripts\pip install pywin32
set CHEME_ASPEN_PYTHON=C:\aspen-env\Scripts\python.exe
cheme process simulate --fill
```

- `CHEME_ASPEN_PYTHON` is the path of one executable. It is passed as one argument, never
  split and never run through a shell, so spaces and backslashes in the path are safe. There
  is no command-string variable.
- Without `CHEME_ASPEN_PYTHON` or the generic `CHEME_WORKER_PYTHON`, the run stops with
  `cheme.process-worker`.
- Only one Aspen run may run at a time on a machine. A machine-wide lock
  (`%ProgramData%\cheme\aspen.lock`) enforces this, so cheme knows which Aspen processes
  belong to the run.
- When a run exceeds `timeout_s` (default 900 s, at most 3600 s), cheme kills that run's own
  Aspen processes, and then the worker. It identifies those processes by pid, image, start time
  and Windows session. It never touches an Aspen window you opened yourself. If it cannot tell
  which new Aspen process is its own, it kills none of them and names the candidates in a
  `cheme.aspen-session` finding.
- Before opening your model, the worker must identify the one Aspen process that its own COM
  call started. If it cannot (another Aspen started at the same moment, or the process list
  cannot be read), it stops with `cheme.aspen-session` and does not open, run or close Aspen.
- `timeout_s` is at least 60 s.
- If another Windows user created the lock file and you cannot open it, the run is refused.
  Ask an administrator to give the `Users` group modify access to `%ProgramData%\cheme`.

### pywin32 troubleshooting

The worker starts Aspen with pure late binding (`dynamic.Dispatch` on `CoCreateInstanceEx`). It
neither reads nor writes a `gen_py` cache. The steps below are the known pywin32 failure modes
of other tools, from the group's notes.

- **`AttributeError: ... CLSIDToClassMap`** when another script uses `gencache` or
  `EnsureDispatch`: the `gen_py` cache is stale.
  - Delete the `gen_py` folder in `%TEMP%` and rerun.
  - `python -c "import win32com; print(win32com.__gen_path__)"` prints the folder's path.
- **Early binding wanted by another tool**:
  - Run makepy (`python -m win32com.client.makepy`).
  - Select "Aspen Plus GUI ... Type Library" for your release.
  - cheme's worker does not need this.
- **`pywintypes.com_error: (-2147352567, 'Exception occurred.' ...)`** from `AspenModeler`,
  with "A string value was expected":
  - This comes from Aspen Dynamics under late binding.
  - The group's fix was to add the code to `ERRORS_BAD_CONTEXT` in
    `win32com/client/dynamic.py`. Do not edit site-packages.
  - If the live checks show that it is needed, cheme's worker makes the same addition at run
    time.

## Declaring the model

```yaml
schema: cheme/simulation/v1
kind: simulation
simulator: aspen-plus
aspen:
  release: V14                          # resolves the ProgID Apwn.Document.40.0
  model: hda-1 Aspen Plus PR            # shown with every calculated value
  input: process/aspen/hda-1.bkp
  files: [process/aspen/hda-1.bkp]
  components: {H2: H2, CH4: CH4, TOL: TOLUENE, BZ: BENZENE, BIPH: BIPHENYL}
  writes:
    - path: \Data\Streams\S1\Input\TOTFLOW\MIXED
      unit: kg/hr
      require: [{path: \Data\Streams\S1\Input\FLOWBASE\MIXED, token: MASS}]
      from: {stream: S1, quantity: flow}
    - path: \Data\Streams\S1\Input\FLOW\MIXED\{component}
      basis: mole_fraction
      require: [{path: \Data\Streams\S1\Input\BASIS\MIXED, token: MOLE-FRAC}]
      from: {stream: S1, quantity: composition}
  outputs:
    - {path: \Data\Streams\S12\Output\RES_TEMP, unit: K, to: {stream: S12, quantity: temperature}}
    - {path: \Data\Streams\S12\Output\RES_MASSFLOW, unit: kg/hr, to: {stream: S12, quantity: flow}}
    - path: \Data\Streams\S12\Output\MOLEFRAC\MIXED\{component}  # block style: { } in a path
      basis: mole_fraction
      to: {stream: S12, quantity: composition}
    - {path: \Data\Blocks\E102\Output\QCALC, unit: kW, sign: -1, to: {stream: Q4, quantity: duty}}
  compare:
    - {path: \Data\Streams\S12\Output\RES_PRES, unit: kPa, tolerance: {absolute: 1},
       against: {stream: S12, quantity: pressure}}
```

### The `aspen:` section

The section sits in `simulation.yaml`, not in a file of its own. It is therefore part of the
fingerprint of every value it produces, and it is validated with line numbers. The full key
list is in the ADR.

`cheme validate` checks the mapping against the flowsheet for every case, and
`cheme process simulate` checks it again for the run's case before it starts Aspen. A mapping
error refuses the run without opening Aspen.

### Units

- Every write, output and compare entry declares an Aspen unit, in Aspen's spelling (`kg/hr`,
  `N/sqm`, `Watt`, `C`). Mole and mass fractions have no unit.
- Core converts between the Aspen unit and the flowsheet's unit through a fixed alias table.
  It holds SI units, `C`, `hr`, `bar` and `atm`, and the units whose factors were checked
  against Aspen V14's own results: `F`, `psia`, `lb/hr`, `Btu/hr` (the IT Btu) and `tonne/hr`,
  and `lbmol/hr` (the same avoirdupois pound, as cheme's `lbmol/h`). The calorie units are not
  in it.
- An unknown unit, a gauge pressure unit, or a gauge pressure unit in your flowsheet is refused
  at validation (`cheme.aspen-unit-unknown`).
- Only node kinds that are known to report their unit truthfully can be mapped. The first
  release accepts:
  - feed `TEMP`, `PRES`, `TOTFLOW` and `FLOW`;
  - stream `RES_TEMP`, `RES_PRES`, `RES_MASSFLOW`, `RES_MOLEFLOW`, `MOLEFRAC` and `MASSFRAC`;
  - block `QCALC`, `BRAKE_POWER`, `REB_DUTY` and `COND_DUTY`.

  A HeatX block's `VALUE` (its specified duty or temperature) has no unit row in V14, so it
  cannot be written in a declared unit and is not accepted.

### Writes

A write puts a value of the run's case (`from:`), or a literal with `provenance` and `source`,
into the reviewed model. Each write is proven four times, by the worker before the run and by
core from what the worker read after it:

1. **Guards.** Each `require:` guard is read, never written. If the model's flow basis,
   composition basis or another keyword differs from the token, the run is refused. Tokens are
   compared after trimming whitespace, ignoring case.
2. **Read-back.** The value is written in the declared unit and read back. If Aspen changed
   the value or the unit, the run is refused (`cheme.aspen-write-adjusted`,
   `cheme.aspen-unit-mismatch`).
3. **Re-read.** After the run every written path is read again, because a design spec or
   Calculator may have changed it.
4. **Use.** The value Aspen actually used is read from a result node (`used:`). For example,
   a feed's `TEMP` is checked against its `RES_TEMP`, which catches a temperature written to a
   stream specified by pressure and vapour fraction. Feed specifications have defaults (a
   `TOTFLOW` write is checked against `RES_MASSFLOW` or `RES_MOLEFLOW`, following its
   `FLOWBASE` guard, which it therefore needs); other writes must name their `used:` node.

A `TOTFLOW` write needs a `require:` guard on `FLOWBASE` (`MASS` or `MOLE`), and a composition
write one on `BASIS` with the token of its basis (`MOLE-FRAC` or `MASS-FRAC`). The guard must
name the node of the stream the write sets (`{stream}` in a guard's path expands like the
write's); a guard on another stream's node does not count.

The model's component list must equal `components:`. A composition write sets every component,
writing zero for those your case lacks: Aspen keeps the old value of a component that is
not written and normalises the sum silently when it runs. The write's `basis:` must match your case's composition
basis.

### Outputs

- The declared unit must be the unit that Aspen reports for that node: the unit set of the
  model. A different unit is `cheme.aspen-unit-mismatch`.
- `sign: -1` is for a duty only: it turns a heat Aspen reports as removed into the duty of
  your energy stream.
- Either every mapped output is published, or none is. A missing or empty value is
  `cheme.aspen-output-missing` and stops the run.
- Outputs are published only into cells that are not given, assumed or another producer's.
  Mapping into such a cell is refused at validation
  (`cheme.aspen-mapping-target-protected`). The finding lists the cells; for example, after a
  DWSIM run, clear DWSIM's calculated cells. cheme never clears them for you.

### Compare

A `compare` entry reads an Aspen value and checks it against an authored value: a design
pressure, or a reviewed specification with `expect:`. It allows a tolerance and never
publishes. A miss is `cheme.aspen-deviation` (warning).

### Several streams at once

- One entry can cover several streams: `streams: [S12, S14]` with `{stream}` in the path
  expands to one entry per stream.
- `{component}` expands to the Aspen id of each entry in `components:`.
- `mappings:` renames Aspen ids that differ from cheme's, as for any project worker, and
  `{stream}` expands to the Aspen id.

### Convergence

Convergence is decided only from status codes and iteration counts, never from message text,
which comes in Aspen's installed language:

- every block must report a known, successful status code. Blocks inside hierarchies count, as
  do design specs, Calculators and convergence blocks. A block that finished with warnings
  counts only if it has results;
- every convergence block must report success and, where it sets its own `MAXIT`, stop below
  it. A block without its own `MAXIT` (a system block such as `$OLVER01`, or a user block on
  the global default) is judged by its status code, which V14 sets apart for a loop stopped at
  its cap. Its `TOT_ITER` is not compared with the method's default: a nested system block
  counts its iterations across the outer loop.

Define the model's tear convergence blocks explicitly. cheme finds the loops of your flowsheet
from `process/flowsheet.yaml`; a run of a flowsheet with a loop that shows no convergence block
fails (`cheme.aspen-not-converged`). So does a run from which no block could be read.

Only the loops of cheme's own flowsheet are seen. A loop that exists only inside the Aspen model
(a pumparound drawn as separate blocks where cheme has one step, say) is not detected, so
define its convergence block explicitly, too. The reverse case, a loop of cheme's flowsheet
that Aspen's blocks do not close (it runs only through exchanger sides Aspen solves on their
own: a two-stream exchanger drafted as two heaters, an MHEATX side with an outlet
temperature), is declared with `acyclic: true` in the
`aspen:` section. `cheme process aspen-input` writes it only where its drafted blocks hold no
cycle (ADR 0112).

The engine is reinitialised before each run. With `keep_estimates: true` the stored results
are kept as initial estimates instead; V14 re-executes every block after a write, starting from
the stored solution. An unconverged run is recorded in
`process/simulation-attempts/` and publishes nothing.

## Drafting the model from the flowsheet

`cheme process aspen-input` writes the case's translated model, the one DWSIM gets, as an Aspen
Plus input file ([ADR 0109](../adr/0109-generated-aspen-plus-input-files.md)):

```console
$ cheme process aspen-input --case design
wrote process/aspen/<plant>.inp and process/aspen/<plant>.mapping.yaml (case design, Aspen Plus V14)
```

- `<plant>.inp` is the model in Aspen's input language: components with databank aliases, the
  property method and its databanks, feeds, blocks, design specs and the tear convergence. Its
  header comments carry the translation fingerprint, renamed ids and `REVIEW` notes.
- `<plant>.mapping.yaml` is a drafted `aspen:` section: feeds as writes, simulated outlets and
  duties as outputs, in verified units. Cells authored in the case are left out and listed in
  its header.

The draft is not a run input. Open it in Aspen Plus (or check it first with the batch engine,
`aspen <plant>.inp` after `aspsetup.bat`, whose `.his` file lists input errors by line), review
it, and save the reviewed model as `process/aspen/<plant>.bkp`. Then merge the mapping into
`process/simulation.yaml` with `simulator: aspen-plus`.

| Rule | Level | Meaning |
|---|---|---|
| `cheme.aspen-input-unsupported` | error | the input language cannot say what the model says; nothing is written |
| `cheme.aspen-input-review` | warning | written, but Aspen's meaning differs: check it in Aspen |
| `cheme.aspen-input-renamed` | info | an id Aspen cannot take was renamed (8 characters, `A-Z0-9-`) |

Forms that differ from the obvious mapping, all observed on V14:

- A two-stream heat exchanger is two `HEATER` blocks joined by a heat stream. On V14, a block
  on `HEATX`'s cold outlet stops the batch engine without a message.
- A shortcut column is `DSTWU` with two design specs on its key recoveries. They start from the
  case's filled column products and converge to 1 % of their target. At a tighter tolerance,
  V14's secant stopped with "manipulated parameter not changing" near full recovery.
- A rigorous column is `RADFRAC` ([ADR 0112](../adr/0112-aspen-input-for-rigorous-columns-cooled-compressors-and-boundary-feeds.md)):
  - stage 1 is the condenser; feeds go `ON-STAGE`;
  - `stages` is the total of equilibrium stages as specified, and a column with
    `condenser: none` has no condenser stage in either route: `CONDENSER=NONE` here, and in
    DWSIM the condenser object its column always has occupies stage 1 of the same total, at the
    liquid-to-vapour ratio that brings its duty to zero. What DWSIM cannot bring to zero is
    reported as the top residual (`cheme.process-sim-top-residual` beyond 3 % of the reboiler
    duty; [ADR 0113](../adr/0113-the-primary-simulator-and-settling-cross-check-differences.md));
  - the pressure profile is linear from the condenser to the reboiler pressure;
  - side draws are `PRODUCTS` entries with their flow;
  - reflux ratio, product flow and duty specs become `COL-SPECS`;
  - a partial condenser is `PARTIAL-V-L`, its distillate the vapour plus the liquid flow, and
    `RDV` the vapour share;
  - a mole-fraction or temperature spec is refused, because it needs a design spec.
- A compressor with coolers is one `MCOMPR`:
  - each stage's discharge pressure is written, set from the case's inlet pressure as DWSIM
    sets it; MCOMPR's own equal ratio leaves the coolers' pressure drops out;
  - a condensate outlet is its `GLOBAL L` product;
  - the power is `WNET` (brake, with `MEFF`) and the cooling `QNET`.
- A multi-stream exchanger is `MHEATX`, with a block id of at most four characters. Its sides
  are hot or cold by their outlet temperature, and the free side's by the case's value. Aspen
  joins the sides only in the free side's heater, so a recycle through a specified side needs no
  tear.
- A reactor with a vapour and a liquid outlet is followed by an adiabatic `FLASH2`. An isothermal
  reactor is written at its inlet's temperature in the case (a review warning).
- Only the tears that a cycle still needs are written: Aspen refuses a redundant tear.
- The databanks are named (`PURE40`, `AQUEOUS`, `SOLIDS`, `INORGANIC`, `NOASPENPCD`). Without
  them V14 finds no binary parameters. For `NRTL` and `UNIQUAC` the draft also names the
  binary bank `VLE-IG` in `DATABANKS` and `PROP-SOURCES`; without it V14 says every NRTL pair is
  zero (`GM05I.1`).
- A feed is written in the basis its case gives: a `mass_fraction` composition becomes
  `MASS-FRAC`, and the mapping's write of it says `basis: mass_fraction` with the token
  `MASS-FRAC`. A tear's first guess stays in mole fractions.
- The plant's own `interaction_parameters` are written as `PROP-DATA` (`PRKBV` for `PENG-ROB`,
  `RKSKBV` for `RK-SOAVE`) and replace Aspen's values for those pairs; every other pair keeps
  Aspen's (ADR 0113).
- Every component of `process/materials.yaml` is an Aspen component, including one in no feed.
  A feed value that is `calculated` (a boundary stream `propagate` filled) is not written: the
  input file keeps its drafted value, and the mapping's header lists it under `# not written`.

Components take their alias from the formula of their CAS number (the `props` extra). For
isomers whose formula Aspen gives to another compound, a table of aliases seen on V14 is used:
for example, ethylbenzene is `C8H10-4`, cumene `C9H12-2` and propylene `C3H6-2`, and the bare
formula `C12H18` is 1,3,5-triethylbenzene. The table also covers the oxygenates the library's
plants use (ethanol `C2H6O-2`, ethylene oxide `C2H4O-2`, 2-ethylhexanol `C8H18O-3`: the bare
`C8H18O` is a 380 K ether) and sodium hydroxide (`NAOH`, not its Hill formula `HNaO`). Any other
formula alias of two or more carbons gets a review warning that gives the component's normal
boiling point from `materials.yaml`: compare it with what Aspen finds. Give
`--alias <component>=<ALIAS>` for any other isomer. The skills `aspen-plus-input-language` and `aspen-plus-com-tree` hold the keyword table
and the COM-tree notes.

## Cross-checking the plant in Aspen Plus

A plant whose values come from DWSIM can keep an Aspen Plus model next to it as a cross-check
([ADR 0110](../adr/0110-cross-checking-a-case-in-a-second-simulator.md)). The Aspen model then
fills no plant value. It is solved in a copy of the plant and compared with the plant's values:

1. Draft the model (above), save it as `process/aspen/<plant>.bkp`, and remove the user and
   machine names Aspen writes into the `.bkp` (its `RUN-STATUS` and `USER` records).
2. Write `process/simulation.aspen-plus.yaml`: `kind: simulation`, `simulator: aspen-plus` and
   the drafted `aspen:` section, with the same `exclude:` list as the plant's
   `simulation.yaml`. In the copy, every `calculated` value of the case is cleared, so the
   drafted outputs may fill any value the case does not author. The streams leaving an
   excluded step (boundary feeds `propagate` filled) keep theirs.
3. Record and commit:

```console
$ cheme process crosscheck aspen-plus --record --case design
process/simulation.aspen-plus.yaml: case design solved in a copy of the plant (52 calculated value(s) cleared there)
process/simulation-run.aspen-plus.json: case design, 150 value(s) compared
  temperature: 8 compared, largest difference +1.71 K (S8)
  duty: 9 compared, largest difference -10.7 % (Q7), 2 beyond the listing threshold
```

`process/simulation-run.aspen-plus.json` keeps every compared value with the plant's value and
its provenance. `process/simulation-run.aspen-plus.md` shows them as tables. `cheme process
crosscheck aspen-plus --check` runs nothing, so it also works without Aspen. It warns when the
record is missing or was made from other inputs, and lists values beyond 5 %, 5 K or 0.01 in a
fraction as info, and a fraction of at least 0.001 that differs by more than 25 % of the
plant's. The label is free: `process/simulation.dwsim.yaml` with `crosscheck dwsim`
cross-checks an Aspen plant in DWSIM the same way.

| Rule | Level | Meaning |
|---|---|---|
| `cheme.process-crosscheck-identity` | error | a model file names this user or machine; remove them first |
| `cheme.process-crosscheck-no-plant-run` | error | no `simulate --fill` run of the case to compare with |
| `cheme.process-crosscheck-missing-record` | warning | the case has no cross-check record |
| `cheme.process-crosscheck-stale` | warning | the second file, a model file or the plant run changed since |
| `cheme.process-crosscheck-not-converged` | warning | the second simulator did not converge |
| `cheme.process-crosscheck-deviation` | info | a value differs beyond the listing threshold |

A listed difference is an open question, whichever simulator is primary
([ADR 0113](../adr/0113-the-primary-simulator-and-settling-cross-check-differences.md)). On a
unit sized or costed from the value, the plant records it in `DESIGN.md` as property data,
model choice or convention. Property data is settled with measured data, fitted into the
primary model, and until then Aspen's result is the working reference. A model choice is
settled with the better model. Equipment sized from an open difference uses the more
demanding of the two results. Aspen may become a plant's primary simulator once an engineer
has reviewed its model, and the plant states that rerunning it then needs a licence.

Where no DWSIM package qualifies for the plant (electrolytes, solids, melts, polymers), Aspen
is the primary simulator from the start and there is no cross-check
([ADR 0122](../adr/0122-aspen-plus-as-primary-model-where-no-dwsim-package-qualifies.md)). The
plant is checked with hand balances, Aspen's own diagnostics and its sourced data instead.

## Aspen Dynamics (later release)

`simulator: aspen-dynamics` will take a pressure-driven `.dynf` that the engineer has
initialised and reviewed. Each dynamic scenario is a flowsheet case:

```yaml
simulator: aspen-dynamics
aspen:
  release: V14
  model: hda-1 Aspen Dynamics
  input: process/aspen/hda-1.dynf
  files: [process/aspen/hda-1.dynf]
  dynamics:
    time_unit: h                         # must equal the model's own time unit
    record:
      - {path: Streams("S12").T, unit: C, reference: {kind: stream, id: S12, quantity: temperature}}
      - {path: Blocks("V101").Level, unit: m, reference: {kind: instrument, id: LIC-202}}
    cases:
      turndown:                          # a case of flowsheet.yaml
        run: dynamic                     # or steady-state
        end_time: 4
        interval: 0.01
        timeout_s: 1800                  # optional; at most 3600
        events:
          - at: 0.5
            path: Blocks("FIC103").SP    # must be a Fixed variable
            unit: kg/hr
            from: {case: turndown, stream: S1, quantity: flow}
```

hda-1 has only the `design` case today; `turndown` illustrates a second case.

1. The worker writes the `writes:` entries, then runs `Initialization`.
2. It runs the case's run mode to `end_time`. At each event it writes a `before` row, sets the
   value and writes an `after` row.
3. It samples every recorded variable from its `History`.

Write and event targets must be Fixed variables. Core converts every column into the
flowsheet's units, then writes and hashes the `cheme/trajectory/v1` CSV. The last row is the
final snapshot that is published to the case's stream state.

## Evidence and findings

Each run's evidence folder holds:

- `cheme-inputs.json`: the hashes of the model files;
- `aspen-reads.json`: the values read back, published and compared;
- `aspen-session.json`, which records:
  - the release, server file version and build, ProgID and CLSID;
  - the Windows and Aspen languages;
  - whether a licence was obtained;
  - the identities of Aspen's processes and how the session ended.

No Aspen property method is benchmarked by core. Every run therefore reports
`cheme.process-sim-method-unbenchmarked` (info), and `cheme project maturity` reports the
predictive property requirements as `unsupported`, naming Aspen's method.

| Rule id | When |
| --- | --- |
| `cheme.aspen-mapping-invalid` | A path, component, stream, case or instrument in `aspen:` does not resolve. A path kind is not yet verified. The model's component list differs. A flowsheeting option writes a mapped path. An output reads from a deactivated block. |
| `cheme.aspen-mapping-target-protected` | An output would overwrite a given, assumed or other producer's value. The finding names the cells. |
| `cheme.aspen-unit-unknown` | An Aspen unit is not in the alias table, or a pressure unit is gauge. |
| `cheme.aspen-session` | The ProgID or release is wrong or missing, Aspen processes cannot be attributed, or a process leaked. |
| `cheme.aspen-licence-unavailable` | No licence could be checked out (once the live checks pin its COM error; until then such a failure is `cheme.aspen-session`). |
| `cheme.aspen-unit-mismatch` | A node reports a unit other than the declared one. |
| `cheme.aspen-write-adjusted` | A guard differs, a written value was changed (before or during the run), or the used value differs. |
| `cheme.aspen-output-missing` | A mapped output has no value. Nothing is published. |
| `cheme.aspen-not-converged` | A status code is unknown or failed, a convergence block reached its limit or its count cannot be read, or the run passed its time limit. Nothing is published. |
| `cheme.aspen-block-warning` | A block finished with warnings (its message text is attached), or a block is deactivated. |
| `cheme.aspen-deviation` | A compare entry is outside its tolerance. |
| `cheme.aspen-binary-parameters-missing` | The property method is NRTL or UNIQUAC (or a variant) and the model's input gives none of its binary parameters. A COM run does not retrieve them from the databank, so the liquid was ideal (ADR 0120). Nothing is published. |

Execution failures, such as a timeout (`timed-out`), a missing Python or a worker crash, remain
`cheme.process-worker`.

## Running the live tests

CI runs everything against a fake COM tree. On a licensed Windows machine with Aspen Plus V14,
close every Aspen window and run:

```bat
set CHEME_ASPEN_TESTS=1
set CHEME_ASPEN_PYTHON=C:\aspen-env\Scripts\python.exe
uv run pytest tests/test_process_aspen_live.py -p no:xdist
```

The tests copy AspenTech's shipped examples (`testprob.bkp` and the cumene example) into a
temporary plant and check:

- a clean `cheme process simulate --fill`;
- a tear loop capped at two iterations, which fails as `cheme.aspen-not-converged`;
- a write that a design spec overrides, which fails as `cheme.aspen-write-adjusted`;
- a timeout that kills only the run's own Aspen processes, after which the licence returns.

They take about four minutes. Do not commit AspenTech's example files or captures of them;
core's fake stays synthetic.
