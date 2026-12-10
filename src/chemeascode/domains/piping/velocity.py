"""``cheme.line-velocity`` (warning): a line's flow against its size (ADR 0098).

For each line of ``piping/line-list.yaml`` that a flowsheet stream links (``links: [{target:
line, ref: ...}]``), the velocity ``m / (rho A)`` of each linked stream in each case, against the
limit of its service. The inside diameter is the line's DN in schedule 40 (ASSUMED: the line
list gives no schedule; above DN 600, where the table stops, the DN in mm). The phase and the
density are the screening estimates of :mod:`chemeascode.domains.process.phase_screen` (a
stated phase or a current calculated density wins). A two-phase stream is not judged: a
single-phase velocity limit does not apply to it. The limits are the package's screening
values (``data/line-velocities.yaml``), or the plant's own criteria (``line_velocities`` of
``process/design-basis.yaml``).

A stream may link several lines. Lines that chain through each other (one's ``to`` is where
another's ``from`` starts, or names it) carry the stream in series, each at its whole flow;
chains that do not connect are parallel branches (two loading lines, the arms of two berths),
and the flow is taken as split equally over them (ASSUMED, said in the finding).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import yaml

from chemeascode.foundation.findings import Finding
from chemeascode.foundation.workspace import Workspace
from chemeascode.foundation.yamlsource import _entries

DATA = Path(__file__).parent / "data" / "line-velocities.yaml"
#: The schedule assumed where the line list gives none.
SCHEDULE = "40"
#: K: water vapour this close to its (estimated) saturation temperature counts as saturated
#: steam; the margin of the estimate (phase_screen) near atmospheric pressure.
SATURATION_MARGIN_K = 2.0
#: K: a stream whose estimated phase changes within this of its temperature is not judged (the
#: phase screening's accuracy near the boiling point, about 1 K: phase_screen). A liquid taken
#: for a vapour would be off by a factor of hundreds.
PHASE_MARGIN_K = 1.0
#: mole fraction of water above which a vapour is steam.
STEAM_PURITY = 0.99


@dataclass(frozen=True)
class Limit:
    max_m_s: float
    basis: str


@cache
def _package_limits() -> dict[str, Limit]:
    """The package's screening limits (read once)."""
    table = yaml.safe_load(DATA.read_text(encoding="utf-8"))["velocities"]
    return {k: Limit(float(v["max_m_s"]), str(v["basis"])) for k, v in table.items()}


def limits(basis: Any, number: str) -> dict[str, Limit]:
    """The limit of each service for line *number*: the plant's (design basis; an entry naming
    the line wins over one for every line), else the package's."""
    from fnmatch import fnmatchcase

    found = dict(_package_limits())
    entries = list(getattr(basis, "line_velocities", None) or [])
    for entry in [e for e in entries if not e.lines] + [e for e in entries if e.lines]:
        if entry.lines and not any(fnmatchcase(number, glob) for glob in entry.lines):
            continue
        found[entry.service] = Limit(entry.max_m_s, f"process/design-basis.yaml: {entry.source}")
    return found


def inside_diameter_m(nominal: str) -> tuple[float, str] | None:
    """The inside diameter (m) of a line's DN, and how it was taken."""
    from chemeascode.domains.piping.pipe_data import parse_dn
    from chemeascode.domains.process.hydraulics import inside_diameter

    dn = parse_dn(nominal or "")
    if not dn:
        return None
    found = inside_diameter(dn, SCHEDULE)
    if found is not None:
        inside = found[0].value
        return inside, f"DN {dn:g} schedule {SCHEDULE} (ASSUMED), ID {inside * 1000:.0f} mm"
    return dn / 1000.0, f"DN {dn:g}, ID taken as {dn:g} mm"


def service(process: Any, stream: Any, case: str, line: Any, pumps: set[str]) -> str | None:
    """The stream's service in the line: liquid, liquid_pump_suction, gas, steam,
    steam_saturated (a stream that states it is vapour, within the margin of saturation); None
    when two-phase, within the margin of a bubble or dew point, or not known."""
    from chemeascode.domains.process.phase_screen import (
        boiling_temperature_k,
        clear_phase,
        mixture,
    )

    state = mixture(process, stream, case)
    found = clear_phase(process, stream, case, PHASE_MARGIN_K)
    if found == "liquid":
        end = (line.to or "").strip().split()
        return "liquid_pump_suction" if end and end[0] in pumps else "liquid"
    if found != "vapor":
        return None
    if state is not None and state.fractions.get("H2O", 0.0) >= STEAM_PURITY:
        water = process.components().get("H2O")
        tsat = boiling_temperature_k(water, state.pressure) if water is not None else None
        if tsat is not None and state.temperature < tsat + SATURATION_MARGIN_K:
            return "steam_saturated"
        return "steam"
    return "gas"


def _end(text: str | None) -> str:
    """The tag a line end names: ``LNG-4001 (P-04)`` and ``V-501 N3`` give the first word."""
    words = (text or "").replace("(", " ").split()
    return words[0] if words else ""


def _root(parent: dict[str, str], n: str) -> str:
    while parent[n] != n:
        n = parent[n]
    return n


def parallel_branches(lines: list[Any], linked: dict[str, list[Any]]) -> dict[tuple[str, str], int]:
    """``(stream id, line number) -> n``: the stream's flow divides over *n* parallel branches
    at that line (lines of one stream that chain through each other are one branch)."""
    by_number = {line.number.strip(): line for line in lines}
    per_stream: dict[str, list[str]] = {}
    for number, streams in linked.items():
        if number in by_number:
            for stream in streams:
                per_stream.setdefault(stream.id, []).append(number)
    out: dict[tuple[str, str], int] = {}
    for stream_id, numbers in per_stream.items():
        parent = {n: n for n in numbers}
        for a in numbers:
            for b in numbers:
                la, lb = by_number[a], by_number[b]
                if a != b and (_end(la.to) in (_end(lb.from_), b) or _end(lb.from_) == a):
                    parent[_root(parent, a)] = _root(parent, b)
        n = len({_root(parent, x) for x in numbers})
        for number in numbers:
            out[(stream_id, number)] = n
    return out


def velocity_findings(workspace: Workspace, parsed: dict[str, Any], process: Any) -> list[Finding]:
    from chemeascode.domains.process.phase_screen import density, mixture

    lines_list = parsed.get("lines")
    path = workspace.list_file("lines")
    if process is None or lines_list is None or path is None:
        return []
    linked: dict[str, list[Any]] = {}
    for stream in process.flowsheet.streams:
        if stream.kind == "energy":
            continue
        for link in stream.links:
            if link.target == "line":
                linked.setdefault(str(link.ref).strip(), []).append(stream)
    if not linked:
        return []
    equipment = parsed.get("equipment")
    pumps = {
        e.tag.strip()
        for e in (equipment.equipment if equipment is not None else [])
        if "Pump" in (e.type or "")
    }
    cases = [c.id for c in process.flowsheet.cases]
    lines = list(lines_list.lines)
    branches = parallel_branches(lines, linked)
    entries = None
    findings: list[Finding] = []
    for index, line in enumerate(lines):
        streams = linked.get(line.number.strip())
        size = inside_diameter_m(line.nominal_diameter or "") if streams else None
        if not streams or size is None:
            continue
        area = math.pi * size[0] ** 2 / 4
        table = limits(parsed.get("design_basis"), line.number.strip())
        worst = None
        for stream in streams:
            for case in cases:
                kind = service(process, stream, case, line, pumps)
                if kind is None or kind not in table:
                    continue
                rho = density(process, stream, case, "liquid" if "liquid" in kind else "vapor")
                state = mixture(process, stream, case)
                if not rho or state is None:
                    continue
                split = branches.get((stream.id, line.number.strip()), 1)
                flow = state.mass_flow / split
                speed = flow / 3600.0 / rho / area
                excess = speed / table[kind].max_m_s
                if excess > 1.0 and (worst is None or excess > worst[0]):
                    worst = (excess, speed, kind, stream.id, case, flow, rho, split)
        if worst is None:
            continue
        _, speed, kind, stream_id, case, flow, rho, split = worst
        share = (
            f", 1/{split} of it on each of {split} parallel lines (ASSUMED)" if split > 1 else ""
        )
        limit = table[kind]
        if entries is None:
            entries = _entries(path, workspace.list_key("lines"), len(lines))
        findings.append(
            Finding(
                workspace.relative(path),
                "warning",
                "cheme.line-velocity",
                f"{line.number} {line.nominal_diameter}: {speed:.1f} m/s "
                f"({kind.replace('_', ' ')}, "
                f"stream {stream_id}{share}, case {case}: {flow:.6g} kg/h at {rho:.4g} kg/m3; "
                f"{size[1]}) above {limit.max_m_s:g} m/s",
                line=entries[index].line if index < len(entries) else None,
                ids=[line.number.strip()],
                hint=f"limit: {limit.basis}. Size the line for its flow (the P&ID, the line list "
                "and the layout together), or give the project's criteria under line_velocities "
                "in process/design-basis.yaml",
                key=f"{line.number.strip()}/{kind}",
            )
        )
    return findings
