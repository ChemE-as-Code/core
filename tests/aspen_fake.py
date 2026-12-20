"""A fake Aspen Plus COM tree, host and process control for the Aspen tests (ADR 0097).

The fake replays a synthetic ``cheme/aspen-capture/v1`` capture: invented numbers and invented
message texts, never Aspen's own. Its structure follows what Aspen Plus V14 (40.0.0.359) did in
the verify-live session (``docs/framework/aspen-verify-live.md``): the tree paths, the whole
status codes, the ``UnitString`` spellings and the node kinds. A stored model opens with every
block not run (2105474) and no results; a block's ``Output`` folder holds unitless placeholders
(0) whether or not it has results; the unit-row attribute counts from 1 and
``Unit Table.Elements.Item`` from 0; ``SetValueAndUnit`` takes the unit's column; a clamped
write is kept silently; codes and results change only when a run finishes; the engine
(``apmain.exe``) starts when the model is opened; ``Close`` ends the server, so a ``Quit``
after it fails as disconnected; and every call is recorded.
"""

from __future__ import annotations

import copy
import json
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from chemeascode.integrations import aspen_worker
from chemeascode.integrations.aspen_session import ProcessIdentity

RPC_E_CALL_REJECTED = aspen_worker.RPC_E_CALL_REJECTED
RPC_E_DISCONNECTED = aspen_worker.RPC_E_DISCONNECTED

#: Whole status codes seen on V14 (verify-live items 8 and 9).
CLEAN = 8321  # SUCCESS + INPUT_COMPLETE + ENABLED
WARNINGS = 8324  # WARNINGS + INPUT_COMPLETE + ENABLED
ERRORS = 8352  # ERRORS + INPUT_COMPLETE + ENABLED
NOT_RUN = 2105474  # NOT_RUN + ENABLED + INPUT_COMPLETE + NORESULTS
INPUT_INCOMPLETE = 2105410
LOOP_CONVERGED = 129  # a user convergence block; a system one ($OLVER) reads 513
LOOP_AT_CAP = 160
LOOP_NOT_RUN = 2097282

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/process-simulation"
FEED = "\\Data\\Streams\\FEED"

SIMULATION = r"""
schema: cheme/simulation/v1
kind: simulation
simulator: aspen-plus
aspen:
  model: compressed air (reviewed Aspen Plus model)
  release: V14
  input: aspen/air.bkp
  files: [aspen/air.bkp]
  mappings:
    streams: {FEED: S1, HOT: S2, COOL: S3, HPAIR: S4, PLAIR: S5}
  components: {N2: NITROGEN, O2: OXYGEN, AR: ARGON}
  writes:
    - path: \Data\Streams\FEED\Input\TEMP\MIXED
      unit: C
      from: {stream: S1, quantity: temperature}
    - path: \Data\Streams\FEED\Input\PRES\MIXED
      unit: bar
      from: {stream: S1, quantity: pressure}
    - path: \Data\Streams\FEED\Input\TOTFLOW\MIXED
      unit: kg/hr
      require: [{path: \Data\Streams\FEED\Input\FLOWBASE\MIXED, token: MASS}]
      from: {stream: S1, quantity: flow}
    - path: \Data\Streams\FEED\Input\FLOW\MIXED\{component}
      basis: mole_fraction
      require: [{path: \Data\Streams\FEED\Input\BASIS\MIXED, token: MOLE-FRAC}]
      from: {stream: S1, quantity: composition}
  outputs:
    - path: \Data\Streams\{stream}\Output\RES_TEMP
      unit: C
      to: {streams: [S2, S3, S4, S5], quantity: temperature}
    - path: \Data\Streams\{stream}\Output\RES_PRES
      unit: bar
      to: {streams: [S2, S3, S4, S5], quantity: pressure}
    - path: \Data\Streams\{stream}\Output\RES_MASSFLOW
      unit: kg/hr
      to: {streams: [S2, S3, S4, S5], quantity: flow}
    - path: \Data\Streams\{stream}\Output\MOLEFRAC\MIXED\{component}
      basis: mole_fraction
      to: {streams: [S2, S3, S4, S5], quantity: composition}
  compare:
    - path: \Data\Streams\FEED\Output\RES_TEMP
      unit: C
      against: {stream: S1, quantity: temperature}
      tolerance: {absolute: 0.01}
"""


def example_plan(root: Path) -> dict[str, Any]:
    """The resolved plan of :data:`SIMULATION` for a copy of the example at *root*."""
    import shutil

    import yaml

    from chemeascode.domains.process.model import load
    from chemeascode.domains.process.simulation import aspen
    from chemeascode.domains.process.simulation.schema import Simulation

    shutil.copytree(EXAMPLE, root)
    process, _ = load(root)
    config = Simulation.model_validate(yaml.safe_load(SIMULATION)).aspen
    return aspen.build_plan(config, process, "design")


STARTED = "2026-12-10T10:00:00.0000000Z"


class ComError(Exception):
    """Stands in for ``pywintypes.com_error``: the HRESULT is the first argument."""

    def __init__(self, hresult: int, text: str = "Exception occurred."):
        super().__init__(hresult, text)


def synthetic() -> dict[str, Any]:
    """The compressed-air example (``examples/process-simulation``) as an invented Aspen model:
    streams FEED, HOT, COOL, HPAIR, PLAIR and blocks K1, E1, X1."""
    nodes: list[dict[str, Any]] = []

    def stream(sid, temp, pres, flow, fracs, inputs=()):
        out = f"\\Data\\Streams\\{sid}\\Output"
        nodes.extend(
            [
                {"path": f"{out}\\RES_TEMP", "unit_string": "C", "after_run": temp},
                {"path": f"{out}\\RES_PRES", "unit_string": "bar", "after_run": pres},
                {"path": f"{out}\\RES_MASSFLOW", "unit_string": "kg/hr", "after_run": flow},
                {"path": f"{out}\\RES_MOLEFLOW", "unit_string": "kmol/hr", "after_run": flow / 29},
            ]
        )
        for name, x in fracs.items():
            nodes.append({"path": f"{out}\\MOLEFRAC\\MIXED\\{name}", "after_run": x})
        for sub, spec in inputs:
            nodes.append({"path": f"\\Data\\Streams\\{sid}\\Input\\{sub}", **spec})

    air = {"NITROGEN": 0.7812, "OXYGEN": 0.2096, "ARGON": 0.0092}
    stream(
        "FEED",
        25.0,
        1.01325,
        1000.0,
        air,
        [
            ("TEMP\\MIXED", {"value": 20.0, "unit_string": "C", "unit_row": 22}),
            ("PRES\\MIXED", {"value": 1.0, "unit_string": "bar", "unit_row": 20}),
            ("TOTFLOW\\MIXED", {"value": 900.0, "unit_string": "kg/hr", "unit_row": 10}),
            ("FLOWBASE\\MIXED", {"value": "MASS"}),
            ("BASIS\\MIXED", {"value": "MOLE-FRAC"}),
            *[(f"FLOW\\MIXED\\{c}", {"value": 0.3}) for c in air],
        ],
    )
    stream("HOT", 330.0, 8.0, 1000.0, air)
    stream("COOL", 35.0, 7.8, 1000.0, air)
    stream("HPAIR", 35.0, 7.8, 700.0, air)
    stream("PLAIR", 35.0, 7.8, 300.0, air)
    nodes += [
        {"path": "\\Data\\Blocks\\K1\\Output\\BRAKE_POWER", "unit_string": "kW", "after_run": 95.0},
        {"path": "\\Data\\Blocks\\E1\\Output\\QCALC", "unit_string": "kW", "after_run": -82.0},
        {"path": "\\Data\\Blocks\\X1\\Output\\FRAC", "after_run": 0.7},
        {"path": "\\Data\\Results Summary\\Run-Status\\Output\\PER_ERROR", "after_run": 1},
    ]
    for block in ("K1", "E1", "X1"):
        out = f"\\Data\\Blocks\\{block}\\Output"
        # every block reports its enthalpy balance; a unitless placeholder stays at 0
        nodes.append({"path": f"{out}\\BAL_ENTH_OUT", "unit_string": "kW", "after_run": 10.0})
        nodes.append({"path": f"{out}\\ROWSTAT", "value": 0, "placeholder": True})
    return {
        "schema": "cheme/aspen-capture/v1",
        "synthetic": True,
        "release": "V14",
        "version": "40.0.0.1234",
        "property_method": "PENG-ROB",
        "components": list(air),
        # rows and column orders as V14 lists them (TEMPERATURE names K twice; the first counts)
        "unit_table": {
            "MASS-FLOW": {"row": 10, "units": ["kg/sec", "lb/hr", "kg/hr"]},
            "PRESSURE": {"row": 20, "units": ["N/sqm", "psia", "atm", "lbf/sqft", "bar"]},
            "TEMPERATURE": {"row": 22, "units": ["K", "F", "K", "C", "R"]},
        },
        "nodes": nodes,
        "blocks": [
            {"id": "K1", "code_after_run": CLEAN},
            {"id": "E1", "code_after_run": CLEAN},
            {"id": "X1", "code_after_run": CLEAN},
        ],
        "convergence": [],
        "convergence_defaults": {"WEG_MAXIT": 30, "BR_MAXIT": 30, "SEC_MAXIT": 30},
        "engine": {"run_polls": 2},
    }


@dataclass
class Script:
    """Scripted behaviour, all off by default."""

    hang_run: bool = False
    raise_on: dict[str, int] = field(default_factory=dict)  # method -> HRESULT
    clamp: dict[str, float] = field(default_factory=dict)  # path -> the value Aspen keeps
    overwrite_during_run: dict[str, Any] = field(default_factory=dict)
    unit_override: dict[str, str] = field(default_factory=dict)  # path -> UnitString
    call_rejected_polls: int = 0
    polls: int = 0
    quit_leaves_server: bool = False  # the server outlives Close and Quit
    close_keeps_server: bool = False  # Close leaves the server for Quit (seen after a write)
    calls: list[tuple[Any, ...]] = field(default_factory=list)


class FakeElements:
    def __init__(
        self,
        children: list[FakeNode],
        by_int: dict[int, FakeNode] | None,
        two_dimensional: bool = False,
    ):
        self._children, self._by_int = children, by_int
        self._two_dimensional = two_dimensional

    @property
    def Count(self) -> int:
        return len(self._children)

    def __iter__(self):
        return iter(self._children)

    def Item(self, key: Any) -> FakeNode | None:
        if isinstance(key, int):
            if self._two_dimensional:  # V14: one index on a pair list gives None (core#593)
                return None
            return self._by_int[key] if self._by_int is not None else self._children[key]
        for child in self._children:
            if child.Name == key:
                return child
        raise ComError(-2147352567, f"no element {key}")


class FakeNode:
    def __init__(self, app: FakeAspenPlus, path: str):
        self._app, self.path = app, path
        self.Name = path.rsplit("\\", 1)[-1]
        self.value: Any = None
        self.unit_string: str | None = None
        self.unit_row: int | None = None
        self.code: int | None = None
        self.children: list[FakeNode] = []
        self.by_int: dict[int, FakeNode] | None = None
        self.two_dimensional = False

    def FindNode(self, path: str) -> FakeNode | None:
        return self._app.nodes.get(path)

    @property
    def Value(self) -> Any:
        return self.value

    @Value.setter
    def Value(self, value: Any) -> None:
        self._app.script.calls.append(("Value=", self.path, value))
        self.value = self._app.script.clamp.get(self.path, value)

    @property
    def UnitString(self) -> str | None:
        return self._app.script.unit_override.get(self.path, self.unit_string)

    @property
    def Elements(self) -> FakeElements:
        return FakeElements(self.children, self.by_int, self.two_dimensional)

    def AttributeValue(self, attribute: int) -> Any:
        return {12: self.code, 2: self.unit_row}.get(attribute)

    def SetValueAndUnit(self, value: float, column: int) -> None:
        self._app.script.calls.append(("SetValueAndUnit", self.path, value, column))
        if "SetValueAndUnit" in self._app.script.raise_on:
            raise ComError(self._app.script.raise_on["SetValueAndUnit"])
        self.unit_string = self._app.rows[self.unit_row][column - 1]
        self.value = self._app.script.clamp.get(self.path, value)


class FakeEngine:
    def __init__(self, app: FakeAspenPlus, polls: int):
        self._app, self._polls, self._done = app, polls, 0
        self.running = False

    def Reinit(self, what: int) -> None:
        self._app.script.calls.append(("Reinit", what))
        self._app.reinit()

    def Run2(self, asynchronous: int) -> None:
        self._app.script.calls.append(("Run2", asynchronous))
        self.running, self._done = True, 0

    @property
    def IsRunning(self) -> bool:
        script = self._app.script
        script.polls += 1
        if script.call_rejected_polls:
            script.call_rejected_polls -= 1
            raise ComError(RPC_E_CALL_REJECTED, "Call was rejected by callee.")
        if self.running and not script.hang_run:
            self._done += 1
            if self._done >= self._polls:
                self.running = False
                self._app.finish()
        return self.running

    def Stop(self) -> None:
        self._app.script.calls.append(("Stop",))
        self.running = False


class FakeAspenPlus:
    """``IHapp`` with the ``IHNode`` tree of a capture."""

    def __init__(self, data: dict[str, Any] | None = None, script: Script | None = None):
        self.data = copy.deepcopy(data if data is not None else synthetic())
        self.script = script or Script()
        self.world: World | None = None
        self.server_pid: int | None = None
        self.nodes: dict[str, FakeNode] = {}
        self.rows: dict[int, list[str]] = {}
        self._after: dict[str, Any] = {}
        self._codes: dict[str, Any] = {}
        self._coded: list[str] = []
        self._results: set[str] = set()
        self._placeholders: set[str] = set()
        self.disconnected = False
        self.SuppressDialogs = 0
        self.visible = True
        self.Tree = self.node("")
        self.Engine = FakeEngine(self, int(self.data.get("engine", {}).get("run_polls", 2)))
        self._build()

    @property
    def Visible(self) -> bool:
        return self.visible

    @Visible.setter
    def Visible(self, value: bool) -> None:
        self.script.calls.append(("Visible", value))
        self.visible = value

    def node(self, path: str) -> FakeNode:
        if path not in self.nodes:
            self.nodes[path] = FakeNode(self, path)
            if path:
                self.node(path.rsplit("\\", 1)[0]).children.append(self.nodes[path])
        return self.nodes[path]

    def _build(self) -> None:
        data = self.data
        table = self.node("\\Unit Table")
        table.by_int = {}
        for quantity, spec in data.get("unit_table", {}).items():
            row = self.node(f"\\Unit Table\\{quantity}")
            table.by_int[spec["row"] - 1] = row  # the attribute counts from 1, Item from 0
            self.rows[spec["row"]] = spec["units"]
            for column, unit in enumerate(spec["units"], start=1):
                made = self.node(f"\\Unit Table\\{quantity}\\{unit}")
                made.value = made.value if made.value is not None else column
        for name in data.get("components", []):
            self.node(f"\\Data\\Components\\Specifications\\Input\\TYPE\\{name}").value = "CONV"
        self.node("\\Data\\Properties\\Specifications\\Input\\GOPSETNAME").value = data.get(
            "property_method"
        )
        # A stored model opens with no results: a result node starts empty (an input or a
        # placeholder at its value) and every block not run, until a run finishes.
        for spec in data.get("nodes", []):
            made = self.node(spec["path"])
            made.value = spec.get("value")
            made.unit_string = spec.get("unit_string")
            made.unit_row = spec.get("unit_row")
            if spec.get("placeholder"):
                self._placeholders.add(spec["path"])
            if "after_run" in spec:
                self._after[spec["path"]] = spec["after_run"]
        for block in data.get("blocks", []):
            path = block.get("path") or f"\\Data\\Blocks\\{block['id']}"
            self.node(path).code = block.get("code", NOT_RUN)
            self._coded.append(path)
            self._after[self.node(f"{path}\\Output\\BLKMSG").path] = block.get("message")
            outputs = [c.path for c in self.node(f"{path}\\Output").children]
            self._results.update(outputs)
            if block.get("ran") is False:  # the run skips it: whatever it holds is left over
                for child in outputs:
                    self._after.pop(child, None)
                continue
            self._codes[path] = block.get("code_after_run")
            if block.get("no_results"):
                for child in outputs:
                    if child not in self._placeholders:
                        self._after[child] = None
            self._after[f"{path}\\Output\\BLKMSG"] = block.get("message")
        for conv in data.get("convergence", []):
            path = f"\\Data\\Convergence\\Convergence\\{conv['id']}"
            self.node(path).code = LOOP_NOT_RUN
            self._coded.append(path)
            self._codes[path] = conv.get("code_after_run")
            self._after[self.node(f"{path}\\Output\\TOT_ITER").path] = conv.get("tot_iter")
            if conv.get("maxit") is not None:  # a system block ($OLVER) has no Input folder
                self.node(f"{path}\\Input\\MAXIT").value = conv.get("maxit")
        for keyword, value in data.get("convergence_defaults", {}).items():
            self.node(f"\\Data\\Convergence\\Conv-Options\\Input\\{keyword}").value = value
        for kind, entries in data.get("flowsheeting", {}).items():
            for name, entry in entries.items():
                path = f"\\Data\\Flowsheeting Options\\{kind}\\{name}"
                self.node(path).code = entry.get("code", NOT_RUN)
                self._coded.append(path)
                self._codes[path] = entry.get("code_after_run", CLEAN)
                for i, target in enumerate(entry.get("targets", [])):
                    self.node(f"{path}\\Input\\TARGETS\\T{i}").value = target

    def reinit(self) -> None:
        """What ``Engine.Reinit(4)`` did on V14: every result empty, every block not run; the
        placeholders stay."""
        for path in self._results | set(self._after):
            if path not in self._placeholders:
                self.nodes[path].value = None
        for path in self._coded:
            loop = path.startswith("\\Data\\Convergence\\")
            self.nodes[path].code = LOOP_NOT_RUN if loop else NOT_RUN

    def finish(self) -> None:
        for path, value in self._after.items():
            self.nodes[path].value = value
        for path, code in self._codes.items():
            self.nodes[path].code = code
        for path, value in self.script.overwrite_during_run.items():
            self.node(path).value = value

    def InitFromArchive2(self, path: str) -> None:
        self.script.calls.append(("InitFromArchive2", path, self.SuppressDialogs))
        if "InitFromArchive2" in self.script.raise_on:
            raise ComError(self.script.raise_on["InitFromArchive2"])
        if self.world is not None and self.server_pid:  # the engine starts with the model
            self.world.start("apmain.exe", parent=self.server_pid, embedding=False)

    def _end_server(self) -> None:
        if self.world is not None and self.server_pid and not self.script.quit_leaves_server:
            self.world.exit(self.server_pid)
            self.disconnected = True

    def Close(self) -> None:
        self.script.calls.append(("Close",))
        if not self.script.close_keeps_server:
            self._end_server()

    def Quit(self) -> None:
        self.script.calls.append(("Quit",))
        if self.disconnected:
            raise ComError(
                RPC_E_DISCONNECTED, "The object invoked has disconnected from its clients."
            )
        self._end_server()


class World:
    """The processes of a fake Windows machine, shared by the host and the process control."""

    def __init__(self, processes: list[dict[str, Any]] | None = None):
        self.processes = {p["pid"]: p for p in processes or []}
        self.killed: list[int] = []
        self.next_pid = 5000

    def start(self, image="AspenPlus.exe", *, session=1, parent=None, embedding=True):
        self.next_pid += 1
        made = {
            "pid": self.next_pid,
            "image": image,
            "created": STARTED,
            "session": session,
            "command_line": f'"C:\\AspenTech\\{image}"' + (" -Embedding" if embedding else ""),
            "parent": parent,
        }
        self.processes[made["pid"]] = made
        return made

    def exit(self, pid: int) -> None:
        for child in [p for p in self.processes.values() if p.get("parent") == pid]:
            self.exit(child["pid"])
        self.processes.pop(pid, None)

    def snapshot(self, image: str) -> list[dict[str, Any]]:
        name = image.replace("\\", "/").rsplit("/", 1)[-1].lower()
        return [dict(p) for p in self.processes.values() if p["image"].lower() == name]


@dataclass
class FakeHost:
    """The worker's view of Windows, for one fake session."""

    app: FakeAspenPlus
    world: World = field(default_factory=World)
    version: str | None = "40.0.0.1234"
    registered: bool = True
    servers: int = 1  # new Aspen servers that appear when the worker connects
    licence_hresult: int | None = None
    # V14 without SYSTEMDRIVE: the server starts, then activation fails after 30 s
    activation_hresult: int | None = None
    released: bool = False

    def registry(self, progid):
        if not self.registered:
            return None
        return "{00000000-0000-0000-0000-000000000040}", "C:\\AspenTech\\AspenPlus.exe"

    def file_version(self, image):
        return self.version

    def languages(self):
        return {"windows_ui": 1033, "locale": "en-US"}

    def snapshot(self, image):
        return self.world.snapshot(image)

    def children(self, pid):
        return [dict(p) for p in self.world.processes.values() if p.get("parent") == pid]

    def own_session(self):
        return 1

    def server_pid(self, app):
        return None

    def connect(self, progid):
        self.app.script.calls.append(("connect", progid))
        if self.licence_hresult is not None:
            raise ComError(self.licence_hresult, "licence")
        self.app.world = self.world
        for _ in range(self.servers):
            self.app.server_pid = self.world.start()["pid"]
        if self.activation_hresult is not None:
            raise ComError(self.activation_hresult, "server execution failed")
        return self.app

    def release(self):
        self.released = True


# -- the transport's side -----------------------------------------------------------------------


class FakeChild:
    def __init__(self, pid: int, code: int | None):
        self.pid, self.code = pid, code
        self.killed = False

    def wait(self, timeout=None):
        if self.code is None and not self.killed:
            raise subprocess.TimeoutExpired("aspen_worker.py", timeout)
        return self.code if self.code is not None else -9

    def kill(self):
        self.killed = True


class FakeControl:
    """The transport's process API over a :class:`World`. *behave* stands in for the worker
    process: it gets the argument list, the working directory and the log, and returns an exit
    code, or None to hang."""

    def __init__(self, world: World, behave):
        self.world, self.behave = world, behave
        self.spawned: list[tuple[list[str], dict[str, str], Path]] = []

    def identity(self, pid):
        return ProcessIdentity.read(self.world.processes.get(pid))

    def session(self):
        return 1

    def kill_tree(self, pid):
        self.world.killed.append(pid)
        self.world.exit(pid)

    def spawn(self, argv, env, cwd, log):
        self.spawned.append((argv, env, cwd))
        worker = self.world.start("python.exe", embedding=False)
        code = self.behave(argv, cwd, log)
        if code is not None:
            self.world.exit(worker["pid"])
        return FakeChild(worker["pid"], code)


def in_process_worker(app: FakeAspenPlus, world: World, host_class=None, **host):
    """A *behave* for :class:`FakeControl` that runs core's worker on the fake Aspen."""
    host_class = host_class or FakeHost

    def behave(argv, cwd, log):
        request_path, response_path, session_path, budget = argv[-4:]
        request = json.loads(Path(request_path).read_text(encoding="utf-8"))
        result = aspen_worker.run(
            request,
            host=host_class(app, world, **host),
            session=aspen_worker.SessionFile(Path(session_path)),
            evidence=Path(request["evidence"]),
            deadline=time.monotonic() + float(budget),
            sleep=lambda s: None,
        )
        Path(response_path).write_text(json.dumps(result), encoding="utf-8")
        return 0

    return behave


class SubprocessControl:
    """Spawns for real, so the staged worker's own ``main`` runs (it needs pywin32, absent
    here); identities never match, so nothing is killed."""

    def __init__(self):
        self.killed: list[int] = []

    def identity(self, pid):
        return None

    def session(self):
        return None

    def kill_tree(self, pid):
        self.killed.append(pid)

    def spawn(self, argv, env, cwd, log):
        return subprocess.Popen(
            argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT
        )
