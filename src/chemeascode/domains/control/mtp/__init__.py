"""Module type packages: the declared automation interface of the plant's modules (ADR 0117).

A Module Type Package (VDI/VDE/NAMUR 2658, now IEC 63280) says what a module offers an
orchestration layer. The plant already holds what it describes -- a sequence per mode is a
service's procedure, a loop's targets are its parameters, its measurements are the process
values -- so this package does not invent the content; it carries the decision about which of it
crosses the boundary.

- :mod:`.schemas` -- ``control/mtp.yaml`` (``typical:`` the module types, ``instances:`` the
  plant's modules of each);
- :mod:`.propose` -- ``cheme mtp propose``: what the control register supports, with the
  evidence, for a person to accept;
- :mod:`.writer` -- ``cheme mtp build``: the AutomationML container, written from the
  declaration alone;
- :mod:`.check` -- the declaration against the plant (``cheme.mtp-*``).
"""
