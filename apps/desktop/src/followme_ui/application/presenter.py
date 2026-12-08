"""Read-only projections, local selection and delivery health; no business truth."""
from __future__ import annotations

from dataclasses import dataclass
from threading import RLock
from time import monotonic
from typing import Callable

from .delivery import DeliveryHealth
from .dto import CommandReceipt, UiEvent, UiSnapshot, ViewRef, make_command
from .port import UiApplicationPort

MESSAGES = {
    "NOT_CONNECTED": "连接已暂停，请先恢复连接。",
    "BACKEND_UNAVAILABLE": "正式后端尚未接入，当前无法执行此操作。",
    "STALE_VIEW": "现场状态已变化，请刷新后再操作。",
    "STATE_CONFLICT": "这一步的状态已变化，请查看最新指导。",
    "NOT_ACTIVE_TASK": "请先将此任务设为当前活动任务。",
    "RESUME_REQUIRED": "请先恢复这个历史任务，重新核验后再继续。",
    "AUTHORIZATION_EXPIRED": "接口通道未授权或已撤销，请查看权限状态。",
    "VERIFICATION_REQUIRED": "请先重新核验，通过后再结束任务。",
    "RESOURCE_NOT_AVAILABLE": "当前无法获取这项内容，请刷新状态。",
    "INVALID_COMMAND": "输入或请求格式不符合要求，请检查后重试。",
    "IDEMPOTENCY_CONFLICT": "同一请求编号不能提交不同内容。",
    "DEMO_TASK_LIMIT": "演示最多保留 8 个任务，请继续使用现有任务。",
    "DEMO_SCOPE_ONLY": "本次只支持一个 Excel 合计练习，请使用现有任务。",
    "EXCEL_READ_UNAVAILABLE": "实际读取尚不可用，请切回演示工作簿，再刷新状态。",
    "EXERCISE_COMMAND_LIMIT": "本轮操作已达演示上限，请在练习控制中重新开始。",
}


@dataclass(frozen=True)
class PresentationState:
    snapshot: UiSnapshot | None
    selected_task_id: str | None
    delivery_state: str
    sensitive_visible: bool
    notice: str
    notice_tone: str

    suppressed_sessions: frozenset[str] = frozenset()

    @property
    def selected_task(self):
        if not self.snapshot:
            return None
        return next((t for t in self.snapshot.task_catalog.tasks if t.task_id == self.selected_task_id), None)


class Presenter:
    def __init__(self, port: UiApplicationPort, *, clock: Callable[[], float] = monotonic):
        self._port = port
        self._lock = RLock()
        self._health = DeliveryHealth(clock=clock)
        self._clock = clock
        self._snapshot: UiSnapshot | None = None
        self._selected: str | None = None
        self._delivery = "CONNECTING"
        self._invalidated = True
        self._expected_stream: tuple[str, str] | None = None
        self._retired_streams: set[tuple[str, str]] = set()
        self._sequence = 0
        self._min_revision = 0
        self._refreshing = False
        self._refresh_again = False
        self._notice = "正在连接工作现场…"
        self._notice_tone = "muted"
        self._observers: list[Callable[[PresentationState], None]] = []
        self._suppressed_sessions = set()
        self._stop_requests = {}
        self.floating_visible = False
        self._pending: dict[str, float] = {}
        self._unknown: set[str] = set()
        self._creating: str | None = None
        self._detach = None
        self._closed = False

    def observe(self, callback):
        with self._lock:
            self._observers.append(callback)
        return lambda: self._remove_observer(callback)

    def _remove_observer(self, callback):
        with self._lock:
            if callback in self._observers:
                self._observers.remove(callback)

    def state(self) -> PresentationState:
        with self._lock:
            visible = self._delivery == "READY" and not self._invalidated and not self._health.projection_is_stale()
            return PresentationState(self._snapshot, self._selected, self._delivery, visible, self._notice, self._notice_tone, frozenset(self._suppressed_sessions))

    def _emit(self):
        state = self.state()
        with self._lock:
            callbacks = tuple(self._observers)
        for callback in callbacks:
            try:
                callback(state)
            except Exception:
                continue

    def start(self):
        self._detach = self._port.subscribe(self._on_event)
        self._port.open().add_done_callback(self._opened)

    def _opened(self, future):
        try:
            future.result()
        except Exception:
            self._delivery_failed()
            return
        self.refresh()

    def refresh(self):
        with self._lock:
            if self._closed:
                return
            if self._refreshing:
                self._refresh_again = True
                return
            self._refreshing = True
        self._port.get_snapshot().add_done_callback(self._snapshot_received)

    def _snapshot_received(self, future):
        try:
            snapshot = UiSnapshot.model_validate(future.result())
        except Exception:
            with self._lock:
                self._refreshing = False
                self._refresh_again = False
            self._delivery_failed()
            return
        with self._lock:
            self._refreshing = False
            if self._closed:
                return
            stream = (snapshot.backend_instance_id, snapshot.stream_id)
            if self._expected_stream and stream != self._expected_stream:
                accepted = False
            elif snapshot.revision < self._min_revision:
                accepted = False
            elif self._snapshot and stream == (self._snapshot.backend_instance_id, self._snapshot.stream_id) and snapshot.revision < self._snapshot.revision:
                accepted = False
            else:
                accepted = True
                previous = self._snapshot
                self._expected_stream = stream
                self._snapshot = snapshot
                if previous is None or previous.backend_instance_id != snapshot.backend_instance_id or snapshot.revision > previous.revision:
                    self._health.projection_received()
                self._delivery = snapshot.delivery.state
                self._invalidated = snapshot.delivery.state != "READY"
                ids = tuple(task.task_id for task in snapshot.task_catalog.tasks)
                if self._selected is None or (snapshot.task_catalog.coverage == "COMPLETE" and self._selected not in ids):
                    self._selected = snapshot.active_task.active_task_id or (ids[0] if ids else None)
                if self._creating and any(p.client_command_id == self._creating and p.status == "APPLIED" for p in snapshot.pending_commands):
                    self._selected = snapshot.active_task.active_task_id
                    self._creating = None
                if self._notice in ("正在连接工作现场…", "连接场景已更新，正在获取当前状态。"):
                    self._notice = "演示现场已就绪，你可以按自己的习惯操作。" if snapshot.mode == "DEMO" else "正式后端尚未接入。"
                    if snapshot.mode == "EXCEL_DEMO":
                        self._notice = "Excel 限定演示已启动；请在 Excel 亲手修正，按实际读取结果核验。"
            again = self._refresh_again
            self._refresh_again = False
        self._emit()
        if again:
            self.refresh()

    def _on_event(self, raw):
        try:
            event = UiEvent.model_validate(raw)
        except Exception:
            with self._lock:
                self._invalidated = True
                self._delivery = "UNAVAILABLE"
                self._notice, self._notice_tone = "接口数据无法识别，现场已暂停显示。", "warning"
            self._emit()
            return
        with self._lock:
            if self._closed:
                return
            stream = (event.backend_instance_id, event.stream_id)
            if stream in self._retired_streams:
                return
            if self._expected_stream != stream:
                if self._expected_stream is not None:
                    self._retired_streams.add(self._expected_stream)
                self._expected_stream = stream
                self._snapshot = None
                self._selected = None
                self._min_revision = 0
                self._sequence = 0
                self._pending.clear()
                self._stop_requests.clear()
                self._suppressed_sessions.clear()
                self._unknown.clear()
                self._creating = None
                self._notice, self._notice_tone = "连接场景已更新，正在获取当前状态。", "muted"
                self._invalidated = True
            if event.sequence <= self._sequence:
                return
            if self._sequence and event.sequence != self._sequence + 1:
                self._invalidated = True
            self._sequence = event.sequence
            if event.reason_code == "HEARTBEAT":
                self._health.heartbeat_received()
                return
            if event.snapshot_revision is not None:
                self._min_revision = max(self._min_revision, event.snapshot_revision)
            if event.kind == "SNAPSHOT_INVALIDATED":
                self._invalidated = True
        self._emit()
        self.refresh()

    def _delivery_failed(self):
        with self._lock:
            self._delivery, self._invalidated = "DISCONNECTED", True
            self._notice, self._notice_tone = "连接异常，当前状态未知。请刷新后再继续。", "warning"
        self._emit()

    def session_for(self, task_id):
        snapshot = self.state().snapshot
        return next((s for s in snapshot.guidance_sessions if s.task_id == task_id), None) if snapshot else None

    def stop_caption(self, task_id):
        session = self.session_for(task_id)
        if not session or not session.session_id:
            return ""
        if self.state().sensitive_visible and session.state_fact.value == "STOPPED":
            return "指导已结束 · 本地规则" if self.state().snapshot.mode == "EXCEL_DEMO" else "指导已结束 · DEMO"
        if session.session_id in self._suppressed_sessions:
            return "本窗口已暂停指导展示 · 后台停止待确认"
        caption = "本地规则指导中" if self.state().snapshot and self.state().snapshot.mode == "EXCEL_DEMO" else "DEMO 指导中"
        return "" if session.state_fact.value == "IDLE" else caption if self.state().sensitive_visible else "指导状态未知"

    def request_stop(self, task_id):
        session = self.session_for(task_id)
        if not session or not session.session_id or session.session_revision is None:
            return
        self._suppressed_sessions.add(session.session_id)
        self._emit()
        cid = self.send("REQUEST_STOP_GUIDANCE", task_id, {"guidance_session_id": session.session_id,
            "observed_session_revision": session.session_revision})
        if cid:
            self._stop_requests[cid] = (session.session_id, self._clock())

    def dismiss_alert(self, alert):
        return self.send("DISMISS_ALERT_INTENT", alert.task_id, {"alert_id": alert.alert_id,
            "issue_ref": alert.issue_ref.model_dump(), "evidence_revision": alert.evidence_revision,
            "notice_id": alert.presentation.notice_id, "feedback": "DISMISS_CURRENT"})

    def select_task(self, task_id: str):
        with self._lock:
            if self._snapshot and any(t.task_id == task_id for t in self._snapshot.task_catalog.tasks):
                self._selected = task_id
        self._emit()

    def send(self, kind: str, task_id: str | None = None, payload: dict | None = None):
        with self._lock:
            snapshot = self._snapshot
            stop_control = kind == "REQUEST_STOP_GUIDANCE" and snapshot is not None and self._delivery in ("READY", "STALE")
            if (not self.state().sensitive_visible and not stop_control) or snapshot is None:
                self._notice, self._notice_tone = "当前状态不可用，请先恢复连接或刷新。", "warning"
                command = None
            else:
                ref = ViewRef(backend_instance_id=snapshot.backend_instance_id, stream_id=snapshot.stream_id, revision=snapshot.revision)
                try:
                    command = make_command(kind, task_id, payload, ref)
                except (ValueError, TypeError):
                    command = None
                    self._notice, self._notice_tone = "请输入有效内容后再发送。", "warning"
                if command:
                    self._pending[command.client_command_id] = self._clock()
                    if kind == "CREATE_TASK_INTENT":
                        self._creating = command.client_command_id
                    self._notice, self._notice_tone = "请求已发送，正在更新…", "muted"
        self._emit()
        if command:
            self._port.submit(command).add_done_callback(lambda future: self._receipt_received(command.client_command_id, future))
            return command.client_command_id
        return None

    def _receipt_received(self, cid, future):
        try:
            receipt = CommandReceipt.model_validate(future.result())
        except Exception:
            with self._lock:
                self._notice, self._notice_tone = "未能确认请求结果。请刷新或查询原请求，不要重复提交。", "warning"
                self._unknown.add(cid)
                self._invalidated = True
                if self._snapshot:
                    self._min_revision = max(self._min_revision, self._snapshot.revision + 1)
            self._emit()
            self.refresh()
            return
        with self._lock:
            self._pending.pop(cid, None)
            if receipt.disposition == "RECEIVED":
                self._notice, self._notice_tone = "请求已收到，请查看更新后的指导与核验状态。", "muted"
            else:
                self._notice = MESSAGES.get(receipt.reason_code, "当前无法执行此请求，请查看最新状态。")
                self._notice_tone = "warning"
        self._emit()
        self.refresh()

    def check_health(self):
        changed = False
        with self._lock:
            if self._delivery == "READY" and self._health.projection_is_stale():
                self._delivery, self._invalidated = "STALE", True
                changed = True
            unknown = [cid for cid, sent in self._pending.items() if self._clock() - sent >= 3 and cid not in self._unknown]
            for cid in unknown:
                self._unknown.add(cid)
                self._invalidated = True
                if self._snapshot:
                    self._min_revision = max(self._min_revision, self._snapshot.revision + 1)
                self._notice, self._notice_tone = "请求结果尚未确认，正在查询原请求。", "warning"
                changed = True
        for cid in unknown:
            self._port.query_command(cid).add_done_callback(lambda _future: self.refresh())
        for cid, (sid, started) in tuple(self._stop_requests.items()):
            snapshot = self.state().snapshot
            confirmed = bool(self.state().sensitive_visible and snapshot and any(s.session_id == sid and s.state_fact.value == "STOPPED" for s in snapshot.guidance_sessions))
            if confirmed:
                self._stop_requests.pop(cid, None)
            elif self._clock() - started >= 3:
                self._stop_requests[cid] = (sid, self._clock())
                self._port.query_command(cid).add_done_callback(lambda _future: self.refresh())
        if changed:
            self._emit()

    def stop(self):
        with self._lock:
            self._closed = True
        if self._detach:
            self._detach()
        return self._port.close()
