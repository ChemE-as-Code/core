# 0133. USLCI imported from olca-schema 2 by core itself

- **Status:** Accepted
- **Date:** 2027-01-02

## Context

The provider profile of ADR 0131 names activities of the Brightway database
`uslci-1.2025-06.0`, and nothing could create that database: bw2io 0.9.17 reads olca-schema 1
and the release is olca-schema 2 (core#658). The options were to wait for bw2io, to convert
through openLCA, or to read the files in core. The owner chose the last on 2027-01-02
(core#660). USLCI records carry the NREL Data Use Disclaimer: they may be copied only with its
entire notice, and a modified version must be identified and documented.

The release links to an openLCA library with the grid electricity. core#660 assumed that the
library's JSON-LD (`meta.zip`) holds its processes with their exchanges. It does not: each of
the 771 processes has one exchange there, its reference flow. The inputs and elementary flows
are only in the library's matrices. An import of the JSON-LD alone would complete and give
electricity without any burden.

## Decision

- `cheme assess lca-import uslci` reads the release with the standard library and numpy
  (`integrations/olca.py`) and writes it with bw2data (`integrations/brightway.py`). There is no
  bw2io, olca-schema or openLCA dependency. An upstream reader may replace ours.
- **No redistribution.** `integrations/uslci.py` holds the addresses, sizes and SHA-256 of the
  two files and the UUIDs of two defective records, nothing else of USLCI. The files are
  downloaded to the user's machine, by the user or by `--download` into the user cache. No
  USLCI data enter the repository, its packages or its tests: the unit tests use flows and
  processes made up for them.
- **Untrusted input.** Only files of the pinned size and hash are read, in memory, with limits
  on members and bytes. Arrays are loaded without pickles. Nothing is extracted or evaluated;
  the amounts are the evaluated ones, and formulas are ignored. bw2data 4.8 calls `eval` on a
  location with a parenthesis while it processes a database; the writer replaces that function
  for the time of the write.
- **Library processes** take their exchanges from `A.npz` and `B.npz`. `index_A.bin` and
  `index_B.bin` (protocol buffers) name their rows and columns. The JSON-LD gives the metadata
  and must agree with the matrices on every process, flow, unit and location.
- **Nothing is changed or dropped silently.** What does not resolve is an error
  (`cheme.lca-import-*`) that names the file, and with any error nothing is written. Two
  defects of the pinned release are named in `RELEASES` by process and flow UUID, kept as
  published and reported as warnings: a provider that does not make the flow it is asked for (the
  exchange is kept as a cut-off), and causal factors that sum to 0. The same defect anywhere
  else is an error.
- **Databases and codes.** `uslci-<release>` holds the activities of both files and
  `uslci-<release>-biosphere` the elementary flows by UUID. An activity's code is the process
  UUID, and `<process UUID>_<flow UUID>` for each product of an allocated process. Its name is
  the process's and its location the location's name.
- **Amounts** are in the flow's reference unit, through the unit's factor and the flow property
  factor, per unit of the reference flow. Brightway's unit names are used where it has one.
- **Allocation** is the process's default method with its factors. Missing factors, or a sum
  further than 0.001 from 1, are an error. `NO_ALLOCATION` is a statement of the data: the
  process stays whole, for its reference product, and its other product is a cut-off.
- **Signs** follow Brightway's ecoinvent 3: a treatment activity produces -1 of its waste, and the
  process that makes the waste has a negative technosphere exchange. Avoided products are
  negative technosphere exchanges. An elementary flow is positive in its own direction,
  emission or resource; the opposite direction is a negative amount.
- **Cut-offs.** A product or waste exchange without a provider becomes a biosphere exchange with
  a node of type `inventory indicator` and categories `("cut-off", "product" | "waste")`, in
  the biosphere database. This is what the library's own matrix B does with such flows.
  Linking them to a process that happens to make the flow would be our choice, not the data's.
- **Regionalised exchanges** keep their location in the exchange. Characterisation is not
  regionalised.
- **Uncertainty** is carried over for lognormal, normal, triangular and uniform distributions.
  A distribution without a width or with contradictory bounds is not set. Neither are the
  library's lognormal parameters, which are on another basis than its amounts (the mean is 3600
  times the amount for 98.5% of them). Rescaling them would be a guess. All of these are kept as
  published in `olca uncertainty` and counted in the output.

## Consequences

- Positive: the two entries of the USLCI profile resolve, with one command and no edited data.
- Positive: the matrices can be checked. The inventories Brightway computes for library
  processes agree with the library's own precomputed `M.npy`; the optional test compares them.
- Negative: core maintains a reader for a format others own, and for the index files of an
  openLCA library, whose format we read from the files.
- Negative: the biosphere database holds 869 cut-off nodes besides its 4,854 elementary flows.
- Negative: no characterisation method for FEDEFL flows is imported. A user writes one before
  a study gives scores.
- Negative: editing the imported database in place fails in bw2data 4.8 (the `eval` above), so
  it is imported again instead. `--replace` gives the nodes new ids, and methods that refer to
  them must be written again.
- A later release is a new entry of `RELEASES` and a new profile (ADR 0131). Releases published
  only as `.zolca` are not read.

This supersedes the "known limitation" of ADR 0131 that no route brings the release into
Brightway; the rest of that record stands.

## Evidence

- core#658 (the options), core#660 (the decision), this ADR's PR.
- `src/chemeascode/integrations/olca.py`, `uslci.py` and `brightway.py` (`write_databases`),
  `src/chemeascode/interfaces/cli/assess.py` (`lca-import`), `docs/framework/lca.md` ("USLCI").
- `tests/test_olca_import.py` (each conversion on a made-up package and library);
  `tests/test_uslci_profile.py` (the real import, when `CHEME_USLCI_JSONLD` and
  `CHEME_USLCI_LIBRARY` name the two zips).
