"""``cheme.control-fail-open-letdown`` (warning): a level loop's let-down valve that fails open
across a drop in design pressure (ADR 0098).

A level valve on the liquid outlet of a vessel lets the liquid down to a system designed for a
lower pressure. If it fails open (air or signal lost) the vessel drains and its gas follows the
liquid into the downstream system: gas blowby (API 521 / ISO 23251, "gas blowby", among the
causes of overpressure to be considered). The usual fail-safe choice for such a valve is to fail
closed; failing open makes blowby the valve's failure mode, which the downstream relief must
then be shown to take. This is a screening rule: it reports the combination, it does not judge
the relief.

The valve's line is the one the P&ID draws it in (its PipingNetworkSystem); the systems are the
equipment that line starts and ends at (``piping/line-list.yaml``, through header lines a few
steps), and their design pressures those of the equipment list.
"""

from __future__ import annotations

from typing import Any

from chemeascode.foundation.findings import Finding
from chemeascode.foundation.workspace import LIST_FILES, Workspace
from chemeascode.foundation.yamlsource import _compose, _yaml_line

#: Lines followed from the valve's line to the equipment at each end.
MAX_STEPS = 4


def _first(text: str | None) -> str:
    words = (text or "").strip().split()
    return words[0] if words else ""


def _end(line: Any, lines: dict[str, Any], equipment: dict[str, Any], side: str) -> Any:
    """The equipment the line reaches on *side* (``from_`` or ``to``), through other lines.
    Upstream, a pump is passed to the vessel on its suction: the pump's design pressure is its
    discharge's, while gas blowby comes from the vessel whose level is lost."""
    current = line
    for _ in range(MAX_STEPS):
        tag = _first(getattr(current, side))
        if tag in equipment:
            item = equipment[tag]
            if side == "from_" and "Pump" in (item.type or ""):
                suction = next((ln for ln in lines.values() if _first(ln.to) == tag), None)
                if suction is not None and suction is not current:
                    current = suction
                    continue
                return None
            return item
        if tag in lines and lines[tag] is not current:
            current = lines[tag]
            continue
        return None
    return None


def fail_position_findings(
    workspace: Workspace, sheets: dict[str, Any], parsed: dict[str, Any]
) -> list[Finding]:
    from chemeascode.domains.piping.piping_items import drawn_piping_items

    loops, lines_list, equipment_list = (
        parsed.get("loops"),
        parsed.get("lines"),
        parsed.get("equipment"),
    )
    if loops is None or lines_list is None or equipment_list is None or not sheets:
        return []
    drawn = drawn_piping_items(sheets)
    lines = {line.number.strip(): line for line in lines_list.lines}
    equipment = {e.tag.strip(): e for e in equipment_list.equipment}
    name = LIST_FILES["loops"]
    document = None
    findings: list[Finding] = []
    for i, loop in enumerate(loops.loops):
        if loop.variable != "level":
            continue
        for j, element in enumerate(loop.final_elements):
            if element.fail != "open" or element.kind not in (None, "valve"):
                continue
            on = next((d.line for d in drawn.get(element.tag.strip(), []) if d.line), None)
            line = lines.get(on or "")
            if line is None:
                continue
            upstream = _end(line, lines, equipment, "from_")
            downstream = _end(line, lines, equipment, "to")
            if upstream is None or downstream is None:
                continue
            high, low = upstream.design_pressure_barg, downstream.design_pressure_barg
            if high is None or low is None or high <= low:
                continue
            if document is None:
                document = _compose(workspace.root / name)
            findings.append(
                Finding(
                    name,
                    "warning",
                    "cheme.control-fail-open-letdown",
                    f"{loop.id}: {element.tag} fails open on line {line.number}, from "
                    f"{upstream.tag} (design {high:g} barg) to {downstream.tag} (design {low:g} "
                    "barg): loss of air or signal drains the vessel and sends its gas into the "
                    "lower-pressure system (gas blowby)",
                    line=_yaml_line(document, ["loops", i, "final_elements", j, "fail"]),
                    ids=[loop.id, element.tag],
                    hint="a let-down valve usually fails closed; if it must fail open, show that "
                    f"{downstream.tag}'s relief takes the blowby of a fully open {element.tag} "
                    "(API 521, gas blowby) and say so in the loop's rationale",
                    key=f"{loop.id}/{element.tag}",
                )
            )
    return findings
