# 0089. Batch plant TEA: cross-checked cost classes, labour per batch, QC/QA share and the campaign

- **Status:** Accepted
- **Date:** 2026-12-09

## Context

Low-volume batch and fermentation plants (2 to 10 000 t/a, process-library#1404 to #1406)
had a batch basis in the TEA (`operation.batch`, ADR 0051) but no way to cost their equipment,
labour or quality control on that basis (core#456):

- the equipment estimate held Turton's vessels, exchangers, pumps, compressors and fans only;
  a reactor was costed as a carbon steel pressure vessel, and nothing named a glass-lined
  reactor, a fermenter, a disc-stack centrifuge, a Nutsche filter-dryer, a vacuum dryer, a
  crystallizer or a chromatography skid;
- labour was a headcount, while a batch plant's labour follows the operator-hours of each
  batch;
- QC/QA was at best a fixed `OpexItem`;
- a product made in campaigns on a multipurpose train had no cost per kg at its share of the
  year.

Licence: the package data `turton-capcost.yaml` records correlation coefficients as facts with
their table and a second, openly licensed transcription each was cross-checked against;
factors whose transcriptions disagree, or that only one transcription gives, are left out.
Towler and Sinnott's Table 7.2 rows (glass-lined reactor, high-speed disk centrifuge) are
transcribed in OpenPyTEA (MIT), the disk centrifuge also in difflow (MIT), but the CEPCI value
of their cost basis (January 2010) could not be checked against a source here, and the
glass-lined row has one transcription only.

## Decision

1. **Cost classes.** `turton-capcost.yaml` gains seven Turton et al. (2018) Table A.1 rows,
   each cross-checked against OpenPyTEA and difflow (jkitchin/differentiable-flowsheets, MIT):
   jacketed agitated reactor (0.1-35 m3), jacketed non-agitated reactor (5-45 m3), autoclave
   (1-15 m3), batch crystallizer (1.5-30 m3), tray dryer (1.8-20 m2), plate and frame filter
   (0.5-80 m2), leaf filter (0.6-235 m2). They carry no bare module factor (none is
   cross-checked): purchased cost only, the project's `fbm` with its `factor_source` completes
   them. Outside the range they are refused (`estimate-equipment-range`), never extrapolated.
   A class naming them unambiguously chooses them (Autoclave, Jacketed(Non)AgitatedReactor or
   JacketedStirredVessel, BatchCrystallizer, TrayDryer, FilterPress, LeafFilter); a generic
   reactor stays a pressure vessel as before. A class naming a glass-lined vessel, a
   fermenter or bioreactor, a Nutsche filter-dryer, a centrifuge, a chromatography skid or
   resin, a vacuum dryer, or a crystallizer that does not say batch is **not covered** (a
   finding), never costed as a plain vessel; its quotation in `estimate/cost-basis.yaml`
   (`cost`, `currency`, `year`, `status`, `source`) covers it, as for any class.
2. **Labour per batch.** A recipe operation may give `operators` (people attending it over
   its duration); `cheme process recipe` reports `operator_hours` per batch (their sum) and
   the info `recipe-operators` for the operations without. `fixed_opex.labour_per_batch:
   {operator_hours | recipe: true, cost_per_hour, supervision}` is the alternative to the
   headcount (`labour`, not both): operator-hours x cost per hour x (1 + supervision) per
   batch, times the batches this product makes, at each year's load. Its input id is
   `opex:labour`.
3. **QC/QA.** `fixed_opex.qc_qa: {facility, share}` is a share of the operating labour
   (headcount and per batch), input `opex:qc_qa`. Without `share`, a `chemical` facility takes
   0.15, ASSUMED: the middle of the laboratory charges of 10-20 % of operating labour of
   Peters, Timmerhaus and West (2003), ch. 6 (an info finding says so). `pharma` and
   `biopharma` (GMP) have no default: the share is given with its source, else the error
   `tea-qc-qa`.
4. **Campaign.** `operation.batch.campaign` (a share of the year) takes the product's share of
   the train's batches (input `operation:campaign`); `campaign_allocation: train` (default)
   makes the product bear the whole train's capital, fixed cost and events, `share` only its
   campaign share of them (a multipurpose train), so the LCOP and the cash cost are the cost
   per kg at that campaign.

## Consequences

- Positive: a batch plant's TEA can use the recipe's batches and operator-hours, a sourced
  QC/QA share, and states the cost per kg at the campaign; batch equipment is costed where a
  cross-checked row exists and is otherwise uncovered with a reason, not understated.
- Positive: every new field is optional; a file without them evaluates as before, and the
  recipe's JSON carries `operator_hours` only when an operation gives operators.
- Negative: the batch rows are purchased cost only until the project gives a bare module
  factor.
- Known limitations: no package row for glass-lined reactors, fermenters, disc-stack
  centrifuges, Nutsche filter-dryers, vacuum (agitated) dryers, chromatography skids or
  resin (quotations only); no pharma or biopharma QC/QA default. A Towler and Sinnott basis
  (another CEPCI base per row) would follow once its cost index is verified.

## Evidence

- core#456; `src/chemeascode/domains/assessment/data/turton-capcost.yaml`,
  `domains/assessment/equipment_cost.py` (`_batch_class`), `domains/process/recipe.py`
  (`Operation.operators`, `RecipeResult.operator_hours`), `domains/assessment/tea/schemas.py`
  (`BatchLabour`, `QcQa`, `Batch.campaign`), `tea/build.py` (`QC_QA_DEFAULTS`), `tea/model.py`.
- Tests: `tests/test_tea_batch_costs.py`.
- Sources: R. Turton et al., Analysis, Synthesis, and Design of Chemical Processes, 5th ed.,
  2018, Table A.1; OpenPyTEA `cost_correlations.csv` (MIT); difflow
  `src/difflow/economics/capital.py` (MIT); M. S. Peters, K. D. Timmerhaus, R. E. West, Plant
  Design and Economics for Chemical Engineers, 5th ed., McGraw-Hill, 2003.
