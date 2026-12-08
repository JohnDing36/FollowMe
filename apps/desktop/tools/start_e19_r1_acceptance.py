"""E19-R1 real-model acceptance entry (test-only outer budget gate).

- Uses the NORMAL product UI, real LocalTaskClient, real worker, real connector and
  the EXISTING approved model config (~/.followme/server.env). No _CheckModel.
- A test-only worker flag installs a file-backed budget gate (limit 4) at the real
  send boundary. Normal Start-Local-Task is unchanged and has no such gate.
- `--new-batch` starts a fresh batch (old budget file preserved as .prev-<ts>).
"""
import os
import sys
import time
from pathlib import Path

from PySide6.QtWidgets import QApplication, QMessageBox

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "vendor/baseline/FollowMe/src")]
from followme_ui.application.runtime import console_python, require_local_source  # noqa: E402
from followme_ui.application.task_client import LocalTaskClient  # noqa: E402
from followme_ui.local_setup import TaskSetupWindow  # noqa: E402

BUDGET_LIMIT = 4


def main():
    require_local_source(ROOT)
    config = Path.home() / ".followme" / "server.env"
    if not config.is_file():
        app = QApplication([])
        QMessageBox.critical(None, "FollowMe E19-R1 验收",
                             "未找到现有获准模型配置，不能进行真实模型验收。")
        return 2
    budget_dir = Path(os.environ.get("TEMP", str(ROOT)))
    budget_file = budget_dir / "followme-e19r1-acceptance-budget.json"
    if "--new-batch" in sys.argv and budget_file.exists():
        budget_file.replace(budget_dir / ("followme-e19r1-acceptance-budget.prev-%d.json" % int(time.time())))
    app = QApplication([])
    QMessageBox.information(None, "FollowMe E19-R1 验收",
                            "真实模型验收，本批最多 %d 次请求尝试。\n"
                            "请先在 Excel 打开合成工作簿并激活，再开始任务；"
                            "失败即停止本批，不自动重试。" % BUDGET_LIMIT)
    worker = console_python()
    client = LocalTaskClient(worker, ROOT, config, worker_args=[
        "--acceptance-budget", str(BUDGET_LIMIT),
        "--acceptance-file", str(budget_file)])
    window = TaskSetupWindow(client, ROOT)
    window.setWindowTitle("FollowMe E19-R1 验收（真实模型，≤%d 次）" % BUDGET_LIMIT)
    window.show()
    window.show_floating()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())