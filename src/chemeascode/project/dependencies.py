"""Which files rest on which values of other files, and whether those values moved (ADR 0098).

The plant already states most of its dependencies, only not as a graph: a datasheet names the
streams its values come from (``source: process/flowsheet.yaml stream S48 (case design)``,
``type_specific.process_streams``, ``operating.streams``, the flowsheet node that links its
tag); a stream links its line and P&ID; a motor of the electrical list names the item it
drives; a cost-basis entry and a row of the equipment estimate name their tag; installed
identical items share a base tag (P-101A, P-101B). This module reads those statements as edges
``downstream file <- (upstream file, entity)`` and reports, in ``cheme impact`` (info):

- ``cheme.upstream-changed``: an entity a file rests on differs from what it was at the file's
  last commit (git is the fingerprint store: the entity's value at that commit against now). A
  list entry is compared as core reads it, in either list format, so moving a list to the
  shared format changes nothing; an upstream file whose blob is the same is not parsed.
- ``cheme.upstream-stale``: a stream a file rests on has calculated values that are out of date
  (``cheme.process-calculated-stale``): the file was checked against the stream's last values,
  which the next simulation may change.

Both are change signals, never errors: they name where to look, as ``cheme.review-needed`` does.
"""

from __future__ import annotations

import subprocess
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
#: The C YAML loader where PyYAML has it (several times faster on a large flowsheet).
LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def _load_yaml(text: str) -> Any:
    return yaml.load(text, Loader=LOADER)


@dataclass(frozen=True)
class Edge:
    downstream: str
    upstream: str
    entity: str  # e.g. "stream S48", "datasheet P-301A"


@dataclass
class _Texts:
    """Upstream files at revisions, parsed once: a list as core's model of its entries (either
    list format), any other file as its YAML."""

    workspace: Workspace
    cache: dict[tuple[str, str], Any] = field(default_factory=dict)

    def parsed(self, commit: str | None, path: str) -> Any:
        key = (commit or "", path)
        if key not in self.cache:
            if commit is None:
                file = self.workspace.root / path
                raw = file.read_bytes() if file.is_file() else None
            else:
                raw = gitinfo.show(self.workspace.root, commit, path)
            try:
                text = raw.decode("utf-8") if raw is not None else None
            except UnicodeDecodeError:
                text = None
            self.cache[key] = self._read(path, text) if text is not None else None
        return self.cache[key]

    def _read(self, path: str, text: str) -> Any:
        if path == LIST_FILES["equipment"]:
            from chemeascode.foundation.plant_lists import read_lists
            from chemeascode.foundation.yamlsource import strip_bom

            read = read_lists(
                {"equipment": (path, strip_bom(text))},
                ("equipment",),
                self.workspace._resolver(),
            )["equipment"]
            if read.model is None:
                return None
            return {
                "items": {
                    item.tag.strip(): item.model_dump(mode="json", exclude_none=True)
                    for item in read.model.equipment
                }
            }
        try:
            return _load_yaml(text)
        except yaml.YAMLError:
            return None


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
        return (data.get("items") or {}).get(ident)
    return None


def edges(workspace: Workspace, process: Any) -> list[Edge]:
    """Every dependency the plant's files state, deduplicated."""
    from chemeascode.domains.equipment.datasheets import datasheet_paths
    from chemeascode.domains.equipment.design_checks import SPARE_TAG, datasheet_streams

    found: list[Edge] = []
    sheets: dict[str, tuple[str, dict[str, Any]]] = {}
    for path in datasheet_paths(workspace):
        try:
            data = _load_yaml(path.read_text(encoding="utf-8"))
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
        try:
            files = {s.id: s.file for s in workspace.config().sheets}
        except Exception:  # noqa: BLE001 - plant.yaml errors are reported elsewhere
            files = {}
        for stream in process.flowsheet.streams:
            for link in stream.links:
                if link.target != "line":
                    continue
                found.append(Edge(LIST_FILES["lines"], FLOWSHEET, f"stream {stream.id}"))
                if link.sheet and link.sheet in files:
                    sheet = workspace.sheet_path(files[link.sheet])
                    if sheet is not None and sheet.is_file():
                        found.append(
                            Edge(workspace.relative(sheet), FLOWSHEET, f"stream {stream.id}")
                        )
    return list(dict.fromkeys(found))


def _blobs(root: Path, names: list[str]) -> list[str | None]:
    """The blob id of each ``<commit>:<path>`` (path relative to *root*), None where missing."""
    prefix = gitinfo.git(root, "rev-parse", "--show-prefix").stdout.strip()
    try:
        result = subprocess.run(
            ["git", "cat-file", "--batch-check=%(objectname)"],
            cwd=root,
            input="".join(f"{c}:{prefix}{p}\n" for c, p in (n.split(":", 1) for n in names)),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError:
        return [None] * len(names)
    lines = result.stdout.splitlines()
    if result.returncode != 0 or len(lines) != len(names):
        return [None] * len(names)
    return [line if " " not in line else None for line in lines]


def _last_commits(root: Path, files: list[str]) -> dict[str, str]:
    """The last commit that changed each of *files* (``git log -1``, run side by side)."""
    from concurrent.futures import ThreadPoolExecutor

    def last(name: str) -> str:
        result = gitinfo.git(root, "log", "-1", "--format=%H", "--", name)
        return result.stdout.strip() if result.returncode == 0 else ""

    with ThreadPoolExecutor(max_workers=8) as pool:
        found = dict(zip(files, pool.map(last, files), strict=True))
    return {name: commit for name, commit in found.items() if commit}


def _changed(workspace: Workspace, texts: _Texts, chosen: list[Edge]) -> list[Finding]:
    root = workspace.root
    by_file: dict[str, list[Edge]] = {}
    for edge in chosen:
        by_file.setdefault(edge.downstream, []).append(edge)
    commits = _last_commits(root, sorted(by_file))  # a file not committed: nothing to compare
    upstreams = sorted({e.upstream for e in chosen if (root / e.upstream).is_file()})
    now = gitinfo.git(root, "hash-object", "--", *upstreams) if upstreams else None
    current = (
        dict(zip(upstreams, now.stdout.split(), strict=False))
        if now is not None and now.returncode == 0
        else {}
    )
    pairs = sorted(
        {(commits[d], e.upstream) for d, g in by_file.items() if d in commits for e in g}
    )
    then = dict(zip(pairs, _blobs(root, [f"{c}:{p}" for c, p in pairs]), strict=True))
    findings = []
    for downstream, group in sorted(by_file.items()):
        commit = commits.get(downstream)
        if commit is None:
            continue
        moved = []
        for e in group:
            blob = then.get((commit, e.upstream))
            if blob is None or blob == current.get(e.upstream):
                continue  # not there at that commit, or the same file: nothing moved
            before = _entity_value(texts.parsed(commit, e.upstream), e.entity)
            if before is not None and before != _entity_value(
                texts.parsed(None, e.upstream), e.entity
            ):
                moved.append(e)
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

    referenced = {
        e.entity.partition(" ")[2] for e in chosen if e.entity.partition(" ")[0] == "stream"
    }
    old = {
        s.id
        for s in process.flowsheet.streams
        if s.id in referenced and any(stale(process, s, case) for case in s.state)
    }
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


def dependency_findings(workspace: Workspace, process: Any = None) -> list[Finding]:
    """``cheme.upstream-changed`` and ``cheme.upstream-stale`` (info) for ``cheme impact``;
    *process* as already loaded (else it is loaded here)."""
    from chemeascode.domains.process.model import has_process, load

    if process is None and has_process(workspace.root):
        process = load(workspace.root)[0]
    chosen = edges(workspace, process)
    if not chosen:
        return []
    findings: list[Finding] = []
    if gitinfo.is_repo(workspace.root):
        findings += _changed(workspace, _Texts(workspace), chosen)
    if process is not None:
        findings += _stale(process, chosen)
    return findings
