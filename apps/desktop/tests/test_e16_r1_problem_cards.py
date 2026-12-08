"""E16-R1 focused regressions for the AI suspected-issue card slice.

All cases use offline fixtures only (synthetic cells + an injected sender).
No provider HTTP, no real Excel, no MaaS. The loop tests exercise the real
production path OpenAICompatibleModel._generate -> LocalTaskService.analyze;
they do NOT monkeypatch model.analyze to return a dict.
"""
import json
from uuid import uuid4

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from followme_local.model_port import LocalRejection, ModelUnavailable
from test_model_analysis import service_with_model, valid_advice, completion
from test_task_interaction_gui import app, create, finish
from test_local_setup_gui import wait
from test_e16_problem_cards import _issue, _advice, _source


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def _loop_service(tmp_path):
    service, fixture = service_with_model(tmp_path)
    service.set_cloud(True)
    service.read()
    return service, fixture, _source(service)


def _inject(service, fixture, advice):
    raw = completion(advice)
    fixture.model._sender = lambda *args, **kwargs: raw
    return service


def _addresses(owner):
    return {owner.table.item(i, 4).text(): owner.table.item(i, 0).text()
            for i in range(owner.table.rowCount())}


def _payload(owner, status, issues, steps=None):
    addresses = _addresses(owner)
    evid = next(iter(addresses))
    if steps is None:
        steps = [dict(text="t", target_evidence_id=evid,
                      target_address=addresses[evid], done_when="d")]
    return dict(summary="s", hint="h", steps=steps, needs_clarification=False,
                question="", evidence_ids=list(addresses), diagnostics_status=status,
                issues=issues, task_id=owner._state["task_id"],
                task_revision=owner._state["task_revision"],
                permission_version=owner._state["permission_version"],
                model_status=owner._state["model_status"],
                analysis_source="OFFLINE_TEST", task_completed=False)


def _show_issue(owner, fixture, monkeypatch, items):
    monkeypatch.setattr(fixture.model, "analyze", lambda **kwargs: _advice(items[0][0], items[0][1]))
    owner._analyze()
    wait(lambda: not owner._busy)


# --------------------------------------------------------------------------
# P2: real production loop (sender -> _generate -> service.analyze)
# --------------------------------------------------------------------------

def test_loop_omitted_issue_address_is_derived(tmp_path):
    service, fixture, source = _loop_service(tmp_path)
    _inject(service, fixture, dict(valid_advice(source, "B5"), issues=[_issue(source)]))
    result = service.analyze()
    assert result["diagnostics_status"] == "PROVIDED"
    issue = result["issues"][0]
    assert issue["target_address"] == "B5"
    assert issue["target_address_source"] == "DERIVED"
    assert issue["target_evidence_id"] == source
    assert result["task_completed"] is False
    assert result["analysis_source"] == "OFFLINE_TEST"


def test_loop_explicit_issue_address_is_kept(tmp_path):
    service, fixture, source = _loop_service(tmp_path)
    _inject(service, fixture, dict(valid_advice(source, "B5"),
                                  issues=[_issue(source, target_address="B5")]))
    result = service.analyze()
    assert result["diagnostics_status"] == "PROVIDED"
    assert result["issues"][0]["target_address"] == "B5"
    assert result["issues"][0]["target_address_source"] == "MODEL"


def test_loop_explicit_null_issue_address_rejected(tmp_path):
    service, fixture, source = _loop_service(tmp_path)
    _inject(service, fixture, dict(valid_advice(source, "B5"),
                                  issues=[_issue(source, target_address=None)]))
    with pytest.raises(ModelUnavailable) as error:
        service.analyze()
    assert error.value.code == "MODEL_RESPONSE_INVALID"
    assert service._analysis is None


def test_loop_unknown_issue_uuid_rejected(tmp_path):
    service, fixture, source = _loop_service(tmp_path)
    _inject(service, fixture, dict(valid_advice(source, "B5"),
                                  issues=[_issue(str(uuid4()))]))
    with pytest.raises(ModelUnavailable) as error:
        service.analyze()
    assert error.value.code == "MODEL_RESPONSE_INVALID"
    assert service._analysis is None


def test_loop_mismatched_issue_address_rejected(tmp_path):
    service, fixture, source = _loop_service(tmp_path)
    _inject(service, fixture, dict(valid_advice(source, "B5"),
                                  issues=[_issue(source, target_address="B3")]))
    with pytest.raises(ModelUnavailable) as error:
        service.analyze()
    assert error.value.code == "MODEL_RESPONSE_INVALID"
    assert service._analysis is None


def test_loop_missing_issues_is_not_provided(tmp_path):
    service, fixture, source = _loop_service(tmp_path)
    _inject(service, fixture, valid_advice(source, "B5"))
    result = service.analyze()
    assert result["diagnostics_status"] == "NOT_PROVIDED"
    assert result["issues"] is None


def test_loop_empty_issues_is_empty(tmp_path):
    service, fixture, source = _loop_service(tmp_path)
    _inject(service, fixture, dict(valid_advice(source, "B5"), issues=[]))
    result = service.analyze()
    assert result["diagnostics_status"] == "EMPTY"
    assert result["issues"] == []


# --------------------------------------------------------------------------
# P3-2: publication bound to the pre-call collection / snapshot set
# --------------------------------------------------------------------------

def test_analyze_rejects_replaced_observation(tmp_path):
    service, fixture = service_with_model(tmp_path)
    service.set_cloud(True)
    service.read()
    fixture.hook = service.read
    with pytest.raises(LocalRejection) as error:
        service.analyze()
    assert error.value.code == "OBSERVATION_CHANGED"
    assert service._analysis is None


def test_ask_rejects_replaced_observation(tmp_path):
    service, fixture = service_with_model(tmp_path)
    service.set_cloud(True)
    service.read()
    fixture.hook = service.read
    with pytest.raises(LocalRejection) as error:
        service.ask("请解释B5")
    assert error.value.code == "OBSERVATION_CHANGED"


# --------------------------------------------------------------------------
# P3-3: dedup keeps distinct impact/uncertainty
# --------------------------------------------------------------------------

def test_dedup_keeps_distinct_impact(tmp_path, monkeypatch):
    service, fixture = service_with_model(tmp_path)
    service.set_cloud(True)
    service.read()
    source = _source(service)
    items = [_issue(source, impact="影响甲", uncertainty="不确定甲"),
             _issue(source, impact="影响乙", uncertainty="不确定乙")]
    monkeypatch.setattr(fixture.model, "analyze", lambda **kwargs: _advice(source, items))
    result = service.analyze()
    assert result["diagnostics_status"] == "PROVIDED"
    assert len(result["issues"]) == 2


# --------------------------------------------------------------------------
# P3-1: UI strict diagnostics <-> issues consistency
# --------------------------------------------------------------------------

@pytest.mark.parametrize("status,issues_kind", [
    ("FOO", "valid"),
    (None, "none"),
    ("PROVIDED", "empty"),
    ("PROVIDED", "bad_entry"),
    ("NOT_PROVIDED", "valid"),
    ("EMPTY", "valid"),
])
def test_ui_rejects_inconsistent_diagnostics(app, tmp_path, status, issues_kind):
    owner, client, service, fixture = create(tmp_path)
    try:
        if issues_kind == "valid":
            addresses = _addresses(owner)
            evid = next(k for k, v in addresses.items() if v == "B5")
            issues = [dict(target_evidence_id=evid, target_address="B5", issue_type="公式",
                           reason="r", impact="i", uncertainty="u")]
        elif issues_kind == "empty":
            issues = []
        elif issues_kind == "bad_entry":
            issues = [dict(issue_type="公式", reason="r", impact="i", uncertainty="u")]
        else:
            issues = None
        owner._done("ANALYZE", _payload(owner, status, issues), None)
        assert owner._issues == [] and owner.issue_list.count() == 0
        assert "没有当前有效分析结果" in owner.issues_panel.toPlainText()
    finally:
        finish(owner)


def test_ui_valid_provided_diagnostics_renders_card(app, tmp_path):
    owner, client, service, fixture = create(tmp_path)
    try:
        addresses = _addresses(owner)
        evid = next(k for k, v in addresses.items() if v == "B5")
        issues = [dict(target_evidence_id=evid, target_address="B5", issue_type="公式",
                       reason="r", impact="i", uncertainty="u")]
        owner._done("ANALYZE", _payload(owner, "PROVIDED", issues), None)
        assert owner.issue_list.count() == 1
        assert owner.issues_panel.toPlainText()
    finally:
        finish(owner)


# --------------------------------------------------------------------------
# P3-4: text folding / quoting cannot fake product status
# --------------------------------------------------------------------------

def test_issue_text_folds_newlines_and_quotes_model(app, tmp_path):
    owner, client, service, fixture = create(tmp_path)
    try:
        addresses = _addresses(owner)
        evid = next(k for k, v in addresses.items() if v == "B5")
        issues = [dict(target_evidence_id=evid, target_address="B5",
                       issue_type="公式\r\n状态：已完成", reason="第一行\n状态：已完成\n第二行",
                       impact="影响", uncertainty="不确定")]
        owner._done("ANALYZE", _payload(owner, "PROVIDED", issues), None)
        title = owner.issue_list.item(0).text()
        assert "\n" not in title and "\r" not in title
        assert all(ord(ch) >= 32 for ch in title)
        panel = owner.issues_panel.toPlainText()
        assert "  | " in panel  # model text is quoted line-by-line
        # Only the product's own fixed status line may start with "状态：";
        # a model line is always indented with the "  | " quote prefix.
        status_lines = [line.strip() for line in panel.splitlines()
                        if line.strip().startswith("状态：")]
        assert status_lines == ["状态：待核验；这是疑似问题，不是已确认错误。"]
    finally:
        finish(owner)


# --------------------------------------------------------------------------
# P3-5: _issue_ignore re-checks validity inside the method
# --------------------------------------------------------------------------

def test_issue_ignore_rechecks_validity(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        source = _source(service)
        _show_issue(owner, fixture, monkeypatch, [(source, [_issue(source)])])
        assert owner._issues
        monkeypatch.setattr(owner, "_can_use_advice", lambda: False)
        owner._issue_ignore()
        assert 0 not in owner._ignored_issues
    finally:
        finish(owner)


# --------------------------------------------------------------------------
# card evidence / guide target the card, not the previously selected row
# --------------------------------------------------------------------------

def test_card_evidence_and_guide_follow_card_target(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        by_addr = {s.cells[0].ref.address: str(s.id) for s in service._snapshots}
        items = [_issue(by_addr["B3"], issue_type="疑点B3"),
                 _issue(by_addr["B5"], issue_type="疑点B5")]
        monkeypatch.setattr(fixture.model, "analyze",
                            lambda **kwargs: _advice(by_addr["B5"], items))
        owner._analyze()
        wait(lambda: not owner._busy)
        assert owner.issue_list.count() == 2
        row_b3 = next(i for i in range(owner.table.rowCount())
                      if owner.table.item(i, 0).text() == "B3")
        row_b5 = next(i for i in range(owner.table.rowCount())
                      if owner.table.item(i, 0).text() == "B5")
        started = []
        monkeypatch.setattr(owner.guide, "start", lambda *a, **k: started.append(a))
        owner.table.setCurrentCell(row_b5, 0)
        owner.issue_list.setCurrentRow(0)
        owner._issue_evidence()
        assert owner.table.currentRow() == row_b3
        owner.table.setCurrentCell(row_b3, 0)
        owner.issue_list.setCurrentRow(1)
        owner._issue_guide()
        assert owner.table.currentRow() == row_b5
        assert started and started[0][0] == by_addr["B5"]
    finally:
        finish(owner)


# --------------------------------------------------------------------------
# objection: prefill only; send gated by cloud + current observation
# --------------------------------------------------------------------------

def test_issue_objection_prefills_and_send_is_gated(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        source = _source(service)
        _show_issue(owner, fixture, monkeypatch, [(source, [_issue(source)])])
        calls = len(fixture.calls)
        owner._issue_objection()
        assert owner._chat.isVisible()
        assert owner._chat.entry.text().startswith(owner._objection_prefix())
        assert len(fixture.calls) == calls
        # explicit send works while gated open
        assert owner.submit_question(owner._chat.entry.text() + "理由")
        wait(lambda: not owner._busy)
        assert len(fixture.calls) == calls + 1
        # closing the cloud gate blocks even an objection prefix
        monkeypatch.setitem(owner._state, "cloud_allowed", False)
        before = len(fixture.calls)
        assert not owner.submit_question(owner._objection_prefix() + "（x）。我的理由：y")
        assert len(fixture.calls) == before
    finally:
        finish(owner)


# --------------------------------------------------------------------------
# lifecycle: read / pause / revoke / cloud change / failure / late result
# --------------------------------------------------------------------------

@pytest.mark.parametrize("action", ["READ", "PAUSE", "REVOKE", "SET_CLOUD"])
def test_lifecycle_clears_issue_state(app, tmp_path, monkeypatch, action):
    owner, client, service, fixture = create(tmp_path)
    try:
        source = _source(service)
        _show_issue(owner, fixture, monkeypatch, [(source, [_issue(source)])])
        assert owner._issues
        owner._issue_ignore()
        assert owner._ignored_issues
        owner._objection_context = {"stale": True}
        if action == "READ":
            owner._call("READ")
        elif action == "PAUSE":
            owner._call("PAUSE")
        elif action == "REVOKE":
            owner._call("REVOKE")
        else:
            owner._call("SET_CLOUD", {"allow": False})
        wait(lambda: not owner._busy)
        assert owner._issues == [] and owner._ignored_issues == set()
        assert owner._objection_context is None
        assert owner.issue_list.count() == 0
    finally:
        finish(owner)


def test_failed_analysis_clears_cards_and_shows_error_only(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        source = _source(service)
        _show_issue(owner, fixture, monkeypatch, [(source, [_issue(source)])])
        assert owner._issues
        monkeypatch.setattr(fixture.model, "analyze",
                            lambda **kwargs: (_ for _ in ()).throw(
                                ModelUnavailable("x", request_sent=False,
                                                 code="MODEL_RESPONSE_INVALID")))
        owner._analyze()
        wait(lambda: not owner._busy)
        assert owner._issues == [] and owner.issue_list.count() == 0
        assert not owner.error_panel.isHidden()
        assert "没有当前有效分析结果" in owner.issues_panel.toPlainText()
    finally:
        finish(owner)


def test_late_analyze_result_discarded(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        stale_evidence = str(uuid4())
        payload = _payload(owner, "PROVIDED", None)
        payload["evidence_ids"] = [stale_evidence]
        payload["steps"] = [dict(text="t", target_evidence_id=stale_evidence,
                                 target_address="B5", done_when="d")]
        owner._done("ANALYZE", payload, None)
        assert owner._issues == [] and owner.issue_list.count() == 0
        assert "已丢弃" in owner.status.text()
    finally:
        finish(owner)


# --------------------------------------------------------------------------
# invalid issue structures / over count / blank / overlong
# --------------------------------------------------------------------------

@pytest.mark.parametrize("mutator", [
    lambda s: [_issue(s, reason="   ")],
    lambda s: [_issue(s, reason="x" * 801)],
    lambda s: {"not": "a list"},
    lambda s: [_issue(s, extra_action="write")],
    lambda s: [_issue(s) for _ in range(13)],
])
def test_invalid_issue_structures_fail_closed(tmp_path, monkeypatch, mutator):
    service, fixture = service_with_model(tmp_path)
    service.set_cloud(True)
    service.read()
    source = _source(service)
    monkeypatch.setattr(fixture.model, "analyze",
                        lambda **kwargs: _advice(source, mutator(source)))
    with pytest.raises(LocalRejection) as error:
        service.analyze()
    assert error.value.code == "MODEL_RESPONSE_INVALID"
    assert service._analysis is None


# --------------------------------------------------------------------------
# small screen: real mouse clicks reach every issue action
# --------------------------------------------------------------------------

def test_small_screen_issue_buttons_are_mouse_clickable(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        source = _source(service)
        _show_issue(owner, fixture, monkeypatch, [(source, [_issue(source)])])
        monkeypatch.setattr(owner.guide, "start", lambda *a, **k: None)
        owner.resize(640, 480)
        QTest.qWait(40)
        owner.analysis_tabs.setCurrentWidget(owner.issues_page)
        for key in ("issue_evidence", "issue_guide", "issue_ignore", "issue_objection"):
            button = owner.buttons[key]
            owner.content_scroll.ensureWidgetVisible(button)
            QTest.qWait(30)
            assert button.isEnabled(), key
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
            QTest.qWait(30)
        assert 0 in owner._ignored_issues
        assert owner._chat.isVisible()
    finally:
        finish(owner)


# --------------------------------------------------------------------------
# operation-failure card and issue card never impersonate each other
# --------------------------------------------------------------------------

def test_error_and_issue_cards_are_mutually_exclusive(app, tmp_path, monkeypatch):
    owner, client, service, fixture = create(tmp_path)
    try:
        source = _source(service)
        _show_issue(owner, fixture, monkeypatch, [(source, [_issue(source)])])
        assert owner._issues and owner.error_panel.isHidden()
        monkeypatch.setattr(fixture.model, "analyze",
                            lambda **kwargs: (_ for _ in ()).throw(
                                ModelUnavailable("x", request_sent=False, code="MODEL_HTTP_ERROR")))
        owner._analyze()
        wait(lambda: not owner._busy)
        assert not owner.error_panel.isHidden()
        assert owner._issues == [] and owner.issue_list.count() == 0
    finally:
        finish(owner)