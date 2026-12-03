---
name: tech-metallurgy-and-electrothermal
description: Process knowledge for extractive metallurgy and electrothermal smelting - ironmaking and steelmaking (BF-BOF, DRI-EAF), aluminium (Bayer alumina, Hall-Heroult cells, anode effects and PFCs), silicon metal and ferroalloys in submerged-arc furnaces, carbothermic reduction energy, slags and off-gases, typical specific energy and CO2 ranges, and how to model them at concept stage in core. Use when drafting or reviewing a metal production flowsheet, its energy basis or its CO2 and LCA inventory.
---

# Metallurgy and electrothermal processes

## Purpose and when to use

Reached from `tech-heavy-chemicals`. These plants differ from chemical plants in three ways: the
streams are solids, melts and slags that no property package in core describes, the energy is
mostly electricity or reductant carbon rather than steam, and the CO2 comes from the reductant
itself, so it cannot be designed away by fuel switching alone. Use this skill to choose the route,
check the energy and carbon basis, and decide what core can compute and what must be a labelled,
sourced basis.

## Required inputs and missing inputs

Product and grade (hot metal, crude steel, primary aluminium, silicon above 96 % Si, a ferroalloy),
the ore or charge assay, the reductant (coke, coal, charcoal, woodchips, natural gas, hydrogen), the
furnace or cell type, the scrap share for steel, and the electricity supply for electrothermal
routes. Ask for the power supply mix: it decides most of the footprint of aluminium, silicon and
EAF steel. Never pick a grid mix by default.

## Workflow and tools

1. Pick the route and write its overall reactions:
   - **BF-BOF**: sinter or pellets and coke in the blast furnace (hematite reduced by CO from the
     coke, hot metal near 4 to 5 % C, ASSUMED general practice); the basic oxygen furnace blows the
     carbon out with oxygen, scrap as coolant. Coke ovens and sinter strand belong inside the
     boundary; their gases are burnt at the works.
   - **DRI-EAF**: shaft furnace reduction of pellets with reformed natural gas or hydrogen, then
     melting in an electric arc furnace with scrap. By stoichiometry (Fe2O3 + 3 H2 -> 2 Fe + 3 H2O)
     full reduction needs 54 kg H2 per t Fe before any excess or losses (our arithmetic). The
     hydrogen route is endothermic: take the heat from the NASA data, not a remembered value.
   - **Aluminium**: Bayer refining of bauxite to alumina (see `tech-heavy-chem-pigments-and-minerals`),
     then Hall-Heroult electrolysis of alumina dissolved in molten cryolite, consuming carbon anodes
     to CO2. Prebake cells dominate; Soederberg is legacy.
   - **Silicon and ferroalloys**: quartz (and ore for ferrosilicon, ferromanganese, ferrochrome)
     with carbon in a three-phase submerged-arc furnace, SiO2 + 2 C -> Si + 2 CO overall, with SiO
     as the gaseous intermediate. SiO that escapes the charge burns in the hood to silica fume,
     which is the yield loss and a sold co-product.
2. Set the energy basis. For a cell, Faraday's law gives the floor: aluminium needs 2.98 kAh per kg
   (3 electrons, our arithmetic), so DC energy in kWh/kg is about 2.98 x cell voltage / current
   efficiency; at an ASSUMED 4.2 V and 94 % that is 13.3 kWh/kg. Model the cell with
   `electrochemical-cell-modelling` where its schema fits (reaction, electrons, voltage, Faradaic
   efficiency); otherwise state a specific energy with its source. For a submerged-arc furnace use a
   labelled specific energy per t of tapped metal and close the furnace balance separately
   (below).
3. Carbothermic reduction energy: the furnace input is electricity plus the reductant's fixed carbon
   and volatiles; the outputs are the chemical energy of the metal, sensible heat of metal and slag,
   the off-gas (the largest loss in open silicon furnaces), cooling water and wall losses. The
   carbon coverage sets the yield (silicon: yield = 2 fC - 1 for fixed-carbon coverage fC per 2
   SiO2, Voldsund et al. 2026). Keep the yield a stated conversion, never a prediction.
4. Core 1.13.0 has no electric smelting model: `cheme process furnace` covers lime calcination only,
   conversion steps get duties from ideal-gas data (ADR 0059) and no package covers quartz, liquid
   metal, slag or solid fuels (core#424). Use a sourced specific energy and close the furnace energy
   balance in a project script on condensed-phase NASA data (Si(L), SiO2, SiC, Fe(L), oxides,
   C(gr), CO, SiO, CO2), as process-library silicon-metal-1 does. Record that the duty is a basis.
5. Inventory and CO2 in `lca` per t of product: carbon balance from the reductant, electrode or
   anode, fluxes and scrap (IPCC Tier 2 style), plus process PFCs for aluminium.

| Item | Typical value | Source |
|---|---|---|
| Silicon metal, furnace electricity | 10 800 to 12 000 kWh per t liquid metal tapped; ideal about 10 100 | NFM BREF 2017, Table 8.7 and its note 2 |
| Silicon metal, theoretical at full yield | about 8.4 MWh per t | Voldsund et al. 2026 |
| Silicon metal, silica fume | 300 to 400 kg per t | NFM BREF 2017, Table 8.26 |
| Silicon metal, CO2 (fossil and biogenic) | 7500 kg per t, a single value the BREF (p. 830) says is not representative of the industry; IPCC default factor 5.0 t per t | NFM BREF Table 8.18 and p. 830; IPCC 2006 via Nostvold et al. 2025 |
| Primary aluminium, smelter electricity | 13 to 20 kWh per kg | US DOE 2007, as cited in process-library aluminium-1 |
| Prebake anode CO2 | IPCC Tier 1 1.6 t per t Al | IPCC 2006 Vol. 3 ch. 4 |
| Anode effects, modern plants | 0.1 to 0.5 per pot-day, 0.5 to 2 min; PFC 0.01 to 0.1 kg per t | NFM BREF 2017, ch. 4 |
| PFC, older centre-worked prebake | IPCC Tier 1 0.4 kg CF4 per t | IPCC 2006 Vol. 3 ch. 4 |
| BF-BOF, blast furnace and converter | IPCC Tier 1 1.46 t CO2 per t steel (coke and sinter extra) | IPCC 2006 Vol. 3 ch. 4 |
| BF-BOF, works carbon balance | about 1.8 t CO2 per t liquid steel, all process gas burnt on site | process-library iron-steel-1, from Iron and Steel BREF 2013 |
| BF and steelmaking slags | about 240 and 160 kg per t steel | process-library iron-steel-1, Iron and Steel BREF tables |
| Scrap EAF electricity | 350 to 500 kWh per t | ASSUMED general practice; source it before use |

Anode effects: when alumina in the bath runs low the anode voltage jumps and the bath fluorides
react with the anode to CF4 and C2F6, potent long-lived greenhouse gases. Point feeding and
alumina control keep them rare; count them with the IPCC slope method from frequency and duration,
and note that the 2006 coefficients miss low-voltage PFC emissions.

## Validation and failure handling

- Does every route close its carbon balance (reductant, electrodes, fluxes, scrap in; metal carbon,
  CO, CO2, tar out)? Is the CO2 boundary stated (works gas burnt on site or exported)?
- Is the electricity basis per t of which product (tapped liquid, refined, cast) and from which
  table? Mixing bases is the commonest error; so is quoting AC furnace energy as DC cell energy.
- Slags: give basicity (CaO/SiO2, ASSUMED general practice), mass per t and the use (cement,
  aggregate, landfill). Silicon furnaces are almost slag-free; the refining slag is small.
- Off-gases: blast furnace and BOF gas are fuels (CO); open silicon furnaces burn the process gas
  in the hood, so the off-gas is air-diluted and hot, and its cleaning is a bag filter; aluminium
  potline gas carries HF and dust to dry alumina scrubbing.
- Yield, carbon coverage and SiO loss belong together: a yield without a matching silica fume mass
  is wrong.

## Outputs and provenance

Record route, energy basis (value, unit, product basis, table), reactions, yield and the closure
script in `DESIGN.md`; draw with `process-design`; inventory with `lca`; cells with
`electrochemical-cell-modelling` and, for time-varying operation, `electrolysis-duty-assessment`.
Mark every value read from this table with its original source, not this skill.

## Required human judgment

Molten metal and water contact (explosion), CO poisoning around blast furnaces and closed furnaces,
HF and PFC control, electrode and tapping practice, refractory and cooling design, slag and spent pot
lining disposal. This skill certifies none of them.

## References

- Cusano, G. et al. (2017) Best Available Techniques Reference Document for the Non-Ferrous Metals
  Industries, JRC EUR 28648 EN, doi:10.2760/8224 (ch. 4 aluminium, ch. 8 ferroalloys and silicon).
- Remus, R. et al. (2013) Best Available Techniques Reference Document for Iron and Steel
  Production, JRC EUR 25521 EN, doi:10.2791/97469.
- IPCC (2006) Guidelines for National Greenhouse Gas Inventories, Vol. 3, ch. 4 (metal industry).
- Voldsund, M. et al. (2026) Pilot-Scale Silicon Production Using SiC as Reduction Material,
  Silicon for the Chemical and Solar Industry XVIII, doi:10.55669/oa900807 (CC BY 4.0, facts only).
- Nostvold, C. et al. (2025) Life Cycle Assessment of Metallurgical Grade Silicon, J. Sustain.
  Metall. 11, 436-455, doi:10.1007/s40831-024-00941-z (CC BY 4.0, facts only).
- US DOE (2007) U.S. Energy Requirements for Aluminum Production, as cited in process-library
  `processes/aluminium-1/README.md`.
- core#424 (energy basis for electric smelting furnaces); process-library `iron-steel-1`,
  `aluminium-1`, `silicon-metal-1`.
- Needs review before operational use: the EAF electricity range, the cell voltage and current
  efficiency, the slag basicity note and the hot metal carbon.
