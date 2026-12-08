"""One small guidance goal at a time; advances from real observed state."""
from dataclasses import dataclass
import re

from .ui_targets import UiTarget


@dataclass
class GuideStep:
    key: str
    text: str
    target: UiTarget
    done_when: dict

    @classmethod
    def create(cls, key, text, target, done_when):
        if type(key) is not str or not key or type(text) is not str or not text.strip():
            raise ValueError("指导步骤无效")
        if not isinstance(target, UiTarget) or type(done_when) is not dict:
            raise ValueError("指导步骤目标或完成条件无效")
        if done_when.get("kind") not in ("cell_nonblank", "cell_value", "cell_error_clear",
                                         "cell_has_formula", "any_of", "manual"):
            raise ValueError("完成条件类型无效")
        return cls(key, text.strip(), target, dict(done_when))


def _matches(condition, cells):
    kind = condition.get("kind")
    if kind == "manual":
        # Unknown/uncertain post-condition: keep pending, never auto-advance.
        return False
    if kind == "any_of":
        return any(_matches(sub, cells) for sub in (condition.get("conditions") or []))
    address = condition.get("address")
    if kind == "cell_nonblank":
        cell = cells.get(address)
        return bool(cell and cell.get("cell_type") not in (None, "blank", "error") and not cell.get("is_error"))
    if kind == "cell_error_clear":
        cell = cells.get(address)
        return bool(cell and not cell.get("is_error"))
    if kind == "cell_has_formula":
        cell = cells.get(address)
        return bool(cell and (cell.get("has_formula") or cell.get("formula")))
    if kind == "cell_value":
        cell = cells.get(address)
        return bool(cell and cell.get("cell_type") == "number" and not cell.get("is_error")
                    and type(cell.get("value")) in (int, float) and cell["value"] == condition.get("value"))
    return False


class GuidanceSession:
    def __init__(self):
        self.steps = []
        self.index = 0
        self.active = False
        self.ended = False
        self.finished = False
        self.monitoring = True

    def start(self, goal, steps):
        if type(goal) is not str or not goal.strip():
            raise ValueError("指导需要一个明确的小目标")
        if type(steps) is not list or not 1 <= len(steps) <= 12:
            raise ValueError("指导步骤数量无效")
        prepared = [step if isinstance(step, GuideStep) else GuideStep.create(**step) for step in steps]
        self.steps, self.index = prepared, 0
        self.active, self.ended, self.finished = True, False, False
        self.monitoring = True
        self.goal = goal.strip()
        return self.view()

    def observe(self, cells):
        if not self.active or self.ended:
            return self.view()
        if not isinstance(cells, dict):
            raise ValueError("指导观测无效")
        progressed = False
        while self.index < len(self.steps) and _matches(self.steps[self.index].done_when, cells):
            self.index += 1
            progressed = True
        if self.index >= len(self.steps):
            self.finished, self.active = True, False
        return dict(self.view(), progressed=progressed)

    def current(self):
        if not self.active or self.index >= len(self.steps):
            return None
        return self.steps[self.index]

    def end(self):
        self.active = False
        self.ended = True
        self.monitoring = True
        return self.view()

    def view(self):
        step = self.current()
        return dict(active=self.active, ended=self.ended, finished=self.finished,
                    goal=getattr(self, "goal", ""), index=self.index, total=len(self.steps),
                    current=None if step is None else dict(key=step.key, text=step.text,
                                                           target=step.target.view(),
                                                           done_when=dict(step.done_when)),
                    monitoring=self.monitoring)


def derive_done_when(text, address):
    """Derive a verifiable post-condition from a model step's done_when text.

    Returns None when the text is too vague to verify safely (caller keeps it as
    "manual"/pending rather than pretending the operation succeeded). A step may
    accept several equivalent correct outcomes (any_of).
    """
    if type(address) is not str or not address:
        return {"kind": "manual"}
    t = re.sub(r"\s+", "", str(text or "")).rstrip("。！!；;")
    # Only infer a value from a complete equality against a literal number.
    # A formula, a partial match in a compound statement, or a condition about
    # another cell must not complete this step.
    numeric = re.fullmatch(
        rf"(?:(?:{re.escape(address)}(?:的)?)?(?:合计|总计|结果)?(?:数值|金额|值)?(?:应|必须)?)"
        r"(?:等于|==|=)(-?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?)",
        t, flags=re.IGNORECASE)
    if numeric:
        return {"kind": "cell_value", "address": address, "value": float(numeric.group(1).replace(",", ""))}
    # Presence does not prove that the formula or the result is correct.
    # Keep qualified or compound natural-language conditions pending review.
    if t in ("有公式", "存在公式", "结果格应有公式", "单元格有公式"):
        return {"kind": "cell_has_formula", "address": address}
    if t in ("错误值应消失", "错误值已清除"):
        return {"kind": "cell_error_clear", "address": address}
    if t in ("非空", "单元格非空", "填入日期", "填入表头"):
        return {"kind": "cell_nonblank", "address": address}
    if t == "填入结果或用公式计算":
        return {"kind": "any_of", "conditions": [
            {"kind": "cell_nonblank", "address": address},
            {"kind": "cell_has_formula", "address": address},
        ]}
    return None


def satisfied(done_when, cells):
    if not isinstance(done_when, dict):
        return False
    return _matches(done_when, cells or {})
