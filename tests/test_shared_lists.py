"""The shared lists are the source cheme-as-code reads (ADR 0095): the mapping both ways, the
one reader (``plant_lists.read_lists``), the migration that writes them in place, and the
commands that meet a list in the shared format."""

# The fixtures copy one-line list entries as the process library writes them.
# ruff: noqa: E501

import collections
import json
import textwrap
from pathlib import Path
from typing import Any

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
  - {number: 47121, from: B/L, to: P-101 N2, nominal_diameter: 80, segments: [{number: 1.50, nominal_diameter: 25}]}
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
        assert shared_format((lists / name).read_text(encoding="utf-8")) is not None, name
    assert _dumps(lists) == before
    reads = Workspace(lists).read_lists(("equipment", "lines", "instruments", "piping_items"))
    assert all(read.shared and not read.findings for read in reads.values())


def test_the_shared_fields_are_the_shared_names(lists: Path):
    _migrate(lists)
    equipment = yaml.safe_load(
        (lists / "equipment/equipment-list.yaml").read_text(encoding="utf-8")
    )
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
    lines = yaml.safe_load((lists / "piping/line-list.yaml").read_text(encoding="utf-8"))["lines"]
    assert lines[0]["from"] == "battery_limit" and lines[0]["to"] == "eq_v101"
    assert lines[0]["x-cheme"] == {"from_area": "tank farm"}
    assert lines[1]["segments"] == [
        {"SegmentNumber": "S2", "NominalDiameterRepresentation": "DN25", "note": "drain"}
    ]
    assert lines[2]["from"] == "sp_psv_101" and lines[2]["to"] == "atmosphere"
    assert lines[3]["from"] == {"boundary": "utility_header", "description": "cooling water header"}
    # S-9 is no listed item: kept as cheme-as-code wrote it; no FluidCode guessed from CW-
    assert "to" not in lines[3] and lines[3]["x-cheme"] == {"to": "S-9"}
    assert not any("FluidCode" in line for line in lines)
    items = yaml.safe_load((lists / "piping/special-items.yaml").read_text(encoding="utf-8"))
    (psv,) = items["special_items"]
    assert psv["line"] == "ln_vnt_1003" and psv["set pressure"] == {"value": 10.5, "unit": "bar{g}"}
    assert psv["x-cheme"] == {"relief_case": "blocked outlet"}


def test_the_comments_move_with_their_values(lists: Path):
    _migrate(lists)
    text = (lists / "equipment/equipment-list.yaml").read_text(encoding="utf-8")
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
    manifest = yaml.safe_load((lists / "plant.pac.yaml").read_text(encoding="utf-8"))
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
    manifest = yaml.safe_load((lists / "plant.pac.yaml").read_text(encoding="utf-8"))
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
    before = (lists / "piping/line-list.yaml").read_text(encoding="utf-8")
    result = runner.invoke(app, ["migrate", str(lists), "--write"])
    assert result.exit_code == 0, result.output
    assert (lists / "piping/line-list.yaml").read_text(encoding="utf-8") == before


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


# ---- the shared field wins --------------------------------------------------------------------


def _shared_data(root: Path, name: str) -> dict:
    return yaml.safe_load((root / name).read_text(encoding="utf-8"))


def _read_edited(root: Path, name: str, data: dict) -> tuple[dict, list]:
    (root / name).write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    reads = Workspace(root).read_lists(("equipment", "lines", "instruments", "piping_items"))
    models = {k: r.model.model_dump(by_alias=True) for k, r in reads.items() if r.model}
    return models, [f for r in reads.values() for f in r.findings]


EDITS = [
    # (file, entries key, entry, shared path, new value, cheme kind, cheme path, expected)
    ("equipment", 0, ("TagName",), "V-102", ("tag",), "V-102"),
    ("equipment", 0, ("type",), "Tank", ("type",), "Tank"),
    ("equipment", 0, ("EquipmentDescription",), "Buffer", ("service",), "Buffer"),
    ("equipment", 0, ("sheet",), "P-09", ("sheet",), "P-09"),
    (
        "equipment",
        0,
        ("UpperLimitDesignPressure",),
        {"value": 3, "unit": "bar{g}"},
        ("design_pressure_barg",),
        3,
    ),
    ("equipment", 0, ("MaterialOfConstructionCode",), "CS", ("material",), "CS"),
    ("equipment", 0, ("note",), "Changed.", ("notes",), "Changed."),
    (
        "equipment",
        0,
        ("dimensions", "outside diameter"),
        {"value": 2, "unit": "m"},
        ("dimensions", "diameter"),
        2,
    ),
    (
        "equipment",
        0,
        ("dimensions", "dry weight"),
        {"value": 5, "unit": "t"},
        ("dimensions", "weight"),
        5,
    ),
    (
        "equipment",
        0,
        ("dimensions", "head type"),
        "hemispherical",
        ("dimensions", "head"),
        "hemispherical",
    ),
    ("equipment", 0, ("dimensions", "support type"), "legs", ("dimensions", "support"), "legs"),
    ("equipment", 1, ("dimensions", "support type"), "skirt", ("dimensions", "support"), "skirt"),
    (
        "equipment",
        0,
        ("dimensions", "orientation"),
        "horizontal",
        ("dimensions", "orientation"),
        "horizontal",
    ),
    ("lines", 0, ("LineNumber",), "P-2001", ("number",), "P-2001"),
    ("lines", 0, ("from",), "eq_p101", ("from",), "P-101"),
    ("lines", 0, ("to",), "atmosphere", ("to",), "ATM"),
    ("lines", 4, ("from",), "eq_v101", ("from",), "V-101"),  # was B/L under x-cheme
    ("lines", 4, ("to",), "eq_v101", ("to",), "V-101"),  # was P-101 N2 under x-cheme
    ("lines", 0, ("NominalDiameterRepresentation",), "DN50", ("nominal_diameter",), "DN50"),
    ("lines", 0, ("PipingClassCode",), "PN40", ("pressure_class",), "PN40"),
    ("lines", 0, ("InsulationType",), "C", ("insulation",), "C"),
    ("lines", 0, ("service",), "Water", ("fluid",), "Water"),
    ("lines", 0, ("note",), "Changed.", ("notes",), "Changed."),
    (
        "lines",
        1,
        ("segments", 0, "NominalDiameterRepresentation"),
        "DN15",
        ("segments", 0, "nominal_diameter"),
        "DN15",
    ),
    ("instruments", 0, ("tag",), "PIC-1201", ("tag",), "PIC-1201"),
    ("instruments", 0, ("service",), "Other", ("service",), "Other"),
    ("instruments", 0, ("note",), "Changed.", ("notes",), "Changed."),
    ("piping_items", 0, ("TagName",), "PSV-102", ("tag",), "PSV-102"),
    ("piping_items", 0, ("line",), "ln_p_1001", ("line",), "P-1001"),
    (
        "piping_items",
        0,
        ("set pressure",),
        {"value": 12, "unit": "bar{g}"},
        ("set_pressure_barg",),
        12,
    ),
]
_FILES = {
    "equipment": ("equipment/equipment-list.yaml", "equipment"),
    "lines": ("piping/line-list.yaml", "lines"),
    "instruments": ("control/instrument-list.yaml", "instruments"),
    "piping_items": ("piping/special-items.yaml", "special_items"),
}


@pytest.mark.parametrize(("kind", "index", "path", "value", "cheme", "expected"), EDITS)
def test_an_edit_to_a_shared_field_is_read(lists: Path, kind, index, path, value, cheme, expected):
    _migrate(lists)
    name, key = _FILES[kind]
    data = _shared_data(lists, name)
    target = data[key][index]
    for step in path[:-1]:
        target = target[step]
    target[path[-1]] = value
    models, findings = _read_edited(lists, name, data)
    found = models[kind][kind if kind != "piping_items" else "piping_items"][index]
    for step in cheme:
        found = found[step if step != "from" else "from"]
    assert found == expected
    # an x-cheme value the edit contradicts is reported, never read over the shared field
    assert all(f.level != "error" for f in findings), [f.message for f in findings]


def test_x_cheme_respells_but_never_contradicts(lists: Path):
    _migrate(lists)
    data = _shared_data(lists, "piping/line-list.yaml")
    line = data["lines"][4]
    assert line["from"] == "battery_limit" and line["x-cheme"]["from"] == "B/L"
    assert line["to"] == "eq_p101" and line["x-cheme"]["to"] == "P-101 N2"
    models, findings = _read_edited(lists, "piping/line-list.yaml", data)
    assert models["lines"]["lines"][4]["from"] == "B/L"  # the same boundary, as cheme wrote it
    assert not findings
    line["from"] = "eq_v101"
    models, findings = _read_edited(lists, "piping/line-list.yaml", data)
    assert models["lines"]["lines"][4]["from"] == "V-101"
    assert [(f.rule, f.key) for f in findings] == [
        ("cheme.shared-list-value", "lines.4.x-cheme.from")
    ]


def test_identifiers_stay_text(lists: Path):
    before = _dumps(lists)
    _migrate(lists)
    text = (lists / "piping/line-list.yaml").read_text(encoding="utf-8")
    assert "LineNumber: '47121'" in text and "NominalDiameterRepresentation: '80'" in text
    assert "SegmentNumber: '1.5'" in text
    data = _shared_data(lists, "piping/line-list.yaml")
    assert data["lines"][4]["LineNumber"] == "47121"
    from chemeascode.integrations.plant_formats import validate_list_text

    found, problems = validate_list_text(text, "piping/line-list.yaml")
    assert found is not None, [p.message for p in problems]
    assert _dumps(lists) == before


def test_a_tag_listed_twice_keeps_the_lists_and_says_where(lists: Path):
    write(
        lists,
        "equipment/equipment-list.yaml",
        "equipment:\n  - {tag: V-1, type: Tank}\n  - {tag: V-1, type: Tank, service: again}\n",
    )
    changes, findings, shared = migrate_lists(lists)
    assert changes == [] and shared == {}
    assert [(f.file, f.rule, f.line, f.ids) for f in findings] == [
        ("equipment/equipment-list.yaml", "cheme.migrate-unconverted", 3, ["V-1"])
    ]
    assert "bug" not in findings[0].message + findings[0].hint


def test_a_converted_value_is_rounded():
    from chemeascode.integrations.shared_lists import to_number

    assert to_number({"value": 300, "unit": "K"}, "degC") == (26.85, None)


def test_a_mixed_plant_names_the_ids_of_a_list_already_shared(lists: Path):
    from chemeascode.project.pac_migration.lists import migrate_lists as migrate

    changes, _, _ = migrate(lists)
    equipment = next(c for c in changes if c.name == "equipment/equipment-list.yaml")
    equipment.path.write_text(equipment.after, encoding="utf-8")  # only the equipment is shared
    changes, findings, _ = migrate(lists)
    assert not findings
    lines = yaml.safe_load(next(c for c in changes if c.name == "piping/line-list.yaml").after)
    assert lines["lines"][0]["to"] == "eq_v101"


def test_a_long_comment_header_does_not_hide_the_format():
    text = "".join(f"# comment line {i} of a long header\n" for i in range(400))
    text += "schema: pac/line-list/0.2\nlines: []\n"
    assert len(text) > 8192 and is_shared("lines", text)


# ---- comments ---------------------------------------------------------------------------------


def _comments(text: str) -> list[str]:
    from chemeascode.project.pac_migration.common import comment_start

    found = []
    for line in text.splitlines():
        at = comment_start(line)
        if at >= 0:
            found.append(line[at + 1 :].strip())
    return found


def _migrated(root: Path, name: str, text: str) -> str:
    write(root, name, text)
    changes, findings, _ = migrate_lists(root)
    assert not findings, [f.message for f in findings]
    return next(c.after for c in changes if c.name == name)


def test_a_hash_inside_a_quoted_value_is_no_comment(tmp_path: Path):
    text = _migrated(
        tmp_path,
        "control/instrument-list.yaml",
        'instruments:\n  - {tag: PI-1, service: Drum, notes: "set # 3, see D-1"}  # the real one\n',
    )
    assert _comments(text) == ["the real one"]
    assert yaml.safe_load(text)["instruments"][0]["note"] == "set # 3, see D-1"


def test_the_comments_below_the_schema_key_are_kept(tmp_path: Path):
    text = _migrated(
        tmp_path,
        "control/instrument-list.yaml",
        "# Instruments.\nschema: cheme/instruments/v1\n# below the header\n# two lines\n"
        "instruments:\n  - {tag: PI-1}\n",
    )
    assert _comments(text) == ["Instruments.", "below the header", "two lines"]


def test_a_comment_after_a_block_scalar_is_kept(tmp_path: Path):
    text = _migrated(
        tmp_path,
        "piping/special-items.yaml",
        "piping_items:\n  - tag: PSV-1\n    type: SafetyValve\n    notes: |\n      Two lines\n"
        "      of notes.\n  # Seed fermenters\n  - {tag: PSV-2, type: SafetyValve}\n",
    )
    assert _comments(text) == ["Seed fermenters"]
    assert "  # Seed fermenters\n  - id: sp_psv_2" in text


def test_the_comments_of_segments_are_kept(tmp_path: Path):
    text = _migrated(
        tmp_path,
        "piping/line-list.yaml",
        "lines:\n  - number: L-1\n    from: BL\n    to: BL\n    segments:\n"
        "      # the branches\n      - {number: S1, nominal_diameter: DN25}  # a drain\n",
    )
    assert _comments(text) == ["the branches", "a drain"]
    assert "      # the branches\n      - {SegmentNumber: S1" in text


def test_a_long_comment_header_is_still_checked_by_plant_formats(tmp_path: Path):
    from chemeascode.integrations.plant_formats import pac_documents

    header = "".join(f"# comment line {i} of a long header\n" for i in range(400))
    write(tmp_path, "piping/line-list.yaml", header + "schema: pac/line-list/0.2\nlines: []\n")
    assert [p.name for p in pac_documents(tmp_path)] == ["line-list.yaml"]


# ---- nothing dropped silently -----------------------------------------------------------------


def test_what_cheme_has_no_place_for_is_reported():
    equipment = textwrap.dedent(
        """
        schema: pac/equipment-list/0.2
        provenance: assumed
        equipment:
          - id: eq_v1
            TagName: V-1
            type: PressureVessel
            UpperLimitDesignTemperature: {value: 120, unit: Cel}
            LowerLimitDesignTemperature: {value: -20, unit: Cel}
            dimensions:
              outside diameter: {value: 1, unit: m}
              support type: lugs
        """
    ).lstrip()
    lines = textwrap.dedent(
        """
        schema: pac/line-list/0.2
        lines:
          - id: ln_a_1
            LineNumber: A-1
            from: {boundary: battery_limit, description: from the tank farm}
            to: eq_v1
        """
    ).lstrip()
    reads = read_lists(
        {
            "equipment": ("equipment/equipment-list.yaml", equipment),
            "lines": ("piping/line-list.yaml", lines),
        }
    )
    found = {(f.rule, f.key) for read in reads.values() for f in read.findings}
    assert found == {
        (UNREAD_RULE, "equipment.0.LowerLimitDesignTemperature"),
        (UNREAD_RULE, "equipment.0.dimensions.support type"),
    }  # a described boundary reads as its description: no finding
    item = reads["equipment"].model.equipment[0]
    assert item.design_temperature_degc == 120 and item.dimensions.diameter == 1
    assert reads["lines"].model.lines[0].from_ == "from the tank farm"


def test_a_reference_plant_formats_refuses_leaves_the_list_unread():
    text = (
        "schema: pac/instrument-list/0.1\ninstruments:\n"
        '  - {id: in_pi_1, tag: PI-1, note: {ref: "design_basis#notes.x"}}\n'
    )
    read = read_lists({"instruments": ("control/instrument-list.yaml", text)})["instruments"]
    assert read.model is None and [f.rule for f in read.findings] == [UNREAD_RULE]


# ---- ADR 0080's derived copies ----------------------------------------------------------------


def _copy(root: Path, pressure: float) -> Path:
    from chemeascode.foundation.provenance import file_fingerprint

    source = root / "control/instrument-list.yaml"
    write(root, "control/instrument-list.yaml", INSTRUMENTS)
    return write(
        root,
        "pac/instrument-list.yaml",
        f"# cheme-derived-from: control/instrument-list.yaml {file_fingerprint(source)}\n"
        "schema: pac/instrument-list/0.1\ninstruments:\n"
        f"  - {{id: in_pic_1101, tag: PIC-1101, service: {pressure}, sheet: P-01, note: Override.}}\n"
        "  - {id: in_lt_1102, tag: LT-1102}\n",
    )


def test_a_derived_copy_edited_by_hand_is_not_removed(lists: Path):
    _copy(lists, 7.5)  # the list says "Drum pressure": an edit since the copy was derived
    migration = plan_migration(lists)
    assert migration.refused
    (error,) = [f for f in migration.findings if f.level == "error"]
    assert (
        error.file == "pac/instrument-list.yaml" and "instruments[0].service: 7.5" in error.message
    )
    assert not any(c.removes for c in migration.changes)


def test_a_derived_copy_as_derived_is_removed_quietly(lists: Path):
    copy = _copy(lists, 0)
    copy.write_text(
        copy.read_text(encoding="utf-8").replace("service: 0", "service: Drum pressure"),
        encoding="utf-8",
    )
    migration = plan_migration(lists)
    assert not migration.refused
    assert [c.name for c in migration.changes if c.removes] == ["pac/instrument-list.yaml"]
    assert not [f for f in migration.findings if f.file == "pac/instrument-list.yaml"]


def test_a_stale_derived_copy_is_removed_with_a_warning(lists: Path):
    copy = _copy(lists, 7.5)
    write(lists, "control/instrument-list.yaml", INSTRUMENTS + "  - {tag: TI-1}\n")
    migration = plan_migration(lists)
    assert not migration.refused
    assert copy.name in {Path(c.name).name for c in migration.changes if c.removes}
    (warning,) = [f for f in migration.findings if f.file == "pac/instrument-list.yaml"]
    assert warning.level == "warning" and "changed since it was derived" in warning.message


def test_the_migration_says_what_reads_the_lists_as_text(lists: Path):
    write(
        lists,
        "checks/checks.yaml",
        "checks:\n  - id: c1\n    command: \"grep -q 'tag: PIC-1101,' control/instrument-list.yaml\"\n",
    )
    write(lists, "scripts/sizing.py", "import yaml\n\nPRESSURE = 'design_pressure_barg'\n")
    write(
        lists,
        "lca/dataset.yaml",
        "inputs:\n  equipment/equipment-list.yaml: sha256:0123456789abcdef\n",
    )
    migration = plan_migration(lists)
    notes = {
        (f.file, f.level, f.line)
        for f in migration.findings
        if f.rule == "cheme.migrate-note"
        and f.file in ("checks/checks.yaml", "scripts/sizing.py", "lca/dataset.yaml")
    }
    assert notes == {
        ("checks/checks.yaml", "info", 3),
        ("scripts/sizing.py", "info", 3),
        ("lca/dataset.yaml", "warning", None),
    }
    assert not migration.refused


def test_the_viewer_shows_a_shared_list_with_its_schema(lists: Path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from chemeascode.interfaces.api.serve import create_app

    api = TestClient(create_app(lists, allowed_hosts=["testserver"]))
    own = api.get("/api/yaml", params={"path": "piping/special-items.yaml"}).json()
    assert own["kind"] == "piping_items" and "entries" not in own  # as before
    _migrate(lists)
    shared = api.get("/api/yaml", params={"path": "piping/special-items.yaml"}).json()
    assert (shared["kind"], shared["entries"]) == ("piping_items", "special_items")
    assert "special_items" in shared["schema"]["properties"]
    assert shared["data"]["special_items"][0]["TagName"] == "PSV-101"


# ---- what the migration writes, it reads back -------------------------------------------------


def test_an_end_naming_an_instrument_and_an_item_on_no_line_read_back(lists: Path):
    """The shared ends name equipment, lines and special items only, an item's line a line:
    an instrument end and a special item on an equipment tag stay under x-cheme and are read."""
    write(
        lists, "piping/line-list.yaml", LINES + "  - {number: RL-617, from: V-101, to: PIC-1101}\n"
    )
    write(lists, "piping/special-items.yaml", ITEMS.replace("line: VNT-1003", "line: V-101"))
    before = _dumps(lists)
    assert not _migrate(lists)
    reads = Workspace(lists).read_lists(("equipment", "lines", "instruments", "piping_items"))
    assert not [f for r in reads.values() for f in r.findings]
    assert _dumps(lists) == before


def test_an_x_cheme_end_stays_read_once_its_item_is_listed(lists: Path):
    _migrate(lists)
    data = _shared_data(lists, "equipment/equipment-list.yaml")
    data["equipment"].append({"id": "eq_s9", "TagName": "S-9", "type": "Silencer"})
    models, findings = _read_edited(lists, "equipment/equipment-list.yaml", data)
    assert models["lines"]["lines"][3]["to"] == "S-9"
    assert not findings


@pytest.mark.parametrize(
    ("end", "shared"),
    [
        ("battery limit", "battery_limit"),
        ("Battery-Limit", "battery_limit"),
        ("E-999 N1", None),  # an unlisted item's nozzle: under x-cheme
        ("CW", {"boundary": "utility_header", "description": "CW"}),
        ("flare", {"boundary": "utility_header", "description": "flare"}),
        ("BL (trains)", {"boundary": "battery_limit", "description": "BL (trains)"}),
    ],
)
def test_the_shared_form_of_a_line_end(end, shared):
    from chemeascode.integrations.shared_lists import _end_value

    assert _end_value(end, {}) == shared


@pytest.mark.parametrize(
    ("end", "boundary"),
    [
        # utility words
        ("CW return", "utility_header"),
        ("cooling water header", "utility_header"),
        ("LP steam users", "utility_header"),
        ("LS", "utility_header"),
        ("BFW", "utility_header"),
        ("LCR", "utility_header"),
        ("BL (site N2)", "utility_header"),
        ("nitrogen users", "utility_header"),
        ("BL (site instrument air)", "utility_header"),
        ("IA", "utility_header"),
        ("BL (fuel gas)", "utility_header"),
        ("flare", "utility_header"),
        ("fire water ring", "utility_header"),
        ("battery limit (demineralised water)", "utility_header"),
        # where the line ends
        ("atmosphere (roof) / N2 hose", "atmosphere"),
        ("ATM (safe location)", "atmosphere"),
        ("LPS silencer", "atmosphere"),
        ("BL (jetty drain)", "drain"),
        ("condensate to sewer", "drain"),
        ("OWS", "drain"),
        ("CDS", "drain"),
        ("BL (oily water)", "drain"),
        ("LIN tanker", "road_tanker"),
        ("truck loading", "road_tanker"),
        # anything else
        ("BL (trains)", "battery_limit"),
        ("carrier manifold", "battery_limit"),
        ("battery limit (CO product)", "battery_limit"),
        ("SAMPLE", "battery_limit"),
        ("instrument users", "utility_header"),  # 'users': a header's users
        ("CWX feed", "battery_limit"),  # whole words only: no 'cw' in 'CWX'
    ],
)
def test_a_described_line_end_is_classified_by_its_words(end, boundary):
    from chemeascode.integrations.shared_lists import end_boundary

    assert end_boundary(end) == boundary


@pytest.mark.parametrize(
    "end",
    [
        "CW return",
        "atmosphere (roof) / N2 hose",
        "BL (jetty drain)",
        "LIN tanker",
        "BL (trains)",
        "carrier vapour manifold",
    ],
)
def test_a_described_line_end_reads_back_as_written(tmp_path: Path, end: str):
    from chemeascode.integrations.shared_lists import end_boundary

    root = tmp_path / "plant"
    write(root, "plant.yaml", "name: Ends plant\n")
    write(root, "equipment/equipment-list.yaml", "equipment:\n  - {tag: V-101, type: Tank}\n")
    write(
        root,
        "piping/line-list.yaml",
        f"lines:\n  - {{number: L-1, from: {json.dumps(end)}, to: V-101}}\n"
        f"  - {{number: L-2, from: V-101, to: {json.dumps(end)}}}\n",
    )
    before = _dumps(root)
    assert not _migrate(root)
    shared = yaml.safe_load((root / "piping/line-list.yaml").read_text(encoding="utf-8"))["lines"]
    described = {"boundary": end_boundary(end), "description": end}
    assert shared[0]["from"] == shared[1]["to"] == described
    assert "x-cheme" not in shared[0] and "x-cheme" not in shared[1]
    reads = Workspace(root).read_lists(("equipment", "lines"))
    assert not [f for r in reads.values() for f in r.findings]
    assert _dumps(root) == before


def test_a_gap_in_the_mapping_refuses_the_migration(lists: Path, monkeypatch):
    from chemeascode.integrations import shared_lists

    real = shared_lists.shared_entry

    def losing(kind, entry, texts, ids, own_id):
        out = real(kind, entry, texts, ids, own_id)
        out.fields = [f for f in out.fields if f[0] != "EquipmentDescription"]  # a lost field
        return out

    monkeypatch.setattr(shared_lists, "shared_entry", losing)
    monkeypatch.setattr(shared_lists, "tool_data", lambda *a, **k: {})
    changes, findings, _ = migrate_lists(lists)
    assert changes == []
    errors = [f for f in findings if f.level == "error"]
    assert errors and errors[0].file == "equipment/equipment-list.yaml"
    assert errors[0].line == 5 and "service would read back" in errors[0].message


STRESS_EQUIPMENT = """# head 1
schema: cheme/equipment/v1
# below schema
equipment:
  # above first entry
  - tag: V-1  # tag comment
    # above type
    type: PressureVessel
    service: "quoted # not a comment"  # service comment
    dimensions:
      # above first dim
      diameter: 1.2  # dim comment
      # above height
      height: 3
    notes: |
      block text # not a comment
    # after block scalar
    sheet: P-01
  - {tag: V-2, type: Tank, notes: "a # b"}  # flow entry comment
# trailing comment
"""
STRESS_LINES = """lines:
  - number: L-1
    from: BL
    to: V-1
    segments:
      # above first segment
      - number: S1  # seg number comment
        # inside block segment
        nominal_diameter: DN25  # seg dn comment
      - {number: S2, nominal_diameter: DN15}  # flow seg comment
    # after segments
    notes: n  # notes comment
"""


def _all_comments(text: str) -> collections.Counter:
    """The comment texts of *text*: outside quotes, block scalars and multi-line values."""
    from chemeascode.project.pac_migration.common import comment_lines

    return collections.Counter(comment for _, comment in comment_lines(text))


def test_every_comment_of_every_nesting_lands_once(tmp_path: Path):
    write(tmp_path, "equipment/equipment-list.yaml", STRESS_EQUIPMENT)
    write(tmp_path, "piping/line-list.yaml", STRESS_LINES)
    changes, findings, _ = migrate_lists(tmp_path)
    assert not findings
    for change in changes:
        before, after = _all_comments(change.before), _all_comments(change.after)
        # a comment no shared field takes keeps its key before it: "<key>: <comment>"
        moved = collections.Counter(
            text.partition(": ")[2]
            if text.partition(": ")[2] in before and text not in before
            else text
            for text in after.elements()
        )
        assert moved == before, change.name
        assert "not a comment" not in " ".join(after)


def test_a_refused_list_still_names_its_ids(lists: Path):
    _migrate(lists)
    data = _shared_data(lists, "equipment/equipment-list.yaml")
    data["equipment"][0]["Manufacturer"] = "ACME"  # plant-formats refuses the list
    models, findings = _read_edited(lists, "equipment/equipment-list.yaml", data)
    assert "equipment" not in models
    assert models["lines"]["lines"][0]["to"] == "V-101"  # not eq_v101
    assert not [f for f in findings if "no id" in f.message]


@pytest.mark.parametrize(
    ("name", "entry", "edit"),
    [
        (
            "piping/line-list.yaml",
            "  - {id: ln_p_1001, LineNumber: P-1001, FluidCode: XX}\n",
            "lines[0].FluidCode: 'XX'",
        ),
        (
            "equipment/equipment-list.yaml",
            "  - {id: eq_c201, TagName: C-201, LowerLimitDesignTemperature: {value: -196, unit: Cel}}\n",
            "LowerLimitDesignTemperature (not derived",
        ),
        (
            "equipment/equipment-list.yaml",
            "  - {id: eq_c201, TagName: C-201, dimensions: {height: {value: 30, unit: m}}}\n",
            "dimensions (not derived",
        ),
    ],
)
def test_a_copy_edit_outside_the_compared_fields_is_found(lists: Path, name, entry, edit):
    from chemeascode.foundation.provenance import file_fingerprint

    kind = "lines" if "line" in name else "equipment"
    copy = f"pac/{Path(name).name}"
    write(
        lists,
        copy,
        f"# cheme-derived-from: {name} {file_fingerprint(lists / name)}\n"
        f"schema: pac/{Path(name).stem}/0.1\n{kind}:\n{entry}",
    )
    migration = plan_migration(lists)
    errors = [f for f in migration.findings if f.level == "error" and f.file == copy]
    assert errors and edit in errors[0].message


@pytest.mark.parametrize("number", ["1e3", "0o17", "-1E-3", "0x1F", ".inf", "NO", "~"])
def test_an_identifier_a_yaml_1_2_reader_takes_for_a_number_is_quoted(tmp_path: Path, number):
    write(
        tmp_path,
        "piping/line-list.yaml",
        f"lines:\n  - {{number: '{number}', from: BL, to: BL, nominal_diameter: '{number}'}}\n",
    )
    changes, findings, _ = migrate_lists(tmp_path)
    assert not findings
    text = changes[0].after
    quoted = "'" + number + "'"
    assert f"LineNumber: {quoted}" in text and f"NominalDiameterRepresentation: {quoted}" in text


# ---- every comment lands, or the migration says which does not --------------------------------


def test_a_comment_on_a_mapping_or_list_key_is_kept(tmp_path: Path):
    write(
        tmp_path,
        "equipment/equipment-list.yaml",
        "equipment:\n  - tag: V-1\n    type: Tank\n    dimensions:  # D-028 basis, ASSUMED\n"
        "      diameter: 1\n      height: 2\n",
    )
    write(
        tmp_path,
        "piping/line-list.yaml",
        "lines:\n  - number: L-1\n    from: BL\n    to: V-1\n    segments:  # after the reducer\n"
        "      - {number: S1, nominal_diameter: DN25}\n",
    )
    changes, findings, _ = migrate_lists(tmp_path)
    assert not findings, [f.message for f in findings]
    text = {c.name: c.after for c in changes}
    assert "    dimensions:  # D-028 basis, ASSUMED\n" in text["equipment/equipment-list.yaml"]
    assert "    segments:  # after the reducer\n" in text["piping/line-list.yaml"]


def test_the_comments_of_a_list_without_entries_are_kept(tmp_path: Path):
    text = _migrated(
        tmp_path,
        "control/instrument-list.yaml",
        "# Instrument list\nschema: cheme/instruments/v1\n# TODO: instruments come with the P&IDs\n",
    )
    assert _comments(text) == ["Instrument list", "TODO: instruments come with the P&IDs"]


def test_a_comment_after_a_block_scalar_stays_in_its_entry(tmp_path: Path):
    text = _migrated(
        tmp_path,
        "control/instrument-list.yaml",
        "instruments:\n  - tag: PI-1\n    notes: |\n      text\n    # about PI-1\n  - tag: PI-2\n",
    )
    assert "    # about PI-1\n  - id: in_pi_2" in text


@pytest.mark.parametrize(
    ("text", "line"),
    [
        # a comment between a key and its value on the next line
        ("instruments:\n  - tag: PI-1\n    service:\n      # about it\n      Drum\n", 4),
        # a comment on an item's dash line
        ("instruments:\n  -   # the first\n    tag: PI-1\n", 2),
        # a comment inside a flow sequence over several lines
        (
            "lines:\n  - number: L-1\n    from: BL\n    to: BL\n"
            "    segments: [{number: S1, nominal_diameter: DN25},  # the first\n"
            "      {number: S2, nominal_diameter: DN15}]\n",
            5,
        ),
    ],
)
def test_a_comment_in_a_rare_place_is_carried_or_named(tmp_path: Path, text, line):
    name = "piping/line-list.yaml" if text.startswith("lines") else "control/instrument-list.yaml"
    write(tmp_path, name, text)
    changes, findings, _ = migrate_lists(tmp_path)
    if changes:
        (after,) = [c.after for c in changes if c.name == name]
        assert collections.Counter(_all_comments(after)) >= collections.Counter(_all_comments(text))
    else:
        assert [(f.file, f.level, f.line) for f in findings] == [(name, "error", line)]
        assert "would be lost" in findings[0].message


def test_the_comment_safety_net_refuses_a_lost_comment(tmp_path: Path, monkeypatch):
    from chemeascode.project.pac_migration import lists as list_module

    write(tmp_path, "control/instrument-list.yaml", INSTRUMENTS + "  # the end\n")
    monkeypatch.setattr(list_module, "_split_gap", lambda *a, **k: ([], []))  # loses them
    changes, findings, _ = migrate_lists(tmp_path)
    assert changes == []
    assert {(f.level, f.line) for f in findings} == {("error", 4)}


def test_a_hash_line_inside_a_multi_line_value_is_no_comment(tmp_path: Path):
    text = _migrated(
        tmp_path,
        "piping/line-list.yaml",
        "lines:\n  - number: L-1\n    from: BL\n    to: BL\n    segments:\n      - number: S1\n"
        "        notes: 'first line\n          # not a comment'\n",
    )
    assert _all_comments(text) == collections.Counter()


@pytest.mark.parametrize(
    ("edit", "found"),
    [
        (lambda d: d.update(provenance="specified"), "provenance: 'specified'"),
        (
            lambda d: d["equipment"][0]["UpperLimitDesignPressure"].update(provenance="specified"),
            "equipment[0].UpperLimitDesignPressure.provenance (not derived)",
        ),
        (lambda d: d["equipment"][0].update(id="eq_other"), "equipment[0].id: 'eq_other'"),
    ],
)
def test_an_edit_anywhere_in_a_derived_copy_is_found(lists: Path, edit, found):
    """The whole copy against ADR 0080's derivation now: nested values and its own keys."""
    from chemeascode.project.pac_migration.adr0080 import equipment_document

    text, _ = equipment_document(lists)
    data = yaml.safe_load(text)
    edit(data)
    header = "".join(line + "\n" for line in text.splitlines() if line.startswith("#"))
    write(lists, "pac/equipment-list.yaml", header + yaml.safe_dump(data, sort_keys=False))
    migration = plan_migration(lists)
    (error,) = [f for f in migration.findings if f.file == "pac/equipment-list.yaml"]
    assert error.level == "error" and found in error.message, error.message
    assert not any(c.removes for c in migration.changes)


def test_a_derived_copy_as_adr_0080_wrote_it_is_removed(lists: Path):
    from chemeascode.project.pac_migration.adr0080 import equipment_document

    write(lists, "pac/equipment-list.yaml", equipment_document(lists)[0])
    migration = plan_migration(lists)
    assert [c.name for c in migration.changes if c.removes] == ["pac/equipment-list.yaml"]
    assert not [f for f in migration.findings if f.file == "pac/equipment-list.yaml"]


# ---- round 3: what a hand-written list says is read as it means ------------------------------


def _read_equipment(entry: str) -> tuple[Any, list]:
    text = f"schema: pac/equipment-list/0.2\nprovenance: assumed\nequipment:\n{entry}"
    read = read_lists({"equipment": ("equipment/equipment-list.yaml", text)})["equipment"]
    return read.model, read.findings


def test_a_lower_limit_at_or_above_0_c_is_no_design_temperature():
    model, findings = _read_equipment(
        "  - {id: eq_a, TagName: A-1, type: Tank, LowerLimitDesignTemperature: {value: 5, unit: Cel}}\n"
    )
    assert model.equipment[0].design_temperature_degc is None
    assert [(f.rule, f.key) for f in findings] == [
        (VALUE_RULE, "equipment.0.LowerLimitDesignTemperature")
    ]
    model, findings = _read_equipment(
        "  - {id: eq_a, TagName: A-1, type: Tank, LowerLimitDesignTemperature: {value: -40, unit: Cel}}\n"
    )
    assert model.equipment[0].design_temperature_degc == -40 and not findings


def test_a_special_item_on_an_unknown_line_is_reported(lists: Path):
    _migrate(lists)
    data = _shared_data(lists, "piping/special-items.yaml")
    data["special_items"][0]["line"] = "ln_typo"
    models, findings = _read_edited(lists, "piping/special-items.yaml", data)
    assert models["piping_items"]["piping_items"][0]["line"] is None
    assert [(f.rule, f.key) for f in findings] == [(VALUE_RULE, "special_items.0.line")]


def test_an_x_cheme_that_no_longer_fits_loses_the_item_s_values_not_the_list(lists: Path):
    _migrate(lists)
    data = _shared_data(lists, "equipment/equipment-list.yaml")
    del data["equipment"][1]["dimensions"]  # C-201 keeps x-cheme {dimensions: {support: none}}
    data["equipment"][1]["x-cheme"] = {"dimensions": {"support": "none", "depth": 1}}
    models, findings = _read_edited(lists, "equipment/equipment-list.yaml", data)
    assert len(models["equipment"]["equipment"]) == 3  # the list is read
    assert models["equipment"]["equipment"][1]["dimensions"] is None
    assert [(f.rule, f.level, f.key) for f in findings] == [
        (VALUE_RULE, "warning", "equipment.1.x-cheme")
    ]


@pytest.mark.parametrize(
    "boundary", ["battery_limit", "atmosphere", "drain", "road_tanker", "utility_header"]
)
def test_a_described_boundary_reads_as_its_description(boundary):
    lines = (
        "schema: pac/line-list/0.2\nlines:\n"
        f"  - {{id: ln_1, LineNumber: L-1, from: {{boundary: {boundary}, description: BL (trains)}},"
        f" to: {{boundary: {boundary}}}}}\n"
    )
    read = read_lists({"lines": ("piping/line-list.yaml", lines)})["lines"]
    (line,) = read.model.lines
    bare = {
        "battery_limit": "BL",
        "atmosphere": "ATM",
        "drain": "DRAIN",
        "road_tanker": "TANKER",
        "utility_header": "utility header",
    }
    assert (line.from_, line.to) == ("BL (trains)", bare[boundary])
    assert not read.findings


def test_utility_header_reads_one_way_and_an_instrument_end_is_reported():
    lines = (
        "schema: pac/line-list/0.2\nlines:\n"
        "  - {id: ln_1, LineNumber: L-1, from: {boundary: utility_header}, to: utility_header}\n"
        "  - {id: ln_2, LineNumber: L-2, from: utility_header, to: in_x}\n"
    )
    instruments = "schema: pac/instrument-list/0.1\ninstruments:\n  - {id: in_x, tag: FT-1}\n"
    reads = read_lists(
        {
            "lines": ("piping/line-list.yaml", lines),
            "instruments": ("control/instrument-list.yaml", instruments),
        }
    )
    first, second = reads["lines"].model.lines
    assert first.from_ == first.to == "utility header"
    assert second.to == "FT-1"
    assert [f.key for f in reads["lines"].findings] == ["lines.1.to"]


@pytest.mark.parametrize("written", ["010", "0x1A", "1:30", "1_000"])
def test_a_quantity_not_written_as_a_plain_decimal_is_written_as_its_value(tmp_path, written):
    write(
        tmp_path,
        "equipment/equipment-list.yaml",
        f"equipment:\n  - {{tag: V-1, type: Tank, design_pressure_barg: {written}}}\n",
    )
    before = _dumps(tmp_path)
    assert not _migrate(tmp_path)
    data = _shared_data(tmp_path, "equipment/equipment-list.yaml")
    value = data["equipment"][0]["UpperLimitDesignPressure"]["value"]
    assert written not in (tmp_path / "equipment/equipment-list.yaml").read_text(encoding="utf-8")
    assert value == before["equipment"]["equipment"][0]["design_pressure_barg"]
    assert _dumps(tmp_path) == before


# ---- round 4 ------------------------------------------------------------------------------------


def test_a_byte_order_mark_hides_no_comment_and_is_not_written(tmp_path: Path):
    text = _migrated(
        tmp_path,
        "control/instrument-list.yaml",
        "﻿# basis D-001\ninstruments:\n  - {tag: PI-1}\n",
    )
    assert text.startswith("# basis D-001\nschema: pac/instrument-list/")


def test_a_shared_list_with_a_byte_order_mark_is_read_as_shared(tmp_path: Path):
    write(tmp_path, "plant.yaml", "name: BOM plant\n")
    path = tmp_path / "control/instrument-list.yaml"
    path.parent.mkdir(parents=True)
    path.write_text(
        "﻿schema: pac/instrument-list/0.1\ninstruments:\n  - {id: in_pi_1, tag: PI-1}\n",
        encoding="utf-8",
    )
    read = Workspace(tmp_path).read_lists(("instruments",))["instruments"]
    assert read.shared and not read.findings and read.model.instruments[0].tag == "PI-1"


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        (
            "---\n# after the document start\ninstruments:\n  - {tag: PI-1}\n",
            "# after the document start\n",
        ),
        (
            "schema: cheme/instruments/v1  # the schema line\ninstruments: []\n",
            "  # the schema line\n",
        ),
        ("instruments: []  # none yet\n", "instruments: []  # none yet\n"),
        ("instruments:  # the entries\n  - {tag: PI-1}\n", "instruments:  # the entries\n"),
        (
            "instruments:\n  - tag: PI-1\n    notes: |+  # on the indicator\n      text\n",
            "  # on the indicator\n",
        ),
        (
            "instruments:\n  - tag: PI-1\n    notes: first\n      second  # after the value\n",
            "  # after the value\n",
        ),
    ],
)
def test_a_comment_on_a_key_line_or_after_the_document_start_is_kept(tmp_path, text, kept):
    after = _migrated(tmp_path, "control/instrument-list.yaml", text)
    assert kept in after


def test_an_indentation_indicator_keeps_a_hash_line_text(tmp_path: Path):
    text = _migrated(
        tmp_path,
        "control/instrument-list.yaml",
        "instruments:\n  - tag: PI-1\n    notes: |2\n        deep first\n      # text, not a comment\n",
    )
    assert _all_comments(text) == collections.Counter()


def test_an_alias_does_not_repeat_its_anchor_s_comment(tmp_path: Path):
    text = _migrated(
        tmp_path,
        "equipment/equipment-list.yaml",
        "equipment:\n  - {tag: V-1, type: Tank, design_pressure_barg: &dp 7}  # the first\n"
        "  - tag: V-2\n    type: Tank\n    design_pressure_barg: *dp\n",
    )
    assert _all_comments(text) == collections.Counter({"the first": 1})


def test_a_comment_after_a_dimension_stays_with_the_dimensions(tmp_path: Path):
    text = _migrated(
        tmp_path,
        "equipment/equipment-list.yaml",
        "equipment:\n  - tag: E-1\n    type: Tank\n    dimensions:\n      diameter: 1\n"
        "      height: 2\n      # after the last dimension\n    notes: n\n",
    )
    assert "height: {value: 2, unit: m}\n      # after the last dimension\n" in text


def test_an_x_cheme_that_is_no_mapping_and_an_unknown_end_are_reported():
    lines = (
        "schema: pac/line-list/0.2\nlines:\n"
        "  - {id: ln_1, LineNumber: L-1, from: battery_limit, to: eq_zz, x-cheme: oops}\n"
    )
    read = read_lists({"lines": ("piping/line-list.yaml", lines)})["lines"]
    assert read.model.lines[0].to == ""  # an unknown id is not read
    assert sorted(f.key for f in read.findings) == ["lines.0.to", "lines.0.x-cheme"]


@pytest.mark.parametrize(
    ("edit", "found"),
    [
        (
            lambda t: t.replace("equipment:\n", "equipment:\n  # HAND NOTE: rerated\n", 1),
            "HAND NOTE",
        ),
        (
            lambda t: t.replace(
                "    TagName: V-101\n", "    TagName: V-101\n    TagName: V-101\n", 1
            ),
            "given twice",
        ),
    ],
)
def test_a_hand_comment_or_a_doubled_key_in_a_derived_copy_is_an_edit(lists: Path, edit, found):
    from chemeascode.project.pac_migration.adr0080 import equipment_document

    text = edit(equipment_document(lists)[0])
    write(lists, "pac/equipment-list.yaml", text)
    migration = plan_migration(lists)
    (error,) = [f for f in migration.findings if f.file == "pac/equipment-list.yaml"]
    assert error.level == "error" and found in error.message, error.message


# ---- round 5 ------------------------------------------------------------------------------------


def test_a_comment_above_the_key_after_an_indentless_list_stays_there(tmp_path: Path):
    """PyYAML's own style: a list's items at its key's column."""
    text = _migrated(
        tmp_path,
        "piping/line-list.yaml",
        "lines:\n- number: L-1\n  from: BL\n  segments:\n  - {number: S1, nominal_diameter: DN50}\n"
        "  # to: rerouted to the flare\n  to: ATM\n",
    )
    assert "    # to: rerouted to the flare\n    to: atmosphere\n" in text


@pytest.mark.parametrize(
    "source",
    [
        "equipment:\n  - {tag: V-1, type: &t Tank}\n  - tag: V-2\n    type: *t  # the same type\n",
        "equipment:\n  - tag: V-1\n    type: Tank\n    dimensions: &d {diameter: 1, height: 2}  # first\n"
        "  - tag: V-2\n    type: Tank\n    dimensions: *d  # the same size\n",
    ],
)
def test_a_comment_after_an_alias_is_kept_once(tmp_path: Path, source):
    text = _migrated(tmp_path, "equipment/equipment-list.yaml", source)
    assert _all_comments(text) == _all_comments(source)


def test_a_block_scalar_in_a_block_segment_keeps_its_comment_alone(tmp_path: Path):
    source = (
        "lines:\n  - number: L-1\n    from: BL\n    to: BL\n    segments:\n      - number: S1\n"
        "        notes: |  # on the indicator\n          text\n        nominal_diameter: DN25  # the size\n"
    )
    text = _migrated(tmp_path, "piping/line-list.yaml", source)
    assert _all_comments(text) == collections.Counter(
        {"notes: on the indicator": 1, "nominal_diameter: the size": 1}
    )


@pytest.mark.parametrize("prefix", ["!!str ", "&n "])
def test_an_indentation_indicator_after_a_tag_or_anchor_is_honoured(tmp_path: Path, prefix):
    text = _migrated(
        tmp_path,
        "control/instrument-list.yaml",
        f"instruments:\n  - tag: PI-1\n    notes: {prefix}|2\n        deep\n      # text\n",
    )
    assert _all_comments(text) == collections.Counter()


def test_a_comment_on_the_document_start_line_is_kept(tmp_path: Path):
    text = _migrated(
        tmp_path,
        "control/instrument-list.yaml",
        "--- # the header\ninstruments:\n  - {tag: PI-1}\n",
    )
    assert text.startswith("# the header\n")


def test_a_derived_copy_whose_comments_moved_is_an_edit(lists: Path):
    from chemeascode.project.pac_migration.adr0080 import equipment_document

    write(
        lists,
        "equipment/equipment-list.yaml",
        EQUIPMENT.replace("  - {tag: C-201", "  # the columns\n  - {tag: C-201", 1),
    )
    text = equipment_document(lists)[0]
    swapped = text.replace("# ---- the vessels", "# @@").replace(
        "# the columns", "# ---- the vessels"
    )
    write(lists, "pac/equipment-list.yaml", swapped.replace("# @@", "# the columns"))
    migration = plan_migration(lists)
    (error,) = [f for f in migration.findings if f.file == "pac/equipment-list.yaml"]
    assert error.level == "error" and "(moved)" in error.message, error.message


# ---- a diameter's face (2026-12-10-design-r6#1) ------------------------------------------------

VOLUME_SIZED = """
schema: cheme/equipment/v1
equipment:
  - tag: T-101
    type: Tank
    dimensions:
      diameter: 1.077  # the volume's
      height: 1.615
      head: flat
      support: none
      source: "cheme process stack: stack STK-A, duty D-A: 1470 L (working volume 1176 L with its margin)"
      assumed: true
      fingerprint: 31aa7fc71981aa4c
  - {tag: V-121, type: Vessel, dimensions: {diameter: 0.20, height: 0.60, head: ellipsoidal_2_1, support: none, assumed: true}}
"""


def _volume_sized(tmp_path: Path) -> Path:
    root = tmp_path / "plant"
    write(root, "plant.yaml", "name: Tanks\n")
    write(root, "equipment/equipment-list.yaml", VOLUME_SIZED)
    return root


def test_a_volume_s_diameter_is_no_outside_diameter(tmp_path: Path):
    """A diameter `cheme process stack` sized to hold a volume is an inside one: the shared
    list, whose one diameter is the outside one, does not get it; x-cheme keeps it and says
    which face it is. A diameter given otherwise is the outside one, as cheme's schema says."""
    from chemeascode.integrations.plant_formats import validate_list_text

    root = _volume_sized(tmp_path)
    before = _dumps(root)
    assert not _migrate(root)
    text = (root / "equipment/equipment-list.yaml").read_text(encoding="utf-8")
    t101, v121 = yaml.safe_load(text)["equipment"]
    assert "outside diameter" not in t101["dimensions"]
    assert t101["dimensions"]["height"] == {"value": 1.615, "unit": "m"}
    assert t101["x-cheme"] == {
        "dimensions": {
            "diameter": 1.077,
            "diameter_face": "inside",
            "support": "none",
            "fingerprint": "31aa7fc71981aa4c",
        }
    }
    assert "# dimensions.diameter: the volume's" in text  # its comment, on a line of its own
    assert v121["dimensions"]["outside diameter"] == {"value": 0.20, "unit": "m"}
    assert "diameter_face" not in str(v121.get("x-cheme"))
    data, problems = validate_list_text(text, "equipment/equipment-list.yaml")
    assert data is not None and not problems
    # the way back is exact
    assert _dumps(root) == before
    reads = Workspace(root).read_lists(("equipment",))
    assert not reads["equipment"].findings


def test_a_list_migrated_with_an_outside_diameter_reads_as_before(tmp_path: Path):
    """A list migrated before the face was told (the volume's diameter as `outside diameter`)
    reads as the one written now: the same diameter."""
    root = _volume_sized(tmp_path)
    before = _dumps(root)
    _migrate(root)
    path = root / "equipment/equipment-list.yaml"
    old = (
        path.read_text(encoding="utf-8")
        .replace(
            "      height: {value: 1.615, unit: m}\n",
            "      outside diameter: {value: 1.077, unit: m}\n      height: {value: 1.615, unit: m}\n",
        )
        .replace("diameter: 1.077, diameter_face: inside, ", "")
    )
    assert "outside diameter: {value: 1.077" in old and "diameter_face" not in old
    path.write_text(old, encoding="utf-8")
    assert _dumps(root) == before
    assert not Workspace(root).read_lists(("equipment",))["equipment"].findings


def test_a_diameter_face_that_is_no_face_is_reported():
    model, findings = _read_equipment(
        "  - {id: eq_t, TagName: T-1, type: Tank, dimensions: {height: {value: 2, unit: m}},"
        " x-cheme: {dimensions: {diameter: 1.5, diameter_face: middle}}}\n"
    )
    assert model.equipment[0].dimensions.diameter == 1.5
    assert [(f.rule, f.key) for f in findings] == [
        (VALUE_RULE, "equipment.0.x-cheme.dimensions.diameter_face")
    ]
    model, findings = _read_equipment(
        "  - {id: eq_t, TagName: T-1, type: Tank, dimensions: {height: {value: 2, unit: m}},"
        " x-cheme: {dimensions: {diameter: 1.5, diameter_face: inside}}}\n"
    )
    assert model.equipment[0].dimensions.diameter == 1.5 and not findings


def test_the_volume_sized_mark_is_the_stack_s():
    from chemeascode.domains.equipment.electrolyser_stack import STACK_MARK
    from chemeascode.integrations.shared_lists import VOLUME_SIZED, diameter_face

    assert VOLUME_SIZED == STACK_MARK
    assert diameter_face({"source": f"{STACK_MARK}: stack S, 10 L"}) == "inside"
    assert diameter_face({"source": "D-012"}) == "outside"
    assert diameter_face(None) == "outside"
