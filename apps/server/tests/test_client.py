import json

import pytest

from followme_server.client import CloudError, CloudSession


class FakeResponse:
    def __init__(self, status, body):
        self.status = status
        self._body = json.dumps(body, ensure_ascii=False).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeOpener:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.requests = []

    def __call__(self, request, timeout=None):
        self.requests.append({"method": request.method, "url": request.full_url,
                              "headers": dict(request.headers), "data": request.data,
                              "timeout": timeout})
        if self.error is not None:
            raise self.error
        return self.response


def test_chat_posts_the_message_and_returns_the_reply():
    opener = FakeOpener(FakeResponse(200, {"reply": "先核对 C 列", "session_id": "s-1"}))
    session = CloudSession("https://cloud.example.com/", opener=opener)

    result = session.chat("这张表先核对哪列")

    assert result["reply"] == "先核对 C 列"
    request = opener.requests[0]
    assert request["method"] == "POST"
    assert request["url"] == "https://cloud.example.com/api/chat"
    assert json.loads(request["data"].decode("utf-8"))["message"] == "这张表先核对哪列"


def test_token_is_sent_as_a_header_and_never_in_the_url():
    opener = FakeOpener(FakeResponse(200, {"status": "ok"}))
    session = CloudSession("https://cloud.example.com", token="local-token", opener=opener)

    session.health()

    headers = {key.lower(): value for key, value in opener.requests[0]["headers"].items()}
    assert headers["x-followme-token"] == "local-token"
    assert "local-token" not in opener.requests[0]["url"]


def test_upstream_error_is_raised_as_a_typed_cloud_error():
    from urllib.error import HTTPError

    error = HTTPError("https://cloud.example.com/api/chat", 502, "Bad Gateway", {},
                      None)
    error.read = lambda: json.dumps(
        {"error": {"code": "MODEL_UNAUTHORIZED", "message": "模型服务鉴权失败"}}).encode("utf-8")
    session = CloudSession("https://cloud.example.com", opener=FakeOpener(error=error))

    with pytest.raises(CloudError) as caught:
        session.chat("hi")

    assert caught.value.status == 502
    assert caught.value.code == "MODEL_UNAUTHORIZED"
    assert caught.value.message == "模型服务鉴权失败"


def test_unreachable_host_is_reported_without_leaking_details():
    from urllib.error import URLError

    session = CloudSession("https://cloud.example.com", opener=FakeOpener(error=URLError("boom")))

    with pytest.raises(CloudError) as caught:
        session.overview()

    assert caught.value.code == "CLOUD_UNREACHABLE"


def test_task_calls_use_the_documented_routes():
    opener = FakeOpener(FakeResponse(201, {"id": "t-1", "status": "open"}))
    session = CloudSession("https://cloud.example.com", opener=opener)

    session.create_task("核对运费", detail="与承运商对账")
    session.list_tasks(status="open")
    session.complete_task("t-1")

    urls = [item["url"] for item in opener.requests]
    assert urls == [
        "https://cloud.example.com/api/tasks",
        "https://cloud.example.com/api/tasks?status=open",
        "https://cloud.example.com/api/tasks/t-1/done",
    ]
