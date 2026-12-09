# 0081. Lumps by elemental composition: fractional per-C-mol formulas for biomass and media

- **Status:** Accepted
- **Date:** 2026-12-09

## Context

Microbial biomass, complex media (beet molasses, corn steep liquor, yeast extract) and solid
fuels (MSW, wood, black liquor, #413) have no molecular identity. They are described by an
element formula per C-mol (CH1.8O0.5N0.2, Roels 1983; Doran 2013, Section 4.6.1) or by an
ultimate analysis (mass fractions of C, H, N, O, S, P, ash, with moisture on a basis). The
formula parser took whole atom counts only, so `parse_formula("CH1.8O0.5N0.2")` returned None:
the element and carbon gates could not see a growth reaction written that way, while the
bundled `tech-bioprocessing` skill told agents to write exactly that (#448). Library plants
worked around it with scaled integer formulas (`C10000H9462O3676N193S30Cl49F4`).

Options considered: a separate parser path for lumps only (the formula maps every gate reads
are plain strings, so the lump flag would have to travel with every formula); a new component
kind (heavier schema change); fractional counts in the one parser plus a declaration on the
component that the validator enforces.

## Decision

- `chemistry.formulas.parse_formula` reads fractional counts (`\d+\.\d+`); whole counts stay
  ints, so every existing formula parses as before. `formula_from_mass_fractions` derives the
  per-C-mol formula (C, H, O, N first, counts to three decimals) from an ultimate analysis.
- `Component` gets one optional field, `elemental_composition` (`ElementalComposition`:
  `mass_fractions` element -> kg/kg, `ash`, `basis: dry | wet`, `moisture` with wet, `source`
  required). It declares the component a lump. The schema refuses fractions that do not sum to
  1 within 1 % with ash and moisture (ASSUMED tolerance), a wet basis without moisture, and
  fractions without carbon.
- The formula every balance reads is `Component.balance_formula()`: `formula`, else the one
  derived from the mass fractions. `Process.formulas()` (element gate, reactive block balance,
  `propagate`'s conversion reactor and independent reactions, the LCA carbon content and stream
  composition) and the screening balance use it; nothing else changes downstream.
- A lump is its ash-free dry matter: its `molar_mass` is per kmol of its formula (per C-mol),
  without ash, so that a reaction making or burning it conserves mass. The ash and the water of
  the analysed material are components of their own. (Doran's 25.9 kg/kmol for biomass with 5 %
  ash is the per-C-mol mass of the cells as weighed, not of the component.)
- Findings in `process/materials.yaml`: `cheme.process-lump-formula` (error: a fractional
  formula on a component without `elemental_composition`, or a lump without a readable
  formula), `cheme.process-lump-composition` (warning: formula and mass fractions disagree by
  more than 2 % per element per C-mol, ASSUMED) and `cheme.process-lump-molar-mass` (info when
  missing, with the value; warning when more than 1 % from the formula's mass, ASSUMED).
- Standard lumps, each with source, variability and status, are in
  `domains/chemistry/data/biomass-and-media.yaml` (`chemistry.lumps`). Only microbial and
  activated-sludge biomass get a formula; the media carry their proximate composition as
  ASSUMED ranges, since no element formula is standard for them.

## Consequences

- Positive: a growth reaction glucose + NH3 + O2 -> CH1.8O0.5N0.2 + CO2 + H2O balances in
  `propagate` and passes the element gate; #413's ultimate-analysis fuels use the same field.
- Positive: existing plant repositories are unchanged: the field is optional, whole-count
  formulas parse to the same ints.
- Negative: a typo such as `C2.5H6` on an ordinary component now parses; the validator reports
  it as an undeclared lump (error) rather than the parser silently returning None.
- Known limitations: ash and moisture are not split from a lump's feed automatically; a
  heating value (LHV/HHV) for the lump's reaction heat (#413) and a reference to a bundled lump
  by id are follow-ups. An ash component without a formula still makes a block's element
  balance not evaluable.

## Evidence

- #448; `src/chemeascode/domains/chemistry/formulas.py`, `chemistry/lumps.py`,
  `chemistry/data/biomass-and-media.yaml`, `process/schema.py` (`ElementalComposition`),
  `process/model.py` (`Process.formulas`, `_lump_rules`), `process/screening_balance.py`.
- `tests/test_lumps.py`.
