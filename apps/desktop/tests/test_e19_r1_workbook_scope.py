"""E19-R1 security contract: workbook-scoped authorization, save-safe identity, resume."""
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest

from followme_local.service import LocalTaskService
from followme_ui.local_setup import TaskSetupWindow
from tools.local_excel_connector import LocalExcelConnector
from test_e19_follow_along import E19Client, app, finish
from test_local_setup_gui import wait


def _norm(p):
    return str(Path(p).resolve()).casefold()


class WbCells:
    def __init__(self, book, sheet="Sheet1", used="K1:L5", instance="hwnd:100", stamp="10:1000"):
        self.book = book
        self.sheet = sheet
        self.used = used
        self.instance = instance
        self.stamp = stamp
        self.current_key = _norm(book)
        self.current_instance = instance
        self.current_stamp = stamp
        self.object_changed = False

    def workbook_identity(self):
        return dict(workbook_key=_norm(self.book), instance=self.instance, stamp=self.stamp)

    def active_workbook_key(self):
        return self.current_key

    def active_instance(self):
        return self.current_instance

    def active_workbook_stamp(self):
        return self.current_stamp

    def active_sheet(self):
        return self.sheet

    def used_range(self):
        return self.used

    def read_cell(self, ref, stop):
        if self.object_changed:
            raise ValueError("已确认工作簿不是当前原绑定对象")
        return ref.workbook, ref.sheet, dict(
            address=ref.address, cell_type="number", value=1, has_formula=False,
            formula=None, is_error=False, value2_raw=None, display_text="", error_text=None)

    def close(self):
        pass


class LegacyCells:
    def __init__(self, book, used="K1:L5"):
        self.book = book
        self.used = used

    def active_workbook_key(self):
        return _norm(self.book)

    def active_instance(self):
        return "hwnd:100"

    def active_workbook_stamp(self):
        return "10:1000"

    def active_sheet(self):
        return "Sheet1"

    def used_range(self):
        return self.used

    def read_cell(self, ref, stop):
        return ref.workbook, ref.sheet, dict(
            address=ref.address, cell_type="number", value=1, has_formula=False,
            formula=None, is_error=False, value2_raw=None, display_text="", error_text=None)

    def close(self):
        pass


def _svc(tmp_path, cells):
    svc = LocalTaskService(cells, evidence_root=tmp_path)
    state = svc.begin_intent(goal="整理当前工作表", workbook=str(tmp_path / "book.xlsx"),
        sheet="Sheet1", observe=True, cloud=False)
    assert state["state"] == "ACTIVE"
    return svc


def _permission(svc):
    return svc.co.current_state(svc._task_id)[2]


def _addrs(result):
    return {s["cells"][0]["ref"]["address"] for s in result["snapshots"]}


def test_workbook_scope_reads_outside_old_window(tmp_path):
    cells = WbCells(str(tmp_path / "book.xlsx"), used="K1:L5")
    result = _svc(tmp_path, cells).read()
    assert "K1" in _addrs(result) and "L5" in _addrs(result) and len(_addrs(result)) == 10


def test_workbook_pages_are_bound_to_range_and_scope(tmp_path, monkeypatch):
    from followme_local.model_port import LocalRejection
    from tools.local_authority_worker import dispatch

    monkeypatch.setattr("followme_local.service.OBSERVATION_PAGE_SIZE", 4)
    cells = WbCells(str(tmp_path / "book.xlsx"), used="B2:D4")
    service = _svc(tmp_path, cells)
    first = dispatch(service, "READ", {})
    cursor = first["page"]["cursor"]
    assert first["page"]["count"] == 3
    assert _addrs(first) == {"B2", "C2", "D2", "B3"}

    second = dispatch(service, "READ", dict(page_cursor=cursor, page_move=1))
    assert _addrs(second) == {"C3", "D3", "B4", "C4"}
    assert second["page"]["cursor"] != cursor
    with pytest.raises(ValueError, match="证据已过期"):
        service.locate(first["snapshots"][0]["id"])
    second_cursor = second["page"]["cursor"]
    refresh = service.read(page_cursor=second_cursor, page_move=0)
    assert refresh["page"]["cursor"] == second_cursor
    assert _addrs(refresh) == _addrs(second)
    tail = service.read(page_cursor=second_cursor, page_move=1)
    assert tail["page"]["number"] == 3 and _addrs(tail) == {"D4"}

    acceptance = [dict(key="value", source="目标", verify=dict(kind="value_equals", address="D4", expected=1))]
    monkeypatch.setattr(service, "_completion_observation_current", lambda change: True)
    result = service.evaluate(acceptance=acceptance, closing={"kind": "save", "observed": True})
    assert result["status"] == "pending_confirm" and not result["met"]

    back = service.read(page_cursor=tail["page"]["cursor"], page_move=-1)
    assert _addrs(back) == _addrs(second)
    with pytest.raises(LocalRejection, match="刷新后翻页"):
        service.read(page_cursor=cursor, page_move=1)
    cells.used = "B2:D5"
    with pytest.raises(LocalRejection, match="刷新后翻页"):
        service.read(page_cursor=back["page"]["cursor"], page_move=1)
    fresh = service.read(page_cursor=back["page"]["cursor"], page_move=0)
    assert fresh["page"]["number"] == 1 and fresh["page"]["total_cells"] == 12
    cells.sheet = "Sheet2"
    changed = service.read(page_cursor=fresh["page"]["cursor"], page_move=0)
    assert changed["page"]["number"] == 1 and changed["sheet"] == "Sheet2"
    service.pause()
    with pytest.raises(ValueError, match="任务须"):
        service.read(page_cursor=changed["page"]["cursor"], page_move=1)


@pytest.mark.parametrize("fail_middle", [False, True])
def test_paged_block_reads_keep_exact_address_order_and_do_not_publish_partial_pages(
        tmp_path, monkeypatch, fail_middle):
    monkeypatch.setattr("followme_local.service.OBSERVATION_PAGE_SIZE", 12)
    monkeypatch.setattr("followme_local.service.OBSERVATION_BLOCK_MIN_CELLS", 2)
    reader = WbCells(str(tmp_path / "book.xlsx"), used="B3:F8")
    service = _svc(tmp_path, reader)
    expected = [("D5", "E5", "F5"), ("B6", "C6", "D6", "E6", "F6"), ("B7", "C7", "D7", "E7")]
    attempts = []

    def read_block(refs, stop):
        attempts.append(tuple(ref.address for ref in refs))
        if fail_middle and attempts[-1] == expected[1]:
            raise ValueError("Excel target changed mid-page")
        return tuple(reader.read_cell(ref, stop) for ref in refs)

    monkeypatch.setattr(reader, "read_block", read_block, raising=False)
    first = service.read()
    attempts.clear()
    params = dict(page_cursor=first["page"]["cursor"], page_move=1)
    if fail_middle:
        with pytest.raises(ValueError, match="mid-page"):
            service.read(**params)
        state = service.state()
        assert state["collection"] == first["collection"] and state["snapshot_count"] == 0
        assert attempts == expected[:2]
    else:
        second = service.read(**params)
        assert attempts == expected
        assert second["collection"] == first["collection"] + 1 and second["page"]["number"] == 2
        assert [s["cells"][0]["ref"]["address"] for s in second["snapshots"]] == [
            address for rectangle in expected for address in rectangle]


def test_workbook_pager_handles_background_refresh(app, tmp_path, monkeypatch):
    monkeypatch.setattr("followme_local.service.OBSERVATION_PAGE_SIZE", 4)
    workbook = tmp_path / "book.xlsx"
    service = _svc(tmp_path, WbCells(str(workbook), used="A1:A6"))
    window = TaskSetupWindow(E19Client(service, workbook), tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        window.e18_show_page("current")
        window._e19_follow = True
        window._observe_timer.setInterval(60_000)
        window.buttons["read"].click()
        wait(lambda: window.next_page.isEnabled())
        assert "第 1/2 页" in window.page_label.text()
        assert not window.previous_page.isEnabled()
        first_cursor = window._observation_page["cursor"]

        window._observe_now()
        assert window._background_read and window.next_page.isEnabled()
        window.next_page.click()
        assert window._pending_view_read == dict(page_cursor=first_cursor, page_move=1)
        wait(lambda: not window._busy and window._observation_page["number"] == 2)
        assert list(window._observation_cells) == ["A5", "A6"]
        assert not window.next_page.isEnabled() and window.previous_page.isEnabled()
        assert "A5 至 A6" in window.page_label.text()
        assert window._observation_history.changed_addresses == []

        window._observe_now()
        wait(lambda: not window._background_read)
        assert window._observation_page["number"] == 2
        window.previous_page.click()
        wait(lambda: not window._busy and window._observation_page["number"] == 1)
        assert list(window._observation_cells) == ["A1", "A2", "A3", "A4"]
    finally:
        finish(window)


def _range_scope(state):
    return {key: state[key] for key in ("task_id", "task_revision", "permission_version")}


def test_selected_range_reads_only_requested_cells_and_checks_scope(tmp_path, monkeypatch):
    from tools.local_authority_worker import dispatch

    reader = WbCells(str(tmp_path / "book.xlsx"), used="A1:H1200")
    service = _svc(tmp_path, reader)
    scope = _range_scope(service.state())
    read_cell = reader.read_cell
    calls = []

    def tracked_read(ref, stop):
        calls.append((ref.sheet, ref.address))
        return read_cell(ref, stop)

    monkeypatch.setattr(reader, "read_cell", tracked_read)
    for area in ("A1:A201", "Other!A1", "A1,B2", "XFE1", "A1048577"):
        with pytest.raises(ValueError):
            dispatch(service, "READ", dict(read_range=area, range_scope=scope))
    with pytest.raises(ValueError, match="授权已变"):
        service.read(read_range="A1200", range_scope=dict(scope, permission_version=scope["permission_version"] + 1))
    assert not calls

    result = dispatch(service, "READ", dict(read_range="$B$1200:$A$1199", range_scope=scope))
    assert result["page"]["selected_range"] == "A1199:B1200"
    expected = ["A1199", "B1199", "A1200", "B1200"]
    assert calls == [("Sheet1", address) for address in expected]
    cursor = result["page"]["cursor"]
    refreshed = service.read(page_cursor=cursor, page_move=0)
    assert refreshed["page"] == result["page"]
    assert calls[4:] == calls[:4]
    with pytest.raises(ValueError, match="证据已过期"):
        service.locate(result["snapshots"][0]["id"])
    monkeypatch.setattr(service, "_completion_observation_current", lambda change: True)
    completion = service.evaluate([dict(key="tail", source="目标",
        verify=dict(kind="value_equals", address="A1200", expected=1))], closing={"kind": "save", "observed": True})
    assert not completion["met"] and completion["status"] == "pending_confirm"

    calls.clear()
    reader.sheet, reader.used = "Sheet2", "C2"
    with pytest.raises(ValueError, match="工作表、任务或授权已变"):
        service.read(read_range="A1200", range_scope=scope)
    assert not calls
    moved = service.read(page_cursor=cursor, page_move=0)
    assert "page" not in moved and calls == [("Sheet2", "C2")]
    reader.current_key = _norm(tmp_path / "another.xlsx")
    with pytest.raises(ValueError, match="切换到其他工作簿"):
        service.read(read_range="A1", range_scope=_range_scope(service.state()))
    assert calls == [("Sheet2", "C2")]


def test_selected_range_keeps_legacy_cell_grant(tmp_path):
    service = _svc(tmp_path, LegacyCells(str(tmp_path / "book.xlsx")))
    scope = _range_scope(service.state())
    assert _addrs(service.read(read_range="B2", range_scope=scope)) == {"B2"}
    with pytest.raises(ValueError, match="超出当前已确认"):
        service.read(read_range="J1:K1", range_scope=scope)


def test_selected_range_survives_background_refresh_and_can_reset(app, tmp_path):
    workbook = tmp_path / "book.xlsx"
    service = _svc(tmp_path, WbCells(str(workbook), used="A1:B4"))
    window = TaskSetupWindow(E19Client(service, workbook), tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        window.e18_show_page("current")
        window._e19_follow = True
        window._observe_timer.setInterval(60_000)
        assert window.observation_range_read.isEnabled()
        window._observe_now()
        window.observation_range_input.setText("B3:B4")
        window.observation_range_read.click()
        assert window._pending_view_read["read_range"] == "B3:B4"
        wait(lambda: not window._busy and not window._background_read)
        assert list(window._observation_cells) == ["B3", "B4"]
        assert "指定范围 B3:B4" in window.page_label.text()
        window._observe_now()
        wait(lambda: not window._background_read)
        assert list(window._observation_cells) == ["B3", "B4"]
        assert not window.previous_page.isVisible() and not window.next_page.isVisible()
        window.observation_range_reset.click()
        wait(lambda: not window._busy)
        assert len(window._observation_cells) == 8 and window._observation_page is None
    finally:
        finish(window)


def test_background_refresh_deferral_requires_current_scope_and_expires(tmp_path, monkeypatch):
    from tools.local_authority_worker import dispatch

    monkeypatch.setattr("followme_local.service.BACKGROUND_REFRESH_MIN_CELLS", 4)
    reader = WbCells(str(tmp_path / "book.xlsx"), used="A1:A4")
    service = _svc(tmp_path, reader)
    refreshed = []
    reads = []
    read_cell = reader.read_cell

    def tracked_read(ref, stop):
        reads.append(ref.address)
        return read_cell(ref, stop)

    def quiet(workbook, sheet, used_range, started_at):
        refreshed.append((sheet, used_range))
        return sheet == reader.sheet and used_range == reader.used

    monkeypatch.setattr(reader, "read_cell", tracked_read)
    monkeypatch.setattr(reader, "refresh_quiet_since", quiet, raising=False)
    first = service.read()
    collection = first["collection"]
    assert len(reads) == 4
    deferred = dispatch(service, "READ", {"known_collection": collection})
    assert deferred["refresh_deferred"] and deferred["collection"] == collection
    assert "snapshots" not in deferred and len(reads) == 4 and refreshed == [("Sheet1", "A1:A4")]
    assert not service._completion_observation_current(0)
    service._observation_meta["finished_at"] -= 5
    expired = service.read(known_collection=collection)
    assert expired["collection"] == collection + 1 and len(reads) == 8
    assert service._completion_observation_current(0)

    reader.used = "A1:A5"
    grown = service.read(known_collection=expired["collection"])
    assert _addrs(grown) == {f"A{row}" for row in range(1, 6)}
    service.pause()
    with pytest.raises(ValueError, match="任务须"):
        service.read(known_collection=grown["collection"])
    assert len(reads) == 13


def test_background_deferral_keeps_last_published_evidence_and_view_queue(app, tmp_path, monkeypatch):
    monkeypatch.setattr("followme_local.service.BACKGROUND_REFRESH_MIN_CELLS", 4)
    monkeypatch.setattr("followme_local.service.OBSERVATION_PAGE_SIZE", 4)
    workbook = tmp_path / "book.xlsx"
    reader = WbCells(str(workbook), used="A1:A5")
    monkeypatch.setattr(reader, "refresh_quiet_since", lambda *args: True, raising=False)
    service = _svc(tmp_path, reader)
    window = TaskSetupWindow(E19Client(service, workbook), tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        window.e18_show_page("current")
        window._e19_follow = True
        window._observe_timer.setInterval(60_000)
        window.buttons["read"].click()
        wait(lambda: not window._busy and window._current_observation_ready())
        evidence = window._observation_context["evidence_ids"].copy()
        collection = window._state["collection"]
        window._observe_now()
        wait(lambda: not window._background_read)
        assert window._state["collection"] == collection
        assert window._observation_context["evidence_ids"] == evidence
        assert "显示上次读取结果" in window.status.text()

        window._observe_now()
        window.next_page.click()
        wait(lambda: not window._busy and not window._background_read)
        assert list(window._observation_cells) == ["A5"]
        assert window._state["collection"] == collection + 1
    finally:
        finish(window)


@pytest.mark.parametrize(("addresses", "expected_cell", "expected_count"), [
    (("$A$4",), "A4", None),
    (("$A$1:$A$2",), None, 2),
    (("$A$4:$A$5",), None, 1),
    (("$A$5:$A$6",), None, None),
    (("$A$1,$A$3",), None, None),
    (("$A$5",), None, None),
    (("$A$1", "$A$2"), None, None),
])
def test_priority_refresh_only_reports_changes_in_the_current_page(
        tmp_path, monkeypatch, addresses, expected_cell, expected_count):
    monkeypatch.setattr("followme_local.service.BACKGROUND_REFRESH_MIN_CELLS", 4)
    monkeypatch.setattr("followme_local.service.OBSERVATION_PAGE_SIZE", 4)
    reader = WbCells(str(tmp_path / "book.xlsx"), used="A1:A5")
    service = _svc(tmp_path, reader)
    permission = _permission(service)
    monkeypatch.setattr(reader, "pending_cell_changes", lambda since: tuple(
        dict(address=address, sheet=reader.sheet, workbook_key=permission.excel_workbook_key,
             instance=permission.excel_workbook_instance) for address in addresses), raising=False)
    baseline = service.read()
    read_addresses = []
    preview = []
    read_cell = reader.read_cell

    def tracked_read(ref, stop):
        read_addresses.append(ref.address)
        return read_cell(ref, stop)

    monkeypatch.setattr(reader, "read_cell", tracked_read)
    result = service.read(known_collection=baseline["collection"], page_cursor=baseline["page"]["cursor"],
                          page_move=0, on_preview=lambda item: preview.append((item, read_addresses.copy())))
    assert result["collection"] == baseline["collection"] + 1
    assert [s["cells"][0]["ref"]["address"] for s in result["snapshots"]] == ["A1", "A2", "A3", "A4"]
    if expected_cell:
        item, at_preview = preview[0]
        assert len(preview) == 1 and item["address"] == expected_cell and item["value"] == "1"
        assert item["collection"] == baseline["collection"] and "snapshot_id" not in item
        assert at_preview == [expected_cell] and read_addresses == [expected_cell, "A1", "A2", "A3", "A4"]
    elif expected_count:
        item, at_preview = preview[0]
        assert len(preview) == 1 and item["affected_cell_count"] == expected_count
        assert item["collection"] == baseline["collection"] and "address" not in item and "value" not in item
        assert at_preview == [] and read_addresses == ["A1", "A2", "A3", "A4"]
    else:
        assert preview == [] and read_addresses == ["A1", "A2", "A3", "A4"]


def test_revoke_during_background_read_discards_preview_and_result(app, tmp_path):
    workbook = tmp_path / "book.xlsx"
    service = _svc(tmp_path, WbCells(str(workbook), used="A1:A4"))
    window = TaskSetupWindow(E19Client(service, workbook), tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        window.e18_show_page("current")
        window._e19_follow = True
        window._observe_timer.setInterval(60_000)
        window.buttons["read"].click()
        wait(lambda: not window._busy and window._current_observation_ready())
        preview = dict(_range_scope(window._state), collection=window._state["collection"],
                       address="A4", value="20")
        window._observe_now()
        window.buttons["revoke"].click()
        assert window._stop_pending == "REVOKE"
        window._done("READ_PREVIEW", preview, None)
        assert "已优先核验" not in window.status.text()
        wait(lambda: not window._busy and window._state.get("state") == "REVOKED")
        assert window.table.rowCount() == 0
    finally:
        finish(window)


def test_pending_calculation_blocks_old_acceptance_and_model_sends_until_new_read(tmp_path, monkeypatch):
    from followme_local.model_port import LocalRejection

    reader = WbCells(str(tmp_path / "book.xlsx"), used="A1:A2")
    service = _svc(tmp_path, reader)
    service.set_cloud(True)
    pending = False
    monkeypatch.setattr(reader, "calculation_pending", lambda: pending, raising=False)
    result = service.read()
    acceptance = [dict(key="total", source="合成验收", verify=dict(kind="value_equals", address="A2", expected=1))]
    closing = dict(kind="save", observed=True)
    operations = (service.understand, service.analyze, lambda: service.ask("核对合计"), service.export_latest,
                  lambda: service.locate(result["snapshots"][-1]["id"]))

    pending = True
    evaluation = service.evaluate(acceptance, closing)
    assert evaluation["status"] == "pending_confirm" and not evaluation["met"]
    assert evaluation["acceptance"][0]["reason"] == "calculation_not_observed"
    for operation in operations:
        with pytest.raises(LocalRejection) as failure:
            operation()
        assert failure.value.code == "EXCEL_CALCULATION_PENDING" and failure.value.request_sent is False

    pending = False
    assert service.evaluate(acceptance, closing)["status"] == "pending_confirm"
    with pytest.raises(LocalRejection) as failure:
        service.analyze()
    assert failure.value.code == "OBSERVATION_STALE" and failure.value.request_sent is False
    service.read()
    assert service.evaluate(acceptance, closing)["status"] == "completed"


def test_pending_calculation_keeps_page_cursor_for_the_first_fresh_read(tmp_path, monkeypatch):
    from followme_local.model_port import LocalRejection

    monkeypatch.setattr("followme_local.service.OBSERVATION_PAGE_SIZE", 4)
    reader = WbCells(str(tmp_path / "book.xlsx"), used="A1:A6")
    service = _svc(tmp_path, reader)
    pending = False
    monkeypatch.setattr(reader, "calculation_pending", lambda: pending, raising=False)
    page1 = service.read()
    page2 = service.read(page_cursor=page1["page"]["cursor"], page_move=1)
    pending = True
    with pytest.raises(LocalRejection) as failure:
        service.read(page_cursor=page2["page"]["cursor"], page_move=0)
    assert failure.value.code == "EXCEL_CALCULATION_PENDING"
    assert service.state()["snapshot_count"] == 0 and service.state()["collection"] == page2["collection"]
    pending = False
    recovered = service.read(page_cursor=page2["page"]["cursor"], page_move=0)
    assert recovered["page"]["number"] == 2 and _addrs(recovered) == {"A5", "A6"}


@pytest.mark.parametrize("navigation", ["page", "range", "changed_used_range"])
def test_pause_reopens_navigation_with_fresh_permissions_and_no_old_cursor(tmp_path, monkeypatch, navigation):
    from followme_local.model_port import LocalRejection

    monkeypatch.setattr("followme_local.service.OBSERVATION_PAGE_SIZE", 4)
    reader = WbCells(str(tmp_path / "book.xlsx"), used="A1:A6")
    service = _svc(tmp_path, reader)
    pending = False
    monkeypatch.setattr(reader, "calculation_pending", lambda: pending, raising=False)
    if navigation == "range":
        viewed = service.read(read_range="A5:A6", range_scope=_range_scope(service.state()))
    else:
        first = service.read()
        viewed = service.read(page_cursor=first["page"]["cursor"], page_move=1)

    pending = True
    with pytest.raises(LocalRejection, match="等待重算"):
        service.read(page_cursor=viewed["page"]["cursor"], page_move=0)
    assert service.pause()["snapshot_count"] == 0
    if navigation == "changed_used_range":
        reader.used = "A1:A7"
    resumed = service.resume()
    assert resumed["snapshot_count"] == 0 and resumed["permission_version"] > viewed["permission_version"]
    with pytest.raises(LocalRejection, match="刷新后翻页"):
        service.read(page_cursor=viewed["page"]["cursor"], page_move=1)
    with pytest.raises(LocalRejection, match="等待重算"):
        service.read()
    pending = False
    result = service.read()
    assert result["page"]["cursor"] != viewed["page"]["cursor"]
    assert result["permission_version"] == resumed["permission_version"]
    if navigation == "changed_used_range":
        assert result["page"]["number"] == 1 and _addrs(result) == {"A1", "A2", "A3", "A4"}
    else:
        assert _addrs(result) == {"A5", "A6"}
        assert result["page"]["number"] == viewed["page"]["number"]
        assert result["page"].get("selected_range") == viewed["page"].get("selected_range")


def test_sheet_switch_while_paused_can_report_pending_scope_without_evidence(tmp_path, monkeypatch):
    from tools.local_authority_worker import dispatch

    monkeypatch.setattr("followme_local.service.OBSERVATION_PAGE_SIZE", 4)
    reader = WbCells(str(tmp_path / "book.xlsx"), used="A1:A6")
    service = _svc(tmp_path, reader)
    pending = False
    monkeypatch.setattr(reader, "calculation_pending", lambda: pending, raising=False)
    first = service.read()
    viewed = service.read(page_cursor=first["page"]["cursor"], page_move=1)
    service.pause()
    reader.sheet, reader.used = "Sheet2", "B1:B2"
    resumed = service.resume()

    pending = True
    switch = dispatch(service, "READ", {})
    assert switch["calculation_pending"] and switch["sheet"] == "Sheet2"
    assert switch["collection"] == viewed["collection"] and "snapshots" not in switch
    assert switch["followed_sheet_state"]["snapshot_count"] == 0
    assert switch["permission_version"] > resumed["permission_version"]
    pending = False
    recovered = dispatch(service, "READ", {})
    assert recovered["sheet"] == "Sheet2" and _addrs(recovered) == {"B1", "B2"}
    assert "page" not in recovered


@pytest.mark.parametrize("altered_workbook", [False, True])
def test_first_same_workbook_sheet_read_updates_the_desktop(app, tmp_path, monkeypatch, altered_workbook):
    workbook = tmp_path / "book.xlsx"
    cells = WbCells(str(workbook), used="A1")
    service = _svc(tmp_path, cells)
    window = TaskSetupWindow(E19Client(service, workbook), tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        window.buttons["read"].click()
        wait(lambda: window._current_observation_ready())
        cells.sheet = "Sheet2"
        real_read = service.read

        def read():
            result = real_read()
            if altered_workbook:
                result["followed_sheet_state"]["active"]["workbook"] = str(tmp_path / "unapproved.xlsx")
            return result

        monkeypatch.setattr(service, "read", read)
        window.buttons["read"].click()
        wait(lambda: not window._busy)
        assert service.state()["active"]["sheet"] == "Sheet2"
        if altered_workbook:
            assert window.table.rowCount() == 0 and not window._current_observation_ready()
            assert window._state["active"]["sheet"] == "Sheet1"
        else:
            assert window._state["active"]["sheet"] == "Sheet2"
            assert window._current_observation_ready()
            assert window._observation_context["sheet"] == "Sheet2"
    finally:
        finish(window)


def test_normal_save_does_not_revoke_following(tmp_path):
    # A normal save changes size/mtime; following must survive.
    cells = WbCells(str(tmp_path / "book.xlsx"), used="K1:L5")
    svc = _svc(tmp_path, cells)
    assert len(_addrs(svc.read())) == 10
    cells.current_stamp = "11:2000"          # saved again
    assert len(_addrs(svc.read())) == 10     # still following, no "replaced" verdict


def test_different_instance_is_rejected(tmp_path):
    cells = WbCells(str(tmp_path / "book.xlsx"))
    svc = _svc(tmp_path, cells)
    cells.current_instance = "hwnd:999"
    with pytest.raises(ValueError) as exc:
        svc.read()
    assert "实例" in str(exc.value)


def test_reopened_object_is_rejected(tmp_path):
    cells = WbCells(str(tmp_path / "book.xlsx"))
    svc = _svc(tmp_path, cells)
    cells.object_changed = True              # reopened: connector returns a new COM object
    with pytest.raises(ValueError):
        svc.read()


def test_reopened_com_book_rejected_without_accessing_closed_book_metadata(tmp_path):
    class ClosedBook:
        _oleobj_ = object()

        @property
        def FullName(self):
            raise RuntimeError("a closed Excel workbook no longer supplies COM properties")

    path = str(tmp_path / "original.xlsx")
    connector = LocalExcelConnector()
    connector._com = object()
    connector._path = _norm(path)
    connector._book = ClosedBook()
    connector._app = SimpleNamespace(ActiveWorkbook=SimpleNamespace(_oleobj_=object(), FullName=path))
    with pytest.raises(ValueError, match="原绑定对象"):
        connector.read_cell(SimpleNamespace(workbook=path, sheet="Sheet1", address="A1"), Event())


@pytest.mark.parametrize(("changed", "message"), [
    ("sheet_parent", "活动工作表"),
    ("range_parent", "实际单元格"),
    ("workbook_renamed", "实际单元格"),
    ("sheet_renamed", "实际单元格"),
])
def test_connector_rejects_wrong_com_parents_and_late_renames_before_values(tmp_path, monkeypatch, changed, message):
    from tools import local_excel_connector

    path = str(tmp_path / "original.xlsx")
    book = SimpleNamespace(FullName=path, _oleobj_=object())
    sheet = SimpleNamespace(Name="Sheet1", _oleobj_=object(), Parent=book)
    if changed == "sheet_parent":
        sheet.Parent = SimpleNamespace(FullName=path, _oleobj_=object())

    def select(_):
        assert changed != "sheet_parent"
        parent = sheet
        if changed == "range_parent":
            parent = SimpleNamespace(Name=sheet.Name, _oleobj_=object(), Parent=book)
        elif changed == "workbook_renamed":
            book.FullName = str(tmp_path / "renamed.xlsx")
        elif changed == "sheet_renamed":
            sheet.Name = "Renamed"
        return SimpleNamespace(CountLarge=1, Parent=parent)

    def must_not_read(*args):
        pytest.fail("The connector touched values after the binding changed")

    monkeypatch.setattr(local_excel_connector, "read_single_cell", must_not_read)
    sheet.Range = select
    connector = LocalExcelConnector()
    connector._com = object()
    connector._path = _norm(path)
    connector._book = book
    connector._app = SimpleNamespace(ActiveWorkbook=book, ActiveSheet=sheet, CalculationState=0,
                                     WorksheetFunction=object())
    with pytest.raises(ValueError, match=message):
        connector.read_cell(SimpleNamespace(workbook=path, sheet="Sheet1", address="A1"), Event())


def test_cross_workbook_rejected(tmp_path):
    cells = WbCells(str(tmp_path / "book.xlsx"))
    svc = _svc(tmp_path, cells)
    cells.current_key = _norm(str(tmp_path / "other.xlsx"))
    with pytest.raises(ValueError):
        svc.read()


def test_legacy_per_cell_mode_still_rejects_explicit_out_of_envelope(tmp_path):
    cells = LegacyCells(str(tmp_path / "book.xlsx"), used="K1:L5")
    svc = _svc(tmp_path, cells)
    with pytest.raises(ValueError):
        svc.read(addresses=["K1"])


def test_pause_then_resume_preserves_workbook_scope_and_plan(tmp_path):
    cells = WbCells(str(tmp_path / "book.xlsx"), used="K1:L5")
    svc = _svc(tmp_path, cells)
    svc.pause()
    assert svc._workbook_scope is not None          # pause keeps authorization context
    assert svc.state()["excel_allowed"] is False
    state = svc.resume()
    assert state["state"] == "ACTIVE"
    perm = _permission(svc)
    assert perm.excel_workbook_key == _norm(str(tmp_path / "book.xlsx"))
    assert len(_addrs(svc.read())) == 10            # workbook plan restored, not A1:J20


def test_resume_failure_is_explicit_and_does_not_fall_back(tmp_path):
    cells = WbCells(str(tmp_path / "book.xlsx"))
    svc = _svc(tmp_path, cells)
    svc.pause()
    cells.current_instance = "hwnd:999"
    with pytest.raises(ValueError) as exc:
        svc.resume()
    assert "恢复失败" in str(exc.value)
    assert svc.state()["state"] == "PAUSED"         # stays paused, no silent fixed window


def test_revoke_clears_scope_and_requires_reauth(tmp_path):
    cells = WbCells(str(tmp_path / "book.xlsx"))
    svc = _svc(tmp_path, cells)
    svc.revoke()
    assert svc._workbook_scope is None
    assert svc.state()["state"] == "REVOKED"
    with pytest.raises(ValueError):
        svc.resume()
