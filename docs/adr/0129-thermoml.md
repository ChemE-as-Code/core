# 0129. Read measured properties from ThermoML

- **Status:** Accepted
- **Date:** 2027-01-01

## Context

Hand transcription loses uncertainty and can confuse XML identifiers with array positions.
The five locations in water_methanol_references.yaml use zero-based positions 2, 0, 0, 6, 2.
Their XML numbers are 3, 1, 1, 7, 3 respectively. The bubble temperature benchmark omits 12 pure-component
endpoints from set 7. Costa uses XML number 27.

## Decision

`cheme chemistry thermoml FILE|DOI` lists PureOrMixtureData sets.
`--set N` selects the literal XML number before extraction. `--json` includes the report,
binary VLE and LLE tie lines. `--write-references F` creates a YAML mapping keyed by set,
with citation, DOI, URL, location, columns and values. Sources follow column order and
uncertainties follow the value matrix. Null denotes a missing observation.

The standard-library reader in `integrations.thermoml` resolves XML variable and property
numbers within each set and repeats constraints across rows. Each measurement identifies
its DOI, set, field kind and number, label, phase, component and units. Absolute uncertainty
values retain their XML type and scale with the measurement. SI conversion covers the
benchmark units including kPa and kJ/mol. Unrecognised units remain as labelled.
Split VLE sets require a unique match on the binary pair, component, liquid fraction and
fixed pressure or temperature. Liquid compositions include only measured fractions.
The reader does not join binary LLE measurements split across two data sets into tie lines.
Sets 11 and 12 of `je900337a` are one such pair.

## Consequences

DOI reads use HttpClient and save a validated report in the user cache until removed.
Local files work offline. No archive ships with core. This reader does not fit parameters,
infer missing components or interpret reaction data.

The [NIST data record](https://data.nist.gov/pdr/lps/ark%3A/88434/mds2-2422/pdr%3Av/1.0.3)
describes the data as public. NIST/TRC extracted them from articles. The publishers,
editors and NIST/TRC give no guarantee of accuracy or suitability and accept no liability
for use or misuse. Users must independently verify each application with other sources.
See the [NIST licence](https://www.nist.gov/open/license). Cite the original article and the
[ThermoML Archive](https://doi.org/10.18434/mds2-2422) (doi:10.18434/mds2-2422) as requested
by NIST. Check the paper before adopting a benchmark.

## Evidence

- Issue #646, `tests/test_thermoml.py` and the property-retrieval skill.
