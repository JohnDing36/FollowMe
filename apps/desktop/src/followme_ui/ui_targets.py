"""Target contract for cell, ribbon, menu and dialog guidance."""
from dataclasses import dataclass

KINDS = ("cell", "ribbon", "menu", "dialog")


@dataclass(frozen=True)
class UiTarget:
    kind: str
    label: str
    address: str = ""
    evidence_id: str = ""
    reliable: bool = False
    reason: str = ""

    @classmethod
    def cell(cls, address, evidence_id=""):
        if type(address) is not str or not address:
            raise ValueError("单元格地址无效")
        return cls("cell", address, address, evidence_id, bool(evidence_id), "" if evidence_id else "缺少可用证据")

    @classmethod
    def ui(cls, kind, label, reason="当前没有可靠的功能区/菜单/对话框定位来源"):
        if kind not in ("ribbon", "menu", "dialog"):
            raise ValueError("界面目标类型无效")
        if type(label) is not str or not label.strip():
            raise ValueError("界面目标名称无效")
        return cls(kind, label.strip(), "", "", False, reason)

    def view(self):
        return dict(kind=self.kind, label=self.label, address=self.address,
                    reliable=self.reliable, reason=self.reason,
                    can_locate=self.kind == "cell" and self.reliable)


def locate(target, geometry=None):
    if not isinstance(target, UiTarget):
        raise ValueError("目标无效")
    if target.kind != "cell":
        return dict(visible=False, degraded=True, reason=target.reason or "该目标类型暂无可信定位")
    if not target.reliable or not isinstance(geometry, dict):
        return dict(visible=False, degraded=True, reason=target.reason or "证据不足，未绘制猜测位置")
    if geometry.get("visible") is not True:
        return dict(visible=False, degraded=True, reason="目标当前不可见，未绘制猜测位置")
    return dict(visible=True, degraded=False, geometry=dict(geometry))