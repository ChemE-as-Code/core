"""Aspen Plus, out of process: a simulator model (``domains/process/simulation/translate``) in,
the solved streams out, as JSON through ``aspen_worker.py`` (ADR 0080).

Aspen Plus is Windows software with a COM automation interface (``Apwn.Document``), licensed
per machine: the worker runs where Aspen Plus is installed, and cheme-as-code never imports
``win32com`` itself (the IDAES pattern of ADR 0039; there is no Docker image). Where it runs:

- ``CHEME_ASPEN_COMMAND``: the command, as a shell would split it (a remote Windows host);
  it runs a copy of ``aspen_worker.py`` itself, the request goes to its stdin;
- ``CHEME_ASPEN_PYTHON``: the Windows Python with pywin32 that drives Aspen Plus (Aspen Plus
  V14.0 is what the worker's node paths were verified against); the worker runs as
  ``<python> -I aspen_worker.py``.

Without either, :class:`AspenPlusUnavailable` is raised (the finding ``sim-unavailable``).
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
from pathlib import Path
from typing import Any

WORKER = Path(__file__).with_name("aspen_worker.py")
#: Seconds one solve may take (a flowsheet is built, run twice for the feed flows, and saved).
TIMEOUT = 1800
HINT = (
    "set CHEME_ASPEN_PYTHON to a Windows Python with pywin32 (pip install pywin32) on a machine "
    "with Aspen Plus V14 installed and licensed, or use simulator: dwsim in "
    "process/simulation.yaml"
)


class AspenPlusUnavailable(RuntimeError):
    """No Aspen Plus to run: neither ``CHEME_ASPEN_PYTHON`` nor ``CHEME_ASPEN_COMMAND``."""


class AspenPlusFailed(RuntimeError):
    """The worker ran and failed (Aspen error, crash, timeout)."""


def _command() -> list[str]:
    if os.environ.get("CHEME_ASPEN_COMMAND"):
        return shlex.split(os.environ["CHEME_ASPEN_COMMAND"])
    python = os.environ.get("CHEME_ASPEN_PYTHON")
    if not python:
        raise AspenPlusUnavailable(
            f"Aspen Plus is not available: CHEME_ASPEN_PYTHON is not set; {HINT}"
        )
    if not Path(python).exists():
        raise AspenPlusUnavailable(
            f"Aspen Plus is not available: CHEME_ASPEN_PYTHON ({python}) does not exist; {HINT}"
        )
    return [python, "-I", str(WORKER)]


def solve(model: dict[str, Any], save: Path | None = None, details: bool = False) -> dict[str, Any]:
    """Solve *model* in Aspen Plus; with *save*, also write the flowsheet there (``.bkp`` or
    ``.apw``).

    Returns the worker's result in the shape of :func:`chemeascode.integrations.dwsim.solve`:
    ``version`` (the Aspen Plus version its COM server reports), ``converged`` (every block
    reports success and the run-status error is 0), ``iterations`` (the engine runs of one
    solve: two while the feed flows are being converted to the moles Aspen takes), ``messages``,
    ``streams`` (id -> ``temperature_K``, ``pressure_Pa``, ``mass_flow_kg_s``,
    ``molar_flow_mol_s``, ``mole_fractions`` by compound id, ``vapor_fraction``),
    ``units`` (id -> ``duty_kW``; a column ``condenser_kW``, ``reboiler_kW``, ``reflux_ratio``,
    ``top_temperature_K``, ``bottom_temperature_K``; a shortcut column also ``min_reflux``,
    ``min_stages``, ``stages``; a reactor also ``extents_kmol_h``), ``energies`` (id ->
    ``duty_kW``) and ``save_error`` when the flowsheet could not be saved.
    """
    command = _command()
    target = None
    if save is not None:
        save.parent.mkdir(parents=True, exist_ok=True)
        target = str(save.resolve())
    request = json.dumps({"model": model, "save": target, "details": details})
    try:
        done = subprocess.run(
            command,
            input=request,
            check=False,
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
        )
    except subprocess.TimeoutExpired as failure:
        raise AspenPlusFailed(f"Aspen Plus did not finish within {TIMEOUT} s") from failure
    except OSError as failure:
        raise AspenPlusUnavailable(f"Aspen Plus is not available: {failure}; {HINT}") from failure
    result = parse(done.stdout)
    if not result.get("ok"):
        tail = " | ".join((done.stderr or "").strip().splitlines()[-5:])
        reason = result.get("error") or tail or f"exit code {done.returncode}"
        raise AspenPlusFailed(f"Aspen Plus failed: {reason}")
    return result


def parse(stdout: str) -> dict[str, Any]:
    """The worker's result: the last line of its output (JSON); ``{}`` when there is none."""
    lines = (stdout or "").strip().splitlines()
    if not lines:
        return {}
    try:
        result = json.loads(lines[-1])
    except json.JSONDecodeError:
        return {}
    return result if isinstance(result, dict) else {}
