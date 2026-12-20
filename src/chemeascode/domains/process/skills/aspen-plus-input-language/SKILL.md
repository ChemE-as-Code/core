---
name: aspen-plus-input-language
description: Draft an Aspen Plus model as an input file (.inp) from the plant's flowsheet with cheme process aspen-input, check it with Aspen's batch engine, read the .his diagnostics, fix the draft and save the reviewed .bkp with its mapping. Use when a plant needs an Aspen Plus model and none exists yet, or when an .inp keyword, block form or batch-engine error needs explaining.
---

# Aspen Plus input language

## Purpose and when to use

`cheme process aspen-input` writes the case's translated model, the same model DWSIM gets, as
an Aspen Plus input file `process/aspen/<plant>.inp`. Next to it, it writes a drafted `aspen:`
section, `<plant>.mapping.yaml` (ADR 0109). The draft is a starting point. The model that runs
is the `.bkp` an engineer reviewed and committed (ADR 0097, skill `process-simulation`).

Use this skill to:

- draft a first Aspen model of a plant whose flowsheet already simulates in DWSIM;
- explain a keyword, a block form or a batch-engine error in an `.inp`;
- decide whether a refusal or a review note needs a change in the plant's YAML or in Aspen.

Building or editing blocks through COM is skill `aspen-plus-com-tree`.

## Required inputs and missing inputs

- A plant whose `process/simulation.yaml` and case translate: `cheme process simulate --check`
  lists what does not. The draft uses the same specs, feeds and recycle guesses.
- Filled stream values for the case (`cheme process simulate --fill`). The draft starts a
  shortcut column's key recoveries from the column products. Without them it starts from
  0.999 / 0.01 and warns.
- Component aliases. The draft takes the Hill formula from the CAS number in
  `process/materials.yaml` (needs the `props` extra). For isomers it knows, it takes the alias
  seen on V14 instead (`KNOWN_ALIASES`: ethylbenzene `C8H10-4`, cumene `C9H12-2`, propylene
  `C3H6-2`, ethanol `C2H6O-2`, ethylene oxide `C2H4O-2`, 2-ethylhexanol `C8H18O-3`, sodium
  hydroxide `NAOH`, and more). For any other isomer, give `--alias <component>=<ALIAS>`. Other
  formulas with two or more carbons get a review note with the component's normal boiling
  point, since the databank's alias for the formula may be another compound or none: the bare
  `C12H18` is 1,3,5-triethylbenzene, `C8H18O` a 380 K ether, and `C2H6O` finds nothing. Check
  the boiling point with a one-component flash at 101.325 kPa. A batch run
  shows the names Aspen found in the `.rep` file's COMPONENTS table.
- A supported release (`--release V14`, the only one verified). Another release is refused.
- Aspen Plus on Windows to check the draft. Without it, stop after the draft and say the model
  is unchecked.

## Workflow and tools

1. `cheme process aspen-input --case <case>`. Read every finding:
   - `cheme.aspen-input-unsupported` (error): nothing is written. Change the model (for
     example give a column a reflux ratio or flow spec instead of a mole fraction) or build
     that part in Aspen yourself after drafting the rest.
   - `cheme.aspen-input-review` (warning): the block is written, but Aspen's meaning differs.
     The same text is a `; REVIEW` line in the file's header. Check each in Aspen.
   - `cheme.aspen-input-renamed`: an id longer than 8 characters or with characters other
     than `A-Z0-9-` was renamed. The header lists the pairs, and the mapping uses Aspen's ids.
2. Check the input with the batch engine, in a folder of its own (it writes `.his`, `.sum`,
   `.scr` and work files next to the input). In a command window, run
   `"<Aspen Plus>\Engine\Xeq\aspsetup.bat"`, then `aspen <plant>.inp` in that folder.
   - Input errors are in `<plant>.his` with the line, before `SIMULATION CALCULATIONS BEGIN`.
   - The end of the `.his` counts terminal, severe and ordinary errors and warnings for input
     translation, flowsheet analysis and the simulation.
   - `.sum` and `.scr` contain the user and machine names: never commit them.
3. Fix the draft, not only the `.inp`: if the error comes from the plant's model, fix the YAML
   and draft again, so the next draft is right too.
4. Open the `.inp` in Aspen Plus (File > Open), run it, review blocks, specs, the property
   method and the results against the DWSIM values, and save as `process/aspen/<plant>.bkp`.
5. Merge `<plant>.mapping.yaml` into `process/simulation.yaml` as its `aspen:` section, with
   `simulator: aspen-plus` (that route takes no `property_package`, `specs`, `tear_streams` or
   `guesses`). Run `cheme validate`:
   - `cheme.aspen-mapping-target-protected` on a cell DWSIM or `propagate` filled: clear the
     cell when Aspen is to fill it, or drop the output.
   - Cells authored in the case are not mapped. The mapping file's header lists them.
6. Run `cheme process simulate` (skill `process-simulation`).

To keep the plant's values from another simulator (DWSIM) and use the Aspen model as a
**cross-check** instead (ADR 0110), skip steps 5 and 6:

- Save the model as `process/aspen/<plant>.bkp`. Without COM, the batch engine writes one:
  `aspen <plant>.inp /mmbackup` (input only; the worker runs it again anyway).
- Remove the user name from the `.bkp`: its header holds `USER "<name>"`. Replace the name with
  spaces inside the quotes, so the line keeps its length. A full `.bkp` saved by the GUI also
  holds the user and machine names in its `RUN-STATUS` record. `cheme process crosscheck`
  refuses a model file that still names this user or machine
  (`cheme.process-crosscheck-identity`).
- Write `process/simulation.aspen-plus.yaml`: `kind: simulation`, `simulator: aspen-plus` and
  the drafted `aspen:` section, and copy the `exclude:` list of `process/simulation.yaml`.
  The outputs may target calculated cells: the cross-check clears them in its copy of the
  plant, except on the streams leaving an excluded step (boundary feeds). The mapping does
  not write calculated feeds (`# not written`).
- `cheme process crosscheck aspen-plus --record --case <case>`, then commit the `.bkp`, the
  `.inp`, the YAML and `process/simulation-run.aspen-plus.json` and `.md`. CI runs `--check`.

### Block forms (V14, as observed)

| cheme unit | Aspen block and keywords |
|---|---|
| compressor | `COMPR`, `PARAM TYPE=ISENTROPIC PRES= \| DELP= SEFF= MEFF=` |
| compressor with coolers | `MCOMPR`, `PARAM NSTAGE= TYPE=ISENTROPIC PRES=`, `FEEDS s 1`, `PRODUCTS gas n / cond GLOBAL L`, `COMPR-SPECS k PRES= SEFF= MEFF=` (each stage's discharge, DWSIM's ratio with the coolers' drops), `COOLER-SPECS k TEMP= PDROP=`; power `WNET`, cooling `QNET` |
| expander | `COMPR` with `MODEL-TYPE=TURBINE`, `DELP=` the positive pressure drop |
| pump | `PUMP`, `PARAM PRES= \| DELP= EFF= DEFF=` |
| heater, cooler | `HEATER`, `TEMP= \| DUTY=` with `PRES=` (`0.` no drop, negative a drop); `FLASH2` with a condensate outlet |
| valve | `VALVE`, `P-OUT= \| P-DROP=` |
| mixer | `MIXER`, no `PARAM` |
| splitter | `FSPLIT`, `FRAC <stream> <fraction>` |
| flash | `FLASH2`, `TEMP PRES`, `PRES DUTY=0.` or `DUTY PRES` (not `TEMP` with `DUTY`); vapour outlet first |
| heat exchanger | two `HEATER` blocks `<id>-H` and `<id>-C` joined by heat stream `Q<id>` |
| shortcut column | `DSTWU`, `LIGHTKEY RECOVL HEAVYKEY RECOVH PTOP PBOT RR`, `RDV=1.` for a partial condenser; two `DESIGN-SPEC`s vary `RECOVL` and `RECOVH` |
| distillation column | `RADFRAC`, `PARAM NSTAGE=`, `COL-CONFIG CONDENSER=TOTAL \| PARTIAL-V-L \| NONE [REBOILER=NONE]`, `FEEDS s n ON-STAGE`, `PRODUCTS s 1 V / s 1 L / s N L / draw k L MASS-FLOW=`, `P-SPEC 1 p / N p`, `COL-SPECS MOLE-RR= MASS-D= MOLE-B= Q1= QN= MASS-RDV=`; duties `COND_DUTY`, `REB_DUTY` |
| multi-stream exchanger | `MHEATX` (block id at most 4 characters), `HOT-SIDE in out TEMP= PRES= / ...`, `COLD-SIDE ...`; the side without `TEMP` takes the balance |
| component separator | `SEP`, `FRAC STREAM= SUBSTREAM=MIXED COMPS= FRACS=` |
| conversion reactor | `RSTOIC`, `STOIC n MIXED c nu / ...`, `CONV n MIXED c f`; `TEMP` or `DUTY=0.`; with vapour and liquid outlets an adiabatic `FLASH2` `<id>-F` after it |
| equilibrium reactor | `REQUIL`, `PARAM NREAC=`, `STOIC n c nu * / ...`, `TAPP-SPEC`; two outlets (vapour, liquid) |
| Gibbs reactor | `RGIBBS`, `PARAM TEMP= \| DUTY=0. PRES=` |

### Pitfalls the draft already avoids

- **`HEATX` on V14:** a block on its second (cold) outlet stops the batch engine in flowsheet
  analysis without a message (status `aspinp`). Through COM it shows as "Unable to load
  simulation engine". The draft writes two heaters joined by a heat stream instead.
- **Databanks:** without `DATABANKS`, V14 searches only `APV140 ASPENPCD`, and the PR and NRTL
  binary parameters stay zero. The draft names `PURE40`, `AQUEOUS`, `SOLIDS`, `INORGANIC` and
  `NOASPENPCD`. For `NRTL` and `UNIQUAC` it adds `'APV140 VLE-IG'` (the ideal-vapour binary
  set; `VLE-HOC` for Hayden-O'Connell) to `DATABANKS` and `PROP-SOURCES`: without it V14 prints
  `NRTL BINARY PARAMETERS FOR ALL COMPONENT PAIRS ARE ZERO` (`GM05I.1`). `NOASPENPCD` in
  `PROP-SOURCES` is a severe error.
- **Activity-coefficient parameters must be in the input (ADR 0120):** the batch engine
  retrieves the VLE-IG pairs, but a COM run of the saved `.bkp` does not. It runs an ideal
  liquid without a message, and `simulate` refuses it (`cheme.aspen-binary-parameters-missing`).
  The draft writes `PROPERTY-REP PARAMS`, so the engine's `.rep` prints each
  `TABLE FOR NRTL SET = 1 ELEMENT = n` (1-6: a b c d e f, 7-8: TLOWER TUPPER; row i, column j).
  Copy every non-zero pair into the `.inp` before saving the `.bkp`:
  `PROP-DATA NRTL-1` / `IN-UNITS SI` / `PROP-LIST NRTL` / `BPVAL i j a b c d e f TLOWER TUPPER`,
  in both directions (`UNIQ` likewise). Check the temperature unit of the table first. Name any
  pair you leave ideal in `DESIGN.md`. Then remove `PROPERTY-REP PARAMS` or keep it; it only
  lengthens the report.
- **Feed basis:** `MOLE-FRAC` or `MASS-FRAC` after the `SUBSTREAM` line. The draft writes the
  case's basis, so the mapping's composition write (and its `BASIS` guard token) matches it.
- **The plant's kij:** `interaction_parameters` of `process/simulation.yaml` are written as
  `PROP-DATA PRKBV-1` (`RKSKBV` for `RK-SOAVE`), one `BPVAL a b kij 0. 0. 0. 1000.` per pair
  (KAIJ KBIJ KCIJ, then TLOWER and TUPPER in K under `IN-UNITS SI`). They replace Aspen's
  retrieved values for those pairs only. V14 ran it on asu-1 without a message.
- **Redundant tears:** Aspen refuses a tear that lies on no remaining cycle. The draft keeps
  only the tears a cycle still needs.
- **`RSTOIC` and `REQUIL` have no `DELT`:** an isothermal reactor is written at the case's
  inlet temperature, with a review note; several inlets at different temperatures are refused.
- **`MHEATX` ids:** V14 refuses a block id over four characters (`MHTCHK.1`). Aspen runs it as
  a heater per specified side and one for the free side, so a tear through a specified side is
  not needed.
- **Numbers:** at most 10 significant digits, always with a decimal point (`150000.`).
- **Ids:** blocks, streams and components take at most 8 characters, `A-Z`, `0-9` and `-`.

## Validation and failure handling

- An `.inp` with an input error makes the COM load fail with 2041 "Unable to open file" and no
  message. Run the batch engine to see the line.
- A run that ends without `SIMULATION CALCULATIONS COMPLETED` in the `.his` did not run.
  Status `3 - aspinp` after flowsheet analysis means the engine stopped in input processing.
- `DSTWU` "minimum reflux ratio ... is negative" and Winn or Underwood failures: the column
  runs far from its split, or Underwood does not hold for that key pair (many light gases). Check
  the case's column products, the keys and the recoveries. A result with that error is not a
  design value: report it.
- `DESIGN-SPEC` loops that report "manipulated parameter not changing" near a recovery of 1
  need a looser `TOL-SPEC` or a better start. Do not widen the limits beyond 0 and 1.
- Compare Aspen's results with the DWSIM-filled values before you commit the `.bkp`. Report a
  difference above a few percent, and do not tune the model to hide it.

## Outputs and provenance

- `process/aspen/<plant>.inp`: ASCII, LF. Its header names the translation fingerprint, the
  renamed ids and the review notes. It is a draft and can be committed as one, but it is never
  a run input.
- `process/aspen/<plant>.mapping.yaml`: the drafted `aspen:` section, plus header lines for
  the cells it leaves out because they are authored.
- The reviewed `process/aspen/<plant>.bkp`: committed with the study (ADR 0097). Results it
  produces carry the Aspen producer's provenance after `cheme process simulate`.
- Never commit batch-engine run files (`.his`, `.sum`, `.scr`, work folders), AspenTech's
  example or template files, or databank contents.

## Required human judgment

- Every `; REVIEW` line, the property method and its binary parameters, and the component
  aliases (isomers, pseudo-components).
- Whether Aspen's results replace the DWSIM values in the flowsheet (clearing cells is the
  engineer's decision), and how a difference between the two simulators is resolved.
- Replacing shortcut forms (`DSTWU`, `SEP`, two heaters) with rigorous ones (`RADFRAC`,
  `HEATX`) is a design step for the engineer, recorded in the plant's `DESIGN.md`.
- A reboiler heated by another column's condenser (`heat_integration`) is two independent
  `RADFRAC`s in the draft: compare their duties, or join them with a heat stream in Aspen.

## References

- ADR 0109 (drafted input files) and ADR 0097 (the reviewed, mapped model file).
- `docs/framework/aspen.md`, section "Drafting the model from the flowsheet".
- Skills `process-simulation`, `aspen-plus-com-tree`, `thermodynamic-model-selection`.
- AspenTech, *Aspen Plus Input Language Guide* (shipped with Aspen Plus): the authority for
  every keyword. This skill lists only what was observed on V14.
