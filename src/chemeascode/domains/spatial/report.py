"""``cheme layout report``: what the generated model holds, line by line.

Per line number of the line list (and every line the P&IDs route): its routed and unrouted
segments with the reasons, its routed length, how it was routed and why (rack or local); the
router's counts per method and per reason (one per chain) and how the battery limit ends were
placed; the rack fill per tier; the model rule findings by rule; and how many objects are
generated, pinned or declared.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from chemeascode.foundation.findings import Finding


def layout_report(
    model: dict[str, Any], findings: list[Finding], line_numbers: list[str] | None = None
) -> dict[str, Any]:
    """The report as data (see the module text)."""
    lines: dict[str, dict[str, Any]] = {}
    for number in line_numbers or []:
        lines[number] = {"line": number, "routed": [], "unrouted": [], "length": 0.0}
    for pipe in model.get("pipes", []):
        entry = lines.setdefault(
            pipe["line"], {"line": pipe["line"], "routed": [], "unrouted": [], "length": 0.0}
        )
        entry["routed"].append(pipe["id"])
        entry["length"] += pipe.get("length", 0.0)
        entry.setdefault("methods", Counter())[pipe["method"]] += 1
        if pipe.get("reason"):
            entry.setdefault("reasons", Counter())[pipe["reason"]] += 1
    for item in model.get("unrouted", []):
        entry = lines.setdefault(
            item["line"], {"line": item["line"], "routed": [], "unrouted": [], "length": 0.0}
        )
        entry["unrouted"].append({"segment": item["segment"], "reason": item["reason"]})
    for entry in lines.values():
        entry["length"] = round(entry["length"], 1)
        entry["methods"] = dict(sorted(entry.get("methods", Counter()).items()))
        entry["reasons"] = dict(sorted(entry.get("reasons", Counter()).items()))
        if entry["unrouted"] and entry["routed"]:
            entry["status"] = "partly routed"
        elif entry["routed"]:
            entry["status"] = "routed"
        elif entry["unrouted"] and all(
            u["reason"].startswith("skipped") for u in entry["unrouted"]
        ):
            entry["status"] = "skipped"
        elif entry["unrouted"]:
            entry["status"] = "unrouted"
        else:
            entry["status"] = "not on a P&ID"
    sources: Counter[str] = Counter()
    for section in ("equipment", "structures", "platforms", "pipes", "inline", "zones"):
        for obj in model.get(section, []):
            sources[f"{section}:{obj.get('source', '?')}"] += 1
    rules = Counter(f.rule for f in findings)
    return {
        "lines": sorted(lines.values(), key=lambda e: e["line"]),
        "climbing": _extremes(model, "rise"),
        "longest": _extremes(model, "length"),
        "rack_fill": (model.get("routing") or {}).get("rack_fill", []),
        "methods": (model.get("routing") or {}).get("methods", {}),
        "reasons": (model.get("routing") or {}).get("reasons", {}),
        "battery_limits": (model.get("routing") or {}).get("battery_limits", {}),
        "findings": dict(sorted(rules.items())),
        "sources": dict(sorted(sources.items())),
        "review_needed": sorted(
            p["id"]
            for p in [*model.get("platforms", []), *model.get("pipes", [])]
            if p.get("review_needed")
        ),
    }


#: Routes listed per extreme (climbing farthest over their ends, longest).
EXTREMES = 10


def _extremes(model: dict[str, Any], by: str) -> list[dict[str, Any]]:
    """The :data:`EXTREMES` routes that climb farthest over their own ends, or the longest ones:
    each with its top, the higher of its two ends and the climb between them.

    Ranked by the climb and not by the elevation, because a plant's highest routes are the ones
    whose *ends* are high (a stack, a nozzle up a structure) and they crowd out the route that
    is high for no reason: in the plant this came from, a DN 100 line at 21.1 m with both ends
    at 6.1 m was only the eleventh highest. ``cheme.layout-pipe-rise`` is the rule; this list is
    what a reviewer reads to see whether anything is near it.
    """
    rows = []
    for pipe in model.get("pipes", []):
        points = list(pipe.get("points") or [])
        if len(points) < 2:
            continue
        top = max(p[2] for p in points)
        ends = max(points[0][2], points[-1][2])
        rows.append(
            {
                "pipe": pipe["id"],
                "line": pipe["line"],
                "top": round(top, 2),
                "ends": round(ends, 2),
                "rise": round(top - ends, 2),
                "length": round(pipe.get("length", 0.0), 1),
                "method": pipe.get("method"),
            }
        )
    return sorted(rows, key=lambda r: -r[by])[:EXTREMES]


def format_report(report: dict[str, Any]) -> list[str]:
    """The report as text lines."""
    out = ["lines:"]
    for entry in report["lines"]:
        methods = ", ".join(f"{k} {v}" for k, v in entry["methods"].items())
        out.append(
            f"  {entry['line']}: {entry['status']}, {len(entry['routed'])} segments, "
            f"{entry['length']:g} m" + (f" ({methods})" if methods else "")
        )
        for item in entry["unrouted"]:
            out.append(f"    unrouted {item['segment']}: {item['reason']}")
    for title, key in (
        ("methods (chains)", "methods"),
        ("reasons (chains)", "reasons"),
        ("battery limit ends", "battery_limits"),
    ):
        if report.get(key):
            out.append(f"{title}:")
            out += [f"  {k}: {v}" for k, v in report[key].items()]
    for title, key in (
        ("routes climbing over their ends", "climbing"),
        ("longest routes", "longest"),
    ):
        if not report.get(key):
            continue
        out.append(f"{title}:")
        for row in report[key]:
            out.append(
                f"  {row['pipe']} ({row['line']}): top {row['top']:g} m, ends {row['ends']:g} m, "
                f"climbs {row['rise']:g} m over them, {row['length']:g} m {row['method']}"
            )
    out.append("rack fill:")
    for fill in report["rack_fill"]:
        out.append(
            f"  {fill['rack']} tier {fill['tier']:g} m: {fill['used_m']:.2f} of "
            f"{fill['width_m']:g} m ({fill['fill'] * 100:.0f} %)"
        )
    out.append(
        "findings: " + (", ".join(f"{k} {v}" for k, v in report["findings"].items()) or "none")
    )
    out.append("objects: " + ", ".join(f"{k} {v}" for k, v in report["sources"].items()))
    if report["review_needed"]:
        out.append(f"review needed (generated, not pinned): {len(report['review_needed'])}")
    return out
