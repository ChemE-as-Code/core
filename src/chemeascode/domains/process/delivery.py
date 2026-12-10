"""A product's delivery conditions in ``process/design-basis.yaml`` against its phase and its
stream (ADR 0098).

- ``cheme.design-basis-delivery-phase`` (warning): a product delivered as a liquid
  (``delivery.phase: liquid``) whose delivery temperature is above its bubble point at the
  delivery pressure, or one delivered as a vapour below its dew point. The composition is that
  of the stream entering the flowsheet product the entry names (``terminal``); the bubble and
  dew points are the screening estimates of :mod:`chemeascode.domains.process.phase_screen`,
  so the state is judged with a margin of :data:`MARGIN_K` either way.
- ``cheme.design-basis-delivery-mismatch`` (warning): the delivery temperature or pressure
  differs from that stream's in the design case beyond the plant's tolerances (those of the
  datasheet process values, ``tolerances:`` of checks/checks.yaml): the flowsheet does not
  deliver what the design basis asks.

A delivery is read as ``temperature: {value, unit}`` and ``pressure: {value, unit}`` (the shared
formats' spelling) or ``temperature_K`` and ``pressure_kPa_a``.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from chemeascode.foundation.findings import Finding
from chemeascode.foundation.workspace import Workspace
from chemeascode.foundation.yamlsource import _compose, _yaml_line

#: K: the margin of the screening bubble and dew points (phase_screen: about 1 K near the normal
#: boiling point).
MARGIN_K = 2.0
PHASES = {"liquid": "liquid", "vapor": "vapor", "vapour": "vapor", "gas": "vapor"}


def _quantity(delivery: dict[str, Any], name: str) -> tuple[float, list[str]] | None:
    """The delivery's temperature (K) or pressure (kPa(a)), and its key path."""
    from chemeascode.foundation.units import UnitError, convert_units

    flat = {"temperature": ("temperature_K", "K"), "pressure": ("pressure_kPa_a", "kPa(a)")}
    key, unit = flat[name]
    try:
        if isinstance(delivery.get(name), dict):
            entry = delivery[name]
            target = "K" if name == "temperature" else "kPa(a)"
            return (
                convert_units(
                    float(entry["value"]),
                    str(entry.get("unit") or unit),
                    target,
                    ambient_kpa=101.325,
                ),
                [name, "value"],
            )
        if isinstance(delivery.get(key), int | float):
            return float(delivery[key]), [key]
    except (UnitError, ValueError, TypeError, KeyError):
        return None
    return None


def delivery_findings(workspace: Workspace, basis: Any, process: Any) -> list[Finding]:
    from chemeascode.domains.process.phase_screen import mixture, phase
    from chemeascode.foundation.acceptance import tolerances

    path = workspace.list_file("design_basis")
    if basis is None or process is None or path is None:
        return []
    fs = process.flowsheet
    products = {p.id for p in fs.products}
    cases = [c.id for c in fs.cases]
    case = "design" if "design" in cases else (cases[0] if cases else None)
    if case is None:
        return []
    tol = tolerances(workspace)
    document = None
    findings: list[Finding] = []
    for index, entry in enumerate(basis.products):
        delivery, terminal = entry.get("delivery"), str(entry.get("terminal") or "")
        if not isinstance(delivery, dict) or terminal not in products:
            continue
        streams = [
            s for s in fs.streams if s.kind != "energy" and s.to.split(".", 1)[0] == terminal
        ]
        state = mixture(process, streams[0], case) if len(streams) == 1 else None
        temperature = _quantity(delivery, "temperature")
        pressure = _quantity(delivery, "pressure")
        if state is None or temperature is None or pressure is None:
            continue
        where = ["products", index, "delivery"]
        name = f"products[{index}]" + (f" ({entry['name']})" if entry.get("name") else "")
        if document is None:
            document = _compose(path)

        def add(
            rule: str,
            message: str,
            loc: list[str | int],
            hint: str,
            key: str,
            name: str = name,
            document: Any = document,
            terminal: str = terminal,
        ) -> None:
            findings.append(
                Finding(
                    workspace.relative(path),
                    "warning",
                    rule,
                    f"{name}: {message}",
                    line=_yaml_line(document, loc),
                    ids=[terminal],
                    hint=hint,
                    key=f"{terminal}/{key}",
                )
            )

        wanted = PHASES.get(str(delivery.get("phase") or entry.get("phase") or "").lower())
        if wanted is not None:
            shift = -MARGIN_K if wanted == "liquid" else MARGIN_K
            at = replace(state, temperature=temperature[0] + shift, pressure=pressure[0])
            found = phase(process, _Unstated(streams[0]), case, at)
            if found is not None and found != wanted:
                add(
                    "cheme.design-basis-delivery-phase",
                    f"delivered as {wanted} at {temperature[0]:g} K and {pressure[0]:g} kPa(a), "
                    f"where the composition of stream {streams[0].id} is {found} (screening "
                    f"bubble and dew points, {MARGIN_K:g} K margin)",
                    [*where, *temperature[1]],
                    "a liquid is delivered below its bubble point, a vapour above its dew "
                    "point: correct the temperature or the pressure",
                    "phase",
                )
        for value, (kind, stream_value, unit) in (
            (temperature, ("temperature", state.temperature, "K")),
            (pressure, ("pressure", state.pressure, "kPa(a)")),
        ):
            if kind == "temperature":
                off = abs(value[0] - stream_value) > tol.datasheet_process_kelvin
            else:
                off = abs(value[0] - stream_value) > tol.datasheet_process_relative * max(
                    value[0], stream_value
                )
            if off:
                add(
                    "cheme.design-basis-delivery-mismatch",
                    f"delivery {kind} {value[0]:g} {unit}, stream {streams[0].id} (case {case}) "
                    f"{stream_value:.6g} {unit}",
                    [*where, *value[1]],
                    "the flowsheet delivers what the design basis asks: correct one of them",
                    kind,
                )
    return findings


class _Unstated:
    """A stream seen without its stated phase, so that the phase is estimated at the delivery's
    conditions rather than read from the stream's own."""

    def __init__(self, stream: Any) -> None:
        self.id = stream.id
        self.state: dict[str, Any] = {}
