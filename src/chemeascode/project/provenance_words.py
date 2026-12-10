"""Plant as Code's provenance word ``estimated`` in cheme-as-code's own files (ADR 0096).

cheme reads ``estimated`` as ``assumed`` (:data:`~chemeascode.foundation.schema_base.Provenance`),
so a value copied from a Plant as Code file loads; ``cheme validate`` names each one
(``cheme.provenance-estimated``, a warning) so that it is written in the shared vocabulary. The
LCA files are left out: an LCA exchange's ``provenance`` has ``estimated`` of its own
(``ExchangeProvenance``), and so are the shared-format documents (``pac/...``), which
plant-formats checks.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml

from chemeascode.foundation.findings import Finding
from chemeascode.foundation.workspace import Workspace
from chemeascode.foundation.yamlsource import _compose

#: Directories whose ``provenance`` is not cheme's design vocabulary.
_SKIPPED = {"lca", "pac", "node_modules"}
_PAC_DOCUMENT = re.compile(r"^schema:[ \t]*['\"]?pac/", re.MULTILINE)


def _estimated(node: Any, loc: list[Any]) -> Iterator[tuple[list[Any], int]]:
    if isinstance(node, yaml.MappingNode):
        for key, value in node.value:
            step = key.value if isinstance(key, yaml.ScalarNode) else "?"
            if step == "provenance" and isinstance(value, yaml.ScalarNode):
                if value.value == "estimated":
                    yield [*loc, step], value.start_mark.line + 1
            else:
                yield from _estimated(value, [*loc, step])
    elif isinstance(node, yaml.SequenceNode):
        for index, value in enumerate(node.value):
            yield from _estimated(value, [*loc, index])


def estimated_provenance_findings(workspace: Workspace, targets: set[Path] | None) -> list[Finding]:
    """``cheme.provenance-estimated`` (warning): a ``provenance: estimated`` in a YAML file of
    the plant outside ``lca/`` and the shared-format documents; *targets* limits the files."""
    root = workspace.root
    inside = root.resolve()
    found: list[Finding] = []
    for path in sorted([*root.rglob("*.yaml"), *root.rglob("*.yml")]):
        relative = path.relative_to(root)
        if any(part in _SKIPPED or part.startswith(".") for part in relative.parts[:-1]):
            continue
        if not path.resolve().is_relative_to(inside):  # a link out of the repository
            continue
        if targets is not None and path.resolve() not in targets:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if "estimated" not in text or _PAC_DOCUMENT.search(text):
            continue
        name = relative.as_posix()
        found += [
            Finding(
                name,
                "warning",
                "cheme.provenance-estimated",
                f"{'.'.join(map(str, loc))}: provenance estimated is Plant as Code's word; "
                "cheme reads it as assumed",
                line=line,
                hint="write provenance: assumed, origin: estimate (docs/framework/contract.md)",
            )
            for loc, line in _estimated(_compose(path), [])
        ]
    return found
