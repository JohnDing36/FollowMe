"""Read-only reconciliation of two explicitly selected tables in one observation."""
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from math import isfinite

from .addresses import canonical_address, expand_range


ORDER_HEADERS = ("订单号", "订单日期", "区域", "订单状态", "实收（元）")
REFUND_HEADERS = ("退款流水号", "关联订单号", "退款日期", "退款状态", "退款（元）")
OPTION_KEYS = ("orders", "refunds", "old_total", "month", "region")
BINDING_KEYS = ("task_id", "task_revision", "permission_version", "collection")


def _table_addresses(selection, width):
    parts = selection.strip().upper().split(":")
    if len(parts) != 2 or not all(canonical_address(part) for part in parts):
        raise ValueError("请用 A1:B8 格式填写表格范围。")
    addresses, truncated = expand_range(*parts)
    if (truncated or len(addresses) < 2 * width
            or len(addresses) % width != 0 or addresses[0] != parts[0] or addresses[-1] != parts[1]):
        raise ValueError("请选择从左上到右下的完整表格，包含表头和至少一行明细。")
    # A row-major range with a different width cannot be read as five columns.
    if len({address.rstrip("0123456789") for address in addresses}) != width:
        raise ValueError(f"{selection} 必须恰好包含 {width} 列。")
    return addresses


def selected_addresses(*, orders, refunds, old_total, month, region):
    """The exact cells needed for review and for a consented explanation."""
    return {*_table_addresses(orders, len(ORDER_HEADERS)),
            *_table_addresses(refunds, len(REFUND_HEADERS)), old_total.strip().upper()}


def _table(observed, selection, headers):
    width = len(headers)
    addresses = _table_addresses(selection, width)
    if tuple(observed.get(address, {}).get("value") for address in addresses[:width]) != headers:
        raise ValueError(f"{selection} 表头不匹配。需要：" + "、".join(headers))
    rows = []
    for offset in range(width, len(addresses), width):
        row = addresses[offset:offset + width]
        values = []
        for address in row:
            cell = observed.get(address)
            if not cell or cell.get("value") is None or cell.get("is_error"):
                raise ValueError(f"{address} 缺少有效值。请读取完整范围并核对源表。")
            values.append(cell["value"])
        rows.append((row, values))
    return rows


def _text(value, address):
    if type(value) is not str or not value.strip():
        raise ValueError(f"{address} 需要非空文本。")
    return value.strip()


def _date(value, address):
    if type(value) is str:
        try:
            return datetime.fromisoformat(value).date()
        except ValueError:
            pass
    raise ValueError(f"{address} 需要可读取的 Excel 日期。")


def _cents(value, address):
    if type(value) not in (int, float) or not isfinite(value) or value < 0:
        raise ValueError(f"{address} 需要非负数值金额。")
    cents = Decimal(str(value)) * 100
    nearest = cents.to_integral_value(rounding=ROUND_HALF_UP)
    # Tolerate IEEE-754 binary64 arithmetic/cancellation tails (e.g. Excel 0.30-0.20 == 0.09999999999999998
    # or 1000000.30-1000000.20 == 0.10000000009313226) while strictly rejecting genuine >2 decimal amounts
    # (e.g. 0.105, 1000.001, 0.0001).
    tolerance = max(Decimal("1e-6"), abs(nearest) * Decimal("1e-11"))
    if abs(cents - nearest) > tolerance:
        raise ValueError(f"{address} 的金额超过两位小数。")
    return int(nearest)


def _range(rows, column):
    return f"{rows[0][0][column]}:{rows[-1][0][column]}"


def reconcile(observed, *, orders, refunds, old_total, month, region):
    """Compute cents and trace adjustments without reading or writing Excel."""
    if len(month) != 7 or month[4] != "-":
        raise ValueError("月份请填写 YYYY-MM，例如 2026-11。")
    try:
        start = date.fromisoformat(month + "-01")
        cutoff = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
    except ValueError:
        raise ValueError("请填写有效的 YYYY-MM 月份。") from None
    region = _text(region, "区域")
    order_rows = _table(observed, orders, ORDER_HEADERS)
    refund_rows = _table(observed, refunds, REFUND_HEADERS)
    if set(address for row, _ in order_rows for address in row) & set(address for row, _ in refund_rows for address in row):
        raise ValueError("订单与退款明细范围不能重叠。")
    old_total = old_total.strip().upper()
    old = observed.get(old_total)
    if not canonical_address(old_total) or not old or old.get("is_error"):
        raise ValueError("旧报表结果格必须在当前有效观测内。")
    # The old report can itself be negative.
    old_value = old.get("value")
    if type(old_value) not in (int, float) or not isfinite(old_value):
        raise ValueError(f"{old_total} 需要可观察的数值结果。")
    old_cents = -_cents(-old_value, old_total) if old_value < 0 else _cents(old_value, old_total)
    orders_by_id = {}
    eligible = set()
    adjustments = []
    baseline = 0
    for addresses, values in order_rows:
        order = _text(values[0], addresses[0])
        day = _date(values[1], addresses[1])
        area = _text(values[2], addresses[2])
        state = _text(values[3], addresses[3])
        paid = _cents(values[4], addresses[4])
        current = start <= day < cutoff and area == region
        if current:
            baseline += paid
        key = (day, area, state, paid)
        previous = orders_by_id.get(order)
        if previous is not None:
            if previous["key"] != key:
                raise ValueError(f"订单 {order} 在 {previous['address']} 和 {addresses[0]} 内容冲突，请先复核。")
            if current:
                adjustments.append((f"重复订单 {order}", addresses[4], -paid))
            continue
        orders_by_id[order] = dict(key=key, address=addresses[0], paid=paid, paid_address=addresses[4], refunds=[])
        if current and state == "已完成":
            eligible.add(order)
        elif current:
            adjustments.append((f"{state}订单 {order}", addresses[4], -paid))

    seen_refunds = {}
    review_notes = []
    for addresses, values in refund_rows:
        flow = _text(values[0], addresses[0])
        order = _text(values[1], addresses[1])
        day = _date(values[2], addresses[2])
        state = _text(values[3], addresses[3])
        amount = _cents(values[4], addresses[4])
        baseline -= amount
        key = (order, day, state, amount)
        if flow in seen_refunds:
            prior_key, prior_address = seen_refunds[flow]
            if prior_key != key:
                raise ValueError(f"退款 {flow} 在 {prior_address} 和 {addresses[0]} 内容冲突，请先复核。")
            reason = "重复退款"
        elif order not in orders_by_id:
            reason = "无关联订单"
        elif state != "成功":
            reason = f"退款{state}"
        elif day >= cutoff:
            reason = "截止日后退款"
        elif day < orders_by_id[order]["key"][0]:
            reason = "早于下单日期退款（待复核）"
            order_day = orders_by_id[order]["key"][0].isoformat()
            review_notes.append(
                f"退款 {flow}（{addresses[2]} {day.isoformat()}）早于订单 {order} 下单日期（{order_day}），"
                f"未扣入可确认净额，请人工复核。"
            )
        elif order not in eligible:
            reason = "订单不在本期核对口径"
        else:
            reason = None
        seen_refunds.setdefault(flow, (key, addresses[0]))
        if reason is None:
            orders_by_id[order]["refunds"].append((flow, addresses[4], amount))
        else:
            adjustments.append((f"{reason} {flow}（{order}）", addresses[4], amount))

    confirmed = 0
    details = []
    held = []
    for order, item in orders_by_id.items():
        if order not in eligible:
            continue
        refunded = sum(amount for _, _, amount in item["refunds"])
        net = item["paid"] - refunded
        details.append(dict(order=order, paid=item["paid"], paid_address=item["paid_address"],
                            refunds=item["refunds"], net=net if net >= 0 else None))
        if net < 0:
            held.append(order)
            addresses = "、".join([item["paid_address"], *(address for _, address, _ in item["refunds"])])
            adjustments.append((f"超额退款整单暂缓 {order}", addresses, -net))
        else:
            confirmed += net

    # Only attribute variance to an observed old formula whose calculation
    # matches the supported gross-minus-all-refunds baseline.
    gross, dates, regions = (_range(order_rows, column) for column in (4, 1, 2))
    escaped_region = region.replace('"', '""')
    formula = (
        f'=SUMIFS({gross},{regions},"{escaped_region}",{dates},">="&DATE({start.year},{start.month},1),'
        f'{dates},"<"&DATE({cutoff.year},{cutoff.month},1))-SUM({_range(refund_rows, 4)})'
    )
    observed_formula = str(old.get("formula") or "").strip()
    baseline_verified = baseline == old_cents and observed_formula == formula
    delta = confirmed - old_cents
    if baseline_verified and sum(amount for _, _, amount in adjustments) != delta:
        raise ValueError("逐项差额未能对齐，不能发布复算结果。")
    return dict(confirmed=confirmed, old=old_cents, old_cell=old_total, delta=delta, details=details,
                adjustments=adjustments, baseline_verified=baseline_verified, held=held,
                review_notes=review_notes)
