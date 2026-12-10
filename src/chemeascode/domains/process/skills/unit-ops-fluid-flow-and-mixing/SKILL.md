---
name: unit-ops-fluid-flow-and-mixing
description: Moving and mixing fluids - line sizing by velocity and pressure drop (liquids, gases, steam, slurries), Darcy-Weisbach and the friction factor, when two-phase flow needs a specialist, fan and compressor power estimates, agitated vessels (impeller type, power number, power per volume, scale-up) and static mixers, and what to record in the line list. Use when a line is sized or reviewed, or an agitator or mixer is chosen; pump and compressor installation are pid-design-pumps and pid-design-compressors.
---

# Fluid flow and mixing

## Purpose and when to use

Choosing a line size, checking a line's pressure drop, estimating the power of a fan or
compressor at screening level, or choosing and scaling an agitator or static mixer. Installation
around a pump or compressor on the P&ID is `pid-design-pumps` and `pid-design-compressors`;
routing lines in 3D is `pipe-routing`; pump head, NPSH available and compressor stage power along
routed lines are calculated by `cheme datasheets fill` (`datasheets`). This skill gives the
criteria those inputs need, not a second calculation.

## Required inputs and missing inputs

Per line: design and normal mass flow, phase (and vapour fraction if two-phase), density,
viscosity, pressure and temperature, solids content and particle size for a slurry, the length
and fittings or a routed pipe. Per agitated vessel: duty (blending, solids suspension, gas
dispersion, liquid-liquid dispersion, heat transfer), liquid volume and height, viscosity, solids
density, size and loading, gas rate. Ask for what is missing; a line or agitator sized without its
duty stated is not reviewable.

## Workflow and tools

Engineering guidance; the calculation in core is the line loss inside `cheme datasheets fill`
(Darcy-Weisbach with Colebrook along routed pipes, `datasheets`).

**Pressure drop.** Darcy-Weisbach: `dp = f (L/D) rho v^2 / 2`, with `f` the Darcy factor;
fittings add `K rho v^2 / 2` or an equivalent length. Laminar (Re below about 2000) `f = 64/Re`;
turbulent from Colebrook's implicit equation or an explicit fit such as Swamee-Jain or Churchill.
Commercial steel roughness is about 0.045 mm (Moody 1944). The Fanning factor is a quarter of the
Darcy factor: the most common error when a correlation is taken from another book. For a gas, the
incompressible equation with inlet density is acceptable while the drop is under about 10 % of
inlet pressure, with the mean density up to about 40 %; beyond that integrate isothermal or
adiabatic compressible flow and check for choked flow (Crane, *Flow of Fluids*, TP-410).

**Line sizing.** Pick the smallest standard size that meets both a velocity window and a
pressure-drop budget, then check the drop against what the pump, compressor or available head can
give. Starting values, general practice (compare Towler and Sinnott, *Chemical Engineering
Design*, 2nd ed., Elsevier 2013, pipe sizing; ASSUMED where a project has its own basis):

- Liquids: pump discharge 1 to 3 m/s, about 0.1 to 0.5 bar per 100 m; pump suction 0.3 to 1.5
  m/s and the lowest drop the layout allows (volatile or near-boiling liquids at the low end, as
  every kPa comes off NPSH available); gravity lines 0.3 to 1 m/s, sized so they do not run full
  where vapour must vent back.
- Gases: roughly 10 to 30 m/s at moderate pressure, lower for vacuum where drop dominates; budget
  the drop as a fraction of absolute pressure (project criterion) rather than in bar.
- Steam: saturated about 20 to 40 m/s, superheated about 30 to 60 m/s; condensate return lines
  carry flash steam and are sized as two-phase (`utility-steam-and-condensate`).
- Slurries: above the deposition velocity with margin, typically 1.5 to 3 m/s; Durand's limit
  `V = F_L sqrt(2 g D (s - 1))` with `F_L` about 0.4 to 1.5 from particle size and concentration
  (Durand 1953). Too fast erodes. Avoid dead legs, use long-radius bends, give flush connections,
  and slope lines to drain.
- Upper limits: erosion and noise. API RP 14E's erosional velocity `V_e = C / sqrt(rho_m)` is
  about `122 / sqrt(rho)` in m/s with rho in kg/m3 for C = 100 in its US units; it is a
  screening limit for clean service, lower with sand. Oxygen and other special services have
  their own velocity limits (project standard; `process-safety`).

**Two-phase flow.** Do not size a two-phase line with single-phase velocity rules. Establish the
regime from a flow-pattern map (Baker 1954; Mandhane et al. 1974; Taitel and Dukler 1976): slug
flow loads supports and upsets downstream vessels, and a riser can slug where the horizontal run
does not. Lockhart-Martinelli (1949) or a homogeneous model give a screening drop only. Flashing
liquid downstream of a control valve or let-down, condensate return and reboiler return lines are
two-phase even when the stream table shows one phase at the source. Flag for a specialist
calculation rather than signing off.

**NPSH.** NPSH available must exceed the pump's NPSH required with a margin; ANSI/HI 9.6.1 gives
margin ratios by service. Suction line losses and the liquid's vapour pressure at the highest
temperature drive it. `cheme datasheets fill` computes NPSH available; the arrangement around the
pump is `pid-design-pumps`.

**Gas movers at screening level.** Fans and blowers: `P = Q dp / eta`, with eta about 0.6 to 0.8
(ASSUMED). Compressors: adiabatic (isentropic) work
`w = (k/(k-1)) Z R T1 / M ((p2/p1)^((k-1)/k) - 1)` divided by an isentropic efficiency of about
0.7 to 0.85; a stage ratio of about 3 to 4 keeps the discharge temperature acceptable, so higher
overall ratios need stages and intercoolers (Towler and Sinnott, compressors; ASSUMED).
`cheme datasheets fill` does the stage and intercooler calculation from the flowsheet; use these
only to check its order of magnitude. Fan, blower and compressor are often told apart by
pressure ratio (about 1.1 and 1.2 as boundaries, general practice).

**Agitated vessels.**

- Impeller choice: axial flow (pitched-blade turbine, hydrofoil) for blending and solids
  suspension; radial (Rushton disc turbine) for gas dispersion and high shear; close-clearance
  anchors and helical ribbons for viscous liquids where turbulent impellers only stir a cavern.
  Standard geometry: four wall baffles of about T/10 to T/12 width in turbulent service (none in
  viscous laminar service), impeller diameter D about 0.3 to 0.5 T, off-bottom clearance about
  T/4 to T/3 (Paul, Atiemo-Obeng and Kresta, *Handbook of Industrial Mixing*, Wiley 2004).
- Power: `P = Np rho N^3 D^5`, `Re = rho N D^2 / mu`. In turbulent flow (Re above about 10^4)
  Np is constant for a given impeller and geometry: about 5 for a Rushton turbine, about 1.2 to
  1.7 for a 45 degree pitched-blade turbine, about 0.3 for hydrofoils (Rushton, Costich and
  Everett 1950; Handbook of Industrial Mixing). In laminar flow `Np Re` is constant. Gas lowers
  the power drawn (a Rushton turbine can lose half), so size the motor on ungassed power and
  check flooding at the design gas rate.
- Power per volume, general practice for a first estimate (ASSUMED): gentle blending about 0.1
  to 0.3 kW/m3, solids suspension and liquid-liquid dispersion about 0.5 to 1.5 kW/m3, gas
  dispersion and fermenters about 1 to 3 kW/m3 or more. Prefer a duty correlation where one
  exists: just-suspended speed from Zwietering (1958) for solids; turbulent blend time from
  Grenville's correlation (Handbook of Industrial Mixing, Ch 9) for blending.
- Scale-up with geometric similarity: equal P/V for dispersion and mass transfer
  (`N` falls as `D^-2/3`, tip speed and blend time rise); equal tip speed for shear-sensitive
  products (P/V falls); equal blend time is rarely affordable (P/V rises with `D^2`). Name the
  criterion and what it gives up. Heat transfer area per volume falls with scale: check the
  jacket separately (`unit-ops-heat-transfer`).

**Static mixers.** For continuous blending or dispersion in a line without moving parts. Size
from the vendor's pressure-drop factor (a multiple of the empty pipe's drop) and the number of
elements for the required uniformity: turbulent flow needs few elements, laminar flow many,
because laminar mixing works by repeated splitting and folding. State the target coefficient of
variation and the injection point; a side injection into laminar flow needs more length than a
centred one (general practice, ASSUMED).

## Validation and failure handling

Questions for a design: a line sized by velocity only with no drop checked against the available
head; Fanning and Darcy factors mixed; a gas line with a drop above about 10 % of inlet pressure
computed as incompressible; a slurry line below deposition velocity or with dead legs; a two-phase
line sized as liquid or as gas; a pump suction sized like a discharge; an agitator with no stated
duty, no baffles in turbulent service, or a motor sized on gassed power; scale-up with no named
criterion. Say which input is missing instead of guessing it.

## Outputs and provenance

Record in `piping/line-list.yaml` the `nominal_diameter`, `pressure_class`, `fluid` and
`insulation` (their shared-format names when the list's header is `schema: pac/line-list/...`:
skill `lists-sync`); the schema has no sizing fields, so put the basis in the line's `notes` (design
flow, phase, velocity, drop per 100 m, the criterion used and whether it is ASSUMED), and keep the
project's velocity and drop criteria once in `DESIGN.md` so every line cites the same basis. A
size change goes through `lists-sync` so the P&ID and the list agree. Agitator choice (impeller
type, D/T, speed, power, Np basis, scale-up criterion) goes on the vessel's datasheet
(`datasheets`) with its source.

## Required human judgment

Project velocity and drop criteria, the final size against cost and layout, any two-phase or
surge-prone line, erosion allowances, agitator selection and scale-up from pilot data, and every
vendor-sized item (static mixer, compressor, agitator drive).

## References

- Darcy-Weisbach and Colebrook; Moody, L. F., "Friction factors for pipe flow", *Trans. ASME*
  66 (1944) 671; Swamee and Jain, *J. Hydraulics Div. ASCE* 102 (1976); Churchill, *Chem. Eng.*
  84 (1977).
- Crane Co., *Flow of Fluids Through Valves, Fittings and Pipe*, Technical Paper 410.
- Towler, G., Sinnott, R., *Chemical Engineering Design*, 2nd ed., Elsevier 2013 (pipe sizing,
  compressors).
- API RP 14E, *Design and Installation of Offshore Production Platform Piping Systems*
  (erosional velocity).
- Durand, R., basic relationships of the transportation of solids in pipes, Proc. Minnesota
  Int. Hydraulics Convention (1953).
- Baker, O., *Oil Gas J.* 53 (1954); Mandhane, Gregory and Aziz, *Int. J. Multiphase Flow* 1
  (1974); Taitel and Dukler, *AIChE J.* 22 (1976); Lockhart and Martinelli, *Chem. Eng. Prog.* 45
  (1949).
- ANSI/HI 9.6.1, *Rotodynamic Pumps Guideline for NPSH Margin*.
- Paul, E. L., Atiemo-Obeng, V. A., Kresta, S. M. (eds.), *Handbook of Industrial Mixing*,
  Wiley 2004; Rushton, Costich and Everett, *Chem. Eng. Prog.* 46 (1950); Zwietering, *Chem.
  Eng. Sci.* 8 (1958).
- Related skills: `pid-design-pumps`, `pid-design-compressors`, `pipe-routing`, `datasheets`,
  `lists-sync`, `unit-ops-heat-transfer`, `unit-ops-reactors`, `utility-steam-and-condensate`,
  `process-safety`.
- Retained as general method: Darcy-Weisbach, compressibility thresholds, regime-map approach,
  impeller classes, power-number relation, scale-up criteria.
- Checked in review against the standard relations: Darcy versus Fanning, the 10 % / 40 % gas
  compressibility rule, the SI form of the API RP 14E limit (C = 100 gives about 122/sqrt(rho)),
  the form of Durand's limit, the adiabatic work expression, the fan/blower/compressor ratio
  boundaries and the scale-up exponents.
- Needs review before operational use: every velocity and drop window, the Durand factor range,
  Np values, P/V ranges, efficiencies and stage ratios above; stated from general knowledge in
  our own words and to be checked against the cited sources and the project basis.
