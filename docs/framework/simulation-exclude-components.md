# Leaving trace components out of a simulation

Decision: [ADR 0114](../adr/0114-leaving-trace-components-out-of-a-simulation.md).

```yaml
# process/simulation.yaml
exclude_components:
  - component: H2O
    reason: "4 ppm mole trace from C-301's drying; takes no part in cracking (D-012)"
```

The component is left out of the **simulated** component set only. The flowsheet keeps it, with
every stream composition and flow; `cheme process simulate --fill` writes no composition value
for it (not a zero). Use it for a boundary trace that makes a per-component refusal fire, for
example `cheme.process-sim-electrolyte` on 4 ppm of water carried with HCl. Do not edit a design
value (a recovery, a split) to make the translation pass.

- **A reason is required** (10 characters or more). A bare list of ids is a schema error.
- **Guard rail:** a component above a mole fraction of `EXCLUDE_LIMIT = 1e-4` in any feed of the
  simulated part, or in any stream it calculates that has a composition in the flowsheet (tear
  streams included: a trace can concentrate in a recycle), is refused
  (`cheme.process-sim-exclude-refused`): it is a participant. So is a component a unit's
  specification names (reaction, key component, recovery, a Gibbs reactor's species) and an id
  not in `process/materials.yaml`. The reason must also address phase behaviour and the energy
  of the simulated part: a mole fraction does not bound them. Narrow `exclude:` or keep the refusal.
- **Visible:** each exclusion is a `cheme.process-sim-exclude-component` warning with the
  component's largest mole fraction in the simulated feeds, the stream, the mass flow (kg/h and
  share) left unsimulated, and the reason.
- **Mass balance:** the simulated feed keeps the flowsheet's flow of every other component; the
  excluded mass is removed, not redistributed. The simulated subset's flows therefore sum to
  the flowsheet's minus the reported amount, and an outlet that carries the component in the
  flowsheet lacks it in the simulated values by the amount it would have carried.
- DWSIM and IDAES only; Aspen Plus and worker simulations refuse the key.
