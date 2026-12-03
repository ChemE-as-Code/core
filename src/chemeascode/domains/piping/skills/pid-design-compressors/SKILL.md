---
name: pid-design-compressors
description: What to consider around a compressor or blower on a P&ID - suction drum and liquid protection, suction throttling, anti-surge flow element and recycle, discharge check valve and relief, monitoring - and the operating questions behind them (surge and stonewall margins, recycle cost, polytropic vs isentropic efficiency, staging and intercooling). Use when adding, completing or reviewing a gas mover.
---

# Compressor installation

## Purpose and when to use

Adding, completing or reviewing a compressor, blower or fan. Drawing it is `pid-draft` / `pid-edit`.

## Required inputs and missing inputs

Machine type (centrifugal, axial, reciprocating, rotary), gas and whether it is flammable or
toxic, whether liquid can reach the suction, the surge line and relief set pressure (not on the
P&ID; ask). Without the surge line the anti-surge loop can be shown but not specified.

## Workflow and tools

Engineering guidance only; core has no calculation for this. From the machine outward:

**Suction**
1. Isolation for maintenance: ask how the machine is isolated (`pid-design-isolation-vents-drains`).
2. A suction drum as the last vessel before the machine, with a high-level trip so liquid cannot
   reach the compression chamber (CCPS, *Guidelines for Engineering Design for Process Safety*,
   §4.4.11.2, §4.4.8), and its own level control and drain.
3. Ask what a control valve on the suction is for. Throttling the inlet costs capacity and moves a
   centrifugal machine toward surge, so capacity is normally set on the discharge, by recycle, or
   by speed; but the valve is legitimate where holding an upstream pressure is the duty (flare gas
   recovery, a refrigeration suction-pressure controller) or where the maker offers inlet
   throttling or guide vanes.
4. For anti-surge, the flow element belongs on the suction, which correlates with the surge line
   better than discharge flow (CCPS §4.4.11.2); a low-loss element.

**Discharge**
1. Anti-surge take-off first, so the recycle branches before the check valve: a fast control valve
   back to upstream of the suction drum, through a cooler where the gas heats significantly,
   controlled from suction flow and pressure rise (CCPS §4.4.11.2). Do not recycle into the
   suction pipe downstream of the drum.
2. A check valve after the take-off against backflow into a stopped machine. The reverse-flow
   transient picks the type; a non-slam axial valve is the usual choice after a machine, a
   dual-plate only where its duty and installation meet the maker's limits, and every type needs
   straight run (Sotoodeh, *A Practical Guide to Piping and Valves for the Oil and Gas Industry*,
   Elsevier 2021, Ch 8 to 10). Ask what the transient is.
3. Relief on the discharge upstream of the discharge block valve. A reciprocating machine keeps
   raising pressure until something fails (CCPS §4.4.11.2). Destination: `pid-design-pressure-relief`.
4. Where the vapour destination is flammable, ask whether flame protection is required there
   (project code).

**Operating window and anti-surge data** (ask for these; they are not on the P&ID)
1. The window on one speed line runs from surge (lowest stable flow) to stonewall or choke
   (highest flow). Read both limits at the same speed and inlet conditions as the operating
   point, in actual inlet volume flow; margins taken from different speed lines mean nothing.
   Surge margin = (Q - Q_surge) / Q_surge, stonewall margin = (Q_stonewall - Q) / Q_stonewall
   (neqsim; other definitions exist, so state the one used and the maker's).
2. The surge control line and its margin come from the maker's anti-surge write-up, not habit.
   Controllers usually hold the line in suction flow-element terms (Q^2 against pressure rise
   over suction pressure); a margin of about 20 % in Q^2 is about 10 % in flow (neqsim).
3. A compressor map generated from one design point is a modelling estimate, not the maker's map.
   Record which one a study used.
4. Size the anti-surge valve for choked flow at the full pressure ratio with the maker's xT
   (IEC 60534 gas sizing); a low default xT with choking ignored under-rates it at high
   pressure ratio (neqsim). Valve type and stroke time: `pid-design-control-valve-selection`, and ask.
5. Recycle costs power without moving gas forward: at recycle fraction a of the suction flow,
   shaft power is P0 / (1 - a), so the penalty is P0 a / (1 - a) (neqsim). A machine that
   recycles in normal operation is oversized or on the wrong speed; say so.
6. At fixed speed (motor, no variable-speed drive) surplus head is removed by recycle; where
   the machine still makes too much head at stonewall only throttling helps, and a lighter gas
   than designed can leave a head deficit the chart cannot meet (neqsim). Bodies on one shaft
   share one speed: the stage that needs most speed sets it and the others recycle or throttle.

**Head, efficiency and staging**
1. Polytropic head Hp = Z R T1 n/(n-1) [(P2/P1)^((n-1)/n) - 1], with
   (n-1)/n = (k-1)/(k eta_p) and R per unit mass; discharge temperature
   T2 = T1 (P2/P1)^((n-1)/n); gas power = m Hp / eta_p (neqsim; ideal-gas form with constant
   k and Z, screening only). Over a wide pressure range or near the critical point use the
   simulator (`process-simulation`).
2. Polytropic efficiency is a property of the machine at a flow; isentropic efficiency of the
   same machine falls as the pressure ratio rises. Never compare or swap the two, and record
   which one a datasheet value is (general practice, ASSUMED).
3. When one stage gives too high a discharge temperature, split into stages with intercoolers.
   Roughly equal pressure ratios per stage with cooling back to the same temperature is the
   usual starting point (general practice, ASSUMED). The temperature limit is the maker's
   (seals, lube oil, polymerising gas); ask for it.
4. An intercooler can condense liquid: every stage suction after a cooler needs its own drum
   with the protection in Suction item 2, and the condensate a destination.
5. Discharge temperature measured well above the prediction means low efficiency (off-design,
   fouling), a different gas than assumed, or hot recycle; check gas molar mass and the recycle
   valve first (neqsim).

**Monitoring**: vibration, discharge temperature and pressure, suction pressure, lube-oil
pressure, speed where the driver varies; vibration and high discharge temperature carry alarm and
shutdown functions (CCPS §4.4.11.2, §9.2.5). See `pid-design-instrumentation`.

## Validation and failure handling

Do not put a strainer that can plug on the suction. Do not share one sensor between the
anti-surge controller and the surge trip (CCPS §9.3). The surge line, cooler duty and relief
set pressure are open data: list them. Surge and stonewall limits from different speed lines,
or a generated map used as the maker's, invalidate a margin.

## Outputs and provenance

Items added or questioned, with the service assumed and what data is still needed.

## Required human judgment

Suction-valve purpose, relief scenario and destination, anti-surge philosophy, surge control
margin, stage count and discharge temperature limit, trips.

## References

CCPS §4.4.8, §4.4.11.2, §9.2.5, §9.3; Sotoodeh Ch 8 to 10; API 617 (axial and centrifugal
compressors) for the machine itself. Needs review before
operational use: section numbers (inherited) and all safety statements.

Items marked (neqsim) are adapted, reworded and shortened, from the skills
neqsim-compressor-antisurge-recycle, neqsim-compressor-operating-window-check and
neqsim-compressor-power-screening in equinor/neqsim-community-skills
(https://github.com/equinor/neqsim-community-skills), licensed Apache-2.0; modified for this
skill (no NeqSim API, core's voice). Source and licence: `SOURCE.md` in this folder.
