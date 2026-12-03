---
name: utility-water-and-wastewater-treatment
description: Raw and process water treatment (clarification, softening, demineralisation by ion exchange, reverse osmosis and EDI) and industrial wastewater treatment (equalisation, neutralisation, oil separation, activated sludge, nutrient and phosphorus removal, anaerobic treatment, sludge, ZLD); COD/BOD/N/P loads, sludge yield, aeration energy, and how to model them at concept stage. Member of utility-systems.
---

# Water and wastewater treatment

## Purpose and when to use

Use this when a plant draws water it must treat before use, or sends water away that it must treat
before discharge: sizing a demineralised-water plant, choosing an effluent train, estimating the
oxygen, chemicals, sludge and energy of treatment, or charging a process for its wastewater in an
LCA. Boiler-specific grades, deaeration and dosing are in `utility-boiler-feed-water`; cooling
make-up and blowdown in `utility-cooling-water`; the hub is `utility-systems`. Charging the
effluent in an assessment: skill `lca`.

## Required inputs and missing inputs

Intake: source (surface, ground, municipal, sea, recycled condensate), its analysis (suspended
solids, hardness, alkalinity, silica, TDS, organics) and its seasonal range; the grade and flow each
user needs. Effluent: every stream to the drain with flow, pattern (continuous or batch), COD, BOD5,
suspended solids, total N and ammonium, total P, oil, pH, temperature, salts and any specific
toxicants; the receiving body (sewer to a municipal works, or direct to surface water); the permit
or regulation that governs it. Ask for these. A load quoted without its flow, or an analysis
without its date and range, is a question, not an input.

## Workflow and tools

**1. Water grades and intake treatment.** Work back from the strictest user. Clarification
(coagulation, flocculation, settling or dissolved-air flotation, then sand or dual-media
filtration) removes suspended solids and colour. Softening removes hardness: lime softening for
large hard flows, sodium-cycle cation exchange otherwise. Demineralisation: two-bed cation/anion
exchange, or reverse osmosis followed by a mixed bed or electrodeionisation (EDI) as polisher. RO
is usual on fresh water above a few hundred mg/L TDS because it cuts regenerant chemicals and the
salt load of the effluent (general practice, ASSUMED); it needs pretreatment to a low silt density
index, antiscalant and often dechlorination, and rejects 15 to 30 % of the feed as concentrate on
brackish elements (two stages at about 75 % recovery is the common layout; DuPont, *FilmTec
Reverse Osmosis Membranes Technical Manual*, Form 45-D01504, https://www.dupont.com/water). EDI
replaces the regenerant of a mixed bed with electricity but only on RO permeate. Every reject
stream (filter backwash, RO concentrate, regenerant waste) is an effluent: carry it into step 3.

**2. Characterise the effluent.** Make a stream table of every source with flow, COD, BOD5, TSS,
N, P, pH and temperature, and sum the loads (kg/d = mg/L x m3/d / 1000). Ratios guide the route:
BOD5/COD above roughly 0.5 suggests readily biodegradable organics, below roughly 0.3 suggests
pretreatment or a test (general practice, ASSUMED). A BOD5:N:P of about 100:5:1 is the usual
nutrient need of aerobic growth; a carbon-rich, nutrient-poor effluent needs N and P dosed
(Metcalf & Eddy/AECOM, *Wastewater Engineering: Treatment and Resource Recovery*, 5th ed.,
McGraw-Hill 2014, Ch 7). Segregate first: a concentrated or toxic stream is cheaper to treat or
recover at its source than after dilution.

**3. Choose the train**, in order of the stream's path:
- *Equalisation*: a tank sized to the daily pattern so the biology sees a steady load; batch
  dumps and spills need a diversion tank.
- *Neutralisation*: acid or caustic dosing to the biology's pH window (roughly 6.5 to 8.5,
  general practice); staged for large swings. Nitrification consumes alkalinity, about 7.1 g
  CaCO3 per g NH4-N oxidised (Metcalf & Eddy Ch 7).
- *Oil and solids*: gravity (API or plate) separator for free oil, then dissolved-air flotation
  for emulsions after breaking them chemically.
- *Activated sludge* for biodegradable COD: aeration tank and clarifier, or a membrane bioreactor
  where space or effluent solids demand it. Design on sludge age (SRT), not hydraulic time:
  nitrification needs a longer SRT, the more so the colder the water (Metcalf & Eddy Ch 7, 8).
  Checking HRT, SRT and clarifier loading of a drawn train: skill
  `activated-sludge-retention-and-clarifier-loading`.
- *Nutrient removal*: nitrification plus an anoxic zone for denitrification (recycle of nitrate
  to the influent carbon); phosphorus biologically or by chemical precipitation with iron or
  aluminium salts. Stoichiometry is one mole of metal per mole of P (1.8 kg Fe or 0.87 kg Al per kg
  P); practice doses more, often 1.5 to 2.5 times that, because hydroxide forms too (Metcalf &
  Eddy Ch 6; ASSUMED range). The precipitate adds to the sludge.
- *Anaerobic treatment* (UASB, expanded bed, anaerobic membrane reactor) for warm, concentrated,
  biodegradable streams, typically above a few g/L COD (general practice, ASSUMED); low sludge,
  produces biogas, needs aerobic polishing to meet most limits.
- *Advanced and tertiary*: filtration, activated carbon, ozone or advanced oxidation for
  refractory COD or specific substances; RO for reuse.
- *Sludge*: thickening, stabilisation (anaerobic digestion or aerobic), dewatering with polymer
  (belt press, centrifuge, filter press), then disposal or incineration. Its route sets most of
  the operating cost and much of the footprint.
- *Zero liquid discharge*: RO and other concentrators, then evaporator and crystalliser to solid
  salt. Energy-intensive; use it where the permit, water scarcity or a valuable salt forces it.
  Evaporation: skill `unit-ops-evaporation`.

**4. Key quantities** (concept estimates; Metcalf & Eddy Ch 7, 8, 10 unless stated):
- Biomass is about 1.42 g COD per g VSS. Heterotrophic yield is about 0.4 to 0.45 g VSS per g
  biodegradable COD before decay; observed yield of an aerated plant at long SRT is lower, often
  0.2 to 0.4. Anaerobic yield is much smaller, around 0.05 to 0.1.
- Oxygen demand: COD removed minus COD of the biomass wasted, plus 4.57 g O2 per g NH4-N
  nitrified, minus 2.86 g O2 per g NO3-N denitrified.
- Methane: 0.35 m3 (0 °C, 1 atm) per kg COD converted to methane.
- Aeration energy: the field transfer efficiency of fine-bubble diffusers is commonly 1 to 2 kg O2
  per kWh of blower power after correcting the clean-water rating for wastewater, temperature and
  depth; surface aerators are lower (general practice, ASSUMED; verify against a vendor rating).
- RO: brackish-water specific energy is roughly 0.5 to 1.5 kWh/m3 permeate depending on salinity
  and recovery (ASSUMED; calculate the feed pressure from the element's data when it matters).

**5. Discharge limits.** Never write a limit from memory. Name the governing regulation and the
permit and take the numbers from the current text: in the EU, the Industrial Emissions Directive
2010/75/EU and the BAT conclusions for common waste water and waste gas treatment in the chemical
sector (Commission Implementing Decision (EU) 2016/902) or the sector's own BAT conclusions, plus
the national ordinance (in Germany the Abwasserverordnung with its sector annex); for indirect
discharge to a municipal works, the works' acceptance conditions, which the Urban Waste Water
Treatment Directive (EU) 2024/3019 frames; in the US, the NPDES permit and the effluent guideline
of the category (for example 40 CFR Part 414 for organic chemicals, plastics and synthetic
fibres). Record which applies, its version and date, and whether limits are concentrations, loads
or per-tonne-of-product values.

**6. Modelling in ChemE-as-Code at concept stage.** Core has no membrane, ion-exchange or
activated-sludge kinetics model. Model RO, ion exchange and clarifiers as component separators
with specified splits (core ADR 0070), with the splits, recovery, regenerant doses and pump
powers from a balance script that states their sources, as the library plant
`processes/demineralised-water-1` does. Model biological treatment as a conversion step on a
model substrate (for example CH2O for COD and C5H7NO2 for biomass) so the oxygen, CO2 and sludge
close an element balance, as the library dataset `processes/utility-wwtp` does. Its per-m3
dataset assumes a fixed COD, so charge a strong or weak effluent by its own load, not by volume,
and say so. Neutralisation heat comes from the reaction step. Run `cheme validate`, and in the
assessment check that every wastewater, sludge and concentrate output links to a treatment
(`lca`).

## Validation and failure handling

Nothing here is checked by cheme beyond the mass and element balances of what you model. Check:
loads sum over all streams, including rejects and regenerant waste; COD in equals COD out plus
oxygen used plus biomass; alkalinity suffices for nitrification; every sludge and concentrate has
a destination. A train that meets the limit only on average needs equalisation or storage for the
peaks. A biodegradability assumption without a test is a risk to report.

## Outputs and provenance

The intake analysis and water grades; the effluent stream table and loads with their sources; the
chosen train and why each step is there; oxygen, energy, chemicals and sludge with their basis;
the governing regulation and permit, version and date; every ASSUMED value and the test or vendor
data that would replace it.

## Required human judgment

Treatability (it needs tests on the real effluent), permit interpretation, sludge and concentrate
disposal routes, and whether ZLD is required.

## References

- Metcalf & Eddy/AECOM, *Wastewater Engineering: Treatment and Resource Recovery*, 5th ed.,
  McGraw-Hill 2014, Ch 6-8, 10 (stoichiometry, yields, oxygen and alkalinity factors, methane).
- DuPont Water Solutions, *FilmTec Reverse Osmosis Membranes Technical Manual*, Form 45-D01504
  (recovery and array layout).
- Directive 2010/75/EU; Commission Implementing Decision (EU) 2016/902 (CWW BAT conclusions);
  Directive (EU) 2024/3019; Abwasserverordnung (DE); 40 CFR Part 414 (US).
- Library examples: process-library `processes/demineralised-water-1` and `processes/utility-wwtp`.
- Skills `utility-systems`, `utility-boiler-feed-water`, `utility-cooling-water`,
  `activated-sludge-retention-and-clarifier-loading`, `unit-ops-evaporation`, `lca`.
- Needs review before operational use: the ASSUMED ranges for aeration efficiency, RO energy,
  biodegradability ratios, anaerobic threshold and precipitant excess.
