"""Plain-data client for the owned local authority; never imports COM/core."""
from pathlib import Path
from queue import Empty, Full
import json
import subprocess
from threading import Thread
from time import monotonic
from uuid import uuid4

from followme_shared.task_wire import FRAME_LIMIT, decode_read_chunks
from .port import SerialDelivery
from ..excel_demo.process_reader import ProcessReader
from ..excel_demo.protocol import ReadFailure


class TaskTransport(ProcessReader):
    def __init__(self, reader_python, root, model_config=None, worker_args=None):
        self.root = Path(root)
        self.model_config = str(model_config) if model_config else None
        self.worker_args = list(worker_args or [])
        # Allow one bounded window for the Excel reads and any response chunks.
        super().__init__("unused.xlsx", "unused", reader_python, timeout=60,
                         worker_path=self.root / "tools/local_authority_worker.py")

    def _start(self):
        if self._closed:
            raise ReadFailure("READING_STOPPED", "本地任务进程已停止，请重新启动")
        if self._process is not None:
            return
        command=[self.python, "-I", "-B", str(self.worker), "--evidence-root", str(self.root / ".followme-local/evidence")]
        if self.model_config:
            command += ["--model-config",self.model_config]
        command += self.worker_args
        self._process = subprocess.Popen(command,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            encoding="utf-8", errors="strict", bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        process, queue = self._process, self._queue

        def enqueue(line):
            while not self._closed:
                try:
                    queue.put(line, timeout=0.05)
                    return True
                except Full:
                    pass
            return False

        def receive():
            try:
                while not self._closed:
                    line = process.stdout.readline(FRAME_LIMIT + 1)
                    if not line or not enqueue(line) or len(line) > FRAME_LIMIT:
                        break
            except Exception:
                pass
            finally:
                enqueue(None)
        self._receiver = Thread(target=receive, name="followme-local-responses", daemon=True)
        self._receiver.start()

    def request(self, op, params=None, *, on_preview=None):
        self._start()
        rid = str(uuid4())
        body = json.dumps({"request_id": rid, "op": op, "params": params or {}}, ensure_ascii=False)
        if len(body.encode("utf-8")) > 32768:
            raise ValueError("任务请求过长")
        try:
            self._process.stdin.write(body+"\n")
            self._process.stdin.flush()
            deadline = monotonic() + self.timeout

            def read_frame():
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise Empty()
                line = self._queue.get(timeout=remaining)
                if line is None or not line.endswith("\n") or len(line.encode("utf-8")) > FRAME_LIMIT:
                    raise ValueError()
                frame = json.loads(line)
                if type(frame) is not dict or frame.get("request_id") != rid:
                    raise ValueError()
                return frame

            result = read_frame()
            if "read_preview" in result:
                if op != "READ" or not params or "known_collection" not in params:
                    raise ValueError()
                preview = result["read_preview"]
                if set(result) != {"request_id", "read_preview"} or type(preview) is not dict:
                    raise ValueError()
                if on_preview is not None:
                    on_preview(preview)
                result = read_frame()
            if "read_chunk" in result:
                if op != "READ":
                    raise ValueError()
                result = decode_read_chunks(result, read_frame)
                if type(result) is not dict or result.get("ok") is not True:
                    raise ValueError()
            if type(result) is not dict or result.get("request_id") != rid or type(result.get("ok")) is not bool:
                raise ValueError()
        except (Empty, OSError, ValueError, UnicodeError):
            self._terminate()
            raise ReadFailure("LOCAL_SERVICE_UNAVAILABLE", "本地任务进程响应失败，旧数据不可继续使用，请重新启动") from None
        if not result["ok"]:
            message = result.get("message")
            if type(message) is not str or not message.strip() or len(message) > 1000:
                self._terminate()
                raise ReadFailure("LOCAL_SERVICE_UNAVAILABLE", "服务错误响应无法识别")
            code = result.get("code")
            if type(code) is not str or not 1 <= len(code) <= 64:
                code = "LOCAL_UNKNOWN"
            sent = result.get("request_sent")
            if (sent is not None and sent is not True and sent is not False
                    and sent != "UNKNOWN"):
                sent = "UNKNOWN"
            raise ReadFailure(code, message, request_sent=sent,
                              diagnostic=result.get("diagnostic"))
        if type(result.get("payload")) is not dict:
            self._terminate()
            raise ReadFailure("LOCAL_SERVICE_UNAVAILABLE", "服务返回格式无效")
        return result["payload"]

    def close(self):
        if self._closed:
            return super().close()
        if self._process is not None:
            try:
                closed = self.request("CLOSE")
                if closed.get("state") != "CLOSED" or closed.get("reader_cleanup") != "CONFIRMED":
                    raise ValueError()
                # Replay owns an Excel instance and confirms its exit before
                # the worker can finish. The worker has its own bounded cleanup.
                timeout = 10 if "--replay-workbook" in self.worker_args else 2
                if self._process.wait(timeout=timeout) != 0:
                    raise ValueError()
            except Exception:
                self.cleanup_uncertain = True
                self._terminate()
                raise ReadFailure("CLEANUP_UNCONFIRMED", "本地任务进程停止未能正常确认") from None
        if not self._terminate():
            raise ReadFailure("CLEANUP_UNCONFIRMED", "本地任务进程释放未确认")


class LocalTaskClient(SerialDelivery):
    def __init__(self, reader_python, root, model_config=None, worker_args=None):
        super().__init__()
        self._transport = TaskTransport(reader_python, root, model_config, worker_args)

    def request(self, op, params=None):
        return self._schedule(lambda: self._transport.request(op, params))

    def read_with_preview(self, params, on_preview):
        return self._schedule(lambda: self._transport.request("READ", params, on_preview=on_preview))

    def close(self):
        return self._schedule(self._transport.close)
