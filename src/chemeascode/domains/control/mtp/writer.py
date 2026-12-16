"""Write a Module Type Package from ``control/mtp.yaml`` (ADR 0117).

The output is the container the standard defines: a ZIP holding ``manifest.aml`` (CAEX 3.0, in
the namespace ``http://www.dke.de/CAEX``), ``_rels/.rels`` and ``[Content_Types].xml``. One file
per **instance**, because a module type package is written for a module.

Everything here is cheme-as-code's own code, written against the published format. The CAEX
schema is not put inside the container: it is a third-party document, and we do not redistribute
it; the relationship that would point at it is left out rather than pointing at nothing.

What goes in the file, and why in that shape:

- ``DataAssemblies``: one ``InternalElement`` per process value, service parameter and report
  value, of the MTP type that matches its kind. Each carries its ``TagName`` and the items of its
  type. An item that **describes** the value (``TagName``, ``TagDescription``, ``VUnit``,
  ``VSclMin``, ``VSclMax``, ``VMin``, ``VMax``, ``VState0``, ``VState1``) is written as a static
  ``DefaultValue``; every other item is a value that changes while the module runs, so it is
  bound to an OPC UA node.
- ``ServerAssemblies``: the module's endpoint and one ``ExternalInterface`` of class
  ``MTPServerAssemblyICLib/DataItem/OPCUAItem`` per bound item, carrying its node ``Identifier``
  and ``Namespace``. A data assembly's item references it by that interface's ``ID``, which is
  how an MTP ties a value to a node.
- ``Services``: a ``Service`` per declared service, a ``Procedure`` under it per procedure, and
  under each procedure a ``ProcedureParameter`` and a ``ReportValue`` per declared one -- each
  named exactly as its data assembly, which is how they are tied together.
- ``ModuleTypePackage``: the package element with the type's version and its aspect references.
- ``ProcessValues``, ``Alarms``, ``Texts``: the standard's hierarchies for what the module
  publishes outside a service. ``Pictures`` is written empty: core draws no HMI.
- ``ExternalReference``: one per class library the declaration names, which is how the file says
  where its class paths resolve without carrying the standard's class model (core#568). A library
  the manifest references and nobody declared is reported, not guessed: the paths stay as they
  are, and a reader that looks the classes up finds nothing.

Node identifiers follow ``<prefix>.<element>.<item>`` -- the convention MTP tooling reads, with
the prefix of the instance (its id unless it says otherwise). An instance may override single
identifiers under ``items:``.

The file is written from the declaration alone, and the same declaration always gives the same
bytes: the ids are derived from the instance and the element path, never generated at random.
Only the cheme-as-code version in ``SourceDocumentInformation`` changes between releases.

Unit codes are the MTP unit identifiers of VDI/VDE/NAMUR 2658 (the enumeration MTPPy2.0 0.5.1
implements, read on 2026-12-16). Only the units cheme-as-code's documents use are mapped here,
each written out in our own form; a unit with no code is written as 1998, "not known during
configuration", and reported.
"""

from __future__ import annotations

import uuid
import zipfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

#: The CAEX namespace an MTP manifest lives in.
CAEX = "http://www.dke.de/CAEX"
#: The CAEX class model the manifest follows.
SCHEMA_VERSION = "3.0"
#: The namespace the deterministic element ids are derived in.
IDS = uuid.uuid5(uuid.NAMESPACE_URL, "https://chemeascode.org/mtp/v1")
#: MTP's code for a unit that is not known when the package is written.
UNSPECIFIED_UNIT = 1998
#: The CAEX attributes whose value begins with the alias of a class library.
CLASS_REFERENCES = (
    "RefBaseSystemUnitPath",
    "RefBaseClassPath",
    "RefRoleClassPath",
    "RefAttributeType",
)

#: The MTP unit identifier of each unit cheme-as-code writes (VDI/VDE/NAMUR 2658).
UNIT_CODES = {
    "K": 1000,
    "degC": 1001,
    "°C": 1001,
    "m": 1010,
    "mm": 1013,
    "m3": 1034,
    "L": 1038,
    "s": 1054,
    "min": 1058,
    "h": 1059,
    "1/min": 1083,
    "rpm": 1085,
    "kg": 1088,
    "g": 1089,
    "t": 1092,
    "kg/m3": 1097,
    "g/L": 1105,
    "Pa": 1130,
    "kPa": 1133,
    "bar": 1137,
    "mbar": 1138,
    "MW": 1189,
    "kW": 1190,
    "kg/s": 1322,
    "kg/h": 1324,
    "t/h": 1328,
    "%": 1342,
    "m3/h": 1349,
    "L/h": 1353,
    "mol/L": 1399,
    "pH": 1422,
    "ppm": 1423,
}
#: Units cheme-as-code writes that the MTP list has no code for, with the code written instead
#: and what is lost by it. A gauge pressure written as its absolute code would be wrong by one
#: atmosphere, so the loss is reported (``cheme.mtp-unit``), not hidden.
UNIT_SUBSTITUTES = {
    "bar(g)": ("bar", "gauge"),
    "barg": ("bar", "gauge"),
    "mbar(g)": ("mbar", "gauge"),
    "bar(a)": ("bar", "absolute"),
    "bara": ("bar", "absolute"),
    "kPa(g)": ("kPa", "gauge"),
    "Pa(g)": ("Pa", "gauge"),
}

#: The MTP type of a process value or report value of each kind.
INDICATORS = {
    "analogue": "MTPDataAssemblySUCLib/DataAssembly/IndicatorElement/AnaView",
    "digital": "MTPDataAssemblySUCLib/DataAssembly/IndicatorElement/BinView",
    "string": "MTPDataAssemblySUCLib/DataAssembly/IndicatorElement/StringView",
}
#: The MTP type of a service parameter of each kind.
PARAMETERS = {
    "analogue": "MTPDataAssemblySUCLib/DataAssembly/ServiceElement/ParameterElement/AnaServParam",
    "digital": "MTPDataAssemblySUCLib/DataAssembly/ServiceElement/ParameterElement/BinServParam",
    "string": (
        "MTPDataAssemblySUCLib/DataAssembly/ServiceElement/ParameterElement/StringServParam"
    ),
}
#: The items of each MTP type, as the standard names them.
ITEMS = {
    INDICATORS["analogue"]: ("TagName", "TagDescription", "V", "VUnit", "VSclMin", "VSclMax"),
    INDICATORS["digital"]: ("TagName", "TagDescription", "V", "VState0", "VState1"),
    INDICATORS["string"]: ("TagName", "TagDescription", "V"),
    PARAMETERS["analogue"]: (
        "TagName",
        "TagDescription",
        "ApplyEn",
        "ApplyExt",
        "ApplyInt",
        "ApplyOp",
        "Sync",
        "VExt",
        "VFbk",
        "VInt",
        "VOp",
        "VOut",
        "VReq",
        "VMin",
        "VMax",
        "VSclMin",
        "VSclMax",
        "VUnit",
    ),
    PARAMETERS["digital"]: (
        "TagName",
        "TagDescription",
        "ApplyEn",
        "ApplyExt",
        "ApplyInt",
        "ApplyOp",
        "Sync",
        "VExt",
        "VFbk",
        "VInt",
        "VOp",
        "VOut",
        "VReq",
        "VState0",
        "VState1",
    ),
    PARAMETERS["string"]: (
        "TagName",
        "TagDescription",
        "ApplyEn",
        "ApplyExt",
        "ApplyInt",
        "ApplyOp",
        "Sync",
        "VExt",
        "VFbk",
        "VInt",
        "VOp",
        "VOut",
        "VReq",
    ),
}
#: The label every PEA carries: who made the module and what it is.
LABEL_TYPE = "MTPDataAssemblySUCLib/DataAssembly/PeaElement/PeaInformationLabel"
LABEL_ITEMS = (
    "TagName",
    "TagDescription",
    "AssetId",
    "ComponentName",
    "DeviceClass",
    "DeviceRevision",
    "HardwareRevision",
    "Manufacturer",
    "ManufacturerUri",
    "Model",
    "ProductCode",
    "ProductInstanceUri",
    "SerialNumber",
    "SoftwareRevision",
)
#: The items that describe a value instead of carrying one: static, never bound to a node.
DESCRIPTIVE = frozenset(
    {
        "TagName",
        "TagDescription",
        "VUnit",
        "VSclMin",
        "VSclMax",
        "VMin",
        "VMax",
        "VState0",
        "VState1",
    }
)
#: The class of an OPC UA item, and of the attribute type its identifier carries.
OPCUA_ITEM = "MTPServerAssemblyICLib/DataItem/OPCUAItem"
STRING_NODE_ID = "MTPServerAssemblyATLib/OPCUABaseNodeIDType/OPCUAStringNodeIDType"
ID_LINK = "MTPATLib/IDReferenceType/IDLinkAttributeType"
STATIC_VALUE = "MTPATLib/StaticValueAttributeType"
#: The AutomationML role every element of an MTP carries.
BASE_ROLE = "AutomationMLBaseRoleClassLib/AutomationMLBaseRole"
#: The container's own parts, by the relationship the AutomationML container defines.
ROOT_RELATIONSHIP = "http://schemas.automationml.org/container/relationship/RootDocument"


def _uuid(*key: str) -> str:
    """A stable id for *key*: the same declaration always writes the same file."""
    return str(uuid.uuid5(IDS, "/".join(key)))


def _unit_code(unit: str | None) -> tuple[int, str]:
    """The MTP unit identifier of *unit*, and what the code does not say about it."""
    if not unit:
        return UNSPECIFIED_UNIT, ""
    if unit in UNIT_CODES:
        return UNIT_CODES[unit], ""
    if unit in UNIT_SUBSTITUTES:
        base, lost = UNIT_SUBSTITUTES[unit]
        return UNIT_CODES[base], lost
    return UNSPECIFIED_UNIT, ""


def _text(value: Any) -> str:
    """*value* as the text an MTP carries: no whitespace, no line break (a reader does not
    strip, so a value with either would arrive changed)."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value).strip().replace("\n", " ")


def elements(module: Any) -> list[tuple[str, str, Any]]:
    """Every data assembly *module* declares, as ``(name, mtp type, the declaration)``."""
    out: list[tuple[str, str, Any]] = []
    for value in module.process_values:
        out.append((value.id, INDICATORS[value.kind], value))
    for service in module.services:
        for procedure in service.procedures:
            for parameter in procedure.parameters:
                out.append((parameter.id, PARAMETERS[parameter.kind], parameter))
            for report in procedure.reports:
                out.append((report.id, INDICATORS[report.kind], report))
    return out


def node_identifiers(module: Any, instance: Any) -> dict[str, str]:
    """The OPC UA node identifier of every bound item of *instance*, by ``<element>.<item>``.

    ``<prefix>.<element>.<item>``, the prefix being the instance's (its id unless it declares
    one), unless the instance overrides the identifier under ``items:``."""
    prefix = instance.prefix or instance.id
    out: dict[str, str] = {}
    for name, mtp_type, _ in elements(module):
        for item in ITEMS[mtp_type]:
            if item in DESCRIPTIVE:
                continue
            alias = f"{name}.{item}"
            out[alias] = instance.items.get(alias, f"{prefix}.{alias}")
    return out


class _Manifest:
    """One module's manifest, built element by element."""

    def __init__(
        self, module: Any, instance: Any, version: str, libraries: Sequence[Any] = ()
    ) -> None:
        self.module = module
        self.instance = instance
        self.version = version
        self.libraries = list(libraries)
        #: What the file does not say as well as it should, for the caller to report.
        self.notes: list[tuple[str, str]] = []
        self.root = ET.Element(
            "CAEXFile",
            {
                "xmlns": CAEX,
                "SchemaVersion": SCHEMA_VERSION,
                "FileName": "manifest.aml",
            },
        )
        information = ET.SubElement(self.root, "SourceDocumentInformation")
        information.set("OriginName", "cheme-as-code")
        information.set("OriginID", _uuid("origin"))
        information.set("OriginVersion", version)
        information.set("OriginVendor", "cheme-as-code")
        # CAEX orders the file's children: the external references come after the source
        # document information and before the instance hierarchies.
        for library in self.libraries:
            reference = ET.SubElement(self.root, "ExternalReference")
            reference.set("Path", library.path)
            reference.set("Alias", library.alias)
        self.hierarchies = {
            name: self._hierarchy(name)
            for name in (
                "ModuleTypePackage",
                "DataAssemblies",
                "ServerAssemblies",
                "Pictures",
                "ProcessValues",
                "Services",
                "Texts",
                "Alarms",
            )
        }
        #: The ExternalInterface id of each bound item, by ``<element>.<item>``.
        self.bound: dict[str, str] = {}

    # -- building blocks ---------------------------------------------------------------------

    def _hierarchy(self, name: str) -> ET.Element:
        element = ET.SubElement(self.root, "InstanceHierarchy")
        element.set("Name", name)
        element.set("ID", _uuid(self.instance.id, "hierarchy", name))
        return element

    def _internal(self, parent: ET.Element, name: str, mtp_type: str, *key: str) -> ET.Element:
        element = ET.SubElement(parent, "InternalElement")
        element.set("Name", name)
        element.set("ID", _uuid(self.instance.id, *key or (name,)))
        element.set("RefBaseSystemUnitPath", mtp_type)
        return element

    @staticmethod
    def _attribute(
        parent: ET.Element,
        name: str,
        value: Any = None,
        *,
        default: Any = None,
        data_type: str = "xs:string",
        attribute_type: str = "",
    ) -> ET.Element:
        attribute = ET.SubElement(parent, "Attribute")
        attribute.set("Name", name)
        attribute.set("AttributeDataType", data_type)
        if attribute_type:
            attribute.set("RefAttributeType", attribute_type)
        if default is not None:
            ET.SubElement(attribute, "DefaultValue").text = _text(default)
        if value is not None:
            ET.SubElement(attribute, "Value").text = _text(value)
        return attribute

    @staticmethod
    def _role(parent: ET.Element) -> None:
        ET.SubElement(parent, "RoleRequirements").set("RefBaseRoleClassPath", BASE_ROLE)

    # -- the hierarchies ---------------------------------------------------------------------

    def build(self) -> _Manifest:
        self._server_assembly()
        self._label()
        for name, mtp_type, declaration in elements(self.module):
            self._data_assembly(name, mtp_type, declaration)
        self._services()
        self._process_values()
        self._alarms()
        self._module_type_package()
        self._class_library_note()
        return self

    def _class_library_note(self) -> None:
        """Report the class libraries the manifest names and nobody said where to find."""
        declared = {library.alias for library in self.libraries}
        missing = sorted(_referenced(self.root) - declared)
        if missing:
            self.notes.append(
                (
                    self.instance.id,
                    f"the manifest names {len(missing)} class libraries without saying where they "
                    f"are ({', '.join(missing)}): a reader that resolves a class path against the "
                    "document's libraries finds none of them, so the file is readable by a reader "
                    "that takes the paths as text and by no other. Declare class_libraries: in "
                    "control/mtp.yaml with the path of each; the class model itself belongs to the "
                    "standard and is not copied into the package",
                )
            )

    def _server_assembly(self) -> None:
        """The module's endpoint, and an OPC UA item per bound item of every data assembly."""
        server = self._internal(
            self.hierarchies["ServerAssemblies"],
            "OPCUAServer",
            "MTPServerAssemblySUCLib/ServerAssembly/OPCUAServer",
            "server",
        )
        self._attribute(server, "Endpoint", self.instance.endpoint)
        identifiers = node_identifiers(self.module, self.instance)
        for alias, identifier in identifiers.items():
            interface = ET.SubElement(server, "ExternalInterface")
            reference = _uuid(self.instance.id, "item", alias)
            interface.set("Name", identifier)
            interface.set("ID", reference)
            interface.set("RefBaseClassPath", OPCUA_ITEM)
            self._attribute(interface, "Identifier", identifier, attribute_type=STRING_NODE_ID)
            # The namespace URI is written even when empty: a reader of the format takes both
            # attributes to be there, and an empty one says "not commissioned" rather than
            # "no namespace".
            self._attribute(interface, "Namespace", self.instance.namespace or "")
            self.bound[alias] = reference
        self._role(server)

    def _label(self) -> None:
        """The PEA's information label: who made the module and what it is. Every PEA has one,
        so it is written even when the declaration leaves the fields open."""
        attributes = dict(self.instance.attributes)
        label = self._internal(
            self.hierarchies["DataAssemblies"], "PeaInformationLabel", LABEL_TYPE, "label"
        )
        values = {
            "TagName": "PeaInformationLabel",
            "TagDescription": self.module.description or self.module.title,
            "ComponentName": self.instance.title or self.instance.id,
            "AssetId": self.instance.id,
            "Manufacturer": attributes.get("manufacturer", self.module.manufacturer),
            "Model": attributes.get("model", self.module.product),
            "ProductCode": attributes.get("product_code", self.module.product),
            "DeviceRevision": attributes.get("revision", self.module.revision),
            "SerialNumber": attributes.get("serial", ""),
            "SoftwareRevision": attributes.get("software", self.module.version),
        }
        for item in LABEL_ITEMS:
            self._attribute(
                label,
                item,
                values.get(item, ""),
                default=values.get(item, ""),
                attribute_type=STATIC_VALUE,
            )
        self._attribute(
            label,
            "RefID",
            _uuid(self.instance.id, "label"),
            attribute_type="MTPATLib/IDReferenceType/RefIDAttributeType",
        )
        self._role(label)

    def _data_assembly(self, name: str, mtp_type: str, declaration: Any) -> None:
        element = self._internal(
            self.hierarchies["DataAssemblies"], name, mtp_type, "assembly", name
        )
        unit = getattr(declaration, "unit", None)
        code, lost = _unit_code(unit)
        if lost:
            self.notes.append(
                (
                    name,
                    f"the MTP unit list has no code for {unit}, so {name} is written as "
                    f"{UNIT_SUBSTITUTES[unit][0]} ({code}) with '{lost}' in its description: an "
                    "orchestration layer reading the code alone reads the wrong reference. "
                    "Declare unit_code: if the receiving system has one",
                )
            )
        elif unit and code == UNSPECIFIED_UNIT:
            self.notes.append(
                (
                    name,
                    f"the MTP unit list has no code for {unit}, so {name} carries 1998 (not "
                    "known during configuration) and its unit only in its description",
                )
            )
        description = getattr(declaration, "title", "") or name
        if lost:
            description = f"{description} ({unit}, {lost})"
        elif unit and code == UNSPECIFIED_UNIT:
            description = f"{description} ({unit})"
        static: dict[str, Any] = {
            "TagName": name,
            "TagDescription": description,
            "VUnit": code,
            "VSclMin": getattr(declaration, "minimum", None),
            "VSclMax": getattr(declaration, "maximum", None),
            "VMin": getattr(declaration, "minimum", None),
            "VMax": getattr(declaration, "maximum", None),
            "VState0": "false",
            "VState1": "true",
        }
        for item in ITEMS[mtp_type]:
            if item in DESCRIPTIVE:
                value = static.get(item)
                self._attribute(
                    element,
                    item,
                    "" if value is None else value,
                    default="" if value is None else value,
                    attribute_type=STATIC_VALUE,
                )
                continue
            reference = self.bound.get(f"{name}.{item}")
            self._attribute(element, item, reference, attribute_type=ID_LINK)
        self._attribute(
            element,
            "RefID",
            _uuid(self.instance.id, "assembly", name),
            attribute_type="MTPATLib/IDReferenceType/RefIDAttributeType",
        )
        self._role(element)

    def _services(self) -> None:
        """A service element per service, its procedures under it, and under each procedure the
        parameters and report values, named as their data assemblies."""
        for service in self.module.services:
            element = self._internal(
                self.hierarchies["Services"],
                service.id,
                "MTPServiceSUCLib/Service",
                "service",
                service.id,
            )
            for number, procedure in enumerate(service.procedures, start=1):
                child = self._internal(
                    element,
                    procedure.id,
                    "MTPServiceSUCLib/Service/Procedure",
                    "procedure",
                    service.id,
                    procedure.id,
                )
                self._attribute(
                    child,
                    "IsSelfCompleting",
                    procedure.self_completing,
                    data_type="xs:boolean",
                )
                self._attribute(child, "ProcedureID", number, data_type="xs:unsignedInt")
                self._attribute(child, "IsDefault", procedure.default, data_type="xs:boolean")
                for parameter in procedure.parameters:
                    self._internal(
                        child,
                        parameter.id,
                        "MTPServiceSUCLib/ServiceParameter/ProcedureParameter",
                        "parameter",
                        service.id,
                        procedure.id,
                        parameter.id,
                    )
                for report in procedure.reports:
                    self._internal(
                        child,
                        report.id,
                        "MTPServiceSUCLib/ReportValue",
                        "report",
                        service.id,
                        procedure.id,
                        report.id,
                    )
                self._role(child)
            self._role(element)

    def _process_values(self) -> None:
        """What the module publishes or accepts outside a service, as the standard's
        ``ProcessValueIn`` and ``ProcessValueOut``, each referring to its data assembly."""
        for value in self.module.process_values:
            kind = "ProcessValueIn" if value.direction == "in" else "ProcessValueOut"
            element = self._internal(
                self.hierarchies["ProcessValues"],
                value.id,
                f"MTPProcessValueSUCLib/ProcessValue/{kind}",
                "process-value",
                value.id,
            )
            self._attribute(
                element,
                "RefID",
                _uuid(self.instance.id, "assembly", value.id),
                attribute_type="MTPATLib/IDReferenceType/RefIDAttributeType",
            )
            self._role(element)

    def _alarms(self) -> None:
        """The module's alarms, each with the text the operator reads."""
        if not self.module.alarms:
            return
        group = self._internal(
            self.hierarchies["Alarms"],
            f"{self.instance.id}_AlarmGroup",
            "MTPAlarmSUCLib/AlarmGroup",
            "alarm-group",
        )
        for alarm in self.module.alarms:
            message = self._internal(
                self.hierarchies["Texts"],
                f"{alarm.id}_Message",
                "MTPTextSUCLib/TextDefinition/AlarmMessage",
                "text",
                alarm.id,
            )
            text = ET.SubElement(message, "InternalElement")
            text.set("Name", f"{alarm.id}_Text")
            text.set("ID", _uuid(self.instance.id, "text", alarm.id, "en"))
            text.set("RefBaseSystemUnitPath", "MTPTextSUCLib/TextDefinition/AlarmMessage/AlarmText")
            text.set("Text", alarm.text or alarm.title or alarm.id)
            self._role(message)
            element = self._internal(group, alarm.id, "MTPAlarmSUCLib/Alarm", "alarm", alarm.id)
            self._attribute(element, "AckRequired", "true", data_type="xs:boolean")
            if alarm.priority is not None:
                self._attribute(element, "Severity", alarm.priority, data_type="xs:unsignedInt")
            self._attribute(
                element,
                "MessageRef",
                _uuid(self.instance.id, "text", alarm.id),
                attribute_type="MTPTextATLib/TextRefAttributeType",
            )
            self._role(element)
        self._role(group)

    def _module_type_package(self) -> None:
        """The package element: the type's version, the label it points at, and one aspect
        reference per hierarchy, which is how an MTP names its own parts."""
        package = self._internal(
            self.hierarchies["ModuleTypePackage"],
            self.module.id,
            "MTPSUCLib/ModuleTypePackage",
            "package",
        )
        self._attribute(
            package,
            "Version",
            self.module.version or "0.0.1",
            attribute_type="MTPATLib/SemanticVersionAttributeType/ModuleTypePackageRevisionTyp",
        )
        self._attribute(
            package,
            "DeviceRevision",
            self.module.revision or self.module.version or "0.0.1",
            attribute_type="MTPATLib/SemanticVersionAttributeType/DeviceRevisionType",
        )
        self._attribute(package, "ManufacturerUri", self.module.manufacturer)
        self._attribute(package, "ProductCode", self.module.product)
        self._attribute(
            package,
            "PeaInformation",
            _uuid(self.instance.id, "label"),
            attribute_type=ID_LINK,
        )
        for name, mtp_type in (
            ("DataAssemblies", "MTPDataAssemblySUCLib/DataAssemblySet"),
            ("ServerAssemblies", "MTPServerAssemblySUCLib/ServerAssemblySet"),
            ("HMI", "MTPHMISUCLib/HMISet"),
            ("ProcessValues", "MTPProcessValueSUCLib/ProcessValueSet"),
            ("Services", "MTPServiceSUCLib/ServiceSet"),
            ("Texts", "MTPTextSUCLib/TextSet"),
            ("Alarms", "MTPAlarmSUCLib/AlarmSet"),
        ):
            element = self._internal(package, name, mtp_type, "aspect", name)
            interface = ET.SubElement(element, "ExternalInterface")
            interface.set("Name", name)
            interface.set("ID", _uuid(self.instance.id, "aspect-interface", name))
            interface.set("RefBaseClassPath", "MTPICLib/AspectSetReference")
            self._attribute(
                interface,
                "AspectRef",
                self.hierarchies["Pictures" if name == "HMI" else name].get("ID"),
                attribute_type="MTPATLib/IDReferenceType/AspectIDAttributeType",
            )
            self._role(element)
        self._role(package)

    def text(self) -> str:
        ET.indent(self.root, space="  ")
        return (
            '<?xml version="1.0" encoding="utf-8"?>\n'
            + ET.tostring(self.root, encoding="unicode")
            + "\n"
        )


def _referenced(root: ET.Element) -> set[str]:
    """The class library alias of every class path in *root*."""
    return {
        value.split("/")[0]
        for element in root.iter()
        for name in CLASS_REFERENCES
        if (value := element.get(name))
    }


def referenced_libraries(module: Any, instance: Any, libraries: Sequence[Any] = ()) -> list[str]:
    """The CAEX class libraries the manifest of *instance* names, alphabetically.

    Built, not guessed: which libraries a manifest names follows from what the module declares.
    """
    return sorted(_referenced(_Manifest(module, instance, "0", libraries).build().root))


def manifest(
    module: Any, instance: Any, version: str = "", libraries: Sequence[Any] = ()
) -> tuple[str, list[tuple[str, str]]]:
    """The ``manifest.aml`` of *instance* (a module of type *module*), and what it could not
    say as well as it should."""
    if version == "":
        from chemeascode.foundation.workspace import installed_version

        version = ".".join(str(part) for part in installed_version())
    built = _Manifest(module, instance, version, libraries).build()
    return built.text(), built.notes


def container_parts() -> dict[str, str]:
    """The container's own parts besides the manifest, as the AutomationML container defines
    them. The CAEX schema is not among them: it is a third-party document."""
    relationship_id = "R" + _uuid("relationship", "root").replace("-", "")[:16]
    return {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="aml" ContentType="model/vnd.automationml+xml"/>'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            "</Types>\n"
        ),
        "_rels/.rels": (
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Type="{ROOT_RELATIONSHIP}" Target="/manifest.aml" '
            f'Id="{relationship_id}"/>'
            "</Relationships>\n"
        ),
    }


def write(
    module: Any,
    instance: Any,
    path: Path,
    version: str = "",
    libraries: Sequence[Any] = (),
) -> list[tuple[str, str]]:
    """Write the module type package of *instance* to *path* (a ``.mtp``). Returns what the
    file could not say as well as it should."""
    content, notes = manifest(module, instance, version, libraries)
    path.parent.mkdir(parents=True, exist_ok=True)
    # A fixed timestamp for every entry: the same declaration writes the same bytes, so a build
    # that changes nothing shows as changing nothing.
    stamp = (2020, 1, 1, 0, 0, 0)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in {"manifest.aml": content, **container_parts()}.items():
            info = zipfile.ZipInfo(name, stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, text)
    return notes
