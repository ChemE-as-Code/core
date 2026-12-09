---
name: tech-bioprocessing
description: Process knowledge for fermentation and cell-culture plants - batch, fed-batch, continuous and perfusion operation, yields, titres and productivities, oxygen transfer and the heat of fermentation, sterilisation, downstream processing for biologics and bulk bio-chemicals, WFI, clean steam, CIP/SIP, single-use versus stainless - and how to model them at concept stage in ChemE-as-Code with yield-based reactions and biomass as a component. Use when drafting or reviewing a bioprocess flowsheet.
---

# Bioprocessing (fermentation, cell culture, downstream)

## Purpose and when to use

Use when the plant makes its product with living cells: a bulk bio-chemical (lactic acid, ethanol,
succinic acid, amino acids) from sugars with bacteria or yeast, or a biologic (antibody, enzyme,
vaccine) from mammalian or microbial cells. Three things set these plants apart from a chemical plant:

- The reactor is slow, dilute and aseptic. Product concentration (titre) is grams per litre, not
  tens of percent, so water handling and the downstream train dominate equipment and energy.
- The catalyst grows. Cell mass is a product of the reaction, consumes substrate and must be
  removed, inactivated and disposed of.
- For biologics, purity and sterility are the specification; for bulk products, cost per kg is.
  The same unit (chromatography, say) can be standard in one and unaffordable in the other.

Related skills: `unit-ops-reactors` (vessel and agitation basics), `separation-method-selection`
(choosing the downstream steps), `reactions` (writing the reaction set), `process-design` (blocks,
streams, recipe), `utility-systems` and `utility-steam-and-condensate` (plant steam and cooling),
`unit-ops-evaporation` and `unit-ops-distillation` (bulk product recovery), `tea` and `lca`.

## Required inputs and missing inputs

Organism or cell line, operating mode, substrate and medium, product and its grade, capacity,
titre, yield and productivity, cycle time and turnaround, temperature and pH, aeration need. A
literature or vendor source rarely gives all of them for one strain; ask, and record each value
with its source or as `assumed`. Never carry a titre from one organism or product class to another.

## Workflow and tools

Engineering guidance only; core has no growth or product-formation kinetics. Steps:

1. **Mode.** Batch: simple, low productivity, long turnaround share. Fed-batch: the default for
   both microbial high cell density and mammalian culture, because feeding limits substrate
   inhibition and overflow metabolism. Continuous (chemostat): highest volumetric productivity for
   stable, growth-associated products (fuel ethanol, biogas), but contamination and strain drift
   make it rare for anything else. Perfusion: cells retained (ATF/TFF or settler) and medium
   exchanged at about 1 to 2 vessel volumes per day (general practice, ASSUMED); used for unstable
   proteins and intensified biologics.
2. **Performance numbers.** Fix three: yield (g product / g substrate, against the theoretical
   from stoichiometry), titre (g/L at harvest), and productivity (g/(L h), counted over the whole
   cycle including turnaround, not just the production phase). Typical ranges (general practice,
   ASSUMED unless the project source gives them): bulk organic acids and ethanol 50 to 150 g/L at
   1 to 3 g/(L h) and yields near 0.4 to 0.9 g/g; CHO fed-batch antibodies about 1 to 10 g/L over
   10 to 16 days (Kelley 2009 describes industrial titres of several g/L; check the
   project's own source).
3. **Oxygen transfer** for aerobic cultures. Required OTR = OUR; available OTR = kLa (C* - C).
   Oxygen solubility in broth is low (order 0.2 mmol/L against air at 37 degC; Doran, Ch 10), so
   high-density aerobic microbial cultures are often oxygen-transfer limited and set the agitator
   power, air rate, back pressure or oxygen enrichment. Mammalian cultures need one to two orders
   of magnitude less oxygen; there the limits are shear, foam and CO2 stripping.
4. **Heat of fermentation.** Aerobic metabolic heat is close to 460 kJ per mol of O2 consumed
   (Cooney et al. 1969; Doran, Ch 5), so the cooling duty follows from the OUR. Add agitator
   power, which ends up as heat. Anaerobic fermentations release far less; take the heat of
   reaction from formation enthalpies where they exist.
5. **Sterilisation.** Medium by batch heating in the vessel (around 121 degC, tens of
   minutes) or continuous heat-and-hold (around 140 degC, seconds to minutes; general practice,
   ASSUMED); heat-labile media and
   all air by 0.2 um filtration. The vessel by SIP. Count heat-up and cool-down in the cycle:
   the recipe's `sterilise` operation does (jacket times with the vessel's metal, ADR 0063 and
   0090); the kill itself (a Del factor) is not modelled, so state the hold's source.
6. **Downstream.**
   - Cell removal: centrifuge (bulk, microbial), depth filtration or microfiltration; for
     biologics the cells are disposed of, for intracellular products they are disrupted first.
   - Biologics: capture chromatography (Protein A for antibodies), low-pH viral inactivation,
     polishing (ion exchange, mixed mode), virus-retentive filtration, UF/DF to the formulation
     buffer, sterile filtration. Viral clearance is expected from two or more effective steps that work by
     different mechanisms (ICH Q5A(R2)); the log reduction claimed per step is a validation
     result, not a design input.
   - Bulk bio-chemicals: precipitation or reactive extraction, evaporation, crystallisation,
     distillation or esterification-and-hydrolysis; chromatography only as a polishing step with
     long resin life. Here the water removed sets the energy, so look at evaporator effects and
     MVR (`unit-ops-evaporation`).
7. **Media and utilities.** WFI (by distillation or, under current pharmacopoeias, membrane
   systems), purified water, clean steam for SIP and humidification, CIP skids (caustic, acid,
   rinse), process gases through sterile filters, chilled glycol. WFI is not sterile: it is
   usually stored hot and recirculated to keep microbial growth down, or held ambient with
   periodic sanitisation (ISPE Baseline Guide Vol. 4). Buffer and medium preparation is
   often the largest volume of the plant; size it.
8. **Single-use versus stainless.** Single-use (bioreactors commonly up to about 2000 L, a
   few larger; bags, tubing, filters, membrane chromatography) removes CIP/SIP, cleaning validation and much WFI and steam,
   and suits multi-product and clinical plants; it adds consumable cost and plastic waste and caps
   vessel size. Stainless suits large, dedicated, single-product trains and all bulk fermentation.
   State the choice; it changes the utility list, the water balance and the LCA.

### Concept-stage model in ChemE-as-Code

How the library's `lactic-acid-1` and `monoclonal-antibody-1` plants do it, and the pattern to follow:

- **Reactions as conversions, not kinetics.** Write the fermentation as parallel net reactions
  in `reactions.yaml`, each with a `conversion` of the substrate (product, by-products, cell mass),
  the source's yields split across them, the rest of the substrate left in the broth. Neutralising
  agents (lime, ammonia, NaOH) enter the net reaction when the pH is held during the run.
- **Biomass is a component.** A lump in `materials.yaml` with an element formula per C-mol so
  the growth reaction balances: the average CH1.8O0.5N0.2 (Roels 1983; Doran 2013, Section
  4.6.1), the wastewater C5H7NO2 (written CH1.4O0.4N0.2), or a measured one. Fractional counts
  are accepted only on a declared lump: give `elemental_composition: {source: ...}` (and `ash`),
  or give its `mass_fractions` (C, H, N, O, S, P; `basis: dry`, or `wet` with `moisture`) and
  leave `formula` out to have it derived (ADR 0081). `molar_mass` is per C-mol without ash
  (24.63 for CH1.8O0.5N0.2); the ash and the water are components of their own, so the reaction
  conserves mass. `validate` reports an undeclared fractional formula, a formula that disagrees
  with the mass fractions and a molar mass that disagrees with the formula
  (`cheme.process-lump-*`). Say which elements are not carried (P, S, ash) as a limit.
- **Media are lumps too.** `domains/chemistry/data/biomass-and-media.yaml` lists standard lumps
  with source and variability: biomass formulas, and the proximate composition (dry matter,
  sugar, nitrogen, ash) of beet molasses, corn steep liquor and yeast extract as ASSUMED ranges.
  No element formula is standard for a medium: derive one from the supplier's or a measured
  ultimate analysis, cite it, and state the lot-to-lot variability. Host-cell protein and DNA
  are further lumps with an assumed molar mass.
- **Titre as a calibration.** Calibrate a product conversion to the source's titre per batch and
  record the calibration; an implied yield that is high is an open input, not a result.
- **Batch cycle as a recipe.** The fermenters' cycle (fill, sterilise, run, harvest, CIP/SIP,
  turnaround) goes in the recipe (`cheme process recipe`); the flowsheet carries the year average.
  The seed train is `seed_train:` on the fermenter's unit procedure, each stage a vessel counted
  in the cycle; `sterilise`, `sip` and `cip` operations give their steam and chemicals per batch
  (ADR 0090). Every figure below is an example, not a design value:

  ```yaml
  - id: FERM
    unit: R-101
    vessel: {volume: 160, metal_heat_capacity: 20000, provenance: assumed,
             jacket: {u: 500, area: 60, heating_temperature: 413.15,
                      coolant_temperature: 293.15, provenance: assumed}}
    seed_train:
      - {id: S1, volume: 1, duration: {value: 24, provenance: assumed}}
      - {id: S2, volume: 10, inoculum_ratio: 0.1,        # checked against S1's transfer
         vessel: {jacket: {...}, provenance: assumed},   # sized: 10 / 0.8 -> 12.5 m3
         operations: [...]}
    operations:
      - {id: sterilise, kind: sterilise, sterilise: {mode: batch, volume: 110,
         start_temperature: 298.15, end_temperature: 310.15,   # hold 121 degC by default
         hold: {value: 30, unit: min, provenance: assumed}, provenance: assumed}}
      - {id: inoculate, kind: inoculate, duration: {value: 1, provenance: assumed}}
      - {id: ferment, kind: react, duration: {value: 40, provenance: assumed}}
      - {id: harvest, kind: transfer, duration: {value: 3, provenance: assumed}}
      - {id: cip, kind: cip, duration: {value: 3, provenance: assumed},
         uses: [{id: caustic, solution: caustic, amount: 5, unit: m3, provenance: assumed},
                {id: rinse, material: water, amount: 20, unit: m3, provenance: assumed}]}
      - {id: sip, kind: sip, sterilise: {mode: vessel, start_temperature: 298.15,
         heat_up: {value: 1, provenance: assumed},
         hold: {value: 30, unit: min, provenance: assumed}, provenance: assumed}}
  ```

  Continuous heat-and-hold is `mode: continuous` with `flow` (m3/h) and `heat_recovery`. The
  sterilisation's defaults (121 degC, a water-like medium, steam at 300 kPa(a)) are reported as
  assumed; give the plant's. Media, buffers and cleaning solutions go in
  `process/solutions.yaml` (`cheme process solutions` makes them up to kg and fractions):

  ```yaml
  schema: cheme/solutions/v1
  kind: solutions
  solutions:
    - id: caustic
      role: cleaning
      components: [{material: NaOH, wt_percent: 2, provenance: assumed}]   # water the rest
    - id: medium
      role: medium
      volume: {value: 110, unit: m3, provenance: assumed}
      density: {value: 1030, provenance: assumed, source: ...}   # else 1000, water-like
      components:
        - {material: glucose, g_per_L: 40, provenance: given, source: ...}
        - {material: NaCl, molarity: 0.1, provenance: given, source: ...}
  ```

  In `lca/lca.yaml` a consumable takes the uses with `from_recipe: ["FERM/cip/caustic/NaOH"]`
  or `["*/steam"]` (the keys `cheme process recipe` lists) instead of a hand-typed `per_batch`.
- **Downstream as component separators** on stated, mostly assumed, recoveries until a vendor
  or a source gives them. Broth heat capacity at water's per kg is a usual, stated assumption.
- **Property method.** No benchmarked package covers a culture broth; mark the method a
  placeholder rather than claiming VLE for a protein solution.

## Validation and failure handling

- Does the carbon balance close: substrate in = product + by-products + cell mass + CO2 + left?
  An unaccounted 10 % of carbon is often missing CO2.
- Is productivity counted over the full cycle including turnaround and sterilisation, and is
  the seed train in the recipe (each stage's vessel and inoculum ratio) rather than lumped?
- Do the media and buffers close (`cheme process solutions`), and do steam, caustic, acid and
  water per batch reach the LCA through `from_recipe`?
- Does the cooling duty match OUR x 460 kJ/mol O2 plus agitation for an aerobic culture?
- Is the off-gas (CO2, water, entrained aerosol) a stream with a destination and an exhaust filter?
- Biologics: are there two orthogonal viral clearance steps, a cell inactivation and disposal
  route, and a closed, sterile boundary from medium to drug substance?
- Bulk: is the water evaporated per kg product stated, and does the waste (gypsum, cell mass,
  spent medium) have a fate?
- Single-use: are bags and filters counted as consumables in `tea` and as waste in `lca`?

## Outputs and provenance

Record mode, organism, yields, titre, productivity, cycle, oxygen and heat basis, the downstream
sequence and recoveries, the single-use/stainless decision and each source in `DESIGN.md`; reactions
in `reactions.yaml`, lumps in `materials.yaml`, the batch cycle in `recipe.yaml`.

## Required human judgment

Strain or cell-line performance, scale-up of oxygen transfer and mixing, GMP classification and
cleanroom grades, viral safety and validation, containment class of the organism, regulatory
filing. This skill certifies none of them.

## References

- Doran, P. M., *Bioprocess Engineering Principles*, 2nd ed. (Academic Press 2013): Ch 4 (biomass
  formula, stoichiometry), Ch 5 (heat of fermentation), Ch 10 (oxygen transfer), Ch 14
  (reactor engineering, sterilisation).
- Roels, J. A., *Energetics and Kinetics in Biotechnology* (Elsevier Biomedical 1983): the
  average biomass composition CH1.8O0.5N0.2.
- Hoover, S. R.; Porges, N. (1952) Assimilation of dairy wastes by activated sludge II. Sewage
  and Industrial Wastes 24(3), 306-312: C5H7NO2.
- ADR 0081 and `domains/chemistry/data/biomass-and-media.yaml`: lumps by elemental composition.
- Cooney, C. L.; Wang, D. I. C.; Mateles, R. I. (1969) Measurement of heat evolution and correlation
  with oxygen consumption during microbial growth. Biotechnol. Bioeng. 11, 269-281.
- Kelley, B. (2009) Industrialization of mAb production technology. mAbs 1(5), 443-452.
  https://doi.org/10.4161/mabs.1.5.9448
- ICH Q5A(R2), Viral safety evaluation of biotechnology products derived from cell lines of human
  or animal origin (2023). https://www.ich.org/page/quality-guidelines
- ISPE Baseline Guide Vol. 4, Water and Steam Systems, 3rd ed. (ISPE 2019).
- Library examples (ChemE-as-Code/process-library): `processes/lactic-acid-1`,
  `processes/monoclonal-antibody-1` (reactions.yaml, materials.yaml, recipe.yaml).
- General practice, ASSUMED: perfusion rates, sterilisation temperatures, typical titre and
  productivity ranges for bulk products, single-use vessel size limit. Verify before use.
