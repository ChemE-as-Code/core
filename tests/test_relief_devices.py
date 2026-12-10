"""Relief devices in the P&ID authoring API (ADR 0099): the DEXPI safety-valve, breather-valve
and rupture-disc classes, from ``cheme fragment valve`` through validate, the YAML notation and
the shared special-item list to the relief rule."""

# The special-item fixture copies one-line list entries as the process library writes them.
# ruff: noqa: E501

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from lxml import etree
from typer.testing import CliRunner

from chemeascode.domains.piping.authoring.fragment import (
    INLINE_PORTS,
    VALVE_SHAPES,
    FragmentError,
    make_fragment,
)
from chemeascode.domains.piping.authoring.shapes import BY_NAME, catalogue
from chemeascode.interfaces.cli import app
from chemeascode.templates.install import bundled_skills, init
from tests.conftest import git

runner = CliRunner()
EMPTY = Path(str(bundled_skills()["dexpi-xml"])) / "snippets" / "empty-sheet.xml"

#: The relief classes and the symbol each is drawn with.
RELIEF = {
    "SpringLoadedGlobeSafetyValve": "SAFETY_VALVE_SPRING_LOADED_SHAPE",
    "SpringLoadedAngleGlobeSafetyValve": "ANGLE_SAFETY_VALVE_SPRING_LOADED_SHAPE",
    "BreatherValve": "BREATHER_VALVE_SHAPE",
    "RuptureDisc": "RUPTURE_DISC_SHAPE",
}


def _objects(made, part: str) -> dict[str, etree._Element]:
    root = etree.fromstring(f"<x>{made.part(part).xml}</x>")
    return {e.get("id"): e for e in root.iter("Object")}


def _xy(element: etree._Element) -> tuple[float, float]:
    position = element.find("Data[@property='Position']")
    return (
        float(position.findtext(".//Data[@property='X']/Double")),
        float(position.findtext(".//Data[@property='Y']/Double")),
    )


def _placed(usage: etree._Element, x: float, y: float) -> tuple[float, float]:
    """Symbol point (x, y) at scale 1 where the ShapeUsage *usage* draws it on the sheet."""
    from chemeascode.domains.piping.authoring._xml import rotate

    ux, uy = _xy(usage)
    scale = float(usage.findtext("Data[@property='ScaleX']/Double"))
    rotation = float(usage.findtext("Data[@property='Rotation']/Double"))
    dx, dy = rotate(x * scale, y * scale, rotation)
    return ux + dx, uy + dy


def _shape9_ports() -> tuple[tuple[float, float], tuple[float, float]]:
    """The reference angle safety valve's inlet and outlet: the middles of its body's bottom
    and right edges, read from the template catalogue's geometry."""
    shape = catalogue()["ANGLE_SAFETY_VALVE_SPRING_LOADED_SHAPE"]
    body = next(shape.iter("Object"))  # the first PolyLine: both body triangles
    points = [
        (
            float(p.findtext("Data[@property='X']/Double")),
            float(p.findtext("Data[@property='Y']/Double")),
        )
        for p in body.iter("AggregatedDataValue")
        if p.get("type") == "Core/Diagram.Point"
    ]
    bottom = max(y for _, y in points)
    right = max(x for x, _ in points)
    low = [x for x, y in points if y == bottom]
    side = [y for x, y in points if x == right]
    return ((min(low) + max(low)) / 2, bottom), (right, (min(side) + max(side)) / 2)


# -- the fragment ---------------------------------------------------------------------------------


@pytest.mark.parametrize("cls", RELIEF)
def test_fragment_valve_makes_each_relief_class_with_its_symbol(cls: str):
    made = make_fragment("valve", "PSV1", valve_class=cls, dn="50", at="100,80", tag="PSV-1")
    conceptual = _objects(made, "CONCEPTUAL")["PSV1"]
    assert conceptual.get("type") == f"Plant/Piping.{cls}"
    # DEXPI gives a SafetyValveOrFitting no PipingComponentNumber: the tag is its PositionNumber
    assert conceptual.findtext("Data[@property='PositionNumber']/String") == "PSV-1"
    assert conceptual.find("Data[@property='PipingComponentNumber']") is None
    name, _ = VALVE_SHAPES[cls]
    assert name == RELIEF[cls]
    drawing = _objects(made, "DRAWING")
    usage = drawing["PSV1_SymbolShape"]
    shape_ref = usage.find("References[@property='Shape']").get("objects").lstrip("#")
    if name in BY_NAME:  # an added shape comes with the SHAPE part to paste
        shape = _objects(made, "SHAPE")[shape_ref]
        assert shape.findtext("Data[@property='Name']/String") == name
        ports = BY_NAME[name].ports
        inlet, outlet = (ports[0].x, ports[0].y), (ports[1].x, ports[1].y)
    else:  # the reference's angle safety valve, in every sheet
        assert shape_ref == "Shape9" and made.part("SHAPE") is None
        inlet, outlet = _shape9_ports()
    # the pipes end where the symbol's ends are drawn
    for node, port in (("PSV1_N1", inlet), ("PSV1_N2", outlet)):
        assert _xy(drawing[f"{node}_Position"]) == pytest.approx(_placed(usage, *port), abs=0.01)


def test_the_symbols_carry_their_iso_numbers_or_their_name():
    numbers = {
        name: catalogue()[name].findtext("Data[@property='SymbolRegistrationNumber']/String")
        for name in RELIEF.values()
    }
    assert numbers == {
        "SAFETY_VALVE_SPRING_LOADED_SHAPE": "ISO10628:2012-X2124-A",
        "ANGLE_SAFETY_VALVE_SPRING_LOADED_SHAPE": "ISO10628:2012-X2125-A",
        # drawn by cheme-as-code: no ISO number is checked, so none is given (ADR 0022)
        "BREATHER_VALVE_SHAPE": "BREATHER_VALVE_SHAPE",
        "RUPTURE_DISC_SHAPE": "ISO10628:2012-X8080-A",
    }


def test_a_straight_safety_valve_sits_on_the_pipe_with_its_spring_above():
    made = make_fragment(
        "valve", "PSV1", valve_class="SpringLoadedGlobeSafetyValve", dn="50", at="100,80"
    )
    drawing = _objects(made, "DRAWING")
    # both ends on the pipe through --at, the symbol moved up so its body sits there
    assert _xy(drawing["PSV1_N1_Position"])[1] == pytest.approx(80)
    assert _xy(drawing["PSV1_N2_Position"])[1] == pytest.approx(80)
    assert _xy(drawing["PSV1_SymbolShape"]) == pytest.approx((100, 80 - 2.78 * 0.4))
    # flowing down (--rotation 90) the ends stay on the vertical pipe
    made = make_fragment(
        "valve",
        "PSV1",
        valve_class="SpringLoadedGlobeSafetyValve",
        dn="50",
        at="100,80",
        rotation=90,
    )
    drawing = _objects(made, "DRAWING")
    assert _xy(drawing["PSV1_N1_Position"]) == pytest.approx((100, 80 - 4.44 * 0.4))
    assert _xy(drawing["PSV1_N2_Position"]) == pytest.approx((100, 80 + 4.44 * 0.4))


@pytest.mark.parametrize(
    ("rotation", "inlet", "outlet"), [(0, (100, 82), (102, 80)), (90, (98, 80), (100, 82))]
)
def test_an_angle_safety_valve_turns_the_flow_at_its_corner(rotation, inlet, outlet):
    made = make_fragment(
        "valve",
        "PSV1",
        valve_class="SpringLoadedAngleGlobeSafetyValve",
        dn="50",
        at="100,80",
        rotation=rotation,
    )
    drawing = _objects(made, "DRAWING")
    assert _xy(drawing["PSV1_N1_Position"]) == pytest.approx(inlet)
    assert _xy(drawing["PSV1_N2_Position"]) == pytest.approx(outlet)
    assert any("angle valve" in note for note in made.notes)


def test_an_angle_valve_cannot_sit_on_a_route_leg():
    from chemeascode.domains.piping.authoring import valve
    from chemeascode.domains.piping.authoring.sheet import AuthoringError

    with pytest.raises(AuthoringError, match="angle valve"):
        valve("PSV1", "SpringLoadedAngleGlobeSafetyValve")
    assert valve("PSV1", "SpringLoadedGlobeSafetyValve").cls == "SpringLoadedGlobeSafetyValve"


def test_inline_ports_match_the_library_symbol():
    shape = BY_NAME["SAFETY_VALVE_SPRING_LOADED_SHAPE"]
    inlet, outlet, anchor = INLINE_PORTS["SpringLoadedGlobeSafetyValve"]
    assert [(p.x, p.y) for p in shape.ports] == [inlet, outlet]
    assert anchor == ((inlet[0] + outlet[0]) / 2, (inlet[1] + outlet[1]) / 2)


def test_an_unknown_class_lists_the_relief_classes():
    with pytest.raises(FragmentError) as failure:
        make_fragment("valve", "V1", valve_class="PressureReliefValve", dn="50", at="1,1")
    assert "SpringLoadedGlobeSafetyValve" in str(failure.value)
    assert "BreatherValve" in str(failure.value)


def test_the_label_of_a_relief_device_is_a_safety_valve_label(plant: Path):
    from chemeascode.domains.piping.authoring.fragment import _label_class

    for cls in RELIEF:
        element = etree.fromstring(f'<Object id="X" type="Plant/Piping.{cls}"/>')
        assert _label_class(element, "PositionNumber") == "SafetyValveOrFittingLabel", cls
    element = etree.fromstring('<Object id="X" type="Plant/Piping.GlobeValve"/>')
    assert _label_class(element, "PipingComponentNumber") == "ValveLabel"


# -- a plant with the devices ---------------------------------------------------------------------


EQUIPMENT = """\
equipment:
  - {tag: T-1, type: Tank, sheet: P-01, design_pressure_barg: 2}
  - {tag: T-2, type: Tank, sheet: P-01, design_pressure_barg: 2}
"""
LINES = """\
lines:
  - {number: 50-VT-1, from: T-1, to: T-2, nominal_diameter: DN50, sheet: P-01}
  - {number: 50-VT-2, from: T-1, to: T-2, nominal_diameter: DN50, sheet: P-01}
  - {number: 50-VT-3, from: T-1, to: T-2, nominal_diameter: DN50, sheet: P-01}
"""
ITEMS = """\
piping_items:
  - {tag: PSV-1, type: SpringLoadedGlobeSafetyValve, line: 50-VT-1, sheet: P-01, set_pressure_barg: 3, relief_case: blocked outlet}
  - {tag: PVRV-1, type: BreatherValve, line: 50-VT-2, sheet: P-01, set_pressure_barg: 0.05, relief_case: pump-in and out-breathing}
  - {tag: PSE-1, type: RuptureDisc, line: 50-VT-3, sheet: P-01, set_pressure_barg: 1.8}
"""


@pytest.fixture
def relief_plant(tmp_path: Path, monkeypatch) -> Path:
    """A plant whose P-01 holds a spring-loaded safety valve, a breather valve and a rupture disc
    on three lines between two tanks, drawn with the authoring API, with the lists."""
    from chemeascode.domains.piping.authoring import Nozzle, Sheet, equipment, line, valve

    root = tmp_path / "plant"
    init(root, "Relief plant")
    git(root, "init", "-q", "-b", "main")
    monkeypatch.chdir(root)
    shutil.copy(EMPTY, root / "pid" / "P-01.xml")
    sheet = Sheet.load(root / "pid" / "P-01.xml")
    nozzles = [Nozzle(f"N{i}", (10, dy), 50) for i, dy in ((1, -20), (2, 0), (3, 20))]
    a = equipment(
        sheet, "Tank", "T-1", shape="VESSEL_WITH_DISHED_HEADS_SHAPE", at=(60, 100), nozzles=nozzles
    )
    nozzles = [Nozzle(f"N{i}", (-10, dy), 50) for i, dy in ((1, -20), (2, 0), (3, 20))]
    b = equipment(
        sheet, "Tank", "T-2", shape="VESSEL_WITH_DISHED_HEADS_SHAPE", at=(260, 100), nozzles=nozzles
    )
    devices = (
        ("PSV1", "SpringLoadedGlobeSafetyValve", "PSV-1"),
        ("PVRV1", "BreatherValve", "PVRV-1"),
        ("RD1", "RuptureDisc", "PSE-1"),
    )
    for i, (device, cls, tag) in enumerate(devices, 1):
        y = 80 + 20 * (i - 1)
        route = [a[f"N{i}"], valve(device, cls, at=(160, y), tag=tag), b[f"N{i}"]]
        line(sheet, f"50-VT-{i}", dn=50, route=route)
    sheet.save()
    (root / "equipment" / "equipment-list.yaml").write_text(
        EQUIPMENT, encoding="utf-8", newline="\n"
    )
    (root / "piping" / "line-list.yaml").write_text(LINES, encoding="utf-8", newline="\n")
    (root / "piping" / "special-items.yaml").write_text(ITEMS, encoding="utf-8", newline="\n")
    return root


def _findings(*args: str) -> list[dict]:
    result = runner.invoke(app, ["validate", "--json", *args])
    return json.loads(result.output)["findings"]


def test_validate_takes_the_drawn_relief_devices(relief_plant: Path):
    found = _findings()
    assert not [f for f in found if f["level"] == "error"], found
    # the special-item list matches what is drawn: type, line and tag
    assert not [f for f in found if f["rule"].startswith("cheme.piping-item")], found
    assert not [f for f in found if f["rule"].startswith("cheme.instrument")], found

    from pydexpi.loaders.public import load_xml_with_report

    from chemeascode.domains.piping.sheet_query import sheet_items

    model = load_xml_with_report((relief_plant / "pid" / "P-01.xml").read_bytes()).model
    drawn = {i.tag: i for i in sheet_items(model, "pid/P-01.xml") if i.kind == "piping"}
    assert {tag: drawn[tag].cls for tag in ("PSV-1", "PVRV-1", "PSE-1")} == {
        "PSV-1": "SpringLoadedGlobeSafetyValve",
        "PVRV-1": "BreatherValve",
        "PSE-1": "RuptureDisc",
    }
    assert all("SafetyValveOrFitting" in drawn[t].classes and drawn[t].connected for t in drawn)
    # an unlisted relief device is reported, whatever its class
    (relief_plant / "piping" / "special-items.yaml").write_text(
        "\n".join(ITEMS.splitlines()[:2]) + "\n", encoding="utf-8", newline="\n"
    )
    unlisted = sorted(
        f["ids"][0] for f in _findings() if f["rule"] == "cheme.piping-item-not-listed"
    )
    assert unlisted == ["PSE-1", "PVRV-1"]


def test_the_relief_devices_survive_the_yaml_notation(relief_plant: Path):
    from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

    from chemeascode.domains.piping import dexpi_io
    from chemeascode.domains.piping.yaml_sheets import export_sheet, import_sheet

    conversion = export_sheet(relief_plant / "pid" / "P-01.xml")
    assert conversion.faithful, conversion.differences
    model = dexpi_io.load_file(conversion.written[0], strict=True).model
    found = {
        type(o).__name__: o.positionNumber
        for o in get_all_instances_in_model(model)
        if type(o).__name__ in RELIEF
    }
    assert found == {
        "SpringLoadedGlobeSafetyValve": "PSV-1",
        "BreatherValve": "PVRV-1",
        "RuptureDisc": "PSE-1",
    }
    back = import_sheet(conversion.written[0], relief_plant / "back.xml")
    assert back.faithful, back.differences
    text = (relief_plant / "back.xml").read_text(encoding="utf-8")
    for cls in ("SpringLoadedGlobeSafetyValve", "BreatherValve", "RuptureDisc"):
        assert f'type="Plant/Piping.{cls}"' in text


def test_the_shared_special_item_list_publishes_the_dexpi_class(relief_plant: Path):
    import yaml

    from chemeascode.foundation.workspace import Workspace
    from chemeascode.project.pac_migration.lists import migrate_lists

    before = Workspace(relief_plant).parsed_lists(("piping_items",))["piping_items"]
    changes, findings, _ = migrate_lists(relief_plant)
    assert not findings
    for change in changes:
        if change.after is None:
            change.path.unlink()
        else:
            change.path.write_text(change.after, encoding="utf-8", newline="\n")
    shared = yaml.safe_load((relief_plant / "piping" / "special-items.yaml").read_text())
    assert shared["schema"] == "pac/special-item-list/0.1"
    assert {i["TagName"]: i["type"] for i in shared["special_items"]} == {
        "PSV-1": "SpringLoadedGlobeSafetyValve",
        "PVRV-1": "BreatherValve",
        "PSE-1": "RuptureDisc",
    }
    read = Workspace(relief_plant).read_lists(("piping_items",))["piping_items"]
    assert read.shared and not read.findings
    after = Workspace(relief_plant).parsed_lists(("piping_items",))["piping_items"]
    assert after.model_dump() == before.model_dump()
    # validate still matches the shared list against the sheet
    found = _findings()
    assert not [f for f in found if f["rule"].startswith("cheme.piping-item")], found


def test_the_relief_rule_sees_each_device(relief_plant: Path):
    # every device's line starts at T-1 (design 2 barg): those set above it are reported
    relief = {
        f["ids"][0]: f["level"] for f in _findings() if f["rule"] == "cheme.relief-set-pressure"
    }
    assert relief == {"PSV-1": "warning"}
    items = ITEMS.replace("set_pressure_barg: 0.05", "set_pressure_barg: 2.5").replace(
        "set_pressure_barg: 1.8", "set_pressure_barg: 2.2"
    )
    (relief_plant / "piping" / "special-items.yaml").write_text(
        items, encoding="utf-8", newline="\n"
    )
    relief = {f["ids"][0] for f in _findings() if f["rule"] == "cheme.relief-set-pressure"}
    assert relief == {"PSV-1", "PVRV-1", "PSE-1"}


def test_a_hazop_relief_safeguard_finds_the_devices_on_their_sheet(relief_plant: Path):
    from pydexpi.loaders.public import load_xml_with_report

    from chemeascode.domains.safety.hazop import plant_context
    from chemeascode.foundation.workspace import Workspace

    workspace = Workspace(relief_plant)
    model = load_xml_with_report((relief_plant / "pid" / "P-01.xml").read_bytes()).model
    parsed = workspace.parsed_lists(("equipment", "lines", "piping_items"))
    context = plant_context(workspace, {"pid/P-01.xml": (model, None)}, parsed)
    devices = {"PSV-1", "PVRV-1", "PSE-1"}
    assert devices <= context.tags
    assert devices <= context.sheet_tags["P-01"]


def test_the_render_draws_each_symbol(relief_plant: Path):
    result = runner.invoke(app, ["render", "pid/P-01.xml", "-o", "build/P-01.svg"])
    assert result.exit_code == 0, result.output
    svg = (relief_plant / "build" / "P-01.svg").read_text(encoding="utf-8")
    for device in ("PSV1", "PVRV1", "RD1"):
        assert device in svg, device


# -- where core tells a relief device by its class ----------------------------------------------


@pytest.mark.parametrize(
    "cls", ["SpringLoadedGlobeSafetyValve", "SpringLoadedAngleGlobeSafetyValve", "RuptureDisc"]
)
def test_a_safety_valve_class_is_a_safety_valve_in_the_layout(cls: str):
    from chemeascode.domains.spatial.pid_network import inline_kind

    assert inline_kind(cls) == "safety_valve"


@pytest.mark.parametrize(
    "cls", ["SpringLoadedGlobeSafetyValve", "SpringLoadedAngleGlobeSafetyValve", "BreatherValve"]
)
def test_a_relief_valve_counts_as_one_in_the_equipment_leak_estimate(cls: str):
    from chemeascode.domains.assessment.lca.emissions import _RELIEF

    assert _RELIEF.search(cls)
    assert not _RELIEF.search("CheckValve") and not _RELIEF.search("FlameArrestor")
