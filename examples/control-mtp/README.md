# control-mtp — a module's automation interface, declared

A caustic dosing module: a day tank `T-201`, a metering pump `P-201`, a flow loop, a level loop,
one low-low level trip and two sequences. Small enough to read in one sitting, and complete
enough to show what a Module Type Package is made of
([ADR 0117](../../docs/adr/0117-the-module-type-package-is-declared-in-mtp-yaml-and-core-writes-the-manifest.md),
`docs/framework/mtp.md`).

## What to look at

```
cheme mtp propose      # what the control register supports, with the evidence for each entry
cheme mtp items        # every OPC UA node identifier the module is addressed through
cheme mtp build        # build/mtp/DOSE-201.mtp
cheme mtp build --verify   # ... read back by MTPPy2.0 (extra: mtp, Python 3.13+)
cheme validate         # the declaration against the plant
```

## The interesting part is what was *not* accepted

`cheme mtp propose` proposes a service per sequence: `SEQ-DOSE` **and** `SEQ-REFILL`. The
declaration in `control/mtp.yaml` exposes only the first.

Refilling the day tank is the module's own housekeeping between batches. An orchestration layer
that could start it could also start it at the wrong moment — emptying the tank into a batch that
is not ready for it. So the module refills itself, and the interface does not offer it.

`cheme validate` reports that gap as `cheme.mtp-difference` (info), naming what the plant
supports and the interface does not expose. It is not an error: an interface is allowed to be
narrower than the plant, and often has to be. The answer lives in the comment at the top of
`control/mtp.yaml`, which is where the next engineer will look.

The other difference runs the other way: `DosedMass` is a report value no file of the plant
holds. The orchestration layer needs to know what was actually dosed; the module totalises it.
Its `from:` carries a `note` instead of a plant item, which is how an element with no plant
evidence is declared.
