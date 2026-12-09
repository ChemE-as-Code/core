# 0092. Estimated properties with range-limited methods, and a dilute-aqueous property package

- **Status:** Accepted
- **Date:** 2026-12-09

## Context

Fine-chemical and bioprocess plants (process-library#1404-1406, `monoclonal-antibody-1`,
`bioethanol-1`) need properties of molecules no database holds (no Cp, no dHf), and the heat
duties of broths, buffers and mother liquors. `src/` had no group-contribution method, and the
three property packages of `cheme process props` (air, syngas, water-methanol) cover no aqueous
solution, so `props --fill` wrote nothing for them (issue #459). #383-#385 cover PubChem
evidence, identity tools and ML solubility predictors; this ADR does not overlap them.

## Decision

**Estimates** (`domains/chemistry/estimates.py`, adapter `integrations/group_contribution.py`,
CLI `cheme chemistry estimate SMILES -p ...`):

- Methods come from permissively licensed implementations already in the dependency tree,
  never re-typed tables: Joback and Reid (Chem. Eng. Commun. 57, 233, 1987) through thermo's
  `Joback` (MIT; group assignment by RDKit SMARTS) for Tb, Tc, Pc, Vc, ideal-gas dHf(298.15 K)
  and ideal-gas Cp; Lastovka et al. (Fluid Phase Equilib. 268, 134, 2008) through chemicals'
  `Lastovka_solid` (MIT) for solid Cp. rdkit, thermo and chemicals stay lazy imports (extras
  `chemistry` and `props`).
- Every value carries `provenance: estimated`, `assumed: true`, the method, its citation and the
  accuracy its authors report.
- Each method is refused outside its stated range, with the reason. Joback: a neutral single
  organic molecule of the elements of its groups, every heavy atom in exactly one group
  (thermo's status `OK`), at most 20 heavy atoms and 3 O/N/S groups (both limits ASSUMED and
  marked so), Cp only at 298.15-1000 K (the range of Joback's fitted data). Lastovka: inside its
  training set (molar mass, C/H/N/O/S mass fractions as chemicals documents it), below a given
  melting point.
- `materials.yaml` keeps its provenance vocabulary (`given`, `assumed`, `calculated`): an
  estimate written there is `assumed` with a source starting `estimated (ASSUMED):`. Widening the
  shared `Provenance` literal would break older readers.

**Dilute-aqueous package** `dilute-aqueous-iapws-liquid` (`adapter: iapws`,
`domains/process/props_aqueous.py`, water through `integrations/water.py`, chemicals' IAPWS-95):

- A solvent package (`Package.solvent`): water plus any other component as a solute, up to a
  total solute mass fraction of 0.05 (new optional field
  `ApplicationRange.max_solute_mass_fraction`, left out of the method fingerprint while unset);
  every solute needs a `molar_mass`. Liquid only, 273.16-373.15 K, 1-1000 kPa(a), and the
  pressure at least 1.5 times water's saturation pressure (ASSUMED margin for a volatile
  solute; down to the saturation pressure when the phase is given or assumed liquid). No VLE.
- Density `1/rho = (1 - w)/rho_w + w v_s`, enthalpy water's IAPWS-95 enthalpy on the ideal gas at
  298.15 K (taken from IAPWS-95 itself; checked against CODATA's 44.004 kJ/mol) plus
  `cp_s (T - 298.15 K)` per kg of solute, on the dissolved solute at 298.15 K. `v_s = 0.75 L/kg`
  and `cp_s = 1.8 kJ/(kg K)` are ASSUMED generic values, centred on the benchmark solutes. The
  solute's offset cancels in any balance where solute flows are conserved; reacting balances are
  refused as before; no heat of solution or dilution.
- Benchmarked (`tests/test_property_packages_aqueous.py`): water against CoolProp's IAPWS-95;
  13 solutions (NaCl, CaCl2, MgCl2, LiCl, K acetate, K2CO3, K formate, NH3, glycerol, ethylene and
  propylene glycol, ethanol, methanol) against CoolProp's fits of Melinder (IIF-IIR 2010) at
  275-313 K (glycols to 373 K) up to 5 wt%: density within 4 %, heat capacity within 6 %.
- Never chosen automatically (`Package.auto = False`): only when `property_method.package`
  names it, so no existing process changes package.

## Consequences

- `props --fill` writes density and enthalpy of broths, buffers and mother liquors, so their
  energy balances and heater/cooler duties close; exergy is not written (no entropy claimed).
- The solute correction is generic: a solute far from the benchmark set may deviate more; above
  313 K it rests on the two glycols only.
- Not done: Kopp's rule / Hurst and Harrison (1992) and Marrero and Gani (2001), and Benson
  group additivity (not in a dependency, tables not re-typed); per-solute corrections; an
  `estimated` provenance value in the plant schemas.
