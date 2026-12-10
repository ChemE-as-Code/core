# Aspen: verify-live checklist

!!! warning "Not yet run"
    No item below has been run against Aspen. The Aspen Plus adapter is experimental: its
    constants are expectations, and CI tests it against a fake COM tree only.

This checklist mirrors the "Verify live" section of
[ADR 0097](../adr/0097-aspen-plus-and-aspen-dynamics-as-project-worker-adapters.md). It is for
the first session on a licensed Windows machine (Aspen Plus V14, then Aspen Dynamics V14).
Each provisional constant in `src/chemeascode/domains/process/simulation/aspen.py` and
`src/chemeascode/integrations/aspen_session.py` names the item that pins it.

- Items 1–22 gate the first pull request (Aspen Plus, `.bkp`). Items 23–28 gate Aspen
  Dynamics.
- Each row names the probe, the value expected today, and what the code does with either
  answer. Write the result in the "Observed" column on a licensed machine, then update the ADR
  and pin the constants in `aspen.py`.

## Setup

1. Point `CHEME_ASPEN_PYTHON` at a 64-bit Python 3.12 with pywin32. Start without a `gen_py`
   cache; item 1 then creates one with makepy for its second pass. The probes are run by hand
   from that Python; the session also writes the live tests (`tests/test_process_aspen_live.py`,
   run when `CHEME_ASPEN_TESTS=1`) and the `cheme/aspen-capture/v1` captures that replace the
   synthetic one in `tests/aspen_fake.py`.
2. Use only Aspen's own example files (`testprob.bkp` and a shipped recycle example). Never use
   a plant model. Captures stay local.
3. Record:
   - the Windows build and UI language;
   - Aspen's installed language pack and build;
   - the licence mode (local file, network server, tokens);
   - whether you are in an RDP or console session.
4. Process facts come from PowerShell:
   `Get-CimInstance Win32_Process -Filter "Name='AspenPlus.exe' or Name='apmain.exe'" | Select ProcessId, ParentProcessId, SessionId, CreationDate, CommandLine`.
   wmic no longer exists.

## Aspen Plus (first PR)

| # | Item | Probe | Expected | If different | Observed |
| --- | --- | --- | --- | --- | --- |
| 1 | ProgID and late binding | Look up `Apwn.Document.40.0` in HKCR, then its CLSID and `LocalServer32`. Then call `CoCreateInstanceEx(clsid, None, CLSCTX_LOCAL_SERVER, None, (IID_IDispatch,))` and wrap the result in `dynamic.Dispatch`. Check that no file appears under `win32com.__gen_path__`. Repeat after running makepy for the Aspen Plus type library, and check the dispatch is still a `CDispatch` (dynamic), not a generated class. | Registered; a new `AspenPlus.exe`; no `gen_py` used either time | Change `RELEASES` and the connect code | |
| 2 | Opening files | Open a `.bkp` with `InitFromArchive2`; try an `.apw` with `InitFromFile2` and `InitFromArchive2` | `.bkp`: yes. `.apw`: `InitFromFile2` | `.apw` stays out until known | |
| 3 | Processes | Run the CIM query before connecting, after connecting, after `Run2` and after `Quit`. Also try `CoGetServerPID` (through `ctypes` on `ole32`) on the dispatch's `IUnknown` | The server carries `-Embedding` and is in the worker's session. `apmain.exe` starts at `Run2`, with `AspenPlus.exe` as its parent. `CoGetServerPID` is unknown. `apwn.exe`: absent? | Change the attribution rule; prefer `CoGetServerPID` if it works. Until then the worker stops before opening the model unless exactly one new server is attributed. Pin `ASPEN_IMAGES` in `aspen_session.py` (the images a stale lock may name for a kill) | |
| 4 | Licence release after a kill | Note the licence mode, start a session, then `taskkill /PID <server> /T /F`. Retry a new session every 10 s for up to 10 min and note the first success | Local: at once. Network: after the server's timeout | The transport's post-kill wait and retry policy, and the hint text | |
| 5 | Licence checkout | Watch the licence manager (or the token count) while calling `CoCreateInstanceEx`, `InitFromArchive2` and `Run2`. Then repeat with the licence unreachable and record the HRESULT and the call that raises it | At `InitFromArchive2`? A stable HRESULT | Pin `LICENCE_HRESULTS` (empty until then: the failure is `cheme.aspen-session`) | |
| 6 | Dialogs | With `SuppressDialogs = 1`, open (a) a `.bkp` saved by an older release, which brings the upgrade prompt, and (b) a `.bkp` that names a missing user databank. Separately, write a value and call `Quit` without saving, then try `Close` first | No modal dialog; no save prompt on `Close`/`Quit` | Add a dialog finding with a hint, or a different close sequence | |
| 7 | Asynchronous run | `Run2(1)` returns before the solve ends; poll `IsRunning` at 0.5 s; call `Stop()` during a long solve; count any `RPC_E_CALL_REJECTED` (-2147418111) | Asynchronous; `Stop` works; no rejected calls | Register a message filter, or fall back to `Run2(0)` and the transport timeout alone | |
| 8 | Status codes | Read the status enumeration from the type library (`pythoncom.LoadRegTypeLib`, no makepy). Read `AttributeValue(12)` for clean blocks of several kinds, a block with warnings, a block fed nothing, an error block and an input-incomplete block | 1 is the exact clean code (assumed from #445's bit test); 8324 with results is a warning, 8324 without results (block fed nothing) an error; 2105410 is input incomplete; 16 is results incompatible | Pin `STATUS_CODES` (provisional until then) and the has-results test (a value in the block's `Output` folder other than `BLKMSG`) | |
| 9 | Tear loop at its cap | In a recycle example, lower the tear block's maximum iterations until the loop stops at the cap (#445: HDA at `WEG_MAXIT` 200). Read every unit block's code, then find a signal that is not text: the convergence block's `TOT_ITER` against its limit (`MAXIT`, or the method's global default: `WEG_MAXIT` and the Broyden, Newton and secant keyword names under the convergence options, to be recorded), whether its code differs from a converged block's, and whether `$OLVER01` can be listed under `\Data\Convergence` or a results summary | Unit blocks: 1. A user-defined block: `TOT_ITER == MAXIT`. `$OLVER01`: not reachable | Core finds a recycle from the flowsheet's topology and fails a run that shows no convergence block (already implemented). If `$OLVER01` and its counts can be read, pin the path in `TREE`; if a status code alone shows the cap, set `STATUS_ONLY_CONVERGENCE` | |
| 10 | `PER_ERROR` | Read it after a clean solve and after a failed one | 1 on the clean `testprob.bkp` | Diagnostics only either way | |
| 11 | Output paths and units | Under SI, read `UnitString` of `RES_TEMP`, `RES_PRES`, `RES_MASSFLOW`, `RES_MOLEFLOW`, `MOLEFRAC\MIXED\<c>`, `MASSFRAC\MIXED\<c>`, Heater `QCALC`, Pump and Compr `BRAKE_POWER`, RadFrac `REB_DUTY` and `COND_DUTY` | `K`, `N/sqm`, `kg/sec`, `kmol/sec`, no unit, no unit, `Watt` ×4 | Change the paths in the docs and in `PATH_KINDS` | |
| 12 | Unit-set swap and factors | For each item-11 node and each feed `TEMP`, `PRES` and `TOTFLOW`, switch the output unit set (SI, ENG, a custom set) and read `Value` and `UnitString`. Then dump `\Unit Table` (rows, units, conversion data) and compare the factors with `foundation.units` for every alias, including cal/sec, kcal/hr, Btu/hr, F, psia and lb/hr | `Value` and `UnitString` move together. The factors agree; Aspen's cal is probably the IT calorie | A kind that fails stays off `PATH_KINDS`. An alias whose factor disagrees stays out | |
| 13 | Writing in a unit | Read `AttributeValue(HAP_UNITROW)` of `\Data\Streams\<S>\Input\TEMP\MIXED`, find the `C` column in `\Unit Table\TEMPERATURE`, and call `SetValueAndUnit(30, col)` | Reads back as 303.15 with `UnitString` `K`, or as 30 with `C` | Change `unit_column` and the read-back | |
| 14 | HEATX `VALUE` | `SetValueAndUnit` on a HEATX `VALUE` in a non-base column, then read it back under two unit sets | #445: base units (degC, kcal/hr) whatever the unit set | Keep it off `PATH_KINDS` | |
| 15 | Overwritten and ignored writes | (a) Write `TEMP` on a feed specified by `P` and `VFRAC`, then compare the read-back with `RES_TEMP` after the run. (b) Write a value that a design spec varies, and re-read it after the run. (c) List the targets of design specs, Calculators, Transfers and sensitivity blocks from the tree | (a) The read-back is fine but `RES_TEMP` differs. (b) The value changed. (c) Listable under `\Data\Flowsheeting Options\...`? | If (c) works, set `TREE["flowsheeting_targets"]` (off until then); if it fails, rely on the re-read and the used check alone (already implemented) | |
| 16 | Feed nodes and components | Check that `TEMP\MIXED`, `PRES\MIXED`, `TOTFLOW\MIXED`, `FLOW\MIXED\<c>`, `FLOWBASE\MIXED` and `BASIS\MIXED` exist, with their tokens. Write fractions that sum to 1 for some components only, then read every component. List the component ids | Tokens `MASS`/`MOLE` and `MOLE-FRAC`/`MASS-FRAC`. Unwritten components keep their old values. The list is under `\Data\Components\Specifications\Input\TYPE` | Change `BASIS_TOKENS` (a composition write requires its `BASIS` guard), the `FLOWBASE` tokens, the component path and the used-node defaults | |
| 17 | Unset values | Read `Value` of an unset input and of an output of a block that did not run | `None` or an empty string | `cheme.aspen-output-missing` detection | |
| 18 | Re-execution | Open a converged `.bkp`, call `Run2` with unchanged inputs, and look for a signal that the blocks ran (an iteration count or a time stamp). Then call `Engine.Reinit` with each documented argument | No re-execution without `Reinit`? Find the argument for "all" | Set `KEEP_ESTIMATES_VERIFIED` (until then `keep_estimates: true` is refused) and `TREE["reinit"]` | |
| 19 | Side files | List the staging folder before and after open, run and `Quit`, and hash the staged `.bkp` | Side files such as `.his`, `_~`-prefixed or temporary folders; the `.bkp` unchanged | The post-run input check: report it, never fatal | |
| 20 | Language | Run the same model under four combinations: Windows UI en-US with Aspen English; Windows UI de-DE (or zh-CN) with Aspen English; and the reverse, if a language pack is available. Compare `BLKMSG`, `ROWSTAT`, the codes, the HRESULTs and the numbers | Text follows Aspen's language pack, not Windows; everything else is equal | Any difference outside text is a defect in the decision code | |
| 21 | RadFrac `CONDENSER` | Write and read back `TOTAL`, `PARTIAL-V`, `PARTIAL-V-L`, `PARTIAL-VL` and `NONE` | `TOTAL`, `PARTIAL-V` and `NONE` accepted; `PARTIAL-VL` rejected (#445); `PARTIAL-V-L` unknown | The tokens used in the `require` guard examples | |
| 22 | `ERRORS_BAD_CONTEXT` | The group's note names no call, only `com_error -2147352567` from source `AspenModeler`, "A string value was expected", which points at Aspen Dynamics. Through `dynamic.Dispatch`, read and write `Flowsheet.Blocks("<id>").<var>.Value` and assign `Simulation.RunMode`, with and without the run-time append. Repeat the Aspen Plus calls the worker uses | Aspen Plus calls do not need it; Dynamics calls may | Keep or drop `allow_bad_context()` | |

## Aspen Dynamics (before its PR)

| # | Item | Probe | Expected | If different | Observed |
| --- | --- | --- | --- | --- | --- |
| 23 | ProgID and server | Search HKCR for `AD Application` and versioned variants. Find the `LocalServer32` image. Run the item-3 CIM query | `AspenModeler.exe`; maybe a versioned ProgID | `RELEASES.dynamics_progid` and attribution | |
| 24 | Run control | Set `Simulation.RunMode` to `Initialization`, `Steady State` and `Dynamic`. Check that `EndTime` with `Run(True)` blocks. Find the properties for success and the current time | As stated | `dynamics_session` | |
| 25 | Variable specs | Read `Spec` of a feed flow and a controller SP. Write one Fixed and one Free variable before `Initialization`, then re-read both after it | Fixed keeps the written value; Free does not | The Fixed-only rule (designed) | |
| 26 | Time and history | Read the model's time unit and communication interval. Set `Record = True`, then read History's start, end, interval and capacity, and the value at a time. Find a variable's unit property | Hours; History holds the run; `Value` in base units (C, bar, kmol/hr) | The time-unit check, sampling and capacity limits | |
| 27 | Pause and resume | Run to `t`, write a Fixed variable, set a new `EndTime` and run on. Check for reinitialisation | Continuous; no reinitialisation | Events stay refused until this works | |
| 28 | Open and close | Call `OpenDocument` on a staged `.dynf` with its side files, then `CloseDocument(False)` | No prompt; the staged files are unchanged | The staging list and the close sequence | |

## When all rows are filled

1. Update the ADR's list with the observed values. A changed decision needs a new ADR or a
   superseding note.
2. Pin the constants in `aspen.py` (`RELEASES`, `UNIT_ALIASES`, `PATH_KINDS`, `STATUS_CODES`,
   `LICENCE_HRESULTS`, `TREE`, `BASIS_TOKENS`, `STATUS_ONLY_CONVERGENCE`,
   `KEEP_ESTIMATES_VERIFIED`) and `ASPEN_IMAGES` in `aspen_session.py`.
3. In [the Aspen guide](aspen.md), replace "expected" with "verified on V14 build ...", and
   remove the experimental banner once the live tests pass.
