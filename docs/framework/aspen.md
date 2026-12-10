# Aspen Plus and Aspen Dynamics (draft)

!!! warning "Draft: not implemented yet"
    This page describes the design of
    [ADR 0097](../adr/0097-aspen-plus-and-aspen-dynamics-as-project-worker-adapters.md), which is
    Proposed. `simulator: aspen-plus` and `simulator: aspen-dynamics` are still refused by
    `cheme process simulate`. Paths, ProgIDs and constants below are the expected values that
    the ADR's "Verify live" list will confirm on a licensed V14 machine.

cheme-as-code runs an Aspen Plus or Aspen Dynamics model that your engineers built and
reviewed. It does not build the Aspen flowsheet for you. You commit the model file, and
`process/simulation.yaml` declares:

- which cheme values are written into which Aspen variables;
- which Aspen results come back into `process/flowsheet.yaml`;
- which authored values are only compared;
- the unit of every one of them.

The run goes through the shared project-worker path
([ADR 0072](../adr/0072-shared-project-worker-execution-and-results.md)). It has the same
fingerprints, staleness, run record, evidence folder and `cheme/adapter-result/v2` outcome as
any other worker.

## Before you start: the licence

AspenTech's licence terms treat simulation files and databanks as Software, and performance
results as proprietary information. Check your licence before you commit a `.bkp`, `.apw` or
`.dynf` file, a solved archive or captured results to a repository others can read. Core ships
no Aspen file, databank or result, and its tests use synthetic captures only.

## Installing on Windows

Core never imports `win32com`. The Aspen worker (`src/chemeascode/integrations/aspen_worker.py`,
standard library and pywin32 only) runs in a separate Windows Python on the machine that holds
the licence:

```bat
py -3.12 -m venv C:\aspen-env
C:\aspen-env\Scripts\pip install pywin32
set CHEME_ASPEN_PYTHON=C:\aspen-env\Scripts\python.exe
cheme process simulate --fill
```

- Use a 64-bit Python 3.12 or later with a current pywin32.
- `CHEME_ASPEN_PYTHON` is the path of one executable. It is passed as one argument, never split
  and never run through a shell, so spaces and backslashes in the path are safe. There is no
  command-string variable. Without `CHEME_ASPEN_PYTHON` (or the generic `CHEME_WORKER_PYTHON`)
  the run stops with `cheme.process-worker`.
- One Aspen run at a time per machine: the transport holds a lock, so it can tell which Aspen
  processes belong to the run.
- On a timeout (`timeout_s`, at most 3600 s) the transport kills Aspen's own processes and then
  the worker. COM starts Aspen as a separate process, so killing the worker alone would leave
  Aspen running and holding the licence.

### pywin32 troubleshooting

The worker uses late binding (`DispatchEx`) and no `gen_py` cache, so you should not need any
of the steps below. They are the known pywin32 failure modes, from the group's notes.

- **`AttributeError: ... CLSIDToClassMap`** when another script uses `gencache` or
  `EnsureDispatch`: the `gen_py` cache is stale. Delete the `gen_py` folder in `%TEMP%`
  (`python -c "import win32com; print(win32com.__gen_path__)"` prints its path) and rerun.
- **Early binding wanted by another tool**: run makepy (`python -m win32com.client.makepy`)
  and select "Aspen Plus GUI ... Type Library" for your release. cheme's worker does not need
  this.
- **`pywintypes.com_error: (-2147352567, 'Exception occurred.' ...)`** from `AspenModeler`
  with "A string value was expected" while late binding to Aspen Dynamics: pywin32 does not
  treat `DISP_E_EXCEPTION` as a "bad context" error. The group's fix was to edit
  `win32com/client/dynamic.py`. Do not edit site-packages: cheme's worker appends the code to
  `win32com.client.dynamic.ERRORS_BAD_CONTEXT` at run time instead (Verify live item 19).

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
  timeout_s: 900
  components: {H2: H2, CH4: CH4, TOL: TOLUENE, BZ: BENZENE, BIPH: BIPHENYL}
  inputs:
    - path: \Data\Streams\S1\Input\TOTFLOW\MIXED
      unit: kg/hr
      basis: {path: \Data\Streams\S1\Input\FLOWBASE\MIXED, token: MASS}
      from: {stream: S1, quantity: flow}
    - path: \Data\Streams\S1\Input\FLOW\MIXED\{component}
      basis: {path: \Data\Streams\S1\Input\BASIS\MIXED, token: MOLE-FRAC}
      from: {stream: S1, quantity: composition}
  outputs:
    - {path: \Data\Streams\S12\Output\RES_TEMP, unit: K, to: {stream: S12, quantity: temperature}}
    - {path: \Data\Streams\S12\Output\RES_MASSFLOW, unit: kg/hr, to: {stream: S12, quantity: flow}}
    - {path: \Data\Streams\S12\Output\MOLEFRAC\MIXED\{component},
       to: {stream: S12, quantity: composition}}
    - {path: \Data\Blocks\E102\Output\QCALC, unit: kW, sign: -1, to: {stream: Q4, quantity: duty}}
  compare:
    - {path: \Data\Streams\S12\Output\RES_PRES, unit: kPa, against: {stream: S12, quantity: pressure},
       tolerance: {absolute: 1}}
```

- **`aspen:`** sits in `simulation.yaml`, not in a file of its own, so it is part of the
  fingerprint of every value it produces and is validated with line numbers. The full key list
  is in the ADR. The design appendix has a complete mapping for the HDA case.
- **Units are always explicit.** Every input, output and compare entry has an Aspen unit
  (Aspen's spelling: `kg/hr`, `N/sqm`, `Watt`, `C`). Core converts between it and the
  flowsheet's units through a fixed alias table. An Aspen unit missing from that table is
  refused at validation (`cheme.aspen-unit-unknown`). Only mole and mass fractions have no
  unit.
- **Inputs** write a value of the run's case (`from:`), or a literal with `provenance` and
  `source`, into the reviewed model. The worker writes each one in the declared unit and reads
  it back. If Aspen changed the value or the unit, the run is refused. A `basis:` node is only
  checked, never written: if the reviewed model's flow or composition basis is not the token
  you declared, the run is refused.
- **Outputs** declare the unit Aspen reports for the node (the model's unit set). The worker
  reads the value with the node's `UnitString`, and a different unit is
  `cheme.aspen-unit-mismatch`. Outputs are published only into cells that are not given,
  assumed or another producer's.
  Mapping into a protected cell is refused at validation
  (`cheme.aspen-mapping-target-protected`). If the flowsheet was last filled by DWSIM, clear
  DWSIM's calculated cells first (an open question of the ADR).
- **Compare** entries read an Aspen value and check it against an authored value (a design
  pressure, a reviewed specification) within a tolerance. They never publish. A miss is
  `cheme.aspen-deviation`.
- One entry can cover several streams: `streams: [S12, S14]` with `{stream}` in the path
  expands to one entry per stream. `{component}` expands to the Aspen component id of each
  entry in `components:`.
- `mappings:` (streams, units, instruments) renames Aspen ids that differ from cheme's, as for
  any project worker. `{stream}` expands to the Aspen id.

Convergence is decided from the status bits of every block and convergence block, never from
`PER_ERROR` alone and never from message text: messages come in the installed language. An
unconverged run is recorded in `process/simulation-attempts/` and publishes nothing.

## Aspen Dynamics

`simulator: aspen-dynamics` takes a pressure-driven `.dynf` that the engineer has initialised
and reviewed. Each dynamic scenario is a flowsheet case:

```yaml
simulator: aspen-dynamics
aspen:
  release: V14
  model: hda-1 Aspen Dynamics
  input: process/aspen/hda-1.dynf
  files: [process/aspen/hda-1.dynf]
  dynamics:
    time_unit: h
    record:
      - {path: Streams("S12").T, unit: C, reference: {kind: stream, id: S12, quantity: temperature}}
      - {path: Blocks("V101").Level, unit: m, reference: {kind: instrument, id: LIC-202}}
    cases:
      turndown:                          # a case of flowsheet.yaml
        run: dynamic                     # or steady-state
        end_time: 4
        interval: 0.01
        events:
          - at: 0.5
            path: Blocks("FIC103").SP
            unit: kg/hr
            from: {case: turndown, stream: S1, quantity: flow}
```

(hda-1 has only the `design` case today; `turndown` illustrates a second case.) Aspen
Dynamics reports values in its base units (`C`, `bar`, `kmol/hr` expected), so each recorded
variable and event declares its unit as well. Core converts only within a dimension: a mass
flow is never written to a molar variable (`cheme.aspen-mapping-invalid`).

The worker runs `Initialization`, then the case's run mode to `end_time`. It samples every
recorded variable from its `History` into a `cheme/trajectory/v1` CSV. At each event it
pauses, writes a `before` row, sets the value, writes an `after` row and resumes. The last row
is the final snapshot that is published to the case's stream state. Creating the `.dynf` from
the `.bkp` with Aspen's pressure-driven export is optional. Its output goes to evidence only,
until an engineer has reviewed it and committed it as the model.

## Evidence and findings

Each run's evidence folder holds the staged inputs and `aspen-session.json`. That file records:

- the release, server file version and build, ProgID and CLSID;
- the Windows UI language and user locale;
- the licence information the session exposes;
- the Aspen process ids and how the session ended;
- the model file hashes and the mapping hash.

The solved native file is archived only with `archive_solved: true`. No Aspen property method
is benchmarked by core, so every run also reports `cheme.process-sim-method-unbenchmarked`
(info).

| Rule id | When |
| --- | --- |
| `cheme.aspen-mapping-invalid` | a path, component, stream, case or instrument in `aspen:` does not resolve |
| `cheme.aspen-mapping-target-protected` | an output would overwrite a given, assumed or foreign-producer value |
| `cheme.aspen-unit-unknown` | an Aspen unit is not in the alias table |
| `cheme.aspen-session` | wrong or missing ProgID or release, locale facts, a leaked Aspen process |
| `cheme.aspen-licence-unavailable` | no licence could be checked out |
| `cheme.aspen-unit-mismatch` | a node's unit read back differs from the declared one |
| `cheme.aspen-input-adjusted` | Aspen changed a written value, or a basis node differs |
| `cheme.aspen-not-converged` | a block or convergence block did not converge (nothing published) |
| `cheme.aspen-block-warning` | a block converged with warnings (its message text attached) |
| `cheme.aspen-deviation` | a compare entry is outside its tolerance |
| `cheme.aspen-native-archived` | the solved file was archived (with the licence caution) |

Execution failures (timeouts, a missing Python, a worker crash) remain `cheme.process-worker`.

## Running the live tests

CI runs everything against a fake COM tree. On a licensed machine:

```bat
set CHEME_ASPEN_TESTS=1
set CHEME_ASPEN_PYTHON=C:\aspen-env\Scripts\python.exe
uv run pytest tests/test_process_aspen_live.py
```

The live tests open Aspen's own example file, write a `cheme/aspen-capture/v1` capture to a
temporary folder and compare it with the fake. Do not commit captures of a proprietary model.
