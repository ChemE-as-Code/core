"""The Aspen Plus worker: reads ``{"model": ..., "save": str|None, "details": bool}`` (JSON) on
stdin, builds the flowsheet in Aspen Plus through its COM automation interface, runs it, reads
the results back and prints the result (JSON, one line) in the shape of the DWSIM worker's
(:mod:`.dwsim_worker`).

Self-contained (standard library and pywin32 only): it runs in the Windows Python that
``CHEME_ASPEN_PYTHON`` names, never inside cheme-as-code, which does not import ``win32com``.
Aspen Plus is driven from this fresh process alone, as ai2aspen's executor does (the pattern
its MCP runs proved: COM in a plain subprocess, no apartment interference).

The node paths and the call order below are the ones verified on Aspen Plus V14 by ai2aspen
(2026-10-30 .. 2026-11-11); anything beyond them is marked
UNVERIFIED in a comment and is settled on the live install:

- order: ``Dispatch -> SuppressDialogs = 1 -> InitNew() -> Visible = False`` (the document
  must be initialised before any tree access: a fresh Dispatch answers "you must call InitNew
  or InitFromFile first"; ``InitFromFile2`` opens an existing file instead, which this worker
  does not — it builds a blank simulation);
- components: ``\\Data\\Components\\Specifications\\Input\\TYPE`` ``Elements.InsertRow(0, 0)``
  + ``SetLabel(0, 0, False, id)``, enumeration ``for el in node.Elements``;
- property method: ``\\Data\\Properties\\Specifications\\Input\\GBASEOPSET``;
- blocks: ``\\Data\\Blocks`` ``Elements.Add("name!TYPE")``; streams:
  ``\\Data\\Streams`` ``Elements.Add("name!MATERIAL")``;
- ports: ``\\Data\\Blocks\\<B>\\Ports\\<port>`` ``Elements.Add("<stream>")`` (the stream's
  source/destination follow by themselves);
- feed: ``\\Data\\Streams\\<S>\\Input\\TEMP\\MIXED`` (K), ``PRES\\MIXED`` (Pa),
  ``FLOW\\MIXED\\<component>`` (kmol/sec, the basis a new stream starts with);
- run: ``Engine.Reinit(4)``, ``Engine.Run2(1)``, poll ``Engine.IsRunning``; convergence:
  ``\\Data\\Results Summary\\Run-Status\\Output\\PER_ERROR`` == 0 and every block's
  ``AttributeValue(12)`` bit 1 (success);
- stream results: ``Output\\RES_TEMP`` (K), ``RES_PRES`` (Pa), ``RES_MASSFLOW`` (kg/sec),
  ``RES_MOLEFLOW`` (kmol/sec), ``MASSFLOW\\MIXED\\<c>``, ``MOLEFRAC\\MIXED\\<c>``;
- block results: ``Output\\QCALC`` (W), columns ``COND_DUTY``/``REB_DUTY`` (W), DSTWU
  ``MIN_REFLUX``, ``MIN_STAGES``, ``ACT_STAGES``, ``DISTIL_TEMP``, ``BOTTOM_TEMP``; RADFRAC
  profiles ``Output\\B_TEMP`` (per stage, K).

The tree's own units are the **SI** unit set (K, Pa, kg/sec, kmol/sec, W): the worker writes
and reads the model's own units (K, Pa, kg/s, kW) almost as they are and converts only the
molar flows. The unit set is written into ``\\Data\\Setup\\Global\\Input\\INSET`` when the
document is created — never assumed: a live V14 install read back MET as K/atm/kmol-hr,
METCBAR as degF/psia/lbmol-hr (a modified set) and refused METC/METBAR with a hang (probe,
2026-11-16). SI is the one whose UnitString for every node the worker touches matches the
model (temperature K, pressure N/sqm, duty Watt). The feeds' flows are written in kmol/sec
from the model's mass flow, mole fractions and the compounds' molar masses (``mw``, which
translate adds to an Aspen model's compounds).
"""

from __future__ import annotations

import contextlib
import json
import math
import re
import sys
import time
from typing import Any

#: Aspen Plus V14's document ProgID (ai2aspen aspen_link.py, registry-verified).
PROG_ID = "Apwn.Document.40.0"
#: The unit set the worker puts into a new document and then relies on: K, Pa, kg/sec,
#: kmol/sec, Watt (its UnitStrings, read from a live V14; see the module docstring).
UNIT_SET = "SI"
#: kW -> W (the tree's duty unit under SI: a heater's QCALC, a column's COND_DUTY and a
#: multi-stream exchanger's VALUE all read/write Watt, probe 2026-11-16).
KW_TO_W = 1000.0
#: kW -> kcal/hr: only HEATX's VALUE, which is in Aspen *base* units (degC, kcal/hr) and
#: ignores the document's unit set (live-verified on V14).
KW_TO_KCAL_H = 860.42065
#: A first guess of a column product's mean molar mass (kg/kmol) when its flow is given by
#: mass: the RadFrac rate slots are kmol/sec, so the mass target is divided by this until the
#: solved product corrects it (:func:`_column_mass_specs`).
MW_GUESS = 50.0
#: The first guess of an isothermal reactor's temperature (K) when the model states none; it
#: is replaced by the inlet's solved temperature after the first run (_isothermal_reactors).
ISOTHERMAL_GUESS_K = 298.15
#: One engine run's wall clock, in seconds (Run2 + IsRunning polling).
RUN_TIMEOUT = 900.0
#: Tear-loop iteration cap written to WEG_MAXIT/DIR_MAXIT (TOL 1e-6): hda-1's five tears need
#: 565 Wegstein passes; at 200 Aspen's $OLVER01 reported "EXCEEDED MAXIMUM NUMBER OF
#: ITERATIONS" while every unit block had solved (probe 2026-11-18).
TEAR_MAXIT = 1000
#: Multi-stream exchanger: how many re-runs the free stream's energy closure may take.
BALANCE_PASSES = 6
#: Compressor trains: how often the stage pressure ratios may be redone from the solved inlet.
TRAIN_PASSES = 3

#: Model property package (simulation.yaml) -> the Aspen Plus property method GBASEOPSET takes.
#: The keys are simulation/backends.py ASPEN_PACKAGES (a test keeps the two in step).
PACKAGES = {
    "PENG-ROB": "PENG-ROB",
    "RK-SOAVE": "RK-SOAVE",
    "NRTL": "NRTL",
    "UNIQUAC": "UNIQUAC",
    "IDEAL": "IDEAL",
}

#: Model unit kind -> the Aspen block type ``Elements.Add("name!TYPE")`` takes. kinetic_pfr is
#: not here: cheme-as-code solves the bed and couples it as a conversion reactor
#: (domains/process/simulation/coupling; the model then carries conversion_reactor).
BLOCKS = {
    "heater": "HEATER",
    "cooler": "HEATER",
    "valve": "VALVE",
    "pump": "PUMP",
    "compressor": "COMPR",
    "expander": "COMPR",
    "mixer": "MIXER",
    "splitter": "FSPLIT",
    "flash": "FLASH2",
    "heat_exchanger": "HEATX",
    "shortcut_column": "DSTWU",
    "distillation_column": "RADFRAC",
    "component_separator": "SEP",
    "conversion_reactor": "RSTOIC",
    "equilibrium_reactor": "REQUIL",
    "gibbs_reactor": "RGIBBS",
}
#: The unit kinds a condensate outlet turns into a drain flash after the block (the DWSIM
#: worker's expansion mirrored).
CONDENSING = ("cooler", "compressor")
#: Model roles -> the first letter of the Aspen port they connect to (the material ports are
#: F(IN), V(OUT), L(OUT), D(OUT), B(OUT); a splitter's and mixer's are discovered by order).
ROLE_LETTER = {"vapor": "V", "liquid": "L", "bottoms": "B"}
#: A column's distillate is LD(OUT) (liquid, a total condenser) or VD(OUT) (vapour, a partial
#: one) - neither starts with the role's letter, so the column connects by its own matcher.
ROLE_PORT_PREFIXES = {
    "vapor": ("VD(", "V("),
    "liquid": ("L(",),
    "bottoms": ("B(",),
    "distillate": ("LD(", "VD(", "D("),
}
#: Ports whose names are energy or work ports, not material ports. The prefix may come
#: first (HS(IN), WS(OUT)) or last (CHS(IN), RHS(IN), CWD(OUT) on a DSTWU: the condenser and
#: reboiler heat streams), so both ends are matched.
ENERGY_PORT_PREFIXES = ("HS", "WS", "WD", "Q")
ENERGY_PORT_SUFFIXES = ("HS", "WS", "WD")
#: The reaction kinds the worker builds: RSTOIC conversions. REQUIL and RGIBBS need Aspen
#: reaction forms under \Data\Reactions, whose build is not settled yet; the worker says so
#: in a message rather than running a reactor without its reactions.
REACTORS = {
    "conversion": "conversion_reactor",
    "equilibrium": "equilibrium_reactor",
    "gibbs": "gibbs_reactor",
}


def _num(value: Any) -> float | None:
    """The float of a COM node value, or None (a node the engine has not filled)."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


class _Aspen:
    """One Aspen Plus document: the COM primitives, with the verified call order."""

    def __init__(self) -> None:
        import win32com.client

        # the order is the one ai2aspen verified: SuppressDialogs before anything else, the
        # document initialised before any tree access (a fresh Dispatch answers "you must
        # call InitNew or InitFromFile first" — the live install's own words)
        self.app = win32com.client.Dispatch(PROG_ID)
        self.app.SuppressDialogs = 1
        self.app.InitNew()
        self.app.Visible = False
        # every value the worker writes is SI (K, Pa, kmol/sec, W), and a fresh document
        # defaults to ENG, where the same numbers mean degF and psia: propylene entered as
        # "20" bar read as 20 psia and came in as vapour (probe, 2026-11-16). The unit set is
        # switched before anything is entered — and it must be one whose UnitStrings are the
        # units the module's conversions assume (see UNIT_SET).
        unit_set = self.find(r"\Data\Setup\Global\Input\INSET")
        if unit_set is not None:
            with contextlib.suppress(Exception):
                unit_set.Value = UNIT_SET

    def find(self, path: str) -> Any | None:
        try:
            return self.app.Tree.FindNode(path)
        except Exception:  # noqa: BLE001 - a missing node, not an error
            return None

    def read(self, path: str) -> Any | None:
        node = self.find(path)
        if node is None:
            return None
        try:
            return node.Value
        except Exception:  # noqa: BLE001
            return None

    def write(self, path: str, value: Any) -> tuple[bool, str]:
        node = self.find(path)
        if node is None:
            return False, f"node missing: {path}"
        try:
            node.Value = value
            return True, ""
        except Exception as failure:  # noqa: BLE001 - a COM error, reported per node
            return False, f"{type(failure).__name__}: {failure}"

    def write_new(self, path: str, value: Any) -> tuple[bool, str]:
        """Write one input node, creating the leaf with NewChild when it does not exist
        (ai2aspen's find-or-child for a new stream's TEMP/PRES/FLOW rows)."""
        node = self.find(path)
        if node is None:
            parent, _, leaf = path.rpartition("\\")
            node = self.find(parent)
            if node is not None:
                with contextlib.suppress(Exception):
                    node.NewChild(leaf)
                node = self.find(path)
        if node is None:
            return False, f"node missing: {path}"
        try:
            node.Value = value
            return True, ""
        except Exception as failure:  # noqa: BLE001
            return False, f"{type(failure).__name__}: {failure}"

    def try_tags(self, block: str, tags: tuple[str, ...], value: Any) -> tuple[str | None, str]:
        """Write *value* to the first tag of *tags* the block accepts; return the tag that
        took it, or (None, why). For the Input tags whose exact name is not settled yet (the
        UNVERIFIED candidates are tried in order and the live install decides)."""
        errors = []
        for tag in tags:
            ok, err = self.write(f"\\Data\\Blocks\\{block}\\Input\\{tag}", value)
            if ok:
                return tag, ""
            errors.append(err)
        return None, "; ".join(errors)

    def elements(self, path: str) -> list[str]:
        """The names of a named-dimension node's elements (the enumeration ai2aspen verified:
        ``for el in node.Elements``; Item(i) and FindNode("\\1") drop entries, do not use)."""
        node = self.find(path)
        if node is None:
            return []
        names = []
        for element in node.Elements:
            name = element.Name
            if name:
                names.append(str(name))
        return names

    def run(self, reinit: bool = True) -> dict[str, Any]:
        """Run2(1) and poll IsRunning; Reinit(4) clears the previous run's results first
        (ai2aspen's sequence, verified - but not on the first run of a fresh document,
        where it marks the blocks unsolved and incomplete: probe 4)."""
        engine = self.app.Engine
        started = time.time()
        if reinit:
            with contextlib.suppress(Exception):
                engine.Reinit(4)
        engine.Run2(1)
        timed_out = False
        while engine.IsRunning:
            if time.time() - started > RUN_TIMEOUT:
                with contextlib.suppress(Exception):
                    engine.Stop()
                timed_out = True
                break
            time.sleep(0.3)
        per_error = self.read(r"\Data\Results Summary\Run-Status\Output\PER_ERROR")
        return {
            "timed_out": timed_out,
            "per_error": None if per_error is None else int(per_error),
            "elapsed": round(time.time() - started, 2),
        }

    def block_status(self, block: str) -> int | None:
        """A block's HAP_COMPSTATUS (AttributeValue(12), ai2aspen verified: bit 1 success,
        bit 16 results-inputs incompatible)."""
        node = self.find(rf"\Data\Blocks\{block}")
        if node is None:
            return None
        try:
            return int(node.AttributeValue(12))
        except Exception:  # noqa: BLE001
            return None

    def save(self, path: str) -> None:
        """Save the document to *path* (.bkp). UNVERIFIED: SaveAs on the document; a failure
        lands in the result's ``save_error`` (the results stand without the file)."""
        self.app.SaveAs(path)

    def quit(self) -> None:
        with contextlib.suppress(Exception):
            self.app.Application.Quit()
        with contextlib.suppress(Exception):
            self.app.Quit()


# -- components ----------------------------------------------------------------------------------


def _component_names(model: dict[str, Any]) -> dict[str, str]:
    """Compound id -> the Aspen component id (a databank id such as WATER): the name the
    simulation.yaml ``components:`` map gives. Aspen's databank is not queryable over COM
    (there is no equivalent of DWSIM's AvailableCompounds), so a compound without a given name
    is an error naming the map to fill."""
    names: dict[str, str] = {}
    missing = []
    for compound in model["compounds"]:
        name = compound.get("name")
        if name:
            names[compound["id"]] = str(name)
        else:
            missing.append(f"{compound['id']} (CAS {compound.get('cas') or '?'})")
    if missing:
        raise LookupError(
            "compounds without an Aspen component id: "
            + "; ".join(missing)
            + " — give them under components: in process/simulation.yaml (the Aspen databank "
            "ids, e.g. WATER, NITROGEN, C2H6O-2); Aspen's databank cannot be looked up by CAS "
            "number over COM"
        )
    return names


def _add_components(aspen: _Aspen, names: dict[str, str], messages: list[str]) -> None:
    """Add the components: a row per id in the TYPE table, which the ANAME table mirrors (the
    InsertRow + SetLabel syntax ai2aspen verified on V14; Elements.Add is refused on the
    dimension tables). An id already present (a rerun in one document) is left alone.

    A name the databanks do not know is **accepted by the table** and leaves ANAME blank —
    and an unresolved component makes the engine refuse the whole flowsheet ("not solved"
    with no message on every block). The name is the formula or the chemical name as Aspen
    resolves it ("C7H8" or "TOLUENE", not the internal "C7H8-1" it displays), so every blank
    ANAME is reported here (probe, 2026-11-16)."""
    type_path = r"\Data\Components\Specifications\Input\TYPE"
    existing = set(aspen.elements(type_path))
    node = aspen.find(type_path)
    if node is None:
        raise LookupError(f"the component table is missing ({type_path})")
    for name in names.values():
        if name in existing:
            continue
        node.Elements.InsertRow(0, 0)
        try:
            node.Elements.SetLabel(0, 0, False, name)
        except Exception as failure:  # noqa: BLE001 - a label the table refuses
            # the component id must be shorter than 9 characters (the table's limit) and one
            # the databank resolves; a row without a label would abort the whole build
            messages.append(
                f"component {name!r} was not accepted by the component table "
                f"({type(failure).__name__}: {failure}); give an Aspen id of at most 8 "
                "characters under components: in process/simulation.yaml")
    aname = aspen.find(r"\Data\Components\Specifications\Input\ANAME")
    resolved: dict[str, Any] = {}
    if aname is not None:
        for element in aname.Elements:
            try:
                resolved[str(element.Name)] = element.Value
            except Exception:  # noqa: BLE001 - a node without a value
                continue
    for name in dict.fromkeys(names.values()):
        if not resolved.get(name):
            messages.append(
                f"component {name!r} is not in the Aspen databanks (its ANAME stays blank): "
                "the engine then refuses the whole flowsheet; give the formula or the "
                "chemical name as Aspen resolves it")


# -- ports ---------------------------------------------------------------------------------------


def _ports(aspen: _Aspen, block: str) -> list[str]:
    """The material ports of *block*: the names with (IN)/(OUT) that no energy prefix or
    suffix holds (a DSTWU's CHS/RHS/CWD are heat streams, not material)."""
    material = []
    for name in aspen.elements(rf"\Data\Blocks\{block}\Ports"):
        upper = name.upper()
        if "(IN)" not in upper and "(OUT)" not in upper:
            continue
        prefix = upper.split("(")[0]
        if prefix.startswith(ENERGY_PORT_PREFIXES) or prefix.endswith(ENERGY_PORT_SUFFIXES):
            continue
        material.append(name)
    return material


def _port_key(name: str) -> tuple[Any, ...]:
    """Ports of one side sorted by their number, then by name (IN1, IN2; S1, S2)."""
    numbers = re.findall(r"\d+", name)
    return (int(numbers[0]) if numbers else 0, name)


def _connect(aspen: _Aspen, block: str, port: str, stream: str, messages: list[str]) -> bool:
    """Attach *stream* to *block*'s *port* (the stream's source/destination follow by
    themselves). The mixer's IN<k> ports exist only as streams attach (UNVERIFIED): when the
    named port is missing, the block's first inlet port takes the stream."""
    node = aspen.find(rf"\Data\Blocks\{block}\Ports\{port}")
    if node is None:
        for candidate in _ports(aspen, block):
            if "(IN)" in candidate.upper():
                port, node = candidate, aspen.find(rf"\Data\Blocks\{block}\Ports\{candidate}")
                break
    if node is None:
        messages.append(f"{block}: no port {port} to connect {stream} to")
        return False
    try:
        node.Elements.Add(stream)
        return True
    except Exception as failure:  # noqa: BLE001
        messages.append(
            f"{block}.{port}: connecting {stream} failed: {type(failure).__name__}: {failure}"
        )
        return False


def _connect_exchanger(
    aspen: _Aspen, u: dict[str, Any], model: dict[str, Any], messages: list[str]
) -> None:
    """HEATX's sides: the hotter inlet goes to H(IN) and its product to H(OUT), the colder to
    C(IN)/C(OUT). The model does not say which stream is hot (DWSIM finds the hot side
    itself), so the feeds' temperatures decide; when either inlet is an intermediate stream
    its temperature is unknown before the solve, the inlets go in port order and a message
    says the side was not chosen (a HEATX whose hot side is wrong exchanges the wrong heat).
    """
    uid = u["id"]
    inlet_ports = [p for p in _ports(aspen, uid) if "(IN)" in p.upper()]
    outlet_ports = [p for p in _ports(aspen, uid) if "(OUT)" in p.upper()]
    hot_in = next((p for p in inlet_ports if p.upper().startswith("H(")), None)
    cold_in = next((p for p in inlet_ports if p.upper().startswith("C(")), None)
    hot_out = next((p for p in outlet_ports if p.upper().startswith("H(")), None)
    cold_out = next((p for p in outlet_ports if p.upper().startswith("C(")), None)
    if None in (hot_in, cold_in, hot_out, cold_out):
        for port, sid in zip(sorted(inlet_ports, key=_port_key), u["inlets"], strict=False):
            _connect(aspen, uid, port, sid, messages)
        for port, sid in zip(sorted(outlet_ports, key=_port_key), u["outlets"], strict=False):
            _connect(aspen, uid, port, sid, messages)
        return

    roles = list(u.get("inlet_roles") or [])
    if sorted(roles) == ["cold", "hot"]:
        # the flowsheet's own port names (hot_in/cold_in), carried by the model
        hot, cold = (
            (u["inlets"][0], u["inlets"][1])
            if roles[0] == "hot"
            else (u["inlets"][1], u["inlets"][0])
        )
        out_roles = list(u.get("outlet_roles") or [])
        if sorted(out_roles) == ["cold", "hot"]:
            hot_p, cold_p = (
                (u["outlets"][0], u["outlets"][1])
                if out_roles[0] == "hot"
                else (u["outlets"][1], u["outlets"][0])
            )
        else:
            hot_p, cold_p = u["outlets"][0], u["outlets"][1]
        _connect(aspen, uid, hot_in, hot, messages)
        _connect(aspen, uid, cold_in, cold, messages)
        _connect(aspen, uid, hot_out, hot_p, messages)
        _connect(aspen, uid, cold_out, cold_p, messages)
        return
    temperatures = {
        s["id"]: (s.get("feed") or {}).get("temperature_K") for s in model["streams"]
    }
    hot, cold = u["inlets"][0], u["inlets"][1]
    hot_t, cold_t = temperatures.get(hot), temperatures.get(cold)
    if hot_t is not None and cold_t is not None and cold_t > hot_t:
        hot, cold = cold, hot
    elif hot_t is None or cold_t is None:
        messages.append(
            f"{uid}: the hot side is not known before the solve (an inlet has no feed "
            "temperature); the inlets go in port order")
    _connect(aspen, uid, hot_in, hot, messages)
    _connect(aspen, uid, cold_in, cold, messages)
    _connect(aspen, uid, hot_out, u["outlets"][0], messages)
    _connect(aspen, uid, cold_out, u["outlets"][1], messages)


def _connect_by_roles(
    aspen: _Aspen, u: dict[str, Any], messages: list[str]
) -> None:
    """Connect a unit's outlets by their roles (the model's ``roles``, parallel to
    ``outlets``): the role's letter names the port (vapor->V(OUT), distillate->D(OUT),
    bottoms->B(OUT)); outlets without a role take the free ports in order."""
    uid = u["id"]
    outlet_ports = sorted(
        (p for p in _ports(aspen, uid) if "(OUT)" in p.upper()), key=_port_key
    )
    roles = list(u.get("roles") or [])
    if not roles and u["type"] == "flash":
        roles = ["vapor", "liquid"]  # the model's fixed order (translate's ROLES)
    elif not roles and u["type"] == "shortcut_column":
        roles = ["distillate", "bottoms"]
    taken: list[str] = []
    for sid, role in zip(u["outlets"], roles, strict=False):
        prefixes = ROLE_PORT_PREFIXES.get(role, (ROLE_LETTER.get(role, "?"),))
        port = next(
            (
                p
                for p in outlet_ports
                if p.upper().startswith(prefixes) and p not in taken
            ),
            None,
        )
        if port is None:
            port = _free(outlet_ports, taken)
        _connect(aspen, uid, port, sid, messages)
        taken.append(port)
    for sid in u["outlets"][len(roles):]:
        port = _free(outlet_ports, taken)
        _connect(aspen, uid, port, sid, messages)
        taken.append(port)


def _free(ports: list[str], taken: list[str]) -> str:
    for port in ports:
        if port not in taken:
            return port
    return ports[0] if ports else "?"


# -- the model's expansions into Aspen blocks ----------------------------------------------------

#: The context the expansions build: a multi-stream exchanger's heaters by exchanger id, a
#: compressor train's stages, coolers and drain flashes by compressor id.


class _Ids:
    """Internal block/stream names.

    Aspen takes an upper-case name; a **block** name is at most 8 characters and a stream
    takes more, so both are kept within 8 (probe, 2026-11-16: a lower-case stream name or a
    9-character block name is refused with "Unable create object" / "Invalid Block/Model/
    Library Specification"). The readable uid+suffix is used when it fits and is free; else a
    short uid prefix plus a counter, skipping names the model already uses.
    """

    def __init__(self, used: set[str]) -> None:
        self.used = {name.upper() for name in used}
        self.n = 0

    def _take(self, uid: str, suffix: str) -> str:
        readable = (uid + suffix).upper().replace("-", "")
        if len(readable) <= 8 and readable not in self.used:
            self.used.add(readable)
            return readable
        while True:
            self.n += 1
            name = f"{uid[:4].upper()}{self.n}"
            if len(name) > 8:
                name = f"{uid[:3].upper()}{self.n}"
            if name not in self.used:
                self.used.add(name)
                return name

    def block(self, uid: str, suffix: str) -> str:
        return self._take(uid, suffix)

    def stream(self, uid: str, suffix: str) -> str:
        return self._take(uid, suffix)


def _expand(
    model: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """The Aspen block list the model's units become, with the internal units and streams the
    expansions add: an inlet mixer per flash or heater with several inlets (FLASH2 and HEATER
    take one), a drain flash per cooler or compressor stage with a condensate outlet (HEATER
    has one material outlet), and one heater per multi-stream exchanger stream."""
    units: list[dict[str, Any]] = []
    streams: list[dict[str, Any]] = [dict(s) for s in model["streams"] if s["kind"] == "material"]
    ids = _Ids({u["id"] for u in model["units"]} | {s["id"] for s in model["streams"]})
    groups: dict[str, list[str]] = {}
    trains: dict[str, dict[str, Any]] = {}
    for u in model["units"]:
        kind, uid, spec = u["type"], u["id"], u["spec"]
        outlets = list(u["outlets"])
        if kind == "multi_stream_exchanger":
            heaters = []
            sides = spec.get("sides") or []
            for n, sid in enumerate(u["inlets"]):
                hid = ids.block(uid, f"H{n}")
                heaters.append(hid)
                # Each stream becomes a HEATER. Its own side's outlet temperature is the
                # specification; the one side without a temperature (cheme's free stream,
                # which closes the exchanger's energy balance) starts from a zero duty and
                # is overwritten by _balance_groups after the first run. An empty spec here
                # leaves the heater INPUT INCOMPLETE (2105410) and the whole flowsheet is
                # refused before any balance can be read (asu-1's E3101/E3102, 2026-11-23).
                side = sides[n] if n < len(sides) else {}
                unit_spec: dict[str, Any] = {
                    "pressure_drop_Pa": side.get("pressure_drop_Pa"),
                }
                if side.get("outlet_temperature_K") is not None:
                    unit_spec["outlet_temperature_K"] = side["outlet_temperature_K"]
                else:
                    unit_spec["duty_kW"] = 0.0  # initial guess; _balance_groups overwrites it
                units.append({
                    "id": hid, "type": "heater", "internal": True,
                    "inlets": [sid],
                    "outlets": [u["outlets"][n] if n < len(u["outlets"])
                                else ids.stream(hid, "OUT")],
                    "energies": {}, "spec": unit_spec,
                })
                if n >= len(u["outlets"]):
                    streams.append({"id": ids.stream(hid, "OUT"), "kind": "material",
                                    "internal": True})
            groups[uid] = heaters
            continue
        if kind == "compressor" and (int(spec.get("stages") or 1) > 1
                                     or spec.get("outlet_temperature_K") is not None):
            stages_n = max(int(spec.get("stages") or 1), 1)
            cooled = spec.get("outlet_temperature_K") is not None
            condensates = outlets[1:]  # one stream: every cooler's condensed liquid
            entries: list[dict[str, Any]] = []
            train: dict[str, Any] = {"stages": [], "coolers": [], "drains": []}
            per_cooler: list[str] = []
            previous = u["inlets"][0]
            for n in range(stages_n):
                last = n == stages_n - 1
                comp_id = ids.block(uid, f"C{n}")
                comp_out = (outlets[0] if (last and not cooled)
                            else ids.stream(uid, f"c{n}OUT"))
                entries.append({
                    "id": comp_id, "type": "compressor", "internal": True,
                    "inlets": [previous], "outlets": [comp_out],
                    "energies": {}, "spec": {
                        "outlet_pressure_Pa": spec.get("outlet_pressure_Pa"),
                        "efficiency": spec.get("efficiency"),
                        "_stage": n, "_stages": stages_n,
                    },
                })
                train["stages"].append(comp_id)
                if comp_out not in {s["id"] for s in streams}:
                    streams.append({"id": comp_out, "kind": "material", "internal": True})
                previous = comp_out
                if not cooled:
                    continue
                cooler_id = ids.block(uid, f"H{n}")
                cooler_out = outlets[0] if last else ids.stream(uid, f"line{n}")
                if condensates:
                    # the cooler's main line goes through a drain flash: its vapour outlet
                    # carries the line onward, its liquid one this cooler's condensate
                    cl = ids.stream(uid, f"cl{n}")
                    feed = ids.stream(cooler_id, "FEED")
                    drain_id = ids.block(uid, f"D{n}")
                    entries.append({
                        "id": cooler_id, "type": "cooler", "internal": True,
                        "inlets": [previous], "outlets": [feed],
                        "energies": {}, "spec": {
                            "outlet_temperature_K": spec.get("outlet_temperature_K"),
                            "pressure_drop_Pa": spec.get("pressure_drop_Pa"),
                        },
                    })
                    entries.append({
                        "id": drain_id, "type": "flash", "internal": True,
                        "inlets": [feed], "outlets": [cooler_out, cl],
                        "energies": {}, "spec": {},
                    })
                    streams.append({"id": feed, "kind": "material", "internal": True})
                    streams.append({"id": cl, "kind": "material", "internal": True})
                    # the drain's vapour outlet (the line onward) is internal unless it is the
                    # train's product: it must be created too, or both its connections fail
                    # ("requested an unavailable operation" on a stream that does not exist —
                    # asu-1's K1103/K1106, 2026-11-20)
                    if cooler_out not in {s["id"] for s in streams}:
                        streams.append({"id": cooler_out, "kind": "material",
                                        "internal": True})
                    per_cooler.append(cl)
                    train["drains"].append(drain_id)
                else:
                    entries.append({
                        "id": cooler_id, "type": "cooler", "internal": True,
                        "inlets": [previous], "outlets": [cooler_out],
                        "energies": {}, "spec": {
                            "outlet_temperature_K": spec.get("outlet_temperature_K"),
                            "pressure_drop_Pa": spec.get("pressure_drop_Pa"),
                        },
                    })
                    if cooler_out not in {s["id"] for s in streams} and not last:
                        streams.append({"id": cooler_out, "kind": "material", "internal": True})
                train["coolers"].append(cooler_id)
                previous = cooler_out
            if per_cooler:
                entries.append({
                    "id": ids.block(uid, "DRAINS"), "type": "mixer", "internal": True,
                    "inlets": per_cooler, "outlets": condensates,
                    "energies": {}, "spec": {},
                })
            units += entries
            trains[uid] = train
            continue
        if kind in ("flash", "heater") and len(u["inlets"]) > 1:
            mix_id = ids.block(uid, "IN")
            feed = ids.stream(mix_id, "FEED")
            units.append({
                "id": mix_id, "type": "mixer", "internal": True,
                "inlets": list(u["inlets"]), "outlets": [feed],
                "energies": {}, "spec": {},
            })
            streams.append({"id": feed, "kind": "material", "internal": True})
            u = {**u, "inlets": [feed]}
        if kind == "cooler" and len(outlets) > 1:
            drain_units, drain_streams = _cooler_with_drain({**u, "outlets": outlets}, ids)
            units += drain_units
            streams += drain_streams
            continue
        if kind == "equilibrium_reactor" and len(outlets) == 1:
            # Aspen's REQUIL is a two-product unit — V(OUT) and L(OUT) are both required — so a
            # single-outlet equilibrium reactor leaves L(OUT) dangling and the whole flowsheet
            # refuses to run (hda-1's R101B: "要求的端口 Outlet: L(OUT) 没有相连的流股",
            # 2026-11-17). Give it a companion product stream there: it stays empty when nothing
            # condenses and the REQUIL keeps cheme's reaction-set equilibrium (probe 2026-11-18,
            # minimal case: TOL and CH4 unchanged, only the declared reaction at equilibrium).
            # Mapping the unit to RGIBBS instead was wrong: unrestricted Gibbs minimises over
            # EVERY species (hda-1's R101B: +1232 kg/h biphenyl), and RGIBBS cannot limit the
            # reaction set — its Restrict-Eq page only offsets the equilibrium (approach
            # temperature / molar extent), and PROD_SPEC takes SYSTEM alone (probe 2026-11-18).
            companion = ids.stream(uid, "L")
            outlets = [outlets[0], companion]
            streams.append({"id": companion, "kind": "material", "internal": True})
            u = {**u, "outlets": outlets}
        units.append(u)
    return units, streams, {"groups": groups, "trains": trains}


def _cooler_with_drain(
    u: dict[str, Any], ids: _Ids
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(units, streams) a cooler with condensate outlets becomes: the cooler with one breaker
    stream out, then a drain flash whose vapour outlet is the main stream onward and whose
    liquid outlets are the condensates (the flash's outlets are the cooler's own, so nothing
    dangles)."""
    uid = u["id"]
    breaker = ids.stream(uid, "FEED")
    units = [
        {**u, "outlets": [breaker], "internal": True},
        {
            "id": ids.block(uid, "DRAIN"), "type": "flash", "internal": True,
            "inlets": [breaker],
            "outlets": list(u["outlets"]),
            "energies": {}, "spec": {},
        },
    ]
    streams = [{"id": breaker, "kind": "material", "internal": True}]
    return units, streams


# -- specifications ------------------------------------------------------------------------------


def _specify(
    aspen: _Aspen, u: dict[str, Any], messages: list[str], model: dict | None = None,
    notes: list[str] | None = None,
) -> None:
    """Write unit *u*'s spec into its block's Input nodes. The spec's values are the model's
    (Pa, K, kW, fractions); the tree takes bar, degC and cal/sec."""
    spec, kind, uid = u["spec"], u["type"], u["id"]

    def put(tags: tuple[str, ...], value: Any, what: str) -> None:
        tag, err = aspen.try_tags(uid, tags, value)
        if tag is None:
            messages.append(f"{uid}: {what} not written ({err})")

    if kind in ("compressor", "expander", "pump"):
        stage = spec.get("_stage")
        if stage is not None:
            # a train's stage: the *value* is the stage's ratio, written by _train_ratios from
            # the solved inlet after the first run. The spec kind and the machine model are
            # still needed here — without them the block is incomplete (status 2105410) and the
            # whole flowsheet refuses to run (hda-1's K102C0, 2026-11-17).
            put(("OPT_SPEC",), "PRES", "the outlet spec kind")
        else:
            target = spec.get("outlet_pressure_Pa")
            if target is not None:
                # the outlet spec kind must name the PRES value's meaning (the GUI sets
                # OPT_SPEC='PRES'; without it the block fails the input check)
                put(("OPT_SPEC",), "PRES", "the outlet spec kind")
                put(("PRES",), float(target), "outlet pressure")
            elif (spec.get("pressure_increase_Pa") is not None
                  or spec.get("pressure_drop_Pa") is not None):
                messages.append(
                    f"{uid}: pressure_increase/pressure_drop need the inlet pressure, which "
                    "only the run knows; give outlet_pressure with the aspen backend"
                )
        if kind == "pump":
            # a pump is not a turbomachine on this tree: it has PUMP_TYPE and EFF, no
            # TYPE/SEFF (the install's own P-1 carries exactly these; probe, 2026-11-16)
            put(("PUMP_TYPE",), "PUMP", "the pump model")
            if spec.get("efficiency") is not None:
                put(("EFF",), float(spec["efficiency"]), "efficiency")
            return
        if kind == "expander":
            tag, err = aspen.try_tags(uid, ("MODEL_TYPE",), "TURBINE")
            if tag is None:
                messages.append(f"{uid}: the turbine model type was not set ({err})")
        # the machine model the V14 form takes, for compressors and turbines alike (probe 22:
        # a turbine without TYPE set does not run); the symbol is upper case
        put(("TYPE",), "ISENTROPIC", "the machine model")
        if spec.get("efficiency") is not None:
            # the tree holds a fraction (the write refuses anything above 1)
            put(("SEFF", "ISEN_EFF", "PEFF"), float(spec["efficiency"]), "efficiency")
        return
    if kind in ("heater", "cooler"):
        if spec.get("outlet_temperature_K") is not None:
            put(("SPEC_OPT",), "TP", "the spec pair")
            put(("TEMP",), float(spec["outlet_temperature_K"]), "outlet temperature")
            # the pair's pressure: the inlet's less the drop, a guess the correction pass
            # refines from the solved inlet
            guess = _upstream_pressure(u, model or {"units": [], "streams": []}) or 1e5
            drop = float(spec.get("pressure_drop_Pa") or 0.0)
            put(("PRES",), guess - drop, "the outlet pressure guess")
        elif spec.get("duty_kW") is not None:
            duty = float(spec["duty_kW"]) * KW_TO_W
            # HEATER takes TP, PD, TD — 'DP' is not a symbol of this block ("DP不是一个有效值",
            # probe 2026-11-17): the pressure-and-duty pair is PD
            put(("SPEC_OPT",), "PD", "the spec pair")
            put(("DUTY",), duty if kind == "heater" else -duty, "duty")
            guess = _upstream_pressure(u, model or {"units": [], "streams": []}) or 1e5
            drop = float(spec.get("pressure_drop_Pa") or 0.0)
            put(("PRES",), guess - drop, "the outlet pressure guess")
        return
    if kind == "valve":
        if spec.get("outlet_pressure_Pa") is not None:
            put(("P_OUT",), float(spec["outlet_pressure_Pa"]), "outlet pressure")
        elif spec.get("pressure_drop_Pa") is not None:
            put(("P_DROP",), -float(spec["pressure_drop_Pa"]), "pressure drop")
        return
    if kind == "flash":
        if spec.get("temperature_K") is not None:
            put(("SPEC_OPT",), "TP", "the spec pair")
            put(("TEMP",), float(spec["temperature_K"]), "temperature")
            guess = _upstream_pressure(u, model or {"units": [], "streams": []}) or 1e5
            drop = float(spec.get("pressure_drop_Pa") or 0.0)
            if spec.get("pressure_Pa") is not None:
                put(("PRES",), float(spec["pressure_Pa"]), "pressure")
            else:
                # the TP pair needs a pressure: the inlet's less the drop
                put(("PRES",), guess - drop, "the outlet pressure guess")
        else:
            # no temperature: an adiabatic flash, which FLASH2 takes as 'PD' with a zero duty
            # (a flash with a pressure alone is an incomplete input: methanol-1's V101,
            # live 2026-11-16, starved the whole flowsheet)
            put(("SPEC_OPT",), "PD", "the spec pair")
            guess = _upstream_pressure(u, model or {"units": [], "streams": []}) or 1e5
            drop = float(spec.get("pressure_drop_Pa") or 0.0)
            target = spec.get("pressure_Pa")
            put(("PRES",), float(target) if target is not None else guess - drop,
                "the outlet pressure")
            put(("DUTY",), 0.0, "the adiabatic duty")
        return
    if kind == "mixer":
        # the form needs its model field touched before the engine will run the block
        # (probe 8); PRES 0 keeps the lowest inlet pressure, which is the model's semantics
        put(("MTYPE",), "INSTANTANEOUS", "the mixer model")
        return
    if kind == "splitter":
        # the fraction of every product but the last (Aspen: "for all streams except one,
        # outlet stream flow split specifications are allowed"; the last takes the remainder)
        fractions = spec.get("fractions") or []
        for n, sid in enumerate(u["outlets"][: len(u["outlets"]) - 1]):
            if n < len(fractions):
                put((f"FRAC\\{sid}",), float(fractions[n]), f"the fraction of {sid}")
        return
    if kind == "heat_exchanger":
        # HEATX takes its specification through SPEC (the token: T-HOT, T-COLD, DUTY, ...;
        # the install's own examples carry `PARAM SPEC = "T-HOT" VALUE = -200. <0> <0>
        # SPECUN = F`), SPECUN (a display unit) and VALUE. Under SI the temperature VALUE is
        # read in **K**: the cold outlet written as 140 (degC) is refused with "INVALID COLD
        # STREAM TEMPERATURE SPECIFICATION" while 413.15 solves (probe, 2026-11-16). The duty
        # stays the Aspen base unit kcal/hr.
        target = spec.get("hot_outlet_temperature_K")
        spec_name = "T-HOT"
        if target is None:
            target = spec.get("cold_outlet_temperature_K")
            spec_name = "T-COLD"
        if target is not None:
            put(("SPEC",), spec_name, "the specification kind")
            put(("VALUE",), float(target), f"the {spec_name} outlet temperature")
        elif spec.get("duty_kW") is not None:
            put(("SPEC",), "DUTY", "the specification kind")
            put(("VALUE",), abs(float(spec["duty_kW"])) * KW_TO_KCAL_H, "the duty (kcal/hr)")
        if spec.get("hot_pressure_drop_Pa"):
            put(("PRES_HOT",), -float(spec["hot_pressure_drop_Pa"]),
                "hot pressure drop")
        if spec.get("cold_pressure_drop_Pa"):
            put(("PRES_COLD",), -float(spec["cold_pressure_drop_Pa"]),
                "cold pressure drop")
        return
    if kind == "shortcut_column":
        # DSTWU's own field names (probe, 2026-11-16): PTOP/PBOT for the pressures,
        # LIGHTKEY/HEAVYKEY (the Aspen component names), RECOVL/RECOVH both on the distillate
        # side, RR with OPT_NTRR naming which of RR/NSTAGE is the input.
        compounds = {
            c["id"]: c.get("name") or c["id"] for c in (model or {}).get("compounds") or []
        }
        # a fresh DSTWU leaves COND="NO" (no condenser), and a shortcut column without one
        # has no place for the reflux ratio: it computes the top-stage K-values for a
        # reboiled stripper and fails "K-VALUE FOR KEY COMPONENT WAS ZERO" (probe, 2026-11-16)
        if spec.get("condenser") is not None:
            put(("COND",), "NO" if spec["condenser"] == "none" else "YES",
                "the condenser")
        if spec.get("condenser_pressure_Pa") is not None:
            put(("PTOP",), float(spec["condenser_pressure_Pa"]), "condenser pressure")
        if spec.get("reboiler_pressure_Pa") is not None:
            put(("PBOT",), float(spec["reboiler_pressure_Pa"]), "reboiler pressure")
        if spec.get("light_key"):
            put(("LIGHTKEY",), compounds.get(spec["light_key"], spec["light_key"]),
                "light key")
        if spec.get("heavy_key"):
            put(("HEAVYKEY",), compounds.get(spec["heavy_key"], spec["heavy_key"]),
                "heavy key")
        # DWSIM's light_key_in_bottoms / heavy_key_in_distillate are mole fractions **in the
        # products** (dwsim_worker.py:1325-1326: m_lightkeymolarfrac/m_heavykeymolarfrac),
        # while DSTWU takes distillate-side recoveries. Guesses go in here; the correction
        # pass (_shortcut_corrections) drives the products to the specified fractions.
        if spec.get("light_key_in_bottoms") is not None:
            put(("RECOVL",), 0.99, "light key recovery (distillate-side guess)")
        if spec.get("heavy_key_in_distillate") is not None:
            put(("RECOVH",), 0.01, "heavy key recovery (distillate-side guess)")
        if spec.get("reflux_ratio") is not None:
            # both fields need a value: OPT_NTRR names which one DSTWU solves for, and the
            # other is the starting value it is given (ai2aspen, live-verified)
            put(("OPT_NTRR",), "RR", "the specification basis")
            put(("RR",), float(spec["reflux_ratio"]), "reflux ratio")
            if spec.get("stages") is not None:
                put(("NSTAGE",), int(spec["stages"]), "the stages")
        elif spec.get("stages") is not None:
            put(("OPT_NTRR",), "NSTAGE", "the specification basis")
            put(("NSTAGE",), int(spec["stages"]), "the stages")
            if spec.get("reflux_ratio_guess") is not None:
                put(("RR",), float(spec["reflux_ratio_guess"]), "the reflux-ratio guess")
        return
    if kind == "distillation_column":
        stages = int(spec.get("stages") or 0)
        if spec.get("condenser") == "none":
            stages += 1  # the DWSIM worker's extra stage for the missing condenser
        if stages:
            put(("NSTAGE",), stages, "stages")
        if spec.get("condenser_pressure_Pa") is not None:
            put(("PRES1",), float(spec["condenser_pressure_Pa"]), "condenser pressure")
        if spec.get("reboiler_pressure_Pa") is not None:
            put(("PRES2",), float(spec["reboiler_pressure_Pa"]), "reboiler pressure")
        # A fresh RadFrac leaves CONDENSER blank, and a blank condenser is an incomplete
        # input (status 2105410, INPUT_INCOMPLETE): the block never runs. It must be written
        # before the product phase — a phase write while the input is still underspecified
        # is refused (AE_UNDERSPEC) — and a partial or absent condenser takes a vapour
        # distillate (writing the phase after the condenser is the accepted order).
        condenser = spec.get("condenser", "total")
        put(("CONDENSER",), {"total": "TOTAL", "partial": "PARTIAL-V",
                             "none": "NONE"}.get(condenser, "TOTAL"),
            "condenser model")
        if condenser == "partial":
            # only a partial condenser takes a vapour distillate; with CONDENSER=NONE the
            # phase write is refused (AE_UNDERSPEC, probe 2026-11-17)
            put(("PROD_PHASE",), "V", "the product phase")
        # a column with stages and pressures alone is under-specified: RadFrac needs exactly
        # two specifications, and one alone is an incomplete input (status 2105410)
        _column_specs(aspen, u, messages, notes if notes is not None else [])
        return
    if kind == "component_separator":
        # SEP's fraction table is per product stream and per component:
        # Input\FRACS\<stream>\MIXED\<component> (the component by its Aspen name, the table's
        # own children; probe, 2026-11-15). The recovery outlet is the first one (the model's
        # recovery_outlet default); the other outlet takes the rest.
        outlet = u["outlets"][0]
        aspen_names = {
            c["id"]: c.get("name") or c["id"] for c in model.get("compounds") or []
        }
        for cid, recovery in (spec.get("recoveries") or {}).items():
            name = aspen_names.get(cid, cid)
            ok, err = aspen.write(
                rf"\Data\Blocks\{uid}\Input\FRACS\{outlet}\MIXED\{name}", float(recovery))
            if not ok:
                messages.append(f"{uid}: the recovery of {cid} was not written ({err})")
        return
    if kind in REACTORS.values():
        # RStoic's specification pair: 'TP' with an outlet temperature, or 'PD' with a
        # pressure and a duty (zero duty is adiabatic). 'TP' without TEMP leaves the input
        # incomplete (status 2105410); the pressure is the upstream's guess.
        mode = spec.get("mode")
        guess = _upstream_pressure(u, model or {"units": [], "streams": []}) or 1e5
        drop = float(spec.get("pressure_drop_Pa") or 0.0)
        if kind == "gibbs_reactor":
            # RGIBBS rejects SPEC_OPT='TP' ("不是一个有效值"): its temperature and pressure are
            # written directly (probe, 2026-11-16)
            if spec.get("outlet_temperature_K") is not None:
                put(("TEMP",), float(spec["outlet_temperature_K"]), "outlet temperature")
                put(("PRES",), guess - drop, "the outlet pressure")
            elif mode == "isothermal":
                # an isothermal reactor holds its inlet's temperature, which only a run knows:
                # a first guess here, corrected after the first run by _isothermal_reactors
                put(("SPEC_OPT",), "TEMP", "the specification kind")
                put(("TEMP",), ISOTHERMAL_GUESS_K, "the isothermal temperature (first guess)")
                put(("PRES",), guess - drop, "the outlet pressure")
                notes.append(
                    f"{uid}: the isothermal Gibbs reactor's temperature is a first guess; it "
                    "is corrected to the inlet's solved temperature after the first run")
            else:
                put(("PRES",), guess - drop, "the outlet pressure")
                put(("DUTY",), 0.0, "the adiabatic duty")
                messages.append(
                    f"{uid}: the adiabatic Gibbs reactor's specification is left to the "
                    "block's default (only the pressure and a zero duty are written)")
            return
        if mode != "adiabatic" and spec.get("outlet_temperature_K") is not None:
            put(("SPEC_OPT",), "TP", "the spec pair")
            put(("TEMP",), float(spec["outlet_temperature_K"]), "outlet temperature")
            put(("PRES",), guess - drop, "the outlet pressure")
        else:
            put(("SPEC_OPT",), "PD", "the spec pair")
            put(("PRES",), guess - drop, "the outlet pressure")
            put(("DUTY",), 0.0, "the adiabatic duty")
        return


def _column_specs(aspen: _Aspen, u: dict[str, Any], messages: list[str],
                  notes: list[str]) -> None:
    """A rigorous column's two specifications, which RadFrac requires both of (one alone is an
    incomplete input, status 2105410):

    - slot 1, the split: ``D:F`` (distillate/feed ratio), ``BASIS_D`` (distillate rate) or
      ``BASIS_B`` (bottoms rate). The three are one slot: the live install refuses a write
      while another holds it, so the others are cleared first (2026-11-15);
    - slot 2, the condenser: ``BASIS_RR`` (reflux ratio, on the molar basis).

    The cheme specs (:func:`chemeascode.domains.process.simulation.translate._product`) carry
    a ``type`` and a value in the route's own unit: a molar product flow (kmol/h) becomes the
    tree's kmol/sec, a **mass** product flow (kg/h) becomes the tree's kg/sec with the slot's
    own basis set to ``MASS`` (``D_BASIS``/``B_BASIS`` accept MASS — probe 2026-11-17), and the
    reflux ratio goes into ``BASIS_RR`` as it is. The kind the tree has no input field for
    (component fraction, duty, temperature) is reported as a message, not silently dropped: the
    column then stays underspecified, which is the honest result.
    """
    uid, spec = u["id"], u["spec"]
    condenser_spec = spec.get("condenser_spec") or {}
    reboiler_spec = spec.get("reboiler_spec") or {}

    unmapped = {"Component_Fraction", "Heat_Duty", "Temperature"}
    for end, given in (("condenser_spec", condenser_spec), ("reboiler_spec", reboiler_spec)):
        if given.get("type") in unmapped:
            messages.append(
                f"{uid}: {end} {given['type']} has no RadFrac input field on the Aspen "
                "backend; give a product flow or the reflux ratio")

    slot1: tuple[str, float] | None = None
    slot1_basis: tuple[str, str] | None = None
    condenser_mass = condenser_spec.get("type") == "Product_Mass_Flow_Rate"
    reboiler_mass = reboiler_spec.get("type") == "Product_Mass_Flow_Rate"
    condenser_flow = condenser_spec.get("type") == "Product_Molar_Flow_Rate"
    reboiler_flow = reboiler_spec.get("type") == "Product_Molar_Flow_Rate"
    if condenser_mass or condenser_flow:
        value = float(condenser_spec["value"]) / 3600.0
        if condenser_mass:
            # the slot is moles per second whatever its basis says (probe 2026-11-17: a
            # B_BASIS=MASS slot still read the value as kmol/sec), so a mass target has to be
            # divided by the product's mean molar mass — a first guess here, corrected from
            # the solved product by _column_mass_specs
            value /= MW_GUESS
        slot1 = ("BASIS_D", value)
        slot1_basis = ("D_BASIS", "MOLE")
        if reboiler_mass or reboiler_flow:
            messages.append(
                f"{uid}: the reboiler flow is not written — RadFrac has one split slot, "
                "taken by the distillate rate")
    elif reboiler_mass or reboiler_flow:
        value = float(reboiler_spec["value"]) / 3600.0
        if reboiler_mass:
            value /= MW_GUESS  # kmol/sec, corrected from the solved product by _column_mass_specs
        slot1 = ("BASIS_B", value)
        slot1_basis = ("B_BASIS", "MOLE")
    elif spec.get("d_f") is not None:  # a stand-alone request without cheme's product specs
        slot1 = ("D:F", float(spec["d_f"]))

    slot2: tuple[str, float] | None = None
    if spec.get("condenser") == "none":
        # a reboiled column has no reflux: its second specification is the *boilup* ratio
        # (BASIS_BR), the analogue of BASIS_RR when CONDENSER=NONE
        ratio = spec.get("reflux_ratio")
        slot2 = ("BASIS_BR", float(ratio) if ratio is not None else 1.5)
    elif condenser_spec.get("type") == "Stream_Ratio":
        slot2 = ("BASIS_RR", float(condenser_spec["value"]))
    elif spec.get("reflux_ratio") is not None:
        slot2 = ("BASIS_RR", float(spec["reflux_ratio"]))
    elif not condenser_spec:
        slot2 = ("BASIS_RR", 2.0)  # the estimate the GUI columns carry

    if slot1 is None:
        messages.append(
            f"{uid}: no split specification (a molar product flow or D:F) — RadFrac runs on "
            "two specifications and this column has one at most")
    if slot2 is None:
        messages.append(
            f"{uid}: no condenser specification (the reflux ratio) — RadFrac runs on two "
            "specifications and this column has one at most")

    # A reboiled column: the reboiler configuration itself counts as one of Aspen's two
    # specifications, so only the boilup ratio is written. Writing the bottoms rate as well is
    # refused -- "仅允许指定两个操作规定。冷凝器 = 无和再沸器 = 无(设置配置页)视为操作规定"
    # (probe 2026-11-17: BR then B is accepted only while NSTAGE is still unset, which is
    # useless in practice).
    if spec.get("condenser") == "none" and slot2 is not None and slot2[0] == "BASIS_BR":
        ok, err = aspen.write(rf"\Data\Blocks\{uid}\Input\BASIS_BR", slot2[1])
        if not ok:
            messages.append(f"{uid}: the BASIS_BR spec was not written ({err})")
        elif slot1 is not None:
            notes.append(
                f"{uid}: the split specification is not written — a reboiled column's "
                "reboiler counts as one of Aspen's two specifications")
        slot1 = None
        slot2 = None
    elif slot2 is not None and slot2[0] == "BASIS_BR" and slot1 is not None:
        ok, err = aspen.write(rf"\Data\Blocks\{uid}\Input\BASIS_BR", slot2[1])
        if not ok:
            messages.append(f"{uid}: the BASIS_BR spec was not written ({err})")
        slot2 = None
    if slot1 is not None:
        tag, value = slot1
        for held in ("D:F", "BASIS_D", "BASIS_B"):
            if held != tag:
                aspen.write(rf"\Data\Blocks\{uid}\Input\{held}", "")
        if slot1_basis is not None:
            # the basis is written every time (not only for MASS): a re-run over the same
            # document would otherwise leave the previous pass's basis in place
            basis_tag, basis_value = slot1_basis
            ok, err = aspen.write(rf"\Data\Blocks\{uid}\Input\{basis_tag}", basis_value)
            if not ok:
                messages.append(f"{uid}: the {basis_tag} basis was not written ({err})")
        ok, err = aspen.write(rf"\Data\Blocks\{uid}\Input\{tag}", value)
        if not ok:
            messages.append(f"{uid}: the {tag} spec was not written ({err})")
    if slot2 is not None:
        tag, value = slot2
        ok, err = aspen.write(rf"\Data\Blocks\{uid}\Input\{tag}", value)
        if not ok:
            messages.append(f"{uid}: the {tag} spec was not written ({err})")


def _feed_stages(aspen: _Aspen, u: dict[str, Any], messages: list[str]) -> None:
    """A rigorous column's feeds by stage. The spec may key ``feed_stages`` by inlet **port**
    (``{feed: 8, reflux: 1}``) or list them in the inlets' order; the keyed form wins."""
    spec = u["spec"]
    keyed = spec.get("feed_stages")
    if isinstance(keyed, dict) and keyed:
        pairs = []
        for port, stage in keyed.items():
            inlet = next((s for s in u["inlets"] if s == port or port in s), None)
            if inlet is None:
                messages.append(
                    f"{u['id']}: feed_stages names {port}, which is not an inlet")
                continue
            pairs.append((inlet, stage))
    else:
        pairs = list(zip(u["inlets"], keyed or [], strict=False))
    for stream, stage in pairs:
        if stage is None:
            continue
        ok, err = aspen.write_new(rf"\Data\Blocks\{u['id']}\Input\FEED_STAGE\{stream}",
                                  float(stage))
        if not ok:
            messages.append(f"{u['id']}: the feed stage of {stream} was not written ({err})")


def _raise_feed_pressures(aspen: _Aspen, u: dict[str, Any], messages: list[str]) -> None:
    """A feed must enter at or above its stage's pressure. A feed below it leaves the block
    unsolved with the warning ``FEED PRESSURE IS LOWER THAN STAGE PRESSURE`` (BLKMSG; the
    results are still computed, the success bit is not set), so the feed is raised and the
    change is reported.

    The bound is the column's highest stage pressure (max of PRES1/PRES2), not an interpolated
    one: the live install's profile is not linear — PRES1=1.2/PRES2=1.3 reaches 1.3 bar by
    stage 6 of 12 (B_PRES, 2026-11-15) — so a feed raised to the interpolated stage pressure
    still warns."""
    uid = u["id"]
    pressures = [p for p in (
        _num(aspen.read(rf"\Data\Blocks\{uid}\Input\PRES1")),
        _num(aspen.read(rf"\Data\Blocks\{uid}\Input\PRES2")),
    ) if p is not None]
    if not pressures:
        return
    highest = max(pressures)
    for stream in u["inlets"]:
        node = rf"\Data\Streams\{stream}\Input\PRES\MIXED"
        pressure = _num(aspen.read(node))
        if pressure is None or pressure >= highest:
            continue
        raised = highest + 1e-3  # 0.1 kPa above the highest stage, past the engine's check
        ok, err = aspen.write(node, raised)
        if ok:
            messages.append(
                f"{uid}: feed {stream} at {pressure:.3f} bar is below the column's highest "
                f"stage pressure {highest:.3f} bar; raised to {raised:.3f} bar")
        else:
            messages.append(
                f"{uid}: feed {stream} is below its stage pressure, not raised ({err})")


def _ensure_labels(aspen: _Aspen, path: str, labels: list[str]) -> bool:
    """Make sure the table at *path* has a row per label (InsertRow + SetLabel); False when
    the node is missing or refuses the row (the global reaction object's tables are leaves,
    the block-local ones are tables — probe, 2026-11-16)."""
    node = aspen.find(path)
    if node is None:
        return False
    try:
        held = [str(element.Name) for element in node.Elements]
    except Exception:  # noqa: BLE001 - a leaf node
        return False
    for label in labels:
        if label in held:
            continue
        try:
            node.Elements.InsertRow(0, len(held))
            node.Elements.SetLabel(0, len(held), False, label)
        except Exception:  # noqa: BLE001
            return False
        held.append(label)
    return True


def _requil_reactions(
    aspen: _Aspen, uid: str, reactions: list[dict[str, Any]], names: dict[str, str],
    messages: list[str], outlets: int = 1,
) -> None:
    """A REQUIL block's reactions, which it takes **block-local**: ``COEF`` (reactants) and
    ``COEF1`` (products) carry a row per reaction and a leaf per component whose Value is the
    coefficient, and ``DELT`` carries one row per reaction, the temperature approach used for
    the equilibrium constant (probe, 2026-11-16: a REQUIL with these solves; the global
    reaction object's tables cannot be created over COM)."""
    base = rf"\Data\Blocks\{uid}\Input"
    ok, err = aspen.write(base + r"\NREAC", len(reactions))
    if not ok:
        messages.append(f"{uid}: the reaction count was not written ({err})")
    phases = {str(r.get("phase") or "vapor").lower() for r in reactions}
    if phases <= {"vapor", "vapour", "v"}:
        # the product phases are the block's outlets: a two-outlet reactor (vapour and
        # liquid) needs NPHASE=2, or its liquid outlet stays empty and every block
        # downstream sees a zero feed (methanol-1, live 2026-11-16)
        ok, err = aspen.write(base + r"\NPHASE", 2 if outlets > 1 else 1)
        if not ok:
            messages.append(f"{uid}: the phase count was not written ({err})")
    rows = [str(n) for n in range(1, len(reactions) + 1)]
    for table in ("COEF", "COEF1", "DELT"):
        if reactions and not _ensure_labels(aspen, base + "\\" + table, rows):
            messages.append(f"{uid}: the {table} rows were not built")
    for n, reaction in enumerate(reactions, start=1):
        stoichiometry = reaction.get("stoichiometry") or {}
        reactants = {c: float(f) for c, f in stoichiometry.items() if f < 0}
        products = {c: float(f) for c, f in stoichiometry.items() if f > 0}
        for table, factors in (("COEF", reactants), ("COEF1", products)):
            if not factors:
                continue
            comps = [names.get(c, c) for c in factors]
            if not _ensure_labels(aspen, base + "\\" + table + "\\" + str(n), comps):
                messages.append(
                    f"{uid}: the {table} components of reaction {n} were not built")
                continue
            for cid, factor in factors.items():
                ok, err = aspen.write(
                    base + "\\" + table + "\\" + str(n) + "\\" + names.get(cid, cid), factor)
                if not ok:
                    messages.append(
                        f"{uid}: the {table} coefficient of {cid} in reaction {n} was not "
                        f"written ({err})")
        approach = reaction.get("approach_K")
        if approach is not None:
            ok, err = aspen.write(base + "\\DELT\\" + str(n), float(approach))
            if not ok:
                messages.append(
                    f"{uid}: the temperature approach of reaction {n} was not written ({err})")


def _stoichiometry_rows(
    aspen: _Aspen, uid: str, n: int, factors: dict[str, float],
    names: dict[str, str], table: str, messages: list[str],
) -> None:
    """One reaction's rows of a stoichiometry table: ``COEF`` for the reactants, ``COEF1``
    for the products (the install's own RStoic block writes them that way: ``STOIC`` rows
    with negative coefficients, ``STOIC1`` with positive).

    The table is the block's stoichiometry matrix — ``REACNO`` x ``STOIC-CID``, and each
    component's row holds one cell per substream (the ``MIXED`` one here).
    ``COEF`` and
    ``COEF1`` **share the reaction dimension**: inserting reaction *n* once makes
    ``COEF1``'s row ``n`` appear too, and inserting it again is refused ("此 ID 或 ID 组合已经指定过
    了"), which is what multiplied the rows of a first draft. The coefficient is written into
    the cell, not the row: writing the row's ``.Value`` writes every cell of that entry (all
    components ended on the last coefficient). A component appears on one side only — Aspen
    refuses one on both ("组分不能既是反应物又是反应的产物") — so the caller splits the
    stoichiometry into the reactants' ``COEF`` and the products' ``COEF1``.
    """
    base = rf"\Data\Blocks\{uid}\Input\{table}"
    node = aspen.find(base)
    if node is None:
        messages.append(f"{uid}: the {table} table is missing")
        return
    if aspen.find(rf"{base}\{n}") is None:
        held = [str(el.Name) for el in node.Elements]
        node.Elements.InsertRow(0, len(held))
        node.Elements.SetLabel(0, len(held), False, str(n))
    if aspen.find(rf"{base}\{n}") is None:
        messages.append(f"{uid}: the {table} row of reaction {n} was not built")
        return
    for cid, factor in factors.items():
        comp = names.get(cid, cid)
        cell = aspen.find(rf"{base}\{n}\{comp}\MIXED")
        if cell is None:
            try:
                row = aspen.find(rf"{base}\{n}")
                row.Elements.InsertRow(0, 0)
                row.Elements.SetLabel(0, 0, False, comp)
            except Exception as failure:  # noqa: BLE001
                messages.append(
                    f"{uid}: the {table} row of {cid} in reaction {n} was not built "
                    f"({type(failure).__name__}: {failure})")
                continue
            cell = aspen.find(rf"{base}\{n}\{comp}\MIXED")
        if cell is None:
            messages.append(f"{uid}: the {table} cell of {cid} in reaction {n} is missing")
            continue
        ok, err = aspen.write(rf"{base}\{n}\{comp}\MIXED", float(factor))
        if not ok:
            messages.append(
                f"{uid}: the coefficient of {cid} in reaction {n} was not written ({err})")



def _reactions(aspen: _Aspen, u: dict[str, Any], names: dict[str, str],
               messages: list[str]) -> None:
    """A reactor's reactions. A conversion reactor becomes an RSTOIC block: its conversion
    and key component per reaction (``CONV``/``KEY_CID``), its reactants in ``COEF`` and its
    products in ``COEF1``. REQUIL and RGIBBS need Aspen reaction forms under
    ``\\Data\\Reactions``, whose build over COM is not settled yet: the worker says so in a
    message rather than running a reactor without its reactions (the run then fails the input
    check, which is the honest result)."""
    uid, spec = u["id"], u["spec"]
    if u["type"] == "equilibrium_reactor":
        _requil_reactions(aspen, uid, spec.get("reactions") or [], names, messages,
                          len(u.get("outlets") or []))
        return
    if u["type"] == "gibbs_reactor":
        # RGIBBS minimises over EVERY species on its Products page (PROD_SPEC=SYSTEM, the
        # only value the page takes). Its Restrict-Eq page is **not** a species restriction:
        # the checkbox is ``RESTR_EQUIL`` and the radio ``RESTR_TYPE`` (INDIVIDUAL =
        # per-reaction approach temperature), and it only offsets the equilibrium of the
        # listed reactions (probe 2026-11-18 on a minimal case: with the page filled and an
        # approach of 0 the outlet was identical to unrestricted Gibbs, toluene included).
        # The worker writes it anyway — an approach temperature is real input a case may
        # declare — but a case that needs cheme's "only these reactions equilibrate" must be
        # an equilibrium_reactor (REQUIL, block-local reactions), not a Gibbs reactor.
        # ``OPT_CHEMEQ`` takes PHASE-CHEM only ('RESTRICT' is refused, a red herring), and
        # the switches go **after** the tables: writing NREAC while RESTR_EQUIL is on resets
        # the checkbox to NO (probe 2026-11-18).
        reactions = spec.get("reactions") or []
        if reactions:
            _requil_reactions(aspen, uid, reactions, names, messages,
                              len(u.get("outlets") or []))
            for n, reaction in enumerate(reactions, start=1):
                if reaction.get("approach_K") is None:
                    # the per-reaction approach defaults to zero: equilibrium at the
                    # reactor temperature (the page leaves the cell blank in the GUI)
                    aspen.write(rf"\Data\Blocks\{uid}\Input\DELT\{n}", 0.0)
            for field, value in (("RESTR_EQUIL", "YES"), ("RESTR_TYPE", "INDIVIDUAL")):
                ok, err = aspen.write(rf"\Data\Blocks\{uid}\Input\{field}", value)
                if not ok:
                    messages.append(f"{uid}: {field} was not written ({err})")
        return
    for n, reaction in enumerate(spec.get("reactions") or [], start=1):
        if reaction.get("type") != "conversion" or u["type"] != "conversion_reactor":
            messages.append(
                f"{uid}: reaction {reaction['id']} ({reaction.get('type')}) needs an Aspen "
                "reaction form, which the backend does not build yet"
            )
            continue
        stoichiometry = reaction.get("stoichiometry") or {}
        reactants = {c: float(f) for c, f in stoichiometry.items() if f < 0}
        products = {c: float(f) for c, f in stoichiometry.items() if f > 0}
        # the reaction names its key component (translate's "base"); the first reactant is
        # only the fallback — RStoic's conversion applies to *that* component, and a wrong one
        # converts the wrong feed ("CONVERSION FRACTIONS ... MODIFIED", live install)
        key = reaction.get("base") or next(iter(reactants), None)
        conversion = reaction.get("conversion")
        if key is None or conversion is None:
            messages.append(f"{uid}: reaction {reaction['id']} has no key component or "
                            "conversion to write")
            continue
        base = rf"\Data\Blocks\{uid}\Input"
        conv = aspen.find(rf"{base}\CONV")
        if conv is None:
            messages.append(f"{uid}: the conversion table is missing")
            continue
        conv_names = [str(el.Name) for el in conv.Elements]
        if str(n) not in conv_names:
            conv.Elements.InsertRow(0, len(conv_names))
            conv.Elements.SetLabel(0, len(conv_names), False, str(n))
        ok, err = aspen.write(rf"{base}\CONV\{n}", float(conversion))
        if not ok:
            messages.append(f"{uid}: the conversion of reaction {n} was not written ({err})")
        ok, err = aspen.write_new(rf"{base}\KEY_CID\{n}", names.get(key, key))
        if not ok:
            messages.append(
                f"{uid}: the key component of reaction {n} was not written ({err})")
        _stoichiometry_rows(aspen, uid, n, reactants, names, "COEF", messages)
        _stoichiometry_rows(aspen, uid, n, products, names, "COEF1", messages)


# -- the solve -----------------------------------------------------------------------------------


def _drop_corrections(
    aspen: _Aspen, model: dict, units: list, messages: list
) -> int:
    """Re-apply every heater's and cooler's pressure drop from the solved inlet pressure and
    re-run (a tree write needs an absolute outlet pressure, the drop the model carries).
    Returns the extra runs made."""
    runs = 0
    for _ in range(2):
        changed = False
        for u in units:
            kind, uid, spec = u["type"], u["id"], u["spec"]
            if kind not in ("heater", "cooler") or not spec.get("pressure_drop_Pa"):
                continue
            inlet = u["inlets"][0]
            start = _num(aspen.read(rf"\Data\Streams\{inlet}\Output\RES_PRES"))
            if start is None:
                continue
            want = start - float(spec["pressure_drop_Pa"])
            current = _num(aspen.read(rf"\Data\Blocks\{uid}\Input\PRES"))
            if current is None or abs(current - want) > 1e-9:
                aspen.write(rf"\Data\Blocks\{uid}\Input\PRES", want)
                changed = True
        if not changed:
            break
        run = aspen.run()
        runs += 1
        if run["timed_out"]:
            messages.append("a pressure-drop correction run timed out")
            break
    return runs


def _product_flow(aspen: _Aspen, sid: str, component: str) -> float | None:
    """A product stream's molar flow of *component* (kmol/sec under SI), or None."""
    return _num(aspen.read(rf"\Data\Streams\{sid}\Output\MOLEFLOW\MIXED\{component}"))


def _shortcut_corrections(
    aspen: _Aspen, model: dict, units: list, names: dict[str, str], messages: list[str],
    notes: list[str],
) -> int:
    """One correction pass for a shortcut column whose specs are product mole fractions.

    DWSIM's ``light_key_in_bottoms``/``heavy_key_in_distillate`` are mole fractions in the
    products; DSTWU takes recoveries (``RECOVL``/``RECOVH``, both distillate-side). The
    recovery that meets a product fraction follows from the solved products:
    ``RECOVL = 1 - b·B/LK_total`` and ``RECOVH = d·D/HK_total``. Returns the number of
    columns rewritten; the caller re-runs and calls again.
    """
    changed = 0
    for u in units:
        if u["type"] != "shortcut_column":
            continue
        spec = u["spec"]
        if spec.get("condenser") == "none" or len(u["outlets"]) < 2:
            continue  # no distillate: nothing to hold to a fraction
        bottom_target = spec.get("light_key_in_bottoms")
        distillate_target = spec.get("heavy_key_in_distillate")
        if bottom_target is None and distillate_target is None:
            continue
        light = names.get(spec.get("light_key"), spec.get("light_key"))
        heavy = names.get(spec.get("heavy_key"), spec.get("heavy_key"))
        distillate, bottoms = u["outlets"][0], u["outlets"][1]
        lk_d = _product_flow(aspen, distillate, light)
        lk_b = _product_flow(aspen, bottoms, light)
        hk_d = _product_flow(aspen, distillate, heavy)
        hk_b = _product_flow(aspen, bottoms, heavy)
        d_total = _num(aspen.read(rf"\Data\Streams\{distillate}\Output\RES_MOLEFLOW"))
        b_total = _num(aspen.read(rf"\Data\Streams\{bottoms}\Output\RES_MOLEFLOW"))
        if (
            any(v is None for v in (lk_d, lk_b, hk_d, hk_b, d_total, b_total))
            or lk_d + lk_b <= 0 or hk_d + hk_b <= 0 or d_total <= 0 or b_total <= 0
        ):
            messages.append(
                f"{u['id']}: the products' flows are not readable; the product-fraction "
                "spec could not be corrected")
            continue
        # a key that is (practically) absent from both products makes the correction blow up
        # (methanol-1's C201 asked for RECOVH 8e7 from a key at ~1e-12 of the products)
        total = d_total + b_total
        if lk_d + lk_b < 1e-6 * total or hk_d + hk_b < 1e-6 * total:
            messages.append(
                f"{u['id']}: a key component is absent from the products; the "
                "product-fraction spec could not be corrected")
            continue
        met = True
        if bottom_target is not None and abs(lk_b / b_total - float(bottom_target)) > 1e-5:
            met = False
        if (distillate_target is not None
                and abs(hk_d / d_total - float(distillate_target)) > 1e-5):
            met = False
        if met:
            continue
        wanted = {}
        if bottom_target is not None:
            wanted["RECOVL"] = 1.0 - float(bottom_target) * b_total / (lk_d + lk_b)
        if distillate_target is not None:
            wanted["RECOVH"] = float(distillate_target) * d_total / (hk_d + hk_b)
        # DSTWU requires RECOVL > RECOVH ("轻关键组分回收率必须大于重关键组分回收率"); a single
        # corrected value can break that against the other one already in the block
        held_l = _num(aspen.read(rf"\Data\Blocks\{u['id']}\Input\RECOVL"))
        held_h = _num(aspen.read(rf"\Data\Blocks\{u['id']}\Input\RECOVH"))
        target_l = wanted.get("RECOVL", held_l)
        target_h = wanted.get("RECOVH", held_h)
        if target_l is not None and target_h is not None and target_l <= target_h:
            wanted["RECOVL"] = min(1.0 - 1e-3, target_h + 0.05)
            notes.append(
                f"{u['id']}: RECOVL was at or below RECOVH; raised to {wanted['RECOVL']:.4f}")
        for tag, value in wanted.items():
            # DSTWU's recovery must be strictly inside (0, 1): a correction outside it is
            # refused with "值超出范围；必须介于0 和 1" and the pass makes no progress
            # (methanol-1's C201/C202, 2026-11-17). Clamp into the open interval and say so.
            if not 0.0 < float(value) < 1.0:
                clamped = min(max(float(value), 1e-3), 1.0 - 1e-3)
                notes.append(
                    f"{u['id']}: the corrected {tag} was {float(value):.4f} (outside 0..1); "
                    f"clamped to {clamped:.4f}")
                value = clamped
            ok, err = aspen.write(rf"\Data\Blocks\{u['id']}\Input\{tag}", value)
            if not ok:
                messages.append(f"{u['id']}: the corrected {tag} was not written ({err})")
        changed += 1
    return changed


def _column_mass_specs(
    aspen: _Aspen, units: list, messages: list[str], tolerance: float = 2e-3
) -> int:
    """One correction pass for a rigorous column whose product is specified by **mass** flow.

    The RadFrac rate slots are kmol/sec whatever their basis says (probe, 2026-11-17: a slot
    with B_BASIS=MASS still read its value as kmol/sec), so the mass target is met by dividing
    it by the solved product's mean molar mass: mass flow / molar flow. Returns the number of
    columns rewritten; the caller re-runs and calls again."""
    changed = 0
    for u in units:
        if u["type"] != "distillation_column":
            continue
        spec = u["spec"]
        if spec.get("condenser") == "none":
            # a reboiled column's reboiler configuration occupies one of Aspen's two
            # specification slots: a rate beside it is refused ("仅允许指定两个操作规定…"),
            # so its reboiler_spec stays a model-level statement only
            continue
        for key, index, tag in (("condenser_spec", 0, "BASIS_D"),
                                ("reboiler_spec", 1, "BASIS_B")):
            given = spec.get(key) or {}
            if given.get("type") != "Product_Mass_Flow_Rate":
                continue
            if len(u["outlets"]) <= index:
                continue
            sid = u["outlets"][index]
            target = float(given["value"]) / 3600.0  # kg/sec
            mass = _num(aspen.read(rf"\Data\Streams\{sid}\Output\RES_MASSFLOW"))
            molar = _num(aspen.read(rf"\Data\Streams\{sid}\Output\RES_MOLEFLOW"))
            if mass is None or molar is None or molar <= 0 or target <= 0:
                messages.append(
                    f"{u['id']}: {sid}'s flow is not readable; the {key}'s mass target is "
                    "still the first guess")
                continue
            if abs(mass - target) <= tolerance * target:
                continue
            mean_mw = mass / molar
            ok, err = aspen.write(rf"\Data\Blocks\{u['id']}\Input\{tag}", target / mean_mw)
            if not ok:
                messages.append(f"{u['id']}: the corrected {tag} was not written ({err})")
                continue
            changed += 1
    return changed


def _isothermal_reactors(aspen: _Aspen, units: list, notes: list[str]) -> int:
    """One correction pass for an isothermal reactor without a stated temperature: its outlet
    temperature is its inlet's, which only a run knows. After the first run the inlet's solved
    temperature is written as the specification. The specification kind differs by block:
    RGIBBS takes ``TEMP``, REQUIL takes ``TP``/``TD``/``PD`` only (writing
    ``TEMP`` there is refused — probe 2026-11-18: hda-1's R101B stayed adiabatic (``PD``,
    duty 0) because the refusal was ignored). Returns the number of reactors rewritten."""
    changed = 0
    for u in units:
        if u["type"] not in ("gibbs_reactor", "equilibrium_reactor"):
            continue
        spec = u["spec"]
        if spec.get("mode") != "isothermal" or spec.get("outlet_temperature_K") is not None:
            continue
        inlet = (u["inlets"] or [None])[0]
        if inlet is None:
            continue
        temperature = _num(aspen.read(rf"\Data\Streams\{inlet}\Output\RES_TEMP"))
        if temperature is None:
            continue
        token = "TEMP" if u["type"] == "gibbs_reactor" else "TP"
        current = _num(aspen.read(rf"\Data\Blocks\{u['id']}\Input\TEMP"))
        held = aspen.read(rf"\Data\Blocks\{u['id']}\Input\SPEC_OPT")
        if (current is not None and abs(current - temperature) < 0.01
                and held == token):
            continue
        ok, err = aspen.write(rf"\Data\Blocks\{u['id']}\Input\TEMP", float(temperature))
        if not ok:
            notes.append(f"{u['id']}: the isothermal temperature was not written ({err})")
            continue
        ok, err = aspen.write(rf"\Data\Blocks\{u['id']}\Input\SPEC_OPT", token)
        if not ok:
            notes.append(f"{u['id']}: the specification kind {token} was not written ({err})")
            continue
        changed += 1
    return changed


def _exceeded(rows: list[tuple[str, str]]) -> list[str]:
    """The convergence rows that say the tear solver stopped at its iteration cap."""
    return [f"{block}: {text}" for block, text in rows if "EXCEED" in text.upper()]


def _convergence_trouble(aspen: _Aspen) -> list[str]:
    """The convergence blocks' verdict on the tear loops.

    Aspen's Control Panel calls a convergence block that stopped at its iteration cap an
    error ("$OLVER01 completed with errors") while every unit block still solved — hda-1 at
    WEG_MAXIT 200: ``ROWSTAT`` "EXCEEDED MAXIMUM NUMBER OF ITERATIONS", ``TOT_ITER`` 200,
    probe 2026-11-18. The rows live under ``\\Data\\Convergence\\Convergence\\<block>`` and
    are reached through the COM elements: ``$OLVER01`` is not addressable as a path.
    """
    root = aspen.find(r"\Data\Convergence\Convergence")
    if root is None:
        return []
    rows: list[tuple[str, str]] = []

    def walk(node, block: str) -> None:
        try:
            children = list(node.Elements)
        except Exception:  # noqa: BLE001 - a leaf
            children = []
        if str(node.Name) == "ROWSTAT":
            values: list[Any] = []
            try:
                values.append(node.Value)
            except Exception:  # noqa: BLE001 - a table node
                for child in children:
                    try:
                        values.append(child.Value)
                    except Exception:  # noqa: BLE001
                        continue
            rows.extend((block, value) for value in values if isinstance(value, str))
        for child in children:
            walk(child, block)

    for block in root.Elements:
        walk(block, str(block.Name))
    return _exceeded(rows)


def _upstream_pressure(u: dict, model: dict):
    """The pressure the unit's inlet sits at (Pa), or None.

    The chain runs back to the first **known** pressure: a boundary feed's, or a block's own
    outlet pressure (a valve's ``outlet_pressure_Pa``, a pump's or compressor's). Without the
    block stop the walk ignores a letdown valve and guesses the far side of it — a feed heater
    after a 42 -> 15.2 bar valve then took 42 bar and vaporised its stream at 458 K (probe,
    2026-11-16)."""
    source = {s: x for x in model["units"] for s in x["outlets"]}
    current = u["inlets"][0] if u["inlets"] else None
    seen = set()
    while current and current not in seen:
        seen.add(current)
        for s in model["streams"]:
            if s["id"] == current:
                feed = s.get("feed")
                if feed and feed.get("pressure_Pa") is not None:
                    return float(feed["pressure_Pa"])
                break
        nxt = source.get(current)
        if nxt is None:
            return None
        held = (nxt.get("spec") or {}).get("outlet_pressure_Pa")
        if held is not None:
            return float(held)
        current = nxt["inlets"][0] if nxt["inlets"] else None
    return None


def solve(request: dict[str, Any]) -> dict[str, Any]:
    model = request["model"]
    messages: list[str] = []
    #: Corrections the worker made so the model would run (a feed raised to its stage's
    #: pressure). Reported with the messages, but they do not make the run unconverged.
    notes: list[str] = []
    aspen = _Aspen()
    try:
        names = _component_names(model)
        _add_components(aspen, names, messages)
        mws = {c["id"]: c.get("mw") for c in model["compounds"]}
        package = PACKAGES.get(model["property_package"])
        if package is None:
            raise LookupError(
                f"property package {model['property_package']!r} is not supported; one of "
                + ", ".join(PACKAGES)
            )
        ok, err = aspen.write(r"\Data\Properties\Specifications\Input\GBASEOPSET", package)
        if not ok:
            raise LookupError(f"the property method could not be set: {err}")

        # the tear loops: Aspen's default Wegstein limit is 30 passes and its tear tolerance
        # 1e-4 — a reflux loop closed by a flash then reports "BLOCK IS IN MASS IMBALANCE" at
        # the flash (hda-1's C201COND, 0.05% residual; probe 2026-11-17: TOL 1e-6 closes it).
        # The 200-pass cap was still too low for hda-1: its five tears (S9/S23/S28/S31/S60)
        # need 565 Wegstein passes, and at 200 Aspen's convergence block reported "EXCEEDED
        # MAXIMUM NUMBER OF ITERATIONS" (Control Panel: $OLVER01 completed with errors) while
        # every unit block had solved — probe 2026-11-18: WEG_MAXIT 1000 closes it at 565.
        for tag, value in (("WEG_MAXIT", TEAR_MAXIT), ("DIR_MAXIT", TEAR_MAXIT), ("TOL", 1e-6)):
            aspen.write(rf"\Data\Convergence\Conv-Options\Input\{tag}", value)

        units, streams, ctx = _expand(model)
        for stream in streams:
            aspen.find(r"\Data\Streams").Elements.Add(f"{stream['id']}!MATERIAL")
        for u in units:
            aspen.find(r"\Data\Blocks").Elements.Add(f"{u['id']}!{BLOCKS[u['type']]}")
        connected: set[str] = set()
        for u in units:
            uid, kind = u["id"], u["type"]
            inlet_ports = sorted(
                (p for p in _ports(aspen, uid) if "(IN)" in p.upper()), key=_port_key
            )
            if kind == "mixer":
                for sid in u["inlets"]:
                    _connect(aspen, uid, inlet_ports[0] if inlet_ports else "F(IN)", sid, messages)
                    connected.add(sid)
                outlet_ports = sorted(
                    (p for p in _ports(aspen, uid) if "(OUT)" in p.upper()), key=_port_key
                )
                _connect(aspen, uid, outlet_ports[0] if outlet_ports else "P(OUT)",
                         u["outlets"][0], messages)
                connected.add(u["outlets"][0])
            elif kind in ("splitter", "component_separator"):
                for port, sid in zip(inlet_ports, u["inlets"], strict=False):
                    _connect(aspen, uid, port, sid, messages)
                    connected.add(sid)
                # one material outlet port; every product attaches to it (probe-verified)
                outlet = next((p for p in _ports(aspen, uid) if "(OUT)" in p.upper()), None)
                for sid in u["outlets"]:
                    _connect(aspen, uid, outlet or "P(OUT)", sid, messages)
                    connected.add(sid)
            elif kind == "heat_exchanger":
                _connect_exchanger(aspen, u, model, messages)
                connected.update(u["inlets"])
                connected.update(u["outlets"])
            else:
                # the inlets beyond the named ports (a rigorous column's second feed, the
                # reflux return) go to the *last* inlet port: RadFrac's F(IN) is a multi-feed
                # port — Aspen appends the stream, it does not replace the first (probe,
                # 2026-11-17: a zip over inlet ports silently dropped the second feed)
                for k, sid in enumerate(u["inlets"]):
                    port = inlet_ports[min(k, len(inlet_ports) - 1)] if inlet_ports else "F(IN)"
                    _connect(aspen, uid, port, sid, messages)
                    connected.add(sid)
                if kind == "distillation_column":
                    _connect_column(aspen, u, messages)
                else:
                    _connect_by_roles(aspen, u, messages)
        # the probe-9/-10 order: every block's Input record is touched (the write's failure
        # is the point: the attempt instantiates the block's form; an untouched block makes
        # the engine refuse the whole run), and only then the specs go in - a connection
        # made after a block's specs were written leaves them unset
        for u in units:
            aspen.write(rf"\Data\Blocks\{u['id']}\Input\COMMENT", "")
        for u in units:
            kind = u["type"]
            # the column's NSTAGE goes in first: a feed stage beyond an unset stage count is
            # refused
            _specify(aspen, u, messages, model, notes)
            if kind == "distillation_column":
                _feed_stages(aspen, u, messages)
            if kind in REACTORS.values():
                _reactions(aspen, u, names, messages)

        # The tear streams' guesses are NOT written: a stream with a source must carry no
        # input values (the engine refuses an overspecified stream; the whole run dies at
        # the input check). Aspen's own convergence starts the loops from its defaults;
        # the estimates node (\Data\Convergence) is the follow-up that would warm-start
        # them.

        _write_feeds(aspen, model, names, mws, messages)
        _tear_estimates(aspen, model, names, mws, messages)
        # after the feeds, whose pressures the columns are checked against
        for u in units:
            if u["type"] == "distillation_column":
                _raise_feed_pressures(aspen, u, notes)
        _train_initial(aspen, ctx["trains"], {
            u["id"]: float(u["spec"]["outlet_pressure_Pa"])
            for u in model["units"]
            if u["id"] in ctx["trains"] and u["spec"].get("outlet_pressure_Pa")
        })
        runs = 0
        run = aspen.run(reinit=False)  # a reloaded document's first run
        runs += 1
        if run["timed_out"]:
            messages.append(f"the run timed out after {RUN_TIMEOUT} s")
        runs += _train_ratios(aspen, model, ctx["trains"], messages)
        runs += _drop_corrections(aspen, model, units, messages)
        for _ in range(3):  # isothermal reactors: their temperature is the solved inlet's
            if not _isothermal_reactors(aspen, units, notes):
                break
            run = aspen.run()
            runs += 1
            if run["timed_out"]:
                messages.append("an isothermal-reactor correction run timed out")
                break
        for _ in range(4):  # a column product given by mass flow: kg/h -> kmol/sec
            if not _column_mass_specs(aspen, units, messages):
                break
            run = aspen.run()
            runs += 1
            if run["timed_out"]:
                messages.append("a column mass-flow correction run timed out")
                break
        for _ in range(4):  # the shortcut columns' product-fraction correction
            if not _shortcut_corrections(aspen, model, units, names, messages, notes):
                break
            run = aspen.run()
            runs += 1
            if run["timed_out"]:
                messages.append("a column-purity correction run timed out")
                break
        messages += _balance_groups(aspen, model, ctx["groups"], messages)
        # Two corrections depend on the *solution*: an isothermal reactor's setpoint is its
        # inlet, and a column's **mass** target is divided by the solved product's mean molar
        # mass. Each run moves the other, so they settle together (hda-1's C203 is specified
        # as 2.4 kmol/h — a molar rate — so this loop is a no-op there; it matters for a
        # mass-spec column downstream of an isothermal reactor, 2026-11-18).
        for _ in range(3):
            changed = _isothermal_reactors(aspen, units, notes)
            changed += _column_mass_specs(aspen, units, messages)
            if not changed:
                break
            run = aspen.run()
            runs += 1
            if run["timed_out"]:
                messages.append("a final reactor/column-mass correction run timed out")
                break
        # the convergence blocks' own verdict, not just the unit blocks': a tear loop that
        # stopped at its iteration cap leaves every block solved but $OLVER01 "EXCEEDED"
        messages += _convergence_trouble(aspen)

        statuses = {}

        def has_results(block: str) -> bool:
            """Whether any of the block's material outlets carries a solved temperature."""
            for port in _ports(aspen, block):
                if "(OUT)" not in port.upper():
                    continue
                for sid in aspen.elements(rf"\Data\Blocks\{block}\Ports\{port}"):
                    if _num(aspen.read(rf"\Data\Streams\{sid}\Output\RES_TEMP")) is not None:
                        return True
            return False

        failed = False
        for block in aspen.elements(r"\Data\Blocks"):
            status = aspen.block_status(block)
            statuses[block] = status
            detail = aspen.read(rf"\Data\Blocks\{block}\Output\BLKMSG")
            why = f" — {detail}" if isinstance(detail, str) and detail.strip() else ""
            if status is not None and status & 1 and not status & 16:
                continue
            if status == 8324 and has_results(block):
                # Aspen's Control Panel calls 8324 "completed with warnings" (E101 of hda-1:
                # its cold outlet meets the spec exactly, 2026-11-17): report it, do not fail
                # the run on it. A 8324 without results (a block fed nothing) stays an error.
                notes.append(f"{block}: completed with warnings (status {status}){why}")
                continue
            failed = True
            if status is None or not status & 1:
                messages.append(f"{block}: not solved (status {status}){why}")
            else:
                messages.append(
                    f"{block}: results do not match the inputs (status {status}){why}")
        # PER_ERROR is not an error count: the install's own testprob.bkp solves every block
        # (success bits set, no BLKMSG) and still reports PER_ERROR=1 (probe, 2026-11-15).
        # The blocks' status bits decide; PER_ERROR only corroborates a block that failed.
        per_error = run.get("per_error")
        if per_error and failed:
            messages.append(f"the run reported error {per_error} (PER_ERROR)")
        converged = bool(statuses) and not failed and not messages

        save_error = None
        if request.get("save"):
            try:
                aspen.save(request["save"])
            except Exception as failure:  # noqa: BLE001
                save_error = f"{type(failure).__name__}: {failure}"

        out_streams, energies = _read_streams(aspen, model, names, ctx)
        unit_results = _read_units(aspen, model, ctx)

        return {
            "ok": True,
            "version": _version(),
            "converged": converged,
            "iterations": runs,
            "messages": messages + notes,
            "streams": out_streams,
            "energies": energies,
            "units": unit_results,
            "save_error": save_error,
        }
    finally:
        aspen.quit()


def _kmol_s(state: dict[str, Any], mws: dict[str, Any]) -> dict[str, float]:
    """A state's **mole fractions** as kmol/sec, from its mass flow (kg/s) and the compounds'
    molar masses (kg/kmol).

    The mixture's mean molar mass gives the total molar flow (mass / mean MW), and each
    compound's kmol/sec is that total times its mole fraction (the SI unit set's flow unit).
    Scaling the **mass** flow by the
    mole fraction and dividing by the molar mass (the first draft) is only right for a *mass*
    fraction: it skewed every feed toward the light components (a 0.96/0.04 benzene/propane
    feed went in as 0.93/0.07), which is what left library pumps reading a vapour feed.
    Components without a molar mass are left out.
    """
    kg_s = state.get("mass_flow_kg_s")
    if kg_s is None:
        return {}
    kg_s = float(kg_s)
    fractions = state.get("mole_fractions") or {}
    with_mw = {
        cid: float(fraction)
        for cid, fraction in fractions.items()
        if mws.get(cid)
    }
    if not with_mw:
        return {}
    mean_mw = sum(fraction * float(mws[cid]) for cid, fraction in with_mw.items())
    if mean_mw <= 0:
        return {}
    total_kmol_s = kg_s / mean_mw
    return {cid: total_kmol_s * fraction for cid, fraction in with_mw.items()}


def _tear_estimates(
    aspen: _Aspen, model: dict[str, Any], names: dict[str, str], mws: dict[str, Any],
    messages: list[str],
) -> None:
    """The recycles' first guesses, as Aspen's tear streams take them.

    Aspen closes a loop from its own tear iteration, but a loop whose tear stream starts empty
    never fills: every block on it reads a zero feed ("ZERO FEED TO BLOCK", the live install's
    words). The stream is first **declared** in the convergence tear table
    (``Data/Convergence/Tear/Input/STATE``: a
    table of SIDs; a sourced stream only takes inputs once it is a tear), then its temperature,
    pressure and molar flows are written from the model's guess (probe, 2026-11-16).
    """
    recycles = model.get("recycles") or []
    if not recycles:
        return
    table = aspen.find(r"\Data\Convergence\Tear\Input\STATE")
    if table is None:
        messages.append(
            "the convergence tear table is missing; the recycles start from zero and their "
            "blocks may see an empty feed")
        return
    for recycle in recycles:
        sid, guess = recycle.get("stream"), recycle.get("guess") or {}
        if not sid or not guess:
            continue
        try:
            held = [str(el.Name) for el in table.Elements]
            if sid not in held:
                table.Elements.InsertRow(0, 0)
                table.Elements.SetLabel(0, 0, False, sid)
        except Exception as failure:  # noqa: BLE001
            messages.append(
                f"{sid}: the tear stream was not declared ({type(failure).__name__}: "
                f"{failure}); its loop starts from zero")
            continue
        base = rf"\Data\Streams\{sid}\Input"
        temperature = guess.get("temperature_K")
        if temperature is None:
            # Aspen requires two of TEMP, PRES and VFRAC on a specified stream; a tear guess
            # that carries only the pressure fails input translation for the WHOLE flowsheet
            # ("AT LEAST TWO OUT OF TEMP, PRES AND VFRAC SHOULD BE SPECIFIED FOR SUBSTREAM:
            # MIXED", hda-1's S23 after its simulated values were dropped, 2026-11-18). The
            # temperature is a first guess only, so a cold start is the honest one.
            temperature = ISOTHERMAL_GUESS_K
        aspen.write(rf"{base}\TEMP\MIXED", float(temperature))
        if guess.get("pressure_Pa") is not None:
            aspen.write(rf"{base}\PRES\MIXED", float(guess["pressure_Pa"]))
        for cid, kmol_s in _kmol_s(guess, mws).items():
            name = names.get(cid, cid)
            ok, err = aspen.write(rf"{base}\FLOW\MIXED\{name}", kmol_s)
            if not ok:
                messages.append(f"{sid}: the tear estimate of {cid} was not written ({err})")


def _write_feeds(
    aspen: _Aspen, model: dict[str, Any], names: dict[str, str], mws: dict[str, Any],
    messages: list[str],
) -> None:
    """The feeds' conditions: TEMP (K), PRES (Pa) or VFRAC (a saturation feed, UNVERIFIED),
    and the flows in kmol/sec from the model's mass flow and mole fractions."""
    for s in model["streams"]:
        feed = s.get("feed")
        if not feed:
            continue
        sid = s["id"]
        if feed.get("vapor_fraction") is not None:
            ok, err = aspen.write_new(rf"\Data\Streams\{sid}\Input\VFRAC\MIXED",
                                      float(feed["vapor_fraction"]))
            if not ok:
                messages.append(f"{sid}: the vapour fraction was not written ({err})")
        elif feed.get("temperature_K") is not None:
            ok, err = aspen.write(rf"\Data\Streams\{sid}\Input\TEMP\MIXED",
                                  float(feed["temperature_K"]))
            if not ok:
                messages.append(f"{sid}: the temperature was not written ({err})")
        ok, err = aspen.write(rf"\Data\Streams\{sid}\Input\PRES\MIXED",
                              float(feed["pressure_Pa"]))
        if not ok:
            messages.append(f"{sid}: the pressure was not written ({err})")
        if not any(mws.get(cid) for cid in (feed.get("mole_fractions") or {})):
            messages.append(
                f"{sid}: no molar masses in the model's compounds; its flows are not written"
            )
            continue
        for cid, kmol_s in _kmol_s(feed, mws).items():
            ok, err = aspen.write(rf"\Data\Streams\{sid}\Input\FLOW\MIXED\{names.get(cid, cid)}",
                                  kmol_s)
            if not ok:
                messages.append(f"{sid}: the flow of {cid} was not written ({err})")


def _train_ratios(
    aspen: _Aspen, model: dict[str, Any], trains: dict[str, dict[str, Any]],
    messages: list[str],
) -> int:
    """A compressor train's stage pressures: with the solved inlet pressure, the stage
    pressures that reach the outlet pressure in even steps (the DWSIM worker's _pressures,
    mirrored). Returns how many extra runs were made."""
    runs = 0
    for uid, train in trains.items():
        spec = next(u["spec"] for u in model["units"] if u["id"] == uid)
        target = spec.get("outlet_pressure_Pa")
        if target is None:
            continue
        stages = train["stages"]
        inlet_sid = next(u["inlets"][0] for u in model["units"] if u["id"] == uid)
        for _ in range(TRAIN_PASSES):
            start = _num(aspen.read(rf"\Data\Streams\{inlet_sid}\Output\RES_PRES")) or 0.0
            if start <= 0 or start >= target:
                break
            ratio = (target / start) ** (1.0 / len(stages))
            changed = False
            for k, comp_id in enumerate(stages):
                want = start * ratio ** (k + 1)
                current = _num(aspen.read(rf"\Data\Blocks\{comp_id}\Input\PRES"))
                if current is None or abs(current - want) > 1e-9:
                    aspen.write(rf"\Data\Blocks\{comp_id}\Input\PRES", want)
                    changed = True
            if not changed:
                break
            run = aspen.run()
            runs += 1
            if run["timed_out"]:
                messages.append(f"{uid}: a train run timed out")
                break
    return runs


def _train_initial(
    aspen: _Aspen, trains: dict[str, dict[str, Any]], target_pa: dict[str, float]
) -> None:
    """A first guess for each train stage's outlet pressure (the inlet is unknown before the
    first run: an inlet at 1 bar is assumed, the guess is corrected from the run)."""
    for uid, train in trains.items():
        pressure_pa = target_pa.get(uid)
        if pressure_pa is None:
            continue
        stages = train["stages"]
        guess = pressure_pa ** (1.0 / len(stages))
        for k, comp_id in enumerate(stages):
            aspen.write(rf"\Data\Blocks\{comp_id}\Input\PRES", guess ** (k + 1))


def _balance_groups(
    aspen: _Aspen, model: dict[str, Any], groups: dict[str, list[str]], messages: list[str]
) -> list[str]:
    """Re-run each multi-stream exchanger until the free stream's heater duty balances the
    others (their outlet temperatures are given, so their duties are); return why not."""
    notes: list[str] = []
    for group_id, heaters in groups.items():
        u = next(u for u in model["units"] if u["id"] == group_id)
        temperatures = u["spec"].get("outlet_temperatures") or {}
        free = [sid for sid in u["inlets"] if sid not in temperatures]
        if not free:
            continue  # every temperature given: cheme's own check judges the imbalance
        heater = heaters[u["inlets"].index(free[0])]
        for _ in range(BALANCE_PASSES):
            duties = [_duty_of(aspen, h) for h in heaters if h != heater]
            if any(d is None for d in duties):
                notes.append(f"{group_id}: the fixed streams' duties are not available")
                break
            target = -sum(duties)
            aspen.try_tags(heater, ("DUTY",), target * KW_TO_W)
            run = aspen.run()
            if run["timed_out"]:
                notes.append(f"{group_id}: a balance run timed out")
                break
            got = _duty_of(aspen, heater)
            if got is None:
                notes.append(f"{group_id}: the free stream's duty is not available")
                break
            if abs(got - target) <= max(0.001 * abs(target), 0.05):
                break
        else:
            notes.append(f"{group_id}: the energy balance did not close within "
                         f"{BALANCE_PASSES} passes")
    return notes


def _duty_of(aspen: _Aspen, block: str) -> float | None:
    """A heater's duty in kW (QCALC, Watt under SI -> kW; positive heat added)."""
    value = _num(aspen.read(rf"\Data\Blocks\{block}\Output\QCALC"))
    return None if value is None else value / KW_TO_W


def _connect_column(aspen: _Aspen, u: dict[str, Any], messages: list[str]) -> None:
    """A rigorous column's products by role (distillate->D(OUT), bottoms->B(OUT), a partial
    condenser's vapor->V(OUT)), then its side draws by the free S(OUT) ports in order."""
    uid = u["id"]
    outlet_ports = sorted(
        (p for p in _ports(aspen, uid) if "(OUT)" in p.upper()), key=_port_key
    )
    products = dict(zip(list(u.get("roles") or []), u["outlets"], strict=False))
    drawn = u["outlets"][len(products):]
    side_ports = [p for p in outlet_ports if re.match(r"^S\d*\(", p.upper())]
    for role in ("vapor", "distillate", "bottoms"):
        sid = products.get(role)
        if sid is None:
            continue
        port = next(
            (p for p in outlet_ports if p.upper().startswith(ROLE_PORT_PREFIXES[role])),
            None,
        )
        if port is None:
            messages.append(f"{uid}: no {role} port to connect {sid} to")
            continue
        _connect(aspen, uid, port, sid, messages)
    for sid, port in zip(drawn, side_ports, strict=False):
        if port is None:
            messages.append(f"{uid}: no side-draw port to connect {sid} to")
            continue
        _connect(aspen, uid, port, sid, messages)


# -- the results ---------------------------------------------------------------------------------


def _read_streams(
    aspen: _Aspen, model: dict[str, Any], names: dict[str, str], ctx: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The material streams' results, and the energy streams' duties (the energy streams are
    the units' duties, keyed by the stream ids the model attaches to them; a compressor
    train's are its stages' power summed and its coolers' duties summed)."""
    by_name = {v: k for k, v in names.items()}
    streams: dict[str, Any] = {}
    for s in model["streams"]:
        if s["kind"] != "material" or s.get("internal"):
            continue
        sid = s["id"]
        temperature = _num(aspen.read(rf"\Data\Streams\{sid}\Output\RES_TEMP"))
        pressure = _num(aspen.read(rf"\Data\Streams\{sid}\Output\RES_PRES"))
        mass_flow = _num(aspen.read(rf"\Data\Streams\{sid}\Output\RES_MASSFLOW"))
        molar_flow = _num(aspen.read(rf"\Data\Streams\{sid}\Output\RES_MOLEFLOW"))
        fractions: dict[str, float] = {}
        node = aspen.find(rf"\Data\Streams\{sid}\Output\MOLEFRAC\MIXED")
        if node is not None:
            for element in node.Elements:
                value = _num(element.Value)
                cid = by_name.get(element.Name)
                if cid is not None and value is not None:
                    fractions[cid] = value
        # RES_VFRAC is the vapour fraction; VFRAC and VFRAC_OUT are flags (1 = results
        # present), so reading them first reported 0 for every stream, vapour or not
        # (probe, 2026-11-16: water at 150 degC reads 1.0 at 0.5 bar and 0.0 at 5 bar)
        vapour = _num(aspen.read(rf"\Data\Streams\{sid}\Output\RES_VFRAC"))
        # the mixture enthalpy: VAP_ENTH/LIQ_ENTH are real (J/kmol, formation included, SI);
        # HMX/HMX_MASS/HMX_FLOW are flags reading 1 (probe, 2026-11-16). The mean molar mass
        # comes from the stream's own mass and molar flows (kg/s over kmol/s = kg/kmol).
        vapour_fraction = vapour if vapour is not None else 0.0
        vap = _num(aspen.read(rf"\Data\Streams\{sid}\Output\VAP_ENTH"))
        liq = _num(aspen.read(rf"\Data\Streams\{sid}\Output\LIQ_ENTH"))
        molar = None
        if vap is not None and liq is not None:
            molar = vapour_fraction * vap + (1.0 - vapour_fraction) * liq
        elif vap is not None and vapour_fraction >= 0.999:
            molar = vap
        elif liq is not None and vapour_fraction <= 0.001:
            molar = liq
        enthalpy = None
        if molar is not None and mass_flow and molar_flow:
            mean_mw = mass_flow / molar_flow  # kg/s over kmol/s
            if mean_mw > 0:
                enthalpy = molar / mean_mw / 1000.0  # J/kmol -> kJ/kg
        streams[sid] = {
            "mass_enthalpy_kJ_kg": enthalpy,
            "temperature_K": temperature,
            "pressure_Pa": pressure,
            "mass_flow_kg_s": mass_flow,
            "molar_flow_mol_s": None if molar_flow is None else molar_flow * 1000.0,
            "mole_fractions": fractions,
            "vapor_fraction": vapour,
        }
    energies: dict[str, Any] = {}
    for u in model["units"]:
        uid = u["id"]
        if uid in ctx["trains"]:
            train = ctx["trains"][uid]
            power = [_work_of(aspen, c, "compressor") for c in train["stages"]]
            cooling = [_duty_of(aspen, c) for c in train["coolers"]]
            for role, stream_id in (u.get("energies") or {}).items():
                if not stream_id:
                    continue
                if role == "energy" and any(p is not None for p in power):
                    energies[stream_id] = {"duty_kW": sum(p for p in power if p is not None)}
                elif role == "cooling" and any(c is not None for c in cooling):
                    # what the coolers take out of the gas (negative, as the DWSIM worker's
                    # cooling_kW holds)
                    energies[stream_id] = {"duty_kW": sum(c for c in cooling if c is not None)}
            continue
        if uid in ctx["groups"]:
            continue  # a multi-stream exchanger carries no energy streams
        for role, stream_id in (u.get("energies") or {}).items():
            if not stream_id:
                continue
            duty = _unit_energy(aspen, u, role)
            if duty is not None:
                energies[stream_id] = {"duty_kW": duty}
    return streams, energies


def _unit_energy(aspen: _Aspen, u: dict[str, Any], role: str) -> float | None:
    """The duty of one energy stream of unit *u*, positive into the unit (the convention the
    DWSIM worker's EnergyFlow holds and run._into_unit corrects by the stream's direction)."""
    kind, uid = u["type"], u["id"]
    if kind in ("heater", "cooler"):
        # QCALC is signed (positive added, a cooler's negative); unlike DWSIM's Cooler, whose
        # DeltaQ reads positive for heat removed, it needs no flip
        return _duty_of(aspen, uid)
    if kind in ("compressor", "pump", "expander"):
        return _work_of(aspen, uid, kind)
    if kind == "flash":
        return _duty_of(aspen, uid)
    if kind in ("shortcut_column", "distillation_column"):
        key = {"reboiler": "REB_DUTY", "condenser": "COND_DUTY"}.get(role)
        if key is None:
            return None
        value = _num(aspen.read(rf"\Data\Blocks\{uid}\Output\{key}"))
        # both duties leave the column: the positive-into-the-unit convention is negative here
        return None if value is None else -abs(value) / KW_TO_W
    if kind in REACTORS.values():
        return _duty_of(aspen, uid)
    return None


#: W -> kW (under SI the tree's BRAKE_POWER reads Watt; UnitString verified on the live
#: install, 2026-11-16: a 1->5 bar benzene compressor reports 75 530 W)
W_TO_KW = 1.0 / KW_TO_W


def _work_of(aspen: _Aspen, uid: str, kind: str) -> float | None:
    """A machine's power in kW, positive into the unit (a compressor, a pump) and negative out
    of it (an expander). V14's tag is BRAKE_POWER in Watt under SI (no WCALC/BHPW on this
    tree)."""
    value = _num(aspen.read(rf"\Data\Blocks\{uid}\Output\BRAKE_POWER"))
    if value is None:
        return None
    power = value * W_TO_KW
    return -power if kind == "expander" else power


def _read_units(
    aspen: _Aspen, model: dict[str, Any], ctx: dict[str, Any]
) -> dict[str, Any]:
    """Every model unit's results, in the shape the DWSIM worker returns (``duty_kW``, the
    columns' keys, the reactors' extents; a train also ``cooling_kW``; a multi-stream
    exchanger ``imbalance_kW`` and ``side_duties_kW``)."""
    results: dict[str, Any] = {}
    groups, trains = ctx["groups"], ctx["trains"]
    train_blocks = {b for t in trains.values() for b in t["stages"] + t["coolers"] + t["drains"]}
    for u in model["units"]:
        uid, kind = u["id"], u["type"]
        if uid in train_blocks or uid in groups:
            continue
        if kind in ("heater", "cooler", "pump", "compressor", "expander", "flash"):
            results[uid] = {"duty_kW": _unit_energy(aspen, u, "energy")}
        elif kind == "splitter":
            results[uid] = {"duty_kW": None}
        elif kind == "component_separator":
            results[uid] = {"duty_kW": None}  # SEP: the outlets take the inlet's conditions
        elif kind == "heat_exchanger":
            results[uid] = {"duty_kW": _duty_of(aspen, uid)}
        elif kind in ("shortcut_column", "distillation_column"):
            results[uid] = _column_results(aspen, u)
        elif kind in REACTORS.values():
            results[uid] = {"duty_kW": _duty_of(aspen, uid)}
    for uid, train in trains.items():
        spec = next(u for u in model["units"] if u["id"] == uid)
        power = [_work_of(aspen, c, "compressor") for c in train["stages"]]
        cooling = []
        for cooler in train["coolers"]:
            value = _duty_of(aspen, cooler)
            cooling.append(None if value is None else -value)
        results[uid] = {
            "duty_kW": (sum(p for p in power if p is not None) if any(
                p is not None for p in power) else None),
            "cooling_kW": (sum(c for c in cooling if c is not None) if any(
                c is not None for c in cooling) else None),
        }
        del spec
    for group_id, heaters in groups.items():
        duties = [_duty_of(aspen, h) for h in heaters]
        results[group_id] = {
            "duty_kW": (sum(d for d in duties if d is not None and d > 0) or None),
            "imbalance_kW": (sum(duties) if all(d is not None for d in duties) else None),
            "side_duties_kW": duties,
        }
    return results


def _column_results(aspen: _Aspen, u: dict[str, Any]) -> dict[str, Any]:
    """A column's results: duties (Watt under SI -> kW, magnitudes of what leaves the column), the
    reflux ratio, the top and bottom stage temperatures (Output\\B_TEMP's first and last
    entries, K under SI; the profile enumeration ai2aspen verified)."""
    uid, spec, kind = u["id"], u["spec"], u["type"]
    condenser = spec.get("condenser", "total")
    cond_duty = _num(aspen.read(rf"\Data\Blocks\{uid}\Output\COND_DUTY"))
    reb_duty = _num(aspen.read(rf"\Data\Blocks\{uid}\Output\REB_DUTY"))
    row: dict[str, Any] = {}
    if kind == "shortcut_column":
        return {
            "condenser_kW": None if cond_duty is None else abs(cond_duty) / KW_TO_W,
            "reboiler_kW": None if reb_duty is None else abs(reb_duty) / KW_TO_W,
            "min_reflux": _num(aspen.read(rf"\Data\Blocks\{uid}\Output\MIN_REFLUX")),
            "min_stages": _num(aspen.read(rf"\Data\Blocks\{uid}\Output\MIN_STAGES")),
            "stages": _num(aspen.read(rf"\Data\Blocks\{uid}\Output\ACT_STAGES")),
        }
    if condenser != "none":
        row["condenser_kW"] = None if cond_duty is None else abs(cond_duty) / KW_TO_W
    else:
        row["top_residual_kW"] = None if cond_duty is None else cond_duty / KW_TO_W
    row["reboiler_kW"] = None if reb_duty is None else abs(reb_duty) / KW_TO_W
    ratio = None
    for tag in ("MOLE_RR", "MASS_RR", "BASIS_RR"):  # UNVERIFIED which Output tag RADFRAC fills
        ratio = _num(aspen.read(rf"\Data\Blocks\{uid}\Output\{tag}"))
        if ratio is not None:
            break
    if ratio is None and condenser != "none":
        ratio = _num(aspen.read(rf"\Data\Blocks\{uid}\Input\BASIS_RR"))
    row["reflux_ratio"] = ratio
    profile = aspen.find(rf"\Data\Blocks\{uid}\Output\B_TEMP")
    if profile is not None:
        stages = [(_num(element.Value), element.Name) for element in profile.Elements]
        stages = [(t, n) for t, n in stages if t is not None]
        if stages:
            row["top_temperature_K"] = stages[0][0]
            row["bottom_temperature_K"] = stages[-1][0]
    return row


def _version() -> str:
    """The Aspen Plus version its COM registration carries (ai2aspen env_check's route: the
    local server's path)."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{PROG_ID}\CLSID") as key:
            clsid = winreg.QueryValue(key, None)
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"CLSID\{clsid}\LocalServer32") as key:
            server = winreg.QueryValue(key, None) or ""
        found = re.search(r"Aspen Plus V([0-9.]+)", server)
        if found:
            return f"Aspen Plus V{found.group(1)}"
        return server.strip() or "Aspen Plus (COM)"
    except Exception:  # noqa: BLE001 - the results stand without a version string
        return "Aspen Plus (COM)"


def main() -> None:
    try:
        request = json.loads(sys.stdin.read())
    except json.JSONDecodeError as failure:
        print(json.dumps({"ok": False, "error": f"the request is not JSON: {failure}"}))
        return
    try:
        result = solve(request)
    except LookupError as failure:
        print(json.dumps({"ok": False, "error": str(failure)}))
        return
    except ImportError as failure:
        print(json.dumps({
            "ok": False,
            "error": f"pywin32 is not in this Python ({failure}); pip install pywin32",
        }))
        return
    except Exception as failure:  # noqa: BLE001 - the error travels to the caller as JSON
        print(json.dumps({"ok": False, "error": f"{type(failure).__name__}: {failure}"}))
        return
    print(json.dumps(result))


if __name__ == "__main__":
    main()
