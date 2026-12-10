"""``cheme.lca-exergy-mismatch`` (warning): an allocation exergy the LCA study gives against the
exergy of the product's stream (ADR 0098).

``allocation.properties.<product>.exergy`` of ``lca/lca.yaml`` (kJ per kg) weighs a co-product
by the work it holds. Where the product is a flowsheet product, its stream's specific exergy is
known independently:

- from the stream's current calculated ``exergy`` and ``molar_mass`` (``cheme process props``);
- else, for water and steam (at least 99.9 mol% H2O, with the ``props`` extra installed), from
  IAPWS-95: ``(h - h0) - T0 (s - s0)`` against liquid water at the dead state of the chemical
  exergy table (298.15 K, 101.325 kPa), plus the standard chemical exergy of liquid water
  (Szargut, Morris and Steward 1988; ``data/chemical-exergy.yaml``).

A given value that differs from it by more than the plant's tolerance (``tolerances.
lca_exergy_relative``, default 10 %: the dead state and the table may differ by a few percent)
is reported; an enthalpy written for an exergy, which the rule was made for, differs by a factor
of two or more.
"""

from __future__ import annotations

from typing import Any

from chemeascode.foundation.findings import Finding
from chemeascode.foundation.workspace import LIST_FILES, Workspace
from chemeascode.foundation.yamlsource import _compose, _yaml_line

WATER_CAS = "7732-18-5"
#: mole fraction of water above which a stream is taken as pure water.
PURE_WATER = 0.999


def _calculated(process: Any, stream: Any, case: str) -> float | None:
    """kJ/kg from the stream's current calculated exergy and molar mass."""
    from chemeascode.domains.process.props import stale

    state = stream.state.get(case)
    if state is None:
        return None
    exergy, molar_mass = state.calculated.get("exergy"), state.calculated.get("molar_mass")
    if exergy is None or molar_mass is None or molar_mass.value <= 0:
        return None
    if exergy.unit not in (None, "kJ/kmol") or molar_mass.unit not in (None, "kg/kmol"):
        return None
    if {"exergy", "molar_mass"} & set(stale(process, stream, case)):
        return None
    return exergy.value / molar_mass.value


def _water(process: Any, stream: Any, case: str) -> float | None:
    """kJ/kg of a pure water or steam stream by IAPWS-95, None without chemicals."""
    from chemeascode.domains.process import exergy
    from chemeascode.domains.process.phase_screen import mixture
    from chemeascode.integrations import water

    state = mixture(process, stream, case)
    if state is None or state.fractions.get("H2O", 0.0) < PURE_WATER or not water.installed():
        return None
    t0, p0 = exergy.dead_state()
    try:
        here, dead = water.state(state.temperature, state.pressure), water.state(t0, p0)
    except water.WaterError:
        return None
    if here.entropy is None or dead.entropy is None:
        return None
    chemical = exergy.standard(WATER_CAS, "liquid")
    if chemical is None:
        return None
    molar_mass = 18.015268  # kg/kmol, IAPWS
    physical = (here.enthalpy - dead.enthalpy) - t0 * (here.entropy - dead.entropy)
    return physical + chemical / molar_mass


def stream_exergy(process: Any, product: str, case: str) -> tuple[float, str] | None:
    """kJ/kg of the material stream that enters flowsheet product *product*, and how it was
    found; None with no one stream or no value."""
    streams = [
        s
        for s in process.flowsheet.streams
        if s.kind != "energy" and s.to.split(".", 1)[0] == product
    ]
    if len(streams) != 1:
        return None
    stream = streams[0]
    value = _calculated(process, stream, case)
    if value is not None:
        return value, f"stream {stream.id}'s calculated exergy"
    value = _water(process, stream, case)
    if value is not None:
        return value, f"stream {stream.id} by IAPWS-95 (dead state 298.15 K, 101.325 kPa)"
    return None


def lca_exergy_findings(workspace: Workspace, study: Any, process: Any) -> list[Finding]:
    from chemeascode.foundation.acceptance import tolerances

    allocation = getattr(study, "allocation", None)
    properties = getattr(allocation, "properties", None) or {}
    if process is None or not properties:
        return []
    products = {p.id for p in process.flowsheet.products}
    cases = [c.id for c in process.flowsheet.cases]
    case = getattr(study, "case", None) or (cases[0] if cases else None)
    if case not in cases:
        return []
    tol = tolerances(workspace).lca_exergy_relative
    name = LIST_FILES["lca"]
    document = None
    findings: list[Finding] = []
    for product, given in properties.items():
        value = getattr(given, "exergy", None)
        if value is None or product not in products:
            continue
        found = stream_exergy(process, product, case)
        if found is None:
            continue
        expected, how = found
        if expected <= 0 or abs(value - expected) <= tol * expected:
            continue
        if document is None:
            document = _compose(workspace.root / name)
        findings.append(
            Finding(
                name,
                "warning",
                "cheme.lca-exergy-mismatch",
                f"allocation exergy of {product} {value:g} kJ/kg differs from {how}: "
                f"{expected:.0f} kJ/kg ({value / expected:.2f} times)",
                line=_yaml_line(document, ["allocation", "properties", product, "exergy"]),
                ids=[product],
                hint="exergy is (h - h0) - T0 (s - s0) plus the chemical exergy, not the "
                "enthalpy: correct the value or its dead state, or raise tolerances."
                "lca_exergy_relative in checks/checks.yaml with the reason",
                key=f"{product}/exergy",
            )
        )
    return findings
