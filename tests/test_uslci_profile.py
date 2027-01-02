"""The USLCI provider profile that ``cheme init`` writes (ADR 0131, core#649).

The profile names USLCI activities only. ``tests/data/uslci-1.2025-06.0-names.yaml`` holds what
was read from the release for them (names, UUIDs, locations, units, terms), and the processes
no profile may name for their terms. The last test checks that file against the release itself
when ``CHEME_USLCI_JSONLD`` names its JSON-LD zip and ``CHEME_USLCI_LIBRARY`` the zip of its
electricity library; it is skipped otherwise. Neither download is committed.
"""

from __future__ import annotations

import io
import json
import os
import re
import typing
import zipfile
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
import yaml

from chemeascode.domains.assessment.lca.mapping_profiles import load_profile, profile_flows
from chemeascode.domains.assessment.lca.schemas import LcaFile, MappingProfile
from chemeascode.domains.process.schema import UtilityKind
from chemeascode.templates.install import init, template_dir

RELEASE = "1.2025-06.0"
PROFILE = f"lca/mapping-profiles/uslci-{RELEASE}.yaml"
NAMES = yaml.safe_load(
    (Path(__file__).parent / "data" / f"uslci-{RELEASE}-names.yaml").read_text(encoding="utf-8")
)
UUID = re.compile(r"process ([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})")


def _text() -> str:
    return (template_dir() / PROFILE).read_text(encoding="utf-8")


def _profile() -> MappingProfile:
    return MappingProfile.model_validate(yaml.safe_load(_text()))


def test_the_profile_validates_and_carries_the_release() -> None:
    profile = _profile()
    assert (profile.id, profile.provider, profile.version) == (f"uslci-{RELEASE}", "USLCI", RELEASE)
    # USLCI is not published per system model: a study of any model may select it
    assert profile.system_model == ""
    assert {e.activity.database for e in profile.entries} == {f"uslci-{RELEASE}"}


def test_cheme_init_writes_the_profile_where_a_study_selects_it(tmp_path: Path) -> None:
    init(tmp_path, "Plant")
    loaded = load_profile(tmp_path, PROFILE)
    assert isinstance(loaded, MappingProfile), loaded
    assert loaded == _profile()


def test_each_entry_names_a_process_of_the_release_by_its_uuid() -> None:
    for entry in _profile().entries:
        found = UUID.findall(entry.source)
        assert len(found) == 1 and f"USLCI {RELEASE}" in entry.source, entry.source
        record = NAMES["processes"][found[0]]
        assert entry.activity.name == record["name"]
        # bw2io's JSON-LD importer writes the location's name; it tells the process from the
        # product node of the same name, which has none
        assert entry.activity.location == record["location"]
        assert entry.activity.reference_product is None
        # a utility feed is counted in kWh: its activity must be per a unit of energy
        assert record["unit"] in {"MJ", "kWh"} and f"(per {record['unit']})" in entry.source
        assert found[0] not in NAMES["excluded"]
        assert not record["copyright"]


def test_every_utility_kind_is_mapped_or_left_out_with_its_reason() -> None:
    mapped = {e.match.utility for e in _profile().entries}
    assert all(e.match.key is None for e in _profile().entries)  # reusable entries only
    text = _text()
    left_out = text.split("# Left out", 1)[1].split("\nschema:", 1)[0]
    for kind in typing.get_args(UtilityKind):
        if kind not in mapped:
            assert re.search(rf"^# - (\w+, )*{kind}\b.*:", left_out, re.M), kind
    # every entry stands in for the site's own supply, so its results are marked PROXY
    assert mapped == {"electricity", "steam"}
    assert all(e.proxy for e in _profile().entries)


def test_the_profile_maps_utility_feeds_of_a_study(tmp_path: Path) -> None:
    init(tmp_path, "Plant")

    def node(id_: str, kind: str | None = None):
        return NS(id=id_, utility=NS(kind=kind) if kind else None)

    process = NS(
        flowsheet=NS(
            feeds=[node("FEED"), node("POWER", "electricity"), node("LPS", "steam")]
            + [node("CW", "cooling_water"), node("NG", "fuel")],
            products=[node("PROD"), node("EXPORT", "electricity")],
        )
    )
    scope = LcaFile.model_validate(
        {
            "schema": "cheme/lca/v1",
            "kind": "lca",
            "functional_unit": {"product": "PROD", "amount": 1, "unit": "t"},
            "allocation": {"method": "none"},
            "backend": "brightway",
            "brightway": {
                "project": "uslci",
                "categories": [{"id": "gwp", "method": ["m", "gwp"]}],
                "mapping_profiles": [PROFILE],
                "expect": {f"uslci-{RELEASE}": {"provider": "USLCI", "version": RELEASE}},
            },
            "flows": [],
        }
    )
    added, files, findings = profile_flows(tmp_path, scope, process, "lca/lca.yaml")
    by_key = {f.key: f for f in added}
    # fuel and cooling water are left out; an exported product is matched by key only
    assert sorted(by_key) == ["feed:LPS", "feed:POWER"]
    # an industrial plant takes medium voltage: the at-grid mix, not the 120 V one at the user
    assert by_key["feed:POWER"].activity.name.startswith("Electricity; at grid")
    assert "2300-7650 V" in by_key["feed:POWER"].source
    assert by_key["feed:POWER"].proxy and by_key["feed:LPS"].proxy
    assert files == [PROFILE]
    # the identity the profile carries agrees with the study's brightway.expect
    assert [f.rule for f in findings] == ["cheme.lca-mapping-profile-used"]


JSONLD = os.environ.get("CHEME_USLCI_JSONLD")
LIBRARY = os.environ.get("CHEME_USLCI_LIBRARY")


def _terms(doc: dict) -> list[str]:
    low = (doc.get("restrictionsDescription") or "").lower()
    reasons = ["thinkstep"] if "gabi" in low or "thinkstep" in low else []
    reasons += ["ogl-canada"] if "open government" in low else []
    return reasons + (["copyright"] if doc.get("isCopyrightProtected") else [])


def _processes(archive: zipfile.ZipFile):
    for name in archive.namelist():
        if name.startswith("processes/") and name.endswith(".json"):
            yield json.loads(archive.read(name))


@pytest.mark.skipif(
    not (JSONLD and LIBRARY), reason="CHEME_USLCI_JSONLD and CHEME_USLCI_LIBRARY name no zips"
)
def test_the_names_agree_with_the_release() -> None:
    with zipfile.ZipFile(JSONLD) as uslci, zipfile.ZipFile(LIBRARY) as library:
        assert json.loads(uslci.read("openlca.json"))["libraries"] == [
            {"id": f"U.S._electricity_baseline_v{RELEASE}"}
        ]
        meta = zipfile.ZipFile(io.BytesIO(library.read("meta.zip")))
        held = {p["@id"]: ("uslci", p) for p in _processes(uslci)}
        held |= {p["@id"]: ("library", p) for p in _processes(meta)}
    excluded = {
        uuid: "+".join(_terms(p.get("processDocumentation") or {}))
        for uuid, (where, p) in held.items()
        if where == "uslci" and _terms(p.get("processDocumentation") or {})
    }
    assert excluded == NAMES["excluded"]
    for uuid, record in NAMES["processes"].items():
        where, process = held[uuid]
        doc = process.get("processDocumentation") or {}
        (reference,) = [e for e in process["exchanges"] if e.get("isQuantitativeReference")]
        assert {
            "name": process["name"],
            "location": process["location"]["name"],
            "unit": reference["unit"]["name"],
            "in": where,
            "restrictions": doc.get("restrictionsDescription"),
            "copyright": bool(doc.get("isCopyrightProtected")),
        } == record
