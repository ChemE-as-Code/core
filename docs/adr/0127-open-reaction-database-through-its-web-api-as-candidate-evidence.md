# 0127. The Open Reaction Database through its web API, as candidate evidence only

- **Status:** Accepted
- **Date:** 2027-01-01

## Context

`process/reaction-evidence.yaml` is filled by hand from papers and patents (core#647). The Open
Reaction Database (ORD) holds structured reaction records, most of them text-mined from US
patents, under CC BY-SA 4.0. Its records have the parts an `Observation` needs, but core had no
client. The client in pi-agent-kit is not cleared for core
([companion inventory](../framework/companion-inventory.md)), so nothing of it is used.

Ways to the data:

- **the `ord-data` repository or its Hugging Face mirror**: Parquet files, one per data set, each
  row a serialized protocol buffer. No structure index: a search reads every file. Works offline
  once downloaded, but needs a large download and pyarrow;
- **the search artifacts** ORD derives for its own `ord-schema[search]`: a local DuckDB search,
  with the same kind of download and more dependencies;
- **the web API** behind open-reaction-database.org: structure search and records by id, no key,
  described by its own OpenAPI document (`/api/openapi.json`).

The API returns a record as a serialized `ord.Reaction`. ORD's reader, `ord-schema`, requires
pandas, pyarrow, protobuf, openpyxl and a recent RDKit.

## Decision

- **Access path: the web API.** `integrations/ord.py` posts one query to `/api/search` and reads
  the matches from `/api/reactions`, through `integrations/http.py`. Nothing is cached.
- **No new dependency.** The module reads the protocol buffer wire format itself, for the fields
  it needs, by their numbers in ORD's schema. Persons named in a record are not read. RDKit
  (extra `chemistry`, as for `cheme chemistry kinetics`) checks and compares the structures.
- **The command** is `cheme chemistry ord-search -r ID=... -p ID=... [--route ID] [--limit N]
  [--json]`, each component a SMILES, an InChIKey or a name. It prints `searches`, `sources` and
  `observations` entries of `cheme/reaction-evidence/v1` and **writes nothing**. The schema does
  not change. Exit 1: no record matches; exit 2: the database could not be searched, with a
  message that says nothing was ruled out.
- **Quantities stay as recorded.** Conversion, selectivity and yield each come from their own
  field and are never computed from each other. What the file cannot hold faithfully is quoted
  in `notes` and named in `missing`: a pressure (ORD does not say absolute or gauge), a
  stereoselectivity (ee, dr), a percentage outside 0 to 100, a conversion without a flagged
  limiting reactant. Fahrenheit, days and yields calculated by text mining are `derived`.
- **One component id, one compound.** ORD also matches another protonation state (acetate for
  acetic acid). Such a compound takes the searched id only if no other searched or recorded form
  could claim it, and `notes` says so; otherwise it keeps the name the record gives it. Two ids
  for one structure, or one id for two, are refused.
- **A record is evidence, not a model basis.** Its source is `kind: database` with
  `access: abstract`: the structured extract was read, not the publication. `cheme maturity`
  counts only `full-text` sources, so a number found this way supports a model only after someone
  has read the publication or patent the record names and recorded it as a source of its own.
- **No ORD record is bundled.** CC BY-SA 4.0 asks for attribution and share-alike on the data,
  which core (AGPL-3.0-or-later) does not want to mix into its package. The test records are
  invented, in ORD's schema, and serialized with `ord-schema` so that the reader is tested
  against ORD's own code. Each printed source carries the licence in `reuse`.

## Consequences

- Positive: a structure search in two requests, on a plain install with the `chemistry` extra.
- Positive: the entries pass `cheme validate` once the route is declared (warnings name what the
  record leaves open).
- Negative: needs the network, and the API has no version or stability promise. ORD's published
  server code already differed from the running service when this was written. If the API changes,
  the command fails with a message and the client has to follow.
- Negative: a field ORD adds to its schema is invisible until `_MESSAGES` lists it.
- Known limitations: ORD finds only components recorded with a structure; the order of the
  matches is no ranking; one patent example can appear as several records (application and grant);
  an input recorded as a solvent or catalyst is not found as a reactant.
- Known limitations: a batch reaction time goes into `residence_time`, with a note, since the
  schema has no field of its own for it.

## Evidence

- core#647, this PR.
- `src/chemeascode/integrations/ord.py`, `src/chemeascode/domains/chemistry/ord_evidence.py`,
  `src/chemeascode/interfaces/cli/chemistry.py`.
- `tests/test_ord_evidence.py`, `tests/data/ord/` (`build.py` serializes the invented records).
- Skill `reaction-evidence-search`.
