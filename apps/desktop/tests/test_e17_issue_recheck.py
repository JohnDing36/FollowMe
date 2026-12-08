"""E17: explicit post-edit AI recheck, offline fixtures only."""
import pytest

from followme_local.model_port import ModelUnavailable
from test_model_analysis import service_with_model, valid_advice
from test_e16_problem_cards import _issue, _advice, _source
from test_task_interaction_gui import app, create, finish
from test_local_setup_gui import wait
from test_local_authority import fields


def _setup(tmp_path):
    service, fixture = service_with_model(tmp_path)
    service.set_cloud(True)
    service.read()
    return service, fixture


def _old_analysis(service, fixture, monkeypatch, issue_type="旧类型", reason="旧原因"):
    source = _source(service)
    issue = _issue(source, issue_type=issue_type, reason=reason)
    monkeypatch.setattr(fixture.model, "analyze", lambda **kwargs: _advice(source, [issue]))
    result = service.analyze()
    assert result["diagnostics_status"] == "PROVIDED"
    return source


def test_read_retains_only_position_summary_and_analyze_compares(tmp_path, monkeypatch):
    service, fixture = _setup(tmp_path)
    _old_analysis(service, fixture, monkeypatch)
    read = service.read()
    assert read["recheck_context"]["issues"][0]["address"] == "B5"
    assert read["recheck_context"]["issues"][0]["issue_type"] == "旧类型"
    source = _source(service)
    new = _issue(source, issue_type="新类型", reason="完全不同的措辞")
    monkeypatch.setattr(fixture.model, "analyze", lambda **kwargs: _advice(source, [new]))
    result = service.analyze()
    row = result["recheck"][0]
    assert row["outcome"] == "still_reported"
    assert row["old_issue_type"] == "旧类型"
    assert row["address"] == "B5"
    assert result["task_completed"] is False


def test_empty_new_list_is_not_reported_not_fixed(tmp_path, monkeypatch):
    service, fixture = _setup(tmp_path)
    _old_analysis(service, fixture, monkeypatch)
    service.read()
    source = _source(service)
    monkeypatch.setattr(fixture.model, "analyze", lambda **kwargs: _advice(source, []))
    result = service.analyze()
    assert result["diagnostics_status"] == "EMPTY"
    assert result["recheck"][0]["outcome"] == "not_reported"
    assert result["recheck"][0]["reason"] == "no_issues_reported"
    assert result["task_completed"] is False


def test_not_provided_is_cannot_determine(tmp_path, monkeypatch):
    service, fixture = _setup(tmp_path)
    _old_analysis(service, fixture, monkeypatch)
    service.read()
    source = _source(service)
    monkeypatch.setattr(fixture.model, "analyze", lambda **kwargs: _advice(source, "missing"))
    result = service.analyze()
    assert result["diagnostics_status"] == "NOT_PROVIDED"
    assert result["recheck"][0]["outcome"] == "cannot_determine"
    assert result["recheck"][0]["reason"] == "diagnostics_not_provided"


def test_different_address_is_not_reported_not_fixed(tmp_path, monkeypatch):
    service, fixture = _setup(tmp_path)
    _old_analysis(service, fixture, monkeypatch)
    service.read()
    by_addr = {s.cells[0].ref.address: str(s.id) for s in service._snapshots}
    new = _issue(by_addr["B3"], issue_type="另一个位置的疑点")
    monkeypatch.setattr(fixture.model, "analyze",
                        lambda **kwargs: _advice(by_addr["B5"], [new]))
    result = service.analyze()
    assert result["recheck"][0]["address"] == "B5"
    assert result["recheck"][0]["outcome"] == "not_reported"


def test_partial_read_keeps_context_and_marks_position_not_read(tmp_path, monkeypatch):
    service, fixture = _setup(tmp_path)
    _old_analysis(service, fixture, monkeypatch)
    read = service.read(addresses=["B2", "B3"])
    assert read["recheck_context"]["issues"][0]["address"] == "B5"
    source = next(str(s.id) for s in service._snapshots if s.cells[0].ref.address == "B2")
    advice = valid_advice(source, "B2")
    advice["issues"] = []
    monkeypatch.setattr(fixture.model, "analyze", lambda **kwargs: advice)
    result = service.analyze()
    assert result["recheck"][0]["outcome"] == "cannot_determine"
    assert result["recheck"][0]["reason"] == "position_not_reread"


def test_permission_change_invalidates_recheck_context(tmp_path, monkeypatch):
    service, fixture = _setup(tmp_path)
    _old_analysis(service, fixture, monkeypatch)
    service.set_cloud(False)
    service.set_cloud(True)
    read = service.read()
    assert read["recheck_context"] is None


def test_read_does_not_send_model_request(tmp_path, monkeypatch):
    service, fixture = _setup(tmp_path)
    _old_analysis(service, fixture, monkeypatch)
    before = len(fixture.calls)
    service.read()
    assert len(fixture.calls) == before


def test_failure_keeps_old_context_for_unavailable_display(tmp_path, monkeypatch):
    service, fixture = _setup(tmp_path)
    _old_analysis(service, fixture, monkeypatch)
    service.read()
    monkeypatch.setattr(fixture.model, "analyze",
                        lambda **kwargs: (_ for _ in ()).throw(
                            ModelUnavailable("test", request_sent=True, code="MODEL_HTTP_ERROR")))
    with pytest.raises(ModelUnavailable):
        service.analyze()
    assert service._pending_recheck is not None


def test_ui_clears_old_cards_and_shows_recheck(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        old_source = _source(service)
        monkeypatch.setattr(fixture.model, "analyze",
                            lambda **kwargs: _advice(old_source, [_issue(old_source)]))
        owner._analyze()
        wait(lambda: not owner._busy)
        assert owner._issues
        owner._call("READ")
        wait(lambda: not owner._busy)
        assert owner._issues == [] and owner._advice is None
        assert not owner.buttons["issue_evidence"].isEnabled()
        assert "已失效" in owner.recheck_label.text()
        new_source = _source(service)
        monkeypatch.setattr(fixture.model, "analyze",
                            lambda **kwargs: _advice(new_source, [_issue(new_source, issue_type="新措辞")]))
        owner._analyze()
        wait(lambda: not owner._busy)
        assert "该位置本次仍有疑点" in owner.recheck_label.text()
        assert "同一问题" in owner.recheck_label.text()
    finally:
        finish(owner)


def test_ui_empty_shows_not_reported_not_fixed(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        old_source = _source(service)
        monkeypatch.setattr(fixture.model, "analyze",
                            lambda **kwargs: _advice(old_source, [_issue(old_source)]))
        owner._analyze()
        wait(lambda: not owner._busy)
        owner._call("READ")
        wait(lambda: not owner._busy)
        new_source = _source(service)
        monkeypatch.setattr(fixture.model, "analyze", lambda **kwargs: _advice(new_source, []))
        owner._analyze()
        wait(lambda: not owner._busy)
        text = owner.recheck_label.text()
        assert "本次未再报告该位置的疑点" in text
        assert "不等于已修复" in text
    finally:
        finish(owner)


def test_ui_not_provided_shows_cannot_determine(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        old_source = _source(service)
        monkeypatch.setattr(fixture.model, "analyze",
                            lambda **kwargs: _advice(old_source, [_issue(old_source)]))
        owner._analyze()
        wait(lambda: not owner._busy)
        owner._call("READ")
        wait(lambda: not owner._busy)
        new_source = _source(service)
        monkeypatch.setattr(fixture.model, "analyze", lambda **kwargs: _advice(new_source, "missing"))
        owner._analyze()
        wait(lambda: not owner._busy)
        assert "无法判断" in owner.recheck_label.text()
    finally:
        finish(owner)


def test_repeated_read_retains_context(tmp_path, monkeypatch):
    service, fixture = _setup(tmp_path)
    _old_analysis(service, fixture, monkeypatch)
    assert service.read()["recheck_context"] is not None
    second = service.read()
    assert second["recheck_context"]["issues"][0]["address"] == "B5"
    source = _source(service)
    monkeypatch.setattr(fixture.model, "analyze", lambda **kwargs: _advice(source, []))
    result = service.analyze()
    assert result["recheck"][0]["outcome"] == "not_reported"


def test_form_change_clears_context(tmp_path, monkeypatch):
    service, fixture = _setup(tmp_path)
    _old_analysis(service, fixture, monkeypatch)
    service.read()
    assert service._pending_recheck is not None
    service.propose(**fields(tmp_path))
    assert service._pending_recheck is None


def test_pause_clears_context(tmp_path, monkeypatch):
    service, fixture = _setup(tmp_path)
    _old_analysis(service, fixture, monkeypatch)
    service.read()
    assert service._pending_recheck is not None
    service.pause()
    assert service._pending_recheck is None


def test_ui_success_then_failure_does_not_keep_old_success_label(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        old_source = _source(service)
        monkeypatch.setattr(fixture.model, "analyze",
                            lambda **kwargs: _advice(old_source, [_issue(old_source)]))
        owner._analyze()
        wait(lambda: not owner._busy)
        owner._call("READ")
        wait(lambda: not owner._busy)
        new_source = _source(service)
        monkeypatch.setattr(fixture.model, "analyze", lambda **kwargs: _advice(new_source, []))
        owner._analyze()
        wait(lambda: not owner._busy)
        assert "本次未再报告该位置的疑点" in owner.recheck_label.text()
        monkeypatch.setattr(fixture.model, "analyze",
                            lambda **kwargs: (_ for _ in ()).throw(
                                ModelUnavailable("test", request_sent=True, code="MODEL_HTTP_ERROR")))
        owner._analyze()
        wait(lambda: not owner._busy)
        text = owner.recheck_label.text()
        assert "本次未再报告该位置的疑点" not in text
        assert "无法判断" in text
    finally:
        finish(owner)


def test_ui_repeated_read_keeps_context(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        old_source = _source(service)
        monkeypatch.setattr(fixture.model, "analyze",
                            lambda **kwargs: _advice(old_source, [_issue(old_source)]))
        owner._analyze()
        wait(lambda: not owner._busy)
        owner._call("READ")
        wait(lambda: not owner._busy)
        owner._call("READ")
        wait(lambda: not owner._busy)
        assert service._pending_recheck is not None
        new_source = _source(service)
        monkeypatch.setattr(fixture.model, "analyze", lambda **kwargs: _advice(new_source, []))
        owner._analyze()
        wait(lambda: not owner._busy)
        assert "本次未再报告该位置的疑点" in owner.recheck_label.text()
    finally:
        finish(owner)


def test_ui_discarded_read_shows_cannot_determine(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        old_source = _source(service)
        monkeypatch.setattr(fixture.model, "analyze",
                            lambda **kwargs: _advice(old_source, [_issue(old_source)]))
        owner._analyze()
        wait(lambda: not owner._busy)
        owner._call("READ")
        wait(lambda: not owner._busy)
        owner._form_dirty = True
        owner._call("READ")
        wait(lambda: not owner._busy)
        assert "无法判断" in owner.recheck_label.text()
    finally:
        finish(owner)


def test_ui_read_failure_shows_cannot_determine(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        old_source = _source(service)
        monkeypatch.setattr(fixture.model, "analyze",
                            lambda **kwargs: _advice(old_source, [_issue(old_source)]))
        owner._analyze()
        wait(lambda: not owner._busy)
        owner._call("READ")
        wait(lambda: not owner._busy)
        monkeypatch.setattr(service, "read",
                            lambda **kwargs: (_ for _ in ()).throw(ValueError("read failed")))
        owner._call("READ")
        wait(lambda: not owner._busy)
        assert "无法判断" in owner.recheck_label.text()
    finally:
        finish(owner)


def test_ignored_old_issue_is_not_treated_as_fixed(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        old_source = _source(service)
        monkeypatch.setattr(fixture.model, "analyze",
                            lambda **kwargs: _advice(old_source, [_issue(old_source)]))
        owner._analyze()
        wait(lambda: not owner._busy)
        owner._issue_ignore()
        owner._call("READ")
        wait(lambda: not owner._busy)
        new_source = _source(service)
        monkeypatch.setattr(fixture.model, "analyze", lambda **kwargs: _advice(new_source, []))
        owner._analyze()
        wait(lambda: not owner._busy)
        text = owner.recheck_label.text()
        assert "本次未再报告该位置的疑点" in text
        assert "本次已忽略" not in text
        assert "不等于已修复" in text
    finally:
        finish(owner)


def test_ui_failure_shows_cannot_determine(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        old_source = _source(service)
        monkeypatch.setattr(fixture.model, "analyze",
                            lambda **kwargs: _advice(old_source, [_issue(old_source)]))
        owner._analyze()
        wait(lambda: not owner._busy)
        owner._call("READ")
        wait(lambda: not owner._busy)
        monkeypatch.setattr(fixture.model, "analyze",
                            lambda **kwargs: (_ for _ in ()).throw(
                                ModelUnavailable("test", request_sent=True, code="MODEL_HTTP_ERROR")))
        owner._analyze()
        wait(lambda: not owner._busy)
        assert "无法判断" in owner.recheck_label.text()
    finally:
        finish(owner)