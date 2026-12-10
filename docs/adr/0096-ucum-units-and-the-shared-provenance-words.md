# 0096. cheme reads UCUM units and the shared provenance words

- **Status:** Proposed
- **Date:** 2026-12-09

## Context

ADR 0080 left a follow-up: the shared plant formats (ChemE-as-Code/plant-formats) write units
as UCUM codes (`bar{g}`, `Cel`, `m3{normal}/h`, `kJ/(kg.K)`, `s-1`) and a value's provenance as
`specified`, `given`, `assumed` or `calculated` (plant-formats ADR 0002, with `origin` refining
it). cheme-as-code reads its own spellings (`bar(g)`, `°C`, `Nm3/h`, `kJ/(kg*K)`, `1/s`) and
the words `given`, `assumed`, `calculated`. Until cheme reads both, the process YAML, the
datasheets and the control files cannot move to the shared notation in place: a file would have
to switch in one step, and every plant at once.

Units are read in two ways in cheme: as text compared with cheme's spellings
(`PRESSURE_UNITS`, `TEMPERATURE_UNITS`, `"°C"`), about 40 modules, and converted by
`foundation.units` (a fast path for the common units, Pint for the rest; `Nm3` with its normal
conditions; gauge to absolute only with an ambient pressure). Provenance is compared with
`"given"` at about 20 places and exported to DEXPI (`given` as SPECIFIED).

Options for the units:

1. Convert through plant-formats' unit grammar (`plant_formats.units`), lazily from
   `integrations/plant_formats.py`. It parses UCUM to a factor and a dimension vector. But it
   would be a second conversion path beside cheme's, with its own factors (last-digit
   differences against Pint), without cheme's semantics (it reads `m3{normal}` as `m3`, an
   annotation without meaning; cheme refuses normal to actual volume without the conditions), it
   cannot read cheme's own spellings, and the installed pin is v0.2.0, not the 0.4 notation.
   `foundation` may not import `integrations` (`tests/test_boundaries.py`), so the readers in
   the domains would each have to call the adapter.
2. Translate a UCUM code to the unit cheme already reads, at the edge, and keep cheme's one
   conversion path. Every unit then has one meaning and one number, whichever way it is
   written.

## Decision

cheme-as-code reads UCUM codes as the units it already reads (option 2), and the shared
provenance words in its own vocabulary. Nothing it writes changes.

- **Units.** `foundation.units.cheme_unit` turns a UCUM code into cheme's spelling: a pressure
  annotation `{g}`/`{a}` on any pressure unit into `(g)`/`(a)` (`bar{g}` → `bar(g)`,
  `[psi]{a}` → `psi(a)`), `Cel` into `°C`, `m3{normal}` into `Nm3`, and the bracketed codes
  `[psi]`, `mm[Hg]`, `[degF]`, `[degR]`, `[in_i]`, `[ft_i]`, `[mi_i]`, `[lb_av]`, `[gal_us]`,
  `[bbl_us]`, `[ppm]`, `[ppb]`, `[pH]` into the names Pint reads. The annotated codes
  plant-formats' legacy table writes for cheme's spellings are read back as those spellings:
  `%{mass}` as `wt%`, `%{mole}` as `mol%`, `%{volume}` as `vol%`, `{each}` as `ea`. Two more
  annotations, which that table does not have, are read the same way: `kg/kg{dry}` as
  `kg/kg dry`, `L{normal}` as `NL` (a normal litre, 1e-3 Nm3; `Nl` too). UCUM's power of ten
  `10*n` becomes the factor `1en` (Pint alone reads `10*6` as 60), after a product's `.`
  (`kg.10*3`, the `.` after a letter, `]`, `)` or a letter's exponent) the factor `*1en` (Pint
  would read `.10` as 0.10); a `.10` after a digit alone (`0.10`) stays a decimal. It acts only
  on a text with `{`, `[`, `Cel` or `10*`: every unit cheme reads today is returned unchanged.
  `to_kpa_abs`, `to_kelvin`, `pressure_kind` and `convert_units` call it first. UCUM's `.`
  products, digit exponents (`s-1`, `m/s2`, `kg.m-3`, `[in_i]2`), a leading quotient (`/h`),
  `wk` and `kt` (Pint's knot; the kilotonne `cheme migrate` writes) are rewritten for Pint
  (`_pint_spelling`) only when the conversion as written fails, so nothing that converts today
  takes another path (`kt` to `m/s` stays the knot). A positive digit exponent is read only on
  time, the kelvin and the lengths (`K2`, `um2`, `µm2`, `in2`), so `kg3` or `nm3` (a misspelt
  `Nm3`) stays refused. Pint gets `ppb`, which it lacks. A unit Pint cannot parse at all
  (`kmol/0`, a null byte) is a `UnitError` like any unknown unit, so a field or table refuses
  it.
- **Pressures.** Gauge and absolute stay apart: `bar{g}` is gauge and needs an ambient pressure
  to become absolute, as `bar(g)` does. `PRESSURE_UNITS` holds `psi`, `mbar`, `hPa`, `atm` and
  `mmHg` beside Pa, kPa, bar and MPa, each `(a)` and `(g)` (Pint's factors), so every annotated
  pressure the shared formats write is a plant pressure. The readers that took an unknown
  pressure unit as a factor of 1 (the evidence spans, the PFD stream table, the DEXPI export)
  refuse it instead: the cell stays empty, the value is not exported (a `notes` line says so);
  validate already reports such a unit.
- **Text lookups.** A reader that looks a unit up in its own table (adsorption, electrolysis
  duty, the furnace's specific energies) first finds the table's member that is the same unit
  (`foundation.units.known_unit`: the identity conversion, 0 to 0 and 1 to 1, never between
  dimensionless units, so `kg/kg` is not `mol/mol`); a `Literal` unit field is `unit_of(...)`
  (`foundation/schema_base.py`) with the same rule (`VapourPressure`'s units, `Boilup.unit`,
  the assay temperature unit, the measured series' gas flow and titration volume units). The
  electrochemistry reads its tables the same way: the measured series
  (`experiments/electrochemistry.py`), the cell (`process/electrochemical_cell.py`) and the
  stack and its skid (`equipment/electrolyser_stack.py`). `h-1` is `1/h`, `kJ/(kg.K)` is
  `kJ/(kg K)`, `A.m-2` is `A/m2`, `bar{a}` is `bar` where a table reads absolute bar,
  `mm[Hg]` is `mmHg`, `[degF]` is `°F`. An Antoine pressure in `mmHg` has the factor of
  `mmHg` everywhere else in cheme (Pint's, 0.1333223874 kPa, not 0.133322368: no library plant
  states its Antoine constants in mmHg).
- **On load.** The unit fields of the process YAML (`units:`, `Quantity.unit`, tear guesses,
  design specs), the datasheet `Quantity`, the control targets and amounts, and the evidence,
  electrochemistry, electrolysis-duty and separation values are `UnitText`
  (`foundation/schema_base.py`): the model holds cheme's spelling. Every consumer, the value
  fingerprints and the sheets' `source_sha256` therefore see the same text as for a file in
  cheme's spelling.
- **Provenance.** `Provenance` and `InputProvenance` (`foundation/schema_base.py`, built by
  `shared_provenance`) and the process schema's own copies (kept there because the generator
  fingerprint covers that module; the case provenance too) admit `specified` and read it as
  `given`: both are the design's own inputs, and cheme's logic, its exports (DEXPI SPECIFIED)
  and its fingerprints treat them alike. Plant as Code's `estimated` is read as `assumed` (its
  meaning, `origin: estimate`), and `cheme validate` reports each one in the plant's YAML as
  `cheme.provenance-estimated` (warning, with file and line; hint: `provenance: assumed,
  origin: estimate`). Where the value has an `origin` (process quantities and compositions,
  control targets, electrochemical measurements) and gives none, it gets `origin: estimate`.
  Maturity counts it as assumed. `cheme chemistry estimate` labels its values `assumed` with
  origin `estimate`, as a plant file writes them. The design basis already admits all four
  words (ADR 0080).
- **Not changed.** An LCA exchange keeps its own `ExchangeProvenance` with `estimated`, and
  `lca/` is not scanned for the warning; the LCA study's Monte Carlo defaults are keyed by the
  LCA words as written (`estimated` apart from `assumed`); the LCA and TEA units (inventory units `kg`, `kWh`,
  `Nm3`, `m3`, currencies) are compared as written and do not read UCUM; the spatial model's
  `air_changes_source` is written by the layout generator, not read from a plant file.
- **Writers.** Generators, `datasheets draft`, `datasheets fill`, `process propagate|simulate
  --fill` and every other writer keep writing cheme's spellings and `given`/`assumed`/
  `calculated`. A value a tool rewrites in a file that is already in UCUM gets cheme's spelling;
  both read alike. Writing UCUM into a file in the shared notation, and moving files to it,
  is the migration step that follows; this ADR changes no output of an existing plant.

## Consequences

- Positive: a process YAML, datasheet or control file can be moved to UCUM and `specified` value
  by value, with the same numbers; values copied from Plant as Code files load.
- Positive: one conversion path; the numbers of every existing spelling are unchanged
  (acceptance on the whole process library, below).
- Negative: the model holds cheme's spelling, so an error message or report names `bar(g)` for
  a file that says `bar{g}`, and `specified` shows as `given` (DEXPI exports both as SPECIFIED).
- Negative: the JSON schema of a `unit_of` field lists cheme's spellings only, so an editor
  flags `bar{a}` or `Cel` there although cheme reads them.
- Negative: `process/schema.py`, `pfd_sheet.py` and `build.py` changed, so the generator
  fingerprint changed: every committed BFD/PFD reports `cheme.generated-version` until it is
  rebuilt, as after any edit of those modules. The sheets' content does not change.
- Limitations, each refused, never misread: other prefixed normal volumes (`km3{normal}`,
  `mL{normal}`); other annotations (`{foo}`, `kg/kg{wet}`): UCUM would ignore them, cheme does
  not guess what they mean; `wt%` and `%{mass}` convert to nothing else, as `wt%` did. The
  adsorption table keeps its year of 8760 h (`a`): its per-year outputs count that year, and
  8766 h (UCUM's, Pint's) would change them. The LCA/TEA files stay in their own units. The
  writer switch is open (see above).

## Evidence

- `src/chemeascode/foundation/units.py` (`cheme_unit`, `_pint_spelling`),
  `src/chemeascode/foundation/schema_base.py` (`UnitText`, `shared_provenance`),
  `src/chemeascode/project/provenance_words.py` (`cheme.provenance-estimated`).
- `tests/test_ucum_units.py`, `tests/test_contract.py`.
- Acceptance: the process library at its origin/main, every plant, with core origin/main and
  with this change: `cheme validate`, `cheme fmt --check`, `cheme process streams`,
  `cheme assess estimate`, `cheme datasheets fill --dry-run`, `cheme layout report` and
  `cheme assess lca --check` give the same output for all 158 plants (`validate` differs only in
  the generator hash a `cheme.generated-version` / layout-model message prints). asu-1,
  lng-terminal-1 and ammonia-1 rewritten to UCUM (365 units) and `specified` (53 values) give the
  same streams, datasheet fill, estimate and layout report; what differs are the records of the
  edited files' bytes (`sha256:` in outline drawings, HAZOP inputs, derived `pac/` documents and
  the LCA dataset's input list), as after any edit of those files.
- The committed example BFD/PFD sheets were rebuilt: only their `generator_sha256` changed.
