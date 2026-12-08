"""Client for a deployed FollowMe cloud service.

This is the piece the desktop app will hold: it knows the HTTP surface of the
service and nothing else. Keeping it here (instead of inside the UI package)
preserves the desktop rule that `followme_ui` imports no network library — the
UI can receive a `CloudSession` the same way it receives any other local port.
"""
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class CloudError(RuntimeError):
    def __init__(self, message, *, status=0, code="CLOUD_ERROR"):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


class CloudSession:
    """One configured connection to a FollowMe deployment."""

    def __init__(self, base_url, *, token="", timeout=30, opener=None):
        self.base_url = base_url.rstrip("/")
        self._token = token
        self._timeout = timeout
        self._open = opener or urlopen

    def _call(self, method, path, body=None):
        payload = None
        headers = {"Accept": "application/json"}
        if body is not None:
            payload = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if self._token:
            headers["X-FollowMe-Token"] = self._token
        request = Request(self.base_url + path, data=payload, headers=headers, method=method)
        try:
            with self._open(request, timeout=self._timeout) as response:
                raw = response.read()
                status = response.status
        except HTTPError as error:
            raw = error.read() if hasattr(error, "read") else b""
            raise self._error(status=error.code, raw=raw) from None
        except (URLError, TimeoutError, OSError):
            raise CloudError("无法连接云端服务", code="CLOUD_UNREACHABLE") from None
        return self._decode(status, raw)

    @staticmethod
    def _error(*, status, raw):
        try:
            body = json.loads(raw.decode("utf-8"))
            detail = body.get("error", {})
            return CloudError(detail.get("message") or f"云端返回 HTTP {status}",
                              status=status, code=detail.get("code") or "CLOUD_ERROR")
        except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
            return CloudError(f"云端返回 HTTP {status}", status=status)

    @staticmethod
    def _decode(status, raw):
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise CloudError("云端返回内容无法解析", status=status,
                             code="CLOUD_BAD_RESPONSE") from None

    # --- surface ---------------------------------------------------------
    def health(self):
        return self._call("GET", "/healthz")

    def overview(self):
        return self._call("GET", "/api/overview")

    def chat(self, message, *, session_id=None):
        body = {"message": message}
        if session_id:
            body["session_id"] = session_id
        return self._call("POST", "/api/chat", body)

    def history(self, session_id, *, limit=50):
        return self._call("GET", f"/api/sessions/{session_id}/messages?limit={int(limit)}")

    def create_task(self, title, *, detail=None, due=None):
        body = {"title": title}
        if detail:
            body["detail"] = detail
        if due:
            body["due"] = due
        return self._call("POST", "/api/tasks", body)

    def list_tasks(self, *, status=None):
        suffix = f"?status={status}" if status else ""
        return self._call("GET", "/api/tasks" + suffix)

    def complete_task(self, task_id):
        return self._call("POST", f"/api/tasks/{task_id}/done")
