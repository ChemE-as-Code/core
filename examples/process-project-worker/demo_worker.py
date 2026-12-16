"""A plant's own dynamic model, run as a project worker (ADR 0116).

Standard library only, no solver installation: a stirred tank whose tracer decays by a
first-order reaction while the tank is fed, integrated with the explicit Euler method the plant
chose. It reports what a dynamic run of this adapter reports -- an outcome, messages and a
trajectory with its manifest -- and no stream value, because the flowsheet's case is a steady
average and nothing here states what this batch means for it.
"""

import csv
import hashlib
import json
import math
import sys
from pathlib import Path

#: First-order decay constant of the tracer, 1/h, and the integration step, h.
DECAY = 0.35
STEP = 0.05


def simulate(end_h, c0):
    """The tracer concentration over *end_h* hours from *c0*, as (time, concentration) rows."""
    rows, t, c = [(0.0, c0)], 0.0, c0
    while t < end_h - 1e-9:
        step = min(STEP, end_h - t)
        c += -DECAY * c * step
        t += step
        rows.append((round(t, 6), c))
    return rows


def main():
    request = json.loads(Path(sys.argv[1]).read_bytes())
    case = json.loads(Path(request["input"]).read_bytes())
    options = request.get("configuration") or {}
    end_h = float(options.get("end_h", case["end_h"]))
    rows = simulate(end_h, float(case["initial_mg_per_l"]))

    evidence = Path(request["evidence"])
    trajectory = evidence / "trajectory.csv"
    with trajectory.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["time", "tracer"])
        writer.writerows([(f"{t:g}", f"{c:.6f}") for t, c in rows])

    analytic = float(case["initial_mg_per_l"]) * math.exp(-DECAY * end_h)
    result = {
        "schema": "cheme/adapter-result/v2",
        "case": request["case"],
        "solver": {"name": "Tracer decay (explicit Euler)", "version": "1", "method": "euler"},
        "status": "completed",
        "outcome": {
            "mode": "dynamic",
            "convergence": "not-applicable",
            "integration": {
                "start": 0,
                "requested_end": end_h,
                "achieved_end": rows[-1][0],
                "time_unit": "h",
                "completed": True,
            },
            "steady_state": {"state": "not-evaluated"},
        },
        "units": [{"id": "TANK", "status": "simulated"}],
        # No stream values: this adapter publishes none (ADR 0116).
        "streams": [],
        "trajectories": [
            {
                "schema": "cheme/trajectory/v1",
                "path": "trajectory.csv",
                "format": "csv",
                "sha256": hashlib.sha256(trajectory.read_bytes()).hexdigest(),
                "time_variable": "time",
                "time_unit": "h",
                "start": 0,
                "end": rows[-1][0],
                "variables": [{"name": "tracer", "unit": "mg/L"}],
                "final_snapshot": {
                    "time": rows[-1][0],
                    "selection": "last-row",
                    "interpretation": "instantaneous",
                },
            }
        ],
        "messages": [
            f"Tracer {rows[-1][1]:.4f} mg/L after {rows[-1][0]:g} h; the analytic solution is "
            f"{analytic:.4f} mg/L ({abs(rows[-1][1] - analytic) / analytic:.1%} from the step).",
            "No stream value is published: the flowsheet's case is a steady average.",
        ],
    }
    Path(sys.argv[2]).write_text(json.dumps(result), encoding="utf-8")


if __name__ == "__main__":
    main()
