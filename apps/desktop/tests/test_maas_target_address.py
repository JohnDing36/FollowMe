"""Regression for the MaaS integration: an advice step must operate on the
same cell it cites. Model, authority and UI all reject mismatched pairs."""
import json
from uuid import uuid4
import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtTest import QTest

from followme_local.model_client import OpenAICompatibleModel
from followme_local.model_port import ModelSettings, ModelUnavailable
from test_model_analysis import completion, service_with_model, valid_advice
from test_task_interaction_gui import app, create, finish
from test_local_setup_gui import wait


def settings():
    return ModelSettings.from_mapping(dict(MAAS_BASE_URL="https://example.invalid/v1",
        MAAS_MODEL="test", MAAS_API_KEY="not-a-real-test-key"))


def observations(*pairs):
    return tuple(json.dumps(dict(evidence_id=evidence_id, address=address))
                 for evidence_id, address in pairs)


def test_model_rejects_step_that_cites_the_referenced_cell_but_edits_another():
    b4, b5 = str(uuid4()), str(uuid4())
    advice = valid_advice(b4, "B5")
    advice["steps"][0]["text"] = "在B5把求和范围改为=SUM(B2:B4)"
    model = OpenAICompatibleModel(settings(), sender=lambda *args: completion(advice))
    with pytest.raises(ModelUnavailable):
        model.analyze(task_instruction="合计应包含B4",
                      authorized_snapshot_json=observations((b4, "B4"), (b5, "B5")))
    assert not model.status()["verified_call"]


def test_model_accepts_matching_step_and_rejects_invalid_addresses():
    b5 = str(uuid4())
    model = OpenAICompatibleModel(settings(), sender=lambda *args: completion(valid_advice(b5, "B5")))
    result = model.analyze(task_instruction="检查B5", authorized_snapshot_json=observations((b5, "B5")))
    assert result["steps"][0]["target_address"] == "B5"


    for address in ("b5", "$B$5", "XFE1", "B0", "B1048577"):
        bad = valid_advice(b5, address)
        with pytest.raises(ModelUnavailable):
            OpenAICompatibleModel(settings(), sender=lambda *args, payload=bad: completion(payload)).analyze(
                task_instruction="test", authorized_snapshot_json=observations((b5, "B5")))

    # Omitted address is allowed: the authority derives it from the evidence id.
    missing = valid_advice(b5, "B5")
    del missing["steps"][0]["target_address"]
    result = OpenAICompatibleModel(settings(), sender=lambda *args: completion(missing)).analyze(
        task_instruction="test", authorized_snapshot_json=observations((b5, "B5")))
    assert "target_address" not in result["steps"][0]

    # Explicit empty values are rejected, never silently repaired or derived.
    for empty in (None, "", "   "):
        bad = valid_advice(b5, "B5")
        bad["steps"][0]["target_address"] = empty
        with pytest.raises(ModelUnavailable):
            OpenAICompatibleModel(settings(), sender=lambda *args, payload=bad: completion(payload)).analyze(
                task_instruction="test", authorized_snapshot_json=observations((b5, "B5")))


def test_authority_derives_omitted_address_and_marks_origin(tmp_path, monkeypatch):
    service, fixture = service_with_model(tmp_path)
    service.set_cloud(True)
    service.read()
    b5 = next(str(s.id) for s in service._snapshots if s.cells[0].ref.address == "B5")
    advice = valid_advice(b5, "B5")
    del advice["steps"][0]["target_address"]
    monkeypatch.setattr(fixture.model, "analyze", lambda **kwargs: advice)
    result = service.analyze()
    step = result["steps"][0]
    assert step["target_address"] == "B5"
    assert step["target_address_source"] == "DERIVED"


def test_authority_marks_model_supplied_address_as_model_origin(tmp_path):
    service, fixture = service_with_model(tmp_path)
    service.set_cloud(True)
    service.read()
    result = service.analyze()
    step = result["steps"][0]
    assert step["target_address"] == "B5"
    assert step["target_address_source"] == "MODEL"


def test_authority_independently_rejects_mismatched_pair(tmp_path, monkeypatch):
    service, fixture = service_with_model(tmp_path)
    service.set_cloud(True)
    service.read()
    b4 = next(str(s.id) for s in service._snapshots if s.cells[0].ref.address == "B4")
    monkeypatch.setattr(fixture.model, "analyze", lambda **kwargs: valid_advice(b4, "B5"))
    with pytest.raises(ValueError, match="目标地址"):
        service.analyze()
    assert service._analysis is None


def test_ui_rejects_analysis_payload_with_wrong_target_address_FI(app, tmp_path):
    owner, client, service, fixture = create(tmp_path, deferred=True)
    try:
        client.defer = True
        owner._analyze()
        op, params, future = client.pending.pop(0)
        assert op == "ANALYZE"
        payload = service.analyze()
        payload["steps"][0]["target_address"] = "B4"
        future.set_result(payload)
        wait(lambda: not owner._busy)
        assert owner._advice is None and not owner.ai_panel.toPlainText()
        assert "已丢弃" in owner.status.text()
        assert not owner.buttons["hint"].isEnabled() and not owner.buttons["objection"].isEnabled()
    finally:
        finish(owner)


def test_ui_shows_target_and_discards_late_mismatch(app, tmp_path):
    owner, client, service, fixture = create(tmp_path)
    try:
        owner._analyze()
        wait(lambda: not owner._busy)
        assert owner._advice is not None and "建议目标：B5" in owner.ai_panel.toPlainText()
        owner._next_advice()
        assert "目标单元格：B5" in owner.ai_panel.toPlainText()
        owner._advice["steps"][0]["target_address"] = "B4"
        owner._advice_step = -1
        owner._next_advice()
        assert owner._advice is None and "不一致" in owner.status.text()
    finally:
        finish(owner)


def test_local_review_uses_published_evidence_without_model_or_state_change(app, tmp_path):
    owner, client, service, fixture = create(tmp_path)
    try:
        assert owner.buttons["review_result"].isEnabled()
        before = (service.state()["state"], service.state()["permission_version"])
        calls = len(fixture.calls)
        owner.buttons["review_result"].click()
        text = owner.review_panel.toPlainText()
        assert "结果位置 B5" in text and "没有判断" in text and "任务完成" in text, (
            text, owner.status.text(), len(owner._observation_cells), owner._observation_context)
        assert "本地证据盘点，未判定任务完成" in text
        assert "原文照录" in text and "目标：核对销售合计" in text and "读取轮次：" in text
        assert len(fixture.calls) == calls
        assert (service.state()["state"], service.state()["permission_version"]) == before
        assert not owner._advice
    finally:
        finish(owner)


def test_objection_prefills_without_sending(app, tmp_path):
    owner, client, service, fixture = create(tmp_path)
    try:
        assert not owner.buttons["objection"].isEnabled()
        owner._analyze()
        wait(lambda: not owner._busy)
        assert owner.buttons["objection"].isEnabled()
        calls = len(fixture.calls)
        owner.buttons["objection"].click()
        assert owner._chat.isVisible()
        assert "异议" in owner._chat.entry.text() and "B5" in owner._chat.entry.text()
        assert "不会自动发送" in owner.status.text()
        assert len(fixture.calls) == calls
    finally:
        finish(owner)


def test_error_card_is_shown_and_cleared_on_successful_read(app, tmp_path):
    owner, client, service, fixture = create(tmp_path)
    try:
        original = service.reader.read_cell
        def fail(ref, stop):
            raise ValueError("fixture read failure")
        service.reader.read_cell = fail
        owner._call("READ")
        wait(lambda: not owner._busy)
        assert owner.error_panel.isVisible()
        assert "本次读取未发布" in owner.error_panel.toPlainText()
        service.reader.read_cell = original
        owner._call("READ")
        wait(lambda: not owner._busy)
        assert not owner.error_panel.isVisible() and not owner.error_panel.toPlainText()
    finally:
        finish(owner)

def test_small_main_window_review_and_objection_are_reachable_by_scroll(app, tmp_path):
    owner, client, service, fixture = create(tmp_path)
    try:
        owner.resize(640, 480)
        QTest.qWait(40)
        viewport = owner.content_scroll.viewport()
        for key in ("review_result", "objection"):
            widget = owner.buttons[key]
            owner.content_scroll.ensureWidgetVisible(widget)
            QTest.qWait(40)
            assert viewport.rect().contains(QRect(widget.mapTo(viewport, QPoint()), widget.size()))
        owner._analyze()
        wait(lambda: not owner._busy)
        assert owner.buttons["objection"].isEnabled()
        assert owner.buttons["review_result"].isEnabled()
    finally:
        finish(owner)

def test_ui_shows_derived_origin(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        b5 = next(str(s.id) for s in service._snapshots if s.cells[0].ref.address == "B5")
        advice = valid_advice(b5, "B5")
        del advice["steps"][0]["target_address"]
        monkeypatch.setattr(fixture.model, "analyze", lambda **kwargs: advice)
        owner._analyze()
        wait(lambda: not owner._busy)
        assert owner._advice is not None
        assert "B5（本地派生）" in owner.ai_panel.toPlainText()
        assert owner.buttons["objection"].isEnabled()
    finally:
        finish(owner)


def test_objection_rejects_stale_advice_context_without_sending(app, tmp_path):
    owner, client, service, fixture = create(tmp_path)
    try:
        owner._analyze()
        wait(lambda: not owner._busy)
        owner._show_objection()
        assert owner._objection_context
        message = owner._chat.entry.text()
        calls = len(fixture.calls)
        owner._objection_context["collection"] = (owner._advice.get("collection") or 0) + 1
        assert not owner.submit_question(message)
        assert "上下文已变化" in owner.status.text()
        assert len(fixture.calls) == calls
    finally:
        finish(owner)


def test_small_window_error_card_keeps_review_and_objection_reachable(app, tmp_path):
    owner, client, service, fixture = create(tmp_path)
    try:
        owner.resize(640, 480)
        QTest.qWait(40)
        owner._show_error_card("READ", "fixture read failure " + "x" * 800)
        QTest.qWait(40)
        assert owner.error_panel.isVisible()
        viewport = owner.content_scroll.viewport()
        for key in ("review_result", "objection"):
            widget = owner.buttons[key]
            owner.content_scroll.ensureWidgetVisible(widget)
            QTest.qWait(40)
            assert viewport.rect().contains(QRect(widget.mapTo(viewport, QPoint()), widget.size()))
    finally:
        finish(owner)


def test_advice_actions_do_not_overflow_small_viewport(app, tmp_path):
    owner, client, service, fixture = create(tmp_path)
    try:
        owner.resize(640, 480)
        QTest.qWait(40)
        viewport = owner.content_scroll.viewport()
        for key in ("hint", "next_step", "review_result", "objection"):
            widget = owner.buttons[key]
            right = widget.mapTo(viewport, QPoint()).x() + widget.width()
            assert right <= viewport.width() + 1, (key, right, viewport.width())
    finally:
        finish(owner)

def test_ui_error_card_shows_confirmed_sent_state(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        def fail(**kwargs):
            raise ModelUnavailable("模型服务返回HTTP 401", request_sent=True)
        monkeypatch.setattr(fixture.model, "analyze", fail)
        owner._analyze()
        wait(lambda: not owner._busy)
        text = owner.error_panel.toPlainText()
        assert owner.error_panel.isVisible()
        assert "已发送到模型服务" in text and "无法撤回" in text
        assert "not-a-real-test-key" not in text
    finally:
        finish(owner)


def test_ui_error_card_shows_unknown_send_state(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        def fail(**kwargs):
            raise ModelUnavailable("模型连接失败或超时", request_sent="UNKNOWN")
        monkeypatch.setattr(fixture.model, "analyze", fail)
        owner._analyze()
        wait(lambda: not owner._busy)
        text = owner.error_panel.toPlainText()
        assert "可能已发送" in text and "无法确认" in text
    finally:
        finish(owner)