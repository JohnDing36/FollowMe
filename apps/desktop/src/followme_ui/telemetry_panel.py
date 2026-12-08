"""Real-time Privacy Gateway, Tiered MaaS Routing & L1/L2 Telemetry UI Panel.

Pure PySide6 presentation widget communicating only via Qt signals with
TaskSetupWindow. Zero followme / followme_local / Win32 / network imports.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QFrame, QGridLayout, QHBoxLayout,
    QHeaderView, QLabel, QPushButton, QSizePolicy, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from .design_system import apply_widget_style, icon as ds_icon, tokens

_ROUTING_MODES = (
    ("自动分级", "auto"),
    ("优先极速", "force_fast"),
    ("深度审计", "force_strong"),
    ("仅本地边缘", "edge_only"),
    ("离线模拟演示", "simulate_offline"),
)

_PIPELINE_STAGES = (
    ("本地感知", "L1 / L2"),
    ("可逆脱敏网关", "隐私保护"),
    ("端云分级路由", "智能调度"),
    ("ModelArts MaaS", "云端推理"),
    ("本地还原与指引", "光环呈现"),
)


def _lbl(text="", *, name="", wrap=False, muted=False, chip=False, tone=""):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setWordWrap(wrap)
    if name:
        w.setObjectName(name)
    if muted:
        w.setObjectName("E18Muted")
    if chip:
        w.setProperty("chip", True)
        if tone:
            w.setProperty("tone", tone)
    return w


def _card(name=""):
    frame = QFrame()
    frame.setProperty("card", True)
    if name:
        frame.setObjectName(name)
    return frame


def _repolish(widget):
    if widget is None:
        return
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


class ArchitectureFlowCanvas(QWidget):
    """Custom QPainter 5-stage pipeline visualization with live active-tier highlighting."""

    def __init__(self, theme: str = "light", parent: QWidget | None = None):
        super().__init__(parent)
        self._theme = "dark" if theme == "dark" else "light"
        self._snapshot: dict = {}
        self.setMinimumHeight(148)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_theme(self, theme: str) -> None:
        self._theme = "dark" if theme == "dark" else "light"
        self.update()

    def update_telemetry(self, snapshot: dict | None) -> None:
        self._snapshot = dict(snapshot) if isinstance(snapshot, dict) else {}
        self.update()

    def _active_stages(self) -> tuple[set[int], str]:
        tier = str(self._snapshot.get("last_tier") or "")
        mode = str(self._snapshot.get("routing_mode") or "auto")
        if mode == "edge_only" or tier == "EDGE_LOCAL":
            return {0, 2, 4}, "EDGE_LOCAL"
        if tier in ("CLOUD_FAST", "CLOUD_STRONG", "CLOUD_VISION_L2"):
            return {0, 1, 2, 3, 4}, tier
        return {0, 1, 2}, tier or "IDLE"

    def paintEvent(self, event) -> None:
        t = tokens(self._theme)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        outer = QRectF(1.0, 1.0, max(10.0, self.width() - 2.0), max(10.0, self.height() - 2.0))
        painter.setBrush(QColor(t["bg_inset"]))
        painter.setPen(QPen(QColor(t["border"]), 1.0))
        painter.drawRoundedRect(outer, 10.0, 10.0)

        active_set, active_tier = self._active_stages()
        n = len(_PIPELINE_STAGES)
        pad_x = 14.0
        gap = 18.0
        box_w = max(72.0, (outer.width() - 2 * pad_x - (n - 1) * gap) / n)
        box_h = 78.0
        top_y = 22.0

        accent = QColor(t["accent"])
        ok_col = QColor(t["ok_ink"])
        ink = QColor(t["ink"])
        muted = QColor(t["ink_muted"])
        card_bg = QColor(t["bg_card"])
        border_col = QColor(t["border_strong"])

        masking = self._snapshot.get("masking_counts") or {}
        masked_total = int(masking.get("total", 0) or 0)
        savings_pct = float(self._snapshot.get("token_savings_pct", 0.0) or 0.0)
        l1_ms = float(self._snapshot.get("l1_avg_latency_ms", 0.0) or 0.0)
        zero_leak = bool(self._snapshot.get("privacy_zero_leak_verified", True))

        tier_labels = {
            "EDGE_LOCAL": "仅本地边缘",
            "CLOUD_FAST": "极速云端",
            "CLOUD_STRONG": "深度审计",
            "CLOUD_VISION_L2": "L2 单帧视觉",
            "IDLE": "待机就绪",
        }

        raw_model = str(self._snapshot.get("last_model") or "MaaS").strip()
        tier_short = {
            "CLOUD_FAST": "极速",
            "CLOUD_STRONG": "深度",
            "CLOUD_VISION_L2": "视觉",
        }.get(active_tier, "")
        if raw_model.startswith("deepseek-v4.1") and tier_short:
            model_badge = f"deepseek-v4.1·{tier_short}"
        else:
            model_badge = raw_model

        stage_badges = (
            f"L1 {l1_ms:.0f}ms" if l1_ms > 0 else "L1 优先",
            f"脱敏 {masked_total} 项",
            tier_labels.get(active_tier, active_tier),
            model_badge,
            f"省 {savings_pct:.0f}% Token",
        )

        title_font = QFont(painter.font())
        title_font.setPointSizeF(9.0)
        title_font.setWeight(QFont.Weight.DemiBold)

        sub_font = QFont(painter.font())
        sub_font.setPointSizeF(7.8)

        badge_font = QFont(painter.font())
        badge_font.setPointSizeF(7.5)
        badge_font.setWeight(QFont.Weight.DemiBold)

        centers: list[QRectF] = []
        for idx, (title, sub) in enumerate(_PIPELINE_STAGES):
            x = outer.left() + pad_x + idx * (box_w + gap)
            rect = QRectF(x, top_y, box_w, box_h)
            centers.append(rect)

            is_active = idx in active_set
            is_cloud_hit = idx == 3 and active_tier in ("CLOUD_FAST", "CLOUD_STRONG", "CLOUD_VISION_L2")

            # Connector arrow from previous box
            if idx > 0:
                prev = centers[idx - 1]
                x1 = prev.right() + 2.0
                x2 = rect.left() - 2.0
                cy = rect.center().y()
                line_active = (idx in active_set) and ((idx - 1) in active_set)
                line_col = accent if line_active else border_col
                painter.setPen(QPen(line_col, 1.8 if line_active else 1.2))
                painter.drawLine(QPointF(x1, cy), QPointF(x2 - 4.0, cy))
                painter.setBrush(line_col)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawPolygon(QPolygonF([
                    QPointF(x2, cy),
                    QPointF(x2 - 5.5, cy - 3.5),
                    QPointF(x2 - 5.5, cy + 3.5),
                ]))

            # Stage card
            painter.setBrush(card_bg)
            if is_cloud_hit or (idx == 2 and is_active):
                painter.setPen(QPen(accent, 1.8))
            elif is_active:
                painter.setPen(QPen(ok_col if idx == 1 and zero_leak else border_col, 1.5))
            else:
                painter.setPen(QPen(QColor(t["border"]), 1.0))
            painter.drawRoundedRect(rect, 9.0, 9.0)

            # Active top strip
            if is_active:
                strip_col = accent if idx in (2, 3, 4) else ok_col
                painter.setBrush(strip_col)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRoundedRect(QRectF(rect.left() + 8, rect.top() + 5, rect.width() - 16, 3.0), 1.5, 1.5)

            # Title
            painter.setFont(title_font)
            painter.setPen(ink if is_active else muted)
            painter.drawText(
                QRectF(rect.left() + 4, rect.top() + 12, rect.width() - 8, 20),
                Qt.AlignmentFlag.AlignCenter,
                title,
            )

            # Subtitle
            painter.setFont(sub_font)
            painter.setPen(muted)
            painter.drawText(
                QRectF(rect.left() + 4, rect.top() + 31, rect.width() - 8, 16),
                Qt.AlignmentFlag.AlignCenter,
                sub,
            )

            # Bottom pill badge
            badge_rect = QRectF(rect.left() + 8, rect.bottom() - 24, rect.width() - 16, 18)
            badge_bg = QColor(t["accent_soft"] if idx in (2, 3) and is_active else t["ok_bg"] if idx == 1 and zero_leak else t["muted_bg"])
            badge_fg = accent if idx in (2, 3) and is_active else ok_col if idx == 1 and zero_leak else muted
            painter.setBrush(badge_bg)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(badge_rect, 6.0, 6.0)
            painter.setFont(badge_font)
            painter.setPen(badge_fg)
            badge_fm = painter.fontMetrics()
            elided_badge = badge_fm.elidedText(
                stage_badges[idx],
                Qt.TextElideMode.ElideRight,
                max(24, int(badge_rect.width()) - 8),
            )
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, elided_badge)

        # Bottom summary footer inside canvas
        painter.setFont(sub_font)
        painter.setPen(muted)
        footer_rect = QRectF(outer.left() + 14, outer.bottom() - 30, outer.width() - 28, 22)
        reqs = int(self._snapshot.get("requests_total", 0) or 0)
        sent = int(self._snapshot.get("tokens_sent", 0) or 0)
        saved = int(self._snapshot.get("tokens_saved", 0) or 0)
        footer_txt = (
            f"累计请求 {reqs} 次 · 当前路由：{tier_labels.get(active_tier, active_tier)} · "
            f"已发送 {sent} Tokens / 已节省 {saved} Tokens · 零敏感泄露门禁：{'通过' if zero_leak else '待复核'}"
        )
        painter.drawText(footer_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, footer_txt)
        painter.end()


class TelemetryArchitecturePage(QWidget):
    """Telemetry & Hybrid Edge-Cloud Architecture Dashboard mounted inside e18_stack."""

    routing_mode_requested = Signal(str)
    refresh_requested = Signal()
    clear_habits_requested = Signal()

    def __init__(self, owner=None, parent: QWidget | None = None):
        super().__init__(parent)
        self.owner = owner
        self._theme = getattr(owner, "_ui_theme", "light") if owner is not None else "light"
        self._snapshot: dict = {}
        self.setObjectName("TelemetryArchitecturePage")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        # Header + controls
        head = QHBoxLayout()
        head_text = QVBoxLayout()
        head_text.setSpacing(2)
        head_text.addWidget(_lbl("端云分级架构与隐私遥测", name="E18TaskTitle"))
        head_text.addWidget(_lbl(
            "实时展示 L1/L2 感知延迟、可逆脱敏网关统计、端云分级路由节省率与零泄露审计日志。",
            muted=True, wrap=True,
        ))
        head.addLayout(head_text, 1)
        self.gate_badge = _lbl("零泄露门禁 · 已验证", chip=True, tone="ok")
        head.addWidget(self.gate_badge, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(head)

        # Controls card (routing mode selector + refresh + clear habits)
        ctrl_card = _card("TelemetryControlCard")
        ctrl_layout = QHBoxLayout(ctrl_card)
        ctrl_layout.setContentsMargins(14, 10, 14, 10)
        ctrl_layout.setSpacing(8)
        ctrl_layout.addWidget(_lbl("路由策略", name="E18FieldLabel"))

        self.routing_combo = QComboBox()
        self.routing_combo.setObjectName("TelemetryRoutingCombo")
        self.routing_combo.setAccessibleName("端云路由策略")
        for label, mode in _ROUTING_MODES:
            self.routing_combo.addItem(label, mode)
        self.routing_combo.currentIndexChanged.connect(self._on_mode_changed)
        ctrl_layout.addWidget(self.routing_combo)

        ctrl_layout.addStretch(1)

        self.refresh_btn = QPushButton("刷新遥测")
        self.refresh_btn.setProperty("role", "soft")
        self.refresh_btn.setProperty("icon_name", "refresh")
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_btn.clicked.connect(self.refresh_requested.emit)
        ctrl_layout.addWidget(self.refresh_btn)

        self.clear_habits_btn = QPushButton("清空记忆")
        self.clear_habits_btn.setProperty("role", "ghost")
        self.clear_habits_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_habits_btn.clicked.connect(self.clear_habits_requested.emit)
        ctrl_layout.addWidget(self.clear_habits_btn)
        root.addWidget(ctrl_card)

        # 4 KPI Cards
        kpi_grid = QGridLayout()
        kpi_grid.setHorizontalSpacing(10)
        kpi_grid.setVerticalSpacing(10)

        self.kpi_latency_val, self.kpi_latency_sub, c1 = self._make_kpi_card("L1 / 云端延迟", "— ms", "等待采集样本")
        self.kpi_tokens_val, self.kpi_tokens_sub, c2 = self._make_kpi_card("Token 节省率", "0.0%", "累计节省 0 Tokens")
        self.kpi_mask_val, self.kpi_mask_sub, c3 = self._make_kpi_card("可逆脱敏统计", "0 项", "姓名 0 · 手机 0 · 证件 0 · 银行 0 · 金额 0")
        self.kpi_leak_val, self.kpi_leak_sub, c4 = self._make_kpi_card("零泄露门禁", "已通过", "本地边缘 0 · 极速 0 · 强模 0 · L2 0")

        kpi_grid.addWidget(c1, 0, 0)
        kpi_grid.addWidget(c2, 0, 1)
        kpi_grid.addWidget(c3, 1, 0)
        kpi_grid.addWidget(c4, 1, 1)
        kpi_grid.setColumnStretch(0, 1)
        kpi_grid.setColumnStretch(1, 1)
        root.addLayout(kpi_grid)

        # Architecture Flow Canvas Card
        flow_card = _card("TelemetryFlowCard")
        flow_layout = QVBoxLayout(flow_card)
        flow_layout.setContentsMargins(14, 12, 14, 12)
        flow_layout.setSpacing(8)
        flow_head = QHBoxLayout()
        flow_head.addWidget(_lbl("五阶段混合端云链路图", name="E18CardTitle"))
        flow_head.addStretch(1)
        self.flow_tier_chip = _lbl("当前模式：自动分级", chip=True, tone="muted")
        flow_head.addWidget(self.flow_tier_chip)
        flow_layout.addLayout(flow_head)

        self.flow_canvas = ArchitectureFlowCanvas(self._theme)
        flow_layout.addWidget(self.flow_canvas)
        root.addWidget(flow_card)

        # Sanitized recent audit log card
        log_card = _card("TelemetryAuditCard")
        log_layout = QVBoxLayout(log_card)
        log_layout.setContentsMargins(14, 12, 14, 12)
        log_layout.setSpacing(8)
        log_layout.addWidget(_lbl("脱敏安全审计日志（最近 16 条 · 零原始 PII / 路径 / 密钥）", name="E18CardTitle"))

        self.audit_table = QTableWidget(0, 6)
        self.audit_table.setObjectName("TelemetryAuditTable")
        self.audit_table.setMinimumHeight(180)
        self.audit_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.audit_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.audit_table.setAlternatingRowColors(True)
        self.audit_table.verticalHeader().setVisible(False)
        self.audit_table.verticalHeader().setDefaultSectionSize(26)
        self.audit_table.setHorizontalHeaderLabels(["时间", "操作", "路由层级", "延迟(ms)", "Token(发/省)", "脱敏数 · 状态"])
        self.audit_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        log_layout.addWidget(self.audit_table, 1)

        self.status_line = _lbl("提示：运行表格分析、桌面指引或单次视觉扫描后，点击「刷新遥测」即可查看实时统计。", muted=True, wrap=True)
        log_layout.addWidget(self.status_line)
        root.addWidget(log_card, 1)

        self.apply_theme(self._theme)

    def _make_kpi_card(self, title: str, initial_val: str, initial_sub: str):
        card = _card()
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(4)
        lay.addWidget(_lbl(title, name="E18SectionLabel"))
        val = _lbl(initial_val, name="E18TaskTitle")
        sub = _lbl(initial_sub, muted=True, wrap=True)
        lay.addWidget(val)
        lay.addWidget(sub)
        return val, sub, card

    def _on_mode_changed(self, idx: int) -> None:
        mode = self.routing_combo.itemData(idx)
        if isinstance(mode, str) and mode:
            self.routing_mode_requested.emit(mode)

    def apply_theme(self, theme: str = "light") -> None:
        self._theme = "dark" if theme == "dark" else "light"
        apply_widget_style(self, self._theme)
        self.flow_canvas.set_theme(self._theme)
        t = tokens(self._theme)
        self.refresh_btn.setIcon(ds_icon("refresh", t["ink_secondary"], 14))
        self.refresh_btn.setIconSize(QSize(14, 14))
        self.update()

    def set_status_message(self, text: str) -> None:
        self.status_line.setText(text)

    def update_telemetry(self, snapshot: dict | None) -> None:
        data = dict(snapshot) if isinstance(snapshot, dict) else {}
        self._snapshot = data

        # Sync routing mode combo without re-emitting signal
        mode = str(data.get("routing_mode") or "auto")
        idx = self.routing_combo.findData(mode)
        if idx >= 0 and self.routing_combo.currentIndex() != idx:
            self.routing_combo.blockSignals(True)
            self.routing_combo.setCurrentIndex(idx)
            self.routing_combo.blockSignals(False)

        mode_label = self.routing_combo.currentText() or mode
        self.flow_tier_chip.setText(f"当前模式：{mode_label}")
        self.flow_tier_chip.setProperty("tone", "warn" if mode == "simulate_offline" else "ok" if mode == "auto" else "muted")
        _repolish(self.flow_tier_chip)

        # KPI 1: Latency
        l1_avg = float(data.get("l1_avg_latency_ms", 0.0) or 0.0)
        avg_ms = float(data.get("avg_latency_ms", 0.0) or 0.0)
        last_ms = float(data.get("last_latency_ms", 0.0) or 0.0)
        l2_avg = float(data.get("l2_avg_latency_ms", 0.0) or 0.0)
        l1_txt = f"{l1_avg:.1f}ms" if l1_avg > 0 else "—"
        cloud_txt = f"{avg_ms:.0f}ms" if avg_ms > 0 else "—"
        self.kpi_latency_val.setText(f"L1 {l1_txt} / 云 {cloud_txt}")
        self.kpi_latency_sub.setText(
            f"L1 样本 {int(data.get('l1_samples', 0) or 0)} · L2 均值 {l2_avg:.0f}ms · 最近 {last_ms:.0f}ms"
        )

        # KPI 2: Token savings
        pct = float(data.get("token_savings_pct", 0.0) or 0.0)
        sent = int(data.get("tokens_sent", 0) or 0)
        saved = int(data.get("tokens_saved", 0) or 0)
        base = int(data.get("tokens_baseline", 0) or 0)
        self.kpi_tokens_val.setText(f"{pct:.1f}%")
        self.kpi_tokens_sub.setText(f"实发 {sent} · 节省 {saved} / 基线 {base} Tokens")

        # KPI 3: Masking breakdown
        mc = data.get("masking_counts") or {}
        total_m = int(mc.get("total", 0) or 0)
        restored = int(mc.get("restored", 0) or 0)
        self.kpi_mask_val.setText(f"脱敏 {total_m} 项（还原 {restored}）")
        self.kpi_mask_sub.setText(
            f"姓名 {int(mc.get('NAME', 0) or 0)} · 手机 {int(mc.get('PHONE', 0) or 0)} · "
            f"身份证 {int(mc.get('ID_CARD', 0) or 0)} · 银行卡 {int(mc.get('BANK_CARD', 0) or 0)} · "
            f"金额 {int(mc.get('AMOUNT', 0) or 0)}"
        )

        # KPI 4: Zero-leak gate + tier counts
        zero_leak = bool(data.get("privacy_zero_leak_verified", True))
        tc = data.get("tier_counts") or {}
        self.kpi_leak_val.setText("零泄露 · 已通过" if zero_leak else "检测到异常")
        self.kpi_leak_sub.setText(
            f"边缘 {int(tc.get('EDGE_LOCAL', 0) or 0)} · 极速 {int(tc.get('CLOUD_FAST', 0) or 0)} · "
            f"强模 {int(tc.get('CLOUD_STRONG', 0) or 0)} · L2视觉 {int(tc.get('CLOUD_VISION_L2', 0) or 0)}"
        )
        self.gate_badge.setText("零泄露门禁 · 已验证" if zero_leak else "门禁异常 · 请核查")
        self.gate_badge.setProperty("tone", "ok" if zero_leak else "bad")
        _repolish(self.gate_badge)

        # Flow canvas
        self.flow_canvas.update_telemetry(data)

        # Sanitized recent audit log
        events = list(reversed(data.get("recent_events") or []))
        self.audit_table.setRowCount(len(events))
        for row_idx, evt in enumerate(events):
            if not isinstance(evt, dict):
                continue
            at_str = str(evt.get("at") or "")
            time_disp = at_str[11:19] if len(at_str) >= 19 else at_str[:16]
            cols = (
                time_disp or "—",
                str(evt.get("op") or "—"),
                str(evt.get("tier") or "—"),
                f"{float(evt.get('latency_ms', 0.0) or 0.0):.1f}",
                f"{int(evt.get('tokens_sent', 0) or 0)} / {int(evt.get('tokens_saved', 0) or 0)}",
                f"{int(evt.get('masked_count', 0) or 0)} · {evt.get('status', 'ok')}",
            )
            for col_idx, val_txt in enumerate(cols):
                item = QTableWidgetItem(val_txt)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.audit_table.setItem(row_idx, col_idx, item)
