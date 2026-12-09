---
name: tech-fine-chemicals-and-api
description: Process knowledge for batch fine chemicals and active pharmaceutical ingredients (APIs) on multipurpose or GMP trains - route and step structure (reaction, work-up, isolation, salt formation, polishing crystallisation, drying, milling), solvent selection with the CHEM21 and GSK guides, solvent recovery versus incineration, batch sizing and campaigning, the GMP boundary from the regulatory starting material, impurity purge, salts, hydrates and polymorphs, and how to model it in ChemE-as-Code with semi-batch kinetics, crystallisers, filter-dryers, batch stills, the recipe and reactor-hazards. Use when drafting or reviewing a fine-chemical or API process.
---

# Fine chemicals and APIs (batch, multipurpose and GMP trains)

## Purpose and when to use

Use when the plant makes a fine chemical, an intermediate or an active pharmaceutical ingredient
(API) in batches: tens of kg to a few thousand t/a, several synthetic steps, each run in jacketed
stirred vessels followed by a work-up and an isolation. Four things set these plants apart from a
continuous chemical plant:

- The unit is the step, not the column. Each synthetic step is a sequence of operations in one or
  two vessels (charge, dose, react, quench, extract, distil, crystallise, filter, dry), and the
  plant is a train of general-purpose vessels that the steps borrow in turn.
- Solvent, not reactant, is most of the mass. Process mass intensity (PMI, total mass in per mass
  of product) for an API is commonly in the hundreds of kg/kg, and solvents and water are most of
  it (Jimenez-Gonzalez et al. 2011; Sheldon's E-factor of 25 to more than 100 for pharmaceuticals,
  Sheldon 2017). Solvent choice and recovery decide the cost, the waste and the LCA.
- Purity and solid form are the specification. An impurity that is not purged before the final
  isolation stays in the product, and the crystal form (salt, hydrate, polymorph) is part of the
  registered substance.
- Most steps are exothermic semi-batch reactions whose safety rests on dosing control. The
  thermal screening per step (MTSR, Stoessel's criticality class) is a design input, not a
  late check.

Related skills: `route-selection` and `reaction-evidence-search` (choosing and evidencing the
route), `reactions` (writing `reactions.yaml`, `semibatch` and `batch` models, reactor-hazards),
`process-design` (flowsheet, recipe, stills, crystallisers, dryers), `unit-ops-reactors`,
`unit-ops-crystallisation-and-solids`, `unit-ops-liquid-liquid-extraction`,
`unit-ops-distillation`, `separation-method-selection`, `process-safety`, `relief-scenarios`,
`utility-water-and-wastewater-treatment`, `tea` and `lca`. For fermentation-derived products and
biologics use `tech-bioprocessing`.

## Required inputs and missing inputs

Target molecule and its form (free base or acid, salt, hydrate, polymorph), annual quantity and
campaign pattern, the route with each step's stoichiometry, yield, solvent volumes (L per kg of
input), temperatures, times and dosing; the regulatory starting material (RSM); the work-up and
isolation of each step; solubility of each isolated intermediate and of the product in its
crystallisation solvents; the impurity profile and which step purges what; heats of reaction and
decomposition data (DSC or ARC: onset, energy, TD24) per step; the solvent recovery intent; the
train (dedicated or multipurpose, vessel sizes and materials). A patent or paper gives a route at
gram scale with chromatography and rotary evaporators; ask for, or mark `assumed` with the reason,
every value a plant needs that the lab procedure did not have. Never carry a yield or a TD24 from
one step or one compound to another.

## Workflow and tools

### 1. Route and step structure

Write each synthetic step as its operations, in order. A typical step and its last steps:

1. **Reaction.** Charge substrate and solvent, heat, dose the reactive reagent at a rate the
   jacket can cool (semi-batch), hold for post-reaction, sample (in-process control, IPC).
2. **Work-up.** Quench, pH adjustment, phase split, aqueous washes, filtration of salts or
   catalyst (a Pd/C or a carbon treatment), solvent swap by distillation to the isolation solvent.
3. **Isolation.** Crystallisation (cooling, evaporative, antisolvent or reactive), filtration or
   centrifuging, cake wash, drying. Isolate an intermediate when it purges impurities or is a
   storage point; telescope (carry the solution into the next step) when it does not. Each
   isolation costs yield (often a few per cent in the mother liquor, ASSUMED) and a vessel train.
4. **Salt formation.** Base or acid in a solvent where the salt crystallises; as a rule of thumb a
   pKa difference of at least 2 to 3 units between acid and base gives a stable salt (Stahl and
   Wermuth 2011). The counter-ion is a product decision, not a process one.
5. **Final (polishing) crystallisation.** Dissolve, polish-filter (0.2 to 1 um, into the clean
   area), crystallise under seeding and controlled cooling or antisolvent addition to the
   registered form and particle size, filter, wash, dry to the ICH Q3C residual solvent limits.
6. **Drying and milling.** Agitated filter-dryer or vacuum tray/conical dryer; then a jet or pin
   mill and a sieve to the particle size specification (for example d90) the formulation needs.

Count the operations per step and the isolations: they set the vessel occupancy and the cycle.

### 2. Solvent selection, recovery or incineration

- Rank candidate solvents with the CHEM21 guide (Prat et al. 2016: safety, health and environment
  scores, then recommended, problematic, hazardous, highly hazardous) and the GSK guide
  (Henderson et al. 2011; Alder et al. 2016). Water, ethanol, 2-propanol, 1-butanol, ethyl
  acetate, isopropyl acetate and anisole rank as recommended in CHEM21; dichloromethane and the
  dipolar aprotics DMF, DMAc and NMP rank hazardous (NMP, DMF and DMAc are reprotoxic and on the
  REACH candidate list). Check each solvent in the guide's table; do not rank from memory.
- For the final steps also check ICH Q3C: Class 1 solvents (benzene, carbon tetrachloride) are
  avoided, Class 2 have PDE-based concentration limits (for example dichloromethane 600 ppm,
  toluene 890 ppm, methanol 3000 ppm), Class 3 are acceptable up to 5000 ppm without
  justification (ICH Q3C(R9)). The dryer's residual moisture follows from these limits.
- Fewer solvents across the route mean fewer recovery columns, fewer cross-contamination checks
  and smaller tank farms. Solvent swaps by distillation are cheap when the new solvent boils
  higher; a swap to a lower-boiling solvent needs a put-and-take or constant-level distillation.
- Decide per solvent stream: recover (batch or continuous distillation, to reuse in the same step
  or a less critical one), send to a contractor for recovery, or incinerate (with energy
  recovery). Recovery usually wins on life-cycle impact for the common solvents (Raymond et al.
  2010); against it are mixed, wet or azeotropic streams, small volumes and GMP reuse
  restrictions. Recovered solvent used in the final steps needs its own specification. Record
  each decision with its reason: the LCA and the TEA depend on it.
- Volumes: lab procedures at 20 to 50 L/kg are common; plant steps aim lower, often 5 to 15 L
  solvent per kg of input (general practice, ASSUMED; Anderson 2012 discusses volume reduction).
  Volume sets the batch size a vessel holds.

### 3. Batch sizing and campaigning

- The vessel's working volume at its largest content (often the work-up or the solvent swap,
  not the reaction) sets the batch. Fill fraction typically 30 to 80 % of nominal volume
  (general practice, ASSUMED); minimum stirrable volume sets the lower end.
- Cycle per batch is the bottleneck unit's occupancy, including charge, heat-up, dosing,
  post-reaction, IPC wait, work-up, transfer and cleaning. Batches per year follow from the
  available hours less campaign changeovers.
- Dedicated train for a high-volume product (a few hundred t/a and up, ASSUMED) or a product
  with a hazard or potency that needs segregation (highly potent APIs, beta-lactams, cytotoxics);
  multipurpose train for low volume and many products, run in campaigns separated by changeover
  cleaning with health-based carry-over limits (EMA 2014 guideline on health-based exposure
  limits). Campaign scheduling over several products on one train, changeovers and shared
  equipment are not modelled in core yet (core#166); state campaign lengths and changeover times
  as `assumed` in `DESIGN.md` and size the single-product recipe.

### 4. GMP boundary, impurities and solid form

- ICH Q7 GMP applies from the introduction of the regulatory starting material into the process,
  with stringency rising toward the final steps; ICH Q11 (and its 2017 Q&A) sets how the RSM is
  chosen and justified. Steps before the RSM may run in a non-GMP fine-chemical plant; steps after
  it in a GMP area with qualified equipment, controlled materials and validated cleaning. Draw the
  boundary on the BFD.
- Impurities: ICH Q3A(R2) thresholds for reporting, identification and qualification (0.05 %,
  0.10 %, 0.15 % for a maximum daily dose up to 2 g), ICH M7 for mutagenic impurities (threshold
  of toxicological concern 1.5 ug/day for lifetime exposure), ICH Q3D for elemental impurities
  (catalyst metals such as Pd). For each impurity of concern, name the step that purges it and
  the purge factor (Teasdale et al. 2013): reactivity, solubility in the mother liquor,
  volatility. A purge that relies on one isolation is a risk to state.
- Solid form: polymorph, hydrate or solvate, and salt are specified and controlled (ICH Q6A
  decision trees). A late, more stable polymorph can stop supply (ritonavir, Bauer et al. 2001).
  The final crystallisation's solvent, water activity, temperature and seeding set the form; a
  hydrate needs the dryer's end point (temperature, vacuum, humidity) chosen not to dehydrate it.

### 5. Concept-stage model in ChemE-as-Code

How the library's batch plants do it (ChemE-as-Code/process-library): `ibuprofen-1` (HF
acylation dosed semi-batch, hydrogenation, carbonylation, washing, vacuum distillation,
crystallisation and drying), `paracetamol-1` (dissolution with carbon, semi-batch acetylation,
cooling crystallisation, centrifuge, wash, dryer, mother-liquor recycle), `acetylsalicylic-acid-1`
(semi-batch acetylation in recycled mother liquor, cooling crystallisation, filter-dryer with a
reslurry wash, acetic acid recovery in a still) and `4-aminophenol-1` (nitrobenzene hydrogenation,
strip, neutralisation, aniline distillation in stills, crystallisation, centrifuge, dryer). Each
has `process/flowsheet.yaml`, `reactions.yaml`, `materials.yaml` and `recipe.yaml`.

- **One block per step (or per isolated stage), steps inside.** Each operation that changes the
  composition is a flowsheet step; the flowsheet carries the year average, the recipe the batch.
- **Semi-batch kinetics with dosing.** A dosed exothermic step is `reactor: semibatch` with
  `batch: {dosing: [{stream, time}], ...}` and rate data in `reactions.yaml` (skill `reactions`).
  With `vessel.jacket.shortest_dosing: true` in the recipe, `cheme process recipe` reports the
  shortest dosing the jacket can cool; write it into `batch.dosing` yourself with that source.
  A step with only a sourced yield is `reactor: conversion`, a closed batch `reactor: batch`.
  Hydrogen fed on demand at constant pressure is a dose `{stream, on_demand: {gas: H2, pressure,
  kla, henry}}` (ADR 0087, `examples/process-hydrogenation`): the uptake is min(kinetics, kLa
  (c* - c_L)); `process reactors` gives the H2 drawn, its peak rate (regulator, compressor) and
  the share of the batch the transfer limits; reactor-hazards warns `gas-limited` where the
  nitro compound accumulates. Give a measured or sourced kLa and a Henry constant for the batch's
  solvent (water's, Sander 2023, does not hold in an organic one); never invent either.
- **Thermal screening per step.** `cheme process reactor-hazards` gives dT_ad, the MTSR (over
  the dosing for a semi-batch), the MTT and Stoessel's criticality class. Give `hazard: {td24,
  provenance, source}` from DSC or ARC data and `hazard.mtt` or `hazard.mtt_from` where the
  default is wrong; never estimate a TD24. With sourced DSC or ARC kinetics,
  `hazard.decomposition: {onset, dH_d, Ea, A, cp, mass_fraction, provenance, source}` gives the
  TD24 and the TMRad (ADR 0088); a given `hazard.td24` that disagrees by more than 5 K is
  reported. Components with a `smiles` are screened for energetic groups. Classes 3 to 5 are
  warnings and go to `process-safety`.
- **Work-up.** Extraction as `cheme process extract` (`process/extraction.yaml`) where an LLE
  system is sourced, else a separator with `recovery:`. For pH-dependent splits and salt
  formation in water, `cheme chemistry speciation` (ADR 0084, skill `aqueous-speciation`) gives
  the species fractions at a pH, or the titrant to reach one, from sourced pKa values; carry the
  result into the split with that source. It is a screening speciation, not an LLE model.
- **Batch stills and solvent swaps.** `still:` on the distilling step (Raoult with sourced
  Antoine data, `feed` for a swap, `cuts` for a vacuum ramp, `still.column` for a batch
  rectification); `cheme process stills` reports cuts, residue, boil-up time and energy per
  batch. A continuous solvent-recovery column is a flowsheet column with specified splits, its
  stages from `cheme datasheets fill` (Fenske-Underwood-Gilliland). A resin step (adsorption,
  ion exchange, chromatographic purification, decolourising on a resin bed) is a `column:` step
  (ADR 0083); `cheme process columns` reports buffers, eluate, cycles and resin per batch.
- **Crystalliser, filter, dryer.** `crystallizer:` with `basis: solubility` (sourced solubility)
  or `basis: yield`, its `separation:` or a following `solid_separation:` (cake liquid, a
  `wash:`), and `dryer:` (volatiles to a `residual_moisture`, from the ICH Q3C limit);
  `cheme process crystallizers` reports yields, balances and duties. Antisolvent crystallisation
  takes `crystallizer.solubility.table` with the antisolvent as the crystallizer's spectator
  (ADR 0091), from sourced solubility over temperature and antisolvent fraction; without such
  data use `basis: yield` with the source's yield. A filter-dryer is one unit procedure
  in the recipe with `units: [...]` and `filter` and `dry` operations `from:` the steps. A mill
  or sieve is a specified split with a stated energy per kg.
- **Recipe.** `process/recipe.yaml` holds `batch_size` (the stream and the amount per batch),
  `hours_per_year` and the unit procedures with their operations (`charge`, `heat`, `dose`,
  `react`, `cool`, `transfer`, `distil`, `filter`, `dry`, `column`, `clean`, `hold`); durations come from
  the step models through `from:` where they exist. `cheme process recipe` gives the cycle, the
  bottleneck, batches per year and the Gantt chart (`--svg`); `cheme.recipe-basis` names the batch
  size that meets the flowsheet's rate.
- **PMI and solvent balance.** `cheme assess metrics --by-step` (ADR 0086, skill
  `pharma-green-metrics`) gives PMI by class (reagents, solvents, water) and by step, the
  E-factors, atom economy and RME; set a material's `pmi_class` in `materials.yaml` where the
  default rule is wrong, and state the result in `DESIGN.md`. `cheme assess lca` and `cheme assess tea` take the solvent make-up and the waste
  streams as they are on the flowsheet, so each solvent's fate must be a stream.
- **Property method.** Ideal liquid with Antoine data is usual for screening a still; state its
  limits for polar and aqueous mixtures (skill `thermodynamic-model-selection`).

## Validation and failure handling

- Is the PMI stated per step and overall, with its basis (all inputs, water included), and
  compared with a published value for the class (ACS GCI Pharmaceutical Roundtable)?
- Is each solvent ranked in CHEM21 or GSK, and does each solvent stream of each step have a
  fate (recovered and where reused, sent out, incinerated) with the reason?
- Is the recovered fraction per solvent per step stated, and does the make-up close the balance?
- Does each exothermic step have a `cheme process reactor-hazards` result with its Stoessel
  class, a sourced TD24 (or the missing TD24 named as an open item) and the MTSR during dosing?
- Is the GMP boundary at a justified RSM drawn, and each impurity of concern assigned a purge
  step?
- Is the final crystallisation tied to a specified form (salt, hydrate, polymorph) and the
  dryer's end point to the ICH Q3C limits without changing that form?
- Does `cheme process recipe` close the annual rate with the declared batch size, with cleaning
  and IPC waits in the cycle, and are the campaign assumptions stated?
- Are the mother liquors, aqueous washes and spent carbon or catalyst streams with a destination
  (recycle, recovery, wastewater treatment, incineration)?

## Outputs and provenance

`DESIGN.md` holds the route and step list, the RSM and GMP boundary, the solvent decisions per
step with their guide ranking and fate, the impurity purge map, the solid-form decision, the
train choice and campaign assumptions, PMI per step and overall, and each step's thermal screening
result. Numbers live in `process/flowsheet.yaml`, `reactions.yaml`, `materials.yaml` and
`recipe.yaml`, each with `provenance` and `source`; lab-scale values carried to plant scale are
`assumed` with the reason.

## Required human judgment

Choice and justification of the regulatory starting material, the impurity control strategy, the
solid form and its specification, cleaning validation and carry-over limits, the reuse of
recovered solvent in GMP steps, scale-up of dosing, mixing and crystallisation, calorimetry and
the process safety assessment, and the regulatory filing. This skill certifies none of them.

## References

- Prat, D. et al. (2016) CHEM21 selection guide of classical- and less classical-solvents.
  Green Chem. 18, 288-296. https://doi.org/10.1039/C5GC01008J
- Henderson, R. K. et al. (2011) Expanding GSK's solvent selection guide. Green Chem. 13,
  854-862. https://doi.org/10.1039/C0GC00918K
- Alder, C. M. et al. (2016) Updating and further expanding GSK's solvent sustainability guide.
  Green Chem. 18, 3879-3890. https://doi.org/10.1039/C6GC00611F
- Jimenez-Gonzalez, C. et al. (2011) Using the right green yardstick: why process mass intensity
  is used in the pharmaceutical industry to drive more sustainable processes. Org. Process Res.
  Dev. 15, 912-917. https://doi.org/10.1021/op200097d (ACS GCI Pharmaceutical Roundtable PMI).
- Sheldon, R. A. (2017) The E factor 25 years on. Green Chem. 19, 18-43.
  https://doi.org/10.1039/C6GC02157C
- Raymond, M. J.; Slater, C. S.; Savelski, M. J. (2010) LCA approach to the analysis of solvent
  waste issues in the pharmaceutical industry. Green Chem. 12, 1826-1834.
- Anderson, N. G., *Practical Process Research and Development*, 2nd ed. (Academic Press 2012).
- Stoessel, F., *Thermal Safety of Chemical Processes*, 2nd ed. (Wiley-VCH 2020): criticality
  classes, MTSR, TD24.
- Stahl, P. H.; Wermuth, C. G. (eds), *Handbook of Pharmaceutical Salts*, 2nd ed. (Wiley-VCH
  2011).
- Teasdale, A. et al. (2013) Risk assessment of genotoxic impurities in new chemical entities:
  strategies to demonstrate control. Org. Process Res. Dev. 17, 221-230.
- Bauer, J. et al. (2001) Ritonavir: an extraordinary example of conformational polymorphism.
  Pharm. Res. 18, 859-866.
- ICH Q7 (GMP for APIs), Q11 (development and manufacture of drug substances, and Q&A 2017),
  Q3A(R2) (impurities), Q3C(R9) (residual solvents), Q3D (elemental impurities), Q6A
  (specifications), M7 (mutagenic impurities). https://www.ich.org/page/quality-guidelines
- EMA (2014) Guideline on setting health based exposure limits for use in risk identification in
  the manufacture of different medicinal products in shared facilities (EMA/CHMP/CVMP/SWP/169430/2012).
- Library examples (ChemE-as-Code/process-library): `processes/ibuprofen-1`,
  `processes/paracetamol-1`, `processes/acetylsalicylic-acid-1`, `processes/4-aminophenol-1`.
- Core issue for a capability not yet on main: core#166 (campaigns on a multipurpose train).
- General practice, ASSUMED: solvent volumes per kg, fill fractions, mother-liquor losses per
  isolation, the volume above which a dedicated train pays. Verify before use.
