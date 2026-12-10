"""The one way to read a plant's equipment, line, instrument and special-item lists (ADR 0095).

Each list is at its conventional path (``LIST_FILES``) in one of two formats, told by its
``schema:`` header: cheme-as-code's own (``cheme/<kind>/v1``, or no header), or the shared format
of ChemE-as-Code and Plant as Code (``pac/equipment-list/0.2``, ``pac/line-list/0.2``,
``pac/instrument-list/0.1``, ``pac/special-item-list/0.1``). Either way the tools get
cheme-as-code's models (``EquipmentList``, ``LineList``, ``InstrumentList``, ``PipingItemList``):
a shared list is mapped to them by :mod:`chemeascode.integrations.shared_lists`, exactly for every
value cheme-as-code writes, and with a finding for a value it cannot read.

:func:`read_lists` works on texts, so a plant on disk (``Workspace.read_lists``) and a git
revision (``cheme serve``) read the same way.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import yaml

from chemeascode.foundation.findings import Finding

#: The list kinds that may be written in a shared format.
SHARED_KINDS = ("equipment", "lines", "instruments", "piping_items")
#: The shared format of each kind, and the key of its entries.
SHARED_FORMATS = {
    "equipment": ("equipment-list", "equipment"),
    "lines": ("line-list", "lines"),
    "instruments": ("instrument-list", "instruments"),
    "piping_items": ("special-item-list", "special_items"),
}
#: A value of a shared list cheme-as-code could not read (a unit, a reference, an id, an
#: ``x-cheme`` value the shared field contradicts).
VALUE_RULE = "cheme.shared-list-value"
#: A shared list, entry or value cheme-as-code has no place for (a field it requires is
#: missing; a lower design temperature beside the upper, a support type it lacks, a key it
#: does not read).
UNREAD_RULE = "cheme.shared-list-unread"

_HEADER = re.compile(r"^\ufeff?schema:[ \t]*['\"]?pac/(?P<name>[a-z][a-z0-9-]*)/", re.MULTILINE)


def shared_format(text: str | None) -> str | None:
    """The shared format a list text's top-level ``schema: pac/<name>/...`` key names, or None.
    The whole text is searched: a top-level key starts its line, however long the comments
    above it."""
    if not text:
        return None
    found = _HEADER.search(text)
    return found["name"] if found else None


def is_shared(kind: str, text: str | None) -> bool:
    """Whether *text*, the list of *kind*, is written in its shared format."""
    return kind in SHARED_FORMATS and shared_format(text) == SHARED_FORMATS[kind][0]


def entries_key(kind: str, text: str | None) -> str:
    """The top-level key of the entries of the list *text* of *kind* (for their lines)."""
    if is_shared(kind, text):
        return SHARED_FORMATS[kind][1]
    return kind


@dataclass
class ListRead:
    """One list read: cheme-as-code's model (None when it is not read) and the findings."""

    model: Any = None
    findings: list[Finding] = field(default_factory=list)
    shared: bool = False


#: Recent reads of the shared lists by their texts: the lists are read many times per command.
_CACHE: dict[Any, dict[str, ListRead]] = {}


def read_lists(
    texts: Mapping[str, tuple[str, str] | None],
    kinds: tuple[str, ...] | None = None,
    resolve: Callable[[str], Any] | None = None,
) -> dict[str, ListRead]:
    """The lists of *kinds* (default: every kind of *texts*) read as cheme-as-code's models.

    *texts* maps a kind to ``(file name, text)`` or None (the plant has no such list); every
    shared list among them is read, since a line's ends name the ids of the others. *resolve*
    reads a ``{ref}`` of a shared list (None: no reference resolves).
    """
    kinds = tuple(kinds or texts)
    key = (tuple(sorted((k, v) for k, v in texts.items() if v is not None)), kinds, resolve is None)
    cached = _CACHE.get(key) if resolve is None else None
    if cached is None:
        cached = _read(texts, kinds, resolve)
        if resolve is None:
            if len(_CACHE) > 16:
                _CACHE.clear()
            _CACHE[key] = cached
    return {
        kind: ListRead(
            read.model.model_copy(deep=True) if read.model is not None else None,
            list(read.findings),
            read.shared,
        )
        for kind, read in cached.items()
    }


def _read(
    texts: Mapping[str, tuple[str, str] | None],
    kinds: tuple[str, ...],
    resolve: Callable[[str], Any] | None,
) -> dict[str, ListRead]:
    from chemeascode.schemas import LIST_SCHEMAS

    out: dict[str, ListRead] = {}
    shared = {
        kind: value
        for kind, value in texts.items()
        if value is not None and is_shared(kind, value[1])
    }
    if shared:
        out.update(_read_shared(shared, kinds, resolve, LIST_SCHEMAS))
    for kind in kinds:
        value = texts.get(kind)
        if value is None or kind in shared:
            continue
        out[kind] = _read_own(kind, *value, LIST_SCHEMAS)
    return out


def _read_own(kind: str, name: str, text: str, schemas: Mapping[str, Any]) -> ListRead:
    """A list in cheme-as-code's own format, as ``cheme validate`` reads it."""
    from pydantic import ValidationError

    from chemeascode.foundation.workspace import schema_hint
    from chemeascode.foundation.yamlsource import _yaml_line, syntax_finding

    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as failure:
        return ListRead(None, [syntax_finding(name, failure, text)])
    try:
        return ListRead(schemas[kind].model_validate(data))
    except ValidationError as failure:
        document = _compose(text)
        return ListRead(
            None,
            [
                Finding(
                    name,
                    "error",
                    "yaml.schema",
                    f"{'.'.join(str(p) for p in error['loc'])}: {error['msg']}",
                    line=_yaml_line(document, error["loc"]),
                    hint=schema_hint(f"see `cheme schema {kind}`", error),
                )
                for error in failure.errors()
            ],
        )


def _compose(text: str) -> Any:
    try:
        return yaml.compose(text)
    except yaml.YAMLError:
        return None


def _read_shared(
    shared: Mapping[str, tuple[str, str]],
    kinds: tuple[str, ...],
    resolve: Callable[[str], Any] | None,
    schemas: Mapping[str, Any],
) -> dict[str, ListRead]:
    """The shared lists: plant-formats checks each (its findings are ``cheme validate``'s shared
    checks, not repeated here), then they are mapped to cheme-as-code's models."""
    from pydantic import ValidationError

    from chemeascode.foundation.yamlsource import _yaml_line
    from chemeascode.integrations.plant_formats import validate_list_text
    from chemeascode.integrations.shared_lists import cheme_lists

    data: dict[str, Any] = {}
    refused: dict[str, Any] = {}  # lists not read, whose ids the others' line ends still name
    out: dict[str, ListRead] = {}
    for kind, (name, text) in shared.items():
        found, problems = validate_list_text(text, name)
        if found is None:
            with contextlib.suppress(yaml.YAMLError):
                refused[kind] = yaml.safe_load(text)
            if kind in kinds:
                errors = sum(1 for p in problems if p.level == "error")
                out[kind] = ListRead(
                    None,
                    [
                        Finding(
                            name,
                            "info",
                            UNREAD_RULE,
                            f"not read as cheme-as-code's {kind} list: plant-formats finds "
                            f"{errors} error(s) in it (reported as pac.* findings)",
                            line=1,
                            hint="fix the pac.* errors of this file",
                        )
                    ],
                    shared=True,
                )
            continue
        data[kind] = found
    read = cheme_lists(data, resolve, refused)
    for kind, (name, text) in shared.items():
        if kind not in kinds or kind in out:
            continue
        document = _compose(text)
        findings = [
            Finding(
                name,
                "warning",
                UNREAD_RULE if p.rule == "unread" else VALUE_RULE,
                f"{'.'.join(map(str, p.path))}: {p.message}",
                line=_yaml_line(document, p.path),
                hint=p.hint,
                key=".".join(map(str, p.path)),
            )
            for p in read.problems
            if p.kind == kind
        ]
        data = read.data.get(kind) or {}
        model = None
        try:
            model = schemas[kind].model_validate(data)
        except ValidationError as first:
            # an entry whose x-cheme values do not make a valid item is read as its shared
            # fields say it, with a finding on it: the list stays read
            data, dropped = _without_tool(data, kind, first, read.plain.get(kind) or [])
            findings += [
                Finding(
                    name,
                    "warning",
                    VALUE_RULE,
                    f"{SHARED_FORMATS[kind][1]}.{index}.x-cheme: not applied, the item would not "
                    f"be valid with it ({message})",
                    line=_yaml_line(document, (SHARED_FORMATS[kind][1], index)),
                    hint="remove from x-cheme what the shared fields no longer agree with",
                    key=f"{SHARED_FORMATS[kind][1]}.{index}.x-cheme",
                )
                for index, message in dropped
            ]
        try:
            if model is None:
                model = schemas[kind].model_validate(data)
        except ValidationError as failure:
            key = SHARED_FORMATS[kind][1]
            findings += [
                Finding(
                    name,
                    "error",
                    UNREAD_RULE,
                    f"{'.'.join(str(p) for p in error['loc'])}: {error['msg']} (as cheme-as-code "
                    f"reads the shared list)",
                    line=_yaml_line(document, (key, *error["loc"][1:2])),
                    hint="give the entry what cheme-as-code's list requires (see `cheme schema "
                    f"{kind}`), or keep it under x-cheme",
                    key=".".join(str(p) for p in error["loc"]),
                )
                for error in failure.errors()
            ]
            model = None
        out[kind] = ListRead(model, findings, shared=True)
    return out


def _without_tool(
    data: dict[str, Any], kind: str, failure: Any, plain: list[dict[str, Any]]
) -> tuple[dict[str, Any], list[tuple[int, str]]]:
    """*data* with each entry *failure* names replaced by its *plain* form (without its x-cheme
    values) where that is a valid item; and ``(index, why)`` of each entry replaced."""
    from pydantic import ValidationError

    from chemeascode.schemas import LIST_SCHEMAS

    key = "piping_items" if kind == "piping_items" else SHARED_FORMATS[kind][1]
    entries = list(data.get(key) or [])
    item_model = LIST_SCHEMAS[kind].model_fields[key].annotation.__args__[0]
    dropped: list[tuple[int, str]] = []
    for index in sorted({e["loc"][1] for e in failure.errors() if len(e["loc"]) > 1}):
        if not isinstance(index, int) or index >= min(len(entries), len(plain)):
            continue
        try:
            item_model.model_validate(plain[index])
        except ValidationError:
            continue  # not the x-cheme values: the shared fields themselves do not make one
        why = next(e["msg"] for e in failure.errors() if e["loc"][1:2] == (index,))
        entries[index] = plain[index]
        dropped.append((index, why))
    return {**data, key: entries}, dropped
