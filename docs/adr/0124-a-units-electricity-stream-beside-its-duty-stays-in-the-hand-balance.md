# 0124. A unit's electricity stream beside its duty stays in the hand balance

- **Status:** Accepted
- **Date:** 2026-12-28

## Context

`cheme process simulate` gives each simulated unit one energy stream per role: a column's
reboiler (into it) and condenser (out of it), a compressor's power, a heater's duty. A unit
with a second stream in one role was refused (`sim-unmapped`, "has more than one reboiler
energy stream"). A column under vacuum or with a reflux pump naturally carries an electricity
stream for that power as well, and that stream runs into the column, so it landed in the
reboiler role and the whole column dropped out of the run (core#556). Five process-library
plants met it in one night; each restructured its flowsheet differently, two of them badly
(power parked on an undelegated block port; plant-wide auxiliary power hung on an unrelated
column). The refusal pushed authors to change the design so that the tool would run, and its
wording sent authors looking for a thermodynamic problem that was not there.

DWSIM's column has nothing to do with pump or vacuum power: it is not a reboiler duty. The
options were to keep refusing and document "its own machine step" as the one convention, or to
leave such power out of the simulation.

## Decision

- An energy stream whose other end is a terminal with `utility: {kind: electricity}` is
  **power**. Where a unit's role (`reboiler`, `condenser`, `energy`, `cooling`) holds more
  than one energy stream and at least one of them is not power, the translation leaves the
  power streams out: they are not simulated, `--fill` neither writes nor clears their duty,
  and each is reported as `sim-energy-ignored` (info) naming the stream, the unit and the role.
  Their duty stays where the author gives it, in the hand balance.
- The rule holds for every unit, not only columns: a heater with steam and trace-heating power
  is the same shape.
- A power stream that is the only one in its role keeps that role as before: a pump's or
  compressor's power, an electric reboiler.
- A role with two non-power streams (two steam supplies to one reboiler) is still refused; the
  hint says that a second heat duty is its own step and that electricity is left out
  automatically.
- Convention: auxiliary power of a column (reflux pump, vacuum system) may be booked on the
  column itself. It is not simulated. A real machine the equipment list carries may still be
  drawn as its own step, which simulates it.

## Consequences

- Positive: a correct flowsheet with a column's auxiliary power runs unchanged; the refusal
  that remains is about a genuine second heat stream and says what to do.
- Positive: `aspen-input` shares the translation, so its draft leaves the power out as well.
- Negative: power is recognised only by its terminal's `utility.kind`; a power terminal without
  `category: utility, utility: {kind: electricity}` is still a second stream of its role and
  refused. Declaring the utility is what the process-simulation skill already asks for.
- Negative: the left-out power's duty is not checked against anything the simulator computes;
  it is the author's figure.

## Evidence

- core#556.
- `src/chemeascode/domains/process/simulation/translate.py` (`_electric`, `_energy`).
- `tests/test_process_simulate.py` (`test_column_power_beside_its_reboiler_is_left_out`,
  `test_column_second_heat_stream_is_still_refused`,
  `test_column_electric_reboiler_stays_its_reboiler`,
  `test_heater_power_is_left_out_and_its_given_duty_kept`).
- `src/chemeascode/domains/process/skills/process-simulation/SKILL.md` (`sim-unmapped`).
