from contextlib import contextmanager
from dataclasses import replace

from followme_ui.application.dto import ViewRef, make_command
from followme_ui.excel_demo.backend import ExcelDemoBackend
from followme_ui.excel_demo.protocol import ReadFailure
from test_excel_demo_rules import evidence


class FakeReader:
    def __init__(self, path="demo.xlsx"):
        self.evidence = evidence(path)
        self.error = None
        self.reads = self.closes = 0

    def read(self):
        self.reads += 1
        if self.error:
            raise self.error
        return self.evidence

    def close(self):
        self.closes += 1


@contextmanager
def harness(tmp_path):
    path = tmp_path / "FollowMe-Demo.xlsx"
    readers = []
    def factory():
        reader = FakeReader(path)
        readers.append(reader)
        return reader
    backend = ExcelDemoBackend(path, "销售明细", factory)
    backend.open().result(5)
    try:
        yield backend, readers
    finally:
        backend.close().result(5)
        backend.shutdown()


def send(backend, kind, payload=None, **kwargs):
    snapshot = backend.get_snapshot().result(5)
    return backend.submit(make_command(kind, snapshot.active_task.active_task_id, payload, **kwargs)).result(5)


def test_real_mode_and_rule_origins_are_explicit(tmp_path):
    with harness(tmp_path) as (backend, readers):
        snapshot = backend.get_snapshot().result(5)
        assert snapshot.mode == "EXCEL_DEMO" and "未接入真实 AI" in snapshot.demo_notice
        assert len(snapshot.context) == 4
        assert all(item.source_status == "REAL_EXCEL_READ" and item.trusted_excel_source is False for item in snapshot.context)
        assert snapshot.alerts[0].analysis_origin == "LOCAL_RULE"
        assert not any(p.permission_fact.value == "GRANTED" for p in snapshot.permissions if p.permission_kind != "EXCEL_INTERFACE")


def test_full_wrong_report_correct_verify_finish_stops_actual_reads(tmp_path):
    with harness(tmp_path) as (backend, readers):
        reader = readers[0]
        assert send(backend, "REQUEST_GUIDE_NEXT").disposition == "RECEIVED"
        plan = backend.get_snapshot().result(5).guidance[0]
        send(backend, "REPORT_STEP_ACTION", {"guidance_id": plan.guidance_id, "step_id": plan.current_step_id})
        send(backend, "REQUEST_VERIFICATION")
        assert backend.get_snapshot().result(5).verifications[0].status == "FAILED"
        assert send(backend, "REQUEST_TASK_END", {"requested_outcome": "FINISHED"}).disposition == "REJECTED"
        reader.evidence = replace(reader.evidence, formula="=SUM(B2:B4)", values=(120, 80, 100, 300))
        send(backend, "REQUEST_VERIFICATION")
        assert backend.get_snapshot().result(5).verifications[0].status == "PASSED"
        assert send(backend, "REQUEST_TASK_END", {"requested_outcome": "FINISHED"}).disposition == "RECEIVED"
        reads = reader.reads
        snapshot = backend.get_snapshot().result(5)
        assert reader.reads == reads and reader.closes == 1
        assert snapshot.task_catalog.tasks[0].backend_product_status.value == "completed"
        assert not snapshot.context and snapshot.verifications[0].status == "PASSED"
        assert "历史核验" in snapshot.verifications[0].summary


def test_changed_value_after_pass_blocks_finish(tmp_path):
    with harness(tmp_path) as (backend, readers):
        reader = readers[0]
        reader.evidence = replace(reader.evidence, formula="=B2+B3+B4", values=(120, 80, 100, 300))
        send(backend, "REQUEST_VERIFICATION")
        assert backend.get_snapshot().result(5).verifications[0].status == "PASSED"
        reader.evidence = replace(reader.evidence, values=(120, 80, 110, 300))
        receipt = send(backend, "REQUEST_TASK_END", {"requested_outcome": "FINISHED"})
        assert receipt.reason_code == "VERIFICATION_REQUIRED"
        assert backend.get_snapshot().result(5).verifications[0].status != "PASSED"


def test_target_error_clears_old_pass_and_recovers_with_reverification(tmp_path):
    with harness(tmp_path) as (backend, readers):
        reader = readers[0]
        reader.evidence = replace(reader.evidence, formula="=SUM(B2:B4)", values=(120, 80, 100, 300))
        send(backend, "REQUEST_VERIFICATION")
        reader.error = ReadFailure("TARGET_INACTIVE", "已切换工作簿")
        snapshot = backend.get_snapshot().result(5)
        assert not snapshot.context and snapshot.verifications[0].status == "INCONCLUSIVE"
        assert send(backend, "REQUEST_VERIFICATION").reason_code == "EXCEL_READ_UNAVAILABLE"
        reader.error = None
        snapshot = backend.get_snapshot().result(5)
        assert snapshot.context and snapshot.verifications[0].status != "PASSED"
        send(backend, "REQUEST_VERIFICATION")
        assert backend.get_snapshot().result(5).verifications[0].status == "PASSED"


def test_stop_latches_no_new_reads_and_reset_changes_identity(tmp_path):
    with harness(tmp_path) as (backend, readers):
        old = backend.get_snapshot().result(5)
        backend.stop_reading().result(5)
        count = readers[0].reads
        backend.get_snapshot().result(5)
        assert send(backend, "REQUEST_GUIDE_NEXT").disposition == "REJECTED"
        assert readers[0].reads == count
        backend.reset_exercise().result(5)
        fresh = backend.get_snapshot().result(5)
        assert fresh.stream_id != old.stream_id and fresh.active_task.active_task_id != old.active_task.active_task_id
        assert backend.submit(make_command("REQUEST_VERIFICATION", old.active_task.active_task_id)).result(5).disposition == "REJECTED"


def test_old_view_and_old_guidance_session_rejected(tmp_path):
    with harness(tmp_path) as (backend, readers):
        old = backend.get_snapshot().result(5)
        view = ViewRef(backend_instance_id=old.backend_instance_id, stream_id=old.stream_id, revision=old.revision)
        readers[0].evidence = replace(readers[0].evidence, values=(120, 80, 110, 200))
        command = make_command("REQUEST_VERIFICATION", old.active_task.active_task_id, view=view)
        assert backend.submit(command).result(5).reason_code == "STALE_VIEW"
        send(backend, "REQUEST_GUIDE_NEXT")
        first = backend.get_snapshot().result(5).guidance_sessions[0]
        send(backend, "REQUEST_GUIDE_NEXT")
        receipt = send(backend, "REQUEST_STOP_GUIDANCE", {"guidance_session_id": first.session_id, "observed_session_revision": first.session_revision})
        assert receipt.reason_code == "GUIDANCE_SESSION_MISMATCH"


def test_repeated_request_is_idempotent_and_unsupported_scope_refused(tmp_path):
    with harness(tmp_path) as (backend, readers):
        snapshot = backend.get_snapshot().result(5)
        command = make_command("REQUEST_GUIDE_NEXT", snapshot.active_task.active_task_id)
        first = backend.submit(command).result(5)
        session = backend.get_snapshot().result(5).guidance_sessions[0].session_id
        assert backend.submit(command).result(5) == first
        assert backend.get_snapshot().result(5).guidance_sessions[0].session_id == session
        assert backend.submit(make_command("CREATE_TASK_INTENT", payload={"goal_text": "任意新任务"})).result(5).disposition == "UNSUPPORTED"


def test_stop_guidance_survives_read_failure_but_does_not_stop_reading(tmp_path):
    with harness(tmp_path) as (backend, readers):
        send(backend, "REQUEST_GUIDE_NEXT")
        session = backend.get_snapshot().result(5).guidance_sessions[0]
        readers[0].error = ReadFailure("TARGET_INACTIVE", "未激活")
        send(backend, "REQUEST_STOP_GUIDANCE", {"guidance_session_id": session.session_id, "observed_session_revision": session.session_revision})
        assert backend.get_snapshot().result(5).guidance_sessions[0].state_fact.value == "STOPPED"
        readers[0].error = None
        assert backend.get_snapshot().result(5).context


def test_old_rule_answer_is_not_attached_to_new_evidence(tmp_path):
    with harness(tmp_path) as (backend, readers):
        send(backend, "ASK_QUESTION", {"text": "为什么合计不对？"})
        assert any(g.current_step_id is None for g in backend.get_snapshot().result(5).guidance)
        readers[0].evidence = replace(readers[0].evidence, values=(120, 80, 110, 200))
        assert not any(g.current_step_id is None for g in backend.get_snapshot().result(5).guidance)
