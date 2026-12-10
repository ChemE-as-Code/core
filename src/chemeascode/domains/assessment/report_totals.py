"""``cheme.estimate-total`` (error): the totals of the bulk estimate do not add up (ADR 0098).

``cheme assess estimate --write`` writes ``estimate/estimate.md`` with a summary table (materials,
direct, indirect, contingency, total) and ``estimate/estimate.csv`` with every priced row. The
total is direct + indirect + contingency, and each section's sum is the sum of its rows: an
arithmetic identity, so a summary that breaks it was edited by hand or copied wrong. Each figure
is written rounded to 0.01, so a sum of n figures may differ from its rounded total by up to
n x 0.005.
"""

from __future__ import annotations

import csv
import io
import re

from chemeascode.foundation.findings import Finding
from chemeascode.foundation.workspace import Workspace

ESTIMATE_CSV = "estimate/estimate.csv"
ESTIMATE_MD = "estimate/estimate.md"
#: Rounding of each written figure.
HALF_CENT = 0.005
_ROW = re.compile(
    r"^\|\s*(?:\*\*)?(?P<label>[^|*]+?)(?:\*\*)?\s*\|"
    r"\s*(?:\*\*)?(?P<value>-?[\d,]+(?:\.\d+)?)(?:\*\*)?\s*\|\s*$"
)
#: The summary rows, by the start of their label.
LABELS = {
    "materials": "materials",
    "direct": "direct",
    "indirect": "indirect",
    "contingency": "contingency",
    "total": "total",
}


def _summary(text: str) -> dict[str, tuple[float, int]]:
    """The summary table's figures, by row, with their line numbers."""
    found: dict[str, tuple[float, int]] = {}
    inside = False
    for number, line in enumerate(text.splitlines(), start=1):
        if line.startswith("## "):
            inside = line.strip() == "## Summary"
            continue
        if not inside:
            continue
        match = _ROW.match(line.strip())
        if not match:
            continue
        label = match["label"].strip().lower()
        for key, start in LABELS.items():
            if label.startswith(start) and key not in found:
                found[key] = (float(match["value"].replace(",", "")), number)
                break
    return found


def _sections(text: str) -> tuple[dict[str, float], dict[str, int]]:
    sums: dict[str, float] = {}
    counts: dict[str, int] = {}
    for row in csv.DictReader(io.StringIO(text)):
        section, cost = (row.get("section") or "").strip(), (row.get("cost") or "").strip()
        if not section or not cost:
            continue
        try:
            value = float(cost)
        except ValueError:
            continue
        sums[section] = sums.get(section, 0.0) + value
        counts[section] = counts.get(section, 0) + 1
    return sums, counts


def estimate_total_findings(workspace: Workspace) -> list[Finding]:
    md = workspace.root / ESTIMATE_MD
    if not md.is_file():
        return []
    rows = _summary(md.read_text(encoding="utf-8"))
    findings: list[Finding] = []

    def report(row: str, message: str, hint: str) -> None:
        findings.append(
            Finding(
                ESTIMATE_MD,
                "error",
                "cheme.estimate-total",
                message,
                line=rows[row][1],
                ids=[row],
                hint=hint,
                key=row,
            )
        )

    parts = ("direct", "indirect", "contingency")
    if "total" in rows and all(p in rows for p in parts):
        added = sum(rows[p][0] for p in parts)
        if abs(rows["total"][0] - added) > 3 * HALF_CENT + 1e-9:
            report(
                "total",
                f"total {rows['total'][0]:.2f} is not direct + indirect + contingency "
                f"= {added:.2f}",
                "rewrite the estimate with cheme assess estimate --write; do not edit it by hand",
            )
    path = workspace.root / ESTIMATE_CSV
    if not path.is_file():
        return findings
    sums, counts = _sections(path.read_text(encoding="utf-8"))
    expected = {
        "materials": (sums.get("material", 0.0), counts.get("material", 0)),
        "direct": (
            sums.get("material", 0.0) + sums.get("direct", 0.0),
            counts.get("material", 0) + counts.get("direct", 0),
        ),
        "indirect": (sums.get("indirect", 0.0), counts.get("indirect", 0)),
        "contingency": (sums.get("contingency", 0.0), counts.get("contingency", 0)),
    }
    for row, (value, count) in expected.items():
        if row not in rows or not count:
            continue
        if abs(rows[row][0] - value) > (count + 1) * HALF_CENT + 1e-9:
            report(
                row,
                f"{row} {rows[row][0]:.2f} is not the sum of its {count} rows in "
                f"{ESTIMATE_CSV}: {value:.2f}",
                "rewrite both with cheme assess estimate --write; do not edit them by hand",
            )
    return findings
