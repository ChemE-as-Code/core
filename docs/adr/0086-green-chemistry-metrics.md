# 0086. Green chemistry metrics (PMI, E-factors, atom economy, RME) from the flowsheet, with declared component classes

- **Status:** Accepted
- **Date:** 2026-12-09

## Context

Process-library acceptance lists (vitamin B12, cocarboxylase and others) ask for the process
mass intensity (PMI) of a route, and pharmaceutical and fine-chemical projects compare routes on
PMI, E-factor, atom economy and reaction mass efficiency. cheme-as-code had none of these: the
numbers were computed by hand from the stream table, with the classes (reagent, solvent, water)
chosen silently. The flowsheet already holds every feed and product with its composition,
`lca/lca.yaml` the consumables outside the flowsheet and their treatment, and
`process/reactions.yaml` the stoichiometry. Options considered: a skill that computes the
metrics in a script (rejected: an engineering method belongs in a domain function); folding
the metrics into `cheme assess lca` (rejected: PMI does not need factors or a background, and
must work without `lca/lca.yaml`); guessing the class of a component from its name or volatility
(rejected: not reproducible, and wrong for a solvent that reacts or a reagent used in excess).

## Decision

- `domains/assessment/metrics.py` holds `metrics_report(root, case, product, component)`,
  returning a `MetricsReport` (values, classes with their rule, per-step results, reactions,
  findings, input fingerprints). `cheme assess metrics [--json] [--by-step] [--product]
  [--component] [--case] [--write | --check]` is a thin wrapper; `--write` writes
  `checks/metrics.json` and `checks/metrics.md` (no commit in them, so `--check` stays current
  until an input changes), following `assess lca --write/--check`.
- Definitions: PMI = mass of all materials entering the plant per kg of product, in total and
  by class reagents, solvents, water, consumables (ACS GCI Pharmaceutical Roundtable;
  Jimenez-Gonzalez et al. 2011, Org. Process Res. Dev. 15:912); cEF = PMI - 1 and sEF without
  solvents and water (Roschangar, Sheldon and Senanayake 2015, Green Chem. 17:752; Sheldon
  2007, Green Chem. 9:1273); solvent and water intensity; atom economy from the stoichiometry
  (Trost 1991, Science 254:1471); reaction mass efficiency of each reactive block or step from
  its streams (Constable, Curzons and Cunningham 2002, Green Chem. 4:521).
- The reference product is `functional_unit.product` of `lca/lca.yaml`, `--product`, or the
  plant's one product of category `product` (or its only product); `--component` counts the
  product's component instead of the whole stream.
- A component's class is declared, or follows a stated rule, never a guess: the new optional
  field `pmi_class: reagent | solvent | water` of a component in `process/materials.yaml`; else
  formula H2O is water; else a reactant of `process/reactions.yaml` is a reagent; else it is
  counted unclassified with `cheme.metrics-unclassified`. The field is excluded from a
  component's dump when unset, so existing repositories and fingerprints are unchanged.
- What is counted: material feeds except those of category `utility`; consumables of
  `lca/lca.yaml` in a mass unit (others: `cheme.metrics-consumable`). A solvent recycled inside
  the flowsheet counts by its make-up.
- Solvent fate: the reference product carries it `in_product`; another product's `treatment` in
  `lca/lca.yaml` decides (recyclable or byproduct: recovered; waste with a route naming
  incineration: incinerated; other waste: other_waste; an emission: emitted); else its category
  (by_product, product: recovered; wastewater, solid_waste: other_waste; off_gas, emission:
  emitted); else unknown with `cheme.metrics-solvent-fate`.
- `--by-step`: per top-level block, its own fresh inputs per kg of the final product and its
  cumulative PMI with every block upstream of it through the streams, so that each branch of a
  convergent route is counted once and the last step's cumulative PMI is the route's.
- Refusals: a negative sEF (the product's mass includes solvent or water, or water is
  incorporated into it) is not reported (`cheme.metrics-product-basis`); an atom economy or RME
  above 1 is an error (`cheme.metrics-out-of-range`) and not reported; a feed without flow
  stops the PMI (`cheme.metrics-missing-flow`); a reactive node with several products and no
  `--component` gets no RME (`cheme.metrics-rme-product`).
- Skill `pharma-green-metrics` (domains/assessment) gives the definitions, what counts, the
  literature ranges (Sheldon's industry segments, marked as literature ranges) and the pitfalls.

## Consequences

- Positive: PMI and E-factors come from the same balance as the stream table and the LCA, with
  the classes stated; a route comparison is reproducible, and `--check` keeps a quoted figure
  tied to its inputs.
- Positive: no new required input; a repository without `pmi_class` gets the rule-based classes
  and findings for what remains.
- Negative: a component that is a solvent in one step and a reagent in another has one class;
  declare the dominant use and say so.
- Known limitations: the step PMI on each intermediate's own basis (the ACS GCI step PMI per kg
  of isolated intermediate) is not computed, only the contribution per kg of final product and
  the cumulative PMI; consumables are plant-wide, not assigned to steps; recycles are credited by
  modelling (make-up counted), not by an option; no gate kind checks a PMI threshold.

## Evidence

- `src/chemeascode/domains/assessment/metrics.py`, `src/chemeascode/interfaces/cli/assess.py`
  (`metrics`), `src/chemeascode/domains/process/schema.py` (`Component.pmi_class`).
- `tests/test_assessment_metrics.py`: a synthetic convergent three-step route (PMI 4.6925 kg/kg,
  sEF 0.1211, solvents 400 kg/h incinerated and 300 kg/h recovered, RME 0.9375 with 10 kg/h of
  excess reagent) and `examples/process-semibatch` (water incorporated in acetic acid: sEF
  refused).
- `src/chemeascode/domains/assessment/skills/pharma-green-metrics/SKILL.md`, REFERENCE.md.
