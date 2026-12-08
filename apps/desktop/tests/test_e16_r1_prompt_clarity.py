import json

from followme_local.model_client import SYSTEM
from test_model_analysis import completion, service_with_model

EVID = "00000000-0000-4000-8000-000000000105"


def _run(tmp_path, mode):
    service, fixture = service_with_model(tmp_path)
    observation = {"evidence_id": EVID, "address": "B5", "cell_type": "number",
                   "value": 300, "formula": "=SUM(B2:B4)", "is_error": False}
    advice = {
        "summary": "B5为三项合计300",
        "hint": "核对公式范围",
        "steps": [{"text": "检查B5公式", "target_evidence_id": EVID,
                   "done_when": "重新观察B5"}],
        "needs_clarification": False,
        "question": ""
    }
    if mode == "null":
        advice["issues"] = None
    elif mode == "empty":
        advice["issues"] = []
    raw = completion(advice)
    fixture.model._sender = lambda *args, **kwargs: raw
    return fixture.model.analyze(
        task_instruction="目标：核对合计\n要求：B5计入三项\n预期结果：300",
        authorized_snapshot_json=(json.dumps(observation, ensure_ascii=False),))


def test_prompt_requires_explicit_empty_issue_list():
    assert "必须在JSON中附加" in SYSTEM
    assert '当任务信息足够完成核对且未发现疑点时，必须显式输出 "issues":[]' in SYSTEM
    assert "省略 issues = 本次未提供结构化诊断" in SYSTEM
    assert "issues 为空数组 = 本次未发现疑点" in SYSTEM
    assert "不得为了得到空数组而宣称表格正确" in SYSTEM


def test_omitted_issues_stays_not_provided(tmp_path):
    assert _run(tmp_path, "omitted")["issues"] is None


def test_explicit_null_issues_stays_not_provided(tmp_path):
    assert _run(tmp_path, "null")["issues"] is None


def test_explicit_empty_list_stays_empty(tmp_path):
    assert _run(tmp_path, "empty")["issues"] == []