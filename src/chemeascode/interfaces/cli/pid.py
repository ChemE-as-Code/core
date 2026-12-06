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
) -> None:
    """Write DEXPI XML sheets in pyDEXPI's YAML notation and check the round trip (pyDEXPI's
    id_diff of the two models). The XML and plant.yaml are left as they are: point the sheet's
    file: at the .dexpi.yaml and remove the XML once the YAML is the sheet. Exits 1 when a sheet
    does not load or does not read back the same."""
    from chemeascode.domains.piping.yaml_sheets import export_sheet

    if stem is not None and len(sheets) != 1:
        typer.echo("--stem takes one sheet.", err=True)
        raise typer.Exit(2)
    ok = True
    for sheet in sheets:
        try:
            ok = _report(export_sheet(sheet, stem)) and ok
        except (ValueError, OSError) as failure:
            typer.echo(f"{sheet}: error dexpi.load: {str(failure).splitlines()[0]}", err=True)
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
) -> None:
    """Write a sheet in pyDEXPI's YAML notation (and the drawing file beside it) as DEXPI XML,
    for tools that need XML, and check the round trip. Exits 1 when it does not load or does
    not read back the same."""
    from chemeascode.domains.piping.yaml_sheets import import_sheet

    try:
        ok = _report(import_sheet(model, output))
    except (ValueError, OSError) as failure:
        typer.echo(f"error dexpi.load: {str(failure).splitlines()[0]}", err=True)
        raise typer.Exit(1) from failure
    if not ok:
        raise typer.Exit(1)
