# Aspen Plus simulation backend

`cheme process simulate` solves a flowsheet in DWSIM by default. A flowsheet can also be solved
in **Aspen Plus** through its COM automation interface (ADR 0080). Aspen Plus is Windows
software licensed per machine, so the backend runs it out of process on the machine that holds
the licence: cheme-as-code never imports `win32com`, and there is no Docker image (the IDAES
pattern of ADR 0039). All backends take the same simulator model and write results through the
same `--fill`/`--check` path, run record and provenance.

## Choosing the backend

The backend is a field of `process/simulation.yaml`, not a command-line option, because it is
an input of every simulated value (its fingerprint) and of the run record:

```yaml
schema: cheme/simulation/v1
kind: simulation
simulator: aspen            # dwsim (the default), idaes or aspen
property_package: PENG-ROB
components:                 # optional: Aspen databank ids (else the CAS number is used)
  N2: N2
  O2: O2
specs:
  K1101:
    outlet_pressure: {value: 6.02, provenance: assumed, source: D-079}
    efficiency: {value: 0.82, provenance: assumed, source: isentropic per stage}
    stages: 3
    outlet_temperature: {value: 40, provenance: assumed, source: DESIGN.md 3}
```

Switching `simulator` changes the model's fingerprint, so values filled by the other backend
become `cheme.process-sim-stale` until `--fill` runs again.

## Installing the backend

cheme-as-code never imports `win32com`. The worker
(`src/chemeascode/integrations/aspen_worker.py`) runs in a separate Windows Python that has
pywin32, on a machine with Aspen Plus V14 installed and licensed:

```sh
pip install pywin32
set CHEME_ASPEN_PYTHON=D:\path\to\python.exe     # the Python with pywin32
cheme process simulate --fill
```

`CHEME_ASPEN_COMMAND` takes a full command instead (a remote Windows host), which must run a
copy of the worker with the request on its stdin. Without either variable the run stops with
`cheme.process-sim-unavailable`. The worker was written against Aspen Plus V14's COM interface
(`Apwn.Document.40.0`), with the node paths ai2aspen verified on the live install; paths beyond
those are marked UNVERIFIED in the worker and settle on the live install.

## What the backend runs

The scope the live install verified: heater and cooler (through a drain flash when a
condensate outlet is attached), valve, mixer, splitter, flash, multi-stream exchanger (one
HEATER per stream, the free stream's duty re-run until the balance closes), the tear
streams (Aspen's own convergence closes the loops), and the machines - pump, compressor and
expander as COMPR/PUMP with `OPT_SPEC='PRES'` (the outlet spec kind the GUI sets; without
it the block fails the input check), `TYPE='ISENTROPIC'` (for turbines too, beside
`MODEL_TYPE='TURBINE'`), the isentropic efficiency as a fraction (SEFF), and the power read
from `BRAKE_POWER` in **Watt** (the SI unit set; there is no WCALC/BHPW on the V14 tree). A machine chain
(heater -> splitter -> compressor -> turbine) converges with sane temperatures and powers.

Refused at translation until their required form writes are settled on the live install
(`cheme.process-sim-backend-unsupported`, error, naming the step): the equilibrium, Gibbs and
kinetic reactors (their Aspen reaction forms are not built yet). The conversion reactor runs:
its stoichiometry goes into the RStoic cells — reactants in `COEF`, products in `COEF1`, each
coefficient at `<reaction>\<component>\MIXED` — with the reaction row inserted once (the two
tables share that dimension) and its spec pair `TP` (a temperature) or `PD` (a pressure and a
zero duty, which is adiabatic). The rigorous
column (RADFRAC) solves end to end: it writes NSTAGE, FEED_STAGE per feed, PRES1/PRES2, the
condenser model, a D:F or product spec and a BASIS_RR estimate. Two fields decide whether it
runs at all: `CONDENSER` must be written even for a total condenser (a fresh block leaves it
blank, which is an *incomplete* input: status 2105410, the block never runs), and a feed below
its stage's pressure leaves the block unsolved with
`BLKMSG = 'FEED PRESSURE IS LOWER THAN STAGE PRESSURE'` — the worker raises such a feed to the
column's highest stage pressure and reports the change. The heat exchanger and the component
separator are live-verified too: HEATX takes its specification through `SPEC`
(`T-HOT`/`T-COLD`/`DUTY`), a display-only `SPECUN` and `VALUE` — a temperature in the unit
set's unit (**K** under SI; 140 written for 413 K is refused as an invalid cold-stream spec)
and a duty in the Aspen base unit kcal/hr, which ignores the unit set — and the hotter inlet
has to reach `H(IN)` — the model does not carry the sides, so the worker orders
the two feeds by their temperature and says so when one is an intermediate stream. SEP's
table is `Input\FRACS\<stream>\MIXED\<component>`, per product stream and Aspen component
name. The kinds it builds, all live-verified:

| Kind | Aspen block | Notes |
| --- | --- | --- |
| heater, cooler | HEATER | outlet temperature or duty; the outlet pressure is the inlet's less the drop (a guess the run corrects); a condensate outlet becomes a drain flash (FLASH2) after the block |
| valve | VALVE | outlet pressure (P_OUT) or drop (P_DROP) |
| mixer | MIXER | several inlets attach to the first inlet port; MTYPE is written so the block's form is instantiated |
| splitter | FSPLIT | the fractions of every product but the last (the last takes the remainder) |
| splitter | FSPLIT | fractions from the step's `split:` |
| flash | FLASH2 | temperature, pressure, adiabatic; several inlets via an inlet mixer |
| heat_exchanger | HEATX | `SPEC` + `VALUE` (temperature K under SI, duty kcal/hr base unit, `SPECUN` display only); the hotter feed to `H(IN)`, pressure drops as `PRES_HOT`/`PRES_COLD` |
| multi_stream_exchanger | HEATER per stream | the free stream's duty re-runs until the exchanger's energy balance closes |
| shortcut_column | DSTWU | `PTOP`/`PBOT`, `LIGHTKEY`/`HEAVYKEY` (Aspen component names), `RECOVL`/`RECOVH` (both distillate side), `RR` with `OPT_NTRR` naming which of RR/NSTAGE is the input, and `COND` (a fresh block is a reboiled stripper) |
| distillation_column | RADFRAC | stages, feed stages, condenser/reboiler pressures, condenser model |
| component_separator | SEP | `FRACS\<stream>\MIXED\<component>`, per product stream and Aspen name; the outlets take the inlet's conditions (no duty) |
| conversion reactor | RSTOIC | conversion reactions; adiabatic (`PD`, duty 0) or isothermal (`TP`); the reactants' `COEF` and products' `COEF1` cells at `<reaction>\<component>\MIXED` |
| equilibrium, Gibbs reactor | REQUIL / RGIBBS | needs an Aspen reaction form, which the worker does not build yet — the run fails the input check honestly (a message names the reaction) |
| recycle | tear streams | the declared tear streams' guesses are written as estimates; Aspen's own convergence closes the loops |

Not supported yet (use `simulator: dwsim`): the kinetic reactor as a native RPLUG — a kinetic reaction cannot be built over COM (its structure is GUI-created; see [aspen-rplug-comparison.md](aspen-rplug-comparison.md)); interaction parameters are still not written. The equilibrium reactor (REQUIL) runs block-local for vapour reactions, RGIBBS runs, and stream enthalpies are read with the energy closure evaluated. `--save x.bkp` works (SaveAs on
the live install).

## Property methods and what they claim

| `property_package` | Aspen method | methods.yml method |
| --- | --- | --- |
| `PENG-ROB` | Peng-Robinson | `PR` |
| `RK-SOAVE` | Redlich-Kwong-Soave | `SRK` |
| `NRTL` | NRTL | `NRTL` |
| `UNIQUAC` | UNIQUAC | `UNIQUAC` |
| `IDEAL` | ideal gas and Raoult's law | `IDEAL` |

**No Aspen method is benchmarked by cheme-as-code** (ADR 0014): translation always reports
`cheme.process-sim-method-unbenchmarked` (info), `methods.yml` claims no application range for
the Aspen route, and simulated values are not predictive. A recorded `method_selection` is
compared by method (`PR`, `SRK`, `NRTL`) as for DWSIM. Agreement with a DWSIM run of the same
flowsheet is a consistency check, not a validation.

## Components

`process/simulation.yaml`'s `components:` map names a compound's Aspen databank id. It is
optional: without an entry
the model uses the compound's **CAS number**, which Aspen resolves, when it fits the table's
label — the id must be shorter than 9 characters (water's 9-character CAS falls back to the
route's id, `H2O`). A mapped name longer than 8 characters is not usable either
("1-tetradecene", a DWSIM surrogate) and falls back to the CAS. An id Aspen cannot resolve is
accepted with a blank ANAME and then refuses the whole flowsheet, so every blank one is
reported. The property package is named by the route ("Peng-Robinson (PR)") and resolved to
Aspen's method name (PENG-ROB) by methods.yml id. An Aspen model's compounds also carry the
materials.yaml molar masses (`mw`):
the worker writes the feeds in kmol/s (the SI unit set's molar flow) from the model's mass
flow, mole fractions and them (Aspen takes molar flows, the model is in mass flow).

## Units

The worker writes the global unit set (`\Data\Setup\Global\Input\INSET`) **SI** into
every fresh document and converts against the units that set actually carries, read from each
node's `UnitString` on the live install (2026-11-16): temperature **K**, pressure **N/sqm**
(Pa), mass flow kg/sec, molar flow kmol/sec, duty and power **Watt**. The model is already in
K/Pa/kg-s/kW, so temperatures and pressures are written and read as they are; only the molar
flows convert (kmol/h in the specs to kmol/sec) and the duties (W to kW).

The unit set must not be assumed. The same install read back:

| `INSET` | TEMP | PRES | molar flow | note |
| --- | --- | --- | --- | --- |
| `ENG` | degF | psia | lbmol/hr | a fresh document's default |
| `MET` | **K** | atm | kmol/hr | not degC, as an earlier probe concluded |
| `METCBAR` | degF | psia | lbmol/hr | a modified set on this install |
| `SI` | K | N/sqm | kmol/sec | what the worker writes |
| `METC`, `METBAR` | — | — | — | setting them hangs the document |

Two writes stay outside the unit set: HEATX's `VALUE` (its temperature follows the set — K
under SI — while its duty is the Aspen base unit kcal/hr) and the reaction cells (fractions
and stoichiometric coefficients).

## Flowsheet layout

Aspen's flowsheet (PFD) coordinates are not reachable from COM: every block's and stream's
`COORD` reads null even in a document the GUI has laid out, and
`\Data\Flowsheet\Section\GLOBAL\Input` carries only `BLKTYPE`/`MDLTYPE`/`INPORT`/`OUTPORT`.
Blocks added over COM are placed by Aspen itself in a **cascading diagonal** — each new block
one step down and to the left, so the later ones fall outside the visible canvas and the streams
route around them in long loops. Nothing tidies that up. Measured 2026-11-17 on a connected
3-block probe (`E:\ai2aspen\layout_probe.bkp`, M1→H1→F1): the live build, a COM `SaveAs` plus
COM reopen, and a GUI launch (`aspenplus.exe /a`) render the *same* cascade frame for frame, and
a Ctrl+S inside the GUI changes the file (18,987 → 26,534 bytes) without changing the picture.
Aspen V14 exposes no auto-arrange command either: the `工艺流程` ribbon group offers only
对齐/重排流股/旋转/翻转 (all disabled with nothing selected) and the canvas context menu only
zoom/view entries.

An earlier note in this repository claimed that saving and reopening lays the flowsheet out;
that was wrong and is retracted — reopening reproduces the stored positions exactly. A
left-to-right row therefore means the blocks were placed by hand: `hda_gui2.bkp` has
M1/H1/R1/E1/F1 on one horizontal line, which no cascade produces, and the GUI is the only
writer of coordinates (no script saved that document; COM has no coordinate channel).

Applying a computed layout (the elk arrangement cheme uses for its own diagram) was measured
in the GUI (2026-11-17), and the three routes behave differently:

| route | result |
| --- | --- |
| Computer Use coordinate click/drag | **refused** — the transport cannot rasterise any window on this desktop (`getScreenshot` → `ELEMENT_UNAVAILABLE`, `get_app_state` → `has_image: false`), so `left_click`/`left_click_drag` fail with "no actionable frame" before any input is sent |
| Computer Use element index | works for ribbon, tabs and dialogs (e.g. the `主工艺流程` tab), but the PFD canvas is a single `custom PART_ScreenManager` with **no child elements**, so a block cannot be selected by index |
| OS input injection (DPI-aware) | **works** — dragging `R1` of `hda_gui2.bkp` from (991,523) to (991,660) moved the block and Aspen re-routed `S4`/`S5` on its own; arrow keys nudge a selected block (~1.4 px per press at 153 % zoom) |

The injection route only works with DPI-aware coordinates: the desktop is 1536×864 logical at
125 %, so a non-aware `SetCursorPos` lands ~25 % away from the pixel read off a 1920×1080
frame — the first attempts hit empty canvas and panned the view instead of grabbing the block.
The only source of a frame is screen capture (`gdigrab`), since neither COM nor Computer Use
exposes one, and block positions would have to be recognised in that frame. Given that Aspen
itself never arranges a COM-built flowsheet, that recognition work is the *only* way a computed
layout could reach the picture; it is not part of the backend, and the worker keeps building
documents without touching coordinates.

## Results and provenance

As with DWSIM, every simulated stream value gets provenance `calculated`, origin `simulated`,
the model fingerprint and the source

```text
cheme process simulate: Aspen Plus <version>, <property method>
```

and `process/simulation-run.json` records the run: `simulator: {name: aspen, version,
method}`, `iterations` is the number of engine runs of one solve (more than one when a
compressor train's stage pressures were corrected from the solved inlet, or a multi-stream
exchanger's free stream was re-balanced). A run that does not converge writes no stream value.
The conversion checks of a DWSIM run apply. The energy closure is computed: the worker reads
each stream's enthalpy from `VAP_ENTH`/`LIQ_ENTH` (J/kmol, formation included, weighted by
vapour fraction and divided by the mean molecular weight) rather than from the `HMX*` flags,
which only read 1, so the closure's reference is formation-inclusive and no `DHFORM` term is
subtracted (see `energy.py`, `REFERENCES[ASPEN]`). The HDA example closes to −0.0003 kW and
cumene-1 to −0.045 kW.

## Tests

`tests/test_process_simulate_aspen.py` checks the translation, the worker's pure helpers (the
molar-flow conversion and the expansions into Aspen blocks), the worker command and a fill from
a synthetic response without Aspen. With `CHEME_ASPEN_TESTS=1` and `CHEME_ASPEN_PYTHON` set it
also runs the HDA example on the live install.
