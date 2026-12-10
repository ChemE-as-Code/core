"""GMP facility utilities: the energy of the clean-room air handling, of water for injections
(WFI) and of clean steam, per year and per batch, as an LCA overhead.

:func:`facility_utilities_report` reads the HVAC rooms and units of the layout model
(``layout/plant-model.yaml``, built by ``cheme layout build`` from ``layout/hvac.yaml``: room
volumes, the air of each room and unit, grades, and the units' outdoor air fraction, specific
fan power and heat recovery) as a file, like the material take-off, and
``lca/facility-utilities.yaml`` (:class:`~.schemas.FacilityUtilities`: climate, setpoints, hours,
batches, WFI and clean steam drawn). Constants and defaults come from the package table
``data/gmp-utilities.yaml``; each default it applies is listed as assumed with its basis.

**Fans.** Each unit's supply and extract fans: ``P = SFP x (supply + extract)`` with the
specific fan power per fan (``sfp_w_per_m3s``, or the upper limit of the unit's EN 16798-3
``sfp_category``, else ASSUMED category 4), times the hours of operation.

**Thermal loads.** Only the outdoor air is treated: ``outdoor_air_fraction`` (default 1,
once-through) of the supply. Heating ``1.23 kJ/(m3 K) x V x heating degree-hours x (1 - heat
recovery)``, sensible cooling likewise, latent cooling and humidification ``3.01 kJ/(m3 g/kg) x
V x humidity-hours`` (ASHRAE Fundamentals 2021, ch. 18). Degree-hours come from the climate
file (hourly dry bulb and humidity ratio against ``heat_to_c``, ``cool_to_c`` and the humidity
limits, scaled to the hours of operation) or are given. Room internal gains, reheat after
dehumidification and the recirculated air's conditioning are not counted.

**Water.** WFI by multiple-effect distillation (heat), vapour compression or membranes
(electricity), and clean steam (heat), per m3 or kg from first-principles estimates (ASSUMED)
on IAPWS-95 enthalpies.

A value outside the validity range of the table is refused (``cheme.facility-out-of-range``,
error) and that unit or entry is left out; nothing is extrapolated. The totals by carrier
(electricity, heat, cooling) are written as ``consumables:`` of ``lca/lca.yaml`` by
:meth:`FacilityReport.lca_consumables`, per year or per batch, with ``missing:`` until the plant
maps each carrier to its background. This module reads files only and imports no other domain.
"""

from __future__ import annotations

import csv
import io
import json
from bisect import bisect_left
from dataclasses import asdict, dataclass, field
from functools import cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import ValidationError

from chemeascode.domains.assessment.schemas import (
    CleanSteamDemand,
    FacilityUtilities,
    WfiDemand,
)
from chemeascode.foundation.findings import Finding
from chemeascode.foundation.provenance import SourceRevision, source_revision
from chemeascode.foundation.workspace import LAYOUT_MODEL_FILE

#: The plant's input file.
FACILITY_FILE = "lca/facility-utilities.yaml"
DATA = Path(__file__).parent / "data" / "gmp-utilities.yaml"
Carrier = Literal["electricity", "heat", "cooling"]
CARRIERS: tuple[Carrier, ...] = ("electricity", "heat", "cooling")


class OutOfRange(ValueError):
    """A value outside the validity range of the package table: the calculation is refused."""


@cache
def utilities_table() -> dict[str, Any]:
    """The package table ``data/gmp-utilities.yaml``."""
    return yaml.safe_load(DATA.read_text(encoding="utf-8"))


def _within(name: str, value: float, bounds: list[float]) -> float:
    low, high = bounds
    if not low - 1e-9 <= value <= high + 1e-9:
        raise OutOfRange(f"{name} {value:g} is outside the validity range {low:g} .. {high:g}")
    return value


def _interpolate(x: float, xs: list[float], ys: list[float]) -> float:
    """Linear interpolation in a table (*x* within *xs*)."""
    i = min(max(bisect_left(xs, x), 1), len(xs) - 1)
    x0, x1, y0, y1 = xs[i - 1], xs[i], ys[i - 1], ys[i]
    return y0 + (y1 - y0) * (x - x0) / (x1 - x0)


# -- the climate ---------------------------------------------------------------------------


@dataclass
class DegreeHours:
    """The outdoor air's departure from the setpoints over the hours of operation."""

    heating_kh: float
    cooling_kh: float
    humidification_g_kg_h: float = 0.0
    dehumidification_g_kg_h: float = 0.0
    source: str = ""


def degree_hours(
    rows: list[tuple[float, float | None]],
    *,
    heat_to_c: float,
    cool_to_c: float,
    humidity_min_g_kg: float | None = None,
    humidity_max_g_kg: float | None = None,
    hours_per_year: float = 8760.0,
    source: str = "",
) -> DegreeHours:
    """Degree-hours and humidity-hours of hourly *rows* (dry bulb C, humidity ratio g/kg or
    None), scaled from the rows' hours to *hours_per_year* (operation spread evenly, ASSUMED).
    Raises :class:`OutOfRange` for a value outside the table's validity."""
    if not rows:
        raise OutOfRange("the climate file has no rows")
    validity = utilities_table()["air"]["validity"]
    _within("heat_to_c", heat_to_c, validity["heat_to_c"])
    _within("cool_to_c", cool_to_c, validity["cool_to_c"])
    _within("hours_per_year", hours_per_year, validity["hours_per_year"])
    heat = cool = hum = dehum = 0.0
    for k, (t, x) in enumerate(rows, start=1):
        _within(f"row {k}: outdoor temperature", t, validity["outdoor_c"])
        heat += max(0.0, heat_to_c - t)
        cool += max(0.0, t - cool_to_c)
        if x is not None:
            _within(f"row {k}: humidity ratio", x, validity["humidity_g_kg"])
            if humidity_min_g_kg is not None:
                hum += max(0.0, humidity_min_g_kg - x)
            if humidity_max_g_kg is not None:
                dehum += max(0.0, x - humidity_max_g_kg)
        elif humidity_min_g_kg is not None or humidity_max_g_kg is not None:
            raise OutOfRange(f"row {k}: humidity limits are set but the row has no x_g_kg")
    scale = hours_per_year / len(rows)
    return DegreeHours(heat * scale, cool * scale, hum * scale, dehum * scale, source)


def read_climate(path: Path) -> list[tuple[float, float | None]]:
    """The rows of a climate CSV: column ``t_c`` and optionally ``x_g_kg``."""
    reader = csv.DictReader(io.StringIO(path.read_text(encoding="utf-8")))
    if reader.fieldnames is None or "t_c" not in reader.fieldnames:
        raise OutOfRange(f"{path.name}: needs a header with column t_c (and optionally x_g_kg)")
    rows = []
    for k, row in enumerate(reader, start=2):
        try:
            x = row.get("x_g_kg")
            rows.append((float(row["t_c"]), float(x) if x not in (None, "") else None))
        except (TypeError, ValueError) as failure:
            raise OutOfRange(f"{path.name} line {k}: not a number ({failure})") from failure
    return rows


# -- the air handling units ----------------------------------------------------------------


@dataclass
class UnitEnergy:
    """The year of one air handling unit: its air, fans and thermal loads, kWh/a."""

    unit: str
    supply_m3h: float
    extract_m3h: float
    outdoor_air_m3h: float
    outdoor_air_fraction: float
    sfp_w_per_m3s: float
    heat_recovery: float
    hours: float
    fan_kw: float
    fan_kwh: float
    heating_kwh: float = 0.0
    cooling_kwh: float = 0.0
    humidification_kwh: float = 0.0
    humidification_water_kg: float = 0.0
    dehumidification_kwh: float = 0.0
    assumed: list[str] = field(default_factory=list)


def unit_energy(unit: dict[str, Any], hours: float, climate: DegreeHours | None) -> UnitEnergy:
    """Fans and thermal loads of a model unit (``hvac_units`` entry) over *hours* a year.
    Raises :class:`OutOfRange` for a value outside the table's validity."""
    table = utilities_table()
    fans = table["fans"]
    air = table["air"]
    _within("hours_per_year", hours, air["validity"]["hours_per_year"])
    assumed: list[str] = []
    if unit.get("sfp_w_per_m3s") is not None:
        sfp = _within("sfp_w_per_m3s", unit["sfp_w_per_m3s"], fans["validity"]["sfp_w_per_m3s"])
    elif unit.get("sfp_category") is not None:
        sfp = fans["sfp_categories"][unit["sfp_category"]]
    else:
        sfp = fans["sfp_categories"][fans["default_category"]]
        assumed.append(fans["default_basis"])
    fraction = unit.get("outdoor_air_fraction")
    if fraction is None:
        fraction = 1.0
        assumed.append("outdoor_air_fraction 1: once-through, as the ducts are sized (ASSUMED)")
    recovery = unit.get("heat_recovery") or 0.0
    supply, extract = float(unit["supply_m3h"]), float(unit["extract_m3h"])
    fan_kw = sfp * (supply + extract) / 3600 / 1000
    result = UnitEnergy(
        unit=unit["id"],
        supply_m3h=supply,
        extract_m3h=extract,
        outdoor_air_m3h=supply * fraction,
        outdoor_air_fraction=fraction,
        sfp_w_per_m3s=sfp,
        heat_recovery=recovery,
        hours=hours,
        fan_kw=fan_kw,
        fan_kwh=fan_kw * hours,
        assumed=assumed,
    )
    if climate is not None:
        v = result.outdoor_air_m3h / 3600  # m3/s
        sensible = air["sensible_kj_per_m3_k"] * v * (1 - recovery)  # kW per K
        latent = air["latent_kj_per_m3_per_g_kg"] * v  # kW per g/kg
        result.heating_kwh = sensible * climate.heating_kh
        result.cooling_kwh = sensible * climate.cooling_kh
        result.humidification_kwh = latent * climate.humidification_g_kg_h
        result.dehumidification_kwh = latent * climate.dehumidification_g_kg_h
        kg_air_per_h = result.outdoor_air_m3h * air["density_kg_m3"]
        result.humidification_water_kg = kg_air_per_h * climate.humidification_g_kg_h / 1000
    return result


# -- water for injections and clean steam --------------------------------------------------


@dataclass
class WaterEnergy:
    """The energy of one WFI or clean steam demand: per unit made and per year."""

    id: str
    kind: Literal["wfi", "clean_steam"]
    route: str
    unit: Literal["m3", "kg"]
    per_year: float
    electricity_kwh_per_unit: float
    heat_kwh_per_unit: float
    steam_kg_per_unit: float
    parameters: dict[str, float]
    method: str
    assumed: list[str] = field(default_factory=list)

    @property
    def electricity_kwh(self) -> float:
        return self.electricity_kwh_per_unit * self.per_year

    @property
    def heat_kwh(self) -> float:
        return self.heat_kwh_per_unit * self.per_year


def _parameters(
    given: dict[str, float | None], defaults: dict[str, Any]
) -> tuple[dict[str, float], list[str]]:
    """Each parameter given or its default, checked against its validity range."""
    values: dict[str, float] = {}
    assumed = []
    for name, spec in defaults.items():
        if not isinstance(spec, dict):
            continue  # the method text
        value = given.get(name)
        if value is None:
            value = spec["default"]
            assumed.append(spec["basis"])
        values[name] = _within(name, float(value), spec["validity"])
    return values, assumed


def _feed_enthalpy(feed_c: float) -> float:
    water = utilities_table()["water"]
    _within("feed_c", feed_c, water["validity"]["feed_c"])
    return _interpolate(feed_c, water["feed_c"], water["feed_h_kj_kg"])


def _steam(bar_g: float) -> tuple[float, float]:
    """Enthalpy of the saturated vapour and latent heat at *bar_g*, kJ/kg."""
    water = utilities_table()["water"]
    _within("steam pressure, bar(g)", bar_g, water["validity"]["steam_bar_g"])
    return (
        _interpolate(bar_g, water["steam_bar_g"], water["steam_h_vapour_kj_kg"]),
        _interpolate(bar_g, water["steam_bar_g"], water["steam_h_latent_kj_kg"]),
    )


def wfi_intensity(route: str, **given: float | None) -> dict[str, Any]:
    """Electricity, heat (kWh) and heating steam (kg) per m3 of WFI by *route* (``med``,
    ``vapour_compression``, ``membrane``), with the parameters used and the defaults assumed.
    Raises :class:`OutOfRange` outside the table's validity, ValueError for another route."""
    table = utilities_table()
    spec = table["wfi"].get(route)
    if spec is None:
        raise ValueError(f"WFI route {route!r}: med, vapour_compression or membrane")
    values, assumed = _parameters(given, spec)
    feed_c = given.get("feed_c")
    if feed_c is None:
        feed_c = table["clean_steam"]["feed_c"]["default"]
        assumed.append(table["clean_steam"]["feed_c"]["basis"])
    values["feed_c"] = feed_c
    h_feed = _feed_enthalpy(feed_c)
    latent_100 = table["water"]["latent_100c_kj_kg"]
    electricity = heat = steam = 0.0
    if route == "med":
        h_vapour_100 = table["water"]["vapour_100c_kj_kg"]
        _, latent_steam = _steam(values["steam_bar_g"])
        steam_per_kg = (h_vapour_100 - h_feed) / (values["effects"] * latent_steam)
        steam = steam_per_kg * 1000
        heat = steam * latent_steam / 3600
    elif route == "vapour_compression":
        work = latent_100 * values["lift_k"] / 373.15 / values["compressor_efficiency"]
        electricity = work * 1000 / 3600
    else:
        pump = values["pressure_bar"] * 1e5 / (values["pump_efficiency"] * values["recovery"])
        electricity = pump / 3.6e6 + values["ancillary_kwh_per_m3"]
    return {
        "electricity_kwh_per_m3": electricity,
        "heat_kwh_per_m3": heat,
        "steam_kg_per_m3": steam,
        "parameters": values,
        "assumed": assumed,
        "method": " ".join(spec["method"].split()),
    }


def clean_steam_intensity(**given: float | None) -> dict[str, Any]:
    """Heat (kWh) per kg of clean steam, with the parameters used and the defaults assumed.
    Raises :class:`OutOfRange` outside the table's validity."""
    spec = utilities_table()["clean_steam"]
    values, assumed = _parameters(given, spec)
    h_vapour, _ = _steam(values["pressure_bar_g"])
    heat = (h_vapour - _feed_enthalpy(values["feed_c"])) / values["efficiency"] / 3600
    return {
        "heat_kwh_per_kg": heat,
        "parameters": values,
        "assumed": assumed,
        "method": " ".join(spec["method"].split()),
    }


def _water(demand: WfiDemand | CleanSteamDemand, batches: float | None) -> WaterEnergy:
    if isinstance(demand, WfiDemand):
        result = wfi_intensity(
            demand.route,
            **{
                k: getattr(demand, k)
                for k in (
                    "feed_c",
                    "effects",
                    "steam_bar_g",
                    "lift_k",
                    "compressor_efficiency",
                    "pressure_bar",
                    "pump_efficiency",
                    "recovery",
                    "ancillary_kwh_per_m3",
                )
            },
        )
        per_year = demand.m3_per_year
        if per_year is None:
            per_year = (demand.m3_per_batch or 0.0) * (batches or 0.0)
        return WaterEnergy(
            demand.id,
            "wfi",
            demand.route,
            "m3",
            per_year,
            result["electricity_kwh_per_m3"],
            result["heat_kwh_per_m3"],
            result["steam_kg_per_m3"],
            result["parameters"],
            result["method"],
            result["assumed"],
        )
    result = clean_steam_intensity(
        pressure_bar_g=demand.pressure_bar_g, feed_c=demand.feed_c, efficiency=demand.efficiency
    )
    per_year = demand.kg_per_year
    if per_year is None:
        per_year = (demand.kg_per_batch or 0.0) * (batches or 0.0)
    return WaterEnergy(
        demand.id,
        "clean_steam",
        "generator",
        "kg",
        per_year,
        0.0,
        result["heat_kwh_per_kg"],
        0.0,
        result["parameters"],
        result["method"],
        result["assumed"],
    )


# -- the report ----------------------------------------------------------------------------


@dataclass
class FacilityReport:
    """The facility utilities of a plant: rooms, units, water and the totals by carrier."""

    root: Path
    loaded: bool
    hours_per_year: float
    batches_per_year: float | None
    cooling_cop: float | None
    rooms: list[dict[str, Any]]
    units: list[UnitEnergy]
    water: list[WaterEnergy]
    climate_source: str
    findings: list[Finding]
    source: SourceRevision | None = None

    def totals(self) -> dict[str, float]:
        """kWh per year by carrier: electricity, heat (delivered) and cooling (delivered;
        electricity instead when the chillers' COP is given)."""
        electricity = sum(u.fan_kwh for u in self.units)
        electricity += sum(w.electricity_kwh for w in self.water)
        heat = sum(u.heating_kwh + u.humidification_kwh for u in self.units)
        heat += sum(w.heat_kwh for w in self.water)
        cooling = sum(u.cooling_kwh + u.dehumidification_kwh for u in self.units)
        if self.cooling_cop:
            electricity += cooling / self.cooling_cop
            cooling = 0.0
        return {"electricity": electricity, "heat": heat, "cooling": cooling}

    def per_batch(self) -> dict[str, float] | None:
        if not self.batches_per_year:
            return None
        return {k: v / self.batches_per_year for k, v in self.totals().items()}

    def lca_consumables(self, basis: Literal["year", "batch"] = "year") -> list[dict[str, Any]]:
        """The totals as ``consumables:`` entries of ``lca/lca.yaml`` (one per carrier with
        energy), each validated by the LCA schema, with ``missing:`` until the plant maps it to
        its background (factor, activity or dataset). Raises ValueError for a per-batch basis
        without ``batches_per_year``."""
        from chemeascode.domains.assessment.lca.schemas import Consumable

        if basis == "batch" and not self.batches_per_year:
            raise ValueError("a per-batch basis needs batches_per_year in " + FACILITY_FILE)
        what = {
            "electricity": "fans of the air handling units, WFI stills and membranes"
            + (", chillers" if self.cooling_cop else ""),
            "heat": "heating and humidification of the outdoor air, WFI distillation, clean steam",
            "cooling": "sensible and latent cooling of the outdoor air (delivered cooling)",
        }
        entries = []
        for carrier, kwh in self.totals().items():
            if kwh <= 0:
                continue
            amount = kwh if basis == "year" else kwh / (self.batches_per_year or 1.0)
            entry = {
                "id": f"facility-{carrier}",
                "title": f"GMP facility utilities: {carrier} ({what[carrier]})",
                "unit": "kWh",
                ("per_year" if basis == "year" else "per_batch"): round(amount, 3),
                "missing": f"map to the plant's {carrier} background (factor, activity or "
                "dataset) and remove this line",
                "source": f"cheme assess facility-utilities from {LAYOUT_MODEL_FILE} and "
                f"{FACILITY_FILE} (climate: {self.climate_source or 'none'})",
            }
            Consumable.model_validate(entry)
            entries.append(entry)
        return entries

    def payload(self) -> dict[str, Any]:
        return {
            "hours_per_year": self.hours_per_year,
            "batches_per_year": self.batches_per_year,
            "cooling_cop": self.cooling_cop,
            "climate": self.climate_source,
            "rooms": self.rooms,
            "units": [asdict(u) for u in self.units],
            "water": [
                asdict(w) | {"electricity_kwh": w.electricity_kwh, "heat_kwh": w.heat_kwh}
                for w in self.water
            ],
            "totals_kwh_per_year": self.totals(),
            "totals_kwh_per_batch": self.per_batch(),
            "findings": [asdict(f) for f in self.findings],
            "source": self.source.as_dict() if self.source else None,
        }

    def to_json(self) -> str:
        return json.dumps(self.payload(), indent=2)

    def markdown(self) -> str:
        """Rooms, units, water and totals as Markdown tables."""
        out = ["# GMP facility utilities", ""]
        if self.rooms:
            out += [
                "| Room | Unit | Grade | ISO | Volume m3 | Air changes /h | Supply m3/h |",
                "|---|---|---|---|---:|---:|---:|",
            ]
            for r in self.rooms:
                changes = f"{r['air_changes_per_h']:g}"
                if r.get("air_changes_source") == "assumed":
                    changes += " (ASSUMED)"
                out.append(
                    f"| {r['id']} | {r['unit']} | {r.get('grade') or ''} | "
                    f"{r.get('iso_class') or ''} | {r['volume_m3']:g} | {changes} | "
                    f"{r['supply_m3h']:g} |"
                )
            out.append("")
        if self.units:
            out += [
                "| Unit | Outdoor air m3/h | SFP W/(m3/s) | Fans kWh/a | Heating kWh/a | "
                "Cooling kWh/a | Humidification kWh/a | Dehumidification kWh/a |",
                "|---|---:|---:|---:|---:|---:|---:|---:|",
            ]
            for u in self.units:
                out.append(
                    f"| {u.unit} | {u.outdoor_air_m3h:.0f} | {u.sfp_w_per_m3s:g} | "
                    f"{u.fan_kwh:.0f} | {u.heating_kwh:.0f} | {u.cooling_kwh:.0f} | "
                    f"{u.humidification_kwh:.0f} | {u.dehumidification_kwh:.0f} |"
                )
            out.append("")
        if self.water:
            out += [
                "| Demand | Route | Per year | kWh el per unit | kWh heat per unit |",
                "|---|---|---:|---:|---:|",
            ]
            for w in self.water:
                out.append(
                    f"| {w.id} | {w.route} | {w.per_year:g} {w.unit} | "
                    f"{w.electricity_kwh_per_unit:.3g} | {w.heat_kwh_per_unit:.3g} |"
                )
            out.append("")
        per_batch = self.per_batch()
        out += ["| Carrier | kWh/a |" + (" kWh/batch |" if per_batch else ""), "|---|---:|"]
        if per_batch:
            out[-1] += "---:|"
        for carrier, kwh in self.totals().items():
            row = f"| {carrier} | {kwh:.0f} |"
            if per_batch:
                row += f" {per_batch[carrier]:.1f} |"
            out.append(row)
        assumed = sorted({a for x in (*self.units, *self.water) for a in x.assumed})
        if assumed:
            out += ["", "Assumed:", ""] + [f"- {a}" for a in assumed]
        return "\n".join(out) + "\n"


def _line(text: str, loc: tuple[Any, ...]) -> int | None:
    """The line of the deepest YAML node on the path *loc* of *text*."""
    try:
        node = yaml.compose(text)
    except yaml.YAMLError:
        return None
    line = None
    for step in loc:
        if isinstance(node, yaml.MappingNode):
            match = next((v for k, v in node.value if k.value == step), None)
        elif isinstance(node, yaml.SequenceNode) and isinstance(step, int):
            match = node.value[step] if step < len(node.value) else None
        else:
            match = None
        if match is None:
            break
        node = match
        line = node.start_mark.line + 1
    return line


#: The HVAC input of the layout, where the air handling units are declared.
HVAC_FILE = "layout/hvac.yaml"
#: The batch recipe, whose batches per year the facility's should agree with.
RECIPE_FILE = "process/recipe.yaml"


def _hvac_unit_line(root: Path, unit: str) -> int | None:
    """The line of air handling unit *unit* in layout/hvac.yaml's ``units:``, or None."""
    from chemeascode.foundation.yamlsource import _compose, _yaml_line

    document = _compose(root / HVAC_FILE)
    if document is None:
        return None
    try:
        units = (yaml.safe_load((root / HVAC_FILE).read_text(encoding="utf-8")) or {})["units"]
        k = next(k for k, u in enumerate(units) if isinstance(u, dict) and u.get("id") == unit)
    except (KeyError, TypeError, StopIteration, yaml.YAMLError):
        return None
    return _yaml_line(document, ("units", k))


def _recipe_batches(root: Path, batches: float, text: str) -> list[Finding]:
    """A warning when process/recipe.yaml's batches per year differ from the facility's
    *batches* by more than 1 %: the per-batch figures would not match the recipe's."""
    from chemeascode.domains.process.recipe import recipe_report

    result = recipe_report(root)  # a recipe that does not evaluate: its own command says why
    recipe = result.batches_per_year if result is not None else None
    if not recipe or abs(batches - recipe) <= 0.01 * recipe:
        return []
    return [
        Finding(
            FACILITY_FILE,
            "warning",
            "cheme.facility-input",
            f"batches_per_year {batches:g} differs from the {recipe:.4g} batches per year of "
            f"{RECIPE_FILE} by more than 1 %",
            line=_line(text, ("batches_per_year",)),
            ids=["batches_per_year"],
            hint="give the recipe's batches per year (cheme process recipe), or say why the "
            "facility's differ",
        )
    ]


def facility_utilities_report(root: Path) -> FacilityReport:
    """The facility utilities of the plant repository at *root* (see the module text)."""
    root = Path(root)
    findings: list[Finding] = []
    config_path = root / FACILITY_FILE
    inputs = [FACILITY_FILE, LAYOUT_MODEL_FILE]
    report = FacilityReport(root, False, 8760.0, None, None, [], [], [], "", findings)
    if not config_path.is_file():
        findings.append(
            Finding(
                FACILITY_FILE,
                "error",
                "cheme.facility-input",
                f"{FACILITY_FILE} is missing",
                hint="declare the climate, hours, batches, WFI and clean steam (skill "
                "gmp-facility-utilities)",
            )
        )
        report.source = source_revision(root, inputs)
        return report
    text = config_path.read_text(encoding="utf-8")
    try:
        config = FacilityUtilities.model_validate(yaml.safe_load(text) or {})
    except yaml.YAMLError as failure:
        findings.append(
            Finding(FACILITY_FILE, "error", "cheme.facility-input", f"not YAML: {failure}")
        )
        report.source = source_revision(root, inputs)
        return report
    except ValidationError as failure:
        for error in failure.errors():
            findings.append(
                Finding(
                    FACILITY_FILE,
                    "error",
                    "cheme.facility-input",
                    f"{'.'.join(str(p) for p in error['loc'])}: {error['msg']}",
                    line=_line(text, error["loc"]),
                    hint="see cheme schema facility-utilities",
                )
            )
        report.source = source_revision(root, inputs)
        return report
    report.loaded = True
    report.batches_per_year = config.batches_per_year
    report.cooling_cop = config.cooling_cop
    if config.batches_per_year and (root / RECIPE_FILE).is_file():
        inputs.append(RECIPE_FILE)
        findings += _recipe_batches(root, config.batches_per_year, text)

    def refuse(
        message: str,
        loc: tuple[Any, ...],
        ids: list[str],
        file: str = FACILITY_FILE,
        line: int | None = None,
    ):
        findings.append(
            Finding(
                file,
                "error",
                "cheme.facility-out-of-range",
                f"{message}: refused, not counted",
                line=_line(text, loc) if file == FACILITY_FILE else line,
                ids=ids,
                hint="give a value within the range of data/gmp-utilities.yaml (cheme-as-code), "
                "or count this utility outside the tool with its own source",
                key="+".join(ids) or message[:40],
            )
        )

    fans = utilities_table()["fans"]
    hours = config.hours_per_year
    if hours is None:
        hours = float(fans["default_hours_per_year"])
    report.hours_per_year = hours
    if config.cooling_cop is not None:
        try:
            _within(
                "cooling_cop", config.cooling_cop, utilities_table()["cooling"]["validity"]["cop"]
            )
        except OutOfRange as failure:
            refuse(str(failure), ("cooling_cop",), [])
            report.cooling_cop = None

    climate: DegreeHours | None = None
    if config.climate is not None:
        c = config.climate
        try:
            if c.file is not None:
                path = root / c.file
                inputs.append(c.file)
                if not path.is_file():
                    raise OutOfRange(f"climate file {c.file} is missing")
                climate = degree_hours(
                    read_climate(path),
                    heat_to_c=config.heat_to_c,
                    cool_to_c=config.cool_to_c,
                    humidity_min_g_kg=config.humidity_min_g_kg,
                    humidity_max_g_kg=config.humidity_max_g_kg,
                    hours_per_year=hours,
                    source=c.source,
                )
            else:
                validity = utilities_table()["air"]["validity"]
                _within("heat_to_c", config.heat_to_c, validity["heat_to_c"])
                _within("cool_to_c", config.cool_to_c, validity["cool_to_c"])
                climate = DegreeHours(
                    c.heating_degree_hours_kh or 0.0,
                    c.cooling_degree_hours_kh or 0.0,
                    c.humidification_g_kg_h or 0.0,
                    c.dehumidification_g_kg_h or 0.0,
                    c.source,
                )
            report.climate_source = c.source
        except OutOfRange as failure:
            refuse(f"climate: {failure}", ("climate",), [])
    else:
        findings.append(
            Finding(
                FACILITY_FILE,
                "warning",
                "cheme.facility-input",
                "no climate: the heating, cooling and humidification of the outdoor air are "
                "not counted",
                hint="give climate.file (hourly t_c, x_g_kg) or the degree-hours with a source",
            )
        )

    model_path = root / LAYOUT_MODEL_FILE
    model: dict[str, Any] = {}
    if model_path.is_file():
        model = yaml.safe_load(model_path.read_text(encoding="utf-8")) or {}
    units = model.get("hvac_units") or []
    if not units and (config.climate is not None or config.units):
        findings.append(
            Finding(
                LAYOUT_MODEL_FILE,
                "warning",
                "cheme.facility-input",
                "the layout model has no air handling units: no HVAC energy is counted",
                hint="declare the units and rooms (grades) in layout/hvac.yaml and run "
                "cheme layout build",
            )
        )
    known = {u["id"] for u in units}
    for k, name in enumerate(config.units):
        if name not in known:
            findings.append(
                Finding(
                    FACILITY_FILE,
                    "error",
                    "cheme.facility-input",
                    f"unit {name} is not in {LAYOUT_MODEL_FILE}",
                    line=_line(text, ("units", k)),
                    ids=[name],
                    hint="an id of layout/hvac.yaml units:, then cheme layout build",
                )
            )
    chosen = [u for u in units if not config.units or u["id"] in config.units]
    for unit in sorted(chosen, key=lambda u: u["id"]):
        try:
            report.units.append(unit_energy(unit, hours, climate))
        except OutOfRange as failure:
            refuse(
                f"unit {unit['id']}: {failure}",
                (),
                [unit["id"]],
                HVAC_FILE,
                _hvac_unit_line(root, unit["id"]),
            )
    served = {u.unit for u in report.units}
    report.rooms = [
        {
            k: room.get(k)
            for k in (
                "id",
                "unit",
                "grade",
                "iso_class",
                "volume_m3",
                "air_changes_per_h",
                "air_changes_source",
                "supply_m3h",
                "extract_m3h",
            )
        }
        for room in sorted(model.get("hvac_rooms") or [], key=lambda r: r["id"])
        if room["unit"] in served
    ]
    for key, demands in (("wfi", config.wfi), ("clean_steam", config.clean_steam)):
        for k, demand in enumerate(demands):
            try:
                report.water.append(_water(demand, config.batches_per_year))
            except OutOfRange as failure:
                refuse(f"{key} {demand.id}: {failure}", (key, k), [demand.id])
    report.source = source_revision(root, inputs)
    return report
