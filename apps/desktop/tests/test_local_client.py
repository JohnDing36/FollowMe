import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest
from followme_shared import task_wire
from followme_ui.application.task_client import TaskTransport
from followme_ui.excel_demo.protocol import ReadFailure


ROOT = Path(__file__).resolve().parents[1]


def test_private_pipe_reassembles_read_larger_than_the_receiver_queue(tmp_path):
    script = tmp_path / "large_read_worker.py"
    text = '汉字"😀' + chr(92)
    repeats = 960_000
    script.write_text(f'''
import sys
from types import SimpleNamespace

sys.path.insert(0, {str(ROOT / "tools")!r})
import local_authority_worker as worker

def dispatch(service, op, params, *, on_preview=None):
    if op == "READ":
        if on_preview is not None:
            on_preview({{"address": "A1", "value": "已核验"}})
        return {{"text": {text!r} * {repeats}}}
    if op == "STATE":
        return {{"state": "ACTIVE"}}
    if op == "CLOSE":
        return {{"state": "CLOSED", "reader_cleanup": "CONFIRMED"}}
    raise AssertionError(op)

worker.dispatch = dispatch
sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")
worker.serve(SimpleNamespace(close=lambda: None), sys.stdin, sys.stdout)
''', encoding="utf-8")
    client = TaskTransport(sys.executable, tmp_path)
    client.worker = script
    try:
        previews = []
        assert client.request("READ", {"known_collection": 1}, on_preview=previews.append) == {"text": text * repeats}
        assert previews == [{"address": "A1", "value": "已核验"}]
        assert client.request("STATE") == {"state": "ACTIVE"}
    finally:
        client.close()


@pytest.mark.parametrize("fault", ["truncated", "duplicate", "wrong_request", "corrupt", "wrong_operation"])
def test_failed_read_chunks_never_release_a_partial_result(tmp_path, monkeypatch, fault):
    monkeypatch.setattr(task_wire, "READ_CHUNK_BYTES", 32)
    client = TaskTransport(sys.executable, tmp_path)
    stopped = []
    monkeypatch.setattr(client, "_start", lambda: None)
    monkeypatch.setattr(client, "_terminate", lambda: stopped.append(True))

    def write_request(line):
        request_id = json.loads(line)["request_id"]
        encoded = json.dumps({"request_id": request_id, "ok": True, "payload": {"text": "长文本"}}).encode()
        frames = [json.loads(chunk) for chunk in task_wire.encode_read_chunks(encoded, request_id)]
        if fault == "truncated":
            frames = frames[:1] + [None]
        elif fault == "duplicate":
            frames[1] = frames[0]
        elif fault == "wrong_request":
            frames[1]["request_id"] = "other-request"
        elif fault == "corrupt":
            frames[1]["read_chunk"]["data"] = "!"
        for frame in frames:
            client._queue.put_nowait(json.dumps(frame) + "\n" if frame is not None else None)

    client._process = SimpleNamespace(stdin=SimpleNamespace(write=write_request, flush=lambda: None))
    with pytest.raises(ReadFailure) as failure:
        client.request("STATE" if fault == "wrong_operation" else "READ")
    assert failure.value.code == "LOCAL_SERVICE_UNAVAILABLE" and stopped == [True]


def test_real_authority_process_starts_without_reading_excel_and_requires_confirmation(tmp_path):
    client = TaskTransport(sys.executable, ROOT)
    try:
        assert client.request("STATE")["state"] == "NO_TASK"
        with pytest.raises(ValueError, match="确认"):
            client.request("READ")
        fields = dict(goal="核对合计", requirements="包含全部行", expected="总计正确",
                      workbook=str(tmp_path / "sample.xlsx"), sheet="S", area="A1:B2", result="B2", persist=False)
        pending = client.request("PROPOSE", fields)
        assert not pending["excel_allowed"] and pending["snapshot_count"] == 0
        confirmed = client.request("CONFIRM", {"token": pending["draft"]["token"]})
        assert confirmed["state"] == "ACTIVE" and confirmed["snapshot_count"] == 0
        assert not confirmed["cloud_allowed"] and not confirmed["screen_active"]
        assert client.request("PAUSE")["state"] == "PAUSED"
        with pytest.raises(ValueError):
            client.request("READ")
        assert client.request("RESUME")["state"] == "ACTIVE"
        assert client.request("REVOKE")["state"] == "REVOKED"
        with pytest.raises(ValueError):
            client.request("RESUME")
        pid = client._process
    finally:
        client.close()
    assert pid.poll() == 0


def test_model_cannot_invoke_arbitrary_authority_operation():
    client = TaskTransport(sys.executable, ROOT)
    try:
        for op, params in (("EXEC", {"code": "read all"}), ("CONFIRM", {"token": "made-up"}), ("STATE", {"cloud": True})):
            with pytest.raises(ValueError):
                client.request(op, params)
        assert client.request("STATE")["state"] == "NO_TASK"
    finally:
        client.close()


@pytest.mark.parametrize("uncertain", [False, True])
def test_close_before_worker_start_never_spawns_and_preserves_uncertainty(monkeypatch, uncertain):
    from followme_ui.excel_demo.protocol import ReadFailure
    import followme_ui.application.task_client as module
    def unexpected_spawn(*args, **kwargs):
        raise AssertionError("Closing an unused transport must not start a worker")
    monkeypatch.setattr(module.subprocess, "Popen", unexpected_spawn)
    client = TaskTransport(sys.executable, ROOT)
    client.cleanup_uncertain = uncertain
    for _ in range(2):
        if uncertain:
            with pytest.raises(ReadFailure, match="释放"):
                client.close()
        else:
            client.close()
    assert client._process is None and client._closed
    assert client._termination_complete and client.cleanup_uncertain == uncertain
    assert not client.forced_stop
