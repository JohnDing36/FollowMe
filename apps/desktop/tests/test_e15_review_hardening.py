"""E15 review regressions: offline provider/COM fixtures, no real cloud/Excel."""
from dataclasses import make_dataclass
import importlib.util
import json
from pathlib import Path
import sys
from threading import Event
from types import ModuleType, SimpleNamespace
from uuid import uuid4
import pytest
import shiboken6
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QScrollArea
from followme_local.model_client import Advice, TaskAnswer
from followme_local.model_port import ModelSettings, ModelUnavailable
from followme_local.service import LocalTaskService
from test_local_authority import FakeCells, fields
from test_model_analysis import completion, valid_advice
from test_local_setup_gui import wait
from test_task_interaction_gui import app, create, finish


@pytest.mark.parametrize("field", ["summary", "hint", "step_text", "done_when", "answer"])
def test_whitespace_model_text_is_rejected(field):
    source = str(uuid4())
    if field == "answer":
        with pytest.raises(ValueError):
            TaskAnswer(answer=" \n\t", evidence_ids=[source], needs_clarification=False, question="")
    else:
        value = valid_advice(source)
        if field in ("summary", "hint"): value[field] = " \n\t"
        else: value["steps"][0]["text" if field == "step_text" else field] = " \n\t"
        with pytest.raises(ValueError): Advice.model_validate(value)


def test_legacy_retry_setting_reports_actual_policy():
    settings = ModelSettings.from_mapping(dict(MAAS_BASE_URL="https://example.invalid/v1", MAAS_MODEL="test",
        MAAS_API_KEY="not-a-real-test-key", MAAS_MAX_RETRIES="3"))
    assert settings.public_status()["max_retries"] == 0
    assert settings.public_status()["legacy_requested_max_retries"] == 3
    assert settings.public_status()["retry_policy"] == "NO_AUTOMATIC_RETRY"


def test_form_edit_during_read_discards_entire_display_FI(app, tmp_path):
    owner, client, service, fixture = create(tmp_path, deferred=True)
    try:
        client.defer = True
        owner._call("READ")
        # The disabled form is mutated programmatically to inject the race.
        owner.fields["area"].setText("B2:B6")
        client.complete_next(); wait(lambda: not owner._busy)
        assert "显示已丢弃" in owner.status.text()
        assert owner.table.rowCount() == 0 and owner._observation_context is None
        assert not owner.buttons["analyze"].isEnabled() and not owner.submit_question("stale")
        assert not fixture.calls
    finally: finish(owner)


@pytest.mark.parametrize("key", ["task_id", "task_revision", "permission_version", "missing_task_id"])
def test_analyze_rejects_wrong_context_before_display_FI(app, tmp_path, key):
    owner, client, service, fixture = create(tmp_path, deferred=True)
    try:
        client.defer = True
        owner._analyze()
        op, params, future = client.pending.pop(0)
        assert op == "ANALYZE"
        payload = service.analyze()
        if key == "missing_task_id": del payload["task_id"]
        elif key == "task_id": payload[key] = str(uuid4())
        else: payload[key] += 1
        future.set_result(payload); wait(lambda: not owner._busy)
        assert owner._advice is None and not owner.ai_panel.toPlainText()
        assert owner.table.rowCount() == 0 and "已丢弃" in owner.status.text()
        assert not owner.buttons["hint"].isEnabled()
    finally: finish(owner)


def test_state_refresh_requires_reread_and_history_stays_three_turns(app, tmp_path):
    owner, client, service, fixture = create(tmp_path)
    try:
        owner.show_chat()
        assert "仅基于最近一次读取" in owner._chat.freshness.text()
        for index in range(4):
            assert owner.submit_question(f"turn {index}"); wait(lambda: not owner._busy)
        assert len(owner._chat_messages) == len(service._conversation) == 6
        assert owner._chat_messages[0] == "你：turn 1"
        owner._call("STATE"); wait(lambda: not owner._busy)
        assert not owner._chat_messages and owner.table.rowCount() == 0
        assert not owner.submit_question("stale") and len(fixture.calls) == 4
        owner._call("READ"); wait(lambda: not owner._busy)
        assert not service._conversation
        assert owner.submit_question("fresh"); wait(lambda: not owner._busy)
        assert json.loads(fixture.calls[-1][1]["messages"][1]["content"])["history"] == []
    finally: finish(owner)


def test_settings_write_failure_preserves_effective_preference(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        owner.show_settings()
        previous = owner._help_level
        def denied(*args): raise OSError("fixture denied")
        monkeypatch.setattr("followme_ui.local_setup.save_level", denied)
        owner._settings.level.setCurrentIndex(2)
        owner._settings.save.click()
        assert owner._help_level == previous and "未保存" in owner._settings.status.text()
        assert not (tmp_path / "ui-preferences.local.json").exists() and not fixture.calls
    finally: finish(owner)


def test_main_small_window_chat_settings_are_visible_and_child_dialogs_dispose(app, tmp_path):
    owner, client, service, fixture = create(tmp_path)
    owner.resize(640, 480); QTest.qWait(40)
    owner.content_scroll.verticalScrollBar().setValue(owner.content_scroll.verticalScrollBar().maximum())
    for widget in (owner.chat_button, owner.settings_button):
        assert owner.rect().contains(QRect(widget.mapTo(owner, QPoint()), widget.size()))
        assert widget.visibleRegion().contains(widget.rect())
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton)
    assert owner._chat.isVisible() and owner._settings.isVisible()
    chat, settings = owner._chat, owner._settings
    finish(owner)
    assert not shiboken6.isValid(chat) and not shiboken6.isValid(settings)


@pytest.mark.parametrize("width,height", [(320, 420), (360, 480)])
def test_float_small_window_question_and_send_stay_visible_when_scrolling(app, tmp_path, width, height):
    owner, _, _, fixture = create(tmp_path)
    try:
        panel = owner._floating
        panel.resize(width, height); QTest.qWait(40)
        scroll = panel.findChild(QScrollArea)
        assert scroll.horizontalScrollBar().maximum() == 0
        for value in (0, scroll.verticalScrollBar().maximum()):
            scroll.verticalScrollBar().setValue(value)
            QTest.qWait(30)
            for widget in (panel.question, panel.send_question):
                assert panel.rect().contains(QRect(widget.mapTo(panel, QPoint()), widget.size()))
                assert widget.visibleRegion().contains(widget.rect())
        QTest.mouseClick(panel.question, Qt.MouseButton.LeftButton)
        QTest.keyClicks(panel.question, "why B5?")
        assert panel.send_question.isEnabled()
        QTest.mouseClick(panel.send_question, Qt.MouseButton.LeftButton); wait(lambda: not owner._busy)
        assert len(fixture.calls) == 1 and panel.messages_layout.count() == 2
        assert "B5" in panel.messages_layout.itemAt(1).widget().text()
    finally: finish(owner)


@pytest.mark.parametrize("with_evidence", [False, True])
def test_clarification_is_valid_with_or_without_current_reference(with_evidence):
    answer = TaskAnswer(answer="需要确认预期", evidence_ids=[str(uuid4())] if with_evidence else [],
                        needs_clarification=True, question="你期望三项合计吗？")
    assert answer.needs_clarification


def test_real_connector_reinitializes_after_confirmed_revoke_with_COM_fixture(tmp_path, monkeypatch):
    """Exercise production connector lifecycle; synthetic COM modules, not Excel."""
    path = Path(__file__).resolve().parents[1] / "tools/local_excel_connector.py"
    spec = importlib.util.spec_from_file_location("review_connector_test", path)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    events = []
    book = SimpleNamespace(FullName=str(tmp_path / "sample.xlsx"), _oleobj_=object())
    sheet = SimpleNamespace(Name="销售明细", Parent=book, _oleobj_=object())
    def cell(address):
        return SimpleNamespace(CountLarge=1, Parent=sheet, address=address)
    sheet.Range = cell
    app_fixture = SimpleNamespace(ActiveWorkbook=book, ActiveSheet=sheet, CalculationState=0,
                                  ActiveWindow=SimpleNamespace(Hwnd=1), WorksheetFunction=object())
    com = ModuleType("pythoncom"); com.COINIT_APARTMENTTHREADED = 2
    com.CoInitializeEx = lambda mode: events.append("init")
    com.CoUninitialize = lambda: events.append("uninit")
    parent = ModuleType("win32com"); parent.__path__ = []
    client = ModuleType("win32com.client"); client.GetActiveObject = lambda name: app_fixture
    parent.client = client
    gui = ModuleType("win32gui"); gui.GetAncestor = lambda hwnd, mode: hwnd
    for name, value in {"pythoncom": com, "win32com": parent, "win32com.client": client, "win32gui": gui}.items():
        monkeypatch.setitem(sys.modules, name, value)
    CellData = make_dataclass("CellData", [(key, object) for key in (
        "address", "cell_type", "value", "has_formula", "formula", "is_error", "value2_raw", "display_text", "error_text")])
    def read(cell, functions):
        return CellData(cell.address, "number", 1, False, None, False, 1, "1", None)
    monkeypatch.setattr(module, "read_single_cell", read)
    connector = module.LocalExcelConnector()
    service = LocalTaskService(connector)
    draft = service.propose(**fields(tmp_path)); service.confirm(draft["draft"]["token"])
    service.read(); assert events == ["init"]
    service.revoke(); assert events == ["init", "uninit"] and connector._com is None
    with pytest.raises(ValueError): service.read()
    draft = service.propose(**fields(tmp_path))
    with pytest.raises(ValueError): service.read()
    service.confirm(draft["draft"]["token"])
    assert service.state()["reader_cleanup"] == "NOT_REQUESTED"
    service.read(); assert events == ["init", "uninit", "init"]
    service.close(); assert events == ["init", "uninit", "init", "uninit"]
