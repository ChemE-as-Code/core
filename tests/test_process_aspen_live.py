"""Aspen Plus V14 live (ADR 0097, docs/framework/aspen-verify-live.md): the real worker and
transport on AspenTech's own shipped examples. Runs only on a licensed Windows machine with
``CHEME_ASPEN_TESTS=1`` and ``CHEME_ASPEN_PYTHON`` set to a Python with pywin32.

The examples are copied from the Aspen installation into a temporary plant for each test and
never leave it; nothing of theirs is committed. ``testprob.bkp`` is the benzene hydrogenation
in ``Favorites`` (a Wegstein tear ``CV`` around a design spec), the cumene plant is
``GUI/Examples/Energy Analysis/2.1 Cumene Plant Base Case Model.bkp`` (its design spec ``DS-1``
varies the boiler feed water ``BFW``). A test plant maps only what each test needs.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("CHEME_ASPEN_TESTS") != "1" or sys.platform != "win32",
    reason="live Aspen Plus tests: set CHEME_ASPEN_TESTS=1 on a licensed Windows machine",
)

PROGID = "Apwn.Document.40.0"
CUMENE = "GUI/Examples/Energy Analysis/2.1 Cumene Plant Base Case Model.bkp"


def aspen_root() -> Path:
    """The ``Aspen Plus V14.0`` folder, from the ProgID's local server."""
    import winreg

    with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{PROGID}\CLSID") as key:
        clsid = winreg.QueryValue(key, None)
    with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"CLSID\{clsid}\LocalServer32") as key:
        server = winreg.QueryValue(key, None)
    image = Path(server.split('"')[1] if server.startswith('"') else server.split(" -")[0])
    return image.parents[2]  # ...\Aspen Plus V14.0\GUI\Xeq\aspenplus.exe


def processes(name: str = "AspenPlus.exe") -> set[int]:
    done = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            f"Get-CimInstance Win32_Process -Filter \"Name='{name}'\" | "
            "ForEach-Object { $_.ProcessId }",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return {int(x) for x in done.stdout.split()}


# -- the test plants ----------------------------------------------------------------------------

HYDROGENATION_MATERIALS = """
schema: cheme/process/v1
kind: materials
components:
  - {id: H2, name: Hydrogen, formula: H2, cas: 1333-74-0, molar_mass: 2.016}
  - {id: N2, name: Nitrogen, formula: N2, cas: 7727-37-9, molar_mass: 28.014}
  - {id: CH4, name: Methane, formula: CH4, cas: 74-82-8, molar_mass: 16.043}
  - {id: BZ, name: Benzene, formula: C6H6, cas: 71-43-2, molar_mass: 78.114}
  - {id: CH, name: Cyclohexane, formula: C6H12, cas: 110-82-7, molar_mass: 84.162}
templates:
  - {id: process, title: Process stream, components: [H2, N2, CH4, BZ, CH]}
"""

HYDROGENATION_FLOWSHEET = """
schema: cheme/process/v1
kind: flowsheet
title: Benzene hydrogenation (Aspen's testprob, live test)
units: {pressure: kPa(a), temperature: K, flow: kg/h, duty: kW}
cases:
  - {id: design, description: Design case, default: true}
feeds:
  - {id: H2IN, title: Hydrogen, ports: [{id: out, direction: out}]}
  - {id: BZIN, title: Benzene, ports: [{id: out, direction: out}]}
products:
  - {id: LIGHTS, title: Light ends, ports: [{id: in, direction: in}]}
  - {id: PRODUCT, title: Cyclohexane, ports: [{id: in, direction: in}]}
  - {id: PURGE, title: Purge, ports: [{id: in, direction: in}]}
blocks:
  - id: AREA
    title: Hydrogenation and separation
    class: ProcessStep
    ports:
      - {id: h2, direction: in}
      - {id: bz, direction: in}
      - {id: lights, direction: out}
      - {id: product, direction: out}
      - {id: purge, direction: out}
steps:
  - id: PLANT
    block: AREA
    title: Hydrogenation and separation
    class: ProcessStep
    ports:
      - {id: h2, direction: in, delegates: h2}
      - {id: bz, direction: in, delegates: bz}
      - {id: lights, direction: out, delegates: lights}
      - {id: product, direction: out, delegates: product}
      - {id: purge, direction: out, delegates: purge}
streams:
  - {id: S1, title: Hydrogen feed, from: H2IN.out, to: PLANT.h2, template: process}
  - id: S2
    title: Benzene feed
    from: BZIN.out
    to: PLANT.bz
    template: process
    state:
      design:
        temperature: {value: 310.9277777777778, provenance: given, source: 100 F}
        pressure: {value: 103.42135954, provenance: given, source: 15 psia}
  - {id: S8, title: Light ends, from: PLANT.lights, to: LIGHTS.in, template: process}
  - {id: S9, title: Product, from: PLANT.product, to: PRODUCT.in, template: process}
  - {id: S10, title: Purge, from: PLANT.purge, to: PURGE.in, template: process}
"""

HYDROGENATION_SIMULATION = r"""
schema: cheme/simulation/v1
kind: simulation
simulator: aspen-plus
aspen:
  model: Aspen's testprob.bkp (copied from the installation by the live test)
  release: V14
  input: aspen/testprob.bkp
  files: [aspen/testprob.bkp]
  mappings:
    streams: {"2": S2, "8": S8, "9": S9, "10": S10}
  components: {H2: H2, N2: N2, CH4: C1, BZ: BZ, CH: CH}
  writes:
    - path: \Data\Streams\2\Input\TEMP\MIXED
      unit: F
      from: {stream: S2, quantity: temperature}
    - path: \Data\Streams\2\Input\PRES\MIXED
      unit: psia
      from: {stream: S2, quantity: pressure}
  outputs:
    - path: \Data\Streams\{stream}\Output\RES_TEMP
      unit: F
      to: {streams: [S8, S9, S10], quantity: temperature}
    - path: \Data\Streams\{stream}\Output\RES_PRES
      unit: psia
      to: {streams: [S8, S9, S10], quantity: pressure}
    - path: \Data\Streams\{stream}\Output\RES_MASSFLOW
      unit: lb/hr
      to: {streams: [S8, S9, S10], quantity: flow}
    - path: \Data\Streams\{stream}\Output\MOLEFRAC\MIXED\{component}
      basis: mole_fraction
      to: {streams: [S8, S9, S10], quantity: composition}
"""

CUMENE_MATERIALS = """
schema: cheme/process/v1
kind: materials
components:
  - {id: BZ, name: Benzene, formula: C6H6, cas: 71-43-2, molar_mass: 78.114}
  - {id: C3H6, name: Propylene, formula: C3H6, cas: 115-07-1, molar_mass: 42.081}
  - {id: CUM, name: Cumene, formula: C9H12, cas: 98-82-8, molar_mass: 120.195}
  - {id: DIPB, name: p-Diisopropylbenzene, formula: C12H18, cas: 100-18-5, molar_mass: 162.276}
  - {id: C3H8, name: Propane, formula: C3H8, cas: 74-98-6, molar_mass: 44.097}
  - {id: H2O, name: Water, formula: H2O, cas: 7732-18-5, molar_mass: 18.015}
templates:
  - {id: process, title: Process stream, components: [BZ, C3H6, CUM, DIPB, C3H8, H2O]}
"""

CUMENE_FLOWSHEET = """
schema: cheme/process/v1
kind: flowsheet
title: Cumene plant (Aspen's example, live test)
units: {pressure: kPa(a), temperature: K, flow: kg/h, duty: kW}
cases:
  - {id: design, description: Design case, default: true}
feeds:
  - {id: WATER, title: Boiler feed water, ports: [{id: out, direction: out}]}
products:
  - {id: PRODUCT, title: Cumene, ports: [{id: in, direction: in}]}
blocks:
  - id: AREA
    title: Cumene plant
    class: ProcessStep
    ports:
      - {id: bfw, direction: in}
      - {id: product, direction: out}
steps:
  - id: PLANT
    block: AREA
    title: Cumene plant
    class: ProcessStep
    ports:
      - {id: bfw, direction: in, delegates: bfw}
      - {id: product, direction: out, delegates: product}
streams:
  - id: BFW
    title: Boiler feed water
    from: WATER.out
    to: PLANT.bfw
    template: process
    state:
      design:
        flow: {value: 1500, provenance: given, source: what the design spec must not override}
  - {id: CUM, title: Cumene, from: PLANT.product, to: PRODUCT.in, template: process}
"""

CUMENE_SIMULATION = r"""
schema: cheme/simulation/v1
kind: simulation
simulator: aspen-plus
aspen:
  model: Aspen's cumene base case (copied from the installation by the live test)
  release: V14
  input: aspen/cumene.bkp
  files: [aspen/cumene.bkp]
  mappings:
    streams: {BFW: BFW, CUMENE: CUM}
  components: {BZ: BENZENE, C3H6: PROPYLEN, CUM: CUMENE, DIPB: P-DII-01, C3H8: PROPANE, H2O: H2O}
  writes:
    - path: \Data\Streams\BFW\Input\TOTFLOW\MIXED
      unit: tonne/hr
      require: [{path: \Data\Streams\BFW\Input\FLOWBASE\MIXED, token: MASS}]
      from: {stream: BFW, quantity: flow}
  outputs:
    - path: \Data\Streams\{stream}\Output\RES_TEMP
      unit: C
      to: {streams: [CUM], quantity: temperature}
"""

PLANT_YAML = "name: aspen-live\ndescription: Aspen Plus live test plant\nstage: concept\n"


def make_plant(root: Path, files: dict[str, str], model: Path, name: str, patch=None) -> Path:
    (root / "process").mkdir(parents=True)
    (root / "aspen").mkdir()
    (root / "plant.yaml").write_text(PLANT_YAML, encoding="utf-8")
    for rel, text in files.items():
        (root / rel).write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")
    data = model.read_bytes()
    if patch is not None:
        data = patch(data)
    (root / "aspen" / name).write_bytes(data)
    return root


@pytest.fixture(scope="module")
def installed() -> Path:
    root = aspen_root()
    if not (root / "Favorites/testprob.bkp").is_file():
        pytest.skip(f"no testprob.bkp under {root}")
    return root


@pytest.fixture
def hydrogenation(tmp_path, installed):
    def make(patch=None):
        return make_plant(
            tmp_path / "plant",
            {
                "process/materials.yaml": HYDROGENATION_MATERIALS,
                "process/flowsheet.yaml": HYDROGENATION_FLOWSHEET,
                "process/simulation.yaml": HYDROGENATION_SIMULATION,
            },
            installed / "Favorites/testprob.bkp",
            "testprob.bkp",
            patch,
        )

    return make


def simulate(root: Path, write: bool = True):
    from chemeascode.domains.process.model import load
    from chemeascode.domains.process.simulation.run import run
    from chemeascode.foundation.workspace import Workspace

    process, _ = load(root)
    return run(Workspace(root), process, "design", write=write)


def errors(result) -> list[str]:
    return sorted({f.rule for f in result.findings if f.level == "error"})


def state(root: Path, stream: str) -> dict:
    from chemeascode.domains.process.model import load

    process, _ = load(root)
    doc = process.flowsheet.model_dump(mode="json", by_alias=True, exclude_defaults=True)
    row = next(s for s in doc["streams"] if s["id"] == stream)
    return (row.get("state") or {}).get("design") or {}


# -- the tests ----------------------------------------------------------------------------------


def test_a_clean_run_fills_the_mapped_outputs(hydrogenation, monkeypatch):
    """``cheme process simulate --fill`` on testprob: two feed writes in F and psia, outputs in
    the model's ENG units, converted into the flowsheet's."""
    from typer.testing import CliRunner

    from chemeascode.interfaces.cli import app

    plant = hydrogenation()
    before = processes()
    monkeypatch.chdir(plant)
    done = CliRunner().invoke(app, ["process", "simulate", "--fill"])
    assert done.exit_code == 0, done.output
    product = state(plant, "S9")
    assert product["temperature"]["provenance"] == "calculated"
    assert 250 < product["temperature"]["value"] < 600  # K, from F
    assert product["flow"]["value"] > 0  # kg/h, from lb/hr
    assert sum(product["composition"]["values"].values()) == pytest.approx(1.0, abs=1e-6)
    run_record = json.loads((plant / "process/simulation-run.json").read_text(encoding="utf-8"))
    assert run_record["cases"]["design"]["converged"] is True
    folder = next(plant.rglob("aspen-reads.json")).parent
    reads = json.loads((folder / "aspen-reads.json").read_text(encoding="utf-8"))
    codes = {b["id"]: b["code"] for b in reads["blocks"]}
    assert set(codes.values()) <= {8321, 9345}, codes
    loops = {c["id"]: c for c in reads["convergence"]}
    assert loops["CV"]["code"] == 129 and loops["CV"]["tot_iter"] < loops["CV"]["maxit"]
    session = json.loads((folder / "aspen-session.json").read_text(encoding="utf-8"))
    assert session["ended"] == "quit"
    assert "apmain.exe" in {p["image"].lower() for p in session["engine"]}
    time.sleep(10)  # Close ends the server; give it its grace
    assert processes() <= before


def test_a_tear_loop_at_its_cap_does_not_converge(hydrogenation):
    """The tear block CV capped at 2 iterations (a patched copy): it stops with code 160."""

    def cap(data: bytes) -> bytes:
        patched = data.replace(b"TEAR SID = 3 \\", b"TEAR SID = 3 \\ PARAM MAXIT = 2 \\", 1)
        assert patched != data
        return patched

    plant = hydrogenation(cap)
    result = simulate(plant)
    assert "cheme.aspen-not-converged" in errors(result), result.findings
    found = [f.message for f in result.findings if f.rule == "cheme.aspen-not-converged"]
    assert any("CV" in m for m in found), found
    assert "calculated" not in json.dumps(state(plant, "S9"))
    assert (
        not (plant / "process/simulation-run.json").exists()
        or not json.loads((plant / "process/simulation-run.json").read_text(encoding="utf-8"))[
            "cases"
        ]["design"]["converged"]
    )


def test_a_write_the_design_spec_overrides_fails(tmp_path, installed):
    """The cumene example's design spec DS-1 varies the BFW flow: the written 1.5 tonne/hr is
    still the input after the run, but Aspen used another flow."""
    plant = make_plant(
        tmp_path / "plant",
        {
            "process/materials.yaml": CUMENE_MATERIALS,
            "process/flowsheet.yaml": CUMENE_FLOWSHEET,
            "process/simulation.yaml": CUMENE_SIMULATION,
        },
        installed / CUMENE,
        "cumene.bkp",
    )
    result = simulate(plant)
    assert "cheme.aspen-write-adjusted" in errors(result), result.findings
    found = next(f for f in result.findings if f.rule == "cheme.aspen-write-adjusted")
    assert "RES_MASSFLOW" in found.message
    assert "calculated" not in json.dumps(state(plant, "CUM"))


def test_a_timeout_kills_only_its_own_aspen_and_the_licence_returns(
    hydrogenation, monkeypatch, tmp_path
):
    """The transport's budget runs out while Aspen opens the model: it kills the run's server
    tree, never an Aspen started by someone else, and the next run gets a licence."""
    from chemeascode.domains.process.simulation.aspen import AspenAdapter
    from chemeascode.integrations.aspen_session import AspenSessionTransport
    from chemeascode.integrations.workers import interpreter

    python = interpreter("CHEME_ASPEN_PYTHON")
    other_script = tmp_path / "other.py"
    other_script.write_text(
        textwrap.dedent(
            f"""
            import time, pythoncom, pywintypes
            from win32com.client import dynamic
            pythoncom.CoInitialize()
            unk = pythoncom.CoCreateInstanceEx(pywintypes.IID({PROGID!r}), None,
                pythoncom.CLSCTX_LOCAL_SERVER, None, (pythoncom.IID_IDispatch,))[0]
            app = dynamic.Dispatch(unk)
            print("ready", flush=True)
            time.sleep(600)
            """
        ),
        encoding="utf-8",
    )
    before = processes()
    other = subprocess.Popen([str(python), str(other_script)], stdout=subprocess.PIPE, text=True)
    theirs: set[int] = set()
    try:
        assert other.stdout.readline().strip() == "ready"
        theirs = processes() - before
        assert len(theirs) == 1
        plant = hydrogenation()
        timed_out = None
        for budget in (14.0, 18.0, 24.0, 32.0):  # the first that runs out once Aspen is ours

            class Short(AspenSessionTransport):
                def execute(self, root, request, budget=budget):
                    return super().execute(root, request.model_copy(update={"timeout_s": budget}))

            monkeypatch.setattr(AspenAdapter, "transport", lambda self, config: Short(python))
            result = simulate(plant)  # a failed attempt keeps its evidence in the plant
            text = repr(result)  # the transport's message is on the execution record
            if "timed out" not in text:
                continue  # finished in the budget: try a smaller share of it next time
            newest = max(plant.rglob("aspen-session.json"), key=lambda p: p.stat().st_mtime)
            session = json.loads(newest.read_text(encoding="utf-8"))
            if session.get("server"):
                timed_out = (result, session)
                break
        assert timed_out is not None, "no budget ran out after the server was recorded"
        result, session = timed_out
        ours = {p["pid"] for p in session["server"]}
        assert not ours & processes(), "the run's server survived its timeout"
        assert theirs <= processes(), "an Aspen the run did not start was killed"
    finally:
        other.kill()
        other.wait()
        other.stdout.close()
        # a COM server outlives its client until COM's ping timeout: end the one it started
        for pid in theirs:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"], check=False, capture_output=True
            )
    monkeypatch.undo()
    time.sleep(10)
    again = simulate(plant, write=False)
    assert not errors(again), again.findings  # a licence was free again
    assert not processes() - before, "an Aspen this test started is still running"
