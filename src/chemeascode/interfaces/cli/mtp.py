"""``cheme mtp``: the module type packages of the plant (ADR 0117).

``propose`` reads the control register and prints the ``control/mtp.yaml`` the plant supports;
``build`` writes the ``.mtp`` of each declared module; ``items`` lists the OPC UA node
identifiers a module is addressed through.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer

mtp_app = typer.Typer(
    help="Module type packages: the declared automation interface of the plant's modules.",
    no_args_is_help=True,
)

#: What to install for --verify.
EXTRA = "pip install 'cheme-as-code[mtp]' (MTPPy2.0 needs Python 3.13 or newer)"


def _declared(workspace: object) -> object:
    """``control/mtp.yaml``, or exit saying how to start one."""
    from chemeascode.foundation.workspace import LIST_FILES

    model = workspace.parsed_lists(("mtp",)).get("mtp")  # type: ignore[attr-defined]
    if model is None:
        path = LIST_FILES["mtp"]
        if (workspace.root / path).is_file():  # type: ignore[attr-defined]
            typer.echo(f"{path} does not follow its schema (cheme validate says where)", err=True)
        else:
            typer.echo(
                f"no {path}: the automation interface is declared, not derived (ADR 0117). "
                "`cheme mtp propose` prints what the control register supports; put what belongs "
                f"on the interface into {path} (cheme schema mtp)",
                err=True,
            )
        raise typer.Exit(2)
    return model


@mtp_app.command("propose")
def propose_command(
    as_json: Annotated[bool, typer.Option("--json", help="Print the proposal as JSON.")] = False,
) -> None:
    """Print the control/mtp.yaml the plant's control register supports, with the evidence for
    each entry. Writes nothing: a person accepts what belongs on the interface."""
    from chemeascode.domains.control.mtp.propose import as_yaml, propose
    from chemeascode.interfaces.cli.process import _workspace

    workspace = _workspace()
    proposal = propose(workspace)
    if as_json:
        typer.echo(json.dumps(proposal.as_dict(), indent=2, default=str))
        return
    if proposal.empty:
        typer.echo(proposal.empty, err=True)
        raise typer.Exit(2)
    typer.echo(as_yaml(proposal))


@mtp_app.command("items")
def items_command(
    instance: Annotated[
        str | None, typer.Option("--instance", help="One module (default: all of them).")
    ] = None,
) -> None:
    """List the OPC UA node identifier of every item each module is addressed through, so the
    module's own software and this declaration can be checked against each other."""
    from chemeascode.domains.control.mtp.writer import node_identifiers
    from chemeascode.interfaces.cli.process import _workspace

    workspace = _workspace()
    model = _declared(workspace)
    types = {module.id: module for module in model.typical}
    shown = 0
    for entry in model.instances:
        if instance is not None and entry.id != instance:
            continue
        module = types.get(entry.typical)
        if module is None:
            typer.echo(f"{entry.id}: module type {entry.typical} is not declared", err=True)
            continue
        shown += 1
        typer.echo(f"{entry.id} ({entry.typical}) at {entry.endpoint or 'no endpoint yet'}")
        for alias, identifier in node_identifiers(module, entry).items():
            marked = " (declared)" if alias in entry.items else ""
            typer.echo(f"  {alias}: ns={entry.namespace};s={identifier}{marked}")
    if not shown:
        typer.echo(
            "no module to list" + (f": {instance} is not declared" if instance else ""), err=True
        )
        raise typer.Exit(2)


@mtp_app.command("build")
def build_command(
    output: Annotated[
        Path | None, typer.Option("-o", help="Folder to write to (default: build/mtp/).")
    ] = None,
    instance: Annotated[
        str | None, typer.Option("--instance", help="One module (default: all of them).")
    ] = None,
    verify: Annotated[
        bool,
        typer.Option(
            "--verify",
            help="Read each file back with MTPPy2.0 and report what it understood (extra: mtp).",
        ),
    ] = False,
) -> None:
    """Write the .mtp of each declared module from control/mtp.yaml alone."""
    from chemeascode.domains.control.mtp.writer import write
    from chemeascode.interfaces.cli.process import _workspace

    workspace = _workspace()
    model = _declared(workspace)
    types = {module.id: module for module in model.typical}
    folder = output or (workspace.root / "build" / "mtp")
    written: list[Path] = []
    failed = False
    for entry in model.instances:
        if instance is not None and entry.id != instance:
            continue
        module = types.get(entry.typical)
        if module is None:
            typer.echo(
                f"{entry.id}: module type {entry.typical} is not declared, so nothing is written "
                "for it (cheme.mtp-ref)",
                err=True,
            )
            failed = True
            continue
        path = folder / f"{entry.id}.mtp"
        notes = write(module, entry, path, libraries=model.class_libraries)
        written.append(path)
        typer.echo(f"{workspace.relative(path)}")
        for name, note in notes:
            typer.echo(f"  {name}: {note}", err=True)
    if not written:
        typer.echo(
            "nothing written" + (f": {instance} is not declared" if instance else ""), err=True
        )
        raise typer.Exit(2)
    if verify:
        failed = _verify(written) or failed
    if failed:
        raise typer.Exit(1)


def _verify(paths: list[Path]) -> bool:
    """Read each written package back with MTPPy2.0's own reader and say what it understood.
    True when one of them did not read."""
    try:
        from mtppy.pea.data_assembly_factory import DataAssemblyFactory
        from mtppy.pea.service_factory import ServiceFactory
        from mtppy.utils.mtp_file_handling.mtp_reader.mtp_reader import MtpReader
    except ImportError:
        typer.echo(
            f"--verify reads the package back with MTPPy2.0, which is not installed: {EXTRA}",
            err=True,
        )
        return False
    failed = False
    ServiceFactory.initialize_factory()
    for path in paths:
        try:
            reader = MtpReader(path)
            assemblies = DataAssemblyFactory.create_data_assemblies(reader.data_assemblies)
            services = ServiceFactory.create_services(reader.services, assemblies)
        except Exception as problem:  # noqa: BLE001  (whatever it refuses is the report)
            typer.echo(f"{path.name}: MTPPy2.0 does not read it: {problem}", err=True)
            failed = True
            continue
        procedures = sum(
            len(getattr(built, "procedures", {}) or {})
            for service in services.values()
            for built in service.values()
        )
        typer.echo(
            f"{path.name}: MTPPy2.0 read {len(assemblies)} data assemblies, "
            f"{len(services)} services with {procedures} procedures and "
            f"{len(reader.alias_opcua_map)} node identifiers"
        )
        missing = set(reader.data_assemblies) - set(assemblies)
        if missing:
            typer.echo(
                f"  it skipped {', '.join(sorted(missing))}: their MTP type is not one it builds",
                err=True,
            )
    return failed
