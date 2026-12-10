"""The equipment, line, instrument and special-item lists in the shared formats, as the source
(ADR 0095).

``cheme migrate --to plant-formats`` rewrites each list in place, at its path, in its shared
format (``pac/equipment-list``, ``pac/line-list``, ``pac/instrument-list``,
``pac/special-item-list``): cheme-as-code reads it from then on through ``foundation.plant_lists``,
and nothing else names a new path. Every value of every entry is carried: what the shared format
has no place for, or spells so that reading it back would differ, goes under the entry's
``x-cheme`` (``integrations.shared_lists.tool_data``), so the list reads back exactly as before.
Comments stay with the fields they were on, or above the entry. A plant migrated under ADR 0080,
whose ``pac/`` copies were derived from the lists, loses those copies.
"""

from __future__ import annotations

import collections
import functools
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml

from chemeascode.foundation.plant_lists import SHARED_FORMATS, SHARED_KINDS, is_shared
from chemeascode.foundation.workspace import LIST_FILES
from chemeascode.project.pac_migration.common import (
    UNCONVERTED,
    Change,
    comment_start,
    compose,
    content_end,
    finding,
    leading_comments,
    line_comment,
    line_end,
    mapping_items,
    node_data,
    scalar,
    string_lines,
    unit_text,
)

#: The shared copies ADR 0080's migration derived from the lists, and their alias.
DERIVED_COPIES = {
    "pac/equipment-list.yaml": "equipment",
    "pac/line-list.yaml": "lines",
    "pac/instrument-list.yaml": "instruments",
}
#: The manifest alias of each shared list (plant-formats' conventional aliases).
ALIASES = {
    "equipment": "equipment_list",
    "lines": "line_list",
    "instruments": "instrument_list",
    "piping_items": "special_item_list",
}
#: The path of each list -> its alias.
ALIASES_BY_FILE = {LIST_FILES[kind]: alias for kind, alias in ALIASES.items()}
#: The kinds whose quantities need the document's default provenance.
_PROVENANCE = {"equipment": "assumed", "piping_items": "assumed"}
_INDENT = "  "


def _item_model(kind: str) -> Any:
    from chemeascode.schemas import LIST_SCHEMAS

    model = LIST_SCHEMAS[kind]
    field = "piping_items" if kind == "piping_items" else kind
    return model.model_fields[field].annotation.__args__[0]  # list[Item] -> Item


def _dump(kind: str, entry: Mapping[str, Any]) -> dict[str, Any] | None:
    """The model dump of one cheme-as-code entry, or None when it does not validate."""
    from pydantic import ValidationError

    try:
        return _item_model(kind).model_validate(dict(entry)).model_dump(by_alias=True)
    except (ValidationError, TypeError, ValueError):
        return None


class _Entry:
    """One entry of a cheme-as-code list: its node, data, scalar texts and comments."""

    def __init__(
        self, text: str, node: yaml.Node, before: list[str], after: list[str] | None = None
    ) -> None:
        self.text = text
        self.node = node
        self.before = before
        self.after = after or []  # the comment lines indented into the entry after its last key
        self.data = node_data(node) or {}
        self.texts: dict[str, str] = {}
        self.comments: dict[str, list[str]] = {}  # source key -> comment lines above it
        self.trailing: dict[str, str] = {}  # source key -> the comment on its line
        self._read(node, "")

    def _read(self, node: yaml.Node, prefix: str, start: int | None = None) -> None:
        """The comments of *node*'s keys, from *start* on (a nested mapping: from the end of
        its key's line, so a comment above its first key is its)."""
        if not isinstance(node, yaml.MappingNode):
            return
        at = node.start_mark.index if start is None else start
        seen_lines: set[int] = set()
        for key, key_node, value in mapping_items(node):
            name = f"{prefix}{key}"
            above = (
                _comments(self.text, at, key_node.start_mark.index)
                if at < key_node.start_mark.index
                else []
            )
            if above:
                self.comments[name] = above
            if isinstance(value, yaml.ScalarNode):
                self.texts[name] = self.text[value.start_mark.index : value.end_mark.index]
                line = value.end_mark.line
                if line not in seen_lines and value.end_mark.line == key_node.start_mark.line:
                    comment = line_comment(self.text, value)
                    if comment:
                        self.trailing[name] = comment
                        seen_lines.add(line)
            else:
                # a mapping or list value: the comment on its key's line (``dimensions:  # c``),
                # or after it when it is a flow collection on that line
                comment = _key_line_comment(self.text, key_node, value)
                if comment and key_node.start_mark.line not in seen_lines:
                    self.trailing[name] = comment
                    seen_lines.add(key_node.start_mark.line)
                if isinstance(value, yaml.MappingNode) and prefix == "":
                    self._read(value, f"{key}.", line_end(self.text, key_node.end_mark.index))
                elif isinstance(value, yaml.SequenceNode) and prefix == "":
                    self._items(value, name, key_node)
            at = line_end(self.text, content_end(value))

    def _items(self, node: yaml.SequenceNode, name: str, key_node: yaml.Node) -> None:
        """The comments of a list's items (a line's ``segments``): above each, inside a block
        item, and on its last line, by ``<key>.<index>``."""
        at = line_end(self.text, key_node.end_mark.index)
        for i, item in enumerate(node.value):
            end = content_end(item)
            found = _comments(self.text, at, item.start_mark.index)
            if isinstance(item, yaml.MappingNode) and not item.flow_style:
                # a block item: its own-line comments, then each value's line comment as
                # ``# <key>: <comment>`` (the item is written on one line)
                found += _comments(self.text, item.start_mark.index, end)
                for inner, _, value in mapping_items(item):
                    comment = line_comment(self.text, value)
                    if comment and isinstance(value, yaml.ScalarNode):
                        found.append(f"# {inner}: {comment}")
            elif not node.flow_style:
                comment = line_comment(self.text, item)
                if comment:
                    self.trailing[f"{name}.{i}"] = comment
            if found:
                self.comments[f"{name}.{i}"] = found
            at = line_end(self.text, end)


def _value_text(value: Any) -> str:
    """A shared value as YAML text on one line."""
    from chemeascode.integrations.shared_lists import SharedQuantity, Source

    if isinstance(value, Source):
        if (
            isinstance(value.value, (int, float))
            and not isinstance(value.value, bool)
            and value.text
            and "\n" not in value.text
        ):
            return value.text
        return scalar(value.value)
    if isinstance(value, SharedQuantity):
        parts = [f"value: {_value_text(value.value)}", f"unit: {unit_text(value.unit)}"]
        if value.provenance:
            parts.append(f"provenance: {value.provenance}")
        return "{" + ", ".join(parts) + "}"
    return scalar(value)


def _entry_lines(
    entry: _Entry, shared: Any, tool: Mapping[str, Any], indent: str = _INDENT
) -> list[str]:
    """The shared entry as block YAML lines, comments carried."""
    lines: list[str] = [f"{indent}{c}" for c in entry.before]
    placed: set[str] = set()
    body = f"{indent}  "

    def comments_for(sources: tuple[str, ...]) -> list[str]:
        found = []
        for key in sources:
            if key in entry.comments and key not in placed:
                found += entry.comments[key]
                placed.add(key)
        return found

    def trailing(sources: tuple[str, ...]) -> str:
        for source in sources:
            if source in entry.trailing and f"#{source}" not in placed:
                placed.add(f"#{source}")
                return f"  # {entry.trailing[source]}"
        return ""

    first = True
    for key, value, sources in shared.fields:
        for comment in comments_for(sources):
            lines.append(f"{body}{comment}")
        lead = f"{indent}- " if first else body
        first = False
        if isinstance(value, dict) and key == "dimensions":
            lines.append(f"{lead}{key}:{trailing(sources)}")
            for inner, inner_value in value.items():
                cheme = _DIMENSION_SOURCES.get(inner, inner)
                for comment in comments_for((f"dimensions.{cheme}",)):
                    lines.append(f"{body}  {comment}")
                lines.append(
                    f"{body}  {scalar(inner)}: {_value_text(inner_value)}"
                    f"{trailing((f'dimensions.{cheme}',))}"
                )
        elif isinstance(value, list):
            lines.append(f"{lead}{key}:{trailing(sources)}")
            source = sources[0] if sources else key
            for i, item in enumerate(value):
                for comment in comments_for((f"{source}.{i}",)):
                    lines.append(f"{body}  {comment}")
                shown = _flow(item) if isinstance(item, Mapping) else scalar(item)
                lines.append(f"{body}  - {shown}{trailing((f'{source}.{i}',))}")
        else:
            lines.append(f"{lead}{key}: {_value_text(value)}{trailing(sources)}")
    # what no shared field took: the comments above a key, then each line comment on a line
    # of its own (``# <key>: <comment>``), before the x-cheme values they are about
    for key in [k for k in entry.comments if k not in placed]:
        for comment in entry.comments[key]:
            lines.append(f"{body}{comment}")
        placed.add(key)
    for key in [k for k in entry.trailing if f"#{k}" not in placed]:
        lines.append(f"{body}# {key}: {entry.trailing[key]}")
        placed.add(f"#{key}")
    if tool:
        lines.append(f"{body}x-cheme: {_flow(tool)}")
    lines += [f"{body}{c}" for c in entry.after]
    return lines


#: The shared dimension name -> cheme-as-code's, for a dimension's comments.
_DIMENSION_SOURCES = {
    "outside diameter": "diameter",
    "dry weight": "weight",
    "lift weight": "lift_weight",
    "head type": "head",
    "support type": "support",
    "provenance": "assumed",
}


def _flow(value: Mapping[str, Any]) -> str:
    from chemeascode.foundation.yamlsource import yaml_flow

    return yaml_flow(dict(value))


def _raw_tool(entry: Mapping[str, Any], tool: Mapping[str, Any]) -> dict[str, Any]:
    """*tool* with the source's own values where the entry writes them (their exact form)."""
    out: dict[str, Any] = {}
    for key, value in tool.items():
        source = entry.get(key)
        if isinstance(value, Mapping) and isinstance(source, Mapping):
            out[key] = {k: source.get(k, v) if k in source else v for k, v in value.items()}
        elif key in entry:
            out[key] = source
        else:
            out[key] = value
    return out


def _source_entries(
    text: str, key: str
) -> tuple[list[tuple[yaml.Node, list[str], list[str]]], list[str]]:
    """The entries of the top-level list *key*, each with the comment lines above it and those
    indented into it after its last key (after a block scalar), and the comment lines after the
    last entry; a list without the key: every comment after its first key."""
    node = compose(text)
    items = {k: (key_node, v) for k, key_node, v in mapping_items(node)} if node else {}
    if key not in items or not isinstance(items[key][1], yaml.SequenceNode):
        if not items:
            return [], []
        first = next(iter(items.values()))[0]
        entries = items.get(key, (None, None))[0]
        start = line_end(text, (entries or first).end_mark.index)
        return [], _comments(text, start, len(text))
    key_node, sequence = items[key]
    found: list[tuple[yaml.Node, list[str], list[str]]] = []
    at = line_end(text, key_node.end_mark.index)
    previous: tuple[yaml.Node, list[str], list[str]] | None = None
    for item in sequence.value:
        inner, before = _split_gap(text, at, item.start_mark.index, previous)
        if previous is not None:
            previous[2].extend(inner)
        previous = (item, before, [])
        found.append(previous)
        at = line_end(text, content_end(item))
    inner, tail = _split_gap(text, at, len(text), previous)
    if previous is not None:
        previous[2].extend(inner)
    return found, tail


def _split_gap(
    text: str, start: int, end: int, previous: tuple[yaml.Node, list[str], list[str]] | None
) -> tuple[list[str], list[str]]:
    """The comment lines of ``text[start:end]`` between two entries: those indented as the
    previous entry's keys (its own, after its last key), and the rest."""
    lines = _comments(text, start, end, stripped=False)
    if previous is None:
        return [], [line.strip() for line in lines]
    column = previous[0].start_mark.column
    inner = []
    for i, line in enumerate(lines):
        if len(line) - len(line.lstrip()) >= column and column > 0:
            inner.append(line.strip())
        else:
            return inner, [rest.strip() for rest in lines[i:]]
    return inner, []


def _header_comments(text: str, key: str) -> list[str]:
    """The comment lines between the file's first key and its entries' key *key* (after its
    leading comments: below ``schema:``), kept above the entries."""
    node = compose(text)
    items = [(k, key_node) for k, key_node, _ in mapping_items(node)] if node else []
    first = items[0][1].start_mark.index if items else 0
    entries = next((key_node for k, key_node in items if k == key), None)
    if entries is None or entries.start_mark.index <= first:
        return []
    return _comments(text, first, entries.start_mark.index)


@functools.lru_cache(maxsize=16)
def _string_lines(text: str) -> dict[int, int]:
    return string_lines(text)


def _comments(text: str, start: int, end: int, stripped: bool = True) -> list[str]:
    """The comment-only lines of ``text[start:end]`` (stripped of their indentation unless
    *stripped* is false), none inside a multi-line value."""
    strings = _string_lines(text)
    first = text.count("\n", 0, start)
    found = []
    for offset, line in enumerate(text[start:end].splitlines()):
        if first + offset in strings or not line.strip().startswith("#"):
            continue
        found.append(line.strip() if stripped else line)
    return found


def _key_line_comment(text: str, key_node: yaml.Node, value: yaml.Node) -> str:
    """The comment on *key_node*'s line, after its value when that value is on the line (a
    flow collection), else after the key's colon."""
    if value.start_mark.line == key_node.start_mark.line:
        if value.end_mark.line != key_node.start_mark.line:
            return ""
        return line_comment(text, value)
    rest = text[key_node.end_mark.index : line_end(text, key_node.end_mark.index)]
    at = comment_start(rest, after_value=True)
    return rest[at + 1 :].strip() if at >= 0 else ""


def _as_text(value: Any) -> str:
    """A tag or number as cheme-as-code's model reads it (``1.50`` is ``"1.5"``)."""
    return value if isinstance(value, str) else str(value)


def _safe_load(text: str) -> Any:
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError:
        return None


def _format_version(name: str) -> str:
    from chemeascode.integrations.plant_formats import format_version

    return f"pac/{name}/{format_version(name)}"


def migrate_lists(root: Path) -> tuple[list[Change], list[Any], dict[str, str]]:
    """The list changes of the plant at *root*: each cheme-as-code list rewritten as its shared
    form, ADR 0080's derived copies removed; the findings; and the alias -> path of every list
    that is shared after the migration (for the manifest)."""
    from chemeascode.integrations.shared_lists import shared_entry, shared_id, tool_data
    from chemeascode.schemas import LIST_SCHEMAS

    changes: list[Change] = []
    findings: list[Any] = []
    shared_after: dict[str, str] = {}
    texts: dict[str, str] = {}
    for kind in SHARED_KINDS:
        path = root / LIST_FILES[kind]
        if path.is_file():
            try:
                texts[kind] = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                findings.append(
                    finding(
                        LIST_FILES[kind],
                        "warning",
                        UNCONVERTED,
                        "not read as UTF-8 text: the lists stay in cheme-as-code's format",
                        hint="fix the file (`cheme validate` names it), then migrate again",
                    )
                )
                return [], findings, {}
    own = {k: t for k, t in texts.items() if not is_shared(k, t)}
    # Every list must read before any moves: a line's ends name the others' ids.
    for kind, text in own.items():
        try:
            LIST_SCHEMAS[kind].model_validate(yaml.safe_load(text) or {})
        except Exception:  # noqa: BLE001 - any failure to read keeps the lists as they are
            findings.append(
                finding(
                    LIST_FILES[kind],
                    "warning",
                    UNCONVERTED,
                    "does not validate as cheme-as-code's list: the lists stay in their format",
                    hint="fix the yaml.schema errors `cheme validate` reports, then migrate again",
                )
            )
            return [], findings, {}
    # plant-formats takes each tag once in a list; cheme validate only warns of a second entry
    for kind, text in own.items():
        seen: set[str] = set()
        for node, _, _ in _source_entries(text, kind)[0]:
            data = node_data(node) or {}
            tag = (
                data.get("tag" if kind != "lines" else "number") if isinstance(data, dict) else None
            )
            if tag is None:
                continue
            if _as_text(tag) in seen:
                findings.append(
                    finding(
                        LIST_FILES[kind],
                        "warning",
                        UNCONVERTED,
                        f"{_as_text(tag)} is listed twice: the shared format takes each tag "
                        "once, so the lists stay in cheme-as-code's format",
                        line=node.start_mark.line + 1,
                        ids=[_as_text(tag)],
                        key=f"{kind}:{_as_text(tag)}",
                        hint="merge the two entries or retag one (cheme.*-duplicate), then "
                        "migrate again",
                    )
                )
            seen.add(_as_text(tag))
    if findings:
        return [], findings, {}
    for kind in texts:
        if kind not in own:
            shared_after[ALIASES[kind]] = LIST_FILES[kind]
    # the shared ids of every list, before any entry is written
    ids: dict[str, dict[str, str]] = {}
    for kind, text in texts.items():
        if kind in own:
            continue
        # a list already shared: its own ids, which the line ends of the others name
        tag_field = {"lines": "LineNumber", "instruments": "tag"}.get(kind, "TagName")
        data = _safe_load(text)
        for item in data.get(SHARED_FORMATS[kind][1]) or [] if isinstance(data, dict) else []:
            if isinstance(item, Mapping) and item.get(tag_field) is not None and item.get("id"):
                ids.setdefault(kind, {}).setdefault(_as_text(item[tag_field]), str(item["id"]))
    for kind, text in own.items():
        taken: set[str] = set()
        for item in (yaml.safe_load(text) or {}).get(kind) or []:
            if isinstance(item, Mapping) and item.get("tag" if kind != "lines" else "number"):
                tag = _as_text(item["tag" if kind != "lines" else "number"])
                if tag not in ids.setdefault(kind, {}):
                    ids[kind][tag] = shared_id(kind, tag, taken)
    for kind, text in own.items():
        name = LIST_FILES[kind]
        format_name, shared_key = SHARED_FORMATS[kind]
        entries, tail = _source_entries(text, kind)
        lines = [*leading_comments(text), f"schema: {_format_version(format_name)}"]
        if kind in _PROVENANCE:
            lines.append(f"provenance: {_PROVENANCE[kind]}")
        lines += _header_comments(text, kind)
        body: list[str] = []
        for node, before, inner in entries:
            data = node_data(node) or {}
            if not isinstance(data, dict):
                continue
            own_id = ids[kind][_as_text(data.get("tag" if kind != "lines" else "number"))]
            entry = _Entry(text, node, before, inner)
            shared = shared_entry(kind, data, entry.texts, ids, own_id)
            tool = _raw_tool(data, tool_data(kind, data, shared, ids, _dump))
            body += _entry_lines(entry, shared, tool)
        if body:
            lines += [f"{shared_key}:", *body]
        else:
            lines.append(f"{shared_key}: []")
        lines += tail
        after = "\n".join(lines) + "\n"
        changes.append(Change(root / name, name, after, text, "shared list, the source (ADR 0095)"))
        shared_after[ALIASES[kind]] = name
    # the safety net: the planned lists, read back, make cheme-as-code's lists as they are now
    planned = {c.name: c.after for c in changes}
    gaps = _read_back(own, {k: planned.get(LIST_FILES[k], t) for k, t in texts.items()})
    gaps += _comment_gaps(own, {k: planned[LIST_FILES[k]] for k in own})
    if gaps:
        return [], findings + gaps, {}
    copies = {}  # every derived copy's data, whose line ends name the others' ids
    for copy_name, kind in DERIVED_COPIES.items():
        try:
            data = _safe_load((root / copy_name).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
        if isinstance(data, dict):
            copies[kind] = data
    for copy_name in DERIVED_COPIES:
        path = root / copy_name
        if path.is_file() and DERIVED_COPIES[copy_name] in (
            *own,
            *shared_after_kinds(shared_after),
        ):
            try:
                before = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            if "# cheme-derived-from:" not in before:
                continue
            kind = DERIVED_COPIES[copy_name]
            stale, edited = _copy_state(root, kind, before, texts.get(kind), copies)
            if edited:
                # the copy says what the list does not, and its source has not changed since it
                # was derived: a hand edit, which removing it would lose
                findings.append(
                    finding(
                        copy_name,
                        "error",
                        UNCONVERTED,
                        f"edited by hand since it was derived: {'; '.join(edited[:3])}"
                        + (f" (and {len(edited) - 3} more)" if len(edited) > 3 else "")
                        + "; it is not removed",
                        line=1,
                        hint=f"carry the edits into {LIST_FILES[kind]} (or drop them), remove "
                        "the copy, then migrate again; nothing is written until then",
                    )
                )
                continue
            if stale:
                findings.append(
                    finding(
                        copy_name,
                        "warning",
                        UNCONVERTED,
                        f"removed, though its source changed since it was derived "
                        f"({LIST_FILES[kind]} is the source now); an edit made to the copy "
                        "since is in git's history",
                        line=1,
                        hint="compare it with the list before committing the migration",
                    )
                )
            changes.append(
                Change(path, copy_name, None, before, "derived copy, the list is the source")
            )
    return changes, findings, shared_after


#: The shared field of a derived copy -> cheme-as-code's field it was derived from, by kind.
_COPY_FIELDS = {
    "equipment": {
        "TagName": "tag",
        "type": "type",
        "EquipmentDescription": "service",
        "sheet": "sheet",
        "UpperLimitDesignPressure": "design_pressure_barg",
        "UpperLimitDesignTemperature": "design_temperature_degc",
        "MaterialOfConstructionCode": "material",
        "note": "notes",
    },
    "lines": {
        "LineNumber": "number",
        "from": "from",
        "to": "to",
        "NominalDiameterRepresentation": "nominal_diameter",
        "PipingClassCode": "pressure_class",
        "InsulationType": "insulation",
        "sheet": "sheet",
        "service": "fluid",
        "note": "notes",
    },
    "instruments": {"tag": "tag", "service": "service", "sheet": "sheet", "note": "notes"},
}


def _copy_state(
    root: Path, kind: str, copy_text: str, list_text: str | None, copies: Mapping[str, Any]
) -> tuple[bool, list[str]]:
    """``(stale, edited)`` of an ADR 0080 derived copy of the list of *kind*: whether a source
    it records changed since, and, when none did, each value of the copy that is not what the
    list says (a hand edit). A copy that does not read is taken as edited."""
    from chemeascode.foundation.provenance import file_fingerprint
    from chemeascode.integrations.shared_lists import _Reader
    from chemeascode.project.shared_formats import derived_sources
    from chemeascode.schemas import LIST_SCHEMAS

    for source, recorded, _ in derived_sources(copy_text):
        path = root / source
        if not path.is_file() or file_fingerprint(path) != recorded:
            return True, []
    data, own = _safe_load(copy_text), _safe_load(list_text or "")
    key = SHARED_FORMATS[kind][1]
    if not isinstance(data, dict) or not isinstance(own, dict):
        return False, ["it does not read"]
    try:
        listed = LIST_SCHEMAS[kind].model_validate(own).model_dump(by_alias=True)[kind]
    except Exception:  # noqa: BLE001 - a list that does not read was refused before
        return False, []
    tag_field = "number" if kind == "lines" else "tag"
    by_tag = {_as_text(item[tag_field]): item for item in listed}
    reader = _Reader(dict(copies), lambda text: {"ref": text})
    edited: list[str] = []
    seen: set[str] = set()
    for i, entry in enumerate(data.get(key) or []):
        if not isinstance(entry, Mapping):
            continue
        convert = {"equipment": reader.equipment, "lines": reader.line}.get(kind, reader.instrument)
        read = convert(entry, i)
        tag = _as_text(read.get(tag_field))
        seen.add(tag)
        item = by_tag.get(tag)
        if item is None:
            edited.append(f"{tag} is not in the list")
            continue
        for shared, cheme in _COPY_FIELDS[kind].items():
            if shared not in entry:
                continue
            ours, theirs = read.get(cheme), item.get(cheme)
            if not _same(reader, cheme, ours, theirs):
                edited.append(f"{tag} {shared} {ours!r} (the list: {theirs!r})")
        if kind == "lines" and "FluidCode" in entry:
            # ADR 0080 derived it from the line number's prefix
            prefix = tag.split("-", 1)[0]
            derived = prefix if "-" in tag and re.fullmatch(r"[A-Z]+", prefix) else None
            if entry["FluidCode"] != derived:
                edited.append(f"{tag} FluidCode {entry['FluidCode']!r} (derived: {derived!r})")
        for key in entry:
            if key not in _COPY_FIELDS[kind] and key not in ("id", "FluidCode"):
                edited.append(f"{tag} {key} (not derived from the list)")
    for tag in by_tag:
        if tag not in seen:
            edited.append(f"{tag} is not in the copy")
    return False, edited


def _same(reader: Any, key: str, ours: Any, theirs: Any) -> bool:
    if ours in (None, "") and theirs in (None, ""):
        return True
    if isinstance(ours, (int, float)) and isinstance(theirs, (int, float)):
        return abs(float(ours) - float(theirs)) <= 1e-9 * max(1.0, abs(float(theirs)))
    return reader.canon(key, ours) == reader.canon(key, theirs)


def shared_after_kinds(shared_after: Mapping[str, str]) -> list[str]:
    back = {alias: kind for kind, alias in ALIASES.items()}
    return [back[a] for a in shared_after if a in back]


#: cheme-as-code's list fields a script or command that reads a list as text would name.
_CHEME_KEYS = re.compile(
    r"\b(design_pressure_barg|design_temperature_degc|set_pressure_barg|nominal_diameter|"
    r"pressure_class|relief_case|from_area|to_area|piping_items)\b"
)
#: Where a recorded fingerprint of a list is rewritten, by the start of the file's path.
_REWRITTEN_BY = (
    ("lca/", "cheme assess lca --write"),
    ("layout/plant-model.yaml", "cheme layout build"),
    ("checks/maturity.json", "cheme maturity --write"),
)
#: What ``cheme validate`` reports itself once the files are written (HAZOP, reviews).
_VALIDATE_REPORTS = ("safety/", "reviews/")


def affected(root: Path, names: list[str]) -> list[Any]:
    """What the lists' new text affects beyond cheme-as-code's reading of them, as
    ``cheme.migrate-note`` findings: the check commands and the plant's scripts that read a list
    as text (they may look for cheme-as-code's spelling), and the generated files that record a
    list's fingerprint (stale once it is rewritten, until their command runs again)."""
    from chemeascode.project.pac_migration.common import NOTE

    changed = set(names)  # what the migration writes or removes itself
    names = [n for n in names if n in ALIASES_BY_FILE]
    if not names:
        return []
    found: list[Any] = []
    checks = root / "checks" / "checks.yaml"
    if checks.is_file():
        for number, line in enumerate(_lines(checks), 1):
            if line.lstrip().startswith(("command:", "- command:")):
                named = [n for n in names if n in line]
                if named:
                    found.append(
                        finding(
                            "checks/checks.yaml",
                            "info",
                            NOTE,
                            f"a check command reads {', '.join(named)} as text: it may look for "
                            "cheme-as-code's spelling, which the shared list writes otherwise",
                            line=number,
                            hint="check the command against the shared list after migrating",
                        )
                    )
    scripts = root / "scripts"
    for path in sorted(scripts.rglob("*")) if scripts.is_dir() else []:
        if not path.is_file() or path.suffix not in (".py", ".sh", ".md", ".json", ".yaml"):
            continue
        for number, line in enumerate(_lines(path), 1):
            named = [n for n in names if n in line] or _CHEME_KEYS.findall(line)
            if named:
                found.append(
                    finding(
                        str(path.relative_to(root)),
                        "info",
                        NOTE,
                        f"names {', '.join(dict.fromkeys(named))}: a script that reads or writes "
                        "a list in cheme-as-code's format",
                        line=number,
                        hint="move it to the shared fields (skill lists-sync), or read the lists "
                        "through cheme-as-code",
                    )
                )
                break  # once per script
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if (
            not path.is_file()
            or path.suffix not in (".yaml", ".yml", ".json", ".csv", ".md")
            or relative in changed
            or relative.startswith((".", "build/", *_VALIDATE_REPORTS))
            or "/." in relative
        ):
            continue
        lines = [line for line in _lines(path) if "sha256:" in line]
        recorded = [n for n in names if any(n in line for line in lines)]
        if recorded:
            command = next((c for start, c in _REWRITTEN_BY if relative.startswith(start)), None)
            found.append(
                finding(
                    relative,
                    "warning",
                    NOTE,
                    f"records the fingerprint of {', '.join(recorded)}, which the migration "
                    "rewrites: stale until "
                    + (f"`{command}` writes it again" if command else "it is written again"),
                    hint=f"run `{command}` after migrating" if command else "regenerate it",
                )
            )
    return found


def _lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return []


def _read_back(own: Mapping[str, str], after: Mapping[str, str]) -> list[Any]:
    """An error on the source entry for every value of the lists *own* (kind -> its text now)
    that their planned shared form (*after*, kind -> text, with the lists already shared) would
    read back otherwise, or not at all: a gap in the mapping, which nothing may write."""
    from chemeascode.integrations.shared_lists import cheme_lists
    from chemeascode.schemas import LIST_SCHEMAS

    data = {kind: _safe_load(text) for kind, text in after.items()}
    read = cheme_lists({k: v for k, v in data.items() if isinstance(v, dict)})
    found: list[Any] = []
    for kind, text in own.items():
        entries = _source_entries(text, kind)[0]
        tag_field = "number" if kind == "lines" else "tag"

        def where(index: int, entries=entries) -> int | None:
            return entries[index][0].start_mark.line + 1 if index < len(entries) else None

        before = LIST_SCHEMAS[kind].model_validate(yaml.safe_load(text) or {})
        items = before.model_dump(by_alias=True)[kind]
        for problem in read.problems:
            if problem.kind == kind:
                index = problem.path[1] if len(problem.path) > 1 else 0
                found.append(_gap(kind, where(index), problem.message, items, index, tag_field))
        try:
            back = LIST_SCHEMAS[kind].model_validate(read.data.get(kind) or {})
        except ValueError as failure:
            found.append(_gap(kind, None, f"it does not read back ({failure})", items, 0))
            continue
        back_items = back.model_dump(by_alias=True)[kind]
        for index, (ours, theirs) in enumerate(zip(items, back_items, strict=False)):
            for key in ours:
                if ours[key] != theirs.get(key):
                    found.append(
                        _gap(
                            kind,
                            where(index),
                            f"{key} would read back as {theirs.get(key)!r}, not {ours[key]!r}",
                            items,
                            index,
                            tag_field,
                        )
                    )
                    break
        if len(items) != len(back_items):
            found.append(_gap(kind, None, f"{len(back_items)} entries, not {len(items)}", items, 0))
    return found


def _gap(
    kind: str,
    line: int | None,
    message: str,
    items: list[dict[str, Any]],
    index: int,
    tag_field: str = "tag",
) -> Any:
    tag = items[index].get(tag_field) if index < len(items) else None
    return finding(
        LIST_FILES[kind],
        "error",
        UNCONVERTED,
        f"{tag or 'an entry'}: the shared list would not say what this list says: {message}; "
        "nothing is written",
        line=line,
        ids=[str(tag)] if tag else [],
        key=f"read-back:{kind}:{index}",
        hint="a gap in cheme migrate's mapping (ADR 0095): keep the lists as they are and "
        "report it to cheme-as-code",
    )


def _comment_gaps(own: Mapping[str, str], after: Mapping[str, str]) -> list[Any]:
    """An error on every comment of the lists *own* (kind -> text now) that their planned
    shared form (*after*) would not carry, and on every comment it would add: each comment
    line lands exactly once (a line comment no shared field takes as ``<key>: <comment>``)."""
    from chemeascode.project.pac_migration.common import comment_lines

    found: list[Any] = []
    for kind, text in own.items():
        planned = collections.Counter(c for _, c in comment_lines(after[kind]))
        for line, comment in comment_lines(text):
            if planned[comment] > 0:
                planned[comment] -= 1
                continue
            keyed = next(
                (
                    c
                    for c in planned
                    if planned[c] > 0
                    and c.endswith(f": {comment}")
                    and " " not in c[: -len(comment) - 2]
                ),
                None,
            )
            if keyed is not None:
                planned[keyed] -= 1
                continue
            found.append(
                finding(
                    LIST_FILES[kind],
                    "error",
                    UNCONVERTED,
                    f"the comment {comment!r} would be lost in the shared list; nothing is written",
                    line=line,
                    key=f"comment:{line}",
                    hint="move the comment onto a line of its own above the key it is about, "
                    "then migrate again",
                )
            )
        for comment, count in planned.items():
            if count > 0:
                found.append(
                    finding(
                        LIST_FILES[kind],
                        "error",
                        UNCONVERTED,
                        f"the shared list would gain the comment {comment!r}, which is no comment "
                        "here (text in a value?); nothing is written",
                        key=f"comment-added:{comment}",
                        hint="a gap in cheme migrate (ADR 0095): report it to cheme-as-code",
                    )
                )
    return found
