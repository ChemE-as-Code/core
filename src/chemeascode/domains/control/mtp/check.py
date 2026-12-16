"""``control/mtp.yaml`` against the plant (``cheme validate``), ADR 0117.

The declared automation interface is checked against what the plant holds, and never silently
replaced by it: a module may expose less than the plant supports, and often should.

- ``cheme.mtp-ref`` (error): an instance whose ``typical`` is not declared -- nothing can be
  written for it;
- ``cheme.mtp-duplicate`` (error): one OPC UA node identifier declared by two modules, or an
  ``items`` override that names no declared element;
- ``cheme.mtp-unknown`` (warning): a ``from:`` naming a sequence, loop, instrument, equipment
  tag, interlock or operation the plant does not hold, or an instance covering an unknown tag;
- ``cheme.mtp-incomplete`` (info): what a complete package has and this one does not yet (a type
  without manufacturer, product or version; an instance without an endpoint or namespace; a
  service whose procedures take no parameter; an analogue process value without a scale);
- ``cheme.mtp-difference`` (info): an element ``cheme mtp propose`` would propose today that the
  declaration does not hold. **Not** an error: an interface is allowed to be narrower than the
  plant, and the difference is there to be argued about, not removed;
- ``cheme.mtp-classlib`` (info): a CAEX class library the manifests name and no
  ``class_libraries:`` entry places, so only a reader that takes the class paths as text finds
  the classes (core#568);
- ``cheme.mtp-unused`` (info): a module type no instance is of;
- ``cheme.mtp-unresolved`` (info): an open point the declaration states;
- ``cheme.mtp-stale`` (info): an entry of ``basis:`` changed since the declaration was made.
"""

from __future__ import annotations

from typing import Any

from chemeascode.foundation.findings import Finding, Level
from chemeascode.foundation.workspace import LIST_FILES, Workspace

MTP_FILE = LIST_FILES["mtp"]


def _finding(
    level: Level, rule: str, message: str, ids: list[str], hint: str = "", line: int | None = None
) -> Finding:
    return Finding(
        level=level,
        rule=f"cheme.mtp-{rule}",
        message=message,
        file=MTP_FILE,
        ids=ids,
        hint=hint,
        line=line,
    )


def _known_tags(parsed: dict[str, Any]) -> set[str]:
    """Every equipment, line, instrument and special-item tag the plant lists (the P&IDs are not
    read here: a tag only drawn, not listed, is the lists' finding, not the interface's)."""
    from chemeascode.domains.control.interlocks import known_tags

    return set(known_tags({}, parsed))


def mtp_findings(workspace: Workspace, parsed: dict[str, Any]) -> list[Finding]:
    """``control/mtp.yaml`` against the control register, the lists and the recipe."""
    model = parsed.get("mtp")
    if model is None or (not model.typical and not model.instances):
        return []
    findings: list[Finding] = []
    loops = {loop.id for loop in getattr(parsed.get("loops"), "loops", [])}
    sequences = {s.id: s for s in getattr(parsed.get("sequences"), "sequences", [])}
    interlocks = {i.id for i in getattr(parsed.get("interlocks"), "interlocks", [])}
    tags = _known_tags(parsed)
    operations = _operations(workspace)
    types = {module.id: module for module in model.typical}

    for instance in model.instances:
        if instance.typical not in types:
            findings.append(
                _finding(
                    "error",
                    "ref",
                    f"instance {instance.id} is of module type {instance.typical}, which "
                    f"{MTP_FILE} does not declare",
                    [instance.id],
                    "declare the type under typical:, or point the instance at one that is "
                    "declared (cheme mtp propose lists what the plant supports)",
                )
            )
        for tag in instance.equipment:
            if tags and tag not in tags:
                findings.append(
                    _finding(
                        "warning",
                        "unknown",
                        f"instance {instance.id} covers {tag}, which is in no list and on no sheet",
                        [instance.id, tag],
                        "a module covers the plant's own tags; check the spelling against "
                        "equipment/equipment-list.yaml",
                    )
                )
        for what in ("endpoint", "namespace"):
            if not getattr(instance, what):
                findings.append(
                    _finding(
                        "info",
                        "incomplete",
                        f"instance {instance.id} declares no {what}",
                        [instance.id],
                        "an orchestration layer reaches a module through its endpoint and "
                        "namespace; until the module is commissioned they may stay open",
                    )
                )

    findings += _node_identifiers(model, types)

    for module in model.typical:
        used = [i for i in model.instances if i.typical == module.id]
        if not used:
            findings.append(
                _finding(
                    "info",
                    "unused",
                    f"module type {module.id} has no instance: no module of the plant is of it",
                    [module.id],
                    "add the plant's modules of this type under instances:, or remove the type",
                )
            )
        missing = [n for n in ("manufacturer", "product", "version") if not getattr(module, n)]
        if missing:
            findings.append(
                _finding(
                    "info",
                    "incomplete",
                    f"module type {module.id} names no {', '.join(missing)}",
                    [module.id],
                    "the identification attributes are what an integrator reads first; a module "
                    "the plant builds itself names the plant as the manufacturer",
                )
            )
        for point in module.unresolved:
            findings.append(_finding("info", "unresolved", f"{module.id}: {point}", [module.id]))
        findings += _elements(module, loops, sequences, interlocks, tags, operations)

    findings += _class_libraries(model, types)
    findings += _differences(workspace, model)
    findings += _stale(workspace, model)
    return findings


def _class_libraries(model: Any, types: dict[str, Any]) -> list[Finding]:
    """The CAEX class libraries the manifests will name and the declaration does not place."""
    from chemeascode.domains.control.mtp.writer import referenced_libraries

    declared = {library.alias for library in model.class_libraries}
    named: set[str] = set()
    for instance in model.instances:
        module = types.get(instance.typical)
        if module is not None:
            named.update(referenced_libraries(module, instance, model.class_libraries))
    missing = sorted(named - declared)
    if not missing:
        return []
    return [
        _finding(
            "info",
            "classlib",
            f"the packages name {len(missing)} CAEX class libraries that no class_libraries: "
            f"entry places ({', '.join(missing)})",
            sorted(declared) or [MTP_FILE],
            "a manifest names its classes by path and carries no copy of the standard's class "
            "model, so it has to say where that model is: declare class_libraries: with the "
            "alias and the path of each. Until then the package is read by a reader that takes "
            "the paths as text, such as MTPPy2.0's, and by no other (core#568)",
        )
    ]


def _operations(workspace: Workspace) -> set[str]:
    """The unit-procedure and operation ids of ``process/recipe.yaml`` (empty without one)."""
    path = workspace.root / "process/recipe.yaml"
    if not path.is_file():
        return set()
    try:
        import yaml

        from chemeascode.domains.process.recipe import Recipe

        recipe = Recipe.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    except Exception:  # noqa: BLE001  (validate reports the file itself)
        return set()
    out: set[str] = set()
    for procedure in recipe.unit_procedures:
        out.add(procedure.id)
        out.update(operation.id for operation in procedure.operations)
        for stage in procedure.seed_train or ():
            out.add(stage.id)
            out.update(operation.id for operation in stage.operations or ())
    return out


def _elements(
    module: Any,
    loops: set[str],
    sequences: dict[str, Any],
    interlocks: set[str],
    tags: set[str],
    operations: set[str],
) -> list[Finding]:
    """Every service, process value and alarm of *module*: its ``from:`` and its completeness."""
    findings: list[Finding] = []

    def check_from(owner: str, element: Any) -> None:
        source = getattr(element, "from_", None)
        if source is None:
            return
        for field, known, what in (
            ("sequence", set(sequences), "sequence of control/sequences.yaml"),
            ("loop", loops, "loop of control/loops.yaml"),
            ("interlock", interlocks, "interlock of control/cause-effect.yaml"),
            ("operation", operations, "unit procedure or operation of process/recipe.yaml"),
        ):
            named = getattr(source, field)
            if named is not None and known and named not in known:
                findings.append(
                    _finding(
                        "warning",
                        "unknown",
                        f"{owner} answers to {field} {named}, which is no {what}",
                        [module.id, element.id],
                        "from: is the evidence for an element, so it has to name something that "
                        "exists; the element itself stays whatever the interface says",
                    )
                )
        for field in ("instrument", "equipment"):
            named = getattr(source, field)
            if named is not None and tags and named not in tags:
                findings.append(
                    _finding(
                        "warning",
                        "unknown",
                        f"{owner} answers to {field} {named}, which is in no list and on no sheet",
                        [module.id, element.id],
                    )
                )
        if source.sequence is not None and source.step is not None:
            sequence = sequences.get(source.sequence)
            if sequence is not None and source.step not in {s.id for s in sequence.steps}:
                findings.append(
                    _finding(
                        "warning",
                        "unknown",
                        f"{owner} answers to step {source.step} of sequence {source.sequence}, "
                        "which that sequence does not have",
                        [module.id, element.id],
                    )
                )

    for service in module.services:
        check_from(f"service {service.id}", service)
        for procedure in service.procedures:
            check_from(f"procedure {service.id}.{procedure.id}", procedure)
            for parameter in procedure.parameters:
                check_from(f"parameter {service.id}.{procedure.id}.{parameter.id}", parameter)
            for report in procedure.reports:
                check_from(f"report value {service.id}.{procedure.id}.{report.id}", report)
        if not any(procedure.parameters for procedure in service.procedures):
            findings.append(
                _finding(
                    "info",
                    "incomplete",
                    f"service {service.id} of {module.id} takes no parameter",
                    [module.id, service.id],
                    "a service the orchestration layer cannot parameterise is a button; if that "
                    "is what it is, say so in notes",
                )
            )
        if len(service.procedures) > 1 and not any(p.default for p in service.procedures):
            findings.append(
                _finding(
                    "info",
                    "incomplete",
                    f"service {service.id} of {module.id} has {len(service.procedures)} "
                    "procedures and no default",
                    [module.id, service.id],
                    "mark the one the module runs when the orchestration layer chooses none",
                )
            )

    def check_unit(owner: str, element: Any) -> None:
        """MTP has a code for a unit that is not known when the package is written (1998), so a
        value without one is written rather than refused -- but an interface whose values carry
        no unit is not finished."""
        if getattr(element, "kind", "") == "analogue" and getattr(element, "unit", None) is None:
            findings.append(
                _finding(
                    "info",
                    "incomplete",
                    f"{owner} of {module.id} has no unit, so it carries MTP's 1998 ('not known "
                    "during configuration')",
                    [module.id, element.id],
                    "give it the unit of the loop or instrument it answers to; a target without "
                    "a unit is cheme.control-unit on that loop, and fixing it there fixes both",
                )
            )

    for service in module.services:
        for procedure in service.procedures:
            for element in (*procedure.parameters, *procedure.reports):
                check_unit(f"{service.id}.{procedure.id}.{element.id}", element)
    for value in module.process_values:
        check_from(f"process value {value.id}", value)
        check_unit(f"process value {value.id}", value)
        if value.kind == "analogue" and (value.minimum is None or value.maximum is None):
            findings.append(
                _finding(
                    "info",
                    "incomplete",
                    f"process value {value.id} of {module.id} has no scale",
                    [module.id, value.id],
                    "an analogue value is read against its scale (MTP VSclMin and VSclMax); "
                    "give minimum and maximum",
                )
            )
    for alarm in module.alarms:
        check_from(f"alarm {alarm.id}", alarm)
        if not alarm.text:
            findings.append(
                _finding(
                    "info",
                    "incomplete",
                    f"alarm {alarm.id} of {module.id} has no text",
                    [module.id, alarm.id],
                    "the text is what the operator reads when it comes up",
                )
            )
    return findings


def _node_identifiers(model: Any, types: dict[str, Any]) -> list[Finding]:
    """Every instance's node identifiers: none written twice, and every override declared."""
    from chemeascode.domains.control.mtp.writer import node_identifiers

    findings: list[Finding] = []
    seen: dict[str, str] = {}
    for instance in model.instances:
        module = types.get(instance.typical)
        if module is None:
            continue
        declared = node_identifiers(module, instance)
        for override in instance.items:
            if override not in declared:
                findings.append(
                    _finding(
                        "error",
                        "duplicate",
                        f"instance {instance.id} overrides the node identifier of {override}, "
                        f"which module type {module.id} does not declare",
                        [instance.id, override],
                        "an override names <element>.<item> of a declared service parameter, "
                        "process value or alarm; cheme mtp build --items lists them",
                    )
                )
        for identifier in declared.values():
            if identifier in seen and seen[identifier] != instance.id:
                findings.append(
                    _finding(
                        "error",
                        "duplicate",
                        f"instances {seen[identifier]} and {instance.id} both address the node "
                        f"{identifier}: an orchestration layer would write one module's value "
                        "into the other",
                        [seen[identifier], instance.id],
                        "give each instance its own prefix (default: its id), or its own namespace",
                    )
                )
            seen.setdefault(identifier, instance.id)
    return findings


def _differences(workspace: Workspace, model: Any) -> list[Finding]:
    """What ``cheme mtp propose`` would propose today and the declaration does not hold."""
    from chemeascode.domains.control.mtp.propose import propose

    try:
        proposal = propose(workspace)
    except Exception:  # noqa: BLE001  (a file that does not read is reported where it lives)
        return []
    declared = {
        (module.id, kind, element.id)
        for module in model.typical
        for kind, elements in (
            ("services", module.services),
            ("process_values", module.process_values),
            ("alarms", module.alarms),
        )
        for element in elements
    }
    missing = [
        entry
        for entry in proposal.entries
        if (entry.path[1], entry.path[2], entry.data.get("id")) not in declared
    ]
    if not missing:
        return []
    shown = ", ".join(f"{e.path[1]}.{e.data.get('id')}" for e in missing[:4])
    more = f" and {len(missing) - 4} more" if len(missing) > 4 else ""
    return [
        _finding(
            "info",
            "difference",
            f"the plant supports {len(missing)} element(s) the declared interface does not "
            f"expose: {shown}{more}",
            sorted({e.path[1] for e in missing}),
            "an interface may be narrower than the plant on purpose. cheme mtp propose shows "
            "each with its evidence; accept what belongs on the interface and say in notes why "
            "the rest does not",
        )
    ]


def _stale(workspace: Workspace, model: Any) -> list[Finding]:
    """An entry of ``basis:`` whose revision moved since the declaration was made."""
    from chemeascode.foundation.provenance import changed_since

    findings: list[Finding] = []
    for entry in model.basis:
        changed = changed_since(workspace.root, entry.path, entry.revision)
        if changed == []:
            continue
        what = (
            f"{', '.join(changed[:4])} changed since {entry.revision[:19]}"
            if changed
            else f"revision {entry.revision[:19]} of {entry.path} cannot be resolved here"
        )
        findings.append(
            _finding(
                "info",
                "stale",
                f"the interface {entry.relation} {entry.path}: {what}",
                [entry.path],
                "read what changed, then record the revision you read (cheme mtp propose shows "
                "what the plant supports now)",
            )
        )
    return findings
