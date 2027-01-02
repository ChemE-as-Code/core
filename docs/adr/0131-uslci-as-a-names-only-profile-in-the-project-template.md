# 0131. USLCI as a names-only provider profile in the project template

- **Status:** Accepted
- **Date:** 2027-01-02

## Context

core#649 asked whether the U.S. Life Cycle Inventory Database (USLCI) can feed an open, CC BY
4.0 background. The count of release 1.2025-06.0 found no process whose record states CC0 or
public domain. 542 of its 962 processes quote the NREL Data Use Disclaimer, which lets the data
be copied only with its entire notice in every copy. A few carry third-party terms: 4 thinkstep
GaBi LCI results ("remains property of thinkstep AG"), 6 under the Open Government Licence
Canada, and 31 marked `isCopyrightProtected`. The owner accepted a USLCI-linked variant with no
redistribution. Core names USLCI activities, each user imports USLCI, results may be published
with the citation, and the open background stays free of USLCI data.

A provider profile (`kind: lca_mapping_profile`) holds activity names only and is selected by a
path inside the plant repository (`brightway.mapping_profiles`). Across plants only its
`utility` entries are reusable, because keys are per plant. We considered three ways to ship one:

- packaged data selected by name, as `include:` selects factor profiles in `lca/factors.yaml`.
  That changes the schema, the loader and the run manifest, all for one file;
- a command that copies packaged profiles into a plant: a new command for one file;
- a file of the project template, which `cheme init` writes and the project-template repository
  carries. This needs no code. A profile does nothing until a study selects it.

Release 1.2025-06.0 is the newest published as openLCA JSON-LD. Its grid electricity, and unit
groups its exchanges use, are in the openLCA library `U.S._electricity_baseline_v1.2025-06.0`,
which is a separate download. bw2io 0.9.17, the newest release, does not import this release
(docs/framework/lca.md, "USLCI").

## Decision

- The project template carries `lca/mapping-profiles/uslci-1.2025-06.0.yaml`. `cheme init`
  writes it, unused until a study lists it in `brightway.mapping_profiles`. A plant created
  earlier copies it from the template.
- The file name, the profile `id` and the Brightway database its entries name all carry the
  release (`uslci-1.2025-06.0`). Its names, UUIDs and locations belong to that release, and
  `provider: USLCI, version: 1.2025-06.0` is checked against `brightway.expect`. A later
  release is a new file beside it, so a study that selected this one keeps its results until
  it selects the next. The issue's `uslci.yaml` would claim a generality its entries lack.
- The profile maps utility kinds only, and only where a USLCI activity per unit of energy fits:
  `electricity`, to the library's "Electricity; at grid; consumption mix - US - US", and `steam`,
  to "Steam, purchased by containerboard mills". Both are proxies. A comment gives each kind it
  leaves out and the reason.
- The electricity is the US average consumption mix at medium voltage ("Electricity, AC,
  2300-7650 V"), which an industrial plant takes from the grid. It counts no transmission or
  distribution losses: its input is the balancing authorities' generation, one MJ per MJ. We
  did not take the at-user mix ("Electricity; at user; consumption mix - US - US", 120 V),
  although USLCI's own processes link it, because it adds the distribution losses down to low
  voltage on every kWh. That would overstate a medium- or high-voltage consumer's electricity
  without showing it. The `proxy:` text states the voltage level and the missing losses. A
  plant fed at another voltage maps its power feed by key.
- Names only: activity name, location (as bw2io's JSON-LD importer writes it) and, in `source`,
  the release, the process UUID and its reference unit. It never names one of the 38 processes
  with third-party or restrictive terms. What is checked is each record's own terms
  (`restrictionsDescription` and `isCopyrightProtected`), not its provenance. The steam record
  comes from the same NCASI study commissioned by the Corrugated Packaging Alliance as the
  copyright-flagged containerboard process `12ba204b-7438-49df-abbb-b8cbe817927e`. Its own
  terms are openLCA's default text and it is not flagged, so it is named.
  `tests/data/uslci-1.2025-06.0-names.yaml` records what was read from the release for the
  entries and the excluded UUIDs. The tests check the profile against it, and it against the
  downloads when `CHEME_USLCI_JSONLD` and `CHEME_USLCI_LIBRARY` name them.
  Neither download is committed.
- A study on USLCI identifies the database in `brightway.expect` (provider and version, no
  system model). It keeps the database `restricted`, and publishes only under a person's
  `publication:` decision whose `source` records the citation and the credit to
  DOE/NREL/Alliance. `public` is not used, because a Brightway database carries no attribution
  that the results would show.

## Consequences

- Positive: every new plant has the USLCI names at hand without any USLCI data in core; a
  study selects them with one line, and a wrong activity is corrected in one file.
- Positive: the terms are kept out by construction and checked by a test, not by review alone.
- Negative: an existing plant does not get the file from an upgrade of cheme-as-code; it copies
  it. A new release means a new template file, a new fixture, and a migration note.
- Negative: the location names ("United States of America (the)", "Northern America") are no
  codes, so a US study gets `cheme.lca-geography` for them.
- Known limitation: no verified route brings release 1.2025-06.0 into a Brightway project yet.
  bw2io 0.9.17 stops on olca-schema 2 and the library, and the library is published in openLCA's
  library format only. Until that changes, the profile's activities are reported
  `cheme.lca-activity-missing`, never silently zero. A working import is core#658. Counting
  the current release and the
  written answer of the FLCAC maintainers are core#655.

## Evidence

- core#649 (the count and the decision), this ADR's PR.
- `src/chemeascode/templates/project/lca/mapping-profiles/uslci-1.2025-06.0.yaml`,
  `tests/test_uslci_profile.py`, `tests/data/uslci-1.2025-06.0-names.yaml`,
  `docs/framework/lca.md` ("USLCI").
