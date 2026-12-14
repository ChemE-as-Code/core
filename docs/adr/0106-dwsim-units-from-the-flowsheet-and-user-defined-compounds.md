# 0106. DWSIM units from the flowsheet, and user-defined compounds by opt-in

- **Status:** Proposed
- **Date:** 2026-12-13
- **Builds on:** ADR 0102 (a compressor's and a pump's `efficiency` on the step)

## Context

Process-library entries that propagate cleanly did not simulate in DWSIM 9.0.5, for four
reasons:

1. **Pumps and compressors.** A `Pumping` or `Compressing` step needed `outlet_pressure` (or
   `pressure_increase`) and `efficiency` in `process/simulation.yaml`, although the flowsheet
   already states the outlet stream's pressure and, since ADR 0102, the step's `efficiency`
   (`isentropic` or `polytropic`). Repeating them in two files lets them drift apart.
2. **Feed/effluent exchangers.** Library flowsheets draw a process-process exchanger as two
   steps, a cooler on the hot stream and a heater on the cold one, joined by one energy stream.
   translate refused an energy stream between two units ("give each unit its own energy
   stream"), and two separate heaters would leave their duties untied.
3. **Two-phase reactors.** DWSIM's reactors always have a vapour and a liquid outlet. A reactor
   with one outlet in the flowsheet left by the vapour one; liquid formed in it went to a
   hidden outlet and failed the run, so a reactor followed by a flash could not be simulated when
   the reactor condenses.
4. **Compounds DWSIM lacks.** Epichlorohydrin (106-89-8), 2,3- and 1,3-dichloropropanol
   (616-23-9, 96-23-1) and 3-chloro-1,2-propanediol (96-24-2) are not in DWSIM 9.0.5's
   databases (checked in the image). DWSIM accepts user compounds (`ConstantProperties` with
   `OriginalDB = "User"`, ChemSep equation numbers for its correlations), but a compound made
   up silently from estimates would pass for data.

The DWSIM version stays 9.0.5 (image `cheme-dwsim:9.0.5`).

## Decision

`cheme process simulate` with DWSIM:

1. **Compressor and pump defaults.** A compressor or pump step with neither `outlet_pressure`
   nor `pressure_increase` in its spec takes the pressure its outlet stream has in the case
   (given or assumed, not calculated); with no `efficiency`, the step's `efficiency`
   (ADR 0102). A step's `polytropic` efficiency runs DWSIM's polytropic compressor path
   (`ProcessPathType.Polytropic`, `PolytropicEfficiency`); a pump refuses a polytropic one, and
   the IDAES backend refuses the polytropic path. Each value taken is a
   `cheme.process-sim-default` info finding. A spec in `simulation.yaml` still wins.
2. **Exchangers drawn as two sides.** An energy stream whose two ends are steps that map to a
   heater or a cooler, each with one material stream in and one out, joins them into one DWSIM
   `HeatExchanger` with id `<hot>+<cold>` (the hot side is the step the energy stream leaves),
   its inlets and outlets hot first, `steps: [hot, cold]` in the model and the run record.
   Exactly one of these fixes it, on either step's spec: `outlet_temperature` (of that side),
   `approach` (new `UnitSpec` field, K: DWSIM's pinch-point mode, `MITA`) or `duty` (on the hot
   step negative, on the cold positive, else it runs against the energy stream). With none, the
   one outlet temperature the flowsheet gives a side (given or assumed) fixes it; with both
   sides' or none, the case is refused. Each step's `pressure_drop` is its side's (0 when not
   given). `approach` is also accepted on a `heat_exchanger` spec; `min_approach` stays a check.
   The joining energy stream gets the exchanged heat. A solved exchanger whose hot side's inlet
   is the colder fails the run with a message to reverse the energy stream.
3. **A reactor's one outlet is its whole effluent.** A conversion, equilibrium or Gibbs reactor
   with one outlet passes vapour and liquid on it; with two, the vapour on the first and the
   liquid on the second (unchanged). The worker wires DWSIM's outlet that carries the effluent
   to the model's outlet, and joins both phases through an internal mixer when both carry
   flow. It solves once wired for vapour; when the effluent is liquid or two-phase it solves
   again, wired for what it found (DWSIM's mixer copies a single flowing inlet to its outlet
   without its enthalpy, so the mixer is used only for two phases). A second pass that still
   disagrees is a run message.
4. **User-defined compounds by opt-in.** A component with `simulator_compound: user-defined`
   (new `Component` field in `process/materials.yaml`) is registered in DWSIM from its
   constants: molar mass, critical temperature and pressure, acentric factor, normal boiling
   point, ideal-gas heat capacity (polynomial), vapour pressure (DIPPR 101 or Antoine) and,
   where it takes part in a simulated reaction, its ideal-gas formation enthalpy; optionally
   critical volume and compressibility and the Rackett Z (from chemicals). Each comes from the
   component's own `molar_mass`, `critical`, `normal_boiling_point`, `ideal_gas` and
   `vapour_pressure` in `materials.yaml` first, else from chemicals and thermo (extra `props`,
   `integrations/thermo.py: simulation_compound`), which are consulted only when a needed
   constant is not in `materials.yaml`. Every constant enters the model with its value, unit
   and source (so the model fingerprint covers them) and the run record lists them per compound
   (`user_compounds`). An info finding (`cheme.process-sim-user-compound`) summarises them and
   names those that are estimates (Joback, Lastovka, Lee-Kesler, ...). Refused, as an error at
   the component's line in `materials.yaml`: a needed constant neither source gives; a property
   package other than PR, PR78 or SRK (activity models would run it without interaction
   parameters); a Gibbs reactor, or an equilibrium reaction without `equilibrium_constant`
   (DWSIM would need the compound's Gibbs energy of formation); a component that
   `simulation.yaml` also maps to a DWSIM compound. Without the opt-in a compound DWSIM lacks
   fails as before, the message now naming the opt-in.

## Consequences

- Positive: library flowsheets simulate with what they already state; pressures and
  efficiencies are stated once. Feed/effluent exchangers are solved as exchangers, with a
  pinch-point spec. Condensing reactors feed their flash. Chlorohydrin chemistry runs in
  DWSIM 9.0.5 with every borrowed constant traceable to its source.
- Negative: a one-outlet reactor whose effluent has liquid costs a second DWSIM solve. A
  user-defined compound's results rest on its constants; chemicals' ideal-gas heat capacity for
  the chlorohydrins is Joback's (estimated), which the finding says. A plant without the
  `props` extra must record every needed constant in `materials.yaml`.
- Known limitations: 3-chloro-1,2-propanediol (96-24-2) has no vapour pressure in chemicals or
  thermo 1.5.2, so it is refused until `materials.yaml` records `vapour_pressure` with a source.
  The kinetic PFR keeps one outlet; reactors keep one inlet. A compressor step drawn as an
  energy stream only (no `Compressing` step) is not a compressor. Activity-coefficient packages
  with user-defined compounds remain refused until interaction parameters for them can be
  given.

## Evidence

- `src/chemeascode/domains/process/simulation/translate.py` (`_machine_defaults`,
  `_exchanger_sides`, `_paired_exchanger`, `_user_compounds`),
  `src/chemeascode/domains/process/simulation/user_compounds.py`,
  `src/chemeascode/integrations/thermo.py` (`simulation_compound`),
  `src/chemeascode/integrations/dwsim_worker.py` (`_register`, `_expand_reactor_liquids`,
  `_reactor_phases`, `_exchanger_sides`), `record.py`, `energy.py`, `run.py`,
  `simulation/schema.py` (`UnitSpec.approach`), `process/schema.py`
  (`Component.simulator_compound`).
- `tests/test_process_simulate_units.py`: translation tests and DWSIM runs
  (`CHEME_DWSIM_TESTS=1`) of a pump and a polytropic compressor, an exchanger drawn as two
  sides (outlet temperature and approach), a reactor condensing into a flash and one with two
  outlets, user-defined n-hexane against DWSIM's own, and dehydrochlorination of
  1,3-dichloro-2-propanol to epichlorohydrin as user-defined compounds.
