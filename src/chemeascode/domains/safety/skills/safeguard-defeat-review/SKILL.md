---
name: safeguard-defeat-review
description: Ask which valves, blinds, bypasses, inhibits and temporary changes could silently defeat a safeguard on a P&ID - block valves under relief devices and on depressuring paths, closed root valves on trip transmitters, bypasses around protective valves, check valves relied on as isolation or as overpressure protection - and how each must be controlled (designed out, car-sealed or locked in the safe position with a register and periodic verification, interlocked, managed by MOC or an override register). Use when listing or crediting HAZOP safeguards, reviewing a relief or depressuring path, or when a valve is to be closed or a trip inhibited "for now". It frames questions; it never certifies that a path is available.
---

# Safeguards a valve can defeat

## Purpose and when to use

A safeguard protects only while the path between it and the hazard is open: the relief valve's
inlet and outlet, the depressuring valve's line to the flare, the trip transmitter's tapping, the
signal to the final element. One closed manual valve, an inserted blind, an open bypass or a
forced input removes the safeguard while every drawing, list and C&E row still shows it. This
skill asks where that can happen on a plant and how each such point is controlled. Use it before
`safeguard-crediting` (an unavailable layer is neither independent nor dependent: it is absent),
when drafting safeguards in `hazop-study`, when reviewing a sheet (`pid-review-design-review`)
and whenever someone proposes to close a valve or inhibit a trip as a temporary measure.

The public case that motivates it: in September 2021 a manual valve on the bottom line of a
280 barg vessel in a lower-tier Seveso LDPE plant leaked about 800 kg of ethylene over about
70 minutes. The emergency shutdown included a remotely operated flare valve (V3), "which was
blocked upstream by a manual closed valve" (V2). V2 had been kept closed since 2019 "to prevent
continues leak of Ethylene in V3"; this "was seen as temporary change and poorly risk assessed",
and V2 sat just above the leak, where nobody could safely reach it until the pressure had fallen.
The authority's findings: "a critical safety function has been disconnected and shut down for a
long time" and "the system for managing temporary changes is deficient" (DSB, TWG2 webinar,
8 February 2022; see References).

## Required inputs and missing inputs

The P&IDs, `piping/special-items.yaml` (relief devices and other tagged items with `notes:`),
`control/cause-effect.yaml` (each interlock's `bypass:` says whether and how it may be
overridden), the line and instrument lists, the relief study and `DESIGN.md`.

Not in the files, and to ask for: the normal position of each manual valve and whether it is
locked or car-sealed. DEXPI 2.0.1 gives a valve's class and its place in the connectivity but has
no attribute for a normal or locked position, and cheme-as-code records none; the
`pid-design-pressure-relief` skill already notes that the model cannot record a locked-open
isolation valve. A project may write it as a label on the sheet, in the `notes:` of a tagged item
or in `DESIGN.md`; the site's lock and car-seal register, the override and inhibit log and the
register of temporary changes (MOC) are usually outside the repository. A valve with no recorded
position is unknown, not open. Also not derivable: whether the register is verified and how
often, what is closed in the field today, whether a valve can be reached during the event it
must answer, and check-valve type, inspection and leak history.

## Workflow and tools

Engineering guidance only; core has no check for this. `cheme show <tag or id>` prints an
object's segment, its connections in order and every item on them; `cheme render --png` shows
the labels a sheet carries. Work safeguard by safeguard:

1. **List the safeguards** of the node or sheet: relief valves and rupture discs (special-items
   list), depressuring, blowdown and emergency isolation valves, the sensors and final elements of
   each interlock in the C&E, check valves the study leans on, flare and vent headers, and any
   physical layer (dike, flame arrester, restriction orifice).
2. **Trace each path end to end.** `cheme show PSV-201` names the segment it sits on;
   `cheme show <line>` lists the connections nozzle to device and device to header with each
   valve's DEXPI class; at an off-page connector, look up the continuing line on the next sheet
   (`--sheet` restricts the lookup to one sheet). For a sensor,
   `cheme show PT-201` gives where it senses (`senses: ... at <segment>`); the root valve, manifold
   or equalising valve of the impulse line is often not drawn: ask. For a final element, trace the
   process path it closes or opens, including any valve in series with it. Record per valve on the
   path: class, tag or id, recorded normal position and where that record lives, and whether it
   can be reached during the event.
3. **Ask, by kind of defeat point:**
   - *Block valves in a relief path* (inlet or outlet, including a header isolation). Allowed only
     where the arrangement keeps assured protection: full bore, locked or car-sealed open, spared
     devices with interlocked or three-way changeover so one device is always on line, a bleed
     between block and device (CCPS 14.5.2; the pressure-vessel code in force sets the conditions
     for stop valves under a device). A relief path to a closed header with an outlet block valve
     that is not locked open is the same question.
   - *Manual valves in series with a remote safety valve* (depressuring, blowdown, emergency
     isolation, flare). Is the manual valve locked open? If it is closed to stop a passing remote
     valve, the remote function is gone; the answer is a tight valve for the service, not the
     manual valve (DSB). Can the manual valve be reached when the release is where it is likely to
     be?
   - *Instrument isolation.* Root, manifold and equalising valves on trip transmitters; a
     transmitter left isolated after calibration reads a frozen value. In a voted trip, one
     isolated sensor degrades the vote (2oo3 becomes 2oo2) without any alarm unless deviation
     between sensors is alarmed. Ask how isolation is detected.
   - *Bypasses and overrides.* Manual bypass round a shutdown, emergency isolation or fuel valve
     (none is the usual rule for a fuel shutdown valve, `utility-fuel-systems`); a bypass round a
     control valve sets a relief case (`relief-scenarios`); a bypass round a check valve, flame
     arrester or restriction orifice removes it. In the logic: the C&E `bypass:` text, and whether
     overrides are time-limited, alarmed, authorised and logged in a register.
   - *Blinds.* A spectacle blind in a relief, vent, flare or drain path, or on an inerting
     connection; which position is normal and who controls the swing.
   - *Check valves* (step 4).
   - *Temporary changes.* A valve closed "for now", a gagged relief valve, a forced input, a
     jumper, a removed device. Each needs a management-of-change record with a risk assessment of
     the function lost, compensating measures, an owner and an expiry, and a review of what is
     still open. A temporary state that outlives its expiry is a permanent change nobody
     approved (DSB: closed from 2019 to the release in 2021).
4. **Check valves.** Never isolation: a check valve is not a block valve and is no part of an
   isolation for maintenance or entry (`pid-design-isolation-vents-drains`: valves alone are not
   entry isolation). Against reverse-flow overpressure, API 521 states that a single check valve
   is "not an effective means for preventing overpressure by reverse flow" from a high-pressure
   source; credit, where the project allows any, needs two check valves in series that
   are inspected and maintained (public quotations give no further credit for a third), and a leak is still assumed (in public
   quotations of API 521, an orifice whose diameter is one tenth of the largest check valve's
   nominal flow diameter, about 1 % of its area; read the figure from the edition in force).
   In LOPA a single check valve, if credited at all, is commonly given no better than a probability
   of failure on demand of 0.1, and only with an inspection programme (CCPS IPL guidance; take the
   figure from the project's LOPA basis, `process-safety-lopa-and-sil`). A LOPA credit does not
   remove the reverse-flow relief case: size for the leak regardless. Backflow of a gas into a
   lower-pressure system has killed people where a check valve was the barrier (CSB, ASCO 2005).
5. **Choose the control, strongest first.** Design the point out (no valve under the device, an
   interlocked changeover, no bypass, a tight valve for the service); then an engineered
   interlock (a trapped-key or mechanical interlock that makes the unsafe position impossible);
   then the administrative positions: lock open or closed (LO, LC, a padlock with key control) or
   car-seal open or closed (CSO, CSC). A car seal shows that a valve was moved; it does not stop
   anyone moving it. Both need a register, a person who may remove the lock or break the seal, and
   verification at a stated interval. Procedures alone are the weakest; where the study relies only on them, ask whether an
   engineered control exists (CSB, Shell Monaca 2025, secondary). Name the control the safeguard
   needs; do not mark it present because the drawing is silent.

**What to write in a HAZOP study** (`hazop-study`; schema `cheme schema hazop-study`):

- A safeguard whose path contains a valve or blind with no recorded locked or sealed position is
  proposed with that in `notes:` and is not credited until the position and its register are
  confirmed. Its unavailability is a cause in its own right when the team finds it credible.
- Scenario wording names the defeat point: "HV-201 on the inlet of PSV-201 left closed after
  maintenance; V-201 blocked in with P-201 running." Consequence assumes the safeguards fail.
- Action wording names the control, the register and the check: "Confirm HV-201 is car-sealed
  open, listed in the car-seal register and verified at the stated interval; otherwise do not
  credit PSV-201 against S12."

```yaml
safeguards:
  - id: SG7
    title: PSV-201 on V-201 to the flare header
    kind: relief
    refs: [PSV-201]
    status: proposed
    by: agent (skill safeguard-defeat-review)
    notes: >-
      Inlet gate valve HV-201 (cheme show 50-RV-201) has no recorded normal position; not
      credited until it is confirmed car-sealed open and in the register (A9).
actions:
  - id: A9
    text: Confirm HV-201 car-sealed open, listed in the car-seal register with a verification
      interval; or remove it if no on-line maintenance of PSV-201 is needed.
    owner: process engineer
    status: proposed
```

**Worked examples** (generic):

- *Relief inlet.* `cheme show PSV-301` sits on a branch with a gate valve between the vessel
  nozzle and the device, no spare, no label. Questions: is on-line maintenance needed at all; if
  so, a spared pair with interlocked changeover; otherwise remove the valve. Until then the
  safeguard is proposed with the open point.
- *Depressuring valve with a manual block.* A remote depressuring valve to flare has a manual
  gate valve upstream, labelled normally closed because the remote valve passes. The function is
  defeated in normal operation. Actions: replace the passing valve with one suited to the service;
  meanwhile treat the temporary closure under MOC with an expiry and a compensating measure, and
  record in the study that depressuring is not available.
- *Pump to a lower-rated system.* A high-head pump discharges into a header rated below the
  pump's shut-off pressure; the only barrier against reverse flow from the header is a single
  check valve. Not credited against overpressure (API 521); ask for relief on the lower-rated
  side, rating it for the source, or a credited pair with inspection, plus the low-pressure side's
  relief case for check-valve leakage.
- *Voted trip.* A 2oo3 high-pressure trip whose three transmitters share one tapping with a common
  root valve: one closed valve defeats all three. Ask for separate tappings or a locked-open root
  valve and a deviation alarm between the transmitters (`safeguard-crediting` for the shared
  tapping).

## Validation and failure handling

No `cheme` rule finds a closed valve on a safeguard path, and none can: the position is not in
the model. `cheme safety hazop check` verifies that safeguard references resolve to tags and
interlocks; it says nothing about availability. Patterns to raise as questions, not defects: a
valve between a relief device and the protected item or the header with no recorded locked
position; a manual valve in series with a depressuring or emergency valve; an interlock with no
`bypass:` statement or with an override and no register named; a bypass round a shutdown valve;
a check valve listed against reverse-flow overpressure or used as isolation; a sensor whose
tapping or root valve is shared with its redundant partners. Say which file was silent.

## Outputs and provenance

Per safeguard: the path traced (the `cheme show` objects and the sheet), each valve, blind or
bypass on it, its recorded position and the document recording it (or that none does), the
control it needs and what only the site can confirm. In a study: `notes:` on the safeguard and
proposed actions, all `status: proposed`. Never write that a valve is locked or sealed unless a
named document says so.

## Required human judgment

Whether a valve may sit in a relief path, which control a defeat point needs, the verification
interval, crediting of check valves, acceptance of a temporary change and its compensating
measures belong to the HAZOP team, the relief study, the site's MOC process and a competent
person. This skill never certifies that a safeguard is available or that a register is kept.

## References

- DSB (Norwegian Directorate for Civil Protection), "Ethylene release in LDPE plant and the effect
  of aging design", EU TWG2 webinar, 8 February 2022, MINERVA (JRC):
  https://minerva.jrc.ec.europa.eu/en/shorturl/minerva/gas_release_norway_sept_2021_publicpdf.
  Quotations checked against the slides.
- CCPS, *Guidelines for Engineering Design for Process Safety* (AIChE), 14.5.2 (block valves and
  sparing of relief devices). Re-expressed, as in `relief-scenarios`.
- API Standard 521, *Pressure-relieving and Depressuring Systems*, reverse flow through check
  valves (4.4.9.3 in recent editions). Secondary: the quoted sentence, the series credit and the
  leak orifice (one tenth of the diameter) are taken from public quotations of the standard, not
  from its text; check against the edition in force.
- CCPS, *Guidelines for Initiating Events and Independent Protection Layers in Layer of Protection
  Analysis* (AIChE 2015): check valve as an IPL. Secondary for the 0.1 figure; needs review.
- US CSB, Safety Bulletin 2006-01-B, *Explosion at ASCO: Dangers of Flammable Gas Accumulation*
  (Perth Amboy, 2005): acetylene flowed back past a check valve that did not stop it.
- US CSB, final report on the 2025 explosion and fire at Shell Polymers Monaca (2026): backflow
  protection relying largely on administrative controls (csb.gov).
- Skills `process-safety`, `safeguard-crediting`, `relief-scenarios`,
  `process-safety-lopa-and-sil`, `hazop-study`, `pid-design-pressure-relief`,
  `pid-design-isolation-vents-drains`, `control-safeguarding-and-interlocks`.
