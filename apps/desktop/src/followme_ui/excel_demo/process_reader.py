"""Bounded JSON transport to a dedicated COM process; GUI never imports COM."""
from pathlib import Path
from queue import Empty, Queue
import json
import subprocess
from threading import Thread
from uuid import uuid4

from .protocol import ReadFailure, parse_evidence


class ProcessReader:
    def __init__(self, workbook, sheet, reader_python, *, timeout=3.0, worker_path=None):
        self.workbook, self.sheet = str(Path(workbook).resolve()), sheet
        self.python = str(reader_python)
        self.worker = Path(worker_path) if worker_path else Path(__file__).resolve().parents[3] / "tools" / "excel_reader_worker.py"
        self.timeout = timeout
        self._process = None
        self._queue = Queue(maxsize=8)
        self._closed = False
        self.forced_stop = False
        self.cleanup_uncertain = False
        self._termination_complete = False
        self._cleanup_errors = set()

    def _start(self):
        if self._closed:
            raise ReadFailure("READING_STOPPED", "读取已经停止；重启演示后才能重新连接。")
        if self._process is not None:
            return
        if not Path(self.python).is_file() or not self.worker.is_file():
            raise ReadFailure("READER_MISSING", "Excel 读取环境或读取程序不存在。")
        self._process = subprocess.Popen(
            [self.python, "-I", "-B", str(self.worker), "--workbook", self.workbook, "--sheet", self.sheet],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            encoding="utf-8", errors="strict", bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        process = self._process
        responses = self._queue
        def receive():
            try:
                while True:
                    line = process.stdout.readline(16385)
                    if not line:
                        break
                    responses.put_nowait(line)
                    if len(line) > 16384:
                        break
            except Exception:
                pass
            finally:
                try:
                    responses.put_nowait(None)
                except Exception:
                    pass
        self._receiver = Thread(target=receive, name="followme-excel-responses", daemon=True)
        self._receiver.start()

    def _exchange(self, op):
        self._start()
        request_id = str(uuid4())
        try:
            self._process.stdin.write(json.dumps({"op": op, "request_id": request_id}) + "\n")
            self._process.stdin.flush()
            line = self._queue.get(timeout=self.timeout)
            if line is None or len(line) > 16384:
                raise ValueError()
            response = json.loads(line)
            if type(response) is not dict or response.get("request_id") != request_id or type(response.get("ok")) is not bool:
                raise ValueError()
            return response
        except Empty:
            confirmed = self._terminate()
            message = ("Excel 暂未响应，读取进程已停止；没有使用旧结果，请重新开始练习。" if confirmed else
                       "Excel 暂未响应，已禁止新读取；读取进程退出未确认，请退出演示后检查 Excel。")
            raise ReadFailure("READER_TIMEOUT", message) from None
        except (OSError, ValueError, UnicodeError):
            self._terminate()
            raise ReadFailure("READER_DISCONNECTED", "读取进程连接中断，旧结果已停用，请重新启动演示。") from None

    def read(self):
        response = self._exchange("READ")
        if not response["ok"]:
            code, message = response.get("code"), response.get("message")
            if type(code) is not str or len(code) > 80 or type(message) is not str or not 1 <= len(message) <= 1000:
                self._terminate()
                raise ReadFailure("INVALID_EVIDENCE", "读取失败响应格式无效。")
            raise ReadFailure(code, message)
        try:
            return parse_evidence(response.get("evidence"), self.workbook, self.sheet)
        except ReadFailure:
            self._terminate()
            raise

    def _terminate(self):
        # Fence first, preserve the original read error, and never block closing
        # stdout while a live receiver may own its IO lock. Cleanup uncertainty
        # is monotonic and never becomes a successful cleanup assertion.
        self._closed = True
        process = self._process
        if process is None:
            self._termination_complete = True
            return not self.cleanup_uncertain
        try:
            exited = process.poll() is not None
        except Exception:
            self._cleanup_errors.add("poll")
            exited = False
        if not exited:
            self.forced_stop = True
            try:
                process.kill()
            except Exception:
                self._cleanup_errors.add("kill")
        try:
            process.wait(timeout=2)
            exited = True
        except Exception:
            self._cleanup_errors.add("wait")
            exited = False
        if exited:
            for name in ("stdin", "stdout"):
                try:
                    stream = getattr(process, name, None)
                    if stream is not None:
                        stream.close()
                except Exception:
                    self._cleanup_errors.add(name)
            try:
                receiver = getattr(self, "_receiver", None)
                if receiver is not None:
                    receiver.join(timeout=.2)
                    if receiver.is_alive():
                        self._cleanup_errors.add("receiver")
            except Exception:
                self._cleanup_errors.add("receiver")
        self._termination_complete = exited and not self._cleanup_errors
        if not self._termination_complete:
            self.cleanup_uncertain = True
        return self._termination_complete and not self.cleanup_uncertain

    def close(self):
        if self._closed:
            if not self._termination_complete:
                self._terminate()
            if self.cleanup_uncertain:
                raise ReadFailure("CLEANUP_UNCONFIRMED", "已禁止新读取，正常释放仍未确认；没有关闭或保存 Excel 文件。")
            return
        if self._process is not None:
            try:
                response = self._exchange("CLOSE")
                if not response.get("ok") or response.get("closed") is not True:
                    raise ValueError()
                self._process.wait(timeout=2)
            except Exception:
                self.cleanup_uncertain = True
                self._terminate()
                raise ReadFailure("CLEANUP_UNCONFIRMED", "读取已停止，正常释放未能确认；未关闭或保存 Excel 文件。") from None
        if not self._terminate():
            raise ReadFailure("CLEANUP_UNCONFIRMED", "已禁止新读取，正常释放未能确认；未关闭或保存 Excel 文件。")
