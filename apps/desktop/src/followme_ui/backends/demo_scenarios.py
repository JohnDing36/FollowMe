"""Finite synthetic scenes. No spreadsheet parser, files, sensing or formula eval."""
from __future__ import annotations

from concurrent.futures import Future
from dataclasses import dataclass, field
from typing import Literal, Protocol

from ..application.dto import GuidanceView, new_id

Scene = Literal[
    "RESET_DEMO",
    "NEW_EVIDENCE", "RISK_UPGRADE", "STOP_DELAYED", "STOP_STALL",
    "ORIGINAL", "SUM_CORRECT", "ALTERNATIVE_CORRECT", "SCREEN_DENIED", "EXCEL_DENIED",
    "RESTORE_PERMISSIONS", "DISCONNECT", "RECONNECT", "FREEZE", "RESTORE_FRESHNESS", "REVOKE_STALL",
]
SCENES = (
    "RESET_DEMO",
    "NEW_EVIDENCE", "RISK_UPGRADE", "STOP_DELAYED", "STOP_STALL",
    "ORIGINAL", "SUM_CORRECT", "ALTERNATIVE_CORRECT", "SCREEN_DENIED", "EXCEL_DENIED",
    "RESTORE_PERMISSIONS", "DISCONNECT", "RECONNECT", "FREEZE", "RESTORE_FRESHNESS", "REVOKE_STALL",
)


class DemoScenarioControlPort(Protocol):
    def apply(self, scene: Scene, task_id: str | None = None) -> Future[None]: ...
    def pulse(self) -> Future[None]: ...


@dataclass
class DemoTask:
    task_id: str
    goal: str
    sheet: str
    amounts: tuple[int, int, int]
    session_id: str | None = None
    session_revision: int = 0
    session_state: str = "IDLE"
    end_reason: str | None = None
    occurrence_id: str = field(default_factory=new_id)
    evidence_revision: int = 1
    notice_id: str = field(default_factory=new_id)
    dismissed_revision: int | None = None
    handled_revision: int | None = None
    severity: str = "WARNING"
    fixture: str = "ORIGINAL"
    status: str = "in_progress"
    end_outcome: str | None = None
    current_step: int = 0
    reported: bool = False
    needs_reverification: bool = False
    verification_status: str = "NOT_REQUESTED"
    verification_id: str = "not-requested"
    verification_generation: int = 0
    verification_summary: str = "还没有核验。完成操作后，我会重新检查。"
    permission_version: int = 1
    task_version: int = 1
    permissions: dict[str, bool] = field(default_factory=lambda: {
        "SCREEN": True, "EXCEL_INTERFACE": True, "CLOUD_TRANSFER": False, "PROJECT_MEMORY": False,
    })
    revoke: dict[str, str] = field(default_factory=dict)
    guidance_mode: str = "DYNAMIC_GOAL"
    small_goal: str = "检查合计范围，确认结果覆盖每一项"
    answers: list[GuidanceView] = field(default_factory=list)

    @property
    def correct(self) -> bool:
        return self.fixture in ("SUM_CORRECT", "ALTERNATIVE_CORRECT")

    @property
    def total(self) -> int:
        return sum(self.amounts) if self.correct else sum(self.amounts[:2])

    @property
    def formula(self) -> str:
        return {
            "ORIGINAL": "=SUM(B2:B3)",
            "SUM_CORRECT": "=SUM(B2:B4)",
            "ALTERNATIVE_CORRECT": "=B2+B3+B4",
        }[self.fixture]


STEP_TEXT = (
    ("找到合计单元格 B5", "在合成工作现场中定位 B5，留意当前显示的合计和公式范围。", "选中 B5，查看公式引用。"),
    ("核对三项数据的覆盖范围", "逐项对照 B2、B3、B4。当前 SUM(B2:B3) 漏掉 B4，合计会少计最后一项。", "确认每项数据都被计入。"),
    ("按你的习惯修正，再核验", "SUM(B2:B4) 或 B2+B3+B4 都可以。请用下方演示控制台模拟你亲手改表，再请求核验。", "模拟修改现场后，点击重新核验。"),
)


def answer_for(question: str) -> str:
    if any(word in question for word in ("授权", "权限", "同意", "撤权")):
        return "这段文字只作为提问，不会授权或撤权。请在权限卡片逐项打开流程；本原型演示的全部是模拟状态。"
    if any(word in question for word in ("完成", "做完", "成功")):
        return "你报告完成后，我仍会重新核验模拟现场。核验通过与任务结束是两个步骤，单击或说“完成”不会使任务自动完成。"
    if any(word in question.upper() for word in ("SUM", "相加", "不同", "另一", "换个")):
        return "两种路径都可以：=SUM(B2:B4) 和 =B2+B3+B4 都覆盖三项数据。我会检查结果与覆盖范围，不强迫你换成指定写法。"
    if any(word in question for word in ("为什么", "原因", "200", "300", "漏")):
        return "演示中的 B5 只合计了 B2:B3。B4 也应计入，所以原合计少了一项。销售示例中是 120+80+100=300，当前是 200。"
    return "这是预设 DEMO 答复，尚未连接真实 AI。我可以演示如何定位合计、检查覆盖范围、尊重不同写法并重新核验；你可以问“为什么漏了一项？”或“逐项相加可以吗？”"
