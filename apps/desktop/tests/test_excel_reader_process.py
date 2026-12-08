from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import subprocess
from queue import Empty
from time import monotonic

import pytest

from followme_ui.excel_demo.process_reader import ProcessReader
from followme_ui.excel_demo.protocol import ReadFailure


def child(tmp_path, body):
    path = tmp_path / "fake_worker.py"
    path.write_text("import json,sys,time\n" + body, encoding="utf-8")
    return path


def test_actual_process_transport_returns_plain_evidence_and_shuts_down(tmp_path):
    raw = dict(workbook=str(tmp_path / "demo.xlsx"), sheet="销售明细", values=[120, 80, 100, 200],
               formula="=SUM(B2:B3)", has_formula=True, observed_at=datetime.now(timezone.utc).isoformat())
    body = "for line in sys.stdin:\n r=json.loads(line)\n if r['op']=='CLOSE':\n  print(json.dumps(dict(request_id=r['request_id'],ok=True,closed=True)),flush=True)\n  break\n print(json.dumps(dict(request_id=r['request_id'],ok=True,evidence=" + repr(raw) + ")),flush=True)\n"
    reader = ProcessReader(tmp_path / "demo.xlsx", "销售明细", sys.executable, worker_path=child(tmp_path, body))
    assert reader.read().values == (120, 80, 100, 200)
    process = reader._process
    reader.close()
    assert process.poll() == 0 and not reader.forced_stop
    with pytest.raises(ReadFailure):
        reader.read()


@pytest.mark.parametrize("body", ["time.sleep(20)\n", "print('not json',flush=True)\ntime.sleep(20)\n", "print('x'*20000,flush=True)\ntime.sleep(20)\n"])
def test_hung_or_malformed_worker_is_retired_without_waiting_for_excel(tmp_path, body):
    reader = ProcessReader(tmp_path / "demo.xlsx", "销售明细", sys.executable,
                           worker_path=child(tmp_path, body), timeout=0.3)
    started = monotonic()
    try:
        with pytest.raises(ReadFailure):
            reader.read()
        assert reader._process.poll() is not None
        assert monotonic() - started < 4
    finally:
        reader.close()


def test_foreign_request_id_never_accepted(tmp_path):
    body = "for line in sys.stdin:\n print(json.dumps(dict(request_id='foreign',ok=True)),flush=True)\n"
    reader = ProcessReader(tmp_path / "demo.xlsx", "销售明细", sys.executable, worker_path=child(tmp_path, body), timeout=1)
    try:
        with pytest.raises(ReadFailure, match="连接中断"):
            reader.read()
    finally:
        reader.close()


class BrokenPipe:
    def __init__(self, fail=False):
        self.fail, self.closes = fail, 0

    def write(self, value):
        pass

    def flush(self):
        pass

    def close(self):
        self.closes += 1
        if self.fail:
            raise OSError("injected close failure")


class BrokenProcess:
    def __init__(self, *, live=False, kill_fail=False, wait_fail=False, pipe_fail=False):
        self.live, self.kill_fail, self.wait_fail = live, kill_fail, wait_fail
        self.stdin, self.stdout = BrokenPipe(pipe_fail), BrokenPipe(pipe_fail)
        self.kills = 0

    def poll(self):
        return None if self.live else 0

    def kill(self):
        self.kills += 1
        if self.kill_fail:
            raise OSError("injected kill denial")
        self.live = False

    def wait(self, timeout):
        if self.wait_fail:
            raise subprocess.TimeoutExpired("owned reader", timeout)
        return 0


def test_termination_is_idempotent_and_does_not_close_live_receiver_pipe(tmp_path):
    reader = ProcessReader(tmp_path / "demo.xlsx", "销售明细", sys.executable)
    process = reader._process = BrokenProcess(live=True, kill_fail=True, wait_fail=True)
    assert reader._terminate() is False
    assert reader._terminate() is False
    assert reader._closed and reader.cleanup_uncertain
    assert process.stdin.closes == process.stdout.closes == 0
    with pytest.raises(ReadFailure) as stopped:
        reader.read()
    assert stopped.value.code == "READING_STOPPED"
    with pytest.raises(ReadFailure) as cleanup:
        reader.close()
    assert cleanup.value.code == "CLEANUP_UNCONFIRMED"


def test_pipe_cleanup_failures_are_recorded_without_skipping_other_pipe(tmp_path):
    reader = ProcessReader(tmp_path / "demo.xlsx", "销售明细", sys.executable)
    process = reader._process = BrokenProcess(pipe_fail=True)
    assert reader._terminate() is False
    assert reader._cleanup_errors == {"stdin", "stdout"}
    assert process.stdin.closes == process.stdout.closes == 1
    with pytest.raises(ReadFailure, match="释放仍未确认"):
        reader.close()


def test_read_timeout_keeps_primary_error_when_kill_and_wait_fail(tmp_path, monkeypatch):
    reader = ProcessReader(tmp_path / "demo.xlsx", "销售明细", sys.executable)
    reader._process = BrokenProcess(live=True, kill_fail=True, wait_fail=True)
    monkeypatch.setattr(reader._queue, "get", lambda **kwargs: (_ for _ in ()).throw(Empty()))
    with pytest.raises(ReadFailure) as fault:
        reader.read()
    assert fault.value.code == "READER_TIMEOUT"
    assert "退出未确认" in fault.value.message


def test_close_always_reports_cleanup_unconfirmed_on_unwind_failure(tmp_path, monkeypatch):
    reader = ProcessReader(tmp_path / "demo.xlsx", "销售明细", sys.executable)
    reader._process = BrokenProcess(live=True, kill_fail=True, wait_fail=True)
    monkeypatch.setattr(reader, "_exchange", lambda op: (_ for _ in ()).throw(ValueError("primary close failure")))
    with pytest.raises(ReadFailure) as fault:
        reader.close()
    assert fault.value.code == "CLEANUP_UNCONFIRMED"
