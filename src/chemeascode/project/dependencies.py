"""Which files rest on which values of other files, and whether those values moved (ADR 0098).

The plant already states most of its dependencies, only not as a graph: a datasheet names the
streams its values come from (``source: process/flowsheet.yaml stream S48 (case design)``,
``type_specific.process_streams``, ``operating.streams``, the flowsheet node that links its
tag); a stream links its line and P&ID; a motor of the electrical list names the item it
drives; a cost-basis entry and a row of the equipment estimate name their tag; installed
identical items share a base tag (P-101A, P-101B). This module reads those statements as edges
``downstream file <- (upstream file, entity)`` and reports, in ``cheme impact`` (info):

- ``cheme.upstream-changed``: an entity a file rests on differs from what it was at the file's
  last commit (git is the fingerprint store: the entity's value at that commit against now);
- ``cheme.upstream-stale``: a stream a file rests on has calculated values that are out of date
  (``cheme.process-calculated-stale``): the file was checked against the stream's last values,
  which the next simulation may change.

Both are change signals, never errors: they name where to look, as ``cheme.review-needed`` does.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from chemeascode.foundation import gitinfo
from chemeascode.foundation.findings import Finding
from chemeascode.foundation.workspace import LIST_FILES, Workspace

FLOWSHEET = "process/flowsheet.yaml"
EQUIPMENT_COST = ("estimate/equipment-cost.csv", "estimate/equipment-cost.md")
#: Sections of a datasheet that hold its process duty (what its dependents rest on).
PROCESS_SECTIONS = ("operating", "design", "type_specific")


@dataclass(frozen=True)
class Edge:
    downstream: str
    upstream: str
    entity: str  # e.g. "stream S48", "datasheet P-301A"


@dataclass
class _Texts:
    """File texts at revisions, parsed once."""

    root: Path
    cache: dict[tuple[str, str], Any] = field(default_factory=dict)

    def parsed(self, commit: str | None, path: str) -> Any:
        key = (commit or "", path)
        if key not in self.cache:
            if commit is None:
                file = self.root / path
                raw = file.read_bytes() if file.is_file() else None
            else:
                raw = gitinfo.show(self.root, commit, path)
            try:
                self.cache[key] = yaml.safe_load(raw.decode("utf-8")) if raw is not None else None
            except (yaml.YAMLError, UnicodeDecodeError):
                self.cache[key] = None
        return self.cache[key]


def _entity_value(data: Any, entity: str) -> Any:
    """The part of a parsed upstream file an entity names."""
    if not isinstance(data, dict):
        return None
    kind, _, ident = entity.partition(" ")
    if kind == "stream":
        for stream in data.get("streams") or []:
            if isinstance(stream, dict) and str(stream.get("id")) == ident:
                return stream.get("state")
        return None
    if kind == "datasheet":
        return {k: data.get(k) for k in PROCESS_SECTIONS}
    if kind == "item":
        for entries in data.values():
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if (
                    isinstance(entry, dict)
                    and str(entry.get("tag") or entry.get("TagName") or "").strip() == ident
                ):
                    return entry
        return None
    return None


def edges(workspace: Workspace, process: Any) -> list[Edge]:
    """Every dependency the plant's files state, deduplicated."""
    from chemeascode.domains.equipment.datasheets import datasheet_paths
    from chemeascode.domains.equipment.design_checks import SPARE_TAG, datasheet_streams

    found: list[Edge] = []
    sheets: dict[str, tuple[str, dict[str, Any]]] = {}
    for path in datasheet_paths(workspace):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        if isinstance(data, dict) and data.get("tag"):
            sheets[str(data["tag"]).strip()] = (workspace.relative(path), data)
    equipment_list = LIST_FILES["equipment"]
    for tag, (name, data) in sheets.items():
        found.append(Edge(name, equipment_list, f"item {tag}"))
        if process is not None:
            found += [
                Edge(name, FLOWSHEET, f"stream {s}") for s in datasheet_streams(data, process, tag)
            ]
    groups: dict[tuple[str, str], list[str]] = {}
    for tag, (_, data) in sheets.items():
        match = SPARE_TAG.match(tag)
        if match:
            groups.setdefault((match["base"], str(data.get("type") or "")), []).append(tag)
    for members in groups.values():
        for tag in members:
            found += [
                Edge(sheets[tag][0], sheets[other][0], f"datasheet {other}")
                for other in members
                if other != tag
            ]
    electrical = workspace.root / LIST_FILES["electrical"]
    if electrical.is_file():
        try:
            data = yaml.safe_load(electrical.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            data = {}
        for motor in data.get("motors") or [] if isinstance(data, dict) else []:
            driven = str(motor.get("driven") or "").strip() if isinstance(motor, dict) else ""
            if driven in sheets:
                found.append(
                    Edge(LIST_FILES["electrical"], sheets[driven][0], f"datasheet {driven}")
                )
    cost_basis = workspace.root / LIST_FILES["cost_basis"]
    costed: set[str] = set()
    if cost_basis.is_file():
        try:
            data = yaml.safe_load(cost_basis.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            data = {}
        for value in data.values() if isinstance(data, dict) else []:
            for item in value if isinstance(value, list) else []:
                tag = str(item.get("tag") or "").strip() if isinstance(item, dict) else ""
                if tag in sheets:
                    costed.add(tag)
        found += [Edge(LIST_FILES["cost_basis"], sheets[t][0], f"datasheet {t}") for t in costed]
    for report in EQUIPMENT_COST:
        path = workspace.root / report
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        found += [
            Edge(report, sheets[t][0], f"datasheet {t}")
            for t in sheets
            if f"\n{t}," in text or f"| {t} |" in text
        ]
    if process is not None:
        for stream in process.flowsheet.streams:
            for link in stream.links:
                if link.target != "line":
                    continue
                found.append(Edge(LIST_FILES["lines"], FLOWSHEET, f"stream {stream.id}"))
                if link.sheet:
                    sheet = workspace.sheet_path(link.sheet)
                    if sheet is not None:
                        found.append(
                            Edge(workspace.relative(sheet), FLOWSHEET, f"stream {stream.id}")
                        )
    return list(dict.fromkeys(found))


def _changed(workspace: Workspace, texts: _Texts, chosen: list[Edge]) -> list[Finding]:
    by_file: dict[str, list[Edge]] = {}
    for edge in chosen:
        by_file.setdefault(edge.downstream, []).append(edge)
    findings = []
    for downstream, group in sorted(by_file.items()):
        result = gitinfo.git(workspace.root, "log", "-1", "--format=%H", "--", downstream)
        commit = result.stdout.strip() if result.returncode == 0 else ""
        if not commit:
            continue  # not committed yet: nothing to compare with
        moved = [
            e
            for e in group
            if (then := texts.parsed(commit, e.upstream)) is not None
            and _entity_value(then, e.entity)
            != _entity_value(texts.parsed(None, e.upstream), e.entity)
        ]
        if not moved:
            continue
        shown = ", ".join(f"{e.entity} ({e.upstream})" for e in moved[:6])
        more = f" and {len(moved) - 6} more" if len(moved) > 6 else ""
        findings.append(
            Finding(
                downstream,
                "info",
                "cheme.upstream-changed",
                f"rests on {shown}{more}, changed since this file's last commit {commit[:10]}",
                ids=sorted({e.entity.partition(" ")[2] for e in moved}),
                key="changed",
                hint="look again at the values taken from them, change what follows and "
                "commit; cheme validate compares what it can (datasheet-process-mismatch, "
                "datasheet-spare-mismatch)",
            )
        )
    return findings


def _stale(process: Any, chosen: list[Edge]) -> list[Finding]:
    from chemeascode.domains.process.props import stale

    old = {s.id for s in process.flowsheet.streams for case in s.state if stale(process, s, case)}
    by_file: dict[str, list[str]] = {}
    for edge in chosen:
        kind, _, ident = edge.entity.partition(" ")
        if kind == "stream" and ident in old:
            by_file.setdefault(edge.downstream, []).append(ident)
    return [
        Finding(
            downstream,
            "info",
            "cheme.upstream-stale",
            f"rests on stream(s) {', '.join(sorted(set(ids))[:8])}"
            + (f" and {len(set(ids)) - 8} more" if len(set(ids)) > 8 else "")
            + " of process/flowsheet.yaml, whose calculated values are out of date: it was "
            "checked against their last values",
            ids=sorted(set(ids)),
            key="stale",
            hint="recalculate the flowsheet (cheme process simulate --fill or propagate --fill), "
            "then look again at this file",
        )
        for downstream, ids in sorted(by_file.items())
    ]


def dependency_findings(workspace: Workspace) -> list[Finding]:
    """``cheme.upstream-changed`` and ``cheme.upstream-stale`` (info) for ``cheme impact``."""
    from chemeascode.domains.process.model import has_process, load

    process = load(workspace.root)[0] if has_process(workspace.root) else None
    chosen = edges(workspace, process)
    if not chosen:
        return []
    findings: list[Finding] = []
    if gitinfo.is_repo(workspace.root):
        findings += _changed(workspace, _Texts(workspace.root), chosen)
    if process is not None:
        findings += _stale(process, chosen)
    return findings
