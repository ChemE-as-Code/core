# 0111. Pint is a base dependency

- **Status:** Accepted
- **Date:** 2026-12-14

## Context

`foundation.units` converts K, °C, the pressure units and the common mass and molar flows with
its own table and every other unit through Pint, which was the optional `units` extra. Unit
conversion decides findings: whether a controller's setpoint matches its stream
(`cheme.control-case`), whether a value has the right kind of unit (`cheme.control-unit`), and
through them whether a gate of `cheme check` passes. Without Pint a conversion raised
`MissingExtra`, and the caller reported the value as not comparable or let it pass unchecked. The
same commit could therefore pass on one install and fail on another (core#92).

Part 1 of core#92 (a unit converted to itself needs no Pint, #395) and the built-in flows with a
typed `MissingExtra` (#509) narrowed the gap. For the rest the issue proposed:

- **A**: a rule `cheme.environment-missing-extra`; a gate that met it reports `unsupported`
  instead of `fail` or `pass`; run records (ADR 0029) and sign-offs store the installed extras;
- **(a)**: more units in the built-in table (done in #509 for the flows);
- **(b)**: make Pint a base dependency.

Pint is pure Python and small, with no compiled dependencies.

## Decision

Pint is a base dependency of cheme-as-code (`[project].dependencies`). `foundation.units` no
longer raises `MissingExtra` for a unit; a conversion it cannot do is a wrong or incompatible
unit (`UnitError`) on every install. Pint is still imported lazily, inside `foundation.units`,
so `import chemeascode` and a check that needs only the built-in table do not load it
(`tests/test_boundaries.py` keeps it in `LAZY_ONLY` and `OPTIONAL`).

The `units` extra stays, listing Pint again, so `pip install 'cheme-as-code[units]'` and existing
install lines keep working; it adds nothing.

The rule for future dependencies (`docs/framework/contributing.md`): a small, pure-Python library
whose absence would change a check's result, not only disable a command, is a base dependency.
Heavy libraries stay in extras.

Option A is deferred. It remains the answer for the heavy extras whose absence changes what a
check can evaluate (`props`, `saft`, the DWSIM worker): today a missing one produces a finding
or error that names the extra. A missing-extra rule, an `unsupported` gate result and the
environment in run records need their own ADR when a gate first depends on such an extra.
`MissingExtra` stays in `foundation.units` for callers that catch it and for that work.

## Consequences

- Positive: a unit conversion, and every finding and gate result built on it, is the same on
  every install. The control register no longer has a branch for a missing Pint.
- Positive: no new rule, gate state or record field for units.
- Negative: every install carries Pint (pure Python) and its small dependencies
  flexcache, flexparser, platformdirs and typing-extensions.
- Known limitations: parts 2 and 3 of core#92 (missing-extra rule, `unsupported` gates, the
  environment in run records) are not done; they are deferred for the heavy extras as above.

## Evidence

- core#92; #395 (identical units), #509 (built-in flows, `MissingExtra`), this PR.
- `pyproject.toml`, `src/chemeascode/foundation/units.py`,
  `src/chemeascode/domains/control/register.py`, `docs/framework/contributing.md`,
  `tests/test_units.py`, `tests/test_boundaries.py`.
