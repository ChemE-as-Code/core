"""The Aspen Plus worker (ADR 0097): standard library at module level, pywin32 inside functions.

It runs in the Windows Python that ``CHEME_ASPEN_PYTHON`` names, as a copy staged by the
transport, and follows the resolved plan (``cheme/aspen-plan/v1``) in the request: it opens the
reviewed ``.bkp``, checks the guards and the component list, writes and reads back, runs, and
reads what the plan names. It decides nothing it can leave to core: the status codes, counts
and values it reads go to ``aspen-reads.json`` in the evidence folder, and core decides
convergence and publication. It stops before a run only where running would be wrong: a guard,
a component list, a write that does not read back, a flowsheeting option that writes a mapped
path.

It never kills a process: the transport does, from the identities recorded in the session file.
Message text (``BLKMSG``) travels as data and is never matched.

Usage: ``python aspen_worker.py request.json response.json session.json budget_s``
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

READS = "cheme/aspen-reads/v1"
RPC_E_CALL_REJECTED = -2147418111
RPC_E_DISCONNECTED = -2147417848
DISP_E_EXCEPTION = -2147352567
STOP_MARGIN_S = 15.0


class Stop(Exception):
    """The session stops before the run; the finding says why."""

    def __init__(self, rule: str, message: str, key: str | None = None, hint: str = ""):
        super().__init__(message)
        self.finding = {"level": "error", "rule": rule, "message": message, "hint": hint}
        if key is not None:
            self.finding["ids"] = [key]


def hresult(exc: BaseException) -> int | None:
    """The HRESULT of a COM error (pywintypes.com_error or a stand-in)."""
    value = getattr(exc, "hresult", None)
    if type(value) is int:
        return value
    args = getattr(exc, "args", ())
    return args[0] if args and type(args[0]) is int else None


class SessionFile:
    """The session record, rewritten atomically after every change, so the transport can
    read it at any moment (also after a crash)."""

    def __init__(self, path: Path):
        self.path = path
        self.data: dict[str, Any] = {"schema": "cheme/aspen-session/v1"}
        self.save()

    def update(self, **values: Any) -> None:
        self.data.update(values)
        self.save()

    def save(self) -> None:
        temp = self.path.with_suffix(".tmp")
        temp.write_text(
            json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n"
        )
        os.replace(temp, self.path)


class WindowsHost:
    """The operating system as the worker sees it (pywin32 and PowerShell)."""

    def registry(self, progid: str) -> tuple[str, str] | None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, progid + "\\CLSID") as key:
                clsid = winreg.QueryValue(key, None)
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"CLSID\\{clsid}\\LocalServer32") as key:
                server = winreg.QueryValue(key, None)
        except OSError:
            return None
        return clsid, server_image(server)

    def file_version(self, image: str) -> str | None:
        try:
            import win32api

            info = win32api.GetFileVersionInfo(image, "\\")
        except Exception:  # noqa: BLE001 - an unreadable version is reported, not fatal
            return None
        ms, ls = info["FileVersionMS"], info["FileVersionLS"]
        return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}.{ls & 0xFFFF}"

    def languages(self) -> dict[str, Any]:
        import ctypes

        kernel = ctypes.windll.kernel32
        buffer = ctypes.create_unicode_buffer(85)
        kernel.GetUserDefaultLocaleName(buffer, 85)
        return {"windows_ui": kernel.GetUserDefaultUILanguage(), "locale": buffer.value}

    def snapshot(self, image: str) -> list[dict[str, Any]]:
        name = Path(image).name.replace("'", "")
        script = (
            f"Get-CimInstance Win32_Process -Filter \"Name='{name}'\" | ForEach-Object "
            "{ [pscustomobject]@{ pid = [int]$_.ProcessId; image = $_.Name; "
            "created = $_.CreationDate.ToUniversalTime().ToString('o'); "
            "session = [int]$_.SessionId; command_line = $_.CommandLine; "
            "parent = [int]$_.ParentProcessId } } | ConvertTo-Json -Compress"
        )
        return self._query(script)

    def children(self, pid: int) -> list[dict[str, Any]]:
        script = (
            f"Get-CimInstance Win32_Process -Filter 'ParentProcessId={int(pid)}' | ForEach-Object "
            "{ [pscustomobject]@{ pid = [int]$_.ProcessId; image = $_.Name; "
            "created = $_.CreationDate.ToUniversalTime().ToString('o'); "
            "session = [int]$_.SessionId; command_line = $_.CommandLine; "
            "parent = [int]$_.ParentProcessId } } | ConvertTo-Json -Compress"
        )
        return self._query(script)

    def _query(self, script: str) -> list[dict[str, Any]]:
        done = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            check=False,
        )
        try:
            data = json.loads(done.stdout or "[]")
        except ValueError:
            return []
        return [data] if isinstance(data, dict) else [d for d in data if isinstance(d, dict)]

    def own_session(self) -> int | None:
        import ctypes

        session = ctypes.c_ulong()
        ok = ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(session))
        return int(session.value) if ok else None

    def server_pid(self, app: Any) -> int | None:
        """``CoGetServerPID`` is not wrapped by pywin32 and unverified (verify-live item 3)."""
        return None

    def connect(self, progid: str) -> Any:
        """A new server, late bound: ``dynamic.Dispatch`` never reads a ``gen_py`` cache."""
        import pythoncom
        import pywintypes
        from win32com.client import dynamic

        pythoncom.CoInitialize()
        clsid = pywintypes.IID(progid)
        unknown = pythoncom.CoCreateInstanceEx(
            clsid, None, pythoncom.CLSCTX_LOCAL_SERVER, None, (pythoncom.IID_IDispatch,)
        )[0]
        return dynamic.Dispatch(unknown)

    def release(self) -> None:
        import pythoncom

        pythoncom.CoUninitialize()


def server_image(command: str) -> str:
    """The executable of a ``LocalServer32`` command. V14 registers it unquoted, with spaces in
    the path (``C:\\Program Files\\AspenTech\\...\\aspenplus.exe -Automation``, verify-live
    item 1)."""
    command = command.strip()
    if command.startswith('"'):
        return command[1:].split('"', 1)[0]
    end = command.lower().find(".exe")
    return command[: end + 4] if end >= 0 else command.split()[0]


def allow_bad_context() -> None:
    """Treat ``DISP_E_EXCEPTION`` as a bad-context error of late binding, at run time (the
    group's fix edited site-packages); only if verify-live item 22 shows it is needed."""
    from win32com.client import dynamic

    if DISP_E_EXCEPTION not in dynamic.ERRORS_BAD_CONTEXT:
        dynamic.ERRORS_BAD_CONTEXT.append(DISP_E_EXCEPTION)


# -- tree access --------------------------------------------------------------------------------


def node(tree: Any, path: str) -> Any:
    try:
        return tree.FindNode(path)
    except Exception:  # noqa: BLE001 - a COM error on lookup means the node is not there
        return None


def value_of(found: Any) -> Any:
    value = found.Value
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value if isinstance(value, (int, float, str)) or value is None else str(value)


def unit_of(found: Any) -> str | None:
    try:
        unit = found.UnitString
    except Exception:  # noqa: BLE001 - a node without a unit
        return None
    unit = (unit or "").strip() if isinstance(unit, str) else None
    return unit or None


def read(tree: Any, path: str) -> dict[str, Any]:
    found = node(tree, path)
    if found is None:
        return {"path": path, "value": None, "unit_string": None, "missing": True}
    return {"path": path, "value": value_of(found), "unit_string": unit_of(found)}


def names(tree: Any, path: str) -> list[str] | None:
    """The children's names; [] for a leaf (Aspen raises on its ``Elements``). An element can
    be None (seen beside a block's folders), and is skipped."""
    found = node(tree, path)
    if found is None:
        return None
    try:
        elements = found.Elements
        items = [elements.Item(i) for i in range(elements.Count)]
    except Exception:  # noqa: BLE001 - "an operation specific to a list node on a leaf node"
        return []
    return [str(item.Name) for item in items if item is not None]


def unit_column(tree: Any, table: str, row: int, unit: str) -> int | None:
    """The Unit Table column of *unit* in *row* (verify-live item 13): the unit-row attribute
    counts from 1 and ``Elements.Item`` from 0, so row 22 (TEMPERATURE) is ``Item(21)``; the
    unit's node holds its column, which ``SetValueAndUnit`` takes."""
    quantity = node(tree, table)
    if quantity is None or type(row) is not int or row < 1:
        return None
    try:
        column = quantity.Elements.Item(row - 1).Elements.Item(unit).Value
    except Exception:  # noqa: BLE001 - an unknown unit in that row
        return None
    return int(column) if type(column) in (int, float) else None


def tokens_equal(value: Any, token: str) -> bool:
    return isinstance(value, str) and value.strip().upper() == token.strip().upper()


def close(a: Any, b: float) -> bool:
    return type(a) in (int, float) and abs(a - b) <= max(1e-12, 1e-9 * max(abs(a), abs(b)))


# -- the session --------------------------------------------------------------------------------


def run(
    request: dict[str, Any],
    *,
    host: Any,
    session: SessionFile,
    evidence: Path,
    deadline: float,
    clock=time.monotonic,
    sleep=time.sleep,
) -> dict[str, Any]:
    """One Aspen Plus session for *request*; returns a ``cheme/adapter-result/v2`` skeleton
    (core's ``normalize`` completes it). Never raises."""
    plan = request["configuration"]
    reads: dict[str, Any] = {"schema": READS, "stage": "started", "writes": []}
    findings: list[dict[str, Any]] = []
    version = None
    app = None
    try:
        version, app = _open(request, plan, host, session, reads)
        _check_model(app.Tree, plan, reads)
        _write(app.Tree, plan, reads)
        _run(app, plan, reads, deadline, clock, sleep)
        children = _engine(host, session)
        _read(app.Tree, plan, reads)
        session.update(engine=children)
        reads["stage"] = "complete"
    except Stop as stop:
        findings.append(stop.finding)
    except Exception as exc:  # noqa: BLE001 - every COM failure becomes a finding
        code = hresult(exc)
        rule = (
            "cheme.aspen-licence-unavailable"
            if code is not None and code in plan.get("licence_hresults", [])
            else "cheme.aspen-session"
        )
        findings.append(
            {
                "level": "error",
                "rule": rule,
                "message": f"COM error {code if code is not None else type(exc).__name__}: {exc}",
                "hint": "see aspen-session.json; if no licence was free, retry later",
            }
        )
    finally:
        session.update(ended=_close(app, host, session))
    (evidence / "aspen-reads.json").write_text(
        json.dumps(reads, indent=2, ensure_ascii=False, allow_nan=False),
        encoding="utf-8",
        newline="\n",
    )
    failed = reads["stage"] != "complete"
    return {
        "schema": "cheme/adapter-result/v2",
        "case": request["case"],
        # never "converged": core's normalize decides that from the reads
        "status": "failed" if failed else "not-converged",
        "solver": {"name": "Aspen Plus", "version": version},
        "outcome": {"mode": "steady-state", "convergence": "unknown"},
        "streams": [],
        "findings": findings,
    }


def _open(request, plan, host, session, reads):
    progid = plan["progid"]
    found = host.registry(progid)
    if found is None:
        raise Stop("cheme.aspen-session", f"the ProgID {progid} is not registered")
    clsid, image = found
    version = host.file_version(image)
    session.update(
        progid=progid,
        clsid=clsid,
        image=Path(image).name,
        version=version,
        languages=host.languages(),
    )
    if version is None or not version.startswith(plan["file_version_prefix"]):
        raise Stop(
            "cheme.aspen-session",
            f"{Path(image).name} has version {version}, not release {plan['release']} "
            f"({plan['file_version_prefix']}*)",
            hint="install the declared release, or declare the installed one",
        )
    before = host.snapshot(image)
    session.update(before=before)
    own = host.own_session()
    try:
        app = host.connect(progid)
    except Exception:
        # A failed activation can leave the server it started running, with no call to end
        # it (CO_E_SERVER_EXEC_FAILURE without SYSTEMDRIVE, item 1): record it, so the
        # transport ends it after its identity check.
        with contextlib.suppress(Exception):
            session.update(server=_attribute(host, None, image, before, own, session))
        raise
    server = _attribute(host, app, image, before, own, session)
    session.update(server=server)
    if len(server) != 1:
        # Never open, run or quit a server this session cannot call its own: it may be one
        # the user started, and an unattributed one cannot be killed on a timeout.
        raise Stop(
            "cheme.aspen-session",
            (
                f"{len(session.data.get('ambiguous') or [])} new Aspen server processes; none "
                "is attributed to this run"
                if session.data.get("ambiguous")
                else "no new Aspen server process could be attributed to this run (the process "
                "list was unreadable, or COM attached to an Aspen already running)"
            )
            + "; stopped before opening the model",
            hint="close other Aspen sessions started by COM on this machine and retry",
        )
    app.SuppressDialogs = 1
    app.InitFromArchive2(str(Path(request["input"]).resolve()))
    app.Visible = False
    session.update(licence=True)
    _engine(host, session)  # the engine starts with the model, not the run (item 3)
    reads["property_method"] = read(app.Tree, plan["tree"]["property_method"])["value"]
    reads["binary_parameters"] = _binary_pairs(app.Tree, plan, reads["property_method"])
    return version, app


def _binary_pairs(tree, plan, method) -> dict[str, Any] | None:
    """The pairs the model's input gives for its activity-coefficient method's binary
    parameter, [] for none; None for another method or a tree this cannot read (core#593)."""
    parameter = (plan.get("activity_parameters") or {}).get(str(method or "").upper())
    layout = plan["tree"]
    if parameter is None or "binary_interaction" not in layout:
        return None
    root = layout["binary_interaction"]
    sets = names(tree, root)
    if sets is None:
        return None
    found = f"{parameter}-1"
    pairs = (
        _iterated(tree, f"{root}\\{found}\\{layout['binary_pairs']}\\{parameter}")
        if found in sets
        else []
    )
    return {"parameter": parameter, "set": found, "pairs": pairs or []}


def _iterated(tree, path) -> list[str] | None:
    """The children of a two-dimensional node (a pair list such as ``BDBANK2\\NRTL``, whose
    elements are named ``"MEOH H2O"``): ``Item(i)`` returns None on it, iteration lists them
    (observed on V14, core#593)."""
    found = node(tree, path)
    if found is None:
        return None
    try:
        return [str(item.Name) for item in found.Elements if item is not None]
    except Exception:  # noqa: BLE001 - a leaf, as names()
        return []


def _attribute(host, app, image, before, own, session) -> list[dict[str, Any]]:
    """The server process this session started; ambiguous candidates are only recorded."""
    pid = host.server_pid(app) if app is not None else None
    after = host.snapshot(image)
    if pid is not None:
        return [p for p in after if p.get("pid") == pid]
    known = {p.get("pid") for p in before}
    candidates = [
        p
        for p in after
        if p.get("pid") not in known
        and (own is None or p.get("session") == own)
        and "-embedding" in str(p.get("command_line") or "").lower()
    ]
    if len(candidates) == 1:
        return candidates
    session.update(ambiguous=candidates)
    return []


def _engine(host, session) -> list[dict[str, Any]]:
    """The children of the recorded server (``apmain.exe``, which starts when the model is
    opened, and its helpers); added to those already recorded, never replacing them (the
    transport checks each)."""
    children: list[dict[str, Any]] = list(session.data.get("engine") or [])
    for server in session.data.get("server") or []:
        known = {(c.get("pid"), c.get("created")) for c in children}
        children += [
            c for c in host.children(server["pid"]) if (c.get("pid"), c.get("created")) not in known
        ]
    session.update(engine=children)
    return children


def _check_model(tree, plan, reads) -> None:
    layout = plan["tree"]
    model = names(tree, layout["components"])
    reads["components"] = model
    if model is None or sorted(model) != sorted(plan["components"]):
        raise Stop(
            "cheme.aspen-mapping-invalid",
            f"the model's components {model} differ from aspen.components {plan['components']}",
            hint="map every Aspen component, and no other",
        )
    targets: dict[str, list[str]] = {}
    sub = layout.get("flowsheeting_targets")
    if sub:
        for kind, root in layout["flowsheeting"].items():
            for name in names(tree, root) or []:
                listed = names(tree, f"{root}\\{name}\\{sub}") or []
                values = [value_of(node(tree, f"{root}\\{name}\\{sub}\\{x}")) for x in listed]
                targets[f"{kind} {name}"] = [str(v) for v in values if v]
    reads["flowsheeting"] = targets
    written = {w["path"]: w["key"] for w in plan["writes"]}
    for owner, paths in targets.items():
        for path in paths:
            if path in written:
                raise Stop(
                    "cheme.aspen-mapping-invalid",
                    f"{owner} changes {path}, which aspen: writes",
                    written[path],
                    "remove the option from the reviewed model, or stop mapping the path",
                )


def _write(tree, plan, reads) -> None:
    layout = plan["tree"]
    for write in plan["writes"]:
        key, path = write["key"], write["path"]
        for guard in write["require"]:
            got = node(tree, guard["path"])
            value = value_of(got) if got is not None else None
            if not tokens_equal(value, guard["token"]):
                raise Stop(
                    "cheme.aspen-write-adjusted",
                    f"{guard['path']} is {value!r}, not {guard['token']}",
                    key,
                    "the reviewed model is specified differently from what aspen: assumes",
                )
        target = node(tree, path)
        if target is None:
            raise Stop("cheme.aspen-mapping-invalid", f"{path} is not in the model", key)
        if write["unit"] is None:
            target.Value = write["value"]
        else:
            row = target.AttributeValue(layout["attributes"]["unit_row"])
            column = unit_column(tree, layout["unit_table"], row, write["unit"])
            if column is None:
                raise Stop(
                    "cheme.aspen-unit-mismatch",
                    f"{write['unit']} is not a unit of {path} in the Unit Table",
                    key,
                )
            target.SetValueAndUnit(write["value"], column)
        back = {"value": value_of(target), "unit_string": unit_of(target)}
        reads["writes"].append({"key": key, "path": path, "written": back})
        if write["unit"] is not None and back["unit_string"] != write["unit"]:
            raise Stop(
                "cheme.aspen-unit-mismatch",
                f"{path} reads back in {back['unit_string']}, not {write['unit']}",
                key,
            )
        if not close(back["value"], write["value"]):
            raise Stop(
                "cheme.aspen-write-adjusted",
                f"{path} reads back {back['value']!r}, not the written {write['value']:g}",
                key,
                "Aspen kept another value; check the model's limits for this input",
            )


def _run(app, plan, reads, deadline, clock, sleep) -> None:
    engine = app.Engine
    if not plan["keep_estimates"]:
        engine.Reinit(plan["tree"]["reinit"])
    engine.Run2(1)
    rejected = 0
    while True:
        if clock() > deadline - STOP_MARGIN_S:
            engine.Stop()
            raise Stop(
                "cheme.aspen-not-converged",
                "the run did not finish within the time limit; the engine was stopped",
                hint="raise aspen.timeout_s (at most 3600 s) or review the model",
            )
        try:
            running = engine.IsRunning
        except Exception as exc:
            if hresult(exc) != RPC_E_CALL_REJECTED:
                raise
            rejected += 1
            sleep(0.5)
            continue
        if not running:
            break
        sleep(0.5)
    reads["engine"] = {"rejected_polls": rejected}


def _read(tree, plan, reads) -> None:
    layout = plan["tree"]
    status = layout["attributes"]["status"]
    for write in reads["writes"]:
        target = node(tree, write["path"])
        write["after_run"] = {
            "value": value_of(target) if target is not None else None,
            "unit_string": unit_of(target) if target is not None else None,
        }
    for write in plan["writes"]:
        got = next(
            w for w in reads["writes"] if w["key"] == write["key"] and w["path"] == write["path"]
        )
        used = read(tree, write["used"]["path"])
        got["used"] = {"value": used["value"], "unit_string": used["unit_string"]}
    reads["blocks"] = _blocks(tree, layout["blocks"], status, layout)
    for kind, root in layout["flowsheeting"].items():
        for name in names(tree, root) or []:
            found = node(tree, f"{root}\\{name}")
            reads["blocks"].append(
                {
                    "id": name,
                    "kind": kind,
                    "path": f"{root}\\{name}",
                    "code": _status(found, status),
                    "has_results": _has_results(tree, f"{root}\\{name}\\Output"),
                    "active": None,
                    "messages": [],
                }
            )
    reads["convergence"] = _convergence(tree, layout, status)
    reads["per_error"] = read(tree, layout["per_error"])["value"]
    reads["outputs"] = [{"key": o["key"], **read(tree, o["path"])} for o in plan["outputs"]]
    reads["compare"] = [{"key": c["key"], **read(tree, c["path"])} for c in plan["compare"]]


def _status(found: Any, attribute: int) -> Any:
    if found is None:
        return None
    try:
        code = found.AttributeValue(attribute)
    except Exception:  # noqa: BLE001 - a node without a status
        return None
    return int(code) if type(code) in (int, float) else None


def _blocks(tree, root: str, status: int, layout) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for name in names(tree, root) or []:
        path = f"{root}\\{name}"
        block = node(tree, path)
        messages = read(tree, f"{path}\\Output\\BLKMSG")["value"]
        found.append(
            {
                "id": name,
                "kind": "block",
                "path": path,
                "code": _status(block, status),
                "has_results": _has_results(tree, f"{path}\\Output"),
                "active": _active(block, layout.get("active_attribute")),
                "messages": [messages] if messages else [],
            }
        )
        if node(tree, f"{path}\\Data\\Blocks") is not None:  # a hierarchy block
            found += _blocks(tree, f"{path}\\Data\\Blocks", status, layout)
    return found


def _has_results(tree, output: str) -> bool | None:
    """Whether the block's Output folder holds a result: a number with a unit. Without results
    Aspen still fills the folder with unitless placeholders (0, 1) and its message, so a value
    alone proves nothing (verify-live item 8)."""
    for name in names(tree, output) or []:
        if name.upper() == "BLKMSG":
            continue
        got = node(tree, f"{output}\\{name}")
        if got is None or unit_of(got) is None:
            continue
        value = value_of(got)
        if type(value) in (int, float):
            return True
    return False


def _active(block: Any, attribute: Any) -> bool | None:
    if block is None or attribute is None:
        return None
    try:
        return bool(block.AttributeValue(attribute))
    except Exception:  # noqa: BLE001
        return None


def _convergence(tree, layout, status: int) -> list[dict[str, Any]]:
    root = layout["convergence"]
    counts = layout["convergence_counts"]
    found = []
    for name in names(tree, root) or []:
        path = f"{root}\\{name}"
        tot = read(tree, f"{path}\\{counts['tot_iter']}")["value"]
        maxit = read(tree, f"{path}\\{counts['maxit']}")["value"]
        found.append(
            {
                "id": name,
                "path": path,
                "code": _status(node(tree, path), status),
                "tot_iter": tot if type(tot) in (int, float) else None,
                "maxit": maxit if type(maxit) in (int, float) else None,
            }
        )
    return found


def _close(app, host, session) -> str:
    """Close without saving, then quit; each step on its own, so one failure does not keep
    Aspen open. The transport kills what is left."""
    if app is None:  # never connected, or connected to a server it could not attribute
        with contextlib.suppress(Exception):
            host.release()
        return "not-opened"
    how = "quit"
    closed = False
    for step in ("Close", "Quit"):
        try:
            getattr(app, step)()
            closed = closed or step == "Close"
        except Exception as exc:  # noqa: BLE001 - the transport reports a process left running
            # Close usually ends the server itself, so Quit then finds it gone (item 6)
            if not (closed and step == "Quit" and hresult(exc) == RPC_E_DISCONNECTED):
                how = "error"
    with contextlib.suppress(Exception):  # cleanup: the transport reports what is left
        _engine(host, session)
    with contextlib.suppress(Exception):
        host.release()
    return how


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 4:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    start = time.monotonic()
    request_path, response_path, session_path, budget = args
    try:
        import pythoncom  # noqa: F401 - pywin32 is required
    except ImportError:
        print("The Aspen worker needs pywin32 in CHEME_ASPEN_PYTHON", file=sys.stderr)
        return 3
    request = json.loads(Path(request_path).read_text(encoding="utf-8"))
    result = run(
        request,
        host=WindowsHost(),
        session=SessionFile(Path(session_path)),
        evidence=Path(request["evidence"]),
        deadline=start + float(budget),
    )
    Path(response_path).write_text(json.dumps(result), encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
