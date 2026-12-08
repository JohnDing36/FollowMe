"""One real, bounded workbook exercise. Rules and session state are not production authority."""
from pathlib import Path
from threading import Lock
from time import monotonic

from pydantic import ValidationError

from ..application.dto import (
    ActiveTaskView, AlertPresentationView, AlertView, CommandProgressView, CommandReceipt,
    DeliveryView, FactView, GuidanceSessionView, GuidanceView, INTENTS, IntentAvailability,
    IssueEvidenceRef, IssueRef, ObservationSummary, PermissionView, StepView, TaskCatalog,
    TaskView, UiEvent, UiSnapshot, VerificationView, new_id, parse_command, utc_now,
)
from ..application.port import SerialDelivery
from .protocol import ReadFailure, evaluate

NOTICE = "Excel 限定演示 · 实际只读 B2:B5 · 本地规则指导，未接入真实 AI 或正式权限体系"
SUPPORTED = {
    "REQUEST_HINT_NEXT", "REQUEST_GUIDE_NEXT", "REQUEST_GUIDE_CURRENT", "REQUEST_DYNAMIC_GUIDANCE",
    "ASK_QUESTION", "REPORT_STEP_ACTION", "REQUEST_VERIFICATION", "REQUEST_TASK_END",
    "REQUEST_STOP_GUIDANCE", "DISMISS_ALERT_INTENT", "REQUEST_PERMISSION_FLOW",
}


class ExcelDemoBackend(SerialDelivery):
    def __init__(self, workbook, sheet, reader_factory, *, clock=monotonic):
        super().__init__()
        self.workbook, self.sheet = str(Path(workbook).resolve()), sheet
        self._factory, self._clock = reader_factory, clock
        self._poll_gate = Lock()
        self._poll_pending = False
        self._reader = None
        self._running = False
        self._reset_state()

    def _reset_state(self):
        self._instance, self._stream, self._task = new_id(), new_id(), new_id()
        self._revision = self._sequence = self._context_floor = self._evidence_revision = 0
        self._evidence = self._verified_fingerprint = self._fingerprint = None
        self._reading = True
        self._status, self._outcome = "in_progress", None
        self._check, self._summary, self._checked_at = "NOT_REQUESTED", "请先读取，再用实际现场重新核验。", None
        self._error = "正在连接指定的演示工作簿。"
        self._session, self._session_state, self._session_revision = None, "IDLE", 0
        self._handled = self._dismissed = None
        self._guide_mode, self._step = None, 0
        self._answer = None
        self._last_read = float("-inf")
        self._commands, self._progress = {}, {}
        self._cleanup = None

    def _fact(self, domain, value=None, *, known=True):
        return FactView(knowledge="KNOWN" if known else "UNKNOWN", source_domain=domain,
                        source_ref=self._task, value=value if known else None, as_of=utc_now())

    def open(self):
        def operation():
            if self._running:
                return
            self._running = True
            self._reader = self._factory()
            self._observe()
            self._publish()
        return self._schedule(operation)

    def _observe(self):
        if not self._reading or not self._running:
            return
        self._last_read = self._clock()
        try:
            evidence = self._reader.read()
            if evidence.fingerprint != self._fingerprint:
                self._fingerprint = evidence.fingerprint
                self._evidence_revision += 1
                self._verified_fingerprint = None
                self._answer = None
                self._check, self._summary, self._checked_at = "NOT_REQUESTED", "现场已变化，请重新核验。", None
                self._context_floor = self._revision + 1
            self._evidence, self._error = evidence, None
        except Exception as error:
            self._evidence = self._verified_fingerprint = None
            self._answer = None
            self._check, self._checked_at = "INCONCLUSIVE", None
            self._error = error.message if isinstance(error, ReadFailure) else "读取失败，当前结果未知；请刷新或重新开始练习。"
            self._summary = self._error
            self._context_floor = self._revision + 1
        self._revision += 1

    def get_snapshot(self):
        def operation():
            if not self._running:
                raise ReadFailure("READING_STOPPED", "演示服务已停止。")
            self._observe()
            return self._build_snapshot()
        return self._schedule(operation)

    def subscribe(self, callback, after_cursor=None):
        return super().subscribe(callback, after_cursor)

    def _publish(self):
        self._revision += 1
        self._sequence += 1
        self._deliver(UiEvent(mode="EXCEL_DEMO", backend_instance_id=self._instance, stream_id=self._stream,
                             sequence=self._sequence, event_id=new_id(), emitted_at=utc_now(),
                             kind="SNAPSHOT_AVAILABLE", snapshot_revision=self._revision))

    def pulse(self):
        # At most one queued scan, including when COM stalls. Never build an unbounded queue.
        with self._poll_gate:
            if self._poll_pending or not self._running or self._clock() - self._last_read < 1.5:
                return
            self._poll_pending = True
        def operation():
            try:
                if self._running:
                    self._observe()
                    self._publish()
            finally:
                with self._poll_gate:
                    self._poll_pending = False
        return self._schedule(operation)

    def _stop_reading(self, *, preserve_result=False):
        self._reading = False
        self._evidence = self._verified_fingerprint = None
        if preserve_result:
            self._summary = "任务已结束，以下为本轮历史核验结果：" + self._summary
        else:
            self._check, self._checked_at = "INCONCLUSIVE", None
            self._summary = "已停止新的读取。重新开始练习可再次连接指定演示文件。"
        try:
            if self._reader:
                self._reader.close()
            self._cleanup = "读取已停止；读取进程正常退出。"
            if self._reader and getattr(self._reader, "forced_stop", False):
                self._cleanup = "读取进程已被终止；正常 COM 释放未确认，Excel 文件未被关闭。"
        except Exception:
            self._cleanup = "读取已停止；正常释放未能确认，Excel 文件未被关闭。"

    def stop_reading(self):
        def operation():
            self._stop_reading()
            self._publish()
        return self._schedule(operation)

    def reset_exercise(self):
        def operation():
            self._stop_reading()
            self._reset_state()
            self._reader = self._factory()
            self._observe()
            self._publish()
        return self._schedule(operation)

    def close(self):
        def operation():
            self._running = False
            self._stop_reading()
            self._close_delivery()
        return self._schedule(operation)

    def _reject(self, cid, reason, disposition="REJECTED"):
        return CommandReceipt(client_command_id=cid, disposition=disposition, reason_code=reason, mode="EXCEL_DEMO")

    def submit(self, raw):
        return self._schedule(lambda: self._submit(raw))

    def _submit(self, raw):
        try:
            command = parse_command(raw)
        except (ValidationError, ValueError, TypeError):
            return self._reject("invalid-command", "INVALID_COMMAND")
        cid, kind = command.client_command_id, command.kind
        if not self._running:
            return self._reject(cid, "NOT_CONNECTED")
        body = command.model_dump_json()
        if cid in self._commands:
            previous, receipt = self._commands[cid]
            return receipt if body == previous else self._reject(cid, "IDEMPOTENCY_CONFLICT")
        if kind not in SUPPORTED:
            return self._reject(cid, "DEMO_SCOPE_ONLY", "UNSUPPORTED")
        if len(self._commands) >= 512 and kind not in ("REQUEST_STOP_GUIDANCE", "REQUEST_PERMISSION_FLOW"):
            return self._reject(cid, "EXERCISE_COMMAND_LIMIT")
        if command.task_id != self._task:
            return self._reject(cid, "RESOURCE_NOT_AVAILABLE")
        ref = command.expected_view_ref
        if ref is not None and (ref.backend_instance_id != self._instance or ref.stream_id != self._stream):
            return self._reject(cid, "STALE_VIEW")
        stop = kind == "REQUEST_STOP_GUIDANCE"
        revoke = kind == "REQUEST_PERMISSION_FLOW"
        if not stop and not revoke:
            if self._status != "in_progress":
                return self._reject(cid, "RESUME_REQUIRED")
            self._observe()
            if not self._reading or self._evidence is None:
                return self._reject(cid, "EXCEL_READ_UNAVAILABLE")
            if ref is not None and not self._context_floor <= ref.revision <= self._revision:
                self._publish()
                return self._reject(cid, "STALE_VIEW")
        if revoke:
            p = command.payload
            if p.resource_ref != self._task or p.permission_kind != "EXCEL_INTERFACE" or p.flow_kind != "REVOKE_ONE":
                return self._reject(cid, "DEMO_SCOPE_ONLY", "UNSUPPORTED")
        if stop and (command.payload.guidance_session_id != self._session or command.payload.observed_session_revision > self._session_revision):
            return self._reject(cid, "GUIDANCE_SESSION_MISMATCH")
        if kind == "REPORT_STEP_ACTION" and (self._session_state != "ACTIVE" or command.payload.guidance_id != self._guide_id()
                or command.payload.step_id != f"{self._task}:step:{self._step}"):
            return self._reject(cid, "GUIDANCE_SESSION_MISMATCH")
        if kind == "REQUEST_GUIDE_CURRENT" and command.payload.step_id not in (None, f"{self._task}:step:{self._step}"):
            return self._reject(cid, "STATE_CONFLICT")
        if kind == "REQUEST_VERIFICATION" and command.payload.guidance_id not in (None, self._guide_id()):
            return self._reject(cid, "GUIDANCE_SESSION_MISMATCH")
        if kind == "DISMISS_ALERT_INTENT":
            p = command.payload
            if p.issue_ref != self._issue() or p.evidence_revision != self._evidence_revision or p.alert_id != f"{self._task}:total" or p.notice_id != self._notice_id():
                return self._reject(cid, "ALERT_CHANGED")
        if kind == "REQUEST_GUIDE_CURRENT" and command.payload.origin_alert_ref is not None:
            p = command.payload.origin_alert_ref
            if p.issue_ref != self._issue() or p.evidence_revision != self._evidence_revision or p.alert_id != f"{self._task}:total":
                return self._reject(cid, "ALERT_CHANGED")
        if kind == "REQUEST_TASK_END" and command.payload.requested_outcome == "FINISHED":
            # _observe above invalidates a previous pass when any cell/formula changed.
            if self._check != "PASSED" or self._verified_fingerprint != self._evidence.fingerprint:
                self._publish()
                return self._reject(cid, "VERIFICATION_REQUIRED")
        if kind.startswith("REQUEST_GUIDE") or kind in ("REQUEST_HINT_NEXT", "REQUEST_DYNAMIC_GUIDANCE"):
            self._guide_mode = {"REQUEST_HINT_NEXT": "HINT_NEXT", "REQUEST_GUIDE_NEXT": "GUIDE_NEXT",
                                "REQUEST_GUIDE_CURRENT": "GUIDE_CURRENT", "REQUEST_DYNAMIC_GUIDANCE": "DYNAMIC_GOAL"}[kind]
            if kind != "REQUEST_HINT_NEXT":
                self._session, self._session_state, self._session_revision, self._step = new_id(), "ACTIVE", 1, 0
                self._handled = self._evidence_revision
        elif stop:
            self._session_state = "STOPPED"
            self._session_revision += 1
            self._guide_mode = None
        elif revoke:
            self._stop_reading()
        elif kind == "REPORT_STEP_ACTION":
            self._step = min(self._step + 1, 2)
            self._session_revision += 1
        elif kind == "REQUEST_VERIFICATION":
            self._check, self._summary = evaluate(self._evidence)
            self._checked_at = self._evidence.observed_at
            self._verified_fingerprint = self._evidence.fingerprint if self._check == "PASSED" else None
        elif kind == "REQUEST_TASK_END":
            self._outcome = command.payload.requested_outcome
            self._status = {"FINISHED": "completed", "UNFINISHED": "unfinished", "INTERRUPTED": "interrupted"}[self._outcome]
            self._session_state = "STOPPED" if self._session else "IDLE"
            self._guide_mode = None
            self._stop_reading(preserve_result=True)
        elif kind == "DISMISS_ALERT_INTENT":
            self._dismissed = self._evidence_revision
        elif kind == "ASK_QUESTION":
            _, detail = evaluate(self._evidence)
            self._answer = (command.payload.text, "本地规则答复：" + detail + " 支持 =SUM(B2:B4) 或 =B2+B3+B4；不会代你修改 Excel，也未连接大模型。")
        receipt = CommandReceipt(client_command_id=cid, operation_id=new_id(), disposition="RECEIVED", mode="EXCEL_DEMO")
        self._commands[cid] = body, receipt
        self._progress[cid] = CommandProgressView(client_command_id=cid, operation_id=receipt.operation_id, status="APPLIED")
        self._publish()
        return receipt

    def query_command(self, cid):
        return self._schedule(lambda: self._progress.get(cid, CommandProgressView(client_command_id=cid, operation_id=None, status="UNKNOWN")))

    def _issue(self):
        return IssueRef(issue_id=f"{self._task}:total", occurrence_id=self._task)

    def _notice_id(self):
        return f"{self._task}:evidence:{self._evidence_revision}"

    def _guide_id(self):
        return f"{self._task}:guide:{self._session or 'hint'}"

    def _build_snapshot(self):
        e = self._evidence
        current = bool(e and self._reading)
        verdict, explanation = evaluate(e) if current else ("INCONCLUSIVE", self._error or self._summary)
        context, alerts, guides = [], [], []
        ref = self._notice_id()
        progress = self._cleanup if not self._reading else self._error if self._error else self._summary
        task = TaskView(task_id=self._task, goal_text="核对销售合计：三项均须计入",
            backend_product_status=self._fact("excel-demo.task", self._status),
            backend_end_outcome=self._fact("excel-demo.task", self._outcome, known=self._outcome is not None),
            progress_text=progress, needs_reverification=self._fact("excel-demo.task", self._check != "PASSED"),
            scope_summary=f"{Path(self.workbook).name} · {self.sheet} · B2:B5 · 只读", as_of=utc_now())
        permissions = tuple(PermissionView(resource_ref=self._task, permission_kind=kind,
            permission_fact=self._fact("excel-demo.local-session", "GRANTED" if kind == "EXCEL_INTERFACE" and current else "DENIED"),
            revoke_progress=self._fact("excel-demo.local-session", "COMPLETED", known=kind == "EXCEL_INTERFACE" and not self._reading),
            display_reason="仅本次指定文件只读会话；非正式授权。" if kind == "EXCEL_INTERFACE" else "未启用；不采集屏幕、不外发数据、不保存记忆。")
            for kind in ("SCREEN", "EXCEL_INTERFACE", "CLOUD_TRANSFER", "PROJECT_MEMORY"))
        decision = "RESOLVED" if verdict == "PASSED" else "IN_GUIDANCE" if self._session_state == "ACTIVE" and self._handled == self._evidence_revision else "QUIET" if self._dismissed == self._evidence_revision else "PRIMARY"
        session = GuidanceSessionView(task_id=self._task, session_id=self._session,
            session_revision=self._session_revision if self._session else None,
            state_fact=self._fact("excel-demo.guidance", self._session_state),
            end_reason_fact=self._fact("excel-demo.guidance", "USER_REQUEST", known=self._session_state == "STOPPED"),
            handled_issues=(IssueEvidenceRef(issue_ref=self._issue(), evidence_revision=self._handled),) if self._session_state == "ACTIVE" and self._handled is not None else ())
        if current:
            for index, value in enumerate(e.values, 2):
                context.append(ObservationSummary(observation_ref=f"{ref}:{index}", payload_kind="value2_scalar_v1",
                    target_label=f"{self.sheet}!B{index}", display_value=f"{value:g}" + (f"\n{e.formula}" if index == 5 else ""),
                    completeness_code="BOUNDED_EXERCISE", source_status="REAL_EXCEL_READ", trusted_excel_source=False,
                    semantic_certainty="实际读取；限定演示，非正式来源认证", freshness_text="两次一致观测，非原子快照",
                    source_time_window=e.observed_at))
            if verdict != "PASSED" and self._status == "in_progress":
                alerts.append(AlertView(issue_ref=self._issue(), evidence_revision=self._evidence_revision,
                    presentation=AlertPresentationView(decision_fact=self._fact("excel-demo.rules", decision), notice_id=ref,
                        guidance_session_id=self._session if decision == "IN_GUIDANCE" else None),
                    alert_id=f"{self._task}:total", task_id=self._task, severity="WARNING", location_text=f"{self.sheet}!B5",
                    location_knowledge="KNOWN", reason_text=explanation, impact_text=f"B2+B3+B4={e.expected:g}；B5={e.values[3]:g}。",
                    suggested_action_text="亲手修正 Excel 中 B5，再点击重新核验。", evidence_refs=(ref,), analysis_origin="LOCAL_RULE",
                    analysis_as_of=utc_now(), evidence_scope_text="仅核验本练习的两类公式和实际数值，非通用公式理解。"))
            if self._guide_mode and (self._guide_mode == "HINT_NEXT" or self._session_state == "ACTIVE"):
                texts = (("定位 B5", "在 Excel 中查看销售明细 B5 的实际公式。"),
                         ("核对三项", f"B2={e.values[0]:g}，B3={e.values[1]:g}，B4={e.values[2]:g}，三项合计 {e.expected:g}。"),
                         ("亲手修正并核验", "在 Excel 中输入 =SUM(B2:B4) 或 =B2+B3+B4，按 Enter，再重新核验。"))
                steps = tuple(StepView(step_id=f"{self._task}:step:{i}", title=title, detail=detail,
                    user_action_hint="由你亲手操作 Excel；FollowMe 只读。", verification_hint="自报不代替实际读取。",
                    status_fact=self._fact("excel-demo.rules", "CURRENT" if i == self._step else "UPCOMING"))
                    for i, (title, detail) in enumerate(texts))
                guides.append(GuidanceView(session_id=self._session if self._guide_mode != "HINT_NEXT" else None,
                    guidance_id=self._guide_id(), task_id=self._task, mode=self._guide_mode, small_goal="让合计覆盖三项数据",
                    steps=steps, current_step_id=f"{self._task}:step:{self._step}", progress_text="本地规则指导 · 以实际核验为准",
                    status_fact=self._fact("excel-demo.rules", "ACTIVE"), evidence_refs=(ref,)))
            if self._answer:
                question, answer = self._answer
                aid = f"{self._task}:answer"
                guides.append(GuidanceView(guidance_id=aid, task_id=self._task, mode="GUIDE_CURRENT", small_goal=question,
                    steps=(StepView(step_id=aid, title="本地规则答复", detail=answer, user_action_hint="不会代操作。",
                        verification_hint="仍需重新核验。", status_fact=self._fact("excel-demo.rules", "ANSWERED")),),
                    current_step_id=None, progress_text="未连接真实 AI", status_fact=self._fact("excel-demo.rules", "ANSWERED"), evidence_refs=(ref,)))
        check = VerificationView(verification_id=f"{self._task}:check:{self._evidence_revision}", task_id=self._task,
            status=self._check, summary=self._summary, evidence_refs=(ref,) if current else (),
            coverage_text="实际 Value2 与固定公式规则；两次一致读取不代表原子历史。", checked_at=self._checked_at, analysis_origin="LOCAL_RULE",
            task_outcome_ref=self._task if self._outcome else None)
        return UiSnapshot(mode="EXCEL_DEMO", backend_instance_id=self._instance, stream_id=self._stream,
            revision=self._revision, as_of=utc_now(), delivery=DeliveryView(state="READY", last_received_at=utc_now()),
            task_catalog=TaskCatalog(coverage="COMPLETE", tasks=(task,)), active_task=ActiveTaskView(knowledge="KNOWN", active_task_id=self._task),
            guidance_sessions=(session,), permissions=permissions, context=tuple(context), alerts=tuple(alerts), guidance=tuple(guides),
            verifications=(check,), available_intents=tuple(IntentAvailability(kind=k, available=k in SUPPORTED and (current or k == "REQUEST_STOP_GUIDANCE"),
                reason_code=None if k in SUPPORTED and current else "DEMO_SCOPE_ONLY") for k in INTENTS),
            pending_commands=tuple(self._progress.values())[-32:], demo_notice=NOTICE)
