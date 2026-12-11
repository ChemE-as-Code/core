"""The Windows COM session transport for Aspen (ADR 0097).

It runs core's own worker (``aspen_worker.py``) in the Windows Python that
``CHEME_ASPEN_PYTHON`` names, and owns what a COM session leaves behind: Aspen's processes
(COM servers are not children of the worker), the hard timeout, one run per machine, and the
licence they hold. Processes are killed only when their whole identity (pid, image, creation
time, Windows session) still matches what the worker recorded; an ambiguous candidate is
reported, never killed. The process API is injectable, so all of it is testable off Windows.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Protocol

from chemeascode.foundation.locks import LockHeld, held_lock
from chemeascode.foundation.schemas.run import AdapterResult
from chemeascode.foundation.schemas.worker import ExecutionOutcome, WorkerRequest

from .workers import ExecutionResult, evidence_files, limited_environment, stage_inputs

TRANSPORT = "aspen-com-session"
WORKER = Path(__file__).with_name("aspen_worker.py")


@dataclass(frozen=True)
class ProcessIdentity:
    pid: int
    image: str
    created: str
    session: int | None = None
    command_line: str = ""

    def same(self, other: ProcessIdentity | None) -> bool:
        """The same process: a pid reused by another process differs in image or start."""
        return (
            other is not None
            and bool(self.created)
            and other.pid == self.pid
            and other.image.lower() == self.image.lower()
            and other.created == self.created
            and other.session == self.session
        )

    @classmethod
    def read(cls, data: Any) -> ProcessIdentity | None:
        if not isinstance(data, dict) or type(data.get("pid")) is not int:
            return None
        return cls(
            pid=data["pid"],
            image=str(data.get("image") or ""),
            created=str(data.get("created") or ""),
            session=data.get("session") if type(data.get("session")) is int else None,
            command_line=str(data.get("command_line") or ""),
        )


class ProcessControl(Protocol):
    """What the transport needs from the operating system."""

    def identity(self, pid: int) -> ProcessIdentity | None: ...

    def kill_tree(self, pid: int) -> None: ...

    def spawn(self, argv: list[str], env: dict[str, str], cwd: Path, log: Any) -> Any: ...

    def session(self) -> int | None:
        """The Windows session this process runs in."""
        ...


class WindowsProcessControl:
    """``Get-CimInstance Win32_Process`` (wmic no longer exists) and ``taskkill``, always as
    argument lists; the only interpolated value is an integer pid."""

    def identity(self, pid: int) -> ProcessIdentity | None:
        script = (
            f"Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}' | ForEach-Object "
            "{ [pscustomobject]@{ pid = [int]$_.ProcessId; image = $_.Name; "
            "created = $_.CreationDate.ToUniversalTime().ToString('o'); "
            "session = [int]$_.SessionId; command_line = $_.CommandLine } } | "
            "ConvertTo-Json -Compress"
        )
        done = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            check=False,
        )
        try:
            return ProcessIdentity.read(json.loads(done.stdout or "null"))
        except ValueError:
            return None

    def session(self) -> int | None:
        import ctypes

        value = ctypes.c_ulong()
        windll = ctypes.windll  # type: ignore[attr-defined]
        ok = windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(value))
        return int(value.value) if ok else None

    def kill_tree(self, pid: int) -> None:
        subprocess.run(
            ["taskkill", "/PID", str(int(pid)), "/T", "/F"], capture_output=True, check=False
        )

    def spawn(self, argv, env, cwd, log):
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(
            subprocess, "CREATE_NO_WINDOW", 0
        )
        return subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=flags,
        )


#: The images a stale lock's session file may name for a kill: Aspen Plus's COM server and its
#: engine (verify-live item 3). Anything else it names is left alone.
ASPEN_IMAGES = frozenset({"aspenplus.exe", "apmain.exe"})
SESSION_PREFIX = "cheme-aspen-"


def default_lock() -> Path:
    """A machine-wide path: one Aspen run at a time per machine, whichever user runs it."""
    base = os.environ.get("PROGRAMDATA") or tempfile.gettempdir()
    return Path(base) / "cheme" / "aspen.lock"


def command(
    python: Path, worker: Path, request: Path, response: Path, session: Path, budget_s: float
) -> list[str]:
    """The worker's argument list: the interpreter path is one element, never split and never
    passed through a shell (#445)."""
    return [
        str(python),
        "-E",
        "-s",
        "-B",
        "-X",
        "utf8",
        str(worker),
        str(request),
        str(response),
        str(session),
        f"{budget_s:.1f}",
    ]


@dataclass
class _Record:
    killed: list[dict] = field(default_factory=list)
    leaked: list[dict] = field(default_factory=list)
    previous: list[dict] = field(default_factory=list)
    findings: list[dict] = field(default_factory=list)
    state: str = "refused"


def _identities(session: dict, key: str) -> list[ProcessIdentity]:
    return [i for i in map(ProcessIdentity.read, session.get(key) or []) if i is not None]


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


@dataclass(frozen=True)
class AspenSessionTransport:
    python: Path
    control: ProcessControl | None = None
    grace_s: float = 10.0
    lock: Path | None = None
    poll_s: float = 0.2

    def _control(self) -> ProcessControl:
        if self.control is not None:
            return self.control
        if sys.platform != "win32":
            raise ValueError("The Aspen session transport runs on Windows only")
        return WindowsProcessControl()

    def execute(self, root: Path, request: WorkerRequest) -> ExecutionResult:
        start = time.monotonic()
        code = None
        record = _Record()
        try:
            control = self._control()
            if not self.python.is_absolute() or not self.python.is_file():
                raise ValueError("CHEME_ASPEN_PYTHON must name an existing absolute executable")
            evidence = Path(request.evidence)
            if not evidence.is_absolute() or not evidence.is_dir():
                raise ValueError("Core must assign an existing absolute evidence directory")
            lock = self.lock or default_lock()
            lock.parent.mkdir(parents=True, exist_ok=True)
            with held_lock(
                lock,
                f"Another Aspen run holds {lock}; one Aspen run at a time per machine",
                denied=f"Cannot open {lock} (another Windows user created it); grant the "
                f"Users group modify access to {lock.parent}",
            ) as fd:
                self._previous(fd, control, record)
                with tempfile.TemporaryDirectory(
                    prefix=SESSION_PREFIX, ignore_cleanup_errors=True
                ) as temporary:
                    temp = Path(temporary)
                    os.write(fd, json.dumps({"session": str(temp / "session.json")}).encode())
                    os.fsync(fd)
                    record.state = "failed"
                    code, result = self._run(root, request, control, temp, evidence, start, record)
            if result is not None:
                result.findings.extend(record.findings)
                outcome = ExecutionOutcome(
                    state="completed",
                    transport=TRANSPORT,
                    exit_code=code,
                    elapsed_s=time.monotonic() - start,
                )
                result.execution = outcome
                return ExecutionResult(outcome, result)
            raise ValueError("Aspen worker returned no result")
        except (OSError, ValueError) as exc:
            message = str(exc)
            if record.findings:
                message += "; " + "; ".join(f["message"] for f in record.findings)
            return ExecutionResult(
                ExecutionOutcome(
                    state="refused" if isinstance(exc, LockHeld) else record.state,
                    transport=TRANSPORT,
                    exit_code=code,
                    elapsed_s=time.monotonic() - start,
                    message=message,
                )
            )

    def _previous(self, fd: int, control: ProcessControl, record: _Record) -> None:
        """A dead run that held the lock may have left Aspen running: kill what it recorded,
        under the same identity checks, and report it."""
        os.lseek(fd, 0, os.SEEK_SET)
        content = b""
        while chunk := os.read(fd, 65536):
            content += chunk
        os.lseek(fd, 0, os.SEEK_SET)
        os.ftruncate(fd, 0)
        try:
            previous = json.loads(content or b"{}").get("session")
        except (ValueError, AttributeError):
            previous = None
        if not previous or not _own_session_file(Path(previous)):
            return
        session = _read_json(Path(previous))
        own = control.session()
        for identity in [*_identities(session, "server"), *_identities(session, "engine")]:
            if identity.image.lower() not in ASPEN_IMAGES or identity.session != own:
                continue  # the lock file is shared: it never makes cheme kill anything else
            if identity.same(control.identity(identity.pid)):
                control.kill_tree(identity.pid)
                record.previous.append(asdict(identity))
        if record.previous:
            record.findings.append(
                {
                    "level": "warning",
                    "rule": "cheme.aspen-session",
                    "message": "a previous run left Aspen running; killed "
                    + ", ".join(str(i["pid"]) for i in record.previous),
                    "hint": "check the previous run's evidence; its licence is now released",
                }
            )

    def _run(self, root, request, control, temp, evidence, start, record):
        stage = temp / "project"
        stage.mkdir()
        digests = stage_inputs(root, request, stage, archive=False)
        worker = temp / "aspen_worker.py"
        shutil.copyfile(WORKER, worker)
        req, response, session = (
            temp / "request.json",
            temp / "response.json",
            temp / "session.json",
        )
        req.write_text(request.model_dump_json(by_alias=True), encoding="utf-8", newline="\n")
        env = limited_environment(temp)
        # Without SYSTEMDRIVE, COM never gets Aspen's server: activation fails after 30 s with
        # CO_E_SERVER_EXEC_FAILURE (verify-live, V14). It names a drive, not a secret.
        if os.environ.get("SYSTEMDRIVE"):
            env["SYSTEMDRIVE"] = os.environ["SYSTEMDRIVE"]
        if os.environ.get("CHEME_ASPEN_RECORD_LICENCE") == "1":
            env["CHEME_ASPEN_RECORD_LICENCE"] = "1"
        budget = request.timeout_s - (time.monotonic() - start)
        if budget <= 0:
            raise ValueError("No time left to start the Aspen worker")
        code = None
        with (evidence / "worker.log").open("wb") as log:
            child = control.spawn(
                command(self.python, worker, req, response, session, budget), env, stage, log
            )
            try:
                code = child.wait(timeout=budget)
            except subprocess.TimeoutExpired:
                record.state = "timed-out"
                self._kill(control, _read_json(session), record)
                control.kill_tree(child.pid)
                child.kill()
                child.wait()
                raise ValueError(
                    f"Aspen run timed out after {request.timeout_s:g} seconds"
                ) from None
            except BaseException:
                self._kill(control, _read_json(session), record)
                control.kill_tree(child.pid)
                child.kill()
                child.wait()
                raise
            finally:
                self._cleanup(control, session, evidence, record)
        if code:
            with (evidence / "worker.log").open("rb") as handle:
                handle.seek(max(0, handle.seek(0, 2) - 1500))
                tail = handle.read().decode("utf-8", errors="replace")
            raise ValueError(f"Aspen worker exit code {code}: {tail}")
        if not response.is_file() or response.is_symlink() or response.stat().st_size > 16_000_000:
            raise ValueError("Aspen worker response missing, linked or too large")
        evidence_files(evidence)
        changed = sorted(
            name
            for name, digest in digests.items()
            if not (stage / name).is_file() or worker_digest(stage / name) != digest
        )
        if changed:
            record.findings.append(
                {
                    "level": "info",
                    "rule": "cheme.aspen-session",
                    "message": "Aspen changed its staged working copy of "
                    + ", ".join(changed)
                    + "; the committed file is unchanged",
                    "hint": "",
                }
            )
        payload = response.read_bytes()
        (evidence / "cheme-worker-response.json").write_bytes(payload)
        try:
            data = json.loads(payload)
        except (ValueError, UnicodeError) as exc:
            raise ValueError("Invalid Aspen worker response JSON") from exc
        if not isinstance(data, dict) or "evidence" in data:
            raise ValueError("Expected AdapterResult; core owns the evidence location")
        return code, AdapterResult.model_validate(data)

    def _kill(self, control: ProcessControl, session: dict, record: _Record) -> None:
        """Kill the attributed Aspen processes whose identity still matches; never an
        ambiguous candidate."""
        for identity in [*_identities(session, "server"), *_identities(session, "engine")]:
            if any(k["pid"] == identity.pid for k in record.killed):
                continue
            if identity.same(control.identity(identity.pid)):
                control.kill_tree(identity.pid)
                record.killed.append(asdict(identity))

    def _cleanup(self, control, session_path: Path, evidence: Path, record: _Record) -> None:
        session = _read_json(session_path)
        alive = [
            i
            for i in [*_identities(session, "server"), *_identities(session, "engine")]
            if not any(k["pid"] == i.pid for k in record.killed)
        ]
        deadline = time.monotonic() + self.grace_s
        while alive and time.monotonic() < deadline:
            alive = [i for i in alive if i.same(control.identity(i.pid))]
            if alive:
                time.sleep(self.poll_s)
        for identity in alive:
            if identity.same(control.identity(identity.pid)):
                control.kill_tree(identity.pid)
                record.leaked.append(asdict(identity))
        if record.leaked:
            record.findings.append(
                {
                    "level": "warning",
                    "rule": "cheme.aspen-session",
                    "message": "Aspen was still running after the session ended; killed "
                    + ", ".join(str(i["pid"]) for i in record.leaked),
                    "hint": "the worker could not end Aspen (its Quit failed, or COM never "
                    "handed it the server); see aspen-session.json",
                }
            )
        ambiguous = session.get("ambiguous") or []
        if "before" in session and not session.get("server") and not ambiguous:
            record.findings.append(
                {
                    "level": "warning",
                    "rule": "cheme.aspen-session",
                    "message": "no Aspen process was attributed to this run, so none was "
                    "checked or killed when it ended",
                    "hint": "check the machine for an Aspen left running by this run",
                }
            )
        if ambiguous:
            record.findings.append(
                {
                    "level": "warning",
                    "rule": "cheme.aspen-session",
                    "message": "new Aspen processes could not be attributed to this run and were "
                    "not killed: "
                    + ", ".join(str(p.get("pid")) for p in ambiguous if isinstance(p, dict)),
                    "hint": "end them yourself if they are left over from this run",
                }
            )
        session.update(killed=record.killed, leaked=record.leaked, previous=record.previous)
        (evidence / "aspen-session.json").write_text(
            json.dumps(session, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n"
        )


def _own_session_file(path: Path) -> bool:
    """Whether *path* is a session file of this user's cheme run: ``session.json`` in a
    ``cheme-aspen-*`` folder of this user's temporary directory, not a link."""
    try:
        temp = Path(tempfile.gettempdir()).resolve()
        return (
            path.name == "session.json"
            and path.parent.name.startswith(SESSION_PREFIX)
            and path.parent.parent.resolve() == temp
            and not path.is_symlink()
            and not path.parent.is_symlink()
        )
    except OSError:
        return False


def worker_digest(path: Path) -> str:
    import hashlib

    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
