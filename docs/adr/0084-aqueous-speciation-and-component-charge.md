# 0084. Aqueous acid-base speciation, a qualified HCl-H2O system and a component's charge

- **Status:** Accepted
- **Date:** 2026-12-09

## Context

Process-library plants form salts (Tris·HCl), hydrolyse polyphosphoric acid, run cyanidation
at a controlled pH and pH-controlled fermentations (process-library#1404, #1405, #1406). Core
had no pK data, no speciation tool and no notion of an ion in `process/materials.yaml`; the
electrolyte route (ADR 0027, `electrolytes.yml`) qualified only NaCl-H2O. Plants wrote pH and
acid demands by hand, or listed "no electrolyte speciation" as a limitation.

Options considered: (a) extend the Pitzer route to speciation of mixtures (needs mixing
parameters and ion-pair equilibria per system, which core cannot qualify broadly); (b) an
external speciation code (PHREEQC and similar: a new runtime, its own databases); (c) a small
charge-balance solver on sourced pK data with Davies activity coefficients, a screening method
with a hard ionic-strength limit, and the Pitzer route kept for the few systems it qualifies.

## Decision

cheme-as-code takes (c):

- `domains/chemistry/speciation.py` solves the charge balance of a composition of reagents
  (mol per kg of water) for the activity pH, with the ionic strength iterated to a fixed
  point. Its data are package data, `domains/chemistry/acid_base.yml` (versioned, every value
  with its source: Goldberg, Kishore and Lennen 2002 for the buffers, Izatt et al. 1962 for HCN,
  Bandura and Lvov 2006 and Parker 1965 for water), carried in temperature by van 't Hoff with a
  constant heat-capacity change. Activity coefficients: Davies, neutral species 1, the
  Debye-Hueckel slope from CODATA constants and water's dielectric constant and density.
- It refuses, with `SpeciationError` (rule `cheme.chemistry-speciation-*` and a hint), an ionic
  strength above 0.5 mol/kg (Davies' usual limit, Stumm and Morgan 1996), a temperature outside
  0-50 C, an unknown reagent or system, and an end point it cannot reach in that range.
- It returns the pH, the fractions and apparent pK' of every system, the buffer capacity and,
  on request, the demand of a strong acid or base titrant for a target pH or a salt (a system
  brought to one form), with the end-point pH. `species_fractions` gives the fractions at a
  given pH and ionic strength. `cheme chemistry speciation` is the thin CLI; skill
  `aqueous-speciation` says when to use it, when Pitzer is needed and when to refuse.
- `electrolytes.yml` gains the system `HCl-H2O` (Pitzer and Mayorga 1973 parameters at 298.15 K,
  up to 5 mol/kg and 200 kPa(a)), benchmarked against Hamer and Wu (1972) Table 4 like NaCl-H2O.
  A system's enthalpy range is now optional (`null`: not claimed).
- `Component` gains an optional `charge` (int; unset is neutral). With it, `cheme validate`
  reports `cheme.reaction-charge-balance` for a reaction that creates charge, and the balance of
  a reactive block or step fails on a charge imbalance, next to its element balance.

## Consequences

- Positive: salt formation, neutralisation demands, buffer pH and charge states are computed
  from sourced data with stated conventions; ionic flowsheet components are checked for charge.
- Positive: the method reproduces the IUPAC standard buffers within 0.02 pH, and refuses
  rather than extrapolates into concentrated solutions.
- Negative: a screening method only: no ion pairs, complexes, solids or gas exchange; pH on the
  Davies single-ion convention. Changes to `schema.py` and `model.py` change the generator
  fingerprint: every example's BFD/PFD was rebuilt (only `generator_sha256` changes).
- Known limitations: H3PO4-H2O is not qualified as a Pitzer system (its partial dissociation
  needs a speciation in the solver and parameters core could not transcribe and benchmark
  here); polyphosphates are not in the data; temperatures outside 0-50 C are refused.

## Evidence

- #451; `src/chemeascode/domains/chemistry/speciation.py`, `acid_base.yml`,
  `src/chemeascode/domains/process/thermodynamics/electrolytes.yml` (`HCl-H2O`),
  `src/chemeascode/domains/process/schema.py` (`Component.charge`),
  `src/chemeascode/domains/chemistry/reactions.py` (`charge_change`),
  `src/chemeascode/interfaces/cli/chemistry.py` (`speciation`).
- Tests: `tests/test_speciation.py`, `tests/test_electrolytes.py`
  (`tests/data/electrolytes/hcl-h2o-reference.yaml`).
