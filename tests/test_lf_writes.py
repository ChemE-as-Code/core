"""Every text file cheme writes uses LF on every platform (#493).

Text mode translates "\\n" to the platform newline, so on Windows a plain ``write_text`` or
``open(..., "w")`` writes CRLF. Each such call in ``src/`` must pass ``newline=`` (``"\\n"``,
or ``""`` where the text is passed through unchanged); bytes writes are not affected.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).parents[1] / "src" / "chemeascode"
# copied into a plant repository as they are; they write run logs, not cheme outputs
EXCLUDED = ("templates",)
# A module of a generator fingerprint (``GENERATOR_MODULES``): editing it marks every plant's
# output as outdated, so it waits for the next change of that generator.
KNOWN = {"domains/spatial/model.py:1036: write_text"}


def _mode(call: ast.Call, position: int) -> str | None:
    for keyword in call.keywords:
        if keyword.arg == "mode":
            return keyword.value.value if isinstance(keyword.value, ast.Constant) else None
    if len(call.args) > position and isinstance(call.args[position], ast.Constant):
        return call.args[position].value
    return None


def _text_writes_without_newline(path: Path) -> list[str]:
    found = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.Call) or any(k.arg == "newline" for k in node.keywords):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
        if name == "write_text":
            found.append(f"{path.relative_to(SRC)}:{node.lineno}: write_text")
        elif name in ("open", "fdopen"):
            # Path.open(mode) / open(file, mode) / os.fdopen(fd, mode)
            mode = _mode(node, 0 if isinstance(func, ast.Attribute) and name == "open" else 1)
            if isinstance(mode, str) and set(mode) & set("wax") and "b" not in mode:
                found.append(f"{path.relative_to(SRC)}:{node.lineno}: {name}({mode!r})")
    return found


def test_every_text_write_sets_the_newline() -> None:
    found = [
        hit
        for path in sorted(SRC.rglob("*.py"))
        if not set(EXCLUDED) & set(path.relative_to(SRC).parts)
        for hit in _text_writes_without_newline(path)
        if hit.replace("\\", "/") not in KNOWN
    ]
    assert not found, "text writes without newline= (CRLF on Windows):\n" + "\n".join(found)
