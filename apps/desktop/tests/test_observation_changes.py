import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication
from followme_local.service import LocalTaskService
from followme_ui.local_setup import TaskSetupWindow
from followme_ui.observation_changes import ObservationHistory
from test_local_authority import FakeCells, fields
from test_local_setup_gui import FakeClient, DeferredClient, wait


def collection(number=1, **changes):
    cell = dict(ref=dict(workbook="test.xlsx", sheet="销售明细", address="B5"),
                value=200, formula="=SUM(B2:B3)", cell_type="number", has_formula=True, is_error=False)
    cell.update(changes)
    return dict(task_id="task-A", task_revision=1, permission_version=1, collection=number,
                snapshots=[dict(completeness="complete", cells=[cell])])


def test_changed_formula_and_value_are_facts_without_completion_claim():
    history = ObservationHistory()
    assert "比较起点" in history.observe(collection())
    result = history.observe(collection(2, value=300, formula="=SUM(B2:B4)"))
    for text in ("销售明细!B5", "200 → 300", "=SUM(B2:B3)", "=SUM(B2:B4)", "1格", "不代表", "非原子"):
        assert text in result.replace("1 格", "1格")
    assert "第2次与第1次" in result


@pytest.mark.parametrize("changes", [{}, {"formula":"=SUM(B2:B4)"},
                                      {"value":"200", "cell_type":"text"},
                                      {"value":True, "cell_type":"boolean"},
                                      {"is_error":True}])
def test_unchanged_formula_only_and_typed_changes(changes):
    history = ObservationHistory(); history.observe(collection())
    text = history.observe(collection(2, **changes))
    assert ("未见变化" in text) == (not changes)
    assert "任务已完成" in text and "不代表" in text


@pytest.mark.parametrize("key,value", [("task_id","task-B"), ("task_revision",2), ("permission_version",2)])
def test_task_and_permission_change_reset_without_previous_values(key, value):
    history = ObservationHistory(); history.observe(collection())
    new = collection(2, value=98765); new[key] = value
    assert "比较起点" in history.observe(new)
    assert "98765" not in history.observe(collection(3))


def test_changed_sheet_and_nonadvancing_collection_reset_comparison():
    history = ObservationHistory(); history.observe(collection())
    changed = collection(2); changed["snapshots"][0]["cells"][0]["ref"]["sheet"] = "另一工作表"
    assert "比较起点" in history.observe(changed)
    with pytest.raises(ValueError): history.observe(changed)
    assert history._baseline is None
    assert "比较起点" in history.observe(collection(3))


def test_input_mutation_does_not_rewrite_previous_observation():
    history = ObservationHistory(); body = collection(); history.observe(body)
    body["snapshots"][0]["cells"][0]["value"] = 300
    assert "200 → 300" in history.observe(collection(2, value=300))


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance() or QApplication([])
    instance.setQuitOnLastWindowClosed(False)
    return instance


class EditableCells(FakeCells):
    corrected = False
    def read_cell(self, ref, stop):
        book, sheet, data = super().read_cell(ref, stop)
        if ref.address == "B5" and self.corrected:
            data.update(value=300, value2_raw=300, display_text="300", formula="=SUM(B2:B4)")
        return book, sheet, data


def opened(tmp_path, deferred=False):
    reader = EditableCells(); service = LocalTaskService(reader)
    draft = service.propose(**fields(tmp_path)); service.confirm(draft["draft"]["token"])
    client = DeferredClient(service) if deferred else FakeClient(service)
    window = TaskSetupWindow(client, tmp_path); window.show(); wait(lambda:not window._busy)
    return window, reader, service, client


def finish(window):
    window.close(); wait(lambda:window._closed)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def read(window):
    window.buttons["read"].click(); wait(lambda:not window._busy)


@pytest.mark.parametrize("width,height", [(800, 600), (640, 480)])
def test_failed_read_explains_explicit_recovery_without_reading_or_rebinding(app, tmp_path, width, height):
    window, reader, service, _ = opened(tmp_path)
    window.resize(width, height)
    try:
        read(window)
        reader.fail = "B4"
        read(window)
        assert window.table.rowCount() == 0 and window._observation_history._baseline is None
        for text in ("injected cell read failure", "原表仍打开", "重新选择工作簿", "重新确认", "释放未确认"):
            assert text in window.status.text()
        calls = len(reader.calls)
        assert calls == 7 and service.state()["snapshot_count"] == 0
        assert service.state()["state"] == "ACTIVE" and reader.closed == 0
        # The message is advice only: it must not revoke, rebind or read on its own.
        from PySide6.QtTest import QTest
        from PySide6.QtCore import QPoint, QRect
        QTest.qWait(50)
        assert len(reader.calls) == calls and window.size().width() == width
        assert window.size().height() == height
        button = window.buttons["revoke"]
        assert window.rect().contains(QRect(button.mapTo(window, QPoint(0, 0)), button.size()))
        assert window.childAt(button.mapTo(window, button.rect().center())) is button
        window.buttons["revoke"].click(); wait(lambda:not window._busy)
        assert not service.state()["excel_allowed"] and reader.closed == 1
        reader.fail = None
        window._sample()
        window.fields["workbook"].setText(str(tmp_path / "sample.xlsx"))
        window.fields["requirements"].setText("合计应包含三项")
        window.fields["expected"].setText("总额正确")
        window.buttons["propose"].click(); wait(lambda:not window._busy)
        assert window.buttons["confirm"].isEnabled()
        window.buttons["confirm"].click(); wait(lambda:not window._busy)
        assert len(reader.calls) == calls and window.table.rowCount() == 0
        read(window)
        assert len(reader.calls) == calls + 4 and window.table.rowCount() == 4
        assert "比较起点" in window.changes_panel.toPlainText()
        assert "恢复方法" not in window.status.text()
    finally:
        finish(window)


def test_real_service_mock_reader_two_reads_show_change_without_extra_reads(app, tmp_path):
    window, reader, service, _ = opened(tmp_path)
    try:
        read(window); assert "比较起点" in window.changes_panel.toPlainText()
        reader.corrected = True; read(window)
        text = window.changes_panel.toPlainText()
        assert "销售明细!B5" in text and "200 → 300" in text
        assert window.analysis_tabs.currentWidget() is window.changes_panel
        assert window.table.height() >= 150
        assert len(reader.calls) == 8 and service.state()["state"] == "ACTIVE"
        assert not service.state()["cloud_allowed"]
    finally: finish(window)


def test_error_text_change_is_visible_with_other_fields_unchanged():
    history = ObservationHistory()
    common = dict(value=None, cell_type="error", is_error=True)
    history.observe(collection(error_text="#DIV/0!", **common))
    text = history.observe(collection(2, error_text="#VALUE!", **common))
    assert "错误文本：#DIV/0! → #VALUE!" in text


def test_float_representation_is_explicit_and_literals_are_readable():
    history = ObservationHistory(); history.observe(collection())
    text = history.observe(collection(2, value=200.0))
    assert "字面记录不同" in text and "200 → 200.0" in text and "不判断数值" in text
    text = history.observe(collection(3, value=None, formula=None, has_formula=False))
    assert "空白" in text and "无公式" in text and "是 → 否" in text
    assert "null" not in text and "false" not in text


@pytest.mark.parametrize("fault", ["duplicate", "incomplete", "empty", "oversize", "nan", "infinity", "missing_value"])
def test_invalid_collections_clear_previous_data(fault):
    from copy import deepcopy
    history = ObservationHistory(); history.observe(collection())
    body = collection(2); snapshot = body["snapshots"][0]
    if fault == "duplicate": snapshot["cells"] *= 2
    elif fault == "incomplete": snapshot["completeness"] = "partial"
    elif fault == "empty": snapshot["cells"] = []
    elif fault == "oversize":
        snapshot["cells"] = [deepcopy(snapshot["cells"][0]) for _ in range(201)]
        for i, cell in enumerate(snapshot["cells"]): cell["ref"]["address"] = "A"+str(i+1)
    elif fault == "missing_value": del snapshot["cells"][0]["value"]
    else: snapshot["cells"][0]["value"] = float("nan" if fault == "nan" else "inf")
    with pytest.raises((ValueError, KeyError)): history.observe(body)
    assert history._baseline is None


@pytest.mark.parametrize("action", ["state", "resume", "invalidated", "close"])
def test_remaining_ui_clear_paths(app, tmp_path, action):
    window, _, _, _ = opened(tmp_path)
    try:
        read(window)
        if action == "state": window._call("STATE"); wait(lambda:not window._busy)
        elif action == "invalidated": window.guide.invalidated.emit()
        elif action == "resume":
            window.buttons["pause"].click(); wait(lambda:not window._busy)
            window.buttons["resume"].click(); wait(lambda:not window._busy)
            read(window); assert "比较起点" in window.changes_panel.toPlainText()
            return
        else:
            window.close()
            assert window._observation_history._baseline is None
            assert window.changes_panel.toPlainText() == ""
            wait(lambda:window._closed)
            return  # The QTextEdit has been deleted with its parent window.
        assert window._observation_history._baseline is None
        assert window.changes_panel.toPlainText() == ""
    finally:
        if not window._closed: finish(window)


def test_tab_and_row_changes_do_not_read_or_change_permission(app, tmp_path):
    window, reader, service, _ = opened(tmp_path)
    try:
        read(window); before = service.state()["permission_version"]
        count = len(reader.calls)
        window.table.setCurrentCell(1, 0)
        window.analysis_tabs.setCurrentWidget(window.ai_panel)
        window.analysis_tabs.setCurrentWidget(window.changes_panel)
        assert len(reader.calls) == count and service.state()["permission_version"] == before
        window.resize(850, 650); wait(lambda:window.content_scroll.verticalScrollBar().maximum()>0)
        window.content_scroll.ensureWidgetVisible(window.analysis_tabs)
        assert window.content_scroll.verticalScrollBar().value()>0
    finally: finish(window)


@pytest.mark.parametrize("action", ["pause", "revoke", "edit", "error", "cloud"])
def test_ui_clears_history_on_authority_changes_edits_or_failure(app, tmp_path, action):
    window, reader, _, _ = opened(tmp_path)
    try:
        read(window)
        if action == "edit": window.fields["goal"].setText("changed task")
        elif action == "error":
            reader.fail = "B4"; read(window)
        elif action == "cloud": window._call("SET_CLOUD", {"allow":True}); wait(lambda:not window._busy)
        else: window.buttons[action].click(); wait(lambda:not window._busy)
        assert window._observation_history._baseline is None
        assert window.changes_panel.toPlainText() == ""
    finally: finish(window)


@pytest.mark.parametrize("action", ["pause", "revoke", "edit"])
def test_inflight_result_cannot_restore_history_after_stop_or_edit(app, tmp_path, action):
    window, reader, _, client = opened(tmp_path, deferred=True)
    try:
        read(window); client.defer = True
        window.buttons["read"].click()
        if action == "edit": window.fields["goal"].setText("changed while pending")
        else: window.buttons[action].click()
        client.complete_next()
        if action != "edit":
            wait(lambda:"显示已丢弃" in window.status.text()); client.complete_next()
        wait(lambda:not window._busy)
        assert window._observation_history._baseline is None
        assert "200" not in window.changes_panel.toPlainText()
    finally: finish(window)


def test_synchronous_read_submission_failure_clears_comparison(app, tmp_path):
    window, _, _, client = opened(tmp_path)
    try:
        read(window)
        original = client.request
        def reject(op, params=None):
            if op == "READ":
                raise RuntimeError("injected submission failure")
            return original(op, params)
        client.request = reject
        read(window)
        assert window._observation_history._baseline is None
        assert window.changes_panel.toPlainText() == ""
        assert "injected submission failure" in window.status.text()
    finally: finish(window)
