# 0101. The design basis may state the share of a stream's flow a line carries

- **Status:** Proposed
- **Date:** 2026-12-11
- **Builds on:** [0098](0098-consistency-rules-across-layers-and-recorded-dependencies.md)
  (`cheme.line-velocity`, `line_velocities`)

## Context

`cheme.line-velocity` (ADR 0098, released in 1.16.0) finds the flow in each line a flowsheet
stream links. Lines of one stream that chain through each other carry its whole flow. Lines
that do not chain are taken as parallel branches, and the flow is split equally over them. The
finding marks this split as ASSUMED.

The equal split is wrong for alternatives. In process-library's `lng-terminal-1`, stream S4
(loading, about 12,100 m3/h) links `LNG-5011` (sheet P-05, berth 1) and `LNG-6011` (P-06,
berth 2). Only one berth loads at a time (the plant's D-014 and D-034). Each berth loads through
three 16-inch arms, and each of these lines stands for one arm's path, about 4,000 m3/h. The rule
puts 1/2 of S4 on each line (about 6,060 m3/h, 14.8 m/s), so the warning is false. The plant
had no way to say what the line carries, so a correct velocity criterion would still leave the
finding.

Options considered:

1. **A `share` on the stream's line link in `process/flowsheet.yaml`.** The link already says
   "this stream flows through this line", so this was the first candidate. It was rejected for
   two reasons:
   - The flowsheet schema (`domains/process/schema.py`) is one of the modules of the BFD/PFD
     generator fingerprint (`GENERATOR_MODULES` in `domains/process/provenance.py`). Any edit
     to it marks every BFD and PFD of every plant `cheme.generated-version` until `cheme
     process build` runs. Rebuilding changes files inside the scope of review records and
     makes those reviews stale across the library, for a feature one plant needs.
   - A link field is a bare number. It has no provenance and no source, unlike the plant's
     other stated values.
2. **A list in the design basis, next to `line_velocities`** (chosen). The design basis holds
   the plant's design criteria for the same rule. Its schema (`domains/requirements/schemas.py`)
   is not in any generator fingerprint: not the process generator's (`GENERATOR_MODULES`,
   `STALE_FIELD_DATA`), not the layout model's (`domains/spatial/model.py`). Each entry names
   the stream, so a line that carries two streams can take two shares, and it carries a source
   and a provenance.
3. **Taking the berths as one branch by a topology rule** (lines on different sheets, lines
   ending at different equipment). The files cannot tell alternatives from simultaneous parallel
   trains. Any such rule would be a guess, as the equal split is.

Is this a shared format? `process/design-basis.yaml` is cheme-as-code's own file
(`cheme/design_basis/v1`). `cheme migrate --to plant-formats` rewrites it in place, in the
shared value notation, but gives it no `pac/design-basis` header. `line_velocities` already
lives at its top level as cheme-as-code's own key. The new list is cheme-as-code's own in the
same way. Its values are plain numbers and texts, not quantities, so plant-formats' quantity
check of the file has nothing to read in them. No shared format changes.

## Decision

The design basis takes `line_flow_shares`, a list of entries:

```yaml
line_flow_shares:
  - stream: S4                       # a material stream of process/flowsheet.yaml
    lines: [LNG-5011, LNG-6011]      # line numbers of the line list (not globs)
    share: 0.333                     # 0 < share <= 1: the fraction each line carries
    source: "D-034: one carrier at a time, three 16-inch arms"
    provenance: specified            # optional; default: the file's provenance
```

- `share` is the fraction of the stream's flow each of the listed lines carries while it is in
  service. The schema refuses a share of 0 or less, above 1, or not a number; an empty `lines`;
  a missing or too-short `source` (at least 3 characters, as for `line_velocities`); a
  provenance word other than `specified`, `given`, `assumed` or `calculated`; and unknown keys.
  There are no per-case shares. `cheme validate` reports these errors as for any other
  design-basis field.
- `cheme.line-velocity` takes a stated share over the equal split for that stream and line.
  The message reads `stream S4, 0.333 of it on this line (stated: D-034: one carrier at a time,
  ...)`, quoting the source up to 48 characters, instead of `1/2 of it on each of 2 parallel
  lines (ASSUMED)`. Lines of the same stream without a share keep the rule of ADR 0098: the
  whole flow along a chain, an equal split over branches. The branch count includes the lines
  that have a stated share.
- An entry the rule cannot use is `cheme.line-flow-share` (warning), with the entry's line in
  `process/design-basis.yaml` and one finding per stream and line:
  - a stream that is not a material stream of the flowsheet;
  - a line the line list does not have;
  - a line the stream does not link;
  - a stream and line already stated by an earlier entry (the first entry is used).

  This is a warning, not an error, because the entry is a statement the rule ignores, not a
  broken file. It also differs from `line_velocities`, whose `lines` are globs that may
  legitimately match nothing: shares name exact streams and lines, so a name that matches
  nothing is a mistake.
- When no share is stated, the velocity finding's hint shows the entry to add
  (`line_flow_shares: [{stream: S4, lines: [LNG-5011], share: <fraction>, source: <DESIGN.md
  decision>}]`).
- **No rule on the sum of shares.** Shares of lines that carry the flow at the same time add
  up to at most 1. Shares of alternatives used in turn do not add up: two berths loading in
  turn, each through one line, state `share: 1` on both. The files do not say which lines are
  alternatives, so neither a sum <= 1 nor a sum = 1 can be checked without false findings. The
  `source` names the decision that says why.

## Consequences

- Positive: the plant states what it knows (an arm's share, an alternative's whole flow) with
  its source, and the velocity screening uses it. A false finding no longer has to be accepted
  with `accept:`.
- Positive: no generator fingerprint, flowsheet, sheet or review scope changes. A plant that
  does not state shares gets the same findings as before; only the velocity hint text changes.
- Positive: an assumed split is still marked ASSUMED, and its hint now names the fix.
- Negative: the share sits in the design basis, away from the stream's links. Renaming a stream
  or a line leaves an entry pointing nowhere, which `cheme.line-flow-share` reports.
- Negative: nothing checks a share against the rest of the plant (the number of arms, a
  splitter's fraction). A wrong share hides a high velocity just as a wrong flow does.
- Known limitations: one share applies to every case of the stream. A line that carries
  different fractions in different cases (a spare train in turndown) cannot say so. The
  `lng-terminal-1` findings on LNG-5011 and LNG-6011 stay until the plant states the shares,
  and its own loading-arm velocity criterion where 3 m/s is not it. Both are a separate
  library change.

## Evidence

- `src/chemeascode/domains/requirements/schemas.py` (`LineFlowShare`,
  `DesignBasis.line_flow_shares`), `src/chemeascode/domains/piping/velocity.py`
  (`stated_shares`, `velocity_findings`).
- `tests/test_consistency_rules.py`:
  `test_parallel_lines_split_equally_unless_a_share_is_stated`,
  `test_a_share_the_rule_cannot_use_is_reported`, `test_an_invalid_share_is_refused`,
  `test_validate_refuses_a_share_out_of_range`.
- Generator fingerprints: `GENERATOR_MODULES` and `STALE_FIELD_DATA` in
  `src/chemeascode/domains/process/provenance.py`, `GENERATOR_MODULES` in
  `src/chemeascode/domains/spatial/model.py`.
- `src/chemeascode/project/pac_migration/design_basis.py` (the design basis migrated in place,
  without a shared header).
