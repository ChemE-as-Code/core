"""Aspen Plus as a project-worker adapter on a reviewed, mapped model file (ADR 0097).

Core owns the mapping, its validation against the flowsheet, unit conversion, the decision
whether the run converged and what is published; the Windows worker
(``integrations/aspen_worker.py``) only opens the model, writes, runs and reads, following the
resolved plan (``cheme/aspen-plan/v1``) this module builds. The Aspen names, codes and paths
below were verified on Aspen Plus V14 (build 40.0.0.359) by the ADR's verify-live list
(``docs/framework/aspen-verify-live.md``).
"""

from __future__ import annotations

import json
import math
import re
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from chemeascode.domains.process.simulation import SIMULATION_FILE
from chemeascode.foundation.findings import Finding
from chemeascode.foundation.schemas.run import AdapterResult, Solver, StreamResult
from chemeascode.foundation.units import UnitError, convert_units, pressure_kind
from chemeascode.foundation.yamlsource import _yaml_line

from . import worker_model
from .worker_adapters import ProjectAdapter

PLAN_SCHEMA = "cheme/aspen-plan/v1"
READS_SCHEMA = "cheme/aspen-reads/v1"


@dataclass(frozen=True)
class Release:
    name: str
    plus_progid: str
    file_version_prefix: str


#: Aspen release -> its COM ProgID and the server's file version (verify-live item 1: V14 is
#: ``aspenplus.exe`` 40.0.0.359, late bound).
RELEASES = {"V14": Release("V14", "Apwn.Document.40.0", "40.")}

#: Aspen unit spelling -> cheme's spelling (ADR 0096: never a UCUM code; Aspen's ``C`` would be
#: the coulomb in UCUM). Aspen pressures are absolute. An alias enters only with a check of its
#: factor against Aspen (verify-live item 12: the same results read under the ENG and SI unit
#: sets, and tonne/hr against kg/sec, agree with cheme's factors to Aspen's nine digits; Btu
#: is the IT Btu). ``lbmol/hr`` has
#: no cheme unit and the calorie is unchecked (cheme's is the thermochemical one), so both wait.
UNIT_ALIASES = {
    "K": "K",
    "C": "°C",
    "N/sqm": "Pa(a)",
    "Pa": "Pa(a)",
    "kPa": "kPa(a)",
    "MPa": "MPa(a)",
    "bar": "bar(a)",
    "atm": "atm(a)",
    "kg/sec": "kg/s",
    "kg/hr": "kg/h",
    "kmol/sec": "kmol/s",
    "kmol/hr": "kmol/h",
    "Watt": "W",
    "kW": "kW",
    "MW": "MW",
    "F": "degF",
    "psia": "psi(a)",
    "lb/hr": "lb/h",
    "lbmol/hr": "lbmol/h",
    "tonne/hr": "t/h",
    "Btu/hr": "Btu/h",
}

_SEG = r"(?:[^\\{}]+|\{stream\})"
_BLOCK = r"\\Data\\Blocks\\[^\\{}]+(?:\\Data\\Blocks\\[^\\{}]+)*"
_COMP = r"(?:[^\\{}]+|\{component\})"

#: Node kinds whose value and unit are trusted (verify-live items 11 and 12: ``Value`` and
#: ``UnitString`` always move together; HEATX ``VALUE`` has no unit row and stays off), by role:
#: (pattern, quantity, basis). Anything else is refused, except as a compare ``expect``.
PATH_KINDS: dict[str, list[tuple[re.Pattern[str], str, str | None]]] = {
    "write": [
        (re.compile(rf"^\\Data\\Streams\\{_SEG}\\Input\\TEMP\\MIXED$"), "temperature", None),
        (re.compile(rf"^\\Data\\Streams\\{_SEG}\\Input\\PRES\\MIXED$"), "pressure", None),
        (re.compile(rf"^\\Data\\Streams\\{_SEG}\\Input\\TOTFLOW\\MIXED$"), "flow", None),
        (
            re.compile(rf"^\\Data\\Streams\\{_SEG}\\Input\\FLOW\\MIXED\\{_COMP}$"),
            "composition",
            None,
        ),
    ],
    "read": [
        (re.compile(rf"^\\Data\\Streams\\{_SEG}\\Output\\RES_TEMP$"), "temperature", None),
        (re.compile(rf"^\\Data\\Streams\\{_SEG}\\Output\\RES_PRES$"), "pressure", None),
        (re.compile(rf"^\\Data\\Streams\\{_SEG}\\Output\\RES_MASSFLOW$"), "flow", None),
        (re.compile(rf"^\\Data\\Streams\\{_SEG}\\Output\\RES_MOLEFLOW$"), "flow", None),
        (
            re.compile(rf"^\\Data\\Streams\\{_SEG}\\Output\\MOLEFRAC\\MIXED\\{_COMP}$"),
            "composition",
            "mole_fraction",
        ),
        (
            re.compile(rf"^\\Data\\Streams\\{_SEG}\\Output\\MASSFRAC\\MIXED\\{_COMP}$"),
            "composition",
            "mass_fraction",
        ),
        (
            # MCOMPR's WNET (power row) and QNET (enthalpy-flow row): checked as item 12 on
            # 2026-12-15 under SI, MET and ENG (ADR 0112)
            re.compile(rf"^{_BLOCK}\\Output\\(?:QCALC|BRAKE_POWER|REB_DUTY|COND_DUTY|WNET|QNET)$"),
            "duty",
            None,
        ),
    ],
}

#: Whole status codes of ``AttributeValue(12)`` -> ok / warning (verify-live items 8 and 9).
#: The code is Aspen's ``HAPCompStatusCode`` bit set, classified whole: 8321 is SUCCESS +
#: INPUT_COMPLETE + ENABLED (a clean unit block, design spec or Calculator), 9345 adds
#: UNRECONCILED (a clean RadFrac), 129 a converged user convergence block and 513 a converged
#: system one (``$OLVER``); 8324 and 132 are "completed with warnings", a warning only when the
#: block has results (8324 without results is a block fed nothing). Anything else fails: 8352
#: and 160 (errors, a loop at its cap), 2105474 (not run), 2105410 (input incomplete).
STATUS_CODES = {8321: "ok", 9345: "ok", 129: "ok", 513: "ok", 8324: "warning", 132: "warning"}
RESULTS_INCOMPATIBLE = 16
#: A unit block that finished with errors but has results (8352, e.g. DSTWU's "minimum reflux
#: is less than 0, reset to .1"). The plant's run fails on it; a cross-check (ADR 0110), which
#: publishes nothing to the plant, records it as a warning.
ERRORS_WITH_RESULTS = frozenset({8352})
#: Set by ``cheme process crosscheck`` around its run (:mod:`.crosscheck`), never by simulate.
TOLERATE_BLOCK_ERRORS: ContextVar[bool] = ContextVar("tolerate_block_errors", default=False)
#: COM errors that mean "no licence" (verify-live item 5 could not provoke one; empty until a
#: machine without a reachable licence server shows it).
LICENCE_HRESULTS: tuple[int, ...] = ()

#: Where the worker looks in the tree (verify-live items 8, 9, 13, 15, 16, 18).
TREE: dict[str, Any] = {
    "attributes": {"status": 12, "unit_row": 2},
    "unit_table": "\\Unit Table",
    "blocks": "\\Data\\Blocks",
    "flowsheeting": {
        "design-spec": "\\Data\\Flowsheeting Options\\Design-Spec",
        "calculator": "\\Data\\Flowsheeting Options\\Calculator",
    },
    "flowsheeting_targets": None,
    "convergence": "\\Data\\Convergence\\Convergence",
    # TOT_ITER is compared with the block's own MAXIT only: a system block (``$OLVER01``,
    # renamed on later runs) has no Input folder, and nested in a tear loop its TOT_ITER counts
    # across every outer iteration (50 against SEC_MAXIT 30 on a converged run), so a method's
    # global default is no limit for it. Its status code shows the cap (item 9).
    "convergence_counts": {"tot_iter": "Output\\TOT_ITER", "maxit": "Input\\MAXIT"},
    "components": "\\Data\\Components\\Specifications\\Input\\TYPE",
    "per_error": "\\Data\\Results Summary\\Run-Status\\Output\\PER_ERROR",
    "property_method": "\\Data\\Properties\\Specifications\\Input\\GOPSETNAME",
    # A pair given in the model's input is listed under <set>\Input\BDBANK2\<parameter>\<i j>
    # (core#593); one only retrieved from a databank is not, and a COM run does without it
    "binary_interaction": "\\Data\\Properties\\Parameters\\Binary Interaction",
    "binary_pairs": "Input\\BDBANK2",
    "reinit": 4,
    "active_attribute": None,
}

#: Activity-coefficient methods -> the binary parameter their liquid needs. A COM run of a
#: ``.bkp`` does not retrieve these from the VLE-IG databank, as Aspen's batch engine does: with
#: no pair in the model's input, the liquid is ideal and nothing says so (core#593).
ACTIVITY_PARAMETERS = {
    "NRTL": "NRTL",
    "NRTL-RK": "NRTL",
    "NRTL-HOC": "NRTL",
    "NRTL-NTH": "NRTL",
    "UNIQUAC": "UNIQ",
    "UNIQ-RK": "UNIQ",
    "UNIQ-HOC": "UNIQ",
    "UNIQ-NTH": "UNIQ",
}

#: Whether a run without reinitialising re-executes every block (verify-live item 18: after a
#: write every block runs again, from the previous solution; a stored ``.bkp`` opens with every
#: block not run (2105474) and no results, so nothing is left over from the stored file).
KEEP_ESTIMATES_VERIFIED = True

#: Composition basis -> the ``BASIS\MIXED`` keyword a composition write requires (verify-live
#: item 16: both are accepted tokens; an unknown one is refused by Aspen).
BASIS_TOKENS = {"mole_fraction": "MOLE-FRAC", "mass_fraction": "MASS-FRAC"}

#: A convergence block without its own limit is judged by its status code alone (verify-live
#: item 9: a loop stopped at its cap reads 160, errors, against 129 converged).
STATUS_ONLY_CONVERGENCE = True

ASPEN_RULES = frozenset(
    {
        "cheme.aspen-mapping-invalid",
        "cheme.aspen-mapping-target-protected",
        "cheme.aspen-unit-unknown",
        "cheme.aspen-session",
        "cheme.aspen-licence-unavailable",
        "cheme.aspen-unit-mismatch",
        "cheme.aspen-write-adjusted",
        "cheme.aspen-output-missing",
        "cheme.aspen-not-converged",
        "cheme.aspen-block-warning",
        "cheme.aspen-deviation",
        "cheme.aspen-binary-parameters-missing",
        "cheme.process-sim-method-unbenchmarked",
    }
)

_HINTS = {
    "cheme.aspen-mapping-invalid": "fix the aspen: entry (see docs/framework/aspen.md)",
    "cheme.aspen-mapping-target-protected": (
        "clear these cells in process/flowsheet.yaml, or drop the output; cheme never clears "
        "another producer's or an authored value"
    ),
    "cheme.aspen-unit-unknown": (
        "use an Aspen unit of the alias table (docs/framework/aspen.md) and absolute pressures"
    ),
}


def aspen_unit(unit: str) -> str:
    """*unit* (Aspen's spelling) in cheme's spelling; KeyError for one not in the table."""
    return UNIT_ALIASES[unit]


def path_kind(path: str, role: str) -> tuple[str, str | None] | None:
    """(quantity, basis) of a node kind on the verified list for *role*, or None."""
    for pattern, quantity, basis in PATH_KINDS[role]:
        if pattern.match(path):
            return quantity, basis
    return None


def _close(a: float, b: float, relative: float = 1e-9, absolute: float = 1e-12) -> bool:
    return abs(a - b) <= max(absolute, relative * max(abs(a), abs(b)))


def tokens_equal(value: Any, token: str) -> bool:
    """A guard's keyword: trimmed, case-insensitive; a non-string never matches."""
    return isinstance(value, str) and value.strip().upper() == token.strip().upper()


# -- expansion ----------------------------------------------------------------------------------


@dataclass
class Entry:
    """One expanded ``writes``/``outputs``/``compare`` item: one stream, the components
    resolved."""

    section: str
    index: int
    key: str
    line: int | None
    item: Any
    stream: str | None
    native: str | None
    paths: dict[str | None, str]  # component (None for a scalar) -> path


def _native(config, stream: str) -> str | None:
    """The Aspen id of cheme stream *stream* (identity without a stream mapping)."""
    mapping = config.mappings.streams
    if not mapping:
        return stream
    return next((native for native, cheme in mapping.items() if cheme == stream), None)


def expand(config, sim_doc: Any = None) -> tuple[list[Entry], list[Finding]]:
    """Every entry of the ``aspen:`` section, one per stream, with findings for templates that
    do not expand."""
    entries: list[Entry] = []
    found: list[Finding] = []
    for section in ("writes", "outputs", "compare"):
        for index, item in enumerate(getattr(config, section)):
            line = _yaml_line(sim_doc, ["aspen", section, index]) if sim_doc is not None else None
            ref = item.from_ if section == "writes" else (item.to if section == "outputs" else None)
            if section == "compare":
                ref = item.against
            streams = ref.ids if ref is not None else [None]
            many = ref is not None and ref.streams is not None
            template = "{stream}" in item.path
            if many != template:
                found.append(
                    _finding(
                        "cheme.aspen-mapping-invalid",
                        f"aspen.{section}[{index}]: {{stream}} goes with streams: (a list), "
                        "and a list needs {stream} in the path",
                        line,
                    )
                )
                continue
            composition = "{component}" in item.path
            quantity = ref.quantity if ref is not None else None
            if composition != (quantity == "composition"):
                found.append(
                    _finding(
                        "cheme.aspen-mapping-invalid",
                        f"aspen.{section}[{index}]: {{component}} goes with a composition, and a "
                        "composition needs {component} in the path",
                        line,
                    )
                )
                continue
            for stream in streams:
                native = _native(config, stream) if stream is not None else None
                if stream is not None and native is None:
                    found.append(
                        _finding(
                            "cheme.aspen-mapping-invalid",
                            f"aspen.{section}[{index}]: stream {stream} has no Aspen id in "
                            "mappings.streams",
                            line,
                            [stream],
                        )
                    )
                    continue
                path = item.path.replace("{stream}", native) if native else item.path
                paths = (
                    {
                        cid: path.replace("{component}", aid)
                        for cid, aid in config.components.items()
                    }
                    if composition
                    else {None: path}
                )
                key = f"{section}[{index}]" + (f"/{stream}" if many else "")
                entries.append(Entry(section, index, key, line, item, stream, native, paths))
    return entries, found


def _finding(rule, message, line=None, ids=None, level="error", hint=None) -> Finding:
    return Finding(
        SIMULATION_FILE,
        level,
        rule,
        message,
        line=line,
        ids=list(ids or []),
        hint=hint or _HINTS.get(rule, ""),
    )


# -- the flowsheet side -------------------------------------------------------------------------


def _flowsheet(process) -> dict[str, Any]:
    return process.flowsheet.model_dump(mode="json", by_alias=True, exclude_defaults=True)


def _units(process) -> dict[str, str]:
    units = process.flowsheet.units
    return {
        "temperature": units.temperature,
        "pressure": units.pressure,
        "flow": units.flow,
        "duty": units.duty,
    }


def _cell(doc: dict[str, Any], stream: str, case: str, quantity: str) -> Any:
    for row in doc.get("streams", []):
        if row.get("id") == stream:
            state = (row.get("state") or {}).get(case) or {}
            return state.get(quantity)
    return None


def _dimension_ok(aspen: str, target: str) -> bool:
    try:
        convert_units(1.0, aspen_unit(aspen), target)
    except (KeyError, UnitError, ValueError):
        return False
    return True


def _deepest(process, end) -> str:
    """The step (or innermost block) a stream end reaches through block port delegation."""
    for _ in range(len(process.kinds) + 1):
        if process.kinds.get(end.node) != "block":
            break
        inner = next(
            (
                type(end)(child.id, port.id)
                for child in process.children(end.node)
                for port in child.ports
                if port.delegates == end.port
            ),
            None,
        )
        if inner is None:
            break
        end = inner
    return end.node


def recycle(process, exclude: list[str] | tuple[str, ...] = ()) -> list[str]:
    """The material streams that lie on a loop of the flowsheet: a model that has one needs a
    tear convergence block Aspen can show (ADR 0097). A loop through a step the simulation file
    leaves out (*exclude*, a step or a block around it) is no loop of the model (ADR 0112)."""

    def left_out(node: str) -> bool:
        return any(process.within(node, x) for x in exclude)

    edges: list[tuple[str, str, str]] = []
    for stream in process.flowsheet.streams:
        if getattr(stream, "kind", "material") != "material":
            continue
        a, b = process.ends(stream)
        if a is None or b is None:
            continue
        a, b = _deepest(process, a), _deepest(process, b)
        if left_out(a) or left_out(b):
            continue
        edges.append((stream.id, a, b))
    after: dict[str, set[str]] = {}
    for _, a, b in edges:
        after.setdefault(a, set()).add(b)

    def reaches(start: str, goal: str) -> bool:
        seen, todo = {start}, [start]
        while todo:
            for nxt in after.get(todo.pop(), ()):
                if nxt == goal:
                    return True
                if nxt not in seen:
                    seen.add(nxt)
                    todo.append(nxt)
        return False

    return sorted({sid for sid, a, b in edges if a == b or reaches(b, a)})


# -- the adapter --------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class AspenAdapter(ProjectAdapter):
    application: Literal["plus"] = "plus"
    publication: Literal["measured", "molecular"] = "molecular"
    configuration_name: str = "aspen"
    interpreter_variable: str = "CHEME_ASPEN_PYTHON"
    located_findings: bool = True

    def validate_configuration(self, config) -> None:
        if "mode" in config.model_fields_set:
            raise ValueError("aspen.mode follows the simulator; remove it")
        config.mode = "steady-state"
        if config.mode not in self.modes:
            raise ValueError(f"{self.title} does not support mode {config.mode}")
        if config.options:
            raise ValueError(f"{self.title} takes no options")
        if config.keep_estimates and not KEEP_ESTIMATES_VERIFIED:
            raise ValueError(
                "aspen.keep_estimates: not yet allowed (ADR 0097: only once a live session shows "
                "that a run re-executes every block, verify-live item 18)"
            )
        if config.release not in RELEASES:
            raise ValueError(
                f"aspen.release: unknown release {config.release}; known: {', '.join(RELEASES)}"
            )

    def request_mode(self, config, case: str) -> str:
        return "steady-state"

    def request_configuration(self, config, process, case, sim_doc=None) -> dict[str, Any]:
        return build_plan(config, process, case, sim_doc)

    def finding_rule(self, rule: str | None) -> str:
        return rule if rule in ASPEN_RULES else "cheme.process-worker"

    def static_findings(self, config, process, sim_doc, case) -> list[Finding]:
        return static_findings(self, config, process, sim_doc, case)

    def transport(self, config):
        from chemeascode.integrations.aspen_session import AspenSessionTransport
        from chemeascode.integrations.workers import interpreter

        return AspenSessionTransport(interpreter(self.interpreter_variable))

    def normalize(self, result: AdapterResult, request, evidence: Path) -> AdapterResult:
        result = super().normalize(result, request, evidence)
        return normalize(result, request, evidence)


ASPEN_PLUS = AspenAdapter(id="aspen-plus", title="Aspen Plus", modes=("steady-state",))


# -- static findings ----------------------------------------------------------------------------


def static_findings(adapter, config, process, sim_doc, case) -> list[Finding]:
    """What is wrong with the ``aspen:`` section before any execution: every case when *case*
    is None (``cheme validate``), else the run's case."""
    entries, found = expand(config, sim_doc)
    doc = _flowsheet(process)
    units = _units(process)
    streams = {row["id"] for row in doc.get("streams", [])}
    cases = {c.id for c in process.flowsheet.cases}
    checked = sorted(cases) if case is None else [case]
    components = set(process.components())
    line = _yaml_line(sim_doc, ["aspen", "components"]) if sim_doc is not None else None
    if set(config.components) != components:
        found.append(
            _finding(
                "cheme.aspen-mapping-invalid",
                "aspen.components must list exactly the components of process/materials.yaml"
                f" (missing: {', '.join(sorted(components - set(config.components))) or '-'};"
                f" unknown: {', '.join(sorted(set(config.components) - components)) or '-'})",
                line,
            )
        )
    if len(set(config.components.values())) != len(config.components):
        found.append(
            _finding("cheme.aspen-mapping-invalid", "aspen.components: an Aspen id twice", line)
        )
    if pressure_kind(units["pressure"])[1] == "gauge":
        found.append(
            _finding(
                "cheme.aspen-unit-unknown",
                f"the flowsheet's pressure unit {units['pressure']} is gauge; Aspen pressures "
                "are absolute",
                _yaml_line(sim_doc, ["aspen"]) if sim_doc is not None else None,
            )
        )
    producer = adapter.producer(config)
    filled: dict[tuple[str, str], str] = {}
    written: dict[str, str] = {}
    for entry in entries:
        found += _entry_findings(entry, config, units, streams, cases, doc, checked)
        if entry.section == "outputs":
            quantity = entry.item.to.quantity
            cell_key = (entry.stream, quantity)
            if cell_key in filled:
                found.append(
                    _finding(
                        "cheme.aspen-mapping-invalid",
                        f"{entry.key}: {entry.stream}.{quantity} is already filled by "
                        f"{filled[cell_key]}",
                        entry.line,
                        [entry.stream],
                    )
                )
            filled[cell_key] = entry.key
            for each in checked:
                cell = _cell(doc, entry.stream, each, quantity)
                if isinstance(cell, dict) and not worker_model.owns(cell, producer):
                    found.append(
                        _finding(
                            "cheme.aspen-mapping-target-protected",
                            f"{entry.key}: {entry.stream}.{quantity} in case {each} is "
                            f"{cell.get('provenance', 'set')}"
                            + (f" ({cell.get('source')})" if cell.get("source") else "")
                            + "; Aspen would overwrite it",
                            entry.line,
                            [entry.stream],
                        )
                    )
        for path in entry.paths.values():
            if entry.section == "writes":
                written[path] = entry.key
    for entry in entries:
        if entry.section == "outputs":
            for path in entry.paths.values():
                if path in written:
                    found.append(
                        _finding(
                            "cheme.aspen-mapping-invalid",
                            f"{entry.key}: {path} is also written by {written[path]}",
                            entry.line,
                        )
                    )
    return found


def _entry_findings(entry, config, units, streams, cases, doc, checked) -> list[Finding]:
    item, out = entry.item, []

    def bad(message, rule="cheme.aspen-mapping-invalid"):
        out.append(_finding(rule, f"{entry.key}: {message}", entry.line, [entry.stream or ""]))

    if entry.stream is not None and entry.stream not in streams:
        bad(f"no stream {entry.stream} in process/flowsheet.yaml")
        return out
    role = "write" if entry.section == "writes" else "read"
    ref = getattr(item, {"writes": "from_", "outputs": "to", "compare": "against"}[entry.section])
    expect = entry.section == "compare" and item.expect is not None
    quantity = ref.quantity if ref is not None else None
    for path in entry.paths.values():
        kind = path_kind(path, role)
        if kind is None and not expect:
            bad(
                f"{path} is not a node kind cheme trusts for a {role} yet (ADR 0097: its value "
                "and unit must be shown to move together)"
            )
            return out
        if kind is not None and quantity is not None and kind[0] != quantity:
            bad(f"{path} holds a {kind[0]}, not the {quantity} it is mapped to")
            return out
        if kind is not None and kind[1] is not None and item.basis not in (None, kind[1]):
            bad(f"{path} holds a {kind[1]}, but basis says {item.basis}")
            return out
    if getattr(item, "sign", 1) != 1 and quantity not in (None, "duty"):
        bad("sign: -1 is for a duty only (it is applied before the unit conversion)")
    if expect:
        return out
    if quantity == "composition":
        if item.unit is not None:
            bad("a composition has no unit")
        if item.basis is None:
            bad("a composition needs basis: mole_fraction or mass_fraction")
    elif quantity is None:  # a literal write: its own unit is checked below
        if item.unit is not None and item.unit not in UNIT_ALIASES:
            bad(f"unknown Aspen unit {item.unit}", "cheme.aspen-unit-unknown")
    elif item.unit is None:
        bad("give the Aspen unit (unit:)")
    elif item.unit not in UNIT_ALIASES:
        bad(f"unknown Aspen unit {item.unit}", "cheme.aspen-unit-unknown")
    elif not _dimension_ok(item.unit, units[quantity]):
        bad(f"{item.unit} is not a unit of the flowsheet's {quantity} ({units[quantity]})")
    if entry.section == "writes":
        out += _write_findings(entry, config, units, cases, doc, checked, bad)
    if (
        entry.section == "compare"
        and item.against.case is not None
        and item.against.case not in cases
    ):
        bad(f"no case {item.against.case}")
    if entry.section == "compare":
        for each in [item.against.case] if item.against.case else checked:
            if each in cases and _cell(doc, entry.stream, each, quantity) is None:
                bad(f"{entry.stream}.{quantity} has no value in case {each} to compare with")
    return out


def _write_findings(entry, config, units, cases, doc, checked, bad) -> list[Finding]:
    item = entry.item
    path = next(iter(entry.paths.values()))
    if item.literal is not None:
        unit = item.literal.unit
        if (unit is None) != (item.unit is None):
            bad("a literal and its write both have a unit, or neither has")
        elif unit is not None and unit not in UNIT_ALIASES:
            bad(f"unknown Aspen unit {unit}", "cheme.aspen-unit-unknown")
        elif unit is not None and item.unit in UNIT_ALIASES:
            try:
                convert_units(1.0, aspen_unit(unit), aspen_unit(item.unit))
            except (UnitError, ValueError):
                bad(f"the literal's unit {unit} does not convert to {item.unit}")
    else:
        source = item.from_
        for each in [source.case] if source.case else checked:
            if each not in cases:
                bad(f"no case {each}")
                continue
            cell = _cell(doc, entry.stream, each, source.quantity)
            if not isinstance(cell, dict) or cell.get("provenance") == "calculated":
                bad(
                    f"{entry.stream}.{source.quantity} has no authored (given or assumed) value "
                    f"in case {each}"
                )
            elif source.quantity == "composition" and cell.get("basis") != item.basis:
                bad(
                    f"case {each} gives {entry.stream}'s composition as {cell.get('basis')}, "
                    f"the write says {item.basis}"
                )
    if "\\Input\\TOTFLOW\\" in path and _flowbase(item, entry.native, path) is None:
        bad("a TOTFLOW write needs a require: guard on FLOWBASE (MASS or MOLE) of its own stream")
    if "\\Input\\FLOW\\MIXED\\" in path and item.basis in BASIS_TOKENS:
        token = BASIS_TOKENS[item.basis]
        if not any(
            tokens_equal(guard, token)
            for guard in _guarded(item, entry.native, path, "BASIS\\MIXED")
        ):
            bad(
                "a composition write needs a require: guard on BASIS "
                f"(token {token}) of its own stream"
            )
    if item.used is None and _default_used(path, item, entry.native) is None:
        bad("give used: (the result node that shows the value Aspen used)")
    return []


def _on_stream(template: str, native: str | None) -> str:
    """*template* with ``{stream}`` replaced by the Aspen stream id *native*."""
    return template.replace("{stream}", native) if native else template


def _guarded(item, native: str | None, path: str, node: str) -> list[str]:
    """The tokens of the ``require:`` guards on the stream's own *node* (``FLOWBASE\\MIXED``,
    ``BASIS\\MIXED``): the guard must name the node of the stream *path* writes, not another
    stream's."""
    if "\\Input\\" not in path:
        return []
    want = (path.split("\\Input\\", 1)[0] + "\\Input\\" + node).upper()
    return [g.token for g in item.require if _on_stream(g.path, native).upper() == want]


def _flowbase(item, native: str | None, path: str) -> str | None:
    for token in _guarded(item, native, path, "FLOWBASE\\MIXED"):
        if token.strip().upper() in ("MASS", "MOLE"):
            return token.strip().upper()
    return None


def _default_used(path: str, item, native: str | None) -> tuple[str, str | None] | None:
    """The result node and unit that show the value Aspen used for a feed specification."""
    for node, result in (
        ("\\Input\\TEMP\\MIXED", "\\Output\\RES_TEMP"),
        ("\\Input\\PRES\\MIXED", "\\Output\\RES_PRES"),
    ):
        if path.endswith(node):
            return path[: -len(node)] + result, item.unit
    if path.endswith("\\Input\\TOTFLOW\\MIXED"):
        base = _flowbase(item, native, path)
        if base is None:
            return None
        result = "\\Output\\RES_MASSFLOW" if base == "MASS" else "\\Output\\RES_MOLEFLOW"
        return path[: -len("\\Input\\TOTFLOW\\MIXED")] + result, item.unit
    match = re.match(r"^(.*)\\Input\\FLOW\\MIXED\\([^\\]+)$", path)
    if match:
        frac = "MOLEFRAC" if item.basis == "mole_fraction" else "MASSFRAC"
        return f"{match[1]}\\Output\\{frac}\\MIXED\\{match[2]}", None
    return None


# -- the plan -----------------------------------------------------------------------------------


def _value(doc, units, stream, case, quantity, component=None) -> float:
    cell = _cell(doc, stream, case, quantity)
    if quantity == "composition":
        return float((cell.get("values") or {}).get(component, 0.0))
    return float(cell["value"]), cell.get("unit") or units[quantity]


def _excluded(sim_doc: Any) -> list[str]:
    """The steps and blocks the simulation file's ``exclude:`` leaves out. *sim_doc* is the
    file's YAML node (as ``translate.load`` gives it) or a plain mapping."""
    if hasattr(sim_doc, "get"):
        found = sim_doc.get("exclude")
        return [str(x) for x in found] if isinstance(found, list) else []
    pairs = getattr(sim_doc, "value", None)
    for key, value in pairs if isinstance(pairs, list) else []:
        if getattr(key, "value", None) == "exclude" and isinstance(value.value, list):
            return [str(item.value) for item in value.value]
    return []


def build_plan(config, process, case: str, sim_doc: Any = None) -> dict[str, Any]:
    """The resolved request for the worker: values in Aspen units, paths expanded, each entry
    keyed to its YAML line. The worker converts nothing and decides nothing beyond its stops."""
    entries, problems = expand(config, sim_doc)
    if problems:
        raise ValueError(problems[0].message)
    doc, units = _flowsheet(process), _units(process)
    release = RELEASES[config.release]
    plan: dict[str, Any] = {
        "schema": PLAN_SCHEMA,
        "application": "plus",
        "release": release.name,
        "progid": release.plus_progid,
        "file_version_prefix": release.file_version_prefix,
        "keep_estimates": config.keep_estimates,
        "components": list(config.components.values()),
        "tree": TREE,
        "activity_parameters": ACTIVITY_PARAMETERS,
        "writes": [],
        "outputs": [],
        "compare": [],
        "lines": {},
        "status_codes": {str(k): v for k, v in STATUS_CODES.items()},
        "results_incompatible_bit": RESULTS_INCOMPATIBLE,
        "licence_hresults": list(LICENCE_HRESULTS),
        "status_only_convergence": STATUS_ONLY_CONVERGENCE,
        "recycle": [] if config.acyclic else recycle(process, _excluded(sim_doc)),
        "tolerate_block_errors": TOLERATE_BLOCK_ERRORS.get(),
    }
    for entry in entries:
        item = entry.item
        if entry.line is not None:
            plan["lines"][entry.key] = entry.line
        if entry.section == "writes":
            plan["writes"] += _plan_writes(entry, doc, units, case)
        elif entry.section == "outputs":
            quantity = item.to.quantity
            for component, path in entry.paths.items():
                plan["outputs"].append(
                    {
                        "key": entry.key,
                        "path": path,
                        "unit": item.unit,
                        "stream": entry.native,
                        "quantity": quantity,
                        "component": component,
                        "basis": item.basis,
                        "sign": item.sign,
                        "target_unit": None if quantity == "composition" else units[quantity],
                    }
                )
        else:
            plan["compare"] += _plan_compare(entry, doc, units, case)
    return plan


def _plan_writes(entry, doc, units, case) -> list[dict[str, Any]]:
    item, rows = entry.item, []
    source = item.from_
    for component, path in entry.paths.items():
        if item.literal is not None:
            value = item.literal.value
            if item.literal.unit is not None and item.unit is not None:
                value = convert_units(value, aspen_unit(item.literal.unit), aspen_unit(item.unit))
        elif source.quantity == "composition":
            value = _value(doc, units, entry.stream, source.case or case, "composition", component)
        else:
            raw, unit = _value(doc, units, entry.stream, source.case or case, source.quantity)
            value = convert_units(raw, unit, aspen_unit(item.unit))
        if item.used is not None:
            used_path, used_unit = _on_stream(item.used.path, entry.native), item.used.unit
            if component is not None:
                used_path = used_path.replace("{component}", path.rsplit("\\", 1)[1])
            tolerance = item.used.tolerance
        else:
            used_path, used_unit = _default_used(path, item, entry.native)
            tolerance = None
        expected = value
        if item.literal is None and source.quantity == "composition" and item.used is None:
            # Aspen normalises a feed's fractions: what it uses is each over their sum (seen on
            # V14: 0.009247 of fractions summing to about 1.000001 was used as 0.00924699075)
            total = sum(
                _value(doc, units, entry.stream, source.case or case, "composition", c) or 0.0
                for c in entry.paths
            )
            if total > 0:
                expected = value / total
        if used_unit is not None and item.unit is not None and used_unit != item.unit:
            expected = convert_units(value, aspen_unit(item.unit), aspen_unit(used_unit))
        rows.append(
            {
                "key": entry.key,
                "path": path,
                "value": value,
                "unit": item.unit,
                "require": [
                    {"path": _on_stream(g.path, entry.native), "token": g.token}
                    for g in item.require
                ],
                "used": {
                    "path": used_path,
                    "unit": used_unit,
                    "expected": expected,
                    "absolute": tolerance.absolute if tolerance else 1e-9,
                    "relative": tolerance.relative if tolerance else 1e-6,
                },
            }
        )
    return rows


def _plan_compare(entry, doc, units, case) -> list[dict[str, Any]]:
    item, rows = entry.item, []
    for component, path in entry.paths.items():
        if item.expect is not None:
            expected = item.expect.value
        elif item.against.quantity == "composition":
            expected = _value(
                doc, units, entry.stream, item.against.case or case, "composition", component
            )
        else:
            raw, unit = _value(
                doc, units, entry.stream, item.against.case or case, item.against.quantity
            )
            expected = convert_units(raw, unit, aspen_unit(item.unit))
        rows.append(
            {
                "key": entry.key,
                "path": path,
                "unit": item.unit,
                "sign": item.sign,
                "expected": expected,
                "absolute": item.tolerance.absolute,
                "relative": item.tolerance.relative,
                "component": component,
            }
        )
    return rows


# -- normalisation ------------------------------------------------------------------------------


def _worker_finding(rule, message, key=None, level="error", hint="", lines=None):
    found = {"level": level, "rule": rule, "message": message, "hint": hint}
    if key is not None:
        found["ids"] = [key]
        if lines and key in lines:
            found["line"] = lines[key]
    return found


def classify(code: Any, has_results: Any, plan: dict[str, Any]) -> str:
    """ok, warning or failed for one whole status code (the provisional table, ADR 0097): the
    results-incompatible bit always fails; a warning code counts only with results; an
    unknown code fails."""
    if type(code) is not int or code & plan.get("results_incompatible_bit", RESULTS_INCOMPATIBLE):
        return "failed"
    kind = plan["status_codes"].get(str(code))
    if kind == "ok":
        return "ok"
    if kind == "warning":
        return "warning" if has_results is True else "failed"
    return "failed"


def normalize(result: AdapterResult, request, evidence: Path) -> AdapterResult:
    """The v2 result from the worker's reads: convergence from status codes and iteration
    counts, writes proven, every mapped output published or none (ADR 0097)."""
    plan = request.configuration
    lines = plan.get("lines", {})
    findings = list(result.findings)
    for f in findings:
        key = (f.get("ids") or [None])[0]
        if key in lines and "line" not in f:
            f["line"] = lines[key]
    reads_path = evidence / "aspen-reads.json"
    reads = json.loads(reads_path.read_text(encoding="utf-8")) if reads_path.is_file() else {}
    converged = False
    rows: list[StreamResult] = []
    if reads.get("schema") == READS_SCHEMA and reads.get("stage") == "complete":
        _binary_parameters(reads, findings)
        converged = _convergence(reads, plan, findings, lines)
        _proven_writes(reads, plan, findings, lines)
        values = _outputs(reads, plan, findings, lines)
        _compare(reads, plan, findings, lines)
        if not any(f.get("level") == "error" for f in findings):
            rows = [StreamResult(id=sid, values=cells) for sid, cells in values.items()]
    elif not any(f.get("level") == "error" for f in findings):
        findings.append(
            _worker_finding(
                "cheme.aspen-session",
                "the worker stopped before the run completed and reported no reason",
            )
        )
    method = (reads.get("property_method") or None) if reads else None
    findings.append(
        _worker_finding(
            "cheme.process-sim-method-unbenchmarked",
            f"Aspen property method {method or '(not read)'} is not benchmarked by core "
            "(ADR 0014); its results are the reviewed model's, not a validated prediction",
            level="info",
            hint="compare with measured or published data before relying on the values",
        )
    )
    failed = any(f.get("level") == "error" for f in findings)
    result.findings = findings
    result.streams = rows
    result.status = "failed" if failed else "converged"
    result.solver = Solver(
        name=result.solver.name, version=result.solver.version, method=method or None
    )
    from chemeascode.foundation.schemas.worker import NumericalOutcome

    result.outcome = NumericalOutcome(
        mode="steady-state",
        convergence="converged" if converged and not failed else "not-converged",
    )
    return result


def _binary_parameters(reads, findings) -> None:
    """An activity-coefficient method with no binary pair in the model's input ran with an
    ideal liquid (core#593): an error, so nothing is published."""
    binary = reads.get("binary_parameters")
    if not isinstance(binary, dict) or binary.get("pairs") != []:
        return
    parameter = binary.get("parameter")
    findings.append(
        _worker_finding(
            "cheme.aspen-binary-parameters-missing",
            f"property method {reads.get('property_method')} needs {parameter} binary "
            f"parameters, but the model's input gives none: a COM run does not retrieve them "
            "from the VLE-IG databank, so the liquid was ideal",
            hint=(
                f"run the .inp once with PROPERTY-REP PARAMS, copy the retrieved {parameter} "
                f"tables into PROP-DATA {parameter}-1 (BPVAL rows), and rebuild the .bkp "
                "(skill aspen-plus-input-language)"
            ),
        )
    )


def _convergence(reads, plan, findings, lines) -> bool:
    ok = True
    if not any(b.get("kind", "block") == "block" for b in reads.get("blocks", [])):
        ok = False
        findings.append(
            _worker_finding(
                "cheme.aspen-not-converged",
                "no block was read from the model, so nothing shows the run converged",
                hint="check the release and the model; report the tree path if it moved",
            )
        )
    if plan.get("recycle") and not reads.get("convergence"):
        ok = False
        findings.append(
            _worker_finding(
                "cheme.aspen-not-converged",
                "the flowsheet has a recycle ("
                + ", ".join(plan["recycle"])
                + ") but the model shows no convergence block to check",
                hint="define the tear convergence block explicitly in the reviewed model",
            )
        )
    for block in reads.get("blocks", []):
        name = block.get("path") or block.get("id")
        if block.get("active") is False:
            findings.append(
                _worker_finding(
                    "cheme.aspen-block-warning", f"{name} is deactivated", level="warning"
                )
            )
            for out in plan.get("outputs", []):
                if out["path"].startswith(str(block.get("path")) + "\\"):
                    findings.append(
                        _worker_finding(
                            "cheme.aspen-mapping-invalid",
                            f"{out['path']} reads from the deactivated block {name}",
                            out["key"],
                            lines=lines,
                        )
                    )
            continue
        kind = classify(block.get("code"), block.get("has_results"), plan)
        text = "; ".join(str(m) for m in block.get("messages") or [] if m)
        if (
            kind == "failed"
            and plan.get("tolerate_block_errors") is True
            and block.get("kind", "block") == "block"
            and block.get("code") in ERRORS_WITH_RESULTS
            and block.get("has_results") is True
        ):
            findings.append(
                _worker_finding(
                    "cheme.aspen-block-warning",
                    f"{name} completed with errors (status {block.get('code')})"
                    + (f": {text}" if text else "")
                    + "; recorded by the cross-check, never published to the plant (ADR 0110)",
                    level="warning",
                )
            )
            continue
        if kind == "warning":
            findings.append(
                _worker_finding(
                    "cheme.aspen-block-warning",
                    f"{name} completed with warnings (status {block.get('code')})"
                    + (f": {text}" if text else ""),
                    level="warning",
                )
            )
        elif kind != "ok":
            ok = False
            findings.append(
                _worker_finding(
                    "cheme.aspen-not-converged",
                    f"{name}: status {block.get('code')}"
                    + (" without results" if block.get("has_results") is False else "")
                    + (
                        " (unknown code)"
                        if str(block.get("code")) not in plan["status_codes"]
                        else ""
                    )
                    + (f": {text}" if text else ""),
                    hint="open the model in Aspen Plus and review the block",
                )
            )
    for conv in reads.get("convergence", []):
        name = conv.get("id")
        kind = classify(conv.get("code"), True, plan)
        tot, maxit = conv.get("tot_iter"), conv.get("maxit")
        counted = type(tot) in (int, float) and type(maxit) in (int, float)
        if kind == "failed":
            ok = False
            findings.append(
                _worker_finding(
                    "cheme.aspen-not-converged",
                    f"convergence block {name}: status {conv.get('code')}",
                    hint="review the tear convergence in Aspen Plus",
                )
            )
        elif counted and tot >= maxit:
            ok = False
            findings.append(
                _worker_finding(
                    "cheme.aspen-not-converged",
                    f"convergence block {name} stopped at its iteration limit ({tot} of {maxit})",
                    hint="the loop did not converge; raise the limit or review the tear",
                )
            )
        elif not counted and not plan.get("status_only_convergence"):
            ok = False
            findings.append(
                _worker_finding(
                    "cheme.aspen-not-converged",
                    f"convergence block {name}: its iteration count cannot be read, and a status "
                    "code alone does not show a loop stopped at its cap",
                    hint="define the tear convergence block explicitly in the reviewed model",
                )
            )
    return ok


def _proven_writes(reads, plan, findings, lines) -> None:
    done = {(w.get("key"), w.get("path")): w for w in reads.get("writes", [])}
    for write in plan.get("writes", []):
        got = done.get((write["key"], write["path"]))
        if got is None:
            findings.append(
                _worker_finding(
                    "cheme.aspen-write-adjusted",
                    f"{write['path']} was not written",
                    write["key"],
                    lines=lines,
                )
            )
            continue
        after = got.get("after_run") or {}
        value = after.get("value")
        if type(value) not in (int, float) or not _close(value, write["value"]):
            findings.append(
                _worker_finding(
                    "cheme.aspen-write-adjusted",
                    f"{write['path']} was {write['value']:g} when written and {value} after the "
                    "run: a design spec, Calculator or other option changed it",
                    write["key"],
                    lines=lines,
                    hint="remove the option that varies this input, or stop mapping it",
                )
            )
            continue
        used, want = got.get("used") or {}, write["used"]
        unit = (used.get("unit_string") or "").strip() or None
        if want["unit"] is not None and unit != want["unit"]:
            findings.append(
                _worker_finding(
                    "cheme.aspen-unit-mismatch",
                    f"{want['path']} reports {unit}, the plan expected {want['unit']}",
                    write["key"],
                    lines=lines,
                    hint="declare used.unit as the unit the model reports for that node",
                )
            )
            continue
        actual = used.get("value")
        if type(actual) not in (int, float) or abs(actual - want["expected"]) > max(
            want["absolute"] or 0.0,
            (want["relative"] or 0.0) * max(abs(actual), abs(want["expected"])),
        ):
            findings.append(
                _worker_finding(
                    "cheme.aspen-write-adjusted",
                    f"Aspen used {actual} at {want['path']}, not the written {want['expected']:g}:"
                    " the write was ignored (is the stream specified another way?)",
                    write["key"],
                    lines=lines,
                    hint="specify the stream by the mapped quantities in the reviewed model",
                )
            )


def _number(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _outputs(reads, plan, findings, lines) -> dict[str, dict[str, Any]]:
    got = {(r.get("key"), r.get("path")): r for r in reads.get("outputs", [])}
    cells: dict[str, dict[str, Any]] = {}
    for out in plan.get("outputs", []):
        read = got.get((out["key"], out["path"])) or {}
        value = read.get("value")
        if not _number(value):
            findings.append(
                _worker_finding(
                    "cheme.aspen-output-missing",
                    f"{out['path']} has no value ({value!r}); nothing is published",
                    out["key"],
                    lines=lines,
                    hint="check the block that produces it ran, or drop the output",
                )
            )
            continue
        unit = (read.get("unit_string") or "").strip() or None
        if unit != out["unit"]:
            findings.append(
                _worker_finding(
                    "cheme.aspen-unit-mismatch",
                    f"{out['path']} reports {unit}, the mapping declares {out['unit']}",
                    out["key"],
                    lines=lines,
                    hint="declare the unit the model's unit set reports for this node",
                )
            )
            continue
        stream = cells.setdefault(out["stream"], {})
        if out["quantity"] == "composition":
            comp = stream.setdefault("composition", {"values": {}, "basis": out["basis"]})
            comp["values"][out["component"]] = float(value)
        else:
            converted = convert_units(
                float(value) * out["sign"], aspen_unit(out["unit"]), out["target_unit"]
            )
            stream[out["quantity"]] = {"value": converted, "unit": out["target_unit"]}
    for sid, stream in cells.items():
        comp = stream.get("composition")
        if comp is not None:
            total = sum(comp["values"].values())
            if not math.isclose(total, 1, abs_tol=1e-8) or any(
                v < 0 for v in comp["values"].values()
            ):
                findings.append(
                    _worker_finding(
                        "cheme.aspen-output-missing",
                        f"the composition of {sid} sums to {total:.10g}, not 1; nothing is "
                        "published (never renormalised)",
                    )
                )
    return cells


def _compare(reads, plan, findings, lines) -> None:
    got = {(r.get("key"), r.get("path")): r for r in reads.get("compare", [])}
    for entry in plan.get("compare", []):
        read = got.get((entry["key"], entry["path"])) or {}
        value = read.get("value")
        if not _number(value):
            findings.append(
                _worker_finding(
                    "cheme.aspen-deviation",
                    f"{entry['path']} has no value to compare",
                    entry["key"],
                    level="warning",
                    lines=lines,
                )
            )
            continue
        unit = (read.get("unit_string") or "").strip() or None
        if unit != entry["unit"]:
            findings.append(
                _worker_finding(
                    "cheme.aspen-unit-mismatch",
                    f"{entry['path']} reports {unit}, the compare entry declares {entry['unit']}",
                    entry["key"],
                    level="warning",
                    lines=lines,
                )
            )
            continue
        actual = float(value) * entry["sign"]
        limit = max(
            entry["absolute"] or 0.0,
            (entry["relative"] or 0.0) * max(abs(actual), abs(entry["expected"])),
        )
        if abs(actual - entry["expected"]) > limit:
            findings.append(
                _worker_finding(
                    "cheme.aspen-deviation",
                    f"{entry['path']} is {actual:g}"
                    + (f" {entry['unit']}" if entry["unit"] else "")
                    + f", the authored value {entry['expected']:g} (tolerance {limit:g})",
                    entry["key"],
                    level="warning",
                    lines=lines,
                    hint="review the model or the authored value; nothing is changed",
                )
            )
