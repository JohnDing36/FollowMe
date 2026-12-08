"""Same-owner, serial task/consent service using the real pinned TaskCoordinator.

Trust boundary: this owned desktop and its private local worker pipe. No SAA,
authenticated multiuser boundary, hostile-Python isolation or READY assertion.
"""
from datetime import datetime, timezone
import hashlib
import json
import re
import time
from pathlib import Path
from threading import get_ident
from uuid import uuid4

from followme.contracts import ScopeProposal, ScopeRevision, TaskSpec
from followme.task_coordinator import TaskCoordinator
from followme_shared.addresses import canonical_address, is_ordered_rectangle
from followme_shared.order_reconciliation import BINDING_KEYS, OPTION_KEYS, reconcile, selected_addresses

from .scope import Draft
from .model_port import DisconnectedModel, LocalRejection, ModelUnavailable
from .model_client import Advice, OpenAICompatibleModel, TaskAnswer, TaskUnderstanding
from .privacy_gateway import LocalPrivacyGateway
from .tiered_router import ProtectedModelProxy, SimulatedMaaSModel, TieredMaaSRouter
from .telemetry import TelemetryCollector
from .vision_perception import VisionPerceptionService
from .task_chains import TaskChainManager
from .habit_memory import HabitMemoryStore
from . import wps_adapter

OBSERVATION_PAGE_SIZE = 200
OBSERVATION_BLOCK_MIN_CELLS = 40
BACKGROUND_REFRESH_MIN_CELLS = 100
BACKGROUND_REFRESH_MAX_DELAY = 4.0
RANGE_SCOPE_KEYS = ("task_id", "task_revision", "permission_version")


def _col_to_num(text):
    n = 0
    for ch in text:
        if not ("A" <= ch <= "Z"):
            raise ValueError("列名无效")
        n = n * 26 + (ord(ch) - 64)
    if n < 1 or n > 16384:
        raise ValueError("列名越界")
    return n


def _num_to_col(n):
    out = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


def _range_span(text):
    t = (text or "").replace("$", "").replace(" ", "").upper()
    a, _, b = t.partition(":")
    if not b:
        b = a
    def split(cell):
        i = 0
        while i < len(cell) and cell[i].isalpha():
            i += 1
        if i == 0 or i == len(cell):
            raise ValueError("地址无效")
        return _col_to_num(cell[:i]), int(cell[i:])
    c1, r1 = split(a)
    c2, r2 = split(b)
    if r1 < 1 or r2 < 1 or max(r1, r2) > 1048576:
        raise ValueError("行号越界")
    return r1, c1, r2, c2


def _norm_workbook(value):
    from pathlib import Path as _P
    try:
        return str(_P(value).resolve()).casefold()
    except Exception:
        return str(value).casefold()


class LocalTaskService:
    def __init__(self, reader, *, evidence_root=None, model=None, allow_text_only_advice=True,
                 simulate_offline=False, vision_service=None):
        self.co = TaskCoordinator()
        self._workbook_scope = None
        self._understanding = None
        self._quota_limit = 20
        self._quota_used = 0
        self._quota_degraded = None
        self.reader = reader
        self._allow_text_only_advice = allow_text_only_advice
        self._analysis = None
        self._pending_recheck = None
        self._conversation = []
        self._owner = get_ident()
        self._state = "NO_TASK"
        self._draft = self._accepted = None
        self._task_id = None
        self._snapshots = ()
        self._collection = 0
        self._observation_meta = None
        self._observation_page = None
        self._resume_view = None
        self._understanding_signature = None
        self._locate_count = 0
        self._journal = None
        self._evidence_root = Path(evidence_root) if evidence_root else None
        self._error = None
        self._cleanup = "NOT_REQUESTED"
        self._history = None
        self._completion = None
        self._latest_save_at = None
        self.privacy_gateway = LocalPrivacyGateway()
        self.router = TieredMaaSRouter("auto")
        self.telemetry = TelemetryCollector(routing_mode=self.router.routing_mode)
        self.vision_perception = vision_service if vision_service is not None else VisionPerceptionService()
        self.chains = TaskChainManager()
        self.habits = HabitMemoryStore(self._evidence_root)
        self._routing_mode = "auto"
        raw_model = model if model is not None else DisconnectedModel()
        if isinstance(raw_model, ProtectedModelProxy):
            self._base_model = raw_model.inner
            self.privacy_gateway = raw_model.privacy_gateway
            self.router = raw_model.router
            self.telemetry = raw_model.telemetry
            self._routing_mode = self.router.routing_mode
            self.model = raw_model
        else:
            self._base_model = raw_model
            self.model = self._wrap_model(self._base_model)
        if simulate_offline:
            self.set_routing_mode("simulate_offline")

    def _wrap_model(self, base_model):
        if isinstance(base_model, DisconnectedModel) or getattr(base_model, "_skip_privacy_gateway", False) is True:
            return base_model
        if (
            isinstance(base_model, (OpenAICompatibleModel, SimulatedMaaSModel))
            or callable(getattr(base_model, "_send", None))
            or hasattr(base_model, "_model")
            or getattr(base_model, "_use_privacy_gateway", False) is True
        ):
            return ProtectedModelProxy(
                base_model,
                privacy_gateway=self.privacy_gateway,
                router=self.router,
                telemetry=self.telemetry,
            )
        return base_model

    def _analysis_source(self):
        st = self.model.status() or {}
        if st.get("state") == "SIMULATED_OFFLINE":
            return "OFFLINE_SIMULATION"
        return "MODEL_SERVICE" if st.get("verified_call") else "OFFLINE_TEST"

    def telemetry_snapshot(self):
        self._check_owner()
        return self.telemetry.snapshot()

    def set_routing_mode(self, mode):
        self._check_owner()
        if mode not in ("auto", "force_fast", "force_strong", "edge_only", "simulate_offline"):
            raise LocalRejection("不支持的路由模式", code="INVALID_REQUEST", request_sent=False)
        if mode == "simulate_offline":
            self._routing_mode = "simulate_offline"
            self.router.routing_mode = "auto"
            self.telemetry.set_routing_mode("simulate_offline")
            self.model = ProtectedModelProxy(
                SimulatedMaaSModel(),
                privacy_gateway=self.privacy_gateway,
                router=self.router,
                telemetry=self.telemetry,
                display_routing_mode="simulate_offline",
            )
        else:
            self._routing_mode = mode
            self.router.routing_mode = mode
            self.telemetry.set_routing_mode(mode)
            self.model = self._wrap_model(self._base_model)
        return {"mode": self._routing_mode, "model_status": self.model.status()}

    def vision_locate_l2(self, *, hwnd=0, goal="", confirmed=False, allow_cloud=False):
        self._check_owner()
        if confirmed is not True:
            raise LocalRejection(
                "单次视觉扫描定位需要您的明确授权确认",
                code="VISION_CONSENT_REQUIRED",
                request_sent=False,
            )
        res = self.vision_perception.locate_with_vision(
            hwnd=int(hwnd or 0),
            goal=str(goal or ""),
            confirmed=True,
            allow_cloud=bool(allow_cloud),
            model=self.model,
        )
        if res.source == "VISION_L2_OFFLINE" or not isinstance(self.model, ProtectedModelProxy):
            st = self.model.status() or {}
            model_name = (
                "offline-vision-fallback"
                if res.source == "VISION_L2_OFFLINE"
                else str(st.get("vision_model") or st.get("model") or "vision")
            )
            self.telemetry.record_cloud(
                op="vision_l2",
                tier="CLOUD_VISION_L2",
                model=model_name,
                latency_ms=res.l2_latency_ms,
                tokens_sent=0 if res.source == "VISION_L2_OFFLINE" else max(1, res.bytes_sent // 3),
                tokens_baseline=3600,
                mask_stats=None,
                zero_leak=True,
                status="offline_fallback" if res.source == "VISION_L2_OFFLINE" else "ok",
            )
        return res.to_dict()

    def chain_create(self, *, title="", template=None, steps=None):
        self._check_owner()
        return self.chains.create_chain(title=title, template=template, steps=steps)

    def chain_status(self):
        self._check_owner()
        return {"chain": self.chains.status()}

    def chain_advance(self):
        self._check_owner()
        return {"chain": self.chains.advance()}

    def chain_skip(self):
        self._check_owner()
        return {"chain": self.chains.skip()}

    def chain_reset(self):
        self._check_owner()
        return {"chain": self.chains.reset()}

    def habit_record(self, *, app_category, trigger_kind, prevention_tip=""):
        self._check_owner()
        return {"entry": self.habits.record(app_category, trigger_kind, prevention_tip)}

    def habit_recall(self, *, app_category=None, signals=()):
        self._check_owner()
        return {"habits": self.habits.recall(app_category=app_category, signals=signals or ())}

    def habit_dismiss(self, *, pattern_id):
        self._check_owner()
        return {"dismissed": self.habits.dismiss(pattern_id)}

    def habit_clear(self):
        self._check_owner()
        self.habits.clear()
        return {"cleared": True}

    def inspect_wps_writer(self, hwnd):
        self._check_owner()
        return wps_adapter.inspect_wps_writer(int(hwnd))

    def _check_owner(self):
        if get_ident() != self._owner:
            raise ValueError("任务权威与Excel须在同一读取线程")

    def state(self):
        self._check_owner()
        task = revision = permission = None
        if self._task_id is not None:
            task, revision, permission = self.co.current_state(self._task_id)
        return dict(state=self._state, task_id=str(self._task_id) if self._task_id else None,
                    task_revision=revision, permission_version=permission.version if permission else None,
                    excel_allowed=permission.excel_interface if permission else False,
                    cloud_allowed=permission.cloud_transfer if permission else False,
                    screen_active=False, draft=self._draft.view() if self._draft else None,
                    active=self._accepted.view() if self._accepted else None,
                    collection=self._collection, snapshot_count=len(self._snapshots),
                    locate_count=self._locate_count,
                    evidence_file=str(self._journal) if self._journal else None, error=self._error,
                    reader_cleanup=self._cleanup,
                    quota=self._quota_view(), understanding=self._understanding,
                    observation=self._observation_view(),
                    routing_mode=self._routing_mode,
                    model_status=self.model.status()["state"], source_qualification="controlled_unverified",
                    identity_boundary="trusted local desktop only; not authenticated SAA/READY")

    def begin_intent(self, *, goal, workbook, sheet, area=None, observe=True, cloud=False, persist=False):
        self._check_owner()
        if self._state in ("CLOSED", "FAULTED"):
            raise ValueError("当前服务已停止或故障，请重新启动")
        if self._cleanup == "UNCONFIRMED":
            raise ValueError("Excel连接释放未确认，请重新启动任务服务")
        if self._accepted is not None:
            if Path(self._accepted.workbook) != Path(workbook):
                raise ValueError("换到另一工作簿不能自动沿用授权；请先结束当前任务")
            if sheet.strip() != self._accepted.sheet:
                return self.switch_sheet(sheet)
            raise ValueError("当前任务已存在；补充要求请在对话中说明，不必重复创建")
        draft = Draft.create_intent(goal=goal, workbook=workbook, sheet=sheet, area=area,
                                    persist=persist)
        self._draft = draft
        self._conversation.clear()
        self._analysis = None
        self._pending_recheck = None
        self._snapshots = ()
        self._discard_understanding()
        self._state = "AWAITING_CONFIRMATION"
        if not observe:
            return self.state()
        self.confirm(draft.token)
        if cloud:
            self.set_cloud(True)
        return self.state()

    def switch_sheet(self, sheet):
        self._check_owner()
        if self._state not in ("ACTIVE", "PAUSED") or self._accepted is None:
            raise ValueError("当前没有可继续跟随的任务")
        sheet = sheet.strip() if type(sheet) is str else ""
        if not 1 <= len(sheet) <= 31:
            raise ValueError("工作表名称无效")
        if sheet == self._accepted.sheet:
            return self.state()
        _, _, permission = self.co.current_state(self._task_id)
        cloud = permission.cloud_transfer
        draft = Draft.create_intent(goal=self._accepted.goal, workbook=self._accepted.workbook,
                                    sheet=sheet,
                                    area=self._accepted.area if self._accepted.area_explicit else None,
                                    requirements=self._accepted.requirements,
                                    expected=self._accepted.expected, persist=self._accepted.persist)
        self._draft, self._state = draft, "AWAITING_CONFIRMATION"
        try:
            self.confirm(draft.token)
        except Exception:
            self._state = "FAULTED"
            raise
        if cloud:
            self.set_cloud(True)
        return self.state()

    def propose(self, **fields):
        self._check_owner()
        if self._state in ("CLOSED", "FAULTED"):
            raise ValueError("当前服务已停止或故障，请重新启动")
        if self._cleanup == "UNCONFIRMED":
            raise ValueError("Excel连接释放未确认，请重新启动任务服务")
        proposal = Draft.create(**fields)
        if self._accepted and (proposal.goal != self._accepted.goal or proposal.workbook != self._accepted.workbook
                               or proposal.sheet != self._accepted.sheet):
            raise ValueError("改变任务目标或工作对象须先结束当前任务并创建新任务")
        if self._accepted and proposal.instruction != self._accepted.instruction:
            raise ValueError("任务要求或预期改变须创建新任务，不能沿用旧确认")
        # Validate first; a pending replacement must invalidate old core tickets.
        if self._task_id is not None:
            _, _, permission = self.co.current_state(self._task_id)
            self.co.set_permissions(self._task_id, expected_version=permission.version)
        self._draft = proposal
        self._conversation.clear()
        self._analysis = None
        self._pending_recheck = None
        self._snapshots = ()
        self._discard_understanding()
        self._state = "AWAITING_CONFIRMATION"
        return self.state()

    def confirm(self, token):
        self._check_owner()
        if self._state != "AWAITING_CONFIRMATION" or not self._draft or token != self._draft.token:
            raise ValueError("确认草稿已变化，请查看当前范围后重新确认")
        draft = self._draft
        self._conversation.clear()
        if self._task_id is None:
            # A brand new task gets a fresh session quota; sw/cloud changes do not.
            self._quota_used = 0
            self._quota_degraded = None
        if draft.persist and self._evidence_root is None:
            raise ValueError("尚未配置本机证据目录，不能确认保存")
        if self._task_id is None:
            task = TaskSpec(instruction=draft.instruction)
            self.co.register_task(task)
            self._task_id = task.id
        else:
            task, _, permissions = self.co.current_state(self._task_id)
            if task.instruction != draft.instruction:
                raise ValueError("任务要求或预期改变须创建新任务，不能沿用旧确认")
            # Revoke the old envelope before installing the newly confirmed one.
            self.co.set_permissions(task.id, expected_version=permissions.version)
        previous = task.revision.id if task.revision else None
        try:
            proposal = ScopeProposal(task_id=task.id, cells=draft.cells, initial_read_cells=draft.cells)
            self.co.register_proposal(task.id, proposal)
            review = self.co.mark_proposal_reviewed(task.id, proposal.id, reviewed_by="local-user-confirmation")
            revision = ScopeRevision(task_id=task.id, proposal_id=proposal.id, previous_revision_id=previous,
                cells=draft.cells, result_location=draft.result, result_location_source="user_direct")
            self.co.register_revision(task.id, revision)
            confirmation = self.co.create_confirmation(task.id, revision.id, review_id=review.id,
                confirmed_by="local-user-confirmation", result_location_confirmed=True)
            self.co.activate_revision(task.id, revision.id, confirmation, expected_previous_revision_id=previous)
            _, _, permissions = self.co.current_state(task.id)
            identity = None
            try:
                identity = self.reader.workbook_identity()
            except AttributeError:
                identity = None
            if identity and identity.get("workbook_key") != _norm_workbook(draft.workbook):
                identity = None
            scope_kwargs = {}
            if identity and identity.get("instance") and identity.get("stamp"):
                scope_kwargs = dict(excel_workbook_key=identity["workbook_key"],
                                    excel_workbook_instance=identity["instance"],
                                    excel_workbook_stamp=identity["stamp"])
                self._workbook_scope = dict(identity)
            else:
                self._workbook_scope = None
            self.co.set_permissions(task.id, expected_version=permissions.version,
                                    excel_interface=True, excel_read_cells=draft.cells,
                                    **scope_kwargs)
        except Exception:
            self._state = "FAULTED"
            self._snapshots = ()
            raise
        self._accepted, self._draft = draft, None
        self._state, self._error = "ACTIVE", None
        self._confirmed_at = time.monotonic()
        self._completion = None
        self._latest_save_at = None
        self._cleanup = "NOT_REQUESTED"
        self._pending_recheck = None
        self._snapshots = ()
        self._journal = None
        if draft.persist:
            try:
                self._evidence_root.mkdir(parents=True, exist_ok=True)
                journal = self._evidence_root / f"{task.id}.jsonl"
                with journal.open("a", encoding="utf-8"):
                    pass
                self._journal = journal
            except Exception:
                _, _, permission = self.co.current_state(task.id)
                self.co.set_permissions(task.id, expected_version=permission.version)
                self._state, self._snapshots = "FAULTED", ()
                raise
        return self.state()

    def _recheck_refs(self, snapshots):
        refs = set()
        for snapshot in snapshots:
            cell = snapshot.cells[0].ref
            refs.add((cell.workbook, cell.sheet, cell.address))
        return refs

    def _build_pending_recheck(self, old_analysis, old_snapshots, new_snapshots, task, revision, permission, partial=False):
        if type(old_analysis) is not dict or old_analysis.get("diagnostics_status") != "PROVIDED":
            return None
        if old_analysis.get("task_id") != str(task.id):
            return None
        if old_analysis.get("task_revision") != revision or old_analysis.get("permission_version") != permission.version:
            return None
        issues = old_analysis.get("issues")
        if type(issues) is not list or not issues:
            return None
        old_refs, new_refs = self._recheck_refs(old_snapshots), self._recheck_refs(new_snapshots)
        if not old_refs or not new_refs:
            return None
        if old_refs != new_refs and (not partial or not new_refs <= old_refs):
            return None
        old_addresses = {item[2] for item in old_refs}
        items = []
        for issue in issues:
            address = issue.get("target_address")
            if type(address) is str and address in old_addresses:
                items.append(dict(address=address, issue_type=str(issue.get("issue_type") or "")[:40]))
        if not items:
            return None
        return dict(task_id=str(task.id), task_revision=revision, permission_version=permission.version,
                    refs=sorted(old_refs), addresses=sorted(old_addresses), issues=items)

    def _retain_pending_recheck(self, pending, new_snapshots, task, revision, permission, partial=False):
        if type(pending) is not dict:
            return None
        if (pending.get("task_id") != str(task.id)
                or pending.get("task_revision") != revision
                or pending.get("permission_version") != permission.version):
            return None
        prior_refs = set(pending.get("refs") or ())
        new_refs = self._recheck_refs(new_snapshots)
        if not prior_refs or not new_refs:
            return None
        if new_refs == prior_refs or (partial and new_refs <= prior_refs):
            return pending
        return None

    def _public_recheck_context(self, pending):
        if pending is None:
            return None
        return dict(issues=[dict(address=item["address"], issue_type=item["issue_type"])
                            for item in pending["issues"]])

    def _compare_recheck(self, pending, result, new_snapshots):
        if pending is None:
            return []
        if (pending.get("task_id") != result.get("task_id")
                or pending.get("task_revision") != result.get("task_revision")
                or pending.get("permission_version") != result.get("permission_version")):
            return []
        new_addresses = {item[2] for item in self._recheck_refs(new_snapshots)}
        status = result.get("diagnostics_status")
        new_issue_addresses = {issue.get("target_address") for issue in (result.get("issues") or [])
                               if type(issue) is dict}
        rows = []
        for old in pending["issues"]:
            address = old["address"]
            if address not in new_addresses:
                outcome, reason = "cannot_determine", "position_not_reread"
            elif status == "NOT_PROVIDED":
                outcome, reason = "cannot_determine", "diagnostics_not_provided"
            elif status == "EMPTY":
                outcome, reason = "not_reported", "no_issues_reported"
            elif status == "PROVIDED":
                if address in new_issue_addresses:
                    outcome, reason = "still_reported", "address_still_reported"
                else:
                    outcome, reason = "not_reported", "address_not_reported"
            else:
                outcome, reason = "cannot_determine", "result_unavailable"
            rows.append(dict(address=address, old_issue_type=old["issue_type"],
                             outcome=outcome, reason=reason))
        return rows

    def _sync_active_scope(self):
        active_key = None
        try:
            active_key = self.reader.active_workbook_key()
        except AttributeError:
            active_key = None
        if active_key is not None:
            from pathlib import Path as _P
            if active_key != str(_P(self._accepted.workbook).resolve()).casefold():
                self._snapshots, self._analysis = (), None
                self._pending_recheck = None
                self._discard_understanding()
                raise ValueError("已切换到其他工作簿；旧授权不沿用，请重新确认当前工作簿")
        scope = self._workbook_scope
        if scope:
            try:
                instance = self.reader.active_instance()
            except AttributeError:
                instance = None
            if instance is not None and instance != scope.get("instance"):
                self._snapshots, self._analysis = (), None
                self._pending_recheck = None
                self._discard_understanding()
                raise ValueError("工作簿实例已变化（另一实例或已重新打开）；旧授权失效，请重新确认")
            # A normal save changes size/mtime; that must NOT revoke following. File
            # replacement/reopen is detected by live COM object identity in read_cell
            # (a reopened workbook is a different object). Size/mtime stays as a weak
            # generation hint only, never as a "replaced" verdict.
        active_sheet = None
        try:
            active_sheet = self.reader.active_sheet()
        except AttributeError:
            active_sheet = None
        if active_sheet and active_sheet != self._accepted.sheet:
            # Same workbook, different sheet: follow within the same authorization.
            self.switch_sheet(active_sheet)

    def _observation_plan(self, cells):
        """Narrow a legacy cell grant to UsedRange without widening the grant."""
        try:
            used = self.reader.used_range()
        except AttributeError:
            return cells, None
        if not used or type(used) is not str:
            return cells, None
        try:
            r1, c1, r2, c2 = _range_span(used)
        except ValueError:
            return cells, ("无法解析当前使用区域 " + used + "，本次按已确认范围读取")
        row_lo, row_hi = min(r1, r2), max(r1, r2)
        col_lo, col_hi = min(c1, c2), max(c1, c2)
        spans = {}
        for ref in cells:
            m = re.match(r"^([A-Z]+)(\d+)$", ref.address.upper())
            if m:
                spans[ref] = (_col_to_num(m.group(1)), int(m.group(2)))
        inside = tuple(ref for ref, (col, row) in spans.items()
                       if row_lo <= row <= row_hi and col_lo <= col <= col_hi)
        if spans:
            cols = [c for c, _ in spans.values()]
            rows = [r for _, r in spans.values()]
            outside = not (col_lo >= min(cols) and col_hi <= max(cols)
                           and row_lo >= min(rows) and row_hi <= max(rows))
        else:
            outside = True
        if not inside:
            return cells, ("当前使用区域 " + used + " 完全在已确认观察范围之外；为遵守当前授权未读取。"
                           "工作簿级动态跟随需扩展授权模型（当前为逐格授权信封）。")
        if outside:
            return inside, ("当前使用区域 " + used + " 超出已确认观察范围；已按确认范围读取 "
                            + str(len(inside)) + " 格，范围外未读取。工作簿级动态跟随需扩展授权模型。")
        return inside, None


    def _workbook_page_plan(self, cells, binding, cursor, move, used, previous):
        from followme.contracts import CellRef

        try:
            bounds = _range_span(used) if isinstance(used, str) else None
        except ValueError:
            bounds = None
        matches = bool(previous and previous[0] == (*binding, used)
                       and previous[1]["cursor"] == cursor)
        if move and not matches:
            raise LocalRejection("工作表、使用区域或授权已变，请刷新后翻页。",
                                 code="OBSERVATION_STALE", request_sent=False)
        if bounds is None:
            return cells, "无法确认当前使用区域，本次仅读取已确认的单元格。", None, (cells,)
        r1, c1, r2, c2 = bounds
        row_lo, row_hi = sorted((r1, r2))
        col_lo, col_hi = sorted((c1, c2))
        width = col_hi - col_lo + 1
        total = (row_hi - row_lo + 1) * width
        page_size = OBSERVATION_PAGE_SIZE
        count = (total + page_size - 1) // page_size
        number = previous[1]["number"] + move if matches else 1
        if not 1 <= number <= count:
            raise LocalRejection("当前方向没有更多页。", code="INVALID_REQUEST", request_sent=False)
        start = (number - 1) * page_size
        positions = (divmod(index, width) for index in range(start, min(start + page_size, total)))
        planned = tuple(CellRef(workbook=self._accepted.workbook, sheet=self._accepted.sheet,
                                address=_num_to_col(col_lo + col) + str(row_lo + row))
                        for row, col in positions)
        if count == 1:
            return planned, None, None, (planned,)
        # A row-major page can start or end partway through a row.
        # Keep the exact planned cells, in order, in at most three rectangles.
        offset = start % width
        leading = min(width - offset, len(planned)) if offset else 0
        full_stop = len(planned) - (len(planned) - leading) % width
        sections = tuple(section for section in (planned[:leading], planned[leading:full_stop], planned[full_stop:])
                         if section)
        page = dict(cursor=cursor if matches and move == 0 else uuid4().hex,
                    number=number, count=count, used_range=used, total_cells=total)
        warning = (f"当前使用区域 {used} 共 {total} 格，每页最多 {page_size} 格。"
                   f"本次读取第 {number}/{count} 页的 {len(planned)} 格。")
        return planned, warning, ((*binding, used), page), sections

    def _resume_view_for(self, binding, used):
        if not self._workbook_scope or self._resume_view is None:
            return None
        previous_binding, view = self._resume_view
        if previous_binding[:2] != binding[:2] or previous_binding[3] != binding[3]:
            return None
        if not view.get("selected_range"):
            if previous_binding[4] != used:
                return None
            binding = (*binding, used)
        return binding, dict(view, cursor=uuid4().hex)

    def _selected_range_plan(self, area, binding, cursor=None):
        from followme.contracts import CellRef

        if (type(area) is not str or len(area) > 32
                or not re.fullmatch(r"\$?[A-Za-z]{1,3}\$?[1-9][0-9]{0,6}(?::\$?[A-Za-z]{1,3}\$?[1-9][0-9]{0,6})?", area)):
            raise LocalRejection("请输入当前工作表的 Excel 地址，例如 C4 或 C4:F12。",
                                 code="INVALID_REQUEST", request_sent=False)
        first_row, first_col, last_row, last_col = _range_span(area)
        row_lo, row_hi = sorted((first_row, last_row))
        col_lo, col_hi = sorted((first_col, last_col))
        count = (row_hi - row_lo + 1) * (col_hi - col_lo + 1)
        if count > OBSERVATION_PAGE_SIZE:
            raise LocalRejection(f"指定范围共 {count} 格，请缩小至 {OBSERVATION_PAGE_SIZE} 格以内。",
                                 code="INVALID_REQUEST", request_sent=False)
        planned = tuple(CellRef(workbook=self._accepted.workbook, sheet=self._accepted.sheet,
                                address=_num_to_col(col) + str(row))
                        for row in range(row_lo, row_hi + 1) for col in range(col_lo, col_hi + 1))
        if not self._workbook_scope and not set(planned) <= set(self._accepted.cells):
            raise LocalRejection("指定范围超出当前已确认的单元格授权。",
                                 code="OBSERVATION_STALE", request_sent=False)
        canonical = planned[0].address if count == 1 else f"{planned[0].address}:{planned[-1].address}"
        view = dict(cursor=cursor or uuid4().hex, selected_range=canonical, number=1, count=1)
        return planned, f"仅读取当前工作表指定范围 {canonical}，共 {count} 格。", (binding, view)

    def _defer_background_read(self, known_collection, page_cursor):
        meta = self._observation_meta
        page = self._observation_page
        can_defer = getattr(self.reader, "refresh_quiet_since", None)
        if (not callable(can_defer) or not self._workbook_scope or self._state != "ACTIVE"
                or not self._accepted or not meta or len(self._snapshots) < BACKGROUND_REFRESH_MIN_CELLS
                or known_collection != self._collection or known_collection != meta["collection"]
                or page_cursor != (page[1]["cursor"] if page else None)
                or not meta.get("used_range")
                or meta.get("calculation_stale")
                or time.monotonic() - meta["finished_at"] >= BACKGROUND_REFRESH_MAX_DELAY):
            return None
        task, version, permission = self.co.current_state(self._task_id)
        if (not permission.excel_interface or version != meta["task_revision"]
                or permission.version != meta["permission_version"] or self._accepted.sheet != meta["sheet"]):
            return None
        if can_defer(self._accepted.workbook, self._accepted.sheet, meta["used_range"], meta["started_at"]) is not True:
            return None
        if time.monotonic() - meta["finished_at"] >= BACKGROUND_REFRESH_MAX_DELAY:
            return None
        meta["refresh_deferred"] = True
        return dict(refresh_deferred=True, task_id=str(task.id), task_revision=version,
                    permission_version=permission.version, collection=known_collection)

    def _calculation_pending(self):
        probe = getattr(self.reader, "calculation_pending", None)
        pending = callable(probe) and probe() is True
        if pending and self._observation_meta is not None:
            self._observation_meta["calculation_stale"] = True
        return pending

    def _require_calculated(self, *, use_previous=False):
        if self._calculation_pending():
            raise LocalRejection("Excel 公式等待重算，请重算后再核验。",
                                 code="EXCEL_CALCULATION_PENDING", request_sent=False)
        if use_previous and (self._observation_meta or {}).get("calculation_stale"):
            raise LocalRejection("Excel 已重算，请重新读取后再使用观测。",
                                 code="OBSERVATION_STALE", request_sent=False)

    def _preview_observed_change(self, *, known_collection, task, version, permission, cells,
                                 old_snapshots, on_preview):
        meta = self._observation_meta
        peek = getattr(self.reader, "pending_cell_changes", None)
        if (not meta or not callable(peek) or not self._workbook_scope
                or known_collection != meta["collection"] or len(old_snapshots) < BACKGROUND_REFRESH_MIN_CELLS
                or meta["task_revision"] != version or meta["permission_version"] != permission.version
                or meta["sheet"] != self._accepted.sheet):
            return
        changes = peek(meta["finished_at"])
        if len(changes) != 1:
            return
        change = changes[0]
        if (change.get("sheet") != meta["sheet"]
                or change.get("workbook_key") != permission.excel_workbook_key
                or change.get("instance") != permission.excel_workbook_instance):
            return
        original_address = change.get("address")
        if type(original_address) is not str or len(original_address) > 32:
            return
        address = original_address.replace("$", "").upper()
        identity = dict(task_id=str(task.id), task_revision=version, permission_version=permission.version,
                        collection=known_collection)
        old_refs = {snapshot.cells[0].ref for snapshot in old_snapshots}
        first, separator, last = address.partition(":")
        if separator and first != last:
            if not canonical_address(first) or not canonical_address(last):
                return
            r1, c1, r2, c2 = _range_span(address)
            row_lo, row_hi = sorted((r1, r2))
            col_lo, col_hi = sorted((c1, c2))
            affected = 0
            for ref in cells:
                if ref in old_refs:
                    row, col, _, _ = _range_span(ref.address)
                    affected += row_lo <= row <= row_hi and col_lo <= col <= col_hi
            if affected:
                on_preview(dict(identity, affected_cell_count=affected))
            return
        address = first
        ref = next((cell for cell in cells if cell.address == address), None)
        if ref not in old_refs:
            return
        snapshot = self.co.capture_monitoring_cell(task.id, ref, self.reader.read_cell)
        if snapshot.completeness != "complete":
            return
        cell = snapshot.cells[0]
        if cell.is_error:
            value = cell.error_text
        else:
            value = "空白" if cell.value is None else str(cell.value)
        text = value[:120] + ("…" if len(value) > 120 else "")
        on_preview(dict(identity, address=address, value=" ".join(text.splitlines())))

    def read(self, addresses=None, *, page_cursor=None, page_move=None, read_range=None, range_scope=None,
             known_collection=None, on_preview=None):
        self._check_owner()
        if page_cursor is not None or page_move is not None:
            if (addresses is not None or read_range is not None or range_scope is not None
                    or type(page_cursor) is not str or len(page_cursor) != 32
                    or type(page_move) is not int or page_move not in (-1, 0, 1)):
                raise ValueError("分页请求无效")
        if read_range is not None or range_scope is not None:
            if (addresses is not None or type(read_range) is not str or type(range_scope) is not dict
                    or set(range_scope) != set(RANGE_SCOPE_KEYS) or type(range_scope["task_id"]) is not str
                    or any(type(range_scope[key]) is not int for key in RANGE_SCOPE_KEYS[1:])):
                raise ValueError("指定范围请求无效")
        if known_collection is not None:
            if (type(known_collection) is not int or known_collection < 1
                    or addresses is not None or read_range is not None or page_move not in (None, 0)):
                raise ValueError("后台刷新请求无效")
            deferred = self._defer_background_read(known_collection, page_cursor)
            if deferred is not None:
                return deferred
        self._completion = None
        old_analysis, old_snapshots = self._analysis, self._snapshots
        prior_recheck = self._pending_recheck
        self._conversation.clear()
        self._snapshots = ()
        self._analysis = None
        self._pending_recheck = None
        if self._state != "ACTIVE" or self._accepted is None:
            raise ValueError("任务须在用户确认且未暂停、撤销时才能读取")
        previous_sheet = self._accepted.sheet
        self._sync_active_scope()
        used_range = None
        if self._workbook_scope:
            get_used_range = getattr(self.reader, "used_range", None)
            if callable(get_used_range):
                used_range = get_used_range()
        scope_warning = None
        cells = self._accepted.cells
        page = None
        sections = None
        task, version, permission = self.co.current_state(self._task_id)
        scope = (str(task.id), version, permission.version)
        binding = (*scope, self._accepted.sheet)
        previous = self._observation_page
        if addresses is None and read_range is None and page_cursor is None:
            restored = self._resume_view_for(binding, used_range)
            if restored is not None:
                # Resume reuses the location only after binding validation. An
                # old cursor never authorizes a read under the new permission.
                previous = restored
                page_cursor, page_move = restored[1]["cursor"], 0
        if read_range is not None:
            if tuple(range_scope[key] for key in RANGE_SCOPE_KEYS) != scope:
                raise LocalRejection("工作表、任务或授权已变，请核对当前工作表后重新指定范围。",
                                     code="OBSERVATION_STALE", request_sent=False)
            cells, scope_warning, page = self._selected_range_plan(read_range, binding)
        elif (page_move == 0 and previous and previous[0] == binding
              and previous[1]["cursor"] == page_cursor and previous[1].get("selected_range")):
            cells, scope_warning, page = self._selected_range_plan(
                previous[1]["selected_range"], binding, page_cursor)
        elif addresses is not None:
            from followme.contracts import CellRef
            if type(addresses) is not list or not addresses or len(addresses) > 200:
                raise ValueError("读取单元格列表无效")
            cells = tuple(CellRef(workbook=self._accepted.workbook, sheet=self._accepted.sheet, address=a) for a in addresses)
            if len(set(cells)) != len(cells) or not set(cells) <= set(self._accepted.cells):
                raise ValueError("读取超出确认范围或包含重复项")
        elif self._workbook_scope and not self._accepted.area_explicit:
            cells, scope_warning, page, sections = self._workbook_page_plan(
                cells, binding, page_cursor, page_move or 0, used_range, previous)
        elif self._workbook_scope and self._accepted.area_explicit:
            if page_move:
                raise LocalRejection("当前任务已锁定指定确认范围，不可翻页。", code="OBSERVATION_STALE", request_sent=False)
            # Honor the explicit range confirmed at task creation (never widen to outside UsedRange).
            cells = self._accepted.cells
            scope_warning = None
        else:
            if page_move:
                raise LocalRejection("当前授权范围不可翻页。", code="OBSERVATION_STALE", request_sent=False)
            cells, scope_warning = self._observation_plan(cells)
        self._observation_page = None
        partial = addresses is not None or page is not None
        started_at = time.monotonic()
        try:
            self._require_calculated()
            if (known_collection is not None and on_preview is not None
                    and page_cursor == (previous[1]["cursor"] if previous else None)):
                self._preview_observed_change(known_collection=known_collection, task=task, version=version,
                                              permission=permission, cells=cells, old_snapshots=old_snapshots,
                                              on_preview=on_preview)
            read_block = getattr(self.reader, "read_block", None)
            snapshots = []
            for section in sections or (cells,):
                if (len(section) >= OBSERVATION_BLOCK_MIN_CELLS and callable(read_block)
                        and is_ordered_rectangle(tuple(cell.address for cell in section))):
                    snapshots.extend(self.co.capture_monitoring_block(
                        task.id, section, read_block, self.reader.read_cell))
                else:
                    snapshots.extend(self.co.capture_monitoring_cell(task.id, cell, self.reader.read_cell)
                                     for cell in section)
            if any(snapshot.completeness != "complete" for snapshot in snapshots):
                raise ValueError("本次单元格证据不完整")
            self._require_calculated()
            _, current_version, current_permission = self.co.current_state(task.id)
            if current_version != version or current_permission != permission:
                raise ValueError("读取期间任务或权限发生变化，结果不可发布")
            l1_elapsed_ms = (time.monotonic() - started_at) * 1000.0
            self.telemetry.record_l1(
                l1_elapsed_ms,
                op="excel_com_read",
                model="local-l1-com",
                preserve_last_cloud=True,
            )
            next_collection = self._collection + 1
            change_source = None
            events = []
            drain_events = getattr(self.reader, "drain_events", None)
            if callable(drain_events):
                events = drain_events() or []
                # Excel does not tell user vs programmatic; never claim user edit.
                if any(e.get("kind") == "calculate" for e in events):
                    change_source = "calculate"
                elif any(e.get("kind") == "change" for e in events):
                    change_source = "observed_change"
            result = dict(collection=next_collection, task_id=str(task.id), task_revision=version,
                permission_version=permission.version, source_qualification="controlled_unverified",
                atomic=False, started_after_user_confirmation=True,
                snapshots=[s.model_dump(mode="json") for s in snapshots],
                sheet=self._accepted.sheet, scope_warning=scope_warning,
                change_source=change_source, events=events[:32],
                observed_at=datetime.now(timezone.utc).isoformat())
            if page:
                result["page"] = page[1].copy()
            if self._journal is not None:
                # Only explicitly accepted task-scope observations; no automatic upload.
                with self._journal.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(result, ensure_ascii=False, allow_nan=False)+"\n")
            self._snapshots = tuple(snapshots)
            self._observation_meta = dict(task_revision=version, permission_version=permission.version,
                                          collection=next_collection, sheet=self._accepted.sheet,
                                          started_at=started_at, finished_at=time.monotonic(), used_range=used_range)
            self._observation_scope_warning = scope_warning
            self._observation_page = page
            self._pending_recheck = self._build_pending_recheck(
                old_analysis, old_snapshots, self._snapshots, task, version, permission,
                partial=partial)
            if old_analysis is None and self._pending_recheck is None:
                self._pending_recheck = self._retain_pending_recheck(
                    prior_recheck, self._snapshots, task, version, permission,
                    partial=partial)
            result["recheck_context"] = self._public_recheck_context(self._pending_recheck)
            # Physical reads/Co receipts may exist even if journal writing fails.
            self._collection = next_collection
            self._resume_view = None
            self._locate_count = 0
            self._error = None
            if self._accepted.sheet != previous_sheet:
                result["followed_sheet_state"] = self.state()
            return result
        except Exception as error:
            self._snapshots = ()
            pending = getattr(error, "code", None) == "EXCEL_CALCULATION_PENDING"
            self._observation_page = page if pending else None
            if not pending:
                self._resume_view = None
            self._observation_meta = None
            self._observation_scope_warning = None

            self._understanding = None
            self._understanding_signature = None
            self._error = ("Excel 公式等待重算；当前结果待核验。" if pending else
                           "读取或证据保留失败，本次结果未发布；请确认目标并重新读取。")
            if pending and self._accepted.sheet != previous_sheet:
                return dict(calculation_pending=True, task_id=str(task.id), task_revision=version,
                            permission_version=permission.version, collection=self._collection,
                            sheet=self._accepted.sheet, followed_sheet_state=self.state())
            raise

    def pause(self):
        self._check_owner()
        if self._state != "ACTIVE":
            raise ValueError("只有进行中的任务可以暂停；撤销后必须重新确认")
        return self._disable("PAUSED")

    def set_cloud(self, allow):
        self._check_owner()
        if type(allow) is not bool or self._task_id is None or self._state in ("CLOSED","FAULTED"):
            raise ValueError("没有可更新的当前云传输许可")
        if allow and self._state != "ACTIVE":
            raise ValueError("只有进行中的已确认任务可以单独授权云分析")
        _, _, permission = self.co.current_state(self._task_id)
        self.co.set_permissions(self._task_id,expected_version=permission.version,
            excel_interface=permission.excel_interface,excel_read_cells=permission.excel_read_cells,
            cloud_transfer=allow,
            excel_workbook_key=permission.excel_workbook_key,
            excel_workbook_instance=permission.excel_workbook_instance,
            excel_workbook_stamp=permission.excel_workbook_stamp)
        self._snapshots, self._analysis = (), None
        self._pending_recheck = None
        self._conversation.clear()
        self._discard_understanding()
        return self.state()

    def _discard_understanding(self):
        """Drop results that no longer apply (revoke / sheet / task change)."""
        self._understanding = None
        self._understanding_signature = None
        self._completion = None
        self._observation_meta = None
        self._observation_page = None
        self._resume_view = None
        self._observation_scope_warning = None

    def _observation_view(self):
        meta = self._observation_meta or {}
        blank = None
        if self._snapshots:
            blank = all(getattr(cell, "cell_type", None) == "blank"
                        and not getattr(cell, "has_formula", False)
                        for snapshot in self._snapshots for cell in getattr(snapshot, "cells", ())[:1])
        return dict(ready=bool(self._snapshots) and bool(self._observation_meta), blank=blank,
                    collection=meta.get("collection"), task_revision=meta.get("task_revision"),
                    permission_version=meta.get("permission_version"), sheet=meta.get("sheet"))

    def _observation_facts(self):
        """Bounded, task-relevant facts from the current authorized observation.

        Returns ``(context, signature, blank)``. Never includes the whole sheet, and
        a candidate total formula is labelled as an observed fact - not the scope
        that ought to be totalled.
        """
        import re as _re
        cells = []
        for snapshot in self._snapshots:
            for cell in getattr(snapshot, "cells", ())[:1]:
                address = getattr(getattr(cell, "ref", None), "address", None)
                if type(address) is not str:
                    continue
                match = _re.match(r"^([A-Z]+)(\d+)$", address.upper())
                if not match:
                    continue
                cells.append(dict(address=address.upper(), row=int(match.group(2)),
                                  col=_col_to_num(match.group(1)),
                                  cell_type=cell.cell_type, value=cell.value,
                                  formula=cell.formula, has_formula=cell.has_formula,
                                  text=getattr(cell, "display_text", None)))
        if not cells:
            raise ValueError("尚无可用于目标理解的授权观测")

        def shown(item):
            if item["formula"]:
                return str(item["formula"])[:40]
            text = item.get("text")
            if type(text) is str and text.strip():
                return text.strip()[:40]
            return "" if item["value"] is None else str(item["value"])[:40]

        blank = all(item["cell_type"] == "blank" and not item["has_formula"] for item in cells)
        if blank:
            context = dict(state="blank", sheet=self._accepted.sheet,
                           note="已授权的当前工作表中没有非空单元格；这是明确的空白表状态。")
            signature = hashlib.sha256(json.dumps(
                dict(sheet=self._accepted.sheet, state="blank"), ensure_ascii=False).encode("utf-8")).hexdigest()
            return context, signature, True

        rows = sorted({item["row"] for item in cells})
        columns = sorted({item["col"] for item in cells})
        header = [shown(item) for item in sorted(
            (item for item in cells if item["row"] == rows[0]), key=lambda item: item["col"])][:8]

        def looks_total(item):
            formula = (item["formula"] or "").replace(" ", "").upper()
            text = str(item.get("text") or item.get("value") or "")
            return "SUM(" in formula or any(word in text for word in ("合计", "总计", "小计", "TOTAL"))

        totals_by_row = {}
        for item in cells:
            if item["has_formula"] or looks_total(item):
                totals_by_row.setdefault(item["row"], []).append(item)
        totals = []
        for row in sorted(totals_by_row)[:2]:
            row_cells = sorted(totals_by_row[row], key=lambda item: item["col"])
            formula_cell = next((item for item in row_cells if item["has_formula"]), row_cells[0])
            totals.append(dict(address=formula_cell["address"],
                               observed_formula=formula_cell["formula"],
                               row=[[item["address"], shown(item)] for item in row_cells][:6]))

        data_rows = []
        detail_rows_all = [row for row in rows[1:] if row not in totals_by_row]
        selected, seen = [], set()
        # Sampling priority: keep the header and candidate totals, then the detail
        # rows immediately above each candidate total, then the earliest rows.
        # This is bounded but not "first three only" - the tail under the total is
        # always represented when it exists.
        for total_row in sorted(totals_by_row):
            for candidate in (total_row - 1, total_row - 2):
                if candidate in detail_rows_all and candidate not in seen:
                    selected.append(candidate)
                    seen.add(candidate)
        for row in detail_rows_all:
            if len(selected) >= 4:
                break
            if row not in seen:
                selected.append(row)
                seen.add(row)
        selected = selected[:4]
        for row in selected:
            row_cells = sorted((item for item in cells if item["row"] == row), key=lambda item: item["col"])
            if row_cells:
                data_rows.append([[item["address"], shown(item)] for item in row_cells][:5])

        omitted = max(0, len(detail_rows_all) - len(data_rows))
        sampling = dict(policy="header+total+adjacent_detail",
                        detail_rows_total=len(detail_rows_all),
                        detail_rows_included=len(data_rows),
                        detail_rows_omitted=omitted,
                        truncated_by_size=False,
                        observation_incomplete=bool(self._observation_scope_warning),
                        complete=(omitted == 0 and not self._observation_scope_warning))
        note = "candidate_total.observed_formula 只是当前观察到的公式，不代表应当计入的正确范围。"
        if omitted:
            note += (f"采样不完整：共 {len(detail_rows_all)} 条明细，仅提供合计附近与靠前 {len(data_rows)} 条。")
        if self._observation_scope_warning:
            note += "观测本身不完整：" + str(self._observation_scope_warning)

        context = dict(state="existing", sheet=self._accepted.sheet, header=header,
                       columns=len(columns), rows=data_rows, candidate_total=totals,
                       sampling=sampling,
                       observation=dict(observed_rows=len(rows), observed_columns=len(columns)),
                       note=note)
        signature = hashlib.sha256(json.dumps(dict(
            sheet=self._accepted.sheet, state="existing", header=header,
            totals=[[item["address"], item["observed_formula"]] for item in totals],
            columns=len(columns)), ensure_ascii=False).encode("utf-8")).hexdigest()
        while len(json.dumps(context, ensure_ascii=False)) > 1800 and context["rows"]:
            context["rows"].pop()
            context["sampling"]["truncated_by_size"] = True
            context["sampling"]["complete"] = False
            context["sampling"]["detail_rows_included"] = len(context["rows"])
            context["sampling"]["detail_rows_omitted"] = len(detail_rows_all) - len(context["rows"])
        return context, signature, False

    def _quota_view(self):
        return dict(used=self._quota_used, limit=self._quota_limit,
                    remaining=max(0, self._quota_limit - self._quota_used),
                    degraded=self._quota_degraded)

    def _gate_send(self, permission, *, allow_degraded=False):
        # Cloud authorization is already enforced by the export gate before any
        # provider call (permission.require_cloud_transfer); do not duplicate it here.
        if self._quota_degraded and not allow_degraded:
            raise LocalRejection("模型调用已降级：" + str(self._quota_degraded)
                                 + "；请显式恢复后再发送", code="MODEL_DEGRADED", request_sent=False)
        if self._quota_used >= self._quota_limit:
            raise LocalRejection("会话模型额度已用尽；不会自动重试或改用备用模型",
                                 code="QUOTA_EXCEEDED", request_sent=False)

    def _count_send(self, request_sent):
        # Count only when the request may have left this machine (True or UNKNOWN).
        if request_sent is not False:
            self._quota_used += 1

    def understand(self):
        self._check_owner()
        if self._state != "ACTIVE" or self._accepted is None:
            raise LocalRejection("请先确认任务，再进行目标理解", code="NO_TASK", request_sent=False)
        task, version, permission = self.co.current_state(self._task_id)
        if not permission.cloud_transfer:
            raise LocalRejection("尚未单独授权云端分析；未发送目标理解",
                                 code="NO_CLOUD_CONSENT", request_sent=False)
        if not self._snapshots:
            raise LocalRejection("请先完成一次有效的授权观测，再进行目标理解；只有工作表名时不会发送请求",
                                 code="NO_OBSERVATION", request_sent=False)
        self._require_calculated(use_previous=True)
        meta = self._observation_meta or {}
        if (meta.get("task_revision") != version
                or meta.get("permission_version") != permission.version
                or meta.get("sheet") != self._accepted.sheet):
            raise LocalRejection("观测与当前任务/授权/工作表不一致；请重新读取后再理解",
                                 code="OBSERVATION_STALE", request_sent=False)
        try:
            context, signature, _blank = self._observation_facts()
        except ValueError:
            raise LocalRejection("尚无可用于目标理解的授权观测", code="NO_OBSERVATION",
                                 request_sent=False) from None
        if self._understanding is not None and self._understanding_signature == signature:
            return dict(self._understanding, quota=self._quota_view(), task_id=str(self._task_id),
                        task_revision=version, permission_version=permission.version,
                        cloud_allowed=True, observation_signature=signature, skipped="no_change")
        self._gate_send(permission)
        try:
            response = self.model.understand(goal=self._accepted.goal,
                                             workbook_context=json.dumps(context, ensure_ascii=False))
        except AttributeError:
            raise LocalRejection("当前模型端口不支持目标理解；不会用关键词模板冒充",
                                 code="UNDERSTAND_UNSUPPORTED", request_sent=False) from None
        except ModelUnavailable as failure:
            sent = getattr(failure, "request_sent", None)
            self._count_send(sent)
            if sent is not False:
                self._quota_degraded = "模型调用失败，已降级；不会自动重试，也不会切换备用模型"
            self._understanding = None
            self._understanding_signature = None
            raise
        except LocalRejection as rejection:
            self._count_send(getattr(rejection, "request_sent", False))
            self._understanding = None
            self._understanding_signature = None
            raise
        except ValueError:
            self._count_send(True)
            raise LocalRejection("模型调用未返回可用结果，是否发送无法确认",
                                 code="MODEL_RESPONSE_INVALID", request_sent="UNKNOWN") from None
        self._count_send(True)
        try:
            understanding = TaskUnderstanding.model_validate(response)
        except ValueError:
            raise LocalRejection("模型返回的目标理解结构无效，未发布",
                                 code="MODEL_RESPONSE_INVALID", request_sent=True) from None
        acceptance = []
        for item in understanding.acceptance:
            weak = item.verify_kind in ("cell_nonblank", "has_formula", "not_error")
            acceptance.append(dict(key=item.key, text=item.text, source=item.source,
                                   verify=dict(kind=item.verify_kind, address=item.verify_address),
                                   weak=weak))
        self._understanding = dict(understood=understanding.understood, summary=understanding.summary,
            constraints=list(understanding.constraints),
            small_goals=[goal.model_dump() for goal in understanding.small_goals],
            acceptance=acceptance, questions=list(understanding.questions),
            uncertainties=list(understanding.uncertainties))
        self._understanding_signature = signature
        return dict(self._understanding, quota=self._quota_view(),
                    task_id=str(self._task_id), task_revision=version,
                    permission_version=permission.version, cloud_allowed=True,
                    observation_signature=signature, skipped=None)

    def reset_quota(self):
        self._check_owner()
        self._quota_used = 0
        self._quota_degraded = None
        return self._quota_view()

    def foreground(self):
        self._check_owner()
        method = getattr(self.reader, "foreground", None)
        value = bool(method()) if callable(method) else False
        return {"foreground": value}

    def locate_target(self, target):
        self._check_owner()
        if self._state != "ACTIVE" or self._accepted is None:
            raise ValueError("需要先确认任务再进行目标定位")
        permission = self.co.current_state(self._task_id)[2]
        if not permission.excel_interface:
            raise ValueError("需要Excel读取许可")
        method = getattr(self.reader, "locate_target", None)
        if not callable(method):
            return dict(locatable=False, reason="unsupported_by_connector")
        return method(target)

    def _reconciliation_request(self, request, binding):
        if (type(request) is not dict or set(request) != {*OPTION_KEYS, "binding"}
                or any(type(request[key]) is not str or not 0 < len(request[key]) <= 80
                       for key in OPTION_KEYS)):
            raise LocalRejection("对账解释参数无效", code="INVALID_REQUEST", request_sent=False)
        requested = request["binding"]
        if (type(requested) is not dict or set(requested) != set(BINDING_KEYS)
                or any(type(requested[key]) is not type(binding[key]) or requested[key] != binding[key]
                       for key in BINDING_KEYS)):
            raise LocalRejection("对账观测已更新，请重新复算后再解释",
                                 code="OBSERVATION_STALE", request_sent=False)
        return {key: request[key] for key in OPTION_KEYS}

    def analyze(self, *, retry=False, reconciliation=None):
        self._check_owner()
        if type(retry) is not bool:
            raise LocalRejection("分析请求参数无效", code="INVALID_REQUEST", request_sent=False)
        self._analysis = None
        if self._state != "ACTIVE" or not self._snapshots:
            raise LocalRejection("请先读取当前已授权范围；没有观测时不会发送模型请求",
                                 code="NO_OBSERVATION", request_sent=False)
        self._require_calculated(use_previous=True)
        task,version,permission = self.co.current_state(self._task_id)
        self._gate_send(permission, allow_degraded=retry)
        collection_before = self._collection
        snapshot_ids_before = tuple(str(s.id) for s in self._snapshots)
        options = addresses = None
        if reconciliation is not None:
            binding = dict(task_id=str(task.id), task_revision=version,
                           permission_version=permission.version, collection=collection_before)
            options = self._reconciliation_request(reconciliation, binding)
            try:
                addresses = selected_addresses(**options)
            except ValueError as error:
                raise LocalRejection(str(error), code="INVALID_REQUEST", request_sent=False) from None
        # Use the real export gate before any provider operation, then minimize
        # the validated export. Do not send workbook paths or permission objects.
        observations={}
        sources={str(s.id):s for s in self._snapshots}
        for snapshot in self._snapshots:
            if addresses is not None and snapshot.cells[0].ref.address not in addresses:
                continue
            exported=json.loads(self.co.export_snapshot(snapshot,permission))
            cell=exported["cells"][0]
            address=cell["ref"]["address"]
            observations[address]=dict(evidence_id=exported["id"],address=address,
                cell_type=cell["cell_type"],value=cell["value"],formula=cell["formula"],is_error=cell["is_error"])
        context = {}
        reconciliation_summary = None
        if options is not None:
            try:
                calculation = reconcile(observations, **options)
            except ValueError as error:
                raise LocalRejection(str(error), code="INVALID_REQUEST", request_sent=False) from None
            if not calculation["baseline_verified"]:
                calculation["records_for_review"] = [item[:2] for item in calculation.pop("adjustments")]
            reconciliation_summary = {key: calculation[key] for key in (
                "old_cell", "old", "confirmed", "delta", "baseline_verified")}
            reconciliation_summary["held"] = tuple(calculation["held"])
            if calculation.get("review_notes"):
                reconciliation_summary["review_notes"] = tuple(calculation["review_notes"])
            for key in ("adjustments", "records_for_review"):
                if key in calculation:
                    reconciliation_summary[key] = tuple(calculation[key])
            context["reconciliation"] = dict(amount_unit="cents", month=options["month"],
                                             region=options["region"], **calculation)
        model_sources = {cell["evidence_id"]: sources[cell["evidence_id"]] for cell in observations.values()}
        authorized_json = tuple(json.dumps(cell, ensure_ascii=False, allow_nan=False) for cell in observations.values())
        instruction = task.instruction
        if self._observation_page:
            page = self._observation_page[1]
            segment = page.get("selected_range") or f"第 {page['number']}/{page['count']} 页"
            instruction += f"\n本次观测仅包含当前工作表的 {segment}。请以这部分证据为限。"
        try:
            response=self.model.analyze(task_instruction=instruction, authorized_snapshot_json=authorized_json,
                                        **context)
        except ModelUnavailable as failure:
            sent=getattr(failure,"request_sent",None)
            self._count_send(sent)
            if sent is not False:
                self._quota_degraded="模型调用失败，已降级；不会自动重试，也不会切换备用模型"
            raise
        except LocalRejection as rejection:
            self._count_send(getattr(rejection, "request_sent", False))
            raise
        except ValueError:
            # A bare ValueError near the model call does not prove whether the
            # request left the machine; keep it UNKNOWN, never True/False.
            self._count_send(True)
            raise LocalRejection("模型调用未返回可用结果，是否发送无法确认",
                                 code="MODEL_RESPONSE_INVALID", request_sent="UNKNOWN") from None
        self._count_send(True)
        try:
            advice=Advice.model_validate(
                response, context={"allow_text_only_advice": self._allow_text_only_advice})
        except ValueError:
            raise LocalRejection("模型返回的建议结构无效，未发布",
                                 code="MODEL_RESPONSE_INVALID", request_sent=True) from None
        resolved=[]
        for step in advice.steps:
            if getattr(step, "target_kind", "cell") != "cell":
                resolved.append((None, "UI"))
                continue
            source=model_sources.get(step.target_evidence_id)
            if source is None:
                raise LocalRejection("模型建议引用了不属于当前观测的单元格，未发布",
                                     code="EVIDENCE_MISMATCH", request_sent=True)
            derived=source.cells[0].ref.address
            if step.target_address is not None and step.target_address != derived:
                raise LocalRejection("模型建议的目标地址与当前观测证据不一致，未发布",
                                     code="EVIDENCE_MISMATCH", request_sent=True)
            resolved.append((derived,"MODEL" if step.target_address is not None else "DERIVED"))
        issue_resolved=[]
        if advice.issues is not None:
            seen_issues=set()
            for issue in advice.issues:
                source=model_sources.get(issue.target_evidence_id)
                if source is None:
                    raise LocalRejection("模型疑点引用了不属于当前观测的单元格，未发布",
                                         code="EVIDENCE_MISMATCH", request_sent=True)
                derived=source.cells[0].ref.address
                if issue.target_address is not None and issue.target_address != derived:
                    raise LocalRejection("模型疑点的目标地址与当前观测证据不一致，未发布",
                                         code="EVIDENCE_MISMATCH", request_sent=True)
                # Deduplicate within this analysis only; never merge across
                # invalid/older contexts (those cards are cleared on re-read).
                key=(derived, issue.issue_type.strip().casefold(), issue.reason.strip().casefold(),
                     issue.impact.strip().casefold(), issue.uncertainty.strip().casefold())
                if key in seen_issues:
                    continue
                seen_issues.add(key)
                issue_resolved.append((issue, derived, "MODEL" if issue.target_address is not None else "DERIVED"))
        if (self._collection != collection_before
                or tuple(str(s.id) for s in self._snapshots) != snapshot_ids_before):
            raise LocalRejection("模型请求期间当前观测已被替换，旧建议不可发布",
                                 code="OBSERVATION_CHANGED", request_sent=True)
        if self.co.current_state(task.id)[1:] != (version,permission) or self._state != "ACTIVE":
            raise LocalRejection("模型请求期间任务或权限变化，建议不可发布",
                                 code="PERMISSION_CHANGED", request_sent=True)
        result=advice.model_dump()
        for item,(address,origin) in zip(result["steps"],resolved):
            item["target_address"]=address
            item["target_address_source"]=origin
        if advice.issues is None:
            result["issues"]=None
            result["diagnostics_status"]="NOT_PROVIDED"
        elif not advice.issues:
            result["issues"]=[]
            result["diagnostics_status"]="EMPTY"
        else:
            issues=[]
            for issue,address,origin in issue_resolved:
                item=issue.model_dump()
                item["target_address"]=address
                item["target_address_source"]=origin
                issues.append(item)
            result["issues"]=issues
            result["diagnostics_status"]="PROVIDED"
        result["recheck"] = self._compare_recheck(self._pending_recheck, dict(result,
            task_id=str(task.id), task_revision=version, permission_version=permission.version), self._snapshots)
        if retry:
            self._quota_degraded = None
        result.update(task_id=str(task.id),collection=self._collection,task_revision=version,permission_version=permission.version,
            evidence_ids=list(sources),source_qualification="controlled_unverified",
            analysis_source=self._analysis_source(),
            model_status=self.model.status()["state"],task_completed=False,quota=self._quota_view())
        if reconciliation_summary is not None:
            result["reconciliation_summary"] = reconciliation_summary
        self._pending_recheck = None
        self._analysis=result
        return result

    def ask(self, message):
        """Explicit, evidence-grounded turn. History is ephemeral and scope-bound."""
        self._check_owner()
        self._analysis = None
        try:
            if type(message) is not str or not message.strip() or len(message) > 1200:
                raise LocalRejection("问题须为1至1200字", code="INVALID_REQUEST", request_sent=False)
            if self._state != "ACTIVE" or not self._snapshots:
                raise LocalRejection("请先读取当前已授权范围，再发送任务问题",
                                     code="NO_OBSERVATION", request_sent=False)
            self._require_calculated(use_previous=True)
            task, version, permission = self.co.current_state(self._task_id)
            self._gate_send(permission)
            collection_before = self._collection
            snapshot_ids_before = tuple(str(s.id) for s in self._snapshots)
            observations = []
            sources = {str(s.id): s for s in self._snapshots}
            for snapshot in self._snapshots:
                exported = json.loads(self.co.export_snapshot(snapshot, permission))
                cell = exported["cells"][0]
                observations.append(json.dumps(dict(evidence_id=exported["id"], address=cell["ref"]["address"],
                    cell_type=cell["cell_type"], value=cell["value"], formula=cell["formula"], is_error=cell["is_error"]),
                    ensure_ascii=False, allow_nan=False))
            try:
                response = self.model.respond(task_instruction=task.instruction,
                    authorized_snapshot_json=tuple(observations), question=message,
                    history=tuple(dict(item) for item in self._conversation))
            except ModelUnavailable as failure:
                sent = getattr(failure, "request_sent", None)
                self._count_send(sent)
                if sent is not False:
                    self._quota_degraded = "模型调用失败，已降级；不会自动重试，也不会切换备用模型"
                raise
            except LocalRejection as rejection:
                self._count_send(getattr(rejection, "request_sent", False))
                raise
            except ValueError:
                self._count_send(True)
                raise LocalRejection("模型调用未返回可用结果，是否发送无法确认",
                                     code="MODEL_RESPONSE_INVALID", request_sent="UNKNOWN") from None
            self._count_send(True)
            try:
                answer = TaskAnswer.model_validate(response)
            except ValueError:
                raise LocalRejection("模型返回的回答结构无效，未发布",
                                     code="MODEL_RESPONSE_INVALID", request_sent=True) from None
            if not set(answer.evidence_ids) <= set(sources):
                raise LocalRejection("回答引用不属于当前观测，未发布",
                                     code="EVIDENCE_MISMATCH", request_sent=True)
            if (self._collection != collection_before
                    or tuple(str(s.id) for s in self._snapshots) != snapshot_ids_before):
                raise LocalRejection("对话期间当前观测已被替换，旧回答不可发布",
                                     code="OBSERVATION_CHANGED", request_sent=True)
            if self.co.current_state(task.id)[1:] != (version, permission) or self._state != "ACTIVE":
                raise LocalRejection("对话期间任务或权限变化，回答不可发布",
                                     code="PERMISSION_CHANGED", request_sent=True)
            result = answer.model_dump()
            result.update(user_message=message, task_id=str(task.id), collection=self._collection,
                task_revision=version, permission_version=permission.version,
                current_evidence_ids=list(sources),
                references={key: sources[key].cells[0].ref.address for key in answer.evidence_ids},
                analysis_source=self._analysis_source(),
                model_status=self.model.status()["state"], task_completed=False)
            # Include clarification text in the bounded next-turn context.
            content = answer.answer + ("\n" + answer.question if answer.needs_clarification else "")
            self._conversation.extend([dict(role="user", content=message), dict(role="assistant", content=content[:2000])])
            self._conversation = self._conversation[-6:]
            return result
        except Exception:
            self._conversation.clear()
            raise

    def locate(self, snapshot_id):
        """Revalidate one currently published cell and locate it inside Co's callback.

        No caller-supplied address is accepted. Geometry is not an authorization
        fact; the new observation remains controlled_unverified.
        """
        self._check_owner()
        if self._state != "ACTIVE" or type(snapshot_id) is not str:
            raise ValueError("没有有效的当前单元格指引，请重新读取")
        source = next((s for s in self._snapshots if str(s.id) == snapshot_id), None)
        if source is None or len(source.cells) != 1:
            raise ValueError("单元格证据已过期，请重新读取后选择")
        self._require_calculated(use_previous=True)
        try:
            task, version, permission = self.co.current_state(self._task_id)
            if version != source.request.task_revision_version or permission.version != source.request.permission_version:
                raise ValueError("单元格证据的授权版本已变化，请重新读取")
            ref = source.cells[0].ref
            if not self.reader.foreground():
                return dict(source_snapshot_id=snapshot_id,observed_snapshot_id=None,task_id=str(task.id),
                    task_revision=version,permission_version=permission.version,ref=ref.model_dump(mode="json"),
                    source_qualification="controlled_unverified",geometry=dict(visible=False))
            if self._locate_count >= 240:
                raise ValueError("本次定位次数已到上限，请重新读取")
            self._locate_count += 1
            request = self.co.issue_request(task.id, phase="task_monitoring", cells=(ref,))
            located = []
            def capture(cell, stop):
                context, geometry = self.reader.locate_cell(cell, stop)
                located.append(geometry)
                return context
            observed = self.co.execute_read(request, capture, simulation=False)
            semantic = lambda s: [c.model_dump(exclude={"display_text", "error_text"}) for c in s.cells]
            if observed.completeness != "complete":
                raise ValueError("该单元格内容已变化，旧指引已停止；请重新读取")
            if self.co.current_state(task.id)[1:] != (version, permission):
                raise ValueError("定位期间授权变化，请重新读取")
            if semantic(observed) != semantic(source):
                raise LocalRejection("单元格内容已变化，需要重新观察。", code="LOCATE_CELL_CHANGED")
            return dict(source_snapshot_id=snapshot_id, observed_snapshot_id=str(observed.id),
                task_id=str(task.id), task_revision=version, permission_version=permission.version,
                ref=ref.model_dump(mode="json"), source_qualification="controlled_unverified",
                geometry=located[0])
        except Exception:
            self._snapshots = ()
            self._analysis = None
            self._conversation.clear()
            raise

    def revoke(self):
        self._check_owner()
        if self._state == "REVOKED":
            # Never retry uncertain native cleanup or bump an already revoked grant.
            return self.state()
        return self._disable("REVOKED", close_reader=True)

    def _disable(self, state, *, close_reader=False):
        self._check_owner()
        if self._task_id is None or self._state == "CLOSED":
            raise ValueError("没有可停止的当前任务")
        saved_view = (self._observation_page or self._resume_view) if state == "PAUSED" else None
        if state != "PAUSED":
            self._workbook_scope = None
        clear = getattr(self.reader, "clear_events", None)
        if callable(clear):
            clear()
        _, _, permission = self.co.current_state(self._task_id)
        self.co.set_permissions(self._task_id, expected_version=permission.version)
        self._state, self._snapshots, self._draft = state, (), None
        self._conversation.clear()
        self._analysis = None
        self._pending_recheck = None
        self._discard_understanding()
        self._resume_view = saved_view
        if close_reader:
            self._cleanup = "UNCONFIRMED"
            try:
                self.reader.close()
            except Exception:
                self._error = "读取权限已撤销；Excel连接释放未确认，请关闭本任务窗口后重新启动。"
            else:
                self._cleanup, self._error = "CONFIRMED", None
        return self.state()

    def resume(self):
        self._check_owner()
        self._conversation.clear()
        if self._state != "PAUSED" or not self._accepted:
            raise ValueError("只有暂停任务可以恢复；撤销后须重新明确确认范围")
        if self._cleanup == "UNCONFIRMED":
            raise ValueError("Excel连接释放未确认，请重新启动任务服务")
        scope = self._workbook_scope
        scope_kwargs = {}
        if scope:
            try:
                active_key = self.reader.active_workbook_key()
                active_instance = self.reader.active_instance()
            except AttributeError:
                active_key, active_instance = None, None
            from pathlib import Path as _P
            expected_key = str(_P(self._accepted.workbook).resolve()).casefold()
            if active_key is None or active_instance is None:
                self._error = "恢复失败：无法核验当前工作对象，已保持暂停。"
                raise ValueError(self._error)
            if active_key != expected_key or active_instance != scope.get("instance"):
                self._error = "恢复失败：工作簿或实例已变化，请重新确认授权后再开始跟随。"
                raise ValueError(self._error)
            scope_kwargs = dict(excel_workbook_key=scope.get("workbook_key"),
                                excel_workbook_instance=scope.get("instance"),
                                excel_workbook_stamp=scope.get("stamp"))
        _, _, permission = self.co.current_state(self._task_id)
        self.co.set_permissions(self._task_id, expected_version=permission.version,
                                excel_interface=True, excel_read_cells=self._accepted.cells,
                                **scope_kwargs)
        self._state, self._snapshots = "ACTIVE", ()
        self._pending_recheck = None
        self._cleanup = "NOT_REQUESTED"
        return self.state()

    def export_latest(self):
        self._check_owner()
        if self._state != "ACTIVE" or not self._snapshots:
            raise ValueError("没有当前可外发的证据")
        self._require_calculated(use_previous=True)
        _, _, permission = self.co.current_state(self._task_id)
        return [self.co.export_snapshot(snapshot, permission) for snapshot in self._snapshots]

    def _history_store(self):
        if self._evidence_root is None:
            raise ValueError("尚未配置本机证据目录，不能归档")
        from .history import TaskHistoryStore
        if self._history is None:
            self._history = TaskHistoryStore(self._evidence_root / "history")
        return self._history

    def _result_evidence(self):
        if not self._accepted.result_explicit:
            return None, None
        ref = self._accepted.result
        cell = next((s.cells[0] for s in self._snapshots
                     if s.cells[0].ref.sheet == ref.sheet and s.cells[0].ref.address == ref.address), None)
        present = bool(cell is not None and cell.cell_type != "blank"
                       and (cell.value is not None or getattr(cell, "has_formula", False)))
        return cell, present

    def _workbook_fingerprint(self):
        import hashlib
        from pathlib import Path as _Path
        key = str(_Path(self._accepted.workbook).resolve()).casefold()
        return hashlib.sha256(key.encode("utf-8")).hexdigest()

    def _latest_workbook_change(self):
        pump = getattr(self.reader, "pump_once", None)
        probe = getattr(self.reader, "last_change_at", None)
        try:
            if callable(pump):
                pump()
            return probe() if callable(probe) else 0.0
        except Exception:
            return None

    def _events_reliable(self, since=None):
        probe = getattr(self.reader, "events_reliable", None)
        if not callable(probe):
            return True
        try:
            return probe(since) is True
        except TypeError:
            try:
                return probe() is True
            except Exception:
                return False
        except Exception:
            return False

    def _workbook_saved_state(self):
        probe = getattr(self.reader, "workbook_saved", None)
        if not callable(probe):
            return None
        try:
            val = probe()
            return val if isinstance(val, bool) else None
        except Exception:
            return None

    def _completion_observation_current(self, last_change):
        meta = self._observation_meta or {}
        started_at = meta.get("started_at")
        if (meta.get("refresh_deferred") or meta.get("calculation_stale")
                or last_change is None or started_at is None or started_at <= last_change):
            return False
        if not self._events_reliable(started_at):
            return False
        if self._workbook_saved_state() is False:
            return False
        return True

    def _observed_save(self, last_change):
        drain_closing = getattr(self.reader, "drain_closing", None)
        expected_key = _norm_workbook(self._accepted.workbook)
        scope = self._workbook_scope or {}
        for fact in drain_closing() if callable(drain_closing) else ():
            if (fact.get("kind") == "after_save" and fact.get("success") is True
                    and fact.get("workbook_key") == expected_key
                    and fact.get("at", 0) >= self._confirmed_at
                    and (not scope or fact.get("instance") == scope.get("instance"))):
                self._latest_save_at = max(self._latest_save_at or 0.0, fact["at"])
        if self._workbook_saved_state() is False:
            self._latest_save_at = None
            return None
        if not self._events_reliable((self._observation_meta or {}).get("started_at")):
            return None
        if last_change is not None and self._latest_save_at is not None and self._latest_save_at > last_change:
            return {"kind": "save", "observed": True}
        return None

    def evaluate(self, acceptance=None, closing=None):
        """Conservative completion: basic facts are necessary but never sufficient.

        completed 需要：来源可解释的结构化验条件 + 当前证据可核验 + 无未知/未满足项 +
        真实保存/关闭收尾事实。非空、无错误、EMPTY、user_end 都不能单独替代。
        """
        self._check_owner()
        if self._accepted is None or self._state not in ("ACTIVE", "PAUSED"):
            raise ValueError("当前没有可评估的进行中任务")
        calculation_pending = self._calculation_pending()
        if not self._snapshots:
            raise ValueError("请先读取当前已授权范围，再进行完成评估")
        if acceptance is None and self._understanding:
            acceptance = self._understanding.get("acceptance")
        cells = {s.cells[0].ref.address: s.cells[0] for s in self._snapshots}
        result_cell, result_present = self._result_evidence()
        errors_clear = not any(s.cells[0].is_error for s in self._snapshots)
        reasons, unverifiable = [], []
        if result_present is False:
            if result_cell is None:
                reasons.append("指定的结果位置不在本次观测范围内，无法核验")
            else:
                reasons.append("指定的结果位置没有可核验内容")
        if not errors_clear:
            reasons.append("观察范围内仍有错误值")
        last_change = self._latest_workbook_change()
        observation_current = self._completion_observation_current(last_change)
        if calculation_pending:
            reasons.append("Excel 公式等待重算，当前验收条件待核验")
        elif not observation_current:
            reasons.append("无法确认当前观测仍是最新，需重新读取再核验完成")
        if closing is None:
            closing = self._observed_save(last_change)
        closing_kind = closing.get("kind") if isinstance(closing, dict) else None
        closing_observed = bool(isinstance(closing, dict) and closing.get("observed") is True)
        items = []
        for item in (acceptance or []):
            if not isinstance(item, dict):
                unverifiable.append("invalid_acceptance_item")
                continue
            key = str(item.get("key") or "")
            source = item.get("source")
            verify = item.get("verify") if isinstance(item.get("verify"), dict) else {}
            kind = verify.get("kind")
            address = verify.get("address")
            entry = dict(key=key, source=source, kind=kind, address=address,
                         weak=bool(item.get("weak")))
            if (self._observation_meta or {}).get("calculation_stale"):
                entry.update(status="unverifiable", reason="calculation_not_observed")
            elif not key or type(source) is not str or not source.strip():
                entry.update(status="unverifiable", reason="acceptance_source_not_explained")
            elif not isinstance(address, str) or address not in cells:
                entry.update(status="unverifiable", reason="address_not_observed")
            else:
                cell = cells[address]
                if kind == "not_error":
                    entry.update(status="satisfied" if not cell.is_error else "unsatisfied")
                elif kind == "cell_nonblank":
                    blank = cell.cell_type == "blank" or cell.value is None
                    entry.update(status="unsatisfied" if blank else "satisfied")
                elif kind == "has_formula":
                    entry.update(status="satisfied" if getattr(cell, "has_formula", False) else "unsatisfied")
                elif kind == "value_equals":
                    expected = verify.get("expected")
                    if type(expected) not in (int, float, str, bool):
                        entry.update(status="unverifiable", reason="expected_value_missing_or_invalid")
                    else:
                        comparable = (type(cell.value) is type(expected)
                                      or type(cell.value) in (int, float) and type(expected) in (int, float))
                        matches = comparable and not cell.is_error and cell.value == expected
                        entry.update(status="satisfied" if matches else "unsatisfied")
                else:
                    entry.update(status="unverifiable", reason="requires_semantic_review")
            items.append(entry)
        for entry in items:
            if entry["status"] == "unverifiable":
                unverifiable.append(entry["key"] or entry["reason"])
            elif entry["status"] == "unsatisfied":
                reasons.append("未满足的验收项：" + (entry["key"] or entry["address"] or "?"))
        if self._observation_page:
            reasons.append("当前仅观察了工作表的部分范围，无法确认整表任务完成")
        met = (not self._observation_page and observation_current and errors_clear
               and result_present is not False and not unverifiable
               and bool(items) and all(entry["status"] == "satisfied" for entry in items)
               and all(not entry.get("weak") for entry in items))
        if not items:
            reasons.append("缺少目标对应的可核验验收条件；基础事实（非空/无错误）不足以判定完成")
        real_closing = closing_kind in ("save", "close") and closing_observed
        if met and real_closing:
            status = "completed"
        elif closing_kind == "user_end" and not met:
            status = "paused"
        else:
            status = "pending_confirm"
            if met and not real_closing:
                reasons.append("验收条件已满足，但缺少真实的保存/关闭收尾事实")
        result = dict(status=status, met=met, result_present=result_present, errors_clear=errors_clear,
                      acceptance=items, unverifiable=unverifiable, reasons=reasons,
                      closing=closing_kind, closing_observed=closing_observed,
                      workbook_fingerprint=self._workbook_fingerprint())
        self._completion = result
        return result

    def archive(self, closing=None):
        self._check_owner()
        if self._accepted is None:
            raise ValueError("当前没有可归档的任务")
        result = self._completion if self._completion is not None else self.evaluate(closing=closing)
        if (result["status"] == "completed"
                and not self._completion_observation_current(self._latest_workbook_change())):
            result = dict(result, status="pending_confirm", met=False)
        store = self._history_store()
        from pathlib import Path as _P
        record = store.archive(dict(
            goal=self._accepted.goal, workbook_key=_P(self._accepted.workbook).name,
            workbook_fingerprint=self._workbook_fingerprint(),
            sheet=self._accepted.sheet,
            requirements=[self._accepted.requirements, self._accepted.expected],
            progress_state=[{True: "result_present", False: "result_missing", None: "result_not_designated"}
                            [result["result_present"]]],
            issues_summary=[], status=result["status"], source="local",
            recovery="needs_authorization"))
        self._completion = None
        return dict(record_id=record["record_id"], status=record["status"],
                    workbook_fingerprint=record.get("workbook_fingerprint"),
                    path=str(store.root / (record["record_id"] + ".json")))

    def history(self):
        self._check_owner()
        return [dict(record_id=r.get("record_id"), goal=r.get("goal"), status=r.get("status"),
                     sheet=r.get("sheet"), updated_at=r.get("updated_at"))
                for r in self._history_store().list()]

    def restore(self, record_id):
        self._check_owner()
        if self._state in ("CLOSED", "FAULTED") or self._cleanup == "UNCONFIRMED":
            raise ValueError("当前任务服务无法恢复历史，请重新启动")
        record = self._history_store().load(record_id)
        if self._task_id is not None:
            _, _, permission = self.co.current_state(self._task_id)
            self.co.set_permissions(self._task_id, expected_version=permission.version,
                                    excel_interface=False, cloud_transfer=False, excel_read_cells=())
        self._accepted, self._draft = None, None
        self._task_id = None
        self._workbook_scope = None
        self._snapshots, self._analysis = (), None
        self._pending_recheck = None
        self._conversation.clear()
        self._discard_understanding()
        self._collection = self._locate_count = 0
        self._journal = None
        self._error = None
        self._completion = None
        self._latest_save_at = None
        self._state = "AWAITING_CONFIRMATION"
        return dict(record=dict(goal=record.get("goal"), sheet=record.get("sheet"),
                                workbook_key=record.get("workbook_key"),
                                workbook_fingerprint=record.get("workbook_fingerprint"),
                                status=record.get("status")),
                    needs_authorization=True, needs_reobserve=True, guidance="NONE", revision=1,
                    task_state=self.state())

    def close(self):
        self._check_owner()
        self._conversation.clear()
        self._snapshots = ()
        self._pending_recheck = None
        if self._state == "CLOSED":
            return self.state()
        if self._task_id:
            self._disable("CLOSED")
        self._state = "CLOSED"
        if self._cleanup in ("UNCONFIRMED", "CONFIRMED"):
            return self.state()
        self._cleanup = "UNCONFIRMED"
        try:
            self.reader.close()
        except Exception:
            self._error = "读取权限已撤销；关闭连接未确认。任务进程将结束，不保证物理COM释放。"
        else:
            self._cleanup, self._error = "CONFIRMED", None
        return self.state()
