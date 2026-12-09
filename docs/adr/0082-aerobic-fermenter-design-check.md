# 0082. An aerobic `fermenter:` design check: black-box stoichiometry, OUR, required kLa, air, gassed power and metabolic heat

- **Status:** Accepted
- **Date:** 2026-12-09

## Context

Core had no growth or product stoichiometry beyond conversion reactions, no OUR, OTR or kLa,
no aeration rate or gassed power, no metabolic heat and no vent water (core#449). For aerobic
fermentations such as vitamin B12 (`cyanocobalamin-1` of the process library: about 16 x 120 m3
fed-batch fermenters, about 190 h, DO staged from 8-10 % down to below 2 %) the aeration and
agitation electricity is the largest LCA lever and was assumed from a kW/m3 rule. ADR 0081 made
biomass a lump with a per-C-mol formula, so an element balance can now close a growth reaction.

Options considered for where the fermenter lives:

- (a) a new `reactor: fermenter` value of the `Reacting` literal, solved by
  `cheme process propagate`. Every reactor value is an outlet model propagate must solve; a
  fermenter at concept level has no kinetics to integrate, and its outlets (broth, off-gas) are
  already what the step's conversion reactions give. Adding a reactor value that propagate
  cannot solve, or a second balance that competes with the reactions, would be worse than none.
- (b) a snapshot JSON read by a command (as ADR 0079): no link to the components and formulas of
  `process/materials.yaml`, so no element balance.
- (c) an optional `fermenter:` key on a block or step, like `column:` (ADR 0083), read by a
  report command that uses the plant's components and formulas, beside whatever balance the
  step already has.

## Decision

cheme-as-code adds (c): an optional `fermenter:` (schema `Fermenter` in
`domains/process/schema.py`, through a `Fermenting` mixin on `Block` and `Step`; existing files
stay valid and a node without it dumps as before). It is a design check: it writes no streams.

Inputs: `mode` (batch, fed-batch), `duration` (h), `volume` (initial, final m3), `temperature`
(K), `pressure` (head space, kPa(a)), `components` (substrate, biomass, nitrogen, optional
product; O2, CO2, H2O by default ids), `biomass` (initial, final kg dry cells/m3), `titre`,
`yields` (Y_x/s, Y_p/s, maintenance m_s, with provenance), an optional growth `profile` of
(h, share) segments, `trace_elements`, `oxygen` (DO limit as `critical` mol/m3 or `saturation`
share of air saturation, inlet O2 `fraction`, `solubility_factor`), a declared `kla` with its
source, `air` (`vvm` or `transfer_efficiency`; compressor `discharge_pressure` and
`efficiency`), `agitation` (gassed shaft `power` or `power_per_volume`, `drive_efficiency`) and
`cooling` (`ua`, `delta_t`).

`domains/process/fermenter.py` computes per batch:

- substrate = G / Y_x/s + P / Y_p/s + m_s integral(X V dt) (Pirt, S. J. (1965) Proc. R. Soc.
  Lond. B 163, 224-231); the growth-and-product part and the maintenance part (substrate
  oxidised to CO2 and water) each closed by a C, H, O, N balance for the nitrogen source, O2,
  CO2 and water, the biomass ash-free (ADR 0081). Refused: carbon appearing, O2 released,
  nitrogen released, or an element beyond C, H, O, N that `trace_elements` does not name;
- OUR, CER and RQ per profile segment (constant rate of growth within a segment, maintenance at
  the biomass present, broth volume growing with the growth share), peak and mean;
- C* = f H(T) y_O2 (P - p_w) with H for O2 in water 1.3e-5 mol/(m3 Pa) at 298.15 K and
  d ln H / d(1/T) = 1500 K (Sander 2023 compilation, henrys-law.org, the values of Rettich et
  al. 2000 and Burkholder et al. 2019), refused outside 274-328 K (the range Rettich, Battino
  and Wilhelm 2000 measured) and outside 50-1000 kPa(a) (ASSUMED); p_w from the water
  component's Antoine vapour pressure, else IAPWS-95 (`chemicals`, props extra);
- the required kLa = OUR / (C*_out - C_min) at both ends of every profile segment (a fed-batch
  segment's OUR per m3 is highest at its start; with a fixed air rate the most kmol/h of O2 gives
  the lowest C*_out), the largest of them; C*_out at the outlet gas's O2 fraction (gas well mixed,
  conservative, ASSUMED), against the declared kLa; the air (vvm on the final volume,
  or the uptake over the transfer efficiency), outlet gas saturated with water at the broth
  temperature (vent water), compressor electricity from the ideal-gas isentropic work with
  heat capacity ratio 1.4;
- metabolic heat 460 kJ per mol O2 (Cooney, Wang and Mateles (1969) Biotechnol. Bioeng. 11(3),
  269-281, doi:10.1002/bit.260110302; Doran 2013, Ch. 5) plus the agitator's shaft power, peak
  duty against UA dT; the evaporation into the vent is not credited (on the safe side);
- the electricity per batch (agitation at the shaft or over the drive efficiency, compressor)
  and per kg product.

`cheme process fermenter [NODE] [--json]` reports it. Findings `cheme.process-fermenter-unsolved`
(a refused balance), `-range` (T or P outside the stated range: C* and kLa refused), `-oxygen`
(required kLa above the declared one; air carrying less O2 than the uptake; no kLa declared,
info), `-heat` (peak duty above UA dT; no cooling declared, info), `-note` (info). Exit 1 on an
error.

Reaction evidence (`chemistry/evidence.py`) gets an optional `bio:` on an observation
(`organism`, `mode`, `titre`, `productivity`, `yield_xs`, `yield_ps`, `duration`, `scale`,
`medium`) so strains and routes can be compared; its numbers are `Value`s with units, checked
as the other evidence values.

No kLa correlation is built in: van 't Riet (1979) and similar correlations are not shipped
until their constants and validity range are verified against the source; the kLa is an input
with its source.

## Consequences

- Positive: a library entry calculates OUR, the required kLa, the air, the gassed P/V, the heat
  duty and the electricity per batch from stated yields instead of a kW/m3 rule, and is told
  when O2 transfer or heat removal limit. The worked example `examples/process-fermenter`
  (B12-like, every yield and vessel figure a labelled FIXTURE) and `tests/test_fermenter.py`
  (hand calculations) show it.
- Positive: existing plant repositories are unchanged (optional fields).
- Negative: yields, titre, kLa and the growth profile are stated, not predicted: the balance
  closes by construction for any consistent inputs.
- Known limitations and follow-ups: growth and product kinetics (Monod, Luedeking-Piret) as rate
  laws on the semi-batch integrator with dosing (ADR 0074/0075); kLa and gassed-power
  correlations (van 't Riet 1979; Michel-Miller) with their ranges; hydrostatic head and
  plug-flow gas (log-mean driving force); CO2 inhibition and stripping; carbon from complex
  media (CSL, molasses) in the balance; Del-factor sterilisation; foam. Editing `schema.py`
  changes the generator fingerprint: the example sheets are rebuilt.

## Evidence

- core#449; ADR 0081 (lumps), 0083 (the `column:` pattern).
- `src/chemeascode/domains/process/fermenter.py`, `schema.py` (`Fermenter`),
  `src/chemeascode/domains/chemistry/evidence.py` (`Bioprocess`),
  `src/chemeascode/interfaces/cli/process.py` (`process fermenter`).
- `tests/test_fermenter.py`; `examples/process-fermenter`; skill `tech-bioprocessing`.
