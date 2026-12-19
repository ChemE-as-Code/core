# 0119. RADFRAC is the rigorous design of a column DWSIM cannot solve

- **Status:** Accepted
- **Date:** 2026-12-19
- **Builds on:** [0118](0118-rigorous-columns-for-the-design-shortcut-columns-for-screening.md)
  (rigorous columns for the design), [0113](0113-the-primary-simulator-and-settling-cross-check-differences.md)
  (the primary simulator; sizing on the more demanding result)

## Context

ADR 0118 converts the library's shortcut columns to rigorous ones in both simulators. In the
first batch (process-library#1961), DWSIM's `DistillationColumn` solved 6 of 18 columns; the
other 12 stayed shortcut columns under ADR 0118's exception. Two causes repeat:

- **Trace components** (core#591). DWSIM fails a column when any compound's relative balance
  error, (in − out) / in, exceeds ten times the column tolerance. With a very light compound at
  about 1e-5 in the feed (butanal in oxo-butanols-1 C-202, ethylene in linear-alpha-olefins-1
  C-202), the Wang-Henke methods lose a fixed share of it. oxo-butanols-1 C-202 misses by 25.3 %
  at tolerance 1e-4 and at 1e-6, and with the modified Wang-Henke solver; Napthali-Sandholm does
  not finish in 900 s. No setting of the worker closes it.
- **Dissolved gases and recycles.** A column whose overhead carries ammonia, hydrogen or ethylene
  needs a partial condenser with a vent (a flowsheet change). With it, cyclohexylamine-1 C-201
  converges, but the aniline column behind it and the recycle around both do not, or C-201
  misses aniline's balance by 0.16 % against 0.1 %.

Aspen Plus RADFRAC solves such columns routinely (inside-out, with a component balance that does
not lose traces), and ADR 0113 already makes Aspen's result the working reference while a
difference is open.

## Decision

- **Where DWSIM's rigorous column cannot solve a column, Aspen RADFRAC gives its rigorous
  design.** A column qualifies when DWSIM fails it on a compound's balance (core#591) or does not
  converge in a reasonable set of attempts (stages, feed stage, reflux, product flow), and the
  `DESIGN.md` entry lists those attempts. The plant's Aspen model then carries the column as
  RADFRAC with the stages, feed stage and ends chosen there, its purities checked against the
  flowsheet's key fractions, raised (never relaxed) where missed.
- **The DWSIM model keeps the shortcut column for that column.** It still fills the plant's
  stream values (DWSIM stays primary, ADR 0113). The column's duties, stages and feed stage for
  sizing and costing come from RADFRAC, or from the shortcut where that is more demanding (ADR
  0113's rule). The ADR 0113 difference between them is classified as model choice and named in
  the entry. This is per column; it does not make Aspen the plant's primary simulator.
- **A partial condenser is modelled where the physics needs one.** A column whose distillate
  carries gases a total condenser cannot hold gets a vapour vent in RADFRAC. The flowsheet gets
  the vent stream (to an off-gas boundary) only once the DWSIM model can produce it, that is
  when its rigorous column converges with the vent; a shortcut column has two outlets, so until
  then the vent is an Aspen-only stream and the `DESIGN.md` entry gives its flow.

## Consequences

- Positive: every column gets a stage-by-stage design, also where DWSIM's solver fails, and the
  reason is recorded per column rather than leaving it a shortcut.
- Negative: for those columns the rigorous design needs an AspenTech licence to rerun; the
  DWSIM model alone reproduces only the shortcut. The `DESIGN.md` entry says so.
- Negative: the plant's stream values around such a column come from the shortcut, so they can
  differ from RADFRAC's products; the difference is listed and sized against (ADR 0113).
- Follow-ups: core#591 (report the trace-balance loss to DWSIM; try Napthali-Sandholm on smaller
  columns). A worker option for the column solver, once a solver is found that helps.

## Evidence

- core#591: the trials on oxo-butanols-1 C-202 (solvers and tolerances).
- process-library#1961 and PR process-library#1967: the twelve exceptions and their attempts.
