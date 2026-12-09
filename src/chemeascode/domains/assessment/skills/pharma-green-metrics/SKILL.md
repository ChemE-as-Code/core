---
name: pharma-green-metrics
description: Mass-based green chemistry metrics of a route or plant per kg of product - cheme assess metrics (process mass intensity in total and by class: reagents, solvents, water, consumables, after the ACS GCI Pharmaceutical Roundtable; per step and cumulative for convergent routes; complete and simple E-factor; solvent and water intensity; solvent recovered vs incinerated; atom economy and reaction mass efficiency). Use when a design, an acceptance list or a comparison of routes asks for PMI or E-factor, when solvent or water use is to be cut, or before quoting a "kg per kg" figure for a pharmaceutical, fine-chemical or bioprocess route.
---

# Pharmaceutical green metrics (PMI, E-factor, atom economy, RME)

## Purpose and when to use

Give the mass efficiency of a route as the pharmaceutical industry reports it, from the
flowsheet rather than from a spreadsheet: how many kg of material enter per kg of product,
of which class, how much of it becomes waste, and how efficient the chemistry is in itself.
Use it when an acceptance list asks for PMI, when two routes or two solvent strategies are
compared, when the question is where the mass goes (solvents, water, a fermentation medium),
and to check a literature or vendor claim against the plant's own balance. It is not an LCA:
PMI counts kilograms, not impacts (a kg of water and a kg of a palladium catalyst count the
same); use skill `lca` for impacts.

## Required inputs and missing inputs

- `process/flowsheet.yaml` with every feed's flow and composition in the case studied, and the
  product's stream; run `cheme process propagate` and `cheme validate` first (a feed without
  flow is `cheme.metrics-missing-flow` and stops the PMI).
- The reference product: `functional_unit.product` of `lca/lca.yaml`, `--product`, or the one
  product of `category: product`. For a product leaving in solution, give `--component` with
  the product's component id: per kg of isolated product, not per kg of the solution.
- The class of every component that enters. Declared with `pmi_class: reagent | solvent |
  water` in `process/materials.yaml`, else derived by a stated rule: formula `H2O` is water, a
  reactant of `process/reactions.yaml` is a reagent. Anything else is
  `cheme.metrics-unclassified` and is counted, unclassified, in the total. Never leave a
  component unclassified to make a class look smaller; declare it.
- Consumables not in the flowsheet (activated carbon, filter aid, resins, a cleaning solvent
  per batch) in `lca/lca.yaml` `consumables:` in a mass unit; without that file they are not
  counted (`cheme.metrics-lca`, info).
- What happens to each product terminal that carries solvent: `category: by_product`
  (recovered), `wastewater`, `solid_waste`, `off_gas`, or a `treatment` in `lca/lca.yaml`
  (`route: incineration ...` counts as incinerated). Otherwise `cheme.metrics-solvent-fate`.
- The molar masses of every reaction participant for the atom economy.

## Workflow and tools

1. `cheme assess metrics [--component ID]`: PMI, PMI by class, cEF, sEF, solvent and water
   intensity, solvent fate, the class and the rule of every component, atom economy per
   reaction and RME per reactive block or step. Read the findings first.
2. `--by-step`: each top-level block's own fresh inputs per kg of the final product and its
   cumulative PMI (its own plus every block upstream of it). The last step's cumulative PMI is
   the route's (consumables of `lca/lca.yaml` are plant-wide and appear only in the total).
   For a convergent route this is the convergent PMI: each branch counted once.
3. Classify what is unclassified (`pmi_class`), name the fates, rerun until no
   `cheme.metrics-*` warning is left that you cannot explain.
4. `--json` for a comparison or a report; `--write` puts `checks/metrics.json` and
   `checks/metrics.md` beside the other checks, and `--check` in CI exits 1 when they are stale.
5. Compare routes on the same basis (same product, same component, same case, same treatment of
   recycles); state the basis with every number you quote.

Definitions, as computed:

- **PMI** = kg of all materials entering / kg of product (Jimenez-Gonzalez et al. 2011). Process
  water counts; utilities (steam, cooling water: feeds of `category: utility`) do not.
- **cEF** (complete E-factor) = PMI - 1, solvents and water included, no recycling assumed;
  **sEF** (simple E-factor) leaves solvents and water out (Roschangar, Sheldon and Senanayake
  2015). Sheldon's E-factor is kg waste per kg product (Sheldon 2007).
- **Solvent intensity** and **water intensity**: kg solvent (water) entering per kg product.
- **Atom economy** = nu_P M_P / sum(|nu_i| M_i over the reactants) (Trost 1991), from the
  stoichiometry; the desired product is the only product, or `--component`.
- **RME** (reaction mass efficiency) = kg of the desired product formed / kg of the reactants
  fed to the block, from the flowsheet streams (Constable, Curzons and Cunningham 2002): it
  includes yield and excess reactant, which atom economy does not.

## Validation and failure handling

- `cheme.metrics-product-basis` (warning): the product's mass includes its solvent or water.
  Give `--component`. As info, it says water or a solvent is incorporated into the product (a
  hydrolysis, a hydrate): sEF would be negative and is not reported, never clipped to 0.
- `cheme.metrics-out-of-range` (error): an atom economy or RME above 1. The stoichiometry, the
  molar masses or the streams are wrong; run `cheme validate` (element balance).
- `cheme.metrics-unsplit`: a feed without composition is counted unclassified; give it.
- `cheme.metrics-consumable`: a consumable in m3, L or ea is not converted (no density is
  assumed); give it in kg with a sourced density.
- `cheme.metrics-rme-product` (info): a reactive node forms several products; give
  `--component`. The atom economy of such a reaction is reported for each product.
- Typical ranges are literature ranges for orientation, never acceptance criteria. Sheldon's
  E-factors by industry segment (Sheldon 2007, Table 1; kg waste per kg product, water
  excluded in the original): oil refining < 0.1; bulk chemicals < 1 to 5; fine chemicals 5 to
  > 50; pharmaceuticals 25 to > 100. A pharmaceutical PMI far below the segment's range, or a
  bioprocess PMI below its medium and water use, usually means an input is missing. A
  plant-specific target needs its own source (the company's, or an ACS GCI benchmark).

## Outputs and provenance

- Markdown (default), `--json` (values with the product, component, case, every class with its
  rule, steps, reactions, findings and the sha256 of every input file), `checks/metrics.json`
  and `checks/metrics.md` (`--write`; no commit in them, so they stay current until an input
  changes).
- Every number is computed from the flowsheet, `lca/lca.yaml` and `reactions.yaml`; none is a
  default. The classes are declared or follow the stated rule, and the report names which.

## Required human judgment

Which product and component the metric is per kg of, which solvent is really recovered (a
recovery column in the flowsheet, a contract with a recycler) or incinerated, whether a
reacting water is a reagent, and whether recycles should be credited are the engineer's
decisions; record them in `DESIGN.md`. The pitfalls an agent must state rather than hide:

- **Recycles.** The PMI counts what crosses the flowsheet boundary: a solvent recovered and
  recycled inside the flowsheet counts by its make-up only, while cEF is defined without
  recycling. Quote which one you report; to report the once-through figure, model the solvent
  once through.
- **Water.** Process water counts in PMI (and dominates many routes); utility water does not.
  A water wash, a mother liquor or a fermentation medium make-up is process water.
- **Bioprocesses.** A fermentation's PMI comes from the medium and water, not from solvents
  (e.g. a vitamin B12 route: tonnes of input per kg); classify the medium components as
  reagents and do not compare it with a chemical route on solvent intensity alone.
- **Consumables** declared per batch in `lca/lca.yaml` (cleaning solvent) count as
  consumables, not as solvents; say so when the cleaning solvent is large.
- **Per kg of what.** A PMI per kg of a solution is not a PMI; give `--component`.
- Never quote a literature PMI or E-factor as the plant's; never fill an unknown flow with a
  typical value to complete the metric.

## References

- Jimenez-Gonzalez, C., Ponder, C.S., Broxterman, Q.B., Manley, J.B. (2011), Using the Right
  Green Yardstick: Why Process Mass Intensity Is Used in the Pharmaceutical Industry To Drive
  More Sustainable Processes, Org. Process Res. Dev. 15:912-917 (PMI; ACS GCI Pharmaceutical
  Roundtable)
- Sheldon, R.A. (2007), The E Factor: fifteen years on, Green Chem. 9:1273-1283 (E-factor;
  industry-segment ranges)
- Roschangar, F., Sheldon, R.A., Senanayake, C.H. (2015), Overcoming barriers to green
  chemistry in the pharmaceutical industry - the Green Aspiration Level concept, Green Chem.
  17:752-768 (sEF, cEF)
- Trost, B.M. (1991), The atom economy - a search for synthetic efficiency, Science
  254:1471-1477
- Constable, D.J.C., Curzons, A.D., Cunningham, V.L. (2002), Metrics to 'green' chemistry -
  which are the best?, Green Chem. 4:521-527 (reaction mass efficiency)
- ADR 0086; skills `lca`, `reactions`, `process-design`
