# Changelog

## Unreleased

### Fixed

- `cheme process simulate --fill` no longer writes a composition of all zeros on an outlet
  without flow (cumene-1's S28 and S29), which `cheme validate` rejected as
  `cheme.process-composition-sum`. A stream whose simulated flow is 0 (at most 1e-12 kg/s), or
  whose fractions are not finite or sum to 0, gets its zero flow but no composition, and a
  composition already in the flowsheet stays (core#654).

### Added

- `cheme assess lca-import uslci --download` (or `--files DIR`) imports USLCI 1.2025-06.0 with its
  electricity library into the Brightway project of the study, where the profile
  `uslci-1.2025-06.0` finds its activities (core#660, ADR 0133). core reads the olca-schema 2
  JSON-LD and the library's matrices itself, without bw2io. It converts units and signs and
  applies the allocation the data specify, and it stops with a list when something does not
  resolve. The data stay on the user's machine.
- `chemeascode.api`, a stable Python API for applications that create and check plant
  repositories without the CLI (core#664, ADR 0132). `init_plant(path, name)` does what
  `cheme init` does, and `validate_plant(path)` returns the `Report` of `cheme validate` with
  the same findings, options and defaults (`generators=False` is `--skip-generators`). Where
  the CLI exits, it raises or returns a finding. The names, the two signatures and the fields
  `Report.findings`, `files`, `failed(level)` and `Finding.id`, `file`, `line`, `level`,
  `rule`, `message`, `hint`, `ids`, `accepted` and `format()` stay stable across minor
  versions, and `tests/test_api.py` pins them (docs/reference/python-api.md).
- `cheme chemistry thermoml` reads measured properties from local XML or the NIST ThermoML
  archive and exports YAML references with sources and uncertainties.
- `cheme chemistry ord-search -r ID=SMILES -p ID=SMILES` searches the Open Reaction Database and
  prints the matching records as candidate `searches`, `sources` and `observations` entries of
  `process/reaction-evidence.yaml` (network, extra `chemistry`, ADR 0127, core#647). It writes
  nothing, and its sources are `access: abstract`: read the publication a record names before its
  numbers support a model.
- `cheme chemistry solubility` screens BigSolDB 2.0 measurements and exports crystalliser
  inputs with one selected reference per solvent. Requires the `chemistry` extra.
- `cheme init` writes `lca/mapping-profiles/uslci-1.2025-06.0.yaml`, a provider profile that
  names USLCI 1.2025-06.0 activities for the utility kinds electricity (the US medium-voltage
  mix) and steam, both as proxies (core#649, ADR 0131). It holds names only, no USLCI data, and
  does nothing until a study selects it in `brightway.mapping_profiles`. docs/framework/lca.md
  ("USLCI") says how to get USLCI and what may be published on it: results with the citation
  and a person's `publication:` decision, never USLCI records. An existing plant copies the
  file from the project template.

### Changed

- pyDEXPI may be any 2.x release from 2.3.0 on (`pydexpi[yaml]>=2.3,<3`, was `==2.2.0`), so a
  project that pins pyDEXPI 2.3.0 or later installs core without overriding its pin (ADR 0133,
  core#663). `uv.lock` has 2.4.0; CI runs the suite on it and, in the new job `pydexpi-oldest`,
  on 2.3.0. 2.2.0, 2.3.0 and 2.4.0 format the reference and example sheets alike but for the
  version in pyDEXPI's `Generated with pyDEXPI` comment, which `cheme fmt` ignores: no sheet is
  reformatted. 2.4.0 draws some symbols with other stroke widths (a ball valve's 0.625,
  was 0.25), and its SVG strokes no longer carry `vector-effect="non-scaling-stroke"`: a
  line now scales with the drawing when a reader zooms, as on paper and in the PNG export,
  instead of staying a fraction of a pixel wide (a fix in pyDEXPI 2.4.0). Renders change, the
  sheets do not; the viewer's API fixture `diff-bfd.json` is regenerated. The snippet golden test compares without that version, the tests
  of a sheet that does not draw (diff, render, `cheme serve`) make the SVG export fail
  themselves, since 2.3.0 draws a group whose `Represents` points nowhere, and the emphasised
  stroke width is checked against pyDEXPI's own.
- The simulation fingerprint of user-defined compounds no longer depends on the platform: the
  fitted ideal-gas Cp coefficients are quantised to 1e-12 of their largest term and the fit's
  deviation is stated as "below 1e-9" when it is noise (ADR 0130, core#653). Plants with
  user-defined compounds get a new fingerprint and are re-recorded at the next library pin bump.
- The viewer uses three.js 0.188, whose ambient lights now also reflect on surfaces: the layout
  view's default look is slightly paler, and the realistic look brighter and less blue in the
  shade. three removed the ambient occlusion pass of the studio and realistic looks; the viewer
  keeps the last release of it in `viewer/src/vendor/three-gtao/`.

## 1.18.0 (2027-01-01)

Minor release, and the first one archived on Zenodo with a DOI.

### Changed

- The DWSIM worker solves a `distillation_column` with `condenser: none` at the stage count the
  plant specifies (core#576). It gave such a column one more stage on top. DWSIM's condenser
  object is now stage 1 of the specified count, with the feeds and side draws on their own
  stages, and the worker searches the liquid-to-vapour ratio at which its duty is zero; what
  remains is `top_residual_kW` as before. The results of every such column change (absorbers,
  strippers, LP columns of double-column ASUs). The model fingerprint does not, so no record
  goes stale: rerun a plant (`cheme process simulate --fill`, its cross-check) when it is next
  worked on, and record the corrected comparison in its `DESIGN.md`.
- `lca/inventory.csv` has a last column `allocation_share` (core#572): the functional unit's
  share of the burdens that a row's `quantity` carries, and 1 on a co-product's or credit's row,
  whose quantity is its whole amount. The physical amount per functional unit is
  `quantity / allocation_share`. Rerun `cheme assess lca --write`: every inventory gains the
  column.
- `ipcc2021` stays IPCC AR6 WGI as published, SF6 at 24300/18200; the October 2025 errata are
  not applied, and would come as a method of their own (ADR 0126, core#442).
- `cheme process aspen-input` drafts more of a plant (ADR 0112). Each new form was run on Aspen
  Plus V14:
  - a rigorous column becomes `RADFRAC`, with a total, partial or no condenser, without a
    reboiler, with side draws, and with reflux ratio, flow or duty specs;
  - a compressor with coolers becomes `MCOMPR`, with DWSIM's stage pressures and a condensate
    outlet;
  - a multi-stream exchanger becomes `MHEATX`;
  - a reactor with vapour and liquid outlets gets an adiabatic `FLASH2` after it;
  - an isothermal reactor is written at the case's inlet temperature;
  - isomers take aliases seen on V14 (ethylbenzene `C8H10-4`, cumene `C9H12-2` and others).

  Every component of `process/materials.yaml` is now an Aspen component, and a feed value that
  is `calculated` is not written: the input file keeps it. `cheme process crosscheck --record`
  keeps the calculated values of the streams that leave a step the simulation excludes
  (boundary feeds `propagate` filled), and clears the rest as before. A recycle that passes
  through an excluded step needs no convergence block, and a written composition is compared
  after Aspen's normalisation. MCOMPR's `WNET` and `QNET` are trusted read nodes. An
  `aspen-plus` simulation file accepts `exclude:`, and an outlet without flow reads back its
  flow only. An energy stream from an excluded step is cleared like any other result. The
  `aspen:` section takes `acyclic: true`, which the draft writes where its blocks leave the
  plant's loops without a cycle (exchangers drafted as heaters, MHEATX), so the worker asks for no convergence block.
- Pint is a base dependency (ADR 0111, core#92): every unit converts on every install, so a
  finding or gate result no longer depends on whether the `units` extra was installed. The
  `units` extra stays as an alias and adds nothing; `foundation.units` no longer raises
  `MissingExtra`.
- `cheme process propagate` carries a stream's temperature through a splitter (every outlet) and
  through a pipe, conveyor or filter (not coolers, heaters, exchangers, compressors, pumps,
  expanders or valves, which are isenthalpic), as `calculated`, so that an adiabatic mixer in a recycle loop gets its recycle's
  temperature where a step in the loop has a known one (ADR 0104 amended, core#399). A loop that
  would need iterating on temperature is not iterated: its mixer keeps
  `cheme.process-mixer-temperature`.
- `cheme assess lca --write`: a product that is a steam utility counted in kg (`category:
  utility`, `utility.kind: steam`) gets the carrier `{kind: steam, pressure, temperature, level}`
  from its streams' state, bar(a) and °C (ADR 0107, core#444), so a consumer is linked only
  inside its operating range; the product stays in kg. Without a pressure or temperature it gets
  none and the info `cheme.lca-carrier-steam`. The energy closure no longer counts a steam
  carrier on a kg exchange as a fuel without an LHV. A committed dataset with such a product
  fails `--check` until rewritten.
- `cheme process simulate`: a DWSIM reactor with one outlet passes its whole effluent, vapour
  and liquid, on that outlet (ADR 0106), so a flash drawn after it separates them; before, the
  liquid went to a hidden outlet and failed the run. With two outlets, as before, the vapour and the liquid.
- `cheme assess lca` prices exported steam at the Carnot factor of the mean temperature at which
  feed water is heated, evaporated and superheated to it (`Tm = Δh/Δs`, ADR 0105), not of its
  supply temperature, which overstated its exergy for allocation by 3 % (15 bar(a) saturated) to
  32 % (115 bar(a), 520 °C). The water properties are IAPWS-IF97 regions 1, 2 and 4 in pure
  Python (`domains/process/thermodynamics/water.py`, no optional dependency). The feed water is at
  the utility's `return_temperature`, else an ASSUMED 105 °C deaerator outlet, as the exchange's
  `properties.source` says. Steam without a pressure keeps the Carnot factor at its supply
  temperature, and the source says so. Heat and cold with a `return_temperature` take the
  log-mean of supply and return.
- `cheme serve` keeps each plant's layout answer in the user cache directory (`$CHEME_CACHE_DIR`,
  else e.g. `~/.cache/cheme-as-code`; ADR 0103), so after a restart the layout page opens at once
  while the plant's files and cheme-as-code are unchanged. Computing it loads each P&ID sheet once
  instead of twice. `cheme serve` also imports pyDEXPI in the background, so it starts listening
  seconds sooner: the overview and the layout answer at once, and the pages that need P&IDs wait
  for it (an import that fails is reported by those pages).

### Added

- `cheme process simulate --fill --refresh` rewrites the calculated values a successful solve
  returns even where their fingerprints match, e.g. after a DWSIM worker fix or a simulator
  upgrade (ADR 0123, core#601). Given and assumed values stay protected; a plain `--fill` still
  skips values whose inputs are unchanged.
- `process/simulation.yaml` takes an optional `timeout_s`, the seconds one DWSIM solve may take
  (ADR 0121, core#600). The default stays 900 s; a flowsheet with several tears can need more
  (p-xylene-1: about 30 min). The message of a run that is stopped names the setting, and
  changing it leaves the run record current.
- `control/mtp.yaml` takes `class_libraries:`, the CAEX libraries a manifest's class paths resolve
  against (an `alias` and a `path` each), written as `ExternalReference` in the position CAEX 3.0
  gives them. A manifest names the standard's classes by path and carries no copy of its class
  model, so it has to say where that model is; a library a manifest names and nobody has placed is
  reported as `cheme.mtp-classlib` and never invented, so a package only a reader taking the paths
  as text can resolve says so about itself (core#568). `cheme mtp propose` asks for it among the
  open points and `cheme mtp build` names what is unplaced.
- `simulator: project-worker` runs a plant's own dynamic model through the portable `worker:`
  block of ADR 0072, which had no registered backend until now (core#552, ADR 0116). The run is
  recorded in full — the model, its files and its options hashed, the outcome, the messages, the
  findings, the `cheme/trajectory/v1` manifest and the evidence folder — and it **publishes no
  stream value**: a dynamic model of one unit is not a steady flowsheet's case, and the step
  between them is a design decision rather than a unit conversion, so a worker that returns
  stream values is refused, naming them. `ProjectAdapter.publication` takes `none` for that.
  Such a run reaches no maturity level, and `cheme maturity` now says why on every `predictive`
  requirement it cannot meet, instead of reading as a run that failed. No `.fmu` is staged and no
  FMI runtime is imported: a plant whose model is an FMU drives it from its own module.
  `examples/process-project-worker` is a standard-library worker that shows the whole exchange.
- `cheme mtp` writes a Module Type Package (VDI/VDE/NAMUR 2658, IEC 63280) from the plant's own
  files (core#562, ADR 0117). A plant already holds what an MTP describes -- a sequence per mode
  is a service's procedure, a loop's targets are its parameters, its measurements are the process
  values, the C&E interlocks are the alarms -- so the package is not new information; what is new
  is the decision which of it belongs on the interface. `cheme mtp propose` reads
  `control/sequences.yaml`, `control/loops.yaml`, `control/cause-effect.yaml`, the lists and
  `process/narrative.md` (its sections say where one module ends) and prints the
  `control/mtp.yaml` they support, each entry with the evidence for it; it writes nothing. A
  person accepts what crosses the boundary, because an MTP is an interface contract with another
  organisation's software and must not rename itself when a loop is retagged. `cheme mtp build`
  then writes `build/mtp/<instance>.mtp` -- the AutomationML container the standard defines,
  written with the standard library alone, the same bytes for the same declaration -- and
  `cheme mtp items` lists every OPC UA node identifier a module is addressed through, so the
  module's own software and the declaration can be checked against each other. `cheme validate`
  reports the declaration against the plant (`cheme.mtp-ref`, `-duplicate`, `-unknown`,
  `-incomplete`, `-difference`, `-unused`, `-unresolved`, `-stale`); an interface **narrower**
  than the plant is an info, not a fault. `cheme mtp build --verify` reads the written package
  back with MTPPy2.0, the PNO reference implementation, and reports what it understood -- the
  one check of interoperability that means anything -- through the new optional extra `mtp`
  (Python 3.13 or newer); no code path imports it, and writing an MTP needs no extra at all.
  `examples/control-mtp` is a dosing module, its proposal, and the narrower interface declared
  from it. A value whose unit nobody has stated carries MTP's own code for that (1998, "not
  known during configuration") and is reported; `propose` never guesses one from what a loop
  controls, because a flow may be mass, volume or standard volume and a guess would be
  accepted without anybody deciding it.
- `cheme.layout-pipe-rise` (warning) reports a route that climbs over the plant: one whose
  highest point is more than `pipe_rise_m` (5 m, ASSUMED) above everything that entitles it to
  be there -- its own two ends, the top tier of every rack it runs on, the area's pipe-way, the
  headroom over a road, and the elevation, tier, via points or pinned route its line asks for in
  `piping/routing.yaml`. A pipe rises above both of its ends only to cross something; one that
  climbs far above everything there is to cross found no path at the elevation it belongs at.
  Both plants where this has happened had a utility header whose only anchor was a battery limit
  in another area: the header was laid on the rack at that end, and a branch that then found no
  rack path went `direct` over the top of everything (267 m of DN 80 at 35.8 m in one case,
  56 m at 21.1 m in the other -- the second was found by this rule). `cheme layout report` now
  also lists the ten highest and the ten longest routes, each with its top, the higher of its
  two ends and how far it climbs over them. The detour of a route is deliberately not the
  measure: the 267 m route was 1.6 times the distance between its ends, while nine sound rack
  routes of the same model were 2.7 to 4.8 times theirs.
- `exclude_components` in `process/simulation.yaml` leaves a trace component out of the simulated
  component set (ADR 0114), so a 4 ppm water no longer makes DWSIM refuse a train as an
  electrolyte, and nobody has to edit a design value to pass the translation. Each entry needs a
  reason; a component above 1e-4 mole fraction in a simulated feed is refused; every exclusion
  is a `cheme.process-sim-exclude-component` warning with the mass it leaves unsimulated.
- ADR 0113 says how a plant chooses its primary simulator and settles cross-check differences.
  DWSIM stays the default, for reproducibility, and the choice is recorded per plant. A
  difference beyond the listing threshold on a critical unit is recorded and classified as
  property data, model choice or convention. Property data is settled with measured data
  (Aspen's result is the working reference meanwhile), and a model choice with the better
  model. Equipment sized from an open difference uses the more demanding result. Aspen may be
  primary once its model is reviewed.
- `cheme process crosscheck --check` also lists a fraction of at least 0.001 that differs by
  more than 25 % of the plant's value (ADR 0113). hda-1's reactor made 65 % more biphenyl in
  Aspen, which stayed below the 0.01 absolute threshold and went unlisted.
- `cheme process aspen-input` writes the plant's `interaction_parameters` as a `PROP-DATA`
  paragraph (`PRKBV` for `PENG-ROB`, `RKSKBV` for `RK-SOAVE`) instead of a review note, so the
  Aspen model uses the kij a plant fitted to data (ADR 0113). Run on Aspen Plus V14 with
  asu-1's Ar/O2 kij.
- `cheme process crosscheck <label> --record|--check` cross-checks a case in a second simulator
  (ADR 0110). `process/simulation.<label>.yaml` is a second simulation file, for example an
  Aspen Plus model next to the plant's DWSIM one. `--record` solves the case with it in a
  temporary copy of the plant and compares each value with the plant's, with its provenance:
  `process/simulation-run.<label>.json` and `.md`. It never writes the plant's values.
  `--check` runs nothing: a missing or stale record warns, values beyond 5 %, 5 K or 0.01 in a
  fraction are listed. A model file naming the user or the machine is refused
  (`cheme.process-crosscheck-identity`). In a cross-check only, an Aspen unit block that finished
  with errors but has results (status 8352, e.g. `DSTWU`'s negative minimum reflux) is a warning,
  not a refused run. `cheme process aspen-input` drafts design specs to 1 % of their target
  (V14's secant stopped at 1e-4 near full recovery).
- `cheme process aspen-input` drafts an Aspen Plus model from the case's translated flowsheet
  (ADR 0109). It writes an input file `process/aspen/<plant>.inp` and a drafted `aspen:`
  section, `<plant>.mapping.yaml`, for review in Aspen before the reviewed `.bkp` is committed
  and run (ADR 0097). Each block form was run on Aspen Plus V14: two heaters joined by a heat
  stream for a two-stream exchanger, `DSTWU` with design specs on its key recoveries, only the
  tears a cycle still needs, and named databanks. What the input language cannot say is refused
  (`cheme.aspen-input-unsupported`), and what Aspen means differently is flagged
  (`cheme.aspen-input-review`). New skills: `aspen-plus-input-language` (the draft, its
  keywords and the batch engine's diagnostics) and `aspen-plus-com-tree` (scripted work on the
  COM tree).
- `cheme process propagate`: a compressor with `efficiency:` may have `stages: n` of equal
  pressure ratio with `intercooling: {temperature: K, provenance, source}` (core#411, ADR 0102).
  It writes the stages' total shaft power, the last stage's discharge temperature and the
  intercoolers' heat on the step's one heat energy stream (to a cooling utility), else reports
  that heat in a `cheme.process-duty` info finding. Stages without an intercooler temperature are
  reported as a missing input, never assumed.
- `cheme process simulate` (DWSIM) takes more from the flowsheet (ADR 0106). A compressor or pump
  step without specs takes its outlet stream's pressure and the step's `efficiency`
  (`polytropic` runs DWSIM's polytropic compressor path), each named in a
  `cheme.process-sim-default` finding. A feed/effluent exchanger drawn as a hot and a cold step
  joined by one energy stream is one DWSIM heat exchanger (`<hot>+<cold>` in the run record),
  fixed by one `outlet_temperature`, `approach` (new: DWSIM's pinch-point mode) or `duty` on
  either step, else by the one outlet temperature the flowsheet gives. A component DWSIM's
  database lacks is registered from its constants where `process/materials.yaml` marks it
  `simulator_compound: user-defined` (new field; cubic equations of state only): from the
  component's own data, else from chemicals and thermo (extra `props`), each constant with its
  source in the model and in `process/simulation-run.json` (`user_compounds`). A missing
  constant refuses the case (`cheme.process-sim-user-compound`).
- The viewer's realistic look draws the plant's surroundings from the site plan: roads with
  kerbs and white edge and centre lines that run on beyond the site, jointed concrete in the paved
  areas, a fence with gates where the roads leave, trees around the site and on its open ground,
  and fields beyond. It is scenery only: not picked, exported or measured. Its haze and bloom are
  lighter, so the plant stays crisp at the site's distance.
- Railways, car parks and truck loading bays in the site plan (ADR 0108): `railways:` (`points`,
  `gauge`, `width` kept clear) and the area kinds `parking` and `loading`. `cheme validate` keeps
  equipment and buildings off a railway (`cheme.layout-clash`), and checks its id and that it lies
  in the site. A `loading` area may lie within the storage area it serves (no
  `cheme.layout-area-overlap`, as for a bund). `/api/layout` answers `railways`; the viewer draws
  each one as a ballast bed with rails.
- The viewer's realistic look shows the buildings as built: their cladding, roofs, doors and
  louvres are solid (x-ray still sees through), with rows of windows on each storey, or a high
  band in a tall hall, unless a building declares windows of its own. It also shows cars in the
  car parks, tankers in the loading bays, and sleepers and rail tank cars on the railways, with
  the track running on beyond the site.
- The pound-mole (`lbmol`, 0.45359237 kmol) in cheme's units, and Aspen's `lbmol/hr` in the
  Aspen Plus alias table, so models in Aspen's ENG unit set map their mole flows.
- `cheme process propagate` writes the shaft power and the outlet temperature of a
  `Compressing` or `Pumping` pass-through step that declares `efficiency: {isentropic |
  polytropic, provenance, source}` (core#411, ADR 0102). A compressor is computed as an ideal
  gas (`ideal_gas` data, one stage) and a pump as an incompressible liquid
  (`liquid_molar_volume`). The power goes on its energy stream (`energy_port`, else its one
  energy stream in that is not heat) as `calculated`. A given value is compared, not
  overwritten. A compressor or pump with both pressures but no efficiency gets a
  `cheme.process-duty` info finding; no efficiency is assumed.
- `cheme process propagate` writes the outlet temperature of an adiabatic mixer (a `Mixing`
  step without an energy stream) from its inlets' enthalpy at the components'
  `liquid_heat_capacity`, or their ideal-gas enthalpy for vapour (ADR 0104, core#399); what it
  lacks (a heat capacity, a phase change, an inlet temperature) is the new info finding
  `cheme.process-mixer-temperature`.
- `cheme process propagate` passes a material stream through an expander (`DrivingByTurbine`)
  like a compressor: the outlet keeps the inlet's flow and composition (and the other way
  round); its shaft stream is left as it is (#407).
- `cheme process propagate` passes a material stream through a size-reduction step
  (`ReducingParticleSize`: `Crushing`, `Cutting`, `Grinding`, `Milling`) with one material
  stream in and one out: the outlet keeps the inlet's flow and composition; its temperature is
  not carried (#407).

### Changed

- ADR 0097 (Aspen Plus and Aspen Dynamics as project-worker adapters) is Accepted, with the
  convergence rule the verify-live session amended; the Aspen Dynamics part stays gated by its
  own verify-live items.
- The packaged `ipcc2021` method's notes (`lca/data/methods.yaml`) record which AR6 edition it
  follows: Chapter 7 as published, without the IPCC AR6 WGI Errata v7 (October 2025), and
  where the SF6 GWP-100 of 24300 was checked. No factor changes, so no record or manifest
  changes (core#442 stays open for the errata).
- ADR 0064 amended for the feos 0.11.0 pin (extra `saft`): the PC-SAFT benchmark of
  `water-methanol-pcsaft-liquid` reruns to the same figures as on 0.10.5 (relative change below
  1e-9), and the shipped parameter records and licences are byte-identical at `v0.11.0`
  (SOURCE.md); the claim and its tolerances are unchanged.

### Fixed

- The simulation fingerprint rounds every float of the model to 12 significant digits before
  hashing (ADR 0125, core#536): a plant simulated on macOS was reported
  `cheme.process-sim-run-stale` on linux/amd64 because derived constants (the Joback ideal-gas
  Cp fit, log-transformed Antoine constants of a user-defined compound) differ in the last ulp
  between libm implementations. The change is one-off: floats that are not exact decimals
  (`36.533500000000004` from a unit conversion) now hash rounded, so every run record made
  before (all 13 in the process library: acrolein, ammonia, asu, cumene, ethylbenzene, hda,
  hydrogen, methanethiol, methanol, n-butyraldehyde, nitric-acid, p-xylene, styrene) is stale
  once and needs `cheme process simulate --fill` (or `--fill --refresh`) after the pin bump.
  Fingerprints of every other calculated value are unchanged.
- `cheme process simulate` no longer refuses a unit whose energy streams include electricity
  beside its duty (core#556, ADR 0124): a column's reflux-pump or vacuum-system power, a
  heater's trace heating, drawn from a `utility: {kind: electricity}` terminal, is left out of
  the simulation as `sim-energy-ignored` (info) and keeps the duty given for it. A second heat
  stream of one role is still refused, and its hint now says to draw it as its own step.
- `cheme validate` no longer reads decision ids out of commented-out YAML (core#557,
  core#567): a whole-line comment indented as an entry (`#     reason: "D-023: ..."`,
  `#    notes: D-012`, the `cheme init` scaffold's examples) cites nothing, so the false
  `cheme.decision-unknown` of about 186 library plants goes. A prose comment
  (`# Basis: DESIGN.md D-012`) and a trailing comment still cite.
- A worker's `simulate --fill` (Aspen Plus, project workers) writes a stream's new
  `state.<case>` in block style, one value cell per line, as `props --fill` does (core#624):
  it wrote the whole mapping as one line of JSON, which `props --fill` and `propagate --fill`
  then refused.
- A flash takes `mode: adiabatic` in `process/simulation.yaml` (core#616). Without a
  temperature or pressure it flashes at its inlets' enthalpy already; the mode says so, which
  `cheme process energy` reads, and no longer stops the translation ("mode is for reactors
  only"). With a temperature or pressure set the flash is not adiabatic and the mode is
  refused; other modes stay for reactors.
- The DWSIM image builds from Docker's Ubuntu 24.04 on Microsoft's mirror of Docker Hub
  (`mcr.microsoft.com/mirror/docker/library/ubuntu`) instead of Docker Hub, whose anonymous
  pull failed CI with a 401; CI tries the build three times, the last from Docker Hub, and
  `--build-arg BASE_IMAGE=ubuntu:24.04` builds from Docker Hub locally (core#564).
- `cheme process aspen-input` drafts a Peng-Robinson shortcut column whose recorded bottoms hold
  water and a sulfide (H2S, methanethiol, dimethyl sulfide) as a `SEP` with the case's
  component split (core#583): the bottoms can split into two liquids, and `DSTWU`'s
  vapour-liquid bubble point failed on them (methanethiol-1's C302). The draft flags the
  omitted duties and purity specs. Every other Peng-Robinson shortcut column keeps `DSTWU`
  with a review note that a subcooled feed can give a negative Underwood minimum reflux.
- `cheme process aspen-input` drafts a shortcut column on NRTL or UNIQUAC as a `SEP` with the
  case's component split (core#580): V14's `DSTWU` gives a negative minimum stage count with
  activity coefficients, and its `RECOVL`/`RECOVH` design specs did not converge
  (ethylene-glycol-1). The draft flags the condenser and reboiler duties for a separate
  calculation, and refuses the column until `cheme process simulate --fill` has given both
  products' component flows.
- A unit with energy streams but no material stream (a vacuum system's power, say) is left out of
  the shared simulation translation and stays in the hand balance (core#581), so `cheme process
  simulate --check` and `cheme process aspen-input` no longer stop at it with
  `cheme.process-sim-unmapped`; it needs no `exclude:` entry.
- The bottoms of a DWSIM shortcut column are now liquid at their bubble point (core#609). DWSIM
  9.0.5 flashed them by temperature and pressure, as it did the distillate (core#573), so
  near-pure bottoms could come out with vapour: toluene with 0.1 mol% benzene at 1.05 bar(a)
  4.7 % vapour, with 0.01 mol% all vapour. The column's reboiler duty and every unit downstream
  carried that vapour. Rerun `cheme process simulate` on a plant with such a column.
- `cheme.process-sim-conversion-mismatch` no longer reports a trace key for noise below the
  resolution of DWSIM's flows (core#598). The tolerance on a key's conversion is 0.001 plus 1e-5
  of the reactor's inlet over the key's inlet flow: unchanged for a main reactant, wider for a
  key that is a trace of the inlet (methanethiol-1's CO2, 0.13 % of it and also made in the
  reactor, was 0.0015 off by noise of 4e-6 of the inlet).
- The distillate of a DWSIM shortcut column with a total condenser is now liquid at its bubble
  point (core#573). At equilibrium a mixture there has no vapour, however pure it is (only a
  pure component's vapour fraction is open at its boiling point). DWSIM 9.0.5 flashed the
  distillate by temperature and pressure, and that flash's numerical error is large where the
  bubble and dew points nearly coincide: benzene with 0.1 mol% ethylbenzene at 4.5 bar(a) (dew
  point 0.1 K above the bubble point) came out 12 % vapour, with 10 ppm (1 mK) all vapour. The
  column's reboiler duty and every unit downstream carried that vapour (ethylbenzene-1: two
  mixer outlets 13 and 16 K too hot). The temperature is still the bubble point DWSIM finds,
  which can be off for a mixture (methylamines-1's S14, amines with 1.4 mol% water: 1 K or more
  too high). Rerun `cheme process simulate` on a plant with such a column.
- The vapour distillate of a DWSIM shortcut column with a partial condenser is now vapour at
  its dew point (core#596). DWSIM 9.0.5 gave it the bubble temperature and flashed it by
  temperature and pressure, so it came out as liquid. The column's reboiler duty, which DWSIM
  closes on the distillate's enthalpy, was too low by that liquid's latent heat, and every unit
  downstream carried the liquid (methanethiol-1: the recycle gas 29 % liquid, a mixer outlet
  95 K too cold). Rerun `cheme process simulate` on a plant with such a column.
- An Aspen Plus run of an NRTL or UNIQUAC model whose binary parameters came only from the
  VLE-IG databank used an ideal liquid without saying so (core#593, ADR 0120). Aspen's batch
  engine retrieves those parameters; a COM run of the saved `.bkp` does not. The worker now
  reads the model's binary pairs before the run, and a model without any fails with
  `cheme.aspen-binary-parameters-missing`. `cheme process aspen-input` adds
  `PROPERTY-REP PARAMS` to such a draft, with a review note to copy the printed tables into
  `PROP-DATA`.
- `cheme process props --fill` recorded a property package that covers none of a plant's streams.
  When no package covers any stream's components and none is recorded, the fallback is the
  package sharing the most components, the first one on a tie. `--fill` wrote that package
  as the plant's method: a hexane/butadiene plant got the water–methanol PC-SAFT package. `--fill`
  now refuses with `cheme.process-property-unsupported` and writes nothing; `--coverage` still
  lists the nearest package.
- `examples/control-mtp` recorded its `basis:` revisions before its control files were finished,
  so the example shipped with two `cheme.mtp-stale` findings against itself.
- `docs/framework/mtp.md` said MTPPy2.0's generator needs a PEA with a running OPC UA server
  behind it. It needs the PEA, not the server: the reason cheme-as-code writes the manifest itself
  is that its source is a declaration file, not a runtime object graph.
- `cheme serve` no longer leaves the pipes, the steel and the zones out of the 3D view of a large
  plant without saying so (ADR 0115). The API read no file above 5 MB, and the generated
  `layout/plant-model.yaml` of a plant of 122 items is 6.3 MB: `GET /api/layout` answered
  `"model": null` exactly as for a plant that never ran `cheme layout build`, the viewer drew the
  equipment boxes alone, and `GET /api/layout/plan.svg` answered `404 no layout/plant-model.yaml`
  about a file that was there. Now:
  - the cap is 32 MB and `cheme serve --max-file-mb` raises it; a refusal names the file, its
    size, the cap and the option;
  - `GET /api/layout` carries `model_unavailable` (why there is no model although the file is
    there), and the viewer's layout page shows it with what the drawing is missing without one;
    the endpoints that need the model answer 400 with that reason instead of 404;
  - a layout answer kept in the user cache belongs to the cap it was built under, so raising
    `--max-file-mb` shows at the next start;
  - `cheme export-static` builds its app with the larger of `--max-file-mb` and the cap, so the
    exported layout answer keeps the model the flag allows.
- The LCA records no longer write a tiny but real number as 0 (regression of 1.17.0, #446):
  every generated number below 1e-12 in magnitude was written as 0 in `lca/dataset.yaml`,
  `manifest.json`, `results.csv`, `results.md` and `gaps.csv`, which dropped e.g. a waste
  incinerator's dioxin emission of 2.8e-13 kg per kg of waste. The records keep 10 significant
  digits; the float residue of terms that cancel (a fossil carbon content of `1.11022e-16` kg C
  where the product's carbon is all biogenic) is now set to 0 where the sum is taken, relative to
  its terms (below 1e-9 of the sum of their magnitudes): the category totals, the PCF lines
  (fossil, excluding, including, fossil carbon), the carbon residual and the balance residuals.
  Plant repositories regenerate their LCA records once (`cheme assess lca --write`).
- Nominal diameters in inches (`24"`, `1 1/2"`, `1-1/2"`, `3/4"`, `1.5 in`, `NPS 24`) are read
  as their DN (600, 40, 40, 20, 40, 600) by the 3D model's pipe and nozzle diameters, the
  routing, insulation and spans, the material take-off, line velocities, the layout gates and
  the DN checks of `cheme validate` (line list against the P&IDs, pipes joining nodes of another
  DN, literal DN labels against the data). They were read as the first number of the text, so a
  `24"` line became DN 24, a pipe of 27 mm, and `1 1/2"` and `3/4"` became DN 1 and DN 3.
  A numerical DN whose NominalDiameterTypeRepresentation says NPS or inch is read in inches. An
  inch size that is not a standard nominal pipe size (`4.5"`, `7"`) is not read, as an unknown
  DN is; a metric reducer `100/80` still reads as its first DN. `cheme fragment --dn` and the
  datasheet nozzle check still take metric DN only.
- The same readers take a node's NominalDiameterStandard into account, as a hint and a
  fallback only. When the NominalDiameterTypeRepresentation says neither inches nor DN, a bare
  value that is the size of an inch standard read as an NPS (`3` with `Nps3Artefact`) is that
  NPS; any other value is read as written, a DN, so a stale standard left on a copied and
  resized object never changes its size. A node that gives no other size has the standard's
  size (`Iso6708ObjectDn600`, `Din2448ObjectDn80`, `Nps24Artefact`, `Nps1_1_PER_2Artefact`).
  An inch size in the text still wins, and the numerical value still comes before the text.
- NPS 50, 54 and 58 (DN 1250, 1350, 1450) are read: ASME B16.47 covers every even size from
  NPS 26 to 60, and DEXPI lists NPS 54. The outside-diameter table has rows for the DNs of the
  inch sizes that had none (NPS 38, 42, 46, 50, 52, 54, 58, 60, 68 and 76, at NPS x 25.4 mm). These
  took the next larger row, so an NPS 52 pipe was modelled with the 1422 mm outside diameter of
  DN 1400.
- The support span check (`cheme.layout-free-span`, `-support-missing`) and the support steel
  it proposes no longer give a fluid whose name says nothing (a plant code such as `CWS`) the
  gas column, whose spans are longer. Such a fluid now takes the liquid column, and the message
  says so. New `liquid_fluids` and `gas_fluids` in the rules of `piping/routing.yaml` (whole
  name, any case) classify such codes, and are checked first. Then come the phrases and the
  words of the span table: a liquid word beats a gas word, so steam condensate and liquid
  nitrogen are liquids. The table has `gas_words` (gas, vapour, steam, air, nitrogen, oxygen,
  hydrogen, flare, vent, ...), and its `liquid_words` now include liquids, liquefied, LPG, LNG
  and NGL, so liquefied gases take the liquid column. The message names the fluid and why it
  took its column.
- An Aspen Plus server left running by a failed COM activation (`CO_E_SERVER_EXEC_FAILURE`) is
  now attributed to the run and ended by the transport after its identity check. It was left
  running, with a warning to end it by hand.
- On Windows, git's output is read as UTF-8 (`cheme diff`, `cheme serve`'s diff, `cheme impact`,
  the git setup and revision lookups), and so is `process/materials.yaml` in the microkinetic
  report: they were decoded in the Windows code page, so a sheet or file name with `°C` or
  another non-ASCII character could not be compared. The shared-format migration names files with
  `/` on Windows too (a script that reads the lists, and the file plant-formats names in a
  refusal). The tests write their files as UTF-8 and skip only what Windows cannot do (symlinks
  without the privilege, POSIX file modes).

## 1.17.0 (2026-12-11)

Minor release. The design basis can state the share of a stream's flow that a line carries
(`line_flow_shares`, ADR 0101), so `cheme.line-velocity` no longer splits a stream equally over
lines that are used in turn, such as the loading arms of two berths. A splitter's split
fractions take quantities with provenance (ADR 0100), and a line can end at a blind flange.
Equilibrium and Gibbs steps write their duty on their heat stream, equilibrium reactions far on
one side converge, and the stale check no longer reconverges recycle loops. LCA records are
written to 10 significant digits, so `--check` passes on macOS and Linux alike; the packaged
`ipcc2021` method uses the published AR6 SF6 values. No BFD/PFD or layout generator changed. On
the library, `cheme validate` gives the same findings as 1.16.0 in every plant; LCA manifests
and scenario records need one regeneration (the new version, the rounding, and SF6 where it is
emitted).

### Added

- `process/design-basis.yaml`: `line_flow_shares` states the share of a stream's flow that
  lines it links carry (`{stream: S4, lines: [LNG-5011, LNG-6011], share: 0.333, source:
  ...}`, with an optional `provenance`). `cheme.line-velocity` uses it instead of the equal
  split over parallel lines and quotes the source: `(stated: ...)`, or `(ASSUMED: ...)` when
  the entry's provenance (else the file's) is `assumed`. A share holds for the unstated lines
  in series with the stated one. Alternatives used in turn may each state the whole flow, so
  shares need not add up to 1. An entry the rule cannot use (a stream that is not a material
  stream, a line not in the list or not linked by the stream, a line stated twice, lines in
  series with different shares) is `cheme.line-flow-share` (warning); the velocity hint shows
  the entry to add. Only material streams count for the rule (ADR 0101).
- Skill `safeguard-defeat-review` (domains/safety): which valves, blinds, bypasses, inhibits
  and temporary changes can silently defeat a safeguard (block valves under relief devices and on
  depressuring paths, closed root valves on trip transmitters, bypasses round protective valves,
  check valves relied on as isolation or as overpressure protection), how to trace each
  safeguard's path with `cheme show`, what the model cannot record (normal and locked positions),
  the controls in order of strength (design out, lock or interlock, CSO/CSC/LO/LC with a register
  and verification, MOC for temporary changes, override registers) and how to write it into a
  HAZOP study. Listed in the `process-safety` hub and linked from `safeguard-crediting`,
  `relief-scenarios`, `hazop-study`, `pid-design-pressure-relief` and
  `pid-design-isolation-vents-drains`.
- `process/simulation.yaml`: a splitter's `split` fractions take a quantity with `provenance` and
  `source` (unit none, `1` or `%`), as every other spec does; bare numbers still read (#294,
  ADR 0100).
- A line can end blind: `cheme fragment valve --class BlindFlange` prints a one-node
  `BlindFlange` (the reference `BLIND_COVER_SHAPE`), and the authoring API's
  `blind_flange(id, at=...)` ends (or starts) a `line()` route, so a header past its last
  consumer no longer needs an off-page connector (#151). DEXPI 2.0 has no pipe end cap class.
- `cheme assess lca --balance --case <id>` (with or without `--json`) balances the dataset of
  that flowsheet case, as `--dataset --case` derives it (ADR 0045; core#212).

### Changed

- `cheme serve`: the layout page opens in under a second instead of one to two minutes on a
  large plant. `GET /api/layout` is computed once and kept, per commit, and for the working
  tree until a file it read (or the file listing) changes; `cheme serve` computes it in the
  background as soon as the plant's app is made (in a library, when the plant is first opened).
  `cheme serve` reads the generated plant model with libyaml's loader where installed (about
  four times faster) and parses it once per content for the layout, the plan and the section
  drawings.

### Fixed

- `cheme assess lca --write` records no longer depend on the platform (#446): `lca/dataset.yaml`
  and `lca/manifest.json` write floats to 10 significant digits, and every generated number
  below 1e-12 in magnitude is written as 0, so `--check` passes on macOS and Linux alike.
  Plants' LCA records need one regeneration.
- `cheme process propagate`: an equilibrium reactor with a reaction far on one side (C2+
  hydrogenolysis beside RWGS and reforming at 1173 K) no longer stops with "no convergence in
  200 Newton steps". The solver carries the amounts with the extents, so a reactant whose
  equilibrium amount lies below the rounding of its feed keeps its precision (#420).
- The staleness check of `cheme validate` no longer converges a recycle loop again when its
  tear values are written on the current loop inputs: it sweeps once from them (core#447), so a
  loop through a batch still is integrated once instead of once per iteration. The findings are
  the same; `cheme process propagate` still converges from the declared guess.
- Units (#92): kg/s, kg/h, t/h, mol/s, kmol/s and kmol/h convert without Pint, so a flow
  setpoint is compared without the `units` extra. A missing extra raises the typed
  `MissingExtra` (a `UnitError` naming `.extra`) that the control register checks instead of
  matching the message text.
- `cheme process propagate` writes the duty of an equilibrium or Gibbs step (`reactor:
  equilibrium` or `gibbs`) on its heat stream, as for a gas-phase conversion step (ADR 0059):
  `H(out) - H(in)` of the ideal gases on the elements basis, less the work of its other energy
  streams (core#403).
- The packaged `ipcc2021` method characterises SF6 with the published AR6 Table 7.SM.7
  values (GWP100 24300, GWP20 18200) instead of the pre-publication draft (25200, 18300)
  (core#442). LCA results with SF6 emissions change.

## 1.16.0 (2026-12-10)

Minor release. Consistency rules across layers (ADR 0098) close the gaps the platform paper's
fault injection found: datasheets are checked against the streams and the list they rest on
(design pressure, MDMT, material against temperature, spare against duty), relief set
pressures against the protected item, a let-down valve failing open, the estimate's total, line
velocities, the product's delivery phase and the LCA's exergy. Errors are kept to unambiguous
code or arithmetic violations; the rest are warnings. `cheme impact` names what rests on a
changed or stale upstream value. Relief devices get their DEXPI classes in the P&ID authoring
API (ADR 0099). Aspen Plus is verified live on V14 (ADR 0097). The shared-format export no
longer loses a volume-sized diameter's face or a purity's basis. No BFD/PFD or layout generator
changed; LCA manifests record the new version, and the equipment-leak estimate now counts a
breather valve as a relief valve. On the library the new rules add warnings only (stale
datasheet values in ammonia-1, line velocities in lng-terminal-1, an E-701 material question,
spare duties in asu-1), no error.

### Added

- Relief devices in the P&ID authoring API (ADR 0099): `cheme fragment valve --class` and the
  authoring API's `valve()` take the DEXPI classes `SpringLoadedGlobeSafetyValve` (ISO 10628-2
  X2124, spring above the pipe), `SpringLoadedAngleGlobeSafetyValve` (the reference's angle
  safety valve, X2125: inlet from below, outlet to the side; `fragment valve` only, as it turns
  the flow) and `BreatherValve` (pressure and vacuum relief, `BREATHER_VALVE_SHAPE` drawn by
  cheme-as-code), besides `RuptureDisc`. A plant need no longer draw a relief valve as a
  `CheckValve`, and the shared special-item list then publishes the relief class as its `type`.
  The equipment-leak estimate counts a breather valve as a relief valve.
- Consistency rules across layers (ADR 0098). They close the fault classes the platform
  paper's ammonia evaluation found unreported (held-out faults H01-H04, H06, H08, H09, negative
  controls N1 and N2, the H-101 duty, line velocities). Each compares two values the plant
  already states, or a value with the code limit it is bound by:
  - Errors where the violation is unambiguous, else warnings:
    `cheme.datasheet-design-pressure` (design below the highest operating pressure of the sheet
    or of the streams leaving the item; ASME VIII-1 UG-21; an error only for the item's own
    pressure in the design case above 1.03 barg, a warning for a column bottom, one side of an
    exchanger, another case or an atmospheric tank) and `cheme.relief-set-pressure` (an error
    for a device set above 110 % of the MAWP its protected item's datasheet states in
    `design.mawp_barg`, a warning above that MAWP or, with none stated, above the design
    pressure; UG-134(a)/UG-153 with UG-98).
  - Errors: `cheme.datasheet-mdmt` (MDMT warmer than the coldest operating temperature or the
    design temperature; UG-20(b)) and `cheme.estimate-total` (the estimate's total and summary
    rows against their parts). A value without a unit is not compared.
  - Warnings: `cheme.datasheet-material-temperature` (carbon steel, not impact tested, below
    -29 degC; UG-20(f)), `cheme.datasheet-process-mismatch` (a datasheet value that names its
    flowsheet stream, or a duty its one energy stream, beyond tolerance),
    `cheme.datasheet-spare-mismatch` (installed identical items, A/B, with different duties),
    `cheme.line-velocity` (screening velocity of the linked streams against Towler & Sinnott's
    typical values or the plant's `line_velocities` in the design basis),
    `cheme.control-fail-open-letdown` (a level valve failing open across a drop in design
    pressure; gas blowby), `cheme.design-basis-delivery-phase` and
    `cheme.design-basis-delivery-mismatch` (a product's delivery state against its phase and
    its terminal stream), and `cheme.lca-exergy-mismatch` (an allocation exergy against the
    stream's calculated or IAPWS-95 exergy).
  - `cheme.datasheet-mismatch` now also compares the equipment list's material class with the
    datasheet's (carbon steel against low-temperature carbon steel; wording alone is not a
    mismatch).

  The tolerances are plant data in `tolerances:` of checks/checks.yaml. The phase and density
  screenings (`domains/process/phase_screen.py`) take a component's missing boiling point or
  critical constants from `chemicals` by CAS number where the `props` extra is installed.
- `cheme impact` reads the dependencies the files already state and reports, as info,
  `cheme.upstream-changed`: an entity a file rests on differs from what it was at the file's
  last commit. Edges run from a datasheet to its list entry and its streams, from a spare's
  datasheet to its duty pump's, from the electrical list's `driven` motors, the cost basis and
  the equipment estimate to their datasheets, and from the line list and P&IDs to their
  streams. It also reports `cheme.upstream-stale` where a stream a datasheet rests on has stale
  calculated values. A re-rated P-301A now names P-301B, the electrical list, the cost basis
  and the equipment estimate.
- Viewer: a realistic look for the 3D layout (`/layout?look=realistic`, the toolbar's "Realistic";
  the earlier realistic look is now "Studio", `look=studio`, and `look=photo` reads as realistic):
  the studio materials under a daylight sky with clouds and a matching
  environment light, procedural surface detail by material (colour and roughness variation,
  bumps, grime near the ground, dust on surfaces facing up), a gravel site ground in a landscape
  that fades into the horizon haze, ambient occlusion, a faint bloom, ACES filmic tone mapping and a lens
  finish (vignette, grain, chromatic aberration). An unknown `look` in the URL is the normal
  look.

### Changed

- Aspen Plus is verified on Aspen Plus V14 build 40.0.0.359 (ADR 0097 items 1–22;
  `docs/framework/aspen-verify-live.md` records the session). The session pinned the status
  codes (8321, 9345, 129 and 513 clean; 8324 and 132 warnings) and added `F`, `psia`, `lb/hr`,
  `Btu/hr` and `tonne/hr` to the unit aliases; `keep_estimates: true` is now allowed. Live tests
  (`CHEME_ASPEN_TESTS=1`) run AspenTech's shipped examples on a licensed machine. Amending
  ADR 0097, a convergence block's `TOT_ITER` is compared only with the block's own `MAXIT`, and
  otherwise its status code decides: a nested system block counts iterations across the outer
  loop.

### Fixed

- `cheme fragment valve --tag` and `valve(tag=)` set a safety valve's, breather valve's,
  rupture disc's or flame arrestor's tag as its `PositionNumber`. They wrote
  `PipingComponentNumber`, which DEXPI does not give a `SafetyValveOrFitting`, so pyDEXPI
  dropped the tag and `cheme fmt` refused the sheet.
- The Aspen Plus worker, as found live: it reads the unquoted `LocalServer32` path, passes
  `SYSTEMDRIVE` (without it COM activation fails), counts unit-table rows from 1 (writes in a
  declared unit used the wrong unit), tells results from Aspen's unitless placeholders, records
  `apmain.exe` at open, and accepts that `Close` ends the server.
- `cheme migrate --to plant-formats` and `cheme process stack --write` no longer write the
  diameter of a tank `cheme process stack` sized to hold a volume as the shared equipment
  list's `outside diameter`: it is the diameter of the flat-ended cylinder that holds the
  volume, the wall not added, so an inside one, and the shared list has no inside diameter. It
  stays under the entry's `x-cheme` with `diameter_face: inside`; cheme-as-code reads it back as
  its `diameter`, unchanged. A diameter given otherwise is the outside one, as the equipment
  schema says (which now says this too). A list migrated before (the diameter as `outside
  diameter`) reads as before. (Design review 2026-12-10-design-r6#1, ADR 0095 amendment.)
- The migration of the design basis writes a quantity's `basis` (`purity: {value: 0.99, unit:
  mol/mol, basis: dry}`), which a shared quantity has no field for, as its `scope` (`dry
  basis`), so a reader of the shared document reads it, and keeps it under the enclosing
  mapping's `x-cheme`, from which cheme-as-code's design basis reader gives the quantity its
  basis again. No value changes. (2026-12-10-design-r6#2)
- The migration of the design basis warns (`cheme.migrate-unconverted`) about a unit
  plant-formats does not read, such as `sccm/cm2`, instead of leaving only plant-formats'
  `pac.value-invalid`: a standard volume carries a reference state the shared notation has no
  place for. The value stays as given. (2026-12-10-design-r6#3)

### Fixed


## 1.15.0 (2026-12-10)

Minor release. Aspen Plus becomes an experimental project-worker adapter (ADR 0097): a reviewed
`.bkp`, committed with the study, runs through core's own Windows worker with guarded, read-back
writes and a convergence decided by core. It is not yet run against Aspen; the verify-live
checklist is the next step. Two fixes from the reviews of the shared-format migration: a
described line end in a shared line list gets the boundary its words name (ADR 0095, amended),
and review records of one date are ordered by round. Every file cheme writes is LF on every
platform. No plant needs regeneration: a line list migrated with 1.14.0 reads the same, its
described ends still written as utility headers.

### Added

- Aspen Plus as a project-worker adapter, experimental and not yet run against Aspen (ADR 0097,
  first part; the verify-live checklist, `docs/framework/aspen-verify-live.md`, is the next
  step): `simulator: aspen-plus` runs a reviewed `.bkp` through core's own Windows worker
  (`CHEME_ASPEN_PYTHON`, pywin32) and maps it with an `aspen:` section of `writes`, `outputs`
  and `compare`, each in an explicit Aspen unit. Writes are guarded, read back and proven used; convergence is decided by core from
  status codes and iteration counts, never message text; every mapped output is published or
  none. One Aspen run per machine (`%ProgramData%\cheme\aspen.lock`); on a timeout only the
  run's own Aspen processes are killed, after an identity check. The reviewed `.bkp` is
  committed with the study (public repositories included), and the evidence records its hash. Status codes, unit aliases and tree paths are provisional until
  the ADR's verify-live session; CI runs against a fake COM tree. A flowsheet with a recycle
  needs a convergence block the model shows; the worker stops unless it can attribute exactly
  one Aspen server to the run. Aspen Dynamics follows.

### Changed

- Project-worker adapters (ADR 0072, amended by 0097) get `request_mode`,
  `request_configuration`, `finding_rule` and `static_findings` hooks; a worker's mapping
  errors refuse the run before any transport starts and are reported by `cheme validate`.
  `Backend.molecular` is split from `translates`. The publication lock lives in
  `foundation/locks.py`.
- The datasheet fill-staleness and reference checks and `cheme impact`'s process findings
  no longer stop when the process has error findings (an unbalanced flowsheet), only when it
  cannot be loaded. The layers below are checked against the values they state (ADR 0098).

### Fixed

- A described line end in a shared line list gets the boundary its words name (ADR 0095,
  amended): `cheme migrate --to plant-formats` wrote every end that is no id, tag or boundary
  word as a `utility_header`, so battery-limit feeds, product rundowns, carrier manifolds and
  vents became utility headers. A small table (`shared_lists.END_WORDS`) now gives `atmosphere`,
  `drain`, `road_tanker` or `utility_header` by the end's words, else `battery_limit`. The reader
  takes a described end of every boundary as its description without a
  `cheme.shared-list-unread` finding (it reported a described `battery_limit`), and reads it back
  as the text cheme-as-code wrote.
- Review records of one date added in one commit (a history import) are ordered by round:
  `<date>-<topic>` is round 1 and `<date>-<topic>-<n>` or `-r<n>` round *n*, so `-2` comes
  before `-10`.
  They were ordered by file name, so the unsuffixed first round counted as the latest and
  findings later rounds had closed stayed open in `cheme status`, the review gates and sign-off.
- Every file cheme writes is LF on every platform (#493). The writers opened their outputs in
  text mode with the platform newline, so on Windows `cheme assess lca --write`,
  `cheme assess metrics --write` and the other writing commands produced CRLF files (`lca/*.csv`,
  `lca/*.md`, `lca/dataset.yaml`, `lca/manifest.json`, `checks/metrics.*` and more). Each text
  write now passes `newline="\n"`; the content is unchanged, and a test keeps new writes from
  omitting it. The layout model (`cheme layout build`) follows with the next change of its
  generator: its writer is part of the generator fingerprint, so changing it now would mark
  every plant's model as outdated.

## 1.14.0 (2026-12-10)

Minor release for the shared plant formats. The shared lists are the source: one loader reads a
plant's equipment, line, instrument and special-item lists in either format, and `cheme migrate
--to plant-formats` rewrites them in place behind a model read-back and a comment check
(ADR 0095; plant-formats 0.3.0 from PyPI). cheme reads UCUM units and the shared provenance words
(ADR 0096). P&IDs may be in pyDEXPI's YAML notation (pyDEXPI 2.2.0, ADR 0080), and `cheme pid
yaml export --replace` converts a sheet without changing a result (ADR 0094). Also: an aerobic
fermenter check (ADR 0082), chromatography and ion-exchange columns (ADR 0083), aqueous
speciation (ADR 0084), Tier 1b LCI scale-up (ADR 0085), green chemistry metrics (ADR 0086), gas
fed on demand (ADR 0087), TD24 from decomposition kinetics (ADR 0088), batch plant TEA
(ADR 0089), bioprocess recipes (ADR 0090), antisolvent solubility tables (ADR 0091), estimated
properties and a dilute aqueous package (ADR 0092), GMP facility utilities (ADR 0093), lumps by
elemental composition (ADR 0081) and new skills. Every BFD/PFD needs `cheme process build` once
and a layout model `cheme layout build` (only the generator code changes). Validated against the
158 library plants: the findings are unchanged apart from those regeneration warnings.

### Added

- The shared lists are the source (ADR 0095): the equipment, line, instrument and special-item
  lists may be written in the format shared with Plant as Code (`schema: pac/equipment-list/0.2`,
  `pac/line-list/0.2`, `pac/instrument-list/0.1`, `pac/special-item-list/0.1`) at their own
  paths, and every tool reads them as before through one loader (`foundation/plant_lists.py`,
  the mapping in `integrations/shared_lists.py`, exact both ways). `x-cheme` holds what the
  shared fields do not say and never overrides them: an edit of a shared field is read, and an
  `x-cheme` value it contradicts is reported. `cheme migrate --to plant-formats --write` now
  rewrites the lists in place in the shared format, every comment carried, all of them or none
  (a tag listed twice keeps them as they are), and removes ADR 0080's derived copies in `pac/`
  unless one was edited by hand; its plan names the check commands and scripts that read a list
  as text and the generated files whose recorded fingerprint goes stale. `cheme init` writes
  the lists in the shared format; `cheme schema <kind>` prints the shared schema in a plant
  whose list is shared; `cheme process stack --write` writes into a shared equipment list; the
  viewer shows a shared list as a table (`/api/yaml` gives its schema and `entries`). New rules
  `cheme.shared-list-value` (a value of a shared list not read: a unit, a reference, an
  `x-cheme` value the shared field contradicts) and `cheme.shared-list-unread` (a shared list,
  entry or value cheme-as-code has no place for). Skill `lists-sync` gives the field table.
  Plants whose lists are in cheme-as-code's format read exactly as before.

- `cheme pid yaml export --replace SHEET...` makes the YAML the sheet, all of it or nothing: it
  writes the YAML files after the round-trip check; rewrites the sheet's `file:` in `plant.yaml`
  (refusing all when an entry cannot be rewritten), the `accept:` ids in `checks/checks.yaml` (a
  pattern such as `pid/P-20[36].xml#...` when every file it matches is converted) and the sheet
  a gate's `command:` reads, and a HAZOP study's analysed input with the XML's revision kept, so
  that `validate` asks for the reassessment; and removes the XML. Examples in YAML comments stay.
  It refuses a generated sheet and one that does not load, and reports what else names the file
  (`cheme.pid-yaml-reference`): a gate command to check, one reading the sheets by a pattern or running a script that names
  them;
  the layout model, the lifting study and what cites the layout model's output, to regenerate;
  the datasheets citing the sheet as a source (they stay as cited); scripts and texts. Review
  records and runs are left alone (ADR 0094, #484).
- `cheme validate` reports a sheet `plant.yaml` lists in both notations
  (`cheme.sheet-notation-twice`, error): its keys and findings would mix.
- UCUM units and the shared provenance words (ADR 0096): the process YAML, the datasheets
  and the control files read UCUM codes (`bar{g}`, `[psi]{a}`, `Cel`, `[degF]`, `m3{normal}/h`,
  `kJ/(kg.K)`, `s-1`) as the unit cheme spells otherwise, with the same numbers and gauge kept
  gauge, and `provenance: specified` as `given`. Plant as Code's `estimated` is read as
  `assumed` (origin `estimate`) and reported (`cheme.provenance-estimated`, warning; not in
  `lca/`). A plant pressure may also be in psi, mbar, hPa, atm or mmHg, gauge or absolute; a
  reader that met an unknown pressure unit refuses it instead of taking a factor of 1. The unit
  tables of adsorption, electrolysis duty, the electrochemical measurements, cell and stack,
  the furnace, vapour pressures, boil-up and assays read the UCUM spellings of their units
  (`A.m-2`, `kg.10*3`, `J/(mol.K2)`). A unit Pint cannot parse (`kmol/0`) is refused as a
  unit error. An Antoine pressure in mmHg uses cheme's one mmHg factor. cheme writes its own
  spellings as before.
- The shared plant formats (ChemE-as-Code/plant-formats, ADR 0080): `cheme validate` runs
  plant-formats' checks first on a plant's shared manifest (`plant.pac.yaml`) and on every
  `schema: pac/...` document, with their rule ids (`pac.unit-legacy`, ...); plants without
  shared-format files behave as before. `cheme migrate --to plant-formats [PLANT] [--write]`
  rewrites the design basis in the shared notation in place (units out of key names, UCUM,
  provenance from its ASSUMED markers, comments kept), derives `pac/components`,
  `pac/simulation-basis` and the shared equipment, line and instrument lists into `pac/`
  (`cheme.pac-derived-outdated` once a source changes), writes the manifest, and reports what it
  leaves (`cheme.migrate-*`). The design basis takes an optional top-level `provenance:`.
  Before writing it checks the plant as it would leave it with plant-formats (across documents
  too) and refuses what would newly fail; `--write` writes every file or none, keeps each file's
  mode, writes through a symlink in the repository, and then names the recorded fingerprints of
  what it changed that went stale (HAZOP studies, reviews) for a human to reassess.
- P&IDs in pyDEXPI's YAML notation (`<stem>.dexpi.yaml` + `<stem>.drawing.dexpi.yaml`):
  `cheme pid yaml export|import` with a round-trip check; `validate`, `render`, the viewer, the
  layout model and the datasheet nozzles read YAML sheets; `fmt`, `show` and the authoring
  commands stay XML-only and say so (`cheme diff` and `/api/diff` too). `cheme pid yaml
  export|import` overwrite an existing file only with `--force`.

- Skill `tech-bioprocessing` (domains/process): fermentation and cell culture (batch,
  fed-batch, continuous, perfusion; yields, titres, productivities; oxygen transfer, heat of
  fermentation, sterilisation), downstream processing for biologics and bulk bio-chemicals,
  WFI, clean steam, CIP/SIP, single-use versus stainless, and the concept-stage model with
  yield-based reactions and biomass as a component.
- Skill `unit-ops-fluid-flow-and-mixing`: line sizing by velocity and pressure drop (liquids,
  gases, steam, slurries), Darcy-Weisbach and the friction factor, two-phase caution, fan and
  compressor power at screening level, agitators (impeller type, power number, power per
  volume, scale-up) and static mixers, and what to record in the line list; listed in
  `unit-operations`.
- Skill `pid-design-compressors`: the operating questions behind the installation - surge and
  stonewall margins on one speed line, where the surge control margin comes from, anti-surge
  valve sizing for choked flow, the power cost of recycle, fixed-speed and common-shaft limits,
  polytropic vs isentropic efficiency, staging with intercoolers and their drums. Partly
  adapted from equinor/neqsim-community-skills (Apache-2.0), with attribution in the skill.
- Skill `tech-metallurgy-and-electrothermal`: routes, energy basis, slags, off-gases and CO2 of
  ironmaking and steelmaking (BF-BOF, DRI-EAF), aluminium (Bayer, Hall-Heroult, anode effects
  and PFCs), silicon metal and ferroalloys in submerged-arc furnaces, with sourced typical ranges
  and how to model them in core until electric smelting has a model (core#424).
- Skill `process-safety-lopa-and-sil` (domains/safety): a HAZOP scenario taken through a layer
  of protection analysis (initiating-event frequency, modifiers, independent protection layers,
  mitigated frequency against the project's own tolerable frequency) to the SIL a trip needs,
  what SIL verification asks, and where it is recorded in the study. Listed in the
  `process-safety` hub.
- Skill `unit-ops-crystallisation-and-solids` (domains/process): crystallisation modes,
  supersaturation, metastable zone, CSD and seeding; filters, centrifuges and cake washing;
  solids dryers, moisture bases and energy per kg evaporated; size reduction (Bond's law) and
  classification; dust explosions; and how the train is written with `crystallizer:`,
  `solid_separation:`, `dryer:` and specified splits at concept stage.
- Skill `utility-water-and-wastewater-treatment` (member of `utility-systems`): intake and
  demineralised water (ion exchange, RO, EDI), the industrial effluent train from equalisation to
  sludge and ZLD, COD/BOD/N/P loads, sludge yield, oxygen and aeration energy, discharge limits by
  the governing regulation, and concept-stage modelling.
- Skill `unit-ops-membranes` (domains/process): RO, NF, UF and MF, gas separation membranes
  (hydrogen recovery, CO2/CH4, nitrogen generation), pervaporation and vapour permeation; flux,
  recovery, rejection, selectivity, stage cut and pressure ratio, specific energy, fouling and
  pretreatment, and the membrane step as a stated `recovery:` split (or `component_separator`).
- Batch still (ADR 0078, core#182): a jacket's boil-up, `boilup: {value: UA, unit: kW/K,
  medium_temperature: K}`, whose heat input `UA (T_m - T)` falls as the pot heats (with
  `heat_up_time`, the charge's heat-up takes the jacket's own time); and a non-ideal liquid,
  `volatility: {model: raoult, activity: unifac}`, on modified Raoult's law with UNIFAC from
  the components' CAS numbers (extra `props`; `cheme.process-still` names a component without
  one). The still holds one liquid: a liquid UNIFAC splits into two (a component's activity
  above 1, or Michelsen's tangent-plane test) is refused, and so is a pair of UNIFAC main
  groups without interaction parameters (thermo would take them as 0). Both are opt-in: a
  still without them solves, reports and fingerprints as before. With 1.13.0's still terms
  (ADR 0075) on a jacket, `heat_up_time` times the sensible rise and the heat losses, and the
  vessel's metal above the first bubble point, at the jacket's driving force where they occur,
  not at its input over the charge's heat-up; the jacket's assumption names the terms the duty
  counts. A reaction in a still is not modelled; the ADR says why. Every BFD/PFD needs `cheme
  process build` once (only `generator_sha256` changes).
- Skill `utility-steam-and-condensate`: trap failure rates and a pressure-graded test interval,
  flash-steam recovery and the energy left in returned condensate, from the US DOE AMO steam
  tip sheets #1, #8 and #12 (2012), restated in our own words with the source cited.
- Skill `tech-fine-chemicals-and-api` (domains/process, core#461): batch fine chemicals and
  APIs on multipurpose or GMP trains - step structure (reaction, work-up, isolation, salt
  formation, polishing crystallisation, drying, milling), solvent selection with the CHEM21
  and GSK guides and ICH Q3C, solvent recovery versus incineration, batch sizing and
  campaigning, the GMP boundary from the regulatory starting material, impurity purge, salts,
  hydrates and polymorphs, and the concept-stage model (semi-batch dosing, reactor-hazards,
  stills, crystallisers, filter-dryers, recipe) with the library's batch API plants. Linked
  from `process-design`.
- `cheme assess lci-estimate --method piccinno` (Tier 1b, ADR 0085, #452): a lab or patent
  recipe (`lca/lab-recipe.yaml`, `cheme schema lab_recipe`: masses or volumes, temperatures,
  times, vacuum pressures, isolated yield) scaled up to an industrial inventory per kg after
  the framework of Piccinno et al. (2016): heating with vessel heat loss and a heating
  efficiency, refrigeration, stirring, vacuum, drying, filtration, solvent recovery by
  distillation or incineration, and the fates of unconverted reactants and spent catalysts.
  Its defaults are a separate versioned file (`data/scale-up-defaults.yaml`), each sourced or
  marked ASSUMED; the dataset is labelled `generation.tier_label: 1b` (new optional field) with
  Tier 1's caps; temperatures and vacuum outside the validity range are refused. Worked example
  `examples/lci-scale-up-tris` (CN113200877A, Example 1); skill `lci-estimate` extended.
- `cheme chemistry speciation` (ADR 0084, #451): screening aqueous acid-base speciation from the
  charge balance with sourced pK data (`domains/chemistry/acid_base.yml`: Goldberg et al. 2002,
  HCN Izatt et al. 1962) and Davies activities: pH, species fractions, apparent pK', buffer
  capacity, and the acid or base demand of a target pH or a salt formation with its end-point pH
  (Tris to Tris·HCl). Refused above I = 0.5 mol/kg and outside 0-50 C. Skill `aqueous-speciation`.
- Electrolyte system `HCl-H2O` (`cheme process electrolyte --system HCl-H2O`): Pitzer and Mayorga
  (1973) at 298.15 K, up to 5 mol/kg, benchmarked against Hamer and Wu (1972).
- `charge:` of a component in `process/materials.yaml` (optional): `cheme.reaction-charge-balance`
  and the charge balance of reactive blocks and steps. Every BFD/PFD needs `cheme process build`
  once (only `generator_sha256` changes).
- Crystallizer: antisolvent (drowning-out) crystallization with `solubility.table` over
  temperature and the antisolvent's solute-free mass fraction, bilinear inside the data or
  Jouyban-Acree across it, refused outside; the antisolvent per kg of product and its
  destination in the report (`cheme.process-crystallizer-antisolvent`). Dryer: `hydrate:` with
  the product's bound water and `cheme.process-dryer-hydrate` when the residual moisture is below
  it. Tests reproduce Schindler, Robinson and Bates (1968) for Tris in water-methanol (ADR 0091,
  core#458).
- Chromatography and ion-exchange columns (ADR 0083, core#450): an optional `column:` on a step
  (or a block without steps) runs a packed resin bed in bind-and-elute cycles from its dynamic
  binding capacity, load ratio, cycles per batch, bed height, velocity, column volumes and
  composition per phase, step yields and fraction cuts. `cheme process propagate --fill` writes
  the buffer inlets, the eluate cuts, the flow-through and the waste (the balance closes by
  construction); the new **`cheme process columns [--case] [--json]`** reports the bed, each
  phase's volume and time, the eluate concentration, the cycle and step time, the resin used and,
  per batch of the recipe, the bed volume and diameter. A recipe operation `kind: column` takes
  its time `from:` the column; an LCA consumable `column: <step>` takes the resin used up (bed
  over lifetime x bulk density) with its disposal. `cheme validate` reports
  `cheme.process-column`; a load faster than the capacity's residence time is refused. No
  isotherm or breakthrough model yet. Every BFD/PFD needs `cheme process build` once (only
  `generator_sha256` changes).
- Skill `unit-ops-chromatography-and-ion-exchange` (domains/process): resin selection, DBC and
  load ratio, column volumes per phase, fraction cuts, regeneration and CIP chemicals, resin
  lifetime, scale-up at constant bed height and residence time, and the `column:` step; listed
  in `unit-operations`, and the chromatography row in `separation-method-selection`.
- Lumps by elemental composition (#448, ADR 0081): the formula parser reads fractional atom
  counts (`CH1.8O0.5N0.2`), and a component may declare `elemental_composition:` (mass
  fractions of C, H, N, O, S, P, ..., ash, basis dry or wet with moisture, source), from which
  its per-C-mol formula is derived. The element gate, reactive balances, `cheme process
  propagate`'s conversion reactor, the screening balance and the LCA carbon content and
  composition read it. New findings `cheme.process-lump-formula` (a fractional formula on an
  undeclared component), `cheme.process-lump-composition` and `cheme.process-lump-molar-mass`.
  Standard lumps with sources and variability in `domains/chemistry/data/biomass-and-media.yaml`
  (`chemeascode.domains.chemistry.lumps`); the `tech-bioprocessing` skill says how to use them.
- `cheme process reactor-hazards` calculates TD24 from measured decomposition kinetics,
  `hazard.decomposition: {onset, dH_d, Ea, A | q_ref at T_ref, cp, ...}` (DSC/ARC): TMRad =
  cp R T^2 / (q(T) Ea) (Townsend and Tou 1980), adiabatic and zero order, refused on
  incomplete or inconsistent kinetics; a given `hazard.td24` takes precedence and a
  disagreement is reported (`cheme.reactor-hazard-decomposition`). An RDKit screen of the
  components' SMILES for energetic groups (UN Manual of Tests and Criteria Appendix 6,
  Bretherick) with their oxygen balance asks for calorimetry (`cheme.reactor-hazard-energetic`);
  a cyanide is flagged as a toxic release (`cheme.reactor-hazard-toxic`). New skill
  `reaction-calorimetry-and-energetic-materials` (ADR 0088, core#455).
- `cheme assess metrics [--json] [--by-step] [--write | --check]` (ADR 0086,
  `domains/assessment/metrics.py`): green chemistry metrics per kg of product from the
  flowsheet's feeds and products and `lca/lca.yaml`'s consumables: PMI in total and by class
  (reagents, solvents, water, consumables; ACS GCI Pharmaceutical Roundtable), per top-level
  block and cumulative for convergent routes, complete and simple E-factors (Roschangar et al.
  2015), solvent and water intensity, solvent recovered vs incinerated, atom economy (Trost
  1991) and reaction mass efficiency (Constable et al. 2002). `--write` puts
  `checks/metrics.json` and `checks/metrics.md` beside the other checks. Findings
  `cheme.metrics-*`. New optional component field `pmi_class: reagent | solvent | water` in
  `process/materials.yaml`; without it, H2O is water and a reactant a reagent, anything else a
  finding. Skill `pharma-green-metrics` (domains/assessment).
- **`cheme process fermenter [NODE] [--json]`** (core#449, ADR 0082,
  `domains/process/fermenter.py`): an optional `fermenter:` on a block or step checks an aerobic
  batch or fed-batch fermenter per batch: black-box stoichiometry from Y_x/s, Y_p/s and
  maintenance (Pirt 1965) closed by a C, H, O, N balance with the biomass lump (substrate,
  nitrogen source, O2, CO2, water; refused when it cannot close), peak and mean OUR, CER and RQ
  over a growth profile, C* from the Henry constant of O2 (Sander 2023; refused outside 274-328
  K) and the required kLa against a declared one, the air rate (vvm or a transfer efficiency),
  vent water, gassed P/V, metabolic heat (460 kJ/mol O2, Cooney et al. 1969) plus agitation
  against the cooling's UA dT, and the electricity per batch and per kg product. Findings
  `cheme.process-fermenter-*` when O2 transfer or heat removal limit. Reaction evidence
  observations take an optional `bio:` (organism, mode, titre, productivity, yields, duration,
  scale, medium). Worked example `examples/process-fermenter` (FIXTURE yields); skill
  `tech-bioprocessing` deepened.

### Changed

- plant-formats is pinned to 0.3.0 from PyPI (was a git reference to 0.2): its special-item
  list and the dimensions, segments and utility-header ends the shared lists carry (ADR 0095).
- A P&ID in pyDEXPI's YAML notation gives the same layout model, findings and sheet ids as its
  DEXPI XML. Keys and default sheet ids were built from the file name, so a `.dexpi.yaml` sheet
  was keyed `P-02.dexpi.yaml/...`: no pinned route matched, the layout was routed afresh, and
  `cheme layout build` failed on the library's asu-1 (#484). `dexpi_io.sheet_stem` names a sheet
  the same in both notations. The router is part of the layout generator's fingerprint, so a
  committed layout model reports `cheme.layout-model-version` until it is rebuilt.
- A sheet in YAML is its model and its drawing file, which places the nozzles: the layout model
  and the datasheet report record both as inputs, `cheme safety hazop stamp` records both, and a
  comparison with a commit (review scopes, change impact, HAZOP inputs) covers the drawing of a
  model (`provenance.sheet_inputs`; #484). A `kind: files` gate's glob ending in `.xml` is also
  met by the sheet in YAML (`pid/*.xml` by `pid/*.dexpi.yaml`). `render --rev` finds a sheet in
  its other notation at that revision; `cheme diff` says a sheet was converted instead of showing
  it removed; `cheme serve` lists a sheet in both notations once.
- `render`'s title-block naming no longer reads the id of a group whose `Represents` did not
  load (pyDEXPI #100 draws such a group without an id).
- pyDEXPI 2.2.0 from PyPI (`pydexpi[yaml]==2.2.0`, was 2.1.0), the first release with the YAML
  notation.
- The layout model reads P&IDs in pyDEXPI's YAML notation, a change in its generator code:
  a plant whose layout model was built before reports `cheme.layout-model-version` until
  `cheme layout build` rebuilds it.
- With no sheets listed in `plant.yaml`, a sheet in both notations (`P-01.xml` beside
  `P-01.dexpi.yaml`, as `cheme pid yaml export` leaves it) counts once, as its XML; `cheme
  sheet new` lists the YAML sheets already in `pid/` too.

### Fixed

- `cheme fmt` (and `--check`), `cheme regen` and `cheme.generated-sheet-drift` compare a sheet
  without the version in pyDEXPI's `Generated with pyDEXPI <version>` comment: after a pyDEXPI
  upgrade, `fmt --check` failed on every sheet, `regen` called every generated sheet edited by
  hand and `validate` reported it as drifting, though only that version differed. `fmt` leaves
  such a sheet as it is; a sheet without the comment is still reformatted.
- A block whose steps each balance with forward extents no longer fails `cheme validate` with
  `reaction X runs backwards ... but is not reversible` when the reactions of its steps are
  linearly dependent together (core#422; process-library iron-steel-1: raceway, H2 and CO
  reduction and the stoves' CO and H2 combustion in one blast-furnace block). The reactive
  balance fits the extents by least squares, which gives a dependent reaction extent 0 and lets
  the others absorb its turnover, so one could come out negative. Where it does, the balance
  now fits again with the irreversible reactions' extents kept at 0 or above
  (`fit_extents(..., bounded=True)`, non-negative least squares) and fails only when no such
  set explains the change; the block then reports those extents. A balance that passed before
  is unchanged. Every BFD/PFD needs `cheme process build` once (only `generator_sha256`
  changes).
- `cheme assess lca` characterises CF4 (PFC-14), C2F6 (PFC-116) and HFC-134a in the packaged
  `ipcc2021` method, and the elementary-flow crosswalk identifies them and hydrogen fluoride
  (core#421). The method had rows for CO2, CH4, N2O and SF6 only, so an aluminium smelter's
  anode-effect PFCs or a chiller's refrigerant loss were `cheme.lca-elementary-uncharacterised`
  and left out of the climate total, although `cutoff.py` never cuts them for their high
  factors. GWP-100/GWP-20 from IPCC AR6 WG1 Table 7.SM.7: CF4 7380/5300, C2F6 12400/8940,
  HFC-134a 1530/4140; biosphere3 UUIDs from the ecoinvent 3.9 elementary exchanges (bw2io
  0.9.17). HF has no GWP: it now has a flow identity (no `cheme.lca-flow-identity`) and stays
  outside the climate method, not a gap. A study emitting these gases gets a higher climate
  total and fewer findings.
- A unit converted to itself (`kg/h` to `kg/h`, `m3/d` to `m3/day`) needs no Pint (core#153,
  core#92). `foundation.units` sent every unit outside its K/°C/Pa/kPa/MPa/bar table to Pint,
  even when the source and the target were the same, so without the `units` extra a loop target
  in kg/h linked to a stream flow in kg/h left a `cheme.control-case` info ("this unit needs
  Pint"), and a gate counting that rule failed or passed depending on the install.
- `cheme process simulate` checks that the mole fractions the simulator returns for each outlet
  sum to 1 within 1e-6, the DEXPI export's tolerance, and warns (`cheme.process-composition-sum`,
  naming the stream and the unit) where they do not (core#130). DWSIM's shortcut column holds
  its key specs without re-closing the other fractions (hda-1: sums from 0.99994 to 1.00017);
  `--fill` wrote them unchecked, and the gap first showed in `cheme validate` on the built
  BFD/PFD. The values are still written and recorded as the simulator returned them; an
  outlet without flow is not checked.
- `cheme layout build` leaves out a P&ID sheet declared `status: planned` that has no file yet,
  as `cheme validate` does, instead of stopping with a `FileNotFoundError` when it recorded the
  sheet's fingerprint in the model's provenance (core#133).
- `cheme validate` checks every reactor after the first `selectivity:` block against its own
  reactions again (core#336). The selectivity rule rebound the flowsheet's reactions by id to a
  list of ids, so a later block or step was checked against no reactions (its conversion,
  equilibrium, pfr and selectivity rules reported nothing, or a selectivity rule reported a key
  that no reaction converts), or validate raised a `TypeError` when a reaction in
  `reactions.yaml` carried a conversion. Every BFD/PFD needs `cheme process build` once (only
  `generator_sha256` changes).
- The thermo property adapter refuses a component outside its package before it flashes, for
  every flash (core#211). A bubble point (the vapour pressure behind `cheme datasheets fill`'s
  NPSH available), the equilibrium ratios, the pressure-entropy and pressure-enthalpy flashes
  and the saturation temperature flashed first and checked the range after, on the package's
  components only, so an aqueous KOH/K2CO3 stream under `air-pr-chemsep` flashed an all-zero
  mixture and reported thermo's internal error ("cannot access local variable 'ys'"). The finding
  now names the component and the nearest package, as the other properties do. Every BFD/PFD
  needs `cheme process build` once (only `generator_sha256` changes).
- The fractions `cheme process propagate` and `cheme process simulate` write for a composition
  sum to 1 within the BFD/PFD export's tolerance (core#418). Each was rounded to six significant
  digits on its own, so a gas of ten components of similar size could sum to 1 +- 1.3e-6, and
  `cheme validate` warned `pydexpi_composition_fractions` on the built BFD and PFD for a value
  nobody may edit (plastic-pyrolysis-1, fcc-1, e-fuels-1, vcm-1, hydrocracking-1). Where rounding
  moves a composition's sum by 1e-6, the fractions with the largest remainders are now rounded
  the other way until the sum is within 5e-7 of the unrounded one; each stays six digits and
  within one unit in its sixth digit of its unrounded value. Every other composition is written
  as before, and a simulator's own closure (core#130) is kept. On this core, `propagate
  --check` reports a composition written by an earlier core that now rounds differently, and
  the streams downstream of it (whose fingerprints cover its values) report
  `cheme.process-calculated-stale`, until `cheme process propagate --fill` (or `simulate
  --fill`) and `cheme process build` are run: on process-library main (21ade47a) 155 warnings
  in 13 of the 15 entries with such a composition (2-ethylhexanol-1 35, e-fuels-1 34, mdi-1
  25, 1-4-butanediol-1 and acrylic-acid-1 11 each, plastic-pyrolysis-1 9, hydrogen-fluoride-1
  7, cement-clinker-1 and vcm-1 5 each, fcc-1 and tert-butanol-1 4 each, bio-ethylene-1 3,
  hydrocracking-1 2; dmf-1 and urea-1 none).
- **TEA for low-volume batch products** (core#456, ADR 0089). The equipment estimate gains
  seven Turton Table A.1 rows, each cross-checked against two open transcriptions: jacketed
  agitated and non-agitated reactors, autoclave, batch crystallizer, tray dryer, plate and
  frame and leaf filters (purchased cost only, refused outside their range). Glass-lined
  vessels, fermenters, Nutsche filter-dryers, centrifuges, chromatography skids and vacuum
  dryers are no longer costed as a plain vessel: they stay uncovered until their quotation is
  given in `estimate/cost-basis.yaml`. A recipe operation may give `operators`; `cheme process
  recipe` reports the operator-hours per batch, and `fixed_opex.labour_per_batch` costs labour
  from them (or given operator-hours) x batches x cost per hour. `fixed_opex.qc_qa` adds QC/QA
  as a share of the operating labour by facility class (chemical: 0.15 ASSUMED from Peters,
  Timmerhaus and West 2003; pharma and biopharma: given with a source). `operation.batch.campaign`
  gives the cost per kg at the product's share of the train's year, bearing the whole train or
  (`campaign_allocation: share`) its share of it.
- **Bioprocess recipe and solutions** (core#457, ADR 0090): a unit procedure's `seed_train:`
  (stages by volume or inoculum ratio, each a sized vessel and a unit of the cycle, inoculating
  the next at its transfer); operations `sterilise` (`sterilise:` in situ on the jacket with the
  vessel's metal, or continuous heat-and-hold; default 121 degC, assumed), `sip` (the empty
  vessel's metal with live steam), `cip` and `inoculate`, with their steam per batch; any
  operation's `uses:` (materials, or solutions made up per batch); `process/solutions.yaml`
  (`cheme/solutions/v1`) and **`cheme process solutions [--json]`**: media, buffers and cleaning
  solutions by molarity, g/L or wt%, expanded to kg and mass and mole fractions
  (`cheme.solutions-*`); LCA consumables' `from_recipe:` globs take the recipe's uses per batch.
- `cheme chemistry estimate SMILES -p ...` (domains/chemistry/estimates.py, ADR 0092): estimated
  properties for molecules no database holds, through thermo and chemicals (extras props and
  chemistry): Joback and Reid 1987 (Tb, Tc, Pc, Vc, ideal-gas dHf and Cp at 298.15-1000 K) and
  Lastovka et al. 2008 (solid Cp). Every value is labelled estimated (ASSUMED) with its method,
  citation and reported accuracy; a molecule outside a method's range is refused (Joback: an
  unassigned atom, a charged or multi-fragment species, more than 20 heavy atoms or 3 O/N/S
  groups, both limits ASSUMED; Lastovka: outside its training set or at or above the melting
  point). Skill `property-retrieval` says when and how to use it.
- Property package `dilute-aqueous-iapws-liquid` (ADR 0092): IAPWS-95 water plus a generic
  solute (ASSUMED additive volume and heat capacity) up to 5 wt% dissolved solutes, liquid only,
  273.16-373.15 K, so `cheme process props --fill` writes density and enthalpy of broths,
  buffers and mother liquors. Benchmarked against IAPWS-95 and Melinder's 13 aqueous solutions
  (density within 4 %, heat capacity within 6 %); used only when `property_method.package`
  names it. New optional field `application_range.max_solute_mass_fraction`; recorded methods
  keep their fingerprints.
- GMP facility utilities (core#460, ADR 0093): `layout/hvac.yaml` rooms take an optional EU GMP
  Annex 1 `grade` or ISO 14644-1 `iso_class` (default air changes from the ASSUMED table
  `data/cleanroom-air.yaml`; grade A gives `flow_m3h`), units an optional
  `outdoor_air_fraction`, `sfp_w_per_m3s` or EN 16798-3 `sfp_category` and `heat_recovery`; new
  model rule `layout-hvac-grade-air-changes`. New `cheme assess facility-utilities` (input
  `lca/facility-utilities.yaml`): fan energy, heating, cooling and humidification of the outdoor
  air from a climate file or degree-hours, WFI (distillation, vapour compression, membranes) and
  clean steam energy, per year and per batch, refused outside the validity ranges
  (`cheme.facility-out-of-range`); `--lca` prints `consumables:` entries for `lca/lca.yaml`. New
  skill `gmp-facility-utilities`.

- A gas fed on demand at constant pressure (ADR 0087, core#454): a `batch.dosing` entry
  `{stream, on_demand: {gas, pressure, kla, henry}}` draws what the liquid takes up,
  `min(kinetic demand, kLa (c* - c_L))` with `c*` from Henry's law; `process reactors`
  gives the gas drawn per hour of charge, its peak rate and the share of the batch the transfer
  limits (`feed_limited_by`); `reactor-hazards` warns `cheme.reactor-hazard-gas-limited`
  and keeps the gas's supply open in the cooling-failure potential; `cheme.process-reactor`
  warns where the stream's flow is not what the batch draws. New example
  `examples/process-hydrogenation` (FIXTURE data). A dose without `on_demand` solves and
  fingerprints as before.

## 1.13.0 (2026-11-19)

Minor release for batch processes. Semi-batch reactors time a dose against the jacket's cooling
and run coupled and one-pot vessels over several batch steps (ADR 0073), and handle an
initiation, a solid phase with a surface rate, a temperature programme or reflux and a
photochemical rate (ADR 0074). A batch's energy balance adds a recipe heat on its stream, the
heat-up apart, a charged solid's heat of solution, agitation, a still's sensible rise and heat
losses, and a dryer's metal (ADR 0075). Crystallizers, washes and dryers carry a solubility
point, check the liquor, model a displacement wash, a second liquid, the dryer's selectivity,
sublimation, cooling and a condenser (ADR 0076). The batch still flashes a charge above its
bubble point (ADR 0077), and batch rectification is qualified against Diwekar's examples and
DWSIM (ADR 0061 amended). Simulator workers share one typed execution and result contract
(ADR 0072; see Breaking for the next major release). Also: the fixes from a bug hunt over the
batch models. Every BFD/PFD needs `cheme process build` once (only `generator_sha256`
changes). Library results are unchanged except the new findings listed under Changed.

### Breaking (next major release, ADR 0072)

- New project-worker results use `cheme/adapter-result/v2` and `completed` for dynamic interval
  completion. Read `execution` and `outcome` instead of assuming `converged` from a completed
  dynamic run. Historical v1 results remain readable; DWSIM/IDAES/props/propagate keep v1.
  Worker failures use `cheme.process-worker`. Existing QSDsan configuration and
  `CHEME_QSDSAN_PYTHON` remain supported. Rerun old worker results to adopt contract-2 fingerprints;
  no historical evidence is rewritten. See `docs/framework/project-workers.md`.

### Added

- Shared typed worker exchange, local Python transport, producer-aware provenance and protected
  measured/molecular publication. Native model inputs are copied and hashed as bytes.
- CSV trajectory metadata, event-side samples, final instantaneous snapshot checks and generic
  outcome/evidence presentation. Failed attempts cannot replace successful stream values.
- Adapter/session extension seam tested without QSDsan or commercial software. Aspen Plus,
  HYSYS and Dymola adapters remain future work; no SDK/COM/remote service was added.
- Run declared QSDsan models with `cheme process simulate` and inspect calculated wastewater stream quantities in their original units.
- Bundled skills and REFERENCE.md brought up to 1.12 and the QSDsan integration: QSDsan
  configuration, refusals and outputs; propagate's `recovery:`, `specs:` and tears beside
  simulate; still refusals, condenser freezing, `heat_up_time` and `separate_phase`; thermal
  screening in the safety skills; flowsheet `recovery:` for specified splits; the
  `adsorption` and `assay` commands, missing CLI flags and unit defaults in REFERENCE.md. No
  behaviour changes.
- Crystallizer, wash and dryer follow-ups of ADRs 0056 and 0057 (ADR 0076, core#183), each
  optional:
  - One solubility point carried to the crystallizer's temperature by `solubility.transfer:
    {heat_of_solution}` (van 't Hoff on the solute's mole fraction, an ideal solution),
    reported as not at the operating conditions (`solubility_transfer`, info
    `cheme.process-crystallizer-transfer`, an unsourced basis while assumed).
  - The liquor a `measured_in: mother_liquor` solubility holds at, `solubility.liquor:
    {mass_fraction, tolerance}`, compared with the solved mother liquor (warning
    `cheme.process-crystallizer-liquor`).
  - A displacement wash on a filter, `solid_separation.wash:` (its own inlet port, `R = (1 -
    E)^n` of the cake's liquor stays, a `wash_filtrate` outlet), with the crystals the wash
    dissolves up to a stated approach to their solubility (`dissolution:`, balanced as a phase
    change) and the wash's time in a recipe `filter` (Ruth's and the wash's on the unwashed
    cake's solid); the recipe vessel of a washed filter holds the slurry or, later, the unwashed
    cake with the wash, the larger of the two, not their sum.
  - A second liquid phase, `second_liquid:`: a filter's cake holds it at its own cake liquid, a
    crystallizer leaves it out of its mother liquor (no `liquor.mass_fraction` of it; with no
    other spectator a pure-solvent solubility, also a carried one, holds there).
  - The dryer's `pressure`, `selectivity: raoult` (the volatiles kept by their vapour
    pressures, found on the least volatile's share, so that a volatile 100 times less volatile
    than the main one still dries to the residual moisture; a split that misses it is refused),
    `sublimation:` (the vapour saturated with a subliming product, its heat in the duty),
    `cooling:` (the product and the vessel cooled after drying) and `condenser:` (a
    flash at the condenser's temperature, its duty, a `condensate` outlet). With `cooling:` or
    `condenser:`, propagate writes the outlets' temperatures, and their duties are compared with
    their energy streams (`cheme.process-dryer-duty`).
  - The model basis: a filter is not sourced while its `wash`, the wash's `dissolution` (and its
    solubility) or its `second_liquid` is assumed, a dryer while its `sublimation`, `cooling`
    or `condenser` is, a crystallizer while its `second_liquid` is (`not sourced: ...` in the
    detail, as a crystallizer's `transfer`); a dryer with `cooling:` or `condenser:` states the
    outlet temperatures propagate writes.
  - A flowsheet without the new fields solves, fingerprints and reports as before. The ten
    library entries with a crystallizer, filter or dryer gave the same results as the base for
    `process propagate --check`, `crystallizers`, `recipe`, `reactors`, `reactor-hazards`,
    `stills`, `streams`, `validate` and `maturity`, to 1e-9 relative; only the generator code
    hash that `cheme.generated-version` names changes (schema.py and model.py are generator
    modules).
- Batch rectification (`still.column`, ADR 0061) qualified against published worked examples
  and DWSIM (core#195, ADR 0061's amendment, `tests/test_batch_rectification.py`): Diwekar,
  Malik and Madhavan's (1987) binary cases (their short-cut's mean distillate within 1.2e-3 at
  constant reflux, their variable-reflux distillate within 0.6 %, their rigorous column's purity
  reproduced by the tests' plate-to-plate reference within 2.3e-3) and Lotter and Diwekar's
  (1997) rectifier; their case 7 and quaternary are not reproducible from the printed inputs (a
  test keeps the quaternary's reason checked). With `CHEME_DWSIM_TESTS=1`, DWSIM's rigorous
  column (NRTL): the shortcut is not purer for benzene-toluene, but up to 0.02 purer for
  methanol-water, whose relative volatility falls towards the top; at the top's relative
  volatility it is never purer. The skills `process-design` and `unit-ops-distillation` now
  say that the shortcut is conservative at a constant relative volatility, and where it varies
  along the column to give `volatility: constant` at its smallest along the column over the
  run (the distillate's where it falls towards the top, the still's at the end of the cut where
  it rises: a plate-to-plate column at alpha = 1.2 + x is leaner than the shortcut at the
  distillate's, 0.653 against 0.784), or to check the column with `cheme process simulate`, one
  stage more and fed above the reboiler (a feed at the reboiler is refused there; DWSIM gives
  the reboiler-fed column's distillate within 1.5e-3). No model change: no library entry's
  result changes.
- The rest of a batch's energy balance (ADR 0075, core#191), each opt-in and in the duty only
  (neither the outlets' nor a tear's fingerprint):
  - a recipe `heat` or `cool` with `temperatures` may name its energy `stream:`; `cheme process
    propagate` writes the content's and the vessel's metal's heat over the batch's hours of
    flows on it (`calculated`, compared where given or assumed), so a heater step's hand duty
    follows the recipe (a scratch copy of potassium-tert-butoxide-1: Q1 25.5655 kW, its hand
    value 25.57 kW); `cheme.recipe-reference` (error), so that no heat is counted twice: a
    stream at no step of the unit, a stream a model writes or a dryer's `energy.port` (its duty
    is compared with the dryer's), and an operation before the run (the next `dose`, `react`
    or `distil`) of a batch or still with `heat_up`, whose duty holds that heat-up and the
    metal's already (a heat after the run is written);
  - `batch.heat_up_port: PORT` (with `heat_up`): the charge's heat-up and the vessel's metal on
    that energy stream (steam), the rest of the model's duty on `energy_port` (cooling water),
    not netted (potassium-tert-butoxide-1 L-11); `process reactors` adds `model_duty.heat_up`;
    the port is in both duties' fingerprint, so a duty written before the port was set (or
    removed) is `cheme.process-calculated-stale`;
  - `batch.heat_of_solution`: a charged solid's integral heat of solution in the isothermal
    duty's term `solution` (methyltriphenylphosphonium-bromide-1 L-8), not in the peak cooling
    duty or the screening;
  - `batch.agitator_power` and `still.agitator_power` (kW): the agitator's heat over the model's
    time, the term `agitation` (potassium-tert-butoxide-1 and tert-butyldimethylsilyl-chloride-1
    L-12), and in the recipe's peak duty for the jacket check; a duty's basis no longer lists
    as left out a term it holds (agitation, a still's heat losses and sensible rise, the
    charged heat of solution);
  - `still.sensible_heat: true` and `still.heat_loss: {ua, ambient_temperature}` (raoult): the
    pot's sensible rise while its bubble point rises and the heat lost over the boil-up, the
    terms `sensible rise` and `heat losses` (with `heat_up_time` they take time too);
  - `vessel_metal: true` on a conversion step in a recipe vessel with `metal_heat_capacity`: the
    metal from its inlets' to its outlets' temperature;
  - a dryer's vessel takes a `heat` or `cool` with `temperatures` (the wet cake before the
    `dry`, at the dryer's `energy.heat_capacity`, the product after it, at the components'
    `liquid_heat_capacity`, timed on its jacket; potassium-tert-butoxide-1 L-6), and its
    recipe vessel's `metal_heat_capacity` is the dryer's metal, heated from the temperature the
    vessel was left at (potassium-tert-butoxide-1 L-5); after a heat or cool before the `dry`
    the dryer heats the wet cake from that operation's end temperature (its heat is the
    operation's; `process crystallizers` reports `recipe_heat`).
- Dosing and vessels (ADR 0073, core#184 part A; `domains/process/dosing.py`):
  - `vessel.jacket.shortest_dosing: true` in `process/recipe.yaml`: `cheme process recipe`
    reports (`dosing`) the shortest dosing of each semi-batch step in the vessel whose peak
    duty the jacket removes at the charge, the dosing schedule stretched in time from the first
    dose's start (the wait before it kept) and the model solved at each trial (bracketed from
    the declared schedule, bisected to 1e-4). The time is from the first dose's start to the
    last dose's end. The model keeps its declared dosing. A coolant not colder than the process
    gives the reason without a run. Vessels coupled by a vent name each other (`coupled`) with
    the pair's shortest dosing, the larger of the two (`pair`). On a scratch copy of
    sodium-azide-1 this is R-102 9.34 h and R-101 2.41 h, so 9.34 h for the pair, against the
    10 h declared (D-010 found 10 h by hand).
  - A unit procedure over several batch or semi-batch steps in one vessel (a one-pot
    sequence, 1.12.0's `cheme.recipe-reference`). The vessel is sized from the largest content
    of any of them, and the jacket is checked against each step's peak at its own charge
    (`vessels[].steps`). Jacket times take the content of the batch step that comes next (with
    no operation `from:` the steps, by the operations' kinds; between the doses and reactions,
    a `cheme.recipe-duration` error), each vented step reports its vent, and `datasheets fill`
    gives each step its own peak duty.
  - `vessel.size_from: steps`: the vessel is sized from what every other step of the unit
    procedure takes in for one batch too (a conversion step adding a second portion). Without
    it, such a step taking in more than the batch is `cheme.recipe-vessel` (warning); in a
    given `vessel.volume`, only where it exceeds the volume times the fill fraction.
  - A `transfer` operation `from:` the semi-batch whose dose takes what the unit makes: that
    dose's time. On a scratch copy of p-toluenesulfonyl-chloride-1 this gives Q101's 4.0 h,
    the hand value.
  - `cheme.process-coupled-dosing`: a semi-batch dose fed by another batch step's vent. A
    warning when it runs on another schedule than the generator's dosing; an info with the
    largest difference between the share of the generator's gas given off and the share
    dosed. `cheme.recipe-coupling` (warning): the two dose operations do not start together
    in one batch. `TankResult.vent_profile` holds the vent's running total. It is in no
    report.
  - `cheme.process-reactor` (warning): a dosed gas that passes through to the vent (a dose
    with `absorbed` below 1, or a vent's inerts) without `ideal_gas` data, whose warming is
    left out of the duty. Until now only the model's note said so; the note stays.
- Semi-batch kinetics beyond one temperature and one liquid (ADR 0074, core#184 part B), each
  opt-in on `batch:`. `initiation: {time, factor, reactions}`: an induction period, the rate laws
  held at `factor` until the reaction initiates; `dosing[].after_initiation` interlocks a dose
  on it; a semi-batch with an initiation also runs the uninitiated scenario (the dosing going on
  into a charge that never initiates, its largest accumulation and worst cooling failure),
  reported by `process reactors` (`tank.initiation`) and `reactor-hazards` (`initiation`,
  `cheme.reactor-hazard-initiation`). `solids: {id: {density, diameter | specific_area}}`
  carries a component as a solid phase (out of the liquid's composition, its Henry solvent and
  the outlet rate `process reactors` reports; a precipitate forming as it reacts; charged alone,
  nothing reacts until the liquid is dosed; one the batch never holds is refused), and
  `rate.basis: surface` with `rate.solid` is a rate per m2 of its shrinking particles (`A_0 (n /
  n_0)^(2/3)`). `program: {points}` moves an isothermal batch's temperature, `heat: reflux`
  holds it at the content's bubble point; their duty adds the content's sensible heat
  (`content`) and takes the doses, the dosed gas passing through (`vent gas`) and a returned
  condensate (`condensate return`) at the temperature each met; the recipe's jacket check takes
  a programme's lowest temperature. A vent's head space follows a programme's temperature (its
  gas expands or contracts, its vapour's share moves; a cooling one draws gas back, #299), and
  the post-reaction runs a programme and a lit lamp on to the batch's end after a reactant is
  used up (core#297's stall waits for them). `rate.form: photochemical` (the quantum yield times the
  photons absorbed) with `light: {power, wavelength, absorber, absorptivity, path_length, on}`
  (Beer-Lambert, CODATA 2022 constants; the light's heat in the duty's `light` term; `process
  reactors` gives no outlet rate for it, the light being the tank's). A vent's peak rate takes
  the initiation's factor and the lamp from the start. `process reactors` adds `solids`,
  `light` and `temperatures` where declared; `cheme.process-reactor` checks the new keys. A
  batch without them solves, propagates and fingerprints as in 1.12.0: the library's batch and
  semi-batch entries' `propagate --check`, `recipe`, `reactors`, `reactor-hazards`, `stills`
  and `crystallizers` (which reports the dryers) output is unchanged (rel 1e-9).
- Batch still (ADR 0077, core#279): `still.flash: true` flashes a charge that enters above its
  bubble point at the still's pressure (the first cut's without a feed) adiabatically and
  differentially to it before the boil-up. The vapour goes to the first cut through the
  condenser (not rectified by a column). The charge cools on its own sensible heat to the
  flashed liquid's bubble point, and the boil-up, its time and its duty start from there, so
  they are credited. The condenser's duty adds a `flash` term. `cheme process stills` reports
  it (`flash`: cut, pressure, temperatures, vapour, heat per batch and year average). It needs
  the charge's temperature and the charged components' `liquid_heat_capacity` and
  `heat_of_vaporization` (a swap's feed-only component needs neither); with the field they
  enter the outlets' fingerprint. A flash outside a charged component's `vapour_pressure`
  range gives a note, as the boil-up does. It is opt-in: a still without it solves, reports and
  fingerprints as before, and the process library's results are unchanged.
  methanesulfonyl-chloride-1's ST101 with it gives the entry's own cross-check (321.1 K, 25.0
  kWh a batch). `schema.py` changed, so every BFD/PFD needs `cheme process build` once (only
  `generator_sha256` changes).

### Internal moves

- `integrations.qsdsan` execution moved to `integrations.workers`; process orchestration moved
  from `simulation.qsdsan` to `simulation.worker_run` and `worker_publication`. QSDsan semantics
  remain in `simulation.qsdsan`. See the framework migration table; no internal alias is kept.

### Changed

- A recipe vessel's `metal_heat_capacity` on a dryer's unit procedure, which 1.12.0 ignored, is
  the dryer's metal (ADR 0075; with the dryer's own `energy.vessel_heat_capacity` too it is an
  error, `cheme.recipe-vessel`); a `heat` or `cool` with `temperatures` in a dryer's vessel,
  which 1.12.0 refused, is timed. No library entry gives either. The process generator's code
  changed (`schema.py`, `model.py`): the example sheets are regenerated, no drawn output
  changes.
- Library effect of ADR 0073 (`process propagate --check`, `recipe`, `reactors`,
  `reactor-hazards`, `stills`, `crystallizers --json` and the process and recipe findings of
  `validate`, on the 17 batch entries of the process library and
  tert-butyldimethylsilyl-chloride-1, `propagate --check` and `validate` on all 106 entries too,
  against the base at rel 1e-9): no number changes. New
  findings only:
  - p-toluenesulfonyl-chloride-1: `cheme.recipe-vessel` (warning). R102 takes in 3.202 m3 per
    batch, more than the 2.044 m3 of the batch steps, 80.04 % of the given 4 m3 vessel: just
    over its fill fraction 0.8 (its L-1 gives the 4 m3 for this portion, 78 % full by the
    entry's own 3.11 m3), so `process recipe` exits 1.
  - sodium-azide-1: `cheme.process-reactor` (warning), MEONO passing R-102 without ideal-gas
    data (its L-9). Also `cheme.process-coupled-dosing` (info): R-102's dose follows R-101's
    gas to within 0.00665 (its L-11).
- The committed example sheets are regenerated for `model.py` (the new rules' call); only
  `generator_sha256` changes.

### Fixed

- `cheme process propagate`: the tear values' fingerprint (`recycle.loop_inputs`) includes the
  recipe's batch size, and the given and assumed values its stream's rate depends on, when a
  still upstream of a tear has an end at a time with a boil-up that takes the recipe's hours of
  flows per batch (ADR 0068). A recipe-only change now makes such a tear stale in
  `stale_fields` and `cheme validate` (core#295). Every other tear keeps its fingerprint. Library:
  no loop in the library has such a still upstream of a tear, so no entry changes
  (`cheme process propagate --check` gives the same findings on the 9 entries with tears).
- `cheme process propagate`: a tear named twice reports its loop problems (a first guess that
  cannot be converted, a loop that does not close) at the entry that is iterated, the first, not
  at the duplicate left out (core#296). Only the finding's line changes; no library entry names
  a tear twice.

- The stirred tank's integrator clipped every running total at zero with the amounts, so an
  endothermic absorption (a positive `vent.heat_of_absorption`, ADR 0071) gave a `-0.0`
  `absorption` heat term and added nothing to the semi-batch's peak cooling duty (#298), and a
  head space that expands (a shrinking liquid, a cooling adiabatic batch) held its
  `expelled_kmol` at zero while it drew gas back, so pad + inflow no longer equalled end +
  expelled and the "drew back more gas from the vent line" note never fired (#299). The same
  clip held an adiabatic batch's vent-condenser duty (`condenser_heat`, the integral) at zero
  while the condenser was warmer than the batch and warmed the gas: a batch starting at 300 K
  with its condenser at 330 K reported 1181 kJ instead of the 757 kJ its closed form gives. Only
  the amounts are clipped now; the vapour's heats, the head space's expelled totals and the
  absorption heat keep their sign. Library results are unchanged: no library entry declares a
  head space or a heat of absorption, and `cheme process reactors --json` is identical to the
  pin's on all 62 entries whose flowsheet has a vent vapour or condenser (process-library
  01ba8b7).

- Recipe (core#301): a heat or cool operation with `temperatures` before the first `dose` or
  `react` now takes the charge's heat capacity and wetted area; before, only a unit procedure
  with a `dose` did, so a plain `reactor: batch` heated up its end content (after the reaction,
  and after a vent took gas off), and its heat-up time, `heats[].content_kJ`, cycle time and
  batches per year were off by C_end/C_charge. It now agrees with the model duty's `heat_up`
  (ADR 0063). A unit procedure with neither a dose nor a react keeps the end's content. Library
  results are unchanged: `cheme process recipe` gives the same JSON on all 13 entries with
  jacket-timed operations (all semi-batches whose first `dose` comes before their first `react`,
  so every heat or cool sits on the same side of it under both rules; two of them cool before
  the dose, and some cool after the react).
- Recipe (core#302): a `cool` (as a `heat` already was) whose `temperatures` start and end at
  the same value is refused by `cheme/recipe/v1` (`cheme.recipe-schema`); before, it passed the
  schema and then failed the whole recipe with "the medium cannot cool the content", leaving no
  cycle time. No library entry has one.

- The crystallizer's recycle no longer refuses a valid steady state at a recycle fraction above
  about 0.999 as "growing without bound (beyond 1000 times the feed)" (#307). A fraction below
  1 always keeps a purge, so its recycle is bounded (at most r / (1 - r) times the feed) and is
  solved whatever its size (0.9995: about 1900 times the feed). Only a recycle of the whole
  filtrate (fraction 1) is checked for growth without bound: every 1000 passes, a component
  whose growth per pass is steady is carried on at that growth for 2,000,000 more passes, and
  the loop is refused only when that component's outflow (evaporated, as crystals or in the
  liquid the cake holds) does not grow with it. The error names that component instead of
  saying that no crystals form and nothing is purged. A steady growth alone is not refused:
  with part of the solvent evaporated, the solute builds up at its feed rate for thousands of
  passes until the liquor saturates, and then converges. KNO3 (100 kg/h in 900 kg/h of water,
  the cake holding 0.1 kg of liquor per kg of crystals, the whole filtrate returned) is now
  solved at 0.05 % of the solvent evaporated and 1 kg/kg (51,705 passes, 95.238 kg/h of
  crystals; refused before) and at 0.1 % and 0.5 kg/kg (21,432 passes, 96.774 kg/h; refused
  before). Library results are unchanged (no library crystallizer declares a mother-liquor
  recycle).
- A crystallizer temperature within the 1e-9 K tolerance below the lowest solubility point gets
  that point's solubility, not the highest temperature's (#308). Library results are unchanged.
- A dryer whose inlet holds none of its volatiles (not listed, or listed at 0) is a dryer
  finding ("nothing to dry") in `cheme process propagate` instead of a crash with a pydantic
  ValidationError (residual moisture 0) or a vapour written with fractions summing to 0 (#309).
  A dryer that evaporates nothing (the residual moisture equals the inlet's) writes its vapour
  of no flow with the inlet's volatile composition. Library results are unchanged.

- The Monte Carlo of a study with one product (`cheme assess lca` with `uncertainty:`) failed
  with a TypeError or KeyError under allocation by `economic`, `energy`, `exergy` or `shares`
  when the product had no price, energy, exergy or share (core#310), and the whole report
  stopped with it. One product takes the whole burden whatever the method, as the
  deterministic allocation already had it. A study that ran before gives the same numbers.
- Brightway backend: a water flow mapped `elementary:` (counted in kg, as every flowsheet
  resource and emission) was refused against its biosphere3 flow in m3
  (`cheme.lca-activity-unit`, core#311), so river, lake, sea, well or cooling water and water
  emitted to air or water had no impacts. The row is now characterised per kg with the
  crosswalk's `per_kg` (0.001 m3 per kg).
- Brightway backend: rows in m2*a (land occupation) and kBq (radioactivity) were refused for
  any biosphere flow, since `square meter-year`, `kilo Becquerel` and `Becquerel` were unknown
  units (core#312); they are characterised as under the factors backend.
- `lca/manifest.json` (and the scenario records' input files) fingerprinted
  `estimate/mto.csv` and the equipment list only when a construction entry read them, not when
  only an equipment-leak estimate counted its valves, flanges or seals from them (core#313).
  They are now fingerprinted whenever the results count from them.
- Library effect: none. Of the 67 LCA studies of the process library (main 34c233d), none uses
  the Brightway backend, none has an equipment-leak estimate (they exclude leaks), and the 12
  with `uncertainty:` give identical outputs on this branch and at 1.12.0 + core#254
  (`lca_report` and every file `cheme assess lca --write` writes, compared byte for byte).

- A batch stopped integrating once its key reactant was used up, although another reaction
  was still running (core#297). The stall test looked at the key's conversion alone, so in
  A -> B -> C the B -> C reaction froze when A ran out, while the batch still reported its full
  time: B came out 100 times too high (4.28e-3 instead of 4.54e-5 kmol with k1 = 10/s,
  k2 = 1e-3/s, 1e4 s), and the extents, heat released and heat terms were wrong with it. The
  stall test now looks at every component's change, so the batch, the plain post-reaction and
  the semi-batch hold after the dosing run to their end while any reaction progresses. A step
  held short (a reactant running out) counts as idle only when its change at its pace over the
  time left would be nothing as well.
- A rate law of zero order in a reactant (or one that leaves a reactant out) kept converting
  after that reactant was used up, and the step-end clip kept what it formed (core#300): 1 kmol
  of A gave 389.65 kmol of B. `rates.rate` now gives 0 while a reactant is absent (without
  `reverse: equilibrium`), the stirred tank treats a used-up reactant as absent rather than as
  its trace, and a batch whose clip would add more than 1e-6 of what was charged and dosed is
  refused ("the balance does not close"). A law of positive order in every reactant changes
  only by the trace it gave a used-up reactant.
  A used-up reactant that is still supplied, by a dose or another reaction, is consumed as fast
  as it comes by a law of zero order in it (or one that leaves it out): such a law runs at that
  supply, not at its full rate or 0 by turns, which held the step size at its 1e-12 s floor
  (core#333 review). A semi-batch dosing A into A + B -> C of rate k c_B at k n_B above the dose
  rate never finished its dosing; it now converts the 1 kmol dosed (extent 1.0). In A -> B
  (first order, k = 1e-3/s), B -> C (zero order in B) a 1000 s batch stopped at 3e-11 s with A
  unconverted while reporting its full time; it now gives A = exp(-1) = 0.368, C = 0.632. A
  batch whose steps keep being taken at that floor over the tolerance is refused ("cannot
  pass") instead of crawling on.
  Library (process-library 51ecc8a, the 19 entries with rate laws, `cheme process reactors
  --json` and `cheme process propagate --fill` against the 0e85885 pin): no entry has
  consecutive reactions that outlive their key, and pvc-1's law of zero order in VCM ends at
  its 90 % conversion target before the VCM runs out, so no published value changes beyond
  round-off (largest relative change 2.8e-6, of a 4e-23 accumulation), except in
  copper-i-chloride-1: the CL2 trace of its recycle loop (mole fraction 1.4e-19 to 2.9e-19 in
  S4, S6, S7, S7A and S17) is now 0.0, which changes the input fingerprints of those streams,
  S9 and Q2 (their values unchanged): `propagate --check` reports them stale until refilled.
- The thermo adapter solves a pure component inside its two-phase region (#314). A (P, S),
  (P, H) or (P, vapour fraction between 0 and 1) flash of a single component failed in thermo's
  FlashVL (division by zero, unbound locals) and was refused, so an expander or compressor
  datasheet of a pure fluid that condenses took the ideal-gas route (pure nitrogen 600 to
  130 kPa(a) from 120 K: 42.4 kJ/kg and 70.96 K, below saturation, instead of 40.8 kJ/kg and
  79.45 K at vapour fraction 0.98). Those flashes of a single component now go to thermo's
  pure-component flasher on the same constants and Peng-Robinson parameters; temperature-pressure
  flashes and saturation points stay on FlashVL. `Adapter.flash_ps` and `flash_ph` return the
  state their flash found instead of a new flash at its temperature and pressure (which for a
  pure component on its saturation line does not fix the vapour fraction), and the polytropic
  steps of `cheme datasheets fill` take each step's entropy from its (P, H) state, not from a
  flash at its temperature and pressure (with the two-phase flash alone, the nitrogen expander
  above at polytropic efficiency 0.95 would have given 231.7 kW instead of about 39 kW).
- Component ids that share a CAS number add up in the thermo adapter and in the stream exergy
  instead of the last one overwriting the others (#315): the mole fractions passed to thermo
  summed to less than 1 and thermo does not normalise them (two nitrogen ids at 0.395 each with
  oxygen 0.21: M 17.79 instead of 28.85 kg/kmol, written by `cheme process props --fill`).
- Library effect of #314 and #315: none. Branch against the pinned CLI on the library's
  `origin/main`, `cheme process props --check` of the eight entries with component ids that
  share a CAS number (carbon-tetrabromide-1, copper-i-chloride-1, kraft-pulp-1,
  methyltriphenylphosphonium-bromide-1, n-bromosuccinimide-1, p-toluenesulfonyl-chloride-1,
  sodium-azide-1, sodium-cyanide-1) gives identical output: each pair is a dissolved and a solid
  id (or, in kraft-pulp-1, never in one stream), and a stream holding the solid is refused (no
  solid phase). `cheme datasheets fill` of the entries with compressor or expander datasheets
  (asu-1, ammonia-1, co2-electrolysis-bpm-1, lng-terminal-1, set to draft) writes identical
  datasheets: their machine powers are given from the simulation or a sizing script.
  `props.py` is a process generator module, so `generator_fingerprint()` changes: every
  BFD/PFD needs `cheme process build` once (only `generator_sha256` changes; the examples are
  rebuilt). The rebuilt examples change the commit hashes of the test repos the viewer's API
  fixtures are made from, so seven fixtures are regenerated (CI's `api-fixtures` artifact:
  `control-separation`, `impact`, `repo`, `repo-issues`, `simulation-failed`, `simulation-run`,
  `simulation-stale`; one commit hash each).
- `cheme process reactor-hazards` no longer understates the MTSR in four cases:
  - a gas-phase batch is closed, at constant volume as the batch model runs it: its dT_ad
    takes the ideal-gas cv (`cp - R`) and the internal energy of reaction `dH - dnu R T`, so it
    matches the model's adiabatic run, about cp/cv (1.4 for a diatomic gas) larger than before
    (#303);
  - an isothermal batch is screened at the temperature the model holds it at (its outlet's
    given or assumed temperature) instead of its charge's (#304);
  - a conversion, equilibrium or gibbs step whose outlet is given or assumed hotter than its
    feed is screened from the larger of the fresh feed at its inlet and the outlet's
    unconverted reactants at the outlet's temperature (without the outlets' composition: the
    fresh feed at that temperature). An adiabatic step's two states agree, so the converted
    share's heat is not counted twice. A plug-flow bed stays at its inlet, where its model
    starts (#305);
  - a CSTR takes each reaction's accumulation from its own limiting reactant, not the first
    reactant of the first reaction for all of them, and its MTSR is the largest
    `T_p + X_ac dT_ad` of one counted reaction (#306). The `X_ac` reported is that
    reaction's; where no counted reaction is exothermic, the largest of a counted reaction,
    not the 0 of one whose reactants the feed lacks.

  Library entries (`process-library` main, branch against the 1.12.0 + #254 pin; no class or
  finding changes, no batch or CSTR entry changes): ammonia-1 R101 MTSR 910.5 -> 1098.4 K
  (T_p 893.2 -> 1083.2 K) and R501 1163.9 -> 1171.7 K; cumene-1 R101 588.8 -> 603.3 K;
  ethylene-1 H101 343.6 -> 1113.2 K and H103 344.5 -> 1113.2 K (endothermic: the MTSR is the
  furnace outlet's temperature); hydrogen-1 R102 893.2 -> 1143.2 K (endothermic);
  methylamines-1 R101 689.9 -> 714.7 K; sulfuric-acid-1 R204 705.27 -> 705.35 K. Reported
  `X_ac`: ammonia-1 R501 1 -> 0.70, methylamines-1 R101 1 -> 0.04, sulfuric-acid-1 R204
  1 -> 0.06, and for the endothermic steps the outlet's unconverted share: ethylene-1 H101
  1 -> 0.30 and H103 1 -> 0.18, hydrogen-1 R102 1 -> 0.25.
- Project-worker `cheme process simulate` (QSDsan): a value JSON writes in exponent form
  (`1e-05`, `2e+16`, trace effluent concentrations) is written as a YAML float (`1.0e-05`)
  instead of refusing the whole `--fill` and `--check` ("cannot be written without changing
  other YAML values") (#316).
- A stale calculated value whose name is also a state field (QSDsan's wastewater `flow` in
  m3/day) is named `calculated.flow` in the stale names (`cheme.process-calculated-stale`, the
  stream table's `stale`), so it no longer marks stale, blanks in the PFD stream table or leaves
  out of the DEXPI export the stream's given `flow`, and a stale state `flow` no longer marks the
  calculated one (#317).
- `cheme serve` fingerprints declared simulation inputs over 5 MB as the CLI does, instead of
  treating them as missing and showing every simulated value and the run stale while
  `simulate --check` reports it current (#318). A project worker's inputs (a long QSDsan
  influent series) are fingerprinted unread since the shared worker path; this covers the other
  simulators' declared inputs, in `/api/simulation` and the stream tables.
- Project-worker `cheme process simulate` (QSDsan) reports the findings the worker returns
  (`cheme.process-worker`, at their level), so `--check` prints a worker warning and exits 1 on
  it (#319).
- Project-worker `--fill` locks `process/simulation-run.lock` with an operating-system lock, released
  when the process ends however it ends: a lock file left by a killed run no longer refuses every
  later fill; a publication still running is refused by name (#320).

Library effect: no published number changes. `props.py` and `build.py` are generator modules, so
every BFD/PFD sheet (the 136 of the library's 68 flowsheets and the examples) needs
`cheme process build` once; only `generator_sha256` changes. No library flowsheet has a
calculated value named like a state field, and `processes/wwtp-a2o`, the only QSDsan entry,
publishes no QSDsan values yet.

Where two of this release's features meet (none of these was in 1.12.0; no library entry uses
both sides of any, and the library gives the same results):

- The shortest dosing (ADR 0073) counts a batch's `agitator_power` (ADR 0075) in its peak duty,
  as the jacket check does. It left it out, so the shortest dosing it reported was too short:
  with 20 kW on a vessel whose jacket removes 302 kW, 0.414 h, where the peak with the
  agitator is about 322 kW.
- A dose with `after_initiation` (ADR 0074) is dosed from the initiation on in the shortest
  dosing: the wait is no dosing time, and the reported shortest dosing is the stretched model's
  own (with a 0.5 h initiation and a 1 h dose: declared 1 h and shortest 2.068 h, not 1.5 h and
  3.102 h). The coupled-dosing check (`cheme.process-coupled-dosing`) compares the absorber's
  and the generator's doses where the model doses them: it warned on an absorber dosed in the
  generator's shifted window and passed one dosed in the unshifted one.
- A recipe `heat` or `cool` after the `dry` in a dryer's vessel and the dryer's
  `cooling.product_temperature` both cooled the dried product, counted twice with no finding:
  now a `cheme.recipe-vessel` error, and the dryer's cooling lists it as missing.
- The recipe vessel's metal of a dryer (ADR 0075) with no heat or cool in its procedure is heated
  from the wet cake's temperature, as documented, not from the dryer's
  `cooling.vessel_temperature`, which the merge had taken (the cooling does not cool that metal
  back to it); the dryer's basis text says which start it took.
- A vessel holding a batch step and a filter with a displacement wash (ADR 0076) takes the
  filter's content as the slurry or the cake with the wash, the larger, in its intake of the
  other steps (`cheme.recipe-vessel`, `size_from: steps`), as its own content does, not their
  sum.
- The `separation-method-selection` skill no longer says a vessel holds at most one batch or
  semi-batch step (ADR 0073).

Where this release's features meet the fixes above (none of these was in 1.12.0; no library
entry uses both sides of any, and the library gives the same results):

- A batch's initiation factor or an unlit lamp (ADR 0074) scales the extents core#300's limit
  on a used-up reactant balances against its supply. It multiplied the extents after that
  limit, so a dose of a reactant a zero-order law uses up was taken as consumed in full while
  only the factor's share of it reacted: dosing 1 kmol A into A -> B (zero order, k V above
  the dose rate) held at a factor 0.1 for the whole dosing gave 0.55 kmol B and lost the rest
  of the A; it now gives 1.0 kmol B, as it does held at 0.01 until it initiates mid-dosing
  (0.7525 before).
- A recipe `heat` or `cool` with `temperatures` and a `stream:` (ADR 0075) writes the heat of
  the content its jacket time takes: core#301's charge before the first `dose` or `react`. A
  plain batch's heat-up before `react` was written at its end content (1 kmol/h of C where its
  jacket time and `heats[].content_kJ` took the 2 kmol/h charged).
- `cheme process reactor-hazards` screens a batch with a temperature `program` (ADR 0074) from
  the programme's first point, where its model starts, all charged, and one at `heat: reflux`
  from its charge's bubble point at the inlet's pressure (its temperature where the volatility
  data are lacking), each with a note. With core#304 a programme's batch was screened at its
  outlet's temperature, the programme's end, and a reflux batch, like a programme's before,
  at its charge's temperature.
- A dryer with a `condenser:` and a `condensate` outlet (ADR 0076) whose cake evaporates
  nothing, or whose condenser condenses all of the vapour or none, writes the outlet of no
  flow at the inlet's volatile composition, as core#309 writes the vapour; propagate stopped
  with a ValidationError on the condensate's empty composition.

## 1.12.0 (2026-11-13)

Minor release for batch processes. The batch still handles components in a phase of their own,
a cut's own pressure and boil-up, the heat-up time and an end at a temperature, and refuses an
end it cannot reach before it boils dry (ADR 0068). The thermal screening covers every dose's
accumulation, the largest gas release over the batch, the content's bubble point as an MTT and
consecutive reactions (ADR 0069). `cheme process propagate` solves feeds and splits for design
specifications and solves component separators from their recoveries (ADR 0070). Gas-liquid
batches get inerts, a head space, an inert sweep, degassing, the heat of absorption and a
freezing check of the vent condenser (ADR 0071). Also: feos (PC-SAFT) as an optional property
backend (ADR 0064), and a generator fingerprint that covers the stale-field data (ADR 0067).
Every BFD/PFD needs `cheme process build` once (only `generator_sha256` changes). Library
results are unchanged except the vent ratios that `cheme.reactor-hazard-vent` quotes, listed
under Changed.

### Added

- feos (PC-SAFT) as an optional property backend, extra `saft` (`feos==0.10.5`, ADR 0064), and
  its first property package, `water-methanol-pcsaft-liquid`: liquid density of water,
  methanol and their mixtures (Esper et al. 2023 parameters, Rehner et al. 2023 `k_ij`, the
  records shipped in `thermodynamics/data/feos/` with feos's licences). It is benchmarked within
  1 % against the reference equations of state and measured densities (Coquelet et al. 2005,
  Safarov et al. 2004) in `tests/test_property_packages_pcsaft.py`: methanol 240 to 420 K, pure
  water 360 to 550 K, mixtures to 420 K with water up to mole fraction 0.75 (0.64 below
  323.15 K). A state is liquid at 1.2 times PC-SAFT's bubble pressure or above, nearer only with
  its phase given or assumed `liquid`; enthalpy (whose excess the model gets the wrong sign),
  exergy, VLE and viscosity are not claimed. Water-methanol liquid streams were refused before.
- `props.adapter_for(process)`, the adapter of the process's package (thermo or feos), used by
  `cheme process props` and the datasheet fill; `Package.enthalpy` and a `Result.enthalpy` of
  None for a package that claims no enthalpy (an exchanger duty from it is refused:
  `cheme.datasheet-fill-property-unsupported`).
- Batch still (ADR 0068, core#182): `still.separate_phase: [ids]`, components in a phase of their
  own (a suspended solid, a salt, an immiscible non-volatile liquid) left out of the liquid's mole
  fractions for Raoult's law, the residue end and a column; `cuts[].pressure` and `cuts[].boilup`, a
  cut's own pressure and boil-up (a vacuum ramp in steps, a forerun the vacuum pump limits), with a
  note where the still steps to the new bubble point; a boil-up in `m3/h`, the vapour's volume at
  the still's temperature and pressure; `still.heat_up_time: true`, the heat-up of the charge, a
  swap's feed and the vessel's metal (ADR 0063) timed at the still's own boil-up's heat input (a
  cut's own boil-up, a forerun the vacuum pump limits, does not slow it; every cut with its own: the
  mean over the boil-up), in `cheme process stills` (`heat_up_time_h`, `time_h`) and in a recipe
  `distil` operation `from:` the still (the metal timed to the still's first bubble point even where
  a vacuum ramp ends it colder; `heat_up_time` is in neither the outlets' nor a tear's fingerprint).
  A still's own `boilup` that every cut replaces (no feed) is not used: it is not checked, and it
  does not make an end at a time circular with the recipe's batch size. A still that uses none of
  them dumps, fingerprints and solves as before.
- Thermal screening beyond the largest reaction (`cheme process reactor-hazards`, ADR 0069,
  core#178; `domains/safety/reaction_network.py`):
  - `hazard.potential: network`: dT_ad and the MTSR (every step, the profile, the worst moment)
    from the counted reactions as a network, the largest heat forward extents of them together
    release from the content (a linear programme, simplex with Bland's rule): a consecutive
    reaction on a product adds its heat (copper(I) chloride: 46.0 K against the chlorination's
    36.9 K). A batch or semi-batch with a consecutive pair among its counted reactions reports
    it without the choice (JSON `network`, a text line, a note where it is above the largest
    single reaction's MTSR). With a counted reaction's heat unknown and the known ones
    releasing no heat together, the network leaves dT_ad, the MTSR and the class unset (named
    under `-missing`), as without it.
  - A semi-batch's accumulation of each dosed reactant and the share of it the reactions can
    still consume (JSON `accumulations`: `max`, `time_s`, `reactive_max`, `reactive_time_s`;
    with more than one dosed reactant, or where a deliberate excess is not reactive).
  - A vented semi-batch's largest gas release over the batch (`gas_release.largest_over_batch`:
    every step's content at its own MTSR, with the liquid's vapour, by component, and its ratio
    to the vent capacity; the vapour at most what the reactions' heat there evaporates,
    `heat_limited`), and a content boiling at the MTSR its boil-up at its bubble point
    (`gas_release.boil_up`: the reactions' heat there over the vapour's latent heat, kmol/s and
    m3/h).
  - The dosed, dissolved and vented gases held in the liquid a cooling failure can release, at
    their largest over the batch, kg per batch, with their boiling point against the MTSR and
    what the gas release strips of them (JSON `dissolved_release`; new rule
    `cheme.reactor-hazard-dissolved`, info).
  - `hazard.mtt_from: bubble-point`: the MTT from the content's bubble point at the vessel's
    pressure (Raoult's law over the components' `vapour_pressure`, else `normal_boiling_point`
    and `heat_of_vaporization`), the lower of the worst moment's content and that after the
    cooling failure (JSON `bubble_point`); a product boiling below `T_p` (a gas formed in a
    closed vessel) does not boil there, as the default MTT leaves it out.
  - `stirred_tank.extent_rates` and `vent_gas_rates` (the rates for many contents, the mixture
    built once); `CoolingPoint.heats` and `.capacity`, `TankResult.dosed_reactants`.
- Design specifications in `cheme process propagate` (`specs:` in `process/flowsheet.yaml`, ADR
  0070, core#181 part 2): a feed stream's flow (with the feeds that follow it at fixed ratios,
  `with:`, so charge ratios are kept) or a splitter outlet's fraction adjusted until a stream
  target is met: a flow, an annual amount (default hours: the recipe's `hours_per_year`), a
  ratio to another stream or component, or a component's fraction. They are solved together
  with the tears of ADR 0060 by Newton's method with Broyden's update. The adjusted flows are
  `calculated` (source `spec <id> (...)`) and fingerprinted on the specs and their upstream
  inputs. `cheme.process-design-spec` (propagate) reports each spec met (info) or not met
  (warning: target independent of its variable, beyond the bounds, no value, not met in the
  iterations; nothing that depends on them is then written); `cheme.process-spec` (validate)
  lists specs that cannot be solved as declared. On a scratch copy of the library's
  potassium-tert-butoxide-1, the make-up holding the charge ratio and the feed for 1000 t/a
  converge with the 0.995-gain alcohol loop in 3 iterations (8 sweeps), where Wegstein took 156
  iterations for the loop alone with the make-up tuned by hand.
- Component separators solved from their specified split (`recovery:` on a block or step, ADR
  0070, core#181 part 3): per outlet port, the share of each component's inlet flow, one outlet
  left out for the rest. Propagate writes the outlets' flows and compositions; such a separator
  was only checked before. `cheme.process-recovery` (validate) checks the declaration.
- `recipe.batch_for_rate`: the batch size whose cycle makes a rate, `batch = rate x
  cycle(batch)`, with the cycle's dependence on the batch (jacket, dosing, still, filter and
  dryer times); each secant step stays within a factor 2 of the batches tried, so a rate the
  recipe cannot make does not extrapolate to a batch its units cannot run.
- `examples/process-design-spec`: an isomerisation loop with a component separator, its fresh
  feed solved for 8000 t/a of isobutane and its purge for 10 wt% propane in the reactor feed,
  against the closed form (`tests/test_design_spec.py`).
- Gas-liquid batch (ADR 0071, core#179): `batch.vent.inerts` (gases that never dissolve: a
  dose's share passes straight through to the vent, carrying the liquid's vapour; a vent of a
  sweep alone needs no `components`), `batch.vent.head_space: {stream, provenance}` (the
  vessel's head space padded by an inlet of inerts; it expels its gas, vapour-laden, as a dose
  displaces it, the vapour pressure rises or it warms, and its gas left at the end leaves by
  the vent), `batch.vent.vapour.henry` (a dissolved gas without a vapour pressure degasses at
  Henry's law and passes the vent condenser), so an inert sweep or purge degasses a dissolved,
  unreacted charge or dose; `batch.vent.heat_of_absorption` (released by a formed gas's
  dissolved share, the duty's term `absorption`; taken back by a degassing gas); a component's
  `melting_point` and the rule `cheme.process-condenser-freezing` (warning: a vent condenser's
  outlet or its coolant's supply below a condensate's melting point; a batch still's condenser,
  its `condenser_port` coolant's supply below the melting point of a component its distillate
  carries at 1 mol% or more; a cooler block that condenses is not checked). `process reactors` adds
  the head space (`vent.head_space`); `reactor-hazards` leaves inerts and the pad out of the
  content, gives a vent of inerts only no formed-gas release at the MTSR (a content boiling at
  the MTSR still reports its boil-up, `gas_release.boils` and `boil_up`, ADR 0069), and takes a
  `vapour.henry` gas at `H x / P` in the gas release, as a dissolved gas (dosed or not) left out
  of the default MTT and the bubble point whatever its share or boiling point, named in
  `mtt_left_out` and `dissolved_release` with or without a `normal_boiling_point`; a boil-up
  at the MTSR that carries it asks for its `vent.heat_of_absorption` (its heat of desorption,
  its latent heat there), not its `heat_of_vaporization`, and one whose vapour's latent heat
  is not positive (an endothermic absorption, a positive `heat_of_absorption`, outweighing the
  liquids') is left unsized with `missing` saying why, not a negative boil-up;
  `cheme.process-reactor`
  checks the inerts, the pad and the degassing gases. Shown on scratch copies of
  acetyl-chloride-1 (L-3: the head space as the vapour's carrier) and
  methyltriphenylphosphonium-bromide-1 (L-3: the nitrogen sweep stripping the methyl bromide).
  A vent without the new keys solves, propagates and fingerprints as in 1.11.0 (the library's
  fifteen batch entries' streams unchanged); its `reactor-hazards` output changes only as ADR
  0069 above describes.

### Fixed

- An end at a temperature failed with "the still boils dry before its end" for some
  temperatures between two that solved (core#198): the integrator re-tested the stop at the
  state its bisection had found, and the bubble point, converged there from another guess, could
  fall about 1e-9 K short. A step whose stop is found now ends there. A still that solved
  before gives the same cut within the bubble point's tolerance.
- A component at zero amount in a still's charge and feed needs no vapour pressure (core#214):
  `cheme validate` asked one of a component an inlet's template lists before propagate (an
  error that stopped the plant); it is now an info finding (`cheme.process-still`), and the
  still asks volatility data only of a component its charge holds.
- A batch column still that runs near empty before an end at a time no longer hangs: its error
  control kept the step far above the boils-dry floor, so it crept on without end (1.11.0 hung
  on the batch-rectification example with its product cut ended at 10 h, which the still never
  reaches: it boils dry at about 2.5016 h, 99.835 % distilled). An end past the most its value
  can still rise before the still boils dry is refused at the first step that shows it ("boils
  dry before its end", naming the volatile kmol left): a share distilled by the volatile
  content left (by mole, or its mass), a time by the volatile kmol left times the most s per
  kmol of any vapour of them (the largest latent heat for kW, the heaviest for kg/h, 2000 K
  for m3/h) at the highest reflux, a purity by the cut's key over the cut and all the other
  volatile content left (a floor that rises from 0 as the cut fills, so a purity end below it
  is refused only once the floor passes it: an end at 0.5 ACCL there with 5 % distilled,
  before only by the pace check below, after 34040 steps and some 90 s). No step towards
  an end within that bound changes. A reachable end the integration only crawls towards is
  checked after 500 steps in a row that each boil off less than 1e-6 of the charge: if at
  that run's pace (in kmol boiled up, or in the end's own measure, from the run's first step)
  the end is not reached within 10^6 steps, the boil-up stalls
  (`cheme.process-still-unsolved`, with the hint to end the cut earlier; 2.495 h there, which
  1.11.0 did not solve in 15 minutes, after 55492 steps and 2 to 3 minutes), and no phase
  takes more than 10^6 steps. A run in which a volatile component falls 1000-fold is progress,
  and an amount below 1e-100 of the charge and feed is gone: a light key a forerun strips to
  traces, which the column enriches and which held the explicit step at its stability limit
  until it underflowed, no longer stalls the next cut. Slow tails solve as in 1.11.0, to the
  same steps: 2.492 h there in 33116 steps (81 s), 99.7 % distilled in 45414 (114 s), 2.493 h
  in 255217 (10 minutes), and a cut that begins in the tail (an offcut to 8964 s after a
  product cut to 8962.5 s).

### Changed

- The committed example sheets are regenerated: the generator code fingerprint covers
  `props.py`, and `schema.py` (changed by ADRs 0068 to 0071) and `model.py` (changed by ADRs
  0070 and 0071); no drawn output changes.
- The generator fingerprint (`generator_sha256`) also covers the fields a BFD/PFD can leave
  blank as stale: what `cheme process propagate` and `cheme process simulate` write and the
  source their values carry (`propagate.WRITTEN` and `SOURCE`, `simulation.translate.WRITTEN`
  and `SOURCE`), hashed by value (ADR 0067, core#202). Adding or removing such a field marks
  the sheets `cheme.generated-version`; editing the code that derives the values or decides
  whether one is stale (`propagate.py`, `recycle.py`, `duties.py`, `simulation/translate.py`)
  still does not, so as not to mark every library sheet outdated on each such edit. The
  fingerprint changes with this release: every BFD/PFD needs `cheme process build` once (only
  the `generator_sha256` in its provenance comment changes); the core examples and the viewer's
  API fixtures are regenerated.
- 1.11.0 said that editing the stream table marks the sheets outdated. That holds for
  `pfd_sheet.py`, which draws the table (and the finding is `cheme.generated-version`), not for
  the code above that decides which of its values are stale. `cheme validate` does not catch
  such a change either, since it rebuilds generated P&IDs, not BFD/PFD sheets; `cheme process
  build` does, and says "written" for a sheet it changed.
- The default MTT counts a product a counted reaction forms in the liquid (at least 5 % of it
  once that reaction ran to completion, a vented product with the share the liquid keeps,
  boiling at or above `T_p`; ADR 0069): a fix where the product boils lowest (acetyl chloride's
  324.1 K, not PCl3's 349.1 K; benzoyl chloride's 471.0 K, not benzotrichloride's). No core
  example or library entry changes its MTT: where a product boils lowest, they set `hazard.mtt`
  by hand.
- `cheme.reactor-hazard-vent` of a vented semi-batch compares the larger of the gas release at
  the MTSR and the largest over the batch with `hazard.vent_capacity`, and names the latter
  where it is larger (a fix: the release at the highest MTSR can be the smallest; none of the
  library's entries changes level, the ratio quoted rises for p-toluenesulfonyl-chloride-1
  R101 0.40 -> 0.97 and Q101 0.08 -> 0.09, sodium-azide-1 R101 0.59 -> 0.89,
  potassium-tert-butoxide-1 R101 0.67 -> 0.90 (the vapour of the early dosing), benzyl-bromide-1
  0.66 -> 0.74, acetyl-chloride-1 0.008 -> 0.62, di-tert-butyl-dicarbonate-1 0 -> 0.49 and
  benzoyl-chloride-1 0.825 -> 0.826), its hint then naming the largest release over the batch
  rather than the release at the MTSR. A content boiling at the MTSR names its boil-up in the
  finding and the note.
- `cheme.recipe-basis` (warning, unchanged level and rule) now names the batch size that closes
  the recipe at the flowsheet's rate, with its cycle, or, when the cycle grows about as fast as
  the batch, the most the batches tried made; its hint mentions a design specification. A plant
  without a basis mismatch reports as before. Every other plant without `specs:` or
  `recovery:` solves and fingerprints as without ADR 0070 (both fields are left out of a model
  dump when absent).
- ADR 0062's acetyl-chloride-1 figure is per acetyl chloride formed (0.0006 %), not per kmol
  of the reaction's extent (0.0019 %).

## 1.11.0 (2026-11-06)

Minor release: lighter generated sheets and off-page connectors on the sheet edge. `cheme process
build` writes the BFD and PFD without indentation, about half the bytes for the same drawing
(generator 7, ADR 0048), and `cheme fmt` leaves a generated sheet as built. A new drawing lint,
`cheme.offpage-not-on-edge`, flags an off-page connector to another sheet or the battery limit
that is not on an edge of the drawing area, and the `drawing-clean` gate fails on it (ADR 0049).
Every BFD/PFD needs `cheme process build` once (generator 7). A plant that lists the
`drawing-clean` rules in `checks/checks.yaml` gets the new rule only once it adds it.

### Added

- Drawing lint: `cheme.offpage-not-on-edge` (warning, ADR 0049), an off-page connector to
  another sheet or the battery limit that does not sit on an edge of the drawing area (the
  inside of the border down to the title block's top): within 10 mm of it, or 35 mm with nothing
  else drawn between it and the edge (a header sheet's row of connectors under their notes).
  An open end drawn with the same DEXPI classes, whose note says atm., vent, drain or hose and
  names no system it goes into (header, flare, closed drain, drum, ...), no sheet and no B/L,
  may stay by its valve (without a note: its id says atm). The hint gives the `cheme move ID
  --offset=DX,DY` onto the nearest edge. On the process library's 26 asu-1, hda-1 and ammonia-1
  sheets it finds the five connectors still off the edges, all on asu-1 P-04.

### Changed

- The `drawing-clean` gate also fails on `cheme.offpage-not-on-edge`; add it to an existing
  plant's `checks/checks.yaml` to get it. The template's example generator draws its off-page
  connectors on the right edge.
- `cheme process build` writes the BFD and PFD without indentation (ADR 0048; generator 7:
  every BFD/PFD needs `cheme process build`): the same tree, model and rendering, 44 to 48 %
  fewer bytes (process library methanol-1 PFD 1.72 to 0.90 MB, ammonia-1 7.53 to 3.92 MB).
  The generator fingerprint now also covers `pfd_sheet.py`, `symbols.py` and the ISO shapes,
  so editing the stream table or a symbol marks the sheets outdated.
  `cheme fmt` (also with paths, `--check` and `cheme run --fmt`) leaves such a generated sheet
  as built and says "generated, not formatted (cheme process build)", so formatting a freshly
  built BFD/PFD is no edit (`cheme.generated-edited`).

## 1.10.0 (2026-11-06)

Minor release: batch distillation, vent vapour and the heats a batch model left out. A batch
still takes a rectifying column on Diwekar's shortcut over Fenske-Underwood-Gilliland
(`still.column`, constant reflux or constant distillate, a `purity` end), and writes its
condenser's duty on its own stream (ADR 0061). A batch vent carries the liquid's volatile
components (`vent.vapour`), through an optional partial vent condenser on its own energy stream
that returns the condensate, with a Henry split of a formed gas (ADR 0062). A dose's heat of
solution or mixing (`heat_of_solution`), the charge's heat-up (`batch.heat_up`,
`still.heat_up`) and a recipe vessel's metal (`vessel.metal_heat_capacity`) enter the models'
duties, the jacket times and the screening's dT_ad (ADR 0063). A plant that uses none of the new
fields solves, reports and fingerprints as in 1.9.0; every BFD/PFD needs `cheme process build`
once (the process generator's code changed; the drawn sheets do not).

### Added

- Batch rectification (ADR 0061, #173): a column on the batch still, on Diwekar's shortcut
  batch column over core's Fenske-Underwood-Gilliland.
  - `still.column: {stages | minimum_reflux_factor, reflux: constant | constant_distillate,
    ratio, distillate: {key, mole_fraction}, maximum_ratio, heavy_key}`: at each point of the
    still's path the distillate from Hengstebeck-Geddes at the Fenske index, Underwood's minimum
    reflux with the still's liquid as the feed and Gilliland (Molokanov) between them; a
    constant reflux ratio, or a reflux that rises to hold the distillate up to `maximum_ratio`;
    `minimum_reflux_factor` designs the stages at the start. `(R + 1)` moles boil up per mole
    distilled, so the boil-up time and the reboiler's energy follow the reflux. One stage is
    Rayleigh's still, an infinite reflux the Fenske limit.
  - A `purity: {key, fraction}` end (with `basis: mole | mass`), for any still: a cut collected
    until its mean share of the key falls to its specification.
  - The condenser's duty on its own energy stream (`still.condenser_port`, by default a
    column's one heat stream out), written by `cheme process propagate` beside the reboiler's
    (a column's one heat stream in, or `energy_port`), `calculated`, compared where given. A
    library entry's typed reflux share of the reboiler (acetyl-chloride-1 Q7,
    benzoyl-chloride-1 Q6) and its column's specified split go.
  - `cheme process stills`: model `batch rectification`, basis `batch-shortcut` (predictive),
    the column's stages and reflux (start, end, profile, the design at the start), each cut's
    mass fractions and recovery, the condenser's duty. `cheme.process-still` checks the column's
    keys, the purity key and the condenser port.
  - `duties.still_condenser_target` and `still_condenser_duty`: the still's condenser takes
    the boil-up's latent heat only (the distillate and the reflux), never the charge's heat-up
    or the vessel's metal of ADR 0063, which stay in the pot.
  - `examples/process-batch-rectification`: crude acetyl chloride through 10 stages at constant
    distillate, a 99.8 wt% product cut at 99.4 % recovery, an off-cut and the residue, with the
    boil-up time the recipe takes and the reboiler's and condenser's duties.
  - Without a named key the column takes its keys at each point (the most volatile component
    above 1 % of the still's vapour and the next less volatile one), and a lighter trace takes
    at most `(R + 1)` times its share of the still's vapour: a main cut after a forerun is
    predicted on its own pair.
  - Qualified against Rayleigh (one stage), the Fenske limit, Underwood's binary closed form,
    the constant-distillate balance and rigorous plate-to-plate binary and ternary columns
    (a forerun then a main cut), which the shortcut never exceeds in purity
    (`tests/test_batch_rectification.py`). Diwekar's published examples and a DWSIM bound are
    deferred (#195).
- A batch's vent carries the liquid's vapour, with a partial vent condenser and a dissolved-gas
  split (ADR 0062, #179), each a new optional key of `batch.vent`:
  - `vapour: {components, activity, source}`: the gas leaves the vessel saturated with the
    liquid's volatile components at its temperature and pressure (Raoult with their Antoine
    `vapour_pressure`, an ideal liquid unless `activity` gives sourced constants), integrated
    with the batch: the vapour leaves the liquid, its `heat_of_vaporization` cools the content
    (adiabatic) or is a `vent vapour` term of the isothermal model duty (ADR 0059); a content
    at its boiling point is refused.
  - `condenser: {temperature, returns, energy_port, provenance, source}`: a partial condenser
    on the vent, one flash at its outlet temperature with the vent's gases as inerts; the gas
    past it leaves saturated there, at that temperature, the condensate returns to the vessel
    (`condensate return` term) or leaves by a third outlet stream (`returns: STREAM`); its
    duty is written `calculated` on the energy stream at its `energy_port` (ADR 0059), never
    the step's own heat stream. It is a different condenser from a batch still's (ADR 0061,
    `still.condenser_port`): `duties.vent_condenser_port`, `vent_condenser_target` and
    `vent_condenser_duty` against `still_condenser_target` and `still_condenser_duty`.
  - `henry: {gas: {points: [[K, kPa]]}}`: the share of a vent gas that stays dissolved from its
    Henry constant (the liquid at the end saturated at the gas's partial pressure), instead of a
    `fraction`, which stays the fallback for a gas without data.
  - `process reactors` reports the vapour carried off, the condensate, the vent's temperature,
    the condenser's duty on its stream and each gas's solubility; `process recipe` gives the
    vent's m3/h at the condenser's temperature; `process reactor-hazards` takes the gas release
    at the MTSR with the liquid's vapour (`vapour_share`, `noncondensable_m3_h`,
    `formed_m3_with_vapour`; `formed_kmol` and `formed_m3` stay the non-condensables), and a
    content that boils at the MTSR (`boils`) is a `cheme.reactor-hazard-vent` warning;
    `cheme.process-reactor` checks the vapour's components, templates, the condensate stream,
    the condenser's energy port and that the condenser is below the vessel's temperature
    (an isothermal batch's: its liquid outlet's given temperature, which the model holds it at,
    else its charge's; an adiabatic batch's charge's, where it starts).
  - Addresses #179 items 1 and 3. Item 2 (degassing a dissolved dose or charge, sodium-azide-1
    L-2, methyltriphenylphosphonium-bromide-1 L-3), item 4 (heat of absorption) and item 5 stay
    open, as does a displaced head space or sweep gas as the vapour's carrier
    (acetyl-chloride-1 L-3 keeps its hand estimate).
- Heats of solution and mixing, the charge's heat-up and the vessel's metal in the batch
  energy (ADR 0063, #191). Each is opted in by a new field, left out of the dump when not
  given.
  - `batch.dosing[].heat_of_solution: {values: {component: kJ/kmol}, provenance, source}`:
    the integral heat of solution, dilution or mixing (J/mol) of a dosed liquid or gas (its
    absorbed share), negative when it releases heat. The semi-batch releases it at the dose's
    rate: in the adiabatic balance, the peak cooling duty (so the recipe's jacket check) and the
    model duty's new term `solution`. `process reactor-hazards` counts it in dT_ad
    (`heat_of_solution`, a note) and not in the MTSR: it is released as the dose mixes in, so
    nothing of it is accumulated when a cooling failure stops the dosing. The heats of the
    reactions consuming a dissolved gas are then on the dissolved basis. `cheme.process-reactor`:
    an undeclared component (error), one the dose does not carry (warning). A dosed component
    the vent's vapour (ADR 0062) takes off the liquid takes its heat of solution back as it
    leaves (what passes the condenser when its condensate returns, else all the gas carries),
    in the adiabatic balance and in `solution`, which is then the heat of what stays dissolved
    or reacts; a component also charged takes back the mean over all of it that entered.
  - `batch.heat_up: true` (isothermal batch or semi-batch) and `still.heat_up: true`
    (volatility raoult): the charge heated from its inlet temperature to the batch's, or to its
    bubble point, as the duty's term `charge heat-up`, and a solvent swap's feed warmed to the
    still's temperature as it mixes in (`feed heat-up`); `process stills` shows the duty's
    terms, the heat-up per batch and the whole energy per batch on the duty's basis
    (`total_energy_kWh_per_batch`), and its assumptions say what the duty holds. With a column
    (ADR 0061) the heat-up and the vessel's metal are the reboiler's, never the condenser's,
    which stays the boil-up's latent heat (the column's assumptions say so). `heat_up` and
    an isothermal batch's heats of solution change only the duty: no outlet or recycle tear
    goes stale on them, nor on a still's `condenser_port` or a vent condenser's `energy_port`
    (they pick only the stream a duty is written on).
  - `vessel.metal_heat_capacity: kJ/K` on a recipe unit procedure's vessel: in the `heat` and
    `cool` jacket times (`C + C_m`), and as the term `vessel metal` of each model in the vessel
    that changes the content's temperature; the metal follows the content (a batch with
    `heat_up` from its charge's temperature, none without it; a still from its bubble point to
    its end temperature, from its charge's with `heat_up`, or from its bubble point when the
    charge enters at or above it; a crystallizer from its feed's; `process crystallizers` shows
    it). A still at constant volatility models no temperature: its duty stays the boil-up's,
    the metal left out and its basis saying so.
  - `process recipe` reports the heat of each `heat` or `cool` operation with `temperatures` in
    a vessel with metal (`heats`: the content's and the metal's kJ per batch, the mean and the
    year-average kW). A recipe without metal has no `heats` in its JSON.
  - A unit procedure holding a still may give a `vessel`, sized from what its steps take in or
    its `volume` (no jacket check); 1.9.0 refused it as `cheme.recipe-reference`.
  - `stirred_tank.Dose.solution`, `solution_by`, `duty_only` and `outlet_temperature`, `TankResult.charge_temperature`,
    `StillResult.heat_up`, `feed_heat_up` and `fed_temperature`, `recipe.HeatResult`,
    `metal_of` and `vessel_metal`, `duties.with_metal` and `ModelDuty.inputs`; the duty
    functions take the process and case for the metal.
- Unchanged: a plant that uses none of the new keys of ADR 0061 (`still.column`, `purity`,
  `still.condenser_port`), ADR 0062 (`batch.vent.vapour`, `condenser`, `henry`) and ADR 0063
  (`heat_of_solution`, `heat_up`, `metal_heat_capacity`) solves, reports and fingerprints as in
  1.9.0; each key changes only the models that use it (the library's six stills on scratch
  copies: `process stills --json` and `propagate --check` print the same, and `validate`
  does too apart from the `cheme.generated-version` warning of the next point). A
  vented semi-batch may use a dose's `heat_of_solution` and the vent's vapour and condenser
  together: its duty holds both terms, the vent condenser's duty is on its own stream.
- Every BFD/PFD needs `cheme process build` once (the process generator's code changed; the
  drawn sheets do not).

## 1.9.0 (2026-11-06)

Minor release: screening, energy and recycles for batch plants. A semi-batch's thermal screening
takes its default MTT from what boils in the liquid, at the vessel's pressure (vent gases, dosed
gases and minor dissolved gases left out); `hazard.reactions` names the reactions that set the
MTSR; the screening reports each reaction's potential, the MTSR over the batch and the gas a vented
reactor releases at the MTSR against `hazard.vent_capacity` (ADR 0058). Isothermal batch and
semi-batch reactors, stills, crystallizers with `energy:` and conversion steps write the
year-average duty of their energy stream (`energy_port:`), and a hand-typed duty that differs
from the model is a `cheme.process-duty` warning (ADR 0059). `cheme process propagate` converges
recycles at declared `tears:` by Wegstein or damped substitution (ADR 0060). Plants that use none
of them solve as in 1.8.0, apart from the model duties: `propagate --check` and `validate` newly
warn where a typed duty differs from the model, and a vented batch's `reactor-hazards` exits 1
until it states `hazard.vent_capacity`. Every BFD/PFD needs `cheme process build` once (the
process generator's code changed).

### Added

- Semi-batch thermal screening (ADR 0058, #178) in `cheme process reactor-hazards`:
  - `hazard.reactions: [ids]` names the reactions whose heat sets dT_ad and the MTSR (default
    unchanged: every reaction, the largest run to completion). With more than one reaction, or
    that choice, the output gives the reactions counted and why (`counted_reactions`,
    `counted_basis`), and each reaction alone (`per_reaction`: dT_ad, MTSR and, in a
    semi-batch, the time of its own worst moment; an endothermic reaction's MTSR is `T_p`),
    on a text line too. A name the step does
    not hold is a warning, `cheme.reactor-hazard-reactions`.
  - A semi-batch's MTSR profile (`mtsr_profile`: time, `X_ac`, temperature and MTSR at the
    model's steps nearest 21 even moments, and the worst), and a compact text line.
  - A vented batch or semi-batch's gas release at the MTSR (`gas_release`): the vent
    components forming at the rate laws at the MTSR, the larger with the worst moment's
    content and with the content once the reaction setting the MTSR ran to completion, so gas
    formed from its products (a consecutive decomposition) counts (`rate_from` says which); a
    longer chain is not covered. It is given in kmol/s and m3/h at the MTSR and the vessel's
    pressure, per batch of `process/recipe.yaml` (else per hour of flows), with the most gas
    one reaction forms run to completion (`formed_by`, `formed_from`): of the counted reactions
    from the worst moment's content, or of a reaction consuming a product of the one setting
    the MTSR. `hazard.vent_capacity` (m3/h) is compared with it. The new rule
    `cheme.reactor-hazard-vent` is a warning without a capacity, above it, or with no batch
    size to compare on, and info within it.
  - A default MTT at the reactor's pressure outside 90 to 110 kPa(a), by Clausius-Clapeyron
    from the normal boiling point and the component's `heat_of_vaporization`. Above
    atmospheric pressure the MTT was missing until now; without the heat of vaporization a
    note names it.
  - `stirred_tank`: `TankResult.cooling_profile` (a `CoolingPoint` per step: each reaction's
    cooling-failure rise and the content), and `vent_gas_rate`.
- Recycle convergence in `cheme process propagate` (ADR 0060, core#181 part 1). The flowsheet
  names one tear stream per loop in `tears: [{stream, initial?}]`, and optionally
  `convergence: {method: wegstein | substitution, max_iterations, damping, tolerance}`.
  Propagate sets each tear to its guess and sweeps the flowsheet. It then compares what the loop
  gives back with the guess, per component in kg/h, and repeats until every component is within
  the tolerance. Wegstein's method (the default, q bounded to [-5, 0]) and damped successive
  substitution are available. The iterating sweeps round nothing, so a loop converges to its
  tolerance; the written values come from one rounded sweep at the converged guess. The tear
  values are `calculated`, fingerprinted on the loop's
  inputs rather than on the iterate, so a converged plant is not stale on `--check`; what no
  sweep reads (a node's `hazard`, `energy_port`, `symbol`, title and links) stays out of that
  fingerprint, so a screening or energy-port edit to a node in the loop leaves the tear
  current (tear values filled with a pre-release build get new fingerprints once). A
  temperature or pressure the node a tear leaves derives for it reaches the node it enters, so
  a duty downstream of the tear does not depend on where the loop is torn. A given or
  assumed flow or composition of a tear stays fixed. `cheme.process-recycle` reports a
  converged loop (info, with the iterations and the worst residual) and a loop that does not
  converge or close (warning, with the residual; nothing that depends on it is written).
  `cheme validate` reports a tear that cannot be iterated as `cheme.process-tear` (also an
  `initial:` whose fractions do not sum to 1). `--json` counts the loop's iterations and is
  `not-converged` when a loop does not converge or close. A stream with no flow now has zero
  component flows whatever its fractions (so an empty guess passes a reactor); no library
  entry derives anything different. New example
  `examples/process-purge-loop`: a loop reactor with a recycle split, checked against its
  closed form in `tests/test_recycle.py`. On a scratch copy of the library's `sodium-azide-1`,
  both recycles (mother liquor and methanol) converge in 20 iterations to within 0.02 % of the
  hand-converged streams. The tear fields are left out of a dump when not given: a plant
  without `tears:` solves and fingerprints as in 1.8.0 apart from the model duties below (ADR
  0059). Every BFD/PFD needs `cheme process build` once, because the process generator's code
  changed.
- Batch and conversion models write and check their energy streams (ADR 0059, #180). `cheme
  process propagate --fill` writes the year-average duty (kW per hour of the flowsheet's
  flows, `calculated` with a fingerprint) of an isothermal `reactor: batch` or `semibatch` (the
  heat its reactions release and the doses warmed), a `still:` (its boil-up's latent heat), a
  `crystallizer:` with `energy:` and a conversion step, batch or continuous (its declared heats
  of reaction at their own `heat_of_reaction.temperature`, the streams brought to and from it at
  their heat capacities; or, with no stream said to hold a liquid and no liquid or mixed
  reaction, ideal-gas `H(out) - H(in)`; less the work its other energy streams bring in, such
  as an electrolyser's DC power; a component going from vapour to liquid across the step leaves
  it unknown). It goes on the energy stream at the step's new `energy_port:`, else on its one
  heat stream to or from a heating or cooling utility; an energy stream to or from another
  block or step (a furnace's coil, a rectifier's power) is heat only where `energy_port` names
  it. A duty is positive in its stream's direction; a model whose heat flows against it is a
  warning, never a negative duty. A given or assumed duty is never overwritten: one beyond the
  flowsheet's relative tolerance is `cheme.process-duty` (warning, naming both values), from
  `propagate` and now also from `cheme validate`; two models that give one stream different
  duties are a warning naming both, neither written; several heat streams or missing data are
  info. `validate` adds `cheme.process-energy-port`. A flow-style energy stream is written in
  place. `cheme process reactors` shows a batch's or conversion step's duty and its stream where
  the ideal-gas duty was `?`, and adds `model_duty` to `--json` where the model knows a duty or
  a stream wants one; `cheme process stills` shows the year-average duty.
  **Behaviour change**: `propagate --check` can newly exit 1, and `validate` newly warns, where
  a hand-typed duty differs from the model. In the process library (b8043f4c, 53 entries with
  a flowsheet; scratch copies, 1.8.0 exit 0) nine entries do: benzyl-chloroformate-1 R101 Q2
  and sodium-azide-1 R102 Q2 (batch), p-toluenesulfonyl-chloride-1 Q101 Q5 (semi-batch),
  benzoyl-chloride-1 ST101 Q4 (still), ethylene-1 H102 Q102, formic-acid-1 R201 Q10,
  hydrogen-bromide-1 R101 Q2, hydrogen-chloride-1 R101 Q1, phosphorus-oxychloride-1 R201 Q3
  and p-toluenesulfonyl-chloride-1 R102 Q3 (conversion steps). `process reactors` text and
  JSON change for 47 of the 53 (the model's duty line). Plants without heat streams or given duties on these steps solve and fingerprint as in
  1.8.0. Every BFD/PFD needs `cheme process build` once (the process generator's code changed).

### Changed

- The default MTT (no `hazard.mtt`) leaves out a batch's vent components (charged ones too), a
  dosed gas (a dose with `absorbed`) and dissolved gases: a component under 5 % of the liquid
  (mole fraction of the charge and doses, `DISSOLVED`) whose boiling point is below the
  process temperature. A note names them, and the JSON gives `mtt_left_out`. With nothing else
  boiling, the MTT needs `hazard.mtt`. Until 1.8.0 they set it (HCl's 188 K, methyl nitrite's
  261 K), which meant nothing. A larger share boiling below the process temperature is the
  liquor at its boiling point (a solvent at reflux): it still sets the MTT, at or below `T_p`,
  with a note, as in 1.8.0. Under vacuum (below 90 kPa(a)) a component with
  `heat_of_vaporization` now boils at the vessel's pressure, not at its normal boiling point.
  Without one, a note says the MTT is lower. These are fixes: the MTT changes only where a
  vent component, a dosed gas or a minor dissolved component boiling below `T_p` set it, or
  outside 90 to 110 kPa(a); the MTT, MTSR and class of the core examples and of the process
  library's 53 flowsheets (b8043f4c) are those of 1.8.0, except where the fix below screens a
  reactor for the first time.
- New output for plants that use none of the new fields:
  - every reactor with more than one reaction gets `counted_reactions`, `counted_basis` and
    `per_reaction` in the JSON and a `reactions (...)` text line (16 library entries:
    acetic-anhydride-1, acetylene-1, ammonia-1, aniline-1, benzyl-chloroformate-1,
    carbon-tetrabromide-1, chloromethane-1, ethanol-1, formaldehyde-1, methanol-1,
    methylamines-1, methylmagnesium-bromide-1, p-toluenesulfonyl-chloride-1, sodium-azide-1,
    sodium-cyanide-1, thionyl-chloride-1; with the fix below also ethylene-1, hydrogen-1 and
    isobutene-1);
  - every semi-batch gets `mtsr_profile` and an `MTSR over the batch` text line;
  - every vented batch or semi-batch gets `gas_release`, a text line and a
    `cheme.reactor-hazard-vent` warning until it states `hazard.vent_capacity`, so `cheme
    process reactor-hazards` exits 1 for it (sodium-azide-1, methylmagnesium-bromide-1,
    benzoyl-chloride-1, p-toluenesulfonyl-chloride-1; benzyl-chloroformate-1 already exits 1
    and gains the warning). The
    vent note no longer says the blocked vent is "not screened here": it points to the gas
    release;
  - every reactor above 110 kPa(a) or below 90 kPa(a) whose MTT components lack
    `heat_of_vaporization` gets a note naming them (urea-1 R101, ethylene-glycol-1 R401; with
    the fix below also formic-acid-1 R201, potassium-permanganate-1 EL401 and urea-1 E302,
    R401).

  A reactor with one reaction, no dosing and no vent, at 90 to 110 kPa(a) and with no heat or
  power stream into it, reports as in 1.8.0. The new
  `ReactionHazard` fields stay out of a reactor's dump. Every BFD/PFD needs `cheme process
  build` once, because the process schema changed.

### Fixed

- `cheme process reactor-hazards` screens a batch, CSTR, PFR or conversion step with an
  energy stream into it (agitator power, or the heat stream ADR 0059 asks for a heated batch):
  until now that stream counted as a second inlet, and the reactor was left unscreened ("no
  full screening without one inlet stream"); only a semi-batch counted its material inlets
  alone, as the tank and reactor models do. In the process library 19 reactors of 15 entries
  are now screened (7 get an MTSR, e.g. acetic-anhydride-1 T301 984.8 K, phosgene-1 R101); no
  entry gets a new warning or exit code.

## 1.8.0 (2026-11-05)

Minor release: batch work-up (#165) and gas evolution (#174). A batch or semi-batch vents the
gas it forms and doses a gas only partly absorbed (`batch.vent`, `dosing.absorbed`; ADR 0054);
`still:` is a batch Rayleigh still or solvent swap whose boil-up time a recipe `distil` takes
(ADR 0055); a crystallizer precipitates from a mixed liquor with `spectators:` and a solubility
measured in that liquor or salted out, and `kind: phase-change` keeps phase changes out of the
reaction screening (ADR 0056); `dryer:` dries a cake to a residual moisture with its duty and
drying time, a filter gives Ruth's time, and a recipe unit procedure may hold several steps of
one vessel as `units:` (ADR 0057). Plants that use none of them solve and fingerprint as in
1.7.0, except that a recipe unit naming a block now sizes the vessel of the one batch step in
it. Every BFD/PFD needs `cheme process build` once (the process generator's code changed).

### Added

- Gas evolution and gas dosing in a batch or semi-batch (ADR 0054, #174): `batch.vent:
  {stream, components, fraction}` on a liquid `reactor: batch` or `semibatch`. The listed
  components (HCl, CO2, HBr) leave the liquid as they form, a `fraction` of what forms (default
  1, a share of the gross formation, reaction by reaction: a reaction that consumes a vented gas
  takes it from the liquid, never back from the vent), by the vent stream, a second outlet of
  the step: they do not accumulate in the liquid and
  count in neither its volume, concentrations nor heat capacity, and their `heat_of_reaction`
  forms them as gas at the vessel's temperature. A dose may give `absorbed: share` (a dosed gas
  such as phosgene or Cl2): that share dissolves on entry, the rest passes through to the vent,
  its sensible heat to the vessel's temperature from its ideal-gas cp (else noted). `process
  propagate` writes both outlets (composition, flow, temperature, pressure) and the balance
  closes over them; `process reactors` reports the vent (kmol/h, peak kmol/(s m3) and when),
  `process recipe` the off-gas per batch (peak kmol/s and m3/h at the vessel's conditions, kg
  and kmol per batch), and `process reactor-hazards` leaves the vented and passing gas out of
  the MTSR and the MTT (what stays in the liquid, a charged vent component and a dose's
  absorbed share included, sets the MTT), with a note of the peak gas rate. New `cheme.process-reactor` findings:
  the vent stream no outlet of the step or its only one, more than two outlets, an undeclared
  vent component, a vented batch on gas-phase reactions, a vent stream whose template lacks a
  vent component or a passing dose's component, (warning) a vent component no reaction forms,
  a dose with `absorbed` below 1 and no vent. A dissolving dose adds no heat of absorption or
  condensation: write its reactions' `heat_of_reaction` with the dosed gas as a gas. `process
  simulate` refuses a vented batch. An unvented batch or semi-batch solves and fingerprints as
  before. Every BFD/PFD needs `cheme process build` once (the process generator's code changed).
- Precipitation from a mixed liquor (ADR 0056, core#165): `crystallizer.spectators: [ids]`
  carries other dissolved components (salts, base, unreacted reagent) unchanged in the mother
  liquor. The solubility is either measured in that liquor (`solubility.measured_in:
  mother_liquor`, units `kg/kg_solvent`, `mass_fraction` or the new `kg/kg_liquor`), or the
  pure solvent's corrected by `solubility.salting_out: {coefficients: {id: k}}` (Setschenow,
  molal scale). A pure-solvent value alone is `cheme.process-crystallizer` (error) and refused
  by propagate. A crystallizer takes several inlets together, so a reslurry wash is a
  crystallizer fed by the cake and the wash. `cheme process crystallizers` (text and `--json`)
  reports the spectators' balances and molalities; with spectators its
  `solubility_kg_per_kg_solvent` is the mother liquor's per kg of free solvent (the declared
  value under `mother_liquor.declared_solubility`). A block holding a crystallizer next to a
  reacting step (a precipitation in the reactor vessel) balances, the crystallization fitted
  as a phase change beside the block's reactions. Every BFD/PFD needs `cheme process build`
  once (the process schema changed).
- `kind: phase-change` on a reaction of `process/reactions.yaml`. A reaction of one component
  into one other with the same formula, one of them `phase: solid`, counts as one without the
  field unless it declares a `heat_of_reaction` (then it stays screened, its heat in dT_ad).
  `cheme process reactor-hazards` no longer screens a step whose reactions are all
  phase changes (`cheme.reactor-hazard-phase-change`, info; JSON `phase_changes`), and takes the
  dT_ad and MTT of a step with both from its reactions alone; a semi-batch's MTSR stays its
  model's, the phase changes included, and a note says so.
- Filter-dryer and vacuum dryer (ADR 0057, core#165): a block or step may give `dryer:
  {volatiles, residual_moisture, temperature, energy, drying_rate | drying_time, cake_density,
  outlets: {product, vapour}}`. `cheme process propagate` writes the dried product (the
  volatiles down to the residual moisture, the dissolved solids dried onto the crystals) and
  the vapour. `cheme process crystallizers` reports the duty: the cake's sensible heat, the
  latent heat (declared, else Pitzer's correlation from the critical constants) and the
  vessel's heat per batch, over an efficiency. It compares the duty with the heating stream at
  `energy.port` (`cheme.process-dryer-duty`). Model basis `residual-moisture`; rules
  `cheme.process-dryer`. A
  `solid_separation:` may give `filtration:` (specific cake resistance and more) for Ruth's
  filtration time.
- Recipe (ADR 0057): a `dry` operation takes `from:` a dryer (one batch's vapour over the
  drying rate times the vessel's heated area, or its drying time) and a `filter` operation
  takes `from:` a filter with `filtration:`. A unit procedure may give `units: [steps]` that
  share one vessel (a filter-dryer: filter, wash, re-filter, dry), its occupancy counted once
  (NBS lesson L-3). `vessel.heated_area` is new, and a filter-dryer's vessel is sized from the
  largest content of one batch: the dryer's wet cake over its `cake_density`, or the slurry or
  reslurry wash a step of the vessel takes in. A `unit:` that is a block holding one batch or
  semi-batch step now sizes the vessel from that step (1.7.0 gave `cheme.recipe-reference`);
  a block or `units:` holding several is `cheme.recipe-reference` (name one as `unit:`). A
  filter or dryer in the vessel of a batch step takes its filter area and heated area from it. Every BFD/PFD needs `cheme process build` once
  (the process generator's code changed).
- Batch still and solvent swap (ADR 0055, core#165): a block or step with `still:` is a batch
  (Rayleigh) still, shortcut level (one equilibrium stage, total condenser, no reflux). The
  vapour comes from Raoult's law with the components' new Antoine `vapour_pressure` in
  `materials.yaml` (the NIST form by default), or from a constant relative volatility
  (`volatility: {model: constant, alpha}`). The boil-up is constant: kmol/h, kmol/s, kg/h, kW
  (with the new `heat_of_vaporization`) or 1/h of the charge. The still stops at its `end`
  (a share `distilled`, a `residue` key's mole fraction, a `time` or a `temperature`), or
  collects `cuts` in turn. `feed: {stream, mode: constant_level | portions, down_to}` makes
  it a solvent swap. `cheme process propagate --fill` writes the cuts and the residue.
  **`cheme process stills [--case] [--json]`** reports the charge, feed, cuts and residue per
  batch, the boil-up time, the duty and the energy per batch (one batch from
  `process/recipe.yaml`'s batch size) and the still's temperatures. A recipe `distil`
  operation takes its time `from:` the still. `cheme validate` checks it
  (`cheme.process-still`): the ports, the charge and feed, and the missing vapour pressures,
  relative volatilities or heats of vaporization. Qualified against Rayleigh's binary closed
  form, the Rayleigh integral with Raoult's law, and the constant-level swap's closed form
  (`tests/test_batch_still.py`). PharmaPy was reviewed and not used (Assimulo is not
  installable with uv on Python 3.12+). Every BFD/PFD needs `cheme process build` once (the
  process generator's code changed). One stage covers solvent strips and swaps
  (`examples/process-solvent-swap`: methanol to toluene under vacuum at constant level, the
  recipe's distil from the still; illustrative, since methanol-toluene forms an azeotrope and the
  ideal liquid is declared `assumed`). Product purification by fractional batch distillation still
  needs a column (`process simulate` or a specified split) until the constant-reflux
  follow-up (core#173).

### Fixed

- Batch work-up features together (the integrated review of #169 to #172): a step with both
  `still:` and `dryer:` is `cheme.process-still` (error), not a still in propagate and a dryer
  in `process crystallizers`. `cheme process crystallizers` prints the
  `cheme.process-dryer-duty` warning in its text output too. A semi-batch's MTT counts what
  stays in the liquid (a dose's absorbed share, a charged vent component). A recipe vessel
  holding a batch step and a filter or dryer gives the filter and dry times its plate and
  heated area. `datasheets fill` finds a batch reactor's recipe vessel inside `units:`. The
  REFERENCE.md recipe paragraph and command list, the maturity table (`rayleigh`) and ADR
  0055's Rayleigh example are corrected.

## 1.7.0 (2026-11-05)

Minor release: batch and semi-batch processes (#158). `reactor: semibatch` doses feeds into a
charge and gives the thermal screening the accumulation of the dosed reactant and the MTSR at
the worst moment (ADR 0050); `process/recipe.yaml` and `cheme process recipe` derive the cycle
time, the batches per year and a Gantt chart, and the TEA takes them (ADR 0051); the recipe
sizes batch vessels and checks their jackets (ADR 0052); LCA consumables may be given
`per_batch` (ADR 0053). Every BFD/PFD needs `cheme process build` once (the process
generator's code changed).

### Added

- Per-batch LCA exchanges (ADR 0053, core#158 package 5): an `lca.yaml` consumable may give
  `per_batch` instead of `per_year`: per hour of the flowsheet's year averages it is per batch x
  batches per year / hours of `process/recipe.yaml`, the arithmetic in the exchange's source;
  without a recipe that gives a cycle it is `cheme.lca-per-batch` (error).
- Batch vessels and jackets (ADR 0052, core#158 package 3): a unit procedure of
  `process/recipe.yaml` on a batch or semi-batch step may give `vessel: {fill_fraction,
  aspect_ratio, nominal, volume, jacket: {u, area, coolant_temperature, heating_temperature}}`.
  `cheme process recipe` sizes it from the batch content (the model's content times batch size /
  the flowsheet's rate), rounded up to the R10 preferred numbers, and checks the jacket against
  the model's peak duty (`cheme.recipe-jacket`, `cheme.recipe-vessel`). A `heat` or `cool`
  operation may give `temperatures: [start, end]` instead of a duration: its time from the
  jacket's UA and medium temperature. `cheme datasheets fill` takes a batch reactor's volume and
  peak duty from the recipe's vessel (input `recipe:<unit procedure>`).
- Batch recipe (ADR 0051, core#158): `process/recipe.yaml` (`cheme/recipe/v1`) declares the
  batch size (kg, t or m3 of one stream), the operating hours and the unit procedures with their
  ordered operations (charge, heat, dose, react, cool, transfer, filter, dry, clean, hold,
  other), each with a duration or, for dose and react, `from:` a batch or semi-batch step.
  `cheme process recipe [--svg FILE] [--json]` derives each unit's occupancy, the cycle time and
  bottleneck (with parallel units), the batches per year, one batch's timeline and its Gantt
  chart (SVG, light and dark). `cheme.recipe-basis` (warning) when the flowsheet's rate of the
  batch-size stream differs from batch size x batches / hours; `-schema`, `-reference`,
  `-duration` (errors). `cheme schema process-recipe`. The TEA's `operation.batch: {recipe:
  true}` takes its cycle time and batches per year from it (`cheme.tea-batch-recipe`); the
  hand-entered form stays valid. `examples/process-semibatch` has a recipe.
- `reactor: semibatch` (ADR 0050, core#158): a liquid batch with feeds dosed into its charge,
  `batch.dosing: [{stream, time | profile, start}]`, each dosed stream an inlet of the step and
  the other inlet the charge; `batch.time` or `target` is the post-reaction. The same rate laws
  and integrator as `reactor: batch` (`stirred_tank.solve_batch` with doses, the doses'
  sensible heat in the energy balance). `cheme process reactors` reports the accumulation of
  the dosed reactant over time and its maximum, the cooling-failure temperature at the worst
  moment and the peak cooling duty per m3. `cheme process reactor-hazards` takes `X_ac` from
  that maximum and the MTSR from the worst moment (Stoessel's semi-batch treatment), so a
  dosing-controlled step no longer screens as an all-charged batch; a batch keeps `X_ac = 1`.
  `process propagate --fill`, `process reactor-uncertainty`, `datasheets fill` (volume and duty
  TBD, as a batch) and the model basis take it; `process simulate` refuses it (DWSIM's reactors
  take one inlet). Rules: a batch with `dosing`, a semi-batch without it, a dosed stream that is
  no inlet, not one charge stream, a gas-phase reaction (`cheme.process-reactor`, errors).
  Example `examples/process-semibatch` (acetic anhydride dosed into water).

## 1.6.0 (2026-11-05)

Minor release: the PFD drawn as an engineering sheet (ADR 0046) with per-step symbols, the
drawing lint `cheme.line-through-valve` and orthogonal measuring and signal lines in the
authoring API, and `cheme export-static --exclude` keeping excluded review records out of the
checks answer. Every BFD/PFD needs `cheme process build` once (generator 6); repositories made
with an earlier template keep their own `drawing-clean` gate.

### Changed

- The PFD is drawn as an engineering sheet (ADR 0046; generator 6: every BFD/PFD needs
  `cheme process build`): the smallest ISO 216 or ISO 5457 elongated sheet that holds it, with
  frame, zone markers and a title block; a stream table (phase, °C, bar, mass flow, the
  largest component flows, duties) below the drawing; utility terminals drawn as short stubs
  with the utility's id on each step they serve instead of boxes with a line to every user;
  mixing and splitting steps as junction tees; inlets aligned with their source (no small
  jogs); wrapped titles; heavier process lines with arrowheads; process areas as light
  dash-dot boundaries; layouts wider than an A0 wrapped into rows; each feed placed just before
  its first consumer. The BFD gets the frame and
  title block.
- `cheme render` paints the backdrop in the sheet's own `BackgroundColor` (white) instead of
  pyDEXPI's viewer grey, unless a filled shape on the sheet has that colour.

### Added

- A flowsheet step's optional `symbol:` (an ISO symbol name, `junction` or `box`) overrides
  the drawing of its class on the PFD; an unknown name is `cheme.process-symbol` (warning).
  `GeneratingFlow` and `TransportingFluids` steps are drawn as pumps, `SteeringFlow` as a
  control valve, `Crystallizing` as a jacketed vessel, `SeparatingMechanically` as a
  separator.
- Drawing lint: `cheme.line-through-valve` (warning), a signal or measuring line through the
  body of a valve, a pipe of another segment through a valve, or any line through an actuator's
  head: the most common defect left on the process library's ammonia-1 P&IDs (a control valve's
  signal drawn up through the valve to its actuator, an actuator drawn up the pipe of a
  vertical valve), which `line-through-symbol` never saw (it checks bubbles and equipment
  bodies only). The valve's own pipes, a line ending on the valve or actuator and the actuator's
  stem do not count; the finding names the valve an actuator operates (`Context.actuated`).
  `cheme.line-on-pipe` (warning): a signal or measuring line drawn on top of a pipe.
  `cheme.line-not-orthogonal` (info): a signal or measuring line with a slanted stretch (a hop's
  short legs excepted). On the process library's 26 asu-1, hda-1 and ammonia-1 sheets before
  their drawing clean-up: 56 line-through-valve, 14 line-on-pipe and 88 line-not-orthogonal;
  after it 1, 0 and 0 (the one left, on asu-1 P-03, is real).
- The fragment router (`cheme fragment instrument/signal --sheet`) keeps signal and measuring
  lines off valve bodies, actuator heads and the top of pipes; the template's example generator
  draws its measuring lines orthogonal.

### Changed

- The template's `drawing-clean` gate also fails on `cheme.line-through-valve`,
  `cheme.line-on-pipe` and `cheme.line-not-orthogonal` (`fail_on: info` for the last). A plant
  repository made with an earlier template keeps its own `checks/checks.yaml`: add the three
  rules there to get the stricter gate.
- The authoring API's `instrument` (`chemeascode.domains.piping.authoring`) draws the actuator
  at right angles to the valve's line on the bubble's side (down when the bubble is below a
  horizontal line, sideways on a vertical line; it was always up) and routes the signal line
  out of the bubble's side into the actuator's stem, so it never crosses the valve body. The
  measuring line leaves its line at right angles and stays orthogonal (it was a slanted straight
  line); `sensing_points=[...]` gives its bends. Generator scripts that relied on the old drawing
  draw differently when rerun (`cheme regen`).

### Fixed

- `cheme export-static --exclude`: the `checks` answer no longer names an excluded file. A
  stage sign-off's `review` is null when its review record is excluded, a check's `evidence`
  loses the excluded `path`, and its `detail` says "(a file not in this snapshot)" instead;
  the results stay. The Process Atlas's public check failed on ammonia-1, whose sign-offs name
  their `reviews/` records.

## 1.5.0 (2026-11-04)

Minor release: electrochemical measurements, measured-performance cells, dynamic electrolysis
duties with an anolyte model, stack sizing with skid equipment inputs, and design case LCI
datasets (tracker #136: #137, #138, #139; ADRs 0041 to 0045). No breaking change: every new
schema field is optional, and the outputs of existing water-electrolysis, chlor-alkali and LCA
fixtures are unchanged.

### Added

- Skid inputs for pilot skids (follow-up to #139, ADR 0044 amended), optional fields only:
  a dosing tank's `refill_interval` and a bleed tank's `empty_interval` size the tank for the
  most dosed or bled in any window of min(campaign, interval) and report the fills or emptyings
  per campaign; a duty's `stack:` runs a comparison duty at that stack's arrangement in
  `cheme process duty` and `--compare` (another `cells_in_series` or `stacks` on it, or a
  stack that is not there, is refused: `cheme.duty-arrangement`, error); `reservoir.size:
  to_horizon` (with an optional `time_margin`) gives the exact volume that reaches the horizon,
  `V0 Q(target) / Q*` (raised to keep a stated minimum inventory and the anolyte model's
  validity to the target, `limited_by`), in the duty's `required_volume` and the stack's
  `reservoir_required_volume_l`, which `cheme process stack --write` writes (rounded up to 4
  significant figures) into `process/duties.yaml`, then the tanks from the duty at it; refused
  with dosing, bleed, make-up, degassing or more than one operating point (`cheme.duty-size`);
  a stack's `product.recovery` (default 1) sizes the stacks for the rate over the recovery
  formed and reports formed and delivered output and kWh per kg. Every duty's totals are split
  by route (`initial_*`, `dosing_cation_mol`, `membrane_cation_mol`, `membrane_carbon_mol`,
  `bleed_cation_mol`, `bleed_carbon_mol`), so the cation and carbon balances close on their own;
  they are quadratures outside the integrator's error control (`foundation/ode.py`
  `solve(..., error_components=)`), so every existing value is unchanged.
- `cheme process stack [IDS] [--json] [--write]` (#139, ADR 0044): electrolyser stacks sized
  for a product duty from the optional `stacks:` section of `process/cells.yaml` (schema
  `cheme/electrochemical-cells/v1` unchanged, optional fields only), at the cell's operating
  point (a measured cell refused outside its measured range, never extrapolated): total active
  area, cells, cells per stack from the voltage limit, stacks, stack voltage and current, DC and
  AC power, rectifiers, output and its margin, kWh per kg, heat, the stack envelope and
  footprint, cell replacements. The skid equipment inputs come from the named duty of
  `process/duties.yaml`, run at the sized arrangement over its horizon: the reservoir, dosing
  and bleed tanks (vertical cylinders of the stated H/D, `head: flat`, `support: none`) and the
  recirculation and dosing pumps' inputs to the pump sizing (the recirculation pump's with its
  end points, the reservoir and the first stack). A duty at another current density or of another cell than
  the stack's, or not feasible there, gives none (`cheme.stack-duty`, error). `--write` puts
  them into the equipment-list `dimensions` (edited in place, comments kept) and the pumps'
  datasheet `type_specific`, never over a value written by hand; `cheme layout build` and
  `cheme datasheets draft`/`fill` take them from there. A value it wrote that the design basis
  no longer gives is reported outdated and cleared on `--write`; a tag two stacks or roles name
  is written by neither, and a second stack naming a skid duty gets no inputs from it;
  `--write --json` reports `written`. `cheme.stack-*` findings; `cheme validate` reports those
  that need no duty run. Docs: `docs/framework/electrolyser-stacks.md`.
- `cheme datasheets fill` gives a pump no flowsheet stream links its `flow_m3_h` from the
  declared mass flow and density when its lines are not routed yet (the head, NPSH and power
  stay TBD with the reason), and names `suction_from`/`discharge_to` when a declared pump has
  no end points.
- The equipment list's `dimensions` take optional `source`, `assumed` and `fingerprint` for
  sizes a tool calculated; `cheme datasheets draft` and `fill` carry `source` and `assumed`
  onto the datasheet's main dimensions.
- `cheme process duty` (and `--compare`) runs a duty a stack names at the arrangement that
  stack is sized at (`cheme.duty-arrangement`, info), as `cheme process stack` does: one result
  per duty id.
- Skill `skid-design` (domains/equipment): the skid chain from `cheme process build` through
  the cell, duty and stack sizing, the control P&ID, the datasheets and the layout, what goes
  into the LCA's flowsheet streams by hand, and what a human must judge.
- `cheme assess lca --dataset|--write|--check --case <id>` (#136, ADR 0045): the unallocated
  LCI dataset of another computed flowsheet case, with the study's scope, reference product
  and functional unit. Its id (`<dataset id>-<case>`), title (`<title>, case <case>`) and
  uuid (`uuid5(<base uuid>, "case:<case>")`) name the case, so two datasets of one process
  stay distinct. `--write --case` writes `lca/datasets/<dataset id>-<case>.yaml` (generated:
  header comment and provenance; never over a file it did not generate,
  `cheme.lca-dataset-not-generated`), and `--check --case` reports `cheme.lca-dataset-stale`
  (plain `--check` now reports a stale `lca/dataset.yaml` with it too). A review the study
  states is `unreviewed` in the case dataset, `superseded_by` is dropped and `parent` is the
  study dataset's uuid. Two cases whose ids give one identifier (`Hot`, `hot`) are the error
  `cheme.lca-case-id-clash`.
  An undeclared case exits 2 and lists the declared ones. `lca/dataset.yaml` is unchanged,
  and naming the study's case is the same as no `--case`. Python: `lca_report(root,
  case=...)`, `domains/assessment/lca/case_dataset.py`.
- `cheme process duty [IDS] [--json] [--plot DIR] [--compare ID,ID --co KG]` (#138,
  ADR 0043): dynamic electrolysis duties in `process/duties.yaml` (schema
  `cheme/electrolysis-duties/v1`, catalogue key `process-duties`). Current, power and on/off
  schedules against a cell of `process/cells.yaml` (measured performance looked up at each
  instant, never extrapolated: the transient stops at the first exit from the measured range
  and the time outside is summed), the anolyte reservoir's pH and inventory, product, charge,
  energy, dosing (on a pH trigger or continuous) and bleed over time, the time to the stated
  pH threshold, comparison at equal delivered product, aligned time plots and an operating
  map. `cheme.duty-*` findings; `cheme validate` reports the schema, cell and model ones
  (every error a duty is refused on before it is integrated).
- An anolyte model interface (`domains/chemistry/anolyte.py`: protocol and registry by id, no
  default) and its first model `well-mixed-carbonate` v1 (`domains/chemistry/carbonate.py`):
  moles of cation and inorganic carbon and the volume, equilibrium carbonate speciation from
  the charge balance on a concentration basis, optional CO2 degassing. Agrees with the
  process-library#329 reproduction of the authors' model (322.30 h to pH 12 at 1 L) and lies
  within its validation envelope. The NaCl electrolyte route is unchanged.
- `foundation/ode.py`: an adaptive Dormand-Prince 5(4) integrator with dense output and
  event location (pure Python).
- `cheme experiments electrochem FILE [--json] [--plot DIR]` (#137, ADR 0041): measured
  electrochemical series in `experiments/electrochemistry/*.yaml` (schema
  `cheme/electrochemical-measurements/v1`). Per replicate and point (mean, sd, n): Faradaic
  efficiency per product from the outlet flow (standard conditions required, never assumed)
  and mole fractions, partial current densities, the charge balance, the water dissociation
  efficiency of a bipolar membrane from the Warder double end-point titration of the anolyte,
  power, the heat at an isothermal boundary and the carbon balance; the charge balance and the
  `fe-sum-high` (above `max(1 + 3 sd, 1.05)`) and `fe-sum-low` checks per electrode;
  `cheme.electrochem-*` findings, also in `cheme validate`; SVG plots only for supported
  inputs.
  `MeasuredPerformance.at(j)` interpolates the point means and never extrapolates.
- `process/cells.yaml` (schema unchanged, optional fields): `performance: measured` with
  `measurements:` takes the voltage and Faradaic efficiencies from a measured series at the
  cell's current density, refused outside its range (`cheme.cell-operating-range`), with
  `cheme.cell-measured-conflict` and `cheme.cell-measurement`; a `membrane:` block reports the
  water dissociation efficiency, co-ion fluxes and the anolyte hydroxide deficit apart from
  the Faradaic efficiency (`cheme.cell-membrane`). The measured product must be formed by the
  cell's reaction; measured efficiencies above 1 within the measurement's tolerance are scaled
  to 1. A side reaction's `current_fraction` is optional (a specified cell without one is
  refused with `cheme.cell-input-missing`). Cells without the new fields report as
  before. ADR 0042 records why no WaterTAP or IDAES model is used for this.
- `cheme process pinch --dt-min X` (#134, ADR 0040): whole-plant pinch targets of the case's
  recorded simulation run. One thermal stream per duty with class (utility, recovery,
  constrained, excluded) and quality (linearised or insufficient), reconciled against the run's
  duties; the current utility demand, the theoretical minimum utility demand at dTmin and the
  theoretical energy-saving potential, the hot-side, cold-side and shifted pinch, utility-use
  pinch violations apart from cross-pinch transfer, `--json`, `--md`, `--include-constrained`
  for the reactors, and `--write` to `process/pinch-run.json`, refused while the reconciliation
  has a finding. The extraction (`heat_integration/streams.py`) also serves the simulation's
  energy audit, which is unchanged.

### Fixed

- Electrolysis duties: a stated `minimum_inventory` above the reservoir's initial one ended
  nothing (its event fires on a crossing only), so the duty ran on and could be reported
  feasible; it now ends at 0 h (`cheme.duty-inventory-low`, not feasible).
- IDAES runs: the energy audit labelled the enthalpy reference as DWSIM's
  (`energy.reference.source` "DWSIM mass enthalpy", `formation_enthalpy_included: false`, and
  DWSIM's database as the formation basis) (#125). The reference now comes from the backend
  (`energy.REFERENCES`): an IDAES record says its enthalpies include the formation enthalpies
  at 298.15 K, and its `energy.formation` states the IDAES reference and that no reacting closure
  is evaluated. The closure itself is unchanged: an IDAES reactor, and the plant with one, stay
  `unsupported`; no formation term is added. Records simulated earlier keep the old label until
  simulated again.

## 1.4.1 (2026-11-02)

Patch release: the IDAES backend converges on near-pure liquids and gives liquids their heat
capacity (#124).

### Fixed

- IDAES backend, `IDAES ideal VLE`: a subcooled near-pure liquid (a pure toluene feed) did not
  converge, so neither did any flowsheet with one (#12). The package now takes its phase
  equilibrium in the complementarity form (Dabadghao et al., doi:10.1002/aic.18029) instead of
  IDAES's smooth VLE, whose bubble-to-dew smoothing exceeds such a stream's bubble-dew gap. Its
  liquid heat capacities of benzene and toluene were a thousandth of their value (IDAES's
  `BT_ideal` labels kJ/kmol/K coefficients J/kmol/K); a liquid mixer or heater had a wrong
  energy balance. Results of the ideal package change (the HDA example's heater duty 48.84 to
  48.60 kW).

## 1.4.0 (2026-11-02)

Minor release: IDAES as an optional second simulation backend, energy closure with component
separators, and pyDEXPI from PyPI, so installing cheme-as-code no longer needs access to a private
repository. No breaking change: `simulator` defaults to `dwsim`, and DWSIM models keep their
fingerprints. Simulation runs recorded before this release report energy closure as unsupported
until they are simulated again.

### Changed

- pyDEXPI comes from PyPI: `pydexpi==2.1.0`, the public release of the version that was pinned
  from the private `pyDEXPI-dev` (#111, ADR 0004 amended). Installing cheme-as-code no longer
  needs access to pyDEXPI, and CI and the plant template drop the `DEPLOY_KEY_PYDEXPI` secret;
  plants keep `PLANTCODE_READ_TOKEN` while this repository is private.
- The simulation's energy audit closes the plant with component separators in it (#60, ADR
  0038). A specified split's imbalance is stated, not judged: `status: stated`, `imbalance_kW`
  = enthalpy out minus in from the solved streams (positive: heat the unit would have to take
  in). DWSIM's `EnergyImb` is recorded with the sign each run shows (`simulator_convention`;
  `indeterminate` when the stated value is at most twice the tolerance) and not relied on. The plant record gains `stated_kW` and `stated`, its residual takes them
  as stated heat; the plant tolerance counts each stated magnitude. New rule `cheme.process-sim-energy-stated` (info). `predictive.energy-closure`
  passes such a plant and names the stated values; runs recorded earlier stay unsupported until
  simulated again, and `cheme process energy` says so.
- Licence: one statement everywhere. The skills and scripts `cheme init` writes into a plant
  repository are AGPL-3.0-or-later; plant data and models are the user's, and running the tools
  does not put AGPL on what they produce. `REFERENCE.md` said otherwise before.

### Added

- `cheme init` writes `.claude/skills/NOTICE.md`, which states this in the plant repository;
  `cheme skills status` and `update` track it.
- IDAES as a second simulation backend (#12, #104, ADR 0039): `simulator: idaes` in
  `process/simulation.yaml` runs the same translated model through an out-of-process IDAES/Pyomo
  worker (`CHEME_IDAES_PYTHON` or `CHEME_IDAES_COMMAND`); IDAES is never a dependency of
  cheme-as-code.

## 1.3.0 (2026-10-31)

Minor release: the Viewer tells an embedding page how far it is and shows large 3D models in stages
(website#136, website#137). No breaking change.

### Added

- Viewer: an embedded Viewer reports its stage (`app`, `visual`, `detail`, `error`) and the object
  picked (`select`) to its page by `postMessage`, to the same origin only (`REFERENCE.md`, Embedding).
- Viewer: the 3D view shows the plan drawing as a poster while the model loads.
- Viewer: the 3D view names its stage on screen and sets `performance.mark`s (`layout:*`).

### Changed

- Viewer: a 3D model of 2000 meshes or more draws its overview first and builds the fine geometry
  afterwards in short slices. Exports and the benchmark complete the model first.

## 1.2.1 (2026-10-30)

Patch release: a branch starts exactly at its tee on a battery-limit header (#95). No breaking change.

### Fixed

- `cheme layout build`: a branch starts exactly where its header's run is cut for the tee. The
  run's end and the branch's start were computed apart and could fall on either side of a
  millimetre when rounded (x 219.652 against 219.653 on a battery-limit header with a jog to
  its lane), so the branch did not leave its header at the tee and was a 0.00 m
  `cheme.layout-clash-pipe`. Each tee is now one point, the end of one piece, the start of the
  next and of the branch (#95, a regression of #72).

## 1.2.0 (2026-10-30)

Minor release: buried lines with a cover rule (#70, ADR 0036), several power trays per rack
(#71, ADR 0037), and lines with battery limits at both ends are routed (#72). No breaking change.

### Added

- Several power trays per rack: `power_trays: [{rack, trays}]` in
  `electrical/tray-rules.yaml` (a count, or one voltage class per tray: `hv`, `lv`, `any`;
  `lv_max_v` 1000 V). The trays stand side by side on the rack's tray tier. The build shares
  the cables out by voltage class, then by fill, and splits the room legs and links with
  them. The cable schedule names each cable's tray. A `tray-fill` hint on a rack's power trunk
  names the number of trays the rack needs. New rule `cheme.layout-tray-voltage`; model trays
  gain an optional `voltage`. Without `power_trays` the model is unchanged (#71, ADR 0037).
- A line or segment in `piping/routing.yaml` can be declared `buried` (`true` or
  `{cover_m, basis}`). Its runs below grade get no road or escape-route headroom finding, no
  clash with steel, items, envelopes or zones above grade, no ladder-clearance finding and no
  span finding. The new `cheme.layout-buried-cover` (warning) checks their soil cover instead:
  at least `cover_m`, and under a road at least `rules.road_cover_m` (1.2 m, ASSUMED). The
  gates' `clashes` requirement counts it. Model pipes gain an optional `buried`. The take-off
  lists buried pipe as `group: buried`. Without the field nothing changes (#70, ADR 0036).
- Viewer: the layout view exports the visible model as a binary STL for 3D printing ("Export
  .stl"), in millimetres at 1:100, 1:200, 1:500 or 1:1000, with an optional base slab whose top
  is at ground level, so everything standing on the ground prints as one piece. No thickening
  or simplification: parts below the printer's resolution are left to the slicer.
- Viewer: drawings can be downloaded as vector PDF and SVG (#93).

### Fixed

- `cheme layout build` routes a line with battery limits at both ends, such as a cooling water
  header from the battery limit to its users' dead end (#72). It used to stay unrouted ("no
  other end to start from"), with every branch waiting for its tee. The line now runs along a
  rack from end to end: the rack of its `rack` intent, else of its `battery_limits` rule, else
  the rack nearest its branches. It runs on its tier or at its `elevation` intent, with its
  tees in the order of its branches. A second matching `battery_limits` rule places its other
  end. When the line still cannot be placed, it stays unrouted and the reason says why
  (`battery limits at both ends (...): ...`). Pinned routes stay as they are.

## 1.1.0 (2026-10-30)

Minor release: a motor's `cable_entry` ends its tray beside the machine, so crane lanes over
machines stay clear (#73, ADR 0035). No breaking change.

### Added

- A motor's `cable_entry` in `electrical/electrical-list.yaml` (a side of the driven item's
  footprint with `offset_m` and `clearance_m`, or a `point`; `elevation_m` optional) ends its
  tray beside the machine. The cable drops from there to the terminal box, and that drop counts
  in its length. A crane lane over the machine no longer counts the motor's tray. Any tray still
  inside the lane counts. An impossible entry is `cheme.electrical-cable-entry` (error). Model
  trays gain an optional `drop_to` (#73, ADR 0035).

## 1.0.1 (2026-10-29)

Patch release: multi-recycle loops converge through DWSIM (#57, ADR 0033) and `cheme process build`
builds Pumping steps (#59). No breaking change.

### Fixed

- `cheme process simulate` converges flowsheets with several recycles and a small purge, such as an
  ammonia loop (#57). DWSIM 9.0.5's Recycle only copies the tear into its copy, and such a loop
  closes only about its purge fraction of the gap per circuit, so 500 passes were never enough.
  When a Recycle hit its limit DWSIM also stopped the pass, which left the later copies looking
  stuck at their guess. The worker now runs the tear iteration itself: one DWSIM pass per step,
  all copies set at once with Anderson acceleration over every tear. It then connects DWSIM's
  Recycle blocks, whose own test passes on the result. The ammonia-1 loop (tears S44, S46, S48)
  converges in 51 passes instead of failing after 500. A tear that does not converge is reported
  with how far its copy is off. The mass-flow criterion is now 1e-7 kg/s or 1e-5 of the tear's
  flow, whichever is larger: DWSIM's unit models (the equilibrium converter above all) reproduce
  a loop's flows only to about 1e-6, so 1e-7 kg/s on a large stream was met only by chance
  (ADR 0033).
- `cheme process build` builds a PFD step of DEXPI class `Pumping` (and the other step classes
  whose `method` is optional: `Boiling`, `DrivingByEngine`, `DrivingByMotor`, `GeneratingSteam`,
  `HeatingElectrical`, `HeatingInFurnace`, `SupplyingThermalEnergy`) instead of crashing on its
  `method` field (#59). The committed example sheets are regenerated (generator code changed).
- `cheme process rules` (`cheme.process-class`) refuses a step or block `method:` that is not a
  member of its class's DEXPI method enum, or that is given on a class without a method, and lists
  the valid methods. Before, the method was silently dropped (`Pumping`) or the build crashed
  (`Compressing`, `Cooling`) (#59).

## 1.0.0 (2026-10-29)

First stable release: from here on cheme-as-code follows semantic versioning (ADR 0032). The
public interface (commands, plant-repository file formats and schemas, run records, the
`cheme serve` API and the documented Python API) changes incompatibly only in a new major
version. No breaking change since 0.8.0.

### Fixed

- Viewer fixtures carry a fixed `run_at`; the live API test names the failing answer (#48).
- Smoke test: CI gets a git identity for the run record's commit and checks it is committed (#49).
- `agent-cli/run.sh` is executable again (the repository's first commit dropped the bit) (#50).

### Changed

- Agent runner (`agent-cli/`): CI-fix runs are back, `night.py --since` sets the ledger start,
  design prompts research sources online with locators and keep per-process LCI overrides in the
  process folder (#52).
- Versioning: semantic versioning from 1.0.0 (ADR 0032); the contributing guide's "Moving a
  module" no longer relies on being pre-1.0.

## 0.8.0 (2026-10-28): initial public release

The first public version of cheme-as-code: the `cheme` toolkit, the viewer and the agent runner
in one repository, under AGPL-3.0-or-later. Earlier development is not part of this repository's
history ([docs/framework/monorepo-baseline.md](docs/framework/monorepo-baseline.md)).

### Toolkit (`cheme`, package `cheme-as-code`, import `chemeascode`)

- Plant repositories as plain files in git: `cheme init` (also generates the
  project-template repository), DEXPI 2.0.1 P&IDs through pyDEXPI, engineering lists in YAML with
  versioned JSON schemas (`cheme schema`, `cheme migrate`), decisions in Markdown.
- P&ID work: `cheme validate` with `file:line` findings and stable finding ids, `cheme fmt`,
  `cheme render` (SVG, PNG), a visual `cheme diff` and git integration (`cheme git-setup`,
  textconv), `cheme show`, `copy`, `move`, `rename`, `set`, `fragment`, `sheet` and the authoring
  API, ISO 10628-2 symbols with their registration numbers.
- Process engineering (`cheme process`): BFD/PFD, stream tables and balances, properties through
  thermo, separations, reactors and reactions, furnaces, electrochemical cells, simulation
  through DWSIM where installed.
- Chemistry, kinetics and microkinetics (`cheme chemistry`), control and cause-and-effect
  (`cheme control`, `cheme cause-effect`), safety and HAZOP studies (`cheme safety`), layout and
  3D models (`cheme layout`), datasheets (`cheme datasheets`), experiments (`cheme experiments`).
- Assessment (`cheme assess`): techno-economic analysis and life cycle assessment with
  provenance per value, uncertainty (Monte Carlo) and data-quality reporting; licensed
  databases are optional backends, never shipped (`cheme data fetch` for optional downloads).
- Engineering-step gates and sign-offs (`cheme check`, `status`, `impact`, `maturity`), GitHub
  issues (`cheme issues`), skills for coding agents copied into plant repositories
  (`cheme skills`), run records per agent or interactive session (`cheme runs`).
- `cheme serve`: the read-only HTTP API for the viewer; `cheme export-static` for snapshots.

### Viewer (`viewer/`)

- Vue 3 web viewer over a plant repository through `cheme serve` or a static snapshot: file tree,
  P&IDs as SVG with pan, zoom and side-by-side diff, schema-aware YAML tables, checks, maturity,
  process, reactions, layout (three.js), datasheets, LCA, cause and effect, control, issues,
  history and branches. Read-only.

### Agent runner (`agent-cli/`)

- Runs Claude agents (Claude Agent SDK) on ChemE-as-Code repositories with a hard dollar cap and
  guards on destructive commands, a supervisor for parallel jobs (`jobs.py`) and the orchestration
  of process-library case studies (`night.py`). Each run writes a run record through
  `cheme runs record` with the revisions of the toolkit and the runner, each from its own source.
