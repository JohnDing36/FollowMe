"""HTTP-agnostic application layer.

`Application.handle` takes a plain request tuple and returns a plain response so
the whole API can be exercised in tests without opening a socket, and so the
transport (stdlib http.server here) can be replaced by any other host.
"""
import hmac
import json
import threading
import time
from dataclasses import dataclass, field
from uuid import uuid4

from . import web
from .maas import ModelError
from .privacy import PrivacyShield
from .store import Store

MAX_MESSAGE_CHARS = 4000
MAX_TITLE_CHARS = 200
MAX_HISTORY_TURNS = 6
JSON_TYPE = "application/json; charset=utf-8"


class BadRequest(Exception):
    def __init__(self, message, *, code="BAD_REQUEST", status=400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


@dataclass
class Request:
    method: str
    path: str
    query: dict = field(default_factory=dict)
    headers: dict = field(default_factory=dict)
    body: bytes = b""
    remote: str = ""


@dataclass
class Response:
    status: int = 200
    body: bytes = b""
    content_type: str = JSON_TYPE
    headers: dict = field(default_factory=dict)

    @classmethod
    def json(cls, payload, *, status=200, headers=None):
        raw = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        return cls(status=status, body=raw, headers=dict(headers or {}))

    @classmethod
    def text(cls, text, *, status=200, content_type="text/plain; charset=utf-8"):
        return cls(status=status, body=text.encode("utf-8"), content_type=content_type)


def _error(status, code, message, headers=None):
    return Response.json({"error": {"code": code, "message": message}},
                         status=status, headers=headers)


class RateLimiter:
    """Fixed one-minute window per client; enough to keep a demo instance sane."""

    def __init__(self, limit_per_minute):
        self._limit = limit_per_minute
        self._hits = {}
        self._lock = threading.Lock()

    def allow(self, key):
        window = int(time.monotonic() // 60)
        with self._lock:
            bucket = self._hits.get(key)
            if bucket is None or bucket[0] != window:
                self._hits[key] = (window, 1)
                return True, self._limit - 1
            used = bucket[1] + 1
            if used > self._limit:
                return False, 0
            self._hits[key] = (window, used)
            return True, self._limit - used


class Application:
    def __init__(self, config, *, store=None, model=None):
        self.config = config
        self.store = (store or Store(config.db_path)).init()
        self.model = model
        self.limiter = RateLimiter(config.rate_limit_per_minute)
        self.privacy = PrivacyShield()
        self._counters = {
            "requests": 0,
            "model_calls": 0,
            "model_errors": 0,
            "rate_limited": 0,
            "privacy_masked": 0,
        }
        self._counter_lock = threading.Lock()
        self._started = time.monotonic()

    # --- helpers ----------------------------------------------------------
    def _count(self, name, amount=1):
        with self._counter_lock:
            self._counters[name] = self._counters.get(name, 0) + amount

    def _authorized(self, request):
        expected = self.config.api_token
        if not expected:
            return True
        supplied = request.headers.get("x-followme-token", "").strip()
        if not supplied:
            auth = request.headers.get("authorization", "").strip()
            if auth.lower().startswith("bearer "):
                supplied = auth[7:].strip()
        return bool(supplied) and hmac.compare_digest(supplied, expected)

    def _payload(self, request):
        if len(request.body) > self.config.max_body:
            raise BadRequest("请求体过大", code="PAYLOAD_TOO_LARGE", status=413)
        if not request.body:
            raise BadRequest("请求体为空")
        try:
            data = json.loads(request.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise BadRequest("请求体不是合法 JSON") from None
        if not isinstance(data, dict):
            raise BadRequest("请求体必须是 JSON 对象")
        return data

    # --- dispatch ---------------------------------------------------------
    def handle(self, request):
        self._count("requests")
        request_id = str(uuid4())
        try:
            response = self._route(request)
        except BadRequest as error:
            response = _error(error.status, error.code, error.message)
        except ModelError as error:
            self._count("model_errors")
            response = Response.json(error.as_body(), status=error.status)
        except Exception:  # noqa: BLE001 - never leak internals to a client
            response = _error(500, "INTERNAL_ERROR", "服务内部错误")
        response.headers.setdefault("X-Request-Id", request_id)
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    def _route(self, request):
        path, method = request.path, request.method
        if method == "GET" and path in ("/", "/index.html"):
            return Response.text(web.INDEX_HTML, content_type="text/html; charset=utf-8")
        if method == "GET" and path == "/healthz":
            return self._health()
        if method == "GET" and path == "/api/overview":
            return self._overview()
        if method == "GET" and path == "/api/metrics":
            return Response.json({"counters": dict(self._counters),
                                  "uptime_s": int(time.monotonic() - self._started)})
        if path == "/api/chat" and method == "POST":
            return self._chat(request)
        if path == "/api/tasks":
            return self._tasks(request)
        if path.startswith("/api/tasks/") and path.endswith("/done") and method == "POST":
            return self._complete_task(request, path[len("/api/tasks/"):-len("/done")])
        if path.startswith("/api/sessions/") and path.endswith("/messages") and method == "GET":
            sid = path[len("/api/sessions/"):-len("/messages")].strip("/")
            return self._session_messages(request, sid)
        if path.startswith("/api/"):
            return _error(404, "NOT_FOUND", "接口不存在")
        return _error(404, "NOT_FOUND", "页面不存在")

    # --- endpoints --------------------------------------------------------
    def _health(self):
        database_ok = self.store.healthy()
        body = {
            "status": "ok" if database_ok else "degraded",
            "service": "followme-cloud",
            "version": self.config.version,
            "database": "ok" if database_ok else "unavailable",
            "model": "ready" if self.config.model_ready else "not-configured",
            "uptime_s": int(time.monotonic() - self._started),
        }
        return Response.json(body, status=200 if database_ok else 503)

    def _overview(self):
        body = dict(self.config.public_view())
        body["counters"] = dict(self._counters)
        body["stats"] = self.store.stats()
        return Response.json(body)

    def _chat(self, request):
        if not self._authorized(request):
            return _error(401, "UNAUTHORIZED", "缺少或错误的访问令牌")
        allowed, remaining = self.limiter.allow(request.remote)
        if not allowed:
            self._count("rate_limited")
            return _error(429, "RATE_LIMITED", "请求过于频繁，请稍后再试",
                          headers={"Retry-After": "60"})
        payload = self._payload(request)
        message = payload.get("message")
        if not isinstance(message, str) or not message.strip():
            raise BadRequest("message 不能为空", code="MESSAGE_REQUIRED")
        if len(message) > MAX_MESSAGE_CHARS:
            raise BadRequest(f"message 超过 {MAX_MESSAGE_CHARS} 字符", code="MESSAGE_TOO_LONG")
        session_id = payload.get("session_id")
        if session_id is not None and not isinstance(session_id, str):
            raise BadRequest("session_id 必须是字符串", code="SESSION_ID_INVALID")
        clean_message = message.strip()
        privacy_enabled = getattr(self.config, "privacy_enabled", True)
        if privacy_enabled:
            outbound_message, mapping, masked_items = self.privacy.mask(clean_message)
        else:
            outbound_message, mapping, masked_items = clean_message, {}, []

        prior_history = []
        if session_id:
            prior_history = [
                {"role": item["role"], "content": item["content"]}
                for item in self.store.messages(session_id, limit=MAX_HISTORY_TURNS * 2)
            ]

        self._count("model_calls")
        if masked_items:
            self._count("privacy_masked", len(masked_items))

        if prior_history:
            result = self.model.chat(outbound_message, history=prior_history)
        else:
            result = self.model.chat(outbound_message)

        sid = self.store.ensure_session(session_id)
        self.store.append_message(sid, "user", outbound_message)
        self.store.append_message(sid, "assistant", result["reply"],
                                  model=result["model"], latency_ms=result["latency_ms"])

        restored_reply, restored_count = self.privacy.restore(result["reply"], mapping)
        body = dict(result)
        body["reply"] = restored_reply
        body["session_id"] = sid
        body["quota_remaining"] = remaining
        body["privacy"] = {
            "enabled": privacy_enabled,
            "masked_count": len(masked_items),
            "items": masked_items,
            "masked_preview": outbound_message if masked_items else None,
            "restored_count": restored_count,
        }
        return Response.json(body)

    def _session_messages(self, request, session_id):
        if not self._authorized(request):
            return _error(401, "UNAUTHORIZED", "缺少或错误的访问令牌")
        limit = request.query.get("limit", "50")
        try:
            limit_value = int(limit, 10)
        except (TypeError, ValueError):
            raise BadRequest("limit 必须是整数", code="LIMIT_INVALID") from None
        return Response.json({"session_id": session_id,
                              "messages": self.store.messages(session_id, limit_value)})

    def _tasks(self, request):
        if request.method == "GET":
            status = request.query.get("status")
            if status not in (None, "", "open", "done"):
                raise BadRequest("status 只能是 open 或 done", code="STATUS_INVALID")
            tasks = self.store.list_tasks(status or None)
            return Response.json({"tasks": tasks, "count": len(tasks)})
        if not self._authorized(request):
            return _error(401, "UNAUTHORIZED", "缺少或错误的访问令牌")
        payload = self._payload(request)
        title = payload.get("title")
        if not isinstance(title, str) or not title.strip():
            raise BadRequest("title 不能为空", code="TITLE_REQUIRED")
        if len(title) > MAX_TITLE_CHARS:
            raise BadRequest(f"title 超过 {MAX_TITLE_CHARS} 字符", code="TITLE_TOO_LONG")
        detail = payload.get("detail")
        due = payload.get("due")
        for name, value in (("detail", detail), ("due", due)):
            if value is not None and not isinstance(value, str):
                raise BadRequest(f"{name} 必须是字符串", code="TASK_FIELD_INVALID")
        task_id = self.store.create_task(title.strip(), detail, due)
        return Response.json({"id": task_id, "status": "open"}, status=201)

    def _complete_task(self, request, task_id):
        if not self._authorized(request):
            return _error(401, "UNAUTHORIZED", "缺少或错误的访问令牌")
        if not self.store.complete_task(task_id.strip("/")):
            return _error(404, "TASK_NOT_FOUND", "任务不存在或已完成")
        return Response.json({"id": task_id.strip("/"), "status": "done"})


def build_application(config, *, model=None):
    """Composition root used by both the server and the tests."""
    if model is None:
        from .maas import MaasClient
        model = MaasClient(config)
    return Application(config, model=model)
