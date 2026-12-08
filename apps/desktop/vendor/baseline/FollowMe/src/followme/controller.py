from collections import OrderedDict
from dataclasses import asdict
from datetime import datetime, timezone
import time
from uuid import uuid4

from .models import SkipRead, State
from .task_coordinator import _check_timeout


def error_details(error):
    result = {"type": type(error).__name__, "message": str(error), "args": repr(error.args)}
    hresult = getattr(error, "hresult", None)
    if hresult is not None:
        result.update(hresult=hresult, hresult_hex=f"0x{hresult & 0xFFFFFFFF:08X}")
    return result


class Controller:
    def __init__(self, connection, output, cache_limit=64):
        if cache_limit < 1:
            raise ValueError("cache_limit must be positive")
        self.connection = connection
        self.output = output
        self.cache_limit = cache_limit
        self.cache = OrderedDict()
        self.state = State.IDLE
        self.session_id = str(uuid4())
        self.sequence = 0
        self.expected_name = None
        self.current_context = None
        self.stop_reason = None
        self.last_error = None
        self.cleanup_succeeded = None
        self._finished = False
        self.output_failed = False

    def emit(self, event, **fields):
        self.sequence += 1
        if self.output_failed:
            return
        try:
            self.output({
                "session_id": self.session_id, "sequence": self.sequence,
                "captured_at": datetime.now(timezone.utc).isoformat(),
                "event": event, "state": self.state.value, **fields,
            })
        except Exception as error:
            self.output_failed = True
            self.state = State.ERROR
            self.stop_reason = "output_error"
            self.last_error = error_details(error)
            self.current_context = None

    def fail(self, error):
        self.state = State.ERROR
        self.stop_reason = "error"
        self.last_error = error_details(error)
        self.current_context = None
        self.emit("Error", details=self.last_error)

    def start(self, expected_name):
        if self.state != State.IDLE:
            raise RuntimeError("Create a new Controller for each explicit manual start.")
        self.expected_name = expected_name
        try:
            self.connection.open(expected_name)
            self.connection.subscribe(self)
            self.state = State.LISTENING
            self.emit("Started", workbook_name=expected_name)
            self.capture("InitialSelection")
        except Exception as error:
            self.fail(error)
        if self.state == State.ERROR:
            self.finish()

    def capture(self, event, event_sheet=None, changed_target=None):
        if self.stop_reason is not None or self.state != State.LISTENING:
            return
        role = "changed_cell" if event == "SheetChange" else "current_selection"
        try:
            sheet_name, context = self.connection.read_context(event_sheet, changed_target)
            key = (sheet_name, context.address)
            seen = key in self.cache
            previous = self.cache.get(key)
            fields = {
                "context_role": role, "workbook_name": self.expected_name,
                "sheet_name": sheet_name, "context": asdict(context),
                "previous_value": previous.value if seen else None,
                "value_changed": context.value_signature() != previous.value_signature() if seen else None,
            }
            if role == "current_selection":
                self.current_context = context
            self.cache[key] = context
            self.cache.move_to_end(key)
            if len(self.cache) > self.cache_limit:
                self.cache.popitem(last=False)
            self.emit(event, **fields)
        except SkipRead as reason:
            if role == "current_selection":
                self.current_context = None
            self.emit("Skipped", source_event=event, context_role=role, reason=str(reason))
        except Exception as error:
            self.fail(error)

    def pause(self):
        if self.state == State.LISTENING and self.stop_reason is None:
            self.state = State.PAUSED
            self.current_context = None
            self.emit("ScopePaused")

    def resume(self):
        if self.state == State.PAUSED and self.stop_reason is None:
            self.state = State.LISTENING
            self.emit("ScopeResumed")
            self.capture("ScopeResume")

    def request_stop(self, reason):
        if self.stop_reason is None and self.state in (State.LISTENING, State.PAUSED):
            self.stop_reason = reason
            self.current_context = None
            self.emit("StopRequested", reason=reason)

    def finish(self):
        if self._finished:
            return
        self._finished = True
        try:
            self.connection.close()
            self.cleanup_succeeded = True
        except Exception as error:
            self.cleanup_succeeded = False
            self.fail(error)
        finally:
            self.cache.clear()
            self.current_context = None
        if self.state != State.ERROR:
            self.state = State.STOPPED
        self.emit("Stopped", reason=self.stop_reason, cleanup_succeeded=self.cleanup_succeeded)

    def run(self, expected_name, timeout=300):
        _check_timeout(timeout)
        if timeout is None or timeout <= 0:
            raise ValueError("timeout must be positive")
        try:
            self.start(expected_name)
            deadline = time.monotonic() + timeout
            while self.stop_reason is None and self.state in (State.LISTENING, State.PAUSED):
                if time.monotonic() >= deadline:
                    self.request_stop("timeout")
                    break
                if self.connection.pump():
                    self.request_stop("message_loop_quit")
                    break
                if self.stop_reason is None:
                    time.sleep(0.05)
        except KeyboardInterrupt:
            self.request_stop("ctrl_c")
        except Exception as error:
            self.fail(error)
        finally:
            self.finish()
        return 1 if self.state == State.ERROR else 0
