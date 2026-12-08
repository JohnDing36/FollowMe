"""Scenario A (family expense) interactive entry: normal main window, zero MaaS.

The user enters the goal, selects the workbook and authorizes observation. This
entry only opens an independent copy in the worker and shows the normal UI; it
does not auto-fill, auto-start, hint, guide, or send any model request.
"""
import argparse
import os
import shutil
import sys
import time
from pathlib import Path
from PySide6.QtWidgets import QApplication
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "vendor/baseline/FollowMe/src"), str(ROOT / "tools")]
from followme_ui.application.runtime import console_python, require_local_source
from followme_ui.application.task_client import LocalTaskClient
from followme_ui.local_setup import TaskSetupWindow

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", default=str(Path(os.environ.get("TEMP", ".")) /
        "followme-e19r1-acceptance" / "A-家庭开支-空白.xlsx"))
    parser.add_argument("--sheet", default="家庭开支")
    args = parser.parse_args()
    require_local_source(ROOT)
    source = Path(args.source)
    if not source.is_file():
        raise SystemExit("missing source: " + str(source))
    stamp = time.strftime("%Y%m%d-%H%M%S")
    copy = source.with_name(source.stem + "-scenarioA-" + stamp + ".xlsx")
    shutil.copy2(source, copy)
    client = LocalTaskClient(console_python(), ROOT, None, worker_args=[
        "--replay-analyze", "--replay-scenario", "family", "--replay-workbook", str(copy),
        "--replay-sheet", args.sheet])
    qt = QApplication([])
    window = TaskSetupWindow(client, ROOT)
    window.setWindowTitle("FollowMe 场景A · 家庭开支（测试回放，无真实模型）")
    window.show(); window.show_floating()
    def cleanup():
        try: client.close()
        except Exception: pass
    qt.aboutToQuit.connect(cleanup)
    return qt.exec()

if __name__ == "__main__":
    raise SystemExit(main())
