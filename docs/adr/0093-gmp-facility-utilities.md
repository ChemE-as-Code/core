# 0093. GMP facility utilities: cleanroom grades in the layout, their energy in assessment

- **Status:** Accepted
- **Date:** 2026-12-09

## Context

Sterile and biopharmaceutical plants spend much of their energy on the facility: classified
rooms with 20-60 air changes per hour, outdoor air heated, cooled and humidified around the
clock, water for injections (WFI) and clean steam. Library entries (monoclonal-antibody-1,
process-library#1405, #1406) left these out of the LCA battery limit because cheme-as-code
could not count them: `domains/spatial/hvac.py` computed room geometry and airflow only, with
no grade, no fan power, no thermal load and no link to `lca/lca.yaml` (core#460, child of
#388).

Options for the command: (a) `cheme layout hvac --energy` in the spatial domain; (b)
`cheme assess facility-utilities` in the assessment domain. There is no `cheme layout hvac`
command (the ducts are built by `cheme layout build`), the energy needs a climate, operating
hours, batches, WFI and clean steam that are not layout data, and the result is an LCA
overhead. The architecture lets `assessment` read the layout model as a file (as the material
take-off does) but not import `spatial`.

## Decision

- **Classification and air are layout data.** `layout/hvac.yaml` rooms take optional `grade`
  (EU GMP Annex 1: A-D) and `iso_class` (ISO 14644-1: 5-8); a classified room may omit its air
  and gets the default air changes of its class from the package table
  `domains/spatial/data/cleanroom-air.yaml`. Its grade-to-class mapping is Annex 1 (2022)
  Table 1; its air change ranges and defaults are ASSUMED rules of thumb (one sourced floor:
  FDA 2004, at least 20 /h for ISO 8). Grade A / ISO 5 is unidirectional and must give
  `flow_m3h`. Units take optional `outdoor_air_fraction`, `sfp_w_per_m3s` or EN 16798-3
  `sfp_category`, and `heat_recovery`. The layout model carries the room's `grade`,
  `iso_class` and `air_changes_source` and the unit's energy fields, only when declared, so
  existing models are unchanged. A new model rule `layout-hvac-grade-air-changes` flags given
  air changes outside the class's range (error; warning when the room states its `basis`).
- **Energy is assessment.** `domains/assessment/facility_utilities.py`
  (`facility_utilities_report(root)`, command `cheme assess facility-utilities`) reads
  `layout/plant-model.yaml` as a file and a new optional input `lca/facility-utilities.yaml`
  (`FacilityUtilities`, `cheme schema facility-utilities`). Fans: SFP x (supply + extract) x
  hours. Thermal loads on the outdoor air only: 1.23 kJ/(m3 K) and 3.01 kJ/(m3 g/kg) (ASHRAE
  Fundamentals 2021, ch. 18) times degree-hours and humidity-hours from an hourly climate CSV
  or given directly; heat recovery reduces the sensible loads. The package ships no climate.
- **WFI and clean steam are per-unit intensities, not LCI datasets.** WFI by multiple-effect
  distillation (heat), vapour compression or membranes (electricity) and clean steam (heat) are
  first-principles estimates on IAPWS-95 enthalpies (computed with CoolProp) with ASSUMED,
  overridable parameters in `domains/assessment/data/gmp-utilities.yaml`. They are expanded to
  their energy carriers rather than written as `kind: lci_dataset` files; generated utility
  datasets remain #444.
- **Refuse, do not extrapolate.** Every default and given parameter has a validity range in
  the package table; a value outside it is `cheme.facility-out-of-range` (error) and that unit
  or demand is not counted.
- **The LCA link is a paste-ready overhead.** `--lca [--basis year|batch]` prints
  `consumables:` entries (one per carrier: electricity, heat, cooling unless a chiller COP
  turns cooling into electricity) validated by the LCA `Consumable` schema, with `missing:`
  until the plant maps the carrier to its background. The command never writes `lca/lca.yaml`.
  The battery-limit decision (inside the study or not, allocation of a shared facility) is the
  plant's, recorded in its `DESIGN.md`; the skill `gmp-facility-utilities` guides it.

## Consequences

- Positive: a GMP plant's facility energy is counted from the same rooms that size its ducts,
  with every assumption listed; the LCA gets it as an explicit, sourced overhead per year or
  per batch.
- Positive: optional fields only; existing `hvac.yaml` files and models are unchanged.
- Negative: the defaults (air changes, SFP, WFI parameters) are rules of thumb; a result built
  on them is a screening number until replaced by design and vendor data.
- Known limitations: room internal gains and the conditioning of recirculated air, reheat after
  dehumidification, WFI storage and loop losses, purified water pretreatment and CIP/SIP are
  not modelled; the outdoor air duct is still sized for all the supply air when
  `outdoor_air_fraction` is below 1; generated utility LCI datasets are #444.

## Evidence

- core#460; `src/chemeascode/domains/assessment/facility_utilities.py`,
  `src/chemeascode/domains/assessment/data/gmp-utilities.yaml`,
  `src/chemeascode/domains/spatial/data/cleanroom-air.yaml`, `domains/spatial/hvac.py`,
  `domains/spatial/schemas.py`, `domains/assessment/schemas.py`,
  `interfaces/cli/assess.py`, skill `domains/assessment/skills/gmp-facility-utilities/`.
- Tests: `tests/test_facility_utilities.py`.
