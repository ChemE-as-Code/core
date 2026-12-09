---
name: aqueous-speciation
description: Screen aqueous acid-base chemistry with `cheme chemistry speciation` - pH, species fractions, buffer capacity and the acid or base demand of a neutralisation or salt formation (Tris·HCl, phosphates, cyanide at cyanidation pH, ammonium, carbonate, acetate, citrate) from the charge balance with sourced pK data and Davies activities; when a qualified Pitzer system (HCl-H2O, NaCl-H2O) is needed and when to refuse. Use whenever a design depends on a pH, a charge state, a buffer or an acid or base consumption.
---

# Aqueous speciation

## Purpose and when to use

Answers "what is the pH, in which form is the acid or base, how much acid or base does it
take" for dilute aqueous solutions, from one deterministic function
(`chemeascode.domains.chemistry.speciation.speciate`) that `cheme chemistry speciation` wraps.
Typical uses:

- **Salt formation and neutralisation.** The HCl demand to make Tris·HCl from Tris and the pH
  of the end point; the NaOH demand to bring phosphoric acid to pH 7; the acid to neutralise an
  ammonia scrubber liquor.
- **Buffers.** The pH of a Tris, phosphate, carbonate, acetate or citrate buffer and its buffer
  capacity (how much acid or base it absorbs per pH unit) for a pH-controlled fermentation.
- **Charge states.** The fraction of HCN against CN- at cyanidation pH (HCN is volatile and
  toxic: below pH 9.2 most cyanide is HCN), the phosphate forms an ion exchanger sees, NH3
  against NH4+ for stripping.

It is a screening method. It does not replace measured data in a design basis, and it does not
model concentrated electrolytes, gas exchange, solids or metal complexes.

## Required inputs and missing inputs

- The composition as reagents in **mol per kg of water** (molality): `cheme chemistry
  speciation --list` prints the reagents (HCl, NaOH, Tris, Tris-HCl, H3PO4, NaH2PO4, Na2HPO4,
  NaCN, NH3, NH4Cl, CO2, NaHCO3, Na2CO3, citric acid, ...) and the acid-base systems with their
  pK. For dilute solutions mol/L and mol/kg differ by under 1 %; say which one the source gave.
- The temperature (0-50 C).
- For a demand: the end point, either a target pH or the salt (`SYSTEM:FORM`, e.g.
  `tris:TrisH+`), and the titrant if not HCl or NaOH.

If a substance is not in `acid_base.yml`, do not substitute a similar one. Ask for its pK
(with source, temperature and ionic strength) or report that the speciation is not covered.

## Workflow and tools

```bash
cheme chemistry speciation --list
# Tris base to its 1:1 hydrochloride: HCl demand and the end-point pH
cheme chemistry speciation -a Tris=0.1 --salt tris:TrisH+
# phosphoric acid neutralised to pH 7 with NaOH, at 37 C
cheme chemistry speciation -a H3PO4=0.05 --target-ph 7 --temperature 37 --temperature-unit °C
# HCN / CN- at a given pH and ionic strength (no charge balance)
cheme chemistry speciation --system cyanide --ph 10.5 --ionic-strength 0.05
cheme chemistry speciation -a NaCN=0.01 -a NaOH=0.001 --json
```

1. Write the composition as reagents; a salt is its own reagent (Tris-HCl) or base plus acid
   (Tris + HCl), which gives the same state.
2. Run the command; read the pH (activity basis), the fractions per system, the apparent pK'
   at the solution's ionic strength, the buffer capacity and, if asked, the demand.
3. For an acid or base consumption in the flowsheet, the demand is mol of titrant per kg of
   water: multiply by the water flow, and record it as `calculated` with the command as source.
4. When the ionic strength is above 0.5 mol/kg (refused) and the electrolyte is HCl or NaCl,
   use the qualified Pitzer systems: `cheme process electrolyte --system HCl-H2O --molality M
   --temperature 298.15 --pressure 101.325 --pressure-unit kPa(a)` (25 C, up to 5 mol/kg) or
   `--system NaCl-H2O` (0-100 C, up to 6 mol/kg). They give activity and osmotic coefficients
   of the single electrolyte, not a speciation of a mixture.

Conventions to state when reporting:

- pH is `-log10 a(H+)` with Davies single-ion activity coefficients; `-log10 m(H+)` is printed
  beside it. The 50 % point of a step is at the apparent pK' = pK + log10(gamma_base /
  gamma_acid), not at the thermodynamic pK (e.g. HCN 9.21 at I = 0, about 9.10 at I = 0.1).
- The pK are thermodynamic (I = 0) at 25 C (Goldberg, Kishore and Lennen 2002; HCN Izatt et
  al. 1962), carried in temperature by van 't Hoff with the sourced enthalpy and heat capacity.

## Validation and failure handling

Refusals exit 3 with a rule id and a hint; report them, do not work around them:

- `cheme.chemistry-speciation-ionic-strength`: above 0.5 mol/kg, the Davies equation's usual
  limit (Stumm and Morgan 1996). Concentrated acids, brines, fermentation media with much salt:
  measured data or a Pitzer system.
- `-range`: outside 0-50 C; no pH between -2 and 16 balances the charges.
- `-unknown`: a reagent or system not in `acid_base.yml`.
- `-end-point`: a target pH not reached inside the validity range, a salt already present,
  both a pH and a salt given.
- `-titrant`: an acid where a base is needed, or a titrant that is not a strong acid or base.

The method reproduces the IUPAC standard buffers (phosphate 6.865 and 7.413, borax 9.180,
carbonate 10.012 at 25 C) within 0.02 (`tests/test_speciation.py`). Expect a few hundredths of
a pH unit against a measured pH, more in a medium of high ionic strength or with organic
solvent. A pH from it is not a measured pH for a specification.

For flowsheet components that are ions, give `charge:` in `process/materials.yaml` (`NH4+`
charge 1, formula NH4). `cheme validate` then checks the charge balance of every reaction
(`cheme.reaction-charge-balance`) and of every reactive block or step (a `charge ... kmol/h
in, ... out` imbalance). A component without `charge:` is neutral.

## Outputs and provenance

`--json` returns the full result: pH, `p_mH`, pKw, ionic strength, activity coefficients and
Davies slope A, the strong ions, per system its total, fractions, molalities, pK at T and
apparent pK', the buffer capacity (full and at fixed activity coefficients), the charge
residual, the demand, the data version (`acid_base.yml` `meta.version`), the sources of every
constant used, the assumptions and the limitations. Record the command, the data version and
the sources with any value taken into a plant file.

## Required human judgment

- Whether a screening pH is good enough for the decision, or a measurement is required
  (product specifications, corrosion limits, effluent consents).
- Whether gas exchange matters: CO2 uptake or loss, NH3 stripping and HCN evolution are not
  modelled; an open tank is not a closed system.
- Whether ion pairing, metal complexes (cyanide with Cu, Zn, Fe; phosphate with Ca, Mg) or
  precipitation change the answer; the method has none.
- Polyphosphates and pyrophosphate are not orthophosphate: their hydrolysis and pKs are
  outside the data.
- The choice of titrant and the dosing control (local pH excursions, heat of neutralisation).

## References

- R. N. Goldberg, N. Kishore and R. M. Lennen, Thermodynamic quantities for the ionization
  reactions of buffers, J. Phys. Chem. Ref. Data 31 (2002) 231-370.
- C. W. Davies, Ion Association, Butterworths, 1962; W. Stumm and J. J. Morgan, Aquatic
  Chemistry, 3rd ed., Wiley, 1996, Table 3.3 (validity of activity coefficient equations).
- R. P. Buck et al., Measurement of pH. Definition, standards and procedures (IUPAC
  Recommendations 2002), Pure Appl. Chem. 74 (2002) 2169-2200.
- R. M. Izatt et al., Inorg. Chem. 1 (1962) 828 (HCN); K. S. Pitzer and G. Mayorga, J. Phys.
  Chem. 77 (1973) 2300 (HCl Pitzer parameters); W. J. Hamer and Y.-C. Wu, J. Phys. Chem. Ref.
  Data 1 (1972) 1047.
- `src/chemeascode/domains/chemistry/acid_base.yml`, ADR 0084, skill
  `thermodynamic-model-selection` (electrolyte route).
