"""Offline contract tests. No real provider, keys, Excel, or product fallback."""
import json
import importlib.util
from pathlib import Path
from uuid import uuid4
import pytest
from followme_local.model_client import TaskAnswer
from followme_local.model_port import ModelUnavailable
from followme_local.service import LocalTaskService
from test_model_analysis import completion, service_with_model
from test_local_authority import FakeCells, fields


def dispatch(service, op, params):
    path = Path(__file__).resolve().parents[1] / "tools/local_authority_worker.py"
    spec = importlib.util.spec_from_file_location("chat_worker_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.dispatch(service, op, params)


def ready(tmp_path):
    service, fixture = service_with_model(tmp_path)
    service.set_cloud(True)
    service.read()
    return service, fixture


def test_chat_uses_export_gate_and_minimized_data_without_additional_excel_reads(tmp_path, monkeypatch):
    service, fixture = service_with_model(tmp_path)
    service.read()
    with pytest.raises(ValueError, match="independent authorization"):
        dispatch(service, "CHAT", {"message": "为什么这一步？"})
    assert not fixture.calls
    service.set_cloud(True)
    with pytest.raises(ValueError):
        service.ask("why")
    service.read()
    before = len(service.reader.calls)
    original = service.co.export_snapshot
    exports = []
    def export(snapshot, permission):
        exports.append(snapshot.id)
        return original(snapshot, permission)
    monkeypatch.setattr(service.co, "export_snapshot", export)
    result = dispatch(service, "CHAT", {"message": "为什么B5要覆盖三项？"})
    data = json.loads(fixture.calls[0][1]["messages"][1]["content"])
    assert len(exports) == 4 and len(service.reader.calls) == before
    assert data["history"] == [] and data["question"] == result["user_message"]
    assert all(set(s) == {"evidence_id", "address", "cell_type", "value", "formula", "is_error"} for s in data["observations"])
    assert str(tmp_path) not in json.dumps(data) and "not-a-real-test-key" not in json.dumps(data)
    assert result["references"][result["evidence_ids"][0]] == "B5"
    assert result["analysis_source"] == "OFFLINE_TEST" and result["task_completed"] is False
    assert service.state()["state"] == "ACTIVE"


@pytest.mark.parametrize("operation", ["read", "cloud", "pause", "propose", "close"])
def test_history_is_bounded_and_cleared_at_context_change(tmp_path, operation):
    service, fixture = ready(tmp_path)
    for index in range(5):
        service.ask(f"question {index}")
    data = json.loads(fixture.calls[-1][1]["messages"][1]["content"])
    assert len(data["history"]) == 6 and data["history"][0]["content"] == "question 1"
    assert len(service._conversation) == 6
    if operation == "read": service.read()
    elif operation == "cloud": service.set_cloud(False)
    elif operation == "pause": service.pause()
    elif operation == "propose": service.propose(**fields(tmp_path))
    else: service.close()
    assert service._conversation == []
    if operation == "read":
        service.ask("new context")
        assert json.loads(fixture.calls[-1][1]["messages"][1]["content"])["history"] == []


@pytest.mark.parametrize("message", [None, 123, "", "   ", "a" * 1201])
def test_invalid_questions_never_reach_provider(tmp_path, message):
    service, fixture = ready(tmp_path)
    with pytest.raises(ValueError): service.ask(message)
    assert not fixture.calls


def test_late_permission_change_discards_reply_and_history(tmp_path):
    service, fixture = ready(tmp_path)
    service.ask("first")
    def change():
        _, _, permission = service.co.current_state(service._task_id)
        service.co.set_permissions(service._task_id, expected_version=permission.version)
    fixture.hook = change
    with pytest.raises(ValueError, match="权限变化"): service.ask("late")
    assert not service._conversation


@pytest.mark.parametrize("case", ["unknown", "no_evidence", "duplicate", "extra", "clarify_empty", "tool"])
def test_invalid_chat_response_is_not_published_or_saved(tmp_path, case):
    service, fixture = ready(tmp_path)
    source = str(service._snapshots[0].id)
    reply = dict(answer="untrusted", evidence_ids=[source], needs_clarification=False, question="")
    if case == "unknown": reply["evidence_ids"] = [str(uuid4())]
    if case == "no_evidence": reply["evidence_ids"] = []
    if case == "duplicate": reply["evidence_ids"] = [source, source]
    if case == "extra": reply["execute"] = "write"
    if case == "clarify_empty": reply["needs_clarification"] = True
    raw = completion(reply)
    if case == "tool": raw = completion(reply, message=dict(role="assistant", content="{}", tool_calls=[{"name": "read"}]))
    fixture.model._sender = lambda *args: raw
    with pytest.raises(ModelUnavailable): service.ask("question")
    assert not service._conversation and service._analysis is None


def test_clarification_without_evidence_and_disconnected_service_are_explicit(tmp_path):
    reply = TaskAnswer(answer="需要补充任务要求", evidence_ids=[], needs_clarification=True, question="你期望哪种结果？")
    assert reply.needs_clarification
    service = LocalTaskService(FakeCells())
    draft = service.propose(**fields(tmp_path)); service.confirm(draft["draft"]["token"])
    service.set_cloud(True); service.read()
    with pytest.raises(ModelUnavailable, match="MaaS"): service.ask("问题")
    assert not service._conversation


@pytest.mark.parametrize("params", [{}, {"message": "x", "history": []}, {"message": "x", "address": "A1"}])
def test_pipe_chat_accepts_only_explicit_message(tmp_path, params):
    service, fixture = ready(tmp_path)
    with pytest.raises(ValueError): dispatch(service, "CHAT", params)
    assert not fixture.calls
