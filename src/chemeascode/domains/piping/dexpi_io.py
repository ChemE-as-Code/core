"""Loading and saving DEXPI models: where piping and project code turn sheet content into a
pyDEXPI model and back.

Two serializations: DEXPI XML, through pyDEXPI's public loader and serializer (:func:`load`,
:func:`dump`), and pyDEXPI's YAML notation (``<stem>.dexpi.yaml`` with
``<stem>.drawing.dexpi.yaml``; :func:`load_yaml`, :func:`export_yaml`, :func:`import_yaml`,
ADR 0080). Every model load and export in ``domains/piping`` and ``project`` goes through this
module; :func:`load_file` chooses the serialization by the file name.

Not covered, by design: code that works on the XML text itself (the canonical form in ``fmt``,
``show``, the git projection, the authoring API, source line numbers in findings) parses it with
lxml. ``domains/process/sheets.py`` writes and loads BFD/PFD sheets with pyDEXPI directly,
because ``process`` may not import ``piping``.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any


def load(content: bytes, *, strict: bool = True) -> Any:
    """pyDEXPI's load of a DEXPI XML document, with its report (``.model``, ``.report``).

    Raises what pyDEXPI raises for a document it cannot load: ``ValueError``, or
    ``pydexpi.loaders.compat.ConversionRefusedError`` for an older version it will not convert.
    """
    from pydexpi.loaders.public import load_xml_with_report

    return load_xml_with_report(content, strict=strict)


def dump(model: Any, metadata: Any = None) -> bytes:
    """*model* as DEXPI XML bytes; *metadata* (``DexpiXmlModelMetadata``) sets the exported
    model name and URI."""
    from pydexpi.loaders.xml_serializer import DexpiXmlSerializer

    return DexpiXmlSerializer(export_metadata=metadata).export_to_bytes(model)


# ---------------------------------------------------------------------------
# pyDEXPI's YAML notation (``<stem>.dexpi.yaml`` and ``<stem>.drawing.dexpi.yaml``, ADR 0080)
# ---------------------------------------------------------------------------

#: The file name ending of a model in pyDEXPI's YAML notation, and of the drawing beside it.
YAML_SUFFIX = ".dexpi.yaml"
DRAWING_SUFFIX = ".drawing.dexpi.yaml"

_LOCATED = re.compile(r"^(?P<file>.+?):(?P<line>\d+): (?P<message>.*)$", re.S)


def is_yaml(path: Path | str) -> bool:
    """Whether *path* is a model file in pyDEXPI's YAML notation (not its drawing file)."""
    name = Path(path).name
    return name.endswith(YAML_SUFFIX) and not name.endswith(DRAWING_SUFFIX)


def drawing_of(path: Path) -> Path:
    """The drawing file beside the YAML model file *path* (``P-01.drawing.dexpi.yaml``)."""
    return path.with_name(path.name[: -len(YAML_SUFFIX)] + DRAWING_SUFFIX)


def yaml_stem(path: Path) -> Path:
    """*path* without ``.dexpi.yaml`` (or without ``.xml``): the stem the two files share."""
    name = path.name
    for ending in (YAML_SUFFIX, ".xml"):
        if name.endswith(ending):
            return path.with_name(name[: -len(ending)])
    return path


def sheet_stem(path: Path | str) -> str:
    """The name a sheet file stands for, in either notation: ``pid/P-01.xml`` and
    ``pid/P-01.dexpi.yaml`` are both ``P-01``. Keys, findings and default sheet ids are built from
    it, so that converting a sheet's notation changes none of them (#484)."""
    return yaml_stem(Path(str(path).replace("\\", "/"))).name


def load_yaml(
    model: bytes | str,
    drawing: bytes | str | None = None,
    *,
    strict: bool = True,
    name: str = "<model>",
    drawing_name: str = "<drawing>",
) -> Any:
    """pyDEXPI's load of a model in its YAML notation (``.model``, ``.metadata``, ``.errors``).

    Raises ``ValueError`` (pyDEXPI's ``YamlNotationError``) for a file that is not the notation
    or a model that does not load; its message starts ``<file>:<line>:`` where pyDEXPI knows it.
    """
    from pydexpi.loaders.yaml_notation import load_yaml as load_notation

    def text(content: bytes | str) -> str:
        return content.decode("utf-8") if isinstance(content, bytes) else content

    return load_notation(
        text(model),
        None if drawing is None else text(drawing),
        strict=strict,
        model_source=name,
        drawing_source=drawing_name,
    )


def inside(path: Path, root: Path) -> bool:
    """Whether *path* (symlinks followed) lies inside *root* and outside its ``.git``."""
    try:
        relative = path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return not any(part.lower() == ".git" for part in relative.parts)


def drawing_root(path: Path) -> Path:
    """Where the drawing file of the model file *path* must lie: its plant repository, or,
    outside any, the model file's own directory."""
    from chemeascode.foundation.workspace import NotAPlantRepository, Workspace

    try:
        return Workspace.find(path.parent).root
    except (NotAPlantRepository, OSError, ValueError):
        return path.resolve().parent


def load_file(path: Path, *, strict: bool = True, within: Path | None = None) -> Any:
    """The model in the file *path*, DEXPI XML or pyDEXPI's YAML notation (with the drawing file
    beside it), with what the loader reported (``.model``, ``.errors``).

    A drawing file that lies outside *within* (default: :func:`drawing_root`), a symlink out
    say, is not read: ``ValueError``, naming the file by its name only."""
    if not is_yaml(path):
        return load(path.read_bytes(), strict=strict)
    drawing = drawing_of(path)
    root = within if within is not None else drawing_root(path)
    if drawing.is_file() and not inside(drawing, root):
        raise ValueError(f"{drawing.name}: the drawing file lies outside the repository; not read")
    return load_yaml(
        path.read_bytes(),
        drawing.read_bytes() if drawing.is_file() else None,
        strict=strict,
        name=str(path),
        drawing_name=str(drawing),
    )


def located(failure: Exception, default: str) -> tuple[str, int | None, str]:
    """``(file, line, message)`` of a pyDEXPI YAML error (``<file>:<line>: <message>``)."""
    match = _LOCATED.match(str(failure))
    if match is None:
        return default, None, str(failure)
    return match["file"], int(match["line"]), match["message"]


def export_yaml(content: bytes, stem: Path) -> tuple[tuple[Path, Path], Any]:
    """Write the DEXPI XML *content* in pyDEXPI's YAML notation to ``<stem>.dexpi.yaml`` and
    ``<stem>.drawing.dexpi.yaml`` (the ids it lacks minted once, the XML model name and URI
    kept); returns the two files and the model written (with the minted ids)."""
    from pydexpi.loaders.yaml_notation import load_xml_for_yaml, save_yaml

    loaded = load_xml_for_yaml(content, strict=True)
    return save_yaml(loaded.model, stem, loaded.metadata), loaded.model


def import_yaml(path: Path) -> bytes:
    """The model of the YAML file *path* (and its drawing) as DEXPI XML bytes."""
    loaded = load_file(path, strict=True)
    return dump(loaded.model, getattr(loaded, "metadata", None))


def yaml_id_lines(text: str) -> dict[str, int]:
    """The line of every object (a mapping with an ``id``) in a YAML notation file."""
    import yaml

    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    try:
        root = yaml.compose(text, Loader=loader)
    except yaml.YAMLError:
        return {}
    lines: dict[str, int] = {}
    stack = [root] if root is not None else []
    while stack:
        node = stack.pop()
        if isinstance(node, yaml.MappingNode):
            for key, value in node.value:
                if (
                    isinstance(key, yaml.ScalarNode)
                    and key.value == "id"
                    and isinstance(value, yaml.ScalarNode)
                ):
                    lines.setdefault(value.value, node.start_mark.line + 1)
                stack.append(value)
        elif isinstance(node, yaml.SequenceNode):
            stack.extend(node.value)
    return lines
