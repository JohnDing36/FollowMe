import json
from pathlib import Path

import pytest

from followme_server.api import Application, Request
from followme_server.config import ServerConfig


class StubModel:
    """Stands in for the MaaS client: no socket, recorded calls, easy failures."""

    def __init__(self, reply="已收到，正在核对表格。", usage=None, error=None):
        self.reply = reply
        self.usage = usage or {"prompt_tokens": 12, "completion_tokens": 7, "total_tokens": 19}
        self.error = error
        self.calls = []

    def chat(self, message, **kwargs):
        self.calls.append(message)
        if self.error is not None:
            raise self.error
        return {
            "reply": self.reply,
            "model": "deepseek-v4.1-flash",
            "usage": dict(self.usage),
            "latency_ms": 321,
        }


def make_config(tmp_path, **overrides):
    values = dict(
        host="127.0.0.1",
        port=8080,
        db_path=Path(tmp_path) / "followme.db",
        maas_base_url="https://example.invalid/v1",
        maas_api_key="sk-not-real",
        maas_model="deepseek-v4.1-flash",
    )
    values.update(overrides)
    return ServerConfig(**values)


@pytest.fixture
def config(tmp_path):
    return make_config(tmp_path)


@pytest.fixture
def model():
    return StubModel()


@pytest.fixture
def app(config, model):
    return Application(config, model=model)


def request(app, method, path, *, body=None, query=None, headers=None, remote="127.0.0.1"):
    payload = b"" if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    response = app.handle(Request(method=method, path=path, query=query or {},
                                  headers=headers or {}, body=payload, remote=remote))
    return response


def decode(response):
    return json.loads(response.body.decode("utf-8"))
