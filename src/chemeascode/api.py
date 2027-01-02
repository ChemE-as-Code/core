"""The Python API: create a plant repository and validate it, without the ``cheme`` CLI.

For applications that call cheme-as-code from Python, for example to create a plant
repository from the project template and check it whenever a file is saved::

    from chemeascode.api import init_plant, validate_plant

    init_plant("plants/asu-1", "ASU-1")
    report = validate_plant("plants/asu-1")
    if report.failed("error"):
        for finding in report.findings:
            print(finding.format())

``init_plant`` does what ``cheme init DIRECTORY --name NAME`` does, and ``validate_plant``
what ``cheme validate`` does, returning the report instead of printing it (ADR 0132,
``docs/reference/python-api.md``). Import from this module only: the modules behind it are
internal and may move in any release.

Stability
---------

The names in ``__all__`` and the fields below follow semantic versioning (ADR 0032): they stay
as documented in every minor and patch release of the current major version. A minor release
may add a name, an optional keyword-only parameter, or a field; none of these is removed,
renamed or given another type except in a major release, and only after a minor release that
deprecated it (a ``DeprecationWarning`` and a CHANGELOG entry).

- ``init_plant(path, name=None, *, force=False) -> InitResult``.
- ``validate_plant(path, files=None, *, generators=True, ignore=(), only=()) -> Report``.
- ``InitResult``: ``files`` (``list[Path]``), ``findings`` (``list[Finding]``).
- ``Report``: ``findings`` (``list[Finding]``), ``files`` (``list[str]``),
  ``failed(fail_on="error") -> bool``.
- ``Finding``: ``id`` (``str``), ``file`` (``str``), ``line`` (``int | None``), ``level``
  (``Level``), ``rule`` (``str``), ``message`` (``str``), ``hint`` (``str``), ``ids``
  (``list[str]``), ``accepted`` (``str | None``) and ``format() -> str``.
- ``Level``: ``"error"``, ``"warning"``, ``"info"``.
- ``NotAPlantRepository``: raised by ``validate_plant`` for a directory without ``plant.yaml``.

Other attributes of these classes (``Report.compared``, ``Report.to_json()``, ``Finding.box``,
...) are there but outside this contract. What the findings say is not part of it either: a
release may add rules (and so findings), as ``cheme validate`` does; rule ids follow ADR 0032.
``tests/test_api.py`` pins the contract.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from chemeascode.foundation.findings import Finding, Level
from chemeascode.foundation.workspace import PLANT_FILE, NotAPlantRepository, Workspace
from chemeascode.project.validate import Report

__all__ = [
    "Finding",
    "InitResult",
    "Level",
    "NotAPlantRepository",
    "Report",
    "init_plant",
    "validate_plant",
]

PathLike = str | os.PathLike[str]


@dataclass
class InitResult:
    """What :func:`init_plant` did."""

    #: Every file written, as absolute paths.
    files: list[Path] = field(default_factory=list)
    #: Warnings about the directory as it was (``cheme.skill-modified``: an installed skill file
    #: changed locally, kept, or replaced when *force*), as ``cheme init`` prints them.
    findings: list[Finding] = field(default_factory=list)


def _directory(path: PathLike) -> Path:
    if not isinstance(path, (str, os.PathLike)):
        raise TypeError(f"path must be a str or os.PathLike, not {type(path).__name__}")
    return Path(os.fspath(path)).expanduser().resolve()


def init_plant(path: PathLike, name: str | None = None, *, force: bool = False) -> InitResult:
    """Create a plant repository in *path* from the project template, as ``cheme init`` does.

    Writes the template's folders and files (``plant.yaml`` with the plant *name* and the
    ``requires:`` of the running cheme-as-code, the lists, schemas, checks, CI workflow) and the
    bundled skills into ``.claude/skills/``. *path* is created when missing; a file already
    there is kept, unless *force*. It does not run ``git init`` or ``cheme git-setup``.

    Args:
        path: the directory of the new repository.
        name: the plant's name in ``plant.yaml``; ``None`` or ``""`` is the directory's name.
        force: overwrite existing files, a locally modified skill included (still reported).

    Returns:
        The files written and the findings ``cheme init`` prints.

    Raises:
        FileExistsError: *path* holds a ``plant.yaml`` already and *force* is false.
        NotADirectoryError: *path* exists and is not a directory.
        TypeError: *path* is not a path, or *name* not a string.
    """
    from chemeascode.templates.install import init, modified_finding, skill_status

    target = _directory(path)
    if name is not None and not isinstance(name, str):
        raise TypeError(f"name must be a str or None, not {type(name).__name__}")
    if target.exists() and not target.is_dir():
        raise NotADirectoryError(f"{target} exists and is not a directory")
    if (target / PLANT_FILE).exists() and not force:
        raise FileExistsError(f"{target / PLANT_FILE} exists; pass force=True to overwrite")
    modified = [s for s in skill_status(target) if s.state == "modified"]
    written = init(target, name or target.name, force=force)
    return InitResult(
        files=written, findings=[modified_finding(item, replaced=force) for item in modified]
    )


def validate_plant(
    path: PathLike,
    files: Iterable[PathLike] | None = None,
    *,
    generators: bool = True,
    ignore: Iterable[str] = (),
    only: Iterable[str] = (),
) -> Report:
    """Validate the plant repository at *path*, as ``cheme validate`` does.

    Every P&ID, BFD/PFD and list, and the lists against the sheets. The findings are those
    ``cheme validate --json`` reports for the same arguments; ``report.failed("error")`` is its
    exit status 1.

    Args:
        path: the repository's root, the directory holding ``plant.yaml`` (not searched
            upwards, unlike the CLI).
        files: only these files (cross-checks then skipped), as ``cheme validate FILE...``;
            a relative path is taken from *path*, not from the working directory. ``None``
            or an empty list validates the whole repository.
        generators: run the generator script of each generated sheet (``plant.yaml``
            ``generator:``) in a scratch copy to report ``cheme.generated-sheet-drift``, as the
            CLI does by default. ``False`` is ``--skip-generators``: no script of the plant runs.
        ignore: leave out these rules (ids or globs, or several separated by commas), as
            ``--ignore``.
        only: report only these rules, as ``--only``.

    Returns:
        The report. When ``plant.yaml`` names a newer cheme-as-code (``requires:``), it holds
        only that ``cheme.version-required`` error and nothing was checked, where the CLI
        stops with exit status 2.

    Raises:
        FileNotFoundError: *path*, or one of *files*, does not exist.
        NotADirectoryError: *path* is not a directory.
        NotAPlantRepository: *path* holds no ``plant.yaml``.
        ValueError: one of *files* lies outside the repository.
        TypeError: *path* or one of *files* is not a path.
    """
    from chemeascode.foundation.workspace import requirement_finding
    from chemeascode.project.validate import validate_workspace

    root = _directory(path)
    if not root.exists():
        raise FileNotFoundError(f"{root} does not exist")
    if not root.is_dir():
        raise NotADirectoryError(f"{root} is not a directory")
    if not (root / PLANT_FILE).is_file():
        raise NotAPlantRepository(f"No {PLANT_FILE} in {root}.")
    if isinstance(ignore, str) or isinstance(only, str):
        raise TypeError("ignore and only take an iterable of rule patterns, not one string")
    workspace = Workspace(root)
    selected = None
    if files is not None:
        if isinstance(files, (str, os.PathLike)):
            raise TypeError("files takes an iterable of paths, not one path")
        selected = []
        for file in files:
            if not isinstance(file, (str, os.PathLike)):
                raise TypeError(f"files must be paths, not {type(file).__name__}")
            candidate = root / Path(os.fspath(file)).expanduser()
            if not candidate.exists():
                raise FileNotFoundError(f"{candidate}: no such file")
            if not workspace.contains(candidate):
                raise ValueError(f"{candidate} is not in the plant at {root}")
            selected.append(candidate.resolve())
    blocking = requirement_finding(root)
    if blocking is not None:
        return Report(findings=[blocking])
    report = validate_workspace(workspace, selected or None, generators=generators)
    return report.filter_rules(ignore, only)
