---
name: mtp
description: Declare the automation interface of the plant's modules as Module Type Packages in control/mtp.yaml (VDI/VDE/NAMUR 2658, IEC 63280) - services with their procedures and parameters, process values, alarms, the OPC UA endpoint and node identifiers - proposed from the control register with cheme mtp propose, written as the .mtp container with cheme mtp build, and read back by MTPPy2.0 with --verify. Use when a module is to be handed to an orchestration layer or a process-orchestration layer asks what the plant offers, or when cheme.mtp-* findings appear.
---

# Module type packages

## Purpose and when to use

A Module Type Package is what a module's supplier hands to the plant that integrates it: the
services an orchestration layer may start, the process values it may read, the alarms it will
see, and the OPC UA items each of them lives at. Use this when a skid, a dosing module or a
fermenter is to be operated by something other than its own panel — or when somebody asks "what
does this module offer?" and the answer is currently in three registers and a person's head.

It is **not** a control-design task: the loops, sequences and interlocks are designed first
(skills `control-loops`, `control-sequences`, `control-safeguarding-and-interlocks`). This takes
that design and decides what of it crosses the boundary.

## Required inputs and missing inputs

- `control/sequences.yaml` and `control/loops.yaml`: nothing can be proposed without them.
- `process/narrative.md` sections: they say where one module ends and the next begins. Without
  them `propose` offers one type for the whole plant and says so — write the sections first, it
  is the better fix.
- `control/cause-effect.yaml` and the instrument and equipment lists, for the alarms and the
  tags.
- What only people decide, and `propose` marks `TBD`: the supplier's manufacturer, product and
  version; the OPC UA endpoint and namespace URI; and above all **which** of what the plant
  supports belongs on the interface.

## Workflow and tools

1. **Propose.** `cheme mtp propose` prints the `control/mtp.yaml` the control register supports,
   each entry with the evidence for it as a comment. It writes nothing. Read it as a list of
   candidates, not as an answer. `--json` gives the same with the evidence as data.
2. **Decide the extent.** One `typical` per module type, one `instance` per module of it. A plant
   with nine identical fermenters declares one type and nine instances — never nine types. An
   instance may override an identification attribute; if it needs a service the type has not got,
   it is a different type.
3. **Decide what crosses the boundary**, service by service. A sequence becomes a service when an
   orchestration layer is *meant* to start it. Housekeeping the module does for itself (a refill
   between batches, a flush, a self-test) stays inside: ask what an orchestration layer could do
   with it at the wrong moment. Write the reason for every proposal you turn down in `notes` —
   `cheme.mtp-difference` will keep asking otherwise, and the next engineer deserves the answer.
4. **Name the elements for the receiver, not for the plant.** `DoseRate`, not `FIC201`. The
   orchestration layer is written against these names and the plant's tags change; letters,
   digits and underscores, starting with a letter. Keep the tag in `from:` and `source:`.
5. **Write the parameters.** Each with `kind` (analogue, digital, string), `unit`, `minimum`,
   `maximum` and `default` where the plant gives them. The limits are what the module *accepts* —
   not the loop's alarm limits, though they often start there. A value whose unit is not stated
   carries MTP's 1998 ("not known during configuration") and is reported; fix it on the loop,
   where the unit belongs, not here.
6. **Write the process values** the module publishes (`direction: out`) or accepts
   (`direction: in`), each with its scale: an analogue value is read against `minimum` and
   `maximum` (MTP's `VSclMin`/`VSclMax`), and one without them is `cheme.mtp-incomplete`.
7. **Write the alarms**, each with the text the operator reads. An alarm is not a safeguard: the
   protective function stays the interlock, and `from: {interlock: I-01}` says the module
   publishes that it tripped.
8. **Record the basis.** `basis:` with `control/sequences.yaml` and `control/loops.yaml` at the
   revision read (`cheme validate` reports `cheme.mtp-stale` when one moves). An interface
   declared against a register that has since changed is the thing this file exists to catch.
8a. **Place the class libraries**, if you know where they are: `class_libraries:` with the `alias`
   and `path` of each CAEX library the manifest names (`MTPServiceSUCLib`, `MTPATLib`, ...). The
   package carries no copy of the standard's class model, so this is how it says where to find
   it. Leave it out rather than invent a path; the gap is reported (`cheme.mtp-classlib`).
9. **Build.** `cheme mtp build` writes `build/mtp/<instance>.mtp` per module. `cheme mtp items`
   lists every node identifier, so the module's own software and this declaration can be checked
   against each other; override the ones that differ under `items:` rather than renaming the
   element.
10. **Verify with the receiver.** `cheme mtp build --verify` reads each package back with
    MTPPy2.0, the PNO reference implementation, and reports the data assemblies, services,
    procedures and node identifiers it understood. Needs
    `pip install 'cheme-as-code[mtp]'` (Python 3.13 or newer). An element it skips is one whose
    MTP type it does not build — check it before handing the file over.

## Validation and failure handling

`cheme validate` reports:

- `cheme.mtp-ref` (error): an instance of an undeclared type. Nothing is written for it.
- `cheme.mtp-duplicate` (error): two modules addressing one node identifier — an orchestration
  layer would write one module's value into the other. Give each instance its own `prefix` or its
  own `namespace`. Also an `items:` override naming no declared element.
- `cheme.mtp-unknown` (warning): a `from:` that names something the plant does not hold. Fix the
  evidence; the element itself stays whatever the interface says.
- `cheme.mtp-incomplete` (info): what a finished package has and this one does not yet.
- `cheme.mtp-difference` (info): what the plant supports and the interface does not expose. Not
  an error — answer it in `notes`, do not silence it by exposing more.
- `cheme.mtp-classlib` (info): a CAEX class library the manifests name and no `class_libraries:`
  entry places. The package carries no copy of the standard's class model, so it has to say where
  that model is; until it does, only a reader that takes the class paths as text resolves them.
  Declare the path of a document you know — never one you assume (core#568).
- `cheme.mtp-unused`, `cheme.mtp-unresolved`, `cheme.mtp-stale` (info).

A unit cheme-as-code cannot map to an MTP unit identifier -- and a value whose unit nobody has
stated -- is written as 1998 ("not known during configuration") with whatever unit there is in
the description, and said so by `cheme mtp build` and `cheme.mtp-incomplete`. A **gauge**
pressure has no identifier of its own and is written as the absolute code with "gauge" in the
description: an orchestration layer reading the code alone is wrong by one atmosphere, so either
declare the value absolute or agree the code with the receiver.

## Outputs and provenance

- `control/mtp.yaml` — the declaration, reviewed like any other register.
- `build/mtp/<instance>.mtp` — generated, never committed and never edited: the same declaration
  always writes the same bytes.

## Required human judgment

Which services, values and alarms belong on the interface, and which stay inside the module. That
is a question about what another organisation's software may do to this plant, and no rule
answers it. `propose` gives the candidates; a person decides, and writes why.

## References

- `docs/framework/mtp.md`, ADR 0117
- `examples/control-mtp` — a dosing module, its proposal, and the narrower interface declared
  from it
- skills `control-sequences`, `control-loops`, `control-safeguarding-and-interlocks`
- MTPPy2.0, the PNO reference implementation:
  <https://gitlab.hrz.tu-chemnitz.de/process-to-order-group/mtppy2.0>
