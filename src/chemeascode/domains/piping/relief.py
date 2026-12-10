"""Relief devices against the equipment they protect (ADR 0098).

``cheme.relief-set-pressure``: a relief device of ``piping/special-items.yaml`` set above what
the item it protects allows. ASME BPVC VIII-1 UG-134(a) (UG-153 in the 2019 and later editions
with Section XIII) limits the set pressure against the vessel's MAWP (UG-98): one device at or
below the MAWP, additional devices up to 105 % of it, supplementary devices for external fire
up to 110 %.

- An **error** only where the protected item's datasheet states its MAWP (``design.mawp_barg``)
  and the device is set above 110 % of it: no device may be set there.
- A **warning** where it is set above the stated MAWP (allowed only for an additional or a fire
  device, which the plant then says), and, with no MAWP stated, above the design pressure: the
  MAWP is known from the mechanical design and is often above the design pressure.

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


#: Fractions of the MAWP a device may be set at: an additional device (UG-134(a)), a
#: supplementary device for external fire (UG-134(b)).
ADDITIONAL = 1.05
FIRE = 1.10
#: Datasheet design keys of the MAWP.
MAWP_KEYS = ("mawp_barg", "maximum_allowable_working_pressure_barg")


def stated_mawp(workspace: Workspace) -> dict[str, float]:
    """The MAWP (barg) each datasheet states under ``design``."""
    from chemeascode.domains.equipment.design_checks import _sheets, _value

    found = {}
    for sheet in _sheets(workspace):
        design = sheet.data.get("design")
        if not isinstance(design, dict):
            continue
        for key in MAWP_KEYS:
            value, unit = _value(design.get(key))
            if value is not None and unit in ("", "barg", "bar(g)"):
                found[sheet.tag] = value
                break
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
    mawps: dict[str, float] | None = None
    entries = None
    findings: list[Finding] = []
    for index, item in enumerate(items):
        if item.set_pressure_barg is None or not item.line:
            continue
        protected = protected_item(item, lines, equipment)
        if protected is None:
            continue
        if mawps is None:
            mawps = stated_mawp(workspace)
        set_barg = float(item.set_pressure_barg)
        mawp = mawps.get(protected.tag.strip())
        design = protected.design_pressure_barg
        where = f"of {protected.tag}, which it protects (line {item.line})"
        if mawp is not None and mawp > 0:
            if set_barg > FIRE * mawp + SLACK_BAR:
                level, message = (
                    "error",
                    f"{item.tag} is set at {set_barg:g} barg, above 110 % of the MAWP "
                    f"{mawp:g} barg {where}: no device, not even one for fire, may be set there",
                )
            elif set_barg > mawp + SLACK_BAR:
                level, message = (
                    "warning",
                    f"{item.tag} is set at {set_barg:g} barg, above the MAWP {mawp:g} barg "
                    f"{where}: allowed only for an additional device (up to "
                    f"{ADDITIONAL * mawp:.4g} barg) or one for external fire (up to "
                    f"{FIRE * mawp:.4g} barg)",
                )
            else:
                continue
        elif design is not None and design > 0 and set_barg > float(design) + SLACK_BAR:
            level, message = (
                "warning",
                f"{item.tag} is set at {set_barg:g} barg, above the design pressure "
                f"{float(design):g} barg {where}; no MAWP is stated to judge it by",
            )
        else:
            continue
        if entries is None:
            entries = _entries(path, workspace.list_key("piping_items"), len(items))
        findings.append(
            Finding(
                workspace.relative(path),
                level,  # type: ignore[arg-type]
                "cheme.relief-set-pressure",
                message,
                line=entries[index].line if index < len(entries) else None,
                ids=[item.tag, protected.tag],
                hint="set the first device at or below the MAWP (ASME VIII-1 UG-134(a)/UG-153), "
                "an additional one up to 105 % and a fire one up to 110 % of it; state the MAWP "
                "on the protected item's datasheet (design.mawp_barg) once the mechanical design "
                "gives it, and say in the device's notes which case it is",
                key=f"{item.tag}/{protected.tag}",
            )
        )
    return findings
