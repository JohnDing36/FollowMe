"""Operator controls for this bounded exercise, never synthetic scene injection."""
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget

from ..presentation.components.common import button, label


class ResultRelay(QObject):
    finished = Signal(str)


class ExcelExercisePanel(QWidget):
    def __init__(self, backend):
        super().__init__()
        self._backend = backend
        self._relay = ResultRelay(self)
        layout = QVBoxLayout(self)
        layout.addWidget(label("本次只读范围", "heading"))
        layout.addWidget(label(f"{backend.workbook}\n{backend.sheet}!B2:B5"))
        layout.addWidget(label("先在 Excel 激活该文件和工作表。你亲手改表，FollowMe 只读；没有真实 AI。"))
        layout.addWidget(button("重新读取实际数据", lambda: self._run(backend.get_snapshot)))
        layout.addWidget(button("停止读取（保留 Excel）", lambda: self._run(backend.stop_reading)))
        layout.addWidget(button("重新开始练习（不改 Excel）", lambda: self._run(backend.reset_exercise)))
        self.status = label("重开练习仅重置任务、指导和核验记录，不修改工作簿。", "small")
        self._relay.finished.connect(self.status.setText, Qt.ConnectionType.QueuedConnection)
        layout.addWidget(self.status)

    def _run(self, operation):
        self.status.setText("正在处理，请查看最新现场和任务状态…")
        def completed(future):
            try:
                future.result()
                text = "请求已处理，请查看最新任务与读取状态；数据无效时不会显示核验通过。"
            except Exception:
                text = "处理未能确认，请停止后重新启动演示。"
            self._relay.finished.emit(text)
        operation().add_done_callback(completed)

    def render(self, state):
        if state.snapshot and state.snapshot.task_catalog.tasks:
            self.status.setText(state.snapshot.task_catalog.tasks[0].progress_text)
