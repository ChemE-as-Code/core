# Module type packages

A Module Type Package (MTP — VDI/VDE/NAMUR 2658, now IEC 63280) is the file a module's supplier
hands to the plant that integrates it. It says what the module offers an orchestration layer:
its **services** with their procedures and parameters, its **process values**, its **alarms**,
and the OPC UA items each of them is read and written through.

`cheme mtp` writes one from the plant's own files, and `cheme validate` keeps it honest against
them ([ADR 0117](../adr/0117-the-module-type-package-is-declared-in-mtp-yaml-and-core-writes-the-manifest.md)).

## What the plant already holds

| An MTP needs | the plant has it in |
|---|---|
| a service's procedure and its state machine | `control/sequences.yaml` — a sequence per mode, with permissives, steps, entry and completion conditions, timeouts, abort and reset |
| service parameters | the sequences' `setpoint` actions and the loops' `targets` |
| process values | `control/loops.yaml` measurements and final elements, and the instrument list |
| alarms | the loops' `alarms`, and the interlocks of `control/cause-effect.yaml` |
| the tags each is addressed by | the equipment and instrument lists |
| what the services are for | `process/recipe.yaml` unit procedures |

So the package is not new information. What is new is the decision about **which** of it belongs
on the interface.

## Declared, not derived

Everything else cheme-as-code can derive, it derives. An MTP is different in kind: it is an
interface contract with another organisation's software. Once a module is integrated, its service
names, parameter names and node identifiers are what that software is written against. An
interface that renames itself because a loop was retagged, or that gains a service because
somebody added a sequence, is not a contract.

So `control/mtp.yaml` is **declared**:

```yaml
schema: cheme/mtp/v1
typical:                      # module types: what a package describes
  - id: dosing
    manufacturer: Example Skid Works
    product: DOSE-50
    version: 1.2.0
    services:
      - id: Dose
        from: {sequence: SEQ-DOSE}    # the evidence, not the definition
        procedures:
          - id: ByMass
            default: true
            parameters:
              - {id: DoseRate, unit: kg/h, minimum: 0, maximum: 400, default: 120,
                 from: {loop: FIC-201}}
            reports:
              - {id: DosedMass, unit: kg, from: {note: totalised by the module}}
    process_values:
      - {id: DoseFlow, direction: out, unit: kg/h, minimum: 0, maximum: 400,
         from: {instrument: FT-201}}
    alarms:
      - {id: DoseFlowLow, text: Dosing flow below the rate asked for, priority: 2,
         from: {loop: FIC-201}}
instances:                    # the plant's modules of each type
  - id: DOSE-201
    typical: dosing
    equipment: [T-201, P-201]
    endpoint: opc.tcp://dose-201:4840
    namespace: urn:example:dose-201
```

A plant with nine identical fermenters declares **one** `typical` and nine `instances`. An
instance may override an identification attribute of its type; it may not add a service, because
then it is a different type.

Every element carries `from:` — the plant item it answers to. That is what validation checks and
what `propose` fills; `build` never reads it.

## `cheme mtp propose`

Reads the control register, the lists and the recipe, and prints the `control/mtp.yaml` they
support, each entry with the evidence for it. It writes nothing.

- a module **type** per section of `process/narrative.md` — a section already groups the
  equipment, loops, sequences and interlocks that belong together, which is the extent of a
  module. Without sections, one type for the whole plant, and it says so;
- a **service** per sequence of the section;
- one **procedure** per service, named after the sequence's mode (`normal` is the default);
- a **procedure parameter** per setpoint the sequence's steps write, with the unit and the limits
  of the target it writes;
- a **process value** (out) per loop, from its primary measurement, scaled by the loop's `low`
  and `high` targets;
- an **alarm** per loop alarm and per interlock of the section.

Accept what belongs on the interface, and say in `notes` why the rest does not. The gap is
expected: `examples/control-mtp` exposes one of two sequences as a service, because the other one
is the module's own housekeeping and an orchestration layer that could start it could empty the
day tank into a batch that is not ready for it.

## `cheme mtp build`

Writes `build/mtp/<instance>.mtp` for each declared module, from `control/mtp.yaml` alone. The
file is the container the standard defines — a ZIP holding `manifest.aml` (CAEX 3.0),
`_rels/.rels` and `[Content_Types].xml` — and cheme-as-code writes all of it with the standard
library, so the command works wherever `cheme` works.

Inside the manifest:

- **DataAssemblies**: one element per process value, service parameter and report value, of the
  MTP type that matches its kind (`AnaView`, `BinView`, `StringView`; `AnaServParam`,
  `BinServParam`, `StringServParam`). An item that *describes* the value (`TagName`,
  `TagDescription`, `VUnit`, `VSclMin`, `VSclMax`, `VMin`, `VMax`, `VState0`, `VState1`) is
  written as a static default; every other item is a value that changes while the module runs, so
  it is bound to an OPC UA node.
- **ServerAssemblies**: the endpoint, and one OPC UA item per bound item with its node
  `Identifier` and `Namespace`.
- **Services**: a service per declared service, a procedure under it per procedure, and under
  each procedure its parameters and report values — each named exactly as its data assembly,
  which is how an MTP ties them together.
- **ModuleTypePackage**: the package element, the type's version, the information label and one
  aspect reference per hierarchy.
- **ProcessValues**, **Alarms**, **Texts** as the standard's hierarchies. **Pictures** is written
  empty: cheme-as-code draws no HMI.

Node identifiers are `<prefix>.<element>.<item>`, the prefix being the instance's (its id unless
it declares one). `cheme mtp items` lists every one of them, so a module's own software and this
declaration can be checked against each other. An instance overrides single identifiers under
`items:`.

The same declaration always writes the same bytes: the element ids are derived from the instance
and the element path, not generated at random, and the archive entries carry a fixed timestamp.
Only the cheme-as-code version recorded in the manifest changes between releases.

The CAEX schema is **not** put inside the container: it is a third-party document and we do not
redistribute it, so the container's relationship to it is left out rather than pointing at
nothing.

### Units

MTP carries a unit as a numeric identifier. cheme-as-code maps the units its own documents use
(`VDI/VDE/NAMUR 2658`'s list) and writes `1998` — "not known during configuration" — for any
other, with the unit text in the value's description.

A value whose unit is not stated at all is written the same way, and reported as
`cheme.mtp-incomplete`, rather than refused: the standard has a code for exactly that case, and a
loop whose targets carry no unit is already `cheme.control-unit` on the loop, which is where the
unit belongs. `cheme mtp propose` never guesses a unit from what a loop controls — a flow may be
mass, volume or standard volume, and a unit proposed from the word would be accepted without
anybody deciding it.

A **gauge** pressure has no identifier of its own: it is written as the absolute code with
"gauge" in the description and reported, because an orchestration layer reading the code alone
would be wrong by one atmosphere.

## `--verify`

`cheme mtp build --verify` reads each written package back with
[MTPPy2.0](https://gitlab.hrz.tu-chemnitz.de/process-to-order-group/mtppy2.0) — the PNO reference
implementation of MTP 2.0 — and reports what it understood: the data assemblies it built, the
services and procedures, and the node identifiers it resolved. The check that the hand-over works
is then run by the software that will receive it.

It needs the optional extra:

```
pip install 'cheme-as-code[mtp]'      # MTPPy2.0 requires Python 3.13 or newer
```

No cheme-as-code code path imports `mtppy`. Writing an MTP needs nothing but the standard
library; only `--verify` needs the extra, and without it the command says so and exits without a
verdict.

## Why cheme-as-code writes the manifest itself

MTPPy2.0 has an `MTPGenerator`, but it builds the manifest from an **in-memory PEA**: it walks a
constructed PEA's data assemblies and services and reads each data item's OPC UA node id off its
communication object. The PEA need not be started, but it must exist, so writing an MTP that way
means building PEA objects in Python. cheme-as-code's source is a declaration file, and a design
tool should not have to construct a runtime object graph to describe an interface. (MTPPy2.0
reaches the same place from the other side: `utils.spec_dict.rmtp` plans a PEA from a
specification dictionary, builds it unstarted and exports its MTP. Two implementations, one
format.) What MTPPy2.0 offers in the other direction fits exactly —
`RMTPPea.load_requirements` builds a PEA **from** a manifest — so the hand-over has a natural
shape: cheme-as-code emits the requirements MTP, MTPPy2.0 instantiates the module from it.

Two things the 0.5.1 wheel cannot do, reported upstream: `MTPGenerator.init()` raises
`FileNotFoundError` because `ressources/manifest_template.xml` is not packaged (so nothing
generates from an installed package), and the distribution installs `examples`, `tools` and
`utils` as top-level packages. Neither touches `--verify`, which uses the reader.

## What `cheme validate` reports

| rule | level | what it is |
|---|---|---|
| `cheme.mtp-ref` | error | an instance whose `typical` is not declared — nothing can be written for it |
| `cheme.mtp-duplicate` | error | one node identifier addressed by two modules, or an `items:` override naming no declared element |
| `cheme.mtp-unknown` | warning | a `from:` naming a sequence, loop, instrument, tag, interlock or operation the plant does not hold |
| `cheme.mtp-incomplete` | info | a type without manufacturer, product or version; an instance without endpoint or namespace; a service whose procedures take no parameter; an analogue value without a unit or without a scale |
| `cheme.mtp-difference` | info | an element `propose` would propose today that the declaration does not expose — **not** an error |
| `cheme.mtp-classlib` | info | a CAEX class library the manifests name and no `class_libraries:` entry places (core#568) |
| `cheme.mtp-unused` | info | a module type no instance is of |
| `cheme.mtp-unresolved` | info | an open point the declaration states |
| `cheme.mtp-stale` | info | a `basis:` entry that changed since the interface was declared against it |

## The class libraries

A manifest names its classes by path — `MTPServiceSUCLib/Service`,
`MTPServerAssemblyICLib/DataItem/OPCUAItem`, `MTPATLib/...` — and those libraries belong to
VDI/VDE/NAMUR 2658, not to us. MTPPy2.0's generator starts from a 349 kB manifest template that
carries all of them inline; cheme-as-code does not, for the same reason it leaves the CAEX schema
out of the container: we do not redistribute a third party's document.

So the file has to say where the libraries are instead, which CAEX has `ExternalReference` for:

```yaml
class_libraries:
  - {alias: MTPServiceSUCLib, path: caex/MTPServiceSUCLib.aml, note: where this came from}
```

Each entry is written as `<ExternalReference Path Alias/>`, after the source document information
and before the instance hierarchies, which is where CAEX 3.0 orders them. Declare one only for a
document you know: a library a manifest names and nobody has placed is reported as
`cheme.mtp-classlib`, never invented, and the paths are written as they are. A package in that
state is read by a reader that takes the class paths as text — MTPPy2.0's does — and by no other,
which is what the finding says (core#568).

## What is not written yet

- **HMI pictures.** The picture hierarchy is written empty.
- **The state machine.** The services' procedures and parameters are written; what
  `control/sequences.yaml` says about entry and completion conditions does not reach the file.
- **Reading.** cheme-as-code writes an MTP; it does not import one into a plant.

## See also

- `examples/control-mtp` — a dosing module, its proposal and the narrower interface that was
  declared from it
- skill `mtp` — how to go from the control register to a declared interface
- `cheme schema mtp` — the JSON Schema of `control/mtp.yaml`
