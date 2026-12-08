"""In-process authority. Mutating methods are for the trusted user interaction layer.

No COM objects, thread creation, persistence, UI authentication or network access.
All guarded read callbacks run synchronously on their calling/owning thread.
"""
from contextlib import contextmanager
from dataclasses import dataclass, field
from hashlib import sha256
from math import isfinite
from threading import Event, RLock, TIMEOUT_MAX, local

from .contracts import (
    EvidenceAssessment, ExcelSnapshot, ExplorationBudget, PermissionContext,
    ProposalReview, ReadRequest, ScopeConfirmation, ScopeProposal, ScopeRevision, TaskSpec,
)
from .excel_mapper import ExcelMapper


# Shared by all coordinators, with a separate stack for each calling thread.
# Track the actual held barriers, so equal task IDs in different authorities
# cannot be mistaken for ownership of the same dispatch barrier.
_DISPATCH_CONTEXT = local()


def _digest(model):
    return sha256(model.model_dump_json().encode("utf-8")).hexdigest()


class EvidenceManager:
    """Registry receipts cannot be supplied through Snapshot fields or DTO input.

    This is a trusted-process boundary, not protection against hostile Python code
    with access to private coordinator state. No Excel verification is enabled.
    """
    def __init__(self, capability):
        self._capability = capability
        self._receipts = {}

    def _record(self, snapshot, origin, capability):
        if capability is not self._capability:
            raise ValueError("Only the controlled capture path may register evidence")
        self._receipts[snapshot.id] = (_digest(snapshot), origin)

    def assess(self, snapshot):
        snapshot = ExcelSnapshot.model_validate(snapshot)
        receipt = self._receipts.get(snapshot.id)
        origin = receipt[1] if receipt and receipt[0] == _digest(snapshot) else "external_dto"
        return EvidenceAssessment(snapshot_id=snapshot.id, origin=origin)


@dataclass
class _Ticket:
    request: ReadRequest
    stop: Event = field(default_factory=Event)
    status: str = "pending"
    monitoring_started: bool = False


def _check_timeout(timeout):
    if timeout is None:
        return
    # Identity checks cannot invoke a caller's metaclass equality or conversion.
    if type(timeout) is not int and type(timeout) is not float:
        raise ValueError(f"Timeout must be None or a finite number in [0, {TIMEOUT_MAX}]")
    if (timeout < 0 or timeout > TIMEOUT_MAX
            or (type(timeout) is float and not isfinite(timeout))):
        raise ValueError(f"Timeout must be None or a finite number in [0, {TIMEOUT_MAX}]")


class NestedDispatchBlocked(ValueError):
    """A nested dispatch may proceed only if its barrier is available now."""


class DispatchUpdatePending(ValueError):
    """Authority changed and stop was sent, but dispatch has NOT drained yet."""
    def __init__(self, update, status="waiting"):
        self.update = update
        self.status = status
        super().__init__(f"Request cancelled; dispatch update is {status}, not completed")


@dataclass
class DispatchUpdate:
    """In-process completion handle; never an authorization DTO.

    wait() returns the updated authority record ONLY after the dispatch barrier
    drains. A timeout does not roll back revocation or reopen dispatch.
    """
    _result: object
    _in_callback: object
    _done: Event = field(default_factory=Event)

    @property
    def status(self):
        return "completed" if self._done.is_set() else "waiting"

    def wait(self, timeout=None):
        _check_timeout(timeout)
        if not self._done.is_set() and self._in_callback():
            # A callback cannot synchronously wait for itself (or a callback
            # on another task that might be waiting for this one).
            raise DispatchUpdatePending(self)
        if not self._done.wait(timeout):
            raise DispatchUpdatePending(self, "timed_out")
        return self._result


@dataclass
class _TaskState:
    task: TaskSpec
    permissions: PermissionContext
    initial_budget: ExplorationBudget
    version: int = 0
    proposals: dict = field(default_factory=dict)
    reviewed: dict = field(default_factory=dict)
    revisions: dict = field(default_factory=dict)
    budgets: dict = field(default_factory=dict)
    reserved: dict = field(default_factory=dict)
    extensions: dict = field(default_factory=dict)
    confirmations: dict = field(default_factory=dict)
    dispatch: object = field(default_factory=RLock)
    dispatch_update: DispatchUpdate | None = None


class TaskCoordinator:
    """State lock plus one shared dispatch barrier per task.

    Callback dispatch holds the task barrier, never the global state lock.
    Authority changes signal stop first; success waits for barrier drainage.
    """
    def __init__(self):
        self._lock = RLock()
        self._tasks = {}
        self._tickets = {}
        self._capability = object()
        self._evidence = EvidenceManager(self._capability)

    def _dispatch_stack(self):
        if not hasattr(_DISPATCH_CONTEXT, "stack"):
            _DISPATCH_CONTEXT.stack = []
        return _DISPATCH_CONTEXT.stack

    @staticmethod
    def _require_dispatch_open(state):
        if state.dispatch_update is not None:
            raise DispatchUpdatePending(state.dispatch_update)

    def _begin_dispatch_update(self, state, result, *, proposal_id=None):
        # Caller holds only the state lock. No barrier acquisition here.
        self._require_dispatch_open(state)
        update = DispatchUpdate(result, lambda: bool(self._dispatch_stack()))
        state.dispatch_update = update
        self._invalidate(state.task.id, proposal_id=proposal_id)
        return update

    def _try_complete_dispatch_update(self, state):
        if state.dispatch in self._dispatch_stack():
            return
        # Never block here, including when called from another task's callback.
        if not state.dispatch.acquire(blocking=False):
            return
        try:
            with self._lock:
                update = state.dispatch_update
                if update is not None:
                    state.dispatch_update = None
                    update._done.set()
        finally:
            state.dispatch.release()

    def _await_dispatch_update(self, state, update, timeout):
        self._try_complete_dispatch_update(state)
        return update.wait(timeout)

    @contextmanager
    def _dispatch(self, request=None, *, issued_ticket=None):
        # Resolve under state lock, release it BEFORE acquiring task barrier.
        with self._lock:
            if issued_ticket is None:
                ticket = self._current(request, pending=True)
            else:
                ticket = issued_ticket
                self._check_ticket(ticket, pending=True)
            state = self._tasks[ticket.request.task.id]
        stack = self._dispatch_stack()
        # All coordinators see this thread's held barriers. Nested synchronous
        # dispatch may reenter an available RLock, but never wait on another
        # callback, including one owned by a different coordinator instance.
        if not state.dispatch.acquire(blocking=not bool(stack)):
            raise NestedDispatchBlocked("Nested dispatch cannot wait for another callback")
        stack.append(state.dispatch)
        try:
            yield ticket
        finally:
            stack.pop()
            state.dispatch.release()
            # Also completes reentrant/previously timed-out updates, without a
            # background worker and only AFTER the outermost callback exits.
            self._try_complete_dispatch_update(state)

    def register_task(self, task):
        task = TaskSpec.model_validate(task)
        if task.revision is not None or task.confirmation is not None or task.proposal is not None:
            raise ValueError("Register a draft task; activate only registered reviewed revisions")
        with self._lock:
            if task.id in self._tasks:
                raise ValueError("Task is already registered")
            budget = ExplorationBudget(task_id=task.id)
            state = _TaskState(task, PermissionContext(task_id=task.id), budget)
            state.budgets[budget.id] = budget
            state.reserved[budget.id] = set()
            self._tasks[task.id] = state
            return budget

    def register_proposal(self, task_id, proposal):
        proposal = ScopeProposal.model_validate(proposal)
        with self._lock:
            state = self._tasks[task_id]
            if proposal.task_id != task_id:
                raise ValueError("Proposal belongs to another task")
            existing = state.proposals.get(proposal.id)
            if existing is not None and existing != proposal:
                raise ValueError("Proposal IDs cannot be reused for different content")
            state.proposals[proposal.id] = proposal

    def mark_proposal_reviewed(self, task_id, proposal_id, *, reviewed_by, outcome="accepted",
                               timeout=None):
        """Trusted UI calls only AFTER displaying this immutable exact proposal."""
        _check_timeout(timeout)
        update = None
        with self._lock:
            state = self._tasks[task_id]
            self._require_dispatch_open(state)
            proposal = state.proposals[proposal_id]
            # Registration alone never implies that the user reviewed it.
            marker = ProposalReview(task_id=task_id, proposal_id=proposal_id,
                proposal_fingerprint=_digest(proposal), reviewed_by=reviewed_by, outcome=outcome)
            state.reviewed[proposal_id] = marker
            if state.task.proposal is not None and state.task.proposal.id == proposal_id:
                update = self._begin_dispatch_update(state, marker)
            elif outcome == "rejected":
                update = self._begin_dispatch_update(state, marker, proposal_id=proposal_id)
        return self._await_dispatch_update(state, update, timeout) if update else marker

    def _reviewed_proposal(self, state, revision):
        proposal = state.proposals.get(revision.proposal_id)
        if proposal is None:
            raise ValueError("Revision references an unregistered proposal")
        marker = state.reviewed.get(proposal.id)
        if (marker is None or marker.proposal_fingerprint != _digest(proposal)
                or marker.outcome != "accepted"):
            raise ValueError("The exact proposal must have been reviewed by the user")
        if revision.task_id != state.task.id or proposal.task_id != state.task.id:
            raise ValueError("Proposal, revision and task IDs disagree")
        return proposal

    def _proposal(self, state, revision):
        proposal = self._reviewed_proposal(state, revision)
        TaskSpec(id=state.task.id, instruction=state.task.instruction,
                 proposal=proposal, revision=revision)
        return proposal

    def create_confirmation(self, task_id, revision_id, *, review_id, confirmed_by,
                            result_location_confirmed):
        """Trusted user confirmation action, after registration and accepted review."""
        with self._lock:
            state = self._tasks[task_id]
            revision = state.revisions[revision_id]
            self._proposal(state, revision)
            review = state.reviewed[revision.proposal_id]
            if review.id != review_id:
                raise ValueError("Confirmation references an expired or different review")
            key = (revision.id, review.id)
            existing = state.confirmations.get(key)
            if existing is not None:
                if (existing.confirmed_by != confirmed_by
                        or existing.result_location_confirmed != result_location_confirmed):
                    raise ValueError("Confirmation action conflicts with existing confirmation")
                return existing
            confirmed = ScopeConfirmation(task_id=task_id, revision_id=revision.id,
                revision_fingerprint=revision.fingerprint(), review_id=review.id,
                confirmed_by=confirmed_by, result_location_confirmed=result_location_confirmed)
            TaskSpec(id=task_id, instruction=state.task.instruction,
                proposal=state.proposals[revision.proposal_id], revision=revision,
                review=review, confirmation=confirmed).require_monitoring()
            state.confirmations[key] = confirmed
            return confirmed

    def register_revision(self, task_id, revision):
        revision = ScopeRevision.model_validate(revision)
        with self._lock:
            state = self._tasks[task_id]
            self._proposal(state, revision)
            if (revision.previous_revision_id is not None
                    and revision.previous_revision_id not in state.revisions):
                raise ValueError("Previous revision does not exist in this task")
            existing = state.revisions.get(revision.id)
            if existing is not None and existing != revision:
                raise ValueError("Revision IDs cannot be reused for different content")
            state.revisions[revision.id] = revision

    def activate_revision(self, task_id, revision_id, confirmation, *, expected_previous_revision_id,
                          timeout=None):
        _check_timeout(timeout)
        confirmation = ScopeConfirmation.model_validate(confirmation)
        with self._lock:
            state = self._tasks[task_id]
            self._require_dispatch_open(state)
            revision = state.revisions[revision_id]
            head = state.task.revision.id if state.task.revision else None
            if (head != expected_previous_revision_id
                    or revision.previous_revision_id != expected_previous_revision_id
                    or revision.id == head):
                raise ValueError("Revision compare-and-swap failed")
            proposal = self._proposal(state, revision)
            task = TaskSpec(id=state.task.id, created_at=state.task.created_at,
                instruction=state.task.instruction, proposal=proposal,
                revision=revision, confirmation=confirmation, review=state.reviewed[proposal.id])
            task.require_monitoring()
            if state.confirmations.get((revision.id, task.review.id)) != confirmation:
                raise ValueError("Confirmation must be issued by the current authority")
            state.task = task
            state.version += 1
            update = self._begin_dispatch_update(state, task)
        return self._await_dispatch_update(state, update, timeout)

    def _invalidate(self, task_id, *, proposal_id=None):
        for ticket in self._tickets.values():
            proposal = ticket.request.proposal
            if (ticket.request.task.id == task_id
                    and (proposal_id is None or (proposal is not None and proposal.id == proposal_id))):
                ticket.status = "cancelled"
                ticket.stop.set()

    def set_permissions(self, task_id, *, expected_version, excel_interface=False,
                        excel_read_cells=(), screen_reading=False, cloud_transfer=False,
                        project_memory=False, excel_workbook_key=None,
                        excel_workbook_instance=None, excel_workbook_stamp=None, timeout=None):
        """Signal cancellation, then return success only after task dispatch drains.

        DispatchUpdatePending explicitly reports waiting/reentrant or timed_out;
        its update.wait() can later acknowledge completion. No forced COM abort.
        """
        _check_timeout(timeout)
        with self._lock:
            state = self._tasks[task_id]
            if state.permissions.version != expected_version:
                raise ValueError("Permission compare-and-swap failed")
            self._require_dispatch_open(state)
            permissions = PermissionContext(task_id=task_id, version=expected_version + 1,
                excel_interface=excel_interface, excel_read_cells=excel_read_cells,
                screen_reading=screen_reading, cloud_transfer=cloud_transfer,
                project_memory=project_memory,
                excel_workbook_key=excel_workbook_key,
                excel_workbook_instance=excel_workbook_instance,
                excel_workbook_stamp=excel_workbook_stamp)
            state.permissions = permissions
            update = self._begin_dispatch_update(state, permissions)
        return self._await_dispatch_update(state, update, timeout)

    def authorize_exploration_extension(self, task_id, *, authorized_by,
                                        authorization_reference, authorized_cells, limit=200):
        """Explicit separate user grant; never called automatically on overflow."""
        with self._lock:
            state = self._tasks[task_id]
            budget = ExplorationBudget(task_id=task_id, kind="extension", limit=limit,
                authorized_cells=authorized_cells, authorized_by=authorized_by,
                authorization_reference=authorization_reference)
            existing = state.extensions.get(budget.authorization_reference)
            if existing is not None:
                fields = {"id", "created_at"}
                if existing.model_dump(exclude=fields) != budget.model_dump(exclude=fields):
                    raise ValueError("Authorization identity conflicts with existing budget parameters")
                return existing
            state.extensions[budget.authorization_reference] = budget
            state.budgets[budget.id] = budget
            state.reserved[budget.id] = set()
            return budget

    def issue_request(self, task_id, *, phase, cells, proposal_id=None, budget_id=None):
        with self._lock:
            state = self._tasks[task_id]
            self._require_dispatch_open(state)
            proposal = state.proposals.get(proposal_id) if proposal_id is not None else None
            if phase == "scope_proposal" and proposal is None:
                raise ValueError("Proposal must be registered for this task")
            budget = None
            if phase == "scope_proposal":
                budget = state.budgets.get(budget_id or state.initial_budget.id)
                if budget is None:
                    raise ValueError("Exploration budget is not registered for this task")
            elif budget_id is not None or proposal_id is not None:
                raise ValueError("Monitoring uses the current revision, not proposal budgets")
            request = ReadRequest(task=state.task, permissions=state.permissions,
                phase=phase, cells=cells, proposal=proposal,
                task_revision_version=state.version,
                permission_version=state.permissions.version,
                exploration_budget_id=budget.id if budget else None)
            self._scope_access(state, request)
            if budget is not None:
                combined = state.reserved[budget.id] | set(request.cells)
                if len(combined) > budget.limit:
                    raise ValueError("Task exploration budget exceeded; explicit extension required")
                if budget.kind == "extension" and not set(request.cells) <= set(budget.authorized_cells):
                    raise ValueError("Read exceeds the user-authorized extension envelope")
                # Atomic reservation; failed/cancelled reads do not refund explored cells.
                state.reserved[budget.id] = combined
            self._tickets[request.id] = _Ticket(request)
            return request

    def _scope_access(self, state, request):
        if state.task.revision is not None:
            # The request already validates the linked proposal and revision.
            # Here check that the exact reviewed proposal is still live.
            proposal = self._reviewed_proposal(state, state.task.revision)
            if proposal != request.task.proposal or state.reviewed[proposal.id] != request.task.review:
                raise ValueError("Current confirmation references an expired review")
        if request.phase == "scope_proposal":
            marker = state.reviewed.get(request.proposal.id)
            if marker is not None and marker.outcome == "rejected":
                raise ValueError("Proposal review was rejected")
        if request.phase == "scope_proposal" and state.task.revision is not None:
            state.task.require_monitoring()
            if (request.proposal != state.task.proposal
                    or state.reviewed.get(request.proposal.id) != state.task.review
                    or not set(request.cells) <= set(state.task.revision.cells)):
                raise ValueError("Active-task exploration requires the current reviewed and confirmed scope")

    def _current(self, request, *, pending=False):
        request = ReadRequest.model_validate(request)
        ticket = self._tickets.get(request.id)
        if ticket is None or ticket.request != request:
            raise ValueError("Request is unknown, altered or cancelled")
        self._check_ticket(ticket, pending=pending)
        return ticket

    def _check_ticket(self, ticket, *, pending=False):
        # An authority-owned ticket already passed full validation. Under the
        # state lock, recheck its live grant before dispatch and publication.
        request = ticket.request
        state = self._tasks.get(request.task.id)
        if (state is None or self._tickets.get(request.id) is not ticket
                or ticket.stop.is_set() or ticket.status == "cancelled"):
            raise ValueError("Request is unknown, altered or cancelled")
        self._require_dispatch_open(state)
        if (request.task_revision_version != state.version or request.task != state.task
                or request.permission_version != state.permissions.version
                or request.permissions != state.permissions):
            raise ValueError("Request has stale task or permission versions")
        if pending and ticket.status != "pending":
            raise ValueError("Read requests are one-shot and cannot be replayed")
        self._scope_access(state, request)

    def validate_current(self, request):
        with self._lock:
            self._current(request)

    def start_monitoring(self, request, start):
        with self._dispatch(request) as ticket:
            with self._lock:
                self._check_ticket(ticket, pending=True)
                request = ticket.request
                if request.phase != "task_monitoring" or ticket.monitoring_started:
                    raise ValueError("Only a current monitoring request may start once")
                ticket.monitoring_started = True
            if ticket.stop.is_set():
                raise ValueError("Request is cancelled")
            result = start(request, ticket.stop)
            with self._lock:
                self._check_ticket(ticket)
                return result

    def stop_event(self, request):
        with self._lock:
            ticket = self._tickets.get(request.id)
            if ticket is None or ticket.request != request:
                raise ValueError("Unknown request")
            return ticket.stop

    def execute_read(self, request, read_cell, *, simulation=False):
        """Guard BEFORE the read callback, on the caller's COM owning thread.

        read_cell(ref, stop_event) must check actual target metadata before Value/
        Formula access and return (workbook, sheet, plain_context). The legacy
        Selection-based reader is NOT compatible without that separate bridge.
        Generic callbacks never receive verified Excel evidence status.
        """
        with self._dispatch(request) as ticket:
            return self._read_ticket(ticket, read_cell, simulation=simulation)

    def capture_monitoring_cell(self, task_id, cell, read_cell):
        """Issue and execute one request without re-parsing its internal ticket."""
        with self._lock:
            request = self.issue_request(task_id, phase="task_monitoring", cells=(cell,))
            ticket = self._tickets[request.id]
        with self._dispatch(issued_ticket=ticket):
            return self._read_ticket(ticket, read_cell, simulation=False)

    def capture_monitoring_block(self, task_id, cells, read_block, read_cell):
        """Authorize every cell before a block callback and publish individual receipts."""
        if type(cells) is not tuple or not 2 <= len(cells) <= 200:
            raise ValueError("A monitoring block must contain 2 to 200 cells")
        tickets = []
        try:
            with self._lock:
                for cell in cells:
                    request = self.issue_request(task_id, phase="task_monitoring", cells=(cell,))
                    tickets.append(self._tickets[request.id])
                refs = tuple(ticket.request.cells[0] for ticket in tickets)
                if len(set(refs)) != len(refs):
                    raise ValueError("A monitoring block cannot contain duplicate cells")
                first = refs[0]
                if any((ref.workbook, ref.sheet) != (first.workbook, first.sheet) for ref in refs):
                    raise ValueError("A monitoring block must use one workbook and worksheet")
            with self._dispatch(issued_ticket=tickets[0]):
                with self._lock:
                    for ticket in tickets:
                        self._check_ticket(ticket, pending=True)
                    for ticket in tickets:
                        ticket.status = "running"
                stop = tickets[0].stop
                if stop.is_set():
                    raise ValueError("Request is cancelled")
                contexts = read_block(refs, stop)
                if contexts is None:
                    with self._lock:
                        for ticket in tickets:
                            self._check_ticket(ticket)
                        for ticket in tickets:
                            ticket.status = "pending"
                    return tuple(self._read_ticket(ticket, read_cell, simulation=False) for ticket in tickets)
                snapshots = tuple(
                    ExcelMapper._snapshot_from_request(ticket.request, workbook=book, sheet=sheet, context=context)
                    for ticket, (book, sheet, context) in zip(tickets, contexts, strict=True))
                if any(snapshot.completeness != "complete" for snapshot in snapshots):
                    raise ValueError("A monitoring block must cover each authorized cell exactly once")
                with self._lock:
                    for ticket in tickets:
                        self._check_ticket(ticket)
                    for ticket, snapshot in zip(tickets, snapshots, strict=True):
                        self._evidence._record(snapshot, "controlled_unverified", self._capability)
                        ticket.status = "completed"
                return snapshots
        except BaseException:
            with self._lock:
                for ticket in tickets:
                    if ticket.status in ("pending", "running"):
                        ticket.status = "failed"
            raise

    def _read_ticket(self, ticket, read_cell, *, simulation):
        with self._lock:
            self._check_ticket(ticket, pending=True)
            request = ticket.request
            ticket.status = "running"
        try:
            if ticket.stop.is_set():
                raise ValueError("Request is cancelled")
            if len(request.cells) != 1:
                snapshot = ExcelMapper._snapshot_from_request(request, reason="Multi-cell collection is unsupported")
            else:
                workbook, sheet, context = read_cell(request.cells[0], ticket.stop)
                snapshot = ExcelMapper._snapshot_from_request(
                    request, workbook=workbook, sheet=sheet, context=context)
            with self._lock:
                self._check_ticket(ticket)
                ticket.status = "completed"
                origin = "controlled_simulation" if simulation else "controlled_unverified"
                self._evidence._record(snapshot, origin, self._capability)
                return snapshot
        except BaseException:
            with self._lock:
                if ticket.status != "cancelled":
                    ticket.status = "failed"
            raise

    def assess_evidence(self, snapshot):
        with self._lock:
            return self._evidence.assess(snapshot)

    def export_snapshot(self, snapshot, permissions):
        with self._lock:
            snapshot = ExcelSnapshot.model_validate(snapshot)
            self._current(snapshot.request)
            current = self._tasks[snapshot.request.task.id].permissions
            if PermissionContext.model_validate(permissions) != current:
                raise ValueError("Export requires the authoritative current permission version")
            current.require_cloud_transfer()
            return snapshot.model_dump_json()

    def budget_usage(self, task_id, budget_id=None):
        with self._lock:
            state = self._tasks[task_id]
            return len(state.reserved[budget_id or state.initial_budget.id])

    def current_state(self, task_id):
        with self._lock:
            state = self._tasks[task_id]
            return state.task, state.version, state.permissions
