"""The Open Reaction Database as a source of reaction evidence: the record reader, the mapping
to Observation and ``cheme chemistry ord-search``. The records (``tests/data/ord``) are invented
and in ORD's schema; no network, except the live test behind CHEME_NETWORK_TESTS=1."""

from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

pytest.importorskip("rdkit")

from chemeascode.domains.chemistry import ord_evidence
from chemeascode.domains.chemistry.evidence import SCHEMA, ReactionEvidence, rules
from chemeascode.domains.chemistry.ord_evidence import Species
from chemeascode.integrations import http
from chemeascode.integrations import ord as ord_db
from chemeascode.integrations.http import HttpClient, HttpError, Response
from chemeascode.interfaces.cli import app

DATA = Path(__file__).parent / "data" / "ord"
RECORDS = json.loads((DATA / "records.json").read_text(encoding="utf-8"))
REACTIONS = json.loads((DATA / "reactions.json").read_text(encoding="utf-8"))
ETHANOL, ACETIC_ACID = Species("EtOH", "CCO"), Species("HOAc", "CC(=O)O")
ETHYL_ACETATE = Species("EtOAc", "CCOC(C)=O")
TODAY = dt.date(2027, 1, 1)
ARGS = ["chemistry", "ord-search", "-r", "EtOH=CCO", "-p", "EtOAc=CCOC(C)=O", "--route", "EST"]


class FakeOrd:
    """ORD's web API over the fixture records."""

    def __init__(self, records=RECORDS):
        self.records = {r["reaction_id"]: r for r in records}
        self.queries = []

    def __call__(self, request):
        if request.url.endswith("/api/search"):
            query = json.loads(request.body)["query"]
            self.queries.append(query)
            ids = list(self.records)[: query["limit"]]
            answer = {"kind": "reactions", "reaction_ids": ids, "truncated": False}
        else:
            asked = [part.removeprefix("id=") for part in request.url.split("?")[1].split("&")]
            answer = [self.records[i] for i in asked]
        return Response(200, json.dumps(answer), request.url)


def _offline(request):
    raise HttpError(f"{request.method} {request.url}: no route to host", url=request.url)


def _search(fake=None, **options):
    client = HttpClient(transport=fake or FakeOrd())
    return ord_evidence.ord_search(
        [ETHANOL, ACETIC_ACID], [ETHYL_ACETATE], route="EST", today=TODAY, client=client, **options
    )


@pytest.fixture(scope="module")
def found():
    return _search()


def _observation(found, number, outcome=1):
    return next(o for o in found.observations if o.id == f"ORD-0000000{number}-{outcome}")


def _without_unread(message, value):
    """*value*, a protobuf-JSON message of reactions.json, with the fields the reader reads."""
    read = {}
    for name, kind in ord_db._MESSAGES[message].values():
        if name not in value:
            continue
        base, item = kind.rstrip("[]{}"), value[name]
        if kind.endswith("{}"):
            read[name] = {key: _without_unread(base, v) for key, v in item.items()}
        elif kind.endswith("[]"):
            read[name] = [_without_unread(base, v) for v in item]
        else:
            read[name] = _without_unread(base, item) if base in ord_db._MESSAGES else item
    return read


# -- the record reader --------------------------------------------------------------------------


def test_reader_agrees_with_ords_own_serializer():
    client = HttpClient(transport=FakeOrd())
    read = ord_db.fetch([r["reaction_id"] for r in RECORDS], client=client)
    expected = [_without_unread("Reaction", reaction) for reaction in REACTIONS]
    assert [record.reaction for record in read] == expected


def test_reader_leaves_persons_out_and_refuses_a_broken_record():
    data = ord_db.base64.b64decode(RECORDS[0]["binpb"])
    assert "experimenter" not in ord_db.decode_reaction(data)["provenance"]
    with pytest.raises(ValueError, match="cut short"):
        ord_db.decode_reaction(data[:-3])
    with pytest.raises(ValueError, match="not an ORD reaction"):
        ord_db.decode_reaction(b"\x12\xff")


# -- the query ----------------------------------------------------------------------------------


def test_query_asks_for_every_component_and_one_record_more():
    fake = FakeOrd()
    found = _search(fake, limit=2)
    query = fake.queries[0]
    assert query["limit"] == 3
    clauses = query["where"]["clauses"]
    assert [c["path"] for c in clauses] == ["inputs.components"] * 2 + ["outcomes.products"]
    assert clauses[2]["where"] == {"op": "same_compound", "path": "smiles", "smiles": "CCOC(C)=O"}
    assert found.more and len(found.sources) == 2
    assert not _search(FakeOrd(), limit=4).more


def test_query_needs_a_component_and_a_sane_limit():
    client = HttpClient(transport=_offline)
    with pytest.raises(ValueError, match="at least one"):
        ord_db.search([], [], client=client)
    with pytest.raises(ValueError, match="1 to 100"):
        ord_db.search(["CCO"], [], limit=101, client=client)


def test_an_inchikey_is_resolved_through_pubchem():
    def pubchem(request):
        if "/compound/inchikey/cids/" in request.url:
            return Response(200, '{"IdentifierList": {"CID": [702]}}', request.url)
        row = {"CID": 702, "IsomericSMILES": "C(C)O"}
        return Response(200, json.dumps({"PropertyTable": {"Properties": [row]}}), request.url)

    entries = [("EtOH", "LFQSCWFLJHTTHZ-UHFFFAOYSA-N"), ("HOAc", "CC(O)=O")]
    found = ord_evidence.resolve_species(entries, client=HttpClient(transport=pubchem))
    assert found == [ETHANOL, ACETIC_ACID]


# -- the mapping --------------------------------------------------------------------------------


def test_record_maps_to_an_observation_per_outcome(found):
    obs = _observation(found, 1)
    assert (obs.source, obs.route, obs.kind, obs.scale) == (
        "ORD-00000001",
        "EST",
        "experiment",
        None,
    )
    assert obs.location == "record ord-00000001000000000000000000000000, outcome 1"
    # conversion, selectivity and yield each from its own quantity, on the limiting reactant
    (conversion,), (selectivity,), (yielded,) = obs.conversion, obs.selectivity, obs.yields
    assert (conversion.component, conversion.value.value, conversion.basis) == ("EtOH", 80.5, None)
    assert (selectivity.product, selectivity.value.value) == ("EtOAc", 91.3)
    assert (yielded.product, yielded.value.value, yielded.value.uncertainty) == ("EtOAc", 73.5, 0.5)
    assert selectivity.relative_to == yielded.relative_to == "EtOH"
    assert yielded.type == "analytical" and yielded.measurement == "GC, internal standard"
    assert obs.byproducts == ["diethyl ether"]
    assert _observation(found, 1, 2).conversion[0].value.value == 93.5
    # the searched ids, whatever spelling or protonation the record drew
    c = obs.conditions
    assert {k: (v.value, v.unit) for k, v in c.feed.items()} == {
        "EtOH": (1.5, "mol"),
        "HOAc": (3, "mol"),
    }
    assert c.solvent == "toluene (250 mL)"
    assert c.catalyst == "" and c.catalyst_formulation == "invented acid resin (12.5 g)"
    assert (c.catalyst_loading.value, c.catalyst_loading.uncertainty) == (12.5, 0.1)


def _map(inputs, known):
    """The one observation of a record with *inputs* (name, SMILES, moles), searched by *known*."""
    components = [
        {
            "identifiers": [{"type": "NAME", "value": name}, {"type": "SMILES", "value": smiles}],
            "amount": {"moles": {"value": moles, "units": "MOLE"}},
            "reaction_role": "REACTANT",
        }
        for name, smiles, moles in inputs
    ]
    record = ord_db.OrdRecord("ord-5", "", {"inputs": {"m": {"components": components}}})
    ids = ord_evidence.known_components([Species(*pair) for pair in known])
    return ord_evidence.map_record(record, ids, route="EST", today=TODAY)[1][0]


ACID, ACETATE = ("acetic acid", "CC(=O)O", 1), ("acetate", "CC(=O)[O-]", 2)


@pytest.mark.parametrize(
    ("inputs", "known", "feed"),
    [
        # both forms searched: each keeps its own id, in either order
        ([ACID, ACETATE], [("HA", "CC(=O)O"), ("A", "CC(=O)[O-]")], {"HA": 1, "A": 2}),
        ([ACID, ACETATE], [("A", "CC(=O)[O-]"), ("HA", "CC(=O)O")], {"HA": 1, "A": 2}),
        # one searched, both recorded: only the same structure has the id
        ([ACETATE, ACID], [("HA", "CC(=O)O")], {"acetate": 2, "HA": 1}),
        # the other form's own name is the searched id
        ([ACETATE, ACID], [("acetate", "CC(=O)O")], {"acetate [CC(=O)[O-]]": 2, "acetate": 1}),
        # two other forms recorded, or two searched: no form can claim the id
        (
            [("dihydrogen", "OP(=O)(O)[O-]", 1), ("hydrogen", "OP(=O)([O-])[O-]", 2)],
            [("PA", "OP(=O)(O)O")],
            {"dihydrogen": 1, "hydrogen": 2},
        ),
        (
            [("dihydrogen", "OP(=O)(O)[O-]", 1)],
            [("PA", "OP(=O)(O)O"), ("P", "[O-]P(=O)([O-])[O-]")],
            {"dihydrogen": 1},
        ),
    ],
)
def test_protonation_states_do_not_share_an_id(inputs, known, feed):
    obs = _map(inputs, known)
    assert {name: value.value for name, value in obs.conditions.feed.items()} == feed
    assert all(value.note == "" for value in obs.conditions.feed.values())
    assert "protonation" not in obs.notes


def test_a_lone_other_protonation_state_takes_the_id_and_is_noted(found):
    obs = _map([ACETATE], [("HA", "CC(=O)O")])
    assert obs.conditions.feed["HA"].value == 2
    assert obs.notes == "HA is recorded in another protonation state: acetate"
    assert "HOAc is recorded in another protonation state: acetate" in _observation(found, 1).notes


def test_units(found):
    first, second = _observation(found, 1).conditions, _observation(found, 1, 2).conditions
    assert (first.temperature.value, first.temperature.unit) == (350.5, "K")
    assert (first.residence_time.value, first.residence_time.unit) == (90, "min")
    days = second.residence_time
    assert (days.value, days.unit, days.status) == (48, "h", "derived")
    assert days.derived_from == "2 d in the record"
    # absolute or gauge is not stated, so the pressure is quoted, never a value
    assert first.pressure is None
    assert "pressure 10 bar, absolute or gauge not stated" in first.notes
    assert "whether the pressure is absolute or gauge" in _observation(found, 1).missing
    fahrenheit = _observation(found, 2).conditions.temperature
    assert (fahrenheit.value, fahrenheit.unit, fahrenheit.status) == (100, "°C", "derived")
    assert fahrenheit.derived_from == "212 °F in the record"
    measured = _observation(found, 4).conditions.temperature
    assert (measured.value, measured.unit, measured.note) == (25, "°C", "measured")
    seconds = _observation(found, 4).conditions.residence_time
    assert (seconds.value, seconds.unit) == (30, "s")


def test_mined_patent_record(found):
    obs = _observation(found, 2)
    assert (obs.kind, obs.scale) == ("operating-example", "patent-example")
    # an amount of 0 is "not stated"; a second charge of one component is noted
    assert "amount of EtOH" in obs.missing and "EtOH" not in obs.conditions.feed
    assert obs.conditions.feed["invented salt"].note == "the record adds another 5 g"
    # the calculated yield is derived; the impossible one is quoted, not carried
    assert [(y.value.value, y.value.status) for y in obs.yields] == [
        (21, "reported"),
        (20.5, "derived"),
    ]
    assert "yield 204.2 % (CALCULATEDPERCENTYIELD), outside 0 to 100: not carried" in obs.notes
    assert all(y.type is None and y.relative_to == "" for y in obs.yields)
    assert "whether the yield is isolated or analytical" in obs.missing


def test_record_without_an_outcome(found):
    obs = _observation(found, 3)
    assert not (obs.conversion or obs.selectivity or obs.yields)
    assert {"conversion", "selectivity", "yield", "temperature", "reaction time"} <= set(
        obs.missing
    )
    assert (obs.conditions.feed["EtOH"].value, obs.conditions.feed["EtOH"].unit) == (2.5, "L")
    assert obs.conditions.temperature is None and "ambient" in obs.conditions.notes


def test_stereoselectivity_and_an_unassigned_conversion_stay_in_the_notes(found):
    obs = _observation(found, 4)
    assert not obs.selectivity and not obs.conversion
    assert "stereoselectivity (ee) 92 %" in obs.notes
    assert "conversion 55 % of a limiting reactant not named" in obs.notes
    assert "yield trace" in obs.notes
    assert obs.yields[0].type == "isolated"
    assert "amount of EtOH" in obs.missing  # matched by the record's InChIKey


def test_sources_name_the_record_the_licence_and_the_publication(found):
    first, second, third, fourth = found.sources
    for source in found.sources:
        assert source.kind == "database" and source.reuse.startswith("CC BY-SA 4.0")
        # the publication was not read: no basis for cheme maturity
        assert source.access == "abstract" and source.accessed == TODAY
    assert first.url.endswith("/reactions/ord-00000001000000000000000000000000")
    assert first.doi == "10.5555/invented.1" and first.patent == ""
    # a mined patent's DOI is that of the data set, not of a publication
    assert second.patent == "US0000001A1" and second.doi == ""
    assert "10.5555/invented.dataset" in second.notes
    assert "names no publication or patent" in third.notes
    assert "https://example.org/invented" in fourth.notes
    assert "Invented Person" not in json.dumps(found.fragment())


def test_fragment_is_a_valid_evidence_file(found):
    text = yaml.safe_dump(found.fragment(), sort_keys=False, allow_unicode=True)
    data = {
        "schema": SCHEMA,
        "kind": "reaction-evidence",
        "product": "EtOAc",
        "routes": [{"id": "EST"}],
        **yaml.safe_load(text),
    }
    evidence = ReactionEvidence.model_validate(data)
    assert evidence.observations == found.observations and evidence.sources == found.sources
    assert [
        f for f in rules(evidence, yaml.compose(yaml.safe_dump(data))) if f.level == "error"
    ] == []


# -- the command --------------------------------------------------------------------------------


@pytest.fixture
def transport(monkeypatch):
    """Sets the transport of every HttpClient the command creates, without its waits."""

    def use(fake):
        init = HttpClient.__init__
        monkeypatch.setattr(
            http.HttpClient,
            "__init__",
            lambda self: init(self, transport=fake, sleep=lambda seconds: None),
        )

    return use


def test_command_prints_a_fragment_and_writes_nothing(transport, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    transport(FakeOrd())
    result = CliRunner().invoke(app, [*ARGS, "--limit", "1"])
    assert result.exit_code == 0, result.output
    assert (
        "nothing was written" in result.stdout.replace("\n# ", " ")
        and "more match" in result.stdout
    )
    printed = yaml.safe_load(result.stdout)
    assert list(printed) == ["searches", "sources", "observations"]
    assert printed["searches"][0]["query"] == "reactants EtOH = CCO; products EtOAc = CCOC(C)=O"
    assert printed["searches"][0]["found"] == ["ORD-00000001"]
    assert list(tmp_path.iterdir()) == []
    as_json = CliRunner().invoke(app, [*ARGS, "--limit", "1", "--json"])
    assert json.loads(as_json.stdout) == {**printed, "more": True}


def test_command_without_a_match_exits_1(transport):
    transport(FakeOrd([]))
    result = CliRunner().invoke(app, ARGS)
    assert result.exit_code == 1 and "no record" in result.stderr
    assert yaml.safe_load(result.stdout)["searches"][0]["status"] == "no-results"


def test_command_offline_says_so(transport):
    transport(_offline)
    result = CliRunner().invoke(app, ARGS)
    assert result.exit_code == 2 and result.stdout == ""
    assert "Open Reaction Database could not be searched" in result.stderr
    assert "needs the network" in result.stderr and "status: unavailable" in result.stderr


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["-r", "ethanol"],
        ["-r", "CO=CO"],
        ["-r", "A=CCO", "-r", "B=OCC"],
        ["-r", "A=CCO", "-p", "A=CCOC(C)=O"],
    ],
)
def test_command_refuses_a_query_it_cannot_read(transport, args):
    transport(_offline)
    result = CliRunner().invoke(app, ["chemistry", "ord-search", *args])
    assert result.exit_code == 2 and result.stderr.strip()
    assert "could not be searched" not in result.stderr  # refused before any request


@pytest.mark.skipif(
    os.environ.get("CHEME_NETWORK_TESTS") != "1", reason="set CHEME_NETWORK_TESTS=1"
)
def test_live_search():
    found = ord_evidence.ord_search([ETHANOL], [ETHYL_ACETATE], route="EST", limit=2)
    assert len(found.sources) == 2 and found.observations
