"""Schema ``cheme/solutions/v1`` (``process/solutions.yaml``): media, buffers, cleaning
solutions, eluents and regenerants made up from components (``cheme process solutions``,
ADR 0090).

A solution names its components by molarity (mol/L), mass concentration (g/L) or wt% of the
solution, and its solvent (default ``water``), which makes up the rest of the mass; its volume
(m3, per batch where the recipe uses it as it stands) and its density (default 1000 kg/m3,
water-like, ASSUMED; give it for a concentrated solution). Expanded (:func:`expand`) it is a
mass per component per batch (molarity x volume x molar mass, g/L x volume, wt% x density x
volume; the solvent the rest), its mass fractions (a stream's composition) and, when every
component has a ``molar_mass`` in ``process/materials.yaml``, its kmol and mole fractions. A
recipe operation's ``uses: [{solution: <id>, amount: ...}]`` scales it to its own volume or mass
(:mod:`.recipe`), and an LCA consumable takes it from there (``from_recipe``).

Rules (``cheme.solutions-*``), each finding naming the file, line, rule and a hint:

- ``solutions-schema``: the file does not follow ``cheme/solutions/v1``;
- ``solutions-reference``: a duplicate id, a component or solvent that is no component of
  ``process/materials.yaml``, a molarity without the component's ``molar_mass``;
- ``solutions-closure``: the components weigh more than the solution (its density x volume): no
  solvent is left.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, model_validator

from chemeascode.foundation.findings import Finding
from chemeascode.foundation.schema_base import Provenance, Strict, unsupported_schema
from chemeascode.foundation.yamlsource import _yaml_line

SCHEMA = "cheme/solutions/v1"
SOLUTIONS_FILE = "process/solutions.yaml"
#: kg/m3 of a solution without a density: water-like (ASSUMED; water 997.0 kg/m3 at 25 degC,
#: IAPWS-95).
WATER_LIKE_DENSITY = 1000.0
#: m3 per unit of a solution's volume.
VOLUMES = {"m3": 1.0, "L": 0.001}


class Part(Strict):
    """One component of a solution, by one of molarity, g/L or wt%."""

    material: str = Field(description="A component of process/materials.yaml.")
    molarity: float | None = Field(default=None, ge=0, description="mol/L of the solution.")
    g_per_L: float | None = Field(default=None, ge=0, description="g/L (kg/m3) of the solution.")
    wt_percent: float | None = Field(
        default=None, ge=0, le=100, description="wt% of the solution's mass."
    )
    provenance: Provenance
    source: str = ""

    @model_validator(mode="after")
    def _one(self) -> Part:
        given = [n for n in ("molarity", "g_per_L", "wt_percent") if getattr(self, n) is not None]
        if len(given) != 1:
            raise ValueError(f"{self.material}: give molarity, g_per_L or wt_percent, one of them")
        return self


class Volume(Strict):
    value: float = Field(gt=0)
    unit: Literal["m3", "L"] = "m3"
    provenance: Provenance
    source: str = ""

    def m3(self) -> float:
        return self.value * VOLUMES[self.unit]


class Density(Strict):
    value: float = Field(gt=0, description="kg/m3 of the solution.")
    provenance: Provenance
    source: str = ""


class Solution(Strict):
    """A medium, buffer, cleaning solution, eluent or regenerant made up of components in a
    solvent."""

    id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_\-]*$")
    title: str = ""
    role: Literal["medium", "buffer", "cleaning", "eluent", "regenerant", "other"] = "other"
    solvent: str = Field(default="water", description="The component that makes up the rest.")
    volume: Volume | None = Field(
        default=None, description="Per batch, where a recipe uses it as it stands; else per m3."
    )
    density: Density | None = Field(
        default=None, description="Default 1000 kg/m3, water-like (assumed)."
    )
    components: list[Part] = Field(min_length=1)

    @model_validator(mode="after")
    def _distinct(self) -> Solution:
        names = [p.material for p in self.components]
        if len(set(names)) != len(names):
            raise ValueError(f"solution {self.id}: each component once")
        if self.solvent in names:
            raise ValueError(f"solution {self.id}: the solvent {self.solvent} is the rest")
        return self


class Solutions(Strict):
    """The plant's solutions (process/solutions.yaml)."""

    schema_: str = Field(alias="schema", description=f"Always {SCHEMA}.")
    kind: Literal["solutions"]
    title: str = ""
    solutions: list[Solution] = Field(min_length=1)

    @model_validator(mode="after")
    def _version(self) -> Solutions:
        if self.schema_ != SCHEMA:
            raise ValueError(unsupported_schema(self.schema_, SCHEMA))
        return self


@dataclass
class Expanded:
    """A solution's volume made up: kg per component, its mass and mole fractions."""

    id: str
    title: str
    role: str
    solvent: str
    volume_m3: float
    density: float  # kg/m3
    density_basis: str  # given, assumed (water-like) or calculated
    kg: dict[str, float]  # per component, the solvent last
    mass_fractions: dict[str, float]
    kmol: dict[str, float] | None = None  # None: a molar mass is missing
    mole_fractions: dict[str, float] | None = None
    missing: list[str] = field(default_factory=list)  # why something is not known

    @property
    def mass_kg(self) -> float:
        return sum(self.kg.values())


class SolutionError(ValueError):
    """A solution that cannot be made up: the message says why."""


def expand(
    solution: Solution,
    molar_masses: dict[str, float | None],
    *,
    volume: float | None = None,
    mass: float | None = None,
) -> Expanded:
    """*solution* made up to *volume* m3 (or *mass* kg; default its own volume, else 1 m3):
    each component's kg (molarity x volume x molar mass, g/L x volume, wt% x the mass), the
    solvent the rest of density x volume. *molar_masses*: kg/kmol by component (None: not
    known). Raises SolutionError when a molarity has no molar mass or no solvent is left."""
    density = solution.density.value if solution.density is not None else WATER_LIKE_DENSITY
    basis = solution.density.provenance if solution.density is not None else "assumed"
    if mass is not None:
        volume = mass / density
    if volume is None:
        volume = solution.volume.m3() if solution.volume is not None else 1.0
    total = density * volume
    kg: dict[str, float] = {}
    for part in solution.components:
        if part.molarity is not None:
            mw = molar_masses.get(part.material)
            if not mw:
                raise SolutionError(
                    f"solution {solution.id}: {part.material} by molarity needs its molar_mass"
                )
            kg[part.material] = part.molarity * volume * mw  # mol/L x m3 x g/mol = kg
        elif part.g_per_L is not None:
            kg[part.material] = part.g_per_L * volume
        else:
            kg[part.material] = (part.wt_percent or 0.0) / 100.0 * total
    rest = total - sum(kg.values())
    if rest < -1e-9 * total:
        raise SolutionError(
            f"solution {solution.id}: its components weigh {sum(kg.values()):.6g} kg in "
            f"{volume:.6g} m3, more than the {total:.6g} kg the density {density:g} kg/m3 gives"
        )
    kg[solution.solvent] = max(rest, 0.0)
    found = Expanded(
        solution.id,
        solution.title,
        solution.role,
        solution.solvent,
        volume,
        density,
        basis,
        kg,
        {n: v / total for n, v in kg.items()},
    )
    lacking = [n for n in kg if not molar_masses.get(n)]
    if lacking:
        found.missing = [f"molar_mass of {n}" for n in lacking]
        return found
    found.kmol = {n: v / molar_masses[n] for n, v in kg.items()}  # type: ignore[operator]
    moles = sum(found.kmol.values())
    found.mole_fractions = {n: v / moles for n, v in found.kmol.items()} if moles else None
    return found


def load_solutions(root: Path) -> tuple[Solutions | None, Any, list[Finding]]:
    """process/solutions.yaml: its model, YAML nodes and schema findings (None without it)."""
    from chemeascode.domains.process.model import _load_optional

    return _load_optional(
        root, SOLUTIONS_FILE, Solutions, SCHEMA, "cheme.solutions-schema", "solutions"
    )


def molar_masses(process: Any) -> dict[str, float | None]:
    """kg/kmol of each component of *process* (None: not given); empty without a process."""
    if process is None:
        return {}
    return {n: getattr(c, "molar_mass", None) for n, c in process.components().items()}


@dataclass
class SolutionsReport:
    title: str = ""
    solutions: list[Expanded] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        found = asdict(self)
        for entry, made in zip(found["solutions"], self.solutions, strict=True):
            entry["mass_kg"] = made.mass_kg
        found["findings"] = [f.format() for f in self.findings]
        return found


def evaluate(process: Any, solutions: Solutions, doc: Any = None) -> SolutionsReport:
    """Every solution of *solutions* made up (:func:`expand`) with the ``cheme.solutions-*``
    findings; *process* (may be None) gives the components and their molar masses."""
    report = SolutionsReport(solutions.title)

    def add(level: str, rule: str, message: str, loc: list[Any], hint: str, ids=()) -> None:
        report.findings.append(
            Finding(
                SOLUTIONS_FILE,
                level,  # type: ignore[arg-type]
                f"cheme.solutions-{rule}",
                message,
                line=_yaml_line(doc, loc) if doc is not None else None,
                ids=list(ids),
                hint=hint,
            )
        )

    masses = molar_masses(process)
    known = set(masses) if process is not None else None
    seen: set[str] = set()
    for k, solution in enumerate(solutions.solutions):
        at = ["solutions", k]
        if solution.id in seen:
            add("error", "reference", f"solution {solution.id} twice", [*at, "id"], "one id each")
        seen.add(solution.id)
        if known is not None:
            names = [(solution.solvent, [*at, "solvent"])] + [
                (p.material, [*at, "components", j, "material"])
                for j, p in enumerate(solution.components)
            ]
            for name, loc in names:
                if name not in known:
                    add(
                        "error",
                        "reference",
                        f"solution {solution.id}: {name} is no component of process/materials.yaml",
                        loc,
                        "add the component (with its molar_mass) to process/materials.yaml",
                        [solution.id],
                    )
        try:
            report.solutions.append(expand(solution, masses))
        except SolutionError as failure:
            closure = "weigh" in str(failure)
            add(
                "error",
                "closure" if closure else "reference",
                str(failure),
                [*at, "components"],
                "lower the concentrations or give the solution's density"
                if closure
                else "give the component's molar_mass in process/materials.yaml, or its g_per_L",
                [solution.id],
            )
    return report


def solutions_report(root: Path) -> SolutionsReport | None:
    """The solutions of the plant at *root* made up (None without process/solutions.yaml);
    the schema findings in ``findings``."""
    from chemeascode.domains.process.model import load

    solutions, doc, found = load_solutions(Path(root))
    if solutions is None:
        return SolutionsReport(findings=found) if found else None
    process, _ = load(Path(root))
    report = evaluate(process, solutions, doc)
    report.findings = found + report.findings
    return report


def rules(process: Any) -> list[Finding]:
    """The ``cheme.solutions-*`` findings of the plant's solutions (none without them)."""
    solutions, doc, found = load_solutions(process.root)
    if solutions is None:
        return found
    return found + evaluate(process, solutions, doc).findings


def solutions_text(report: SolutionsReport) -> str:
    """Each solution: its volume, density and mass, then kg and fractions per component."""
    lines = []
    for s in report.solutions:
        lines.append(
            f"solution {s.id}{f' ({s.title})' if s.title else ''}: {s.volume_m3:.6g} m3 at "
            f"{s.density:g} kg/m3 ({s.density_basis}) = {s.mass_kg:.6g} kg"
        )
        for name, kg in s.kg.items():
            mole = (
                f", x {s.mole_fractions[name]:.4g}"
                if s.mole_fractions is not None and name in s.mole_fractions
                else ""
            )
            solvent = " (solvent, the rest)" if name == s.solvent else ""
            lines.append(f"  {name}{solvent}: {kg:.6g} kg, w {s.mass_fractions[name]:.4g}{mole}")
        if s.missing:
            lines.append(f"  no mole fractions: no {', '.join(s.missing)}")
    lines += [f.format() for f in report.findings]
    return "\n".join(lines) or "no solutions (process/solutions.yaml)"
