---
name: unit-ops-membranes
description: Membrane units - RO, NF, UF and MF for water and product streams, gas separation membranes (hydrogen recovery, CO2/CH4, nitrogen generation), pervaporation and vapour permeation for dehydration. Flux, recovery, rejection, selectivity, stage cut and pressure ratio, specific energy, fouling and pretreatment, and how to carry a membrane unit at concept stage as a stated split. Use when a membrane step is proposed, designed or reviewed.
---

# Membranes

## Purpose and when to use

A membrane splits one feed into a permeate (what passed the membrane) and a retentate or
concentrate (what was held back), driven by a pressure, partial-pressure or concentration
difference across it. No phase change is needed except in pervaporation. Use this skill for:

- pressure-driven liquid membranes: microfiltration (MF, particles and bacteria, pores roughly
  0.1 to 10 um), ultrafiltration (UF, macromolecules and colloids, rated by molecular weight
  cut-off), nanofiltration (NF, divalent ions and small organics, partial monovalent passage) and
  reverse osmosis (RO, near-complete salt rejection) (Baker, *Membrane Technology and
  Applications*, 3rd ed., Wiley 2012, Ch 1, 5, 6);
- gas separation: hydrogen recovery from purge and off-gas, bulk CO2 removal from natural gas or
  biogas, nitrogen generation from air (Baker 2012, Ch 8);
- pervaporation and vapour permeation: dehydration of solvents past an azeotrope (Baker 2012,
  Ch 9).

Choosing a membrane against distillation, absorption or adsorption is
`separation-method-selection`; acid gas service in a gas plant is `tech-gas-acid-gas-removal`;
RO, EDI and make-up quality for steam raising is `utility-boiler-feed-water`. This skill covers the
membrane unit itself.

## Required inputs and missing inputs

Feed flow, composition and temperature; the product that matters (permeate or retentate) and its
specification; available feed pressure and permeate pressure; foulants (suspended solids, silt
density index, oil, scale-forming ions, oxidants such as free chlorine, heavy hydrocarbons or
liquids in a gas feed); the membrane family or vendor basis. Ask for the product side and the
specification first: the same unit is designed very differently when the retentate is the product
(CO2 removal, nitrogen generation) than when the permeate is (water, hydrogen).

## Workflow and tools

### Key quantities

| Quantity | Definition | Note |
|---|---|---|
| Flux J | permeate flow / membrane area (L/(m2 h), "LMH", for liquids) | sets the area; design flux is a vendor or pilot number, not a property |
| Recovery r | permeate flow / feed flow (liquids) | concentrate is enriched by about 1/(1 - r) at full rejection, which sets scaling |
| Rejection R | 1 - c_permeate / c_feed | observed rejection falls as recovery and polarisation rise |
| Permeance, permeability | flux per partial-pressure difference (GPU); permeability is permeance times thickness (Barrer) | |
| Selectivity alpha | ideal: permeability ratio of two gases; actual: (y_A/y_B)/(x_A/x_B) | real mixtures fall below ideal (plasticisation, competition) |
| Stage cut theta | permeate flow / feed flow (gas) | the gas analogue of recovery: a higher stage cut raises recovery and lowers permeate purity |
| Pressure ratio phi | feed pressure / permeate pressure | a gas permeate cannot be enriched more than phi allows, whatever alpha is |

The last row is the rule most often missed: when alpha is much larger than phi the separation is
pressure-ratio limited, and a better membrane does not help; when phi is much larger than alpha it
is selectivity limited (Baker 2012, Ch 8). A permeate vacuum or more feed compression raises phi
at an energy cost. A single stage gives either high purity or high recovery, not both; two stages
with a recycle (and its compressor) are the usual answer, and a sweep gas is a third option.

### Liquid membranes (RO, NF, UF, MF)

- Osmotic pressure sets RO pressure: seawater (about 35 g/L salts) is near 25 to 28 bar osmotic
  and runs at roughly 55 to 70 bar; brackish water at roughly 10 to 25 bar (general practice,
  ASSUMED; check against the vendor projection).
- Recovery is limited by the concentrate: seawater RO typically 35 to 50 %, brackish RO 70 to
  85 % in two or three stages, limited by the least soluble salt (CaCO3, CaSO4, silica, BaSO4)
  in the concentrate (general practice, ASSUMED). Antiscalant and acid dosing push the limit.
- Design flux depends on the feed: the FilmTec manual's guideline runs from about 12 to 17 LMH
  (7 to 10 gfd) for open-intake seawater to about 20 to 29 LMH (13 to 17 gfd) for well-pretreated
  surface water and higher for RO permeate feed (DuPont, *FilmTec Reverse Osmosis Membranes
  Technical Manual*, Form 45-D01504-en, as the source reads; needs review before operational use).
  Area = permeate flow / flux; elements of about 37 to 41 m2 (8 inch) by catalogue.
- Specific energy: seawater RO about 3 to 4 kWh per m3 of product for the whole plant with
  pressure-exchanger energy recovery, against a thermodynamic minimum near 1 kWh/m3 at 50 %
  recovery (Elimelech and Phillip, "The future of seawater desalination: energy, technology, and
  the environment", *Science* 333 (2011) 712-717, doi:10.1126/science.1200488). Brackish RO
  roughly 0.5 to 1.5 kWh/m3, UF and MF roughly 0.05 to 0.2 kWh/m3 (general practice, ASSUMED).
- UF and MF run in dead-end with frequent backwash (water) or cross-flow (process liquids,
  high solids); recovery 90 to 98 % with backwash losses (general practice, ASSUMED). In product
  service (dairy, enzymes, antibody harvest, paint) diafiltration washes small solutes out of the
  retentate; count the diafiltration volumes.

### Gas separation

- Hydrogen recovery (refinery purge, ammonia purge, hydrocracker off-gas): hydrogen permeates
  fast, so it comes out at low pressure and needs recompression if it returns to a high-pressure
  loop; typical hydrogen purity 90 to 98 % at 80 to 95 % recovery (Baker 2012, Ch 8, as general
  ranges; ASSUMED until a vendor case is cited). Compare with PSA
  (`unit-ops-adsorption-and-drying`) where purity above 99.9 % is needed.
- CO2/CH4 (natural gas, biogas upgrading): the retentate is the product at feed pressure;
  methane lost to the permeate is the main cost; cellulose acetate and polyimide modules
  operate with mixed-gas CO2/CH4 selectivity well below their pure-gas values (Baker and
  Lokhandwala, "Natural gas processing with membranes: an overview", *Ind. Eng. Chem. Res.* 47
  (2008) 2109-2121, doi:10.1021/ie071083w). Heavy hydrocarbons and water condensing on the
  membrane destroy it: pretreatment is a coalescer, a guard bed and a heater giving a margin above
  the dew point.
- Nitrogen generation from compressed air: the retentate is nitrogen (oxygen and water permeate);
  purity 95 to 99.5 % N2 with air consumption rising steeply toward the top of that range
  (general practice, ASSUMED). Compare with PSA and cryogenic supply in
  `utility-air-and-inert-gas`.
- Energy is the feed compressor if the feed is not already at pressure, plus any permeate
  recompressor or vacuum pump; the membrane itself consumes nothing.
- Trade-off curve: for polymer membranes, permeability and selectivity trade against each other
  along an empirical upper bound (Robeson, "The upper bound revisited", *J. Membr. Sci.* 320
  (2008) 390-400, doi:10.1016/j.memsci.2008.04.030). A claimed membrane far above it is a
  research result, not a concept basis.

### Pervaporation and vapour permeation

Pervaporation takes a liquid feed and draws vapour off the permeate side under vacuum; the
latent heat comes from the feed, which cools along the module, so modules are staged with
interheaters. Vapour permeation feeds vapour (often straight from a column overhead) and avoids
the cooling. The common duty is dehydration of ethanol, isopropanol or other solvents past the
azeotrope with hydrophilic polymer or zeolite (NaA) membranes; the permeate is condensed at low
temperature (chilled water or refrigeration, `unit-ops-refrigeration`) and returned to the column
(Baker 2012, Ch 9). It replaces entrainer distillation or a molecular sieve bed; flux falls
steeply as water in the feed falls, so the last stage carries most of the area.

### Fouling and pretreatment

Fouling, not the membrane, usually sets the design. Classes: particulate and colloidal (measured
by silt density index, ASTM D4189; spiral-wound RO vendors ask for SDI below 5, preferably
below 3), scaling (concentrate saturation; antiscalant, acid, recovery limit), biofouling
(dechlorinated feeds; biocide strategy), organic and oil fouling, and oxidant attack (polyamide
RO tolerates essentially no free chlorine, so dechlorinate with bisulfite or carbon) (DuPont
FilmTec manual, as above). Typical chain for surface water: screening, coagulation or
clarification, media filter or UF, cartridge filter (5 um), dosing, RO. Plan clean-in-place
(acid and alkaline cleans, a CIP tank, pump and heater) and membrane replacement (RO elements
commonly 5 to 7 years, ASSUMED) as part of the unit. In gas service, pretreatment is removal of
liquids, heavy hydrocarbons, compressor oil and, for some polymers, aromatics.

### Representation at concept stage in ChemE-as-Code

Core has no membrane transport model: permeance, selectivity and area are not calculated
(`separation-method-selection`, downstream representation: membrane separation is a specified
split, untested). Carry the unit as follows:

- In `process/flowsheet.yaml`, give the membrane step a `recovery:` (ADR 0070) with two outlets,
  permeate and retentate: `recovery: {outlets: {permeate: {COMPONENT: fraction of its inlet
  flow}}, provenance, source}`; leave the retentate out so it takes the rest. Derive the
  fractions from recovery and rejection (liquids: water to permeate = r, salt to permeate =
  r (1 - R) as a first estimate) or from stage cut and a vendor or literature case (gas). Cite
  the source; `cheme.process-recovery` checks the declaration, and `cheme process propagate`
  writes the outlet flows. Temperatures and pressures are as given: set the permeate pressure
  yourself (it is low for RO and gas permeate).
- In a DWSIM run (`process-simulation`), the same split is a `component_separator` in
  `process/simulation.yaml` (`recoveries`, `basis_source`, `operating_basis`), preceded by the
  `pump` or `compressor` that supplies the transmembrane pressure, so that its power is
  counted. A permeate recompressor or vacuum pump is its own unit.
- Size outside core and record it: area from flux, element and vessel count, stages, staging
  ratio, recycle, specific energy, CIP and replacement. Chemicals (antiscalant, acid,
  bisulfite, cleaning chemicals) are consumables on the bill of materials and in the LCA inventory.
- Pervaporation: the split as above, plus the interheater duties and the permeate condenser duty
  (latent heat of the permeate at its condensing temperature) carried as heat duties.

## Validation and failure handling

Questions for a design:

- a permeate enrichment above what the pressure ratio allows, or a purity and recovery pair a
  single stage cannot reach;
- RO or NF recovery with no check of the least soluble salt in the concentrate;
- an RO feed with free chlorine and no dechlorination, or no SDI or turbidity basis;
- a gas membrane with no dew-point margin or liquid removal upstream;
- a permeate that must return to a high-pressure system with no recompressor;
- a split declared as "membrane" with no source for its fractions, or a flux with no basis;
- no clean-in-place provision, no concentrate or reject disposal route, no energy recovery on
  seawater RO.

## Outputs and provenance

State the membrane family, configuration (spiral wound, hollow fibre, tubular, plate), stages and
recycle, design flux or permeance and selectivity with their source, recovery or stage cut,
rejection, feed and permeate pressures, specific energy, pretreatment and cleaning basis, and
replacement interval. Record them in `DESIGN.md` beside the `recovery:` they justify; mark every
number without a source as ASSUMED.

## Required human judgment

Membrane and vendor selection, design flux, pretreatment for the actual feed water or gas,
concentrate disposal, and membrane life need a person; a vendor projection or pilot test is the
basis for anything beyond concept.

## References

- Baker, R. W., *Membrane Technology and Applications*, 3rd ed., Wiley 2012 (Ch 1, 5, 6, 8, 9).
- DuPont, *FilmTec Reverse Osmosis Membranes Technical Manual*, Form 45-D01504-en
  (https://www.dupont.com/water/resources/design-software-and-technical-manuals.html).
- Elimelech, M. and Phillip, W. A., *Science* 333 (2011) 712-717, doi:10.1126/science.1200488.
- Baker, R. W. and Lokhandwala, K., *Ind. Eng. Chem. Res.* 47 (2008) 2109-2121,
  doi:10.1021/ie071083w.
- Robeson, L. M., *J. Membr. Sci.* 320 (2008) 390-400, doi:10.1016/j.memsci.2008.04.030.
- ASTM D4189, Standard Test Method for Silt Density Index (SDI) of Water.
- `separation-method-selection`, `tech-gas-acid-gas-removal`, `utility-boiler-feed-water`,
  `unit-ops-adsorption-and-drying`, `utility-air-and-inert-gas`, `process-simulation`.
- Retained as general method: the quantity definitions, the pressure-ratio limit, the
  product-side question, the pretreatment chain.
- Needs review before operational use: all numeric ranges marked ASSUMED or "as the source
  reads" (operating pressures, recovery limits, design fluxes, specific energies, purities,
  element life).
