---
name: reaction-calorimetry-and-energetic-materials
description: Decide what calorimetry a reactive step needs and record it so cheme process reactor-hazards can give Stoessel's class - Bretherick and UN energetic groups (nitro, nitrate esters, N-oxides, azides, diazo, peroxides, acetylenes, aci-nitro salts), oxygen balance, DSC/ARC/RC1 and what each gives, TMRad and TD24 from measured kinetics (Townsend-Tou), Keller and Yoshida only as screening flags, nitroalkane hazards, cyanide as a toxic release. Use for a step with an energetic component, a cheme.reactor-hazard-energetic or -decomposition finding, or decomposition data to record.
---

# Reaction calorimetry and energetic materials

## Purpose and when to use

A criticality class (Stoessel) needs three temperatures: the MTSR after a cooling failure, the
MTT and TD24, the temperature at which the decomposition of the reaction mass reaches its
maximum rate in 24 h under adiabatic conditions. The first two follow from the flowsheet and the
reactions; TD24 comes from calorimetry. Use this skill when:

- `cheme process reactor-hazards` reports `cheme.reactor-hazard-energetic` (a component
  carrying an energetic group in a reactor without a TD24, or anywhere in the materials);
- you have DSC or ARC data to record (`hazard.decomposition` or `hazard.td24`), or
  `cheme.reactor-hazard-decomposition` says the calculated TD24 was refused or disagrees;
- a nitro compound, a peroxide, an azide or a diazo compound is handled, or a cyanide
  (`cheme.reactor-hazard-toxic`).

The reaction itself (heat, accumulation, MTSR) is the `reactions` skill's subject; relief is
`relief-scenarios`.

## Required inputs and missing inputs

- Each component's `smiles` (and `formula`) in `process/materials.yaml`: the energetic-group
  screen needs the SMILES and RDKit (`pip install 'cheme-as-code[chemistry]'`). Without a
  SMILES a component is not screened; add one rather than assume it is harmless.
- From a calorimetry report: the onset (K, with the scan rate or ARC sensitivity), the
  decomposition energy `dH_d` (kJ/kg of the sample), the apparent activation energy `Ea`
  (kJ/mol) and either the pre-exponential factor `A` (1/s) or a heat release rate `q_ref` (W/kg)
  at `T_ref` (K), and the specific heat capacity `cp` (kJ/(kg K)) of the reaction mass. Which
  sample was tested (pure substance, reaction mass, a distillation residue) and its mass share
  of the reaction mass (`mass_fraction`).
- Never invent Ea, A or an onset, and never take TD24 from a rule of thumb: a missing value is
  a request to the lab. `cheme.reactor-hazard-missing` names what the screening lacks.

## Workflow and tools

1. Run `cheme process reactor-hazards` (`--json` for the values). Its energetic screen matches
   each component's SMILES against `domains/safety/data/energetic-groups.yaml`: the groups of
   the UN Manual of Tests and Criteria, Appendix 6, Table A6.1 (C-C unsaturation, C-metal,
   contiguous nitrogen or oxygen atoms, N-O, N-halogen, O-halogen) and Bretherick's group
   entries (nitro and nitroalkanes, nitrate and nitrite esters, nitroso, aci-nitro salts,
   N-oxides, azides, diazo and diazonium, peroxides, acetylenes and acetylides). It gives the
   oxygen balance of a CHNO component, OB = -1600 (2C + H/2 - O) / M percent (UN Appendix 6;
   below -200 % the UN screening needs no explosive acceptance test, the thermal stability
   still needs calorimetry). A match is a flag asking for calorimetry, never a class.
2. Decide the tests, in this order:
   - **DSC** (milligrams, a closed high-pressure crucible, a few K/min): onset and
     decomposition energy, and from several scan rates an Ea (ASTM E698) and A. The
     screening test of every energetic material and reaction mass; its onset depends on the
     scan rate and the sensitivity, so it is not a safe temperature.
   - **ARC** (or APTAC; grams, adiabatic heat-wait-search): the self-heating from a much
     lower onset, the adiabatic rise, the pressure and gas, TMR directly and kinetics from the
     self-heat rate (Townsend and Tou 1980). Correct for the thermal inertia phi of the cell.
   - **RC1** (reaction calorimeter, process scale and conditions): the heat of the desired
     reaction, its heat release rate, the accumulation during dosing and the cp of the reaction
     mass: the MTSR side, not the decomposition.
3. Record the measured kinetics on the reactor (a block or step), for example nitroethane
   (Wang, Ng and Mannan, Ind. Eng. Chem. Res. 48 (2009) 8745, APTAC):

   ```yaml
   hazard:
     provenance: given
     source: "calorimetry: see decomposition.source"
     decomposition:
       onset: 543.15        # K (270 C, APTAC heat-wait-search, 100 ml glass cell)
       dH_d: 212.4          # kJ/kg of sample: cp x 118 K adiabatic rise
       Ea: 193.3            # kJ/mol (46.2 kcal/mol)
       A: 3.16e13           # 1/s (10^13.5; first order, its rate at zero conversion)
       cp: 1.8              # kJ/(kg K): a placeholder, not in the paper (cancels here: dH_d = cp x 118 K)
       mass_fraction: 1.0   # the sample is the reaction mass
       provenance: given
       source: "Wang, Ng, Mannan, Ind. Eng. Chem. Res. 48 (2009) 8745"
   ```

   The screening calculates TMRad(T) = cp R T^2 / (q(T) Ea) (Townsend and Tou 1980; Stoessel,
   Thermal Safety of Chemical Processes, 2008) and TD24 where TMRad = 24 h: 519.3 K here, 24 K
   below the APTAC onset; with the MTSR it gives the class and TMRad at T_p and at the MTSR.
   Only zero order is accepted: first-order kinetics enter with their rate at zero conversion
   (neglecting consumption shortens the TMRad, on the safe side). A measured TD24 (an
   isothermal or ARC test) goes in `hazard.td24`; with both, `td24` is used and a calculated
   value more than 5 K apart is a `-decomposition` warning: reconcile them, the lower is the
   safe one.
4. Rerun `cheme process reactor-hazards`: the class is reported and the `-energetic` flag of
   that reactor is answered.

Screening flags only, never a TD24 or a class here: the Keller rule (a TD24 estimated from the
DSC onset, Keller et al., J. Loss Prev. Process Ind. 10 (1997) 31) and the Yoshida correlation
(shock sensitivity and explosion propagation from DSC onset and energy, and
Pfizer's more conservative variant) tell you which material to test further; quote them as
such in `source` if you must, but record a TD24 only from measured kinetics or a measured TMR.

Nitroalkanes in particular (nitromethane, nitroethane, nitropropanes, nitro alcohols):

- decomposition energies above 500 J/g for every nitroalkane tested by DSC (Maule et al., Org.
  Process Res. Dev. 25 (2021) 781), so each needs its own data;
- bases and amines turn them into aci-nitro salts (nitronates), which are far less stable
  and can be shock sensitive; amine-sensitised nitromethane can detonate. Screen the mixture
  that is actually in the vessel, base included, not the pure nitroalkane;
- a Henry (nitroaldol) reaction under base is itself fast and exothermic, and nitro alcohols
  such as tris(hydroxymethyl)nitromethane decompose with release of formaldehyde: test the
  reaction mass and the residues, at the base loading used;
- distillation residues concentrate the nitro compound and its salts: limit the bottom
  temperature against their TD24.

Cyanide (`cheme.reactor-hazard-toxic`) is a toxic-release hazard, not an energetic one: an
acid releases hydrogen cyanide. Keep cyanide solutions alkaline, interlock acid feeds, scrub
vents with caustic and detect HCN; screen its release and dispersion.

## Validation and failure handling

- `cheme.reactor-hazard-missing` with "hazard.decomposition lacks ...": the kinetics are
  incomplete (Ea; A with dH_d or q_ref at T_ref; cp). Nothing is calculated until they are
  given.
- `cheme.reactor-hazard-decomposition` (warning): the calculated TD24 is refused (at or above
  the measured onset, TMRad not passing 24 h between 200 and 900 K, Ea/(R T) <= 2) or
  disagrees with `hazard.td24`. Check that Ea and A come from one fit and from the same test as
  the onset, and that the phi correction was applied.
- `cheme.reactor-hazard-energetic` warning on a reactor: no class until TD24 is known; info on
  `process/materials.yaml`: a component in no screened reactor (storage, a column) whose
  thermal stability is not recorded; info without RDKit: install the extra.
- The calculation extrapolates from the measured range down to TD24: the further, the weaker.
  Ask for an ARC test when TD24 lies far below the DSC range.

## Outputs and provenance

`cheme process reactor-hazards --json`: per reactor `td24`, `criticality`, `decomposition`
(`td24_K`, the basis and assumptions, `tmrad_h` at T_p and the MTSR, `decomposition_rise_K`,
`given_td24_K`, `missing`, `refused`) and `energetic` (component -> groups, oxygen balance);
top-level `energetic` for every flagged component. Record the calorimetry report in
`hazard.decomposition.source`, with `provenance: given`. All values are screening values for a
concept or basic design.

## Required human judgment

Whether the tested sample represents the reaction mass (impurities, the base, metals, the
residue); whether a class 3 to 5 needs a reaction-hazard study, emergency cooling, quench or
relief; whether a flagged component needs testing at all (an acetylene in a gas cylinder is a
different question from a nitro compound in a hot residue). A screening result never replaces
the calorimetry or the study.

## References

- United Nations, Manual of Tests and Criteria, 7th revised edition, 2019, Appendix 6
  (screening procedures, Table A6.1, oxygen balance).
- P. G. Urben (ed.), Bretherick's Handbook of Reactive Chemical Hazards, 8th edition,
  Elsevier, 2017.
- D. I. Townsend and J. C. Tou, Thermal hazard evaluation by an accelerating rate
  calorimeter, Thermochimica Acta 37 (1980) 1-30.
- F. Stoessel, Thermal Safety of Chemical Processes, Wiley-VCH, 2008; F. Stoessel, What is
  your thermal risk?, Chem. Eng. Prog. 89 (1993) 68.
- A. Keller et al., Estimation of the time to maximum rate using dynamic DSC experiments,
  J. Loss Prev. Process Ind. 10 (1997) 31-41.
- I. Maule et al., Thermal stability evaluation of nitroalkanes with differential scanning
  calorimetry, Org. Process Res. Dev. 25 (2021) 781-788.
- Q. Wang, D. Ng, M. S. Mannan, Study on the reaction mechanism and kinetics of the thermal
  decomposition of nitroethane, Ind. Eng. Chem. Res. 48 (2009) 8745-8751.
- ADR 0088; `domains/safety/decomposition.py`, `domains/safety/energetic.py`.
