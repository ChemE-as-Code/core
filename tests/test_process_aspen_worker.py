"""Core's Aspen Plus worker (``integrations/aspen_worker.py``, ADR 0097) against the fake COM
tree: what it stops on before a run, what it records, and that it never decides convergence."""

import copy
import importlib.util
import json

import pytest

from chemeascode.domains.process.simulation import aspen
from chemeascode.integrations import aspen_worker
from chemeascode.integrations.aspen_worker import SessionFile

from .aspen_fake import (
    FEED,
    ComError,
    FakeAspenPlus,
    FakeHost,
    Script,
    World,
    example_plan,
    synthetic,
)


@pytest.fixture(scope="module")
def base_plan(tmp_path_factory):
    return example_plan(tmp_path_factory.mktemp("aspen") / "plant")


@pytest.fixture
def plan(base_plan):
    return copy.deepcopy(base_plan)


class Clock:
    def __init__(self, step=0.0):
        self.now, self.step = 0.0, step

    def __call__(self):
        self.now += self.step
        return self.now


def work(
    tmp_path, plan, app=None, *, world=None, deadline=1000.0, clock=None, host=FakeHost, **more
):
    app = app or FakeAspenPlus()
    world = world or World()
    fake = host(app, world, **more)
    evidence = tmp_path / "evidence"
    evidence.mkdir(exist_ok=True)
    session = SessionFile(tmp_path / "session.json")
    request = {"case": "design", "input": "aspen/air.bkp", "evidence": str(evidence)}
    request["configuration"] = plan
    result = aspen_worker.run(
        request,
        host=fake,
        session=session,
        evidence=evidence,
        deadline=deadline,
        clock=clock or Clock(),
        sleep=lambda s: None,
    )
    reads = json.loads((evidence / "aspen-reads.json").read_text())
    return result, reads, session.data, app, fake


def stopped(result):
    assert result["status"] == "failed"
    return [(f["rule"], (f.get("ids") or [None])[0]) for f in result["findings"]]


def ran(app):
    return any(c[0] == "Run2" for c in app.script.calls)


def test_a_clean_session_reads_everything_and_decides_nothing(tmp_path, plan):
    result, reads, session, app, host = work(tmp_path, plan)
    assert result["status"] == "not-converged" and result["findings"] == []
    assert result["outcome"] == {"mode": "steady-state", "convergence": "unknown"}
    assert result["solver"] == {"name": "Aspen Plus", "version": "40.0.0.1234"}
    assert reads["stage"] == "complete" and reads["property_method"] == "PENG-ROB"
    assert reads["components"] == ["NITROGEN", "OXYGEN", "ARGON"]
    assert {b["id"]: b["code"] for b in reads["blocks"]} == {"K1": 8321, "E1": 8321, "X1": 8321}
    assert all(b["has_results"] for b in reads["blocks"])
    assert reads["engine"] == {"rejected_polls": 0}
    temp = reads["writes"][0]
    assert temp["written"] == {"value": pytest.approx(25.0), "unit_string": "C"}
    assert temp["after_run"]["value"] == pytest.approx(25.0)
    assert temp["used"] == {"value": 25.0, "unit_string": "C"}
    assert len(reads["outputs"]) == len(plan["outputs"])
    assert session["ended"] == "quit" and session["licence"] is True
    assert [p["image"] for p in session["server"]] == ["AspenPlus.exe"]
    assert [p["image"] for p in session["engine"]] == ["apmain.exe"]
    assert session["languages"]["locale"] == "en-US"
    assert host.released
    # Dialogs are suppressed before the file opens; the window is hidden after.
    order = [c[0] for c in app.script.calls if c[0] in ("InitFromArchive2", "Visible", "Run2")]
    assert order == ["InitFromArchive2", "Visible", "Run2"]
    assert app.script.calls[1][2] == 1


def test_component_list_mismatch_stops_before_writing(tmp_path, plan):
    data = synthetic()
    data["components"].append("WATER")
    result, reads, *_, app, _ = work(tmp_path, plan, FakeAspenPlus(data))
    assert stopped(result) == [("cheme.aspen-mapping-invalid", None)]
    assert "WATER" in result["findings"][0]["message"]
    assert not reads["writes"] and not ran(app)
    assert ("Close",) in app.script.calls and ("Quit",) in app.script.calls


@pytest.mark.parametrize(("token", "ok"), [("MASS", True), (" mass ", True), ("MOLE", False)])
def test_guards_are_trimmed_case_insensitive_and_stop_on_mismatch(tmp_path, plan, token, ok):
    data = synthetic()
    next(n for n in data["nodes"] if n["path"].endswith("FLOWBASE\\MIXED"))["value"] = token
    result, reads, _, app, _ = work(tmp_path, plan, FakeAspenPlus(data))
    if ok:
        assert result["findings"] == []
    else:
        assert stopped(result) == [("cheme.aspen-write-adjusted", "writes[2]")]
        assert not ran(app)
        assert not any(c[1].endswith("TOTFLOW\\MIXED") for c in app.script.calls if len(c) > 2)


def test_a_clamped_write_stops_before_the_run(tmp_path, plan):
    app = FakeAspenPlus(script=Script(clamp={f"{FEED}\\Input\\PRES\\MIXED": 1.0}))
    result, reads, *_ = work(tmp_path, plan, app)
    assert stopped(result) == [("cheme.aspen-write-adjusted", "writes[1]")]
    assert reads["writes"][-1]["written"]["value"] == 1.0
    assert not ran(app)


def test_a_unit_not_in_the_unit_table_stops(tmp_path, plan):
    plan["writes"][2]["unit"] = "kmol/hr"
    result, *_ = work(tmp_path, plan)
    assert stopped(result) == [("cheme.aspen-unit-mismatch", "writes[2]")]


def test_a_write_reading_back_in_another_unit_stops(tmp_path, plan):
    app = FakeAspenPlus(script=Script(unit_override={f"{FEED}\\Input\\TEMP\\MIXED": "F"}))
    result, *_ = work(tmp_path, plan, app)
    assert stopped(result) == [("cheme.aspen-unit-mismatch", "writes[0]")]


def test_a_missing_write_node_stops(tmp_path, plan):
    plan["writes"][0]["path"] = "\\Data\\Streams\\NOPE\\Input\\TEMP\\MIXED"
    result, *_ = work(tmp_path, plan)
    assert stopped(result) == [("cheme.aspen-mapping-invalid", "writes[0]")]


def test_a_flowsheeting_option_on_a_written_path_stops(tmp_path, plan):
    plan["tree"] = {**plan["tree"], "flowsheeting_targets": "Input\\TARGETS"}
    data = synthetic()
    data["flowsheeting"] = {"Design-Spec": {"DS-1": {"targets": [f"{FEED}\\Input\\TEMP\\MIXED"]}}}
    result, reads, *_, app, _ = work(tmp_path, plan, FakeAspenPlus(data))
    assert stopped(result) == [("cheme.aspen-mapping-invalid", "writes[0]")]
    assert reads["flowsheeting"] == {"design-spec DS-1": [f"{FEED}\\Input\\TEMP\\MIXED"]}
    assert not ran(app)


def test_flowsheeting_options_are_read_as_blocks(tmp_path, plan):
    data = synthetic()
    data["flowsheeting"] = {"Calculator": {"C-1": {"code_after_run": 8324}}}
    result, reads, *_ = work(tmp_path, plan, FakeAspenPlus(data))
    assert {"id": "C-1", "kind": "calculator", "code": 8324}.items() <= reads["blocks"][-1].items()


def test_hierarchy_blocks_are_read_recursively(tmp_path, plan):
    data = synthetic()
    data["blocks"].append({"path": "\\Data\\Blocks\\H1\\Data\\Blocks\\K2", "code_after_run": 1})
    data["blocks"].append({"id": "H1", "code_after_run": 1})
    result, reads, *_ = work(tmp_path, plan, FakeAspenPlus(data))
    paths = [b["path"] for b in reads["blocks"]]
    assert "\\Data\\Blocks\\H1\\Data\\Blocks\\K2" in paths


def test_convergence_counts_are_the_blocks_own(tmp_path, plan):
    """A system block has no Input folder: its limit is not read from a method default, whose
    keyword the model still holds (verify-live item 9)."""
    data = synthetic()
    data["convergence"] = [
        {"id": "$OLVER01", "code_after_run": 513, "tot_iter": 50},
        {"id": "C-2", "code_after_run": 129, "tot_iter": 4, "maxit": 50},
    ]
    result, reads, *_ = work(tmp_path, plan, FakeAspenPlus(data))
    loops = {c["id"]: c for c in reads["convergence"]}
    assert loops["$OLVER01"]["maxit"] is None and loops["$OLVER01"]["tot_iter"] == 50
    assert loops["C-2"]["maxit"] == 50
    out, _ = _normalize(tmp_path, plan, result, reads)
    assert out.status == "converged", out.findings


def test_keep_estimates_skips_reinit(tmp_path, plan):
    plan["keep_estimates"] = True
    *_, app, _ = work(tmp_path, plan)
    assert not any(c[0] == "Reinit" for c in app.script.calls)


def test_rejected_calls_are_retried(tmp_path, plan):
    app = FakeAspenPlus(script=Script(call_rejected_polls=2))
    result, reads, *_ = work(tmp_path, plan, app)
    assert result["findings"] == [] and reads["engine"] == {"rejected_polls": 2}


class Times:
    def __init__(self, *values):
        self.values = list(values)

    def __call__(self):
        return self.values.pop(0) if len(self.values) > 1 else self.values[0]


@pytest.mark.parametrize(("first", "polls"), [(84.9, 1), (85.1, 0)])
def test_the_engine_is_stopped_15_s_before_the_deadline(tmp_path, plan, first, polls):
    app = FakeAspenPlus(script=Script(hang_run=True))
    result, *_ = work(tmp_path, plan, app, deadline=100.0, clock=Times(first, 200.0))
    assert ("Stop",) in app.script.calls and app.script.polls == polls
    assert aspen_worker.STOP_MARGIN_S == 15


def test_a_run_past_the_deadline_is_stopped(tmp_path, plan):
    app = FakeAspenPlus(script=Script(hang_run=True))
    result, reads, session, *_ = work(tmp_path, plan, app, deadline=100.0, clock=Clock(10.0))
    assert stopped(result) == [("cheme.aspen-not-converged", None)]
    assert ("Stop",) in app.script.calls and reads["stage"] == "started"
    assert session["ended"] == "quit"


@pytest.mark.parametrize("listed", [True, False])
def test_licence_errors_are_named_only_when_their_hresult_is_known(tmp_path, plan, listed):
    plan["licence_hresults"] = [-2147221164] if listed else []
    result, _, session, app, _ = work(tmp_path, plan, licence_hresult=-2147221164)
    rule = "cheme.aspen-licence-unavailable" if listed else "cheme.aspen-session"
    assert stopped(result) == [(rule, None)]
    assert "-2147221164" in result["findings"][0]["message"]
    assert session["ended"] == "not-opened" and "licence" not in session


def test_an_unregistered_or_other_release_never_connects(tmp_path, plan):
    result, _, _, app, _ = work(tmp_path, plan, registered=False)
    assert stopped(result) == [("cheme.aspen-session", None)]
    result, _, session, app, _ = work(tmp_path, plan, version="39.0.0.1")
    assert stopped(result) == [("cheme.aspen-session", None)]
    assert "39.0.0.1" in result["findings"][0]["message"] and session["version"] == "39.0.0.1"
    assert not any(c[0] == "connect" for c in app.script.calls)


def test_a_com_error_opening_the_file_is_a_session_finding(tmp_path, plan):
    app = FakeAspenPlus(script=Script(raise_on={"InitFromArchive2": -2147467259}))
    result, *_ = work(tmp_path, plan, app)
    assert stopped(result) == [("cheme.aspen-session", None)]


def test_a_server_left_by_a_failed_activation_is_recorded_for_the_transport(tmp_path, plan):
    # CO_E_SERVER_EXEC_FAILURE: the server started, but COM never handed it over
    world = World()
    other = world.start()  # an Aspen someone else runs, before this session
    result, _, session, app, _ = work(tmp_path, plan, world=world, activation_hresult=-2146959355)
    assert stopped(result) == [("cheme.aspen-session", None)]
    assert "-2146959355" in result["findings"][0]["message"]
    assert [p["pid"] for p in session["server"]] == [app.server_pid] != [other["pid"]]
    assert session["ended"] == "not-opened"


def test_a_failed_activation_with_two_new_servers_records_neither(tmp_path, plan):
    _, _, session, *_ = work(tmp_path, plan, servers=2, activation_hresult=-2146959355)
    assert session["server"] == [] and len(session["ambiguous"]) == 2


def test_two_new_servers_are_ambiguous_and_none_is_attributed(tmp_path, plan):
    world = World()
    other = world.start()  # an Aspen someone else runs, before this session
    result, _, session, *_ = work(tmp_path, plan, world=world, servers=2)
    assert session["server"] == []
    assert len(session["ambiguous"]) == 2
    assert other["pid"] not in {p["pid"] for p in session["ambiguous"]}
    assert stopped(result) == [("cheme.aspen-session", None)]
    assert "2 new Aspen server processes" in result["findings"][0]["message"]


def test_a_server_in_another_windows_session_is_not_attributed(tmp_path, plan):
    class Elsewhere(FakeHost):
        def own_session(self):
            return 2

    _, _, session, *_ = work(tmp_path, plan, host=Elsewhere)
    assert session["server"] == [] and session["ambiguous"] == []


def test_close_errors_are_recorded_not_raised(tmp_path, plan):
    class Stubborn(FakeAspenPlus):
        def Quit(self):
            raise RuntimeError("busy")

    result, _, session, *_ = work(tmp_path, plan, Stubborn())
    assert result["findings"] == [] and session["ended"] == "error"


def test_quit_after_close_finds_the_server_gone(tmp_path, plan):
    """V14: Close ends the server, so Quit fails as disconnected; that is a clean end. The same
    error without a Close before it is not (verify-live item 6)."""
    result, _, session, app, _ = work(tmp_path, plan)
    assert [c[0] for c in app.script.calls][-2:] == ["Close", "Quit"] and app.disconnected
    assert session["ended"] == "quit"

    class Unclosable(FakeAspenPlus):
        def Close(self):
            raise RuntimeError("busy")

        def Quit(self):
            raise ComError(aspen_worker.RPC_E_DISCONNECTED)

    _, _, session, *_ = work(tmp_path, plan, Unclosable())
    assert session["ended"] == "error"
    _, _, session, *_ = work(tmp_path, plan, FakeAspenPlus(script=Script(close_keeps_server=True)))
    assert session["ended"] == "quit"


def test_the_engine_is_recorded_when_the_model_opens(tmp_path, plan):
    """apmain.exe starts with InitFromArchive2 (verify-live item 3): a session that stops before
    the run still records it, for the transport to check."""
    plan["writes"][0]["require"] = [{"path": f"{FEED}\\Input\\FLOWBASE\\MIXED", "token": "X"}]
    result, _, session, app, _ = work(tmp_path, plan)
    assert result["status"] == "failed" and not ran(app)
    assert [p["image"] for p in session["engine"]] == ["apmain.exe"]


def test_unit_column_counts_rows_from_one():
    """The unit-row attribute of a temperature is 22; Unit Table.Elements.Item(21) is that row,
    and C is its column 4, after K, F and a second K (verify-live item 13)."""
    tree = FakeAspenPlus().Tree
    assert aspen_worker.unit_column(tree, "\\Unit Table", 22, "C") == 4
    assert aspen_worker.unit_column(tree, "\\Unit Table", 22, "K") == 1
    assert aspen_worker.unit_column(tree, "\\Unit Table", 22, "bar") is None
    assert aspen_worker.unit_column(tree, "\\Unit Table", 0, "C") is None


def test_names_skip_missing_elements_and_leaves():
    app = FakeAspenPlus()
    folder = app.node("\\Data\\Blocks\\K1")
    folder.children.append(None)  # V14 lists None beside a block's folders
    assert None not in aspen_worker.names(app.Tree, "\\Data\\Blocks\\K1")

    class Leaf:
        @property
        def Elements(self):
            raise ComError(-2147352567, "a list node operation on a leaf node")

    class Tree:
        def FindNode(self, path):
            return Leaf()

    assert aspen_worker.names(Tree(), "\\X") == []


@pytest.mark.parametrize(
    ("command", "image"),
    [
        (  # V14, as registered: unquoted, with spaces
            "C:\\Program Files\\AspenTech\\Aspen Plus V14.0\\GUI\\Xeq\\aspenplus.exe -Automation",
            "C:\\Program Files\\AspenTech\\Aspen Plus V14.0\\GUI\\Xeq\\aspenplus.exe",
        ),
        (
            '"C:\\Program Files\\A\\AspenPlus.EXE" -Automation',
            "C:\\Program Files\\A\\AspenPlus.EXE",
        ),
        ("C:\\A\\server.exe", "C:\\A\\server.exe"),
    ],
)
def test_the_server_image_is_read_from_its_command(command, image):
    assert aspen_worker.server_image(command) == image


def test_values_are_json_safe():
    found = FakeAspenPlus().node("\\Data\\X")
    found.value = float("nan")
    assert aspen_worker.value_of(found) is None
    found.value = object()
    assert isinstance(aspen_worker.value_of(found), str)
    assert aspen_worker.hresult(Exception(-5, "x")) == -5
    assert aspen_worker.hresult(Exception("x")) is None


def test_main_checks_its_arguments_and_pywin32(tmp_path, capsys):
    assert aspen_worker.main([]) == 2
    if importlib.util.find_spec("pythoncom") is not None:
        pytest.skip("pywin32 is installed here")
    args = [str(tmp_path / n) for n in ("req.json", "resp.json", "session.json")] + ["60"]
    assert aspen_worker.main(args) == 3
    assert "pywin32" in capsys.readouterr().err


def _normalize(tmp_path, plan, result, reads):
    from types import SimpleNamespace

    from chemeascode.foundation.schemas.run import AdapterResult

    evidence = tmp_path / "evidence"
    (evidence / "aspen-reads.json").write_text(json.dumps(reads))
    out = aspen.normalize(
        AdapterResult.model_validate(result), SimpleNamespace(configuration=plan), evidence
    )
    return out, {(f["rule"], f["level"]) for f in out.findings}


BINARY = "\\Data\\Properties\\Parameters\\Binary Interaction"


def _nrtl_model(pairs):
    """The synthetic model on NRTL; *pairs* given in its input (core#593)."""
    data = synthetic()
    data["property_method"] = "NRTL"
    data["nodes"].append({"path": f"{BINARY}\\NRTL-1\\Input\\NEL\\NRTL", "value": 12})
    data["nodes"] += [
        {"path": f"{BINARY}\\NRTL-1\\Input\\BDBANK2\\NRTL\\{pair}", "value": "USER"}
        for pair in pairs
    ]
    app = FakeAspenPlus(data)
    if pairs:  # a pair list is two-dimensional: Item(i) gives None, iteration lists it
        app.node(f"{BINARY}\\NRTL-1\\Input\\BDBANK2\\NRTL").two_dimensional = True
    return app


def test_nrtl_pairs_given_in_the_input_are_read_and_pass(tmp_path, plan):
    result, reads, *_ = work(tmp_path, plan, _nrtl_model(["NITROGEN OXYGEN"]))
    assert reads["binary_parameters"] == {
        "parameter": "NRTL",
        "set": "NRTL-1",
        "pairs": ["NITROGEN OXYGEN"],
    }
    out, found = _normalize(tmp_path, plan, result, reads)
    assert out.status == "converged"
    assert not any(rule == "cheme.aspen-binary-parameters-missing" for rule, _ in found)


def test_nrtl_without_pairs_in_the_input_ran_ideal_and_fails(tmp_path, plan):
    # A COM run does not retrieve VLE-IG pairs as the batch engine does: the liquid was ideal
    result, reads, *_ = work(tmp_path, plan, _nrtl_model([]))
    assert reads["binary_parameters"]["pairs"] == []
    out, found = _normalize(tmp_path, plan, result, reads)
    assert ("cheme.aspen-binary-parameters-missing", "error") in found
    assert out.status == "failed" and out.streams == []
    finding = next(f for f in out.findings if f["rule"] == "cheme.aspen-binary-parameters-missing")
    assert "PROPERTY-REP PARAMS" in finding["hint"] and "ideal" in finding["message"]


def test_an_equation_of_state_needs_no_binary_pairs(tmp_path, plan):
    result, reads, *_ = work(tmp_path, plan)
    assert reads["binary_parameters"] is None
    out, _ = _normalize(tmp_path, plan, result, reads)
    assert out.status == "converged"


def test_a_deactivated_block_warns_and_its_outputs_are_invalid(tmp_path, plan):
    result, reads, *_ = work(tmp_path, plan)
    reads["blocks"][0]["active"] = False
    plan["outputs"].append(
        {
            "key": "outputs[9]",
            "path": "\\Data\\Blocks\\K1\\Output\\BRAKE_POWER",
            "unit": "kW",
            "stream": "W1",
            "quantity": "duty",
            "component": None,
            "basis": None,
            "sign": 1,
            "target_unit": "kW",
        }
    )
    reads["outputs"].append(
        {
            "key": "outputs[9]",
            "path": plan["outputs"][-1]["path"],
            "value": 95.0,
            "unit_string": "kW",
        }
    )
    out, found = _normalize(tmp_path, plan, result, reads)
    assert ("cheme.aspen-block-warning", "warning") in found
    assert ("cheme.aspen-mapping-invalid", "error") in found
    assert out.status == "failed" and out.streams == []


@pytest.mark.parametrize(
    ("change", "text"), [({"unit_string": "K"}, "declares C"), ({"value": None}, "no value")]
)
def test_compare_problems_are_warnings(tmp_path, plan, change, text):
    result, reads, *_ = work(tmp_path, plan)
    reads["compare"][0].update(change)
    out, found = _normalize(tmp_path, plan, result, reads)
    assert out.status == "converged" and out.streams
    assert any(text in f["message"] and f["level"] == "warning" for f in out.findings)


def test_reads_without_a_completed_stage_fail_with_a_reason(tmp_path, plan):
    result, reads, *_ = work(tmp_path, plan)
    reads["stage"] = "started"
    out, found = _normalize(tmp_path, plan, result, reads)
    assert ("cheme.aspen-session", "error") in found and out.status == "failed"
    assert out.outcome.convergence == "not-converged"


def test_no_block_read_is_not_a_converged_run(tmp_path, plan):
    # probe_blocks.py: a wrong tree path read zero blocks, and zero failures passed
    data = synthetic()
    for block in data["blocks"]:
        block["code_after_run"] = 2105410
    plan["tree"] = {**plan["tree"], "blocks": "\\Data\\NoSuch"}
    result, reads, *_ = work(tmp_path, plan, FakeAspenPlus(data))
    assert reads["blocks"] == []
    out, found = _normalize(tmp_path, plan, result, reads)
    assert ("cheme.aspen-not-converged", "error") in found and out.status == "failed"
    assert any("no block was read" in f["message"] for f in out.findings)


@pytest.mark.parametrize(
    "loops", [[], [{"id": "C-1", "code_after_run": 129, "tot_iter": 4, "maxit": 30}]]
)
def test_a_recycle_needs_a_convergence_block_the_model_shows(tmp_path, plan, loops):
    data = synthetic()
    data["convergence"] = loops  # [] : the loop is closed by a system block the tree hides
    plan["recycle"] = ["S5"]
    result, reads, *_ = work(tmp_path, plan, FakeAspenPlus(data))
    out, found = _normalize(tmp_path, plan, result, reads)
    if loops:
        assert out.status == "converged", out.findings
    else:
        assert out.status == "failed" and out.streams == []
        missing = next(f for f in out.findings if "recycle" in f["message"])
        assert "define the tear convergence block" in missing["hint"]


@pytest.mark.parametrize("keep", [False, True])
def test_results_left_over_from_the_stored_file(tmp_path, plan, keep):
    """K1 is skipped by the run. A stored model opens with every block not run and no results
    (verify-live item 18), so K1 fails the run with or without Reinit: nothing is left over
    from the stored file, which is why keep_estimates is allowed."""
    data = synthetic()
    next(b for b in data["blocks"] if b["id"] == "K1").update(ran=False)
    plan["keep_estimates"] = keep
    result, reads, *_ = work(tmp_path, plan, FakeAspenPlus(data))
    k1 = next(b for b in reads["blocks"] if b["id"] == "K1")
    out, found = _normalize(tmp_path, plan, result, reads)
    assert k1["code"] == 2105474 and not k1["has_results"]
    assert out.status == "failed" and ("cheme.aspen-not-converged", "error") in found


def test_flowsheeting_options_are_checked_for_results(tmp_path, plan):
    data = synthetic()
    data["flowsheeting"] = {"Calculator": {"C-1": {"code_after_run": 8324}}}
    result, reads, *_ = work(tmp_path, plan, FakeAspenPlus(data))
    assert reads["blocks"][-1]["has_results"] is False
    out, found = _normalize(tmp_path, plan, result, reads)
    assert out.status == "failed"
