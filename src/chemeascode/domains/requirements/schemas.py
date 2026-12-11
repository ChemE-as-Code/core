"""``process/design-basis.yaml``: what the plant must do. Free-form below the top level."""

from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from chemeascode.foundation.schema_base import Strict, optional_schema


class ResidenceTime(Strict):
    """A required liquid residence time of one item (``cheme datasheets fill`` checks it)."""

    tag: str = Field(description="Equipment-list tag.")
    minutes: float = Field(gt=0, description="Required residence time of the liquid outflow.")
    volume_fraction: float = Field(
        default=1.0,
        gt=0,
        le=1,
        description="Share of the vessel volume that counts as hold-up (e.g. up to the normal "
        "liquid level); 1: the whole volume, an upper bound.",
    )
    source: str = Field(default="", description="Where the requirement comes from.")


class LineVelocity(Strict):
    """The project's highest velocity in a line of one service (``cheme.line-velocity``)."""

    service: Literal["liquid", "liquid_pump_suction", "gas", "steam", "steam_saturated"] = Field(
        description="liquid; liquid_pump_suction (a line ending at a pump); gas (a vapour, "
        "water vapour aside); steam (superheated water vapour); steam_saturated."
    )
    max_m_s: float = Field(gt=0, description="m/s, at most.")
    lines: list[str] = Field(
        default_factory=list,
        description="Line numbers it applies to (globs, e.g. FL-*); none: every line of the "
        "service. An entry with lines wins over one without.",
    )
    source: str = Field(min_length=3, description="Where the criterion comes from (DESIGN.md).")


class LineFlowShare(Strict):
    """The share of a flowsheet stream's flow that each of some lines carries while it is in
    service (``cheme.line-velocity``, ADR 0101): one of three parallel loading arms, 0.333;
    one of two berths that load in turn, each with the whole flow, 1."""

    stream: str = Field(min_length=1, description="A material stream of process/flowsheet.yaml.")
    lines: list[Annotated[str, Field(min_length=1)]] = Field(
        min_length=1,
        description="Line numbers of the line list (not globs), each linked by the stream. A "
        "share stated for a line holds for the lines in series with it that state none.",
    )
    share: float = Field(
        gt=0,
        le=1,
        description="The fraction of the stream's flow each of these lines carries. Shares of "
        "alternatives used in turn need not add up to 1.",
    )
    provenance: Literal["specified", "given", "assumed", "calculated"] | None = Field(
        default=None,
        description="None: the file's provenance. assumed: the finding says ASSUMED.",
    )
    source: str = Field(min_length=3, description="Where the share comes from (DESIGN.md).")


#: The key of cheme-as-code's own values in a mapping of the design basis (ADR 0095's x-cheme).
TOOL_KEY = "x-cheme"


def with_tool_values(value: Any) -> Any:
    """*value* (a free-form part of the design basis) with each mapping's ``x-cheme`` applied:
    ``x-cheme: {purity: {basis: dry}}`` gives the mapping's ``purity`` the fields the shared
    notation has no place for (``cheme migrate --to plant-formats`` writes them there, ADR
    0095). A field the mapping states already is not overwritten: what is written there is
    read, and the ``x-cheme`` value that says otherwise stays as it is; the rest of ``x-cheme``
    is removed once applied."""
    if isinstance(value, list):
        return [with_tool_values(v) for v in value]
    if not isinstance(value, dict):
        return value
    out = {k: with_tool_values(v) for k, v in value.items()}
    tool = out.get(TOOL_KEY)
    if not isinstance(tool, dict):
        return out
    left: dict[Any, Any] = {}
    for key, fields in tool.items():
        target = out.get(key)
        if not isinstance(target, dict) or not isinstance(fields, dict):
            left[key] = fields
            continue
        rest = {}
        for name, field_value in fields.items():
            if name not in target:
                target[name] = field_value
            elif target[name] != field_value:
                rest[name] = field_value
        if rest:
            left[key] = rest
    if left:
        out[TOOL_KEY] = left
    else:
        del out[TOOL_KEY]
    return out


class DesignBasis(Strict, optional_schema("design_basis")):
    """Capacity, feeds, products, utilities and site. Values are free-form mappings; a feed or
    a product may name the flowsheet feed or product it is (``terminal``). A mapping's
    ``x-cheme`` gives its quantities what the shared notation has no place for (a purity's
    ``basis``), as the migration to the shared formats writes it."""

    provenance: Literal["specified", "given", "assumed", "calculated"] | None = Field(
        default=None,
        description="The provenance of every value below that states none, as in the shared "
        "plant formats (plant-formats core types, ADR 0080): specified, a requirement or a "
        "design decision; given, a fact from outside; assumed, an estimate; calculated.",
    )
    capacity: dict[str, Any] = Field(default_factory=dict)
    feeds: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Free-form; terminal: the id of the flowsheet feed it is "
        "(process/flowsheet.yaml feeds[].id; cheme.contract-ref).",
    )
    products: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Free-form; terminal: the id of the flowsheet product it is "
        "(process/flowsheet.yaml products[].id; cheme.contract-ref).",
    )
    utilities: list[dict[str, Any]] = Field(default_factory=list)
    site: dict[str, Any] = Field(default_factory=dict)
    assumptions: list[str] = Field(default_factory=list)
    residence_times: list[ResidenceTime] = Field(
        default_factory=list,
        description="Required liquid residence times by tag, checked against the datasheets.",
    )
    line_velocities: list[LineVelocity] = Field(
        default_factory=list,
        description="The project's line velocity criteria by service; a service not given "
        "keeps the package's screening value (cheme.line-velocity, ADR 0098).",
    )
    line_flow_shares: list[LineFlowShare] = Field(
        default_factory=list,
        description="The share of a stream's flow a line it links carries; without one, "
        "cheme.line-velocity gives every line of a chain the whole flow and splits it equally "
        "over parallel lines (ASSUMED; ADR 0098, 0101).",
    )

    @model_validator(mode="before")
    @classmethod
    def _tool_values(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        return {
            key: with_tool_values(value) if key in _FREE_FORM else value
            for key, value in data.items()
        }


#: The free-form sections of the design basis, whose mappings may carry ``x-cheme``.
_FREE_FORM = ("capacity", "feeds", "products", "utilities", "site")
