# 0080. Aspen Plus V14 as a Windows simulation backend, chosen in simulation.yaml

- **Status:** Proposed
- **Date:** 2026-11-14

## Context

`cheme process simulate` had two backends: DWSIM (the default, out of process per ADR 0014,
with its own tear iteration per ADR 0033) and IDAES (ADR 0039's optional second backend). The
simulator most chemical engineers run today, Aspen Plus, was not reachable: its COM automation
interface is Windows-only and licensed per machine, so it can be neither a base dependency nor
a Docker image. The AI-acceleration question is the same as IDAES's (core issue #12): an
agent-checked plant should be solvable in the simulator the engineers actually run, on the
machine that holds the licence, from the same declarative files. The COM patterns and node
paths come from two proven sources: ai2aspen (a local Aspen Plus V14 COM driver whose link,
flowsheet building and result nodes were verified on the live install, 2026-10-30 .. 11-11)
and the AspenPlus-MCP-Server project (MIT, Aspen Plus through COM with the same node-path
approach).

## Decision

- `process/simulation.yaml` chooses the backend: `simulator: dwsim` (the default), `simulator:
  idaes` or `simulator: aspen`. There is no command-line override: the simulator is an input
  of the result, like the property package. An Aspen model carries `simulator: aspen`, so its
  fingerprint differs from DWSIM's; DWSIM models keep their fingerprints.
- The Aspen worker runs out of process, like DWSIM's and IDAES's: `integrations/aspen.py`
  starts `integrations/aspen_worker.py` in the Windows Python that `CHEME_ASPEN_PYTHON` names
  (or the command in `CHEME_ASPEN_COMMAND`, e.g. a remote host) and exchanges JSON on
  stdin/stdout. The worker imports only the standard library and pywin32; cheme-as-code never
  imports `win32com` (`tests/test_boundaries.py` lists it as lazy-only). No extra is added to
  `pyproject.toml`, and there is no Docker image: Aspen Plus is Windows software licensed per
  machine, the worker runs where the licence is.
- The worker builds the flowsheet in a blank document through the COM tree (`InitNew()` after
  `Dispatch` and `SuppressDialogs` — the server refuses tree access before the document is
  initialised), with the node
  paths ai2aspen verified on V14 (the component table's `InsertRow`/`SetLabel`, the property
  method `GBASEOPSET`, `Elements.Add("name!TYPE")` blocks, port-attached streams, feeds at
  `TEMP/PRES/FLOW\MIXED`, `Engine.Reinit(4)` + `Run2(1)` + IsRunning polling, stream results
  `RES_TEMP`/`RES_PRES`/`RES_MASSFLOW`/`RES_MOLEFLOW`, block duties `QCALC`,
  `COND_DUTY`/`REB_DUTY`, the run-status `PER_ERROR` and the blocks'
  `AttributeValue(12)` success bits). Paths beyond those are marked UNVERIFIED in the worker
  and settle on the live install; a path the live install rejects is a message, not a silent
  zero.
- Both backends take the same simulator model (`simulation/translate.py`) and return results
  in the same shape (`streams`, `units`, `energies`, `converged`, `iterations`, `messages`),
  so the `--fill`/`--check` path, the conversion checks, the run record
  (`process/simulation-run.json`) and the provenance are shared: provenance `calculated`,
  origin `simulated`, source `cheme process simulate: Aspen Plus <version>, <property
  method>`, the model fingerprint. An Aspen model's compounds also carry the materials.yaml
  molar masses (`mw`), which the worker writes the feeds in kmol/h from (Aspen takes molar
  flows; only Aspen models carry `mw`, so a DWSIM model's fingerprint is unchanged).
- The worker's unit scope is what the live install verified: heater and cooler (HEATER, a
  condensate outlet through a drain flash), valve (VALVE, P_OUT/P_DROP), mixer (MIXER, whose
  form only runs once its MTYPE was written), splitter (FSPLIT, the fractions of every
  product but the last), flash (FLASH2, the vapour and liquid ports by role) and the
  multi-stream exchanger (one HEATER per stream, the free stream's duty re-run until the
  balance closes). A tear loop built from these converges on the live install with exact
  mass balances. Heat exchanger, shortcut and rigorous columns and the component separator
  are built but not live-verified end to end yet. The machines (pump, compressor, expander)
  and the reactors (conversion, equilibrium, Gibbs and the kinetic bed coupled through a
  conversion reactor) are refused at translation
  (`cheme.process-sim-backend-unsupported`, naming the step) until their required form
  writes are settled: the machine's model tag beyond what the tree writes, and RSTOIC's
  stoichiometry table, whose three dimensions multiply under the row inserts. Aspen's own
  convergence closes the tear streams; the model's guesses are not written, because a
  stream with a source takes no inputs and an estimate written as one made the whole run
  refuse at the input check.
- The property methods are Aspen's names (`PENG-ROB`, `RK-SOAVE`, `NRTL`, `UNIQUAC`, `IDEAL`),
  set through `GBASEOPSET`; every method of the route is unbenchmarked
  (`cheme.process-sim-method-unbenchmarked`, info; `methods.yml` claims nothing for the Aspen
  route), per ADR 0014: nothing is claimed until a benchmark exists. The components carry
  their Aspen databank ids in `simulation.yaml`'s `components:` map (the databank is not
  queryable by CAS over COM); the map is exactly what the field's schema description always
  said it was for.
- The energy closure is reported as unsupported for the Aspen backend: the worker does not
  read stream enthalpies yet, so the closure's basis is missing and the record's
  `energy.reference` states it (`energy.py` gains the `ASPEN` entries).
- Tests that need Aspen run only with `CHEME_ASPEN_TESTS=1` (and `CHEME_ASPEN_PYTHON`); the
  rest of `tests/test_process_simulate_aspen.py` runs offline (translation, the worker's pure
  helpers, the command, a fill from a synthetic response).

## Consequences

- Positive: a plant the engineers actually simulate can be solved in the simulator they hold
  the licence for, from the same declarative files, with the same provenance path — including
  the column and exchanger kinds IDAES does not build and the process library's flowsheets
  carry.
- Positive: the base package stays free of pywin32; `simulator: dwsim` files and Docker remain
  the reproducible, open-source default (this backend is opt-in per simulation.yaml).
- Negative: reproducibility: the results depend on the licensed binary and its databanks;
  `methods.yml` claims nothing, and the run record's version (from the COM registration)
  records what produced them. Two machines can disagree where DWSIM's pinned 9.0.5 agrees.
- Negative: the UNVERIFIED paths (a block's exact Input tags, a column's side-draw ports, the
  binary-interaction write, `SaveAs`) settle on the live install; until they do, a model the
  DWSIM backend solves may fail on the Aspen one, with a message naming what was refused.
- Limitations and follow-ups: equilibrium and Gibbs reactors (Aspen reaction forms),
  interaction parameters through the BIP form, stream enthalpies for the energy closure, the
  property-package benchmarks for an Aspen method, saturation feeds (VFRAC) if the node
  accepts them.

## Evidence

- `src/chemeascode/integrations/aspen.py`, `src/chemeascode/integrations/aspen_worker.py`,
  the `simulator` field in `src/chemeascode/domains/process/simulation/schema.py`,
  `backends.py` (`ASPEN`, `ASPEN_PACKAGES`, `ASPEN_UNITS`),
  `energy.py` (`REFERENCES`/`FORMATION_REFERENCES`'s `ASPEN` entries).
- `tests/test_process_simulate_aspen.py` (translation, helpers, command, synthetic fill; the
  live run with `CHEME_ASPEN_TESTS=1`), `tests/test_boundaries.py` (`win32com` lazy-only).
- `examples/process-hda-aspen`, [docs/framework/aspen.md](../framework/aspen.md).
- ADR 0014 (out-of-process workers, claims only where benchmarked), ADR 0007 (no MCP server;
  the COM patterns of the ai2aspen project and the AspenPlus-MCP-Server project are
  references, not an interface), ADR 0033 (tear iteration stays with the simulator that does
  it), ADR 0039 (the backend-as-a-field pattern this follows).

## Update 2026-11-15: the rigorous column solves end to end

A RadFrac column now runs on the live install and converges (12 stages, methanol/water,
`d_f` 0.5, reflux-ratio estimate 2.0: condenser 17 913 kW, reboiler 18 727 kW, top 62.77 °C,
bottoms 115.98 °C, distillate 0.609 kg/s at 72 mol% methanol, bottoms 0.391 kg/s at ~100 mol%
water). Two fixes were needed, both field-level:

- **`CONDENSER` must be written even for a total condenser.** A fresh RadFrac leaves it blank,
  which is an *incomplete* input (block status 2105410, `INPUT_INCOMPLETE`) — the block never
  runs, whatever stages, pressures and specs are set. The values are `TOTAL`, `PARTIAL-V`,
  `NONE`; `PARTIAL-VL` is rejected. For a partial or absent condenser the product phase
  (`PROD_PHASE`) must be `V`, and it must be written **after** the condenser (a phase write
  while the input is still underspecified is refused with `AE_UNDERSPEC`).
- **A feed below its stage's pressure does not converge.** The block reports
  `BLKMSG = 'FEED PRESSURE IS LOWER THAN STAGE PRESSURE.'` and its success bit stays clear
  while the results are computed anyway. The stage profile is not linear (PRES1 1.2 /
  PRES2 1.3 reaches 1.3 bar by stage 6 of 12), so the worker raises such a feed to the
  column's highest stage pressure and reports the change.

`PER_ERROR` is not an error count: the install's own `testprob.bkp` solves all six blocks
(success bits set, no `BLKMSG`) and still reports `PER_ERROR = 1`. Convergence is decided by
the blocks' status bits; `PER_ERROR` only corroborates a block that failed. A block's
`Output\BLKMSG` now travels in the messages, which is where the cause of an unsolved block is
readable.

The heat exchanger and the component separator are live-verified too:

- **HEATX** takes its specification through `SPEC` (`T-HOT`, `T-COLD`, `DUTY` — the tokens the
  install's own examples carry), a display-only `SPECUN`, and `VALUE` **in the Aspen base
  units**, not the block's unit set: a hot outlet written as 56.85 reads back as 56.85 degC,
  and a duty written as 34 121 draws 34 121 kcal/hr (~36 kW), not Btu/hr. The hotter inlet
  must reach `H(IN)`: the model deliberately does not say which side is hot (DWSIM finds it),
  so the worker orders the two feeds by their temperature and reports when one is an
  intermediate stream whose temperature the solve has not produced yet.
- **SEP**'s fraction table is `Input\FRACS\<stream>\MIXED\<component>` — per product stream
  and by the component's Aspen name, not one flat per-component column.

Both converge on the live install (a liquid/liquid exchanger to a specified hot outlet, the
same exchanger to a specified duty, and a 0.9/0.1 separator whose products match the feed's
molar split). The shortcut column (DSTWU) is live-verified as well, with its own tag names:
`PTOP`/`PBOT` for the pressures, `LIGHTKEY`/`HEAVYKEY` (the Aspen component names, not the
route's ids), `RECOVL`/`RECOVH` with both recoveries on the distillate side, and `RR` beside
`OPT_NTRR`, which names which of RR/NSTAGE the block solves for. A 12-stage-equivalent
methanol/water case returns convergent products at the specified 99 % recoveries, with
condenser and reboiler duties that balance.

The conversion reactor runs end to end (2026-11-16). An RSTOIC block carries its own
stoichiometry: `STOIC` rows with negative coefficients in `COEF` (reactants) and `STOIC1` rows
with positive ones in `COEF1` (products) — a component on both sides is refused ("组分不能既是
反应物又是反应的产物"), so the two tables are filled from the split map. The specification pair
is `TP` with an outlet temperature or `PD` with a pressure and a zero duty, which is adiabatic;
`TP` without `TEMP` is an incomplete input. Two table facts decided the write: `COEF` and
`COEF1` **share the reaction dimension** (inserting reaction *n* once makes the other table's
row appear too, and a second insert is refused with "此 ID 或 ID 组合已经指定过了" — which is
what multiplied a first draft's rows), and the coefficient belongs to the **cell**, addressed
`COEF\<reaction>\<component>\MIXED`; writing the entry node's `.Value` writes every cell of
that entry, so a three-component reaction ended with every component at the last coefficient.
The dimensions are `REACNO` x `STOIC-CID` on the table and `STOIC-CID` x `SUBSTREAM` on the
row (the row's `.Elements` carries `DimensionName`/`RowCount`/`Label`; the node itself does
not, and `Item(i)` returns nothing).

The first full flowsheet then exposed a second trap that had nothing to do with the reactor:
a component name Aspen cannot resolve is **accepted** into the table with a blank `ANAME`, and
the engine then refuses the whole flowsheet — every block "not solved", no `BLKMSG`, no run
status, and no connection persisted. The name is the formula or the chemical name as Aspen
resolves it: `C7H8` and `TOLUENE` resolve, the internal-looking `C7H8-1` does not (it is what
Aspen *shows*, not what it takes). The worker now reports every blank `ANAME`, and the HDA
example's `simulation.yaml` gives the resolving names. With that, the example solves end to
end — mixer, heater, RStoic, cooler, flash, splitter and the recycle — reporting the reactor's
extent (0.922 kmol/h at 75 % conversion) and a converged run record. `python -m pytest
tests/test_process_simulate_aspen.py -k live` with `CHEME_ASPEN_TESTS=1` reproduces it.

## Update 2026-11-16: migrating a process-library case

The library's own cases are written for DWSIM: none of the 35 with a `simulation.yaml` translates
to the Aspen backend as it stands. The scan separates three layers, and the first is now closed:

- **The property package's name.** A library file names it by the route's name
  ("Peng-Robinson (PR)"); Aspen runs PENG-ROB. The name is resolved by method id
  (`backends.aspen_package_for`, methods.yml's id), so the route's PR, RKS (the SRK entry's id
  is **RKS**, not SRK), NRTL and UNIQUAC resolve, and the Aspen name passes through. IDAES-only
  packages (PR78, CoolProp, IAPWS-IF97) have no Aspen equivalent and are still refused. With
  this, 5 of the 35 translate (asu-1, cumene-1, ethylbenzene-1, nitric-acid-1, styrene-1).
- **The component ids.** DWSIM needs none; Aspen resolves an id from its databank, and the
  table's label must be **shorter than 9 characters**. A CAS number fits (and is already in
  process/materials.yaml), so the Aspen model now defaults each compound's id to its CAS, then
  to the route's id where the CAS is 9 characters (water, "7732-18-5", falls to "H2O"); a
  simulation.yaml `components:` value still wins when it is at most 8 characters, and a longer
  one ("1-tetradecene", a DWSIM surrogate) falls back to the CAS. An id Aspen cannot resolve
  is accepted with a blank ANAME and then refuses the whole flowsheet, so every blank ANAME is
  reported.
- **The units and the model.** 12 of the 35 still need the equilibrium reactor; the rest carry
  unit kinds or content the backend does not build (absorbers, crystallizers, filters, dryers,
  solids, electrolytes) or specs the case leaves to DWSIM's defaults. `cumene-1` builds and
  runs on the live install and returns per-block diagnostics rather than a solution: pumps were
  written with a compressor's TYPE/SEFF (fixed: PUMP_TYPE and EFF), and the run then reports
  what the case itself must settle — R102 in mass imbalance (its surrogate components do not
  carry the reaction's atoms), a conversion Aspen clamps, and the zero feeds that follow.
  Migrating a case is therefore a per-case job on the model, not only on the backend.

## Update 2026-11-16 (second): the document's unit set, and a library case that nearly runs

Four backend faults surfaced once a real library case (cumene-1) was pushed through the whole
chain; all four are fixed, and each gave plainly wrong numbers before:

- **The document ran in ENG.** A fresh document defaults to the English unit set, where the
  same numbers the worker writes mean **psia and degF**: propylene fed at "20 bar" entered as
  20 psia and flashed to vapour, and every block solved at absurd conditions (the HDA example
  converged only because it was consistently absurd). The worker now switches the global unit
  set before entering anything — SI, not MET: MET turned out to be K/atm, and reading it as
  degC/bar is the fault the third update below documents.
- **The feed composition.** `_kmol_h` scaled the *mass* flow by the mole fraction and divided
  by the molar mass — right only for a mass fraction. A 0.96/0.04 benzene/propane feed went in
  as 0.93/0.07. The mean molar mass now turns the mass flow into the total molar flow.
- **A reaction's key component.** translate names it (`base`); the worker took the first
  reactant of the map, so the alkylation (keyed on propylene) converted benzene instead
  ("CONVERSION FRACTIONS ... MODIFIED").
- **The reactor's vapour outlet.** RStoic has one product stream; a conversion step with two
  left the block in mass imbalance. The model's "vapor" outlet is dropped for the Aspen route
  (it is empty by design) together with its inlet at the mixer.
- **A heat exchanger's sides.** The model does not say which side is hot; the flowsheet's own
  ports (`hot_in`/`cold_in`, `hot_out`/`cold_out`) do, and the model now carries them for both
  inlets and outlets. Without the outlet roles the exchanger crossed the reactor feed and
  effluent.
- **The recycles.** Aspen closes a loop from its tear iteration, but a tear stream that starts
  empty never fills ("ZERO FEED TO BLOCK"). The model's recycles are now declared in the
  convergence tear table and their guesses written (temperature, pressure, molar flows).

With those, cumene-1 gets through the whole chain on Aspen: the letdown and pumps, the
feed/effluent exchanger, both reactors and three of the four columns solve; the depropaniser
(C201) still reports `K-VALUE FOR KEY COMPONENT WAS ZERO`, which the probe did not settle
(its feed is a 4.2 MPa liquid let down to 1.5 MPa — the library model let DWSIM flash it
inside the column and has no valve, and adding one did not clear the message). The case also
needs its alkylation conversions to sum to **less** than one (0.88/0.115/0.005 make Aspen clamp
the last), and its benzene drum to sit above the bubble point of its 4 % propane (the library's
150 kPa feed is two-phase; DWSIM accepted it, a pump does not). Those are case edits, not
backend ones, and the library snapshot is left as it came.

## Update 2026-11-16 (third): the unit set read from the tree, and cumene-1 converges

The MET switch above was right in direction and wrong in detail: MET is **K/atm/kmol-hr**, not
degC/bar/kmol-hr, so every temperature the worker wrote (degC) entered 273 K too low and every
pressure entered ~1 % low. The values still looked plausible — that is why four earlier probes
"verified" MET — and the HDA example converged on a consistently shifted world.

- **The unit set is read, not assumed.** Each node carries a `UnitString`, and the live install
  reports ENG = degF/psia/lbmol-hr, MET = K/atm/kmol-hr, METCBAR = degF/psia/lbmol-hr (a
  modified set) and SI = K/N-sqm/kmol-sec, while setting METC or METBAR hangs the document. The
  worker now writes **SI** and converts to it: temperature K and pressure Pa pass through,
  the molar flows go to kmol/sec (`BASIS_D`/`BASIS_B` included), and the duties and powers are
  **Watt** (`QCALC`, `COND_DUTY`/`REB_DUTY`, `BRAKE_POWER` — verified: a 1 -> 5 bar benzene
  compressor reports 75 530 W). HEATX's `VALUE` keeps two exceptions: its temperature follows
  the set (K; 140 written for a 413 K cold outlet is refused as an invalid spec), its duty
  stays the Aspen base unit kcal/hr.
- **DSTWU's `K-VALUE FOR KEY COMPONENT WAS ZERO` had two causes, neither of them the reload.**
  A fresh DSTWU has `COND="NO"` — a reboiled stripper without a condenser — and a shortcut with
  no condenser has nowhere for the reflux ratio, so its top-stage K-value call returns zero. It
  must be written `COND="YES"` (or `"NO"` when the spec says `condenser: none`). The rest was
  the unit slip: the feed entered at 25 K. The save-and-reopen probe that appeared to fix the
  block ran under ENG — the reload and the unit set changed together, and the reload was the
  wrong half. The worker no longer saves and reopens before the first run.
- **A shortcut column needs its feed at the bubble point.** DSTWU derives the feed's thermal
  condition from the stream's enthalpy. cumene-1's depropaniser feed is the 4.2 MPa reactor-loop
  slipstream let down to 15.2 bar: 321 K, about 140 K subcooled, and the Underwood minimum
  reflux then computes **negative** ("MINIMUM REFLUX IS LESS THAN 0. RESET TO .1", block not
  solved). DWSIM's shortcut flashed the feed inside the column, i.e. at its bubble point. The
  library case now has a feed preheater (H102, 458 K, just under the 15.2 bar bubble point of
  ~462 K); DSTWU then reports a minimum reflux of 1.465 against DWSIM's 1.488 — the value the
  design's 1.3x rule (RR 1.94) was based on.
- **A cooler's duty keeps Aspen's sign.** `QCALC` is signed (positive added, a cooler's
  negative) while DWSIM's Cooler reports heat removed as a positive `DeltaQ`; the worker flipped
  the Aspen sign and the energy-direction check flagged every cooler.
- **A pressure guess stops at the first known block.** The inlet-chain walk now returns a
  block's own outlet pressure (a valve's, a pump's) instead of running back past it to the
  boundary feed: without it the new feed heater guessed the far side of the 42 -> 15.2 bar
  valve, vaporised its stream at 458 K and the column's minimum reflux jumped to 16.

With those, **cumene-1 converges end to end on the live install** (`converged: true`, no
messages): four columns (C201 11.5 stages, C202 16.3, C203 20.7, C204 24-stage RadFrac), both
reactors, the pumps, the letdown, the preheater and the two tear loops, with R101's conversions
at the library's 0.8799/0.115/0.005. The docs' history above is left as it stood; this section
is the correction of its MET claim.
