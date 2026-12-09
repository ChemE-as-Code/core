"""The shared plant formats in ``cheme validate``: plant-formats' checks before cheme-as-code's.

A plant repository takes part in the shared formats (``pac/<name>/<x.y>``, ADR 0080) in one of
three ways, and each is checked by plant-formats itself, not by a second implementation here:

- a shared manifest (``plant.pac.yaml`` beside cheme-as-code's ``plant.yaml``, or a ``plant.yaml``
  that is itself ``pac/plant``): the whole plant it declares, its references and plant checks;
- a YAML file with a ``schema: pac/...`` header that no manifest declares: that file alone;
- a document ``cheme migrate --to plant-formats`` derived from cheme-as-code's files (its
  ``# cheme-derived-from:`` lines): reported ``cheme.pac-derived-outdated`` once a source changed.

A plant with none of these is not touched: plant-formats is not even imported.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from chemeascode.foundation.findings import Finding
from chemeascode.foundation.workspace import Workspace

#: The comment line a derived document records each source with.
DERIVED_FROM = "# cheme-derived-from:"
_DERIVED = re.compile(r"^# cheme-derived-from:[ \t]+(?P<path>\S+)[ \t]+(?P<fp>sha256:[0-9a-f]+)")


@dataclass
class SharedFormats:
    """What the shared-format checks found and read."""

    findings: list[Finding] = field(default_factory=list)
    #: The files read, relative to the root.
    files: list[str] = field(default_factory=list)
    #: The manifest, relative to the root, when there is one.
    manifest: str | None = None


def derived_sources(text: str) -> list[tuple[str, str, int]]:
    """``(path, fingerprint, line)`` of every ``# cheme-derived-from:`` line in *text*."""
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        match = _DERIVED.match(line)
        if match:
            found.append((match["path"], match["fp"], number))
        elif line.strip() and not line.startswith("#"):
            break  # the sources are recorded in the header comment only
    return found


def _derived_findings(workspace: Workspace, path: Path, name: str) -> list[Finding]:
    from chemeascode.foundation.provenance import file_fingerprint

    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    findings = []
    for source, recorded, line in derived_sources(text):
        source_path = workspace.root / source
        if not workspace.contains(source_path) or not source_path.is_file():
            findings.append(
                Finding(
                    name,
                    "warning",
                    "cheme.pac-derived-outdated",
                    f"derived from {source}, which no longer exists",
                    line=line,
                    ids=[source],
                    hint="run `cheme migrate --to plant-formats --write` again, or remove "
                    "the derived document",
                )
            )
        elif file_fingerprint(source_path) != recorded:
            findings.append(
                Finding(
                    name,
                    "warning",
                    "cheme.pac-derived-outdated",
                    f"{source} changed since this document was derived from it",
                    line=line,
                    ids=[source],
                    hint="run `cheme migrate --to plant-formats --write` to derive it again; "
                    "edit the source, not this file",
                )
            )
    return findings


def _manifest_findings(workspace: Workspace, manifest: Path) -> list[Finding]:
    """plant-formats on *manifest*: the whole plant it declares. A declared file (or a YAML
    sheet's drawing file) that lies outside the repository is never handed to it: it is
    reported, and plant-formats checks a scratch copy of the plant without it."""
    import shutil
    import tempfile

    from chemeascode.integrations import plant_formats

    root = workspace.root
    files = []
    for name in plant_formats.declared_names(manifest):
        path = manifest.parent / name
        files.append(path)
        if name.endswith(".dexpi.yaml"):
            files.append(path.with_name(path.name[: -len(".dexpi.yaml")] + ".drawing.dexpi.yaml"))
    outside = [p for p in [manifest, *files] if p.exists() and not workspace.contains(p)]
    if not outside and workspace.contains(manifest):
        return plant_formats.to_findings(plant_formats.validate(manifest), root)
    found = [
        Finding(
            _name_in(workspace, path),
            "error",
            "cheme.sheet-outside-repo",
            f"{_name_in(workspace, path)} is outside the repository; it is not read",
            hint="keep the plant's documents in the repository",
        )
        for path in outside
    ]
    if not workspace.contains(manifest):
        return found
    with tempfile.TemporaryDirectory(prefix="cheme-pac-") as scratch:
        copy = Path(scratch)
        for path in [manifest, *files]:
            if path.is_file() and workspace.contains(path):
                target = copy / _name_in(workspace, path)  # its own name, not a symlink's target
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
        found += plant_formats.to_findings(
            plant_formats.validate(copy / _name_in(workspace, manifest)), copy
        )
    return found


def _name_in(workspace: Workspace, path: Path) -> str:
    """*path* relative to the root without following a symlink out of it."""
    try:
        return path.relative_to(workspace.root).as_posix()
    except ValueError:
        return path.name


def shared_format_findings(
    workspace: Workspace, targets: Iterable[Path] | None = None
) -> SharedFormats:
    """plant-formats' findings for the shared-format files of *workspace* (all of them, or those
    of *targets*), and ``cheme.pac-derived-outdated`` for derived documents whose sources
    changed. Nothing is imported or read beyond a header check when there are none."""
    from chemeascode.integrations import plant_formats

    result = SharedFormats()
    root = workspace.root
    wanted = None if targets is None else {p.resolve() for p in targets}
    manifest = plant_formats.manifest_path(root)
    documents = plant_formats.pac_documents(root)
    if manifest is None and not documents:
        return result
    covered: set[Path] = set()
    if manifest is not None and (wanted is None or manifest.resolve() in wanted):
        result.manifest = workspace.relative(manifest)
        result.files.append(result.manifest)
        result.findings += _manifest_findings(workspace, manifest)
        covered = plant_formats.declared(manifest) | {manifest.resolve()}
        result.files += sorted(workspace.relative(p) for p in covered if p != manifest.resolve())
    for path in documents:
        resolved = path.resolve()
        if wanted is not None and resolved not in wanted:
            continue
        name = workspace.relative(path)
        if resolved not in covered:
            result.files.append(name)
            result.findings += plant_formats.to_findings(plant_formats.validate(path), root)
        result.findings += _derived_findings(workspace, path, name)
    return result
