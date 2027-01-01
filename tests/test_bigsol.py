"""Synthetic fixture with assumed values, no release measurements."""

import hashlib
import json

import pytest
import yaml
from typer.testing import CliRunner

from chemeascode.domains.process.schema import Solubility
from chemeascode.integrations import bigsol
from chemeascode.integrations.http import HttpClient, Response
from chemeascode.interfaces.cli.chemistry import chemistry_app

DATA = """SMILES_Solute,Temperature_K,Solvent,SMILES_Solvent,\
Solubility(mole_fraction),Solubility(mol/L),Compound_Name,CAS,Source
CCO,310,water,O,0.2,,Ethanol,64-17-5,ref1
CCO,300,water,O,0.1,1,Ethanol,64-17-5,ref1
CCO,300,methanol,CO,0.3,2,Ethanol,64-17-5,ref2
CCO,310,methanol,CO,0.4,3,Ethanol,64-17-5,ref2
CCO,320,methanol,CO,0.5,4,Ethanol,64-17-5,ref2
"""


@pytest.mark.parametrize("query", ["ethanol", "64-17-5", "CCO", "LFQSCWFLJHTTHZ-UHFFFAOYSA-N"])
def test_lookup(query):
    a, b = bigsol.lookup(DATA, query, "Water")["water"]
    assert a.kg_kg_solvent == pytest.approx(46.069 / 18.015 / 9)
    assert a.mol_L == 1 and b.mol_L is None


def test_missing():
    with pytest.raises(ValueError, match="unknown solute"):
        bigsol.lookup(DATA, "unknown")
    with pytest.raises(ValueError, match="unknown solvent"):
        bigsol.lookup(DATA, "ethanol", "unknown")


def test_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    client = HttpClient(transport=lambda r: Response(200, DATA, r.url))
    with pytest.raises(ValueError, match="checksum"):
        bigsol.dataset(client)
    monkeypatch.setattr(bigsol, "SHA256", hashlib.sha256(DATA.encode()).hexdigest())
    assert bigsol.dataset(client) == DATA
    client.transport = lambda r: pytest.fail("unexpected download")
    assert bigsol.dataset(client) == DATA


def test_command(monkeypatch):
    monkeypatch.setattr(bigsol, "dataset", lambda client: DATA)

    def run(*args):
        result = CliRunner().invoke(chemistry_app, ["solubility", "ethanol", *args])
        assert result.exit_code == 0, result.output
        return result.stdout

    assert json.loads(run("--json"))["solvents"]["water"]["range_K"] == [300, 310]
    args = ["--table", "--solvent", "water"]
    pure = Solubility.model_validate(yaml.safe_load(run(*args))["solubility"])
    assert len(pure.points) == 2
    mixture = Solubility.model_validate(
        json.loads(run(*args, "--antisolvent", "methanol", "--json"))["solubility"]
    )
    assert mixture.table.temperatures == [300, 310]
    assert "ref1" in mixture.source and "ref2" in mixture.source
