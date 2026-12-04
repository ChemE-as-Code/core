# Aspen RPLUG vs cheme's fixed bed — first comparison

Date: 2026-11-16. Status: first measurement, not yet a like-for-like comparison.

## The two models

| | cheme-as-code | Aspen Plus V14 |
| --- | --- | --- |
| unit | `domains/process/fixed_bed.solve_bed` (1D pseudo-homogeneous plug flow, ideal gas) | RPLUG (`B1` of `E:\ai2aspen\capability_refs.bkp`) |
| kinetics | N2 + 3 H2 = 2 NH3, power law on partial pressures, `k = 6.0e-4`, `Ea = 80 000 J/mol`, orders N2 1 / H2 1, reverse = equilibrium | the same reaction object: `REACTYPE=KINETIC`, `REAC_CLASS=POWERLAW`, `PRE_EXP=6e-4`, `ACT_ENERGY=8.0e7 J/kmol` (= 80 kJ/mol, the same), `R_D_CBASIS=PARTIALPRES`, `R_D_RBASIS=CAT-WT`, `REVERSIBLE=YES`, `OPT_KEQ=GIBBS` |
| bed | 2000 kg catalyst, adiabatic | `CATWT=2000` declared, but the reactor is sized by geometry (`INDEP_VAR=LENGTH`): 1.0 m diameter x 2.5 m, voidage 0.8, adiabatic (`TYPE=ADIABATIC`, `OPT_TSPEC=INLET-TEMP`) |
| feed | 460 kmol/h, 673.15 K, 100 bar: N2 110, H2 330, NH3 10, AR 10 | the same feed and conditions |

## The result

**First run** (the reaction's order cells still empty — it did not fire):

| quantity | cheme | Aspen RPLUG |
| --- | --- | --- |
| outlet NH3, kmol/h | **24.379** (from 10) | **10.0** (unchanged) |
| reaction extent, kmol/h | **7.190** | **~1e-16** |
| outlet temperature, K | **728.02** (adiabatic rise of 54.9 K) | **673.15** (no heat release) |
| N2 / H2 out, kmol/h | 102.81 / 308.43 | 110 / 330 |

**Second run** (the orders written: `EXPONENT\2\N2\MIXED = 1`, `EXPONENT\2\H2\MIXED = 1`; the
reactor sized to cheme's 1 m3 bed: diameter 1.0 m, length 1.273 m, voidage 0.8, adiabatic):

| quantity | cheme | Aspen RPLUG |
| --- | --- | --- |
| outlet NH3, kmol/h | **24.38** | **38.9** (mole fraction 0.0902 of 431.1 kmol/h) |
| outlet temperature, K | **728.02** | **785.2** (512.06 degC) |
| outlet N2 / H2, kmol/h | 102.81 / 308.43 | 95.6 / 286.7 |
| outlet total flow, kmol/h | 445.62 | 431.12 |
| N2 conversion | 6.54 % | 13.1 % |

The bed now fires in both models, and the **Aspen reactor converts about twice as much and runs
about 57 K hotter** than cheme's bed at the same feed, pressure and nominal bed volume.

## Why they differ (the causes, in order)

1. **The orders had to be written for the reaction to fire at all.** In the first run the
   reaction's `EXPONENT\2\<component>\MIXED` cells were empty and the extent was exactly
   1e-16 (not "small"): a power law with no reactant orders reads as rate zero. Writing
   N2 = 1 and H2 = 1 made the bed react (second run).
2. **The catalyst mass each model integrates over is not the same number.** cheme integrates
   over its declared 2000 kg of catalyst. Aspen sizes the reactor from its geometry
   (`INDEP_VAR` accepts `LENGTH` or `RES-TIME` only — `CATWT` is refused as a symbol) and
   derives its catalyst loading from the bed volume, the voidage and the catalyst density;
   `CATWT=2000` on the reference document is therefore not what the block integrates. The
   second run sizes the *bed volume* to 1 m3 (diameter 1.0 m, length 1.273 m, voidage 0.8) to
   match cheme's `catalyst_volume = 1.0 m3`, but the mass of catalyst inside that volume is
   only pinned once Aspen's catalyst density is known.
3. **The property method differs.** Aspen runs PENG-ROB (a cubic equation of state: K-values,
   heat capacities and the heat of reaction from its departure functions); cheme's bed is
   ideal gas with the components' ideal-gas data and `K` from those. At 100 bar the heat of
   reaction and the reverse (`1 - Q/K`) term are the sensitive parts, and the 57 K hotter
   outlet is consistent with a larger exotherm in the equation of state.
4. **The discretisation differs.** Aspen integrates along its own grid (`NPOINT = 10`), cheme
   its own; at these conversions the effect is small next to 1-3.

## What has to change before the comparison means anything

- Pin the catalyst mass Aspen integrates. The block derives it from the geometry, the voidage
  and the catalyst density; `CATWT` is not the independent variable (`INDEP_VAR` refuses it).
  Read the block's catalyst weight from its results, run cheme's bed at that mass, and record
  the pair.
- Separate kinetics from energetics: run both beds **isothermal** at 673.15 K as well. If the
  isothermal conversions agree and only the adiabatic outlet temperatures differ, the
  difference is the heat of reaction (the equation of state against ideal gas), not the rate
  law.
- The comparison is a measurement, not a claim that the two agree: native RPLUG support stays
  out of `ASPEN_UNITS` until a matched bed agrees within the tolerance table.

## The finding for the backend

A kinetic reaction cannot be built over COM: the reaction object can be created
(`Elements.Add("<id>!GENERAL")`), but its stoichiometry and its per-reaction tables are
reachable only through a GUI-created reaction (the install's own example and the owner's
reference both carry the structure; a COM-created one stays `INPUT_INCOMPLETE` at the block,
status 2105410, with every block-level field the working example has). Native RPLUG support
therefore needs either a GUI-built template document the worker fills in, or the existing
coupling route (cheme solves the bed, the simulator sees a conversion reactor). Until that
decision is made, `ASPEN_REFUSED` keeps `kinetic_pfr`.
