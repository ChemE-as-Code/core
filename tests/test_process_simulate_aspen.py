"""cheme process simulate with the Aspen Plus backend (``simulator: aspen``, ADR 0080).

Offline: the translation of examples/process-hda-aspen (the model carries ``simulator: aspen``
and the compounds' molar masses the worker writes the feeds from), the refusals of an unknown
property method, the worker command from ``CHEME_ASPEN_PYTHON``/``CHEME_ASPEN_COMMAND``, the
worker's pure helpers (the molar-flow conversion, the expansions into Aspen blocks), and a fill
from a synthetic worker response consistent with the example's declared conversion. With
``CHEME_ASPEN_TESTS=1`` and ``CHEME_ASPEN_PYTHON`` (a Windows Python with pywin32 on a machine
with Aspen Plus V14) the example is solved in Aspen Plus for real.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest
import yaml

from chemeascode.domains.process.model import load as load_process
from chemeascode.domains.process.simulation import backends
from chemeascode.domains.process.simulation.run import run
from chemeascode.domains.process.simulation.translate import load, translate
from chemeascode.foundation.workspace import Workspace
from chemeascode.integrations import aspen, aspen_worker

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
SOURCE = "cheme process simulate: Aspen Plus V14.0, PENG-ROB"
aspen_tests = pytest.mark.skipif(
    os.environ.get("CHEME_ASPEN_TESTS") != "1",
    reason="needs Aspen Plus (set CHEME_ASPEN_TESTS=1 and CHEME_ASPEN_PYTHON to a Windows "
    "Python with pywin32 on a machine with Aspen Plus V14)",
)


@pytest.fixture
def hda(tmp_path):
    shutil.copytree(EXAMPLES / "process-hda-aspen", tmp_path / "plant")
    return Workspace(tmp_path / "plant")


def _translate(ws: Workspace, case: str = "design"):
    process, _ = load_process(ws.root)
    sim, doc, found = load(ws.root)
    assert not [f for f in found if f.level == "error"]
    return translate(process, sim, doc, case)


def _edit(ws: Workspace, path: str, edit) -> None:
    file = ws.root / path
    data = yaml.safe_load(file.read_text(encoding="utf-8"))
    edit(data)
    file.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def _errors(found, rule: str) -> list:
    return [f for f in found.findings if f.level == "error" and f.rule == f"cheme.process-{rule}"]


# -- translation ---------------------------------------------------------------------------------


def test_translate_the_hda_example(hda):
    """The example translates now that the backend builds RStoic's stoichiometry: its reactor
    is a conversion reactor carrying the reactions the worker writes."""
    found = _translate(hda)
    assert found.model is not None
    assert not _errors(found, "sim-backend-unsupported")
    reactor = next(u for u in found.model["units"] if u["id"] == "R1")
    assert reactor["type"] == "conversion_reactor"
    assert reactor["spec"]["reactions"]


def test_the_translation_of_a_reaction_free_flowsheet(hda, monkeypatch):
    """Without the reactor the flowsheet translates: the model carries simulator: aspen and
    the molar masses the worker writes the feeds from."""
    monkeypatch.setattr(backends, "ASPEN_REFUSED", ())
    found = _translate(hda)
    assert not [f for f in found.findings if f.level in ("error", "warning")]
    model = found.model
    assert model["simulator"] == "aspen"
    assert model["property_package"] == "PENG-ROB"
    assert all(c.get("mw") for c in model["compounds"])
    assert [(u["id"], u["type"]) for u in model["units"]] == [
        ("M1", "mixer"),
        ("H1", "heater"),
        ("R1", "conversion_reactor"),
        ("E1", "cooler"),
        ("F1", "flash"),
        ("X1", "splitter"),
    ]
    assert model["recycles"] == [{"stream": "S10", "guess": None}]
    rules = {f.rule: f.message for f in found.findings}
    assert "not benchmarked" in rules["cheme.process-sim-method-unbenchmarked"]
    assert "(Aspen Plus convergence)" in rules["cheme.process-sim-recycle"]


def test_the_simulator_is_part_of_the_fingerprint(hda):
    """Switching backend makes the filled values stale; a DWSIM model has no simulator key, so
    every DWSIM fingerprint stays what it was."""
    before = _translate(hda).fingerprint

    def dwsim(d):
        d["simulator"] = "dwsim"
        d["property_package"] = "Peng-Robinson (PR)"

    _edit(hda, "process/simulation.yaml", dwsim)
    found = _translate(hda)
    assert "simulator" not in found.model
    assert found.fingerprint != before


def test_an_unknown_package_is_refused(hda):
    _edit(hda, "process/simulation.yaml", lambda d: d.update(property_package="PR-MHV2"))
    found = _translate(hda)
    assert found.model is None
    (error,) = _errors(found, "sim-property-package")
    assert "not one the Aspen backend runs" in error.message
    assert "PENG-ROB" in error.hint


def test_the_gibbs_block_is_a_native_rgibbs():
    """RGIBBS takes every component as a species (PROD_SPEC=SYSTEM), so the backend builds it
    with no stoichiometry and no species table (probe, 2026-11-16)."""
    assert aspen_worker.BLOCKS["gibbs_reactor"] == "RGIBBS"
    aspen = _FakeAspen()
    reactor = {"id": "G1", "type": "gibbs_reactor", "outlets": ["P1"],
               "spec": {"mode": "outlet_temperature", "outlet_temperature_K": 700.0}}
    messages = []
    aspen_worker._reactions(aspen, reactor, {"CO": "CO", "H2": "H2"}, messages)
    assert messages == []
    assert aspen.written == {}


def test_a_gibbs_reactor_with_reactions_writes_the_restrict_eq_page():
    """RGIBBS with reactions declared gets the Restrict-Eq page: ``RESTR_EQUIL=YES`` and
    ``RESTR_TYPE=INDIVIDUAL`` written AFTER the tables (writing NREAC while the checkbox is
    on resets it to NO — probe 2026-11-18), and no ``OPT_CHEMEQ`` write (PHASE-CHEM only;
    'RESTRICT' is refused). The approach defaults to zero when the reaction gives none.
    The page only sets the equilibrium approach — it does not limit the species set; a case
    that needs that is an equilibrium_reactor, not a Gibbs reactor."""
    aspen = _FakeAspen()
    reactor = {"id": "G1", "type": "gibbs_reactor", "outlets": ["P1"], "spec": {"reactions": [
        {"id": "BIPH", "stoichiometry": {"BZ": -2, "BIPH": 1, "H2": 1}}]}}
    messages = []
    aspen_worker._reactions(
        aspen, reactor, {"BZ": "BENZENE", "BIPH": "BIPHENYL", "H2": "H2"}, messages)
    assert messages == []
    assert aspen.written[r"\Data\Blocks\G1\Input\NREAC"] == 1
    assert aspen.written[r"\Data\Blocks\G1\Input\COEF\1\BENZENE"] == -2.0
    assert aspen.written[r"\Data\Blocks\G1\Input\COEF1\1\H2"] == 1.0
    assert aspen.written[r"\Data\Blocks\G1\Input\DELT\1"] == 0.0
    assert aspen.written[r"\Data\Blocks\G1\Input\RESTR_EQUIL"] == "YES"
    assert aspen.written[r"\Data\Blocks\G1\Input\RESTR_TYPE"] == "INDIVIDUAL"
    assert not any(path.endswith("OPT_CHEMEQ") for path in aspen.written)
    paths = list(aspen.written)
    assert paths.index(r"\Data\Blocks\G1\Input\NREAC") < paths.index(
        r"\Data\Blocks\G1\Input\RESTR_EQUIL")


def test_a_single_outlet_equilibrium_reactor_keeps_requil_and_gains_a_liquid_draw():
    """REQUIL needs both V(OUT) and L(OUT): the single-outlet model gets a companion product
    stream on L(OUT) (probe 2026-11-18, minimal case: the empty draw is accepted and the
    block keeps the declared reaction set — RGIBBS instead minimises over every species and
    hda-1's R101B made +1232 kg/h biphenyl; its Restrict-Eq page cannot limit the set)."""
    model = {"streams": [{"id": "F1", "kind": "material"},
                         {"id": "P1", "kind": "material"}],
             "units": [{"id": "R1", "type": "equilibrium_reactor", "inlets": ["F1"],
                        "outlets": ["P1"], "spec": {}}]}
    units, streams, _ = aspen_worker._expand(model)
    (unit,) = units
    assert unit["type"] == "equilibrium_reactor"
    assert len(unit["outlets"]) == 2
    assert unit["outlets"][0] == "P1"
    ids = {s["id"] for s in streams}
    assert unit["outlets"][1] in ids - {"F1", "P1"}


def test_a_pressure_only_tear_guess_still_gets_a_temperature():
    """Aspen needs two of TEMP, PRES and VFRAC on a specified stream; a tear guess that
    carries only the pressure fails input translation for the WHOLE flowsheet (hda-1's S23,
    probe 2026-11-18). The temperature is a first guess: a cold start is written."""
    aspen = _FakeAspen()
    model = {"recycles": [{"stream": "S23", "guess": {"pressure_Pa": 150000.0}}]}
    messages = []
    aspen_worker._tear_estimates(aspen, model, {"H2": "H2"}, {"H2": 2.016}, messages)
    assert messages == []
    assert aspen.written[r"\Data\Streams\S23\Input\TEMP\MIXED"] == (
        aspen_worker.ISOTHERMAL_GUESS_K)
    assert aspen.written[r"\Data\Streams\S23\Input\PRES\MIXED"] == 150000.0


def test_an_isothermal_requil_takes_tp_not_the_gibbs_temp_spec():
    """REQUIL's SPEC_OPT takes TP/TD/PD only ('TEMP' is refused — probe 2026-11-18), so the
    isothermal correction writes TP for an equilibrium reactor and TEMP for a Gibbs one, and
    checks the write. The silent refusal left hda-1's R101B adiabatic (PD) with duty 0."""
    aspen = _FakeAspen()
    aspen.reads = {
        r"\Data\Streams\S25\Output\RES_TEMP": 936.0,
        r"\Data\Blocks\R1\Input\TEMP": 298.15,
        r"\Data\Blocks\G1\Input\TEMP": 298.15,
    }
    aspen.read = lambda path: aspen.reads.get(path)
    units = [
        {"id": "R1", "type": "equilibrium_reactor", "inlets": ["S25"],
         "outlets": ["S8", "R1L"], "spec": {"mode": "isothermal"}},
        {"id": "G1", "type": "gibbs_reactor", "inlets": ["S25"], "outlets": ["P1"],
         "spec": {"mode": "isothermal"}},
    ]
    notes = []
    assert aspen_worker._isothermal_reactors(aspen, units, notes) == 2
    assert aspen.written[r"\Data\Blocks\R1\Input\TEMP"] == 936.0
    assert aspen.written[r"\Data\Blocks\R1\Input\SPEC_OPT"] == "TP"
    assert aspen.written[r"\Data\Blocks\G1\Input\SPEC_OPT"] == "TEMP"
    assert notes == []


def test_an_exceeded_tear_row_counts_as_not_converged():
    """Aspen's Control Panel calls a convergence block that hit its iteration cap an error
    ($OLVER01 "completed with errors") while every unit block solved — hda-1 needed 565
    Wegstein passes and stopped at WEG_MAXIT 200 (probe 2026-11-18)."""
    assert aspen_worker._exceeded([
        ("$OLVER01", "EXCEEDED MAXIMUM NUMBER OF ITERATIONS"),
        ("$OLVER02", "OK"),
    ]) == ["$OLVER01: EXCEEDED MAXIMUM NUMBER OF ITERATIONS"]
    assert aspen_worker._exceeded([("$OLVER01", "OK")]) == []
    assert aspen_worker.TEAR_MAXIT >= 565


def test_an_explicit_equilibrium_constant_is_refused():
    """Aspen computes Keq from its own Gibbs data; silently replacing the model's ln K with
    that is a wrong answer, so the case is refused with a finding naming the reaction."""
    from types import SimpleNamespace

    model = {"simulator": "aspen", "compounds": [], "streams": [],
             "units": [{"id": "R1", "type": "equilibrium_reactor",
                        "spec": {"reactions": [{"id": "WGS", "ln_k": "ln K = 4 - 2000/T"}]}}]}
    found = backends.model_findings(model, SimpleNamespace(simulator="aspen"), None)
    assert any(f.level == "error" and "ln_k" in f.message and "WGS" in f.message
               for f in found)


def test_the_backend_tables_agree_with_the_worker():
    """backends.py's Aspen tables name what aspen_worker.py builds (a multi-stream exchanger
    becomes one heater per stream; the machines and reactors are refused, not built)."""
    assert set(backends.ASPEN_UNITS) <= set(aspen_worker.BLOCKS) | {"multi_stream_exchanger"}
    assert set(backends.ASPEN_UNITS) | set(backends.ASPEN_REFUSED) == set(
        aspen_worker.BLOCKS
    ) | {"kinetic_pfr", "multi_stream_exchanger"}
    assert not set(backends.ASPEN_UNITS) & set(backends.ASPEN_REFUSED)
    assert set(backends.ASPEN_REFUSED) == {"kinetic_pfr"}
    assert set(backends.ASPEN_PACKAGES) == set(aspen_worker.PACKAGES)
    # the backend table's methods.yml method ids and the worker's Aspen method names both
    # cover the same packages
    assert {p["method"] for p in backends.ASPEN_PACKAGES.values()} == {
        "PR", "RKS", "NRTL", "UNIQUAC", "IDEAL",
    }
    assert set(aspen_worker.PACKAGES.values()) == set(backends.ASPEN_PACKAGES)


# -- the worker's pure helpers -------------------------------------------------------------------


def _tiny_model() -> dict:
    """A two-feed model: a cooler with a condensate outlet, a two-inlet flash, a two-stream
    exchanger and a three-stage compressor, so every expansion is exercised."""
    return {
        "property_package": "PENG-ROB",
        "compounds": [
            {"id": "A", "cas": "1", "name": "A1", "mw": 10.0},
            {"id": "B", "cas": "2", "name": "B1", "mw": 20.0},
        ],
        "streams": [
            {"id": "F1", "kind": "material", "feed": None},
            {"id": "F2", "kind": "material", "feed": None},
            {"id": "F3", "kind": "material", "feed": None},
            {"id": "F4", "kind": "material", "feed": None},
            {"id": "M1", "kind": "energy", "feed": None},
        ],
        "units": [
            {"id": "K1", "type": "compressor", "inlets": ["F1"], "outlets": ["D1", "COND"],
             "energies": {"energy": "M1"}, "spec": {"stages": 3, "outlet_temperature_K": 313.15,
                                                    "outlet_pressure_Pa": 6e5}},
            {"id": "E1", "type": "multi_stream_exchanger", "inlets": ["F2", "F3"],
             "outlets": ["G1", "G2"], "energies": {},
             "spec": {"sides": [
                 {"outlet_temperature_K": 320.0, "pressure_drop_Pa": 20000.0},
                 {"outlet_temperature_K": None, "pressure_drop_Pa": 10000.0},
             ]}},
            {"id": "C1", "type": "cooler", "inlets": ["F4"], "outlets": ["P1", "DRAIN"],
             "energies": {"energy": None}, "spec": {}},
        ],
    }


def test_warnings_do_not_refuse_a_model(hda, monkeypatch):
    """asu-1 carries one interaction pair and the backend can only warn; a warning must not
    null the model (translate.py nulled it for any finding, 2026-11-16). The backend's
    findings are stubbed at that boundary: the real warning needs a kij pair the package
    lists, and no example case carries one."""
    import chemeascode.domains.process.simulation.translate as translate_module
    from chemeascode.foundation.findings import Finding

    warning = Finding("process/simulation.yaml", "warning",
                      "cheme.process-sim-interaction-parameters", "1 pair, not written")
    monkeypatch.setattr(translate_module, "backend_findings",
                        lambda model, sim, doc: [warning])
    translation = _translate(hda)
    assert translation.model is not None
    assert warning in translation.findings


def test_the_worker_writes_molar_flows_from_the_molar_masses():
    """The mole fractions are *molar*: the mean molar mass turns the mass flow into a total
    molar flow, and each compound takes its mole fraction of it (a mass-fraction reading
    skewed every feed toward the light components; probe, 2026-11-16)."""
    flows = aspen_worker._kmol_s(
        {"mass_flow_kg_s": 1.0, "mole_fractions": {"A": 0.75, "B": 0.25}},
        {"A": 10.0, "B": 20.0},
    )
    # mean MW 0.75*10 + 0.25*20 = 12.5 -> 1/12.5 = 0.08 kmol/s: 0.06 of A, 0.02 of B
    assert flows["A"] == pytest.approx(0.06)
    assert flows["B"] == pytest.approx(0.02)
    assert aspen_worker._kmol_s({"mass_flow_kg_s": 1.0, "mole_fractions": {"A": 1.0}}, {}) == {}


def test_the_upstream_pressure_stops_at_a_blocks_outlet_pressure():
    """The inlet chain returns the first known pressure: a boundary feed's or a block's own
    outlet (a letdown valve's, a pump's). Ignoring the valve made a feed heater past it take
    the far side's 42 bar and vaporise its stream at 458 K (probe, 2026-11-16)."""
    units = [
        {"id": "V1", "type": "valve", "inlets": ["S1"], "outlets": ["S2"],
         "spec": {"outlet_pressure_Pa": 15.2e5}},
        {"id": "H1", "type": "heater", "inlets": ["S2"], "outlets": ["S3"], "spec": {}},
    ]
    model = {
        "units": units,
        "streams": [
            {"id": "S1", "feed": {"pressure_Pa": 42e5}},
            {"id": "S2"},
            {"id": "S3"},
        ],
    }
    assert aspen_worker._upstream_pressure(units[1], model) == pytest.approx(15.2e5)


def test_a_feed_below_the_highest_stage_pressure_is_raised():
    """A feed under its stage's pressure leaves the RadFrac unsolved (BLKMSG ``FEED PRESSURE
    IS LOWER THAN STAGE PRESSURE``) while the results are still computed; the worker raises it
    to the column's highest stage pressure and reports the change (live install, 2026-11-15)."""

    class Stub:
        def __init__(self, values):
            self.values = values
            self.written = {}

        def read(self, path):
            return self.values.get(path)

        def write(self, path, value):
            self.written[path] = value
            return True, ""

    block = {"id": "D1", "type": "distillation_column", "inlets": ["FA"], "spec": {}}
    values = {
        r"\Data\Blocks\D1\Input\PRES1": 1.2,
        r"\Data\Blocks\D1\Input\PRES2": 1.3,
        r"\Data\Streams\FA\Input\PRES\MIXED": 1.2,
    }
    stub = Stub(dict(values))
    notes: list[str] = []
    aspen_worker._raise_feed_pressures(stub, block, notes)
    assert stub.written[r"\Data\Streams\FA\Input\PRES\MIXED"] == pytest.approx(1.301)
    assert notes == [
        "D1: feed FA at 1.200 bar is below the column's highest stage pressure 1.300 bar; "
        "raised to 1.301 bar"
    ]

    stub = Stub({**values, r"\Data\Streams\FA\Input\PRES\MIXED": 1.3})
    notes = []
    aspen_worker._raise_feed_pressures(stub, block, notes)
    assert stub.written == {} and notes == []


def test_the_column_specs_take_the_two_radfrac_slots():
    """RadFrac runs on two specifications: slot 1 (D:F | BASIS_D | BASIS_B, one at a time —
    the live install refuses a write while another holds it) and slot 2 (BASIS_RR). A cheme
    product spec maps onto them; a kind with no input field is reported, not dropped."""

    class Stub:
        def __init__(self):
            self.written = {}

        def write(self, path, value):
            self.written[path] = value
            return True, ""

    column = {
        "id": "D1", "type": "distillation_column", "inlets": ["FA"],
        "spec": {
            "condenser_spec": {"type": "Stream_Ratio", "value": 2.5, "unit": "",
                               "component": None},
            "reboiler_spec": {"type": "Product_Molar_Flow_Rate", "value": 78.0,
                              "unit": "kmol/h", "component": None},
        },
    }
    stub, messages = Stub(), []
    aspen_worker._column_specs(stub, column, messages, [])
    assert messages == []
    # the tree's molar flow is kmol/sec under SI: the spec's 78 kmol/h is converted
    assert stub.written[r"\Data\Blocks\D1\Input\BASIS_B"] == pytest.approx(78.0 / 3600.0)
    assert stub.written[r"\Data\Blocks\D1\Input\BASIS_RR"] == 2.5
    # the other split slots are cleared first, or the write is refused
    assert stub.written[r"\Data\Blocks\D1\Input\D:F"] == ""
    assert stub.written[r"\Data\Blocks\D1\Input\BASIS_D"] == ""

    unmapped = {
        "id": "D1", "type": "distillation_column", "inlets": ["FA"],
        "spec": {"condenser_spec": {"type": "Heat_Duty", "value": 1000.0, "unit": "kW",
                                    "component": None},
                 "reboiler_spec": {"type": "Stream_Ratio", "value": 2.0, "unit": "",
                                   "component": None}},
    }
    stub, messages = Stub(), []
    aspen_worker._column_specs(stub, unmapped, messages, [])
    assert any("Heat_Duty" in m for m in messages)
    assert any("no condenser specification" in m for m in messages)
    assert r"\Data\Blocks\D1\Input\BASIS_RR" not in stub.written


def test_an_unresolved_component_is_reported():
    """A name the Aspen databank does not know is accepted into the table with a blank ANAME,
    and the engine then refuses the whole flowsheet; the worker reports it (live install,
    2026-11-16: "C7H8-1" does not resolve where "C7H8" does)."""

    class Cell:
        def __init__(self, name, value):
            self.Name = name
            self.Value = value

    class Elements:
        def __init__(self, cells=()):
            self.cells = list(cells)

        def __iter__(self):
            return iter(self.cells)

        def InsertRow(self, *args):
            return None

        def SetLabel(self, *args, **kwargs):
            return None

    class Node:
        def __init__(self, cells=()):
            self.Elements = Elements(cells)

    class Stub:
        def elements(self, path):
            return []

        def find(self, path):
            if path.endswith("ANAME"):
                return Node([Cell("C7H8", "C7H8"), Cell("C6H6-1", None)])
            return Node()

    messages = []
    aspen_worker._add_components(Stub(), {"TOL": "C7H8", "BZ": "C6H6-1"}, messages)
    assert len(messages) == 1
    assert "C6H6-1" in messages[0]
    assert "C7H8" not in messages[0].split("C6H6-1")[0]


def test_a_conversion_reaction_splits_into_its_two_tables(monkeypatch):
    """The reactants go to ``COEF`` and the products to ``COEF1`` (a component on both sides is
    refused by Aspen), and the conversion and key component are written beside them."""

    class Elements:
        def __iter__(self):
            return iter(())

        def InsertRow(self, *args):
            return None

        def SetLabel(self, *args, **kwargs):
            return None

    class Node:
        pass

    Node.Elements = Elements()

    class Stub:
        def __init__(self):
            self.written = {}

        def find(self, path):
            return Node() if path.endswith("CONV") else None

        def write(self, path, value):
            self.written[path] = value
            return True, ""

        def write_new(self, path, value):
            self.written[path] = value
            return True, ""

    calls = []
    monkeypatch.setattr(
        aspen_worker, "_stoichiometry_rows",
        lambda aspen, uid, n, factors, names, table, messages: calls.append(
            (table, dict(factors))))

    reactor = {
        "id": "R1", "type": "conversion_reactor", "inlets": ["FIN"], "outlets": ["FOUT"],
        "spec": {"mode": "adiabatic", "reactions": [{
            "id": "RX1", "type": "conversion",
            "stoichiometry": {"M": -1.0, "CO": 1.0, "H2": 2.0}, "conversion": 0.5}]},
    }
    stub, messages = Stub(), []
    aspen_worker._reactions(stub, reactor, {"M": "CH4O", "CO": "CO", "H2": "H2"}, messages)
    assert messages == []
    assert calls == [("COEF", {"M": -1.0}), ("COEF1", {"CO": 1.0, "H2": 2.0})]
    assert stub.written[r"\Data\Blocks\R1\Input\CONV\1"] == 0.5
    assert stub.written[r"\Data\Blocks\R1\Input\KEY_CID\1"] == "CH4O"


def test_a_route_package_name_maps_to_the_aspen_method():
    """simulation.yaml names a property package by the route's name ("Peng-Robinson (PR)");
    the Aspen backend runs it under Aspen's (PENG-ROB). The match is by methods.yml id, and
    the SRK entry's id is "RKS", not "SRK" (live install and methods.yml, 2026-11-16)."""
    assert backends.aspen_package_for("Peng-Robinson (PR)") == "PENG-ROB"
    assert backends.aspen_package_for("Soave-Redlich-Kwong (SRK)") == "RK-SOAVE"
    assert backends.aspen_package_for("NRTL") == "NRTL"
    assert backends.aspen_package_for("UNIQUAC") == "UNIQUAC"
    assert backends.aspen_package_for("PENG-ROB") == "PENG-ROB"  # already an Aspen name
    assert backends.aspen_package_for("CoolProp") is None


def test_a_pump_writes_its_own_form_fields():
    """An Aspen PUMP has PUMP_TYPE and EFF, not the turbomachines' TYPE/SEFF (the install's
    own P-1 carries these; probe, 2026-11-16)."""

    class Stub:
        def __init__(self):
            self.written = {}

        def try_tags(self, block, tags, value):
            self.written[rf"\Data\Blocks\{block}\Input\{tags[0]}"] = value
            return tags[0], ""

        def write(self, path, value):
            self.written[path] = value
            return True, ""

    pump = {"id": "P1", "type": "pump", "inlets": ["F1"], "outlets": ["P2"],
            "spec": {"outlet_pressure_Pa": 4.2e6, "efficiency": 0.65}}
    stub, messages = Stub(), []
    aspen_worker._specify(stub, pump, messages, {"streams": [], "units": []})
    assert messages == []
    assert stub.written[r"\Data\Blocks\P1\Input\OPT_SPEC"] == "PRES"
    assert stub.written[r"\Data\Blocks\P1\Input\PRES"] == pytest.approx(4.2e6)
    assert stub.written[r"\Data\Blocks\P1\Input\PUMP_TYPE"] == "PUMP"
    assert stub.written[r"\Data\Blocks\P1\Input\EFF"] == pytest.approx(0.65)
    assert r"\Data\Blocks\P1\Input\TYPE" not in stub.written
    assert r"\Data\Blocks\P1\Input\SEFF" not in stub.written


def test_the_shortcut_column_uses_dstwu_field_names():
    """DSTWU's own tags (PTOP/PBOT, LIGHTKEY/HEAVYKEY with the Aspen component names, RR with
    OPT_NTRR naming which of RR/NSTAGE is the input), not RadFrac's (live install, 2026-11-16)."""

    class Stub:
        def __init__(self):
            self.written = {}

        def try_tags(self, block, tags, value):
            self.written[rf"\Data\Blocks\{block}\Input\{tags[0]}"] = value
            return tags[0], ""

        def write(self, path, value):
            self.written[path] = value
            return True, ""

    model = {"compounds": [{"id": "M", "name": "CH4O"}, {"id": "W", "name": "H2O"}],
             "streams": [], "units": []}
    column = {
        "id": "SC1", "type": "shortcut_column", "inlets": ["FIN"], "outlets": ["FD", "FB"],
        "spec": {"condenser_pressure_Pa": 1e5, "reboiler_pressure_Pa": 1.2e5,
                 "light_key": "M", "heavy_key": "W", "light_key_in_bottoms": 0.01,
                 "heavy_key_in_distillate": 0.01, "reflux_ratio": 2.0,
                 "condenser": "total"},
    }
    stub, messages = Stub(), []
    aspen_worker._specify(stub, column, messages, model)
    assert messages == []
    assert stub.written[r"\Data\Blocks\SC1\Input\PTOP"] == pytest.approx(1e5)
    assert stub.written[r"\Data\Blocks\SC1\Input\PBOT"] == pytest.approx(1.2e5)
    assert stub.written[r"\Data\Blocks\SC1\Input\LIGHTKEY"] == "CH4O"
    assert stub.written[r"\Data\Blocks\SC1\Input\HEAVYKEY"] == "H2O"
    assert stub.written[r"\Data\Blocks\SC1\Input\RECOVL"] == pytest.approx(0.99)
    assert stub.written[r"\Data\Blocks\SC1\Input\RECOVH"] == pytest.approx(0.01)
    assert stub.written[r"\Data\Blocks\SC1\Input\RR"] == pytest.approx(2.0)
    assert stub.written[r"\Data\Blocks\SC1\Input\OPT_NTRR"] == "RR"
    # a fresh DSTWU is a reboiled stripper (COND="NO") and fails to compute K-values
    assert stub.written[r"\Data\Blocks\SC1\Input\COND"] == "YES"


class _FakeElement:
    def __init__(self, name):
        self.Name = name


class _FakeElements(list):
    def InsertRow(self, position, index):
        self.insert(index, _FakeElement(f"#{len(self)}"))

    def SetLabel(self, position, index, flag, label):
        self[index] = _FakeElement(label)


class _FakeNode:
    def __init__(self):
        self.Elements = _FakeElements()


class _FakeAspen:
    """A tree of named tables: find() makes an empty table on first use, write() records."""

    def __init__(self):
        self.nodes = {}
        self.written = {}

    def find(self, path):
        return self.nodes.setdefault(path, _FakeNode())

    def write(self, path, value):
        self.written[path] = value
        return True, ""


def test_the_equilibrium_reactions_are_written_as_requil_cells():
    """REQUIL takes block-local COEF/COEF1 (a row per reaction, a leaf per component) and a
    DELT row per reaction for the approach (probe, 2026-11-16)."""
    aspen = _FakeAspen()
    reactor = {"id": "R1", "type": "equilibrium_reactor", "spec": {"reactions": [
        {"id": "MEOH_CO", "approach_K": 10.0,
         "stoichiometry": {"CO": -1, "H2": -2, "CH3OH": 1}},
        {"id": "WGS", "approach_K": 10.0,
         "stoichiometry": {"CO": -1, "H2O": -1, "CO2": 1, "H2": 1}},
    ]}}
    messages = []
    aspen_worker._reactions(aspen, reactor, {"CO": "CO", "H2": "H2", "CH3OH": "CH3OH",
                                              "H2O": "H2O", "CO2": "CO2"}, messages)
    assert messages == []
    assert aspen.written[r"\Data\Blocks\R1\Input\NREAC"] == 2
    assert aspen.written[r"\Data\Blocks\R1\Input\COEF\1\CO"] == -1.0
    assert aspen.written[r"\Data\Blocks\R1\Input\COEF1\1\CH3OH"] == 1.0
    assert aspen.written[r"\Data\Blocks\R1\Input\COEF1\2\CO2"] == 1.0
    assert aspen.written[r"\Data\Blocks\R1\Input\DELT\1"] == 10.0
    assert aspen.written[r"\Data\Blocks\R1\Input\DELT\2"] == 10.0


def test_a_two_outlet_equilibrium_reactor_gets_two_phases():
    """A REQUIL with a vapour and a liquid product needs NPHASE=2, or the liquid outlet stays
    empty and the flowsheet downstream starves (methanol-1, live 2026-11-16)."""
    aspen = _FakeAspen()
    reactor = {"id": "R1", "type": "equilibrium_reactor", "outlets": ["V", "L"],
               "spec": {"reactions": [
                   {"id": "SYN", "stoichiometry": {"CO": -1, "H2": -2, "CH3OH": 1}}]}}
    aspen_worker._reactions(aspen, reactor, {"CO": "CO", "H2": "H2", "CH3OH": "CH3OH"}, [])
    assert aspen.written[r"\Data\Blocks\R1\Input\NPHASE"] == 2


def test_the_shortcut_purity_correction_follows_the_products():
    """DWSIM's key specs are mole fractions in the products (dwsim_worker.py:1325-1326:
    ``m_lightkeymolarfrac``/``m_heavykeymolarfrac``); DSTWU takes recoveries, so the worker
    corrects them from the solved products (probe, 2026-11-16)."""

    class Stub:
        def __init__(self, reads):
            self.reads, self.written = reads, {}

        def read(self, path):
            return self.reads.get(path)

        def write(self, path, value):
            self.written[path] = value
            return True, ""

    # D: 9.9 kmol/s LK + 0.5 HK; B: 0.1 LK + 9.5 HK (totals 10 each)
    stub = Stub({
        r"\Data\Streams\D\Output\MOLEFLOW\MIXED\C3H8": 9.9,
        r"\Data\Streams\B\Output\MOLEFLOW\MIXED\C3H8": 0.1,
        r"\Data\Streams\D\Output\MOLEFLOW\MIXED\C6H6": 0.5,
        r"\Data\Streams\B\Output\MOLEFLOW\MIXED\C6H6": 9.5,
        r"\Data\Streams\D\Output\RES_MOLEFLOW": 10.0,
        r"\Data\Streams\B\Output\RES_MOLEFLOW": 10.0,
    })
    column = {"id": "C201", "type": "shortcut_column", "outlets": ["D", "B"],
              "spec": {"light_key": "C3H8", "heavy_key": "C6H6",
                       "light_key_in_bottoms": 0.001, "heavy_key_in_distillate": 0.02}}
    messages, notes = [], []
    changed = aspen_worker._shortcut_corrections(
        stub, {"units": [column]}, [column],
        {"C3H8": "C3H8", "C6H6": "C6H6"}, messages, notes)
    # the products must reach 0.001 LK in the bottoms and 0.02 HK in the distillate
    assert stub.written[r"\Data\Blocks\C201\Input\RECOVL"] == pytest.approx(
        1.0 - 0.001 * 10.0 / 10.0)
    assert stub.written[r"\Data\Blocks\C201\Input\RECOVH"] == pytest.approx(0.02)
    assert changed == 1 and messages == []


def test_the_shortcut_purity_correction_skips_a_column_without_a_distillate():
    class Stub:
        def __init__(self):
            self.written = {}

        def read(self, path):
            return None

        def write(self, path, value):
            self.written[path] = value
            return True, ""

    column = {"id": "C1", "type": "shortcut_column", "outlets": ["B"],
              "spec": {"condenser": "none", "light_key": "A", "heavy_key": "B",
                       "light_key_in_bottoms": 0.001, "heavy_key_in_distillate": 0.02}}
    messages, notes = [], []
    assert aspen_worker._shortcut_corrections(
        Stub(), {"units": [column]}, [column], {"A": "A", "B": "B"}, messages, notes) == 0
    assert messages == [] and notes == []


def test_the_stream_enthalpy_is_the_phase_enthalpy_weighted_by_the_vapour_fraction():
    """`HMX`/`HMX_MASS` are flags (they read 1); the value is `vf·VAP_ENTH + (1-vf)·LIQ_ENTH`
    in J/kmol, and the mean molar mass from the stream's own mass and molar flows turns it
    into kJ/kg (probe, 2026-11-16)."""

    class Stub:
        def __init__(self, values):
            self.values = values

        def read(self, path):
            return self.values.get(path)

        def find(self, path):
            return None

    base = r"\Data\Streams\S1\Output"
    stub = Stub({
        base + r"\RES_TEMP": 380.0,
        base + r"\RES_PRES": 100000.0,
        base + r"\RES_MASSFLOW": 0.18015,
        base + r"\RES_MOLEFLOW": 0.01,
        base + r"\RES_VFRAC": 0.5,
        base + r"\VAP_ENTH": -238431936.0,
        base + r"\LIQ_ENTH": -287590640.0,
    })
    model = {"streams": [{"id": "S1", "kind": "material"}],
             "compounds": [{"id": "W", "mw": 18.015}], "units": []}
    streams, _ = aspen_worker._read_streams(
        stub, model, {"W": "H2O"}, {"trains": {}, "groups": {}})
    expected = (0.5 * -238431936.0 + 0.5 * -287590640.0) / 18.015 / 1000.0
    assert streams["S1"]["mass_enthalpy_kJ_kg"] == pytest.approx(expected)


def test_a_reacting_unit_on_aspen_closes_on_the_stream_enthalpy():
    """Aspen's stream enthalpy includes formation, so the closure needs no formation term:
    the reactor is evaluated directly (probe: water VAP_ENTH = DHFORM + sensible)."""
    from chemeascode.domains.process.simulation import energy

    model = {"units": [{"id": "R1", "type": "conversion_reactor",
                        "inlets": ["S1"], "outlets": ["S2"]}]}
    out = {"streams": {"S1": {"mass_flow_kg_s": 1.0, "mass_enthalpy_kJ_kg": 100.0},
                       "S2": {"mass_flow_kg_s": 1.0, "mass_enthalpy_kJ_kg": 100.0}}}
    formation = {"reference_verified": True, "formation_enthalpy_included": True,
                 "property_package": "PENG-ROB", "components": {}}
    closure, _ = energy._closure(model, out, {"R1": {"duty_kW": 0.0}},
                                 lambda uid: None, formation)
    row = next(r for r in closure["units"] if r["id"] == "R1")
    assert row["basis"] == "simulator"
    assert row["status"] == "ok"


def test_the_aspen_reference_says_formation_is_included():
    from chemeascode.domains.process.simulation import energy

    assert energy.REFERENCES[energy.ASPEN]["formation_enthalpy_included"] is True
    assert "formation" in energy.FORMATION_REFERENCES[energy.ASPEN]["reference"]


def test_an_adiabatic_flash_gets_the_pd_spec():
    """A flash with no temperature is adiabatic; FLASH2 takes it as SPEC_OPT='PD' with a zero
    duty (a pressure alone is an incomplete input: methanol-1's V101, live 2026-11-16)."""

    class Stub:
        def __init__(self):
            self.written = {}

        def try_tags(self, block, tags, value):
            self.written[rf"\Data\Blocks\{block}\Input\{tags[0]}"] = value
            return tags[0], ""

        def write(self, path, value):
            self.written[path] = value
            return True, ""

    model = {"streams": [{"id": "F1", "feed": {"pressure_Pa": 2.5e6}}], "units": []}
    flash = {"id": "V1", "type": "flash", "inlets": ["F1"], "outlets": ["S1", "S2"],
             "spec": {}}
    stub, messages = Stub(), []
    aspen_worker._specify(stub, flash, messages, model)
    assert messages == []
    assert stub.written[r"\Data\Blocks\V1\Input\SPEC_OPT"] == "PD"
    assert stub.written[r"\Data\Blocks\V1\Input\DUTY"] == 0.0
    assert stub.written[r"\Data\Blocks\V1\Input\PRES"] == pytest.approx(2.5e6)


def test_the_exchanger_and_the_separator_write_their_own_fields():
    """HEATX takes SPEC + VALUE (under SI the VALUE is K for a temperature — 140 degC is
    refused, 413.15 solves; the duty stays kcal/hr), and SEP's table is
    ``FRACS\\<stream>\\MIXED\\<component>`` (live install, 2026-11-15)."""

    class Stub:
        def __init__(self):
            self.written = {}

        def try_tags(self, block, tags, value):
            self.written[rf"\Data\Blocks\{block}\Input\{tags[0]}"] = value
            return tags[0], ""

        def write(self, path, value):
            self.written[path] = value
            return True, ""

    model = {"compounds": [{"id": "M", "name": "CH4O"}, {"id": "W", "name": "H2O"}],
             "streams": [], "units": []}
    exchanger = {
        "id": "X1", "type": "heat_exchanger", "inlets": ["HIN", "CIN"],
        "outlets": ["HOUT", "COUT"],
        "spec": {"hot_outlet_temperature_K": 330.0, "cold_outlet_temperature_K": None,
                 "duty_kW": None, "hot_pressure_drop_Pa": 0.0,
                 "cold_pressure_drop_Pa": 0.0},
    }
    stub, messages = Stub(), []
    aspen_worker._specify(stub, exchanger, messages, model)
    assert messages == []
    assert stub.written[r"\Data\Blocks\X1\Input\SPEC"] == "T-HOT"
    assert stub.written[r"\Data\Blocks\X1\Input\VALUE"] == pytest.approx(330.0)

    by_duty = {**exchanger,
               "spec": {"hot_outlet_temperature_K": None, "cold_outlet_temperature_K": None,
                        "duty_kW": 10.0, "hot_pressure_drop_Pa": 0.0,
                        "cold_pressure_drop_Pa": 0.0}}
    stub = Stub()
    aspen_worker._specify(stub, by_duty, [], model)
    assert stub.written[r"\Data\Blocks\X1\Input\SPEC"] == "DUTY"
    assert stub.written[r"\Data\Blocks\X1\Input\VALUE"] == pytest.approx(8604.2065)

    separator = {
        "id": "S1", "type": "component_separator", "inlets": ["FIN"],
        "outlets": ["SOUT1", "SOUT2"], "spec": {"recoveries": {"M": 0.9, "W": 0.1}},
    }
    stub, messages = Stub(), []
    aspen_worker._specify(stub, separator, messages, model)
    assert messages == []
    assert stub.written[r"\Data\Blocks\S1\Input\FRACS\SOUT1\MIXED\CH4O"] == 0.9
    assert stub.written[r"\Data\Blocks\S1\Input\FRACS\SOUT1\MIXED\H2O"] == 0.1


def test_the_internal_ids_carry_no_hyphen():
    """Aspen refuses a hyphen in a block or stream name ("Unable create object"; asu-1's
    K4101-c0-OUT, 2026-11-16): every internal id is letters and digits only."""
    units, streams, _ = aspen_worker._expand(_tiny_model())
    bad = [x["id"] for x in units + streams
           if not (x["id"].isalnum() and x["id"].isupper() and len(x["id"]) <= 8)]
    assert bad == []


def test_the_worker_expands_a_cooler_with_a_condensate_outlet():
    model = {
        "streams": [{"id": "F1", "kind": "material"}, {"id": "P1", "kind": "material"},
                    {"id": "DRAIN", "kind": "material"}],
        "units": [{"id": "C1", "type": "cooler", "inlets": ["F1"], "outlets": ["P1", "DRAIN"],
                   "energies": {}, "spec": {"outlet_temperature_K": 300.0}}],
    }
    units, streams, ctx = aspen_worker._expand(model)
    kinds = [(u["id"], u["type"], u.get("internal", False)) for u in units]
    assert ("C1", "cooler", True) in kinds
    assert ("C1DRAIN", "flash", True) in kinds
    # nothing dangles: the flash's outlets are the cooler's own
    flash = next(u for u in units if u["id"] == "C1DRAIN")
    assert flash["outlets"] == ["P1", "DRAIN"]
    assert [s["id"] for s in streams if s["id"].startswith("C1")] == ["C1FEED"]


def test_the_worker_expands_a_compressor_train():
    model = _tiny_model()
    units, streams, ctx = aspen_worker._expand(model)
    train = ctx["trains"]["K1"]
    assert len(train["stages"]) == 3
    assert len(train["coolers"]) == 3
    assert len(train["drains"]) == 3
    # the condensates leave by one mixer
    drains_mixer = next(u for u in units if u["id"] == "K1DRAINS")
    assert drains_mixer["outlets"] == ["COND"]
    assert len(drains_mixer["inlets"]) == 3
    # the train's last cooler's vapour outlet is the train's main outlet
    last_drain = next(u for u in units if u["id"] == "K1D2")
    assert last_drain["outlets"][0] == "D1"


def test_the_worker_expands_a_multi_stream_exchanger():
    model = _tiny_model()
    units, streams, ctx = aspen_worker._expand(model)
    assert ctx["groups"] == {"E1": ["E1H0", "E1H1"]}
    assert {u["id"]: u["outlets"] for u in units if u["id"].startswith("E1")} == {
        "E1H0": ["G1"],
        "E1H1": ["G2"],
    }
    # every side carries its own specification: a given temperature where cheme gives one, a
    # zero-duty guess on the free side (an empty spec leaves the HEATER input incomplete,
    # status 2105410, and the whole flowsheet is refused - asu-1's E3101/E3102, 2026-11-23)
    specs = {u["id"]: u["spec"] for u in units if u["id"].startswith("E1")}
    assert specs["E1H0"]["outlet_temperature_K"] == 320.0
    assert specs["E1H0"]["pressure_drop_Pa"] == 20000.0
    assert "outlet_temperature_K" not in specs["E1H1"]
    assert specs["E1H1"]["duty_kW"] == 0.0
    assert specs["E1H1"]["pressure_drop_Pa"] == 10000.0


# -- the worker command --------------------------------------------------------------------------


def test_no_aspen_python_is_a_finding(hda, monkeypatch):
    monkeypatch.delenv("CHEME_ASPEN_PYTHON", raising=False)
    monkeypatch.delenv("CHEME_ASPEN_COMMAND", raising=False)
    monkeypatch.setattr(backends, "ASPEN_REFUSED", ())
    process, _ = load_process(hda.root)
    result = run(hda, process, "design", write=True)
    errors = [f for f in result.findings if f.level == "error"]
    assert [f.rule for f in errors] == ["cheme.process-sim-unavailable"]
    assert "CHEME_ASPEN_PYTHON" in errors[0].message and "pywin32" in errors[0].hint
    assert not (hda.root / "process/simulation-run.json").exists()


def test_a_missing_aspen_python_is_unavailable(monkeypatch, tmp_path):
    monkeypatch.delenv("CHEME_ASPEN_COMMAND", raising=False)
    monkeypatch.setenv("CHEME_ASPEN_PYTHON", str(tmp_path / "nowhere" / "python.exe"))
    with pytest.raises(aspen.AspenPlusUnavailable, match="does not exist"):
        aspen.solve({})


def test_the_command_env_names_the_worker(monkeypatch):
    monkeypatch.setenv("CHEME_ASPEN_COMMAND", "ssh aspen-host worker.py")
    command = aspen._command()
    assert command == ["ssh", "aspen-host", "worker.py"]


# -- the fill from a synthetic response ----------------------------------------------------------

# A synthetic worker response for the example, consistent by hand: the toluene converts at the
# declared 0.75, the flash sends every benzene to the liquid, the purge splits the vapour 0.2.
# Once the live install has run the example, this fixture is replaced by the recorded response
# (the DWSIM and IDAES tests' pattern).


def _synthetic_response() -> dict:
    to_mol_s = 1000.0 / 3600.0  # kmol/h -> mol/s
    tol_feed = 100.0 / 92.1405 * to_mol_s
    h2_feed = 0.95 * 3.4 / (0.95 * 2.016 + 0.05 * 16.043) * to_mol_s
    ch4_feed = 0.05 * 3.4 / (0.95 * 2.016 + 0.05 * 16.043) * to_mol_s
    converted = 0.75 * tol_feed
    # the recycle closes: r = 0.8 * (H2_out_vapour)
    h2_recycle = 0.8 * (h2_feed - converted) / (1 - 0.8)
    ch4_recycle = 0.8 * (ch4_feed + converted) / (1 - 0.8)
    state = {
        "TOL": tol_feed,
        "H2": h2_feed + h2_recycle,
        "CH4": ch4_feed + ch4_recycle,
        "BZ": 0.0,
    }
    after = {"TOL": tol_feed - converted, "H2": state["H2"] - converted,
             "CH4": state["CH4"] + converted, "BZ": converted}
    vap = {"TOL": 0.0, "H2": after["H2"], "CH4": after["CH4"], "BZ": 0.0}
    liq = {"TOL": after["TOL"], "H2": 0.0, "CH4": 0.0, "BZ": converted}

    def stream(flows, temperature, pressure):
        total = sum(flows.values()) or 1.0
        return {
            "mass_enthalpy_kJ_kg": None,
            "temperature_K": temperature,
            "pressure_Pa": pressure,
            "mass_flow_kg_s": None,
            "molar_flow_mol_s": total,
            "mole_fractions": {k: v / total for k, v in flows.items()},
            "vapor_fraction": None,
        }

    streams = {
        "S1": stream({"TOL": tol_feed}, 303.15, 3.5e5),
        "S2": stream({"H2": h2_feed, "CH4": ch4_feed}, 303.15, 3.5e5),
        "S3": stream(dict(state), 320.0, 3.5e5),
        "S4": stream(dict(state), 600.0, 3.5e5),
        "S5": stream(dict(after), 900.0, 3.5e5),
        "S6": stream(dict(after), 598.15, 3.5e5),
        "S7": stream(vap, 598.15, 3.5e5),
        "S8": stream(liq, 598.15, 3.5e5),
        "S9": stream({k: 0.2 * v for k, v in vap.items()}, 598.15, 3.5e5),
        "S10": stream({k: 0.8 * v for k, v in vap.items()}, 598.15, 3.5e5),
    }
    return {
        "ok": True,
        "version": "Aspen Plus V14.0 (synthetic)",
        "converged": True,
        "iterations": 1,
        "messages": [],
        "streams": streams,
        "energies": {
            "Q1": {"duty_kW": 100.0},
            "Q2": {"duty_kW": -80.0},
        },
        "units": {
            "M1": {"duty_kW": None},
            "H1": {"duty_kW": 100.0},
            "R1": {"duty_kW": -12.3, "extents_kmol_h": {"HDA": converted / to_mol_s * 3600}},
            "E1": {"duty_kW": -80.0},
            "F1": {"duty_kW": 0.0},
            "X1": {"duty_kW": None},
        },
        "save_error": None,
    }


def test_fill_from_a_synthetic_response(hda, monkeypatch):
    """The result's shape feeds the shared fill path: the simulated streams are written,
    the run record names the simulator, and the fill survives a check with the same inputs.
    The refusal of the example's reactor is lifted here: this test exercises the fill and
    record path of a solved response, not the backend's boundaries (tested above)."""
    monkeypatch.setattr(backends, "ASPEN_REFUSED", ())
    fake = json.dumps(_synthetic_response())
    monkey_aspen = json.loads(fake)

    def solver(model, save=None, details=False):
        return monkey_aspen

    process, _ = load_process(hda.root)
    result = run(hda, process, "design", write=True, solver=solver)
    assert not [f for f in result.findings if f.level == "error"]
    assert not result.refused
    flows = yaml.safe_load((hda.root / "process/flowsheet.yaml").read_text(encoding="utf-8"))
    by_id = {s["id"]: s for s in flows["streams"]}
    assert by_id["S5"]["state"]["design"]["temperature"]["provenance"] == "calculated"
    entry = json.loads((hda.root / "process/simulation-run.json").read_text(encoding="utf-8"))
    last = entry["cases"]["design"]
    assert last["simulator"]["name"] == "aspen"
    assert "Aspen Plus" in last["simulator"]["version"]


def test_a_check_against_the_same_inputs_passes(hda, monkeypatch):
    monkeypatch.setattr(backends, "ASPEN_REFUSED", ())

    def solver(model, save=None, details=False):
        return _synthetic_response()

    process, _ = load_process(hda.root)
    run(hda, process, "design", write=True, solver=solver)
    result = run(hda, process, "design", write=False, solver=solver)
    assert not [f for f in result.findings if f.level in ("error", "warning")]


# -- the live install ----------------------------------------------------------------------------


@aspen_tests
def test_the_live_install_solves_the_example(hda, monkeypatch):
    """On the live install the whole example solves: the heater, the conversion reactor, the
    cooler, the flash, the splitter and the recycle, with the conversion's extent reported."""
    process, _ = load_process(hda.root)
    result = run(hda, process, "design", write=True)
    errors = [f for f in result.findings if f.level == "error"]
    assert not errors, [f"{f.rule}: {f.message}" for f in result.findings]
    record = json.loads(
        (hda.root / "process/simulation-run.json").read_text(encoding="utf-8"))
    case = record["cases"]["design"]
    assert case["converged"] is True
    assert case["messages"] == []
    reactor = next(u for u in case["units"] if u["id"] == "R1")
    assert reactor["results"]["conversions"]["HDA"] == pytest.approx(0.75, abs=1e-6)
    assert reactor["results"]["extents_kmol_h"]["HDA"] > 0
