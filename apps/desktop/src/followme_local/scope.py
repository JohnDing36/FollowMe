"""Finite explicit A1 ranges. Never infer a broader scope from a task sentence."""
from dataclasses import dataclass
import re
from pathlib import Path
from uuid import uuid4

from followme.contracts import CellRef


def rectangle(workbook, sheet, address):
    if type(address) is not str or len(address) > 40:
        raise ValueError("请输入明确的单元格或矩形范围，例如 A1:D10")
    parts = address.strip().split(":")
    if len(parts) not in (1, 2):
        raise ValueError("只支持单一矩形范围")
    start = CellRef(workbook=workbook, sheet=sheet, address=parts[0])
    end = CellRef(workbook=workbook, sheet=sheet, address=parts[-1])
    def position(ref):
        letters, row = re.fullmatch(r"([A-Z]+)([0-9]+)", ref.address).groups()
        col = 0
        for char in letters:
            col = col*26 + ord(char)-64
        return col, int(row)
    left, top = position(start)
    right, bottom = position(end)
    if left > right or top > bottom or (right-left+1)*(bottom-top+1) > 200:
        raise ValueError("初始确认范围须为正向矩形且不超过200个唯一单元格")
    def column(n):
        out = ""
        while n:
            n, digit = divmod(n-1, 26)
            out = chr(65+digit)+out
        return out
    return tuple(CellRef(workbook=workbook, sheet=sheet, address=f"{column(c)}{r}")
                 for r in range(top, bottom+1) for c in range(left, right+1))


@dataclass(frozen=True)
class Draft:
    token: str
    goal: str
    requirements: str
    expected: str
    workbook: str
    sheet: str
    area: str
    cells: tuple
    result: CellRef
    persist: bool
    result_explicit: bool = True
    area_explicit: bool = True

    @classmethod
    def create(cls, *, goal, requirements, expected, workbook, sheet, area, result, persist=False):
        if any(type(v) is not str or not v.strip() for v in (goal, workbook, sheet, area, result)):
            raise ValueError("请明确目标、文件、工作表、范围及结果位置后再确认")
        if type(requirements) is not str or type(expected) is not str or type(persist) is not bool:
            raise ValueError("任务字段类型错误")
        if not Path(workbook).is_absolute() or Path(workbook).suffix.lower() != ".xlsx":
            raise ValueError("请指定明确的本地.xlsx完整路径")
        if len(goal)+len(requirements)+len(expected) > 7000 or not 1 <= len(sheet) <= 31:
            raise ValueError("任务说明过长或工作表名无效")
        cells = rectangle(workbook, sheet, area)
        location = CellRef(workbook=workbook, sheet=sheet, address=result.strip())
        if location not in cells:
            raise ValueError("结果位置必须位于明确确认的范围内；不能自动扩大范围")
        return cls(str(uuid4()), goal.strip(), requirements.strip(), expected.strip(), workbook, sheet,
                   area.strip(), cells, location, persist, result_explicit=True, area_explicit=True)

    @classmethod
    def create_intent(cls, *, goal, workbook, sheet, area=None, requirements="", expected="",
                      persist=False):
        if type(goal) is not str or not 1 <= len(goal.strip()) <= 2000:
            raise ValueError("请用一句话描述想完成的工作")
        if type(workbook) is not str or not workbook.strip():
            raise ValueError("请先选择要跟随的 Excel 工作簿")
        if not Path(workbook).is_absolute() or Path(workbook).suffix.lower() != ".xlsx":
            raise ValueError("工作簿须为已打开的本地 .xlsx 文件")
        if type(sheet) is not str or not 1 <= len(sheet.strip()) <= 31:
            raise ValueError("未取得当前工作表名称，请先在 Excel 打开目标工作簿")
        if type(requirements) is not str or type(expected) is not str or type(persist) is not bool:
            raise ValueError("任务字段类型错误")
        explicit_area = bool(type(area) is str and area.strip())
        chosen_area = area.strip() if explicit_area else "A1:J20"
        cells = rectangle(workbook, sheet.strip(), chosen_area)
        # The coordinator still needs a scope anchor for monitoring. A natural
        # language intent does not designate that anchor as its result.
        return cls(str(uuid4()), goal.strip(), requirements.strip(), expected.strip(),
                   str(Path(workbook)), sheet.strip(), chosen_area, cells, cells[-1], persist,
                   result_explicit=False, area_explicit=explicit_area)

    @property
    def instruction(self):
        return f"目标：{self.goal}\n要求：{self.requirements}\n预期结果：{self.expected}"

    def view(self):
        return dict(token=self.token, goal=self.goal, requirements=self.requirements, expected=self.expected,
                    workbook=self.workbook, sheet=self.sheet, range=self.area,
                    cells=[c.address for c in self.cells],
                    result=self.result.address if self.result_explicit else None, persist=self.persist,
                    interpretation="原样保存的人工任务草稿；尚未由AI理解")
