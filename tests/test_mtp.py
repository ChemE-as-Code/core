"""Module type packages: proposed from the control register, declared in ``control/mtp.yaml``,
written as the ``.mtp`` container, and checked against the plant (ADR 0117).

The plant is ``examples/control-mtp``: a caustic dosing module whose two sequences and two loops
support more than its declared interface exposes, which is the point of declaring it.
"""

import json
import shutil
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
import yaml
from typer.testing import CliRunner

from chemeascode.domains.control.mtp.propose import element_name, propose
from chemeascode.domains.control.mtp.schemas import ClassLibrary, ModuleTypePackages
from chemeascode.domains.control.mtp.writer import (
    UNSPECIFIED_UNIT,
    manifest,
    node_identifiers,
    referenced_libraries,
    write,
)
from chemeascode.foundation.workspace import Workspace
from chemeascode.interfaces.cli import app
from tests.conftest import git

runner = CliRunner()
EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "control-mtp"
CAEX = "{http://www.dke.de/CAEX}"


@pytest.fixture
def plant(tmp_path: Path, monkeypatch) -> Path:
    root = tmp_path / "dosing"
    shutil.copytree(EXAMPLE, root, ignore=shutil.ignore_patterns("build"))
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "test@example.org")
    git(root, "config", "user.name", "Test")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "example")
    monkeypatch.chdir(root)
    return root


def declared(root: Path) -> ModuleTypePackages:
    return ModuleTypePackages.model_validate(
        yaml.safe_load((root / "control" / "mtp.yaml").read_text(encoding="utf-8"))
    )


def parse(text: str) -> ET.Element:
    return ET.fromstring(text)


def hierarchy(root: ET.Element, name: str) -> ET.Element:
    found = [h for h in root.findall(f"{CAEX}InstanceHierarchy") if h.get("Name") == name]
    assert len(found) == 1, f"{name} is written once"
    return found[0]


def findings(prefix: str = "cheme.mtp") -> list[dict]:
    result = runner.invoke(app, ["validate", "--json"])
    report = json.loads(result.output)
    return [f for f in report["findings"] if f["rule"].startswith(prefix)]


# -- proposing -------------------------------------------------------------------------------


def test_propose_reads_the_control_register_and_writes_nothing(plant):
    before = (plant / "control" / "mtp.yaml").read_bytes()
    proposal = propose(Workspace(plant))
    assert (plant / "control" / "mtp.yaml").read_bytes() == before

    assert [module["id"] for module in proposal.typical] == ["dosing"]
    module = proposal.typical[0]
    # a service per sequence of the section, a process value per loop, alarms from both
    assert {service["id"] for service in module["services"]} == {"SEQDOSE", "SEQREFILL"}
    assert {value["id"] for value in module["process_values"]} == {"FT201", "LT202"}
    assert {alarm["id"] for alarm in module["alarms"]} == {"FT201FAL", "I01"}
    # every entry carries the evidence for it
    for entry in proposal.entries:
        assert entry.evidence
    assert any("SEQ-DOSE" in entry.evidence for entry in proposal.entries)
    # the parameter comes from the setpoint the sequence writes, with the loop's limits
    dose = next(s for s in module["services"] if s["id"] == "SEQDOSE")
    parameter = dose["procedures"][0]["parameters"][0]
    assert parameter["id"] == "FIC201"
    assert parameter["unit"] == "kg/h"
    assert (parameter["default"], parameter["minimum"], parameter["maximum"]) == (120, 0, 400)
    # the proposal says what the plant files cannot
    assert any("endpoint" in point for point in proposal.open_points)


def test_what_propose_prints_is_a_valid_declaration(plant):
    """A proposal a person can paste into control/mtp.yaml and have read."""
    from chemeascode.domains.control.mtp.propose import as_yaml

    text = as_yaml(propose(Workspace(plant)))
    model = ModuleTypePackages.model_validate(yaml.safe_load(text))
    assert [module.id for module in model.typical] == ["dosing"]
    assert [instance.typical for instance in model.instances] == ["dosing"]
    assert model.typical[0].services[0].procedures[0].parameters[0].unit == "kg/h"


def test_a_proposal_is_valid_even_when_the_loops_give_no_units(plant):
    """A loop whose targets carry no unit is common (cheme.control-unit says so), and the
    proposal must still be a declaration a person can paste in: MTP has a code for a unit that is
    not known yet (1998), so the value is written and reported, not refused."""
    from chemeascode.domains.control.mtp.propose import as_yaml

    loops = plant / "control" / "loops.yaml"
    loops.write_text(
        loops.read_text(encoding="utf-8").replace(", unit: kg/h", "").replace(", unit: '%'", ""),
        encoding="utf-8",
    )
    text = as_yaml(propose(Workspace(plant)))
    model = ModuleTypePackages.model_validate(yaml.safe_load(text))
    assert model.typical[0].process_values[0].unit is None
    # and the declaration in the repository says so, once it is there
    unit_findings = [
        f for f in findings() if f["rule"] == "cheme.mtp-incomplete" and "1998" in f["message"]
    ]
    assert not unit_findings, "the example's own values do carry units"


def test_a_value_without_a_unit_is_reported(plant):
    path = plant / "control" / "mtp.yaml"
    path.write_text(
        path.read_text(encoding="utf-8").replace("\n        unit: kg/h\n", "\n", 1),
        encoding="utf-8",
    )
    found = [f for f in findings() if "1998" in f["message"]]
    assert found and found[0]["rule"] == "cheme.mtp-incomplete"


def test_propose_says_why_there_is_nothing_to_propose(plant):
    (plant / "control" / "loops.yaml").unlink()
    (plant / "control" / "sequences.yaml").unlink()
    proposal = propose(Workspace(plant))
    assert "control/loops.yaml and control/sequences.yaml hold nothing" in proposal.empty
    assert not proposal.typical
    result = runner.invoke(app, ["mtp", "propose"])
    assert result.exit_code == 2


def test_element_names_are_for_the_receiver():
    assert element_name("FIC-4101") == "FIC4101"
    assert element_name("seq-ferment-start") == "SeqFermentStart"
    assert element_name("100-HB-8505")[0].isalpha()


# -- the declaration against the plant -------------------------------------------------------


def test_the_declared_interface_is_narrower_than_the_plant_and_that_is_an_info(plant):
    found = findings()
    difference = [f for f in found if f["rule"] == "cheme.mtp-difference"]
    assert len(difference) == 1
    assert "an interface may be narrower than the plant on purpose" in difference[0]["hint"]
    assert not [f for f in found if f["level"] == "error"]


def test_an_instance_of_an_undeclared_type_is_refused(plant):
    path = plant / "control" / "mtp.yaml"
    path.write_text(
        path.read_text(encoding="utf-8").replace("typical: dosing", "typical: fermenter"),
        encoding="utf-8",
    )
    found = [f for f in findings() if f["rule"] == "cheme.mtp-ref"]
    assert len(found) == 1
    assert found[0]["level"] == "error"
    assert "fermenter" in found[0]["message"]
    # and nothing is written for it
    result = runner.invoke(app, ["mtp", "build"])
    assert result.exit_code == 2


def test_a_from_that_names_nothing_is_reported(plant):
    path = plant / "control" / "mtp.yaml"
    path.write_text(
        path.read_text(encoding="utf-8").replace("{instrument: FT-201}", "{instrument: FT-999}"),
        encoding="utf-8",
    )
    found = [f for f in findings() if f["rule"] == "cheme.mtp-unknown"]
    assert len(found) == 1
    assert "FT-999" in found[0]["message"]
    assert found[0]["level"] == "warning"


def test_two_modules_may_not_address_one_node(plant):
    path = plant / "control" / "mtp.yaml"
    text = path.read_text(encoding="utf-8")
    second = """
  - id: DOSE-202
    typical: dosing
    equipment: [T-201, P-201]
    endpoint: opc.tcp://dose-202.example.invalid:4840
    namespace: urn:example:dose-201
    prefix: DOSE-201
"""
    path.write_text(text.replace("\nbasis:", f"{second}\nbasis:"), encoding="utf-8")
    found = [f for f in findings() if f["rule"] == "cheme.mtp-duplicate"]
    assert found and found[0]["level"] == "error"
    assert "would write one module's value into the other" in found[0]["message"]


def test_a_stale_basis_is_reported(plant):
    loops = plant / "control" / "loops.yaml"
    loops.write_text(loops.read_text(encoding="utf-8") + "# a later thought\n", encoding="utf-8")
    assert [f for f in findings() if f["rule"] == "cheme.mtp-stale"]


# -- node identifiers ------------------------------------------------------------------------


def test_node_identifiers_follow_the_convention_and_may_be_overridden(plant):
    model = declared(plant)
    module, instance = model.typical[0], model.instances[0]
    identifiers = node_identifiers(module, instance)
    assert identifiers["DoseFlow.V"] == "DOSE-201.DoseFlow.V"
    # the items that describe a value are static, so they have no node
    assert "DoseFlow.VSclMin" not in identifiers
    assert "DoseFlow.TagName" not in identifiers
    instance.items["DoseFlow.V"] = "Dosing.Flow.Actual"
    assert node_identifiers(module, instance)["DoseFlow.V"] == "Dosing.Flow.Actual"


def test_items_lists_every_identifier(plant):
    result = runner.invoke(app, ["mtp", "items"])
    assert result.exit_code == 0
    assert "DoseFlow.V: ns=urn:example:dose-201;s=DOSE-201.DoseFlow.V" in result.output
    assert "DoseRate.VExt" in result.output


# -- the written package ---------------------------------------------------------------------


def test_build_writes_the_container_the_standard_defines(plant):
    result = runner.invoke(app, ["mtp", "build"])
    assert result.exit_code == 0
    path = plant / "build" / "mtp" / "DOSE-201.mtp"
    assert path.is_file()
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        assert names == {"manifest.aml", "_rels/.rels", "[Content_Types].xml"}
        # the CAEX schema is a third-party document: we do not redistribute it, and we do not
        # point a relationship at a part that is not there
        rels = archive.read("_rels/.rels").decode()
        assert "CAEXSchema" not in rels
        assert "manifest.aml" in rels


def test_the_same_declaration_writes_the_same_bytes(plant):
    model = declared(plant)
    first = plant / "one.mtp"
    second = plant / "two.mtp"
    write(model.typical[0], model.instances[0], first, "1.0.0")
    write(model.typical[0], model.instances[0], second, "1.0.0")
    assert first.read_bytes() == second.read_bytes()


def test_the_manifest_carries_what_the_declaration_says(plant):
    model = declared(plant)
    text, notes = manifest(model.typical[0], model.instances[0], "1.0.0")
    # the one note is that the example places no class library, which it does not pretend to
    assert [name for name, _ in notes] == ["DOSE-201"]
    assert "class libraries" in notes[0][1]
    root = parse(text)
    assert root.get("SchemaVersion") == "3.0"

    assemblies = {
        element.get("Name"): element
        for element in hierarchy(root, "DataAssemblies").findall(f"{CAEX}InternalElement")
    }
    assert set(assemblies) == {
        "PeaInformationLabel",
        "DoseRate",
        "DoseMass",
        "DosedMass",
        "DoseFlow",
        "TankLevel",
    }
    # every assembly names its type and its tag: without either, a reader of the format stops
    for name, element in assemblies.items():
        assert element.get("RefBaseSystemUnitPath")
        tag = [a for a in element.findall(f"{CAEX}Attribute") if a.get("Name") == "TagName"]
        assert tag and tag[0].find(f"{CAEX}Value").text == name

    flow = assemblies["DoseFlow"]
    static = {
        a.get("Name"): a.find(f"{CAEX}DefaultValue").text
        for a in flow.findall(f"{CAEX}Attribute")
        if a.find(f"{CAEX}DefaultValue") is not None
    }
    assert static["VSclMin"] == "0.0"
    assert static["VSclMax"] == "400.0"
    assert static["VUnit"] == "1324"  # kg/h

    services = hierarchy(root, "Services").findall(f"{CAEX}InternalElement")
    assert [s.get("Name") for s in services] == ["Dose"]
    procedures = services[0].findall(f"{CAEX}InternalElement")
    assert [p.get("Name") for p in procedures] == ["ByMass"]
    attributes = {
        a.get("Name"): a.find(f"{CAEX}Value").text
        for a in procedures[0].findall(f"{CAEX}Attribute")
    }
    assert attributes["ProcedureID"] == "1"
    assert attributes["IsSelfCompleting"] == "true"
    children = {
        c.get("Name"): c.get("RefBaseSystemUnitPath")
        for c in procedures[0].findall(f"{CAEX}InternalElement")
    }
    assert children == {
        "DoseRate": "MTPServiceSUCLib/ServiceParameter/ProcedureParameter",
        "DoseMass": "MTPServiceSUCLib/ServiceParameter/ProcedureParameter",
        "DosedMass": "MTPServiceSUCLib/ReportValue",
    }


def test_every_running_value_is_bound_to_a_node_and_every_node_is_there(plant):
    model = declared(plant)
    text, _ = manifest(model.typical[0], model.instances[0], "1.0.0")
    root = parse(text)
    interfaces = {
        interface.get("ID"): interface
        for interface in root.iter(f"{CAEX}ExternalInterface")
        if interface.get("RefBaseClassPath") == "MTPServerAssemblyICLib/DataItem/OPCUAItem"
    }
    assert interfaces
    for interface in interfaces.values():
        names = {a.get("Name") for a in interface.findall(f"{CAEX}Attribute")}
        assert {"Identifier", "Namespace"} <= names, "both are read as present"
    # the identifiers of the declaration and the file are the same ones
    written = {
        next(
            a.find(f"{CAEX}Value").text
            for a in interface.findall(f"{CAEX}Attribute")
            if a.get("Name") == "Identifier"
        )
        for interface in interfaces.values()
    }
    assert written == set(node_identifiers(model.typical[0], model.instances[0]).values())
    # and every id-link in a data assembly points at one of them
    for element in hierarchy(root, "DataAssemblies").findall(f"{CAEX}InternalElement"):
        for attribute in element.findall(f"{CAEX}Attribute"):
            if attribute.get("RefAttributeType") != "MTPATLib/IDReferenceType/IDLinkAttributeType":
                continue
            value = attribute.find(f"{CAEX}Value")
            if value is not None and value.text:
                assert value.text in interfaces


def test_a_gauge_pressure_is_written_with_what_the_code_does_not_say(plant):
    """MTP's unit list has no gauge pressure. Writing the absolute code silently would be wrong
    by one atmosphere, so it is written with 'gauge' in the description and reported."""
    model = declared(plant)
    module = model.typical[0]
    module.process_values[0].unit = "bar(g)"
    text, notes = manifest(module, model.instances[0], "1.0.0")
    assert notes and notes[0][0] == "DoseFlow"
    assert "wrong reference" in notes[0][1]
    flow = next(
        element
        for element in hierarchy(parse(text), "DataAssemblies").findall(f"{CAEX}InternalElement")
        if element.get("Name") == "DoseFlow"
    )
    values = {
        a.get("Name"): a.find(f"{CAEX}Value").text
        for a in flow.findall(f"{CAEX}Attribute")
        if a.find(f"{CAEX}Value") is not None
    }
    assert values["VUnit"] == "1137"  # bar
    assert "gauge" in values["TagDescription"]


def test_a_unit_with_no_code_says_so(plant):
    model = declared(plant)
    module = model.typical[0]
    module.process_values[0].unit = "mg/L"
    text, notes = manifest(module, model.instances[0], "1.0.0")
    assert notes and str(UNSPECIFIED_UNIT) in notes[0][1]
    assert f"<Value>{UNSPECIFIED_UNIT}</Value>" in text


# -- class libraries -------------------------------------------------------------------------


def test_a_manifest_that_places_no_class_library_says_so(plant):
    model = declared(plant)
    assert model.class_libraries == [], "the example declares none on purpose"
    text, notes = manifest(model.typical[0], model.instances[0], "1.0.0")
    assert "<ExternalReference" not in text
    named = referenced_libraries(model.typical[0], model.instances[0])
    assert {"MTPServiceSUCLib", "MTPDataAssemblySUCLib", "MTPServerAssemblyICLib"} <= set(named)
    reported = [note for _, note in notes if "class libraries" in note]
    assert len(reported) == 1
    for alias in named:
        assert alias in reported[0], f"{alias} is named in the file and not in the note"


def test_a_declared_class_library_is_written_as_an_external_reference(plant):
    model = declared(plant)
    module, instance = model.typical[0], model.instances[0]
    libraries = [
        ClassLibrary(alias=alias, path=f"caex/{alias}.aml")
        for alias in referenced_libraries(module, instance)
    ]
    text, notes = manifest(module, instance, "1.0.0", libraries)
    root = parse(text)
    children = [child.tag.removeprefix(CAEX) for child in root]
    # CAEX orders them: the source document information, then the references, then the hierarchies
    assert children[0] == "SourceDocumentInformation"
    assert children.index("ExternalReference") < children.index("InstanceHierarchy")
    references = root.findall(f"{CAEX}ExternalReference")
    assert [reference.get("Alias") for reference in references] == [
        library.alias for library in libraries
    ]
    assert [reference.get("Path") for reference in references] == [
        library.path for library in libraries
    ]
    # CAEX gives ExternalReference a Path and an Alias, and no ID
    assert all(reference.get("ID") is None for reference in references)
    assert not [note for _, note in notes if "class libraries" in note]


def test_the_class_libraries_nobody_placed_are_reported(plant):
    reported = [f for f in findings() if f["rule"] == "cheme.mtp-classlib"]
    assert len(reported) == 1
    assert "MTPServiceSUCLib" in reported[0]["message"]
    assert "core#568" in reported[0]["hint"]


def test_placing_every_class_library_closes_the_finding(plant):
    model = declared(plant)
    aliases = referenced_libraries(model.typical[0], model.instances[0])
    path = plant / "control" / "mtp.yaml"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    document["class_libraries"] = [
        {"alias": alias, "path": f"caex/{alias}.aml"} for alias in aliases
    ]
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    assert not [f for f in findings() if f["rule"] == "cheme.mtp-classlib"]
    result = runner.invoke(app, ["mtp", "build"])
    assert result.exit_code == 0
    with zipfile.ZipFile(plant / "build" / "mtp" / "DOSE-201.mtp") as archive:
        written = archive.read("manifest.aml").decode()
    assert written.count("<ExternalReference") == len(aliases)


def test_a_class_library_without_a_place_is_refused():
    with pytest.raises(ValueError, match="path is empty"):
        ClassLibrary(alias="MTPServiceSUCLib", path="  ")


def test_one_class_library_alias_is_declared_once():
    with pytest.raises(ValueError, match="each class library alias once"):
        ModuleTypePackages.model_validate(
            {
                "class_libraries": [
                    {"alias": "MTPSUCLib", "path": "a.aml"},
                    {"alias": "MTPSUCLib", "path": "b.aml"},
                ]
            }
        )


def test_verify_without_the_extra_says_what_to_install(plant, monkeypatch):
    import builtins

    real = builtins.__import__

    def refuse(name, *args, **kwargs):
        if name.startswith("mtppy"):
            raise ImportError(name)
        return real(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", refuse)
    result = runner.invoke(app, ["mtp", "build", "--verify"])
    assert result.exit_code == 0
    assert "cheme-as-code[mtp]" in result.output


@pytest.mark.skipif(
    __import__("importlib.util", fromlist=["util"]).find_spec("mtppy") is None,
    reason="the mtp extra (MTPPy2.0, Python 3.13+) is not installed",
)
def test_mtppy_reads_what_we_write(plant):
    """The round trip that matters: the PNO reference implementation builds a PEA from our
    file, with the procedure, its parameters and its report value."""
    from mtppy.pea.data_assembly_factory import DataAssemblyFactory
    from mtppy.pea.service_factory import ServiceFactory
    from mtppy.utils.mtp_file_handling.mtp_reader.mtp_reader import MtpReader

    model = declared(plant)
    path = plant / "build" / "mtp" / "DOSE-201.mtp"
    write(model.typical[0], model.instances[0], path)
    reader = MtpReader(path)
    assemblies = DataAssemblyFactory.create_data_assemblies(reader.data_assemblies)
    assert set(assemblies) == set(reader.data_assemblies), "none is of a type it cannot build"
    ServiceFactory.initialize_factory()
    services = ServiceFactory.create_services(reader.services, assemblies)
    built = next(iter(services["Dose"].values()))
    procedures = built.procedures
    assert len(procedures) == 1
    procedure = next(iter(procedures.values()))
    assert set(procedure.procedure_parameters) == {"DoseRate", "DoseMass"}
    assert set(procedure.report_values) == {"DosedMass"}
    assert reader.alias_opcua_map["DoseFlow.V"] == ("ns=urn:example:dose-201;s=DOSE-201.DoseFlow.V")
