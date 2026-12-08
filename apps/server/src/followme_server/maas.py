"""Bounded client for the Huawei Cloud MaaS chat-completions endpoint.

One request, no retries, no redirects, no tools, no execution of model output.
The transport is injectable so tests never touch the network; the default
transport is the standard library, which keeps the image dependency-free.
"""
import json
import time
from http.client import InvalidURL
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

MAX_REPLY_CHARS = 8000
MAX_HISTORY_MESSAGES = 12
SYSTEM_PROMPT = (
    "你是 FollowMe 的云端只读助手：面向使用 Excel/WPS 处理表格的用户。"
    "你绝不代替用户修改文件，而是给出具体、可执行的核查与操作步骤；"
    "涉及单元格时请明确给出单元格地址和公式；不确定就指出缺失的信息。"
    "若输入中出现 [PRIVACY:NAME_1]、[PRIVACY:PHONE_1]、[PRIVACY:AMT_1] 等占位符，"
    "说明隐私网关已自动脱敏，请在回答中按原样保留这些占位符，无需提醒用户再次脱敏。"
)


class ModelError(RuntimeError):
    """A classified failure that the API can report without leaking details."""

    def __init__(self, message, *, code, status=503, request_sent=False):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status
        self.request_sent = request_sent

    def as_body(self):
        return {
            "error": {"code": self.code, "message": self.message,
                      "request_sent": self.request_sent},
        }


class _NoRedirect(HTTPRedirectHandler):
    """Redirects would move the bearer token to a host we did not choose."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def default_sender(url, payload, headers, timeout):
    opener = build_opener(_NoRedirect())
    request = Request(url, data=payload, headers=headers, method="POST")
    with opener.open(request, timeout=timeout) as response:
        return response.read()


class MaasClient:
    def __init__(self, config, *, sender=None):
        self._config = config
        self._sender = sender or default_sender

    @property
    def ready(self):
        return self._config.model_ready

    def chat(self, message, *, history=None, system=SYSTEM_PROMPT, max_tokens=1024):
        if not self.ready:
            raise ModelError("模型未配置：缺少 MAAS_BASE_URL / MAAS_API_KEY", code="MODEL_NOT_CONFIGURED")
        messages = [{"role": "system", "content": system}]
        if history:
            for item in list(history)[-MAX_HISTORY_MESSAGES:]:
                role = item.get("role")
                content = item.get("content")
                if role in ("user", "assistant") and isinstance(content, str) and content.strip():
                    messages.append({"role": role, "content": content.strip()})
        messages.append({"role": "user", "content": message})
        body = {
            "model": self._config.maas_model,
            "stream": False,
            "max_tokens": max_tokens,
            "messages": messages,
        }
        effort = getattr(self._config, "maas_reasoning_effort", "")
        if effort and effort != "default":
            body["reasoning_effort"] = effort
        payload = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        url = self._config.maas_base_url + "/chat/completions"
        headers = {
            "Authorization": "Bearer " + self._config.maas_api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        started = time.monotonic()
        try:
            raw = self._sender(url, payload, headers, self._config.maas_timeout)
        except HTTPError as error:
            raise _http_error(error.code) from None
        except InvalidURL:
            raise ModelError("模型服务地址无效", code="MODEL_ENDPOINT_INVALID", status=500) from None
        except (URLError, TimeoutError, OSError):
            raise ModelError("模型服务连接失败或超时", code="MODEL_UNREACHABLE",
                             status=504, request_sent=True) from None
        latency_ms = int((time.monotonic() - started) * 1000)
        return self._parse(raw, latency_ms)

    def _parse(self, raw, latency_ms):
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ModelError("模型返回内容无法解析", code="MODEL_BAD_RESPONSE") from None
        if not isinstance(data, dict):
            raise ModelError("模型返回结构异常", code="MODEL_BAD_RESPONSE")
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise ModelError("模型未返回候选结果", code="MODEL_EMPTY_CHOICE")
        message = choices[0].get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise ModelError("模型返回了空回复", code="MODEL_EMPTY_REPLY")
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        return {
            "reply": content.strip()[:MAX_REPLY_CHARS],
            "model": data.get("model") or self._config.maas_model,
            "usage": {
                "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"),
                "total_tokens": usage.get("total_tokens"),
            },
            "latency_ms": latency_ms,
        }


def _http_error(status):
    if status == 401 or status == 403:
        return ModelError("模型服务鉴权失败", code="MODEL_UNAUTHORIZED", status=502, request_sent=True)
    if status == 429:
        return ModelError("模型服务限流", code="MODEL_RATE_LIMITED", status=429, request_sent=True)
    if 400 <= status < 500:
        return ModelError(f"模型请求被拒绝（HTTP {status}）", code="MODEL_REJECTED",
                          status=502, request_sent=True)
    return ModelError(f"模型服务异常（HTTP {status}）", code="MODEL_UPSTREAM_ERROR",
                      status=502, request_sent=True)
