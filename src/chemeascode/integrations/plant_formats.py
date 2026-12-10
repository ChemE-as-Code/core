"""plant-formats: the shared ``pac/<name>/<x.y>`` file formats of ChemE-as-Code and Plant as Code.

The library (``plant_formats``, Apache-2.0) owns the formats: their models, the unit grammar
(UCUM with ``{g}``/``{a}`` pressures), references and the plant manifest. This module is the one
place cheme-as-code imports it, always inside a function, so that a plant without shared-format
files never loads it and behaves as before (ADR 0080).

What it offers:

- where a plant's shared manifest is (:func:`manifest_path`), and which other YAML files of a
  repository start with a ``schema: pac/...`` header (:func:`pac_documents`);
- plant-formats' own validation of a manifest or a document (:func:`validate`), with its
  findings turned into cheme-as-code findings (:func:`to_findings`): the rule ids
  (``pac.unit-legacy``, ``pac.ref-unresolved`` ...) and hints stay as plant-formats writes them;
- the unit grammar (:func:`legacy_unit`, :func:`unit_problem`) and the document check of a text
  (:func:`document_findings`) that ``cheme migrate --to plant-formats`` uses on what it writes.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from chemeascode.foundation.findings import Finding

#: The shared manifest: ``plant.yaml`` when that file is itself a ``pac/plant`` manifest (a plant
#: written only in the shared formats), else ``plant.pac.yaml`` beside cheme-as-code's own
#: ``plant.yaml`` (whose fields the strict ``pac/plant/0.1`` refuses; ADR 0080).
MANIFEST = "plant.pac.yaml"
PLANT_FILE = "plant.yaml"

#: A ``schema: pac/...`` header as the first key (quotes allowed).
_HEADER = re.compile(r"^schema:[ \t]*['\"]?pac/(?P<name>[a-z][a-z0-9-]*)/", re.MULTILINE)
#: How much of a file is read to find its header.
_HEAD_BYTES = 4096
#: Directories never searched for shared-format files.
_SKIP_DIRS = {".git", "build", "node_modules", ".venv", "__pycache__", ".claude"}


def header(text: str) -> str | None:
    """The format name of a ``schema: pac/<name>/...`` header in *text*, or None."""
    found = _HEADER.search(text)
    return found["name"] if found else None


def _head(path: Path) -> str:
    """The start of *path*, read on while it holds only comments (a long comment header before
    the ``schema:`` key)."""
    try:
        with path.open("rb") as handle:
            head = handle.read(_HEAD_BYTES)
            while len(head) % _HEAD_BYTES == 0 and head and _only_comments(head):
                more = handle.read(_HEAD_BYTES)
                if not more:
                    break
                head += more
            return head.decode("utf-8-sig", errors="replace")  # a byte order mark aside
    except OSError:
        return ""


def _only_comments(head: bytes) -> bool:
    """Whether every whole line of *head* is blank or a comment."""
    lines = head.split(b"\n")[:-1]  # the last may be cut short
    return all(not line.strip() or line.lstrip().startswith(b"#") for line in lines)


def manifest_path(root: Path) -> Path | None:
    """The plant's shared manifest under *root*, or None when it has none."""
    plant = root / PLANT_FILE
    if plant.is_file() and header(_head(plant)) == "plant":
        return plant
    beside = root / MANIFEST
    return beside if beside.is_file() else None


def _yaml_files(root: Path) -> Iterator[Path]:
    resolved = root.resolve()
    for path in sorted(root.rglob("*.y*ml")):
        if path.suffix not in (".yaml", ".yml") or path.name.endswith(".dexpi.yaml"):
            continue
        if any(part in _SKIP_DIRS for part in path.relative_to(root).parts[:-1]):
            continue
        if not path.resolve().is_relative_to(resolved):  # a symlink out: never opened
            continue
        yield path


def pac_documents(root: Path) -> list[Path]:
    """Every YAML file under *root* that starts with a ``schema: pac/...`` header (a DEXPI YAML
    file is pyDEXPI's, not a pac document, and is left out)."""
    return [path for path in _yaml_files(root) if header(_head(path)) is not None]


def declared_names(manifest: Path) -> list[str]:
    """The documents *manifest* declares, as written (relative to it; empty when it does not
    parse)."""
    import yaml

    try:
        data = yaml.safe_load(manifest.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return []
    documents = data.get("documents") if isinstance(data, dict) else None
    if not isinstance(documents, dict):
        return []
    return [str(rel) for rel in documents.values()]


def declared(manifest: Path) -> set[Path]:
    """The resolved paths of the documents *manifest* declares (empty when it does not parse)."""
    return {(manifest.parent / rel).resolve() for rel in declared_names(manifest)}


def validate(path: Path) -> list[Any]:
    """plant-formats' findings for one file: a manifest validates the whole plant it declares
    (every document, the references across them, the plant checks and its deviations)."""
    from plant_formats import validate_file

    return list(validate_file(path))


def document_findings(text: str, name: str) -> list[Any]:
    """plant-formats' findings for the text of one shared-format document."""
    from plant_formats import validate_text

    return list(validate_text(text, name))


def _relative(file: str, root: Path) -> str:
    path = Path(file)
    for base in (root, root.resolve()):
        try:
            return (
                (path if path.is_absolute() else Path.cwd() / path)
                .resolve()
                .relative_to(base.resolve())
                .as_posix()
            )
        except ValueError:
            continue
    return file


def to_findings(found: Iterable[Any], root: Path) -> list[Finding]:
    """plant-formats findings as cheme-as-code findings: the file relative to *root*, the rule id,
    level, message, ids and hint unchanged, and the data path as the key, so that a finding's id
    (``<file>#pac.<rule>:<path>``) survives edits that move lines."""
    converted = []
    # A message may quote a file by its absolute path: it names it relative to the root.
    import os

    prefixes = sorted(
        {f"{base}{sep}" for base in (root, root.resolve()) for sep in {os.sep, "/"}},
        key=len,
        reverse=True,
    )
    for finding in found:
        path = "/".join(map(str, getattr(finding, "path", ()) or ()))
        message = str(finding.message)
        for prefix in prefixes:
            message = message.replace(prefix, "")
        converted.append(
            Finding(
                _relative(str(finding.file), root),
                finding.level,
                finding.rule,
                message,
                line=finding.line or None,
                ids=list(finding.ids),
                hint=finding.hint,
                key=path,
            )
        )
    return converted


def legacy_unit(unit: str) -> str | None:
    """The UCUM code that replaces a spelling in use before the shared formats (``barg`` ->
    ``bar{g}``, ``°C`` -> ``Cel``), or None when *unit* is not one of them."""
    from plant_formats.units import legacy_replacement

    return legacy_replacement(unit)


def unit_problem(unit: str, dimension: str | None = None) -> str | None:
    """Why *unit* is not a UCUM code plant-formats reads (of *dimension*, when given), or None."""
    from plant_formats.units import UnitError, check, parse

    try:
        if dimension is None:
            parse(unit)
        else:
            check(unit, dimension)
    except UnitError as failure:
        return str(failure)
    return None


def format_version(name: str) -> str | None:
    """The newest version of format *name* this plant-formats reads (``pac/<name>/<version>``)."""
    from plant_formats.documents import formats

    versions = formats().get(name)
    if not versions:
        return None
    return max(versions, key=lambda v: tuple(int(p) for p in v.split(".")))


def version() -> str:
    """The installed plant-formats version."""
    import plant_formats

    return str(plant_formats.__version__)


def parse_unit(unit: str) -> tuple[Any | None, str | None]:
    """*unit* (a legacy spelling read as its UCUM code) as plant-formats' ``Unit``, with
    ``to_si`` and ``pressure_reference``; ``(None, why)`` when it is no unit plant-formats reads."""
    from plant_formats.units import UnitError, legacy_replacement, parse

    try:
        return parse(legacy_replacement(unit) or unit), None
    except UnitError as failure:
        return None, str(failure)


def unit_dimension(unit: Any) -> str | None:
    """The dimension of a parsed *unit* among those the lists use: ``pressure``,
    ``temperature``, ``length`` or ``mass``; None for any other."""
    from plant_formats.units import DIMENSIONS

    for name in ("pressure", "temperature", "length", "mass"):
        if DIMENSIONS[name] == unit.vector:
            return name
    return None


def validate_list_text(text: str, name: str) -> tuple[Any | None, list[Any]]:
    """A shared list's text parsed and checked by plant-formats alone (the file's own rules):
    its data (None when it has an error), and plant-formats' findings."""
    import yaml

    found = document_findings(text, name)
    if any(f.level == "error" for f in found):
        return None, found
    try:
        return yaml.safe_load(text) or {}, found
    except yaml.YAMLError:
        return None, found


def reference_resolver(root: Path) -> Any:
    """A function that reads a ``{ref: "<alias>#<path>"}`` of the plant at *root* against the
    documents its shared manifest declares (read once, inside the repository only), returning
    the value, or the reference itself when it does not resolve; None when the plant has no
    manifest."""
    import yaml

    manifest = manifest_path(root)
    if manifest is None:
        return None
    try:
        data = yaml.safe_load(manifest.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return None
    declared_docs = data.get("documents") if isinstance(data, dict) else None
    if not isinstance(declared_docs, dict):
        return None
    loaded: dict[str, Any] = {}
    base = root.resolve()

    def documents() -> dict[str, Any]:
        if not loaded:
            for alias, rel in declared_docs.items():
                path = (manifest.parent / str(rel)).resolve()
                if not path.is_relative_to(base) or not path.is_file():
                    continue
                try:
                    loaded[str(alias)] = yaml.safe_load(path.read_text(encoding="utf-8"))
                except (OSError, UnicodeDecodeError, yaml.YAMLError):
                    continue
        return loaded

    def resolve(text: str) -> Any:
        from plant_formats.refs import RefError
        from plant_formats.refs import resolve as resolve_ref

        try:
            return resolve_ref(text, documents())
        except RefError:
            return {"ref": text}

    return resolve


def format_schema(name: str) -> dict[str, Any] | None:
    """The JSON Schema of the newest version of format *name* (``equipment-list``), or None."""
    from plant_formats.documents import formats

    newest = format_version(name)
    if newest is None:
        return None
    return formats()[name][newest].model_json_schema(by_alias=True)
