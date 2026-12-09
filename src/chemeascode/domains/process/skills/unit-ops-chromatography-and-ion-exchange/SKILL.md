---
name: unit-ops-chromatography-and-ion-exchange
description: Liquid-phase packed columns run in cycles - preparative chromatography (protein A capture, ion exchange, hydrophobic interaction), ion exchange in chemical and pharmaceutical service, resin adsorption. Resin selection, dynamic binding capacity and load ratio, column volumes per phase, fraction cuts, regeneration and CIP chemicals, resin lifetime, scale-up at constant bed height and residence time, and how to write the step as a `column:` step that propagate, the recipe and the LCA use. Use when a resin or chromatography step is proposed, designed or reviewed.
---

# Chromatography and ion exchange

## Purpose and when to use

A packed bed of resin takes a component out of a liquid and gives it back in another liquid:
bind, wash, elute, regenerate, clean, repeat. The step is a cycle, not a steady state, and most
of what it costs is buffer, regenerant, time and resin. Use this skill for:

- bind-and-elute chromatography of proteins: protein A capture of antibodies, cation or anion
  exchange, hydrophobic interaction (Carta and Jungbauer, *Protein Chromatography*, Wiley-VCH
  2010, Ch 1, 7, 9);
- ion exchange and resin adsorption in chemical and pharmaceutical service: separating a
  phosphate ester from its homologues, removing an acid, decolourising, recovering a product on
  a macroporous resin (Helfferich, *Ion Exchange*, McGraw-Hill 1962, Ch 1 and 9);
- a flow-through polishing step, where the impurity binds and the product passes.

Gas-phase adsorbers, driers and PSA/TSA cycles are `unit-ops-adsorption-and-drying`. Choosing
chromatography against crystallisation, extraction or membranes is `separation-method-selection`;
where a step sits in a biologics train is `tech-bioprocessing`. This skill covers the column
itself and how to write it in the flowsheet.

## Required inputs and missing inputs

- the load: flow and composition (the flowsheet's stream), its density, the component that binds;
- the resin: type and ligand, dynamic binding capacity (DBC, g per L of packed bed) with the
  residence time and breakthrough it was measured at, lifetime in cycles, bulk density (kg per L
  of bed, for the LCA mass);
- the cycle: each phase's column volumes (CV), buffer composition and density, velocity; the
  load ratio (fraction of the DBC loaded); cycles per batch; bed height;
- the step yields: the fraction of each load component in each fraction collected (the eluate
  cut, the strip), from a pilot run, a vendor application note or a balance script.

Ask for the DBC's residence time before anything else: a DBC without it cannot be scaled. Ask
for the source of every yield; a yield without one is ASSUMED.

## Workflow and tools

### Key quantities

| Quantity | Definition | Note |
|---|---|---|
| Column volume (CV) | packed bed volume, pi D^2 H / 4 | every buffer is counted in CV |
| Dynamic binding capacity | g bound per L of bed at a stated breakthrough (often 10 %) and residence time | falls as the residence time shortens; the static capacity is higher |
| Load ratio | load per cycle / DBC | margin against breakthrough; the resin is sized from DBC x load ratio |
| Residence time | H / u (bed height over superficial velocity) | the scale-up invariant together with H |
| Step yield | fraction of a component's load in a fraction | stated, not predicted, until an isotherm model exists |

The bed per batch follows from the load: `V = m_bound / (DBC x load_ratio x cycles)`. More cycles
mean a smaller column, more time and the same resin use per kg (the resin wears out per cycle).

### Resin selection

- Protein A for antibodies and Fc-fusion proteins: high selectivity, the most expensive resin;
  elution at low pH (acetate, citrate or glycine around pH 3 to 4), CIP with dilute NaOH on
  alkali-stabilised ligands (Shukla et al. 2007; general practice, ASSUMED for the pH and
  NaOH ranges; check the vendor's instructions for the actual resin).
- Ion exchange: a cation exchanger binds what is positive at the buffer's pH, an anion exchanger
  what is negative; strong exchangers (sulfonic acid, quaternary ammonium) keep their charge over
  the pH range, weak ones (carboxylic acid, tertiary amine) only near and past their pKa, and
  regenerate with less excess (Helfferich 1962, Ch 2 and 9).
- Macroporous adsorbent resins (styrene-divinylbenzene, acrylic): bind by hydrophobic
  interaction, elute with an organic solvent or a pH change; for natural products and vitamins.

### Column volumes per phase

As starting values, to be replaced by pilot data (general practice, ASSUMED; Shukla et al. 2007
describe a platform of this shape without making these figures a standard):

| Phase | CV | What it is |
|---|---|---|
| equilibrate | 3 to 5 | brings the bed to the load's pH and conductivity |
| load | from the feed | load volume / bed volume; for dilute feeds tens of CV |
| wash | 3 to 5 | displaces the unbound load; sometimes a second, more stringent wash |
| elute | 2 to 5 | the product leaves in a peak; the main cut is a part of it |
| strip / regenerate | 2 to 3 | removes what the elution left; for ion exchangers the regenerant (HCl, NaOH, NaCl) |
| CIP | 2 to 3 | NaOH (protein resins) or acid; often at lower velocity, longer contact |

Regenerant in chemical ion exchange is usually given as an amount per L of resin or as a
multiple of the stoichiometric requirement: co-current regeneration needs a larger excess than
counter-current (Helfferich 1962, Ch 9; check the resin maker's figure).

### Fraction cuts

A cut is a window of the elution, in CV from the elution's start, collected apart: the main cut
holds most of the product in the least volume. Several cuts of one elution separate homologues
(a diphosphate from a monophosphate on a cation exchanger). The eluate concentration of the
bound component follows as `yield x DBC x load_ratio / CV_cut` (g/L): a check against the
product's solubility and the next step's volume.

### Scale-up

Keep bed height and residence time (hence linear velocity) constant and grow the diameter: the
DBC and the yields then carry over from the pilot column (Carta and Jungbauer 2010, Ch 9). A
taller bed at the same residence time needs a higher velocity and raises the pressure drop;
compressible agarose beds limit both. When scale-up changes the bed height, re-measure the DBC
at the new residence time.

### Writing the step: `column:` (ADR 0083)

A step (class `Adsorbing`) carries `column:`; each phase names the step's material inlet port its
liquid comes in by and the outlet it leaves by. Buffers that share an inlet (one water feed) or an
outlet (one waste drain) may share the port; the load has an inlet of its own.

```yaml
column:
  capacity: {component: mAb, value: 35, residence_time: 4, provenance: given, source: "..."}
  load_ratio: 0.8
  cycles: 3
  bed_height: 20        # cm
  velocity: 300         # cm/h, every phase unless it gives its own
  resin: {name: protein A, lifetime: 200, bulk_density: 0.3, provenance: assumed, source: "..."}
  phases:
    - {id: equilibrate, kind: equilibrate, inlet: eq, outlet: waste, volumes: 5,
       composition: {H2O: 0.9888, Tris: 0.0024, NaCl: 0.0088}, density: 1005}
    - {id: load, kind: load, inlet: load, outlet: ft, density: 1000}
    - id: elute
      kind: elute
      inlet: el
      outlet: waste
      volumes: 5
      composition: {H2O: 0.997, AcOH: 0.003}
      density: 1000
      cuts: [{outlet: eluate, start: 1, end: 3, yields: {mAb: 0.95, HCP: 0.02}}]
    - {id: cip, kind: cip, inlet: cip, outlet: waste, volumes: 3, velocity: 150,
       composition: {H2O: 0.98, NaOH: 0.02}, density: 1020, yields: {HCP: 0.03}}
  provenance: assumed
  source: "pilot run PR-12 (DESIGN.md D-014)"
```

1. `cheme process propagate --fill` writes every buffer inlet (flow and composition) and every
   outlet; what no phase or cut takes of the load leaves with the load's flow-through. The
   balance closes by construction; `cheme validate` checks ports, components and yields
   (`cheme.process-column`) and refuses a load faster than the DBC's residence time.
2. `cheme process columns` reports the bed loaded per hour, each phase's CV, time and volume,
   the eluate's concentration, the cycle and step time, and per batch (with
   `process/recipe.yaml`) the bed volume, its diameter and the buffers.
3. In `process/recipe.yaml` an operation `{kind: column, from: <step>}` takes the step time
   (cycles x cycle time).
4. In `lca/lca.yaml` a consumable `{unit: kg, column: <step>, disposal: {...}}` takes the resin
   used up (bed loaded over its lifetime x bulk density); the buffers are ordinary `feed:` flows
   and the spent buffers `product:` flows with their treatment.

## Validation and failure handling

- A DBC without its residence time, or a load at a shorter residence time than the DBC's: the
  capacity is not known there (the model refuses it).
- Yields that sum beyond 1, or that come from a different load composition, resin or pH.
- No regeneration or CIP phase: the resin life stated does not hold without one.
- An eluate concentration above the product's solubility, or an elution pH the product does not
  survive (aggregation of antibodies at low pH; hydrolysis of esters).
- A pressure drop not checked at the scaled velocity and bed height (compressible beds).
- Buffer volumes left out of the water and waste balance: they dominate both in biologics.

## Outputs and provenance

The `column:` step with every number's source (`provenance`, `source`), the report of `cheme
process columns`, the recipe operation and the LCA consumable. Record the resin choice, the DBC
and its residence time, the cuts and their basis in `DESIGN.md`; mark every figure without a
source as ASSUMED.

## Required human judgment

Resin and vendor choice, the DBC and yields (pilot data), the cut points, the cleaning and
sanitisation regime, and the resin lifetime (validated by carry-over and performance studies in
GMP service) belong to the responsible engineer. An isotherm or breakthrough model is not part of
core yet: the column reproduces the stated performance, it does not predict it.

## References

- Carta, G. and Jungbauer, A., *Protein Chromatography: Process Development and Scale-Up*,
  Wiley-VCH 2010 (Ch 1, 7, 9).
- Helfferich, F., *Ion Exchange*, McGraw-Hill 1962 (Dover reprint 1995), Ch 1, 2 and 9.
- Shukla, A. A., Hubbard, B., Tressel, T., Guhan, S. and Low, D., "Downstream processing of
  monoclonal antibodies - application of platform approaches", *J. Chromatogr. B* 848 (2007)
  28-39, doi:10.1016/j.jchromb.2006.09.026.
- Harrison, R. G., Todd, P., Rudge, S. R. and Petrides, D. P., *Bioseparations Science and
  Engineering*, 2nd ed., Oxford University Press 2015 (chromatography chapter).
- ADR 0083 (the `column:` contract); `separation-method-selection`, `tech-bioprocessing`,
  `unit-ops-adsorption-and-drying`, `process-design`, `lca`.
- Retained as general method: the CV accounting, the sizing from DBC x load ratio, scale-up at
  constant bed height and residence time, the eluate concentration check.
- Needs review before operational use: every range marked ASSUMED (CV per phase, elution pH,
  NaOH strength, regenerant excess); take the resin's own figures from its maker.
