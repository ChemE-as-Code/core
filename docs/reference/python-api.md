# Python API

`chemeascode.api` creates a plant repository and validates it from Python, for an application
that calls cheme-as-code without the `cheme` CLI, for example one that checks a plant
whenever a file is saved ([ADR 0132](../adr/0132-a-stable-python-api-for-init-and-validate.md)).

```python
from chemeascode.api import init_plant, validate_plant

init_plant("plants/asu-1", "ASU-1")  # cheme init plants/asu-1 --name ASU-1
report = validate_plant("plants/asu-1")  # cheme validate --json, as a Report
if report.failed("error"):  # cheme validate's exit status 1
    for finding in report.findings:
        print(finding.format())
```

Import these names from `chemeascode.api` only. The modules behind it
(`chemeascode.templates.install`, `chemeascode.project.validate`, ...) are internal and may
move in any release.

## Functions

### `init_plant`

```python
init_plant(path: str | os.PathLike[str], name: str | None = None, *, force: bool = False) -> InitResult
```

Does what `cheme init PATH --name NAME [--force]` does. It writes the project template and the
bundled skills into `path`, creating the directory when it is missing. `plant.yaml` gets the
plant `name`, or the directory's name when `name` is `None` or `""`, and the `requires:` of
the running cheme-as-code. A file already there is kept unless `force` is true, and a locally
modified skill file is reported (`cheme.skill-modified`) either way. Like the CLI, it does
not run `git init` or `cheme git-setup`: the caller sets up git.

Returns an `InitResult`. Raises `FileExistsError` when `path` already holds a `plant.yaml`
and `force` is false. This differs from `cheme init`, which then fills in the template files
the repository lacks and keeps the rest; the API treats an existing plant as a mistake,
since it is for creating new repositories. It raises `NotADirectoryError` when `path` is a file, and `TypeError` for a `path`
or `name` of another type.

### `validate_plant`

```python
validate_plant(
    path: str | os.PathLike[str],
    files: Iterable[str | os.PathLike[str]] | None = None,
    *,
    generators: bool = True,
    ignore: Iterable[str] = (),
    only: Iterable[str] = (),
) -> Report
```

Does what `cheme validate [FILE...] [--skip-generators] [--ignore ...] [--only ...]` does,
and returns the `Report` the CLI prints. Its findings are those of `cheme validate --json`
for the same arguments.

- `path` is the repository's root, the directory that holds `plant.yaml`. Unlike the CLI, it
  does not search the parent directories.
- `files` limits the run to these files, and the cross-checks are then skipped. A relative
  path is taken from `path`, not from the working directory. `None` or an empty list
  validates the whole repository.
- `generators=True` (the CLI's default) runs the generator script of each generated sheet in
  a scratch copy to report `cheme.generated-sheet-drift`. `generators=False` is
  `--skip-generators`: no script of the plant runs, which a caller that validates on every
  save may prefer.
- `ignore` and `only` take rule ids or globs (`cheme.*-not-on-pid`), as `--ignore` and
  `--only` do.

When `plant.yaml` needs a newer cheme-as-code (`requires:`), the report holds only that
`cheme.version-required` error and nothing is checked; the CLI stops with exit status 2
there. Raises `FileNotFoundError` when `path` or one of `files` does not exist,
`NotADirectoryError` when `path` is a file, `NotAPlantRepository` when `path` holds no
`plant.yaml`, `ValueError` for a file outside the repository, and `TypeError` for arguments of
another type (a single string for `files`, `ignore` or `only` included).

## Types

### `Report`

| Field | Type | |
|---|---|---|
| `findings` | `list[Finding]` | every finding of the run, accepted ones included (at level `info`) |
| `files` | `list[str]` | the files checked, as paths from the repository root with `/` |
| `failed(fail_on="error")` | `bool` | whether any finding is at `fail_on` (`Level`) or above |

### `Finding`

| Field | Type | |
|---|---|---|
| `id` | `str` | the stable id `<file>#<rule>:<subject>`, the target of an `accept:` entry |
| `file` | `str` | the file, as a path from the repository root with `/` |
| `line` | `int \| None` | the line, where one is known |
| `level` | `Level` | `"error"`, `"warning"` or `"info"` |
| `rule` | `str` | the rule id, such as `cheme.line-not-on-pid` |
| `message` | `str` | what is wrong |
| `hint` | `str` | how to fix it, or `""` |
| `ids` | `list[str]` | the objects it is about (XML ids, tags), possibly empty |
| `accepted` | `str \| None` | the reason of the `accept:` entry that accepted it, or `None` |
| `format()` | `str` | the one line `cheme validate` prints for it |

### `InitResult`

| Field | Type | |
|---|---|---|
| `files` | `list[Path]` | every file written, as absolute paths |
| `findings` | `list[Finding]` | what `cheme init` prints about the directory (`cheme.skill-modified`) |

### `Level` and `NotAPlantRepository`

`Level` is `Literal["error", "warning", "info"]`. `NotAPlantRepository` is the exception
`validate_plant` raises for a directory without `plant.yaml`.

## Stability

`chemeascode.api` is part of cheme-as-code's public interface
([ADR 0032](../adr/0032-semantic-versioning-from-1-0-0.md)). Within one major version:

- the names above (`__all__`), the parameters of the two functions with their defaults, and
  the fields in the tables keep their names and types;
- a minor release may add a name, an optional keyword-only parameter, or a field;
- a name, parameter or field is removed, renamed or given another type only in a major
  release, after a minor release that deprecated it with a `DeprecationWarning` and a
  CHANGELOG entry.

Other attributes of these classes (`Report.compared`, `Report.to_json()`,
`Report.drawing_lines()`, `Finding.box`, `Finding.crop`, `Finding.key`, ...) exist, but they
are outside this contract and may change in a minor release. What the findings say is not
part of it either. A release may add rules, and so findings that a plant did not have before,
as `cheme validate` does. The order of the findings is not fixed. Rule ids are public, like
the CLI's (ADR 0032).

`tests/test_api.py` pins the names, signatures and fields, and fails when one of them
disappears or changes type.
