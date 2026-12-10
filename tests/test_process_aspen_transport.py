"""The Aspen COM session transport (ADR 0097): one run per machine, the hard timeout, and
killing only the Aspen processes this run recorded, whose identity still matches. The process
API is a fake :class:`~tests.aspen_fake.World`, so this runs off Windows."""

import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

from chemeascode.foundation.locks import held_lock
from chemeascode.foundation.schemas.worker import WorkerRequest
from chemeascode.integrations import aspen_session
from chemeascode.integrations.aspen_session import (
    WORKER,
    AspenSessionTransport,
    ProcessIdentity,
    command,
)

from .aspen_fake import (
    FakeAspenPlus,
    FakeControl,
    FakeHost,
    Script,
    SubprocessControl,
    World,
    example_plan,
    in_process_worker,
)

MODEL = b"synthetic Aspen backup\r\n"


@pytest.fixture(scope="module")
def plan(tmp_path_factory):
    return example_plan(tmp_path_factory.mktemp("aspen") / "plant")


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "plant"
    (root / "aspen").mkdir(parents=True)
    (root / "aspen/air.bkp").write_bytes(MODEL)
    return root


def request_for(root, tmp_path, plan, *, timeout_s=60.0, fingerprint=None):
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    digest = fingerprint or "sha256:" + hashlib.sha256(MODEL).hexdigest()
    return WorkerRequest(
        run_id="run",
        case="design",
        mode="steady-state",
        model="air",
        input="aspen/air.bkp",
        files=["aspen/air.bkp"],
        configuration=plan,
        timeout_s=timeout_s,
        evidence=str(evidence),
        fingerprints={"aspen/air.bkp": digest},
    )


def transport(control, tmp_path, **more):
    return AspenSessionTransport(
        Path(sys.executable),
        control=control,
        grace_s=0.0,
        lock=tmp_path / "lock" / "aspen.lock",
        **more,
    )


def session_of(request):
    return json.loads((Path(request.evidence) / "aspen-session.json").read_text())


def test_the_command_is_an_argument_list_with_the_interpreter_whole():
    python = Path("C:\\Program Files\\Aspen Python\\python.exe")
    argv = command(python, Path("w.py"), Path("r j"), Path("o"), Path("s"), 899.94)
    assert argv[0] == "C:\\Program Files\\Aspen Python\\python.exe"
    assert argv[1:6] == ["-E", "-s", "-B", "-X", "utf8"] and argv[-1] == "899.9"


def test_a_completed_session_stages_core_worker_and_records_hashes(
    project, tmp_path, plan, monkeypatch
):
    monkeypatch.setenv("CHEME_ASPEN_RECORD_LICENCE", "1")
    monkeypatch.setenv("SECRET_TOKEN", "do not pass")
    monkeypatch.setenv("SYSTEMDRIVE", "C:")
    world, app = World(), FakeAspenPlus()
    seen = {}
    behave = in_process_worker(app, world)

    def spy(argv, cwd, log):
        seen["worker"] = Path(argv[6]).read_bytes()
        seen["model"] = (cwd / "aspen/air.bkp").read_bytes()
        return behave(argv, cwd, log)

    control = FakeControl(world, spy)
    request = request_for(project, tmp_path, plan)
    done = transport(control, tmp_path).execute(project, request)
    assert done.execution.state == "completed", done.execution
    assert done.execution.transport == "aspen-com-session" and done.execution.exit_code == 0
    assert done.result.findings == []
    assert seen["worker"] == WORKER.read_bytes() and seen["model"] == MODEL
    argv, env, cwd = control.spawned[0]
    assert env.get("CHEME_ASPEN_RECORD_LICENCE") == "1" and "SECRET_TOKEN" not in env
    # without it COM never gets Aspen's server (verify-live, V14)
    assert env.get("SYSTEMDRIVE") == "C:"
    assert float(argv[-1]) <= 60
    evidence = Path(request.evidence)
    inputs = json.loads((evidence / "cheme-inputs.json").read_text())
    assert inputs == {
        "aspen/air.bkp": {"sha256": request.fingerprints["aspen/air.bkp"], "size": len(MODEL)}
    }
    assert not (evidence / "cheme-inputs").exists()
    assert (evidence / "cheme-worker-response.json").is_file()
    assert session_of(request)["killed"] == [] and not world.killed
    assert not (tmp_path / "lock" / "aspen.lock").exists()


def test_a_server_left_running_after_quit_is_killed_and_reported(project, tmp_path, plan):
    world, app = World(), FakeAspenPlus(script=Script(quit_leaves_server=True))
    control = FakeControl(world, in_process_worker(app, world))
    request = request_for(project, tmp_path, plan)
    done = transport(control, tmp_path).execute(project, request)
    assert done.execution.state == "completed"
    assert [f["rule"] for f in done.result.findings] == ["cheme.aspen-session"]
    assert "still running" in done.result.findings[0]["message"]
    server = session_of(request)["server"][0]["pid"]
    assert world.killed == [server] and not world.processes
    assert [p["pid"] for p in session_of(request)["leaked"]] == [server]


def test_timeout_kills_recorded_matching_processes_only(project, tmp_path, plan):
    world = World()
    stranger = world.start()  # another user's Aspen: never recorded, never touched
    candidate = world.start()  # recorded as ambiguous: reported, never killed
    reused = world.start()  # recorded earlier under another start time: its pid was reused
    recorded = {}

    def hangs(argv, cwd, log):
        server = world.start()
        engine = world.start("apmain.exe", parent=server["pid"], embedding=False)
        recorded.update(server=server["pid"], engine=engine["pid"])
        session = {
            "server": [server, {**reused, "created": "2026-12-09T08:00:00.0000000Z"}],
            "engine": [engine],
            "ambiguous": [candidate],
        }
        Path(argv[-2]).write_text(json.dumps(session))
        return None

    control = FakeControl(world, hangs)
    request = request_for(project, tmp_path, plan, timeout_s=5)
    done = transport(control, tmp_path).execute(project, request)
    assert done.execution.state == "timed-out", done.execution
    assert done.result is None and "timed out after 5 seconds" in done.execution.message
    assert "not killed" in done.execution.message
    worker = next(pid for pid in world.killed if pid not in recorded.values())
    # the server's tree took its engine with it; the engine's identity then no longer matches
    assert world.killed == [recorded["server"], worker]
    assert recorded["engine"] not in world.processes
    assert {stranger["pid"], candidate["pid"], reused["pid"]} <= set(world.processes)
    assert [k["pid"] for k in session_of(request)["killed"]] == [recorded["server"]]


@pytest.fixture
def stale(tmp_path, monkeypatch):
    """A dead run's lock: (world, lock, write) where write(records, where=None) puts its
    session file in this user's temporary directory (or *where*) and names it in the lock."""
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(aspen_session.tempfile, "tempdir", str(temp))
    lock = tmp_path / "lock" / "aspen.lock"
    lock.parent.mkdir()

    def write(records, where=None):
        folder = where or temp / "cheme-aspen-dead"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "session.json").write_text(json.dumps(records))
        lock.write_text(json.dumps({"session": str(folder / "session.json")}))

    return World(), write


def _take_over(world, project, tmp_path, plan):
    control = FakeControl(world, in_process_worker(FakeAspenPlus(), world))
    request = request_for(project, tmp_path, plan)
    return transport(control, tmp_path).execute(project, request), request


def test_a_stale_lock_names_a_dead_run_whose_aspen_is_killed(project, tmp_path, plan, stale):
    world, write = stale
    left = world.start()
    engine = world.start("apmain.exe", parent=left["pid"], embedding=False)
    write({"server": [left], "engine": [engine]})
    done, request = _take_over(world, project, tmp_path, plan)
    assert done.execution.state == "completed"
    assert left["pid"] in world.killed and left["pid"] not in world.processes
    found = [f for f in done.result.findings if "previous run" in f["message"]]
    assert found and found[0]["level"] == "warning"
    assert [p["pid"] for p in session_of(request)["previous"]] == [left["pid"]]


@pytest.mark.parametrize("case", ["other image", "other session", "changed", "no start time"])
def test_a_stale_lock_kills_only_aspen_of_this_windows_session(
    project, tmp_path, plan, stale, case
):
    world, write = stale
    victim = {
        "other image": lambda: world.start("svchost.exe", session=1, embedding=False),
        "other session": lambda: world.start(session=2),
        "changed": lambda: world.start(),
        "no start time": lambda: world.start(),
    }[case]()
    recorded = dict(victim)
    if case == "changed":
        recorded["created"] = "2026-12-01T00:00:00.0000000Z"
    if case == "no start time":
        world.processes[victim["pid"]]["created"] = ""
        recorded["created"] = ""
    write({"server": [recorded]})
    done, _ = _take_over(world, project, tmp_path, plan)
    assert done.execution.state == "completed"
    assert victim["pid"] in world.processes and victim["pid"] not in world.killed


def test_a_stale_lock_naming_a_file_elsewhere_is_ignored(project, tmp_path, plan, stale):
    # probe_prev.py: any user who can write the shared lock could name a session file
    world, write = stale
    victim = world.start()
    write({"server": [victim]}, where=tmp_path / "planted")
    done, _ = _take_over(world, project, tmp_path, plan)
    assert done.execution.state == "completed" and victim["pid"] in world.processes


def test_a_held_lock_refuses(project, tmp_path, plan):
    control = FakeControl(World(), lambda *a: pytest.fail("must not spawn"))
    lock = tmp_path / "lock" / "aspen.lock"
    lock.parent.mkdir()
    with held_lock(lock, "busy"):
        done = transport(control, tmp_path).execute(project, request_for(project, tmp_path, plan))
    assert done.execution.state == "refused"
    assert "one Aspen run at a time" in done.execution.message


def test_a_lock_file_of_another_user_refuses_with_a_hint(project, tmp_path, plan, monkeypatch):
    real = os.open

    def denied(path, *args, **kwargs):
        if str(path).endswith("aspen.lock"):
            raise PermissionError(13, "Permission denied")
        return real(path, *args, **kwargs)

    monkeypatch.setattr("chemeascode.foundation.locks.os.open", denied)
    control = FakeControl(World(), lambda *a: pytest.fail("must not spawn"))
    done = transport(control, tmp_path).execute(project, request_for(project, tmp_path, plan))
    assert done.execution.state == "refused"
    assert "grant the Users group modify access" in done.execution.message


def test_off_windows_without_a_process_api_refuses(project, tmp_path, plan, monkeypatch):
    monkeypatch.setattr(aspen_session.sys, "platform", "linux")
    done = AspenSessionTransport(Path(sys.executable)).execute(
        project, request_for(project, tmp_path, plan)
    )
    assert done.execution.state == "refused" and "Windows only" in done.execution.message


def test_a_relative_interpreter_refuses(project, tmp_path, plan):
    control = FakeControl(World(), lambda *a: pytest.fail("must not spawn"))
    done = AspenSessionTransport(Path("python.exe"), control=control).execute(
        project, request_for(project, tmp_path, plan)
    )
    assert done.execution.state == "refused" and "CHEME_ASPEN_PYTHON" in done.execution.message


def test_a_model_changed_since_fingerprinting_fails_before_spawn(project, tmp_path, plan):
    control = FakeControl(World(), lambda *a: pytest.fail("must not spawn"))
    request = request_for(project, tmp_path, plan, fingerprint="sha256:" + "0" * 64)
    done = transport(control, tmp_path).execute(project, request)
    assert done.execution.state == "failed" and "changed while staging" in done.execution.message


def test_aspen_changing_its_staged_copy_is_reported(project, tmp_path, plan):
    world, app = World(), FakeAspenPlus()
    behave = in_process_worker(app, world)

    def edits(argv, cwd, log):
        (cwd / "aspen/air.bkp").write_bytes(b"saved by Aspen")
        return behave(argv, cwd, log)

    done = transport(FakeControl(world, edits), tmp_path).execute(
        project, request_for(project, tmp_path, plan)
    )
    assert any("changed its staged working copy" in f["message"] for f in done.result.findings)
    assert (project / "aspen/air.bkp").read_bytes() == MODEL


@pytest.mark.parametrize(("code", "text"), [(1, "exit code 1"), (0, "response missing")])
def test_a_failed_worker_fails_the_execution(project, tmp_path, plan, code, text):
    def behave(argv, cwd, log):
        log.write(b"worker log tail")
        return code

    done = transport(FakeControl(World(), behave), tmp_path).execute(
        project, request_for(project, tmp_path, plan)
    )
    assert done.execution.state == "failed" and text in done.execution.message
    if code:
        assert "worker log tail" in done.execution.message


def test_a_response_claiming_the_evidence_is_refused(project, tmp_path, plan):
    def behave(argv, cwd, log):
        Path(argv[-3]).write_text(json.dumps({"evidence": "elsewhere"}))
        return 0

    done = transport(FakeControl(World(), behave), tmp_path).execute(
        project, request_for(project, tmp_path, plan)
    )
    assert done.execution.state == "failed" and "core owns the evidence" in done.execution.message


@pytest.mark.skipif(sys.platform == "win32", reason="pywin32 may be installed on Windows")
def test_the_staged_worker_runs_and_needs_pywin32(project, tmp_path, plan):
    if importlib.util.find_spec("pythoncom") is not None:
        pytest.skip("pywin32 is installed here")
    control = SubprocessControl()
    request = request_for(project, tmp_path, plan)
    done = transport(control, tmp_path).execute(project, request)
    assert done.execution.state == "failed" and done.execution.exit_code is None
    assert "exit code 3" in done.execution.message and "pywin32" in done.execution.message


def test_identity_needs_every_field_to_match():
    one = ProcessIdentity.read({"pid": 7, "image": "AspenPlus.exe", "created": "t", "session": 1})
    assert one.same(ProcessIdentity(7, "aspenplus.EXE", "t", 1))
    assert not one.same(ProcessIdentity(7, "AspenPlus.exe", "u", 1))
    assert not one.same(ProcessIdentity(7, "AspenPlus.exe", "t", 2))
    assert not one.same(None)
    blank = ProcessIdentity(7, "AspenPlus.exe", "", 1)
    assert not blank.same(ProcessIdentity(7, "AspenPlus.exe", "", 1))
    assert ProcessIdentity.read({"pid": "7"}) is None and ProcessIdentity.read(None) is None


def test_the_default_lock_is_machine_wide(monkeypatch, tmp_path):
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path))
    assert aspen_session.default_lock() == tmp_path / "cheme" / "aspen.lock"


class BlindHost(FakeHost):
    """The process list cannot be read (the CIM query failed)."""

    def snapshot(self, image):
        return []


@pytest.mark.parametrize("host", ["blind", "attached"])
def test_an_unattributed_server_stops_the_session_and_is_reported(project, tmp_path, plan, host):
    # probe_attr.py: with no server attributed, nothing was killed or reported
    world, app = World(), FakeAspenPlus(script=Script(quit_leaves_server=True))
    if host == "blind":
        behave = in_process_worker(app, world, host_class=BlindHost)
    else:  # COM attached to an Aspen already running: no new process appears
        world.start()
        behave = in_process_worker(app, world, servers=0)
    request = request_for(project, tmp_path, plan)
    done = transport(FakeControl(world, behave), tmp_path).execute(project, request)
    assert done.execution.state == "completed"
    rules = [(f["rule"], f["level"]) for f in done.result.findings]
    assert ("cheme.aspen-session", "error") in rules
    assert any("no Aspen process was attributed" in f["message"] for f in done.result.findings)
    assert not any(c[0] in ("InitFromArchive2", "Run2", "Quit") for c in app.script.calls)
    assert session_of(request)["server"] == [] and session_of(request)["ended"] == "not-opened"


def test_the_worker_gets_the_time_that_is_left(project, tmp_path, plan, monkeypatch):
    clock = iter([1000.0, 1012.5] + [1013.0] * 50)
    monkeypatch.setattr(aspen_session.time, "monotonic", lambda: next(clock))
    world = World()
    control = FakeControl(world, in_process_worker(FakeAspenPlus(), world))
    done = transport(control, tmp_path).execute(
        project, request_for(project, tmp_path, plan, timeout_s=60)
    )
    assert done.execution.state == "completed"
    assert control.spawned[0][0][-1] == "47.5"


def test_no_time_left_fails_before_spawn(project, tmp_path, plan, monkeypatch):
    clock = iter([1000.0, 1061.0] + [1062.0] * 50)
    monkeypatch.setattr(aspen_session.time, "monotonic", lambda: next(clock))
    control = FakeControl(World(), lambda *a: pytest.fail("must not spawn"))
    done = transport(control, tmp_path).execute(
        project, request_for(project, tmp_path, plan, timeout_s=60)
    )
    assert done.execution.state == "failed" and "No time left" in done.execution.message
