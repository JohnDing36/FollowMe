"""Reusable single-shot UNDERSTAND acceptance runner (test-only tooling).

The acceptance path goes through the product service: the model is never called
with a hand-written context. `--offline` builds a synthetic reader, blocks the
socket layer, injects a sender and checks the JSON the sender actually receives.
`load_backend_model()` already returns a ready model and is used directly.

Usage:
  python tools/run_understand_acceptance.py --offline
  python tools/run_understand_acceptance.py --budget <new.json> --workbook <path> --sheet <name> [--evidence <out.json>]
"""
import argparse
import hashlib
import json
import os
import socket
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "vendor/baseline/FollowMe/src"), str(ROOT / "tools")]

from followme_local.model_client import OpenAICompatibleModel, load_backend_model  # noqa: E402
from followme_local.model_port import ModelSettings, ModelUnavailable  # noqa: E402
from followme_local.service import LocalTaskService  # noqa: E402
from safe_diagnostic import safe_diagnostic  # noqa: E402

GOAL = "检查这张销售表的合计是否正确，发现问题时指导我修改。"
SOURCE_FILES = ("src/followme_local/service.py", "src/followme_local/model_client.py",
                "src/followme_local/model_port.py", "tools/safe_diagnostic.py",
                "tools/run_understand_acceptance.py")

VALID_UNDERSTANDING = {
    "understood": True,
    "summary": "核对销售表合计是否覆盖全部明细",
    "constraints": ["只读观察，不越界写入"],
    "small_goals": [{"key": "check_total", "text": "确认合计范围覆盖全部明细",
                     "acceptance_keys": ["total_covers_all"]}],
    "acceptance": [{"key": "total_covers_all", "text": "合计公式覆盖全部数据行",
                    "source": "用户要求检查合计是否正确", "verify_kind": "has_formula",
                    "verify_address": "B8"}],
    "questions": [],
    "uncertainties": ["未看到实际单元格，需读取后确认"],
}

SALES = {
    "A1": dict(cell_type="text", value="月份", display_text="月份"),
    "B1": dict(cell_type="text", value="销售额", display_text="销售额"),
    "A2": dict(cell_type="text", value="1月", display_text="1月"), "B2": dict(cell_type="number", value=12000),
    "A3": dict(cell_type="text", value="2月", display_text="2月"), "B3": dict(cell_type="number", value=9800),
    "A4": dict(cell_type="text", value="3月", display_text="3月"), "B4": dict(cell_type="number", value=13500),
    "A5": dict(cell_type="text", value="4月", display_text="4月"), "B5": dict(cell_type="number", value=11200),
    "A6": dict(cell_type="text", value="5月", display_text="5月"), "B6": dict(cell_type="number", value=10500),
    "A7": dict(cell_type="text", value="6月", display_text="6月"), "B7": dict(cell_type="number", value=12800),
    "A8": dict(cell_type="text", value="合计", display_text="合计"),
    "B8": dict(cell_type="number", value=57000, has_formula=True, formula="=SUM(B2:B6)"),
}


class SyntheticGrid:
    """Deterministic reader so the real service builds the real context."""

    def __init__(self, mapping=None, used="A1:B8"):
        self.mapping = dict(mapping) if mapping is not None else dict(SALES)
        self.used = used

    def used_range(self):
        return self.used

    def read_cell(self, ref, stop):
        data = self.mapping.get(ref.address, {})
        return ref.workbook, ref.sheet, dict(
            address=ref.address, cell_type=data.get("cell_type", "blank"),
            value=data.get("value"), has_formula=data.get("has_formula", False),
            formula=data.get("formula"), is_error=data.get("is_error", False),
            value2_raw=None, display_text=data.get("display_text", ""),
            error_text=data.get("error_text"))

    def close(self):
        pass


class OnlyUnderstandGate:
    """Single attempt, UNDERSTAND only, persisted before the service send."""

    def __init__(self, service, path, limit=1):
        self.service = service
        self.path = Path(path)
        self.limit = int(limit)
        self.used = 0
        self.stopped = False
        self.entries = []
        self.blocked = []
        self.evidence = {}
        self._flush()

    def _flush(self):
        tmp = str(self.path) + ".tmp"
        Path(tmp).write_text(json.dumps(dict(
            limit=self.limit, allowed=["UNDERSTAND"], used=self.used,
            stopped=self.stopped, attempts=self.entries, blocked=self.blocked,
            result=self.evidence), ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, str(self.path))

    def analyze(self, **kwargs):
        self.blocked.append("ANALYZE")
        self._flush()
        raise RuntimeError("NON_UNDERSTAND_BLOCKED")

    def chat(self, **kwargs):
        self.blocked.append("CHAT")
        self._flush()
        raise RuntimeError("NON_UNDERSTAND_BLOCKED")

    def understand(self, **kwargs):
        if self.stopped:
            raise RuntimeError("BATCH_STOPPED")
        if self.used >= self.limit:
            raise RuntimeError("LIMIT_REACHED")
        self.used += 1
        self.entries.append(dict(n=self.used, kind="UNDERSTAND", at=time.time()))
        self._flush()
        started = time.perf_counter()
        try:
            result = self.service.understand(**kwargs)
        except BaseException as exc:
            self.stopped = True
            self.evidence = dict(n=self.used, ok=False,
                                 code=getattr(exc, "code", None),
                                 request_sent=getattr(exc, "request_sent", None),
                                 diagnostic=safe_diagnostic(getattr(exc, "diagnostic", None)),
                                 error_type=type(exc).__name__,
                                 elapsed_s=round(time.perf_counter() - started, 3))
            self._flush()
            raise
        self.evidence = dict(n=self.used, ok=True, elapsed_s=round(time.perf_counter() - started, 3))
        self._flush()
        return result


def _envelope(payload):
    return json.dumps({"choices": [{"finish_reason": "stop",
                                    "message": {"role": "assistant",
                                                "content": json.dumps(payload, ensure_ascii=False)}}]},
                      ensure_ascii=False).encode("utf-8")


class _Sockets:
    def __init__(self):
        self.calls = 0
        self._saved = {}

    def block(self):
        outer = self
        for name in ("create_connection",):
            self._saved[name] = getattr(socket, name)

            def blocked(*args, **kwargs):
                outer.calls += 1
                raise AssertionError("SOCKET_EGRESS_REACHED")
            setattr(socket, name, blocked)
        self._saved["connect"] = socket.socket.connect
        self._saved["connect_ex"] = socket.socket.connect_ex
        socket.socket.connect = lambda *a, **k: blocked(*a, **k)
        socket.socket.connect_ex = lambda *a, **k: blocked(*a, **k)

    def restore(self):
        for name, value in self._saved.items():
            if name in ("connect", "connect_ex"):
                setattr(socket.socket, name, value)
            else:
                setattr(socket, name, value)


def _fictional_config():
    directory = Path(tempfile.mkdtemp(prefix="followme-acceptance-fictional-"))
    path = directory / "server.env"
    path.write_text("MAAS_BASE_URL=https://example.invalid/v1\n"
                    "MAAS_MODEL=fictional-model\n"
                    "MAAS_API_KEY=FICTIONAL-NOT-A-REAL-KEY\n"
                    "MAAS_TIMEOUT=5\n", encoding="utf-8")
    return path


def _context_summary(context):
    return dict(state=context.get("state"), sheet=context.get("sheet"),
                header=context.get("header"),
                detail_row_addresses=[row[0][0] for row in context.get("rows", []) if row],
                detail_cell_addresses=[cell[0] for row in context.get("rows", []) for cell in row],
                totals=[dict(address=item.get("address"), observed_formula=item.get("observed_formula"))
                        for item in context.get("candidate_total", [])],
                sampling=context.get("sampling"))


def offline_check():
    sockets = _Sockets()
    sockets.block()
    captured = {"entries": 0, "context": None, "body": None}
    ui_before = {name for name in sys.modules if name.startswith("followme_ui")}
    try:
        model = load_backend_model(_fictional_config())
        checks = {"model_type_ok": type(model) is OpenAICompatibleModel,
                  "settings_type_ok": type(getattr(model, "_settings", None)) is ModelSettings,
                  "not_double_wrapped": not isinstance(getattr(model, "_settings", None), OpenAICompatibleModel)}

        def sender(url, body, headers, timeout):
            captured["entries"] += 1
            captured["body"] = body
            request = json.loads(body.decode("utf-8"))
            content = json.loads(request["messages"][-1]["content"])
            captured["context"] = json.loads(content["workbook_context"])
            return _envelope(VALID_UNDERSTANDING)

        model._sender = sender
        model._real_sender = False
        root = Path(tempfile.mkdtemp(prefix="followme-acceptance-service-"))
        service = LocalTaskService(SyntheticGrid(), model=model, evidence_root=root)
        state = service.begin_intent(goal=GOAL, workbook=str(root / "sales.xlsx"),
                                     sheet="销售汇总", observe=True, cloud=True)
        checks["service_active"] = state["state"] == "ACTIVE" and state["cloud_allowed"] is True
        service.read()
        budget = root / "budget.json"
        gate = OnlyUnderstandGate(service, budget)
        result = gate.understand()
        context = captured["context"] or {}
        checks["used_product_service_context"] = bool(result.get("observation_signature"))
        checks["header_has_sales_columns"] = "月份" in (context.get("header") or []) and "销售额" in (context.get("header") or [])
        checks["context_has_total_formula"] = any(
            item.get("observed_formula") == "=SUM(B2:B6)" and item.get("address") == "B8"
            for item in context.get("candidate_total", []))
        tail_addresses = {cell[0] for row in context.get("rows", []) for cell in row}
        checks["context_has_tail_detail_B7"] = "B7" in tail_addresses
        checks["sampling_marked"] = isinstance(context.get("sampling"), dict)
        checks["reached_sender_once"] = captured["entries"] == 1
        checks["socket_never_used"] = sockets.calls == 0
        try:
            gate.understand()
            checks["second_attempt_blocked"] = False
        except RuntimeError as exc:
            checks["second_attempt_blocked"] = str(exc) == "LIMIT_REACHED"
        for name in ("analyze", "chat"):
            try:
                getattr(gate, name)()
            except RuntimeError:
                pass
        checks["blocked_ops"] = gate.blocked == ["ANALYZE", "CHAT"]
        data = json.loads(budget.read_text(encoding="utf-8"))
        checks["budget_one_attempt"] = data["used"] == 1 and data["allowed"] == ["UNDERSTAND"]
        checks["no_ui_imported"] = {name for name in sys.modules if name.startswith("followme_ui")} == ui_before
        print(json.dumps(checks, ensure_ascii=False))
        print("CONTEXT_SUMMARY", json.dumps(_context_summary(context), ensure_ascii=False))
        ok = all(value is True for key, value in checks.items() if key != "blocked_ops") and checks["blocked_ops"]
        return ok
    finally:
        sockets.restore()


def _norm(value):
    from pathlib import Path as _P
    return str(_P(value).resolve()).casefold()


def _open_isolated_excel(workbook):
    import win32com.client
    import pythoncom
    pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    app = win32com.client.DispatchEx("Excel.Application")
    app.Visible = True
    app.DisplayAlerts = False
    book = app.Workbooks.Open(str(workbook), 0, True)   # read-only, own instance
    return app, book


def _excel_pid(app):
    import ctypes
    out = ctypes.c_ulong()
    ctypes.windll.user32.GetWindowThreadProcessId(int(app.Hwnd), ctypes.byref(out))
    return out.value


def _close_isolated_excel(app, book, pid):
    import ctypes, gc, time
    try:
        book.Close(False)
    except Exception:
        pass
    try:
        app.Quit()
    except Exception:
        pass
    del book, app
    gc.collect()
    for _ in range(40):
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        code = ctypes.c_ulong()
        if not handle:
            return "exited"
        alive = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value == 259
        ctypes.windll.kernel32.CloseHandle(handle)
        if not alive:
            return "exited"
        time.sleep(0.25)
    handle = ctypes.windll.kernel32.OpenProcess(0x0001, False, pid)
    if handle:
        ctypes.windll.kernel32.TerminateProcess(handle, 1)
        ctypes.windll.kernel32.CloseHandle(handle)
        return "terminated_owned_pid"
    return "unknown"


def _precheck(service, workbook, sheet):
    from local_excel_connector import LocalExcelConnector
    connector = service.reader
    context, signature, blank = service._observation_facts()
    cells = {cell[0] for row in context.get("rows", []) for cell in row}
    totals = context.get("candidate_total", [])
    sampling = context.get("sampling") or {}
    checks = dict(
        workbook_matches=connector.active_workbook_key() == _norm(workbook),
        sheet_matches=connector.active_sheet() == sheet,
        state_existing=context.get("state") == "existing",
        header_present=bool(context.get("header")),
        total_formula_present=any(str(item.get("observed_formula") or "").upper().startswith("=SUM(")
                                  for item in totals),
        total_B8_present=any(item.get("address") == "B8" for item in totals),
        tail_detail_B7_present="B7" in cells,
        sampling_marked=bool(sampling),
        sampling_incomplete=sampling.get("complete") is False and sampling.get("detail_rows_omitted", 0) >= 1,
    )
    return checks, context, signature


def real_check(budget_path, evidence_path=None, config_path=None, workbook=None, sheet=None):
    cfg = Path(config_path) if config_path else (Path.home() / ".followme" / "server.env")
    budget = Path(budget_path)
    if budget.exists():
        raise SystemExit("ABORT: budget already exists -> %s" % budget)
    if not cfg.exists():
        raise SystemExit("ABORT: config missing")
    if not workbook or not sheet:
        raise SystemExit("ABORT: --workbook and --sheet are required for a real attempt")
    from local_excel_connector import LocalExcelConnector

    model = load_backend_model(cfg)
    assert type(model) is OpenAICompatibleModel, "unexpected model type"
    assert type(model._settings) is ModelSettings, "settings are not ModelSettings"
    app = book = None
    pid = None
    record = dict(outcome="UNEXPECTED", attempts=0, budget_used=0,
                  source_sha256={rel: hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()
                                 for rel in SOURCE_FILES})
    try:
        app, book = _open_isolated_excel(workbook)
        pid = _excel_pid(app)
        connector = LocalExcelConnector()
        connector.attach(app, book)
        service = LocalTaskService(connector, model=model,
                                   evidence_root=Path(tempfile.mkdtemp(prefix="followme-acceptance-real-")))
        area = connector.used_range() or None
        state = service.begin_intent(goal=GOAL, workbook=str(workbook), sheet=sheet,
                                     area=area, observe=True, cloud=True)
        if state.get("state") != "ACTIVE":
            raise SystemExit("ABORT: task did not become ACTIVE")
        service.read()
        checks, context, signature = _precheck(service, workbook, sheet)
        record.update(precheck=checks, observed_area=area, context_summary=_context_summary(context),
                      observation_signature=signature)
        if not all(checks.values()):
            record.update(outcome="PRECHECK_FAILED", attempts=0, budget_used=0,
                          transport_entries=0)
            status = "PRECHECK_FAILED"
            gate = None
        else:
            gate = OnlyUnderstandGate(service, budget)
            result = gate.understand()
            status = "OK"
            record.update(outcome="OK", attempts=1, budget_used=1,
                          elapsed_s=gate.evidence.get("elapsed_s"),
                          transport_entries="1 (response obtained)",
                          understanding={k: result.get(k) for k in
                                         ("understood", "summary", "constraints", "small_goals",
                                          "acceptance", "questions", "uncertainties")},
                          skipped=result.get("skipped"))
    except ModelUnavailable as exc:
        status = "FAILED"
        record.update(outcome="FAILED", attempts=1, budget_used=1,
                      code=exc.code, request_sent=exc.request_sent,
                      diagnostic=safe_diagnostic(exc.diagnostic),
                      elapsed_s=getattr(gate, "evidence", {}).get("elapsed_s") if "gate" in dir() and gate else None)
    except SystemExit:
        raise
    except BaseException as exc:
        status = "UNEXPECTED"
        record.update(outcome="UNEXPECTED", error_type=type(exc).__name__)
    finally:
        if "gate" in dir() and gate is not None:
            record.update(requested_others=gate.blocked,
                          analyze_requests=len([b for b in gate.blocked if b == "ANALYZE"]),
                          chat_requests=len([b for b in gate.blocked if b == "CHAT"]))
        if app is not None:
            record["excel_cleanup"] = _close_isolated_excel(app, book, pid)
            record["excel_owned_pid"] = pid
        if evidence_path:
            Path(evidence_path).write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    print("OUTCOME", status)
    print("PRECHECK", json.dumps(record.get("precheck"), ensure_ascii=False))
    print("ATTEMPTS", record.get("attempts"), "BUDGET", budget, "ELAPSED_S", record.get("elapsed_s"))
    print("CONTEXT_SUMMARY", json.dumps(record.get("context_summary"), ensure_ascii=False))
    if status == "OK":
        print(json.dumps(record.get("understanding"), ensure_ascii=False, indent=1))
    elif status == "FAILED":
        print(json.dumps(dict(code=record.get("code"), request_sent=record.get("request_sent"),
                              diagnostic=record.get("diagnostic")), ensure_ascii=False))
    return status == "OK"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--budget")
    parser.add_argument("--evidence")
    parser.add_argument("--config")
    parser.add_argument("--workbook")
    parser.add_argument("--sheet")
    args = parser.parse_args()
    if args.offline:
        raise SystemExit(0 if offline_check() else 1)
    if not args.budget:
        raise SystemExit("--budget <new file> required for a real attempt")
    ok = real_check(args.budget, args.evidence, args.config, args.workbook, args.sheet)
    raise SystemExit(0 if ok else 2)


if __name__ == "__main__":
    main()