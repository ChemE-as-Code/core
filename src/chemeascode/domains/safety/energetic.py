"""A screen of components for energetic groups and their oxygen balance (ADR 0088).

Each component with a ``smiles`` is matched against the groups of ``data/energetic-groups.yaml``
(the UN Manual of Tests and Criteria, 7th revised edition 2019, Appendix 6, Table A6.1, and
Bretherick's Handbook of Reactive Chemical Hazards, 8th edition, Urben 2017), through RDKit
(extra ``chemistry``, :func:`chemeascode.integrations.rdkit.substructure_matches`). The oxygen
balance of a CHNO formula is the UN Appendix 6 one, ``OB = -1600 (2x + y/2 - z) / M`` percent
for ``CxHyOz`` (nitrogen leaves as N2), with ``M`` from the formula; a formula with any other
element has none here (refused rather than guessed).

A match is a flag, not a classification: :mod:`.reaction_hazards` turns it into a finding that
asks for calorimetry (DSC, then ARC) before a criticality class is reported. A ``toxic`` group
(cyanide) flags a toxic-gas release, not an energetic hazard. The UN screening (Appendix 6,
3.3) needs no explosive acceptance test where the oxygen balance is below
``oxygen_balance_exempt`` (-200 %); the screen reports that, it still asks for the thermal
stability.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

import yaml

from chemeascode.domains.chemistry.formulas import ATOMIC_MASS, parse_formula

TABLE = Path(__file__).parent / "data" / "energetic-groups.yaml"
#: The extra that holds RDKit.
EXTRA = "pip install 'cheme-as-code[chemistry]'"


@dataclass
class Group:
    id: str
    name: str
    kind: str  # energetic | toxic
    smarts: str
    source: str


@dataclass
class EnergeticHit:
    """One component's groups (ids), its oxygen balance (percent, None outside CHNO) and
    whether the UN screening exempts it from the explosive acceptance tests."""

    component: str
    groups: list[str] = field(default_factory=list)
    toxic: list[str] = field(default_factory=list)
    oxygen_balance: float | None = None
    un_exempt: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "groups": self.groups,
            "toxic": self.toxic,
            "oxygen_balance": self.oxygen_balance,
            "un_exempt": self.un_exempt,
        }


@cache
def _table() -> tuple[list[Group], float]:
    data = yaml.safe_load(TABLE.read_text(encoding="utf-8"))
    return [Group(**g) for g in data["groups"]], float(data["oxygen_balance_exempt"])


def groups() -> list[Group]:
    """The groups of the package table."""
    return list(_table()[0])


def oxygen_balance(formula: str) -> float | None:
    """Percent, UN Appendix 6: ``-1600 (2 C + H/2 - O) / M`` for a formula of C, H, N and O
    only (with carbon or hydrogen); None for any other element or an unreadable formula."""
    atoms = parse_formula(formula or "")
    if not atoms or set(atoms) - {"C", "H", "N", "O"} or not {"C", "H"} & set(atoms):
        return None
    mass = sum(ATOMIC_MASS[e] * n for e, n in atoms.items())
    c, h, o = atoms.get("C", 0), atoms.get("H", 0), atoms.get("O", 0)
    return -1600.0 * (2 * c + h / 2 - o) / mass


def screen_component(component: str, smiles: str, formula: str = "") -> EnergeticHit:
    """The groups *smiles* carries and the oxygen balance of *formula*. ``ImportError`` without
    RDKit, ``ValueError`` for a SMILES RDKit cannot read."""
    from chemeascode.integrations.rdkit import substructure_matches

    table, exempt = _table()
    found = set(substructure_matches(smiles, {g.id: g.smarts for g in table}))
    hit = EnergeticHit(component)
    hit.groups = [g.id for g in table if g.id in found and g.kind == "energetic"]
    hit.toxic = [g.id for g in table if g.id in found and g.kind == "toxic"]
    if hit.groups:
        if not formula:
            from chemeascode.integrations.rdkit import smiles_identity

            formula = smiles_identity(smiles)[1]
        hit.oxygen_balance = oxygen_balance(formula)
        hit.un_exempt = hit.oxygen_balance is not None and hit.oxygen_balance < exempt
    return hit


def group_names(ids: list[str]) -> str:
    """The groups' names, for a message."""
    names = {g.id: g.name for g in _table()[0]}
    return ", ".join(names.get(i, i) for i in ids)
