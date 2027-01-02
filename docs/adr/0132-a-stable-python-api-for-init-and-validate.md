# 0132. A stable Python API for init and validate, `chemeascode.api`

- **Status:** Proposed
- **Date:** 2027-01-02

## Context

An application that creates plant repositories from the project template and checks them
whenever a file is saved calls cheme-as-code from Python rather than through the CLI
(core#664). Both calls worked, but only through internal modules:
`chemeascode.templates.install.init(path, name)` and
`chemeascode.project.validate.validate_workspace(Workspace(path))`. ADR 0032 makes only the
documented Python API public, and internal modules may move in any release without a
compatibility layer (ADR 0018, `docs/framework/contributing.md`, "Moving a module"). A caller
of these internals could break on a minor upgrade.

The options were: to declare the two internal functions and `Workspace` public, which would
freeze their modules, their keyword defaults and `Report`'s many attributes; to document the
CLI's `--json` output and have callers run a subprocess, which costs an interpreter start per
save and returns untyped data; or to add one small module that re-exports what a caller needs
and calls the internals. The internal defaults also differ from the CLI's:
`validate_workspace` runs no generators unless asked, while `cheme validate` runs them, and
the `requires:` check of the CLI exits the process.

## Decision

- `chemeascode.api` is the Python API for creating and validating a plant repository. Its
  `__all__` is `init_plant`, `validate_plant`, `InitResult`, `Report`, `Finding`, `Level` and
  `NotAPlantRepository`; a caller imports nothing else. `Report` and `Finding` are the
  internal classes re-exported, not copies.
- `init_plant(path, name=None, *, force=False) -> InitResult` does what `cheme init` does,
  and `validate_plant(path, files=None, *, generators=True, ignore=(), only=()) -> Report` what
  `cheme validate` does, with the CLI's defaults. Where a CLI prints and exits, the API raises
  (`FileExistsError`, `NotAPlantRepository`, `FileNotFoundError`, `ValueError`, `TypeError`) or
  returns a finding (`cheme.version-required` as the report's only finding). One deliberate
  difference: `init_plant` refuses a directory that already holds a `plant.yaml` unless
  `force`, where `cheme init` fills in the missing template files. `validate_plant`
  takes the plant's root and does not search upwards, and relative `files` are taken from
  that root, not from the working directory.
- The stable contract is the names, the two signatures, `InitResult.files` and `.findings`,
  `Report.findings`, `.files` and `.failed(fail_on)`, and `Finding.id`, `.file`, `.line`,
  `.level`, `.rule`, `.message`, `.hint`, `.ids`, `.accepted` and `.format()`, with the types
  in `docs/reference/python-api.md`. Within a major version a minor release may add names,
  optional keyword-only parameters and fields. It removes, renames or retypes one only in a
  major release, after a minor release that deprecated it (`DeprecationWarning` and a
  CHANGELOG entry). Other attributes, the findings' text and their order are outside the
  contract.
- `tests/test_api.py` pins the contract. It checks the names, each pinned parameter's kind,
  default and type, that every parameter added since is keyword-only with a default, and the
  type of each stable field. It also checks that the reference page names all of them, and
  that `validate_plant` reports the same findings as `cheme validate --json`.
- `chemeascode.api` is its own layer in `tests/test_boundaries.py`. It may import
  `foundation`, `project` and `templates` only. No domain, `foundation` or `project` imports
  it. It is in the fresh-interpreter import check, so importing it loads no optional
  dependency (Typer included).

## Consequences

- Positive: a caller can upgrade cheme-as-code within a major version without its init and
  validate code breaking, and a refactor that would break it fails a test instead of
  shipping.
- Positive: the internals keep moving freely; only the thin module and the pinned fields of
  two classes are frozen.
- Negative: `Report` and `Finding` are shared with the CLI and the serve API. A change to one
  of their pinned fields now needs a major release, even when only an internal caller wanted
  it.
- Negative: `validate_plant` runs the plant's generator scripts by default, as the CLI does.
  A caller that validates untrusted repositories or on every keystroke passes
  `generators=False`.
- Known limitation: the API covers init and validate only. Other calls (render, gates,
  status) stay internal until a caller needs them, and each addition is a minor release.

## Evidence

- core#664, this ADR's PR.
- `src/chemeascode/api.py`, `tests/test_api.py`, `tests/test_boundaries.py`,
  `docs/reference/python-api.md`, `foundation.workspace.requirement_finding` (the `requires:`
  check shared by the CLI and the API).
