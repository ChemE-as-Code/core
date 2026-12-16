"""A plant's own dynamic model, run through the portable ``worker:`` configuration (ADR 0116).

The adapter adds semantics only: execution, staging, fingerprints, evidence, the trajectory
check, publication and rollback all belong to the shared worker path of ADR 0072. Nothing here
imports a solver, an FMI runtime or any model code; the plant's module is the model.

What it decides:

- the configuration is ``worker:`` itself, the portable block ADR 0072 defined and no adapter
  had used;
- the mode is ``dynamic``; a steady-state project worker is out of scope of ADR 0116 (core#560);
- ``publication: none`` -- the run is recorded in full and writes no stream cell, and a result
  carrying stream values is refused (``worker_publication.filled``). A dynamic model of one unit
  is not the flowsheet's steady case, and the step between them is a design decision, not a unit
  conversion;
- the response must be ``cheme/adapter-result/v2`` and must name its own solver. Unlike QSDsan,
  whose worker is a published package of a known name, a project worker's solver is whatever the
  plant integrates its model with, so the name is recorded rather than demanded -- but it has to
  be there, and the result has to be for the case that was requested.

Bounded options: ADR 0072 asks every adapter to accept an explicit, bounded set of JSON options.
A project model's options are the plant's own, so this adapter cannot enumerate their names; it
bounds their *shape* instead (:data:`OPTION_DEPTH`, :data:`OPTIONS`), which keeps a request's
``configuration`` a small, readable JSON object and keeps executable text out of it.
"""

from __future__ import annotations

from typing import Any

from .worker_adapters import ProjectAdapter

#: The adapter's id, and the value of ``simulator:`` that selects it.
PROJECT_WORKER = "project-worker"
#: Most options a plant may declare.
OPTIONS = 50
#: How deeply an option value may nest (a scalar is depth 0).
OPTION_DEPTH = 2
#: Longest option name and string value, in characters.
OPTION_TEXT = 200


def _depth(value: Any, name: str, level: int = 0) -> None:
    if level > OPTION_DEPTH:
        raise ValueError(f"worker option {name} nests deeper than {OPTION_DEPTH}")
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str) or not key.strip():
                raise ValueError(f"worker option {name} has an empty key")
            _depth(item, name, level + 1)
    elif isinstance(value, list):
        for item in value:
            _depth(item, name, level + 1)
    elif isinstance(value, str):
        if len(value) > OPTION_TEXT:
            raise ValueError(f"worker option {name} is longer than {OPTION_TEXT} characters")
    elif value is not None and not isinstance(value, bool | int | float):
        raise ValueError(f"worker option {name} is not JSON data")


class ProjectWorkerAdapter(ProjectAdapter):
    """The plant's own model (see the module text)."""

    def __init__(self) -> None:
        super().__init__(
            id=PROJECT_WORKER,
            title="Project worker",
            modes=("dynamic",),
            publication="none",
            configuration_name="worker",
        )

    def validate_configuration(self, config: Any) -> None:
        if config.mode not in self.modes:
            raise ValueError(
                f"{self.title} runs a dynamic model only, not mode {config.mode} (ADR 0116): a "
                "steady-state project worker has no publication shape yet (core#560)"
            )
        if config.worker is None:
            raise ValueError(
                f"{self.title} requires worker: the Python module of the model, among its files"
            )
        module = config.worker.split(".")[0]
        if not any(p.split("/")[0] == module or p == f"{module}.py" for p in config.files):
            raise ValueError(
                f"{self.title}: no declared file holds the module {config.worker} "
                f"(files: {', '.join(config.files)})"
            )
        if len(config.options) > OPTIONS:
            raise ValueError(f"{self.title} takes at most {OPTIONS} worker options")
        for name, value in config.options.items():
            if len(name) > OPTION_TEXT:
                raise ValueError(f"worker option name is longer than {OPTION_TEXT} characters")
            _depth(value, name)

    def normalize(self, result: Any, request: Any, evidence: Any) -> Any:
        if result.schema_ != "cheme/adapter-result/v2":
            raise ValueError("This adapter requires cheme/adapter-result/v2 numerical outcomes")
        if not (result.solver.name or "").strip():
            raise ValueError("The worker must name the solver it integrated the model with")
        if result.case != request.case:
            raise ValueError(
                f"The worker returned case {result.case}, not the requested {request.case}"
            )
        return result


#: The registered adapter.
PROJECT_WORKER_ADAPTER = ProjectWorkerAdapter()
