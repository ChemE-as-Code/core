"""``cheme pid yaml export|import``: a P&ID in pyDEXPI's YAML notation and back (ADR 0080)."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer

if TYPE_CHECKING:
    from chemeascode.domains.piping.yaml_sheets import Conversion

pid_app = typer.Typer(
    name="pid",
    help="P&ID files in other notations than DEXPI XML.",
    no_args_is_help=True,
)
yaml_app = typer.Typer(
    name="yaml",
    help="pyDEXPI's YAML notation: <stem>.dexpi.yaml (the model) and <stem>.drawing.dexpi.yaml "
    "(the drawing). validate, render and the viewer read it; fmt, show and the authoring "
    "commands are XML-only.",
    no_args_is_help=True,
)
pid_app.add_typer(yaml_app, name="yaml")

_LOAD_HINT = "-- fix what `cheme validate` reports for the sheet, then convert it again"


def _taken(paths: list[Path], force: bool) -> list[Path]:
    """The files of *paths* that exist and would be overwritten without *force*."""
    return [] if force else [p for p in paths if p.exists()]


def _report(conversion: Conversion) -> bool:
    written = ", ".join(str(p) for p in conversion.written)
    typer.echo(f"{conversion.source}: wrote {written}")
    if conversion.faithful:
        return True
    typer.echo(
        f"{conversion.source}: error cheme.yaml-round-trip: the model read back differs "
        f"({', '.join(conversion.differences)}) -- keep the source file and report it to pyDEXPI",
        err=True,
    )
    return False


@yaml_app.command("export")
def export(
    sheets: Annotated[list[Path], typer.Argument(help="DEXPI XML sheets, e.g. pid/P-01.xml.")],
    stem: Annotated[
        Path | None,
        typer.Option(
            "--stem",
            help="Where to write (one sheet only): <STEM>.dexpi.yaml and "
            "<STEM>.drawing.dexpi.yaml. Default: beside the XML, same name.",
        ),
    ] = None,
    force: Annotated[
        bool, typer.Option("--force", help="Overwrite YAML files that exist.")
    ] = False,
) -> None:
    """Write DEXPI XML sheets in pyDEXPI's YAML notation and check the round trip (pyDEXPI's
    id_diff of the two models). The XML and plant.yaml are left as they are: point the sheet's
    file: at the .dexpi.yaml and remove the XML once the YAML is the sheet. Exits 1 when a sheet
    does not load or does not read back the same."""
    from chemeascode.domains.piping import dexpi_io
    from chemeascode.domains.piping.yaml_sheets import export_sheet

    if stem is not None and len(sheets) != 1:
        typer.echo("--stem takes one sheet.", err=True)
        raise typer.Exit(2)
    ok = True
    for sheet in sheets:
        base = dexpi_io.yaml_stem(stem if stem is not None else sheet)
        model = base.with_name(base.name + dexpi_io.YAML_SUFFIX)
        taken = _taken([model, dexpi_io.drawing_of(model)], force)
        if taken:
            typer.echo(
                f"{sheet}: not written: {', '.join(str(p) for p in taken)} exist(s) -- pass "
                "--force to overwrite",
                err=True,
            )
            ok = False
            continue
        try:
            ok = _report(export_sheet(sheet, stem)) and ok
        except (ValueError, OSError) as failure:
            reason = str(failure).splitlines()[0]
            typer.echo(f"{sheet}: error dexpi.load: {reason} {_LOAD_HINT}", err=True)
            ok = False
    if not ok:
        raise typer.Exit(1)


@yaml_app.command("import")
def import_(
    model: Annotated[Path, typer.Argument(help="A model file, e.g. pid/P-01.dexpi.yaml.")],
    output: Annotated[
        Path | None,
        typer.Option("--out", help="The DEXPI XML file to write (default: beside it, .xml)."),
    ] = None,
    force: Annotated[
        bool, typer.Option("--force", help="Overwrite the XML file if it exists.")
    ] = False,
) -> None:
    """Write a sheet in pyDEXPI's YAML notation (and the drawing file beside it) as DEXPI XML,
    for tools that need XML, and check the round trip. Exits 1 when it does not load or does
    not read back the same."""
    from chemeascode.domains.piping import dexpi_io
    from chemeascode.domains.piping.yaml_sheets import import_sheet

    target = output if output is not None else dexpi_io.yaml_stem(model).with_suffix(".xml")
    if _taken([target], force):
        typer.echo(f"{model}: not written: {target} exists -- pass --force to overwrite", err=True)
        raise typer.Exit(1)
    try:
        ok = _report(import_sheet(model, output))
    except (ValueError, OSError) as failure:
        reason = str(failure).splitlines()[0]
        typer.echo(f"{model}: error dexpi.load: {reason} {_LOAD_HINT}", err=True)
        raise typer.Exit(1) from failure
    if not ok:
        raise typer.Exit(1)
