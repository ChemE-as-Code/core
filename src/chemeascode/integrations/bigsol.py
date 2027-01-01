"""Measured binary solubilities from the pinned BigSolDB release."""

import csv
import hashlib
import io
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from tempfile import NamedTemporaryFile

from chemeascode.foundation.userdata import user_cache_dir
from chemeascode.integrations.http import HttpClient

FILE = "BigSolDBv2.0.csv"
URL = f"https://zenodo.org/records/15094979/files/{FILE}"
SHA256 = "879f55f39db977e295c705e304d011d89d6e10da1daaa3f069181108c1de38b0"
CREDIT = (
    "Krasnov et al., BigSolDB 2.0 https://doi.org/10.5281/zenodo.15094979 "
    "(CC BY 4.0 https://creativecommons.org/licenses/by/4.0/), "
    "converted to kg/kg_solvent when possible"
)


def dataset(client: HttpClient) -> str:
    path = user_cache_dir() / FILE
    cached = path.exists()
    data = path.read_bytes() if cached else client.get(URL, timeout_s=90).text.encode()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError(f"checksum mismatch for {path}, remove any corrupt cache and check {URL}")
    if not cached:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            tmp.write(data)
        Path(tmp.name).replace(path)
    return data.decode()


@dataclass(frozen=True)
class Point:
    name: str
    cas: str
    smiles: str
    temperature_K: float
    mole_fraction: float
    mol_L: float | None
    kg_kg_solvent: float | None
    source: str
    solid_form_label: str | None = None


def lookup(data: str, solute: str, solvent: str | None = None) -> dict[str, list[Point]]:
    try:
        from rdkit import Chem
        from rdkit.Chem.Descriptors import MolWt
    except ImportError as exc:
        raise ValueError("install cheme-as-code[chemistry] for molecular weights") from exc

    @cache
    def molecule(smiles):
        mol = Chem.MolFromSmiles(smiles)
        if mol is None:
            raise ValueError(f"check invalid SMILES {smiles}")
        return mol

    @cache
    def key(smiles):
        return Chem.MolToInchiKey(molecule(smiles))

    query = solute.strip()
    is_key = re.fullmatch("[A-Z]{14}-[A-Z]{10}-[A-Z]", query.upper())
    groups: dict[str, list[Point]] = {}
    identities = set()
    for row in csv.DictReader(io.StringIO(data)):
        smiles = row["SMILES_Solute"]
        name, cas = row["Compound_Name"], row["CAS"]
        if not query or not (
            query in (smiles, cas)
            or query.casefold() == name.casefold()
            or (is_key and key(smiles) == query.upper())
        ):
            continue
        identities.add(smiles)
        medium = row["Solvent"]
        if solvent is not None and medium.casefold() != solvent.strip().casefold():
            continue
        x = float(row["Solubility(mole_fraction)"])
        if not 0 < x < 1:
            raise ValueError(f"check mole fraction for {name} in {medium} in {row['Source']}")
        ratio = None
        if row["SMILES_Solvent"] != "-":
            ratio = x / (1 - x) * MolWt(molecule(smiles)) / MolWt(molecule(row["SMILES_Solvent"]))
        groups.setdefault(medium, []).append(
            Point(
                name,
                cas,
                smiles,
                float(row["Temperature_K"]),
                x,
                float(row["Solubility(mol/L)"]) if row["Solubility(mol/L)"] else None,
                ratio,
                row["Source"],
                row.get("solid_form_label") or None,
            )
        )
    if not identities:
        raise ValueError(
            f"unknown solute {solute}, check the release name, CAS, SMILES or InChIKey"
        )
    if len(identities) > 1:
        raise ValueError("ambiguous solute, specify the exact release SMILES")
    if not groups:
        raise ValueError(
            f"unknown solvent {solvent} for {solute}, omit --solvent to list measurements"
        )
    for points in groups.values():
        points.sort(key=lambda p: p.temperature_K)
    return dict(sorted(groups.items()))
