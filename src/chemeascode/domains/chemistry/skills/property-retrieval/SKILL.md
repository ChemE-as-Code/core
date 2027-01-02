---
name: property-retrieval
description: Look up pure-component properties (identifiers, thermochemistry, vapour pressure, Antoine parameters, critical data, hazard data) from PubChem, the NIST WebBook, OSHA and thermo, or binary properties (activity coefficients, relative volatility, boiling-point difference), with the source of every value. Use when a property of a named compound is needed as evidence or as an input.
---

# Property retrieval

## Purpose and when to use

For measured property-package checks or evidence for fitting missing binary parameters, run
`cheme chemistry thermoml FILE|DOI` and inspect `--json` for binary VLE and liquid tie lines.
Use `--set N --write-references measurements.yaml` with the XML set number. Check phases,
units and uncertainties against the paper before fitting. Measurements are not parameters.

Gets property values from public databases and correlations through one function, with the
source of each value. Use it to fill a component's identifiers in `process/materials.yaml`,
to find the boiling points and volatilities a separation screening asks for, or to collect
hazard data for a safety review. It does not replace `cheme process props`: stream
properties written to `process/flowsheet.yaml` come from that command's validated method
(`process-design`).

## Required inputs and missing inputs

- The component: a name or a CAS number. A CAS number is unambiguous; prefer it. For a
  binary property, both components, and their SMILES when HANNA is asked.
- The property names: the keys of `chemeascode.domains.chemistry.properties.SOURCE_ORDER` (an
  unknown `-p` makes `cheme chemistry props` print the known names and exit 2; `--help` does
  not list them).
- The temperature and pressure with units, for temperature-dependent properties.
- For predictions, the base URL of a running GRAPPA or HANNA service. Without it they are not
  asked. The services run from an LLM4ChemE checkout (`docker compose up -d grappa-api
  hanna-api`); `cheme-as-code` holds only the clients.

If the component is ambiguous (an isomer, a trade name), ask for the CAS number.

## Workflow and tools

When choosing a solvent or sizing a crystalliser, screen measured solubilities with
`cheme chemistry solubility SOLUTE --json` (BigSolDB,
chemistry extra). Check the original references and temperature coverage. Use
`--table --solvent S` for crystalliser points or add `--antisolvent A` for a table at
shared temperatures. Only neat endpoints are measured. Verify mixture interpolation
and replace the antisolvent name with the plant component id before use.
Choose one reference per column with `--source DOI` and `--antisolvent-source DOI`.

CLI, one component:

```bash
cheme chemistry props 64-17-5 -p temperature_boil -p vapor_pressure \
  --temperature 70 --temperature-unit °C            # web sources, then thermo
cheme chemistry props water -p viscosity --source Thermo --json   # offline
```

Python, including binary properties:

```python
from chemeascode.domains.chemistry.properties import PropertyRetriever, Source

retriever = PropertyRetriever()  # sources=set(Source) minus the services without endpoint
results = retriever.get_many("64-17-5", ["smiles", "temperature_boil"], 343.15, 101325.0)
alpha = retriever.mixture("benzene", "toluene", "relative_volatility", temperature_K=363.15)
```

When no source has a value (a new molecule, a fine chemical, an API), an estimate is the last
resort, offline, from the SMILES (extras `props` and `chemistry`, ADR 0092):

```bash
cheme chemistry estimate "CC(C)=O" -p temperature_boil -p cp_ideal_gas --temperature 350
cheme chemistry estimate "c1ccc2ccccc2c1" -p cp_solid --temperature 300 --melting-point 353.4
```

Joback and Reid 1987 gives `temperature_boil`, `temperature_critical`, `pressure_critical`,
`volume_critical`, `enthalpy_formation_gas` and `cp_ideal_gas` (298.15-1000 K); pass a measured
`--tb` for a better Tc. Lastovka et al. 2008 gives `cp_solid` (needs `--melting-point`). Each
method refuses a molecule outside its stated range (Joback: an unassigned atom, a charged or
multi-fragment species, more than 20 heavy atoms or 3 O/N/S groups; Lastovka: outside its
training set's composition and molar mass). A refusal is final: report the value as missing,
do not estimate it another way.

Each property has a source order: identifiers PubChem first, thermochemistry NIST first, then
thermo, GRAPPA last. Hazard data come from OSHA (`chemeascode.domains.safety.hazard_data` gives
them in SI units), searched by CAS number: a name is resolved to its CAS number through PubChem
first. osha.gov refuses non-browser clients (HTTP 403), so these lookups usually fail with that
message; report the values as missing. For a separation, ask binary properties for adjacent pairs only: sort the
components by boiling point and pair neighbours.

## Validation and failure handling

- A value that no source gives comes back with `ok == False` and an `error` naming the sources
  tried; the CLI exits 1. Report that the value is missing. Never fill it from memory.
- A NIST Antoine set used outside its fitted range carries a `note` saying it is extrapolated;
  vapour pressure is then taken from the next source instead.
- `relative_volatility` without activity coefficients is the ideal ratio (`metadata["ideal"]`).
- CACTUS (used to resolve names in the kinetics tools) can misread condensed formulas; treat
  its result as lower confidence.

## Expected outputs and provenance

Every result names its `source` (PubChem, NIST, OSHA, Thermo, GRAPPA, HANNA, Derived), its
`units` as the source gives them, and `metadata` with the source URL, the method or the inputs
of a derived value. Record the source next to each value you write to a file, e.g. as a comment
in `process/materials.yaml` or in the evidence of a review.

Into `process/materials.yaml` components: `temperature_fusion` (K) goes to `melting_point`
(the vent and still condenser freezing check, ADR 0071). `temperature_boil` (K) goes to
`normal_boiling_point`. `molecular_weight` (g/mol) goes to `molar_mass` (kg/kmol, same
number). `antoine_parameters` goes to `vapour_pressure: {a: A, b: B, c: C, temperature_range:
[temp_min_K, temp_max_K], provenance, source}`; the NIST form log10, bar, K is the schema
default (still Raoult's law, ADR 0068; bubble-point MTT, ADR 0069; vent vapour, ADR 0062).
Where NIST has no Antoine set it falls back to GRAPPA: a prediction, already in that form, with
no temperature range. `heat_of_vaporization` or `enthalpy_vaporization_average` (kJ/mol) is
multiplied by 1000 to give `heat_of_vaporization` in kJ/kmol; note its temperature basis (the
schema wants it near the still's temperature or the normal boiling point). Henry constants
(`vent.vapour.henry`) are not available here: source them.

An estimate is labelled `provenance: assumed`, `origin: estimate`, `assumed: true`, with its method, citation and
the method's reported accuracy. In `process/materials.yaml` write it as `provenance: assumed`
with the estimate's `source` (it starts `estimated (ASSUMED):`; the property blocks take no
`origin`), and name it among the design's assumptions.

For stream properties of broths, buffers and mother liquors (water with up to 5 wt% dissolved
solutes, liquid), record `property_method.package: dilute-aqueous-iapws-liquid` in
`process/materials.yaml`; `cheme process props --fill` then writes density and enthalpy (never
chosen automatically; every solute needs a `molar_mass`).

## Required human judgments

- Whether an estimate may be used at all for the decision at hand, and when it must be replaced
  by a measurement.

- Whether a database value applies to the case (purity, phase, temperature range).
- Whether a GRAPPA or HANNA prediction may be used at all for the decision at hand.
- Which value wins when sources disagree beyond their uncertainty.

## References

- `chemeascode.domains.chemistry.estimates` (methods, ranges, citations),
  `chemeascode.domains.process.property_packages` (`DILUTE_AQUEOUS`), ADR 0092.
- `chemeascode.domains.chemistry.properties`, `chemeascode.integrations` (adapters:
  `pubchem`, `nist_webbook`, `osha`, `thermo`, `unifac`, `cactus`, `rdkit`,
  `prediction_services`).
- `docs/framework/llm4cheme-migration.md` for what moved from LLM4ChemE and what did not.
