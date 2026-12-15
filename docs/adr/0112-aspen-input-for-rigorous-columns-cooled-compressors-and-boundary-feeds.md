# 0112. Aspen input for rigorous columns, cooled compressors and boundary feeds

- **Status:** Proposed
- **Date:** 2026-12-15
- **Amends:** [0109](0109-generated-aspen-plus-input-files.md) (the blocks the draft writes),
  [0110](0110-cross-checking-a-case-in-a-second-simulator.md) (what a cross-check clears)

## Context

ADR 0109's draft wrote one Aspen block per simple unit and refused the rest. That covered
methanol-1, the pilot of ADR 0110. It did not cover the eight library plants chosen next:
ammonia-1, asu-1, cumene-1, ethylbenzene-1, hda-1, hydrogen-1, nitric-acid-1 and styrene-1.
Between them they have:

- compressors with intercoolers (`stages`, `outlet_temperature`), some with a condensate outlet;
- rigorous `distillation_column`s, with a total, partial or no condenser, without a reboiler,
  with side draws, and one heated by another column's condenser;
- multi-stream exchangers;
- conversion reactors with a vapour and a liquid outlet;
- an isothermal equilibrium reactor;
- aromatic components whose formula Aspen gives to another isomer.

Recording their cross-checks also showed two gaps in the draft's mapping:

- It listed only the components that appear in a feed. `cheme validate` asks for every
  component of `process/materials.yaml`.
- It wrote every feed value, but some feeds are boundary streams from steps the simulator
  leaves out. `cheme process propagate` calculates their values, so the mapping may not write
  them (ADR 0097). For the same reason, `crosscheck --record` cleared those cells in its copy
  and left the second simulator without the feed.

Each block form below was run on Aspen Plus V14 with the batch engine (`aspen x.inp`), and
results were read back over COM before the draft used it.

## Decision

- **A compressor with coolers is one `MCOMPR`.** DWSIM's worker gives every stage the same
  pressure ratio and solves that ratio so the gas leaves the last cooler at the outlet
  pressure, taking each cooler's pressure drop into account. MCOMPR's own equal-ratio rule
  leaves the coolers' pressure drops out. So the draft writes each stage's discharge pressure,
  set from the inlet pressure in the case.
  - A condensate outlet is MCOMPR's `GLOBAL L` product.
  - The power is `WNET`: the stages' brake power, so the drive efficiency (`MEFF`) is included,
    as in DWSIM's energy stream.
  - The cooling is `QNET`.
  - A polytropic machine is refused.
- **A rigorous column is `RADFRAC`.**
  - Stage 1 is the condenser and stage N the reboiler.
  - Feeds go onto their stages (`ON-STAGE`).
  - The pressure profile is linear between the condenser and reboiler pressures.
  - Side draws are `PRODUCTS` entries with their flow.
  - Specs become `COL-SPECS` (SI): a reflux ratio becomes `MOLE-RR`; a product flow becomes
    `MASS-` or `MOLE-` `D` or `B`; a duty becomes `Q1` or `QN`.
  - A partial condenser is `PARTIAL-V-L`. The distillate is the vapour plus liquid flow, and
    `RDV` is the vapour share. Its flows must share a basis.
  - A mole-fraction or temperature spec needs a design spec, so it is refused.
  - A reboiler heated by another column's condenser (`heat_integration`) is a review warning:
    RADFRAC solves each column on its own specs.
- **A multi-stream exchanger is `MHEATX`.**
  - Its block id is cut to four characters, the most V14 accepts.
  - A side with an outlet temperature is hot when that temperature is below its inlet's. The
    case's outlet temperature decides the side the energy balance closes.
  - Aspen solves MHEATX as one heater per specified side and one for the free side, which takes
    their heat. Tear pruning sees that expansion, so a recycle through a specified side needs
    no tear.
- **A reactor with a vapour and a liquid outlet is followed by an adiabatic `FLASH2`** at the
  reactor's outlet pressure, as DWSIM's reactor splits its product.
- **An isothermal reactor is written at its inlet's temperature in the case,** with a review
  warning. Aspen's reactors have no "outlet at the inlet temperature" keyword. Several inlets
  at different temperatures are refused.
- **Aliases from CAS for isomers** (`KNOWN_ALIASES`), each looked up on V14. For example,
  ethylbenzene is `C8H10-4`, cumene `C9H12-2` and propylene `C3H6-2`. The bare formula `C12H18`
  is 1,3,5-triethylbenzene, not diisopropylbenzene. Components found this way need no isomer
  review.
- **Every component of `process/materials.yaml` is an Aspen component**, including those in no
  feed, so the mapping can list them all.
- **A calculated feed value is not written.** The input file keeps the value it was drafted
  with, and the mapping header lists it under `# not written`.
- **A cross-check keeps the boundary streams.** In its copy of the plant it clears every
  `calculated` value of the case, as before, except those of the streams that start at a step
  the simulation file excludes (`exclude:`). Those streams are the simulators' feeds, filled by
  `propagate`. Clearing only `origin: simulated` values was tried and dropped: it left values
  `propagate` calculated inside the flowsheet, where the drafted outputs must write.
  An `aspen-plus` simulation file may therefore carry `exclude:`, and no other field
  beside its `aspen:` section.
- **An outlet without flow in the case reads back its flow only.** Aspen gives an empty
  stream no state (its `RES_TEMP` reads `None`), so its temperature, pressure and
  composition are listed in the mapping header and not read.
- **A model without a cycle says so.** Where the plant's loops pass only through exchanger
  sides that Aspen solves on their own (a two-stream exchanger drafted as two heaters, an
  MHEATX side with an outlet temperature), the drafted blocks hold no cycle, Aspen makes no
  convergence block, and the draft drops every tear. The drafted mapping then carries
  `acyclic: true`, and the worker does not ask for a convergence block. An engineer who
  keeps it in a reviewed model states that Aspen's flowsheet has no cycle.
- **An energy stream from an excluded step is no boundary feed.** Its duty is the result of
  the simulated unit it enters (a shaft power, a heat duty), so the cross-check clears it.
- **A recycle through an excluded step needs no convergence block.** `recycle()` skips the
  edges of excluded steps, so a loop closed only outside the simulated flowsheet is not a tear.
- **A written composition is compared after normalisation.** Aspen normalises feed fractions
  (0.009247 is used as 0.00924699); the used check divides the expected value by the sum of the
  stream's written fractions.
- **MCOMPR's `WNET` and `QNET` are trusted read nodes.** Checked as verify-live item 12 on
  V14: switching `INSET` between SI, MET and ENG moves their `Value` and `UnitString` together
  (Watt; kW and cal/sec; hp and Btu/hr).

## Consequences

- The eight library plants named above now draft and run in Aspen Plus V14, and their
  cross-checks are recorded.
- The stage pressures of a cooled compressor and the temperature of an isothermal reactor are
  fixed in the input file at the case's values. If the inlet changes, the draft must be rerun.
  The review warning says so.
- A calculated boundary feed keeps the drafted value in Aspen. If `propagate` changes that
  value, the fingerprint of the cross-check's model files does not change, so the record does
  not go stale. Redraft the input file when the boundary streams move.
- A side draw's flow and a partial condenser's split are the plant's values, as in DWSIM. A
  zone analysis (approach check) of MHEATX is not drafted.
