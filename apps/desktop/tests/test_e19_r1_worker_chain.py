"""E19-R1: real worker serve/dispatch with injected offline model + connector doubles.

This runs the actual worker protocol dispatch and service code (not a standalone
script). Model and Excel transport are offline test doubles; no real MaaS request.
"""
import io
import json
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "vendor/baseline/FollowMe/src"), str(ROOT / "tools")]

from followme_local.service import LocalTaskService  # noqa: E402
import local_authority_worker as worker  # noqa: E402
from local_authority_worker import serve  # noqa: E402
from local_excel_connector import LocalExcelConnector, _uia_hit_matches  # noqa: E402
from followme_local.model_port import ModelUnavailable  # noqa: E402


@pytest.mark.parametrize("initialize_com", [True, False])
def test_connector_only_uninitializes_its_own_com_apartment(tmp_path, monkeypatch, initialize_com):
    com_calls = []
    pythoncom = SimpleNamespace(
        COINIT_APARTMENTTHREADED=2,
        CoInitializeEx=lambda mode: com_calls.append("initialize"),
        CoUninitialize=lambda: com_calls.append("uninitialize"),
    )
    monkeypatch.setitem(sys.modules, "pythoncom", pythoncom)
    connector = LocalExcelConnector()
    monkeypatch.setattr(connector, "_register_events", lambda: None)
    app = SimpleNamespace(ActiveWindow=None, ActiveSheet=SimpleNamespace(Name="Sheet1"))
    book = SimpleNamespace(FullName=str(tmp_path / "isolated.xlsx"))

    connector.attach(app, book, initialize_com=initialize_com)
    connector.close()
    connector.close()

    assert com_calls == (["initialize", "uninitialize"] if initialize_com else [])


def test_bound_excel_identity_does_not_follow_the_active_workbook_window():
    connector = LocalExcelConnector()
    connector._app = SimpleNamespace(Hwnd=101)
    assert connector.active_instance() == "hwnd:101"
    connector._app.Hwnd = 102
    assert connector.active_instance() == "hwnd:101"
    connector.close()
    assert connector.active_instance() is None


def test_connector_event_handler_can_be_instantiated_by_pywin32(tmp_path, monkeypatch):
    client = pytest.importorskip("win32com.client")

    def bind(app, event_class):
        handler = object.__new__(event_class)
        # pywin32 calls the user initializer without an app argument.
        event_class.__init__(handler)
        return handler

    monkeypatch.setattr(client, "WithEvents", bind)
    connector = LocalExcelConnector()
    connector._app = SimpleNamespace(Hwnd=101)
    connector._book = SimpleNamespace(FullName=str(tmp_path / "book.xlsx"), _oleobj_=object())
    connector._path = worker.path_key(connector._book.FullName)
    connector._register_events()
    assert connector._sink is not None
    sheet = SimpleNamespace(Name="Sheet1", Parent=connector._book)
    connector._sink.OnSheetChange(sheet, SimpleNamespace(Address="$A$1"))
    assert connector.drain_events()[0]["address"] == "$A$1"
    connector.close()


class FakeConnector:
    def __init__(self, book):
        self.book = book

    def read_cell(self, ref, stop):
        return ref.workbook, ref.sheet, dict(address=ref.address, cell_type="number", value=1,
            has_formula=False, formula=None, is_error=False, value2_raw=None,
            display_text="", error_text=None)

    def workbook_identity(self):
        from pathlib import Path as P
        key = str(P(self.book).resolve()).casefold()
        return dict(workbook_key=key, instance="hwnd:1", stamp="1:1")

    def active_workbook_key(self):
        from pathlib import Path as P
        return str(P(self.book).resolve()).casefold()

    def active_instance(self):
        return "hwnd:1"

    def active_workbook_stamp(self):
        return "1:1"

    def active_sheet(self):
        return "Sheet1"

    def used_range(self):
        return "A1:B2"

    def last_change_at(self):
        return 0.0

    def drain_events(self):
        return []

    def drain_closing(self):
        return []

    def clear_events(self):
        pass

    def locate_target(self, target):
        return dict(locatable=True, kind=target["kind"], name=target["name"], source="uia",
                    geometry=dict(left=10, top=20, right=60, bottom=40))

    def close(self):
        pass

    def foreground(self):
        return True


class FakeModel:
    def status(self):
        return dict(state="TEST_TRANSPORT", verified_call=False, model="fake")

    def analyze(self, **kw):
        return dict(summary="测试输入", hint="测试输入", needs_clarification=False, question="",
            issues=None, steps=[dict(text="打开插入选项卡", target_kind="ribbon",
                                     target_name="插入", done_when="插入选项卡可见")])

    def respond(self, **kw):
        raise ModelUnavailable("not used", request_sent=False, code="X")

    def understand(self, **kw):
        raise ModelUnavailable("not used", request_sent=False, code="X")


def _run_worker(book):
    incoming = io.StringIO()
    outgoing = io.StringIO()

    def put(rid, op, params):
        incoming.write(json.dumps({"request_id": rid, "op": op, "params": params},
                                  ensure_ascii=False) + "\n")

    put("1", "BEGIN_INTENT", {"goal": "整理工作表", "workbook": book, "sheet": "Sheet1",
        "area": "A1:J20", "observe": True, "cloud": False, "persist": False})
    put("2", "SET_CLOUD", {"allow": True})
    put("3", "READ", {})
    put("4", "ANALYZE", {})
    put("5", "LOCATE_TARGET", {"kind": "ribbon", "name": "插入"})
    put("6", "CLOSE", {})
    incoming.seek(0)
    service = LocalTaskService(FakeConnector(book), model=FakeModel(), evidence_root=None)
    serve(service, incoming, outgoing)
    outgoing.seek(0)
    return [json.loads(line) for line in outgoing.read().splitlines() if line.strip()]


def test_real_worker_dispatch_carries_noncell_step_and_locate(tmp_path):
    book = str(tmp_path / "book.xlsx")
    responses = {r["request_id"]: r for r in _run_worker(book)}
    analyze = responses["4"]
    assert analyze["ok"] is True
    step = analyze["payload"]["steps"][0]
    assert step["target_kind"] == "ribbon" and step["target_name"] == "插入"
    assert step.get("target_address") is None
    locate = responses["5"]
    assert locate["ok"] is True
    assert locate["payload"]["locatable"] is True
    assert locate["payload"]["geometry"]["right"] > locate["payload"]["geometry"]["left"]
    assert responses["6"]["ok"] is True


@pytest.mark.parametrize(("formula", "value", "missing", "verified"), [
    ("=SUM(B2:B7)", 69800, None, True),
    ("=SUM(B2:B7)", 69800, "A7", False),
    ("=SUM(B2:B7)", 69800, "B7", False),
    ("=SUM(B2:B7)", 57000, None, False),
    ("=SUM(B3:B7)", 57800, None, False),
    ("=SUM(B2:B6)+12800", 69800, None, False),
])
def test_sales_replay_after_reread_requires_complete_monthly_total(
        tmp_path, monkeypatch, formula, value, missing, verified):
    book = str(tmp_path / "sales.xlsx")
    connector = FakeConnector(book)
    amounts = (12000, 9800, 13500, 11200, 10500, 12800)
    cells = {"A1": "月份", "B1": "销售额", "A8": "合计", "B8": 57000}
    for month, amount in enumerate(amounts, start=1):
        cells[f"A{month + 1}"] = f"{month}月"
        cells[f"B{month + 1}"] = amount
    corrected_cells = {**cells, "B8": value}
    if missing:
        del corrected_cells[missing]
    reads = 0

    def read_cell(ref, stop):
        nonlocal reads
        if ref.address == "A1":
            reads += 1
        revised = reads > 1
        value = (corrected_cells if revised else cells).get(ref.address)
        kind = "blank" if value is None else "text" if isinstance(value, str) else "number"
        total_formula = (formula if revised else "=SUM(B2:B6)") if ref.address == "B8" else None
        return ref.workbook, ref.sheet, dict(address=ref.address, cell_type=kind, value=value,
            has_formula=total_formula is not None, formula=total_formula, is_error=False, value2_raw=None,
            display_text="" if value is None else str(value), error_text=None)

    monkeypatch.setattr(connector, "read_cell", read_cell)
    monkeypatch.setattr(connector, "used_range", lambda: "A1:B8")
    requests = [
        ("BEGIN_INTENT", dict(goal="核对月度销售合计", workbook=book, sheet="Sheet1",
                              area="A1:B8", observe=True, cloud=True, persist=False)),
        ("READ", {}), ("ANALYZE", {}), ("READ", {}), ("ANALYZE", {}), ("CLOSE", {}),
    ]
    incoming = io.StringIO("".join(
        json.dumps(dict(request_id=str(index), op=op, params=params)) + "\n"
        for index, (op, params) in enumerate(requests)
    ))
    outgoing = io.StringIO()
    monkeypatch.setattr(worker, "_open_isolated_replay", lambda path, sheet: nullcontext(connector))
    with monkeypatch.context() as process:
        process.setattr(sys, "argv", ["worker", "--evidence-root", str(tmp_path), "--replay-analyze",
                                     "--replay-workbook", book, "--replay-sheet", "Sheet1"])
        process.setattr(sys, "stdin", incoming)
        process.setattr(sys, "stdout", outgoing)
        worker.main()

    responses = [json.loads(line) for line in outgoing.getvalue().splitlines()]
    assert len(responses) == len(requests) and all(reply["ok"] for reply in responses), responses
    before, after = responses[2]["payload"], responses[4]["payload"]
    assert {step["target_address"] for step in before["steps"]} == {"B8"}
    assert [issue["target_address"] for issue in before["issues"]] == ["B8"]
    assert after["analysis_source"] == "OFFLINE_TEST"
    assert after["task_completed"] is False
    if verified:
        assert after["steps"] == [] and after["issues"] == []
        assert "月度明细相符" in after["hint"]
    else:
        assert {step["target_address"] for step in after["steps"]} == {"B8"}
        assert "月度明细相符" not in after["hint"]
        if formula == "=SUM(B2:B7)":
            assert after["issues"] == []  # B8 itself is not omitted detail.


@pytest.mark.parametrize(("hresult", "expected_code"), [
    (-2147418111, "EXCEL_BUSY"),
    (-2147467259, "LOCAL_UNKNOWN"),
])
def test_worker_only_reports_busy_for_excel_call_rejection(hresult, expected_code):
    def rejected_read():
        error = OSError("COM error")
        error.hresult = hresult
        raise error

    incoming = io.StringIO(json.dumps({"request_id": "1", "op": "READ", "params": {}}) + "\n")
    outgoing = io.StringIO()
    serve(SimpleNamespace(read=rejected_read, close=lambda: None), incoming, outgoing)
    result = json.loads(outgoing.getvalue())
    assert result["ok"] is False
    assert result["code"] == expected_code
    assert result["request_sent"] is False


@pytest.mark.parametrize(("target", "hit", "allow_popup", "visible"), [
    (10, 10, False, True),   # Ribbon in its workbook window.
    (10, 30, False, False),  # A popup must still obscure the ribbon.
    (10, 30, True, True),    # Virtual menu item in an owned nested popup.
    (20, 20, True, True),    # Native dialog owned by the workbook window.
    (20, 30, True, False),   # A different popup covers that native dialog.
    (10, 90, True, False),   # Another application's window covers the target.
    (90, 90, True, False),   # Matching handles alone do not authorize another window.
    (10, 0, True, False),
])
def test_uia_visibility_checks_exact_excel_popup_ownership(target, hit, allow_popup, visible):
    owners = {30: 20, 20: 10}
    windows = SimpleNamespace(GetWindow=lambda hwnd, operation: owners.get(hwnd, 0))
    assert _uia_hit_matches(windows, 10, target, hit, allow_popup=allow_popup) is visible

def test_check_model_understand_valid_and_analyze_targets_noncell():
    """The dedicated check entry must reach advice/guidance without a real model:
    _CheckModel.understand must return a schema-valid understanding (not raise), and
    _CheckModel.analyze must target the ribbon '插入' step."""
    from local_authority_worker import _CheckModel
    from followme_local.model_client import Advice, TaskUnderstanding

    model = _CheckModel()
    understanding = TaskUnderstanding.model_validate(model.understand(goal="x"))
    assert understanding.understood is True

    advice = Advice.model_validate(model.analyze(task_instruction="x", authorized_snapshot_json=()),
                                   context={"allow_text_only_advice": False})
    assert advice.steps and advice.steps[0].target_kind == "ribbon"
    assert advice.steps[0].target_name == "插入"
