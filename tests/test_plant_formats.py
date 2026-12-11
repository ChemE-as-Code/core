"""The shared plant formats (ADR 0080): plant-formats' checks in ``cheme validate``,
``cheme migrate --to plant-formats``, and P&IDs in pyDEXPI's YAML notation."""

# The fixtures copy one-line list entries as the process library writes them.
# ruff: noqa: E501

import os
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from chemeascode.foundation.provenance import file_fingerprint
from chemeascode.foundation.workspace import Workspace
from chemeascode.interfaces.cli import app
from chemeascode.project.pac_migration.common import numbers, unit_suffix
from chemeascode.project.pac_migration.plan import plan_migration
from chemeascode.project.shared_formats import shared_format_findings
from chemeascode.project.validate import validate_workspace

runner = CliRunner()


def _plain(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")
    return path


def strict_findings(path: Path) -> list:
    """plant-formats' own findings for *path*, as ``plant-formats validate --strict`` counts."""
    from plant_formats import validate_file

    return [f for f in validate_file(path) if f.level in ("error", "warning")]


# ---- plant-formats' checks in cheme validate --------------------------------------------------


@pytest.fixture
def mini(tmp_path: Path) -> Path:
    root = tmp_path / "mini"
    write(root, "plant.yaml", "name: Mini plant\n")
    return root


def test_a_plant_without_shared_files_does_not_load_plant_formats(mini: Path):
    write(mini, "process/design-basis.yaml", "capacity: {gox_t_per_d: 500}\n")
    code = (
        "import sys\nfrom pathlib import Path\n"
        "from chemeascode.foundation.workspace import Workspace\n"
        "from chemeascode.project.validate import validate_workspace\n"
        f"report = validate_workspace(Workspace(Path({str(mini)!r})))\n"
        "assert not any(f.rule.startswith('pac.') for f in report.findings)\n"
        "print('plant_formats' in sys.modules)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], check=False, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False"


def test_the_manifest_is_validated_first_and_its_findings_keep_their_rules(mini: Path):
    write(
        mini,
        "plant.pac.yaml",
        """
        schema: pac/plant/0.1
        documents:
          tagging: shared/tagging.yaml
          design_basis: process/design-basis.yaml
        """,
    )
    write(
        mini,
        "process/design-basis.yaml",
        """
        site:
          elevation: {value: 5, unit: m, provenance: assumed}
          design_ambient: {value: 30, unit: degC, provenance: specified}
        """,
    )
    report = validate_workspace(Workspace(mini))
    pac = [f for f in report.findings if f.rule.startswith("pac.")]
    assert {f.rule for f in pac} == {"pac.document-missing", "pac.unit-legacy"}
    legacy = next(f for f in pac if f.rule == "pac.unit-legacy")
    assert legacy.file == "process/design-basis.yaml"
    assert legacy.line == 3
    assert legacy.level == "warning"
    assert legacy.hint == "write 'Cel'"
    assert legacy.id == "process/design-basis.yaml#pac.unit-legacy:site/design_ambient"
    missing = next(f for f in pac if f.rule == "pac.document-missing")
    assert (missing.file, missing.level) == ("plant.pac.yaml", "error")
    assert "shared formats" in report.compared["lists"]
    assert report.findings.index(missing) < len(pac)  # before cheme-as-code's own findings


def test_a_shared_document_outside_any_manifest_is_validated_alone(mini: Path):
    write(mini, "shared/tagging.yaml", "schema: pac/tagging/0.1\nbogus: 1\n")
    found = shared_format_findings(Workspace(mini))
    assert {(f.file, f.rule) for f in found.findings} == {
        ("shared/tagging.yaml", "pac.field-unknown"),
        ("shared/tagging.yaml", "pac.field-missing"),
    }
    assert found.manifest is None


def test_a_pure_shared_plant_gets_only_the_shared_checks(tmp_path: Path):
    root = tmp_path / "pure"
    write(root, "plant.yaml", "schema: pac/plant/0.1\ndocuments: {}\n")
    report = validate_workspace(Workspace(root))
    assert [f.rule for f in report.findings] == ["cheme.pac-only-plant"]


def test_a_derived_document_whose_source_changed_is_reported(mini: Path):
    source = write(mini, "equipment/equipment-list.yaml", "equipment: []\n")
    write(
        mini,
        "pac/equipment-list.yaml",
        f"""
        # cheme-derived-from: equipment/equipment-list.yaml {file_fingerprint(source)}
        schema: pac/equipment-list/0.1
        equipment: []
        """,
    )
    assert not shared_format_findings(Workspace(mini)).findings
    source.write_text("equipment: []  # changed\n", encoding="utf-8")
    found = shared_format_findings(Workspace(mini)).findings
    assert [(f.rule, f.level, f.line) for f in found] == [
        ("cheme.pac-derived-outdated", "warning", 1)
    ]


# ---- cheme migrate --to plant-formats ---------------------------------------------------------

DESIGN_BASIS = """
# What the plant must do.
# Values marked ASSUMED are estimates.
capacity:
  basis: GOX product to pipeline
  gox_t_per_d: 500
  gox_nm3_per_h: 14600              # the same flow in Nm3/h
  liquid_production_kg_per_h: {lox: 600, lin: 600}     # ASSUMED, limited by refrigeration
  operating_hours_per_year: 8400    # ASSUMED
feeds:
  - name: Air
    composition_mol_percent: {N2: 78.084, O2: 20.9476, Ar: 0.934, CO2: 0.042}   # DESIGN SPECIFICATION
    flow_nm3_per_h: 85840           # DESIGN SPECIFICATION (D-1); the recovery stays ASSUMED
    conditions: {pressure_bara: 1.013, temperature_degc: 30}
    trace_ppm_as_CH4: 5
utilities:
  - {name: Cooling water, supply_degc: 25, note: pressure ASSUMED}
  - {name: Power, voltage_kv: 6.6}
site:
  elevation_m: 5                    # ASSUMED
"""

MATERIALS = """
# Components. Schema cheme/process/v1.
schema: cheme/process/v1
kind: materials
components:
  - {id: N2, name: Nitrogen, formula: N2, cas: 7727-37-9, molar_mass: 28.014, normal_boiling_point: 77.36}
  - {id: O2, name: Oxygen, formula: O2, cas: 7782-44-7, molar_mass: 31.998}
  - {id: AR, name: Argon, formula: Ar, cas: 7440-37-1, molar_mass: 39.948}
  - {id: CO2, name: Carbon dioxide, formula: CO2, cas: 124-38-9, molar_mass: 44.009, smiles: O=C=O}
"""

FLOWSHEET = """
schema: cheme/process/v1
kind: flowsheet
units: {pressure: bar(a), temperature: °C, flow: kg/h, duty: kW}
cases:
  - {id: design, description: Design case, default: true}
"""

SIMULATION = """
# The simulation.
schema: cheme/simulation/v1
kind: simulation
simulator: dwsim
property_package: Peng-Robinson (PR)
interaction_parameters:
  - components: [AR, O2]
    kij: {value: 0.0143, provenance: assumed, source: "fitted"}
tear_streams: [S5]
specs:
  K1101:  # main air compressor
    outlet_pressure: {value: 6.02, provenance: assumed, source: "D-1, D-2"}
    efficiency: {value: 0.82, provenance: assumed}
    stages: 3
    pressure_drop: {value: 0.05, unit: bar, provenance: given, source: per cooler}
  V2101:
    unit: component_separator
    recoveries: {N2: 1.0, O2: 1.0}
    recovery_outlet: out
  X3101:
    split: {regen: 0.25}  # ASSUMED
  C3101:
    outlets: {n2: vapor}
"""

EQUIPMENT = """
# Equipment list.
equipment:
  # ---- P-01
  - {tag: K-1101, type: CentrifugalCompressor, service: Main air compressor, sheet: P-01, design_pressure_barg: 8, design_temperature_degc: 180, material: CS, notes: "Three stages. ASSUMED."}
  # ---- P-03
  - {tag: C-3101, type: ProcessColumn, service: HP column, sheet: P-03, design_pressure_barg: 7, design_temperature_degc: -196,
     dimensions: {diameter: 4, height: 30}}
"""

LINES = """
lines:
  - {number: AIR-1001, from: BL, to: K-1101, nominal_diameter: DN600, pressure_class: PN10, fluid: Air, sheet: P-01}
  - {number: AIR-1002, from: K-1101, to: S-1101, nominal_diameter: DN300, fluid: Air, notes: To the silencer.}
"""

INSTRUMENTS = """
instruments:
  - {tag: PIC-1103, service: MAC discharge pressure, sheet: P-01, notes: Override on IGV.}
"""


@pytest.fixture
def library(mini: Path) -> Path:
    write(mini, "process/design-basis.yaml", DESIGN_BASIS)
    write(mini, "process/materials.yaml", MATERIALS)
    write(mini, "process/flowsheet.yaml", FLOWSHEET)
    write(mini, "process/simulation.yaml", SIMULATION)
    write(mini, "equipment/equipment-list.yaml", EQUIPMENT)
    write(mini, "piping/line-list.yaml", LINES)
    write(mini, "control/instrument-list.yaml", INSTRUMENTS)
    return mini


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("pressure_barg", ("pressure", "bar{g}")),
        ("gox_t_per_d", ("gox", "t/d")),
        ("flow_nm3_per_h", ("flow", "m3{normal}/h")),
        ("operating_hours_per_year", ("operating_time", "h/a")),
        ("CO2_ppm", ("CO2", "[ppm]")),
        ("temperature_degc", ("temperature", "Cel")),
        ("kij", None),
        ("_barg", None),
    ],
)
def test_units_are_read_from_key_names(key, expected):
    assert unit_suffix(key) == expected


def test_the_design_basis_moves_to_the_shared_notation_in_place(library: Path):
    path = library / "process/design-basis.yaml"
    before = path.read_text(encoding="utf-8")
    migration = plan_migration(library)
    change = next(c for c in migration.changes if c.name == "process/design-basis.yaml")
    after = change.after
    # comments, texts and order stay; only the converted values change
    assert after.startswith("# What the plant must do.\n# Values marked ASSUMED are estimates.\n")
    assert "provenance: specified" in after.splitlines()[2]
    assert "  gox: {value: 500, unit: t/d}\n" in after
    assert "  gox_nm3_per_h: 14600              # the same flow in Nm3/h" in after
    assert (
        "  liquid_production: {lox: {value: 600, unit: kg/h, provenance: assumed}, "
        "lin: {value: 600, unit: kg/h, provenance: assumed}}     # ASSUMED, limited by" in after
    )
    assert "operating_time: {value: 8400, unit: h/a, provenance: assumed}    # ASSUMED" in after
    assert (
        'composition: {basis: mole, unit: "%", values: {nitrogen: 78.084, oxygen: 20.9476, '
        "argon: 0.934, carbon_dioxide: 0.042}}" in after
    )
    # DESIGN SPECIFICATION comes first in the comment: specified (the file's default)
    assert 'flow: {value: 85840, unit: "m3{normal}/h"}  ' in after
    assert 'pressure: {value: 1.013, unit: "bar{a}"}' in after
    # a name that would lose its quantity keeps it: supply_degc is the supply temperature
    assert "supply_temperature: {value: 25, unit: Cel, provenance: assumed}" in after
    assert "voltage: {value: 6.6, unit: kV}" in after
    assert "elevation: {value: 5, unit: m, provenance: assumed}" in after
    assert "trace_ppm_as_CH4: 5" in after
    # no number changed, cheme-as-code still reads it
    assert numbers(yaml.safe_load(after)) == numbers(yaml.safe_load(before))
    from chemeascode.schemas import LIST_SCHEMAS

    LIST_SCHEMAS["design_basis"].model_validate(yaml.safe_load(after))
    rules = {(f.rule, f.key) for f in migration.findings if f.file == "process/design-basis.yaml"}
    assert ("cheme.migrate-unconverted", "capacity/gox_nm3_per_h") in rules
    assert ("cheme.migrate-unconverted", "feeds/0/trace_ppm_as_CH4") in rules
    assert ("cheme.migrate-provenance", "utilities/0/supply_degc") in rules
    assert path.read_text(encoding="utf-8") == before  # nothing written yet


def test_the_derived_documents_pass_plant_formats_strict(library: Path):
    migration = plan_migration(library)
    names = {c.name for c in migration.changes}
    assert names == {
        "process/design-basis.yaml",
        "pac/components.yaml",
        "pac/simulation-basis.yaml",
        "equipment/equipment-list.yaml",
        "piping/line-list.yaml",
        "control/instrument-list.yaml",
        "plant.pac.yaml",
    }
    assert not migration.refused
    before = {k: v.model_dump() for k, v in Workspace(library).parsed_lists().items()}
    migration.write()
    # the lists are the shared source now, and cheme-as-code reads them as before (ADR 0095)
    after = {k: v.model_dump() for k, v in Workspace(library).parsed_lists().items()}
    assert after == before
    assert strict_findings(library / "plant.pac.yaml") == []
    report = validate_workspace(Workspace(library))
    assert not [f for f in report.findings if f.rule.startswith("pac.")]
    # a second run has nothing left to do, and reports only what the first left
    again = plan_migration(library)
    assert again.changes == []
    assert {f.key for f in again.findings if f.rule == "cheme.migrate-unconverted"} == {
        f.key for f in migration.findings if f.rule == "cheme.migrate-unconverted"
    }


def test_the_shared_lists_carry_comments_ids_units_and_keep_the_rest(library: Path):
    migration = plan_migration(library)
    text = {c.name: c.after for c in migration.changes}
    equipment = text["equipment/equipment-list.yaml"]
    assert "cheme-derived-from" not in equipment  # the list is the source, no copy
    assert equipment.startswith("# Equipment list.\nschema: pac/equipment-list/")
    assert "equipment:\n  # ---- P-01\n  - id: eq_k1101" in equipment  # the section comments
    assert "  # ---- P-03\n  - id: eq_c3101" in equipment
    data = yaml.safe_load(equipment)
    k1101, c3101 = data["equipment"]
    assert k1101["UpperLimitDesignPressure"] == {"value": 8, "unit": "bar{g}"}
    assert k1101["UpperLimitDesignTemperature"] == {"value": 180, "unit": "Cel"}
    assert data["provenance"] == "assumed"
    # below 0 C cheme-as-code's one design temperature is the minimum
    assert c3101["LowerLimitDesignTemperature"] == {"value": -196, "unit": "Cel"}
    assert c3101["dimensions"] == {
        "outside diameter": {"value": 4, "unit": "m"},
        "height": {"value": 30, "unit": "m"},
    }
    lines = yaml.safe_load(text["piping/line-list.yaml"])["lines"]
    assert lines[0]["from"] == "battery_limit" and lines[0]["to"] == "eq_k1101"
    assert "FluidCode" not in lines[0]  # not guessed from the number's prefix
    # S-1101 is no item of the lists: kept as cheme-as-code wrote it
    assert "to" not in lines[1] and lines[1]["x-cheme"] == {"to": "S-1101"}
    instruments = yaml.safe_load(text["control/instrument-list.yaml"])["instruments"]
    assert instruments == [
        {
            "id": "in_pic_1103",
            "tag": "PIC-1103",
            "service": "MAC discharge pressure",
            "sheet": "P-01",
            "note": "Override on IGV.",
        }
    ]
    # nothing of the lists is left behind
    assert not [
        f
        for f in migration.findings
        if f.file.endswith(("-list.yaml", "special-items.yaml")) and f.level != "info"
    ]
    dropped = [f for f in migration.findings if f.rule == "cheme.migrate-dropped"]
    assert any("smiles (1)" in f.message for f in dropped)


def test_components_and_the_simulation_basis_take_their_units_from_the_flowsheet(library: Path):
    migration = plan_migration(library)
    text = {c.name: c.after for c in migration.changes}
    components = yaml.safe_load(text["pac/components.yaml"])
    assert [c["id"] for c in components["components"]] == [
        "nitrogen",
        "oxygen",
        "argon",
        "carbon_dioxide",
    ]
    assert components["components"][0]["MolecularWeight"] == {
        "value": 28.014,
        "unit": "kg/kmol",
    }
    basis = yaml.safe_load(text["pac/simulation-basis.yaml"])
    assert basis["provenance"] == "assumed"
    k1101 = basis["specs"]["K1101"]
    assert k1101["outlet_pressure"] == {"value": 6.02, "unit": "bar{a}", "source": "D-1, D-2"}
    assert k1101["efficiency"] == {"value": 0.82, "unit": "1"}
    assert k1101["pressure_drop"]["provenance"] == "given"
    assert k1101["stages"] == 3
    assert basis["specs"]["V2101"]["recoveries"] == {
        "nitrogen": {"value": 1.0, "unit": "1"},
        "oxygen": {"value": 1.0, "unit": "1"},
    }
    assert basis["property_method"]["interaction_parameters"][0]["components"] == [
        "argon",
        "oxygen",
    ]
    assert basis["cases"] == [{"id": "design", "description": "Design case", "default": True}]
    assert "outlets" not in basis["specs"]["C3101"]
    assert "  K1101:  # main air compressor" in text["pac/simulation-basis.yaml"]


def test_cheme_migrate_prints_a_plan_and_a_diff_and_writes_only_with_write(library: Path):
    result = runner.invoke(app, ["migrate", str(library), "--to", "plant-formats"])
    output = _plain(result.output)
    assert result.exit_code == 1, output
    assert "process/design-basis.yaml: would rewrite" in output
    assert "plant.pac.yaml: would write (shared manifest)" in output
    assert "+++ b/equipment/equipment-list.yaml" in output
    assert not (library / "plant.pac.yaml").exists()
    result = runner.invoke(app, ["migrate", str(library), "--to", "plant-formats", "--write"])
    assert result.exit_code == 0, _plain(result.output)
    assert (library / "plant.pac.yaml").is_file()
    manifest = yaml.safe_load((library / "plant.pac.yaml").read_text(encoding="utf-8"))
    assert manifest["order"][:3] == ["components", "design_basis", "simulation_basis"]
    result = runner.invoke(app, ["migrate", str(library), "--to", "plant-formats"])
    assert result.exit_code == 0
    assert "Nothing to migrate" in _plain(result.output)


def test_cheme_migrate_without_to_keeps_its_schema_versions_behaviour(library: Path):
    result = runner.invoke(app, ["migrate", str(library)])
    assert "plant.yaml: would migrate plant v0 -> v1" in _plain(result.output)


# ---- P&IDs in pyDEXPI's YAML notation ---------------------------------------------------------


@pytest.fixture
def yaml_plant(plant: Path) -> Path:
    """The reference P&ID as pid/P-01.dexpi.yaml (and its drawing), the XML removed."""
    from chemeascode.domains.piping.fmt import format_file

    xml = plant / "pid" / "P-01.xml"
    format_file(xml)  # readable ids on every object, as a plant's sheets have
    result = runner.invoke(app, ["pid", "yaml", "export", str(xml)])
    assert result.exit_code == 0, _plain(result.output)
    xml.unlink()
    return plant


def test_export_writes_both_files_and_checks_the_round_trip(plant: Path):
    from chemeascode.domains.piping.yaml_sheets import export_sheet, import_sheet

    conversion = export_sheet(plant / "pid" / "P-01.xml")
    assert conversion.faithful
    assert [p.name for p in conversion.written] == ["P-01.dexpi.yaml", "P-01.drawing.dexpi.yaml"]
    back = import_sheet(conversion.written[0], plant / "back.xml")
    assert back.faithful
    from chemeascode.domains.piping.fmt import format_file

    assert not format_file(plant / "back.xml", check=True).changed  # cheme fmt's form


def test_a_yaml_sheet_validates_like_its_xml(plant: Path):
    from chemeascode.domains.piping.fmt import format_file
    from chemeascode.domains.piping.yaml_sheets import export_sheet
    from chemeascode.project.validate import validate_pid

    xml = plant / "pid" / "P-01.xml"
    format_file(xml)
    xml_findings, xml_model = validate_pid(xml, "pid/P-01.xml")
    conversion = export_sheet(xml)
    yaml_findings, yaml_model = validate_pid(conversion.written[0], "pid/P-01.dexpi.yaml")
    assert xml_model is not None and yaml_model is not None

    def rules(found):
        return sorted(
            (f.rule, f.level, tuple(f.ids)) for f in found if f.rule != "cheme.yaml-sheet"
        )

    assert rules(yaml_findings) == rules(xml_findings)
    assert any(f.rule == "cheme.yaml-sheet" for f in yaml_findings)
    text = conversion.written[0].read_text(encoding="utf-8").splitlines()
    for finding in yaml_findings:
        if finding.line is not None and finding.ids:
            assert f"id: {finding.ids[0]}" in text[finding.line - 1] or any(
                f"id: {i}" in text[finding.line - 1] for i in finding.ids
            )


def test_a_yaml_sheet_that_does_not_load_names_its_line(yaml_plant: Path):
    from chemeascode.project.validate import validate_pid

    path = yaml_plant / "pid" / "P-01.dexpi.yaml"
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace("class: EngineeringModel", "class: EngineeringModel\n  bogus: 1", 1),
        encoding="utf-8",
    )
    findings, model = validate_pid(path, "pid/P-01.dexpi.yaml")
    assert model is None
    assert [(f.rule, f.level) for f in findings] == [("dexpi.load", "error")]
    assert findings[0].line is not None


def test_workspace_validate_render_and_text_tools_on_a_yaml_sheet(yaml_plant: Path):
    workspace = Workspace(yaml_plant)
    assert [p.name for p in workspace.pid_files()] == ["P-01.dexpi.yaml"]
    report = validate_workspace(workspace)
    assert "pid/P-01.dexpi.yaml" in report.compared["sheets"]
    assert not [f for f in report.findings if f.rule == "dexpi.load" and f.level == "error"]
    from chemeascode.domains.piping.render import render_file

    svg = render_file(yaml_plant / "pid" / "P-01.dexpi.yaml", yaml_plant / "p01.svg")
    assert svg.read_text(encoding="utf-8").lstrip().startswith("<")
    from chemeascode.domains.piping.fmt import FormatRefused, format_file
    from chemeascode.domains.piping.show import Sheet, ShowError

    with pytest.raises(FormatRefused, match="XML-only"):
        format_file(yaml_plant / "pid" / "P-01.dexpi.yaml")
    with pytest.raises(ShowError, match="XML-only"):
        Sheet.load(yaml_plant / "pid" / "P-01.dexpi.yaml")


def test_the_viewer_draws_a_yaml_sheet(yaml_plant: Path):
    from fastapi.testclient import TestClient

    from chemeascode.interfaces.api.serve import create_app

    client = TestClient(create_app(yaml_plant, None, allowed_hosts=["testserver"]))
    response = client.get("/api/pid.svg", params={"path": "pid/P-01.dexpi.yaml"})
    assert response.status_code == 200, response.text
    assert "<svg" in response.text


def test_cheme_pid_yaml_import_writes_xml(yaml_plant: Path):
    model = yaml_plant / "pid" / "P-01.dexpi.yaml"
    out = yaml_plant / "out.xml"
    result = runner.invoke(app, ["pid", "yaml", "import", str(model), "--out", str(out)])
    assert result.exit_code == 0, _plain(result.output)
    assert out.is_file()


def test_migrate_declares_yaml_sheets_in_the_manifest(yaml_plant: Path):
    migration = plan_migration(yaml_plant)
    manifest = next(c for c in migration.changes if c.name == "plant.pac.yaml")
    data = yaml.safe_load(manifest.after)
    assert data["documents"]["pid_p_01"] == "pid/P-01.dexpi.yaml"


# ---- the review of #477 ------------------------------------------------------------------------


BLOCK_MATERIALS = """
schema: cheme/materials/v1
components:
  - id: N2
    name: Nitrogen
    formula: N2
    cas: 7727-37-9
    molar_mass: 28.014
  - id: AR
    name: Argon
    formula: Ar
    cas: 7440-37-1
"""


def _derived(root: Path, name: str) -> dict:
    migration = plan_migration(root)
    assert not [f for f in migration.findings if f.level == "error"], [
        f.format() for f in migration.findings if f.level == "error"
    ]
    change = next(c for c in migration.changes if c.name == name)
    return yaml.safe_load(change.after)


def test_block_style_entries_are_read_from_their_nodes(mini: Path):
    """An entry in block style (``- id: X`` with its keys below) is no YAML on its own."""
    write(mini, "process/materials.yaml", BLOCK_MATERIALS)
    write(
        mini,
        "control/instrument-list.yaml",
        """
        schema: cheme/instruments/v1
        instruments:
          - tag: FI-1001
            service: Air flow
            sheet: P-01
        """,
    )
    components = _derived(mini, "pac/components.yaml")["components"]
    assert [c["id"] for c in components] == ["nitrogen", "argon"]
    assert components[0]["CASRegistryNumber"] == "7727-37-9"
    instruments = _derived(mini, "control/instrument-list.yaml")["instruments"]
    assert instruments == [
        {"id": "in_fi_1001", "tag": "FI-1001", "service": "Air flow", "sheet": "P-01"}
    ]


def test_empty_lists_and_specs_are_written_as_such(mini: Path):
    write(mini, "process/materials.yaml", BLOCK_MATERIALS)
    write(mini, "control/instrument-list.yaml", "schema: cheme/instruments/v1\ninstruments: []\n")
    write(mini, "piping/line-list.yaml", "schema: cheme/lines/v1\nlines: []\n")
    write(
        mini,
        "process/simulation.yaml",
        "schema: cheme/simulation/v1\nkind: simulation\nsimulator: dwsim\nspecs: {}\n",
    )
    assert _derived(mini, "control/instrument-list.yaml")["instruments"] == []
    assert _derived(mini, "piping/line-list.yaml")["lines"] == []
    assert _derived(mini, "pac/simulation-basis.yaml")["specs"] == {}


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("density_kg_per_m3", ("density", "kg/m3")),
        ("lhv_MJ_per_kg", ("lhv", "MJ/kg")),
        ("current_density_A_per_m2", ("current_density", "A/m2")),
        ("bromide_mg_per_kg", ("bromide", "mg/kg")),
        ("operating_hours", ("operating_time", "h")),
        ("supply_degc", ("supply_temperature", "Cel")),
        ("design_pressure_barg", ("design_pressure", "bar{g}")),
        ("cost_eur_per_m3", None),  # a unit that is not certain is not written
        ("phase_a", None),
    ],
)
def test_a_key_gives_its_whole_unit_or_none(key, expected):
    assert unit_suffix(key) == expected


def test_a_compound_unit_is_never_cut_short_in_the_design_basis(mini: Path):
    write(
        mini,
        "process/design-basis.yaml",
        "capacity:\n  density_kg_per_m3: 1.2\n  cost_eur_per_m3: 4\n",
    )
    migration = plan_migration(mini)
    after = next(c for c in migration.changes if c.name == "process/design-basis.yaml").after
    assert "density: {value: 1.2, unit: kg/m3}" in after
    assert "cost_eur_per_m3: 4" in after
    assert ("cheme.migrate-unconverted", "capacity/cost_eur_per_m3") in {
        (f.rule, f.key) for f in migration.findings
    }


def test_an_interaction_parameter_left_out_shifts_no_other(mini: Path):
    write(mini, "process/materials.yaml", BLOCK_MATERIALS)
    write(
        mini,
        "process/simulation.yaml",
        """
        schema: cheme/simulation/v1
        kind: simulation
        simulator: dwsim
        property_package: Peng-Robinson (PR)
        interaction_parameters:
          - components: [XX, N2]
            kij: 0.5
          - components: [AR, N2]
            kij: -0.0026
        """,
    )
    pairs = _derived(mini, "pac/simulation-basis.yaml")["property_method"]["interaction_parameters"]
    assert pairs == [{"components": ["argon", "nitrogen"], "kij": {"value": -0.0026, "unit": "1"}}]


def test_a_component_s_own_id_is_not_shadowed_by_another_s_formula(mini: Path):
    """Polyethylene's formula C2H4 must not take the id of ethylene, listed later as C2H4."""
    write(
        mini,
        "process/materials.yaml",
        """
        components:
          - {id: PE, name: Polyethylene, formula: C2H4}
          - {id: C2H4, name: Ethylene, formula: C2H4}
        """,
    )
    write(
        mini,
        "process/design-basis.yaml",
        "feeds:\n  - name: Gas\n    composition_mol_percent: {C2H4: 100}\n",
    )
    migration = plan_migration(mini)
    after = next(c for c in migration.changes if c.name == "process/design-basis.yaml").after
    assert "values: {ethylene: 100}" in after
    components = _derived(mini, "pac/components.yaml")["components"]
    assert [c["id"] for c in components] == ["polyethylene", "ethylene"]


def test_a_cas_number_two_components_share_is_reported_on_the_source(mini: Path):
    write(
        mini,
        "process/materials.yaml",
        """
        components:
          - {id: A, name: Alpha, cas: 50-00-0}
          - {id: B, name: Beta, cas: 50-00-0}
        """,
    )
    migration = plan_migration(mini)
    assert not [f for f in migration.findings if f.level == "error"]
    found = [f for f in migration.findings if f.key.endswith(":cas")]
    assert {(f.file, f.rule, f.line) for f in found} == {
        ("process/materials.yaml", "cheme.migrate-unconverted", 2),
        ("process/materials.yaml", "cheme.migrate-unconverted", 3),
    }
    components = _derived(mini, "pac/components.yaml")["components"]
    assert all("CASRegistryNumber" not in c for c in components)


def test_write_is_all_or_nothing(library: Path, monkeypatch):
    """One refused document, and not even the design basis is rewritten."""
    from chemeascode.integrations import plant_formats

    real = plant_formats.document_findings

    def refusing(text, name):
        found = list(real(text, name))
        if name == "piping/line-list.yaml":  # one document plant-formats refuses
            found += [f for f in real("lines: 1\n", name) if f.level == "error"][:1]
        return found

    monkeypatch.setattr(plant_formats, "document_findings", refusing)
    before = {p: p.read_bytes() for p in library.rglob("*") if p.is_file()}
    result = runner.invoke(app, ["migrate", str(library), "--to", "plant-formats", "--write"])
    assert result.exit_code == 1, _plain(result.output)
    assert "Nothing written" in _plain(result.output)
    after = {p: p.read_bytes() for p in library.rglob("*") if p.is_file()}
    assert after == before


def test_a_drawing_file_outside_the_repository_is_not_read(
    yaml_plant: Path, tmp_path: Path, symlink_support
):
    drawing = yaml_plant / "pid" / "P-01.drawing.dexpi.yaml"
    secret = tmp_path / "secret.yaml"
    secret.write_text("TOPSECRET_KEY_abc123: [1, 2]\n", encoding="utf-8")
    drawing.unlink()
    drawing.symlink_to(secret)
    report = validate_workspace(Workspace(yaml_plant))
    outside = [f for f in report.findings if f.rule == "cheme.sheet-outside-repo"]
    assert [f.file for f in outside] == ["pid/P-01.drawing.dexpi.yaml"]
    text = "\n".join(f.format() for f in report.findings)
    assert "TOPSECRET" not in text and str(tmp_path) not in text
    from chemeascode.domains.piping import dexpi_io

    with pytest.raises(ValueError, match="outside the repository"):
        dexpi_io.load_file(yaml_plant / "pid" / "P-01.dexpi.yaml", within=yaml_plant)


def test_render_rev_draws_a_yaml_sheet_from_that_revision(yaml_plant: Path, monkeypatch):
    from tests.conftest import git

    git(yaml_plant, "add", "-A")
    git(yaml_plant, "commit", "-q", "-m", "yaml sheet")
    (yaml_plant / "pid" / "P-01.drawing.dexpi.yaml").write_text("broken: [", encoding="utf-8")
    monkeypatch.chdir(yaml_plant)
    result = runner.invoke(app, ["render", "--rev", "HEAD", "pid/P-01.dexpi.yaml"])
    assert result.exit_code == 0, _plain(result.output)
    assert (yaml_plant / "build" / "P-01@HEAD.svg").is_file()  # P-01, not P-01.dexpi
    assert "<svg" in (yaml_plant / "build" / "P-01@HEAD.svg").read_text(encoding="utf-8")


def test_sheet_new_keeps_the_yaml_sheets_already_there(yaml_plant: Path, monkeypatch):
    monkeypatch.chdir(yaml_plant)
    result = runner.invoke(app, ["sheet", "new", "P-02"])
    assert result.exit_code == 0, _plain(result.output)
    sheets = yaml.safe_load((yaml_plant / "plant.yaml").read_text(encoding="utf-8"))["sheets"]
    assert [(s["id"], s["file"]) for s in sheets] == [
        ("P-01", "pid/P-01.dexpi.yaml"),
        ("P-02", "pid/P-02.xml"),
    ]


def test_a_sheet_in_both_notations_counts_once(plant: Path):
    from chemeascode.domains.piping.yaml_sheets import export_sheet

    export_sheet(plant / "pid" / "P-01.xml")
    assert [p.name for p in Workspace(plant).pid_files()] == ["P-01.xml"]


def test_cheme_diff_and_api_diff_refuse_a_yaml_sheet(yaml_plant: Path, monkeypatch):
    from tests.conftest import git

    git(yaml_plant, "add", "-A")
    git(yaml_plant, "commit", "-q", "-m", "yaml sheet")
    monkeypatch.chdir(yaml_plant)
    named = runner.invoke(app, ["diff", "--path", "pid/P-01.dexpi.yaml", "--list"])
    assert named.exit_code == 1 and "XML-only" in _plain(named.output)
    assert "No P&ID changed" not in _plain(named.output)
    every = runner.invoke(app, ["diff", "--list"])
    assert every.exit_code == 0, _plain(every.output)
    from fastapi.testclient import TestClient

    from chemeascode.interfaces.api.serve import create_app

    client = TestClient(create_app(yaml_plant, None, allowed_hosts=["testserver"]))
    response = client.get("/api/diff", params={"path": "pid/P-01.dexpi.yaml"})
    assert response.status_code == 422 and "XML-only" in response.text


def test_pid_yaml_export_and_import_overwrite_only_with_force(yaml_plant: Path):
    model = yaml_plant / "pid" / "P-01.dexpi.yaml"
    out = yaml_plant / "pid" / "P-01.xml"
    assert runner.invoke(app, ["pid", "yaml", "import", str(model)]).exit_code == 0
    again = runner.invoke(app, ["pid", "yaml", "import", str(model)])
    assert again.exit_code == 1 and "--force" in _plain(again.output)
    exported = runner.invoke(app, ["pid", "yaml", "export", str(out)])
    assert exported.exit_code == 1 and "--force" in _plain(exported.output)
    assert runner.invoke(app, ["pid", "yaml", "export", str(out), "--force"]).exit_code == 0


def test_the_derived_documents_record_every_source(library: Path):
    migration = plan_migration(library)
    texts = {c.name: c.after for c in migration.changes}
    assert "cheme-derived-from" not in texts["piping/line-list.yaml"]  # the source itself
    assert "# cheme-derived-from: process/materials.yaml" in texts["pac/simulation-basis.yaml"]


def test_a_comment_between_a_key_and_its_value_is_kept(mini: Path):
    write(
        mini, "process/design-basis.yaml", "capacity:\n  gox_t_per_d:   # owner figure\n    500\n"
    )
    after = next(
        c for c in plan_migration(mini).changes if c.name == "process/design-basis.yaml"
    ).after
    assert "  gox: {value: 500, unit: t/d}  # owner figure\n" in after


_OPENED: list[str] | None = None


def _record_opens(event: str, args: tuple) -> None:
    if _OPENED is not None and event == "open" and isinstance(args[0], (str, bytes, Path)):
        _OPENED.append(str(args[0]))


sys.addaudithook(_record_opens)


def test_no_reader_opens_a_drawing_file_outside_the_repository(
    yaml_plant: Path, tmp_path: Path, symlink_support
):
    """Every command that reads a YAML sheet, traced: nothing outside the plant is opened."""
    global _OPENED
    secret_dir = tmp_path / "outside"
    secret_dir.mkdir()
    secret = secret_dir / "P-01.drawing.dexpi.yaml"
    drawing = yaml_plant / "pid" / "P-01.drawing.dexpi.yaml"
    secret.write_bytes(drawing.read_bytes())
    drawing.unlink()
    drawing.symlink_to(secret)
    write(
        yaml_plant,
        "plant.pac.yaml",
        """
        schema: pac/plant/0.1
        name: Test plant
        documents:
          pid_p_01: pid/P-01.dexpi.yaml
        order: [pid_p_01]
        """,
    )
    _OPENED = []
    try:
        report = validate_workspace(Workspace(yaml_plant))
        runner.invoke(app, ["render", str(yaml_plant / "pid" / "P-01.dexpi.yaml")])
        old = Path.cwd()
        try:
            import os

            os.chdir(yaml_plant)
            runner.invoke(app, ["check"])
        finally:
            os.chdir(old)
        shared_format_findings(Workspace(yaml_plant))
        opened = list(_OPENED)
    finally:
        _OPENED = None
    outside = [p for p in opened if Path(p).resolve().is_relative_to(secret_dir.resolve())]
    assert outside == []
    assert any(f.rule == "cheme.sheet-outside-repo" for f in report.findings)


# ---- the second review of #477 -----------------------------------------------------------------


def test_a_column_s_end_spec_keeps_its_reflux_ratio_and_reports_the_rest(mini: Path):
    write(mini, "process/materials.yaml", BLOCK_MATERIALS)
    write(
        mini,
        "process/simulation.yaml",
        """
        schema: cheme/simulation/v1
        kind: simulation
        simulator: dwsim
        specs:
          C1:
            stages: 20
            condenser_spec: {reflux_ratio: 0.5}   # D-008: at least 0.5
            reboiler_spec: {flow: {value: 352.0, unit: kg/h}, purity: 0.98}
        """,
    )
    migration = plan_migration(mini)
    text = next(c for c in migration.changes if c.name == "pac/simulation-basis.yaml").after
    spec = yaml.safe_load(text)["specs"]["C1"]
    assert spec["reflux_ratio"] == {"value": 0.5, "unit": "1"}
    assert spec["reboiler_spec"] == {"flow": {"value": 352.0, "unit": "kg/h"}}
    assert 'reflux_ratio: {value: 0.5, unit: "1"}  # D-008: at least 0.5' in text
    dropped = [f for f in migration.findings if f.key == "specs.C1.reboiler_spec.purity"]
    assert [(f.file, f.rule, f.line) for f in dropped] == [
        ("process/simulation.yaml", "cheme.migrate-dropped", 8)
    ]
    assert dropped[0].hint


def test_a_tag_of_a_line_and_an_item_alike_refuses_the_migration(mini: Path):
    """plant-formats' check across documents, on the plant as the migration would leave it."""
    write(
        mini,
        "equipment/equipment-list.yaml",
        "equipment:\n  - {tag: A-201, type: Tank, service: Absorber}\n",
    )
    write(
        mini,
        "piping/line-list.yaml",
        "lines:\n  - {number: B-1, from: BL, to: A-201}\n  - {number: A-201, from: BL, to: A-201}\n",
    )
    migration = plan_migration(mini)
    refused = [f for f in migration.findings if f.level == "error"]
    assert [(f.file, f.rule, f.line) for f in refused] == [
        ("piping/line-list.yaml", "cheme.migrate-unconverted", 3)
    ]
    assert "rename one" in refused[0].hint and str(mini) not in refused[0].message
    # the line of a list rewritten in place is the source's, never one of the unwritten text
    assert not re.search(r"list\.yaml:\d", refused[0].message)
    result = runner.invoke(app, ["migrate", str(mini), "--to", "plant-formats", "--write"])
    assert result.exit_code == 1 and not (mini / "plant.pac.yaml").exists()


def test_component_ids_are_case_sensitive_and_an_alias_of_two_names_none(mini: Path):
    write(
        mini,
        "process/materials.yaml",
        """
        components:
          - {id: B1, name: 1-Butene, formula: C4H8}
          - {id: IB, name: Isobutene, formula: C4H8}
          - {id: CO, name: Carbon monoxide, formula: CO}
          - {id: Co, name: Cobalt, formula: Co}
        """,
    )
    write(
        mini,
        "process/design-basis.yaml",
        """
        feeds:
          - name: C4 cut
            composition_mol_percent: {C4H8: 40, CO: 60}
          - name: Catalyst
            composition_mass_percent: {Co: 100}
        """,
    )
    migration = plan_migration(mini)
    after = next(c for c in migration.changes if c.name == "process/design-basis.yaml").after
    assert "values: {cobalt: 100}" in after
    assert "composition_mol_percent: {C4H8: 40, CO: 60}" in after
    assert any("more than one component" in f.message for f in migration.findings)
    components = _derived(mini, "pac/components.yaml")["components"]
    assert [c["id"] for c in components] == ["b1", "isobutene", "carbon_monoxide", "cobalt"]


@pytest.mark.skipif(
    os.name == "nt", reason="POSIX permissions: Windows writes into a read-only folder"
)
def test_a_failed_write_writes_nothing(library: Path):
    (library / "pac").mkdir()
    (library / "pac").chmod(0o500)  # read-only: the derived documents cannot be written
    before = (library / "process/design-basis.yaml").read_bytes()
    try:
        result = runner.invoke(app, ["migrate", str(library), "--to", "plant-formats", "--write"])
    finally:
        (library / "pac").chmod(0o700)
    output = _plain(result.output)
    assert result.exit_code == 1 and "Traceback" not in output
    assert "cheme.migrate-invalid" in output and "nothing of the migration was written" in output
    assert (library / "process/design-basis.yaml").read_bytes() == before
    assert not (library / "plant.pac.yaml").exists()
    assert not list((library / "pac").iterdir())


def test_the_inserted_provenance_comment_holds_no_marker(library: Path):
    after = next(
        c for c in plan_migration(library).changes if c.name == "process/design-basis.yaml"
    ).after
    inserted = next(line for line in after.splitlines() if line.startswith("provenance:"))
    assert "ASSUMED" not in inserted


def test_write_says_which_recorded_fingerprints_went_stale(library: Path, monkeypatch):
    """One validate after writing; only fingerprints of what the migration wrote are named."""
    from chemeascode.foundation.findings import Finding
    from chemeascode.project import validate

    ours = Finding(
        "safety/hazop/H-01.yaml",
        "warning",
        "cheme.hazop-input-changed",
        "analysed input process/design-basis.yaml: changed",
        ids=["process/design-basis.yaml"],
    )
    other = Finding(
        "safety/hazop/H-02.yaml", "warning", "cheme.hazop-input-changed", "x", ids=["pid/P-01.xml"]
    )
    report = validate.Report()
    report.findings = [ours, other]
    calls = []
    monkeypatch.setattr(validate, "validate_workspace", lambda *a, **k: calls.append(1) or report)
    result = runner.invoke(app, ["migrate", str(library), "--to", "plant-formats", "--write"])
    output = _plain(result.output)
    assert result.exit_code == 0, output
    assert len(calls) == 1
    assert "1 recorded fingerprint(s) went stale" in output
    assert "H-01.yaml" in output and "H-02.yaml" not in output


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("pressure_kPa_a", ("pressure", "kPa{a}")),
        ("supply_K", ("supply_temperature", "K")),
        ("production_t_per_a", ("production", "t/a")),
        ("capacity_kt_per_a", ("capacity", "kt/a")),
        ("bus_V", ("bus_voltage", "V")),
        ("atmospheric_pressure_kPa", None),  # gauge or absolute: not said, not guessed
    ],
)
def test_more_unit_tails_are_read(key, expected):
    assert unit_suffix(key) == expected


def test_anchors_in_the_design_basis_are_said_to_be_unsupported(mini: Path):
    write(
        mini,
        "process/design-basis.yaml",
        "capacity:\n  base_t_per_h: &cap 10\n  design_t_per_h: *cap\n",
    )
    migration = plan_migration(mini)
    assert not [c for c in migration.changes if c.name == "process/design-basis.yaml"]
    assert any("anchors" in f.message and f.level == "warning" for f in migration.findings)


def test_derived_documents_do_not_repeat_decision_findings(tmp_path: Path):
    from chemeascode.project.decisions import decision_findings

    root = tmp_path / "p"
    write(root, "plant.yaml", "name: P\n")
    write(root, "DESIGN.md", "## D-001 Basis (2026-01-01)\n")
    write(root, "process/simulation.yaml", "notes: see D-099\n")
    write(
        root,
        "pac/simulation-basis.yaml",
        "# cheme-derived-from: process/simulation.yaml sha256:00\nnote: see D-099\n",
    )
    found = decision_findings(Workspace(root))
    assert [f.file for f in found] == ["process/simulation.yaml"]


def test_a_component_id_yaml_reads_as_a_boolean_is_not_written_bare(mini: Path):
    """NO, nitric oxide: ``id: no`` reads as false."""
    write(mini, "process/materials.yaml", 'components:\n  - {id: "NO", formula: "NO"}\n')
    components = _derived(mini, "pac/components.yaml")["components"]
    assert components[0]["id"] == "c_no"


# ---- the third review of #477 ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("U_W_per_m2_K", ("U", "W/(m2.K)")),
        ("cp_kJ_per_kg_K", ("cp", "kJ/(kg.K)")),
        ("T_K", ("T", "K")),
        ("x_m2_K", None),  # a unit before the K that it does not read: no temperature
        ("x_EUR_per_m2_K", None),
    ],
)
def test_a_compound_unit_ending_in_kelvin_is_no_temperature(key, expected):
    assert unit_suffix(key) == expected


def test_write_keeps_modes_and_writes_through_a_symlink(library: Path, symlink_support):
    import stat

    basis = library / "process/design-basis.yaml"
    real = library / "basis/design-basis.yaml"
    real.parent.mkdir()
    basis.rename(real)
    basis.symlink_to("../basis/design-basis.yaml")
    real.chmod(0o640)
    umask = os.umask(0o022)
    try:
        result = runner.invoke(app, ["migrate", str(library), "--to", "plant-formats", "--write"])
    finally:
        os.umask(umask)
    assert result.exit_code == 0, _plain(result.output)
    assert basis.is_symlink() and "provenance: specified" in real.read_text(encoding="utf-8")
    if os.name != "nt":  # Windows keeps only a read-only bit
        assert stat.S_IMODE(real.stat().st_mode) == 0o640
        assert stat.S_IMODE((library / "plant.pac.yaml").stat().st_mode) == 0o644


SPEC_COMMENTS = """
schema: cheme/simulation/v1
kind: simulation
simulator: dwsim
specs:
  # ---- the reaction section (D-004)
  R501: {efficiency: 0.8}   # R501's own note
  R601: {}   # an empty step's note
  # the column above C203
  C203:   # C203 on its line
    # above the reflux
    reflux_ratio: 1.0   # D-008: L/D 1
    heavy_key: 0.001   # a field not carried
    condenser_spec: {reflux_ratio: 0.5}   # D-008: at least 0.5
    split:
      top: 0.4   # the top share
      bot: 0.6
  T310:   # T310's own note
    stages: 12
"""


def test_every_spec_comment_lands_once_on_its_own_step(mini: Path):
    write(mini, "process/materials.yaml", BLOCK_MATERIALS)
    write(mini, "process/simulation.yaml", SPEC_COMMENTS)
    text = next(
        c for c in plan_migration(mini).changes if c.name == "pac/simulation-basis.yaml"
    ).after
    specs = text[text.index("\nspecs:") :]
    source = SPEC_COMMENTS[SPEC_COMMENTS.index("\nspecs:") :]
    for comment in re.findall(r"#\s*([^\n]*\S)", source):
        assert specs.count(comment) == 1, comment
    lines = specs.splitlines()

    def step_of(comment: str) -> str:
        at = next(i for i, line in enumerate(lines) if comment in line)
        return next(
            line.split(":")[0].strip()
            for line in reversed(lines[: at + 1])
            if re.match(r"  [A-Z]\w*:", line)
        )

    assert step_of("R501's own note") == "R501"
    assert step_of("an empty step's note") == "R601"
    assert step_of("D-008: L/D 1") == "C203" and step_of("the top share") == "C203"
    assert step_of("T310's own note") == "T310"


def test_a_symlink_in_the_repository_does_not_break_the_dry_run(library: Path, symlink_support):
    basis = library / "process/design-basis.yaml"
    real = library / "basis/design-basis.yaml"
    real.parent.mkdir()
    basis.rename(real)
    basis.symlink_to("../basis/design-basis.yaml")
    migration = plan_migration(library)
    assert not [f for f in migration.findings if f.level == "error"]


def test_an_error_the_plant_already_has_refuses_nothing(yaml_plant: Path):
    """A broken P&ID is the plant's, not the migration's: unrelated documents still migrate."""
    path = yaml_plant / "pid" / "P-01.dexpi.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "\n  broken: [", encoding="utf-8")
    write(yaml_plant, "process/materials.yaml", BLOCK_MATERIALS)
    migration = plan_migration(yaml_plant)
    assert not [
        f
        for f in migration.findings
        if f.rule == "cheme.migrate-unconverted" and f.level == "error"
    ]


def test_an_ambiguous_recoveries_key_says_so(mini: Path):
    write(
        mini,
        "process/materials.yaml",
        "components:\n  - {id: B1, name: 1-Butene, formula: C4H8}\n  - {id: IB, name: Isobutene, formula: C4H8}\n",
    )
    write(
        mini,
        "process/simulation.yaml",
        "schema: cheme/simulation/v1\nkind: simulation\nspecs:\n  X1: {unit: component_separator, recovery_outlet: top, recoveries: {C4H8: 0.9, B1: 0.5}}\n",
    )
    migration = plan_migration(mini)
    said = [f for f in migration.findings if f.key == "specs.X1.recoveries.C4H8"]
    assert said and "more than one component" in said[0].message
    spec = yaml.safe_load(
        next(c for c in migration.changes if c.name == "pac/simulation-basis.yaml").after
    )["specs"]["X1"]
    assert list(spec["recoveries"]) == ["b1"]


def test_a_step_whose_only_field_is_not_carried_is_still_a_step(mini: Path):
    write(mini, "process/materials.yaml", BLOCK_MATERIALS)
    write(
        mini,
        "process/simulation.yaml",
        "schema: cheme/simulation/v1\nkind: simulation\nspecs:\n  V201:\n    outlets: {vap: vapor}   # adiabatic\n",
    )
    text = next(
        c for c in plan_migration(mini).changes if c.name == "pac/simulation-basis.yaml"
    ).after
    assert yaml.safe_load(text)["specs"]["V201"] == {}
    assert "# outlets (not carried): adiabatic" in text


# ---- converting a sheet's notation changes no key, id or result (#484) -----------------------


@pytest.mark.parametrize(
    "name", ["pid/P-01.xml", "pid/P-01.dexpi.yaml", "P-01.xml", "P-01.dexpi.yaml", "pid\\P-01.xml"]
)
def test_a_sheet_has_one_stem_in_both_notations(name: str):
    from chemeascode.domains.piping.dexpi_io import sheet_stem
    from chemeascode.domains.spatial.model_rules import _junction_label
    from chemeascode.domains.spatial.routing import _stem

    assert sheet_stem(name) == _stem(name) == "P-01"
    assert _junction_label(f"{name}:Tee_1") == "Tee_1 on P-01"


def test_an_unlisted_yaml_sheet_is_named_after_its_stem(yaml_plant: Path):
    from chemeascode.domains.piping.sheet_query import sheet_id_of

    workspace = Workspace(yaml_plant)
    assert sheet_id_of(workspace, "pid/P-01.dexpi.yaml") == "P-01"


def _replace_plant(plant: Path) -> Path:
    from chemeascode.domains.piping.fmt import format_file

    format_file(plant / "pid" / "P-01.xml")
    text = (plant / "plant.yaml").read_text(encoding="utf-8")
    write(
        plant,
        "plant.yaml",
        text + "# e.g. - {id: P-01, file: pid/P-01.xml}\n"
        "sheets:\n  - {id: P-01, file: ./pid/P-01.xml, title: Test}\n",
    )
    write(
        plant,
        "checks/checks.yaml",
        "checks:\n"
        "  - {id: drawn, title: T, stage: basic, kind: command,"
        " command: grep -q Tank pid/P-01.xml}\n"
        "  - {id: any, title: T, stage: basic, kind: command, command: cat pid/*.xml}\n"
        "  - {id: regen, title: T, stage: basic, kind: command,"
        " command: cheme run scripts/draft_P-01.py --check}\n"
        "  - {id: pids-exist, title: T, stage: basic, kind: files, files: ['pid/*.xml']}\n"
        "accept:\n  - id: pid/P-01.xml#cheme.line-crossing:L1\n    reason: drawn so\n"
        "  - id: 'pid/P-0[1].xml#cheme.line-crossing:*'\n    reason: a pattern\n",
    )
    write(
        plant,
        "equipment/datasheets/T-1.yaml",
        "tag: T-1\nsource: pid/P-01.xml\nnote: not pid/P-01.xml.bak\n",
    )
    write(
        plant,
        "safety/hazop/H-01/study.yaml",
        "scope: Sheet P-01 (pid/P-01.xml) as drawn\n"
        "analysed:\n  - {path: pid/P-01.xml, revision: 'sha256:0', relation: analyses}\n",
    )
    write(plant, "scripts/draft_P-01.py", '"""Writes pid/P-01.xml."""\n')
    write(plant, "reviews/2026-01-01-review1.md", "---\nscope: [pid/P-01.xml]\n---\n")
    return plant


def test_replace_makes_the_yaml_the_sheet_and_rewrites_its_references(plant: Path, monkeypatch):
    root = _replace_plant(plant)
    monkeypatch.chdir(root)
    result = runner.invoke(app, ["pid", "yaml", "export", "--replace", "pid/P-01.xml"])
    output = _plain(result.output)
    assert result.exit_code == 0, output
    assert not (root / "pid" / "P-01.xml").exists()
    assert (root / "pid" / "P-01.dexpi.yaml").is_file() and (
        root / "pid" / "P-01.drawing.dexpi.yaml"
    ).is_file()
    plant_yaml = (root / "plant.yaml").read_text(encoding="utf-8")
    assert "file: ./pid/P-01.dexpi.yaml" in plant_yaml
    assert "# e.g. - {id: P-01, file: pid/P-01.xml}" in plant_yaml  # an example stays
    checks = (root / "checks/checks.yaml").read_text(encoding="utf-8")
    assert "pid/P-01.dexpi.yaml#cheme.line-crossing:L1" in checks
    assert "'pid/P-0[1].dexpi.yaml#cheme.line-crossing:*'" in checks
    # a gate's command reads the YAML sheet, to be checked; one reading a pattern is reported
    assert "command: grep -q Tank pid/P-01.dexpi.yaml" in checks
    assert "info cheme.pid-yaml-reference: gate drawn: its command now reads" in output
    assert "warning cheme.pid-yaml-reference: gate any: its command reads pid/*.xml" in output
    assert "gate regen: its command runs scripts/draft_P-01.py, which names pid/P-01.xml" in output
    assert "files: ['pid/*.xml']" in checks  # met by the YAML sheet
    from chemeascode.project.checks import run_checks

    gates = {g.id: g.status for g in run_checks(Workspace(root))}
    assert gates["pids-exist"] == "pass", gates
    if shutil.which("grep"):  # the gate's command is a POSIX tool (not in cmd.exe)
        assert gates["drawn"] == "pass", gates
    # a datasheet's source is a citation: it stays as cited, and is reported once
    sheet = (root / "equipment/datasheets/T-1.yaml").read_text(encoding="utf-8")
    assert "source: pid/P-01.xml" in sheet
    assert "equipment/datasheets: info cheme.pid-yaml-reference: 1 datasheet(s)" in output
    # history is left alone; a study's analysed input names the YAML with the XML's revision,
    # so validate asks for the reassessment that stamp then records; the script is reported
    assert "pid/P-01.xml" in (root / "reviews/2026-01-01-review1.md").read_text(encoding="utf-8")
    study = (root / "safety/hazop/H-01/study.yaml").read_text(encoding="utf-8")
    assert "{path: pid/P-01.dexpi.yaml, revision: 'sha256:0'" in study
    assert "Sheet P-01 (pid/P-01.xml) as drawn" in study  # the scope as written
    assert "safety/hazop/H-01/study.yaml:3: warning cheme.pid-yaml-reference" in output
    assert "cheme safety hazop stamp H-01 --write" in output
    assert "scripts/draft_P-01.py:1: info cheme.pid-yaml-reference" in output
    assert "reviews/" not in output


@pytest.mark.skipif(
    os.name == "nt", reason="POSIX permissions: Windows writes into a read-only folder"
)
def test_replace_writes_nothing_when_a_file_cannot_be_written(plant: Path, monkeypatch):
    root = _replace_plant(plant)
    monkeypatch.chdir(root)
    folder = root / "checks"  # the accepted ids are rewritten there
    folder.chmod(0o555)
    try:
        result = runner.invoke(app, ["pid", "yaml", "export", "--replace", "pid/P-01.xml"])
    finally:
        folder.chmod(0o755)
    assert result.exit_code == 1, _plain(result.output)
    assert (root / "pid" / "P-01.xml").is_file()
    assert not (root / "pid" / "P-01.dexpi.yaml").exists()
    assert "file: pid/P-01.xml" in (root / "plant.yaml").read_text(encoding="utf-8")


def test_replace_refuses_a_sheet_that_is_no_xml_sheet_of_the_plant(yaml_plant: Path, monkeypatch):
    monkeypatch.chdir(yaml_plant)
    result = runner.invoke(app, ["pid", "yaml", "export", "--replace", "pid/P-01.dexpi.yaml"])
    assert result.exit_code == 1
    assert "cheme.pid-yaml-refused" in _plain(result.output)


def test_replace_reports_an_accepted_pattern_matching_both_notations(plant: Path, monkeypatch):
    import shutil

    root = _replace_plant(plant)
    shutil.copy(root / "pid" / "P-01.xml", root / "pid" / "P-02.xml")
    plant_yaml = (root / "plant.yaml").read_text(encoding="utf-8")
    write(root, "plant.yaml", plant_yaml + "  - {id: P-02, file: pid/P-02.xml, title: Two}\n")
    write(
        root,
        "checks/checks.yaml",
        "accept:\n  - id: 'pid/P-0?.xml#cheme.line-crossing:*'\n    reason: both\n",
    )
    monkeypatch.chdir(root)
    result = runner.invoke(app, ["pid", "yaml", "export", "--replace", "pid/P-01.xml"])
    output = _plain(result.output)
    assert result.exit_code == 0, output
    assert (
        "checks/checks.yaml:2: warning cheme.pid-yaml-reference" in output
        and "pid/P-02.xml" in output
    )
    assert "pid/P-0?.xml#" in (root / "checks/checks.yaml").read_text(encoding="utf-8")


def test_replace_refuses_all_when_an_entry_cannot_be_rewritten(plant: Path, monkeypatch):
    root = _replace_plant(plant)
    text = (root / "plant.yaml").read_text(encoding="utf-8")
    write(root, "plant.yaml", text.replace("file: ./pid/P-01.xml", "file: pid//P-01.xml"))
    monkeypatch.chdir(root)
    result = runner.invoke(app, ["pid", "yaml", "export", "--replace", "pid/P-01.xml"])
    output = _plain(result.output)
    assert result.exit_code == 1, output
    assert "plant.yaml: error cheme.pid-yaml-refused" in output and "file: pid//P-01.xml" in output
    assert (root / "pid" / "P-01.xml").is_file()
    assert not (root / "pid" / "P-01.dexpi.yaml").exists()


def test_replace_keeps_an_accepted_pattern_that_also_matches_other_xml_files(
    plant: Path, monkeypatch
):
    """A finding can be on any file: ``*.xml#...`` matches process/PFD.xml too (#484)."""
    root = _replace_plant(plant)
    write(root, "process/PFD.xml", "<x/>\n")
    write(root, "checks/checks.yaml", "accept:\n  - id: '*.xml#cheme.label-*'\n    reason: all\n")
    monkeypatch.chdir(root)
    result = runner.invoke(app, ["pid", "yaml", "export", "--replace", "pid/P-01.xml"])
    output = _plain(result.output)
    assert result.exit_code == 0, output
    assert "process/PFD.xml" in output and "warning cheme.pid-yaml-reference" in output
    assert "'*.xml#cheme.label-*'" in (root / "checks/checks.yaml").read_text(encoding="utf-8")


def test_replace_reports_a_sheet_that_does_not_load_and_takes_a_sheet_named_twice(
    plant: Path, monkeypatch
):
    root = _replace_plant(plant)
    write(root, "pid/P-09.xml", "<PlantModel><unclosed>\n")
    monkeypatch.chdir(root)
    result = runner.invoke(app, ["pid", "yaml", "export", "--replace", "pid/P-09.xml"])
    output = _plain(result.output)
    assert result.exit_code == 1 and "Traceback" not in output
    assert "pid/P-09.xml" in output and "cheme.pid-yaml-refused" in output
    result = runner.invoke(
        app, ["pid", "yaml", "export", "--replace", "pid/P-01.xml", "./pid/P-01.xml"]
    )
    assert result.exit_code == 0, _plain(result.output)
    assert _plain(result.output).count("pid/P-01.xml: removed") == 1


def test_a_failed_removal_restores_the_files_with_their_mode(tmp_path: Path):
    from chemeascode.project.pac_migration.common import Migration, WriteFailed

    kept = write(tmp_path, "pid/P-01.xml", "<x/>\n")
    kept.chmod(0o640)
    plan = Migration(tmp_path, command="cheme pid yaml export --replace")
    plan.removals = [kept, tmp_path / "pid" / "gone.xml"]
    with pytest.raises(WriteFailed) as failure:
        plan.write()
    assert kept.read_text(encoding="utf-8") == "<x/>\n"
    if os.name != "nt":  # Windows keeps only a read-only bit
        assert (kept.stat().st_mode & 0o777) == 0o640
    assert failure.value.finding.file == "pid/gone.xml"
    assert "cheme pid yaml export --replace" in failure.value.finding.hint


def test_validate_reports_a_sheet_listed_in_both_notations(yaml_plant: Path):
    import shutil

    from tests.conftest import REFERENCE

    shutil.copy(REFERENCE, yaml_plant / "pid" / "P-01.xml")
    text = (yaml_plant / "plant.yaml").read_text(encoding="utf-8")
    write(
        yaml_plant,
        "plant.yaml",
        text + "sheets:\n  - {id: P-01, file: pid/P-01.xml}\n"
        "  - {id: P-01Y, file: pid/P-01.dexpi.yaml}\n",
    )
    report = validate_workspace(Workspace(yaml_plant))
    (twice,) = [f for f in report.findings if f.rule == "cheme.sheet-notation-twice"]
    assert twice.level == "error" and twice.line and twice.ids == ["P-01Y"]


def test_render_rev_and_diff_follow_a_sheet_across_its_conversion(plant: Path, monkeypatch):
    from tests.conftest import git

    root = _replace_plant(plant)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "xml")
    monkeypatch.chdir(root)
    assert runner.invoke(app, ["pid", "yaml", "export", "--replace", "pid/P-01.xml"]).exit_code == 0
    result = runner.invoke(app, ["render", "pid/P-01.dexpi.yaml", "--rev", "HEAD"])
    assert result.exit_code == 0, _plain(result.output)
    assert (root / "build" / "P-01@HEAD.svg").is_file()
    result = runner.invoke(app, ["diff", "HEAD", "--list"])
    output = _plain(result.output)
    assert "pid/P-01.xml: now pid/P-01.dexpi.yaml; not compared" in output
    assert "removed" not in output


# ---- what the shared notation of the design basis has no place for (2026-12-10-design-r6) -----

DESIGN_BASIS_R6 = """
# The pilot skid's duty.
capacity:
  pilot_skid:
    product:
      component: CO
      purity: {value: 0.99, unit: mol/mol, basis: dry, provenance: assumed, source: "D-008: >= 0.99 mol CO dry"}  # the PSA's
      pressure: {value: 5.0, unit: "bar{a}", provenance: assumed}
    co2_feed_per_area: {value: 10, unit: sccm/cm2, provenance: given, source: "the bench ratio, 50 sccm on 5 cm2"}
    flow: {product: {value: 0.1, unit: kg/h, basis: wet, provenance: assumed}}
"""


def _design_basis_read(root: Path) -> dict:
    from chemeascode.schemas import LIST_SCHEMAS

    data = yaml.safe_load((root / "process/design-basis.yaml").read_text(encoding="utf-8"))
    return LIST_SCHEMAS["design_basis"].model_validate(data).model_dump()


def _migrated_design_basis(root: Path):
    migration = plan_migration(root)
    change = next(c for c in migration.changes if c.name == "process/design-basis.yaml")
    change.path.write_text(change.after, encoding="utf-8")
    return change.after, migration.findings


def test_a_quantity_s_basis_is_its_scope_and_cheme_reads_it_back(mini: Path):
    """A purity's basis (no field of a shared quantity, which takes no x-cheme) is written as
    its scope for a reader of the shared document, and under the enclosing mapping's x-cheme
    for cheme-as-code, whose reader gives the quantity its basis again: nothing is lost, and the
    value is unchanged."""
    from plant_formats.validate import raw_quantity_findings
    from plant_formats.yamlio import load_with_lines

    write(mini, "process/design-basis.yaml", DESIGN_BASIS_R6)
    before = _design_basis_read(mini)
    after, _ = _migrated_design_basis(mini)
    assert (
        'purity: {value: 0.99, unit: mol/mol, scope: dry basis, provenance: assumed, source: "D-008: >= 0.99 mol CO dry"}  # the PSA\'s\n'
        "      x-cheme: {purity: {basis: dry}}\n"
        '      pressure: {value: 5.0, unit: "bar{a}", provenance: assumed}\n'
    ) in after
    # in a flow mapping too, before its closing brace
    assert (
        "flow: {product: {value: 0.1, unit: kg/h, scope: wet basis, provenance: assumed}, "
        "x-cheme: {product: {basis: wet}}}"
    ) in after
    read = _design_basis_read(mini)
    purity = read["capacity"]["pilot_skid"]["product"]["purity"]
    assert purity["basis"] == "dry" and purity["value"] == 0.99 and purity["scope"] == "dry basis"
    assert read["capacity"]["pilot_skid"]["flow"]["product"]["basis"] == "wet"
    assert "x-cheme" not in read["capacity"]["pilot_skid"]["product"]
    # the core read is the one before, with the scope the shared reader gets (and the file's
    # default provenance)
    for where in (read, before):
        where["capacity"]["pilot_skid"]["product"]["purity"].pop("scope", None)
        where["capacity"]["pilot_skid"]["flow"]["product"].pop("scope", None)
    assert read["capacity"] == before["capacity"]
    # a reader of the shared document reads the purity, with its scope
    data, lines = load_with_lines(after)
    found = {f.rule for f in raw_quantity_findings(data, lines, "process/design-basis.yaml")}
    assert "pac.field-unknown" not in found
    # a second run has nothing to do
    migration = plan_migration(mini)
    assert not [c for c in migration.changes if c.name == "process/design-basis.yaml"]


def test_a_standard_volume_flow_is_left_as_given_with_a_warning(mini: Path):
    """sccm is no UCUM unit, and its reference state has no place in the shared notation: the
    value stays as given (cheme reads it as written), and the migration says a shared reader
    cannot read it."""
    write(mini, "process/design-basis.yaml", DESIGN_BASIS_R6)
    after, findings = _migrated_design_basis(mini)
    assert (
        'co2_feed_per_area: {value: 10, unit: sccm/cm2, provenance: given, source: "the bench ratio, 50 sccm on 5 cm2"}'
        in after
    )
    (warning,) = [f for f in findings if f.key == "capacity/pilot_skid/co2_feed_per_area"]
    assert warning.rule == "cheme.migrate-unconverted" and warning.level == "warning"
    assert "reference state" in warning.message and "sccm" in warning.message
    feed = _design_basis_read(mini)["capacity"]["pilot_skid"]["co2_feed_per_area"]
    assert feed == {
        "value": 10,
        "unit": "sccm/cm2",
        "provenance": "given",
        "source": "the bench ratio, 50 sccm on 5 cm2",
    }


@pytest.mark.parametrize(
    "purity, why",
    [
        ("{value: 0.99, unit: mol/mol, basis: dry, scope: product}", "scope already"),
        ("{value: 0.99, unit: mol/mol, basis: 1}", "no text"),
    ],
)
def test_a_basis_the_migration_cannot_move_is_left_with_a_warning(mini: Path, purity, why):
    write(mini, "process/design-basis.yaml", f"capacity:\n  product:\n    purity: {purity}\n")
    migration = plan_migration(mini)
    assert not [c for c in migration.changes if c.name == "process/design-basis.yaml"]
    (warning,) = [f for f in migration.findings if f.key == "capacity/product/purity"]
    assert warning.rule == "cheme.migrate-unconverted" and why in warning.message


def test_an_x_cheme_value_never_overrides_what_the_mapping_says():
    from chemeascode.domains.requirements.schemas import with_tool_values

    assert with_tool_values(
        {"purity": {"value": 0.99, "basis": "wet"}, "x-cheme": {"purity": {"basis": "dry"}}}
    ) == {"purity": {"value": 0.99, "basis": "wet"}, "x-cheme": {"purity": {"basis": "dry"}}}
    assert with_tool_values(
        {"a": [{"q": {"value": 1}, "x-cheme": {"q": {"basis": "dry"}, "gone": 1}}]}
    ) == {"a": [{"q": {"value": 1, "basis": "dry"}, "x-cheme": {"gone": 1}}]}
