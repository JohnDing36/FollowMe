"""Adversarial launch-readiness & edge-case regression tests for FollowMe v2."""
from __future__ import annotations

from concurrent.futures import Future
import json
from pathlib import Path
import time
import zipfile

import pytest
from PySide6.QtCore import QRect, QTimer
from PySide6.QtWidgets import QApplication

from followme_local import document_studio as ds
from followme_local.history import TaskHistoryStore
from followme_local import universal_guide as ug
from followme_shared.order_reconciliation import _cents
from followme_ui.desktop_guardian import DesktopGuardian
from followme_ui.history import HistoryStore
from followme_ui.local_setup import TaskSetupWindow
from followme_ui.result_review import confirm_simple_total_omission


class _StubClient:
    defer = True

    def request(self, op, params=None):
        f = Future()
        if op == "STATE":
            f.set_result({
                "state": "NO_TASK",
                "excel_allowed": False,
                "cloud_allowed": False,
                "model_status": "NOT_CONFIGURED",
            })
        else:
            f.set_result({})
        return f

    def close(self):
        f = Future()
        f.set_result({"state": "CLOSED", "reader_cleanup": "CONFIRMED"})
        return f

    def shutdown(self):
        return None


def test_a01_tray_quit_from_hidden_window_exits_event_loop_cleanly(tmp_path):
    """Closing main window to tray then invoking quit_application() must exit app.exec() cleanly (no zombie)."""
    app = QApplication.instance() or QApplication([])
    win = TaskSetupWindow(_StubClient(), tmp_path)
    win.enable_desktop_mode()
    win.show()
    app.processEvents()

    # Clicking X hides main window into tray + corner micro-dock
    win.close()
    deadline = time.monotonic() + 0.6
    while time.monotonic() < deadline and win.isVisible():
        app.processEvents()
        time.sleep(0.02)
    assert not win.isVisible()

    # Quitting from tray while main window is hidden must exit app.exec() with rc=0
    QTimer.singleShot(50, win.quit_application)
    watchdog = QTimer()
    watchdog.setSingleShot(True)
    watchdog.timeout.connect(lambda: app.exit(99))
    watchdog.start(2000)
    try:
        rc = app.exec()
    finally:
        watchdog.stop()
    assert rc == 0


def test_a02_guardian_overlay_maps_physical_dpi_and_resets_timer(monkeypatch, tmp_path):
    """_highlight_guardian_rect must map physical pixels using DPI ratio and reuse a resettable timer."""
    app = QApplication.instance() or QApplication([])
    win = TaskSetupWindow(_StubClient(), tmp_path)

    class _FakeScreen:
        def geometry(self):
            return QRect(0, 0, 1280, 720)

        def devicePixelRatio(self):
            return 1.5

    fake_screen = _FakeScreen()
    from PySide6.QtGui import QGuiApplication

    monkeypatch.setattr(QGuiApplication, "screens", staticmethod(lambda: [fake_screen]))
    monkeypatch.setattr(QGuiApplication, "primaryScreen", staticmethod(lambda: fake_screen))

    captured = {}

    class _FakeOverlay:
        def present(self, rect, caption, geo, *, breathing=False):
            captured["rect"] = rect
            captured["caption"] = caption
            captured["geo"] = geo
            captured["breathing"] = breathing

        def hide(self):
            pass

        def deleteLater(self):
            pass

    win._guardian_overlay = _FakeOverlay()
    assert win._highlight_guardian_rect([1500, 900, 1725, 960], "步骤 1") is True
    # 1500/1.5=1000, 900/1.5=600, 225/1.5=150, 60/1.5=40
    assert captured["rect"] == QRect(1000, 600, 150, 40)
    assert captured["geo"] == QRect(0, 0, 1280, 720)
    assert win._guardian_overlay_timer.isActive()
    win._stop_guardian_overlay()
    assert not win._guardian_overlay_timer.isActive()
    win._force_quit = True
    win._closed = True
    win.close()
    app.processEvents()


def test_a03_guardian_suppresses_errors_on_leisure_chat_muted_and_title_tick_and_dismiss_click():
    g = DesktopGuardian(enabled=True, idle_threshold=30)

    # 1. Non-dialog error text inside Bilibili / WeChat must NOT fire error popup
    bilibili_err = {
        "is_self": False, "is_desktop": False, "idle_seconds": 5.0,
        "window": {"hwnd": 1001, "title": "Python 报错排查教程 - 哔哩哔哩", "process": "msedge.exe",
                   "category": "browser", "category_label": "浏览器", "is_fullscreen": False, "is_dialog": False},
        "quick_controls": [{"name": "发弹幕"}, {"name": "点赞"}],
        "error_signal": {"key": "1001:程序报错", "title": "异常提示", "message": "程序报错怎么办"},
    }
    assert g.ingest_foreground(bilibili_err, now=100.0) is None

    wechat_err = {
        "is_self": False, "is_desktop": False, "idle_seconds": 2.0,
        "window": {"hwnd": 1002, "title": "微信", "process": "weixin.exe",
                   "category": "chat", "category_label": "微信", "is_fullscreen": False, "is_dialog": False},
        "quick_controls": [],
        "error_signal": {"key": "1002:你那边报错了", "title": "异常提示", "message": "你那边报错了"},
    }
    assert g.ingest_foreground(wechat_err, now=110.0) is None

    # 2. Muted window suppresses BOTH idle and error signals
    g.mute_window(1003)
    muted_err = {
        "is_self": False, "is_desktop": False, "idle_seconds": 2.0,
        "window": {"hwnd": 1003, "title": "销售表.xlsx - Excel", "process": "excel.exe",
                   "category": "excel", "category_label": "Excel 表格", "is_fullscreen": False, "is_dialog": False},
        "quick_controls": [],
        "error_signal": {"key": "1003:err", "title": "异常", "message": "公式错误"},
    }
    assert g.ingest_foreground(muted_err, now=120.0) is None

    # 3. Dynamic work window title updates while idle must NOT re-trigger idle popup
    g2 = DesktopGuardian(enabled=True, idle_threshold=30)
    p1 = {"is_self": False, "is_desktop": False, "idle_seconds": 35.0,
          "window": {"hwnd": 2001, "title": "(1) 审批系统 - Edge", "process": "msedge.exe",
                     "category": "browser", "category_label": "浏览器", "is_fullscreen": False},
          "quick_controls": [], "error_signal": None}
    p2 = {"is_self": False, "is_desktop": False, "idle_seconds": 45.0,
          "window": {"hwnd": 2001, "title": "(2) 审批系统 - Edge", "process": "msedge.exe",
                     "category": "browser", "category_label": "浏览器", "is_fullscreen": False},
          "quick_controls": [], "error_signal": None}
    assert g2.ingest_foreground(p1, now=200.0) is not None
    assert g2.ingest_foreground(p2, now=210.0) is None

    # 4. Clicking X on an idle popup resets OS idle momentarily (<5s after dismiss); must NOT immediately re-arm
    g3 = DesktopGuardian(enabled=True, idle_threshold=30)
    excel_win = {"hwnd": 3001, "title": "销售表.xlsx - Excel", "process": "excel.exe",
                 "category": "excel", "category_label": "Excel 表格", "is_fullscreen": False}
    pop_a = g3.ingest_foreground({"is_self": False, "is_desktop": False, "idle_seconds": 32.0,
                                  "window": excel_win, "quick_controls": [], "error_signal": None}, now=300.0)
    assert pop_a is not None
    g3.dismiss(pop_a["key"], now=301.0)
    g3.ingest_foreground({"is_self": False, "is_desktop": False, "idle_seconds": 0.2,
                          "window": excel_win, "quick_controls": [], "error_signal": None}, now=302.0)
    assert g3.ingest_foreground({"is_self": False, "is_desktop": False, "idle_seconds": 35.0,
                                 "window": excel_win, "quick_controls": [], "error_signal": None}, now=337.0) is None


def test_a04_locate_window_control_strict_aliases_and_no_1char_false_match(monkeypatch):
    aliases = ug._expand_control_aliases("输出为 PDF")
    assert "导出为pdf" in aliases
    assert "文件" not in aliases
    assert "file" not in aliases
    assert "打印" not in aliases

    class _FakeFound:
        Length = 0

    class _FakeRoot:
        def FindAll(self, *_):
            return _FakeFound()

    class _FakeUIA:
        UIA_NamePropertyId = 30005
        TreeScope_Descendants = 4

        def CreatePropertyCondition(self, *_):
            return object()

        def ElementFromHandle(self, *_):
            return _FakeRoot()

    monkeypatch.setattr(ug, "_get_uia", lambda: (_FakeUIA, _FakeUIA()))
    monkeypatch.setattr(ug, "_same_pid_popup_hwnds", lambda h: [])
    monkeypatch.setattr(
        ug,
        "inspect_window_controls",
        lambda h, **kw: {
            "window": {"hwnd": h, "title": "报告.docx - WPS 文字"},
            "controls": [
                {"name": "文件", "control_type": "MenuItem", "control_type_zh": "菜单项",
                 "rect": [10, 10, 60, 35], "source_hwnd": h},
                {"name": "F", "control_type": "Button", "control_type_zh": "按钮",
                 "rect": [70, 10, 90, 35], "source_hwnd": h},
            ],
        },
    )
    import win32gui

    monkeypatch.setattr(win32gui, "IsWindow", lambda h: True)
    monkeypatch.setattr(win32gui, "IsIconic", lambda h: False)
    res = ug.locate_window_control(99999, "输出为 PDF")
    assert res["locatable"] is False


def test_a05_document_studio_corrupt_zipbomb_sdt_and_cloud_deep_retrieval(tmp_path):
    # 1. Corrupt non-zip .docx raises clean ValueError
    corrupt = tmp_path / "corrupt.docx"
    corrupt.write_bytes(b"not a zip file")
    with pytest.raises(ValueError, match="损坏|密码|无法读取"):
        ds.inspect_document(str(corrupt))

    # 2. Zip-bomb .docx (>16MB uncompressed XML in tiny zip) blocked cleanly
    bomb = tmp_path / "bomb.docx"
    with zipfile.ZipFile(bomb, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        xml = (
            b"<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'>"
            b"<w:body><w:p><w:r><w:t>" + (b"A" * (20 * 1024 * 1024)) + b"</w:t></w:r></w:p></w:body></w:document>"
        )
        zf.writestr("word/document.xml", xml)
    with pytest.raises(ValueError, match="安全上限"):
        ds.inspect_document(str(bomb))

    # 3. Word <w:sdt><w:sdtContent> content controls are extracted cleanly
    sdt_docx = tmp_path / "template_sdt.docx"
    sdt_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <w:body>
        <w:sdt><w:sdtContent>
          <w:p><w:r><w:t>华为ICT大赛申报书封面 TODO 待补充团队名</w:t></w:r></w:p>
          <w:tbl><w:tr><w:tc><w:p><w:r><w:t>关键指标待确认</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
        </w:sdtContent></w:sdt>
      </w:body>
    </w:document>"""
    with zipfile.ZipFile(sdt_docx, "w") as zf:
        zf.writestr("word/document.xml", sdt_xml.encode("utf-8"))
    doc_sdt = ds.inspect_document(str(sdt_docx))
    assert "华为ICT大赛" in doc_sdt["preview"]
    assert "关键指标待确认" in doc_sdt["preview"]
    assert not any("正文为空" in f["issue"] for f in doc_sdt["findings"])

    # 4. ask_document with allow_cloud=True includes matched deep paragraph (para 30) in payload
    long_docx = tmp_path / "long30.docx"
    paras = [
        f"<w:p><w:r><w:t>第{i}段常规正文内容，确保超过2800字符截断上限。" + ("测试数据" * 28) + "</w:t></w:r></w:p>"
        for i in range(1, 30)
    ]
    paras.append("<w:p><w:r><w:t>第30段核心机密代号：ALPINE-9921-VERIFY。</w:t></w:r></w:p>")
    xml30 = (
        "<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'>"
        "<w:body>" + "".join(paras) + "</w:body></w:document>"
    )
    with zipfile.ZipFile(long_docx, "w") as zf:
        zf.writestr("word/document.xml", xml30.encode("utf-8"))

    captured = {}

    class _CaptureModel:
        def send_tiered(self, sys_p, user_p, max_t, task_kind=""):
            captured["body"] = user_p
            return json.dumps({
                "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "第30段提到了 ALPINE-9921-VERIFY"}}]
            }, ensure_ascii=False).encode("utf-8")

    ans = ds.ask_document(str(long_docx), "核查", "ALPINE-9921-VERIFY", model=_CaptureModel(), allow_cloud=True)
    assert "ALPINE-9921-VERIFY" in captured["body"]
    assert "第 30 段" in captured["body"]
    assert "ALPINE-9921-VERIFY" in ans["answer"]


def test_a06_history_stores_block_path_traversal_and_invalid_schemas(tmp_path):
    outside = tmp_path / "secret.json"
    outside.write_text(
        json.dumps({
            "record_id": "../secret", "id": "../secret", "goal": "LEAKED",
            "workbook": "x", "workbook_key": "x", "sheet": "s",
            "requirements": [], "progress": [], "progress_state": [],
            "issues": [], "issues_summary": [], "status": "completed",
            "created_at": "2026-01-01", "updated_at": "2026-01-01",
        }),
        encoding="utf-8",
    )
    hist_dir = tmp_path / "sub"
    hist_dir.mkdir()
    local_store = TaskHistoryStore(hist_dir)
    ui_store = HistoryStore(tmp_path, directory=hist_dir)

    with pytest.raises(ValueError):
        local_store.load("../secret")
    with pytest.raises(ValueError):
        ui_store.load("../secret")
    with pytest.raises(ValueError):
        local_store.archive({
            "record_id": "../pwned", "goal": "g", "status": "completed",
            "workbook_key": "k", "sheet": "s",
        })
    with pytest.raises(ValueError):
        ui_store.save({
            "id": "../pwned", "goal": "g", "workbook": "w", "sheet": "s",
            "status": "completed",
        })

    (hist_dir / "bad_types.json").write_text(
        json.dumps({
            "record_id": "bad_types", "goal": "g", "updated_at": "2026-01-01",
            "workbook_key": 12345, "sheet": None, "status": "BOGUS", "requirements": "not_a_list",
        }),
        encoding="utf-8",
    )
    assert not any(r.get("record_id") == "bad_types" for r in local_store.list())

    (hist_dir / "broken.json").write_text("{broken json", encoding="utf-8")
    with pytest.raises(ValueError):
        ui_store.load("broken")


def test_a07_cents_handles_large_float64_cancellation_and_result_review_handles_lowercase_sum():
    assert _cents(1000000.30 - 1000000.20, "E2") == 10
    assert _cents(0.30 - 0.20, "E3") == 10
    with pytest.raises(ValueError, match="超过两位小数"):
        _cents(1000.001, "E4")
    with pytest.raises(ValueError, match="超过两位小数"):
        _cents(0.1001, "E5")

    cells = [
        {"address": "A2", "cell_type": "text", "value": "1月"}, {"address": "B2", "cell_type": "number", "value": 100},
        {"address": "A3", "cell_type": "text", "value": "2月"}, {"address": "B3", "cell_type": "number", "value": 200},
        {"address": "A4", "cell_type": "text", "value": "3月"}, {"address": "B4", "cell_type": "number", "value": 300},
        {"address": "A5", "cell_type": "text", "value": "合计"}, {"address": "B5", "cell_type": "number", "value": 300, "formula": "= sum( b2 : b3 ) "},
    ]
    res = confirm_simple_total_omission("B5", cells)
    assert res is not None and res["confirmed"] is True and res["uncovered"] == ["B4"]
