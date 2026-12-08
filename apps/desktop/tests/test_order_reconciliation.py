import pytest

from followme_shared.order_reconciliation import ORDER_HEADERS, REFUND_HEADERS, reconcile
from followme_ui.order_reconciliation import reconciliation_summary_text, reconciliation_text


OPTIONS = dict(orders="B5:F13", refunds="B15:F23", old_total="I5", month="2026-11", region="华东")


def observations():
    result = {}

    def write(start, rows):
        for row, values in enumerate(rows, start):
            for column, value in zip("BCDEF", values):
                result[f"{column}{row}"] = {"value": value}

    write(5, [
        ORDER_HEADERS,
        ("E01", "2026-11-01", "华东", "已完成", 1000),
        ("E02", "2026-11-07", "华东", "已完成", 800),
        ("E03", "2026-11-12", "华东", "已完成", 600),
        ("E04", "2026-11-18", "华东", "已完成", 400),
        ("E05", "2026-11-19", "华东", "已取消", 300),
        ("E06", "2026-11-21", "华南", "已完成", 500),
        ("E07", "2026-10-31", "华东", "已完成", 700),
        ("E08", "2026-11-30T23:59:59", "华东", "已完成", 200),
    ])
    write(15, [
        REFUND_HEADERS,
        ("R01", "E01", "2026-11-09", "成功", 100),
        ("R02", "E01", "2026-11-12", "成功", 50),
        ("R02", "E01", "2026-11-12", "成功", 50),
        ("R03", "E02", "2026-12-01", "成功", 200),
        ("R04", "E03", "2026-11-20", "失败", 100),
        ("R05", "E04", "2026-11-24", "成功", 450),
        ("R06", "E08", "2026-11-30T23:59:59", "成功", 200),
        ("R07", "E99", "2026-11-27", "成功", 70),
    ])
    result["I5"] = {"value": 2080, "formula": (
        '=SUMIFS(F6:F13,D6:D13,"华东",C6:C13,">="&DATE(2026,11,1),'
        'C6:C13,"<"&DATE(2026,12,1))-SUM(F16:F23)'
    )}
    return result


def test_reconciles_each_adjustment_without_counting_order_twice():
    result = reconcile(observations(), **OPTIONS)
    assert (result["old"], result["confirmed"], result["delta"]) == (208000, 225000, 17000)
    assert result["baseline_verified"] and result["held"] == ["E04"]
    assert [(r["order"], r["net"]) for r in result["details"]] == [
        ("E01", 85000), ("E02", 80000), ("E03", 60000), ("E04", None), ("E08", 0),
    ]
    assert {address: amount for _, address, amount in result["adjustments"]} == {
        "F10": -30000, "F18": 5000, "F19": 20000, "F20": 10000,
        "F23": 7000, "F9、F21": 5000,
    }


def test_same_old_value_does_not_certify_a_different_formula():
    cells = observations()
    cells["I5"]["formula"] = "=2080"
    result = reconcile(cells, **OPTIONS)
    assert result["delta"] == 17000
    assert not result["baseline_verified"]
    text = reconciliation_text(result)
    assert "尚不能逐笔归因" in text
    assert "从旧报表到可确认净额的逐笔调整" not in text
    result["records_for_review"] = [item[:2] for item in result.pop("adjustments")]
    summary = reconciliation_summary_text(result)
    assert "F10" in summary and "尚不能逐笔归因" in summary
    assert "-300.00" not in summary


@pytest.mark.parametrize("address, change, message", [
    ("F23", None, r"F23.*缺少有效值"),
    ("F18", {"value": 51}, r"R02.*B17.*B18.*冲突"),
    ("F6", {"value": 1000.001}, r"F6.*超过两位小数"),
])
def test_missing_conflicting_or_invalid_evidence_refuses_a_total(address, change, message):
    cells = observations()
    if change is None:
        del cells[address]
    else:
        cells[address] = change
    with pytest.raises(ValueError, match=message):
        reconcile(cells, **OPTIONS)
