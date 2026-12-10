"""Relief devices against the equipment they protect (ADR 0098).

``cheme.relief-set-pressure`` (error): a relief device of ``piping/special-items.yaml`` set
above the design pressure of the item it protects. ASME BPVC VIII-1 UG-134(a) (UG-153 in the
2019 and later editions with Section XIII): at least one device is set at or below the vessel's
MAWP. The MAWP (UG-98) is at least the design pressure and is known only from the vessel's
mechanical design, so until then the design pressure stands for it. Additional devices up to
105 % and supplementary fire devices up to 110 % of the MAWP are the code's exceptions; where a
plant uses one, it states the vessel's MAWP as its design pressure (an error is not accepted).

The protected item is the equipment the device's own line starts at (``from`` of
``piping/line-list.yaml``, a nozzle ``V-501 N4`` read as its tag). Nothing else is inferred: a
line that starts at another line (a header, or the device's outlet line, which some lists give
as its line) leaves the protected item unknown, and a machine (pump, compressor, turbine) is the
pressure source, not what a device on its discharge protects (that is the piping beyond its
check valve, with its own class rating).
"""

from __future__ import annotations

from typing import Any

from chemeascode.foundation.findings import Finding
from chemeascode.foundation.workspace import Workspace
from chemeascode.foundation.yamlsource import _entries

#: bar: a set pressure written rounded.
SLACK_BAR = 0.01
#: Equipment types (substrings of the list's ``type``) that raise pressure: never the item a
#: device on their line protects.
MACHINES = ("Pump", "Compressor", "Blower", "Fan", "Turbine", "Expander")


def protected_item(item: Any, lines: dict[str, Any], equipment: dict[str, Any]) -> Any:
    """The equipment-list item the device *item* protects, or None when its line does not
    start at one, or starts at a machine."""
    line = lines.get((item.line or "").strip())
    if line is None:
        return None
    start = (line.from_ or "").strip()
    found = equipment.get(start.split()[0] if start else "")
    if found is None or any(word in (found.type or "") for word in MACHINES):
        return None
    return found


def relief_findings(workspace: Workspace, parsed: dict[str, Any]) -> list[Finding]:
    """``cheme.relief-set-pressure``: needs the special items, the line and equipment lists."""
    items_list, lines_list, equipment_list = (
        parsed.get("piping_items"),
        parsed.get("lines"),
        parsed.get("equipment"),
    )
    path = workspace.list_file("piping_items")
    if items_list is None or lines_list is None or equipment_list is None or path is None:
        return []
    lines = {line.number.strip(): line for line in lines_list.lines}
    equipment = {e.tag.strip(): e for e in equipment_list.equipment}
    items = list(items_list.piping_items)
    entries = None
    findings: list[Finding] = []
    for index, item in enumerate(items):
        if item.set_pressure_barg is None or not item.line:
            continue
        protected = protected_item(item, lines, equipment)
        if protected is None or protected.design_pressure_barg is None:
            continue
        design = float(protected.design_pressure_barg)
        if design <= 0 or item.set_pressure_barg <= design + SLACK_BAR:
            continue
        if entries is None:
            entries = _entries(path, workspace.list_key("piping_items"), len(items))
        findings.append(
            Finding(
                workspace.relative(path),
                "error",
                "cheme.relief-set-pressure",
                f"{item.tag} is set at {item.set_pressure_barg:g} barg, above the design "
                f"pressure {design:g} barg of {protected.tag}, which it protects (line "
                f"{item.line})",
                line=entries[index].line if index < len(entries) else None,
                ids=[item.tag, protected.tag],
                hint="set the device at or below the protected item's design pressure (ASME "
                "VIII-1 UG-134(a)/UG-153), or raise the design pressure in the equipment list "
                "and datasheet if the vessel is designed for it",
                key=f"{item.tag}/{protected.tag}",
            )
        )
    return findings
