"""Natural-language task intent. Users give a goal; technical scope is derived."""
from dataclasses import dataclass
from pathlib import Path

DEFAULT_AREA = "A1:J20"


def _column_name(column):
    name = ""
    while column:
        column, remainder = divmod(column - 1, 26)
        name = chr(65 + remainder) + name
    return name


def default_area(rows=20, columns=10):
    return f"A1:{_column_name(columns)}{rows}"


@dataclass(frozen=True)
class TaskIntent:
    goal: str
    workbook: str
    sheet: str
    area: str
    requirements: str
    expected: str

    @classmethod
    def from_goal(cls, *, goal, workbook, sheet=None, area=None):
        if type(goal) is not str or not 1 <= len(goal.strip()) <= 2000:
            raise ValueError("请用一句话描述想完成的工作")
        if type(workbook) is not str or not workbook.strip():
            raise ValueError("请先选择要跟随的 Excel 工作簿")
        path = Path(workbook)
        if not path.is_absolute() or path.suffix.lower() != ".xlsx":
            raise ValueError("工作簿须为已打开的本地 .xlsx 文件")
        sheet_name = sheet.strip() if type(sheet) is str else ""
        if sheet_name and not 1 <= len(sheet_name) <= 31:
            raise ValueError("工作表名称无效")
        chosen_area = area.strip() if type(area) is str and area.strip() else default_area()
        if len(chosen_area) > 40 or ":" not in chosen_area:
            raise ValueError("观察范围无效")
        return cls(goal.strip(), str(path), sheet_name, chosen_area, "", "")

    def with_sheet(self, sheet):
        if type(sheet) is not str or not 1 <= len(sheet.strip()) <= 31:
            raise ValueError("工作表名称无效")
        return TaskIntent(self.goal, self.workbook, sheet.strip(), self.area,
                          self.requirements, self.expected)

    def acceptance(self):
        return [
            dict(key="goal", text=self.goal, status="pending",
                 note="由目标与实际观察共同判断，不因保存或关闭自动完成"),
            dict(key="errors", text="观察范围内不残留已证实错误", status="pending",
                 note="未再报告不等于已解决"),
        ]

    def view(self):
        return dict(goal=self.goal, workbook=self.workbook, sheet=self.sheet, range=self.area,
                    requirements=self.requirements, expected=self.expected,
                    acceptance=self.acceptance(), understood=False)


def plan_from_intent(intent):
    scope = f"{intent.sheet}!{intent.area}" if intent.sheet else intent.area
    return dict(
        goal=intent.goal,
        scope=scope,
        constraints=["用户自行操作 Excel，系统不代点击、不输入、不改表、不保存"],
        progress=[],
        dependencies=[],
        evidence=[],
        issues=[],
        uncertainties=["自然语言目标尚未由真实模型解析；当前为本地初步理解"],
        acceptance=intent.acceptance(),
    )