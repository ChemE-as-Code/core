# 0083. A chromatography and ion-exchange `column:` step from capacity, column volumes and step yields

- **Status:** Accepted
- **Date:** 2026-12-09

## Context

Liquid-phase resin columns (protein A capture, ion exchange, resin adsorption) had no model in
the flowsheet. Process-library entries such as `monoclonal-antibody-1` and `cocarboxylase-1`
wrote them as component separators with stated recoveries and computed buffer, eluent and
regenerant volumes, resin use and step time by hand or in a library script (core#450).
`domains/process/separations/adsorption.py` covers a gas-phase TSA cycle only.

What such a step needs is accounting, not prediction: the bed follows from the bound
component's load over its dynamic binding capacity (DBC) and the load ratio; every buffer is
column volumes (CV) of that bed; the step yields and fraction cuts route the load components;
the cycle time is CV x bed height over velocity. An isotherm or breakthrough model
(Langmuir, steric mass action, equilibrium-dispersive) would predict the capacity and yields,
but needs data and solvers that the library entries do not have yet.

Options considered: (a) keep component separators and a report that derives buffers from
`recovery:`, which leaves the buffers out of the flowsheet and the LCA; (b) a separate file
such as `process/adsorption.yaml`, which the flowsheet, the recipe and the LCA would have to
join by id; (c) a key on the step, like `dryer:` and `still:`, solved by propagate.

## Decision

cheme-as-code adds an optional `column:` to a block or step (schema
`ChromatographyColumn` in `domains/process/schema.py`; existing files stay valid; a node without
it dumps as before):

- `capacity` (`component`, g/L of bed, optional `residence_time` in min), `load_ratio` in
  (0, 1], `cycles` per batch, `bed_height` (cm), `velocity` (cm/h, superficial), `resin`
  (`lifetime` in cycles, optional `bulk_density` kg/L), `phases` in order with exactly one
  `load`, and `provenance`/`source` for the stated figures;
- a buffer phase gives `volumes` (CV), `composition` (mass fractions) and `density`; every phase
  names a material `inlet` and `outlet` port of the step (buffers may share ports, the load has
  its own inlet); `yields` and `cuts` (`outlet`, `start`, `end` in CV, `yields`) route the load
  components; what no phase or cut takes leaves with the load's flow-through.

`domains/process/columns.py` solves it per hour of the flowsheet's year-average flows:
`B = 1000 m_bound / (DBC x load_ratio)` L of bed per hour; a phase of `n` CV is `n B / 1000`
m3/h of its buffer; the phase's time per cycle `n H / u`; the step time per batch `cycles` x
the cycle; per batch of `process/recipe.yaml` the bed `V = B h / cycles` and its diameter; the
resin used up `B / lifetime` L/h (times the bulk density in kg). The balance closes by
construction.

- `cheme process propagate --fill` writes the buffer inlets and every outlet (rule `column`).
- `cheme process columns [--case] [--json]` reports it (`cheme.process-column-unsolved`,
  `-outlet`, `-batch`, `-note`); `cheme validate` checks it (`cheme.process-column`).
- The recipe takes the step time from an operation `kind: column` with `from:` the step.
- The LCA takes the resin from a consumable with `column: <step>` in a mass unit, per hour of
  the same year-average flows (identical to per batch x batches over hours), with its
  `disposal:`; the buffers and spent buffers are ordinary `feed:` and `product:` flows.
- The model basis lists the column as `step-yields` (specified, never predictive).

A load whose residence time (`60 H / u` min) is shorter than the one its capacity was measured
at is refused (a finding, and propagate does not solve it): the capacity falls with the
residence time and is not extrapolated.

## Consequences

- Positive: buffers, eluate, flow-through and waste are streams the balance, the stream table
  and the LCA see; the recipe and the resin consumable follow from the same specification;
  the mAb capture and a cocarboxylase-like two-cut ion exchange are expressed as `column:` steps
  and tested (`tests/test_columns.py`).
- Positive: scale-up at constant bed height and residence time is the contract the inputs
  express; the skill `unit-ops-chromatography-and-ion-exchange` says how to use it.
- Negative: the yields and capacity are stated, not predicted; a wrong yield gives a closed but
  wrong balance. The model basis says `step-yields`, specified.
- Negative: the hold-up carried from one phase into the next, counter-ion exchange of buffer
  salts with the resin and the solutes' own volume in the eluate are left out (stated in the
  module's `ASSUMPTIONS`).
- Known limitations and open follow-ups: isotherms (Langmuir, steric mass action) with an
  equilibrium-dispersive or LUB breakthrough model, reusing the isotherm code of
  `separations/adsorption.py` (core#450 "later"); several columns in parallel or in a
  continuous (periodic counter-current) arrangement; pressure drop of the bed; buffer
  preparation and hold tanks in the recipe. Editing `schema.py` and `model.py` changes the
  generator fingerprint: the example sheets are rebuilt (only `generator_sha256` changes).

## Evidence

- core#450.
- `src/chemeascode/domains/process/columns.py`, `schema.py` (`ChromatographyColumn`),
  `propagate.py`, `recipe.py`, `model_basis.py`, `separations/coverage.py`;
  `src/chemeascode/domains/assessment/lca/schemas.py` (`Consumable.column`), `inventory.py`;
  `src/chemeascode/interfaces/cli/process.py` (`process columns`).
- `tests/test_columns.py`; skill `unit-ops-chromatography-and-ion-exchange`.
