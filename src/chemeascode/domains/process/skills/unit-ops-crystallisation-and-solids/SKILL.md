---
name: unit-ops-crystallisation-and-solids
description: Crystallisers, filters and centrifuges, solids dryers, mills and classifiers - supersaturation and metastable zone, crystal size distribution and seeding, cake moisture and washing, drying energy per kg of water, size reduction energy, and how a solids train is written as split fractions, cake moisture and duties at concept stage. Use when a solids train is designed or reviewed.
---

# Crystallisation and solids handling

## Purpose and when to use

A solids train turns a solution into a dry, sized product: crystallise (or precipitate), separate
the crystals from the mother liquor, wash the cake, dry it, and mill or classify it. Use this skill
when a flowsheet has such a train, or when a crystallisation is weighed against distillation,
extraction or evaporation (`separation-method-selection` ranks the methods; this skill does not).
The steps are coupled: the crystal size the crystalliser makes sets how fast the cake filters, how
much liquor it holds, how well it washes and how much water the dryer must remove. Review the train
as one unit, not as four.

## Required inputs and missing inputs

Solubility of the product in the solvent (and in the mother liquor if impurities are present) over
the temperature range, with its source; heat of crystallisation; the impurities and whether they
co-crystallise or stay in the liquor; heat sensitivity and melting point; the product
specification (purity, residual solvent or moisture, particle size, flow behaviour); the solvent's
flammability; and the dust's explosion data (`Kst`, minimum ignition energy, limiting oxygen
concentration) or that it is unknown. Ask for what is missing; never invent a solubility.

## Workflow and tools

Screen measured solubilities with `cheme chemistry solubility SOLUTE --json` (BigSolDB,
chemistry extra). Check the original references and temperature coverage. Use
`--table --solvent S` for crystalliser points or add `--antisolvent A` for a table at
shared temperatures. Only neat endpoints are measured. Verify mixture interpolation
and replace the antisolvent name with the plant component id before use.

Mostly engineering guidance; crystalliser kinetics, filter and centrifuge rating, dryer sizing and
mill sizing are not calculated beyond what is listed here. Core's calculations for a solids train
(details in `separation-method-selection`, "specified, solids", and `process-design`):

- crystallisation as `crystallizer:` on the flowsheet step, `basis: solubility` with sourced data,
  cooling or `evaporation:` (with a `vapour` outlet and `energy.latent_heat`), a precipitation's
  other dissolved components as `spectators:`; `cheme process propagate` fills the outlets and
  `cheme process crystallizers` reports yield, recovery, balances and duty;
- the filter or centrifuge as the crystalliser's own `separation:` or a following
  `solid_separation:` (solid recovery and the liquid the cake holds); with `filtration:` and a
  specific cake resistance, Ruth's constant-pressure filtration time for the recipe; a displacement
  wash as `solid_separation.wash:` (its own inlet, a wash efficiency); a reslurry wash as a second
  crystalliser fed by cake and wash liquid;
- a batch filter-dryer or vacuum dryer as `dryer:` (volatiles dried to a `residual_moisture`; duty
  from heat capacities, latent heats and the vessel; drying time from a `drying_rate` and the
  vessel's heated area); in `process/recipe.yaml` one unit procedure `units: [filter, wash,
  filter, dryer]` when these run in one vessel;
- an antisolvent (drowning-out) crystallisation as `crystallizer:` with the antisolvent as its
  one spectator and `solubility.table:` over temperature and the antisolvent's solute-free mass
  fraction (see "Antisolvent and hydrates" below); a hydrate's bound water at the dryer as
  `dryer.hydrate:`;
- anything without a model (a continuous convective dryer, a mill, a classifier) as a specified
  split, `recovery:` on the step or `SplittingMaterial` with `split:`, and its duty as a stated
  energy per kg, with `provenance` and `source`, or ASSUMED.

### Crystallisation

Supersaturation drives everything: the concentration above saturation, as a difference `C - C*`,
a ratio `S = C / C*` or a relative value `S - 1`. Up to the metastable limit a clear solution does
not nucleate on its own in a practical time; crystals present grow. Beyond it, nucleation is
spontaneous and fast, giving fines. The metastable zone width (MSZW) is not a property of the
substance alone: it narrows with slower cooling, more agitation, impurities and existing crystals,
so it must be measured in the plant's conditions (Mullin, *Crystallization*, 4th ed., 2001, Ch 5).

Choose the mode by the solubility curve (Mullin 2001, Ch 9; Myerson, *Handbook of Industrial
Crystallization*, 2nd ed., 2002):

- **cooling**: solubility rises steeply with temperature; cheapest, no vapour to handle; yield is
  limited by the solubility at the lowest practical temperature (cooling water or chilled brine);
- **evaporative**: solubility is flat with temperature (sodium chloride is the textbook case); the
  crystalliser is an evaporator with a crystal suspension, forced circulation with the heater below
  the liquid level (`unit-ops-evaporation`), and the energy is that of an evaporator, so multiple
  effect or vapour recompression apply;
- **vacuum (adiabatic flash) cooling**: the feed flashes to a lower pressure, cooling and
  concentrating at once with no cooled surface to scale;
- **antisolvent (drowning out)**: a second solvent lowers the solubility; suits heat-sensitive
  products, but the mixed solvent must be recovered (usually by distillation), which often costs
  more than the crystallisation;
- **reactive precipitation**: the product forms in the liquor at very high supersaturation and
  comes out fine; the filter is then the bottleneck.

### Antisolvent and hydrates

Workflow for a drowning-out step (ADR 0091):

1. Find measured solubility over the temperatures and solvent compositions the step passes
   through, as a table: temperatures in K, the antisolvent's mass fraction on a solute-free
   basis (convert volume ratios with the solvents' densities and say so), and values in
   `kg/kg_solvent`, `mol/kg_solvent` or `mass_fraction` per kg of the solute-free mixture. Cite
   the table (author, year, journal, table number). Example: Tris in water-methanol, Schindler,
   Robinson and Bates, *J. Res. NBS* 72A (1968) 141, Table 2 (15-35 C, 0-100 wt % methanol).
2. Write it as `solubility: {unit, table: {antisolvent, temperatures, fractions, values},
   provenance: given, source}` with `spectators: [ANTISOLVENT]`. Feed the antisolvent by its own
   inlet stream: the crystalliser takes its inlets together. Run `cheme validate`; a temperature
   outside the table is an error, never extrapolated.
3. Where the fractions are sparse and the solubility falls steeply, add `jouyban_acree:
   {constants: [J0, J1, J2]}` fitted on the same unit, with their source (Jouyban, *J. Pharm.
   Pharm. Sci.* 11 (2008) 32). The report gives the model's largest deviation from the table;
   a large one means the fit should not be used.
4. `cheme process propagate`, then `cheme process crystallizers`: check the mother liquor's
   solute-free composition, the antisolvent per kg of product, and where the mother liquor goes
   (`cheme.process-crystallizer-antisolvent`). Route it to a still or solvent recovery, and carry
   the antisolvent lost there into the LCA. Antisolvent recovery often costs more than the
   crystallisation.
5. A predicted solubility (COSMO-RS, UNIFAC, ML) is screening evidence only. Enter it with
   `provenance: assumed`, name the method in `source`, and replace it with measured data before
   the design is relied on.

Hydrates: the crystal's formula declares its water of crystallisation (the solute's plus n
water, e.g. `MgSO4(H2O)7`), and the crystalliser's product mass includes that water. At the
dryer, declare `hydrate: {crystal, anhydrous, water}`. A residual moisture below the
hydrate's bound water gives `cheme.process-dryer-hydrate`: a loss-on-drying or Karl Fischer
specification that low is met only by dehydrating the crystal. State the moisture as free
water, and check the hydrate's stability at the drying temperature and vacuum (a measured
dehydration temperature or water activity).

Crystal size distribution (CSD): in a continuous well-mixed crystalliser with clear feed (the
MSMPR model) the mass-weighted dominant size is `3 G tau` (growth rate times residence time); fines
come from high supersaturation, attrition by the impeller or pump, and secondary nucleation
(Randolph and Larson, *Theory of Particulate Processes*, 2nd ed., 1988). Larger, narrower crystals
filter, wash and dry better. Seeding inside the metastable zone (charge seeds after saturation is
passed, before the metastable limit) fixes where and when crystals form and is the main handle on
batch CSD and on polymorph. Seed loads of about 0.5 to 5 % of the expected product mass are common
(general practice, ASSUMED). A slow cooling profile at the start of a batch (more cooling when
there is more crystal surface) keeps supersaturation inside the zone.

### Solid-liquid separation

Pick the equipment from the way the slurry forms a cake, measured on a leaf or Nutsche test
(Perry's *Chemical Engineers' Handbook*, 9th ed., 2018, Sec 18; Tarleton and Wakeman, *Solid/Liquid
Separation: Equipment Selection and Process Design*, 2007):

- fast-forming, coarse cakes (centimetres per second or minute): continuous vacuum filters (rotary
  drum, horizontal belt, pan) or a pusher centrifuge; vacuum gives at most about 0.8 bar of driving
  force;
- slower cakes, fine crystals: pressure filters (filter press, candle, pressure leaf, Nutsche or
  agitated filter-dryer), or a peeler or basket centrifuge;
- dilute or very fine slurries that hardly form a cake: thicken first (settler, hydrocyclone), or a
  decanter (solid-bowl) centrifuge; a disc-stack centrifuge clarifies liquid with little solid.

Centrifuges usually leave a drier cake than filters; a batch Nutsche filter-dryer keeps a toxic or
solvent-wet product contained and is the usual choice for small, high-value batches.

The liquid left in the cake is the most important number of the train: it carries dissolved
impurities into the product and sets the dryer's load. As orders of magnitude (general practice,
ASSUMED unless tested): a vacuum filter cake holds roughly 15 to 40 wt % liquid, a pressure filter
or filter press 10 to 30 %, a centrifuge of coarse crystals 2 to 10 %.

Cake washing replaces the mother liquor in the pores with clean liquid. Displacement washing works
best on a firm, uncracked cake; express the wash as a wash ratio (wash volume over the cake's pore
volume); one to two pore volumes typically remove most of the liquor, with diminishing returns
after that (Wakeman and Tarleton, *Solid/Liquid Separation: Principles of Industrial Filtration*,
2005). A cracked or channelling cake, or impurities held inside the crystals, need a reslurry wash
instead. Every wash dissolves some product at saturation; count that loss.

### Drying

Two moisture bases are in use and are confused constantly:

- wet basis: `x_wb = water / (water + dry solid)`;
- dry basis: `X_db = water / dry solid`, with `X_db = x_wb / (1 - x_wb)`.

State which one every number uses. Core's `residual_moisture` takes either (kg per kg of dry solid,
or the product's mass fraction): say which in the step.

Drying is thermal and expensive; squeezing liquid out mechanically first is almost always cheaper.
The minimum energy is the latent heat of the liquid evaporated (water: about 2.26 MJ/kg at 100 C,
about 2.4 MJ/kg at 40 C; IAPWS-IF97 steam tables) plus heating the solid and the vessel. Real
convective dryers lose heat with the exhaust air and typically need well above the minimum, about
3 to 6 MJ per kg of water evaporated; contact (conduction) dryers come closer to the minimum
(Kemp, in Tsotsas and Mujumdar, *Modern Drying Technology* Vol. 4, 2012; Mujumdar, *Handbook of
Industrial Drying*, 4th ed., 2014). Treat these as screening values, ASSUMED until a vendor or
test gives the dryer's own.

Dryer types (Mujumdar 2014): convective (direct) - tray, belt, rotary, flash, spray, fluid bed; and
contact (indirect) - agitated vacuum, paddle, drum, the filter-dryer. Choose by the feed form
(solution or slurry: spray or drum; wet cake: flash, fluid bed, rotary, paddle; batch and
solvent-wet: vacuum contact), heat sensitivity (short residence time or vacuum), solvent recovery
(a contact or closed-loop inert-gas dryer for organic solvents) and throughput. The drying curve has
a constant-rate period (surface moisture, rate set by heat and mass transfer) and a falling-rate
period (internal moisture, rate set by the solid); a `drying_rate` from the constant-rate period
overstates the rate at the end of drying.

### Size reduction and classification

Comminution energy rises steeply as the product gets finer. Bond's law gives the specific energy
from the work index `Wi` (kWh/t, measured for the material) and the 80 % passing sizes of feed
`F80` and product `P80` in micrometres: `W = 10 Wi (1 / sqrt(P80) - 1 / sqrt(F80))` kWh/t (Bond,
*Trans. AIME* 193 (1952) 484). Crushers serve coarse feeds, hammer, pin and ball mills medium,
jet mills fine powders. Classify by screens for coarse cuts, by air classifiers or cyclones for
fine dry powders, and by hydrocyclones in a slurry. A mill in closed circuit with a classifier
returns the oversize; its circulating load is often several times the fresh feed (general
practice, ASSUMED). A mill makes heat and dust; a heat-sensitive or low-melting product may need
cryogenic or inert-gas milling.

### Safety

Dryers, mills, classifiers, cyclones, bag filters and silos are where dust explosions happen. Get
the dust's `Kst` (dust explosion class St 1 up to 200 bar m/s, St 2 from 200 to 300, St 3 above
300), minimum ignition energy and limiting oxygen concentration from a test (EN 14034, ISO/IEC
80079-20-2), and check for a hybrid mixture: solvent vapour from a solvent-wet cake lowers the
ignition energy of the dust sharply. Measures are inerting, explosion venting, suppression,
isolation, and grounding against static (NFPA 652, *Standard on the Fundamentals of Combustible
Dust*; Directive 2014/34/EU). Carry this into `process-safety` and `area-classification` (dust
zones 20, 21 and 22). A solvent-wet filter-dryer is also a flammable-vapour vessel.

## Validation and failure handling

Questions for a design:

- a crystalliser with no sourced solubility, or a solubility measured in pure solvent used for an
  impure liquor;
- an antisolvent crystallisation read outside its table, a predicted solubility presented as
  measured, or a mother liquor with its antisolvent sent to no recovery;
- a hydrate dried to a moisture below its bound water (over-drying loses crystal water);
- a yield that ignores the product dissolved in the cake liquid and in the wash;
- a filter or centrifuge with no cake moisture, or a moisture with no basis (wet or dry);
- a recycle of mother liquor with no purge for the impurities it accumulates;
- a dryer whose duty is only the latent heat (no exhaust loss for a convective dryer, no solid or
  vessel heat for a batch dryer);
- a precipitation or a wash loss written as a conversion reaction (never; use the crystalliser);
- a dryer, mill or silo with no dust explosion data or with "not combustible" unsourced;
- a cooling crystalliser on a cooled wall with no allowance for encrustation (scale on the cold
  surface): keep the wall-to-liquor temperature difference small or use vacuum cooling.

## Outputs and provenance

Record in `DESIGN.md`: the crystallisation mode and why, the solubility source, the seeding policy
and expected CSD, the solid-liquid separator and its cake moisture (with basis), the wash ratio,
the dryer type and energy per kg of liquid evaporated, the mill and classifier, and the dust
explosion data. Each number gets a source or ASSUMED; the specified splits carry `provenance` and
`source` on the step.

## Required human judgment

The crystallisation mode, seeding and CSD target, the separator and dryer choice, and all dust
explosion measures need a person; the metastable zone width and cake properties need a test.

## References

- Mullin, J. W., *Crystallization*, 4th ed., Butterworth-Heinemann 2001.
- Myerson, A. S. (ed.), *Handbook of Industrial Crystallization*, 2nd ed., Butterworth-Heinemann 2002.
- Randolph, A. D. and Larson, M. A., *Theory of Particulate Processes*, 2nd ed., Academic Press 1988.
- Perry's *Chemical Engineers' Handbook*, 9th ed., McGraw-Hill 2018, Sections 12 (drying), 18
  (solid-liquid separation) and 21 (size reduction).
- Tarleton, E. S. and Wakeman, R. J., *Solid/Liquid Separation: Equipment Selection and Process
  Design*, Elsevier 2007; Wakeman and Tarleton, *Solid/Liquid Separation: Principles of Industrial
  Filtration*, Elsevier 2005.
- Mujumdar, A. S. (ed.), *Handbook of Industrial Drying*, 4th ed., CRC Press 2014; Kemp, I. C.,
  "Fundamentals of energy analysis of dryers", in Tsotsas, E. and Mujumdar, A. S. (eds), *Modern
  Drying Technology*, Vol. 4 (Energy Savings), Wiley-VCH 2012.
- Schindler, P., Robinson, R. A. and Bates, R. G., "Solubility of tris(hydroxymethyl)aminomethane
  in water-methanol solvent mixtures ...", *J. Res. Natl. Bur. Stand.* 72A (1968) 141-148 (Table 2).
- Jouyban, A., "Review of the cosolvency models for predicting solubility of drugs in
  water-cosolvent mixtures", *J. Pharm. Pharm. Sci.* 11 (2008) 32-58.
- Bond, F. C., "The third theory of comminution", *Trans. AIME* 193 (1952) 484-494.
- IAPWS-IF97, latent heat of water (https://www.iapws.org/relguide/IF97-Rev.html).
- NFPA 652, *Standard on the Fundamentals of Combustible Dust*; Directive 2014/34/EU (ATEX
  equipment); EN 14034 (dust explosion characteristics).
- `separation-method-selection`, `unit-ops-evaporation`, `unit-ops-adsorption-and-drying` (gas and
  liquid driers, not solids), `process-design`, `process-safety`, `area-classification`.
- Retained as general method: mode choice by solubility curve, seeding inside the metastable zone,
  MSMPR dominant size, cake formation rate for separator choice, wet and dry moisture bases, Bond's
  law, dust explosion classes.
- Needs review before operational use: cake moisture ranges, 1 to 2 pore volumes of wash, 3 to 6
  MJ/kg for convective dryers, 0.5 to 5 % seed load, circulating load of a closed-circuit mill.
