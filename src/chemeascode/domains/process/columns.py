"""Chromatography, ion-exchange and resin-adsorption columns in cycles (``column:``, ADR 0083).

A block or step with ``column:`` (schema :class:`~.schema.ChromatographyColumn`) is a packed
bed run in bind-and-elute cycles: equilibrate, load, wash, elute, strip or regenerate, clean
(CIP). It is a specified-split model, not an isotherm: the engineer states the resin's dynamic
binding capacity, the load ratio, the column volumes (CV) of each buffer, the step yields and
the fraction cuts, with their source; the column gives what follows from them.

The closed forms, per hour of the flowsheet's (year-average) flows, with ``m_i`` the kg/h of
component ``i`` in the load and ``c`` the component the capacity ``DBC`` (g/L of bed) is of:

- the bed loaded per hour: ``B = 1000 m_c / (DBC x load_ratio)`` L of bed per h (the bed
  volume times its cycles per hour of flows);
- a buffer phase of ``n`` CV: ``n B / 1000`` m3/h, ``n B rho / 1000`` kg/h of the buffer's
  composition, in by its ``inlet`` port; the CV between a cut's start and end leave by the cut's
  outlet, the rest of the phase's buffer by the phase's outlet;
- the load: ``sum(m) / rho_load`` m3/h, its ``n_load = 1000 sum(m) / (rho_load B)`` CV;
- each load component: the fraction ``yields`` of a phase gives leaves by the phase's outlet,
  that of a cut by the cut's outlet, the rest by the load phase's outlet (the flow-through):
  every component's balance closes by construction;
- the time of a phase per cycle ``n H / u`` (``H`` bed height in cm, ``u`` its velocity in
  cm/h), the cycle the sum, the step's time per batch ``cycles`` x the cycle; the load's
  residence time ``60 H / u`` min;
- per batch of ``process/recipe.yaml`` (``h`` hours of flows per batch): the bed volume
  ``V = B h / cycles`` L, its diameter ``sqrt(4 V / (pi H))``, every buffer's volume and mass
  per batch (the per-hour figure times ``h``);
- the resin used up: ``B / lifetime`` L of bed per hour of flows (``B h / lifetime`` per
  batch), times the bulk density in kg: an LCA consumable that names the step (``column:``)
  takes it, with the disposal it gives.

What it assumes (listed with the model basis):

- the bound component loads to ``load_ratio x DBC`` in every cycle (no breakthrough curve: a
  later isotherm model may replace the stated capacity and yields);
- the buffers leave with their own phase or cut: no hold-up carried from one phase into the
  next, no exchange of buffer ions with the resin's counter-ions;
- the load components' own volume is left out of the eluate's volume (dilute solutes).

Refusals (findings, never an extrapolation): a load whose residence time is shorter than the
one the capacity was measured at; a load without the bound component; ports, components or
yields that do not fit the step.

Rules (``cheme.process-column``, :func:`rules`): a column beside another model (reactions, a
crystallizer, filter, dryer, still or ``recovery:``) or on a block with steps inside; a phase or
cut port that is no material inlet or outlet of the node, the load's inlet shared with a
buffer, a material port no phase or cut uses; an undeclared component; the yields of a
component summing beyond 1; the load's residence time below the capacity's.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from chemeascode.domains.process import FLOWSHEET_FILE, MATERIALS_FILE
from chemeascode.foundation.findings import Finding
from chemeascode.foundation.provenance import SourceRevision, source_revision
from chemeascode.foundation.workspace import PLANT_FILE, NotAPlantRepository
from chemeascode.foundation.yamlsource import _yaml_line

#: The fractions of a component sum to at most 1 within this.
SUM_TOLERANCE = 1e-9
#: What the column model assumes (listed with its model basis).
ASSUMPTIONS = (
    "the bound component loads to load_ratio x the dynamic binding capacity in every cycle "
    "(stated capacity and step yields, no isotherm or breakthrough curve); every buffer leaves "
    "with its own phase or cut (no hold-up carried into the next phase, no exchange of buffer "
    "ions with the resin); the solutes' own volume is left out of the eluate's"
)
#: The other models of a block or step; a column has none of them.
OTHERS = (
    "reactions",
    "reactor",
    "crystallizer",
    "solid_separation",
    "dryer",
    "still",
    "recovery",
)
#: The inputs of a columns report (its source revision).
REPORT_INPUTS = (MATERIALS_FILE, FLOWSHEET_FILE, PLANT_FILE, "process/recipe.yaml")


class ColumnError(ValueError):
    """The column cannot be solved as declared."""


class UnknownCase(ValueError):
    """The case asked for is not declared in the flowsheet."""


@dataclass
class PhaseResult:
    """One phase of the cycle, per hour of the flowsheet's flows (and per cycle)."""

    id: str
    kind: str
    inlet: str
    outlet: str
    volumes: float  # CV per cycle
    velocity: float  # cm/h
    hours_per_cycle: float
    volume_m3_h: float  # of liquid
    mass_kg_h: float
    composition: dict[str, float]  # mass fractions (the load's: of its flow)


@dataclass
class ColumnResult:
    """A column solved per hour of the flowsheet's flows (:func:`solve`)."""

    bound: str  # the component of the capacity
    bed_l_h: float  # L of bed loaded per hour of flows
    load_volumes: float  # CV of load per cycle
    residence_min: float  # of the load
    cycle_hours: float
    step_hours: float  # per batch: cycles x cycle
    cycles: int
    bed_height_cm: float
    phases: list[PhaseResult]
    inlets: dict[str, dict[str, float]]  # buffer inlet port -> kg/h by component
    outlets: dict[str, dict[str, float]]  # outlet port -> kg/h by component
    yields: dict[str, dict[str, float]]  # load component -> outlet port -> fraction
    concentrations: dict[str, float | None]  # outlet port -> g/L of the bound component
    resin_l_h: float
    resin_kg_h: float | None
    notes: list[str] = field(default_factory=list)
    load_mass: dict[str, float] = field(default_factory=dict)  # kg/h by component

    def batch(self, hours: float) -> dict[str, Any]:
        """Per batch of *hours* of flows: the bed, its diameter, each phase's volume and mass,
        the resin used."""
        bed = self.bed_l_h * hours / self.cycles
        diameter = math.sqrt(4.0 * bed / 1000.0 / (math.pi * self.bed_height_cm / 100.0))
        return {
            "hours_of_flows": hours,
            "bed_volume_L": bed,
            "bed_diameter_m": diameter,
            "phases": {
                p.id: {"volume_L": p.volume_m3_h * hours * 1000.0, "mass_kg": p.mass_kg_h * hours}
                for p in self.phases
            },
            "outlets_kg": {
                port: {n: v * hours for n, v in mass.items()} for port, mass in self.outlets.items()
            },
            "resin_L": self.resin_l_h * hours,
            "resin_kg": self.resin_kg_h * hours if self.resin_kg_h is not None else None,
        }

    def entry(self) -> dict[str, Any]:
        data = asdict(self)
        data["balance"] = balance(self, self.load_mass)
        return data


def _add(into: dict[str, dict[str, float]], port: str, name: str, value: float) -> None:
    part = into.setdefault(port, {})
    part[name] = part.get(name, 0.0) + value


def solve(spec: Any, load: dict[str, float]) -> ColumnResult:
    """The column *spec* (:class:`~.schema.ChromatographyColumn`) fed *load* (kg/h by
    component): buffers, outlets and times per hour of flows. Raises ColumnError."""
    bound = spec.capacity.component
    if load.get(bound, 0.0) <= 0.0:
        raise ColumnError(f"the load holds no {bound}, the component of the binding capacity")
    load_phase = spec.load
    height = spec.bed_height
    velocity = load_phase.velocity or spec.velocity
    residence = 60.0 * height / velocity
    measured = spec.capacity.residence_time
    if measured is not None and residence < measured * (1.0 - 1e-9):
        raise ColumnError(
            f"the load's residence time {residence:.4g} min (bed {height:g} cm at {velocity:g} "
            f"cm/h) is shorter than the {measured:g} min the binding capacity was measured at: "
            "the capacity is not known there"
        )
    taken: dict[str, float] = {}
    for phase in spec.phases:
        for share in [phase.yields, *(c.yields for c in phase.cuts)]:
            for name, value in share.items():
                taken[name] = taken.get(name, 0.0) + value
    over = sorted(n for n, v in taken.items() if v > 1.0 + SUM_TOLERANCE)
    if over:
        raise ColumnError("the yields of " + ", ".join(over) + " sum to more than 1")
    bed = 1000.0 * load[bound] / (spec.capacity.value * spec.load_ratio)  # L of bed per h
    total = sum(load.values())
    load_m3 = total / load_phase.density
    load_cv = 1000.0 * load_m3 / bed
    phases: list[PhaseResult] = []
    inlets: dict[str, dict[str, float]] = {}
    outlets: dict[str, dict[str, float]] = {}
    for phase in spec.phases:
        u = phase.velocity or spec.velocity
        if phase.kind == "load":
            n = load_cv
            volume, mass = load_m3, total
            composition = {k: v / total for k, v in load.items()}
            outlets.setdefault(phase.outlet, {})
        else:
            n = phase.volumes
            volume = n * bed / 1000.0
            mass = volume * phase.density
            composition = dict(phase.composition)
            for name, fraction in composition.items():
                _add(inlets, phase.inlet, name, mass * fraction)
            collected = 0.0
            for cut in phase.cuts:
                part = (cut.end - cut.start) / n
                collected += part
                for name, fraction in composition.items():
                    _add(outlets, cut.outlet, name, mass * part * fraction)
            outlets.setdefault(phase.outlet, {})
            for name, fraction in composition.items():
                rest = mass * max(0.0, 1.0 - collected) * fraction
                if rest > 0.0:
                    _add(outlets, phase.outlet, name, rest)
        phases.append(
            PhaseResult(
                phase.id,
                phase.kind,
                phase.inlet,
                phase.outlet,
                n,
                u,
                n * height / u,
                volume,
                mass,
                composition,
            )
        )
    yields: dict[str, dict[str, float]] = {name: {} for name in load}
    unknown = sorted(n for n in taken if n not in load)
    for name, value in load.items():
        for phase in spec.phases:
            for port, share in [
                (phase.outlet, phase.yields),
                *((c.outlet, c.yields) for c in phase.cuts),
            ]:
                fraction = share.get(name, 0.0)
                if fraction:
                    yields[name][port] = yields[name].get(port, 0.0) + fraction
                    _add(outlets, port, name, value * fraction)
        rest = max(0.0, 1.0 - taken.get(name, 0.0))
        if rest > 0.0:
            yields[name][load_phase.outlet] = yields[name].get(load_phase.outlet, 0.0) + rest
            _add(outlets, load_phase.outlet, name, value * rest)
    notes = []
    if unknown:
        notes.append(
            "yields of " + ", ".join(unknown) + " that the load does not hold: nothing to take"
        )
    concentrations: dict[str, float | None] = {}
    for port, mass in outlets.items():
        volume = sum(
            p.volume_m3_h * _share(spec, p.id, port) for p in phases if p.kind != "load"
        ) + (load_m3 if port == load_phase.outlet else 0.0)
        concentrations[port] = mass.get(bound, 0.0) / volume if volume > 0 else None  # kg/m3
    cycle = sum(p.hours_per_cycle for p in phases)
    resin_l_h = bed / spec.resin.lifetime
    density = spec.resin.bulk_density
    return ColumnResult(
        bound=bound,
        bed_l_h=bed,
        load_volumes=load_cv,
        residence_min=residence,
        cycle_hours=cycle,
        step_hours=spec.cycles * cycle,
        cycles=spec.cycles,
        bed_height_cm=height,
        phases=phases,
        inlets=inlets,
        outlets=outlets,
        yields=yields,
        concentrations=concentrations,
        resin_l_h=resin_l_h,
        resin_kg_h=resin_l_h * density if density is not None else None,
        notes=notes,
        load_mass=dict(load),
    )


def _share(spec: Any, phase_id: str, port: str) -> float:
    """The fraction of buffer phase *phase_id*'s liquid that leaves by *port*."""
    phase = next(p for p in spec.phases if p.id == phase_id)
    cut = sum((c.end - c.start) / phase.volumes for c in phase.cuts if c.outlet == port)
    rest = 1.0 - sum((c.end - c.start) / phase.volumes for c in phase.cuts)
    return cut + (rest if phase.outlet == port else 0.0)


def balance(result: ColumnResult, load: dict[str, float]) -> dict[str, dict[str, float]]:
    """Component -> {in, out} in kg/h: the load and the buffers against every outlet."""
    names = sorted(
        {*load, *(n for m in result.inlets.values() for n in m)}
        | {n for m in result.outlets.values() for n in m}
    )
    found = {}
    for name in names:
        into = load.get(name, 0.0) + sum(m.get(name, 0.0) for m in result.inlets.values())
        out = sum(m.get(name, 0.0) for m in result.outlets.values())
        found[name] = {"in": into, "out": out}
    return found


def node_streams(process: Any, node: Any) -> dict[str, Any]:
    """Port -> the material stream at that port of *node*."""
    found: dict[str, Any] = {}
    for stream in process.flowsheet.streams:
        if stream.kind != "material":
            continue
        for end in process.ends(stream):
            if end is not None and end.node == node.id:
                found[end.port] = stream
    return found


def load_flows(process: Any, node: Any, case: str) -> dict[str, float]:
    """kg/h by component of the load of column *node* in *case*. Raises ColumnError."""
    from chemeascode.domains.process.model import stream_flows

    port = node.column.load.inlet
    stream = node_streams(process, node).get(port)
    if stream is None:
        raise ColumnError(f"no stream at the load's inlet port {port}")
    flows = stream_flows(process, stream, case).components
    if flows is None:
        raise ColumnError(f"the load {stream.id} has no flow by component")
    return flows


def solve_node(process: Any, node: Any, case: str) -> ColumnResult:
    """Column *node* in *case* from its load stream. Raises ColumnError."""
    return solve(node.column, load_flows(process, node, case))


def resin_per_hour(process: Any, node_id: str, case: str) -> tuple[float, str]:
    """(kg of resin per hour of the flowsheet's flows, a note) of column step *node_id*: the
    LCA consumable that names it. Raises ColumnError."""
    node = process.nodes.get(node_id)
    if node is None or getattr(node, "column", None) is None:
        raise ColumnError(f"{node_id} is no column step (column:)")
    result = solve_node(process, node, case)
    if result.resin_kg_h is None:
        raise ColumnError(f"{node_id}: no resin.bulk_density to give the resin in kg")
    spec = node.column
    note = (
        f"{result.bed_l_h:.6g} L of bed loaded per h of flows ({result.bound} at "
        f"{spec.capacity.value:g} g/L x {spec.load_ratio:g}) over {spec.resin.lifetime} cycles "
        f"x {spec.resin.bulk_density:g} kg/L (cheme process columns, {node_id}, case {case})"
    )
    return result.resin_kg_h, note


# -- validate: cheme.process-column ------------------------------------------------------------


def rules(process: Any) -> list[Finding]:
    """``cheme.process-column`` findings (see the module docstring)."""
    findings: list[Finding] = []
    fs = process.flowsheet
    comps = process.components()
    nodes = [("steps", i, n) for i, n in enumerate(fs.steps)]
    nodes += [("blocks", i, n) for i, n in enumerate(fs.blocks)]
    for key, index, node in nodes:
        spec = getattr(node, "column", None)
        if spec is None:
            continue
        loc = [key, index, "column"]

        def add(message: str, where: list[Any], node: Any = node, loc: list[Any] = loc) -> None:
            findings.append(
                Finding(
                    FLOWSHEET_FILE,
                    "error",
                    "cheme.process-column",
                    f"{node.id}: {message}",
                    line=_yaml_line(process.flowsheet_doc, [*loc, *where]),
                    ids=[node.id],
                    hint="see ADR 0083 and the skill unit-ops-chromatography-and-ion-exchange: "
                    "each phase names a material inlet and outlet of the step, the load one "
                    "inlet of its own; yields of declared components, at most 1 in all",
                )
            )

        other = next((what for what in OTHERS if getattr(node, what, None)), None)
        if other is not None:
            add(f"a column is not also a {other}: split the step", [])
            continue
        if key == "blocks" and process.inside(node.id):
            add("column: on a block with steps inside; give it to the step that separates", [])
            continue
        ins = {p.id for p in node.ports if p.direction == "in" and p.kind == "material"}
        outs = {p.id for p in node.ports if p.direction == "out" and p.kind == "material"}
        used_in: set[str] = set()
        used_out: set[str] = set()
        for j, phase in enumerate(spec.phases):
            where = ["phases", j]
            if phase.inlet not in ins:
                add(f"phase {phase.id}: inlet {phase.inlet} is no material inlet port", where)
            if phase.outlet not in outs:
                add(f"phase {phase.id}: outlet {phase.outlet} is no material outlet port", where)
            used_in.add(phase.inlet)
            used_out.add(phase.outlet)
            for k, cut in enumerate(phase.cuts):
                if cut.outlet not in outs:
                    add(
                        f"phase {phase.id}: cut outlet {cut.outlet} is no material outlet port",
                        [*where, "cuts", k],
                    )
                used_out.add(cut.outlet)
            named = [*phase.composition, *phase.yields, *(n for c in phase.cuts for n in c.yields)]
            unknown = sorted({n for n in named if n not in comps})
            if unknown:
                add(f"phase {phase.id}: undeclared component(s) {unknown}", where)
        load = spec.load
        if any(p.inlet == load.inlet for p in spec.phases if p is not load):
            add(f"the load's inlet {load.inlet} is also a buffer's: give the load its own", [])
        if unused := sorted((ins - used_in) | (outs - used_out)):
            add(f"material port(s) {unused} of no phase or cut", ["phases"])
        if spec.capacity.component not in comps:
            add(f"capacity: undeclared component {spec.capacity.component!r}", ["capacity"])
        taken: dict[str, float] = {}
        for phase in spec.phases:
            for share in [phase.yields, *(c.yields for c in phase.cuts)]:
                for name, value in share.items():
                    taken[name] = taken.get(name, 0.0) + value
        for name in sorted(n for n, v in taken.items() if v > 1.0 + SUM_TOLERANCE):
            add(f"the yields of {name} sum to {taken[name]:.6g}, more than 1", ["phases"])
        velocity = load.velocity or spec.velocity
        residence = 60.0 * spec.bed_height / velocity
        measured = spec.capacity.residence_time
        if measured is not None and residence < measured * (1.0 - 1e-9):
            add(
                f"the load's residence time {residence:.4g} min is shorter than the "
                f"{measured:g} min the binding capacity was measured at",
                ["capacity", "residence_time"],
            )
    return findings


# -- the report: cheme process columns ---------------------------------------------------------


@dataclass
class ColumnReport:
    root: Path
    case: str | None
    process: Any
    findings: list[Finding] = field(default_factory=list)
    units: list[dict[str, Any]] = field(default_factory=list)
    source: SourceRevision = field(default_factory=lambda: SourceRevision(None))

    @property
    def loaded(self) -> bool:
        return self.process is not None and not any(f.level == "error" for f in self.findings)

    def to_json(self) -> str:
        return json.dumps(
            {
                "case": self.case,
                "units": self.units,
                "findings": [{**asdict(f), "id": f.id} for f in self.findings],
                "source": self.source.as_dict(),
            },
            indent=2,
        )


def _differences(process: Any, node: Any, case: str, result: ColumnResult) -> list[tuple[str, str]]:
    """(port, text) for each stream at a buffer inlet or an outlet whose flow, given or
    calculated, differs from the column's by more than 0.1 %."""
    from chemeascode.domains.process.model import stream_flows

    found = []
    streams = node_streams(process, node)
    for port, mass in [*result.inlets.items(), *result.outlets.items()]:
        stream = streams.get(port)
        if stream is None:
            continue
        total = stream_flows(process, stream, case).total
        expected = sum(mass.values())
        if total is not None and abs(total - expected) > 1e-3 * max(abs(expected), 1e-12):
            found.append(
                (port, f"{stream.id} at {port}: {total:.6g} kg/h, the column {expected:.6g}")
            )
    return found


def unit_entry(process: Any, node: Any, case: str) -> dict[str, Any]:
    """One column in *case*: its specification, solution per hour and per batch, or the
    problem that stopped it."""
    from chemeascode.domains.process.recipe import hours_per_batch

    entry: dict[str, Any] = {
        "id": node.id,
        "basis": "specified-step-yields",
        "assumptions": ASSUMPTIONS,
        "column": node.column.model_dump(mode="json"),
        "solution": None,
        "per_batch": None,
        "problem": None,
        "differences": [],
        "batch_note": None,
    }
    try:
        result = solve_node(process, node, case)
    except ColumnError as failure:
        entry["problem"] = str(failure)
        return entry
    entry["solution"] = result.entry()
    entry["differences"] = [text for _, text in _differences(process, node, case, result)]
    try:
        hours = hours_per_batch(process, case)
    except ValueError as failure:
        hours = None
        entry["batch_note"] = f"no batch: {failure}"
    if hours is None:
        entry["batch_note"] = entry["batch_note"] or (
            "no process/recipe.yaml: the bed volume and the amounts per batch need its batch"
        )
    else:
        entry["per_batch"] = result.batch(hours)
    return entry


def column_report(root: Path, case: str | None = None) -> ColumnReport:
    """Every column (``column:``) of the plant repository at *root* in *case* (default: the
    default case). Raises :class:`NotAPlantRepository` and :class:`UnknownCase`; a process
    that does not load is reported through ``findings``."""
    from chemeascode.domains.process.model import load

    root = Path(root)
    if not (root / PLANT_FILE).is_file():
        raise NotAPlantRepository(f"No {PLANT_FILE} in {root}.")
    source = source_revision(root, REPORT_INPUTS)
    process, findings = load(root)
    report = ColumnReport(root, None, process, findings, source=source)
    if not report.loaded:
        return report
    report.findings += rules(process)
    case = case or process.flowsheet.default_case()
    if case not in {c.id for c in process.flowsheet.cases}:
        raise UnknownCase(f"unknown case {case!r}")
    report.case = case
    fs = process.flowsheet
    keys = {n.id: ["steps", i] for i, n in enumerate(fs.steps)}
    keys |= {n.id: ["blocks", i] for i, n in enumerate(fs.blocks)}
    for node in [*fs.blocks, *fs.steps]:
        if getattr(node, "column", None) is None:
            continue
        entry = unit_entry(process, node, case)
        report.units.append(entry)
        line = _yaml_line(process.flowsheet_doc, [*keys[node.id], "column"])
        if entry["problem"]:
            report.findings.append(
                Finding(
                    FLOWSHEET_FILE,
                    "error",
                    "cheme.process-column-unsolved",
                    f"{node.id} ({case}): {entry['problem']}",
                    line=line,
                    ids=[node.id],
                    hint="correct the column's specification or its load stream",
                )
            )
        for text in entry["differences"]:
            report.findings.append(
                Finding(
                    FLOWSHEET_FILE,
                    "warning",
                    "cheme.process-column-outlet",
                    f"{node.id} ({case}): {text}",
                    line=line,
                    ids=[node.id],
                    hint="let cheme process propagate --fill write the column's streams, or "
                    "correct the specification",
                )
            )
        for note in (entry["solution"] or {}).get("notes", []):
            report.findings.append(
                Finding(
                    FLOWSHEET_FILE,
                    "info",
                    "cheme.process-column-note",
                    f"{node.id} ({case}): {note}",
                    line=line,
                    ids=[node.id],
                    hint="check the yields against the load's composition",
                )
            )
        if entry["batch_note"] and not entry["problem"]:
            report.findings.append(
                Finding(
                    FLOWSHEET_FILE,
                    "info",
                    "cheme.process-column-batch",
                    f"{node.id} ({case}): {entry['batch_note']}",
                    line=line,
                    ids=[node.id],
                    hint="write process/recipe.yaml (cheme process recipe) for the bed volume "
                    "and the buffers per batch",
                )
            )
    return report


def _num(value: float | None, unit: str = "", fmt: str = ".4g") -> str:
    return "-" if value is None else f"{value:{fmt}}{unit}"


def report_text(report: ColumnReport) -> str:
    """The columns of *report* as plain text."""
    lines = [f"Columns (case {report.case})"]
    if not report.units:
        lines.append("  none (no block or step with column:)")
    for unit in report.units:
        spec = unit["column"]
        lines.append(f"{unit['id']}: {spec['resin'].get('name') or 'resin'}, basis {unit['basis']}")
        if unit["problem"]:
            lines.append(f"  not solved: {unit['problem']}")
            continue
        sol = unit["solution"]
        cap = spec["capacity"]
        lines.append(
            f"  capacity {cap['value']:g} g/L of {cap['component']} x load ratio "
            f"{spec['load_ratio']:g}; bed loaded {sol['bed_l_h']:.6g} L per h of flows; "
            f"{sol['cycles']} cycle(s) per batch, cycle {sol['cycle_hours']:.4g} h, step "
            f"{sol['step_hours']:.4g} h per batch; load {sol['load_volumes']:.4g} CV at "
            f"{sol['residence_min']:.4g} min residence"
        )
        lines.append("  phase        kind         CV/cycle   h/cycle    m3/h        kg/h")
        for p in sol["phases"]:
            lines.append(
                f"  {p['id']:<12} {p['kind']:<12} {p['volumes']:<10.4g} "
                f"{p['hours_per_cycle']:<10.4g} {p['volume_m3_h']:<11.6g} {p['mass_kg_h']:.6g}"
            )
        for port, mass in sol["outlets"].items():
            conc = sol["concentrations"].get(port)
            lines.append(
                f"  out {port}: {sum(mass.values()):.6g} kg/h"
                + (f", {conc:.4g} g/L {sol['bound']}" if conc else "")
            )
        for name, ports in sol["yields"].items():
            shares = ", ".join(f"{port} {v:.4g}" for port, v in ports.items())
            lines.append(f"  {name}: {shares}")
        lines.append(
            f"  resin {_num(sol['resin_l_h'], ' L/h', '.4g')}"
            f" ({_num(sol['resin_kg_h'], ' kg/h', '.4g')}) over "
            f"{spec['resin']['lifetime']} cycles"
        )
        worst = max(
            (abs(b["in"] - b["out"]) for b in sol["balance"].values()),
            default=0.0,
        )
        lines.append(f"  balance: largest component residual {worst:.3g} kg/h")
        batch = unit["per_batch"]
        if batch is not None:
            lines.append(
                f"  per batch ({batch['hours_of_flows']:.4g} h of flows): bed "
                f"{batch['bed_volume_L']:.4g} L, diameter {batch['bed_diameter_m']:.4g} m at "
                f"{spec['bed_height']:g} cm; resin {batch['resin_L']:.4g} L"
                + (f" ({batch['resin_kg']:.4g} kg)" if batch["resin_kg"] is not None else "")
            )
            for pid, p in batch["phases"].items():
                lines.append(f"    {pid}: {p['volume_L']:.6g} L, {p['mass_kg']:.6g} kg")
    return "\n".join(lines)
