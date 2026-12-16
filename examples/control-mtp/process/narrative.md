---
schema: cheme/narrative/v1
sections:
  - id: dosing
    title: Caustic dosing module
    equipment: [T-201, P-201]
    modes: [normal, startup]
    loops: [FIC-201, LIC-202]
    sequences: [SEQ-DOSE, SEQ-REFILL]
    interlocks: [I-01]
---

# Process narrative

## dosing Caustic dosing module

Caustic is held in the day tank T-201 and dosed by the metering pump P-201 at the rate the
recipe asks for. The flow loop FIC-201 takes its setpoint from the dosing sequence; the level
loop LIC-202 refills the tank between batches. The pump stops on low-low level in the tank
(I-01), because running it dry damages it and the dose would be wrong anyway.

The module is the extent of one Module Type Package: an orchestration layer starts the dose and
reads back what was dosed, and does not operate the pump or the loops itself. What that
interface is, exactly, is declared in `control/mtp.yaml`.
