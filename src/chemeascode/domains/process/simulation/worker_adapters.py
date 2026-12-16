"""Small extension interface for project models; no simulator SDK is imported here.

An adapter selects model semantics and publication shape. A transport only runs it.
Register actual implementations in ``backends.BACKENDS``; names alone are not capabilities.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from chemeascode.foundation.findings import Finding
from chemeascode.foundation.schemas.run import AdapterResult
from chemeascode.foundation.schemas.worker import Producer, WorkerRequest
from chemeascode.integrations.workers import LocalPythonTransport, WorkerTransport, interpreter

if TYPE_CHECKING:
    from .worker_schema import WorkerConfiguration


@dataclass(frozen=True)
class ProjectAdapter:
    id: str
    title: str
    modes: tuple[str, ...] = ("dynamic", "steady-state")
    #: What a run of this adapter publishes into the flowsheet: ``measured``
    #: (``state.<case>.calculated.<quantity>`` in a measured basis), ``molecular`` (the
    #: flowsheet's own units) or ``none`` -- the run is recorded with its evidence and
    #: trajectory and no stream cell is written, and a result that carries stream values is
    #: refused (ADR 0116).
    publication: Literal["measured", "molecular", "none"] = "measured"
    configuration_name: str = "worker"
    interpreter_variable: str = "CHEME_WORKER_PYTHON"
    #: Whether a worker finding's ``line`` is a line of process/simulation.yaml (the adapter
    #: keyed it from its own plan, ADR 0097); other workers' lines are not trusted.
    located_findings: bool = False

    def validate_configuration(self, config: WorkerConfiguration) -> None:
        if config.mode not in self.modes:
            raise ValueError(f"{self.title} does not support mode {config.mode}")
        if config.options:
            raise ValueError(f"{self.title} does not declare any additional worker options")

    # -- hooks added by ADR 0097 (amending ADR 0072); the defaults keep ADR 0072's behaviour --

    def request_mode(self, config: WorkerConfiguration, case: str) -> str:
        """The execution mode of *case*'s request."""
        return config.mode

    def request_configuration(
        self, config: WorkerConfiguration, process: Any, case: str, sim_doc: Any = None
    ) -> dict[str, Any]:
        """The request's ``configuration``: the declared options, or a plan the adapter
        resolves from them for *case*."""
        return config.options

    def finding_rule(self, rule: str | None) -> str:
        """The rule id of a finding the worker reported under *rule*."""
        return "cheme.process-worker"

    def static_findings(
        self, config: WorkerConfiguration, process: Any, sim_doc: Any, case: str | None
    ) -> list[Finding]:
        """Findings about the configuration that need no execution: *case* None checks every
        case (``cheme validate``), a case id that case (before a run starts)."""
        return []

    def producer(self, config: WorkerConfiguration) -> Producer:
        return Producer(adapter=self.id, model=config.model)

    def legacy_source(self, config: WorkerConfiguration) -> str | None:
        return None

    def transport(self, config: WorkerConfiguration) -> WorkerTransport:
        if config.worker is None:
            raise ValueError("Local Python execution requires a declared worker module")
        return LocalPythonTransport(interpreter(self.interpreter_variable), config.worker)

    def normalize(
        self, result: AdapterResult, request: WorkerRequest, evidence: Path
    ) -> AdapterResult:
        if result.solver.name != self.title:
            raise ValueError("Worker returned a different solver")
        if result.schema_ != "cheme/adapter-result/v2":
            raise ValueError("This adapter requires cheme/adapter-result/v2 numerical outcomes")
        return result
