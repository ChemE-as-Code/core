"""The plan of ``cheme migrate --to plant-formats`` for one plant repository (ADR 0080).

What it does, in this order:

1. **The design basis in place** (``design_basis``): units out of key names, legacy unit
   spellings to UCUM, compositions keyed by component ids, provenance from the file's markers;
   comments and layout kept. cheme-as-code reads the result as before.
2. **The lists in place** (``lists``, ADR 0095): the equipment, line, instrument and
   special-item lists rewritten in the shared format at their own paths; they are the source
   cheme-as-code reads from then on, exactly as before. ADR 0080's derived copies of them in
   ``pac/`` are removed. All or none: a list that does not read keeps every list as it is.
3. **Derived shared documents** in ``pac/`` (``documents``): ``pac/components`` from the
   materials, ``pac/simulation-basis`` from the simulation and the flowsheet's cases and units.
   cheme-as-code's tools keep reading their own files; each derived document records its
   sources' fingerprints.
4. **The shared manifest** ``plant.pac.yaml``: every document above, the P&IDs in pyDEXPI's
   YAML notation (``cheme pid yaml export`` writes them), and their order.

Every document it writes is checked with plant-formats first; one that does not pass is not
written (``cheme.migrate-invalid``). What it leaves as it is, it reports: units it does not read
from a key, values it will not attribute, fields without a shared place, other files that still
spell units the old way, P&IDs still in DEXPI XML.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from chemeascode.foundation.workspace import PLANT_FILE, Workspace
from chemeascode.project.pac_migration import design_basis, documents, lists
from chemeascode.project.pac_migration.common import (
    INVALID,
    NOTE,
    UNCONVERTED,
    Change,
    Migration,
    finding,
    legacy_unit,
    scalar,
)

MANIFEST = "plant.pac.yaml"

#: Aliases of the documents, upstream first (references may only point upstream).
_ALIASES = (
    ("components", documents.COMPONENTS),
    ("design_basis", design_basis.FILE),
    ("simulation_basis", documents.SIMULATION),
)

_UNIT_VALUE = re.compile(
    r"""\bunit:[ \t]*(?P<q>["']?)(?P<unit>[^"',}\s#][^"',}#\n]*?)(?P=q)[ \t]*[,}\n#]"""
)


def _sheet_alias(path: str) -> str:
    stem = Path(path).name.removesuffix(".dexpi.yaml")
    return "pid_" + re.sub(r"[^a-z0-9]+", "_", stem.lower()).strip("_")


def _pid_sheets(workspace: Workspace) -> tuple[list[str], list[str]]:
    """The YAML and the XML P&ID sheets of *workspace*, relative to its root."""
    from chemeascode.domains.piping.dexpi_io import is_yaml

    yaml_sheets, xml_sheets = [], []
    try:
        files = workspace.pid_files()
    except (OSError, ValueError, yaml.YAMLError):
        return [], []
    for path in files:
        if not path.is_file():
            continue
        (yaml_sheets if is_yaml(path) else xml_sheets).append(workspace.relative(path))
    return yaml_sheets, xml_sheets


def manifest_text(name: str, aliases: list[tuple[str, str]]) -> str:
    """``plant.pac.yaml`` declaring *aliases* (alias, path) in that order."""
    lines = [
        f"# The shared manifest (pac/plant/0.1) of {name}, written by `cheme migrate --to",
        "# plant-formats`. cheme-as-code's own manifest stays plant.yaml: the strict pac/plant",
        "# refuses its fields, so the two are separate files for now (ADR 0080 of cheme-as-code).",
        "# Validate the shared documents with `plant-formats validate plant.pac.yaml`; `cheme",
        "# validate` runs the same checks before its own.",
        "schema: pac/plant/0.1",
        f"name: {scalar(name)}",
        "documents:",
        *(f"  {alias}: {path}" for alias, path in aliases),
        "# Upstream first: a reference may only point to its own or an earlier document.",
        f"order: [{', '.join(alias for alias, _ in aliases)}]",
    ]
    return "\n".join(lines) + "\n"


def _legacy_units(root: Path, skip: set[str]) -> list[Any]:
    """An info finding per cheme-as-code YAML file that still spells units the old way."""
    found = []
    candidates = sorted(
        p
        for pattern in ("*/*.yaml", "*/*/*.yaml")
        for p in root.glob(pattern)
        if not p.name.endswith(".dexpi.yaml")
    )
    for path in candidates:
        name = path.relative_to(root).as_posix()
        if name in skip or name.startswith((f"{documents.DIRECTORY}/", "build/", ".")):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        spellings: dict[str, int] = {}
        for match in _UNIT_VALUE.finditer(text):
            unit = match["unit"].strip()
            if legacy_unit(unit):
                spellings[unit] = spellings.get(unit, 0) + 1
        if spellings:
            listed = ", ".join(f"{u} ({n})" for u, n in sorted(spellings.items()))
            found.append(
                finding(
                    name,
                    "info",
                    NOTE,
                    f"legacy unit spellings left as they are: {listed}; cheme-as-code reads "
                    "this file in its own notation",
                    hint="they move with the file to its shared format (ADR 0080 follow-ups)",
                )
            )
    return found


#: The cheme-as-code file each derived document is made from.
_SOURCES = {
    documents.COMPONENTS: documents.MATERIALS_FILE,
    documents.SIMULATION: documents.SIMULATION_FILE,
}


def _source_line(root: Path, source: str, ids: list[str]) -> int | None:
    """The first line of *source* that names one of *ids* (a tag, an id), or None."""
    try:
        lines = (root / source).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    # where it is an entry's own tag, number or id first, then anywhere
    for pattern in (r"\b(?:tag|number|id):\s*[\"']?{}(?![\w-])", r"(?<![\w-]){}(?![\w-])"):
        for number, text in enumerate(lines, 1):
            if any(re.search(pattern.format(re.escape(i)), text) for i in ids if i):
                return number
    return None


#: What to do about an error plant-formats finds in the migrated plant, by its rule.
_HINTS = {
    "pac.tag-duplicate": "two objects with one tag: rename one",
    "pac.component-unknown": "name a component of process/materials.yaml by its id",
    "pac.yaml-syntax": "fix the YAML of the file plant-formats names",
    "pac.ref-unresolved": "make the reference name an object of the document it points to",
}


def _scratch_errors(
    root: Path, workspace: Workspace, files: dict[str, str | None], copy: Path
) -> dict[tuple[str, str, str], Any]:
    """plant-formats' errors on a scratch copy of the plant at *copy*: each name of *files* with
    its planned text, or (None) as the plant has it now; by ``(file, rule, data path)``."""
    import shutil

    from chemeascode.integrations.plant_formats import to_findings, validate

    for name, text in files.items():
        names = [name]
        if name.endswith(".dexpi.yaml"):
            names.append(name[: -len(".dexpi.yaml")] + ".drawing.dexpi.yaml")
        for each in names:
            target = copy / each
            target.parent.mkdir(parents=True, exist_ok=True)
            if each == name and text is not None:
                target.write_text(text, encoding="utf-8", newline="\n")
                continue
            # by the name the plant gives it: a symlink in the repository is copied as what it
            # names, at its own name
            path = root / each
            if path.is_file() and workspace.contains(path):  # never one from outside
                shutil.copyfile(path, target)
    return {
        (f.file, f.rule, f.key): f
        for f in to_findings(validate(copy / MANIFEST), copy)
        if f.level == "error"
    }


def _posix_paths(message: str) -> str:
    """*message* with the file paths plant-formats names in the platform's form (``pid\\x.yaml``
    on Windows) written with ``/``, as cheme-as-code names files."""
    return re.sub(
        r"[\w.-]+(?:\\[\w.-]+)+\.(?:ya?ml|xml|json)\b",
        lambda m: m.group().replace("\\", "/"),
        message,
    )


def _in_sources(message: str) -> str:
    """*message* with each derived document (and its line, which does not exist yet) named by
    the cheme-as-code file it is made from."""
    message = _posix_paths(message)
    return re.sub(
        r"\b(pac/[\w-]+\.yaml)(?::\d+)?",
        lambda m: _SOURCES.get(m.group(1), m.group(1)),
        message,
    )


def _plant_check(root: Path, workspace: Workspace, changes: list[Change], paths: list[str]):
    """plant-formats on the manifest as the migration would leave the plant: the planned files
    and the documents the manifest declares, in a scratch copy. Its checks across documents (a
    tag of a line and of an item alike, a reference into another document) are what checking
    each document alone does not see. An error the plant as it is (under the same manifest)
    has too is not the migration's and refuses nothing; every new one is refused on the source
    it comes from: the migration does not turn a plant that validates into one that does not."""
    import tempfile

    planned = {change.name: change.after for change in changes if not change.removes}
    if MANIFEST not in planned:
        return []
    names = {*paths, *planned}
    with tempfile.TemporaryDirectory(prefix="cheme-migrate-") as scratch:
        after = _scratch_errors(
            root, workspace, {n: planned.get(n) for n in names}, Path(scratch) / "after"
        )
        if not after:
            return []
        before = _scratch_errors(
            root,
            workspace,
            {n: planned[n] if n == MANIFEST else None for n in names},
            Path(scratch) / "before",
        )
    # a list rewritten in place: its lines in a message are of a text not written yet
    moved = {c.name for c in changes if c.after is not None and c.before is not None}
    moved &= set(lists.ALIASES_BY_FILE)
    refusals = []
    for key, problem in after.items():
        if key in before:
            continue
        source = _SOURCES.get(problem.file, problem.file)
        message = _in_sources(problem.message)
        for name in moved:
            message = re.sub(rf"\b{re.escape(name)}:\d+", name, message)
        # the shared ids (ln_a_201) are made up; the tags the message names are not
        tags = re.findall(r"\b[A-Z][A-Z0-9]*-[A-Z0-9-]*\d", problem.message)
        refusals.append(
            finding(
                source,
                "error",
                UNCONVERTED,
                f"plant-formats would refuse the migrated plant: {problem.rule}: " + message,
                line=_source_line(root, source, [*tags, *problem.ids])
                if source != problem.file or source in moved
                else problem.line,
                ids=problem.ids,
                key=f"{problem.rule}:{problem.key}",
                hint=f"{_HINTS.get(problem.rule, problem.hint or 'correct it')} in {source}, "
                "then migrate again; nothing is written until then",
            )
        )
    return refusals


def plan_migration(root: Path) -> Migration:
    """The migration of the plant repository at *root* to the shared formats; nothing is
    written (``Migration.write`` does)."""
    from chemeascode.integrations.plant_formats import document_findings, to_findings

    workspace = Workspace(root)
    migration = Migration(root)
    ids = documents.component_ids(root)
    change, found = design_basis.migrate_design_basis(root, ids)
    migration.findings += found
    if change is not None:
        migration.changes.append(change)

    # the lists, rewritten in place as the shared source (ADR 0095)
    list_changes, found, shared_lists = lists.migrate_lists(root)
    migration.findings += found
    for change in list_changes:
        if change.after is not None:
            problems = list(to_findings(document_findings(change.after, change.name), root))
            if any(f.level == "error" for f in problems):
                migration.findings += problems
                migration.findings.append(
                    finding(
                        change.name,
                        "error",
                        INVALID,
                        "not written: plant-formats finds errors in its shared form",
                        hint="report this as a bug of cheme migrate",
                    )
                )
                continue
            migration.findings += problems
        migration.changes.append(change)
    migration.findings += lists.affected(root, [c.name for c in list_changes])

    texts, found, _ = documents.derived(root)
    migration.findings += found
    written: list[str] = []
    for name, text in texts:
        problems = list(to_findings(document_findings(text, name), root))
        errors = [f for f in problems if f.level == "error"]
        if errors:
            migration.findings += problems
            migration.findings.append(
                finding(
                    name,
                    "error",
                    INVALID,
                    f"not written: plant-formats finds {len(errors)} error(s) in it",
                    hint="report this as a bug of cheme migrate",
                )
            )
            continue
        migration.findings += problems
        written.append(name)
        path = root / name
        before = path.read_text(encoding="utf-8") if path.is_file() else None
        if before != text:
            migration.changes.append(Change(path, name, text, before, "derived shared document"))

    yaml_sheets, xml_sheets = _pid_sheets(workspace)
    if xml_sheets:
        migration.findings.append(
            finding(
                PLANT_FILE,
                "info",
                NOTE,
                f"{len(xml_sheets)} P&ID sheet(s) in DEXPI XML: " + ", ".join(xml_sheets),
                hint="`cheme pid yaml export SHEET...` writes them in pyDEXPI's YAML "
                "notation; point plant.yaml's sheets at the .dexpi.yaml files, then run the "
                "migration again to declare them",
            )
        )
    aliases = [
        (a, p)
        for a, p in _ALIASES
        if p in written or (root / p).is_file() and p == design_basis.FILE
    ]
    aliases += [(_sheet_alias(p), p) for p in yaml_sheets]
    aliases += list(shared_lists.items())
    if aliases:
        try:
            name = str(workspace.config().name or root.name)
        except Exception:  # noqa: BLE001 - plant.yaml problems are validate's to report
            name = root.name
        text = manifest_text(name, aliases)
        path = root / MANIFEST
        before = path.read_text(encoding="utf-8") if path.is_file() else None
        if before != text:
            migration.changes.append(Change(path, MANIFEST, text, before, "shared manifest"))
        if not migration.refused:
            planned = [*migration.changes]
            if before == text:  # the manifest stays: check the plant it declares all the same
                planned.append(Change(path, MANIFEST, text, before, "shared manifest"))
            migration.findings += _plant_check(root, workspace, planned, [p for _, p in aliases])
    migration.findings += _legacy_units(root, {c.name for c in migration.changes})
    return migration
