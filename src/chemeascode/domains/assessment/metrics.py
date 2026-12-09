"""``cheme assess metrics``: mass-based green chemistry metrics of the plant per kg of product.

:func:`metrics_report` reads the flowsheet's feeds and products in one case
(:func:`.flows.terminals`), the consumables of ``lca/lca.yaml`` and the reactions of
``process/reactions.yaml``, and returns a :class:`MetricsReport`:

- **Process mass intensity** (PMI), kg of material entering the plant per kg of product, in
  total and by class (reagents, solvents, water, consumables), following the ACS GCI
  Pharmaceutical Roundtable convention (Jimenez-Gonzalez, Ponder, Broxterman and Manley 2011,
  "Using the Right Green Yardstick: Why Process Mass Intensity Is Used in the Pharmaceutical
  Industry To Drive More Sustainable Processes", Org. Process Res. Dev. 15:912-917). With
  ``by_step``, each top-level block's own fresh inputs per kg of the final product and its
  cumulative PMI (its own and every block upstream of it): the convergent form of the ACS GCI
  convergent PMI calculator, where the cumulative PMI of the last step is the route's PMI.
- **E-factors**: the complete E-factor cEF = PMI - 1 (solvents and water counted, no recycling)
  and the simple E-factor sEF (solvents and water left out), as defined by Roschangar, Sheldon
  and Senanayake 2015, "Overcoming barriers to green chemistry in the pharmaceutical industry -
  the Green Aspiration Level concept", Green Chem. 17:752-768; the E-factor itself is Sheldon's
  (Sheldon 2007, "The E Factor: fifteen years on", Green Chem. 9:1273-1283).
- **Solvent and water intensity** (kg per kg product) and what becomes of the solvents leaving
  the plant: recovered, incinerated, other waste treatment, emitted, left in the product, or
  unknown.
- **Atom economy** of each reaction (Trost 1991, "The atom economy - a search for synthetic
  efficiency", Science 254:1471-1477): the product's molar mass times its coefficient over the
  reactants' (coefficient times molar mass).
- **Reaction mass efficiency** of each reactive block or step (Constable, Curzons and
  Cunningham 2002, "Metrics to 'green' chemistry - which are the best?", Green Chem.
  4:521-527): the product's net formation over the reactants fed, in kg/h.

The **class** of a component is never guessed. It is, in this order: ``pmi_class`` declared in
``process/materials.yaml``; ``water`` for formula H2O; ``reagent`` for a reactant of a
reaction in ``process/reactions.yaml``; else unclassified, counted in the total and named by
``cheme.metrics-unclassified``. Feeds of category ``utility`` (steam, cooling water, power) are
not materials of the product and are left out, as are energy streams. A solvent recycled inside
the flowsheet counts by its make-up only (the feed crossing the boundary), whereas cEF is
defined without recycling (Roschangar et al. 2015): a once-through figure needs the solvent
modelled once through.

Rules (``cheme.metrics-*``): ``metrics-no-product`` (error: no reference product, or no mass of
it), ``metrics-missing-flow`` (error: a feed without flow), ``metrics-unsplit`` (warning: a feed
without composition, counted unclassified), ``metrics-unclassified`` (warning),
``metrics-consumable`` (warning: a consumable not counted: not in a mass unit, or its batches
unknown), ``metrics-lca`` (warning or info: ``lca/lca.yaml`` does not load, or is absent),
``metrics-product-basis`` (warning: the product's mass includes solvent or water; info: water
or solvent is incorporated into the product; either way a negative sEF is not reported),
``metrics-solvent-fate`` (warning: a product terminal carrying solvent whose fate is not
declared), ``metrics-molar-mass`` (warning: atom economy without the molar masses),
``metrics-out-of-range`` (error: an atom economy or RME above 1, which the data cannot give),
``metrics-rme-product`` (info: which product of a reactive node is the desired one is not
stated).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from chemeascode.domains.assessment.flows import Terminal, terminals
from chemeascode.domains.process import FLOWSHEET_FILE, MATERIALS_FILE
from chemeascode.domains.process.model import REACTIONS_FILE, Process, load, stream_flows
from chemeascode.foundation.findings import Finding
from chemeascode.foundation.provenance import SourceRevision, source_revision
from chemeascode.foundation.workspace import PLANT_FILE, NotAPlantRepository
from chemeascode.foundation.yamlsource import _compose, _yaml_line

LCA_FILE = "lca/lca.yaml"
RECIPE_FILE = "process/recipe.yaml"
#: What ``cheme assess metrics --write`` writes, beside the other checks.
METRICS_JSON = "checks/metrics.json"
METRICS_MD = "checks/metrics.md"
#: The files the metrics are computed from.
INPUTS = (PLANT_FILE, MATERIALS_FILE, FLOWSHEET_FILE, REACTIONS_FILE, RECIPE_FILE, LCA_FILE)
#: The PMI classes, in report order (ACS GCI: reagents, solvents, water; consumables from
#: lca/lca.yaml; unclassified only while a component's class is missing).
CLASSES = ("reagents", "solvents", "water", "consumables", "unclassified")
_PLURAL = {"reagent": "reagents", "solvent": "solvents", "water": "water"}
#: Where a solvent leaving the plant goes.
FATES = ("recovered", "incinerated", "other_waste", "emitted", "in_product", "unknown")
#: A product terminal's category -> the fate of the solvent it carries (lca/lca.yaml's
#: treatment of that product, when given, decides first).
_CATEGORY_FATE = {
    "by_product": "recovered",
    "product": "recovered",
    "wastewater": "other_waste",
    "solid_waste": "other_waste",
    "off_gas": "emitted",
    "emission": "emitted",
}


class UnknownProduct(ValueError):
    """The product asked for is not a product of the flowsheet."""


class UnknownCase(ValueError):
    """The case asked for is not declared in the flowsheet."""


@dataclass
class ComponentClass:
    """The PMI class of one component entering the plant, and the rule that gave it."""

    component: str
    pmi_class: str
    rule: str
    kg_h: float


@dataclass
class StepMetrics:
    """One top-level block of the flowsheet: its own fresh inputs per kg of final product."""

    block: str
    title: str
    #: kg per kg of the final product, by class.
    by_class: dict[str, float]
    #: The blocks whose streams reach this one, directly or through others.
    upstream: list[str]
    #: Its own PMI and every upstream block's: kg per kg of the final product.
    cumulative: float

    @property
    def pmi(self) -> float:
        return sum(self.by_class.values())


@dataclass
class AtomEconomy:
    """The atom economy of one reaction for each of its products (0..1)."""

    reaction: str
    by_product: dict[str, float]
    #: The desired product, when it is the only one or the reference product's component.
    desired: str | None


@dataclass
class ReactionMassEfficiency:
    """Net formation of the desired product over the mass of reactants fed, in one node."""

    node: str
    product: str
    reactants: list[str]
    reactants_kg_h: float
    product_kg_h: float
    rme: float | None


@dataclass
class MetricsReport:
    """The green metrics of one case, with what they were computed from."""

    root: Path
    case: str | None = None
    #: The reference product (a product terminal id) and, optionally, its component.
    product: str | None = None
    component: str | None = None
    #: kg/h of the reference product (or of its component in the product's streams).
    product_kg_h: float | None = None
    #: kg/h entering the plant, by class.
    inputs_kg_h: dict[str, float] = field(default_factory=dict)
    classes: list[ComponentClass] = field(default_factory=list)
    #: kg/h of each consumable counted.
    consumables_kg_h: dict[str, float] = field(default_factory=dict)
    #: Feeds left out (utilities).
    excluded: list[str] = field(default_factory=list)
    #: kg/h of solvent leaving the plant, by fate.
    solvent_fate_kg_h: dict[str, float] = field(default_factory=dict)
    steps: list[StepMetrics] = field(default_factory=list)
    atom_economy: list[AtomEconomy] = field(default_factory=list)
    rme: list[ReactionMassEfficiency] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    source: SourceRevision = field(default_factory=lambda: SourceRevision(None))

    @property
    def loaded(self) -> bool:
        return self.product_kg_h is not None and not any(
            f.level == "error" and f.rule in _FATAL for f in self.findings
        )

    def per_kg(self, kg_h: float) -> float:
        return kg_h / self.product_kg_h if self.product_kg_h else float("nan")

    @property
    def pmi_by_class(self) -> dict[str, float]:
        return {c: self.per_kg(self.inputs_kg_h.get(c, 0.0)) for c in CLASSES}

    @property
    def pmi(self) -> float:
        return sum(self.pmi_by_class.values())

    @property
    def cef(self) -> float:
        """Complete E-factor: PMI - 1 (Roschangar et al. 2015)."""
        return self.pmi - 1.0

    @property
    def sef(self) -> float | None:
        """Simple E-factor: solvents and water left out (Roschangar et al. 2015); None when
        negative (the product's mass includes solvent or water: cheme.metrics-product-basis)."""
        by_class = self.pmi_by_class
        value = sum(v for c, v in by_class.items() if c not in ("solvents", "water")) - 1.0
        return value if value >= -1e-9 else None

    @property
    def solvent_intensity(self) -> float:
        return self.pmi_by_class["solvents"]

    @property
    def water_intensity(self) -> float:
        return self.pmi_by_class["water"]

    def as_dict(self) -> dict[str, Any]:
        """Everything, JSON-ready (``--json``; ``checks/metrics.json`` without the commit)."""
        loaded = self.loaded
        return {
            "case": self.case,
            "product": self.product,
            "component": self.component,
            "basis": "kg per kg of product",
            "product_kg_h": _num(self.product_kg_h),
            "pmi": _num(self.pmi) if loaded else None,
            "pmi_by_class": {c: _num(v) for c, v in self.pmi_by_class.items()} if loaded else None,
            "cef": _num(self.cef) if loaded else None,
            "sef": _num(self.sef) if loaded else None,
            "solvent_intensity": _num(self.solvent_intensity) if loaded else None,
            "water_intensity": _num(self.water_intensity) if loaded else None,
            "solvent_fate": {f: _num(self.per_kg(v)) for f, v in self.solvent_fate_kg_h.items()}
            if loaded
            else None,
            "inputs_kg_h": {c: _num(self.inputs_kg_h.get(c, 0.0)) for c in CLASSES},
            "classes": [{**asdict(c), "kg_h": _num(c.kg_h)} for c in self.classes],
            "consumables_kg_h": {k: _num(v) for k, v in self.consumables_kg_h.items()},
            "excluded": self.excluded,
            "steps": [
                {
                    "block": s.block,
                    "title": s.title,
                    "pmi": _num(s.pmi),
                    "by_class": {c: _num(v) for c, v in s.by_class.items()},
                    "upstream": s.upstream,
                    "cumulative_pmi": _num(s.cumulative),
                }
                for s in self.steps
            ]
            if loaded
            else [],
            "atom_economy": [
                {
                    "reaction": a.reaction,
                    "by_product": {p: _num(v) for p, v in a.by_product.items()},
                    "desired": a.desired,
                }
                for a in self.atom_economy
            ],
            "rme": [
                {
                    "node": r.node,
                    "product": r.product,
                    "reactants": r.reactants,
                    "reactants_kg_h": _num(r.reactants_kg_h),
                    "product_kg_h": _num(r.product_kg_h),
                    "rme": _num(r.rme),
                }
                for r in self.rme
            ],
            "findings": [{**asdict(f), "id": f.id} for f in self.findings],
            "inputs": dict(self.source.fingerprints),
        }

    def to_json(self) -> str:
        return json.dumps(self.as_dict(), indent=2) + "\n"


#: Findings that leave no PMI to report.
_FATAL = ("cheme.metrics-no-product", "cheme.metrics-missing-flow")


def _num(value: float | None) -> float | None:
    """Six significant digits: the same text on every platform."""
    return None if value is None else float(f"{value:.6g}")


def metrics_report(
    root: Path,
    case: str | None = None,
    product: str | None = None,
    component: str | None = None,
) -> MetricsReport:
    """The green metrics of the plant repository at *root* in *case* (default: the case of
    ``lca/lca.yaml``, else the flowsheet's default), per kg of *product* (default: the
    functional unit's product of ``lca/lca.yaml``, else the one product terminal of category
    ``product``) or, with *component*, per kg of that component in the product's streams.

    Raises :class:`NotAPlantRepository` without ``plant.yaml``, :class:`UnknownCase` and
    :class:`UnknownProduct` for a case or product the flowsheet does not declare. Inputs that
    are missing or do not load are findings; ``loaded`` is then False."""
    root = Path(root)
    if not (root / PLANT_FILE).is_file():
        raise NotAPlantRepository(f"No {PLANT_FILE} in {root}.")
    report = MetricsReport(root, source=source_revision(root, INPUTS))
    process, found = load(root)
    report.findings += [f for f in found if f.level == "error"]
    if process is None:
        report.findings.append(
            Finding(
                FLOWSHEET_FILE,
                "error",
                "cheme.metrics-no-product",
                f"no {FLOWSHEET_FILE} that loads: nothing to measure",
                hint="write the flowsheet (skill process-design), then cheme validate",
            )
        )
        return report
    lca, lca_findings = _load_lca(root)
    report.findings += lca_findings
    fs = process.flowsheet
    cases = [c.id for c in fs.cases]
    case = case or (lca.get("case") if lca else None) or fs.default_case()
    if case not in cases:
        raise UnknownCase(f"unknown case {case!r}; cases: {', '.join(cases)}")
    report.case = case
    products = {p.id: p for p in fs.products}
    if product is not None and product not in products:
        raise UnknownProduct(f"unknown product {product!r}; products: {', '.join(products)}")
    report.product = product or _reference_product(process, lca, report)
    report.component = component
    if report.product is None:
        return report
    ends = {t.key: t for t in terminals(process, case)}
    _product_mass(process, ends[f"product:{report.product}"], component, report)
    classes = _classes(process)
    _inputs(process, ends, classes, report)
    if lca is not None:
        _consumables(process, lca, case, report)
    _solvent_fate(process, ends, classes, lca, report)
    _basis_check(process, ends, classes, report)
    _steps(process, case, classes, report)
    _atom_economy(process, component, report)
    _rme(process, case, component, report)
    return report


# -- inputs -------------------------------------------------------------------------------------


def _load_lca(root: Path) -> tuple[dict[str, Any] | None, list[Finding]]:
    """lca/lca.yaml as validated data (None when absent or not loading), with its finding."""
    from chemeascode.domains.assessment.lca.schemas import LcaFile

    path = root / LCA_FILE
    if not path.is_file():
        return None, [
            Finding(
                LCA_FILE,
                "info",
                "cheme.metrics-lca",
                f"no {LCA_FILE}: consumables are not counted in the PMI",
                hint="declare the consumables (adsorbents, filter aids, cleaning agents) there "
                "(skill lca)",
            )
        ]
    try:
        model = LcaFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    except (OSError, UnicodeDecodeError, yaml.YAMLError, ValidationError) as failure:
        first = " ".join(str(failure).splitlines()[:2])
        return None, [
            Finding(
                LCA_FILE,
                "warning",
                "cheme.metrics-lca",
                f"{LCA_FILE} does not load ({first}): its product and consumables are not read",
                hint="cheme validate names the line",
            )
        ]
    try:
        doc = _compose(path)
    except yaml.YAMLError:
        doc = None
    return {"model": model, "case": model.case, "doc": doc}, []


def _reference_product(process: Process, lca: dict[str, Any] | None, report: MetricsReport):
    fs = process.flowsheet
    if lca is not None:
        named = lca["model"].functional_unit.product
        if named in {p.id for p in fs.products}:
            return named
        report.findings.append(
            Finding(
                LCA_FILE,
                "error",
                "cheme.metrics-no-product",
                f"functional_unit.product {named} is not a product of {FLOWSHEET_FILE}",
                hint="name a product terminal there, or give --product",
            )
        )
        return None
    main = [p.id for p in fs.products if p.category == "product"]
    if not main and len(fs.products) == 1 and fs.products[0].category is None:
        main = [fs.products[0].id]  # the plant's only product: no choice to make
    if len(main) == 1:
        return main[0]
    report.findings.append(
        Finding(
            FLOWSHEET_FILE,
            "error",
            "cheme.metrics-no-product",
            "no reference product: "
            + (
                f"{len(main)} products of category product ({', '.join(main)})"
                if main
                else "no product of category product"
            )
            + f" and no {LCA_FILE}",
            hint="give --product, or the functional_unit of lca/lca.yaml, or category: product "
            "on exactly one product",
        )
    )
    return None


def _product_mass(
    process: Process, terminal: Terminal, component: str | None, report: MetricsReport
) -> None:
    where = _line(process.flowsheet_doc, "products", report.product, process.flowsheet.products)
    if terminal.missing:
        report.findings.append(
            Finding(
                FLOWSHEET_FILE,
                "error",
                "cheme.metrics-no-product",
                f"product {report.product}: no mass flow ({', '.join(terminal.missing[:4])})",
                line=where,
                ids=[report.product or ""],
                hint="give the product stream's flow (cheme process propagate)",
            )
        )
        return
    if component is None:
        mass = terminal.per_hour
    elif terminal.unsplit:
        report.findings.append(
            Finding(
                FLOWSHEET_FILE,
                "error",
                "cheme.metrics-no-product",
                f"product {report.product}: component {component} cannot be counted "
                f"({', '.join(terminal.unsplit[:4])})",
                line=where,
                ids=[report.product or ""],
                hint="give the product stream's composition and the molar masses",
            )
        )
        return
    else:
        mass = terminal.components.get(component, 0.0)
    if mass <= 0:
        report.findings.append(
            Finding(
                FLOWSHEET_FILE,
                "error",
                "cheme.metrics-no-product",
                f"product {report.product}"
                + (f" carries no {component}" if component else " has no mass flow"),
                line=where,
                ids=[report.product or ""],
                hint="check the product and --component",
            )
        )
        return
    report.product_kg_h = mass


def _line(doc: Any, key: str, ident: str | None, items: list[Any]) -> int | None:
    index = next((i for i, item in enumerate(items) if item.id == ident), None)
    return _yaml_line(doc, [key, index]) if index is not None else None


def _node_line(process: Process, node_id: str) -> int | None:
    """The line of block or step *node_id* in the flowsheet."""
    fs = process.flowsheet
    return _line(process.flowsheet_doc, "steps", node_id, fs.steps) or _line(
        process.flowsheet_doc, "blocks", node_id, fs.blocks
    )


def _reaction_line(process: Process, reaction_id: str) -> int | None:
    reactions = process.reactions.reactions if process.reactions else []
    return _line(process.reactions_doc, "reactions", reaction_id, reactions)


def _component_line(process: Process, name: str | None) -> int | None:
    components = process.materials.components if process.materials else []
    return _line(process.materials_doc, "components", name, components)


def _classes(process: Process) -> dict[str, tuple[str, str]]:
    """Component id -> (class, rule): declared, water by formula, reactant of a reaction."""
    reactants: dict[str, str] = {}
    for reaction in process.reactions.reactions if process.reactions else []:
        if reaction.kind != "reaction":
            continue
        for name, nu in reaction.stoichiometry.items():
            if nu < 0:
                reactants.setdefault(name, reaction.id)
    found: dict[str, tuple[str, str]] = {}
    for comp in process.components().values():
        if comp.pmi_class is not None:
            found[comp.id] = (_PLURAL[comp.pmi_class], f"declared pmi_class {comp.pmi_class}")
        elif comp.formula.replace(" ", "") == "H2O":
            found[comp.id] = ("water", "formula H2O")
        elif comp.id in reactants:
            found[comp.id] = ("reagents", f"reactant of {reactants[comp.id]}")
    return found


def _inputs(
    process: Process,
    ends: dict[str, Terminal],
    classes: dict[str, tuple[str, str]],
    report: MetricsReport,
) -> None:
    fs = process.flowsheet
    totals = dict.fromkeys(CLASSES, 0.0)
    per_component: dict[str, float] = {}
    unclassified: dict[str, float] = {}
    for feed in fs.feeds:
        terminal = ends[f"feed:{feed.id}"]
        if feed.category == "utility" or terminal.kind == "energy" or not terminal.streams:
            if terminal.streams:
                report.excluded.append(feed.id)
            continue
        where = _line(process.flowsheet_doc, "feeds", feed.id, fs.feeds)
        if terminal.missing:
            report.findings.append(
                Finding(
                    FLOWSHEET_FILE,
                    "error",
                    "cheme.metrics-missing-flow",
                    f"feed {feed.id}: no mass flow ({', '.join(terminal.missing[:4])}): the "
                    "PMI cannot be computed",
                    line=where,
                    ids=[feed.id],
                    hint="give the feed stream's flow (and composition)",
                )
            )
            continue
        if terminal.unsplit:
            totals["unclassified"] += terminal.per_hour
            report.findings.append(
                Finding(
                    FLOWSHEET_FILE,
                    "warning",
                    "cheme.metrics-unsplit",
                    f"feed {feed.id}: {terminal.per_hour:.6g} kg/h without composition "
                    f"({', '.join(terminal.unsplit[:4])}): counted unclassified",
                    line=where,
                    ids=[feed.id],
                    hint="give the feed's composition and the components' molar masses",
                )
            )
            continue
        for name, kg_h in terminal.components.items():
            if kg_h <= 0:
                continue
            per_component[name] = per_component.get(name, 0.0) + kg_h
            if name in classes:
                totals[classes[name][0]] += kg_h
            else:
                totals["unclassified"] += kg_h
                unclassified[name] = unclassified.get(name, 0.0) + kg_h
    for name, kg_h in per_component.items():
        pmi_class, rule = classes.get(name, ("unclassified", "no rule applies"))
        report.classes.append(ComponentClass(name, pmi_class, rule, kg_h))
    comps = list(process.components())
    for name, kg_h in unclassified.items():
        report.findings.append(
            Finding(
                MATERIALS_FILE,
                "warning",
                "cheme.metrics-unclassified",
                f"component {name} enters the plant ({kg_h:.6g} kg/h) but is neither declared "
                "(pmi_class), water (formula H2O) nor a reactant of process/reactions.yaml: "
                "counted unclassified",
                line=_yaml_line(process.materials_doc, ["components", comps.index(name)])
                if name in comps
                else None,
                ids=[name],
                hint="declare pmi_class: reagent, solvent or water on the component",
            )
        )
    report.inputs_kg_h = totals


def _consumables(process: Process, lca: dict[str, Any], case: str, report: MetricsReport) -> None:
    """The consumables of lca/lca.yaml in kg/h of operation (as the LCA inventory counts them)."""
    from chemeascode.foundation.units import LCI_UNITS

    model = lca["model"]
    operation = model.operation
    batches: tuple[float, float, list[Any]] | None = None
    for item in model.consumables:
        line = _line(lca.get("doc"), "consumables", item.id, model.consumables)
        kind, factor = LCI_UNITS.get(item.unit, (None, 1.0))
        if kind != "mass":
            report.findings.append(
                Finding(
                    LCA_FILE,
                    "warning",
                    "cheme.metrics-consumable",
                    f"consumable {item.id} is in {item.unit}, not a mass: not counted in the PMI",
                    line=line,
                    ids=[item.id],
                    hint="give it in kg (a volume times its sourced density)",
                )
            )
            continue
        per_hour = 0.0
        if item.column is not None:
            # A column's resin, as the LCA inventory counts it (ADR 0083): bed loaded per hour
            # of flows over its lifetime in cycles.
            from chemeascode.domains.process.columns import ColumnError, resin_per_hour

            try:
                per_hour = resin_per_hour(process, item.column, case)[0]
            except ColumnError as failure:
                report.findings.append(
                    Finding(
                        LCA_FILE,
                        "warning",
                        "cheme.metrics-consumable",
                        f"consumable {item.id}: no resin use from column {item.column} "
                        f"({failure}): not counted in the PMI",
                        line=line,
                        ids=[item.id],
                        hint="name a column step whose load is known and whose resin gives "
                        "bulk_density (cheme process columns)",
                    )
                )
                continue
        elif item.from_recipe is not None:  # ADR 0090: the recipe's uses, as the LCA counts them
            from chemeascode.domains.assessment.lca.inventory import _matches

            batches = batches or _batches(process, case)
            uses = batches[2] if batches is not None else []
            matched = [u for u in uses if _matches(u.key, item.from_recipe)]
            wrong = [u.key for u in matched if u.unit != "kg"]
            if batches is None or not matched or wrong:
                report.findings.append(
                    Finding(
                        LCA_FILE,
                        "warning",
                        "cheme.metrics-consumable",
                        f"consumable {item.id}: from_recipe "
                        + (
                            f"but {RECIPE_FILE} gives no batches per year"
                            if batches is None
                            else f"matches {', '.join(wrong)}, not in kg"
                            if wrong
                            else f"{', '.join(item.from_recipe)} matches no use of {RECIPE_FILE}"
                        )
                        + ": not counted in the PMI",
                        line=line,
                        ids=[item.id],
                        hint="cheme process recipe lists the uses' keys and units; match uses "
                        "in kg",
                    )
                )
                continue
            per_hour = sum(u.amount for u in matched) * batches[0] / batches[1]
        elif item.per_batch is not None:
            batches = batches or _batches(process, case)
            if batches is None:
                report.findings.append(
                    Finding(
                        LCA_FILE,
                        "warning",
                        "cheme.metrics-consumable",
                        f"consumable {item.id} is per batch, but {RECIPE_FILE} gives no "
                        "batches per year: not counted in the PMI",
                        line=line,
                        ids=[item.id],
                        hint="write the recipe (cheme process recipe), or give per_year",
                    )
                )
                continue
            per_hour = item.per_batch * factor * batches[0] / batches[1]
        elif operation is not None:
            per_year = item.per_year or 0.0
            if item.per_replacement is not None and item.every_years:
                per_year = item.per_replacement / item.every_years
            per_hour = per_year * factor / operation.hours_per_year
        if item.initial_charge and operation is not None:
            per_hour += (
                item.initial_charge * factor / operation.life_years / operation.hours_per_year
            )
        report.consumables_kg_h[item.id] = per_hour
        report.inputs_kg_h["consumables"] += per_hour


def _batches(process: Process, case: str) -> tuple[float, float, list[Any]] | None:
    """(batches per year, hours per year, the uses per batch) of process/recipe.yaml, or None."""
    from chemeascode.domains.process.recipe import evaluate, load_recipe

    recipe, doc, _ = load_recipe(process.root)
    if recipe is None:
        return None
    result = evaluate(process, recipe, doc, case)
    if result is None or not result.batches_per_year:
        return None
    return result.batches_per_year, result.hours_per_year, result.uses


def _fate(process: Process, terminal_id: str, lca: dict[str, Any] | None) -> str:
    if lca is not None:
        flow = next(
            (f for f in lca["model"].flows if f.key == f"product:{terminal_id}"),
            None,
        )
        if flow is not None and flow.emission:
            return "emitted"
        if flow is not None and flow.treatment is not None:
            if flow.treatment.kind in ("recyclable", "byproduct"):
                return "recovered"
            return "incinerated" if "inciner" in flow.treatment.route.lower() else "other_waste"
    node = next(p for p in process.flowsheet.products if p.id == terminal_id)
    return _CATEGORY_FATE.get(node.category or "", "unknown")


def _solvent_fate(
    process: Process,
    ends: dict[str, Terminal],
    classes: dict[str, tuple[str, str]],
    lca: dict[str, Any] | None,
    report: MetricsReport,
) -> None:
    fs = process.flowsheet
    fates = dict.fromkeys(FATES, 0.0)
    for node in fs.products:
        terminal = ends[f"product:{node.id}"]
        solvent = sum(
            kg_h
            for name, kg_h in terminal.components.items()
            if classes.get(name, ("",))[0] == "solvents"
        )
        if solvent <= 0:
            continue
        fate = "in_product" if node.id == report.product else _fate(process, node.id, lca)
        fates[fate] += solvent
        if fate == "unknown":
            report.findings.append(
                Finding(
                    FLOWSHEET_FILE,
                    "warning",
                    "cheme.metrics-solvent-fate",
                    f"product {node.id} carries {solvent:.6g} kg/h of solvent, but neither its "
                    "category nor a treatment in lca/lca.yaml says whether it is recovered or "
                    "incinerated",
                    line=_line(process.flowsheet_doc, "products", node.id, fs.products),
                    ids=[node.id],
                    hint="give it category: by_product (recovered), wastewater, solid_waste or "
                    "off_gas, or a treatment (kind, route: incineration) in lca/lca.yaml",
                )
            )
    report.solvent_fate_kg_h = fates


def _basis_check(
    process: Process,
    ends: dict[str, Terminal],
    classes: dict[str, tuple[str, str]],
    report: MetricsReport,
) -> None:
    """A product counted with its solvent or water: sEF is then not meaningful."""
    if report.product_kg_h is None:
        return
    if report.component is not None:
        if report.sef is None:
            report.findings.append(
                Finding(
                    FLOWSHEET_FILE,
                    "info",
                    "cheme.metrics-product-basis",
                    "the inputs other than solvents and water weigh less than the "
                    f"{report.component} made: water or a solvent is incorporated into the "
                    "product (a hydrolysis, a hydrate), so the simple E-factor is negative and "
                    "not reported",
                    line=_component_line(process, report.component),
                    ids=[report.component],
                    hint="report cEF; declare the reacting water pmi_class: reagent if it "
                    "should count as one",
                )
            )
        return
    terminal = ends[f"product:{report.product}"]
    carried = sorted(
        name
        for name, kg_h in terminal.components.items()
        if kg_h > 0 and classes.get(name, ("",))[0] in ("solvents", "water")
    )
    if carried:
        report.findings.append(
            Finding(
                FLOWSHEET_FILE,
                "warning",
                "cheme.metrics-product-basis",
                f"the product {report.product} is counted with its {', '.join(carried)}: the "
                "metrics are per kg of the stream, not of the product"
                + ("; sEF is negative and not reported" if report.sef is None else ""),
                line=_line(
                    process.flowsheet_doc, "products", report.product, process.flowsheet.products
                ),
                ids=[report.product or ""],
                hint="give --component with the product's component id",
            )
        )


# -- per step -----------------------------------------------------------------------------------


def _steps(
    process: Process, case: str, classes: dict[str, tuple[str, str]], report: MetricsReport
) -> None:
    """Each top-level block's fresh inputs and its cumulative PMI (convergent routes)."""
    fs = process.flowsheet
    blocks = [b for b in fs.blocks if process.home(b.id) is None]
    if not blocks or report.product_kg_h is None:
        return
    feeds = {f.id: f for f in fs.feeds}
    own = {b.id: dict.fromkeys(CLASSES, 0.0) for b in blocks}
    feeding: dict[str, set[str]] = {b.id: set() for b in blocks}
    for stream in fs.streams:
        if stream.kind != "material":
            continue
        a, b = process.ends(stream)
        if a is None or b is None or a.node not in process.kinds or b.node not in process.kinds:
            continue
        source, target = process.top(a.node), process.top(b.node)
        if source in feeding and target in feeding and source != target:
            feeding[target].add(source)
        feed = feeds.get(a.node)
        if feed is None or target not in own or feed.category == "utility":
            continue
        flows = stream_flows(process, stream, case)
        if flows.total is None:
            continue
        if flows.components is None:
            own[target]["unclassified"] += flows.total
            continue
        for name, kg_h in flows.components.items():
            own[target][classes.get(name, ("unclassified",))[0]] += kg_h
    for block in blocks:
        upstream: list[str] = []
        todo = sorted(feeding[block.id])
        while todo:
            at = todo.pop(0)
            if at in upstream or at == block.id:
                continue
            upstream.append(at)
            todo += sorted(feeding[at])
        by_class = {c: report.per_kg(v) for c, v in own[block.id].items()}
        cumulative = sum(by_class.values()) + sum(
            report.per_kg(sum(own[u].values())) for u in upstream
        )
        report.steps.append(
            StepMetrics(block.id, block.title, by_class, sorted(upstream), cumulative)
        )


# -- reactions ----------------------------------------------------------------------------------


def _atom_economy(process: Process, component: str | None, report: MetricsReport) -> None:
    comps = process.components()
    for reaction in process.reactions.reactions if process.reactions else []:
        if reaction.kind != "reaction":
            continue
        masses = {n: getattr(comps.get(n), "molar_mass", None) for n in reaction.stoichiometry}
        lacking = sorted(n for n, m in masses.items() if not m)
        if lacking:
            report.findings.append(
                Finding(
                    MATERIALS_FILE,
                    "warning",
                    "cheme.metrics-molar-mass",
                    f"reaction {reaction.id}: no molar_mass of {', '.join(lacking)}: no atom "
                    "economy",
                    line=_component_line(process, lacking[0]),
                    ids=[reaction.id, *lacking],
                    hint="give each component's molar_mass in kg/kmol",
                )
            )
            continue
        reactants = sum(
            -nu * (masses[n] or 0.0) for n, nu in reaction.stoichiometry.items() if nu < 0
        )
        products = {
            n: nu * (masses[n] or 0.0) / reactants
            for n, nu in reaction.stoichiometry.items()
            if nu > 0
        }
        high = sorted(n for n, v in products.items() if v > 1.0 + 1e-6)
        if high:
            report.findings.append(
                Finding(
                    REACTIONS_FILE,
                    "error",
                    "cheme.metrics-out-of-range",
                    f"reaction {reaction.id}: atom economy of {', '.join(high)} above 1: the "
                    "stoichiometry or the molar masses do not balance",
                    line=_reaction_line(process, reaction.id),
                    ids=[reaction.id],
                    hint="cheme validate checks the element balance",
                )
            )
            continue
        desired = (
            next(iter(products))
            if len(products) == 1
            else component
            if component in products
            else None
        )
        report.atom_economy.append(AtomEconomy(reaction.id, products, desired))


def _crossing(process: Process, node: str, case: str) -> tuple[list[Any], list[Any]]:
    """The flows into and out of *node* (as :func:`process.model.balance_of` counts them)."""
    kind = process.kinds.get(node, "block")

    def inside(node_id: str) -> bool:
        return node_id == node if kind == "step" else process.within(node_id, node)

    flows_in, flows_out = [], []
    for stream in process.flowsheet.streams:
        if stream.kind != "material":
            continue
        a, b = process.ends(stream)
        if a is None or b is None or a.node not in process.kinds or b.node not in process.kinds:
            continue
        if inside(a.node) == inside(b.node):
            continue
        (flows_in if inside(b.node) else flows_out).append(stream_flows(process, stream, case))
    return flows_in, flows_out


def _rme(process: Process, case: str, component: str | None, report: MetricsReport) -> None:
    declared = process.reactions.by_id() if process.reactions else {}
    for node_id, node in process.nodes.items():
        names = [n for n in getattr(node, "reactions", None) or [] if n in declared]
        reactions = [declared[n] for n in names if declared[n].kind == "reaction"]
        if not reactions:
            continue
        reactants = sorted({n for r in reactions for n, nu in r.stoichiometry.items() if nu < 0})
        formed = sorted({n for r in reactions for n, nu in r.stoichiometry.items() if nu > 0})
        candidates = [n for n in formed if n not in reactants]
        if component in formed:
            product = component
        elif len(candidates) == 1:
            product = candidates[0]
        else:
            report.findings.append(
                Finding(
                    FLOWSHEET_FILE,
                    "info",
                    "cheme.metrics-rme-product",
                    f"{process.kinds[node_id]} {node_id} forms {', '.join(formed)}: which is "
                    "the desired product is not stated, so no reaction mass efficiency",
                    line=_node_line(process, node_id),
                    ids=[node_id],
                    hint="give --component with the desired product's id",
                )
            )
            continue
        flows_in, flows_out = _crossing(process, node_id, case)
        every = flows_in + flows_out
        if not every or any(f.components is None for f in every):
            report.findings.append(
                Finding(
                    FLOWSHEET_FILE,
                    "info",
                    "cheme.metrics-rme-product",
                    f"{process.kinds[node_id]} {node_id}: its streams lack flows or "
                    "compositions, so no reaction mass efficiency",
                    line=_node_line(process, node_id),
                    ids=[node_id],
                    hint="cheme process propagate fills the outlets",
                )
            )
            continue
        fed = sum((f.components or {}).get(n, 0.0) for f in flows_in for n in reactants)
        made = sum((f.components or {}).get(product, 0.0) for f in flows_out) - sum(
            (f.components or {}).get(product, 0.0) for f in flows_in
        )
        rme = made / fed if fed > 0 else None
        if rme is not None and rme > 1.0 + 1e-6:
            report.findings.append(
                Finding(
                    FLOWSHEET_FILE,
                    "error",
                    "cheme.metrics-out-of-range",
                    f"{process.kinds[node_id]} {node_id}: reaction mass efficiency {rme:.4g} "
                    "above 1: more product leaves than reactants enter",
                    line=_node_line(process, node_id),
                    ids=[node_id],
                    hint="cheme validate checks the node's element balance",
                )
            )
            rme = None
        report.rme.append(ReactionMassEfficiency(node_id, product, reactants, fed, made, rme))


# -- output -------------------------------------------------------------------------------------


def _g(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.4g}"


def text(report: MetricsReport, by_step: bool = False) -> str:
    """The metrics as Markdown (``cheme assess metrics``; ``checks/metrics.md`` with steps)."""
    basis = report.product or "?"
    if report.component:
        basis += f" (component {report.component})"
    lines = [f"# Green metrics, case {report.case}", ""]
    if not report.loaded:
        return "\n".join([*lines, "Not computed: see the findings.", ""])
    lines += [
        f"Per kg of {basis}: {report.product_kg_h:.6g} kg/h.",
        "",
        "| metric | kg/kg |",
        "|---|---|",
        f"| PMI | {_g(report.pmi)} |",
        *(f"| PMI {c} | {_g(v)} |" for c, v in report.pmi_by_class.items()),
        f"| complete E-factor (cEF = PMI - 1) | {_g(report.cef)} |",
        f"| simple E-factor (sEF, no solvents or water) | {_g(report.sef)} |",
        f"| solvent intensity | {_g(report.solvent_intensity)} |",
        f"| water intensity | {_g(report.water_intensity)} |",
        "",
    ]
    if any(report.solvent_fate_kg_h.values()):
        lines += [
            "Solvents leaving the plant (kg/kg): "
            + ", ".join(
                f"{f.replace('_', ' ')} {_g(report.per_kg(v))}"
                for f, v in report.solvent_fate_kg_h.items()
                if v
            ),
            "",
        ]
    if report.classes:
        lines += [
            "Classes: "
            + "; ".join(f"{c.component} {c.pmi_class} ({c.rule})" for c in report.classes),
            "",
        ]
    if report.consumables_kg_h:
        lines += [
            "Consumables (kg/kg): "
            + ", ".join(f"{k} {_g(report.per_kg(v))}" for k, v in report.consumables_kg_h.items()),
            "",
        ]
    if report.excluded:
        lines += [f"Left out (utilities): {', '.join(report.excluded)}.", ""]
    if by_step and report.steps:
        lines += [
            "| step | PMI (kg/kg final product) | "
            + " | ".join(CLASSES)
            + " | upstream | cumulative PMI |",
            "|---" * (len(CLASSES) + 4) + "|",
        ]
        for s in report.steps:
            lines.append(
                f"| {s.block} | {_g(s.pmi)} | "
                + " | ".join(_g(s.by_class[c]) for c in CLASSES)
                + f" | {', '.join(s.upstream) or '-'} | {_g(s.cumulative)} |"
            )
        lines.append("")
    if report.atom_economy:
        lines += ["Atom economy (Trost 1991):"]
        for a in report.atom_economy:
            lines.append(
                f"- {a.reaction}: "
                + ", ".join(
                    f"{p} {_g(v)}" + (" (desired)" if p == a.desired else "")
                    for p, v in a.by_product.items()
                )
            )
        lines.append("")
    if report.rme:
        lines += ["Reaction mass efficiency (Constable et al. 2002):"]
        for r in report.rme:
            lines.append(
                f"- {r.node}: {r.product} {_g(r.rme)} ({r.product_kg_h:.6g} kg/h formed from "
                f"{r.reactants_kg_h:.6g} kg/h of {', '.join(r.reactants)})"
            )
        lines.append("")
    return "\n".join(lines)


def outputs(report: MetricsReport) -> dict[str, str]:
    """What ``cheme assess metrics --write`` writes, by path (what ``--check`` compares)."""
    return {METRICS_JSON: report.to_json(), METRICS_MD: text(report, by_step=True)}
