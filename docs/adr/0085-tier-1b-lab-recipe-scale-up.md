# 0085. Tier 1b: a lab or patent recipe scaled up to an industrial LCI (Piccinno et al. 2016)

- **Status:** Accepted
- **Date:** 2026-12-09

## Context

`cheme assess lci-estimate` builds Tier 0 (stoichiometric, Hischier et al. 2005) and Tier 1
(sourced conceptual) datasets for processes without a flowsheet. Both see the reactions, a
yield and site-average energy. Fine chemicals and APIs, which the process library needs for
routes known only from patent examples (ChemE-as-Code/process-library#1404 to #1406), use ten
to a hundred times that energy and are dominated by solvents, which neither tier sees (#452).

Piccinno, Hischier, Seeger and Som (2016, J. Clean. Prod. 135:1085) give a framework to scale
a lab procedure up to an industrial batch for LCA: scale each step at the lab's ratios, then
estimate heating with heat loss, cooling, stirring, vacuum, drying, filtration, solvent recovery
and waste fates. No open copy of the paper was available, so its default numbers could not be
read; a secondary source (Ansar, van Zelm, Ragas 2025, ACS Sustain. Chem. Eng. 13:20363)
restates some values.

Options considered: extend `lci_estimate` (`kind: lci_estimate`) with recipe fields; a new
input file and a separate domain function behind the same command; a new command.

## Decision

- cheme-as-code adds **Tier 1b**: `cheme assess lci-estimate --method piccinno [path]` reads a
  new file kind, `lca/lab-recipe.yaml` (`kind: lab_recipe`, schema `cheme/lab_recipe/v1`,
  catalogue name `lab_recipe`): the source, the isolated product and mass, the reactions, and
  steps with their charges (component, role, mass or volume, optional sourced recovery and fate)
  and operations (heat, cool, hold, vacuum, dry, filter, centrifuge). `--method stoichiometric`
  (the default) keeps Tier 0 and 1 unchanged.
- The method lives in `domains/assessment/lca/scale_up.py` (`lci_scale_up(root, path)`),
  returning the same `EstimateResult`, written by the same `estimate_yaml`, checked by the same
  `tier_findings` and compared by the same `compare_with_design` as the other tiers.
- A Tier 1b dataset is `generation.tier: 1` with a new optional `generation.tier_label: 1b`: it
  takes Tier 1's caps (calculation maturity `sourced`, design maturity `concept`) and the
  floor `[3, 4, 3, 3, 3]`. Messages and the written header name the label.
- Its defaults are a separate versioned file, `data/scale-up-defaults.yaml`
  (`cheme scale-up-defaults`), each value with its source and a status `confirmed`, `secondary`
  (read in a secondary source without a primary one) or `ASSUMED`. No value is attributed to a
  table of Piccinno et al. (2016) unread. Every exchange that takes a default is `assumed` and
  cites its rule; the energy exchanges list their items.
- The element balance stays mandatory: the reactions at the isolated yield give what is
  consumed and formed, the rest of each reactant leaves unconverted. The estimate refuses a
  recipe outside the defaults' validity (temperature, vacuum), one that charges less than the
  reactions consume, and drying a liquid without a heat of vaporisation; it warns where it
  takes default properties or omits the reflux boil-up or gas compression.

## Consequences

- Positive: a patent example becomes a labelled, balanced inventory per kg in which solvents
  and batch energy appear, with each assumption visible and replaceable; the library can carry
  fine chemicals at a tier between stoichiometry and design.
- Positive: the schema change is additive (a new file kind, an optional `Generation` field);
  existing estimates and datasets are unchanged.
- Negative: most energy defaults are ASSUMED until the paper or industrial data are read; the
  results are screening values only.
- Known limitations and open follow-ups: no solvent reduction at scale; reflux boil-up, gas
  compression, cooling water, cleaning and HVAC not estimated; the yield loss booked as
  unconverted reactants; one recovery rate per solvent. The library's tier vocabulary
  (process-library ADR 0039, `docs/lci.md`) needs a companion amendment there.

## Evidence

- #452; `src/chemeascode/domains/assessment/lca/scale_up.py`,
  `src/chemeascode/domains/assessment/lca/data/scale-up-defaults.yaml`,
  `LabRecipe` in `src/chemeascode/domains/assessment/lca/schemas.py`.
- `tests/test_lci_scale_up.py`, `examples/lci-scale-up-tris` (CN113200877A, Example 1).
- `docs/framework/lci-estimate.md`, skill `lci-estimate`.
