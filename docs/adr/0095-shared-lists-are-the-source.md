# 0095. The shared lists are the source: one loader for every list reader

- **Status:** Accepted
- **Date:** 2026-12-10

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
   `piping/special-items.yaml`). Its top-level `schema:` key says the format (searched over the
   whole text, past any comment header): `pac/equipment-list/…`,
   `pac/line-list/…`, `pac/instrument-list/…`, `pac/special-item-list/…` is the shared format,
   anything else cheme's. One file per kind is the one source; nothing names a new path, so
   finding ids, `accept:` ids, datasheet `source:` strings, report inputs and the layout model's
   sources stay as they are. A shared list needs no manifest: plant-formats checks a headed
   document alone (ADR 0080), and `plant.pac.yaml` declares the four lists under
   plant-formats' aliases once a plant has one.
3. **The mapping, both ways and exact,** lives in `integrations/shared_lists.py`:
   - keys: `TagName`, `LineNumber`, the instrument `tag`; every entry gets an `id` (`eq_…`,
     `ln_…`, `in_…`, `sp_…`; a list already shared keeps its ids, and the others' line ends name
     them); a line end or an item's `line` names an id, read back as the tag or line number;
     `BL`, `B/L`, `battery limit` (any spelling), `ATM`, `DRAIN`, `TANKER` are boundaries; a
     listed tag followed by a nozzle (`P-101 N2`) is the tag's id; an unlisted tag, or its
     nozzle (`E-999 N1`), has no shared end and stays under `x-cheme`; other text, a word
     without a digit too (`CW`, `flare`), is a utility header with its description (one
     without a description reads `utility header`; amended below: the boundary by its words). A shared end names equipment, special items
     and lines (an instrument's id is reported), an item's `line` a line; an id that names
     nothing, at a line end or as an item's `line`, is reported and not read;
   - a quantity is written as its number as written when that is a plain decimal (`10.50`),
     else as its value (`010`, `0x1A`, `1:30`, `1_000` read alike by no two YAML readers);
   - identifiers that YAML 1.1 or YAML 1.2's core schema would read as a number, a boolean or
     null (`1e3`, `0o17`, `NO`) are quoted, so Plant as Code's readers read them as text;
   - identifiers are text, as cheme-as-code's model reads them (`number: 47121` is
     `LineNumber: '47121'`, `1.50` is `'1.5'`), quoted where YAML would read something else; a
     quantity written as text (`"3.5"`, PyYAML's `1e3`) is its number;
   - units: a value in cheme's unit (`bar{g}`, `Cel`, `m`, `t`) is taken as written, another
     unit converted through plant-formats' UCUM (an absolute pressure minus 1.01325 bar, K, mm,
     kg) to twelve significant digits (300 K is 26.85 °C);
   - cheme's one design temperature is `UpperLimitDesignTemperature`, below 0 °C
     `LowerLimitDesignTemperature` (a cryogenic item's minimum); read back: the upper, else a
     lower one below 0 °C (a lower one at or above 0 °C is no design maximum: it is not read,
     with `cheme.shared-list-value`);
   - `fluid` is `service`, else a hand-written `FluidCode`; the migration writes no
     `FluidCode` (cheme-as-code's line has none, and a number's prefix is no sure one);
     dimensions as `outside diameter`, `height`, `length`, `width`, `dry weight`, `lift weight`,
     `head type`, `support type`, `orientation`, `source`, their `assumed` as the dimensions'
     provenance (amended below: a volume's inside diameter stays under `x-cheme`);
   - **`x-cheme`** holds what the shared fields do not say, in cheme-as-code's field names:
     fields without a shared place (`relief_case`, `from_area`, `variant`, `fingerprint`,
     `depth`, a `support: none`, a line end that is no listed item) and cheme-as-code's own
     spelling of a value a shared field holds (`B/L` beside `from: battery_limit`, `P-101 N2`
     beside `to: eq_p101`). **The shared field wins:** an `x-cheme` value fills what no shared
     field gives, or applies where writing it as the migration does and reading it back gives
     what the shared field says (`B/L` and `battery_limit`); one that says something else (an
     edit of `from:` to `eq_r101`) is not read and is reported (`cheme.shared-list-value`). So
     an edit of any shared field is read, an `x-cheme` end stays read once its item is listed,
     and the way there and back gives cheme's model dump unchanged for every library plant.
     An `x-cheme` that is no mapping is reported and not read.
     `depth` has no shared dimension; it stays under `x-cheme`. An entry whose `x-cheme` values
     no longer make a valid item (its shared `dimensions` deleted, `support: none` left) is
     read as its shared fields say, with a warning on that item: the list stays read;
   - `{ref}` values are resolved through the manifest's documents (`Workspace.read_lists`); one
     that does not resolve is a `cheme.shared-list-value` warning and its value is left out
     (plant-formats 0.3 takes no `{ref}` in `dimensions`). A list plant-formats refuses still
     gives its ids to the others' line ends;
   Nothing a shared list gives is dropped silently: a value cheme-as-code has no place for (a
   lower design temperature beside the upper, a support type it lacks, a key it does not read,
   a boundary beside its description) is a `cheme.shared-list-unread` warning; an entry's
   `provenance` and `source`, plant-formats' own, are not read (cheme-as-code keeps its basis in
   the notes). A shared list plant-formats refuses (an unknown key, a `{ref}` where it takes
   none) is not mapped (`cheme.shared-list-unread`, info: the `pac.*` errors say why); one that
   maps to no valid cheme model is a `cheme.shared-list-unread` error.
4. **The migration turns round.** `cheme migrate --to plant-formats --write` rewrites each list
   in place in the shared format and declares the lists in `plant.pac.yaml`. Every comment
   lands once: own-line comments above their key (the file's header, the comments below
   `schema:`, those of a line's segments), a value's line comment on its new line, one no
   shared field takes on a line of its own (`# <key>: <comment>`, so a block-style segment's
   comments go above its one-line form); a comment on a key's line (a mapping's or list's,
   the entries' key, `schema:`, a block scalar's indicator, an alias's), after a value over
   several lines, above a nested mapping's first key or after its last (deeper than its key: an
   indentless list has no comment of its own after its last item), indented into an entry after
   a block scalar, on or after a `---` document start, or below the `schema:` of a list without
   entries is kept; no `#` inside a value is a comment (a block scalar's explicit indentation indicator
   honoured). A byte order mark is ignored on reading and not written back. A comment safety
   net counts the source's comments (outside quotes, block scalars and multi-line values)
   against the planned text and refuses, on the comment's line, one that would be lost or
   added: today a comment between a key and its value, on an item's dash, or inside a flow
   list over several lines. It counts comments, not their places: within an
   entry the shared fields' order decides where a comment lands (a `note:` comes before the
   `dimensions`, so their comments do too). It is all or nothing: a list that does not read as cheme's, or that lists a
   tag twice (plant-formats takes each tag once; cheme validate only warns), leaves every list
   as it is (a warning on the source line), and plant-formats' check of the migrated plant
   refuses the whole migration on the source line (a tag of a line and an item alike, as ADR
   0080). Before anything is written, the migration reads the planned shared lists back and
   refuses, on the source entry, any value that would read back otherwise: a gap in the
   mapping cannot write a plant silently. A plant migrated by ADR 0080 moves forward: the derived copies in `pac/` (with their
   `# cheme-derived-from:` header) are removed and the manifest repointed. A copy whose recorded
   source has not changed is compared, as a whole document (its own keys, nested values, ids,
   its comments in their order, a key given twice), with what ADR 0080's derivation writes from the list now
   (`pac_migration/adr0080.py`, that derivation kept for this only; the format version aside);
   any difference is a hand edit, which keeps the copy and refuses the migration on it. A copy whose source changed since is removed with a warning. The plan says what else the new text affects (`cheme.migrate-note`):
   check commands and plant scripts that read a list as text or name cheme-as-code's list
   fields, and the generated files that record a list's fingerprint (the LCA dataset, manifest
   and scenarios, the layout model, the maturity report), with the command that writes each
   again. A second run has nothing to do; `cheme migrate` without `--to` leaves a shared list
   alone.
5. **Writers follow.** `cheme init` writes the three lists in the shared format, without a
   manifest: plant-formats checks each headed list alone, and `cheme migrate --to
   plant-formats` writes `plant.pac.yaml` once the plant has its other shared documents.
   `cheme process stack --write` writes a stack's or tank's dimensions into a shared equipment
   list through the same mapping (the item's `dimensions` and `x-cheme`, the rest of the text as
   it is) and refuses an edit that would read back as more than those dimensions. `cheme schema
   <kind>` prints the shared schema in a plant whose list of that kind is shared; the viewer's
   `/api/yaml` gives such a list its shared schema and the key of its entries (`entries:
   special_items`), so it shows as a table. The `lists-sync` skill gives the field table and
   examples as the migration writes them; the skills that name list fields (`dexpi-xml`,
   `layout-yaml`, `structures-access`, `skid-design`, `unit-ops-fluid-flow-and-mixing`) point to
   it.

## Consequences

- Positive: one source per list kind in every migrated plant; no derived copy to drift. A plant
  not migrated reads exactly as before (the library acceptance below).
- Positive: consumers change in one place; a later ADR can move them to the pac models one by one.
- Positive: no path churn; accepted findings, datasheet sources and layout sources need no rewrite.
- Negative: a migrated list's text changes, so what fingerprints it sees the change: each HAZOP
  study that analysed a list reports `cheme.hazop-input-changed` until it is re-acknowledged; the
  LCA dataset (153 library plants), the layout model and the maturity report are stale until
  their commands run again (the plan names them); findings' line numbers point into the new text.
- Negative: check commands and plant scripts that read a list as text (a `grep` for
  `tag: AIA-3103,`, a script that loads `design_pressure_barg`) see the shared spelling; the
  migration names them, it does not rewrite them.
- Negative: the model's `schema` is the file's header, so it is None for a shared list; no tool
  reads it.
- Negative: the viewer reads a list at a revision without resolving its `{ref}` values.
- Negative: `foundation` imports `integrations`, against the layer rules, lazily and only for a
  shared list: `foundation.plant_lists` imports `integrations.plant_formats` (the check) and
  `integrations.shared_lists` (the mapping), `foundation.workspace` imports
  `integrations.plant_formats` (the `{ref}` resolver). They are listed with their reasons in
  `tests/test_boundaries.py`'s `EXCEPTIONS`, which fail once they are no longer needed. The seam
  could move to `project` once the domains take their lists from it rather than from
  `Workspace`; until then `Workspace.parsed_lists`, which the domains call, is where it has to
  be.
- Follow-ups: the design basis, datasheets, safety and layout files to their shared formats (as ADR
  0080 lists); one manifest; consumers on the pac models; hand-written shared lists with values
  the mapping reads with a finding (other units of length or mass in the cost and layout tools).

## Evidence

The process library at b0f2b792 (158 plants; 2053 equipment items, 1001 lines, 691
instruments, 102 special items). Per plant: the parsed lists, `validate`'s findings (without
line numbers and `cheme.hazop-input-changed`), the equipment estimate, the layout model's
document (6 plants with layout files) and the datasheet report.

- Not migrated, origin/main (d978acc4) against this change: all 158 identical in every output.
- The migration reads its plan back (values and comments) before writing: neither check
  refuses a plant of the library.
- Migrated (`cheme migrate --to plant-formats --write`): 154 plants rewrite their lists (146
  three, 8 four), 3 have none, hydrogen-peroxide-1 is refused whole (a line and an item tagged
  A-201, refused by ADR 0080's migration too). Before against after: lists, estimate, layout and
  datasheets identical for all 158; validate identical for 155. aniline-1 and soda-ash-1 lose an
  info `cheme.decision-unknown` that took a decanter tag in a line end (D-101, D-601) for a
  decision (the end is an id now); co2-electrolysis-bpm-1 gains two `pac.*` warnings on its
  design basis (ADR 0080's part of the migration). No plant goes from no validate error to one.
- Comments: all 1824 comment lines of the 473 list files land exactly once in the shared text,
  none from inside a quoted value.
- The plan names 167 generated files whose recorded fingerprint goes stale (the LCA datasets of
  153 plants among them) and 22 check commands or plant scripts that read a list as text.
- A second run: "Nothing to migrate" for the 157 that migrate.
- asu-1 as ADR 0080 left it (96a696ab): its three derived copies compared and removed, the
  manifest repointed, every output identical, `cheme validate` exit 0 before and after.

## Amendment (2026-12-10): a described line end's boundary by its words

Decision 3 made every described line end a `utility_header`, so battery-limit feeds, product
rundowns, carrier manifolds and vents to the atmosphere were written as utility headers (184
ends in the process library, 26 in lng-terminal-1). And the reader reported a described
`battery_limit` (`{boundary, description}` beside a boundary other than `utility_header`) as
unread, so a plant could not correct one.

- A described end (text that is no boundary word, id or tag) gets the boundary its words name,
  from a small table (`shared_lists.END_WORDS`), matched as whole words in any case, in this
  order: `atmosphere` (atmosphere, atm, silencer), `drain` (drain, sewer, OWS, CDS, oily water),
  `road_tanker` (tanker, truck), `utility_header` (cooling water, steam, condensate, nitrogen,
  instrument and plant air, fuel gas, flare, fire water, demineralised water and their
  abbreviations, header, users); anything else is the `battery_limit`. Where a line ends comes
  before what it carries: a steam silencer is the atmosphere, a condensate drain a drain.
- A described end of any of the five boundaries reads as its description, without a finding:
  cheme-as-code keeps the text, and its migration derives the boundary from it again. A
  boundary outside the five stays unread (plant-formats refuses it before).
- The way back is unchanged and exact: the description is cheme-as-code's end text as written.

## Amendment (2026-12-10): a diameter's face, a quantity's basis and a unit not read

A design review of co2-electrolysis-bpm-1 (2026-12-10-design-r6#1 to #3) read the migrated
documents as a reader of the shared formats reads them, without cheme-as-code's round trip.

- **A diameter's face.** cheme-as-code's `dimensions.diameter` is the outside shell diameter
  (the equipment schema; the datasheets and the layout read it so), except for a tank
  `cheme process stack` sizes: that is the diameter of a flat-ended cylinder that holds the
  volume over its whole height, the wall not added, so an inside one (T-101: 1470 L at D 1.077 m
  and H 1.615 m). Decision 3 wrote every diameter as the shared `outside diameter`. Now a
  diameter whose dimensions' `source` starts with `cheme process stack`
  (`shared_lists.VOLUME_SIZED`, kept equal to the stack's mark by a test, since `integrations`
  may not import the domain) is not written there: the shared equipment list
  (`pac/equipment-list/0.2`) has no inside diameter, so it stays under `x-cheme` with
  `diameter_face: inside` (`x-cheme: {dimensions: {diameter: 1.077, diameter_face: inside,
  ...}}`). The reader takes the diameter as cheme-as-code's `diameter`, its face told by its
  source as before, and reports a face other than `inside` or `outside`
  (`cheme.shared-list-value`). `cheme process stack --write` writes a shared list through the
  same mapping. A list migrated before, with the volume's diameter as `outside diameter`,
  reads as it did; a second `cheme migrate` leaves a shared list alone, so such an entry is
  corrected by writing its dimensions again (`cheme process stack --write` once they change, or
  by hand). Once plant-formats has an inside diameter on the list, the migration
  writes it there.
- **A quantity's basis in the design basis** (ADR 0080 decision 5's in-place rewrite): a shared
  quantity has no `basis` and takes no tool data, so `purity: {value: 0.99, unit: mol/mol,
  basis: dry}` failed plant-formats' check (`pac.field-unknown`) and a shared reader read the
  purity without its basis. The migration writes the basis as the quantity's `scope` (`dry
  basis`, a field a shared reader reads) and keeps it for cheme-as-code under the enclosing
  mapping's `x-cheme` (`x-cheme: {purity: {basis: dry}}`, on its own line after the quantity's,
  or before a flow mapping's closing brace). The design basis reader (`DesignBasis`) applies a
  mapping's `x-cheme` to its quantities again; a field the quantity states already is not
  overwritten. cheme-as-code's read differs from before only by the `scope`. A basis that is no
  text, beside a `scope`, or in a mapping with an `x-cheme` already, is left with a
  `cheme.migrate-unconverted` warning. The migration refuses a rewrite whose read loses a basis.
- **A unit plant-formats does not read** (`sccm/cm2`): the value stays as given, and the
  migration now says so (`cheme.migrate-unconverted`, warning; for a standard volume, that its
  reference state has no place in the shared notation). A converted value beside it, with its
  reference state, is the owner's decision; no number is changed.

Evidence: the process library at 92beda5d (174 plants, 171 with a shared equipment list),
main against this change: every list and every design basis reads identically, with the
same findings. `cheme migrate --to plant-formats` plans a change for co2-electrolysis-bpm-1
alone (its design basis: the purity's basis as above, and the `sccm/cm2` warning); the mapping
writes three entries otherwise, T-101, T-201 and T-202 of the same plant, whose diameters
move from `outside diameter` to `x-cheme` and read back identically.
