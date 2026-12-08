"""E16: model-suspected issue cards, separate from operation-failure cards.

All tests use offline fixtures; no provider or real Excel is touched.
"""
from uuid import uuid4

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtTest import QTest

from followme_local.model_port import LocalRejection
from test_model_analysis import service_with_model, valid_advice
from test_task_interaction_gui import app, create, finish
from test_local_setup_gui import wait


def _issue(source, **overrides):
    item = dict(target_evidence_id=source, issue_type="公式范围",
                reason="B5公式仅覆盖B2:B3，可能遗漏B4",
                impact="三项合计可能少计100",
                uncertainty="需人工确认是否应包含B4")
    item.update(overrides)
    return item


def _advice(source, issues="missing"):
    advice = valid_advice(source, "B5")
    if issues != "missing":
        advice["issues"] = issues
    return advice


def _source(service):
    return next(str(s.id) for s in service._snapshots if s.cells[0].ref.address == "B5")


def _analyze(tmp_path, monkeypatch, issues):
    service, fixture = service_with_model(tmp_path)
    service.set_cloud(True)
    service.read()
    source = _source(service)
    value = issues(source) if callable(issues) else issues
    monkeypatch.setattr(fixture.model, "analyze", lambda **kwargs: _advice(source, value))
    return service, fixture, service.analyze(), source


def test_missing_diagnostics_is_not_provided(tmp_path, monkeypatch):
    service, _, result, _ = _analyze(tmp_path, monkeypatch, "missing")
    assert result["diagnostics_status"] == "NOT_PROVIDED"
    assert result["issues"] is None
    assert result["task_completed"] is False


def test_explicit_empty_issue_list_is_not_proof_of_correctness(tmp_path, monkeypatch):
    service, _, result, _ = _analyze(tmp_path, monkeypatch, [])
    assert result["diagnostics_status"] == "EMPTY"
    assert result["issues"] == []


def test_valid_issue_derives_target_and_keeps_uncertainty(tmp_path, monkeypatch):
    service, _, result, source = _analyze(tmp_path, monkeypatch, lambda s: [_issue(s)])
    assert result["diagnostics_status"] == "PROVIDED"
    issue = result["issues"][0]
    assert issue["target_address"] == "B5"
    assert issue["target_address_source"] == "DERIVED"
    assert issue["target_evidence_id"] == source
    assert "可能遗漏" in issue["reason"] and issue["impact"] and issue["uncertainty"]


def test_unknown_issue_evidence_rejected_at_issue_branch(tmp_path, monkeypatch):
    # steps keep the current valid B5 evidence so the run must reach the issue
    # validation branch; only the issue UUID is unknown.
    service, _, _, source = _analyze(tmp_path, monkeypatch, "missing")
    service._analysis = None
    bad = _advice(source, [_issue(str(uuid4()))])
    monkeypatch.setattr(service.model, "analyze", lambda **kwargs: bad)
    with pytest.raises(LocalRejection) as error:
        service.analyze()
    assert error.value.code == "EVIDENCE_MISMATCH"
    assert "疑点" in str(error.value)  # distinguishes the issue branch from the step branch
    assert service._analysis is None


def test_duplicate_issue_is_deduplicated_within_one_analysis(tmp_path, monkeypatch):
    service, _, result, source = _analyze(tmp_path, monkeypatch, lambda s: [_issue(s), _issue(s)])
    assert result["diagnostics_status"] == "PROVIDED"
    assert len(result["issues"]) == 1


def test_invalid_issue_structure_fails_closed(tmp_path, monkeypatch):
    service, _, _, source = _analyze(tmp_path, monkeypatch, "missing")
    service._analysis = None
    bad = _advice(source, [_issue(source, extra_action="write")])
    monkeypatch.setattr(service.model, "analyze", lambda **kwargs: bad)
    with pytest.raises(LocalRejection) as error:
        service.analyze()
    assert error.value.code == "MODEL_RESPONSE_INVALID"
    assert service._analysis is None


def test_ui_without_analysis_does_not_invent_issue_cards(app, tmp_path):
    owner, client, service, fixture = create(tmp_path)
    try:
        assert owner._issues == []
        assert owner.issue_list.count() == 0
        assert "没有当前有效分析结果" in owner.issues_panel.toPlainText()
        for key in ("issue_evidence", "issue_guide", "issue_ignore", "issue_objection"):
            assert not owner.buttons[key].isEnabled()
    finally:
        finish(owner)


def test_ui_missing_and_empty_diagnostics_are_explicit(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        source = _source(service)
        monkeypatch.setattr(fixture.model, "analyze", lambda **kwargs: _advice(source, "missing"))
        owner._analyze(); wait(lambda: not owner._busy)
        assert "未提供结构化诊断" in owner.issues_panel.toPlainText()
        assert not owner.buttons["issue_ignore"].isEnabled()

        owner._clear_advice()
        monkeypatch.setattr(fixture.model, "analyze", lambda **kwargs: _advice(source, []))
        owner._analyze(); wait(lambda: not owner._busy)
        assert "未发现疑点" in owner.issues_panel.toPlainText()
        assert not owner.buttons["issue_ignore"].isEnabled()
    finally:
        finish(owner)


def test_ui_issue_shows_local_facts_ignore_and_objection_without_send(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        source = _source(service)
        monkeypatch.setattr(fixture.model, "analyze", lambda **kwargs: _advice(source, [_issue(source)]))
        calls = len(fixture.calls)
        owner._analyze(); wait(lambda: not owner._busy)
        assert len(owner._issues) == 1 and owner.issue_list.count() == 1
        panel = owner.issues_panel.toPlainText()
        assert "值：200" in panel and "=SUM(B2:B3)" in panel
        assert "当前本地观测事实" in panel and "待核验" in panel
        assert owner.error_panel.isHidden()

        owner._issue_ignore()
        assert 0 in owner._ignored_issues
        assert "本次已忽略" in owner.issues_panel.toPlainText()
        assert owner._advice is not None and owner._advice["task_completed"] is False

        owner._issue_objection()
        assert owner._chat.isVisible()
        assert owner._chat.entry.text().startswith(owner._objection_prefix())
        assert "疑点 B5" in owner._chat.entry.text()
        assert len(fixture.calls) == calls  # prefill only; no send
    finally:
        finish(owner)


def test_ui_new_read_invalidates_old_issue_cards(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        source = _source(service)
        monkeypatch.setattr(fixture.model, "analyze", lambda **kwargs: _advice(source, [_issue(source)]))
        owner._analyze(); wait(lambda: not owner._busy)
        assert owner.issue_list.count() == 1
        owner._call("READ"); wait(lambda: not owner._busy)
        assert owner._issues == [] and owner.issue_list.count() == 0
        assert "没有当前有效分析结果" in owner.issues_panel.toPlainText()
        assert not owner.buttons["issue_ignore"].isEnabled()
    finally:
        finish(owner)


def test_small_screen_issue_controls_are_reachable_by_scroll(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        source = _source(service)
        monkeypatch.setattr(fixture.model, "analyze", lambda **kwargs: _advice(source, [_issue(source)]))
        owner._analyze(); wait(lambda: not owner._busy)
        owner.resize(640, 480)
        QTest.qWait(40)
        owner.analysis_tabs.setCurrentWidget(owner.issues_page)
        viewport = owner.content_scroll.viewport()
        for key in ("issue_evidence", "issue_guide", "issue_ignore", "issue_objection"):
            widget = owner.buttons[key]
            owner.content_scroll.ensureWidgetVisible(widget)
            QTest.qWait(40)
            assert viewport.rect().contains(QRect(widget.mapTo(viewport, QPoint()), widget.size())), key
    finally:
        finish(owner)