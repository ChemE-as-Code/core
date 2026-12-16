# 0117. The module type package is declared in `mtp.yaml`, and core writes the manifest itself

- **Status:** Accepted
- **Date:** 2026-12-16

## Context

A Module Type Package (MTP — VDI/VDE/NAMUR 2658, now IEC 63280) describes what a process
equipment assembly offers an orchestration layer: its **services** with their procedures and
parameters, its **process values**, its alarms, its HMI pictures, and the OPC UA items each of
them is read and written through. It is the file a module vendor hands to the plant that
integrates the module.

A plant in this repository already holds almost all of that, in machine-readable form:

| MTP needs | the plant already has |
|---|---|
| a service's procedure, its state machine | `control/sequences.yaml`: a sequence per mode, with permissives, steps, entry and completion conditions, timeouts, abort and reset |
| service parameters | the sequences' `setpoint` actions and the loops' `targets` |
| process values | `control/loops.yaml` measurements and final elements, and the instrument list |
| alarms | the loops' `alarms` and the interlocks of `control/cause-effect.yaml` |
| the tags each is addressed by | the equipment and instrument lists |
| what the services are *for* | `process/recipe.yaml` unit procedures |

None of it leaves the repository in a form an orchestration layer can read, so whoever writes the
module type package types it again, from drawings and registers, by hand. That retyping is where
the errors are, and it is the thing this repository exists to remove.

Three questions had to be settled.

**Who writes the manifest.** MTPPy2.0 (TU Dresden, Process-to-Order group, MIT) is the reference
implementation of MTP 2.0, and it has an `MTPGenerator`. But that generator builds the manifest
from a **live PEA**: for every data item it reads the OPC UA node id off a bound communication
object (`data_item.comm_obj._node_id.nodeid.Identifier`), so it needs a constructed PEA with an
`asyncua` server behind it. Core has no PEA, no server and no `asyncua`, and growing them to
serialise a file would be the wrong dependency in the wrong place — core is a design tool, and
running an OPC UA service is a runtime concern that belongs to the plant. What MTPPy2.0 offers in
the other direction fits exactly: `RMTPPea.load_requirements` builds a PEA **from** a manifest.
So the hand-over has a natural shape — core emits the requirements MTP, MTPPy2.0 instantiates the
module from it — and core has to write the manifest itself.

**Derived or declared.** Everything else in this repository is derived where it can be: the
layout model, the take-off, the stream table. An MTP is different in kind. It is an *interface
contract* with another organisation's software: once a module is integrated, its service names,
parameter names and node identifiers are what the orchestration layer is written against. An
interface that renames itself because a loop was retagged, or that gains a service because
somebody added a sequence, is not a contract. The derivation is still worth having — but as a
*proposal* a person accepts, not as an output.

**What a "module" is.** MTP is a package for a module **type**, instantiated per module. A plant
with nine identical fermenters has one type and nine instances, which must not become nine
near-identical declarations maintained in parallel.

## Decision

**1. `mtp.yaml` declares the automation interface.** A new optional document, `kind: mtp`, with
two parts:

- `typical:` — module **types**. Each names its services (each with procedures, procedure
  parameters, report values), its process values, its alarms and the identification attributes of
  the type (manufacturer, product, version, revision). This is the MTP's own content.
- `instances:` — the plant's modules, each naming its `typical`, its equipment tags, and the OPC
  UA endpoint and node identifiers its items are addressed through. An instance may override an
  attribute of its type; it may not add a service, because then it is a different type.

Every service, process value and alarm carries `from:` — the plant item it answers to (a
sequence, a loop, an instrument, an interlock) — and `provenance:`, as every other declared value
in this repository does. `from:` is what validation checks and what `propose` fills; it is not
what `build` reads.

**2. `cheme mtp propose` proposes, and writes nothing.** It reads `control/sequences.yaml`,
`control/loops.yaml`, `control/cause-effect.yaml`, the lists and `process/recipe.yaml`, and
prints the `mtp.yaml` entries they support, each with the evidence for it: a service per
sequence, its procedures per mode, its parameters from the sequence's setpoints and the loops'
targets, a process value per measurement and final element, an alarm per loop alarm and per
interlock the module's own tags appear in. It never edits `mtp.yaml`; a person accepts what is
right and says why for what is not.

**3. `cheme mtp build` writes the container from `mtp.yaml` alone.** The output is the
AutomationML container the standard defines: a ZIP holding `manifest.aml` (CAEX 3.0, the
instance hierarchies the MTP specification names), `_rels/.rels` and `[Content_Types].xml`.
Core writes all three from the published format, with the standard library and nothing else, so
`cheme mtp build` works in every environment `cheme` works in. The CAEX schema itself is not
shipped inside the container: it is a third-party document, and core does not redistribute it.

**4. Validation checks the declaration against the plant, and never silently against it.**
`cheme.mtp-*` findings report a service whose sequence is gone, a process value whose instrument
is gone, an instance whose equipment tag is unknown, a node identifier declared twice, a
`typical` nobody instantiates, and a `basis:` entry whose revision moved since the declaration
was made (the same staleness rule the control register uses). A difference between the
declaration and what `propose` would propose today is **not** an error: an interface is allowed
to be deliberately narrower than the plant. It is an info, naming the difference.

**5. MTPPy2.0 is an optional extra, never a dependency.** `pip install chemeascode[mtp]` pins
`MTPPy2.0>=0.5.1`, which requires Python 3.13 or newer — above core's own floor, which is one
more reason it cannot be a hard dependency. The extra buys one thing: `cheme mtp build --verify`
reads the written container back with MTPPy2.0's own reader and reports what it understood —
services, procedures, parameters, process values — so the check that the hand-over works is run
by the software that will receive it, not by us. Without the extra, `--verify` says what to
install and exits without a verdict. No core code path imports `mtppy`.

## Consequences

- Positive: the automation interface of a plant becomes a reviewed, versioned document in the
  same repository as the P&IDs and the control register it answers to, and the hand-over to an
  orchestration layer is a file, not a retyping.
- Positive: `propose` carries the evidence, so the gap between what a plant supports and what its
  modules expose is visible and has to be argued for rather than drifting.
- Positive: core writing the manifest keeps `cheme` free of an OPC UA stack and of a Python floor
  it does not otherwise need, and keeps the MTP path working wherever `cheme` runs.
- Positive: the round-trip check runs in the consuming implementation, which is the only test
  that means anything about interoperability.
- Negative: the manifest writer is ours, so it tracks the MTP specification by hand. A revision
  of the standard is a change to our writer, where a dependency would have brought it with an
  upgrade. The round-trip check against MTPPy2.0 is the mitigation, not a proof.
- Negative: `typical:` and `instances:` are a second place where a module's tags appear, beside
  the equipment list. Validation ties them together, but a reviewer still has two documents to
  read.
- Negative: declaring rather than deriving means an `mtp.yaml` can be out of date with a plant
  that moved on, and only an info says so. That is the deliberate cost of a contract.
- Known limitations: HMI pictures are not written (MTP's picture hierarchy is emitted empty);
  the services' state machines are written as procedures and parameters, not as a transition
  model, so what `control/sequences.yaml` says about entry and completion conditions does not
  reach the file yet; no MTP is read back into a plant (core writes, it does not import).

## Evidence

- Implements core#562.
- `src/chemeascode/domains/control/mtp/` (the model, the proposal, the writer),
  `docs/framework/mtp.md`, `src/chemeascode/domains/control/skills/mtp/SKILL.md`,
  `tests/test_mtp.py`, `examples/control-mtp/`.
- MTPPy2.0 0.5.1 (MIT), `mtppy/pea/mtp_generator/mtp_generator.py` and
  `mtppy/pea/rmtp_pea.py`, read on 2026-12-16 for the facts in the Context.
