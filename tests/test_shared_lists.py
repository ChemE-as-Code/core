"""The shared lists are the source cheme-as-code reads (ADR 0094): the mapping both ways, the
one reader (``plant_lists.read_lists``), the migration that writes them in place, and the
commands that meet a list in the shared format."""

# The fixtures copy one-line list entries as the process library writes them.
# ruff: noqa: E501

import json
import textwrap
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from chemeascode.foundation.plant_lists import (
    UNREAD_RULE,
    VALUE_RULE,
    is_shared,
    read_lists,
    shared_format,
)
from chemeascode.foundation.workspace import Workspace
from chemeascode.interfaces.cli import app
from chemeascode.project.pac_migration.lists import migrate_lists
from chemeascode.project.pac_migration.plan import plan_migration

runner = CliRunner()

EQUIPMENT = """
# Equipment list.
schema: cheme/equipment/v1
equipment:
  # ---- the vessels
  - tag: V-101
    type: PressureVessel
    service: Flash drum   # the main separator
    sheet: P-01
    design_pressure_barg: 10.50
    design_temperature_degc: 120
    material: SS316L
    notes: "Two phases. ASSUMED."
    dimensions:
      diameter: 1.2       # inside, ASSUMED
      height: 3.5
      weight: 2.1
      lift_weight: 1.0
      head: ellipsoidal_2_1
      support: skirt
      orientation: vertical
      source: D-012
      assumed: true
      fingerprint: abc123
      variant: cryogenic
  - {tag: C-201, type: ProcessColumn, service: HP column, sheet: P-02, design_pressure_barg: 7, design_temperature_degc: -196,
     dimensions: {diameter: 4, height: 30, support: none}}
  - {tag: P-101, type: CentrifugalPump, dimensions: {length: 1, width: 0.5, height: 0.6, support: base_plate}}
"""

LINES = """
schema: cheme/lines/v1
lines:
  - {number: P-1001, from: BL, to: V-101, nominal_diameter: DN80, pressure_class: PN16, fluid: Feed, insulation: H, sheet: P-01, notes: From the tank farm., from_area: tank farm}
  - number: P-1002
    from: V-101
    to: P-101
    nominal_diameter: DN100
    segments:
      - {number: S2, nominal_diameter: DN25, notes: drain}
  - {number: VNT-1003, from: PSV-101, to: ATM}
  - {number: CW-1004, from: cooling water header, to: S-9}
"""

INSTRUMENTS = """
instruments:
  - {tag: PIC-1101, service: Drum pressure, sheet: P-01, notes: Override.}
  - {tag: LT-1102}
"""

ITEMS = """
piping_items:
  - {tag: PSV-101, type: SpringLoadedGlobeSafetyValve, line: VNT-1003, sheet: P-01, set_pressure_barg: 10.5, relief_case: blocked outlet}
"""


def write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")
    return path


@pytest.fixture
def lists(tmp_path: Path) -> Path:
    root = tmp_path / "plant"
    write(root, "plant.yaml", "name: Lists plant\n")
    write(root, "equipment/equipment-list.yaml", EQUIPMENT)
    write(root, "piping/line-list.yaml", LINES)
    write(root, "control/instrument-list.yaml", INSTRUMENTS)
    write(root, "piping/special-items.yaml", ITEMS)
    return root


def _dumps(root: Path) -> dict:
    """The lists as the tools get them; ``schema`` is the file's header, not a value."""
    return {
        kind: model.model_dump(by_alias=True, exclude={"schema_"})
        for kind, model in Workspace(root).parsed_lists().items()
    }


def _migrate(root: Path) -> list:
    changes, findings, _ = migrate_lists(root)
    for change in changes:
        if change.after is None:
            change.path.unlink()
        else:
            change.path.write_text(change.after, encoding="utf-8")
    return findings


# ---- the mapping, both ways -------------------------------------------------------------------


def test_every_value_reads_back_exactly(lists: Path):
    before = _dumps(lists)
    assert not _migrate(lists)
    for name in (
        "equipment/equipment-list.yaml",
        "piping/line-list.yaml",
        "control/instrument-list.yaml",
        "piping/special-items.yaml",
    ):
        assert shared_format((lists / name).read_text()) is not None, name
    assert _dumps(lists) == before
    reads = Workspace(lists).read_lists(("equipment", "lines", "instruments", "piping_items"))
    assert all(read.shared and not read.findings for read in reads.values())


def test_the_shared_fields_are_the_shared_names(lists: Path):
    _migrate(lists)
    equipment = yaml.safe_load((lists / "equipment/equipment-list.yaml").read_text())
    v101, c201, p101 = equipment["equipment"]
    assert v101["id"] == "eq_v101" and v101["TagName"] == "V-101"
    assert v101["UpperLimitDesignPressure"] == {"value": 10.5, "unit": "bar{g}"}
    assert v101["dimensions"]["outside diameter"] == {"value": 1.2, "unit": "m"}
    assert v101["dimensions"]["dry weight"] == {"value": 2.1, "unit": "t"}
    assert v101["dimensions"]["provenance"] == "assumed"
    assert v101["x-cheme"] == {"dimensions": {"fingerprint": "abc123", "variant": "cryogenic"}}
    assert c201["LowerLimitDesignTemperature"] == {"value": -196, "unit": "Cel"}
    assert c201["x-cheme"] == {"dimensions": {"support": "none"}}
    assert p101["dimensions"]["support type"] == "baseplate"
    lines = yaml.safe_load((lists / "piping/line-list.yaml").read_text())["lines"]
    assert lines[0]["from"] == "battery_limit" and lines[0]["to"] == "eq_v101"
    assert lines[0]["x-cheme"] == {"from_area": "tank farm"}
    assert lines[1]["segments"] == [
        {"SegmentNumber": "S2", "NominalDiameterRepresentation": "DN25", "note": "drain"}
    ]
    assert lines[2]["from"] == "sp_psv_101" and lines[2]["to"] == "atmosphere"
    assert lines[3]["from"] == {"boundary": "utility_header", "description": "cooling water header"}
    # S-9 is no listed item; and no fluid: reading back would take the FluidCode CW for it
    assert "to" not in lines[3] and lines[3]["x-cheme"] == {"to": "S-9", "fluid": None}
    items = yaml.safe_load((lists / "piping/special-items.yaml").read_text())
    (psv,) = items["special_items"]
    assert psv["line"] == "ln_vnt_1003" and psv["set pressure"] == {"value": 10.5, "unit": "bar{g}"}
    assert psv["x-cheme"] == {"relief_case": "blocked outlet"}


def test_the_comments_move_with_their_values(lists: Path):
    _migrate(lists)
    text = (lists / "equipment/equipment-list.yaml").read_text()
    assert text.startswith("# Equipment list.\nschema: pac/equipment-list/")
    assert "equipment:\n  # ---- the vessels\n  - id: eq_v101" in text
    assert "EquipmentDescription: Flash drum  # the main separator" in text
    assert "outside diameter: {value: 1.2, unit: m}  # inside, ASSUMED" in text
    assert "UpperLimitDesignPressure: {value: 10.50," in text  # the number as written


@pytest.mark.parametrize(
    ("quantity", "expected"),
    [
        ({"value": 11.51325, "unit": "bar{a}"}, 10.5),
        ({"value": 1050, "unit": "kPa{g}"}, 10.5),
        ({"value": 393.15, "unit": "K"}, 120.0),
    ],
)
def test_a_value_in_another_unit_is_converted(tmp_path: Path, quantity, expected):
    shared = f"""
    schema: pac/equipment-list/0.2
    provenance: assumed
    equipment:
      - id: eq_v1
        TagName: V-1
        type: PressureVessel
        UpperLimit{"DesignPressure" if quantity["unit"] != "K" else "DesignTemperature"}: {json.dumps(quantity)}
        dimensions:
          outside diameter: {{value: 1200, unit: mm}}
          dry weight: {{value: 2100, unit: kg}}
    """
    texts = {"equipment": ("equipment/equipment-list.yaml", textwrap.dedent(shared).lstrip())}
    read = read_lists(texts)["equipment"]
    assert not read.findings, [f.message for f in read.findings]
    (item,) = read.model.equipment
    value = item.design_pressure_barg if quantity["unit"] != "K" else item.design_temperature_degc
    assert value == pytest.approx(expected, abs=1e-3)
    assert item.dimensions.diameter == pytest.approx(1.2)
    assert item.dimensions.weight == pytest.approx(2.1)


def test_a_reference_is_read_through_the_resolver(tmp_path: Path):
    text = """
    schema: pac/equipment-list/0.2
    provenance: assumed
    equipment:
      - {id: eq_v1, TagName: V-1, UpperLimitDesignPressure: {ref: "design_basis#design.pressure"}}
    """
    texts = {"equipment": ("equipment/equipment-list.yaml", textwrap.dedent(text).lstrip())}
    unresolved = read_lists(texts)["equipment"]
    assert [f.rule for f in unresolved.findings] == [VALUE_RULE]
    assert unresolved.model.equipment[0].design_pressure_barg is None
    resolved = read_lists(texts, resolve=lambda ref: {"value": 4, "unit": "bar{g}"})
    assert resolved["equipment"].model.equipment[0].design_pressure_barg == 4


# ---- the one reader ---------------------------------------------------------------------------


def test_a_list_in_cheme_as_code_s_format_reads_as_before(lists: Path):
    reads = Workspace(lists).read_lists(("equipment", "lines", "instruments", "piping_items"))
    assert not any(read.shared for read in reads.values())
    bad = {
        "equipment": (
            "equipment/equipment-list.yaml",
            "equipment:\n  - {tag: V-1, type: Tank, bogus: 1}\n",
        )
    }
    (finding,) = read_lists(bad)["equipment"].findings
    assert finding.rule == "yaml.schema" and finding.line == 2


def test_a_shared_list_plant_formats_refuses_is_not_read(tmp_path: Path):
    texts = {
        "equipment": (
            "equipment/equipment-list.yaml",
            "schema: pac/equipment-list/0.2\nequipment:\n  - {TagName: V-1}\n",
        )
    }
    read = read_lists(texts)["equipment"]
    assert read.model is None and read.shared
    assert [(f.rule, f.level) for f in read.findings] == [(UNREAD_RULE, "info")]


def test_the_format_is_told_by_the_header():
    assert is_shared("lines", "# a list\nschema: pac/line-list/0.2\nlines: []\n")
    assert not is_shared("lines", "schema: cheme/lines/v1\nlines: []\n")
    assert not is_shared("equipment", "schema: pac/line-list/0.2\n")  # another kind's format


# ---- the migration ----------------------------------------------------------------------------


def test_the_migration_is_all_or_nothing_over_the_lists(lists: Path):
    write(lists, "control/instrument-list.yaml", "instruments:\n  - {tag: PI-1, bogus: 1}\n")
    before = {p: p.read_bytes() for p in lists.rglob("*") if p.is_file()}
    changes, findings, shared = migrate_lists(lists)
    assert changes == [] and shared == {}
    assert [(f.file, f.rule) for f in findings] == [
        ("control/instrument-list.yaml", "cheme.migrate-unconverted")
    ]
    assert {p: p.read_bytes() for p in lists.rglob("*") if p.is_file()} == before


def test_a_second_migration_has_nothing_to_do(lists: Path):
    first = plan_migration(lists)
    assert not first.refused, [f.format() for f in first.findings if f.level == "error"]
    first.write()
    again = plan_migration(lists)
    assert again.changes == []
    manifest = yaml.safe_load((lists / "plant.pac.yaml").read_text())
    assert manifest["documents"]["equipment_list"] == "equipment/equipment-list.yaml"
    assert manifest["documents"]["special_item_list"] == "piping/special-items.yaml"


def test_adr_0080_copies_are_removed_and_the_manifest_repointed(lists: Path):
    """A plant migrated by ADR 0080 (derived copies in pac/) moves forward."""
    for name in ("equipment-list", "line-list", "instrument-list"):
        write(
            lists,
            f"pac/{name}.yaml",
            f"# cheme-derived-from: x sha256:0\nschema: pac/{name}/0.1\n",
        )
    write(lists, "pac/notes.yaml", "# mine\n")
    write(
        lists,
        "plant.pac.yaml",
        "schema: pac/plant/0.1\nname: Lists plant\ndocuments:\n  equipment_list: pac/equipment-list.yaml\n",
    )
    migration = plan_migration(lists)
    removed = sorted(c.name for c in migration.changes if c.removes)
    assert removed == ["pac/equipment-list.yaml", "pac/instrument-list.yaml", "pac/line-list.yaml"]
    migration.write()
    assert not (lists / "pac/equipment-list.yaml").exists()
    assert (lists / "pac/notes.yaml").exists()  # not a derived copy: left alone
    manifest = yaml.safe_load((lists / "plant.pac.yaml").read_text())
    assert manifest["documents"]["equipment_list"] == "equipment/equipment-list.yaml"


def test_a_failed_write_restores_the_removed_copies(lists: Path, monkeypatch):
    from chemeascode.project.pac_migration.common import WriteFailed

    copy = write(
        lists, "pac/line-list.yaml", "# cheme-derived-from: x sha256:0\nschema: pac/line-list/0.1\n"
    )
    migration = plan_migration(lists)
    assert any(c.removes for c in migration.changes)
    before = {p: p.read_bytes() for p in lists.rglob("*") if p.is_file()}
    real = Path.unlink

    def failing(self, *args, **kwargs):
        if self == copy:  # the removal, the last step, fails
            raise OSError("read-only")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", failing)
    with pytest.raises(WriteFailed):
        migration.write()
    monkeypatch.setattr(Path, "unlink", real)
    assert {p: p.read_bytes() for p in lists.rglob("*") if p.is_file()} == before


def test_plain_migrate_leaves_a_shared_list_alone(lists: Path):
    _migrate(lists)
    before = (lists / "piping/line-list.yaml").read_text()
    result = runner.invoke(app, ["migrate", str(lists), "--write"])
    assert result.exit_code == 0, result.output
    assert (lists / "piping/line-list.yaml").read_text() == before


# ---- the commands -----------------------------------------------------------------------------


def test_cheme_schema_prints_the_shared_schema_in_a_shared_plant(lists: Path, monkeypatch):
    monkeypatch.chdir(lists)
    own = runner.invoke(app, ["schema", "equipment"])
    assert own.exit_code == 0 and "design_pressure_barg" in own.output
    _migrate(lists)
    shared = runner.invoke(app, ["schema", "equipment"])
    assert shared.exit_code == 0, shared.output
    assert "UpperLimitDesignPressure" in shared.output


def test_validate_finds_nothing_new_after_the_migration(lists: Path):
    from chemeascode.project.validate import validate_workspace

    def keys(root: Path) -> set:
        return {
            (f.file, f.rule, f.message)
            for f in validate_workspace(Workspace(root)).findings
            if not f.rule.startswith("pac.")
        }

    before = keys(lists)
    _migrate(lists)
    assert keys(lists) == before


def test_the_viewer_reads_a_shared_list(lists: Path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from chemeascode.interfaces.api.serve import create_app

    write(lists, "estimate/cost-basis.yaml", "cost_index: {value: 794, year: 2030, source: test}\n")
    api = TestClient(create_app(lists, allowed_hosts=["testserver"]))
    own = api.get("/api/estimate/equipment").json()
    _migrate(lists)
    shared = api.get("/api/estimate/equipment").json()
    assert {k: v for k, v in shared.items() if k != "source"} == {
        k: v for k, v in own.items() if k != "source"
    }
