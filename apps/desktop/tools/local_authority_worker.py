"""Owned serial authority process, not an HTTP API or a model tool surface."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path

import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "vendor/baseline/FollowMe/src"), str(ROOT / "tools")]
from followme_local.service import LocalTaskService
from local_excel_connector import LocalExcelConnector, path_key
from followme_local.model_client import load_backend_model
from followme_local.model_port import ModelUnavailable, DisconnectedModel
from followme_shared.task_wire import FRAME_LIMIT, READ_RESULT_LIMIT, encode_read_chunks
from safe_diagnostic import safe_diagnostic

_LOCATE_LOG = None
RPC_E_CALL_REJECTED = -2147418111


def _log_locate(payload):
    if not _LOCATE_LOG:
        return
    try:
        record = dict(at=__import__("time").time(),
                      source_snapshot_id=payload.get("source_snapshot_id"),
                      observed_snapshot_id=payload.get("observed_snapshot_id"),
                      address=(payload.get("ref") or {}).get("address"),
                      visible=bool((payload.get("geometry") or {}).get("visible")),
                      task_revision=payload.get("task_revision"),
                      permission_version=payload.get("permission_version"))
        with open(_LOCATE_LOG, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass


def dispatch(service, op, params, *, on_preview=None):
    shapes = {"STATE": set(), "PROBE": set(),
              "BEGIN_INTENT": {"goal", "workbook", "sheet", "area", "observe", "cloud", "persist"},
              "SWITCH_SHEET": {"sheet"},
              "PROPOSE": {"goal", "requirements", "expected", "workbook", "sheet", "area", "result", "persist"},
              "CONFIRM": {"token"}, "READ": set(), "LOCATE": {"snapshot_id"}, "SET_CLOUD": {"allow"}, "ANALYZE": set(), "CHAT": {"message"},
              "PAUSE": set(), "RESUME": set(), "REVOKE": set(), "CLOSE": set(),
              "EVALUATE": {"acceptance", "closing"}, "ARCHIVE": {"closing"}, "HISTORY": set(), "RESTORE": {"record_id"},
              "UNDERSTAND": set(), "LOCATE_TARGET": {"kind", "name"}, "FOREGROUND": set(),
              "LIST_WINDOWS": set(), "INSPECT_WINDOW": {"hwnd"},
              "WATCH_FOREGROUND": set(),
              "PLAN_UNIVERSAL": {"hwnd", "goal", "allow_cloud"},
              "LOCATE_WINDOW_CONTROL": {"hwnd", "name"},
              "ASK_UNIVERSAL": {"hwnd", "goal", "question", "allow_cloud"},
              "INSPECT_DOCUMENT": {"path"},
              "REVIEW_DOCUMENT": {"path", "goal", "allow_cloud"},
              "ASK_DOCUMENT": {"path", "goal", "question", "allow_cloud"},
              "TELEMETRY": set(),
              "SET_ROUTING_MODE": {"mode"},
              "VISION_LOCATE_L2": {"hwnd", "goal", "confirmed", "allow_cloud"},
              "CHAIN_CREATE": {"title", "template", "steps"},
              "CHAIN_STATUS": set(),
              "CHAIN_ADVANCE": set(),
              "CHAIN_SKIP": set(),
              "CHAIN_RESET": set(),
              "HABIT_RECORD": {"app_category", "trigger_kind", "prevention_tip"},
              "HABIT_RECALL": {"app_category", "signals"},
              "HABIT_DISMISS": {"pattern_id"},
              "HABIT_CLEAR": set(),
              "INSPECT_WPS_WRITER": {"hwnd"}}
    analysis_retry = op == "ANALYZE" and type(params) is dict and params == {"retry": True} and params["retry"] is True
    reconciliation = (op == "ANALYZE" and type(params) is dict and set(params) == {"reconciliation"}
                      and type(params["reconciliation"]) is dict)
    paged_read = (op == "READ" and type(params) is dict and set(params) == {"page_cursor", "page_move"}
                  and type(params["page_cursor"]) is str and type(params["page_move"]) is int)
    range_read = (op == "READ" and type(params) is dict and set(params) == {"read_range", "range_scope"}
                  and type(params["read_range"]) is str and type(params["range_scope"]) is dict)
    background_read = (op == "READ" and type(params) is dict
                       and set(params) in ({"known_collection"}, {"known_collection", "page_cursor", "page_move"})
                       and type(params["known_collection"]) is int
                       and (len(params) == 1
                            or (type(params["page_cursor"]) is str and type(params["page_move"]) is int)))
    if op not in shapes or type(params) is not dict or (set(params) != shapes[op]
            and not (analysis_retry or reconciliation or paged_read or range_read or background_read)):
        raise ValueError("请求不属于明确的本地任务操作")
    if op in ("EVALUATE", "ARCHIVE") and params["closing"] not in (None, {"kind": "user_end", "observed": True}):
        raise ValueError("保存与关闭事实须由 Excel 连接器确认")
    if op == "STATE":
        return service.state()
    if op == "PROBE":
        if service.state().get("task_id"):
            raise ValueError("请先结束当前任务，再选择工作簿。")
        return service.reader.probe()
    if op == "BEGIN_INTENT":
        return service.begin_intent(**params)
    if op == "SWITCH_SHEET":
        return service.switch_sheet(params["sheet"])
    if op == "PROPOSE":
        return service.propose(**params)
    if op == "CONFIRM":
        return service.confirm(params["token"])
    if op == "FOREGROUND":
        return service.foreground()
    if op == "LOCATE":
        result = service.locate(params["snapshot_id"])
        _log_locate(result)
        return result
    if op == "SET_CLOUD":
        return service.set_cloud(params["allow"])
    if op == "ANALYZE":
        if reconciliation:
            return service.analyze(reconciliation=params["reconciliation"])
        return service.analyze(retry=True) if analysis_retry else service.analyze()
    if op == "CHAT":
        return service.ask(params["message"])
    if op == "READ":
        if background_read and on_preview is not None:
            params = dict(params, on_preview=on_preview)
        collection = service.read(**params)
        if collection.get("refresh_deferred") is True or collection.get("calculation_pending") is True:
            return collection
        # Keep shared TaskSpec/permission data once rather than repeating the
        # entire 200-cell envelope inside every individual snapshot request.
        snapshots = collection["snapshots"]
        shared_keys = ("task", "permissions", "phase", "proposal", "task_revision_version", "permission_version", "exploration_budget_id")
        context = {key: snapshots[0]["request"][key] for key in shared_keys}
        collection["request_context"] = context
        for snapshot in snapshots:
            request = snapshot["request"]
            if any(request[key] != context[key] for key in shared_keys):
                raise ValueError("观测引用不属于同一任务和权限上下文")
            snapshot["request"] = {key: value for key, value in request.items() if key not in shared_keys}
        collection["wire_format"] = "shared_request_context_v1"
        return collection
    if op == "UNDERSTAND":
        return service.understand()
    if op == "LOCATE_TARGET":
        return service.locate_target({"kind": params["kind"], "name": params["name"]})
    if op == "EVALUATE":
        return service.evaluate(params["acceptance"], params["closing"])
    if op == "ARCHIVE":
        return service.archive(params["closing"])
    if op == "HISTORY":
        return {"records": service.history()}
    if op == "RESTORE":
        return service.restore(params["record_id"])
    if op == "PAUSE":
        return service.pause()
    if op == "RESUME":
        return service.resume()
    if op == "REVOKE":
        return service.revoke()
    if op == "LIST_WINDOWS":
        from followme_local.universal_guide import list_desktop_windows
        return {"windows": list_desktop_windows()}
    if op == "WATCH_FOREGROUND":
        from followme_local.universal_guide import classify_foreground_scene, watch_foreground_desktop
        snap = watch_foreground_desktop()
        if isinstance(snap, dict):
            telemetry = getattr(service, "telemetry", None)
            if telemetry is not None and isinstance(snap.get("l1_latency_ms"), (int, float)):
                telemetry.record_l1(snap["l1_latency_ms"], op="watch_foreground")
            if snap.get("window") and not snap.get("is_self") and not snap.get("is_desktop"):
                allow_cloud_scene = False
                try:
                    st = service.state()
                    allow_cloud_scene = bool(st.get("cloud_allowed")) and float(snap.get("idle_seconds") or 0.0) >= 8.0
                except Exception:
                    allow_cloud_scene = False
                snap["activity_scene"] = classify_foreground_scene(
                    snap["window"],
                    snap.get("quick_controls") or (),
                    model=getattr(service, "model", None),
                    allow_cloud=allow_cloud_scene,
                )
            chains = getattr(service, "chains", None)
            if chains is not None and snap.get("window"):
                handoff = chains.on_foreground_window(snap["window"])
                if handoff is not None:
                    snap["chain_handoff"] = handoff
            habits = getattr(service, "habits", None)
            if habits is not None and snap.get("window"):
                win = snap["window"]
                signals = []
                err = snap.get("error_signal")
                if isinstance(err, dict):
                    signals.extend([str(err.get("title") or ""), str(err.get("message") or "")])
                recalled = habits.recall(app_category=win.get("category"), signals=signals, limit=2)
                if recalled:
                    snap["habit_tips"] = recalled
        return snap
    if op == "INSPECT_WINDOW":
        from followme_local.universal_guide import inspect_window_controls
        return inspect_window_controls(int(params["hwnd"]))
    if op == "PLAN_UNIVERSAL":
        from followme_local.universal_guide import inspect_window_controls, plan_universal_guidance
        inspected = inspect_window_controls(int(params["hwnd"]))
        return plan_universal_guidance(
            params["goal"], inspected["window"], inspected["controls"],
            model=getattr(service, "model", None), allow_cloud=bool(params["allow_cloud"]),
        )
    if op == "LOCATE_WINDOW_CONTROL":
        from followme_local.universal_guide import locate_window_control
        res = locate_window_control(int(params["hwnd"]), params["name"])
        telemetry = getattr(service, "telemetry", None)
        if telemetry is not None and isinstance(res, dict) and isinstance(res.get("l1_latency_ms"), (int, float)):
            telemetry.record_l1(res["l1_latency_ms"], op="locate_control")
        return res
    if op == "ASK_UNIVERSAL":
        from followme_local.universal_guide import inspect_window_controls, ask_universal
        inspected = inspect_window_controls(int(params["hwnd"]))
        return ask_universal(
            params["goal"], inspected["window"], inspected["controls"], params["question"],
            model=getattr(service, "model", None), allow_cloud=bool(params["allow_cloud"]),
        )
    if op == "INSPECT_DOCUMENT":
        from followme_local.document_studio import inspect_document
        return inspect_document(params["path"])
    if op == "REVIEW_DOCUMENT":
        from followme_local.document_studio import review_document
        return review_document(
            params["path"], params["goal"],
            model=getattr(service, "model", None), allow_cloud=bool(params["allow_cloud"]),
        )
    if op == "ASK_DOCUMENT":
        from followme_local.document_studio import ask_document
        return ask_document(
            params["path"], params["goal"], params["question"],
            model=getattr(service, "model", None), allow_cloud=bool(params["allow_cloud"]),
        )
    if op == "TELEMETRY":
        if hasattr(service, "telemetry_snapshot"):
            return service.telemetry_snapshot()
        return service.telemetry.snapshot()
    if op == "SET_ROUTING_MODE":
        return service.set_routing_mode(params["mode"])
    if op == "VISION_LOCATE_L2":
        return service.vision_locate_l2(
            hwnd=int(params["hwnd"] or 0),
            goal=params["goal"],
            confirmed=params["confirmed"],
            allow_cloud=bool(params["allow_cloud"]),
        )
    if op == "CHAIN_CREATE":
        return service.chain_create(
            title=params["title"],
            template=params["template"],
            steps=params["steps"],
        )
    if op == "CHAIN_STATUS":
        return service.chain_status()
    if op == "CHAIN_ADVANCE":
        return service.chain_advance()
    if op == "CHAIN_SKIP":
        return service.chain_skip()
    if op == "CHAIN_RESET":
        return service.chain_reset()
    if op == "HABIT_RECORD":
        return service.habit_record(
            app_category=params["app_category"],
            trigger_kind=params["trigger_kind"],
            prevention_tip=params["prevention_tip"],
        )
    if op == "HABIT_RECALL":
        return service.habit_recall(
            app_category=params["app_category"],
            signals=params["signals"],
        )
    if op == "HABIT_DISMISS":
        return service.habit_dismiss(pattern_id=params["pattern_id"])
    if op == "HABIT_CLEAR":
        return service.habit_clear()
    if op == "INSPECT_WPS_WRITER":
        if hasattr(service, "inspect_wps_writer"):
            return service.inspect_wps_writer(int(params["hwnd"]))
        from followme_local.wps_adapter import inspect_wps_writer
        return inspect_wps_writer(int(params["hwnd"]))
    return service.close()


def _normalize_sent(sent):
    if sent is not None and sent is not True and sent is not False and sent != "UNKNOWN":
        return "UNKNOWN"
    return sent



def _model_failure(error):
    sent = _normalize_sent(getattr(error, "request_sent", None))
    code = getattr(error, "code", None)
    if type(code) is not str or not 1 <= len(code) <= 64:
        if sent is True:
            code = "MODEL_RESPONSE_REJECTED"
        elif sent == "UNKNOWN":
            code = "MODEL_TRANSPORT"
        elif sent is False:
            code = "MODEL_NOT_SENT"
        else:
            code, sent = "MODEL_UNCONFIRMED", "UNKNOWN"
    return code, sent


def _rejection(op, error):
    sent = _normalize_sent(getattr(error, "request_sent", None))
    code = getattr(error, "code", None)
    if type(code) is not str or not 1 <= len(code) <= 64:
        code = "LOCAL_REJECTED"
    if sent is None:
        sent = "UNKNOWN" if op in ("ANALYZE", "CHAT") else False
    return code, sent


def serve(service, incoming, outgoing):
    import queue
    import threading
    lines = queue.Queue(maxsize=128)

    def _read_pipe():
        while True:
            try:
                line = incoming.readline(32769)
            except Exception:
                line = ""
            lines.put(line)
            if not line:
                return

    threading.Thread(target=_read_pipe, daemon=True).start()
    reader_obj = getattr(service, "reader", None)
    try:
        while True:
            try:
                line = lines.get(timeout=0.05)
            except queue.Empty:
                # Between requests the owning thread must keep pumping COM so
                # Excel events are delivered here (correct STA), bounded per tick.
                if reader_obj is not None and hasattr(reader_obj, "pump_once"):
                    try:
                        reader_obj.pump_once()
                    except Exception:
                        pass
                continue
            if not line:
                return
            rid, op = None, None
            try:
                if len(line) > 32768:
                    raise ValueError("请求过长")
                request = json.loads(line)
                if type(request) is not dict or set(request) != {"request_id", "op", "params"}:
                    raise ValueError("请求格式错误")
                rid, op = request["request_id"], request["op"]
                if type(rid) is not str or not 1 <= len(rid) <= 160 or type(op) is not str:
                    raise ValueError("请求编号无效")
                params = request["params"]
                if op == "READ" and type(params) is dict and "known_collection" in params:
                    def emit_preview(preview):
                        body = json.dumps({"request_id": rid, "read_preview": preview},
                                          ensure_ascii=False, allow_nan=False)
                        outgoing.write(body + "\n")
                        outgoing.flush()

                    payload = dispatch(service, op, params, on_preview=emit_preview)
                else:
                    payload = dispatch(service, op, params)
                response = {"request_id": rid, "ok": True, "payload": payload}
            except ModelUnavailable as error:
                code, sent = _model_failure(error)
                response = {"request_id": rid, "ok": False, "message": str(error)[:600],
                            "code": code, "request_sent": sent}
                diagnostic = safe_diagnostic(getattr(error, "diagnostic", None))
                if diagnostic is not None:
                    response["diagnostic"] = diagnostic
            except (ValueError, KeyError) as error:
                message = str(error)[:600]
                code, sent = _rejection(op, error)
                response = {"request_id": rid, "ok": False, "message": message,
                            "code": code, "request_sent": sent}
            except Exception as error:
                if op in ("READ", "LOCATE") and getattr(error, "hresult", None) == RPC_E_CALL_REJECTED:
                    response = {"request_id": rid, "ok": False, "message": "Excel 正忙，暂时无法读取或定位。",
                                "code": "EXCEL_BUSY", "request_sent": False}
                else:
                    response = {"request_id": rid, "ok": False,
                                "message": "读取或本地服务失败，本次没有可发布的新结果。请确认Excel目标；必要时重新启动。",
                                "code": "LOCAL_UNKNOWN",
                                "request_sent": "UNKNOWN" if op in ("ANALYZE", "CHAT") else False}
            body = json.dumps(response, ensure_ascii=False, allow_nan=False)
            encoded = body.encode("utf-8")
            if len(encoded) + 2 > FRAME_LIMIT:
                if op == "READ" and response["ok"] and len(encoded) <= READ_RESULT_LIMIT:
                    for chunk in encode_read_chunks(encoded, rid):
                        outgoing.write(chunk + "\n")
                        outgoing.flush()
                    continue
                message = "结果超过本地传输上限，请缩小范围后重新确认。"
                if op == "READ":
                    message = "结果超过本地传输上限。请在当前任务输入更小的范围，再点「读取指定范围」。"
                body = json.dumps({"request_id": rid, "ok": False, "message": message,
                                   "code": "RESULT_TOO_LARGE", "request_sent": None})
            outgoing.write(body + "\n")
            outgoing.flush()
            if op == "CLOSE" or len(line) > 32768:
                return
    finally:
        service.close()


class _CheckModel:
    """Test-only injected advice for the dedicated check entry (positioning only)."""
    _skip_privacy_gateway = True

    def status(self):
        return {"state": "TEST_TRANSPORT", "verified_call": False, "model": "injected-check"}
    def analyze(self, **request):
        return dict(summary="测试建议，仅验证定位", hint="测试建议，仅验证定位",
                    needs_clarification=False, question="", issues=None,
                    steps=[dict(text="在功能区打开插入选项卡", target_kind="ribbon",
                                target_name="插入", done_when="插入选项卡可见")])
    def respond(self, **request):
        raise ModelUnavailable("测试入口不支持聊天", request_sent=False, code="CHECK_MODE")
    def understand(self, **request):
        # Positioning-only check entry: return a minimal valid understanding so the
        # task can reach advice/guidance. No model call, no real goal understanding.
        return dict(understood=True,
                    summary="测试入口：仅验证非单元格定位与覆盖层，不做真实目标理解",
                    constraints=[], small_goals=[], acceptance=[],
                    questions=[], uncertainties=[])


def _serve_isolated_check(args):
    import tempfile
    import pythoncom
    import win32com.client
    pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    app = win32com.client.DispatchEx("Excel.Application")
    wb = None
    try:
        app.Visible = True
        app.DisplayAlerts = False
        wb = app.Workbooks.Add()
        ws = wb.Worksheets(1)
        ws.Name = "Sheet1"
        ws.Range("A1").Value = 1
        path = str(Path(tempfile.mkdtemp(prefix="followme-e19r1-check-")) / "followme_e19r1_check.xlsx")
        wb.SaveAs(path)
        ws.Activate()
        connector = LocalExcelConnector()
        connector.attach(app, wb)          # explicit instance; never GetActiveObject fallback
        service = LocalTaskService(connector, evidence_root=args.evidence_root, model=_CheckModel())
        try:
            serve(service, sys.stdin, sys.stdout)
        finally:
            service.close()
    finally:
        try:
            if wb is not None:
                wb.Close(SaveChanges=False)
        except Exception:
            pass
        try:
            app.Quit()
        except Exception:
            pass
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass


@contextmanager
def _open_isolated_replay(path, sheet):
    """Open THIS round's synthetic copy in a private Excel instance and verify it."""
    from threading import Thread

    import pythoncom
    import pywintypes
    import win32api
    import win32com.client
    import win32con
    import win32event
    import win32process

    target = Path(path).resolve()
    if not target.is_file():
        raise RuntimeError("回放副本不存在")
    if not isinstance(sheet, str) or not sheet.strip():
        raise RuntimeError("缺少回放工作表名")
    marker = Path(str(target) + ".excelpid")
    app = book = connector = process = None
    pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    try:
        app = win32com.client.DispatchEx("Excel.Application")
        _, pid = win32process.GetWindowThreadProcessId(int(app.Hwnd))
        process = win32api.OpenProcess(win32con.SYNCHRONIZE | win32con.PROCESS_TERMINATE, False, pid)
        app.Visible = True
        app.DisplayAlerts = False
        book = app.Workbooks.Open(str(target), 0, False)
        if path_key(book.FullName) != path_key(str(target)):
            raise RuntimeError("回放副本完整路径不匹配")
        names = [str(ws.Name) for ws in book.Worksheets]
        if sheet not in names:
            raise RuntimeError("回放工作表不存在：" + sheet)
        book.Worksheets(sheet).Activate()
        connector = LocalExcelConnector()
        bound = connector.attach(app, book, initialize_com=False)
        if path_key(bound["workbook"]) != path_key(str(target)) or bound["sheet"] != sheet:
            raise RuntimeError("隔离回放绑定到了错误的工作簿或工作表")
        try:
            marker.write_text(str(pid), encoding="utf-8")
        except OSError:
            pass
        yield connector
    finally:
        # The watchdog only waits on the process handle from DispatchEx. COM
        # calls and release stay on the apartment that opened the workbook.
        watchdog = None
        if process is not None:
            def stop_after_timeout():
                if win32event.WaitForSingleObject(process, 5000) == win32event.WAIT_TIMEOUT:
                    try:
                        win32api.TerminateProcess(process, 1)
                    except pywintypes.error:
                        pass   # The owner checks the actual exit below.

            watchdog = Thread(target=stop_after_timeout, daemon=True)
            watchdog.start()
        try:
            if connector is not None:
                connector.close()
            if book is not None:
                try:
                    book.Close(SaveChanges=False)
                except Exception:
                    pass
        finally:
            try:
                if app is not None:
                    app.Quit()
            except Exception:
                pass
            finally:
                book = app = None
                pythoncom.CoUninitialize()
                if watchdog is not None:
                    watchdog.join(6)
                    if watchdog.is_alive():
                        raise RuntimeError("隔离 Excel 进程退出未确认")
                    try:
                        if win32event.WaitForSingleObject(process, 1000) != win32event.WAIT_OBJECT_0:
                            raise RuntimeError("隔离 Excel 进程退出未确认")
                        try:
                            marker.unlink(missing_ok=True)
                        except OSError:
                            pass
                    finally:
                        process.Close()


class ReplayAnalyzeModel:
    """Test-only replay: builds an Advice from the CURRENT authorized observation.

    No network, no model. The service still validates evidence ids and binds the
    target, so the replay cannot bypass the normal binding rules.
    """
    _skip_privacy_gateway = True

    def __init__(self, scenario="sales"):
        self.scenario = scenario

    def status(self):
        return dict(state="TEST_TRANSPORT", verified_call=False, model="test-replay")

    def understand(self, **request):
        return dict(understood=True, summary="【测试回放】目标理解占位；不调用模型。",
                    constraints=[], small_goals=[], acceptance=[], questions=[], uncertainties=[])

    def respond(self, **request):
        raise ModelUnavailable("测试回放不提供对话", request_sent=False, code="MODEL_NOT_CONFIGURED")

    def analyze(self, *, task_instruction, authorized_snapshot_json, reconciliation=None):
        if reconciliation is not None:
            raise ModelUnavailable("当前验收回放不提供对账解释", request_sent=False, code="MODEL_NOT_CONFIGURED")
        if self.scenario == "family":
            return self._family_analyze(authorized_snapshot_json)
        import re
        cells = [json.loads(item) for item in authorized_snapshot_json]
        evidence_ids = [cell["evidence_id"] for cell in cells]
        target = None
        covered_max = None
        column = None
        for cell in cells:
            formula = str(cell.get("formula") or "").replace(" ", "").upper()
            match = re.search(r"SUM\(([A-Z]+)(\d+):([A-Z]+)(\d+)\)", formula)
            position = re.fullmatch(r"([A-Z]+)([0-9]+)", cell["address"])
            if match and position:
                target, column = cell, match.group(1)
                covered_max = max(int(match.group(2)), int(match.group(4)))
                total_row = int(position.group(2))
                if (match.span() == (1, len(formula)) and formula.startswith("=")
                        and self._verified_sales_total(cells, target, match)):
                    return dict(summary="【测试回放·非真实AI】观察到的月度明细均已计入合计。",
                                hint="当前合计与观察到的月度明细相符。",
                                steps=[], needs_clarification=False, question="", issues=[])
                break
        issue = None
        if target is not None:
            tail = any(
                (position := re.fullmatch(rf"{column}([0-9]+)", cell["address"])) is not None
                and covered_max < int(position.group(1)) < total_row
                and cell.get("cell_type") == "number" and cell.get("value") is not None
                for cell in cells
            )
            if tail:
                issue = dict(target_evidence_id=target["evidence_id"], target_address=target["address"],
                             issue_type="求和范围可能遗漏",
                             reason="合计公式为 " + str(target["formula"]) + "，其后仍有同列数值明细。",
                             impact="若这些相邻行属于同一批明细，合计可能偏小。",
                             uncertainty="相邻行是否应计入需用户确认。")
        steps = []
        if target is not None:
            steps = [dict(text="查看合计单元格的求和范围", target_kind="cell",
                          target_evidence_id=target["evidence_id"], target_address=target["address"],
                          done_when="确认求和范围覆盖全部明细"),
                     dict(text="若范围不足，将公式改为覆盖全部明细", target_kind="cell",
                          target_evidence_id=target["evidence_id"], target_address=target["address"],
                          done_when="合计覆盖全部明细")]
        return dict(summary="【测试回放·非真实AI】核对合计公式的求和范围是否覆盖全部明细。",
                    hint="先确认公式范围，再决定是否修改。",
                    steps=steps or [dict(text="核对当前合计", target_kind="cell",
                                         target_evidence_id=evidence_ids[0], done_when="核对完成")],
                    needs_clarification=False, question="",
                    issues=[issue] if issue else [])


    @staticmethod
    def _verified_sales_total(cells, target, match):
        """Prove coverage for the labeled monthly sales fixture using this read."""
        import re
        start_column, start, end_column, end = match.groups()
        first_row, last_row = int(start), int(end)
        total_row = last_row + 1
        if (start_column != end_column or target["address"] != f"{start_column}{total_row}"
                or not 2 <= first_row <= last_row or last_row - first_row + 1 > len(cells)):
            return False
        by_address = {cell["address"]: cell for cell in cells}
        header_row = first_row - 1
        if by_address.get(f"{start_column}{header_row}", {}).get("value") != "销售额":
            return False
        month_columns = [
            position.group(1) for cell in cells
            if cell.get("value") == "月份"
            and (position := re.fullmatch(rf"([A-Z]+){header_row}", cell["address"])) is not None
        ]
        if len(month_columns) != 1:
            return False
        month_column = month_columns[0]
        if by_address.get(f"{month_column}{total_row}", {}).get("value") not in ("合计", "总计"):
            return False
        amounts = []
        for row in range(first_row, total_row):
            month = by_address.get(f"{month_column}{row}", {}).get("value")
            amount = by_address.get(f"{start_column}{row}", {})
            if (not isinstance(month, str) or not re.fullmatch(r"(?:[1-9]|1[0-2])月", month)
                    or amount.get("is_error") or amount.get("cell_type") != "number"
                    or type(amount.get("value")) not in (int, float)):
                return False
            amounts.append(amount["value"])
        return (not target.get("is_error") and target.get("cell_type") == "number"
                and type(target.get("value")) in (int, float)
                and abs(target["value"] - sum(amounts)) < 0.005)

    def _family_analyze(self, authorized_snapshot_json):
        import re
        cells = [json.loads(item) for item in authorized_snapshot_json]
        evidence_ids = [cell["evidence_id"] for cell in cells]

        def split(address):
            match = re.fullmatch(r"([A-Z]+)([0-9]+)", str(address or "").upper())
            if not match:
                return None
            column = 0
            for ch in match.group(1):
                column = column * 26 + (ord(ch) - 64)
            return column, int(match.group(2))

        parsed = []
        for cell in cells:
            position = split(cell.get("address"))
            if position:
                parsed.append((position[0], position[1], cell))
        if not parsed:
            return dict(summary="【测试回放·家庭开支】先建立表头。",
                        hint="从 A1 开始写：日期、项目、金额。",
                        steps=[dict(text="在 A1 开始建立表头", target_kind="cell",
                                    target_evidence_id=evidence_ids[0], target_address="A1",
                                    done_when="填入表头")],
                        needs_clarification=False, question="",
                        issues=[])

        header_row = min(row for _, row, _ in parsed)
        amount_column = None
        for column, row, cell in parsed:
            if row == header_row and cell.get("cell_type") == "text":
                text = str(cell.get("value") or "")
                if any(word in text for word in ("金额", "支出", "费用", "价钱")):
                    amount_column = column
                    break
        if amount_column is None:
            counts = {}
            for column, _, cell in parsed:
                if cell.get("cell_type") == "number" and cell.get("value") is not None:
                    counts[column] = counts.get(column, 0) + 1
            amount_column = max(counts, key=counts.get) if counts else None
        if amount_column is None:
            first = min(parsed, key=lambda item: (item[1], item[0]))[2]
            return dict(summary="【测试回放·家庭开支】先建立表头与明细。",
                        hint="从 A1 开始写：日期、项目、金额。",
                        steps=[dict(text="建立表头并录入第一笔支出", target_kind="cell",
                                    target_evidence_id=first["evidence_id"],
                                    target_address=first["address"], done_when="填入表头")],
                        needs_clarification=False, question="", issues=[])

        data = [(row, cell) for column, row, cell in parsed
                if column == amount_column and row > header_row
                and cell.get("cell_type") == "number" and cell.get("value") is not None]
        total_rows = [row for column, row, cell in parsed if column == amount_column and cell.get("formula")]
        first_column_text = {}
        for column, row, cell in parsed:
            if cell.get("cell_type") == "text":
                first_column_text.setdefault(row, str(cell.get("value") or ""))
        for row, text in first_column_text.items():
            if any(word in text for word in ("合计", "总计", "小计")):
                total_rows.append(row)
        total_rows = sorted(set(total_rows))
        data = [(row, cell) for row, cell in data if row not in total_rows]
        expected = sum(float(cell.get("value") or 0) for _, cell in data)

        if not data:
            first = min(parsed, key=lambda item: (item[1], item[0]))[2]
            return dict(summary="【测试回放·家庭开支】先建立表头与明细。",
                        hint="从 A1 开始写：日期、项目、金额。",
                        steps=[dict(text="建立表头并录入第一笔支出", target_kind="cell",
                                    target_evidence_id=first["evidence_id"],
                                    target_address=first["address"], done_when="填入表头")],
                        needs_clarification=False, question="", issues=[])

        total_cell = None
        for row in total_rows:
            total_cell = next((cell for column, r, cell in parsed
                               if column == amount_column and r == row), None)
            if total_cell:
                break
        if total_cell is None:
            return dict(summary="【测试回放·家庭开支】尚未观察到合计行，不能判断合计是否正确。",
                        hint="在明细下方新增合计行。",
                        steps=[], needs_clarification=False, question="", issues=[])
        last_data_row = max(row for row, _ in data)
        if int("".join(ch for ch in str(total_cell.get("address")) if ch.isdigit())) <= last_data_row:
            return dict(summary="【测试回放·家庭开支】尚未观察到可确认的合计金额格。",
                        hint="在明细下方新增合计行。",
                        steps=[], needs_clarification=False, question="", issues=[])

        done = "合计数值等于 %s" % (("%.2f" % expected).rstrip("0").rstrip("."))
        correct = False
        if total_cell.get("cell_type") == "number" and total_cell.get("value") is not None:
            correct = abs(float(total_cell["value"]) - expected) < 0.01
        steps = []
        issues = []
        if correct:
            summary = "【测试回放·家庭开支】合计数值与明细相符。"
            hint = "当前合计正确；无需继续修改。"
        else:
            summary = "【测试回放·家庭开支】在明细下方完成合计。"
            hint = "先确认明细完整，再把合计写成 SUM 或逐项相加。"
            steps = [dict(text="在当前合计单元格填入正确合计", target_kind="cell",
                          target_evidence_id=total_cell["evidence_id"],
                          target_address=total_cell["address"], done_when=done)]
            issues = [dict(target_evidence_id=total_cell["evidence_id"],
                           target_address=total_cell["address"],
                           issue_type="合计待核验",
                           reason="当前合计数值与明细之和不一致。",
                           impact="可能漏项或数值错误。",
                           uncertainty="需按明细核对。")]
        return dict(summary=summary, hint=hint, steps=steps,
                    needs_clarification=False, question="", issues=issues)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence-root", required=True)
    parser.add_argument("--model-config")
    parser.add_argument("--isolated-check", action="store_true")
    parser.add_argument("--acceptance-budget", type=int)
    parser.add_argument("--acceptance-file")
    parser.add_argument("--replay-analyze", action="store_true")
    parser.add_argument("--replay-scenario", default="sales")
    parser.add_argument("--replay-workbook")
    parser.add_argument("--replay-sheet")
    parser.add_argument("--locate-log")
    parser.add_argument("--simulate-maas", action="store_true")
    args = parser.parse_args()
    global _LOCATE_LOG
    _LOCATE_LOG = args.locate_log
    if args.isolated_check:
        _serve_isolated_check(args)
        return
    if args.replay_analyze or args.replay_workbook:
        if not args.replay_workbook or not args.replay_sheet:
            raise SystemExit("--replay-workbook/--replay-sheet required for replay")
        with _open_isolated_replay(args.replay_workbook, args.replay_sheet) as connector:
            serve(LocalTaskService(connector, evidence_root=args.evidence_root,
                                   model=ReplayAnalyzeModel(args.replay_scenario)), sys.stdin, sys.stdout)
        return
    try:
        model=load_backend_model(args.model_config)
    except ModelUnavailable:
        class InvalidConfiguration(DisconnectedModel):
            def status(self): return {"state":"CONFIG_ERROR","verified_call":False}
            def analyze(self,**request):
                raise ModelUnavailable("后端模型配置不可用，请在本机重新配置；本地读取可继续",
                                       request_sent=False, code="MODEL_NOT_CONFIGURED")
            def respond(self,**request):
                raise ModelUnavailable("后端模型配置不可用，不能回答任务问题；本地读取可继续",
                                       request_sent=False, code="MODEL_NOT_CONFIGURED")
            def understand(self,**request):
                raise ModelUnavailable("后端模型配置不可用，目标尚未理解；本地读取可继续",
                                       request_sent=False, code="MODEL_NOT_CONFIGURED")
        model=InvalidConfiguration()
    if getattr(args, "acceptance_budget", None) and getattr(args, "acceptance_file", None):
        from acceptance_budget import AcceptanceBudget, BudgetedModel
        model = BudgetedModel(model, AcceptanceBudget(args.acceptance_budget, args.acceptance_file))
    serve(
        LocalTaskService(
            LocalExcelConnector(),
            evidence_root=args.evidence_root,
            model=model,
            simulate_offline=bool(args.simulate_maas),
        ),
        sys.stdin,
        sys.stdout,
    )


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    main()
