"""pyDEXPI's range in pyproject.toml, its lock and CI's job on the lower bound agree (ADR 0133)."""

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _release(text: str) -> tuple[int, ...]:
    parts = [int(part) for part in text.split(".")]
    return tuple(parts + [0] * (3 - len(parts)))


def _range() -> str:
    dependencies = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "dependencies"
    ]
    return next(d for d in dependencies if re.match(r"pydexpi\b", d))


def test_ci_tests_the_lower_bound_of_the_pydexpi_range():
    lower = re.search(r">=\s*([\d.]+)", _range())
    assert lower, _range()
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    installed = re.findall(r"pip install 'pydexpi\[yaml\]==([\d.]+)'", ci)
    assert [_release(v) for v in installed] == [_release(lower.group(1))]
    assert f"m.version('pydexpi') == '{installed[0]}'" in ci


def test_the_lock_is_inside_the_pydexpi_range():
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    locked = next(p["version"] for p in lock["package"] if p["name"] == "pydexpi")
    lower = re.search(r">=\s*([\d.]+)", _range()).group(1)
    upper = re.search(r"<\s*([\d.]+)", _range()).group(1)
    assert _release(lower) <= _release(locked) < _release(upper)
