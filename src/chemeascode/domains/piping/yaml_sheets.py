"""P&IDs in pyDEXPI's YAML notation: writing a DEXPI XML sheet as YAML and back (ADR 0080).

pyDEXPI owns the notation (``pydexpi.loaders.yaml_notation``): its spelling, the split into
``<stem>.dexpi.yaml`` (the conceptual model) and ``<stem>.drawing.dexpi.yaml`` (the drawing),
the ids it mints once for objects without one, and the reader's strictness. These functions only
call it through ``dexpi_io`` and check the round trip: the model read back from what was written
must equal the model it was written from under pyDEXPI's ``id_diff`` (no semantic, graphic or
metadata change), or the conversion is reported as not faithful.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from chemeascode.domains.piping import dexpi_io


@dataclass
class Conversion:
    """One sheet written in the other notation."""

    source: Path
    written: list[Path]
    #: What changed between the source model and the one read back, empty when faithful.
    differences: list[str] = field(default_factory=list)

    @property
    def faithful(self) -> bool:
        return not self.differences


def _differences(before: Any, after: Any) -> list[str]:
    """The kinds of change ``pydexpi.diff.id_diff`` finds between two models."""
    from pydexpi.diff import id_diff

    diff = id_diff(before, after)
    if not diff.has_changes:
        return []
    kinds = {
        "semantic": diff.has_semantic_changes,
        "graphic": diff.has_graphic_changes,
        "metadata": diff.has_metadata_changes,
    }
    return [f"{kind} changes" for kind, changed in kinds.items() if changed] or ["changes"]


def export_sheet(xml: Path, stem: Path | None = None) -> Conversion:
    """Write the DEXPI XML sheet *xml* to ``<stem>.dexpi.yaml`` and ``<stem>.drawing.dexpi.yaml``
    (default: beside it, ``pid/P-01.xml`` -> ``pid/P-01.dexpi.yaml``), and compare the model
    read back with the one written (the XML's, with ids minted for objects that have none; run
    ``cheme fmt`` first to give every object its readable id). Raises ``ValueError`` when
    pyDEXPI cannot load the XML."""
    target = stem if stem is not None else dexpi_io.yaml_stem(xml)
    files, before = dexpi_io.export_yaml(xml.read_bytes(), dexpi_io.yaml_stem(target))
    written = list(files)
    after = dexpi_io.load_file(written[0], strict=True).model
    return Conversion(xml, written, _differences(before, after))


def import_sheet(model: Path, output: Path | None = None) -> Conversion:
    """Write the YAML sheet *model* (with its drawing file) as DEXPI XML in ``cheme fmt``'s
    canonical form to *output* (default: beside it, ``pid/P-01.dexpi.yaml`` -> ``pid/P-01.xml``),
    and compare the model read back.
    Raises ``ValueError`` (with ``<file>:<line>:``) when the YAML does not load."""
    target = output if output is not None else dexpi_io.yaml_stem(model).with_suffix(".xml")
    from chemeascode.domains.piping.fmt import format_bytes

    loaded = dexpi_io.load_file(model, strict=True)
    content, _ = format_bytes(dexpi_io.dump(loaded.model, loaded.metadata))
    target.write_bytes(content)
    after = dexpi_io.load(content, strict=True).model
    return Conversion(model, [target], _differences(loaded.model, after))
