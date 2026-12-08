"""Presentation of a locally computed reconciliation."""
from decimal import Decimal


def _money(cents, signed=False):
    value = Decimal(cents) / 100
    return format(value, "+,.2f" if signed else ",.2f")


def _totals(result):
    return [
        f"可确认净销售额 {_money(result['confirmed'])} 元",
        f"旧报表 {result['old_cell']} 为 {_money(result['old'])} 元，差额 {_money(result['delta'], True)} 元",
    ]


def _adjustments(result):
    if result["baseline_verified"]:
        return ["从旧报表到可确认净额的逐笔调整（元）", *(
            f"{label}  {address}  {_money(amount, True)}" for label, address, amount in result["adjustments"]
        )]
    records = result["records_for_review"] if "records_for_review" in result else result["adjustments"]
    return ["旧公式的计算口径未能核实。以下记录可复核，但差额尚不能逐笔归因。", *(
        f"{item[0]}  {item[1]}" for item in records
    )]


def reconciliation_summary_text(result):
    lines = ["本地复算", *_totals(result), *_adjustments(result)]
    if result["held"]:
        lines.append("整单待复核：" + "、".join(result["held"]))
    for note in result.get("review_notes") or ():
        lines.append("待复核提示：" + str(note))
    return "\n".join(lines)


def reconciliation_text(result):
    lines = [*_totals(result), "", "逐单复算"]
    for item in result["details"]:
        refunds = "、".join(f"{flow} {address} {_money(amount)}" for flow, address, amount in item["refunds"])
        net = "整单待复核" if item["net"] is None else f"净额 {_money(item['net'])}"
        status = f"扣退款 {refunds}" if refunds else "无符合口径的退款"
        lines.append(f"{item['order']}  实收 {item['paid_address']} {_money(item['paid'])}，{status}，{net}")
    lines.append("")
    lines.extend(_adjustments(result))
    notes = result.get("review_notes") or ()
    if notes:
        lines.append("")
        lines.append("待复核提示")
        lines.extend(str(note) for note in notes)
    return "\n".join(lines)
