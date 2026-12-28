# 0126. The `ipcc2021` method is AR6 WGI as published, without the 2025 errata

- **Status:** Accepted
- **Date:** 2026-12-28

## Context

The packaged `ipcc2021` method (`domains/assessment/lca/data/methods.yaml`) characterises
greenhouse gases with the GWP-100 and GWP-20 of IPCC AR6 WGI Chapter 7 (Table 7.15 and
Table 7.SM.7). Issue #442 found two problems: SF6 used the pre-publication draft values
(25200/18300), and the IPCC AR6 WGI Errata v7 (October 2025) lower several metrics by about
3-4 % after a calculation error (e.g. fossil CH4, SF6, CF4, C2F6, HFC-134a). The options were to
switch the whole method to the errata values, to mix editions row by row, or to keep the
published edition and fix SF6.

The published AR6 values are the ones the reporting frameworks a plant's LCA is compared with
use today (the GHG Protocol's "IPCC Global Warming Potential Values" v2.0, national inventories
and product carbon footprint rules). The errata values have not yet been read from the IPCC's
own document in this repository (ipcc.ch refuses automated reads), and a method that mixes
editions cannot be cited as either.

## Decision

`ipcc2021` is IPCC AR6 WGI as published (2021/2022), every row from that edition: SF6 is
24300 (GWP-100) and 18200 (GWP-20), as Table 7.SM.7 prints them. The October 2025 errata are not
applied to any row. The method's comment in `methods.yaml` states the edition.

If the errata are wanted, they come as a second method (for example `ipcc2021-errata7`) whose
every row is read from the errata document and cited there, so a study chooses the edition in
`lca/lca.yaml` (`methods:`) and the two can be compared. `ipcc2021`'s values do not change
under its name.

## Consequences

- Positive: results stay comparable with published footprints and with earlier runs of the
  library; a citation of `ipcc2021` names one edition.
- Negative: results are about 3-4 % above the corrected metrics for the gases the errata
  change; a study that needs the corrected values has no packaged method for them yet.
- Open: an errata method (above), and NF3 and HFC-23 rows (from #428), each from a read of the
  source.

## Evidence

- Issue #442; the SF6 correction and the edition comment in
  `src/chemeascode/domains/assessment/lca/data/methods.yaml`.
