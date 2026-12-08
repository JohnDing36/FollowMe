"""Comprehensive regression tests for all 15 teammate-reported bugs and 3 UX/AI guardian upgrades."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
import sys
import time
import zipfile

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "vendor/baseline/FollowMe/src"), str(ROOT / "tools")]

from followme_local.document_studio import ask_document, inspect_document
from followme_local.history import TaskHistoryStore
from followme_local.service import LocalTaskService
from followme_local.task_chains import TaskChainManager
from followme_local.tiered_router import SimulatedMaaSModel
from followme_local.universal_guide import (
    _expand_control_aliases,
    _local_rank_controls,
    _normalize_control_name,
    classify_foreground_scene,
)
from followme_local.wps_adapter import _build_writer_hints
from followme_shared.order_reconciliation import ORDER_HEADERS, REFUND_HEADERS, reconcile
from followme_ui.desktop_guardian import DesktopGuardian, classify_window_scene
from followme_ui.history import HistoryStore
from followme_ui.local_setup import TaskSetupWindow
from followme_ui.order_reconciliation import reconciliation_summary_text, reconciliation_text
from followme_ui.result_review import confirm_simple_total_omission
from local_excel_connector import LocalExcelConnector
from test_e19_follow_along import E19Client, finish, wait
from test_local_authority import FakeCells


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


class _ScopedWbReader:
    def __init__(self, book: str, *, used: str = "B2:J5"):
        self.book = book
        self.used = used
        self.values: dict[str, object] = {"J5": "OUTSIDE_SECRET"}
        self.events_ok = True
        self.saved_flag = True
        self.last_ev = 1.0
        self.closing: list[dict] = []

    def workbook_identity(self):
        return dict(workbook_key=str(Path(self.book).resolve()).casefold(), instance="hwnd:10", stamp="1:1")

    def active_workbook_key(self):
        return str(Path(self.book).resolve()).casefold()

    def active_instance(self):
        return "hwnd:10"

    def active_sheet(self):
        return "Sheet1"

    def used_range(self):
        return self.used

    def pump_once(self):
        pass

    def last_change_at(self):
        return self.last_ev

    def events_reliable(self, since=None):
        return self.events_ok

    def workbook_saved(self):
        return self.saved_flag

    def drain_closing(self):
        out = list(self.closing)
        self.closing.clear()
        return out

    def read_cell(self, ref, stop):
        val = self.values.get(ref.address, 10)
        ctype = "text" if isinstance(val, str) else "number"
        return ref.workbook, ref.sheet, dict(
            address=ref.address,
            cell_type=ctype,
            value=val,
            has_formula=False,
            formula=None,
            is_error=False,
            value2_raw=val,
            display_text=str(val),
            error_text=None,
        )

    def close(self):
        pass


# --- Bug 1: Explicit scope (B2:D4) must NOT widen to UsedRange or leak J5 into analysis ---
def test_bug01_explicit_task_range_never_reads_or_sends_outside_cells(tmp_path):
    book = str(tmp_path / "scope.xlsx")
    reader = _ScopedWbReader(book, used="B2:J5")
    captured_requests: list[tuple[str, ...]] = []

    class _InterceptModel:
        _skip_privacy_gateway = True

        def status(self):
            return {"state": "TEST_TRANSPORT", "verified_call": False}

        def analyze(self, **kw):
            captured_requests.append(kw["authorized_snapshot_json"])
            raise RuntimeError("intercepted locally")

    svc = LocalTaskService(reader, evidence_root=tmp_path, model=_InterceptModel())
    svc.begin_intent(goal="核对 B2:D4", workbook=book, sheet="Sheet1", area="B2:D4", observe=True, cloud=True)
    res = svc.read()
    addrs = [s["cells"][0]["ref"]["address"] for s in res["snapshots"]]
    assert len(addrs) == 9
    assert set(addrs) == {"B2", "C2", "D2", "B3", "C3", "D3", "B4", "C4", "D4"}
    assert "J5" not in addrs

    with pytest.raises(Exception):
        svc.analyze()
    assert len(captured_requests) == 1
    assert len(captured_requests[0]) == 9
    assert all("J5" not in item for item in captured_requests[0])


# --- Bug 2: Disabled Excel events / unsaved edits must block stale completion & archive ---
def test_bug02_stale_observation_cannot_complete_when_events_disabled_or_unsaved(tmp_path):
    book = str(tmp_path / "stale.xlsx")
    reader = _ScopedWbReader(book, used="B2:B2")
    reader.values["B2"] = 500
    svc = LocalTaskService(reader, evidence_root=tmp_path / "ev")
    svc.begin_intent(goal="核对 B2", workbook=book, sheet="Sheet1", area="B2:B2", observe=True, cloud=False)
    reader.closing.append(
        dict(kind="after_save", success=True, at=time.monotonic() + 0.001,
             workbook_key=reader.active_workbook_key(), instance="hwnd:10")
    )
    svc.read()
    acc = [dict(key="b2", source="目标", verify=dict(kind="value_equals", address="B2", expected=500))]

    # Baseline with reliable events and saved workbook completes cleanly
    assert svc.evaluate(acceptance=acc)["status"] == "completed"

    # Now disable Excel events and change B2 -> 200 (unsaved) without re-reading
    reader.events_ok = False
    reader.saved_flag = False
    reader.values["B2"] = 200
    ev = svc.evaluate(acceptance=acc)
    assert ev["status"] == "pending_confirm" and ev["met"] is False
    archived = svc.archive()
    assert archived["status"] == "pending_confirm"

    # Even if events stay off while saved_flag is True, unreliable events still block completion
    reader.saved_flag = True
    assert svc.evaluate(acceptance=acc)["status"] == "pending_confirm"


# --- Bug 3: Excel float arithmetic tail (0.30 - 0.20) must NOT fail 2-decimal validation ---
def test_bug03_order_reconciliation_tolerates_ieee754_float_tail_and_rejects_true_3_decimals():
    obs = {}
    for r, vals in enumerate([ORDER_HEADERS, ("E01", "2026-11-01", "华东", "已完成", 0.30 - 0.20)], 5):
        for c, v in zip("BCDEF", vals):
            obs[f"{c}{r}"] = {"value": v}
    for r, vals in enumerate([REFUND_HEADERS, ("R01", "E01", "2026-11-02", "成功", 0.0)], 15):
        for c, v in zip("BCDEF", vals):
            obs[f"{c}{r}"] = {"value": v}
    obs["I5"] = {"value": 0.10}
    res = reconcile(obs, orders="B5:F6", refunds="B15:F16", old_total="I5", month="2026-11", region="华东")
    assert res["confirmed"] == 10 and res["delta"] == 0

    obs["F6"] = {"value": 0.105}
    with pytest.raises(ValueError, match="超过两位小数"):
        reconcile(obs, orders="B5:F6", refunds="B15:F16", old_total="I5", month="2026-11", region="华东")


# --- Bug 4: Refund earlier than order date must NOT deduct from confirmed net & must flag review ---
def test_bug04_early_refund_before_order_date_excluded_and_flagged_for_review():
    obs = {}
    for r, vals in enumerate([ORDER_HEADERS, ("E01", "2026-11-15", "华东", "已完成", 1000)], 5):
        for c, v in zip("BCDEF", vals):
            obs[f"{c}{r}"] = {"value": v}
    for r, vals in enumerate([REFUND_HEADERS, ("R01", "E01", "2026-11-05", "成功", 200)], 15):
        for c, v in zip("BCDEF", vals):
            obs[f"{c}{r}"] = {"value": v}
    obs["I5"] = {
        "value": 800,
        "formula": '=SUMIFS(F6:F6,D6:D6,"华东",C6:C6,">="&DATE(2026,11,1),C6:C6,"<"&DATE(2026,12,1))-SUM(F16:F16)',
    }
    res = reconcile(obs, orders="B5:F6", refunds="B15:F16", old_total="I5", month="2026-11", region="华东")
    assert res["confirmed"] == 100000  # 1000.00, early refund NOT deducted
    assert res["delta"] == 20000
    assert res["baseline_verified"] is True
    assert any("早于下单日期" in label for label, _, _ in res["adjustments"])
    assert res["review_notes"] and any("R01" in n and "早于订单 E01" in n for n in res["review_notes"])
    assert "待复核提示" in reconciliation_summary_text(res)
    assert "待复核提示" in reconciliation_text(res)


# --- Bug 5: SUM(B2:B6)/ROWS(B2:B6) average must NOT trigger false total-omission alert ---
def test_bug05_sum_div_rows_average_not_flagged_as_total_omission():
    def _mk(formula: str, label: str = "1-5月均值"):
        rows = [
            ("A1", "text", "月份", None), ("B1", "text", "销售额", None),
            ("A2", "text", "1月", None), ("B2", "number", 100, None),
            ("A3", "text", "2月", None), ("B3", "number", 200, None),
            ("A4", "text", "3月", None), ("B4", "number", 300, None),
            ("A5", "text", "4月", None), ("B5", "number", 400, None),
            ("A6", "text", "5月", None), ("B6", "number", 500, None),
            ("A7", "text", "6月", None), ("B7", "number", 600, None),
            ("A8", "text", label, None), ("B8", "number", 300, formula),
        ]
        return [dict(address=a, cell_type=t, value=v, formula=f, is_error=False, error_text=None) for a, t, v, f in rows]

    assert confirm_simple_total_omission("B8", _mk("=AVERAGE(B2:B6)")) is None
    assert confirm_simple_total_omission("B8", _mk("=SUM(B2:B6)/ROWS(B2:B6)")) is None
    assert confirm_simple_total_omission("B8", _mk("=SUM(B2:B6)/ROWS(B2:B6)", label="合计")) is None
    # True pure SUM omission still confirmed!
    true_omit = confirm_simple_total_omission("B8", _mk("=SUM(B2:B6)", label="合计"))
    assert true_omit is not None and true_omit["uncovered"] == ["B7"]


# --- Bug 6: Excel event sink uses WithEvents + explicit OnSheetActivate/OnSheetDeactivate ---
def test_bug06_connector_registers_with_events_and_handles_sheet_switch_cleanly(tmp_path, monkeypatch):
    win32_client = pytest.importorskip("win32com.client")
    closed = []

    def fake_with_events(app_obj, sink_cls):
        inst = object.__new__(sink_cls)
        sink_cls.__init__(inst)
        inst.close = lambda: closed.append(True)
        return inst

    monkeypatch.setattr(win32_client, "WithEvents", fake_with_events)
    conn = LocalExcelConnector()
    conn._app = SimpleNamespace(Hwnd=202, EnableEvents=True, Ready=True)
    conn._book = SimpleNamespace(FullName=str(tmp_path / "b.xlsx"), _oleobj_=object(), Saved=True)
    conn._path = str((tmp_path / "b.xlsx").resolve()).casefold()
    conn._register_events()
    assert conn._sink is not None
    # Calling OnSheetDeactivate & OnSheetActivate raises zero exceptions
    conn._sink.OnSheetDeactivate(SimpleNamespace(Name="Sheet1"))
    conn._sink.OnSheetActivate(SimpleNamespace(Name="Sheet2"))
    conn.close()
    assert closed == [True]


# --- Bug 7: WPS "输出为 PDF" (with space/accelerators & popup menu) recognized & matched ---
def test_bug07_wps_export_pdf_normalized_matching_and_hints():
    assert _normalize_control_name("输出为 PDF") == "输出为pdf"
    assert _normalize_control_name("输出为 PDF(&F)...") == "输出为pdf"
    aliases = _expand_control_aliases("导出为PDF")
    assert "输出为pdf" in aliases

    controls = [
        {"name": "输出为 PDF", "control_type": "MenuItem", "control_type_zh": "菜单项", "rect": [20, 120, 180, 152]},
    ]
    ranked = _local_rank_controls("帮我导出为PDF", controls)
    assert ranked and ranked[0]["name"] == "输出为 PDF"

    hints = _build_writer_hints(controls, {"com_available": False})
    assert any(h["target_control"] == "输出为 PDF" for h in hints)


# --- Bug 8: All 3 steps skipped in cross-app chain must NOT display "已完成全部 3 步" ---
def test_bug08_all_skipped_chain_reports_skipped_not_completed(app, tmp_path):
    mgr = TaskChainManager()
    mgr.create_chain(template="excel_word_browser")
    mgr.skip()
    mgr.skip()
    done = mgr.skip()
    assert done["status"] == "skipped"
    assert done["completed_count"] == 0 and done["skipped_count"] == 3

    svc = LocalTaskService(FakeCells(), evidence_root=tmp_path)
    win = TaskSetupWindow(E19Client(svc, tmp_path / "b.xlsx"), tmp_path)
    win.show()
    try:
        wait(lambda: not win._busy)
        win.show_floating(compact=False)
        win._floating.set_chain(done)
        txt = win._floating.chain_status_label.text()
        assert "已完成全部" not in txt
        assert "已跳过全部 3 步" in txt
    finally:
        finish(win)


# --- Bug 9: Numeric updated_at record must NOT break entire history listing ---
def test_bug09_numeric_updated_at_record_isolated_at_schema_boundary(tmp_path):
    store = TaskHistoryStore(tmp_path / "loc_hist")
    good = store.archive(dict(goal="正常任务", workbook_key="a.xlsx", sheet="S1", status="completed"))
    (tmp_path / "loc_hist" / "bad.json").write_text(
        json.dumps(dict(record_id="bad", goal="坏记录", updated_at=1700000000)),
        encoding="utf-8",
    )
    listed = store.list()
    assert len(listed) == 1 and listed[0]["record_id"] == good["record_id"]
    with pytest.raises(ValueError):
        store.load("bad")

    ui_store = HistoryStore(tmp_path, directory=tmp_path / "ui_hist")
    ui_good = ui_store.save(dict(goal="正常UI任务", workbook="a.xlsx", sheet="S1", status="completed"))
    (tmp_path / "ui_hist" / "bad.json").write_text(
        json.dumps(dict(id="bad", goal="坏记录", workbook="a.xlsx", sheet="S1",
                        requirements=[], progress=[], issues=[], status="completed",
                        created_at="2026-01-01", updated_at=12345)),
        encoding="utf-8",
    )
    ui_listed = ui_store.list()
    assert len(ui_listed) == 1 and ui_listed[0]["id"] == ui_good["id"]


# --- Bugs 10-15: Document Studio fixes ---
def test_bug10_table_only_docx_reads_table_text_and_todos(tmp_path):
    p = tmp_path / "table_only.docx"
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body><w:tbl><w:tr><w:tc><w:p><w:r><w:t>项目名称</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>TODO 待补充预算</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>"
    )
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("word/document.xml", xml)
    res = inspect_document(p)
    assert not any("文档正文为空" in f["issue"] for f in res["findings"])
    assert any("占位符" in f["issue"] and "表格 1 第 1 行" in f["location"] for f in res["findings"])
    assert "TODO 待补充预算" in res["preview"]


def test_bug11_local_full_text_search_finds_paragraphs_beyond_25(tmp_path):
    p = tmp_path / "long.docx"
    ps = [f"<w:p><w:r><w:t>段落{i} UNIQUE_TOKEN_{i}</w:t></w:r></w:p>" for i in range(1, 35)]
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(ps)}</w:body></w:document>"
    )
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("word/document.xml", xml)
    for idx in (1, 26, 30):
        ans = ask_document(p, "查找", f"UNIQUE_TOKEN_{idx}", allow_cloud=False)
        assert "本地全文检索命中" in ans["answer"]
        assert f"第 {idx} 段" in ans["answer"]


def test_bug12_utf16_chinese_txt_reads_cleanly_and_detects_todos(tmp_path):
    p = tmp_path / "utf16.txt"
    p.write_bytes("中文方案说明\nTODO 待补充测试数据\n".encode("utf-16"))
    res = inspect_document(p)
    assert "中文方案说明" in res["preview"]
    assert any("待办" in f["issue"] for f in res["findings"])

    p_nobom = tmp_path / "utf16le_nobom.txt"
    p_nobom.write_bytes("无BOM中文标题\nFIXME 修复校验\n".encode("utf-16-le"))
    res2 = inspect_document(p_nobom)
    assert "无BOM中文标题" in res2["preview"]
    assert any("待办" in f["issue"] for f in res2["findings"])


def test_bug13_json_review_flags_nan_and_duplicate_keys(tmp_path):
    p = tmp_path / "issues.json"
    p.write_text('{"a": 1, "a": 2, "score": NaN}', encoding="utf-8")
    res = inspect_document(p)
    assert any("NaN" in f["issue"] for f in res["findings"])
    assert any("重复字段" in f["issue"] and "a" in f["issue"] for f in res["findings"])
    assert '"a": 1' in res["preview"]


def test_bug14_pptx_follows_presentation_slide_order_after_swap(tmp_path):
    p = tmp_path / "swapped.pptx"
    pres = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
        ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<p:sldIdLst><p:sldId id="257" r:id="rId2"/><p:sldId id="256" r:id="rId1"/></p:sldIdLst>'
        "</p:presentation>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide2.xml"/>'
        "</Relationships>"
    )
    s1 = '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:cSld><p:spTree><a:t>实际第2页 TODO 待完善</a:t></p:spTree></p:cSld></p:sld>'
    s2 = '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:cSld><p:spTree><a:t>实际第1页 封面</a:t></p:spTree></p:cSld></p:sld>'
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("ppt/presentation.xml", pres)
        zf.writestr("ppt/_rels/presentation.xml.rels", rels)
        zf.writestr("ppt/slides/slide1.xml", s1)
        zf.writestr("ppt/slides/slide2.xml", s2)
    res = inspect_document(p)
    assert res["outline"][0].startswith("第 1 页 · 实际第1页")
    todo_locs = [f["location"] for f in res["findings"] if "占位符" in f["issue"]]
    assert todo_locs == ["第 2 页"]


def test_bug15_csv_reports_physical_line_number_after_quoted_newline(tmp_path):
    p = tmp_path / "multiline.csv"
    p.write_text('col1,col2\n"lineA\nlineB",1\nonly_one_col\n', encoding="utf-8")
    res = inspect_document(p)
    ragged = [f for f in res["findings"] if "列数与表头不一致" in f["issue"]]
    assert ragged and ragged[0]["location"] == "第 4 行等"
    assert "[4]" in ragged[0]["detail"]


# --- User UX Upgrades: U1 (AI/structural Work vs Leisure), U2 (no auto-jump), U3 (Tool flag) ---
def test_u1_guardian_suppresses_leisure_fullscreen_and_repeated_idle_nagging():
    # 1. Douyin / Bilibili / Fullscreen / Ambiguous browser tab stay silent
    g = DesktopGuardian(enabled=True, idle_threshold=30)
    for win in (
        dict(hwnd=1, title="抖音-记录美好生活 - Microsoft Edge", process="msedge.exe", category="browser", category_label="浏览器"),
        dict(hwnd=2, title="哔哩哔哩 (゜-゜)つロ - Chrome", process="chrome.exe", category="browser", category_label="浏览器"),
        dict(hwnd=3, title="任意全屏视频或游戏", process="player.exe", category="app", category_label="桌面应用", is_fullscreen=True),
        dict(hwnd=4, title="随便逛逛网页 - Edge", process="msedge.exe", category="browser", category_label="浏览器"),
    ):
        pop = g.ingest_foreground(
            dict(is_self=False, is_desktop=False, idle_seconds=45.0, window=win, error_signal=None, quick_controls=[]),
            now=100.0,
        )
        assert pop is None, f"Should stay silent for {win['title']}"

    # 2. AI semantic scene classifier via SimulatedMaaSModel classifies ambiguous browser tabs
    sim = SimulatedMaaSModel()
    ai_work = classify_foreground_scene(
        dict(hwnd=5, title="季度财务审核系统 - Edge", process="msedge.exe", category="browser", category_label="浏览器"),
        [{"name": "提交审批"}],
        model=sim,
        allow_cloud=True,
    )
    assert ai_work["scene"] == "work" and ai_work["should_bubble"] is True
    ai_leisure = classify_foreground_scene(
        dict(hwnd=6, title="热门直播间排行 - Edge", process="msedge.exe", category="browser", category_label="浏览器"),
        [],
        model=sim,
        allow_cloud=True,
    )
    assert ai_leisure["scene"] == "leisure" and ai_leisure["should_bubble"] is False

    # 3. Same idle episode on a real work window fires ONCE only (even without manual dismiss!)
    work_win = dict(hwnd=7, title="销售表.xlsx - Excel", process="excel.exe", category="excel", category_label="Excel 表格")
    pop1 = g.ingest_foreground(
        dict(is_self=False, is_desktop=False, idle_seconds=35.0, window=work_win, error_signal=None, quick_controls=[]),
        now=200.0,
    )
    assert pop1 is not None and pop1["kind"] == "idle"
    # Whisper auto-hides after 9.5s without dismiss(); next poll at t=220s MUST NOT nag again!
    pop2 = g.ingest_foreground(
        dict(is_self=False, is_desktop=False, idle_seconds=55.0, window=work_win, error_signal=None, quick_controls=[]),
        now=220.0,
    )
    assert pop2 is None

    # 4. Muting window suppresses future idle popups even after activity reset
    g.mute_window(7)
    g.ingest_foreground(dict(is_self=False, is_desktop=False, idle_seconds=0.5, window=work_win, error_signal=None, quick_controls=[]), now=225.0)
    assert g.ingest_foreground(dict(is_self=False, is_desktop=False, idle_seconds=40.0, window=work_win, error_signal=None, quick_controls=[]), now=270.0) is None


def test_u2_u3_background_read_preserves_active_tab_and_floating_uses_tool_flag(app, tmp_path):
    wb = tmp_path / "sales.xlsx"
    svc = LocalTaskService(FakeCells(), evidence_root=tmp_path)
    svc.begin_intent(goal="核对销售表", workbook=str(wb), sheet="Sheet1", area="B2:B5", observe=True, cloud=False)
    win = TaskSetupWindow(E19Client(svc, wb), tmp_path)
    win.show()
    try:
        wait(lambda: not win._busy)
        win.e18_show_page("current")
        win._e19_follow = True
        win._observe_timer.setInterval(60_000)
        win.buttons["read"].click()
        wait(lambda: not win._busy and win._current_observation_ready())

        # User switches to AI建议 -> background auto-read MUST keep AI建议 active!
        win.analysis_tabs.setCurrentWidget(win.ai_panel)
        win._observe_now()
        wait(lambda: not win._background_read)
        assert win.analysis_tabs.currentWidget() is win.ai_panel

        # User runs 结果复核 -> unchanged background auto-read MUST keep 结果复核 tab & text!
        win.buttons["review_result"].click()
        wait(lambda: bool(win.review_panel.toPlainText()))
        review_before = win.review_panel.toPlainText()
        win._observe_now()
        wait(lambda: not win._background_read)
        assert win.analysis_tabs.currentWidget() is win.review_panel
        assert win.review_panel.toPlainText() == review_before

        # Floating corner companion uses Tool flag so it never creates a duplicate taskbar button
        win.show_floating(compact=True)
        assert bool(win._floating.windowFlags() & Qt.WindowType.Tool)
    finally:
        finish(win)
