# 0099. Relief devices in the P&ID authoring API: the DEXPI safety-valve and breather-valve classes

- **Status:** Accepted
- **Date:** 2026-12-10

## Context

`cheme fragment valve --class` and the authoring API's `valve()` offered general valves, check
valves, fittings and the rupture disc, but no safety valve and no vacuum relief. A plant drew its
relief valves as `CheckValve`. Since ADR 0095 the special-item list is exchanged in the shared
format (`pac/special-item-list/0.1`), where `type` is the DEXPI class. A relief-case list or a
HAZOP safeguard lookup that reads the shared list then saw check valves and no relief valves (the
process library's lactic-acid-1 design review of 2026-12-10, finding 1).

pyDEXPI's classes are the names to use. Its `SafetyValveOrFitting` has four relief subclasses:
`SpringLoadedGlobeSafetyValve`, `SpringLoadedAngleGlobeSafetyValve`, `BreatherValve` (pressure
and vacuum relief) and `RuptureDisc`. The fifth, `FlameArrestor`, relieves nothing. DEXPI gives
a `SafetyValveOrFitting` a `PositionNumber` but no `PipingComponentNumber`, so the fragment's
`--tag`, which wrote `PipingComponentNumber`, wrote a value pyDEXPI drops for the rupture disc
and the flame arrestor (`cheme fmt` refuses such a sheet).

The symbols: the library (ADR 0022) has ISO 10628-2's straight-through spring-loaded safety valve
(X2124, `SAFETY_VALVE_SPRING_LOADED_SHAPE`) and the angle one (X2125). The DEXPI reference
catalogue has the angle one too (`Shape9`, `ANGLE_SAFETY_VALVE_SPRING_LOADED_SHAPE`), and its
example draws a `SpringLoadedGlobeSafetyValve` with it. The library has no breather-valve symbol,
and its source catalogue is not in this repository.

## Decision

1. `fragment valve --class` and `valve()` take `SpringLoadedGlobeSafetyValve`,
   `SpringLoadedAngleGlobeSafetyValve` and `BreatherValve`, besides `RuptureDisc`. No other
   relief class is named: a name pyDEXPI does not have is refused, as before.
2. Each class draws the symbol its name describes, not the one the reference example happens to
   use:
   - `SpringLoadedGlobeSafetyValve`: ISO X2124 (straight through, spring above). Its ends are
     not on the symbol's centre line, so the fragment places the symbol such that `--at` lies on
     the pipe between its ends (`INLINE_PORTS`); the nodes stay on the pipe.
   - `SpringLoadedAngleGlobeSafetyValve`: the reference's `Shape9` (X2125), in every sheet.
     `--at` is the corner where the inlet and outlet axes meet; at `--rotation 0` the inlet
     comes from below and the outlet leaves to the right. An angle valve turns the flow, so a
     route of `line()` (straight legs) refuses it; it is drawn with `fragment valve`.
   - `BreatherValve`: `BREATHER_VALVE_SHAPE`, drawn by cheme-as-code (a valve body with a
     weighted pallet above for pressure and one below for vacuum). It carries its name as its
     registration number: no ISO number is invented (ADR 0022). It is added to a sheet's
     catalogue on first use.
3. `--tag` (and `valve(tag=)`) writes `PositionNumber` on a `SafetyValveOrFitting`, and
   `PipingComponentNumber` on every other inline item. The readers already take
   `PositionNumber` as a component's tag (`sheet_query.component_tag`). A label of such an
   item is a `SafetyValveOrFittingLabel`.
4. The equipment-leak estimate counts a breather valve as a relief valve, as it counts the
   classes that name safety or relief.

## Consequences

- Positive: a plant draws a relief device with its DEXPI class, and the special-item list, its
  shared form (`type`), the cross-checks (`piping-item-*`, which match a class or its DEXPI
  superclass, e.g. `SafetyValveOrFitting`), the relief rule (`cheme.relief-set-pressure`, by
  the item's line, whatever its class), the HAZOP tag lookups and the YAML notation keep it.
- Positive: a rupture disc or flame arrestor drawn with `--tag` now loads without a dropped
  value.
- Negative: a sheet that draws a `SpringLoadedGlobeSafetyValve` with the reference's angle shape
  (as the DEXPI example does) keeps it; validate does not compare a class with its symbol.
- Limitation: the layout model tells relief devices by class (`pid_network.inline_kind`, the
  open ends of the router, the zone release points). It knows the safety valves and, in part,
  the rupture disc, but treats a `BreatherValve` as an ordinary valve. Those modules are the
  layout generator's fingerprint: changing them marks every plant's layout model
  `cheme.layout-model-version`, so the breather valve waits for the next change of the generator.
- Limitation: a fragment valve has one DN for both nodes; a relief valve's larger outlet is set
  on its outlet node by hand (`cheme set`).
- Limitation: the angle safety valve is drawn in four orientations (`--rotation`); its mirror
  image (outlet to the left with the inlet from below) needs `IsMirrored` by hand.

## Evidence

- `src/chemeascode/domains/piping/authoring/fragment.py` (`VALVE_SHAPES`, `INLINE_PORTS`,
  `inline_ports`, `turns_flow`, `tag_attribute`), `authoring/sheet.py` (`valve`),
  `authoring/shapes.py` (`BREATHER_VALVE_SHAPE`),
  `src/chemeascode/domains/assessment/lca/emissions.py`
- `tests/test_relief_devices.py`, `tests/test_symbols.py`
