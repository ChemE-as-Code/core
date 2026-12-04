"""The simulators ``cheme process simulate`` runs, and what each one takes (ADR 0039).

``process/simulation.yaml`` names its simulator (``simulator:``): ``dwsim`` (the default,
:mod:`chemeascode.integrations.dwsim`), ``idaes`` (:mod:`chemeascode.integrations.idaes`) or
``aspen`` (:mod:`chemeascode.integrations.aspen`, Aspen Plus on Windows). All take the same
simulator model (:mod:`.translate`) and return results in the same shape, so the fill, the
check, the run record and the provenance are one path.
The QSDsan A2/O worker (ADR 0065) returns a dynamic wastewater result in its own units.

The IDAES backend is bounded: the units, property packages and compounds below, which its worker
(``integrations/idaes_worker.py``, ``UNITS`` and ``PACKAGES``) builds; a test keeps the two in
step. Everything else is refused at translation, with a finding, before any solver runs.

The Aspen backend is bounded to the property methods and units its worker
(``integrations/aspen_worker.py``, ``PACKAGES`` and ``BLOCKS``) builds. None of it is benchmarked
by cheme-as-code (ADR 0014): ``methods.yml`` claims nothing for the Aspen route, and translation
says so with ``cheme.process-sim-method-unbenchmarked`` (info).
"""

from __future__ import annotations

from typing import Any

from chemeascode.domains.process.simulation import SIMULATION_FILE
from chemeascode.foundation.findings import Finding
from chemeascode.foundation.yamlsource import _yaml_line

from .qsdsan import QSDsanAdapter

DWSIM = "dwsim"
IDAES = "idaes"
QSDSAN = "qsdsan"
ASPEN = "aspen"
#: The name a simulator has in the source of every value it simulates.
TITLES = {DWSIM: "DWSIM", IDAES: "IDAES", QSDSAN: "QSDsan", ASPEN: "Aspen Plus"}

#: Aspen Plus property method (simulation.yaml ``property_package``) -> the equation of state of
#: the phases, and a note on what cheme-as-code knows of it. None of it is benchmarked (ADR
#: 0014); the methods are the ones Aspen Plus V14 sets through ``\Data\Properties\Specifications\
#: \Input\GBASEOPSET`` (verified on Aspen Plus V14 by ai2aspen, 2026-10-30/11-11).
ASPEN_PACKAGES: dict[str, dict[str, Any]] = {
    "PENG-ROB": {
        "method": "PR",
        "eos": "PR",
        "note": "Aspen Plus Peng-Robinson; its binary interaction parameters are Aspen's "
        "database (simulation.yaml interaction_parameters are not written yet: a warning "
        "says so)",
    },
    "RK-SOAVE": {
        "method": "RKS",  # the methods.yml id ("RKS"); "SRK" is the equation's short name
        "eos": "SRK",
        "note": "Aspen Plus Redlich-Kwong-Soave; its binary interaction parameters are Aspen's "
        "database (simulation.yaml interaction_parameters are not written yet: a warning "
        "says so)",
    },
    "NRTL": {
        "method": "NRTL",
        "eos": "activity",
        "note": "Aspen Plus NRTL; the binary parameters are Aspen's database "
        "(simulation.yaml interaction_parameters are not written yet: a warning says so)",
    },
    "UNIQUAC": {
        "method": "UNIQUAC",
        "eos": "activity",
        "note": "Aspen Plus UNIQUAC; the binary parameters are Aspen's database",
    },
    "IDEAL": {
        "method": "IDEAL",
        "eos": "ideal",
        "note": "Aspen Plus ideal gas and Raoult's law",
    },
}
#: Unit kinds the Aspen worker builds (:mod:`chemeascode.integrations.aspen_worker`, ``BLOCKS``
#: and the expansions it makes from them). The machines run on the live install (the outlet
#: spec kind OPT_SPEC='PRES' and the machine model TYPE were the missing form fields, and the
#: power is BRAKE_POWER in hp). The conversion reactor runs too: its stoichiometry is written
#: into the RStoic cells (``COEF\\<reaction>\\<component>\\MIXED``, the reactants' table, and
#: ``COEF1`` for the products), with the reaction row inserted once because the two tables
#: share that dimension. The equilibrium and Gibbs reactors still need Aspen reaction forms.
ASPEN_UNITS = (
    "heater",
    "cooler",
    "valve",
    "pump",
    "compressor",
    "expander",
    "mixer",
    "splitter",
    "flash",
    "heat_exchanger",
    "multi_stream_exchanger",
    "shortcut_column",
    "distillation_column",
    "component_separator",
    "conversion_reactor",
    "equilibrium_reactor",
    "gibbs_reactor",
)


def aspen_package_for(package: str) -> str | None:
    """The Aspen package (:data:`ASPEN_PACKAGES` key) that runs *package*, or None.

    A simulation.yaml names its property package by the route's name ("Peng-Robinson (PR)",
    methods.yml); Aspen names the method PENG-ROB. The match is by method, so a package the
    route knows resolves without an alias table. An Aspen name is returned as it is.
    """
    if package in ASPEN_PACKAGES:
        return package
    from chemeascode.domains.process.thermodynamics.methods import method_for_package

    definition = method_for_package(package)
    if definition is None:
        return None
    for name, entry in ASPEN_PACKAGES.items():
        if entry["method"] == definition.id:
            return name
    return None


#: The unit kinds the Aspen backend refuses until their form writes are settled.
ASPEN_REFUSED = (
    "kinetic_pfr",
)

#: IDAES property package (simulation.yaml ``property_package``) -> the methods.yml method it
#: implements, its phases' equation of state, and the compounds it holds (CAS -> name). The
#: component data are those IDAES ships with its example packages (BT_ideal, BT_PR, HC_PR);
#: none of it is benchmarked by cheme-as-code, so no application range is claimed.
IDAES_PACKAGES: dict[str, dict[str, Any]] = {
    "IDAES ideal VLE": {
        "method": "IDEAL",
        "eos": "ideal",
        "compounds": {
            "71-43-2": "benzene",
            "108-88-3": "toluene",
            "1333-74-0": "hydrogen (vapour only)",
            "74-82-8": "methane (vapour only)",
        },
        "note": "Raoult's law and ideal gas; benzene and toluene from IDAES's BT_ideal data, "
        "hydrogen and methane (non-condensable) from its HC_PR data",
    },
    "IDAES Peng-Robinson": {
        "method": "PR",
        "eos": "PR",
        "compounds": {
            "71-43-2": "benzene",
            "108-88-3": "toluene",
            "1333-74-0": "hydrogen (vapour only)",
            "74-82-8": "methane (vapour only)",
        },
        "note": "Peng-Robinson with every kij 0 (IDAES's example data hold no other value); "
        "benzene and toluene from IDAES's BT_PR data, hydrogen and methane (non-condensable) "
        "from its HC_PR data",
    },
}
#: Unit kinds the IDAES worker builds, by the package's equation of state (an isentropic
#: compressor or expander needs entropies the ideal package's aromatics lack).
IDAES_UNITS = {
    "ideal": (
        "heater",
        "cooler",
        "valve",
        "pump",
        "mixer",
        "splitter",
        "flash",
        "conversion_reactor",
    ),
    "PR": (
        "heater",
        "cooler",
        "valve",
        "pump",
        "compressor",
        "expander",
        "mixer",
        "splitter",
        "flash",
        "conversion_reactor",
    ),
}
#: Reaction phases the IDAES reactor takes (one phase per reaction).
IDAES_REACTION_PHASES = ("vapor", "liquid")


def model_findings(model: dict[str, Any], sim: Any, sim_doc: Any) -> list[Finding]:
    """What the backend named by *sim* cannot run in the translated *model* (errors: the case is
    then refused). IDAES: a unit kind it does not build, a reactor with two outlets, a reaction
    that is not a one-phase conversion, a compound the package does not hold, a saturation feed,
    interaction parameters. Aspen: a reaction with an explicit equilibrium constant is refused
    (REQUIL would use its own Gibbs data); everything in :data:`ASPEN_UNITS` is built."""
    if getattr(sim, "simulator", None) == ASPEN:
        found: list[Finding] = []

        def refuse(message: str, loc: list[Any], ids: list[str], hint: str) -> None:
            found.append(
                Finding(
                    SIMULATION_FILE,
                    "error",
                    "cheme.process-sim-backend-unsupported",
                    message,
                    line=_yaml_line(sim_doc, loc) if sim_doc is not None else None,
                    ids=ids,
                    hint=hint,
                )
            )

        if model.get("interaction_parameters"):
            pairs = model["interaction_parameters"]
            found.append(
                Finding(
                    SIMULATION_FILE,
                    "warning",
                    "cheme.process-sim-interaction-parameters",
                    f"{len(pairs)} interaction-parameter pair(s) given, but the Aspen backend "
                    "does not write them yet: Aspen's own database is used",
                    line=_yaml_line(sim_doc, ["interaction_parameters"])
                    if sim_doc is not None else None,
                    ids=sorted({c for p in pairs for c in p["components"]}),
                    hint="leave them out, or compare a run against the DWSIM one before relying "
                    "on the numbers",
                )
            )

        for u in model.get("units", []):
            if u["type"] != "equilibrium_reactor":
                continue
            explicit = [
                r for r in (u.get("spec") or {}).get("reactions") or []
                if str(r.get("ln_k") or "").strip()
            ]
            if explicit:
                # Aspen computes Keq from its own Gibbs data; replacing the model's ln K
                # silently with that is a wrong answer, so the case is refused
                refuse(
                    f"{u['id']}: reaction {', '.join(str(r.get('id')) for r in explicit)} "
                    "gives an explicit equilibrium constant (ln_k), which the Aspen backend "
                    "cannot set on a REQUIL reaction: it would use its own Gibbs data and "
                    "simulate another equilibrium",
                    ["specs", u["id"]],
                    [u["id"]],
                    "simulate this flowsheet with simulator: dwsim, or remove the explicit "
                    "ln_k and let the property method compute the constant on both sides",
                )
        for u in model.get("units", []):
            if u["type"] in ASPEN_REFUSED:
                where = ["specs", u["id"]] if u["id"] in sim.specs else ["simulator"]
                refuse(
                    f"{u['id']} ({u['type']}): the Aspen backend does not build it yet "
                    "(the block's required form fields are not settled on the live install)",
                    where,
                    [u["id"]],
                    "simulate this flowsheet with simulator: dwsim, or leave the step out "
                    "(exclude: in process/simulation.yaml)",
                )
        return found

    found: list[Finding] = []
    package = IDAES_PACKAGES.get(sim.property_package)
    if package is None:
        return found  # property_package_findings refuses it already

    def add(message: str, loc: list[Any], ids: list[str], hint: str) -> None:
        found.append(
            Finding(
                SIMULATION_FILE,
                "error",
                "cheme.process-sim-backend-unsupported",
                message,
                line=_yaml_line(sim_doc, loc) if sim_doc is not None else None,
                ids=ids,
                hint=hint,
            )
        )

    units = IDAES_UNITS[package["eos"]]
    for u in model.get("units", []):
        uid, kind = u["id"], u["type"]
        where = ["specs", uid] if uid in sim.specs else ["simulator"]
        if kind not in units:
            add(
                f"{uid} ({kind}): the IDAES backend has no {kind} with {sim.property_package}",
                where,
                [uid],
                "simulate this flowsheet with simulator: dwsim, or exclude the step; the IDAES "
                f"backend builds {', '.join(units)}",
            )
            continue
        if kind == "conversion_reactor":
            if len(u["outlets"]) != 1:
                add(
                    f"{uid}: the IDAES reactor has one outlet (both phases); the step has "
                    f"{len(u['outlets'])}",
                    where,
                    [uid],
                    "give the reactor one outlet and a flash after it",
                )
            for r in u["spec"].get("reactions", []):
                if r.get("type") != "conversion" or r.get("phase") not in IDAES_REACTION_PHASES:
                    add(
                        f"{uid}: reaction {r['id']} ({r.get('type')}, phase {r.get('phase')}): "
                        "the IDAES backend takes conversion reactions in the vapour or the "
                        "liquid phase only",
                        where,
                        [uid, r["id"]],
                        "give the reaction phase: vapor or liquid",
                    )
        if kind in ("heater", "cooler") and len(u["outlets"]) != 1:
            add(
                f"{uid} ({kind}): the IDAES backend has no condensate outlet",
                where,
                [uid],
                "put a flash after the unit instead of its second outlet",
            )
        if kind == "flash" and len(u["inlets"]) != 1:
            add(
                f"{uid} (flash): the IDAES flash takes one inlet; the step has {len(u['inlets'])}",
                where,
                [uid],
                "mix the inlets in a mixer step before the flash",
            )
        if kind == "compressor" and "stages" in u["spec"]:
            add(
                f"{uid} (compressor): the IDAES backend has no intercooled compressor",
                where,
                [uid],
                "model the stages as compressors and coolers, or simulate with dwsim",
            )
    for c in model.get("compounds", []):
        if c["cas"] not in package["compounds"]:
            add(
                f"compound {c['id']} (CAS {c['cas']}) is not in {sim.property_package}, which "
                "holds " + ", ".join(package["compounds"].values()),
                ["property_package"],
                [c["id"]],
                "simulate with simulator: dwsim, or leave the compound out",
            )
    for s in model.get("streams", []):
        feed = s.get("feed") or {}
        if feed.get("vapor_fraction") is not None:
            add(
                f"feed {s['id']}: a saturation state (vapour fraction); the IDAES backend takes "
                "temperature and pressure",
                ["simulator"],
                [s["id"]],
                "give the feed's temperature",
            )
    if model.get("interaction_parameters"):
        add(
            "interaction_parameters: the IDAES backend does not take them",
            ["interaction_parameters"],
            [],
            "remove them, or simulate with simulator: dwsim",
        )
    return found


class Backend:
    """Process-specific hooks. Molecular solvers share translation, fill and recording."""

    molecular = True
    worker = None

    def inputs(self, sim):
        from .record import RUN_INPUTS

        return RUN_INPUTS

    def spec(self, sim):
        return {}


class ProjectWorkerBackend(Backend):
    """Bind simulator semantics to shared orchestration, without a transport assumption."""

    molecular = False

    def __init__(self, adapter):
        self.adapter = adapter

    def config(self, sim):
        return getattr(sim, self.adapter.configuration_name)

    def inputs(self, sim):
        from .worker_model import inputs

        return inputs(self.config(sim))

    def spec(self, sim):
        config = self.config(sim)
        return {
            "molecular": self.adapter.publication == "molecular",
            "model": config.model,
            "capabilities": {
                "modes": list(self.adapter.modes),
                "publication": self.adapter.publication,
                "trajectory_formats": ["csv"],
            },
            self.adapter.configuration_name: config.model_dump(mode="json"),
        }

    def worker(self, *args, **kwargs):
        from .worker_run import run

        return run(*args, adapter=self.adapter, **kwargs)

    def prepare(self, process, sim, case, fingerprints=None):
        from . import worker_model
        from .translate import Translation

        hashes = (
            fingerprints
            if fingerprints is not None
            else worker_model.hashes(process.root, self.config(sim))
        )
        key = worker_model.fingerprint(process, case, self.config(sim), hashes, self.adapter)
        findings = (
            []
            if key
            else [
                Finding(
                    SIMULATION_FILE,
                    "error",
                    "cheme.process-sim-input-missing",
                    "A declared simulation input is missing or unavailable",
                )
            ]
        )
        return Translation(fingerprint=key or "", findings=findings)


BACKENDS = {
    DWSIM: Backend(),
    IDAES: Backend(),
    QSDSAN: ProjectWorkerBackend(QSDsanAdapter()),
    ASPEN: Backend(),
}


def declared_inputs(sim_bytes, *, workers_only=False):
    """Extra paths needed to read a saved simulation, including historical revisions."""
    import yaml
    from pydantic import ValidationError

    from .schema import Simulation

    try:
        sim = Simulation.model_validate(yaml.safe_load(sim_bytes))
    except (ValueError, ValidationError, yaml.YAMLError):
        return ()
    backend = BACKENDS[sim.simulator]
    return () if workers_only and backend.worker is None else backend.inputs(sim)
