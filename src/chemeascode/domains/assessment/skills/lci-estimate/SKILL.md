---
name: lci-estimate
description: Screening LCI dataset for a process without a flowsheet - cheme assess lci-estimate (Tier 0 stoichiometric from process/reactions.yaml, a yield and the sourced defaults of Hischier et al. 2005; Tier 1 with yields, utilities and emissions taken from open literature, patents or BREFs; Tier 1b --method piccinno, a lab or patent recipe of a fine chemical or API scaled up to an industrial batch after Piccinno et al. 2016 with solvent recovery and waste fates), every default exchange assumed and cited, element balance mandatory, calculation maturity, design maturity and DQR capped by the tier. Use when a process must enter an LCI database or the Atlas before it has a design, when breadth is asked for, or when a stoichiometric or literature-based estimate is compared with a full design.
---

# Tiered LCI estimate

## Purpose and when to use

Give a process that has no flowsheet yet a balanced, labelled screening LCI dataset
(`kind: lci_dataset`) within hours: Tier 0 from the reaction stoichiometry and sourced
defaults, Tier 1 from values taken from sources. Use it for breadth (a library that needs many
processes), for a first look at a route before designing it, and to check an estimate against
a full design (`--compare`). For fine chemicals and APIs, whose inventory is dominated by
solvents and batch energy that a stoichiometric tier never sees, use **Tier 1b**
(`--method piccinno`): a lab or patent recipe (masses, solvents, temperatures, times,
pressures, isolated yield) scaled up to an industrial batch after the framework of Piccinno,
Hischier, Seeger and Som (2016). Do not use it when a flowsheet exists: `cheme assess lca` (skill
`lca`) derives the dataset from the design (Tier 2 and up), and that always supersedes an
estimate.

## Required inputs and missing inputs

- `process/reactions.yaml` with the reactions of the route (skill `route-selection` chooses
  them) and `process/materials.yaml` with every component's `formula`: the molar masses come
  from the formulas, and the element balance needs them. Run `cheme validate` first; an
  unbalanced reaction makes the estimate refuse to write.
- The reference product (a component id) and, for several reactions, the key reactant and the
  selectivity to the products (kmol per kmol of the key converted), from a source
  (`selectivity_source`; required at Tier 1, else the dependent amounts are `assumed`).
- The fate of every by-product: `coproduct`, `air`, `water`, `wastewater` or `waste`. There is
  no default fate; ask the user or take it from the source, and say why in `reason`.
- Tier 1: the yield, electricity and heat per kg of product, each with its source (publication
  and table or page). Further exchanges (auxiliaries, catalysts, emissions) with sources.
- Tier 1b: a recipe from one source (a patent example, an experimental section) with every
  charged material's mass or volume, the temperatures and times of each operation, vacuum
  pressures, the isolated mass and purity. Every charged component needs a `formula` in
  `process/materials.yaml`; give `liquid_heat_capacity`, `liquid_molar_volume` and
  `heat_of_vaporization` with their source for the solvents (drying refuses a liquid without
  `heat_of_vaporization`; the others fall back to ASSUMED defaults with a warning). What the
  source names without an amount (an acid for the pH, activated carbon) goes in `omitted`; a
  gas fed under pressure without an amount is `stoichiometric: true`. Where the source gives a
  range, take the midpoint and say so in `note`; where it gives nothing (drying conditions),
  write the assumption in `note`.
- **Never fill in a number without a source.** A value nobody can cite stays the default (Tier
  0) or is left out and stated; do not make a Tier 1 out of numbers from memory.

## Workflow and tools

1. **Write `lca/estimate.yaml`** (`cheme schema lci_estimate`, docs/framework/lci-estimate.md):
   `id`, `tier`, `product`, `reactions`, `key` and `selectivity` when there are several,
   `byproducts`, `location` and `year`. Leave out what you have no source for: the defaults
   then apply and are labelled.
2. **Losses.** By default each reactant's unconverted input goes 0.2 % to air and the rest to
   wastewater treatment. A gas reactant is purged rather than drained: set
   `losses: {fate: {<component>: air}, reason: ...}`. Use `losses.water: water` only when the
   loss really is a direct emission (no treatment). The default split
   warns (`cheme.lci-loss-split`) for gases and components of unknown volatility.
3. **Run** `cheme assess lci-estimate` and read the findings: `cheme.lci-estimate` (a reaction
   that does not form the product, a by-product without a fate, selectivities that do not fix
   the extents), `cheme.lci-unbalanced` (the elements do not close: check the stoichiometry
   and the formulas). Read the dataset: every exchange marked `assumed` names its default rule
   in `source`; `[ASSUMED]` marks a default number not confirmed in its source.
4. **Document** under `documentation:` what cheme cannot derive (version, geography
   description, classification, review `unreviewed`, rights, data generator); cheme fills the
   uuid, system model (cut-off), modelling principle, boundary, time and `valid_until`.
5. **Write** `cheme assess lci-estimate --write` (`lca/datasets/<id>.yaml`) and commit it with
   the estimate. `--check` in CI keeps it current.
6. **Compare** with a design where one exists (`--compare` in a repository with a flowsheet of
   the same process): report the error per quantity and its range with the estimate.
7. **Tier 1b** (`lca/lab-recipe.yaml`, `cheme schema lab_recipe`; worked example
   `examples/lci-scale-up-tris`, CN113200877A Example 1): write the steps in the source's
   order, each with `carry` (`none`, `all` the previous batch, `product` only the isolated
   product), `charge` (component, role `reactant`/`solvent`/`catalyst`/`auxiliary`, mass or
   volume) and `operations` (`heat`, `cool`, `hold` with time, `vacuum`, `dry`, `filter`,
   `centrifuge`). Run `cheme assess lci-estimate --method piccinno` and read the energy items
   in the `input:heat` and `input:electricity` sources: solvent distillation usually dominates.
   A sourced solvent `recovery` (with `reason`) replaces the ASSUMED 0.75 where the plant's
   practice is known; a recovered catalyst (Raney nickel, precious metals) needs its own
   `recovery`. Then `--write`, as for the other tiers.

   *Validity and limits.* The method scales liquid-phase batch steps at the lab's ratios (no
   solvent reduction); it refuses temperatures outside -20 to 200 degC and vacuum below 1 kPa,
   a recipe that charges less of a reactant than the reactions consume at the isolated yield,
   and a by-product without a fate. It does not estimate the reflux boil-up of a step held at
   a solvent's boiling point (`cheme.lci-scale-up-reflux`), gas compression
   (`cheme.lci-scale-up-pressure`), cooling water, cleaning, HVAC or infrastructure: all bias
   the inventory low. The yield loss is booked as unconverted reactants (no unnamed
   by-products). Most energy defaults are ASSUMED (`data/scale-up-defaults.yaml` says which):
   the result is a screening inventory, with Tier 1's caps.

## Validation and failure handling

- The element balance is mandatory: a dataset whose elements do not close is never written.
  Fix the reaction or the formula; never add a balancing exchange without a physical reason.
- `cheme.lci-tier-maturity`: the library manifest claims a design maturity above `concept` beside a Tier 0
  or 1 dataset. Lower the claim; reaching `balanced` needs a flowsheet.
- `cheme.lci-tier-quality`: a pedigree better than the tier's floor. The tier caps the data
  quality; a better rating needs better data (Tier 1, then a design).
- `cheme.lci-default-not-assumed`, `cheme.lci-default-unlisted`: the dataset was edited by
  hand. Change the estimate and regenerate; never edit the generated file.
- `cheme.lci-scale-up` (Tier 1b): the recipe is outside the method's validity or inconsistent
  with the reactions. Fix the recipe against its source; never widen a range or invent an
  amount to make it pass. `cheme.lci-scale-up-property`: a component took a default heat
  capacity or density; give the property with its source when the component matters.

## Outputs and provenance

- `lca/datasets/<id>.yaml`: the dataset per kg of product, with `generation: {tier, method,
  defaults, defaults_used, maturity_cap, pedigree_floor, dqr_floor, components, formulas,
  balance}` and `provenance.files` (sha256 of the estimate, reactions and materials).
- `--json`: the dataset, its balance, the findings and the source revision.
- Tier 1b: `generation.tier: 1` with `tier_label: 1b`, the method citing Piccinno et al. 2016,
  `defaults: cheme scale-up-defaults <version>`; every solvent, catalyst and waste exchange
  that takes a default recovery or fate is `assumed` and names its rule.
- Studies that read the dataset as a background get `cheme.lci-tier` (info): their results rest
  on a screening estimate.

## Required human judgment

The route, the fates of the by-products, whether a source's yield or energy applies to the
process, and whether a screening estimate is fit for the question are the engineer's and LCA
practitioner's decisions. An agent writes the estimate, cites each value, runs and compares,
and says plainly that the result is a Tier 0, 1 or 1b estimate. For Tier 1b the engineer
judges whether the lab or patent example represents the industrial route, the solvent recovery
and catalyst reuse of the plant, and whether the omitted materials and the unestimated reflux
matter; the agent reads the recipe from the source as written, never improves a yield. It never upgrades a tier by
inventing sources, never presents an estimate as a design, and never raises a manifest's
design maturity because a dataset exists.

## References

- docs/framework/lci-estimate.md (defaults, caps, validation), docs/framework/lca.md
- Hischier, R., Hellweg, S., Capello, C., Primas, A. (2005), Int J LCA 10(1) 59-67,
  doi:10.1065/lca2004.10.181.7 (section 2.3, the stoichiometric approach)
- Althaus, H.-J. et al. (2007), Life cycle inventories of chemicals, ecoinvent report No. 8
- Parvatker, A.G., Eckelman, M.J. (2019), ACS Sustain. Chem. Eng. 7:350 (methods compared)
- Piccinno, F., Hischier, R., Seeger, S., Som, C. (2016), J. Clean. Prod. 135:1085-1097,
  doi:10.1016/j.jclepro.2016.06.164 (the scale-up framework of Tier 1b; not read for the
  defaults, which say where each number comes from)
- Ansar, M.A., van Zelm, R., Ragas, A.M.J. (2025), ACS Sustain. Chem. Eng. 13:20363,
  doi:10.1021/acssuschemeng.5c04708 (secondary source of the filtration, centrifugation and
  solvent-recovery steam values)
- skills `lca`, `route-selection`
