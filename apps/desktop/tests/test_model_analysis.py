import json
from urllib.error import HTTPError
from uuid import uuid4
import pytest

from followme_local.model_client import OpenAICompatibleModel,load_backend_model
from followme_local.model_port import ModelSettings,ModelUnavailable
from followme_local.service import LocalTaskService
from test_local_authority import FakeCells,fields


def valid_advice(source, address="B5"):
    return dict(summary="仅离线测试：按输入观测整理",hint="仅测试提示：检查求和范围",
        steps=[dict(text="仅测试建议：手动检查此格",target_evidence_id=source,target_address=address,done_when="修改后重新读取")],
        needs_clarification=False,question="")


def completion(advice,**changes):
    item=dict(finish_reason="stop",message=dict(role="assistant",content=json.dumps(advice,ensure_ascii=False)))
    item.update(changes)
    return json.dumps(dict(choices=[item]),ensure_ascii=False).encode()


def valid_understanding(goal):
    return dict(understood=True, summary="离线测试理解：" + goal, constraints=[],
                small_goals=[dict(key="goal", text=goal, acceptance_keys=["review"])],
                acceptance=[dict(key="review", text="人工核验目标结果",
                                 source="用户目标要求人工核验", verify_kind="review",
                                 verify_address=None)],
                questions=[], uncertainties=[])


class ModelFixture:
    """Explicit offline test transport; never used by a product launcher."""
    def __init__(self):
        self.calls=[]
        self.hook=None
        settings=ModelSettings.from_mapping(dict(MAAS_BASE_URL="https://example.invalid/openai/v1",
            MAAS_MODEL="offline-test-model",MAAS_API_KEY="not-a-real-test-key"))
        self.model=OpenAICompatibleModel(settings,sender=self.send)
    def send(self,url,body,headers,timeout):
        payload=json.loads(body)
        data=json.loads(payload["messages"][1]["content"])
        if "goal" in data:
            # Understanding request: answered offline, not counted as an
            # analyze/chat call by suites that assert on self.calls.
            return completion(valid_understanding(data["goal"]))
        self.calls.append((url,payload,headers,timeout))
        if self.hook: self.hook()
        if "question" in data:
            return completion(dict(answer="仅离线测试：回答当前观测的问题", evidence_ids=[data["observations"][-1]["evidence_id"]],
                                   needs_clarification=False, question=""))
        last = data["observations"][-1]
        return completion(valid_advice(last["evidence_id"], last["address"]))

    def understand(self, *, goal, workbook_context=""):
        return valid_understanding(goal)


def service_with_model(tmp_path):
    fixture=ModelFixture()
    service=LocalTaskService(FakeCells(),model=fixture.model)
    pending=service.propose(**fields(tmp_path))
    service.confirm(pending["draft"]["token"])
    return service,fixture


def test_real_export_gate_separate_consent_and_minimized_payload(tmp_path,monkeypatch):
    service,fixture=service_with_model(tmp_path)
    service.read()
    with pytest.raises(ValueError,match="independent authorization"):
        service.analyze()
    assert not fixture.calls
    before=service.state()["permission_version"]
    service.set_cloud(True)
    assert service.state()["cloud_allowed"] and service.state()["snapshot_count"]==0
    assert service.state()["permission_version"]>before
    with pytest.raises(ValueError): service.analyze()
    service.read()
    exports=[]
    original=service.co.export_snapshot
    def export(snapshot,permission):
        exports.append(snapshot.id)
        return original(snapshot,permission)
    monkeypatch.setattr(service.co,"export_snapshot",export)
    result=service.analyze()
    assert len(exports)==4 and len(fixture.calls)==1
    url,body,headers,timeout=fixture.calls[0]
    assert url=="https://example.invalid/openai/v1/chat/completions"
    assert "tools" not in body and body["stream"] is False and timeout<=45
    assert str(tmp_path) not in json.dumps(body) and "workbook" not in json.dumps(body)
    assert "not-a-real-test-key" not in json.dumps(body)
    request=json.loads(body["messages"][1]["content"])
    assert {s["address"] for s in request["observations"]}=={"B2","B3","B4","B5"}
    assert request["observations"][-1]["formula"]=="=SUM(B2:B3)"
    assert result["steps"][0]["target_address"]=="B5"
    assert result["analysis_source"]=="OFFLINE_TEST" and result["task_completed"] is False
    assert not fixture.model.status()["verified_call"]
    service.set_cloud(False)
    assert service.state()["excel_allowed"] and not service.state()["cloud_allowed"]
    assert service._analysis is None and not service._snapshots
    with pytest.raises(ValueError): service.analyze()
    assert len(fixture.calls)==1


def test_permission_change_during_response_prevents_publication(tmp_path):
    service,fixture=service_with_model(tmp_path)
    service.set_cloud(True); service.read()
    def change():
        _,_,permission=service.co.current_state(service._task_id)
        service.co.set_permissions(service._task_id,expected_version=permission.version)
    fixture.hook=change
    with pytest.raises(ValueError,match="权限变化"):
        service.analyze()
    assert service._analysis is None


def test_pause_resume_never_silently_restores_cloud_and_revoke_cannot_be_paused_into_resume(tmp_path):
    service,_=service_with_model(tmp_path)
    service.set_cloud(True)
    service.pause(); service.resume()
    assert not service.state()["cloud_allowed"]
    service.revoke()
    with pytest.raises(ValueError): service.pause()
    with pytest.raises(ValueError): service.resume()


@pytest.mark.parametrize("case",["bad_json","unknown_id","tool","length","extra_action","oversize","duplicate","nan"])
def test_invalid_model_responses_fail_closed(case):
    source=str(uuid4())
    advice=valid_advice(source)
    raw=completion(advice)
    if case=="bad_json": raw=b'not JSON'
    if case=="unknown_id": raw=completion(valid_advice(str(uuid4())))
    if case=="tool": raw=completion(advice,message=dict(role="assistant",content="{}",tool_calls=[{"name":"read_all"}]))
    if case=="length": raw=completion(advice,finish_reason="length")
    if case=="extra_action": raw=completion(dict(advice,execute="write A1"))
    if case=="oversize": raw=b'x'*(512*1024+1)
    if case=="duplicate": raw=b'{"choices":[],"choices":[]}'
    if case=="nan": raw=b'{"choices":NaN}'
    settings=ModelSettings.from_mapping(dict(MAAS_BASE_URL="https://example.invalid/v1",MAAS_MODEL="test",MAAS_API_KEY="not-a-real-test-key"))
    model=OpenAICompatibleModel(settings,sender=lambda *args:raw)
    with pytest.raises(ModelUnavailable):
        model.analyze(task_instruction="test",authorized_snapshot_json=(json.dumps(dict(evidence_id=source,address="B5")),))
    assert not model.status()["verified_call"]


@pytest.mark.parametrize("code",[302,401,429,503])
def test_provider_errors_are_redacted_and_not_retried(code):
    settings=ModelSettings.from_mapping(dict(MAAS_BASE_URL="https://example.invalid/v1",MAAS_MODEL="test",MAAS_API_KEY="not-a-real-test-key",MAAS_MAX_RETRIES="3"))
    calls=[]
    def sender(*args):
        calls.append(True)
        raise HTTPError(args[0],code,"not-a-real-test-key provider echo",{},None)
    model=OpenAICompatibleModel(settings,sender=sender)
    with pytest.raises(ModelUnavailable) as error:
        model.analyze(task_instruction="test",authorized_snapshot_json=(json.dumps(dict(evidence_id=str(uuid4()),address="B5")),))
    assert len(calls)==1 and "not-a-real-test-key" not in str(error.value)


def test_backend_config_is_opt_in_and_never_loaded_from_environment(tmp_path,monkeypatch):
    monkeypatch.setenv("MAAS_API_KEY","not-a-real-test-key")
    assert load_backend_model().status()["state"]=="NOT_CONNECTED"
    config=tmp_path/"server.env"
    config.write_text("MAAS_BASE_URL=https://example.invalid/v1\nMAAS_MODEL=test\nMAAS_API_KEY=not-a-real-test-key\n")
    model=load_backend_model(config)
    assert model.status()["state"]=="CONFIGURED_UNVERIFIED" and not model.status()["verified_call"]
    assert "not-a-real-test-key" not in repr(model) and "not-a-real-test-key" not in str(model.status())
