"""``cheme mtp propose``: what the plant supports as a module type package (ADR 0117).

This reads ``process/narrative.md`` (its sections), ``control/sequences.yaml``,
``control/loops.yaml`` and ``control/cause-effect.yaml``, and proposes the ``control/mtp.yaml``
entries they support, each with the evidence for it. It writes nothing: the automation interface
is a contract, and a person accepts it. What the proposal does not know -- the OPC UA endpoint,
the node identifiers, the supplier's product and version -- is left for the author, marked
``TBD``.

The mapping, and what each part of it rests on:

- a **module type** per section of the control narrative. A section already groups the equipment,
  loops, sequences and interlocks that belong together, which is the extent of a module; without
  sections, one type for the whole plant;
- a **service** per sequence of the section: a sequence is what the plant does on command, which
  is what a service is;
- one **procedure** per service, named after the sequence's mode (``normal`` is the default
  procedure);
- a **procedure parameter** per setpoint the sequence's steps write, with the unit and limits of
  the target it writes;
- a **process value** (out) per loop of the section, from the loop's primary measurement, scaled
  by the loop's ``low`` and ``high`` targets where it has them;
- an **alarm** per loop alarm and per interlock of the section.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from chemeascode.foundation.workspace import Workspace

#: The MTP procedure name of a sequence mode.
_MODE_NAME = {
    "startup": "Startup",
    "shutdown": "Shutdown",
    "abnormal": "Abnormal",
    "normal": "Normal",
    "other": "Default",
}


def element_name(text: str) -> str:
    """*text* (a tag, a loop or a sequence id) as an MTP element name: ``FIC-4101`` becomes
    ``FIC4101``, ``seq-ferment-start`` becomes ``SeqFermentStart``."""
    parts = [part for part in re.split(r"[^A-Za-z0-9]+", text) if part]
    if not parts:
        return "Item"
    name = "".join(part if part.isupper() else part[:1].upper() + part[1:] for part in parts)
    return name if name[:1].isalpha() else f"X{name}"


@dataclass
class Entry:
    """One proposed entry: the mapping it goes in, and the evidence for it."""

    #: Where it belongs: ``typical``/``<type id>``/``services``, and so on.
    path: tuple[str, ...]
    #: The entry itself, ready to be written into control/mtp.yaml.
    data: dict[str, Any]
    #: Why the plant supports it, in one line.
    evidence: str


@dataclass
class Proposal:
    """What ``cheme mtp propose`` found."""

    typical: list[dict[str, Any]] = field(default_factory=list)
    instances: list[dict[str, Any]] = field(default_factory=list)
    entries: list[Entry] = field(default_factory=list)
    #: What the plant does not say and the author has to (one line each).
    open_points: list[str] = field(default_factory=list)
    #: Why there is nothing to propose, when there is nothing.
    empty: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "typical": self.typical,
            "instances": self.instances,
            "evidence": [
                {"path": "/".join(e.path), "id": e.data.get("id"), "why": e.evidence}
                for e in self.entries
            ],
            "open": self.open_points,
            "empty": self.empty,
        }


def _target(targets: list[Any], kind: str) -> Any:
    return next((t for t in targets if t.kind == kind), None)


def _unit(loop: Any) -> str | None:
    """The unit *loop* states for what it controls, or None.

    A unit is never guessed from the variable: a flow may be mass, volume or standard volume, and
    one proposed from the word would be accepted without anybody deciding it. A value with no unit
    is written with MTP's 1998 and reported (``cheme.mtp-incomplete``), which points at the loop
    where the unit belongs.
    """
    for target in loop.targets:
        if target.unit:
            return target.unit
    return None


class _Proposer:
    def __init__(self, workspace: Workspace) -> None:
        from chemeascode.domains.control.documents import load_documents

        self.workspace = workspace
        parsed = workspace.parsed_lists(("loops", "sequences", "interlocks", "equipment"))
        self.loops = {loop.id: loop for loop in getattr(parsed.get("loops"), "loops", [])}
        self.sequences = {s.id: s for s in getattr(parsed.get("sequences"), "sequences", [])}
        self.interlocks = {i.id: i for i in getattr(parsed.get("interlocks"), "interlocks", [])}
        documents = load_documents(workspace)
        narrative = documents.get("narrative")
        front = narrative.front if narrative is not None else None
        self.sections = list(getattr(front, "sections", []) or [])
        self.proposal = Proposal()

    def run(self) -> Proposal:
        if not self.loops and not self.sequences:
            self.proposal.empty = (
                "control/loops.yaml and control/sequences.yaml hold nothing: an MTP describes "
                "the services and process values of a module, and those two files are where a "
                "plant says what they are (skills control-loops, control-sequences)"
            )
            return self.proposal
        groups = self._groups()
        for group in groups:
            self._typical(group)
        self.proposal.open_points.append(
            "class_libraries: where the CAEX class libraries the manifest names "
            "(MTPServiceSUCLib, MTPDataAssemblySUCLib, MTPATLib, ...) are published. The plant "
            "files cannot know it and the package carries no copy of the standard's class model, "
            "so without it only a reader that takes the class paths as text resolves them "
            "(cheme.mtp-classlib, core#568)"
        )
        return self.proposal

    def _groups(self) -> list[dict[str, Any]]:
        """The module extents: one per narrative section, else one for the whole plant."""
        if self.sections:
            return [
                {
                    "id": section.id,
                    "title": section.title,
                    "equipment": list(section.equipment),
                    "loops": [i for i in section.loops if i in self.loops],
                    "sequences": [i for i in section.sequences if i in self.sequences],
                    "interlocks": [i for i in section.interlocks if i in self.interlocks],
                    "why": f"section {section.id} of process/narrative.md",
                }
                for section in self.sections
            ]
        self.proposal.open_points.append(
            "process/narrative.md declares no sections, so this is one module type for the whole "
            "plant: split it per module, and say in each instance which equipment it covers"
        )
        return [
            {
                "id": "plant",
                "equipment": [],
                "loops": list(self.loops),
                "sequences": list(self.sequences),
                "interlocks": list(self.interlocks),
                "why": "the whole plant (process/narrative.md declares no sections)",
                "title": self._plant_name(),
            }
        ]

    def _plant_name(self) -> str:
        """The plant's own name, for the one type a sectionless plant proposes."""
        try:
            return self.workspace.config().name
        except Exception:  # noqa: BLE001  (validate reports a plant.yaml that does not read)
            return ""

    def _typical(self, group: dict[str, Any]) -> None:
        type_id = group["id"]
        services = [self._service(type_id, sid) for sid in group["sequences"]]
        values = [self._value(type_id, lid) for lid in group["loops"]]
        alarms = self._alarms(type_id, group)
        if not services and not values:
            return
        self.proposal.typical.append(
            {
                "id": type_id,
                "title": group["title"] or type_id,
                "manufacturer": "TBD",
                "product": "TBD",
                "version": "TBD",
                "services": services,
                "process_values": values,
                "alarms": alarms,
            }
        )
        self.proposal.instances.append(
            {
                "id": f"{type_id}-1",
                "typical": type_id,
                "equipment": group["equipment"],
                "endpoint": "",
                "namespace": "",
            }
        )
        self.proposal.open_points.append(
            f"{type_id}: the endpoint, the namespace URI and the supplier's manufacturer, "
            "product and version are not in the plant files; the author declares them"
        )

    def _service(self, type_id: str, sequence_id: str) -> dict[str, Any]:
        sequence = self.sequences[sequence_id]
        name = element_name(sequence_id)
        procedure = {
            "id": _MODE_NAME.get(sequence.mode, "Default"),
            "title": sequence.title,
            "default": sequence.mode == "normal",
            "parameters": self._parameters(sequence),
            "from": {"sequence": sequence_id},
        }
        service = {
            "id": name,
            "title": sequence.title or sequence_id,
            "procedures": [procedure],
            "from": {"sequence": sequence_id},
            "provenance": "given",
            "source": f"control/sequences.yaml: {sequence_id}",
        }
        self.proposal.entries.append(
            Entry(
                ("typical", type_id, "services"),
                service,
                f"sequence {sequence_id} ({sequence.mode}, {len(sequence.steps)} "
                f"step{'' if len(sequence.steps) == 1 else 's'}) is what the plant does on "
                "command",
            )
        )
        return service

    def _parameters(self, sequence: Any) -> list[dict[str, Any]]:
        """One parameter per setpoint the sequence's steps write."""
        seen: dict[str, dict[str, Any]] = {}
        for step in sequence.steps:
            for action in step.actions:
                if action.action != "setpoint" or action.loop is None:
                    continue
                loop = self.loops.get(action.loop)
                unit = action.setpoint.unit or (_unit(loop) if loop else None)
                name = element_name(action.loop)
                if name in seen:
                    continue
                parameter: dict[str, Any] = {
                    "id": name,
                    "title": loop.title if loop else action.loop,
                    "kind": "analogue",
                    "from": {"loop": action.loop},
                    "provenance": "given",
                    "source": f"control/sequences.yaml: {sequence.id}, step {step.id}",
                }
                if unit:
                    parameter["unit"] = unit
                if action.setpoint.value is not None:
                    parameter["default"] = action.setpoint.value
                if loop is not None:
                    low = _target(loop.targets, "low")
                    high = _target(loop.targets, "high")
                    if low is not None and low.value is not None:
                        parameter["minimum"] = low.value
                    if high is not None and high.value is not None:
                        parameter["maximum"] = high.value
                seen[name] = parameter
        return list(seen.values())

    def _value(self, type_id: str, loop_id: str) -> dict[str, Any]:
        loop = self.loops[loop_id]
        measurement = next(iter(loop.measurement), None)
        tag = measurement.tag if measurement is not None else loop_id
        value: dict[str, Any] = {
            "id": element_name(tag),
            "title": loop.title or loop_id,
            "direction": "out",
            "kind": "analogue",
            "from": {"instrument": tag} if measurement is not None else {"loop": loop_id},
            "provenance": "given",
            "source": f"control/loops.yaml: {loop_id}",
        }
        unit = _unit(loop)
        if unit:
            value["unit"] = unit
        for name, kind in (("minimum", "low"), ("maximum", "high")):
            target = _target(loop.targets, kind)
            if target is not None and target.value is not None:
                value[name] = target.value
        self.proposal.entries.append(
            Entry(
                ("typical", type_id, "process_values"),
                value,
                f"loop {loop_id} measures {tag}" + (f" ({loop.variable})" if loop.variable else ""),
            )
        )
        return value

    def _alarms(self, type_id: str, group: dict[str, Any]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for loop_id in group["loops"]:
            loop = self.loops[loop_id]
            for alarm in loop.alarms:
                name = element_name(f"{alarm.tag}-{alarm.condition}")
                if name in seen:
                    continue
                seen.add(name)
                entry = {
                    "id": name,
                    "title": alarm.tag,
                    "text": alarm.response or "",
                    "from": {"loop": loop_id},
                }
                out.append(entry)
                self.proposal.entries.append(
                    Entry(
                        ("typical", type_id, "alarms"),
                        entry,
                        f"loop {loop_id} alarms on {alarm.tag} {alarm.condition}",
                    )
                )
        for interlock_id in group["interlocks"]:
            name = element_name(interlock_id)
            if name in seen:
                continue
            seen.add(name)
            interlock = self.interlocks[interlock_id]
            entry = {
                "id": name,
                "title": interlock.title or interlock_id,
                "from": {"interlock": interlock_id},
            }
            out.append(entry)
            self.proposal.entries.append(
                Entry(
                    ("typical", type_id, "alarms"),
                    entry,
                    f"interlock {interlock_id} of control/cause-effect.yaml trips in this "
                    "section; the module publishes that it did",
                )
            )
        return out


def propose(workspace: Workspace) -> Proposal:
    """What the plant at *workspace* supports as a module type package."""
    return _Proposer(workspace).run()


def as_yaml(proposal: Proposal) -> str:
    """*proposal* as the ``control/mtp.yaml`` a person would start from, with the evidence for
    each entry as a comment above it."""
    import yaml

    if proposal.empty:
        return f"# {proposal.empty}\n"
    why = {(tuple(entry.path), entry.data.get("id")): entry.evidence for entry in proposal.entries}
    out = [
        "# Proposed by `cheme mtp propose` from the control register; nothing here is decided.",
        "# The MTP is an interface contract (ADR 0117): accept what is right, delete what is",
        "# not, and say in `notes` why. `from:` is the evidence, never the definition.",
        "schema: cheme/mtp/v1",
        "",
    ]
    out.append("typical:")
    for module in proposal.typical:
        out.append(_block(module, why, ("typical", module["id"])))
    out.append("")
    out.append("instances:")
    for instance in proposal.instances:
        out.append(_indent(yaml.safe_dump([instance], sort_keys=False, allow_unicode=True), 2))
    if proposal.open_points:
        out.append("")
        out.append("# What the plant files do not say, and the author must:")
        out += [f"#   - {point}" for point in proposal.open_points]
    return "\n".join(out).rstrip() + "\n"


def _block(module: dict[str, Any], why: dict[tuple[Any, str], str], path: tuple[str, ...]) -> str:
    """One ``typical`` entry as YAML, with an evidence comment above each child."""
    import yaml

    head = {k: v for k, v in module.items() if k not in ("services", "process_values", "alarms")}
    lines = [_indent(yaml.safe_dump([head], sort_keys=False, allow_unicode=True), 2).rstrip()]
    for key in ("services", "process_values", "alarms"):
        items = module.get(key) or []
        if not items:
            continue
        lines.append(f"    {key}:")
        for item in items:
            reason = why.get(((*path, key), item.get("id")))
            if reason:
                lines.append(f"      # {reason}")
            lines.append(
                _indent(yaml.safe_dump([item], sort_keys=False, allow_unicode=True), 6).rstrip()
            )
    return "\n".join(lines)


def _indent(text: str, spaces: int) -> str:
    pad = " " * spaces
    return "\n".join(pad + line if line else line for line in text.rstrip().splitlines())
