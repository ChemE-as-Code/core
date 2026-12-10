# 0094. Converting a sheet's notation changes no result: one stem, and `pid yaml export --replace`

- **Status:** Proposed
- **Date:** 2026-12-09

## Context

ADR 0080 let a P&ID live in pyDEXPI's YAML notation (`pid/P-01.dexpi.yaml` with its drawing file).
Converting the four sheets of the library's asu-1 then changed its layout model in about 31,000
lines, and `cheme layout build` failed (`cheme.layout-pipe-disconnected`), with about 60 new
layout warnings (#484). Two things caused it:

- **The key a sheet stands for was built from its file name.** The router keys segments and
  junctions by the sheet's stem plus the DEXPI id (`P-02/Line_AIR1004_S1`), and it took the stem
  by removing `.xml`. For `P-02.dexpi.yaml` the key became `P-02.dexpi.yaml/...`, so no pinned
  route of `piping/routing.yaml` matched and every pipe was routed afresh. The default sheet id
  of an unlisted sheet, the sheet-query matching, the title-block findings and the junction
  wording took `Path.stem` the same way (`P-01.dexpi`).
- **The plant names the sheet's file in several places,** and ADR 0080's conversion left all of
  them to a person: the sheet's `file:` in `plant.yaml`, the ids of accepted findings in
  `checks/checks.yaml` (often patterns, `pid/P-20[36].xml#line-crossing:...`), the `source:` of
  datasheet values, a HAZOP study's analysed inputs, and what commands generate from the sheets.

## Decision

1. **One stem for a sheet in either notation.** `dexpi_io.sheet_stem` gives `P-01` for
   `pid/P-01.xml` and `pid/P-01.dexpi.yaml`. Every key, finding and default sheet id built from a
   sheet's file uses it. Converting a sheet's notation changes no key, so the layout model is
   the same apart from the file names and fingerprints it records.
2. **`cheme pid yaml export --replace SHEET...`** makes the YAML the sheet, all of it or nothing
   (`Migration.write`, which now also removes files and takes the removals back on failure):
   - it writes the two YAML files after pyDEXPI's round-trip check;
   - it rewrites what tools read by the file name: `plant.yaml`'s `file:` (refusing everything
     when an entry is written so that it cannot be rewritten), the `accept:` ids in
     `checks/checks.yaml` and the sheets its gates name. An id whose file part is a pattern is
     rewritten when every file it matches is converted (a finding can be on any file, so
     `*.xml#...` is tested against `process/PFD.xml` too); one that matches converted and other
     files is reported, to be split by hand. A gate `command:` naming the sheet reads the YAML
     and is reported, to be checked; one reading sheets by a pattern, or running a plant script
     that names them (`cheme run scripts/regen.py`), is reported as a gate that will fail. A `kind: files`
     glob ending in `.xml` needs no change: it is met by the sheet in YAML;
   - it rewrites a HAZOP study's analysed input to the YAML sheet and keeps the XML's revision,
     so `validate` reports the input changed until the team reassessed it and stamped the study;
   - it removes the XML.

   Examples in YAML comments stay as written. It refuses a file that is not an XML sheet of the
   plant, one that does not load, and a generated sheet (`generator:`), whose generator writes
   XML (`cheme.pid-yaml-refused`).
3. **What it does not rewrite, it reports** (`cheme.pid-yaml-reference`):
   - a HAZOP study naming the sheet, as a warning: the model is the same, but a study is
     reassessed by a person and stamped again (`cheme safety hazop stamp`);
   - what a command regenerates from the sheets: the layout model (`cheme layout build`), the
     lifting study (`cheme layout lifting --write`) and what cites the layout model's output;
   - the datasheets citing the sheet as a value's `source:`, once for all of them. A citation
     records where a value came from, and rewriting it would make the datasheet's drawing stale
     (`cheme.datasheet-drawing-stale`);
   - scripts and texts that name the file: the authoring API edits XML only (ADR 0080).

   Review records and runs are history and are left alone. ADR 0080 already lets a review scope
   that names `X.xml` stand for `X.dexpi.yaml`.
4. **A sheet in YAML is its model and its drawing file.** The drawing places the nozzles the
   layout model is built from, so whatever records a sheet as an input records both
   (`provenance.sheet_inputs`): the layout model's sources, the datasheet report's, and the
   analysed inputs `cheme safety hazop stamp` records. A comparison with a commit (a review's
   scope, a change-impact basis, a HAZOP input recorded by commit) covers the drawing of a model
   it is given. The lifting study records the layout model, which records both. A sheet that
   `plant.yaml` lists in both notations is an error (`cheme.sheet-notation-twice`): the two
   would share every key.

## Consequences

- Positive: a plant converts its sheets in one command, and its layout, validate findings and
  layout report stay as they were. The acceptance run on the six library plants with a layout
  model is in the PR.
- Negative: the router's source is part of the layout generator's fingerprint, so every
  committed layout model reports `cheme.layout-model-version` until it is rebuilt.
- ADR 0080's follow-up "a `cheme pid yaml export --replace`" is done. Its other XML-only tools
  stay as they are. `cheme diff` compares XML only: across a conversion it says the sheet now is
  YAML and is not compared; comparing a sheet across notations is a follow-up.
- A review `basis:` or HAZOP input recorded as a `sha256:` of the model alone, before this, does
  not see a change to the drawing; `cheme safety hazop stamp` adds the drawing.
