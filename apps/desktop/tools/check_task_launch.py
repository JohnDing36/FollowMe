"""Author-only native startup probe; actual task entry, no Excel/model calls."""
import argparse
import json
from pathlib import Path
import runpy
import sys
from time import monotonic

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
import followme_ui.local_setup as setup
from followme_ui.application.runtime import console_python, require_local_source

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", default="e7r1-native-task")
    parser.add_argument("--inject-close-failure", action="store_true",
                        help="Lose the close acknowledgement after the owned worker exits")
    args = parser.parse_args()
    if not args.run_id.replace("-", "").isalnum():
        raise ValueError("Invalid run id")
    require_local_source(ROOT)
    output = ROOT/"evidence"/args.run_id
    output.mkdir(parents=True, exist_ok=False)
    record = dict(author_execution=True, entry="tools/start_local_task.py", interpreter=sys.executable,
                  expected_worker=str(console_python()), model_calls=0, excel_reads=0, completed=False,
                  injected_lost_close_ack=args.inject_close_failure)
    original = setup.TaskSetupWindow
    windows, processes = [], []
    class ProbeWindow(original):
        def __init__(self, client, root):
            super().__init__(client, root)
            windows.append(self)
            self._probe_started = monotonic()
            self._probe_timer = QTimer(self)
            self._probe_timer.timeout.connect(self.inspect)
            self._probe_timer.start(50)
            QTimer.singleShot(15000, self.abort_probe)

        def abort_probe(self):
            if not record.get("probe_finished"):
                record["error"] = "Task startup timed out"
                QApplication.instance().quit()

        def inspect(self):
            if self._busy:
                return
            self._probe_timer.stop()
            process = self.client._transport._process
            if process is not None:
                processes.append(process)
            record.update(qt_platform=QApplication.instance().platformName(),
                          source=str(Path(setup.__file__).resolve()),
                          worker_python=self.client._transport.python,
                          initial_state=self._state, window_visible=self.isVisible(),
                          gui_privileged_modules=sorted({"followme", "followme_local", "pythoncom", "win32com"}.intersection(sys.modules)))
            record["ready"] = (record["qt_platform"] == "windows" and self.isVisible()
                               and self._state.get("state") == "NO_TASK"
                               and not self._state.get("excel_allowed")
                               and not self._state.get("cloud_allowed")
                               and record["worker_python"] == record["expected_worker"]
                               and not record["gui_privileged_modules"])
            if args.inject_close_failure:
                real_close = self.client._transport.close
                def lose_ack():
                    real_close()
                    raise RuntimeError("Author FI: lost cleanup acknowledgement")
                self.client._transport.close = lose_ack
                QTimer.singleShot(25, self.inspect_failure)
            self.close()

        def inspect_failure(self):
            if not self._close_error:
                QTimer.singleShot(25, self.inspect_failure)
                return
            record["failure_visible_before_ack"] = (self.isVisible() and not self._closed
                and "CLEANUP_UNCONFIRMED" in self.status.text()
                and all(not button.isEnabled() for button in self.buttons.values()))
            record["probe_finished"] = True
            self.close()  # Explicitly acknowledge window exit; no retry.

    setup.TaskSetupWindow = ProbeWindow
    previous_args = sys.argv
    try:
        sys.argv = [str(ROOT/"tools/start_local_task.py")]
        try:
            runpy.run_path(sys.argv[0], run_name="__main__")
        except SystemExit as result:
            record["entry_exit_code"] = result.code
        record["close_confirmed"] = len(windows) == 1 and windows[0]._closed and not windows[0]._close_error
        record["close_error"] = windows[0]._close_error if windows else None
        record["owned_worker_exited"] = len(processes) == 1 and processes[0].poll() == 0
        expected_close = (record.get("failure_visible_before_ack")
                          and not record["close_confirmed"]
                          and record["close_error"] == "CLEANUP_UNCONFIRMED"
                          and record.get("entry_exit_code") == 2) if args.inject_close_failure else (
                          record["close_confirmed"] and record.get("entry_exit_code") == 0)
        record["completed"] = bool(record.get("ready") and record["owned_worker_exited"] and expected_close)
    finally:
        sys.argv = previous_args
        setup.TaskSetupWindow = original
        (output/"result.json").write_text(json.dumps(record, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    if sys.stdout is not None:
        print(json.dumps(record))
    return 0 if record["completed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
