# 0080. The shared plant formats: plant-formats' checks first, a migration, and P&IDs in pyDEXPI's YAML notation

- **Status:** Accepted
- **Date:** 2026-12-06

## Context

ChemE-as-Code and Plant as Code agreed one shared data model for plant repositories
(ChemE-as-Code/plant-formats, ADR 0001 there): formats `pac/<name>/<major.minor>`, quantities as
`{value, unit, provenance, status, ...}` with UCUM units and explicit gauge/absolute pressures,
compositions keyed by component ids, references `{ref: "<alias>#<path>"}` declared in a plant
manifest (`pac/plant`), findings `file:line: level rule [ids]: message -- hint`, and P&IDs in
pyDEXPI's compact YAML notation (`<stem>.dexpi.yaml` with `<stem>.drawing.dexpi.yaml`), which
pyDEXPI owns. plant-formats ships the pydantic models, the validator and a worked example (the
library's ASU-1 rewritten by hand, `examples/asu-1`).

cheme-as-code reads its own formats everywhere: `plant.yaml` (sheets, stages, gates), the lists
(64 call sites read them), `process/*.yaml` (the generators and simulators fingerprint them),
DEXPI XML through `domains/piping/dexpi_io.py` and, for the text tools, lxml. A rewrite of all of
that onto the shared formats at once would touch every domain and every plant repository, and
the shared formats are still 0.x. When this was decided neither plant-formats nor the pyDEXPI
notation was released on PyPI; pyDEXPI 2.2.0 (2026-12-09) ships the notation.

Options considered: (a) a big-bang move of cheme-as-code's types onto plant-formats' types;
(b) shared documents as exports only, never checked by cheme; (c) an adapter layer: plant-formats
validates what is in the shared formats, cheme-as-code keeps reading its own files, a migration
moves what can move without breaking cheme-as-code and derives the rest, and the read paths of
P&IDs accept the YAML notation. (c) is decided.

## Decision

1. **Dependencies.** `plant-formats` and `pydexpi[yaml]` are base dependencies. pyDEXPI is
   pinned exactly to 2.2.0 from PyPI, the first release with the YAML notation (ADR 0004).
   plant-formats is installed from its git repository at tag `v0.2.0`, a temporary pin until it
   is released on PyPI. The version in pyDEXPI's `Generated with pyDEXPI` comment is no part of a
   sheet: `fmt`, `regen`, the frame check and the drift check compare without that version (the
   comment itself still counts), so the upgrade from 2.1.0 rewrites no sheet of the library. `plant_formats` is imported only in `integrations/plant_formats.py`, inside
   functions (`tests/test_boundaries.py`: `LIBRARIES`, `LAZY_ONLY`, `OPTIONAL`); a plant without
   shared-format files never loads it.
2. **Shared checks first.** `cheme validate` (`project.validate.validate_workspace`) first runs
   plant-formats on the plant's shared manifest and on every YAML file with a `schema: pac/...`
   header the manifest does not declare (`project/shared_formats.py`), then cheme-as-code's own
   rules. plant-formats' findings become cheme findings unchanged: rule id (`pac.unit-legacy`,
   `pac.ref-unresolved`, ...), level, message, ids and hint; the file relative to the root; the
   data path as the finding's key, so its id `<file>#pac.<rule>:<path>` survives edits and can
   be accepted in `checks/checks.yaml` like any other.
3. **The manifest lives beside `plant.yaml`.** The strict `pac/plant/0.1` refuses
   cheme-as-code's fields (sheets, stages, requires, ...), so the shared manifest of a
   cheme-as-code plant is `plant.pac.yaml` at the root. A `plant.yaml` that is itself `pac/plant`
   (a plant written only in the shared formats) is validated by plant-formats alone
   (`cheme.pac-only-plant`, info). One file for both is a follow-up in plant-formats (a tool
   section in the manifest).
4. **Adapter, not replacement, of the types.** cheme's `Finding` stays; plant-formats' findings
   are converted. The unit grammar, the legacy-spelling table and the document models are
   plant-formats' and are called through the integration (`legacy_unit`, `unit_problem`,
   `document_findings`), not copied. cheme-as-code's `foundation.units`, its provenance words
   (`given`, `assumed`, `calculated` are the shared words; `specified` is added where the shared
   notation is written) and its references stay for now.
5. **`cheme migrate --to plant-formats [PLANT] [--write]`** (`project/pac_migration/`) moves a
   plant as far as it can without breaking cheme-as-code; a dry run (the default) prints the
   plan, the findings and a unified diff:
   - in place, as text edits that keep comments, order and spacing: `process/design-basis.yaml`
     (read free-form by cheme-as-code): units out of key names into quantities
     (`pressure_barg: 30` -> `pressure: {value: 30, unit: "bar{g}"}`; the whole unit of the name,
     `density_kg_per_m3` -> `kg/m3`, only when plant-formats reads it as UCUM, else left and
     reported; a name that would lose its quantity keeps it, `supply_degc` ->
     `supply_temperature`), legacy spellings to UCUM,
     a formula-keyed composition to a `Composition` keyed by component ids, and provenance from
     the file's own markers (a design basis defaults to `specified`, one top-level
     `provenance:`; the design basis schema gains that optional field). Every number is copied
     as written; a rewrite that would change any number, or that cheme-as-code's schema does not
     read back, is refused;
   - derived documents in `pac/` (cheme-as-code keeps reading its sources):
     `pac/components` (materials), `pac/simulation-basis` (profile `pac-process`, from the
     simulation file and the flowsheet's cases and `units:`), `pac/equipment-list`,
     `pac/line-list`, `pac/instrument-list` (the three lists: replaced by ADR 0095, which
     rewrites the lists in place as the source and removes these copies). Each records its
     sources with their fingerprints
     (`# cheme-derived-from: <path> sha256:...`); `cheme validate` reports
     `cheme.pac-derived-outdated` once a source changed. Each is validated by plant-formats
     before it is written and is not written if it has an error (`cheme.migrate-invalid`);
   - `plant.pac.yaml` declaring them, the YAML P&IDs, and their order;
   - `--write` writes all of it or nothing: one refused document (an error) and no file is
     written; the files are staged beside their targets and renamed, a failure (a read-only
     directory) takes back what was renamed. Before that, plant-formats checks the plant as the
     migration would leave it (the planned files and what the manifest declares, in a scratch
     copy): what newly fails across documents (a line and an item with one tag; an error the
     plant has as it is refuses nothing) is refused on the source it comes from. Files keep
     their modes, and a symlink in the repository is written through. After writing, the recorded fingerprints that went stale (HAZOP
     studies, reviews) are named: a human reassesses them. Data of a source the shared format cannot hold (two components with one CAS
     number, a step both excluded and specified) is left out of the document and reported on the
     source file's line (`cheme.migrate-unconverted`), so the document is still written;
   - what it cannot convert safely is left as it is and reported: `cheme.migrate-unconverted`
     (a number without a unit in its key, two keys that would become one, an equipment design
     temperature below 0 C whose limit the field does not state, a line end that is no listed
     item), `cheme.migrate-dropped` (a field with no shared place), `cheme.migrate-provenance`
     (provenance written conservatively as `assumed` for a whole entry whose text says ASSUMED,
     or a value without one), `cheme.migrate-note` (legacy unit spellings in files cheme-as-code
     still reads in its own notation, P&IDs still in XML).
6. **P&IDs in pyDEXPI's YAML notation.** pyDEXPI owns the notation; core never writes its own
   mapping. `domains/piping/dexpi_io.py` gains the YAML seam (`load_yaml`, `load_file` choosing
   by file name, `export_yaml`, `import_yaml`, `yaml_id_lines`; `test_boundaries.py` lists the
   YAML loader functions as callable from there only). A sheet's notation is its file name
   (`*.dexpi.yaml`), not a `format:` key; `Workspace.pid_files` also finds `pid/*.dexpi.yaml`.
   - `cheme pid yaml export SHEET...` and `cheme pid yaml import MODEL` are thin wrappers over
     `pydexpi.loaders.yaml_notation` (ids minted once by pyDEXPI) that check the round trip with
     pyDEXPI's `id_diff`; import writes cheme fmt's canonical XML. They leave `plant.yaml` alone.
   - A drawing file is read only from inside the plant's repository (a symlink out is
     refused, by every reader); plant-formats is never handed a file from outside it.
   - Read paths accept YAML: `validate` (pyDEXPI's strict reader, then the same layers as an XML
     sheet on the DEXPI XML pyDEXPI writes of the model, every finding moved to the line of its
     object in the YAML file; `cheme.yaml-sheet` info), `render` and the drawing overlay, the
     viewer (`/api/pid.svg`, sheet lists, drawn tags and nozzles; the drawing file read from the
     same revision), `sheet_query`, the layout model's sheets, the datasheets' nozzles, the tag
     references in texts. A review scope naming `X.xml` is satisfied by `X.dexpi.yaml`.
   - XML-only tools refuse a YAML sheet with a message naming the notation, or skip it:
     `cheme fmt` and `cheme diff` (skipped when no paths are given), `/api/diff`, `show`,
     `copy`, `move`, `rename`, `set`, `fragment` and the authoring API (`Sheet.load`).
   pyDEXPI's editor, patches and MCP server stay unused (AGENTS.md).

## Consequences

- Positive: a plant can adopt the shared formats file by file while every cheme command keeps
  working; `cheme validate` and `plant-formats validate` report the same shared findings; the
  library's ASU-1 validates clean in both after `cheme migrate --to plant-formats --write` and
  `cheme pid yaml export`, with the same cheme findings as before.
- Positive: nothing changes for a plant without shared-format files (plant-formats is not
  imported; the existing `cheme migrate` behaviour is the default of `--to`).
- Negative: the lists, components and simulation basis exist twice until cheme-as-code reads the
  shared documents; the fingerprint check makes the drift visible, it does not prevent it.
- Negative: renaming a P&ID to YAML changes the fingerprints the HAZOP studies and reviews hold
  (`cheme.hazop-input-changed`) and the ids of accepted findings (`pid/P-01.xml#...` becomes
  `pid/P-01.dexpi.yaml#...` in `checks/checks.yaml`); a migration must update the `accept:` ids,
  and the studies need a human reassessment before `cheme safety hazop stamp`.
- Negative: findings on drawing objects of a YAML sheet name the line of the object in the model
  file (or none) rather than the drawing file.
- Negative: the layout model reads YAML sheets through `dexpi_io.load_file`, a change in the
  layout generator's code (`GENERATOR_MODULES`): a plant whose layout model was built before
  reports `cheme.layout-model-version` until it is rebuilt.
- Known limitations and follow-ups:
  - make the derived documents the sources: the list loaders (`Workspace.parsed_lists`,
    `LIST_SCHEMAS` and the raw readers in layout, estimate, LCA, TEA, datasheets), the
    materials and the simulation input read `pac/...` through adapters, then the cheme copies go
    (the lists: done by ADR 0095, one loader in front of cheme-as-code's list models);
  - `foundation.units` reads UCUM (`bar{g}`, `Cel`, `m3{normal}/h`) so that the process YAML,
    the datasheets and the control files can move to UCUM in place (the migration reports their
    legacy spellings today); cheme's provenance gains `specified`;
  - the design basis to `pac/design-basis` (DEXPI/CFIHOS names: a decision per value), the
    datasheets to `pac/datasheet`, cause and effect, HAZOP, relief cases, hazardous areas,
    layout and the review records to their shared formats; `tagging.yaml` from DESIGN.md's tag
    decision; references `{ref}` instead of copies (a list's `pid:` once the P&ID is YAML);
  - one manifest: plant-formats to allow a tool section (or `x-` keys) in `pac/plant`, then
    `plant.yaml` carries both;
  - move the DEXPI seam to `integrations/pydexpi.py` and let the BFD/PFD generator use it (it
    changes the generator fingerprint and rebuilds the examples);
  - XML-only tools not ported to YAML: `cheme fmt` (pyDEXPI writes one form), `show`, `copy`,
    `move`, `rename`, `set`, `fragment`, the authoring API, `cheme diff`/`/api/diff` (they map
    changes to XML elements, `diffview`), the git textconv driver (`diff=dexpi`, YAML is
    readable without it), the `generator:` sheets (scripts edit XML), the BFD/PFD sheets and
    their C14N provenance, the `dexpi-xml`, `pid-edit` and `pid-draft` skills and the snippets;
  - finding lines on drawing objects in the drawing file; a `cheme pid yaml export --replace`
    that also points `plant.yaml` at the YAML, rewrites the `accept:` ids and removes the XML;
  - release plant-formats on PyPI and pin the release instead of git (pyDEXPI is pinned to its
    2.2.0 release).

## Evidence

- Commits on `feature/plant-formats` (local branch).
- `src/chemeascode/integrations/plant_formats.py`, `src/chemeascode/project/shared_formats.py`,
  `src/chemeascode/project/pac_migration/`, `src/chemeascode/domains/piping/dexpi_io.py`,
  `src/chemeascode/domains/piping/yaml_sheets.py`, `src/chemeascode/interfaces/cli/pid.py`,
  `tests/test_plant_formats.py`, `tests/test_boundaries.py`.
