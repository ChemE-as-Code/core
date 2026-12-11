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
and the flow is taken as split equally over them (ASSUMED, said in the finding). A share the
design basis states for the stream and the line (``line_flow_shares``, ADR 0101) wins over that
assumption; alternatives used in turn (two berths) may each state the whole flow. An entry that
names a stream, or a line, the rule cannot use is ``cheme.line-flow-share`` (warning).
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
#: The design basis's list of stated shares, and the longest source a finding quotes whole.
SHARES_KEY = "line_flow_shares"
SOURCE_CHARS = 48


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


def chains(lines: list[Any], linked: dict[str, list[Any]]) -> dict[tuple[str, str], str]:
    """``(stream id, line number) -> chain``: the lines of one stream that chain through each
    other (one's ``to`` is where another's ``from`` starts, or names it) share a chain, named by
    one of its lines."""
    by_number = {line.number.strip(): line for line in lines}
    per_stream: dict[str, list[str]] = {}
    for number, streams in linked.items():
        if number in by_number:
            for stream in streams:
                per_stream.setdefault(stream.id, []).append(number)
    out: dict[tuple[str, str], str] = {}
    for stream_id, numbers in per_stream.items():
        parent = {n: n for n in numbers}
        for a in numbers:
            for b in numbers:
                la, lb = by_number[a], by_number[b]
                if a != b and (_end(la.to) in (_end(lb.from_), b) or _end(lb.from_) == a):
                    parent[_root(parent, a)] = _root(parent, b)
        for number in numbers:
            out[(stream_id, number)] = _root(parent, number)
    return out


def parallel_branches(lines: list[Any], linked: dict[str, list[Any]]) -> dict[tuple[str, str], int]:
    """``(stream id, line number) -> n``: the stream's flow divides over *n* parallel branches
    at that line (lines of one stream that chain through each other are one branch)."""
    found = chains(lines, linked)
    roots: dict[str, set[str]] = {}
    for (stream_id, _), root in found.items():
        roots.setdefault(stream_id, set()).add(root)
    return {key: len(roots[key[0]]) for key in found}


def _short(source: str) -> str:
    source = " ".join(source.split())
    return source if len(source) <= SOURCE_CHARS else source[: SOURCE_CHARS - 3].rstrip() + "..."


@dataclass(frozen=True)
class Share:
    """A share of a stream's flow the design basis states for a line."""

    share: float
    source: str
    #: provenance ``assumed`` (the entry's, else the design basis's): ASSUMED in the finding
    assumed: bool
    #: the line of the same chain the entry names, when it names another line than this one
    via: str | None = None

    def text(self) -> str:
        label = "ASSUMED" if self.assumed else "stated"
        series = f" for {self.via}, in series" if self.via else ""
        return f", {self.share:g} of it on this line ({label}{series}: {_short(self.source)})"


def stated_shares(
    workspace: Workspace, basis: Any, process: Any, lines: list[Any], linked: dict[str, list[Any]]
) -> tuple[dict[tuple[str, str], Share], list[Finding]]:
    """``(stream id, line number) -> share`` from the design basis's ``line_flow_shares``, and a
    ``cheme.line-flow-share`` warning for each stream and line the rule cannot use: a stream
    that is not a material stream of the flowsheet, a line not in the line list or not linked
    by the stream, a line stated twice (the first statement counts). A share stated for a line
    also holds for the unstated lines in series with it (its chain); lines of one chain that
    state different shares warn on the later entry, and the unstated lines take the first."""
    entries = list(getattr(basis, SHARES_KEY, None) or [])
    if not entries:
        return {}, []
    streams = {s.id for s in process.flowsheet.streams if s.kind == "material"}
    numbers = {line.number.strip() for line in lines}
    default_assumed = getattr(basis, "provenance", None) == "assumed"
    path = workspace.list_file("design_basis")
    where = _entries(path, SHARES_KEY, len(entries)) if path is not None else []
    own: dict[tuple[str, str], tuple[int, Any]] = {}
    findings: list[Finding] = []

    def warn(index: int, stream: str, number: str, problem: str, hint: str) -> None:
        findings.append(
            Finding(
                workspace.relative(path) if path is not None else "process/design-basis.yaml",
                "warning",
                "cheme.line-flow-share",
                f"{SHARES_KEY}: the share of stream {stream} in line {number} is not used: "
                f"{problem}",
                line=where[index].line if index < len(where) else None,
                ids=[stream, number],
                hint=hint,
                key=f"{stream}/{number}",
            )
        )

    for index, entry in enumerate(entries):
        stream = entry.stream.strip()
        seen: set[str] = set()
        for number in (n.strip() for n in entry.lines):
            if stream not in streams:
                warn(
                    index,
                    stream,
                    number,
                    "no material stream of process/flowsheet.yaml has this id",
                    "name the stream by its id in process/flowsheet.yaml",
                )
            elif number not in numbers:
                warn(
                    index,
                    stream,
                    number,
                    "the line list has no such line",
                    "name the line by its number in the line list (no globs)",
                )
            elif stream not in {s.id for s in linked.get(number, [])}:
                warn(
                    index,
                    stream,
                    number,
                    f"{stream} does not link the line",
                    f"link it in process/flowsheet.yaml (stream {stream}: links: [{{target: "
                    f"line, ref: {number}}}]), or drop it from the entry",
                )
            elif number in seen:
                warn(
                    index,
                    stream,
                    number,
                    "stated twice in this entry",
                    "name each line once",
                )
            elif (stream, number) in own:
                warn(
                    index,
                    stream,
                    number,
                    "an earlier entry states it already, and that one is used",
                    "state each stream and line once",
                )
            else:
                own[(stream, number)] = (index, entry)
            seen.add(number)

    def share(entry: Any, via: str | None = None) -> Share:
        assumed = entry.provenance == "assumed" if entry.provenance else default_assumed
        return Share(entry.share, entry.source, assumed, via)

    # a chain's share: the first entry's that states one of its lines
    roots = chains(lines, linked)
    first: dict[tuple[str, str], tuple[str, Any]] = {}
    for (stream, number), (index, entry) in own.items():  # in the order of the entries
        chain = (stream, roots[(stream, number)])
        if chain not in first:
            first[chain] = (number, entry)
        elif first[chain][1].share != entry.share:
            other, earlier = first[chain]
            warn(
                index,
                stream,
                number,
                f"it is in series with {other}, whose share {earlier.share:g} an earlier entry "
                f"states; the lines of the chain that state none take {earlier.share:g}",
                f"state one share for lines in series ({other}, {number})",
            )
    found = {key: share(entry) for key, (_, entry) in own.items()}
    for key, root in roots.items():
        if key not in found and (key[0], root) in first:
            number, entry = first[(key[0], root)]
            found[key] = share(entry, number)
    return found, findings


def velocity_findings(workspace: Workspace, parsed: dict[str, Any], process: Any) -> list[Finding]:
    from chemeascode.domains.process.phase_screen import density, mixture

    lines_list = parsed.get("lines")
    path = workspace.list_file("lines")
    if process is None or lines_list is None or path is None:
        return []
    linked: dict[str, list[Any]] = {}
    for stream in process.flowsheet.streams:
        if stream.kind != "material":
            continue
        for link in stream.links:
            if link.target == "line":
                linked.setdefault(str(link.ref).strip(), []).append(stream)
    lines = list(lines_list.lines)
    #: (stream id, line number) -> the share of the stream the line carries, as stated
    stated, findings = stated_shares(workspace, parsed.get("design_basis"), process, lines, linked)
    if not linked:
        return findings
    equipment = parsed.get("equipment")
    pumps = {
        e.tag.strip()
        for e in (equipment.equipment if equipment is not None else [])
        if "Pump" in (e.type or "")
    }
    cases = [c.id for c in process.flowsheet.cases]
    branches = parallel_branches(lines, linked)
    entries = None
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
                key = (stream.id, line.number.strip())
                given = stated.get(key)
                if given is not None:
                    fraction = given.share
                    share = given.text()
                else:
                    split = branches.get(key, 1)
                    fraction = 1.0 / split
                    share = (
                        f", 1/{split} of it on each of {split} parallel lines (ASSUMED)"
                        if split > 1
                        else ""
                    )
                flow = state.mass_flow * fraction
                speed = flow / 3600.0 / rho / area
                excess = speed / table[kind].max_m_s
                if excess > 1.0 and (worst is None or excess > worst[0]):
                    worst = (excess, speed, kind, stream.id, case, flow, rho, share, key)
        if worst is None:
            continue
        _, speed, kind, stream_id, case, flow, rho, share, key = worst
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
                hint=f"limit: {limit.basis.rstrip('.')}. Size the line for its flow (the P&ID, "
                "the line list and the layout together), or give the project's criteria under "
                "line_velocities in process/design-basis.yaml"
                + (
                    ""
                    if key in stated
                    else "; if the line carries a known part of the stream's flow (one of three "
                    "parallel arms: 0.333; one of two berths loading in turn: 1), state it in "
                    f"process/design-basis.yaml: {SHARES_KEY}: [{{stream: {stream_id}, lines: "
                    f"[{line.number.strip()}], share: <fraction>, source: <DESIGN.md decision>}}]"
                ),
                key=f"{line.number.strip()}/{kind}",
            )
        )
    return findings
