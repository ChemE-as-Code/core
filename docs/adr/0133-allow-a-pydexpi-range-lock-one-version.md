# 0133. Allow a range of pyDEXPI versions, lock and test one

- **Status:** Accepted
- **Date:** 2027-01-02

## Context

[ADR 0004](0004-pin-pydexpi-by-git-commit.md) pinned pyDEXPI to one exact version, because its
serializer defines `cheme fmt`'s canonical XML and the generated-sheet fingerprints: an
unannounced upstream change would mark every sheet unformatted or every generated sheet edited.
[ADR 0080](0080-shared-plant-formats-adapter.md) kept that pin at 2.2.0.

An exact pin in a package's dependencies also decides what every project that installs core
may use. A backend that reads and validates plant repositories with core pins pyDEXPI 2.3.0;
against core's `pydexpi[yaml]==2.2.0` the two resolve only with an `override-dependencies` entry
that hides core's pin, and nothing warns (core#663).

What the exact pin protected is measured, not assumed. On 2 Jan 2027, with core `0a1aa18c`:
pyDEXPI 2.2.0, 2.3.0 and 2.4.0 format the DEXPI 2.0.1 reference P&ID and the example sheets to
the same bytes but for the version in the `Generated with pyDEXPI <version>` comment, which
`fmt`, `regen` and the drift check already ignore (ADR 0080); `cheme fmt --check` passes on
every example sheet under 2.3.0 and 2.4.0; 2.2.0 and 2.3.0 read each other's files with nothing
lost in both notations, and write byte-identical YAML. Core's suite failed under 2.3.0 only in
tests that depended on pyDEXPI details: a golden file holding the version comment, and three
tests that used a dangling `Represents` reference to make the SVG export fail, which 2.3.0 draws.
Under 2.4.0 one more failed: it expected the stroke width pyDEXPI draws a ball valve with (0.25;
2.4.0 draws 0.625), a rendering detail, not part of any sheet.

## Decision

- `pyproject.toml` allows a range of pyDEXPI releases within one major version:
  `pydexpi[yaml]>=2.3,<3`. The lower bound is the oldest release core is tested on; the upper
  bound keeps out a major version, which may change the serializer or the classes.
- `uv.lock` locks one version, the newest the full suite passes on (2.4.0 now). Moving the lock
  is a deliberate change: Dependabot leaves pyDEXPI out (`.github/dependabot.yml`).
- CI runs the suite on the locked version (`test`) and on the lower bound (`pydexpi-oldest`).
  Raising the lower bound, or the lock, is one change with both jobs green.
- Tests do not depend on what a pyDEXPI version happens to do beyond its contract: they compare
  documents without the version comment (`fmt.same_document`), and a test of a drawing that
  fails makes the export fail itself instead of relying on input a version cannot draw.

## Consequences

- Positive: a project that pins any pyDEXPI 2.x from 2.3.0 on installs core without overriding
  its pin.
- Positive: the canonical form is still fixed by what CI tests: both jobs rebuild the
  `dexpi-xml` snippets from the reference P&ID and compare them with the committed ones
  (`test_snippets_are_reproducible`), so a version in the range that formatted a sheet
  differently fails CI before it is allowed or locked.
- Negative: an installation outside CI may resolve a newer 2.x release than the lock, one core
  has not been tested on. A release that changed the serializer would then reformat sheets; the
  suite on the new release, before the lock moves, is where that shows.
- Negative: two suite runs per change in CI.
- Supersedes ADR 0004's rule of one exact version, and the "pinned exactly to 2.2.0" in ADR
  0080's dependency decision; the rest of 0080 stands.

## Evidence

- core#663; core#111 (pyDEXPI from PyPI, ADR 0004's amendment).
- `pyproject.toml` (the range), `uv.lock` (pyDEXPI 2.4.0), `.github/workflows/ci.yml`
  (`pydexpi-oldest`), `.github/dependabot.yml`.
- `tests/test_snippets.py::test_snippets_are_reproducible` (compares with `same_document`),
  `tests/test_pydexpi_range.py` (the CI job tests the lower bound, the lock is in the range),
  `tests/test_diffview.py::_export_fails_on_a_dangling_represents` and
  `test_a_dangling_represents_is_drawn_or_reported`, `tests/test_cli.py::
  test_diff_and_render_survive_a_sheet_that_does_not_draw`, `tests/test_serve.py::
  test_diff_of_a_sheet_that_does_not_load_or_draw_stays_422`, `tests/test_pid_rendering.py::
  test_emphasise_inline_scales_valves_and_thickens_their_lines`.
- https://pypi.org/project/pydexpi/2.3.0/ and https://pypi.org/project/pydexpi/2.4.0/.
