"""The rigorous column a shortcut column becomes (ADR 0118): ``cheme process rigorous-spec``.

A shortcut column (Fenske-Underwood-Gilliland) is for screening. The design models the column
stage by stage (``distillation_column``), and the shortcut's run gives the rigorous column's
starting point:

- ``stages``: the shortcut's Gilliland stage count (reboiler included) times a margin, rounded
  up, plus the condenser (stage 1);
- ``feed_stage``: Kirkbride's ratio of rectifying to stripping stages, from the feed's key
  mole fractions, the key specs and the run's bottoms-to-distillate ratio;
- ``condenser_spec``: the shortcut's reflux ratio;
- ``reboiler_spec``: the run's bottoms molar flow. A reflux ratio and a product flow run in
  DWSIM and in Aspen's RADFRAC alike; a mole-fraction spec needs a design spec in Aspen.

The product purities are then results, checked against the flowsheet's values; if they are not
met, the engineer raises the stages or the reflux. Nothing here writes a file: the proposal is
printed for the engineer (or agent) to put into ``process/simulation.yaml`` and record in
``DESIGN.md``.
"""

from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass, field
from typing import Any

from chemeascode.domains.process.schema import FLOW_UNITS
from chemeascode.domains.process.simulation import SIMULATION_FILE
from chemeascode.domains.process.simulation.record import RUN_FILE
from chemeascode.foundation.findings import Finding

RULE = "cheme.process-rigorous-spec"
#: The fields of a shortcut column a rigorous one does not take.
SHORTCUT_ONLY = (
    "light_key",
    "heavy_key",
    "light_key_in_bottoms",
    "heavy_key_in_distillate",
    "reflux_ratio",
)
#: Kirkbride's exponent.
KIRKBRIDE = 0.206


@dataclass
class Proposal:
    """One column's rigorous spec, how it was found, and what stopped it."""

    unit: str
    spec: dict[str, Any] = field(default_factory=dict)
    remove: list[str] = field(default_factory=list)
    derivation: list[str] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.spec) and not any(f.level == "error" for f in self.findings)

    def to_dict(self) -> dict[str, Any]:
        return {
            "unit": self.unit,
            "spec": self.spec,
            "remove": self.remove,
            "derivation": self.derivation,
            "findings": [dataclasses.asdict(f) for f in self.findings],
        }


def propose(
    process: Any,
    model: dict[str, Any],
    entry: dict[str, Any] | None,
    unit_id: str,
    *,
    case: str,
    margin: float = 1.1,
    reflux_ratio: float | None = None,
) -> Proposal:
    """The rigorous spec of shortcut column *unit_id* from the run *entry* of *case*.
    *margin*: on the shortcut's stage count; *reflux_ratio*: instead of the shortcut's."""
    out = Proposal(unit_id)

    def refuse(message: str, hint: str) -> Proposal:
        out.findings.append(
            Finding(SIMULATION_FILE, "error", RULE, message, ids=[unit_id], hint=hint)
        )
        return out

    unit = next((u for u in model.get("units", []) if u["id"] == unit_id), None)
    if unit is None:
        return refuse(
            f"{unit_id} is not a simulated unit of case {case}",
            "name a shortcut column of the simulator model (cheme process simulate --check)",
        )
    if unit["type"] != "shortcut_column":
        return refuse(
            f"{unit_id} is a {unit['type']}, not a shortcut_column",
            "the proposal starts from a shortcut column's run",
        )
    spec = unit["spec"]
    if spec["condenser"] != "total":
        return refuse(
            f"{unit_id}: a shortcut column with a {spec['condenser']} condenser has a vapour "
            "distillate; the rigorous partial condenser has a vapour and a liquid product",
            "convert it by hand: condenser: partial with vapor_flow (the shortcut's distillate) "
            "and condenser_spec.flow of the liquid distillate",
        )
    if entry is None:
        return refuse(
            f"no run of case {case} in {RUN_FILE}",
            f"run cheme process simulate --case {case} first",
        )
    row = next((u for u in entry.get("units", []) if u.get("id") == unit_id), None)
    results = (row or {}).get("results") or {}
    stages_sc = results.get("stages")
    if not isinstance(stages_sc, int | float) or not stages_sc > 0:
        return refuse(
            f"the run of case {case} gives {unit_id} no stage count",
            "rerun cheme process simulate; a shortcut column that did not converge has none",
        )
    streams = {s["id"]: s.get("values", {}) for s in entry.get("streams", [])}
    for s in model.get("streams", []):  # a feed of the model is no result of the run
        feed = s.get("feed")
        if feed and s["id"] not in streams and feed.get("mole_fractions"):
            streams[s["id"]] = {
                "composition": {"basis": "mole_fraction", "values": feed["mole_fractions"]},
                "flow": {"value": feed.get("mass_flow_kg_s"), "unit": "kg/s"},
            }
    feed_id = unit["inlets"][0]
    top_id, bottom_id = unit["outlets"][:2]
    comps = process.components()
    flows = {}
    fractions = {}
    for sid in (feed_id, top_id, bottom_id):
        values = streams.get(sid) or {}
        x = (values.get("composition") or {}).get("values") or {}
        if (values.get("composition") or {}).get("basis") != "mole_fraction" or not x:
            return refuse(
                f"the run gives stream {sid} no mole fractions",
                "rerun cheme process simulate",
            )
        molar = _molar_flow(values.get("flow"), x, comps)
        if molar is None:
            return refuse(
                f"stream {sid}'s flow does not convert to kmol/h (unit or molar masses missing)",
                "give the components' molar_mass in process/materials.yaml",
            )
        flows[sid], fractions[sid] = molar, x
    lk, hk = spec["light_key"], spec["heavy_key"]
    z = fractions[feed_id]
    d, b = flows[top_id], flows[bottom_id]
    if not (z.get(lk, 0) > 0 and z.get(hk, 0) > 0 and d > 0 and b > 0):
        return refuse(
            f"{unit_id}: the feed lacks a key, or a product has no flow, in the run",
            "check the run's streams of the column",
        )
    stages = math.ceil(margin * stages_sc) + 1  # stage 1 the condenser
    ratio = (
        (z[hk] / z[lk])
        * (spec["light_key_in_bottoms"] / spec["heavy_key_in_distillate"]) ** 2
        * (b / d)
    ) ** KIRKBRIDE
    purity = (spec["light_key_in_bottoms"] / spec["heavy_key_in_distillate"]) ** 2
    below = stages - 1  # equilibrium stages below the condenser, the reboiler included
    rectifying = below * ratio / (1 + ratio)
    feed_stage = min(max(2 + round(rectifying), 2), stages - 1)
    reflux = reflux_ratio if reflux_ratio is not None else spec["reflux_ratio"]
    rmin = results.get("min_reflux")
    source = (
        f"cheme process rigorous-spec: the bottoms of the shortcut run of case {case} "
        f"({entry.get('run_at', '')})"
    )
    out.spec = {
        "unit": "distillation_column",
        "stages": stages,
        "feed_stage": feed_stage,
        "condenser": "total",
        "condenser_spec": {"reflux_ratio": _round(reflux)},
        "reboiler_spec": {
            "flow": {
                "value": _round(b),
                "unit": "kmol/h",
                "provenance": "assumed",
                "source": source,
            }
        },
    }
    out.remove = list(SHORTCUT_ONLY)
    out.derivation = [
        f"stages {stages}: ceil({margin:g} x {stages_sc:.4g} Gilliland stages, reboiler "
        "included) + 1 condenser",
        f"feed_stage {feed_stage}: Kirkbride Nr/Ns = {ratio:.4g} (zHK/zLK {z[hk] / z[lk]:.4g}, "
        f"(xB,LK/xD,HK)^2 {purity:.4g}, "
        f"B/D {b / d:.4g}): {rectifying:.3g} of {below} stages above the feed",
        f"reflux ratio {_round(reflux):g}"
        + (" (given)" if reflux_ratio is not None else " (the shortcut's)")
        + (f"; the shortcut's minimum is {rmin:.4g}" if isinstance(rmin, int | float) else ""),
        f"bottoms {_round(b):g} kmol/h, distillate {_round(d):g} kmol/h (the run)",
        "then: check the products' key fractions against the flowsheet "
        f"({lk} in the bottoms {spec['light_key_in_bottoms']:g}, {hk} in the distillate "
        f"{spec['heavy_key_in_distillate']:g}); raise stages or reflux where they are missed",
    ]
    if isinstance(rmin, int | float) and rmin > 0 and reflux < 1.05 * rmin:
        out.findings.append(
            Finding(
                SIMULATION_FILE,
                "warning",
                RULE,
                f"{unit_id}: reflux ratio {reflux:g} is within 5 % of the shortcut's minimum "
                f"{rmin:.4g}; the rigorous column may miss the purities at any stage count",
                ids=[unit_id],
                hint="give --reflux-ratio (1.2 to 1.5 x the minimum is usual)",
            )
        )
    return out


def text(proposal: Proposal) -> str:
    """The proposal as a ``specs:`` entry to paste, with its derivation as comments."""
    import yaml

    lines = [f"# {line}" for line in proposal.derivation]
    lines.append(
        "# remove from the spec: " + ", ".join(proposal.remove) + " (a rigorous column's "
        "ends are condenser_spec and reboiler_spec)"
    )
    body = yaml.safe_dump(
        {"specs": {proposal.unit: proposal.spec}}, sort_keys=False, width=100
    ).rstrip()
    return "\n".join([*lines, body]) + "\n"


def _molar_flow(flow: Any, x: dict[str, float], comps: dict[str, Any]) -> float | None:
    """kmol/h of a run's stream flow ``{value, unit}`` with mole fractions *x*."""
    if not isinstance(flow, dict) or not isinstance(flow.get("value"), int | float):
        return None
    kind, factor = FLOW_UNITS.get(flow.get("unit") or "", ("", 0.0))
    value = flow["value"] * factor
    if kind == "mole":
        return value
    if kind != "mass":
        return None
    mw = 0.0
    for cid, xi in x.items():
        if xi <= 0:
            continue
        m = getattr(comps.get(cid), "molar_mass", None)
        if not m:
            return None
        mw += xi * m
    return value / mw if mw > 0 else None


def _round(value: float) -> float:
    return float(f"{value:.6g}")
