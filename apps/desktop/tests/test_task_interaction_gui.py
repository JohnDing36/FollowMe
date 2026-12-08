import json
import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from followme_ui.local_preferences import load_level, save_level
from followme_ui.local_setup import TaskSetupWindow
from test_local_setup_gui import FakeClient, DeferredClient, wait
from test_model_analysis import completion, service_with_model


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance() or QApplication([])
    instance.setQuitOnLastWindowClosed(False)
    return instance


def create(tmp_path, deferred=False):
    service, fixture = service_with_model(tmp_path)
    service.set_cloud(True)
    client = (DeferredClient if deferred else FakeClient)(service)
    owner = TaskSetupWindow(client, tmp_path)
    owner.show(); wait(lambda: not owner._busy)
    owner._call("READ"); wait(lambda: not owner._busy)
    owner.show_floating()
    return owner, client, service, fixture


def finish(owner):
    owner.close(); wait(lambda: owner._closed)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_invalid_analysis_keeps_reason_and_explicit_retry_can_publish_hint(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    calls = []

    def sender(*args):
        calls.append(args)
        if len(calls) == 1:
            return completion({"steps": []})
        return completion(dict(summary="已有明细", hint="在明细下方新增合计行。", steps=[],
                               issues=[], needs_clarification=False, question=""))

    monkeypatch.setattr(fixture.model, "_sender", sender)
    try:
        panel = owner._floating
        panel.buttons["analyze"].click()
        wait(lambda: not owner._busy and bool(owner._analysis_failure))
        assert service.state()["quota"]["degraded"] and len(calls) == 1
        owner.buttons["read"].click()
        wait(lambda: not owner._busy and owner.table.rowCount() == 4)
        assert len(calls) == 1
        assert "回复结构不符合契约" in panel.status_label.text()
        assert "回复结构不符合契约" in owner.error_panel.toPlainText()
        assert panel.buttons["analyze"].text() == "重试分析当前观测"
        assert panel.buttons["analyze"].isEnabled()
        assert not panel.buttons["hint"].isEnabled() and not panel.buttons["guide_now"].isEnabled()
        panel.buttons["analyze"].click()
        wait(lambda: not owner._busy and owner._advice is not None)
        assert len(calls) == 2 and service.state()["quota"]["used"] == 2
        assert service.state()["quota"]["degraded"] is None
        panel.buttons["hint"].click()
        assert "在明细下方新增合计行" in panel.advice_label.text()
        assert panel.buttons["hint"].isEnabled() and not panel.buttons["guide_now"].isEnabled()
    finally:
        finish(owner)


def test_conflicting_model_reply_shows_clarification_without_guidance(app, tmp_path, monkeypatch):
    owner, _, service, fixture = create(tmp_path)
    calls = []
    question = "合计是否应包含此前未录入的项目？"

    def sender(url, body, headers, timeout):
        calls.append(True)
        payload = json.loads(json.loads(body)["messages"][1]["content"])
        observed = payload["observations"][-2:]
        steps = [dict(text="不要发布此步骤", done_when="复核结果", target_evidence_id=cell["evidence_id"])
                 for cell in observed]
        return completion(dict(summary="不要发布此摘要", hint="不要发布此方向", steps=steps,
                               needs_clarification=True, question=question))

    monkeypatch.setattr(fixture.model, "_sender", sender)
    try:
        panel = owner._floating
        panel.buttons["analyze"].click()
        wait(lambda: not owner._busy and owner._advice is not None)
        assert question in panel.advice_label.text()
        panel.buttons["hint"].click()
        assert question in panel.advice_label.text()
        assert "不要发布" not in panel.advice_label.text()
        assert not panel.buttons["guide_now"].isEnabled()
        assert not owner._guidance.active and not owner.guide.overlay.isVisible()
        assert service.state()["quota"]["degraded"] is None
        assert service.state()["quota"]["used"] == len(calls) == 1
    finally:
        finish(owner)


def test_float_and_dialog_send_same_task_and_clear_after_reread(app, tmp_path):
    owner, client, service, fixture = create(tmp_path)
    try:
        floating = owner._floating
        floating.question.setText("为何B5有问题？")
        assert floating.send_question.isEnabled()
        QTest.mouseClick(floating.send_question, Qt.MouseButton.LeftButton)
        wait(lambda: not owner._busy)
        assert owner._chat is None
        assert len(fixture.calls) == 1 and floating.messages_layout.count() == 2
        assert "非真实AI" in floating.messages_layout.itemAt(1).widget().text()
        QTest.mouseClick(floating.open_chat, Qt.MouseButton.LeftButton)
        assert owner._chat.isVisible() and len(fixture.calls) == 1
        assert "非真实AI" in owner._chat.transcript.toPlainText() and "B5" in owner._chat.transcript.toPlainText()
        assert not floating.question.text()
        owner._chat.entry.setText("<b>我用了另一种方法</b>")
        assert owner._chat.send.isEnabled()
        QTest.mouseClick(owner._chat.send, Qt.MouseButton.LeftButton)
        wait(lambda: not owner._busy)
        assert "<b>我用了另一种方法</b>" in owner._chat.transcript.toPlainText()
        data = json.loads(fixture.calls[-1][1]["messages"][1]["content"])
        assert len(data["history"]) == 2
        owner._chat.close()
        assert service.state()["state"] == "ACTIVE"
        owner._call("READ"); wait(lambda: not owner._busy)
        assert not owner._chat_messages and not service._conversation
        assert floating.messages_layout.count() == 0
        assert not owner._chat.transcript.toPlainText()
        assert not list(tmp_path.glob("*.json"))
    finally: finish(owner)


@pytest.mark.parametrize("stop", ["PAUSE", "REVOKE", "SET_CLOUD"])
def test_pending_chat_stop_discards_late_answer_and_preserves_stop_status(app, tmp_path, stop):
    owner, client, service, fixture = create(tmp_path, deferred=True)
    try:
        client.defer = True
        owner.show_chat()
        assert owner.submit_question("question")
        owner._call(stop, {"allow": False} if stop == "SET_CLOUD" else None)
        owner.guide.message.emit("expired")
        assert "尚未确认" in owner.status.text()
        assert not owner._chat.send.isEnabled() and not owner._floating.send_question.isEnabled()
        client.complete_next(); QTest.qWait(25)
        assert "已丢弃" in owner.status.text() and not owner._chat_messages
        client.complete_next(); wait(lambda: not owner._busy)
        assert not service._conversation and not owner._chat_messages
        assert not owner.submit_question("late")
    finally: finish(owner)


def test_chat_gate_rechecks_versions_and_unavailable_model_without_calls(app, tmp_path):
    owner, client, service, fixture = create(tmp_path)
    try:
        owner._state["permission_version"] += 1
        assert not owner.submit_question("stale")
        owner._state["permission_version"] -= 1
        owner._state["model_status"] = "NOT_CONNECTED"
        owner.show_chat()
        owner._chat.entry.setText("draft only")
        assert not owner._chat.send.isEnabled() and "不会返回预设答案" in owner._chat.status.text()
        assert not fixture.calls
    finally: finish(owner)


@pytest.mark.parametrize("level,expected", [("quiet", [False, False]), ("moderate", [False, True]), ("active", [True, True])])
def test_help_intensity_uses_failures_not_inactivity_and_saves_only_preference(app, tmp_path, level, expected):
    owner, client, service, fixture = create(tmp_path)
    try:
        owner.show_settings()
        owner._settings.level.setCurrentIndex(owner._settings.level.findData(level))
        owner._settings.save.click()
        assert load_level(tmp_path) == level
        assert json.loads((tmp_path / "ui-preferences.local.json").read_text()) == {"help_level": level}
        original = service.reader.read_cell
        def fail(*args): raise ValueError("test read failure")
        service.reader.read_cell = fail
        for expected_invite in expected:
            owner._call("READ"); wait(lambda: not owner._busy)
            assert bool(owner._invitation) is expected_invite
            assert "test read failure" in owner.status.text()
        assert not fixture.calls
        service.reader.read_cell = original
        owner._call("READ"); wait(lambda: not owner._busy)
        assert not owner._invitation
    finally: finish(owner)


@pytest.mark.parametrize("width,height", [(320, 420), (360, 480)])
def test_new_navigation_does_not_hide_float_safety_buttons(app, tmp_path, width, height):
    owner, client, service, fixture = create(tmp_path)
    try:
        panel = owner._floating
        panel.resize(width, height); QTest.qWait(40)
        for widget in [panel.buttons[k] for k in ("pause", "resume", "revoke")] + [panel.open_chat, panel.open_settings]:
            bounds = QRect(widget.mapTo(panel, QPoint(0, 0)), widget.size())
            assert panel.rect().contains(bounds) and widget.visibleRegion().contains(widget.rect())
        assert panel.width() == width and panel.height() == height
    finally: finish(owner)


def test_preference_loader_falls_back_without_loading_task_data(tmp_path):
    path = tmp_path / "ui-preferences.local.json"
    path.write_text('{"help_level":"active","task":"private"}')
    assert load_level(tmp_path) == "moderate"
    path.write_text("x" * 4097)
    assert load_level(tmp_path) == "moderate"
    save_level(tmp_path, "quiet")
    assert load_level(tmp_path) == "quiet"
