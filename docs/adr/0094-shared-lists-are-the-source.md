# 0094. The shared lists are the source: one loader for every list reader

- **Status:** Proposed
- **Date:** 2026-12-09

## Context

ADR 0080 made plant-formats check the shared documents and let `cheme migrate --to plant-formats`
derive `pac/equipment-list`, `pac/line-list` and `pac/instrument-list` from cheme's own lists, which
stay the source. The lists so exist twice, and a fingerprint check only reports when they drift.

cheme reads its lists in about 35 places, loading them three ways: through `Workspace.parsed_lists`
(15), through `validate`'s own loader (2), and by parsing the YAML again (18: the viewer, the
checks, line numbers for findings). About 30 functions then read the fields: cost estimates, LCA,
TEA, layout and routing, datasheets, control and electrical cross-checks, the stream links, HAZOP
tags, status and maturity. Their models (`EquipmentList`, `LineList`, `InstrumentList`,
`PipingItemList`) are keyed by tag and line number, with units in key names (`_barg`, `_degc`).

plant-formats 0.3 (its ADR 0003) gave the shared lists a place for what cheme's lists hold:
equipment dimensions, line segments, special items, utility-header ends, and `x-cheme` for cheme's
own fields.

Options: (a) port each of the 30 consumers to the pac models; (b) keep the consumers on cheme's
models and put one loader in front of them that reads whichever list a plant has; (c) keep cheme's
lists as the source for good. (b) is decided: the consumers change in one place, a plant changes
file by file, and (a) can follow consumer by consumer where the pac models serve better.

## Decision

1. **One loader.** `foundation/plant_lists.read_lists(texts, kinds, resolve)` turns list texts
   into cheme's models, whichever format each is in. It works on texts, so the plant on disk
   (`Workspace.parsed_lists`, `Workspace.read_lists`) and a git revision (`cheme serve`) read
   alike. `validate`, the checks, the piping-item cross-check, the electrolyser stack and the
   viewer's layout, estimate and datasheet endpoints read through it. Readers that only compose
   a list for line numbers or fingerprint its file keep reading the text; the entries' key is
   `entries_key(kind, text)` (`special_items` in the shared special-item list).
2. **The source, per kind, told by the file.** A list stays at its conventional path
   (`equipment/equipment-list.yaml`, `piping/line-list.yaml`, `control/instrument-list.yaml`,
   `piping/special-items.yaml`). Its `schema:` header says the format: `pac/equipment-list/…`,
   `pac/line-list/…`, `pac/instrument-list/…`, `pac/special-item-list/…` is the shared format,
   anything else cheme's. One file per kind is the one source; nothing names a new path, so
   finding ids, `accept:` ids, datasheet `source:` strings, report inputs and the layout model's
   sources stay as they are. A shared list needs no manifest: plant-formats checks a headed
   document alone (ADR 0080), and `plant.pac.yaml` declares the four lists under
   plant-formats' aliases once a plant has one.
3. **The mapping, both ways and exact,** lives in `integrations/shared_lists.py`:
   - keys: `TagName`, `LineNumber`, the instrument `tag`; every entry gets an `id` (`eq_…`,
     `ln_…`, `in_…`, `sp_…`); a line end or an item's `line` names an id, read back as the tag
     or line number; `BL`, `ATM`, `DRAIN`, `TANKER` are boundaries, other free text a utility
     header with its description;
   - units: a value in cheme's unit (`bar{g}`, `Cel`, `m`, `t`) is taken as written, another
     unit converted through plant-formats' UCUM (an absolute pressure minus 1.01325 bar, K, mm,
     kg);
   - cheme's one design temperature is `UpperLimitDesignTemperature`, below 0 °C
     `LowerLimitDesignTemperature` (a cryogenic item's minimum); read back: the upper, else the
     lower;
   - `fluid` is `service`, else `FluidCode`; dimensions as `outside diameter`, `height`,
     `length`, `width`, `dry weight`, `lift weight`, `head type`, `support type`,
     `orientation`, `source`, their `assumed` as the dimensions' provenance;
   - **`x-cheme`** holds every value that reading the shared fields back would give otherwise:
     fields without a shared place (`relief_case`, `from_area`, `variant`, `fingerprint`,
     `depth`, a `support: none`, a line end that is no listed item) and a `null` where reading
     back would add a value (a `fluid` from the `FluidCode`). It is applied last. So the way
     there and back gives cheme's model dump unchanged for every library plant;
   - `{ref}` values are resolved through the manifest's documents (`Workspace.read_lists`); one
     that does not resolve is a `cheme.shared-list-value` warning and its value is left out.
   A shared list plant-formats refuses is not mapped (`cheme.shared-list-unread`, info: the
   `pac.*` errors say why); one that maps to no valid cheme model is a
   `cheme.shared-list-unread` error.
4. **The migration turns round.** `cheme migrate --to plant-formats --write` rewrites each list
   in place in the shared format, comments carried (own-line comments above their key, a value's
   line comment on its new line), and declares the lists in `plant.pac.yaml`. It is all or
   nothing: a list that does not read as cheme's leaves every list as it is (a warning), and
   plant-formats' check of the migrated plant refuses the whole migration on the source line
   (a tag of a line and an item alike, as ADR 0080). A plant migrated by ADR 0080 moves forward:
   the derived copies in `pac/` (with their `# cheme-derived-from:` header) are removed and the
   manifest repointed. A second run has nothing to do; `cheme migrate` without `--to` leaves a
   shared list alone.
5. **Writers follow.** `cheme init` writes the three lists in the shared format.
   `cheme process stack --write` writes a stack's or tank's dimensions into a shared equipment
   list through the same mapping (the item's `dimensions` and `x-cheme`, the rest of the text as
   it is) and refuses an edit that would read back as more than those dimensions. `cheme schema
   <kind>` prints the shared schema in a plant whose list of that kind is shared. The
   `lists-sync` skill gives the field table; the skills that name list fields (`dexpi-xml`,
   `layout-yaml`, `structures-access`, `skid-design`, `unit-ops-fluid-flow-and-mixing`) point to
   it.

## Consequences

- Positive: one source per list kind in every migrated plant; no derived copy to drift. A plant
  not migrated reads exactly as before (the library acceptance below).
- Positive: consumers change in one place; a later ADR can move them to the pac models one by one.
- Positive: no path churn; accepted findings, datasheet sources and layout sources need no rewrite.
- Negative: a migrated list's text changes, so what fingerprints it sees the change: each HAZOP
  study that analysed a list reports `cheme.hazop-input-changed` until it is re-acknowledged, and
  findings' line numbers point into the new text.
- Negative: the model's `schema` is the file's header, so it is None for a shared list; no tool
  reads it.
- Negative: the viewer reads a list at a revision without resolving its `{ref}` values.
- Negative: `foundation` imports `integrations` lazily for a shared list (listed in
  `tests/test_boundaries.py`): the seam could move to `project` once the domains take their lists
  from it rather than from `Workspace`.
- Follow-ups: the design basis, datasheets, safety and layout files to their shared formats (as ADR
  0080 lists); one manifest; consumers on the pac models; hand-written shared lists with values
  the mapping reads with a finding (other units of length or mass in the cost and layout tools).

## Evidence

The process library at b0f2b792 (158 plants; 2053 equipment items, 1001 lines, 691
instruments, 102 special items). Per plant: the parsed lists, `validate`'s findings (without
line numbers and `cheme.hazop-input-changed`), the equipment estimate, the layout model's
document (6 plants with layout files) and the datasheet report.

- Not migrated, origin/main against this change: all 158 identical in every output.
- Migrated (`cheme migrate --to plant-formats --write`): 154 plants rewrite their lists (146
  three, 8 four), 3 have none, hydrogen-peroxide-1 is refused whole (a line and an item tagged
  A-201, refused by ADR 0080's migration too). Before against after: lists, estimate, layout and
  datasheets identical for all 158; validate identical for 155. aniline-1 and soda-ash-1 lose an
  info `cheme.decision-unknown` that took a decanter tag in a line end (D-101, D-601) for a
  decision (the end is an id now); co2-electrolysis-bpm-1 gains two `pac.*` warnings on its
  design basis (ADR 0080's part of the migration). No plant goes from no validate error to one.
- A second run: "Nothing to migrate" for the 157 that migrate.
- asu-1 as ADR 0080 left it (96a696ab): its three derived copies removed, the manifest
  repointed, every output identical, `cheme validate` exit 0 before and after.
