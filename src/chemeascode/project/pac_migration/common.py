"""What every step of ``cheme migrate --to plant-formats`` shares: the plan it builds, the text
edits it makes, the units it reads from key names, and how it writes YAML text.

The rules are deliberately few and literal, so that a reader can predict every conversion:

- **Units in key names.** A number under a key whose name ends in a unit of :data:`UNIT_WORDS`
  (``pressure_barg: 30``, ``density_kg_per_m3: 1.2``) becomes a quantity under the key without
  it (``pressure: {value: 30, unit: "bar{g}"}``), named by its quantity where the rest of the
  name does not say it (``supply_degc``: ``supply_temperature``). The number is copied as
  written, never reformatted or converted; a unit that is not certain is not written.
- **Legacy spellings.** A unit plant-formats lists as a legacy spelling (``bar(a)``, ``barg``,
  ``°C``, ``degC``, ``Nm3/h`` ...) becomes the UCUM code it names (``bar{a}``, ``bar{g}``,
  ``Cel``, ``m3{normal}/h``).
- **Provenance.** Read from the source's own markers: the earliest of ``ASSUMED`` and
  ``DESIGN SPECIFICATION`` in the comment on the value's line, ``ASSUMED`` in an enclosing key,
  or ``ASSUMED`` in a text of the same entry (then for the whole entry, which understates rather
  than overstates; reported). Without a marker the document's default applies, which each step
  states.
- Anything else (a number without a unit, two values that would get the same key, a field the
  shared format has no place for) is left as it is and reported as a finding.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from chemeascode.foundation.findings import Finding

#: Rule ids of the findings ``cheme migrate --to plant-formats`` reports.
UNCONVERTED = "cheme.migrate-unconverted"
DROPPED = "cheme.migrate-dropped"
PROVENANCE = "cheme.migrate-provenance"
INVALID = "cheme.migrate-invalid"
NOTE = "cheme.migrate-note"

#: Unit words of key names and the UCUM unit each is. A key's unit is its whole tail of these
#: words, joined by ``per`` (``density_kg_per_m3``: ``kg/m3``); matched case-insensitively, but
#: for ``A`` (the ampere), which only an upper case ``A`` is. A word of one letter is a unit only
#: inside a compound (``_t_per_h``), or as ``_m`` or ``_t``.
UNIT_WORDS: dict[str, str] = {
    "barg": "bar{g}",
    "bara": "bar{a}",
    "mbarg": "mbar{g}",
    "mbara": "mbar{a}",
    "kpag": "kPa{g}",
    "kpaa": "kPa{a}",
    "degc": "Cel",
    "percent": "%",
    "ppm": "[ppm]",
    "ppb": "[ppb]",
    "kg": "kg",
    "kt": "kt",
    "g": "g",
    "mg": "mg",
    "t": "t",
    "kmol": "kmol",
    "mol": "mol",
    "nm3": "m3{normal}",
    "m3": "m3",
    "m2": "m2",
    "m": "m",
    "mm": "mm",
    "cm": "cm",
    "km": "km",
    "h": "h",
    "hour": "h",
    "hours": "h",
    "s": "s",
    "min": "min",
    "d": "d",
    "day": "d",
    "days": "d",
    "y": "a",
    "a": "a",
    "year": "a",
    "years": "a",
    "w": "W",
    "kw": "kW",
    "mw": "MW",
    "kv": "kV",
    "kwh": "kW.h",
    "mwh": "MW.h",
    "kj": "kJ",
    "mj": "MJ",
    "gj": "GJ",
}
#: The units that may stand alone at the end of a key besides the words of two or more letters.
_ALONE_SHORT = {"m", "t"}
#: Words of one letter that are a unit in upper case only, alone too: the kelvin and the volt
#: (``supply_K``, ``bus_V``); ``A``, the ampere, only inside a compound.
_UPPER_ONLY = {"K": "K", "V": "V"}
#: Pressure units that take a gauge or absolute word after them (``_kPa_a``: ``kPa{a}``).
_PRESSURES = {"kpa": "kPa", "mpa": "MPa", "pa": "Pa", "bar": "bar", "mbar": "mbar"}
#: Units whose quantity a key must name: when the name before the unit does not say it
#: (``supply_degc``, ``operating_hours``), the quantity's word is appended (``supply_temperature``,
#: ``operating_time``), so that no name loses what it measures. ``(units, word, words naming it)``.
_QUANTITY_WORDS: tuple[tuple[frozenset[str], str, tuple[str, ...]], ...] = (
    (
        frozenset(
            {
                "bar{g}",
                "bar{a}",
                "mbar{g}",
                "mbar{a}",
                "kPa{g}",
                "kPa{a}",
                "MPa{g}",
                "MPa{a}",
                "Pa{g}",
                "Pa{a}",
            }
        ),
        "pressure",
        ("pressure",),
    ),
    (frozenset({"Cel", "K"}), "temperature", ("temperature", "temp", "approach")),
    (
        frozenset({"h", "d", "a", "min", "s", "h/a", "d/a"}),
        "time",
        ("time", "duration", "life", "period", "age", "interval"),
    ),
    (frozenset({"kV", "V"}), "voltage", ("voltage",)),
    (
        frozenset({"kW", "MW"}),
        "power",
        ("power", "duty", "load", "rating", "demand", "consumption"),
    ),
)

#: Suffixes of a mapping of fractions keyed by component: ``(suffix, basis, unit)``.
COMPOSITION_SUFFIXES = (
    ("_mol_percent", "mole", "%"),
    ("_mass_percent", "mass", "%"),
    ("_mol_fraction", "mole", "1"),
    ("_mass_fraction", "mass", "1"),
)

ASSUMED = "ASSUMED"
SPECIFIED_MARK = "DESIGN SPECIFICATION"


def _unit_word(word: str, alone: bool) -> str | None:
    if word == "A":
        return None if alone else "A"
    if word in _UPPER_ONLY:
        return _UPPER_ONLY[word]
    if word.lower() == "a" and alone:  # a year only after per (t_per_a), never alone
        return None
    unit = UNIT_WORDS.get(word.lower())
    if unit is None or (alone and len(word) == 1 and word.lower() not in _ALONE_SHORT):
        return None
    return unit


def _tail_unit(words: list[str]) -> str | None:
    """The UCUM unit *words* spell (``kg per m3``: ``kg/m3``, ``kPa a``: ``kPa{a}``), or None."""
    if len(words) == 2 and words[0].lower() in _PRESSURES and words[1].lower() in ("a", "g"):
        return f"{_PRESSURES[words[0].lower()]}{{{words[1].lower()}}}"
    per = [i for i, w in enumerate(words) if w.lower() == "per"]
    if len(per) == 1 and per[0] >= 1 and len(words) - per[0] > 2:
        # one unit over a product of two or more (W per m2 K: W/(m2.K)), each a unit word
        top = [_unit_word(w, False) for w in words[: per[0]]]
        bottom = [_unit_word(w, False) for w in words[per[0] + 1 :]]
        if len(top) != 1 or None in top or None in bottom:
            return None
        return f"{top[0]}/({'.'.join(u for u in bottom if u is not None)})"
    if len(words) % 2 == 0 or any(w.lower() != "per" for w in words[1::2]):
        return None
    alone = len(words) == 1
    units = [_unit_word(w, alone) for w in words[0::2]]
    if None in units:
        return None
    return "/".join(u for u in units if u is not None)


def unit_suffix(key: str) -> tuple[str, str] | None:
    """``(new key, unit)`` for a key whose name ends in a unit, or None.

    The unit is the longest tail of the key's words that spells one (``density_kg_per_m3``:
    ``kg/m3``) and plant-formats reads as UCUM; the new key is the words before it, with the
    quantity's word appended where they do not name it (``supply_degc``:
    ``supply_temperature``). None when no tail spells a unit, the words before it would be
    empty, or the tail is part of a longer one that does not (``cost_eur_per_m3``): a unit
    that is not certain is never written.
    """
    words = key.split("_")
    for start in range(1, len(words)):
        unit = _tail_unit(words[start:])
        if unit is None:
            continue
        stem = words[:start]
        if (
            not "".join(stem)
            or any(w.lower() == "per" for w in stem)  # part of a longer unit it does not read
            # x_m2_K: a unit before it that it does not read, so no temperature; a name of one
            # word is a symbol (T_K)
            or (len(stem) > 1 and _unit_word(stem[-1], False) is not None)
            or _unit_problem(unit)
        ):
            return None
        name = "_".join(stem)
        for units, word, naming in _QUANTITY_WORDS:
            # a name of one letter is the quantity's symbol (T_K, p_bara): it says it
            if unit in units and len(name) > 1 and not any(n in name.lower() for n in naming):
                name = f"{name}_{word}"
        return name, unit
    return None


def _unit_problem(unit: str) -> str | None:
    from chemeascode.integrations.plant_formats import unit_problem

    return unit_problem(unit)


def composition_suffix(key: str) -> tuple[str, str, str] | None:
    """``(new key, basis, unit)`` for a key naming a composition, or None."""
    lower = key.lower()
    for suffix, basis, unit in COMPOSITION_SUFFIXES:
        if lower.endswith(suffix) and len(key) > len(suffix):
            return key[: -len(suffix)], basis, unit
    return None


def legacy_unit(unit: str) -> str | None:
    """The UCUM code that replaces *unit*, from plant-formats' legacy table."""
    from chemeascode.integrations.plant_formats import legacy_unit as replacement

    return replacement(unit)


def ucum(unit: str) -> str:
    """*unit* in UCUM: its replacement when it is a legacy spelling, else itself."""
    return legacy_unit(unit) or unit


# ---- YAML text --------------------------------------------------------------------------------


def scalar(value: Any) -> str:
    """*value* as one YAML scalar that is safe in a flow mapping too, quoted where a YAML 1.1 or
    1.2 reader would read it otherwise."""
    from chemeascode.foundation.yamlsource import yaml_scalar

    return yaml_scalar(value)


def unit_text(unit: str) -> str:
    """A unit as a YAML scalar: plain where safe (``kg/h``), else double-quoted (``"bar{g}"``,
    ``"%"``, ``"1"``)."""
    plain = re.fullmatch(r"[A-Za-z][A-Za-z0-9/._]*", unit)
    return unit if plain else '"' + unit.replace("\\", "\\\\").replace('"', '\\"') + '"'


def quantity_text(value: str, unit: str, extra: dict[str, str] | None = None) -> str:
    """``{value: <value as written>, unit: <unit>, ...}`` (*extra* values already YAML text)."""
    parts = [f"value: {value}", f"unit: {unit_text(unit)}"]
    parts += [f"{key}: {text}" for key, text in (extra or {}).items()]
    return "{" + ", ".join(parts) + "}"


def raw(text: str, node: yaml.Node) -> str:
    """The source text of a scalar *node* as written."""
    return text[node.start_mark.index : node.end_mark.index]


def is_number(node: yaml.Node) -> bool:
    """A plain scalar YAML reads as an int or a float (not a bool, not quoted)."""
    if not isinstance(node, yaml.ScalarNode) or node.style is not None:
        return False
    return node.tag in ("tag:yaml.org,2002:int", "tag:yaml.org,2002:float")


def line_comment(text: str, node: yaml.Node) -> str:
    """The comment on the line where *node* ends, after it (``''`` when none); a ``#`` inside a
    quoted value later on the line (a flow mapping's next value) is no comment."""
    end = node.end_mark.index
    stop = text.find("\n", end)
    rest = text[end : len(text) if stop < 0 else stop]
    at = comment_start(rest, after_value=True)
    return rest[at + 1 :].strip() if at >= 0 else ""


def comment_start(line: str, after_value: bool = False) -> int:
    """Where the comment of *line* starts, or -1: a ``#`` outside quotes, at the line's start
    or after a blank. A quote opens a string only where a value starts (after ``:``, ``,``,
    ``[``, ``{``, ``-`` or at the start), so the apostrophe of ``it's`` opens none. With
    *after_value*, *line* starts just after a value (no value starts at its first character)."""
    quote = ""
    previous = "x" if after_value else ""
    i = 0
    while i < len(line):
        char = line[i]
        if quote:
            if char == quote:
                if quote == "'" and line[i + 1 : i + 2] == "'":
                    i += 2
                    continue
                quote = ""
            elif char == "\\" and quote == '"':
                i += 2
                continue
        elif char in "'\"" and previous in ("", ":", ",", "[", "{", "-", "?"):
            quote = char
        elif char == "#" and (i == 0 and not after_value or line[i - 1 : i] in (" ", "\t")):
            return i
        if not char.isspace():
            previous = char
        i += 1
    return -1


def marker(comment: str) -> str | None:
    """``assumed`` or ``specified`` from the earliest marker in *comment*, or None."""
    upper = comment.upper()
    found = [
        (upper.find(word), name)
        for word, name in ((ASSUMED, "assumed"), (SPECIFIED_MARK, "specified"))
        if word in upper
    ]
    return min(found)[1] if found else None


def compose(text: str) -> yaml.Node | None:
    return yaml.compose(text, Loader=yaml.SafeLoader)


def node_data(node: yaml.Node) -> Any:
    """The data of a composed *node*, as ``yaml.safe_load`` reads it in its document. Never
    re-read a slice of the text: an entry's text in block style starts at its first key, and the
    lines after it are indented deeper, which does not parse on its own."""
    return yaml.SafeLoader("").construct_document(node)


def numbers(data: Any) -> list[float]:
    """Every number in loaded YAML *data*, sorted: a rewrite must keep them all."""
    found: list[float] = []

    def walk(node: Any) -> None:
        if isinstance(node, bool):
            return
        if isinstance(node, (int, float)):
            found.append(float(node))
        elif isinstance(node, dict):
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(data)
    return sorted(found)


@dataclass(frozen=True)
class Edit:
    """Replace ``text[start:end]`` by ``new``."""

    start: int
    end: int
    new: str


def apply(text: str, edits: Iterable[Edit]) -> str:
    """*text* with non-overlapping *edits* applied."""
    ordered = sorted(edits, key=lambda e: e.start)
    for before, after in zip(ordered, ordered[1:], strict=False):
        if after.start < before.end:
            raise ValueError("overlapping edits")
    out, at = [], 0
    for edit in ordered:
        out.append(text[at : edit.start])
        out.append(edit.new)
        at = edit.end
    out.append(text[at:])
    return "".join(out)


def leading_comments(text: str) -> list[str]:
    """The comment lines a file starts with (before its first key; a ``---`` document start
    among them is passed over)."""
    lines = []
    for line in text.splitlines():
        if line.startswith("#"):
            lines.append(line)
        elif line.rstrip() == "---" or line.startswith("--- #"):
            if "#" in line:
                lines.append(line[line.index("#") :])  # ``--- # header``: the comment
        elif line.strip():
            break
    return lines


def content_end(node: yaml.Node) -> int:
    """Where *node*'s own text ends. A block mapping or sequence ends, for the YAML parser, where
    the next token starts, after the comment lines that follow it; its last value ends here. A
    block scalar (``|``, ``>``) ends with its last line indented as its text, before any comment
    or blank line after it."""
    if isinstance(node, yaml.MappingNode) and not node.flow_style and node.value:
        return content_end(node.value[-1][1])
    if isinstance(node, yaml.SequenceNode) and not node.flow_style and node.value:
        return content_end(node.value[-1])
    if isinstance(node, yaml.ScalarNode) and node.style in ("|", ">"):
        return _block_scalar_end(node)
    return node.end_mark.index


def _block_scalar_end(node: yaml.ScalarNode) -> int:
    text = node.end_mark.buffer
    if not isinstance(text, str):
        return node.end_mark.index
    start, end = node.start_mark.index, node.end_mark.index
    lines = text[start:end].split("\n")
    indent = None  # the indentation of the block's text
    # the indicator, after a tag or an anchor too (``!!str |2``, ``&n |2``)
    indicator = re.search(r"(?:^|\s)(?:[|>][+-]?([1-9])|[|>]([1-9])[+-]?)", lines[0])
    if indicator:
        # an explicit indentation indicator: the text is that much deeper than its parent's
        # line, whatever its first line starts with
        own = text.rfind("\n", 0, start) + 1
        parent = len(text[own:start]) - len(text[own:start].lstrip())
        indent = parent + int(indicator.group(1) or indicator.group(2))
    last = start + len(lines[0])  # after the indicator line (an empty block)
    at = start + len(lines[0]) + 1
    for line in lines[1:]:
        if line.strip():
            width = len(line) - len(line.lstrip())
            if indent is None:
                indent = width
            if width < indent:
                break  # a less-indented line (a comment) is after the block
            last = at + len(line)
        at += len(line) + 1
    return min(last, end)


def line_end(text: str, index: int) -> int:
    """The index of the end of the line *index* is on: where the comments of later lines start
    (a comment on that line belongs to what ends there)."""
    stop = text.find("\n", index)
    return len(text) if stop < 0 else stop


def string_lines(text: str) -> dict[int, int]:
    """The 0-based lines of *text* a multi-line value spans, each with the column from which a
    comment may start on it: none on a block scalar's text lines (``|``, ``>``) or inside a
    quoted or plain value; after the value's end on its last line."""
    try:
        root = yaml.compose(text)
    except yaml.YAMLError:
        return {}
    found: dict[int, int] = {}
    stack = [root] if root is not None else []
    never = 10**9
    while stack:
        node = stack.pop()
        if isinstance(node, yaml.MappingNode):
            stack += [n for pair in node.value for n in pair]
        elif isinstance(node, yaml.SequenceNode):
            stack += node.value
        elif isinstance(node, yaml.ScalarNode) and node.end_mark.line > node.start_mark.line:
            if node.style in ("|", ">"):
                last = text.count("\n", 0, content_end(node))
                found.update(dict.fromkeys(range(node.start_mark.line + 1, last + 1), never))
            else:
                end = node.end_mark.line
                found.update(dict.fromkeys(range(node.start_mark.line + 1, end), never))
                found[end] = node.end_mark.column
    return found


def comment_lines(text: str) -> list[tuple[int, str]]:
    """``(line, comment)`` of every comment of *text* (1-based lines, the text after ``#``):
    outside quotes, block scalars and multi-line values."""
    inside = string_lines(text)
    found = []
    for number, line in enumerate(text.splitlines()):
        start = inside.get(number, 0)
        if start >= len(line):
            continue
        at = comment_start(line[start:], after_value=start > 0)
        if at >= 0:
            found.append((number + 1, line[start + at + 1 :].strip()))
    return found


def comments_between(text: str, start: int, end: int) -> list[str]:
    """The comment-only lines of ``text[start:end]``, stripped of their indentation."""
    return [ln.strip() for ln in text[start:end].splitlines() if ln.strip().startswith("#")]


def mapping_items(node: yaml.Node) -> Iterator[tuple[str, yaml.Node, yaml.Node]]:
    """``(key, key node, value node)`` of a mapping node with scalar keys."""
    if isinstance(node, yaml.MappingNode):
        for key, value in node.value:
            if isinstance(key, yaml.ScalarNode):
                yield key.value, key, value


def item_line(node: yaml.Node) -> int:
    return node.start_mark.line + 1


# ---- the plan ---------------------------------------------------------------------------------


@dataclass
class Change:
    """One file the migration writes: rewritten in place (``before`` set), created, or removed
    (``after`` None)."""

    path: Path
    name: str
    after: str | None
    before: str | None
    what: str

    @property
    def removes(self) -> bool:
        return self.after is None

    def diff(self) -> str:
        before = (self.before or "").splitlines(keepends=True)
        after = (self.after or "").splitlines(keepends=True)
        old = f"a/{self.name}" if self.before is not None else "/dev/null"
        new = f"b/{self.name}" if self.after is not None else "/dev/null"
        return "".join(difflib.unified_diff(before, after, old, new))


class WriteFailed(Exception):
    """The migration could not be written; nothing of it was (:meth:`Migration.write`)."""

    def __init__(self, found: Finding) -> None:
        super().__init__(found.message)
        self.finding = found


@dataclass
class Migration:
    """The changes ``cheme migrate --to plant-formats`` makes, and what it could not do."""

    root: Path
    changes: list[Change] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    #: Files removed once every change is written (a sheet's XML replaced by its YAML, #484).
    removals: list[Path] = field(default_factory=list)
    #: The command that writes it, which the hint of a failed write names.
    command: str = "cheme migrate --to plant-formats --write"

    @property
    def refused(self) -> bool:
        return any(f.level == "error" for f in self.findings)

    def diff(self) -> str:
        return "".join(change.diff() for change in self.changes)

    def write(self) -> list[Path]:
        """Write every change and make every removal, all of them or none; returns the files
        written.

        Each file is written to a temporary file beside it first, with the mode the file has
        (a new one the mode the umask gives), then renamed over it; a file that is a symlink in
        the repository is written through to the file it names. A failure on the way (a
        read-only directory, a full disk) takes back what was renamed and removes what was
        staged, so the plant is left as it was.

        Raises
        ------
        WriteFailed
            With the finding that says which file could not be written and why.
        """
        import os
        import stat
        import tempfile

        umask = os.umask(0)
        os.umask(umask)
        root = self.root.resolve()
        created: list[Path] = []
        staged: list[tuple[Path, Path, Change]] = []
        done: list[tuple[Path, bytes | None, int | None]] = []
        current: Change | None = None
        try:
            for change in self.changes:
                current = change
                target = change.path.resolve() if change.path.is_symlink() else change.path
                if not target.resolve().is_relative_to(root):
                    raise OSError(0, "it is a symlink out of the repository; not written")
                if change.removes:
                    continue  # removed after every other file is staged (below)
                for folder in reversed([target.parent, *target.parent.parents]):
                    if not folder.exists() and folder not in created:
                        created.append(folder)
                target.parent.mkdir(parents=True, exist_ok=True)
                mode = stat.S_IMODE(target.stat().st_mode) if target.exists() else 0o666 & ~umask
                handle, name = tempfile.mkstemp(
                    dir=target.parent, prefix=f".{target.name}.", suffix=".tmp"
                )
                with os.fdopen(handle, "wb") as out:
                    out.write(change.after.encode("utf-8"))
                os.chmod(name, mode)
                staged.append((Path(name), target, change))
            for temporary, target, change in staged:
                current = change
                before = target.read_bytes() if target.exists() else None
                os.replace(temporary, target)
                done.append((target, before, None))
            for change in self.changes:
                if not change.removes:
                    continue
                current = change
                target = change.path
                if target.is_file():
                    before, mode = target.read_bytes(), stat.S_IMODE(target.stat().st_mode)
                    target.unlink()
                    done.append((target, before, mode))
            for path in self.removals:
                where = path.resolve()
                name = (
                    where.relative_to(root).as_posix() if where.is_relative_to(root) else str(path)
                )
                current = Change(path, name, "", None, "removed")
                before, mode = path.read_bytes(), stat.S_IMODE(path.stat().st_mode)
                path.unlink()
                done.append((path, before, mode))
        except OSError as failure:
            for path, before, mode in reversed(done):  # take back what was renamed, mode kept
                if before is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_bytes(before)
                    if mode is not None:  # a removed file comes back with its mode
                        os.chmod(path, mode)
            for temporary, _, _ in staged:
                temporary.unlink(missing_ok=True)
            for folder in reversed(created):
                if folder.is_dir() and not any(folder.iterdir()):
                    folder.rmdir()
            name = current.name if current is not None else "."
            raise WriteFailed(
                finding(
                    name,
                    "error",
                    INVALID,
                    f"not written: {failure.strerror or failure}; nothing of the migration was "
                    "written",
                    hint="make the plant's files writable (or free space), then run "
                    f"`{self.command}` again",
                )
            ) from failure
        removed = {*self.removals, *(c.path for c in self.changes if c.removes)}
        return [path for path, _, _ in done if path not in removed]


def finding(
    file: str,
    level: str,
    rule: str,
    message: str,
    *,
    line: int | None = None,
    ids: list[str] | None = None,
    hint: str = "",
    key: str = "",
) -> Finding:
    return Finding(file, level, rule, message, line=line, ids=ids or [], hint=hint, key=key)  # type: ignore[arg-type]
