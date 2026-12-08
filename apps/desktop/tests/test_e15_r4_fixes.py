"""E15-R4 closeout regressions: small-window safety controls, redacted status,
observation-round synchronization, and unknown model send state."""
import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtTest import QTest

from followme_local.model_port import LocalRejection, ModelUnavailable
from test_model_analysis import service_with_model
from test_task_interaction_gui import app, create, finish
from test_local_setup_gui import wait


def test_small_window_safety_buttons_visible_and_operable(app, tmp_path):
    owner, client, service, fixture = create(tmp_path)
    try:
        owner.resize(640, 480)
        QTest.qWait(40)
        window_rect = owner.rect()
        for key in ("pause", "resume", "revoke"):
            widget = owner.buttons[key]
            assert widget.isVisible(), key
            assert widget.width() > 0, key
            top_left = widget.mapTo(owner, QPoint())
            assert window_rect.contains(QRect(top_left, widget.size())), key
        assert owner.buttons["pause"].isEnabled()
        owner.buttons["pause"].click()
        wait(lambda: not owner._busy)
        assert owner.buttons["resume"].isEnabled()
        owner.buttons["resume"].click()
        wait(lambda: not owner._busy)
        assert owner.buttons["revoke"].isEnabled()
        owner.buttons["revoke"].click()
        wait(lambda: not owner._busy)
        assert owner._state.get("state") == "REVOKED"
        assert not owner.buttons["revoke"].isEnabled()
    finally:
        finish(owner)


def test_status_and_card_use_redacted_error_summary(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        def fail(**kwargs):
            raise ModelUnavailable(
                "Authorization: Bearer secret123456 HTTP/1.1 500 provider body",
                request_sent=True)
        monkeypatch.setattr(fixture.model, "analyze", fail)
        owner._analyze()
        wait(lambda: not owner._busy)
        for text in (owner.status.text(), owner.error_panel.toPlainText()):
            assert "secret123456" not in text
            assert "provider body" not in text
        assert owner.error_panel.isVisible()
    finally:
        finish(owner)


def test_read_updates_collection_used_by_review(app, tmp_path):
    owner, client, service, fixture = create(tmp_path)
    try:
        before = service.state()["collection"]
        owner._call("READ")
        wait(lambda: not owner._busy)
        assert service.state()["collection"] == before + 1
        assert owner._state["collection"] == service.state()["collection"]
        owner.buttons["review_result"].click()
        assert f"读取轮次：{owner._state['collection']}" in owner.review_panel.toPlainText()
    finally:
        finish(owner)


def test_failed_read_does_not_update_collection(app, tmp_path):
    owner, client, service, fixture = create(tmp_path)
    try:
        before = owner._state["collection"]
        original = service.reader.read_cell
        def fail(*args):
            raise ValueError("fixture read failure")
        service.reader.read_cell = fail
        owner._call("READ")
        wait(lambda: not owner._busy)
        assert owner._state.get("collection") == before
        service.reader.read_cell = original
    finally:
        finish(owner)

def test_bare_value_error_from_model_analyze_is_unconfirmed(tmp_path, monkeypatch):
    service, fixture = service_with_model(tmp_path)
    service.set_cloud(True)
    service.read()
    def fail(**kwargs):
        raise ValueError("boom")
    monkeypatch.setattr(fixture.model, "analyze", fail)
    with pytest.raises(LocalRejection) as error:
        service.analyze()
    assert error.value.code == "MODEL_RESPONSE_INVALID"
    assert error.value.request_sent == "UNKNOWN"


def test_bare_value_error_from_model_respond_is_unconfirmed(tmp_path, monkeypatch):
    service, fixture = service_with_model(tmp_path)
    service.set_cloud(True)
    service.read()
    def fail(**kwargs):
        raise ValueError("boom")
    monkeypatch.setattr(fixture.model, "respond", fail)
    with pytest.raises(LocalRejection) as error:
        service.ask("问题")
    assert error.value.code == "MODEL_RESPONSE_INVALID"
    assert error.value.request_sent == "UNKNOWN"