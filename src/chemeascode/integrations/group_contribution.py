"""Group-contribution and similarity-variable estimates through ``thermo`` and ``chemicals``
(extra ``props``, MIT licence, the group tables as their authors transcribed them) with RDKit
(extra ``chemistry``) for the molecule. Local, no network; every library is imported inside the
functions. What may be claimed from these numbers is decided in
:mod:`chemeascode.domains.chemistry.estimates`, not here.

- Joback and Reid (Chem. Eng. Commun. 57, 233, 1987): thermo's ``Joback``, its 41 groups
  assigned with the SMARTS of J. Biggs (thermo ``J_BIGGS_JOBACK_SMARTS``);
- Lastovka, Fulem, Becerra and Shaw (Fluid Phase Equilib. 268, 134, 2008), solid heat capacity
  from the similarity variable: chemicals ``Lastovka_solid``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class EstimationError(Exception):
    """A library is missing, or the molecule cannot be read or fragmented."""


@dataclass(frozen=True)
class Molecule:
    """What the range checks need to know about a molecule."""

    smiles: str  # canonical
    formula: str  # Hill order
    molar_mass: float  # g/mol, average atomic masses
    heavy_atoms: int
    atom_count: int  # with hydrogens
    charge: int
    fragments: int
    #: element symbol -> number of atoms (hydrogens included)
    elements: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class JobackFragments:
    """thermo's fragmentation: group number (1-41, Joback's order) -> count, and its status."""

    counts: dict[int, int]
    #: thermo's ``status``: "OK" when every heavy atom is in exactly one group
    status: str
    success: bool


def installed() -> list[str]:
    """The libraries missing for the estimates (empty when all are there)."""
    from importlib.util import find_spec

    return [name for name in ("rdkit", "thermo", "chemicals") if find_spec(name) is None]


def molecule(smiles: str) -> Molecule:
    """*smiles* read by RDKit; :class:`EstimationError` when it does not parse."""
    try:
        from rdkit import Chem, rdBase
        from rdkit.Chem import Descriptors, rdMolDescriptors
    except ImportError as failure:
        raise EstimationError("RDKit is not installed (extra chemistry)") from failure
    with rdBase.BlockLogs():
        mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise EstimationError(f"RDKit cannot read the SMILES {smiles!r}")
    with_h = Chem.AddHs(mol)
    elements: dict[str, int] = {}
    for atom in with_h.GetAtoms():
        elements[atom.GetSymbol()] = elements.get(atom.GetSymbol(), 0) + 1
    return Molecule(
        smiles=Chem.MolToSmiles(mol),
        formula=rdMolDescriptors.CalcMolFormula(mol),
        molar_mass=Descriptors.MolWt(mol),
        heavy_atoms=mol.GetNumHeavyAtoms(),
        atom_count=with_h.GetNumAtoms(),
        charge=Chem.GetFormalCharge(mol),
        fragments=len(Chem.GetMolFrags(mol)),
        elements=elements,
    )


def joback_groups() -> dict[int, str]:
    """Joback's group number -> its symbol (e.g. ``-OH (alcohol)``)."""
    from thermo.group_contribution.joback import J_BIGGS_JOBACK_SMARTS

    return {i + 1: row[1] for i, row in enumerate(J_BIGGS_JOBACK_SMARTS)}


def _joback(smiles: str, tb: float | None = None) -> Any:
    try:
        from thermo.group_contribution.joback import Joback
    except ImportError as failure:
        raise EstimationError(f"thermo is not installed (extra props): {failure}") from failure
    try:
        return Joback(smiles, Tb=tb)
    except Exception as failure:  # noqa: BLE001 - thermo's fragmentation failed outright
        raise EstimationError(f"Joback fragmentation of {smiles!r} failed: {failure}") from None


def joback_fragments(smiles: str) -> JobackFragments:
    found = _joback(smiles)
    return JobackFragments(dict(found.counts), str(found.status), bool(found.success))


def joback_estimates(smiles: str, tb: float | None = None) -> dict[str, Any]:
    """thermo's Joback values for *smiles* (SI: K, Pa, m3/mol, J/mol; ``Cpig_coeffs`` for Cp in
    J/(mol K) = a + b T + c T^2 + d T^3), a measured *tb* K used for Tc where given. A value
    whose groups lack a contribution is None."""
    found = _joback(smiles, tb)
    if not found.counts:
        raise EstimationError(f"no Joback group matched {smiles!r}")
    return found.estimate(callables=False)


def lastovka_solid(temperature: float, mol: Molecule) -> float:
    """The solid's heat capacity, J/(mol K), at *temperature* K (Lastovka et al. 2008)."""
    try:
        from chemicals.elements import similarity_variable
        from chemicals.heat_capacity import Lastovka_solid
    except ImportError as failure:
        raise EstimationError("chemicals is not installed (extra props)") from failure
    alpha = similarity_variable(mol.elements, mol.molar_mass)
    return Lastovka_solid(temperature, alpha, mol.molar_mass)


def version() -> dict[str, str]:
    from importlib.metadata import version as installed_version

    return {name: installed_version(name) for name in ("thermo", "chemicals", "rdkit")}
