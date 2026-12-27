# 0123. Explicit simulation refresh

- **Status:** Proposed
- **Date:** 2026-12-27

## Context

Worker fixes can change results for identical model inputs.

## Decision

Use `cheme process simulate --fill --refresh` to rewrite calculated DWSIM
and IDAES values returned by a successful solve even when fingerprints match.
The flag requires `--fill`. Given and assumed values remain protected.

## Consequences

Operators choose when to refresh after an upgrade. Ordinary fills still
avoid changes from small differences between iterative solves.

## Evidence

- [Issue #601](https://github.com/ChemE-as-Code/core/issues/601)
- `tests/test_process_simulate.py`
