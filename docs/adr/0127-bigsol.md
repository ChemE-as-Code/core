# 0127. Retrieve measured solubilities from BigSolDB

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
`$XDG_CACHE_HOME/chemeascode` (default `~/.cache/chemeascode`). Verify SHA-256 on
every read. This keeps the CSV out of distributions and enables subsequent offline use.

Report the measured mole fraction x, the dataset's derived mol/L where available,
and kg/kg solvent calculated as x/(1−x) times the RDKit solute/solvent molar mass ratio.
Retain the original references.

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
