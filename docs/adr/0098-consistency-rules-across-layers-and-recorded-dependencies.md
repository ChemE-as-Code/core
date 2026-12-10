# 0098. Consistency rules across layers, and dependencies read from the plant's own statements

- **Status:** Proposed
- **Date:** 2026-12-10
- **Builds on:** [0011](0011-per-value-provenance-and-fingerprints.md) (per-value provenance
  and fingerprints), [0010](0010-deterministic-domains-no-llm-calls.md) (deterministic domains)

## Context

The platform paper ran faults on a 1,500 t/d ammonia plant (process-library tag
`nh3-run-final`). It applied each fault as a patch to a fresh copy and compared `cheme
validate`, `check --no-write` and `impact` with the plant's baseline. Twelve faults were held
out from the agent that built the plant (H01-H12), four were negative controls (N1-N4), and
nineteen were the original set (F01-F19). Core 1.1.0 named the wrong condition for the F set
and for H05, H07, H10 and H11. For the rest it gave only a change signal ("file X changed since
the review") or nothing:

| Fault | What was wrong | 1.1.0 |
|---|---|---|
| H01 | liquid product delivered above its boiling point | nothing |
| H02 | V-701 downgraded to plain carbon steel at an MDMT of -50 degC | change only |
| H03 | V-501 MDMT above its minimum operating temperature | change only |
| H04 | the level valve LV-1903 fails open across a 161 to 26.5 barg pressure break | nothing |
| H06 | PSV-1911 set above V-501's design pressure | change only |
| H08 | estimate total with transposed digits | change only |
| H09 | steam co-product exergy replaced by its enthalpy | nothing |
| N1 | P-301A's operating pressure 3100 to 310 kPa(a), P-301B unchanged | change only |
| N2 | V-501 design pressure 161 to 100 barg, below the 147 bar(a) operating pressure | change only |

The paper also reported that the H-101 datasheet duty (68,616 kW) was never compared with the
flowsheet's energy stream Q9 (69,829 kW), and that line velocities were not checked; the agent
of a +20 % capacity change found 36 lines over the plant's own criteria by hand. When a capacity
change re-rated P-301A, nothing reached P-301B, the electrical list, the cost basis or the
equipment estimate, although all four rest on P-301A's datasheet.

Why these slipped through:

- **The values were never compared.** Each fault leaves the file valid against its schema. The
  wrong value contradicts another value the plant states, or a code limit, and no rule put the
  two side by side.
- **Dependencies were not recorded.** `cheme impact` follows declared derivations (`derived
  from`, review `depends-on`, fingerprints of generated files). A hand-written datasheet value,
  a spare pump, a motor in the electrical list and a cost-basis entry rest on a datasheet
  without saying so in a machine-readable way.
- **Three checks returned early on any process error.** `fill.stale_findings`,
  `datasheets.reference_findings` and `impact._process_findings` stopped when the process had
  error findings (for example an unbalanced flowsheet), not only when it did not load. So a
  broken upper layer silenced the checks of the layer below.

Related issues: #116 (relief), #210 (design basis), #222 (sizing and rating, #222-#232 out of
scope here), #227 (line sizing), #240 (datasheets), #270 (impact).

Options considered:

1. **Size and rate the equipment and lines** (#222-#232): this would find most of these faults
   and much more, but it is a large programme with its own ADRs.
2. **A dependency file the plant maintains** (`dependencies.yaml`): explicit, but one more file
   to keep in step. An agent that forgets to update it gets no signal, which is the failure mode
   being fixed.
3. **Screening rules on values the plant already states, and dependencies read from statements
   the files already make**, with git as the fingerprint store (chosen).

## Decision

### The rules

cheme-as-code adds deterministic rules that compare two stated values, or a stated value with a
code limit. Severity follows one test. An **error** is an unambiguous violation of a design-code
requirement or of arithmetic, and cannot be accepted (`accept:` refuses errors). A **warning**
is a screening heuristic: the plant may have a reason, recorded with `accept:` and a basis.
**info** is a change signal.

| Rule | Level | Inputs | Test | Source |
|---|---|---|---|---|
| `cheme.datasheet-design-pressure` | error, else warning | datasheet `design.pressure_barg`, or the equipment list's `design_pressure_barg`; the highest operating pressure the sheet states (with its unit: a value without one, or in bare `kPa`, is not read) and the pressures of the streams leaving the flowsheet node that links the tag (only a node linking one item); for vessels, tanks, drums and columns not the inlet pressure, which may be let down at the nozzle | design < operating gauge - 0.01 bar. An error only for the item's own pressure in the flowsheet's design case, above 1.03 barg. A warning for another case; a column's bottom (`bottom_pressure`, an outlet below its top, its `outlet_pressure`), where static head adds to a design pressure stated at the top; one side of an exchanger or boiler node with more than one outlet and one design pressure; a design at or below 1.03 barg (15 psig) | ASME BPVC VIII-1 UG-21; U-1(c)(2)(h) below 15 psig (API 650/620 tanks) |
| `cheme.datasheet-mdmt` | error | `design.minimum_design_metal_temperature_degc`; the coldest `operating.*temperature*` that states its unit; `design.temperature_degc` | MDMT > coldest operating + 0.01 K, or MDMT > design temperature | ASME BPVC VIII-1 UG-20(b); a coincident-pressure MDMT (UCS-66(b)) is not considered |
| `cheme.relief-set-pressure` | error, else warning | `set_pressure_barg` of a special item; the equipment its own `line` starts at (`from`, a nozzle `V-501 N4` read as its tag; not through other lines, and not a machine: a pump or compressor is the pressure source); that item's MAWP from its datasheet (`design.mawp_barg`), else its design pressure | error: set > 110 % of a stated MAWP + 0.01 bar (no device may be set there). Warning: set above the stated MAWP (allowed for an additional device up to 105 %, a fire device up to 110 %), or, with no MAWP stated, above the design pressure (the MAWP from the mechanical design is often higher) | ASME BPVC VIII-1 UG-134(a)/UG-153 with UG-98 |
| `cheme.estimate-total` | error | `estimate/estimate.md` summary rows; `estimate/estimate.csv` cost column by section | total differs from direct + indirect + contingency by more than 0.015, or a summary row from its section's sum by more than 0.005 per row added | arithmetic |
| `cheme.datasheet-material-temperature` | warning | list `material` or datasheet `materials.main.material_class`, read as plain carbon steel (not impact tested); MDMT or the coldest operating temperature | below -29 degC (-20 degF) | ASME BPVC VIII-1 UG-20(f) exemption limit; UCS-66 decides below it |
| `cheme.datasheet-mismatch` (extended) | warning | list `material` against the datasheet's main material, each read as a class (`material_class_of`: carbon steel, low-temperature carbon steel), or the datasheet's `materials.main.material_class` | both classes known and different; wording alone, or a material the classifier does not know, gives nothing | list and datasheet agree (existing rule) |
| `cheme.datasheet-process-mismatch` | warning | a datasheet value whose `source` names `process/flowsheet.yaml stream S (case C)` (as `cheme datasheets fill` writes it); a `duty_kw` on a sheet whose `process_streams` hold exactly one energy stream | relative difference > `tolerances.datasheet_process_relative` (1 %), temperatures > `datasheet_process_kelvin` (1 K) | the value's own stated source |
| `cheme.datasheet-spare-mismatch` | warning | datasheets of tags that differ only in a final letter (P-301A, P-301B) and share a type | same operating key, relative difference > `tolerances.spare_relative` (1 %) | installed spares are identical. Shells in series (E-101A/B) or staged A/B items also share a final letter and are flagged: accepted with a basis, hence a warning |
| `cheme.line-velocity` | warning | lines linked by a flowsheet stream: mass flow, phase and density of each case; DN at schedule 40 | velocity above the limit of the service | Towler & Sinnott 2013, sect. 5.6 typical velocities; or the plant's `line_velocities` |
| `cheme.control-fail-open-letdown` | warning | a level loop's final element with `fail: open`, drawn on a line whose upstream vessel (through header lines, and back through a pump to its suction) has a higher design pressure than the downstream equipment | always, when the combination exists | API 521 / ISO 23251 gas blowby |
| `cheme.design-basis-delivery-phase` | warning | a product with `terminal` and `delivery.phase`; its delivery T and P | liquid above the estimated bubble point (or vapour below the dew point) by more than 2 K | Raoult screening with the two-point Clausius-Clapeyron vapour pressure |
| `cheme.design-basis-delivery-mismatch` | warning | the product's delivery T and P; the terminal stream's T and P | differ beyond the datasheet tolerances | the product's stated terminal |
| `cheme.lca-exergy-mismatch` | warning | `allocation.properties.<product>.exergy`, read as per kg (kJ/kg, the basis of the mass allocation); the stream's calculated exergy, or IAPWS-95 for pure water | relative difference > `tolerances.lca_exergy_relative` (10 %) | Szargut reference environment, IAPWS-95 |

Thresholds the plant may tighten or relax live in `checks/checks.yaml`:

```yaml
tolerances:
  datasheet_process_relative: 0.01
  datasheet_process_kelvin: 1.0
  spare_relative: 0.01
  lca_exergy_relative: 0.10
```

Line velocity limits are the plant's design criteria and live in the design basis:

```yaml
line_velocities:
  - {service: gas, max_m_s: 20, source: D-027}
  - {service: liquid_pump_suction, max_m_s: 1.0, source: D-027}
  - {service: gas, max_m_s: 15, lines: ["FL-*"], source: D-027 flare headers}
```

A service is `liquid`, `liquid_pump_suction` (the line ends at a pump), `gas`, `steam` or
`steam_saturated` (water within 2 K of saturation). Without the plant's criteria the package's
screening values apply (`domains/piping/data/line-velocities.yaml`: liquid 3, pump suction 1.5,
gas 30, superheated steam 60, saturated steam 40 m/s, each with its source). An entry with
`lines` globs wins over one without. A two-phase stream is not judged, nor is one whose
estimated phase changes within 1 K of its temperature (column bottoms, a saturated header):
the screening is accurate to about 1 K near the boiling point, and a liquid taken for a vapour
would be off by a factor of hundreds. A stream that links several lines carries its whole flow
in each line of a chain (one line ends where the next starts), and splits equally over chains
that do not connect (parallel loading lines), which the finding states as assumed.

The phase and density estimates (`domains/process/phase_screen.py`) are screenings, stated as
such in every message:

- Vapour pressure is the two-point Clausius-Clapeyron line through the normal boiling point and
  the critical point (Poling, Prausnitz and O'Connell 2001, ch. 7), or Lee-Kesler where the
  component has no normal boiling point (CO2), or the component's Antoine where it covers the
  temperature.
- The phase is Raoult's bubble and dew point. A stated phase wins.
- A component that `process/materials.yaml` gives without a boiling point or critical
  constants takes them from `chemicals` by its CAS number, where the `props` extra is installed
  (single facts of a reference compilation). Most library plants state only the boiling point.
- Vapour density uses Peng-Robinson Z. Liquid density uses the component's liquid molar volume,
  or Rackett. A current calculated density wins.

Rackett underestimates the density of polar liquids (ammonia 593 against 682 kg/m3, water 876
against 997), so it overstates their velocities by 15-20 %.

### Not added, and why

- **H05, H07, H10, H11**: already identified (`cheme.control-shared-element`,
  `cheme.hazop-band-edited`, `cheme.piping-item-not-listed`, `cheme.layout-clash`).
- **H12** (a number in DESIGN.md prose against the flowsheet): excluded by the task.
- **N3** (a HAZOP likelihood changed from C to A): a judgement. `cheme.hazop-band-stale` already
  names the scenario whose band no longer follows from its ratings, which is the right signal.
- **N4** (a capacity in DESIGN.md prose only): free text. A rule reading numbers out of prose
  would be heuristic and noisy; `cheme.review-needed` names the reviews to redo.
- **H01 on a plant that does not say which stream is the product and in which phase**: the rule
  needs `terminal` and `delivery.phase` in the design basis. Without them a delivery
  temperature has nothing to be compared with.
- **Sizing and rating** (wall thickness, relief capacity, pump head, exchanger area): #222-#232.

### "Stop at the first broken layer"

`cheme validate` and `cheme check` never stopped at the first broken layer. Only `cheme process
build` refuses an unbalanced flowsheet. What did stop were three checks that returned early on
*any* process error. They now return early only when the process cannot be loaded at all. On a
process that loads with errors (unbalanced, missing values), the downstream checks run against
the values the files state, and their findings stand next to the process errors.

A broken upper layer makes the lower layer **unverified, not wrong**. So the lower layer gets
no cascade of errors. Instead `cheme impact` reports `cheme.upstream-stale` (info) on each file
that rests on a stream whose calculated values are out of date. This names the layer to
recheck once the process is fixed.

### Dependencies

Dependencies are read from what the files already state (`project/dependencies.py`). Each edge
is `downstream file <- (upstream file, entity)`:

| Downstream | Upstream | Read from |
|---|---|---|
| datasheet `T.yaml` | equipment-list entry `T` | the tag |
| datasheet `T.yaml` | flowsheet stream `S` | `source: process/flowsheet.yaml stream S (case C)`, `type_specific.process_streams`, `operating.streams`, the streams of the block that links `T` |
| datasheet of a spare `P-301B.yaml` | datasheet `P-301A.yaml` | tags that differ in a final letter |
| electrical list | datasheet `T.yaml` | a motor's `driven: T` |
| cost basis, `estimate/equipment-cost.csv`/`.md` | datasheet `T.yaml` | the entry's tag |
| line list, P&ID | flowsheet stream `S` | the stream's `links` |

Git is the fingerprint store. For each edge, `cheme impact` compares the upstream entity (the
YAML entry or stream, not the whole file) at the downstream file's last commit with its current
value. It parses only where the upstream file's blob differs, and reads a list through core's
list reader (`plant_lists.read_lists`), so the same entry written in either list format
(ADR 0095) compares equal and a format migration names nothing. If it differs, it reports `cheme.upstream-changed` (info), naming the downstream file,
the entity and the upstream file. No fingerprint is written into the plant's files. So hand-written files take part
without change, and an agent cannot forget to update one. A plant outside git gets the stale
signal but not the changed one.

## Consequences

- Positive: of the held-out faults, H02, H03, H04, H06, H08, H09, N1 and N2 are now named by a
  rule that states the wrong condition, and H01 is named once the product's terminal and phase
  are stated. The H-101 duty against Q9 is compared. With the ammonia plant's own D-027
  criteria declared, the velocity rule flags the lines the +20 % case pushes over them. A
  re-rated P-301A names P-301B, the electrical list, the cost basis and the equipment estimate.
- Positive: the new tolerances and the velocity criteria are plant data with a source, not
  constants in code.
- Negative: the four new errors can block a plant's gates (`pids-valid` fails on any validate
  error). On the 158 plants of the process library none of them fires (Evidence). Errors stay
  errors only where the violation is unambiguous (UG-21 for the item's own pressure in the
  design case above 15 psig, UG-20(b), set above 110 % of a stated MAWP, arithmetic), and the
  inputs of each were narrowed until the library run gave no false positive. Everything the
  rule cannot tell apart (a column bottom, one side of an exchanger, another case, a tank, a
  set pressure judged against the design pressure) is a warning.
- Negative: the phase and density screenings are approximate. Velocity findings on polar
  liquids err high, and the messages say "screening".
- Negative: `cheme.upstream-changed` reads the upstream file at each downstream file's last
  commit (where its blob differs from the current one). On the ammonia plant (559 edges) it
  adds about 1-2 s to `cheme impact` (18.5 s on main); the consistency rules add under 1 s to
  `cheme validate` (48 s).
- Limitation: the rules reach only what plants state. In the library, 4 of 158 plants have
  datasheets, 7 link streams to lines and 7 give relief set pressures (37 of their 90 devices
  sit on a line that starts at the equipment they protect).
- Limitation: a renamed tag (`cheme rename`) and a resized line are not followed to what rests on
  them (in the paper's changes C2 and C4 nothing more is reached). Edges follow values, not
  identities, and no edge runs from a line to the nozzles, MTO or estimate.
- Limitation: only values that name their stream are compared with it. A hand-written value
  with a prose source (`absorber pressure (D-009)`) is compared with its spare and its list
  entry, not with the flowsheet.
- Follow-up: the datasheet skill should ask for `terminal` and `delivery.phase` on products and
  for the stream-naming `source` on process values.

## Evidence

- Code: `domains/equipment/design_checks.py`, `domains/piping/relief.py`,
  `domains/piping/velocity.py`, `domains/piping/data/line-velocities.yaml`,
  `domains/control/fail_position.py`, `domains/assessment/report_totals.py`,
  `domains/assessment/lca/exergy_check.py`, `domains/process/delivery.py`,
  `domains/process/phase_screen.py`, `project/dependencies.py`; the tolerances in
  `foundation/schemas/checks.py`; `line_velocities` in `domains/requirements/schemas.py`.
- Tests: `tests/test_consistency_rules.py`, each fault reproduced on a small plant.
- Fault rerun (the paper's runner on the `nh3-run-final` ammonia plant):
  - H02, H03, H04, H06, H08, H09, N1 and N2 go from change only or nothing to identified.
  - H01 is identified on a copy that declares the product's `terminal` and `delivery.phase`:
    at 245.15 K both delivery rules fire, at 240.15 K neither.
  - F01-F19 are unchanged against main.
  - H06 is a warning: the plant states no MAWP for V-501, so a set pressure above its design
    pressure is judged a screening (it no longer fails `pids-valid`).
  - Change propagation reaches more of the reference files: C1 7 of 19 (main 2), C3 61 of 161
    (main 5), C5 49 of 115 (main 4); C2 and C4 are unchanged. The plant's baseline itself
    names 12 P&IDs whose linked streams changed after the P&ID's last commit (info).
- Line velocities on the ammonia plant with its D-027 criteria declared: 7 lines at the tag and
  32 at +20 % capacity, where the agent of that change counted 36 by hand.
- Library run (158 plants of process-library main; `validate` and `check --no-write`, main
  against this branch, after the review's severity changes; the same counts before them). New
  findings:
  - `datasheet-process-mismatch`: 68, in ammonia-1 and lng-terminal-1. Datasheet values that
    name a stream the flowsheet has since changed.
  - `line-velocity`: 7, all in lng-terminal-1. Five are at 3.3 m/s against the 3 m/s default,
    where the plant's D-008 chose 3.4 m/s. Two are loading arms at 14.8 m/s.
  - `datasheet-material-temperature`: 2, ammonia-1 E-701 (carbon steel at an MDMT of -50 degC).
  - `datasheet-spare-mismatch`: 2, asu-1 P-1101A/B (33.28 against 34.13 m head).

  No new error and no gate changed. False positives found on the way, and fixed in the rule
  rather than relaxed:
  - a tank's let-down inlet taken as its pressure;
  - a node standing for an absorber and its regenerator;
  - a reflux valve judged by its pump's design pressure;
  - column bottoms at their bubble point taken as steam;
  - parallel loading lines each given the whole flow;
  - a thermal relief valve traced through its outlet line to a pump.
