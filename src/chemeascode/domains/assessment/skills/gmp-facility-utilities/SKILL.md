---
name: gmp-facility-utilities
description: Count the GMP facility utilities of a pharmaceutical or biopharmaceutical plant as an LCA overhead - clean-room air handling (EU GMP Annex 1 grades, ISO 14644-1 classes, air changes, recirculation versus once-through, specific fan power, heating, cooling and humidification of the outdoor air), water for injections (distillation or membranes) and clean steam - per year or per batch with cheme assess facility-utilities. Use when an injectable, sterile or biologic product is assessed, when lca/lca.yaml excludes clean-room HVAC, WFI or clean steam, or when the battery limit of a GMP plant's LCA is decided.
---

# GMP facility utilities

## Purpose and when to use

In sterile and biopharmaceutical manufacturing the facility often uses more energy than the
process: classified rooms run 20-60 air changes per hour around the clock, the outdoor air is
heated, cooled and humidified, and WFI and clean steam are made from plant steam or
electricity. Leaving them out of an LCA understates the product's footprint. Use this skill to
declare the classified rooms, the air handling units and the water and steam demand, count
their energy with `cheme assess facility-utilities`, and carry it into `lca/lca.yaml` as
consumables per year or per batch. Use it whenever an LCA of an injectable, sterile or
biological product is set up, or when its `lca.yaml` lists the clean-room HVAC, WFI, clean
steam or CIP/SIP as outside the battery limit.

## Required inputs and missing inputs

- **Rooms and grades** (`layout/hvac.yaml`, skill `hvac-ducts`): each classified room with its
  `grade` (EU GMP Annex 1: A, B, C, D) or `iso_class` (ISO 14644-1: 5-8), its extent and
  height. EU GMP Annex 1 (2022) Table 1 maps the grades to ISO classes at rest and in operation
  (A: 5/5, B: 5/7, C: 7/8, D: 8/not predetermined). Neither Annex 1 nor ISO 14644 prescribes air
  changes: a room without `air_changes_per_h` takes the ASSUMED default of its class from
  `data/cleanroom-air.yaml` (B 60, C 40, D 20 /h; ranges B 40-80, C 20-60, D 15-30 /h). Grade A
  is unidirectional airflow: give `flow_m3h` = face area x 0.36-0.54 m/s (Annex 1 guidance
  value). Ask the HVAC designer for the room's real air (recovery test, particle and heat load)
  and write it with a `basis`.
- **Units** (`layout/hvac.yaml` `units:`): `outdoor_air_fraction` (1 = once-through; below 1 the
  rest is recirculated through HEPA filters), the fans' specific fan power `sfp_w_per_m3s` or
  EN 16798-3 `sfp_category` (vendor data; default SFP 4, ASSUMED), and `heat_recovery`
  (temperature efficiency; 0 where cross-contamination rules a wheel out).
- **Climate and operation** (`lca/facility-utilities.yaml`, `cheme schema facility-utilities`):
  an hourly CSV (`t_c`, optionally `x_g_kg`) of the site or the design degree-hours with their
  source (cheme-as-code ships no climate data: never invent one), the setpoints the outdoor
  air is treated to (`heat_to_c`, `cool_to_c`, humidity limits), `hours_per_year` (default 8760,
  no setback, ASSUMED), `batches_per_year`, and the chillers' `cooling_cop` where cooling is
  to be counted as electricity.
- **Water and steam** (`wfi:`, `clean_steam:`): the WFI drawn per batch or year by route
  (`med`, `vapour_compression`, `membrane`), and clean steam (SIP, humidification) in kg. The
  per-unit energy is a first-principles estimate on IAPWS-95 enthalpies with ASSUMED
  parameters (effects, lift, RO pressure and recovery): replace them with the still's or
  membrane plant's data sheet (ISPE Baseline Guide Vol. 4, Water and Steam Systems, gives the
  system design; vendor data give the energy).
- Missing: no grade, no climate, no WFI demand. Ask; do not fill a gap with a guess presented
  as data.

## Workflow and tools

1. Declare the rooms with their grades and the units in `layout/hvac.yaml`; run `cheme layout
   build`. A given air change rate outside its class's range is `layout-hvac-grade-air-changes`
   (error without a `basis`, warning with one).
2. Write `lca/facility-utilities.yaml` (climate, setpoints, hours, batches, COP, WFI, clean
   steam). The climate CSV goes under `lca/` too, with its source.
3. `cheme assess facility-utilities` prints the rooms (air changes marked ASSUMED where taken
   from the table), the units (outdoor air, SFP, fan, heating, cooling, humidification and
   dehumidification kWh/a), the water (kWh per m3 or kg and per year) and the totals by
   carrier per year and per batch, with every default assumed. `--json` for the numbers.
4. `cheme assess facility-utilities --lca [--basis batch]` prints `consumables:` entries for
   `lca/lca.yaml`: one per carrier (electricity, heat, cooling when no COP is given) with
   `missing:` set. Paste them, map each to the plant's background (`factor`, `activity` or
   `dataset`, e.g. the grid mix and the steam boiler) and remove `missing:`; then `cheme
   assess lca`.
5. Record the battery-limit decision in `DESIGN.md`: which facility utilities are inside the
   study, the allocation of a shared facility to this product (by batches, floor area or
   hours) and why.

## Validation and failure handling

- A value outside the validity range of `data/gmp-utilities.yaml` (outdoor -50..55 C,
  setpoints 10..30 C, SFP 200..6000 W/(m3/s), MED 2-8 effects, steam 0.5-6 bar(g), feed water
  5-90 C, RO recovery 0.5-0.95, ...) is `cheme.facility-out-of-range` (error): that unit or
  entry is not counted. Bring the value into range with a source, or count the utility outside
  the tool with its own source; never stretch the range.
- `cheme.facility-input`: the file is missing or does not validate (with its line), a unit
  named under `units:` is not in the model, no climate (thermal loads not counted, warning),
  no units in the model.
- Not modelled, so not counted: room internal gains (people, equipment, lighting) and the
  conditioning of recirculated air, reheat after dehumidification, WFI storage and loop heat
  losses and cooling of point-of-use, purified water pretreatment, CIP/SIP chemicals, process
  cooling. Name what is left out in the LCA's cut-off list.

## Outputs and provenance

- The report (Markdown, `--json`) with the source revision (commit and sha256) of
  `layout/plant-model.yaml`, `lca/facility-utilities.yaml` and the climate file; per value
  whether it was given or assumed (the "Assumed" list with each basis).
- `consumables:` entries for `lca/lca.yaml` (`facility-electricity`, `facility-heat`,
  `facility-cooling`) in kWh per year or per batch, sourced to this command.

## Required human judgment

- The battery limit: a dedicated facility belongs to the product; a shared multi-product
  facility is allocated, and the key (batches, hours, area) is a decision with consequences.
  Record it in `DESIGN.md`.
- The grade of each room and its air: the contamination control strategy and the HVAC
  designer, not a table, fix them. The table's ranges are rules of thumb (ASSUMED).
- Recirculation versus once-through: recirculation saves most of the thermal energy but is
  ruled out for potent compounds, solvents or live organisms; decide with the containment and
  safety assessment.
- WFI route: distillation or membranes (Ph. Eur. 0169 allows non-distillation WFI since 2017;
  check the target markets' pharmacopoeias and the regulator's expectations).

## References

- EU GMP Annex 1 (2022), Manufacture of Sterile Medicinal Products: grades, Table 1,
  unidirectional airflow 0.36-0.54 m/s (guidance value), recovery 15-20 min.
- ISO 14644-1:2015, Cleanrooms and associated controlled environments - Part 1: classification
  of air cleanliness by particle concentration.
- FDA (2004), Guidance for Industry: Sterile Drug Products Produced by Aseptic Processing,
  IV.A: at least 20 air changes per hour typically acceptable for ISO 8.
- W. Whyte (2010), Cleanroom Technology, 2nd ed., Wiley; ISPE Baseline Guide Vol. 3 (Sterile
  Product Manufacturing Facilities) and Vol. 4 (Water and Steam Systems): design practice;
  the air change ranges here are ASSUMED rules of thumb not checked against them.
- EN 16798-3:2017: SFP categories. ASHRAE Handbook - Fundamentals (2021), ch. 18: ventilation
  loads of standard air. IAPWS-95 (Wagner and Pruss 2002) via CoolProp (Bell et al. 2014).
- `docs/adr/0093-gmp-facility-utilities.md` (cheme-as-code).
