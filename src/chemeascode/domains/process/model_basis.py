"""The model basis of every reactor and separator: predicted, specified, or not declared.

A balanced flowsheet can close on numbers nobody predicted. This module says, per reactor and
separator (a step, or a block without steps), what its outlet rests on, so that a maturity check
(:mod:`chemeascode.project.maturity`) can keep specified models visibly apart from predictive
ones and never promote either on convergence alone:

- reactors: ``kinetic`` (``reactor: pfr``, a fixed bed, or ``cstr`` / ``batch``, stirred tanks:
  the reactions' rate laws, see :mod:`.fixed_bed` and :mod:`.stirred_tank` for their
  assumptions), ``equilibrium`` (``reactor: equilibrium`` or ``gibbs``: ideal-gas formation data
  or an equilibrium constant; a Gibbs reactor's components are those of its streams'
  compositions and templates, and only those in an independent reaction need the data: an
  inert passes through, see :func:`~chemeascode.domains.chemistry.thermochemistry.inert_species`),
  ``conversion`` (a specified conversion per reaction: the node's
  ``conversion:`` or the reaction's own, or the node's ``selectivity:``);
- separators (a ``Separating`` class with two or more material outlets) in
  ``process/simulation.yaml``, from the translation's basis (``translate.UNIT_BASIS``, the
  spec's ``basis``): ``equilibrium-stage`` (predictive: a flash or rigorous column),
  ``shortcut`` (a Fenske-Underwood-Gilliland column), ``component-split`` (specified: a
  component separator's recoveries, sourced when the spec gives ``basis_source``);
- crystallizers and filters (``crystallizer:``, ``solid_separation:``; :mod:`.crystallization`):
  ``solubility-equilibrium`` (predictive within its solubility data: the mother liquor leaves
  saturated), ``imposed-yield`` and ``solid-split`` (specified); solved by ``cheme process
  propagate``, never simulated; a dryer (``dryer:``; :mod:`.dryer`): ``residual-moisture``
  (specified), solved the same way;
- batch stills and solvent swaps (``still:``; :mod:`.batch_still`): ``rayleigh`` (predictive:
  one equilibrium stage, Raoult's law with Antoine vapour pressures or a constant relative
  volatility), ``batch-shortcut`` with a column (``still.column``: Diwekar's batch shortcut on
  Fenske-Underwood-Gilliland, predictive); sourced when its volatility data carry a source;
  solved by ``cheme process propagate``, never simulated;
- an adsorber with an entry in ``process/adsorption.yaml`` (:mod:`.separations.adsorption`):
  ``adsorption-equilibrium`` (predictive, not simulated: core's equilibrium TSA cycle gives the
  recoveries, inside every isotherm's range, meeting the specification, and the simulator's
  split agrees with them) or ``external-performance`` (specified: an external model's results,
  the feed inside its stated range, the simulator's split agreeing); otherwise its basis stays
  as above, with the reason listed as a limitation;
- a fixed bed or stirred tank counts as simulated only when the run record shows it coupled to
  the DWSIM solve as an external unit with a converged outer loop (:mod:`.simulation.coupling`);
- a chromatography or ion-exchange column (``column:``; :mod:`.columns`, ADR 0083):
  ``step-yields`` (specified: the binding capacity, column volumes, step yields and cuts are
  given), solved by ``cheme process propagate``, never simulated;
- an electrochemical cell (a step a cell of ``process/cells.yaml`` names,
  :mod:`.electrochemical_cell`): ``electrochemical-cell``, specified (the voltage and current
  efficiency are given; the Faraday balance follows from them), never predictive;
- either, not modelled: ``stream-values`` (the outlet values as written in the flowsheet, given
  or assumed) or ``undeclared`` (an outlet value is missing).

``predictive`` is True for kinetic, equilibrium, equilibrium-stage, shortcut and
solubility-equilibrium bases. ``sourced``
says whether the model's own data carry a source: a rate law, a conversion or a selectivity
given with a source, a recovery with a ``basis_source``, ideal-gas data given, stream values
given with a source. A splitter (``SplittingMaterial``) divides a stream by a design decision
and is not classified.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from chemeascode.domains.chemistry.thermochemistry import inert_species
from chemeascode.domains.process import FLOWSHEET_FILE
from chemeascode.domains.process.fixed_bed import ASSUMPTIONS as BED_ASSUMPTIONS
from chemeascode.domains.process.fixed_bed import bed_limitations
from chemeascode.domains.process.model import Process
from chemeascode.domains.process.simulation import SIMULATION_FILE
from chemeascode.domains.process.simulation.backends import BACKENDS
from chemeascode.domains.process.stirred_tank import ASSUMPTIONS as TANK_ASSUMPTIONS
from chemeascode.foundation.provenance import written_by
from chemeascode.foundation.yamlsource import _yaml_line

PREDICTIVE = (
    "kinetic",
    "equilibrium",
    "equilibrium-stage",
    "shortcut",
    "solubility-equilibrium",
    "adsorption-equilibrium",
    "rayleigh",
    "batch-shortcut",
)
#: The propagate tool's source: its values follow from others and decide nothing here.
_PROPAGATE = "cheme process propagate"


@dataclass
class UnitBasis:
    """What one reactor or separator's outlet rests on."""

    id: str
    role: str  # reactor or separator
    basis: str
    predictive: bool
    sourced: bool
    simulated: bool = False
    file: str = FLOWSHEET_FILE
    line: int | None = None
    detail: str = ""
    sources: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    #: A conversion reactor's values against process/reaction-evidence.yaml (.evidence_basis)
    evidence: list[dict[str, Any]] = field(default_factory=list)

    def entry(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "role": self.role,
            "basis": self.basis,
            "predictive": self.predictive,
            "sourced": self.sourced,
            "simulated": self.simulated,
            "file": self.file,
            "line": self.line,
            "detail": self.detail,
            "sources": self.sources,
            "assumptions": self.assumptions,
            "limitations": self.limitations,
            "evidence": self.evidence,
        }


def column_basis(node: Any) -> UnitBasis:
    """The basis of column *node* (ADR 0083): its step yields and cuts, specified."""
    from chemeascode.domains.process.columns import ASSUMPTIONS as COLUMN_ASSUMPTIONS

    spec = node.column
    parts = [spec, spec.capacity, spec.resin]
    sources = [p.source for p in parts if p.source]
    sourced = all(_sourced(p) for p in parts)
    cap = spec.capacity
    detail = (
        f"column: {cap.value:g} g/L of {cap.component} x load ratio {spec.load_ratio:g}, "
        f"{len(spec.phases)} phases, {spec.cycles} cycle(s) per batch"
        + ("" if sourced else " (capacity, resin or yields assumed or without a source)")
    )
    return UnitBasis(
        node.id,
        "separator",
        "step-yields",
        False,
        sourced,
        detail=detail,
        sources=sources,
        assumptions=[COLUMN_ASSUMPTIONS],
        limitations=[
            "not part of a converged simulation: solved by cheme process propagate",
            "no isotherm or breakthrough model: the capacity and step yields are stated",
        ],
    )


def _is_separator(process: Process, node: Any) -> bool:
    from chemeascode.domains.process.build import C, step_class

    cls = step_class(getattr(node, "class_", "") or "")
    separating = getattr(C, "Separating", None)
    if cls is None or separating is None or not issubclass(cls, separating):
        return False
    outlets = [p for p in node.ports if p.direction == "out" and p.kind == "material"]
    return len(outlets) >= 2


def _units(process: Process) -> list[tuple[str, int, Any]]:
    """(list key, index, node) of every step, and of every block without steps inside."""
    fs = process.flowsheet
    found = [("steps", i, s) for i, s in enumerate(fs.steps)]
    found += [("blocks", i, b) for i, b in enumerate(fs.blocks) if not process.inside(b.id)]
    return found


def _outlet_values(process: Process, node_id: str) -> tuple[list[str], list[str], list[str]]:
    """The outlet flow and composition values of *node_id* in every case: (missing, assumed
    or unsourced, sources), each as ``stream field (case)`` text."""
    missing: list[str] = []
    unsourced: list[str] = []
    sources: list[str] = []
    cases = [c.id for c in process.flowsheet.cases]
    for stream in process.flowsheet.streams:
        if stream.kind != "material":
            continue
        start, _ = process.ends(stream)
        if start is None or start.node != node_id:
            continue
        for case in cases:
            state = stream.state.get(case)
            for name in ("flow", "composition"):
                value = getattr(state, name, None) if state is not None else None
                where = f"{stream.id} {name} ({case})"
                if value is None:
                    missing.append(where)
                elif written_by(value, _PROPAGATE):
                    continue
                elif value.provenance == "given" and value.source.strip():
                    if value.source not in sources:
                        sources.append(value.source)
                else:
                    unsourced.append(where)
    return missing, unsourced, sources


def _stream_basis(process: Process, node_id: str, role: str) -> UnitBasis:
    missing, unsourced, sources = _outlet_values(process, node_id)
    if missing:
        return UnitBasis(
            node_id,
            role,
            "undeclared",
            False,
            False,
            detail="no model and outlet values missing: " + ", ".join(missing[:6]),
        )
    detail = "outlet values as written in the flowsheet (specified, no model)"
    if unsourced:
        detail += "; assumed or without a source: " + ", ".join(unsourced[:6])
        if len(unsourced) > 6:
            detail += f" and {len(unsourced) - 6} more"
    return UnitBasis(
        node_id, role, "stream-values", False, not unsourced, detail=detail, sources=sources
    )


def _gibbs_species(process: Process, node_id: str) -> list[str]:
    """The components a Gibbs reactor *node_id* can form or carry: those of the compositions and
    templates of its inlets and outlets (as :mod:`.propagate` takes them), so that a reactor
    whose outlet is not calculated yet still names the data it needs."""
    names: list[str] = []
    templates = process.templates()
    for stream in process.flowsheet.streams:
        if stream.kind != "material":
            continue
        start, end = process.ends(stream)
        if node_id not in (getattr(start, "node", None), getattr(end, "node", None)):
            continue
        for state in stream.state.values():
            if state.composition is not None:
                names += [n for n in state.composition.values if n not in names]
        template = templates.get(stream.template or "")
        names += [n for n in (template.components if template else []) if n not in names]
    return names


def _coupled(runs: list[dict[str, Any]]) -> str:
    """How the recorded runs coupled a fixed bed to the DWSIM solve, as text, when every one
    did so as an external unit with a converged outer loop; "" otherwise."""
    if not runs:
        return ""
    texts = []
    for row in runs:
        loop = row.get("outer_loop") or {}
        if row.get("coupling") != "external-unit" or loop.get("converged") is not True:
            return ""
        last = (loop.get("residuals") or [{}])[-1]
        texts.append(
            f"{loop.get('iterations')} DWSIM solves, last flow residual {last.get('flow', 0):.2g}"
        )
    return "coupled to DWSIM as an external unit, outer loop converged (" + "; ".join(texts) + ")"


def _reactor_basis(
    process: Process, node: Any, simulated: bool, runs: list[dict[str, Any]] | None = None
) -> UnitBasis:
    reactions, unknown = process.reactions_of(node.id)
    model = node.reactor
    if model in ("pfr", "cstr", "batch", "semibatch"):
        lacking = [r.id for r in reactions if r.rate is None]
        unsourced = [
            r.id
            for r in reactions
            if r.rate is not None and (r.rate.provenance != "given" or not r.rate.source.strip())
        ]
        if model == "pfr":
            catalysts = process.catalysts.by_id() if process.catalysts else {}
            catalyst = catalysts.get(node.catalyst or "")
            limitations = (
                bed_limitations(node.bed, catalyst) if node.bed is not None else ["no bed declared"]
            )
            what, assumptions = "fixed bed (pseudo-homogeneous plug flow)", list(BED_ASSUMPTIONS)
        else:
            spec = node.tank if model == "cstr" else node.batch
            declared = "tank" if model == "cstr" else "batch"
            limitations = [] if spec is not None else [f"no {declared} declared"]
            what = {
                "cstr": "stirred tank (CSTR)",
                "batch": "batch (stirred, well mixed)",
                "semibatch": "semi-batch (stirred, well mixed, dosed feeds)",
            }[model]
            assumptions = list(TANK_ASSUMPTIONS[model])
            assumptions += _heat_assumptions(spec) if model != "cstr" else []
            if model != "cstr" and spec is not None:
                from chemeascode.domains.process.batch_kinetics import assumptions as kinetics

                assumptions += kinetics(spec)  # its ADR 0074 terms, where declared
            vent = getattr(spec, "vent", None) if model != "cstr" else None
            if vent is not None and (vent.vapour is not None or vent.henry):
                from chemeascode.domains.process.vent_vapour import ASSUMPTIONS as VENT

                assumptions += list(VENT)  # the vent's vapour and Henry split (ADR 0062)
            if vent is not None and (
                vent.inerts
                or vent.heat_of_absorption is not None
                or vent.head_space is not None
                or (vent.vapour is not None and vent.vapour.henry)
            ):
                from chemeascode.domains.process.vent_vapour import GAS_ASSUMPTIONS

                assumptions += list(GAS_ASSUMPTIONS)  # inerts, head space, absorption (ADR 0071)
            if model != "cstr" and any(
                d.on_demand is not None for d in getattr(spec, "dosing", None) or ()
            ):
                from chemeascode.domains.process.stirred_tank import ON_DEMAND_ASSUMPTIONS

                assumptions += list(ON_DEMAND_ASSUMPTIONS)  # a gas fed on demand (ADR 0087)
        coupled = _coupled(runs)
        if coupled:
            coupling = coupled
        elif not simulated:
            coupling = ""
            limitations.append(
                "not in a simulation: solved by cheme process propagate on its own, not coupled "
                "to a converged flowsheet with its recycles"
            )
        else:
            coupling = ""
            limitations.append(
                "no run record shows its external-unit coupling to the DWSIM solve converged "
                "(cheme process simulate --fill records the outer loop)"
            )
        problems = [f"no rate law for {', '.join(lacking)}"] if lacking else []
        if unsourced:
            problems.append(f"rate law of {', '.join(unsourced)} assumed or without a source")
        if unknown:
            problems.append(f"undeclared reaction {', '.join(unknown)}")
        if not reactions:
            problems.append("no reactions")
        return UnitBasis(
            node.id,
            "reactor",
            "kinetic",
            True,
            not problems,
            simulated=bool(coupling),
            detail=what
            + (f", {coupling}" if coupling else "")
            + (": " + "; ".join(problems) if problems else ""),
            sources=[r.rate.source for r in reactions if r.rate is not None and r.rate.source],
            assumptions=assumptions,
            limitations=limitations,
        )
    if model in ("equilibrium", "gibbs"):
        comps = process.components()
        names: list[str] = []
        inerts: list[str] = []
        bare: list[str] = []
        if model == "gibbs":
            names = _gibbs_species(process, node.id)
            try:  # as propagate solves it: inerts need no formation data
                inerts = inert_species(names, process.formulas())
            except ValueError:  # no formula: which species react is not known, all need data
                inerts = []
            names = [n for n in names if n not in inerts]
            bare = [n for n in inerts if getattr(comps.get(n), "ideal_gas", None) is None]
        else:
            for r in reactions:
                if r.equilibrium_constant is None:
                    names += [n for n in r.stoichiometry if n not in names]
        gaps = [n for n in names if getattr(comps.get(n), "ideal_gas", None) is None]
        unsourced = [n for n in names if n not in gaps and comps[n].ideal_gas.provenance != "given"]
        unsourced += [
            r.id
            for r in reactions
            if r.equilibrium_constant is not None and r.equilibrium_constant.provenance != "given"
        ]
        problems = [f"no ideal-gas data for {', '.join(gaps)}"] if gaps else []
        if unsourced:
            problems.append(f"data of {', '.join(unsourced)} not given")
        if unknown:
            problems.append(f"undeclared reaction {', '.join(unknown)}")
        if model == "equilibrium" and not reactions:
            problems.append("no reactions")
        if model == "gibbs" and not names and not inerts:
            problems.append(
                "no ideal-gas data: no components known on its streams (no composition or template)"
            )
        fugacity = (
            "ideal gas" if node.fugacity == "ideal" else "Peng-Robinson fugacity coefficients"
        )
        assumptions = [f"chemical equilibrium at the outlet temperature, {fugacity}"]
        if node.approach:
            assumptions.append(f"approach to equilibrium {node.approach:g} K")
        if bare:
            assumptions.append(
                f"ASSUMED: {', '.join(bare)} (inert) has no ideal-gas heat capacity, its sensible "
                "heat is left out of the duty"
            )
        limitations = ["equilibrium limit: no kinetics, the approach is not predicted"]
        if simulated and any(r.equilibrium_constant is None for r in reactions):
            limitations.append("in the simulation, K comes from DWSIM's own formation data")
        return UnitBasis(
            node.id,
            "reactor",
            "equilibrium",
            True,
            not problems,
            simulated=simulated,
            detail=f"{model} reactor"
            + (f" (inert, in no independent reaction: {', '.join(inerts)})" if inerts else "")
            + (": " + "; ".join(problems) if problems else ""),
            sources=sorted(
                (
                    {comps[n].ideal_gas.source for n in names if n not in gaps}
                    | {r.equilibrium_constant.source for r in reactions if r.equilibrium_constant}
                )
                - {""}
            ),
            assumptions=assumptions,
            limitations=limitations,
        )
    if node.selectivity is not None:  # the key's conversion and selectivities, not per reaction
        spec = node.selectivity
        sourced = spec.provenance == "given" and bool(spec.source.strip())
        problems = [] if sourced else [f"unsourced: selectivity ({spec.provenance})"]
        if unknown:
            problems.append(f"undeclared reaction {', '.join(unknown)}")
        return UnitBasis(
            node.id,
            "reactor",
            "conversion",
            False,
            not problems,
            simulated=simulated,
            detail=f"specified conversion of {spec.key} and selectivities"
            + (": " + "; ".join(problems) if problems else ""),
            sources=[spec.source] if spec.source.strip() else [],
            limitations=["specified conversion: selectivity and approach are not predicted"],
        )
    conversions = []
    unsourced = []
    for r in reactions:
        if r.id in node.conversion:
            conversions.append(r.id)
            unsourced.append(f"{r.id} (conversion on the node, no provenance)")
        elif r.conversion is not None:
            conversions.append(r.id)
            if r.conversion.provenance != "given" or not r.conversion.source.strip():
                unsourced.append(f"{r.id} (conversion {r.conversion.provenance})")
    if model == "conversion" or (reactions and len(conversions) == len(reactions)):
        lacking = [r.id for r in reactions if r.id not in conversions]
        problems = [f"no conversion for {', '.join(lacking)}"] if lacking else []
        if unsourced:
            problems.append("unsourced: " + ", ".join(unsourced))
        return UnitBasis(
            node.id,
            "reactor",
            "conversion",
            False,
            not problems,
            simulated=simulated,
            detail="specified conversion" + (": " + "; ".join(problems) if problems else ""),
            sources=[
                r.conversion.source
                for r in reactions
                if r.conversion is not None and r.conversion.source and r.id not in node.conversion
            ],
            limitations=["specified conversion: selectivity and approach are not predicted"],
        )
    return _stream_basis(process, node.id, "reactor")


def _separator_basis(
    process: Process, node: Any, sim: Any, simulated: bool, bases: dict[str, Any] | None
) -> UnitBasis:
    if simulated:
        from chemeascode.domains.process.simulation.translate import unit_of

        spec = sim.specs.get(node.id)
        inlets = len([p for p in node.ports if p.direction == "in" and p.kind == "material"])
        unit = (spec.unit if spec is not None else None) or unit_of(node.class_, inlets)
        if unit == "distillation_column" or (
            unit == "shortcut_column" and spec is not None and spec.stages
        ):
            unit = "distillation_column"
        from chemeascode.domains.process.simulation.translate import UNIT_BASIS

        package = f"{sim.simulator} {sim.property_package}"
        # the translation's basis (predictive, shortcut, specified) where it
        # made one
        given = (bases or {}).get(node.id) or {}
        kind = given.get("basis") or (spec.basis if spec is not None else None)
        kind = kind or UNIT_BASIS.get(unit or "")
        source = given.get("source") or (spec.basis_source if spec is not None else None) or ""
        if kind == "specified":
            sourced = bool(source.strip())
            operating = given.get("operating_basis") or (
                spec.operating_basis if spec is not None else None
            )
            return UnitBasis(
                node.id,
                "separator",
                "component-split",
                False,
                sourced,
                simulated=True,
                file=SIMULATION_FILE,
                detail="specified component recoveries"
                + (f" ({operating})" if operating else "")
                + ("" if sourced else " (no basis_source: assumed)"),
                sources=[source] if sourced else [],
                limitations=["specified split: the separation is not predicted"],
            )
        if kind == "shortcut":
            unit = "shortcut_column"
        if unit in ("flash", "distillation_column"):
            return UnitBasis(
                node.id,
                "separator",
                "equilibrium-stage",
                True,
                True,
                simulated=True,
                file=SIMULATION_FILE,
                detail=f"{unit} with {package}",
                sources=[package],
                assumptions=["equilibrium stages (no efficiency or rate-based model)"],
            )
        if unit == "shortcut_column":
            return UnitBasis(
                node.id,
                "separator",
                "shortcut",
                True,
                True,
                simulated=True,
                file=SIMULATION_FILE,
                detail=f"shortcut column with {package}",
                sources=[package],
                assumptions=[
                    "Fenske-Underwood-Gilliland: key-component recoveries specified, "
                    "constant relative volatility"
                ],
            )
    return _stream_basis(process, node.id, "separator")


def _sourced(value: Any) -> bool:
    return value is not None and value.provenance == "given" and bool(value.source.strip())


def _lacking(parts: list[tuple[str, Any]], sources: list[str]) -> list[str]:
    """The names of the declared *parts* (name, value or None) not given with a source; the
    sources of the others are added to *sources*."""
    lacking = []
    for what, part in parts:
        if part is None:
            continue
        if not _sourced(part):
            lacking.append(what)
        elif part.source not in sources:
            sources.append(part.source)
    return lacking


#: What replaces a still's "no heat-up" assumption with ``heat_up`` (ADR 0063).
STILL_HEAT_UP = (
    "heat_up: the charge heated from its inlet temperature to its bubble point at its "
    "liquid_heat_capacity, counted in the duty; then constant boil-up, no sensible heat of the "
    "content while it boils, no heat losses"
)
#: ... of a solvent swap with ``heat_up``.
SWAP_HEAT_UP = (
    "heat_up: the charge heated from its inlet temperature to its bubble point, and the feed "
    "from its inlet temperature to the still's as it mixes in, at their liquid_heat_capacity, "
    "counted in the duty; then constant boil-up, no sensible heat of the content while it "
    "boils, no heat losses"
)


def _still_assumptions(process: Process, node: Any, assumptions: tuple[str, ...]) -> list[str]:
    """A still's *assumptions* (:data:`.batch_still.ASSUMPTIONS`, or ``COLUMN_ASSUMPTIONS`` with
    a column), with ``heat_up`` or a recipe vessel's metal (ADR 0063) the heat-up's and the
    duty's (with a column the reboiler's) replaced by what the duty holds, and with activity
    coefficients or a jacket's boil-up (ADR 0078) the liquid's and the boil-up's; as they are
    without any, so such a still reports as before."""
    from chemeascode.domains.process.batch_still import ACTIVITY_ASSUMPTION

    found = _still_heat_assumptions(process, node, assumptions)
    spec = node.still
    if getattr(spec.volatility, "activity", None) is not None:
        liquid = []
        for text in found:
            if text.startswith("an ideal liquid (Raoult"):
                liquid.append(ACTIVITY_ASSUMPTION)
            elif text.startswith("the relative volatilities of the still at its bubble point"):
                # a column's (COLUMN_ASSUMPTIONS): no ideal liquid of its own to replace
                liquid += [
                    ACTIVITY_ASSUMPTION,
                    "the K-values gamma_i P_i(T) / P of the still at its bubble point, with the "
                    "activity coefficients at the still's liquid, for the whole column (no "
                    "azeotrope inside the column); constant molar overflow",
                ]
            else:
                liquid.append(text)
        found = liquid
    jackets = [b.unit == "kW/K" for b in spec.boilups()]
    if any(jackets):
        # a jacket's boil-up falls as the still heats: not the constant one
        boilup = (
            "the jacket's boil-up"
            if all(jackets)
            else "constant boil-up (or a jacket's, where a cut or the still has one)"
        )
        found = [text.replace("constant boil-up", boilup) for text in found]
        found.append(_jacket_assumption(spec))
    return found


def _jacket_assumption(spec: Any) -> str:
    """:data:`.batch_still.JACKET_ASSUMPTION`, with ADR 0075's ``sensible_heat`` and
    ``heat_loss`` the terms the duty counts beside the jacket's boil-up (not taken off its
    vapour) in place of their "no"; as it is without them."""
    from chemeascode.domains.process.batch_still import JACKET_ASSUMPTION

    left = []
    counted = []
    if spec.sensible_heat:
        counted.append("the sensible rise as T rises")
    else:
        left.append("no sensible heat as T rises")
    if spec.heat_loss is not None:
        counted.append("the heat losses")
    else:
        left.append("no losses")
    if not counted:
        return JACKET_ASSUMPTION
    beside = (
        " and ".join(counted) + " in the duty beside it (ADR 0075), not taken off the vapour; "
        "with heat_up_time they take the jacket's time at its driving force where they occur"
    )
    return JACKET_ASSUMPTION.replace(
        "(no sensible heat as T rises, no losses)", "(" + "; ".join([*left, beside]) + ")"
    )


def _still_heat_assumptions(process: Process, node: Any, assumptions: tuple[str, ...]) -> list[str]:
    """:func:`_still_assumptions`' heat-up and duty texts (ADR 0063)."""
    from chemeascode.domains.process.recipe import vessel_metal

    spec = node.still
    metal = vessel_metal(process, node.id)
    extras = _still_extras(spec)
    flash = [FLASH] if getattr(spec, "flash", False) else []  # ADR 0077
    if not spec.heat_up and metal is None and not extras:
        return list(assumptions) + flash
    duty = _LATENT
    if spec.heat_up:
        duty += " and the heat-up"
    if metal is not None and spec.volatility.model == "constant":
        # no temperature modelled: the metal is left out of the duty (ADR 0063)
        duty += (
            f"; the vessel's metal ({metal[1]}) is left out: a still at constant volatility "
            "models no temperature"
        )
    elif metal is not None:
        start = (
            "its charge's temperature (the bubble point when the charge enters at or above it)"
            if spec.heat_up
            else "the bubble point at the start"
        )
        duty += (
            f", with the vessel's metal ({metal[1]}, {metal[0]:g} kJ/K) heated with the content "
            f"from {start} to its end temperature"
        )
    # with a column (ADR 0061): the reboiler's duty holds what the still's does, the
    # condenser's stays the latent heat condensed (the heat-up and the metal stay in the pot)
    reboiler = "the reboiler's duty is the latent heat of the vapour boiled up "
    reboiler += "(heat_of_vaporization of the distillate's composition)" + duty[len(_LATENT) :]
    reboiler += "; the condenser's the latent heat of the vapour condensed only"
    found = []
    for text in assumptions:
        if text.startswith("constant boil-up from the start") and spec.heat_up:
            text = SWAP_HEAT_UP if spec.feed is not None else STILL_HEAT_UP
        elif text.startswith("the duty is the vapour's latent heat"):
            text = duty
        elif text.startswith("the reboiler's and the condenser's duty"):
            text = reboiler
        if spec.sensible_heat:  # ADR 0075
            text = text.replace(", no sensible heat of the content while it boils", "")
            text = text.replace(", no sensible heat of the content", "")
            text = text.replace(", no sensible heat", "")
        if spec.heat_loss is not None:
            text = text.replace(", no heat losses", "")
        found.append(text)
    return found + extras + flash


def _still_extras(spec: Any) -> list[str]:
    """What a still's ``sensible_heat``, ``heat_loss`` and ``agitator_power`` add to its
    assumptions (ADR 0075); none without them."""
    found = []
    if spec.sensible_heat:
        found.append(
            "sensible_heat: the pot's content heated as its bubble point rises while it boils, "
            "at its liquid_heat_capacity (the column's holdup, a step between cuts at a new "
            "pressure and a portion mixing in left out)"
        )
    if spec.heat_loss is not None:
        found.append(
            "heat_loss: UA (T - T_ambient) over the boil-up's time at the still's temperature "
            "(not over the heat-up or a hold)"
        )
    if spec.agitator_power is not None:
        found.append(
            "agitator_power: the agitator's power ends as heat in the content over the "
            "boil-up's time, taken off the duty"
        )
    return found


#: What a still's ``flash`` assumes (ADR 0077).
FLASH = (
    "flash: a charge above its bubble point at the still's pressure flashes adiabatically and "
    "differentially to it first (the vapour leaving as it forms, in equilibrium with the "
    "liquid at its bubble point, on the content's sensible heat at constant "
    "liquid_heat_capacity; the vessel's metal not in it), its vapour to the first cut without "
    "the column's separation, in no time; the boil-up starts from the flashed liquid"
)

_LATENT = "the duty is the vapour's latent heat (heat_of_vaporization near the still's temperature)"


def _heat_assumptions(batch: Any) -> list[str]:
    """What a batch's heats of solution and heat-up add to its assumptions (ADR 0063); none
    without them, so a batch that uses neither reports as before."""
    found = []
    if batch is not None and any(d.heat_of_solution is not None for d in batch.dosing):
        found.append(
            "a dose's heat_of_solution is released as it mixes in, at the dose's rate (not "
            "accumulated: not in the MTSR); the heats of the reactions consuming a dissolved "
            "dose are taken on the dissolved basis"
        )
    if batch is not None and batch.heat_up:
        found.append(
            "heat_up: the charge heated from its inlet temperature to the batch's at its heat "
            "capacity, counted in the duty (no heating time: the recipe's)"
        )
    if batch is not None and batch.heat_of_solution is not None:  # ADR 0075
        found.append(
            "batch.heat_of_solution: the charged components dissolve as they are charged, their "
            "integral heat counted in the duty (not in the peak cooling duty or the screening)"
        )
    if batch is not None and batch.agitator_power is not None:
        found.append(
            "agitator_power: the agitator's power ends as heat in the content over the model's "
            "dosing and reaction time (not over the recipe's other operations)"
        )
    return found


def still_basis(process: Process, node: Any) -> UnitBasis:
    """The basis of a batch still or solvent swap (``rayleigh``, predictive: one equilibrium
    stage); :mod:`.batch_still`. Sourced when the volatility data are given with a source: the
    relative volatilities, or, for Raoult's law, the ideal liquid itself (the volatility's own
    provenance: an assumed ideal liquid, as for a pair with an azeotrope, is not sourced) and the
    vapour pressure of every volatile component it holds."""
    from chemeascode.domains.process.batch_still import (
        ASSUMPTIONS,
        COLUMN_ASSUMPTIONS,
        _present,
        inlets_of,
    )
    from chemeascode.domains.process.solids import solid_components

    spec = node.still
    vol = spec.volatility
    sources: list[str] = []
    lacking: list[str] = []
    if vol.model == "constant":
        detail = "constant relative volatility " + ", ".join(
            f"{n} {a:g}" for n, a in vol.alpha.items()
        )
        if _sourced(vol):
            sources.append(vol.source)
        else:
            lacking.append("relative volatilities")
    else:
        activity = getattr(vol, "activity", None)  # ADR 0078
        detail = "Raoult's law, Antoine vapour pressures"
        if activity == "unifac":
            detail = "modified Raoult's law, UNIFAC activity coefficients, Antoine vapour pressures"
        if not _sourced(vol):
            lacking.append(
                "ideal liquid (volatility assumed)"
                if activity is None
                else "activity coefficients (volatility assumed)"
            )
        comps = process.components()
        stays = set(spec.nonvolatile) | set(spec.separate_phase) | solid_components(process)
        for name in sorted(_present(process, inlets_of(process, node)) - stays):
            vp = getattr(comps.get(name), "vapour_pressure", None)
            if _sourced(vp):
                if vp.source not in sources:
                    sources.append(vp.source)
            else:
                lacking.append(f"vapour pressure of {name}")
    detail += f"; boil-up {spec.boilup.value:g} {spec.boilup.unit}"
    if getattr(spec.boilup, "medium_temperature", None) is not None:  # a jacket (ADR 0078)
        detail += f" (jacket, medium at {spec.boilup.medium_temperature:g} K)"
    column = spec.column
    if column is not None:
        stages = (
            f"{column.stages:g} stages"
            if column.stages is not None
            else f"stages at {column.minimum_reflux_factor:g} x Rmin"
        )
        if column.reflux == "constant":
            held = (
                f"reflux ratio {column.ratio:g}" if column.ratio is not None else "constant reflux"
            )
        else:
            held = (
                f"distillate held at {column.distillate.mole_fraction:g} "  # type: ignore[union-attr]
                f"{column.distillate.key} to reflux {column.maximum_ratio:g}"  # type: ignore[union-attr]
            )
        detail += f"; column {stages}, {held}"
    if spec.feed is not None:
        detail += f"; solvent swap ({spec.feed.mode.replace('_', ' ')})"
    if spec.cuts:
        detail += f"; {len(spec.cuts)} cuts"
    if lacking:
        detail += "; not sourced: " + ", ".join(lacking)
    if column is not None:
        return UnitBasis(
            node.id,
            "separator",
            "batch-shortcut",
            True,
            not lacking,
            detail=detail,
            sources=sources,
            assumptions=_still_assumptions(process, node, COLUMN_ASSUMPTIONS),
            limitations=[
                "not part of a converged simulation: solved by cheme process propagate",
                "shortcut column: Gilliland's correlation, no holdup, constant molar overflow; "
                "a rigorous column gives a purer distillate at the same reflux",
            ],
        )
    return UnitBasis(
        node.id,
        "separator",
        "rayleigh",
        True,
        not lacking,
        detail=detail,
        sources=sources,
        assumptions=_still_assumptions(process, node, ASSUMPTIONS),
        limitations=[
            "not part of a converged simulation: solved by cheme process propagate",
            "no rectification: a column above the still (reflux) is not modelled",
        ],
    )


def solids_basis(process: Process, node: Any) -> UnitBasis:
    """The basis of a crystallizer (``solubility-equilibrium``, predictive within its
    solubility data; ``imposed-yield``, specified) or of a filter or centrifuge on its own
    (``solid-split``, specified); :mod:`.crystallization`. Neither is part of a simulation:
    ``cheme process propagate`` solves them."""
    from chemeascode.domains.process.crystallization import (
        ASSUMPTIONS,
        LIQUOR_ASSUMPTIONS,
        MIXTURE_ASSUMPTIONS,
        SEPARATION_ASSUMPTIONS,
        pure_solvent_only,
    )

    outside = "not part of a converged simulation: solved by cheme process propagate"
    dryer = node.dryer
    if dryer is not None:
        from chemeascode.domains.process.dryer import ASSUMPTIONS as DRYER_ASSUMPTIONS

        moisture = dryer.residual_moisture
        given = _sourced(moisture)
        sources = [moisture.source] if given else []
        lacking = _lacking(  # ADR 0076: the parts that set the outlets
            [
                ("sublimation", dryer.sublimation),
                ("cooling", dryer.cooling),
                ("condenser", dryer.condenser),
            ],
            sources,
        )
        assumptions = list(DRYER_ASSUMPTIONS)
        detail = (
            f"dryer at {dryer.temperature:g} K: residual moisture {moisture.value:g} "
            f"({moisture.basis}) of {', '.join(dryer.volatiles)}"
            + ("" if given else " (not given with a source: assumed)")
        )
        if dryer.selectivity == "raoult":  # ADR 0076
            assumptions[1] = (
                "the volatiles kept are what an open evaporation of an ideal cake liquid at the "
                "drying temperature leaves (Raoult's law, Antoine vapour pressures)"
            )
            detail += "; volatiles kept by their vapour pressures"
        if dryer.sublimation is not None:
            assumptions.append(
                "the vapour leaves saturated with the subliming solids at the dryer's pressure "
                "(an upper bound of the sublimation loss)"
            )
            detail += "; sublimation of " + ", ".join(dryer.sublimation.components)
        if dryer.condenser is not None:
            assumptions.append(
                "the vacuum condenser: an ideal condensate in equilibrium with the gas to the "
                "pump at its temperature and the dryer's pressure, no leaked air"
            )
            detail += f"; vacuum condenser at {dryer.condenser.temperature:g} K"
        if dryer.cooling is not None:
            cooled = dryer.cooling.product_temperature
            detail += "; cooled after drying" + (
                f", the product to {cooled:g} K" if cooled is not None else ""
            )
            assumptions.append(
                "the cooling after drying: the product and the vessel's metal at constant heat "
                "capacities"
            )
        if dryer.cooling is not None or dryer.condenser is not None:
            assumptions[3] = "; ".join(  # the temperatures propagate writes (ADR 0076)
                [
                    "the product leaves at its discharge temperature"
                    if dryer.cooling is not None and dryer.cooling.product_temperature is not None
                    else "the product leaves at the drying temperature",
                    "the vapour and the condensate leave at the condenser's temperature"
                    if "condensate" in dryer.outlets
                    else "the vapour leaves at the drying temperature",
                    "constant heat capacity of the cake",
                ]
            )
        if lacking:
            detail += "; not sourced: " + ", ".join(lacking)
        return UnitBasis(
            node.id,
            "separator",
            "residual-moisture",
            False,
            given and not lacking,
            detail=detail,
            sources=sources,
            assumptions=assumptions,
            limitations=["specified moisture: no drying curve or sorption isotherm", outside],
        )
    sep = node.solid_separation
    if sep is not None:
        given = _sourced(sep)
        sources = [sep.source] if given else []
        dissolution = sep.wash.dissolution if sep.wash is not None else None
        solubility = dissolution.solubility if dissolution is not None else None
        lacking = _lacking(  # ADR 0076: the parts that set the cake and the filtrate
            [
                ("second_liquid", sep.second_liquid),
                ("wash", sep.wash),
                ("wash.dissolution", dissolution),
                ("wash.dissolution.solubility", solubility),
                ("wash.dissolution.solubility.transfer", getattr(solubility, "transfer", None)),
            ],
            sources,
        )
        assumptions = list(SEPARATION_ASSUMPTIONS)
        detail = (
            f"filter or centrifuge: solid recovery {sep.solid_recovery:g}, cake liquid "
            f"{sep.cake_liquid.value:g} ({sep.cake_liquid.basis})"
            + ("" if given else " (not given with a source: assumed)")
        )
        if sep.second_liquid is not None:  # ADR 0076
            held = sep.second_liquid.cake_liquid
            detail += (
                f"; second liquid {', '.join(sep.second_liquid.components)}, cake liquid "
                f"{held.value:g} ({held.basis})"
            )
            assumptions[-1] = (
                "two liquids: each divides with its own composition between cake and filtrate, "
                "the second at its own cake liquid"
            )
        if sep.wash is not None:
            detail += f"; displacement wash, efficiency {sep.wash.efficiency:g}"
            assumptions[-1] = (
                "a displacement wash: the unwashed cake's liquor stays by R = (1 - E)^n (n the "
                "mass wash ratio), the washed cake holds its cake liquid, the rest of it wash"
            )
            if sep.wash.dissolution is not None:
                detail += f" dissolving {sep.wash.dissolution.crystal}"
                assumptions.append(
                    "the wash leaves the cake at its stated approach to the crystals' solubility "
                    "in it (saturation 1: an upper bound of the loss)"
                )
        if lacking:
            detail += "; not sourced: " + ", ".join(lacking)
        return UnitBasis(
            node.id,
            "separator",
            "solid-split",
            False,
            given and not lacking,
            detail=detail,
            sources=sources,
            assumptions=assumptions,
            limitations=["specified separation: no filtration or centrifuge model", outside],
        )
    spec = node.crystallizer
    sources: list[str] = []
    lacking: list[str] = []
    limitations = [outside, "no population balance (crystal size distribution not modelled)"]
    parts = [spec.solubility if spec.basis == "solubility" else spec.yield_, spec.separation]
    whats = [spec.basis, "separation"]
    salting = spec.solubility.salting_out if spec.solubility is not None else None
    if spec.basis == "solubility" and salting is not None:
        parts.append(salting)
        whats.append("salting_out")
    for part, what in zip(parts, whats, strict=True):
        if part is None:
            continue
        if _sourced(part):
            if part.source not in sources:
                sources.append(part.source)
        else:
            lacking.append(what)
    if spec.basis == "solubility":
        sol = spec.solubility
        basis, predictive = "solubility-equilibrium", True
        if sol.transfer is not None:  # ADR 0076
            ((t0, _),) = sol.points
            t = spec.temperature
            detail = (
                f"saturated mother liquor at {t:g} K, one solubility point at {t0:g} K carried "
                f"there (van 't Hoff, heat of solution {sol.transfer.heat_of_solution:g} kJ/kmol, "
                f"{sol.transfer.provenance}): not at the operating conditions"
            )
            if not _sourced(sol.transfer):
                lacking.append("transfer")
            elif sol.transfer.source not in sources:
                sources.append(sol.transfer.source)
            limitations.append(
                "one solubility point carried to the operating temperature (an ideal solution, a "
                "constant heat of solution): not measured there"
            )
        elif sol.table is not None:  # ADR 0091: a solvent mixture
            table = sol.table
            low, high = table.temperatures[0], table.temperatures[-1]
            t = spec.temperature
            detail = (
                f"saturated mother liquor at {t:g} K, solubility table {low:g}-{high:g} K and "
                f"{table.antisolvent} {table.fractions[0]:g}-{table.fractions[-1]:g} (mass "
                "fraction, solute-free), "
                + ("Jouyban-Acree across the fractions" if table.jouyban_acree else "bilinear")
            )
            if t is None or not low <= t <= high:
                lacking.append("temperature outside the solubility data")
            if table.jouyban_acree is not None:
                lacking += _lacking([("jouyban_acree", table.jouyban_acree)], sources)
            limitations.append(
                "solvent mixture: the solubility read from its table at the mother liquor's "
                "solute-free composition; refused outside the table, never extrapolated"
            )
        elif sol.points:
            low, high = sol.points[0][0], sol.points[-1][0]
            t = spec.temperature
            detail = f"saturated mother liquor at {t:g} K, solubility data {low:g}-{high:g} K"
            if t is None or not low <= t <= high:
                lacking.append("temperature outside the solubility data")
        else:
            detail = "saturated mother liquor, solubility given at the operating conditions"
            limitations.append(
                "solubility given at the operating conditions only: no temperature dependence"
            )
    else:
        basis, predictive = "imposed-yield", False
        detail = f"imposed yield {spec.yield_.value:g} of the solute entering"
        limitations.append("imposed yield: the crystallization is not predicted")
    if spec.separation is not None:
        detail += (
            f"; filter or centrifuge: recovery {spec.separation.solid_recovery:g}, cake liquid "
            f"{spec.separation.cake_liquid.value:g} ({spec.separation.cake_liquid.basis})"
        )
        limitations.append("specified separation: no filtration or centrifuge model")
    if spec.recycle is not None:
        detail += f"; mother liquor recycle {spec.recycle.fraction:g}"
    assumptions = list(ASSUMPTIONS)
    if spec.spectators:
        sol = spec.solubility
        how = (
            "the antisolvent of a solvent mixture"
            if sol is not None and sol.table is not None
            else "solubility measured in the mother liquor"
            if sol is not None and sol.measured_in == "mother_liquor"
            else "pure-solvent solubility with Setschenow salting-out"
            if salting is not None
            else "pure-solvent solubility, the second liquid apart"
            if sol is not None and not pure_solvent_only(spec)
            else "no solubility in the liquor"
        )
        detail += f"; spectators {', '.join(spec.spectators)} ({how})"
        if pure_solvent_only(spec):
            lacking.append("a solubility in the mixed liquor")
        if sol is not None and sol.liquor is not None:  # ADR 0076
            detail += "; the solved liquor compared with the data's"
        if spec.second_liquid is not None:
            detail += f"; second liquid {', '.join(spec.second_liquid.components)}"
            lacking += _lacking([("second_liquid", spec.second_liquid)], sources)
        assumptions += (
            MIXTURE_ASSUMPTIONS if sol is not None and sol.table is not None else LIQUOR_ASSUMPTIONS
        )
        if sol is None or sol.table is None:
            limitations.append(
                "mixed liquor: the solubility data hold at the liquor composition their source "
                "states; no electrolyte activity model"
            )
    if lacking:
        detail += "; not sourced: " + ", ".join(lacking)
    return UnitBasis(
        node.id,
        "separator",
        basis,
        predictive,
        not lacking,
        detail=detail,
        sources=sources,
        assumptions=assumptions,
        limitations=limitations,
    )


def apply_adsorption(unit: UnitBasis, result: Any) -> None:
    """*unit*'s basis from its evaluated ``process/adsorption.yaml`` entry *result*
    (:class:`~.separations.adsorption.AdsorberResult`): calculated or external performance when
    it qualifies and the simulator's split follows from it; else a limitation saying why not."""
    from chemeascode.domains.process.separations.adsorption import ADSORPTION_FILE

    if not result.consistent or result.unsourced:
        why = (
            f"status {result.status}"
            if result.status != "qualified"
            else f"the simulated split {result.split.get('status', 'is not compared')}"
            if not result.consistent
            else f"inputs without a source: {', '.join(result.unsourced[:3])}"
        )
        unit.limitations.append(f"{ADSORPTION_FILE}: not used as the basis ({why})")
        return
    calculated = result.performance == "calculated"
    unit.basis = "adsorption-equilibrium" if calculated else "external-performance"
    unit.predictive = calculated
    unit.sourced = True
    unit.simulated = False
    unit.file, unit.line = ADSORPTION_FILE, result.line
    unit.detail = (
        f"{result.technique.upper()} {result.model}: recoveries "
        + (
            "calculated by core from the isotherms and the cycle"
            if calculated
            else "of an external model"
        )
        + "; the simulator closes the balance around them as a specified split"
    )
    unit.sources = list(result.sources)
    unit.assumptions = list(result.assumptions)
    unit.limitations = [*result.limitations, "calculated outside the simulation"]


def model_bases(
    process: Process,
    sim: Any = None,
    bases: dict[str, dict[str, Any]] | None = None,
    runs: dict[str, list[dict[str, Any]]] | None = None,
    evidence: Any = None,
    evidence_errors: Any = None,
    cells: dict[str, UnitBasis] | None = None,
    adsorption: dict[str, Any] | None = None,
) -> list[UnitBasis]:
    """The basis of every reactor and separator of *process*; *sim* is the parsed
    ``process/simulation.yaml`` (None: no simulation), whose excluded nodes are not simulated.
    *bases* is a translation's :attr:`~.simulation.translate.Translation.bases` (unit id ->
    ``basis``, ``source``, ``operating_basis``); *runs* the run-record rows of each unit, one per
    recorded case: a fixed bed counts as simulated only when every one shows a converged
    external-unit coupling (:mod:`.simulation.coupling`). *evidence* is the parsed
    ``process/reaction-evidence.yaml``: a conversion reactor's values its decided model basis
    covers count as sourced (:mod:`.evidence_basis`); *evidence_errors* are the error findings
    that block support (:class:`~chemeascode.domains.chemistry.evidence.Blocking`). *cells*
    are the bases of the steps an electrochemical cell of ``process/cells.yaml`` is linked to
    (:func:`.electrochemical_cell.cell_bases`): specified, never predictive.
    *adsorption* maps a separator id to its evaluated ``process/adsorption.yaml`` entry
    (:func:`apply_adsorption`)."""
    excluded: dict[str, str] = {}
    if sim is not None:
        from chemeascode.domains.process.simulation.record import excluded as left_out

        excluded = left_out(process, sim)
    found = []
    for key, index, node in _units(process):
        # This classifier describes molecular simulation models. Wastewater evidence is separate.
        simulated = (
            # A project worker's steps are not classified: the basis would come from cheme's unit
            # kind, not from the native block that ran (ADR 0097).
            sim is not None and BACKENDS[sim.simulator].translates and node.id not in excluded
        )
        reacting = bool(getattr(node, "reactions", None)) or getattr(node, "reactor", None)
        if cells and node.id in cells:
            unit = cells[node.id]
        elif node.still is not None:
            unit = still_basis(process, node)
        elif getattr(node, "column", None) is not None:
            unit = column_basis(node)
        elif (
            node.crystallizer is not None
            or node.solid_separation is not None
            or node.dryer is not None
        ):
            unit = solids_basis(process, node)
        elif reacting:
            unit = _reactor_basis(process, node, simulated, (runs or {}).get(node.id, []))
            if evidence is not None:
                from chemeascode.domains.process.evidence_basis import apply_evidence

                apply_evidence(unit, process, node, evidence, evidence_errors)
        elif _is_separator(process, node):
            unit = _separator_basis(process, node, sim, simulated, bases)
            if adsorption and node.id in adsorption:
                apply_adsorption(unit, adsorption[node.id])
        else:
            continue
        if unit.file == FLOWSHEET_FILE:
            unit.line = _yaml_line(process.flowsheet_doc, [key, index])
        found.append(unit)
    return found
