"""``process/design-basis.yaml`` in the shared notation, rewritten in place.

cheme-as-code reads the design basis free-form below its top-level sections, so it can take the
shared notation where it stands: numbers with a unit in their key become quantities, legacy unit
spellings become UCUM, a composition keyed by formulas becomes a ``Composition`` keyed by the
plant's component ids. Everything else (comments, order, spacing, texts) stays byte for byte.

The file has no ``pac/design-basis`` header: that format is a different structure (DEXPI and
CFIHOS names), and moving to it is a decision per value, not a rewrite. The shared manifest
declares the file as a document without a header, whose quantities plant-formats still checks.

Provenance: a design basis states the owner's requirements, so the file's default is
``specified`` (one top-level ``provenance: specified``); a value the source marks ASSUMED is
``assumed`` (see ``common`` for how markers are read).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from chemeascode.project.pac_migration.common import (
    ASSUMED,
    INVALID,
    PROVENANCE,
    UNCONVERTED,
    Change,
    Edit,
    apply,
    compose,
    composition_suffix,
    finding,
    is_number,
    legacy_unit,
    line_comment,
    mapping_items,
    marker,
    numbers,
    quantity_text,
    raw,
    unit_suffix,
    unit_text,
)

FILE = "process/design-basis.yaml"
DEFAULT = "specified"


class _Rewriter:
    def __init__(self, text: str, components: Any) -> None:
        self.text = text
        self.components = components
        self.edits: list[Edit] = []
        self.findings: list[Any] = []
        self.entries_noted: set[int] = set()

    def note(self, level: str, rule: str, message: str, node: yaml.Node, hint: str, key: str):
        self.findings.append(
            finding(FILE, level, rule, message, line=node.start_mark.line + 1, hint=hint, key=key)
        )

    def provenance(self, value: yaml.Node, keys: list[str], entry: yaml.Node | None) -> str:
        found = marker(line_comment(self.text, value))
        if found:
            return found
        if any(ASSUMED in key.upper() for key in keys):
            return "assumed"
        if entry is not None:
            texts = [
                v.value
                for _, _, v in mapping_items(entry)
                if isinstance(v, yaml.ScalarNode) and not is_number(v)
            ]
            if any(ASSUMED in str(t).upper() for t in texts):
                if id(entry) not in self.entries_noted:
                    self.entries_noted.add(id(entry))
                    self.note(
                        "info",
                        PROVENANCE,
                        "a text of this entry says ASSUMED, so every value of the entry is "
                        "written as assumed",
                        entry,
                        "mark the values that are the owner's requirement provenance: specified",
                        "/".join(keys),
                    )
                return "assumed"
        return DEFAULT

    def comment_between(self, key_node: yaml.Node, value: yaml.Node) -> str:
        """The comment between a key and its value on a later line (``key:  # note``), which
        the rewrite of the two onto one line carries to its end."""
        between = self.text[key_node.end_mark.index : value.start_mark.index]
        return "; ".join(
            line.split("#", 1)[1].strip() for line in between.splitlines() if "#" in line
        )

    def quantity(
        self,
        value: yaml.Node,
        unit: str,
        keys: list[str],
        entry: yaml.Node | None,
        comment: str = "",
    ):
        prov = (marker(comment) if comment else None) or self.provenance(value, keys, entry)
        extra = {"provenance": prov} if prov != DEFAULT else {}
        return quantity_text(raw(self.text, value), unit, extra)

    def mapping(self, node: yaml.Node, keys: list[str], entry: yaml.Node | None) -> None:
        items = list(mapping_items(node))
        names = {key for key, _, _ in items}
        if "value" in names and "unit" in names:  # already a quantity: only its unit spelling
            for key, _, value in items:
                if key == "unit" and isinstance(value, yaml.ScalarNode):
                    self.unit(value)
            return
        if {"basis", "values"} <= names:  # already a composition
            return
        taken: set[str] = set()
        for key, key_node, value in items:
            path = [*keys, key]
            where = "/".join(path)
            composition = composition_suffix(key)
            converted = unit_suffix(key)
            if composition and isinstance(value, yaml.MappingNode):
                self.composition(key_node, value, composition, names | taken, path)
                taken.add(composition[0])
                continue
            if converted is not None and (is_number(value) or isinstance(value, yaml.MappingNode)):
                new_key, unit = converted
                if new_key in names or new_key in taken:
                    self.note(
                        "warning",
                        UNCONVERTED,
                        f"{where}: left as it is: {new_key!r} is already a key here (two values "
                        "of one thing in different units?)",
                        key_node,
                        "decide which value is the basis and give the other as a description",
                        where,
                    )
                    continue
                if is_number(value):
                    taken.add(new_key)
                    between = self.comment_between(key_node, value)
                    qty = self.quantity(value, unit, path, entry, between)
                    tail = f"  # {between}" if between else ""
                    self.edits.append(
                        Edit(
                            key_node.start_mark.index,
                            value.end_mark.index,
                            f"{new_key}: {qty}{tail}",
                        )
                    )
                    continue
                children = list(mapping_items(value))
                if children and all(is_number(v) for _, _, v in children):
                    taken.add(new_key)
                    self.edits.append(
                        Edit(key_node.start_mark.index, key_node.end_mark.index, new_key)
                    )
                    for child_key, _, child in children:
                        qty = self.quantity(child, unit, [*path, child_key], entry)
                        self.edits.append(Edit(child.start_mark.index, child.end_mark.index, qty))
                    continue
                self.note(
                    "warning",
                    UNCONVERTED,
                    f"{where}: left as it is: its key names a unit but not every value under it "
                    "is a number",
                    key_node,
                    "write each number as {value, unit}",
                    where,
                )
                continue
            if converted is not None and not isinstance(value, yaml.MappingNode):
                # a text ("30 to 100") or a list under a key that names a unit
                self.note(
                    "warning",
                    UNCONVERTED,
                    f"{where}: left as it is: its key names a unit but its value is "
                    + ("a list" if isinstance(value, yaml.SequenceNode) else "not a number"),
                    key_node,
                    "write each number as {value, unit}, a range as two quantities",
                    where,
                )
                continue
            if key == "unit" and isinstance(value, yaml.ScalarNode):
                self.unit(value)
                continue
            if is_number(value):
                pressure = re.search(r"_(k|m)?pa$|_m?bar$", key, re.IGNORECASE)
                self.note(
                    "warning",
                    UNCONVERTED,
                    f"{where}: left as it is: "
                    + (
                        "a pressure whose unit says neither gauge nor absolute"
                        if pressure
                        else f"a number without a unit in its key ({key!r} names none cheme "
                        "migrate reads)"
                    ),
                    key_node,
                    f"name it {key}_a or {key}_g (absolute or gauge), or write it as "
                    "{value, unit, provenance}"
                    if pressure
                    else "write it as {value, unit, provenance}",
                    where,
                )
                continue
            self.walk(value, path, entry)

    def composition(
        self,
        key_node: yaml.Node,
        value: yaml.Node,
        spec: tuple[str, str, str],
        names: set[str],
        path: list[str],
    ) -> None:
        new_key, basis, unit = spec
        where = "/".join(path)
        children = list(mapping_items(value))
        ids = {k: self.components.get(k) for k, _, _ in children}
        unknown = [k for k, v in ids.items() if v is None]
        ambiguous = [k for k in unknown if self.components.ambiguous(k)]
        problem = (
            f"names more than one component of process/materials.yaml: {', '.join(ambiguous)}"
            if ambiguous
            else f"names no component of process/materials.yaml: {', '.join(unknown)}"
            if unknown
            else "not every value is a number"
            if not all(is_number(v) for _, _, v in children)
            else f"{new_key!r} is already a key here"
            if new_key in names
            else None
        )
        if problem:
            self.note(
                "warning",
                UNCONVERTED,
                f"{where}: composition left as it is: it {problem}",
                key_node,
                "key it by the component ids of the shared component list",
                where,
            )
            return
        values = ", ".join(f"{ids[k]}: {raw(self.text, v)}" for k, _, v in children)
        new = f"{new_key}: {{basis: {basis}, unit: {unit_text(unit)}, values: {{{values}}}}}"
        self.edits.append(Edit(key_node.start_mark.index, value.end_mark.index, new))

    def unit(self, node: yaml.ScalarNode) -> None:
        replacement = legacy_unit(str(node.value))
        if replacement:
            self.edits.append(
                Edit(node.start_mark.index, node.end_mark.index, unit_text(replacement))
            )

    def walk(self, node: yaml.Node, keys: list[str], entry: yaml.Node | None) -> None:
        if isinstance(node, yaml.MappingNode):
            self.mapping(node, keys, entry)
        elif isinstance(node, yaml.SequenceNode):
            for index, item in enumerate(node.value):
                self.walk(
                    item, [*keys, str(index)], item if isinstance(item, yaml.MappingNode) else entry
                )


def _with_default(text: str, data: dict[str, Any]) -> str:
    """*text* with ``provenance: specified`` as a top-level key (after ``schema:`` when the file
    has one, else first), unless it states a provenance already."""
    if "provenance" in data:
        return text
    newline = "\r\n" if "\r\n" in text else "\n"
    # Without the marker word itself: checks and scripts look for it to find assumptions.
    line = (
        f"provenance: {DEFAULT}  # cheme migrate: the owner's requirements; a value marked "
        f"otherwise says so{newline}"
    )
    lines = text.splitlines(keepends=True)
    at = len(lines)
    for i, row in enumerate(lines):
        bare = row.strip()
        if not bare or bare.startswith(("#", "%")) or re.fullmatch(r"---\s*(#.*)?", bare):
            continue
        at = i + 1 if row.startswith("schema:") else i
        break
    lines.insert(at, line)
    return "".join(lines)


def migrate_design_basis(root: Path, components: Any) -> tuple[Change | None, list]:
    """The in-place rewrite of the design basis and the findings; ``(None, findings)`` when there
    is nothing to change or the rewrite is refused."""
    from pydantic import ValidationError

    from chemeascode.schemas import LIST_SCHEMAS

    path = root / FILE
    if not path.is_file():
        return None, []
    text = path.read_text(encoding="utf-8")
    try:
        node = compose(text)
        before = yaml.safe_load(text) or {}
    except yaml.YAMLError as failure:
        return None, [
            finding(
                FILE,
                "error",
                INVALID,
                f"not read: {failure}",
                hint="fix the YAML (cheme validate names the line), then migrate again",
            )
        ]
    if any(isinstance(token, (yaml.AnchorToken, yaml.AliasToken)) for token in yaml.scan(text)):
        return None, [
            finding(
                FILE,
                "warning",
                UNCONVERTED,
                "left as it is: it uses YAML anchors or aliases (&name, *name), which cheme "
                "migrate does not rewrite",
                hint="write the shared values out where they are used, then migrate again",
            )
        ]
    if not isinstance(before, dict) or node is None:
        return None, [
            finding(
                FILE,
                "error",
                INVALID,
                "not a YAML mapping",
                hint="the design basis is a mapping of sections; fix it, then migrate again",
            )
        ]
    rewriter = _Rewriter(text, components)
    rewriter.walk(node, [], None)
    after = _with_default(apply(text, rewriter.edits), before) if rewriter.edits else text
    if after == text:
        return None, rewriter.findings
    try:
        data = yaml.safe_load(after) or {}
        LIST_SCHEMAS["design_basis"].model_validate(data)
    except (yaml.YAMLError, ValidationError) as failure:
        detail = str(failure).splitlines()[0]
        return None, [
            *rewriter.findings,
            finding(
                FILE,
                "error",
                INVALID,
                f"the rewrite does not read back: {detail}",
                hint="report this as a bug of cheme migrate; the file is left as it is",
            ),
        ]
    if numbers(data) != numbers(before):
        return None, [
            *rewriter.findings,
            finding(
                FILE,
                "error",
                INVALID,
                "the rewrite would change a number; not written",
                hint="report this as a bug of cheme migrate",
            ),
        ]
    edits = len(rewriter.edits)
    return Change(
        path, FILE, after, text, f"{edits} value(s) and unit(s) in the shared notation"
    ), (rewriter.findings)
