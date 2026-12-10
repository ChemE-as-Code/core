"""Standard lumps of bioprocessing (``data/biomass-and-media.yaml``): microbial biomass with its
per-C-mol formula, and the proximate composition of complex media (beet molasses, corn steep
liquor, yeast extract), each with its source and variability. A plant gives a lump's
``elemental_composition`` in ``process/materials.yaml`` from these or from its own analysis
(ADR 0081)."""

from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import Any

import yaml

DATA = Path(__file__).with_name("data") / "biomass-and-media.yaml"


@cache
def lumps() -> dict[str, dict[str, Any]]:
    """Lump id -> its entry (``name``, ``formula`` or None, ``source``, ``variability``, ...)."""
    return dict(yaml.safe_load(DATA.read_text(encoding="utf-8"))["lumps"])


def lump(name: str) -> dict[str, Any] | None:
    """The entry of lump *name*; None when there is none."""
    return lumps().get(name)
