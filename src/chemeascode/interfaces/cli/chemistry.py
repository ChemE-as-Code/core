"""``cheme chemistry``: pure-component and binary properties from PubChem, NIST, OSHA, thermo
and the prediction services (domains/chemistry/properties.py), ideal-gas formation data
(domains/chemistry/thermochemistry.py), reaction kinetics (domains/chemistry/kinetics/), the
reaction evidence of a plant (domains/chemistry/evidence.py) and candidate evidence from the Open
Reaction Database (domains/chemistry/ord_evidence.py)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer

chemistry_app = typer.Typer(
    help="Chemistry: component properties from databases and correlations.",
    no_args_is_help=True,
)


@chemistry_app.command("props")
def props(
    component: Annotated[str, typer.Argument(help="Name or CAS number, e.g. ethanol, 64-17-5.")],
    prop: Annotated[
        list[str],
        typer.Option("--property", "-p", help="Property to look up (repeat for several)."),
    ],
    temperature: Annotated[float, typer.Option(help="Temperature.")] = 298.15,
    temperature_unit: Annotated[str, typer.Option(help="Unit of --temperature.")] = "K",
    pressure: Annotated[float, typer.Option(help="Pressure.")] = 101325.0,
    pressure_unit: Annotated[str, typer.Option(help="Unit of --pressure.")] = "Pa",
    source: Annotated[
        list[str] | None,
        typer.Option(help="Ask only these sources (PubChem, NIST, OSHA, Thermo, GRAPPA)."),
    ] = None,
    grappa_endpoint: Annotated[
        str | None, typer.Option(help="Base URL of a running GRAPPA service (last resort).")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Results as JSON.")] = False,
) -> None:
    """Look up properties of one component; each line names the source of its value.

    Without --source the web databases are asked (network). Exits 1 when a property was not
    found.
    """
    from chemeascode.domains.chemistry.properties import (
        SOURCE_ORDER,
        PropertyRetriever,
        Source,
        retrieve_properties,
    )
    from chemeascode.foundation.units import UnitError

    try:
        sources = {Source(s) for s in source} if source else None
    except ValueError as failure:
        typer.echo(f"{failure}; sources: {', '.join(s.value for s in Source)}", err=True)
        raise typer.Exit(2) from failure
    unknown = [p for p in prop if p not in SOURCE_ORDER]
    if unknown:
        typer.echo(f"unknown property: {', '.join(unknown)}", err=True)
        typer.echo(f"known: {', '.join(sorted(SOURCE_ORDER))}", err=True)
        raise typer.Exit(2)
    retriever = PropertyRetriever(sources=sources, grappa_endpoint=grappa_endpoint)
    try:
        results = retrieve_properties(
            component,
            prop,
            temperature=temperature,
            temperature_unit=temperature_unit,
            pressure=pressure,
            pressure_unit=pressure_unit,
            retriever=retriever,
        )
    except UnitError as failure:
        typer.echo(str(failure), err=True)
        raise typer.Exit(2) from failure
    if as_json:
        typer.echo(json.dumps([r.to_dict() for r in results], indent=2, ensure_ascii=False))
    else:
        for r in results:
            if r.ok:
                units = f" {r.units}" if r.units else ""
                typer.echo(f"{r.property}: {r.value}{units} [{r.source}]")
            else:
                typer.echo(f"{r.property}: not found ({r.error})")
    for name, reason in retriever.unavailable.items():
        typer.echo(f"skipped {name}: {reason}", err=True)
    if not all(r.ok for r in results):
        raise typer.Exit(1)


@chemistry_app.command("estimate")
def estimate(
    smiles: Annotated[str, typer.Argument(help="SMILES of one neutral molecule.")],
    prop: Annotated[
        list[str],
        typer.Option("--property", "-p", help="Property to estimate (repeat for several)."),
    ],
    temperature: Annotated[float, typer.Option(help="K, for cp_ideal_gas and cp_solid.")] = 298.15,
    tb: Annotated[
        float | None, typer.Option(help="Measured normal boiling point, K (Joback's Tc).")
    ] = None,
    melting_point: Annotated[
        float | None, typer.Option(help="Melting point, K (needed for cp_solid).")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Results as JSON.")] = False,
) -> None:
    """Estimate properties of a molecule no database holds (extras props and chemistry, offline).

    Joback and Reid 1987 (Tb, Tc, Pc, Vc, ideal-gas dHf and Cp) and Lastovka et al. 2008 (solid
    Cp). Every value is labelled estimated (ASSUMED) with its method; a molecule or temperature
    outside a method's stated range is refused with the reason. Exits 1 when any property was
    refused, 2 on an unknown property or an unreadable SMILES.
    """
    from chemeascode.domains.chemistry.estimates import PROPERTIES
    from chemeascode.domains.chemistry.estimates import estimate as run_estimate
    from chemeascode.integrations.group_contribution import EstimationError, installed

    missing = installed()
    if missing:
        typer.echo(
            f"not installed: {', '.join(missing)} (uv tool install 'cheme-as-code[props,"
            "chemistry]')",
            err=True,
        )
        raise typer.Exit(2)
    unknown = [p for p in prop if p not in PROPERTIES]
    if unknown:
        typer.echo(f"unknown property: {', '.join(unknown)}", err=True)
        typer.echo(f"known: {', '.join(PROPERTIES)}", err=True)
        raise typer.Exit(2)
    try:
        results = run_estimate(smiles, prop, temperature, tb=tb, melting_point=melting_point)
    except EstimationError as failure:
        typer.echo(str(failure), err=True)
        raise typer.Exit(2) from failure
    if as_json:
        typer.echo(json.dumps([r.to_dict() for r in results], indent=2, ensure_ascii=False))
    else:
        for r in results:
            if r.ok:
                at = f" at {r.temperature:g} K" if r.temperature is not None else ""
                typer.echo(
                    f"{r.property}: {r.value:.6g} {r.units}{at} [estimated, ASSUMED: {r.method}]"
                )
            else:
                typer.echo(f"{r.property}: refused ({r.method}: {r.refused})")
        cited = {r.method: r.citation for r in results}
        for method, citation in cited.items():
            typer.echo(f"  {method}: {citation}")
    if not all(r.ok for r in results):
        raise typer.Exit(1)


@chemistry_app.command("thermo")
def thermo(
    components: Annotated[list[str], typer.Argument(help="Names or CAS numbers.")],
    fit: Annotated[
        str | None,
        typer.Option(
            help="LO,HI in K: fit the heat capacity to thermo over this range (beyond 1000 K)."
        ),
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Results as JSON.")] = False,
) -> None:
    """Ideal-gas formation data (dHf, S at 298.15 K, Cp/R polynomial) for process/materials.yaml.

    Prints one `ideal_gas:` entry per component to paste into its components: line (extra
    props, offline). Exits 1 when a component is not known.
    """
    from chemeascode.domains.chemistry.eos import lookup_critical
    from chemeascode.domains.chemistry.thermochemistry import lookup_ideal_gas

    window = None
    if fit is not None:
        try:
            lo, hi = (float(v) for v in fit.split(","))
        except ValueError as failure:
            typer.echo("--fit is LO,HI in K, e.g. 298.15,1500", err=True)
            raise typer.Exit(2) from failure
        window = (lo, hi)
    failed = False
    results = []
    for name in components:
        try:
            data, identity = lookup_ideal_gas(name, window)
        except ImportError as failure:
            typer.echo(
                f"{failure}; install the props extra: pip install 'cheme-as-code[props]'",
                err=True,
            )
            raise typer.Exit(2) from failure
        except ValueError as failure:
            typer.echo(f"{name}: {failure}", err=True)
            failed = True
            continue
        found = {**identity, "ideal_gas": data.model_dump(mode="json")}
        try:
            found["critical"] = lookup_critical(name).model_dump(mode="json")
        except ValueError:
            found["critical"] = None
        results.append(found)
        rng = data.temperature_range
        if not as_json and "fitted" in data.source and rng is not None and rng[1] < 1000.0:
            typer.echo(
                f"# note: {name}: its heat capacity holds from {rng[0]:g} to {rng[1]:g} K only",
                err=True,
            )
        if not as_json:
            entry = data.model_dump(mode="json", exclude_defaults=False)
            entry["cp_R"] = "[" + ", ".join(f"{c:.6g}" for c in data.cp_R) + "]"
            rng = data.temperature_range
            entry["temperature_range"] = f"[{rng[0]:g}, {rng[1]:g}]" if rng else "null"
            text = ", ".join(
                f"{k}: {v}" if k in ("cp_R", "temperature_range") else f"{k}: {json.dumps(v)}"
                for k, v in entry.items()
            )
            typer.echo(
                f"# {identity['name']} ({identity['cas']}, {identity['formula']}, "
                f"{identity['molar_mass']:.5g} kg/kmol)"
            )
            typer.echo(f"ideal_gas: {{{text}}}")
            values = found["critical"]
            if values is None:
                continue
            typer.echo(
                "critical: {"
                + ", ".join(
                    f"{k}: {json.dumps(v) if isinstance(v, str) else f'{v:.6g}'}"
                    for k, v in values.items()
                )
                + "}"
            )
    if as_json:
        typer.echo(json.dumps(results, indent=2))
    if failed:
        raise typer.Exit(1)


@chemistry_app.command("kinetics")
def kinetics(
    reactant: Annotated[
        list[str],
        typer.Option(
            "--reactant",
            "-r",
            help="ID=NAME or ID=SMILES, a reactant (repeat). A formula that is also a SMILES "
            "(CO, NO) is refused: give a name, [C-]#[O+], or smiles:CO.",
        ),
    ],
    product: Annotated[
        list[str] | None,
        typer.Option(
            "--product",
            "-p",
            help="ID=NAME or ID=SMILES, a product (repeat). A formula that is also a SMILES "
            "(CO, NO) is refused: give a name, [C-]#[O+], or smiles:CO.",
        ),
    ] = None,
    t_min: Annotated[
        float | None,
        typer.Option("--tmin", help="K; records must cover it (alone: the one temperature)."),
    ] = None,
    t_max: Annotated[
        float | None,
        typer.Option("--tmax", help="K; records must cover it (alone: the one temperature)."),
    ] = None,
    rmg_endpoint: Annotated[
        str | None, typer.Option(help="Base URL of a running RMG service (else NIST only).")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="The record and rate as JSON.")] = False,
) -> None:
    """Kinetics of an elementary gas-phase reaction from NIST (and RMG), reduced to one Arrhenius
    record, printed as a `rate:` entry for process/reactions.yaml (network).

    The rate is a power law per volume on concentrations (kmol/m3), its A converted from SI
    moles. Exits 1 when no record is found.
    """
    from chemeascode.domains.chemistry.kinetics.filter import filter_kinetics
    from chemeascode.domains.chemistry.kinetics.identification import (
        resolve_smiles,
        validate_smiles,
    )
    from chemeascode.domains.chemistry.kinetics.retrieval import retrieve_kinetics
    from chemeascode.domains.chemistry.rates import rate_law_from_record

    def split(entries: list[str]) -> tuple[list[str], list[str]]:
        ids, names = [], []
        for entry in entries:
            cid, eq, name = entry.partition("=")
            if not eq or not cid or not name:
                typer.echo(f"{entry!r}: give ID=NAME or ID=SMILES", err=True)
                raise typer.Exit(2)
            ids.append(cid)
            names.append(name)
        return ids, names

    reactant_ids, reactant_names = split(reactant)
    product_ids, product_names = split(product or [])
    try:
        reactant_smiles = resolve_smiles(reactant_names)
        product_smiles = resolve_smiles(product_names) if product_names else None
    except (ImportError, ValueError) as failure:
        typer.echo(f"cannot resolve the species: {failure}", err=True)
        raise typer.Exit(2) from failure
    found = retrieve_kinetics(
        reactant_smiles, product_smiles, t_min, t_max, rmg_endpoint=rmg_endpoint
    )
    for source, error in {**found.errors, **found.skipped}.items():
        typer.echo(f"{source}: {error}", err=True)
    try:
        record = filter_kinetics(
            found.rmg_records, found.nist_records, reactant_smiles, product_smiles
        )
        ids = dict(zip(reactant_smiles, reactant_ids, strict=True))
        law = rate_law_from_record(record, ids, canonical=validate_smiles)
    except ValueError as failure:
        typer.echo(f"no kinetics: {failure}", err=True)
        raise typer.Exit(1) from failure
    if as_json:
        typer.echo(
            json.dumps(
                {"record": record.model_dump(mode="json"), "rate": law.model_dump(mode="json")},
                indent=2,
            )
        )
        return
    typer.echo(f"# {record.reaction}: {record.confidence or 'no'} confidence, {record.data_type}")
    typer.echo("rate:")
    for key, value in law.model_dump(mode="json", exclude_defaults=True).items():
        typer.echo(f"  {key}: {json.dumps(value)}")


@chemistry_app.command("ord-search")
def ord_search(
    reactant: Annotated[
        list[str] | None,
        typer.Option(
            "--reactant",
            "-r",
            help="ID=SMILES, ID=INCHIKEY or ID=NAME, a reactant (repeat); ID is the component id "
            "of process/materials.yaml. A formula that is also a SMILES (CO, NO) is refused: give "
            "a name, [C-]#[O+], or smiles:CO.",
        ),
    ] = None,
    product: Annotated[
        list[str] | None,
        typer.Option(
            "--product", "-p", help="ID=SMILES, ID=INCHIKEY or ID=NAME, a product (repeat)."
        ),
    ] = None,
    route: Annotated[
        str, typer.Option(help="The route id of reaction-evidence.yaml the observations are for.")
    ] = "ROUTE",
    limit: Annotated[int, typer.Option(min=1, max=100, help="Records to read at most.")] = 10,
    as_json: Annotated[bool, typer.Option("--json", help="The same entries as JSON.")] = False,
) -> None:
    """Search the Open Reaction Database for records with every given reactant and product, and
    print them as candidate entries of process/reaction-evidence.yaml (network, extra chemistry).

    Writes nothing: read the publication or patent a record names before its numbers support a
    model. An input recorded only as a solvent is no reactant. Exits 1 when no record matches, 2
    when the database cannot be reached.
    """
    import yaml

    from chemeascode.domains.chemistry import ord_evidence
    from chemeascode.integrations.http import HttpError

    def split(entries: list[str] | None) -> list[tuple[str, str]]:
        pairs = []
        for entry in entries or []:
            cid, _, identifier = entry.partition("=")
            if not cid.strip() or not identifier.strip():
                typer.echo(f"{entry!r}: give ID=SMILES, ID=INCHIKEY or ID=NAME", err=True)
                raise typer.Exit(2)
            pairs.append((cid.strip(), identifier.strip()))
        return pairs

    reactants, products = split(reactant), split(product)
    if not reactants and not products:
        typer.echo("give at least one --reactant or --product", err=True)
        raise typer.Exit(2)
    try:
        found_reactants = ord_evidence.resolve_species(reactants)
        found_products = ord_evidence.resolve_species(products)
        ord_evidence.known_components([*found_reactants, *found_products])
    except ImportError as failure:
        typer.echo(
            f"{failure}; install the chemistry extra: pip install 'cheme-as-code[chemistry]'",
            err=True,
        )
        raise typer.Exit(2) from failure
    except ValueError as failure:
        typer.echo(f"cannot resolve the species: {failure}", err=True)
        raise typer.Exit(2) from failure
    try:
        result = ord_evidence.ord_search(found_reactants, found_products, route=route, limit=limit)
    except (HttpError, ValueError) as failure:
        typer.echo(
            f"the Open Reaction Database could not be searched: {failure}\n"
            "This command needs the network; nothing was found or ruled out. Record the search "
            "with status: unavailable.",
            err=True,
        )
        raise typer.Exit(2) from failure
    fragment = result.fragment()
    if as_json:
        typer.echo(json.dumps({**fragment, "more": result.more}, indent=2, ensure_ascii=False))
    else:
        typer.echo(
            f"# {len(result.sources)} Open Reaction Database record(s)"
            + (", and more match: raise --limit or name more components" if result.more else "")
            + ".\n# Candidates for process/reaction-evidence.yaml (CC BY-SA 4.0); nothing was "
            "written. Evidence to check\n# against the publication, not a model basis."
        )
        typer.echo(
            yaml.safe_dump(fragment, sort_keys=False, allow_unicode=True, width=96), nl=False
        )
    if not result.sources:
        typer.echo("no record of the Open Reaction Database matches", err=True)
        raise typer.Exit(1)


@chemistry_app.command("microkinetics")
def microkinetics(
    reaction: Annotated[str, typer.Argument(help="A reaction id of process/reactions.yaml.")],
    temperature: Annotated[float, typer.Option("--temperature", "-T", help="K")],
    pressure: Annotated[
        list[str],
        typer.Option("--pressure", "-p", help="ID=BAR, a partial pressure (repeat)."),
    ],
    product: Annotated[
        str | None,
        typer.Option(help="The component whose TOF is analysed (default: first product)."),
    ] = None,
    cantera: Annotated[
        bool, typer.Option("--cantera", help="Check the steady state with Cantera (extra cantera).")
    ] = False,
    export: Annotated[
        Path | None, typer.Option(help="Write the mechanism as a Cantera YAML input to this file.")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="As JSON.")] = False,
) -> None:
    """A reaction's elementary steps at steady state (mean field): coverages, TOF, degree of rate
    control of every step, apparent activation energy and reaction orders."""
    from chemeascode.domains.chemistry.microkinetics import cantera_yaml
    from chemeascode.domains.process.microkinetic_report import (
        NotAvailable,
        load_chemistry,
        microkinetic_report,
        report_text,
    )
    from chemeascode.interfaces.cli.process import _workspace

    pressures = {}
    for entry in pressure:
        cid, eq, value = entry.partition("=")
        try:
            pressures[cid] = float(value)
        except ValueError:
            eq = ""
        if not eq or not cid or pressures.get(cid, 0.0) < 0:
            typer.echo(f"{entry!r}: give ID=BAR, a pressure not below 0", err=True)
            raise typer.Exit(2)
    if temperature <= 0:
        typer.echo("--temperature is in K, above 0", err=True)
        raise typer.Exit(2)
    root = _workspace().root
    chemistry = load_chemistry(root)
    if export is not None:
        # written first: the input to debug a mechanism whose steady state is not found
        found = chemistry.reactions.by_id().get(reaction) if chemistry.reactions else None
        if found is None or found.mechanism is None:
            typer.echo(f"reaction {reaction} has no mechanism to export", err=True)
            raise typer.Exit(1)
        try:
            export.write_text(
                cantera_yaml(found.mechanism, chemistry.formulas(), name=reaction),
                encoding="utf-8",
                newline="\n",
            )
        except ValueError as failure:
            typer.echo(f"no Cantera input: {failure}", err=True)
            raise typer.Exit(1) from failure
    try:
        result = microkinetic_report(
            root, reaction, temperature, pressures, product, cantera, chemistry=chemistry
        )
    except (NotAvailable, ValueError) as failure:
        typer.echo(str(failure), err=True)
        raise typer.Exit(1) from failure
    except ImportError as failure:
        typer.echo(f"{failure}; install the extra: pip install 'cheme-as-code[cantera]'", err=True)
        raise typer.Exit(2) from failure
    typer.echo(json.dumps(result, indent=2) if as_json else report_text(result))


@chemistry_app.command("speciation")
def speciation(
    add: Annotated[
        list[str] | None,
        typer.Option("--add", "-a", help="REAGENT=MOLALITY (mol/kg water), e.g. Tris=0.1."),
    ] = None,
    temperature: Annotated[float, typer.Option(help="Temperature.")] = 298.15,
    temperature_unit: Annotated[str, typer.Option(help="Unit of --temperature.")] = "K",
    salt: Annotated[
        str | None,
        typer.Option(help="SYSTEM:FORM: the titrant demand to form this salt, e.g. tris:TrisH+."),
    ] = None,
    target_ph: Annotated[
        float | None, typer.Option(help="The titrant demand to reach this pH.")
    ] = None,
    titrant: Annotated[
        str | None, typer.Option(help="Strong acid or base titrant (default HCl or NaOH).")
    ] = None,
    ph: Annotated[
        float | None, typer.Option(help="With --system: the fractions at this pH only.")
    ] = None,
    system: Annotated[str | None, typer.Option(help="Acid-base system for --ph.")] = None,
    ionic_strength: Annotated[
        float, typer.Option(help="With --ph: the ionic strength, mol/kg.")
    ] = 0.0,
    list_data: Annotated[
        bool, typer.Option("--list", help="List the systems and reagents.")
    ] = False,
    as_json: Annotated[bool, typer.Option("--json", help="The result as JSON.")] = False,
) -> None:
    """Aqueous acid-base speciation (screening): pH, species fractions, buffer capacity and the
    acid or base demand of a neutralisation or salt formation, from the charge balance with the
    pK data of acid_base.yml and Davies activity coefficients.

    Refused (exit 3, with a rule id) above I = 0.5 mol/kg, outside 0-50 C, or for an unknown
    reagent or system; exit 2 on invalid input."""
    from chemeascode.domains.chemistry.speciation import (
        SpeciationError,
        acid_base_table,
        speciate,
        species_fractions,
    )
    from chemeascode.foundation.units import convert_units

    if list_data:
        table = acid_base_table()
        for s in table.systems:
            steps = ", ".join(f"{p.pK:g}" for p in s.steps)
            typer.echo(f"system {s.id}: {' / '.join(s.forms)} (pK {steps} at 25 C)")
        for r in table.reagents:
            where = f"{r.system} as {r.form}" if r.system else "strong"
            ions = ", ".join(f"{n} {i}" for i, n in r.ions.items())
            typer.echo(f"reagent {r.id}: {r.name} ({where}{'; ' + ions if ions else ''})")
        return
    try:
        temperature_K = convert_units(temperature, temperature_unit, "K")
        if ph is not None:
            if system is None or add:
                raise ValueError("--ph needs --system and no --add")
            fractions = species_fractions(system, ph, temperature_K, ionic_strength)
            if as_json:
                typer.echo(json.dumps(fractions.model_dump(mode="json"), indent=2))
                return
            typer.echo(
                f"{fractions.system} at pH {fractions.pH:g}, {fractions.temperature_K:.2f} K, "
                f"I = {fractions.ionic_strength_mol_per_kg:g} mol/kg"
            )
            for form, f in fractions.fractions.items():
                typer.echo(f"  {form}: {f:.6f}")
            typer.echo(
                "pK (I = 0): "
                + ", ".join(f"{p:.3f}" for p in fractions.pK)
                + "; apparent pK' at this I: "
                + ", ".join(f"{p:.3f}" for p in fractions.apparent_pK)
            )
            return
        composition: dict[str, float] = {}
        for item in add or []:
            name, sep, value = item.partition("=")
            if not sep:
                raise ValueError(f"--add {item!r}: give REAGENT=MOLALITY")
            composition[name.strip()] = composition.get(name.strip(), 0.0) + float(value)
        salt_form = None
        if salt is not None:
            sid, sep, form = salt.partition(":")
            if not sep:
                raise ValueError(f"--salt {salt!r}: give SYSTEM:FORM, e.g. tris:TrisH+")
            salt_form = (sid.strip(), form.strip())
        result = speciate(
            composition, temperature_K, target_ph=target_ph, salt=salt_form, titrant=titrant
        )
    except SpeciationError as refusal:
        typer.echo(f"refused {refusal.rule}: {refusal.message} -- {refusal.hint}", err=True)
        raise typer.Exit(3) from refusal
    except ValueError as failure:
        typer.echo(str(failure), err=True)
        raise typer.Exit(2) from failure
    if as_json:
        typer.echo(json.dumps(result.model_dump(mode="json"), indent=2))
        return
    typer.echo(
        f"pH {result.pH:.3f} (activity; -log10 m(H+) {result.p_mH:.3f}) at "
        f"{result.temperature_K:.2f} K, I = {result.ionic_strength_mol_per_kg:.4g} mol/kg"
    )
    for s in result.systems:
        forms = ", ".join(f"{form} {f:.4f}" for form, f in s.fractions.items())
        apparent = ", ".join(f"{p:.3f}" for p in s.apparent_pK)
        typer.echo(f"  {s.system} {s.total_mol_per_kg:.6g} mol/kg: {forms} (pK' {apparent})")
    typer.echo(f"buffer capacity: {result.buffer_capacity_mol_per_kg_pH:.4g} mol/(kg pH)")
    if result.demand is not None:
        d = result.demand
        typer.echo(
            f"demand ({d.basis} {d.target}): {d.amount_mol_per_kg:.6g} mol {d.titrant} per kg "
            f"water; end point pH {d.end_point_pH:.3f}, I = "
            f"{d.end_point_ionic_strength_mol_per_kg:.4g} mol/kg"
        )
    for note in result.notes:
        typer.echo(f"note: {note}")
    for limitation in result.limitations:
        typer.echo(f"limitation: {limitation}")


@chemistry_app.command("library")
def library(
    entry: Annotated[str | None, typer.Argument(help="An entry id (none: list them).")] = None,
    add: Annotated[
        bool, typer.Option("--add", help="Add the entry's components, reactions and catalysts.")
    ] = False,
    as_json: Annotated[bool, typer.Option("--json", help="As JSON.")] = False,
) -> None:
    """The reaction library: industrial processes with their components (ideal-gas data,
    critical constants), reactions and typical catalysts. Without an id, list them; with one,
    show it; with --add, add it to process/materials.yaml, reactions.yaml and catalysts.yaml."""
    from chemeascode.domains.process.reaction_library import Conflict, add_entry, entries

    found = entries()
    if entry is None:
        if as_json:
            typer.echo(json.dumps({k: v.title for k, v in found.items()}, indent=2))
            return
        for key, value in found.items():
            typer.echo(f"{key:22} {value.model_basis.kind:22} {value.title}")
        return
    if entry not in found:
        typer.echo(f"no library entry {entry!r}; `cheme chemistry library` lists them", err=True)
        raise typer.Exit(2)
    item = found[entry]
    if add:
        from chemeascode.interfaces.cli.process import _workspace

        try:
            result = add_entry(_workspace().root, entry)
        except Conflict as failure:
            typer.echo(str(failure), err=True)
            raise typer.Exit(1) from failure
        for path, ids in result.added.items():
            typer.echo(f"{path}: added {', '.join(ids)}")
        if result.present:
            typer.echo(f"already there: {', '.join(result.present)}")
        if not result.added:
            typer.echo("nothing to add")
        typer.echo(_basis_line(item))
        return
    if as_json:
        typer.echo(item.model_dump_json(indent=2, by_alias=True))
        return
    lo, hi = item.window.temperature
    plo, phi = item.window.pressure
    typer.echo(f"{item.id}: {item.title}")
    typer.echo(f"  window {lo:g}-{hi:g} K, {plo:g}-{phi:g} kPa(a)")
    typer.echo("  components: " + ", ".join(c.id for c in item.components))
    for reaction in item.reactions:
        typer.echo(
            f"  {reaction.id}: {reaction.equation or reaction.stoichiometry}"
            + (f" ({reaction.catalyst})" if reaction.catalyst else "")
        )
    for cat in item.catalysts:
        typer.echo(f"  catalyst {cat.id}: {cat.name or cat.active_phase}")
    typer.echo("  " + _basis_line(item))
    for source in item.sources:
        typer.echo(f"  source: {source}")


@chemistry_app.command("evidence")
def evidence(
    as_json: Annotated[bool, typer.Option("--json", help="As JSON.")] = False,
) -> None:
    """The route comparison of process/reaction-evidence.yaml: per route its sources and
    observations, the temperature, pressure, conversion, selectivity and yield reported (each
    kept apart), kinetics, conflicts, sources not read and gaps, then the model basis and the
    file's cheme.evidence-* findings. Exit 1 on an error finding."""
    from chemeascode.domains.chemistry.evidence import (
        EVIDENCE_FILE,
        comparison_text,
        route_comparison,
    )
    from chemeascode.foundation.schemas.run import finding_dict
    from chemeascode.interfaces.cli.process import _workspace
    from chemeascode.project.evidence import comparison

    root = _workspace().root
    if not (root / EVIDENCE_FILE).is_file():
        typer.echo(f"no {EVIDENCE_FILE}; skill reaction-evidence-search writes it", err=True)
        raise typer.Exit(2)
    found, findings = comparison(root)
    if as_json:
        document = {
            "file": EVIDENCE_FILE,
            "routes": [s.as_dict() for s in route_comparison(found)] if found else None,
            "model_basis": (
                found.model_basis.model_dump(mode="json")
                if found is not None and found.model_basis is not None
                else None
            ),
            "findings": [finding_dict(f) for f in findings],
        }
        typer.echo(json.dumps(document, indent=2))
    else:
        if found is not None:
            typer.echo(comparison_text(found))
        if findings:
            typer.echo("")
        for finding in findings:
            typer.echo(finding.format())
    if any(f.level == "error" for f in findings):
        raise typer.Exit(1)


def _basis_line(item) -> str:
    """``model basis: <kind> (<note>)``: which reactor model the entry's data supports."""
    basis = item.model_basis
    kind = basis.kind + (f", {basis.provenance}" if basis.provenance else "")
    return f"model basis: {kind}" + (f" ({basis.note})" if basis.note else "")


@chemistry_app.command("thermoml")
def thermoml(
    source: Annotated[str, typer.Argument(metavar="FILE|DOI")],
    number: Annotated[int | None, typer.Option("--set", help="XML data set number.")] = None,
    as_json: Annotated[bool, typer.Option("--json")] = False,
    write_references: Path | None = None,
) -> None:
    """List measured ThermoML sets or export sourced measurements in SI."""
    from xml.etree.ElementTree import ParseError

    import yaml

    from chemeascode.integrations.http import HttpError
    from chemeascode.integrations.thermoml import binary_vle, read_thermoml, references, tie_lines

    try:
        report = read_thermoml(source)
        if number is not None:
            report["sets"] = [d for d in report["sets"] if d["number"] == number]
            if not report["sets"]:
                raise ValueError(f"no data set {number}")
        if write_references:
            with write_references.open("x", encoding="utf8", newline="\n") as file:
                yaml.safe_dump(references(report), file, sort_keys=False)
    except (OSError, ValueError, ParseError, HttpError) as error:
        typer.echo(
            f"{source} [thermoml.read] {error}. Check file, DOI, set and output path.",
            err=True,
        )
        raise typer.Exit(1) from error
    if as_json:
        typer.echo(
            json.dumps(dict(report, vle=list(binary_vle(report)), lle=list(tie_lines(report))))
        )
    else:
        typer.echo(report["doi"] or source)
        for d in report["sets"]:
            names = ", ".join(
                report["compounds"].get(k, {}).get("name", k) for k in d["components"]
            )
            columns = ", ".join(c["column"] for c in d["columns"])
            typer.echo(
                f"{d['number']}  {names}  {', '.join(d['phases'])}  {len(d['rows'])} rows {columns}"
            )


@chemistry_app.command("solubility")
def solubility(
    solute: str,
    solvent: str | None = None,
    antisolvent: str | None = None,
    source: str | None = None,
    antisolvent_source: str | None = None,
    table: bool = False,
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """List BigSolDB measurements by name, CAS, release SMILES or InChIKey.

    --table --solvent S emits crystallizer points. Add --antisolvent A for a two-column grid.
    """
    from dataclasses import asdict

    import yaml

    from chemeascode.domains.chemistry.solubility import fragment
    from chemeascode.integrations import bigsol
    from chemeascode.integrations.http import HttpClient, HttpError

    try:
        if table and not solvent or antisolvent is not None and not table:
            raise ValueError("use --table --solvent S [--antisolvent A]")
        if source and not table or antisolvent_source and not antisolvent:
            raise ValueError(
                "use --source with --table and --antisolvent-source with --antisolvent"
            )
        client = HttpClient()
        groups = bigsol.lookup(bigsol.dataset(client), solute, None if antisolvent else solvent)
        if table and solvent:
            output = fragment(groups, solvent, antisolvent, source, antisolvent_source)
            typer.echo(json.dumps(output) if as_json else yaml.safe_dump(output, sort_keys=False))
        elif as_json:
            typer.echo(
                json.dumps(
                    {
                        "attribution": bigsol.CREDIT,
                        "solvents": {
                            s: {
                                "range_K": [ps[0].temperature_K, ps[-1].temperature_K],
                                "points": [asdict(p) for p in ps],
                            }
                            for s, ps in groups.items()
                        },
                    }
                )
            )
        else:
            typer.echo(bigsol.CREDIT)
            for s, ps in groups.items():
                typer.echo(f"{ps[0].name} in {s} ({ps[0].temperature_K}–{ps[-1].temperature_K} K)")
                for p in ps:
                    ratio = "unavailable" if p.kg_kg_solvent is None else f"{p.kg_kg_solvent:.8g}"
                    typer.echo(
                        f"  {p.temperature_K} K  x={p.mole_fraction}  "
                        f"{p.mol_L if p.mol_L is not None else 'unavailable'} mol/L of solvent  "
                        f"{ratio} kg/kg_solvent  {p.source}  "
                        f"solid form={p.solid_form_label or 'unknown'}"
                    )
    except (ValueError, OSError, HttpError) as exc:
        typer.echo(
            f"{bigsol.FILE} cheme.chemistry-solubility {exc}. Check inputs and cache access.",
            err=True,
        )
        raise typer.Exit(1) from exc
