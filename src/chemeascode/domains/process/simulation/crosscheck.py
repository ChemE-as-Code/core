"""``cheme process crosscheck``: a case solved again by a second simulator, compared with the
plant's values (ADR 0110).

``process/simulation.yaml`` selects the simulator that fills the plant's stream values. A
cross-check is a second simulation file, ``process/simulation.<label>.yaml`` (the same schema,
any simulator: an Aspen Plus model, DWSIM, IDAES), solved for a case without writing to the
plant. ``--record`` copies the plant to a temporary folder, makes the second file its
``process/simulation.yaml``, clears the case's ``calculated`` stream values there so the second
simulator fills them, runs ``cheme process simulate --fill`` in the copy and compares what it
filled with the plant's values, stream by stream. The plant keeps two generated files:

* ``process/simulation-run.<label>.json`` (schema ``cheme/simulation-crosscheck/v1``): the second
  run (simulator, convergence, its findings) and one row per compared value, with the plant's
  value, its provenance and the difference;
* ``process/simulation-run.<label>.md``: the same as tables for a reader.

``--check`` runs nothing, so it needs no simulator: it reports a missing record and one made from
other inputs (the second file and the model files it names, or a plant run with another model
fingerprint). Neither file is ever edited by hand.

A model file that names the user or the machine it was saved on (Aspen Plus writes both into a
``.bkp``) is refused before anything runs: committing it would publish them.
"""

from __future__ import annotations

import datetime as _dt
import json
import math
import os
import re
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import yaml

from chemeascode.domains.process import FLOWSHEET_FILE
from chemeascode.domains.process.simulation import SIMULATION_FILE, record
from chemeascode.domains.process.simulation.aspen import TOLERATE_BLOCK_ERRORS
from chemeascode.foundation.findings import Finding
from chemeascode.foundation.schemas.run import finding_dict
from chemeascode.foundation.units import convert_units, to_kelvin, to_kpa_abs

SCHEMA = "cheme/simulation-crosscheck/v1"
LABEL = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
#: A relative difference above which a compared scalar is listed (info), and the same for a
#: mole or mass fraction as an absolute difference. They flag, they do not fail: two simulators
#: with different property data differ.
RELATIVE = 0.05
FRACTION = 0.01
#: A fraction of at least TRACE in either run is also listed when it differs by more than
#: SMALL_RELATIVE of the plant's value (ADR 0113): 65 % more of a by-product at 0.001 stays far
#: below FRACTION, yet it can drive a column downstream.
TRACE = 0.001
SMALL_RELATIVE = 0.25
#: What the copy leaves out: version control, run evidence and build output.
_IGNORE = shutil.ignore_patterns(
    ".git", "runs", "simulation-attempts", "site", ".venv", "node_modules", "__pycache__"
)
_SCALARS = ("temperature", "pressure", "flow", "duty")


def model_file(label: str) -> str:
    return f"process/simulation.{label}.yaml"


def record_file(label: str) -> str:
    return f"process/simulation-run.{label}.json"


def report_file(label: str) -> str:
    return f"process/simulation-run.{label}.md"


@dataclass
class CrosscheckResult:
    lines: list[str] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    written: list[str] = field(default_factory=list)
    not_converged: bool = False


def _finding(file: str, level: str, rule: str, message: str, hint: str = "", ids=None):
    return Finding(
        file, level, f"cheme.process-crosscheck-{rule}", message, ids=ids or [], hint=hint
    )  # type: ignore[arg-type]


def _sha(path: Path) -> str:
    """Line endings normalised, so a checkout with CRLF reads the same (provenance)."""
    from chemeascode.foundation.provenance import file_fingerprint

    return file_fingerprint(path)


def _load_second(root: Path, label: str) -> tuple[Any, list[Finding]]:
    """The second simulation file as a :class:`~.schema.Simulation`, or None and why not."""
    from chemeascode.domains.process.simulation.translate import load

    name = model_file(label)
    if not LABEL.match(label):
        return None, [
            _finding(
                name,
                "error",
                "label",
                f"{label!r} is not a cross-check label",
                "lower-case letters, digits and '-', at most 32 characters (e.g. aspen-plus)",
            )
        ]
    path = root / name
    if not path.is_file():
        return None, [
            _finding(
                name,
                "error",
                "missing",
                f"{name} does not exist",
                "write it like process/simulation.yaml (kind: simulation) for the second simulator",
            )
        ]
    with tempfile.TemporaryDirectory(prefix="cheme-crosscheck-") as tmp:
        (Path(tmp) / "process").mkdir()
        shutil.copyfile(path, Path(tmp) / SIMULATION_FILE)
        sim, _doc, found = load(Path(tmp))
    return sim, [replace(f, file=name) for f in found]


def _model_inputs(sim: Any) -> list[str]:
    """The files the second simulation names beyond the plant's own (an Aspen ``.bkp``)."""
    from .backends import BACKENDS

    own = set(record.RUN_INPUTS)
    return sorted(p for p in BACKENDS[sim.simulator].inputs(sim) if p not in own)


def fingerprints(root: Path, label: str, sim: Any) -> dict[str, str]:
    """The files a cross-check record depends on, beyond the plant run: the second simulation
    file and the model files it names."""
    paths = [model_file(label), *_model_inputs(sim)]
    return {p: _sha(root / p) for p in paths if (root / p).is_file()}


def identity_leaks(root: Path, paths: list[str]) -> list[str]:
    """*paths* whose bytes contain this account's user name or this machine's name."""
    names = {
        n
        for n in (
            os.environ.get("USERNAME"),
            os.environ.get("USER"),
            os.environ.get("COMPUTERNAME"),
        )
        if n and len(n) >= 3
    }
    leaks = []
    for p in paths:
        path = root / p
        if not path.is_file():
            continue
        data = path.read_bytes().lower()
        if any(n.lower().encode() in data for n in names):
            leaks.append(p)
    return leaks


def clear_calculated(
    flowsheet: dict[str, Any], case: str, keep: set[str] | frozenset[str] = frozenset()
) -> int:
    """Remove every ``calculated`` stream value of *case* from the flowsheet data (in place),
    so the second simulator fills them; return how many. The streams in *keep* stay: boundary
    streams from a step the simulation leaves out, whose values (``cheme process propagate``'s)
    are the simulators' input (ADR 0112)."""
    cleared = 0
    for stream in flowsheet.get("streams") or []:
        if (stream or {}).get("id") in keep:
            continue
        state = ((stream or {}).get("state") or {}).get(case)
        if not isinstance(state, dict):
            continue
        for name in (*_SCALARS, "composition"):
            cell = state.get(name)
            if isinstance(cell, dict) and cell.get("provenance") == "calculated":
                del state[name]
                cleared += 1
    return cleared


def _scalar(name: str, value: float, unit: str) -> float | None:
    if name == "temperature":
        return to_kelvin(value, unit)
    if name == "pressure":
        return to_kpa_abs(value, unit)
    return value


def _common(
    name: str, ref: Any, got: dict[str, Any], default: str
) -> tuple[float, float, str] | None:
    """The plant's value and the second simulator's in one unit, or None (not comparable)."""
    unit = ref.unit or default
    if name in ("temperature", "pressure"):
        a, b = _scalar(name, ref.value, unit), _scalar(name, got["value"], got["unit"])
        if a is None or b is None:
            return None
        return a, b, "K" if name == "temperature" else "kPa"
    try:
        return ref.value, convert_units(got["value"], got["unit"], unit), unit
    except (ValueError, KeyError, TypeError):
        return None


def _source(cell: Any) -> str:
    source = getattr(cell, "source", None)
    return str(source) if source else ""


def compare(
    process: Any, case: str, streams: list[dict[str, Any]], units: dict[str, str]
) -> list[dict[str, Any]]:
    """One row per value the second run gave that the plant also holds in *case*."""
    by_id = {s.id: s for s in process.flowsheet.streams}
    rows: list[dict[str, Any]] = []
    for entry in streams:
        stream = by_id.get(entry.get("id"))
        state = stream.state.get(case) if stream is not None else None
        if state is None:
            continue
        values = entry.get("values") or {}
        for name in _SCALARS:
            got, ref = values.get(name), getattr(state, name, None)
            if not isinstance(got, dict) or ref is None or ref.value is None:
                continue
            if got.get("unit") is None:
                got = {**got, "unit": units.get(name, "")}
            common = _common(name, ref, got, units.get(name, ""))
            if common is None:
                continue
            a, b, unit = common
            rows.append(
                {
                    "stream": stream.id,
                    "quantity": name,
                    "unit": unit,
                    "plant": a,
                    "provenance": ref.provenance,
                    "source": _source(ref),
                    "crosscheck": b,
                    "difference": b - a,
                    "relative": (b - a) / abs(a) if a else None,
                }
            )
        got, ref = values.get("composition"), getattr(state, "composition", None)
        if isinstance(got, dict) and ref is not None and got.get("basis") == ref.basis:
            mine = got.get("values") or {}
            for component in sorted(set(mine) & set(ref.values)):
                a, b = float(ref.values[component]), float(mine[component])
                rows.append(
                    {
                        "stream": stream.id,
                        "quantity": "composition",
                        "component": component,
                        "unit": ref.basis,
                        "plant": a,
                        "provenance": ref.provenance,
                        "source": _source(ref),
                        "crosscheck": b,
                        "difference": b - a,
                        "relative": (b - a) / abs(a) if a else None,
                    }
                )
    return rows


def _flagged(row: dict[str, Any]) -> bool:
    if row["quantity"] == "composition":
        return abs(row["difference"]) > FRACTION or _small_fraction(row)
    if row["quantity"] == "temperature":
        return abs(row["difference"]) > RELATIVE * 100  # 5 K at the default
    rel = row.get("relative")
    return rel is not None and abs(rel) > RELATIVE


def _small_fraction(row: dict[str, Any]) -> bool:
    """A fraction of at least TRACE that differs by more than SMALL_RELATIVE of the plant's."""
    if max(abs(row["plant"]), abs(row["crosscheck"])) < TRACE:
        return False
    rel = row.get("relative")
    return rel is None or abs(rel) > SMALL_RELATIVE


def summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Per quantity: how many values were compared and the largest difference."""
    out: dict[str, Any] = {}
    for name in (*_SCALARS, "composition"):
        mine = [r for r in rows if r["quantity"] == name]
        if not mine:
            continue
        key = "difference" if name in ("temperature", "composition") else "relative"
        scored = [r for r in mine if r.get(key) is not None]
        worst = max(scored, key=lambda r: abs(r[key])) if scored else None
        out[name] = {
            "compared": len(mine),
            "largest": None
            if worst is None
            else {
                "stream": worst["stream"],
                **({"component": worst["component"]} if "component" in worst else {}),
                key: worst[key],
            },
            "flagged": sum(1 for r in mine if _flagged(r)),
        }
    return out


def _clean(text: str, hide: list[str]) -> str:
    for h in hide:
        text = text.replace(h, "<copy>")
    return text


def boundary_streams(process: Any, sim: Any) -> set[str]:
    """The material streams that come from a step or block *sim* leaves out (``exclude:``):
    feeds of the simulated part, whatever their provenance. An energy stream from there is
    not one: its duty is the simulated unit's it enters (a shaft power, a heat duty)."""
    left_out = set(record.excluded(process, sim))
    found = set()
    for stream in process.flowsheet.streams:
        if getattr(stream, "kind", "material") != "material":
            continue
        start, _ = process.ends(stream)
        if start is not None and start.node in left_out:
            found.add(stream.id)
    return found


def _copy(root: Path, target: Path, label: str, case: str, keep: set[str]) -> int:
    shutil.copytree(root, target, ignore=_IGNORE)
    shutil.copyfile(root / model_file(label), target / SIMULATION_FILE)
    (target / record.RUN_FILE).unlink(missing_ok=True)
    path = target / FLOWSHEET_FILE
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    cleared = clear_calculated(data, case, keep)
    path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8", newline="\n"
    )
    return cleared


def record_crosscheck(
    root: Path,
    case: str,
    label: str,
    *,
    runner: Callable[..., Any] | None = None,
) -> CrosscheckResult:
    """Solve *case* with ``process/simulation.<label>.yaml`` in a copy of the plant and write
    the record and the report (module docstring). *runner* stands in for
    :func:`.run.run` (tests)."""
    from chemeascode.domains.process.model import load as load_process
    from chemeascode.foundation.workspace import Workspace

    result = CrosscheckResult()
    root = root.resolve()
    sim, found = _load_second(root, label)
    result.findings += found
    if sim is None:
        return result
    plant = record.entry_of(record.read(root), case)
    if plant is None:
        result.findings.append(
            _finding(
                record.RUN_FILE,
                "error",
                "no-plant-run",
                f"case {case}: no run recorded in {record.RUN_FILE} to compare with",
                "run cheme process simulate --fill first",
            )
        )
        return result
    leaks = identity_leaks(root, [model_file(label), *_model_inputs(sim)])
    for p in leaks:
        result.findings.append(
            _finding(
                p,
                "error",
                "identity",
                f"{p} contains this account's user name or this machine's name",
                "remove them from the file (Aspen Plus writes both into a .bkp) before it is "
                "recorded and committed",
            )
        )
    if leaks:
        return result
    process, _ = load_process(root)
    if process is None:
        result.findings.append(
            _finding(FLOWSHEET_FILE, "error", "no-plant", "the process does not load")
        )
        return result
    if runner is None:
        from .run import run as runner
    with tempfile.TemporaryDirectory(prefix="cheme-crosscheck-") as tmp:
        copy = Path(tmp) / "plant"
        cleared = _copy(root, copy, label, case, boundary_streams(process, sim))
        result.lines.append(
            f"{model_file(label)}: case {case} solved in a copy of the plant "
            f"({cleared} calculated value(s) cleared there)"
        )
        copied, problems = load_process(copy)
        if copied is None:
            result.findings += problems
            return result
        hide = sorted({str(copy), str(Path(tmp)), str(copy.resolve()), str(Path(tmp).resolve())})
        # a unit block that finished with errors but has results is recorded, not refused: the
        # second run publishes nothing to the plant (aspen.ERRORS_WITH_RESULTS)
        token = TOLERATE_BLOCK_ERRORS.set(True)
        try:
            ran = runner(Workspace(copy), copied, case, write=True)
        finally:
            TOLERATE_BLOCK_ERRORS.reset(token)
        for f in ran.findings:
            file = model_file(label) if f.file == SIMULATION_FILE else f.file
            result.findings.append(
                replace(f, file=file, message=_clean(f.message, hide), hint=_clean(f.hint, hide))
            )
        entry = record.entry_of(record.read(copy), case)
    if entry is None:
        result.findings.append(
            _finding(
                model_file(label),
                "error",
                "not-run",
                f"case {case}: the second simulator recorded no run",
                "see the findings above",
            )
        )
        return result
    converged = record.numerically_converged(entry)
    result.not_converged = not converged
    units = {
        "temperature": process.flowsheet.units.temperature,
        "pressure": process.flowsheet.units.pressure,
        "flow": process.flowsheet.units.flow,
        "duty": process.flowsheet.units.duty,
    }
    rows = compare(process, case, entry.get("streams") or [], units) if converged else []
    simulator = entry.get("simulator") or {}
    now = _dt.datetime.now(_dt.UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    kept = [f for f in result.findings if f.level in ("error", "warning")]
    case_entry = {
        "case": case,
        "run_at": now,
        "tool": entry.get("tool"),
        "simulator": {k: simulator.get(k) for k in ("name", "version", "method") if k in simulator},
        "model_fingerprint": entry.get("model_fingerprint"),
        "converged": converged,
        "status": entry.get("status"),
        "plant_run": {
            "file": record.RUN_FILE,
            "simulator": {
                k: (plant.get("simulator") or {}).get(k) for k in ("name", "version", "method")
            },
            "model_fingerprint": plant.get("model_fingerprint"),
            "run_at": plant.get("run_at"),
        },
        "inputs": {"fingerprints": fingerprints(root, label, sim)},
        "summary": summary(rows),
        "values": rows,
        "findings": [finding_dict(f) for f in kept],
    }
    data = read(root, label) or {"schema": SCHEMA, "kind": "simulation-crosscheck", "cases": {}}
    data["label"] = label
    data["file"] = model_file(label)
    data["cases"][case] = case_entry
    data["cases"] = dict(sorted(data["cases"].items()))
    (root / record_file(label)).write_text(
        json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    (root / report_file(label)).write_text(report(data), encoding="utf-8", newline="\n")
    result.written += [record_file(label), report_file(label)]
    result.lines.append(
        f"{record_file(label)}: case {case}, {len(rows)} value(s) compared"
        + ("" if converged else " (the second run did not converge)")
    )
    result.lines += _summary_lines(case_entry["summary"])
    return result


def read(root: Path, label: str) -> dict[str, Any] | None:
    path = root / record_file(label)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        return None
    if not isinstance(data.get("cases"), dict):
        return None
    return data


def check_crosscheck(root: Path, case: str, label: str) -> CrosscheckResult:
    """Report a missing or stale record of *case*, and the values it flags (runs nothing)."""
    result = CrosscheckResult()
    root = root.resolve()
    sim, found = _load_second(root, label)
    result.findings += found
    if sim is None:
        return result
    entry = ((read(root, label) or {}).get("cases") or {}).get(case)
    if not isinstance(entry, dict):
        result.findings.append(
            _finding(
                record_file(label),
                "warning",
                "missing-record",
                f"case {case}: no cross-check recorded",
                f"run cheme process crosscheck {label} --record --case {case} where the "
                "simulator is installed",
            )
        )
        return result
    changed = []
    recorded = (entry.get("inputs") or {}).get("fingerprints") or {}
    now = fingerprints(root, label, sim)
    changed += [p for p in sorted(set(recorded) | set(now)) if recorded.get(p) != now.get(p)]
    plant = record.entry_of(record.read(root), case) or {}
    if (entry.get("plant_run") or {}).get("model_fingerprint") != plant.get("model_fingerprint"):
        changed.append(f"{record.RUN_FILE} (case {case})")
    if changed:
        result.findings.append(
            _finding(
                record_file(label),
                "warning",
                "stale",
                f"case {case}: recorded from other inputs; changed since: " + ", ".join(changed),
                f"run cheme process crosscheck {label} --record --case {case} again",
            )
        )
    if not entry.get("converged"):
        result.findings.append(
            _finding(
                record_file(label),
                "warning",
                "not-converged",
                f"case {case}: the second simulator did not converge",
                f"see the findings in {record_file(label)}",
            )
        )
    for row in entry.get("values") or []:
        if _flagged(row):
            result.findings.append(
                _finding(
                    record_file(label),
                    "info",
                    "deviation",
                    f"case {case}: {_describe(row)}",
                    "two simulators with different property data differ; review the model "
                    "that is off before relying on the value",
                    ids=[row["stream"]],
                )
            )
    result.lines.append(
        f"{record_file(label)}: case {case}, "
        f"{(entry.get('simulator') or {}).get('name')} against "
        f"{((entry.get('plant_run') or {}).get('simulator') or {}).get('name')}, "
        f"{len(entry.get('values') or [])} value(s)"
    )
    result.lines += _summary_lines(entry.get("summary") or {})
    return result


def _num(x: float | None, digits: int = 4) -> str:
    if x is None or not math.isfinite(x):
        return "–"
    return f"{x:.{digits}g}"


def _pct(x: float | None) -> str:
    return "–" if x is None else f"{x * 100:+.1f} %"


def _describe(row: dict[str, Any]) -> str:
    what = row["quantity"] + (f" of {row['component']}" if row.get("component") else "")
    off = (
        _pct(row.get("relative"))
        if row["quantity"] not in ("temperature", "composition")
        else f"{row['difference']:+.3g} {'K' if row['quantity'] == 'temperature' else ''}".strip()
    )
    if row["quantity"] == "composition" and abs(row["difference"]) <= FRACTION:
        rel = row.get("relative")
        none = rel is None or abs(row["plant"]) < TRACE * 1e-3
        off += " (next to none in the plant)" if none else f" ({_pct(rel)} of the plant's)"
    return (
        f"stream {row['stream']}: {what} {_num(row['crosscheck'])}, the plant's "
        f"{_num(row['plant'])} {row['unit']} ({row['provenance']}): {off}"
    )


def _summary_lines(summ: dict[str, Any]) -> list[str]:
    lines = []
    for name, info in summ.items():
        worst = info.get("largest") or {}
        if "relative" in worst:
            off = _pct(worst["relative"])
        elif "difference" in worst:
            off = f"{worst['difference']:+.3g}" + (" K" if name == "temperature" else "")
        else:
            off = "–"
        where = worst.get("stream", "")
        if worst.get("component"):
            where += f" {worst['component']}"
        lines.append(
            f"  {name}: {info['compared']} compared, largest difference {off}"
            + (f" ({where})" if where else "")
            + (f", {info['flagged']} beyond the listing threshold" if info.get("flagged") else "")
        )
    return lines


def report(data: dict[str, Any]) -> str:
    """The Markdown report of a cross-check record."""
    label = data.get("label", "")
    out = [
        f"# Cross-check `{label}`",
        "",
        f"Generated by `cheme process crosscheck {label} --record` from `{data.get('file')}`; "
        "do not edit (ADR 0110). Each value the second simulator gave is set against the "
        "plant's value in `process/flowsheet.yaml`, with that value's provenance. Relative "
        "differences are (cross-check − plant) / plant; temperatures and mole fractions as "
        f"differences. Listed beyond {RELATIVE:.0%} relative, {RELATIVE * 100:g} K or "
        f"{FRACTION:g} in a fraction, and a fraction of at least {TRACE:g} beyond "
        f"{SMALL_RELATIVE:.0%} of the plant's.",
    ]
    for case, entry in (data.get("cases") or {}).items():
        sim = entry.get("simulator") or {}
        plant = entry.get("plant_run") or {}
        psim = plant.get("simulator") or {}
        out += [
            "",
            f"## Case `{case}`",
            "",
            f"- Cross-check: {sim.get('name')} {sim.get('version') or ''}".rstrip()
            + (f", {sim.get('method')}" if sim.get("method") else "")
            + f"; {'converged' if entry.get('converged') else 'did not converge'}; "
            f"recorded {entry.get('run_at')}.",
            f"- Plant: {psim.get('name')} {psim.get('version') or ''}".rstrip()
            + (f", {psim.get('method')}" if psim.get("method") else "")
            + f" (`{plant.get('file')}`, run {plant.get('run_at')}).",
        ]
        rows = entry.get("values") or []
        duties = [r for r in rows if r["quantity"] == "duty"]
        if duties:
            out += [
                "",
                "### Energy streams",
                "",
                "| Stream | Plant | Cross-check | Unit | Difference | Plant value |",
                "|---|---:|---:|---|---:|---|",
            ]
            out += [
                f"| {r['stream']} | {_num(r['plant'], 6)} | {_num(r['crosscheck'], 6)} | "
                f"{r['unit']} | {_pct(r.get('relative'))} | {r['provenance']} |"
                for r in duties
            ]
        streams: dict[str, dict[str, Any]] = {}
        for r in rows:
            if r["quantity"] != "duty":
                streams.setdefault(r["stream"], {}).setdefault(r["quantity"], []).append(r)
        if streams:
            out += [
                "",
                "### Material streams",
                "",
                "| Stream | T plant / cross-check (K) | p plant / cross-check (kPa) | Flow "
                "difference | Largest fraction difference |",
                "|---|---|---|---:|---|",
            ]
            for sid, got in streams.items():
                t = (got.get("temperature") or [None])[0]
                p = (got.get("pressure") or [None])[0]
                f = (got.get("flow") or [None])[0]
                comp = got.get("composition") or []
                worst = max(comp, key=lambda r: abs(r["difference"])) if comp else None
                out.append(
                    f"| {sid} | "
                    + (f"{_num(t['plant'], 5)} / {_num(t['crosscheck'], 5)}" if t else "–")
                    + " | "
                    + (f"{_num(p['plant'], 5)} / {_num(p['crosscheck'], 5)}" if p else "–")
                    + " | "
                    + (_pct(f.get("relative")) if f else "–")
                    + " | "
                    + (f"{worst['component']} {worst['difference']:+.2g}" if worst else "–")
                    + " |"
                )
        found = entry.get("findings") or []
        if found:
            out += ["", "### Findings of the cross-check run", ""]
            out += [f"- {f['level']} `{f['rule']}`: {f['message']}" for f in found]
    return "\n".join(out) + "\n"
