"""The configuration every project-worker adapter shares (ADR 0072), in a module of its own so
that an adapter's section (``aspen_schema``) extends it without importing ``schema`` back."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, JsonValue, field_validator

from chemeascode.foundation.project_paths import project_name
from chemeascode.foundation.schema_base import Strict
from chemeascode.foundation.schemas.worker import Mappings


class WorkerConfiguration(Strict):
    """Portable inputs; interpreter paths and deployment credentials are not plant data."""

    model: str = Field(min_length=1, description="Model identifier shown with calculated values.")
    worker: str | None = Field(
        default=None,
        pattern=r"^[a-zA-Z_]\w*(\.[a-zA-Z_]\w*)*$",
        description="Python module in the declared files.",
    )
    input: str = Field(description="Project-relative path of the primary input.")
    files: list[str] = Field(
        min_length=1,
        description="Explicit project-relative module and data files required by the worker.",
    )
    timeout_s: float = Field(
        default=300,
        gt=0,
        le=3600,
        allow_inf_nan=False,
        description="Maximum worker execution time in seconds.",
    )
    mode: Literal["steady-state", "dynamic"] = "dynamic"
    options: dict[str, JsonValue] = Field(default_factory=dict)
    mappings: Mappings = Field(default_factory=Mappings)

    @field_validator("input")
    @classmethod
    def _path(cls, value: str) -> str:
        return project_name(value)

    @field_validator("files")
    @classmethod
    def _files(cls, paths: list[str]) -> list[str]:
        return [project_name(p) for p in paths]

    @property
    def inputs(self) -> list[str]:
        return sorted({self.input, *self.files})
