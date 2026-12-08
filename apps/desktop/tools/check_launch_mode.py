"""Exercise the actual app entry point with an owned, self-closing Qt window."""
import argparse
import json
import runpy
from pathlib import Path
import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from followme_ui import app as application


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("demo", "production"), required=True)
    parser.add_argument("--via-launcher", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    out = root / "evidence" / "launch-modes"
    out.mkdir(parents=True, exist_ok=True)
    record = {"requested_mode": args.mode, "entry_point": "tools/start_desktop.py" if args.via_launcher else "followme_ui.app.main", "completed": False}
    original_build = application.build_desktop
    def build(*positional, **keywords):
        desktop = original_build(*positional, **keywords)
        attempts = []
        def inspect():
            state = desktop.presenter.state()
            expected_badge = "DEMO 演示" if args.mode == "demo" else "正式后端未接入"
            if (state.snapshot is None or desktop.main.mode_badge.text() != expected_badge) and len(attempts) < 30:
                attempts.append(1)
                QTimer.singleShot(50, inspect)
                return
            try:
                snapshot = state.snapshot
                assert snapshot is not None
                if args.mode == "demo":
                    assert snapshot.mode == "DEMO" and snapshot.context and snapshot.demo_notice
                    assert all(o.source_status == "DEMO" for o in snapshot.context)
                    assert desktop.main.mode_badge.text() == "DEMO 演示"
                else:
                    assert snapshot.mode == "PRODUCTION" and snapshot.delivery.state == "UNAVAILABLE"
                    assert not snapshot.context and not snapshot.task_catalog.tasks and snapshot.demo_notice is None
                    assert not any(i.available for i in snapshot.available_intents)
                assert "pythoncom" not in sys.modules and "win32com.client" not in sys.modules
                record.update(completed=True, observed_mode=snapshot.mode, delivery=snapshot.delivery.state,
                              task_count=len(snapshot.task_catalog.tasks), context_count=len(snapshot.context),
                              python_com_modules_loaded=False, qt_platform=QApplication.instance().platformName())
            except Exception as error:
                record["error"] = type(error).__name__
                record["error_detail"] = str(error)
            finally:
                desktop.main.close()
                QApplication.instance().quit()
        QTimer.singleShot(100, inspect)
        return desktop
    application.build_desktop = build
    if args.via_launcher:
        previous_args = sys.argv
        try:
            sys.argv = [str(root/"tools/start_desktop.py"), "--backend", args.mode, "--no-floating"]
            try:
                runpy.run_path(sys.argv[0], run_name="__main__")
            except SystemExit as exit_result:
                result = exit_result.code
        finally:
            sys.argv = previous_args
    else:
        result = application.main(["--backend", args.mode, "--no-floating"])
    record["entry_exit_code"] = result
    label = args.mode + ("-launcher" if args.via_launcher else "")
    (out / f"{label}.json").write_text(json.dumps(record, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps(record, ensure_ascii=False))
    return 0 if record["completed"] and result == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
