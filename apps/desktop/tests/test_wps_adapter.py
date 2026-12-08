"""Tests for WPS Writer adapter and WPS Spreadsheets (et.exe) COM/UIA adaptation."""
from __future__ import annotations

import sys
from threading import Event
from types import ModuleType, SimpleNamespace

import pytest

from followme_local.wps_adapter import WpsWriterAdapter, classify_wps_app, inspect_wps_writer, is_wps_window
from tools.local_excel_connector import LocalExcelConnector, _calc_state, _count_large, _is_ready, path_key


def test_wps_window_classification():
    assert is_wps_window({"process": "et.exe", "title": "报表.xlsx - WPS 表格"}) is True
    assert classify_wps_app({"process": "et.exe"}) == "wps_et"
    assert is_wps_window({"process": "wps.exe", "title": "汇报.docx - WPS 文字"}) is True
    assert classify_wps_app({"process": "wps.exe"}) == "wps_writer"
    assert is_wps_window({"process": "wpp.exe", "title": "答辩.pptx - WPS 演示"}) is True
    assert classify_wps_app({"process": "wpp.exe"}) == "wps_wpp"
    assert is_wps_window({"process": "notepad.exe", "title": "notes.txt"}) is False
    assert classify_wps_app({"process": "notepad.exe", "title": "notes.txt"}) is None


def test_wps_writer_adapter_com_and_uia_and_graceful_fallback():
    fake_uia = lambda hwnd: {
        "window": {
            "hwnd": hwnd,
            "title": "国一答辩报告.docx - WPS 文字",
            "process": "wps.exe",
            "category": "word",
            "category_label": "WPS 办公",
        },
        "controls": [
            {"name": "输出为PDF", "control_type": "Button", "control_type_zh": "按钮", "rect": [10, 40, 90, 70]},
            {"name": "自动目录", "control_type": "Button", "control_type_zh": "按钮", "rect": [100, 40, 180, 70]},
            {"name": "保存", "control_type": "Button", "control_type_zh": "按钮", "rect": [190, 40, 230, 70]},
        ],
        "note": "已识别 3 个控件",
    }

    fake_doc = SimpleNamespace(
        Name="国一答辩报告.docx",
        FullName=r"D:\Docs\国一答辩报告.docx",
        Saved=False,
        ReadOnly=False,
        ComputeStatistics=lambda stat_id: 12 if stat_id == 2 else 3450,
    )
    fake_app = SimpleNamespace(ActiveDocument=fake_doc)

    res_com = inspect_wps_writer(
        4242,
        com_getter=lambda: (fake_app, "KWPS.Application"),
        uia_inspector=fake_uia,
    )
    assert res_com["source"] == "COM_AND_UIA"
    assert res_com["wps_app"] == "wps_writer"
    assert res_com["is_wps"] is True
    assert res_com["com_metadata"]["com_available"] is True
    assert res_com["com_metadata"]["com_progid"] == "KWPS.Application"
    assert res_com["com_metadata"]["document_name"] == "国一答辩报告.docx"
    assert res_com["com_metadata"]["page_count"] == 12
    assert res_com["com_metadata"]["word_count"] == 3450
    assert any("PDF" in h["title"] for h in res_com["hints"])
    assert any("未保存" in h["title"] for h in res_com["hints"])

    # Graceful UIA-only fallback when COM is unavailable or raises
    def broken_com():
        raise RuntimeError("COM server unavailable")

    res_uia = WpsWriterAdapter().inspect_writer(
        4242,
        com_getter=broken_com,
        uia_inspector=fake_uia,
    )
    assert res_uia["source"] == "UIA_ONLY"
    assert res_uia["com_metadata"]["com_available"] is False
    assert len(res_uia["controls"]) == 3
    assert res_uia["hints"]


def test_connector_safe_property_guards():
    bare = SimpleNamespace()
    assert _is_ready(bare) is True
    assert _calc_state(bare) == 0
    assert _count_large(bare) == 0
    assert _count_large(SimpleNamespace(Count=5)) == 5
    assert _count_large(SimpleNamespace(CountLarge=9, Count=5)) == 9

    class BrokenProps:
        @property
        def Ready(self):
            raise AttributeError("no Ready")

        @property
        def CalculationState(self):
            raise RuntimeError("COM rejected")

        @property
        def CountLarge(self):
            raise AttributeError("no CountLarge")

    broken = BrokenProps()
    assert _is_ready(broken) is True
    assert _calc_state(broken) == 0
    assert _count_large(broken) == 0


def test_connector_acquires_wps_et_when_foreground_is_et_exe_in_probe_and_read(tmp_path, monkeypatch):
    events = []
    book_path = str(tmp_path / "wps_sales.xlsx")
    book = SimpleNamespace(FullName=book_path, _oleobj_=object())
    # WPS ET omits CalculationState, Ready, EnableEvents, CountLarge
    used_range = SimpleNamespace(Address="$A$1:$B$2")
    sheet = SimpleNamespace(Name="Sheet1", Parent=book, _oleobj_=object(), UsedRange=used_range)
    cell_a1 = SimpleNamespace(
        Count=1,
        Parent=sheet,
        Address="$A$1",
        Value2=123,
        Value=123,
        Text="123",
        Formula="123",
        HasFormula=False,
    )
    sheet.Range = lambda addr: cell_a1
    app_et = SimpleNamespace(
        ActiveWorkbook=book,
        ActiveSheet=sheet,
        ActiveWindow=SimpleNamespace(Hwnd=999),
        WorksheetFunction=SimpleNamespace(IsError=lambda _c: False),
    )

    com = ModuleType("pythoncom")
    com.COINIT_APARTMENTTHREADED = 2
    com.CoInitializeEx = lambda mode: events.append("init")
    com.CoUninitialize = lambda: events.append("uninit")
    com.PumpWaitingMessages = lambda: None

    tried_progids = []

    def get_active(progid):
        tried_progids.append(progid)
        if progid == "KET.Application":
            return app_et
        raise RuntimeError(f"not running: {progid}")

    parent = ModuleType("win32com")
    parent.__path__ = []
    client = ModuleType("win32com.client")
    client.GetActiveObject = get_active
    client.DispatchWithEvents = lambda app, cls: None
    parent.client = client

    gui = ModuleType("win32gui")
    gui.GetAncestor = lambda hwnd, mode: hwnd
    gui.GetForegroundWindow = lambda: 999

    for name, val in {"pythoncom": com, "win32com": parent, "win32com.client": client, "win32gui": gui}.items():
        monkeypatch.setitem(sys.modules, name, val)
    monkeypatch.setattr("tools.local_excel_connector._foreground_process_name", lambda: "et.exe")

    # 1. probe() prioritizes KET.Application and returns spreadsheet_app == "wps_et"
    c1 = LocalExcelConnector()
    probed = c1.probe()
    assert tried_progids[0] == "KET.Application"
    assert probed["spreadsheet_app"] == "wps_et"
    assert probed["workbook_open"] is True
    assert c1._app_kind == "wps_et"
    assert c1.calculation_pending() is False
    c1.close()

    # 2. Lazy read_cell() ALSO routes through _acquire_spreadsheet_app() and succeeds without CountLarge/CalculationState
    tried_progids.clear()
    c2 = LocalExcelConnector()
    wb, sh, ctx = c2.read_cell(SimpleNamespace(workbook=book_path, sheet="Sheet1", address="A1"), Event())
    assert tried_progids[0] == "KET.Application"
    assert c2._app_kind == "wps_et"
    assert path_key(wb) == path_key(book_path) and sh == "Sheet1" and ctx["value"] == 123
    c2.close()


def test_locate_in_native_pixels_wps_range_from_point_fallback_vs_strict_excel(tmp_path, monkeypatch):
    book_path = str(tmp_path / "book.xlsx")
    book = SimpleNamespace(FullName=book_path, _oleobj_=object())
    sheet = SimpleNamespace(Name="Sheet1", Parent=book, _oleobj_=object())
    cell = SimpleNamespace(
        Count=1,
        CountLarge=1,
        Address="$B$2",
        Parent=sheet,
        MergeCells=False,
        EntireRow=SimpleNamespace(Hidden=False),
        EntireColumn=SimpleNamespace(Hidden=False),
        Left=50.0,
        Top=40.0,
        Width=80.0,
        Height=24.0,
        Value2=100,
        Value=100,
        Text="100",
        Formula="100",
        HasFormula=False,
    )
    sheet.Range = lambda _addr: cell
    book.Worksheets = lambda _name: sheet

    pane = SimpleNamespace(
        PointsToScreenPixelsX=lambda pt: 100 + int(pt),
        PointsToScreenPixelsY=lambda pt: 80 + int(pt),
    )

    class WpsWindow:
        Hwnd = 777
        ActivePane = pane
        VisibleRange = object()
        Zoom = 100
        ScrollRow = 1
        ScrollColumn = 1

        def RangeFromPoint(self, x, y):
            raise AttributeError("RangeFromPoint not supported in WPS ET")

    window = WpsWindow()
    app = SimpleNamespace(
        ActiveWorkbook=book,
        ActiveSheet=sheet,
        ActiveWindow=window,
        Intersect=lambda a, b: object(),
        WorksheetFunction=SimpleNamespace(IsError=lambda _c: False),
    )

    gui = ModuleType("win32gui")
    gui.GetAncestor = lambda hwnd, mode: hwnd
    gui.IsIconic = lambda hwnd: False
    gui.GetForegroundWindow = lambda: 777
    gui.GetWindowRect = lambda hwnd: (0, 0, 1000, 700)
    monkeypatch.setitem(sys.modules, "win32gui", gui)
    user32 = SimpleNamespace(GetDpiForWindow=lambda hwnd: 96)

    # 1. WPS ET falls back to PointsToScreenPixels bounds within GetWindowRect when RangeFromPoint fails
    conn_wps = LocalExcelConnector()
    conn_wps._com = object()
    conn_wps._app = app
    conn_wps._book = book
    conn_wps._path = path_key(book_path)
    conn_wps._app_kind = "wps_et"

    _ctx, geom = conn_wps._locate_in_native_pixels(
        SimpleNamespace(workbook=book_path, sheet="Sheet1", address="B2"),
        Event(),
        user32,
    )
    assert geom["visible"] is True
    assert geom["rect"] == [150, 120, 230, 144]
    assert conn_wps._geometry_debug.get("range_from_point_fallback") is True

    # Out-of-window bounds still fail closed on WPS ET
    monkeypatch.setattr(gui, "GetWindowRect", lambda hwnd: (0, 0, 200, 200))
    with pytest.raises(ValueError, match="可视区域"):
        conn_wps._locate_in_native_pixels(
            SimpleNamespace(workbook=book_path, sheet="Sheet1", address="B2"),
            Event(),
            user32,
        )

    # 2. Strict Excel mode STILL enforces RangeFromPoint round-trip and fails closed
    monkeypatch.setattr(gui, "GetWindowRect", lambda hwnd: (0, 0, 1000, 700))
    conn_excel = LocalExcelConnector()
    conn_excel._com = object()
    conn_excel._app = app
    conn_excel._book = book
    conn_excel._path = path_key(book_path)
    conn_excel._app_kind = "excel"
    app.Ready = True
    window.View = 1
    window.Panes = SimpleNamespace(Count=1)
    window.FreezePanes = False
    with pytest.raises(AttributeError):
        conn_excel._locate_in_native_pixels(
            SimpleNamespace(workbook=book_path, sheet="Sheet1", address="B2"),
            Event(),
            user32,
        )


def test_wps_writer_default_com_lifetime_stays_initialized_during_metadata_extraction(monkeypatch):
    events: list[str] = []
    com_state = {"initialized": False}

    com = ModuleType("pythoncom")

    def co_init():
        com_state["initialized"] = True
        events.append("CoInitialize")

    def co_uninit():
        events.append("CoUninitialize")
        com_state["initialized"] = False

    com.CoInitialize = co_init
    com.CoUninitialize = co_uninit

    class _Doc:
        @property
        def Name(self):
            if not com_state["initialized"]:
                raise RuntimeError("CO_E_NOTINITIALIZED")
            events.append("Name")
            return "测试文档.docx"

        @property
        def Saved(self):
            if not com_state["initialized"]:
                raise RuntimeError("CO_E_NOTINITIALIZED")
            events.append("Saved")
            return False

        @property
        def ReadOnly(self):
            if not com_state["initialized"]:
                raise RuntimeError("CO_E_NOTINITIALIZED")
            events.append("ReadOnly")
            return False

        def ComputeStatistics(self, stat_id):
            if not com_state["initialized"]:
                raise RuntimeError("CO_E_NOTINITIALIZED")
            events.append(f"ComputeStatistics:{stat_id}")
            return 5 if stat_id == 2 else 1200

    class _App:
        @property
        def ActiveDocument(self):
            if not com_state["initialized"]:
                raise RuntimeError("CO_E_NOTINITIALIZED")
            events.append("ActiveDocument")
            return _Doc()

    def get_active(progid):
        if not com_state["initialized"]:
            raise RuntimeError("CO_E_NOTINITIALIZED")
        events.append(f"GetActiveObject:{progid}")
        if progid == "KWPS.Application":
            return _App()
        raise RuntimeError(f"not running: {progid}")

    parent = ModuleType("win32com")
    parent.__path__ = []
    client = ModuleType("win32com.client")
    client.GetActiveObject = get_active
    parent.client = client

    for name, mod in {"pythoncom": com, "win32com": parent, "win32com.client": client}.items():
        monkeypatch.setitem(sys.modules, name, mod)

    fake_uia = lambda hwnd: {
        "window": {
            "hwnd": hwnd,
            "title": "测试文档.docx - WPS 文字",
            "process": "wps.exe",
            "category": "word",
            "category_label": "WPS 办公",
        },
        "controls": [
            {"name": "输出为PDF", "control_type": "Button", "control_type_zh": "按钮", "rect": [10, 40, 90, 70]},
        ],
        "note": "已识别 1 个控件",
    }

    res = inspect_wps_writer(4242, uia_inspector=fake_uia)
    assert res["source"] == "COM_AND_UIA"
    assert res["com_metadata"]["com_available"] is True
    assert res["com_metadata"]["com_progid"] == "KWPS.Application"
    assert res["com_metadata"]["document_name"] == "测试文档.docx"
    assert res["com_metadata"]["saved"] is False
    assert res["com_metadata"]["read_only"] is False
    assert res["com_metadata"]["page_count"] == 5
    assert res["com_metadata"]["word_count"] == 1200
    assert com_state["initialized"] is False
    assert events[0] == "CoInitialize"
    assert events[-1] == "CoUninitialize"
    assert events.index("ActiveDocument") < events.index("CoUninitialize")
    assert events.index("ComputeStatistics:0") < events.index("CoUninitialize")
