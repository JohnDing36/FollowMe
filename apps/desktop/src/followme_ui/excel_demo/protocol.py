"""Plain bounded evidence and fixed rules. No COM, GUI, formula eval or network."""
from dataclasses import dataclass
from math import isclose, isfinite
from pathlib import Path
import re


class ReadFailure(RuntimeError, ValueError):
    """Bounded local failure. Also a ValueError for existing callers that only
    catch ValueError from the task transport; callers catching ReadFailure keep
    access to code and transport-observed request_sent."""

    def __init__(self, code, message, request_sent=None, diagnostic=None):
        self.code, self.message, self.request_sent = code, message, request_sent
        self.diagnostic = diagnostic if type(diagnostic) is dict else None
        super().__init__(message)


def normalized_path(value):
    if type(value) is not str or not value.strip() or len(value) > 2048:
        raise ReadFailure("INVALID_TARGET", "请选择明确的演示工作簿路径。")
    return str(Path(value).resolve()).casefold()


@dataclass(frozen=True)
class Evidence:
    workbook: str
    sheet: str
    values: tuple
    formula: str
    has_formula: bool
    observed_at: str

    @property
    def fingerprint(self):
        return self.workbook, self.sheet, self.values, self.formula, self.has_formula

    @property
    def expected(self):
        return sum(self.values[:3])


def parse_evidence(raw, expected_path, expected_sheet):
    keys = {"workbook", "sheet", "values", "formula", "has_formula", "observed_at"}
    if type(raw) is not dict or set(raw) != keys:
        raise ReadFailure("INVALID_EVIDENCE", "读取响应不完整，不能核验。")
    if normalized_path(raw["workbook"]) != normalized_path(expected_path) or raw["sheet"] != expected_sheet:
        raise ReadFailure("TARGET_MISMATCH", "读取目标与确认的演示工作簿不一致。")
    values = raw["values"]
    if type(values) not in (tuple, list) or len(values) != 4:
        raise ReadFailure("INVALID_EVIDENCE", "仅支持 B2:B5 四个单元格。")
    if any(type(n) not in (int, float) or not isfinite(n) or abs(n) > 1e12 for n in values):
        raise ReadFailure("UNSUPPORTED_VALUE", "B2:B5 须为有限数值，绝对值不超过一万亿。")
    if type(raw["formula"]) is not str or len(raw["formula"]) > 160 or type(raw["has_formula"]) is not bool:
        raise ReadFailure("UNSUPPORTED_FORMULA", "合计公式不在本演示支持范围。")
    from datetime import datetime
    try:
        stamp = datetime.fromisoformat(raw["observed_at"])
        if stamp.tzinfo is None:
            raise ValueError()
    except (TypeError, ValueError):
        raise ReadFailure("INVALID_EVIDENCE", "读取时间信息无效。") from None
    return Evidence(raw["workbook"], raw["sheet"], tuple(values), raw["formula"], raw["has_formula"], raw["observed_at"])


def normalized_formula(formula):
    return re.sub(r"\s+", "", formula).replace("$", "").upper()


def evaluate(evidence):
    formula = normalized_formula(evidence.formula)
    if not evidence.has_formula:
        return "FAILED", "B5 是常量；本练习要求公式持续覆盖 B2、B3、B4，不能只填入 300。"
    supported = formula == "=SUM(B2:B4)" or formula in {
        "=" + "+".join(order) for order in (
            ("B2", "B3", "B4"), ("B2", "B4", "B3"), ("B3", "B2", "B4"),
            ("B3", "B4", "B2"), ("B4", "B2", "B3"), ("B4", "B3", "B2"),
        )
    }
    if not supported:
        if formula == "=SUM(B2:B3)":
            return "FAILED", f"公式漏掉 B4：当前合计 {evidence.values[3]:g}，三项应合计 {evidence.expected:g}。"
        return "INCONCLUSIVE", "本演示仅核验 SUM(B2:B4) 或 B2、B3、B4 各相加一次；其他公式尚未支持。"
    if not isclose(evidence.values[3], evidence.expected, rel_tol=1e-12, abs_tol=1e-9):
        return "FAILED", f"公式已覆盖三项，但实际结果为 {evidence.values[3]:g}，应为 {evidence.expected:g}；请在 Excel 确认计算完成。"
    return "PASSED", f"实际读取核验通过：三项合计 {evidence.expected:g}，公式覆盖 B2:B4。请单独确认是否结束任务。"
