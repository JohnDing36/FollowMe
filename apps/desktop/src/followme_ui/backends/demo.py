"""Single-threaded synthetic authority behind the exact UI presentation port."""
from __future__ import annotations

from time import monotonic
from typing import Callable

from pydantic import ValidationError

from ..application.dto import (
    AlertPresentationView, GuidanceSessionView, IssueRef, IssueEvidenceRef,
    ActiveTaskView, AlertView, CommandProgressView, CommandReceipt, DeliveryView,
    FactView, GuidanceView, INTENTS, IntentAvailability, ObservationSummary,
    PermissionView, PortError, StepView, TaskCatalog, TaskView, UiError, UiEvent,
    UiSnapshot, VerificationView, new_id, parse_command, utc_now,
)
from ..application.port import SerialDelivery
from .demo_scenarios import DemoTask, SCENES, STEP_TEXT, answer_for

NOTICE = "DEMO · 全部为合成数据，未连接真实 Excel、感知或正式业务"
PERMISSIONS = ("SCREEN", "EXCEL_INTERFACE", "CLOUD_TRANSFER", "PROJECT_MEMORY")


class DemoBackend(SerialDelivery):
    def __init__(self, *, clock: Callable[[], float] = monotonic):
        super().__init__()
        self._clock = clock
        self._instance = new_id()
        self._stream = new_id()
        self._revision = 0
        self._sequence = 0
        self._context_revision = 0
        self._running = False
        self._connected = True
        self._frozen = False
        self._stop_delay, self._stop_stall = False, False
        self._stall_revoke = False
        self._last_refresh = clock()
        self._tasks, self._active = self._initial_tasks()
        self._commands: dict[str, tuple[str, CommandReceipt]] = {}
        self._progress: dict[str, CommandProgressView] = {}
        self._jobs: list[tuple[float, Callable[[], None]]] = []
        self._snapshot: UiSnapshot | None = None

    @staticmethod
    def _initial_tasks():
        first, second = new_id(), new_id()
        return {
            first: DemoTask(first, "核对销售合计", "销售明细", (120, 80, 100)),
            second: DemoTask(second, "检查成本合计", "成本明细", (90, 60, 50), fixture="SUM_CORRECT"),
        }, first

    def _reset_demo(self):
        if not self._running:
            raise ValueError("DEMO delivery is closed")
        self._instance, self._stream = new_id(), new_id()
        self._revision = self._sequence = self._context_revision = 0
        self._connected, self._frozen = True, False
        self._stop_delay = self._stop_stall = self._stall_revoke = False
        self._last_refresh = self._clock()
        self._tasks, self._active = self._initial_tasks()
        self._jobs.clear()
        self._commands.clear()
        self._progress.clear()
        self._publish(kind="SNAPSHOT_INVALIDATED", reason_code="RESET_DEMO")

    def open(self):
        def operation():
            self._running = True
            self._publish()
        return self._schedule(operation)

    def get_snapshot(self):
        def operation():
            if not self._running or self._snapshot is None:
                raise PortError(UiError(code="NOT_CONNECTED", safe_display_key="not_connected", retry_hint="AFTER_STATE_REFRESH"))
            return UiSnapshot.model_validate(self._snapshot)
        return self._schedule(operation)

    def close(self):
        def operation():
            self._running = False
            self._jobs.clear()
            self._close_delivery()
        return self._schedule(operation)

    def query_command(self, command_id):
        def operation():
            if not self._running or not self._connected or self._frozen:
                return CommandProgressView(client_command_id=command_id, operation_id=None, status="UNKNOWN", reason_code="COMMAND_OUTCOME_UNKNOWN")
            return self._progress.get(command_id, CommandProgressView(
                client_command_id=command_id, operation_id=None, status="UNKNOWN", reason_code="RESOURCE_NOT_AVAILABLE"))
        return self._schedule(operation)

    def submit(self, command):
        return self._schedule(lambda: self._submit(command))

    def _reject(self, command_id, reason, disposition="REJECTED"):
        return CommandReceipt(client_command_id=command_id, disposition=disposition, reason_code=reason, mode="DEMO")

    def _submit(self, raw):
        try:
            command = parse_command(raw)
        except (ValidationError, ValueError, TypeError):
            candidate = raw.get("client_command_id") if type(raw) is dict else None
            cid = candidate if type(candidate) is str and 0 < len(candidate) <= 160 and candidate.strip() else "invalid-command"
            return self._reject(cid, "INVALID_COMMAND")
        cid, kind = command.client_command_id, command.kind
        if not self._running or not self._connected:
            return self._reject(cid, "NOT_CONNECTED")
        if self._frozen and kind != "REQUEST_STOP_GUIDANCE":
            return self._reject(cid, "STALE_VIEW")
        body = command.model_dump_json()
        if cid in self._commands:
            previous_body, receipt = self._commands[cid]
            return receipt if body == previous_body else self._reject(cid, "IDEMPOTENCY_CONFLICT")
        ref = command.expected_view_ref
        if ref is not None and (
            ref.backend_instance_id != self._instance or ref.stream_id != self._stream
            or not (0 if kind == "REQUEST_STOP_GUIDANCE" else self._context_revision) <= ref.revision <= self._revision
        ):
            return self._reject(cid, "STALE_VIEW")
        task = self._tasks.get(command.task_id)
        if kind != "CREATE_TASK_INTENT" and task is None:
            return self._reject(cid, "RESOURCE_NOT_AVAILABLE")
        if task and kind not in ("ACTIVATE_TASK_INTENT", "RESUME_TASK_INTENT", "REQUEST_PERMISSION_FLOW", "REQUEST_STOP_GUIDANCE"):
            if task.task_id != self._active:
                return self._reject(cid, "NOT_ACTIVE_TASK")
            if task.status != "in_progress":
                return self._reject(cid, "RESUME_REQUIRED")
            if not task.permissions["EXCEL_INTERFACE"]:
                return self._reject(cid, "AUTHORIZATION_EXPIRED")
        if kind == "CREATE_TASK_INTENT" and len(self._tasks) >= 8:
            return self._reject(cid, "DEMO_TASK_LIMIT")
        if kind == "ACTIVATE_TASK_INTENT" and task.status != "in_progress":
            return self._reject(cid, "RESUME_REQUIRED")
        if kind == "REQUEST_TASK_END" and command.payload.requested_outcome == "FINISHED" and task.verification_status != "PASSED":
            return self._reject(cid, "VERIFICATION_REQUIRED")
        if kind == "REPORT_STEP_ACTION":
            if command.payload.guidance_id != self._guide_id(task) or command.payload.step_id != f"{task.task_id}:step:{task.current_step}":
                return self._reject(cid, "STATE_CONFLICT")
        if kind == "REQUEST_GUIDE_CURRENT" and command.payload.step_id not in (None, f"{task.task_id}:step:{task.current_step}"):
            return self._reject(cid, "RESOURCE_NOT_AVAILABLE")
        if kind == "REQUEST_VERIFICATION" and command.payload.guidance_id not in (None, self._guide_id(task)):
            return self._reject(cid, "RESOURCE_NOT_AVAILABLE")
        if kind == "REQUEST_PERMISSION_FLOW":
            if command.payload.resource_ref != task.task_id:
                return self._reject(cid, "RESOURCE_NOT_AVAILABLE")
            if command.payload.flow_kind == "REVOKE_ONE" and task.revoke.get(command.payload.permission_kind) == "DRAINING":
                return self._reject(cid, "STATE_CONFLICT")
        if kind == "REQUEST_STOP_GUIDANCE":
            if command.payload.guidance_session_id != task.session_id or command.payload.observed_session_revision > task.session_revision:
                return self._reject(cid, "GUIDANCE_SESSION_MISMATCH")
        if kind == "REPORT_STEP_ACTION" and task.session_state != "ACTIVE":
            return self._reject(cid, "GUIDANCE_SESSION_MISMATCH")
        if kind == "DISMISS_ALERT_INTENT":
            target = command.payload
            if (task.correct or target.issue_ref != self._issue(task) or target.evidence_revision != task.evidence_revision
                    or target.notice_id != task.notice_id or target.alert_id != f"{task.task_id}:missing-item"):
                return self._reject(cid, "ALERT_CHANGED")
        if kind == "REQUEST_GUIDE_CURRENT" and command.payload.origin_alert_ref is not None:
            target = command.payload.origin_alert_ref
            if (task.correct or target.issue_ref != self._issue(task) or target.evidence_revision != task.evidence_revision
                    or target.alert_id != f"{task.task_id}:missing-item"):
                return self._reject(cid, "ALERT_CHANGED")
        receipt = CommandReceipt(client_command_id=cid, operation_id=new_id(), disposition="RECEIVED", next_query_ref=cid, mode="DEMO")
        self._commands[cid] = (body, receipt)
        self._progress[cid] = CommandProgressView(client_command_id=cid, operation_id=receipt.operation_id, status="RECEIVED")

        if kind == "REQUEST_STOP_GUIDANCE":
            target_id = task.session_id
            if task.session_state != "STOPPED":
                task.session_state = "STOPPING"
                task.session_revision += 1
                self._progress[cid] = self._progress[cid].model_copy(update={"status": "WAITING"})
                def finish_stop():
                    if task.session_id != target_id:
                        self._finish_progress(cid, "REJECTED", "GUIDANCE_SESSION_MISMATCH")
                    else:
                        task.session_state, task.end_reason = "STOPPED", "USER_REQUEST"
                        task.session_revision += 1
                        self._finish_progress(cid, "APPLIED")
                    self._publish(kind="GUIDANCE_CHANGED", task_id=task.task_id, correlation_id=cid)
                if not self._stop_stall:
                    if self._stop_delay:
                        self._jobs.append((self._clock() + 1, finish_stop))
                    else:
                        finish_stop()
        elif kind == "DISMISS_ALERT_INTENT":
            task.dismissed_revision = task.evidence_revision
        elif kind == "CREATE_TASK_INTENT":
            tid = new_id()
            self._tasks[tid] = DemoTask(tid, command.payload.goal_text, "新任务练习", (120, 80, 100))
            self._active = tid
        elif kind == "ACTIVATE_TASK_INTENT":
            self._active = task.task_id
        elif kind == "RESUME_TASK_INTENT":
            self._active = task.task_id
            task.status, task.end_outcome = "in_progress", None
            task.task_version += 1
            task.session_id, task.session_state, task.handled_revision = None, "IDLE", None
            task.needs_reverification = True
            self._begin_verification(task, cid)
        elif kind in ("REQUEST_HINT_NEXT", "REQUEST_GUIDE_NEXT", "REQUEST_GUIDE_CURRENT", "REQUEST_DYNAMIC_GUIDANCE"):
            task.guidance_mode = {
                "REQUEST_HINT_NEXT": "HINT_NEXT", "REQUEST_GUIDE_NEXT": "GUIDE_NEXT",
                "REQUEST_GUIDE_CURRENT": "GUIDE_CURRENT", "REQUEST_DYNAMIC_GUIDANCE": "DYNAMIC_GOAL",
            }[kind]
            if kind != "REQUEST_HINT_NEXT":
                task.session_id, task.session_state = new_id(), "ACTIVE"
                task.session_revision, task.current_step, task.end_reason = 1, 0, None
                task.handled_revision = task.evidence_revision if not task.correct else None
            if kind == "REQUEST_DYNAMIC_GUIDANCE":
                task.small_goal = command.payload.small_goal_text
        elif kind == "ASK_QUESTION":
            answer_id = new_id()
            task.answers.append(GuidanceView(
                guidance_id=answer_id, task_id=task.task_id, mode="GUIDE_CURRENT",
                small_goal=command.payload.text,
                steps=(StepView(step_id=f"{answer_id}:answer", title="演示答复", detail=answer_for(command.payload.text),
                    user_action_hint="这段答复不会执行操作。", verification_hint="实际结果仍需重新核验。",
                    status_fact=self._fact("demo.guidance/0.1", answer_id, "ANSWERED", "DEMO 预设答复")),),
                current_step_id=None, progress_text="DEMO 预设答复 · 未连接真实 AI",
                status_fact=self._fact("demo.guidance/0.1", answer_id, "ANSWERED", "DEMO 预设答复"), evidence_refs=(),
            ))
            task.answers[:] = task.answers[-6:]
        elif kind == "REPORT_STEP_ACTION":
            task.session_revision += 1
            task.reported = True
            task.current_step = min(task.current_step + 1, 2)
        elif kind == "REQUEST_VERIFICATION":
            self._begin_verification(task, cid)
        elif kind == "REQUEST_TASK_END":
            if task.session_id:
                task.session_state, task.end_reason = "STOPPED", "TASK_ENDED"
                task.session_revision += 1
            task.end_outcome = command.payload.requested_outcome
            task.status = {"FINISHED": "completed", "INTERRUPTED": "interrupted", "UNFINISHED": "unfinished"}[task.end_outcome]
            task.verification_generation += 1
            if task.verification_status == "PENDING":
                task.verification_status = "INCONCLUSIVE"
                task.verification_summary = "任务已结束，本次核验未完成；不能沿用为成功。"
            if self._active == task.task_id:
                self._active = next((t.task_id for t in self._tasks.values() if t.task_id != task.task_id and t.status == "in_progress"), None)
        elif kind == "REQUEST_PERMISSION_FLOW" and command.payload.flow_kind == "REVOKE_ONE":
            self._begin_revoke(task, command.payload.permission_kind, cid)

        if self._progress[cid].status == "RECEIVED":
            self._progress[cid] = self._progress[cid].model_copy(update={"status": "APPLIED"})
        self._publish(kind="COMMAND_PROGRESS", task_id=command.task_id, correlation_id=cid)
        return receipt

    def _begin_verification(self, task, cid):
        task.verification_generation += 1
        generation = task.verification_generation
        task.verification_id = new_id()
        task.verification_status = "PENDING"
        task.verification_summary = "正在重新检查合成现场；用户报告不会替代这次核验。"
        self._progress[cid] = self._progress[cid].model_copy(update={"status": "WAITING"})

        def complete():
            if generation != task.verification_generation:
                self._finish_progress(cid, "REJECTED", "STATE_CONFLICT")
                return
            task.needs_reverification = False
            if not self._connected or self._frozen or not task.permissions["EXCEL_INTERFACE"]:
                task.verification_status = "INCONCLUSIVE"
                task.verification_summary = "当前状态不可用，尚不能确认结果；请恢复连接或查看接口权限。"
            else:
                task.verification_status = "PASSED" if task.correct else "FAILED"
                task.verification_summary = (
                    f"模拟核验通过：三项均已计入，合计为 {sum(task.amounts)}。你的写法被接受。任务是否结束仍需单独确认。"
                    if task.correct else
                    f"仍有一项未计入：当前合计 {task.total}，三项合计应为 {sum(task.amounts)}。请在演示控制台模拟修正后再核验。"
                )
            self._finish_progress(cid, "APPLIED")
            self._publish(kind="VERIFICATION_AVAILABLE", task_id=task.task_id, ref_id=task.verification_id, correlation_id=cid)
        self._jobs.append((self._clock() + 0.7, complete))

    def _begin_revoke(self, task, permission_kind, cid):
        task.permissions[permission_kind] = False
        task.permission_version += 1
        task.revoke[permission_kind] = "DRAINING"
        task.verification_generation += 1
        task.verification_status = "INCONCLUSIVE"
        task.verification_summary = "模拟权限版本已变化，旧核验不再沿用；撤权排空尚未完成。"
        self._progress[cid] = self._progress[cid].model_copy(update={"status": "WAITING"})
        version = task.permission_version

        def complete():
            if self._stall_revoke or version != task.permission_version:
                return
            task.revoke[permission_kind] = "COMPLETED"
            self._finish_progress(cid, "APPLIED")
            self._publish(task_id=task.task_id)
        self._jobs.append((self._clock() + 1.5, complete))

    def _finish_progress(self, cid, status, reason=None):
        self._progress[cid] = self._progress[cid].model_copy(update={"status": status, "reason_code": reason})

    def _fact(self, domain, ref, code=None, value=None, *, known=True):
        return FactView(knowledge="KNOWN" if known else "UNKNOWN", source_domain=domain,
                        source_ref=ref, raw_code=code, value=value if known else None,
                        as_of=utc_now(), reason_code=None if known else "STATE_NOT_CURRENT")

    def _guide_id(self, task):
        return f"{task.task_id}:guide:{task.session_id or 'hint'}"

    def _issue(self, task):
        return IssueRef(issue_id=f"{task.task_id}:missing-item", occurrence_id=task.occurrence_id)

    def _decision(self, task):
        if task.correct:
            return "RESOLVED"
        if task.session_state == "ACTIVE" and task.handled_revision == task.evidence_revision:
            return "IN_GUIDANCE"
        return "QUIET" if task.dismissed_revision == task.evidence_revision else "PRIMARY"

    def _guidance(self, task):
        visible = range(3) if task.guidance_mode == "DYNAMIC_GOAL" else (task.current_step,)
        steps = tuple(StepView(
            step_id=f"{task.task_id}:step:{index}", title=STEP_TEXT[index][0],
            detail=("先确认范围是否覆盖 B2:B4。" if task.guidance_mode == "HINT_NEXT" else STEP_TEXT[index][1]),
            user_action_hint=STEP_TEXT[index][2], verification_hint="核验前不会把你的自报当作成功。",
            status_fact=self._fact("demo.guidance/0.1", task.task_id,
                "REPORTED" if index < task.current_step else "CURRENT" if index == task.current_step else "UPCOMING",
                "已报告" if index < task.current_step else "当前建议" if index == task.current_step else "待进行"),
        ) for index in visible)
        return GuidanceView(session_id=task.session_id if task.guidance_mode != "HINT_NEXT" else None, guidance_id=self._guide_id(task), task_id=task.task_id, mode=task.guidance_mode,
            small_goal=task.small_goal, steps=steps, current_step_id=f"{task.task_id}:step:{task.current_step}",
            progress_text=f"建议步骤 {task.current_step + 1} / 3 · 以重新核验为准",
            status_fact=self._fact("demo.guidance/0.1", task.task_id, "ACTIVE", "DEMO 指导"),
            evidence_refs=(f"{task.task_id}:fixture",))

    def _build_snapshot(self):
        current = self._connected and not self._frozen and self._running
        tasks, permissions, context, alerts, guides, checks, sessions = [], [], [], [], [], [], []
        for task in self._tasks.values():
            progress = ("正在恢复目标与进度，重新核验中" if task.needs_reverification else
                        "模拟核验通过，可以选择结束任务" if task.verification_status == "PASSED" else
                        "发现合计漏项，等待你的操作" if not task.correct else "合成现场已修正，等待核验")
            tasks.append(TaskView(task_id=task.task_id, goal_text=task.goal,
                backend_product_status=self._fact("demo.product-task/0.1", task.task_id, task.status, task.status, known=current),
                backend_end_outcome=self._fact("demo.product-task/0.1", task.task_id, task.end_outcome, task.end_outcome, known=current),
                progress_text=progress if current else "状态未知；历史目标仅供查看",
                needs_reverification=self._fact("demo.product-task/0.1", task.task_id, "RECHECK", task.needs_reverification, known=current),
                scope_summary=f"FollowMe_DEMO.xlsx · {task.sheet} · B2:B5（合成）",
                source_task_revision_version=task.task_version, source_permission_version=task.permission_version, as_of=utc_now()))
            for permission in PERMISSIONS:
                granted = task.permissions[permission]
                revoke = task.revoke.get(permission)
                permissions.append(PermissionView(resource_ref=task.task_id, permission_kind=permission,
                    permission_fact=self._fact("demo.permission/0.1", task.task_id, "GRANTED" if granted else "DENIED", "GRANTED" if granted else "DENIED", known=current),
                    source_permission_version=task.permission_version,
                    revoke_progress=self._fact("demo.revoke/0.1", task.task_id, revoke, revoke, known=current and revoke is not None),
                    display_reason=("DEMO 撤权排空中；尚未完成" if revoke == "DRAINING" else
                        "DEMO 撤权完成" if revoke == "COMPLETED" else
                        "DEMO 模拟许可；未获得任何真实权限" if granted else "DEMO 未授权，该通道已暂停")))
            sessions.append(GuidanceSessionView(task_id=task.task_id, session_id=task.session_id,
                session_revision=task.session_revision if task.session_id else None,
                state_fact=self._fact("demo.guidance-session/0.2", task.task_id, task.session_state, task.session_state, known=current),
                end_reason_fact=self._fact("demo.guidance-session/0.2", task.task_id, task.end_reason, task.end_reason, known=current and task.end_reason is not None),
                handled_issues=(IssueEvidenceRef(issue_ref=self._issue(task), evidence_revision=task.handled_revision),) if current and task.handled_revision is not None else ()))
            can_show = current and task.permissions["EXCEL_INTERFACE"]
            if can_show:
                for address, value in ((("B2", str(task.amounts[0])), ("B3", str(task.amounts[1])), ("B4", str(task.amounts[2])), ("B5", f"{task.total}\n{task.formula}")) if task.task_id == self._active else ()):
                    context.append(ObservationSummary(observation_ref=f"{task.task_id}:{address}:fixture", payload_kind="demo_fixture",
                        target_label=f"{task.sheet}!{address}", display_value=value, completeness_code="DEMO_FIXTURE",
                        source_status="DEMO", trusted_excel_source=False, semantic_certainty="仅限合成场景",
                        freshness_text="模拟现场，无真实读取", source_time_window=utc_now()))
                if not task.correct:
                    alerts.append(AlertView(issue_ref=self._issue(task), evidence_revision=task.evidence_revision,
                        presentation=AlertPresentationView(decision_fact=self._fact("demo.alert-presentation/0.2", task.task_id, self._decision(task), self._decision(task)),
                            notice_id=task.notice_id, guidance_session_id=task.session_id if self._decision(task) == "IN_GUIDANCE" else None), alert_id=f"{task.task_id}:missing-item", task_id=task.task_id, severity=task.severity,
                        location_text=f"{task.sheet}!B5", location_knowledge="KNOWN", reason_text="合计范围只覆盖 B2:B3，漏掉了 B4。",
                        impact_text=f"当前合计少计 {task.amounts[2]}；显示 {task.total}，三项合计应为 {sum(task.amounts)}。",
                        suggested_action_text="请核对 B2:B4。SUM 或逐项相加都可以，完成后重新核验。",
                        evidence_refs=(f"{task.task_id}:fixture",), analysis_origin="DEMO_SCRIPT", analysis_as_of=utc_now(),
                        evidence_scope_text="仅限演示中的三项合计，不代表真实公式检测能力"))
                if task.session_state == "ACTIVE" or task.guidance_mode == "HINT_NEXT":
                    guides.append(self._guidance(task))
                guides.extend(task.answers)
            checks.append(VerificationView(verification_id=task.verification_id, task_id=task.task_id,
                status=task.verification_status if can_show else "INCONCLUSIVE",
                summary=task.verification_summary if can_show else "当前状态不可用，尚不能确认结果。",
                evidence_refs=(f"{task.task_id}:fixture",) if can_show and task.verification_status in ("PASSED", "FAILED") else (),
                coverage_text="DEMO：仅核对 B2:B4 是否被计入 B5；不代表完整工作簿或真实 Excel 核验",
                checked_at=utc_now() if can_show and task.verification_status in ("PASSED", "FAILED") else None,
                analysis_origin="DEMO_SCRIPT", task_outcome_ref=task.task_id if task.end_outcome else None))
        return UiSnapshot(mode="DEMO", backend_instance_id=self._instance, stream_id=self._stream,
            revision=self._revision, as_of=utc_now(), delivery=DeliveryView(
                state="DISCONNECTED" if not self._connected else "STALE" if self._frozen else "READY", last_received_at=utc_now()),
            task_catalog=TaskCatalog(coverage="COMPLETE", tasks=tuple(tasks)),
            active_task=ActiveTaskView(knowledge="KNOWN" if current else "UNKNOWN", active_task_id=self._active if current else None),
            guidance_sessions=tuple(sessions), permissions=tuple(permissions), context=tuple(context), alerts=tuple(alerts), guidance=tuple(guides), verifications=tuple(checks),
            available_intents=tuple(IntentAvailability(kind=kind, available=current, reason_code=None if current else "STATE_NOT_CURRENT") for kind in INTENTS),
            pending_commands=tuple(self._progress.values())[-32:], demo_notice=NOTICE)

    def _publish(self, kind="SNAPSHOT_AVAILABLE", *, business=True, task_id=None, ref_id=None, correlation_id=None, reason_code=None):
        self._revision += 1
        if business:
            self._context_revision = self._revision
        self._snapshot = self._build_snapshot()
        self._sequence += 1
        self._deliver(UiEvent(mode="DEMO", backend_instance_id=self._instance, stream_id=self._stream,
            sequence=self._sequence, event_id=new_id(), emitted_at=utc_now(), kind=kind,
            task_id=task_id, ref_id=ref_id, snapshot_revision=self._revision, correlation_id=correlation_id, reason_code=reason_code))

    def _pulse(self):
        if not self._running:
            return
        now = self._clock()
        due = [job for job in self._jobs if job[0] <= now]
        self._jobs[:] = [job for job in self._jobs if job[0] > now]
        for _, callback in due:
            callback()
        if now - self._last_refresh >= 1:
            self._last_refresh = now
            if self._connected and not self._frozen:
                self._publish(business=False)
            elif self._frozen:
                self._sequence += 1
                self._deliver(UiEvent(mode="DEMO", backend_instance_id=self._instance, stream_id=self._stream,
                    sequence=self._sequence, event_id=new_id(), emitted_at=utc_now(), kind="DELIVERY_CHANGED",
                    snapshot_revision=self._revision, reason_code="HEARTBEAT"))

    def _apply_scene(self, scene, task_id):
        if scene not in SCENES:
            raise ValueError("Only fixed DEMO fixtures are supported")
        if scene == "RESET_DEMO":
            self._reset_demo()
            return
        task = self._tasks.get(task_id or self._active)
        if scene == "STOP_DELAYED":
            self._stop_delay = True
        elif scene == "STOP_STALL":
            self._stop_stall = True
        elif scene in ("NEW_EVIDENCE", "RISK_UPGRADE"):
            if task is None:
                raise ValueError("No task")
            previous_revision = task.evidence_revision
            if scene == "NEW_EVIDENCE":
                task.amounts = (task.amounts[0], task.amounts[1], task.amounts[2] + 10)
                task.evidence_revision += 1
            elif task.severity != "ERROR":
                task.severity = "ERROR"
                task.evidence_revision += 1
            if scene == "NEW_EVIDENCE" or task.evidence_revision != previous_revision:
                task.notice_id = new_id()
                task.verification_generation += 1
                task.verification_status = "NOT_REQUESTED"
                task.verification_summary = "模拟证据已变化，旧核验不再沿用，请重新核验。"
        elif scene == "DISCONNECT":
            self._connected = False
        elif scene == "RECONNECT":
            self._connected, self._frozen = True, False
        elif scene == "FREEZE":
            self._frozen = True
        elif scene == "RESTORE_FRESHNESS":
            self._frozen, self._connected = False, True
        elif scene == "REVOKE_STALL":
            self._stall_revoke = True
        elif task is None:
            raise ValueError("No synthetic task selected")
        elif scene in ("ORIGINAL", "SUM_CORRECT", "ALTERNATIVE_CORRECT"):
            if task.status != "in_progress":
                raise ValueError("Resume the synthetic task before editing its fixture")
            if task.correct and scene == "ORIGINAL":
                task.occurrence_id, task.notice_id = new_id(), new_id()
                task.evidence_revision, task.dismissed_revision, task.handled_revision = 1, None, None
            task.fixture = scene
            task.verification_generation += 1
            task.verification_status = "NOT_REQUESTED"
            task.verification_summary = "模拟现场已变化；旧核验不再沿用，请重新核验。"
        else:
            task.verification_generation += 1
            task.verification_status = "INCONCLUSIVE"
            task.permission_version += 1
            if scene == "SCREEN_DENIED":
                task.permissions["SCREEN"] = False
            elif scene == "EXCEL_DENIED":
                task.permissions["EXCEL_INTERFACE"] = False
            elif scene == "RESTORE_PERMISSIONS":
                task.permissions.update(SCREEN=True, EXCEL_INTERFACE=True)
                task.revoke.clear()
                self._stall_revoke = False
        self._publish(kind="SNAPSHOT_INVALIDATED", task_id=task_id, reason_code=scene)


class DemoControls:
    """Only composition/demo-controls receive this reference, never ordinary views."""

    def __init__(self, backend: DemoBackend):
        self.__backend = backend

    def apply(self, scene, task_id=None):
        return self.__backend._schedule(lambda: self.__backend._apply_scene(scene, task_id))

    def pulse(self):
        return self.__backend._schedule(self.__backend._pulse)
