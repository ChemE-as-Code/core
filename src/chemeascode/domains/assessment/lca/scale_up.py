"""Tier 1b LCI: a lab or patent recipe scaled up to an industrial batch inventory.

:func:`lci_scale_up` builds a ``kind: lci_dataset`` per kg of the isolated product from a lab
recipe (``lca/lab-recipe.yaml``, ``kind: lab_recipe``), the reactions of
``process/reactions.yaml`` and the components of ``process/materials.yaml``, following the
structure of the scale-up framework of Piccinno, Hischier, Seeger and Som (2016, J. Clean.
Prod. 135:1085-1097):

- **Materials.** The lab masses (or volumes) per g of isolated product are kept at industrial
  scale (no solvent reduction). The reactions at the isolated yield give what is consumed and
  formed; the rest of each reactant (the excess and the yield loss) leaves as unconverted input.
- **Solvents.** A share of each organic solvent is recovered by distillation and reused (the
  input is the make-up), its steam counted as heat; the rest goes to incineration. Water is not
  recovered and goes to wastewater treatment. Catalysts and auxiliaries go to waste unless the
  recipe gives their recovery.
- **Energy.** Each step's batch is scaled to an industrial vessel (the largest step fills the
  default vessel); heating (sensible heat over a heating efficiency), the vessel's heat loss
  while held, cooling (refrigeration below the cooling-water limit, over a COP), stirring
  (``Np rho N^3 D^5`` over the drive efficiency), vacuum, drying (evaporation over a dryer
  efficiency) and filtration or centrifugation per t of dry solid.

Every value the recipe and the materials do not give comes from the versioned defaults
(``data/scale-up-defaults.yaml``), each with its source and status (most are ASSUMED: the paper
could not be read, and no number is attributed to it unseen). The dataset is Tier 1 for its
caps (maturity ``sourced``, the Tier 1b pedigree floor) and labelled ``tier_label: 1b``. The
element balance is mandatory, as for every tier; temperatures and vacuum pressures outside the
defaults' validity range are refused, not extrapolated.
"""

from __future__ import annotations

import functools
import hashlib
import math
import uuid as _uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from chemeascode.domains.assessment.lca.balance import element_balance
from chemeascode.domains.assessment.lca.documentation import NAMESPACE, VALID_YEARS
from chemeascode.domains.assessment.lca.estimate import (
    DATASETS_DIR,
    INPUTS,
    Default,
    EstimateResult,
    TierDefaults,
    _error,
    _Exchanges,
    _floored,
    _unbalanced,
    dqr_floor,
    owner_maturity,
    tier_findings,
)
from chemeascode.domains.assessment.lca.quality import score
from chemeascode.domains.assessment.lca.schemas import (
    DATASET_SCHEMA,
    TIER_MATURITY_CAP,
    Carrier,
    DatasetDocumentation,
    DatasetExchange,
    DatasetProvenance,
    DatasetTime,
    Generation,
    LabRecipe,
    LciDataset,
    Modelling,
    Pedigree,
    RecipeMaterial,
    RecipeStep,
    SystemBoundary,
)
from chemeascode.domains.process.screening_balance import (
    Chemistry,
    load_chemistry,
    molar_mass,
    stoichiometric_balance,
)
from chemeascode.foundation.findings import Finding
from chemeascode.foundation.provenance import source_revision

RECIPE_FILE = "lca/lab-recipe.yaml"
DEFAULTS_FILE = Path(__file__).parent / "data" / "scale-up-defaults.yaml"
TIER = 1
TIER_LABEL = "1b"
METHOD = (
    "lab-to-industrial scale-up of a lab recipe (Piccinno et al. 2016, J. Clean. Prod. "
    "135:1085), Tier 1b"
)
ATMOSPHERIC_KPA = 101.325
WATER = "H2O"


@dataclass(frozen=True)
class ScaleUpDefaults(TierDefaults):
    """The scale-up defaults: :class:`TierDefaults` plus the validity range."""

    temperature: tuple[float, float] = (-20.0, 200.0)
    vacuum_min: float = 1.0


@functools.cache
def scale_up_defaults() -> ScaleUpDefaults:
    """The packaged defaults (``data/scale-up-defaults.yaml``)."""
    data = yaml.safe_load(DEFAULTS_FILE.read_text(encoding="utf-8"))
    values = {
        name: Default(
            id=name,
            title=entry["title"],
            value=float(entry["value"]),
            unit=entry["unit"],
            status=entry["status"],
            source=" ".join(entry["source"].split()),
            pedigree=tuple(entry["pedigree"]),
        )
        for name, entry in data["defaults"].items()
    }
    validity = data["validity"]
    return ScaleUpDefaults(
        data["id"],
        data["version"],
        values,
        {TIER: tuple(data["floors"][TIER_LABEL])},
        temperature=tuple(float(t) for t in validity["temperature"]),  # type: ignore[arg-type]
        vacuum_min=float(validity["vacuum_pressure_min"]),
    )


@dataclass
class EnergyItem:
    """One energy demand of the scaled-up recipe, per kg of the isolated product."""

    step: str
    operation: str
    carrier: str  # heat or electricity
    kwh: float


@dataclass
class _Batch:
    """A step's batch in the lab: g of each component (the liquid and dissolved solids)."""

    grams: dict[str, float] = field(default_factory=dict)

    @property
    def mass(self) -> float:
        return sum(self.grams.values())


def load_recipe(root: Path, path: str) -> tuple[LabRecipe | None, list[Finding]]:
    """The lab recipe at *path* (from *root*), or the finding why it does not load."""
    from chemeascode.domains.assessment.lca.report import _load

    spec, _, found = _load(
        Path(root),
        path,
        LabRecipe,
        "cheme.lab-recipe-schema",
        "write it (cheme schema lab_recipe; docs/framework/lci-estimate.md, Tier 1b)",
    )
    return spec, found


def lci_scale_up(root: Path, path: str = RECIPE_FILE) -> EstimateResult:
    """The Tier 1b dataset of the lab recipe at *path* in the repository at *root*, independent
    of the working directory. Input problems are findings; the dataset is set only when it
    validates and its element balance closes."""
    root = Path(root)
    result = EstimateResult(root, path, source=source_revision(root, [path, *INPUTS]))
    spec, found = load_recipe(root, path)
    result.findings += found
    if spec is None:
        return result
    result.spec = spec  # type: ignore[assignment]  # the recipe, not an estimate
    result.output = spec.output or f"{DATASETS_DIR}/{spec.id}.yaml"
    chemistry = load_chemistry(root)
    result.findings += [f for f in chemistry.findings if f.level == "error"]
    if any(f.level == "error" for f in result.findings):
        return result
    try:
        dataset, energy = build(spec, chemistry, scale_up_defaults(), path, result.findings)
    except ValueError as failure:
        result.findings.append(
            _error(
                path,
                "cheme.lci-scale-up",
                f"{spec.id}: {failure}",
                hint="check the recipe against its source, the reactions and the materials' "
                "properties; the scale-up refuses what is outside its validity",
            )
        )
        return result
    result.energy = energy
    _step_lines(root, path, spec, result.findings)
    files = {
        p: "sha256:" + hashlib.sha256((root / p).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        for p in (path, *INPUTS)
        if (root / p).is_file()
    }
    dataset = dataset.model_copy(
        update={"provenance": dataset.provenance.model_copy(update={"files": files})}
    )
    balance = element_balance(dataset)
    result.balance = balance
    if not balance.closed:
        result.findings.append(_unbalanced(path, balance))
        return result
    result.dataset = LciDataset.model_validate(
        dataset.model_copy(
            update={
                "generation": dataset.generation.model_copy(update={"balance": balance.record()})
            }
        ).model_dump(by_alias=True)
    )
    result.findings += tier_findings(result.dataset, result.output, owner_maturity(root))
    return result


def _step_lines(root: Path, path: str, recipe: LabRecipe, findings: list[Finding]) -> None:
    """Give the recipe's findings about one step (``ids=[step]``) that step's line."""
    from chemeascode.foundation.yamlsource import _compose, _yaml_line

    try:
        doc = _compose(root / path)
    except (OSError, yaml.YAMLError):
        return
    index = {step.id: i for i, step in enumerate(recipe.steps)}
    for finding in findings:
        if finding.file == path and finding.line is None and finding.ids:
            at = index.get(finding.ids[0])
            if at is not None:
                finding.line = _yaml_line(doc, ["steps", at])


# -- properties ---------------------------------------------------------------------------------


class _Properties:
    """The components' properties per kg, with the defaults where materials.yaml has none."""

    def __init__(
        self, chemistry: Chemistry, defaults: ScaleUpDefaults, path: str, built: _Exchanges
    ):
        self.chemistry = chemistry
        self.values = defaults.values
        self.path = path
        self.built = built
        self.defaulted: dict[str, set[str]] = {}

    def molar_mass(self, name: str) -> float:
        found = self.chemistry.components.get(name)
        if found is None:
            raise ValueError(f"component {name} is not in process/materials.yaml")
        # A lump (ADR 0081) reads through its per-C-mol balance formula, as the balance does.
        formula = found.balance_formula()
        mass = (molar_mass(formula) if formula else None) or found.molar_mass
        if not mass:
            raise ValueError(f"component {name} has no readable formula (process/materials.yaml)")
        return mass

    def _default(self, name: str, rule: str, what: str) -> float:
        self.built.use(rule)
        self.defaulted.setdefault(what, set()).add(name)
        return self.values[rule].value

    def cp(self, name: str) -> float:
        """kJ/(kg K) of the liquid."""
        found = self.chemistry.components[name]
        if found.liquid_heat_capacity:
            return found.liquid_heat_capacity / self.molar_mass(name)
        return self._default(name, "default-heat-capacity", "liquid_heat_capacity")

    def density(self, name: str) -> float:
        """kg/m3 of the liquid."""
        found = self.chemistry.components[name]
        if found.liquid_molar_volume:
            return self.molar_mass(name) / found.liquid_molar_volume
        return self._default(name, "default-density", "liquid_molar_volume")

    def latent(self, name: str) -> float:
        """kJ/kg of vaporisation; refused without a value (no default latent heat)."""
        found = self.chemistry.components[name]
        if not found.heat_of_vaporization:
            raise ValueError(
                f"drying evaporates {name}, which has no heat_of_vaporization in "
                "process/materials.yaml (kJ/kmol, with its source)"
            )
        return found.heat_of_vaporization / self.molar_mass(name)

    def boiling(self, name: str) -> float | None:
        """Normal boiling point in degC, None when not given."""
        found = self.chemistry.components[name]
        return found.normal_boiling_point - 273.15 if found.normal_boiling_point else None

    def findings(self) -> list[Finding]:
        return [
            Finding(
                self.path,
                "warning",
                "cheme.lci-scale-up-property",
                f"no {what} in process/materials.yaml for {', '.join(sorted(names))}: the "
                f"scale-up takes the default ({'heat capacity' if 'heat' in what else 'density'})",
                ids=sorted(names),
                hint=f"give {what} with its source in process/materials.yaml",
            )
            for what, names in sorted(self.defaulted.items())
        ]


# -- the build ----------------------------------------------------------------------------------


def _lab_grams(material: RecipeMaterial, props: _Properties) -> float:
    if material.mass is not None:
        return material.mass
    assert material.volume is not None
    found = props.chemistry.components[material.component]
    if not found.liquid_molar_volume:
        raise ValueError(
            f"{material.component} is charged by volume: give its liquid_molar_volume in "
            "process/materials.yaml, or its mass"
        )
    return material.volume * props.density(material.component) / 1000.0  # mL * kg/m3 -> g


def build(
    recipe: LabRecipe,
    chemistry: Chemistry,
    defaults: ScaleUpDefaults,
    path: str,
    findings: list[Finding] | None = None,
) -> tuple[LciDataset, list[EnergyItem]]:
    """The dataset of *recipe* (without its balance record) and its energy items; warnings are
    appended to *findings*. Raises ValueError for a recipe the reactions cannot give or that is
    outside the method's validity."""
    findings = [] if findings is None else findings
    missing = [r for r in recipe.reactions if r not in chemistry.reactions]
    if missing:
        raise ValueError(f"reactions not in process/reactions.yaml: {', '.join(missing)}")
    values = defaults.values
    floor = defaults.floors[TIER]
    built = _Exchanges(chemistry, recipe.origin)
    props = _Properties(chemistry, defaults, path, built)
    for step in recipe.steps:
        for material in step.charge:
            props.molar_mass(material.component)  # every charged component has a formula
    props.molar_mass(recipe.product)
    formulas = chemistry.formulas()
    reactions = [chemistry.reactions[r] for r in recipe.reactions]
    scheme = " + ".join(recipe.reactions)
    balance = stoichiometric_balance(
        reactions, formulas, recipe.product, 1.0, recipe.key, recipe.selectivity or None
    )
    cited = recipe.source.source
    per_kg = 1.0 / recipe.isolated  # g in the lab -> kg per kg of the isolated product

    def default(name: str, note: str = "") -> dict[str, Any]:
        entry = values[name]
        built.use(name)
        status = "" if entry.status == "confirmed" else f" [{entry.status}]"
        return {
            "provenance": "assumed",
            "origin": "design-rule",
            "source": (f"{note}; " if note else "") + f"{defaults.rule(name)}{status}: "
            f"{entry.source}",
            "pedigree": Pedigree(scores=_floored(entry.pedigree, floor), rule=defaults.rule(name)),
        }

    def scaled(grams: float, what: str) -> dict[str, Any]:
        return {
            "provenance": "calculated",
            "source": f"{cited}: {grams:.6g} g {what} per {recipe.isolated:g} g isolated "
            f"{recipe.product}, kept per kg at industrial scale (Piccinno et al. 2016)",
            "source_id": recipe.source.source_id,
        }

    product = chemistry.components.get(recipe.product)
    built.add(
        DatasetExchange(
            key=f"product:{recipe.product}",
            title=product.name if product else recipe.product,
            type="product",
            amount=1.0,
            unit="kg",
            provenance="given",
            source=f"the reference flow: 1 kg of the isolated product ({cited}"
            + (f", purity {recipe.purity:g}" if recipe.purity is not None else "")
            + ")",
        ),
        recipe.product,
    )

    # -- reactants: the lab charge against the reactions at the isolated yield
    fed: dict[str, float] = {}
    fate_of: dict[str, RecipeMaterial] = {}
    for step in recipe.steps:
        for material in step.charge:
            if material.role != "reactant":
                continue
            name = material.component
            if material.stoichiometric:
                kg = balance.consumed.get(name)
                if kg is None:
                    raise ValueError(f"{name} is stoichiometric but the reactions consume none")
            else:
                kg = _lab_grams(material, props) * per_kg
            fed[name] = fed.get(name, 0.0) + kg
            if material.fate is not None:
                fate_of[name] = material
    stoichiometric = {m.component for s in recipe.steps for m in s.charge if m.stoichiometric}
    for name in sorted(balance.consumed):
        if name not in fed:
            raise ValueError(
                f"the reactions consume {name}, which the recipe does not charge as a reactant"
            )
    for name in sorted(fed):
        consumed = balance.consumed.get(name)
        if consumed is None:
            raise ValueError(
                f"{name} is charged as a reactant but {scheme} does not consume it: give it "
                "role solvent, catalyst or auxiliary"
            )
        if fed[name] < consumed * (1 - 1e-6):
            raise ValueError(
                f"the recipe charges {fed[name]:.4g} kg {name} per kg, less than {scheme} "
                f"consumes at the isolated yield ({consumed:.4g} kg): check the masses, the "
                "isolated mass and the stoichiometry"
            )
        found = chemistry.components.get(name)
        if name in stoichiometric:
            how: dict[str, Any] = {
                "provenance": "calculated",
                "source": f"stoichiometry of {scheme} at the isolated yield; {cited} gives no "
                "amount (stoichiometric, no excess)",
            }
        else:
            grams = fed[name] / per_kg
            how = scaled(grams, "charged")
        built.add(
            DatasetExchange(
                key=f"feed:{name}",
                title=found.name if found else name,
                type="input",
                amount=fed[name],
                unit="kg",
                **how,
            ),
            name,
        )
        left = fed[name] - consumed
        if left <= 1e-12:
            continue
        note = (
            f"unconverted {name}: charged {fed[name]:.4g} less consumed {consumed:.4g} kg per kg "
            "(the excess and the yield loss)"
        )
        chosen = fate_of.get(name)
        if chosen is not None:
            built.fate(
                name,
                chosen.fate,
                left,
                provenance="assumed",
                origin="estimate",
                source=f"{note}; {chosen.reason}",
            )
        else:
            built.fate(name, "waste", left, **default("unconverted-fate", note))

    # -- by-products of the reactions
    for name, kg in sorted(balance.formed.items()):
        if name == recipe.product:
            continue
        byproduct = recipe.byproducts.get(name)
        if byproduct is None:
            raise ValueError(
                f"the reactions form {name} ({kg:.4g} kg per kg): give its fate in byproducts "
                "(coproduct, air, water, wastewater, waste)"
            )
        how = {
            "provenance": "calculated",
            "source": f"stoichiometry of {scheme} at the isolated yield"
            + (f"; {byproduct.reason}" if byproduct.reason else ""),
        }
        if byproduct.fate == "coproduct":
            found = chemistry.components.get(name)
            built.add(
                DatasetExchange(
                    key=f"product:{name}",
                    title=found.name if found else name,
                    type="product",
                    amount=kg,
                    unit="kg",
                    properties=byproduct.properties,
                    **how,
                ),
                name,
            )
        else:
            built.fate(name, byproduct.fate, kg, **how)

    # -- solvents, catalysts, auxiliaries: the make-up in, the unrecovered part out
    recovered_kg: dict[str, float] = {}
    for step in recipe.steps:
        for material in step.charge:
            if material.role == "reactant":
                continue
            name = material.component
            grams = _lab_grams(material, props)
            used = grams * per_kg
            is_water = formulas.get(name, "") == WATER
            if material.recovery is not None:
                share = material.recovery.value
                share_how: dict[str, Any] = {
                    "provenance": "assumed",
                    "origin": "literature",
                    "source": f"recovery {share:g}: {material.recovery.source}; {material.reason}",
                    "source_id": material.recovery.source_id,
                }
            elif material.role == "solvent" and not is_water:
                share = values["solvent-recovery"].value
                share_how = default("solvent-recovery", f"recovery {share:g}")
            elif material.role == "solvent":
                share = 0.0  # water is not recovered: the input is what the recipe charges
                share_how = {"provenance": "calculated"}
            else:
                share = values["catalyst-fate"].value
                share_how = default("catalyst-fate", f"recovery {share:g}")
            if material.role == "solvent" and share > 0:
                recovered_kg[name] = recovered_kg.get(name, 0.0) + used * share
            make_up = used * (1 - share)
            if make_up <= 0:
                continue
            found = chemistry.components.get(name)
            what = f"{material.role} in step {step.id}" + (
                f", {share:g} recovered" if share else ""
            )
            given = scaled(grams, what)
            how = (
                {**share_how, "source": f"{given['source']}; {share_how['source']}"}
                if share_how["provenance"] == "assumed"
                else given
            )
            built.add(
                DatasetExchange(
                    key=f"feed:{name}",
                    title=found.name if found else name,
                    type="input",
                    amount=make_up,
                    unit="kg",
                    **how,
                ),
                name,
            )
            note = f"{material.role} of step {step.id} not recovered ({make_up:.4g} kg per kg)"
            if material.fate is not None:
                built.fate(
                    name,
                    material.fate,
                    make_up,
                    provenance="assumed",
                    origin="estimate",
                    source=f"{note}; {material.reason}",
                )
            elif material.role == "solvent" and is_water:
                built.fate(name, "wastewater", make_up, **default("water-fate", note))
            elif material.role == "solvent":
                built.fate(name, "waste", make_up, **default("solvent-fate", note))
            else:
                built.fate(name, "waste", make_up, **default("catalyst-fate", note))

    # -- energy
    energy = _energy(recipe, props, defaults, built, findings, path)
    steam = values["solvent-recovery-steam"].value * values["steam-latent-heat"].value / 3600
    for name, kg in sorted(recovered_kg.items()):
        built.use("solvent-recovery-steam")
        built.use("steam-latent-heat")
        energy.append(EnergyItem("work-up", f"distillation of {name}", "heat", kg * steam))
    findings += props.findings()
    for carrier, kind in (("electricity", "electricity"), ("heat", "heat")):
        items = [e for e in energy if e.carrier == carrier and e.kwh > 0]
        total = sum(e.kwh for e in items)
        if not items:
            continue
        built.use("energy-model")
        parts = "; ".join(f"{e.step} {e.operation} {e.kwh:.4g}" for e in items)
        how = default("energy-model", f"{parts} kWh per kg ({cited} conditions)")
        built.add(
            DatasetExchange(
                key=f"input:{carrier}",
                title="Electricity" if carrier == "electricity" else "Heat from steam",
                type="input",
                amount=total,
                unit="kWh",
                carrier=Carrier(
                    kind=kind,
                    source=""
                    if carrier == "electricity"
                    else "steam for heating, drying and solvent distillation; a heat flow in "
                    "kWh, not a fuel input",
                ),
                **how,
            )
        )

    exchanges = list(built.items.values())
    generation = Generation(
        tier=TIER,
        tier_label=TIER_LABEL,
        method=METHOD,
        defaults=defaults.label,
        defaults_used=built.used,
        spec=path,
        maturity_cap=TIER_MATURITY_CAP[TIER],  # type: ignore[arg-type]
        pedigree_floor=list(floor),
        dqr_floor=dqr_floor(floor),
        components=dict(sorted(built.components.items())),
        formulas={k: formulas[c] for k, c in sorted(built.components.items()) if c in formulas},
        balance={"closed": False, "tolerance": 1e-6},
    )
    name = product.name if product else recipe.product
    dataset = LciDataset.model_validate(
        {
            "schema": DATASET_SCHEMA,
            "kind": "lci_dataset",
            "id": recipe.id,
            "title": recipe.title or f"{name} (Tier 1b, scaled up from {cited})",
            "description": recipe.description
            or f"Tier 1b estimate: the lab recipe of {cited} scaled up to an industrial batch "
            "after the framework of Piccinno et al. 2016, with sourced and ASSUMED defaults; "
            "not derived from a design. The isolated-yield loss leaves as unconverted "
            "reactants.",
            "basis": f"1 kg of {name}",
            "location": recipe.location,
            "year": recipe.year,
            "boundary": "gate-to-gate, the recipe's steps with their energy, solvent recovery "
            "and waste fates (screening estimate)",
            "technology": recipe.technology
            or f"batch synthesis after {cited} (Tier 1b scale-up of {scheme})",
            "sources": [s.model_dump(by_alias=True) for s in recipe.sources],
            "exchanges": [e.model_dump(by_alias=True, exclude_none=True) for e in exchanges],
            "provenance": DatasetProvenance(
                generator="cheme assess lci-estimate --method piccinno", notes=f"recipe {path}"
            ).model_dump(),
            "generation": generation.model_dump(by_alias=True),
        }
    )
    return score(_document(dataset, recipe)), energy


def _vessel(nominal: float, defaults: ScaleUpDefaults) -> tuple[float, float]:
    """The diameter (m) and outer surface (m2) of a cylindrical vessel of *nominal* m3."""
    ratio = defaults.values["vessel-aspect-ratio"].value
    diameter = (4 * nominal / (math.pi * ratio)) ** (1 / 3)
    surface = math.pi * diameter * ratio * diameter + math.pi * diameter**2 / 2
    return diameter, surface


def _energy(
    recipe: LabRecipe,
    props: _Properties,
    defaults: ScaleUpDefaults,
    built: _Exchanges,
    findings: list[Finding],
    path: str,
) -> list[EnergyItem]:
    """The energy items per kg of the isolated product of every step's operations."""
    v = defaults.values

    def value(name: str) -> float:
        built.use(name)
        return v[name].value

    low, high = defaults.temperature
    for step in recipe.steps:
        for op in step.operations:
            if op.temperature is not None and not low <= op.temperature <= high:
                raise ValueError(
                    f"step {step.id}: {op.type} at {op.temperature:g} degC is outside the "
                    f"scale-up's validity ({low:g} to {high:g} degC)"
                )
            if (
                op.type == "vacuum"
                and op.pressure is not None
                and op.pressure < defaults.vacuum_min
            ):
                raise ValueError(
                    f"step {step.id}: vacuum at {op.pressure:g} kPa is below the vacuum "
                    f"default's validity ({defaults.vacuum_min:g} kPa)"
                )
    # the lab batches
    batches: list[_Batch] = []
    for step in recipe.steps:
        batch = _Batch()
        if step.carry == "all" and batches:
            batch.grams = dict(batches[-1].grams)
        elif step.carry == "product":
            batch.grams = {recipe.product: recipe.isolated}
        for material in step.charge:
            if material.stoichiometric:
                continue  # a gas under pressure: not part of the liquid batch
            grams = _lab_grams(material, props)
            batch.grams[material.component] = batch.grams.get(material.component, 0.0) + grams
        batches.append(batch)

    def volume(batch: _Batch) -> float:  # m3 in the lab
        return sum(g / 1000 / props.density(n) for n, g in batch.grams.items())

    volumes = [volume(b) for b in batches]
    if max(volumes, default=0.0) <= 0:
        raise ValueError("no step charges anything")
    filling = value("filling-degree")
    scale = value("reactor-volume") * filling / max(volumes)
    per_batch = recipe.isolated / 1000 * scale  # kg of product per industrial batch
    ambient = value("ambient-temperature")
    items: list[EnergyItem] = []
    temperature = ambient
    for step, batch, lab_volume in zip(recipe.steps, batches, volumes, strict=True):
        if step.carry != "all":
            temperature = ambient
        if not step.operations:
            continue
        mass = batch.mass / 1000 * scale  # kg in the industrial vessel
        if mass <= 0:
            raise ValueError(f"step {step.id} has operations but no batch")
        cp = sum(g * props.cp(n) for n, g in batch.grams.items()) / batch.mass
        nominal = lab_volume * scale / filling
        diameter, surface = _vessel(nominal, defaults)
        density = mass / (lab_volume * scale)
        solvents = {
            m.component
            for s in recipe.steps[: recipe.steps.index(step) + 1]
            for m in s.charge
            if m.role == "solvent" and m.component in batch.grams
        }

        def add(operation: str, carrier: str, kj: float, step: RecipeStep = step) -> None:
            if kj > 0:
                items.append(EnergyItem(step.id, operation, carrier, kj / 3600 / per_batch))

        def change(to: float, mass: float = mass, cp: float = cp) -> None:
            nonlocal temperature
            if to > temperature:
                add(
                    f"heating to {to:g} degC",
                    "heat",
                    mass * cp * (to - temperature) / value("heating-efficiency"),
                )
            elif to < temperature:
                limit = value("cooling-water-limit")
                cold = max(0.0, min(temperature, limit) - to)
                add(
                    f"cooling to {to:g} degC (below {limit:g} degC)",
                    "electricity",
                    mass * cp * cold / value("refrigeration-cop"),
                )
            temperature = to

        for op in step.operations:
            if op.type == "heat":
                assert op.temperature is not None
                if op.temperature < temperature - 1e-9:
                    raise ValueError(
                        f"step {step.id}: heat to {op.temperature:g} degC from "
                        f"{temperature:g} degC: use cool"
                    )
                change(op.temperature)
            elif op.type == "cool":
                assert op.temperature is not None
                if op.temperature > temperature + 1e-9:
                    raise ValueError(
                        f"step {step.id}: cool to {op.temperature:g} degC from "
                        f"{temperature:g} degC: use heat"
                    )
                change(op.temperature)
            elif op.type == "hold":
                assert op.temperature is not None and op.time is not None
                change(op.temperature)
                seconds = op.time * 3600
                loss = value("heat-loss-coefficient") * surface / 1000  # kW/K
                if temperature > ambient:
                    add(
                        f"heat loss at {temperature:g} degC for {op.time:g} h",
                        "heat",
                        loss * (temperature - ambient) * seconds / value("heating-efficiency"),
                    )
                elif temperature < value("cooling-water-limit"):
                    add(
                        f"heat gain at {temperature:g} degC for {op.time:g} h",
                        "electricity",
                        loss
                        * max(0.0, ambient - temperature)
                        * seconds
                        / value("refrigeration-cop"),
                    )
                if op.stirred:
                    impeller = value("impeller-diameter-ratio") * diameter
                    power = (
                        value("stirrer-power-number")
                        * density
                        * value("stirrer-speed") ** 3
                        * impeller**5
                        / 1000
                        / value("stirrer-efficiency")
                    )  # kW
                    add(f"stirring for {op.time:g} h", "electricity", power * seconds)
                boiling = [b for n in solvents if (b := props.boiling(n)) is not None]
                pressurised = op.pressure is not None and op.pressure > ATMOSPHERIC_KPA
                if boiling and temperature >= min(boiling) and not pressurised:
                    findings.append(
                        Finding(
                            path,
                            "warning",
                            "cheme.lci-scale-up-reflux",
                            f"step {step.id} holds {temperature:g} degC, at or above the "
                            f"normal boiling point of a solvent ({min(boiling):.4g} degC): the "
                            "boil-up under reflux is not estimated, only the vessel's heat loss",
                            ids=[step.id],
                            hint="add the reflux duty as a sourced exchange, or accept the "
                            "underestimate and state it",
                        )
                    )
                if pressurised:
                    findings.append(
                        Finding(
                            path,
                            "info",
                            "cheme.lci-scale-up-pressure",
                            f"step {step.id} runs at {op.pressure:g} kPa: compressing the gas "
                            "is not estimated (the gas enters at the pressure its background "
                            "dataset delivers)",
                            ids=[step.id],
                            hint="add a compression exchange with its source if it matters",
                        )
                    )
            elif op.type == "vacuum":
                assert op.time is not None
                add(
                    f"vacuum at {op.pressure:g} kPa for {op.time:g} h",
                    "electricity",
                    value("vacuum-power") * nominal * op.time * 3600,
                )
            elif op.type in ("filter", "centrifuge"):
                rule = "filtration-energy" if op.type == "filter" else "centrifugation-energy"
                # per t of dry solid: the isolated product
                items.append(EnergyItem(step.id, op.type, "electricity", value(rule) / 1000))
            elif op.type == "dry":
                assert op.temperature is not None
                if op.evaporate:
                    liquid = {n: g / recipe.isolated for n, g in op.evaporate.items()}
                    for n in liquid:
                        props.molar_mass(n)
                else:
                    total = sum(batch.grams.get(n, 0.0) for n in solvents)
                    if total <= 0:
                        raise ValueError(
                            f"step {step.id}: dry without evaporate, and the step has no solvent"
                        )
                    cake = value("filter-cake-liquid")
                    liquid = {n: cake * batch.grams[n] / total for n in solvents}
                kj_per_kg = sum(
                    kg * (props.cp(n) * max(0.0, op.temperature - ambient) + props.latent(n))
                    for n, kg in liquid.items()
                )
                items.append(
                    EnergyItem(
                        step.id,
                        f"drying at {op.temperature:g} degC",
                        "heat",
                        kj_per_kg / value("dryer-efficiency") / 3600,
                    )
                )
    return items


def _document(dataset: LciDataset, recipe: LabRecipe) -> LciDataset:
    """*dataset* with the recipe's documentation and what a scale-up estimate states."""
    given = recipe.documentation or DatasetDocumentation()
    update = {k: getattr(given, k) for k in given.model_dump(exclude_unset=True)}
    update.setdefault("uuid", str(_uuid.uuid5(NAMESPACE, f"scale-up/{recipe.id}")))
    update.setdefault("system_model", "cutoff")
    update.setdefault("modelling", Modelling(principle="attributional"))
    update.setdefault(
        "system_boundary",
        SystemBoundary(
            included=[
                "the reactants, solvents, catalysts and auxiliaries the recipe charges, per kg "
                "of the isolated product",
                "heating, heat loss, cooling below the cooling-water limit, stirring, vacuum, "
                "drying, filtration and the steam of solvent recovery",
                "the unrecovered solvent, the unconverted reactants and the spent catalyst to "
                "their treatment",
            ],
            excluded=[
                *(f"{item} (named by the source without an amount)" for item in recipe.omitted),
                "cooling water, process water for cleaning, nitrogen inerting, HVAC and "
                "infrastructure (not estimated: biases the inventory low)",
                "the reflux boil-up of steps held at the boiling point, and the compression of "
                "a gas reactant",
                "transport of the inputs",
            ],
            cutoff="screening estimate: no cut-off criterion applied",
            infrastructure="excluded",
            catalysts="included",
        ),
    )
    if dataset.year is not None:
        update.setdefault("time", DatasetTime(start=dataset.year))
        update.setdefault("valid_until", dataset.year + VALID_YEARS)
    return dataset.model_copy(update=update)
