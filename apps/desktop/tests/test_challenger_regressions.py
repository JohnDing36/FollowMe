"""Adversarial & boundary regression tests authored by Gate 2 Challenger."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

import pytest

TOOLS_DIR = Path(__file__).resolve().parents[1] / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import local_authority_worker  # noqa: E402
from local_excel_connector import LocalExcelConnector  # noqa: E402
from followme_local import document_studio, universal_guide  # noqa: E402
from followme_local.habit_memory import HabitMemoryStore  # noqa: E402
from followme_local.model_client import OpenAICompatibleModel  # noqa: E402
from followme_local.model_port import DisconnectedModel, LocalRejection, ModelSettings, ModelUnavailable  # noqa: E402
from followme_local.privacy_gateway import LocalPrivacyGateway  # noqa: E402
from followme_local.service import LocalTaskService  # noqa: E402
from followme_local.tiered_router import ProtectedModelProxy, SimulatedMaaSModel  # noqa: E402
from followme_local.vision_perception import locate_with_vision  # noqa: E402


class _DummyReader:
    def probe(self):
        return {}

    def read_cell(self, ref, stop):
        raise NotImplementedError

    def close(self):
        pass


def test_privacy_gateway_overlapping_malformed_and_idempotency():
    gw = LocalPrivacyGateway()
    txt = "联系人：张三，手机 +86-13812345678，身份证 11010119900101123X，银行卡 6222 0210 0111 2223 333，金额 ¥-1,234.56万"
    masked, sess = gw.mask_text(txt)
    assert not gw.contains_raw_sensitive(masked, sess)
    assert sess.restore_text(masked) == txt

    # Token idempotency
    remasked, _ = gw.mask_text(masked, sess)
    assert remasked == masked

    # Malformed JSON workbook_context falls back cleanly to mask_text
    for bad in ("{bad json", "[1,2,3]", "{}"):
        out, _ = gw.mask_workbook_context(bad)
        assert out == bad


def test_observed_financial_amount_in_question_or_instruction_does_not_trip_leak_gate():
    proxy = ProtectedModelProxy(SimulatedMaaSModel())
    obs = (
        json.dumps({"evidence_id": "11111111-1111-1111-1111-111111111111", "address": "A1", "cell_type": "text", "value": "姓名", "formula": "", "is_error": False}),
        json.dumps({"evidence_id": "22222222-2222-2222-2222-222222222222", "address": "B1", "cell_type": "text", "value": "金额", "formula": "", "is_error": False}),
        json.dumps({"evidence_id": "33333333-3333-3333-3333-333333333333", "address": "A2", "cell_type": "text", "value": "张三", "formula": "", "is_error": False}),
        json.dumps({"evidence_id": "44444444-4444-4444-4444-444444444444", "address": "B2", "cell_type": "number", "value": 1234.5, "formula": "", "is_error": False}),
    )
    res = proxy.respond(
        task_instruction="核对表格",
        authorized_snapshot_json=obs,
        question="为什么张三的金额 1234.5 异常？",
    )
    assert "answer" in res

    # Also short integer value like 10 in a financial column must not false-positive on "前 10 行"
    obs_small = (
        json.dumps({"evidence_id": "11111111-1111-1111-1111-111111111111", "address": "B1", "cell_type": "text", "value": "金额", "formula": "", "is_error": False}),
        json.dumps({"evidence_id": "22222222-2222-2222-2222-222222222222", "address": "B2", "cell_type": "number", "value": 10, "formula": "", "is_error": False}),
    )
    res2 = proxy.analyze(task_instruction="请检查前 10 行数据", authorized_snapshot_json=obs_small)
    assert "summary" in res2


def test_habit_memory_sanitizes_forward_slash_traversal_and_unicode_pii(tmp_path):
    store = HabitMemoryStore(tmp_path)

    e1 = store.record("excel", "win_slash_path", "请核对 D:/Work/财务报表/工资单.xlsx 的合计公式")
    assert "D:/Work" not in e1["prevention_tip"]
    assert "工资单.xlsx" not in e1["prevention_tip"]

    e2 = store.record("excel", "traversal_path", "检查 ../../confidential/payroll.xlsx 的公式")
    assert "../../" not in e2["prevention_tip"]
    assert "payroll.xlsx" not in e2["prevention_tip"]

    e3 = store.record("excel", "fw_phone", "联系人手机 １３８１２３４５６７８ 请勿泄露")
    assert "１３８１２３４５６７８" not in e3["prevention_tip"]
    assert "13812345678" not in e3["prevention_tip"]


def test_habit_memory_sanitizes_fullwidth_currency_comma_and_id_x(tmp_path):
    store = HabitMemoryStore(tmp_path)

    e1 = store.record("excel", "fw_cny_comma", "注意核对 ￥１２，３４５．６７ 的金额")
    assert "345.67" not in e1["prevention_tip"]
    assert "12" not in e1["prevention_tip"]

    e2 = store.record("excel", "fw_usd_ascii", "注意核对 ＵＳＤ ５００００ 不要漏记")
    assert "50000" not in e2["prevention_tip"]

    e3 = store.record("excel", "fw_dollar_sign", "注意核对 ＄１２，３４５．６７ 不要漏记")
    assert "12" not in e3["prevention_tip"]
    assert "345.67" not in e3["prevention_tip"]

    e4 = store.record("excel", "fw_id_x", "请勿保存身份证 １１０１０１１９９００１０１１２３Ｘ 的记录")
    assert "11010119900101123" not in e4["prevention_tip"]
    assert "Ｘ" not in e4["prevention_tip"]
    assert "X" not in e4["prevention_tip"]


def test_universal_and_document_report_offline_simulation_source(tmp_path):
    sim_proxy = ProtectedModelProxy(SimulatedMaaSModel())
    win = {"hwnd": 100, "title": "合同.docx - WPS 文字", "process": "wps.exe", "category": "word"}
    ctrls = [{"name": "输出为 PDF", "control_type_zh": "按钮", "rect": [10, 10, 80, 40]}]

    u_plan = universal_guide.plan_universal_guidance("导出PDF", win, ctrls, model=sim_proxy, allow_cloud=True)
    u_ask = universal_guide.ask_universal("导出PDF", win, ctrls, "怎么导出？", model=sim_proxy, allow_cloud=True)
    assert u_plan["source"] == "OFFLINE_SIMULATION"
    assert u_ask["source"] == "OFFLINE_SIMULATION"

    doc_p = tmp_path / "sample.md"
    doc_p.write_text("# 标题\n正文内容\n", encoding="utf-8")
    d_rev = document_studio.review_document(str(doc_p), "检查结构", model=sim_proxy, allow_cloud=True)
    d_ask = document_studio.ask_document(str(doc_p), "检查结构", "有什么内容？", model=sim_proxy, allow_cloud=True)
    assert d_rev["source"] == "OFFLINE_SIMULATION"
    assert d_ask["source"] == "OFFLINE_SIMULATION"


def test_routing_mode_rapid_switching_preserves_base_model():
    svc = LocalTaskService(_DummyReader(), model=DisconnectedModel())
    for mode in ("auto", "simulate_offline", "edge_only", "force_fast", "force_strong", "auto"):
        res = local_authority_worker.dispatch(svc, "SET_ROUTING_MODE", {"mode": mode})
        assert res["mode"] == mode
        assert isinstance(svc._base_model, DisconnectedModel)

    with pytest.raises(LocalRejection) as exc_info:
        local_authority_worker.dispatch(svc, "SET_ROUTING_MODE", {"mode": "invalid_mode"})
    assert exc_info.value.code == "INVALID_REQUEST"


def test_vision_l2_consent_and_failing_http_never_fabricates_coords():
    svc = LocalTaskService(_DummyReader(), model=DisconnectedModel())
    for bad_confirmed in (False, "true", 1, None):
        with pytest.raises(LocalRejection) as exc_info:
            local_authority_worker.dispatch(
                svc,
                "VISION_LOCATE_L2",
                {"hwnd": 100, "goal": "找按钮", "confirmed": bad_confirmed, "allow_cloud": False},
            )
        assert exc_info.value.code == "VISION_CONSENT_REQUIRED"

    with pytest.raises(LocalRejection) as exc_info2:
        locate_with_vision(hwnd=-1, goal="找按钮", confirmed=True, allow_cloud=False)
    assert exc_info2.value.code == "NO_TARGET_WINDOW"

    def failing_sender(url, payload, headers, timeout):
        raise HTTPError(url, 502, "Bad Gateway", {}, None)

    settings = ModelSettings.from_mapping({
        "MAAS_BASE_URL": "https://example.invalid/v1",
        "MAAS_MODEL": "strong-m",
        "MAAS_API_KEY": "test-key-not-real",
    })
    live_proxy = ProtectedModelProxy(OpenAICompatibleModel(settings, sender=failing_sender))
    fake_capturer = lambda _hwnd: {
        "hwnd": 123,
        "title": "测试",
        "process": "et.exe",
        "rect": [0, 0, 800, 600],
        "png_b64": "AAAA",
    }
    with pytest.raises(ModelUnavailable) as exc_info3:
        locate_with_vision(
            hwnd=123,
            goal="导出",
            confirmed=True,
            allow_cloud=True,
            model=live_proxy,
            frame_capturer=fake_capturer,
        )
    assert exc_info3.value.code == "MODEL_HTTP_ERROR"


def test_wps_et_range_from_point_mismatch_fails_closed():
    class _ComObj:
        def __init__(self, key):
            self._oleobj_ = key

    class _Cell:
        def __init__(self, addr, sheet):
            self.Address = addr
            self.Parent = sheet
            self.Count = 1  # CountLarge intentionally omitted
            self.Left = 10.0
            self.Top = 10.0
            self.Width = 50.0
            self.Height = 20.0
            self.MergeCells = False
            self.EntireRow = SimpleNamespace(Hidden=False)
            self.EntireColumn = SimpleNamespace(Hidden=False)
            self.Value = 100
            self.Value2 = 100
            self.Text = "100"
            self.Formula = "100"
            self.HasFormula = False

    class _Sheet:
        def __init__(self, name, book):
            self.Name = name
            self.Parent = book
            self._oleobj_ = f"sheet:{name}"
            self._cells = {}

        def Range(self, addr):
            return self._cells[addr.replace("$", "").upper()]

    book = _ComObj("book1")
    book.FullName = r"C:\tmp\demo.xlsx"
    sheet = _Sheet("Sheet1", book)
    book.Worksheets = lambda _name: sheet
    c_a1 = _Cell("$A$1", sheet)
    c_b2 = _Cell("$B$2", sheet)
    sheet._cells["A1"] = c_a1
    sheet._cells["B2"] = c_b2

    pane = SimpleNamespace(
        PointsToScreenPixelsX=lambda x: 100 + int(x),
        PointsToScreenPixelsY=lambda y: 100 + int(y),
    )

    def _make_conn(rfp_fn):
        window = SimpleNamespace(
            Hwnd=999,
            View=1,
            Panes=SimpleNamespace(Count=1),
            FreezePanes=False,
            Zoom=100,
            ScrollRow=1,
            ScrollColumn=1,
            VisibleRange="VR",
            ActivePane=pane,
            RangeFromPoint=rfp_fn,
        )
        app = SimpleNamespace(
            Hwnd=999,
            ActiveWorkbook=book,
            ActiveSheet=sheet,
            ActiveWindow=window,
            Ready=True,
            CalculationState=0,
            EnableEvents=True,
            WorksheetFunction=SimpleNamespace(IsError=lambda _c: False),
            Intersect=lambda a, b: a,
        )
        conn = LocalExcelConnector()
        conn._com = SimpleNamespace(PumpWaitingMessages=lambda: None)
        conn._app = app
        conn._book = book
        conn._path = str(Path(book.FullName).resolve()).casefold()
        conn._app_kind = "wps_et"
        return conn

    stop = SimpleNamespace(is_set=lambda: False)
    ref = SimpleNamespace(workbook=book.FullName, sheet="Sheet1", address="A1")
    fake_user32 = SimpleNamespace(
        SetThreadDpiAwarenessContext=lambda _ctx: 1,
        GetDpiForWindow=lambda _hwnd: 96,
    )

    with patch("win32gui.GetAncestor", return_value=999), \
         patch("win32gui.IsIconic", return_value=False), \
         patch("win32gui.GetForegroundWindow", return_value=999), \
         patch("win32gui.GetWindowRect", return_value=(0, 0, 1920, 1080)), \
         patch("ctypes.WinDLL", return_value=fake_user32):
        # 1) AttributeError on RangeFromPoint falls back cleanly
        conn_attr = _make_conn(lambda _x, _y: (_ for _ in ()).throw(AttributeError("unsupported")))
        _, geom = conn_attr._locate_in_native_pixels(ref, stop, fake_user32)
        assert geom["visible"] is True

        # 2) RangeFromPoint returning wrong cell MUST fail closed, NOT silently fall back!
        conn_wrong = _make_conn(lambda _x, _y: c_b2)
        with pytest.raises(ValueError):
            conn_wrong._locate_in_native_pixels(ref, stop, fake_user32)
