"""The Python API ``chemeascode.api`` (ADR 0132): what it does, and its stability contract.

The contract tests pin the public names, the signatures and the fields a caller may rely on
(``docs/reference/python-api.md``). A change that fails them breaks callers: it needs a major
release and a deprecation first (ADR 0032), not an edit of this file in a minor one.
"""

from __future__ import annotations

import dataclasses
import inspect
import json
import os
import shutil
import typing
from collections.abc import Iterable
from pathlib import Path

import pytest
from typer.testing import CliRunner

from chemeascode import api
from chemeascode.api import (
    Finding,
    InitResult,
    NotAPlantRepository,
    Report,
    init_plant,
    validate_plant,
)
from chemeascode.interfaces.cli import app

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = Path(__file__).parent / "data" / "reference_pid.xml"

# -- the contract ------------------------------------------------------------------------------

PUBLIC = {
    "Finding",
    "InitResult",
    "Level",
    "NotAPlantRepository",
    "Report",
    "init_plant",
    "validate_plant",
}

_EMPTY = inspect.Parameter.empty
_POS = inspect.Parameter.POSITIONAL_OR_KEYWORD
_KW = inspect.Parameter.KEYWORD_ONLY
PathLike = str | os.PathLike[str]

#: (name, kind, default, annotation) of each stable parameter, in order, and the return type.
SIGNATURES = {
    "init_plant": (
        [
            ("path", _POS, _EMPTY, PathLike),
            ("name", _POS, None, str | None),
            ("force", _KW, False, bool),
        ],
        InitResult,
    ),
    "validate_plant": (
        [
            ("path", _POS, _EMPTY, PathLike),
            ("files", _POS, None, Iterable[PathLike] | None),
            ("generators", _KW, True, bool),
            ("ignore", _KW, (), Iterable[str]),
            ("only", _KW, (), Iterable[str]),
        ],
        Report,
    ),
}

#: The stable fields of each class and their types.
FIELDS = {
    InitResult: {"files": list[Path], "findings": list[Finding]},
    Report: {"findings": list[Finding], "files": list[str]},
    Finding: {
        "file": str,
        "level": typing.Literal["error", "warning", "info"],
        "rule": str,
        "message": str,
        "line": int | None,
        "ids": list[str],
        "hint": str,
        "accepted": str | None,
    },
}


def test_the_public_names_are_exactly_those_of_the_contract():
    assert set(api.__all__) == PUBLIC
    assert len(api.__all__) == len(PUBLIC)
    for name in PUBLIC:
        assert hasattr(api, name), name


def test_level_is_the_three_levels():
    assert typing.get_args(api.Level) == ("error", "warning", "info")


def test_not_a_plant_repository_is_an_exception():
    assert issubclass(NotAPlantRepository, Exception)


def _compatible(function, expected, returns) -> None:
    """Every stable parameter is there as pinned; a parameter added since is keyword-only with
    a default (a minor release may add one, ADR 0032)."""
    signature = inspect.signature(function)
    hints = typing.get_type_hints(function)
    parameters = list(signature.parameters.values())
    assert [p.name for p in parameters[: len(expected)]] == [e[0] for e in expected]
    for parameter, (name, kind, default, annotation) in zip(parameters, expected, strict=False):
        assert parameter.kind == kind, name
        assert parameter.default == default, name
        assert hints[name] == annotation, name
    for parameter in parameters[len(expected) :]:
        assert parameter.kind == _KW and parameter.default is not _EMPTY, parameter.name
    assert hints["return"] is returns


@pytest.mark.parametrize("name", sorted(SIGNATURES))
def test_signatures_are_stable(name):
    _compatible(getattr(api, name), *SIGNATURES[name])


@pytest.mark.parametrize("cls", list(FIELDS), ids=lambda c: c.__name__)
def test_fields_are_stable(cls):
    hints = typing.get_type_hints(cls)
    names = {f.name for f in dataclasses.fields(cls)}
    for name, annotation in FIELDS[cls].items():
        assert name in names, name
        assert hints[name] == annotation, name


def test_finding_id_and_format_are_stable():
    finding = Finding("pid/P-01.xml", "warning", "cheme.x", "message", line=3, ids=["A"])
    assert isinstance(type(finding).id, property)
    assert typing.get_type_hints(type(finding).id.fget)["return"] is str
    assert finding.id == "pid/P-01.xml#x:A"
    assert finding.format().startswith("pid/P-01.xml:3: warning cheme.x [A]: message")


def test_report_failed_is_stable():
    parameters = list(inspect.signature(Report.failed).parameters.values())[1:]
    assert [(p.name, p.default) for p in parameters[:1]] == [("fail_on", "error")]
    assert all(p.default is not _EMPTY for p in parameters)
    assert typing.get_type_hints(Report.failed)["return"] is bool
    report = Report(findings=[Finding("plant.yaml", "warning", "cheme.x", "m")])
    assert report.failed() is False
    assert report.failed("error") is False
    assert report.failed("warning") is True
    assert report.failed("info") is True


def test_the_reference_page_documents_every_public_name():
    page = (ROOT / "docs" / "reference" / "python-api.md").read_text(encoding="utf-8")
    for name in [*PUBLIC, *(f for fields in FIELDS.values() for f in fields), "failed", "format"]:
        assert f"`{name}" in page, name


# -- what it does ----------------------------------------------------------------------------


def test_a_fresh_plant_validates_clean(tmp_path):
    root = tmp_path / "new-plant"
    result = init_plant(root, "ASU-1")
    assert isinstance(result, InitResult)
    assert result.findings == []
    assert (root / "plant.yaml") in result.files
    assert all(p.is_absolute() and p.is_file() for p in result.files)
    assert 'name: "ASU-1"' in (root / "plant.yaml").read_text(encoding="utf-8")
    assert (root / "pid").is_dir()
    assert not (root / ".git").exists()

    report = validate_plant(str(root))
    assert isinstance(report, Report)
    assert not report.failed("warning"), [f.format() for f in report.findings]
    assert "plant.yaml" not in report.files  # the lists and sheets, by their path from the root
    assert "equipment/equipment-list.yaml" in report.files


def test_the_name_defaults_to_the_directory(tmp_path):
    init_plant(tmp_path / "ammonia-2")
    assert 'name: "ammonia-2"' in (tmp_path / "ammonia-2" / "plant.yaml").read_text("utf-8")


def test_init_refuses_an_existing_plant_unless_forced(tmp_path):
    init_plant(tmp_path, "A")
    with pytest.raises(FileExistsError):
        init_plant(tmp_path, "B")
    skill = next((tmp_path / ".claude" / "skills").glob("*/SKILL.md"))
    skill.write_text("changed here\n", encoding="utf-8")
    result = init_plant(tmp_path, "B", force=True)
    assert [f.rule for f in result.findings] == ["cheme.skill-modified"]
    assert skill.read_text(encoding="utf-8") != "changed here\n"
    assert 'name: "B"' in (tmp_path / "plant.yaml").read_text("utf-8")


def test_init_keeps_files_already_there(tmp_path):
    (tmp_path / "README.md").write_text("mine\n", encoding="utf-8")
    result = init_plant(tmp_path, "A")
    assert tmp_path / "README.md" not in result.files
    assert (tmp_path / "README.md").read_text(encoding="utf-8") == "mine\n"


def test_init_arguments_are_checked(tmp_path):
    (tmp_path / "file").write_text("", encoding="utf-8")
    with pytest.raises(NotADirectoryError):
        init_plant(tmp_path / "file", "A")
    with pytest.raises(TypeError):
        init_plant(42, "A")
    with pytest.raises(TypeError):
        init_plant(tmp_path / "p", name=3)


@pytest.fixture(scope="module")
def fresh(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("api") / "plant"
    init_plant(root, "Test")
    return root


def test_an_invalid_plant_yields_findings(fresh, tmp_path):
    root = tmp_path / "plant"
    shutil.copytree(fresh, root)
    (root / "equipment" / "equipment-list.yaml").write_text(
        "schema: pac/equipment-list/0.2\nprovenance: assumed\nequipment: [{tag: 3}]\n",
        encoding="utf-8",
    )
    report = validate_plant(root)
    assert report.failed("error")
    errors = [f for f in report.findings if f.level == "error"]
    assert any(f.file == "equipment/equipment-list.yaml" for f in errors), errors
    assert all(f.rule and f.message and f.id.startswith(f.file + "#") for f in errors)


def test_a_broken_plant_yaml_is_a_finding(fresh, tmp_path):
    root = tmp_path / "plant"
    shutil.copytree(fresh, root)
    (root / "plant.yaml").write_text("sheets: 3\n", encoding="utf-8")
    report = validate_plant(root)
    assert [(f.file, f.level) for f in report.findings] == [("plant.yaml", "error")]


def test_a_newer_requirement_stops_before_checking(fresh, tmp_path):
    root = tmp_path / "plant"
    shutil.copytree(fresh, root)
    text = (root / "plant.yaml").read_text(encoding="utf-8")
    text = text.replace("requires: cheme-as-code>=", "requires: cheme-as-code>=999.0 #")
    (root / "plant.yaml").write_text(text, encoding="utf-8")
    report = validate_plant(root)
    assert [f.rule for f in report.findings] == ["cheme.version-required"]
    assert report.files == []
    assert report.failed()


def test_validate_arguments_are_checked(fresh, tmp_path):
    with pytest.raises(FileNotFoundError):
        validate_plant(tmp_path / "missing")
    (tmp_path / "file").write_text("", encoding="utf-8")
    with pytest.raises(NotADirectoryError):
        validate_plant(tmp_path / "file")
    with pytest.raises(NotAPlantRepository):
        validate_plant(tmp_path)
    with pytest.raises(FileNotFoundError):
        validate_plant(fresh, ["pid/P-99.xml"])
    with pytest.raises(ValueError):
        validate_plant(fresh, [tmp_path / "file"])
    with pytest.raises(TypeError):
        validate_plant(fresh, "plant.yaml")
    with pytest.raises(TypeError):
        validate_plant(fresh, ignore="cheme.*")
    with pytest.raises(TypeError):
        validate_plant(None)


def test_validate_one_file_relative_to_the_plant(fresh, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # not the plant: relative files are taken from its root
    report = validate_plant(fresh, ["equipment/equipment-list.yaml"])
    assert report.files == ["equipment/equipment-list.yaml"]


def test_the_same_findings_as_cheme_validate(fresh, tmp_path, monkeypatch):
    root = tmp_path / "plant"
    shutil.copytree(fresh, root)
    shutil.copy(REFERENCE, root / "pid" / "P-01.xml")
    report = validate_plant(root)
    assert report.findings

    monkeypatch.chdir(root)
    cli = CliRunner().invoke(app, ["validate", "--json"])
    assert cli.exit_code == (1 if report.failed() else 0), cli.output
    expected = json.loads(cli.output)
    assert report.files == expected["files"]
    assert [(f.id, f.level, f.message) for f in report.findings] == [
        (f["id"], f["level"], f["message"]) for f in expected["findings"]
    ]

    ignored = validate_plant(root, ignore=["cheme.line-*"], only=["cheme.*"])
    assert ignored.findings
    assert not any(f.rule.startswith("cheme.line-") for f in ignored.findings)
    assert all(f.rule.startswith("cheme.") for f in ignored.findings)
