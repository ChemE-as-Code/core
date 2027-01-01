# 0128. Retrieve measured solubilities from BigSolDB

- **Status:** Proposed
- **Date:** 2027-01-01

## Context

Solvent screening and crystalliser design need measurements with traceable references.
BigSolDB records a single solvent per measurement. ADR 0091 requires two composition
columns for a mixture table.

## Decision

With the chemistry extra installed, run `cheme chemistry solubility aspirin --json`
to compare solvents. Supply a release name, CAS, exact SMILES or InChIKey.
The first lookup downloads [Krasnov et al., BigSolDB 2.0](https://doi.org/10.5281/zenodo.15094979)
([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/),
[dataset paper](https://doi.org/10.1038/s41597-025-05559-8)) into
the platform cache returned by `user_cache_dir()` (override with `CHEME_CACHE_DIR`). Verify SHA-256 on
every read. This keeps the CSV out of distributions and enables subsequent offline use.

Keep the checksum-pinned 2.0 CSV for reproducible conversions. During review Zenodo
returned HTTP 500 for the [2.2 release](https://doi.org/10.5281/zenodo.22648301)
CSV and file metadata, so we could not verify its bytes or test the new schema.
The 125,752 points, 1,627 solutes and 221 solvents describe 2.2. The 2.0 pin lacks
that coverage and reports `solid_form_label` as unknown. Before upgrading, verify
the new SHA-256 and separate solid forms within each source when building curves.

Report the measured mole fraction x, the dataset's derived mol/L of solvent where available,
and kg/kg solvent calculated as x/(1−x) times the RDKit solute/solvent molar mass ratio.
Retain the original references. A missing solvent structure leaves kg/kg unavailable
and excludes that solvent from table generation. Select one source per column before
intersecting temperatures, even when the sources have disjoint temperature ranges.
List candidates on ambiguity and accept `--source` and `--antisolvent-source` independently.

## Consequences

Use `--solvent ethanol --table` for pure-solvent points. Add `--antisolvent NAME`
to generate a table with fractions zero and one at shared measured temperatures only.
Replace NAME in the output with the plant component id. Conflicting replicates require
manual review. Interior mixture values depend on the crystalliser interpolation model.
Verify that model and the solid form against experimental evidence before design use.
No extrapolation or prediction fills missing measurements.

## Evidence

Issue #648, `integrations/bigsol.py`, `domains/chemistry/solubility.py` and
`tests/test_bigsol.py`.
