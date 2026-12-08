"""Test-only acceptance budget gate for real model sends.

Not part of the product UI/permission/quota. Only installed by a test-only worker
launch (--acceptance-budget/--acceptance-file). Count is persisted in a file with a
cross-process lock so new tasks, service reset_quota, and scenario switches cannot
reset the batch budget.
"""
import json
import os
import time

from safe_diagnostic import safe_diagnostic

try:
    import msvcrt
except Exception:  # pragma: no cover - non-Windows fallback
    msvcrt = None


def _failure_evidence(error):
    """Persist only fixed failure tokens: code, send state and safe diagnostic.

    Never writes the exception message, model text, request body, headers or
    key material into the budget file.
    """
    code = getattr(error, "code", None)
    if type(code) is not str or not 1 <= len(code) <= 64:
        code = type(error).__name__[:64]
    sent = getattr(error, "request_sent", None)
    if sent is not True and sent is not False and sent != "UNKNOWN":
        sent = None
    return {"code": code, "request_sent": sent,
            "diagnostic": safe_diagnostic(getattr(error, "diagnostic", None))}


class BudgetExceeded(Exception):
    pass


class BatchStopped(Exception):
    pass


class AcceptanceBudget:
    def __init__(self, limit, path):
        self.limit = int(limit)
        self.path = os.path.abspath(path)
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        if not os.path.exists(self.path):
            self._write({"limit": self.limit, "used": 0, "stopped": False, "attempts": []})

    def _read(self):
        with open(self.path, "r", encoding="utf-8") as handle:
            return json.load(handle)

    def _write(self, data):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)
        os.replace(tmp, self.path)

    def _locked(self, mutator):
        lock = self.path + ".lock"
        with open(lock, "a+b") as handle:
            handle.write(b"0")
            handle.flush()
            handle.seek(0)
            if msvcrt is not None:
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            try:
                data = self._read()
                result = mutator(data)
                self._write(data)
                return result
            finally:
                if msvcrt is not None:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

    def state(self):
        return self._locked(lambda data: dict(data))

    def reserve(self, kind):
        def mutate(data):
            if data.get("stopped"):
                raise BatchStopped("本批已在失败后停止，拒绝后续发送")
            if data.get("used", 0) >= self.limit:
                raise BudgetExceeded("本批真实请求已达上限 %d，发送前拒绝" % self.limit)
            data["used"] = data.get("used", 0) + 1
            number = data["used"]
            data.setdefault("attempts", []).append(
                {"n": number, "kind": str(kind), "at": time.time()})
            return number
        return self._locked(mutate)

    def finish(self, number, ok, error=None):
        def mutate(data):
            evidence = None if ok or not isinstance(error, BaseException) else _failure_evidence(error)
            for item in data.get("attempts", []):
                if item.get("n") == number:
                    item["result"] = "ok" if ok else "failed"
                    if not ok:
                        item["error"] = (type(error).__name__ if isinstance(error, BaseException)
                                         else str(error or "")[:120])
                        if evidence is not None:
                            item.update(evidence)
            if not ok:
                data["stopped"] = True
                data["stop_reason"] = (type(error).__name__ if isinstance(error, BaseException)
                                       else str(error or "")[:120])
                if evidence is not None:
                    data["stop_code"] = evidence["code"]
                    data["stop_request_sent"] = evidence["request_sent"]
                    if evidence["diagnostic"] is not None:
                        data["stop_diagnostic"] = evidence["diagnostic"]
        self._locked(mutate)


class BudgetedModel:
    """Wrap the real model; reserve before send, stop after any failure."""

    def __init__(self, model, budget):
        self._model = model
        self._budget = budget

    def status(self):
        return self._model.status()

    def _run(self, kind, call):
        number = self._budget.reserve(kind)   # raises BEFORE any send
        try:
            result = call()
        except BaseException as exc:
            self._budget.finish(number, False, exc)
            raise
        self._budget.finish(number, True)
        return result

    def analyze(self, **request):
        return self._run("ANALYZE", lambda: self._model.analyze(**request))

    def respond(self, **request):
        return self._run("CHAT", lambda: self._model.respond(**request))

    def understand(self, **request):
        return self._run("UNDERSTAND", lambda: self._model.understand(**request))